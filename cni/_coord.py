#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Integer coordinates (iCoord, iPoint, iBox) in database units.

A pure-Python stand-in for the native coordinate module that iPDK PyCell
code imports (as _coord_<platform>). Values are integers in database units
(1e6 per micron); arithmetic and rounding follow the native module, which
was characterised by probing it.
"""

import math

ROUND_HALF_UP, ROUND_CEILING, ROUND_FLOOR = 0, 1, 2
USER_UNIT, DB_UNIT = 0, 1

_types = {}


def setCniPointType(t): _types['Point'] = t
def setCniBoxType(t): _types['Box'] = t
def setCniLocationType(t): _types['Location'] = t
def setCniDirectionType(t): _types['Direction'] = t
def printLocationEnum(*a): pass
def printDirectionEnum(*a): pass


def _round(x):
    """Halves away from zero."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def _idiv(a, b):
    """C integer division (toward zero)."""
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _py2cmp_rank(o):
    if o is None:
        return (0, '')
    if isinstance(o, (int, float)):
        return (1, '')
    return (2, type(o).__module__ + '.' + type(o).__name__)


_MY_RANK = (2, 'coord.iCoord')


def _ename(e):
    if isinstance(e, str):
        return e
    n = getattr(e, 'name', None)
    return n if isinstance(n, str) else str(e).rpartition('.')[2]


class iCoord:
    """iCoord(x[, DB_UNIT]) -> iPDK coord object"""
    __slots__ = ('_db_value',)
    _du_per_uu = 1000000
    _grid = 5000

    def __init__(self, value=0, unit_type=USER_UNIT):
        if isinstance(value, iCoord):
            self._db_value = value._db_value
        elif unit_type == DB_UNIT:
            if isinstance(value, int):
                self._db_value = int(value)
            else:
                raise TypeError("Can't initialize iCoord() in DB_UNIT from %s" % type(value).__name__)
        elif isinstance(value, int):
            self._db_value = int(value) * self._du_per_uu
        elif isinstance(value, float):
            self._db_value = _round(value * self._du_per_uu)
        elif isinstance(value, str):
            try:
                f = float(value)
            except ValueError:
                raise TypeError("Can't initialize iCoord() from str:'%s'" % value)
            self._db_value = _round(f * self._du_per_uu)
        else:
            raise TypeError("Can't initialize iCoord() from %s:'%s'" % (type(value).__name__, value))

    @classmethod
    def _db(cls, v):
        c = cls.__new__(cls)
        c._db_value = int(v)
        return c

    # ---- class-level grid
    @staticmethod
    def defineGrid(grid, uu_per_du=1000000):
        if uu_per_du <= 0 or 10 ** round(math.log10(uu_per_du)) != uu_per_du:
            raise ValueError('units per micron must be a power of 10')
        iCoord._du_per_uu = int(uu_per_du)
        iCoord._grid = _round(float(grid) * uu_per_du)

    @staticmethod
    def grid():
        return iCoord._db(iCoord._grid)

    # ---- conversions
    def toFloat(self):
        return self._db_value / self._du_per_uu

    __float__ = toFloat

    def toInt(self):
        return _round(self._db_value / self._du_per_uu)

    __int__ = __index__ = toLong = toInt

    def __bool__(self):
        return self._db_value != 0

    def __hash__(self):
        return hash(self._db_value)

    def __repr__(self):
        return 'iCoord(%d)' % self._db_value

    def __str__(self):
        return 'iCoord(%f)' % self.toFloat()

    # ---- comparison (Python 2 rules against other types)
    def _cmp(self, o):
        if isinstance(o, iCoord):
            a, b = self._db_value, o._db_value
            return (a > b) - (a < b)
        # as the native type compares once the cni types are registered
        return 1 if o is None else -1

    def __eq__(self, o): return isinstance(o, iCoord) and self._db_value == o._db_value
    def __ne__(self, o): return not self.__eq__(o)
    def __lt__(self, o): return self._cmp(o) < 0
    def __le__(self, o): return self._cmp(o) <= 0
    def __gt__(self, o): return self._cmp(o) > 0
    def __ge__(self, o): return self._cmp(o) >= 0

    def max(self, o):
        if not isinstance(o, iCoord):
            raise TypeError("unsupported operation max:'float' and 'float'")
        return iCoord._db(max(self._db_value, o._db_value))

    def min(self, o):
        if not isinstance(o, iCoord):
            raise TypeError("unsupported operation min:'float' and 'float'")
        return iCoord._db(min(self._db_value, o._db_value))

    # ---- arithmetic
    def _bad(self, op, o):
        return TypeError("unsupported operand type(s) for %s:'coord.iCoord' and '%s'" % (op, type(o).__name__))

    def __add__(self, o):
        if isinstance(o, iCoord):
            return iCoord._db(self._db_value + o._db_value)
        raise self._bad('+', o)

    def __radd__(self, o):
        raise TypeError("unsupported operand type(s) for +:'%s' and 'coord.iCoord'" % type(o).__name__)

    def __sub__(self, o):
        if isinstance(o, iCoord):
            return iCoord._db(self._db_value - o._db_value)
        raise self._bad('-', o)

    def __rsub__(self, o):
        raise TypeError("unsupported operand type(s) for -:'%s' and 'coord.iCoord'" % type(o).__name__)

    def __mul__(self, o):
        if isinstance(o, iCoord):
            return iCoord._db(_idiv(self._db_value * o._db_value, self._du_per_uu))
        if type(o) is int:
            return iCoord._db(self._db_value * o)
        raise self._bad('*', o)

    __rmul__ = __mul__

    def __truediv__(self, o):
        if isinstance(o, iCoord):
            return self._db_value // o._db_value
        raise self._bad('/', o)

    __floordiv__ = __truediv__

    def __rtruediv__(self, o):
        raise TypeError("unsupported operand type(s) for /:'%s' and 'coord.iCoord'" % type(o).__name__)

    __rfloordiv__ = __rtruediv__

    def __mod__(self, o):
        if isinstance(o, iCoord):
            return iCoord._db(self._db_value % o._db_value)
        raise self._bad('%', o)

    def __rmod__(self, o):
        raise TypeError("unsupported operand type(s) for %%:'%s' and 'coord.iCoord'" % type(o).__name__)

    def __neg__(self):
        return iCoord._db(-self._db_value)

    def __pos__(self):
        return iCoord._db(self._db_value)

    def __abs__(self):
        return iCoord._db(abs(self._db_value))

    def partition(self, n):
        q, r = divmod(self._db_value, int(n))
        return iCoord._db(q), iCoord._db(r)

    def bisect(self, mode=None):
        """Half the value: truncated, or with CEILING/HALF_UP an odd value
        gains one unit (from the truncated half, also when negative)."""
        v = self._db_value
        q = _idiv(v, 2)
        if mode in (ROUND_CEILING, ROUND_HALF_UP) and v % 2:
            q += 1
        return iCoord._db(q)

    def isOnGrid(self):
        return self._db_value % self._grid == 0

    def snap(self, mode=ROUND_FLOOR):
        return iCoord._db(_snap(self._db_value, int(mode), self._grid))


def _snap(v, mode, g):
    """The native module's snapping: from the truncated quotient q,
    FLOOR is q, CEILING adds a grid step for any remainder (also for
    negative values), HALF_UP adds one when 2*remainder >= grid."""
    q = _idiv(v, g) * g
    r = v - q
    if mode == ROUND_HALF_UP:
        return q + g if 2 * r >= g else q
    if mode == ROUND_CEILING:
        return q + g if r != 0 else q
    if mode == ROUND_FLOOR:
        return q
    return v


def _c(v):
    return v if isinstance(v, iCoord) else iCoord(v)


class iPoint:
    """iPoint(x, y) -> iPDK point object"""
    __slots__ = ('_x', '_y')

    def __init__(self, *args):
        if not args:
            self._x, self._y = iCoord(0), iCoord(0)
        elif len(args) == 1 and isinstance(args[0], iPoint):
            self._x, self._y = iCoord(args[0]._x), iCoord(args[0]._y)
        elif len(args) == 2:
            try:
                self._x, self._y = _c(args[0]), _c(args[1])
            except TypeError:
                raise TypeError("Can't initialize iPoint() from %r" % (args,))
        else:
            a = args[0]
            raise TypeError("Can't initialize iPoint() from %s:'%s'" % (type(a).__name__, a))

    x = property(lambda s: s._x, lambda s, v: setattr(s, '_x', _c(v)))
    y = property(lambda s: s._y, lambda s, v: setattr(s, '_y', _c(v)))

    def getX(self): return self._x
    def getY(self): return self._y
    def setX(self, v): self._x = _c(v)
    def setY(self, v): self._y = _c(v)

    def __repr__(self):
        return 'iPoint(%d,%d)' % (self._x._db_value, self._y._db_value)

    def __str__(self):
        return 'iPoint(%f, %f)' % (self._x.toFloat(), self._y.toFloat())

    def _key(self):
        return (self._x._db_value, self._y._db_value)

    def __eq__(self, o): return isinstance(o, iPoint) and self._key() == o._key()
    def __ne__(self, o): return not self.__eq__(o)
    def __hash__(self): return hash(self._key())
    def __lt__(self, o): return self._key() < o._key()
    def __le__(self, o): return self._key() <= o._key()
    def __gt__(self, o): return self._key() > o._key()
    def __ge__(self, o): return self._key() >= o._key()

    def __add__(self, o):
        if not isinstance(o, iPoint):
            raise TypeError('unsupported operand')
        return iPoint(self._x + o._x, self._y + o._y)

    def __sub__(self, o):
        if not isinstance(o, iPoint):
            raise TypeError('unsupported operand')
        return iPoint(self._x - o._x, self._y - o._y)

    def __radd__(self, o):
        raise TypeError('unsupported operand')

    __rsub__ = __radd__

    def moveBy(self, dx, dy):
        self._x = self._x + _c(dx)
        self._y = self._y + _c(dy)
        return self

    def moveXBy(self, dx):
        self._x = self._x + _c(dx)
        return self

    def moveYBy(self, dy):
        self._y = self._y + _c(dy)
        return self

    def snap(self, mode=ROUND_FLOOR):
        self._x = self._x.snap(mode)
        self._y = self._y.snap(mode)
        return self

    def toPoint(self):
        return _types['Point'](self._x.toFloat(), self._y.toFloat())


_BIG = (1 << 63) - 1

_LOC = {
    'LOWER_LEFT': (0, 0), 'LOWER_CENTER': (1, 0), 'LOWER_RIGHT': (2, 0),
    'CENTER_LEFT': (0, 1), 'CENTER_CENTER': (1, 1), 'CENTER_RIGHT': (2, 1),
    'UPPER_LEFT': (0, 2), 'UPPER_CENTER': (1, 2), 'UPPER_RIGHT': (2, 2),
}


def _pt(p):
    """iPoint from an iPoint or a cni Point."""
    if isinstance(p, iPoint):
        return p
    return iPoint(float(p.getX() if hasattr(p, 'getX') else p.x),
                  float(p.getY() if hasattr(p, 'getY') else p.y))


def _bx(b):
    if isinstance(b, iBox):
        return b
    return iBox(b)


class iBox:
    """iBox(left, bottom, right, top) -> iPDK iBox object"""
    __slots__ = ('_l', '_b', '_r', '_t')

    def __init__(self, *args):
        if not args:
            self._set_db(_BIG, _BIG, -_BIG - 1, -_BIG - 1)
        elif len(args) == 4:
            self._l, self._b, self._r, self._t = map(_c, args)
        elif len(args) == 2:
            p1, p2 = _pt(args[0]), _pt(args[1])
            self._l, self._b, self._r, self._t = iCoord(p1.x), iCoord(p1.y), iCoord(p2.x), iCoord(p2.y)
        elif len(args) == 1 and isinstance(args[0], iBox):
            o = args[0]
            self._l, self._b, self._r, self._t = iCoord(o._l), iCoord(o._b), iCoord(o._r), iCoord(o._t)
        elif len(args) == 1 and _types.get('Box') and isinstance(args[0], _types['Box']):
            o = args[0]
            self._l, self._b, self._r, self._t = (_c(float(o.left)), _c(float(o.bottom)),
                                                  _c(float(o.right)), _c(float(o.top)))
        else:
            raise TypeError("Can't initialize iBox() from %r" % (args,))

    def _set_db(self, l, b, r, t):
        self._l, self._b, self._r, self._t = iCoord._db(l), iCoord._db(b), iCoord._db(r), iCoord._db(t)
        return self

    def _db(self):
        return (self._l._db_value, self._b._db_value, self._r._db_value, self._t._db_value)

    left = property(lambda s: s._l, lambda s, v: setattr(s, '_l', _c(v)))
    bottom = property(lambda s: s._b, lambda s, v: setattr(s, '_b', _c(v)))
    right = property(lambda s: s._r, lambda s, v: setattr(s, '_r', _c(v)))
    top = property(lambda s: s._t, lambda s, v: setattr(s, '_t', _c(v)))

    def getLeft(self): return self._l
    def getBottom(self): return self._b
    def getRight(self): return self._r
    def getTop(self): return self._t
    def setLeft(self, v): self._l = _c(v)
    def setBottom(self, v): self._b = _c(v)
    def setRight(self, v): self._r = _c(v)
    def setTop(self, v): self._t = _c(v)

    def set(self, *args):
        o = iBox(*args)
        self._l, self._b, self._r, self._t = o._l, o._b, o._r, o._t
        return self

    def getWidth(self): return self._r - self._l
    def getHeight(self): return self._t - self._b
    def getCenterX(self): return iCoord._db(_idiv(self._l._db_value + self._r._db_value, 2))
    def getCenterY(self): return iCoord._db(_idiv(self._b._db_value + self._t._db_value, 2))

    def __repr__(self):
        return 'iBox(%d,%d,%d,%d)' % self._db()

    def __str__(self):
        return 'iBox(%f,%f,%f,%f)' % tuple(v / iCoord._du_per_uu for v in self._db())

    def __eq__(self, o): return isinstance(o, iBox) and self._db() == o._db()
    def __ne__(self, o): return not self.__eq__(o)
    def __hash__(self): return hash(self._db())
    def __lt__(self, o): return self._db() < o._db()
    def __le__(self, o): return self._db() <= o._db()
    def __gt__(self, o): return self._db() > o._db()
    def __ge__(self, o): return self._db() >= o._db()

    def toBox(self):
        return _types['Box'](*(v / iCoord._du_per_uu for v in self._db()))

    def fix(self):
        l, b, r, t = self._db()
        return self._set_db(min(l, r), min(b, t), max(l, r), max(b, t))

    # ---- locations
    def getLocationPoint(self, loc):
        ix, iy = _LOC[_ename(loc)]
        l, b, r, t = self._db()
        x = (l, _idiv(l + r, 2), r)[ix]
        y = (b, _idiv(b + t, 2), t)[iy]
        return iPoint(iCoord._db(x), iCoord._db(y))

    def lowerLeft(self): return self.getLocationPoint('LOWER_LEFT')
    def lowerCenter(self): return self.getLocationPoint('LOWER_CENTER')
    def lowerRight(self): return self.getLocationPoint('LOWER_RIGHT')
    def centerLeft(self): return self.getLocationPoint('CENTER_LEFT')
    def centerCenter(self): return self.getLocationPoint('CENTER_CENTER')
    def centerRight(self): return self.getLocationPoint('CENTER_RIGHT')
    def upperLeft(self): return self.getLocationPoint('UPPER_LEFT')
    def upperCenter(self): return self.getLocationPoint('UPPER_CENTER')
    def upperRight(self): return self.getLocationPoint('UPPER_RIGHT')

    def setLocationPoint(self, loc, p):
        return self.alignLocationToPoint(loc, p)

    def alignLocationToPoint(self, loc, p):
        p = _pt(p)
        c = self.getLocationPoint(loc)
        return self.moveBy(p.x - c.x, p.y - c.y)

    def alignLocation(self, loc, box, refloc=None):
        return self.alignLocationToPoint(loc, _bx(box).getLocationPoint(refloc if refloc is not None else loc))

    # ---- edges
    def getCoord(self, d):
        n = _ename(d)
        l, b, r, t = self._db()
        v = {'NORTH': t, 'SOUTH': b, 'EAST': r, 'WEST': l,
             'NORTH_SOUTH': None, 'EAST_WEST': None}[n]
        if n == 'NORTH_SOUTH':
            v = _idiv(b + t, 2)
        elif n == 'EAST_WEST':
            v = _idiv(l + r, 2)
        return iCoord._db(v)

    def setCoord(self, d, v):
        n = _ename(d)
        attr = {'NORTH': '_t', 'SOUTH': '_b', 'EAST': '_r', 'WEST': '_l'}[n]
        setattr(self, attr, _c(v))
        return self

    def alignEdge(self, d, box, refdir=None):
        v = _bx(box).getCoord(refdir if refdir is not None else d)
        delta = v - self.getCoord(d)
        n = _ename(d)
        return self.moveBy(delta, iCoord(0)) if n in ('EAST', 'WEST', 'EAST_WEST') else self.moveBy(iCoord(0), delta)

    def alignLeftToCoord(self, v): return self.moveXBy(_c(v) - self._l)
    def alignRightToCoord(self, v): return self.moveXBy(_c(v) - self._r)
    def alignBottomToCoord(self, v): return self.moveYBy(_c(v) - self._b)
    def alignTopToCoord(self, v): return self.moveYBy(_c(v) - self._t)

    # ---- moves and growth
    def moveBy(self, dx, dy):
        dx, dy = _c(dx), _c(dy)
        self._l, self._r = self._l + dx, self._r + dx
        self._b, self._t = self._b + dy, self._t + dy
        return self

    def moveXBy(self, dx): return self.moveBy(dx, iCoord(0))
    def moveYBy(self, dy): return self.moveBy(iCoord(0), dy)

    def expand(self, *args):
        if len(args) == 1:
            return self.expandEdge(args[0])
        d, v = args
        v = _c(v)
        n = _ename(d)
        if n in ('NORTH', 'NORTH_SOUTH'):
            self._t = self._t + v
        if n in ('SOUTH', 'NORTH_SOUTH'):
            self._b = self._b - v
        if n in ('EAST', 'EAST_WEST'):
            self._r = self._r + v
        if n in ('WEST', 'EAST_WEST'):
            self._l = self._l - v
        return self

    def expandEdge(self, *args):
        if len(args) == 1 and isinstance(args[0], (list, tuple)):
            args = tuple(args[0])
        a = list(map(_c, args))
        if len(a) == 1:
            l = b = r = t = a[0]
        elif len(a) == 2:
            l = r = a[0]
            b = t = a[1]
        elif len(a) == 3:
            l, b, r = a
            t = b
        else:
            l, b, r, t = a
        self._l, self._b, self._r, self._t = self._l - l, self._b - b, self._r + r, self._t + t
        return self

    def expandForMinWidth(self, d, w):
        w = _c(w)
        n = _ename(d)
        if n in ('EAST_WEST', 'EAST', 'WEST'):
            cur = self.getWidth()
        else:
            cur = self.getHeight()
        if cur < w:
            self._grow(n, w - cur)
        return self

    def expandForMinArea(self, d, area):
        """Grow to at least 'area'. Matches the native module, including
        its grid snapping: single edges and EAST_WEST snap the moved
        coordinates (with C truncating division), NORTH_SOUTH rounds each
        half of the growth up to the grid."""
        a = _area(area)
        n = _ename(d)
        l, b, r, t = self._db()
        if n in ('NORTH_SOUTH', 'NORTH', 'SOUTH'):
            other, cur = r - l, t - b
        else:
            other, cur = t - b, r - l
        if other <= 0:
            return self
        delta = a / other - cur
        if delta <= 0:
            return self
        g = iCoord._grid

        def down(v):
            return math.trunc(v / g) * g

        def up(v):
            return math.trunc((v + g - 1) / g) * g

        if n == 'NORTH':
            t = up(t + delta)
        elif n == 'SOUTH':
            b = down(b - delta)
        elif n == 'EAST':
            r = up(r + delta)
        elif n == 'WEST':
            l = down(l - delta)
        elif n == 'EAST_WEST':
            l, r = down(l - delta / 2), up(r + delta / 2)
        else:
            h = up(delta / 2)
            b, t = b - h, t + h
        return self._set_db(int(l), int(b), int(r), int(t))

    def _grow(self, n, delta):
        dv = delta._db_value
        if n in ('EAST_WEST', 'NORTH_SOUTH'):
            lo = hi = -((-dv) // 2)
        elif n in ('EAST', 'NORTH'):
            lo, hi = 0, dv
        else:
            lo, hi = dv, 0
        if n in ('EAST_WEST', 'EAST', 'WEST'):
            self._l = iCoord._db(self._l._db_value - lo)
            self._r = iCoord._db(self._r._db_value + hi)
        else:
            self._b = iCoord._db(self._b._db_value - lo)
            self._t = iCoord._db(self._t._db_value + hi)

    def merge(self, o):
        o = _bx(o)
        l, b, r, t = self._db()
        L, B, R, T = o._db()
        return self._set_db(min(l, L), min(b, B), max(r, R), max(t, T))

    def intersect(self, o):
        o = _bx(o)
        l, b, r, t = self._db()
        L, B, R, T = o._db()
        return self._set_db(max(l, L), max(b, B), min(r, R), min(t, T))

    def snap(self, mode=ROUND_FLOOR):
        g = iCoord._grid
        l, b, r, t = self._db()
        m = int(mode)
        return self._set_db(_snap(l, m, g), _snap(b, m, g), _snap(r, m, g), _snap(t, m, g))

    def snapTowards(self, d):
        """Snap the box's coordinates in the direction given."""
        g = iCoord._grid
        l, b, r, t = self._db()
        n = _ename(d)
        if n == 'EAST':
            l, r = _snap(l, ROUND_CEILING, g), _snap(r, ROUND_CEILING, g)
        elif n == 'WEST':
            l, r = _snap(l, ROUND_FLOOR, g), _snap(r, ROUND_FLOOR, g)
        elif n == 'NORTH':
            b, t = _snap(b, ROUND_CEILING, g), _snap(t, ROUND_CEILING, g)
        elif n == 'SOUTH':
            b, t = _snap(b, ROUND_FLOOR, g), _snap(t, ROUND_FLOOR, g)
        return self._set_db(l, b, r, t)


def _iBox_toPathList(self, width):
    """Centre line of a closed path of the given width tracing the box:
    starts half a width in from the lower-left corner and ends half a
    width past it, so the ends overlap."""
    P = _types['Point']
    w = _c(width)._db_value
    h = w // 2
    l, b, r, t = self._db()
    u = iCoord._du_per_uu
    pts = [(l + h, b), (r, b), (r, t), (l, t), (l, b - h)]
    return [P(x / u, y / u) for x, y in pts]


iBox.toPathList = _iBox_toPathList


def _area(a):
    """An area in user units squared -> database units squared."""
    if isinstance(a, iCoord):
        return a._db_value * iCoord._du_per_uu
    return _round(float(a) * iCoord._du_per_uu * iCoord._du_per_uu)
