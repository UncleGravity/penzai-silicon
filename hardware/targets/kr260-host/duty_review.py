#!/usr/bin/env python3
"""Audit a routed paired-launch host image and export its explicit package boundaries."""
import argparse
import csv
import json
from pathlib import Path
import re

import kr260_review as base

ROOT = Path(__file__).resolve().parents[3]
PHASES = {"native": 0., "early": .5, "nominal": 1.5, "late": 2.5, "zero": 0.}
EXTRA = {"irq-guard.tsv", "phase-config.tsv", "phase-timing.tsv", "bridge-clocks.tsv", "launch-timing.tsv", "launch-topology.tsv"}
EXTRA |= {f"phase-{p}-{k}-{d}.rpt" for p in PHASES for k in ("internal", "controls") for d in ("max", "min")}
EXTRA |= {f"phase-{p}-summary.rpt" for p in PHASES}
EXTRA |= {f"launch-{k}-{d}.rpt" for k in ("prediction", "launch") for d in ("max", "min")}
CLOCK_REPORTS = {f"clock-{c}-{d}-{e}-{b}.rpt" for c in ("Slow", "Fast") for d in ("max", "min") for e in ("rise", "fall") for b in ("early", "late")}
EXTRA |= CLOCK_REPORTS


def text(path):
    return path.read_text(encoding="utf-8-sig")


def table(path):
    return list(csv.DictReader(text(path).splitlines(), delimiter="\t"))


def routed_io(path):
    pins = {}
    for line in text(path).splitlines():
        fields = [v.strip() for v in line.split("|")]
        if len(fields) > 15 and fields[5] in {"INPUT", "OUTPUT", "INOUT"}:
            if fields[2] in pins:
                raise ValueError(f"Duplicate routed port {fields[2]}")
            pins[fields[2]] = dict(zip(("ball", "direction", "standard", "bank", "drive", "slew", "pull"),
                                      (fields[i] for i in (1, 5, 6, 7, 8, 10, 15))))
    if set(pins) != base.EXPECTED_PORTS:
        raise ValueError("Expected the complete 54-port KR260 interface")
    return pins


def verify_io(directory, reference, *, legacy_irq_input=False):
    """Keep the recorded inventory immutable. Only J21.11 may change role."""
    old = dict(ball="AB14", bank="44", standard="LVCMOS33", direction="INPUT", drive="", slew="", pull="")
    guard = dict(old, direction="OUTPUT", drive="4", slew="SLOW")
    if reference["irq"] not in (old, guard) or (legacy_irq_input and reference["irq"] != old):
        raise ValueError("Unexpected J21.11 reference")
    expected = dict(reference, irq=old if legacy_irq_input else guard)
    pins = routed_io(directory / "io.rpt")
    if pins != expected:
        changed = [s for s in pins.keys() | expected.keys() if pins.get(s) != expected.get(s)]
        raise ValueError(f"Unexpected physical pin changes: {sorted(changed)}")
    if not legacy_irq_input and table(directory / "irq-guard.tsv") != [
        dict(port="irq", ball="AB14", drive="4", slew="SLOW", constant="0")
    ]:
        raise ValueError("Missing routed proof of a constant-low AB14 guard")
    return pins


def config(directory):
    rows = table(directory / "phase-config.tsv")
    result = {r["property"]: r["value"] for r in rows}
    assert len(rows) == len(result)
    for name, expected in {"CLKIN1_PERIOD": 10, "DIVCLK_DIVIDE": 1, "CLKFBOUT_MULT_F": 10,
                           "CLKOUT0_DIVIDE_F": 10, "CLKOUT0_PHASE": 0, "CLKOUT0_DUTY_CYCLE": .5,
                           "CLKOUT1_DIVIDE": 10, "CLKOUT1_PHASE": 36, "CLKOUT1_DUTY_CYCLE": .5,
                           "CLKOUT2_DIVIDE": 10, "CLKOUT2_PHASE": 144, "CLKOUT2_DUTY_CYCLE": .5,
                           "sample_registers": 10, "launch_registers": 2}.items():
        assert float(result[name]) == expected, (name, result[name])
    assert list(map(float, result["launch_waveform"].split())) == [0., 5.]
    assert list(map(float, result["late_launch_waveform"].split())) == [0., 5.]
    assert list(map(float, result["sample_waveform"].split())) == [0., 5.]
    assert result["CLKOUT0_USE_FINE_PS"].upper() == "TRUE"
    for name in ["CLKFBOUT_USE_FINE_PS"] + [f"CLKOUT{i}_USE_FINE_PS" for i in range(1, 7)]:
        assert result[name].upper() == "FALSE", name
    return result


def clock_edges(directory, *, hierarchy="bridge", branch_clocks=None):
    results = []
    topology = table(directory / "launch-topology.tsv")
    assert len(topology) == 1
    or_cell = topology[0]["or_cell"]
    for corner in ("Slow", "Fast"):
        raw, at_or = {}, {}
        for edge in ("rise", "fall"):
            witnesses = {}
            for branch, static_phase in (("early", 1.), ("late", 4.)):
                for delay in ("max", "min"):
                    name = f"clock-{corner}-{delay}-{edge}-{branch}.rpt"
                    report = text(directory / name)
                    assert f"{delay.title()} at {corner} Process Corner" in report
                    letter = {"rise": "r", "fall": "f"}[edge]
                    assert re.search(rf"\b{letter}\s+link_clk \(OUT\)", report)
                    assert f"{hierarchy}/link_clock_{branch}_reg" in report and "LUT2" in report
                    phase = float(base.match(r"Source Clock:\s+([-\d.]+)ns", report)[1])
                    assert phase == static_phase
                    clock = "launch_unbuffered" if branch == "early" else "late_launch_unbuffered"
                    if branch_clocks is not None:
                        clock = re.escape(branch_clocks[branch])
                    launch = base.match(rf"\(clock {clock} rise edge\)\s+([-\d.]+)\s+([-\d.]+)", report)
                    assert float(launch[1]) == float(launch[2]) == 0.
                    values = re.findall(r"net \(fo=0\)\s+[-\d.]+\s+([-\d.]+)\s+link_clk\s*$", report, re.M)
                    assert len(values) == 1
                    arrival = float(values[0])
                    uncertainty = float(base.match(r"Clock Uncertainty:\s+([-\d.]+)ns", report)[1])
                    assert uncertainty > 0
                    effective = arrival+(uncertainty if delay == "max" else -uncertainty)
                    raw[edge, branch, delay] = effective
                    arrival_at_or = None
                    previous_arrival = None
                    for line in report.splitlines():
                        pair = re.search(r"\s(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(?:[rf]\s+)?\S", line)
                        if pair:
                            previous_arrival = float(pair[2])
                        if re.search(rf"\b{letter}\s+{re.escape(or_cell)}/I[01]\s*$", line):
                            assert arrival_at_or is None and previous_arrival is not None
                            arrival_at_or = previous_arrival
                    assert arrival_at_or is not None, (name, or_cell)
                    witnesses[f"{branch}/{delay}"] = dict(report=name, package_arrival_ns=arrival,
                        static_clock_phase_included_ns=phase, uncertainty_ns=uncertainty, effective_bound_ns=effective,
                        or_input_arrival_ns=arrival_at_or, or_input_interval_ns=[arrival_at_or-uncertainty, arrival_at_or+uncertainty])
                # A partial path need not retain the full path's min/max order
                # (MMCM compensation differs). Envelope both witnessed input
                # arrivals instead of treating each partial value as an extremum.
                at_or[edge, branch, "min"] = min(witnesses[f"{branch}/{d}"]["or_input_interval_ns"][0] for d in ("min", "max"))
                at_or[edge, branch, "max"] = max(witnesses[f"{branch}/{d}"]["or_input_interval_ns"][1] for d in ("min", "max"))
                assert at_or[edge, branch, "min"] <= at_or[edge, branch, "max"]
            # A monotonic OR rises at the first branch edge and falls at the
            # last. Combine complete correlated branch intervals conservatively;
            # do not assume their path delays preserve the requested ordering.
            combine = min if edge == "rise" else max
            offset = 0. if edge == "rise" else 3.
            low = combine(raw[edge, branch, "min"] for branch in ("early", "late"))-offset
            high = combine(raw[edge, branch, "max"] for branch in ("early", "late"))-offset
            assert low <= high
            results.append(dict(port="link_clk", corner=corner.upper(), edge=edge,
                internal_clock="paired related launch clocks", static_phase_included_ns=1.,
                nominal_extension_removed_ns=offset, min_or_hold_ns=low, max_or_setup_ns=high,
                combination="earliest branch" if edge == "rise" else "latest branch", witnesses=witnesses))
        overlap = min(20.+raw["fall", branch, "min"] for branch in ("early", "late"))-max(raw["rise", branch, "max"] for branch in ("early", "late"))
        low_gap = 40.+min(raw["rise", branch, "min"] for branch in ("early", "late"))-(20.+max(raw["fall", branch, "max"] for branch in ("early", "late")))
        or_overlap = min(20.+at_or["fall", branch, "min"] for branch in ("early", "late"))-max(at_or["rise", branch, "max"] for branch in ("early", "late"))
        or_gap = 40.+min(at_or["rise", branch, "min"] for branch in ("early", "late"))-(20.+max(at_or["fall", branch, "max"] for branch in ("early", "late")))
        assert min(overlap, low_gap, or_overlap, or_gap) > 0, (corner, overlap, low_gap, or_overlap, or_gap)
        for row in results[-2:]:
            row["glitch_screen"] = dict(minimum_both_high_overlap_ns=overlap, minimum_both_low_gap_ns=low_gap,
                or_input_minimum_both_high_overlap_ns=or_overlap, or_input_minimum_both_low_gap_ns=or_gap,
                or_input_method="Envelope both retained full-path partial arrivals plus/minus native uncertainty; screening bounds",
                early_branch_entirely_before_late=all(raw[e,"early","max"] < raw[e,"late","min"] for e in ("rise", "fall")),
                pulse_model="Both branch highs are 20ns at Q1; one monotonic OR, no disjoint high windows")
    assert len(results) == 4
    return results


def datasheet(directory, report, *, primary="clk_pl_0", sample=None, edges=None):
    def rows(section, wanted, edge, internal):
        result = []
        for line in section.splitlines():
            fields = [v.strip() for v in line.split("|")]
            if len(fields) < 9 or fields[1] not in wanted:
                continue
            assert fields[0] == primary and (fields[8] or primary) == internal
            assert fields[5] == fields[7] and fields[5] in {"FAST", "SLOW"}
            assert all(fields[i].endswith(f"({edge[0]})") for i in (4, 6))
            result.append(dict(port=fields[1], corner=fields[5], edge=edge,
                               max_or_setup_ns=float(fields[4].split()[0]), min_or_hold_ns=float(fields[6].split()[0])))
        assert len(result) == 2*len(wanted)
        assert {(r["port"], r["corner"]) for r in result} == {(p, c) for p in wanted for c in ("FAST", "SLOW")}
        return result
    inputs = report.split("Input Ports Setup/Hold", 1)[1].split("Output Ports Clock-to-out", 1)[0]
    outputs = report.split("Output Ports Clock-to-out", 1)[1].split("Setup between Clocks", 1)[0]
    return dict(forward_ports_by_corner=rows(outputs, base.FORWARD, "rise", primary),
                return_ports_by_corner=rows(inputs, base.RETURNS, "fall", sample or config(directory)["sample_clock"]),
                forwarded_clock_by_corner=[r for r in (edges or clock_edges(directory)) if r["edge"] == "rise"])


def phase_audit(directory, data):
    settings = config(directory)
    cells = table(directory / "sampler-cells.tsv")
    assert len(cells) == 10 and all(c["is_c_inverted"] in {"1", "true", "1'b1"} for c in cells)
    names = {c["name"] for c in cells}
    expected = {f"bridge/sampled_c2h_data_reg[{i}]" for i in range(8)} | {"bridge/sampled_h2c_ready_reg", "bridge/sampled_c2h_valid_reg"}
    assert names == expected
    rows = table(directory / "phase-timing.tsv")
    assert len(rows) == 20
    witnesses, indexed = {}, {}
    for row in rows:
        phase, kind, delay = (row[k] for k in ("phase", "kind", "delay"))
        assert phase in PHASES and float(row["shift_ns"]) == PHASES[phase]
        penalty = PHASES[phase] if (kind, delay) in {("internal", "max"), ("controls", "min")} else 0.
        assert float(row["extra_uncertainty_ns"]) == penalty
        report = text(directory / f"phase-{phase}-{kind}-{delay}.rpt")
        blocks = re.split(r"(?=Slack \()", report)[1:]
        assert len(blocks) == int(row["path_count"]) > 0
        slacks = []
        for block in blocks:
            slack = float(base.match(r"^Slack \(MET\)\s*:\s*([-\d.]+)ns", block)[1]); assert slack >= 0
            source = base.match(r"^\s*Source:\s*(\S+)", block)[1]
            destination = base.match(r"^\s*Destination:\s*(\S+)", block)[1]
            assert (source if kind == "internal" else destination).rsplit("/", 1)[0] in names
            assert abs(float(base.match(r"^\s*Requirement:\s*([-\d.]+)ns", block)[1])) == 5.
            assert block.count("ps/inst/PS8_i/PLCLK[0]") == 2 and "Prop_MMCM_CLKIN1_CLKOUT0" in block
            user = re.search(r"User Uncertainty\s+\(UU\):\s*([-\d.]+)ns", block)
            assert abs((float(user[1]) if user else 0.)-penalty) < .001
            assert float(base.match(r"Clock Uncertainty:\s*([-\d.]+)ns", block)[1])-penalty > 0
            slacks.append(slack)
        assert abs(min(slacks)-float(row["slack_ns"])) <= .0011
        indexed[phase, kind, delay] = min(slacks)
        witnesses[f"{phase}/{kind}/{delay}"] = dict(minimum_slack_ns=min(slacks), paths=len(slacks), additional_penalty_ns=penalty)
    assert len(indexed) == 20
    for kind in ("internal", "controls"):
        for delay in ("max", "min"):
            assert indexed["native", kind, delay] == indexed["zero", kind, delay]
            for phase, shift in PHASES.items():
                adverse = shift if (kind, delay) in {("internal", "max"), ("controls", "min")} else 0.
                assert abs(indexed[phase, kind, delay]-(indexed["native", kind, delay]-adverse)) <= .002
    launch = []
    expected_launch = {"bridge/predicted_link_clk_reg", "bridge/launch_reset_n_reg"}
    for row in table(directory / "launch-timing.tsv"):
        report = text(directory / f"launch-{row['kind']}-{row['delay']}.rpt")
        slacks = [float(x) for x in re.findall(r"Slack \(MET\)\s*:\s*([-\d.]+)ns", report)]
        assert len(slacks) == int(row["path_count"]) > 0 and min(slacks) >= 0 and "VIOLATED" not in report
        assert abs(min(slacks)-float(row["slack_ns"])) <= .0011
        coverage = []
        if row["kind"] == "launch":
            for block in re.split(r"(?=Slack \()", report)[1:]:
                source = base.match(r"^\s*Source:\s*(\S+)", block)[1].rsplit("/", 1)[0]
                endpoint = base.match(r"^\s*Destination:\s*(\S+)", block)[1]
                coverage.append((source, endpoint))
            assert {s for s, _ in coverage} == expected_launch, (row, coverage)
            output_cells = {"bridge/link_clock_early_reg", "bridge/link_clock_late_reg"}
            required = {(source, cell+"/"+pin) for source,pin in
                        (("bridge/predicted_link_clk_reg", "D"), ("bridge/launch_reset_n_reg", "CLR"))
                        for cell in output_cells}
            assert set(coverage) == required, (row, coverage)
            for block in re.split(r"(?=Slack \()", report)[1:]:
                endpoint = base.match(r"^\s*Destination:\s*(\S+)", block)[1]
                path_type = base.match(r"^\s*Path Type:\s*(.+)", block)[1]
                if endpoint.endswith("/CLR"):
                    assert ("Recovery" if row["delay"] == "max" else "Removal") in path_type
        launch.append(dict(row, minimum_slack_ns=min(slacks), source_endpoint_coverage=coverage))
    assert len(launch) == 4
    topology = table(directory / "launch-topology.tsv")
    assert len(topology) == 1 and topology[0]["init"] == "4'hE"
    assert topology[0]["early_source"] == "bridge/link_clock_early_reg/Q"
    assert topology[0]["late_source"] == "bridge/link_clock_late_reg/Q"
    return (dict(sample_offset_ns=7.5, sample_home_ns=6.5, relative_operating_steps=56,
                 runtime_phase_shift_ns=2.5, programmed_range_ns=[5.5, 7.5], verified=True),
            dict(mmcm=settings, cells=cells, phase_paths=witnesses, launch_paths=launch, launch_topology=topology))


def review(directory, previous):
    manifest = json.loads(text(directory / "input/prepare-manifest.json"))
    base.SOURCE_NAMES = set(manifest["sources"])
    base.STAGED_NAMES = set(manifest["generated"])
    result = base.review(directory, 1, extra_reports=EXTRA,
                         datasheet_parser=lambda s: datasheet(directory, s), sampler_auditor=phase_audit,
                         clock_verifier=lambda d, s: base.require(s.startswith("PASS: delayed clock inventory verified;"), "Clock inventory failed"))
    sources = {str(ROOT / p): h for p, h in result["source_sha256"].items()}
    sources.update({str(directory / p): h for p, h in result["artifacts_sha256"].items()})
    sources[str(Path(__file__).resolve())] = base.sha(Path(__file__).resolve())
    sources[str(ROOT / "hardware/targets/kr260-host/duty_launch.ps1")] = base.sha(ROOT / "hardware/targets/kr260-host/duty_launch.ps1")
    vm = json.loads(text(directory / "vm-build.json"))
    assert vm["exit_code"] == 0 and vm["programmed"] is False and vm["launcher_sha256"] == sources[str(ROOT / "hardware/targets/kr260-host/duty_launch.ps1")]
    sources[str(directory / "vm-build.json")] = base.sha(directory / "vm-build.json")
    if "implementation_parent" in manifest:
        parent = manifest["implementation_parent"]
        assert vm["mode"] == "REPORT_ONLY_REPLAY"
        for path, digest in parent["artifact_sha256"].items():
            assert base.sha(Path(path)) == digest, path
            sources[path] = digest
        prior = json.loads(text(Path(parent["directory"]) / "input/prepare-manifest.json"))
        assert all(prior["generated"][n] == h for n,h in manifest["generated"].items() if n != "bench_phase.tcl")
        replay = ROOT / "hardware/targets/kr260-host/duty_replay.tcl"
        assert base.sha(replay) == vm["replay_script_sha256"]
        sources[str(replay)] = base.sha(replay)
        assert base.sha(directory / "parent-impl.dcp") == vm["parent_impl_dcp_sha256"]
        for name in ("parent-impl.dcp", "implementation.log", "report-replay.log"):
            sources[str(directory / name)] = base.sha(directory / name)
        result["report_replay"] = dict(parent=parent, original_implementation_dcp_sha256=vm["parent_impl_dcp_sha256"],
                                        synthesized_sources_and_implementation_recipe_unchanged=True)
    programming = {}
    for name in ("host-test.bit", "host-test.ltx"):
        path = directory / name
        assert path.stat().st_size > 100
        digest = base.sha(path)
        sources[str(path)] = digest
        programming[name] = dict(bytes=path.stat().st_size, sha256=digest)
    for name, expected in manifest["sources"].items():
        assert base.sha(Path(manifest["source_snapshots"][name])) == expected
    pin_reference = (previous / "io.rpt") if previous else Path(__file__).parent / "pins/routed-io.json"
    old_io = routed_io(pin_reference) if previous else json.loads(pin_reference.read_text())
    new_io = verify_io(directory, old_io)
    sources[str(pin_reference)] = base.sha(pin_reference)
    data, edges = result["datasheet"], clock_edges(directory)
    clocks = {r["corner"]:r for r in edges if r["edge"] == "rise"}
    forward, returns = [], []
    for rows, dest in [(data["forward_ports_by_corner"], forward), (data["return_ports_by_corner"], returns)]:
        for r in rows:
            c = clocks[r["corner"]]
            row = dict(signal=r["port"], host_corner=r["corner"], clock_launch_min_ns=c["min_or_hold_ns"], clock_launch_max_ns=c["max_or_setup_ns"])
            if dest is forward:
                row.update(data_launch_min_ns=r["min_or_hold_ns"], data_launch_max_ns=r["max_or_setup_ns"])
            else:
                row.update(native_setup_ns=r["max_or_setup_ns"], native_hold_ns=r["min_or_hold_ns"])
            dest.append(row)
    boundary = dict(execution_status="complete", verdict="ROUTED_DUTY_HOST_BOUNDARY_EXTERNAL_COMPOSITION_REQUIRED",
                    candidate=dict(path=str(directory), tool=result["tool"], programmed=False, period_ns=40,
                                   target="ASIC; ECP5 keeps the original clock profile pending duty-aware timing"),
                    clock_schedule=dict(reference="clk_pl_0 100MHz rising edge", period_ns=40,
                                        high_ns=23, low_ns=17, forwarded_rise_base_ns=1, forwarded_fall_base_ns=24,
                                        static_forward_clock_delay_ns=1, static_delay_already_in_native_clock_to_out=True,
                                        native_return_sample_ns=5, selected_return_sample_ns=7.5, runtime_shift_applied_once_ns=2.5),
                    clock_waveform_ns=dict(period=40, high=23, low=17),
                    host_forward=forward, host_returns=returns, raw_host_clock=edges,
                    io_equivalence=dict(status="PASS", compared_ports=54, exact_properties=new_io, unchanged=old_io == new_io,
                                        irq_mode="polling_guard",
                                        previous=str(previous) if previous else None, old_report=str(pin_reference),
                                        new_report=str(directory / "io.rpt")),
                    reference_planes=dict(clock="Both branch bounds include their static+1/+4ns phases, package flight and native uncertainty; OR earliest-rise/latest-fall selection removes only the nominal3ns falling extension already represented by23/17"),
                    source_sha256=sources)
    for p, digest in sources.items(): assert base.sha(Path(p)) == digest, p
    result.update(status="DUTY_HOST_ROUTED_INTERNAL_TIMING_VERIFIED_NOT_PROGRAMMED", programmed=False,
                  realized_schedule_ns=boundary["clock_schedule"], io_equivalence=boundary["io_equivalence"], clock_edges=edges,
                  programming_artifacts=programming)
    result["limitations"] = [v for v in result["limitations"] if not v.startswith("No programming bitstream")]
    result["limitations"].append("Bitstream and debug probes are built but have not been programmed or tested on hardware.")
    (directory / "review.json").write_text(json.dumps(result, indent=2)+"\n")
    (directory / "host-boundary.json").write_text(json.dumps(boundary, indent=2)+"\n")
    print(json.dumps({k:result[k] for k in ("status", "internal_setup_slack_ns", "internal_hold_slack_ns", "pulse_width_slack_ns")}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--previous", type=Path, help="Optional native reference run with io.rpt; default uses the pinned routed pad inventory")
    args = parser.parse_args()
    review(args.directory.resolve(), args.previous.resolve() if args.previous else None)
