#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""The PyCell-style layout API as SKILL functions, for SKILL++ PCell
libraries written against it (make_Box, Add, MoveBy, ...).

Semantics follow the PyCell API reference (ParamArray, ParamSpecArray, Box,
Rect, Grouping, ...). Shapes are kept as Python objects and written out
through klayout when the cell is finished.
"""

class Props(dict):
    """A SKILL property bag: obj->name is nil when the property is absent."""
    def __missing__(self, key):
        return None


def plist(items):
    """(name value name value ...) -> Props"""
    return Props(zip(items[0::2], items[1::2]))


def read_cdf(text, read_datum):
    """A cell's CDF (cdfData SKILL text, e.g. from oadb's data.dm reader):
    ->parameters is a list of parameters with ->name, ->defValue, ..."""
    cdf = plist(read_datum(text))
    cdf['parameters'] = [plist(p) for p in cdf['parameters'] or []]
    return cdf


class CellView(Props):
    """The PCell's cellview: ->parameters (values given for this instance),
    ->cell (with the cell's CDF), ->libName, ->cellName, ->viewName."""
    def __init__(self, lib, cell, view='layout', parameters=None, cdf=None):
        super().__init__(libName=lib, cellName=cell, viewName=view,
                         parameters=Props(parameters or {}),
                         cell=Props(name=cell, libName=lib, cdf=cdf))


class ParamArray(dict):
    """Name -> value; Add returns the array so calls can chain."""
    def __repr__(self):
        return 'ParamArray(%s)' % dict.__repr__(self)


class ParamSpecArray(dict):
    pass


class LibClass:
    name = 'Lib'


class TechClass:
    name = 'Tech'


Lib = LibClass()
Tech = TechClass()

_state = {'cellview': None, 'tech': None, 'comps': [], 'pins': {}, 'terms': {}}


# ---- enumerations -------------------------------------------------------------
# Direction->WEST, Location->LOWER_LEFT, ... evaluate to the constant's name;
# the compass directions are also bare globals (WEST, EAST_WEST, ...).

class Enum(dict):
    def __init__(self, name, values):
        super().__init__({v: v for v in values})
        self.name = name

    def __missing__(self, key):
        raise KeyError('%s has no value %s' % (self.name, key))


DIRECTIONS = ['NORTH', 'SOUTH', 'EAST', 'WEST', 'NORTH_SOUTH', 'EAST_WEST',
              'NORTH_EAST', 'NORTH_WEST', 'SOUTH_EAST', 'SOUTH_WEST', 'ANY', 'NONE']
LOCATIONS = ['LOWER_LEFT', 'LOWER_CENTER', 'LOWER_RIGHT', 'CENTER_LEFT', 'CENTER_CENTER',
             'CENTER_RIGHT', 'UPPER_LEFT', 'UPPER_CENTER', 'UPPER_RIGHT']
Direction = Enum('Direction', DIRECTIONS)
Location = Enum('Location', LOCATIONS)
Orientation = Enum('Orientation', ['R0', 'R90', 'R180', 'R270', 'MX', 'MY', 'MXR90', 'MYR90'])
TermType = Enum('TermType', ['INPUT', 'OUTPUT', 'INPUT_OUTPUT', 'SWITCH', 'JUMPER', 'UNUSED', 'TRISTATE'])
GapStyle = Enum('GapStyle', ['MINIMUM', 'DISTRIBUTE', 'MIN_CENTER'])
SnapType = Enum('SnapType', ['CEIL', 'FLOOR', 'ROUND'])


def _sides(d):
    """Which edges a direction names: subset of {'N','S','E','W'}."""
    return {'NORTH': 'N', 'SOUTH': 'S', 'EAST': 'E', 'WEST': 'W', 'NORTH_SOUTH': 'NS',
            'EAST_WEST': 'EW', 'NORTH_EAST': 'NE', 'NORTH_WEST': 'NW', 'SOUTH_EAST': 'SE',
            'SOUTH_WEST': 'SW', 'ANY': 'NSEW'}.get(d, '')


# ---- coordinates --------------------------------------------------------------
# Coordinates are float user units (microns), as in the PyCell API. An iCoord
# is a coordinate snapped to the manufacturing grid.

def _q(x):
    return round(float(x), 9)


def grid():
    return _state.get('grid') or 0.001


def snap(x, how='ROUND', step=None):
    step = float(step) if step else grid()
    n = float(x) / step
    import math
    n = {'ROUND': lambda v: math.floor(v + 0.5), 'CEIL': lambda v: math.ceil(v - 1e-9),
         'FLOOR': lambda v: math.floor(v + 1e-9)}[how](n)
    return _q(n * step)


class iCoord(float):
    pass


def make_iCoord(x=0):
    if isinstance(x, (list, tuple)):
        return [make_iCoord(e) for e in x]
    return iCoord(snap(x))


def ToFloat(x):
    return float(x)


def ToUU(x):
    return float(x)


def Grid(cls=None):
    return grid()


def Snap(x):
    return iCoord(snap(x))


def Bisect(x):
    """Half of x, on the grid (rounded down, consistently for negative values)."""
    return iCoord(snap(float(x) / 2, 'FLOOR'))


def _rounding(how):
    def f(snaptype, step, value):
        return snap(value, how, step)
    f.__name__ = how.capitalize()
    return f


Round, Ceil, Floor = _rounding('ROUND'), _rounding('CEIL'), _rounding('FLOOR')


def _num(x):
    return float(x) if isinstance(x, iCoord) else x


def Plus(*args):
    if any(isinstance(a, str) for a in args):
        return ''.join(str(a) for a in args)
    if any(isinstance(a, Point) for a in args):
        r = Point(0, 0)
        for a in args:
            r = Point(r.x + a.x, r.y + a.y)
        return r
    r = sum(_num(a) for a in args)
    return iCoord(r) if all(isinstance(a, (iCoord, int)) for a in args) and any(isinstance(a, iCoord) for a in args) else r


def Minus(a, *rest):
    if not rest:
        return iCoord(-a) if isinstance(a, iCoord) else -a
    if isinstance(a, Point):
        r = a
        for b in rest:
            r = Point(r.x - b.x, r.y - b.y)
        return r
    r = _num(a) - sum(_num(b) for b in rest)
    return iCoord(r) if isinstance(a, iCoord) and all(isinstance(b, (iCoord, int)) for b in rest) else r


def Mult(*args):
    r = 1
    for a in args:
        r *= _num(a)
    return iCoord(snap(r)) if any(isinstance(a, iCoord) for a in args) and \
        all(isinstance(a, (iCoord, int)) for a in args) else r


def Div(a, b):
    return float(a) / float(b)


def Mod(a, b):
    return a % b


def _cmp(op, name):
    def f(a, b):
        return op(_q(a), _q(b))
    f.__name__ = name
    return f


import operator
Equalp = _cmp(operator.eq, 'Equalp')
Nequalp = _cmp(operator.ne, 'Nequalp')
Greaterp = _cmp(operator.gt, 'Greaterp')
Lessp = _cmp(operator.lt, 'Lessp')
Geqp = _cmp(operator.ge, 'Geqp')
Leqp = _cmp(operator.le, 'Leqp')


def make_Int(x=0):
    return int(float(x))


def make_Float(x=0.0):
    return float(x)


def make_Str(x=''):
    if isinstance(x, float) and x.is_integer() and not isinstance(x, iCoord):
        return str(x)
    return str(x)


# ---- points and boxes -----------------------------------------------------------

class Point:
    def __init__(self, x=0, y=0):
        self.x, self.y = iCoord(_q(x)), iCoord(_q(y))

    def __getitem__(self, k):
        return {'x': self.x, 'y': self.y}.get(k)

    def __eq__(self, o):
        return isinstance(o, Point) and _q(self.x) == _q(o.x) and _q(self.y) == _q(o.y)

    def __repr__(self):
        return 'Point(%g, %g)' % (self.x, self.y)


def make_Point(x=0, y=0):
    if isinstance(x, Point):
        return Point(x.x, x.y)
    return Point(x, y)


class Box:
    """left/bottom/right/top; a box with no extent (inverted) is not normal."""
    def __init__(self, l=float('inf'), b=float('inf'), r=float('-inf'), t=float('-inf')):
        self.set(l, b, r, t)

    def set(self, l, b, r, t):
        self.left, self.bottom, self.right, self.top = (
            v if v in (float('inf'), float('-inf')) else iCoord(_q(v)) for v in (l, b, r, t))
        return self

    def copy(self):
        return Box(self.left, self.bottom, self.right, self.top)

    def __getitem__(self, k):
        return {'left': self.left, 'bottom': self.bottom, 'right': self.right, 'top': self.top,
                'width': self.width, 'height': self.height}.get(k)

    def __setitem__(self, k, v):
        if k not in ('left', 'bottom', 'right', 'top'):
            raise KeyError(k)
        setattr(self, k, iCoord(_q(v)))

    @property
    def width(self):
        return iCoord(_q(self.right - self.left))

    @property
    def height(self):
        return iCoord(_q(self.top - self.bottom))

    def normal(self):
        return self.left <= self.right and self.bottom <= self.top

    def merge(self, o):
        if not o.normal():
            return self
        if not self.normal():
            return self.set(o.left, o.bottom, o.right, o.top)
        return self.set(min(self.left, o.left), min(self.bottom, o.bottom),
                        max(self.right, o.right), max(self.top, o.top))

    def move(self, dx, dy):
        return self.set(self.left + dx, self.bottom + dy, self.right + dx, self.top + dy)

    def location(self, loc):
        """Point for a Location name."""
        v, h = loc.split('_')
        x = {'LEFT': self.left, 'RIGHT': self.right,
             'CENTER': snap((self.left + self.right) / 2, 'FLOOR')}[h]
        y = {'LOWER': self.bottom, 'UPPER': self.top,
             'CENTER': snap((self.bottom + self.top) / 2, 'FLOOR')}[v]
        return Point(x, y)

    def coord(self, d):
        return {'NORTH': self.top, 'SOUTH': self.bottom, 'EAST': self.right, 'WEST': self.left,
                'NORTH_SOUTH': snap((self.bottom + self.top) / 2, 'FLOOR'),
                'EAST_WEST': snap((self.left + self.right) / 2, 'FLOOR')}[d]

    def expand_dir(self, d, v):
        sides = _sides(d)
        l, b, r, t = self.left, self.bottom, self.right, self.top
        if 'W' in sides: l -= v
        if 'E' in sides: r += v
        if 'S' in sides: b -= v
        if 'N' in sides: t += v
        return self.set(l, b, r, t)

    def __repr__(self):
        return 'Box(%g, %g, %g, %g)' % (self.left, self.bottom, self.right, self.top)


def _box_args(args):
    if len(args) == 4:
        return Box(*args)
    if len(args) == 2:
        return Box(args[0].x, args[0].y, args[1].x, args[1].y)
    if len(args) == 1:
        return bbox(args[0]).copy()
    return Box()


def make_Box(*args):
    return _box_args(args)


def make_iBox(*args):
    b = _box_args(args)
    if not b.normal():
        return b
    return b.set(*(snap(v) for v in (b.left, b.bottom, b.right, b.top)))


def IsNormal(x):
    return x is not None and bbox(x).normal()


# ---- layers -------------------------------------------------------------------

class Layer:
    def __init__(self, name, purpose='drawing'):
        self.name, self.purpose = name, purpose or 'drawing'

    def __eq__(self, o):
        return isinstance(o, Layer) and (self.name, self.purpose) == (o.name, o.purpose)

    def __hash__(self):
        return hash((self.name, self.purpose))

    def __getitem__(self, k):
        return {'name': self.name, 'purpose': self.purpose}.get(k)

    def __repr__(self):
        return 'Layer(%s %s)' % (self.name, self.purpose)


def make_Layer(name, purpose='drawing'):
    if isinstance(name, Layer):
        return name
    if isinstance(name, (list, tuple)):
        return Layer(*name)
    return Layer(name, purpose)


def GetLayer(shape):
    return shape.layer


def GetLayerName(layer):
    return layer.name if isinstance(layer, Layer) else layer[0]


def GetPurposeName(layer):
    return layer.purpose if isinstance(layer, Layer) else layer[1]


def IsValid(cls, layer):
    tech = _state['tech']
    name = layer.name if isinstance(layer, Layer) else layer
    return tech is None or name in tech.layer_by_name


# ---- components ---------------------------------------------------------------
# Every physical component created belongs to the cell being generated until
# it is destroyed; groupings collect components so they move together.

class Comp:
    name = None
    layer = None

    def __init__(self):
        self.props = {}
        _state['comps'].append(self)
        if _state.get('group_stack'):
            pass

    def __getitem__(self, k):
        if k == 'name':
            return self.name
        return self.props.get(k)

    def destroy(self):
        if self in _state['comps']:
            _state['comps'].remove(self)


class Rect(Comp):
    def __init__(self, layer, box):
        super().__init__()
        self.layer, self.box = layer, box.copy()

    def bbox(self, layer=None):
        return self.box.copy() if layer is None or layer == self.layer else Box()

    def transform(self, f):
        x1, y1 = f(self.box.left, self.box.bottom)
        x2, y2 = f(self.box.right, self.box.top)
        self.box.set(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    def clone(self):
        c = Rect(self.layer, self.box)
        c.props = dict(self.props)
        return c


class Polygon(Comp):
    def __init__(self, layer, points):
        super().__init__()
        self.layer, self.points = layer, [Point(p.x, p.y) for p in points]

    def bbox(self, layer=None):
        if layer is not None and layer != self.layer:
            return Box()
        return Box(min(p.x for p in self.points), min(p.y for p in self.points),
                   max(p.x for p in self.points), max(p.y for p in self.points))

    def transform(self, f):
        self.points = [Point(*f(p.x, p.y)) for p in self.points]

    def clone(self):
        return Polygon(self.layer, self.points)


class Path(Polygon):
    def __init__(self, layer, width, points):
        self.width = width
        super().__init__(layer, points)

    def bbox(self, layer=None):
        b = super().bbox(layer)
        return b.expand_dir('ANY', self.width / 2) if b.normal() else b

    def clone(self):
        return Path(self.layer, self.width, self.points)


class Text(Comp):
    def __init__(self, layer, text, origin, height=0.1, alignment='CENTER_CENTER', orientation='R0'):
        super().__init__()
        self.layer, self.text, self.origin = layer, text, Point(origin.x, origin.y)
        self.height, self.alignment, self.orientation = height, alignment, orientation

    def bbox(self, layer=None):
        if layer is not None and layer != self.layer:
            return Box()
        return Box(self.origin.x, self.origin.y, self.origin.x, self.origin.y)

    def transform(self, f):
        self.origin = Point(*f(self.origin.x, self.origin.y))

    def clone(self):
        return Text(self.layer, self.text, self.origin, self.height, self.alignment, self.orientation)


class Grouping(Comp):
    def __init__(self, name=None, comps=None):
        super().__init__()
        self.name = name
        self.comps = []
        for c in comps or []:
            self.add(c)

    def add(self, c):
        if isinstance(c, (list, tuple)):
            for e in c:
                self.add(e)
        elif c is not None and c not in self.comps:
            self.comps.append(c)

    def bbox(self, layer=None):
        b = Box()
        for c in self.comps:
            b.merge(c.bbox(layer))
        return b

    def transform(self, f):
        for c in self.comps:
            c.transform(f)

    def clone(self):
        return Grouping(self.name, [c.clone() for c in self.comps])

    def destroy(self):
        for c in list(self.comps):
            c.destroy()
        super().destroy()

    def __iter__(self):
        return iter(self.comps)


def bbox(x, layer=None):
    """Bounding box of a box, point or component (optionally on one layer)."""
    if isinstance(x, Box):
        return x
    if isinstance(x, Point):
        return Box(x.x, x.y, x.x, x.y)
    if isinstance(x, (list, tuple)):
        b = Box()
        for e in x:
            b.merge(bbox(e, layer))
        return b
    if _is_pcell(x):                    # the pcell object: everything in the cell
        return bbox(_leaves(), layer)
    if not isinstance(x, Comp):
        raise TypeError('no bounding box for %r' % (x,))
    return x.bbox(layer)


def _is_pcell(x):
    return hasattr(x, '_cls') and not isinstance(x, Comp)


def _leaves():
    """The cell's shapes and instances (not groupings, which only collect them)."""
    return [c for c in _state['comps'] if not isinstance(c, Grouping)]


def _move(obj, dx, dy):
    if _is_pcell(obj):
        _move(_leaves(), dx, dy)
        return obj
    if isinstance(obj, Box):
        obj.move(dx, dy)
    elif isinstance(obj, Point):
        obj.x, obj.y = iCoord(_q(obj.x + dx)), iCoord(_q(obj.y + dy))
    elif isinstance(obj, (list, tuple)):
        for e in obj:
            _move(e, dx, dy)
    else:
        obj.transform(lambda x, y: (x + dx, y + dy))
    return obj


def _transform(obj, f):
    if _is_pcell(obj):
        obj = _leaves()
    if isinstance(obj, Box):
        x1, y1 = f(obj.left, obj.bottom)
        x2, y2 = f(obj.right, obj.top)
        obj.set(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
    elif isinstance(obj, (list, tuple)):
        for e in obj:
            _transform(e, f)
    else:
        obj.transform(f)
    return obj


def MoveBy(obj, dx, dy):
    return _move(obj, dx, dy)


def MoveXBy(obj, dx):
    return _move(obj, dx, 0)


def MoveYBy(obj, dy):
    return _move(obj, 0, dy)


def MirrorX(obj, y0=0):
    """Mirror about the horizontal line y = y0."""
    return _transform(obj, lambda x, y: (x, 2 * y0 - y))


def MirrorY(obj, x0=0):
    """Mirror about the vertical line x = x0."""
    return _transform(obj, lambda x, y: (2 * x0 - x, y))


def Rotate90(obj, origin=None):
    ox, oy = (origin.x, origin.y) if origin else (0, 0)
    return _transform(obj, lambda x, y: (ox - (y - oy), oy + (x - ox)))


def GetBBox(obj, layer=None):
    return bbox(obj, make_Layer(layer) if layer is not None else None).copy()


def GetLeft(x): return bbox(x).left
def GetRight(x): return bbox(x).right
def GetBottom(x): return bbox(x).bottom
def GetTop(x): return bbox(x).top
def GetWidth(x): return bbox(x).width
def GetHeight(x): return bbox(x).height
def GetCenter(x): return bbox(x).location('CENTER_CENTER')
def GetCenterX(x): return bbox(x).coord('EAST_WEST')
def GetCenterY(x): return bbox(x).coord('NORTH_SOUTH')
def GetCoord(x, d): return bbox(x).coord(d)
def LowerLeft(x): return bbox(x).location('LOWER_LEFT')
def LowerRight(x): return bbox(x).location('LOWER_RIGHT')
def UpperLeft(x): return bbox(x).location('UPPER_LEFT')
def UpperRight(x): return bbox(x).location('UPPER_RIGHT')
def UpperCenter(x): return bbox(x).location('UPPER_CENTER')
def LowerCenter(x): return bbox(x).location('LOWER_CENTER')
def GetX(p): return p.x
def GetY(p): return p.y


def _setter(side):
    def f(obj, v):
        if isinstance(obj, Box):
            b = obj
        elif isinstance(obj, Rect):
            b = obj.box
        else:
            raise NotImplementedError('Set%s on %r' % (side, obj))
        setattr(b, side.lower(), iCoord(_q(v)))
        return obj
    f.__name__ = 'Set' + side
    return f


SetLeft, SetRight, SetBottom, SetTop = (_setter(s) for s in ('Left', 'Right', 'Bottom', 'Top'))


def Expand(obj, d, v=None):
    """Expand(box coord) on all sides, or Expand(box dir coord)."""
    b = obj if isinstance(obj, Box) else obj.box
    if v is None:
        b.expand_dir('ANY', d)
    else:
        b.expand_dir(d, v)
    return obj


ExpandDir = Expand


def Merge(a, b):
    """a becomes the box enclosing a and b."""
    target = a if isinstance(a, Box) else a.box
    target.merge(bbox(b))
    return a


def Intersect(a, b):
    a_, b_ = bbox(a), bbox(b)
    return Box(max(a_.left, b_.left), max(a_.bottom, b_.bottom),
               min(a_.right, b_.right), min(a_.top, b_.top))


def Overlaps(a, b):
    a_, b_ = bbox(a), bbox(b)
    return a_.left < b_.right and b_.left < a_.right and a_.bottom < b_.top and b_.bottom < a_.top


def AlignEdge(obj, d, ref, ref_d=None, offset=None):
    """Move obj so its d edge lines up with ref's ref_d edge (one dimension)."""
    ref_d = ref_d or d
    src, dst = bbox(obj).coord(d), bbox(ref).coord(ref_d)
    if 'E' in _sides(d) or 'W' in _sides(d):
        dx, dy = dst - src, 0
    else:
        dx, dy = 0, dst - src
    if offset is not None:
        dx, dy = dx + offset.x, dy + offset.y
    return _move(obj, dx, dy)


def AlignLocation(obj, loc=None, refComp=None, refLoc=None, offset=None):
    loc = loc or 'CENTER_CENTER'
    src = bbox(obj).location(loc)
    dst = bbox(refComp).location(refLoc or loc)
    dx, dy = dst.x - src.x, dst.y - src.y
    if offset is not None:
        dx, dy = dx + offset.x, dy + offset.y
    return _move(obj, dx, dy)


def AlignLocationToPoint(obj, loc, pt):
    src = bbox(obj).location(loc)
    return _move(obj, pt.x - src.x, pt.y - src.y)


# ---- shape constructors -------------------------------------------------------

def make_Rect(layer, box=None, *rest):
    return Rect(make_Layer(layer), bbox(box) if box is not None else Box())


def make_Polygon(layer, points):
    return Polygon(make_Layer(layer), points)


def make_Path(layer, width, points):
    return Path(make_Layer(layer), width, points)


def make_Text(layer, text, origin=None, height=0.1, alignment='CENTER_CENTER', orientation='R0', *rest):
    return Text(make_Layer(layer), text, origin or Point(0, 0), height, alignment, orientation)


def make_Grouping(name=None, comps=None):
    return Grouping(name, comps)


def FillBBoxWithRects(cls, layer, box, width=None, height=None, spaceX=None, spaceY=None,
                      gapStyle='MINIMUM', group=None):
    """Fill box with width x height rectangles at least spaceX/spaceY apart."""
    box = bbox(box)
    layer = make_Layer(layer)
    if None in (width, height, spaceX, spaceY):
        raise NotImplementedError('FillBBoxWithRects without explicit sizes needs design rules')

    def axis(lo, hi, size, space):
        n = int((hi - lo + space + 1e-9) // (size + space))
        if n <= 0:
            return []
        used = n * size + (n - 1) * space
        if gapStyle == 'DISTRIBUTE' and n > 1:
            gap = snap((hi - lo - n * size) / (n - 1), 'FLOOR')
            start = lo
        else:
            gap = space
            start = lo if gapStyle == 'MINIMUM' else snap(lo + (hi - lo - used) / 2, 'FLOOR')
        return [start + i * (size + gap) for i in range(n)]

    g = group if group is not None else Grouping()
    for x in axis(box.left, box.right, width, spaceX):
        for y in axis(box.bottom, box.top, height, spaceY):
            g.add(Rect(layer, Box(x, y, x + width, y + height)))
    return g


# ---- groupings and component lookup ---------------------------------------------

def GetComps(g):
    if isinstance(g, Grouping):
        return list(g.comps)
    if not isinstance(g, Comp):          # the pcell object: its top-level components
        grouped = {id(c) for gr in _state['comps'] if isinstance(gr, Grouping) for c in gr.comps}
        return [c for c in _state['comps'] if id(c) not in grouped]
    return [g]


def GetComp(g, i):
    return g.comps[i]


def _Nth(g, i):
    return g.comps[i] if isinstance(g, Grouping) else g[i]


def Ungroup(g):
    comps = list(g.comps)
    g.comps = []
    if g in _state['comps']:
        _state['comps'].remove(g)
    return comps


def Clone(obj):
    if isinstance(obj, Box):
        return obj.copy()
    return obj.clone()


def Destroy(obj):
    if isinstance(obj, (list, tuple)):
        for e in obj:
            Destroy(e)
    elif isinstance(obj, Comp):
        obj.destroy()
        for c in _state['comps']:
            if isinstance(c, Grouping) and obj in c.comps:
                c.comps.remove(obj)
    return None


def SetName(obj, name):
    obj.name = name
    return obj


def SetProps(obj, name, value):
    obj.props[name] = value
    return obj


def SetAlignment(text, loc):
    text.alignment = loc
    return text


def SetOrientation(obj, orient):
    obj.orientation = orient
    return obj


def FindComp(dlo, name):
    for c in _state['comps']:
        if c.name == name:
            return c
    return None


# ---- enclosure rules ------------------------------------------------------------

class EncRule:
    """An enclosure rule: one value (all sides), (x y), or (left bottom right top)."""
    def __init__(self, name, *v):
        v = [float(e) for e in v]
        if len(v) == 1:
            v = v * 4
        elif len(v) == 2:
            v = [v[0], v[1], v[0], v[1]]
        self.name = name
        self.l, self.b, self.r, self.t = (iCoord(snap(e)) for e in v)

    def __repr__(self):
        return 'EncRule(%s %g %g %g %g)' % (self.name, self.l, self.b, self.r, self.t)


def make_EncRule(name, *v):
    if len(v) == 1 and isinstance(v[0], (list, tuple)):
        v = v[0]
    return EncRule(name, *v)


def LEnc(r): return r.l
def REnc(r): return r.r
def BEnc(r): return r.b
def TEnc(r): return r.t
def XEnc(r): return r.l
def YEnc(r): return r.b


def IncX(r, inc):
    r.l, r.r = iCoord(snap(r.l + inc)), iCoord(snap(r.r + inc))
    return r


def IncY(r, inc):
    r.b, r.t = iCoord(snap(r.b + inc)), iCoord(snap(r.t + inc))
    return r


# ---- pins and terminals -----------------------------------------------------------

class Term:
    def __init__(self, name, termType='INPUT_OUTPUT'):
        self.name, self.termType, self.pins, self.mustJoin = name, termType, [], []
        _state['terms'][name] = self

    def __getitem__(self, k):
        return {'name': self.name}.get(k)


class Pin:
    def __init__(self, name, term=None):
        self.name = name
        self.term = term
        self.shapes = []
        _state['pins'][name] = self
        if isinstance(term, Term):
            term.pins.append(self)
        elif isinstance(term, str):
            t = _state['terms'].get(term) or Term(term)
            self.term = t
            t.pins.append(self)

    def __getitem__(self, k):
        return {'name': self.name}.get(k)


def make_Term(name, termType='INPUT_OUTPUT'):
    return _state['terms'].get(name) or Term(name, termType)


def make_Pin(name, term=None):
    return Pin(name, term if term is not None else name)


def AddShape(pin, shape):
    pin.shapes.append(shape)
    return pin


def GetShapeRefs(pin):
    return list(pin.shapes)


def SetMustJoin(term, other):
    term.mustJoin.append(other)
    return term


def Find(cls, name):
    table = {'Pin': _state['pins'], 'Term': _state['terms']}.get(cls)
    if table is None:
        raise NotImplementedError('Find(%s)' % cls)
    return table.get(name)


# ---- lists, strings, dictionaries ------------------------------------------------

def Append(lst, item):
    lst = [] if lst is None else lst
    lst.append(item)
    return lst


def Pop(lst, i=-1):
    return lst.pop(i)


def Len(x):
    return len(x) if x is not None else 0


def Range(a, b=None, step=1):
    return list(range(a)) if b is None else list(range(a, b, step))


def Subscript(lst, single=None):
    return lst[single] if single is not None else lst


def Remove(lst, item):
    if isinstance(lst, Grouping):
        lst.comps.remove(item)
    elif item in lst:
        lst.remove(item)
    return lst


def Declare(n):
    return [None] * int(n)


def SetArray(arr, i, v):
    arr[i] = v
    return v


def make_Dictionary(*args):
    return Props()


def Has_key(key, d):
    return d is not None and key in d


def Strip(x):
    return x.strip() if isinstance(x, str) else x


def Replace(x, old, new):
    return x.replace(old, new)


def Join(sep, lst):
    return sep.join(str(e) for e in lst)


class _Re(Props):
    """re->I and friends; Search(re pattern string flags)."""
    pass


import re as _pyre
re_ = _Re(I=_pyre.I, M=_pyre.M, S=_pyre.S)


def Search(re, pattern, string, flags=0):
    return _pyre.search(pattern, string or '', flags or 0) is not None or None


def atoi(s):
    try:
        return int(str(s).strip())
    except ValueError:
        return None


def strlen(s):
    return len(s)


def last(lst):
    return [lst[-1]] if lst else None


def stringToSymbol(s):
    return s


def warn(fmt, *args):
    print('*WARNING* ' + (fmt % args if args else fmt))


class SkillError(Exception):
    pass


def ValueError_(msg):
    return SkillError(msg)


def err(e):
    raise e if isinstance(e, Exception) else SkillError(e)


def __Str__(x):
    return str(x)


def fboundp(name):
    from skillpp import _procs
    f = _procs.get(name) if _procs else None
    return f is not None and getattr(f, '__qualname__', '') != 'load_context.<locals>.missing.<locals>.f'


def _nil(*args, **kw):
    return None


# ---- names, library, cell properties -----------------------------------------------

_unique = [0]


def Name(kind=None):
    _unique[0] += 1
    return '__unique_%d' % _unique[0]


def GetName(obj):
    if isinstance(obj, (Comp, Term, Pin, LibClass)):
        return obj.name
    cv = _state['cellview']
    if hasattr(obj, '_cls'):           # the pcell object: lib/cell/view
        return '%s/%s/%s' % (cv['libName'], cv['cellName'], cv['viewName'])
    return obj['name']


class LibObj(LibClass):
    def __init__(self, name):
        self.name = name


def GetLib(obj=None):
    return LibObj(_state['cellview']['libName'])


def GetCellProps(lib, cell):
    return _state.get('cell_props') or Props()


def Eval(obj, frame, value):
    return value


# shape coloring (double patterning) is recorded on the shape
def dbSetShapeColor(shape, color):
    shape.props['color'] = color
    return t_


def dbGetShapeColor(shape):
    return shape.props.get('color', 'grayColor')


def dbSetShapeColorLocked(shape, locked):
    shape.props['colorLocked'] = locked
    return t_


def dbIsShapeColoringAllowed(shape):
    return True


def dbIsId(x):
    return isinstance(x, Comp)


t_ = True


def MakeGrouping(obj, name):
    return Grouping(name)


cdfNumeric = Props(scaling_factors={'T': 1e12, 'G': 1e9, 'M': 1e6, 'K': 1e3, 'k': 1e3,
                                    'm': 1e-3, 'u': 1e-6, 'n': 1e-9, 'p': 1e-12,
                                    'f': 1e-15, 'a': 1e-18})


class _ScaleTable(dict):
    def __missing__(self, key):
        return 'unbound'


cdfNumeric['scaling_factors'] = _ScaleTable(cdfNumeric['scaling_factors'])


# ---- more of the API, and SKILL built-ins Pill lacks -----------------------------

def Abs(x): return abs(x)
def Max(*a): return max(a[0]) if len(a) == 1 else max(a)
def Min(*a): return min(a[0]) if len(a) == 1 else min(a)
def Not(x): return not x
def FloorDiv(a, b): return a // b
def Sorted(lst, *rest): return sorted(lst or [])
def Sort(lst, *rest):
    lst.sort()
    return lst
def lowerCase(s): return s.lower()
def upperCase(s): return s.upper()
def reverse(lst): return list(reversed(lst or []))
def remove(x, lst): return [e for e in (lst or []) if e != x]
def copy(x): return list(x) if isinstance(x, list) else x
def eq(a, b): return a is b or (isinstance(a, (str, int, float)) and a == b) or None
def neq(a, b): return not eq(a, b)
def cmp(a, b): return (a > b) - (a < b)


def classp(obj, cls):
    import skillpp
    c = skillpp.class_of(obj)
    return c is not None and skillpp._name(cls) in c.cpl


def slotValue(obj, slot): return obj[slot]


def setSlotValue(obj, slot, v):
    obj[slot] = v
    return v


def IsInstance(obj, cls):
    return type(obj).__name__ == cls or (cls == 'Grouping' and isinstance(obj, Grouping)) \
        or (cls == 'Rect' and isinstance(obj, Rect)) or (cls == 'Instance' and type(obj).__name__ == 'Instance')


def CenterCenter(x): return bbox(x).location('CENTER_CENTER')
def CenterLeft(x): return bbox(x).location('CENTER_LEFT')
def CenterRight(x): return bbox(x).location('CENTER_RIGHT')


def Fix(b):
    l, r = sorted((b.left, b.right))
    lo, hi = sorted((b.bottom, b.top))
    return b.set(l, lo, r, hi)


def Rotate180(obj, origin=None):
    return Rotate90(Rotate90(obj, origin), origin)


def Rotate270(obj, origin=None):
    return Rotate90(Rotate180(obj, origin), origin)


def GetArea(x):
    b = bbox(x)
    return b.width * b.height


def IsOnGrid(x, *rest):
    return abs(snap(x) - float(x)) < 1e-9


def SnapTowards(x, *rest):
    return iCoord(snap(x, 'FLOOR'))


def make_iPoint(x=0, y=0):
    return Point(snap(x), snap(y))


def make_PointList(*pts):
    return list(pts[0]) if len(pts) == 1 and isinstance(pts[0], (list, tuple)) else list(pts)


# ---- instances ------------------------------------------------------------------
# make_Instance("lib/cell" ?name n) places another cell. Its geometry comes from
# a master source: _state['masters'] maps "lib/cell" to a list of (Layer, Box),
# or set _state['master_loader'] to a function returning that list.

class MissingMaster(Exception):
    pass


def _master(name):
    masters = _state.setdefault('masters', {})
    if name not in masters:
        loader = _state.get('master_loader')
        shapes = loader(name) if loader else None
        if shapes is None:
            raise MissingMaster('layout of cell %s is not available' % name)
        masters[name] = shapes
    return masters[name]


class Instance(Comp):
    def __init__(self, master, name=None):
        super().__init__()
        self.master, self.name = master, name
        self.shapes = [(layer, box.copy()) for layer, box in _master(master)]
        self.orientation = 'R0'

    def bbox(self, layer=None):
        b = Box()
        for l, box in self.shapes:
            if layer is None or l == layer:
                b.merge(box)
        return b

    def transform(self, f):
        for _, box in self.shapes:
            _transform(box, f)

    def clone(self):
        c = Instance.__new__(Instance)
        Comp.__init__(c)
        c.master, c.name, c.orientation = self.master, self.name, self.orientation
        c.shapes = [(l, b.copy()) for l, b in self.shapes]
        return c


def oa_master_loader(libdir, tech):
    """A master loader reading "lib/cell" from libdir/cell/layout/layout.oa
    with oadb (layers named through the tech file). Labels are not geometry
    and are left out."""
    import os
    from oadb.layout import LayoutData, Rect as OARect, Text as OAText

    def load(name):
        cell = name.split('/')[1] if '/' in name else name
        path = os.path.join(libdir, cell, 'layout', 'layout.oa')
        if not os.path.exists(path):
            return None
        db = LayoutData(path)
        if db.instances():
            raise NotImplementedError('master %s has instances (not decoded yet)' % name)
        u = 1.0 / tech.dbu
        shapes = []
        for sh in db.shapes():
            if isinstance(sh, OAText):
                continue
            if not isinstance(sh, OARect):
                raise NotImplementedError('master %s: %s shapes not supported in instances yet'
                                          % (name, type(sh).__name__))
            layer = Layer(tech.layer_by_num[sh.layer].name,
                          tech.purpose_by_num.get(sh.purpose, 'purpose%d' % sh.purpose))
            l, b, r, t = sh.box
            shapes.append((layer, Box(l * u, b * u, r * u, t * u)))
        return shapes
    return load


def make_Instance(master, name=None, *rest, **kw):
    return Instance(master, name)


def Flatten(obj):
    """Replace an instance by its shapes (as rectangles); returns a Grouping."""
    if isinstance(obj, Instance):
        g = Grouping(obj.name)
        for l, b in obj.shapes:
            g.add(Rect(l, b))
        obj.destroy()
        return g
    if isinstance(obj, Grouping):
        for i, c in enumerate(list(obj.comps)):
            if isinstance(c, Instance):
                obj.comps[i] = Flatten(c)
        return obj
    return obj


# ---- output -----------------------------------------------------------------------

def write_layout(path, cellname, tech, flatten=True):
    """Write the generated cell to GDS/OASIS through klayout. Layers use the
    tech file's layer number; the datatype is the purpose number (drawing = 0)."""
    import klayout.db as db
    ly = db.Layout()
    ly.dbu = 1.0 / tech.dbu
    top = ly.create_cell(cellname)
    layers = {}

    def li(layer):
        key = (layer.name, layer.purpose)
        if key not in layers:
            if layer.name in tech.layer_by_name:
                num = tech.layer_by_name[layer.name].number
            else:          # e.g. Cadence system layers (text): not in the tech file
                spare = layers.setdefault('_spare', {})
                if layer.name not in spare:
                    spare[layer.name] = max(tech.layer_by_num) + 1 + len(spare)
                    print('write_layout: layer %s not in the tech file, written as %d'
                          % (layer.name, spare[layer.name]))
                num = spare[layer.name]
            pur = tech.purpose_by_name.get(layer.purpose, 0)
            layers[key] = ly.layer(num, 0 if pur == -1 else pur, '%s.%s' % key)
        return layers[key]

    for c in _leaves():
        if isinstance(c, Rect) and c.box.normal():
            top.shapes(li(c.layer)).insert(db.DBox(c.box.left, c.box.bottom, c.box.right, c.box.top))
        elif isinstance(c, Path):
            top.shapes(li(c.layer)).insert(db.DPath([db.DPoint(p.x, p.y) for p in c.points], c.width))
        elif isinstance(c, Polygon):
            top.shapes(li(c.layer)).insert(db.DPolygon([db.DPoint(p.x, p.y) for p in c.points]))
        elif isinstance(c, Text):
            top.shapes(li(c.layer)).insert(db.DText(c.text, c.origin.x, c.origin.y))
        elif isinstance(c, Instance):
            for l, b in c.shapes:
                top.shapes(li(l)).insert(db.DBox(b.left, b.bottom, b.right, b.top))
    ly.write(path)
    return top


def inScheme(*forms):
    return forms[-1] if forms else None


def importSkillVar(*args):
    return None


def SetActiveCellView(lib, cv):
    _state['cellview'] = cv
    return cv


def ClearActiveCellView(lib, cv):
    _state['cellview'] = None
    return None


def ClearCurrentCellView(obj):
    return None


def make_ParamArray(**kw):
    return ParamArray(kw)


def make_ParamSpecArray(**kw):
    return ParamSpecArray(kw)


def Add(target, *args):
    if isinstance(target, (ParamArray, ParamSpecArray)):
        #ParamSpecArray.add(name, value, docString, constraint): keep the value
        target[args[0]] = args[1]
        return target
    raise NotImplementedError('Add on %r' % (target,))


def Open(what, cv):
    if what is Tech:
        return _state['tech']
    raise NotImplementedError('Open %r' % (what,))


def GetActiveCellView(lib=None):
    return _state['cellview']


def cdfGetCellCDF(cell):
    return cell['cdf'] if cell else None


def cdfFindParamByName(cdf, name):
    for p in (cdf['parameters'] if cdf else None) or []:
        if p['name'] == name:
            return p
    return None


def CurrentCellView(cls=None):
    """The PCell object being generated (an apcGen instance)."""
    return _state.get('pcell')


def _on_make(obj):
    if 'apcGen' in obj['__class__'].cpl:
        _state['pcell'] = obj


def GetGridResolution(tech):
    return tech['mfgGridResolution'] if tech is not None else None


def DefineGrid(cls, resolution):
    _state['grid'] = resolution
    return resolution


def HandleException(info):
    return info


def Error(info):
    raise RuntimeError(info)


FUNCTIONS = [inScheme, importSkillVar, SetActiveCellView, ClearActiveCellView,
             ClearCurrentCellView, make_ParamArray, make_ParamSpecArray, Add, Open,
             HandleException, Error, GetActiveCellView, cdfGetCellCDF, cdfFindParamByName,
             CurrentCellView, GetGridResolution, DefineGrid,
             make_iCoord, ToFloat, ToUU, Grid, Snap, Bisect, Round, Ceil, Floor,
             Plus, Minus, Mult, Div, Mod, Equalp, Nequalp, Greaterp, Lessp, Geqp, Leqp,
             make_Int, make_Float, make_Str, make_Point, make_Box, make_iBox, IsNormal,
             make_Layer, GetLayer, GetLayerName, GetPurposeName, IsValid,
             MoveBy, MoveXBy, MoveYBy, MirrorX, MirrorY, Rotate90, GetBBox,
             GetLeft, GetRight, GetBottom, GetTop, GetWidth, GetHeight, GetCenter,
             GetCenterX, GetCenterY, GetCoord, LowerLeft, LowerRight, UpperLeft,
             UpperRight, UpperCenter, LowerCenter, GetX, GetY,
             SetLeft, SetRight, SetBottom, SetTop, Expand, ExpandDir, Merge, Intersect,
             Overlaps, AlignEdge, AlignLocation, AlignLocationToPoint,
             make_Rect, make_Polygon, make_Path, make_Text, make_Grouping, FillBBoxWithRects,
             GetComps, GetComp, _Nth, Ungroup, Clone, Destroy, SetName, SetProps,
             SetAlignment, SetOrientation, FindComp,
             make_EncRule, LEnc, REnc, BEnc, TEnc, XEnc, YEnc, IncX, IncY,
             make_Term, make_Pin, AddShape, GetShapeRefs, SetMustJoin, Find,
             Append, Pop, Len, Range, Subscript, Remove, Declare, SetArray, make_Dictionary,
             Has_key, Strip, Replace, Join, Search, atoi, strlen, last, stringToSymbol,
             warn, err, __Str__, fboundp, Name, GetName, GetLib, GetCellProps, Eval,
             dbSetShapeColor, dbGetShapeColor, dbSetShapeColorLocked,
             dbIsShapeColoringAllowed, dbIsId, MakeGrouping,
             Abs, Max, Min, Not, FloorDiv, Sorted, Sort, lowerCase, upperCase, reverse,
             remove, copy, eq, neq, cmp, classp, slotValue, setSlotValue, IsInstance,
             CenterCenter, CenterLeft, CenterRight, Fix, Rotate180, Rotate270, GetArea,
             IsOnGrid, SnapTowards, make_iPoint, make_PointList, make_Instance, Flatten]
ALIASES = {'ExpandDir': Expand, 'ValueError': ValueError_}
# editing aids (stretch handles, abutment): no effect on the generated shapes
NILS = ['ApcStretchHandle', 'ApcAutoAbutment', 'ApcAddSupportingiPODEAbutment']
VARIABLES = {'Lib': Lib, 'Tech': Tech, 'iCoord': 'iCoord', 'Coord': 'Coord',
             'Direction': Direction, 'Location': Location, 'Orientation': Orientation,
             'TermType': TermType, 'GapStyle': GapStyle, 'SnapType': SnapType,
             'Rect': 'Rect', 'Pin': 'Pin', 'Grouping': 'Grouping', 'Layer': 'Layer',
             'Box': 'Box', 'Point': 'Point'}
VARIABLES.update({d: d for d in DIRECTIONS})
VARIABLES.update({'Unique': 'Unique', 're': re_, 'cdfNumeric': cdfNumeric, 'Term': 'Term'})


def install(skill, tech=None):
    """skill: interp's skill namespace (procedures, variables)."""
    import skillpp
    _state['tech'] = tech
    skillpp.native.update({'Box': Box, 'Point': Point})
    if _on_make not in skillpp.on_make:
        skillpp.on_make.append(_on_make)
    for f in FUNCTIONS:
        skill.procedures[f.__name__] = f
    for n, f in ALIASES.items():
        skill.procedures[n] = f
    for n in NILS:
        skill.procedures[n] = _nil
    for k, v in VARIABLES.items():
        skill.variables[k] = v
