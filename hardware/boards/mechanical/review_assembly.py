#!/usr/bin/env python3
"""Current populated assembly review. Read-only KiCad prepare; FreeCAD check.

Nominal solids/envelopes are useful interference screens, not tolerance or
physical mating qualification. No input comes from the historical assembly.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import zipfile
import shutil
from check_underside import resolve_model, sha, verify_files, write_json

HW = Path(__file__).resolve().parents[1]
DEFAULT = HW.parents[1] / 'build/boards/mechanical'
MODEL_ROOT = Path('/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels')
CLI = '/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli'
LIB = '/Applications/FreeCAD.app/Contents/Resources/lib'


def is_board_fiducial(fp, p):
    """Permit only the known copper camera marks to have no component body."""
    flags = p.FP_SMD | p.FP_BOARD_ONLY | p.FP_EXCLUDE_FROM_BOM | p.FP_EXCLUDE_FROM_POS_FILES
    pads = list(fp.Pads())
    if (fp.GetReference() not in {'FID' + str(n) for n in range(1, 7)}
            or fp.GetFPIDAsString() != 'Fiducial:Fiducial_1mm_Mask2mm'
            or fp.GetAttributes() & flags != flags or len(pads) != 1):
        return False
    pad = pads[0]
    copper, mask = (p.B_Cu, p.B_Mask) if fp.IsFlipped() else (p.F_Cu, p.F_Mask)
    return (pad.GetAttribute() == p.PAD_ATTRIB_SMD and pad.GetShape() == p.PAD_SHAPE_CIRCLE
            and not pad.GetNumber() and pad.GetNetCode() == 0 and not pad.GetNetname()
            and set(pad.GetLayerSet().Seq()) == {copper, mask}
            and pad.GetSize().x == pad.GetSize().y == p.FromMM(1)
            and pad.GetDrillSize().x == pad.GetDrillSize().y == 0
            and abs(p.ToMM(pad.GetLocalSolderMaskMargin()) - .5) < 1e-6)


def prepare(args):
    import wx
    app = wx.App(False)
    wx.Log.EnableLogging(False)
    import pcbnew as p
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    boards = {}
    for label, folder in [('motherboard', 'kr260-motherboard'), ('module', 'ecp5-module')]:
        design = HW / ('motherboard' if label == 'motherboard' else folder) / (folder + '.kicad_pcb')
        files[str(design)] = sha(design)
        files[str(design.with_suffix('.kicad_pro'))] = sha(design.with_suffix('.kicad_pro'))
        path = out / 'snapshot' / folder / design.name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(design.with_suffix('.kicad_pro'), path.with_suffix('.kicad_pro'))
        path.write_bytes(design.read_bytes().replace(b'${KIPRJMOD}/../shared/', str(HW / 'shared').encode() + b'/'))
        b = p.LoadBoard(str(path))
        if label == 'motherboard':
            package = b.FindFootprintByReference('U12')
            if not list(package.Models()):
                envelope = p.FP_3DMODEL()
                envelope.m_Filename = str(Path(__file__).parent / 'TI_RPW0010A_max_body.step')
                package.Models().push_back(envelope)
                p.SaveBoard(str(path), b)
        for f in (path, path.with_suffix('.kicad_pro')):
            files[str(f)] = sha(f)
        origin = b.GetDesignSettings().GetAuxOrigin()
        bb = b.GetBoardEdgesBoundingBox()
        rows = []
        for fp in b.GetFootprints():
            models = []
            for m in fp.Models():
                if not m.m_Show:
                    continue
                f = resolve_model(m.m_Filename, path, args.model_root)
                files[str(f)] = sha(f)
                models.append({'file': str(f), 'offset': [m.m_Offset.x, m.m_Offset.y, m.m_Offset.z],
                               'rotation': [m.m_Rotation.x, m.m_Rotation.y, m.m_Rotation.z],
                               'scale': [m.m_Scale.x, m.m_Scale.y, m.m_Scale.z]})
            ref = fp.GetReference()
            if not models and not ref.startswith(('H', 'TP')) and not is_board_fiducial(fp, p):
                raise ValueError('Missing visible model ' + label + '.' + ref)
            if len(models) > 1 or any(m['scale'] != [1., 1., 1.] for m in models):
                raise ValueError('Unsupported multiple/scaled models ' + ref)
            rows.append({'ref': ref, 'value': fp.GetValue(), 'footprint': fp.GetFPID().GetLibNickname().c_str()+':'+fp.GetFPID().GetLibItemName().c_str(),
                         'side': 'B' if fp.IsFlipped() else 'F',
                         'xy': [p.ToMM(fp.GetPosition().x), p.ToMM(fp.GetPosition().y)],
                         'rotation': fp.GetOrientationDegrees(), 'models': models,
                         'holes': [[p.ToMM(q.GetPosition().x), p.ToMM(q.GetPosition().y),
                                    p.ToMM(q.GetDrillSize().x), p.ToMM(q.GetDrillSize().y)]
                                   for q in fp.Pads() if q.GetDrillSize().x]})
        boards[label] = {'path': str(path), 'thickness_mm': p.ToMM(b.GetDesignSettings().GetBoardThickness()),
                         'copper_layers': b.GetCopperLayerCount(),
                         'origin': [p.ToMM(origin.x), p.ToMM(origin.y)],
                         'edge_bbox': [p.ToMM(bb.GetLeft()), p.ToMM(bb.GetTop()),
                                       p.ToMM(bb.GetRight()), p.ToMM(bb.GetBottom())],
                         'rows': sorted(rows, key=lambda r: r['ref'])}
    for f in (Path(__file__).resolve(), HW / 'mechanical/check_underside.py',
              HW / 'shared/references/mechanical/kr260-mechanics.json',
              HW / 'shared/references/mechanical/assembly-access.json', HW / 'shared/footprints/models/manifest.json'):
        files[str(f)] = sha(f)
    host = json.loads((HW / 'shared/references/mechanical/kr260-mechanics.json').read_text())
    source = Path(args.host_archive or args.host_step).resolve()
    files[str(source)] = sha(source)
    if args.host_archive:
        with zipfile.ZipFile(source) as z:
            data = z.read(host['source']['member'])
    else:
        data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != host['source']['member_sha256']:
        raise ValueError('AMD STEP source fingerprint differs')
    host_step = out / 'KR260-A02.stp'
    if source != host_step:
        host_step.write_bytes(data)
    files[str(host_step)] = sha(host_step)
    for label, board in boards.items():
        for kind, flag in [('components', '--no-board-body'), ('body', '--board-only')]:
            target = out / (label + '-' + kind + '.step')
            command = [args.cli, 'pcb', 'export', 'step', '--force', '--drill-origin', flag,
                       '--define-var', 'KICAD10_3DMODEL_DIR=' + str(args.model_root),
                       '--output', str(target), board['path']]
            cp = subprocess.run(command, capture_output=True, text=True, timeout=600)
            (out / (label + '-' + kind + '.log')).write_text(cp.stdout + cp.stderr)
            if cp.returncode or not target.is_file():
                raise RuntimeError('STEP export failed: ' + label + ' ' + kind)
            files[str(target)] = sha(target)
            board[kind + '_step'] = str(target)
    verify_files(files)
    result = {'schema': 1, 'boards': boards, 'host': host, 'host_step': str(host_step),
              'gap_mm': args.gap, 'module_xy_mm': [30., 40.], 'edge_gap_mm': .5,
              'files_sha256': files}
    write_json(out / 'inputs.json', result)
    return {'status': 'PREPARED', 'modeled_components': {k: sum(bool(r['models']) for r in v['rows']) for k, v in boards.items()}}


def bounds(s):
    b = s.BoundBox
    return [b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax]


def lower(a, b):
    return math.sqrt(sum(max(0., a[i] - b[i+3], b[i] - a[i+3]) ** 2 for i in range(3)))


def check(args):
    # FreeCAD startup alters __main__ bindings; restore standard imports below.
    global json, math, Path
    inv = json.loads((args.output / 'inputs.json').read_text())
    verify_files(inv['files_sha256'])
    sys.path.insert(0, args.freecad_lib)
    import FreeCAD as App
    import Part
    import Import
    import json
    import math
    from pathlib import Path
    out = args.output.resolve()
    V = App.Vector
    doc = App.newDocument('CurrentPopulatedAssembly')
    report = {'scope': __doc__, 'source_sha256': inv['files_sha256'], 'freecad_version': App.Version(),
              'frame': 'X = motherboard local X; Y = negative drawing Y; motherboard top Z0.',
              'components': {}, 'checks': [], 'exceptions': [], 'findings': [], 'datums': {},
              'limitations': [
                  'Nominal 2 mm connector gap; board thickness is configured nominal, not fabrication tolerance.',
                  'AMD complete carrier/SOM/fan is A02; equivalence to the physical KR260 is unconfirmed.',
                  'Most IC/passive bodies are representative KiCad models, not selected manufacturer maximum dimensions.',
                  'HCTL plug/socket are housing envelopes without cavities and overlap intentionally; seating/tolerances require real parts.',
                  'Pmod mating metal overlaps are excluded; AMD socket geometry is generic. Four-port simultaneous engagement remains a physical check.',
                  'USB overmolds, IDC connectors, SFP accessories and ribbon are planning envelopes; no actual cable is qualified.',
                  'Support dimensions are nominal candidates. Threads, solder height, board bow and driver access are not simulated.'
              ]}
    shapes, styles = {}, {}
    def add(name, s, evidence, color=(.38,.38,.40), transparency=0):
        if s.isNull() or (not s.isValid() and name not in ('KR260','Fan','SFP')):
            raise ValueError('Invalid shape ' + name)
        o = doc.addObject('Part::Feature', name)
        o.Label = name.replace('_', ' ')
        o.Shape = s
        o.addProperty('App::PropertyString', 'Evidence').Evidence = evidence
        shapes[name] = s
        styles[name] = {'color': color, 'transparency': transparency}
        return s
    def global_shape(o):
        s = o.Shape.copy()
        s.Placement = o.getGlobalPlacement().multiply(o.Placement.inverse()).multiply(s.Placement)
        return s
    def move(s, xyz):
        s = s.copy()
        s.translate(V(*xyz))
        return s
    def import_doc(path, name):
        d = App.newDocument(name)
        Import.insert(str(path), d.Name)
        d.recompute()
        return d
    def row(label, ref):
        return next(r for r in inv['boards'][label]['rows'] if r['ref'] == ref)
    gap = inv['gap_mm']
    dx, dy = inv['module_xy_mm']
    by_board = {}
    for label, b in inv['boards'].items():
        d = import_doc(b['components_step'], label + 'Components')
        roots = [o for o in d.Objects if not o.InList and o.TypeId == 'App::Part']
        objects = [o for o in roots[0].Group if hasattr(o, 'Shape') and o.Shape.Solids]
        rows = [r for r in b['rows'] if r['models']]
        if len(objects) != len(rows):
            raise ValueError('Incomplete STEP component coverage ' + label)
        ox, oy = b['origin']
        matched = {}
        for o in objects:
            pos = o.getGlobalPlacement().Base
            candidates = []
            for r in rows:
                a = math.radians(r['rotation'])
                mx, my, mz = r['models'][0]['offset']
                x = r['xy'][0] - ox + mx*math.cos(a)-my*math.sin(a)
                y = -r['xy'][1]+oy + mx*math.sin(a)+my*math.cos(a)
                if math.hypot(pos.x-x,pos.y-y) < 1e-5:
                    candidates.append(r)
            if len(candidates) != 1 or candidates[0]['ref'] in matched:
                raise ValueError('Ambiguous STEP origin ' + o.Label)
            matched[candidates[0]['ref']] = (o, candidates[0])
        planes = {side: sorted({round(o.getGlobalPlacement().Base.z - r['models'][0]['offset'][2], 6)
                               for o, r in matched.values() if r['side'] == side}) for side in ('F','B')}
        # One rigid translation for the entire populated board preserves native
        # front/back offsets. Anchor the facing surface to its native model plane:
        # MB F at Z0; module uses native body-base translation +gap, retaining
        # its negative bottom mounting offset as in check_underside.py.
        # Board body uses configured full thickness.
        anchor_side = 'F' if label == 'motherboard' else 'B'
        if len(planes[anchor_side]) != 1:
            raise ValueError('Ambiguous mounting plane ' + label)
        zshift = -planes['F'][0] if label == 'motherboard' else gap
        xyshift = (ox-50+(dx if label=='module' else 0), -oy+50-(dy if label=='module' else 0))
        by_board[label] = []
        report['datums'][label] = {'thickness_mm': b['thickness_mm'], 'copper_layers': b['copper_layers'],
                                 'native_planes_z_mm': planes, 'rigid_z_translation_mm': zshift,
                                 'native_bottom_offset_retained': label == 'module',
                                 'nominal_body_z_mm': [-b['thickness_mm'],0] if label=='motherboard' else [gap,gap+b['thickness_mm']]}
        for ref, (o,r) in matched.items():
            name = label+'_'+ref
            s = move(global_shape(o), (*xyshift,zshift))
            provenance = ('Assigned custom model; see model manifest' if '/hardware/boards/shared/footprints/' in r['models'][0]['file']
                          else 'Assigned KiCad representative package model')
            add(name,s,provenance,(.48,.48,.50) if ref.startswith('J') else (.22,.22,.24))
            by_board[label].append(name)
            report['components'][name] = {'side': r['side'], 'value': r['value'], 'model': r['models'][0]['file'],
                                         'provenance': provenance, 'bbox_mm': bounds(s)}
        App.closeDocument(d.Name)
        body = Part.read(b['body_step'])
        raw = bounds(body)
        m = App.Matrix(); m.A33 = b['thickness_mm']/body.BoundBox.ZLength
        body = body.transformGeometry(m)
        z = -b['thickness_mm'] if label=='motherboard' else gap
        body = move(body, (*xyshift,z-raw[2]*m.A33))
        add(label+'_body',body,'Native KiCad XY/holes, Z scaled to configured full board thickness',(.08,.43,.27) if label=='motherboard' else (.10,.27,.53))
    # Derive host lateral registration from all four current Pmod footprints.
    pm = [row('motherboard',r)['xy'][0]-50 for r in ('J2','J18','J19','J20')]
    host_meta = inv['host']
    host_centers = [13.55010498 + host_meta['pmod_center_pitch_mm']*i for i in range(4)]
    shifts = [a-b for a,b in zip(pm,host_centers)]
    if max(shifts)-min(shifts) > .002:
        raise ValueError('Current four-Pmod pitch does not match host')
    hshift = (sum(shifts)/4,-host_meta['host_outline_vertex_envelope_xyz_mm'][1][0]+inv['edge_gap_mm'],0)
    report['datums']['host_translation_mm'] = hshift
    d = import_doc(inv['host_step'],'AMDSource')
    names = {'KR260':'KR260_STARTKIT_ASM','Fan':'FANSINK_ASM_1_ASM','SFP':'CAGE_MOLEX_0747540101_L_PIPE_1_ASM'}
    sockets = []
    for i in range(4):
        name = 'HDR_F2X6_2_ASM_2_ASM_1_ASM_1_AS_ASM'+('' if i==0 else '%03d'%i)
        sockets.append(move(global_shape(d.getObject(name)),hshift))
    for short,name in names.items():
        add(short,move(global_shape(d.getObject(name)),hshift),'AMD XTP744 A02 STEP',(.23,.35,.27) if short=='KR260' else (.42,.43,.45))
    App.closeDocument(d.Name)
    styles['Fan']['hidden'] = True
    styles['SFP']['hidden'] = True
    def solid_key(s):
        return tuple(round(x,5) for x in bounds(s))+(round(s.Volume,5),)
    contacts = set()
    for s in sockets:
        largest=max(q.Volume for q in s.Solids)
        contacts.update(solid_key(q) for q in s.Solids if q.Volume<largest-1)
    host_solids = [s for s in shapes['KR260'].Solids if solid_key(s) not in contacts]
    excluded=len(shapes['KR260'].Solids)-len(host_solids)
    if excluded != 48:
        raise ValueError('Expected 48 generic mating contact solids; got '+str(excluded))
    report['exceptions'].append({'reason':'Intended Pmod mating contacts', 'host_contact_solids_excluded':excluded})
    # An invalid imported compound is not an electrical/mechanical collision.
    # Inspect each constituent; any invalid solid is covered conservatively by
    # its AABB in analysis, never silently omitted. Keep original source for view.
    topology={'compound_valid': shapes['KR260'].isValid(), 'solid_count':len(shapes['KR260'].Solids),
              'invalid_solids_replaced_by_envelopes': []}
    checked=[]
    for i,s in enumerate(host_solids):
        if s.isValid():
            checked.append(s)
        else:
            b=bounds(s)
            topology['invalid_solids_replaced_by_envelopes'].append({'index':i,'bbox_mm':b})
            if min(b[j+3]-b[j] for j in range(3))<=0:
                raise ValueError('Invalid degenerate host solid cannot be bounded')
            checked.append(Part.makeBox(b[3]-b[0],b[4]-b[1],b[5]-b[2],V(*b[:3])))
    host_solids=checked
    report['host_topology']=topology
    print('Host topology: '+json.dumps(topology),flush=True)
    # Current hole centers are authoritative; supports use nominal candidate sizes.
    def ring(x,y,z,outer,inner,height):
        return Part.makeCylinder(outer/2,height,V(x,y,z)).cut(Part.makeCylinder(inner/2,height,V(x,y,z)))
    mbt=inv['boards']['motherboard']['thickness_mm']; mt=inv['boards']['module']['thickness_mm']
    supports=[]
    for i in range(1,5):
        r=row('module','H'+str(i)); x,y=r['xy'][0]-50+dx,-r['xy'][1]+50-dy
        candidates=[r for r in inv['boards']['motherboard']['rows'] if r['ref'].startswith('H') and math.hypot(r['xy'][0]-50-x,-r['xy'][1]+50-y)<.001]
        if len(candidates)!=1:
            raise ValueError('Module support does not align with motherboard')
        for suffix,s in [('spacer',ring(x,y,0,4,2.2,gap)),('lower_washer',ring(x,y,-mbt-.3,5,2.2,.3)),
                         ('upper_washer',ring(x,y,gap+mt,5,2.2,.3)),
                         ('screw',Part.makeCylinder(2,1.6,V(x,y,-mbt-1.9)).fuse(Part.makeCylinder(1,8,V(x,y,-mbt-.3))))]:
            name='Support%d_%s'%(i,suffix);add(name,s,'Nominal M2 hardware; threads omitted',(.67,.68,.70));supports.append(name)
        z=gap+mt+.3; rr=4/math.sqrt(3)
        pts=[V(x+rr*math.cos(a*math.pi/3),y+rr*math.sin(a*math.pi/3),z) for a in range(7)]
        nut=Part.Face(Part.Wire(Part.makePolygon(pts).Edges)).extrude(V(0,0,1.6)).cut(Part.makeCylinder(1,1.6,V(x,y,z)))
        name='Support%d_nut'%i;add(name,nut,'Nominal DIN934 M2 envelope',(.67,.68,.70));supports.append(name)
    report['datums']['m2_screw_protrusion_past_nut_mm']=8-(mbt+.3+gap+mt+.3+1.6)
    floor=shapes['KR260'].BoundBox.ZMin
    for i in range(1,5):
        r=row('motherboard','H'+str(i)); x,y=r['xy'][0]-50,-r['xy'][1]+50
        name='Base_support%d'%i
        add(name,ring(x,y,floor,6,3.2,-mbt-floor),'Nominal OD6 support to host lowest plane; length is a planning value',(.70,.62,.25));supports.append(name)
    report['datums']['base_support_length_mm']=-mbt-floor
    # Keep connector access checks explicit: these are allowances, not sourced cables.
    access=[]
    usb=json.loads((HW / 'shared/references/mechanical/assembly-access.json').read_text())['usb']
    mouth=usb['locator_local_y']+usb['locator_to_mouth']
    start=mouth+usb['plug_body_gap_assumed']
    half,depth,h=usb['allowance_width']/2,usb['allowance_depth'],usb['plug_height_allowance']
    report['datums']['usb_mouth_inset_mm']=round(usb['locator_to_routed_edge']-usb['locator_to_mouth'],3)
    for label in ('motherboard','module'):
        r=row(label,'J3')
        if r['value']!='TYPE-C-31-M-12':
            raise ValueError('Recheck J3 access for the selected receptacle')
        x=r['xy'][0]-50+(dx if label=='module' else 0)
        y=-r['xy'][1]+50-(dy if label=='module' else 0)
        z=(0 if label=='motherboard' else gap+mt)+usb['axis_height_above_its_pcb_top']-h/2
        a=math.radians(r['rotation'])
        corners=[(-half,start),(half,start),(half,start+depth),(-half,start+depth),(-half,start)]
        poly=[V(x+u*math.cos(a)+v*math.sin(a),y+u*math.sin(a)-v*math.cos(a),z) for u,v in corners]
        s=Part.Face(Part.Wire(Part.makePolygon(poly).Edges)).extrude(V(0,0,h))
        name=label+'_USB_plug_allowance'
        add(name,s,'HRO plug planning envelope with assumed shoulder gap',(.50,.70,.85),75)
        access.append(name)
    # Rebuild access allowances from current header bodies and fixed host datums.
    hat=host_meta['neighbor_envelopes_xyz_mm']['HAT_J21']
    hx=(hat[0][0]+hat[0][1])/2+hshift[0]
    hy=(hat[1][0]+hat[1][1])/2+hshift[1]
    mbhat=shapes['motherboard_J21'].BoundBox
    mx,my=(mbhat.XMin+mbhat.XMax)/2,(mbhat.YMin+mbhat.YMax)/2
    add('Host_HAT_access',Part.makeBox(12,60,18,V(hx-6,hy-30,0)),
        '60x12x18 mm IDC mating allowance; host connector contact is intentional',(.3,.5,.9),75)
    add('Motherboard_HAT_access',Part.makeBox(60,12,18,V(mx-30,my-6,0)),
        '60x12x18 mm IDC mating allowance; J21 contact is intentional',(.3,.5,.9),75)
    route=[V(hx,hy,12),V(174,hy,35),V(174,-12,35),V(mx,-12,35),V(mx,my,12)]
    halfwidth=51.308/2;halfthick=.9652/2;ribbon=[]
    for a,b in zip(route,route[1:]):
        direction=b-a;width=V(-direction.y,direction.x,0);width.normalize();width*=halfwidth
        normal=direction.cross(width);normal.normalize();normal*=halfthick
        wires=[]
        for c in (a,b):
            pts=[c+width+normal,c-width+normal,c-width-normal,c+width-normal]
            wires.append(Part.makePolygon(pts+[pts[0]]))
        ribbon.append(Part.makeLoft(wires,True,True))
    turns=[Part.makeBox(2*halfwidth,2*halfwidth,10,V(p.x-halfwidth,p.y-halfwidth,p.z-5)) for p in route[1:-1]]
    for name,ss in [('HAT_ribbon_route_allowance',ribbon),('HAT_ribbon_turn_allowance',turns)]:
        add(name,Part.makeCompound(ss),'Full-width section / corner envelopes; no developable ribbon or bend qualification',(.3,.5,.9),80);access.append(name)
    fan=shapes['Fan'].BoundBox
    report['ribbon']={'waypoints_mm':[list(p) for p in route],
                     'centerline_length_mm':sum((b-a).Length for a,b in zip(route,route[1:])),
                     'candidate_cable_length_mm':300,'width_mm':51.308,
                     'fan_projection_overlap':[q.BoundBox.XMin<fan.XMax and q.BoundBox.XMax>fan.XMin and q.BoundBox.YMin<fan.YMax and q.BoundBox.YMax>fan.YMin for q in ribbon+turns],
                     'limit':'Sections/turns are space reservations, not a continuous cable or validated bend/twist.'}
    sfp=shapes['SFP'].BoundBox;sx=(sfp.XMin+sfp.XMax)/2
    add('SFP_accessory_allowance',Part.makeBox(20,117,21,V(sx-10,-125,-3)),
        '20mm wide planning corridor; actual SFP/latch/boot not selected',(.9,.55,.15),80)
    # Solid interference + nearest distance with broad-phase per-solid pruning.
    targets={'host_without_mating_contacts':host_solids,
             'motherboard_body':shapes['motherboard_body'].Solids,'module_body':shapes['module_body'].Solids,
             'supports':[q for n in supports for q in shapes[n].Solids],
             'fan':shapes['Fan'].Solids}
    cache={name:[(s,bounds(s)) for s in ss] for name,ss in targets.items()}
    def test(name,s,target):
        ab=bounds(s); candidates=sorted((lower(ab,b),i,q) for i,(q,b) in enumerate(cache[target]))
        closest=float('inf');volume=0.;tested=0;fallback=False
        fa=Part.makeCompound(s.Faces)
        for lb,i,q in candidates:
            if lb>closest+1e-7:break
            common=s.common(q) if lb<1e-7 else None
            v=0. if common is None or common.isNull() else common.Volume
            volume+=v
            d=0. if v>1e-9 else fa.distToShape(Part.makeCompound(q.Faces))[0]
            if d<lb-1e-6:
                d=lb;fallback=True
            closest=min(closest,d);tested+=1
        result={'component':name,'target':target,'intersection_mm3':volume,'clearance_mm':closest,
                'conservative_distance_fallback':fallback,'solids_tested':tested,'pass':volume<1e-6}
        report['checks'].append(result)
        if not result['pass']:report['findings'].append(result)
    for label,names in by_board.items():
        for name in names:
            for target in ('host_without_mating_contacts','supports','module_body' if label=='motherboard' else 'motherboard_body'):
                test(name,shapes[name],target)
        print('Checked '+label+' components',flush=True)
    for a in by_board['motherboard']:
        for b in by_board['module']:
            if lower(bounds(shapes[a]),bounds(shapes[b]))>1e-7:continue
            v=shapes[a].common(shapes[b]).Volume
            if v<1e-6:continue
            record={'a':a,'b':b,'intersection_mm3':v}
            if a=='motherboard_J1' and b=='module_J1':
                record['reason']='Intentional overlap of non-interlocking HCTL housing envelopes';report['exceptions'].append(record)
            else:report['findings'].append(record)
    for name in access:
        for target in targets:
            test(name,shapes[name],target)
        # Plug allowance against every actual populated component except its own connector.
        for comp in report['components']:
            if comp==name.split('_USB')[0]+'_J3' or lower(bounds(shapes[name]),bounds(shapes[comp]))>1e-7:continue
            v=shapes[name].common(shapes[comp]).Volume
            if v>1e-6:report['findings'].append({'a':name,'b':comp,'intersection_mm3':v})
    for name in ('Host_HAT_access','Motherboard_HAT_access','SFP_accessory_allowance'):
        for target in ('motherboard_body','module_body','supports','fan'):
            test(name,shapes[name],target)
        for comp in report['components']:
            if comp=='motherboard_J21' and name=='Motherboard_HAT_access':continue
            if lower(bounds(shapes[name]),bounds(shapes[comp]))>1e-7:continue
            v=shapes[name].common(shapes[comp]).Volume
            if v>1e-6:report['findings'].append({'a':name,'b':comp,'intersection_mm3':v})
    for name in ('motherboard_body','module_body'):
        test(name,shapes[name],'host_without_mating_contacts')
        test(name,shapes[name],'supports')
    for name in supports:
        test(name,shapes[name],'host_without_mating_contacts')
    verify_files(inv['files_sha256'])
    report['status']='FINDINGS' if report['findings'] else 'PASS_NOMINAL_SCREEN'
    report['component_count']=len(report['components'])
    doc.recompute();doc.saveAs(str(out/'current-assembly.FCStd'))
    write_json(out/'view-styles.json',styles)
    write_json(out/'review.json',report)
    lines=['# Current populated assembly review','',report['status'],'',
           f"{report['component_count']} modeled components; {len(report['checks'])} solid checks. Source hashes in review.json.",'',
           '## Findings','']+[json.dumps(r) for r in report['findings']]+['','## Expected model overlaps','']+[json.dumps(r) for r in report['exceptions']]+['','## Limits','']+['- '+x for x in report['limitations']]
    (out/'review.md').write_text('\n'.join(lines)+'\n')
    return {'status':report['status'],'components':report['component_count'],'checks':len(report['checks']),'findings':report['findings'],'datums':report['datums']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('prepare','check'))
    parser.add_argument('--output',type=Path,default=DEFAULT)
    parser.add_argument('--cli',default=os.environ.get('KICAD_CLI',CLI))
    parser.add_argument('--model-root',type=Path,default=Path(os.environ.get('KICAD10_3DMODEL_DIR',MODEL_ROOT)))
    parser.add_argument('--freecad-lib',default=os.environ.get('FREECAD_LIB_DIR',LIB))
    parser.add_argument('--host-archive', default=os.environ.get('KR260_STEP_ARCHIVE'))
    parser.add_argument('--host-step', type=Path, default=os.environ.get(
        'KR260_STEP', HW.parents[1] / 'artifacts/boards/KR260-A02.stp'))
    parser.add_argument('--gap',type=float,default=2.)
    args=parser.parse_args()
    result=prepare(args) if args.stage=='prepare' else check(args)
    print(json.dumps(result,indent=2))
    return 1 if result['status']=='FINDINGS' else 0

if __name__=='__main__':
    sys.exit(main())
