# source-def 93773da53fe09f6e415903a5c0168fdb5afd76354f76a71cb41585616f67f209
set stage 1
# Correct excess fanout
set diode [$block findInst {ANTENNA_235}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
# Split the 1.23 mm outlier onto a local leaf, preserving the parent and depth.
set root [source_net clknet_3_4_0_i_chip_core.matrix_fp32.engine.clk_meta]
set meta [source_net clknet_leaf_34_i_chip_core.matrix_fp32.engine.clk_meta]
set m [stage_cell 0 clkbuff_8 4290720 940800 MX]
set local [odb::dbNet_create $block clknet_leaf_local_i_chip_core.matrix_fp32.engine.clk_meta]
$local setSigType CLOCK
[$m findITerm A] connect $root
[$m findITerm Y] connect $local
set t [[$block findInst _51329_] findITerm CLK]
if {[$t getNet] ne $meta} {error "Unexpected META clock"}
$t disconnect
$t connect $local
# Balance two sibling FP leaves at the same depth after removing the excess diode.
set left [source_net clknet_leaf_61_i_chip_core.matrix_fp32.engine.clk_fp]
set right [source_net clknet_leaf_46_i_chip_core.matrix_fp32.engine.clk_fp]
set a [[$block findInst _49347_] findITerm CLK]
set b [[$block findInst _49652_] findITerm CLK]
if {[$a getNet] ne $left || [$b getNet] ne $right} {error "Unexpected FP clock"}
$a disconnect
$b disconnect
$a connect $right
$b connect $left
# Increase drive for over-capacitance or slow signals
upgrade {_31482_} oai211_2 oai211_4 1793120 2540160 MX
upgrade {_40758_} inv_2 inv_4 1914080 4037600 R0
upgrade {_43053_} nor2b_2 nor2b_4 3086720 4147360 R0
upgrade {_44263_} nor2_2 nor2_4 1928640 3786720 R0
upgrade {_44834_} ao31_2 ao31_4 4354560 1027040 R0
# Guard the fastest data endpoints
branch {_02995_} 1 buff_2 4023040 2618560 MX {_48980_/D}
branch {_02931_} 2 buff_2 3890880 3284960 R0 {_49310_/D}
branch {_02733_} 3 buff_2 3850560 3230080 MX {_49311_/D}
branch {net4291} 4 buff_2 4164160 2932160 MX {_49347_/D}
branch {_02480_} 5 buff_2 4047680 3096800 R0 {_49382_/D}
branch {_03698_} 6 buff_2 3729600 3057600 MX {_49452_/D}
branch {_02768_} 7 buff_2 3745280 3214400 MX {_49691_/D}
branch {_02539_} 8 buff_2 3732960 3104640 MX {_49696_/D}
branch {net4298} 9 buff_2 4086880 2320640 MX {_49861_/D}
branch {eco_1_9_net} 10 buff_2 4060000 2328480 R0 {_49861_/D}
branch {_03262_} 11 buff_2 5213600 995680 R0 {_51295_/D}
branch {_02192_} 12 buff_2 5224800 1019200 MX {_51296_/D}
branch {_03190_} 13 buff_2 5210240 956480 MX {_51298_/D}
branch {_02110_} 14 buff_2 5328960 972160 MX {_51300_/D}
branch {_02117_} 15 buff_2 5229280 980000 R0 {_51301_/D}
branch {_02079_} 16 buff_2 5216960 956480 MX {_51302_/D}
branch {_02155_} 17 buff_2 5044480 1003520 MX {_51308_/D}
branch {_03218_} 18 buff_2 4849600 1042720 R0 {_51309_/D}
branch {_03341_} 19 buff_2 5111680 925120 MX {_51314_/D}
branch {_03206_} 20 buff_2 5447680 980000 R0 {_51316_/D}
branch {_02126_} 21 buff_2 5405120 972160 MX {_51317_/D}
branch {_02099_} 22 buff_2 5340160 925120 MX {_51318_/D}
branch {_03147_} 23 buff_2 5445440 885920 R0 {_51319_/D}
branch {_02074_} 24 buff_2 5447680 925120 MX {_51325_/D}
branch {_02154_} 25 buff_2 5285280 940800 MX {_51326_/D}
branch {_02072_} 26 buff_2 5630240 901600 R0 {_51346_/D}
branch {_02100_} 27 buff_2 5229280 948640 R0 {_51353_/D}
branch {_02113_} 28 buff_2 5296480 925120 MX {_51354_/D}
branch {_02185_} 29 buff_2 5591040 956480 MX {_51357_/D}
# Place protection next to each affected metal fragment
protect {_04662_} 30 2347520 1152480 R0
protect {_04938_} 31 3988320 1340640 R0
protect {_04938_} 32 3998400 1340640 R0
protect {_04961_} 33 3852800 1301440 MX
protect {_04972_} 34 3978240 1340640 R0
protect {_05271_} 35 1505280 3747520 MX
protect {_05438_} 36 3376800 3974880 R0
protect {_06729_} 37 5033280 2391200 R0
protect {_06751_} 38 4090240 1277920 R0
protect {_07209_} 39 2114560 3841600 MX
protect {_07296_} 40 2527840 4155200 MX
protect {_07297_} 41 1759520 3763200 MX
protect {_07297_} 42 1761760 3763200 MX
protect {_09000_} 43 4308640 4139520 MX
protect {_09000_} 44 4310880 4139520 MX
protect {_09003_} 45 3727360 4131680 R0
protect {_09099_} 46 1742720 2453920 R0
protect {_09190_} 47 3915520 4006240 R0
protect {_09206_} 48 3599680 4108160 MX
protect {_09310_} 49 3290560 4061120 MX
protect {_09369_} 50 2262400 3755360 R0
protect {_09369_} 51 2260160 3755360 R0
protect {_09387_} 52 3069920 4108160 MX
protect {_10860_} 53 2329600 3747520 MX
protect {_10860_} 54 2327360 3747520 MX
protect {_10864_} 55 2651040 4006240 R0
protect {_10957_} 56 4979520 4068960 R0
protect {_11254_} 57 4728640 4014080 MX
protect {_11716_} 58 4421760 2461760 MX
protect {_11716_} 59 4434080 2461760 MX
protect {_11959_} 60 4476640 4061120 MX
protect {_11959_} 61 4484480 4053280 R0
protect {_12003_} 62 5406240 3998400 MX
protect {_12207_} 63 5694080 3990560 R0
protect {_12229_} 64 1629600 3810240 MX
protect {_12291_} 65 2385600 4092480 MX
protect {_12313_} 66 5239360 4076800 MX
protect {_12328_} 67 3374560 3990560 R0
protect {_12625_} 68 3896480 1270080 MX
protect {_12667_} 69 4027520 1285760 MX
protect {_12754_} 70 1915200 2665600 MX
protect {_12754_} 71 1945440 2665600 MX
protect {_12905_} 72 4855200 4014080 MX
protect {_12905_} 73 4867520 4014080 MX
protect {_12985_} 74 5221440 4029760 MX
protect {_13049_} 75 2455040 3778880 MX
protect {_14053_} 76 5516000 4021920 R0
protect {_14053_} 77 5521600 4014080 MX
protect {_14654_} 78 3781120 3622080 MX
protect {_14708_} 79 3794560 3614240 R0
protect {_17260_} 80 4773440 2391200 R0
protect {_17348_} 81 5943840 1176000 MX
protect {_18111_} 82 4084640 2500960 R0
protect {_18504_} 83 5278560 2657760 R0
protect {_18743_} 84 1747200 2469600 R0
protect {_18845_} 85 3967040 2563680 R0
protect {_19426_} 86 4458720 2516640 R0
protect {_20165_} 87 6155520 1230880 R0
protect {_20611_} 88 2235520 964320 R0
protect {_20613_} 89 2224320 1011360 R0
protect {_20712_} 90 3694880 1160320 MX
protect {_23142_} 91 1756160 2461760 MX
protect {_23551_} 92 5505920 2626400 R0
protect {_23551_} 93 5508160 2626400 R0
protect {_23810_} 94 3886400 1058400 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[119\]} 95 5306560 1301440 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[39\]} 96 3334240 1176000 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[54\]} 97 3963680 1215200 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[55\]} 98 3680320 1230880 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[60\]} 99 3214400 1176000 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[72\]} 100 972160 2328480 R0
protect {i_chip_core.matrix_fp32.engine.dot_other\[14\]\[12\]} 101 6040160 3967040 MX
protect {i_chip_core.matrix_fp32.engine.dot_other\[14\]\[3\]} 102 5501440 4068960 R0
protect {i_chip_core.matrix_fp32.engine.dot_other\[4\]\[11\]} 103 5247200 4029760 MX
protect {i_chip_core.matrix_fp32.engine.dot_other\[4\]\[7\]} 104 5448800 4131680 R0
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[13\]} 105 4567360 2555840 MX
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[25\]} 106 5791520 2391200 R0
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[25\]} 107 5793760 2391200 R0
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[8\]} 108 4706240 2555840 MX
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[9\]} 109 4730880 2399040 MX
protect {i_chip_core.matrix_fp32.engine.scaler.acc_s1\[31\]} 110 3755360 2391200 R0
protect {i_chip_core.matrix_fp32.engine.scaler.acc_s2\[16\]} 111 4851840 3771040 R0
protect {i_chip_core.matrix_fp32.engine.scaler.exp_diff_s3\[2\]} 112 4841760 3872960 MX
protect {i_chip_core.matrix_fp32.engine.scaler.mant_big_s3\[13\]} 113 5505920 3747520 MX
protect {i_chip_core.matrix_fp32.engine.scaler.mb\[6\]} 114 4005120 3284960 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].macro_data\[6\]} 115 1098720 1332800 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].bank_q\[18\]} 116 4922400 1238720 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].bank_q\[29\]} 117 5500320 1270080 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].read_capture\[16\]} 118 4646880 1199520 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].read_capture\[23\]} 119 4773440 1230880 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].read_capture\[28\]} 120 3805760 1277920 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].request_data\[21\]} 121 5987520 1270080 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].macro_data\[18\]} 122 3112480 2399040 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_address\[1\]} 123 3469760 2649920 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_address\[9\]} 124 3214400 2665600 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_data\[10\]} 125 3013920 2399040 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_data\[27\]} 126 3461920 2391200 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_data\[5\]} 127 3389120 2391200 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[3\].request_data\[20\]} 128 5727680 2649920 MX
protect {in_bidir__7___pad_buf_net} 129 4356800 893760 MX
protect {net1003} 130 4290720 4123840 MX
protect {net1003} 131 4288480 4123840 MX
protect {net1014} 132 3622080 4021920 R0
protect {net1167} 133 3536960 4045440 MX
protect {net1180} 134 3525760 3802400 R0
protect {net1180} 135 3531360 3810240 MX
protect {net1229} 136 5540640 4053280 R0
protect {net1277} 137 4870880 4006240 R0
protect {net1316} 138 1636320 4014080 MX
protect {net1404} 139 1774080 4021920 R0
protect {net1545} 140 3132640 3943520 R0
protect {net1545} 141 3127040 3935680 MX
protect {net1593} 142 2272480 3841600 MX
protect {net1618} 143 3979360 995680 R0
protect {net1770} 144 3687040 3206560 R0
protect {net213} 145 4756640 2587200 MX
protect {net2241} 146 4242560 4068960 R0
protect {net2286} 147 6535200 1034880 MX
protect {net2327} 148 5333440 1042720 R0
protect {net2743} 149 3709440 2587200 MX
protect {net2866} 150 4763360 925120 MX
branch {net2960} 151 buff_4 1517600 1152480 R0 {fanout2959/A _32771_/C _36527_/C _32849_/C _36438_/C}
protect {net3471} 152 2313920 1160320 MX
protect {net3472} 153 2352000 1160320 MX
protect {net3613} 154 5162080 2508800 MX
protect {net3615} 155 5089280 2406880 R0
protect {net3667} 156 1122240 1301440 MX
protect {net3709} 157 1637440 901600 R0
protect {net480} 158 2618560 2508800 MX
protect {net510} 159 4798080 2422560 R0
protect {net5675} 160 3579520 2469600 R0
protect {net5716} 161 3953600 1152480 R0
protect {net5763} 162 6891360 2579360 R0
protect {net5774} 163 4919040 1301440 MX
protect {net5775} 164 3149440 3763200 MX
protect {net5801} 165 6919360 3088960 MX
protect {net5879} 166 3987200 3802400 R0
protect {net5912} 167 6024480 4092480 MX
protect {net5933} 168 3879680 4116000 R0
protect {net5955} 169 2869440 3920000 MX
protect {net5968} 170 5908000 4116000 R0
protect {net5990} 171 1843520 4029760 MX
protect {net6005} 172 2913120 3904320 MX
protect {net6021} 173 4870880 3818080 R0
protect {net6053} 174 5550720 4076800 MX
protect {net6055} 175 4630080 3951360 MX
protect {net6071} 176 3447360 4100320 R0
protect {net6092} 177 6152160 3763200 MX
protect {net6106} 178 6469120 3865120 R0
protect {net6135} 179 3696000 3818080 R0
protect {net6237} 180 4966080 4053280 R0
protect {net625} 181 2696960 1034880 MX
protect {net6264} 182 6259680 2438240 R0
protect {net6268} 183 6317920 1301440 MX
protect {net6276} 184 2976960 2399040 MX
protect {net6277} 185 3149440 1003520 MX
protect {net6315} 186 3520160 4092480 MX
protect {net6361} 187 3687040 3143840 R0
protect {net6414} 188 3153920 4068960 R0
protect {net6421} 189 6009920 1254400 MX
protect {net6448} 190 3954720 1034880 MX
protect {net6462} 191 4634560 4123840 MX
protect {net6464} 192 3735200 1324960 R0
protect {net6478} 193 3951360 2563680 R0
protect {net6499} 194 6054720 3967040 MX
protect {net6501} 195 6903680 3967040 MX
protect {net6507} 196 3253600 940800 MX
branch {net6518} 197 buff_4 6266400 2453920 R0 {_42241_/B _42267_/D _42294_/B _42209_/D _41876_/A}
protect {net6523} 198 6382880 2532320 R0
protect {net6542} 199 1094240 2822400 MX
protect {net6546} 200 1092000 2822400 MX
protect {net6553} 201 6789440 4037600 R0
protect {net6553} 202 6787200 4037600 R0
protect {net6563} 203 2918720 2391200 R0
protect {net6566} 204 4817120 948640 R0
protect {net6567} 205 3445120 980000 R0
protect {net6576} 206 6891360 4045440 MX
protect {net6595} 207 6460160 3857280 MX
protect {net6603} 208 6665120 3998400 MX
protect {net6673} 209 3299520 1027040 R0
protect {net6712} 210 5645920 964320 R0
protect {net6732} 211 4743200 3794560 MX
protect {net6732} 212 4753280 3794560 MX
protect {net6749} 213 6882400 2587200 MX
protect {net6752} 214 6908160 1042720 R0
protect {net6820} 215 1621760 1081920 MX
protect {net6871} 216 4729760 1128960 MX
protect {net6909} 217 3441760 1121120 R0
protect {net6911} 218 950880 2297120 R0
protect {net6943} 219 3149440 2508800 MX
protect {net7008} 220 1834560 1136800 R0
protect {net7014} 221 1008000 1168160 R0
protect {net7020} 222 1535520 1058400 R0
protect {net7025} 223 1908480 1042720 R0
protect {net7028} 224 1789760 1128960 MX
protect {net7046} 225 1770720 1081920 MX
protect {net7055} 226 1831200 2391200 R0
protect {net7066} 227 3357760 1105440 R0
protect {net7118} 228 4325440 1230880 R0
protect {net7198} 229 960960 2242240 MX
