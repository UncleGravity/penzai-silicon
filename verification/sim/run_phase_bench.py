#!/usr/bin/env python3
"""Test bench phase controls/top with a digital MMCM response model."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'verification/sim'))
from run import check_results

TESTS = {'phase_steps_and_capture', 'phase_interlocks_and_recovery', 'phase_timeouts'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--quarter-cycles', type=int, choices=(1, 25), action='append')
    parser.add_argument('--output', type=Path, default=ROOT/'build/tests/phase-bench')
    args = parser.parse_args()
    sources = [ROOT / name for name in (
        'hardware/targets/kr260-host/rtl/kr260_sample_clock.sv', 'hardware/targets/kr260-host/rtl/kr260_link_test_top.sv',
        'hardware/targets/kr260-host/rtl/link_test_engine.sv', 'hardware/targets/kr260-host/rtl/stream_link_host.sv',
        'verification/sim/phase_bench_tb.sv')]
    inputs = sources + [Path(__file__), ROOT/'verification/sim/test_phase_bench.py', ROOT/'verification/sim/run.py']
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    args.output.mkdir(parents=True, exist_ok=True)
    result = {'status': 'RUNNING', 'source_sha256': hashes, 'runs': [],
              'scope': 'Digital phase sequencing and sampler checks; no MMCM analog/jitter/STA claim.'}
    try:
        for quarter in args.quarter_cycles or [1, 25]:
            output = (args.output/f'q{quarter}').resolve()
            output.mkdir(parents=True, exist_ok=True)
            runner = get_runner('icarus')
            runner.build(sources=sources, hdl_toplevel='phase_bench_tb',
                         defines={'HOST_PHASE_SWEEP': True},
                         parameters={'QUARTER_CYCLES': quarter},
                         build_dir=output/'sim_build', always=True)
            runner.test(hdl_toplevel='phase_bench_tb', test_module='test_phase_bench',
                        build_dir=output/'sim_build', test_dir=output,
                        results_xml=str(output/'results.xml'),
                        extra_env={'TEST_QUARTER_CYCLES': str(quarter)}, seed=1)
            count = check_results(output/'results.xml', TESTS)
            result['runs'].append({'quarter_cycles': quarter, 'tests_passed': count})
        assert hashes == {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
        result['status'] = 'PASS'
    except BaseException as error:
        result['status'] = 'FAIL'
        result['error'] = str(error)
        raise
    finally:
        (args.output/'review.json').write_text(json.dumps(result, indent=2)+'\n')


if __name__ == '__main__':
    main()
