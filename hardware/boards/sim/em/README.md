# Optional electromagnetic studies

This runner prepares and checks small gerber2ems/openEMS experiments. It is
separate from `make pcb-legacy-sim`, which extracts and compares the fixture signal routes.
The current EM fixture is a calibration example plus a simplified reference-plane
opening. It is not an extraction of either board, a power simulation or timing
qualification. The preserved calibration reached its iteration limit; analysis
must continue to report `INCOMPLETE_DECAY_OR_MAX_STEPS` until that is resolved.

## Commands

Use a pinned gerber2ems checkout and an environment containing its tested openEMS
runtime. See the official
[installation instructions](https://github.com/antmicro/gerber2ems).

```sh
make pcb-em                                      # Show explicit stages/options
make pcb-em EM_ARGS='prepare --checkout /path/to/gerber2ems --output build/boards/em-new'
make pcb-em EM_ARGS='run --output build/boards/em-new'
make pcb-em EM_ARGS='normalize --output build/boards/em-new'
make pcb-em EM_ARGS='analyze --output build/boards/em-new'
```

`prepare` verifies gerber2ems commit
`39d13fc60a6940214a47ffbcf2e164f2c6533b61`; the tested openEMS-Project commit is
`a30587728affa4f8451e13819981899bd8ab6b64`. `run` invokes `gerber2ems` from PATH
and refuses existing solver output. `normalize` needs the openEMS Python API;
`analyze` needs only standard Python and verifies saved inputs, probes and outputs.
All four stages use the same output directory. Exit 1 from analysis means the
convergence check failed; do not convert it to a pass because the solver returned.

Before using EM for a board decision, define the small region, ports, termination,
actual stackup and one question it will answer. Establish calibration, energy
decay and mesh convergence. Component/package behavior and the external cable
remain separate models. Do not add simulation ports to the editable PCB.

Pure measurement tests:

```sh
python3 -B -m unittest discover -s hardware/boards/sim/em/tests
```
