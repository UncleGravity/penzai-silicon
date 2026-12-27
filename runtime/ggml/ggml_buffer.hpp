// SPDX-License-Identifier: Apache-2.0
#pragma once

#include <memory>

#include "ggml-backend-impl.h"
#include "shohin/device.hpp"
#include "shohin/packing.hpp"

namespace shohin::ggml_plugin {

// Weight packing depends on the device and matrix, never on the activation batch.
[[nodiscard]] Result<std::shared_ptr<const PackedProjection>> packed_weights(
    const ggml_tensor* tensor, WeightFormat fmt, const DeviceInfo& info);

// Returns the singleton Shohin buffer type bound to the given device.
ggml_backend_buffer_type_t get_shohin_buffer_type(ggml_backend_dev_t dev);

}  // namespace shohin::ggml_plugin
