import unittest
import numpy as np
from electrostatic import solve,EPS0

class ElectrostaticChecks(unittest.TestCase):
    def test_parallel_plate_surface_distance(self):
        x=np.linspace(0,2,9);y=np.linspace(0,3,8);z=np.array([-.02,0,.01,.03,.06,.1,.12])
        epsilon=np.full((8,7,6),4.1);fixed=np.full((8,7,6),-1);fixed[:,:,0]=0;fixed[:,:,-1]=1
        result=solve((x,y,z),epsilon,fixed,[0,1])
        expected=EPS0*4.1*(2e-3*3e-3)/.1e-3*1e12
        self.assertAlmostEqual(result['charges_pf'][1],expected,places=8)
        self.assertAlmostEqual(sum(result['charges_pf']),0,places=8)
    def test_series_dielectrics(self):
        edges=(np.array([0,1]),np.array([0,1]),np.array([-.02,0,.02,.05,.1,.12]))
        epsilon=np.array([[[1,2,2,4,1]]],float);fixed=np.array([[[0,-1,-1,-1,1]]])
        result=solve(edges,epsilon,fixed,[0,1])
        expected=EPS0*1e-6/(.05e-3/2+.05e-3/4)*1e12
        self.assertAlmostEqual(result['charges_pf'][1],expected,places=8)
    def test_touching_different_potentials_is_rejected(self):
        with self.assertRaises(AssertionError):solve((np.array([0,1,2]),np.array([0,1]),np.array([0,1])),np.ones((2,1,1)),np.array([[[0]],[[1]]]),[0,1])
if __name__=='__main__':unittest.main()
