#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Integration helpers of the PyCell API: abutment and stretch-handle
properties (no geometry), parameter renaming, bounding-box comparators."""

import functools


def isEven(x):
    return x % 2 == 0


def isOdd(x):
    return x % 2 == 1


def reverseDict(d):
    return {v: k for k, v in d.items()}


def renameParams(original, new, paramNames):
    for k in original:
        new[paramNames[k]] = original[k]


class Dictionary(dict):
    """A dict whose entries can also be read and written as attributes."""

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k)

    def __setattr__(self, k, v):
        self[k] = v

    def __delattr__(self, k):
        del self[k]

    def has_key(self, k):
        return k in self

    def iteritems(self):
        return iter(self.items())

    def iterkeys(self):
        return iter(self.keys())

    def itervalues(self):
        return iter(self.values())


def _edge(c, anchor):
    b = c.getBBox()
    return {'left': b._l, 'right': b._r, 'bottom': b._b, 'top': b._t,
            'centerX': b._l + b._r, 'centerY': b._b + b._t}[anchor]


def _cmp(anchor, sign):
    def f(a, b):
        x, y = _edge(a, anchor), _edge(b, anchor)
        return sign * ((x > y) - (x < y))
    return staticmethod(f)


class Compare:
    """Comparators of component bounding boxes, for list.sort(cmp)."""
    cmpLeftAscend = _cmp('left', 1)
    cmpCenterXAscend = _cmp('centerX', 1)
    cmpRightAscend = _cmp('right', 1)
    cmpTopAscend = _cmp('top', 1)
    cmpCenterYAscend = _cmp('centerY', 1)
    cmpBottomAscend = _cmp('bottom', 1)
    cmpLeftDescend = _cmp('left', -1)
    cmpCenterXDescend = _cmp('centerX', -1)
    cmpRightDescend = _cmp('right', -1)
    cmpTopDescend = _cmp('top', -1)
    cmpCenterYDescend = _cmp('centerY', -1)
    cmpBottomDescend = _cmp('bottom', -1)

    @staticmethod
    def choose(anchor, order):
        if order not in ('ascend', 'descend'):
            raise ValueError('Argument order must be one of:  ascend, descend.')
        name = 'cmp%s%s' % (anchor[0].upper() + anchor[1:], 'Ascend' if order == 'ascend' else 'Descend')
        return getattr(Compare, name)


def _prop(shape, name, value):
    shape.getProps()[name] = value


def stretchHandle(shape, name, parameter, location, direction, display='', minVal=0.0,
                  maxVal=10000.0, stretchType='relative', userSnap='0.005', userScale='1.0',
                  hasUnits='auto', key=None, **kw):
    """Stretch handles are a Virtuoso editing aid: kept as a property."""
    _prop(shape, 'cniStretch', (name, parameter, str(location), str(direction)))


def stretchHandleCustom(shape, name, parameter, location, direction, display='', **kw):
    _prop(shape, 'cniStretch', (name, parameter, str(location), str(direction)))


def autoAbutment(shape, pinSize, directions, abutClass, *args, **kw):
    """Abutment descriptions are a Virtuoso editing aid: kept as a property."""
    _prop(shape, 'cniAbut', (abutClass, [str(d) for d in directions]))
