# source-def a76187ea1787a6f53d4a548ebe1fd3994c02200801d370615ee6cb816a5ffb9b
set stage 2
# Correct excess fanout
# Increase drive for over-capacitance or slow signals
# Guard the fastest data endpoints
# Place protection next to each affected metal fragment
protect {_06310_} 1 2453920 2500960 R0
protect {_06594_} 2 6065920 2430400 MX
protect {_06672_} 3 6100640 2438240 R0
protect {_07958_} 4 5975200 2391200 R0
protect {_12866_} 5 1872640 2391200 R0
protect {_12941_} 6 1704640 2422560 R0
protect {_13097_} 7 2946720 2618560 MX
protect {eco_1_129_net} 8 5246080 1238720 MX
protect {i_chip_core.matrix_fp32.engine.b_value\[7\]} 9 2914240 3794560 MX
protect {i_chip_core.matrix_fp32.engine.dot_acc\[14\]\[7\]} 10 1140160 2453920 R0
protect {i_chip_core.matrix_fp32.engine.dot_acc\[7\]\[0\]} 11 2592800 2453920 R0
protect {i_chip_core.matrix_fp32.engine.sc_out_acc\[5\]} 12 5484640 2657760 R0
protect {i_chip_core.matrix_fp32.engine.sc_out_acc\[5\]} 13 5482400 2657760 R0
protect {net1508} 14 2420320 2665600 MX
protect {net1508} 15 2422560 2665600 MX
protect {net3552} 16 3940160 2657760 R0
protect {net6012} 17 2210880 3747520 MX
protect {net6012} 18 2213120 3747520 MX
