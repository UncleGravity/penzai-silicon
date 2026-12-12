"""Uniform quasi-TEM differential line cross-section using the FV solver.

The one-cell invariant propagation dimension has Neumann boundaries, making
this a 2-D section solve. Air-filled capacitance gives quasi-TEM inductance;
that relationship is deliberately not applied to finite pads.py geometry.
"""
import argparse,hashlib,json,math
from pathlib import Path
import numpy as np
from electrostatic import solve
from pads import subdivisions
C0=299792458.


def section(width,gap,step,mask,margin=.6,top=.7,air=False):
    pitch=width+gap;mean=width-.00635
    intervals=[(-pitch/2-mean/2,-pitch/2+mean/2),(pitch/2-mean/2,pitch/2+mean/2)]
    xbreaks=sorted([intervals[0][0]-margin,*[v for q in intervals for v in q],intervals[-1][1]+margin]);x=[]
    for a,b in zip(xbreaks,xbreaks[1:]):x.extend(subdivisions(a,b,step)[:-1])
    x=np.array(x+[xbreaks[-1]]);y=np.array([0,1.])
    zbreaks=sorted(set([-.1146,-.0994,0,.04064,mask,.08,top]));z=[]
    for a,b in zip(zbreaks,zbreaks[1:]):z.extend(subdivisions(a,b,step)[:-1])
    z=np.array(z+[zbreaks[-1]])
    xc=(x[:-1]+x[1:])/2;zc=(z[:-1]+z[1:])/2
    shape=(len(xc),1,len(zc));fixed=np.full(shape,-1,dtype=np.int8);epsilon=np.ones(shape)
    if not air:epsilon[:,:,zc<0]=4.1;epsilon[:,:,(zc>=0)&(zc<mask)]=3.8
    fixed[:,:,zc<-.0994]=0
    for k,(a,b) in enumerate(intervals):
        region=(xc>=a)&(xc<b)
        fixed[region,:,:]=np.where(((zc>=0)&(zc<.04064))[None,None,:],k+1,fixed[region,:,:])
    result=solve((x,y,z),epsilon,fixed,[0,-.5,.5],maxiter=8000)
    result['differential_capacitance_F_per_m']=result['energy_fj']*2e-12
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--width',type=float,default=.132);p.add_argument('--gap',type=float,default=.138);p.add_argument('--step',type=float,default=.002);p.add_argument('--mask',type=float,default=.05588);p.add_argument('--margin',type=float,default=.6);p.add_argument('--top',type=float,default=.7);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    filled=section(a.width,a.gap,a.step,a.mask,a.margin,a.top);vacuum=section(a.width,a.gap,a.step,a.mask,a.margin,a.top,True)
    cd=filled['differential_capacitance_F_per_m'];cv=vacuum['differential_capacitance_F_per_m']
    result=dict(width_mm=a.width,gap_mm=a.gap,grid_mm=a.step,mask_slab_mm=a.mask,margin_mm=a.margin,top_mm=a.top,height_mm=.0994,dielectric_er=4.1,finished_copper_mm=.04064,mean_width_reduction_mm=.00635,z_diff_ohm=1/(C0*math.sqrt(cd*cv)),delay_ps_per_mm=math.sqrt(cd/cv)/C0*1e9,filled=filled,vacuum=vacuum,source_sha256={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (Path(__file__),Path(__file__).with_name('pads.py'),Path(__file__).with_name('electrostatic.py'))},limits=['Uniform section with rectangular mean etched width and uniform mask slab; not a fabricator result or USB qualification.','Thinner mask slab leaves trace top uncovered; thick slab covers it. They are approximate coating sensitivities, not manufacturing bounds.'])
    with a.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(result),flush=True)
if __name__=='__main__':main()
