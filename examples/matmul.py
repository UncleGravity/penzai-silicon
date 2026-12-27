"""One row times sixteen columns. Run with python3 -m examples.matmul."""

from struct import unpack_from

from verification.reference import fp32_matmul as chip


def example():
    job = chip.FP32Descriptor(m=1, n=16, k=64, wformat=chip.WFORMAT_Q2_0,
                              wscale_group=chip.WSCALE_K64)
    # Each lane sees two blocks. In the first, lane j adds j+1 twos.
    # In the second, every lane subtracts eight ones. All other weights are 0.
    x = [2] * 32 + [1] * 32
    w = [[int(k <= j) - int(32 <= k < 40) for j in range(job.n)] for k in range(job.k)]
    sx = [0.5, 0.25]
    sw = [0.5] * job.n
    writes = {
        chip.BANK0_BASE: chip.pack_weights(w, job.wformat),
        chip.X_BASE: chip.pack_inputs_int8([x]),
        chip.SW_BASE: chip.pack_fp16_scales([sw]),
        chip.SX_BASE: chip.pack_fp16_scales([sx]),
    }
    ram = bytearray(chip.PROFILE2_CAPACITY)
    for addr, data in writes.items():
        ram[addr:addr + len(data)] = data
    chip.execute_tile(ram, job)
    y = unpack_from("<16f", ram, chip.Y_BASE)
    assert y == tuple(0.5 * j - 0.5 for j in range(job.n))
    return job, writes, y


if __name__ == "__main__":
    job, writes, y = example()
    for addr, data in writes.items():
        print(f"WRITE  0x{addr:04x}  {len(data):3} bytes")
    print("RUN   ", *(f"{v:08x}" for v in job.encode_words()))
    print("WAIT   expect DONE before reading results")
    print(f"READ   0x{chip.Y_BASE:04x}   {4 * len(y)} bytes")
    print("FP32  ", *y)
