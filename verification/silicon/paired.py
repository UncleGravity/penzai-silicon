"""Exact Q8 example shared by the powered-pin simulator and the standalone bench."""

from pathlib import Path
import struct
import sys

# Each group has 32 identical samples. The two weight groups use opposite
# signs and scales 1/16, 1/8. The exact answer in column j (one-based)
# is j * (2*x0*s0 - 4*x1*s1), independent of the model's rounding code.
X = [[a] * 32 + [b] * 32 for a, b in [(1, 1), (2, -3), (-3, 2)]]
SX = [[1/8, 1/4], [1/4, 1/8], [1/16, 1/2]]
W = [[sign * j for j in range(1, 17)] for sign in [1, -1] for _ in range(32)]
SW = [[1/16] * 16, [1/8] * 16]
Y = [a * j for a in (-0.75, 2.5, -4.375) for j in range(1, 17)]
EXPECTED = struct.pack("<48f", *Y)


def header(path):
    # Only build products contain expanded arrays. Penzai packs its own weights.
    def array(name, values, kind="uint8_t"):
        return f"constexpr {kind} {name}[] = {{" + ",".join(map(str, values)) + "};\n"

    path.write_text(
        "namespace tile {\n"
        + array("input", (v & 255 for row in X for v in row))
        + array("sx", struct.pack("<6e", *sum(SX, [])))
        + array("weights", sum(W, []), "int8_t")
        + array("sw", struct.pack("<32e", *sum(SW, [])))
        + array("expected", EXPECTED)
        + array("doubled", struct.pack("<16f", *(2 * v for v in Y[:16])))
        + "}\n"
    )


if __name__ == "__main__":
    header(Path(sys.argv[1]))
