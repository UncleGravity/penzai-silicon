// SPDX-License-Identifier: Apache-2.0
// Destructive scratchpad checks. Uses exactly the same wire client for RTL and silicon.
#include "penzai/device.hpp"
#include "paired.hpp"

#include <algorithm>
#include <array>
#include <bit>
#include <charconv>
#include <chrono>
#include <cstdio>
#include <string_view>
#include <thread>

namespace {
using namespace penzai;
using Bytes = std::vector<uint8_t>;
static_assert(std::endian::native == std::endian::little);

struct Test {
    AsicClient dev;
    bool has_rtl_counters;
    uint32_t serial_ops = 0, paired_ops = 0;
    const char* phase = "open";
    uint32_t address = 0;
    unsigned format = 0, iteration = 0, expected = 0, observed = 0;

    template<class T> bool ok(const Result<T>& r) {
        if (!r) std::fprintf(stderr, "%s\n", r.error().message.c_str());
        return r.ok();
    }

    bool reset() {
        phase = "reset";
        if (!ok(dev.reset())) return false;
        phase = "info";
        return identity();
    }

    bool identity() {
        const auto r = dev.info();
        return ok(r) && r->layout_profile == kProfile2Layout && r->revision == kProfile2Rev3
            && r->lanes == 16 && r->capacity_bytes == kProfile2Capacity
            && r->max_transfer_bytes == kProfile2MaxTransfer && r->descriptor_words == 8
            && r->max_dims == kProfile2Rev3MaxDims
            && (r->capabilities & kProfile2Rev3Capabilities) == kProfile2Rev3Capabilities;
    }

    bool write(uint32_t a, std::span<const uint8_t> data) {
        address = a;
        return ok(dev.write_sram(a, data));
    }

    bool check(uint32_t a, std::span<const uint8_t> data) {
        address = a;
        const auto r = dev.read_sram(a, static_cast<uint32_t>(data.size()));
        if (!ok(r) || r->size() != data.size()) return false;
        for (size_t i = 0; i < data.size(); ++i) {
            if ((*r)[i] == data[i]) continue;
            address += static_cast<uint32_t>(i);
            expected = data[i];
            observed = (*r)[i];
            return false;
        }
        return true;
    }

    bool memory(unsigned dwell, bool march) {
        phase = "walking-bits";
        for (unsigned bit = 0; bit < 32; ++bit) {
            for (uint32_t mask : {0U, ~0U}) {
                auto word = std::bit_cast<std::array<uint8_t,4>>((1U << bit) ^ mask);
                if (!write(0, word) || !check(0, word)) return false;
            }
        }
        // Write every bank before reading any, to expose address aliases.
        phase = "address-retention";
        Bytes pattern(kProfile2Capacity);
        for (uint32_t i = 0; i < pattern.size(); i += 4) {
            auto word = std::bit_cast<std::array<uint8_t,4>>(0x95c3ac67U ^ (i * 2654435761U));
            std::copy(word.begin(), word.end(), pattern.begin() + i);
        }
        if (!write(0, pattern)) return false;
        std::this_thread::sleep_for(std::chrono::milliseconds(dwell));
        for (uint32_t end = kProfile2Capacity; end; end -= kProfile2MaxTransfer) {
            uint32_t start = end - kProfile2MaxTransfer;
            if (!check(start, std::span(pattern).subspan(start, kProfile2MaxTransfer))) return false;
        }
        if (!march) return true;
        // Word-oriented March C- over the exposed 32-bit address space.
        phase = "march-zero";
        const Bytes zero(kProfile2Capacity);
        if (!write(0, zero)) return false;
        const std::array<uint8_t,4> low{}, high{255,255,255,255};
        for (bool down : {false, true}) {
            phase = down ? "march-down" : "march-up";
            for (bool ones : {false, true}) {
                for (uint32_t a = 0; a < kProfile2Capacity; a += 4) {
                    uint32_t pos = down ? kProfile2Capacity - a - 4 : a;
                    if (!check(pos, ones ? high : low) || !write(pos, ones ? low : high)) return false;
                }
            }
        }
        phase = "march-final";
        return check(0, zero);
    }

    bool arithmetic(WeightFormat fmt, ActMode act) {
        phase = "operands";
        format = static_cast<unsigned>(fmt);
        constexpr unsigned lanes = 16, k = 32;
        std::array<int8_t, k * lanes> weights{};
        Bytes input(k), scales;
        for (unsigned i = 0; i < k; ++i) {
            input[i] = static_cast<uint8_t>((i * 73U + iteration * 17U) ^ 0xA5U);
            for (unsigned j = 0; j < lanes; ++j) {
                int v = static_cast<int>((i * 31U + j * 17U + i*j) % 251U) - 125;
                const int sign = v < 0 ? -1 : 1;
                if (fmt == WeightFormat::Q1_0) v = sign;
                if (fmt == WeightFormat::Q2_0) v = v % 2;
                if (fmt == WeightFormat::Sherry34) v = ((i + j) % 4 == 0) ? 0 : sign;
                if (fmt == WeightFormat::Q4_0) v %= 8;
                weights[i * lanes + j] = static_cast<int8_t>(v);
            }
        }
        auto packed = pack_weights_tile(weights, lanes, k, fmt);
        if (!ok(packed)) return false;
        // Exact binary powers make the reference independent of the ASIC scaler.
        const Bytes sx{0,0x30,0,0}; // FP16 1/8 plus word padding
        for (unsigned j = 0; j < lanes; ++j) scales.insert(scales.end(), {0,0x2c}); // 1/16
        const auto bank = static_cast<uint8_t>((iteration + format) % 2);
        if (!write(bank ? kBank1Base : kBank0Base, *packed) || !write(kXBase, input)
            || !write(kSxBase, sx) || !write(kSwBase, scales)) return false;
        phase = "compute";
        const TileDesc desc{1,lanes,k,true,fmt,ScaleGroup::K32,bank,act,false};
        if (!ok(dev.launch_tile(desc)) || !ok(dev.wait_done())) return false;
        phase = "lanes";
        for (unsigned j = 0; j < lanes; ++j) {
            int dot = 0;
            for (unsigned i = 0; i < k; ++i)
                dot += std::bit_cast<int8_t>(input[i]) * weights[i * lanes + j];
            auto bits = std::bit_cast<uint32_t>(static_cast<float>(dot) / 128.0F);
            auto word = std::bit_cast<std::array<uint8_t,4>>(apply_act_bits(bits,act));
            if (!check(kYBase + 4*j, word)) return false;
        }
        return true;
    }

    bool two_groups(bool paired) {
        phase = "two-groups";
        format = static_cast<unsigned>(WeightFormat::Q8_0);
        auto packed = pack_weights_tile(tile::weights, 16, 64, WeightFormat::Q8_0);
        if (!ok(packed) || !write(kBank0Base, *packed) || !write(kSwBase, tile::sw)) return false;

        auto execute = [&](unsigned row, uint8_t count, bool first) {
            const TileDesc desc{count,16,64,first,WeightFormat::Q8_0,ScaleGroup::K32,0,ActMode::None,false};
            if (first && (!write(kXBase, std::span(tile::input).subspan(64*row, 64*count))
                       || !write(kSxBase, std::span(tile::sx).subspan(4*row, 4*count))
                       || !write(kYBase, Bytes(64*count, 0)))) return false;
            if (!ok(dev.launch_tile(desc)) || !ok(dev.wait_done())) return false;
            auto result = std::span(tile::expected).subspan(64*row, 64*count);
            if (!check(kYBase, first ? result : std::span<const uint8_t>(tile::doubled))) return false;
            if (paired && first && has_rtl_counters) {
                auto stats = dev.stats();
                if (!ok(stats)) return false;
                if (count == 1) serial_ops += stats->sram_ops;
                else paired_ops = stats->sram_ops;
            }
            return true;
        };

        serial_ops = paired_ops = 0;
        if (!execute(0, 1, true)) return false;
        phase = "continuation";
        if (!execute(0, 1, false)) return false;
        if (!paired) return true;
        phase = "single-rows";
        if (!execute(1, 1, true) || !execute(2, 1, true)) return false;
        phase = "pair-and-tail";
        if (!execute(0, 3, true)) return false;
        // STATS counts word grants. Sharing removes one Q8 panel and its two
        // weight scale groups. CPU counters are estimates, so only check RTL and silicon.
        phase = "panel-reuse";
        constexpr unsigned panel_words = 256 + 16; // weights + Sw
        constexpr unsigned row_words = 16 + 1 + 16; // input + Sx + output
        return !has_rtl_counters || (serial_ops == 3 * (panel_words + row_words)
                                  && paired_ops == 2 * panel_words + 3 * row_words);
    }

    bool run(unsigned dwell, unsigned repeat, bool march, bool paired) {
        // One explicit startup, no automatic attempts to re-arm a failed link.
        if (!reset() || !memory(dwell, march)) return false;
        for (; iteration < repeat; ++iteration) {
            for (auto fmt : {WeightFormat::Q1_0, WeightFormat::Q2_0, WeightFormat::Sherry34,
                             WeightFormat::Q4_0, WeightFormat::Q8_0})
                if (!arithmetic(fmt, ActMode::None)) return false;
            if (!arithmetic(WeightFormat::Q2_0, ActMode::Relu)
                || !arithmetic(WeightFormat::Q2_0, ActMode::Silu) || !two_groups(paired)) return false;
        }
        phase = "final-info";
        if (!identity()) return false;
        phase = "disarm";
        if (!ok(dev.transport().finish())) return false;
        phase = "complete";
        return true;
    }
};

Result<std::unique_ptr<WireTransport>> open_device(std::string_view backend) {
    if (backend == "cpu-ref") return make_cpu_ref_transport();
    if (backend == "asic-sim") return make_verilator_asic_transport();
#if defined(__linux__) && defined(__aarch64__)
    if (backend == "asic") return make_kr260_asic_transport();
#endif
    return Error{ErrorCode::DeviceUnavailable, "Physical diagnosis requires the KR260 Linux target"};
}

bool number(std::string_view arg, unsigned& value) {
    const auto end = arg.data() + arg.size();
    auto r = std::from_chars(arg.data(), end, value);
    return r.ec == std::errc{} && r.ptr == end;
}
} // namespace

int main(int argc, char** argv) {
    using namespace penzai;
    constexpr const char* usage =
        "Usage: shohin-diagnose [--backend cpu-ref|asic-sim|asic] [--paired] [--march]\n"
        "                       [--repeat N] [--dwell-ms N] [--json]\n"
        "Defaults to cpu-ref. The asic backend resets the chip and overwrites all SRAM.\n";
    std::string_view backend;
    unsigned dwell = 0, repeat = 1;
    bool march = false, paired = false, json = false;
    for (int i = 1; i < argc; ++i) {
        const std::string_view arg = argv[i];
        if (arg == "-h" || arg == "--help") {
            std::fputs(usage, stdout);
            return 0;
        }
        if (arg == "--json") json = true;
        else if (arg == "--march") march = true;
        else if (arg == "--paired") paired = true;
        else if (arg == "--backend" && backend.empty() && i+1 < argc && argv[i+1][0]) backend = argv[++i];
        else if (arg == "--dwell-ms" && i+1 < argc && number(argv[++i], dwell)) continue;
        else if (arg == "--repeat" && i+1 < argc && number(argv[++i], repeat) && repeat) continue;
        else {
            std::fputs(usage, stderr);
            return 2;
        }
    }
    if (backend.empty()) backend = "cpu-ref";
    if (backend != "cpu-ref" && backend != "asic-sim" && backend != "asic") {
        std::fputs(usage, stderr);
        return 2;
    }
    auto transport = open_device(backend);
    if (!transport) {
        std::fprintf(stderr, "%s\n", transport.error().message.c_str());
        if (json) std::printf("{\"backend\":\"%s\",\"pass\":false,\"phase\":\"open\"}\n", backend.data());
        return 1;
    }
    Test test{AsicClient(std::move(*transport)), backend != "cpu-ref"};
    const bool pass = test.run(dwell, repeat, march, paired);
    if (json) {
        std::printf("{\"backend\":\"%s\",\"pass\":%s,\"phase\":\"%s\",\"dwell_ms\":%u,"
                    "\"paired\":%s,\"serial_sram_ops\":%u,\"paired_sram_ops\":%u,"
                    "\"march\":%s,\"iteration\":%u,\"format\":%u,\"address\":%u,"
                    "\"expected\":%u,\"observed\":%u}\n",backend.data(),pass?"true":"false",test.phase,
                    dwell,paired?"true":"false",test.serial_ops,test.paired_ops,
                    march?"true":"false",test.iteration,test.format,test.address,test.expected,test.observed);
    } else if (pass) {
        std::printf("PASS  %s  |  4 SRAM banks%s  |  5 weight formats%s  |  %u arithmetic pass%s\n",
                    backend.data(), march ? " + March C-" : "", paired ? " + paired rows" : "",
                    repeat, repeat == 1 ? "" : "es");
        if (paired && test.has_rtl_counters)
            std::printf("SRAM word accesses: %u separate, %u paired\n", test.serial_ops, test.paired_ops);
    } else {
        std::fprintf(stderr, "FAIL  %s  |  %s\n", backend.data(), test.phase);
        if (test.expected != test.observed)
            std::fprintf(stderr, "Byte at 0x%04x expected %u, observed %u\n",
                         test.address, test.expected, test.observed);
    }
    return pass ? 0 : 1;
}
