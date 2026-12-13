"""Proposed board feed shared by package transients and independent replay."""

import re
from contextlib import contextmanager
from unittest.mock import patch

# 3.36 V ±0.5% plus a separate 10 mV source excursion, upstream of the coil.
VOLTAGE = {"short-low": 3.33320, "short-high": 3.38680}
SHORT = "short-bypass"
# Switch mΩ, loop nH, effective capacitance nF, series mΩ, series nH.
PARTS = (45, 1, 47, 20, 0.5)


def bypass(net, cap, resistance, inductance):
    assert "mbC201_2" in net.names and "upost" in net.names
    net.branch(net.g, "upost", "xr", 1000 / resistance)
    i = net.series("bypass", "xr", "xc")
    net.c[i, i] = inductance * 1e-9
    net.branch(net.c, "xc", "mbC201_2", cap * 1e-9)


@contextmanager
def feed(name):
    """Keep archived calibration immutable. Override only this run."""
    if name != SHORT:
        yield
        return
    import source_ac

    class Short(source_ac.Feed):
        def source(self, *args):
            super().source(*args)
            bypass(self, *PARTS[2:])
            return self

    args = (*PARTS[:2], *source_ac.cases["stress"][2:])
    with (
        patch.dict(source_ac.cases, {SHORT: args}),
        patch.object(source_ac, "Feed", Short),
    ):
        yield


def deck(text, dc):
    r, l, c, esr, esl = PARTS
    assert f"Lupfeed kpreU12_5 upin {l}n" in text
    line = f"Rupfeed upin mbU12_6 {r}m"
    assert text.count(line) == 1 and text.count("Vsource buckavg 0 ") == 1
    return text.replace(
        line,
        "\n".join(
            (
                line,
                f"Rpost mbU12_6 xr {esr}m",
                f"Lpost xr xc {esl}n",
                f"Cpost xc mbC201_2 {c}n",
                f".nodeset v(xr)={dc} v(xc)={dc}",
            )
        ),
    )


def check_dc(d, op, name):
    if name == SHORT and op:
        text = (
            (d / "log")
            .read_text()
            .split("Initial Transient Solution")[1]
            .split("Reference value")[0]
        )
        nodes = {
            name: float(v)
            for name, v in re.findall(r"(?m)^(mbu12_6|xr|xc)[ \t]+([-+\de.]+)$", text)
        }
        assert len(nodes) == 3
        mismatch = 1e3 * (max(nodes.values()) - min(nodes.values()))
        op["dc_mismatch_mV"]["post"] = mismatch
        # A transient-assisted operating point can leave the capacitors
        # charging even when the six-digit voltage printout looks flat.
        branch = {
            pin: float(current)
            for pin, current in re.findall(
                r"(?m)^(lupc201|lupc202|lpost)#branch[ \t]+([-+\de.]+)$", text
            )
        }
        assert len(branch) == 3
        op["capacitor_current_A"] = branch
        op["pass_dc"] &= mismatch < 0.02 and max(map(abs, branch.values())) < 1e-7
    return op


def source_start(text, dc, seed=None):
    """Ramp supplies without pinning charge on either side of the blocking ESL."""
    text, n = re.subn(r"(?m)^\.nodeset v\((?:upC201c|xr)\)=.*\n", "", text)
    assert n == 2 and text.count(".options klu ") == 1
    # Hints only. Restrict them to the six grid terminals and 20 supply
    # and corner cells shared across layouts. Never copy signal states.
    hints = {
        f"pg{side}{i}": value for side, value in (("v", dc), ("g", 0)) for i in range(3)
    }
    for cell in re.findall(r"(?m)^X((?:cl|corner)\d+) ", text):
        pins = ["n4", "n6", "n7", "n8", "xr1.11", "xr1.21"]
        if cell.startswith("corner"):
            pins += ["n25", "n27", "n28", "n29", "xr2.11", "xr2.21"]
        for pin in pins:
            hints[f"x{cell}.{pin}"] = 0 if pin in ("n4", "n7", "n25", "n28") else dc
    assert len(hints) == 150
    if seed:
        old = (
            seed.read_text()
            .split("Initial Transient Solution")[1]
            .split("Reference value")[0]
        )
        v = {
            k: float(x) for k, x in re.findall(r"(?m)^([\w._]+)[ \t]+([-+\d.e]+)$", old)
        }
        hints = {k: v[k] * dc / v["buckavg"] for k in hints}
    nodes = "".join(f".nodeset v({k})={value:.9g}\n" for k, value in hints.items())
    return text.replace(".options klu ", nodes + ".options klu noopiter gminsteps=0 ")
