// SPDX-License-Identifier: Apache-2.0
#include "ggml_buffer.hpp"

#include <cstdlib>
#include <cstring>
#include <mutex>
#include <new>
#include <span>
#include <unordered_map>
#include <utility>

namespace shohin::ggml_plugin {

namespace {

constexpr size_t kBufferAlign = 128;

struct ShohinBufferContext {
    void* host_base = nullptr;
    size_t size = 0;

    std::mutex mu;
    std::unordered_map<const void*, std::shared_ptr<const PackedProjection>> packed;

    void invalidate(const ggml_tensor* tensor) {
        // ggml flattens nested views onto the owning tensor.
        packed.erase((tensor->view_src ? tensor->view_src : tensor)->data);
    }
};

void shohin_buf_free(ggml_backend_buffer_t buffer) {
    auto* ctx = static_cast<ShohinBufferContext*>(buffer->context);
    if (ctx) std::free(ctx->host_base);
    delete ctx;
}

void* shohin_buf_get_base(ggml_backend_buffer_t buffer) {
    auto* ctx = static_cast<ShohinBufferContext*>(buffer->context);
    return (ctx != nullptr) ? ctx->host_base : nullptr;
}

void shohin_buf_memset_tensor(
    ggml_backend_buffer_t buffer,
    ggml_tensor* tensor,
    uint8_t value,
    size_t offset,
    size_t size) {
    auto* ctx = static_cast<ShohinBufferContext*>(buffer->context);
    if (ctx == nullptr || size == 0 || tensor == nullptr || tensor->data == nullptr) return;
    std::lock_guard lock(ctx->mu);
    std::memset(static_cast<uint8_t*>(tensor->data) + offset, value, size);
    ctx->invalidate(tensor);
}

void shohin_buf_set_tensor(
    ggml_backend_buffer_t buffer,
    ggml_tensor* tensor,
    const void* data,
    size_t offset,
    size_t size) {
    auto* ctx = static_cast<ShohinBufferContext*>(buffer->context);
    if (ctx == nullptr || size == 0 || data == nullptr || tensor == nullptr || tensor->data == nullptr) return;
    std::lock_guard lock(ctx->mu);
    std::memcpy(static_cast<uint8_t*>(tensor->data) + offset, data, size);
    ctx->invalidate(tensor);
}

void shohin_buf_get_tensor(
    ggml_backend_buffer_t,
    const ggml_tensor* tensor,
    void* data,
    size_t offset,
    size_t size) {
    if (size == 0 || data == nullptr || tensor == nullptr || tensor->data == nullptr) return;
    std::memcpy(data, static_cast<const uint8_t*>(tensor->data) + offset, size);
}

void shohin_buf_clear(ggml_backend_buffer_t buffer, uint8_t value) {
    auto* ctx = static_cast<ShohinBufferContext*>(buffer->context);
    if (ctx == nullptr || ctx->size == 0 || ctx->host_base == nullptr) return;
    std::lock_guard lock(ctx->mu);
    std::memset(ctx->host_base, value, ctx->size);
    ctx->packed.clear();
}

void shohin_buf_reset(ggml_backend_buffer_t buffer) {
    auto* ctx = static_cast<ShohinBufferContext*>(buffer->context);
    std::lock_guard lock(ctx->mu);
    ctx->packed.clear();
}

const char* shohin_buft_get_name(ggml_backend_buffer_type_t) {
    return "Shohin_ASIC";
}

ggml_backend_buffer_t shohin_buft_alloc_buffer(ggml_backend_buffer_type_t buft, size_t size) {
    auto* ctx = new (std::nothrow) ShohinBufferContext();
    if (ctx == nullptr) return nullptr;
    ctx->size = size;

    const size_t alloc_bytes = (size == 0) ? kBufferAlign : ((size + kBufferAlign - 1) & ~(kBufferAlign - 1));
    void* ptr = nullptr;
    if (::posix_memalign(&ptr, kBufferAlign, alloc_bytes) != 0 || ptr == nullptr) {
        delete ctx;
        return nullptr;
    }
    std::memset(ptr, 0, alloc_bytes);
    ctx->host_base = ptr;

    ggml_backend_buffer_i iface{};
    iface.free_buffer = shohin_buf_free;
    iface.get_base = shohin_buf_get_base;
    iface.memset_tensor = shohin_buf_memset_tensor;
    iface.set_tensor = shohin_buf_set_tensor;
    iface.get_tensor = shohin_buf_get_tensor;
    iface.clear = shohin_buf_clear;
    iface.reset = shohin_buf_reset;

    return ggml_backend_buffer_init(buft, iface, ctx, size);
}

size_t shohin_buft_get_alignment(ggml_backend_buffer_type_t) {
    return kBufferAlign;
}

bool shohin_buft_is_host(ggml_backend_buffer_type_t) {
    // A host destination lets ggml copy non-host sources directly into raw
    // storage, bypassing the ASIC weight cache's invalidation hooks.
    return false;
}

}  // namespace

ggml_backend_buffer_type_t get_shohin_buffer_type(ggml_backend_dev_t dev) {
    static auto buft = [dev] {
        ggml_backend_buffer_type type{};
        type.iface.get_name = shohin_buft_get_name;
        type.iface.alloc_buffer = shohin_buft_alloc_buffer;
        type.iface.get_alignment = shohin_buft_get_alignment;
        type.iface.is_host = shohin_buft_is_host;
        type.device = dev;
        return type;
    }();
    return &buft;
}

static bool is_shohin_buffer(ggml_backend_buffer_t buf) noexcept {
    if (buf == nullptr || buf->buft == nullptr) return false;
    return buf->buft->iface.alloc_buffer == shohin_buft_alloc_buffer;
}

Result<std::shared_ptr<const PackedProjection>> packed_weights(
    const ggml_tensor* tensor, WeightFormat fmt, const DeviceInfo& info) {
    const auto n = static_cast<uint32_t>(tensor->ne[1]);
    const auto k = static_cast<uint32_t>(tensor->ne[0]);
    // Only cache base tensors whose writes and lifetime this buffer owns.
    auto* buf = tensor->buffer;
    const bool cacheable = !tensor->view_src && is_shohin_buffer(buf) &&
                           buf->usage != GGML_BACKEND_BUFFER_USAGE_COMPUTE;
    auto* ctx = cacheable ? static_cast<ShohinBufferContext*>(buf->context) : nullptr;
    std::unique_lock<std::mutex> lock;
    if (ctx) {
        lock = std::unique_lock(ctx->mu);
        if (auto it = ctx->packed.find(tensor->data); it != ctx->packed.end()) {
            const auto& p = *it->second;
            if (p.n_out == n && p.k_in == k && p.wformat == fmt &&
                p.tile_k == projection_tile_k(info, n, k, fmt, p.wscale_group)) {
                return it->second;
            }
        }
    }

    const auto* raw = static_cast<const uint8_t*>(tensor->data);
    auto packed = repack_gguf_tensor(std::span(raw, ggml_nbytes(tensor)), n, k, fmt, info);
    if (!packed) return packed.error();
    auto proj = std::make_shared<const PackedProjection>(std::move(*packed));
    if (ctx) ctx->packed[tensor->data] = proj;
    return proj;
}

}  // namespace shohin::ggml_plugin
