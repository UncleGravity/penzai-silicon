# source-def 1491fa74b37f0c3b67b13f141727d7d71fe3612e1f143be62654de96407f356c
set stage 3
# Guard the fastest data endpoints
branch {_04212_} 1 buff_2 967680 1975680 MX {_54116_/D}
branch {_04314_} 2 buff_2 1075200 1646400 MX {_54220_/D}
# Place protection next to each affected metal fragment
protect {_16367_} 3 3006080 3755360 R0
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].macro_data\[13\]} 4 4723040 2649920 MX
protect {i_chip_core.matrix_fp32.scratchpad.banks\[2\].macro_data\[20\]} 5 4954880 2626400 R0
