"""Focused conductor-graph checks; no GUI, KiCad or SPICE required."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import geometry as topology


def track(name, a, b, layer=0, contacts=()):
    return dict(uuid=name, start=a, end=b, layer=layer, width_mm=.2,
                length_mm=topology.math.dist(a,b), connected_tracks=list(contacts))


def pad(name, xy, layer, tracks, polygon=None):
    return dict(name=name, uuid='pad-'+name, xy_mm=xy, layers=[layer],
                connected_tracks=tracks, polygons_mm=[polygon] if polygon else [])


def raw(tracks, pads, vias=()):
    return dict(tracks=tracks, pads=pads, vias=list(vias), thickness_mm=1.6)


def tree_fixture():
    return raw([track('main',[0,0],[4,0],contacts=['pull']),
                track('pull',[2,0],[2,3],contacts=['main'])],
               [pad('J1.1',[0,0],0,['main']),pad('U1.1',[4,0],0,['main']),
                pad('RN1.1',[2,3],0,['pull'])])


ROLES = dict(source='J1.1',receiver='U1.1',pull_down='RN1.1')


class NativeGraph(unittest.TestCase):
    def extract(self, source, roles=ROLES, covered=lambda layer, polygon: False):
        return topology.paths_and_reduction(topology.graph_from_native(source, covered),roles)

    def test_interior_tee_is_split_into_actual_main_and_branch(self):
        result=self.extract(tree_fixture())
        self.assertEqual(result['main_path']['trace_mm'],4)
        self.assertEqual(result['branches'][0]['trace_mm'],3)
        self.assertEqual(result['drawn_trace_mm'],7)
        self.assertEqual(result['cycle_rank'],0)
        self.assertEqual(len(result['junctions']),1)

    def test_same_xy_on_different_layers_does_not_connect(self):
        source=tree_fixture();source['tracks'][1]['layer']=2;source['pads'][2]['layers']=[2]
        with self.assertRaisesRegex(ValueError,'Disconnected'):
            self.extract(source)

    def test_via_preserves_layer_transition_and_barrel(self):
        source=tree_fixture();source['tracks'][1]['layer']=2;source['pads'][2]['layers']=[2]
        source['vias']=[dict(uuid='v1',xy_mm=[2,0],diameter_mm=.5,layers=[0,2],connected_tracks=['main','pull'])]
        result=self.extract(source)
        self.assertEqual(result['branches'][0]['via_ids'],['v1'])
        via=next(e for e in result['edges'] if e['kind']=='via')
        self.assertEqual(via['barrel_height_mm'],1.6)
        self.assertEqual(via['length_mm'],0)

    def test_smd_pad_annulus_contact_preserves_barrel_and_short_drawn_spoke(self):
        receiver=pad('R96.1',[.43,0],2,['spoke','v1'],[[.18,-.2],[.68,-.2],[.68,.2],[.18,.2]])
        receiver['physical_copper_layers']=[2]
        source=raw([track('front',[-2,0],[0,0],contacts=['v1']),
                    track('spoke',[0,0],[.43,0],2,contacts=['v1'])],
                   [pad('J1.1',[-2,0],0,['front']),receiver],
                   [dict(uuid='v1',xy_mm=[0,0],diameter_mm=.6,drill_mm=.3,
                         layers=[0,2],connected_tracks=['front','spoke'])])
        roles=dict(source='J1.1',receiver='R96.1')
        result=self.extract(source,roles)
        self.assertEqual(result['main_path']['via_ids'],['v1'])
        self.assertEqual(len([e for e in result['edges'] if e['kind']=='via']),1)
        self.assertEqual(next(e for e in result['edges'] if e['kind']=='via')['barrel_height_mm'],1.6)
        self.assertAlmostEqual(result['drawn_trace_mm'],2.43)
        self.assertAlmostEqual(result['distributed_trace_mm']+result['lumped_contact_trace_mm'],2.43)
        self.assertAlmostEqual(result['lumped_contact_trace_mm'],.43)
        self.assertEqual(result['cycle_rank'],0)
        # Native attachment alone cannot justify a gap, a contact inside the
        # drill hole, or flattening a plated terminal across multiple layers.
        for polygon in ([[.5,-.1],[.7,-.1],[.7,.1],[.5,.1]],
                        [[-.02,-.02],[.02,-.02],[.02,.02],[-.02,.02]]):
            invalid=copy.deepcopy(source);invalid['pads'][1]['polygons_mm']=[polygon]
            with self.assertRaisesRegex(ValueError,'outside annular copper'):
                self.extract(invalid,roles)
        invalid=copy.deepcopy(source);invalid['pads'][1]['physical_copper_layers']=[0,2]
        with self.assertRaisesRegex(ValueError,'one physical pad layer'):
            self.extract(invalid,roles)

    def test_hidden_disconnected_copper_is_rejected(self):
        source=tree_fixture();source['tracks'].append(track('orphan',[10,0],[11,0]))
        with self.assertRaisesRegex(ValueError,'Disconnected'):
            self.extract(source)

    def test_pad_connects_separate_contacts_without_inventing_line_length(self):
        source=raw([track('left',[0,0],[1.8,0]),track('right',[2.2,0],[4,0])],
                   [pad('J1.1',[0,0],0,['left']),pad('U1.1',[4,0],0,['right']),
                    pad('RN1.1',[2,0],0,['left','right'],[[1.7,-.3],[2.3,-.3],[2.3,.3],[1.7,.3]])])
        result=self.extract(source)
        self.assertAlmostEqual(result['drawn_trace_mm'],3.6)
        self.assertAlmostEqual(result['main_path']['trace_mm'],3.6)
        self.assertEqual(result['terminals']['pull_down']['node'],
                         next(n['id'] for n in result['nodes'] if 'RN1.1' in n['pads']))

    def test_pad_interior_tail_is_lumped_and_not_lost(self):
        source=raw([track('main',[0,0],[4,0])],
                   [pad('J1.1',[0,0],0,['main']),
                    pad('U1.1',[3.5,0],0,['main'],[[3,-.2],[4.1,-.2],[4.1,.2],[3,.2]])])
        result=self.extract(source,dict(source='J1.1',receiver='U1.1'))
        self.assertAlmostEqual(result['distributed_trace_mm'],3.5)
        self.assertAlmostEqual(result['lumped_contact_trace_mm'],.5)
        self.assertAlmostEqual(result['drawn_trace_mm'],4)

    def test_real_copper_loop_requires_native_named_evidence(self):
        source=raw([track('a',[0,0],[2,0],contacts=['b','d']),
                    track('b',[2,0],[2,2],contacts=['a','c']),
                    track('c',[2,2],[0,2],contacts=['b','d']),
                    track('d',[0,2],[0,0],contacts=['a','c'])],
                   [pad('J1.1',[0,0],0,['a','d']),pad('U1.1',[2,2],0,['b','c'])])
        with self.assertRaisesRegex(ValueError,'cyclic copper'):
            self.extract(source,dict(source='J1.1',receiver='U1.1'))
        # The reset study may retain an explicitly reviewed mesh only by
        # name. No branch may silently disappear from the electrical model.
        reset=dict(source, net='MOD_reset_n')
        with self.assertRaisesRegex(ValueError,'cyclic copper'):
            topology.graph_from_native(reset,lambda *_: False,{'other_net'})
        mesh=topology.graph_from_native(reset,lambda *_: False,{'MOD_reset_n'})
        kept=topology.paths_and_reduction(mesh,dict(source='J1.1',receiver='U1.1'))
        self.assertTrue(kept['allowed_local_cycles'][0]['retained_native_mesh'])
        self.assertEqual(sum(e['length_mm'] for e in kept['reduced_edges']),8)
        # A native-approved local loop stays as four electrical edges.
        proof=lambda layer, polygon: dict(known_local_cycle=True,void_area_mm2=1,void_polygon_mm=polygon)
        result=self.extract(source,dict(source='J1.1',receiver='U1.1'),proof)
        self.assertEqual(result['cycle_rank'],1)
        self.assertEqual(len(result['allowed_local_cycles'][0]['edge_ids']),4)
        self.assertEqual(result['drawn_trace_mm'],8)
        self.assertEqual(result['distributed_trace_mm'],8)
        self.assertEqual(result['lumped_contact_trace_mm'],0)
        self.assertEqual(sum(e['length_mm'] for e in result['reduced_edges']),8)

    def test_duplicate_collinear_copper_retains_historical_load_accounting(self):
        source=raw([track('a',[0,0],[4,0],contacts=['b']),track('b',[1,0],[3,0],contacts=['a'])],
                   [pad('J1.1',[0,0],0,['a']),pad('U1.1',[4,0],0,['a'])])
        result=self.extract(source,dict(source='J1.1',receiver='U1.1'),lambda layer, polygon: True)
        self.assertEqual(result['drawn_trace_mm'],6)
        self.assertEqual(result['distributed_trace_mm'],2)
        self.assertEqual(result['lumped_contact_trace_mm'],4)
        self.assertEqual(result['cycle_rank'],0)

    def test_open_stub_is_retained_and_labeled(self):
        source=tree_fixture();source['pads'].pop()
        result=self.extract(source,dict(source='J1.1',receiver='U1.1'))
        self.assertEqual(len(result['branches'][0]['open_leaves']),1)
        self.assertEqual(result['branches'][0]['trace_mm'],3)

    def test_same_layer_uniform_degree_two_segments_reduce_without_loss(self):
        source=raw([track('a',[0,0],[1,0],contacts=['b']),
                    track('b',[1,0],[2,0],contacts=['a','c']),
                    track('c',[2,0],[3,0],contacts=['b'])],
                   [pad('J1.1',[0,0],0,['a']),pad('U1.1',[3,0],0,['c'])])
        result=self.extract(source,dict(source='J1.1',receiver='U1.1'))
        self.assertEqual(len(result['reduced_edges']),1)
        self.assertEqual(result['reduced_edges'][0]['length_mm'],3)
        source['tracks'][1]['width_mm']=.3
        result=self.extract(source,dict(source='J1.1',receiver='U1.1'))
        self.assertEqual(len(result['reduced_edges']),3)


if __name__=='__main__':
    unittest.main()
