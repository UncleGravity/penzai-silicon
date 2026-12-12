# Sixteen north-oriented 1 KiB OCD macros. Widen the side feeds into the
# unobstructed Metal4 interior/10 um halo, preserving their facing access edges.
# Connectivity is checked separately on every macro and all four supply nets.
set matrix_macros {}
foreach inst [[ord::get_db_block] getInsts] {
    if {[[$inst getMaster] getName] eq "gf180mcu_ocd_ip_sram__sram1024x8m8wm1"} {
        lappend matrix_macros [$inst getName]
    }
}
if {[llength $matrix_macros] != 16} {error "Expected exactly sixteen matrix SRAM macros"}
define_pdn_grid -macro -cells {gf180mcu_ocd_ip_sram__sram1024x8m8wm1} \
    -name matrix_sram -starts_with POWER -halo "10 10"
add_pdn_connect -grid matrix_sram \
    -layers "$::env(PDN_VERTICAL_LAYER) $::env(PDN_HORIZONTAL_LAYER)"
add_pdn_connect -grid matrix_sram -layers "$::env(PDN_VERTICAL_LAYER) Metal3"
add_pdn_stripe -grid matrix_sram -layer Metal4 -width 6.00 -offset -1.64 \
    -spacing 0.28 -pitch 298.30 -starts_with GROUND -number_of_straps 2 -allow_out_of_core
add_pdn_stripe -grid matrix_sram -layer Metal4 -width 4.00 -offset 50.80 \
    -spacing 0.28 -pitch 48.86 -starts_with GROUND -number_of_straps 5
