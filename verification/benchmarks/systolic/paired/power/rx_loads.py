"""Read FF/min effective pin and wire capacitance for every receiving pad."""

import os
import re
import subprocess
from pathlib import Path

from core import LAYOUT, OUT, PDK, ROOT, digest, write


def view():
    if not __debug__ or not all(
        os.getenv(k) for k in ("POWER_BUILD", "POWER_OUT", "POWER_LAYOUT")
    ):
        raise ValueError(
            "Set POWER_BUILD, POWER_LAYOUT and a dedicated POWER_OUT and enable assertions"
        )
    m = Path(os.environ["POWER_BUILD"]) / "models"
    libs = [
        m / "gf180mcu_as_sc_mcu7t3v3__ff_n40C_3v60.lib",
        PDK / "libs.ref/gf180mcu_ocd_io/lib/gf180mcu_ocd_io__ff_n40C_3v63.lib",
        m / "gf180mcu_ocd_ip_sram__sram1024x8m8wm1__ff_n40C_3v60.lib",
        *sorted(
            (ROOT / "hardware/targets/gf180-asic/ip").glob(
                "gf180mcu_ws_ip__*/lib/*.lib"
            )
        ),
    ]
    files = {
        "read_db": LAYOUT / "chip_top.odb",
        "read_sdc": LAYOUT / "chip_top.sdc",
        "read_spef": LAYOUT / "signoff/spef/min.spef",
    }
    lines = (
        [f"read_liberty {{{f.resolve()}}}" for f in libs]
        + [f"{cmd} {{{file.resolve()}}}" for cmd, file in files.items()]
        + [
            "set_propagated_clock [all_clocks]",
            "set_cmd_units -capacitance pF -time ns",
            "set sta_report_default_digits 9",
        ]
    )
    pins = [f"bidir[{i}].pad/Y" for i in range(32)] + ["clk_pad/Y"]
    for i, pin in enumerate(pins):
        lines += [
            f'puts "NET {i}"',
            f"report_net [get_full_name [get_nets -of_objects [get_pins {{{pin}}}]]]",
        ]
    tcl = OUT / "loads.tcl"
    tcl.write_text("\n".join(lines) + "\n")
    log = OUT / "loads.log"
    with log.open("w") as f:
        subprocess.run(
            ["openroad", "-no_init", "-threads", "1", "-exit", tcl],
            stdout=f,
            stderr=subprocess.STDOUT,
            check=True,
        )
    text = log.read_text()
    loads = []
    fans = []
    for i, pin in enumerate(pins):
        c = text.split("NET " + str(i) + "\n")[1].split("Load pins")[0]
        assert pin + " output" in c
        loads.append(float(re.search(r"Total capacitance: (?:[.\d]+-)?([.\d]+)", c)[1]))
        fans.append(int(re.search(r"Number of loads: (\d+)", c)[1]))
    assert all(0.0001 < x < 1 for x in loads)
    print("loads", min(loads), max(loads), max(fans), flush=True)
    write(
        OUT / "loads.json",
        {
            "loads_pf": loads,
            "fanout": fans,
            "hashes": {f.name: digest(f) for f in [*libs, *files.values()]},
        },
    )


if __name__ == "__main__":
    view()
