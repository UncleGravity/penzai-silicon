#!/usr/bin/env python3
"""Bind the current ECP5 FP32 implementation to its pins and packable config.

This is an implementation audit, not external I/O timing or PCB qualification.
It reads an existing ecp5.py build and never synthesizes or programs hardware.
"""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import sys

import ecp5

ROOT = Path(__file__).resolve().parents[3]
CLOCK = '$glbnet$link_clk$TRELLIS_IO_IN'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pin_settings(cells, lpf, config):
    """Cross-check placed top-bank I/Os and programmed enum fields against LPF."""
    locations = re.findall(r'^LOCATE COMP "([^"]+)" SITE "([^"]+)";', lpf, re.M)
    settings = re.findall(r'^IOBUF PORT "([^"]+)" ([^;]+);', lpf, re.M)
    pins, ios = dict(locations), dict(settings)
    if len(pins) != len(locations) or len(ios) != len(settings) or set(pins) != set(ios):
        raise ValueError('Duplicate or missing LPF pin/electrical constraint')
    placed = {n.removesuffix('$tr_io'): c for n, c in cells.items() if c['type'] == 'TRELLIS_IO'}
    if {n: c['attributes'].get('LOC') for n, c in placed.items()} != pins:
        raise ValueError('Implemented physical pins differ from the current LPF')
    tiles = {}
    for block in re.split(r'(?m)^\.tile ', config)[1:]:
        header, *lines = block.splitlines()
        m = re.fullmatch(r'MIB_R0C(\d+):PIOT([01])', header)
        if m:
            pad = 'AB'[int(m[2])]
            values = re.findall(r'^enum: PIO' + pad + r'\.([A-Z_]+) (\S+)$', '\n'.join(lines), re.M)
            key = (int(m[1]), pad)
            if key in tiles or len(dict(values)) != len(values):
                raise ValueError('Duplicate programmed I/O tile or setting')
            tiles[key] = dict(values)
    used = set()
    for port, cell in placed.items():
        attributes = cell['attributes']
        expected = dict(re.findall(r'([A-Z_]+)=(\S+)', ios[port]))
        if any(attributes.get(k) != v for k, v in expected.items()):
            raise ValueError('Implemented electrical setting differs from LPF: ' + port)
        bel = re.fullmatch(r'X(\d+)/Y0/PIO([AB])', attributes.get('NEXTPNR_BEL', ''))
        if not bel:
            raise ValueError('Expected the selected top-bank PIO placement: ' + port)
        # ECP5 top edge: PIOB's configuration is in the next PIOT1 tile.
        key = (int(bel[1]) + (bel[2] == 'B'), bel[2])
        if key in used:
            raise ValueError('Two ports use the same programmed I/O tile')
        used.add(key)
        programmed = tiles.get(key, {})
        expected['BASE_TYPE'] = cell['parameters']['DIR'] + '_' + expected.pop('IO_TYPE')
        if any(programmed.get(k) != v for k, v in expected.items()):
            raise ValueError('Programmed config differs from placed I/O settings: ' + port)
    if used != set(tiles):
        raise ValueError('Unexpected programmed I/O tiles')
    return placed


def audit(directory):
    summary = json.loads((directory / 'summary.json').read_text())
    image = summary.get('design')
    if summary.get('status') != 'IMPLEMENTED_SETUP_ESTIMATE_ONLY' or image != 'fp32':
        raise ValueError('Expected a successful ECP5 Profile-2 Rev 3 implementation')
    paths = [directory / name for name in ('summary.json', 'synth.json', 'yosys-version.txt', 'nextpnr-version.txt',
             '25mhz/design.config', '25mhz/implemented.json', '25mhz/timing.json',
             '25mhz/pins.lpf', '25mhz/implementation.log')]
    paths += [ROOT / name for name in ecp5.source_hashes(image)]
    paths += [Path(__file__).resolve()]
    hashes = {str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p): sha(p) for p in paths}
    if summary['sources'] != ecp5.source_hashes(image):
        raise ValueError('Implementation sources differ from the current RTL, LPF or build recipe')
    runs = [r for r in summary['runs'] if r['frequency_mhz'] == 25]
    if len(runs) != 1 or runs[0].get('outputs') != ecp5.implementation_hashes(directory / '25mhz'):
        raise ValueError('Implementation changed since nextpnr completed')
    defines = ['BEHAVIORAL_SRAM', 'SYNCHRONOUS_STATE_RESET', 'MATMUL_SINGLE_LOAD_INGRESS']
    if (summary['device'], summary['package'], summary['speed_grade'], summary['defines']) != (
            'LFE5U-25F-7BG256I', 'CABGA256', 7, defines):
        raise ValueError('Unexpected implementation part or image definitions')
    implemented = json.loads((directory / '25mhz/implemented.json').read_text())['modules']['top']['cells']
    lpf = ecp5.LPF.read_text()
    staged = re.sub(r'^FREQUENCY PORT .*\n', '', lpf, flags=re.M) + 'FREQUENCY PORT "link_clk" 25.000000 MHz;\n'
    if (directory / '25mhz/pins.lpf').read_text() != staged:
        raise ValueError('Staged implementation constraints differ from the current LPF')
    config = (directory / '25mhz/design.config').read_text()
    if '.device LFE5U-25F\n' not in config or '.comment Part: LFE5U-25F-7CABGA256\n' not in config:
        raise ValueError('Programmed configuration has an unexpected device/package')
    ios = pin_settings(implemented, lpf, config)
    counts = dict(Counter(c['type'] for c in implemented.values()))
    if any(counts.get(k) != n for k, n in {'TRELLIS_IO': 52, 'DP16KD': 8, 'DCCA': 1}.items()) or counts.get('TRELLIS_FF', 0) == 0:
        raise ValueError('FP32 implementation has unexpected I/O, RAM or clock usage')
    if any('IOLOGIC' in k for k in counts):
        raise ValueError('Dedicated I/O-register usage changed; review timing assumptions')
    synthesis = json.loads((directory / 'synth.json').read_text())['modules']['ecp5_stream_top']['cells']
    if dict(Counter(c['type'] for c in synthesis.values())) != summary['synthesis_cells']:
        raise ValueError('Synthesis inventory differs from implementation summary')
    clock = next(c for c in implemented.values() if c['type'] == 'DCCA')['connections']
    if clock['CLKI'] != ios['link_clk']['connections']['O'] or len(clock['CLKO']) != 1:
        raise ValueError('DCCA does not directly buffer the link clock')
    if any(c['connections']['CLK'] != clock['CLKO'] for c in implemented.values() if c['type'] == 'TRELLIS_FF'):
        raise ValueError('FP32 registers do not all use the audited clock')
    for c in implemented.values():
        if c['type'] == 'DP16KD':
            ports = c['connections']
            if ports['CLKA'] != clock['CLKO'] or ports['CLKB']:
                raise ValueError('Scratchpad block RAM clock wiring changed')
    returns = ['h2c_ready', 'c2h_valid', 'irq'] + [f'c2h_data[{i}]' for i in range(8)]
    for port in returns:
        a = ios[port]['attributes']
        if (a.get('IO_TYPE'), a.get('DRIVE'), a.get('SLEWRATE'), a.get('CLAMP')) != ('LVCMOS33', '8', 'SLOW', 'ON'):
            raise ValueError('Reviewed return electrical mode changed: ' + port)
    a = ios['link_clk']['attributes']
    if (a.get('LOC'), a.get('CLAMP'), a.get('HYSTERESIS')) != ('A7', 'ON', 'ON'):
        raise ValueError('Reviewed link-clock mode changed')
    timing = json.loads((directory / '25mhz/timing.json').read_text())
    if runs[0]['fmax'] != timing['fmax'] or runs[0]['internal_timing_estimates'] != ecp5.timing_estimates(timing):
        raise ValueError('Internal timing artifacts differ from implementation summary')
    fmax = timing['fmax']
    if set(fmax) != {CLOCK} or fmax[CLOCK]['constraint'] != 25 or not math.isfinite(fmax[CLOCK]['achieved']) or fmax[CLOCK]['achieved'] < 25:
        raise ValueError('Internal 25 MHz setup estimate is missing or fails')
    for name, digest in hashes.items():
        if sha(ROOT / name) != digest:
            raise ValueError('Input changed during implementation audit: ' + name)
    return {'status': 'IMPLEMENTATION_AUDITED_NOT_EXTERNAL_TIMING_QUALIFIED',
            'directory': str(directory), 'design': image, 'programmed': False,
            'physical_pin_map_matches': True, 'programmed_io_settings_match': True,
            'current_rtl_and_lpf_match': True, 'cell_counts': counts, 'internal_fmax_estimate_mhz': fmax[CLOCK]['achieved'],
            'clock': {'pin': 'A7', 'buffer': 'DCCA', 'hysteresis': 'ON',
                      'register_count': counts['TRELLIS_FF'], 'all_registers_use_clock': True},
            'limitations': ['Internal setup estimate only; physical I/O/package delay and hold bounds remain unqualified.',
                            'No dedicated I/O registers. Public PIO register timing does not apply to this implementation.',
                            'This record binds the configuration for packing; it does not qualify PCB timing or bench operation.'],
            'source_sha256': hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True, type=Path, help='Existing FP32 implementation from ecp5.py')
    args = parser.parse_args()
    directory = args.directory.resolve()
    output = directory / 'implementation-review.json'
    if not directory.is_dir():
        parser.error('Implementation directory is missing')
    output.write_text('{"status":"AUDIT_INCOMPLETE"}\n')
    try:
        result = audit(directory)
        output.write_text(json.dumps(result, indent=2) + '\n')
    except (OSError, ValueError, KeyError) as exc:
        output.write_text(json.dumps({'status': 'AUDIT_FAILED', 'error': str(exc)}, indent=2) + '\n')
        parser.exit(1, 'Implementation audit failed: ' + str(exc) + '\n')
    print(output)
    print('PASS: current FP32 RTL, 52 pins, programmed I/O settings and 25 MHz internal setup estimate')


if __name__ == '__main__':
    main()
