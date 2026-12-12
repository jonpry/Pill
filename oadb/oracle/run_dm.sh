#!/bin/sh
# Dump a cell's (or cell view's) data.dm properties through OpenAccess.
#   oadb/oracle/run_dm.sh path/to/lib/cell [view|-] out.txt
set -e
OA_HOME=${OA_HOME:-/opt/synopsys/plat_linux_gcc483_64/3rd/oa}
OA_PLAT=${OA_PLAT:-linux_rhel40_gcc483_64}
OA_TCL_DIR=$OA_HOME/lib/$OA_PLAT/opt
export OA_HOME OA_TCL_DIR
export LD_LIBRARY_PATH=$OA_TCL_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}

cell=$(readlink -f "$1")
view=${2:--}
out=$(readlink -f "$(dirname "$3")")/$(basename "$3")
here=$(dirname "$(readlink -f "$0")")
name=$(basename "$cell")

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/lib"
cp -r "$cell" "$work/lib/$name"
cat > "$work/lib/.oalib" <<EOT
<?xml version="1.0"?>
<Library DMSystem="oaDMFileSys">
    <oaDMFileSys libReadOnly="No" origFileSystem="Unix"/>
</Library>
EOT
cd "$work"
echo "DEFINE oadbDM $work/lib" > lib.defs
tclsh "$here/dmdump.tcl" "$name" "$view" "$out"
