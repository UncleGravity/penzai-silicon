"""Review the routed two-row chip at every signoff corner."""

import argparse
import sys
from pathlib import Path

from route32 import PROFILE

PHYSICAL = Path("verification/benchmarks/systolic/paired/physical").resolve()
sys.path.insert(0, str(PHYSICAL))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--layout", type=Path, help="Defaults to BUILD/first")
    parser.add_argument(
        "--snapshot", action="store_true", help="Check a separate snapshot clock"
    )
    parser.add_argument("--banked", action="store_true", help="Check snapshot and accumulator gates")
    args = parser.parse_args()
    if not PROFILE.is_dir() or not PHYSICAL.is_dir():
        parser.error("Start in the repository root")
    from close_streamed import review

    build = args.build.resolve()
    review(
        build, (args.layout or build / "first").resolve(), pair=True,
        snapshot=args.snapshot, banked=args.banked,
    )


if __name__ == "__main__":
    main()
