#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""A cell's CDF (component description) as Python objects, read from the
cdfData property: CDF.forCell(lib, cell).parameters[name].defValue."""

import re


class CDFError(Exception):
    pass


_TOK = re.compile(r'''\s*(?:(?P<open>\()|(?P<close>\))|(?P<str>"(?:[^"\\]|\\.)*")|(?P<atom>[^\s()"]+))''')


def _parse(text):
    stack = [[]]
    for m in _TOK.finditer(text):
        if m.group('open'):
            stack.append([])
        elif m.group('close'):
            x = stack.pop()
            stack[-1].append(x)
        elif m.group('str') is not None:
            stack[-1].append(re.sub(r'\\(.)', r'\1', m.group('str')[1:-1]))
        elif m.group('atom'):
            a = m.group('atom')
            if a == 't':
                v = True
            elif a == 'nil':
                v = []
            else:
                try:
                    v = int(a)
                except ValueError:
                    try:
                        v = float(a)
                    except ValueError:
                        v = a
            stack[-1].append(v)
    return stack[0][0] if stack[0] else []


class _Obj(dict):
    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k)


def _alist(lst):
    return _Obj(zip(lst[0::2], lst[1::2]))


class CDF(_Obj):
    def __init__(self, text):
        super().__init__(_alist(_parse(text)))
        params = _Obj()
        for p in self.get('parameters') or []:
            p = _alist(p)
            params[p.get('name')] = p
        self['parameters'] = params

    @classmethod
    def forCell(cls, libName, cellName):
        from cni.dlo import Lib
        try:
            return cls(Lib.open(libName).getProps(cellName)['cdfData'][1])
        except Exception as e:
            raise CDFError('Failed to get CDF data for %s/%s: %s' % (libName, cellName, e))
