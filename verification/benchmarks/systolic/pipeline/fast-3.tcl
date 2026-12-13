# source-def e30b7db26d17725fb6714fac270166e93c3260e40df4a16ab7f3160b16d05ec6
set stage 3
# Guard the fastest data endpoint.
branch {_01258_} 1 buff_2 3435040 995680 R0 {_55819_/D}
# The two earlier diode connections shared a Metal4 jog. Spread them
# along the affected Metal3 segment between the two multiplexers.
relocate {eco_1_85} diode_2 2184000 2610720 R0
relocate {eco_2_18} diode_2 2108960 2618560 MX
