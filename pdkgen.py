#!/usr/bin/env python3
#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Generate SKILL++ PCells from an OpenAccess library with Pill.

A library whose PCells call into a SKILL++ context needs it decompiled (binary/daenerys, plus
binary/ctxheap.py for the classes and method tables). For each cell, the
pcGenCell procedure stored in its layout.oa is run with the parameter
defaults it contains (and the supermaster's own parameter values, when the
layout stores them); the CDF and cell properties come from its data.dm,
instance masters from the library's layout.oa files. Each cell starts from
the loaded state, so a batch gives the same results as single runs.

  pdkgen.py --lib LIB [--context heap.il --il DIR ...] cell [cell ...]
            [--out DIR] [--check] [--stub NAME ...] [--set NAME=VALUE ...]

--set binds a SKILL global that the library expects its site environment to
set (VALUE is SKILL data: nil, t, a number, a string).

--check compares the result with the layout saved in the cell's layout.oa
(for a PCell: its default-parameter supermaster).
"""

import argparse
import glob
import os
import re
import sys
import tempfile
import time
import traceback
from collections import Counter

import interp
import pycell
import runtime
import skillpp
from oadb.dm import DMData
from oadb.layout import LayoutData, Path, Polygon, Rect, Text


def pcgencell_procedure(text):
    """The procedure(pcGenCell ...) form out of a PCell's SKILL text."""
    i = re.search(r'procedure\(\s*pcGenCell', text).start()
    depth, j = 0, i
    in_str = False
    while j < len(text):
        c = text[j]
        if in_str:
            if c == '\\':
                j += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == ';':                      # comment to end of line
            j = text.index('\n', j)
            continue
        elif c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
        j += 1
    raise ValueError('unbalanced pcGenCell procedure')


def _pkey(params):
    """Instance parameters, comparable: floats to 1e-9, booleans as t/nil."""
    out = []
    for k, v in sorted((params or {}).items()):
        if isinstance(v, bool) or v is None:
            v = bool(v)
        elif isinstance(v, float):
            v = round(v, 9)
        out.append((k, v))
    return tuple(out)


def _placer(orient, x, y):
    """(x, y) -> placed by an OA orientation, then moved to (x, y)."""
    lin = {'R0': (1, 0, 0, 1), 'R90': (0, -1, 1, 0), 'R180': (-1, 0, 0, -1), 'R270': (0, 1, -1, 0),
           'MY': (-1, 0, 0, 1), 'MYR90': (0, -1, -1, 0), 'MX': (1, 0, 0, -1), 'MXR90': (0, 1, 1, 0)}[orient]
    a, b, c, d = lin
    return lambda px, py: (a * px + b * py + x, c * px + d * py + y)


def _ring(points):
    """A polygon's points in a canonical order: closing duplicate dropped,
    starting at the smallest vertex, in the direction that sorts first."""
    pts = [tuple(p) for p in points]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if not pts:
        return ()
    forms = []
    for seq in (pts, pts[::-1]):
        i = seq.index(min(seq))
        forms.append(tuple(seq[i:] + seq[:i]))
    return min(forms)


class Generator:
    def __init__(self, lib, tech, contexts, stubs=(), runtime_source=None, runtime_classes=('apcGen',)):
        """contexts: [(heap dump, directory of .il files)], loaded in order.
        runtime_source: Lisp-syntax SKILL of the host runtime's methods (e.g.
        quoted in a decompiled runtime context); its methods on
        runtime_classes fill in where no library or built-in method exists."""
        self.lib = lib
        self.libname = os.path.basename(os.path.normpath(lib))
        self.work = tempfile.mkdtemp(prefix='pdkgen')
        layermap = os.path.join(self.work, 'empty.layermap')
        open(layermap, 'w').close()
        interp.init(layermap)
        self.tech = interp.load_tech(tech)
        inits = []
        for heap, il_dir in contexts:
            files = sorted(glob.glob(os.path.join(il_dir, '*.il')))
            t0 = time.time()
            n = interp.load_context(heap, files)
            print('%s: loaded %d SKILL++ functions in %.0fs (%d failed to compile)'
                  % (heap, n, time.time() - t0, len(interp.load_context.failed)))
            inits.append((heap, interp.load_context.init_procs))
        pycell.install(interp.skill, tech=self.tech)
        pycell._state['master_loader'] = self.load_master
        pycell._state['cell_props_loader'] = self.cell_props
        pycell._state['lib_paths'] = {self.libname: os.path.abspath(lib)}
        for name in stubs:
            interp.skill.procedures[name] = lambda *a, **k: None
        self.procs = interp.skill.procedures
        if runtime_source:
            self.load_runtime_methods(runtime_source, set(runtime_classes))
        for heap, names in inits:            # the contexts' init procedures, last
            for name, err in interp.run_init_procs(names):
                print('%s: init procedure %s failed: %s' % (heap, name, err))

    def load_runtime_methods(self, path, classes):
        """Translate the runtime's s-expression methods on classes and add the
        ones whose generic the loaded contexts use and that have no method
        for that class yet."""
        import skillpp
        import sexp2skill
        text = open(path).read()
        forms = []
        i = 0
        while True:                     # the quoted s-expressions in the file
            i = text.find("'(", i)
            if i < 0:
                break
            j, depth, instr = i + 1, 0, False
            while j < len(text):
                ch = text[j]
                if instr:
                    if ch == '\\':
                        j += 1
                    elif ch == '"':
                        instr = False
                elif ch == '"':
                    instr = True
                elif ch == '(':
                    depth += 1
                elif ch == ')':
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            forms.append(text[i + 1:j + 1])
            i = j + 1
        src = '\n'.join(f for f in forms if 'defmethod' in f)
        n = 0
        for gen, cls, name, code in sorted(sexp2skill.methods(src, classes)):
            table = skillpp.generics.get(gen)
            if table is None or cls in table or (gen, cls) in pycell.RUNTIME_METHODS:
                continue
            for called in sexp2skill.called(code):
                if called not in self.procs:
                    self.procs[called] = interp.missing(called)
            f = os.path.join(self.work, name + '.il')
            open(f, 'w').write(code)
            try:
                interp.load(f)
            except Exception as e:
                print('runtime method %s for %s not loaded: %s' % (gen, cls, type(e).__name__))
                continue
            table[cls] = name
            n += 1
        print('%s: %d runtime methods' % (path, n))

    def load_master(self, name, params):
        """Geometry of an instance's master "lib/cell[/view]": a PCell is
        generated with the instance's parameters; a plain layout is read,
        with its own instances placed."""
        if isinstance(name, (list, tuple)):
            name = '/'.join(name[:2])
        parts = str(name).split('/')
        cell = parts[1] if len(parts) > 1 else parts[0]
        path = os.path.join(self.lib, cell, 'layout', 'layout.oa')
        if not os.path.exists(path):
            return None
        layout = LayoutData(path)
        if layout.pcell_skill() is not None:
            return self.submaster(cell, params)
        u = 1.0 / self.tech.dbu
        shapes, polys = [], {}
        for sh in layout.shapes():
            if isinstance(sh, Text):
                continue
            layer = pycell.Layer(self.tech.layer_by_num[sh.layer].name,
                                 self.tech.purpose_by_num.get(sh.purpose, 'purpose%d' % sh.purpose))
            if isinstance(sh, Rect):
                l, b, r, t = sh.box
            else:                       # polygons and paths: their extent
                pts = sh.points
                if isinstance(sh, Polygon):
                    polys[len(shapes)] = [(x * u, y * u) for x, y in pts]
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                l, b, r, t = min(xs), min(ys), max(xs), max(ys)
            shapes.append((layer, pycell.Box(l * u, b * u, r * u, t * u)))
        terms = {}
        for tname, pins in layout.terms():
            terms[tname] = [[self._fig(sh, u) for sh in figs] for figs in pins]
        for inst in layout.insts():
            geom = pycell._master('%s/%s' % (inst.lib, inst.cell), inst.params)
            place = _placer(inst.orient, inst.x * u, inst.y * u)
            for l, box in geom.shapes:
                b = box.copy()
                pycell._transform(b, place)
                shapes.append((l, b))
        return pycell.MasterGeom(shapes, terms=terms, polys=polys)

    def _fig(self, sh, u):
        """(Layer, Box, points or None) of a layout shape, in user units."""
        layer = pycell.Layer(self.tech.layer_by_num[sh.layer].name,
                             self.tech.purpose_by_num.get(sh.purpose, 'purpose%d' % sh.purpose))
        if isinstance(sh, Rect):
            l, b, r, t = sh.box
            return layer, pycell.Box(l * u, b * u, r * u, t * u), None
        pts = [(x * u, y * u) for x, y in sh.points]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return layer, pycell.Box(min(xs), min(ys), max(xs), max(ys)), pts

    def master_defaults(self, cell):
        """A PCell master's own parameter values (its supermaster's)."""
        cache = self.__dict__.setdefault('_defaults', {})
        if cell not in cache:
            path = os.path.join(self.lib, cell, 'layout', 'layout.oa')
            cache[cell] = LayoutData(path).pcell_params() if os.path.exists(path) else {}
        return cache[cell]

    def submaster(self, cell, params):
        """A PCell submaster: generated with params in a nested run, the
        current cell's state saved and restored around it."""
        saved = dict(pycell._state)
        try:
            self.generate(cell, params)
            shapes, named = [], {}

            def leaf_shapes(c):
                if isinstance(c, pycell.Grouping):
                    return [x for e in c.comps for x in leaf_shapes(e)]
                if isinstance(c, pycell.Instance):
                    return [(l, b.copy()) for l, b in c.shapes]
                if isinstance(c, pycell.Text) or c.layer is None:
                    return []
                return [(c.layer, c.bbox().copy())]

            for c in pycell._leaves():
                shapes.extend(leaf_shapes(c))
            for c in pycell._state['comps']:
                if c.name and c.name not in named:
                    named[c.name] = leaf_shapes(c)
                    if isinstance(c, pycell.Instance):    # "inst/comp" paths, any depth
                        for sub in c._geom.named:
                            named.setdefault('%s/%s' % (c.name, sub), c.named(sub))
            return pycell.MasterGeom(shapes, named)
        finally:
            pycell._state.clear()
            pycell._state.update(saved)

    def cell_props(self, cell, dm=None):
        """A cell's string and float properties (its data.dm property bag)."""
        if dm is None:
            path = os.path.join(self.lib, cell, 'data.dm')
            if not os.path.exists(path):
                return pycell.Props()
            dm = DMData(path)
        return pycell.Props({p.name: p.value for p in dm.props()
                             if p.type in ('StringProp', 'DoubleProp')})

    def generate(self, cell, overrides=None):
        """Run cell's pcGenCell (with parameter overrides, e.g. an
        instance's); the result is left in pycell's state."""
        celldir = os.path.join(self.lib, cell)
        layout = LayoutData(os.path.join(celldir, 'layout', 'layout.oa'))
        text = layout.pcell_skill()
        if text is None:
            raise ValueError('%s has no SKILL PCell code' % cell)
        src = os.path.join(self.work, cell + '.il')
        open(src, 'w').write(pcgencell_procedure(text) + '\n')
        before = set(self.procs)
        interp.load(src)
        name = [k for k in set(self.procs) - before if k.startswith('pcGenCell')][0]

        dm = DMData(os.path.join(celldir, 'data.dm'))
        cdf = pycell.read_cdf(dm.cdf(), runtime.read_datum) if dm.cdf() else None
        pycell._state['cell_props'] = self.cell_props(cell, dm)
        # a supermaster's own parameter values, when the layout stores them
        params = dict(layout.pcell_params())
        params.update(overrides or {})
        params = {k: (None if v is False else v) for k, v in params.items()}
        cv = pycell.CellView(self.libname, cell, parameters=params, cdf=cdf)
        pycell.reset(cv)
        # each cell starts from the loaded state: SKILL globals, dynamic
        # bindings and method dispatch frames (a cell that fails leaves its
        # bindings pushed)
        variables, varstack = interp.skill.variables, interp.skill.varstack
        varlog = list(interp._VARLOG)
        saved = (dict(variables), {k: list(v) for k, v in varstack.items()}, len(skillpp._frames),
                 {n: dict(c.data) for n, c in skillpp.classes.items()}, dict(pycell._state))
        try:
            self.procs[name](cv)
        finally:
            del self.procs[name]
            variables.clear()
            variables.update(saved[0])
            varstack.clear()
            varstack.update(saved[1])
            interp._VARLOG[:] = varlog
            del skillpp._frames[saved[2]:]
            for n, data in saved[3].items():
                c = skillpp.classes.get(n)
                if c is not None:
                    c.data.clear()
                    c.data.update(data)
            keep = {k: pycell._state[k] for k in ('comps', 'pins', 'terms', 'cellview', 'pcell')
                    if k in pycell._state}
            pycell._state.clear()
            pycell._state.update(saved[4])
            pycell._state.update(keep)      # this cell's output, for check/write_layout
        return layout

    def check(self, layout):
        """(reference shapes, generated shapes, identical) against the saved layout."""
        u = self.tech.dbu
        ref = Counter()
        for s in layout.shapes():
            if isinstance(s, Rect):
                ref[('R', s.layer, s.purpose) + tuple(s.box)] += 1
            elif isinstance(s, Text):
                ref[('T', s.layer, s.purpose) + tuple(s.origin) + (' '.join(s.text.split()),)] += 1
            elif isinstance(s, Path):
                ref[('Path', s.layer, s.purpose, s.width, tuple(tuple(p) for p in s.points),
                     s.style, s.begin_ext, s.end_ext)] += 1
            elif isinstance(s, Polygon):
                ref[('P', s.layer, s.purpose, _ring(s.points))] += 1
            else:
                ref[(type(s).__name__, s.layer, s.purpose, repr(s[2:]))] += 1
        for inst in layout.insts():
            ref[('I', inst.cell, inst.x, inst.y, inst.orient, _pkey(inst.overrides), inst.array)] += 1
        got = Counter()
        for c in pycell._leaves():
            if c.layer is None and not isinstance(c, pycell.Instance):
                continue
            if isinstance(c, pycell.Instance):
                lnum = pnum = None
            else:
                lnum = self.tech.layer_by_name[c.layer.name].number if c.layer.name in self.tech.layer_by_name \
                    else {'text': 230}.get(c.layer.name, -99)
                pnum = self.tech.purpose_by_name.get(c.layer.purpose, -99)
            if isinstance(c, pycell.Rect) and c.box.normal():
                b = c.box
                got[('R', lnum, pnum) + tuple(round(v * u) for v in (b.left, b.bottom, b.right, b.top))] += 1
            elif isinstance(c, pycell.Text):
                got[('T', lnum, pnum, round(c.origin.x * u), round(c.origin.y * u),
                     ' '.join(str(c.text).split()))] += 1
            elif isinstance(c, pycell.Instance):
                x, y = c.origin()
                master = c.master if isinstance(c.master, str) else '/'.join(c.master[:2])
                cellname = master.split('/')[1] if '/' in master else master
                #OA keeps the parameters that differ from the master's defaults
                defaults = dict(_pkey(self.master_defaults(cellname)))
                set_ = {k: v for k, v in _pkey(c.params)
                        if k in c.explicit or k not in defaults or defaults[k] != v}
                array = None if c.array is None else \
                    (c.array[0], c.array[1], round(c.array[2] * u), round(c.array[3] * u))
                got[('I', cellname, round(x * u), round(y * u), c.orient(), tuple(sorted(set_.items())),
                     array)] += 1
            elif isinstance(c, pycell.Path):
                got[('Path', lnum, pnum, round(c.width * u),
                     tuple((round(q.x * u), round(q.y * u)) for q in c.points),
                     getattr(c, 'style', 'truncate'), round(getattr(c, 'begin_ext', 0) * u),
                     round(getattr(c, 'end_ext', 0) * u))] += 1
            elif isinstance(c, pycell.Polygon):
                got[('P', lnum, pnum, _ring([(round(q.x * u), round(q.y * u)) for q in c.points]))] += 1
            else:
                got[(type(c).__name__, lnum, pnum)] += 1
        return ref, got


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cells', nargs='+')
    ap.add_argument('--lib', required=True, help='OpenAccess library directory')
    ap.add_argument('--tech', help='tech.db (default: LIB/tech.db)')
    ap.add_argument('--context', action='append', default=[],
                    help='heap dump from binary/ctxheap.py (repeat for several contexts)')
    ap.add_argument('--il', action='append', default=[],
                    help='directory of decompiled .il files, one per --context, same order')
    ap.add_argument('--out', help='write CELL.gds here')
    ap.add_argument('--check', action='store_true', help='compare with the saved layout')
    ap.add_argument('--stub', action='append', default=[],
                    help='function to define as returning nil (e.g. site customization hooks)')
    ap.add_argument('--runtime-source', help="the host runtime's methods as Lisp-syntax SKILL")
    ap.add_argument('--runtime-class', action='append', default=None,
                    help='classes whose runtime methods to use (default apcGen)')
    ap.add_argument('--set', action='append', default=[], metavar='NAME=VALUE',
                    help='bind a SKILL global the site environment would set (VALUE is SKILL data, e.g. nil, t, 1.5)')
    ap.add_argument('-q', '--quiet', action='store_true', help="hide the interpreter's own output")
    ap.add_argument('-v', '--verbose', action='store_true', help='with --check: list the differing shapes')
    a = ap.parse_args()

    real_stdout = sys.stdout
    say = lambda *x: print(*x, file=real_stdout, flush=True)
    if a.quiet:
        sys.stdout = open(os.devnull, 'w')
    if len(a.context) != len(a.il):
        ap.error('give one --il directory per --context')
    gen = Generator(a.lib, a.tech or os.path.join(a.lib, 'tech.db'), list(zip(a.context, a.il)), a.stub,
                    a.runtime_source, a.runtime_class or ['apcGen'])
    for binding in a.set:
        name, _, value = binding.partition('=')
        v = runtime.read_datum(value)
        interp.skill.variables[name] = {'nil': None, 't': True}.get(v, v) if isinstance(v, str) else v
    total = Counter()
    for cell in a.cells:
        try:
            layout = gen.generate(cell)
        except Exception as e:
            total['failed'] += 1
            say('%-40s FAILED %s: %s' % (cell, type(e).__name__, str(e)[:200]))
            if not a.quiet:
                traceback.print_exc()
            continue
        line = '%-40s %d shapes' % (cell, len(pycell._leaves()))
        if a.out:
            os.makedirs(a.out, exist_ok=True)
            pycell.write_layout(os.path.join(a.out, cell + '.gds'), cell, gen.tech)
        if a.check:
            ref, got = gen.check(layout)
            same = sum((ref & got).values())
            ok = same == sum(ref.values()) == sum(got.values())
            total['identical' if ok else 'different'] += 1
            line += '  reference %d, identical %d%s' % (sum(ref.values()), same, '' if ok else '  DIFFERENT')
            if not ok and a.verbose:
                for k, v in sorted((ref - got).items(), key=str)[:20]:
                    line += '\n    missing %s%s' % (k, ' x%d' % v if v > 1 else '')
                for k, v in sorted((got - ref).items(), key=str)[:20]:
                    line += '\n    extra   %s%s' % (k, ' x%d' % v if v > 1 else '')
        else:
            total['generated'] += 1
        say(line)
    say(dict(total))


if __name__ == '__main__':
    main()
