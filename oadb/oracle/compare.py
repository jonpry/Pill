"""Compare oadb's decoding of a tech.db against an OA API dump (see run.sh).

  python3 -m oadb.oracle.compare pdk/tech.db oracle_out/

  python3 -m oadb.oracle.compare --dm cell/data.dm dm_dump.txt   (run_dm.sh)

Exits non-zero on any mismatch.
"""

import sys

from ..tech import TechDB


def _split(s):
    """Split one level of a Tcl list (braces and backslashes; enough for
    what dump.tcl writes)."""
    out, i, n = [], 0, len(s)
    while i < n:
        while i < n and s[i].isspace():
            i += 1
        if i >= n:
            break
        if s[i] == '{':
            depth, j = 1, i + 1
            while j < n and depth:
                if s[j] == '\\':
                    j += 1
                elif s[j] == '{':
                    depth += 1
                elif s[j] == '}':
                    depth -= 1
                j += 1
            out.append(s[i + 1:j - 1])
            i = j
        else:
            j, word = i, []
            while j < n and not s[j].isspace():
                if s[j] == '\\' and j + 1 < n:
                    j += 1
                word.append(s[j])
                j += 1
            out.append(''.join(word))
            i = j
    return out


def tcl_lines(path):
    return [_split(l) for l in open(path) if l.strip()]


def oa_value(s):
    """'PurposeValue:-1' -> -1 (the same form oadb returns, before naming)"""
    kind, _, v = s.partition(':')
    try:
        return int(v)
    except ValueError:
        return v


def _int(x):
    return None if x == '-' else int(x)


def _rng(s):
    t, lo, hi = _split(s)
    return (t, _int(lo), _int(hi))


def _rngs(s):
    return [_rng(x) for x in _split(s)]


def _duals(s):
    return [tuple(int(y) for y in _split(x)) for x in _split(s)]


def norm_oa(rtype, payload, pnum):
    """Turn dump.tcl's text for a value into oadb's Python form."""
    p = payload
    if rtype in ('IntValue', 'BooleanValue', 'LayerValue'):
        return int(p)
    if rtype == 'FltValue':
        return round(float(p), 5)
    if rtype == 'DualIntValue':
        return tuple(int(x) for x in _split(p))
    if rtype == 'StringValue':
        return p
    if rtype == 'PurposeValue':
        return int(p)
    if rtype == 'IntRangeValue':
        return _rng(p)
    if rtype == 'IntRangeArrayValue':
        return _rngs(p)
    if rtype == 'LayerArrayValue':
        return [int(x) for x in _split(p)]
    if rtype == 'ViaDefArrayValue':
        return _split(p)
    if rtype == 'ValueArrayValue':
        return [(_split(x)[0], norm_oa(_split(x)[0], (_split(x) + [''])[1], pnum)) for x in _split(p)]
    if rtype in ('Int1DTblValue', 'IntDualIntArrayTblValue', 'IntRangeArray1DTblValue'):
        name, dflt, items = _split(p)
        conv = {'Int1DTblValue': int, 'IntDualIntArrayTblValue': _duals,
                'IntRangeArray1DTblValue': _rngs}[rtype]
        return {'name': name, 'default': conv(dflt),
                'items': [(int(_split(i)[0]), conv(_split(i)[1])) for i in _split(items)]}
    if rtype in ('Int2DTblValue', 'IntRangeArray2DTblValue'):
        names, dflt, rows, cols, vals = _split(p)
        conv = int if rtype == 'Int2DTblValue' else _rngs
        return {'names': tuple(_split(names)), 'default': conv(dflt),
                'rows': [int(x) for x in _split(rows)], 'cols': [int(x) for x in _split(cols)],
                'values': [[conv(c) for c in _split(r)] for r in _split(vals)]}
    return None


def norm_mine(rtype, v, pnum):
    if rtype == 'FltValue':
        return round(v, 5)
    if rtype == 'PurposeValue':
        return pnum.get(v, v)
    if rtype == 'ValueArrayValue':
        return [(t, norm_mine(t, x, pnum)) for t, x in v]
    return v


def compare_value(real, mine, pnum):
    """real: [type, payload] from dump.tcl; mine: (type, value) from oadb.
    Returns True/False, or None if this type isn't handled."""
    rtype, payload = real[0], real[1] if len(real) > 1 else ''
    mtype, v = mine
    if rtype != mtype:
        return False
    if isinstance(v, tuple) and v and v[0] == 'raw':
        return None
    want = norm_oa(rtype, payload, pnum)
    if want is None:
        return None
    return want == norm_mine(rtype, v, pnum)


def compare(db, outdir):
    errors = []

    def err(msg):
        errors.append(msg)
        if len(errors) <= 30:
            print('MISMATCH', msg)

    # purposes
    real = {n: int(v) for n, v in tcl_lines(outdir + '/purposes.txt')}
    mine = {p.name: p.number for p in db.purposes() if p.name not in ('oaAny', 'oaNo')}
    if real != mine:
        for k in set(real) | set(mine):
            if real.get(k) != mine.get(k):
                err('purpose %s: oa=%s oadb=%s' % (k, real.get(k), mine.get(k)))
    pnum = mine     # purpose name -> number

    # layers
    layers = db.layers()
    byname = {l.name: l for l in layers}
    bynum = {l.number: l.name for l in layers}
    rows = tcl_lines(outdir + '/layers.txt')
    if len(rows) != len(layers):
        err('layer count: oa=%d oadb=%d' % (len(rows), len(layers)))
    for r in rows:
        name, num, typ = r[0], int(r[1]), r[2]
        l = byname.get(name)
        if l is None:
            err('layer %s missing' % name)
            continue
        if l.number != num:
            err('layer %s number: oa=%d oadb=%d' % (name, num, l.number))
        if typ == 'PhysicalLayer':
            mat, mask = r[3], int(r[4])
            if l.kind != 'physical':
                err('layer %s kind: oa=physical oadb=%s' % (name, l.kind))
            if l.material != mat:
                err('layer %s material: oa=%s oadb=%s' % (name, mat, l.material))
            if (l.mask if l.mask is not None else -1) != mask:
                err('layer %s mask: oa=%d oadb=%s' % (name, mask, l.mask))
        elif typ == 'DerivedLayer':
            l1, l2, op, params = r[3], r[4], r[5], _split(r[6])
            d = l.derived
            if d is None:
                err('layer %s: not decoded as derived' % name)
                continue
            m1 = bynum.get(d.layer1, '-')
            m2 = bynum.get(d.layer2, '-')
            if (m1, m2, d.op) != (l1, l2, op):
                err('layer %s: oa=%s(%s,%s) oadb=%s(%s,%s)' % (name, op, l1, l2, d.op, m1, m2))
            real_p = sorted((p[0], oa_value(p[1])) for p in map(_split, params))
            mine_p = sorted((k, pnum.get(v, v) if isinstance(v, str) else v) for k, (_, v) in d.params)
            if real_p != mine_p:
                err('layer %s params: oa=%s oadb=%s' % (name, real_p, mine_p))

    # units
    units = db.view_units()
    for r in tcl_lines(outdir + '/units.txt'):
        if r[0] == 'mfgGrid':
            if abs(db.props().get('mfgGrid', 0) - float(r[1])) > 1e-12:
                err('mfgGrid: oa=%s oadb=%s' % (r[1], db.props().get('mfgGrid')))
        elif units.get(r[0]) != (int(r[1]), r[2]):
            err('units %s: oa=%s oadb=%s' % (r[0], r[1:], units.get(r[0])))

    # via defs
    vrows = tcl_lines(outdir + '/viadefs.txt')
    mine_v = {v.name: v for v in db.viadefs()}
    dbu = float(db.dbu_per_uu())
    for r in vrows:
        v = mine_v.get(r[0])
        if v is None:
            err('viadef %s missing' % r[0])
            continue
        kind = 'std' if r[1] == 'StdViaDef' else 'custom'
        got = (v.kind, bynum.get(v.layer1, '-'), bynum.get(v.layer2, '-'))
        if got != (kind, r[2], r[3]):
            err('viadef %s: oa=%s oadb=%s' % (r[0], (kind, r[2], r[3]), got))
        if kind == 'std':
            p = v.params
            vec = lambda s: tuple(round(float(x) * dbu) for x in _split(s))
            real_p = (int(r[4]), round(float(r[5]) * dbu), round(float(r[6]) * dbu), int(r[7]), int(r[8]),
                      vec(r[9]), vec(r[10]), vec(r[11]), vec(r[12]), vec(r[13]), vec(r[14]))
            mine_p = (p.cut_layer, p.cut_width, p.cut_height, p.rows, p.cols, tuple(p.cut_spacing),
                      tuple(p.layer1_enc), tuple(p.layer2_enc), tuple(p.layer1_offset),
                      tuple(p.layer2_offset), tuple(p.origin_offset))
            if real_p != mine_p:
                err('viadef %s params: oa=%s oadb=%s' % (r[0], real_p, mine_p))
    if len(vrows) != len(mine_v):
        err('viadef count: oa=%d oadb=%d' % (len(vrows), len(mine_v)))

    # constraint groups and constraints
    groups = db.constraint_groups()
    grows = tcl_lines(outdir + '/groups.txt')
    gnames = [g.name for g in groups]
    if [r[0] for r in grows] != gnames:
        err('constraint group names/order differ')
    for r, g in zip(grows, groups):
        real_m = _split(r[2])
        mine_m = ['c%d' % (x + 1) if k == 'c' else 'g' + gnames[x] for k, x in g.members]
        if real_m != mine_m:
            err('group %s members: oa=%s.. oadb=%s..' % (r[0], real_m[:4], mine_m[:4]))

    cons = db.constraints()
    crows = tcl_lines(outdir + '/constraints.txt')
    if len(crows) != len(cons):
        err('constraint count: oa=%d oadb=%d' % (len(crows), len(cons)))
    checked = skipped = 0
    for r, c in zip(crows, cons):
        cid, kind, name, layers = r[0], r[1], r[2], [int(x) for x in _split(r[3])]
        if (c.kind, c.name) != (kind, name):
            err('constraint %s: oa=%s %s oadb=%s %s' % (cid, kind, name, c.kind, c.name))
        if c.layers is not None and list(c.layers) != layers:
            err('constraint %s layers: oa=%s oadb=%s' % (cid, layers, c.layers))
        for real_v, mine_v, what in [(_split(r[4]), c.value, 'value')] + [
                (_split(_split(p)[1]), dict(c.params).get(_split(p)[0]), _split(p)[0])
                for p in _split(r[5])]:
            if mine_v is None:
                err('constraint %s: param %s missing' % (cid, what))
                continue
            ok = compare_value(real_v, mine_v, pnum)
            if ok is None:
                skipped += 1
            else:
                checked += 1
                if not ok:
                    err('constraint %s %s %s: oa=%s oadb=%s' % (cid, name, what, real_v, mine_v))
        if sorted(_split(p)[0] for p in _split(r[5])) != sorted(k for k, _ in c.params):
            err('constraint %s params: oa=%s oadb=%s' % (cid, [_split(p)[0] for p in _split(r[5])], [k for k, _ in c.params]))

    print('%d mismatches (%d layers, %d purposes, %d viadefs, %d groups, %d constraints; '
          '%d values checked, %d of types not decoded yet)'
          % (len(errors), len(rows), len(real), len(vrows), len(grows), len(crows), checked, skipped))
    return not errors


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--dm':
        # python3 -m oadb.oracle.compare --dm path/to/data.dm dump.txt
        sys.exit(0 if compare_dm(sys.argv[2], sys.argv[3]) else 1)
    db = TechDB(sys.argv[1])
    sys.exit(0 if compare(db, sys.argv[2].rstrip('/')) else 1)



def compare_dm(path, dumpfile):
    """Check oadb.dm against a run_dm.sh dump. AppProp payloads can't be read
    through the Tcl binding, so only their app type and size are checked."""
    from ..dm import DMData

    def flat(props, depth=0):
        for p in props:
            if p.type == 'AppProp':
                v = [p.value.app_type, str(len(p.value.data))]
            elif p.type == 'HierProp':
                v = []
            else:
                v = [str(p.value)]
            yield (str(depth), p.name, p.type, v)
            yield from flat(p.children, depth + 1)

    mine = list(flat(DMData(path).props()))
    real = [(r[0], r[1], r[2], _split(r[3]) if r[2] == 'AppProp' else
             ([] if r[2] == 'HierProp' else [r[3]])) for r in tcl_lines(dumpfile)]
    bad = 0
    for i in range(max(len(mine), len(real))):
        a = mine[i] if i < len(mine) else None
        b = real[i] if i < len(real) else None
        if a != b:
            bad += 1
            if bad <= 20:
                print('MISMATCH prop %d: oa=%s oadb=%s' % (i, b, a))
    print('%d mismatches (%d properties)' % (bad, len(real)))
    return not bad


if __name__ == '__main__':
    main()
