"""Recompute Shohin supply sequencing screens from the repository root."""

import csv
from pathlib import Path

import feedback
import shutdown
import startup

OUT = Path("build/boards/shohin/power")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, model in (
        ("startup_skew", startup),
        ("shutdown", shutdown),
        ("feedback", feedback),
    ):
        fields, rows = model.sweep()
        path = OUT / f"{name}.csv"
        with path.open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(fields.split())
            writer.writerows(rows)
        print(f"{len(rows)} {name} cases, see {path}", flush=True)


if __name__ == "__main__":
    main()
