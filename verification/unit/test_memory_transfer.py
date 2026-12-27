"""Independent known vectors and corrupt-frame checks for the host wire codec."""

import unittest

from verification.reference.memory_transfer import (
    ACCEPT, BAD_CRC, COMPUTE_FAULT, DONE, INFO, READ, RUN, WRITE, IntegrityError, ProtocolError,
    bytes_to_words, crc32c, decode_data, decode_info, decode_status,
    encode_copy_job, encode_write_data, request, words_to_bytes,
)


class MemoryTransferTests(unittest.TestCase):
    def test_published_crc_vectors(self):
        for data, expected in (
            (b"", 0), (b"123456789", 0xe3069283),
            (bytes(32), 0x8a9136aa), (bytes([255]) * 32, 0x62a8ab43),
            (bytes(range(32)), 0x46dd794e),
        ):
            with self.subTest(data=data):
                self.assertEqual(crc32c(data), expected)

    def test_contract_examples(self):
        self.assertEqual(request(INFO), [0x4d010000, 0, 0, 0xa3761199])
        self.assertEqual(request(WRITE, 16, 8), [0x4d010200, 16, 8, 0xfa4be2b8])
        self.assertEqual(request(READ, 16, 8), [0x4d010100, 16, 8, 0x46358c0a])
        payload = bytes.fromhex("11 22 33 44 55 66 77 88")
        self.assertEqual(encode_write_data(payload), [0x44332211, 0x88776655, 0xd441a37d])
        self.assertEqual(decode_status(bytes.fromhex("00 51 53 7d 52")), ACCEPT)
        self.assertEqual(decode_status(bytes.fromhex("01 52 d0 16 a0")), DONE)
        self.assertEqual(decode_status(bytes.fromhex("83 dd 9b db c3")), BAD_CRC)
        self.assertEqual(decode_data(payload + bytes.fromhex("7d a3 41 d4"), 8), payload)
        self.assertEqual(decode_info(bytes.fromhex("00 04 00 00 00 01 00 00 25 e5 89 8c")), (1024, 256))

    def test_corruption_is_rejected_before_status_or_data_use(self):
        frames = (
            (bytes.fromhex("00 51 53 7d 52"), decode_status),
            (bytes.fromhex("80 29 68 8b d0"), decode_status),
            (bytes.fromhex("00 04 00 00 00 01 00 00 25 e5 89 8c"), decode_info),
            (bytes.fromhex("11 22 33 44 55 66 77 88 7d a3 41 d4"), lambda f: decode_data(f, 8)),
        )
        for frame, decode in frames:
            for bit in range(len(frame) * 8):
                damaged = bytearray(frame)
                damaged[bit // 8] ^= 1 << (bit % 8)
                with self.subTest(frame=frame.hex(), bit=bit), self.assertRaises(IntegrityError):
                    decode(damaged)

    def test_malformed_and_unexpected_responses(self):
        accept = bytes.fromhex("00 51 53 7d 52")
        for frame in (b"", accept[:-1], accept + b"\x00"):
            with self.assertRaises(ProtocolError):
                decode_status(frame)
        with self.assertRaises(ProtocolError):
            decode_status(accept, expected=DONE)
        unknown = b"\x02"
        with self.assertRaises(ProtocolError):
            decode_status(unknown + crc32c(unknown).to_bytes(4, "little"))
        for values in ((0, 4), (4, 0), (5, 4), (8, 6), (4, 8)):
            data = words_to_bytes(values)
            with self.assertRaises(ProtocolError):
                decode_info(data + crc32c(data).to_bytes(4, "little"))

    def test_invalid_requests_and_word_packing(self):
        for args in ((3, 0, 0), (INFO, 4, 0), (INFO, 0, 4), (READ, 1, 4),
                     (WRITE, 0, 0), (READ, 0, 5), (READ, 0xfffffffc, 8)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                request(*args)
        for value in (-1, 1 << 32):
            with self.assertRaises(ValueError):
                words_to_bytes([value])
        for value in (True, 1.0, "1"):
            with self.assertRaises(TypeError):
                words_to_bytes([value])
        for data in (b"", b"a", bytes(7)):
            with self.assertRaises(ValueError):
                encode_write_data(data)
        for data in (b"a", bytes(7)):
            with self.assertRaises(ValueError):
                bytes_to_words(data)
        words = [0, 0x01234567, 0x89abcdef, 0xffffffff]
        self.assertEqual(bytes_to_words(words_to_bytes(words)), words)

    def test_compute_version_and_fixed_record(self):
        # Constants cross-checked with the reflected Castagnoli recurrence,
        # independently of this codec's MSB-first polynomial division.
        self.assertEqual(request(INFO, version=2), [0x4d020000, 0, 0, 0xfb60eb87])
        self.assertEqual(request(RUN, 0, 16, version=2), [0x4d020300, 0, 16, 0xae7a3408])
        self.assertEqual(encode_copy_job(0, 256, 8, capacity=2048), [1, 0, 256, 8, 0x2e3bd83a])
        data = words_to_bytes([2048, 256, 1, 4])
        self.assertEqual(decode_info(data + crc32c(data).to_bytes(4, "little"), version=2),
                         (2048, 256, 1, 4))
        fault = bytes([COMPUTE_FAULT])
        fault_frame = fault + crc32c(fault).to_bytes(4, "little")
        self.assertEqual(decode_status(fault_frame, version=2), COMPUTE_FAULT)
        with self.assertRaises(ProtocolError):
            decode_status(fault_frame)
        with self.assertRaises(ValueError):
            request(RUN, 0, 16)
        for version in (0, 4, True, "2"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                request(INFO, version=version)
        for address, length in ((4, 16), (0, 0), (0, 20)):
            with self.assertRaises(ValueError):
                request(RUN, address, length, version=2)

    def test_compute_job_bounds_and_capability_rejections(self):
        for source, destination, count in (
            (0, 256, 0), (1, 256, 1), (0, 257, 1), (0, 0, 1),
            (0, 4, 2), (4, 0, 2), (0, 2048, 1), (2044, 0, 2),
            (0, 256, 0x40000000), (0xfffffffc, 0, 2),
        ):
            with self.subTest(source=source, destination=destination, count=count), self.assertRaises(ValueError):
                encode_copy_job(source, destination, count, capacity=2048)
        # Adjacent regions and the last word are valid, with either address order.
        for source, destination, count in ((0, 4, 1), (4, 0, 1), (0, 2044, 1)):
            self.assertEqual(encode_copy_job(source, destination, count, capacity=2048)[:4],
                             [1, source, destination, count])
        for capabilities, record_words in ((0, 4), (2, 4), (1, 0), (1, 5)):
            data = words_to_bytes([2048, 256, capabilities, record_words])
            with self.assertRaises(ProtocolError):
                decode_info(data + crc32c(data).to_bytes(4, "little"), version=2)
        info = words_to_bytes([2048, 256, 1, 4])
        frame = info + crc32c(info).to_bytes(4, "little")
        for bit in range(len(frame) * 8):
            damaged = bytearray(frame)
            damaged[bit // 8] ^= 1 << (bit % 8)
            with self.subTest(bit=bit), self.assertRaises(IntegrityError):
                decode_info(damaged, version=2)


    def test_matrix_version_keeps_legacy_records_distinct(self):
        # Independently checked with the reflected Castagnoli recurrence.
        self.assertEqual(request(INFO, version=3), [0x4d030000, 0, 0, 0x30369022])
        self.assertEqual(request(RUN, 0, 32, version=3), [0x4d030300, 0, 32, 0x5b6dea1b])
        for version, length in ((2, 32), (3, 16), (3, 0), (3, 36)):
            with self.subTest(version=version, length=length), self.assertRaises(ValueError):
                request(RUN, 0, length, version=version)
        with self.assertRaises(ValueError):
            request(RUN, 4, 32, version=3)
        data = words_to_bytes([16384, 256, 2, 8, 1, 0x00804010, 16, 0])
        frame = data + bytes.fromhex("28 65 d8 38")
        self.assertEqual(decode_info(frame, version=3),
                         (16384, 256, 2, 8, 1, 0x00804010, 16, 0))
        with self.assertRaises(ProtocolError):
            decode_info(frame, version=2)
        fault = bytes([COMPUTE_FAULT])
        self.assertEqual(decode_status(fault + crc32c(fault).to_bytes(4, "little"), version=3),
                         COMPUTE_FAULT)

    def test_optional_exact_capability(self):
        words = [16384, 256, 6, 8, 1, 0x00804010, 32, 0]
        payload = words_to_bytes(words)
        self.assertEqual(decode_info(payload + crc32c(payload).to_bytes(4, 'little'), version=3),
                         tuple(words))
        words[6] = 16
        payload = words_to_bytes(words)
        with self.assertRaises(ProtocolError):
            decode_info(payload + crc32c(payload).to_bytes(4, 'little'), version=3)

    def test_matrix_info_checks_profile_and_every_crc_bit(self):
        words = [16384, 256, 2, 8, 1, 0x00804010, 32, 0]
        payload = words_to_bytes(words)
        frame = payload + bytes.fromhex("05 09 ae b1")
        self.assertEqual(decode_info(frame, version=3), tuple(words))
        for bit in range(len(frame) * 8):
            damaged = bytearray(frame)
            damaged[bit // 8] ^= 1 << (bit % 8)
            with self.subTest(bit=bit), self.assertRaises(IntegrityError):
                decode_info(damaged, version=3)
        for field, value in ((0, 8192), (1, 16388), (2, 1), (2, 3), (3, 4),
                             (4, 0), (5, 0x00804011), (6, 0), (6, 64), (7, 1)):
            altered = words.copy()
            altered[field] = value
            data = words_to_bytes(altered)
            with self.subTest(field=field, value=value), self.assertRaises(ProtocolError):
                decode_info(data + crc32c(data).to_bytes(4, "little"), version=3)

    def test_sherry_discovery(self):
        def check(caps, lanes):
            payload = words_to_bytes([16384, 256, caps, 8, 1, 0x00804010, lanes, 0])
            return decode_info(payload + crc32c(payload).to_bytes(4, "little"), version=3)

        self.assertEqual(check(14, 32)[2], 14)
        for caps, lanes in ((14, 16), (10, 32), (22, 32)):
            with self.assertRaises(ProtocolError):
                check(caps, lanes)


if __name__ == "__main__":
    unittest.main()
