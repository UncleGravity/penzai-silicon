#!/usr/bin/env python3
"""Read-only routing geometry and inventory audit of a saved KiCad PCB.

Run with KiCad Python. PASS/REVIEW exit 0, invalid geometry or duplicate copper
UUIDs FAIL exits 1,
incomplete CHECK_ERROR exits 2. Review flags are prompts for engineering
judgment, not electrical violations. Native DRC remains authoritative.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import sys

from runtime import atomic_json, checks_dir

HW = Path(__file__).resolve().parents[1]
TOLERANCE_MM = .001


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def octolinear_error(start, end):
    """Endpoint displacement normal to the nearest 0/45/90 degree line."""
    dx, dy = (abs(end[i] - start[i]) for i in (0, 1))
    return min(dx, dy, abs(dx - dy) / math.sqrt(2))


def on_segment(point, start, end):
    """Centreline topology uses native precision, not the style tolerance."""
    length = math.dist(start, end)
    if length < 1e-9:
        return math.dist(point, start) < 1e-9
    cross = abs((point[0] - start[0]) * (end[1] - start[1]) -
                (point[1] - start[1]) * (end[0] - start[0]))
    dot = sum((point[i] - start[i]) * (end[i] - start[i]) for i in (0, 1))
    return cross / length < 1e-6 and -1e-9 <= dot <= length * length + 1e-9


def key(layer, point):
    return (layer, round(point[0], 6), round(point[1], 6))


def segment_reviews(segments, anchors):
    """Only unanchored, two-track endpoint joins are simplification candidates."""
    result, ends = [], defaultdict(list)
    for row in segments:
        length = math.dist(row['start'], row['end'])
        deviation = octolinear_error(row['start'], row['end'])
        if deviation > TOLERANCE_MM:
            result.append({'kind': 'non_octolinear', 'net': row['net'],
                           'uuid': row['uuid'], 'layer': row['layer'],
                           'start_mm': row['start'], 'end_mm': row['end'],
                           'length_mm': round(length, 6),
                           'deviation_mm': round(deviation, 6),
                           'inside_same_pad': row.get('inside_same_pad', [])})
        for end, other in ((row['start'], row['end']), (row['end'], row['start'])):
            ends[key(row['layer'], end)].append((row, other))
    for point, entries in ends.items():
        if len(entries) != 2 or point in anchors:
            continue
        (a, x), (b, y) = entries
        if a['net'] != b['net']:
            continue
        # A third track crossing the join is an electrical branch, even when
        # that third track has no stored endpoint here.
        if any(q['uuid'] not in (a['uuid'], b['uuid']) and q['net'] == a['net'] and
               q['layer'] == a['layer'] and on_segment(point[1:], q['start'], q['end'])
               for q in segments):
            continue
        u, v = ([other[i] - point[i + 1] for i in (0, 1)] for other in (x, y))
        lengths = math.hypot(*u), math.hypot(*v)
        if min(lengths) < 1e-9:
            continue
        cosine = sum(u[i] * v[i] for i in (0, 1)) / math.prod(lengths)
        if cosine < -1 + 1e-10:
            if a['width_mm'] != b['width_mm']:
                continue
            kind = 'collinear_join'
        elif cosine > 1e-8:
            kind = 'backtracking_turn'
        else:
            continue
        result.append({'kind': kind, 'net': a['net'], 'uuids': [a['uuid'], b['uuid']],
                       'layer': a['layer'], 'at_mm': list(point[1:]),
                       'turn_degrees': round(math.degrees(math.acos(max(-1, min(1, -cosine)))), 3)})
    return result


def simple_path(segments, vias, pads, zone_present=False, unsupported=False):
    """Measure only an unbranched two-pad chain; never score summed branches.

    Pad contacts come from native HitTest. Interior crossings/T joins are
    deliberately skipped rather than approximated as a simpler topology.
    Via barrel length is excluded; this is a planar route-efficiency metric.
    """
    if len(pads) != 2:
        return {'skipped': 'requires exactly two physical pads'}
    if zone_present or unsupported:
        return {'skipped': 'net contains zone or unsupported copper geometry'}
    if not segments:
        return {'skipped': 'no track segments'}
    graph = defaultdict(dict)
    def edge(a, b, length):
        if a != b:
            graph[a][b] = min(length, graph[a].get(b, math.inf))
            graph[b][a] = min(length, graph[b].get(a, math.inf))
    points = set()
    for row in segments:
        a, b = key(row['layer'], row['start']), key(row['layer'], row['end'])
        edge(a, b, math.dist(row['start'], row['end']))
        points.update((a, b))
    for via in vias:
        touching = [q for q in points if q[0] in via['layers'] and q[1:] == tuple(via['at_mm'])]
        if not touching:
            return {'skipped': 'via is not attached at a track endpoint'}
        for a, b in zip(touching, touching[1:]):
            edge(a, b, 0.)
    for row in segments:
        if any(q[0] == row['layer'] and q[1:] not in (tuple(row['start']), tuple(row['end'])) and
               on_segment(q[1:], row['start'], row['end']) for q in points):
            return {'skipped': 'interior centreline junction'}
    # Crossings without endpoints are also branches. Detect these explicitly;
    # broad copper contact and native electrical connectivity remain DRC scope.
    for i, a in enumerate(segments):
        for b in segments[i + 1:]:
            if a['layer'] != b['layer']:
                continue
            u = [a['end'][k] - a['start'][k] for k in (0, 1)]
            v = [b['end'][k] - b['start'][k] for k in (0, 1)]
            cross = u[0] * v[1] - u[1] * v[0]
            if abs(cross) < 1e-12:
                continue
            d = [b['start'][k] - a['start'][k] for k in (0, 1)]
            t = (d[0] * v[1] - d[1] * v[0]) / cross
            s = (d[0] * u[1] - d[1] * u[0]) / cross
            if 1e-8 < t < 1 - 1e-8 and 1e-8 < s < 1 - 1e-8:
                return {'skipped': 'interior centreline crossing'}
    for pad in pads:
        node = ('pad', pad['uuid'])
        for point in pad['contacts']:
            point = tuple(point)
            if point in points:
                edge(node, point, math.dist(pad['at_mm'], point[1:]))
        if node not in graph:
            return {'skipped': 'pad has no track-end contact'}
    start, end = (('pad', q['uuid']) for q in pads)
    if any(len(neighbors) != (1 if node in (start, end) else 2)
           for node, neighbors in graph.items()):
        return {'skipped': 'branched, looped, or incomplete track chain'}
    previous, current, visited, length = None, start, set(), 0.
    while current != end:
        if current in visited:
            return {'skipped': 'looped track chain'}
        visited.add(current)
        candidates = [(n, distance) for n, distance in graph[current].items() if n != previous]
        if len(candidates) != 1:
            return {'skipped': 'incomplete track chain'}
        following, distance = candidates[0]
        previous, current, length = current, following, length + distance
    visited.add(end)
    if len(visited) != len(graph):
        return {'skipped': 'disconnected additional copper'}
    dx, dy = (abs(pads[1]['at_mm'][i] - pads[0]['at_mm'][i]) for i in (0, 1))
    minimum = max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)
    if minimum < TOLERANCE_MM:
        return {'skipped': 'coincident pad centres'}
    return {'pads': [q['name'] for q in pads], 'planar_length_mm': round(length, 6),
            'octolinear_lower_bound_mm': round(minimum, 6),
            'ratio': round(length / minimum, 4), 'excess_mm': round(length - minimum, 6)}


def audit(board_path):
    initial = sha(board_path)
    import pcbnew as p
    import wx
    app = wx.App(False)
    board = p.LoadBoard(str(board_path))
    if board is None:
        raise RuntimeError('Native board loader returned no board')
    xy = lambda q: [round(p.ToMM(q.x), 6), round(p.ToMM(q.y), 6)]
    uid = lambda q: q.m_Uuid.AsString()
    segments, vias, others, pads = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    copper_ids = defaultdict(list)
    failures, review = [], []
    layers = [layer for layer in board.GetEnabledLayers().Seq() if p.IsCopperLayer(layer)]
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetCode() > 0 and pad.GetNumber():
                pads[pad.GetNetname()].append((pad, {'uuid': uid(pad), 'name': fp.GetReference() + '.' + pad.GetNumber(),
                    'at_mm': xy(pad.GetPosition()), 'contacts': []}))
    for item in board.GetTracks():
        net, kind = item.GetNetname(), item.GetClass()
        copper_ids[uid(item)].append({'native_kind': kind, 'net': net,
                                     'at_mm': xy(item.GetPosition())})
        if kind == 'PCB_VIA':
            vias[net].append({'uuid': uid(item), 'at_mm': xy(item.GetPosition()),
                'diameters_mm': sorted({p.ToMM(item.GetWidth(layer)) for layer in layers if item.IsOnLayer(layer)}),
                'drill_mm': p.ToMM(item.GetDrillValue()),
                'layers': [board.GetLayerName(layer) for layer in layers if item.IsOnLayer(layer)]})
        elif kind == 'PCB_TRACK':
            row = {'uuid': uid(item), 'net': net, 'start': xy(item.GetStart()), 'end': xy(item.GetEnd()),
                   'width_mm': p.ToMM(item.GetWidth()), 'layer': board.GetLayerName(item.GetLayer())}
            contacts = []
            for pad, data in pads[net]:
                if not pad.IsOnLayer(item.GetLayer()):
                    continue
                both = True
                for point, vector in ((row['start'], item.GetStart()), (row['end'], item.GetEnd())):
                    hit = pad.HitTest(vector)
                    both &= hit
                    if hit:
                        data['contacts'].append(key(row['layer'], point))
                if both:
                    contacts.append(data['name'])
            row['inside_same_pad'] = contacts
            segments[net].append(row)
            if math.dist(row['start'], row['end']) < 1e-9 or row['width_mm'] <= 0:
                failures.append({'kind': 'invalid_track_geometry', 'net': net, 'uuid': uid(item),
                                 'zero_length': row['start'] == row['end'], 'width_mm': row['width_mm']})
        else:
            others[net].append({'uuid': uid(item), 'kind': kind})
    duplicate_ids = {identity: items for identity, items in copper_ids.items() if len(items) > 1}
    for identity, items in sorted(duplicate_ids.items()):
        failures.append({'kind': 'duplicate_track_via_uuid', 'uuid': identity,
                         'count': len(items), 'items': items})
    zone_nets = {z.GetNetname() for z in board.Zones() if not z.GetIsRuleArea()}
    nets = []
    for net in sorted(set(segments) | set(vias) | set(pads) | set(others)):
        net_pads = [data for pad, data in pads[net]]
        anchors = {tuple(point) for pad in net_pads for point in pad['contacts']}
        anchors.update(key(layer, via['at_mm']) for via in vias[net] for layer in via['layers'])
        review.extend(segment_reviews(segments[net], anchors))
        for item in others[net]:
            review.append(dict(item, kind='curved_or_unsupported_copper', native_kind=item['kind'], net=net))
        path = simple_path(segments[net], vias[net], net_pads, net in zone_nets, bool(others[net]))
        if path.get('ratio', 0) > 1.5 and path['excess_mm'] > 2:
            review.append({'kind': 'detour_candidate', 'net': net, **path})
        nets.append({'net': net, 'physical_pads': len(net_pads), 'track_segments': len(segments[net]),
                     'track_length_mm': round(sum(math.dist(q['start'], q['end']) for q in segments[net]), 6),
                     'widths_mm': sorted({q['width_mm'] for q in segments[net]}),
                     'layers': sorted({q['layer'] for q in segments[net]}), 'vias': vias[net],
                     'simple_path': path})
    final = sha(board_path)
    if initial != final:
        raise RuntimeError('PCB changed during the audit; rerun against a stable saved board')
    return {'schema_version': 1, 'scope': __doc__, 'board': str(board_path),
            'source_sha256': initial, 'source_sha256_after': final,
            'status': 'FAIL' if failures else ('REVIEW' if review else 'PASS'), 'passed': not failures,
            'tolerance_mm': TOLERANCE_MM, 'failures': failures, 'review': review,
            'counts': {'segments': sum(map(len, segments.values())), 'vias': sum(map(len, vias.values())),
                       'duplicate_track_via_uuids': len(duplicate_ids),
                       'extra_uuid_occurrences': sum(len(items) - 1 for items in duplicate_ids.values()),
                       'review': dict(Counter(q['kind'] for q in review)), 'failures': len(failures)},
            'nets': nets,
            'limitations': ['Review candidates may be intentional; no automatic rerouting or electrical sign-off.',
                'Track-length inventory includes straight tracks only; vias and other copper are listed separately.',
                'Detour ratios use only complete, simple two-pad centreline chains; branches and zones are skipped.',
                'Detour bounds ignore obstacles and via barrel length; pad-centre entry spans are included.',
                'No power-current, impedance, timing, bus-spacing, reference-plane or return-via certification.',
                'Use native DRC/connectivity checks and visual electrical review alongside this report.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', type=Path, default=HW / 'ecp5-module/ecp5-module.kicad_pcb')
    parser.add_argument('--output', type=Path, default=checks_dir() / 'routing.json')
    args = parser.parse_args()
    protected = {args.board.resolve()} | {args.board.with_suffix(suffix).resolve()
                               for suffix in ('.kicad_pcb', '.kicad_pro', '.kicad_dru', '.kicad_sch')}
    if args.output.resolve() in protected:
        parser.error('The report output must not replace design files')
    try:
        result = audit(args.board.resolve())
    except Exception as exc:
        result = {'schema_version': 1, 'status': 'CHECK_ERROR', 'passed': False,
                  'error': str(exc), 'failures': [], 'review': []}
    atomic_json(args.output, result)
    print(json.dumps({k: result[k] for k in ('status', 'counts', 'error') if k in result}, indent=2))
    return 2 if result['status'] == 'CHECK_ERROR' else (0 if result['passed'] else 1)


if __name__ == '__main__':
    sys.exit(main())
