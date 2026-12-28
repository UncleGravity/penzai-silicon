# SPDX-License-Identifier: Apache-2.0
"""Check a recorded inference or locate differences between two recordings."""
import argparse
import json
from pathlib import Path
import sys

from . import recording
# Existing board replay and wire fixtures use the decoded captures directly.
from .recording import Run, differences as diff


def main():
    parser = argparse.ArgumentParser(prog="accord", description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    check = commands.add_parser("check", help="validate inference against the model, input and wire contract")
    check.add_argument("run", type=Path)
    check.add_argument("--model", type=Path, help="relocated model directory")
    check.add_argument("--input", type=Path, help="relocated WAV")
    check.add_argument("--rtl", action="store_true", help="also replay projections against Shohin RTL")
    compare = commands.add_parser("diff", help="compare common checkpoints, ignoring performance counters")
    compare.add_argument("a", type=Path)
    compare.add_argument("b", type=Path)
    compare.add_argument("--all", action="store_true", help="first difference in each changed tensor")
    for sub in (check, compare):
        sub.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "check":
            report = recording.check(args.run, model=args.model, input=args.input, rtl=args.rtl)
            text = f"Passed ({report['backend']}, {report['projections']} projections) · " + ", ".join(report["checks"])
            text += "\nSkipped " + ", ".join(f"{key} ({why})" for key, why in report["skipped"].items())
        else:
            report = recording.diff(args.a, args.b, all=args.all)
            text = "\n".join(report["differences"]) or f"Matched ({report['compared']})"
    except (Exception, SystemExit) as exc:
        text = f"Check failed: {exc}"
        report = dict(status="failed", error=str(exc))
    ok = report["status"] == "passed"
    print(json.dumps(report) if args.json else text, file=sys.stdout if args.json or ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
