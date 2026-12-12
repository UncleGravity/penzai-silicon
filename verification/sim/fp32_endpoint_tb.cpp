// Bit-exact Verilator wire driver for fp32_matmul_endpoint (Profile 2).
// Reads a simple binary command script on argv[1], drives h2c/c2h streams with
// optional stall patterns, enforces the 1-bank-per-clock SRAM invariant on every
// clock edge, and writes observed c2h bytes + cycle metrics to argv[2] / stdout.
#include "Vfp32_matmul_endpoint.h"
#include "Vfp32_matmul_endpoint___024root.h"
#include "verilated.h"

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

struct Harness {
    Vfp32_matmul_endpoint dut;
    uint64_t cycles = 0;
    uint64_t max_active_banks = 0;
    uint64_t bank_cycles[5] = {0, 0, 0, 0, 0};
    uint32_t lfsr = 0x12345678u;
    bool random_stalls = false;

    uint32_t next_rand() {
        uint32_t x = lfsr;
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        lfsr = x;
        return x;
    }

    void tick() {
        // Rising edge
        dut.clk = 1;
        dut.eval();
        // Check 1-bank-per-clock invariant on scratchpad mem_valid (active banks at posedge)
        uint8_t mv = dut.rootp->fp32_matmul_endpoint__DOT__mem_valid;
        uint8_t mr = dut.rootp->fp32_matmul_endpoint__DOT__mem_ready;
        uint8_t accepted = mv & mr;
        int pop = __builtin_popcount(accepted);
        if (pop <= 4) bank_cycles[pop]++;
        if (static_cast<uint64_t>(pop) > max_active_banks) max_active_banks = pop;
        if (pop > 1) {
            std::fprintf(stderr, "FATAL: %d SRAM banks accepted on cycle %llu (mask=0x%x)\n",
                         pop, static_cast<unsigned long long>(cycles), accepted);
            std::exit(2);
        }

        // Falling edge
        dut.clk = 0;
        dut.eval();
        cycles++;
    }

    void reset() {
        dut.rst_n = 0;
        dut.h2c_valid = 0;
        dut.h2c_data = 0;
        dut.c2h_ready = 0;
        dut.eval();  // Establish clock low before the first rising edge.
        // Match the production bridge's four reset and four release clocks.
        for (int i = 0; i < 8; ++i) {
            dut.rst_n = i >= 4;
            tick();
            if (dut.c2h_valid || dut.irq || (i < 4 && dut.h2c_ready) || (i == 7 && !dut.h2c_ready)) {
                std::fprintf(stderr, "FATAL: Unexpected handshake on startup edge %d\n", i + 1);
                std::exit(6);
            }
        }
    }

    void send_words(const std::vector<uint32_t>& words) {
        size_t idx = 0;
        uint64_t guard = 0;
        bool held = false;
        while (idx < words.size()) {
            bool want = !random_stalls || ((next_rand() & 3u) != 0);
            // Once offered, keep the word valid until the endpoint accepts it.
            dut.h2c_valid = held || want;
            dut.h2c_data = words[idx];
            dut.c2h_ready = 0;
            dut.eval();
            bool accepted = dut.h2c_valid && dut.h2c_ready;
            held = dut.h2c_valid && !dut.h2c_ready;
            tick();
            if (accepted) {
                idx++;
                guard = 0;
            } else if (++guard > 2000000) {
                std::fprintf(stderr, "FATAL: Timeout sending word %zu/%zu\n", idx, words.size());
                std::exit(3);
            }
        }
        dut.h2c_valid = 0;
        dut.h2c_data = 0;
    }

    std::vector<uint8_t> recv_bytes(size_t count) {
        std::vector<uint8_t> out;
        out.reserve(count);
        uint64_t guard = 0;
        int stalled_byte = -1;
        while (out.size() < count) {
            bool ready = !random_stalls || ((next_rand() & 3u) != 0);
            dut.h2c_valid = 0;
            dut.c2h_ready = ready ? 1 : 0;
            dut.eval();
            bool accepted = dut.c2h_valid && dut.c2h_ready;
            uint8_t byte_val = dut.c2h_data;
            if ((dut.c2h_valid && !dut.irq) ||
                (stalled_byte >= 0 && (!dut.c2h_valid || byte_val != stalled_byte))) {
                std::fprintf(stderr, "FATAL: Invalid or unstable response at cycle %llu\n",
                             static_cast<unsigned long long>(cycles));
                std::exit(5);
            }
            stalled_byte = dut.c2h_valid && !ready ? byte_val : -1;
            tick();
            if (accepted) {
                out.push_back(byte_val);
                guard = 0;
            } else if (++guard > 5000000) {
                std::fprintf(stderr, "FATAL: Timeout receiving byte %zu/%zu\n", out.size(), count);
                std::exit(4);
            }
        }
        dut.c2h_ready = 0;
        return out;
    }
};

// Command file format (binary):
//   op=0x01: RESET
//   op=0x02: SET_STALLS (1 byte: 0/1)
//   op=0x03: SEND_WORDS (uint32 count, followed by count uint32 little-endian words)
//   op=0x04: RECV_BYTES (uint32 count) -> appends count received bytes to output file
//   op=0x05: MARK_CYCLES -> prints cycle delta since last mark
int main(int argc, char** argv) {
    Verilated::commandArgs(argc, argv);
    if (argc < 3) {
        std::fprintf(stderr, "Usage: %s <cmd.bin> <rx.bin>\n", argv[0]);
        return 1;
    }
    std::ifstream in(argv[1], std::ios::binary);
    std::ofstream out(argv[2], std::ios::binary);
    if (!in || !out) {
        std::fprintf(stderr, "Failed to open command or output file\n");
        return 1;
    }

    Harness h;
    h.dut.clk = 0;
    h.reset();
    uint64_t last_mark = h.cycles;

    uint8_t op = 0;
    while (in.read(reinterpret_cast<char*>(&op), 1)) {
        if (op == 1) {
            h.reset();
            last_mark = h.cycles;
        } else if (op == 2) {
            uint8_t flag = 0;
            in.read(reinterpret_cast<char*>(&flag), 1);
            h.random_stalls = (flag != 0);
        } else if (op == 3) {
            uint32_t count = 0;
            in.read(reinterpret_cast<char*>(&count), 4);
            std::vector<uint32_t> words(count);
            if (count > 0) {
                in.read(reinterpret_cast<char*>(words.data()), count * 4);
            }
            h.send_words(words);
        } else if (op == 4) {
            uint32_t count = 0;
            in.read(reinterpret_cast<char*>(&count), 4);
            auto rx = h.recv_bytes(count);
            if (!rx.empty()) {
                out.write(reinterpret_cast<const char*>(rx.data()), rx.size());
            }
        } else if (op == 5) {
            uint64_t delta = h.cycles - last_mark;
            last_mark = h.cycles;
            std::printf("MARK_DELTA=%llu\n", static_cast<unsigned long long>(delta));
        } else {
            std::fprintf(stderr, "Unknown opcode %u\n", op);
            return 1;
        }
    }
    std::printf("TOTAL_CYCLES=%llu MAX_ACTIVE_BANKS=%llu\n",
                static_cast<unsigned long long>(h.cycles),
                static_cast<unsigned long long>(h.max_active_banks));
    return 0;
}
