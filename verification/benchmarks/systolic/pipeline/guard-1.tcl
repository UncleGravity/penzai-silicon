# source-def f4442068022593e81c415c9f8cf51af046c03d964f32945986fb9cadbd79a195
set stage 1
# Tap the incoming clock two stages earlier for the snapshot gate alone.
set before [source_net clknet_leaf_1_clk_PAD2CORE]
set earlier [source_net delaynet_15_link]
set pin [[$block findInst _48336_] findITerm A]
if {[$pin getNet] ne $before} {error "Unexpected snapshot gate parent"}
$pin disconnect
$pin connect $earlier
# Guard short data paths from the earlier snapshot to the FP row.
branch {_04384_} 1 buff_2 3696000 3418240 MX {_53696_/D}
branch {eco_1_1_net} 2 buff_2 3691520 3402560 MX {_53696_/D}
branch {eco_1_2_net} 3 buff_2 3689280 3418240 MX {_53696_/D}
branch {eco_1_3_net} 4 buff_2 3702720 3418240 MX {_53696_/D}
branch {eco_1_4_net} 5 buff_2 3696000 3394720 R0 {_53696_/D}
branch {_04710_} 6 buff_2 3690400 3622080 MX {_53670_/D}
branch {eco_1_6_net} 7 buff_2 3682560 3637760 MX {_53670_/D}
branch {eco_1_7_net} 8 buff_2 3697120 3622080 MX {_53670_/D}
branch {_04503_} 9 buff_2 3771040 3418240 MX {_53695_/D}
branch {eco_1_9_net} 10 buff_2 3746400 3402560 MX {_53695_/D}
branch {_04505_} 11 buff_2 3998400 3418240 MX {_53689_/D}
# Retain protection on the parent and split the three remote data loads.
branch {net3253} 12 buff_4 5807200 2540160 MX {_43488_/S0 _43355_/D _43210_/D}
# Split a long segment where no stronger driver exists.
branch {_17374_} 13 buff_4 4866400 1128960 MX {fanout1627/A fanout1619/A}
# Increase drive for over-capacitance or slow signals
upgrade {_34043_} nor2_2 nor2_4 3176320 2430400 MX
upgrade {_44724_} nor2_2 nor2_4 3829280 980000 R0
upgrade {_46479_} nor2_2 nor2_4 4539360 2500960 R0
upgrade {_48375_} nor2_2 nor2_4 3888640 2610720 R0
upgrade {_49412_} aoi21b_2 aoi21b_4 3790080 1191680 MX
upgrade {_30465_} mux2_2 mux2_4 5438720 1254400 MX
upgrade {_30500_} mux2_2 mux2_4 4985120 909440 MX
upgrade {_31048_} nor2_2 nor2_4 4123840 3755360 R0
upgrade {_34683_} and2_2 and2_4 4614400 2414720 MX
upgrade {_38875_} oai21_2 oai21_4 6762560 1669920 R0
upgrade {_41043_} inv_2 inv_4 2971360 2571520 MX
upgrade {fanout170} buff_2 buff_4 2681280 2610720 R0
upgrade {fanout402} buff_2 buff_4 4677120 2438240 R0
upgrade {fanout724} buff_2 buff_4 4676000 2446080 MX
upgrade {fanout726} buff_2 buff_4 4739840 2406880 R0
# Guard the fastest data endpoints
branch {_01256_} 14 buff_2 4495680 940800 MX {_56081_/D}
branch {eco_1_14_net} 15 buff_2 4493440 956480 MX {_56081_/D}
branch {_01257_} 16 buff_2 4513600 995680 R0 {_56082_/D}
branch {eco_1_16_net} 17 buff_2 4520320 995680 R0 {_56082_/D}
branch {_01258_} 18 buff_2 4661440 885920 R0 {_56083_/D}
branch {eco_1_18_net} 19 buff_2 4667040 901600 R0 {_56083_/D}
branch {_01259_} 20 buff_2 4496800 901600 R0 {_56084_/D}
branch {eco_1_20_net} 21 buff_2 4495680 885920 R0 {_56084_/D}
branch {_01264_} 22 buff_2 4101440 1223040 MX {_56089_/D}
branch {eco_1_22_net} 23 buff_2 4101440 1238720 MX {_56089_/D}
branch {_01268_} 24 buff_2 3962560 956480 MX {_56093_/D}
branch {_01270_} 25 buff_2 4698400 1136800 R0 {_56095_/D}
branch {eco_1_25_net} 26 buff_2 4701760 1113280 MX {_56095_/D}
branch {_01273_} 27 buff_2 4347840 980000 R0 {_56098_/D}
branch {eco_1_27_net} 28 buff_2 4353440 964320 R0 {_56098_/D}
branch {_01274_} 29 buff_2 4692800 917280 R0 {_56099_/D}
branch {_01275_} 30 buff_2 4471040 885920 R0 {_56100_/D}
branch {eco_1_30_net} 31 buff_2 4477760 885920 R0 {_56100_/D}
branch {_01276_} 32 buff_2 4518080 917280 R0 {_56101_/D}
branch {_01277_} 33 buff_2 4370240 885920 R0 {_56102_/D}
branch {eco_1_33_net} 34 buff_2 4366880 901600 R0 {_56102_/D}
branch {_01278_} 35 buff_2 4336640 893760 MX {_56103_/D}
branch {eco_1_35_net} 36 buff_2 4334400 917280 R0 {_56103_/D}
branch {_01279_} 37 buff_2 4427360 901600 R0 {_56104_/D}
branch {eco_1_37_net} 38 buff_2 4420640 901600 R0 {_56104_/D}
branch {_01280_} 39 buff_2 4505760 972160 MX {_56105_/D}
branch {eco_1_39_net} 40 buff_2 4506880 956480 MX {_56105_/D}
branch {_01286_} 41 buff_2 4391520 972160 MX {_56111_/D}
branch {eco_1_41_net} 42 buff_2 4398240 972160 MX {_56111_/D}
branch {_01293_} 43 buff_2 4615520 901600 R0 {_56118_/D}
branch {eco_1_43_net} 44 buff_2 4599840 909440 MX {_56118_/D}
branch {_01294_} 45 buff_2 4704000 948640 R0 {_56119_/D}
branch {eco_1_45_net} 46 buff_2 4721920 932960 R0 {_56119_/D}
branch {_01295_} 47 buff_2 4560640 932960 R0 {_56120_/D}
branch {eco_1_47_net} 48 buff_2 4560640 964320 R0 {_56120_/D}
branch {_01296_} 49 buff_2 3682560 972160 MX {_56121_/D}
branch {_01299_} 50 buff_2 3448480 1003520 MX {_56124_/D}
branch {_01304_} 51 buff_2 4571840 885920 R0 {_56129_/D}
branch {eco_1_51_net} 52 buff_2 4562880 909440 MX {_56129_/D}
branch {_01305_} 53 buff_2 4488960 932960 R0 {_56130_/D}
branch {_01306_} 54 buff_2 4592000 956480 MX {_56131_/D}
branch {eco_1_54_net} 55 buff_2 4581920 964320 R0 {_56131_/D}
branch {_01307_} 56 buff_2 4520320 956480 MX {_56132_/D}
branch {eco_1_56_net} 57 buff_2 4523680 925120 MX {_56132_/D}
branch {_01316_} 58 buff_2 4680480 948640 R0 {_56141_/D}
branch {_01318_} 59 buff_2 4621120 972160 MX {_56143_/D}
branch {eco_1_59_net} 60 buff_2 4650240 987840 MX {_56143_/D}
# Place protection next to each affected metal fragment
protect {_06558_} 61 5902400 2391200 R0
protect {_06567_} 62 4010720 3716160 MX
protect {_06573_} 63 5073600 3778880 MX
protect {_06766_} 64 5409600 3935680 MX
protect {_06906_} 65 6239520 3771040 R0
protect {_07798_} 66 3116960 2414720 MX
protect {_07798_} 67 3114720 2414720 MX
protect {_07977_} 68 1963360 2665600 MX
protect {_08011_} 69 2055200 2399040 MX
protect {_08047_} 70 1529920 2399040 MX
protect {_08616_} 71 5456640 2665600 MX
protect {_09157_} 72 4735360 2391200 R0
protect {_09190_} 73 4857440 2406880 R0
protect {_10956_} 74 5499200 2399040 MX
protect {_10956_} 75 5501440 2399040 MX
protect {_10982_} 76 4460960 2657760 R0
protect {_11209_} 77 5405120 1293600 R0
protect {_11259_} 78 4298560 1285760 MX
protect {_11259_} 79 4300800 1285760 MX
protect {_11587_} 80 3160640 1285760 MX
protect {_11746_} 81 1058400 1842400 R0
protect {_11786_} 82 3129280 3747520 MX
protect {_11819_} 83 1540000 3755360 R0
protect {_11990_} 84 2244480 2563680 R0
protect {_12098_} 85 2210880 2642080 R0
protect {_12104_} 86 2223200 2391200 R0
protect {_13459_} 87 2936640 3755360 R0
protect {_13776_} 88 5928160 2595040 R0
protect {_15217_} 89 4570720 3802400 R0
protect {_15386_} 90 4654720 3794560 MX
protect {_15731_} 91 5621280 3810240 MX
protect {_16086_} 92 3019520 3747520 MX
protect {_17803_} 93 6342560 3747520 MX
protect {_17807_} 94 6772640 3386880 MX
protect {_17821_} 95 6228320 3747520 MX
protect {_17835_} 96 4172000 3379040 R0
protect {_17856_} 97 5167680 3849440 R0
protect {_17874_} 98 5183360 3810240 MX
protect {_17990_} 99 4985120 1003520 MX
protect {_18003_} 100 5046720 1152480 R0
protect {_19194_} 101 5591040 2461760 MX
protect {_22286_} 102 2013760 2665600 MX
protect {_22331_} 103 896000 3300640 R0
protect {_22342_} 104 1809920 2634240 MX
protect {_22342_} 105 1803200 2642080 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[105\]} 106 5770240 2540160 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[108\]} 107 5875520 2665600 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[119\]} 108 6863360 2626400 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[39\]} 109 3448480 1152480 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[57\]} 110 4348960 1152480 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[8\]} 111 3056480 1121120 R0
protect {i_chip_core.matrix_fp32.controller.read_tail\[0\]} 112 6166720 1121120 R0
protect {i_chip_core.matrix_fp32.engine.array.dot_other\[14\]\[6\]} 113 3653440 2587200 MX
protect {i_chip_core.matrix_fp32.engine.array.dot_other\[15\]\[13\]} 114 3510080 2665600 MX
protect {i_chip_core.matrix_fp32.engine.d_wscale\[0\]} 115 3368960 1301440 MX
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[10\]} 116 6289920 2665600 MX
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[26\]} 117 6165600 2657760 R0
protect {i_chip_core.matrix_fp32.engine.scale.result\[19\]} 118 4715200 4076800 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s0\[12\]} 119 4478880 4139520 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s0\[15\]} 120 3635520 4100320 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s0\[15\]} 121 3626560 4092480 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s0\[16\]} 122 3652320 4100320 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s2\[14\]} 123 2394560 4045440 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.b_s4\[5\]} 124 3348800 3857280 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.b_s4\[7\]} 125 3408160 3912160 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.b_s5\[11\]} 126 3465280 4084640 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.b_s5\[3\]} 127 3535840 3841600 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.exp_sum_s0\[3\]} 128 2336320 3825920 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.exp_sum_s0\[4\]} 129 2313920 3841600 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.exp_sum_s1\[1\]} 130 3029600 3794560 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.mb\[10\]} 131 3488800 4029760 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[13\]} 132 2820160 3747520 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[13\]} 133 2813440 3755360 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[19\]} 134 2748480 3818080 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[19\]} 135 2746240 3818080 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[1\]} 136 2888480 3763200 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[9\]} 137 2868320 3747520 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.valid\[2\]} 138 3181920 3786720 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].bank_q\[1\]} 139 2031680 1277920 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].bank_q\[31\]} 140 5643680 1277920 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_data\[7\]} 141 5348000 2665600 MX
protect {net1028} 142 6381760 3888640 MX
protect {net1048} 143 6056960 3825920 MX
protect {net10815} 144 5723200 2391200 R0
protect {net10821} 145 2991520 2391200 R0
protect {net10830} 146 1887200 2391200 R0
protect {net10834} 147 5933760 3747520 MX
protect {net10859} 148 5277440 2430400 MX
protect {net10863} 149 6814080 2579360 R0
protect {net10868} 150 6031200 2391200 R0
protect {net10872} 151 6137600 2391200 R0
protect {net10899} 152 3043040 2657760 R0
protect {net10900} 153 3195360 2665600 MX
protect {net10951} 154 2362080 1285760 MX
protect {net10956} 155 2022720 1285760 MX
protect {net10961} 156 1881600 3747520 MX
protect {net10979} 157 2316160 3747520 MX
protect {net10996} 158 2371040 2414720 MX
protect {net11025} 159 5227040 2500960 R0
protect {net11051} 160 1072960 3167360 MX
protect {net11083} 161 3337600 2500960 R0
protect {net11118} 162 5475680 2649920 MX
protect {net11118} 163 5473440 2649920 MX
protect {net11156} 164 1816640 2477440 MX
protect {net11175} 165 6891360 2971360 R0
protect {net11196} 166 6360480 3974880 R0
protect {net11208} 167 6777120 2681280 MX
protect {net11219} 168 6771520 2657760 R0
protect {net11220} 169 6248480 2649920 MX
protect {net11249} 170 5330080 4123840 MX
protect {net11264} 171 3087840 1199520 R0
protect {net11272} 172 2187360 3786720 R0
protect {net11272} 173 2185120 3786720 R0
protect {net11281} 174 3244640 4092480 MX
protect {net11287} 175 6804000 3049760 R0
protect {net11320} 176 3878560 4116000 R0
protect {net11323} 177 1958880 3778880 MX
protect {net11334} 178 5554080 2548000 R0
protect {net11339} 179 4795840 4100320 R0
protect {net11343} 180 3502240 4092480 MX
branch {net1137} 181 buff_4 3265920 2469600 R0 {_43708_/D _43705_/A fanout1136/A _37655_/A _37711_/A}
protect {net11376} 182 5715360 2665600 MX
protect {net11468} 183 6120800 4084640 R0
protect {net11471} 184 5201280 4061120 MX
protect {net11471} 185 5209120 4068960 R0
protect {net11478} 186 6136480 3747520 MX
protect {net11514} 187 6123040 3786720 R0
protect {net11549} 188 1571360 3771040 R0
protect {net11551} 189 1710240 3771040 R0
protect {net11557} 190 2203040 3841600 MX
protect {net11604} 191 6392960 2500960 R0
protect {net11604} 192 6405280 2500960 R0
protect {net11604} 193 6390720 2500960 R0
protect {net11620} 194 1557920 2391200 R0
protect {net11621} 195 6576640 2461760 MX
protect {net11627} 196 5500320 4092480 MX
protect {net11667} 197 5096000 1152480 R0
protect {net11676} 198 5755680 956480 MX
protect {net11679} 199 5429760 1113280 MX
protect {net11729} 200 1090880 2838080 MX
protect {net11802} 201 4576320 2657760 R0
protect {net11803} 202 4920160 2500960 R0
protect {net11803} 203 4917920 2500960 R0
protect {net11808} 204 4707360 1293600 R0
protect {net11814} 205 4352320 1301440 MX
protect {net11814} 206 4364640 1301440 MX
protect {net11852} 207 3553760 1089760 R0
protect {net11874} 208 5074720 2399040 MX
protect {net11917} 209 4808160 4131680 R0
protect {net11926} 210 4070080 1277920 R0
protect {net11930} 211 3971520 1238720 MX
protect {net11944} 212 5094880 2516640 R0
protect {net12033} 213 2502080 2626400 R0
protect {net12052} 214 4988480 2469600 R0
protect {net12060} 215 4381440 2524480 MX
protect {net12077} 216 3401440 1058400 R0
protect {net1209} 217 6045760 3755360 R0
branch {net1307} 218 buff_4 3454080 2626400 R0 {_40637_/D _40426_/D _41072_/D _40856_/D _41955_/B}
protect {net1407} 219 1030400 2422560 R0
protect {net144} 220 3687040 3230080 MX
protect {net2454} 221 5853120 2406880 R0
protect {net2977} 222 3586240 2430400 MX
protect {net3491} 223 4664800 1199520 R0
protect {net3692} 224 4841760 2610720 R0
protect {net3751} 225 2261280 2618560 MX
protect {net4003} 226 6746880 2516640 R0
protect {net4024} 227 6755840 2524480 MX
protect {net4073} 228 4826080 1301440 MX
protect {net533} 229 3384640 2430400 MX
