// SPDX-License-Identifier: Apache-2.0
// Standalone matrix throughput benchmark.
#include <cmath>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "benchmark.hpp"
#include "shohin/packing.hpp"
#include "shohin/types.hpp"

using namespace shohin;

namespace {

void print_usage(const char* argv0) {
    std::fprintf(stderr,
                 "Usage: %s [--backend ref|rtl|chip] "
                 "[--batch [--profile]] [--format q1|q2|sherry|q4|q8] [--m 4] [--n 128] [--k 512] [--overlap] "
                 "[--repeat 1] [--warmup 0] [--json] [--capture]\n",
                 argv0);
}

std::optional<WeightFormat> parse_format(std::string_view s, ScaleGroup& out_sg) {
    if (s == "q1" || s == "q1_0") {
        out_sg = ScaleGroup::K128;
        return WeightFormat::Q1_0;
    }
    if (s == "q2" || s == "q2_0") {
        out_sg = ScaleGroup::K64;
        return WeightFormat::Q2_0;
    }
    if (s == "sherry" || s == "sherry34" || s == "q1_58") {
        out_sg = ScaleGroup::K32;
        return WeightFormat::Sherry34;
    }
    if (s == "q8" || s == "q8_0") {
        out_sg = ScaleGroup::K32;
        return WeightFormat::Q8_0;
    }
    if (s != "q4" && s != "q4_0") return std::nullopt;
    out_sg = ScaleGroup::K32;
    return WeightFormat::Q4_0;
}

const char* format_name(WeightFormat fmt) {
    switch (fmt) {
        case WeightFormat::Q1_0: return "Q1_0";
        case WeightFormat::Q2_0: return "Q2_0";
        case WeightFormat::Sherry34: return "SHERRY34";
        case WeightFormat::Q4_0: return "Q4_0";
        case WeightFormat::Q8_0: return "Q8_0";
    }
    return "UNKNOWN";
}

struct Matmul {
    uint32_t m = 4, n = 128, width = 512;
    uint32_t k = 0, gpr = 0;
    ScaleGroup sg = ScaleGroup::K32;
    WeightFormat fmt = WeightFormat::Q4_0;

    bool prepare(std::string_view name) {
        const auto format = parse_format(name, sg);
        if (!format) return false;
        fmt = *format;
        const uint32_t group = sg == ScaleGroup::K32 ? 32u : sg == ScaleGroup::K64 ? 64u : 128u;
        if (!width || width > UINT32_MAX - group + 1) return false;
        gpr = (width + group - 1) / group;
        k = gpr * group;
        return bench::valid_shape(m, n, k);
    }
};

int measure(const Matmul& job, AsicClient& client, RecordingTransport& tap, const DeviceInfo& info,
            const std::string& backend, const bench::Options& opts, bool compare_overlap, bool batch,
            bool collect_stats) {
    const auto [m, n, width, k, gpr, sg, fmt] = job;
    std::vector<int8_t> weights(static_cast<size_t>(n) * k);
    std::vector<uint16_t> scales(static_cast<size_t>(n) * gpr, f32_to_f16_bits(batch ? 1.f : 0.125f));
    for (uint32_t r = 0; r < n; ++r) {
        for (uint32_t col = 0; col < k; ++col) {
            const size_t i = static_cast<size_t>(r) * k + col;
            const int v = static_cast<int>((i * 19 + 3) % 17) - 8;
            switch (fmt) {
                case WeightFormat::Q1_0: weights[i] = (v >= 0) ? 1 : -1; break;
                case WeightFormat::Q2_0: weights[i] = static_cast<int8_t>((static_cast<int>(i) % 3) - 1); break;
                case WeightFormat::Sherry34: {
                    const uint32_t zpos = (r + (col / 4u)) % 4u;
                    weights[i] = ((col % 4u) == zpos) ? int8_t{0} : (((r + col) % 2u) ? int8_t{1} : int8_t{-1});
                    break;
                }
                case WeightFormat::Q4_0: weights[i] = static_cast<int8_t>((static_cast<int>(i) % 16) - 8); break;
                case WeightFormat::Q8_0: weights[i] = static_cast<int8_t>(v * 11); break;
            }
        }
    }
    const auto depth = projection_tile_k(info, n, k, fmt, sg);
    auto proj = pack_dense_projection(weights, scales, n, k, fmt, sg, depth);
    if (!proj) {
        std::fprintf(stderr, "Packing failed: %s\n", proj.error().message.c_str());
        return 1;
    }
    QuantizedActivations qacts;
    if (batch) {
        // Match the unit scales used by project.cpp. Repeated scale bytes
        // reduce SRAM uploads, which changes both traffic and cycle counts.
        qacts = {m, k, std::vector<int8_t>(m * k), std::vector<uint16_t>(m * k / 32, f32_to_f16_bits(1.f))};
        for (uint32_t r = 0; r < m; ++r)
            for (uint32_t c = 0; c < width; ++c)
                qacts.q8[r * k + c] = static_cast<int8_t>(static_cast<int>((r + c) % 255) - 127);
    } else {
        std::vector<float> acts(static_cast<size_t>(m) * width);
        for (size_t i = 0; i < acts.size(); ++i) acts[i] = std::cos(static_cast<float>(i) * 0.041f);
        if (!quantize_activations_k32_into(acts, m, width, k, qacts)) return 1;
    }

    std::vector<float> out(static_cast<size_t>(m) * n);
    bench::Sample seq, overlap;
    ProjectionMetrics metrics;
    auto sequential = [&]() -> Status {
        AsicTiler tiler(client, /*overlap_weights=*/false, collect_stats);
        SHOHIN_TRY_ASSIGN(metrics, tiler.execute_projection(*proj, qacts, out));
        return Ok{};
    };
    if (!seq.measure(tap, opts, sequential)) return 1;
    if (compare_overlap) {
        std::vector<float> other(out.size());
        auto overlapped = [&]() -> Status {
            SHOHIN_TRY_STATUS(AsicTiler(client, true).execute_projection(*proj, qacts, other));
            return Ok{};
        };
        if (!overlap.measure(tap, opts, overlapped)) return 1;
        if (std::memcmp(out.data(), other.data(), out.size() * sizeof(float)) != 0) {
            std::fprintf(stderr, "Overlapping uploads changed the output bits\n");
            return 1;
        }
    }

    if (opts.json) {
        std::printf("{\"m\":%u,\"n\":%u,\"k\":%u,\"padded_k\":%u,\"tile_k\":%u,\"tiles\":%" PRIu64 ",",
                    m, n, width, k, proj->tile_k, metrics.tiles_executed);
        seq.fields(backend == "rtl");
        if (batch)
            std::printf(",\"tile_n\":%u,\"layout_profile\":%u,\"revision\":%u",
                        proj->tile_n, info.layout_profile, info.revision);
        if (collect_stats && backend != "ref")
            std::printf(",\"eng_compute\":%" PRIu64 ",\"eng_wait\":%" PRIu64 ",\"sram_ops\":%" PRIu64,
                        metrics.engine_cycles_compute, metrics.engine_cycles_wait, metrics.sram_ops);
        if (compare_overlap) {
            std::printf(",\"overlap\":{\"bit_exact\":true,");
            overlap.fields(backend == "rtl");
            std::printf("}");
        }
        std::puts("}");
        return !opts.capture || bench::capture(tap, out) ? 0 : 1;
    }
    std::printf("Shohin Bench  backend=%s  layout=%u rev=%u  sram=%uB  lanes=%u\n",
                backend.c_str(), info.layout_profile, info.revision, info.capacity_bytes, info.lanes);
    std::printf("Projection    fmt=%s  shape=(%u x %u x %u)  padded_k=%u  tile_k=%u  tiles=%" PRIu64 "\n",
                format_name(fmt), m, n, width, k, proj->tile_k, metrics.tiles_executed);
    std::printf("Sequential    wall=%.4f ms  rtl_cycles=%" PRIu64 "  eng_compute=%" PRIu64 "  eng_wait=%" PRIu64
                "  sram_ops=%" PRIu64 "\n", seq.wall_ms, seq.cycles, metrics.engine_cycles_compute,
                metrics.engine_cycles_wait, metrics.sram_ops);
    if (compare_overlap)
        std::printf("Ping-Pong     bit_exact=YES  wall=%.4f ms  rtl_cycles=%" PRIu64 "  max_active_banks=%u\n",
                    overlap.wall_ms, overlap.cycles, tap.max_active_banks());
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    bench::Options opts;
    std::string backend = "rtl";
    std::string fmt_str;
    Matmul job;
    bool batch = false;
    bool profile = false;
    bool compare_overlap = false;

    for (int i = 1; i < argc; ++i) {
        const std::string_view arg(argv[i]);
        if (arg == "--help" || arg == "-h") {
            print_usage(argv[0]);
            return 0;
        } else if (arg == "--overlap") {
            compare_overlap = true;
        } else if (arg == "--batch") {
            batch = opts.json = true;
        } else if (arg == "--profile") {
            profile = true;
        } else if (arg == "--backend" && i + 1 < argc) {
            backend = argv[++i];
        } else if (arg == "--format" && i + 1 < argc) {
            fmt_str = argv[++i];
        } else if (arg == "--m" && i + 1 < argc) {
            if (!bench::number(argv[++i], job.m)) return 2;
        } else if (arg == "--n" && i + 1 < argc) {
            if (!bench::number(argv[++i], job.n)) return 2;
        } else if (arg == "--k" && i + 1 < argc) {
            if (!bench::number(argv[++i], job.width)) return 2;
        } else if (!opts.parse(i, argc, argv)) {
            print_usage(argv[0]);
            return 2;
        }
    }

    if ((profile && (!batch || backend != "rtl")) ||
        (backend == "chip" && compare_overlap) ||
        (opts.capture && (compare_overlap || opts.warmup || opts.repeat != 1)) ||
        (batch && (opts.capture || compare_overlap || opts.warmup || opts.repeat != 1))) {
        std::fprintf(stderr, "Incompatible benchmark options\n");
        return 2;
    }

    // The CLI handles JSON and IDs. Only validated dimensions and format cross this pipe.
    auto next = [&]() {
        if (batch && !(std::cin >> job.m >> job.n >> job.width >> fmt_str)) return false;
        return job.prepare(fmt_str.empty() ? "q4" : fmt_str);
    };
    if (batch) {
        std::signal(SIGPIPE, SIG_IGN);
        if ((std::cin >> std::ws).eof()) return 0;
    }
    if (!next()) {
        std::fprintf(stderr, "Invalid format or benchmark shape\n");
        return 2;
    }

    auto transport = open_transport(backend);
    if (!transport) {
        std::fprintf(stderr, "Cannot open %s: %s\n", backend.c_str(), transport.error().message.c_str());
        return 1;
    }
    auto recorder = std::make_unique<RecordingTransport>(std::move(*transport), opts.capture);
    auto& tap = *recorder;
    AsicClient client(std::move(recorder));
    if (auto r = client.reset(); !r) {
        std::fprintf(stderr, "ERROR: reset failed: %s\n", r.error().message.c_str());
        return 1;
    }
    auto info = client.info();
    if (!info) {
        std::fprintf(stderr, "ERROR: INFO failed: %s\n", info.error().message.c_str());
        return 1;
    }

    int rc = 0;
    while (true) {
        rc = measure(job, client, tap, *info, backend, opts, compare_overlap, batch, !batch || profile);
        if (rc || !batch) break;
        if (std::fflush(stdout)) { rc = 1; break; }
        if ((std::cin >> std::ws).eof()) break;
        if (!next()) { rc = 2; break; }
    }
    return bench::finish(tap) ? rc : 1;
}
