"""Inspect an OpenAccess tech.db or data.dm.

  python3 -m oadb pdk/tech.db                 table directory + version info
  python3 -m oadb pdk/tech.db -t 0x10e        hex dump of one table
  python3 -m oadb pdk/tech.db -s              list string table
  python3 -m oadb pdk/tech.db -x out/         write every table to out/<id>.bin
  python3 -m oadb pdk/tech.db -l              list layers
  python3 -m oadb pdk/tech.db -p              list purposes
  python3 -m oadb pdk/tech.db -v              list via definitions
  python3 -m oadb pdk/tech.db -c [GROUP]      list constraints (optionally one group)
  python3 -m oadb lib/cell/data.dm            list properties
  python3 -m oadb lib/cell/data.dm --cdf      print the CDF (cdfData) as SKILL text
  python3 -m oadb lib/cell/layout/layout.oa   list shapes (database units)
"""

import argparse
import os

from .tech import TechDB


def hexdump(data, base=0, limit=None):
    if limit is not None:
        data = data[:limit]
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]
        hx = ' '.join('%02x' % b for b in chunk)
        asc = ''.join(chr(b) if 0x20 <= b < 0x7f else '.' for b in chunk)
        print('%08x  %-47s  %s' % (base + i, hx, asc))


def dm_main(a):
    from .dm import DMData
    dm = DMData(a.file)
    if a.cdf:
        text = dm.cdf()
        if text is None:
            raise SystemExit('%s: no cdfData property' % a.file)
        print(text)
        return

    def show(props, indent=''):
        for p in props:
            if p.type == 'AppProp':
                v = '<%s, %d bytes>' % (p.value.app_type, len(p.value.data))
                if p.value.app_type == 'ILList' and len(p.value.data) <= 200:
                    v += ' ' + p.value.text
            elif p.type == 'HierProp':
                v = ''
            else:
                v = repr(p.value)
            print('%s%-24s %-10s %s' % (indent, p.name, p.type, v))
            show(p.children, indent + '    ')
    show(dm.props())


def layout_main(a):
    from .layout import LayoutData, Rect, Text, Polygon, Path
    db = LayoutData(a.file)
    for s in db.shapes():
        lp = '%d %d' % (s.layer, s.purpose)
        if isinstance(s, Rect):
            print('Rect', lp, *s.box)
        elif isinstance(s, Text):
            print('Text', lp, *s.origin, repr(s.text))
        elif isinstance(s, Polygon):
            print('Polygon', lp, ' '.join('%d,%d' % p for p in s.points))
        elif isinstance(s, Path):
            print('Path', lp, 'width=%d' % s.width, s.style, ' '.join('%d,%d' % p for p in s.points))
    n = db.instances()
    if n:
        print('(%d instances, not decoded)' % n)


def main():
    ap = argparse.ArgumentParser(description='OpenAccess tech.db inspector')
    ap.add_argument('file')
    ap.add_argument('-t', '--table', help='hex dump table with this id (e.g. 0x10e)')
    ap.add_argument('-n', '--limit', type=lambda s: int(s, 0), default=0x400,
                    help='bytes to dump (default 0x400, 0 for all)')
    ap.add_argument('-s', '--strings', action='store_true', help='list string table')
    ap.add_argument('-x', '--extract', metavar='DIR', help='write each table to DIR')
    ap.add_argument('-l', '--layers', action='store_true', help='list layers')
    ap.add_argument('-p', '--purposes', action='store_true', help='list purposes')
    ap.add_argument('-v', '--vias', action='store_true', help='list via definitions')
    ap.add_argument('-c', '--constraints', nargs='?', const='', metavar='GROUP',
                    help='list constraints by group (optionally only GROUP)')
    ap.add_argument('--cdf', action='store_true', help='data.dm: print the CDF text')
    a = ap.parse_args()

    if os.path.basename(a.file) == 'data.dm':
        return dm_main(a)
    if a.file.endswith('.oa') and not (a.table or a.strings or a.extract):
        return layout_main(a)
    db = TechDB(a.file)

    if a.layers:
        layers = db.layers()
        byn = {l.number: l.name for l in layers}
        for l in layers:
            if l.derived:
                d = l.derived
                n1 = byn.get(d.layer1, '#%s' % d.layer1)
                n2 = byn.get(d.layer2, '#%s' % d.layer2)
                extra = '= %s(%s, %s)' % (d.op, n1, n2)
                if d.params:
                    extra += ' ' + ' '.join('%s=%s' % (k, v) for k, (_, v) in d.params)
            else:
                extra = '%s%s' % (l.material, '' if l.mask is None else ' mask=%d' % l.mask)
                if l.abbrev and l.abbrev != l.name:
                    extra += ' abbrev=%s' % l.abbrev
            for k, v in sorted(l.props.items()):
                if k.isprintable() and k.isascii():
                    extra += ' %s=%s' % (k, v)
            print('%-6d %-8s %-24s %s' % (l.number, l.kind, l.name, extra))
    elif a.constraints is not None:
        byn = {l.number: l.name for l in db.layers()}
        cons = db.constraints()
        groups = db.constraint_groups()

        def val(v):
            t, x = v
            if isinstance(x, tuple) and x and x[0] == 'raw':
                return '<%s>' % t
            return str(x)
        for g in groups:
            if a.constraints and g.name != a.constraints:
                continue
            print('%s:' % g.name)
            for k, i in g.members:
                if k == 'g':
                    print('    (group %s)' % groups[i].name)
                    continue
                c = cons[i]
                lay = '?' if c.layers is None else ','.join(byn.get(x, str(x)) for x in c.layers)
                ps = ' '.join('%s=%s' % (n, val(v)) for n, v in c.params)
                print('    %-24s %-16s %s%s' % (c.name, lay, val(c.value), ' ' + ps if ps else ''))
    elif a.vias:
        byn = {l.number: l.name for l in db.layers()}
        for v in db.viadefs():
            head = '%-20s %-6s %s -> %s' % (v.name, v.kind, byn.get(v.layer1), byn.get(v.layer2))
            if v.params:
                p = v.params
                print('%s cut=%s %dx%d %dx%d spacing=%s enc1=%s enc2=%s off1=%s off2=%s origin=%s'
                      % (head, byn.get(p.cut_layer, p.cut_layer), p.cut_width, p.cut_height,
                         p.rows, p.cols, p.cut_spacing, p.layer1_enc, p.layer2_enc,
                         p.layer1_offset, p.layer2_offset, p.origin_offset))
            else:
                print('%s master=%s (unresolved name indices)' % (head, v.master))
    elif a.purposes:
        for p in db.purposes():
            print('%-6d %-8s %s' % (p.number, 'builtin' if p.builtin else '', p.name))
    elif a.table:
        t = db.table(int(a.table, 0))
        print(t)
        hexdump(t.data, t.offset, a.limit or None)
    elif a.strings:
        for off, s in sorted(db.strings.items()):
            print('0x%06x  %s' % (off, s))
    elif a.extract:
        os.makedirs(a.extract, exist_ok=True)
        for t in db.tables:
            if t.present:
                with open(os.path.join(a.extract, '%02d_%x.bin' % (t.index, t.id)), 'wb') as f:
                    f.write(t.data)
        print('wrote %d tables to %s' % (sum(t.present for t in db.tables), a.extract))
    else:
        print('%s: %d bytes, %d tables' % (a.file, len(db.data), len(db.tables)))
        for s in db.version_strings():
            print('  version: %s' % s)
        print('  strings: %d' % len(db.strings))
        print()
        print('  #  id                  offset      size')
        for t in db.tables:
            off = '    absent' if not t.present else '0x%08x' % t.offset
            print('%3d  0x%-16x  %s  0x%x' % (t.index, t.id, off, t.size))


if __name__ == '__main__':
    main()
