"""Compare the gated RTL, mapped logic and routed Rev 3 netlists at every state boundary.

Yosys lowers the live RTL to generic gates. ABC proves equality for arbitrary
register state and arbitrary outputs from matching SRAM and pad instances.
Matching D, clock and edge polarity makes the relation inductive from equal
state. Neither the macro internals nor analog timing are part of this check.
"""

import argparse
import hashlib
import json
import random
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
FLOW = ROOT / "hardware/targets/gf180-asic/profile2-fp32"
SC = "gf180mcu_as_sc_mcu7t3v3__"
FF = {"$_DFF_P_": "+", "$_DFF_N_": "-", SC + "dfxtp_2": "+", SC + "dfxtn_2": "-"}
SRAM = "gf180mcu_ocd_ip_sram__sram1024x8m8wm1"
RAILS = {"VDD": "VDD", "VSS": "VSS", "VNW": "VDD", "VPW": "VSS", "DVDD": "DVDD", "DVSS": "DVSS"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def yosys(work, name, script):
    (work / f"{name}.ys").write_text(script + "\n")
    with (work / f"{name}.log").open("w") as log:
        subprocess.run(["yosys", "-Q", f"{name}.ys"], cwd=work, stdout=log, check=True)


def module(work, name):
    return json.loads((work / f"{name}.json").read_text())["modules"]["chip_top"]


def net_names(m):
    return {b: (n, i) for n, v in m["netnames"].items() for i, b in enumerate(v["bits"])}


def check_return_stagger(m):
    """Trace the six private delay chains back from the package pins, ignoring ordinary repeaters."""
    pads, buffers, delays = {}, {}, set()
    pins = Counter()
    for name, c in m["cells"].items():
        t, p = c["type"], c["connections"]
        if t == SC + "diode_2":  # Antenna diodes have no logic fanout.
            continue
        pins.update(b for bits in p.values() for b in bits)
        if t == "gf180mcu_ocd_io__bi_24t":
            pads[p["PAD"][0]] = p["A"][0]
        elif t.startswith((SC + "buff_", SC + "dlybuff_")):
            buffers[p["Y"][0]] = (name, p["A"][0])
            if t.startswith(SC + "dlybuff_"):
                require(t == SC + "dlybuff_4", f"Unexpected delay cell {name}: {t}")
                delays.add(name)

    chains, seen = {}, set()
    for pad, stages in {32: 6, 35: 1, 36: 6, 37: 7, 38: 7, 39: 1}.items():
        net = pads[m["ports"]["bidir_PAD"]["bits"][pad]]
        depth = 0
        while depth < stages:
            require(net in buffers, f"PAD {pad}: missing delay stage {depth + 1} from pad")
            require(pins[net] == 2, f"PAD {pad}: shared delay path")
            name, net = buffers[net]
            require(name not in seen, f"PAD {pad}: loop or reused cell {name}")
            seen.add(name)
            depth += name in delays
        chains[str(pad)] = depth
    require(delays <= seen, f"Delay cells outside return chains: {sorted(delays - seen)}")
    return chains


def check_power(route, powered):
    """Also require the same named nets on every signal pin of the powered export."""
    a, b = net_names(route), net_names(powered)
    require(route["cells"].keys() == powered["cells"].keys(), "Powered instance set changed")
    rails = {p: powered["ports"][p]["bits"] for p in set(RAILS.values())}
    require(len({tuple(v) for v in rails.values()}) == 4, "Shorted supply ports")
    for name, c in route["cells"].items():
        t = c["type"]
        p = powered["cells"][name]
        pins = p["connections"]
        supply = {"VDD", "VSS"}
        if t.startswith(SC) and t != SC + "tap_2":
            supply |= {"VNW", "VPW"}
        elif t.startswith("gf180mcu_ocd_io__"):
            supply |= {"DVDD", "DVSS"}
        elif t.startswith("gf180mcu_ws_ip__"):
            supply = set()
        require(t == p["type"] and pins.keys() == c["connections"].keys() | supply, name)
        for pin in supply:
            require(pins[pin] == rails[RAILS[pin]], f"Wrong rail on {name}/{pin}")
        for pin, bits in c["connections"].items():
            require([a[x] for x in bits] == [b[x] for x in pins[pin]], f"Changed {name}/{pin}")
    return len(route["cells"])


def registers(m, reference=None):
    aliases = defaultdict(set)
    for name, w in m["netnames"].items():
        if not w["hide_name"]:
            for b in w["bits"]:
                aliases[b].add(name)
    matched, unknown = {}, []
    for name, cell in m["cells"].items():
        if cell["type"] not in FF:
            continue
        (q,) = cell["connections"]["Q"]
        candidates = aliases[q] if reference is None else aliases[q] & reference
        if len(candidates) == 1:
            matched[name] = next(iter(candidates))
        else:
            unknown.append(name)
    # Propose a bijection for anonymous ROM/FIFO registers and optimized aliases.
    # Signatures refine this guess. Only the subsequent proof can accept it.
    remaining = sorted((reference or set()) - set(matched.values()))
    require(len(unknown) == len(remaining), "Incomplete register match")
    matched.update(zip(unknown, remaining))
    require(len(matched) == len(set(matched.values())) == 6296, "Unexpected pipeline state count")
    return matched, remaining


def boundary(work, name, m, regs, lib):
    inputs, outputs, interface, gates = {}, {}, {}, {}
    pads = {b: (port, i) for port, p in m["ports"].items() for i, b in enumerate(p["bits"])}
    for inst, cell in m["cells"].items():
        t, p = cell["type"], cell["connections"]
        if t in FF:
            q = regs[inst]
            clock = "C" if t.startswith("$") else "CLK"
            require(
                p.keys() == {"D", clock, "Q"} and all(len(bits) == 1 for bits in p.values()),
                f"Unexpected FF pins on {inst}",
            )
            interface[q] = FF[t]
            inputs["Q_" + q] = p["Q"]
            outputs["D_" + q], outputs["C_" + q] = p["D"], p[clock]
        elif re.fullmatch(
            r"gf180mcu_(as_sc_mcu7t3v3__(fill(cap)?_\d+|tap_2|diode_2)|ocd_io__(fill\d+|fillnc|cor))", t
        ):
            continue
        elif t == SRAM or t.startswith(("gf180mcu_ocd_io__", "gf180mcu_ws_ip__")):
            interface[inst] = t
            for pin, v in p.items():
                key = inst + "/" + pin
                if pin in ("PAD", "ASIG5V"):
                    (terminal,) = v
                    interface[key] = pads[terminal]
                elif pin in ("Q", "Y"):
                    inputs[key] = v
                else:
                    outputs[key] = v
        else:
            gates[inst] = cell
    require(list(interface.values()).count(SRAM) == 16, "Missing SRAMs")
    bits = [b for v in inputs.values() for b in v]
    require(len(set(bits)) == len(bits) and all(isinstance(b, int) for b in bits), "Aliased inputs")
    ports, labels = {}, {}
    for direction, nets in [("input", inputs), ("output", outputs)]:
        for i, (key, v) in enumerate(sorted(nets.items())):
            port = f"{direction[0]}{i:05d}"
            ports[port] = {"direction": direction, "bits": v}
            labels[port] = (key, len(v))
    wires = {k: {"hide_name": 0, "bits": v["bits"], "attributes": {}} for k, v in ports.items()}
    design = {"ports": ports, "cells": gates, "attributes": {}, "netnames": wires}
    (work / f"{name}.cut.json").write_text(json.dumps({"modules": {"checktop": design}}))
    # Same don't-care policy as SYNTH_TIE_UNDEFINED=low. No state is initialized.
    yosys(
        work,
        name + "-logic",
        f"""read_liberty -ignore_miss_func {lib}
read_json {name}.cut.json
hierarchy -check -top checktop
flatten
check -assert
setundef -zero
opt_clean
techmap
opt
aigmap
clean
check -assert
write_aiger -symbols {name}.aig
write_aiger -ascii -symbols {name}.aag""",
    )
    return interface, labels


def signatures(work, name, labels, hidden):
    """Find candidate matches by evaluating the generic AND/inverter graph on 512 vectors."""
    rng = random.Random(1783)
    mask = (1 << 512) - 1
    values = [0, mask]
    with (work / f"{name}.aag").open() as f:
        _, ni, nl, no, na = map(int, f.readline().split()[1:])
        require(nl == 0, "Uncut sequential logic")
        ins = [int(f.readline()) for _ in range(ni)]
        outs = [int(f.readline()) for _ in range(no)]
        gates = [tuple(map(int, f.readline().split())) for _ in range(na)]
        symbols = dict(line.strip().split(" ", 1) for line in f if re.match(r"^[io]\d+ ", line))
    for i, lit in enumerate(ins):
        require(lit == len(values), "Out-of-order AIG input")
        bit = rng.getrandbits(512)
        if symbols[f"i{i}"] in hidden:
            bit = 0
        values.extend((bit, bit ^ mask))
    for y, a, b in gates:
        require(y == len(values), "Out-of-order AIG gate")
        bit = values[a] & values[b]
        values.extend((bit, bit ^ mask))
    return {
        labels[symbols[f"o{i}"]][0][2:]: values[lit]
        for i, lit in enumerate(outs)
        if symbols[f"o{i}"] in labels and labels[symbols[f"o{i}"]][0].startswith("D_")
    }


def prove(work, left, right):
    cmd = f"cec -T 180 {left}.aig {right}.aig"
    log = work / f"{left}-vs-{right}.log"
    with log.open("w") as f:
        subprocess.run(
            ["yosys-abc", "-c", cmd], cwd=work, stdout=f, stderr=subprocess.STDOUT, check=True, timeout=240
        )
    result = log.read_text()
    require(
        re.search(r"^Networks are equivalent( after structural hashing)?\.", result, re.MULTILINE),
        f"Equivalence failed or inconclusive. See {work.parent / log.name}",
    )
    print(left, right, result.splitlines()[-1], flush=True)


def run(work, build, layout, synth):
    # A full implementation puts its own synthesis under route/. Keep
    # supporting the dedicated synthesis run used by the earlier local ECO.
    step = synth / "route/06-yosys-synthesis"
    if not step.is_dir():
        step = synth / "synth/06-yosys-synthesis"
    cfg = json.loads((step / "config.json").read_text())
    hashes = json.loads((build / "rtl-sha256.json").read_text())
    files = json.loads((FLOW / "sources.json").read_text())
    for key, path in files.items():
        require(sha(ROOT / path) == hashes[path] == sha(synth / "sources" / key), f"Stale RTL {key}")
    defs = cfg["VERILOG_DEFINES"]
    require("FP32_PHASE_GATES" in defs and cfg["SYNTH_TIE_UNDEFINED"] == "low", "Wrong synthesis profile")
    models = json.loads((step / "extra.json").read_text())["blackbox_models"]
    lib = Path(models[0])
    require(sha(lib) == sha(build / "models" / lib.name), "Changed standard-cell library")
    setup = [
        f"read_liberty -lib -ignore_miss_func {p}" if p.endswith(".lib") else f"read_verilog -lib {p}"
        for p in models[1:]
    ]
    # Prove the physical delay chains transparent against the original zero-delay byte path.
    flags = " ".join("-D" + d for d in [*defs, "PAD_gf180mcu_ocd_io"] if d != "ASIC_RETURN_STAGGER")
    sources = " ".join(str(ROOT / p) for p in files.values() if p.endswith(".sv"))
    yosys(
        work,
        "rtl",
        "\n".join(
            setup
            + [
                f"read_verilog -sv -defer {flags} {sources}",
                "synth -top chip_top -flatten -booth -arith_tree",
                "dffunmap",
                "techmap",
                "opt_clean",
                "splitnets",
                "write_json rtl.json",
            ]
        ),
    )
    paths = {
        "synth": step / "chip_top.nl.v",
        "route": layout / "chip_top.nl.v",
        "powered": layout / "chip_top.pnl.v",
    }
    for name, path in paths.items():
        yosys(work, name, f"read_verilog {path}\nwrite_json {name}.json")
    routed = module(work, "route")
    count = check_power(routed, module(work, "powered"))
    mapped = module(work, "synth")
    stagger = {}
    if "ASIC_RETURN_STAGGER" in defs:
        stagger = {"synth": check_return_stagger(mapped), "route": check_return_stagger(routed)}
    regs, _ = registers(mapped)
    reference = set(regs.values())
    interface, labels = boundary(work, "synth", mapped, regs, lib)
    (work.parent / "ports.json").write_text(json.dumps(labels, indent=2) + "\n")
    # Physical repairs may rename Q nets. Match the complete set of typed FF
    # instances instead. Cut at each actual Q pin, keeping all repair logic in
    # the proof of D, CLK and every macro input for arbitrary independent Qs.
    mapped_ffs = {inst: mapped["cells"][inst]["type"] for inst in regs}
    routed_ffs = {inst: c["type"] for inst, c in routed["cells"].items() if c["type"] in FF}
    require(routed_ffs == mapped_ffs, "Routed FF instances or types changed")
    require(boundary(work, "route", routed, regs, lib) == (interface, labels), "Routed interface changed")
    prove(work, "synth", "route")
    rtl = module(work, "rtl")
    state, unknown = registers(rtl, reference)
    require(boundary(work, "rtl", rtl, state, lib) == (interface, labels), "RTL interface changed")
    if unknown:
        unmatched_q = {"Q_" + n for n in unknown}
        hidden = {port for port, (key, _) in labels.items() if key in unmatched_q}
        a, b = [signatures(work, n, labels, hidden) for n in ("rtl", "synth")]
        match = {b[q]: q for q in unknown}
        require(len(match) == len(unknown), "Ambiguous register signatures")
        rename = {q: match[a[q]] for q in unknown}
        require(set(rename.values()) == set(unknown), "Inconsistent register mapping")
        state = {inst: rename.get(q, q) for inst, q in state.items()}
        require(boundary(work, "rtl", rtl, state, lib) == (interface, labels), "Matched interface changed")
    # Reopen all anonymous Q inputs for the actual proof. No sample vectors are constraints.
    prove(work, "rtl", "synth")
    widths = [sum(size for port, (_, size) in labels.items() if port.startswith(prefix)) for prefix in "io"]
    for stage in ("rtl", "synth", "route"):
        with (work / f"{stage}.aig").open("rb") as f:
            _, inputs, latches, outputs, _ = map(int, f.readline().split()[1:])
        require(latches == 0 and [inputs, outputs] == widths, f"Incomplete proof boundary for {stage}")
    return {
        "status": "PASS",
        "rtl_sha256": hashes,
        "sha256": {n: sha(p) for n, p in paths.items()},
        "library": sha(lib),
        "registers": len(regs),
        "signature_matches": len(unknown),
        "powered_instances": count,
        "return_stagger": stagger,
        "sram_macros": 16,
        "free_inputs": widths[0],
        "boundary_bits": widths[1],
        "scope": "Generic RTL vs synthesis vs route, arbitrary equal state and macro outputs. Powered pin connectivity checked separately.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--layout", type=Path, required=True)
    parser.add_argument("--synth", type=Path, help="Default to the warm-reset resynthesis or the build itself")
    parser.add_argument("--out", type=Path, default=ROOT / "build/verification/phase1/equivalence")
    args = parser.parse_args()
    synth = args.synth or args.build / "qualification/from-rtl"
    if not args.synth and not synth.exists():
        synth = args.build
    args.out.mkdir(parents=True, exist_ok=True)
    report = args.out / "summary.json"
    report.unlink(missing_ok=True)
    with TemporaryDirectory(dir=args.out) as tmp:
        work = Path(tmp).resolve()
        try:
            result = run(work, args.build.resolve(), args.layout.resolve(), synth.resolve())
        finally:
            for path in work.glob("*.log"):
                path.replace(args.out / path.name)
    report.write_text(json.dumps(result, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    main()
