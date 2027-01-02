# ECP5 interface fixture

**Never plug the ECP5 module into the Shohin carrier.** The connector fits,
but the ECP5 module requires the [single-supply fixture](../../../verification/boards/legacy/README.md).
Verify FPGA fit and timing for the two-row engine before programming a board.

This simulation fixture exercises the
[Shohin command interface](../../ip/accelerator/README.md) on an FPGA.

The [pin wrapper](rtl/ecp5_stream_top.sv) and [constraints](constraints/README.md) target a Lattice LFE5U-25F-7BG256I. Eight FPGA memory blocks provide 16 KiB of
local storage. Each input data pin feeds one register. Memory requests launch
on falling edges, and reset is synchronous. All registers share the link clock
with the chip's clock gates disabled.

## Build an image

From the repository root, use Yosys from the [development shell](../../../nix/README.md)
with `nextpnr-ecp5`, `ecppack` and `ecpunpack` installed. Choose a fresh directory.

```sh
make ecp5-image ECP5_RUN=build/fpga/new-ecp5-run
```

This synthesizes and routes the design, checks internal setup at 25 MHz,
reviews all 52 I/O settings and clock connections, then decodes and repacks the
image for a byte-for-byte comparison. It writes `profile2-rev3.bit` and
`profile2-rev3.svf`. Use `make ecp5-build` to stop after implementation.
Neither command programs the module.

**Before using the board**, check clock duty cycle, hold time, cable delay and
receiver timing with the matching [fixture host](../kr260-host/README.md#single-supply-fixture).
The nextpnr estimate covers internal setup only. The ASIC clock and sampling
settings need separate validation on the FPGA.

## Portable toolchain

To use the pinned portable versions of the tools, run the following instead.

```sh
uv venv --python 3.13 build/tools/ecp5
uv pip install --python build/tools/ecp5/bin/python -r hardware/targets/ecp5-accelerator/tools.txt
make ecp5-image ECP5_RUN=build/fpga/portable-ecp5-run \
  NEXTPNR_ECP5=build/tools/ecp5/bin/yowasp-nextpnr-ecp5 \
  ECPPACK=build/tools/ecp5/bin/yowasp-ecppack \
  ECPUNPACK=build/tools/ecp5/bin/yowasp-ecpunpack
```
