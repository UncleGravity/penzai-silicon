"""Pure geometry and command-status regressions; no CAD runtime required."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'check_usb_geometry.py'
spec = importlib.util.spec_from_file_location('usb_geometry', SCRIPT)
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)


class CopperPaths(unittest.TestCase):
    def test_same_net_crossing_is_split_for_shortest_path(self):
        rows = [{'net': 'DM', 'start': [0, 0], 'end': [2, 0]},
                {'net': 'DM', 'start': [1, -1], 'end': [1, 1]}]
        graph = usb.route_graph(rows)
        self.assertAlmostEqual(usb.shortest(graph, usb.node('DM', [0, 0]), usb.node('DM', [1, 1])), 2)

    def test_coincident_different_nets_need_explicit_resistor_bridge(self):
        rows = [{'net': 'DM', 'start': [0, 0], 'end': [1, 0]},
                {'net': 'PORT_DM', 'start': [1, 0], 'end': [2, 0]}]
        graph = usb.route_graph(rows)
        with self.assertRaises(ValueError):
            usb.shortest(graph, usb.node('DM', [0, 0]), usb.node('PORT_DM', [2, 0]))
        usb.add_edge(graph, usb.node('DM', [1, 0]), usb.node('PORT_DM', [1, 0]), 1.65)
        self.assertAlmostEqual(usb.shortest(graph, usb.node('DM', [0, 0]), usb.node('PORT_DM', [2, 0])), 3.65)

    def test_disconnected_segment_has_no_measured_path(self):
        graph = usb.route_graph([{'net': 'DP', 'start': [0, 0], 'end': [1, 0]},
                                 {'net': 'DP', 'start': [2, 0], 'end': [3, 0]}])
        with self.assertRaises(ValueError):
            usb.shortest(graph, usb.node('DP', [0, 0]), usb.node('DP', [3, 0]))


class CommandStatus(unittest.TestCase):
    def test_output_cannot_replace_board(self):
        with tempfile.TemporaryDirectory() as directory:
            board = Path(directory) / 'input.kicad_pcb'
            board.write_text('preserve this board')
            with patch('sys.argv', [str(SCRIPT), '--board', str(board), '--output', str(board)]), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    usb.main()
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(board.read_text(), 'preserve this board')

    def test_native_error_is_distinct_from_design_findings(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'result.json'
            argv = [str(SCRIPT), '--output', str(output)]
            with patch('sys.argv', argv), patch.object(usb, 'audit', side_effect=RuntimeError('native loader failed')), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(usb.main(), 2)
            self.assertEqual(json.loads(output.read_text())['status'], 'CHECK_ERROR')
            with patch('sys.argv', argv), patch.object(usb, 'audit', return_value={'status': 'FAIL', 'passed': False, 'failures': ['missing return copper']}), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(usb.main(), 1)
            self.assertEqual(json.loads(output.read_text())['status'], 'FAIL')


if __name__ == '__main__':
    unittest.main()
