# Shohin P4 host images for KR260

Choose **shohin-bringup** for first hardware tests. Its link runs at 12.5 MHz. Reserve **shohin-centered** for a 25 MHz evaluation after verifying the actual rail behavior, startup and link timing. Both use the same four-group write mapping, 100 MHz AXI clock and +7.5 ns return sampler. Neither image has been loaded or tested on hardware.

| Firmware directory | Write launch phases, physical bytes 0 to 3 | Clock high / low |
| --- | --- | --- |
| `shohin-bringup` | 40, 43.5, 46.5, 50 ns | 43 / 37 ns |
| `shohin-centered` | 23, 21, 19.5, 17 ns | 23.5 / 16.5 ns |

These are local XRT_FLAT firmware bundles. Each directory contains one Bootgen binary, the corresponding device tree overlay and shell description. Keep the three files together. Use the profile directory name for the app name. The unwrapped .bit files in evidence are Vivado outputs.

**P4 only.** Confirm five core and three I/O power contacts. Keep R80 fitted on D14 and verify J7.11 isolation from J1.26 with power removed. Leave the board disarmed during any image change. The earlier Penzai deployment command with --r80-removed applies to a different board. Follow hardware/boards/shohin/host.md for P4 bring-up.

## Check the files

Run `shasum -a 256 -c SHA256SUMS` from the package output. The receipts in `evidence/{bringup,centered}/checked.json` record the post-route setup, hold and pulse checks inside the FPGA. There are zero unconstrained internal endpoints. Vivado has 11 inputs and 37 outputs without external delay constraints. The board study combines the separate per-pin FPGA timing with carrier and ASIC delays. Regulator behavior and analog signal settling require separate reviews.

We reopened the exact routed checkpoints in Vivado 2025.2.1 and generated the bitstreams without rerouting. Each export checks the archived manifest, all eleven routed inputs, the 54 physical ports, guard driver, MMCM settings, runtime sampler shift and Fast/Slow timing paths. The fresh host boundaries and IBIS data must match the original channels used by the board study. The audit also compares every configuration word between the Vivado .bit payload and the byte-swapped Bootgen .bit.bin. The device tree compiler and fdtget 1.7.2 checks include firmware and reset references. The overlay has not been resolved against a live board device tree.

## Reproduce

From the penzai-silicon repository root, use the matching sibling penzai checkout, private P4 study under artifacts/studies, Python 3 with assertions enabled, Icarus, Bash, OpenSSH, dtc with fdtget, and a trusted Windows Vivado 2025.2.1 VM with the Penzai tool layout. Set VIVADO_HOST to the VM's SSH destination. Optionally set PENZAI_SSH_IDENTITY to its local identity file. Host keys must already be trusted. Only the export step contacts the VM. No step programs a board.

```sh
recipe=hardware/targets/kr260-host/shohin/export
work=$(mktemp -d)/run
bash "$recipe/prepare.sh" "$work"
bash "$recipe/export.sh" "$work"
bash "$recipe/package.sh" "$work" "$work/result"
```

The VM working folder is recorded in the scratch file vm-dir.txt. The recipe exports from the original DCP and does not generate an XSA. Output timestamps and report headers can differ between runs. Use the checked receipts, hashes and boundary comparison for each build.
