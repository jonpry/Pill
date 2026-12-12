#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Translate Lisp-syntax SKILL (s-expressions, e.g. a runtime's source kept
as quoted data in a context) into the C-style SKILL that Pill compiles.

  methods(text, classes) -> [(generic, class, procedure name, SKILL text)]

for the (defmethod generic ((self class) args...) body...) forms of the
given classes."""

import re


class Sym(str):
    """A symbol (strings read from "..." stay plain str)."""


def read_all(text):
    """Every top-level datum in text."""
    pos, n = 0, len(text)
    out = []

    def skip():
        nonlocal pos
        while pos < n and (text[pos].isspace() or text[pos] == ';'):
            if text[pos] == ';':
                while pos < n and text[pos] != '\n':
                    pos += 1
            else:
                pos += 1

    def datum():
        nonlocal pos
        skip()
        c = text[pos]
        if c == '(':
            pos += 1
            items = []
            while True:
                skip()
                if text[pos] == ')':
                    pos += 1
                    return items
                items.append(datum())
        if c == '"':
            pos += 1
            buf = []
            while text[pos] != '"':
                if text[pos] == '\\':
                    buf.append(text[pos:pos + 2])
                    pos += 2
                else:
                    buf.append(text[pos])
                    pos += 1
            pos += 1
            return ''.join(buf)          # kept escaped, as written
        if c == "'":
            pos += 1
            return [Sym('quote'), datum()]
        start = pos
        while pos < n and not text[pos].isspace() and text[pos] not in '()"\'':
            if text[pos] == '\\':
                pos += 1
            pos += 1
        a = text[start:pos]
        try:
            return int(a)
        except ValueError:
            pass
        try:
            return float(a)
        except ValueError:
            pass
        return Sym(a)

    while True:
        skip()
        if pos >= n:
            return out
        out.append(datum())


def _sym(s):
    if s in ('t', 'nil'):
        return str(s)
    return str(s)


def _datum(x):
    """Quoted data as SKILL text."""
    if isinstance(x, list):
        return '(' + ' '.join(_datum(e) for e in x) + ')'
    if isinstance(x, Sym):
        return _sym(x)
    if isinstance(x, str):
        return '"%s"' % x
    return repr(x)


_INFIX = {'equal': '==', 'nequal': '!=', 'eq': '==', 'neq': '!=', 'plus': '+',
          'difference': '-', 'times': '*', 'quotient': '/', 'lessp': '<',
          'greaterp': '>', 'leqp': '<=', 'geqp': '>='}


def called(text):
    """Names called in translated SKILL text (to declare before parsing)."""
    return set(re.findall(r'(?<![\\\w])([A-Za-z_][A-Za-z_0-9?]*)\(', text))


def emit(x):
    """One expression as C-style SKILL."""
    if isinstance(x, Sym):
        return _sym(x)
    if isinstance(x, str):
        return '"%s"' % x
    if not isinstance(x, list):
        return '(%r)' % x if x < 0 else repr(x)     # (-3): not a subtraction
    if not x:
        return 'nil'
    op = x[0]
    a = x[1:]
    if not isinstance(op, Sym):
        return '%s(%s)' % (emit(op), ' '.join(emit(e) for e in a))
    if op == 'quote':
        q = a[0]
        if isinstance(q, list):
            return "'" + _datum(q)
        if isinstance(q, Sym):
            return "'" + _sym(q)
        return emit(q)
    if op == 'setq':
        return '(%s = %s)' % (emit(a[0]), emit(a[1]))
    if op in ('getq', 'getSGq'):
        return '(%s -> %s)' % (emit(a[0]), a[1])
    if op in ('putpropq',):
        return '((%s -> %s) = %s)' % (emit(a[0]), a[2], emit(a[1]))
    if op == 'arrayref':
        return '(%s[%s])' % (emit(a[0]), emit(a[1]))
    if op == 'setarray':
        return '((%s[%s]) = %s)' % (emit(a[0]), emit(a[1]), emit(a[2]))
    if op in _INFIX and len(a) >= 2:
        return '(' + (' %s ' % _INFIX[op]).join(emit(e) for e in a) + ')'
    if op in ('null', 'not') and len(a) == 1:
        return '!(%s)' % emit(a[0])
    if op == 'minus' and len(a) == 1:
        return '(0 - %s)' % emit(a[0])
    if op in ('add1', 'sub1') and len(a) == 1:
        return '(%s %s 1)' % (emit(a[0]), '+' if op == 'add1' else '-')
    if op in ('and', 'or'):
        if not a:
            return 't' if op == 'and' else 'nil'
        j = ' && ' if op == 'and' else ' || '
        return '(' + j.join(emit(e) for e in a) + ')'
    if op == 'if':
        parts = []
        for e in a:
            parts.append(str(e) if isinstance(e, Sym) and e in ('then', 'else') else emit(e))
        return 'if(%s)' % ' '.join(parts)
    if op in ('let', 'prog'):
        #initial values become assignments (Pill's let takes plain names)
        vs, inits = [], []
        for v in a[0] or []:
            if isinstance(v, list):
                vs.append(str(v[0]))
                if len(v) > 1:
                    inits.append('(%s = %s)' % (v[0], emit(v[1])))
            else:
                vs.append(str(v))
        head = '(%s)' % ' '.join(vs) if vs else 'nil'
        body = inits + [emit(e) for e in a[1:]]
        return '%s(%s %s)' % (op, head, ' '.join(body) or 'nil')
    if op == 'progn':
        return 'let(nil %s)' % ' '.join(emit(e) for e in a)
    if op == 'cond':
        return 'cond(%s)' % ' '.join('(%s)' % ' '.join(emit(e) for e in cl) for cl in a)
    if op in ('case', 'caseq'):
        cls = []
        for cl in a[1:]:
            key = cl[0]
            k = _datum(key) if isinstance(key, list) else (str(key) if isinstance(key, Sym) else emit(key))
            cls.append('(%s %s)' % (k, ' '.join(emit(e) for e in cl[1:])))
        return '%s(%s %s)' % (op, emit(a[0]), ' '.join(cls))
    if op == 'foreach' and len(a) >= 3 and isinstance(a[0], Sym) and a[0] in ('mapcar', 'mapcan'):
        var, lst, body = a[1], a[2], a[3:]
        return '%s(lambda((%s) let(nil %s)) %s)' % (a[0], var, ' '.join(emit(e) for e in body), emit(lst))
    if op in ('foreach', 'setof', 'exists', 'forall'):
        return '%s(%s %s %s)' % (op, a[0], emit(a[1]), ' '.join(emit(e) for e in a[2:]))
    if op == 'for':
        return 'for(%s %s %s %s)' % (a[0], emit(a[1]), emit(a[2]), ' '.join(emit(e) for e in a[3:]))
    if op == 'lambda':
        return 'lambda((%s) let(nil %s))' % (' '.join(str(v) for v in a[0] or []),
                                             ' '.join(emit(e) for e in a[1:]))
    return '%s(%s)' % (op, ' '.join(emit(e) for e in a))


def methods(text, classes):
    """(generic, class, procedure name, SKILL text) for each defmethod on one
    of classes (the last definition of each wins, as when loaded)."""
    found = {}

    def walk(x):
        if not isinstance(x, list) or not x:
            return
        if x[0] == 'defmethod' and len(x) > 2 and isinstance(x[2], list) and x[2] \
                and isinstance(x[2][0], list) and len(x[2][0]) == 2 \
                and isinstance(x[2][0][1], str) and x[2][0][1] in classes:
            gen, cls = str(x[1]), str(x[2][0][1])
            args = [str(x[2][0][0])] + [
                '(%s %s)' % (v[0], emit(v[1]) if len(v) > 1 else 'nil') if isinstance(v, list) else str(v)
                for v in x[2][1:]]
            name = '%s__%s_runtime' % (gen.replace('\\', ''), cls)
            body = ' '.join(emit(e) for e in x[3:]) or 'nil'
            found[(gen, cls)] = (name, 'procedure(%s(%s) %s)\n' % (name, ' '.join(args), body))
            return
        for e in x:
            walk(e)

    for d in read_all(text):
        walk(d)
    return [(g, c, n, t) for (g, c), (n, t) in found.items()]
