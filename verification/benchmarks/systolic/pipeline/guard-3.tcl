# source-def cda7e4beb493546d2be712a756c9431e68dbb59a78a2241c962a1d760e7330e4
set stage 3
# Increase drive for over-capacitance or slow signals
upgrade {_47195_} nor2_2 nor2_4 4464320 2540160 MX
# Place protection next to each affected metal fragment
protect {_18822_} 1 6157760 2399040 MX
protect {_24885_} 2 1669920 2391200 R0
