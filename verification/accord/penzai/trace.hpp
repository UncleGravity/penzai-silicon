// SPDX-License-Identifier: Apache-2.0
// Observe the V3 frames sent by Penzai to either transport.
#pragma once

#include "penzai/device.hpp"

#include <algorithm>
#include <array>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <sstream>

namespace accord {
using namespace penzai;

inline void require(bool ok, const char* message) {
    if (!ok) {
        std::cerr << message << '\n';
        std::exit(1);
    }
}

// Construct the expected data and scale bytes independently of the host packer.
struct Image {
    uint32_t axis, width, k0, depth;
    std::vector<uint32_t> data, scales;
};

using Images = std::vector<Image>;

// Sherry stores a stream of 5-bit quartets, lane first. Write it bit by
// bit so the image check doesn't reuse the packer's split-word operations.
inline void sherry_code(std::vector<uint32_t>& dst, uint32_t pos, std::span<const int8_t, 4> q) {
    uint32_t code = 0, sign = 2;
    for (uint32_t j = 0; j < 4; ++j) {
        if (q[j] == 0) code |= j;
        else {
            require(q[j] == 1 || q[j] == -1, "non-ternary weight");
            if (q[j] < 0) code |= 1u << sign;
            ++sign;
        }
    }
    require(sign == 5, "expected one zero per Sherry quartet");
    for (uint32_t b = 0; b < 5; ++b)
        dst[(pos + b) / 32] |= ((code >> b) & 1u) << ((pos + b) % 32);
}

inline Images images(bool weights, const std::vector<int8_t>& data, const std::vector<uint16_t>& scales,
                     uint32_t size, uint32_t k, const PackedProjection& packed) {
    Images result;
    const uint32_t tk = packed.tile_k;
    const uint32_t span = weights ? packed.tile_n : std::min(16u, 2048u / std::min(tk, k));
    const uint32_t group = weights && packed.wscale_group == ScaleGroup::K64 ? 64u : 32u;
    const bool sherry = weights && packed.wformat == WeightFormat::Sherry34;
    for (uint32_t a = 0; a < size; a += span) {
        for (uint32_t start = 0; start < k; start += tk) {
            const uint32_t width = std::min(size - a, span), depth = std::min(k - start, tk);
            Image img{a, width, start, depth, {}, {}};
            // Q2 pads to 16 lanes with ternary zero (01). X is row-major.
            const uint32_t panel = sherry ? depth / 8 * 5 : depth;
            img.data.assign(weights ? (width + 15) / 16 * panel : width * depth / 4,
                            weights && !sherry ? 0x55555555u : 0u);
            const uint32_t groups = depth / group;
            img.scales.resize((width * groups + 1) / 2);
            for (uint32_t i = 0; i < width; ++i) {
                const auto row = std::span(data).subspan((a + i) * k + start, depth);
                for (uint32_t j = 0; j < depth; j += sherry ? 4 : 1) {
                    const auto v = row[j];
                    if (sherry) {
                        const uint32_t quartet = ((i / 16 * depth + j) / 4) * 16 + i % 16;
                        sherry_code(img.data, 5 * quartet, row.subspan(j).first<4>());
                    } else if (weights) {
                        auto& word = img.data[i / 16 * depth + j];
                        const uint32_t shift = 2 * (i % 16);
                        word = (word & ~(3u << shift)) | (static_cast<uint32_t>(v + 1) << shift);
                    } else {
                        img.data[(i * depth + j) / 4] |= (static_cast<uint32_t>(v) & 255u) << (8 * (j % 4));
                    }
                }
                for (uint32_t g = 0; g < groups; ++g) {
                    const uint32_t v = scales[((a + i) * k + start) / group + g];
                    const uint32_t index = weights ? g * width + i : i * groups + g;
                    img.scales[index / 2] |= v << (16 * (index % 2));
                }
            }
            result.push_back(std::move(img));
        }
    }
    return result;
}

// Run the same tiler on a CPU-only copy with labelled inputs and readbacks.
// Equal payloads (e.g. padding and silence) must not obscure source or destination.
struct Labels {
    static constexpr uint32_t base = 0x3f000000u;  // finite floats throughout the supported dimensions
    std::vector<uint32_t> inputs;
    std::vector<size_t> host;
    std::string commands;
};

class Capture final : public WireTransport {
    uint8_t payload = 0;
    uint32_t addr = 0, bytes = 0;
    bool awaiting_reply = false;
    const Image* w[2]{};
    const Image* x = nullptr;
    std::vector<uint32_t> sw, sx;

    const bool tagging;
    uint32_t n = 0;
    std::vector<uint32_t> readback;
    std::vector<size_t> origins;
    size_t operand = 0, result = 0;
    uint32_t cols = 0;

    const Image* identify(std::span<const Image> choices, std::span<const uint32_t> data) {
        require(!data.empty(), "empty operand");
        if (tagging) labels.inputs.push_back(data.front());
        require(operand < labels.inputs.size(), "extra operand");
        const auto index = labels.inputs[operand++];
        require(index < choices.size(), "unknown operand label");
        const auto& image = choices[index];
        if (!tagging || addr == kXBase)
            require(std::ranges::equal(data, image.data),
                    tagging ? "wrong activation source" : "operand differs from dense inputs");
        trace << ' ' << image.axis << ' ' << image.width << ' ' << image.k0 << ' ' << image.depth;
        return &image;
    }

public:
    std::span<const Image> weights, activations;
    Labels labels;
    explicit Capture(bool probe = false) : tagging(probe) {}

    std::unique_ptr<WireTransport> device = make_cpu_ref_transport();
    uint64_t sent = 0, received = 0;
    std::ostringstream trace;

    Status reset() override { return device->reset(); }

    // Only the dry run injects tags. The real run sees unchanged response bytes.
    Status recv_bytes(std::span<uint8_t> out) override {
        PENZAI_TRY_STATUS(device->recv_bytes(out));
        received += out.size_bytes();
        if (addr == kYBase && out.size() == bytes + 4u) {
            require(cols && bytes / 4 % cols == 0, "invalid read geometry");
            if (tagging) {
                for (uint32_t i = 0; i < bytes; i += 4)
                    write_u32_le(out, i, Labels::base + static_cast<uint32_t>(result++));
                write_u32_le(out, bytes, crc32c(out.first(bytes)));
            } else {
                require(result + bytes / 4 <= labels.host.size(), "extra readback");
                const size_t origin = labels.host[result];
                require(origin % n + cols <= n, "host row wrap");
                origins.push_back(origin);
                for (uint32_t i = 0; i < bytes / 4; ++i) {
                    const size_t pos = labels.host[result++];
                    require(pos == origin + (i / cols) * n + i % cols, "nonrectangular host write");
                    readback[pos] = read_u32_le(out, 4 * i);
                }
            }
            trace << '\n';
        }
        awaiting_reply = false;
        return Ok{};
    }

    void begin(uint32_t m, uint32_t width, Labels mapping) {
        require(!awaiting_reply && !payload, "incomplete V3 frame");
        w[0] = w[1] = x = nullptr;
        sw.clear();
        sx.clear();
        operand = result = 0;
        labels = std::move(mapping);
        n = width;
        readback.resize(m * n);
        origins.clear();
        trace.str("");
    }

    void publish(std::span<const float> out) const {
        require(labels.commands == trace.str() && operand == labels.inputs.size() && result == out.size(),
                "tagged and actual command streams diverged");
        for (size_t i = 0; i < out.size(); ++i)
            require(f32_to_bits(out[i]) == readback[i], "host value differs from wire result");
        std::istringstream events(labels.commands);
        size_t read = 0;
        for (std::string line; std::getline(events, line);) {
            std::cout << line;
            if (line.starts_with("READ ")) {
                require(read < origins.size(), "missing host mapping");
                const size_t origin = origins[read++];
                std::cout << ' ' << origin / n << ' ' << origin % n;
            }
            std::cout << '\n';
        }
        std::cout << std::flush;
    }

    Status send_words(std::span<const uint32_t> words) override {
        require(!awaiting_reply, "missing response before next frame");
        PENZAI_TRY_STATUS(device->send_words(words));
        sent += words.size_bytes();
        awaiting_reply = true;
        if (!payload) {
            require(words.size() == 4, "bad header size");
            const auto op = static_cast<uint8_t>(words[0] >> 8);
            addr = words[1];
            bytes = words[2];
            if (op == kOpInfo) return Ok{};
            if (op == kOpWait) trace << "WAIT\n";
            else if (op == kOpRead) {
                require(addr == kYBase && bytes && bytes % 4 == 0, "unexpected result read");
                trace << "READ " << addr << ' ' << bytes;
            } else if (op == kOpWrite || op == kOpRun) payload = op;
            else require(false, "unexpected opcode");
            return Ok{};
        }

        require(words.size() == bytes / 4 + 1, "bad payload size");
        const auto body = words.first(words.size() - 1);
        if (payload == kOpRun) {
            require(body.size() == 8, "unexpected RUN");
            cols = (body[1] >> 8) & 255u;
            const auto* tile = w[(body[0] >> 14) & 1u];
            if (!tagging) {
                const auto matches = [](const Image* img, const std::vector<uint32_t>& resident) {
                    return img && img->scales.size() <= resident.size() &&
                           std::equal(img->scales.begin(), img->scales.end(), resident.begin());
                };
                require(matches(tile, sw) && matches(x, sx), "scale payload mismatch");
            }
            trace << "RUN";
            for (auto word : body) trace << ' ' << word;
        } else {
            trace << "WRITE " << addr << ' ' << bytes;
            if (addr == kBank0Base || addr == kBank1Base) w[addr == kBank1Base] = identify(weights, body);
            else if (addr == kXBase) x = identify(activations, body);
            else if (addr == kSwBase) sw.assign(body.begin(), body.end());
            else if (addr == kSxBase) sx.assign(body.begin(), body.end());
            else require(false, "unexpected write address");
        }
        trace << '\n';
        payload = 0;
        return Ok{};
    }
};

// A tile's first word identifies it. Tag every other activation word too,
// so a broken row stride is visible even when the real rows are identical.
inline Labels locate(PackedProjection packed, QuantizedActivations x, const Images& weights,
                     const Images& activations, bool overlap) {
    for (auto& tile : packed.tiles) {
        const auto it = std::ranges::find_if(weights, [&](const auto& img) {
            return img.axis == tile.n0 && img.k0 == tile.k0 && img.width == tile.n && img.depth == tile.k;
        });
        require(it != weights.end() && tile.w_bytes.size() >= 4, "unknown weight tile");
        write_u32_le(tile.w_bytes, 0, static_cast<uint32_t>(it - weights.begin()));
    }
    auto label = [&](size_t offset, uint32_t value) {
        std::array<uint8_t, 4> tag{};
        write_u32_le(tag, 0, value);
        std::memcpy(&x.q8[offset], tag.data(), 4);
    };
    uint32_t next = static_cast<uint32_t>(activations.size());
    for (size_t offset = 0; offset < x.q8.size(); offset += 4) label(offset, next++);
    for (uint32_t i = 0; i < activations.size(); ++i)
        label(activations[i].axis * x.k + activations[i].k0, i);
    const auto tagged = images(false, x.q8, x.sx, x.m, x.k, packed);
    auto probe = std::make_unique<Capture>(true);
    auto& tap = *probe;
    tap.weights = weights;
    tap.activations = tagged;
    auto& labels = tap.labels;
    AsicClient client(std::move(probe));
    AsicTiler tiler(client, overlap, false);
    std::vector<float> out(x.m * packed.n_out);
    require(client.reset().ok() && tiler.execute_projection(packed, x, out).ok(), "host mapping probe failed");
    labels.commands = tap.trace.str();
    labels.host.assign(out.size(), out.size());
    for (size_t i = 0; i < out.size(); ++i) {
        const uint32_t tag = f32_to_bits(out[i]) - Labels::base;
        require(tag < out.size() && labels.host[tag] == out.size(), "missing or duplicated host result");
        labels.host[tag] = i;
    }
    return std::move(labels);
}

}  // namespace accord
