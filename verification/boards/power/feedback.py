"""Closed-loop interlock sensitivity. Delays in µs are hypotheses, not timing guarantees."""

from concurrent.futures import ThreadPoolExecutor
from math import log
from typing import NamedTuple

import numpy as np
import startup
from shutdown import diode
from spice import check, simulate


def gate(node, active, rise, fall):
    # An RC switch at half scale. Separate time constants in either direction.
    return f"""
B{node}d 0 t{node} i=({active}) ? ((1-v(t{node}))/{rise * 1000 / log(2)}) : (-v(t{node})/{fall * 1000 / log(2)})
C{node}d t{node} 0 1n
B{node} {node} 0 v=(v(t{node})>0.5)
"""


class Trial(NamedTuple):
    name: str
    outcome: str
    common: int = 10
    skew: int = 25
    mode: str = "nominal"
    c19: int = 10
    event: str = "none"
    comp: float = 0.5
    host_end: float = 3.3
    host_ramp_us: int = 100
    slow: bool = False


# J5.2 worst-direction steady return calculation in ../workload/returns.py.
VCCO_SCREEN = 3.135 - 5.58e-3
OFFSET = 0.020  # carrier ground above KR260 ground


def monitors(case):
    # U1 PGTH and EN observe different rails. Credit neither open-drain
    # output below 2.7 V input bias. U2 retains its own HOLD supply.
    # PGOOD starts high. Only falling transitions under settled power matter.
    deck = gate("pgood", "v(v5)>.92*4.57", 540, 660 if case.slow else 420)
    deck += gate("reverse_ok", "v(vbus,v5)>-.0193", 3.1, 1)
    deck += gate("uvlo_ok", "v(vbus)>.92*4.48", 2.2, 2.2)
    rev = "1" if case.event == "unplug_uv" else "v(reverse_ok)"
    ignore = int(case.event.startswith("unplug_raw"))
    # R54, R55 and C50. The slow screen includes an effective C50 hypothesis,
    # worst-direction 0.1% + 25 ppm/K over 65 K, and SENSE pin source current.
    e = 0.002625 if case.slow else 0
    deck += f"""
Bflt flt 0 v={rev}*v(uvlo_ok)
Bfuse fuse 0 v=({ignore} || v(vbus)<2.7) ? 1 : v(pgood)*v(flt)
Vbank bank 0 pwl(0 3.3 350m 3.3 {350000 + case.host_ramp_us}u {case.host_end})
Bj6 j6 0 v=v(bank)-{OFFSET}
R54 j6 sense19 {61900 * (1 - e)}
R55 sense19 0 {10000 * (1 + e)}
C50 sense19 0 {1.2 if case.slow else 1}n
I19 0 sense19 {25 if case.slow else 0}n
"""
    # 30/50 us is specified for 5% overdrive. Also screen the late case
    # by starting that delay only after the detector reaches 5% overdrive.
    threshold = 0.405 * (0.98 * 0.95 if case.slow else 1)
    delay = 50 if case.slow else 30
    # U2 uses R11/R12 without a filter. Its timing is independent of U1.
    u2_trip = threshold * (1 + 10.2 * (1 - e) / (1 + e)) - (
        25e-9 * 102000 * (1 - e) if case.slow else 0
    )
    deck += gate("sense", f"v(vbus)>{u2_trip}", 30, delay)
    deck += gate("bankok", f"v(sense19)>{threshold}", 30, delay)
    return deck


def run(case, step):
    name, _, common, skew, mode, c19, event, comp, *_ = case
    caps = c19, 10
    stacked = mode == "stacked"
    floor = 25 if stacked else (5 if mode == "fault" else 0)
    rails, offset, v5, ramp, scale, ref = startup.rails(
        (caps, common, skew, mode, floor, step, "precharge" if stacked else "together"),
        closed=True,
    )
    unplug = event.startswith("unplug")
    fall = 3 if event == "unplug_slow" else 0.5
    raw = 0.02 if event == "unplug_raw_fast" else 0.2
    transient = event in ("c", "i")
    bias = {"low": -0.25, "high": 0.25}.get(event, 0)
    # Upper controls represent a switch, regulator enable interruption or loss
    # of raw input after initial host enable. Assume IF_EN remains asserted.
    deck = f"""Shohin power interlocks {name}
.options method=gear reltol=1e-5
Vcmd sw 0 pwl(0 0 1u 1 350m 1 350.001m {int(event != "stop")} 365m {int(event != "stop")} 365.001m 1)
Vraw vbus 0 pwl(0 {v5 + 0.015} 350m {v5 + 0.015} {350 + raw}m {0 if unplug else v5 + 0.015})
V5 v5 0 pwl(0 {v5} 350m {v5} {350 + fall}m {0 if unplug else v5})
Vloss loss 0 pulse(0 1 350m .1u .1u {"1m" if transient else "1"} 2)
Bcharge 0 hold i=max(0,(v(v5)-.4-v(hold))/5)
Chold hold 0 5u
Bload hold 0 i=min(v(hold)/1k,50u)
Bdrainload hold 0 i=v(drain)*v(hold)/101k
Bramp 0 x i=v(run)*({ref}+({bias})*v(loss)-v(x))/{5700 * scale}-(1-v(run))*v(x)/4700
C17 x 0 {ramp}n
Bbuffer bus 0 v=min(v(v5),max(v(x),{floor / 1000}))
{rails}
Bq2 k 0 i=v(k)*v(drain)*(v(hold)>1.8)/39.03
Roff k 0 100Meg
"""
    for x, delay in (("c", common + max(-skew, 0)), ("i", common + max(skew, 0))):
        deck += gate(f"on{x}", "v(run)>.5", delay + 0.25, 0.25)
        flag = "run" if stacked else f"on{x}"
        allow = f"1-{int(event == x or event == x + '_stuck')}*v(loss)"
        deck += f"""
Ben{x} en{x} 0 v=v(on{x})*({allow})
Bse{x} se{x} 0 v=v({flag})*({allow})
B{x}loadstep {x} 0 i=v(host)*v({x})/42
B{x}dio {x} k i=pwl(v({x},k),-5,0,{diode(-0.04)})
B{x}clamp {x} s{x} i=(max(0,v({x},s{x})-.55)-max(0,v(s{x},{x})-.55))/50
"""
    deck += gate("track", f"min(v(chi,ilo),v(ihi,clo))>({offset}m)", comp, comp)
    deck += monitors(case)
    deck += gate("ovok", "max(v(ovc),v(ovi))<(v(tovok)>.5 ? .4 : .3945)", 18, 29)
    deck += gate("uvok", "min(v(uvc),v(uvi))>(v(tuvok)>.5 ? .3945 : .4)", 29, 18)
    deck += """
Bpermit permit 0 v=v(sw)*v(track)*v(ovok)*v(fuse)
Bpg pg 0 v=v(run)*v(uvok)
"""
    deck += gate("clear", "v(permit)>.5", 0.5, 0.5)
    deck += gate("run", "v(clear)*v(sense)>.5", 126000, 0.01)
    deck += gate("drain", "v(run)<.5", 5, 0.5)
    deck += gate("hostmr", "v(pg)>.5", 0.5, 0.5)
    deck += gate("host", "v(hostmr)*v(bankok)>.5", 180000, 0.01)
    return simulate(
        deck,
        "v(run) v(permit) v(c) v(i) v(pg) v(host) v(drain) v(hold) v(v5) v(vbus) v(bank) v(bankok) v(fuse)",
        step,
        690000,
    )


def edges(t, signal, rise):
    return t[1:][np.diff((signal > 0.5).astype(int)) == (1 if rise else -1)]


CASES = [
    Trial("nominal", "stable"),
    Trial("stacked", "retry", mode="stacked"),
    Trial("slow_comparator", "retry", mode="stacked", comp=2),
    Trial("c19_trial", "stable", mode="stacked", c19=33),
    Trial("c19_stress", "retry", common=15, mode="stacked", c19=33),
    *(
        Trial(f"late_{rail}_{cap}n", "retry", 0, skew, "fault", cap)
        for rail, skew in (("core", -100), ("io", 100))
        for cap in (10, 33)
    ),
    Trial("stop", "recover", event="stop"),
    Trial("loss_core", "recover", event="c"),
    Trial("loss_io", "recover", event="i"),
    Trial("permanent_core", "shutdown", event="c_stuck"),
    Trial("permanent_io", "shutdown", event="i_stuck"),
    Trial("unplug", "off", event="unplug"),
    Trial("unplug_slow", "off", event="unplug_slow"),
    Trial("unplug_uv", "off", event="unplug_uv"),
    Trial("unplug_raw", "off", event="unplug_raw"),
    Trial("unplug_raw_late", "off", event="unplug_raw", slow=True),
    Trial("unplug_raw_fast", "off", event="unplug_raw_fast", slow=True),
    Trial("bank_floor", "stable", host_end=3.135),
    Trial("bank_sag", "stable", host_end=3.05),
    Trial("bank_drop", "isolate", host_end=2.5),
    Trial("bank_drop_late", "isolate", host_end=2.5, slow=True),
    Trial("bank_ramp", "isolate", host_end=2.5, host_ramp_us=1000),
    Trial("bank_ramp_late", "isolate", host_end=2.5, host_ramp_us=1000, slow=True),
    Trial("reference_low", "isolate", event="low"),
    Trial("reference_high", "shutdown", event="high"),
]


def evaluate(case, step):
    (
        t,
        run_pin,
        permit,
        core,
        io,
        pg,
        host,
        drain,
        hold,
        v5,
        vbus,
        bank,
        bankok,
        fuse,
    ) = run(case, step)
    starts, stops = edges(t, run_pin, True), edges(t, run_pin, False)
    armed, isolated = edges(t, host, True), edges(t, host, False)
    expected = {
        "stable": (1, 0, 1, 0),
        "retry": (5, 5, 0, 0),
        "recover": (2, 1, 2, 1),
        "shutdown": (3, 3, 1, 1),
        "off": (1, 1, 1, 1),
        "isolate": (1, 0, 1, 1),
    }
    activity = tuple(map(len, (starts, stops, armed, isolated)))
    check(activity == expected[case.outcome], f"{case.name} RUN, host edges {activity}")
    for up in starts:
        last = t[(t < up) & (permit < 0.5)]
        check(len(last) and up - last[-1] >= 0.1259, f"{case.name} early restart")
    for up in armed:
        check(up > 0.18, f"{case.name} early startup")
        good = (t <= up) & (t > up - 0.1799)
        check(
            np.all((pg[good] > 0.5) & (run_pin[good] > 0.5) & (bankok[good] > 0.5)),
            f"{case.name} early host",
        )
    for fall in stops:
        # D4 pulls PG_ASIC down on RUN loss even before U9/U10 see UV.
        check(
            not np.any((host > 0.5) & (t > fall + 1e-6) & (t < fall + 0.012)),
            f"{case.name} late isolation on RUN loss",
        )
    for down in isolated:
        pg_falls = edges(t, pg * bankok, False)
        check(
            np.any((pg_falls <= down) & (pg_falls > down - 1e-6)),
            f"{case.name} host failed to isolate",
        )
    check(np.all(v5[host > 0.5] > 3.6), f"{case.name} host active during V5 collapse")
    if case.outcome == "retry":
        check(
            not np.any(pg > 0.5) and np.all(stops - starts < 100e-6),
            f"{case.name} missed fault",
        )
    if case.event != "none":
        check(
            armed[0] < 0.35 < isolated[0],
            f"{case.name} fault was not exercised under load",
        )
    residual = hold12 = None
    if len(stops):
        after = (t > stops[0] + 10e-6) & (t <= stops[0] + 0.012)
        check(
            np.all(drain[after] > 0.5) and np.all(hold[after] > 1.8),
            f"{case.name} drain lost",
        )
        hold12 = np.interp(stops[0] + 0.012, t, hold)
        residual = np.interp(stops[0] + 0.012, t, np.maximum(core, io))
        check(residual < 0.35, f"{case.name} rails failed to discharge")
    if case.outcome == "off":
        check(
            v5[-1] < 0.01 and np.max([core[-1], io[-1]]) < 0.01,
            f"{case.name} unplug failed",
        )
    exposure = source_v = output_v = None
    if case.event.startswith("unplug"):
        source_v = np.interp(isolated[0], t, vbus)
        output_v = np.interp(isolated[0], t, v5)
        check(
            output_v > 3.6 and np.interp(isolated[0], t, hold) > 1.8,
            f"{case.name} lost control bias",
        )
        check(
            (source_v < 2.7) == (case.event == "unplug_raw_fast"),
            f"{case.name} unexpected U1 bias state",
        )
        if case.event.startswith("unplug_raw"):
            check(np.all(fuse > 0.5), "No eFuse credit allowed")
        else:
            check(np.interp(stops[0], t, fuse) < 0.5, "Expected FLT before U2 SENSE")
    if case.host_end < 3.3:
        check(np.all(pg[t > 0.35] > 0.5), f"{case.name} unexpected chip supply loss")
        if case.host_end < VCCO_SCREEN:
            cross = np.interp(VCCO_SCREEN, bank[::-1], t[::-1])
            end = isolated[0] if len(isolated) else t[-1]
            exposure = end - cross
            check(
                np.all(host[(t >= cross) & (t < end)] > 0.5),
                f"{case.name} gap in exposure",
            )
            check(exposure > 0, f"{case.name} missed steady return exposure")
        else:
            check(np.all(bank >= VCCO_SCREEN), "Expected positive steady allowance")
            exposure = 0
    return [
        case.name,
        case.outcome,
        step,
        *activity,
        round(1000 * np.max(abs(core - io)), 3),
        round((stops[0] - starts[0]) * 1e6, 3) if len(stops) else None,
        round((isolated[0] - 0.35) * 1e6, 3) if len(isolated) else None,
        round(hold12, 4) if hold12 is not None else None,
        round(residual, 4) if residual is not None else None,
        round(source_v, 4) if source_v is not None else None,
        round(output_v, 4) if output_v is not None else None,
        round(1e6 * exposure, 3) if exposure is not None else None,
    ]


def sweep():
    with ThreadPoolExecutor(3) as pool:
        rows = list(
            pool.map(
                lambda args: evaluate(*args),
                ((c, step) for c in CASES for step in (50, 10)),
            )
        )
    for coarse, fine in zip(rows[::2], rows[1::2], strict=True):
        check(
            abs(coarse[7] - fine[7]) < 0.5, f"Rail separation shifted by >0.5 mV {fine}"
        )
        for i in (8, 9, 14):
            if fine[i] is not None:
                check(abs(coarse[i] - fine[i]) < 1, f"Timing shifted by >1 us {fine}")
    refined = {r[0]: r for r in rows[1::2]}
    # Independent numeric controls catch deleted deglitch stages, missing
    # U19 filter or accidental reliance on the eFuse during raw SENSE tests.
    for name, expected in (
        ("unplug", 4.3),
        ("unplug_uv", 38.8),
        ("unplug_raw", 49.6),
        ("unplug_raw_late", 82.6),
        ("bank_drop", 84.6),
        ("bank_ramp", 498.7),
    ):
        check(
            abs(refined[name][9] - expected) < 1.0,
            f"Unexpected isolation timing {refined[name]}",
        )
    print(
        "At 3.05 V host supply STABLE stays high beyond the stiff-driver return screen."
    )
    stacked = refined["stacked"]
    print(
        f"Stacked case produced {stacked[3]} starts in 690 ms. Host permission stayed low."
    )
    return (
        "case outcome step_us run_rises run_falls stable_rises stable_falls peak_mV first_run_width_us event_to_isolation_us hold_12ms_V residual_12ms_V vbus_at_isolation_V v5_at_isolation_V host_exposure_us",
        rows,
    )
