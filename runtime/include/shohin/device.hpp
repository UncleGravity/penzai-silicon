// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <memory>
#include <span>
#include <string_view>
#include <vector>

#include "shohin/packing.hpp"
#include "shohin/result.hpp"
#include "shohin/types.hpp"
#include "shohin/mmio.hpp"

namespace shohin {

// Allocation limits for a raw Q2 worker request and its recorded replay.
// K*128 <= 2^24 keeps every INT8 x ternary sum exactly representable in FP32.
constexpr bool valid_raw_shape(uint32_t m, uint32_t n, uint32_t k) {
    return m && n && k && k % 64 == 0 && k <= 131072 && m <= 65536 && n <= 65536 &&
           uint64_t{m} * n * k <= (1ULL << 30) && uint64_t{m + n} * k <= (1ULL << 26);
}

class WireTransport {
public:
    virtual ~WireTransport() = default;
    [[nodiscard]] virtual Status reset() = 0;
    // End a successful diagnostic session. Hardware verifies the link and disables it.
    [[nodiscard]] virtual Status finish() { return Ok{}; }
    [[nodiscard]] virtual Status send_words(std::span<const uint32_t> words) = 0;
    [[nodiscard]] virtual Status recv_bytes(std::span<uint8_t> out) = 0;
    [[nodiscard]] virtual uint64_t total_cycles() const noexcept { return 0; }
    [[nodiscard]] virtual uint32_t max_active_banks() const noexcept { return 1; }
};

// High-level CRC-32C V3 protocol client over any WireTransport (CPU ref, Verilator, KR260).
class AsicClient {
public:
    explicit AsicClient(std::unique_ptr<WireTransport> transport);

    [[nodiscard]] Status reset();
    [[nodiscard]] Result<DeviceInfo> info();
    [[nodiscard]] Result<AsicStats> stats();
    [[nodiscard]] Status write_sram(uint32_t addr, std::span<const uint8_t> data);
    [[nodiscard]] Result<std::vector<uint8_t>> read_sram(uint32_t addr, uint32_t length);
    [[nodiscard]] Status launch_tile(const TileDesc& desc);
    [[nodiscard]] Status wait_done();

    [[nodiscard]] const WireTransport& transport() const noexcept { return *transport_; }
    [[nodiscard]] WireTransport& transport() noexcept { return *transport_; }

private:
    [[nodiscard]] Status send_header(uint8_t opcode, uint32_t addr, uint32_t length);
    [[nodiscard]] Result<uint8_t> recv_status();
    [[nodiscard]] Result<std::vector<uint8_t>> recv_data_frame(uint32_t payload_bytes);

    std::unique_ptr<WireTransport> transport_;
};

// By default both weight banks may be preloaded, but uploads never overlap compute.
// Only the experimental schedule writes the idle bank while a tile is running.
class AsicTiler {
public:
    explicit AsicTiler(AsicClient& client, bool overlap_weights = false, bool collect_stats = true);

    [[nodiscard]] Result<ProjectionMetrics> execute_projection(
        const PackedProjection& proj,
        const QuantizedActivations& acts,
        std::span<float> out_mn,  // [M * N_out] row-major FP32
        ActMode act_mode = ActMode::None);

private:
    AsicClient& client_;
    bool overlap_weights_;
    bool collect_stats_ = true;
};

// ==================== Built-in Transports & Drivers ====================

// 1. Bit-exact Profile-2 software ASIC emulator (full 16 KiB SRAM + V3 CRC + STATS).
[[nodiscard]] std::unique_ptr<WireTransport> make_cpu_ref_transport();

// 2. KR260 AXI-Lite FIFO bridge transport (talks to axi_asic_bridge.sv -> GF180 ASIC socket).
[[nodiscard]] Result<std::unique_ptr<WireTransport>> make_kr260_asic_transport();
[[nodiscard]] Result<std::unique_ptr<WireTransport>> make_kr260_asic_transport_with_window(std::unique_ptr<RegWindow> win);

// 3. In-process Verilator GF180 Profile-2 RTL transport (enabled when built with SHOHIN_WITH_VERILATOR).
[[nodiscard]] Result<std::unique_ptr<WireTransport>> make_verilator_asic_transport();

[[nodiscard]] inline Result<std::unique_ptr<WireTransport>> open_transport(std::string_view backend) {
    if (backend == "ref") return make_cpu_ref_transport();
    if (backend == "rtl") return make_verilator_asic_transport();
    if (backend == "chip") return make_kr260_asic_transport();
    return Error{ErrorCode::DeviceUnavailable, "unsupported ASIC backend on this host"};
}

}  // namespace shohin
