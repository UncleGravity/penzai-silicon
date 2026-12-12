"""Routing review must not turn branch sums or tiny rounding into violations."""
import contextlib
import io
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_routing as routing


def track(number, start, end, layer='F.Cu', width=.2):
    return {'uuid': str(number), 'net': 'S', 'start': list(start), 'end': list(end),
            'layer': layer, 'width_mm': width}


def pad(number, at, layer='F.Cu'):
    return {'uuid': str(number), 'name': 'J.' + str(number), 'at_mm': list(at),
            'contacts': [routing.key(layer, at)]}


class GeometryReview(unittest.TestCase):
    def test_octolinear_precision_is_distance_not_angle(self):
        self.assertLess(routing.octolinear_error([0, 0], [10, 10.001]), routing.TOLERANCE_MM)
        self.assertGreater(routing.octolinear_error([0, 0], [10, 10.002]), routing.TOLERANCE_MM)
        self.assertEqual(routing.octolinear_error([0, 0], [0, 10]), 0)

    def test_join_at_pad_or_via_is_not_simplification_candidate(self):
        rows = [track(1, (0, 0), (1, 0)), track(2, (1, 0), (2, 0))]
        self.assertEqual(routing.segment_reviews(rows, set())[0]['kind'], 'collinear_join')
        self.assertEqual(routing.segment_reviews(rows, {routing.key('F.Cu', (1, 0))}), [])

    def test_crossing_track_disqualifies_join_even_without_stored_endpoint(self):
        rows = [track(1, (0, 0), (1, 0)), track(2, (1, 0), (2, 0)),
                track(3, (1, -1), (1, 1))]
        self.assertEqual(routing.segment_reviews(rows, set()), [])

    def test_reverse_overlap_is_reviewed_but_ordinary_45_turn_is_not(self):
        rows = [track(1, (0, 0), (1, 0)), track(2, (1, 0), (0.5, 0))]
        result = routing.segment_reviews(rows, set())
        self.assertEqual(result[0]['kind'], 'backtracking_turn')
        self.assertEqual(result[0]['turn_degrees'], 180)
        rows[1] = track(2, (1, 0), (2, 1))
        self.assertEqual(routing.segment_reviews(rows, set()), [])


class ConservativeDetour(unittest.TestCase):
    def test_simple_multilayer_path_uses_path_length_and_octolinear_bound(self):
        rows = [track(1, (0, 0), (2, 0)), track(2, (2, 0), (3, 1), 'B.Cu')]
        vias = [{'at_mm': [2, 0], 'layers': ['F.Cu', 'B.Cu']}]
        result = routing.simple_path(rows, vias, [pad(1, (0, 0)), pad(2, (3, 1), 'B.Cu')])
        self.assertAlmostEqual(result['planar_length_mm'], 2 + math.sqrt(2), places=6)
        self.assertEqual(result['ratio'], 1)

    def test_branch_sum_is_never_reported_as_endpoint_path_length(self):
        rows = [track(1, (0, 0), (1, 0)), track(2, (1, 0), (2, 0)),
                track(3, (1, 0), (1, 10))]
        result = routing.simple_path(rows, [], [pad(1, (0, 0)), pad(2, (2, 0))])
        self.assertIn('skipped', result)
        self.assertNotIn('planar_length_mm', result)

    def test_interior_crossing_and_zone_mediated_paths_are_skipped(self):
        rows = [track(1, (0, 0), (2, 0)), track(2, (1, -1), (1, 1))]
        pads = [pad(1, (0, 0)), pad(2, (2, 0))]
        self.assertEqual(routing.simple_path(rows, [], pads)['skipped'], 'interior centreline crossing')
        self.assertIn('zone', routing.simple_path(rows[:1], [], pads, zone_present=True)['skipped'])
        self.assertIn('unsupported', routing.simple_path(rows[:1], [], pads, unsupported=True)['skipped'])

    def test_coincident_xy_on_different_layers_does_not_connect_without_via(self):
        rows = [track(1, (0, 0), (1, 0)), track(2, (1, 0), (2, 0), 'B.Cu')]
        pads = [pad(1, (0, 0)), pad(2, (2, 0), 'B.Cu')]
        self.assertIn('skipped', routing.simple_path(rows, [], pads))
        wrong_span = [{'at_mm': [1, 0], 'layers': ['F.Cu', 'In1.Cu']}]
        self.assertIn('skipped', routing.simple_path(rows, wrong_span, pads))

    def test_disconnected_extra_copper_does_not_receive_a_detour_score(self):
        rows = [track(1, (0, 0), (2, 0)), track(2, (10, 10), (11, 10))]
        result = routing.simple_path(rows, [], [pad(1, (0, 0)), pad(2, (2, 0))])
        self.assertIn('skipped', result)


class CommandContract(unittest.TestCase):
    def test_review_failure_and_infrastructure_status_stay_distinct(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'report.json'
            argv = ['check_routing', '--output', str(output)]
            for status, passed, code in [('PASS', True, 0), ('REVIEW', True, 0), ('FAIL', False, 1)]:
                with self.subTest(status=status), patch('sys.argv', argv), \
                     patch.object(routing, 'audit', return_value={'status': status, 'passed': passed}), \
                     contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(routing.main(), code)
                    self.assertEqual(json.loads(output.read_text())['status'], status)
            with patch('sys.argv', argv), patch.object(routing, 'audit', side_effect=RuntimeError('native read failed')), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(routing.main(), 2)
                self.assertEqual(json.loads(output.read_text())['status'], 'CHECK_ERROR')

    def test_report_cannot_replace_input_even_with_unusual_extension(self):
        with tempfile.TemporaryDirectory() as directory:
            board = Path(directory) / 'board'
            board.write_text('preserve')
            with patch('sys.argv', ['check_routing', '--board', str(board), '--output', str(board)]), \
                 contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                routing.main()
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(board.read_text(), 'preserve')


if __name__ == '__main__':
    unittest.main()
