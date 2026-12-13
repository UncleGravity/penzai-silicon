set stage 3
# Relocate the existing clock balancing load to the affected branch, keeping all clock endpoints.
relocate clkload40 clkbuff_4 4672640 2406880 R0
# Increase drive only on the slow or over-capacitance nets.
upgrade {_40930_} nor2_2 nor2_4 2181760 1223040 MX
upgrade {_23452_} nor2b_2 nor2b_4 3846080 1160320 MX
upgrade {_40902_} aoi211_2 aoi211_4 5246080 980000 R0
upgrade {_35718_} aoi211_2 aoi211_4 3995040 2579360 R0
upgrade {_41897_} nor2_2 nor2_4 3578400 1003520 MX
upgrade {_23764_} oai22_2 oai22_4 4048800 1889440 R0
upgrade {_42540_} nor2_2 nor2_4 1724800 1262240 R0
upgrade {_35782_} oai21_2 oai21_4 2867200 2540160 MX
upgrade {_24286_} aoi21_2 aoi21_4 4075680 1199520 R0
upgrade {_25645_} nor2_2 nor2_4 3909920 1050560 MX
upgrade {_41899_} nor2_2 nor2_4 3605280 1011360 R0
upgrade {_42525_} nor2_2 nor2_4 1646400 1230880 R0
upgrade {_27679_} inv_2 inv_4 3119200 2634240 MX
upgrade {_43678_} nor2_2 nor2_4 3628800 995680 R0
upgrade {_43074_} aoi21_2 aoi21_4 3552640 940800 MX
upgrade {_40899_} aoi21_2 aoi21_4 5238240 1034880 MX
# Delay the fastest data paths immediately before D.
branch {_02371_} 1 buff_2 4203360 4068960 R0 {_47513_/D}
branch {eco_3_1_net} 2 buff_2 4189920 4061120 MX {_47513_/D}
branch {_04398_} 3 buff_2 4352320 4053280 R0 {_47514_/D}
branch {eco_3_3_net} 4 buff_2 4352320 4068960 R0 {_47514_/D}
branch {_02696_} 5 buff_2 4258240 3920000 MX {_47515_/D}
branch {_04258_} 6 buff_2 4571840 4045440 MX {_47516_/D}
branch {eco_3_6_net} 7 buff_2 4567360 4068960 R0 {_47516_/D}
branch {_04251_} 8 buff_2 4249280 3998400 MX {_47517_/D}
branch {_04266_} 9 buff_2 4521440 3896480 R0 {_47519_/D}
branch {_04261_} 10 buff_2 4238080 3841600 MX {_47520_/D}
branch {net3910} 11 buff_2 2013760 2399040 MX {_50676_/D}
# Split five saturated branches around their most remote loads.
branch {net1085} 12 buff_4 1777440 1128960 MX {_44213_/B _44177_/B _44166_/B _44157_/B _44152_/B _43719_/B _43708_/B}
branch {net3089} 13 buff_4 3356640 2438240 R0 {_39417_/A _39406_/A _33067_/D _32701_/A _32656_/B}
branch {net3231} 14 buff_4 5435360 3794560 MX {_41294_/S1 _41239_/S1 _24246_/D}
branch {net3285} 15 buff_4 4692800 3920000 MX {_40571_/A _29253_/A _29233_/A _29220_/A _27040_/A _25853_/A _24589_/A}
branch {net5437} 16 buff_4 3635520 2485280 R0 {_40628_/B _38469_/B _36806_/B _27145_/B _27098_/B _24564_/B}
# Protect electrically exposed sinks in adjoining filler sites.
protect {_00017_} 17 3946880 2265760 R0
protect {_04701_} 18 6124160 3778880 MX
protect {_05195_} 19 6559840 3967040 MX
protect {_05272_} 20 5947200 4045440 MX
protect {_05581_} 21 5939360 3982720 MX
protect {_07351_} 22 6137600 1277920 R0
protect {_07926_} 23 4542720 1301440 MX
protect {_07995_} 24 3724000 2579360 R0
protect {_09169_} 25 4583040 4045440 MX
protect {_09201_} 26 4860800 1042720 R0
protect {_09699_} 27 4449760 1207360 MX
protect {_13024_} 28 4735360 1277920 R0
protect {_13697_} 29 4543840 2634240 MX
protect {_13828_} 30 2540160 1238720 MX
protect {_13831_} 31 2526720 1254400 MX
protect {_14016_} 32 4160800 2218720 R0
protect {_14021_} 33 4752160 1277920 R0
protect {_15260_} 34 5024320 4021920 R0
protect {_15306_} 35 4085760 2665600 MX
protect {_15436_} 36 4191040 3802400 R0
protect {_15436_} 37 4206720 3802400 R0
protect {_15782_} 38 2887360 3771040 R0
protect {_16888_} 39 4172000 3441760 R0
protect {_18125_} 40 6333600 2602880 MX
protect {_18160_} 41 6157760 2618560 MX
protect {_18938_} 42 5102720 2399040 MX
protect {_18956_} 43 5324480 2485280 R0
protect {_18958_} 44 4765600 2399040 MX
protect {_18965_} 45 4754400 2406880 R0
protect {_19811_} 46 1011360 2485280 R0
protect {_20593_} 47 3307360 2665600 MX
protect {_20905_} 48 3968160 2548000 R0
protect {_20931_} 49 6089440 2665600 MX
protect {_20995_} 50 6083840 2657760 R0
protect {_21137_} 51 3982720 2571520 MX
protect {_22614_} 52 4792480 2399040 MX
protect {i_chip_core.c2h_data\[5\]} 53 4914560 2642080 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[110\]} 54 4669280 2657760 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[31\]} 55 4056640 2414720 MX
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[31\]} 56 4066720 2414720 MX
protect {i_chip_core.matrix_fp32.banks.host_addr\[12\]} 57 6076000 2391200 R0
protect {i_chip_core.matrix_fp32.controller.c2h_data_reg\[1\]} 58 6819680 2696960 MX
protect {i_chip_core.matrix_fp32.controller.job_descriptor\[8\]} 59 5183360 2430400 MX
protect {i_chip_core.matrix_fp32.controller.state\[2\]} 60 6602400 2508800 MX
protect {i_chip_core.matrix_fp32.engine.d_wformat\[1\]} 61 5756800 1277920 R0
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[5\]} 62 4640160 4053280 R0
protect {i_chip_core.matrix_fp32.engine.ep_act_out_data\[8\]} 63 4820480 3982720 MX
protect {i_chip_core.matrix_fp32.engine.ep_in_lane\[3\]} 64 4680480 3747520 MX
protect {i_chip_core.matrix_fp32.engine.panel_cols\[0\]} 65 3825920 3190880 R0
protect {i_chip_core.matrix_fp32.engine.scaler.acc_s2\[0\]} 66 2460640 4029760 MX
protect {i_chip_core.matrix_fp32.engine.scaler.dot_abs_s0\[15\]} 67 1744960 3778880 MX
protect {i_chip_core.matrix_fp32.engine.scaler.mb\[9\]} 68 3633280 4108160 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[0\].request_data\[12\]} 69 3180800 1301440 MX
protect {net1718} 70 3890880 901600 R0
protect {net1951} 71 2378880 1152480 R0
protect {net2048} 72 1388800 1301440 MX
protect {net2220} 73 5013120 1293600 R0
protect {net2230} 74 5035520 1277920 R0
protect {net2548} 75 4818240 3810240 MX
protect {net2926} 76 6824160 2602880 MX
protect {net2970} 77 5090400 2524480 MX
protect {net3059} 78 2980320 2563680 R0
protect {net3402} 79 1774080 2610720 R0
protect {net3421} 80 3217760 2500960 R0
protect {net3434} 81 2013760 2587200 MX
protect {net3967} 82 4575200 1301440 MX
protect {net5308} 83 4942560 1089760 R0
protect {net5320} 84 5632480 2391200 R0
protect {net5340} 85 4709600 1301440 MX
protect {net5346} 86 2925440 2391200 R0
protect {net5348} 87 5526080 1301440 MX
protect {net5357} 88 3082240 2555840 MX
protect {net5357} 89 3077760 2555840 MX
protect {net5358} 90 1088640 1928640 MX
protect {net5377} 91 5056800 2516640 R0
protect {net5379} 92 3105760 2665600 MX
protect {net741} 93 1276800 2548000 R0
protect {net97} 94 2434880 3778880 MX
protect {in_inputs__0___pad_buf_net} 95 1916320 2540160 MX
protect {net5429} 96 2552480 2642080 R0
protect {net5475} 97 2672320 1136800 R0
protect {net5487} 98 3139360 1223040 MX
protect {net5490} 99 5662720 4163040 R0
protect {net5492} 100 5698560 4155200 MX
protect {net5524} 101 1008000 956480 MX
protect {net5542} 102 5605600 2516640 R0
protect {net5545} 103 1982400 932960 R0
protect {net5546} 104 1975680 948640 R0
protect {net5553} 105 4982880 885920 R0
protect {net5564} 106 3814720 956480 MX
protect {net5605} 107 4674880 1089760 R0
protect {net5628} 108 2226560 2634240 MX
protect {net5650} 109 4073440 1011360 R0
protect {net5669} 110 4977280 4068960 R0
protect {net5671} 111 1975680 1301440 MX
protect {net5676} 112 3888640 3912160 R0
protect {net5713} 113 3754240 4108160 MX
protect {net5732} 114 5520480 2657760 R0
protect {net5753} 115 4928000 2665600 MX
protect {net5756} 116 2205280 2618560 MX
protect {net5757} 117 2234400 2657760 R0
protect {net5761} 118 4138400 2571520 MX
protect {net5764} 119 4804800 2665600 MX
protect {net5767} 120 3689280 3598560 R0
protect {net5772} 121 4889920 1105440 R0
protect {net5807} 122 5533920 2548000 R0
protect {net5853} 123 6109600 901600 R0
protect {net5861} 124 5964000 917280 R0
protect {net5886} 125 3885280 1889440 R0
protect {net5896} 126 6173440 1301440 MX
protect {net5948} 127 2301600 2516640 R0
protect {net5972} 128 6769280 2830240 R0
protect {net5980} 129 5369280 2540160 MX
protect {net6001} 130 4152960 1983520 R0
protect {net6020} 131 1865920 1301440 MX
protect {net6050} 132 2199680 2618560 MX
protect {net6060} 133 1737120 1270080 MX
protect {net6090} 134 1638560 2626400 R0
protect {net6119} 135 4604320 1301440 MX
protect {net6128} 136 4152960 1944320 MX
protect {net6140} 137 4538240 2422560 R0
protect {net6148} 138 1966720 2634240 MX
protect {net6178} 139 1359680 2477440 MX
protect {net6197} 140 1779680 2618560 MX
protect {net6259} 141 1317120 2602880 MX
protect {net6271} 142 1293600 2532320 R0
protect {net6272} 143 4253760 2399040 MX
protect {net6276} 144 2264640 2595040 R0
protect {net6290} 145 3448480 2391200 R0
protect {net6355} 146 2922080 2516640 R0
protect {net6374} 147 4766720 2461760 MX
protect {net6378} 148 4948160 2524480 MX
protect {net6395} 149 5328960 2540160 MX
protect {net6400} 150 5369280 2399040 MX
protect {net6478} 151 4746560 2461760 MX
protect {net6478} 152 4744320 2461760 MX
protect {net6480} 153 4740960 2500960 R0
protect {net6480} 154 4751040 2500960 R0
protect {net6483} 155 4749920 1230880 R0
protect {net6483} 156 4758880 1238720 MX
protect {net6485} 157 4478880 2493120 MX
protect {net6486} 158 4653600 2399040 MX
protect {net6486} 159 4663680 2399040 MX
protect {net6517} 160 1098720 1340640 R0
