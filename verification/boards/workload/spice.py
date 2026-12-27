# SPDX-License-Identifier: Apache-2.0
"""Check the U17 peak in ngspice with equal charge and two finite pulse widths."""

import re
import subprocess


def check(rises, period, nf, nh, peak):
    event = peak["droop_after_clock"]
    if event is None:
        return {}
    start, stop = max(0, event - 4000 // period), min(len(rises), event + 5)
    results = {}
    for width in (0.02, 2):
        points = []
        for j, count in enumerate(rises[start:stop]):
            if count:
                t = (j + 0.5) * period - width / 2
                ma = 3.3 * 93 * int(count) / width
                points.append(f"{t}n 0 {t + 0.01}n {ma}m {t + width}n {ma}m {t + width + 0.01}n 0")
        deck = f"""U17 deviation from unloaded supply
.options reltol=1e-8 abstol=1e-13 vntol=1e-10 chgtol=1e-18 trtol=1
Rfeed 0 line 0.020
Lfeed line vdd {nh}n
C78 vdd 0 {nf}n
Iload vdd 0 PWL({" ".join(points)})
.tran 20p {(stop - start) * period}n 0 20p
.meas tran vmin MIN v(vdd) FROM={(event - start) * period}n TO={(stop - start) * period}n
.end
"""
        out = subprocess.check_output(["ngspice", "-n", "-b"], input=deck, text=True, timeout=60)
        value = re.search(r"(?m)^vmin\s*=\s*(\S+)", out)
        if not value or abs(-1000 * float(value[1]) - peak["droop_mV"]) > (0.01 if width < 1 else 1):
            raise ValueError(f"U17 peak mismatch at {period} ns, {nf} nF, {nh} nH, {width} ns pulse")
        results[f"{width}ns"] = round(-1000 * float(value[1]), 3)
    return results
