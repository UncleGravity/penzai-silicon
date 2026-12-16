"""Estimate six signed partial inductances from the pinned CoB drawing and wire profiles."""

import hashlib
import json
import re
from pathlib import Path

import numpy as np
from numpy.polynomial.legendre import leggauss

BOARD = Path("artifacts/boards/mezzanine-1x0p5.kicad_pcb")
GEOMETRY = Path("hardware/boards/shared/references/cob/cob-geometry.json")
PINS = (71, 20, 41, 72, 19, 42)  # VDD west/southeast/north, then VSS in the same order
LABELS = [rail+"-"+side for rail in ("VDD","VSS") for side in ("west","southeast","north")]
PROFILE = {
    # Die thickness, bond landing height, wire apex and loop shape are assumptions.
    # z in mm, diameter in um, die top and apex above carrier copper.
    "low": (32., .15, .25),
    "center": (25., .25, .45),
    "high": (20., .40, .70),
}


def drawn_wires(fingers=PINS):
    data = BOARD.read_bytes()
    geometry = json.loads(GEOMETRY.read_text())["boards"]["run-2"]
    board_sha = hashlib.sha256(data).hexdigest()
    if board_sha != geometry["sha256"]:
        raise ValueError("CoB drawing does not match the pinned board")
    board = data.decode()
    i = board.index('(property "Reference" "U102"')
    footprint = board[board.rindex('\n\t(footprint',0,i):board.index('\n\t(footprint',i)]
    lines = re.findall(r'\(fp_line\s+\(start ([^)]*)\)\s+\(end ([^)]*)\)[\s\S]*?\(layer "Cmts.User"\)',footprint)
    assert len(lines) == 72
    segments = [tuple(np.fromstring(v,sep=" ") for v in line) for line in lines]
    pins = geometry["interface"]["die"]["pads"]
    wires=[]
    for num in fingers:
        endpoint, = [p["relative_position_mm"] for p in pins if p["number"] == str(num)]
        candidates=[(float(np.linalg.norm(a-endpoint)),a,b)
                    for line in segments for a,b in (line,line[::-1])]
        matches=[(a,b) for distance,a,b in candidates if distance < .03]
        assert len(matches)==1
        wires.append(matches[0])
    return wires,board_sha


def straight_partial(length, distance):
    # Integral from 0..len twice of 1/sqrt((s-t)^2+d^2); mm to nH.
    return .2*(length*np.arcsinh(length/distance)-np.hypot(length,distance)+distance)


def calculate(wires, diameter_um, die_mm, apex_mm, order):
    nodes, weights = leggauss(order)
    nodes=(nodes+1)*.5
    weights*=.5
    radius=diameter_um/2000
    segments=[]
    for start,end in wires:
        points=np.array([np.r_[start,0.],np.r_[start+.65*(end-start),apex_mm],np.r_[end,die_mm]])
        segments.append([(a,b-a) for a,b in zip(points[:-1],points[1:])])
    assert len(wires)%2==0
    n=len(wires)//2
    matrix=np.zeros((2*n,2*n))
    for i,si in enumerate(segments):
        for j,sj in enumerate(segments[:i+1]):
            for index,(p,u) in enumerate(si):
                for other,(q,v) in enumerate(sj):
                    if i==j and index==other:
                        matrix[i,j]+=straight_partial(np.linalg.norm(u),radius)
                        continue
                    r=(p-q)+nodes[:,None,None]*u-nodes[None,:,None]*v
                    # Apply the same high-frequency round-conductor GMD to
                    # both segments of one wire. Distinct wires use filaments.
                    d=np.sqrt((r*r).sum(axis=2)+(radius**2 if i==j else 0.))
                    matrix[i,j]+=.1*np.dot(u,v)*(weights @ (1./d) @ weights)
            matrix[j,i]=matrix[i,j]
    # The supply and return currents travel in opposite directions for a
    # positive local differential voltage loss in the paired-rail solver.
    sign=np.r_[np.ones(n),-np.ones(n)]
    return matrix*np.outer(sign,sign)


def copper_resistance(bonds, temperature_c):
    """Two straight segments per round wire, with no allowance for attachments."""
    span = np.asarray(bonds["projected_spans_mm"])
    apex = bonds["assumed_apex_above_pcb_mm"]
    fraction = bonds["assumed_apex_fraction_from_finger"]
    length = np.hypot(fraction * span, apex) + np.hypot(
        (1 - fraction) * span, apex - bonds["die_top_above_pcb_mm"])
    rho = 1.724e-5 * (1 + 0.00393 * (temperature_c - 20))  # ohm mm
    radius = bonds["diameter_um"] / 2000
    return length * rho / (np.pi * radius ** 2)


def profile(name, fingers=PINS, *, wires=None):
    if wires is None:
        wires,board_sha=drawn_wires(fingers)
    else:
        assert len(wires)==len(fingers)
        board_sha=hashlib.sha256(BOARD.read_bytes()).hexdigest()
    params=PROFILE[name]
    a=calculate(wires,*params,64)
    b=calculate(wires,*params,112)
    convergence=float(np.max(np.abs(a-b)))
    assert convergence < .002
    assert np.linalg.eigvalsh(b).min() > 0
    # With a flat wire, splitting it must reproduce the exact straight self term.
    flat=calculate(wires,25,0,0,112)
    flat_err=max(abs(flat[i,i]-straight_partial(np.linalg.norm(end-start),.0125))
                 for i,(start,end) in enumerate(wires))
    assert flat_err < .002
    sides={71:'west',6:'south',41:'north',20:'southeast',26:'east',61:'northwest'}
    n=len(fingers)//2
    labels=[rail+'-'+sides[pin] for rail in ('VDD','VSS') for pin in fingers[:n]]
    return b,dict(board=BOARD.as_posix(),sha256=board_sha,labels=labels,cob_fingers=fingers,
                  drawn_ends_mm=np.array(wires).tolist(),projected_spans_mm=[float(np.linalg.norm(b-a)) for a,b in wires],
                  diameter_um=params[0],die_top_above_pcb_mm=params[1],assumed_apex_above_pcb_mm=params[2],
                  assumed_apex_fraction_from_finger=.65,coupled_partial_nH=b.tolist(),
                  matched_pair_loop_nH=[float(b[i,i]+b[i+n,i+n]+2*b[i,i+n]) for i in range(n)],
                  quadrature_change_nH=convergence,straight_wire_self_test_nH=flat_err,
                  scope="U102 drawing guides, paired round wires, geometric-mean radius equal to physical radius, free-space filament mutual terms. Encapsulated assembly height, bonding endpoints, return-plane images, contact/board ESL and capacitor impedance remain uncharacterized.")


if __name__ == "__main__":
    print(json.dumps({k:profile(k)[1] for k in PROFILE},indent=2))
