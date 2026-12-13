# SPDX-License-Identifier: Apache-2.0
"""Two independently regulated sources on the same positive contact geometry."""

import argparse
import re
from contextlib import contextmanager
from unittest.mock import patch

import nonlinear
import numpy as np
import rail_fixture
from core import MODELS, digest, read, write


def feeds(deck, io):
    """Copy the passive upstream and reduced motherboard positive mesh once per rail.
    Unused contacts in a mesh are open. All grounds, socket and CoB parts are shared.
    """
    a = deck.index("Vsource buckavg 0 ")
    b = deck.index("\n", deck.index("Cpost xc mbC201_2 ", a)) + 1
    feed = deck[a:b].splitlines()
    links = re.findall(
        r"(?m)^Rdc\d+ mbJ1_(?:9|62|46|11|19|24|44|54) (?:mbJ1_\d+|mbU12_6) \S+$", deck
    )
    assert len(feed) == 35 and len(links) == 36
    core = {"mbJ1_9", "mbJ1_62", "mbJ1_46"}
    ring = {"mbJ1_11", "mbJ1_19", "mbJ1_24", "mbJ1_44", "mbJ1_54"}
    assert {s for l in links for s in l.split()[1:3]} == core | ring | {"mbU12_6"}
    # Core uses the original source and open-circuits the five I/O connections.
    for line in links:
        name, left, right, r = line.split()
        nodes = [("open" + n if n in ring else n) for n in (left, right)]
        deck = deck.replace(line + "\n", " ".join([name, *nodes, r]) + "\n")
    out = []
    for line in feed + links:
        name, left, right, value = line.split()
        nodes = [
            (n if n in ring | {"0", "mbC201_2"} else "io" + n) for n in (left, right)
        ]
        out.append(
            " ".join(
                [
                    name[0] + "io" + name[1:],
                    *nodes,
                    str(io) if name == "Vsource" else value,
                ]
            )
        )
    out.append(".save v(iombU12_6) i(Lioupfeed) i(Lioupcoil)")
    return deck[:a] + "\n".join(out) + "\n" + deck[a:]


def check_both(d, op, name):
    from rail_fixture import SHORT

    if name != SHORT or not op:
        return op
    chunk = (
        (d / "log")
        .read_text()
        .split("Initial Transient Solution")[1]
        .split("Reference value")[0]
    )
    raw = {
        key: float(value)
        for key, value in re.findall(r"(?m)^([\w.#]+)[ \t]+([-+e.\d]+)$", chunk)
    }
    post = [raw[k] for k in ("ioxr", "ioxc", "iombu12_6")]
    cap = (abs(raw[f"ioup{part}c"] - raw[f"ioup{part}r"]) for part in ("c201", "c202"))
    mismatch = max(max(post) - min(post), *cap)
    amps = max(abs(raw[k + "#branch"]) for k in ("lioupc201", "lioupc202", "liopost"))
    op.update(io_discrepancy_V=mismatch, io_cap_A=amps)
    op["pass_dc"] &= mismatch < 0.00002 and amps < 1e-7
    return op


@contextmanager
def separate():
    """Independent linear reconstruction. Duplicate only the two passive feeds.

    Wire currents come from SPICE, so these are variations around each feed's
    own DC level. The two paths have common ground and full magnetic coupling.
    """
    import source_ac

    with rail_fixture.feed(rail_fixture.SHORT):

        class Dual(source_ac.Feed):
            def source(self, *args):
                # Duplicate the switch, coil, bypass capacitors and upstream copper.
                g, c = self.g.copy(), self.c.copy()
                super().source(*args)
                dg, dc = self.g - g, self.c - c
                old = list(self.names)
                points = np.flatnonzero(np.any((dg != 0) | (dc != 0), axis=0))
                names = [old[i] for i in points]
                assert "upost" in names and "mbC201_2" in names
                assert list(self.names.values()) == list(range(len(old)))
                idx = [self.node(n if n == "mbC201_2" else "io:" + n) for n in names]
                for dest, delta in ((self.g, dg), (self.c, dc)):
                    dest[np.ix_(idx, idx)] += delta[np.ix_(points, points)]
                # Cut out the original nine-terminal plane and insert two identical
                # copies. Each J1 positive contact attaches to one of them.
                core = {"mbJ1_9", "mbJ1_62", "mbJ1_46"}
                io = {"mbJ1_11", "mbJ1_19", "mbJ1_24", "mbJ1_44", "mbJ1_54"}

                def pin(n, rail):
                    if n == "mbU12_6":
                        return "io:upost" if rail == io else "upost"
                    return n if n in rail else "unused:" + n

                count = 0
                for l in (MODELS / "deck.cir").read_text().splitlines():
                    if not l.startswith("Rdc"):
                        continue
                    _, a, b, r = l.split()
                    if a not in core | io:
                        continue
                    assert b in core | io | {"mbU12_6"}
                    self.branch(self.g, a, b, -1 / float(r))
                    for rail in (core, io):
                        self.branch(self.g, pin(a, rail), pin(b, rail), 1 / float(r))
                    count += 1
                assert count == 36
                return self

        with patch.object(source_ac, "Feed", Dual):
            yield


def trial(name, case, dc, io, upper, step, aligned, rerun, index, minbreak, abstol_pa):
    wd = nonlinear.calibration()
    base = "short-high" if upper else "short-low"
    original = rail_fixture.check_dc

    def both(d, op, key):
        return check_both(d, original(d, op, key), key)

    with (
        patch.dict(rail_fixture.VOLTAGE, {base: dc}),
        patch.object(rail_fixture, "check_dc", both),
    ):
        if not rerun:
            d = nonlinear.prepare(
                wd,
                case,
                name,
                aligned=aligned,
                step=step,
                fixture=base,
                tracked=not upper,
                index=index,
                minbreak=minbreak,
                abstol_pa=abstol_pa,
            )
            text = feeds((d / "deck.cir").read_text(), io)
            (d / "deck.cir").write_text(text)
            args = read(d / "params.json")
            args["files"]["deck.cir"] = digest(d / "deck.cir")
            args["io_V"] = io
            write(d / "params.json", args)
            nonlinear.simulate(d, "source")
        else:
            d = nonlinear.W / "runs" / name
        args = read(d / "params.json")
        assert (
            args["io_V"] == io
            and args["case_args"]["dc"] == dc
            and args["window"] == case
            and args["index"] == index
            and args["fixture"] == base
        )
        nonlinear.check(d, replay_feed=lambda _: separate())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument(
        "case",
        choices=(
            nonlinear.TRACE,
            nonlinear.WRITE,
            nonlinear.DENSE,
            nonlinear.DUAL,
            nonlinear.Q2_PAIR,
        ),
    )
    p.add_argument("core", type=float)
    p.add_argument("io", type=float)
    p.add_argument("--upper", action="store_true")
    p.add_argument("--aligned", action="store_true")
    p.add_argument("--report", action="store_true")
    p.add_argument("--step", type=float, default=12)
    p.add_argument("--index", type=int, choices=range(4), default=2)
    p.add_argument("--minbreak", type=float, default=0.5)
    p.add_argument("--abstol-pa", type=float, choices=(10, 100), default=10)
    a = p.parse_args()
    assert __debug__ and re.fullmatch("[a-zA-Z0-9_-]+", a.name)
    trial(
        a.name,
        a.case,
        a.core,
        a.io,
        a.upper,
        a.step,
        a.aligned,
        a.report,
        a.index,
        a.minbreak,
        a.abstol_pa,
    )
