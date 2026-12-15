# SPDX-License-Identifier: Apache-2.0
"""Private test overlays. All production RTL is symlinked unmodified."""

import shutil
import sys
from pathlib import Path

tree, penzai, check = (Path(s).resolve() for s in sys.argv[1:])
check.mkdir(exist_ok=True, parents=True)
work = check / "work"
work.mkdir(exist_ok=True)
for source in ["hardware", "model"]:
    if not (work / source).exists():
        (work / source).symlink_to(tree / source)
assert (work / "hardware").resolve() == (tree / "hardware").resolve()
sim = work / "verification/sim"
shutil.copytree(tree / "verification/sim", sim, dirs_exist_ok=True)
if (tree / "verification/__init__.py").is_file():
    shutil.copy(tree / "verification/__init__.py", work / "verification")
smoke = sim / "test_fp32_chip.py"
smoke.write_text(
    smoke.read_text().replace(
        "class Profile2PinHost(PinHost):",
        "class Profile2PinHost(PinHost):\n    high_ns, low_ns = 23, 17\n",
    )
)
# Count extra-row clock edges across real chips. This never drives RTL.
tb = sim / "matmul_chip_array_tb.sv"
tb.write_text(
    tb.read_text().replace(
        "    end\n    reg [10:0]",
        r"""
        integer pair_edges = 0;
`ifdef MATMUL_GATE_CHIP
        wire pair_probe = package_pins.chip.\i_chip_core.matrix_fp32.engine.clk_pair ;
`else
        wire pair_probe = package_pins.chip.i_chip_core.matrix_fp32.engine.clk_pair;
`endif
        always @(posedge pair_probe or negedge rst_n)
            if (!rst_n) pair_edges <= 0;
            else pair_edges <= pair_edges + 1;
    end
    reg [10:0]""",
    )
)
shutil.copy(Path(__file__).with_name("array_schedules.py"), sim / "test_fp32_chip_array.py")
# Existing 100 MHz bridge, Q=2. Fixed 1/4 ns edge offsets unchanged.
slow = check / "slow-penzai"
(slow / "tests").mkdir(exist_ok=True, parents=True)
if not (check / "penzai").exists():
    (check / "penzai").symlink_to(penzai)
assert (check / "penzai").resolve() == penzai
if not (slow / "fpga").exists():
    (slow / "fpga").symlink_to(penzai / "fpga")
name = "tests/kr260_bridge_pins_tb.sv"
fixture = (penzai / name).read_text()
for old, new in [
    ("kr260_asic_bridge_top dut (", "kr260_asic_bridge_top #(.QUARTER_CYCLES(2)) dut ("),
    ("!= 17000", "!= 37000"),
    ("!= 23000", "!= 43000"),
    ("!= 111000", "!= 121000"),
    ("!= 139000", "!= 279000"),
    ("!= 299000", "!= 599000"),
    ("#500000000;", "#1000000000;"),  # Same 12,500-cycle watchdog at half rate.
    ("17 ns low", "37 ns low"),
    ("23 ns high", "43 ns high"),
    ("111 ns", "121 ns"),
]:
    assert old in fixture, old
    fixture = fixture.replace(old, new)
(slow / name).write_text(fixture)
