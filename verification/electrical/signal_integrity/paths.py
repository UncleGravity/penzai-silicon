"""Assemble loaded KiCad copper, real TSSOP pin parasitics and U8 driver coefficients."""

import importlib.util
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "verification/boards/legacy/link"))
import reset_channel as reset


def sections(lines):
    """Turn lossless segments into symmetric LC sections of at most 10 ps flight."""
    for line in lines:
        if line.startswith(".model"):
            continue
        if not line.startswith("O"):
            yield line
            continue
        tag, start, _, end, _, model = line.split()
        spec = next(z for z in lines if z.startswith(".model " + model + " "))
        L, C = map(float, re.search(r" L=(\S+) G=0 C=(\S+) LEN=1", spec).groups())
        n = max(1, math.ceil(math.sqrt(L * C) / 10e-12))
        for j in range(n):
            a = start if j == 0 else f"{tag}n{j}"
            b = end if j + 1 == n else f"{tag}n{j + 1}"
            yield f"L{tag}_{j} {a} {b} {L / n}"
            yield f"C{tag}a{j} {a} 0 {C / n / 2}"
            yield f"C{tag}b{j} {b} 0 {C / n / 2}"


def waveform(line, mode, window_ps):
    key = line.split()[0]
    x = np.fromstring(line.split("(")[1].split(")")[0], sep=" ").reshape(-1, 2)
    ns, coef = x[:, 0] * 1e9, x[:, 1]
    if mode == "low":
        return f"{key} {key[1:].upper()} GND {coef[0]}"
    if mode == "high":
        return f"{key} {key[1:].upper()} GND {np.interp(40.0, ns, coef)}"
    # The archive contains the KiCad dual-fixture reconstruction of the TI
    # rising edge at 20 ns and falling edge at 60 ns. Preserve each edge.
    t = [0.0]
    y = [np.interp(40.0, ns, coef) if mode == "assert" else coef[0]]
    edges = {
        "clock": [(20, 1), (60, 24), (20, 41)],
        # The DDR duty-clock host releases reset at its base falling phase,
        # four ns before the delayed U8 clock falls. Upstream skew is external.
        "release": [(20, 20)],
        "assert": [(60, 3)],
    }
    for origin, launch in edges[mode]:
        mask = (ns >= origin - 0.5) & (ns < origin + 13)
        t.extend(ns[mask] - origin + launch)
        y.extend(coef[mask])
    if not np.all(np.diff(t) > 0):
        raise ValueError("Driver waveform is not increasing in time")
    # Drop interpolable points. Check every original coefficient sample.
    t, y = np.array(t), np.array(y)
    if window_ps:
        # Integrate narrow KU/KD spikes so their time area survives resampling.
        # A second, finer window checks resolution against the original model.
        width = window_ps / 1000
        grid = np.arange(0, t[-1] + width, width)
        knots = np.unique(np.r_[t, grid - width / 2, grid + width / 2])
        vals = np.interp(knots, t, y)
        integral = np.r_[0, np.cumsum(np.diff(knots) * (vals[1:] + vals[:-1]) / 2)]
        y = (
            np.interp(grid + width / 2, knots, integral)
            - np.interp(grid - width / 2, knots, integral)
        ) / width
        t = grid
    keep = {0, len(t) - 1}
    stack = [(0, len(t) - 1)]
    while stack:
        i, j = stack.pop()
        if j - i < 2:
            continue
        err = np.abs(y[i + 1 : j] - np.interp(t[i + 1 : j], t[[i, j]], y[[i, j]]))
        k = int(err.argmax()) + i + 1
        if err.max() > 1e-4:
            keep.add(k)
            stack.extend([(i, k), (k, j)])
    ix = sorted(keep)
    if np.max(abs(y - np.interp(t, t[ix], y[ix]))) > 0.000101:
        raise ValueError("IBIS waveform reduction exceeded tolerance")
    return (
        f"{key} {key[1:].upper()} GND PWL("
        + "".join(f"\n+ {t[i]:.12g}n {y[i]:.12g}" for i in ix)
        + ")"
    )


def u8(models, site, mode, corner, window_ps):
    src = (models / f"U8-{corner}.spice").read_text()
    # Y6 and Y7 share an IBIS output model. Replace only the package and
    # the time bases used for the KU/KD coefficient sources.
    pin = 12 if site == 1 else 13
    ibis = (models / "U8.ibs").read_text().split("[Component]            LVC541A_PW")[1]
    row = next(line.split() for line in ibis.splitlines() if line.startswith(f"{pin} "))
    if row[2] != "LVC541A_OUT":
        raise ValueError("Unexpected U8 driver")
    lines = [f".subckt u8_{pin} GND PIN"]
    for line in src.splitlines():
        if not line or line.startswith(("*", ".SUBCKT")):
            continue
        if line.startswith(".ENDS"):
            break
        if line.startswith(("Vku ", "Vkd ")):
            line = waveform(line, mode, window_ps)
        if line.startswith(("RPIN ", "LPIN ", "CPIN ")):
            line = line.rsplit(" ", 1)[0] + " " + row[3 + "RLC".index(line[0])]
        lines.append(line)
    return lines + [f".ends u8_{pin}", f"Xu8_{pin} 0 src{site} u8_{pin}"]


def channels(
    models, geometry, mode, corner="typ", clock_ohm=None, window_ps=0, d31_high=False
):
    # Load the hash-pinned line primitives already used by reset_channel.
    for name, digest in reset.HELPERS.items():
        path = models / "helpers" / (name + ".py")
        if reset.sha(path) != digest:
            raise ValueError(f"Changed helper {name}")
        spec = importlib.util.spec_from_file_location(name, path)
        module = sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    channel = sys.modules["channel"]
    g = json.loads(geometry.read_text())
    if (g["motherboard_sha256"], g["cob_sha256"]) != (
        reset.sha(reset.MB),
        reset.sha(reset.COB),
    ):
        raise ValueError("Input graphs are stale")
    lines = []
    for site in (1, 2, 44):
        path = g["paths"][str(site)]
        # reset.downstream uses three legacy lookup keys. Map the three
        # actual pre-resistor, post-resistor and carrier graphs explicitly.
        graphs = dict(
            zip(
                ("Net-(U8-Y6)", "MOD_reset_n", "/rst_n"),
                [g["graphs"][n] for n in path["nets"]],
                strict=True,
            )
        )
        r = clock_ohm if site == 1 and clock_ohm else path["series"]
        raw = reset.downstream(channel, {"graphs": graphs}, "fast", r)
        raw = raw[: next(i for i, x in enumerate(raw) if x.startswith("Rbond "))]
        if sum(x.startswith(("Rpull ", "Rpost_pull ")) for x in raw) != 1:
            raise ValueError("Expected a single fitted 10k pulldown")
        lines.append(f".subckt route{site} src cg land")
        for s in sections(raw):
            if s.lower().startswith(("cocob", "ccob")):
                s = s.replace(" 0 ", " cg ")
            lines.append(s)
        cg = 42 if site == 44 else 5
        lines.extend(
            [
                f".ends route{site}",
                f"Xline{site} src{site} cobU102_{cg} finger{site} route{site}",
            ]
        )
        if site == 44:
            # TI LVC245A_IO_33 local slope at the active rail, including PW B8 package.
            lines.extend(
                [
                    *(
                        ["Vhi hd 0 3.3", "Rdriver hd b8 12.495"]
                        if d31_high
                        else ["Rdriver 0 b8 11.12"]
                    ),
                    "Cdriver b8 0 3.68p",
                    "Rpin b8 pin 0.058",
                    "Lpin pin src44 3.553n",
                    "Cpin src44 0 0.437p",
                ]
            )
        else:
            lines.extend(
                u8(
                    models,
                    site,
                    ("low" if mode == "assert" else "clock") if site == 1 else mode,
                    corner,
                    window_ps,
                )
            )
    return lines
