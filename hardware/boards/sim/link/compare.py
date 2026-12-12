"""Compare fresh routed-board extraction and staged KR260 inputs with the retained link."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]

# The Rev 3 exerciser leaves the new stop-ready output open. The production
# Penzai bridge consumes it and requires its own routed timing review.
STOP_READY_RTL = {
    'stream_link_host.sv': '475d38dedfa2f7c56bc23804b0a47aa093515c9c8466823249118887f3a69da9',
    'kr260_link_test_top.sv': '88d2a3f23a186fed4b87b1776c7288c92fda378fd9777321133ec57c8c2aa1e6',
}


POLLING_INPUTS = {
    "expected-ports.tsv": "1a22c936f6aff708e35e8da0caeb2728f5bef82b3bef7e779afabf39acf9f99a",
    "kr260.tcl": "6123a57553d7f0a8ef2c734d841cc74ae7df873448ab2b83ae264d61961d145e",
    "kr260_link_test_top.sv": "a659f0d5d398a7a200c20e0baf0cae5293b182e4b4671f8b13b6c0ae7fd3834d",
    "pins.xdc": "126bc2444491304dfe10aade02612779422c374ab47d31db67a47874b300095f"
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def bit_payload(data):
    """Read the unsigned Xilinx .bit TLV header and return its configuration field."""
    pos = 2 + int.from_bytes(data[:2], 'big')
    if data[pos:pos + 2] != bytes([0, 1]):
        raise ValueError('Unrecognized Xilinx bitstream header')
    pos += 2
    for tag in b'abcde':
        if pos >= len(data) or data[pos] != tag:
            raise ValueError('Missing Xilinx bitstream field')
        width = 4 if tag == ord('e') else 2
        length = int.from_bytes(data[pos+1:pos+1+width], 'big')
        pos += 1 + width
        if pos + length > len(data):
            raise ValueError('Truncated Xilinx bitstream field')
        if tag == ord('e'):
            if pos + length != len(data) or length == 0:
                raise ValueError('Bad Xilinx configuration payload length')
            return data[pos:]
        pos += length


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())


def routed(directory, expected):
    result = json.loads((directory / 'review.json').read_text())
    boundary = json.loads((directory / 'host-boundary.json').read_text())
    if result['status'] != 'DUTY_HOST_ROUTED_INTERNAL_TIMING_VERIFIED_NOT_PROGRAMMED':
        raise ValueError('Run the full Vivado host review first')
    actual = {
        'configuration_payload_sha256': sha(bit_payload((directory / 'host-test.bit').read_bytes())),
        'probes_sha256': sha((directory / 'host-test.ltx').read_bytes()),
        'routed_io_sha256': canonical(boundary['io_equivalence']['exact_properties']),
        'boundary_sha256': {k: canonical(boundary[k]) for k in expected['boundary_sha256']},
        'implementation': {k: result[k] for k in expected['implementation']},
    }
    if actual != expected:
        raise ValueError('Fresh host programming payload, timing or I/O boundary differs from the retained link')
    return actual


def check_polling_routes(current):
    # Ignore nondeterministic ordering of KiCad's raw connected-item lists.
    for key, expected in (
        ('motherboard_graphs', '76df354b0cdf23bb0212f72438e79827dc47232a7dbe5f207d0cbd048da3efb1'),
        ('module_graphs', '1222956b77f760b8bcc4f1ed4a2d6f2e948ae0e6e81d9e4f92e8a6457fc6a48e'),
    ):
        fields = ('terminals', 'nodes', 'reduced_edges', 'contact_patches', 'copper_thickness_mm')
        if canonical({n: {f: g[f] for f in fields} for n, g in current[key].items()}) != expected:
            raise ValueError(f'{key} changed since the polling study. Recheck the affected channels.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--geometry', type=Path, default=ROOT / 'build/boards/geometry/native.json')
    parser.add_argument('--host', type=Path, required=True)
    parser.add_argument('--routed', action='store_true', help='Also compare a fresh reviewed Vivado implementation and programming payload')
    parser.add_argument('--summary', type=Path, help='Optional output identity record')
    args = parser.parse_args()
    if args.summary:
        args.summary.unlink(missing_ok=True)
    pinned = json.loads((HERE / 'retained-sherry.json').read_text())
    current = json.loads(args.geometry.read_text())
    for key, digest in pinned['canonical_geometry_sha256'].items():
        if key in ('motherboard_graphs', 'module_graphs'):
            # Raw KiCad GetConnectedTracks() UUID list order varies across processes; the derived
            # electrical segment tables (forward, returns, hosts, host_returns) and metadata are
            # checked byte-for-byte below.
            continue
        if canonical(current[key]) != digest:
            raise ValueError(f'{key} changed from the retained Sherry study')
    polling = 'HOST_guard' in current['motherboard_graphs']
    count = 154 if polling else 150
    if len(current['module_graphs']) != 52 or len(current['motherboard_graphs']) != count:
        raise ValueError('Extracted link network count changed')
    parts = current['footprints']
    if parts['R97']['value'] != '47':
        raise ValueError('Module IRQ damping changed')
    if polling:
        check_polling_routes(current)
        if 'R80' in parts or parts['R126']['value'] != '2.2k' or len(current['shunts']) != 3:
            raise ValueError('Check guard isolation and data terminations')
    elif parts['R80']['value'] != '0':
        raise ValueError('Legacy IRQ damping changed')
    manifest = json.loads((args.host / 'input' / 'prepare-manifest.json').read_text())
    is_rev3 = (manifest.get('profile') == 'profile2-rev3-matrix-25mhz')
    rtl = {**STOP_READY_RTL, **POLLING_INPUTS} if polling else STOP_READY_RTL
    stop_ready = is_rev3 and all(sha((args.host / 'input' / name).read_bytes()) == digest
                                 for name, digest in rtl.items())
    expected_inputs = dict(pinned['host_inputs_sha256'])
    if stop_ready:
        expected_inputs.update(rtl)
    if polling and not stop_ready:
        raise ValueError('Stage the polling host with AB14 driven low for the guard board')
    for name, expected in expected_inputs.items():
        if is_rev3 and name in ('link_test_engine.sv', 'prepare-manifest.json'):
            continue
        if sha((args.host / 'input' / name).read_bytes()) != expected:
            raise ValueError(f'Staged KR260 input differs: {name}')
    if not is_rev3 and sha((args.host / 'vectors.json').read_bytes()) != pinned['vectors_sha256']:
        raise ValueError('CRC-protected host stimulus changed')
    checks = {
        'polling_guard': polling,
        'geometry_sha256': sha(args.geometry.read_bytes()),
        'host_profile': manifest.get('profile'),
        'common_host_inputs_match': not stop_ready,
        'stop_ready_exerciser': stop_ready,
        'host_inputs_and_vectors_match': None if is_rev3 else True,
    }
    if args.routed:
        if polling:
            raise ValueError('Polling output differs from the frozen IRQ input. Use bridge_review.py on the new route.')
        checks['routed_host'] = routed(args.host, pinned['routed_host'])
        print('Matched the exact FPGA configuration payload, debug probes, physical I/O, route count and timing boundaries.')
    if args.summary:
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        args.summary.write_text(json.dumps(checks, indent=2) + '\n')
    print(f'Checked 52 module and {count} motherboard networks against the selected host profile.')
    if polling:
        print('Polling guard on J21.11. Recheck D17–19 and the guard with the routed FPGA skews.')
        return
    if stop_ready:
        print('Matched the Rev 3 stop-ready exerciser. Its two RTL files differ from the frozen host.')
    if is_rev3:
        print('Rev 3 engine and vectors differ from the reference. Recheck timing with the routed host and ASIC.')
    else:
        print('Reference engine and stimulus match.')
    print('Populated R80 is 0 ohms. The IRQ clamp finding remains open.')


if __name__ == '__main__':
    main()
