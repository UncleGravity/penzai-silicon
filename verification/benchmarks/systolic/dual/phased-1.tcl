# source-def 0447ad847da91009df8b652a7d46aa9605888dad75e2254b7a336f73a369b2bf
set stage 1
# Share three nearby sinks with a sibling clock buffer. Keep the same depth.
set root [source_net clknet_5_11__leaf_clk_PAD2CORE_regs]
set orig [source_net clknet_leaf_15_clk_PAD2CORE_regs]
set m [stage_cell 0 clkbuff_8 3656800 2649920 MX]
set local [odb::dbNet_create $block clknet_leaf_extra_clk_PAD2CORE_regs]
$local setSigType CLOCK
[$m findITerm A] connect $root
[$m findITerm Y] connect $local
foreach inst {_48909_ _48877_ _48878_} {
    set t [[$block findInst $inst] findITerm CLK]
    if {[$t getNet] ne $orig} {error "Unexpected leaf for $inst"}
    $t disconnect
    $t connect $local
}
# Correct excess fanout
# Increase drive for over-capacitance or slow signals
upgrade {_43124_} nor2_2 nor2_4 3892000 1764000 R0
upgrade {_26243_} nor2_2 nor2_4 2413600 2555840 MX
branch {_07376_} 1 buff_4 4457600 2446080 MX {fanout1336/A fanout1327/A}
upgrade {_40968_} nor2_2 nor2_4 1187200 1246560 R0
upgrade {_45606_} nor2_2 nor2_4 1295840 1152480 R0
upgrade {fanout1249} buff_2 buff_4 4356800 1207360 MX
upgrade {fanout3017} buff_2 buff_4 2309440 1097600 MX
# Guard the fastest data endpoints
branch {_03414_} 2 buff_2 1258880 1191680 MX {_49152_/D}
branch {_03510_} 3 buff_2 1570240 1097600 MX {_49155_/D}
branch {_03320_} 4 buff_2 1290240 1183840 R0 {_49167_/D}
branch {_03576_} 5 buff_2 1671040 1034880 MX {_49175_/D}
branch {_03354_} 6 buff_2 1751680 1097600 MX {_49186_/D}
branch {_04505_} 7 buff_2 1720320 1262240 R0 {_49250_/D}
branch {_03202_} 8 buff_2 1675520 1050560 MX {_49253_/D}
branch {_00157_} 9 buff_2 5097120 980000 R0 {_51427_/D}
branch {_00166_} 10 buff_2 4907840 1027040 R0 {_51436_/D}
branch {_00170_} 11 buff_2 4780160 1144640 MX {_51440_/D}
branch {_00182_} 12 buff_2 5602240 948640 R0 {_51452_/D}
branch {_00185_} 13 buff_2 5559680 980000 R0 {_51455_/D}
branch {net4117} 14 buff_2 4641280 4139520 MX {_51544_/D}
# Place protection next to each affected metal fragment
protect {_04865_} 15 4504640 1011360 R0
protect {_05115_} 16 5150880 1003520 MX
protect {_05377_} 17 1907360 1301440 MX
protect {_05383_} 18 1047200 2555840 MX
protect {_05415_} 19 1738240 3755360 R0
protect {_05415_} 20 1736000 3755360 R0
protect {_05428_} 21 2291520 2391200 R0
protect {_05428_} 22 2298240 2399040 MX
protect {_05460_} 23 2945600 2579360 R0
protect {_05803_} 24 3615360 1223040 MX
protect {_06356_} 25 4118240 1293600 R0
protect {_06548_} 26 5239360 2430400 MX
protect {_06674_} 27 4456480 1301440 MX
protect {_06703_} 28 4205600 1254400 MX
protect {_06706_} 29 4729760 2477440 MX
protect {_06829_} 30 5428640 2391200 R0
protect {_06829_} 31 5430880 2391200 R0
protect {_06926_} 32 6448960 2657760 R0
protect {_07032_} 33 5977440 3755360 R0
protect {_07077_} 34 6028960 3747520 MX
protect {_07091_} 35 6151040 2642080 R0
protect {_07106_} 36 5984160 3747520 MX
protect {_07591_} 37 1824480 2391200 R0
protect {_07658_} 38 1126720 1136800 R0
protect {_07660_} 39 1868160 1097600 MX
protect {_09985_} 40 3963680 1270080 MX
protect {_10005_} 41 4903360 2500960 R0
protect {_12512_} 42 3678080 3739680 R0
protect {_12526_} 43 2217600 4116000 R0
protect {_12532_} 44 2196320 4123840 MX
protect {_12842_} 45 1890560 3747520 MX
protect {_12873_} 46 2627520 3998400 MX
protect {_12898_} 47 2308320 3990560 R0
protect {_12909_} 48 1832320 2406880 R0
protect {_12922_} 49 2216480 3959200 R0
protect {_12931_} 50 2820160 3943520 R0
protect {_12934_} 51 1705760 2438240 R0
protect {_12947_} 52 2051840 3920000 MX
protect {_12960_} 53 1682240 2461760 MX
protect {_13003_} 54 2164960 3833760 R0
protect {_13009_} 55 2823520 3833760 R0
protect {_13123_} 56 2866080 2626400 R0
protect {_13134_} 57 2241120 3912160 R0
protect {_13166_} 58 1832320 2610720 R0
protect {_13218_} 59 1721440 2634240 MX
protect {_13249_} 60 1985760 3755360 R0
protect {_13275_} 61 1925280 3747520 MX
protect {_15681_} 62 1938720 1011360 R0
protect {_15708_} 63 1882720 1027040 R0
protect {_16421_} 64 6285440 2665600 MX
protect {_16684_} 65 6109600 2665600 MX
protect {_16728_} 66 6051360 2665600 MX
protect {_17728_} 67 5904640 3833760 R0
protect {_19628_} 68 4832800 1301440 MX
protect {_19628_} 69 4830560 1301440 MX
protect {_19857_} 70 4724160 995680 R0
protect {_21645_} 71 5421920 2524480 MX
protect {_21719_} 72 5563040 2516640 R0
protect {_21727_} 73 5320000 2548000 R0
protect {_21739_} 74 4532640 1144640 MX
protect {_23120_} 75 1180480 1168160 R0
protect {_23805_} 76 6061440 2461760 MX
protect {clknet_leaf_15_clk_PAD2CORE_regs} 77 1919680 3771040 R0
protect {i_chip_core.core_rst_n} 78 2600640 2665600 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[102\]} 79 5353600 2532320 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[107\]} 80 4172000 3159520 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[125\]} 81 6146560 2493120 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[4\]} 82 2798880 1144640 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[4\]} 83 2814560 1144640 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[50\]} 84 4004000 1152480 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[74\]} 85 2896320 2548000 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[79\]} 86 3104640 2649920 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[8\]} 87 2810080 1183840 R0
branch {i_chip_core.matrix_fp32.engine.d_m\[2\]} 88 buff_4 3612000 948640 R0 {_45080_/A _45001_/D _44901_/A _45191_/A _47845_/A}
protect {i_chip_core.matrix_fp32.engine.d_m\[3\]} 89 4129440 964320 R0
protect {i_chip_core.matrix_fp32.engine.dot_acc\[1\]\[19\]} 90 1162560 3763200 MX
protect {i_chip_core.matrix_fp32.engine.dot_acc\[1\]\[8\]} 91 2264640 2500960 R0
protect {i_chip_core.matrix_fp32.engine.dot_acc\[3\]\[11\]} 92 1930880 2508800 MX
protect {i_chip_core.matrix_fp32.engine.dot_other\[1\]\[19\]} 93 2446080 4131680 R0
protect {i_chip_core.matrix_fp32.engine.dot_other\[2\]\[7\]} 94 1638560 3802400 R0
protect {i_chip_core.matrix_fp32.engine.dot_other\[3\]\[8\]} 95 1792000 3778880 MX
protect {i_chip_core.matrix_fp32.engine.dot_other\[6\]\[3\]} 96 1440320 3967040 MX
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[0\]} 97 5024320 2618560 MX
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[0\]} 98 5032160 2610720 R0
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[20\]} 99 6783840 3096800 R0
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[8\]} 100 5098240 3747520 MX
protect {i_chip_core.matrix_fp32.engine.ep_in_lane\[3\]} 101 5342400 2453920 R0
protect {i_chip_core.matrix_fp32.engine.sc_out_acc\[22\]} 102 6097280 2649920 MX
protect {i_chip_core.matrix_fp32.engine.sc_out_acc\[22\]} 103 6095040 2649920 MX
protect {i_chip_core.matrix_fp32.engine.sc_out_acc\[5\]} 104 5476800 2634240 MX
protect {i_chip_core.matrix_fp32.engine.sc_out_acc\[5\]} 105 5479040 2634240 MX
protect {i_chip_core.matrix_fp32.frontend.newest_word\[28\]} 106 6767040 1411200 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].bank_q\[2\]} 107 2225440 1136800 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].bank_q\[5\]} 108 2428160 1066240 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].macro_data\[29\]} 109 4217920 1301440 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].request_data\[27\]} 110 3948000 1301440 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].bank_q\[16\]} 111 4608800 1223040 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_data\[27\]} 112 3351040 2516640 R0
branch {net1003} 113 buff_4 2011520 2461760 MX {fanout1001/A fanout1002/A _43894_/A _43880_/D _44184_/A}
protect {net1228} 114 4929120 2406880 R0
protect {net1336} 115 6091680 2626400 R0
branch {net1508} 116 buff_4 2410240 2665600 MX {_25119_/A _24694_/A _24692_/A _25120_/A _24703_/A}
protect {net1715} 117 1890560 2430400 MX
protect {net1955} 118 4886560 1191680 MX
branch {net2161} 119 buff_4 1489600 3872960 MX {_24636_/A _24659_/D _24664_/A _33877_/B _24645_/B}
protect {net233} 120 5482400 2626400 R0
protect {net2864} 121 5009760 2548000 R0
protect {net2915} 122 1536640 1301440 MX
protect {net2982} 123 4849600 2422560 R0
branch {net2993} 124 buff_4 1090880 1473920 MX {_41125_/C _24666_/A _41085_/C _41098_/C _41092_/S1}
protect {net3095} 125 3067680 2657760 R0
protect {net3101} 126 1596000 1301440 MX
protect {net3130} 127 5557440 1262240 R0
protect {net3292} 128 4859680 2563680 R0
branch {net344} 129 buff_4 4176480 1426880 MX {_31126_/A _34152_/A _34148_/A _34335_/A _34224_/A}
protect {net3458} 130 6127520 3747520 MX
protect {net3458} 131 6125280 3747520 MX
protect {net3471} 132 6175680 2391200 R0
protect {net3486} 133 5473440 2399040 MX
protect {net3558} 134 2383360 2391200 R0
protect {net3588} 135 3168480 2657760 R0
protect {net5494} 136 4176480 1121120 R0
protect {net5499} 137 3157280 1301440 MX
protect {net5509} 138 2279200 2391200 R0
protect {net5510} 139 2430400 2391200 R0
protect {net5514} 140 2829120 2391200 R0
protect {net5692} 141 2812320 3747520 MX
protect {net5692} 142 2810080 3747520 MX
protect {net5714} 143 2470720 3771040 R0
protect {net5754} 144 1088640 3190880 R0
protect {net5774} 145 2862720 3763200 MX
protect {net5784} 146 3240160 2391200 R0
protect {net5785} 147 1535520 3755360 R0
protect {net5805} 148 5162080 3755360 R0
protect {net5806} 149 4431840 2422560 R0
protect {net5807} 150 5877760 3747520 MX
protect {net5807} 151 5887840 3747520 MX
protect {net5853} 152 2387840 3747520 MX
protect {net5854} 153 2321760 3755360 R0
protect {net5909} 154 5488000 2508800 MX
protect {net5919} 155 4795840 4084640 R0
protect {net5948} 156 3244640 4092480 MX
protect {net5956} 157 5172160 1246560 R0
protect {net5964} 158 2302720 3747520 MX
protect {net5996} 159 1872640 3747520 MX
protect {net6012} 160 2091040 2540160 MX
protect {net6042} 161 2933280 1246560 R0
protect {net6064} 162 5046720 2414720 MX
protect {net6094} 163 1200640 1027040 R0
protect {net6130} 164 6389600 3747520 MX
protect {net6130} 165 6399680 3747520 MX
protect {net6172} 166 6783840 1858080 R0
protect {net6181} 167 6054720 1003520 MX
protect {net6186} 168 2124640 1293600 R0
protect {net6189} 169 5022080 1113280 MX
protect {net6280} 170 6242880 2516640 R0
protect {net6295} 171 4857440 2391200 R0
protect {net6295} 172 4842880 2391200 R0
protect {net6327} 173 5196800 3755360 R0
protect {net6416} 174 5591040 2595040 R0
protect {net6419} 175 5538400 2571520 MX
protect {net6512} 176 4048800 3175200 R0
protect {net6531} 177 5007520 1254400 MX
protect {net6582} 178 3239040 940800 MX
protect {net6594} 179 4107040 1301440 MX
protect {net6630} 180 5199040 1223040 MX
protect {net6653} 181 3769920 3018400 R0
protect {net6685} 182 2727200 1081920 MX
protect {net6689} 183 2738400 1011360 R0
protect {net6690} 184 2737280 1089760 R0
