"""Finite-volume 3-D electrostatics for small finite PCB copper regions.

Geometry units are mm. Face conductances use series dielectric distances and
terminate at conductor surfaces, not conductor-cell centres. The result is a
capacitance comparison, not a full-wave or impedance/compliance simulation.
"""
import time
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import cg,LinearOperator
EPS0=8.8541878128e-12


def solve(edges,epsilon,fixed,volts,rtol=1e-9,maxiter=3000):
    """Cell-centred FV; fixed=-1 is dielectric, >=0 indexes conductor voltage."""
    shape=fixed.shape;assert epsilon.shape==shape
    lengths=[np.diff(axis)*1e-3 for axis in edges]
    assert tuple(len(x) for x in lengths)==shape
    free=fixed<0;index=np.full(shape,-1,dtype=np.int64);index[free]=np.arange(free.sum());n=int(free.sum())
    diagonal=np.zeros(n);rhs=np.zeros(n);rr=[];cc=[];vv=[];faces=[]
    for axis in range(3):
        left=[slice(None)]*3;right=list(left);left[axis]=slice(None,-1);right[axis]=slice(1,None);left=tuple(left);right=tuple(right)
        a,b=index[left],index[right];fa,fb=fixed[left],fixed[right];ea,eb=epsilon[left],epsilon[right]
        width=lengths[axis];dims=[1,1,1];dims[axis]=len(width)-1
        da=width[:-1].reshape(dims)/2;db=width[1:].reshape(dims)/2
        area=np.ones([shape[k] if k!=axis else 1 for k in range(3)])
        for other in range(3):
            if other==axis:continue
            dims=[1,1,1];dims[other]=shape[other];area=area*lengths[other].reshape(dims)
        denominator=np.where(fa<0,da/ea,0)+np.where(fb<0,db/eb,0)
        # Equal-voltage conductor neighbours need no face. Different fixed
        # conductors touching are a geometry short, not a capacitor.
        both=(fa>=0)&(fb>=0)
        assert not np.any(both & (np.asarray(volts)[np.maximum(fa,0)]!=np.asarray(volts)[np.maximum(fb,0)])), 'Touching conductors have different potentials'
        g=np.broadcast_to(area,denominator.shape)/np.where(both,np.inf,denominator)
        for i,j,fi,fj in ((a,b,fa,fb),(b,a,fb,fa)):
            use=i>=0;np.add.at(diagonal,i[use],g[use])
            inside=use&(j>=0);rr.append(i[inside]);cc.append(j[inside]);vv.append(-g[inside])
            boundary=use&(fj>=0);np.add.at(rhs,i[boundary],g[boundary]*np.asarray(volts)[fj[boundary]])
        faces.append((left,right,g))
    matrix=sparse.coo_matrix((np.concatenate(vv),(np.concatenate(rr),np.concatenate(cc))),shape=(n,n)).tocsr()+sparse.diags(diagonal)
    precondition=LinearOperator((n,n),matvec=lambda x:x/diagonal)
    count=[0]
    def callback(x):count[0]+=1
    started=time.monotonic();potential,info=cg(matrix,rhs,M=precondition,rtol=rtol,atol=1e-16,maxiter=maxiter,callback=callback)
    residual=float(np.linalg.norm(matrix@potential-rhs)/max(np.linalg.norm(rhs),1e-30))
    if info or residual>max(rtol*2,1e-10):raise RuntimeError(f'Electrostatic solve did not converge: info={info} residual={residual}')
    full=np.zeros(shape);full[free]=potential
    for k,v in enumerate(volts):full[fixed==k]=v
    charge=np.zeros(len(volts));energy=0.
    for left,right,g in faces:
        dv=full[left]-full[right];energy+=float(np.sum(g*dv*dv))*EPS0/2
        for k in range(len(volts)):
            charge[k]+=EPS0*(np.sum((g*dv)[fixed[left]==k])-np.sum((g*dv)[fixed[right]==k]))
    flux_energy=float(np.dot(volts,charge)/2)
    assert abs(energy-flux_energy)<=max(1e-24,abs(energy)*1e-7), 'Energy/charge consistency failed'
    return dict(charges_pf=(charge*1e12).tolist(),energy_fj=energy*1e15,energy_charge_relative_error=abs(energy-flux_energy)/max(energy,1e-30),relative_residual=residual,iterations=count[0],unknowns=n,shape=list(shape),seconds=time.monotonic()-started)
