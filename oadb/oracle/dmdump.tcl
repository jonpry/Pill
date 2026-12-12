# Dump the properties of a cell's or a cell view's data.dm through the real
# OpenAccess API, as ground truth for oadb.dm.
#   oadb/oracle/run_dm.sh path/to/cell [view] out.txt
lappend auto_path $env(OA_TCL_DIR)
package require oa
lassign $argv cell view outfile
oa::LibDefListOpenLibs
proc nm {x} { if {$x eq "" || [catch {oa::getName $x} n]} { return - }; return $n }
proc dumpprops {f obj depth} {
  set it [oa::getProps $obj]
  while {[set p [oa::getNext $it]] ne ""} {
    set t [nm [oa::getType $p]]
    switch -- $t {
      AppProp  { set v [list [oa::getAppType $p] [oa::getSize $p]] }
      HierProp { set v {} }
      default  { set v ?; catch {set v [oa::getValue $p]} }
    }
    puts $f [list $depth [nm $p] $t $v]
    if {$t eq "HierProp"} { dumpprops $f $p [expr {$depth + 1}] }
  }
}
if {$view eq "-"} {
  set dm [oa::CellDMDataOpen oadbDM $cell r]
} else {
  set dm [oa::CellViewDMDataOpen oadbDM $cell $view r]
}
set f [open $outfile w]
dumpprops $f $dm 0
close $f
