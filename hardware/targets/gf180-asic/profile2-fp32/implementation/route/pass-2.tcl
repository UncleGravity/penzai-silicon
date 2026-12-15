# source-def 464e778cbf1d66a5ff5f8c8e59244a1a83c8a0d2c26ecc6ac03b673bff77c65e
set stage 2
# Give the remote FP sink a leaf of its own, on the same branch at the same depth.
set old [source_net clknet_leaf_66_i_chip_core.matrix_fp32.engine.clk_fp]
set root [source_net clknet_4_11__leaf_i_chip_core.matrix_fp32.engine.clk_fp]
set inst [stage_cell 1 clkbuff_8 3292800 3771040 R0]
set leaf [odb::dbNet_create $block clknet_leaf_extra_fp]
$leaf setSigType CLOCK
[$inst findITerm A] connect $root
[$inst findITerm Y] connect $leaf
set pin [[$block findInst _53453_] findITerm CLK]
if {[$pin getNet] ne $old} {error "Unexpected FP leaf"}
$pin disconnect
$pin connect $leaf
# Remove the now-remote diode after splitting the NOR output. Buffer the long half.
set diode [$block findInst {eco_1_50}]
if {[[$diode getMaster] getName] ne "gf180mcu_as_sc_mcu7t3v3__diode_2"} {error "Expected antenna diode"}
foreach t [$diode getITerms] {$t disconnect}
odb::dbInst_destroy $diode
branch {_16952_} 2 buff_4 3676960 1630720 MX {eco_1_2/A}
# Cover remaining short data paths across gated clock branches.
branch {_05691_} 3 buff_2 3693760 3433920 MX {_53791_/D}
branch {eco_2_3_net} 4 buff_2 3692640 3449600 MX {_53791_/D}
branch {eco_2_4_net} 5 buff_2 3687040 3433920 MX {_53791_/D}
branch {_04411_} 6 buff_2 3716160 3190880 R0 {_53813_/D}
branch {eco_2_6_net} 7 buff_2 3722880 3190880 R0 {_53813_/D}
branch {eco_2_7_net} 8 buff_2 3697120 3198720 MX {_53813_/D}
branch {eco_2_8_net} 9 buff_2 3734080 3198720 MX {_53813_/D}
branch {_06044_} 10 buff_2 3707200 3645600 R0 {_53814_/D}
branch {eco_2_10_net} 11 buff_2 3697120 3661280 R0 {_53814_/D}
branch {_05081_} 12 buff_2 3802400 3261440 MX {_53818_/D}
branch {eco_2_12_net} 13 buff_2 3800160 3245760 MX {_53818_/D}
branch {_04404_} 14 buff_2 3848320 3245760 MX {_53819_/D}
branch {eco_2_14_net} 15 buff_2 3848320 3261440 MX {_53819_/D}
branch {eco_2_15_net} 16 buff_2 3855040 3245760 MX {_53819_/D}
branch {_04412_} 17 buff_2 3881920 3253600 R0 {_53821_/D}
branch {eco_2_17_net} 18 buff_2 3875200 3253600 R0 {_53821_/D}
branch {eco_2_18_net} 19 buff_2 3866240 3261440 MX {_53821_/D}
branch {eco_2_19_net} 20 buff_2 3895360 3253600 R0 {_53821_/D}
branch {eco_1_4_net} 21 buff_2 4061120 3159520 R0 {_53822_/D}
branch {eco_2_21_net} 22 buff_2 4068960 3183040 MX {_53822_/D}
branch {eco_2_22_net} 23 buff_2 4046560 3167360 MX {_53822_/D}
branch {_04439_} 24 buff_2 4119360 3175200 R0 {_53823_/D}
branch {eco_2_24_net} 25 buff_2 4112640 3175200 R0 {_53823_/D}
branch {eco_2_25_net} 26 buff_2 4119360 3198720 MX {_53823_/D}
branch {eco_2_26_net} 27 buff_2 4119360 3159520 R0 {_53823_/D}
branch {_04419_} 28 buff_2 4002880 3175200 R0 {_53824_/D}
branch {eco_2_28_net} 29 buff_2 4002880 3190880 R0 {_53824_/D}
branch {eco_2_29_net} 30 buff_2 3996160 3175200 R0 {_53824_/D}
branch {_04429_} 31 buff_2 4099200 3190880 R0 {_53825_/D}
branch {eco_2_31_net} 32 buff_2 4077920 3198720 MX {_53825_/D}
branch {eco_2_32_net} 33 buff_2 4084640 3206560 R0 {_53825_/D}
branch {_04491_} 34 buff_2 3855040 3261440 MX {_53862_/D}
branch {eco_2_34_net} 35 buff_2 3834880 3261440 MX {_53862_/D}
# Correct excess fanout
# Increase drive for over-capacitance or slow signals
# Guard the fastest data endpoints
branch {_04497_} 36 buff_2 3696000 3535840 R0 {_53794_/D}
branch {_02345_} 37 buff_2 3290560 956480 MX {_57229_/D}
branch {_02346_} 38 buff_2 3317440 909440 MX {_57230_/D}
branch {_02347_} 39 buff_2 3335360 987840 MX {_57231_/D}
branch {_02349_} 40 buff_2 3485440 995680 R0 {_57233_/D}
branch {_02350_} 41 buff_2 3368960 909440 MX {_57234_/D}
branch {_02351_} 42 buff_2 3287200 987840 MX {_57235_/D}
branch {_02352_} 43 buff_2 3682560 932960 R0 {_57236_/D}
branch {eco_2_43_net} 44 buff_2 3691520 909440 MX {_57236_/D}
branch {_02353_} 45 buff_2 3651200 1066240 MX {_57237_/D}
branch {_02354_} 46 buff_2 2792160 1089760 R0 {_57238_/D}
branch {eco_2_46_net} 47 buff_2 2798880 1089760 R0 {_57238_/D}
branch {_02359_} 48 buff_2 3656800 1019200 MX {_57243_/D}
branch {_02360_} 49 buff_2 3839360 972160 MX {_57244_/D}
branch {_02361_} 50 buff_2 3866240 956480 MX {_57245_/D}
branch {_02363_} 51 buff_2 3631040 987840 MX {_57247_/D}
branch {eco_2_51_net} 52 buff_2 3631040 964320 R0 {_57247_/D}
branch {_02364_} 53 buff_2 3659040 980000 R0 {_57248_/D}
branch {_02365_} 54 buff_2 3343200 948640 R0 {_57249_/D}
branch {_02366_} 55 buff_2 3545920 980000 R0 {_57250_/D}
branch {_02367_} 56 buff_2 3133760 987840 MX {_57251_/D}
branch {_02368_} 57 buff_2 3165120 1003520 MX {_57252_/D}
branch {_02369_} 58 buff_2 3613120 972160 MX {_57253_/D}
branch {eco_2_58_net} 59 buff_2 3614240 956480 MX {_57253_/D}
branch {_02370_} 60 buff_2 3447360 925120 MX {_57254_/D}
branch {_02371_} 61 buff_2 3450720 1019200 MX {_57255_/D}
branch {_02372_} 62 buff_2 3421600 1019200 MX {_57256_/D}
branch {_02373_} 63 buff_2 3492160 1011360 R0 {_57257_/D}
branch {_02374_} 64 buff_2 3492160 1050560 MX {_57258_/D}
branch {_02375_} 65 buff_2 3455200 987840 MX {_57259_/D}
branch {_02376_} 66 buff_2 3526880 987840 MX {_57260_/D}
branch {_02382_} 67 buff_2 3748640 964320 R0 {_57266_/D}
branch {_02383_} 68 buff_2 3591840 964320 R0 {_57267_/D}
branch {eco_2_68_net} 69 buff_2 3584000 940800 MX {_57267_/D}
branch {_02393_} 70 buff_2 3776640 893760 MX {_57277_/D}
branch {_02394_} 71 buff_2 3727360 909440 MX {_57278_/D}
branch {_02396_} 72 buff_2 3603040 940800 MX {_57280_/D}
branch {eco_2_72_net} 73 buff_2 3606400 932960 R0 {_57280_/D}
branch {_02397_} 74 buff_2 3655680 885920 R0 {_57281_/D}
branch {eco_2_74_net} 75 buff_2 3648960 885920 R0 {_57281_/D}
branch {_02402_} 76 buff_2 3504480 893760 MX {_57286_/D}
branch {_02403_} 77 buff_2 3487680 917280 R0 {_57287_/D}
branch {_02404_} 78 buff_2 3525760 885920 R0 {_57288_/D}
branch {_02405_} 79 buff_2 3497760 917280 R0 {_57289_/D}
branch {_02406_} 80 buff_2 3642240 901600 R0 {_57290_/D}
branch {eco_2_80_net} 81 buff_2 3652320 917280 R0 {_57290_/D}
branch {_02407_} 82 buff_2 3409280 917280 R0 {_57291_/D}
branch {_02408_} 83 buff_2 3391360 885920 R0 {_57292_/D}
# Place protection next to each affected metal fragment
protect {_08163_} 84 6199200 3778880 MX
protect {_09104_} 85 2870560 2399040 MX
protect {_09342_} 86 3448480 2391200 R0
protect {_16335_} 87 6127520 2406880 R0
protect {_16372_} 88 6291040 2414720 MX
protect {_19630_} 89 2829120 2563680 R0
protect {_20445_} 90 2129120 2391200 R0
protect {_20445_} 91 2096640 2399040 MX
protect {_26024_} 92 4407200 3872960 MX
protect {eco_1_164_net} 93 4160800 1756160 MX
protect {i_chip_core.matrix_fp32.engine.scale.result\[15\]} 94 4567360 3880800 R0
protect {in_bidir__27___pad_buf_net} 95 6767040 2955680 R0
protect {net10021} 96 2145920 2579360 R0
protect {net10062} 97 2076480 3778880 MX
protect {net10284} 98 5188960 3763200 MX
protect {net10341} 99 4798080 4100320 R0
protect {net10410} 100 6513920 2414720 MX
protect {net10518} 101 4468800 3896480 R0
protect {net10521} 102 5978560 4084640 R0
protect {net10923} 103 5028800 3818080 R0
protect {net11164} 104 3502240 1191680 MX
branch {net2014} 105 buff_4 4161920 3865120 R0 {_52022_/C _52005_/C _49349_/C _50168_/C _49448_/C}
