#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Technology and library access for the PyCell API: Layer, Tech, Lib,
cell properties (PropSet, AppVal), rules.

Libraries are OpenAccess directories read with Pill's oadb readers; the
technology is the tech.db of the library (or of its tech library).
"""

import os

from .geo import _units, _u, _d

__all__ = ['Layer', 'Tech', 'Lib', 'PropSet', 'AppVal', 'LayerMaterial', 'PhysicalRule',
           'Ruleset', 'DeviceContext', 'RulesetManager', 'DeviceContextManager',
           'LayerList', 'Dlo']

_UNSIGNED = 1 << 32

# Layers every OA technology inherits from the Cadence base technology
_SYSTEM_LAYERS = {
    'Row': 201, 'y0': 207, 'y1': 208, 'y2': 209, 'y3': 210, 'y4': 211, 'y5': 212, 'y6': 213,
    'y7': 214, 'y8': 215, 'y9': 216, 'designFlow': 217, 'stretch': 218, 'edgeLayer': 219,
    'changedLayer': 220, 'wire': 228, 'pin': 229, 'text': 230, 'device': 231, 'border': 232,
    'snap': 233, 'align': 234, 'prBoundary': 235, 'instance': 236, 'annotate': 237,
    'marker': 238, 'select': 239, 'grid': 251, 'axis': 252, 'hilite': 253, 'background': 254,
}


# Purposes every OA technology inherits from the Cadence base technology
_SYSTEM_PURPOSES = dict([('drawing%d' % i, 240 + i) for i in range(1, 10)] + [
    ('pin', 251), ('net', 253), ('label', 237), ('boundary', 250), ('fillOPC', 232),
    ('track', 229), ('blockage', 230), ('grid', 231), ('warning', 234), ('error', 239),
    ('tool0', 236), ('tool1', 235), ('cell', 254), ('fatal', 223), ('critical', 224),
    ('soCritical', 225), ('soError', 226), ('ackWarn', 227), ('info', 228)])


class _SysLayer:
    def __init__(self, name, number):
        self.name, self.number = name, number
        self.material, self.mask = 'other', None


class LayerMaterial:
    class _M:
        def __init__(self, n):
            self.n = n

        def __repr__(self):
            return 'LayerMaterial.%s' % self.n

        def __eq__(self, o):
            return isinstance(o, LayerMaterial._M) and o.n == self.n

        def __hash__(self):
            return hash(self.n)


for _m in ('OTHER', 'NWELL', 'PWELL', 'NDIFF', 'PDIFF', 'NIMPLANT', 'PIMPLANT', 'POLY',
           'CUT', 'METAL', 'CONTACTLESSMETAL', 'DIFF', 'RECOGNITION', 'PASSIVATIONCUT'):
    setattr(LayerMaterial, _m, LayerMaterial._M(_m))

_MATERIAL = {'nWell': 'NWELL', 'pWell': 'PWELL', 'nDiff': 'NDIFF', 'pDiff': 'PDIFF',
             'nImplant': 'NIMPLANT', 'pImplant': 'PIMPLANT', 'poly': 'POLY', 'cut': 'CUT',
             'metal': 'METAL', 'contactlessMetal': 'CONTACTLESSMETAL', 'diff': 'DIFF',
             'recognition': 'RECOGNITION', 'passivationCut': 'PASSIVATIONCUT'}


class Layer:
    """A layer-purpose pair, compared by names."""
    __slots__ = ('_layer', '_purpose')

    def __init__(self, layerName, purposeName='drawing'):
        if isinstance(layerName, Layer):
            layerName, purposeName = layerName._layer, layerName._purpose
        t = Tech._current()
        if t is not None:
            t._check(layerName, purposeName)
        self._layer = layerName
        self._purpose = purposeName or 'drawing'

    def getLayerName(self): return self._layer
    def getPurposeName(self): return self._purpose
    name = property(getLayerName)
    purposeName = property(getPurposeName)

    def getLayerNumber(self):
        return Tech._current()._layer_number(self._layer)

    def getPurposeNumber(self):
        return Tech._current()._purpose_number(self._purpose)

    number = property(getLayerNumber)
    purposeNumber = property(getPurposeNumber)

    def getMaterial(self):
        return Tech._current()._material(self._layer)

    def isMaskLayer(self):
        return Tech._current()._is_mask(self._layer)

    def getGridResolution(self):
        return Tech._current().getGridResolution()

    def isAbove(self, other):
        t = Tech._current()
        return t._mask_number(self._layer) > t._mask_number(other._layer)

    def getLayerAbove(self):
        return Tech._current()._neighbour(self, +1)

    def getLayerBelow(self):
        return Tech._current()._neighbour(self, -1)

    def __eq__(self, o):
        return isinstance(o, Layer) and o._layer == self._layer and o._purpose == self._purpose

    def __ne__(self, o):
        return not self.__eq__(o)

    def __hash__(self):
        return hash((self._layer, self._purpose))

    def __lt__(self, o):
        return (self.getLayerNumber(), self.getPurposeNumber()) < (o.getLayerNumber(), o.getPurposeNumber())

    def __repr__(self):
        if self._purpose == 'drawing':
            return 'Layer(%r)' % self._layer
        return 'Layer(%r, %r)' % (self._layer, self._purpose)

    __str__ = __repr__


class LayerList(list):
    pass


class AppVal(tuple):
    """An application property value: (type name, data)."""

    def __new__(cls, app_type, data):
        return super().__new__(cls, (app_type, data))

    def __repr__(self):
        return 'AppVal(%r, %r)' % tuple(self)


class PropSet(dict):
    """A property bag (dict-like)."""


class PhysicalRule:
    def __init__(self, name, value, layers=()):
        self.name, self.value, self.layers = name, value, layers

    def getValue(self):
        return self.value

    def __float__(self):
        return float(self.value)

    def __repr__(self):
        return 'PhysicalRule with value %s' % (self.value,)


class Ruleset:
    def __init__(self, name):
        self._name = name

    def getName(self):
        return self._name

    def __repr__(self):
        return 'Ruleset %r' % self._name


class DeviceContext:
    def __init__(self, name):
        self._name = name

    def getName(self):
        return self._name


class RulesetManager:
    pass


class DeviceContextManager:
    pass


# ------------------------------------------------------------------ Tech

class Tech:
    """A technology: the OA tech.db of a library."""

    _by_path = {}
    _stack = []

    def __init__(self, path):
        from oadb.tech import TechDB
        self._path = path
        self._db = TechDB(path)
        self._dbu = self._db.dbu_per_uu() or 1000
        self._layers = {}
        for l in self._db.layers():
            self._layers.setdefault(l.name, l)
        for n, num in _SYSTEM_LAYERS.items():
            self._layers.setdefault(n, _SysLayer(n, num))
        self._purposes = {}
        for p in self._db.purposes():
            self._purposes.setdefault(p.name if p.name is not None else 'drawing', p.number)
        for n, num in _SYSTEM_PURPOSES.items():
            self._purposes.setdefault(n, num)
        self._grid = None

    @classmethod
    def _for(cls, path):
        t = cls._by_path.get(path)
        if t is None:
            t = cls._by_path[path] = Tech(path)
        return t

    @staticmethod
    def _current():
        from .gen import DloGen
        g = DloGen.currentDloGen()
        if g is not None:
            return g.tech
        return Tech._stack[-1] if Tech._stack else None

    @staticmethod
    def get(name=None):
        t = Tech._current()
        if t is None:
            raise RuntimeError('no technology')
        return t

    # -- layers
    def _check(self, layer, purpose):
        if layer not in self._layers:
            raise RuntimeError('(CN) layer %r is not defined in the technology' % layer)
        if (purpose or 'drawing') not in self._purposes:
            raise RuntimeError('(CN) purpose %r is not defined in the technology' % purpose)

    def getLayer(self, layerName, purposeName='drawing'):
        if not isinstance(layerName, str):
            raise TypeError('layer name must be a string')
        return Layer(layerName, purposeName)

    def _layer_number(self, name):
        return self._layers[name].number

    def _purpose_number(self, name):
        n = self._purposes[name]
        return n % _UNSIGNED

    def _material(self, name):
        m = self._layers[name].material
        return getattr(LayerMaterial, _MATERIAL.get(m, 'OTHER'))

    def _is_mask(self, name):
        l = self._layers[name]
        return getattr(l, 'mask', None) is not None or self._material(name) != LayerMaterial.OTHER

    def _mask_number(self, name):
        m = getattr(self._layers[name], 'mask', None)
        return m if m is not None else -1

    def _neighbour(self, layer, step):
        ordered = sorted((l for l in self._layers.values() if getattr(l, 'mask', None) is not None),
                         key=lambda l: l.mask)
        names = [l.name for l in ordered]
        if layer._layer not in names:
            return None
        i = names.index(layer._layer) + step
        return Layer(names[i]) if 0 <= i < len(names) else None

    def getSantanaLayerNames(self):
        return list(self._layers)

    def getSantanaPurposeNames(self):
        return list(self._purposes)

    # -- units and grid
    def uu2dbu(self, v):
        return _d(v)

    def dbu2uu(self, v):
        return _u(int(v))

    def uu2dbuArea(self, v):
        return int(round(float(v) * self._dbu * self._dbu))

    def dbu2uuArea(self, v):
        return v / (self._dbu * self._dbu)

    def getUserUnits(self):
        return 'micron'

    def getGridResolution(self):
        if self._grid is None:
            self._grid = self._mfg_grid()
        return self._grid

    def _mfg_grid(self):
        try:
            for c in self._db.constraints():
                if c.name == 'minManufacturingGrid':
                    return float(c.value[1])
        except Exception:
            pass
        return 0.005

    # -- rules
    def _rules(self):
        if not hasattr(self, '_rule_cache'):
            try:
                self._rule_cache = self._db.constraints()
            except Exception:
                self._rule_cache = []
        return self._rule_cache

    def _find_rule(self, name, l1=None, l2=None):
        want = tuple(self._layer_number(l._layer) for l in (l1, l2) if l is not None)
        for c in self._rules():
            if c.name == name and tuple(c.layers) == want:
                return c
        return None

    def physicalRuleExists(self, name, layer1=None, layer2=None, ruleset=None):
        return self._find_rule(name, layer1, layer2) is not None

    def getPhysicalRule(self, name, layer1=None, layer2=None, ruleset=None):
        c = self._find_rule(name, layer1, layer2)
        if c is None:
            raise RuntimeError('(CN) rule %r not found' % name)
        v = c.value[1]
        if isinstance(v, int):
            v = _u(v)
        return PhysicalRule(name, v)

    def getRulesets(self):
        return [Ruleset('default')]

    def getActiveRuleset(self):
        return Ruleset('default')

    activeRuleset = property(getActiveRuleset)

    def getDeviceContexts(self):
        return []

    def getActiveDeviceContext(self):
        return None

    def rulesetExists(self, name):
        return name == 'default'

    def deviceContextExists(self, name):
        return False

    def getName(self):
        return os.path.basename(os.path.dirname(self._path))


# ------------------------------------------------------------------ Lib

class Lib:
    """An OA library directory. Lib.define(name, path) registers one;
    tech libraries are found through the 'techLibName' property or a
    tech.db in the library."""

    _paths = {}
    _open = {}

    def __init__(self, name, path):
        self._name = name
        self._path = path
        self._pcells = {}
        self._tech = None
        self._extra = []          # more directories for cell properties

    @classmethod
    def define(cls, name, path, techlib=None, extra=()):
        cls._paths[name] = (os.path.abspath(path), techlib, list(extra))
        cls._open.pop(name, None)

    @classmethod
    def open(cls, name, path=''):
        lib = cls._open.get(name)
        if lib is None:
            if name not in cls._paths:
                if path:
                    cls.define(name, path)
                else:
                    raise RuntimeError('(OA) library %r is not defined' % name)
            p, techlib, extra = cls._paths[name]
            lib = cls._open[name] = Lib(name, p)
            lib._techlib = techlib
            lib._extra = extra
        return lib

    def getName(self):
        return self._name

    def getPath(self):
        return self._path

    def close(self):
        pass

    def getTechLibName(self):
        return self._techlib or self._name

    def getTech(self):
        if self._tech is None:
            path = os.path.join(self._path, 'tech.db')
            if not os.path.exists(path) and self._techlib:
                path = os.path.join(Lib.open(self._techlib)._path, 'tech.db')
            self._tech = Tech._for(path)
            _units.dbu = self._tech._dbu
        return self._tech

    tech = property(getTech)

    def _dm(self, cell=None, view=None):
        parts = [p for p in (cell, view) if p]
        for d in [self._path] + self._extra:
            f = os.path.join(d, *parts, 'data.dm')
            if os.path.exists(f):
                return f
        return None

    def getProps(self, cellName=None, viewName=None, readonly=True):
        from oadb.dm import DMData
        f = self._dm(cellName, viewName)
        if f is None:
            if cellName:
                raise RuntimeError("(OA) Open of DMData failed - database file 'DMData; does not exist on disk.")
            return PropSet()
        out = PropSet()
        for p in DMData(f).props():
            out[p.name] = _prop_value(p)
        return out

    props = property(getProps)

    def definePcell(self, cls, cellName, viewName='layout', viewType=None):
        self._pcells[(cellName, viewName)] = cls

    def _pcell(self, cell, view):
        return self._pcells.get((cell, view))


def _prop_value(p):
    if p.type == 'StringProp':
        return p.value
    if p.type == 'DoubleProp':
        return p.value
    if p.type == 'AppProp':
        v = p.value
        if v.app_type in ('ILList', 'ILExpr'):
            return AppVal(v.app_type, v.text)
        return AppVal(v.app_type, v.data)
    if p.type == 'HierProp':
        return PropSet((c.name, _prop_value(c)) for c in p.children)
    if isinstance(p.value, tuple) and p.value and p.value[0] == 'raw':
        return _raw_prop(p)
    return p.value


def _raw_prop(p):
    # boolean props (class 0x0?) come out raw: the row index is the value
    return bool(p.value[2])


class Dlo:
    def __init__(self, libName, cellName, viewName='layout', viewType=None, mode='r', params=None):
        from .gen import _master_for
        self._m = _master_for(libName, cellName, viewName or 'layout', params or {})

    def getBBox(self, filter=None):
        return self._m.getBBox(filter)
