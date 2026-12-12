"""Wire encoding for the CRC-protected, one-command memory-transfer contract.

This module has no transport state. A caller must verify ACCEPT before queueing
WRITE data and verify the full terminal response before starting another request.
IntegrityError, malformed responses, BAD_CRC and COMPUTE_FAULT require coordinated
link reset. Version 1 remains the default. Current compute images accept version
2; matrix-capable images also advertise their arithmetic modes through V3 INFO.
"""

INFO, READ, WRITE, RUN = 0, 1, 2, 3
COPY = 1
CAP_COPY = 1
JOB_RECORD_WORDS = 4
MATMUL = 2
CAP_MATMUL = 2
BLOCK_SCALE = 3
CAP_BLOCK_SCALE = 4
CAP_SHERRY34 = 8
MATMUL_JOB_RECORD_WORDS = 8
MATMUL_LAYOUT = 1
MATMUL_CAPACITY = 16384
MATMUL_MAX_DIMENSIONS = 16 | (64 << 8) | (128 << 16)
ACCEPT, DONE = 0x00, 0x01
BAD_HEADER, BAD_ARGUMENT, OUT_OF_RANGE, BAD_CRC, COMPUTE_FAULT = 0x80, 0x81, 0x82, 0x83, 0x84
STATUSES = frozenset((ACCEPT, DONE, BAD_HEADER, BAD_ARGUMENT, OUT_OF_RANGE, BAD_CRC, COMPUTE_FAULT))


class ProtocolError(ValueError):
    """A received frame is malformed or inappropriate for its current phase."""


class IntegrityError(ProtocolError):
    """A received CRC does not match the protected bytes."""


def _uint32(value):
    if type(value) is not int:
        raise TypeError("word must be an integer")
    if not 0 <= value <= 0xffffffff:
        raise ValueError("word must fit 32 unsigned bits")
    return value


def _bytes(data):
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data)
    if isinstance(data, (str, int)):
        raise TypeError("expected bytes or an iterable of byte integers")
    values = tuple(data)
    if any(type(value) is not int or not 0 <= value <= 255 for value in values):
        raise ValueError("each byte must be an integer from 0 through 255")
    return bytes(values)


def crc32c(data):
    """Reference polynomial division, MSB first with explicit reflection.

    Deliberately independent of the RTL's reflected shift/XOR implementation.
    CRC-32C: poly=1edc6f41, init=xorout=ffffffff, refin=refout=True.
    """
    crc = 0xffffffff
    for byte in _bytes(data):
        reflected = int(f"{byte:08b}"[::-1], 2)
        crc ^= reflected << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1edc6f41 if crc & 0x80000000 else 0)) & 0xffffffff
    return int(f"{crc:032b}"[::-1], 2) ^ 0xffffffff


def words_to_bytes(words):
    return b"".join(_uint32(word).to_bytes(4, "little") for word in words)


def bytes_to_words(data):
    data = _bytes(data)
    if len(data) % 4:
        raise ValueError("word data must contain a multiple of four bytes")
    return [int.from_bytes(data[i:i + 4], "little") for i in range(0, len(data), 4)]


def request(opcode, address=0, length=0, *, version=1):
    """Encode a structurally valid header; device limits come from INFO."""
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError("unsupported protocol version")
    if type(opcode) is not int or opcode not in (INFO, READ, WRITE, RUN) or (opcode == RUN and version == 1):
        raise ValueError("unknown opcode")
    _uint32(address)
    _uint32(length)
    if opcode == INFO:
        if address or length:
            raise ValueError("INFO requires zero address and length")
    elif opcode == RUN:
        job_words = JOB_RECORD_WORDS if version == 2 else MATMUL_JOB_RECORD_WORDS
        if address != 0 or length != job_words * 4:
            raise ValueError(f"V{version} RUN requires address zero and a {job_words * 4}-byte job record")
    elif address % 4 or length < 4 or length % 4 or length > 0x100000000 - address:
        raise ValueError("memory ranges must be nonempty, aligned and not wrap")
    words = [0x4d000000 | (version << 16) | (opcode << 8), address, length]
    return words + [crc32c(words_to_bytes(words))]


def encode_write_data(data):
    data = _bytes(data)
    if len(data) < 4 or len(data) % 4:
        raise ValueError("WRITE data must contain a positive multiple of four bytes")
    return bytes_to_words(data) + [crc32c(data)]


def encode_copy_job(source, destination, word_count, *, capacity=None):
    """Encode COPY's fixed record plus CRC; send only after RUN's valid ACCEPT.

    This validates structure/ranges, not whether source bytes were initialized.
    The host must have verified successful loads of every source byte first.
    """
    for value in (source, destination, word_count):
        _uint32(value)
    length = word_count * 4
    if source % 4 or destination % 4 or word_count == 0:
        raise ValueError("COPY requires aligned addresses and a nonzero word count")
    limit = 0x100000000
    if capacity is not None:
        _uint32(capacity)
        if capacity == 0 or capacity % 4:
            raise ValueError("capacity must be a positive aligned byte count")
        limit = capacity
    if source >= limit or destination >= limit or length > limit - max(source, destination):
        raise ValueError("COPY range exceeds address space or memory capacity")
    if abs(source - destination) < length:
        raise ValueError("COPY source and destination must not overlap")
    words = [COPY, source, destination, word_count]
    return words + [crc32c(words_to_bytes(words))]


def _checked_frame(frame, payload_length):
    frame = _bytes(frame)
    if len(frame) != payload_length + 4:
        raise ProtocolError(f"expected {payload_length + 4} frame bytes, received {len(frame)}")
    payload = frame[:-4]
    if crc32c(payload) != int.from_bytes(frame[-4:], "little"):
        raise IntegrityError("CRC-32C mismatch; reset the link")
    return payload


def decode_status(frame, *, expected=None, version=1):
    """Verify the entire five-byte status before exposing or interpreting it."""
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError("unsupported protocol version")
    status = _checked_frame(frame, 1)[0]
    if status not in STATUSES or (version == 1 and status == COMPUTE_FAULT):
        raise ProtocolError(f"unknown status 0x{status:02x}")
    if expected is not None and status != expected:
        raise ProtocolError(f"expected status 0x{expected:02x}, received 0x{status:02x}")
    return status


def decode_data(frame, length):
    _uint32(length)
    if length < 4 or length % 4:
        raise ValueError("data length must be a positive multiple of four")
    return _checked_frame(frame, length)


def decode_info(frame, *, version=1):
    """Return trusted capacity and block limits only after CRC and field checks."""
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError("unsupported protocol version")
    values = bytes_to_words(decode_data(frame, {1: 8, 2: 16, 3: 32}[version]))
    capacity, maximum = values[:2]
    if capacity == 0 or maximum == 0 or capacity % 4 or maximum % 4 or maximum > capacity:
        raise ProtocolError("invalid memory capabilities")
    if version == 2:
        capabilities, job_words = values[2:]
        if capabilities != CAP_COPY or job_words != JOB_RECORD_WORDS:
            raise ProtocolError("unsupported compute capabilities or job record")
        return capacity, maximum, capabilities, job_words
    if version == 3:
        capabilities, job_words, layout, dimensions, lanes, reserved = values[2:]
        profiles = (CAP_MATMUL, CAP_MATMUL | CAP_BLOCK_SCALE, CAP_MATMUL | CAP_BLOCK_SCALE | CAP_SHERRY34)
        if (capacity != MATMUL_CAPACITY or capabilities not in profiles or
                (capabilities & CAP_BLOCK_SCALE and lanes != 32) or
                job_words != MATMUL_JOB_RECORD_WORDS or layout != MATMUL_LAYOUT or
                dimensions != MATMUL_MAX_DIMENSIONS or lanes not in (16, 32) or reserved != 0):
            raise ProtocolError("unsupported matrix capabilities or layout profile")
        return tuple(values)
    return capacity, maximum
