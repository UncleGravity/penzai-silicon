#!/usr/bin/env python3
"""Read-only USB copper audit using KiCad Python and the saved PCB/project.

Checks polarity, physical connectivity, straight F.Cu data routes, USB presets,
and sampled filled In1.Cu ground beneath the routes. Lengths include pad-centre
spans through R314/R315, not package conductors. This is not an impedance,
signal-integrity, or fabrication certification. No routing plans are consumed.
"""
import argparse
import fnmatch
import hashlib
import heapq
import json
import math
import os
from pathlib import Path
import sys

HW = Path(__file__).resolve().parents[1]
DATA_NETS = {'USB_DM', 'USB_DP', 'USB_DM_CONN', 'USB_DP_CONN'}
POLARITY = {'U20.6': 'USB_DM', 'U20.7': 'USB_DP',
            'R314.1': 'USB_DM_CONN', 'R314.2': 'USB_DM',
            'R315.1': 'USB_DP_CONN', 'R315.2': 'USB_DP',
            'D2.3': 'USB_DM_CONN', 'D2.5': 'USB_DP_CONN', 'D2.4': 'GND',
            'J3.A6': 'USB_DP_CONN', 'J3.B6': 'USB_DP_CONN',
            'J3.A7': 'USB_DM_CONN', 'J3.B7': 'USB_DM_CONN'}
PRESETS = {'clearance': .138, 'track_width': .132, 'diff_pair_width': .132,
           'diff_pair_gap': .138, 'via_diameter': .45, 'via_drill': .2}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def node(net, point):
    return (net, round(point[0], 6), round(point[1], 6))


def on_segment(point, start, end):
    length = math.dist(start, end)
    if length < 1e-9:
        return math.dist(point, start) < 1e-6
    return abs(math.dist(start, point) + math.dist(point, end) - length) < 1e-7


def route_graph(segments):
    """Split same-net T junctions/crossings; never join different nets by XY."""
    graph = {}
    points = {}
    for row in segments:
        points.setdefault(row['net'], set()).update((tuple(row['start']), tuple(row['end'])))
    for i, a in enumerate(segments):
        for b in segments[i + 1:]:
            if a['net'] != b['net']:
                continue
            x, y = a['start'], b['start']
            u = [a['end'][k] - x[k] for k in (0, 1)]
            v = [b['end'][k] - y[k] for k in (0, 1)]
            cross = u[0] * v[1] - u[1] * v[0]
            if abs(cross) < 1e-12:
                continue
            t = ((y[0] - x[0]) * v[1] - (y[1] - x[1]) * v[0]) / cross
            q = tuple(x[k] + t * u[k] for k in (0, 1))
            if 0 <= t <= 1 and on_segment(q, b['start'], b['end']):
                points[a['net']].add(q)
    for row in segments:
        selected = sorted((q for q in points[row['net']] if on_segment(q, row['start'], row['end'])),
                          key=lambda q: math.dist(q, row['start']))
        for a, b in zip(selected, selected[1:]):
            add_edge(graph, node(row['net'], a), node(row['net'], b), math.dist(a, b))
    return graph


def add_edge(graph, a, b, length):
    graph.setdefault(a, []).append((b, length))
    graph.setdefault(b, []).append((a, length))


def shortest(graph, start, end):
    queue, distances = [(0., start)], {start: 0.}
    while queue:
        cost, point = heapq.heappop(queue)
        if point == end:
            return cost
        if cost > distances[point]:
            continue
        for other, length in graph.get(point, []):
            candidate = cost + length
            if candidate < distances.get(other, math.inf):
                distances[other] = candidate
                heapq.heappush(queue, (candidate, other))
    raise ValueError('No measured copper-centreline path from %s to %s' % (start, end))


def audit(board_path):
    import pcbnew as p
    import wx
    app = wx.App(False)
    project_path = board_path.with_suffix('.kicad_pro')
    initial = {str(q): sha(q) for q in (board_path, project_path)}
    board = p.LoadBoard(str(board_path))
    project = json.loads(project_path.read_text())
    failures = []
    fps = {f.GetReference(): f for f in board.GetFootprints()}
    xy = lambda point: [p.ToMM(point.x), p.ToMM(point.y)]
    uid = lambda item: item.m_Uuid.AsString()
    def pad(name):
        ref, number = name.split('.')
        found = [q for q in fps[ref].Pads() if q.GetNumber() == number]
        if len(found) != 1:
            raise ValueError('Expected one physical pad: ' + name)
        return found[0]
    pads = {name: pad(name) for name in POLARITY}
    polarity = {name: q.GetNetname() for name, q in pads.items()}
    for name, expected in POLARITY.items():
        if polarity[name].split('/')[-1] != expected:
            failures.append('Polarity mismatch: ' + name)
    nets = {n.GetNetname() for n in board.GetNetsByNetcode().values()
            if n.GetNetname().split('/')[-1] in DATA_NETS}
    if len(nets) != 4:
        failures.append('Expected exactly four USB data nets')
    conn = board.GetConnectivity()
    if not conn.Build(board):
        raise RuntimeError('Native connectivity rebuild failed')
    physical = []
    for suffix in sorted(DATA_NETS):
        names = [name for name, expected in POLARITY.items() if expected == suffix]
        connected = {uid(q) for q in conn.GetConnectedItems(pads[names[0]], 0)} | {uid(pads[names[0]])}
        okay = all(uid(pads[name]) in connected for name in names)
        physical.append({'net': suffix, 'endpoints': names, 'connected': okay})
        if not okay:
            failures.append('Disconnected USB endpoints: ' + suffix)
    ground_ids = {uid(q) for q in conn.GetConnectedItems(pads['D2.4'], 0)}
    ground_connected = uid(pad('J1.10')) in ground_ids
    if not ground_connected:
        failures.append('D2 ground is disconnected from the board return J1.10')
    segments, vias, unsupported = [], [], []
    for track in board.GetTracks():
        if track.GetNetname() not in nets:
            continue
        kind = track.GetClass()
        if kind == 'PCB_VIA':
            vias.append({'net': track.GetNetname(), 'xy_mm': xy(track.GetPosition())})
        elif kind != 'PCB_TRACK':
            unsupported.append({'kind': kind, 'uuid': uid(track)})
        else:
            row = {'net': track.GetNetname(), 'start': xy(track.GetStart()), 'end': xy(track.GetEnd()),
                   'width_mm': p.ToMM(track.GetWidth()), 'layer': int(track.GetLayer())}
            segments.append(row)
            if row['layer'] != p.F_Cu or abs(row['width_mm'] - PRESETS['track_width']) > 1e-6:
                failures.append('USB data track differs from the reviewed F.Cu width: ' + uid(track))
    if vias:
        failures.append('USB data contains signal vias')
    if unsupported:
        failures.append('Unsupported USB copper geometry; length/return sampling requires straight tracks')
    if not segments:
        failures.append('No USB data tracks found')
    settings = project['net_settings']
    classes = [q for q in settings['classes'] if q['name'] == 'USB']
    klass = classes[0] if len(classes) == 1 else {}
    if any(abs(klass.get(k, -1) - value) > 1e-9 for k, value in PRESETS.items()):
        failures.append('USB netclass presets differ from the maintained width/gap/via settings')
    patterns = [q['pattern'] for q in settings.get('netclass_patterns', []) if q['netclass'] == 'USB']
    matches = {n.GetNetname() for n in board.GetNetsByNetcode().values()
               if any(fnmatch.fnmatch(n.GetNetname(), pattern) for pattern in patterns)}
    if matches != nets:
        failures.append('USB netclass patterns do not select exactly the four data nets')
    zones = [z for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname() == 'GND'
             and z.GetLayerSet().Contains(p.In1_Cu)]
    if not zones or any(not z.IsFilled() or z.NeedRefill() for z in zones):
        failures.append('In1.Cu ground fill is missing or marked for refill')
    planes = [z.GetFilledPolysList(p.In1_Cu) for z in zones]
    missing, samples = [], 0
    for index, row in enumerate(segments):
        a, z = row['start'], row['end']
        length = math.dist(a, z)
        if length < 1e-9:
            failures.append('Zero-length USB track')
            continue
        normal = [-(z[1] - a[1]) / length, (z[0] - a[0]) / length]
        steps = max(1, math.ceil(length / .05))
        for j in range(steps + 1):
            for offset in (0, -.25, .25):
                point = [a[k] + j / steps * (z[k] - a[k]) + offset * normal[k] for k in (0, 1)]
                vector = p.VECTOR2I(*[p.FromMM(v) for v in point])
                samples += 1
                if not any(poly.Contains(vector) or poly.PointOnEdge(vector) for poly in planes):
                    missing.append({'track': index, 'xy_mm': point, 'offset_mm': offset})
    if missing:
        failures.append('USB return corridor has samples without filled In1.Cu ground')
    graph = route_graph(segments)
    for name, q in pads.items():
        if POLARITY[name] not in DATA_NETS:
            continue
        center = xy(q.GetPosition())
        # Track ends may land anywhere in the pad; include the centre-to-entry span.
        for key in list(graph):
            if key[0] == q.GetNetname() and q.HitTest(p.VECTOR2I(p.FromMM(key[1]), p.FromMM(key[2]))):
                add_edge(graph, node(q.GetNetname(), center), key, math.dist(center, key[1:]))
    for ref in ('R314', 'R315'):
        a, z = pads[ref + '.1'], pads[ref + '.2']
        add_edge(graph, node(a.GetNetname(), xy(a.GetPosition())), node(z.GetNetname(), xy(z.GetPosition())),
                 math.dist(xy(a.GetPosition()), xy(z.GetPosition())))
    lengths = {}
    for pin in ('A6', 'A7', 'B6', 'B7'):
        a, z = pads['U20.6' if pin.endswith('7') else 'U20.7'], pads['J3.' + pin]
        try:
            lengths[pin] = round(shortest(graph, node(a.GetNetname(), xy(a.GetPosition())),
                                         node(z.GetNetname(), xy(z.GetPosition()))), 6)
        except ValueError as exc:
            failures.append(str(exc))
    final = {str(q): sha(q) for q in (board_path, project_path)}
    if initial != final:
        raise RuntimeError('PCB or project changed during the audit; rerun against a stable snapshot')
    return {'scope': __doc__, 'source_sha256': initial, 'source_sha256_after': final,
            'status': 'FAIL' if failures else 'PASS',
            'failures': failures, 'passed': not failures, 'polarity': polarity,
            'native_endpoint_groups': physical, 'D2_ground_to_J1_connected': ground_connected,
            'data_vias': vias, 'unsupported_geometry': unsupported, 'data_track_count': len(segments),
            'USB_netclass': klass, 'USB_pattern_matches': sorted(matches),
            'ground_reference': {'layer': 'In1.Cu', 'sample_spacing_mm': .05,
                                 'side_offsets_mm': [-.25, 0, .25], 'samples': samples, 'missing': missing},
            'centerline_lengths_mm': lengths,
            'orientation_skew_mm': {side: round(abs(lengths[side + '6'] - lengths[side + '7']), 6)
                                    for side in ('A', 'B') if side + '6' in lengths and side + '7' in lengths},
            'limitations': ['Sampling does not prove continuous coverage between samples or electrical return quality.',
                            'Length includes copper centres and resistor pad spans; excludes package/connector metal.',
                            'No impedance, tolerance, USB compliance, or manufacturing qualification.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', type=Path, default=HW / 'ecp5-module/ecp5-module.kicad_pcb')
    parser.add_argument('--output', type=Path, default=Path(os.environ.get('KICAD_AGENT_CHECKS_DIR', HW.parents[1] / 'build/boards/checks')) / 'usb-geometry.json')
    args = parser.parse_args()
    if args.output.resolve() in (args.board.resolve(), args.board.with_suffix('.kicad_pro').resolve()):
        parser.error('The report output must not replace the PCB or project')
    try:
        result = audit(args.board.resolve())
    except Exception as exc:
        result = {'scope': __doc__, 'status': 'CHECK_ERROR', 'passed': False,
                  'error': str(exc), 'failures': []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({k: result[k] for k in ('status', 'passed', 'failures', 'error') if k in result}, indent=2))
    return 2 if result['status'] == 'CHECK_ERROR' else (0 if result['passed'] else 1)


if __name__ == '__main__':
    sys.exit(main())
