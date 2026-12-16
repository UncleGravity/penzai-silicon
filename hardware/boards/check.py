#!/usr/bin/env python3
"""Check editable KiCad projects and their independent socket contracts."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

BOARDS = Path(__file__).resolve().parent
ROOT = BOARDS.parents[1]
KI_MAC = Path('/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check_ecp5_pins(xml, points, socket):
    constraints = ROOT / 'hardware/targets/ecp5-accelerator/constraints'
    plan_path = constraints / 'ecp5u25-cabga256-draft.json'
    plan = json.loads(plan_path.read_text())
    table = (constraints / 'ecp5u25-pinout.csv').read_bytes()
    if sha(table) != plan['source_sha256']:
        raise ValueError('Lattice 25F package pin source differs')
    lines = table.decode().splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith('PAD,'))
    pins = {r['CABGA256']: r for r in csv.DictReader(lines[first:]) if r['CABGA256'] not in ('', '-')}
    part = next(p for p in xml.findall('./libparts/libpart')
                if p.get('lib') == 'ECP5_FPGA' and p.get('part') == plan['device'])
    names = {p.get('num'): p.get('name') for p in part.findall('./pins/pin')}
    vendor = {ball: r['Pin/Ball Function'] + ('/' + r['Dual Function'] if r['Dual Function'] not in ('', '-') else '')
              for ball, r in pins.items()}
    if len(pins) != 256 or names != vendor:
        raise ValueError('256 schematic ball functions differ from the Lattice package')
    fpga = {pin: net for net, ref, pin in points if ref == 'U1'}
    lpf = dict(re.findall(r'LOCATE COMP "([^"]+)" SITE "([^"]+)";', plan_path.with_suffix('.lpf').read_text()))
    assignments = plan['pins']
    if len(assignments) != 52 or lpf != {p['signal']: p['ball'] for p in assignments}:
        raise ValueError('LPF differs from the 52-signal ECP5 pin plan')
    for p in assignments:
        if not (socket[str(p['cob_contact'])] == fpga[p['ball']] == p['signal']
                and p['pad_function'] == pins[p['ball']]['Pin/Ball Function']
                and p['bank'] == int(pins[p['ball']]['Bank'])):
            raise ValueError(f"FPGA/package/socket mismatch for {p['signal']}")


def check(name, spec, out, cli, baseline):
    folder = BOARDS / name
    project = folder / spec['project']
    board, sch = project.with_suffix('.kicad_pcb'), project.with_suffix('.kicad_sch')
    original = board.read_bytes()
    out.mkdir(parents=True, exist_ok=True)
    for action, inputs, target in [
        (['sch', 'erc', '--format', 'json', '--exit-code-violations'], sch, 'erc.json'),
        (['pcb', 'drc', '--format', 'json', '--refill-zones', '--schematic-parity',
          '--exit-code-violations'], board, 'drc.json'),
        (['sch', 'export', 'netlist', '--format', 'kicadxml'], sch, 'netlist.xml'),
    ]:
        subprocess.run([cli, *action, '-o', out / target, inputs], check=True)

    xml = ET.parse(out / 'netlist.xml')
    components = {c.get('ref'): c for c in xml.findall('./components/comp')}
    nets = xml.findall('./nets/net')
    points = sorted([n.get('name'), p.get('ref'), p.get('pin')] for n in nets for p in n.findall('node'))
    socket = {pin: net for net, ref, pin in points if ref == 'J1' and pin.isdigit()}
    if socket != spec['socket_contacts']:
        raise ValueError(f'{name}: numbered socket contract changed')
    if name == 'ecp5-module':
        check_ecp5_pins(xml, points, socket)
    if name == 'motherboard':
        # The polling FPGA drives J21.11 low. A return driver here would contend with it.
        guard = {(ref, pin) for net, ref, pin in points if net == 'HOST_guard'}
        if ('R80' in components or guard != {('J21', '11'), ('R126', '1')}
                or ['GND', 'R126', '2'] not in points
                or ['unconnected-(U2-Y3-Pad16)', 'U2', '16'] not in points):
            raise ValueError('motherboard: J21.11 requires only the R126 pull-down and U2.16 must be isolated')
    for ref, value in spec['population'].items():
        if components[ref].findtext('value') != value:
            raise ValueError(f'{name}: review population change at {ref}')
    # Only the two vendor STEP models are optional for electrical checks.
    # pcb-legacy-fit separately requires both files and verifies their hashes.
    inventory = json.loads((BOARDS / 'shared/footprints/models/manifest.json').read_text())
    optional = {f"../shared/footprints/models/{row['file']}" for row in inventory.values()
                if row['kind'] == 'unmodified exact manufacturer STEP'}
    missing = set()
    for source in [board, folder / 'fp-lib-table', *((BOARDS / 'shared/footprints/Waferspace.pretty').glob('*.kicad_mod'))]:
        paths = re.findall(r'"\$\{KIPRJMOD\}/([^"]+)"', source.read_text())
        for path in paths:
            if not (folder / path).exists():
                if path not in optional:
                    raise ValueError(f'{name}: missing project-relative library or model {path}')
                missing.add(path)
    if missing:
        print(f'{name}: {len(missing)} optional library models absent. '
              'Before 3D review run make pcb-models PCB_VENDOR_DIR=DIR.')
    if board.read_bytes() != original:
        raise ValueError(f'{name}: checking changed the saved copper')
    endpoint_sha = sha(json.dumps(points, separators=(',', ':')).encode())
    # Native board hashes in the reviewed reports predate the shared library move.
    pinned_sha = sha(original.replace(b'${KIPRJMOD}/../shared/footprints/', b'${KIPRJMOD}/../footprints/'))
    if baseline and (pinned_sha != spec['pinned_board_sha256'] or endpoint_sha != spec['endpoint_sha256']):
        raise ValueError(f'{name}: differs from the migrated layout or its complete netlist')
    drc = json.loads((out / 'drc.json').read_text())
    return {'board_sha256': sha(original), 'before_library_move_sha256': pinned_sha,
            'baseline_requested': baseline, 'components': len(components), 'nets': len(nets),
            'endpoints': len(points), 'endpoint_sha256': endpoint_sha, 'socket_contacts': len(socket),
            'drc': len(drc['violations']), 'opens': len(drc['unconnected_items']),
            'parity': len(drc['schematic_parity'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/boards/checks')
    parser.add_argument('--baseline', action='store_true', help='Also require the exact migrated copper, population and endpoint partition')
    parser.add_argument('--cli', default=os.environ.get('KICAD_CLI') or shutil.which('kicad-cli') or str(KI_MAC))
    args = parser.parse_args()
    summary = args.output / 'summary.json'
    args.output.mkdir(parents=True, exist_ok=True)
    summary.unlink(missing_ok=True)
    results = {name: check(name, spec, args.output / name, args.cli, args.baseline)
               for name, spec in json.loads((BOARDS / 'shared/interface.json').read_text()).items()}
    summary.write_text(json.dumps(results, indent=2) + '\n')
    print(summary)


if __name__ == '__main__':
    main()
