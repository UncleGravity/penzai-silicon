# source-def bce7bda049065f8ad3e003e04e36d0cee2b9ab06e7f230b1574f318847788a62
set stage 2
# Guard the fastest data endpoints
branch {_04419_} 1 buff_2 3743040 3418240 MX {_53694_/D}
branch {_03911_} 2 buff_2 4137280 3622080 MX {_53735_/D}
branch {_01269_} 3 buff_2 3844960 980000 R0 {_56094_/D}
# Place protection next to each affected metal fragment
protect {_06567_} 4 5128480 3849440 R0
protect {_07809_} 5 2293760 2399040 MX
protect {_08016_} 6 2413600 2430400 MX
protect {_10459_} 7 5743360 2649920 MX
protect {_10982_} 8 5615680 2665600 MX
protect {_25604_} 9 3160640 2414720 MX
protect {eco_1_13_net} 10 4079040 1230880 R0
protect {i_chip_core.matrix_fp32.banks.compute_rdata\[52\]} 11 4357920 1128960 MX
protect {i_chip_core.matrix_fp32.engine.scale.b\[267\]} 12 2466240 3771040 R0
protect {net11121} 13 6606880 2469600 R0
protect {net11121} 14 6620320 2469600 R0
protect {net11339} 15 4786880 4092480 MX
protect {net11478} 16 6135360 3763200 MX
protect {net11483} 17 1477280 3763200 MX
protect {net11676} 18 6155520 917280 R0
protect {net12051} 19 4072320 2657760 R0
protect {net2977} 20 5055680 2406880 R0
