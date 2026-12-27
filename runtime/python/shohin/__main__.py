# SPDX-License-Identifier: Apache-2.0
"""Command-line interface to Shohin inference, benchmarks and diagnostics."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

from . import __version__, bench, device


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)


def parser():
    p = Parser(prog="shohin", description="Run models and benchmark Shohin.")
    p.add_argument("-V", "--version", action="version", version="shohin " + __version__)
    p.add_argument("--json", action="store_true", dest="machine", help="write one JSON object")
    sub = p.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run a model package")
    run.add_argument("model", type=Path)
    run.add_argument("input", type=Path, nargs="?", help="WAV file if required by the model")
    run.add_argument("--warmup", type=int, default=0, help="untimed iterations")
    run.add_argument("--repeat", type=int, default=1, help="timed iterations (report median)")
    run.add_argument("--profile", action="store_true", help="show per-projection performance")
    run.add_argument("--capture", type=Path, help="record one untimed execution for Accord")
    ev = sub.add_parser("eval", help="Compare models on labeled WAVs")
    ev.add_argument("models", nargs="+", type=Path, metavar="MODEL")
    ev.add_argument("--dataset", type=Path, required=True, help="CSV with id,wav,label")
    ev.add_argument("--limit", type=int)
    ev.add_argument("--output", type=Path, help="new JSON report including per-clip decisions")
    bench.add_commands(sub)
    inspect = sub.add_parser("inspect", help="Inspect a package and its hardware mapping")
    inspect.add_argument("model", type=Path)
    inspect.add_argument("--input", type=Path, help="resolve the encoder length from this WAV")
    inspect.add_argument("--layers", action="store_true", help="show individual projections")
    info = sub.add_parser("info", help="Show compiled backends without opening a device")
    diagnose = sub.add_parser("diagnose", help="Test memory and arithmetic (overwrites SRAM)",
                              description="The chip backend resets Shohin and overwrites all four SRAM banks.")
    diagnose.add_argument("--backend", choices=device.NATIVE, default="ref", help="default ref")
    diagnose.add_argument("--paired", action="store_true", help="exercise paired rows and tails")
    diagnose.add_argument("--march", action="store_true", help="include March C- memory tests")
    diagnose.add_argument("--repeat", type=int, default=1, help="arithmetic iterations")
    diagnose.add_argument("--dwell-ms", type=int, default=0, help="retention delay in milliseconds")
    for cmd in (run, ev, inspect):
        cmd.add_argument("--backend", choices=("onnx", *device.NATIVE),
                         default=None if cmd is inspect else "onnx",
                         help="model execution, default onnx (inspect auto-detects split exports)")
    for cmd in (run, ev, inspect, info, diagnose):
        cmd.add_argument("--json", action="store_true", help="write one JSON object")
        if cmd is not inspect:
            cmd.add_argument("--board", help="SSH destination, all paths on that host")
    return p


def remote(board, argv):
    # Only explicitly staged files. Do not interpolate remote arguments into shell code.
    if not board or board.startswith("-") or any(c.isspace() for c in board):
        raise ValueError("Expected an SSH host or user@host")
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    if identity := os.environ.get("SHOHIN_SSH_IDENTITY"):
        ssh.extend(["-o", "IdentitiesOnly=yes", "-i", identity])
    args = iter(argv)
    rest = []
    for arg in args:
        if arg == "--":
            rest.extend([arg, *args])
            break
        if arg == "--board":
            next(args)
        elif not arg.startswith("--board="):
            rest.append(arg)
    exe = Path(os.environ.get("SHOHIN_REMOTE_DIR", "/opt/shohin")) / "cli/shohin"
    return subprocess.call([*ssh, "--", board, shlex.join(["env", "-u", "BOARD", str(exe), *rest])])


def execute(a):
    if a.command == "info":
        compiled = device.backends()
        return dict(shohin=__version__, backend_support=["onnx", *compiled],
                    native_build=str(device.binary("shohin_project").parent) if compiled else None,
                    board_probed=False)
    if a.command == "bench":
        return bench.run(a)
    from .model import Model, evaluate
    if a.command == "eval":
        return evaluate(a.models, a.dataset, backend=a.backend, limit=a.limit, output=a.output)
    if a.backend is None:
        a.backend = "ref" if (a.model / "host.onnx").is_file() else "onnx"
    model = Model.load(a.model, backend=a.backend)
    if a.command == "run":
        run = model.run(a.input, repeat=a.repeat, warmup=a.warmup, profile=a.profile, capture=a.capture)
        result = {k: v for k, v in vars(run).items() if v is not None or k in ("action", "gate_probability")}
        result["wire_bytes"] = run.wire_bytes
        if run.cycles is not None:
            result["rtl_cycles"] = result.pop("cycles")
            result["device_ms_at_25mhz"] = run.cycles / 25_000
        return result
    result = model.inspect(a.input, layers=a.layers)
    result["backend_built"] = a.backend == "onnx" or a.backend in device.backends()
    return result


def display(command, r):
    if command == "bench":
        bench.display(r)
    elif command == "eval":
        def frac(n, d):
            return f"{n}/{d} ({n/d:.1%})" if d else "—"
        print(f"{'Model':24} {'Correct':18} {'Wrong':7} {'Rejected':10} False triggers")
        for s in r["summary"]:
            print(f"{Path(s['model']).name:24} {frac(s['correct'], s['known']):18} "
                  f"{s['wrong']:<7} {s['rejected']:<10} {frac(s['false_triggers'], s['unrelated'])}")
    elif command == "info":
        print("Shohin", r["shohin"])
        print("Configured backends  ", ", ".join(r["backend_support"]))
        print("Native build         ", r["native_build"] or "missing (build in build/runtime or set SHOHIN_BIN)")
        print("Hardware status has not been probed.")
    elif command == "inspect":
        source = "WAV, 16 kHz mono, first 3 s" if r["inputs"] else "no external input"
        print(f"{r['model']} · {r['architecture']} · {source}")
        print("Classes     ", ", ".join(r["intents"]))
        print(f"{r['backend']} · {r['selected_projections']} of {r['native_projections']} projections offloaded")
        if not r["backend_built"]:
            print("Requested backend is absent from this build.")
        if "estimated_tiles" in r:
            print(f"CPU plan    {r['estimated_tiles']:,} tiles · {r['estimated_wire_bytes']:,} B on wire")
        if "activation" in r:
            print(f"{r['weights']} · {r['activation']}")
        if "frames" in r:
            print(f"{r['frames']} frames · {r['products']:,} products + {r['padded_products']:,} padding")
        for layer in r.get("layers", []):
            rows = f"{layer['m']} rows · " if "m" in layer else ""
            print(f"  {layer['name']}  {rows}{layer['k']} → {layer['n']}  (K padded to {layer['padded_k']})")
    else:
        print(f"{r['model']} · {r['backend']} · {r['action'] or 'no action'}")
        print(f"Top intent  {r['top_intent']} ({r['confidence']:.1%})")
        if r["gate_probability"] is not None:
            print(f"Gate        {r['gate_probability']:.1%}")
        if "capture" in r:
            print("Recorded for Accord:", r["capture"])
            return
        print(f"Median wall {r['median_ms']:.3f} ms over {r['repeat']} run(s)")
        if r["projections"]:
            print(f"{r['projections']} projections · {r['tiles']:,} tiles · "
                  f"sent {r['sent']:,} B · received {r['received']:,} B")
        if "rtl_cycles" in r:
            print(f"RTL {r['rtl_cycles']:,} cycles · {r['device_ms_at_25mhz']:.3f} ms at 25 MHz (device only)")
        if p := r.get("profile"):
            print(f"Frontend {p['frontend_ms']:.3f} ms · host graph {p['host_graph_ms']:.3f} ms")
            if p["projections"]:
                print(f"Host buffers {p['host_tensor_bytes']:,} B · retained raw projection results only")
            for c in p["projections"]:
                print(f"  {c['name']}  {c['m']}×{c['k']}×{c['n']}  "
                      f"{c['wall_ms']:.3f} ms wall  {c['sent']+c['received']:,} B"
                      + (f"  {c['cycles']:,} cycles" if c['cycles'] is not None else ""))


def main(argv):
    a = parser().parse_args(argv)
    # Conflicting targets could reset the wrong device. Check before opening SSH or MMIO.
    options = argv[:argv.index("--")] if "--" in argv else argv
    for flag in ("--backend", "--board"):
        if sum(arg.partition("=")[0] == flag for arg in options) > 1:
            raise ValueError(f"Specify {flag} only once")
    board = getattr(a, "board", None)
    if board is None and a.command != "inspect" and getattr(a, "backend", None) == "chip":
        board = os.environ.get("BOARD")
    if board is not None:
        return remote(board, argv)
    if getattr(a, "batch", None) is not None:
        bench.run_batch(a)
        return 0
    machine = a.machine or getattr(a, "json", False)
    if a.command == "diagnose":
        cmd = [*device.worker("shohin-diagnose", a.backend), "--backend", a.backend,
               "--repeat", str(a.repeat), "--dwell-ms", str(a.dwell_ms)]
        if a.paired:
            cmd.append("--paired")
        if a.march:
            cmd.append("--march")
        if machine:
            cmd.append("--json")
        return subprocess.call(cmd)
    result = execute(a)
    if machine:
        print(json.dumps(result, allow_nan=False))
    else:
        display(a.command, result)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as exc:
        sys.exit(f"shohin: {exc}")
