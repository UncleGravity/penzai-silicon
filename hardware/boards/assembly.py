#!/usr/bin/env python3
"""Export a local fabrication and JLC placement draft from checked 3.3 V native CAD."""
import argparse
import csv
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from check import BOARDS, ROOT, KI_MAC, check
import frames


def ref_key(ref):
    return tuple(int(s) if s.isdigit() else s for s in re.split(r'(\d+)', ref))


def bom(xml, board, folder):
    records = {}
    overrides = json.loads((BOARDS / 'shared/references/parts/assembly-overrides.json').read_text())[board]
    for comp in ET.parse(xml).findall('./components/comp'):
        ref, value, footprint = comp.get('ref'), comp.findtext('value'), comp.findtext('footprint')
        if any(p.get('name') in ('dnp', 'exclude_from_bom') for p in comp.findall('property')):
            continue
        fields = {p.get('name'): p.text for p in comp.findall('./fields/field')}
        if footprint.startswith('TestPoint:TestPoint_Pad_') or fields.get('Assembly') == 'Manual installation':
            continue
        mpn, lcsc = fields.get('MPN'), fields.get('LCSC')
        if ref in overrides:
            fixed = overrides[ref]
            if (value, footprint) != (fixed['value'], fixed['footprint']):
                raise ValueError(f'{board}/{ref}: update the reviewed assembly selection after changing the part')
            if (mpn and mpn != fixed['mpn']) or (lcsc and lcsc != fixed['lcsc']):
                raise ValueError(f'{board}/{ref}: conflicting assembly selections')
            mpn, lcsc = fixed['mpn'], fixed['lcsc']
        if not mpn or not re.fullmatch(r'C[0-9]+', lcsc or '') or ref in records:
            raise ValueError(f'{board}/{ref}: missing or ambiguous PCBA selection')
        records[ref] = (value, footprint, lcsc, mpn)
    # JLC may deselect repeated matches. Keep schematic ratings per reference
    # and emit one row per exact purchased part on each board.
    grouped = {}
    parts = {}
    for ref in sorted(records, key=ref_key):
        value, footprint, lcsc, mpn = records[ref]
        if parts.setdefault(lcsc, (footprint, mpn)) != (footprint, mpn):
            raise ValueError(f'{board}/{ref}: conflicting footprint or MPN for {lcsc}')
        grouped.setdefault((footprint, lcsc, mpn), []).append(ref)
    with (folder / 'bom.csv').open('w', newline='') as out:
        writer = csv.writer(out)
        writer.writerow(['Comment', 'Designator', 'Footprint', 'LCSC Part #', 'MPN'])
        for (footprint, lcsc, mpn), refs in grouped.items():
            labels = {records[ref][0] for ref in refs}
            if len(labels) > 1:
                # E.g. "4.7u / 25V" and "4.7u / 10V" specify the same 25 V part.
                labels = {re.sub(r'(?<=\d)\.0+(?=[a-zA-Z])', '', s.split()[0]) for s in labels}
                if len(labels) != 1 or not re.fullmatch(r'\d+(?:\.\d+)?[a-zA-Z]+', next(iter(labels))):
                    raise ValueError(f'{board}: review different values for {lcsc} at {refs}')
            value, = labels
            writer.writerow([value, ','.join(refs), footprint, lcsc, mpn])
    return set(records)


def export_cpl(raw, target, expected):
    with raw.open(newline='', encoding='utf-8-sig') as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ['Ref', 'Val', 'Package', 'PosX', 'PosY', 'Rot', 'Side']:
            raise ValueError('Unexpected native position CSV columns')
        positions = {}
        for row in reader:
            ref = row['Ref']
            if not ref or ref in positions:
                raise ValueError('Missing/duplicate native placement reference: ' + ref)
            positions[ref] = row
    missing = expected - positions.keys()
    if missing:
        raise ValueError('BOM parts missing from native placements: ' + ', '.join(sorted(missing)))
    with target.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation'])
        for ref in sorted(expected, key=ref_key):
            row = positions[ref]
            if row['Side'] not in ('top', 'bottom') or any(
                    not math.isfinite(float(row[key])) for key in ('PosX', 'PosY', 'Rot')):
                raise ValueError('Invalid native placement: ' + ref)
            writer.writerow([ref, row['PosX'], row['PosY'], row['Side'].title(), row['Rot']])
    with target.open(newline='', encoding='utf-8') as stream:
        actual = [r['Designator'] for r in csv.DictReader(stream)]
    if set(actual) != expected or len(actual) != len(expected):
        raise ValueError('BOM/CPL reference mismatch')
    return {'placements': len(actual), 'excluded_native_references': sorted(positions.keys() - expected, key=ref_key)}


def verify_gerbers(folder, name, expected):
    """Verify the job's layer identities and each corresponding Gerber header."""
    rows = json.loads((folder / (name + '-job.gbrjob')).read_text())['FilesAttributes']
    if len(rows) != len(expected) or {r['FileFunction'] for r in rows} != set(expected):
        raise ValueError(name + ': wrong Gerber layer identities')
    for row in rows:
        path = folder / row['Path']
        if path.parent != folder or path.suffix != expected[row['FileFunction']]:
            raise ValueError('Unexpected Gerber filename: ' + row['Path'])
        text = path.read_text()
        identity = re.search(r'%TF.FileFunction,([^*]+)\*%', text)
        wanted = row['FileFunction'] + (',NP' if row['FileFunction'] == 'Profile' else '')
        # Native job names differ from the standard Gerber mask/paste attributes.
        wanted = wanted.replace('SolderMask,', 'Soldermask,').replace('SolderPaste,', 'Paste,')
        if not identity or identity.group(1) != wanted or '%MOMM*%' not in text:
            raise ValueError('Wrong Gerber identity/units: ' + str(path))



def export_native(cli, name, board, folder, copper, included):
    origin = re.search(r'\(aux_axis_origin\s+([-\d.]+)\s+([-\d.]+)\)', board.read_text())
    if not origin or tuple(map(float, origin.groups())) != (50.0, 50.0):
        raise ValueError(name + ': expected existing drill/place origin (50, 50) mm')
    folder.mkdir(parents=True, exist_ok=True)
    logs = folder / 'logs'
    logs.mkdir()

    def run(tag, arguments, required=(), operation='export'):
        with (logs / (tag + '.log')).open('w') as stream:
            subprocess.run([cli, 'pcb', operation, *arguments, board], check=True,
                           stdout=stream, stderr=subprocess.STDOUT, timeout=300)
        for path in required:
            if not path.is_file() or path.stat().st_size == 0:
                raise ValueError('Missing/empty native export: ' + str(path))

    fab, paste = folder / 'fabrication', folder / 'paste'
    fab.mkdir()
    paste.mkdir()
    layers = copper + ['F.Mask', 'B.Mask', 'F.Silkscreen', 'B.Silkscreen', 'Edge.Cuts']
    # Explicit layers and common origin; do not refill or clip artwork at export.
    run('gerbers', ['gerbers', '--layers', ','.join(layers), '--use-drill-file-origin',
                    '--output', str(fab) + '/'])
    run('drill', ['drill', '--format', 'excellon', '--excellon-units', 'mm',
                  '--drill-origin', 'plot', '--excellon-separate-th', '--generate-map',
                  '--map-format', 'pdf', '--generate-report', '--output', str(fab) + '/'])
    count = len(copper)
    expected = {'Copper,L1,Top': '.gtl', 'Copper,L%d,Bot' % count: '.gbl',
                **{'Copper,L%d,Inr' % n: '.g%d' % (n-1) for n in range(2, count)},
                'SolderMask,Top': '.gts', 'SolderMask,Bot': '.gbs',
                'Legend,Top': '.gto', 'Legend,Bot': '.gbo', 'Profile': '.gm1'}
    verify_gerbers(fab, name, expected)
    for kind, plated in [('PTH', 'Plated'), ('NPTH', 'NonPlated')]:
        drill = fab / (name + '-' + kind + '.drl')
        if ('TF.FileFunction,%s,1,%d,%s' % (plated, count, kind)) not in drill.read_text():
            raise ValueError('Missing/incorrect drill identity: ' + str(drill))
    run('paste', ['gerbers', '--layers', 'F.Paste,B.Paste', '--use-drill-file-origin',
                  '--output', str(paste) + '/'])
    verify_gerbers(paste, name, {'SolderPaste,Top': '.gtp', 'SolderPaste,Bot': '.gbp'})
    raw, cpl = folder / (name + '-positions-native.csv'), folder / (name + '-cpl.csv')
    run('positions', ['pos', '--format', 'csv', '--units', 'mm', '--side', 'both',
                      '--use-drill-file-origin', '--exclude-dnp', '--output', raw], [raw])

    export_cpl(raw, cpl, included)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/boards/assembly')
    parser.add_argument('--cli', default=os.environ.get('KICAD_CLI') or shutil.which('kicad-cli') or str(KI_MAC))
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as work:
        stage = Path(work) / 'draft'
        for key, spec in json.loads((BOARDS / 'shared/interface.json').read_text()).items():
            reports = Path(work) / 'checks' / key
            check(key, spec, reports, args.cli, False)
            dest = stage / key
            dest.mkdir(parents=True)
            included = bom(reports / 'netlist.xml', key, dest)
            n = 4 if key == 'motherboard' else 8
            copper = ['F.Cu', *[f'In{i}.Cu' for i in range(1, n-1)], 'B.Cu']
            name = spec['project']
            export_native(args.cli, name, BOARDS / key / (name + '.kicad_pcb'), dest, copper, included)
        shutil.copy2(BOARDS / 'manufacturing.md', stage / 'manufacturing.md')
        frames.export(stage)
        shutil.copy2(BOARDS / 'shared/fabrication/stackup-and-rules.json', stage / 'stackup-and-rules.json')
        (stage / 'DRAFT.txt').write_text('Local draft for three assemblies of each board. Supplier part allocation, process, rail CAM and placement review remain open.\n')
        if args.output.exists() and not (args.output / 'DRAFT.txt').is_file():
            raise ValueError(f'Refusing to replace an unrelated directory: {args.output}')
        previous = Path(work) / 'previous'
        if args.output.exists():
            args.output.rename(previous)
        try:
            stage.rename(args.output)
        except OSError:
            if previous.exists():
                previous.rename(args.output)
            raise
    print(args.output)


if __name__ == '__main__':
    main()
