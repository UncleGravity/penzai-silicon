// SPDX-License-Identifier: Apache-2.0
// Compare a bank-2 handoff with bit-identical host-side requantization.
#include "trace.hpp"

#include <charconv>
#include <string_view>

namespace {
using namespace penzai;
using accord::require;
using Bytes = std::vector<uint8_t>;

template<typename T>
T checked(Result<T> result) {
    if (!result) require(false, result.error().message.c_str());
    return std::move(*result);
}

uint32_t dimension(std::string_view text, uint32_t limit) {
    uint32_t v = 0;
    const auto end = text.data() + text.size();
    const auto parsed = std::from_chars(text.data(), end, v);
    require(parsed.ec == std::errc{} && parsed.ptr == end && v && v <= limit, "invalid dimension");
    return v;
}

// Compare whole frames, including payloads, status and CRCs. Decode the
// successful request stream afterwards so the trace comes from the wire.
struct Wire {
    std::vector<uint32_t> tx;
    Bytes rx;
    bool operator==(const Wire&) const = default;

    void print() const {
        auto words = std::span(tx);
        while (!words.empty()) {
            require(words.size() >= 4, "short header");
            const auto op = static_cast<uint8_t>(words[0] >> 8);
            const uint32_t addr = words[1], length = words[2];
            words = words.subspan(4);
            if (op == kOpWait) std::cout << "WAIT\n";
            else if (op == kOpRead) std::cout << "READ " << addr << ' ' << length << '\n';
            else {
                require(length % 4 == 0 && words.size() > length / 4, "bad payload size");
                if (op == kOpWrite) std::cout << "WRITE " << addr << ' ' << length;
                else {
                    require(op == kOpRun && length == 32, "unexpected request");
                    std::cout << "RUN";
                    for (auto w : words.first(8)) std::cout << ' ' << w;
                }
                std::cout << '\n';
                words = words.subspan(length / 4 + 1);
            }
        }
    }
};

struct Recorder final : WireTransport {
    std::unique_ptr<WireTransport> device;
    Wire wire;
    explicit Recorder(bool rtl)
        : device(rtl ? checked(make_verilator_asic_transport()) : make_cpu_ref_transport()) {}
    Status reset() override { return device->reset(); }
    Status send_words(std::span<const uint32_t> data) override {
        PENZAI_TRY_STATUS(device->send_words(data));
        wire.tx.insert(wire.tx.end(), data.begin(), data.end());
        return Ok{};
    }
    Status recv_bytes(std::span<uint8_t> data) override {
        PENZAI_TRY_STATUS(device->recv_bytes(data));
        wire.rx.insert(wire.rx.end(), data.begin(), data.end());
        return Ok{};
    }
};

struct Inputs {
    Bytes x, sx;
    bool operator==(const Inputs&) const = default;
};

Inputs requant(const Bytes& fp32) {
    Inputs out{Bytes(fp32.size() / 4), Bytes(fp32.size() / 64)};
    for (size_t base = 0; base < out.x.size(); base += 32) {
        std::array<uint32_t, 32> y{};
        std::array<int8_t, 32> q{};
        uint16_t scale = 0;
        for (size_t j = 0; j < 32; ++j) y[j] = read_u32_le(fp32, 4 * (base + j));
        requant_k32_block(y, scale, q);
        write_u16_le(out.sx, base / 16, scale);
        std::memcpy(out.x.data() + base, q.data(), q.size());
    }
    return out;
}

struct Pass {
    Wire wire;
    uint64_t cycles;
    Inputs hidden;
    Bytes result;
};

enum class Path { Host, Resident, Inspect };

struct Fixture {
    uint8_t m, n;
    uint16_t k;
    bool corrupt;
    uint32_t seed = 803;
    uint32_t sample() {
        seed = seed * 1664525u + 1013904223u;
        return seed >> 16;
    }

    PackedProjection::Tile weights(uint32_t width, uint16_t depth, WeightFormat fmt) {
        std::vector<int8_t> w(width * depth);
        for (size_t i = 0; i < w.size(); i += 4) {
            const auto zero = sample() % 4;
            for (size_t j = 0; j < 4; ++j) {
                if (fmt == WeightFormat::Sherry34) w[i + j] = j == zero ? 0 : (sample() & 1u ? 1 : -1);
                else w[i + j] = static_cast<int8_t>(static_cast<int>(sample() % 3) - 1);
            }
        }
        std::vector<uint16_t> scales(w.size() / 64);
        for (auto& v : scales) v = static_cast<uint16_t>(0x2800u + sample() % 2048);
        auto packed = checked(pack_dense_projection(w, scales, width, depth, fmt, ScaleGroup::K64, depth));
        require(packed.tiles.size() == 1, "expected a single weight tile");
        return std::move(packed.tiles.front());
    }

    PackedProjection::Tile first = weights(64, k, WeightFormat::Sherry34);
    PackedProjection::Tile second = weights(n, 64, WeightFormat::Q2_0);
    Inputs input;

    Fixture(uint8_t rows, uint8_t cols, uint16_t depth, bool inject)
        : m(rows), n(cols), k(depth), corrupt(inject), input{Bytes(1u * m * k), Bytes(1u * m * k / 16)} {
        for (auto& v : input.x) v = static_cast<uint8_t>(static_cast<int>(sample() % 127) - 63);
        for (size_t i = 0; i < input.sx.size(); i += 2)
            write_u16_le(input.sx, i, static_cast<uint16_t>(0x2000u + sample() % 1024));
    }

    Pass run(bool rtl, Path path) const {
        auto link = std::make_unique<Recorder>(rtl);
        auto& tap = *link;
        AsicClient client(std::move(link));
        checked(client.reset());
        const auto start = tap.device->total_cycles();
        checked(client.write_sram(kBank0Base, first.w_bytes));
        checked(client.write_sram(kSwBase, first.sw_bytes));
        checked(client.write_sram(kXBase, input.x));
        checked(client.write_sram(kSxBase, input.sx));
        checked(client.launch_tile({.m = m, .n = 64, .k = k, .wformat = WeightFormat::Sherry34,
                                    .act_mode = ActMode::Silu, .requant_to_bank2 = path != Path::Host}));
        checked(client.wait_done());

        Inputs hidden;
        if (path == Path::Host) {
            hidden = requant(checked(client.read_sram(kYBase, 256u * m)));
            if (corrupt) hidden.x[0] ^= 0x40u;
            checked(client.write_sram(kXBase, hidden.x));
            checked(client.write_sram(kSxBase, hidden.sx));
        } else if (path == Path::Inspect) {
            hidden.x = checked(client.read_sram(kXBase, 64u * m));
            hidden.sx = checked(client.read_sram(kSxBase, 4u * m));
        }
        checked(client.write_sram(kBank1Base, second.w_bytes));
        checked(client.write_sram(kSwBase, second.sw_bytes));
        checked(client.launch_tile({.m = m, .n = n, .k = 64, .wformat = WeightFormat::Q2_0, .wbank = 1}));
        checked(client.wait_done());
        auto y = checked(client.read_sram(kYBase, 4u * m * n));
        require(tap.device->max_active_banks() == 1, "unexpected SRAM concurrency");
        return {std::move(tap.wire), tap.device->total_cycles() - start, std::move(hidden), std::move(y)};
    }

    Pass paired(Path path) const {
        const auto cpu = run(false, path);
        auto rtl = run(true, path);
        require(cpu.wire == rtl.wire && cpu.hidden == rtl.hidden && cpu.result == rtl.result,
                "CPU and RTL disagree");
        return rtl;
    }

    void report(const Pass& pass, bool resident) const {
        std::cout << "CHAIN " << unsigned(m) << ' ' << unsigned(n) << ' ' << k << ' ' << resident << ' '
                  << pass.wire.tx.size() * 4 + pass.wire.rx.size() << '\n';
        pass.wire.print();
        const auto* label = resident ? "resident" : "host";
        std::cerr << label << "_cycles=" << pass.cycles << '\n'
                  << label << "_sent=" << pass.wire.tx.size() * 4 << '\n'
                  << label << "_received=" << pass.wire.rx.size() << '\n';
    }
};
}  // namespace

int main(int argc, char** argv) {
    const bool corrupt = argc == 5 && std::string_view(argv[4]) == "corrupt";
    require(argc == 4 || corrupt, "usage: chain M N K [corrupt]");
    const auto m = dimension(argv[1], 16), n = dimension(argv[2], 64), k = dimension(argv[3], 256);
    require((n == 32 || n == 64) && k % 64 == 0 && m * k <= 2048, "expected N=32/64, K64 groups and M*K<=2048");
    const Fixture f(static_cast<uint8_t>(m), static_cast<uint8_t>(n), static_cast<uint16_t>(k), corrupt);
    const auto host = f.paired(Path::Host);
    const auto resident = f.paired(Path::Resident);
    const auto debug = f.paired(Path::Inspect);  // Separate reads stay outside the measurements.
    if (corrupt) require(host.result != resident.result, "corruption did not affect the output");
    require(host.hidden == debug.hidden, "bank 2 activation bytes or scales differ");
    require(host.result == resident.result && host.result == debug.result, "final output differs");
    f.report(host, false);
    f.report(resident, true);
}
