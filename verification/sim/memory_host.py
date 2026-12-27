"""Cycle driver and delayed word-memory fixture for the reusable controller.

The same host operations exercise a direct controller with Python memory, or a
memory_endpoint with its real RTL backend (MEMORY_BACKEND=internal).
"""

import os
import random
from collections import deque
from typing import NamedTuple

from cocotb.triggers import ReadOnly, Timer

from verification.reference.memory_transfer import (
    ACCEPT, DONE, INFO, READ, WRITE, decode_data, decode_info, decode_status,
    encode_write_data, request,
)


class Cycle(NamedTuple):
    input_accepted: bool
    output_byte: int | None
    input_ready: bool
    output_valid: bool


class WordMemory:
    """Independent bytearray with ordered, overlapping 32-bit operations."""

    def __init__(self, dut, *, seed=1, capacity=2048):
        self.dut = dut
        self.data = bytearray(capacity)
        self.rng = random.Random(seed)
        self.pending = deque()
        self.cycle = 0
        self.min_latency, self.max_latency = 1, 7
        self.ready_probability = 0.7
        self.blocked_cycles = 0

    def prepare(self, reset):
        dut = self.dut
        dut.mem_rsp_valid.value = 0
        dut.mem_rdata.value = 0
        self.cycle += 1
        if reset:
            self.pending.clear()
            dut.mem_ready.value = 0
            return
        if self.pending and self.pending[0][0] <= self.cycle:
            _, (write, address, data) = self.pending.popleft()
            if write:
                self.data[address:address + 4] = data.to_bytes(4, "little")
            else:
                dut.mem_rdata.value = int.from_bytes(self.data[address:address + 4], "little")
            dut.mem_rsp_valid.value = 1
        dut.mem_ready.value = self.blocked_cycles == 0 and self.rng.random() < self.ready_probability
        self.blocked_cycles = max(0, self.blocked_cycles - 1)

    def accept(self, operation):
        _, address, _ = operation
        assert address % 4 == 0 and 0 <= address <= len(self.data) - 4, "Invalid memory word address"
        due = self.cycle + self.rng.randint(self.min_latency, self.max_latency)
        self.pending.append((due, operation))


class MemoryHost:
    # The last nanosecond of each high phase is spent leaving ReadOnly
    # at the beginning of the next tick.
    low_ns = 49
    high_ns = 51
    hold_last_tx = False

    def __init__(self, dut, *, seed=1, max_cycles=32768):
        self.dut = dut
        self.endpoint = (dut if hasattr(dut, "frontend") else
                         dut.module_board.core.memory if hasattr(dut, "module_board") else
                         dut.chip.i_chip_core.memory if hasattr(dut, "chip") else None)
        self.buffered_input = deque()
        self.input_cycles = []
        self.max_cycles = max_cycles
        self.expected_info = (int(os.getenv("MEMORY_CAPACITY", "2048")), 256)
        self.backend = (WordMemory(dut, seed=seed, capacity=self.expected_info[0])
                        if os.getenv("MEMORY_BACKEND", "external") == "external" else None)
        self.cycles = 0
        self.stalled_byte = None
        self.stalled_word = None
        self.stalled_memory = None
        self.last_outputs = None
        self.pending_memory = deque()
        self.max_pending_memory = 0
        self.memory_stall_cycles = 0
        self.input_stall_cycles = 0
        self.operations = []
        self.completions = []
        self.done_after = None
        self.capacity = None
        self.maximum = None

    def _outputs(self):
        dut = self.dut
        valid = int(dut.c2h_valid.value)
        data = dut.c2h_data.value
        # Before reset settles only a valid response is required to be defined.
        assert data.is_resolvable or not valid, "Undefined data in a valid response"
        return (int(dut.h2c_ready.value), valid,
                int(data) if data.is_resolvable else 0, int(dut.irq.value))

    async def tick(self, *, word=None, receive=False, reset=False, require_irq=False,
                   require_committed=False):
        """Drive one clock period and sample the handshake before the rising edge."""
        dut = self.dut
        await Timer(1, unit="ns")
        dut.clk.value = 0
        dut.rst_n.value = not reset
        dut.h2c_valid.value = word is not None
        # The KR260 register keeps its last accepted word across idle cycles.
        if word is not None or reset or not self.hold_last_tx:
            dut.h2c_data.value = 0 if word is None else word
        dut.c2h_ready.value = receive
        if self.backend is not None:
            self.backend.prepare(reset)
        await Timer(self.low_ns, unit="ns")
        outputs = self._outputs()
        ready, valid, data, irq = outputs
        if reset:
            assert not ready and not valid and not irq, "Handshake active during reset"
            self.buffered_input.clear()
            self.stalled_byte = self.stalled_word = None
            self.stalled_memory = None
            self.pending_memory.clear()
        else:
            if self.last_outputs is not None:
                assert outputs == self.last_outputs, "Board output changed between rising edges"
            if self.stalled_byte is not None:
                assert valid and data == self.stalled_byte, "Response changed while stalled"
            if self.stalled_word is not None:
                assert word == self.stalled_word, "Host withdrew a stalled input word"
            if valid:
                assert irq, "Valid response without IRQ"
                assert not ready, "Input ready during response"
            if require_irq:
                assert irq, "IRQ dropped before the response finished"
            if self.endpoint is not None:
                controller = self.endpoint.controller
                if int(controller.h2c_valid.value):
                    assert self.buffered_input, "Controller bypassed the registered input boundary"
                    assert int(controller.h2c_data.value) == self.buffered_input[0], \
                        "Ingress reordered or changed a queued input word"
                    if int(controller.h2c_ready.value):
                        self.buffered_input.popleft()
                if word is not None and ready:
                    self.buffered_input.append(word)
                assert len(self.buffered_input) <= 2, "Ingress overflowed its two slots"
            if word is not None and ready:
                self.input_cycles.append(self.cycles)
            self.stalled_byte = data if valid and not receive else None
            self.stalled_word = word if word is not None and not ready else None
            self.input_stall_cycles += word is not None and not ready
            memory_valid, memory_ready = bool(dut.mem_valid.value), bool(dut.mem_ready.value)
            operation = None
            if memory_valid:
                write = bool(dut.mem_write.value)
                operation = (write, int(dut.mem_addr.value), int(dut.mem_wdata.value) if write else 0)
            if self.stalled_memory is not None:
                assert memory_valid and operation == self.stalled_memory, "Memory request changed while stalled"
            self.stalled_memory = operation if memory_valid and not memory_ready else None
            self.memory_stall_cycles += memory_valid and not memory_ready
            if int(dut.mem_rsp_valid.value):
                assert self.pending_memory, "Backend completion without a request"
                self.completions.append(self.pending_memory.popleft())
            if memory_valid and memory_ready:
                assert operation[1] % 4 == 0 and 0 <= operation[1] <= self.expected_info[0] - 4
                self.pending_memory.append(operation)
                self.max_pending_memory = max(self.max_pending_memory, len(self.pending_memory))
                self.operations.append(operation)
                if self.backend is not None:
                    self.backend.accept(operation)
            if require_committed and valid:
                assert not self.pending_memory, "DONE offered before the final memory completion"
                if self.done_after is not None:
                    assert len(self.completions) == self.done_after, "DONE did not acknowledge exactly the requested stores"
        sample = Cycle(not reset and word is not None and bool(ready),
                       data if not reset and valid and receive else None,
                       bool(ready) and not reset, bool(valid) and not reset)
        dut.clk.value = 1
        await Timer(self.high_ns - 1, unit="ns")
        await ReadOnly()
        self.last_outputs = self._outputs() if not reset else None
        self.cycles += 1
        return sample

    async def reset(self):
        for _ in range(3):
            await self.tick(reset=True)
        self.capacity = self.maximum = None
        for release_cycle in range(self.max_cycles):
            sample = await self.tick()
            if hasattr(self.dut, "core_rst_n"):
                assert int(self.dut.core_rst_n.value) == (release_cycle >= 1), \
                    "Reset must release after exactly two local rising edges"
            assert not sample.output_valid, "Reset left stale response traffic"
            if sample.input_ready:
                return
        raise TimeoutError("Controller did not become ready after reset")

    async def send_word(self, word):
        for _ in range(self.max_cycles):
            if (await self.tick(word=word)).input_accepted:
                return
        raise TimeoutError(f"Controller did not accept 0x{word:08x}")

    async def send_words(self, words, *, rng=None):
        for word in words:
            if rng is not None:
                for _ in range(rng.randrange(4)):
                    await self.tick()
            await self.send_word(word)

    async def receive_bytes(self, count, *, stall=0, rng=None, require_irq=False,
                            require_committed=False):
        data = bytearray()
        for _ in range(count):
            for _ in range(stall if rng is None else rng.randrange(stall + 1)):
                await self.tick(require_irq=require_irq, require_committed=require_committed)
            for _ in range(self.max_cycles):
                sample = await self.tick(receive=True, require_irq=require_irq,
                                         require_committed=require_committed)
                if sample.output_byte is not None:
                    data.append(sample.output_byte)
                    break
            else:
                raise TimeoutError(f"Response stopped after {len(data)} of {count} bytes")
        return bytes(data)

    def response_finished(self):
        # last_outputs observes the edge that accepted the final protected byte.
        assert not self.last_outputs[1] and not self.last_outputs[3], \
            "VALID or IRQ stayed asserted after the response phase finished"

    async def status(self, *, expected=None, stall=0, rng=None):
        status = decode_status(await self.receive_bytes(
            5, stall=stall, rng=rng, require_committed=expected == DONE), expected=expected)
        if status != ACCEPT:
            self.response_finished()
        return status

    async def info(self, *, stall=0):
        await self.send_words(request(INFO))
        await self.status(expected=ACCEPT, stall=stall)
        self.capacity, self.maximum = decode_info(
            await self.receive_bytes(12, stall=stall, require_irq=True))
        self.response_finished()
        return self.capacity, self.maximum

    async def write(self, address, data, *, stall=0, rng=None):
        await self.send_words(request(WRITE, address, len(data)), rng=rng)
        await self.status(expected=ACCEPT, stall=stall, rng=rng)
        self.response_finished()  # WRITE's ACCEPT ends before the payload phase.
        self.done_after = len(self.completions) + len(data) // 4
        await self.send_words(encode_write_data(data), rng=rng)
        await self.status(expected=DONE, stall=stall, rng=rng)
        assert not self.pending_memory, "DONE preceded the final memory completion"
        self.done_after = None

    async def read(self, address, length, *, stall=0, rng=None):
        await self.send_words(request(READ, address, length), rng=rng)
        await self.status(expected=ACCEPT, stall=stall, rng=rng)
        data = decode_data(await self.receive_bytes(
            length + 4, stall=stall, rng=rng, require_irq=True), length)
        self.response_finished()
        return data
