#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Physical components of the PyCell API: shapes, groupings, instances,
and the connectivity objects (Term, Net, Pin).

Every component belongs to the DloGen that was current when it was made;
positions are integer database units.
"""

import math

from .geo import (Box, Point, PointList, Transform, Direction, Location, Orientation,
                  PathStyle, TermType, SignalType, _d, _u, _fmt, _bbox_of, _half_ceil, _idiv)

__all__ = ['Component', 'PhysicalComponent', 'Shape', 'Rect', 'Polygon', 'Path', 'Text',
           'Dot', 'Line', 'Grouping', 'Instance', 'InstanceArray', 'Term', 'Net', 'Pin',
           'ShapeFilter', 'Font', 'TextDisplay', 'NameMapper']


def _gen():
    from .gen import DloGen
    g = DloGen.currentDloGen()
    if g is None:
        raise RuntimeError('No current DloGen.')
    return g


class ShapeFilter:
    """Which layers count for bounding boxes and placement; empty means all."""

    def __init__(self, layers=None):
        if layers is None:
            self._layers = None
        elif isinstance(layers, ShapeFilter):
            self._layers = None if layers._layers is None else list(layers._layers)
        elif isinstance(layers, (list, tuple)):
            self._layers = list(layers)
        else:
            self._layers = [layers]

    def includes(self, layer):
        return self._layers is None or layer in self._layers

    def getLayers(self):
        return list(self._layers or [])

    def __repr__(self):
        return 'ShapeFilter(%r)' % (self._layers,)


_ALL = ShapeFilter()


def _sf(f):
    """A ShapeFilter from a filter, a layer, a list of layers or None."""
    if f is None:
        return _ALL
    if isinstance(f, ShapeFilter):
        return f
    return ShapeFilter(f)


class NameMapper:
    def __init__(self, obj=None):
        self.obj = obj

    def __call__(self, name):
        return name


class Component:
    _kind = 'comp'

    def __init__(self, name=''):
        self._gen = _gen()
        self._name = name or ''
        self._owner = None
        self._props = {}
        self._gen._add_comp(self)

    def getName(self):
        return self._name

    def setName(self, n):
        self._name = n
        return self

    name = property(getName, setName)

    def getProps(self):
        return self._props

    props = property(getProps)

    def getDlo(self):
        return self._gen

    def getCompOwner(self):
        return self._owner or self._gen

    def destroy(self):
        if self._owner is not None:
            self._owner._remove(self)
        self._gen._remove_comp(self)

    @staticmethod
    def find(name=''):
        return _gen().findComp(name)


class PhysicalComponent(Component):
    """Placement and alignment through the bounding box; subclasses supply
    getBBox() and _transform(Transform)."""

    def bbox(self, filter=_ALL):
        return self.getBBox(filter)

    def _bb(self, filter):
        b = self.getBBox(_sf(filter))
        if b.isInverted():
            raise RuntimeError('component has no geometry on the filter layers')
        return b

    def transform(self, t):
        self._transform(t)
        return self

    def _move(self, dx, dy):
        if dx or dy:
            self._transform(Transform._db(dx, dy, Orientation.R0))
        return self

    def moveBy(self, dx, dy):
        return self._move(_d(dx), _d(dy))

    def moveTowards(self, d, dist):
        dd = _d(dist)
        n = d._bits()
        return self._move(dd if n & 2 else -dd if n & 8 else 0, dd if n & 1 else -dd if n & 4 else 0)

    def moveTo(self, *args, **kw):
        """moveTo(Point destination | x, y, handle=CENTER_CENTER, filter)"""
        args = list(args)
        if args and isinstance(args[0], Point):
            dest = args.pop(0)
        elif len(args) >= 2 and not isinstance(args[0], Location):
            dest = Point(args.pop(0), args.pop(0))
        else:
            dest = kw.pop('destination', None) or Point(kw.pop('x', 0), kw.pop('y', 0))
        handle = args.pop(0) if args else kw.pop('handle', kw.pop('loc', None))
        filter = args.pop(0) if args else kw.pop('filter', _ALL)
        b = self._bb(filter)
        x2, y2 = b._loc2(handle if handle is not None else Location.CENTER_CENTER)
        return self._move(_half_ceil(2 * dest._x - x2), _half_ceil(2 * dest._y - y2))

    def alignLocationToPoint(self, loc, point, filter=_ALL):
        return self.moveTo(point, loc, filter)

    def alignLocation(self, loc, refComp, refLoc=None, filter=_ALL, refFilter=None, offset=None):
        b = self._bb(filter)
        rb = _ref_bbox(refComp, refFilter if refFilter is not None else filter)
        rx2, ry2 = rb._loc2(refLoc if refLoc is not None else loc)
        x2, y2 = b._loc2(loc)
        dx, dy = _half_ceil(rx2 - x2), _half_ceil(ry2 - y2)
        if offset is not None:
            dx += offset._x
            dy += offset._y
        return self._move(dx, dy)

    def alignEdge(self, dir, refComp, refDir=None, filter=_ALL, refFilter=None, offset=None):
        b = self._bb(filter)
        rb = _ref_bbox(refComp, refFilter if refFilter is not None else filter)
        delta = _half_ceil(rb._coord2(refDir if refDir is not None else dir) - b._coord2(dir))
        if offset is not None:
            delta += _d(offset)
        return self._move(delta, 0) if dir.isXDir() else self._move(0, delta)

    def alignEdgeToCoord(self, dir, coord, filter=_ALL):
        b = self._bb(filter)
        delta = _half_ceil(2 * _d(coord) - b._coord2(dir))
        return self._move(delta, 0) if dir.isXDir() else self._move(0, delta)

    def alignEdgeToPoint(self, dir, point, filter=_ALL):
        b = self._bb(filter)
        c = point._x if dir.isXDir() else point._y
        delta = _half_ceil(2 * c - b._coord2(dir))
        return self._move(delta, 0) if dir.isXDir() else self._move(0, delta)

    def place(self, dir, refComp, distance, filter=_ALL, align=True, refFilter=None):
        b = self._bb(filter).copy()
        rb = _ref_bbox(refComp, refFilter if refFilter is not None else filter)
        x0, y0 = b._l, b._b
        b.place(dir, rb, _u(_d(distance)), align)
        return self._move(b._l - x0, b._b - y0)

    def abut(self, dir, refComp, filter=_ALL, align=True, refFilter=None):
        return self.place(dir, refComp, 0, filter, align, refFilter)

    def getSpacing(self, dir, refComp, filter=_ALL, refFilter=None):
        return self._bb(filter).getSpacing(dir, _ref_bbox(refComp, refFilter if refFilter is not None else filter))

    def overlaps(self, box, filter=_ALL, otherFilter=None):
        return self.getBBox(filter).overlaps(_ref_bbox(box, otherFilter if otherFilter is not None else filter))

    # -- geometric operations (new shapes on a result layer)
    def _region(self, filter=_ALL):
        import klayout.db as kdb
        from .out import component_region
        return component_region(self, _sf(filter))

    def _emit_region(self, region, layer):
        g = Grouping()
        for poly in region.each():
            if poly.holes():
                poly = poly.to_simple_polygon()     # holes joined by cut lines
                pts = [Point._db(p.x, p.y) for p in poly.each_point()]
            else:
                pts = [Point._db(p.x, p.y) for p in poly.each_point_hull()]
            if poly.is_box():
                bb = poly.bbox()
                g.add(Rect(layer, Box._db(bb.left, bb.bottom, bb.right, bb.top)))
            else:
                g.add(Polygon(layer, PointList(pts)))
        return g

    def _bool(self, op, comp, resultLayer, filter, compFilter):
        a = self._region(filter)
        b = comp._region(compFilter if compFilter is not None else filter)
        r = {'and': a & b, 'or': a + b, 'not': a - b, 'xor': a ^ b}[op]
        return self._emit_region(r.merged(), resultLayer)

    def fgAnd(self, comp, resultLayer, filter=_ALL, compFilter=None):
        return self._bool('and', comp, resultLayer, filter, compFilter)

    def fgOr(self, comp, resultLayer, filter=_ALL, compFilter=None):
        return self._bool('or', comp, resultLayer, filter, compFilter)

    def fgNot(self, comp, resultLayer, filter=_ALL, compFilter=None):
        return self._bool('not', comp, resultLayer, filter, compFilter)

    def fgXor(self, comp, resultLayer, filter=_ALL, compFilter=None):
        return self._bool('xor', comp, resultLayer, filter, compFilter)

    def fgSize(self, filter, sizeValue, resultLayer):
        r = self._region(filter).merged().sized(_d(sizeValue))
        return self._emit_region(r, resultLayer)

    def fgMerge(self, resultLayer=None, filter=None):
        r = self._region(filter).merged()
        if resultLayer is None:
            resultLayer = next(iter(c._layer for c in _leaves(self)), None)
        return self._emit_region(r, resultLayer)

    def snap(self, grid, st=None, filter=_ALL):
        b = self._bb(filter).copy()
        x0, y0 = b._l, b._b
        b.snap(grid, st)
        return self._move(b._l - x0, b._b - y0)

    def snapX(self, grid, st=None, filter=_ALL):
        b = self._bb(filter).copy()
        x0 = b._l
        b.snapX(grid, st)
        return self._move(b._l - x0, 0)

    def snapY(self, grid, st=None, filter=_ALL):
        b = self._bb(filter).copy()
        y0 = b._b
        b.snapY(grid, st)
        return self._move(0, b._b - y0)

    def snapTowards(self, grid, d, filter=_ALL):
        b = self._bb(filter).copy()
        x0, y0 = b._l, b._b
        b.snapTowards(grid, d)
        return self._move(b._l - x0, b._b - y0)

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

    def getGrid(self):
        from .geo import Grid
        return Grid(self._gen.tech.getGridResolution())

    def getImp(self):
        return self


def _ref_bbox(ref, filter):
    if isinstance(ref, Box):
        return ref
    if isinstance(ref, Point):
        return Box._db(ref._x, ref._y, ref._x, ref._y)
    return ref.getBBox(_sf(filter))


# ------------------------------------------------------------------ shapes

class Shape(PhysicalComponent):
    _kind = 'shape'

    def __init__(self, layer, name=''):
        self._layer = layer
        self._pin = None
        self._net = None
        super().__init__(name)

    def getLayer(self):
        return self._layer

    def setLayer(self, layer):
        self._layer = layer
        return self

    layer = property(getLayer, setLayer)

    def getPin(self):
        return self._pin

    def getNet(self):
        return self._net

    def setNet(self, net):
        if isinstance(net, str):
            net = self._gen._net(net)
        self._net = net
        return self

    def getColorMask(self):
        return 0

    def setColorMask(self, m):
        return self

    def getBBox(self, filter=_ALL):
        if not _sf(filter).includes(self._layer):
            return Box()
        return self._box().copy()

    def clone(self, nameMap=None, netMap=None):
        c = self._clone()
        c._props = dict(self._props)
        return c


class Rect(Shape):
    def __init__(self, layer, box, name=''):
        self._b = Box(box) if not isinstance(box, Box) else box.copy()
        super().__init__(layer, name)

    def _box(self):
        return self._b

    def _transform(self, t):
        self._b.transform(t)

    def _clone(self):
        return Rect(self._layer, self._b)

    def setBBox(self, box):
        self._b = Box(box) if not isinstance(box, Box) else box.copy()
        return self

    def __getattr__(self, n):
        # Rect has Box-like accessors (getLeft, setTop, expand, ...)
        if n.startswith('_'):
            raise AttributeError(n)
        b = object.__getattribute__(self, '_b')
        f = getattr(b, n)
        if callable(f):
            def call(*a, **k):
                r = f(*a, **k)
                return self if r is b else r
            return call
        return f

    left = property(lambda s: s._b.left, lambda s, v: setattr(s._b, 'left', v))
    right = property(lambda s: s._b.right, lambda s, v: setattr(s._b, 'right', v))
    bottom = property(lambda s: s._b.bottom, lambda s, v: setattr(s._b, 'bottom', v))
    top = property(lambda s: s._b.top, lambda s, v: setattr(s._b, 'top', v))

    def getLeft(self): return self._b.getLeft()
    def getRight(self): return self._b.getRight()
    def getBottom(self): return self._b.getBottom()
    def getTop(self): return self._b.getTop()
    def getWidth(self): return self._b.getWidth()
    def getHeight(self): return self._b.getHeight()
    def setLeft(self, v): self._b.setLeft(v); return self
    def setRight(self, v): self._b.setRight(v); return self
    def setBottom(self, v): self._b.setBottom(v); return self
    def setTop(self, v): self._b.setTop(v); return self
    def getCoord(self, d): return self._b.getCoord(d)
    def setCoord(self, d, v): self._b.setCoord(d, v); return self

    def expand(self, c):
        self._b.expand(c)
        return self

    def expandDir(self, d, c):
        self._b.expandDir(d, c)
        return self

    def expandForMinWidth(self, d, w, grid=None):
        self._b.expandForMinWidth(d, w, grid)
        return self

    def expandForMinArea(self, d, a, grid=None):
        self._b.expandForMinArea(d, a, grid)
        return self

    def expandToGrid(self, grid, d=None):
        self._b.expandToGrid(grid, d)
        return self

    def __repr__(self):
        return 'Rect(%r, %r)' % (self._layer, self._b)

    @staticmethod
    def fillBBoxWithRects(layer, box, width=None, height=None, spaceX=None, spaceY=None,
                          gapStyle=None, group=None):
        """Fill box with an array of width x height rectangles; returns the
        number made."""
        from .geo import GapStyle
        g = _gen()
        tech = g.tech
        if width is None:
            width = float(tech.getPhysicalRule('minWidth', layer))
        if height is None:
            height = width
        if spaceX is None:
            spaceX = float(tech.getPhysicalRule('minSpacing', layer))
        if spaceY is None:
            spaceY = spaceX
        gs = gapStyle if gapStyle is not None else GapStyle.MINIMUM
        grid = _d(tech.getGridResolution())
        xs = _fill_positions(box._l, box._r, _d(width), _d(spaceX), gs, grid)
        ys = _fill_positions(box._b, box._t, _d(height), _d(spaceY), gs, grid)
        w, h = _d(width), _d(height)
        n = 0
        for x in xs:
            for y in ys:
                r = Rect(layer, Box._db(x, y, x + w, y + h))
                if group is not None:
                    group.add(r)
                n += 1
        return n


def _fill_positions(lo, hi, w, s, gs, grid):
    """Lower edges of the rectangles fitting [lo, hi] (database units)."""
    from .geo import GapStyle
    length = hi - lo
    if length < w:
        return []
    n = (length + s) // (w + s)
    extra = length - (n * w + (n - 1) * s)
    g = grid or 1

    def center_offset():
        return ((extra // 2) // g) * g

    if gs == GapStyle.MINIMUM:
        return [lo + i * (w + s) for i in range(n)]
    if n == 1 or gs == GapStyle.MIN_CENTER:
        off = center_offset()
        return [lo + off + i * (w + s) for i in range(n)]
    gaps = n - 1
    if gs == GapStyle.EVEN_DISTRIBUTE:
        inc = ((extra // gaps) // g) * g
        return [lo + i * (w + s + inc) for i in range(n)]
    # DISTRIBUTE: whole grid units of the extra length, earlier gaps first
    units = extra // g
    q, r = divmod(units, gaps)
    out, x = [], lo
    for i in range(n):
        out.append(x)
        x += w + s + (q + (1 if i < r else 0)) * g
    return out


class Polygon(Shape):
    def __init__(self, layer, points, name=''):
        self._pts = PointList(points) if not isinstance(points, PointList) else points.copy()
        super().__init__(layer, name)

    def _box(self):
        return self._pts.getBBox()

    def _transform(self, t):
        self._pts.transform(t)

    def _clone(self):
        return Polygon(self._layer, self._pts)

    def getPoints(self):
        return self._pts.copy()

    def setPoints(self, pts):
        self._pts = PointList(pts)
        return self


class Line(Polygon):
    def _clone(self):
        return Line(self._layer, self._pts)


class Path(Shape):
    def __init__(self, layer, width, points, style=PathStyle.TRUNCATE, beginExt=0, endExt=0, name=''):
        if isinstance(width, (list, tuple, PointList)) and not isinstance(points, (list, tuple, PointList)):
            width, points = points, width
        self._w = _d(width)
        self._pts = PointList(points) if not isinstance(points, PointList) else points.copy()
        self._style = style
        self._bext = _d(beginExt)
        self._eext = _d(endExt)
        super().__init__(layer, name)

    def _poly(self):
        from . import pathgeo
        return pathgeo.path_polygon(self._pts, self._w, self._style, self._bext, self._eext)

    def _region(self, filter=None):
        from . import pathgeo
        return pathgeo.path_region(self._pts, self._w, self._style, self._bext, self._eext)

    def _box(self):
        from . import pathgeo
        b = Box()
        for x, y in pathgeo.boundary(self._pts, self._w, self._style, self._bext, self._eext):
            b.mergePoint(Point._db(x, y))
        return b

    def _transform(self, t):
        self._pts.transform(t)

    def _clone(self):
        return Path(self._layer, _u(self._w), self._pts, self._style, _u(self._bext), _u(self._eext))

    def getWidth(self):
        return _u(self._w)

    def setWidth(self, w):
        self._w = _d(w)
        return self

    def getPoints(self):
        return self._pts.copy()

    def setPoints(self, pts):
        self._pts = PointList(pts)
        return self

    def getNumPoints(self):
        return len(self._pts)

    def getStyle(self):
        return self._style

    def setStyle(self, st):
        self._style = st
        return self

    def getBeginExt(self):
        return _u(self._bext)

    def getEndExt(self):
        return _u(self._eext)

    def setBeginExt(self, v):
        self._bext = _d(v)
        return self

    def setEndExt(self, v):
        self._eext = _d(v)
        return self

    def isOrthogonal(self):
        return all(a._x == b._x or a._y == b._y for a, b in zip(self._pts, self._pts[1:]))

    def getBoundary(self):
        from . import pathgeo
        return PointList([Point._db(x, y) for x, y in
                          pathgeo.boundary(self._pts, self._w, self._style, self._bext, self._eext)])


class Dot(Shape):
    def __init__(self, layer, origin, width=0, height=0, name=''):
        self._o = origin.copy()
        self._w, self._h = _d(width), _d(height)
        super().__init__(layer, name)

    def _box(self):
        return Box._db(self._o._x - self._w // 2, self._o._y - self._h // 2,
                       self._o._x + self._w - self._w // 2, self._o._y + self._h - self._h // 2)

    def _transform(self, t):
        self._o.transform(t)

    def _clone(self):
        return Dot(self._layer, self._o, _u(self._w), _u(self._h))


class Font:
    STICK, EURO_STYLE, GOTHIC, MATH, ROMAN, SCRIPT, MIL_SPEC, SWEDISH, FIXED = range(9)


# Stick font advance widths, in 1/21 of the text height
_STICK = {}
for _units_w, _cs in {8: 'Iil|', 10: '!,.:;[]`j\'', 12: 'ft', 13: 'r', 14: '()/\\{}',
                16: ' *JTvy', 17: '1Lksxz', 18: '"?FVYce', 19: 'AEabdghnopqu',
                20: '$023456789SXZ_', 21: '#BCDGKPR', 22: 'HNOQU^w', 24: '%<>MW~',
                25: '&', 26: '+-=', 27: '@', 30: 'm'}.items():
    for _c in _cs:
        _STICK[_c] = _units_w


def _text_box(text, h, align):
    """Bounding box of a stick-font label at the origin (database units),
    before orientation: as the PyCell runtime computes it."""
    w = int(sum(_STICK.get(c, 21) for c in text) * h / 21 + 1 + 0.5)
    asc = h + 1
    desc = (11 * h) // 21
    ix, iy = align._xy()
    if ix == 0:
        l = 0
    elif ix == 2:
        l = -w
    else:
        l = -(w // 2)
    if iy == 0:                       # LOWER: baseline at the origin
        b = -desc
    elif iy == 2:                     # UPPER: top at the origin
        b = -(asc + desc)
    else:                             # CENTER: baseline half a height down
        b = math.floor(-h / 2 - desc)
    return l, b, l + w, b + asc + desc


class Text(Shape):
    def __init__(self, layer, text, origin=None, height=0, location=None, orient=None,
                 font=None, overbar=False, visible=True, drafting=False, name=''):
        self._text = text
        self._o = origin.copy() if origin is not None else Point()
        self._h = _d(height)
        self._align = location if location is not None else Location.UPPER_LEFT
        self._orient = orient if orient is not None else Orientation.R0
        self._font = font if font is not None else Font.STICK
        self._overbar, self._visible, self._drafting = overbar, visible, drafting
        super().__init__(layer, name)

    def getAlignment(self): return self._align
    def setAlignment(self, loc): self._align = loc; return self
    def getOrientation(self): return self._orient
    def setOrientation(self, o): self._orient = o; return self
    def getFont(self): return self._font
    def setFont(self, f): self._font = f; return self
    def setHeight(self, h): self._h = _d(h); return self
    def setOrigin(self, p): self._o = p.copy(); return self
    def hasOverbar(self): return self._overbar
    def setOverbar(self, v): self._overbar = v; return self
    def isVisible(self): return self._visible
    def setVisible(self, v): self._visible = v; return self
    def isDrafting(self): return self._drafting
    def setDrafting(self, v): self._drafting = v; return self

    def _box(self):
        l, b, r, t = _text_box(self._text, self._h, self._align)
        bx = Box._db(l, b, r, t)
        bx.transform(Transform._db(self._o._x, self._o._y, self._orient))
        return bx

    def _transform(self, t):
        self._o.transform(t)
        self._orient = self._orient.concat(t._o)

    def _clone(self):
        return Text(self._layer, self._text, self._o, _u(self._h), self._align, self._orient)

    def getText(self):
        return self._text

    def setText(self, s):
        self._text = s
        return self

    def getOrigin(self):
        return self._o.copy()

    def getHeight(self):
        return _u(self._h)


class TextDisplay(Text):
    pass


# ------------------------------------------------------------------ grouping

class Grouping(PhysicalComponent):
    _kind = 'grouping'

    def __init__(self, name='', components=None):
        self._comps = []
        super().__init__(name)
        if components:
            for c in components:
                self.add(c)

    def add(self, comp):
        if isinstance(comp, (list, tuple)):
            for c in comp:
                self.add(c)
            return self
        if comp is None:
            return self
        if comp._owner is not None and comp._owner is not self:
            comp._owner._remove(comp)
        if comp not in self._comps:
            self._comps.append(comp)
        comp._owner = self
        return self

    def _remove(self, comp):
        if comp in self._comps:
            self._comps.remove(comp)
        comp._owner = None

    def remove(self, comp):
        self._remove(comp)
        return self

    def getComps(self):
        return list(self._comps)

    def getComp(self, i):
        return self._comps[i]

    def getLeafComps(self):
        out = []
        for c in self._comps:
            if isinstance(c, Grouping):
                out.extend(c.getLeafComps())
            else:
                out.append(c)
        return out

    def __len__(self):
        return len(self._comps)

    def __iter__(self):
        return iter(list(self._comps))

    def __getitem__(self, i):
        return self._comps[i]

    def __contains__(self, c):
        return c in self._comps

    def getBBox(self, filter=_ALL):
        b = Box()
        filter = _sf(filter)
        for c in self._comps:
            cb = c.getBBox(filter)
            if not cb.isInverted():
                b.merge(cb)
        return b

    def _transform(self, t):
        for c in self._comps:
            c._transform(t)

    def ungroup(self, owner=None):
        for c in list(self._comps):
            c._owner = None
            if owner is not None:
                owner.add(c)
        self._comps = []
        self._gen._remove_comp(self)

    def flatten(self):
        return self.ungroup()

    def destroy(self):
        for c in list(self._comps):
            c.destroy()
        self._comps = []
        super().destroy()

    def clone(self, nameMap=None, netMap=None):
        return Grouping('', [c.clone() for c in self._comps])

    def isPersistent(self):
        return False

    def makePersistent(self):
        return self

    def __repr__(self):
        return 'Grouping(%r)' % self._name


# ------------------------------------------------------------------ instances

class Instance(PhysicalComponent):
    _kind = 'instance'

    def __init__(self, dloName, params=None, nodeSpec=None, name='', trans=None):
        g = _gen()
        parts = dloName.split('/')
        if len(parts) == 1:
            lib, cell, view = g.getLib().getName(), parts[0], 'layout'
        elif len(parts) == 2:
            lib, cell, view = parts[0], parts[1], 'layout'
        else:
            lib, cell, view = parts[:3]
        self._lib, self._cell, self._view = lib, cell, view
        self._params = dict(params) if params else {}
        self._trans = trans if trans is not None else Transform()
        self._m = None
        self._g = g
        self._nodes = nodeSpec
        super().__init__(name)

    @property
    def _master(self):
        if self._m is None:
            self._m = self._g._master(self._lib, self._cell, self._view, self._params)
        return self._m

    def setParams(self, params):
        self._params = dict(params) if params else {}
        self._m = None
        return self

    def getParamSpecs(self):
        from .gen import param_specs
        return param_specs(self._lib, self._cell, self._view)

    def getMaster(self):
        return self._master

    def getMasterName(self):
        return '%s/%s/%s' % (self._lib, self._cell, self._view)

    def getParams(self):
        return dict(self._params)

    def getTransform(self):
        return self._trans

    def setTransform(self, t):
        self._trans = t
        return self

    def getOrigin(self):
        return self._trans.offset

    def getOrientation(self):
        return self._trans.orientation

    def getBBox(self, filter=_ALL):
        b = self._master.getBBox(_sf(filter)).copy()
        if b.isInverted():
            return b
        return b.transform(self._trans)

    def _transform(self, t):
        self._trans = self._trans.concat(t)

    def findInstTerm(self, name=''):
        terms = self._master._terms
        if not name:
            name = next(iter(terms), None)
        t = terms.get(name)
        return InstTerm(self, t) if t is not None else None

    def getInstTerms(self):
        return [InstTerm(self, t) for t in self._master._terms.values()]

    def getInstPins(self):
        return [p for t in self.getInstTerms() for p in t.getInstPins()]

    def _sub_transform(self, index=None):
        return self._trans

    def clone(self, nameMap=None, netMap=None):
        return Instance(self.getMasterName(), self._params, self._nodes, '', self._trans)


class InstanceArray(Instance):
    def __init__(self, dloName, dX, dY, numRows, numCols, params=None, nodeSpec=None,
                 name='', trans=None):
        self._dx, self._dy = _d(dX), _d(dY)
        self._rows, self._cols = int(numRows), int(numCols)
        super().__init__(dloName, params, nodeSpec, name, trans)

    def _sub_transform(self, index=None):
        r, c = index or (0, 0)
        return Transform._db(c * self._dx, r * self._dy, Orientation.R0).concat(self._trans)

    def getMemberRefs(self):
        return [InstanceArrayRef(self, r, c) for r in range(self._rows) for c in range(self._cols)]

    def getNumRows(self):
        return self._rows

    def getNumCols(self):
        return self._cols

    def getBBox(self, filter=_ALL):
        b = self._master.getBBox(_sf(filter)).copy()
        if b.isInverted():
            return b
        b._r += self._dx * (self._cols - 1)
        b._t += self._dy * (self._rows - 1)
        return b.transform(self._trans)


# ------------------------------------------------------------------ connectivity

class Term:
    def __init__(self, name, termType=TermType.INPUT_OUTPUT):
        self._gen = _gen()
        self._name = name
        self._type = termType
        self._pins = []
        self._net = None
        self._gen._terms[name] = self

    def getName(self): return self._name
    def getTermType(self): return self._type
    def setTermType(self, t): self._type = t
    def getPins(self): return list(self._pins)
    def getNet(self): return self._net
    name = property(getName)

    def addPin(self, pin):
        self._pins.append(pin)
        return pin

    @staticmethod
    def find(name=''):
        g = _gen()
        if not name:
            return next(iter(g._terms.values()), None)
        return g._terms.get(name)

    def setMustJoin(self, term=None):
        self._must = term
        return self

    def getMustJoinTerms(self):
        m = getattr(self, '_must', None)
        return [m] if m is not None else []

    def setName(self, n):
        g = self._gen
        g._terms.pop(self._name, None)
        self._name = n
        g._terms[n] = self

    def destroy(self):
        self._gen._terms.pop(self._name, None)

    def setNetOverride(self, *a):
        pass


class Net:
    def __init__(self, name='', signalType=SignalType.SIGNAL):
        self._gen = _gen()
        self._name = name
        self._type = signalType
        self._gen._nets[name] = self

    def getName(self): return self._name
    name = property(getName)

    def getSignalType(self): return self._type
    def setSignalType(self, t): self._type = t

    @staticmethod
    def find(name=''):
        return _gen()._nets.get(name)


class Pin:
    def __init__(self, pinName, termName=None, shape=None):
        self._gen = _gen()
        self._name = pinName
        tn = termName if termName is not None else pinName
        self._term = self._gen._terms.get(tn) or Term(tn)
        self._term.addPin(self)
        self._shapes = []
        if shape is not None:
            self.addShape(shape)
        self._gen._pins[pinName] = self

    def getName(self): return self._name
    name = property(getName)

    def getTerm(self): return self._term

    def addShape(self, shape):
        for sh in (shape if isinstance(shape, (list, tuple)) else [shape]):
            if sh not in self._shapes:
                self._shapes.append(sh)
            sh._pin = self
        return self

    def removeShape(self, shape):
        for sh in (shape if isinstance(shape, (list, tuple)) else [shape]):
            if sh in self._shapes:
                self._shapes.remove(sh)
                sh._pin = None
        return self

    def getShapes(self):
        return list(self._shapes)

    def getLayers(self):
        out = []
        for sh in self._shapes:
            if sh._layer not in out:
                out.append(sh._layer)
        return out

    def getBBox(self, filter=None):
        b = Box()
        for sh in self._shapes:
            cb = sh.getBBox(filter)
            if not cb.isInverted():
                b.merge(cb)
        return b

    @staticmethod
    def find(name=''):
        g = _gen()
        if not name:
            return next(iter(g._pins.values()), None)
        return g._pins.get(name)

    def setName(self, n):
        self._gen._pins.pop(self._name, None)
        self._name = n
        self._gen._pins[n] = self

    def destroy(self):
        for sh in self._shapes:
            sh._pin = None
        self._gen._pins.pop(self._name, None)

    def setAccessDir(self, d):
        self._access = d
        return self

    def getAccessDir(self):
        return getattr(self, '_access', None)

    def setAuthorPrefLayer(self, l):
        self._pref = l
        return self


class CompoundComponent(Grouping):
    """A Grouping that can be locked against membership changes."""

    def __init__(self, name='', components=None):
        self._locked = False
        super().__init__(name, components)

    def lock(self):
        self._locked = True
        return self

    def unlock(self):
        self._locked = False
        return self

    def isLocked(self):
        return self._locked

    def clone(self, nameMap=None, netMap=None):
        c = CompoundComponent('', [x.clone() for x in self._comps])
        c._locked = self._locked
        return c


class _Unsupported(PhysicalComponent):
    def __init__(self, *a, **k):
        raise NotImplementedError('%s is not supported yet' % type(self).__name__)


class Contact(_Unsupported): pass
class ContactRing(_Unsupported): pass
class AbutContact(_Unsupported): pass
class Bar(_Unsupported): pass
def _offset_points(pts, dist):
    """Shift an orthogonal/45-degree polyline 'dist' to the left of its
    direction of travel (database units)."""
    if not dist:
        return [Point._db(p._x, p._y) for p in pts]
    import klayout.db as kdb
    segs = []
    for a, b in zip(pts, pts[1:]):
        dx, dy = b._x - a._x, b._y - a._y
        n = (dx * dx + dy * dy) ** 0.5
        if not n:
            continue
        from .geo import _round
        ox, oy = _round(-dy / n * dist), _round(dx / n * dist)
        segs.append(((a._x + ox, a._y + oy), (b._x + ox, b._y + oy)))
    out = [segs[0][0]]
    for (p1, p2), (q1, q2) in zip(segs, segs[1:]):
        d1 = (p2[0] - p1[0], p2[1] - p1[1])
        d2 = (q2[0] - q1[0], q2[1] - q1[1])
        den = d1[0] * d2[1] - d1[1] * d2[0]
        if abs(den) < 1e-12:
            out.append(p2)
            continue
        t = ((q1[0] - p1[0]) * d2[1] - (q1[1] - p1[1]) * d2[0]) / den
        out.append((p1[0] + t * d1[0], p1[1] + t * d1[1]))
    out.append(segs[-1][1])
    from .geo import _round
    return [Point._db(_round(x), _round(y)) for x, y in out]


def _justify_offset(justify, width, sep):
    if justify is None or justify == Direction.EAST_WEST:
        return 0
    if justify == Direction.EAST:
        return sep + width // 2
    if justify == Direction.WEST:
        return -(sep + width // 2)
    raise ValueError('justification must be EAST, WEST or EAST_WEST')


def _move_end(pts, begin, end):
    """Retract the first point by 'begin' and the last by 'end' along
    their segments (negative values extend)."""
    pts = [p.copy() for p in pts]
    for idx, nb, amt in ((0, 1, begin), (-1, -2, end)):
        if not amt or len(pts) < 2:
            continue
        a, b = pts[idx], pts[nb]
        dx, dy = b._x - a._x, b._y - a._y
        n = (dx * dx + dy * dy) ** 0.5
        if n:
            from .geo import _round
            a._x += _round(dx / n * amt)
            a._y += _round(dy / n * amt)
    return pts


class MultiPath(CompoundComponent):
    """A master path plus sub-paths derived from it."""

    def __init__(self, layer, points, width=None, justify=Direction.EAST_WEST, sep=0,
                 style=PathStyle.TRUNCATE, beginExt=0, endExt=0, choppable=True,
                 chopBoxes=None, node='', masterName='', name=''):
        super().__init__(name)
        if width is None:
            width = float(self._gen.tech.getPhysicalRule('minWidth', layer))
        self._w = _d(width)
        self._ref = PointList(points)
        off = _justify_offset(justify, self._w, _d(sep))
        self._pts = PointList(_offset_points(self._ref, off))
        self._master = Path(layer, width, self._pts, style, beginExt, endExt, masterName)
        self.add(self._master)
        self._subpaths = {masterName or 'master': self._master}

    def getMasterPathName(self):
        return self._master._name

    def getSubpathPoints(self, name=''):
        p = self._subpaths.get(name) if name else self._master
        if p is None:
            raise ValueError('no subpath %r' % name)
        return p.getPoints()

    def createEnclosureSubpath(self, layer, encl=None, beginEncl=None, endEncl=None,
                               choppable=True, node='', name=''):
        if encl is None:
            encl = float(self._gen.tech.getPhysicalRule('minEnclosure', self._master._layer, layer))
        e = _d(encl)
        be = _d(beginEncl) if beginEncl is not None else e
        ee = _d(endEncl) if endEncl is not None else e
        pts = _move_end(self._master._pts, be, ee)
        p = Path(layer, _u(self._w - 2 * e), PointList(pts), PathStyle.TRUNCATE, 0, 0, name)
        self.add(p)
        if name:
            self._subpaths[name] = p
        return self

    def createOffsetSubpath(self, layer, width=None, justify=Direction.EAST_WEST, sep=0,
                            beginOffset=0, endOffset=0, choppable=True, node='', name=''):
        if width is None:
            width = float(self._gen.tech.getPhysicalRule('minWidth', layer))
        w = _d(width)
        if justify == Direction.EAST:
            off = self._w // 2 + _d(sep) + w // 2
        elif justify == Direction.WEST:
            off = -(self._w // 2 + _d(sep) + w // 2)
        else:
            off = 0
        pts = _offset_points(self._master._pts, off)
        pts = _move_end(pts, -_d(beginOffset), -_d(endOffset))
        p = Path(layer, width, PointList(pts), PathStyle.TRUNCATE, 0, 0, name)
        self.add(p)
        if name:
            self._subpaths[name] = p
        return self

    @staticmethod
    def genJustifyPathPoints(refPoints, width=0, justify=Direction.EAST_WEST, sep=0,
                             subWidth=0, beginOffset=0, endOffset=0):
        off = _justify_offset(justify, _d(width) + _d(subWidth), _d(sep))
        pts = _offset_points(PointList(refPoints), off)
        return PointList(_move_end(pts, -_d(beginOffset), -_d(endOffset)))
class RouteTarget(_Unsupported): pass
class PhysicalCompRef(PhysicalComponent):
    """A component inside an instance, seen from the current design.
    Moving it moves the top-level instance that contains it."""

    def __init__(self, path, chain, comp):
        # not a component of the design: no registration
        self._path = path
        self._chain = chain          # [(instance, member index or None), ...] top first
        self._comp = comp
        self._gen = chain[0][0]._gen if chain else _gen()
        self._owner = None
        self._name = comp._name if comp is not None else None
        self._props = comp._props if comp is not None else {}

    def _transform_chain(self):
        t = Transform()
        for inst, idx in reversed(self._chain):
            t = t.concat(inst._sub_transform(idx))
        return t

    def getBBox(self, filter=_ALL):
        b = self._comp.getBBox(_sf(filter)).copy() if self._comp is not None else Box()
        if b.isInverted():
            return b
        return b.transform(self._transform_chain())

    def _transform(self, t):
        self.getTopInst()._transform(t)

    def getTopInst(self):
        return self._chain[0][0]

    def getPathName(self):
        return self._path

    def getParentPathName(self):
        return self._path.rpartition('/')[0]

    def getParentPathTransform(self):
        return self._transform_chain()

    def getComp(self):
        return self._comp

    def getLayer(self):
        return self._comp.getLayer()

    def destroy(self):
        pass


class InstanceArrayRef(PhysicalCompRef):
    """One member of an InstanceArray."""

    def __init__(self, array, row, col):
        PhysicalCompRef.__init__(self, '%s[%d,%d]' % (array._name, row, col), [(array, (row, col))], None)
        self._array, self._row, self._col = array, row, col

    def getBBox(self, filter=_ALL):
        b = self._array._master.getBBox(_sf(filter)).copy()
        if b.isInverted():
            return b
        return b.transform(self._array._sub_transform((self._row, self._col)))

    def getMaster(self):
        return self._array._master


class DualCoordValue:
    def __init__(self, v1=0, v2=None):
        self.v1, self.v2 = v1, v2 if v2 is not None else v1


ulist = list

__all__ += ['CompoundComponent', 'Contact', 'ContactRing', 'AbutContact', 'Bar', 'MultiPath',
            'RouteTarget', 'PhysicalCompRef', 'InstanceArrayRef', 'DualCoordValue', 'ulist']


def makeLineOfRects(point, dir, layer, width, pitch, count):
    """count width x width rectangles from point in direction dir at the
    given pitch, on the right-hand side of the line; returns a Grouping of
    the first and last."""
    w, pt = _d(width), _d(pitch)
    n = dir.value
    sx = 1 if n == 2 else -1 if n == 8 else 0
    sy = 1 if n == 1 else -1 if n == 4 else 0
    rects = []
    for i in range(int(count)):
        x, y = point._x + sx * pt * i, point._y + sy * pt * i
        if n == 2:
            b = (x, y - w, x + w, y)
        elif n == 1:
            b = (x, y, x + w, y + w)
        elif n == 8:
            b = (x - w, y, x, y + w)
        else:
            b = (x - w, y - w, x, y)
        rects.append(Rect(layer, Box._db(*b)))
    g = Grouping()
    if rects:
        g.add(rects[0])
        if len(rects) > 1:
            g.add(rects[-1])
    return g


def _leaves(c):
    if isinstance(c, Grouping):
        out = []
        for x in c._comps:
            out.extend(_leaves(x))
        return out
    return [c]


class InstTerm:
    """A terminal of an instance's master, seen from the current design."""

    def __init__(self, inst, term):
        self._inst, self._term = inst, term
        self._net = None

    def getInst(self):
        return self._inst

    def getTermName(self):
        return self._term._name

    getName = getTermName

    def getInstPins(self):
        return [InstPin(self._inst, p) for p in self._term._pins]

    def findInstPin(self, name=''):
        for p in self._term._pins:
            if not name or p._name == name:
                return InstPin(self._inst, p)
        return None

    def getNet(self):
        return self._net

    def setNet(self, net):
        self._net = net
        return self

    @staticmethod
    def find(name, inst):
        return inst.findInstTerm(name)


class InstPin:
    """A pin of an instance's master, seen from the current design."""

    def __init__(self, inst, pin):
        self._inst, self._pin = inst, pin

    def getName(self):
        return self._pin._name

    def getShapeRefs(self):
        return [PhysicalCompRef('%s/%s' % (self._inst._name, sh._name or ''), [(self._inst, None)], sh)
                for sh in self._pin._shapes]

    def getBBox(self, filter=None):
        b = Box()
        for r in self.getShapeRefs():
            rb = r.getBBox(filter)
            if not rb.isInverted():
                b.merge(rb)
        return b

    def getInstTerm(self):
        return InstTerm(self._inst, self._pin._term)


__all__ += ['InstTerm', 'InstPin', 'makeLineOfRects']
