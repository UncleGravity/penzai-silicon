# SPDX-License-Identifier: Apache-2.0
"""Check whole-tensor storage and completion, then submit the data flow to Lean."""
from dataclasses import dataclass
from math import prod
from pathlib import Path

import numpy as np

from .report import run


@dataclass(frozen=True)
class Node:
    op: str
    args: tuple[str, ...]
    shape: tuple[int, ...]
    dtype: str

    @property
    def size(self):
        return prod(self.shape) * np.dtype(self.dtype).itemsize


@dataclass(frozen=True)
class Step:
    name: str
    op: str
    args: tuple[str, ...] = ()
    offset: int = 0


def place(spec, steps, *, reuse):
    """Two proposed host layouts. Keep all operands alive through their last read."""
    last = {arg: i for i, step in enumerate(steps) for arg in step.args}
    launches = {s.name: s.args for s in steps if s.op != "wait"}
    for i, step in enumerate(steps):
        if step.op == "wait":
            for arg in launches[step.name]:
                last[arg] = max(i, last[arg])
    slots = []
    plan = []
    for i, step in enumerate(steps):
        if step.op == "wait":
            plan.append(step)
            continue
        size = spec[step.name].size
        pos = 0
        for start, end, name in sorted(slots):
            if reuse and last.get(name, len(steps)) < i:
                continue
            if pos + size <= start:
                break
            pos = max(pos, (end + 3) // 4 * 4)
        slots.append((pos, pos + size, step.name))
        plan.append(Step(step.name, step.op, step.args, pos))
    return plan, max(end for _, end, _ in slots)


def certificate(spec, output, plan, capacity, *, device_ops):
    """Single device queue. One immutable name per value, reusable byte offsets."""
    ids = {name: i for i, name in enumerate(spec)}
    ops = {}

    def token(op, node):
        return ops.setdefault((op, node.shape, node.dtype), len(ops))

    def line(*fields):
        return " ".join(map(str, fields))

    lines = [line("NODE", ids[name], token(n.op, n), *(ids[a] for a in n.args),
                  "#", name, n.dtype, n.shape, n.op, *n.args)
             for name, n in spec.items()]
    written, live = set(), {}
    pending = None
    for step in plan:
        name, op, args, start = step.name, step.op, step.args, step.offset
        if op == "wait":
            if not pending or name != pending.name or args:
                raise ValueError(f"{name}: unmatched wait")
            lines.append(line("# wait", name))
            pending = None
            continue
        if name not in spec or name in written:
            raise ValueError(f"{name}: unknown or repeated value")
        node = spec[name]
        end = start + node.size
        if start < 0 or end > capacity or node.size <= 0:
            raise ValueError(f"{name}: outside workspace")
        for arg in args:
            if arg not in live:
                raise ValueError(f"{name}: missing or overwritten {arg}")
            if pending and arg == pending.name:
                raise ValueError(f"{name}: read before completion of {arg}")
        reads = [live[arg][0] for arg in args]
        for key, (lo, hi) in list(live.items()):
            if start < hi and lo < end:
                if pending and key in (*pending.args, pending.name):
                    raise ValueError(f"{name}: overwrite during {pending.name}")
                if key in args:
                    raise ValueError(f"{name}: overlaps input {key}")
                del live[key]
        if op in device_ops:
            if pending:
                raise ValueError(f"{name}: device busy")
            pending = step
        written.add(name)
        live[name] = (start, end)
        lines.append(line("STEP", start, token(op, node), *reads, "#", name, op, *args))
    if pending or written != spec.keys() or output not in live:
        raise ValueError("Incomplete plan or missing output")
    lines.append(line("OUT", live[output][0], ids[output]))
    return "\n".join(lines) + "\n"


def check(folder, traces, *, error=None):
    """Batch graphs so each replay starts Lean only once."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for label, text in traces.items():
        paths.append(label + ".graph")
        (folder / paths[-1]).write_text(text)
    return run(folder, next(iter(traces)) if error else "accepted",
               ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Graph.lean"), *paths],
               code=1 if error else 0, expect=error or f"{len(paths)} graph traces checked")
