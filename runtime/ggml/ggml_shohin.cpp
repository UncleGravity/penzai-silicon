// SPDX-License-Identifier: Apache-2.0
// Stock llama.cpp backend. Only supported matrix multiplies run on Shohin.
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <new>
#include <string_view>
#include <utility>

#include "ggml-backend-impl.h"
#include "ggml.h"
#include "ggml_buffer.hpp"
#include "shohin/device.hpp"
#include "shohin/packing.hpp"
#include "shohin/types.hpp"

namespace shohin::ggml_plugin {

namespace {

// Unique 16-byte GUID identifying the Shohin backend.
ggml_guid_t shohin_guid() noexcept {
    static ggml_guid guid = {
        0x6c, 0x91, 0x82, 0xc4, 0xb4, 0x48, 0x4c, 0x68,
        0xab, 0xd2, 0x7e, 0x30, 0x1e, 0xb8, 0xf5, 0xf3,
    };
    return &guid;
}

struct ShohinDeviceContext {
    const char* mode;
    const char* name;
    const char* description;
};

ShohinDeviceContext* select_device() {
    static ShohinDeviceContext devices[] = {
        {"ref", "Shohin(ref)", "Shohin CPU reference"},
        {"rtl", "Shohin(rtl)", "Shohin Verilator RTL"},
        {"chip", "Shohin(chip)", "Shohin KR260 ASIC bridge"},
    };
    const char* env = std::getenv("SHOHIN_BACKEND");
#if defined(SHOHIN_WITH_VERILATOR)
    constexpr auto default_mode = "rtl";
#else
    constexpr auto default_mode = "ref";
#endif
    const std::string_view mode = env && *env ? env : default_mode;
    for (auto& dev : devices) {
        if (mode == dev.mode) return &dev;
    }
    std::fprintf(stderr, "shohin: unknown backend %s\n", env);
    return nullptr;
}

bool map_ggml_weight_type(ggml_type t, WeightFormat& out_fmt, uint32_t& out_k_align) noexcept {
    switch (t) {
        case GGML_TYPE_Q1_0:
            out_fmt = WeightFormat::Q1_0;
            out_k_align = 128u;
            return true;
        case GGML_TYPE_Q2_0:
            out_fmt = WeightFormat::Q2_0;
            out_k_align = 64u;
            return true;
        case GGML_TYPE_Q4_0:
            out_fmt = WeightFormat::Q4_0;
            out_k_align = 32u;
            return true;
        case GGML_TYPE_Q8_0:
            out_fmt = WeightFormat::Q8_0;
            out_k_align = 32u;
            return true;
        default:
            return false;
    }
}

struct ShohinBackendContext {
    ShohinDeviceContext* dev_ctx = nullptr;
    std::unique_ptr<AsicClient> asic_client;
    DeviceInfo asic_info{};
};

const char* shohin_backend_get_name(ggml_backend_t backend) {
    auto* ctx = static_cast<ShohinBackendContext*>(backend->context);
    return ctx->dev_ctx->name;
}

void shohin_backend_free(ggml_backend_t backend) {
    delete static_cast<ShohinBackendContext*>(backend->context);
    delete backend;
}

enum ggml_status run_asic_mul_mat(ShohinBackendContext& ctx, ggml_tensor* dst) {
    const ggml_tensor* src0 = dst->src[0];
    const ggml_tensor* src1 = dst->src[1];
    if (src0 == nullptr || src1 == nullptr || src0->data == nullptr || src1->data == nullptr ||
        dst->data == nullptr) {
        return GGML_STATUS_FAILED;
    }

    WeightFormat fmt = WeightFormat::Q4_0;
    uint32_t k_align = 32u;
    if (!map_ggml_weight_type(src0->type, fmt, k_align)) {
        return GGML_STATUS_FAILED;
    }

    const uint32_t k_in = static_cast<uint32_t>(src0->ne[0]);
    const uint32_t n_out = static_cast<uint32_t>(src0->ne[1]);
    const uint32_t m = static_cast<uint32_t>(src1->ne[1]);
    if (k_in == 0 || n_out == 0 || m == 0 || (k_in % k_align) != 0) {
        return GGML_STATUS_FAILED;
    }

    auto proj = packed_weights(src0, fmt, ctx.asic_info);
    if (!proj) {
        std::fprintf(stderr, "shohin: packing failed: %s\n", proj.error().message.c_str());
        return GGML_STATUS_FAILED;
    }

    const auto* act_ptr = static_cast<const float*>(src1->data);
    auto qacts = quantize_activations_k32(std::span<const float>(act_ptr, static_cast<size_t>(m) * k_in), m, k_in);
    if (!qacts) {
        std::fprintf(stderr, "shohin: quantize_activations_k32 failed: %s\n", qacts.error().message.c_str());
        return GGML_STATUS_FAILED;
    }

    auto* dst_ptr = static_cast<float*>(dst->data);
    AsicTiler tiler(*ctx.asic_client, /*overlap_weights=*/false, /*collect_stats=*/false);
    auto metrics = tiler.execute_projection(**proj, *qacts, std::span<float>(dst_ptr, static_cast<size_t>(m) * n_out));
    if (!metrics) {
        std::fprintf(stderr, "shohin: execute_projection failed: %s\n", metrics.error().message.c_str());
        return GGML_STATUS_FAILED;
    }
    return GGML_STATUS_SUCCESS;
}

// The scheduler checks the owners of preallocated weights and their views.
bool metadata_only(ggml_op op) {
    return op == GGML_OP_NONE || op == GGML_OP_VIEW || op == GGML_OP_RESHAPE ||
           op == GGML_OP_PERMUTE || op == GGML_OP_TRANSPOSE;
}

enum ggml_status shohin_backend_graph_compute(ggml_backend_t backend, ggml_cgraph* cgraph) {
    auto* ctx = static_cast<ShohinBackendContext*>(backend->context);
    if (ctx == nullptr || ctx->dev_ctx == nullptr || cgraph == nullptr) {
        return GGML_STATUS_FAILED;
    }

    const int n_nodes = ggml_graph_n_nodes(cgraph);
    for (int i = 0; i < n_nodes; ++i) {
        ggml_tensor* node = ggml_graph_node(cgraph, i);
        if (node == nullptr || metadata_only(node->op)) continue;
        if (node->op == GGML_OP_MUL_MAT) {
            const enum ggml_status st = run_asic_mul_mat(*ctx, node);
            if (st != GGML_STATUS_SUCCESS) return st;
        } else {
            return GGML_STATUS_FAILED;
        }
    }
    return GGML_STATUS_SUCCESS;
}

const char* shohin_dev_get_name(ggml_backend_dev_t) {
    return "ShohinASIC0";
}

const char* shohin_dev_get_description(ggml_backend_dev_t dev) {
    return static_cast<ShohinDeviceContext*>(dev->context)->description;
}

void shohin_dev_get_memory(ggml_backend_dev_t, size_t* free_bytes, size_t* total_bytes) {
    // Host buffer budget, independent of the ASIC scratchpad.
    *free_bytes = *total_bytes = 512ULL * 1024ULL * 1024ULL;
}

enum ggml_backend_dev_type shohin_dev_get_type(ggml_backend_dev_t) {
    return GGML_BACKEND_DEVICE_TYPE_ACCEL;
}

void shohin_dev_get_props(ggml_backend_dev_t dev, ggml_backend_dev_props* props) {
    props->name = shohin_dev_get_name(dev);
    props->description = shohin_dev_get_description(dev);
    shohin_dev_get_memory(dev, &props->memory_free, &props->memory_total);
    props->type = shohin_dev_get_type(dev);
    props->device_id = nullptr;
    props->caps.async = false;
    props->caps.host_buffer = false;
    props->caps.buffer_from_host_ptr = false;
    props->caps.events = false;
}

ggml_backend_t shohin_dev_init_backend(ggml_backend_dev_t dev, const char*) {
    auto* dev_ctx = static_cast<ShohinDeviceContext*>(dev->context);
    if (dev_ctx == nullptr) return nullptr;

    auto tr = open_transport(dev_ctx->mode);
    if (!tr) {
        std::fprintf(stderr, "shohin: %s\n", tr.error().message.c_str());
        return nullptr;
    }
    auto bctx = std::make_unique<ShohinBackendContext>();
    bctx->dev_ctx = dev_ctx;
    bctx->asic_client = std::make_unique<AsicClient>(std::move(*tr));
    if (auto st = bctx->asic_client->reset(); !st) {
        std::fprintf(stderr, "shohin: ASIC reset failed: %s\n", st.error().message.c_str());
        return nullptr;
    }
    const auto info = bctx->asic_client->info();
    if (!info) {
        std::fprintf(stderr, "shohin: ASIC INFO failed: %s\n", info.error().message.c_str());
        return nullptr;
    }
    bctx->asic_info = *info;

    auto* backend = new (std::nothrow) ggml_backend{};
    if (backend == nullptr) return nullptr;
    backend->guid = shohin_guid();
    backend->iface.get_name = shohin_backend_get_name;
    backend->iface.free = shohin_backend_free;
    backend->iface.graph_compute = shohin_backend_graph_compute;
    backend->device = dev;
    backend->context = bctx.release();
    return backend;
}

ggml_backend_buffer_type_t shohin_dev_get_buffer_type(ggml_backend_dev_t dev) {
    return get_shohin_buffer_type(dev);
}

bool shohin_dev_supports_op(ggml_backend_dev_t dev, const ggml_tensor* op) {
    auto* ctx = static_cast<ShohinDeviceContext*>(dev->context);
    if (ctx == nullptr || op == nullptr) return false;

    if (metadata_only(op->op)) return true;
    if (op->op != GGML_OP_MUL_MAT || op->type != GGML_TYPE_F32) return false;
    const ggml_tensor* src0 = op->src[0];
    const ggml_tensor* src1 = op->src[1];
    if (src0 == nullptr || src1 == nullptr) return false;
    if (src1->type != GGML_TYPE_F32) return false;
    if (src0->ne[2] != 1 || src0->ne[3] != 1 || src1->ne[2] != 1 || src1->ne[3] != 1) return false;
    if (!ggml_is_contiguous(src0) || !ggml_is_contiguous(src1)) return false;

    WeightFormat fmt = WeightFormat::Q4_0;
    uint32_t k_align = 32u;
    if (!map_ggml_weight_type(src0->type, fmt, k_align)) return false;
    if (src0->ne[0] <= 0 || (static_cast<uint64_t>(src0->ne[0]) % k_align) != 0ULL) return false;
    return true;
}

bool shohin_dev_supports_buft(ggml_backend_dev_t dev, ggml_backend_buffer_type_t buft) {
    if (buft == get_shohin_buffer_type(dev)) return true;
    return ggml_backend_buft_is_host(buft);
}

bool shohin_dev_offload_op(ggml_backend_dev_t dev, const ggml_tensor* op) {
    return shohin_dev_supports_op(dev, op);
}

// ==================== Registry Singleton ====================

const char* shohin_reg_get_name(ggml_backend_reg_t) { return "Shohin"; }
size_t shohin_reg_get_device_count(ggml_backend_reg_t) { return 1; }

ggml_backend_dev_t shohin_reg_get_device(ggml_backend_reg_t reg, size_t index) {
    if (index != 0) return nullptr;
    return static_cast<ggml_backend_dev_t>(reg->context);
}

ggml_backend_reg_t shohin_backend_reg() {
    static auto* registry = []() -> ggml_backend_reg_t {
        auto* dev_ctx = select_device();
        if (!dev_ctx) return nullptr;
        static ggml_backend_device dev{};
        static ggml_backend_reg reg{};

        reg.api_version = GGML_BACKEND_API_VERSION;
        reg.iface.get_name = shohin_reg_get_name;
        reg.iface.get_device_count = shohin_reg_get_device_count;
        reg.iface.get_device = shohin_reg_get_device;
        reg.context = &dev;

        dev.iface.get_name = shohin_dev_get_name;
        dev.iface.get_description = shohin_dev_get_description;
        dev.iface.get_memory = shohin_dev_get_memory;
        dev.iface.get_type = shohin_dev_get_type;
        dev.iface.get_props = shohin_dev_get_props;
        dev.iface.init_backend = shohin_dev_init_backend;
        dev.iface.get_buffer_type = shohin_dev_get_buffer_type;
        dev.iface.supports_op = shohin_dev_supports_op;
        dev.iface.supports_buft = shohin_dev_supports_buft;
        dev.iface.offload_op = shohin_dev_offload_op;
        dev.reg = &reg;
        dev.context = dev_ctx;

        return &reg;
    }();
    return registry;
}

}  // namespace

}  // namespace shohin::ggml_plugin

extern "C" {

__attribute__((visibility("default")))
ggml_backend_reg_t ggml_backend_init(void) {
    return shohin::ggml_plugin::shohin_backend_reg();
}

__attribute__((visibility("default")))
int ggml_backend_score(void) {
    return 100;
}

}  // extern "C"
