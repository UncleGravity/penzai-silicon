// SPDX-License-Identifier: Apache-2.0
// Reproduce Penzai's asic-sim transport. One reset and INFO per session.
// stdin alternates two little-endian 16-bit counts (send words, receive bytes)
// with that many words. stdout carries one observation per simulated cycle.
#include "Vfp32_matmul_endpoint.h"
#include "Vfp32_matmul_endpoint___024root.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>

static uint32_t read_le(int count) {
    uint32_t value = 0;
    for (int i = 0; i < count; ++i) {
        int byte = std::getchar();
        if (byte == EOF) std::exit(2);
        value |= static_cast<uint32_t>(byte) << (8 * i);
    }
    return value;
}

int main() {
    Vfp32_matmul_endpoint dut;
    dut.clk = dut.rst_n = dut.h2c_valid = 0;
    dut.h2c_data = 0;
    dut.c2h_ready = 1;
    auto tick = [&] {
        dut.eval();
        const bool accept = dut.h2c_valid && dut.h2c_ready;
        const auto grants = dut.rootp->fp32_matmul_endpoint__DOT__mem_valid &
                            dut.rootp->fp32_matmul_endpoint__DOT__mem_ready;
        dut.clk = 1;
        dut.eval();
        // RX is sampled after the rise, as in runtime/drivers/asic_verilator.cpp.
        // TX and SRAM grants describe the inputs to that edge.
        if (dut.rst_n) {
            std::putchar(dut.c2h_data);
            std::putchar(dut.c2h_valid | (dut.h2c_ready << 1) | (dut.h2c_valid << 2) |
                         (accept << 3) | (grants << 4));
        }
        dut.clk = 0;
        dut.eval();
        return accept;
    };

    for (int i = 0; i < 6; ++i) tick();
    dut.rst_n = 1;
    for (int i = 0; i < 4; ++i) tick();
    while (auto words = read_le(2)) {
        const auto expected = read_le(2);
        dut.h2c_valid = 1;
        for (unsigned i = 0; i < words; ++i) {
            dut.h2c_data = read_le(4);
            for (int wait = 0; !tick(); ++wait)
                if (dut.c2h_valid || wait >= 2000000) return 3;
            if (dut.c2h_valid) return 4;
        }
        dut.h2c_valid = 0;
        for (unsigned got = 0, clocks = 0; got < expected; ++clocks) {
            if (clocks > 10000000) return 5;
            tick();
            got += dut.c2h_valid;
        }
    }
    dut.final();
    return std::ferror(stdout) ? 6 : 0;
}
