import argparse,hashlib,json,sys
from pathlib import Path
if not __debug__:raise SystemExit('Run without -O; geometry assertions are required.')
import wx
app=wx.App(False);wx.Log.EnableLogging(False)
import pcbnew as p
root=Path(__file__).resolve().parents[4]
parser=argparse.ArgumentParser(description='Read native USB pad/trace geometry; never write CAD.')
parser.add_argument('--board',type=Path,default=root/'hardware/boards/ecp5-module/ecp5-module.kicad_pcb')
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();boardpath=args.board.resolve();digest=hashlib.sha256(boardpath.read_bytes()).hexdigest();board=p.LoadBoard(str(boardpath))
xy=lambda q:[p.ToMM(q.x),p.ToMM(q.y)]
region=[76.5,83.5,93.3,99.1]
def inside(q):return region[0]<=q[0]<=region[1] and region[2]<=q[1]<=region[3]
pads=[]
for f in board.GetFootprints():
 for pad in f.Pads():
  at=xy(pad.GetPosition())
  if inside(at):
   pads.append(dict(name=f.GetReference()+'.'+pad.GetNumber(),net=pad.GetNetname(),xy_mm=at,size_mm=xy(pad.GetSize()),orientation_deg=pad.GetOrientationDegrees(),shape=pad.GetShape(),radius_mm=p.ToMM(pad.GetRoundRectCornerRadius()),layers=list(pad.GetLayerSet().CuStack())))
tracks=[]
for t in board.GetTracks():
 a,b=xy(t.GetStart()),xy(t.GetEnd())
 if inside(a) or inside(b):tracks.append(dict(net=t.GetNetname(),kind=t.GetClass(),start_mm=a,end_mm=b,width_mm=p.ToMM(t.GetWidth(p.F_Cu) if t.GetClass()=='PCB_VIA' else t.GetWidth()),layer=int(t.GetLayer())))
planes={}
for layer in (p.In1_Cu,p.In2_Cu,p.In3_Cu):
 zs=[z for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname()=='GND' and z.GetLayerSet().Contains(layer)]
 polys=[z.GetFilledPolysList(layer) for z in zs]
 rows=[]
 for x in (78.675,79.15,79.625,80.375,80.85,81.325):
  for y in (94.5,94.975,95.375,95.775,96.2,96.625,97.025,97.425,97.9):
   v=p.VECTOR2I(p.FromMM(x),p.FromMM(y)); rows.append([x,y,any(q.Contains(v) or q.PointOnEdge(v) for q in polys)])
 planes[board.GetLayerName(layer)]=dict(zones=len(zs),samples=rows)
assert hashlib.sha256(boardpath.read_bytes()).hexdigest()==digest
out=args.output;assert not out.exists();out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(dict(board=str(boardpath),board_sha256=digest,kicad_version=p.Version(),region_mm=region,pads=pads,tracks=tracks,planes=planes),indent=2)+'\n');print(json.dumps(dict(pads=len(pads),tracks=len(tracks),output=str(out))))
