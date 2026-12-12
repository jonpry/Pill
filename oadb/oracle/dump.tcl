# Dump tech data through the real OpenAccess API, as ground truth for oadb.
#
#   oadb/oracle/run.sh path/to/tech.db outdir   (run.sh sets up the library)
#
# Writes outdir/layers.txt, outdir/purposes.txt (Tcl lists, one per line).

lappend auto_path $env(OA_TCL_DIR)
package require oa

set outdir [lindex $argv 1]

oa::LibDefListOpenLibs
set tech [oa::TechOpen oadbOracle r]

proc nm {x} { if {$x eq "" || [catch {oa::getName $x} n]} { return - }; return $n }
proc each {var coll body} {
  upvar 1 $var o
  while {[set o [oa::getNext $coll]] ne ""} { uplevel 1 $body }
}
proc valstr {v} {
  set s ?
  catch {set s [oa::get $v]}
  if {[string match oa:0x* $s]} { set s [nm $s] }
  return "[nm [oa::getType $v]]:$s"
}

set f [open $outdir/layers.txt w]
each l [oa::getLayers $tech] {
  set type [nm [oa::getType $l]]
  set rec [list [oa::getName $l] [oa::getNumber $l] $type]
  if {$type eq "PhysicalLayer"} {
    lappend rec [nm [oa::getMaterial $l]] [oa::getMaskNumber $l]
  } elseif {$type eq "DerivedLayer"} {
    set l1 -; set l2 -
    catch {set l1 [nm [oa::getLayer1 $l]]}
    catch {set l2 [nm [oa::getLayer2 $l]]}
    set ps {}
    set pa [oa::getParams $l]
    for {set i 0} {$i < [oa::getNumElements $pa]} {incr i} {
      set p [oa::get $pa $i]
      lappend ps [list [nm [oa::getDef $p]] [valstr [oa::getValue $p]]]
    }
    lappend rec $l1 $l2 [nm [oa::getDef $l]] $ps
  }
  puts $f $rec
}
close $f

set f [open $outdir/purposes.txt w]
each p [oa::getPurposes $tech] { puts $f [list [oa::getName $p] [oa::getNumber $p]] }
close $f

proc vec {v} { return [list [oa::x $v] [oa::y $v]] }
set f [open $outdir/viadefs.txt w]
each v [oa::getViaDefs $tech] {
  set t [nm [oa::getType $v]]
  set rec [list [oa::getName $v] $t [nm [oa::getLayer1 $v]] [nm [oa::getLayer2 $v]]]
  if {$t eq "StdViaDef"} {
    set p [oa::getParams $v]
    lappend rec [oa::getCutLayer $p] [oa::getCutWidth $p] [oa::getCutHeight $p] \
      [oa::getCutRows $p] [oa::getCutColumns $p] [vec [oa::getCutSpacing $p]] \
      [vec [oa::getLayer1Enc $p]] [vec [oa::getLayer2Enc $p]] \
      [vec [oa::getLayer1Offset $p]] [vec [oa::getLayer2Offset $p]] [vec [oa::getOriginOffset $p]] \
      [nm [oa::getImplant1 $v]] [nm [oa::getImplant2 $v]]
  } else {
    lappend rec [oa::getLibName $v] [oa::getCellName $v] [oa::getViewName $v]
  }
  puts $f $rec
}
close $f

# ---- constraints -------------------------------------------------------
proc rng {r} {
  set out [list [nm [oa::getRangeType $r]]]
  foreach m {getLowerBound getUpperBound} { if {![catch {oa::$m $r} x]} { lappend out $x } else { lappend out - } }
  return $out
}
proc arr {a fn} {
  set out {}
  for {set i 0} {$i < [oa::getNumElements $a]} {incr i} { lappend out [$fn [oa::get $a $i]] }
  return $out
}
proc ident {x} { return $x }
proc dual {d} { return [list [oa::getFirst $d] [oa::getSecond $d]] }
proc duals {a} { return [arr $a dual] }
proc rngs {a} { return [arr $a rng] }
proc tbl1 {t fn} {
  set out [list [oa::getName $t] [$fn [oa::getDefaultValue $t]]]
  set items {}
  for {set i 0} {$i < [oa::getNumItems $t]} {incr i} { lappend items [list [oa::getHeader $t $i] [$fn [oa::getValue $t $i]]] }
  lappend out $items
  return $out
}
proc tbl2 {t {fn ident}} {
  set rows {}; set cols {}; set vals {}
  for {set i 0} {$i < [oa::getNumRows $t]} {incr i} { lappend rows [oa::getRowHeader $t $i] }
  for {set j 0} {$j < [oa::getNumCols $t]} {incr j} { lappend cols [oa::getColHeader $t $j] }
  for {set i 0} {$i < [oa::getNumRows $t]} {incr i} {
    set r {}
    for {set j 0} {$j < [oa::getNumCols $t]} {incr j} { lappend r [$fn [oa::getValue $t $i $j]] }
    lappend vals $r
  }
  set names {}
  catch {lappend names [oa::getRowName $t] [oa::getColName $t]}
  return [list $names [$fn [oa::getDefaultValue $t]] $rows $cols $vals]
}
proc fmtv {v} {
  if {$v eq ""} { return none }
  set t [nm [oa::getType $v]]
  switch -- $t {
    DualIntValue            { set p [dual $v] }
    LayerArrayValue         { set p [arr [oa::get $v] ident] }
    ViaDefArrayValue        { set p [arr [oa::get $v] nm] }
    IntRangeArrayValue      { set p [rngs [oa::get $v]] }
    IntRangeValue           { set p [rng [oa::get $v]] }
    ValueArrayValue         { set p [arr [oa::get $v] fmtv] }
    Int1DTblValue           { set p [tbl1 [oa::get $v] ident] }
    IntDualIntArrayTblValue { set p [tbl1 [oa::get $v] duals] }
    IntRangeArray1DTblValue { set p [tbl1 [oa::get $v] rngs] }
    Int2DTblValue           { set p [tbl2 [oa::get $v]] }
    IntRangeArray2DTblValue { set p [tbl2 [oa::get $v] rngs] }
    default                 { set p ?; catch {set p [oa::get $v]} }
  }
  return [list $t $p]
}
proc layers {c t} {
  switch -- $t {
    LayerConstraint      { return [list [oa::getLayer $c]] }
    LayerPairConstraint  { return [list [oa::getLayer1 $c] [oa::getLayer2 $c]] }
    LayerArrayConstraint { set a [oa::getLayers $c]; return [arr $a ident] }
    default              { return {} }
  }
}

proc dumpc {f c id} {
  set t [nm [oa::getType $c]]
  set ps {}
  catch {
    set pa [oa::getParams $c]
    for {set i 0} {$i < [oa::getNumElements $pa]} {incr i} {
      set p [oa::get $pa $i]
      lappend ps [list [nm [oa::getDef $p]] [fmtv [oa::getValue $p]]]
    }
  }
  puts $f [list $id $t [nm [oa::getDef $c]] [layers $c $t] [fmtv [oa::getValue $c]] $ps]
}

# constraints.txt: one per constraint, numbered in order of first appearance
#   as a direct member of a group (groups in OA iteration order)
# groups.txt: group name, group def name, direct members (c<id> / g<name>)
set f [open $outdir/constraints.txt w]
set g_f [open $outdir/groups.txt w]
array set cid {}
set n 0
each g [oa::getConstraintGroups $tech] {
  set mem {}
  each m [oa::getMembers $g] {
    set o [oa::getObject $m]
    if {[nm [oa::getType $o]] eq "ConstraintGroup"} {
      lappend mem g[oa::getName $o]
      continue
    }
    if {![info exists cid($o)]} {
      set cid($o) [incr n]
      dumpc $f $o $n
    }
    lappend mem c$cid($o)
  }
  puts $g_f [list [oa::getName $g] [nm [oa::getDef $g]] $mem]
}
close $f
close $g_f

# ---- units --------------------------------------------------------------
set f [open $outdir/units.txt w]
foreach vt {maskLayout schematic schematicSymbol netlist} {
  set v [oa::ViewTypeGet [oa::ReservedViewType $vt]]
  puts $f [list $vt [oa::getDBUPerUU $tech $v] [nm [oa::getUserUnits $tech $v]]]
}
puts $f [list mfgGrid [oa::getDefaultManufacturingGrid $tech]]
close $f
