# Report-only replay of the maintained recipe against an existing routed project.
# The Python staging manifest and VM launcher verify unchanged physical inputs.
lassign $argv input_dir output_dir quarter_cycles parent_project
set argc 3
set argv [list $input_dir $output_dir $quarter_cycles]
set f [open [file join $input_dir kr260.tcl] r]
set recipe [read $f]; close $f
set marker {if {[catch {build} message options]}}
set stop [string first $marker $recipe]
if {$stop < 0} {error "Cannot locate maintained build entry point"}
eval [string range $recipe 0 [expr {$stop-1}]]
set_param general.maxThreads 4
open_project [file join $parent_project output project host_link.xpr]
open_run impl_1
write_checkpoint [file join $output_dir routed.dcp]
set body [info body build]
set start [string first {    config_timing_analysis} $body]
if {$start < 0} {error "Cannot locate maintained report stage"}
if {[catch {eval [string range $body $start end]} message options]} {
    status "FAILED: $message"
    puts stderr [dict get $options -errorinfo]
    exit 1
}
exit
