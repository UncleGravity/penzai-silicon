"""Replay captured currents with periodic loading or alternate board supply paths."""

import argparse
from unittest.mock import patch

import numpy as np
import rail_fixture
from core import digest, read, write
from nonlinear import DENSE, TRACE, WRITE, W, add_ready_replay, calibration, model


def assess(name, feed):
    calibration()
    d = W / "runs" / name
    params = read(d / "params.json")
    case = params["window"]
    model(case)
    import linear

    assert case in (TRACE, WRITE, DENSE) and params["params"]["stop"] == 200
    result = read(d / "result.json")
    check = read(d / "check.json")
    assert result["params_sha256"] == digest(d / "params.json")
    assert result["raw_sha256"] == digest(d / "signals.raw")
    assert read(d / "op.json")["pass_dc"]
    assert result["passes_current_check"] and result["bus_ok"] and result["io_ok"]
    assert check["error_mV"] < 0.35 and check["residual"] < 1e-7 and check["ready_ok"]
    a = params["case_args"]
    assert a["upstream"] == "stress" or (not feed and a["upstream"] == rail_fixture.SHORT)
    step = 1.25
    if feed:
        assert a["trim"] == 0
        w = linear.Replay(name, step=step, stop=200, observed=d)
        if (d / "ready.json").exists():
            assert add_ready_replay(w, d, step)
        return compare_feed(w, a["metal"], check, result["upstream_V"])

    period = 4 if case == TRACE else 2
    ns = period * 40
    events = read(d / "events.json")
    # Verify that the next captured cycle repeats the initial command and load.
    assert [(t, b, e) for t, b, e in events if t < 40] == [
        (t - ns, b, e) for t, b, e in events if ns <= t < ns + 40
    ]
    w = linear.Replay(name, step=step, stop=ns, observed=d)
    assert np.array_equal(w.q[:8000], w.q[period * 8000 : (period + 1) * 8000])
    if (d / "ready.json").exists():
        assert add_ready_replay(w, d, step)
    args = {"metal": a["metal"], "upstream": a["upstream"], "trim": a["trim"]}
    if "io_V" in params:
        from split_supply import separate
        fixture = separate()
    else:
        fixture = rail_fixture.feed(a["upstream"])
    with fixture:
        cold = w.solve(**args)
        s = w.solve(**args, period=period)
    assert cold["residual"] < 1e-7
    assert s["residual"] < 1e-7
    with np.load(d / "extrema.npz") as z:
        s["burst_min_V"] = float(z["min_V"][z["time_ns"] < ns].min())
    s["cold_replay_min_V"] = cold["min_V"]
    s["cold_replay_max_V"] = cold["max_V"]
    assert abs(cold["min_V"] - s["burst_min_V"]) < 0.00035
    s["change_mV"] = 1e3 * (s["min_V"] - cold["min_V"])
    s["wire_wrap_mA"] = float(1e3 * np.max(abs(w.wire[0] - w.wire[-1])))
    s["raw_sha256"] = result["raw_sha256"]
    write(d / "repetition.json", s)
    print(name, s)


def compare_feed(w, metal, base, post_voltage):
    """Keep all signal currents fixed and change one supply element at a time."""
    import source_ac

    class Feed(source_ac.Feed):
        def source(self, *args):
            super().source(*args)
            if bypass:
                # Hypothetical extra capacitor at the switch output. Keep
                # the return tied to a real board node in the extracted grid.
                assert "mbC201_2" in self.names
                self.branch(self.g, "upost", "cap_esr", 1 / 0.020)
                j = self.series("cap_i", "cap_esr", "cap_node")
                self.c[j, j] = 0.50e-9
                self.branch(self.c, "cap_node", "mbC201_2", bypass * 1e-9)
            return self

        def integrate(self, *args, **kwargs):
            state, residual = super().integrate(*args, **kwargs)
            post = w.dc + state[:, self.supply]
            bounds.append((float(post.min()), float(post.max())))
            return state, residual

    resistance, loop, *other = source_ac.cases["stress"]
    assert (resistance, loop) == (45, 3)
    bounds = []
    print("run loop_nH added_nF switch_min_V switch_max_V core_min_V core_max_V")
    for value, bypass in ((loop, 0), (1, 0), (loop, 47)):
        cases = {"loop": (resistance, value, *other)}
        with patch.object(source_ac, "Feed", Feed), patch.dict(source_ac.cases, cases):
            report = w.solve(metal=metal, upstream="loop", trim=0)
        assert report["residual"] < 1e-7
        if value == loop and not bypass:
            assert max(abs(report[k] - base[k]) for k in ("min_V", "max_V")) < 1e-8
            assert np.max(np.abs(np.array(bounds[-1]) - post_voltage)) < 0.00035
        print(
            w.source,
            value,
            bypass,
            *bounds[-1],
            report["min_V"],
            report["max_V"],
            flush=True,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument(
        "--feed",
        action="store_true",
        help="vary board loop inductance and bypass instead of repeating the capture",
    )
    assess(**vars(parser.parse_args()))
