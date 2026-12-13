# source-def 283cb59f297b574be2e6d16215d71c0821d40d1b4d8763a6412e506f730ce6e5
set stage 1
# Balance the paired row clock after its gate. Both added stages drive one clock buffer.
set parent [source_net i_chip_core.matrix_fp32.engine.clk_pair]
set target [[$block findInst clkbuf_0_i_chip_core.matrix_fp32.engine.clk_pair] findITerm A]
if {[$target getNet] ne $parent} {error "Unexpected paired row clock"}
set m [stage_cell pair0 clkbuff_8 2667840 2618560 MX]
set local [odb::dbNet_create $block clknet_balance_0_i_chip_core.matrix_fp32.engine.clk_pair]
$local setSigType CLOCK
[$m findITerm A] connect $parent
[$m findITerm Y] connect $local
$target disconnect
$target connect $local
set parent [source_net clknet_balance_0_i_chip_core.matrix_fp32.engine.clk_pair]
set target [[$block findInst clkbuf_0_i_chip_core.matrix_fp32.engine.clk_pair] findITerm A]
if {[$target getNet] ne $parent} {error "Unexpected paired row clock"}
set m [stage_cell pair1 clkbuff_8 2674560 2610720 R0]
set local [odb::dbNet_create $block clknet_balance_1_i_chip_core.matrix_fp32.engine.clk_pair]
$local setSigType CLOCK
[$m findITerm A] connect $parent
[$m findITerm Y] connect $local
$target disconnect
$target connect $local
# Give the remote bank-1 data flip-flop a sibling leaf on the same parent.
set root [source_net clknet_5_12__leaf_clk_PAD2CORE_regs]
set leaf [source_net clknet_leaf_167_clk_PAD2CORE_regs]
set m [stage_cell 0 clkbuff_8 4748800 1301440 MX]
set local [odb::dbNet_create $block clknet_leaf_local_clk_PAD2CORE_regs]
$local setSigType CLOCK
[$m findITerm A] connect $root
[$m findITerm Y] connect $local
set t [[$block findInst _52437_] findITerm CLK]
if {[$t getNet] ne $leaf} {error "Unexpected SRAM write clock"}
$t disconnect
$t connect $local
# Correct excess fanout
set diode [$block findInst {ANTENNA_247}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
set diode [$block findInst {ANTENNA_262}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
set diode [$block findInst {ANTENNA_264}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
set diode [$block findInst {ANTENNA_265}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
set diode [$block findInst {ANTENNA_270}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
set diode [$block findInst {ANTENNA_370}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
# Increase drive for over-capacitance or slow signals
upgrade {_51488_} nor2_2 nor2_4 3933440 2375520 R0
upgrade {_29436_} oai21_2 oai21_4 4092480 2383360 MX
upgrade {_44619_} nor2_2 nor2_4 3932320 1575840 R0
upgrade {_44737_} oai21_2 oai21_4 3887520 1144640 MX
upgrade {_44896_} oai21_2 oai21_4 4005120 2359840 R0
upgrade {_47048_} nor2b_2 nor2b_4 4276160 885920 R0
upgrade {_29950_} aoi211_2 aoi211_4 4580800 995680 R0
branch {_17794_} 1 buff_4 4230240 964320 R0 {_35115_/A _35105_/B}
upgrade {_33544_} nor2_2 nor2_4 4437440 1121120 R0
upgrade {fanout1345} buff_2 buff_4 3987200 2438240 R0
upgrade {fanout1382} buff_2 buff_4 3972640 2344160 R0
# Guard the fastest data endpoints
branch {_04283_} 2 buff_2 1004640 2061920 R0 {_54052_/D}
branch {_04820_} 3 buff_2 1016960 1999200 R0 {_54053_/D}
branch {_05157_} 4 buff_2 956480 1944320 MX {_54054_/D}
branch {_05164_} 5 buff_2 987840 1834560 MX {_54056_/D}
branch {net6942} 6 buff_2 1034880 1693440 MX {_54058_/D}
branch {_03869_} 7 buff_2 1032640 2030560 R0 {_54073_/D}
branch {_04294_} 8 buff_2 995680 1952160 R0 {_54075_/D}
branch {_04312_} 9 buff_2 987840 1928640 MX {_54076_/D}
branch {_03988_} 10 buff_2 1004640 1858080 R0 {_54077_/D}
branch {_05414_} 11 buff_2 1059520 1818880 MX {_54078_/D}
branch {_05314_} 12 buff_2 952000 2054080 MX {_54094_/D}
branch {_05445_} 13 buff_2 995680 1787520 MX {_54095_/D}
branch {_05436_} 14 buff_2 1061760 1771840 MX {_54096_/D}
branch {_05453_} 15 buff_2 975520 1764000 R0 {_54097_/D}
branch {net6804} 16 buff_2 981120 1654240 R0 {_54100_/D}
branch {_04225_} 17 buff_2 952000 2022720 MX {_54115_/D}
branch {_04208_} 18 buff_2 926240 1967840 R0 {_54117_/D}
branch {_04213_} 19 buff_2 956480 1897280 MX {_54118_/D}
branch {_05463_} 20 buff_2 940800 1865920 MX {_54119_/D}
branch {_03967_} 21 buff_2 1043840 1317120 MX {_54221_/D}
branch {_03973_} 22 buff_2 909440 1324960 R0 {_54222_/D}
branch {_03965_} 23 buff_2 1098720 1293600 R0 {_54223_/D}
branch {_05425_} 24 buff_2 1004640 1309280 R0 {_54224_/D}
branch {_05424_} 25 buff_2 1043840 1348480 MX {_54225_/D}
branch {eco_1_25_net} 26 buff_2 1034880 1348480 MX {_54225_/D}
branch {net7016} 27 buff_2 1044960 1364160 MX {_54226_/D}
branch {_04297_} 28 buff_2 956480 1552320 MX {_54242_/D}
branch {eco_1_28_net} 29 buff_2 946400 1560160 R0 {_54242_/D}
branch {_04315_} 30 buff_2 965440 1505280 MX {_54243_/D}
branch {_04267_} 31 buff_2 1031520 1403360 R0 {_54244_/D}
branch {_04973_} 32 buff_2 1083040 1372000 R0 {_54246_/D}
branch {net7197} 33 buff_2 1012480 1466080 R0 {_54265_/D}
branch {_04289_} 34 buff_2 976640 2069760 MX {_54282_/D}
branch {_05049_} 35 buff_2 1023680 1568000 MX {_54284_/D}
branch {_05068_} 36 buff_2 890400 1536640 MX {_54285_/D}
branch {_04273_} 37 buff_2 1024800 1442560 MX {_54286_/D}
branch {_04290_} 38 buff_2 916160 1379840 MX {_54287_/D}
branch {_04959_} 39 buff_2 1021440 1403360 R0 {_54288_/D}
branch {net6904} 40 buff_2 1014720 1372000 R0 {_54289_/D}
branch {_00467_} 41 buff_2 3884160 3284960 R0 {_55238_/D}
branch {eco_1_41_net} 42 buff_2 3866240 3277120 MX {_55238_/D}
branch {_00488_} 43 buff_2 3738560 3292800 MX {_55259_/D}
branch {_00509_} 44 buff_2 4081280 3253600 R0 {_55280_/D}
branch {_00726_} 45 buff_2 6740160 1128960 MX {_55497_/D}
branch {_00745_} 46 buff_2 6744640 1176000 MX {_55516_/D}
branch {_00752_} 47 buff_2 6938400 964320 R0 {_55523_/D}
branch {_00760_} 48 buff_2 6861120 980000 R0 {_55531_/D}
branch {_01215_} 49 buff_2 6935040 940800 MX {_55970_/D}
branch {_01242_} 50 buff_2 2964640 1058400 R0 {_55997_/D}
branch {_01250_} 51 buff_2 3631040 1128960 MX {_56005_/D}
branch {eco_1_51_net} 52 buff_2 3642240 1136800 R0 {_56005_/D}
branch {_01251_} 53 buff_2 2651040 1027040 R0 {_56006_/D}
branch {eco_1_53_net} 54 buff_2 2625280 1034880 MX {_56006_/D}
branch {_01252_} 55 buff_2 2651040 1011360 R0 {_56007_/D}
branch {eco_1_55_net} 56 buff_2 2660000 1019200 MX {_56007_/D}
branch {_01253_} 57 buff_2 2851520 1113280 MX {_56008_/D}
branch {_01256_} 58 buff_2 3974880 1121120 R0 {_56011_/D}
branch {_01264_} 59 buff_2 2910880 1097600 MX {_56019_/D}
branch {_01265_} 60 buff_2 2797760 1089760 R0 {_56020_/D}
branch {eco_1_60_net} 61 buff_2 2797760 1105440 R0 {_56020_/D}
branch {_01282_} 62 buff_2 2654400 964320 R0 {_56037_/D}
branch {eco_1_62_net} 63 buff_2 2654400 980000 R0 {_56037_/D}
branch {_02405_} 64 buff_2 2354240 1199520 R0 {_57177_/D}
branch {eco_1_64_net} 65 buff_2 2347520 1199520 R0 {_57177_/D}
branch {_02417_} 66 buff_2 2332960 1066240 MX {_57189_/D}
branch {_02442_} 67 buff_2 2309440 1011360 R0 {_57214_/D}
branch {_02449_} 68 buff_2 2337440 1074080 R0 {_57221_/D}
branch {_02450_} 69 buff_2 2272480 995680 R0 {_57222_/D}
branch {_02452_} 70 buff_2 2294880 1089760 R0 {_57224_/D}
branch {_02460_} 71 buff_2 2271360 1034880 MX {_57232_/D}
branch {_02501_} 72 buff_2 2279200 1176000 MX {_57273_/D}
branch {eco_1_72_net} 73 buff_2 2259040 1191680 MX {_57273_/D}
branch {_02513_} 74 buff_2 2270240 1074080 R0 {_57285_/D}
branch {_02549_} 75 buff_2 3730720 2101120 MX {_57321_/D}
branch {_02557_} 76 buff_2 3706080 2093280 R0 {_57329_/D}
branch {eco_1_76_net} 77 buff_2 3716160 2077600 R0 {_57329_/D}
branch {_02581_} 78 buff_2 3725120 2061920 R0 {_57353_/D}
branch {_02589_} 79 buff_2 3721760 2038400 MX {_57361_/D}
branch {eco_1_79_net} 80 buff_2 3716160 2054080 MX {_57361_/D}
branch {_02613_} 81 buff_2 3853920 2077600 R0 {_57385_/D}
branch {_02621_} 82 buff_2 3794560 2077600 R0 {_57393_/D}
branch {eco_1_82_net} 83 buff_2 3801280 2077600 R0 {_57393_/D}
branch {_02645_} 84 buff_2 3718400 2061920 R0 {_57417_/D}
branch {_02653_} 85 buff_2 3696000 2054080 MX {_57425_/D}
branch {eco_1_85_net} 86 buff_2 3689280 2054080 MX {_57425_/D}
branch {_03712_} 87 buff_2 6914880 1176000 MX {_58484_/D}
branch {net5462} 88 buff_2 6778240 1128960 MX {_58505_/D}
branch {net5484} 89 buff_2 6824160 1144640 MX {_58515_/D}
branch {net5454} 90 buff_2 6836480 972160 MX {_58520_/D}
# Place protection next to each affected metal fragment
protect {_06135_} 91 4179840 1858080 R0
protect {_06331_} 92 4262720 956480 MX
protect {_06660_} 93 5299840 3747520 MX
protect {_07008_} 94 1650880 2391200 R0
protect {_07104_} 95 2816800 2485280 R0
protect {_07114_} 96 2953440 2469600 R0
protect {_07125_} 97 2674560 2446080 MX
protect {_07462_} 98 5380480 3755360 R0
protect {_07462_} 99 5378240 3755360 R0
protect {_07609_} 100 4073440 3645600 R0
protect {_07885_} 101 6279840 4123840 MX
protect {_08062_} 102 6070400 3778880 MX
protect {_08062_} 103 6078240 3771040 R0
protect {_08580_} 104 5682880 4061120 MX
protect {_08581_} 105 6378400 4006240 R0
protect {_09287_} 106 3907680 3653440 MX
protect {_09638_} 107 4802560 1270080 MX
protect {_09638_} 108 4795840 1262240 R0
protect {_09685_} 109 5536160 1270080 MX
protect {_09804_} 110 5409600 1293600 R0
protect {_09828_} 111 3834880 1293600 R0
protect {_09828_} 112 3847200 1293600 R0
protect {_10381_} 113 1924160 1270080 MX
protect {_10426_} 114 4528160 2665600 MX
protect {_11126_} 115 4064480 3622080 MX
protect {_11351_} 116 4490080 2626400 R0
protect {_11852_} 117 6266400 2391200 R0
protect {_13261_} 118 2906400 2414720 MX
protect {_13272_} 119 2268000 2391200 R0
protect {_13275_} 120 2272480 2399040 MX
protect {_13311_} 121 2145920 2571520 MX
protect {_13324_} 122 2176160 2563680 R0
protect {_13359_} 123 1995840 2493120 MX
protect {_13377_} 124 2746240 2422560 R0
protect {_13397_} 125 1609440 2634240 MX
protect {_13400_} 126 4170880 2602880 MX
protect {_13403_} 127 4168640 2602880 MX
protect {_13414_} 128 4032000 2642080 R0
protect {_13416_} 129 2828000 2634240 MX
protect {_13677_} 130 5956160 2657760 R0
protect {_13696_} 131 5975200 2665600 MX
protect {_13703_} 132 6096160 3755360 R0
protect {_14287_} 133 2777600 3825920 MX
protect {_14325_} 134 3561600 3818080 R0
protect {_17365_} 135 3605280 995680 R0
protect {_17461_} 136 5341280 909440 MX
protect {_17496_} 137 5843040 1011360 R0
protect {_17874_} 138 5794880 3747520 MX
protect {_17890_} 139 6202560 3888640 MX
protect {_17902_} 140 6061440 3841600 MX
protect {_17910_} 141 4856320 3912160 R0
protect {_17914_} 142 4185440 4068960 R0
protect {_17969_} 143 4674880 3880800 R0
protect {_18020_} 144 4572960 3771040 R0
protect {_18025_} 145 4767840 3786720 R0
protect {_18026_} 146 4771200 3794560 MX
protect {_18183_} 147 5108320 1128960 MX
protect {_18916_} 148 6723360 2406880 R0
protect {_20279_} 149 5229280 987840 MX
protect {_22332_} 150 2746240 2406880 R0
protect {_22339_} 151 3234560 2524480 MX
protect {_22432_} 152 2842560 2571520 MX
protect {_22456_} 153 2663360 2500960 R0
protect {_23112_} 154 2135840 1301440 MX
protect {_23795_} 155 1083040 2908640 R0
protect {clk_root_buf_net} 156 3533600 2406880 R0
protect {clknet_leaf_143_i_chip_core.matrix_fp32.engine.clk_meta} 157 3694880 1693440 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[121\]} 158 6761440 2657760 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[122\]} 159 6772640 2108960 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[14\]} 160 3260320 1152480 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[4\]} 161 3091200 1215200 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[4\]} 162 3084480 1207360 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[5\]} 163 3082240 1254400 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[72\]} 164 4612160 2610720 R0
protect {i_chip_core.matrix_fp32.engine.d_wbank} 165 3321920 1199520 R0
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[9\]} 166 6026720 3755360 R0
protect {i_chip_core.matrix_fp32.engine.fetch.x_stride\[4\]} 167 3688160 1324960 R0
protect {i_chip_core.matrix_fp32.engine.scale.result\[14\]} 168 4288480 3990560 R0
protect {i_chip_core.matrix_fp32.engine.scale.result\[25\]} 169 4101440 3841600 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.acc_s0\[13\]} 170 4161920 4155200 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.exp_sum_s0\[5\]} 171 2915360 3747520 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.exp_sum_s1\[1\]} 172 2862720 3771040 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[0\]} 173 2477440 3865120 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[11\]} 174 2664480 3896480 R0
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[3\]} 175 1397760 3967040 MX
protect {i_chip_core.matrix_fp32.engine.scale.scaler.scale_prod_s0\[4\]} 176 1401120 3959200 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].request_data\[23\]} 177 3004960 1285760 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].read_capture\[22\]} 178 5260640 1191680 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].macro_data\[12\]} 179 4525920 2634240 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_address\[7\]} 180 3306240 2665600 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].request_data\[9\]} 181 5168800 2540160 MX
protect {net10009} 182 5221440 1207360 MX
protect {net10018} 183 2539040 1152480 R0
protect {net10031} 184 4147360 1207360 MX
protect {net10064} 185 2973600 2649920 MX
protect {net10064} 186 2971360 2649920 MX
protect {net10082} 187 2318400 2649920 MX
protect {net1043} 188 5634720 2657760 R0
protect {net1064} 189 4002880 3912160 R0
protect {net1079} 190 4200000 3880800 R0
protect {net112} 191 3360000 1270080 MX
branch {net1365} 192 buff_4 4450880 2446080 MX {_29336_/D _29380_/A _44892_/A _27515_/D _44886_/A}
protect {net1366} 193 5125120 2500960 R0
branch {net1457} 194 buff_4 3344320 2485280 R0 {_41521_/B _41526_/B _41355_/D _41360_/D _40920_/D}
protect {net1812} 195 2494240 1277920 R0
protect {net1983} 196 4792480 1034880 MX
protect {net2066} 197 3167360 893760 MX
protect {net2249} 198 5199040 3935680 MX
protect {net2925} 199 1554560 2406880 R0
protect {net3375} 200 4691680 3998400 MX
branch {net361} 201 buff_4 4704000 1270080 MX {_37856_/A _37874_/A _37889_/A _37876_/A _37887_/A}
branch {net3636} 202 buff_4 3278240 1262240 R0 {_34453_/A _38886_/A _38878_/A _48263_/A _28337_/B}
protect {net3916} 203 4055520 2649920 MX
protect {net4050} 204 6308960 1301440 MX
protect {net788} 205 1755040 2657760 R0
protect {net8621} 206 3120320 956480 MX
protect {net8634} 207 5041120 1293600 R0
protect {net8745} 208 2151520 3755360 R0
protect {net8753} 209 5667200 1136800 R0
protect {net8838} 210 2347520 3747520 MX
protect {net8942} 211 5216960 4163040 R0
protect {net8946} 212 5288640 4155200 MX
protect {net8969} 213 2242240 2406880 R0
protect {net9010} 214 4779040 3747520 MX
protect {net9043} 215 5831840 2657760 R0
protect {net9062} 216 1543360 2391200 R0
protect {net9064} 217 4485600 2657760 R0
protect {net9067} 218 3248000 2406880 R0
protect {net9067} 219 3273760 2406880 R0
protect {net9084} 220 2579360 901600 R0
protect {net9104} 221 6070400 2414720 MX
protect {net9107} 222 5799360 2626400 R0
protect {net9107} 223 5792640 2634240 MX
protect {net9124} 224 4576320 3747520 MX
protect {net9124} 225 4599840 3747520 MX
protect {net9211} 226 5852000 2461760 MX
protect {net9216} 227 5669440 2461760 MX
protect {net9223} 228 3254720 4076800 MX
protect {net9232} 229 5836320 2500960 R0
protect {net9264} 230 4786880 4092480 MX
protect {net9290} 231 3479840 2649920 MX
protect {net9290} 232 3477600 2649920 MX
protect {net930} 233 3122560 2399040 MX
protect {net9303} 234 2115680 964320 R0
protect {net9308} 235 2358720 1113280 MX
protect {net9316} 236 6765920 3488800 R0
protect {net9319} 237 3227840 1105440 R0
protect {net9448} 238 1686720 3896480 R0
protect {net9449} 239 1602720 3888640 MX
protect {net9450} 240 1522080 3912160 R0
protect {net9451} 241 1365280 3920000 MX
protect {net9452} 242 1374240 3920000 MX
protect {net9460} 243 3168480 4147360 R0
protect {net9503} 244 3969280 1058400 R0
protect {net9521} 245 4878720 964320 R0
protect {net9532} 246 4794720 940800 MX
protect {net9554} 247 5425280 932960 R0
protect {net9563} 248 3179680 956480 MX
protect {net9575} 249 4734240 2579360 R0
protect {net9602} 250 2376640 1199520 R0
protect {net9633} 251 5567520 948640 R0
protect {net9639} 252 5579840 917280 R0
protect {net9645} 253 5489120 917280 R0
protect {net9647} 254 5424160 948640 R0
protect {net9655} 255 5505920 956480 MX
protect {net9658} 256 4915680 893760 MX
protect {net9666} 257 6789440 2273600 MX
protect {net9683} 258 5992000 2414720 MX
protect {net9714} 259 6553120 1262240 R0
protect {net9773} 260 2420320 1238720 MX
protect {net9776} 261 2374400 1136800 R0
protect {net9822} 262 5780320 2602880 MX
protect {net9933} 263 6772640 3206560 R0
protect {net9940} 264 5476800 3755360 R0
protect {net9940} 265 5474560 3755360 R0
protect {net9946} 266 5451040 3755360 R0
protect {net9946} 267 5444320 3763200 MX
protect {net9954} 268 5231520 3771040 R0
protect {net9954} 269 5233760 3771040 R0
protect {net9969} 270 3062080 2634240 MX
protect {net9992} 271 2971360 1230880 R0
# Restore local access at xor3 input C in the dense pair row.
relocate {_41243_} xor3_2 3280480 2508800 MX
