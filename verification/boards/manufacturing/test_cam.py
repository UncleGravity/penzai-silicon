"""Small known-answer plots and negative controls for the copper screen."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from shapely import Point, box

from .cam import read, screen
from .dfm import passives, tracks
from .mask import measure, stencil


class CopperTest(unittest.TestCase):
    def plot(self, body):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "test.gbr"
            p.write_text("%FSLAX46Y46*%\n%MOMM*%\n%TF.FilePolarity,Positive*%\n%LPD*%\n" + body + "\nM02*\n")
            return list(read(p))

    def test_regions_keep_their_net(self):
        region = "G36*\nX0Y0D02*\nX1000000Y0D01*\nX0Y-1000000D01*\nX0Y0D01*\nG37*"
        objects = self.plot(f"%TO.N,GND*%\n{region}\n%TD.AperFunction*%\n{region}")
        self.assertEqual([(n, g.area, k) for n, g, k in objects], [("GND", 0.5, "zone")] * 2)
        self.assertEqual(objects[0][1].bounds, (0, 0, 1, 1))

    def test_unsupported(self):
        for cmd in (
            "%LPC*%",
            "%TF.FilePolarity,Negative*%",
            "G02*",
            "%ADD10C,1X0.5*%",
            "G36*",
        ):
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                self.plot(cmd)

    def test_gap_and_short(self):
        def run(name, x):
            return screen(
                [
                    ("A", box(0, 0, 1, 1), "zone"),
                    ("A", box(0.8, 0, 1.2, 1), "flash"),
                    (name, box(x, 0, 2, 1), "flash"),
                ]
            )

        self.assertEqual(run("A", 1.29)["min_same_net_gap_mm"], 0.09)
        for net, x in [("A", 1.27), ("B", 1.23), ("B", 1.1)]:
            with self.subTest(net=net, x=x), self.assertRaisesRegex(ValueError, "gap"):
                run(net, x)

    def test_concave_pocket_advisory(self):
        shape = box(0, 0, 1, 1).difference(box(0.47, 0.7, 0.53, 1.1))
        result = screen([("GND", shape, "zone"), ("A", box(1.2, 0, 2, 1), "flash")])
        self.assertEqual(result["min_gap_mm"], 0.2)
        self.assertEqual([p["net"] for p in result["review_notches"]], ["GND"])


class LayoutTest(unittest.TestCase):
    def test_retraced_track(self):
        a = '\n\t(segment\n(start 1 1) (end 2 2) (width 0.15) (layer "F.Cu"))'
        b = a.replace("1 1", "3 3")
        self.assertEqual(tracks(a + b), 2)
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            tracks(a + b.replace("3 3", "1.5 1.5"))

    def test_mask(self):
        clear = [box(1, 0, 2, 1), box(2.15, 0, 3, 1)]
        self.assertEqual(measure(clear, [Point(0, 0)], 0.125)["minimum_web_mm"], 0.15)
        with self.assertRaisesRegex(ValueError, "Mask web"):
            measure(clear + [box(3.14, 0, 4, 1)], [Point(0, 0)], 0.125)
        with self.assertRaisesRegex(ValueError, "Via bore"):
            measure(clear, [Point(0.9, 0.5)], 0.125)

    def test_capacitor(self):
        pos = {"C1": {"Package": "C_0402_1005Metric", "Rot": "90", "PosX": "97.2", "PosY": "-25"}}
        pins = {"C1": {"1": (97.2, -24.5), "2": (97.2, -25.5)}}
        pour = [("GND", box(95, 25, 98, 27), "zone")]
        self.assertEqual(passives(pos, pins, pour)["closest_mm"], 2.55)
        self.assertEqual(passives(pos, pins, pour)["one_end_in_pour"], ["C1"])
        pos["C1"]["Rot"] = "0"
        self.assertEqual(passives(pos, pins, [])["closest_mm"], 2.3)

    def test_shifted_stencil(self):
        pad = box(1, 1, 2, 2)
        land = [("V5", pad, "flash")]
        opening = [box(1, -2, 2, -1)]
        self.assertEqual(stencil(land, land, opening), 1)
        with self.assertRaisesRegex(ValueError, "Paste off pad"):
            stencil([("", box(1.1, 1, 2.1, 2), "flash")], land, opening)
