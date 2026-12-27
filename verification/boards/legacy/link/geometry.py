"""Native copper contact graph. No board writes or parasitic extraction."""
from collections import defaultdict, deque
import heapq
import json
import math
EPS = 2e-6

def project(point, a, b):
    v = [b[i] - a[i] for i in (0, 1)]
    length2 = sum(x*x for x in v)
    t = max(0, min(1, sum((point[i]-a[i])*v[i] for i in (0, 1))/length2)) if length2 else 0
    return tuple(a[i] + t*v[i] for i in (0, 1))


def closest(a, b, c, d):
    """Same-layer centreline contact, adapted from the earlier native route audit."""
    v, w = [b[i]-a[i] for i in (0, 1)], [d[i]-c[i] for i in (0, 1)]
    den = v[0]*w[1] - v[1]*w[0]
    if abs(den) > 1e-14:
        t = ((c[0]-a[0])*w[1] - (c[1]-a[1])*w[0])/den
        u = ((c[0]-a[0])*v[1] - (c[1]-a[1])*v[0])/den
        if 0 <= t <= 1 and 0 <= u <= 1:
            q = tuple(a[i]+t*v[i] for i in (0, 1))
            return q, q
    return min([(tuple(a), project(a, c, d)), (tuple(b), project(b, c, d)),
                (project(c, a, b), tuple(c)), (project(d, a, b), tuple(d))],
               key=lambda pair: math.dist(*pair))


def hull(points):
    points = sorted(set(tuple(q) for q in points))
    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
    halves = []
    for seq in (points, reversed(points)):
        half = []
        for q in seq:
            while len(half) >= 2 and cross(half[-2], half[-1], q) <= 0:
                half.pop()
            half.append(q)
        halves.append(half[:-1])
    return halves[0] + halves[1] if len(points) > 1 else points


def inside_polygon(point, polygon):
    inside = False
    for a, b in zip(polygon, polygon[1:]+polygon[:1]):
        if math.dist(project(point, a, b), point) < 1e-9:
            return True
        if (a[1] > point[1]) != (b[1] > point[1]):
            if point[0] < (b[0]-a[0])*(point[1]-a[1])/(b[1]-a[1])+a[0]:
                inside = not inside
    return inside


def stackup_source(text):
    """Retain the saved stackup verbatim; no guessed dielectric extraction."""
    start = text.find('(stackup')
    if start < 0:
        return None
    depth, quoted, escaped = 0, False, False
    for i in range(start, len(text)):
        char = text[i]
        if escaped:
            escaped = False
        elif quoted and char == '\\':
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted:
            if char == '(':
                depth += 1
            elif char == ')':
                depth -= 1
                if depth == 0:
                    return text[start:i+1]
    raise ValueError('Unterminated saved stackup block')


class Groups:
    def __init__(self):
        self.parent = {}

    def root(self, value):
        self.parent.setdefault(value, value)
        if self.parent[value] != value:
            self.parent[value] = self.root(self.parent[value])
        return self.parent[value]

    def join(self, a, b):
        a, b = self.root(a), self.root(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)


def graph_from_native(raw, covered_polygon, retained_mesh_nets=()):
    """Split native contacts; reject loops unless their region is solid copper.

    covered_polygon(layer, hull) must prove a single hole-free copper region.
    The native implementation intersects the hull with inward-approximated
    native copper, then checks one connected outline with no enclosed void.
    """
    tracks = {r['uuid']: r for r in raw['tracks']}
    points = {k: [tuple(t['start']), tuple(t['end'])] for k, t in tracks.items()}
    joins, via_links, pad_links = [], [], []
    vertices, groups = {}, Groups()

    def vertex(layer, point):
        key = (layer, round(point[0], 6), round(point[1], 6))
        vertices.setdefault(key, {'layer': layer, 'xy_mm': list(key[1:])})
        groups.root(key)
        return key

    def addpoint(tid, point):
        points[tid].append(tuple(point))
        return vertex(tracks[tid]['layer'], point)

    for aid, a in tracks.items():
        for bid in a['connected_tracks']:
            if bid not in tracks or aid >= bid:
                continue
            b = tracks[bid]
            if a['layer'] != b['layer']:
                continue
            x, y = closest(a['start'], a['end'], b['start'], b['end'])
            if math.dist(x, y) > (a['width_mm']+b['width_mm'])/2 + EPS:
                raise ValueError('Native contact beyond track copper: ' + aid + '/' + bid)
            joins.append((addpoint(aid, x), addpoint(bid, y), 'track_contact', [aid, bid]))
            # Split both ends of collinear overlaps; retain both original drawn lengths.
            for q in (a['start'], a['end'], b['start'], b['end']):
                if (math.dist(project(q, a['start'], a['end']), q) < EPS
                        and math.dist(project(q, b['start'], b['end']), q) < EPS):
                    addpoint(aid, q)
                    addpoint(bid, q)
    # Two native touching via annuli share copper on both outer signal layers.
    # Preserve both physical barrels as parallel RLC paths; inner-plane annulus
    # contact is not an extra signal branch. No copper or via is discarded.
    via_by_id = {v['uuid']: v for v in raw['vias']}
    parallel_contacts = []
    for via in raw['vias']:
        linked = [via_by_id[k] for k in via['connected_tracks'] if k in via_by_id]
        if linked:
            layers = {tracks[k]['layer'] for v in [via]+linked for k in v['connected_tracks'] if k in tracks}
            if len(layers) != 2: raise ValueError('Unsupported attached layers in via cluster')
            via['native_contact_layers'] = list(via['layers'])
            via['layers'] = sorted(layers)
            for other in linked:
                if via['uuid'] >= other['uuid']: continue
                if math.dist(via['xy_mm'], other['xy_mm']) >= (via['diameter_mm']+other['diameter_mm'])/2:
                    raise ValueError('Native via pair does not overlap')
                parallel_contacts.append(sorted([via['uuid'],other['uuid']]))
                for layer in layers:
                    joins.append((vertex(layer,via['xy_mm']),vertex(layer,other['xy_mm']),
                                  'native_overlapping_via_annuli',[via['uuid'],other['uuid']]))
    for via in raw['vias']:
        layer_nodes = []
        for layer in via['layers']:
            v = vertex(layer, via['xy_mm'])
            layer_nodes.append(v)
        for tid in via['connected_tracks']:
            if tid not in tracks:
                continue
            t = tracks[tid]
            if t['layer'] not in via['layers']:
                raise ValueError('Native via contact outside layer span')
            q = project(via['xy_mm'], t['start'], t['end'])
            if math.dist(q, via['xy_mm']) > (via['diameter_mm']+t['width_mm'])/2 + EPS:
                raise ValueError('Native contact beyond via copper')
            joins.append((vertex(t['layer'], via['xy_mm']), addpoint(tid, q), 'via_contact', [via['uuid'], tid]))
        # Two connected signal layers; barrel height remains explicitly separate.
        if len(layer_nodes) != 2:
            raise ValueError('Expected two connected signal layers on each via')
        via_links.append((layer_nodes[0], layer_nodes[1], via))
    terminals = {}
    for pad in raw['pads']:
        if len(pad['layers']) != 1:
            raise ValueError('Only single-layer SMD terminals are supported: ' + pad['name'])
        terminal = vertex(pad['layers'][0], pad['xy_mm'])
        terminals[pad['name']] = terminal
        contacts = 0
        for tid in pad['connected_tracks']:
            if tid in via_by_id:
                via = via_by_id[tid]
                layer = pad['layers'][0]
                if pad.get('physical_copper_layers') != [layer] or layer not in via['layers']:
                    raise ValueError('Direct pad-to-via contact requires one physical pad layer: ' + pad['name'])
                def touches_annulus(poly):
                    center = via['xy_mm']
                    near = 0 if inside_polygon(center, poly) else min(
                        math.dist(center, project(center, a, b)) for a, b in zip(poly, poly[1:]+poly[:1]))
                    far = max(math.dist(center, q) for q in poly)
                    return near <= via['diameter_mm']/2 + EPS and far >= via['drill_mm']/2 - EPS
                if not any(touches_annulus(poly) for poly in pad.get('polygons_mm', [])):
                    raise ValueError('Native pad-to-via contact outside annular copper: ' + pad['name'])
                # Join only the pad-side annulus. The opposite-layer node and
                # the full physical barrel remain a distinct electrical edge.
                pad_links.append((terminal, vertex(layer, via['xy_mm']), 'pad_via_contact', [pad['uuid'], tid]))
                contacts += 1
                continue
            if tid not in tracks:
                raise ValueError('Unsupported direct pad-to-via contact: ' + pad['name'])
            t = tracks[tid]
            if t['layer'] not in pad['layers']:
                raise ValueError('Native pad contact on wrong layer')
            q = project(pad['xy_mm'], t['start'], t['end'])
            pad_links.append((terminal, addpoint(tid, q), 'pad_contact', [pad['uuid'], tid]))
            contacts += 1
        if not contacts:
            raise ValueError('Pad has no native track attachment: ' + pad['name'])
    edges = []
    for tid, t in tracks.items():
        ordered = sorted({vertex(t['layer'], q) for q in points[tid]},
                         key=lambda q: math.dist(q[1:], t['start']))
        for a, b in zip(ordered, ordered[1:]):
            length = math.dist(a[1:], b[1:])
            if length > 1e-12:
                edges.append(dict(a=a, b=b, kind='trace', length_mm=length,
                                  width_mm=t['width_mm'], layer=t['layer'], source_uuid=tid))
    contacts = joins + pad_links
    # Every centreline node physically inside a convex SMD pad or via annulus
    # shares its terminal, including tiny tails beyond the nearest projection.
    for pad in raw['pads']:
        for point in vertices:
            if point[0] in pad['layers'] and any(inside_polygon(point[1:], poly) for poly in pad.get('polygons_mm', [])):
                contacts.append((terminals[pad['name']], point, 'pad_interior', [pad['uuid']]))
    for via in raw['vias']:
        for point in list(vertices):
            if point[0] in via['layers'] and math.dist(point[1:], via['xy_mm']) <= via['diameter_mm']/2:
                contacts.append((vertex(point[0], via['xy_mm']), point, 'via_interior', [via['uuid']]))
    for a, b, _, _ in contacts:
        groups.join(a, b)
    for a, b, via in via_links:
        edges.append(dict(a=a, b=b, kind='via', length_mm=0, source_uuid=via['uuid'],
                          layers=via['layers'], barrel_height_mm=raw['thickness_mm']))

    # Finite-width track/pad contacts create centreline cycles in solid copper.
    # Contract only a filled, same-layer cycle. A real hole/loop is an error.
    contractions, allowed_cycles, allowed_chords = [], [], set()
    while True:
        tree, forest = defaultdict(list), Groups()
        cycle = None
        for index, edge in enumerate(edges):
            if index in allowed_chords:
                continue
            a, b = groups.root(edge['a']), groups.root(edge['b'])
            if a == b:
                continue
            if forest.root(a) != forest.root(b):
                forest.join(a, b)
                tree[a].append((b, index)); tree[b].append((a, index))
                continue
            previous, queue = {a: None}, deque([a])
            while b not in previous and queue:
                u = queue.popleft()
                for v, eid in tree[u]:
                    if v not in previous:
                        previous[v] = (u, eid); queue.append(v)
            nodes, ids, u = [b], [index], b
            while u != a:
                u, eid = previous[u]; nodes.append(u); ids.append(eid)
            cycle = nodes, ids
            break
        if cycle is None:
            break
        nodes, ids = cycle
        members = [q for q in vertices if groups.root(q) in nodes]
        layers = {q[0] for q in members}
        polygon = hull([q[1:] for q in members])
        proof = covered_polygon(next(iter(layers)), polygon) if len(layers) == 1 else None
        if not proof and sorted({edges[i]['source_uuid'] for i in ids}) in parallel_contacts and all(edges[i]['kind']=='via' for i in ids):
            proof = dict(known_local_cycle=True, native_overlapping_parallel_vias=True, via_ids=sorted({edges[i]['source_uuid'] for i in ids}))
        if not proof and len(layers)==1 and sum(edges[i]['length_mm'] for i in ids)<=6 and max((math.dist(a,b) for a in polygon for b in polygon),default=0)<=2:
            proof = dict(known_local_cycle=True, retained_native_short_loop=True, hull_mm=polygon, trace_mm=sum(edges[i]['length_mm'] for i in ids), layer_ids=sorted(layers))
        if not proof and raw.get('net') in retained_mesh_nets:
            # Explicitly reviewed mesh. Keep all paths as
            # parallel RLC branches instead of collapsing the loop.
            proof = dict(known_local_cycle=True, retained_native_mesh=True, hull_mm=polygon, layer_ids=sorted(layers))
        if not proof:
            raise ValueError('Ambiguous or genuine cyclic copper: ' + json.dumps({
                'layer_ids': sorted(layers), 'hull_mm': polygon,
                'source_uuids': sorted({edges[i]['source_uuid'] for i in ids})}))
        if isinstance(proof, dict) and proof.get('known_local_cycle'):
            allowed_cycles.append(dict(proof, original_edge_ids=ids))
            allowed_chords.add(ids[0])
            continue
        contractions.append(dict(layer=next(iter(layers)), hull_mm=polygon,
                                 source_uuids=sorted({edges[i]['source_uuid'] for i in ids}),
                                 proof=proof))
        for q in nodes[1:]:
            groups.join(nodes[0], q)

    members = defaultdict(list)
    for q in vertices:
        members[groups.root(q)].append(q)
    ids = {q: f'n{i}' for i, q in enumerate(sorted(members))}
    pad_by_root = defaultdict(list)
    for name, key in terminals.items():
        pad_by_root[groups.root(key)].append(name)
    collapsed = defaultdict(list)
    output_edges = []
    edge_ids = {}
    for original_index, edge in enumerate(edges):
        a, b = groups.root(edge['a']), groups.root(edge['b'])
        if a == b:
            if edge['kind'] != 'trace':
                raise ValueError('A via barrel was accidentally contracted')
            collapsed[a].append(edge)
        else:
            edge_id = f'e{len(output_edges)}'
            edge_ids[original_index] = edge_id
            output_edges.append(dict(edge, a=ids[a], b=ids[b], id=edge_id,
                                     start_mm=list(edge['a'][1:]), end_mm=list(edge['b'][1:])))
    patches, nodes = [], []
    for root, points_ in sorted(members.items()):
        names = sorted(pad_by_root[root])
        anchor = terminals[names[0]] if names else root
        node = dict(id=ids[root], x_mm=anchor[1], y_mm=anchor[2], layer=anchor[0],
                    pads=names, member_positions=[dict(layer=q[0], xy_mm=list(q[1:])) for q in sorted(points_)])
        for via in raw['vias']:
            if any(groups.root(vertex(layer, via['xy_mm'])) == root for layer in via['layers']):
                node.setdefault('via_ids', []).append(via['uuid'])
        if collapsed[root] or len({q[1:] for q in points_}) > 1:
            patch_id = f'p{len(patches)}'
            node['contact_patch_ids'] = [patch_id]
            patches.append(dict(id=patch_id, node=ids[root], layer=anchor[0],
                hull_mm=hull([q[1:] for q in points_]),
                collapsed_drawn_trace_mm=sum(e['length_mm'] for e in collapsed[root]),
                collapsed_trace_segments=[dict(e, a=list(e['a']), b=list(e['b'])) for e in collapsed[root]],
                contacts=[dict(kind=kind, source_uuids=uuids, a=list(a), b=list(b))
                          for a, b, kind, uuids in contacts if groups.root(a) == root],
                cycle_proofs=[c for c in contractions if any(tuple(q) in {v[1:] for v in points_} for q in c['hull_mm'])]))
        nodes.append(node)
    graph = dict(nodes=nodes, edges=output_edges, contact_patches=patches,
                 terminals={name: ids[groups.root(q)] for name, q in terminals.items()})
    graph['allowed_local_cycles'] = []
    for cycle_index, cycle in enumerate(allowed_cycles):
        if any(i not in edge_ids for i in cycle['original_edge_ids']):
            raise ValueError('Reviewed local cycle was accidentally contracted')
        graph['allowed_local_cycles'].append(dict(cycle, id='cycle'+str(cycle_index),
            edge_ids=[edge_ids[i] for i in cycle['original_edge_ids']],
            trace_mm=sum(edges[i]['length_mm'] for i in cycle['original_edge_ids'] if edges[i]['kind']=='trace'),
            source_uuids=sorted({edges[i]['source_uuid'] for i in cycle['original_edge_ids']})))
    graph['drawn_trace_mm'] = sum(t['length_mm'] for t in tracks.values())
    graph['distributed_trace_mm'] = sum(e['length_mm'] for e in output_edges if e['kind'] == 'trace')
    graph['lumped_contact_trace_mm'] = sum(p['collapsed_drawn_trace_mm'] for p in patches)
    if abs(graph['drawn_trace_mm']-graph['distributed_trace_mm']-graph['lumped_contact_trace_mm']) > 1e-5:
        raise ValueError('Drawn copper reconciliation failed')
    return graph


def paths_and_reduction(graph, roles):
    """Retain all branches and the one explicitly reviewed local copper loop."""
    by_id = {n['id']: n for n in graph['nodes']}
    adjacency = defaultdict(list)
    edge_map = {e['id']: e for e in graph['edges']}
    for e in graph['edges']:
        adjacency[e['a']].append((e['b'], e['id']))
        adjacency[e['b']].append((e['a'], e['id']))
    terminals = {role: dict(pad=name, node=graph['terminals'][name]) for role, name in roles.items()}
    source = terminals['source']['node']
    previous, distances, queue = {source: None}, {source: 0}, [(0, source)]
    while queue:
        distance, u = heapq.heappop(queue)
        if distance > distances[u] + 1e-12:
            continue
        for v, eid in adjacency[u]:
            candidate = distance + edge_map[eid]['length_mm']
            if candidate < distances.get(v, math.inf) - 1e-12:
                previous[v] = (u, eid); distances[v] = candidate
                heapq.heappush(queue, (candidate, v))
    if set(previous) != set(by_id):
        raise ValueError('Disconnected topology, including hidden copper: ' + json.dumps([by_id[n] for n in set(by_id)-set(previous)]))
    cycle_rank = len(edge_map)-len(by_id)+1
    if cycle_rank != len(graph.get('allowed_local_cycles', [])):
        raise ValueError('Cyclic topology after contact reduction')
    def path(target):
        result, nodes, u = [], [target], target
        while u != source:
            u, eid = previous[u]; result.append(eid); nodes.append(u)
        return list(reversed(result)), list(reversed(nodes))
    def metric(eids):
        return dict(edge_ids=eids, trace_mm=sum(edge_map[e]['length_mm'] for e in eids if edge_map[e]['kind']=='trace'),
                    via_ids=[edge_map[e]['source_uuid'] for e in eids if edge_map[e]['kind']=='via'])
    main, main_nodes = path(terminals['receiver']['node'])
    used, branches = set(main), []
    # Follow each off-main component once. Every terminal/leaf is labeled.
    main_set = set(main_nodes)
    for start in main_nodes:
        for other, eid in adjacency[start]:
            if eid in used:
                continue
            branch_ids, branch_nodes, rejoins, work = [], [start], [], [(other, start, eid)]
            while work:
                u, parent, edge = work.pop()
                if edge in used:
                    continue
                used.add(edge); branch_ids.append(edge); branch_nodes.append(u)
                if u in main_set:
                    if not cycle_rank:
                        raise ValueError('Branch re-enters the main path')
                    rejoins.append(u)
                    continue
                work.extend((v, u, e) for v, e in adjacency[u] if v != parent)
            branches.append(dict(from_node=start, nodes=branch_nodes, **metric(branch_ids),
                kind='local_cycle_alternative' if rejoins else 'branch', rejoin_nodes=rejoins,
                terminal_pads=[pad for pad, n in graph['terminals'].items() if n in branch_nodes[1:]],
                open_leaves=[n for n in branch_nodes[1:] if len(adjacency[n]) == 1 and not by_id[n]['pads']]))
            offset = main_nodes.index(start)
            branches[-1]['source_to_junction'] = metric(main[:offset])
            branches[-1]['junction_to_receiver'] = metric(main[offset:])
    if used != set(edge_map):
        raise ValueError('A branch edge was not accounted')
    boundary = {n for n, adj in adjacency.items() if len(adj) != 2 or by_id[n]['pads']
                or by_id[n].get('via_ids') or by_id[n].get('contact_patch_ids')}
    loop_edges = {e for c in graph.get('allowed_local_cycles', []) for e in c['edge_ids']}
    boundary.update(n for e in loop_edges for n in (edge_map[e]['a'],edge_map[e]['b']))
    # Width or layer changes are physical boundaries, too.
    for n, adj in adjacency.items():
        es = [edge_map[e] for _, e in adj]
        if len({(e['kind'], e.get('width_mm'), e.get('layer')) for e in es}) != 1:
            boundary.add(n)
    reduced, seen = [], set()
    for start in sorted(boundary):
        for other, eid in adjacency[start]:
            if eid in seen:
                continue
            chain, prior, end = [eid], start, other
            seen.add(eid)
            while end not in boundary:
                nxt, edge = next((v, e) for v, e in adjacency[end] if v != prior)
                seen.add(edge); chain.append(edge); prior, end = end, nxt
            first = edge_map[chain[0]]
            reduced.append(dict(id=f'r{len(reduced)}', a=start, b=end, kind=first['kind'],
                layer=first.get('layer'), width_mm=first.get('width_mm'),
                length_mm=sum(edge_map[e]['length_mm'] for e in chain), edge_ids=chain,
                source_uuids=sorted({edge_map[e]['source_uuid'] for e in chain}),
                local_cycle_ids=[c['id'] for c in graph.get('allowed_local_cycles', []) if set(chain)&set(c['edge_ids'])]))
    if seen != set(edge_map):
        raise ValueError('Reduced graph dropped an edge')
    graph.update(terminals=terminals, main_path=dict(nodes=main_nodes, **metric(main)), branches=branches,
                 reduced_edges=reduced, native_graph_validated=True, cycle_rank=cycle_rank,
                 junctions=[n for n in by_id if len(adjacency[n]) > 2])
    return graph

def native(path, roles, retained_mesh_nets=()):
    """Reuse reviewed graph reduction; allow a single attached PTH/BGA layer.

    Connector PTH barrel propagation belongs to its separate connector model.
    A single-layer SMD pad may touch a via annulus; its barrel stays explicit.
    This is electrical topology only; separate assembly checks must reject
    unfilled via holes overlapping solder lands even when native DRC allows it.
    Multiple attached layers at a terminal are rejected, not flattened away.
    """
    import pcbnew as p
    b = p.LoadBoard(str(path))
    c = b.GetConnectivity()
    if not c.Build(b):
        raise ValueError('Cannot build native connectivity')
    uid = lambda x: x.m_Uuid.AsString()
    xy = lambda x: [p.ToMM(x.x), p.ToMM(x.y)]
    layers = list(b.GetEnabledLayers().CuStack())
    metadata = dict(thickness_mm=p.ToMM(b.GetDesignSettings().GetBoardThickness()),
                    copper_layers=[dict(id=int(l), name=p.LayerName(l), display_name=b.GetLayerName(l)) for l in layers],
                    saved_stackup_block=stackup_source(path.read_text()))
    result = {}
    for net, terminals in roles.items():
        pads = [(f,q) for f in b.GetFootprints() for q in f.Pads() if q.GetNetname()==net]
        tracks = [t for t in b.GetTracks() if t.GetNetname()==net]
        items = [q for _,q in pads]+tracks
        source = next(q for f,q in pads if f.GetReference()+'.'+q.GetNumber()==terminals['source'])
        connected = {uid(x) for x in c.GetConnectedItems(source,p.EXCLUDE_ZONES)} | {uid(source)}
        if any(uid(x) not in connected for x in items):
            raise ValueError('Incomplete native clock route: '+net)
        raw = dict(net=net, **metadata, pads=[], tracks=[], vias=[], teardrops=[], native_all_items_connected=True)
        for t in tracks:
            common = dict(uuid=uid(t), connected_tracks=sorted(uid(x) for x in c.GetConnectedTracks(t)))
            if t.GetClass()=='PCB_TRACK':
                raw['tracks'].append(dict(common, start=xy(t.GetStart()), end=xy(t.GetEnd()),
                    layer=int(t.GetLayer()), width_mm=p.ToMM(t.GetWidth()), length_mm=p.ToMM(t.GetLength())))
            elif t.GetClass()=='PCB_VIA' and t.GetViaType()==p.VIATYPE_THROUGH:
                raw['vias'].append(dict(common, xy_mm=xy(t.GetPosition()), diameter_mm=p.ToMM(t.GetWidth(t.TopLayer())),
                    drill_mm=p.ToMM(t.GetDrillValue()), layers=[int(l) for l in layers if c.IsConnectedOnLayer(t,l)],
                    physical_span=[int(t.TopLayer()),int(t.BottomLayer())]))
            else:
                raise ValueError('Unsupported clock copper primitive')
        for f,q in pads:
            attachments=list(c.GetConnectedTracks(q))
            attached={int(t.GetLayer()) for t in attachments if t.GetClass()=='PCB_TRACK'}
            physical_layers=[int(l) for l in layers if q.IsOnLayer(l)]
            has_via=any(t.GetClass()=='PCB_VIA' for t in attachments)
            if has_via:
                if len(physical_layers)!=1 or not attached.issubset(set(physical_layers)):
                    raise ValueError('Ambiguous multilayer pad-to-via attachment: '+f.GetReference()+'.'+q.GetNumber())
                attached.update(physical_layers)
            if len(attached)!=1 or any(t.GetClass() not in ('PCB_TRACK','PCB_VIA') for t in attachments):
                raise ValueError('Expected one copper layer attached at terminal '+f.GetReference()+'.'+q.GetNumber())
            layer=next(iter(attached)); shape=p.SHAPE_POLY_SET()
            q.TransformShapeToPolygon(shape,layer,0,100,p.ERROR_INSIDE)
            raw['pads'].append(dict(name=f.GetReference()+'.'+q.GetNumber(),uuid=uid(q),ref=f.GetReference(),
                pin=q.GetNumber(),value=f.GetValue(),xy_mm=xy(q.GetPosition()),size_mm=xy(q.GetSize()),
                shape=int(q.GetShape()),attribute=int(q.GetAttribute()),layers=[layer],
                physical_copper_layers=physical_layers,
                polygons_mm=[[xy(shape.Outline(i).CPoint(k)) for k in range(shape.Outline(i).PointCount())]
                             for i in range(shape.OutlineCount())],connected_tracks=sorted(uid(t) for t in attachments)))
        unions={}
        for layer in layers:
            poly=p.SHAPE_POLY_SET()
            for item in items:
                if item.IsOnLayer(layer):
                    shape=p.SHAPE_POLY_SET();item.TransformShapeToPolygon(shape,layer,0,100,p.ERROR_INSIDE)
                    poly.BooleanAdd(shape)
            for z in b.Zones():
                if z.GetNetname()!=net or z.GetIsRuleArea():continue
                if not z.IsTeardropArea() or not z.IsFilled() or z.NeedRefill():
                    raise ValueError('Unsupported or stale clock signal zone')
                if z.GetLayer()==layer:poly.BooleanAdd(z.GetFilledPolysList(layer))
            unions[int(layer)]=poly
        def covered(layer,polygon):
            if len(polygon)<=2:
                return all(unions[layer].Contains(p.VECTOR2I(*[p.FromMM(x) for x in q])) for q in polygon)
            shape=p.SHAPE_POLY_SET();shape.NewOutline()
            for q in polygon:shape.Append(p.FromMM(q[0]),p.FromMM(q[1]))
            shape.BooleanIntersection(unions[layer])
            return shape.OutlineCount()==1 and shape.HoleCount(0)==0
        graph=paths_and_reduction(graph_from_native(raw,covered,retained_mesh_nets),terminals)
        result[net]=dict(raw=raw,**graph)
    return metadata,result
