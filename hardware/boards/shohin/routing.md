# Shohin carrier routing

The outer signal layers reference ground on L2 and L5. L3 supplies VIO. L4 supplies VCORE, including J1.19 and J1.54 with local 470 nF capacitors C42 and C45. Check the [bond map and rail targets](README.md) before fitting a module.

U3 uses 0.50 mm copper on both sides of the regulator through the drops to its vias. Each of the seven buffers connects to a local 100 nF capacitor through 0.36 mm copper. The 16 soldered ground pins each have four 0.30 mm thermal spokes on both ground planes.

## Carrier checks

The modeled drops at 70 °C include via barrels and the ground return. U17 has the largest AUX drop. Budget separately for the cable, contacts, eFuse and regulators.

| Total input / AUX load | J2 → U3 | U3 → U17 |
| --- | ---: | ---: |
| 271 / 164 mA | 2.145 mV | 1.461 mV |
| 385 / 199 mA | 2.918 mV | 1.765 mV |

| At the J1 lands | VCORE | VIO |
| --- | ---: | ---: |
| Worst supply and return loop | 7.87 mΩ | 7.04 mΩ |
| Nominal driving impedance at 25 MHz | 17.28 mΩ | 24.66 mΩ |

The impedance model ends at J1. It excludes the module’s eight assumed 1 µF capacitors, package, die and regulator response. Check individual [socket](https://jlcpcb.com/partdetail/C19089262) and [plug](https://jlcpcb.com/partdetail/C19089236) contacts, including grounds, against 0.3 A per contact and 90 mΩ maximum contact resistance.

Start with dummy loads. Check for repeated starts, rail separation at shutdown and [host isolation](host.md#bench-checks) during supply loss. Run `make pcb-check` for design and saved electrical checks, `make pcb-dfm` for manufacturing plots and `make pcb-power-replay` for startup and fault simulations.

### Signal margin

Across 92 routed legs, none of 126,910 sampled points crossed an unrelated ground opening. The 660 distinct waveform cases each crossed the timing midpoint once. Some edges still rebound through 0.8 V. **Probe return VALID at J6.2**, even with quiet neighbors. Check Q0, Q4 and Q2 at J5.1, J5.2 and J5.5, plus D10 with D9 and D11 switching.

Check both sides of U12 and follow the [reset sequence](host.md#link-timing). See the [timing checks](../../../verification/boards/signal/) for both rates. The separate [ASIC output-pad check](../../../verification/electrical/pads/README.md) leaves just 21 ps against the 5 ns transition limit.
