# SPDX-License-Identifier: Apache-2.0
"""Half-rate die-only STA. Reuse the 25 MHz layout, libraries and extracted SPEFs."""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path("hardware/targets/gf180-asic/profile2-fp32").resolve()))
import phase_gate_review as gates
import signoff


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("layout", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--banked", action="store_true", help="Expect eight extra accumulator clocks."
    )
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    layout, out = args.layout.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    odb, old_sdc, spefs = layout / "chip_top.odb", layout / "chip_top.sdc", layout / "signoff/spef"
    cfg = json.loads((args.build / "resolved-config.json").read_text())
    baseline = json.loads((layout / "signoff/signoff-report.json").read_text())
    previous = set(baseline["inputs"].values())
    # Relocated baselines are allowed only if all original timing inputs still match.
    assert set(signoff.timing_inputs(odb, old_sdc, spefs, cfg).values()) <= previous
    text = old_sdc.read_text()
    # Same zero-flight 5 pF fixture. Forward data launches half a cycle after the
    # virtual base rise. Physical I/O phase offsets belong to the board study.
    for name, old, new in [
        ("link", "40.0000 -waveform {0.0000 23.0000}", "80.0000 -waveform {0.0000 43.0000}"),
        (
            "host_forward",
            "40.0000 -waveform {20.0000 40.0000}",
            "80.0000 -waveform {40.0000 80.0000}",
        ),
        ("host_return", "40.0000", "80.0000"),
    ]:
        prefix = f"create_clock -name {name} -period "
        assert text.count(prefix + old) == 1
        text = text.replace(prefix + old, prefix + new)
    sdc = out / "chip_top.sdc"
    sdc.write_text(text)
    expected = gates.PHASES | {"pair", "snapshot"}
    if args.banked:
        expected |= {f"acc[{n}]" for n in range(8)}
    assert gates.AUDIT.count("!= 40.0") == 1
    audit = gates.AUDIT.replace("!= 40.0", "!= 80.0").replace("25 MHz", "12.5 MHz")

    def corner(job):
        rc, pvt = job
        spef = spefs / f"{rc}.spef"
        timing = signoff.run_sta_corner(odb, sdc, spef, cfg, out, pvt, rc)
        work = out / "phase-gates" / timing["corner"]
        lines = [f"read_liberty {{{lib}}}" for lib in signoff.corner_libs(cfg, pvt)]
        lines += [
            f"read_db {{{odb}}}",
            f"read_spef {{{spef}}}",
            f"read_sdc {{{sdc}}}",
            f"set phase_count {len(expected)}",
            audit,
        ]
        signoff.run_openroad(work, "gate", "\n".join(lines), threads=1)
        return timing, gates.review(work, expected)

    jobs = [(rc, pvt) for rc in signoff.RC_CORNERS for pvt, _ in signoff.PVT_CORNERS]
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        timings, clocks = zip(*pool.map(corner, jobs))
    assert len(timings) == len(clocks) == 9
    worst = {key: min(c[key] for c in timings) for key in ("setup_slack_ns", "hold_slack_ns")}
    for key in ("gates_setup_ns", "gates_hold_ns", "enables_setup_ns", "enables_hold_ns"):
        worst[key] = min(p[key] for c in clocks for p in c["phases"].values())
    worst["pulse_slack_ns"] = min(c["pulse_slack_ns"] for c in clocks)
    passed = min(worst.values()) >= 0 and not any(sum(c["violations"].values()) for c in timings)
    report = {
        "passed": passed,
        "worst": worst,
        "corners": timings,
        "clocks": clocks,
        "inputs": signoff.timing_inputs(odb, sdc, spefs, cfg),
    }
    (out / "slow-sta.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(worst, indent=2))
    if not passed:
        raise SystemExit("Review timing or electrical findings")


if __name__ == "__main__":
    main()
