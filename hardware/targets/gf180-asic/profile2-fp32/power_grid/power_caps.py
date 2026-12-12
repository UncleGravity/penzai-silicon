"""Weight archived GF180 rail-admittance measurements by routed instance count."""

import json
import tarfile
from collections import Counter
from hashlib import sha256
from pathlib import Path

from implement import ROOT

ARCHIVE = ROOT / (
    "artifacts/studies/pdk-update-2026-11-28/power/physical-gate/corridor/"
    "roots-enable-current/additions/transient/intrinsic/replay.tar.gz"
)
FREQUENCY_HZ = 1_000_000_000
STANDARD_CELL = "gf180mcu_as_sc_mcu7t3v3__"
SRAM = "gf180mcu_ocd_ip_sram__sram1024x8m8wm1"
CORE_X0, CORE_Y0, CORE_X1, CORE_Y1 = 442.0, 442.0, 3490.0, 2089.0


def _components(def_path: Path, nx: int, ny: int) -> list[list[Counter]]:
    """Bin standard cells by placement origin in OpenROAD's routed DEF."""
    zones = [[Counter() for _ in range(ny)] for _ in range(nx)]
    dx = (CORE_X1 - CORE_X0) / nx
    dy = (CORE_Y1 - CORE_Y0) / ny
    units = seen = srams = 0
    with def_path.open() as stream:
        for line in stream:
            if line.startswith("UNITS DISTANCE MICRONS "):
                units = int(line.split()[3])
            if line.startswith("COMPONENTS "):
                expected = int(line.split()[1])
                break
        else:
            raise ValueError(f"Missing COMPONENTS section in {def_path}")
        if units <= 0:
            raise ValueError(f"Missing DEF distance units in {def_path}")
        for line in stream:
            if line.startswith("END COMPONENTS"):
                if seen != expected or srams != 16:
                    raise ValueError(f"Incomplete Rev 3 component inventory in {def_path}")
                return zones
            if not line.lstrip().startswith("- "):
                continue
            seen += 1
            fields = line.split()
            master = fields[2]
            if master == SRAM:
                srams += 1
            if master.startswith(STANDARD_CELL):
                pos = fields.index("(")
                x = int(fields[pos + 1]) / units
                y = int(fields[pos + 2]) / units
                zx = min(nx - 1, max(0, int((x - CORE_X0) / dx)))
                zy = min(ny - 1, max(0, int((y - CORE_Y0) / dy)))
                zones[zx][zy][master.removeprefix(STANDARD_CELL)] += 1
    raise ValueError(f"Unterminated COMPONENTS section in {def_path}")


def estimate(def_path: Path, nx: int = 8, ny: int = 6) -> dict:
    """Sum the lowest measured state per master at 1 GHz, keeping fill separate."""
    zones = _components(def_path, nx, ny)
    counts = Counter()
    for column in zones:
        for zone in column:
            counts.update(zone)
    with tarfile.open(ARCHIVE) as archive:
        logic = json.load(archive.extractfile("logic-pex-cap.json"))
        fill = json.load(archive.extractfile("fill-cap.json"))
        captures = [
            json.load(archive.extractfile(name)) for name in archive.getnames()
            if name.startswith("captured-") and name.endswith("/report.json")
        ]
    if len(captures) != 6 or any(c["bias"]["CEN"] != "1" or c["DC"]["correct"] != 8192 for c in captures):
        raise ValueError("Expected six verified SRAM idle measurements")
    sram_pf = [c["measured"][str(FREQUENCY_HZ)]["c_pF"] for c in captures]

    def zone_nf(table: dict, inputs: str) -> list[list[float]]:
        if (table["process"], table["temp_C"], table["supply_V"]) != ("FF", 85, 3.2):
            raise ValueError("Unexpected rail characterization conditions")
        index = table["frequencies_Hz"].index(FREQUENCY_HZ)
        nf = {}
        for name, model in table["models"].items():
            states = model["states"][inputs].values()
            nf[name] = min(state["C_fF"][index] for state in states) * 1e-6
        return [
            [sum(n * nf.get(k, 0.0) for k, n in zone.items()) for zone in column]
            for column in zones
        ]

    logic_grid = zone_nf(logic, "following")
    clamped_grid = zone_nf(logic, "clamped")
    fill_grid = zone_nf(fill, "following")
    modeled = logic["models"].keys() | fill["models"].keys()
    digest = sha256()
    with def_path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {
        "scope": "FF 85 C 3.2 V, ideal local rails, minimum supply-following state per cell, "
                 "idle SRAM proxy. Unmodeled cells receive zero credit. Active SRAM and "
                 "broadband rail impedance remain uncertain.",
        "frequency_hz": FREQUENCY_HZ,
        "logic_nf": sum(map(sum, logic_grid)),
        "logic_clamped_nf": sum(map(sum, clamped_grid)),
        "fill_nf": sum(map(sum, fill_grid)),
        "zone_logic_nf": logic_grid,
        "zone_logic_clamped_nf": clamped_grid,
        "zone_fill_nf": fill_grid,
        "sram_nf": 16 * min(sram_pf) / 1000,
        "sram_single_range_pf": [min(sram_pf), max(sram_pf)],
        "sram_count": 16,
        "logic_count": sum(counts.get(k, 0) for k in logic["models"]),
        "fill_counts": {k: counts.get(k, 0) for k in fill["models"]},
        "unmodeled_stdcell_counts": {k: n for k, n in counts.items() if k not in modeled},
        "def_file": str(def_path),
        "def_sha256": digest.hexdigest(),
        "archive": str(ARCHIVE.relative_to(ROOT)),
        "archive_sha256": sha256(ARCHIVE.read_bytes()).hexdigest(),
    }
