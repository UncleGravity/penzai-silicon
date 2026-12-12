"""Geometry-specific finite-pad capacitance screen; no CAD writes."""
import argparse,hashlib,json,time
from pathlib import Path
import numpy as np
from electrostatic import solve
ROOT=Path(__file__).resolve().parents[4]
HERE=Path(__file__).resolve().parent


def roundrect(x,y,cx,cy,width,height,radius):
    dx=np.maximum(abs(x-cx)-(width/2-radius),0)
    dy=np.maximum(abs(y-cy)-(height/2-radius),0)
    return dx*dx+dy*dy<=radius*radius


def subdivisions(a,b,step):
    return np.linspace(a,b,max(1,int(np.ceil((b-a)/step)))+1)


def geometry(native,step=.04,cutout=None,margin=.8,top=.7,width=.132,mask=.0254,zstep=.01):
    # Preserve the measured centers; width is the explicit release candidate.
    # Native pads are .8 x .95 mm rotated90deg, radius .2 mm.
    p=[v for v in native['pads'] if v['name'].startswith(('R314.','R315.'))]
    assert len(p)==4
    xmin=min(v['xy_mm'][0] for v in p)-.475-margin;xmax=max(v['xy_mm'][0] for v in p)+.475+margin
    ymin=min(v['xy_mm'][1] for v in p)-.4-margin;ymax=max(v['xy_mm'][1] for v in p)+.4+margin
    x=subdivisions(xmin,xmax,step);y=subdivisions(ymin,ymax,step)
    # Final JLC08161H-3313 stack: outer dielectric .0994, In1 copper .0152,
    # core .1, In2 copper .0152, prepreg .3568, next ground In3.
    # In2 is not a plane and has no routed copper in this measured pad region.
    zbreaks=[-.6018,-.5866,-.2298,-.2146,-.1146,-.0994,0,mask,.04064,.08,.2,top]
    zbreaks=sorted(set(zbreaks));z=[]
    for a,b in zip(zbreaks,zbreaks[1:]):
        dz=min(step,zstep) if -.1146<=a<.08 else min(step,.05)
        z.extend(subdivisions(a,b,dz)[:-1])
    z=np.array(z+[zbreaks[-1]])
    xc=(x[:-1]+x[1:])/2;yc=(y[:-1]+y[1:])/2;zc=(z[:-1]+z[1:])/2
    X,Y=np.meshgrid(xc,yc,indexing='ij');shape=(len(xc),len(yc),len(zc))
    epsilon=np.ones(shape);fixed=np.full(shape,-1,dtype=np.int8)
    epsilon[:,:,zc<0]=4.1
    epsilon[:,:,zc<-.1146]=4.36
    epsilon[:,:,zc<-.2146]=4.16
    epsilon[:,:,(zc>0)&(zc<mask)]=3.8
    fixed[:,:,zc<-.5866]=0
    plane=(zc>-.1146)&(zc<-.0994)
    holes=np.zeros(X.shape,dtype=bool)
    for pad in p:
        assert pad['size_mm']==[.8,.95] and pad['orientation_deg']==90 and pad['radius_mm']==.2
        cx,cy=pad['xy_mm'];label=1 if pad['name'].startswith('R314.') else 2
        region=roundrect(X,Y,cx,cy,.95,.8,.2)
        fixed[region,:]=np.where((zc>=0)&(zc<.04064),label,fixed[region,:])
        # Exposed solder pads: no uniform mask directly over their top surface.
        opening=roundrect(X,Y,cx,cy,1.0,.85,.225)
        epsilon[opening,:]=np.where(zc>=0,1,epsilon[opening,:])
        if cutout is not None:holes|=roundrect(X,Y,cx,cy,.95+2*cutout,.8+2*cutout,.2+cutout)
    fixed[:,:,plane]=np.where(holes[:,:,None],fixed[:,:,plane],0)
    for track in native['tracks']:
        if track['layer']!=0 or track['kind']!='PCB_TRACK' or '/USB_D' not in track['net']:continue
        a=np.asarray(track['start_mm']);b=np.asarray(track['end_mm']);v=b-a
        u=np.clip(((X-a[0])*v[0]+(Y-a[1])*v[1])/np.dot(v,v),0,1)
        trace=(X-a[0]-u*v[0])**2+(Y-a[1]-u*v[1])**2<=(width-.00635)**2/4
        label=1 if '/USB_DM' in track['net'] else 2
        fixed[trace,:]=np.where((zc>=0)&(zc<.04064),label,fixed[trace,:])
    # Neumann side/top boundaries: repeat with larger margin/top to measure
    # boundary sensitivity. In3 is the finite-distance bottom reference.
    return (x,y,z),epsilon,fixed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native',type=Path,default=ROOT/'build/boards/usb/native.json')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--step',type=float,default=.04)
    parser.add_argument('--cutout',type=float)
    parser.add_argument('--margin',type=float,default=.8)
    parser.add_argument('--top',type=float,default=.7)
    parser.add_argument('--width',type=float,default=.132)
    parser.add_argument('--mask',type=float,default=.0254)
    parser.add_argument('--z-step',type=float,default=.01)
    args=parser.parse_args();native=json.loads(args.native.read_text())
    edges,epsilon,fixed=geometry(native,args.step,args.cutout,args.margin,args.top,args.width,args.mask,args.z_step)
    print('Prepared',fixed.shape,'free',(fixed<0).sum(),flush=True)
    result=solve(edges,epsilon,fixed,[0,-.5,.5]);result.update(board_sha256=native['board_sha256'],native_sha256=hashlib.sha256(args.native.read_bytes()).hexdigest(),grid_step_mm=args.step,near_surface_z_step_mm=args.z_step,cutout_margin_mm=args.cutout,domain_margin_mm=args.margin,top_mm=args.top,candidate_width_mm=args.width,candidate_gap_mm=.27-args.width,mask_slab_mm=args.mask,differential_capacitance_pf=result['energy_fj']*.002,source_sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (Path(__file__),HERE/'electrostatic.py')},limits=['Finite-region quasi-static capacitance, not USB differential impedance or a full-wave reflection model.','Ground cutouts are four equal rounded rectangles on In1 only; In3 remains continuous.','Component body/terminal metal, solder and neighboring non-USB copper are omitted.','Trace thickness .04064mm and mean etched trace width nominal minus .00635mm follow JLC calculator inputs.','An exposed-pad opening plus uniform inter-trace mask approximates soldermask; true conformal coating is not solved.'])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(result),flush=True)
if __name__=='__main__':main()
