import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import measure as pad

class PadConvergenceChecks(unittest.TestCase):
    def setUp(self):
        self.measured = dict(edges=[], pad_extrema_v=[-.1, 5.1], receiver_extrema_v=[-.2, 5.2])
        for index, polarity in enumerate(('rise', 'fall', 'rise', 'fall')):
            time = 20 + 20*index
            def hit(offset):
                return dict(first_ns=time+offset, last_ns=time+offset,
                            events_ns=[[time+offset, polarity]])
            self.measured['edges'].append(dict(index=index, polarity=polarity,
                input_half=hit(0), pad={v: hit(1) for v in ('10', '50', '90', '1p5')},
                receiver={v: hit(2) for v in ('0.27', '0.8', '1.5', '2.0', '2.43')},
                pad_delay_ns=1, pad_slew_ns=1, upstream_first_ns=1, upstream_last_ns=1))

    def test_identical_measurements_converge(self):
        self.assertTrue(pad.convergence(self.measured, copy.deepcopy(self.measured))['passed'])

    def test_intermediate_event_movement_is_not_hidden_by_same_first_and_last(self):
        crossing = self.measured['edges'][0]['receiver']['0.27']
        crossing.update(first_ns=21, last_ns=23, events_ns=[[21, 'rise'], [22, 'fall'], [23, 'rise']])
        fine = copy.deepcopy(self.measured)
        fine['edges'][0]['receiver']['0.27']['events_ns'][1][0] += .03
        with self.assertRaises(ValueError):
            pad.convergence(self.measured, fine)

    def test_event_direction_must_match(self):
        fine = copy.deepcopy(self.measured)
        fine['edges'][0]['receiver']['1.5']['events_ns'][0][1] = 'fall'
        with self.assertRaises(ValueError):
            pad.convergence(self.measured, fine)

    def test_input_pad_and_receiver_event_inventories_must_match(self):
        for plane in ('input', 'pad', 'receiver'):
            with self.subTest(plane=plane):
                fine = copy.deepcopy(self.measured)
                edge = fine['edges'][0]
                crossing = edge['input_half'] if plane == 'input' else edge[plane]['1p5' if plane == 'pad' else '1.5']
                crossing['events_ns'].append([22.5, 'fall'])
                with self.assertRaises(ValueError):
                    pad.convergence(self.measured, fine)

    def test_pad_and_receiver_voltage_extrema_must_converge(self):
        for key in ('pad_extrema_v', 'receiver_extrema_v'):
            for endpoint in (0, 1):
                with self.subTest(plane=key, endpoint=endpoint):
                    fine = copy.deepcopy(self.measured)
                    fine[key][endpoint] += .021
                    with self.assertRaises(ValueError):
                        pad.convergence(self.measured, fine)
        fine = copy.deepcopy(self.measured)
        fine['receiver_extrema_v'][1] += .019
        self.assertTrue(pad.convergence(self.measured, fine)['passed'])

    def test_missing_transition_is_not_silently_zipped_away(self):
        fine = copy.deepcopy(self.measured)
        fine['edges'].pop()
        with self.assertRaises(ValueError):
            pad.convergence(self.measured, fine)
