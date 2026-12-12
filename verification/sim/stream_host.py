"""Small cycle driver shared by engine and chip-pad integration tests."""

from typing import NamedTuple

from cocotb.triggers import ReadOnly, Timer

from model.stream_protocol import (
    LOAD_ACTIVATIONS, LOAD_WEIGHTS, RUN,
    activation_word, decode_reply, header, weight_word,
)


class Cycle(NamedTuple):
    input_accepted: bool
    output_byte: int | None
    input_ready: bool
    output_valid: bool


class Host:
    def __init__(self, dut, *, max_cycles=16384):
        self.dut = dut
        self.max_cycles = max_cycles
        self.initialized = False
        self.stalled_byte = None

    async def tick(self, *, word=None, receive=False, reset=False):
        """Drive on the low phase and sample transfers before the rising edge."""
        dut = self.dut
        await Timer(1, unit="ns")
        dut.clk.value = 0
        dut.rst_n.value = not reset
        dut.h2c_valid.value = word is not None
        dut.h2c_data.value = 0 if word is None else word
        dut.c2h_ready.value = receive
        await Timer(49, unit="ns")
        ready = bool(dut.h2c_ready.value) if self.initialized and not reset else False
        valid = bool(dut.c2h_valid.value) if self.initialized and not reset else False
        byte = int(dut.c2h_data.value) if valid else None
        if not reset and self.stalled_byte is not None:
            assert valid and byte == self.stalled_byte, "Response changed while stalled"
        if valid:
            assert not ready, "Input became ready before the response was consumed"
        self.stalled_byte = byte if valid and not receive else None
        sample = Cycle(word is not None and ready, byte if valid and receive else None, ready, valid)
        dut.clk.value = 1
        await Timer(50, unit="ns")
        await ReadOnly()
        self.initialized = True
        return sample

    async def reset(self):
        for _ in range(3):
            await self.tick(reset=True)
        # The pad wrapper may synchronize reset release; wait for its ready.
        for _ in range(self.max_cycles):
            sample = await self.tick()
            assert not sample.output_valid, "Reset left a response pending"
            if sample.input_ready:
                return
        raise TimeoutError("Input did not become ready after reset")

    async def send_word(self, word):
        for _ in range(self.max_cycles):
            if (await self.tick(word=word)).input_accepted:
                return
        raise TimeoutError(f"Input did not accept word 0x{word:08x}")

    async def receive_reply(self, *, stall_cycles=0):
        data = []
        for _ in range(5):
            for _ in range(stall_cycles):
                await self.tick()
            for _ in range(self.max_cycles):
                sample = await self.tick(receive=True)
                if sample.output_byte is not None:
                    data.append(sample.output_byte)
                    break
            else:
                raise TimeoutError(f"Response stopped after {len(data)} bytes")
        return decode_reply(data)

    async def load_words(self, opcode, words, *, rng=None, stall_cycles=0):
        words = list(words)
        await self.send_word(header(opcode, len(words)))
        for word in words:
            if rng is not None:
                for _ in range(rng.randrange(3)):
                    await self.tick()
            await self.send_word(word)
        return await self.receive_reply(stall_cycles=stall_cycles)

    async def load_activations(self, values, **options):
        return await self.load_words(LOAD_ACTIVATIONS, map(activation_word, values), **options)

    async def load_weights(self, values, **options):
        return await self.load_words(LOAD_WEIGHTS, map(weight_word, values), **options)

    async def run(self, length, *, stall_cycles=0):
        await self.send_word(header(RUN, length))
        return await self.receive_reply(stall_cycles=stall_cycles)
