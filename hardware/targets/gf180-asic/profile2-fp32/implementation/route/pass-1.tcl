# source-def 5b86b08922ea2f813a8580a40a72f0ca0ba2c14bd63e73b665c1dc559900865b
set stage 1
# Match the characterized register cells while keeping their read-data buffers.
upgrade _53143_ dfxtp_4 dfxtp_2 4568480 2610720 R0
upgrade _53145_ dfxtp_4 dfxtp_2 4710720 2626400 R0
upgrade _53150_ dfxtp_4 dfxtp_2 4928000 2610720 R0
upgrade _53151_ dfxtp_4 dfxtp_2 5003040 2626400 R0
# Move only the snapshot gate two buffers up its parent branch.
set pin [[$block findInst _45958_] findITerm A]
if {[$pin getNet] ne [source_net clknet_leaf_6_clk_PAD2CORE]} {error "Unexpected snapshot gate parent"}
$pin disconnect
$pin connect [source_net clknet_1_0__leaf_clk_PAD2CORE]
# Move only the meta gate two buffers up its parent branch.
set pin [[$block findInst _45807_] findITerm A]
if {[$pin getNet] ne [source_net delaynet_7_link]} {error "Unexpected meta gate parent"}
$pin disconnect
$pin connect [source_net delaynet_15_link]
# Correct excess fanout
set diode [$block findInst {ANTENNA_229}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
# Increase drive for over-capacitance or slow signals
upgrade {_45792_} oai21_2 oai21_4 3998400 2610720 R0
upgrade {_45115_} oai21_2 oai21_4 1033760 1669920 R0
upgrade {_45247_} oai21_2 oai21_4 3924480 2250080 R0
upgrade {_29814_} aoi211_2 aoi211_4 3323040 1081920 MX
branch {_16300_} 1 buff_4 5578720 2477440 MX {fanout1120/A}
branch {_16952_} 2 buff_4 3349920 1301440 MX {fanout140/A}
upgrade {_34160_} nor2_2 nor2_4 6496000 2657760 R0
upgrade {_36390_} aoi21b_2 aoi21b_4 1765120 1254400 MX
upgrade {_38024_} aoi21_2 aoi21_4 1804320 1160320 MX
upgrade {fanout1133} buff_2 buff_4 4085760 3669120 MX
upgrade {fanout1151} buff_2 buff_4 4147360 3731840 MX
upgrade {fanout1156} buff_2 buff_4 4164160 3731840 MX
upgrade {fanout1201} buff_2 buff_4 3895360 3794560 MX
upgrade {fanout1287} buff_2 buff_4 4111520 3731840 MX
upgrade {fanout1997} buff_2 buff_4 5174400 3755360 R0
upgrade {fanout617} buff_2 buff_4 3962560 3935680 MX
# Guard the fastest data endpoints
branch {_05223_} 3 buff_2 4060000 3167360 MX {_53822_/D}
branch {eco_1_3_net} 4 buff_2 4053280 3167360 MX {_53822_/D}
branch {_00811_} 5 buff_2 3931200 2022720 MX {_55711_/D}
branch {_00812_} 6 buff_2 3990560 2038400 MX {_55712_/D}
branch {_00838_} 7 buff_2 6814080 3410400 R0 {_55738_/D}
branch {_00911_} 8 buff_2 2161600 1105440 R0 {_55811_/D}
branch {_00961_} 9 buff_2 2079840 1230880 R0 {_55861_/D}
branch {_00990_} 10 buff_2 2327360 1042720 R0 {_55890_/D}
branch {_00992_} 11 buff_2 2271360 1042720 R0 {_55892_/D}
branch {_01002_} 12 buff_2 2316160 995680 R0 {_55902_/D}
branch {_01004_} 13 buff_2 2272480 972160 MX {_55904_/D}
branch {_01006_} 14 buff_2 2279200 972160 MX {_55906_/D}
branch {_01008_} 15 buff_2 2345280 1027040 R0 {_55908_/D}
branch {_01012_} 16 buff_2 2266880 948640 R0 {_55912_/D}
# Place protection next to each affected metal fragment
protect {_06935_} 17 5530560 2657760 R0
protect {_06949_} 18 5551840 2657760 R0
protect {_07371_} 19 2192960 1003520 MX
protect {_07389_} 20 2985920 1176000 MX
protect {_07453_} 21 4661440 1293600 R0
protect {_07753_} 22 5037760 3810240 MX
protect {_07962_} 23 5137440 909440 MX
protect {_08177_} 24 4337760 3841600 MX
protect {_08302_} 25 2321760 1293600 R0
protect {_08324_} 26 4346720 1285760 MX
protect {_08325_} 27 2195200 1277920 R0
protect {_08704_} 28 2791040 3763200 MX
protect {_08819_} 29 1713600 2399040 MX
protect {_08877_} 30 1710240 2399040 MX
protect {_08968_} 31 2237760 3771040 R0
protect {_09022_} 32 2144800 2500960 R0
protect {_09044_} 33 3043040 2446080 MX
protect {_09101_} 34 1906240 2414720 MX
protect {_09112_} 35 2852640 3747520 MX
protect {_09128_} 36 2839200 3747520 MX
protect {_09147_} 37 1756160 2391200 R0
protect {_09147_} 38 1749440 2399040 MX
protect {_09358_} 39 1207360 3747520 MX
protect {_09367_} 40 3144960 3755360 R0
protect {_12396_} 41 6772640 3198720 MX
protect {_13409_} 42 2952320 3747520 MX
protect {_13484_} 43 4478880 3794560 MX
protect {_13805_} 44 3699360 4029760 MX
protect {_14069_} 45 5801600 1152480 R0
protect {_14563_} 46 4044320 972160 MX
protect {_15833_} 47 6037920 2422560 R0
protect {_15932_} 48 6249600 2406880 R0
protect {_16353_} 49 6163360 2422560 R0
protect {_16952_} 50 2951200 1246560 R0
protect {_21952_} 51 2065280 2508800 MX
protect {_22263_} 52 3794560 2344160 R0
protect {_24753_} 53 5741120 3747520 MX
protect {_26040_} 54 4936960 3771040 R0
protect {i_chip_core.core_rst_n} 55 3438400 1011360 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[107\]} 56 5970720 2399040 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[14\]} 57 2607360 1113280 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[15\]} 58 3477600 1223040 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[16\]} 59 3614240 1262240 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[17\]} 60 3542560 1230880 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[56\]} 61 3092320 1128960 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[89\]} 62 4925760 2500960 R0
protect {i_chip_core.matrix_fp32.controller.d_n\[6\]} 63 3307360 964320 R0
protect {i_chip_core.matrix_fp32.controller.read_tail\[2\]} 64 5955040 1152480 R0
protect {i_chip_core.matrix_fp32.engine.scale.a\[159\]} 65 3063200 2406880 R0
protect {i_chip_core.matrix_fp32.engine.scale.result\[20\]} 66 4471040 3959200 R0
protect {i_chip_core.matrix_fp32.engine.scale.run_acc\[0\]} 67 4822720 3967040 MX
protect {i_chip_core.matrix_fp32.engine.scale.run_acc\[2\]} 68 4767840 3959200 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.b_s5\[15\]} 69 3342080 3888640 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[13\]} 70 3081120 3747520 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[15\]} 71 3316320 3747520 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[9\]} 72 2699200 3771040 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.valid\[4\]} 73 3181920 3771040 R0
protect {i_chip_core.matrix_fp32.engine.sw_received\[0\]} 74 5173280 2399040 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].bank_q\[31\]} 75 5971840 1207360 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].bank_q\[22\]} 76 3592960 2657760 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].macro_data\[13\]} 77 4373600 2649920 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].macro_data\[23\]} 78 4957120 2665600 MX
protect {in_bidir__27___pad_buf_net} 79 6772640 2963520 MX
protect {net10006} 80 2178400 2493120 MX
protect {net10008} 81 2172800 2414720 MX
protect {net10021} 82 1279040 2618560 MX
protect {net10038} 83 1849120 3755360 R0
protect {net10056} 84 5768000 4163040 R0
protect {net10061} 85 5975200 4131680 R0
protect {net10064} 86 6864480 2344160 R0
protect {net10068} 87 5921440 4123840 MX
protect {net10085} 88 5807200 4163040 R0
protect {net10087} 89 5868800 4116000 R0
protect {net10104} 90 5832960 4163040 R0
protect {net10127} 91 5820640 2508800 MX
protect {net10149} 92 5943840 2485280 R0
protect {net10158} 93 4819360 3755360 R0
protect {net10175} 94 6248480 1254400 MX
protect {net10176} 95 3802400 1897280 MX
protect {net10190} 96 5435360 2649920 MX
protect {net10282} 97 5647040 2634240 MX
protect {net10282} 98 5661600 2634240 MX
protect {net10321} 99 1060640 2383360 MX
protect {net10324} 100 3447360 2438240 R0
protect {net10341} 101 4786880 4092480 MX
protect {net10386} 102 3506720 4100320 R0
protect {net10389} 103 3253600 4084640 R0
protect {net10394} 104 1966720 2524480 MX
protect {net10395} 105 2354240 2587200 MX
protect {net10415} 106 6005440 4037600 R0
protect {net10433} 107 5598880 4014080 MX
protect {net10435} 108 5679520 2563680 R0
protect {net10454} 109 1964480 2665600 MX
protect {net10455} 110 2092160 2649920 MX
protect {net10456} 111 2168320 2657760 R0
protect {net10468} 112 5875520 4021920 R0
protect {net10503} 113 4176480 2391200 R0
protect {net10508} 114 3687040 1928640 MX
protect {net10516} 115 5955040 4092480 MX
protect {net10628} 116 5999840 4131680 R0
protect {net10657} 117 957600 1803200 MX
protect {net10665} 118 1055040 3394720 R0
protect {net10701} 119 1708000 1254400 MX
protect {net10783} 120 4359040 917280 R0
protect {net10790} 121 5252800 1042720 R0
protect {net10796} 122 2405760 1301440 MX
protect {net10806} 123 3907680 2359840 R0
protect {net10823} 124 5206880 3763200 MX
protect {net10851} 125 3001600 1277920 R0
protect {net10901} 126 1722560 1254400 MX
protect {net10913} 127 3543680 1293600 R0
protect {net10932} 128 4434080 995680 R0
protect {net10939} 129 6580000 893760 MX
protect {net10992} 130 4174240 3559360 MX
protect {net10993} 131 6938400 2132480 MX
protect {net11020} 132 4854080 2563680 R0
protect {net11030} 133 4656960 1301440 MX
protect {net11030} 134 4659200 1301440 MX
protect {net11088} 135 2656640 1081920 MX
protect {net11147} 136 4172000 1920800 R0
protect {net11159} 137 4082400 1332800 MX
protect {net11174} 138 4920160 2516640 R0
protect {net11178} 139 5969600 2626400 R0
protect {net11193} 140 6269760 2391200 R0
protect {net11207} 141 5457760 3763200 MX
protect {net11238} 142 3130400 3802400 R0
protect {net11278} 143 2974720 1246560 R0
protect {net11282} 144 3445120 1230880 R0
protect {net11286} 145 3557120 1136800 R0
protect {net11297} 146 2507680 1230880 R0
protect {net11311} 147 4239200 1097600 MX
protect {net11312} 148 3488800 1105440 R0
protect {net11317} 149 3725120 1207360 MX
protect {net11319} 150 3327520 1121120 R0
protect {net11322} 151 3864000 1230880 R0
protect {net11376} 152 5122880 3920000 MX
protect {net1249} 153 3648960 2430400 MX
protect {net1606} 154 4064480 2979200 MX
protect {net2103} 155 4471040 3794560 MX
protect {net2142} 156 4627840 3786720 R0
branch {net2149} 157 buff_4 4089120 3872960 MX {_52021_/B _49351_/B _52014_/B _49440_/B _49472_/C}
protect {net2363} 158 4826080 2430400 MX
protect {net2958} 159 3015040 2665600 MX
protect {net2985} 160 4996320 2579360 R0
protect {net3553} 161 4807040 2540160 MX
protect {net3571} 162 5600000 2657760 R0
protect {net3571} 163 5608960 2665600 MX
branch {net3668} 164 buff_4 4351200 1050560 MX {_49519_/B _30404_/A _30511_/A _27428_/A _27411_/A}
protect {net3831} 165 5055680 2414720 MX
branch {net397} 166 buff_4 1585920 2665600 MX {_36006_/A _35369_/B _36010_/A _35795_/A _35376_/B}
protect {net4055} 167 4438560 2626400 R0
protect {net4069} 168 4840640 2453920 R0
protect {net4091} 169 4174240 1818880 MX
protect {net643} 170 4396000 3904320 MX
protect {net9838} 171 5523840 2649920 MX
protect {net9838} 172 5526080 2649920 MX
