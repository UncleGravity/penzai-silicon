"""Instantiate LVS-matched receiver PEX at the actual three pad sites."""

import json
import re


def inputs(models, loads):
    lines = []
    receipt = json.loads((models / "flat-pads.json").read_text())
    for site, cell in ((1, "in_s"), (2, "in_c"), (44, "bi_24t")):
        name = "gf180mcu_ocd_io__" + cell
        if receipt[name]["lvs"] != "unique":
            raise ValueError("Missing pad LVS")
        data = (models / (cell + ".spice")).read_text().replace("#", "_int")

        # Use the same high-bias linearization as the archived output PEX.
        def plate(m):
            area = float(m[2]) * float(m[3]) * 1e-12
            return f"Cmos_{m[1]} DVDD DVSS 'cap_nmos_06v0_corner*{area * 0.002177}'"

        data, nc = re.subn(
            r"(?m)^X(\w+) DVDD DVSS cap_nmos_06v0 c_width=([.\d]+)u c_length=([.\d]+)u$",
            plate,
            data,
        )
        if nc != 12:
            raise ValueError("Unexpected bias capacitor geometry")
        # Split out the two explicit diodes for a branch current probe. This
        # excludes the MOS body junctions and includes displacement current.
        data, nd = re.subn(
            r"(?m)^(D\d+) DVSS (\S+) diode_nd2ps_06v0 ",
            r"\1 vlow \2 diode_nd2ps_06v0 ",
            data,
        )
        if nd != 2 or data.count(".ends") != 1:
            raise ValueError("Unexpected input clamp topology")
        data = data.replace(name, name + "_probe").replace(
            ".ends", "Vlow DVSS vlow 0\n.ends"
        )
        lines.append(data)
        ports = f"vp{site} vn{site} p{site} gcore gcore y{site} vcore gcore"
        if site == 44:
            ports = "gcore gcore vp44 vn44 vcore gcore p44 gcore gcore gcore vcore gcore y44"
        lines += [
            f"Xin{site} {ports} {name}_probe",
            f"Cy{site} y{site} gcore {loads[str(site)]}p",
        ]
    return lines


def devices(models, lines):
    """Keep the archived output package census, adding every instantiated input FET."""
    fets = json.loads((models / "fets.json").read_text())
    caps = json.loads((models / "caps.json").read_text())
    for data, inst in zip(lines[::3], lines[1::3], strict=True):
        scope = inst.split()[0].lower()
        actual = inst.lower().split()[1:-1]
        formal = next(
            s for s in data.lower().splitlines() if s.startswith(".subckt ")
        ).split()[2:]
        ports = dict(zip(formal, actual, strict=True))

        def node(s, ports=ports, scope=scope):
            return ports.get(s, scope + "." + s)

        for s in data.lower().splitlines():
            t = s.split()
            if s.startswith("cmos_"):
                caps[scope + "." + t[0]] = [node(n) for n in t[1:3]]
            if s.startswith("x") and t[5].startswith(("pfet_", "nfet_")):
                fets.append([scope + "." + t[0], t[5], *(node(n) for n in t[1:5])])
    if len(caps) != 216 or len(fets) != 4718:
        raise ValueError("Unexpected device coverage")
    return fets, caps
