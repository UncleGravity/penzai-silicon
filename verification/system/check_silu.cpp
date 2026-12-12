#include "penzai/packing.hpp"
#include <iostream>
int main() {
    uint32_t x, y;
    int count = 0;
    while (std::cin >> std::hex >> x >> y) {
        auto actual = penzai::apply_act_bits(x, penzai::ActMode::Silu);
        if (actual != y) {std::cerr << std::hex << x << " " << actual << " " << y << '\n'; return 1;}
        ++count;
    }
    if (count != 8200) return 2;
    std::cout << "PASS " << count << " Penzai outputs\n";
}
