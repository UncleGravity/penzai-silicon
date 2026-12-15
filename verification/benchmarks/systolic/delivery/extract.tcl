# SPDX-License-Identifier: Apache-2.0
drc off
crashbackups stop
extract style ngspice()
extract path .
extract do all
extract no resistance
ext2spice lvs
ext2spice hierarchy off
ext2spice subcircuit top on
ext2spice cthresh 0
ext2spice extresist off
foreach w {4 8 16} {
  set n gf180mcu_as_sc_mcu7t3v3__fillcap_$w
  load $n
  extract all
  ext2spice -o fillcap_$w.spice $n
}
quit -noprompt
