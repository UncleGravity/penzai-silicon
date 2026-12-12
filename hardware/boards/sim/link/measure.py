"""Shared deterministic measurement and numerical-convergence checks."""
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent

def crossings(rows, column, threshold, start, end):
    out = []
    for a, b in zip(rows, rows[1:]):
        if b[0] < start or a[0] > end or a[column] == b[column]:
            continue
        if (a[column] < threshold <= b[column]) or (a[column] > threshold >= b[column]):
            t = a[0] + (b[0]-a[0]) * (threshold-a[column])/(b[column]-a[column])
            if start <= t <= end:
                out.append((t, 'rise' if b[column] > a[column] else 'fall'))
    return out


def lossless_line(name, start, end, impedance, delay_ps):
    """Equivalent LC line; LTRA avoids the cascaded T-element solver stall.

    LEN=1 makes L/C total values: sqrt(L/C)=Z0, sqrt(L*C)=TD.
    R=G=0 preserves the deliberately lossless physical approximation.
    """
    delay_s=delay_ps*1e-12
    return (f'O{name} {start} 0 {end} 0 line_{name}\n'
            f'.model line_{name} LTRA(R=0 L={impedance*delay_s:.12g} '
            f'G=0 C={delay_s/impedance:.12g} LEN=1)')

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, data):
    Path(path).write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')


def checked_hashes(hashes):
    for name, digest in hashes.items():
        path = Path(name) if Path(name).is_absolute() else ROOT / name
        if sha(path) != digest:
            raise ValueError('Changed evidence: ' + str(path))


def command(args, log, cwd=None, timeout=600):
    with Path(log).open('w') as stream:
        result = subprocess.run(list(map(str, args)), cwd=cwd, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise ValueError(f'Command exited {result.returncode}: {log}')


def read_wave(path, stop=99e-9):
    rows = [[float(x) for x in line.split()] for line in Path(path).read_text().splitlines()[1:] if line.strip()]
    if (len(rows) < 100 or any(len(r) != 4 or not all(map(math.isfinite, r)) for r in rows)
            or any(b[0] <= a[0] for a, b in zip(rows, rows[1:]))
            or rows[0][0] > 1e-12 or rows[-1][0] < stop * (1-1e-8)):
        raise ValueError('Incomplete/nonfinite/nonmonotonic waveform: ' + str(path))
    return rows


def measurements(rows, voltage):
    result = []
    for index, (start, polarity) in enumerate(((20, 'rise'), (40, 'fall'), (60, 'rise'), (80, 'fall'))):
        def hit(column, threshold):
            events = crossings(rows, column, threshold, start*1e-9, (start+19)*1e-9)
            wanted = [t*1e9 for t, edge in events if edge == polarity]
            if not wanted:
                raise ValueError(f'Missing {polarity} crossing at {threshold} V')
            return {'first_ns': wanted[0], 'last_ns': wanted[-1],
                    'events_ns': [[t*1e9, edge] for t, edge in events]}
        a = hit(1, voltage/2)
        pad = {name: hit(2, threshold) for name, threshold in
               [('10', voltage*.1), ('50', voltage*.5), ('90', voltage*.9), ('1p5', 1.5)]}
        receiver = {str(v): hit(3, v) for v in (.27, .8, 1.5, 2.0, 2.43)}
        result.append(dict(index=index, polarity=polarity, input_half=a, pad=pad, receiver=receiver,
            pad_delay_ns=pad['50']['first_ns']-a['first_ns'],
            pad_slew_ns=abs(pad['90']['first_ns']-pad['10']['first_ns']),
            upstream_first_ns=receiver['1.5']['first_ns']-pad['50']['first_ns'],
            upstream_last_ns=receiver['1.5']['last_ns']-pad['50']['last_ns'],
            receiver_0p27_to_2p43_ns=abs(receiver['2.43']['first_ns']-receiver['0.27']['first_ns']),
            receiver_0p8_to_2p0_ns=abs(receiver['2.0']['first_ns']-receiver['0.8']['first_ns']),
            unique_thresholds=all(len(v['events_ns']) == 1 for v in [a, *pad.values(), *receiver.values()])))
    return {'edges': result, 'pad_extrema_v': [min(r[2] for r in rows), max(r[2] for r in rows)],
            'receiver_extrema_v': [min(r[3] for r in rows), max(r[3] for r in rows)]}


def convergence(coarse, fine):
    expected = [(i, 'rise' if i % 2 == 0 else 'fall') for i in range(4)]
    for result in (coarse, fine):
        if [(e['index'], e['polarity']) for e in result['edges']] != expected:
            raise ValueError('Expected exactly four ordered transition identities')
    deltas = []
    for a, b in zip(coarse['edges'], fine['edges']):
        deltas += [abs(a[k]-b[k]) for k in ('pad_delay_ns', 'pad_slew_ns', 'upstream_first_ns', 'upstream_last_ns')]
        pairs = [(a['input_half'], b['input_half'])]
        for plane in ('pad', 'receiver'):
            if set(a[plane]) != set(b[plane]):
                raise ValueError('Different threshold inventories')
            pairs.extend((a[plane][threshold], b[plane][threshold]) for threshold in a[plane])
        for x, y in pairs:
            for key in ('first_ns', 'last_ns'):
                deltas.append(abs(x[key]-y[key]))
            if ([event[1] for event in x['events_ns']] != [event[1] for event in y['events_ns']]):
                raise ValueError('Timestep changes threshold event count/directions')
            deltas.extend(abs(u[0]-v[0]) for u, v in zip(x['events_ns'], y['events_ns']))
    worst = max(deltas)
    voltage = max(abs(a-b) for key in ('pad_extrema_v', 'receiver_extrema_v')
                  for a, b in zip(coarse[key], fine[key]))
    if worst > .02:
        raise ValueError(f'Resolution comparison changes timing by {worst:.6f} ns (>0.02 ns)')
    if voltage > .02:
        raise ValueError(f'Resolution comparison changes extrema by {voltage:.6f} V (>0.02 V)')
    return {'maximum_change_ns': worst, 'limit_ns': .02, 'maximum_extrema_change_v': voltage,
            'extrema_limit_v': .02, 'passed': True}

def extra_threshold(measured, rows, threshold):
    for edge in measured['edges']:
        start = 20 + 20 * edge['index']
        events = crossings(rows, 3, threshold, start*1e-9, (start+19)*1e-9)
        wanted = [t*1e9 for t, direction in events if direction == edge['polarity']]
        if not wanted:
            raise ValueError('Missing receiver threshold ' + str(threshold))
        edge['receiver'][str(threshold)] = dict(first_ns=wanted[0], last_ns=wanted[-1],
            events_ns=[[t*1e9, direction] for t, direction in events])
        edge['unique_thresholds'] &= len(events) == 1
