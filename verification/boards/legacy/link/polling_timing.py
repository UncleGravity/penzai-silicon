"""Apply the measured 300 mm polling-ribbon delay differences to a new chip replay.

The retained study covers the path up to U6 on an unchanged board and FPGA
launch. It is independent of downstream ASIC placement. Do not use this on a
different board, FPGA route, host drive mode or cable.

Default to strict one-cycle timing. The controlled-release screen additionally
requires four reset and four settling clocks. It checks the last settling
sample even though the bridge discards all four. Electrical reset quality,
uncontrolled loss of power and analog glitches are separate checks.
"""

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
STUDY = Path(__file__).with_name("polling-300mm.json")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def apply(rows, deltas):
    unique = {(p["name"], p["host"], p["sig"], p["edge"]) for p in rows}
    if len(unique) != 1584 or len(rows) != 1584:
        raise ValueError("Expected 1,584 distinct pin, edge and corner paths")
    changes = {(d["bit"], d["edge"]): d for d in deltas}
    if (
        set(changes) != {(i, edge) for i in (17, 18, 19) for edge in ("rise", "fall")}
        or len(deltas) != 6
    ):
        raise ValueError("Incomplete ribbon sensitivities")
    counts = {}
    for row in rows:
        if not all(math.isfinite(row[k]) for k in ("setup", "hold")):
            raise ValueError("Invalid timing value")
        for (bit, edge), d in changes.items():
            if row["sig"] != f"h2c_data[{bit}]" or row["edge"] != edge:
                continue
            if row["direction"] != "forward" or not all(
                math.isfinite(d[k])
                for k in ("worst_setup_delta_ns", "worst_hold_delta_ns")
            ):
                raise ValueError("Unexpected ribbon path or delay")
            counts[bit, edge] = counts.get((bit, edge), 0) + 1
            row["setup"] -= max(0, d["worst_setup_delta_ns"])
            row["hold"] += min(0, d["worst_hold_delta_ns"])
    if set(counts) != set(changes) or set(counts.values()) != {18}:
        raise ValueError("Expected every D17–19 edge at 9 ASIC × 2 FPGA corners")
    return {
        direction: {
            metric: min(r[metric] for r in rows if r["direction"] == direction)
            for metric in ("setup", "hold")
        }
        for direction in ("forward", "returns")
    }


def controlled_setup(paths, sync_pin):
    """Allow only a verified reset launch during the four idle clocks.

    Stage 2 releases on settling edge 2. Budget through the sample at
    settling edge 4, one 40 ns period beyond the normal next-edge sample.
    Keep the full hold checks and every active transfer single-cycle.
    """

    def key(r):
        return r["name"], r["host"], r["sig"], r["edge"]

    active = {key(r): r for r in paths["steady"]}
    if (len(active) != len(paths["steady"]) or len(active) != len(paths["adjusted"])
            or set(active) != {key(r) for r in paths["adjusted"]}):
        raise ValueError("Reset and steady timing cases differ")
    if not all(math.isfinite(r[k]) for rows in paths.values() for r in rows for k in ("setup", "hold")):
        raise ValueError("Invalid timing value")
    failures = [r for r in paths["adjusted"] if r["setup"] < 0]
    allowed = {f"c2h_data[{i}]": (i, 4) for i in (0, 4, 5, 6)}
    direct = "c2h_data[7]"
    gate = None
    if any(r["sig"] == direct for r in failures):
        # Bit 7 has no intentional delay cells. Require both inputs to the
        # same final mask gate across every corner and polarity. The explicit
        # setup extension applies only to launches from synchronizer stage 2.
        direct_rows = [r for r in paths["adjusted"] if r["sig"] == direct]
        allowed[direct] = (7, 0)
        gate = direct_rows[0]["max_launch"].get("mask_input", "").split("/")[0]
        data_pin = active[key(direct_rows[0])]["max_launch"]["pin"]
        corners = {r["name"] for r in paths["adjusted"]}
        pairs = {(r["name"], r["host"], r["edge"]) for r in direct_rows}
        if not gate or len(corners) != 9 or pairs != {
            (name, host, edge) for name in corners for host in ("SLOW", "FAST") for edge in ("rise", "fall")
        }:
            raise ValueError("Missing bit 7 mask evidence")
        for r in direct_rows:
            a = active[key(r)]["max_launch"]
            b = r["max_launch"]
            if (a.get("mask_input") != gate + "/A" or b.get("mask_input") != gate + "/B"
                    or a["pin"] != data_pin or data_pin == sync_pin or not data_pin.endswith("/Q")
                    or a["net"] != "i_chip_core.matrix_fp32.controller.c2h_data_reg[7]"
                    or b["net"] != "i_chip_core.matrix_fp32.frontend.reset_sync[1]"
                    or b["pin"] != sync_pin or a["stages"] != 0 or b["stages"] != 0):
                raise ValueError(f"Unverified direct byte mask at {key(r)}")
    for r in failures:
        a = active[key(r)]
        bit, count = allowed.get(r["sig"], (None, None))
        if (
            count is None
            or r["direction"] != "returns"
            or a["direction"] != "returns"
            or r["max_launch"]
            != {
                "pin": sync_pin,
                "net": "i_chip_core.matrix_fp32.frontend.reset_sync[1]",
                "stages": count,
                **({"mask_input": gate + "/B"} if count == 0 else {}),
            }
            or a["max_launch"]["net"]
            != f"i_chip_core.matrix_fp32.controller.c2h_data_reg[{bit}]"
            or a["max_launch"]["stages"] != count
            or r["setup"] + 40 < 0
        ):
            raise ValueError(f"Unqualified reset timing failure at {key(r)}")
    if any(r["hold"] < 0 for rows in paths.values() for r in rows) or any(
        r["setup"] < 0 for r in active.values()
    ):
        raise ValueError(
            "A hold or active setup failure cannot use reset settling time"
        )
    return {
        "passed": True,
        "diagnostic_failures": len(failures),
        "bits": sorted({allowed[r["sig"]][0] for r in failures}),
        "direct_bit7_mask": gate,
        "minimum_settling_ns": min((r["setup"] + 40 for r in failures), default=None),
    }


def release_evidence(work, replay, review, inputs):
    """Require the live proof, sampled-host test and both physical reset edges."""

    def record(path):
        inputs[str(path.resolve())] = digest(path)
        return path

    for task, marker in (
        ("prove", "successful proof by k-induction"),
        ("cover", "reached cover statement"),
    ):
        proof = work / "formal" / f"return_release_{task}"
        config = record(ROOT / "verification/formal/return_release.sby")
        expected = subprocess.check_output(["sby", "--dumpcfg", config, task], cwd=ROOT)
        if (
            record(proof / "status").read_text().split()[0] != "PASS"
            or marker not in record(proof / "PASS").read_text()
            or record(proof / "config.sby").read_bytes() != expected
        ):
            raise ValueError(f"Missing return release {task}")
        for source in (
            "hardware/ip/accelerator/platform/link_frontend.sv",
            "hardware/ip/accelerator/core/fp32_memory_controller.sv",
            "verification/formal/return_release.sv",
        ):
            if digest(record(ROOT / source)) != digest(
                record(proof / "src" / Path(source).name)
            ):
                raise ValueError(f"Stale proof input {source}")

    reset = work / "reset/as-routed"
    stop_file = record(work / "gates/reset/stop/stop.json")
    stop = json.loads(stop_file.read_text())
    release_file = record(reset / "reset.json")
    release = json.loads(release_file.read_text())
    assertion = json.loads(record(reset / "controlled-assertion.json").read_text())
    checked = {Path(p).resolve(): value for p, value in assertion["inputs"].items()}
    for path in (stop_file, release_file, replay / "bridge-review.json"):
        if checked.get(path.resolve()) != digest(path):
            raise ValueError(f"Reset check used different inputs at {path}")
    link = json.loads(record(replay / "inputs.json").read_text())
    for name, value in review["path_sha256"].items():
        path = record(replay / name)
        if digest(path) != value or (
            not name.startswith("bridge-") and link.get(str(path.resolve())) != value
        ):
            raise ValueError(f"Timing paths changed after bridge review at {name}")
    (db,) = [p for p in link if Path(p).name == "chip_top.odb"]
    if (
        release["inputs"].get(db) != link[db]
        or release["channel"] != "routed"
        or not release["channel_screen"]["as_routed"]
        or release["comparison_r67_ohm"] is not None
        or len(release["cases"]) != 18
        or len(assertion["rows"]) != 36
        or stop["restarts"] != 12
        or stop["ignored_settling_samples"] != 52
        or review["sample_ns"] != 7.5
    ):
        raise ValueError(
            "Controlled reset requires matching routed and 4+4 startup checks"
        )
    margins = [
        release["worst"][f"{tag}_{metric}_ns"]
        for tag in ("chain", "release", "routed")
        for metric in ("setup", "hold")
    ]
    margins.extend(
        assertion["worst"][k][k]
        for k in (
            "last_hold_ns",
            "next_setup_ns",
            "release_setup_ns",
            "release_hold_ns",
        )
    )
    if not all(math.isfinite(m) and m >= 0 for m in margins):
        raise ValueError("Controlled reset timing failed")
    return release["pins"][1][0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument(
        "--controlled-release",
        type=Path,
        metavar="REVIEW_OUT",
        help="Check staged return setup against the verified 4+4 host protocol",
    )
    args = parser.parse_args()
    dest = args.replay / "polling.json"
    dest.unlink(missing_ok=True)
    receipt = args.replay / "bridge-review.json"
    inputs = {str(receipt.resolve()): digest(receipt)}
    review = json.loads(receipt.read_text())
    study = json.loads(STUDY.read_text())
    board = ROOT / "build/boards/fixtures/motherboard/kr260-motherboard.kicad_pcb"
    if digest(board) != study["board"] or review["irq_mode"] != "polling_guard":
        raise SystemExit("Board or IRQ mode changed. Repeat the ribbon study.")
    if any(review["route_sha256"][k] != v for k, v in study["route_sha256"].items()):
        raise SystemExit("FPGA launch changed. Repeat the ribbon study.")
    summary, paths = {}, {}
    for mode in ("adjusted", "steady"):
        src = args.replay / f"bridge-{mode}-paths.json"
        inputs[str(src.resolve())] = digest(src)
        rows = json.loads(src.read_text())
        summary[mode] = apply(rows, study["rows"])
        paths[mode] = rows
        (args.replay / f"poll-{mode}-paths.json").write_text(json.dumps(rows, indent=1))
    print(json.dumps(summary, indent=2))
    raw = all(
        v >= 0
        for mode in summary.values()
        for pair in mode.values()
        for v in pair.values()
    )
    controlled = None
    if args.controlled_release:
        pin = release_evidence(args.controlled_release, args.replay, review, inputs)
        controlled = controlled_setup(paths, pin)
        if (
            controlled["diagnostic_failures"]
            != review["adjusted"]["returns"]["setup"]["failures"]
        ):
            raise ValueError("Reset-inclusive path count changed after bridge review")
        print("Controlled release", controlled)
    passed = raw or bool(
        controlled and controlled["passed"] and review["reset_setup_pending"]
    )
    dest.write_text(
        json.dumps(
            {
                "passed": passed,
                "raw_all_paths_passed": raw,
                "controlled_release": controlled,
                "ns": summary,
                "study_sha256": digest(STUDY),
                "inputs": inputs,
            },
            indent=2,
        )
        + "\n"
    )
    if not passed:
        raise SystemExit("Polling link timing violation")


if __name__ == "__main__":
    main()
