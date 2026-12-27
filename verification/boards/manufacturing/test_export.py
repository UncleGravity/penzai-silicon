"""Exercise both order variants with a single temporary KiCad export."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import export


class OrderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        root = Path(scratch.name)
        cls.raw, cls.full, cls.hand = root / "raw", root / "full", root / "hand"
        export.native(cls.raw)
        for folder in (cls.full, cls.hand):
            folder.mkdir()
            export.preflight(cls.raw, folder, folder == cls.hand)

    def test_stencil_delta(self):
        with ZipFile(self.full / "shohin-fab.zip") as a, ZipFile(self.hand / "shohin-fab.zip") as b:
            self.assertEqual(a.namelist(), b.namelist())
            self.assertEqual(len(a.namelist()), 15)
            top = "shohin-F_Paste.gtp"
            self.assertEqual([n for n in a.namelist() if a.read(n) != b.read(n)], [top])
            paste = a.read(top)
            start = paste.index(b"%TO.C,U11*%")
            end = paste.index(b"%TD*%\n", start) + len(b"%TD*%\n")
            self.assertEqual(paste[start:end].count(b"D03*"), 8)
            self.assertEqual(paste[:start] + paste[end:], b.read(top))
            with self.assertRaises(ValueError):
                export.suppress_u11(paste.replace(b"X55525000Y-70095000", b"X55525001Y-70095000"))

    def test_orientation(self):
        rows = export.read_csv(self.full / "orientation.csv")
        directions = {(r["Ref"], r["Pad"]): r["Direction from pad array center"] for r in rows}
        for ref in ("J1", "J3", "J4", "J5", "J6", "U1", "U7"):
            self.assertEqual(directions[ref, "1"], "SE")
        for ref in ("U8", "U11"):
            self.assertEqual(directions[ref, "1"], "NW")
        self.assertEqual(directions["J7", "1"], "SW")
        self.assertEqual(directions["D6", "3"], "E")
        self.assertEqual(directions["SW1", "1"], "N")

    def test_population(self):
        for name in ("shohin-bom.csv", "shohin-cpl.csv"):
            rows = export.read_csv(self.full / name)
            self.assertEqual([r for r in rows if r["Designator"] != "U11"], export.read_csv(self.hand / name))
        manual = export.read_csv(self.hand / "hand-fit.csv")
        self.assertEqual(manual[:-1], export.read_csv(self.full / "hand-fit.csv"))
        self.assertEqual((manual[-1]["Designator"], manual[-1]["MPN"]), ("U11", "TLV9022DR"))
        places = {r["Ref"]: r for r in export.read_csv(self.raw / "positions.csv")}
        for row in export.read_csv(self.full / "shohin-cpl.csv"):
            pos = places[row["Designator"]]
            self.assertEqual(
                (row["Mid X"], row["Mid Y"], row["Rotation"], row["Layer"]),
                (pos["PosX"], pos["PosY"], pos["Rot"], "Top"),
            )

    def test_reject_bad_inputs(self):
        with TemporaryDirectory() as work:
            dest = Path(work)
            positions = export.read_csv(self.raw / "positions.csv")
            bom = export.read_csv(export.BOARD / "bom.csv")
            for ref, key, value in [
                ("U11", "MPN", "wrong"),
                ("J2", "Assembly", "Hand fit"),
                ("J7", "Assembly", "JLCPCB"),
                ("R26", "Quantity", "2"),
            ]:
                modified = [dict(r, **{key: value}) if r["Designator"] == ref else r for r in bom]
                with self.subTest(ref=ref), self.assertRaises(ValueError):
                    export.assembly(modified, positions, dest, export.HAND)
            for path in (
                self.raw / "positions.csv",
                self.raw / "shohin-PTH.drl",
                next(self.raw.glob("*.gtl")),
            ):
                data = path.read_bytes()
                try:
                    path.write_bytes(data + b"changed\n")
                    with self.subTest(file=path.name), self.assertRaisesRegex(ValueError, "Changed since"):
                        export.preflight(self.raw, dest, False)
                finally:
                    path.write_bytes(data)
