#!/bin/sh
# Run dump.tcl against a tech.db using an installed OpenAccess with Tcl
# bindings (e.g. the one shipped with Synopsys PyCell Studio).
#
#   OA_HOME=/opt/synopsys/plat_linux_gcc483_64/3rd/oa oadb/oracle/run.sh pdk/tech.db out/
#
# The tech.db is copied into a scratch OA library so nothing is written next
# to the original.

set -e
OA_HOME=${OA_HOME:-/opt/synopsys/plat_linux_gcc483_64/3rd/oa}
OA_PLAT=${OA_PLAT:-linux_rhel40_gcc483_64}
OA_TCL_DIR=$OA_HOME/lib/$OA_PLAT/opt
export OA_HOME OA_TCL_DIR
export LD_LIBRARY_PATH=$OA_TCL_DIR${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}

tech=$(readlink -f "$1")
mkdir -p "$2"
out=$(readlink -f "$2")
here=$(dirname "$(readlink -f "$0")")

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/lib"
cp "$tech" "$work/lib/tech.db"
cat > "$work/lib/.oalib" <<EOF
<?xml version="1.0"?>
<Library DMSystem="oaDMFileSys">
    <oaDMFileSys libReadOnly="No" origFileSystem="Unix"/>
</Library>
EOF
cd "$work"
echo "DEFINE oadbOracle $work/lib" > lib.defs
tclsh "$here/dump.tcl" "$work/lib" "$out"
