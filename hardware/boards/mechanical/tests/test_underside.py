"""Freshness and conservative distance regressions without KiCad/FreeCAD."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'check_underside.py'
spec = importlib.util.spec_from_file_location('underside', SCRIPT)
under = importlib.util.module_from_spec(spec)
spec.loader.exec_module(under)


class InputFreshness(unittest.TestCase):
    def test_current_inputs_pass_and_each_changed_or_deleted_input_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [root / name for name in ('module.kicad_pcb', 'model.step', 'export.step')]
            for path in paths:
                path.write_bytes(b'original')
            fingerprints = {str(path): under.sha(path) for path in paths}
            under.verify_files(fingerprints)
            for path in paths:
                with self.subTest(path=path.name):
                    path.write_bytes(b'changed')
                    with self.assertRaisesRegex(ValueError, 'Input missing or changed'):
                        under.verify_files(fingerprints)
                    path.unlink()
                    with self.assertRaisesRegex(ValueError, 'Input missing or changed'):
                        under.verify_files(fingerprints)
                    path.write_bytes(b'original')

    def test_manifest_cannot_omit_step_fingerprint(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / 'inputs.json'
            manifest.write_text(json.dumps({'schema': 1, 'focused_references': list(under.REFS),
                                            'step': str(Path(directory) / 'export.step'),
                                            'boards': {}, 'files_sha256': {}}))
            with self.assertRaisesRegex(ValueError, 'lacks required source fingerprints'):
                under.load_manifest(manifest)

    def test_diagonal_bounds_distance_is_a_lower_bound(self):
        self.assertEqual(under.distance_bounds([0, 0, 0, 1, 1, 1], [4, 5, 0, 5, 6, 1]), 5)
        self.assertEqual(under.distance_bounds([0, 0, 0, 2, 2, 2], [1, 1, 1, 3, 3, 3]), 0)


if __name__ == '__main__':
    unittest.main()
