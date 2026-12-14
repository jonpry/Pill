#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""OpenAccess technology database (tech.db) on top of OADatabase.

String table (0x10e): u32 ?(0x20000), u32 bytes-of-strings, 16 zero bytes,
then NUL-terminated strings. Strings appear in the order the tech file
interned them. Two reference styles are seen:
  name columns (e.g. layer 0x301):        ref = offset - 0x17  (0 = none)
  extension ids (bit 63 set, col 0x102):  ref = offset - 0x18

Tables identified so far (see table.py for the column-store layout). Name
column and object kinds were matched against the string table:
  0x16   layers       0x301 name, 0x300 layer number + 1,
                      class 0 physical / 1 derived
  0x104  purposes     0x301 name, 0x300 purpose number + 21 (so drawing = -1
                      is stored as 20), class 8-15 OA built-ins; includes the
                      pseudo-purposes oaAny / oaNo, which OA doesn't iterate
  0x105  via defs     0x300 name (MD_OD, M1_M0, ...)
  0x10f  via defs?    0x300 name (similar list to 0x105)
Constraints (all checked against OA, except the value types noted below):
  0x13   constraints   class 1 simple / 3 layer / 5 layer pair / 7 layer array
                       0x201 def (row of 0x12), 0x202 value (row of 0xe),
                       0x200 = 2*(row+1) (an id), 0x104 index within class
                       nested 0x300/0x200: layer number + 1 (layer constraints)
                       nested 0x301/0x200,0x201: layer pair
                       nested 0x302: layer arrays, var_arrays() of plain layer
                         numbers in 0x200 (0x201 is a parallel list that looks
                         like purpose numbers; not exposed by OA's API)
                       nested 0x101 (SizedTable) / 0x203: param lists,
                         a var_arrays() column of 0-based rows of 0x11
  0x11   constraint params  0x200 def (row of 0x10), 0x201 value (row of 0xe)
  0x12   constraint defs        0x200 name (cutClass, validRoutingLayers, ...)
  0x10   constraint param defs  0x200 name (numCuts, insideLayers, ...)
  0x14   constraint groups  0x200 tagged name ref (odd: 2*(offset-0x18)+1),
                       0x201 first membership row (1-based, 0 = empty)
  0x15   group memberships  0x200 next membership row, 0x201 member row
                       (1-based), 0x202 member type (9 constraint, 10 group,
                       12 ?), 0x203 owning group
  0x26   constraint group defs  0x200 name (oaFoundry, cutClass, ...)
  Constraint table order equals OA's order of first direct membership.
  All 17 value types seen here decode (see _value_cols): scalars are raw
  arrays; ranges are (type, lower, upper) int32 records; arrays and lookup
  tables use var_arrays() columns (1D: headers 0x304, values 0x305, per-item
  counts 0x306, default; 2D: row/col headers 0x308/0x309, row-major values
  0x30a, per-cell counts 0x30b, default). Array element refs: layer arrays
  hold layer numbers, via def arrays 0-based rows of 0x10f (via def
  headers, not 0x105), value arrays
  0-based value rows.
  0x21   derived layer ops      0x200 name (oaSelect, OR, NOT, cdnColorSpec,
                                TOUCHING, AND, avoiding, straddling)
  0x110  derived layer param defs  0x200 name (oaSelectShapesWithPurpose, ...)
  0x20   derived layer params   0x300 param def row, 0x301 value row (0xe)
  0x1b   layer references       0x300 layer number + 1. Things that point at
                                a layer by number go through this table, and
                                the number need not be a defined layer.
  0xe    values (oaValue)       class code = value type (VALUE_CLASSES),
                                0x104 = index in that type's nested
                                sub-table, e.g. int -> 0x202/0x300 raw int32,
                                purpose -> 0x306/0x300 packed, number + 1

Via defs (0x105): class 0 std / 1 custom, 0x300 name, 0x307/0x308 layer1/
layer2 (1-based rows of 0x1b). Nested 0x305/0x202 holds the std via params:
raw records of 22 int32 (database units), one per std via in 0x104 order:
  0-3 layer1 enc x,y, layer2 enc x,y   4-9 layer1/layer2/origin offset x,y
  10-11 ?   12-13 cut spacing x,y   14-15 ?   16-17 cut width, height
  18 cut layer number   19-20 rows, cols   21 ? (-1)
(the unknown fields are probably implant enclosures/layers; all unset here)
Nested 0x306 holds custom via masters as indices (lib 0x200, cell 0x201,
view 0x202) into a name list that hasn't been found; possibly in the
scrambled region.

Layer table 0x16 nested sub-tables:
  0x307  physical layers (one row per physical layer, in table order)
         0x207 owner row (1-based), 0x202 mask number + 1,
         0x206 material (raw u8, oaMaterial enum)
  0x308  derived layers
         0x204 owner row, 0x205/0x206 layer1/layer2 (1-based rows of 0x1b),
         0x207 op (1-based row of 0x21), 0x208 params (1 + 4 * first row
         of 0x20, 0 = none; a layer's params run to the next one's start)
  0x26   constraint groups      0x200 name (oaFoundry, virtuosoMPTSetup, ...)
  0xb    tech properties        0x300 name (maskGrid, mfgGrid, version strings, ...)
  0xc    tech-file sections     0x300 name (techLayers, layerRules, ...)

Open questions:
  - the region 0x4d0..0x30124, tables 0x8, 0x9, 0x100-0x112 and the 0xa0c
    byte gap at 0x3026c look scrambled: byte values cluster in a small
    alphabet (ff, f4, d4, 8c, 64, ...). Possibly obfuscated/encrypted.
  - directory entries 0x1c..0x1f, 0x25, 0x7 point into the header itself and
    their sizes don't match what's there; treat them as unknown.
  - AppDefs (column 0x102, see AppDefTable): layerAbbreviation and
    LayerNumColorMasks decode; the remaining three are Cadence private ones
    with mangled names (e.g. cdsNoisrevAmehcs = cdsSchemaVersion with its
    words reversed) whose values point into column 0x201 data. Not checked
    against OA: this Tcl binding has no typed AppDef access.
  - value classes other than int and purpose.

Ground truth: PyCell Studio's OA 22.50 libraries (and their Tcl bindings)
open this file. Checked against them: layer names and numbers, purposes,
physical layer material and mask number, derived layer op/operands/params.
"""

import struct
from collections import namedtuple

from .db import OADatabase
from .table import ColumnTable, AppDefTable, SizedTable, var_arrays

STRING_TABLE = 0x10e
STRING_TABLE_HDR = 0x18
NAME_REF_BIAS = 0x17

LAYER_TABLE = 0x16
PURPOSE_TABLE = 0x104

PROP_TABLE = 0xb
# oaUserUnits codes seen (checked against OA: maskLayout micron, others inch)
USER_UNITS = {0: 'micron', 5: 'inch'}

LAYER_REF_TABLE = 0x1b
DERIVED_OP_TABLE = 0x21
DERIVED_PARAM_DEF_TABLE = 0x110
DERIVED_PARAM_TABLE = 0x20
VALUE_TABLE = 0xe

LAYER_CLASSES = {0: 'physical', 1: 'derived'}

LAYER_NUMBER_BIAS = 1
PURPOSE_NUMBER_BIAS = 21

# oaMaterial enum, only values seen and checked against OA
MATERIALS = {0: 'other', 1: 'nWell', 2: 'pWell', 5: 'nImplant', 6: 'pImplant',
             7: 'poly', 8: 'cut', 9: 'metal', 10: 'contactlessMetal',
             11: 'diffusion', 12: 'recognition'}

# value table (0xe) classes -> (type name, nested column of 0xe)
VALUE_CLASSES = {
    1: ('BooleanValue', 0x201), 3: ('IntValue', 0x202), 5: ('FltValue', 0x203),
    7: ('LayerArrayValue', 0x301), 9: ('Int1DTblValue', 0x204),
    13: ('Int2DTblValue', 0x206), 21: ('DualIntValue', 0x20a),
    27: ('ValueArrayValue', 0x20d), 29: ('ViaDefArrayValue', 0x302),
    31: ('LayerValue', 0x300), 41: ('IntDualIntArrayTblValue', 0x20f),
    43: ('IntRangeValue', 0x210), 47: ('PurposeValue', 0x306),
    53: ('StringValue', 0x212), 55: ('IntRangeArrayValue', 0x213),
    57: ('IntRangeArray1DTblValue', 0x214), 59: ('IntRangeArray2DTblValue', 0x215),
}
VALUE_INT = 3
VALUE_PURPOSE = 47

CONSTRAINT_TABLE = 0x13
CONSTRAINT_DEF_TABLE = 0x12
CONSTRAINT_PARAM_TABLE = 0x11
CONSTRAINT_PARAM_DEF_TABLE = 0x10
CONSTRAINT_GROUP_TABLE = 0x14
CONSTRAINT_GROUP_MEM_TABLE = 0x15
CONSTRAINT_GROUP_DEF_TABLE = 0x26
CONSTRAINT_CLASSES = {1: 'SimpleConstraint', 3: 'LayerConstraint',
                      5: 'LayerPairConstraint', 7: 'LayerArrayConstraint'}
GROUP_MEMBER_CONSTRAINT, GROUP_MEMBER_GROUP = 9, 10

RANGE_TYPES = ['lessThan', 'lessThanEqual', 'greaterThan', 'greaterThanEqual', 'closed', 'open']


def _range(rec):
    """(type, lower, upper) from a stored (type, lower, upper) record; the
    unused bound of a one-sided range is None."""
    k, lo, hi = rec
    name = RANGE_TYPES[k] if k < len(RANGE_TYPES) else 'range%d' % k
    if k in (0, 1):
        lo = None
    elif k in (2, 3):
        hi = None
    return (name, lo, hi)


def _chunks(flat, counts):
    out, p = [], 0
    for n in counts:
        out.append(list(flat[p:p + n]))
        p += n
    return out


Constraint = namedtuple('Constraint', 'kind name layers value params')
Group = namedtuple('Group', 'name members')

APPDEF_REF_BIAS = 0x18
APPDEF_INT, APPDEF_STRING = 0, 2

VIADEF_TABLE = 0x105
VIA_REC_WORDS = 22

StdVia = namedtuple('StdVia', 'cut_layer cut_width cut_height rows cols cut_spacing '
                    'layer1_enc layer2_enc layer1_offset layer2_offset origin_offset')
ViaDef = namedtuple('ViaDef', 'name kind layer1 layer2 params master')

Layer = namedtuple('Layer', 'name number kind index material mask derived abbrev props')
Derived = namedtuple('Derived', 'op layer1 layer2 params')
Purpose = namedtuple('Purpose', 'name number builtin index')


class _EmptyTable:
    """Stand-in for a value sub-table that the database does not have."""
    count = 0

    def __init__(self):
        self.cols = {}

    def is_array(self, cid):
        return False

    def array(self, cid):
        return []

    def raw(self, cid, fmt, n=None):
        return []


class TechDB(OADatabase):
    def __init__(self, path):
        super().__init__(path)
        self._load_strings()
        self._ctables = {}

    def _load_strings(self):
        """Build {offset: string}, offset relative to the start of the table."""
        self.strings = {}
        t = self.by_id.get(STRING_TABLE)
        if t is None or not t.present:
            return
        d = t.data
        pos = STRING_TABLE_HDR
        while pos < len(d):
            end = d.find(b'\0', pos)
            if end < 0:
                end = len(d)
            if end > pos:
                self.strings[pos] = d[pos:end].decode('latin-1')
            pos = end + 1

    def string_at(self, off):
        return self.strings.get(off)

    def name(self, ref):
        """Resolve a name-column reference."""
        if not ref:
            return None
        return self.strings.get(ref + self._name_bias())

    def _name_bias(self):
        """Name references point a fixed distance before their string: 0x17
        in OA 22.50+ databases, 0x13 in older ones (22.43). Pick the one that
        resolves every layer name."""
        if not hasattr(self, '_bias'):
            self._bias = NAME_REF_BIAS
            t = self.ctable(LAYER_TABLE)
            refs = [r for r in t.array(0x301)[:t.count] if r]
            if refs:
                hits = lambda b: sum(r + b in self.strings for r in refs)
                self._bias = max((NAME_REF_BIAS, 0x13), key=hits)
        return self._bias

    def ctable(self, tid):
        """The table with this id parsed as a ColumnTable (cached)."""
        if tid not in self._ctables:
            self._ctables[tid] = ColumnTable(self.table(tid).data)
        return self._ctables[tid]

    def names(self, tid, cid):
        """Name column of a table as a list of strings."""
        t = self.ctable(tid)
        return [self.name(r) for r in t.array(cid)[:t.count]]

    def _value_cols(self):
        """Decoded value sub-table columns, cached: {class: callable(index)}"""
        if hasattr(self, '_vcols'):
            return self._vcols
        t = self.ctable(VALUE_TABLE)
        def sub(cls):
            cid = VALUE_CLASSES[cls][1]
            # an older or sparser database leaves out the types it never uses
            return t.nested(cid) if cid in t.col_range else _EmptyTable()

        def packed_or(n, cid, default):
            return n.array(cid) if n.is_array(cid) and n.array(cid) else [default] * n.count

        def var(n, cid, elem='i'):
            d = n.cols.get(cid)
            if d is None or struct.unpack_from('<I', d, 4)[0] == 0:     # empty column
                return [()] * n.count
            return var_arrays(d, n.count, elem)

        ints = sub(3).raw(0x300, 'i')
        bools = sub(1).raw(0x300, 'I')
        flts = sub(5).raw(0x300, 'f')
        d = sub(21)
        dual = list(zip(d.raw(0x300, 'i'), d.raw(0x301, 'i')))
        strs = sub(53).array(0x300)
        lays = sub(31).array(0x300)
        purp = sub(47).array(0x300)
        rng = sub(43)
        rng = [struct.unpack_from('<3i', rng.cols[0x300], 4 + 12 * k) for k in range(rng.count)]
        rarr = var(sub(55), 0x300, '3i')
        larr = var(sub(7), 0x300, 'I')
        varr = var(sub(29), 0x301, 'I')
        xarr = var(sub(27), 0x300, 'I')
        vianames = self.names(0x10f, 0x300)      # via def headers

        # 1D tables: name 0x300, headers 0x304, values 0x305 [, counts 0x306], default
        n = sub(9)
        t1 = (packed_or(n, 0x300, 0), var(n, 0x304), var(n, 0x305), n.raw(0x306, 'i', n.count))
        n = sub(41)
        t1d = (packed_or(n, 0x300, 0), var(n, 0x304), var(n, 0x305, '2i'),
               var(n, 0x306), var(n, 0x307, '2i'))
        n = sub(57)
        t1r = (packed_or(n, 0x300, 0), var(n, 0x304), var(n, 0x305, '3i'),
               var(n, 0x306), var(n, 0x307, '3i'))
        # 2D tables: names 0x300/0x301, row/col headers 0x308/0x309, values 0x30a
        n = sub(13)
        t2 = (packed_or(n, 0x300, 0), packed_or(n, 0x301, 0), var(n, 0x308), var(n, 0x309),
              var(n, 0x30a), n.raw(0x30b, 'i', n.count))
        n = sub(59)
        t2r = (packed_or(n, 0x300, 0), packed_or(n, 0x301, 0), var(n, 0x308), var(n, 0x309),
               var(n, 0x30a, '3i'), var(n, 0x30b), var(n, 0x30c, '3i'))

        def tbl1(i):
            name, h, v, dflt = (x[i - 1] for x in t1)
            return {'name': self.name(name) or '', 'default': dflt, 'items': list(zip(h, v))}

        def tbl1d(i):
            name, h, v, cnt, dflt = (x[i - 1] for x in t1d)
            return {'name': self.name(name) or '', 'default': list(dflt),
                    'items': list(zip(h, _chunks(v, cnt)))}

        def tbl1r(i):
            name, h, v, cnt, dflt = (x[i - 1] for x in t1r)
            return {'name': self.name(name) or '', 'default': [_range(r) for r in dflt],
                    'items': list(zip(h, [[_range(r) for r in c] for c in _chunks(v, cnt)]))}

        def tbl2(i):
            rn, cn, rh, ch, v, dflt = (x[i - 1] for x in t2)
            ncol = len(ch)
            return {'names': (self.name(rn) or '', self.name(cn) or ''), 'default': dflt,
                    'rows': list(rh), 'cols': list(ch),
                    'values': [list(v[r * ncol:(r + 1) * ncol]) for r in range(len(rh))]}

        def tbl2r(i):
            rn, cn, rh, ch, v, cnt, dflt = (x[i - 1] for x in t2r)
            cells = [[_range(r) for r in c] for c in _chunks(v, cnt)]
            ncol = len(ch)
            return {'names': (self.name(rn) or '', self.name(cn) or ''), 'default': [_range(r) for r in dflt],
                    'rows': list(rh), 'cols': list(ch),
                    'values': [cells[r * ncol:(r + 1) * ncol] for r in range(len(rh))]}

        self._vcols = {
            1: lambda i: bools[i - 1],
            3: lambda i: ints[i - 1],
            5: lambda i: flts[i - 1],
            7: lambda i: list(larr[i - 1]),
            9: tbl1,
            13: tbl2,
            21: lambda i: dual[i - 1],
            27: lambda i: [self.value(r + 1) for r in xarr[i - 1]],
            29: lambda i: [vianames[r] for r in varr[i - 1]],
            31: lambda i: lays[i - 1] - LAYER_NUMBER_BIAS,
            41: tbl1d,
            43: lambda i: _range(rng[i - 1]),
            47: lambda i: self.purpose_names().get(purp[i - 1] - 1, purp[i - 1] - 1),
            53: lambda i: self.name(strs[i - 1]),
            55: lambda i: [_range(r) for r in rarr[i - 1]],
            57: tbl1r,
            59: tbl2r,
        }
        return self._vcols

    def value(self, row):
        """Decode row (1-based) of the value table to (type name, value).
        Types not decoded yet give (type name, ('raw', index))."""
        t = self.ctable(VALUE_TABLE)
        if not hasattr(self, '_vrows'):
            self._vrows = (t.classes(), t.array(0x104))
        cls, idx = self._vrows[0][row - 1], self._vrows[1][row - 1]
        name = VALUE_CLASSES.get(cls, ('class%d' % cls, None))[0]
        f = self._value_cols().get(cls)
        return (name, f(idx) if f else ('raw', idx))

    def constraints(self):
        """All constraints in table order (which is also the order in which
        they first appear as direct group members)."""
        t = self.ctable(CONSTRAINT_TABLE)
        c = t.count
        cls, idx = t.classes()[:c], t.array(0x104)[:c]
        defs = self.names(CONSTRAINT_DEF_TABLE, 0x200)
        cdef, vrow = t.array(0x201)[:c], t.array(0x202)[:c]
        one = t.nested(0x300).array(0x200)
        pair = t.nested(0x301)
        pair = list(zip(pair.array(0x200), pair.array(0x201)))
        arr = t.nested(0x302)
        arr = var_arrays(arr.cols[0x200], arr.count, 'I')

        ext = SizedTable(t.buf, *t.col_range[0x101])
        plist = var_arrays(ext.cols[0x203], c)
        pt = self.ctable(CONSTRAINT_PARAM_TABLE)
        pdef, pval = pt.array(0x200)[:pt.count], pt.array(0x201)[:pt.count]
        pdefs = self.names(CONSTRAINT_PARAM_DEF_TABLE, 0x200)

        out = []
        for i in range(c):
            kind = CONSTRAINT_CLASSES.get(cls[i], 'class%d' % cls[i])
            if cls[i] == 3:
                layers = (one[idx[i] - 1] - LAYER_NUMBER_BIAS,)
            elif cls[i] == 5:
                layers = tuple(x - LAYER_NUMBER_BIAS for x in pair[idx[i] - 1])
            elif cls[i] == 7:
                layers = tuple(arr[idx[i] - 1])
            else:
                layers = ()
            params = [(pdefs[pdef[j] - 1], self.value(pval[j])) for j in plist[i]]
            out.append(Constraint(kind, defs[cdef[i] - 1], layers, self.value(vrow[i]), params))
        return out

    def constraint_groups(self):
        """[Group]: members are ('c', constraint row) or ('g', group row),
        0-based, in OA order."""
        g = self.ctable(CONSTRAINT_GROUP_TABLE)
        names = [self.tagged_name(x) for x in g.array(0x200)[:g.count]]
        first = g.array(0x201)[:g.count]
        m = self.ctable(CONSTRAINT_GROUP_MEM_TABLE)
        nxt, obj, typ = (m.array(k)[:m.count] for k in (0x200, 0x201, 0x202))
        out = []
        for gi in range(g.count):
            mem, r = [], first[gi]
            while r:
                k = typ[r - 1]
                if k == GROUP_MEMBER_CONSTRAINT:
                    mem.append(('c', obj[r - 1] - 1))
                elif k == GROUP_MEMBER_GROUP:
                    mem.append(('g', obj[r - 1] - 1))
                r = nxt[r - 1]
            out.append(Group(names[gi], mem))
        return out

    def tagged_name(self, ref):
        """Name refs with a tag bit (constraint groups): odd = string table
        offset 2*(off - 0x18) + 1; even refs point elsewhere (unknown)."""
        if ref & 1:
            return self.strings.get((ref - 1) // 2 + APPDEF_REF_BIAS)
        return None

    def purpose_names(self):
        if not hasattr(self, '_purpose_names'):
            self._purpose_names = {p.number: p.name for p in self.purposes()}
        return self._purpose_names

    def _derived(self):
        """{layer row (0-based): Derived}"""
        n = self.ctable(LAYER_TABLE).nested(0x308)
        c = n.count
        owner, l1, l2, op, pstart = (n.array(k)[:c] for k in (0x204, 0x205, 0x206, 0x207, 0x208))

        refs = self.ctable(LAYER_REF_TABLE).array(0x300)
        ops = self.names(DERIVED_OP_TABLE, 0x200)
        pdefs = self.names(DERIVED_PARAM_DEF_TABLE, 0x200)
        pt = self.ctable(DERIVED_PARAM_TABLE)
        pdef, pval = pt.array(0x300)[:pt.count], pt.array(0x301)[:pt.count]

        def ref(r):
            return refs[r - 1] - LAYER_NUMBER_BIAS if r else None

        starts = sorted(x for x in pstart if x) + [pt.count * 4 + 1]
        out = {}
        for i in range(c):
            params = []
            if pstart[i]:
                a = (pstart[i] - 1) // 4
                b = (starts[starts.index(pstart[i]) + 1] - 1) // 4
                params = [(pdefs[pdef[j] - 1], self.value(pval[j])) for j in range(a, b)]
            out[owner[i] - 1] = Derived(ops[op[i] - 1], ref(l1[i]), ref(l2[i]), params)
        return out

    def _physical(self):
        """{layer row (0-based): (material, mask number or None)}"""
        n = self.ctable(LAYER_TABLE).nested(0x307)
        c = n.count
        owner = n.array(0x207)[:c]
        mask = n.array(0x202)[:c]
        mat = n.raw(0x206, 'B', c)
        return {owner[i] - 1: (MATERIALS.get(mat[i], mat[i]), mask[i] - 1 if mask[i] else None)
                for i in range(c)}

    def props(self):
        """Simple tech properties from 0xb, {name: value}: the class low
        nibble gives the type (6 double, 4 string); other kinds (hierarchical
        props, device class code) are skipped. First occurrence wins.
        """
        t = self.ctable(PROP_TABLE)
        c = t.count
        names = [self.name(x) for x in t.array(0x300)[:c]]
        cls, idx = t.classes()[:c], t.array(0x104)[:c]
        dbl = t.nested(0x30a).raw(0x300, 'd')
        strs = t.nested(0x30c).array(0x300)
        out = {}
        for n, k, i in zip(names, cls, idx):
            if n is None or n in out:
                continue
            if k & 0xf == 6:
                out[n] = dbl[i - 1]
            elif k & 0xf == 4:
                out[n] = self.name(strs[i - 1])
        return out

    def view_units(self):
        """{view type: (DBU per user unit, user unit)}, e.g. maskLayout:
        (2000, 'micron'). Read from the readable tail of the table the
        directory lists as id 0x28 (offset 0x3026c, size in the header's extra
        field): records of a NUL-terminated name padded to 8 bytes, u32 DBU,
        u32 unit code. Located by its first record, maskLayout."""
        start = self.by_id[0x28].offset if 0x28 in self.by_id else None
        if start is None:
            return {}
        d = self.data
        end = start + self.hdr_extra
        pos = d.find(b'maskLayout\0', start, end)
        out = {}
        while 0 <= pos < end:
            nul = d.find(b'\0', pos, end)
            name = d[pos:nul]
            if not name or not name.isalnum():
                break
            pos = (nul + 1 + 7) & ~7
            dbu, unit = struct.unpack_from('<II', d, pos)
            out[name.decode()] = (dbu, USER_UNITS.get(unit, unit))
            pos += 8
        return out

    def dbu_per_uu(self, view='maskLayout'):
        return self.view_units().get(view, (None,))[0]

    def appdefs(self, tid):
        """{appdef name: {object row: value}} for a table's extension column.
        Ints and strings are decoded; other types are left raw."""
        t = self.ctable(tid)
        a = AppDefTable(t.buf, *t.col_range[0x102])
        out = {}
        for ref, (typ, _) in a.defs.items():
            vals = a.values(ref)
            if typ == APPDEF_STRING:
                vals = {k: self.name(v) for k, v in vals.items()}
            out[self.strings.get(ref + APPDEF_REF_BIAS, '#%x' % ref)] = vals
        return out

    def layers(self):
        t = self.ctable(LAYER_TABLE)
        names = t.array(0x301)
        nums = t.array(0x300)
        idx = t.array(0x104)
        cls = t.classes()
        phys = self._physical()
        der = self._derived()
        ext = self.appdefs(LAYER_TABLE)
        abbrev = ext.pop('layerAbbreviation', {})
        out = []
        for i in range(t.count):
            mat, mask = phys.get(i, (None, None))
            props = {k: v[i] for k, v in ext.items() if i in v}
            out.append(Layer(self.name(names[i]), nums[i] - LAYER_NUMBER_BIAS,
                             LAYER_CLASSES.get(cls[i], 'class%d' % cls[i]), idx[i],
                             mat, mask, der.get(i), abbrev.get(i), props))
        return out

    def viadefs(self):
        """Via definitions. Std via params are in database units; custom via
        masters are raw (lib, cell, view) name indices for now."""
        import struct
        t = self.ctable(VIADEF_TABLE)
        c = t.count
        names = t.array(0x300)[:c]
        idx = t.array(0x104)[:c]
        cls = t.classes()[:c]
        l1, l2 = t.array(0x307)[:c], t.array(0x308)[:c]
        refs = self.ctable(LAYER_REF_TABLE).array(0x300)
        recs = t.nested(0x305).cols[0x202]
        cust = t.nested(0x306)
        masters = list(zip(*(cust.array(k)[:cust.count] for k in (0x200, 0x201, 0x202))))

        def ref(r):
            return refs[r - 1] - LAYER_NUMBER_BIAS if r else None

        out = []
        for i in range(c):
            params = master = None
            if cls[i] == 0:
                r = struct.unpack_from('<%di' % VIA_REC_WORDS, recs, 4 + 4 * VIA_REC_WORDS * (idx[i] - 1))
                params = StdVia(r[18], r[16], r[17], r[19], r[20], r[12:14],
                                r[0:2], r[2:4], r[4:6], r[6:8], r[8:10])
            else:
                master = masters[idx[i] - 1]
            out.append(ViaDef(self.name(names[i]), 'std' if cls[i] == 0 else 'custom',
                              ref(l1[i]), ref(l2[i]), params, master))
        return out

    def purposes(self):
        t = self.ctable(PURPOSE_TABLE)
        names = t.array(0x301)
        nums = t.array(0x300)
        cls = t.classes()
        return [Purpose(self.name(names[i]), nums[i] - PURPOSE_NUMBER_BIAS, cls[i] != 0, i)
                for i in range(t.count)]
