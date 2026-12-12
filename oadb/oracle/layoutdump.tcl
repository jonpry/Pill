# Dump a layout cellview's shapes through the real OpenAccess API, as ground
# truth for oadb.
#
#   oadb/oracle/run_layout.sh path/to/cell/layout/layout.oa   (sets up the library)
#
# Prints one Tcl list per shape: type layerNum purposeNum then the geometry
# (rect: l b r t; polygon/path: points; text: x y string; inst: lib cell x y orient).

lappend auto_path $env(OA_TCL_DIR)
package require oa

oa::LibDefListOpenLibs
set design [oa::DesignOpen oadbOracle [lindex $argv 0] layout r]
set block [oa::getTopBlock $design]

proc each {var coll body} {
  upvar 1 $var o
  while {[set o [oa::getNext $coll]] ne ""} { uplevel 1 $body }
}

set dbu [oa::getDBUPerUU [oa::getTech $design] [oa::getViewType $design]]
puts [list dbu $dbu]
each s [oa::getShapes $block] {
  set type [oa::getName [oa::getType $s]]
  set lp [list [oa::getLayerNum $s] [oa::getPurposeNum $s]]
  switch $type {
    Rect { set g [oa::getBBox $s] }
    Polygon { set g [oa::getPoints $s] }
    PathSeg - Path { set g [list [oa::getWidth $s] [oa::getPoints $s]] }
    Text { set g [list [oa::getOrigin $s] [oa::getText $s]] }
    default { set g [oa::getBBox $s] }
  }
  puts [concat [list $type] $lp [list $g]]
}
each i [oa::getInsts $block] {
  puts [list Inst [oa::getLibName $i] [oa::getCellName $i] [oa::getOrigin $i] [oa::getName [oa::getOrient $i]]]
}
