# SPDX-License-Identifier: Apache-2.0
set dir [file normalize [file dirname [info script]]]
foreach rc {nom min max} {
    set ::env(BLOCK_RC) $rc
    exec [info nameofexecutable] -threads 1 -no_init -exit $dir/extract.tcl > extraction-$rc.log 2>@1
}
