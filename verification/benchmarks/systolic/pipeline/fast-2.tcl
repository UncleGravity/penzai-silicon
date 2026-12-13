# source-def 707d63e5a0812dc9ebd84a61819f3ec2906d6c0405f73bc3da37566c971c91a1
set stage 2
# Increase drive for over-capacitance or slow signals
upgrade {_41274_} aoi21b_2 aoi21b_4 1712480 1113280 MX
# Guard the fastest data endpoints
branch {net5331} 1 buff_2 3847200 2085440 MX {_54016_/D}
branch {_01259_} 2 buff_2 3513440 948640 R0 {_55820_/D}
branch {_01269_} 3 buff_2 3414880 1042720 R0 {_55830_/D}
branch {_01270_} 4 buff_2 3529120 1011360 R0 {_55831_/D}
branch {_01275_} 5 buff_2 3319680 987840 MX {_55836_/D}
branch {_01282_} 6 buff_2 3398080 1003520 MX {_55843_/D}
branch {_01283_} 7 buff_2 3336480 1003520 MX {_55844_/D}
branch {_01285_} 8 buff_2 3451840 1011360 R0 {_55846_/D}
branch {_01291_} 9 buff_2 3452960 972160 MX {_55852_/D}
branch {_01302_} 10 buff_2 3570560 917280 R0 {_55863_/D}
branch {_01303_} 11 buff_2 3631040 909440 MX {_55864_/D}
branch {_01305_} 12 buff_2 3644480 893760 MX {_55866_/D}
branch {_01306_} 13 buff_2 3610880 925120 MX {_55867_/D}
# Place protection next to each affected metal fragment
protect {_10178_} 14 4702880 2391200 R0
protect {_10377_} 15 1638560 1277920 R0
protect {_11371_} 16 4109280 1293600 R0
protect {_11471_} 17 4010720 1285760 MX
protect {_12331_} 18 2240000 2626400 R0
protect {_17343_} 19 5223680 964320 R0
protect {_18737_} 20 5029920 2618560 MX
protect {clknet_leaf_6_clk_PAD2CORE_regs} 21 3140480 2665600 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[18\]} 22 3360000 1160320 MX
protect {net3865} 23 2387840 2657760 R0
protect {net3865} 24 2355360 2665600 MX
protect {net8384} 25 1047200 2210880 MX
protect {net8578} 26 1585920 2391200 R0
protect {net9110} 27 4261600 2610720 R0
protect {net9394} 28 6379520 1003520 MX
protect {net9414} 29 4385920 1277920 R0
protect {net9484} 30 2679040 1277920 R0
protect {net9484} 31 2681280 1277920 R0
