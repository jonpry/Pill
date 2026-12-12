#!/bin/sh
# Run layoutdump.tcl on a cell's layout.oa (copied into a scratch OA library)
#
#   oadb/oracle/run_layout.sh lib/cell/layout/layout.oa [tech.db]
#
# The tech.db (for the database units) defaults to the one next to the library.

set -e
OA_HOME=${OA_HOME:-/opt/synopsys/plat_linux_gcc483_64/3rd/oa}
OA_PLAT=${OA_PLAT:-linux_rhel40_gcc483_64}
OA_TCL_DIR=$OA_HOME/lib/$OA_PLAT/opt
export OA_HOME OA_TCL_DIR
export LD_LIBRARY_PATH=$OA_TCL_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}

oa=$(readlink -f "$1")
celldir=$(dirname "$(dirname "$oa")")
cell=$(basename "$celldir")
tech=$(readlink -f "${2:-$(dirname "$celldir")/tech.db}")
here=$(dirname "$(readlink -f "$0")")

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/lib/$cell/layout"
cp "$oa" "$work/lib/$cell/layout/layout.oa"
cp "$tech" "$work/lib/tech.db"
cat > "$work/lib/.oalib" <<XML
<?xml version="1.0"?>
<Library DMSystem="oaDMFileSys">
    <oaDMFileSys libReadOnly="No" origFileSystem="Unix"/>
</Library>
XML
cd "$work"
echo "DEFINE oadbOracle $work/lib" > lib.defs
tclsh "$here/layoutdump.tcl" "$cell"
