"""Sensitivity at TP8/TP10 after RUN falls. Uses PWL BAT54C, swept SET clamp
and common bus decay. Neither the 0.55 V clamp knee nor the recovery sink
during shutdown is specified precisely. This is not a device macromodel.
"""

from concurrent.futures import ThreadPoolExecutor
from itertools import product

import numpy as np
from spice import check, simulate


def diode(shift):
    return ",".join(
        f"{v + shift},{amp}"
        for v, amp in [
            (0.13, 0),
            (0.24, 0.0001),
            (0.32, 0.001),
            (0.40, 0.010),
            (0.50, 0.030),
            (0.80, 0.1),
        ]
    )


def run(args):
    fall, imbal, res, case, gate, shift_mV, extra, step = args
    vc, vi = (3.4002 * (1 + 0.002 * case), 3.3741 * (1 - 0.0025 * case))
    cc, ci = (
        (41.16, 38.496)
        if not imbal
        else ((46.66, 27.506) if imbal > 0 else (28.61, 43.996))
    )
    deck = f"""P4 discharge. RUN down at time zero. Clamps and steering diodes approximated.
Vgate enable 0 pulse(0 1 {gate}u .25u .25u 12m 100m)
Bbus bus 0 v=3.344*exp(-time/{max(0.00001, fall) * 1e-6})
Bdrain k 0 i=(v(k)*v(enable))/{39 * (1 + case * 0.01) + 0.03}
Roff k 0 100Meg
"""
    for side, x, voltage, c, r in ((1, "c", vc, cc, 562), (-1, "i", vi, ci, 301)):
        shift = (
            -0.04 if not case else (shift_mV / 1000 - (0.02 if case * side < 0 else 0))
        )
        d = diode(shift)
        load = 3400 / 15 if side * imbal < 0 and extra else 1e9
        # reverse OUTS->SET clamp: internal 2x25 ohm in series plus external RSET.
        # Use a static clamp with 0.55 V knee for active models. Hold the sink above
        # 1.5 V on still-powered rails, skip for off, and leave unloaded on removal.
        knee = 0.55 if fall else 100
        recovery = (
            (0.004 if res == 4 else 0.015 if res == 15 else 0) if fall > 500 else 0
        )
        deck += f"""
C{x}out {x} 0 {c}u ic={voltage}
R{x}pre {x} 0 {470 * (1 + 0.01 * case * side)}
R{x}pg {x} 0 53510
R{x}extra {x} 0 {load}
B{x}dio {x} k i=pwl(v({x},k),-5,0,{d})
C{x}set s{x} 0 10n ic={voltage}
R{x}set s{x} bus {r}
B{x}clamp {x} s{x} i=(max(0,v({x},s{x})-{knee})-max(0,v(s{x},{x})-{knee}))/50
B{x}sink {x} 0 i={recovery}*(.5+.5*tanh((v({x},s{x})-.05)/.01))*(.5+.5*tanh((v({x})-1.5)/.04))
"""
    t, c, i, clc, cli, q = simulate(
        deck, "v(c) v(i) @bcclamp[i] @biclamp[i] @bdrain[i]", step, 60000, initial=True
    )
    diff = abs(c - i) * 1000
    j = int(np.argmax(diff))
    hi = np.maximum(c, i)
    return [
        *args,
        *[
            round(float(x), 4)
            for x in (
                diff[j],
                t[j] * 1000,
                c[j],
                i[j],
                max(diff[hi > 1.5]),
                max(diff[hi > 3]),
                max(abs(clc)) * 1000,
                max(abs(cli)) * 1000,
                max(q) * 1000,
                hi[np.flatnonzero(t >= 0.012)[0]],
            )
        ],
    ]


def sweep():
    # 0 = ignore clamps, 20 us bus collapse proxy, 1.55 or 2.44 ms R19*C17.
    jobs = [
        (0, 0, 0, 0, 60, 0, 0, 5),
        (20, 0, 0, 0, 60, 0, 0, 5),
        (2209, 0, 4, 0, 60, 0, 0, 5),
    ]
    jobs += list(
        product(
            (0, 20, 1551, 2444),
            (-1, 1),
            (0, 4, 15),
            (-1, 1),
            (5, 60),
            (-60, 0),
            (0, 15),
            (5,),
        )
    )
    jobs = [x for x in jobs if x[0] > 500 or x[2] == 0]
    with ThreadPoolExecutor(3) as p:
        rows = list(p.map(run, jobs))
    fine = [
        (*r[:7], 1)
        for r in [
            max([r for r in rows if r[0] == m], key=lambda r: r[8])
            for m in (0, 20, 1551, 2444)
        ]
    ]
    rows += list(map(run, fine))
    check(len(rows) == 263, "Incomplete shutdown sweep")
    for row, expected in zip(
        rows[:3] + rows[-4:],
        (26.75, 30.30, 26.22, 183.66, 196.83, 204.15, 183.66),
        strict=True,
    ):
        check(abs(row[8] - expected) < 0.25, f"Discharge regression {row}")
    check(max(max(r[14:16]) for r in rows) < 20, "SET clamp exceeded 20 mA")
    print(
        f"Modeled shutdown separation {max(r[8] for r in rows[-4:]):.2f} mV peak. Check on dummy loads."
    )
    return (
        "tau_us imbal recovery_mA case gate_us common_diode_mV extra_mA step_us peak_mV time_ms core_V io_V peak_above_1p5_mV peak_above_3_mV clamp_core_mA clamp_io_mA peak_q_mA residual_V",
        rows,
    )
