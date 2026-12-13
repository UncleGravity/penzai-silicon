set stage 4
# Increase the size of the existing balancing load without adding a tenth sink or changing leaf connectivity.
upgrade {clkload40} clkbuff_4 clkbuff_8 4652480 2406880 R0
upgrade {_30571_} nor2_2 nor2_4 5857600 2508800 MX
# Guard two borderline data endpoints before final extraction.
branch {_00455_} 1 buff_2 6786080 1873760 R0 {_48966_/D}
branch {_04652_} 2 buff_2 6224960 3904320 MX {_47580_/D}
# Protect remaining metal fragments locally.
protect {_05494_} 3 5878880 4045440 MX
protect {_09699_} 4 3530240 1262240 R0
protect {_15764_} 5 4589760 3802400 R0
protect {_16928_} 6 4854080 2657760 R0
protect {_16928_} 7 4868640 2657760 R0
protect {_22614_} 8 5605600 2485280 R0
protect {net5756} 9 2214240 2618560 MX
protect {net5767} 10 3691520 3598560 R0
protect {net5767} 11 3693760 3598560 R0
protect {net5791} 12 4114880 2673440 R0
protect {net5972} 13 6764800 2822400 MX
protect {net5972} 14 6764800 2838080 MX
protect {net6024} 15 6613600 2391200 R0
protect {net6140} 16 4147360 3026240 MX
protect {net6483} 17 4756640 2406880 R0
protect {net6483} 18 4732000 2399040 MX
