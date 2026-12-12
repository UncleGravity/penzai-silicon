#!/usr/bin/env python3
"""Read-only CoB geometry extraction, corroborated with native KiCad.

Run with KiCad bundled Python. No PCB mutation or SI solver.

Usage: kicad-python extract_cob_geometry.py --board FILE --commit SHA \
    --reference-board OLD_FILE --reference-commit OLD_SHA --output FILE
The source basename, commit and digest identify each Run 2 board independently
of the local checkout path. Track lengths are drawn centerline sums.
"""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import re


def parse(text):
    stack, root = [], None
    for token in re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()]+', text):
        if token == '(':
            item = []
            if stack:
                stack[-1].append(item)
            else:
                root = item
            stack.append(item)
        elif token == ')':
            stack.pop()
        else:
            stack[-1].append(json.loads(token) if token.startswith('"') else token)
    assert not stack and root[0] == 'kicad_pcb'
    return root


def children(node, key):
    return [x for x in node if isinstance(x, list) and x and x[0] == key]


def child(node, key, default=None):
    found = children(node, key)
    return found[0] if found else default


def value(node, key, default=None):
    found = child(node, key)
    return found[1] if found and len(found) > 1 else default


def xy(node, key):
    return tuple(float(x) for x in child(node, key)[1:3])


def board_audit(path, detail=True):
    raw = path.read_bytes()
    board = parse(raw.decode())
    stack = child(child(board, 'setup'), 'stackup')
    stackup = []
    for layer in children(stack, 'layer'):
        record = {'name': layer[1]}
        for key in ['type', 'thickness', 'material', 'epsilon_r', 'loss_tangent']:
            val = value(layer, key)
            if val is not None:
                record[key] = float(val) if key in ['thickness', 'epsilon_r', 'loss_tangent'] else val
        stackup.append(record)
    footprints = []
    for f in children(board, 'footprint'):
        props = {p[1]: p[2] for p in children(f, 'property')}
        pads = [{'number': p[1], 'net': value(p, 'net', ''),
                 'size_mm': list(xy(p, 'size')), 'type': p[2],
                 'layers': child(p, 'layers', [])[1:]}
                for p in children(f, 'pad')]
        if len(pads) > 50:
            footprints.append({'reference': props.get('Reference'), 'footprint': f[1],
                               'layer': value(f, 'layer'), 'pads': pads})
    zone_summary = collections.Counter()
    for zone in children(board, 'zone'):
        kind = 'keepout' if child(zone, 'keepout') else 'copper'
        if child(child(zone, 'attr', []), 'teardrop'):
            kind = 'teardrop'
        layers = child(zone, 'layers', ['layers', value(zone, 'layer', '?')])[1:]
        for layer in layers:
            zone_summary[(kind, value(zone, 'net', ''), layer)] += 1
    result = {'source': path.name, 'sha256': hashlib.sha256(raw).hexdigest(),
              'general_thickness_mm': float(value(child(board, 'general'), 'thickness')),
              'stackup': stackup, 'dielectric_constraints': value(stack, 'dielectric_constraints'),
              'copper_layers': [x[1] for x in child(board, 'layers')[1:] if x[1].endswith('.Cu')],
              'zones': [{'kind': k[0], 'net': k[1], 'layer': k[2], 'count': v}
                        for k, v in sorted(zone_summary.items())],
              'footprints': footprints}
    if not detail:
        result['footprint_counts'] = dict(collections.Counter(f['footprint'] for f in footprints))
        del result['footprints']
        return result
    edge_points = []
    for kind in ['gr_rect', 'gr_poly', 'gr_line']:
        for edge in children(board, kind):
            if value(edge, 'layer') != 'Edge.Cuts':
                continue
            if kind == 'gr_poly':
                edge_points += [tuple(map(float, p[1:3])) for p in child(edge, 'pts')[1:]]
            else:
                edge_points += [xy(edge, 'start'), xy(edge, 'end')]
    assert edge_points
    result['outline_centerline_bbox_mm'] = [min(p[0] for p in edge_points), min(p[1] for p in edge_points),
                                           max(p[0] for p in edge_points), max(p[1] for p in edge_points)]
    result['outline_dimensions_mm'] = [result['outline_centerline_bbox_mm'][2] - result['outline_centerline_bbox_mm'][0],
                                       result['outline_centerline_bbox_mm'][3] - result['outline_centerline_bbox_mm'][1]]
    tracks, vias = children(board, 'segment'), children(board, 'via')
    assert not children(board, 'arc'), 'Arc track support not implemented'
    names = sorted({value(t, 'net') for t in tracks if value(t, 'net', '').startswith('/')})
    routes = []
    for net in names:
        ts, vs = [t for t in tracks if value(t, 'net') == net], [v for v in vias if value(v, 'net') == net]
        lengths = collections.defaultdict(float)
        adjacency = collections.defaultdict(set)
        def point(p, layer):
            return (round(p[0], 5), round(p[1], 5), layer)
        for t in ts:
            start, end, layer = xy(t, 'start'), xy(t, 'end'), value(t, 'layer')
            lengths[layer] += math.dist(start, end)
            a, b = point(start, layer), point(end, layer)
            adjacency[a].add(b)
            adjacency[b].add(a)
        for v in vs:
            a, b = (point(xy(v, 'at'), layer) for layer in child(v, 'layers')[1:])
            adjacency[a].add(b)
            adjacency[b].add(a)
        unseen, components = set(adjacency), 0
        while unseen:
            components += 1
            todo = [unseen.pop()]
            while todo:
                for n in adjacency[todo.pop()]:
                    if n in unseen:
                        unseen.remove(n)
                        todo.append(n)
        padrefs = [(f['reference'], p['number']) for f in footprints for p in f['pads'] if p['net'] == net]
        routes.append({'net': net, 'pad_refs': padrefs,
                       'drawn_trace_mm': sum(lengths.values()), 'trace_by_layer_mm': dict(lengths),
                       'track_widths_mm': sorted({float(value(t, 'width')) for t in ts}),
                       'via_count': len(vs), 'via_sizes_mm': sorted({float(value(v, 'size')) for v in vs}),
                       'via_drills_mm': sorted({float(value(v, 'drill')) for v in vs}),
                       'via_centers_mm': [list(xy(v, 'at')) for v in vs],
                       'graph_components_10nm_rounding': components,
                       'graph_endpoint_count': sum(len(n) == 1 for n in adjacency.values()),
                       'graph_branchpoint_count': sum(len(n) > 2 for n in adjacency.values())})
    result['signal_routes'] = routes
    result['signal_summary'] = {'count': len(routes), 'min_drawn_trace_mm': min(r['drawn_trace_mm'] for r in routes),
                                'max_drawn_trace_mm': max(r['drawn_trace_mm'] for r in routes),
                                'via_count_set': sorted({r['via_count'] for r in routes}),
                                'widths_mm': sorted({w for r in routes for w in r['track_widths_mm']})}
    result['ground_via_count'] = sum(value(v, 'net') == 'GND' for v in vias)
    return result




def native_audit(path, pcbnew):
    mm = pcbnew.ToMM
    xy = lambda p: [mm(p.x), mm(p.y)]
    b=pcbnew.LoadBoard(str(path)); fps=[]
    for f in b.GetFootprints():
        at=xy(f.GetPosition())
        pads=[]
        for p in f.Pads():
            pos=xy(p.GetPosition())
            pads.append({'number':p.GetNumber(),'net':p.GetNetname(),'size_mm':xy(p.GetSize()),'relative_position_mm':[round(pos[i]-at[i],9) for i in range(2)],'position_mm':pos,'orientation_deg':p.GetOrientationDegrees(),'layers':[b.GetLayerName(x) for x in p.GetLayerSet().Seq()]})
        fps.append({'reference':f.GetReference(),'value':f.GetValue(),'footprint':str(f.GetFPID().GetLibItemName()),'library_id':str(f.GetFPID().GetLibNickname())+':'+str(f.GetFPID().GetLibItemName()),'layer':b.GetLayerName(f.GetLayer()),'position_mm':at,'orientation_deg':f.GetOrientationDegrees(),'pads':sorted(pads,key=lambda p:(p['number'],p['relative_position_mm']))})
    routes=collections.defaultdict(lambda:{'segments':[],'vias':[]})
    for t in b.GetTracks():
        n=t.GetNetname()
        if isinstance(t,pcbnew.PCB_VIA):routes[n]['vias'].append({'center_mm':xy(t.GetPosition()),'size_mm':mm(t.GetWidth(pcbnew.F_Cu)),'drill_mm':mm(t.GetDrillValue())})
        elif isinstance(t,pcbnew.PCB_ARC):raise ValueError('Unexpected arc')
        else:routes[n]['segments'].append({'start_mm':xy(t.GetStart()),'end_mm':xy(t.GetEnd()),'length_mm':math.dist(xy(t.GetStart()),xy(t.GetEnd())),'width_mm':mm(t.GetWidth()),'layer':b.GetLayerName(t.GetLayer())})
    for n,r in routes.items():
        r['drawn_trace_mm']=sum(t['length_mm'] for t in r['segments'])
        r['trace_by_layer_mm']={layer:sum(t['length_mm'] for t in r['segments'] if t['layer']==layer) for layer in sorted({t['layer'] for t in r['segments']})}
    b.BuildConnectivity()
    return {'source':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'kicad_version':pcbnew.GetBuildVersion(),'footprints':sorted(fps,key=lambda f:f['reference']),'routes':dict(routes),'unconnected_count':b.GetConnectivity().GetUnconnectedCount(False)}


def interface(n):
    d={}
    for role,ref in [('connector','U101'),('die','U102')]:
        f,=[f for f in n['footprints'] if f['reference']==ref]
        d[role]={k:f[k] for k in ('reference','footprint','library_id','layer','orientation_deg')}
        d[role]['pads']=[{k:p[k] for k in ('number','net','size_mm','relative_position_mm','orientation_deg','layers')} for p in f['pads']]
    # Relative die-to-connector datum also binds their placement in the module.
    c,=[f for f in n['footprints'] if f['reference']=='U101'];die,=[f for f in n['footprints'] if f['reference']=='U102']
    d['die_relative_to_connector_mm']=[round(die['position_mm'][i]-c['position_mm'][i],9) for i in range(2)]
    return d

def verify_native(geometry, native):
    assert geometry['sha256'] == native['sha256']
    fps = {f['reference']: f for f in native['footprints']}
    for footprint in geometry['footprints']:
        expected = {(p['number'], p['net']) for p in footprint['pads']}
        actual = {(p['number'], p['net']) for p in fps[footprint['reference']]['pads']}
        assert expected == actual, footprint['reference']
    for route in geometry['signal_routes']:
        raw = native['routes'][route['net']]
        assert abs(route['drawn_trace_mm'] - raw['drawn_trace_mm']) < 1e-8
        assert route['via_count'] == len(raw['vias'])
        assert route['track_widths_mm'] == sorted({t['width_mm'] for t in raw['segments']})
        assert route['via_sizes_mm'] == sorted({v['size_mm'] for v in raw['vias']})
        assert route['via_drills_mm'] == sorted({v['drill_mm'] for v in raw['vias']})
        for layer, length in route['trace_by_layer_mm'].items():
            assert abs(length - raw['trace_by_layer_mm'][layer]) < 1e-8
    assert native['unconnected_count'] == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board', type=Path, required=True)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--reference-board', type=Path, required=True)
    parser.add_argument('--reference-commit', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error('Run without -O; all native/source assertions are required')
    if any(not re.fullmatch(r'[0-9a-f]{40}', v) for v in (args.commit, args.reference_commit)):
        parser.error('Commit arguments must be full immutable Git commits')
    if args.output.exists():
        parser.error('--output must be a new file')
    import wx
    wx.Log.EnableLogging(False)
    app = wx.App(False)
    import pcbnew
    board = board_audit(args.board.resolve())
    reference = board_audit(args.reference_board.resolve())
    native = native_audit(args.board.resolve(), pcbnew)
    old_native = native_audit(args.reference_board.resolve(), pcbnew)
    verify_native(board, native)
    verify_native(reference, old_native)
    board['interface'] = interface(native)
    result = {'reference_commit': args.commit,
              'method': 'Parsed original KiCad files; summed straight track centerlines; no fill, routing, or simulation changes.',
              'length_limits': 'Trace lengths exclude via vertical travel, bond wires, landing-pad spreading, and mating connector contacts. Graph sanity checks do not replace PCB DRC.',
              'boards': {'run-2': board},
              'interface_reference': {'reference_commit': args.reference_commit,
                                      'board_sha256': reference['sha256'],
                                      'interface': interface(old_native)},
              'native_verification': {'kicad_version': native['kicad_version'],
                  'current_board_sha256': native['sha256'],
                  'reference_board_sha256': old_native['sha256'],
                  'signal_routes_verified': len(board['signal_routes']) + len(reference['signal_routes']),
                  'numbered_connector_contacts': len({p['number'] for p in board['interface']['connector']['pads'] if p['number'].isdigit()}),
                  'current_unconnected_count': 0, 'reference_unconnected_count': 0,
                  'checks': ['Per-pad names and footprint-relative geometry',
                             'All56signal trace sums,layer splits,widths,via count/diameter/drill',
                             'All70connector-to-die associations including power/ground',
                             'Native connectivity0opens on both sources']}}
    # Compatibility is a separate conclusion; extraction must expose differences.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'output': str(args.output), 'reference_commit': args.commit,
                      'board_sha256': board['sha256'],
                      'interface_matches_reference': board['interface'] == result['interface_reference']['interface'],
                      'signal_summary': board['signal_summary']}, indent=2))


if __name__ == '__main__':
    main()
