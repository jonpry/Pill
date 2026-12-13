#!/usr/bin/env python3
#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Dump the saved heap of a 64-bit SKILL++ context file (.cxt/.pce) as SKILL.

A context is a heap snapshot taken after its source was loaded, so classes,
methods and globals exist only as data. This writes them out:

  - classes: precedence lists (class first, then superclasses, ending in t)
    and slot names, from the per-class literal tables
  - method tables: per generic function, specializer -> function, from the
    serialized "<generic>_methodTable" association tables after the code
    array, plus (generic class #<fun>) lists in the heap
  - global functions (symbol function slots) and bound global variables
  - init procedures (_initProcs)

Functions are named as daenerys names its output files (label@index), so the
dump can be read next to `daenerys -n NAMES` output. Also writes the NAMES
file for daenerys.

    ctxheap.py library.pce out.il [names.txt [lambda-prefix]]

Heap encoding notes (64-bit little endian):
  - fixnums in the heap are immediates 4n+1 (code words use their own
    encoding); 0 is nil
  - other words point at cells in 4 KB pages; a page's cell type comes from
    the block table (ctxfile.py): 1 function, 2 cons, 5 symbol, 8 float,
    9 string, 20 records
  - symbol cell (56 bytes): word 3 value, word 4 function
  - pointers outside the file's pages refer to Virtuoso's core heap
"""

import struct
import sys

from ctxfile import Ctx, show, methods, global_functions, LIST, SYM, STR, FLO, FUN


class Heap:
    def __init__(self, path):
        self.c = c = Ctx(path)
        self.syms = c.symbols()
        self.unbound = self.syms.get('unbound')
        self.labels = {}
        self.prefix = ''            # for anonymous function labels (daenerys -p)

    # ---- rendering -------------------------------------------------------
    def fun_label(self, addr):
        start = self.c.func_start.get(addr & ~7)
        if start is None:
            return None
        return '%s@%x' % (self.labels.get(start, '%slambda_%x' % (self.prefix, start)), start)

    def render(self, w, depth=0):
        """A heap word as SKILL text."""
        c = self.c
        if w == 0:
            return 'nil'
        o = c.obj(w)
        if not o:
            if w & 3 == 1:                    # fixnum 4n+1, n may be negative
                return str(struct.unpack('<q', struct.pack('<Q', w))[0] >> 2)
            return '#<core 0x%x>' % w
        t, fo = o
        if t == SYM:
            n = c.sym_name(w)
            return n if n is not None else '#<sym?>'
        if t == STR:
            s = c.cstr(c.u64(fo + 8)) or ''
            return '"%s"' % s.replace('\\', '\\\\').replace('"', '\\"')
        if t == FLO:
            return repr(struct.unpack_from('<d', c.d, fo + 8)[0])
        if t == FUN:
            return 'function(%s)' % (self.fun_label(w) or 'fun_0x%x' % (w & ~7))
        if t == LIST:
            if depth > 40:
                return '(...)'
            items, a, n = [], w, 0
            while a and n < 100000:
                oo = c.obj(a)
                if not oo or oo[0] != LIST:
                    items.append('.')
                    items.append(self.render(a, depth + 1))
                    break
                items.append(self.render(c.u64(oo[1] + 8), depth + 1))
                a = c.u64(oo[1] + 16)
                n += 1
            return '(' + ' '.join(items) + ')'
        return '#<record t%d 0x%x>' % (t, w & ~7)

    def list_items(self, w):
        out, a = [], w
        while a:
            o = self.c.obj(a)
            if not o or o[0] != LIST:
                return None
            out.append(self.c.u64(o[1] + 8))
            a = self.c.u64(o[1] + 16)
        return out

    # ---- extraction ------------------------------------------------------
    def method_tables(self):
        """{generic: [(specializer text, function addr)]} from the serialized
        association tables after the code array."""
        c = self.c
        end = c.arytab + 8 * c.ncode
        n = (len(c.d) - end) // 8
        W = [struct.unpack_from('<Q', c.d, end + 8 * k)[0] for k in range(n)]

        def string(w):
            o = c.obj(w)
            return c.cstr(c.u64(o[1] + 8)) if o and o[0] == STR else None

        tables = {}
        k = 0
        while k < n:
            s = string(W[k])
            if s and s.endswith('_methodTable'):
                gen = s[:-len('_methodTable')]
                k += 3
                entries = []
                while k + 1 < n and string(W[k]) != 'assocTable':
                    key, val = W[k], W[k + 1]
                    if c.obj(val) and c.obj(val)[0] == FUN:
                        entries.append((self.render(key), val & ~7))
                    k += 2
                tables.setdefault(gen, []).extend(entries)
            k += 1
        return tables

    def classes(self):
        """{class: (superclasses, slots)} from literal tables in code: a
        precedence list (symbols ending in t) next to a slot list."""
        c = self.c
        found = {}
        for a, nargs, ln in c.funcs:
            s = c.func_start[a]
            cpl = slots = None
            for i in range(s, s + ln):
                w = c.word(i)
                if w & 1 or not w:
                    continue
                o = c.obj(w)
                if not o or o[0] != LIST:
                    continue
                items = self.list_items(w)
                if not items:
                    continue
                names = [c.sym_name(x) if x else None for x in items]
                if len(items) >= 2 and all(names) and names[-1] == 't':
                    cpl = names
                elif all(x and c.obj(x) and c.obj(x)[0] == LIST for x in items):
                    sl = []
                    for x in items:
                        sub = self.list_items(x)
                        if sub and c.sym_name(sub[0]):
                            sl.append(self.render(x)[1:-1])
                    if len(sl) == len(items):
                        slots = sl
            if cpl and cpl[0] not in found:
                found[cpl[0]] = (cpl[1:-1], slots or [])
        return found

    def defines(self):
        """[(name, value word)] for SKILL++ top-level definitions of data: a
        SKILL++ symbol has one slot for its function and its value (word 4),
        so a define'd list or string lives where a function would. Values
        that point into Virtuoso's core heap are left out."""
        c = self.c
        out = []
        for n, a in sorted(self.syms.items()):
            t, fo = c.obj(a)
            v = c.u64(fo + 32)
            if not v or v == self.unbound:
                continue
            o = c.obj(v)
            if o and o[0] == FUN:
                continue
            if o and o[0] == 20:
                #a table: its entries live in Virtuoso's core heap, not the
                #context (e.g. caches filled at run time): an empty table
                out.append((n, '"#<table>"'))
                continue
            text = self.render(v)
            if '#<' in text or 'function(' in text:
                continue
            out.append((n, v))
        return out

    def globals(self):
        """[(name, value word)] for symbols with a value."""
        c = self.c
        out = []
        for n, a in sorted(self.syms.items()):
            t, fo = c.obj(a)
            v = c.u64(fo + 24)
            if v != self.unbound:
                out.append((n, v))
        return out


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    h = Heap(sys.argv[1])
    h.prefix = sys.argv[4] if len(sys.argv) > 4 else ''
    c = h.c

    tables = h.method_tables()
    heap_methods = methods(c)
    gfuns = global_functions(c)

    # names: generic__Class for methods, globals by name
    for gen, entries in tables.items():
        for spec, f in entries:
            if spec.isidentifier() or all(ch.isalnum() or ch in '_?' for ch in spec):
                h.labels.setdefault(c.func_start[f], '%s__%s' % (gen, spec))
    for g, k, f in heap_methods:
        h.labels.setdefault(c.func_start[f], '%s__%s' % (g, k))
    for nm, f in gfuns:
        h.labels.setdefault(c.func_start[f], nm)
    if len(sys.argv) > 3:
        with open(sys.argv[3], 'w') as f:
            for start, nm in sorted(h.labels.items()):
                f.write('%x %s\n' % (start, nm))

    out = open(sys.argv[2], 'w')
    w = out.write
    w(';; Heap dump of %s (generated by ctxheap.py)\n' % sys.argv[1])
    w(';; Functions are named after daenerys output files: label@index\n\n')

    cls = h.classes()
    w(';; ---- classes: (class (superclasses) (slots)) ----\n')
    w('ctxClasses = \'(\n')
    for k in sorted(cls):
        sup, slots = cls[k]
        w('  (%s (%s) (%s))\n' % (k, ' '.join(sup), ' '.join('(%s)' % s for s in slots)))
    w(')\n\n')

    w(';; ---- method tables: (generic (specializer function) ...) ----\n')
    merged = {}
    for gen, entries in tables.items():
        for spec, f in entries:
            merged.setdefault(gen, {})[spec] = f
    for g, k, f in heap_methods:
        merged.setdefault(g, {}).setdefault(k, f)
    w('ctxMethods = \'(\n')
    for gen in sorted(merged):
        w('  (%s\n' % gen)
        for spec in sorted(merged[gen]):
            w('     (%s %s)\n' % (spec, h.fun_label(merged[gen][spec])))
        w('  )\n')
    w(')\n\n')

    w("ctxDefines = '(\n")
    for nm, v in h.defines():
        w('  (%s %s)\n' % (nm, v if isinstance(v, str) else h.render(v)))
    w(')\n\n')

    w(';; ---- global functions ----\n')
    for nm, f in gfuns:
        w('putd(\'%s %s)\n' % (nm, h.render(f)))
    w('\n;; ---- global variables ----\n')
    for nm, v in h.globals():
        w('%s = %s\n' % (nm, h.render(v)))

    out.close()
    print('%d classes, %d generics (%d methods), %d global functions, %d globals'
          % (len(cls), len(merged), sum(len(v) for v in merged.values()), len(gfuns), len(h.globals())))


if __name__ == '__main__':
    main()
