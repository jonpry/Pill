"""OpenAccess layout cellview (layout.oa) reader: shapes.

Layout of the tables (decoded from OA 22.60 files, checked against the OA API):

  0x10c  layer-purpose headers, one row per layer-purpose pair in the cell:
           0x300  layer number + 1
           0x301  purpose number + 21   (drawing -1 -> 20)
  0x10e  shapes, one row per shape (rows = column 0x2):
           0x103  class code; low 5 bits are the OA shape type: 5 path,
                  7 polygon, 8 rect, 9 text, 0x10 and up text displays
                  (higher bits are flags); 0x8000 marks a free row (columns
                  0x3/0x4 hold the free count and the free list head)
           0x302  layer-purpose header (1-based row of 0x10c)
           0x304  bounding box: marker, then l b r t (int32 database units)
           0x104  for text: 1-based row of the nested text table 0x30e
           0x30e  nested text table:
                    0x302  string reference (into 0x13e)
                    0x304  origin: marker, then x y (int32 database units)
                    0x305  alignment, 0x306 font, 0x307 orientation (u8)
           0x30c  nested polygon table: 0x300 points (see below)
           0x30b  nested path table: 0x300 width (low bit: truncate style),
                  0x301/0x302 begin/end extension + 1, 0x304 points
  0x105  instances (origins in raw column 0x301; masters not decoded yet)
  0x13e  strings: name at offset ref + 0x13 (NUL terminated)

Point lists (polygons, paths) are variable-length byte arrays (offsets,
lengths, pool) of packed values. A value is 1-4 bytes, little endian. In its first byte, bits
1-2 are the size in bytes - 1, bit 0 multiplies the value by 100, bit 4 is
the sign; the magnitude is the word shifted right by 5. The
first point is absolute (x then y); each further value moves one coordinate,
alternating between x and y. The row's "length" is 4 * points + 2 when the
first move is along x, + 4 when along y. A polygon's closing edge is implied.
For shapes, column 0x104 gives the row in the nested table (1-based).
"""

import re
import struct
from collections import namedtuple

from .db import OADatabase
from .table import ColumnTable, pool_start

LPP_TABLE = 0x10c
SHAPE_TABLE = 0x10e
STRING_TABLE = 0x13e
NAME_TABLE = 0xa         # the name index: name ids -> string refs
TERM_COLUMNS = frozenset([0x300, 0x301, 0x302, 0x303, 0x305, 0x306, 0x307, 0x308, 0x309, 0x310])
FIG_SHAPE = 0x1b         # a pin figure that is a shape (row of the shape table)
PIN_COLUMNS = frozenset([0x300, 0x301, 0x302, 0x303, 0x305])

PATH, POLYGON, RECT, TEXT = 5, 7, 8, 9
FREE = 0x8000           # class of a row freed by deleting its shape
TEXT_DISPLAY = 0x10     # class codes from here on: text displays
INST_TABLE = 0x105
ORIENTS = ('R0', 'R90', 'R180', 'R270', 'MY', 'MYR90', 'MX', 'MXR90')   # oaOrient
PARAM_TABLE = 0x10f      # a supermaster's PCell parameters (classes 0x30 + oaParamType)
# value column (nested table) of each parameter type: int, string, app,
# double, boolean (packed bits); others not seen
PARAM_VALUES = {0: 0x304, 2: 0x305, 3: 0x30a, 4: 0x307, 5: 0x308}

Inst = namedtuple('Inst', 'lib cell view x y orient params overrides array')
Rect = namedtuple('Rect', 'layer purpose box')               # box: (l, b, r, t) in DBU
Text = namedtuple('Text', 'layer purpose text origin box')    # origin: (x, y) in DBU
Polygon = namedtuple('Polygon', 'layer purpose points')       # [(x, y)] in DBU
Path = namedtuple('Path', 'layer purpose width points style begin_ext end_ext')

def _values(b, count):
    """count packed values from b. In a value's first byte, bit 0 scales it by
    100, bits 1-2 are its size in bytes - 1, bit 4 is the sign; the magnitude
    is the little-endian word shifted right by 5."""
    out, i = [], 0
    while len(out) < count:
        if i >= len(b):
            raise NotImplementedError('point list ends after %d of %d values' % (len(out), count))
        n = ((b[i] >> 1) & 3) + 1
        v = int.from_bytes(b[i:i + n], 'little') >> 5
        if b[i] & 1:
            v *= 100
        out.append(-v if b[i] & 0x10 else v)
        i += n
    return out


def _point_lists(col, nrows):
    """Decode a packed point-list column into one [(x, y)] per row."""
    marker, ow = struct.unpack_from('<II', col, 0)
    W = {1: 'B', 2: 'H', 4: 'I'}
    offs = struct.unpack_from('<%d%s' % (nrows, W[ow]), col, 8)
    pos = (8 + nrows * ow + 3) & ~3
    lw = struct.unpack_from('<I', col, pos)[0]
    lens = struct.unpack_from('<%d%s' % (nrows, W[lw]), col, pos + 4)
    pos = (pos + 4 + nrows * lw + 3) & ~3
    used = struct.unpack_from('<I', col, pos + 4)[0]
    pool = col[pool_start(col, pos) - 1:]   # offsets are 1-based
    order = sorted(range(nrows), key=lambda k: offs[k])
    ends = {}
    for a, b in zip(order, order[1:] + [None]):
        ends[a] = offs[b] if b is not None else used + 1
    out = []
    for k in range(nrows):
        n, first = divmod(lens[k], 4)
        if first not in (2, 0) or not n:
            #unused rows (deleted shapes) have other values; only rows that
            #a shape refers to must decode
            out.append(NotImplementedError('point list kind %d not decoded' % lens[k]))
            continue
        if first == 0:                      # first move along y: 4 * points + 4
            n -= 1
        try:
            vals = _values(pool[offs[k]:ends[k]], n + 1)
        except NotImplementedError as e:
            out.append(e)
            continue
        x, y = vals[0], vals[1]
        pts = [(x, y)]
        along_x = first == 2
        for v in vals[2:]:
            if along_x:
                x += v
            else:
                y += v
            pts.append((x, y))
            along_x = not along_x
        if len(pts) != n:
            pts = NotImplementedError('point list of %d points decoded as %d' % (n, len(pts)))
        out.append(pts)
    return out


def _fig_refs(col, nrows):
    """A pin's figures (column 0x302): u32 marker, u32 ref count, u32 ?,
    then fields, each u32 width + values padded to 4 bytes: per row a
    1-based start and length + 1, per ref its row and its kind."""
    def field(pos, n):
        w = struct.unpack_from('<I', col, pos)[0]
        pos += 4
        if w == 0 or n == 0:
            return [], pos
        v = struct.unpack_from('<%d%s' % (n, {1: 'B', 2: 'H', 4: 'I'}[w]), col, pos)
        return list(v), (pos + n * w + 3) & ~3
    nrefs = struct.unpack_from('<I', col, 4)[0]
    starts, pos = field(12, nrows)
    lens, pos = field(pos, nrows)
    rows, pos = field(pos, nrefs)
    kinds, pos = field(pos, nrefs)
    out = []
    for k in range(nrows):
        a, n = (starts[k], lens[k] - 1) if k < len(starts) and k < len(lens) else (0, 0)
        out.append([(rows[i], kinds[i]) for i in range(a - 1, a - 1 + n)] if a and n > 0 else [])
    return out


def _get(rows, k):
    r = rows[k]
    if isinstance(r, Exception):
        raise r
    return r


class LayoutData(OADatabase):
    def string(self, ref):
        d = self.table(STRING_TABLE).data
        o = ref + 0x13
        return d[o:d.index(b'\0', o)].decode('latin-1')

    def pcell_skill(self):
        """The SKILL text stored with a SKILL PCell's layout (the let() that
        defines pcGenCell), or None. It is kept as a length-prefixed blob:
        u32 length + a few bytes (5, 7, ... seen), u32 length, text."""
        m = re.search(rb'procedure\(\s*pcGenCell', self.data)
        if m is None:
            return None
        i = m.start()
        for p in range(i, max(i - 4096, 8), -1):
            a, n = struct.unpack_from('<II', self.data, p - 8)
            if n < a <= n + 16 and p + n > i and n < 1 << 24:
                return self.data[p:p + n].decode('latin-1')
        return None

    def pcell_params(self):
        """A PCell supermaster's parameters (its defaults), {name: value}:
        int, float (double), str, or bool. {} when none are stored (most
        libraries keep them in the CDF instead)."""
        return self._params(lambda cls, owner: cls & 0xf0 == 0x30)

    def _params(self, select):
        """{name: value} of the parameter rows (table 0x10f) for which
        select(class, owner) holds. The class's low nibble is the
        oaParamType; 0x30 marks the design's own parameters, 0x10/0x50 those
        of an instance master header (owner: its 1-based row; 0x40 = set on
        the instance rather than the default)."""
        t = self._param_table()
        if t is None:
            return {}
        n = t.count
        cls = t.classes()[:n]
        owner = t.array(0x301)[:n] if 0x301 in t.cols else [0] * n
        rows = [i for i in range(n) if not cls[i] & 0x8000 and select(cls[i], owner[i])]
        if not rows:
            return {}
        idx, names = t.array(0x104), t.array(0x300)
        cols = {}

        def values(kind):
            if kind not in cols:
                nt = t.nested(PARAM_VALUES[kind])
                if kind == 4:
                    cols[kind] = nt.raw(0x300, 'd')
                elif kind == 5:         # u32 word count, then bit k-1 of the words
                    words = nt.raw(0x300, 'I')
                    words = words[1:1 + words[0]]
                    cols[kind] = lambda k: bool(words[(k - 1) // 32] >> ((k - 1) % 32) & 1)
                elif kind == 0:         # raw int32 values
                    cols[kind] = nt.raw(0x300, 'i')
                else:                   # string refs (and app values) as a simple array
                    cols[kind] = nt.array(0x300)
            return cols[kind]

        out = {}
        for i in rows:
            kind, k = cls[i] & 0xf, idx[i]
            if kind not in PARAM_VALUES:
                raise NotImplementedError('PCell parameter type %d' % kind)
            v = values(kind)
            if kind == 5:
                out[self.string(names[i])] = v(k)
            elif kind == 2:
                out[self.string(names[i])] = self.string(v[k - 1])
            else:
                out[self.string(names[i])] = v[k - 1]
        return out

    def _param_table(self):
        """The PCell parameter table. Its id varies between files (0x10f,
        0x111, ...): found by its columns (names, owners, per-type value
        tables) and parameter classes."""
        if hasattr(self, '_ptab'):
            return self._ptab
        self._ptab = None
        ids = [PARAM_TABLE] + [t.id for t in self.tables if t.id != PARAM_TABLE]
        for tid in ids:
            t = self.by_id.get(tid)
            if t is None or not t.present:
                continue
            try:
                c = ColumnTable(t.data)
            except Exception:
                continue
            if not {0x104, 0x300, 0x301} <= set(c.cols):
                continue
            if not any(k in c.cols and c.is_nested(k) for k in PARAM_VALUES.values()):
                continue
            kinds = {k & 0xf for k in c.classes()[:c.count]
                     if not k & 0x8000 and k & 0xf0 in (0x10, 0x30, 0x50)}
            #every parameter row's type has its value table
            if kinds and all(PARAM_VALUES.get(k) in c.cols and c.is_nested(PARAM_VALUES[k]) for k in kinds):
                self._ptab = c
                break
        return self._ptab

    def _master_headers(self):
        """The instance master header table: rows naming a master
        ("lib.cell.view", column 0x403) and PCell submaster rows pointing at
        their supermaster's row (0x404, 1-based). Found by its columns."""
        for t in self.tables:
            if not t.present or t.id == INST_TABLE:
                continue
            try:
                c = ColumnTable(t.data)
            except Exception:
                continue
            if 0x403 in c.cols and 0x404 in c.cols and 0x407 in c.cols:
                return c
        return None

    def insts(self):
        """Instances: [Inst(lib, cell, view, x, y, orient, params, overrides)],
        origin in database units, orient an OA orientation name, params the
        master's full parameter set ({} for a plain master), overrides the
        ones set on the instance, array (rows, cols, dx, dy in DBU) for an
        array instance, else None."""
        t = self.by_id.get(INST_TABLE)
        if t is None or not t.present:
            return []
        t = ColumnTable(t.data)
        n = t.count
        cls = t.classes()[2:2 + n]      # (this table's class column has a 2-entry prefix)
        hdr = t.array(0x300)[:n]
        xy = t.raw(0x301, 'i')
        h = self._master_headers()
        names, supers = h.array(0x403), h.array(0x404)
        #array instances: nested table 0x40c (rows+1, cols+1, x and y pitch
        #in DBU), indexed 1-based by the instance's column 0x104
        arrays = None
        if 0x40c in t.cols and t.is_nested(0x40c):
            a = t.nested(0x40c)
            arrays = (a.array(0x302), a.array(0x303), a.raw(0x300, 'i'), a.raw(0x301, 'i'))
            aidx = t.array(0x104)
        out = []
        for i in range(n):
            if cls[i] & 0x8000:
                continue
            row = hdr[i] - 1
            ref = names[row] or names[supers[row] - 1]
            lib, cell, view = self.string(ref).split('.')
            params = self._params(lambda c, o, row=row: c & 0xb0 == 0x10 and o == row + 1)
            overrides = self._params(lambda c, o, row=row: c & 0xf0 == 0x50 and o == row + 1)
            array = None
            if arrays and aidx[i]:
                k = aidx[i] - 1
                array = (arrays[0][k] - 1, arrays[1][k] - 1, arrays[2][k], arrays[3][k])
            out.append(Inst(lib, cell, view, xy[2 * i], xy[2 * i + 1],
                            ORIENTS[(cls[i] >> 4) & 7], params, overrides, array))
        return out

    def lpps(self):
        """[(layer number, purpose number)] in header order."""
        t = ColumnTable(self.table(LPP_TABLE).data)
        n = t.count
        return [(l - 1, p - 21) for l, p in zip(t.array(0x300)[:n], t.array(0x301)[:n])]

    def instances(self):
        """Number of instances (table 0x105). Their masters and placement
        are not decoded yet."""
        t = self.by_id.get(INST_TABLE)
        if t is None or not t.present:
            return 0
        return ColumnTable(t.data).count

    def shapes(self):
        """Rects, Texts, Polygons and Paths in database order. Other shape
        kinds raise, naming the class code, until they are decoded."""
        st = self.by_id.get(SHAPE_TABLE)
        if st is None or not st.present:
            return []
        t = ColumnTable(self.table(SHAPE_TABLE).data)
        n = t.count
        lpps = self.lpps()
        cls = t.classes()[:n]
        lpp = t.array(0x302)[:n]
        if any((c & 0x1f) < TEXT_DISPLAY for c in cls if c != FREE):
            boxes = t.raw(0x304, 'i', 4 * n)
            boxes = [tuple(boxes[4 * i:4 * i + 4]) for i in range(n)]
        texts = polys = paths = None
        row = t.array(0x104)[:n] if 0x104 in t.cols else None
        out = []
        self._shape_rows = {}      # 1-based shape row -> its shape
        for i in range(n):
            if cls[i] == FREE:      # deleted shape: the row is on the free list
                continue
            kind = cls[i] & 0x1f
            if kind >= TEXT_DISPLAY:    # attribute/property displays: annotation, not geometry
                continue
            if out:
                self._shape_rows[prev] = out[-1]
            prev = i + 1
            layer, purpose = lpps[lpp[i] - 1]
            if kind == RECT:
                out.append(Rect(layer, purpose, boxes[i]))
            elif kind == TEXT:
                if texts is None:
                    tt = t.nested(0x30e)
                    m = tt.count
                    refs = tt.array(0x302)[:m]
                    xy = tt.raw(0x304, 'i', 2 * m)
                    texts = [(self.string(refs[k]), tuple(xy[2 * k:2 * k + 2])) for k in range(m)]
                s, origin = texts[row[i] - 1]
                out.append(Text(layer, purpose, s, origin, boxes[i]))
            elif kind == POLYGON:
                if polys is None:
                    pt = t.nested(0x30c)
                    polys = _point_lists(pt.cols[0x300], pt.count)
                out.append(Polygon(layer, purpose, _get(polys, row[i] - 1)))
            elif kind == PATH:
                if paths is None:
                    pt = t.nested(0x30b)
                    m = pt.count
                    widths = pt.array(0x300)[:m]
                    bext, eext = pt.array(0x301)[:m], pt.array(0x302)[:m]
                    pts = _point_lists(pt.cols[0x304], m)
                    paths = []
                    for k in range(m):
                        if not widths[k] & 1:
                            paths.append(NotImplementedError('path style (width word 0x%x)' % widths[k]))
                        elif isinstance(pts[k], Exception):
                            paths.append(pts[k])
                        else:
                            paths.append((widths[k] - 1, pts[k], 'truncate', bext[k] - 1, eext[k] - 1))
                w, pts, style, be, ee = _get(paths, row[i] - 1)
                out.append(Path(layer, purpose, w, pts, style, be, ee))
            else:
                raise NotImplementedError('shape class 0x%x (row %d) not decoded' % (cls[i], i))
        if out:
            self._shape_rows[prev] = out[-1]
        return out

    def names(self):
        """The design's name index (table 0xa: a directory of sections
        (u32 ?, u32 count, ids, offsets, sizes), section 2 the number of
        names, section 0x101 their string refs, stored doubled). A name id 2k+1 (a term's, say) is entry k."""
        if hasattr(self, '_names'):
            return self._names
        self._names = []
        t = self.by_id.get(NAME_TABLE)
        if t is None or not t.present:
            return self._names
        b = t.data
        n = struct.unpack_from('<I', b, 0x14)[0]
        q = struct.unpack_from('<%dQ' % (2 * n), b, 0x18)
        sec = dict(zip(q[:n], q[n:]))
        if 2 not in sec or 0x101 not in sec:
            return self._names
        # section data at offset + 4: section 2 the count, 0x101 an array
        count = struct.unpack_from('<I', b, sec[2] + 4)[0]
        marker, w = struct.unpack_from('<II', b, sec[0x101] + 4)
        if marker != 0xc8000000 or w not in (1, 2, 4):
            return self._names
        vals = struct.unpack_from('<%d%s' % (count, {1: 'B', 2: 'H', 4: 'I'}[w]), b, sec[0x101] + 12)
        self._names = [self.string(v >> 1) for v in vals]
        return self._names

    def name(self, nid):
        if nid & 1:
            return self.names()[nid >> 1]
        return 'P__%d' % ((nid - 2) >> 1)      # an unnamed pin's generated name

    def _column_tables(self, cols):
        out = []
        for t in self.tables:
            if not t.present or not 0x100 <= t.id < 0x200:
                continue
            try:
                c = ColumnTable(t.data)
            except Exception:
                continue
            if frozenset(k for k in c.cols if 0x300 <= k < 0x400) == cols:
                out.append(c)
        return out

    def terms(self):
        """[(term name, [pin shapes, one list per pin])] in database order;
        a term's pins in their chain order (as OpenAccess iterates them)."""
        terms = self._column_tables(TERM_COLUMNS)
        pins = [c for c in self._column_tables(PIN_COLUMNS)
                if not any(c.is_nested(k) for k in c.cols)]
        if not terms or not pins:
            return []
        tt, pt = terms[0], pins[0]
        if not hasattr(self, '_shape_rows'):
            self.shapes()
        nt, npn = tt.count, pt.count
        tname, first = tt.array(0x300)[:nt], tt.array(0x303)[:nt]
        first += [0] * (nt - len(first))
        pfigs, pnext = _fig_refs(pt.cols[0x302], npn), pt.array(0x303)[:npn]
        out = []
        for k in range(nt):
            pl, p, seen = [], first[k], set()
            while p and p not in seen:
                seen.add(p)
                pl.append([self._shape_rows[r] for r, kind in pfigs[p - 1]
                           if kind == FIG_SHAPE and r in self._shape_rows])
                p = pnext[p - 1] if p <= len(pnext) else 0     # an empty column: all 0
            out.append((self.name(tname[k]), pl))
        return out
