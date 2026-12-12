"""25 MHz closed-loop replay of the shared package, CLK, RESET and D31."""

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from bundle import DEFAULT_PD, HERE, sha, verify
from bundle import check as check_input
from compare import load as checked_reference
from network import SITES, inductors, update_profile

sys.path[:0] = [str(HERE.parent / "pads"), str(HERE.parent / "signal_integrity")]
from paths import channels
from receivers import devices, inputs

STOP = 61


def stop_ns(mode):
    return 25 if mode in ("reset-ref", "warm") else STOP


def data_edges(deck, a, view):
    bit = 0

    def reset_edge(bit, dt=0.0):
        delay, slew = view["reset_fall_ns"][str(bit)]
        start = a.reset_anchor + delay + dt - slew / 1.6
        end = start + slew / 0.8
        return f"Vshape drive 0 PWL(0 1 {start}n 1 {end}n 0)\nBdata a gcore V=v(drive)*v(vcore,gcore)"

    def launch(m):
        nonlocal bit
        h = bit
        bit += 1
        if a.pattern in ("quiet", "release", "reset-ref"):
            return "Edata a gcore vcore gcore 0"
        dt = a.skew * (int(h in a.delay_bits) if a.delay_bits else h // a.group)
        if a.pattern == "warm":
            return reset_edge(32 + h, dt)
        widths = np.diff([float(q) for q in re.findall(r"([0-9.]+)n", m[0])])[::2]
        if "ramps_ns" in view:
            widths = np.array(view["ramps_ns"][h]) / 0.8
        if a.pattern == "single" and h != 7:
            return "Edata a gcore vcore gcore 0"
        t = 10 + dt
        f = 50 + dt
        if "arrival_ns" in view and a.pattern == "routed":
            t, f = (
                np.array(view["arrival_ns"][h])
                + [a.clock_anchor, a.clock_anchor + 40]
                - widths / 2
                + dt
            )
        return f"Vshape drive 0 PWL(0 0 {t}n 0 {t + widths[0]}n 1 {f}n 1 {f + widths[1]}n 0)\nBdata a gcore V=v(drive)*v(vcore,gcore)"

    deck = re.sub(r"(?m)^Vshape drive 0 PWL.*\nBdata .*", launch, deck)
    if bit != 8:
        raise ValueError("Unexpected number of data drivers")
    if a.pattern in ("release", "reset-ref"):
        deck = deck.replace(
            "Edata a gcore vcore gcore 1", "Edata a gcore vcore gcore 0"
        )
    if a.pattern in ("routed", "warm") or (a.pattern == "quiet" and a.irq_high):
        # During READ_DATA, host-to-chip READY stays low, VALID stays high.
        deck = deck.replace(
            "Edata a gcore vcore gcore 1", "Edata a gcore vcore gcore 0", 1
        )
    if a.pattern == "warm":
        deck = deck.replace("Edata a gcore vcore gcore 1", reset_edge(41), 1)
    if getattr(a, "irq_high", False):
        deck, n = re.subn(
            r"(?m)^(\.subckt out10 .*\nEdata a gcore vcore gcore )0$", r"\g<1>1", deck
        )
        if n != 1:
            raise ValueError("Missing IRQ path")
    if getattr(a, "slow_byte", False):
        deck, n = re.subn(
            r"(?m)^XP a gcore vio vg gcore oe pad gcore gcore gcore vcore gcore y gf180mcu_ocd_io__bi_24t$",
            "XP a gcore vio vg gcore oe pad gcore gcore vcore vcore gcore y gf180mcu_ocd_io__bi_24t",
            deck,
            count=8,
        )
        if n != 8:
            raise ValueError("Expected eight byte drivers with fixed SL")
    if a.series != 47:
        deck, n = re.subn(
            r"(?m)^Rseries r_in resistor_r 47.0$",
            f"Rseries r_in resistor_r {a.series}",
            deck,
            count=8,
        )
        if n != 8:
            raise ValueError("Wrong number of series parts")
    return deck


def prepare(a):
    check = verify(a.models, a.pdk)
    check_input(
        a.geometry, json.loads((HERE / "sources.json").read_text())["graphs_sha256"]
    )
    view = {"loads_pf": {"1": 0.0251, "2": 0.025646081, "44": 0.0272}}
    if a.overlay:
        view = json.loads(a.overlay.read_text())
        if a.pattern in ("release", "warm") and not all(
            view.get("oe_ties", {}).get(f"bidir[{i}].pad") == 1 for i in range(32, 40)
        ):
            raise ValueError("Reset study requires fixed driven data pads")
        if view["def_sha256"] != sha(a.layout):
            raise ValueError("Timing overlay from another route")
    elif (
        sha(a.layout)
        != "db22b67e9af7d1c4949a7639e60ee332a8bbd65a6654cb7fee8a480e9f502ada"
    ):
        raise ValueError("New layout requires routed overlay")
    if a.reference:
        ref = checked_reference(a.reference)
        if (
            ref["options"]["pattern"]
            != ("reset-ref" if a.pattern == "warm" else "quiet")
            or not ref["logic"]
            or ref["options"]["u8"] != a.u8
            or ref["options"].get("clock_ohm") != a.clock_ohm
        ):
            raise ValueError("Expected a clean quiet reference with the same U8 corner")
        if ref["options"].get("irq_high", False) != a.irq_high:
            raise ValueError("Mismatched IRQ level")
        if ref["options"]["volts"] != a.volts:
            raise ValueError("Supply mismatch with clock reference")
        # Replace the input pad timing arc once, preserving the clock tree.
        if a.pattern == "warm":
            a.reset_anchor = ref["inputs"]["2"]["core_mid_ns"][0]
        else:
            a.clock_anchor = ref["inputs"]["1"]["core_mid_ns"][0] - view["clock_arc_ns"]
        view["reference_sha256"] = sha(a.reference / "summary.json")
    base = (a.models / "deck.cir").read_text()
    body = base.split(".save ")[0].replace(
        "Vsource mbU12_6 0 3.442", f"Vsource mbU12_6 0 {a.volts}"
    )
    for site in SITES:
        body, n = re.subn(rf"(?m)^Cin[PND]{site} .*\n", "", body)
        if n != 3:
            raise ValueError(f"Wrong number of idle capacitances at {site}")
    body = re.sub(
        r"(?m)^\.nodeset .*",
        lambda m: (
            m[0]
            .replace("=3.442", f"={a.volts}")
            .replace("=3.4320000000000004", f"={a.volts - 0.01}")
        ),
        body,
    )
    body = data_edges(body, a, view)
    receivers = inputs(a.models, view["loads_pf"])
    wires, bonds = inductors(a.models, a.layout, a.bond)
    if a.bond != "center":
        body = update_profile(body, bonds, a.bond)
    lines = [
        body,
        *wires,
        *receivers,
        *channels(
            a.models,
            a.geometry,
            "assert"
            if a.pattern in ("reset-ref", "warm")
            else ("release" if a.pattern == "release" else "high"),
            a.u8,
            a.clock_ohm,
            a.window,
            a.d31_high,
        ),
    ]
    hi = 0 if a.pattern == "release" else 3.3
    lines.extend(
        [
            ".nodeset v(p1)=0 v(src1)=0 v(y1)=0",
            ".nodeset v(p44)=3.3 v(y44)=3.3 v(src44)=3.3"
            if a.d31_high
            else ".nodeset v(p44)=0 v(y44)=0",
            f".nodeset v(p2)={hi} v(y2)={hi} v(src2)={hi} v(finger2)={hi} v(xu8_13.die0)={hi}",
        ]
    )
    names = ["gcore", "vcore", "mbU12_6"]
    for i in range(1, 73):
        names.extend([f"vp{i}", f"vn{i}"])
    for i in SITES:
        names.extend([f"p{i}", f"y{i}", f"src{i}"])
    for i in range(11):
        names.extend([f"rx{i}", f"xo{i}.xreceiver.die0", f"pad{i}"])
    pins = bonds["pins"]
    fets, caps = devices(a.models, receivers)
    names.extend(n for pair in caps.values() for n in pair)
    if a.stress:
        names.extend(n for fet in fets for n in fet[2:])
    vec = (
        [f"v({n})" for n in dict.fromkeys(names)]
        + [f"i(lbw{i})" for i in pins]
        + [f"i(v.xin{i}.vlow)" for i in SITES]
    )
    for j in range(0, len(vec), 10):
        lines.append(".save " + " ".join(vec[j : j + 10]))
    lines.extend(
        [
            ".options "
            + base.split(".options ")[1]
            .split(".control")[0]
            .replace("klu itl1=150", "itl1=55 rshunt=1e11 gmin=1e-11"),
            ".control",
            "set filetype=binary",
            f"tran {a.step}p {stop_ns(a.pattern)}n 0 {a.step}p",
            "write signals.raw all",
            "quit",
            ".endc",
            ".end",
            "",
        ]
    )
    deck = "\n".join(lines)
    if len(re.findall(r"(?m)^Kbw", deck)) != 435:
        raise ValueError("Missing mutual terms")
    out = a.output
    out.mkdir(exist_ok=True, parents=True)
    if (out / "deck.cir").exists():
        raise FileExistsError(
            f"Choose a fresh run directory, {out} already contains a deck"
        )
    (out / "caps.json").write_text(json.dumps(caps))
    if a.stress:
        (out / "fets.json").write_text(json.dumps(fets))
    (out / "deck.cir").write_text(deck)
    shutil.copyfile(a.models / "pad.inc", out / "pad.inc")
    for p in (a.pdk / "libs.tech/ngspice").glob("*.ngspice"):
        if not (out / p.name).exists():
            (out / p.name).symlink_to(p.resolve())
    metadata = {
        "model_manifest_sha256": check,
        "def_sha256": sha(a.layout),
        "geometry_sha256": sha(a.geometry),
        "view": view,
        "options": {k: v for k, v in vars(a).items() if not isinstance(v, Path)},
        "deck_sha256": sha(out / "deck.cir"),
        "simulator_sha256": sha(Path(shutil.which("ngspice")))
        if not a.prepare
        else None,
    }
    write_package(out, metadata, bonds)


def write_package(out, metadata, bonds):
    options = metadata["options"]
    (out / "bonds.json").write_text(json.dumps(bonds, indent=2) + "\n")
    metadata.update(
        core_nf=2.2440513912009616,
        params={
            "dc": options["volts"],
            "current": 0.07,
            "stop": stop_ns(options["pattern"]),
            "bond": options["bond"],
            "interval": 40,
            "cap": 47,
            "cl": 0.6,
            "pattern": options["pattern"],
        },
        views={
            path.name: sha(path)
            for path in [out / "pad.inc", out / "deck.cir", out / "bonds.json"]
        },
    )
    (out / "params.json").write_text(json.dumps(metadata, indent=2) + "\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    for arg in ["models", "geometry", "layout"]:
        p.add_argument("--" + arg, required=True, type=Path)
    p.add_argument("--pdk", default=DEFAULT_PD, type=Path)
    p.add_argument("--step", type=float, default=10.0)
    p.add_argument("--volts", type=float, default=3.3735)
    p.add_argument("--skew", type=float, default=0.0)
    p.add_argument("--group", type=int, choices=[1, 2, 4, 8], default=1)
    p.add_argument("--series", type=float, default=47.0)
    p.add_argument("--clock-ohm", type=float)
    p.add_argument("--bond", choices=["low", "center", "high"], default="center")
    p.add_argument("--u8", choices=["typ", "max"], default="typ")
    p.add_argument(
        "--pattern",
        choices=[
            "aligned",
            "quiet",
            "single",
            "release",
            "routed",
            "reset-ref",
            "warm",
        ],
        default="aligned",
    )
    p.add_argument("--overlay", type=Path)
    p.add_argument("--window", type=float, default=25.0)
    p.add_argument(
        "--reference", type=Path, help="Quiet run directory for the first clock launch"
    )
    p.add_argument(
        "--delay-bits",
        nargs="+",
        choices=range(8),
        type=int,
        help="Diagnostic launch delay mask",
    )
    p.add_argument(
        "--irq-high", action="store_true", help="READ_DATA with IRQ high and READY low"
    )
    p.add_argument(
        "--d31-high",
        action="store_true",
        help="Hold U7 B8 high at the 3.3 V module rail",
    )
    p.add_argument(
        "--slow-byte",
        action="store_true",
        help="Diagnostic swap SL to high on the eight data output pads",
    )
    p.add_argument("--stress", action="store_true")
    p.add_argument("--prepare", action="store_true")
    a = p.parse_args()
    if a.slow_byte and a.stress:
        p.error(
            "FET map is specific to the released SL tie. Omit --stress for this diagnostic."
        )
    if a.irq_high and a.pattern not in ("quiet", "routed"):
        p.error("IRQ level applies only to a readback pair")
    if a.pattern == "routed" and not (a.overlay and a.reference):
        p.error("routed pattern requires a timing overlay and quiet clock reference")
    if a.pattern == "warm" and not (a.reference and a.overlay):
        p.error("warm needs routed reset paths and a reset-ref calibration")
    if a.reference and a.pattern not in ("routed", "warm"):
        p.error("supply a reference only for routed and warm patterns")
    if a.step <= 0 or a.window < 0 or a.skew < 0 or a.series <= 0:
        p.error("Invalid time or impedance")
    if a.pattern == "release" and not a.overlay:
        p.error("Verify constant OE for the reset study")
    prepare(a)
    if a.prepare:
        return
    started = time.monotonic()
    with (a.output / "log").open("w") as stream:
        subprocess.run(
            ["ngspice", "-n", "-D", "ngbehavior=hsa", "-b", "deck.cir"],
            cwd=a.output,
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=True,
        )
    print(f"Simulation took {time.monotonic() - started:.1f} s", flush=True)
    from analyse import report

    report(a.output)


if __name__ == "__main__":
    main()
