# Electrical review

Use one selected build and the corresponding PCB, models and FPGA image. Keep outputs from different layouts separate. The [physical checks](../physical/README.md) establish which masks and netlists the studies use.

| Question | Starting point | Interpretation |
| --- | --- | --- |
| Will the core and SRAM stay above 3.0 V during real transfers? | [Power](power/README.md), `make electrical-power` | Check the worst local VDD minus VSS at both clock edges, the current paths and workload coverage. |
| Can the SRAM still read, write and retain data? | [SRAM](sram/README.md) | Replay selected rail waveforms through the transistor schematic. State which rows, patterns and corners were exercised. |
| What happens when the host or module powers up or loses power? | [Startup](startup/README.md) | Distinguish commanded reset and disarm from an asynchronous supply fault. |
| Can simultaneous output changes disturb a quiet input? | [Package](package/README.md), [receiver measurements](pads/receivers.py) | Report voltage relative to local ground and logic crossings separately. Package parameters and transient limits need independent qualification. |
| Does the routed host link meet its clock budget? | [Channel timing](../../hardware/boards/sim/README.md), `make review-link` | Combine extracted pad and wire timing with the matching routed FPGA and the reviewed cable. Include reset assertion, release and clock stop. |

The strict output transition check stays enabled even if a simulation receives every bit. A conservative excursion screen and a library transition rule answer different questions. Report both. No study here defines a new device rating.

See the [current findings](../../docs/project-status.md) and [bench procedure](../../hardware/boards/bringup.md). The optional models and local solver inputs stay outside Git.
