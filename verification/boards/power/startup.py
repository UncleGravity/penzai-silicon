"""P4 startup sensitivity only. Run with Python, NumPy and ngspice. Times are µs.
No vendor macromodel. Uses the same lag/limit approximation as power.py with
explicit turn-on delay, startup loading, SET tolerance and comparator offsets.
"""

from concurrent.futures import ThreadPoolExecutor

import numpy as np
from spice import check, simulate


def rails(args, closed=False):
    set_nf, common, skew, mode, floor, _step, enable = args
    ca, cb = set_nf
    lead = 1 if skew > 0 else -1
    early = mode != "fault"
    # Alternate fast and slow profiles, independent of the 0–25 µs baseline.
    sign = lead if early else -lead
    worst = mode not in ("nominal", "legacy")
    tracking_offset = (
        (2 if early else -2) if worst else 0
    )  # mV against the desired outcome
    v5 = 5 if mode == "nominal" else (4.75 if early else 5.15)
    bias = 0 if not worst else (0.002125 if early else -0.002125)
    ramp = 470 if mode == "nominal" else (330 if early else 520)
    scale = 1 if not worst else (0.985 if early else 1.015)
    vref = 3.344 if not worst else 3.344 * (1 + (0.00095 if early else -0.00095))
    deck = (
        ""
        if closed
        else f"""Shohin P4 comparator sensitivity. RUN starts a settled reference ramp.
V5 v5 0 {v5}
Vref r 0 pulse(0 {vref} 0 100n 100n 50m 100m)
Rstart r x {5700 * scale}
C17 x 0 {ramp}n
Bbuffer bus 0 V=max(v(x),{floor / 1000})
"""
    )
    for x, side, rset, out_nom, cmin, cmax, current in (
        ("c", 1, 562, 41.16, 28.17, 47, 0.160),
        ("i", -1, 301, 38.496, 27.242, 44.2, 0.160),
    ):
        set_nf = ca if side == 1 else cb
        s = side * sign
        fast = s > 0
        if mode == "nominal":
            cap, cs, ilim = out_nom, set_nf, 0.200
        else:
            cap, cs = (cmin if fast else cmax), set_nf * (0.75 if fast else 1.20)
            ilim = current if mode == "legacy" else (0.220 if fast else 0.180)
        delay = common + (abs(skew) if side * lead < 0 else 0)
        set_delay = delay if enable == "together" else 0
        offset = s * 0.002 if worst else 0.0
        iset = 100 * (1 + s * 0.02) if worst else 100
        rset *= 1 + s * 0.002125 if worst else 1
        # Either a 15 mA equivalent resistance, or no additional die load.
        load = 3400 / 15 if worst and not fast else 1.0e9
        # Each rising rail drives one high tap and one low tap.
        # Use the ratio that stresses false resets or delayed detection.
        error = (0.002 if x == "c" else 0.0025) * s if mode == "legacy" else 0
        # Shift input filter corners independently: leading LO high and trailing HI low.
        cm = 0.05 * sign * side if worst else 0.0
        if not closed:
            deck += f"""
V{x}on en{x} 0 pulse(0 1 {delay}u .5u .5u 50m 100m)
V{x}set se{x} 0 pulse(0 1 {set_delay}u .5u .5u 50m 100m)
"""
        deck += f"""
B{x}set 0 s{x} i={iset}u*v(se{x})
R{x}set bus s{x} {rset}
C{x}set s{x} 0 {cs}n
B{x}ldo 0 {x} i=v(en{x})*min({ilim},max(0,(v(s{x})*{1 + error}+({offset})-v({x}))/0.05))
R{x}pre {x} 0 470
R{x}load {x} 0 {load}
C{x}out {x} 0 {cap}u
R{x}h {x} {x}hi {1e4 * (1 - bias)}
R{x}l {x} {x}lo {1e4 * (1 - bias)}
R{x}up v5 {x}hi {470e3 * (1 + bias)}
R{x}g {x}lo 0 {470e3 * (1 + bias)}
C{x}h {x}hi 0 {100 * (1 - cm)}p
C{x}l {x}lo 0 {100 * (1 - cm)}p
"""
        # Close the loop through the real U9/U10 divider and both filters.
        if closed:
            deck += f"""
R{x}top {x} uv{x} 47k
R{x}mid uv{x} ov{x} 470
R{x}base ov{x} 0 6040
C{x}uv uv{x} 0 1n
C{x}ov ov{x} 0 1n
"""
        else:
            deck += f"R{x}pg {x} 0 53510\n"
    return deck, tracking_offset, v5, ramp, scale, vref


def run(args):
    deck, tracking_offset, *_ = rails(args)
    t, c, i, ch, cl, ih, il = simulate(
        deck, "v(c) v(i) v(chi) v(clo) v(ihi) v(ilo)", args[5], 500
    )
    g = np.minimum(ch - il, ih - cl) * 1.0e3 - tracking_offset
    hit = np.flatnonzero(g < 0)
    first = round(float(t[hit[0]] * 1.0e6), 4) if len(hit) else None

    def duration(k):
        a = np.flatnonzero(np.diff(np.r_[0, (g < -k).astype(int), 0]))
        return round(
            max(
                [0.0]
                + [1e6 * (float(t[y - 1]) - float(t[x])) for x, y in a.reshape(-1, 2)]
            ),
            4,
        )

    return [
        *args,
        round(float(g.min()), 4),
        first,
        duration(0),
        duration(2),
        duration(5),
        round(float(np.max(abs(c - i)) * 1000), 4),
    ]


def sweep():
    jobs = []
    for caps in ((10, 10), (33, 10), (33, 33), (47, 47)):
        for mode in ("nominal", "legacy", "stacked", "fault"):
            for common in (0, 5, 10, 15, 20, 25, 50):
                if mode == "fault" and common not in (0, 25):
                    continue
                for skew in (-100, 100) if mode == "fault" else (-25, -10, 10, 25):
                    for floor in (5, 25) if mode in ("stacked", "fault") else (0,):
                        for en in (
                            ("together", "precharge")
                            if mode in ("stacked", "fault") and common
                            else ("together",)
                        ):
                            jobs.append([caps, common, skew, mode, floor, 0.2, en])
    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(run, jobs))
        limiting = []
        for caps in sorted({r[0] for r in rows}):
            s = [r for r in rows if r[0] == caps]
            for model, t in [
                ("nominal", 10),
                ("legacy", 10),
                ("stacked", 0),
                ("stacked", 10),
                ("stacked", 15),
                ("fault", 0),
            ]:
                select = max if model == "fault" else min
                worst = select(
                    [r for r in s if r[3] == model and r[1] == t], key=lambda r: r[7]
                )
                limiting.append(worst)
        control = list(pool.map(run, ([*r[:5], 0.05, r[6]] for r in limiting)))
    # A false trip and a real missed fault are controls. Flattening the
    # waveform or weakening the comparator must not turn this screen green.
    check(len(rows) == 688 and len(control) == 24, "Incomplete skew sweep")
    for coarse, fine in zip(limiting, control, strict=True):
        check(abs(coarse[7] - fine[7]) < 0.1, f"Comparator convergence {fine}")
    for index, expected in [
        (0, 22.65),
        (3, -10.94),
        (5, -12.13),
        (9, 5.27),
        (10, -3.20),
        (23, 2.02),
    ]:
        check(
            abs(control[index][7] - expected) < 0.1,
            f"Unexpected comparator guard {control[index]}",
        )
    check(12 < control[3][9] < 13 and control[-1][8] is None, "Missing skew controls")
    print(
        f"Stacked 10/35 us guard {control[3][7]:.2f} mV for a {control[3][9]:.2f} us excursion. Check for false resets."
    )
    return (
        "core_nF io_nF common_us skew_us model floor_mV step_us enable guard_mV first_trip_us width_us width_above_2mV_us width_above_5mV_us max_abs_diff_mV",
        [[*r[0], *r[1:]] for r in rows + control],
    )
