"""Check lumped Q test loads against OpenRCX SPEF wire totals and Liberty pin loads."""

import argparse
import hashlib
import json
import re
from pathlib import Path


def pin_caps(models):
    caps = {}
    for lib in models:
        raw = lib.read_text()
        assert 'capacitive_load_unit(1.0,"pf")' in re.sub(r"[\s\\]+", "", raw)
        for cell in raw.split("\n  cell (")[1:]:
            name = cell.partition(")")[0]
            for pin in cell.split("\n    pin (")[1:]:
                fields = pin.split("\n    }")[0]
                values = re.findall(r"\b(?:rise_|fall_)?capacitance\s*:\s*([.\de+-]+)\s*;", fields)
                if values:
                    key = (name, pin.partition(")")[0])
                    caps[key] = max(caps.get(key, 0), *map(float, values))
    return caps


def loads(spef, caps):
    text = spef.read_text()
    assert "*C_UNIT 1 PF" in text and '"PIN_CAP NONE"' in text
    names = dict(re.findall(r"^(\*\d+) (\S+\.mem)$", text, re.MULTILINE))
    result = {}
    for net in text.split("\n*D_NET ")[1:]:
        if " O *D gf180mcu_ocd_ip_sram__sram1024x8m8wm1" not in net:
            continue
        header, body = net.split("\n*CONN\n")
        net_id, wire = header.split()
        device_pins = body.partition("\n*CAP")[0].splitlines()
        driver, sinks = [], []
        for row in device_pins:
            mark, connection, direction, tag, model = row.split()
            assert mark == "*I" and tag == "*D"
            instance, pin = connection.split(":")
            if direction == "O":
                assert re.fullmatch(r"Q\[[0-7]\]", pin)
                driver.append(names[instance].replace("\\", "") + "/" + pin)
            else:
                assert direction == "I"
                sinks.append(caps[model, pin])
        assert len(driver) == 1 and sinks and driver[0] not in result
        result[driver[0]] = {
            "net": net_id,
            "wire_pf": float(wire),
            "fanout": len(sinks),
            "pins_pf": sum(sinks),
            "total_pf": float(wire) + sum(sinks),
        }
    assert len(result) == 128
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", required=True, type=Path)
    ap.add_argument("--spef", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--load-pf", type=float, default=0.4)
    a = ap.parse_args()
    libs = sorted(a.models.glob("gf180mcu_as_sc_mcu7t3v3__*.lib"))
    assert len(libs) == 3
    nets = loads(a.spef, pin_caps(libs))
    values = sorted(row["total_pf"] for row in nets.values())
    worst = max(nets, key=lambda name: nets[name]["total_pf"])
    a.out.mkdir(parents=True, exist_ok=True)
    report = {
        "worst": worst,
        "min_pf": values[0],
        "max_pf": values[-1],
        "n_over_100f": sum(v > 0.1 for v in values),
        "comparison_pf": a.load_pf,
        "covered": values[-1] <= a.load_pf,
        "outputs": nets,
        "sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [a.spef, *libs]},
    }
    (a.out / "loads.json").write_text(json.dumps(report, indent=2) + "\n")
    print(worst, nets[worst], report["n_over_100f"], "above 100 fF")
    if not report["covered"]:
        raise SystemExit("Selected lumped load below extracted estimate")
