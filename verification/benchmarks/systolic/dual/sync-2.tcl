# source-def 7b1f871bb36532dc874899b9344942622cc0045e150171569d37a4db6f684bc6
set stage 2
# Increase drive for over-capacitance or slow signals
upgrade {_45105_} nor2b_2 nor2b_4 2869440 3857280 MX
upgrade {_25158_} oai21_2 oai21_4 4341120 4029760 MX
# Place protection next to each affected metal fragment
protect {_04804_} 1 4705120 2391200 R0
protect {_04972_} 2 5819520 1293600 R0
protect {_05271_} 3 1245440 2665600 MX
protect {_05271_} 4 1247680 2665600 MX
protect {_13049_} 5 2457280 3778880 MX
protect {_19750_} 6 1955520 2665600 MX
protect {i_chip_core.matrix_fp32.engine.dot_other\[6\]\[6\]} 7 5728800 4053280 R0
protect {i_chip_core.matrix_fp32.engine.scaler.acc_s1\[31\]} 8 3753120 2391200 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[1\].read_capture\[29\]} 9 4953760 1262240 R0
protect {net1230} 10 3016160 4123840 MX
protect {net2224} 11 1776320 3747520 MX
protect {net5862} 12 4761120 4045440 MX
protect {net6035} 13 3424960 4108160 MX
protect {net6290} 14 3342080 4014080 MX
protect {net6752} 15 6192480 1011360 R0
protect {net7025} 16 1221920 1081920 MX
protect {net7198} 17 1938720 2391200 R0
protect {_13049_} 18 2466240 3771040 R0
protect {i_chip_core.matrix_fp32.engine.scaler.acc_s1\[31\]} 19 3750880 2391200 R0
