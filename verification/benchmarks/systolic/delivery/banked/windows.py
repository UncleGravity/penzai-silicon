# SPDX-License-Identifier: Apache-2.0
"""Additional five-cycle compute and transfer stress cases, with measured logic pulses."""

import argparse
from unittest.mock import patch

import network
import rails
import supply
from core import OUT, write

CASES = (
    "q2_tile256",
    "q2_tile256_b0-read-mac",
    "q4_tile256",
    "q4_tile256_b0-read-mac",
    "q8-step_b1-write-mac",
)
SCREENS = ("wlo-Cu-2-hot", "wlo-Au-2-hot", "whi-Cu-2-base", "whi-Au-0-base")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions")
    supply.verify_models()
    supply.calibration()
    with (
        patch.object(rails, "WRITE", args.case),
        patch.object(rails, "demand", lambda trial, *a: network.loads(*a)),
    ):
        for model in ("fixed", "fit"):
            target = OUT / "windows" / args.case / model
            for endpoint in SCREENS:
                for trial in ("control", "fill4"):
                    dest = target / trial / endpoint
                    if (dest / "checked.json").is_file():
                        continue
                    row = rails.run(trial, endpoint, target, nominal=3.430, lossy=model == "fit")
                    row.update(case=args.case, model=model)
                    write(dest / "checked.json", row)
                    print(args.case, model, trial, endpoint, row["min_V"], row["max_V"], flush=True)


if __name__ == "__main__":
    main()
