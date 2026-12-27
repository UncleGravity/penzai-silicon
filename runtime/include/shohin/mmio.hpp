// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <cstdint>
#include <memory>

#include "shohin/result.hpp"

namespace shohin {

// Abstract 32-bit MMIO register window (real /dev/mem on KR260, or mock in unit tests).
class RegWindow {
public:
    virtual ~RegWindow() = default;
    [[nodiscard]] virtual uint32_t read32(uint32_t byte_offset) const noexcept = 0;
    virtual void write32(uint32_t byte_offset, uint32_t value) noexcept = 0;

    [[nodiscard]] uint64_t read64(uint32_t lo_offset, uint32_t hi_offset) const noexcept {
        const uint64_t lo = read32(lo_offset);
        const uint64_t hi = read32(hi_offset);
        return lo | (hi << 32);
    }
};

// Maps the fixed AXI-Lite bridge window via /dev/mem.
[[nodiscard]] Result<std::unique_ptr<RegWindow>> open_kr260_window();

}  // namespace shohin
