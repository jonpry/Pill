#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Import Python 2 PyCell code under Python 3.

A PyCell package is a directory of Python 2 modules that import each other
by bare name (implicit relative imports). load_package() puts the
directory first on sys.path, and a finder converts each of its modules on
import: lib2to3 (or fissix) for the syntax, then an AST pass for the semantics that
differ silently (integer '/', round(), comparisons with None, ...).
Converted code is cached by source hash.
"""

import ast
import builtins
import functools
import hashlib
import importlib.abc
import importlib.machinery
import importlib.util
import math
import os
import sys
import warnings

CACHE = os.path.join(os.environ.get('XDG_CACHE_HOME', os.path.expanduser('~/.cache')), 'pill', 'py2')

# Left out: imports by bare name stay as they are (the package directory
# is searched first).
_SKIP = {'fixes.fix_import'}
_tool = None


def _refactor_module():
    """lib2to3, or its maintained fork fissix where lib2to3 is gone
    (Python 3.13 removed it; some distributions package it separately)."""
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        try:
            from lib2to3 import refactor
            return refactor, 'lib2to3'
        except ImportError:
            pass
        try:
            from fissix import refactor
            return refactor, 'fissix'
        except ImportError:
            raise ImportError('Python 2 PyCells need lib2to3 (Python 3.12 and older) '
                              'or its fork fissix: pip install fissix') from None


def _refactor(src, name):
    global _tool
    if _tool is None:
        refactor, pkg = _refactor_module()
        fixers = [f for f in refactor.get_fixers_from_package(pkg + '.fixes')
                  if f[len(pkg) + 1:] not in _SKIP]
        _tool = refactor.RefactoringTool(fixers)
    if not src.endswith('\n'):
        src += '\n'
    return str(_tool.refactor_string(src, name))


def _detab(src):
    """Python 2 reads a tab as 'to the next multiple of 8'."""
    return '\n'.join(l.expandtabs(8) if '\t' in l[:len(l) - len(l.lstrip())] else l
                     for l in src.split('\n'))


def convert(src, name='<py2>'):
    """Python 2 source text -> Python 3 source text (cached)."""
    key = hashlib.sha1(src.encode('utf-8', 'surrogateescape')).hexdigest()
    path = os.path.join(CACHE, key + '.py')
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except OSError:
        pass
    out = _refactor(_detab(src), name)
    os.makedirs(CACHE, exist_ok=True)
    tmp = path + '.%d' % os.getpid()
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(out)
    os.replace(tmp, path)
    return out


# ---------------------------------------------------------------- semantics

def _py2div(a, b):
    if isinstance(a, int) and isinstance(b, int):
        return a // b
    return a / b


def _py2round(x, n=0):
    """Python 2 round(): halves away from zero, always a float."""
    m = 10.0 ** n
    y = abs(x) * m
    r = math.floor(y + 0.5)
    # x*m can land a hair under .5 in binary; Python 2 used the decimal repr
    if r - y > 0.5 - 1e-9 and repr(y).endswith('5'):
        r = math.floor(y) + 1
    return math.copysign(r / m, x)


_NUM = (int, float)


def _rank(x):
    """Python 2 ordering between unlike types: None < numbers < others by type name."""
    if x is None:
        return (0, '')
    if isinstance(x, _NUM):
        return (1, '')
    return (2, type(x).__name__)


def _cmp(a, b):
    try:
        if a < b:
            return -1
        if a > b:
            return 1
        return 0
    except TypeError:
        ra, rb = _rank(a), _rank(b)
        if ra == rb:
            ia, ib = id(a), id(b)
            return (ia > ib) - (ia < ib)
        return -1 if ra < rb else 1


def _lt(a, b):
    try:
        return a < b
    except TypeError:
        return _cmp(a, b) < 0


def _le(a, b):
    try:
        return a <= b
    except TypeError:
        return _cmp(a, b) <= 0


def _gt(a, b):
    try:
        return a > b
    except TypeError:
        return _cmp(a, b) > 0


def _ge(a, b):
    try:
        return a >= b
    except TypeError:
        return _cmp(a, b) >= 0


def _key(k):
    return functools.cmp_to_key(lambda a, b: _cmp(k(a), k(b))) if k else functools.cmp_to_key(_cmp)


def _sorted(it, cmp=None, key=None, reverse=False):
    if cmp is not None:
        k = functools.cmp_to_key(cmp if key is None else (lambda a, b: cmp(key(a), key(b))))
    else:
        k = _key(key)
    return sorted(it, key=k, reverse=reverse)


def _sort(lst, cmp=None, key=None, reverse=False):
    lst[:] = _sorted(lst, cmp, key, reverse)


def _minmax(f):
    def g(*args, **kw):
        if 'key' not in kw:
            try:
                return f(*args, **kw)
            except TypeError:
                pass
        k = kw.pop('key', None)
        return f(*args, key=_key(k), **kw)
    return g


_min, _max = _minmax(min), _minmax(max)


class _Py2Ops(ast.NodeTransformer):
    """'/' -> _py2div, ordering comparisons -> py2 cross-type rules,
    x.sort(cmp=...) -> _sort(x, ...)."""

    _CMP = {ast.Lt: '_lt', ast.LtE: '_le', ast.Gt: '_gt', ast.GtE: '_ge'}

    def _call(self, name, args, node, kw=()):
        return ast.copy_location(ast.Call(ast.Name(name, ast.Load()), args, list(kw)), node)

    def visit_BinOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Div):
            return self._call('_py2div', [node.left, node.right], node)
        return node

    def visit_AugAssign(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Div):
            load = _as_load(node.target)
            val = self._call('_py2div', [load, node.value], node)
            return ast.copy_location(ast.Assign([node.target], val), node)
        return node

    def visit_Compare(self, node):
        self.generic_visit(node)
        if not any(type(op) in self._CMP for op in node.ops):
            return node
        parts = []
        left = node.left
        for op, right in zip(node.ops, node.comparators):
            if type(op) in self._CMP:
                parts.append(self._call(self._CMP[type(op)], [left, right], node))
            else:
                parts.append(ast.copy_location(ast.Compare(left, [op], [right]), node))
            left = right
        if len(parts) == 1:
            return parts[0]
        return ast.copy_location(ast.BoolOp(ast.And(), parts), node)

    def visit_FunctionDef(self, node):
        """A StopIteration escaping a Python 2 generator just ends it."""
        self.generic_visit(node)
        if _is_generator(node):
            stop = ast.ExceptHandler(ast.Name('StopIteration', ast.Load()), None, [ast.Return(None)])
            node.body = [ast.Try(node.body, [stop], [], [])]
        return node

    def visit_Call(self, node):
        self.generic_visit(node)
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr == 'sort' and not node.args[1:]:
            return self._call('_sort', [f.value] + node.args, node, node.keywords)
        return node


def _is_generator(fn):
    todo = list(fn.body)
    while todo:
        n = todo.pop()
        if isinstance(n, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        todo.extend(ast.iter_child_nodes(n))
    return False


def _as_load(t):
    if isinstance(t, ast.Name):
        return ast.Name(t.id, ast.Load())
    if isinstance(t, ast.Attribute):
        return ast.Attribute(t.value, t.attr, ast.Load())
    if isinstance(t, ast.Subscript):
        return ast.Subscript(t.value, t.slice, ast.Load())
    raise SyntaxError('unsupported /= target')


def compile_py2(src, filename):
    # Python 2 accepted unknown escapes like '\.' silently; 3.12+ warns
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', SyntaxWarning)
        tree = ast.parse(convert(src, filename), filename)
    tree = ast.fix_missing_locations(_Py2Ops().visit(tree))
    return compile(tree, filename, 'exec', dont_inherit=True)


class _Unicode(str):
    pass


GLOBALS = {
    '_py2div': _py2div, '_lt': _lt, '_le': _le, '_gt': _gt, '_ge': _ge, '_sort': _sort,
    'round': _py2round, 'cmp': _cmp, 'sorted': _sorted, 'min': _min, 'max': _max,
    'long': int, 'unicode': str, 'basestring': str, 'xrange': range, 'unichr': chr,
    'reduce': functools.reduce, 'raw_input': input, 'file': open, 'intern': sys.intern,
    'apply': lambda f, a=(), k={}: f(*a, **k),
}


# ---------------------------------------------------------------- import

class _Loader(importlib.abc.Loader):
    def __init__(self, path):
        self.path = path

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        with open(self.path, encoding='latin-1') as f:
            src = f.read()
        code = compile_py2(src, self.path)
        module.__dict__.update(GLOBALS)
        module.__file__ = self.path
        exec(code, module.__dict__)


class _Finder(importlib.abc.MetaPathFinder):
    """Finds modules in the registered Python 2 directories."""

    def __init__(self):
        self.dirs = []

    def find_spec(self, name, path=None, target=None):
        if '.' in name and path is None:
            return None
        base = name.rpartition('.')[2]
        for d in (path or self.dirs):
            if d not in self.dirs and not any(d.startswith(x + os.sep) for x in self.dirs):
                continue
            pkg = os.path.join(d, base, '__init__.py')
            if os.path.isfile(pkg):
                return importlib.util.spec_from_file_location(
                    name, pkg, loader=_Loader(pkg), submodule_search_locations=[os.path.dirname(pkg)])
            mod = os.path.join(d, base + '.py')
            if os.path.isfile(mod):
                return importlib.util.spec_from_file_location(name, mod, loader=_Loader(mod))
        return None


finder = _Finder()
sys.meta_path.insert(0, finder)

# Python 2 code imports 'imp', which Python 3.12 removed. A stand-in with the
# commonly used calls, where the interpreter has none.
if importlib.util.find_spec('imp') is None:
    import types
    _imp = types.ModuleType('imp')
    _imp.reload = importlib.reload
    _imp.new_module = types.ModuleType

    def _load_source(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    _imp.load_source = _load_source
    sys.modules['imp'] = _imp


def load_package(directory):
    """Import the PyCell package in 'directory' (its modules by bare name).
    Modules a previous package loaded under the same names are dropped
    first, as each package carries its own copies of shared helpers."""
    directory = os.path.abspath(directory)
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, '__file__', None) or ''
        if any(f.startswith(d + os.sep) for d in finder.dirs):
            del sys.modules[name]
    finder.dirs[:] = [directory]
    # The package's __init__ is loaded under a private name: inside it, a
    # bare "import <package name>" means a sibling module of that name
    # (Python 2 implicit relative import), as in pkg/pkg.py.
    name = '_py2pkg_' + os.path.basename(directory)
    init = os.path.join(directory, '__init__.py')
    spec = importlib.util.spec_from_file_location(name, init, loader=_Loader(init),
                                                  submodule_search_locations=[directory])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod
