"""Exercise a public checkout without any actual manufacturer files."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from restore_parts import restore


class VendorFiles(unittest.TestCase):
    def test_restore_only_missing_verified_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            shared = source / "shared"
            parts, models = shared / "references/parts", shared / "footprints/models"
            parts.mkdir(parents=True)
            models.mkdir(parents=True)
            files = ["../../footprints/models/a.step", "../../footprints/models/b.step", "terms.pdf"]
            entries = [{"file": f, "sha256": hashlib.sha256(f.encode()).hexdigest()} for f in files]
            (parts / "manifest.json").write_text(json.dumps({"files": entries}))
            for f in files[:2]:
                (source / Path(f).name).write_text(f)

            (source / "b.step").write_text("wrong version")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                restore(shared, source)
            self.assertFalse((models / "a.step").exists())
            (source / "b.step").write_text(files[1])
            self.assertEqual(restore(shared, source), (2, 2))
            self.assertEqual(restore(shared), (2, 0))

            (source / "terms.pdf").write_text(files[2])
            self.assertEqual(restore(shared, source, include_pdfs=True), (3, 1))
            (models / "a.step").write_text("local edit")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                restore(shared, source)
            self.assertEqual((models / "a.step").read_text(), "local edit")
