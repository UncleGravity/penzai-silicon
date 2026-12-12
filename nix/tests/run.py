#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise real KLayout subprocesses and compare complete DRC marker values."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET


HERE = Path(__file__).resolve().parent
FAILURE_MARKER = "INTENTIONAL_DECK_FAILURE_REGRESSION"


def canonical_element(element: ET.Element) -> tuple:
    """Ignore XML formatting/order, preserving duplicate values and all text."""
    return (element.tag, tuple(sorted(element.attrib.items())),
            (element.text or "").strip(),
            tuple(sorted(canonical_element(child) for child in element)))


def report_signature(path: Path) -> dict:
    root = ET.parse(path).getroot()
    if root.tag != "report-database":
        raise AssertionError(f"Not a KLayout report: {path}")
    if root.find("categories") is None or root.find("items") is None:
        raise AssertionError(f"Incomplete KLayout report: {path}")
    # Report descriptions/generator paths and internal tag-table IDs legitimately
    # differ across executions. Every marker's serialized named values, category,
    # cell, geometry, tags, multiplicity, comments and other fields must match.
    return {
        "top_cell": root.findtext("top-cell", ""),
        "categories": Counter(canonical_element(e) for e in root.findall("categories/category")),
        "cells": Counter(canonical_element(e) for e in root.findall("cells/cell")),
        "items": Counter(canonical_element(e) for e in root.findall("items/item")),
        "rules": Counter(e.findtext("category", "") for e in root.findall("items/item")),
        "named_values": sum(1 for e in root.findall("items/item/values/value")
                            if (e.text or "").startswith("[")),
    }


def compare_reports(reference: Path, actual: Path) -> dict:
    expected, observed = report_signature(reference), report_signature(actual)
    for field in ("top_cell", "categories", "cells", "items"):
        if expected[field] != observed[field]:
            if isinstance(expected[field], Counter):
                missing = list((expected[field] - observed[field]).items())[:2]
                extra = list((observed[field] - expected[field]).items())[:2]
                detail = f"missing={missing!r}; extra={extra!r}"
            else:
                detail = f"expected={expected[field]!r}; observed={observed[field]!r}"
            raise AssertionError(f"Report {field} differ: {detail[:4000]}")
    return {"markers": sum(observed["items"].values()),
            "categories": sum(observed["categories"].values()),
            "named_values": observed["named_values"],
            "rules": dict(observed["rules"])}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runset_path(value: str) -> Path:
    path = Path(value).resolve()
    return path / "gf180mcu.drc" if path.is_dir() else path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--klayout", default="klayout", help="KLayout executable, including the Nix-patched build")
    parser.add_argument("--original-runset", required=True, help="Original gf180mcu.drc or containing directory")
    parser.add_argument("--patched-runset", required=True, help="Patched gf180mcu.drc or containing directory")
    parser.add_argument("--fixtures", required=True, type=Path, help="Pinned PDK testing/unit directory")
    parser.add_argument("--output", required=True, type=Path, help="New or empty directory for reports/logs")
    parser.add_argument("--timeout", type=float, default=60, help="Seconds per private subprocess group (default: 60)")
    args = parser.parse_args()
    klayout = shutil.which(args.klayout)
    if klayout is None:
        parser.error(f"KLayout executable not found: {args.klayout}")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    original, patched = runset_path(args.original_runset), runset_path(args.patched_runset)
    fixtures, output = args.fixtures.resolve(), args.output.resolve()
    required = [original, patched, fixtures / "antenna-1.gds", fixtures / "metal1.gds",
                original.parent / "rule_framework.rb", patched.parent / "rule_framework.rb",
                HERE / "merge-regression.rb", HERE / "density-fixtures.rb"]
    for path in required:
        if not path.is_file():
            parser.error(f"Required file does not exist: {path}")
    if output.exists() and any(output.iterdir()):
        parser.error(f"--output must be empty to prevent stale-report passes: {output}")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "klayout": klayout, "original_runset": str(original), "patched_runset": str(patched),
        "executable_sha256": sha256(Path(klayout)),
        "inputs": {str(p): sha256(p) for p in required}, "processes": [], "tests": [],
    }

    def terminate_on_signal(signum, _frame):
        # Raise through execute's cleanup block, including on Nix cancellation.
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate_on_signal)

    def save() -> None:
        temporary = output / "results.json.tmp"
        temporary.write_text(json.dumps(manifest, indent=2) + "\n")
        temporary.replace(output / "results.json")

    def execute(name: str, command: list[str]) -> dict:
        log = output / f"{name}.log"
        started = time.monotonic()
        timed_out = False
        with log.open("w") as stream:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT,
                                       cwd=output, start_new_session=True)
            try:
                process.wait(timeout=args.timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
            except BaseException:
                # SIGTERM, SIGINT and Python errors must reap our worker group.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=5)
                raise
        record = {"name": name, "command": command, "exit_code": process.returncode,
                  "timed_out": timed_out, "seconds": round(time.monotonic() - started, 3),
                  "log": str(log)}
        manifest["processes"].append(record)
        save()
        return record

    def require_exit(record: dict, expected: int = 0) -> None:
        if record["timed_out"] or record["exit_code"] != expected:
            raise AssertionError(f"{record['name']}: expected exit {expected}, got "
                                 f"{record['exit_code']}, timeout={record['timed_out']}; see {record['log']}")

    def check(name: str, action) -> None:
        try:
            details = action() or {}
            result = {"name": name, "passed": True, **details}
        except (AssertionError, OSError, ET.ParseError) as error:
            result = {"name": name, "passed": False, "error": str(error)}
        manifest["tests"].append(result)
        save()
        print(f"{'PASS' if result['passed'] else 'FAIL'} {name}" +
              (f": {result['error']}" if not result["passed"] else ""), flush=True)

    def macro(name: str, script: Path, variables: dict[str, str] | None = None) -> dict:
        command = [klayout, "-b", "-zz", "-r", str(script)]
        for key, value in (variables or {}).items():
            command.extend(["-rd", f"{key}={value}"])
        record = execute(name, command)
        require_exit(record)
        return record

    def merge_check() -> None:
        record = macro("named-value-merge", HERE / "merge-regression.rb",
                       {"report": str(output / "named-value-merge.lyrdb")})
        if "MERGE_VALUE_TAG_REGRESSION_PASS" not in Path(record["log"]).read_text():
            raise AssertionError("Merge macro did not reach its assertions")

    check("named-value-merge", merge_check)
    macro("density-fixtures", HERE / "density-fixtures.rb", {"output": str(output)})

    def drc(name: str, runset: Path, fixture: Path, deck: str, variant: str,
            mode: str, parallel: bool, top: str | None = None) -> tuple[dict, Path]:
        report = output / f"{name}.lyrdb"
        variables = {"input": str(fixture), "report": str(report), "decks": deck,
                     "variant": variant, "run_mode": mode,
                     "workers": "4" if parallel else "1", "threads": "16" if parallel else "1"}
        if top:
            variables["topcell"] = top
        command = [klayout, "-b", "-zz", "-r", str(runset)]
        for key, value in variables.items():
            command.extend(["-rd", f"{key}={value}"])
        return execute(name, command), report

    cases = [
        ("antenna-deep", fixtures / "antenna-1.gds", "antenna", "E", "deep", None, 1803, None),
        ("metal1-flat", fixtures / "metal1.gds", "metal1", "C", "flat", None, 296, None),
        ("density-clean", output / "density-clean.gds", "density", "E", "deep", "DENSITY", 0, {}),
        ("density-known-violation", output / "density-missing-metal1.gds", "density", "E", "deep", "DENSITY", 1, {"'M1.4'": 1}),
        ("density-wide-comp-gap", output / "density-wide-comp-gap.gds", "density", "E", "deep", "DENSITY", 1, {"'DCF.1a'": 1}),
    ]
    for name, fixture, deck, variant, mode, top, marker_count, rules in cases:
        def case_check(name=name, fixture=fixture, deck=deck, variant=variant,
                       mode=mode, top=top, marker_count=marker_count, rules=rules):
            reference_process, reference = drc(name + "-sequential", original, fixture, deck, variant, mode, False, top)
            require_exit(reference_process)
            actual_process, actual = drc(name + "-parallel", patched, fixture, deck, variant, mode, True, top)
            require_exit(actual_process)
            details = compare_reports(reference, actual)
            if marker_count is not None and details["markers"] != marker_count:
                raise AssertionError(f"Expected {marker_count} markers, got {details['markers']}")
            if marker_count is None and details["markers"] == 0:
                raise AssertionError("Known violating fixture unexpectedly produced no markers")
            if rules is not None and details["rules"] != rules:
                raise AssertionError(f"Expected rule counts {rules}, got {details['rules']}")
            if name == "antenna-deep" and details["named_values"] == 0:
                raise AssertionError("Antenna test must compare named values, not only geometry")
            return details
        check(name, case_check)

    def error_check() -> None:
        error_runset = output / "intentional-error-runset"
        shutil.copytree(patched.parent, error_runset, ignore=shutil.ignore_patterns("testing", "__pycache__"))
        # Nix inputs have read-only directory modes; only make our scratch copy writable.
        for directory, _, _ in os.walk(error_runset):
            Path(directory).chmod(0o755)
        (error_runset / "rule_decks" / "regression_error.rb").write_text(
            "GF180_DRC_REGISTRY.register(id: 'regression_error', path: __FILE__, "
            "priority: 999, tags: ['regression_error']) do\n"
            f"  raise '{FAILURE_MARKER}'\nend\n")
        record, report = drc("intentional-error", error_runset / patched.name,
                             output / "density-clean.gds", "regression_error", "E", "deep", True, "DENSITY")
        require_exit(record, 1)
        if FAILURE_MARKER not in Path(record["log"]).read_text():
            raise AssertionError("Parent failed for an unrelated reason; missing injected error")
        if report.exists():
            raise AssertionError("Failed deck unexpectedly generated an aggregate success report")

    check("worker-error-propagation", error_check)
    failed = sum(not case["passed"] for case in manifest["tests"])
    manifest["passed"] = failed == 0
    save()
    print(f"{len(manifest['tests']) - failed}/{len(manifest['tests'])} tests passed; results: {output / 'results.json'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
