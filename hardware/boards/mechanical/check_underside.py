#!/usr/bin/env python3
"""Reproduce the focused nominal clearance check of 13 bottom USB components.

Run `prepare` using KiCad Python to inventory current boards/models and export a
components-only STEP. Run `check` using FreeCAD Python against that manifest.
PCB, project, model, and STEP hashes are checked before and after each operation.
The frozen KR260 assembly is neither read nor replaced. This is not a full fit,
maximum-part-height, solder, connector-tolerance, or board-bow qualification.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HW = Path(__file__).resolve().parents[1]
REFS = ('C304', 'C305', 'C307', 'C308', 'C309', 'C310', 'C311',
        'C312', 'C313', 'C314', 'C315', 'C316', 'R305')
DEFAULT_OUT = HW.parents[1] / 'build/boards/mechanical/underside'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_files(files):
    """Reject missing/changed inputs without loading either CAD runtime."""
    for name, expected in files.items():
        path = Path(name)
        if not path.is_file() or sha(path) != expected:
            raise ValueError('Input missing or changed; rerun prepare: ' + name)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def resolve_model(filename, board, model_root):
    variables = dict(os.environ, KIPRJMOD=str(board.parent))
    if model_root:
        variables['KICAD10_3DMODEL_DIR'] = str(model_root)
    def substitute(match):
        key = match.group(1)
        if key not in variables:
            raise ValueError('Unresolved model variable ${%s}; set it in the environment' % key)
        return variables[key]
    path = Path(re.sub(r'\$\{([^}]+)\}', substitute, filename)).expanduser()
    if not path.is_absolute():
        path = board.parent / path
    path = path.resolve()
    if not path.is_file():
        raise ValueError('Missing model: ' + str(path))
    if path.suffix.lower() not in ('.step', '.stp'):
        raise ValueError('Focused check requires explicit STEP model assignments: ' + str(path))
    return path


def capture_board(path, label, model_root):
    import pcbnew as p
    board = p.LoadBoard(str(path))
    rows = []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if label == 'module' and ref not in REFS or label == 'motherboard' and fp.IsFlipped():
            continue
        if label == 'module' and not fp.IsFlipped():
            raise ValueError('Focused component is no longer on the underside: ' + ref)
        models = []
        for model in fp.Models():
            if not model.m_Show:
                continue
            file = resolve_model(model.m_Filename, path, model_root)
            models.append({'file': str(file), 'sha256': sha(file),
                           'offset': [model.m_Offset.x, model.m_Offset.y, model.m_Offset.z],
                           'rotation': [model.m_Rotation.x, model.m_Rotation.y, model.m_Rotation.z],
                           'scale': [model.m_Scale.x, model.m_Scale.y, model.m_Scale.z]})
        if not models and (label == 'module' or not ref.startswith(('H', 'TP'))):
            raise ValueError('Missing visible component model: ' + label + '.' + ref)
        if any(m['scale'] != [1., 1., 1.] for m in models):
            raise ValueError('Unsupported model scale: ' + ref)
        if label == 'module' and (len(models) != 1 or any(models[0]['offset']) or any(models[0]['rotation'])):
            raise ValueError('Focused STEP matching requires one model without offset/rotation: ' + ref)
        if label == 'motherboard' and any(any(m['rotation'][:2]) for m in models):
            raise ValueError('Unsupported tilted motherboard model: ' + ref)
        graphics = [q.GetBoundingBox() for q in fp.GraphicalItems()
                    if q.GetLayer() == (p.B_CrtYd if fp.IsFlipped() else p.F_CrtYd)]
        courtyard = ([p.ToMM(min(q.GetLeft() for q in graphics)), p.ToMM(min(q.GetTop() for q in graphics)),
                      p.ToMM(max(q.GetRight() for q in graphics)), p.ToMM(max(q.GetBottom() for q in graphics))]
                     if graphics else None)
        if not courtyard:
            raise ValueError('Missing courtyard for focused projection check: ' + label + '.' + ref)
        rows.append({'ref': ref, 'side': 'B' if fp.IsFlipped() else 'F',
                     'xy': [p.ToMM(fp.GetPosition().x), p.ToMM(fp.GetPosition().y)],
                     'rotation': fp.GetOrientationDegrees(), 'models': models, 'courtyard': courtyard})
    if label == 'module' and {r['ref'] for r in rows} != set(REFS):
        raise ValueError('The focused 13-component inventory is incomplete')
    origin = board.GetDesignSettings().GetAuxOrigin()
    return {'path': str(path), 'sha256': sha(path),
            'drill_origin_mm': [p.ToMM(origin.x), p.ToMM(origin.y)],
            'rows': sorted(rows, key=lambda r: r['ref'])}


def prepare(args):
    import wx
    app = wx.App(False)
    if args.model_root:
        args.model_root = args.model_root.resolve()
    paths = {'module': args.module.resolve(), 'motherboard': args.motherboard.resolve()}
    files = {str(q): sha(q) for path in paths.values() for q in (path, path.with_suffix('.kicad_pro'))}
    boards = {label: capture_board(path, label, args.model_root) for label, path in paths.items()}
    for board in boards.values():
        for row in board['rows']:
            for model in row['models']:
                files[model['file']] = model['sha256']
    verify_files(files)
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    step = output / 'usb-underside-components.step'
    if str(step) in files:
        raise ValueError('The STEP output must not replace a source model')
    command = [args.cli, 'pcb', 'export', 'step', '--force', '--drill-origin', '--no-board-body',
               '--component-filter', ','.join(REFS), '--output', str(step)]
    if args.model_root:
        command += ['--define-var', 'KICAD10_3DMODEL_DIR=' + str(args.model_root.resolve())]
    command.append(str(paths['module']))
    completed = subprocess.run(command, capture_output=True, text=True, timeout=300)
    (output / 'step-export.log').write_text(completed.stdout + completed.stderr)
    if completed.returncode != 0 or not step.is_file():
        raise RuntimeError('STEP export failed; see ' + str(output / 'step-export.log'))
    verify_files(files)
    files[str(step)] = sha(step)
    result = {'schema': 1, 'scope': __doc__, 'focused_references': list(REFS),
              'boards': boards, 'step': str(step), 'files_sha256': files,
              'export_command': command, 'nominal_gap_mm': 2.,
              'module_translation_xy_mm': [30., 40.], 'drawing_origin_mm': [50., 50.]}
    write_json(output / 'inputs.json', result)
    return {'status': 'PASS', 'passed': True, 'manifest': str(output / 'inputs.json'), 'focused_parts': len(REFS)}


def bounds(shape):
    b = shape.BoundBox
    return [b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax]


def distance_bounds(a, b):
    return math.sqrt(sum(max(0, a[i] - b[i + 3], b[i] - a[i + 3]) ** 2 for i in range(3)))


def load_manifest(path):
    result = json.loads(path.read_text())
    if result['schema'] != 1 or set(result['focused_references']) != set(REFS):
        raise ValueError('Unexpected focused-check manifest')
    files = result['files_sha256']
    # Required fingerprints cannot silently disappear from an edited manifest.
    required = {result['step']}
    for board in result['boards'].values():
        required.update((board['path'], str(Path(board['path']).with_suffix('.kicad_pro'))))
        if files.get(board['path']) != board['sha256']:
            raise ValueError('Inconsistent PCB fingerprint in manifest')
        for row in board['rows']:
            for model in row['models']:
                required.add(model['file'])
                if files.get(model['file']) != model['sha256']:
                    raise ValueError('Inconsistent model fingerprint in manifest')
    if not required.issubset(files):
        raise ValueError('Manifest lacks required source fingerprints')
    verify_files(files)
    return result


def check(args):
    global hashlib, json, math, Path
    manifest_path = args.manifest.resolve()
    manifest_hash = sha(manifest_path)
    inv = load_manifest(manifest_path)
    if args.freecad_lib:
        sys.path.insert(0, str(args.freecad_lib.resolve()))
    import FreeCAD as App
    import Part
    import Import
    # FreeCAD's startup script cleans imported names from __main__. Restore the
    # standard-library bindings used below when this file is run as a command.
    import hashlib
    import json
    import math
    from pathlib import Path
    V = App.Vector
    report = {'scope': __doc__, 'manifest_sha256': manifest_hash, 'source_sha256': inv['files_sha256'],
              'focused_references': list(REFS), 'models': {}, 'failures': [],
              'frame': 'Motherboard top Z0; module underside nominal Z2. Native KiCad mounting offset retained.',
              'limitations': ['Focused 13-part check, not full assembly qualification.',
                             'Nominal 2 mm mating gap; no solder, bow, connector or support tolerance.',
                             'Models can be representative; selected-part maximum dimensions remain unqualified.',
                             'H/TP footprints without bodies are checked only by projected courtyards.']}
    doc = App.newDocument('CurrentUndersideCheck')
    try:
        Import.insert(inv['step'], doc.Name)
        doc.recompute()
        roots = [o for o in doc.Objects if not o.InList and o.TypeId == 'App::Part']
        if len(roots) != 1:
            raise ValueError('Expected one STEP component assembly')
        components = [o for o in roots[0].Group if hasattr(o, 'Shape') and o.Shape.Solids]
        if len(components) != len(REFS):
            raise ValueError('STEP does not contain exactly 13 component shapes')
        module = inv['boards']['module']
        assembled = {}
        ox, oy = module['drill_origin_mm']
        for obj in components:
            pos = obj.getGlobalPlacement().Base
            hits = [r for r in module['rows'] if math.hypot(pos.x - (r['xy'][0] - ox),
                                                          pos.y - (-r['xy'][1] + oy)) < 1e-5]
            if len(hits) != 1 or hits[0]['ref'] in assembled:
                raise ValueError('Ambiguous STEP-to-footprint placement match: ' + obj.Label)
            row = hits[0]
            shape = obj.Shape.copy()
            shape.Placement = obj.getGlobalPlacement().multiply(obj.Placement.inverse()).multiply(shape.Placement)
            if not shape.isValid():
                raise ValueError('Invalid STEP solid: ' + row['ref'])
            native = bounds(shape)
            # Retain the negative native bottom mounting offset (previously -0.085 mm).
            shape.translate(V(ox - 50 + 30, -oy + 50 - 40, 2.))
            assembled[row['ref']] = shape
            report['models'][row['ref']] = {'native_mounting_plane_z_mm': pos.z,
                                           'native_bbox_mm': native, 'assembled_bbox_mm': bounds(shape),
                                           'gap_to_motherboard_top_mm': shape.BoundBox.ZMin}
        mb = {}
        for row in inv['boards']['motherboard']['rows']:
            shapes = []
            for model in row['models']:
                shape = Part.read(model['file'])
                if not shape.isValid():
                    raise ValueError('Invalid motherboard model: ' + row['ref'])
                shape.rotate(V(0, 0, 0), V(0, 0, 1), model['rotation'][2])
                shape.translate(V(*model['offset']))
                shape.rotate(V(0, 0, 0), V(0, 0, 1), row['rotation'])
                shape.translate(V(row['xy'][0] - 50, -row['xy'][1] + 50, 0))
                shapes.append(shape)
            if shapes:
                mb[row['ref']] = Part.makeCompound(shapes)
        pairs, intersections, courtyard_overlaps = [], [], []
        for ref, shape in assembled.items():
            for other, target in mb.items():
                lower = distance_bounds(bounds(shape), bounds(target))
                if lower >= 5:
                    continue
                actual = shape.distToShape(target)[0]
                volume = shape.common(target).Volume
                if actual + 1e-7 < lower:
                    raise ValueError('CAD distance below bounding-box lower bound: ' + ref + '/' + other)
                pairs.append({'module': ref, 'motherboard': other, 'surface_distance_mm': actual,
                              'aabb_lower_bound_mm': lower, 'intersection_mm3': volume})
                if volume > 1e-9:
                    intersections.append([ref, other, volume])
        for row in module['rows']:
            a = [value + (30 if i % 2 == 0 else 40) for i, value in enumerate(row['courtyard'])]
            for other in inv['boards']['motherboard']['rows']:
                b = other['courtyard']
                gap = math.hypot(max(0, a[0] - b[2], b[0] - a[2]), max(0, a[1] - b[3], b[1] - a[3]))
                if gap == 0:
                    courtyard_overlaps.append([row['ref'], other['ref']])
        report.update({'minimum_plane_gap_mm': min(s.BoundBox.ZMin for s in assembled.values()),
                       'motherboard_top_model_count': len(mb), 'model_intersections': intersections,
                       'nearest_actual_component_pairs': sorted(pairs, key=lambda r: r['surface_distance_mm']),
                       'projected_courtyard_overlaps': courtyard_overlaps})
        if report['minimum_plane_gap_mm'] <= 0 or intersections or courtyard_overlaps:
            report['failures'].append('Nominal plane, model, or projected courtyard clearance failed')
        verify_files(inv['files_sha256'])
        if sha(manifest_path) != manifest_hash:
            raise ValueError('Input manifest changed during the check')
        report['source_sha256_after'] = {name: sha(name) for name in inv['files_sha256']}
        report['passed'] = not report['failures']
        report['status'] = 'PASS' if report['passed'] else 'FAIL'
        return report
    finally:
        App.closeDocument(doc.Name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    prep = sub.add_parser('prepare', help='KiCad Python: inventory current inputs and export STEP')
    prep.add_argument('--module', type=Path, default=HW / 'ecp5-module/ecp5-module.kicad_pcb')
    prep.add_argument('--motherboard', type=Path, default=HW / 'motherboard/kr260-motherboard.kicad_pcb')
    prep.add_argument('--output-dir', type=Path, default=DEFAULT_OUT)
    prep.add_argument('--cli', default=os.environ.get('KICAD_CLI') or shutil.which('kicad-cli') or '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli')
    prep.add_argument('--model-root', type=Path, default=Path(os.environ.get('KICAD10_3DMODEL_DIR', '/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels')))
    checker = sub.add_parser('check', help='FreeCAD Python: verify current hashes and calculate focused fit')
    checker.add_argument('--manifest', type=Path, default=DEFAULT_OUT / 'inputs.json')
    checker.add_argument('--output', type=Path, default=DEFAULT_OUT / 'clearance.json')
    checker.add_argument('--freecad-lib', type=Path,
                         default=Path(os.environ.get('FREECAD_LIB_DIR', str(Path(sys.executable).resolve().parent.parent / 'lib'))))
    args = parser.parse_args()
    if args.command == 'check' and (args.output.resolve() == args.manifest.resolve() or args.output.suffix != '.json'):
        parser.error('Choose a .json report output distinct from the input manifest')
    try:
        result = prepare(args) if args.command == 'prepare' else check(args)
    except Exception as exc:
        result = {'scope': __doc__, 'status': 'CHECK_ERROR', 'passed': False,
                  'error': str(exc), 'failures': []}
    if args.command == 'check':
        write_json(args.output, result)
    print(json.dumps({k: v for k, v in result.items() if k in ('status', 'passed', 'failures', 'error', 'manifest', 'minimum_plane_gap_mm')}, indent=2))
    return 2 if result['status'] == 'CHECK_ERROR' else (0 if result['passed'] else 1)


if __name__ == '__main__':
    sys.exit(main())
