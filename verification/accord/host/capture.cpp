// SPDX-License-Identifier: Apache-2.0
// Deterministic projection fixtures and optional replay of recorded projections.
#include "trace.hpp"

#include <charconv>
#include <cstdio>
#include <string_view>

using namespace accord;

namespace {
uint32_t dimension(std::string_view text, uint32_t limit = 8192) {
    uint32_t v = 0;
    const auto end = text.data() + text.size();
    const auto result = std::from_chars(text.data(), end, v);
    require(result.ec == std::errc{} && result.ptr == end && v > 0 && v <= limit, "invalid or oversized dimension");
    return v;
}

// Construct Q2_0 source blocks independently of Shohin's GGUF repacker.
std::vector<uint8_t> gguf(const std::vector<int8_t>& w, const std::vector<uint16_t>& sw) {
    std::vector<uint8_t> raw(sw.size() * 18);
    for (size_t b = 0; b < sw.size(); ++b) {
        write_u16_le(raw, b * 18, sw[b]);
        for (size_t i = 0; i < 64; ++i)
            raw[b * 18 + 2 + i / 4] |= static_cast<uint8_t>((w[b * 64 + i] + 1) << (2 * (i % 4)));
    }
    return raw;
}

template<typename T>
std::vector<T> read_tensor(size_t count) {
    std::vector<T> data(count);
    require(std::fread(data.data(), sizeof(T), count, stdin) == count, "truncated input tensor");
    return data;
}

// Expected inputs are computed independently of both Shohin transports.
template<typename T>
void check_quantization(const std::vector<T>& actual, const char* field) {
    const auto expected = read_tensor<T>(actual.size());
    for (size_t i = 0; i < actual.size(); ++i) {
        if (actual[i] != expected[i]) {
            std::cerr << field << "[" << i << "] expected " << static_cast<int>(expected[i])
                      << " got " << static_cast<int>(actual[i]) << '\n';
            std::exit(1);
        }
    }
}

// Decode the same source as the host, separately from the production packer.
void decode_weights(std::vector<int8_t>& w, std::vector<uint16_t>& sw) {
    const auto raw = read_tensor<uint8_t>(sw.size() * 18);
    for (size_t b = 0; b < sw.size(); ++b) {
        sw[b] = read_u16_le(raw, b * 18);
        for (size_t j = 0; j < 64; ++j) {
            const int code = (raw[b * 18 + 2 + j / 4] >> (2 * (j % 4))) & 3;
            w[b * 64 + j] = static_cast<int8_t>(code - 1);
        }
    }
    require(gguf(w, sw) == raw, "Q2 round trip failed");
}

}  // namespace

int main(int argc, char** argv) {
    require(argc >= 4, "capture seq|overlap cpu|rtl {M N K tileK [sparse|sherry|sherry32] | unit|rounded [swap] | series|tensor|raw N K M... | raw-out N K M}");
    const std::string_view mode = argv[1], backend = argv[2], fixture = argv[3];
    const bool overlap = mode == "overlap", tensor = fixture == "tensor";
    const bool raw_out = fixture == "raw-out";
    require(!raw_out || argc == 7, "raw-out expects one projection");
    const bool raw = fixture == "raw" || raw_out;
    const bool series = fixture == "series" || tensor || raw;
    const bool probe = fixture == "unit" || fixture == "rounded";
    require((mode == "seq" || overlap) && (backend == "cpu" || backend == "rtl"), "unknown mode");
    const bool sparse = !series && !probe && argc == 8;
    const std::string_view encoding = sparse ? argv[7] : "";
    const bool k32 = encoding == "sherry32";
    const bool sherry = encoding == "sherry" || k32;
    const uint32_t group = k32 ? 32u : 64u;
    require(!sparse || encoding == "sparse" || sherry, "unknown encoding");
    require(series ? argc >= 7 : probe ? (argc == 4 || argc == 5) : argc == 7 || sparse, "wrong number of arguments");
    require(argc != 5 || std::string_view(argv[4]) == "swap", "unknown control");
    const uint32_t n = probe ? 1 : dimension(argv[4], raw ? 65536 : 8192);
    const uint32_t k = probe ? 1024 : dimension(argv[5], raw ? 131072 : 8192);
    std::vector<uint32_t> lengths;
    if (series) {
        for (int i = 6; i < argc; ++i) {
            const auto m = dimension(argv[i], raw ? 65536 : 8192);
            require(!raw || valid_raw_shape(m, n, k), "invalid or oversized Q2 projection");
            lengths.push_back(m);
        }
    } else {
        lengths.push_back(probe ? 1 : dimension(argv[3]));
    }
    auto trace = std::make_unique<Capture>();
    if (backend == "rtl") {
        auto sim = make_verilator_asic_transport();
        if (!sim) require(false, sim.error().message.c_str());
        trace->device = std::move(*sim);
    }
    auto& tap = *trace;
    AsicClient client(std::move(trace));
    require(client.reset().ok(), "reset failed");
    AsicTiler tiler(client, overlap, false);
    constexpr uint16_t one = 0x3c00;
    std::vector<int8_t> w(n * k);
    std::vector<uint16_t> sw(n * k / group, one);
    require(k % group == 0, "incomplete scale group");
    uint32_t seed = 803;
    auto sample = [&]() { seed = seed * 1664525u + 1013904223u; return seed >> 16; };
    if (probe) {
        for (uint32_t i = 0; i < 4; ++i) {
            w[i * 256 + i] = i == 2 ? -1 : 1;
            if (fixture == "rounded" && i % 2 == 0) sw[i * 4] = 0x6c00;
        }
    } else if (sparse) {
        // Same dense matrix on the Q2 and Sherry paths. Cycle through all
        // zero positions and sign patterns, including at lane boundaries.
        for (uint32_t i = 0; i < n; ++i) {
            for (uint32_t j = 0; j < k; j += 4) {
                const auto code = (i * 7 + j / 4) % 32;
                uint32_t bit = 2;
                for (uint32_t p = 0; p < 4; ++p)
                    if (p != (code & 3)) w[i * k + j + p] = (code >> bit++) & 1u ? -1 : 1;
            }
        }
        for (auto& scale : sw) if (sample() & 1) scale = 0x4000;
    } else if (raw) {
        w = read_tensor<int8_t>(n * k);
        require(std::ranges::all_of(w, [](int v) { return v >= -1 && v <= 1; }), "expected ternary weights");
    } else if (tensor) {
        decode_weights(w, sw);
    } else if (series) {
        // Identical K slices, repeated N panels and different power-of-two scales.
        for (size_t i = 0; i < w.size(); ++i) w[i] = static_cast<int8_t>(i % 64 == 0);
        for (size_t b = 0; b < sw.size(); ++b) if (b % (k / 64) % 2) sw[b] = 0x4000;
    } else {
        for (auto& v : w) v = static_cast<int8_t>(static_cast<int>(sample() % 3) - 1);
    }

    // Start every measurement at the same protocol boundary. The first
    // transfer after INFO has a different ready latency than after reset.
    const auto info = client.info();
    require(info.ok(), "INFO failed");
    auto pack = [&]() -> Result<PackedProjection> {
        if (series) {
            return repack_gguf_tensor(gguf(w, sw), n, k, WeightFormat::Q2_0, *info);
        }
        const uint32_t tk = probe ? 256 : dimension(argv[6]);
        require(tk % group == 0 && tk <= 256, "invalid tile depth");
        return pack_dense_projection(w, sw, n, k, sherry ? WeightFormat::Sherry34 : WeightFormat::Q2_0,
                                     k32 ? ScaleGroup::K32 : ScaleGroup::K64, static_cast<uint16_t>(tk));
    };
    auto packed = pack();
    require(packed.ok(), "packing failed");
    if (argc == 5) std::swap(packed->tiles[1], packed->tiles[2]);
    const auto weights = images(true, w, sw, n, k, *packed);
    tap.weights = weights;
    // Recorded projections use the previous K128 CPU schedule as a bitwise
    // reference. The small fixtures below have independent numerical answers.
    std::unique_ptr<AsicClient> reference;
    PackedProjection baseline;
    if (tensor) {
        auto ref = repack_gguf_tensor(gguf(w, sw), n, k, WeightFormat::Q2_0);
        require(ref.ok() && ref->tile_k == 128, "expected K128 reference");
        baseline = std::move(*ref);
        reference = std::make_unique<AsicClient>(make_cpu_ref_transport());
        require(reference->reset().ok(), "reference reset failed");
    }
    for (size_t call = 0; call < lengths.size(); ++call) {
        tap.sent = tap.received = 0;
        const auto start = tap.device->total_cycles();
        const uint32_t m = lengths[call];
        QuantizedActivations x{m, k, std::vector<int8_t>(m * k, 1), std::vector<uint16_t>(m * k / 32, one)};
        if (raw) {
            x.q8 = read_tensor<int8_t>(m * k);
        } else if (tensor) {
            auto quantized = quantize_activations_k32(read_tensor<float>(m * k), m, k);
            require(quantized.ok(), "activation quantization failed");
            x = std::move(*quantized);
            check_quantization(x.sx, "FP16 scale bits");
            check_quantization(x.q8, "INT8 activation");
        } else if (series) {
            // Different calls, identical rows within each call. Include all-zero input.
            std::ranges::fill(x.q8, static_cast<int8_t>((call + 1) % 4));
            for (size_t b = 0; b < x.sx.size(); ++b) if (b / (k / 32) % 2) x.sx[b] = 0x4000;
        } else if (fixture == "rounded") {
            x.sx[0] = x.sx[16] = 0x6c00;
        } else if (!probe) {
            for (auto& v : x.q8) v = static_cast<int8_t>(static_cast<int>(sample() % 63) - 31);
        }
        const auto activations = images(false, x.q8, x.sx, m, k, *packed);
        tap.activations = activations;
        tap.begin(m, n, locate(*packed, x, weights, activations, overlap));
        std::vector<float> out(m * n);
        const auto result = tiler.execute_projection(*packed, x, out);
        if (!result) require(false, result.error().message.c_str());
        std::cout << "PROJECT " << m << ' ' << n << ' ' << k << ' '
                  << static_cast<unsigned>(packed->wformat) << ' ' << group << '\n';
        tap.publish(out);
        if (backend == "rtl") {
            require(tap.device->max_active_banks() == 1, "unexpected SRAM concurrency");
            std::cerr << "rtl_cycles=" << tap.device->total_cycles() - start
                      << " sent=" << tap.sent << " received=" << tap.received << '\n';
        }
        if (raw) {
            const auto expected = read_tensor<int32_t>(m * n);
            for (size_t i = 0; i < out.size(); ++i)
                require(static_cast<double>(out[i]) == expected[i], "INT32 projection mismatch");
            if (raw_out) {
                // Unit scales and ternary weights give exactly representable integers.
                // Append the device result to the trace, never the supplied reference.
                const std::vector<int32_t> sums(out.begin(), out.end());
                require(std::fwrite(sums.data(), sizeof(int32_t), sums.size(), stdout) == sums.size(),
                        "short result write");
            }
            continue;
        }
        if (tensor) {
            std::vector<float> expected(m * n);
            AsicTiler cpu(*reference, false, false);
            require(cpu.execute_projection(baseline, x, expected).ok(), "reference execution failed");
            require(std::memcmp(out.data(), expected.data(), out.size() * sizeof(float)) == 0,
                    "output differs from the K128 CPU reference");
            continue;
        }
        if (probe) std::cerr << "value=" << out[0] << '\n';
        for (uint32_t i = 0; i < m * n; ++i) {
            // These products are exact integers. Shohin keeps the prior sign
            // on exact cancellation in the last K32 group.
            int sum = 0, prior = 0;
            for (uint32_t j = 0; j < k; ++j) {
                if (j == k - 32) prior = sum;
                const auto a = (i / n) * k + j, b = (i % n) * k + j;
                const int scaling = series || sparse ? (sw[b / group] == one ? 1 : 2) * (x.sx[a / 32] == one ? 1 : 2) : 1;
                sum += x.q8[a] * w[b] * scaling;
            }
            float expected = sum == 0 && prior < 0 ? -0.0f : static_cast<float>(sum);
            if (fixture == "rounded") expected = 1.0f;  // 2^24 + 1 loses the 1 before cancellation.
            if (f32_to_bits(out[i]) != f32_to_bits(expected)) {
                std::cerr << "wrong projection result at " << i/n << ',' << i%n << " expected " << expected
                          << " got " << out[i] << " (bits " << std::hex << f32_to_bits(out[i]) << ")\n";
                return 1;
            }
        }
    }
    if (tensor || raw) require(std::fgetc(stdin) == EOF, "unexpected input tensor bytes");
}
