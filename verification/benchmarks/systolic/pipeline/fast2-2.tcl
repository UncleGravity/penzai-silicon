# source-def 0fa5d056831f8e5a954dd993aecd1131362dce296185b62ac8b7d9e87765ebe6
set stage 2
# Increase drive for over-capacitance or slow signals
upgrade {_46429_} oai21_2 oai21_4 4048800 2391200 R0
# The remote loads of the NOR3 share one midpoint repeater.
set parent [source_net _17794_]
set branch_net [source_net eco_1_1_net]
foreach inst {_30869_ _35110_} {
    set t [[$block findInst $inst] findITerm B]
    if {[$t getNet] ne $parent} {error "Unexpected NOR3 net"}
    $t disconnect
    $t connect $branch_net
}
upgrade {fanout1366} buff_2 buff_4 3842720 2438240 R0
upgrade {fanout333} buff_2 buff_4 4127200 2399040 MX
# Guard the fastest data endpoints
branch {_04981_} 2 buff_2 1023680 1912960 MX {_54055_/D}
branch {_04249_} 3 buff_2 1011360 1795360 R0 {_54099_/D}
branch {_05459_} 4 buff_2 1019200 1834560 MX {_54120_/D}
branch {_05988_} 5 buff_2 904960 2077600 R0 {_54240_/D}
branch {net7073} 6 buff_2 1023680 1348480 MX {_54247_/D}
branch {_04269_} 7 buff_2 1083040 2156000 R0 {_54260_/D}
branch {_04986_} 8 buff_2 1049440 1662080 MX {_54262_/D}
branch {_04813_} 9 buff_2 943040 1536640 MX {_54264_/D}
branch {_04960_} 10 buff_2 976640 1403360 R0 {_54266_/D}
branch {_01243_} 11 buff_2 3021760 1066240 MX {_55998_/D}
branch {_01244_} 12 buff_2 2916480 1066240 MX {_55999_/D}
branch {_01245_} 13 buff_2 2820160 995680 R0 {_56000_/D}
branch {_01246_} 14 buff_2 2783200 1011360 R0 {_56001_/D}
branch {_01247_} 15 buff_2 3029600 1003520 MX {_56002_/D}
branch {_01248_} 16 buff_2 2965760 1011360 R0 {_56003_/D}
branch {_01249_} 17 buff_2 2900800 1003520 MX {_56004_/D}
branch {eco_1_57_net} 18 buff_2 2848160 1128960 MX {_56008_/D}
branch {_01254_} 19 buff_2 2690240 1034880 MX {_56009_/D}
branch {eco_1_58_net} 20 buff_2 3968160 1121120 R0 {_56011_/D}
branch {_01258_} 21 buff_2 3121440 1074080 R0 {_56013_/D}
branch {_01259_} 22 buff_2 2925440 1097600 MX {_56014_/D}
branch {_01260_} 23 buff_2 3003840 1019200 MX {_56015_/D}
branch {_01261_} 24 buff_2 2959040 972160 MX {_56016_/D}
branch {_01262_} 25 buff_2 2838080 1081920 MX {_56017_/D}
branch {_01263_} 26 buff_2 2807840 1050560 MX {_56018_/D}
branch {eco_1_61_net} 27 buff_2 2791040 1089760 R0 {_56020_/D}
branch {_01266_} 28 buff_2 3017280 1027040 R0 {_56021_/D}
branch {_01267_} 29 buff_2 3073280 1019200 MX {_56022_/D}
branch {_01268_} 30 buff_2 3015040 1097600 MX {_56023_/D}
branch {_01269_} 31 buff_2 2943360 1113280 MX {_56024_/D}
branch {_01270_} 32 buff_2 3136000 1042720 R0 {_56025_/D}
branch {_01271_} 33 buff_2 3157280 1027040 R0 {_56026_/D}
branch {_01272_} 34 buff_2 2994880 1050560 MX {_56027_/D}
branch {_01273_} 35 buff_2 2860480 1042720 R0 {_56028_/D}
branch {_01274_} 36 buff_2 2701440 1003520 MX {_56029_/D}
branch {_01279_} 37 buff_2 2860480 1019200 MX {_56034_/D}
branch {_01280_} 38 buff_2 2768640 1003520 MX {_56035_/D}
branch {_01281_} 39 buff_2 2868320 1003520 MX {_56036_/D}
branch {_01284_} 40 buff_2 2623040 964320 R0 {_56039_/D}
branch {_01286_} 41 buff_2 2602880 956480 MX {_56041_/D}
branch {_01288_} 42 buff_2 2651040 995680 R0 {_56043_/D}
branch {_01290_} 43 buff_2 2856000 925120 MX {_56045_/D}
branch {_01291_} 44 buff_2 2898560 917280 R0 {_56046_/D}
branch {_01292_} 45 buff_2 2864960 940800 MX {_56047_/D}
branch {_01293_} 46 buff_2 2916480 956480 MX {_56048_/D}
branch {_01294_} 47 buff_2 3008320 956480 MX {_56049_/D}
branch {_01299_} 48 buff_2 3043040 948640 R0 {_56054_/D}
branch {_01300_} 49 buff_2 3055360 917280 R0 {_56055_/D}
branch {_01301_} 50 buff_2 3046400 972160 MX {_56056_/D}
branch {_01302_} 51 buff_2 3057600 948640 R0 {_56057_/D}
branch {_01303_} 52 buff_2 3140480 1003520 MX {_56058_/D}
branch {_01304_} 53 buff_2 2983680 987840 MX {_56059_/D}
branch {_01305_} 54 buff_2 2816800 1027040 R0 {_56060_/D}
branch {_02441_} 55 buff_2 2093280 1246560 R0 {_57213_/D}
branch {_02445_} 56 buff_2 2322880 1105440 R0 {_57217_/D}
branch {_02447_} 57 buff_2 2233280 1238720 MX {_57219_/D}
branch {_02453_} 58 buff_2 2357600 1230880 R0 {_57225_/D}
branch {_02461_} 59 buff_2 2219840 1254400 MX {_57233_/D}
branch {_02464_} 60 buff_2 2219840 1113280 MX {_57236_/D}
branch {_02465_} 61 buff_2 2349760 1254400 MX {_57237_/D}
branch {_02467_} 62 buff_2 2358720 1128960 MX {_57239_/D}
branch {eco_1_74_net} 63 buff_2 2281440 1066240 MX {_57285_/D}
branch {eco_1_75_net} 64 buff_2 3726240 2085440 MX {_57321_/D}
branch {eco_1_78_net} 65 buff_2 3755360 2054080 MX {_57353_/D}
branch {eco_1_81_net} 66 buff_2 3853920 2093280 R0 {_57385_/D}
branch {eco_1_84_net} 67 buff_2 3745280 2069760 MX {_57417_/D}
branch {eco_1_86_net} 68 buff_2 3702720 2054080 MX {_57425_/D}
branch {_03843_} 69 buff_2 6268640 1066240 MX {_58615_/D}
# Place protection next to each affected metal fragment
protect {_09804_} 70 4699520 1277920 R0
protect {_10389_} 71 2153760 1301440 MX
protect {_11529_} 72 5325600 3747520 MX
protect {_13403_} 73 4173120 2602880 MX
protect {_17948_} 74 4376960 3786720 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[17\]} 75 3069920 3849440 R0
protect {net9639} 76 4782400 909440 MX
protect {net9647} 77 5046720 893760 MX
protect {net9893} 78 6093920 2391200 R0
protect {net9933} 79 6767040 3198720 MX
protect {net9940} 80 5486880 3747520 MX
protect {net9940} 81 5489120 3747520 MX
