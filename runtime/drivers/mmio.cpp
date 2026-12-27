// SPDX-License-Identifier: Apache-2.0
#include "shohin/mmio.hpp"

#if defined(__linux__) && defined(__aarch64__)
#include <cstddef>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
#endif

namespace shohin {

#if defined(__linux__) && defined(__aarch64__)
namespace {

class DevMemWindow final : public RegWindow {
public:
    DevMemWindow(int fd, void* map, size_t span) noexcept : fd_(fd), map_(map), span_(span) {}

    ~DevMemWindow() override {
        if (map_ != nullptr && map_ != MAP_FAILED) {
            ::munmap(map_, span_);
        }
        if (fd_ >= 0) {
            ::close(fd_);
        }
    }

    DevMemWindow(const DevMemWindow&) = delete;
    DevMemWindow& operator=(const DevMemWindow&) = delete;

    [[nodiscard]] uint32_t read32(uint32_t byte_offset) const noexcept override {
        const auto* regs = reinterpret_cast<const volatile uint32_t*>(map_);
        return regs[byte_offset / 4];
    }

    void write32(uint32_t byte_offset, uint32_t value) noexcept override {
        auto* regs = reinterpret_cast<volatile uint32_t*>(map_);
        regs[byte_offset / 4] = value;
    }

private:
    int fd_ = -1;
    void* map_ = nullptr;
    size_t span_ = 0;
};

}  // namespace

Result<std::unique_ptr<RegWindow>> open_kr260_window() {
    // Both KR260 profiles assign the same AXI-Lite segment in build_bridge.tcl.
    constexpr off_t phys_base = 0xA0010000;
    constexpr size_t span_bytes = 0x10000;
    const int fd = ::open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) return Error{ErrorCode::DeviceUnavailable, "open(/dev/mem) failed (run as root on KR260)"};
    void* map = ::mmap(nullptr, span_bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, phys_base);
    if (map == MAP_FAILED || map == nullptr) {
        ::close(fd);
        return Error{ErrorCode::DeviceUnavailable, "mmap(/dev/mem) failed"};
    }
    return std::unique_ptr<RegWindow>(std::make_unique<DevMemWindow>(fd, map, span_bytes));
}
#else
Result<std::unique_ptr<RegWindow>> open_kr260_window() {
    return Error{ErrorCode::Unsupported, "the KR260 bridge requires AArch64 Linux"};
}
#endif

}  // namespace shohin
