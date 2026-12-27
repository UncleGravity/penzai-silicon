"""Check the cocotb reports shared by the chip and KR260 benches."""

import xml.etree.ElementTree as ET


def check_results(path, required_tests):
    """Require each expected test exactly once, with no failures or skips."""
    cases = ET.parse(path).getroot().findall(".//testcase")
    names = [case.get("name") for case in cases]
    if len(names) != len(required_tests) or set(names) != required_tests:
        raise RuntimeError(f"Required tests did not all run: {names}")
    if any(case.find(tag) is not None for case in cases for tag in ("failure", "error", "skipped")):
        raise RuntimeError("Simulation report contains a failed, errored, or skipped test")
    return len(cases)
