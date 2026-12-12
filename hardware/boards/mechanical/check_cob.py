"""Check current motherboard models against the populated Run 2 CoB underside."""
import os
import sys
sys.path.insert(0,os.environ.get('FREECAD_LIB_DIR','/Applications/FreeCAD.app/Contents/Resources/lib'))
import FreeCAD as App
import Part

import argparse
import hashlib
import json
from pathlib import Path

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--directory',type=Path,required=True)
directory=parser.parse_args().directory.resolve()
h=directory
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def bounds(s):
 b=s.BoundBox;return[b.XMin,b.YMin,b.ZMin,b.XMax,b.YMax,b.ZMax]
report=json.loads((directory/'review.json').read_text())
sources=dict(report['source_sha256'])
for path,expected in sources.items():assert sha(path)==expected,path
inventory=json.loads((directory/'inputs.json').read_text())
carrier=inventory['boards']['motherboard']
connector=next(r for r in carrier['rows'] if r['ref']=='J1')
if carrier['origin'] != [50.,50.] or connector['xy'] != [110.,120.] or connector['rotation'] != 0 or inventory['gap_mm'] != 2:
    raise ValueError('CoB transform requires the reviewed socket datum and 2 mm gap')
population=json.loads((h/'cob-native-population.json').read_text())
assert sha(population['source'])==population['sha256']
conn=next(r for r in population['footprints'] if r['ref']=='U101');cx,cy=conn['xy']
doc=App.openDocument(str(directory/'current-assembly.FCStd'))
caps=Part.read(str(h/'cob-native-capacitors.step'))
assert len(caps.Solids)==8
shapes={};caprows=[]
for row in population['footprints']:
 if not row['ref'].startswith('C') or row['side']!='B' or row['dnp']:continue
 candidates=[s for s in caps.Solids if abs(s.BoundBox.Center.x-row['xy'][0])<1e-6 and abs(s.BoundBox.Center.y+row['xy'][1])<1e-6]
 assert len(candidates)==1,row['ref']
 s=candidates[0].copy();s.rotate(App.Vector(),App.Vector(0,0,1),-90);s.translate(App.Vector(60+cy,cx-70,2));shapes[row['ref']]=s
 caprows.append({'ref':row['ref'],'native_xy_mm':row['xy'],'motherboard_xy_mm':[110-(row['xy'][1]-cy),120+(row['xy'][0]-cx)],'body_bbox_world_xyz_mm':bounds(s)})
assert len(shapes)==8
body=Part.read(str(h/'cob-native-board.step'));bb=body.BoundBox
m=App.Matrix();m.A33=.747/bb.ZLength;body=body.transformGeometry(m)
body.translate(App.Vector(0,0,-body.BoundBox.ZMin));body.rotate(App.Vector(),App.Vector(0,0,1),-90);body.translate(App.Vector(60+cy,cx-70,2));shapes['CoB_board']=body
# Use the reviewed exact-part HCTL plug envelope; the upstream connector model
# has an unrelated library variable/scale, so it is not silently trusted.
plug=doc.getObject('module_J1').Shape.copy()
module_mount=report['datums']['module']['native_planes_z_mm']['B'][0]+report['datums']['module']['rigid_z_translation_mm']
cob_mount=2+max(s.BoundBox.ZMax for s in caps.Solids)
plug.translate(App.Vector(0,0,cob_mount-module_mount));shapes['CoB_HCTL_plug_envelope']=plug
checks=[];findings=[];exceptions=[]
mbnames=[n for n in report['components'] if n.startswith('motherboard_')]
for name in mbnames:
 s=doc.getObject(name).Shape
 for target,t in shapes.items():
  dist=s.distToShape(t)[0]
  if not s.BoundBox.intersect(t.BoundBox):volume=0
  else:
   common=s.common(t);volume=0 if common.isNull() else common.Volume
  row={'motherboard_component':name,'target':target,'distance_mm':dist,'intersection_mm3':volume}
  if volume>1e-6 and name=='motherboard_J1' and target=='CoB_HCTL_plug_envelope':exceptions.append({**row,'reason':'Known overlap of mated socket/plug housing envelopes; no cavities modeled.'})
  elif volume>1e-6:findings.append(row)
  checks.append(row)
front_refs=[n for n in mbnames if report['components'][n]['side']=='F']
front_nearest=[min((x for x in checks if x['motherboard_component']==name and x['target'].startswith('C1')),key=lambda x:x['distance_mm']) for name in front_refs]
for path in [Path(__file__).resolve(),directory/'review.json',directory/'current-assembly.FCStd',h/'cob-native-population.json',h/'cob-native-capacitors.step',h/'cob-native-board.step',Path(population['source'])]:sources[str(path)]=sha(path)
for path,expected in sources.items():assert sha(path)==expected,path
out={'status':'FINDINGS' if findings else 'PASS_NOMINAL_SCREEN','scope':__doc__,'source_sha256':sources,'cob_sha256':population['sha256'],'cob_capacitors':sorted(caprows,key=lambda r:r['ref']),'cob_board_body_bbox_mm':bounds(body),'cob_bottom_mount_z_mm':cob_mount,'motherboard_modeled_components':len(mbnames),'checks':checks,'nearest_capacitor_to_each_front_component':front_nearest,'exceptions':exceptions,'findings':findings,'limits':['Nominal 2mm mating gap and representative assigned component models; manufacturing tolerances, solder and board bow excluded.','The CoB top die/encapsulation is on the far side of its board and does not enter this underside mating gap.','HCTL connector envelope is the exact-part reviewed module model; intentional housing-envelope overlap is reported.']}
(directory/'cob-populated-fit.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k not in ['source_sha256','checks','nearest_capacitor_to_each_front_component','cob_capacitors']},indent=2))
sys.exit(1 if findings else 0)
