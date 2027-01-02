# Shohin host images for KR260

Start with **shohin-bringup** at 12.5 MHz. Use **shohin-centered** at 25 MHz only after checking the rails, startup and link timing. Both images stagger the four bytes of each write to spread current demand. Launch and sample times are relative to the 100 MHz AXI clock. The return sample is at +7.5 ns. These images have only been tested offline.

| Firmware directory | Write launch phases, physical bytes 0 to 3 | Clock high / low |
| --- | --- | --- |
| `shohin-bringup` | 40, 43.5, 46.5, 50 ns | 43 / 37 ns |
| `shohin-centered` | 23, 21, 19.5, 17 ns | 23.5 / 16.5 ns |

Keep each XRT_FLAT bundle’s Bootgen binary, device tree overlay and shell description together. Use the firmware directory name for the app name. The `.bit` files under `evidence/` are raw Vivado outputs.

**Shohin carrier only.** Confirm five core and three I/O power contacts. Keep R80 fitted on D14 and verify J7.11 isolation from J1.26 with power removed. Keep SW1 OFF and the bridge disarmed during configuration. Follow the bench checks in `hardware/boards/shohin/host.md` in the Shohin repository.

## Check the files

Run `shasum -a 256 -c SHA256SUMS` from the package output. The receipts in `evidence/{bringup,centered}/checked.json` record the post-route setup, hold and pulse checks inside the FPGA. There are zero unconstrained internal endpoints. Vivado has 11 inputs and 37 outputs without external delay constraints. The board study combines the separate per-pin FPGA timing with carrier and ASIC delays. Regulator behavior and analog signal settling require separate reviews.

Vivado 2025.2.1 generates the bitstreams from existing routed checkpoints without rerouting. Each export checks the archived manifest, all eleven routed inputs, the 54 physical ports, guard driver, MMCM settings, runtime sampler shift and Fast/Slow timing paths. The exported pin timing and IBIS data must match the inputs to the carrier simulation. The audit also compares every configuration word between the Vivado .bit payload and the byte-swapped Bootgen .bit.bin. The device tree compiler and fdtget 1.7.2 checks include firmware and reset references. The overlay has not been resolved against a live board device tree.

## Reproduce

The export sends routed checkpoints and scripts to a trusted Windows VM and retrieves the reports and firmware. It leaves the board untouched.

- **Local files** — Put the private study with the routed checkpoints in `artifacts/studies/shohin-p4-2026-12-15/`.
- **Local tools** — Use Python 3 with assertions enabled, Icarus, Bash, OpenSSH and dtc with fdtget.
- **VM** — Install Vivado 2025.2.1 in `C:\AMDDesignTools\2025.2.1\Vivado`. Verify the host key in advance. Export `VIVADO_HOST` with the SSH destination. Optionally set `SHOHIN_SSH_IDENTITY` to a local identity file.

Run from the repository root.

```sh
recipe=hardware/targets/kr260-host/shohin/export
work=$(mktemp -d)/run
bash "$recipe/prepare.sh" "$work"
bash "$recipe/export.sh" "$work"
bash "$recipe/package.sh" "$work" "$work/result"
```

Check `$work/result/firmware/` for the two images. The scratch file `$work/vm-dir.txt` records the VM working folder. The export uses a routed Vivado checkpoint (.dcp) and produces no hardware handoff file (.xsa). Output timestamps and report headers can differ between runs. Use the checked receipts, hashes and boundary comparison for each build.
