"""Read saved KiCad boards and draw non-manufacturing CAM frame proposals."""
from pathlib import Path
import hashlib
import html
import json
import math
import re

BOARDS = Path(__file__).resolve().parent
ROOT = BOARDS.parents[1]


def child(node, key):
    return next((x for x in node[1:] if isinstance(x, list) and x and x[0] == key), None)


def parse(text):
    stack = []
    root = None
    for token in re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()]+', text):
        if token == '(':
            node = []
            if stack:
                stack[-1].append(node)
            stack.append(node)
        elif token == ')':
            root = stack.pop()
        else:
            stack[-1].append(json.loads(token) if token.startswith('"') else token)
    return root


def bbox(points):
    return [round(min(p[0] for p in points), 6), round(min(p[1] for p in points), 6),
            round(max(p[0] for p in points), 6), round(max(p[1] for p in points), 6)]


def read_geometry(name):
    folder = 'motherboard' if name == 'kr260-motherboard' else name
    path = BOARDS / folder / f'{name}.kicad_pcb'
    raw = path.read_bytes()
    root = parse(raw.decode())
    edge_points, footprints = [], []
    for node in root[1:]:
        if not isinstance(node, list):
            continue
        if node[0].startswith('gr_') and child(node, 'layer') == ['layer', 'Edge.Cuts']:
            edge_points.extend([list(map(float, child(node, k)[1:3])) for k in ['start', 'mid', 'end'] if child(node, k)])
        if node[0] != 'footprint':
            continue
        props = {x[1]: x[2] for x in node if isinstance(x, list) and x[0] == 'property'}
        at = list(map(float, child(node, 'at')[1:]))
        angle = math.radians(at[2] if len(at) > 2 else 0)
        def transform(p):
            x, y = map(float, p)
            return [at[0] + x * math.cos(angle) + y * math.sin(angle), at[1] - x * math.sin(angle) + y * math.cos(angle)]
        shapes = {}
        for shape in node:
            if not isinstance(shape, list) or not shape[0].startswith('fp_'):
                continue
            layer = child(shape, 'layer')
            if not layer or layer[1] not in ['F.CrtYd', 'B.CrtYd', 'F.Fab', 'B.Fab']:
                continue
            pts = [child(shape, k)[1:3] for k in ['start', 'mid', 'end'] if child(shape, k)]
            if shape[0] == 'fp_circle':
                c, e = child(shape, 'center')[1:3], child(shape, 'end')[1:3]
                x, y = map(float, c)
                radius = math.hypot(float(e[0]) - x, float(e[1]) - y)
                pts = [[x-radius, y-radius], [x+radius, y+radius]]
            if pts:
                shapes.setdefault(layer[1], []).extend(transform(p) for p in pts)
        footprints.append({'ref': props.get('Reference'), 'value': props.get('Value'), 'xy_mm': at[:2],
                           'rotation_deg': at[2] if len(at) > 2 else 0,
                           'bounds_mm': {key: bbox(points) for key, points in shapes.items()}})
    assert raw == path.read_bytes(), 'Board changed during read; regenerate from a stable saved file'
    return {'board_file': str(path.relative_to(ROOT)), 'sha256': hashlib.sha256(raw).hexdigest(),
            'finished_bounds_mm': bbox(edge_points), 'footprints': footprints}


def merge_intervals(intervals):
    output = []
    for a, b in sorted(intervals):
        if output and a <= output[-1][1]:
            output[-1][1] = max(output[-1][1], b)
        else:
            output.append([a, b])
    return output


def proposal(name):
    data = read_geometry(name)
    x0, y0, x1, y1 = data['finished_bounds_mm']
    width, height = x1-x0, y1-y0
    outer = [x0-7, y0-7, x1+7, y1+7]
    panel_w, panel_h = width+14, height+14
    data.update({'status': 'PROPOSED CAM REVIEW ONLY — not Gerber/drill/tooling geometry',
                 'units': 'mm', 'coordinate_system': 'KiCad saved-board XY; x right, y down; top view',
                 'panel_bounds_mm': outer, 'panel_size_mm': [panel_w, panel_h],
                 'rail_width_mm': 5, 'nominal_routed_gap_mm': 2,
                 'rail_inner_bounds_mm': [x0-2, y0-2, x1+2, y1+2]})
    panel_points = {'PH1': (12, 2.5), 'PH2': (panel_w-2.5, 12), 'PH3': (2.5, panel_h-18),
                    'PF1': (3.85, 3.85), 'PF2': (panel_w-3.85, 3.85), 'PF3': (3.85, panel_h-3.85)}
    data['tooling_holes'] = [{'ref': key, 'xy_mm': [round(outer[0]+x, 3), round(outer[1]+y, 3)], 'diameter_mm': 2, 'plated': False}
                            for key, (x, y) in panel_points.items() if key.startswith('PH')]
    data['panel_fiducials'] = [{'ref': key, 'xy_mm': [round(outer[0]+x, 3), round(outer[1]+y, 3)], 'copper_diameter_mm': 1,
                               'mask_opening_diameter_mm': 2, 'paste': False, 'sides': ['top', 'bottom']}
                              for key, (x, y) in panel_points.items() if key.startswith('PF')]
    no_tabs = {side: [] for side in ['left', 'right', 'top', 'bottom']}
    near_edge = []
    for fp in data['footprints']:
        for layer, bounds in fp['bounds_mm'].items():
            if not layer.endswith('CrtYd') or fp['ref'].startswith('FID'):
                continue
            a, b, c, d = bounds
            hit = False
            for side, distance, lo, hi, low, high in [('left', a-x0, b, d, y0, y1), ('right', x1-c, b, d, y0, y1),
                                                     ('top', b-y0, a, c, x0, x1), ('bottom', y1-d, a, c, x0, x1)]:
                if distance < 5:
                    no_tabs[side].append([max(low, lo-1), min(high, hi+1)])
                    hit = True
            if hit:
                near_edge.append({'ref': fp['ref'], 'layer': layer, 'bounds_mm': bounds})
    if name == 'kr260-motherboard':
        no_tabs['top'] = [[x0, x1]]
    data['no_tab_regions_mm'] = {side: merge_intervals(intervals) for side, intervals in no_tabs.items()}
    data['no_tab_basis'] = 'Conservative proposal: courtyard within 5 mm of edge, projected with 1 mm lateral allowance; entire motherboard KR260 mating edge protected. Unmarked intervals are NOT approved tab positions.'
    usb = next(fp for fp in data['footprints'] if fp['ref'] == 'J3')
    court = usb['bounds_mm']['F.CrtYd']
    body = usb['bounds_mm']['F.Fab']
    clearance = court[0]-(x0-2) if name == 'kr260-motherboard' else (y1+2)-court[3]
    data['usb'] = {'reference': 'J3', 'xy_mm': usb['xy_mm'], 'rotation_deg': usb['rotation_deg'],
                   'courtyard_bounds_mm': court, 'fab_body_bounds_mm': body,
                   'courtyard_to_frame_clearance_mm': round(clearance, 3),
                   'courtyard_projection_mm': round(2 - clearance, 3),
                   'body_projection_mm': round(x0 - body[0] if name == 'kr260-motherboard' else body[3] - y1, 3),
                   'relief_conclusion': 'Depanelize before cable insertion. Cable-in-frame testing requires separate CAM review.'}
    data['approval_notes'] = ['Tabs, tooling placement, support, rail relief and low-stress depanelization require JLC CAM approval.',
                              'No tab bridges are specified: this is a spatial proposal, not a mechanically complete manufacturing panel.',
                              'No automatic V-cut substitution; preserve rounded finished outline and mechanically critical mating edge.',
                              'Panel fiducials use the same physical XY on each assembled side; bottom viewed from below is mirrored.',
                              'Motherboard headers/switches are hand-fitted after PCBA and depanelization.']
    circles = [(v['xy_mm'], 1) for v in data['tooling_holes'] + data['panel_fiducials']]
    data['geometry_checks'] = {'minimum_hole_or_fid_mask_separation_mm': round(min(math.dist(a[0], b[0])-a[1]-b[1] for i,a in enumerate(circles) for b in circles[i+1:]), 3),
                               'minimum_panel_fiducial_center_edge_distance_mm': 3.85,
                               'usb_courtyard_clearance_positive': clearance > 0,
                               'standard_pcba_minimum_70x70_met': min(panel_w, panel_h) >= 70}
    data['near_edge_courtyards'] = near_edge
    data.pop('footprints')
    return data


def draw(data, name, output):
    panel_w, panel_h = data['panel_size_mm']
    ox, oy, _, _ = data['panel_bounds_mm']
    bx0, by0, bx1, by1 = data['finished_bounds_mm']
    scale = 570 / panel_w
    px, py = 85, 174
    def point(x, y): return px+(x-ox)*scale, py+(y-oy)*scale
    # Quick Look crops a non-square SVG thumbnail after fitting its height.
    # A square viewport with an explicit meet transform retains the whole sheet.
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="1120" viewBox="0 0 1120 940" preserveAspectRatio="xMidYMid meet">',
           '<defs><marker id="arrow" markerWidth="6" markerHeight="6" refX="3" refY="3" orient="auto-start-reverse"><path d="M0,0 L6,3 L0,6" fill="none" stroke="#65748b"/></marker></defs>',
           '<rect width="1120" height="940" fill="#f8fafc"/>',
           '<style>text{font-family:Arial,sans-serif;fill:#253247} .dim{stroke:#65748b;stroke-width:1;fill:none} .detail{font-size:14px} .muted{fill:#627187}</style>']
    def text(x,y,s,size=15,fill=None,weight=None):
        svg.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{size}"' + (f' style="fill:{fill}"' if fill else '') + (f' font-weight="{weight}"' if weight else '') + f'>{html.escape(s)}</text>')
    def rect(bounds, fill, stroke, dash='', radius=0):
        x,y=point(bounds[0],bounds[1]); w=(bounds[2]-bounds[0])*scale; h=(bounds[3]-bounds[1])*scale
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius*scale}" fill="{fill}" stroke="{stroke}" stroke-width="1.2" stroke-dasharray="{dash}"/>')
    title = 'KR260 motherboard' if name == 'kr260-motherboard' else 'ECP5 module'
    text(40,43, title + ' / assembly frame proposal', 26, weight='700')
    text(40,73,'PROPOSED CAM REVIEW ONLY — not Gerber, drill or tooling geometry',17,'#b8422d', '700')
    text(40,99,'All dimensions in mm · saved KiCad XY · top view · one finished board per frame',14,'#627187')
    rect(data['panel_bounds_mm'], '#e2e7ee','#65748b')
    rect(data['rail_inner_bounds_mm'], '#f8fafc','#98a4b6')
    rect(data['finished_bounds_mm'], '#d5e9df','#37755b',radius=2)
    for feature in data['near_edge_courtyards']:
        rect(feature['bounds_mm'], 'none', '#91aa9e', dash='5 3' if feature['ref'] in ['J17','J18','J19','J20'] else '')
    rect(data['usb']['courtyard_bounds_mm'], '#ffeed5', '#d08a27',dash='4 3')
    rect(data['usb']['fab_body_bounds_mm'], '#cad4df','#596c82')
    for side, intervals in data['no_tab_regions_mm'].items():
        for a,b in intervals:
            p1,p2 = ((bx0,a),(bx0,b)) if side=='left' else (((bx1,a),(bx1,b)) if side=='right' else (((a,by0),(b,by0)) if side=='top' else ((a,by1),(b,by1))))
            x,y=point(*p1);xx,yy=point(*p2)
            svg.append(f'<line x1="{x}" y1="{y}" x2="{xx}" y2="{yy}" stroke="#c45848" stroke-width="4" stroke-linecap="round"/>')
    for feature in data['tooling_holes'] + data['panel_fiducials']:
        x,y=point(*feature['xy_mm']);fid=feature['ref'].startswith('PF')
        svg.append(f'<circle cx="{x}" cy="{y}" r="{scale}" fill="#f8fafc" stroke="{("#bb8c2a" if fid else "#52749e")}" stroke-width="1.2"/>')
        if fid: svg.append(f'<circle cx="{x}" cy="{y}" r="{0.5*scale}" fill="#d8aa46"/>')
        else: svg.append(f'<path d="M{x-3},{y} H{x+3} M{x},{y-3} V{y+3}" stroke="#52749e"/>')
    # Overall dimension lines, with label above/outside the board region.
    svg.append(f'<path d="M{px},{py-10} V{py-40} M{px+570},{py-10} V{py-40} M{px},{py-32} H{px+570}" class="dim"/>')
    text(px+245,py-42,f'{panel_w:g} overall',15)
    svg.append(f'<path d="M{px-12},{py} H{px-36} M{px-12},{py+570} H{px-36} M{px-28},{py} V{py+570}" class="dim"/>')
    svg.append(f'<text x="{px-39}" y="{py+315}" transform="rotate(-90 {px-39} {py+315})" font-size="15">{panel_h:g} overall</text>')
    center=point((bx0+bx1)/2,(by0+by1)/2)
    text(center[0]-86,center[1]-16,f'{bx1-bx0:g} × {by1-by0:g} finished board',18,weight='700')
    text(center[0]-94,center[1]+11,'Rounded outline retained',15,'#406b56')
    text(center[0]-116,center[1]+38,'Tabs intentionally not specified',14,'#b8422d')
    if name == 'kr260-motherboard':
        text(px+72, py+7*scale+24,'KR260 edge — no tabs; headers fitted later',13,'#b8422d', '700')
    text(712,158,'Frame basis',19,weight='700')
    lines=['5 mm disposable rails + 2 mm routed gap.',f'{bx1-bx0:g} + 2 × (2 + 5) = {panel_w:g} mm overall.',
           'Minimum Standard PCBA envelope: 70 × 70.', 'Panel marks are separate from board marks.',
           'No traces, drills or edges changed by this sheet.']
    for i,line in enumerate(lines):text(712,187+i*24,line,14)
    text(712,329,'Proposed rail coordinates (KiCad XY)',18,weight='700')
    text(712,355,'PH: 2 mm NPTH · PF: 1 mm Cu / 2 mm mask',14)
    for i,item in enumerate(data['tooling_holes']+data['panel_fiducials']):
        x,y=item['xy_mm']; text(725,385+i*24,f'{item["ref"]}    ({x:.2f}, {y:.2f})',14)
    text(712,547,'PF1–3 repeated at same XY on top and bottom.',13,'#627187')
    text(712,568,'Bottom-view drawing would be mirrored.',13,'#627187')
    text(712,609,'USB J3: checked against saved footprint',17,weight='700')
    for i,line in enumerate([f"Body projection: {data['usb']['body_projection_mm']:.2f} mm.",
                              f"Courtyard projection: {data['usb']['courtyard_projection_mm']:.2f} mm.",
                              f"Clearance to rail: {data['usb']['courtyard_to_frame_clearance_mm']:.2f} mm.",
                              'Remove frame before plugging in USB.']):text(712,638+i*23,line,14)
    text(85,775,'Red edge: provisional no-tab region. Unmarked edges still need CAM review.',14,'#b8422d')
    text(85,799,'Grey/green outlines: nearby component courtyards. Board-native fiducials are not illustrated.',13,'#627187')
    text(40,843,'JLC approval required: tab locations/strength, tooling, reliefs and low-stress depanelization.',16,weight='700')
    text(40,869,'This drawing omits tab bridges; it is a spatial proposal, not a mechanically complete manufacturing panel.',14)
    text(40,893,'Do not substitute automatic V-cuts. Maintain finished outlines; hand-fit motherboard headers after depanelization.',14)
    text(40,919,f'Source {Path(data["board_file"]).name} · SHA-256 {data["sha256"][:16]}',12,'#627187')
    svg.append('</svg>')
    (output/f'{name}-cam-frame-proposal.svg').write_text('\n'.join(svg))


def export(output):
    result = {name: proposal(name) for name in ('kr260-motherboard', 'ecp5-module')}
    for name, data in result.items():
        checks = data['geometry_checks']
        if (not checks['usb_courtyard_clearance_positive'] or not checks['standard_pcba_minimum_70x70_met']
                or checks['minimum_hole_or_fid_mask_separation_mm'] <= 0):
            raise ValueError(f'{name}: the proposed frame no longer meets the assembly envelope')
        draw(data, name, output)
    (output / 'cam-frame-proposals.json').write_text(json.dumps(result, indent=2) + '\n')
