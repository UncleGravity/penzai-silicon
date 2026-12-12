"""Fast checks for the local Magic pad deck and the missing-finger failure mode."""

from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hardware/targets/gf180-asic/profile2-fp32"))

import magic_pad
import pad_pex


class MagicPadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdk = self.root / "original" / "gf180mcuD"
        self.deck = self.pdk / magic_pad.DECK
        self.deck.parent.mkdir(parents=True)
        (self.pdk / "libs.ref").mkdir()
        self.work = self.root / "run"
        self.rules = [f" device msubcircuit {fet}_06v0_dss {kind}\n  params {kind}\n".encode()
                      for fet in ("pfet", "nfet") for kind in ("both", "mixed")]
        self.original = b"# before\n" + b"".join(self.rules) + b"# after\n"
        self.deck.write_bytes(self.original)

    def test_only_known_deck_changes_in_an_isolated_copy(self):
        view, receipt = magic_pad.prepare_magic(self.pdk, self.work)
        self.assertEqual(view, self.pdk)
        self.assertFalse(receipt["reordered_6v_dss"])
        ordered = b"# before\n" + b"".join(self.rules[i] for i in (1, 0, 3, 2)) + b"# after\n"
        with patch.object(magic_pad, "STOCK_SHA", sha256(self.original).hexdigest()), \
                patch.object(magic_pad, "ORDERED_SHA", sha256(ordered).hexdigest()):
            stock, _ = magic_pad.prepare_magic(self.pdk, self.work, stock=True)
            self.assertEqual(stock, self.pdk)
            view, receipt = magic_pad.prepare_magic(self.pdk, self.work)
            self.assertTrue(receipt["reordered_6v_dss"])
            self.assertEqual((view / magic_pad.DECK).read_bytes(), ordered)
            self.assertEqual(self.deck.read_bytes(), self.original)

    def test_malformed_pair_or_wrong_hash_stops_extraction(self):
        with self.assertRaisesRegex(ValueError, "rule pair"):
            magic_pad.reorder_dss(self.original.replace(self.rules[-1], b""))
        with patch.object(magic_pad, "STOCK_SHA", sha256(self.original).hexdigest()):
            with self.assertRaisesRegex(ValueError, "local Magic"):
                magic_pad.prepare_magic(self.pdk, self.work)

    def test_missing_or_misclassified_dss_fingers_are_rejected(self):
        src, dst = self.root / "raw.spice", self.root / "norm.spice"
        header = f".subckt {pad_pex.CELL} {pad_pex.PORTS}\n"
        for nfet, pfet in ((0, 0), (7, 13), (8, 12)):
            src.write_text(header + "".join(
                f"X{kind}{i} rail gate PAD body {kind}fet_06v0_dss ad=1 as=2\n"
                for kind, count in (("n", nfet), ("p", pfet)) for i in range(count)))
            if nfet != 8:
                with self.assertRaisesRegex(ValueError, "DSS extraction"):
                    pad_pex.normalize(src, dst)
                self.assertFalse(dst.exists())
            else:
                pad_pex.normalize(src, dst)
                self.assertEqual(dst.read_text().count("PAD gate rail body"), 20)
                self.assertEqual(dst.read_text().count("ad=2 as=1"), 20)
