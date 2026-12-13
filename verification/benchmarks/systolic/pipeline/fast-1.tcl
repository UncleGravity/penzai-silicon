# source-def 008d75c59d7ce06484b2537e77dab74ed483db686af756a7959649e710031e79
set stage 1
# Keep the existing diode and use one branch for the two remote loads.
branch {net881} 1 buff_4 1373120 2657760 R0 {_41310_/B _41309_/A}
# Cluster the seven remote loads of the saturated antenna net.
branch {net3627} 2 buff_4 3175200 1097600 MX {_50852_/B _50832_/B _50815_/A _47153_/A _38545_/A _38538_/A _34128_/A}
# Split long NOR3 outputs because there is no larger drive option.
branch {_16341_} 3 buff_4 6088320 2610720 R0 {wire8843/A}
branch {_09234_} 4 buff_4 3239040 1144640 MX {_48167_/A _48152_/B _46018_/B _45775_/A _44567_/B}
# Increase drive for over-capacitance or slow signals
upgrade {_39254_} inv_2 inv_4 2520000 2610720 R0
upgrade {_40317_} aoi21b_2 aoi21b_4 1686720 1254400 MX
upgrade {_40746_} aoi21b_2 aoi21b_4 1637440 1199520 R0
upgrade {fanout1495} buff_2 buff_4 5747840 3904320 MX
upgrade {fanout172} buff_2 buff_4 2730560 2610720 R0
upgrade {fanout3400} buff_2 buff_4 3755360 1066240 MX
# Guard the fastest data endpoints
branch {_04374_} 5 buff_2 3651200 3943520 R0 {_53244_/D}
branch {net4701} 6 buff_2 910560 2618560 MX {_53524_/D}
branch {net4727} 7 buff_2 900480 2696960 MX {_53525_/D}
branch {net4731} 8 buff_2 1089760 2720480 R0 {_53526_/D}
branch {net4711} 9 buff_2 1239840 2642080 R0 {_53527_/D}
branch {net4865} 10 buff_2 893760 2696960 MX {_53546_/D}
branch {net4723} 11 buff_2 1046080 2696960 MX {_53547_/D}
branch {net4739} 12 buff_2 1207360 2634240 MX {_53548_/D}
branch {net4715} 13 buff_2 888160 2728320 MX {_53566_/D}
branch {net4687} 14 buff_2 898240 2759680 MX {_53567_/D}
branch {eco_1_14_net} 15 buff_2 891520 2759680 MX {_53567_/D}
branch {net4733} 16 buff_2 1034880 2744000 MX {_53568_/D}
branch {net4873} 17 buff_2 1200640 2649920 MX {_53569_/D}
branch {net4757} 18 buff_2 1211840 2602880 MX {_53570_/D}
branch {net4803} 19 buff_2 908320 2665600 MX {_53588_/D}
branch {net4777} 20 buff_2 1052800 2681280 MX {_53589_/D}
branch {net4729} 21 buff_2 1182720 2602880 MX {_53590_/D}
branch {net4693} 22 buff_2 1211840 2571520 MX {_53591_/D}
branch {eco_1_22_net} 23 buff_2 1223040 2579360 R0 {_53591_/D}
branch {net4703} 24 buff_2 1083040 2814560 R0 {_53700_/D}
branch {eco_1_24_net} 25 buff_2 1083040 2830240 R0 {_53700_/D}
branch {net4685} 26 buff_2 943040 3559360 MX {_53729_/D}
branch {net4695} 27 buff_2 995680 3582880 R0 {_53750_/D}
branch {net4681} 28 buff_2 1034880 2798880 R0 {_53763_/D}
branch {net4689} 29 buff_2 949760 3590720 MX {_53771_/D}
branch {_05333_} 30 buff_2 3852800 2265760 R0 {_53943_/D}
branch {net5172} 31 buff_2 3885280 2077600 R0 {_53954_/D}
branch {net5301} 32 buff_2 2887360 1246560 R0 {_53955_/D}
branch {net5146} 33 buff_2 2869440 1223040 MX {_53956_/D}
branch {net5201} 34 buff_2 2707040 1230880 R0 {_53957_/D}
branch {net5132} 35 buff_2 3806880 2077600 R0 {_53975_/D}
branch {net5343} 36 buff_2 2875040 1262240 R0 {_53976_/D}
branch {net5199} 37 buff_2 2822400 1262240 R0 {_53977_/D}
branch {net4861} 38 buff_2 2259040 1254400 MX {_53981_/D}
branch {eco_1_38_net} 39 buff_2 2282560 1238720 MX {_53981_/D}
branch {net5380} 40 buff_2 2887360 1230880 R0 {_53997_/D}
branch {net5215} 41 buff_2 2830240 1223040 MX {_53998_/D}
branch {net5142} 42 buff_2 3794560 2030560 R0 {_54017_/D}
branch {net5333} 43 buff_2 2849280 1254400 MX {_54018_/D}
branch {net5897} 44 buff_2 2213120 1230880 R0 {_54023_/D}
branch {_04115_} 45 buff_2 2438240 2642080 R0 {_54029_/D}
branch {_04317_} 46 buff_2 2544640 2642080 R0 {_54038_/D}
branch {_05011_} 47 buff_2 2363200 3747520 MX {_54039_/D}
branch {_04117_} 48 buff_2 2325120 3778880 MX {_54060_/D}
branch {_05046_} 49 buff_2 2192960 3825920 MX {_54064_/D}
branch {_04502_} 50 buff_2 2287040 3747520 MX {_54081_/D}
branch {_05125_} 51 buff_2 2010400 3786720 R0 {_54084_/D}
branch {_04977_} 52 buff_2 2318400 3778880 MX {_54102_/D}
branch {_04845_} 53 buff_2 2002560 3755360 R0 {_54105_/D}
branch {_06048_} 54 buff_2 1646400 1019200 MX {_54405_/D}
branch {_05433_} 55 buff_2 1749440 940800 MX {_54423_/D}
branch {_00808_} 56 buff_2 6780480 1583680 MX {_55385_/D}
branch {_01262_} 57 buff_2 3917760 972160 MX {_55823_/D}
branch {_01268_} 58 buff_2 3610880 1042720 R0 {_55829_/D}
branch {_01356_} 59 buff_2 2282560 4014080 MX {_55917_/D}
# Place protection next to each affected metal fragment
protect {_00001_} 60 5264000 2446080 MX
protect {_06135_} 61 4393760 1050560 MX
protect {_06191_} 62 4565120 4006240 R0
protect {_06265_} 63 5990880 3888640 MX
protect {_06359_} 64 5251680 2649920 MX
protect {_07245_} 65 6776000 3653440 MX
protect {_07805_} 66 3787840 1489600 MX
protect {_07940_} 67 3088960 2399040 MX
protect {_07944_} 68 2863840 1113280 MX
protect {_07985_} 69 2478560 1301440 MX
protect {_08034_} 70 3075520 2422560 R0
protect {_08233_} 71 3174080 2391200 R0
protect {_08823_} 72 4957120 2665600 MX
protect {_08844_} 73 5037760 2665600 MX
protect {_09425_} 74 4956000 1293600 R0
protect {_09740_} 75 4033120 4108160 MX
protect {_09909_} 76 2450560 1285760 MX
protect {_10371_} 77 3884160 1277920 R0
protect {_11468_} 78 4109280 1285760 MX
protect {_11551_} 79 3696000 3849440 R0
protect {_12181_} 80 1431360 2414720 MX
protect {_12193_} 81 1438080 2477440 MX
protect {_12214_} 82 2764160 2399040 MX
protect {_12214_} 83 2773120 2414720 MX
protect {_12228_} 84 1300320 2642080 R0
protect {_12331_} 85 2237760 2626400 R0
protect {_12357_} 86 1338400 2555840 MX
protect {_12365_} 87 3106880 2626400 R0
protect {_12380_} 88 2189600 2500960 R0
protect {_12404_} 89 3066560 2657760 R0
protect {_13193_} 90 3715040 3841600 MX
protect {_13294_} 91 3828160 1121120 R0
protect {_15000_} 92 994560 3379040 R0
protect {_15021_} 93 1883840 3818080 R0
protect {_15860_} 94 2023840 3771040 R0
protect {_16331_} 95 3174080 1105440 R0
protect {_16686_} 96 5508160 2602880 MX
protect {_16725_} 97 5598880 2657760 R0
protect {_17165_} 98 4346720 972160 MX
protect {_17235_} 99 4662560 1066240 MX
protect {_17653_} 100 5477920 3755360 R0
protect {_17653_} 101 5490240 3755360 R0
protect {_17812_} 102 2084320 1199520 R0
protect {_17814_} 103 3337600 1183840 R0
protect {_17869_} 104 5402880 1207360 MX
protect {_18341_} 105 4695040 1128960 MX
protect {_18797_} 106 4625600 2540160 MX
protect {_19102_} 107 4671520 2555840 MX
protect {_19212_} 108 4717440 2493120 MX
protect {_19539_} 109 2810080 1168160 R0
protect {_22134_} 110 2754080 2524480 MX
protect {_22134_} 111 2751840 2524480 MX
protect {_22141_} 112 3273760 2657760 R0
protect {_23842_} 113 1767360 2399040 MX
protect {_23842_} 114 1762880 2391200 R0
protect {_25549_} 115 3043040 2399040 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[108\]} 116 5855360 2508800 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[115\]} 117 6416480 2508800 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[11\]} 118 2775360 1183840 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[23\]} 119 3829280 1199520 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[25\]} 120 4329920 1207360 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[25\]} 121 4323200 1215200 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[31\]} 122 4320960 1168160 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[36\]} 123 3684800 1136800 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[37\]} 124 3778880 1183840 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[38\]} 125 3125920 1238720 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[42\]} 126 3693760 1121120 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[42\]} 127 3701600 1113280 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[6\]} 128 2759680 1262240 R0
protect {i_chip_core.matrix_fp32.engine.run_pair} 129 3105760 2391200 R0
protect {i_chip_core.matrix_fp32.engine.scale.a\[127\]} 130 3720640 2399040 MX
protect {i_chip_core.matrix_fp32.engine.scale.result\[11\]} 131 5638080 4053280 R0
protect {i_chip_core.matrix_fp32.engine.scale.result\[24\]} 132 4588640 3927840 R0
protect {i_chip_core.matrix_fp32.engine.scale.result\[31\]} 133 5267360 3786720 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s0\[7\]} 134 3672480 4147360 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s0\[7\]} 135 3688160 4147360 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s0\[9\]} 136 4977280 4116000 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.b_s4\[9\]} 137 3445120 4108160 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.b_s5\[14\]} 138 3447360 3927840 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.mb\[19\]} 139 3567200 3990560 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.mb\[21\]} 140 3456320 3982720 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[0\]} 141 1755040 3857280 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[16\]} 142 2442720 3904320 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[20\]} 143 2142560 3904320 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[3\]} 144 1751680 3896480 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[5\]} 145 1708000 3841600 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].bank_q\[0\]} 146 1731520 1270080 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].read_capture\[18\]} 147 3504480 2649920 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_data\[9\]} 148 3543680 2602880 MX
protect {net1250} 149 5178880 3841600 MX
protect {net1421} 150 1690080 2391200 R0
protect {net1492} 151 4795840 3888640 MX
protect {net2001} 152 6325760 901600 R0
protect {net231} 153 3749760 2532320 R0
protect {net305} 154 4663680 1089760 R0
protect {net310} 155 4885440 1128960 MX
protect {net3215} 156 1849120 1301440 MX
protect {net3293} 157 1585920 2665600 MX
protect {net3301} 158 4604320 3982720 MX
protect {net346} 159 1648640 2391200 R0
protect {net3627} 160 2834720 1089760 R0
protect {net3865} 161 2383360 2657760 R0
protect {net3865} 162 2385600 2657760 R0
protect {net753} 163 5108320 3763200 MX
protect {net8375} 164 1620640 2391200 R0
protect {net8380} 165 5801600 1293600 R0
protect {net8384} 166 2051840 2391200 R0
protect {net8401} 167 6390720 987840 MX
protect {net8408} 168 4756640 3747520 MX
protect {net8447} 169 2693600 1176000 MX
protect {net8506} 170 3271520 2626400 R0
protect {net8539} 171 5395040 4006240 R0
protect {net8554} 172 2496480 2469600 R0
protect {net8718} 173 1593760 2430400 MX
protect {net8816} 174 4763360 2657760 R0
protect {net8877} 175 6261920 2587200 MX
protect {net8880} 176 5838560 2500960 R0
protect {net8943} 177 4838400 2649920 MX
protect {net8943} 178 4847360 2649920 MX
protect {net8962} 179 4943680 4123840 MX
protect {net8978} 180 4795840 4084640 R0
protect {net8984} 181 3259200 4076800 MX
protect {net9051} 182 3342080 2618560 MX
protect {net9062} 183 2493120 2618560 MX
protect {net9078} 184 4928000 4131680 R0
protect {net9081} 185 6771520 2116800 MX
protect {net9082} 186 6232800 940800 MX
protect {net9097} 187 5936000 2524480 MX
protect {net9104} 188 3026240 3825920 MX
protect {net9130} 189 5723200 3833760 R0
protect {net9139} 190 3388000 3794560 MX
protect {net9242} 191 1030400 3026240 MX
protect {net9244} 192 4449760 901600 R0
protect {net9277} 193 1443680 3959200 R0
protect {net9279} 194 1677760 3935680 MX
protect {net9280} 195 1693440 3935680 MX
protect {net9297} 196 3362240 3998400 MX
protect {net9299} 197 2304960 4108160 MX
protect {net9299} 198 2319520 4108160 MX
protect {net9307} 199 5526080 3794560 MX
protect {net9347} 200 4765600 893760 MX
protect {net9394} 201 5900160 893760 MX
protect {net9396} 202 6005440 885920 R0
protect {net9408} 203 5466720 2406880 R0
protect {net9420} 204 3905440 3261440 MX
protect {net9455} 205 3122560 956480 MX
protect {net9484} 206 2558080 2540160 MX
protect {net9484} 207 2567040 2540160 MX
protect {net9496} 208 6198080 940800 MX
protect {net9527} 209 5603360 1176000 MX
protect {net9585} 210 2982560 1152480 R0
protect {net9587} 211 3097920 1113280 MX
protect {net9664} 212 4639040 1301440 MX
protect {net9679} 213 5402880 2453920 R0
protect {net9681} 214 5416320 2453920 R0
protect {net9681} 215 5400640 2453920 R0
protect {net9683} 216 5173280 2399040 MX
protect {net9740} 217 6289920 2665600 MX
protect {net9741} 218 4383680 1152480 R0
protect {net9752} 219 4185440 2422560 R0
protect {net9752} 220 4193280 2414720 MX
protect {net9778} 221 3529120 1238720 MX
protect {net9795} 222 2948960 1207360 MX
protect {net9822} 223 3141600 1238720 MX
