# SPDX-License-Identifier: Apache-2.0
"""Bound the isolated capacitor approximation with uniform 64-site rows."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import characterize as cells
import numpy as np
from core import OUT, PDK
from fill import WIDTHS, fit
from scipy.optimize import least_squares


def row(path, w):
    """Flatten abutting Magic cell replicas, keeping one label per shared rail."""
    mag = path.read_text()
    pitch = w * 112
    assert "magscale 1 10" in mag and f"string FIXED_BBOX 0 0 {pitch} 784" in mag
    lines = []
    for line in mag.splitlines():
        if line.startswith("<< properties >>"):
            break
        if line.startswith("rect "):
            x0, y0, x1, y1 = map(int, line.split()[1:])
            for dx in range(0, 64 * 112, pitch):
                lines.append(f"rect {x0 + dx} {y0} {x1 + dx} {y1}")
        else:
            lines.append(line)
    path.write_text("\n".join([*lines, "<< end >>", ""]))


def measure(work):
    cells.extract(work)
    single = dict(r for p in cells.SWEEP for r in cells.simulate(work, *p))
    for w in WIDTHS:
        row(work / f"{cells.LIB}__fillcap_{w}.mag", w)
    cells.run(
        work,
        [
            "magic",
            "-dnull",
            "-noconsole",
            "-rcfile",
            str(PDK / "libs.tech/magic/gf180mcuD.magicrc"),
        ],
        Path(cells.__file__).with_name("extract.tcl").read_text(),
    )
    for w in WIDTHS:
        netlist = (work / f"fillcap_{w}.spice").read_text()
        assert len(re.findall("(?mi)^x", netlist)) == 2 * (64 // w)
    abutted = dict(r for p in cells.SWEEP for r in cells.simulate(work, *p))
    return single, abutted


def solve(freq, c, g, guess):
    """Fit two passive branches per cell with relative error in C and conductance."""
    s = 2j * np.pi * freq * 1e-9

    def residual(x):
        ci, a, b, t1, t2 = np.exp(x)
        y = ci + a / (1 + 1e-3 * s * t1) + b / (1 + 1e-3 * s * t2)
        return np.r_[y.real / c - 1, (s * y).real / g - 1]

    solution = least_squares(residual, np.log(guess), gtol=1e-11, xtol=1e-11, ftol=1e-11)
    params = np.exp(solution.x)
    assert solution.success and min(params) > 0 and max(abs(solution.fun)) < 0.00022
    return params.tolist(), float(abs(solution.fun).max())


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=OUT) as tmp:
        isolated, abutted = measure(Path(tmp))
    params, static, errors = {}, {}, {}
    freq = np.array(cells.MHZ) * 1e6
    for p in cells.SWEEP:
        key = "/".join(map(str, p))
        params[key] = {}
        static[key] = {}
        errors[key] = {}
        for w in WIDTHS:
            c, g = np.array([isolated[*p, f, w] for f in cells.MHZ]).T
            initial = fit(freq, c, g)
            c, g = np.array([abutted[*p, f, w] for f in cells.MHZ]).T / (64 // w)
            params[key][w], errors[key][w] = solve(freq, c, g, initial)
            static[key][w] = float(c[cells.MHZ.index(1000)])
    for name, report in [("fillers", params), ("static", static), ("max_error", errors)]:
        (OUT / f"{name}.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        "maximum relative error by width", {w: max(e[w] for e in errors.values()) for w in WIDTHS}
    )
