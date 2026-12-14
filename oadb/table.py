#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Column-store object tables, the layout used by most OA tables.

The serializer writes naturally aligned fields: a u64 always sits on an 8
byte boundary measured from the start of the top-level table, so headers
gain 4 bytes of padding or not depending on where they land.

Table header (at `start`):
  u32  4                version
  pad  to 8
  u64  data_start       relative to start
  u32  ?
  u32  ncols
  u64  col_ids[ncols]
  u64  col_offs[ncols]  relative to start, ~0 = column absent
  (nested tables follow with u64 col_sizes[ncols])

A column's data starts 4 bytes after its stored offset (COL_SKEW) and runs to
the next column's start. Verified against the real OA 22.50 library: with
the skew, array lengths equal the object count exactly. Column ids seen in
every table:
  1      u32 capacity
  2      u32 object count
  3, 4   u32 scalars (0, 0xffffffff)
  0x100  u32 scalar
  0x103  per-object class codes: u32 byte size, u32 1, u32 2, then
         u16[capacity]. Distinguishes subclasses stored in one table
         (e.g. physical vs derived layer).
  0x104  per-object index within its class (simple column)
  0x102  nested table of extension properties (not decoded yet)
Columns 0x2xx / 0x3xx are per-table attributes. Any column can itself be a
nested column table (see nested()).

Array columns start with u32 0xc8000000, then one of two encodings, and
only the schema (which we don't have) says which:
  packed (index/reference columns, read with array()):
    u32  element width (0 = empty, 1, 2, 4), then elements, padded to 4
  raw (value columns, read with raw()):
    elements of a fixed type right after the marker, e.g. int32 values
    (0xe/0x202), float (0xe/0x203), double (0xb/0x30a), u8 enums
    (layer material, 0x16/0x307/0x206)

Integer references in packed columns are generally value + 1, with 0 meaning
null / -1 (layer numbers, mask numbers, purpose values, row indices).
"""

import struct

ABSENT = 0xFFFFFFFFFFFFFFFF
COL_SKEW = 4
ARRAY_MARKER = 0xc8000000
TABLE_VERSION = 4

# column ids
COL_CAPACITY = 1
COL_COUNT = 2
COL_CLASS = 0x103
COL_INDEX = 0x104
COL_EXT = 0x102


def _align8(pos):
    return (pos + 7) & ~7


class ColumnTable:
    def __init__(self, buf, start=0, end=None):
        """buf: the whole top-level table (alignment is relative to it).
        start/end: the byte range of this table within buf."""
        self.buf = buf
        self.start = start
        self.end = len(buf) if end is None else end

        ver = struct.unpack_from('<I', buf, start)[0]
        if ver != TABLE_VERSION:
            raise ValueError('not a column table (version 0x%x at 0x%x)' % (ver, start))
        pos = _align8(start + 4)
        self.data_start, self.hdr_c, n = struct.unpack_from('<QII', buf, pos)
        pos = _align8(pos + 16)
        ids = struct.unpack_from('<%dQ' % n, buf, pos)
        offs = struct.unpack_from('<%dQ' % n, buf, pos + 8 * n)
        self.col_ids = ids

        present = sorted((start + o + COL_SKEW, i) for i, o in zip(ids, offs) if o != ABSENT)
        self.col_range = {}
        for k, (o, i) in enumerate(present):
            e = present[k + 1][0] if k + 1 < len(present) else self.end
            self.col_range[i] = (o, e)
        self.cols = {i: buf[o:e] for i, (o, e) in self.col_range.items()}

    def __contains__(self, cid):
        return cid in self.cols

    def scalar(self, cid):
        return struct.unpack_from('<I', self.cols[cid], 0)[0]

    @property
    def capacity(self):
        return self.scalar(COL_CAPACITY)

    @property
    def count(self):
        return self.scalar(COL_COUNT)

    def is_array(self, cid):
        d = self.cols.get(cid, b'')
        return len(d) >= 8 and struct.unpack_from('<I', d, 0)[0] == ARRAY_MARKER

    def is_nested(self, cid):
        d = self.cols.get(cid, b'')
        return len(d) >= 0x20 and struct.unpack_from('<I', d, 0)[0] == TABLE_VERSION

    def array(self, cid):
        """Decode a simple array column into a list of ints."""
        d = self.cols[cid]
        marker, width = struct.unpack_from('<II', d, 0)
        if marker != ARRAY_MARKER:
            raise ValueError('column 0x%x is not a simple array' % cid)
        if width == 0:          # empty column (all objects default)
            return []
        fmt = {1: 'B', 2: 'H', 4: 'I', 8: 'Q'}[width]
        n = (len(d) - 8) // width
        return list(struct.unpack_from('<%d%s' % (n, fmt), d, 8))

    def raw(self, cid, fmt, n=None):
        """Decode a raw typed array column (struct format char, e.g. 'i', 'f')."""
        d = self.cols[cid]
        if struct.unpack_from('<I', d, 0)[0] != ARRAY_MARKER:
            raise ValueError('column 0x%x is not an array' % cid)
        size = struct.calcsize('<' + fmt)
        if n is None:
            n = (len(d) - 4) // size
        return list(struct.unpack_from('<%d%s' % (n, fmt), d, 4))

    def nested(self, cid):
        """Parse a column as a nested ColumnTable."""
        o, e = self.col_range[cid]
        return ColumnTable(self.buf, o, e)

    def classes(self):
        """Per-object class codes (column 0x103)."""
        d = self.cols[COL_CLASS]
        n = (len(d) - 12) // 2
        return list(struct.unpack_from('<%dH' % n, d, 12))

    def describe(self, indent=''):
        """One line per column: id, size, kind, first values."""
        out = []
        for cid, (o, e) in sorted(self.col_range.items(), key=lambda x: x[1]):
            d = self.cols[cid]
            if self.is_array(cid) and struct.unpack_from('<I', d, 4)[0] in (0, 1, 2, 4):
                a = self.array(cid)
                out.append('%s%5x  @%06x %6d  array n=%d %s' % (indent, cid, o, len(d), len(a), a[:12]))
            elif self.is_nested(cid):
                out.append('%s%5x  @%06x %6d  nested' % (indent, cid, o, len(d)))
                try:
                    out.extend(self.nested(cid).describe(indent + '    '))
                except Exception as ex:
                    out.append('%s    ! %s' % (indent, ex))
            else:
                out.append('%s%5x  @%06x %6d  %s' % (indent, cid, o, len(d), d[:24].hex()))
        return out


# AppDef (extension property) storage, found in column 0x102 of object
# tables. Layout, at `start`:
#   column-table style header with ids/offs/sizes (see ColumnTable), whose
#   data_start points at a definition list:
#     u32 ndefs, then per definition:
#       u32 name ref (string offset - 0x18), u32 1, u32 0xc, u32 value type,
#       u32 3, then a default value: 1 u32, or 2 for strings (type 2)
#   Columns are then relative to the end of that list (no skew). The
#   column ids include one per AppDef: 0x8000000000000000 | name ref.
# AppDef columns use their own encodings:
#   0xc0000001  dense:  u32 n, u32 width, values for object rows 0..n-1
#   0xc0000000  sparse: u32 n, u32 ?, u32 0, u32 key width, keys (1-based
#               object rows, padded to 4), u32 value width, values
#   column 0x102 is 0xc0000000, u32 nbytes, then a bitmap of the rows that
#   have any sparse AppDef value.
# Value types seen: 0 int, 2 string (name ref, as in name columns),
# 4 and 6 unknown (Cadence private AppDefs; 6 looks like an index into
# column 0x201's data).

APPDEF_ID_FLAG = 0x8000000000000000
APPDEF_DENSE = 0xc0000001
APPDEF_SPARSE = 0xc0000000
_W = {1: 'B', 2: 'H', 4: 'I', 8: 'Q'}
APPDEF_DEFAULT_WORDS = {2: 2}


class AppDefTable:
    def __init__(self, buf, start, end):
        self.buf = buf
        ver = struct.unpack_from('<I', buf, start)[0]
        if ver != TABLE_VERSION:
            raise ValueError('not an AppDef table (version 0x%x at 0x%x)' % (ver, start))
        pos = _align8(start + 4)
        data_start, _, n = struct.unpack_from('<QII', buf, pos)
        pos = _align8(pos + 16)
        ids = struct.unpack_from('<%dQ' % n, buf, pos)
        offs = struct.unpack_from('<%dQ' % n, buf, pos + 8 * n)
        sizes = struct.unpack_from('<%dQ' % n, buf, pos + 16 * n)

        dpos = start + data_start + 4
        ndefs = struct.unpack_from('<I', buf, dpos)[0]
        dpos += 4
        # {name ref: (value type, default)}
        self.defs = {}
        for _ in range(ndefs):
            ref, _, _, typ, _ = struct.unpack_from('<5I', buf, dpos)
            dpos += 20
            ndef = APPDEF_DEFAULT_WORDS.get(typ, 1)
            default = struct.unpack_from('<%dI' % ndef, buf, dpos)
            dpos += 4 * ndef
            self.defs[ref] = (typ, default)
        # Columns start right after the definitions, except that older
        # databases (OA 22.43) keep one more default word: find the skew from
        # the first AppDef column's encoding marker.
        base = dpos
        for i, o in zip(ids, offs):
            if o != ABSENT and i & APPDEF_ID_FLAG:
                for skew in (0, 4):
                    m = struct.unpack_from('<I', buf, base + skew + o)[0]
                    if m in (APPDEF_DENSE, APPDEF_SPARSE):
                        base += skew
                        break
                break

        self.cols = {}
        for i, o, z in zip(ids, offs, sizes):
            if o != ABSENT and i not in (0x200,):
                self.cols[i] = buf[base + o:base + o + z]

    def values(self, name_ref):
        """{object row (0-based): raw value} for one AppDef."""
        d = self.cols[APPDEF_ID_FLAG | name_ref]
        marker = struct.unpack_from('<I', d, 0)[0]
        if marker == APPDEF_DENSE:
            n, w = struct.unpack_from('<II', d, 4)
            return dict(enumerate(struct.unpack_from('<%d%s' % (n, _W[w]), d, 12)))
        if marker == APPDEF_SPARSE:
            n, _, _, kw = struct.unpack_from('<4I', d, 4)
            keys = struct.unpack_from('<%d%s' % (n, _W[kw]), d, 20)
            p = 20 + ((n * kw + 3) & ~3)
            vw = struct.unpack_from('<I', d, p)[0]
            vals = struct.unpack_from('<%d%s' % (n, _W[vw]), d, p + 4)
            return {k - 1: v for k, v in zip(keys, vals)}
        raise ValueError('unknown AppDef column encoding 0x%x' % marker)


# Variable-length array columns. Seen as the constraint parameter lists
# (0x13 / 0x101 / 0x203, header 0xc0000001) and in value sub-tables such as
# IntRangeArray (0xe / 0x213 / 0x300, header 0xc8000000):
#   u32 0xc0000001, u32 number of non-empty rows, u32 offset width,
#     (or u32 0xc8000000, u32 offset width)
#   offsets[nrows] (1-based byte offset into the pool, 0 = empty), pad to 4
#   u32 length width, lengths[nrows] (byte length + 1, 0 = empty), pad to 4
#   u32 pool capacity, u32 pool bytes used, u32 ?, then 2 zero words
#   (3 when offsets are 4 bytes wide)
#   pool
def pool_start(col, pos):
    """Where a variable-length array column's pool starts, given the
    position after its offsets and lengths: u32 capacity, u32 bytes used,
    then three zero words, and one more for each doubling of the capacity
    past 64K (offsets into the pool are 1-based)."""
    cap = struct.unpack_from('<I', col, pos)[0]
    return pos + 20 + 4 * max(0, cap.bit_length() - 17)


def var_arrays(col, nrows, elem='I'):
    """Decode a variable-length array column into one tuple per row.

    elem is a struct format for one element; with more than one field
    (e.g. '3i') each element comes back as a tuple."""
    marker = struct.unpack_from('<I', col, 0)[0]
    if marker == APPDEF_DENSE:          # u32 marker, u32 non-empty rows, u32 width
        ow = struct.unpack_from('<I', col, 8)[0]
        pos = 12
    elif marker == ARRAY_MARKER:        # u32 marker, u32 width
        ow = struct.unpack_from('<I', col, 4)[0]
        pos = 8
    else:
        raise ValueError('not a variable-length array column (0x%x)' % marker)
    offs = struct.unpack_from('<%d%s' % (nrows, _W[ow]), col, pos)
    pos = (pos + nrows * ow + 3) & ~3
    lw = struct.unpack_from('<I', col, pos)[0]
    pos += 4
    lens = struct.unpack_from('<%d%s' % (nrows, _W[lw]), col, pos)
    pos = (pos + nrows * lw + 3) & ~3
    pool = pool_start(col, pos)
    size = struct.calcsize('<' + elem)
    nfields = len(struct.unpack('<' + elem, bytes(size)))
    out = []
    for o, l in zip(offs, lens):
        if not o or not l:
            out.append(())
            continue
        n = (l - 1) // size
        flat = struct.unpack_from('<' + elem * n, col, pool + o - 1)
        if nfields > 1:
            flat = tuple(flat[k:k + nfields] for k in range(0, len(flat), nfields))
        out.append(flat)
    return out


class SizedTable:
    """Nested table with a sizes array whose first column sits at
    data_start (column 0x100, a u32) and whose other columns are relative to
    the end of it, e.g. 0x13 / 0x101."""
    def __init__(self, buf, start, end):
        ver = struct.unpack_from('<I', buf, start)[0]
        if ver != TABLE_VERSION:
            raise ValueError('not a sized table (version 0x%x at 0x%x)' % (ver, start))
        pos = _align8(start + 4)
        data_start, _, n = struct.unpack_from('<QII', buf, pos)
        pos = _align8(pos + 16)
        ids = struct.unpack_from('<%dQ' % n, buf, pos)
        offs = struct.unpack_from('<%dQ' % n, buf, pos + 8 * n)
        sizes = struct.unpack_from('<%dQ' % n, buf, pos + 16 * n)
        first = dict(zip(ids, sizes)).get(0x100, 4)
        base = start + data_start + 4 + first
        self.cols = {i: buf[base + o:base + o + z]
                     for i, o, z in zip(ids, offs, sizes) if o != ABSENT and i != 0x100}
