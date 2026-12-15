#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""DloGen (the PyCell generator base class), parameters, and generation
of masters: a PCell evaluated for one set of parameters.

generate(lib, cell, view, params) runs a PyCell's defineParamSpecs,
setupParams, genTopology, sizeDevices and genLayout with the generator
current, and returns it holding its components.
"""

import os
import sys

from .geo import Box, Point, Transform, Orientation, Location, Direction, _d, _u, _units, _half_ceil
from .comps import Grouping, Pin, Term, Net, Rect, ShapeFilter, _ALL, _sf
from .tech import Lib, Tech

__all__ = ['FailAction', 'DloGen', 'VersionedDloGen', 'ParamArray', 'ParamSpecArray', 'ParamSpec',
           'ChoiceConstraint', 'RangeConstraint', 'StepConstraint', 'NumericStepConstraint',
           'Log', 'Unique', 'Numeric', 'EvalText', 'generate', 'PcellError']


class PcellError(Exception):
    pass


# ------------------------------------------------------------------ params

class ParamArray(dict):
    """PyCell parameter values (dict, also readable as attributes)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)

    def __getattr__(self, n):
        try:
            return self[n]
        except KeyError:
            raise AttributeError(n)

    def has_key(self, k):
        return k in self

    def iteritems(self):
        return iter(self.items())

    def iterkeys(self):
        return iter(self.keys())

    def itervalues(self):
        return iter(self.values())

    def add(self, k, v):
        self[k] = v

    def set(self, k, v):
        self[k] = v

    def remove(self, k):
        del self[k]

    def reset(self):
        self.clear()


class ParamSpec:
    def __init__(self, name, default, description='', constraint=None):
        self.name, self.defaultValue, self.description, self.constraint = name, default, description, constraint
        self.default = default


class ParamSpecArray(dict):
    """Parameter specifications; specs(name, default, description, constraint)."""

    def __init__(self, tech=None, **kw):
        super().__init__()
        self._tech = tech
        self._order = []
        for k, v in kw.items():
            self(k, v)

    def __call__(self, name, default, description='', constraint=None):
        if name not in self:
            self._order.append(name)
        self[name] = ParamSpec(name, default, description, constraint)

    def has_key(self, k):
        return k in self

    def getTech(self):
        return self._tech

    tech = property(getTech)

    def remove(self, k):
        del self[k]
        self._order.remove(k)

    def defaults(self):
        return ParamArray((k, self[k].defaultValue) for k in self._order)


class ChoiceConstraint(list):
    def __init__(self, choices=(), action=None):
        super().__init__(choices)
        self.action = action


class RangeConstraint:
    def __init__(self, low=None, high=None, action=None):
        self.low, self.high, self.action = low, high, action


class StepConstraint:
    def __init__(self, step=None, start=None, limit=None, action=None):
        self.step, self.start, self.limit, self.action = step, start, limit, action


NumericStepConstraint = StepConstraint


class FailAction:
    REJECT, USE_DEFAULT = 0, 1


# ------------------------------------------------------------------ misc API

class Log:
    level = 0

    @staticmethod
    def debug(*a, **k): pass
    @staticmethod
    def info(*a, **k): pass
    @staticmethod
    def warn(*a, **k): print('warning:', *a, file=sys.stderr)
    warning = warn
    @staticmethod
    def error(*a, **k): print('error:', *a, file=sys.stderr)
    @staticmethod
    def fatal(*a, **k): raise PcellError(' '.join(map(str, a)))


class Unique:
    _n = {}

    @staticmethod
    def Name(prefix='u'):
        n = Unique._n.get(prefix, 0)
        Unique._n[prefix] = n + 1
        return '%s%d' % (prefix, n)

    name = Name


class Numeric(float):
    """A number written with an SI scale suffix ('5u', '0.5n'), valued in
    base units (Numeric('5u') == 5e-6)."""
    scale_factors = {'T': 1e12, 'G': 1e9, 'M': 1e6, 'K': 1e3, 'k': 1e3, '%': 1e-2, 'm': 1e-3,
                     'u': 1e-6, 'n': 1e-9, 'p': 1e-12, 'f': 1e-15, 'a': 1e-18}

    def __new__(cls, v=0.0):
        if isinstance(v, str):
            t = v.strip()
            if t and t[-1] in cls.scale_factors:
                x = float(t[:-1]) * cls.scale_factors[t[-1]]
            else:
                x = float(t)
            o = super().__new__(cls, x)
            o._str = t
            return o
        o = super().__new__(cls, float(v))
        o._str = repr(float(v)) if not isinstance(v, int) else str(v)
        return o

    def __repr__(self):
        return 'Numeric(%r)' % self._str

    def scaleFactor(self):
        t = self._str
        return self.scale_factors.get(t[-1], 1.0) if t else 1.0

    @staticmethod
    def isEqual(a, b):
        return abs(a - b) < 1e-9


class EvalText:
    def __init__(self, *a, **k):
        self.args = a


# ------------------------------------------------------------------ DloGen

class DloGen:
    """Base class of PyCell generators."""

    _stack = []

    # The framework creates generator objects; PyCell classes do not take
    # constructor arguments.
    def _init(self, lib, cell, view):
        self._lib = lib
        self._libname = lib.getName()
        self._cell = cell
        self._view = view
        self._comps = []
        self._terms = {}
        self._nets = {}
        self._pins = {}
        self._props = {}
        self._names = {}
        self.tech = lib.getTech()
        self.params = None
        self._is_master = True

    # -- current generator
    @staticmethod
    def currentDloGen():
        return DloGen._stack[-1] if DloGen._stack else None

    def _push(self):
        DloGen._stack.append(self)

    def _pop(self):
        DloGen._stack.pop()

    # -- identity
    def getName(self):
        return '%s/%s/%s' % (self._libname, self._cell, self._view)

    def getLib(self):
        return self._lib

    def getTech(self):
        return self.tech

    def getViewType(self):
        return 'maskLayout'

    def getProps(self):
        return self._props

    props = property(getProps)

    def isSuperMaster(self):
        return False

    def isSubMaster(self):
        return True

    def exists(self):
        return True

    # -- virtual methods
    @classmethod
    def defineParamSpecs(cls, specs):
        pass

    def setupParams(self, params):
        pass

    def genTopology(self):
        pass

    def sizeDevices(self):
        pass

    def genLayout(self):
        pass

    def save(self):
        pass

    saveAs = save

    # -- units
    def uu2dbu(self, v):
        return _d(v)

    def dbu2uu(self, v):
        return _u(int(v))

    def uu2dbuArea(self, v):
        return self.tech.uu2dbuArea(v)

    def dbu2uuArea(self, v):
        return self.tech.dbu2uuArea(v)

    # -- components
    def _add_comp(self, c):
        self._comps.append(c)

    def _remove_comp(self, c):
        try:
            self._comps.remove(c)
        except ValueError:
            pass

    def getComps(self):
        return [c for c in self._comps if c._owner is None]

    def getComp(self, i):
        return self.getComps()[i]

    def getLeafComps(self):
        from .comps import Grouping as G
        return [c for c in self._comps if not isinstance(c, G)]

    def getDerivedComps(self):
        return []

    def findComp(self, name=''):
        for c in self._comps:
            if not name or c._name == name:
                return c
        return None

    def findCompRef(self, name):
        """A component inside an instance, by hierarchical name
        'inst/sub/shape' (array members as 'arr[row,col]')."""
        from .comps import PhysicalCompRef, InstanceArray, Instance
        parts = name.split('/')
        if len(parts) < 2:
            return None
        chain = []
        gen = self
        for i, part in enumerate(parts):
            idx = None
            base = part
            if part.endswith(']') and '[' in part:
                base, _, rest = part.partition('[')
                idx = tuple(int(x) for x in rest[:-1].split(','))
            comp = gen.findComp(base) if base else None
            if comp is None:
                return None
            if i == len(parts) - 1:
                return PhysicalCompRef(name, chain, comp)
            if not isinstance(comp, Instance):
                return None
            if isinstance(comp, InstanceArray) and idx is None:
                idx = (0, 0)
            chain.append((comp, idx))
            gen = comp._master
        return None

    def getBBox(self, filter=_ALL):
        b = Box()
        filter = _sf(filter)
        for c in self.getLeafComps():
            cb = c.getBBox(filter)
            if not cb.isInverted():
                b.merge(cb)
        return b

    def makeGrouping(self, name=''):
        return Grouping(name, self.getComps())

    def _uname(self, prefix):
        n = self._names.get(prefix, 0)
        self._names[prefix] = n + 1
        return '%s%d' % (prefix, n)

    makeCompName = makeNetName = makePinName = makeTermName = _uname

    def _move_all(self, t):
        for c in self.getComps():
            c._transform(t)
        return self

    def transform(self, t):
        return self._move_all(t)

    def moveBy(self, dx, dy):
        return self._move_all(Transform._db(_d(dx), _d(dy), Orientation.R0))

    def moveTowards(self, d, dist):
        dd = _d(dist)
        n = d._bits()
        return self._move_all(Transform._db(dd if n & 2 else -dd if n & 8 else 0,
                                            dd if n & 1 else -dd if n & 4 else 0, Orientation.R0))

    def moveTo(self, p, loc=None, filter=_ALL):
        b = self.getBBox(filter)
        x2, y2 = b._loc2(loc if loc is not None else Location.CENTER_CENTER)
        return self._move_all(Transform._db(_half_ceil(2 * p._x - x2), _half_ceil(2 * p._y - y2), Orientation.R0))

    def setOrigin(self, p):
        return self._move_all(Transform._db(-p._x, -p._y, Orientation.R0))

    def mirrorX(self, y=0):
        return self._move_all(Transform.mirrorX(y))

    def mirrorY(self, x=0):
        return self._move_all(Transform.mirrorY(x))

    def rotate90(self, origin=None):
        return self._move_all(Transform.rotate90(origin))

    def rotate180(self, origin=None):
        return self._move_all(Transform.rotate180(origin))

    def rotate270(self, origin=None):
        return self._move_all(Transform.rotate270(origin))

    # -- connectivity
    def _net(self, name):
        return self._nets.get(name) or Net(name)

    def addTerm(self, name, termType=None):
        from .geo import TermType
        names = name if isinstance(name, (list, tuple)) else [name]
        out = [self._terms.get(n) or Term(n, termType or TermType.INPUT_OUTPUT) for n in names]
        return out if isinstance(name, (list, tuple)) else out[0]

    def addPin(self, pinName, termName, box, layer):
        self.addTerm(termName)
        layers = layer if isinstance(layer, (list, tuple)) else [layer]
        p = Pin(pinName, termName)
        for l in layers:
            p.addShape(Rect(l, box))
        return p

    def getTerms(self):
        return list(self._terms.values())

    def getNets(self):
        return list(self._nets.values())

    def getPins(self):
        return list(self._pins.values())

    def getTermOrder(self):
        return list(self._terms)

    def setTermOrder(self, order):
        self._terms = {k: self._terms[k] for k in order if k in self._terms} | self._terms

    # -- sub-masters
    def _master(self, lib, cell, view, params):
        return _master_for(lib, cell, view, params)

    # -- regression helper
    @staticmethod
    def withNewDlo(callback, lname, cname, vname='layout'):
        lib = Lib.open(lname)
        g = DloGen.__new__(DloGen)
        g._init(lib, cname, vname or 'layout')
        g._push()
        try:
            callback(g)
        finally:
            g._pop()
        return g

    @classmethod
    def generate(cls, *a, **k):
        raise NotImplementedError


class VersionedDloGen(DloGen):
    pass


def _current_grid():
    g = DloGen.currentDloGen()
    return g.tech.getGridResolution() if g else 0.001


# ------------------------------------------------------------------ masters

_masters = {}


def _key(params):
    def v(x):
        if isinstance(x, (list, tuple)):
            return tuple(v(y) for y in x)
        if isinstance(x, dict):
            return tuple(sorted((k, v(y)) for k, y in x.items()))
        try:
            hash(x)
            return x
        except TypeError:
            return repr(x)
    return tuple(sorted((k, v(x)) for k, x in params.items()))


def _master_for(libname, cell, view, params):
    key = (libname, cell, view, _key(params))
    m = _masters.get(key)
    if m is None:
        m = _masters[key] = generate(libname, cell, view, params)
    return m


def _coerce(default, v):
    """A list-valued parameter given as a string takes its whitespace-
    separated numbers, typed like the default's elements."""
    if isinstance(default, list) and isinstance(v, str):
        conv = type(default[0]) if default and isinstance(default[0], (int, float)) else int
        return [conv(x) for x in v.split()]
    return v


def param_specs(libname, cell, view='layout'):
    """The ParamSpecArray of a PyCell."""
    lib = Lib.open(libname)
    cls = lib._pcell(cell, view)
    if cls is None:
        _load_pcell(lib, cell, view)
        cls = lib._pcell(cell, view)
    g = cls.__new__(cls)
    DloGen._init(g, lib, cell, view)
    g._push()
    try:
        specs = ParamSpecArray(lib.getTech())
        cls.defineParamSpecs(specs)
    finally:
        g._pop()
    return specs


def generate(libname, cell, view='layout', params=None):
    """Evaluate a PyCell; returns the generator holding the layout."""
    lib = Lib.open(libname)
    cls = lib._pcell(cell, view)
    if cls is None:
        _load_pcell(lib, cell, view)
        cls = lib._pcell(cell, view)
    if cls is None:
        raise PcellError('%s/%s/%s is not a PyCell' % (libname, cell, view))
    g = cls.__new__(cls)
    DloGen._init(g, lib, cell, view)
    g._push()
    try:
        specs = ParamSpecArray(lib.getTech())
        cls.defineParamSpecs(specs)
        p = specs.defaults()
        for k, v in (params or {}).items():
            p[k] = _coerce(p.get(k), v)
        g.params = p
        g.setupParams(p)
        g.genTopology()
        g.sizeDevices()
        g.genLayout()
    finally:
        g._pop()
    return g


# ------------------------------------------------------------------ code packages

_package_dirs = {}      # libname -> [directories holding PyCell packages]


def add_package_dir(libname, directory):
    _package_dirs.setdefault(libname, []).append(os.path.abspath(directory))


def _package_for(libname, cell):
    """The package directory defining cell: <dir>/<cell>/__init__.py, or a
    package whose __init__ names the cell."""
    dirs = _package_dirs.get(libname, [])
    for d in dirs:
        p = os.path.join(d, cell)
        if os.path.isfile(os.path.join(p, '__init__.py')):
            return p
    quoted = ('"%s"' % cell, "'%s'" % cell)
    for d in dirs:
        for name in sorted(os.listdir(d)):
            f = os.path.join(d, name, '__init__.py')
            if os.path.isfile(f):
                with open(f, encoding='latin-1') as fh:
                    s = fh.read()
                if any(q in s for q in quoted):
                    return os.path.join(d, name)
    return None


def _load_pcell(lib, cell, view):
    import py2load
    pkg = _package_for(lib.getName(), cell)
    if pkg is None:
        return
    mod = py2load.load_package(pkg)
    g = DloGen.__new__(DloGen)
    g._init(lib, cell, view)
    g._push()
    try:
        mod.definePcells(lib)
    finally:
        g._pop()
