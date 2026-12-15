#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Basic geometry of the PyCell API: Direction, Location, Orientation,
SnapType and friends, Point, Box, Range, PointList, Transform, Grid.

Values are held as integer database units; the API takes and returns
user units (floats).
"""

import math

__all__ = ['Direction', 'Location', 'Orientation', 'SnapType', 'GapStyle', 'PathStyle',
           'TermType', 'SignalType', 'Point', 'Box', 'Range', 'Segment', 'PointList',
           'Transform', 'Grid', 'Coord', 'INT_MAX', 'INT_MIN']

INT_MAX = 2 ** 31 - 1
INT_MIN = -2 ** 31


class _Units:
    """Database units per user unit (from the tech). User values are made
    as dbu * (1/dbu), multiplication as in the original runtime; it
    differs from division in the last bit for values like 0.47."""
    _dbu = 1000
    uu = 1.0 / 1000

    @property
    def dbu(self):
        return self._dbu

    @dbu.setter
    def dbu(self, v):
        self._dbu = v
        self.uu = 1.0 / v


_units = _Units()


def _round(x):
    """Halves away from zero."""
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def _d(v):
    """User units -> database units."""
    if type(v) is int:
        return v * _units.dbu
    if hasattr(v, '_db_value') and hasattr(v, 'toFloat'):        # iCoord
        return _round(v.toFloat() * _units.dbu)
    return _round(float(v) * _units.dbu)


def _u(d):
    """Database units -> user units."""
    return d * _units.uu


def _fmt(d):
    """A database value as the API prints it: '1', '0.5', '-0.001'."""
    if d % _units.dbu == 0:
        return str(d // _units.dbu)
    digits = len(str(_units.dbu)) - 1
    s = '%.*f' % (digits, d / _units.dbu)
    return s.rstrip('0').rstrip('.')


def _idiv(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def _half_ceil(x2):
    """ceil(x2 / 2) for an integer x2."""
    return -((-x2) // 2)


Coord = float


# ------------------------------------------------------------------ enums

class _EnumMeta(type):
    def __iter__(cls):
        raise TypeError("'type' object is not iterable")


class _Enum(metaclass=_EnumMeta):
    __slots__ = ('value', '_name')
    _members = None

    def __init__(self, value, name):
        self.value = value
        self._name = name

    @classmethod
    def _define(cls, **kw):
        cls._members = {}
        cls._by_value = {}
        for n, v in kw.items():
            m = cls(v, n)
            setattr(cls, n, m)
            cls._members[n] = m
            cls._by_value.setdefault(v, m)

    @classmethod
    def getMembers(cls):
        return sorted(cls._members.values(), key=lambda m: m._name)

    @classmethod
    def _of_value(cls, v):
        return cls._by_value[int(v)]

    name = property(lambda self: self._name)
    enum = property(lambda self: self.value)

    def __int__(self):
        return self.value

    __index__ = __int__

    def __hash__(self):
        return hash((type(self).__name__, self.value))

    def __eq__(self, o):
        return type(o) is type(self) and o.value == self.value

    def __ne__(self, o):
        return not self.__eq__(o)

    def __lt__(self, o):
        return self.value < int(o)

    def __repr__(self):
        return '%s.%s' % (type(self).__name__, self._name)

    def __str__(self):
        return self._name


class Direction(_Enum):
    __slots__ = ()
    _N, _E, _S, _W = 1, 2, 4, 8

    def _bits(self):
        return self.value & 15

    def opposite(self):
        if self.value in (16, 32):
            raise RuntimeError('no opposite of %r' % self)
        b = self._bits()
        o = ((b & 1) << 2) | ((b & 4) >> 2) | ((b & 2) << 2) | ((b & 8) >> 2)
        return Direction._of_value(o) if b else self

    def perpendicular(self):
        b = self._bits()
        if b & 5 and not b & 10:
            return Direction.EAST_WEST
        if b & 10 and not b & 5:
            return Direction.NORTH_SOUTH
        raise RuntimeError('no perpendicular of %r' % self)

    def rotate90(self):
        b = self._bits()
        # N->W, E->N, S->E, W->S
        o = (8 if b & 1 else 0) | (1 if b & 2 else 0) | (2 if b & 4 else 0) | (4 if b & 8 else 0)
        return Direction._of_value(o) if b else self

    def rotate180(self):
        return self.rotate90().rotate90()

    def rotate270(self):
        return self.rotate180().rotate90()

    def mirrorX(self):
        b = self._bits()
        o = (b & 10) | (4 if b & 1 else 0) | (1 if b & 4 else 0)
        return Direction._of_value(o) if b else self

    def mirrorY(self):
        b = self._bits()
        o = (b & 5) | (8 if b & 2 else 0) | (2 if b & 8 else 0)
        return Direction._of_value(o) if b else self

    def transform(self, t):
        return _orient_dir(t.orientation if isinstance(t, Transform) else t, self)

    def isXDir(self):
        b = self._bits()
        return b != 0 and (b & 5) == 0

    def isYDir(self):
        b = self._bits()
        return b != 0 and (b & 10) == 0

    def is1Dimension(self):
        return self.isXDir() or self.isYDir()

    def isFullLine(self):
        return self.value in (5, 10)

    def isHalfLine(self):
        return self.value in (1, 2, 4, 8)

    def isPrimary(self):
        return self.value in (1, 2, 4, 8)

    def containsComponent(self, d):
        return (self._bits() & d._bits()) == d._bits() and d._bits() != 0

    def getPrimaryDirs(self):
        bits = 15 if self.value == 16 else self._bits()
        return [Direction._of_value(b) for b in (8, 4, 2, 1) if bits & b]

    def getJustifiedDir(self):
        return self

    @staticmethod
    def mapXDirToYDir(d):
        return {2: Direction.NORTH, 8: Direction.SOUTH, 10: Direction.NORTH_SOUTH}.get(d.value, d)

    @staticmethod
    def mapYDirToXDir(d):
        return {1: Direction.EAST, 4: Direction.WEST, 5: Direction.EAST_WEST}.get(d.value, d)

    def extend(self, d):
        return Direction._of_value(self._bits() | d._bits())


Direction._define(NONE=0, NORTH=1, EAST=2, NORTH_EAST=3, SOUTH=4, NORTH_SOUTH=5,
                  SOUTH_EAST=6, WEST=8, NORTH_WEST=9, EAST_WEST=10, SOUTH_WEST=12,
                  ANY=16, CENTER=32)


class Location(_Enum):
    __slots__ = ()

    def _xy(self):
        """(ix, iy) with 0 = left/lower, 1 = center, 2 = right/upper."""
        v = self.value
        ix = 2 if v & 2 else 0 if v & 8 else 1
        iy = 2 if v & 1 else 0 if v & 4 else 1
        return ix, iy

    @classmethod
    def _of(cls, ix, iy):
        v = (2 if ix == 2 else 8 if ix == 0 else 0) | (1 if iy == 2 else 4 if iy == 0 else 0)
        return cls._of_value(v or 32)

    def mirrorX(self):
        ix, iy = self._xy()
        return Location._of(ix, 2 - iy)

    def mirrorY(self):
        ix, iy = self._xy()
        return Location._of(2 - ix, iy)

    def rotate90(self):
        ix, iy = self._xy()
        return Location._of(2 - iy, ix)

    def rotate180(self):
        return self.rotate90().rotate90()

    def rotate270(self):
        return self.rotate180().rotate90()

    def transform(self, t):
        o = t.orientation if isinstance(t, Transform) else t
        ix, iy = self._xy()
        x, y = _orient_xy(o, ix - 1, iy - 1)
        return Location._of(x + 1, y + 1)


Location._define(UPPER_CENTER=1, CENTER_RIGHT=2, UPPER_RIGHT=3, LOWER_CENTER=4,
                 LOWER_RIGHT=6, CENTER_LEFT=8, UPPER_LEFT=9, LOWER_LEFT=12, CENTER_CENTER=32)


class Orientation(_Enum):
    __slots__ = ()

    def _matrix(self):
        return _ORIENT[self.value]

    def concat(self, other):
        """self applied first, then other."""
        return Orientation._of_value(_ORIENT_INV[_mmul(other._matrix(), self._matrix())])

    def getRelativeOrient(self, o):
        """x with self.concat(x) == o."""
        return Orientation._of_value(_ORIENT_INV[_mmul(o._matrix(), _minv(self._matrix()))])


# (a, b, c, d): x' = a x + b y, y' = c x + d y
_ORIENT = {0: (1, 0, 0, 1), 1: (0, -1, 1, 0), 2: (-1, 0, 0, -1), 3: (0, 1, -1, 0),
           4: (-1, 0, 0, 1), 5: (0, -1, -1, 0), 6: (1, 0, 0, -1), 7: (0, 1, 1, 0)}
_ORIENT_INV = {v: k for k, v in _ORIENT.items()}


def _mmul(a, b):
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3])


def _minv(m):
    a, b, c, d = m
    det = a * d - b * c           # +1 or -1
    return (d * det, -b * det, -c * det, a * det)


Orientation._define(R0=0, R90=1, R180=2, R270=3, MY=4, MYR90=5, MX=6, MXR90=7)


def _orient_xy(o, x, y):
    a, b, c, d = _ORIENT[o.value]
    return a * x + b * y, c * x + d * y


def _orient_dir(o, d):
    b = d._bits()
    if not b:
        return d
    x = (1 if b & 2 else 0) - (1 if b & 8 else 0)
    y = (1 if b & 1 else 0) - (1 if b & 4 else 0)
    full_x = (b & 10) == 10
    full_y = (b & 5) == 5
    if full_x or full_y:
        r = 0
        for vx, vy in (((1, 0), (-1, 0)) if full_x else ()) + (((0, 1), (0, -1)) if full_y else ()):
            nx, ny = _orient_xy(o, vx, vy)
            r |= (2 if nx > 0 else 8 if nx < 0 else 0) | (1 if ny > 0 else 4 if ny < 0 else 0)
        return Direction._of_value(r)
    nx, ny = _orient_xy(o, x, y)
    return Direction._of_value((2 if nx > 0 else 8 if nx < 0 else 0) | (1 if ny > 0 else 4 if ny < 0 else 0))


class SnapType(_Enum):
    __slots__ = ()


SnapType._define(CEIL=0, ROUND=1, FLOOR=2, TRUNC=3, ROUND_CEIL=4)


def _snapf(grid, v, f):
    g = _d(grid)
    return _u(f(_d(v), g)) if g else float(v)


SnapType.ceil = staticmethod(lambda grid, v: _snapf(grid, v, lambda x, g: -((-x) // g) * g))
SnapType.floor = staticmethod(lambda grid, v: _snapf(grid, v, lambda x, g: (x // g) * g))
SnapType.trunc = staticmethod(lambda grid, v: _snapf(grid, v, lambda x, g: _idiv(x, g) * g))
SnapType.round = staticmethod(lambda grid, v: _snapf(grid, v, lambda x, g: _snapd(x, g, SnapType.ROUND)))
SnapType.round_ceil = staticmethod(lambda grid, v: _snapf(grid, v, lambda x, g: ((2 * x + g) // (2 * g)) * g))
SnapType.snap = staticmethod(lambda grid, v, st=None: _snapf(grid, v, lambda x, g: _snapd(x, g, st or SnapType.CEIL)))


class GapStyle(_Enum):
    __slots__ = ()


GapStyle._define(MINIMUM=0, DISTRIBUTE=1, MIN_CENTER=2, EVEN_DISTRIBUTE=3)


class PathStyle(_Enum):
    __slots__ = ()


PathStyle._define(TRUNCATE=0, EXTEND=1, ROUND=2, VARIABLE=3)


class TermType(_Enum):
    __slots__ = ()


TermType._define(INPUT=0, OUTPUT=1, INPUT_OUTPUT=2, SWITCH=3, JUMPER=4, UNUSED=5, TRISTATE=6)


class SignalType(_Enum):
    __slots__ = ()


SignalType._define(SIGNAL=0, POWER=1, GROUND=2, CLOCK=3, TIEOFF=4, TIEHI=5, TIELO=6,
                   ANALOG=7, SCAN=8, RESET=9)


def _snapd(v, g, st):
    """Snap database value v to multiples of g."""
    if g <= 0:
        return v
    if st == SnapType.FLOOR:
        return (v // g) * g
    if st == SnapType.TRUNC:
        return _idiv(v, g) * g
    if st == SnapType.ROUND_CEIL:
        return ((2 * v + g) // (2 * g)) * g
    if st == SnapType.ROUND:
        q = abs(v) // g
        if 2 * (abs(v) - q * g) >= g:
            q += 1
        return q * g if v >= 0 else -q * g
    return -((-v) // g) * g


# ------------------------------------------------------------------ Point

class Point:
    __slots__ = ('_x', '_y')

    def __init__(self, x=0, y=0):
        if isinstance(x, Point):
            self._x, self._y = x._x, x._y
        else:
            self._x, self._y = _d(x), _d(y)

    @classmethod
    def _db(cls, x, y):
        p = cls.__new__(cls)
        p._x, p._y = x, y
        return p

    x = property(lambda s: _u(s._x), lambda s, v: setattr(s, '_x', _d(v)))
    y = property(lambda s: _u(s._y), lambda s, v: setattr(s, '_y', _d(v)))

    def getX(self): return _u(self._x)
    def getY(self): return _u(self._y)

    def setX(self, v):
        self._x = _d(v)
        return self

    def setY(self, v):
        self._y = _d(v)
        return self

    def set(self, *a):
        if len(a) == 1:
            self._x, self._y = a[0]._x, a[0]._y
        else:
            self._x, self._y = _d(a[0]), _d(a[1])
        return self

    def copy(self):
        return Point._db(self._x, self._y)

    def getCoord(self, d):
        if d == Direction.EAST_WEST:
            return _u(self._x)
        if d == Direction.NORTH_SOUTH:
            return _u(self._y)
        raise ValueError('bad direction %r' % d)

    def setCoord(self, d, v):
        if d == Direction.EAST_WEST:
            self._x = _d(v)
        elif d == Direction.NORTH_SOUTH:
            self._y = _d(v)
        else:
            raise ValueError('bad direction %r' % d)
        return self

    def getSpacing(self, d, ref):
        if d == Direction.EAST:
            return _u(self._x - ref._x)
        if d == Direction.WEST:
            return _u(ref._x - self._x)
        if d == Direction.NORTH:
            return _u(self._y - ref._y)
        if d == Direction.SOUTH:
            return _u(ref._y - self._y)
        raise ValueError('bad direction %r' % d)

    def place(self, d, ref, dist, align=True):
        dd = _d(dist)
        if d in (Direction.EAST, Direction.WEST):
            if align:
                self._y = ref._y
            self._x = ref._x + (dd if d == Direction.EAST else -dd)
        elif d in (Direction.NORTH, Direction.SOUTH):
            if align:
                self._x = ref._x
            self._y = ref._y + (dd if d == Direction.NORTH else -dd)
        else:
            raise ValueError('bad direction %r' % d)
        return self

    def isValid(self):
        return not (self._x == INT_MAX and self._y == INT_MAX)

    @staticmethod
    def invalid():
        return Point._db(INT_MAX, INT_MAX)

    def isBetween(self, a, b):
        if a._x == b._x == self._x:
            return min(a._y, b._y) <= self._y <= max(a._y, b._y)
        if a._y == b._y == self._y:
            return min(a._x, b._x) <= self._x <= max(a._x, b._x)
        return False

    @staticmethod
    def areColinearPoints(p1, p2, p3):
        return (p2._x - p1._x) * (p3._y - p1._y) == (p3._x - p1._x) * (p2._y - p1._y)

    def transform(self, t):
        self._x, self._y = t._apply(self._x, self._y)
        return self

    def snap(self, grid, st=None):
        self._x = _snapd(self._x, grid._x, st or grid._st)
        self._y = _snapd(self._y, grid._y, st or grid._st)
        return self

    def snapX(self, grid, st=None):
        self._x = _snapd(self._x, grid._x, st or grid._st)
        return self

    def snapY(self, grid, st=None):
        self._y = _snapd(self._y, grid._y, st or grid._st)
        return self

    def snapTowards(self, grid, d):
        if d.containsComponent(Direction.EAST):
            self._x = _snapd(self._x, grid._x, SnapType.CEIL)
        if d.containsComponent(Direction.WEST):
            self._x = _snapd(self._x, grid._x, SnapType.FLOOR)
        if d.containsComponent(Direction.NORTH):
            self._y = _snapd(self._y, grid._y, SnapType.CEIL)
        if d.containsComponent(Direction.SOUTH):
            self._y = _snapd(self._y, grid._y, SnapType.FLOOR)
        return self

    def toDiagAxes(self):
        return Point._db(self._x + self._y, self._y - self._x)

    def toOrthogAxes(self):
        return Point._db(_idiv(self._x - self._y, 2), _idiv(self._x + self._y, 2))

    toOrthoAxes = toOrthogAxes

    def __add__(self, o):
        return Point._db(self._x + o._x, self._y + o._y)

    def __sub__(self, o):
        return Point._db(self._x - o._x, self._y - o._y)

    def __iadd__(self, o):
        self._x += o._x
        self._y += o._y
        return self

    def __isub__(self, o):
        self._x -= o._x
        self._y -= o._y
        return self

    def __neg__(self):
        return Point._db(-self._x, -self._y)

    def __eq__(self, o):
        return isinstance(o, Point) and o._x == self._x and o._y == self._y

    def __ne__(self, o):
        return not self.__eq__(o)

    def __lt__(self, o):
        raise NotImplementedError

    __le__ = __gt__ = __ge__ = __lt__

    def __hash__(self):
        return hash((self._x, self._y))

    def __repr__(self):
        return 'Point(%s,%s)' % (_fmt(self._x), _fmt(self._y))

    __str__ = __repr__

    def __iter__(self):
        return iter((_u(self._x), _u(self._y)))

    def __getitem__(self, i):
        return (_u(self._x), _u(self._y))[i]

    def __len__(self):
        return 2


class PointList(list):
    def __init__(self, pts=()):
        super().__init__(p if isinstance(p, Point) else Point(*p) for p in pts)

    def __repr__(self):
        return 'PointList([%s])' % ', '.join(map(repr, self))

    def getBBox(self):
        b = Box()
        for p in self:
            b.mergePoint(p)
        return b

    def transform(self, t):
        for p in self:
            p.transform(t)
        return self

    def copy(self):
        return PointList(p.copy() for p in self)

    def moveBy(self, dx, dy):
        x, y = _d(dx), _d(dy)
        for p in self:
            p._x += x
            p._y += y
        return self

    def genJustifyPoints(self, justify=None, sep=0):
        """This polyline moved 'sep' to the side: WEST is left of the
        direction of travel, EAST (and EAST_WEST) right."""
        from .comps import _offset_points
        d = _d(sep)
        if justify is not None and justify == Direction.WEST:
            dist = d
        else:
            dist = -d
        return PointList(_offset_points(self, dist))

    def addOffsets(self, begin=0, end=0):
        """Extend the first and last points along their segments."""
        from .comps import _move_end
        self[:] = _move_end(self, -_d(begin), -_d(end))
        return self

    def getArea(self):
        a = 0
        for p, q in zip(self, self[1:] + self[:1]):
            a += p._x * q._y - q._x * p._y
        return a / 2 / (_units.dbu * _units.dbu)

    def isOrthogonal(self):
        return all(p._x == q._x or p._y == q._y for p, q in zip(self, self[1:]))

    def moveTowards(self, d, dist):
        dd = _d(dist)
        n = d._bits()
        dx = dd if n & 2 else -dd if n & 8 else 0
        dy = dd if n & 1 else -dd if n & 4 else 0
        for p in self:
            p._x += dx
            p._y += dy
        return self

    def compress(self, isClosed=True):
        out = []
        for p in self:
            if out and out[-1] == p:
                continue
            out.append(p)
        while isClosed and len(out) >= 3 and Point.areColinearPoints(out[-2], out[-1], out[0]):
            out.pop()
        i = 1
        while i < len(out) - 1:
            if Point.areColinearPoints(out[i - 1], out[i], out[i + 1]):
                del out[i]
            else:
                i += 1
        self[:] = out
        return self


# ------------------------------------------------------------------ Range

class Range:
    __slots__ = ('_l', '_r')

    def __init__(self, *a):
        if not a:
            self._l, self._r = INT_MAX, INT_MIN
        elif len(a) == 1:
            self._l, self._r = a[0]._l, a[0]._r
        else:
            self._l, self._r = _d(a[0]), _d(a[1])

    @classmethod
    def _db(cls, l, r):
        x = cls.__new__(cls)
        x._l, x._r = l, r
        return x

    left = property(lambda s: _u(s._l), lambda s, v: setattr(s, '_l', _d(v)))
    right = property(lambda s: _u(s._r), lambda s, v: setattr(s, '_r', _d(v)))

    def getLeft(self): return _u(self._l)
    def getRight(self): return _u(self._r)
    def getWidth(self): return _u(self._r - self._l)
    def getCenter(self): return _u(_idiv(self._l + self._r, 2))
    def isInverted(self): return self._r < self._l
    def isNormal(self): return self._r > self._l
    def hasNoWidth(self): return self._r == self._l

    def setLeft(self, v): self._l = _d(v); return self
    def setRight(self, v): self._r = _d(v); return self

    def getCoord(self, d):
        if d == Direction.WEST:
            return _u(self._l)
        if d == Direction.EAST:
            return _u(self._r)
        if d == Direction.EAST_WEST:
            return self.getCenter()
        raise ValueError('bad direction %r' % d)

    def contains(self, r, incEnds=True):
        if incEnds:
            return self._l <= r._l and r._r <= self._r
        return self._l < r._l and r._r < self._r

    def containsCoord(self, c, incEnds=True):
        c = _d(c)
        return self._l <= c <= self._r if incEnds else self._l < c < self._r

    def overlaps(self, r, incEnds=True):
        if incEnds:
            return self._l <= r._r and r._l <= self._r
        return self._l < r._r and r._l < self._r

    def merge(self, r, d=None):
        self._l, self._r = min(self._l, r._l), max(self._r, r._r)
        return self

    def intersect(self, r, d=None):
        self._l, self._r = max(self._l, r._l), min(self._r, r._r)
        return self

    def moveBy(self, c):
        c = _d(c)
        self._l += c
        self._r += c
        return self

    def expand(self, c):
        c = _d(c)
        self._l -= c
        self._r += c
        return self

    def fix(self):
        if self._l > self._r:
            self._l, self._r = self._r, self._l
        return self

    def __repr__(self):
        return 'Range(%s,%s)' % (_fmt(self._l), _fmt(self._r))

    def __eq__(self, o):
        return isinstance(o, Range) and (o._l, o._r) == (self._l, self._r)

    def fitSubranges(self, width, space, gridSize, gapStyle=GapStyle.MINIMUM):
        w, s, g = _d(width), _d(space), _d(gridSize)
        total = self._r - self._l
        if w > total:
            return (0, 0, 0, 0)
        n = (total + s) // (w + s)
        step = w + s
        used = n * w + (n - 1) * s
        extra = total - used
        if gapStyle == GapStyle.DISTRIBUTE and n > 1:
            grids = extra // g if g else 0
            return (n, 0, _u(step), _u(grids * g) if False else grids)
        begin = extra // 2
        if g:
            begin = (begin // g) * g
        return (n, _u(begin), _u(step), 0)


class Segment:
    def __init__(self, head=None, tail=None):
        self.head = head or Point()
        self.tail = tail or Point()


# ------------------------------------------------------------------ Box

def _dirbits(d):
    return d._bits() if d is not None and d.value not in (0, 16) else 15


class Box:
    __slots__ = ('_l', '_b', '_r', '_t')

    def __init__(self, *a):
        if not a:
            self._l = self._b = INT_MAX
            self._r = self._t = INT_MIN
        elif len(a) == 4:
            self._l, self._b, self._r, self._t = _d(a[0]), _d(a[1]), _d(a[2]), _d(a[3])
        elif len(a) == 2:
            p, q = a
            self._l, self._b, self._r, self._t = p._x, p._y, q._x, q._y
        elif len(a) == 1:
            o = a[0]
            if not isinstance(o, Box):
                o = Box(o.left, o.bottom, o.right, o.top) if not hasattr(o, '_db') else o.toBox()
            self._l, self._b, self._r, self._t = o._l, o._b, o._r, o._t
        else:
            raise TypeError('Box() takes 0, 1, 2 or 4 arguments')

    @classmethod
    def _db(cls, l, b, r, t):
        x = cls.__new__(cls)
        x._l, x._b, x._r, x._t = l, b, r, t
        return x

    def _set(self, l, b, r, t):
        self._l, self._b, self._r, self._t = l, b, r, t
        return self

    def _t4(self):
        return (self._l, self._b, self._r, self._t)

    left = property(lambda s: _u(s._l), lambda s, v: setattr(s, '_l', _d(v)))
    bottom = property(lambda s: _u(s._b), lambda s, v: setattr(s, '_b', _d(v)))
    right = property(lambda s: _u(s._r), lambda s, v: setattr(s, '_r', _d(v)))
    top = property(lambda s: _u(s._t), lambda s, v: setattr(s, '_t', _d(v)))

    def getLeft(self): return _u(self._l)
    def getBottom(self): return _u(self._b)
    def getRight(self): return _u(self._r)
    def getTop(self): return _u(self._t)
    def setLeft(self, v): self._l = _d(v); return self
    def setBottom(self, v): self._b = _d(v); return self
    def setRight(self, v): self._r = _d(v); return self
    def setTop(self, v): self._t = _d(v); return self
    def getWidth(self): return _u(self._r - self._l)
    def getHeight(self): return _u(self._t - self._b)
    def getArea(self): return (self._r - self._l) * (self._t - self._b) / (_units.dbu * _units.dbu)

    def getCenterX(self): return _u(_idiv(self._l + self._r, 2))
    def getCenterY(self): return _u(_idiv(self._b + self._t, 2))
    def getCenter(self): return Point._db(_idiv(self._l + self._r, 2), _idiv(self._b + self._t, 2))

    def setCenterX(self, v):
        dx = _half_ceil(2 * _d(v) - (self._l + self._r))
        return self._move(dx, 0)

    def setCenterY(self, v):
        dy = _half_ceil(2 * _d(v) - (self._b + self._t))
        return self._move(0, dy)

    def setCenter(self, p):
        return self.moveTo(p)

    def setWidth(self, w):
        w = _d(w)
        c2 = self._l + self._r
        self._l = _idiv(c2 - w, 2)
        self._r = self._l + w
        return self

    def setHeight(self, h):
        h = _d(h)
        c2 = self._b + self._t
        self._b = _idiv(c2 - h, 2)
        self._t = self._b + h
        return self

    def getDimension(self, d):
        if d == Direction.NORTH_SOUTH:
            return self.getHeight()
        if d == Direction.EAST_WEST:
            return self.getWidth()
        raise ValueError('bad direction %r' % d)

    def setDimension(self, v, d):
        v = _d(v)
        b = d._bits()
        if b & 10 == 10:
            self.setWidth(_u(v))
        elif b & 2:
            self._r = self._l + v
        elif b & 8:
            self._l = self._r - v
        if b & 5 == 5:
            self.setHeight(_u(v))
        elif b & 1:
            self._t = self._b + v
        elif b & 4:
            self._b = self._t - v
        return self

    def getRange(self, d):
        if d == Direction.EAST_WEST:
            return Range._db(self._l, self._r)
        if d == Direction.NORTH_SOUTH:
            return Range._db(self._b, self._t)
        raise ValueError('bad direction %r' % d)

    def getRangeX(self): return Range._db(self._l, self._r)
    def getRangeY(self): return Range._db(self._b, self._t)

    def setRange(self, d, r):
        if d == Direction.EAST_WEST:
            self._l, self._r = r._l, r._r
        elif d == Direction.NORTH_SOUTH:
            self._b, self._t = r._l, r._r
        else:
            raise ValueError('bad direction %r' % d)
        return self

    def setRangeX(self, r): return self.setRange(Direction.EAST_WEST, r)
    def setRangeY(self, r): return self.setRange(Direction.NORTH_SOUTH, r)

    def isInverted(self): return self._r < self._l or self._t < self._b
    def isNormal(self): return self._r > self._l and self._t > self._b
    def hasNoArea(self): return self._r == self._l or self._t == self._b

    def init(self):
        return self._set(INT_MAX, INT_MAX, INT_MIN, INT_MIN)

    def fix(self):
        l, b, r, t = self._t4()
        return self._set(min(l, r), min(b, t), max(l, r), max(b, t))

    def copy(self):
        return Box._db(*self._t4())

    def getPoints(self):
        l, b, r, t = self._t4()
        return PointList([Point._db(l, b), Point._db(r, b), Point._db(r, t), Point._db(l, t)])

    def set(self, *a):
        if len(a) == 4:
            return self._set(_d(a[0]), _d(a[1]), _d(a[2]), _d(a[3]))
        if len(a) == 2 and isinstance(a[0], Point):
            return self._set(a[0]._x, a[0]._y, a[1]._x, a[1]._y)
        o = a[0]
        bits = _dirbits(a[1]) if len(a) > 1 else 15
        if bits & 8: self._l = o._l
        if bits & 4: self._b = o._b
        if bits & 2: self._r = o._r
        if bits & 1: self._t = o._t
        return self

    # -- locations and coordinates
    def _loc2(self, loc):
        """Doubled coordinates of a location point (exact centres)."""
        if isinstance(loc, Direction):
            loc = _dir_loc(loc)
        ix, iy = loc._xy()
        x2 = (2 * self._l, self._l + self._r, 2 * self._r)[ix]
        y2 = (2 * self._b, self._b + self._t, 2 * self._t)[iy]
        return x2, y2

    def getLocationPoint(self, loc):
        x2, y2 = self._loc2(loc)
        return Point._db(_idiv(x2, 2), _idiv(y2, 2))

    def lowerLeft(self): return Point._db(self._l, self._b)
    def lowerRight(self): return Point._db(self._r, self._b)
    def upperLeft(self): return Point._db(self._l, self._t)
    def upperRight(self): return Point._db(self._r, self._t)
    def lowerCenter(self): return self.getLocationPoint(Location.LOWER_CENTER)
    def upperCenter(self): return self.getLocationPoint(Location.UPPER_CENTER)
    def centerLeft(self): return self.getLocationPoint(Location.CENTER_LEFT)
    def centerRight(self): return self.getLocationPoint(Location.CENTER_RIGHT)
    def centerCenter(self): return self.getLocationPoint(Location.CENTER_CENTER)

    def _coord2(self, d):
        v = d.value
        if v == 1: return 2 * self._t
        if v == 4: return 2 * self._b
        if v == 2: return 2 * self._r
        if v == 8: return 2 * self._l
        if v == 5: return self._b + self._t
        if v == 10: return self._l + self._r
        raise ValueError('bad direction %r' % d)

    def getCoord(self, d):
        return _u(_idiv(self._coord2(d), 2))

    def setCoord(self, d, v):
        v = _d(v)
        n = d.value
        if n == 1: self._t = v
        elif n == 4: self._b = v
        elif n == 2: self._r = v
        elif n == 8: self._l = v
        else: raise ValueError('bad direction %r' % d)
        return self

    def getSpacing(self, d, ref):
        n = d.value
        if n == 2: return _u(self._l - ref._r)
        if n == 8: return _u(ref._l - self._r)
        if n == 1: return _u(self._b - ref._t)
        if n == 4: return _u(ref._b - self._t)
        raise ValueError('bad direction %r' % d)

    def contains(self, b, incEdges=True):
        if incEdges:
            return self._l <= b._l and self._b <= b._b and b._r <= self._r and b._t <= self._t
        return self._l < b._l and self._b < b._b and b._r < self._r and b._t < self._t

    def containsPoint(self, p, incEdges=True):
        if incEdges:
            return self._l <= p._x <= self._r and self._b <= p._y <= self._t
        return self._l < p._x < self._r and self._b < p._y < self._t

    def overlaps(self, b, incEdges=True):
        if incEdges:
            return self._l <= b._r and b._l <= self._r and self._b <= b._t and b._b <= self._t
        return self._l < b._r and b._l < self._r and self._b < b._t and b._b < self._t

    def limit(self, p):
        return Point._db(min(max(p._x, self._l), self._r), min(max(p._y, self._b), self._t))

    # -- moves
    def _move(self, dx, dy):
        self._l += dx
        self._r += dx
        self._b += dy
        self._t += dy
        return self

    def moveBy(self, dx, dy):
        return self._move(_d(dx), _d(dy))

    def moveTowards(self, d, dist):
        dd = _d(dist)
        n = d._bits()
        if (n & 10) == 10 or (n & 5) == 5:
            raise ValueError('bad direction %r' % d)
        dx = dd if n & 2 else -dd if n & 8 else 0
        dy = dd if n & 1 else -dd if n & 4 else 0
        return self._move(dx, dy)

    def moveTo(self, p, loc=None):
        x2, y2 = self._loc2(loc if loc is not None else Location.CENTER_CENTER)
        return self._move(_half_ceil(2 * p._x - x2), _half_ceil(2 * p._y - y2))

    def alignLocationToPoint(self, loc, p):
        return self.moveTo(p, loc)

    setLocationPoint = alignLocationToPoint

    def alignLocation(self, loc, ref, refLoc=None, offset=None):
        rx2, ry2 = _bbox_of(ref)._loc2(refLoc if refLoc is not None else loc)
        x2, y2 = self._loc2(loc)
        self._move(_half_ceil(rx2 - x2), _half_ceil(ry2 - y2))
        if offset is not None:
            self._move(offset._x, offset._y)
        return self

    def alignEdge(self, d, ref, refDir=None, offset=None):
        rb = _bbox_of(ref)
        r2 = rb._coord2(refDir if refDir is not None else d)
        s2 = self._coord2(d)
        delta = _half_ceil(r2 - s2)
        if offset is not None:
            delta += _d(offset)
        if d.isXDir():
            return self._move(delta, 0)
        return self._move(0, delta)

    def alignEdgeToCoord(self, d, c):
        delta = _half_ceil(2 * _d(c) - self._coord2(d))
        return self._move(delta, 0) if d.isXDir() else self._move(0, delta)

    def alignEdgeToPoint(self, d, p):
        c = p._x if d.isXDir() else p._y
        delta = _half_ceil(2 * c - self._coord2(d))
        return self._move(delta, 0) if d.isXDir() else self._move(0, delta)

    def place(self, d, ref, dist, align=True):
        rb = _bbox_of(ref)
        dd = _d(dist)
        n = d.value
        if n in (2, 8):
            if align:
                self.alignEdge(Direction.NORTH_SOUTH, rb)
            if n == 2:
                return self._move(rb._r + dd - self._l, 0)
            return self._move(rb._l - dd - self._r, 0)
        if n in (1, 4):
            if align:
                self.alignEdge(Direction.EAST_WEST, rb)
            if n == 1:
                return self._move(0, rb._t + dd - self._b)
            return self._move(0, rb._b - dd - self._t)
        raise ValueError('bad direction %r' % d)

    def abut(self, d, ref, align=True):
        return self.place(d, ref, 0, align)

    # -- size
    def expand(self, *a):
        if len(a) == 2:
            return self.expandDir(*a)
        c = _d(a[0])
        return self._set(self._l - c, self._b - c, self._r + c, self._t + c)

    def expandDir(self, d, c):
        c = _d(c)
        n = d._bits() if d.value not in (0, 16) else 15
        if n & 1: self._t += c
        if n & 4: self._b -= c
        if n & 2: self._r += c
        if n & 8: self._l -= c
        return self

    def _grow(self, n, delta):
        if n & 10:
            if (n & 10) == 10:
                lo = delta // 2
                self._l -= lo
                self._r += delta - lo
            elif n & 2:
                self._r += delta
            else:
                self._l -= delta
        else:
            if (n & 5) == 5:
                lo = delta // 2
                self._b -= lo
                self._t += delta - lo
            elif n & 1:
                self._t += delta
            else:
                self._b -= delta

    def expandForMinWidth(self, d, w, grid=None):
        w = _d(w)
        n = d._bits()
        for bits in ((n & 10), (n & 5)):
            if not bits:
                continue
            cur = (self._r - self._l) if bits & 10 else (self._t - self._b)
            delta = w - cur
            if delta <= 0:
                continue
            if grid is not None:
                g = grid._x if bits & 10 else grid._y
                delta = -((-delta) // g) * g
            self._grow(bits, delta)
        return self

    def expandForMinArea(self, d, area, grid=None):
        a = _round(float(area) * _units.dbu * _units.dbu)
        n = d._bits()
        bits = (n & 10) or (n & 5)
        if bits & 10:
            other, cur = self._t - self._b, self._r - self._l
        else:
            other, cur = self._r - self._l, self._t - self._b
        if other <= 0:
            return self
        need = -((-a) // other)
        delta = need - cur
        if delta <= 0:
            return self
        if grid is not None:
            g = grid._x if bits & 10 else grid._y
            delta = -((-delta) // g) * g
        self._grow(bits, delta)
        return self

    def expandToGrid(self, grid, d=None):
        n = _dirbits(d)
        if n & 8: self._l = _snapd(self._l, grid._x, SnapType.FLOOR)
        if n & 4: self._b = _snapd(self._b, grid._y, SnapType.FLOOR)
        if n & 2: self._r = _snapd(self._r, grid._x, SnapType.CEIL)
        if n & 1: self._t = _snapd(self._t, grid._y, SnapType.CEIL)
        return self

    def merge(self, b, d=None):
        b = _bbox_of(b)
        n = _dirbits(d)
        if n & 8: self._l = min(self._l, b._l)
        if n & 4: self._b = min(self._b, b._b)
        if n & 2: self._r = max(self._r, b._r)
        if n & 1: self._t = max(self._t, b._t)
        return self

    def mergePoint(self, p):
        return self._set(min(self._l, p._x), min(self._b, p._y), max(self._r, p._x), max(self._t, p._y))

    def intersect(self, b, d=None):
        b = _bbox_of(b)
        n = _dirbits(d)
        if n & 8: self._l = max(self._l, b._l)
        if n & 4: self._b = max(self._b, b._b)
        if n & 2: self._r = min(self._r, b._r)
        if n & 1: self._t = min(self._t, b._t)
        return self

    def removeRegion(self, b):
        if b._l == self._l and b._r == self._r:
            if b._b == self._b:
                self._b = b._t
            elif b._t == self._t:
                self._t = b._b
            else:
                raise ValueError('region is not at an edge')
        elif b._b == self._b and b._t == self._t:
            if b._l == self._l:
                self._l = b._r
            elif b._r == self._r:
                self._r = b._l
            else:
                raise ValueError('region is not at an edge')
        else:
            raise ValueError('region is not at an edge')
        return self

    # -- grid
    def snap(self, grid, st=None):
        st = st or grid._st
        return self._move(_snapd(self._l, grid._x, st) - self._l, _snapd(self._b, grid._y, st) - self._b)

    def snapX(self, grid, st=None):
        st = st or grid._st
        return self._move(_snapd(self._l, grid._x, st) - self._l, 0)

    def snapY(self, grid, st=None):
        st = st or grid._st
        return self._move(0, _snapd(self._b, grid._y, st) - self._b)

    def snapTowards(self, grid, d):
        p = Point._db(self._l, self._b).snapTowards(grid, d)
        return self._move(p._x - self._l, p._y - self._b)

    # -- transforms
    def transform(self, t):
        x1, y1 = t._apply(self._l, self._b)
        x2, y2 = t._apply(self._r, self._t)
        inv = self.isInverted()
        self._set(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
        if inv:
            self._l, self._r = self._r, self._l
            self._b, self._t = self._t, self._b
        return self

    def mirrorX(self, y=0):
        return self.transform(Transform.mirrorX(y))

    def mirrorY(self, x=0):
        return self.transform(Transform.mirrorY(x))

    def rotate90(self, origin=None):
        return self.transform(Transform.rotate90(origin))

    def rotate180(self, origin=None):
        return self.transform(Transform.rotate180(origin))

    def rotate270(self, origin=None):
        return self.transform(Transform.rotate270(origin))

    def __eq__(self, o):
        return isinstance(o, Box) and o._t4() == self._t4()

    def __ne__(self, o):
        return not self.__eq__(o)

    def __hash__(self):
        return hash(self._t4())

    def __repr__(self):
        return 'Box(%s)' % ','.join(_fmt(v) for v in self._t4())

    __str__ = __repr__


def _dir_loc(d):
    return {1: Location.UPPER_CENTER, 2: Location.CENTER_RIGHT, 4: Location.LOWER_CENTER,
            8: Location.CENTER_LEFT, 3: Location.UPPER_RIGHT, 6: Location.LOWER_RIGHT,
            9: Location.UPPER_LEFT, 12: Location.LOWER_LEFT}.get(d.value, Location.CENTER_CENTER)


def _bbox_of(x):
    """A Box from a Box or anything with a bounding box."""
    if isinstance(x, Box):
        return x
    if hasattr(x, 'getBBox'):
        return x.getBBox()
    if hasattr(x, 'toBox'):
        return x.toBox()
    raise TypeError('no bounding box for %r' % (x,))


# ------------------------------------------------------------------ Transform

class Transform:
    __slots__ = ('_x', '_y', '_o')

    def __init__(self, *a):
        o = Orientation.R0
        if not a:
            x = y = 0
        elif isinstance(a[0], Point):
            x, y = a[0]._x, a[0]._y
            if len(a) > 1:
                o = a[1]
        else:
            x, y = _d(a[0]), _d(a[1])
            if len(a) > 2:
                o = a[2]
        self._x, self._y, self._o = x, y, o

    @classmethod
    def _db(cls, x, y, o):
        t = cls.__new__(cls)
        t._x, t._y, t._o = x, y, o
        return t

    def _apply(self, x, y):
        nx, ny = _orient_xy(self._o, x, y)
        return nx + self._x, ny + self._y

    offset = property(lambda s: Point._db(s._x, s._y))
    orientation = property(lambda s: s._o)
    xOffset = property(lambda s: _u(s._x))
    yOffset = property(lambda s: _u(s._y))

    def concat(self, t):
        """self applied first, then t."""
        o = self._o.concat(t._o)
        x, y = t._apply(self._x, self._y)
        return Transform._db(x, y, o)

    def invert(self):
        inv = Orientation._of_value(_ORIENT_INV[_minv(self._o._matrix())])
        x, y = _orient_xy(inv, -self._x, -self._y)
        return Transform._db(x, y, inv)

    def moveTowards(self, d, dist):
        dd = _d(dist)
        n = d._bits()
        return Transform._db(self._x + (dd if n & 2 else -dd if n & 8 else 0),
                             self._y + (dd if n & 1 else -dd if n & 4 else 0), self._o)

    @staticmethod
    def mirrorX(y=0):
        return Transform._db(0, 2 * _d(y), Orientation.MX)

    @staticmethod
    def mirrorY(x=0):
        return Transform._db(2 * _d(x), 0, Orientation.MY)

    @staticmethod
    def _rot(o, origin):
        if origin is None:
            return Transform._db(0, 0, o)
        x, y = _orient_xy(o, -origin._x, -origin._y)
        return Transform._db(x + origin._x, y + origin._y, o)

    @staticmethod
    def rotate90(origin=None):
        return Transform._rot(Orientation.R90, origin)

    @staticmethod
    def rotate180(origin=None):
        return Transform._rot(Orientation.R180, origin)

    @staticmethod
    def rotate270(origin=None):
        return Transform._rot(Orientation.R270, origin)

    def __eq__(self, o):
        return isinstance(o, Transform) and (o._x, o._y, o._o) == (self._x, self._y, self._o)

    def __repr__(self):
        return 'Transform(%s,%s,%r)' % (_fmt(self._x), _fmt(self._y), self._o)


# ------------------------------------------------------------------ Grid

class Grid:
    __slots__ = ('_x', '_y', '_st')

    def __init__(self, x=None, y=None, snapType=None):
        if isinstance(y, SnapType):
            y, snapType = None, y
        if x is None:
            from .gen import _current_grid
            x = _current_grid()
        self._x = _d(x)
        self._y = _d(y) if y is not None else self._x
        self._st = snapType or SnapType.CEIL

    def getSize(self): return _u(self._x)
    def getXSize(self): return _u(self._x)
    def getYSize(self): return _u(self._y)
    def getSnapType(self): return self._st
    def setSize(self, v): self._x = self._y = _d(v)
    def setXSize(self, v): self._x = _d(v)
    def setYSize(self, v): self._y = _d(v)
    def setSnapType(self, st): self._st = st

    def snap(self, v, st=None):
        return _u(_snapd(_d(v), self._x, st or self._st))

    def snapX(self, v, st=None):
        return _u(_snapd(_d(v), self._x, st or self._st))

    def snapY(self, v, st=None):
        return _u(_snapd(_d(v), self._y, st or self._st))

    def toCoord(self, n):
        return _u(self._x * n)

    def __repr__(self):
        return 'Grid(%s,%s,%r)' % (_fmt(self._x), _fmt(self._y), self._st)
