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
    ->cell (with the cell's CDF), ->libName, ->cellName, ->viewName, ->bBox
    (of the shapes made so far)."""
    def __missing__(self, key):
        if key == 'bBox':
            b = Box()
            for c in _leaves():
                b.merge(c.bbox())
            return [[b.left, b.bottom], [b.right, b.top]] if b.normal() else None
        return None
    def __init__(self, lib, cell, view='layout', parameters=None, cdf=None):
        super().__init__(libName=lib, cellName=cell, viewName=view,
                         parameters=Props(parameters or {}),
                         cell=Props(name=cell, libName=lib, cdf=cdf))


class ParamArray(dict):
    """Name -> value; Add returns the array so calls can chain. Like a SKILL
    table, a missing name gives unbound."""
    def __missing__(self, key):
        return 'unbound'

    def __repr__(self):
        return 'ParamArray(%s)' % dict.__repr__(self)


class ParamSpecArray(dict):
    def __missing__(self, key):
        return 'unbound'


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


def _mfg_grid():
    tech = _state.get('tech')
    return (tech['mfgGridResolution'] if tech is not None else None) or grid()


def grid():
    return _state.get('grid') or 0.001


def snap(x, how='ROUND', step=None):
    step = float(step) if step else grid()
    n = float(x) / step
    import math
    n = {'ROUND': lambda v: math.floor(v + 0.5), 'CEIL': lambda v: math.ceil(v - 1e-9),
         'FLOOR': lambda v: math.floor(v + 1e-9),
         'TRUNC': lambda v: math.floor(v + 1e-9) if v >= 0 else math.ceil(v - 1e-9)}[how](n)
    return _q(n * step)


class iCoord(float):
    pass


def make_iCoord(x=0, unit_type='USER_UNIT', snapType='ROUND'):
    """An iCoord: x in user units snapped (ROUND, TRUNC, CEIL) to the grid,
    or with unit_type DB_UNIT, x grid steps."""
    if isinstance(x, (list, tuple)):
        return [make_iCoord(e, unit_type, snapType) for e in x]
    if isinstance(x, str):
        x = make_Float(x)
    if unit_type == 'DB_UNIT':
        return iCoord(_q(float(x) * grid()))
    return iCoord(snap(x, snapType or 'ROUND'))


def ToFloat(x):
    return float(x)


def ToUU(x):
    return float(x)


def Grid(cls=None):
    return grid()


def Snap(x, mode=None):
    """Snap(x [snapType]) to the grid: toward zero by default (and TRUNC),
    CEIL up, ROUND half up."""
    if mode == 'CEIL':
        how = 'CEIL'
    elif mode == 'ROUND':
        how = 'ROUND'
    elif mode == 'FLOOR':
        how = 'FLOOR'
    else:
        how = 'FLOOR' if float(x) >= 0 else 'CEIL'
    return iCoord(snap(x, how))


def Bisect(x, mode=None):
    """Half of x in whole database units: toward zero, or up with CEIL."""
    import math
    u = _dbu()
    n = int(round(float(x) / u))
    h = math.ceil(n / 2) if mode == 'CEIL' else int(n / 2)
    return iCoord(_q(h * u))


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


def _isnum(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def Div(a, b):
    return float(a) / float(b)


def Mod(a, b):
    return a % b


def _cmp(op, name):
    def f(a, b):
        if name in ('Equalp', 'Nequalp') and not (_isnum(a) and _isnum(b)):
            return (a == b) if name == 'Equalp' else (a != b)   # equal / nequal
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


def make_Float(x=0.0, *rest):
    """Numbers as floats; strings through cdfParseFloatString ("" stays "")."""
    if isinstance(x, str):
        if x == '':
            return ''
        import runtime as _rt
        v = _rt.cdfParseFloatString(x)
        if isinstance(v, str):
            v = _rt.cdfParseFloatString('1' + v)
        return v
    if isinstance(x, (int, float)):
        return float(x)
    return 0.0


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
    ibox = False        # made by make_iBox: centers bisect on the grid; else SKILL Box semantics

    def __init__(self, l=float('inf'), b=float('inf'), r=float('-inf'), t=float('-inf')):
        self.set(l, b, r, t)

    def set(self, l, b, r, t):
        self.left, self.bottom, self.right, self.top = (
            v if v in (float('inf'), float('-inf')) else iCoord(_q(v)) for v in (l, b, r, t))
        return self

    def copy(self):
        b = Box(self.left, self.bottom, self.right, self.top)
        b.ibox = self.ibox
        return b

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

    def center(self, exact=False):
        """(x, y) center: an iBox's bisects on the grid; a Box's is exact
        (GetLocationPoint) or truncated to the manufacturing grid (GetCenter)."""
        x, y = (self.left + self.right) / 2, (self.bottom + self.top) / 2
        if self.ibox:
            return snap(x, 'FLOOR'), snap(y, 'FLOOR')
        if exact:
            return _q(x), _q(y)
        return snap(x, 'TRUNC', _mfg_grid()), snap(y, 'TRUNC', _mfg_grid())

    def location(self, loc, exact=True):
        """Point for a Location name."""
        v, h = loc.split('_')
        cx, cy = self.center(exact) if 'CENTER' in (v, h) else (None, None)
        x = {'LEFT': self.left, 'RIGHT': self.right, 'CENTER': cx}[h]
        y = {'LOWER': self.bottom, 'UPPER': self.top, 'CENTER': cy}[v]
        return Point(x, y)

    def coord(self, d):
        return {'NORTH': self.top, 'SOUTH': self.bottom, 'EAST': self.right, 'WEST': self.left,
                'NORTH_SOUTH': self.center()[1],
                'EAST_WEST': self.center()[0]}[d]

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
    b.set(*(snap(v) for v in (b.left, b.bottom, b.right, b.top)))
    b.ibox = True
    return b


def IsNormal(x):
    return x is not None and bbox(x).normal()


# ---- layers -------------------------------------------------------------------

class Layer:
    def __init__(self, name, purpose='drawing'):
        self.name, self.purpose = name, purpose or 'drawing'

    def __eq__(self, o):
        if isinstance(o, str):              # a layer name: its drawing purpose
            o = Layer(o)
        elif isinstance(o, (list, tuple)) and len(o) == 2:
            o = Layer(*o)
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


def GetLayer(obj, name=None, purpose='drawing'):
    """GetLayer(shape): its layer; GetLayer(tech name [purpose]): a layer."""
    if name is None:
        return obj.layer
    return make_Layer(name, purpose)


def GetLayerName(layer):
    return layer.name if isinstance(layer, Layer) else layer[0]


def GetPurposeName(layer):
    return layer.purpose if isinstance(layer, Layer) else layer[1]


def IsValid(cls, layer):
    """IsValid(Box b): a box with left <= right and bottom <= top;
    IsValid(Direction d): a direction; IsValid(Layer name): a tech layer."""
    if cls == 'Box' or cls is Box:
        b = layer
        return isinstance(b, Box) and None not in (b.left, b.right, b.top, b.bottom) \
            and b.left <= b.right and b.bottom <= b.top
    if cls == 'Direction' or cls is Direction:
        return layer in ('NORTH', 'SOUTH', 'EAST', 'WEST', 'NORTH_SOUTH', 'EAST_WEST')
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
        if k == 'bBox':                     # the database bounding box ((l b) (r t))
            b = self.bbox()
            return [[b.left, b.bottom], [b.right, b.top]] if b.normal() else None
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


class GroupingObject(Grouping):
    """An instance of a SKILL++ class derived from the runtime's Grouping
    (e.g. CompoundComponent subclasses): SKILL++ slots and dispatch, and a
    grouping of components."""
    def __init__(self, cls):
        import skillpp
        object.__setattr__(self, '_cls', cls)
        object.__setattr__(self, '_slots', {s: None for s in cls.slots})
        Grouping.__init__(self, None)

    def clone(self):
        """The runtime's Clone on a CompoundComponent: a new instance of the
        class (slots unbound) holding clones of the figures."""
        g = GroupingObject(self._cls)
        g.name = ''
        for c in self.comps:
            g.add(c.clone())
        return g

    def __getitem__(self, key):
        if key == '__class__':
            return getattr(self, '_bag', None) or self._cls
        if key in self._slots:
            return self._slots[key]
        return Grouping.__getitem__(self, key)

    def __setitem__(self, key, value):
        if key == '__class__':
            object.__setattr__(self, '_cls', value)
        else:
            self._slots[key] = value
            if key == 'name':
                self.name = value

    def __contains__(self, key):
        return key in self._slots

    def __repr__(self):
        return '<%s grouping %s>' % (self._cls.name, self.name)


def bbox(x, layer=None):
    """Bounding box of a box, point or component (optionally on one layer)."""
    if isinstance(x, Box):
        return x
    if isinstance(x, Point):
        return Box(x.x, x.y, x.x, x.y)
    if isinstance(x, (list, tuple)):
        if len(x) == 2 and all(_isnum(v) for v in x):              # a point (x y)
            return Box(x[0], x[1], x[0], x[1])
        if len(x) == 2 and all(isinstance(p, (list, tuple)) and len(p) == 2 and
                               all(_isnum(v) for v in p) for p in x):
            return Box(x[0][0], x[0][1], x[1][0], x[1][1])          # a bBox ((l b) (r t))
        b = Box()
        for e in x:
            b.merge(bbox(e, layer))
        return b
    if _is_pcell(x):                    # the pcell object: everything in the cell
        return bbox(_leaves(), layer)
    if not isinstance(x, (Comp, CompRef, ShapeRef)):
        raise TypeError('no bounding box for %r' % (x,))
    return x.bbox(layer)


def _is_pcell(x):
    return hasattr(x, '_cls') and not isinstance(x, Comp)


def _is_skill_object(x):
    return hasattr(x, '_cls')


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


def _edges(x):
    """Edges as stored (an inverted box keeps its values); a box with no
    geometry at all (infinite edges) is an error."""
    b = bbox(x)
    if float('inf') in (abs(b.left), abs(b.bottom), abs(b.right), abs(b.top)):
        raise ValueError('no geometry: empty bounding box of %r' % (x,))
    return b


def GetLeft(x): return _edges(x).left
def GetRight(x): return _edges(x).right
def GetBottom(x): return _edges(x).bottom
def GetTop(x): return _edges(x).top
def GetWidth(x): return bbox(x).width
def GetHeight(x): return bbox(x).height
def GetCenter(x): return bbox(x).location('CENTER_CENTER', exact=False)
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


def Expand(obj, *args):
    """The runtime's argument forms: (d) all sides; ((l b r t)) or (l b r t);
    (dir d) the edges dir names; (x y); (w s e) with north = south."""
    b = obj if isinstance(obj, Box) else obj.box
    if len(args) == 1 and isinstance(args[0], (list, tuple)):
        args = tuple(args[0])
    d = None
    if len(args) == 1:
        w = s_ = e = n = args[0]
    elif len(args) == 2 and isinstance(args[0], str):
        d = args[0]
        w = s_ = e = n = args[1]
    elif len(args) == 2:
        w = e = args[0]
        s_ = n = args[1]
    elif len(args) == 3:
        w, s_, e = args
        n = s_
    elif len(args) == 4:
        w, s_, e, n = args
    else:
        raise ValueError('Expand: invalid distances %r' % (args,))
    l, bt, r, t = b.left, b.bottom, b.right, b.top
    if d in (None, 'NORTH', 'NORTH_SOUTH'): t = t + n
    if d in (None, 'EAST', 'EAST_WEST'): r = r + e
    if d in (None, 'SOUTH', 'NORTH_SOUTH'): bt = bt - s_
    if d in (None, 'WEST', 'EAST_WEST'): l = l - w
    b.set(l, bt, r, t)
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


def AlignLocationToPoint(obj, loc, pt, filter=None):
    """Move obj so its loc location (of its shapes on layer filter) is at pt."""
    src = bbox(obj, make_Layer(filter) if filter is not None else None).location(loc)
    return _move(obj, pt.x - src.x, pt.y - src.y)


# ---- shape constructors -------------------------------------------------------

def make_Rect(layer, box=None, *rest):
    return Rect(make_Layer(layer), bbox(box) if box is not None else Box())


def make_Polygon(layer, points):
    # points may be Points or SKILL (x y) lists
    return Polygon(make_Layer(layer), [p if isinstance(p, Point) else Point(p[0], p[1])
                                       for p in points])


def make_Path(layer, width, points):
    return Path(make_Layer(layer), width, points)


def make_Text(layer, text, origin=None, height=0.1, alignment='CENTER_CENTER', orientation='R0', *rest):
    return Text(make_Layer(layer), text, origin or Point(0, 0), height, alignment, orientation)


def make_Grouping(name=None, comps=None):
    return Grouping(name, comps)


def FillBBoxWithRects(cls, layer, box, width=None, height=None, spaceX=None, spaceY=None,
                      gapStyle='MINIMUM', group=None):
    """Fill box with width x height rectangles at least spaceX/spaceY apart
    (rodFillBBoxWithRects: positions on the manufacturing grid). With
    DISTRIBUTE, a lone rectangle that spans the box in one direction is
    moved back to the box's edge there, as the runtime does."""
    box = bbox(box)
    layer = make_Layer(layer)
    if None in (width, height, spaceX, spaceY):
        raise NotImplementedError('FillBBoxWithRects without explicit sizes needs design rules')
    tech = _state.get('tech')
    mfg = tech['mfgGridResolution'] if tech is not None else None

    def axis(lo, hi, size, space):
        n = int((hi - lo + space + 1e-9) // (size + space))
        if n <= 0:
            return []
        used = n * size + (n - 1) * space
        if gapStyle == 'DISTRIBUTE' and n > 1:
            # spare space in whole grid steps; the first gaps take one more step
            step = mfg or grid()
            spare = int(round((hi - lo - n * size) / step))
            base, extra = divmod(spare, n - 1)
            out, x = [], lo
            for i in range(n):
                out.append(_q(x))
                x += size + (base + (1 if i < extra else 0)) * step
            return out
        else:
            gap = space
            start = lo if gapStyle == 'MINIMUM' else snap(lo + (hi - lo - used) / 2, 'FLOOR', mfg)
        return [_q(start + i * (size + gap)) for i in range(n)]

    xs = axis(box.left, box.right, width, spaceX)
    ys = axis(box.bottom, box.top, height, spaceY)
    if gapStyle == 'DISTRIBUTE' and len(xs) * len(ys) == 1:
        if abs(height - (box.top - box.bottom)) < 1e-9:
            ys = [box.bottom]
        if abs(width - (box.right - box.left)) < 1e-9:
            xs = [box.left]
    # the shapes made, as a list (as the runtime's rodFillBBoxWithRects);
    # they also go into group when one is given
    shapes = [Rect(layer, Box(x, y, x + width, y + height)) for x in xs for y in ys]
    if group is not None:
        for r in shapes:
            group.add(r)
    return shapes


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


def SetParams(obj, name, value=None):
    """SetParams(inst table): the instance's PCell parameters from the table
    (its master changes); SetParams(table name value): an entry."""
    if isinstance(obj, Instance):
        new = {k: v for k, v in name.items() if v != 'unbound'} if isinstance(name, dict) \
            else {name: value}
        obj.params.update(new)
        obj.explicit.update(new)            # stored on the instance even when default
        obj._geom = _master(obj.master, obj.params)
        obj.shapes = [(l, b.copy()) for l, b in obj._geom.shapes]
        for _, b in obj.shapes:
            _transform(b, obj._apply)
        return value
    obj[name] = value
    return value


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

class EncRule(list):
    """An enclosure rule, as the runtime keeps it: the list (left bottom
    right top)."""


def make_EncRule(*args):
    """make_EncRule(name v...) or make_EncRule((v...)): one value for all
    sides, (x y), or (left bottom right top)."""
    if len(args) == 1 and isinstance(args[0], (list, tuple)):
        v = list(args[0])
    else:
        v = list(args[1:])
    v = (v + [None] * 4)[:4]
    if v[1] is None:
        return EncRule([v[0]] * 4)
    if v[2] is None:
        return EncRule([v[0], v[1], v[0], v[1]])
    return EncRule(v)


def LEnc(r): return r[0]
def BEnc(r): return r[1]
def REnc(r): return r[2]
def TEnc(r): return r[3]
def XEnc(r): return r[0]
def YEnc(r): return r[1]
def SideEnc(r): return r[0]
def EndEnc(r): return r[1]


def _set_side(i):
    def f(r, v):
        r[i] = v
        return r
    return f


SetL, SetB, SetR, SetT = (_set_side(i) for i in range(4))
for _f, _n in zip((SetL, SetB, SetR, SetT), ('SetL', 'SetB', 'SetR', 'SetT')):
    _f.__name__ = _n


def _inc(*sides):
    def f(r, v):
        for i in sides:
            r[i] = Plus(r[i], v)
        return r
    return f


IncX, IncY = _inc(0, 2), _inc(1, 3)
IncL, IncB, IncR, IncT = _inc(0), _inc(1), _inc(2), _inc(3)
for _f, _n in zip((IncX, IncY, IncL, IncB, IncR, IncT), ('IncX', 'IncY', 'IncL', 'IncB', 'IncR', 'IncT')):
    _f.__name__ = _n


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


def make_Pin(name, term=None, shape=None):
    """make_Pin(pinname termname [shape]): the terminal is created if needed."""
    one = lambda x: x[0] if isinstance(x, (list, tuple)) and len(x) == 1 else x
    name, term = one(name), one(term)
    pin = Pin(name, term if term is not None else name)
    if shape is not None:
        pin.shapes.append(shape)
    return pin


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


def Remove(lst, *items):
    """Remove(table name ...) deletes the keys; Remove(list x ...) the elements."""
    for item in items:
        if isinstance(lst, Grouping):
            lst.comps.remove(item)
        elif isinstance(lst, dict):
            lst.pop(item, None)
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


def Has_key(tbl, key):
    """Has_key(table key): whether the table has a (bound) entry for key."""
    if tbl is None:
        return False
    try:
        v = tbl[key] if key in tbl else 'unbound'
    except TypeError:
        return False
    return v != 'unbound'


def Strip(x):
    return x.strip() if isinstance(x, str) else x


def Replace(x, old, new):
    """The runtime's Replace: x printed as a string if it is not one, then
    every match of the (rex) pattern old replaced by new."""
    if not isinstance(x, str):
        x = make_Str(x)
    return _pyre.sub(old, new.replace('\\', '\\\\'), x)


def Join(sep, lst):
    return sep.join(str(e) for e in lst)


class _Re(Props):
    """re->I and friends; Search(re pattern string flags)."""
    pass


import re as _pyre
re_ = _Re(I=_pyre.I, M=_pyre.M, S=_pyre.S)


def Search(re, pattern, string, flags=0):
    """(whole match, group 1, ...) with "" for groups that did not take part, or nil."""
    if isinstance(string, (list, tuple)) and len(string) == 1:
        string = string[0]
    m = _pyre.search(pattern, string or '', flags or 0)
    if m is None:
        return None
    return [m.group(0)] + [g if g is not None else '' for g in m.groups()]


def Sub(re, pattern, replace, input, flags=0):
    """Sub(re pattern replace input [flags]): replace every match."""
    if isinstance(input, (list, tuple)) and len(input) == 1:
        input = input[0]
    return _pyre.sub(pattern, replace, input or '', flags=flags or 0)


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
    return f is not None and not getattr(f, '_missing', False)


def _nil(*args, **kw):
    return None


# ---- names, library, cell properties -----------------------------------------------

_unique = [0]


def Name(kind=None, base='ILS'):
    """Name(Unique [base]): "base_N" from a counter starting at 1."""
    _unique[0] += 1
    return '%s_%d' % (base, _unique[0])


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


def GetPath(lib):
    """The library's directory (ddGetObjReadPath), from _state['lib_paths']."""
    return (_state.get('lib_paths') or {}).get(lib.name)


def Proxy(obj):
    return obj


def _cell_props(cell=None):
    cv = _state.get('cellview')
    loader = _state.get('cell_props_loader')
    if cell and loader and not (cv is not None and cv['cellName'] == cell):
        return loader(cell)
    return _state.get('cell_props') or {}


def GetCellProps(lib, cell):
    """The cell's properties as a table (missing names give unbound)."""
    return _Table(_cell_props(cell))


def GetProps(lib, cellName=None, viewName=None, readonly=True):
    """A cell's property bag as a list of (name value) pairs."""
    return [[k, v] for k, v in _cell_props(cellName).items()]


def _clean_string(v):
    """The runtime's CleanString: strip enclosing double quotes and spaces."""
    if isinstance(v, str):
        while len(v) >= 2 and v[0] == '"' and v[-1] == '"':
            v = v[1:-1]
        v = v.strip(' ')
    return v


def Eval(obj, frame, value):
    """The runtime's Eval on a property-bag string: "(...)" reads as quoted
    data, numbers become numbers, one-element lists unwrap, and a string
    naming a bound variable evaluates to it. Strings with self.x
    expressions are returned as they are."""
    import runtime as _rt, skillpp
    v = _clean_string(value)
    if isinstance(v, str) and 'self.' in v:
        return v
    if isinstance(v, str):
        if v.startswith('(') and v.endswith(')'):
            v = _rt.read_datum(v)
        elif v[:1] in '+-.0123456789' and v:
            for conv in (int, float):
                try:
                    v = conv(v)
                    break
                except ValueError:
                    pass
    while isinstance(v, (list, tuple)) and len(v) == 1:
        v = v[0]
    if isinstance(v, str) and skillpp._vars is not None and v in skillpp._vars:
        v = skillpp._vars[v]
    return v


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


def MakeGrouping(obj, name=None):
    """On the PCell: a new grouping of every figure not yet in a grouping
    (top-level groupings, instances and shapes)."""
    if _is_pcell(obj):
        figs = GetComps(obj)
        g = Grouping(name)
        for f in figs:
            g.add(f)
        return g
    return Grouping(name)


class _Table(dict):
    """A SKILL table made without a default: missing keys give unbound."""
    def __missing__(self, key):
        return 'unbound'


class _NoneTable(dict):
    """A table made with default None (the symbol): missing keys give 'None."""
    def __missing__(self, key):
        return 'None'


# cdfNumeric, as the runtime sets it up: CDF value suffixes, per-type defaults
# for parameters missing from the CDF, and the strings read as booleans
cdfNumeric = Props(
    scaling_factors=_Table({'y': 1e-24, 'z': 1e-21, 'a': 1e-18, 'f': 1e-15, 'p': 1e-12,
                            'n': 1e-09, 'u': 1e-06, 'm': 0.001, 'c': 0.01, '%': 0.01,
                            'k': 1000, 'K': 1000, 'M': 1000000, 'G': 1e9, 'T': 1e12,
                            'P': 1e15, 'E': 1e18, 'Z': 1e21, 'Y': 1e24}),
    cdfDef=_Table({'scaled_coord': iCoord(0), 'coord': iCoord(0), 'float': 0.0, 'int': 0,
                   'string': '', 'layer': '', 'boolean': None}),
    boolean_table=_NoneTable({'True': True, 't': True, 'T': True, 'ON': True,
                         'On': True, True: True, 'False': None, 'f': None, 'F': None,
                         'nil': None, 'None': None, 'Off': None, 'OFF': None,
                         None: None}))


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
def remove(x, lst):
    """remove(x list): the list without x; remove(key table): delete the key."""
    if isinstance(lst, dict):
        for k in (x, str(x).replace('\\', '')):
            if k in lst:
                del lst[k]
        return lst
    return [e for e in (lst or []) if e != x]


def ConvertEnvobj2Table(env):
    """A table of an environment object's (or property list's) variables."""
    t = _Table()
    for k in (env['?'] or []):
        t[k] = env[k]
    return t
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
    if hasattr(cls, 'cpl') and not isinstance(cls, str):      # a SKILL++ class object
        cls = cls.name
    if hasattr(obj, '_cls'):
        return cls in obj._cls.cpl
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


def Compress(pts, isClosed=True):
    """The point list without repeated and collinear points (in place, as
    dbCompressPointArray); closed by default."""
    def xy(p):
        return (p.x, p.y) if isinstance(p, Point) else (p[0], p[1])
    out = []
    for p in pts or []:
        if out and abs(xy(out[-1])[0] - xy(p)[0]) < 1e-9 and abs(xy(out[-1])[1] - xy(p)[1]) < 1e-9:
            continue
        out.append(p)
    if isClosed and len(out) > 1 and xy(out[0]) == xy(out[-1]):
        out.pop()
    changed = True
    while changed and len(out) > 2:
        changed = False
        n = len(out)
        for i in range(n if isClosed else n - 1):
            if not isClosed and i == 0:
                continue
            (ax, ay), (bx, by), (cx, cy) = xy(out[i - 1]), xy(out[i]), xy(out[(i + 1) % n])
            if abs((bx - ax) * (cy - by) - (by - ay) * (cx - bx)) < 1e-12:
                del out[i]
                changed = True
                break
    if isinstance(pts, list):
        pts[:] = out
        return pts
    return out


def make_PointList(*pts):
    return list(pts[0]) if len(pts) == 1 and isinstance(pts[0], (list, tuple)) else list(pts)


# ---- instances ------------------------------------------------------------------
# make_Instance("lib/cell" ?name n) places another cell. Its geometry comes from
# a master source: _state['masters'] maps "lib/cell" to a list of (Layer, Box),
# or set _state['master_loader'] to a function returning that list.

class MissingMaster(Exception):
    pass


class MasterGeom:
    """A master's geometry for instances of it: shapes [(layer, Box)],
    named components {name: [(layer, Box)]} (for FindCompRef) and terms
    {name: [pin figures [(layer, Box, points or None)]]} (for FindInstTerm)."""
    def __init__(self, shapes, named=None, terms=None, polys=None):
        self.shapes, self.named, self.terms = shapes, named or {}, terms or {}
        self.polys = polys or {}    # shape index -> outline [(x, y)] of a polygon


def _master(name, params=None):
    masters = _state.setdefault('masters', {})
    key = (str(name), tuple(sorted((k, repr(v)) for k, v in (params or {}).items())))
    if key not in masters:
        loader = _state.get('master_loader')
        geom = loader(name, params or {}) if loader else None
        if geom is None:
            raise MissingMaster('layout of cell %s is not available' % name)
        masters[key] = geom if isinstance(geom, MasterGeom) else MasterGeom(geom)
    return masters[key]


# orientation of a transform's linear part (a b c d): x' = a x + b y, y' = c x + d y
_ORIENT_OF = {(1, 0, 0, 1): 'R0', (0, -1, 1, 0): 'R90', (-1, 0, 0, -1): 'R180',
              (0, 1, -1, 0): 'R270', (-1, 0, 0, 1): 'MY', (0, -1, -1, 0): 'MYR90',
              (1, 0, 0, -1): 'MX', (0, 1, 1, 0): 'MXR90'}


class Instance(Comp):
    """An instance of a master (with PCell parameters): its placement is an
    affine transform, kept as the instance moves, rotates and mirrors."""
    def __init__(self, master, name=None, params=None):
        super().__init__()
        self.master, self.name = master, name
        self.params = dict(params or {})
        self.array = None                   # (rows, cols, dx, dy) for an array instance
        self.explicit = set()               # set with SetParams
        self.xf = (1, 0, 0, 1, 0, 0)        # a b c d e f: x' = a x + b y + e, y' = c x + d y + f
        self.orientation = 'R0'
        self._geom = _master(master, self.params)
        self.shapes = [(layer, box.copy()) for layer, box in self._geom.shapes]

    def _apply(self, x, y):
        a, b, c, d, e, f = self.xf
        return a * x + b * y + e, c * x + d * y + f

    def origin(self):
        return self.xf[4], self.xf[5]

    def orient(self):
        a, b, c, d = (int(round(v)) for v in self.xf[:4])
        return _ORIENT_OF.get((a, b, c, d), '?')

    def bbox(self, layer=None):
        b = Box()
        for l, box in self.shapes:
            if layer is None or l == layer:
                b.merge(box)
        return b

    def transform(self, f):
        for _, box in self.shapes:
            _transform(box, f)
        a, b, c, d, e, g = self.xf
        ox, oy = f(e, g)
        x1, y1 = f(e + a, g + c)
        x2, y2 = f(e + b, g + d)
        self.xf = (x1 - ox, x2 - ox, y1 - oy, y2 - oy, ox, oy)
        self.orientation = self.orient()

    def named(self, name):
        """The master's component name, placed by this instance."""
        shapes = self._geom.named.get(name)
        if shapes is None:
            return None
        out = []
        for l, box in shapes:
            b = box.copy()
            _transform(b, self._apply)
            out.append((l, b))
        return out

    def clone(self):
        c = Instance.__new__(Instance)
        Comp.__init__(c)
        c.master, c.name, c.orientation = self.master, self.name, self.orientation
        c.params, c.xf, c._geom = dict(self.params), self.xf, self._geom
        c.explicit = set(self.explicit)
        c.array = self.array
        c.shapes = [(l, b.copy()) for l, b in self.shapes]
        return c


class CompRef:
    """FindCompRef's result: a component inside an instance's master. Its box
    is the component's, placed by the instance; moving it moves the
    instance (the top of its hierarchy path)."""
    def __init__(self, inst, name):
        self.inst, self.name = inst, name
        self.props = {}
        self.layer = None

    def __getitem__(self, k):
        return self.name if k == 'name' else self.props.get(k)

    def bbox(self, layer=None):
        b = Box()
        for l, box in self.inst.named(self.name) or []:
            if layer is None or l == layer:
                b.merge(box)
        return b

    def transform(self, f):
        self.inst.transform(f)


class ShapeRef:
    """A pin figure of an instance's master, placed by the instance."""
    def __init__(self, inst, layer, box, points):
        self.inst, self.layer, self._box, self._points = inst, layer, box, points
        self.props = {}

    def __getitem__(self, k):
        if k == 'layer':
            return self.layer
        return self.props.get(k)

    def bbox(self, layer=None):
        if layer is not None and layer != self.layer:
            return Box()
        b = self._box.copy()
        _transform(b, self.inst._apply)
        return b

    def points(self):
        out = []
        for x, y in self._points:
            px, py = self.inst._apply(x, y)
            out.append(Point(iCoord(_q(px)), iCoord(_q(py))))
        return out

    def dir(self):
        return ['getBBox', 'getLayer'] + (['getPoints'] if self._points else [])


class InstPin:
    def __init__(self, inst, figs):
        self.shapes = [ShapeRef(inst, l, b, p) for l, b, p in figs]


class InstTerm:
    """FindInstTerm's result: a term of an instance's master."""
    def __init__(self, inst, name, pins):
        self.inst, self.name, self.pins = inst, name, pins

    def __getitem__(self, k):
        return self.name if k == 'name' else None


def FindInstTerm(inst, name):
    pins = inst._geom.terms.get(str(name)) if isinstance(inst, Instance) else None
    return InstTerm(inst, str(name), pins) if pins is not None else None


def GetInstPins(term):
    return [InstPin(term.inst, figs) for figs in term.pins] if term else []


def Dir(obj):
    """The method names of an object (as Python's dir)."""
    if hasattr(obj, 'dir'):
        return obj.dir()
    return [n for n in dir(obj) if not n.startswith('_')]


def FindCompRef(pcell, path, compRef=None):
    """A component of an instance's master by "instance/component" path, or nil."""
    parts = str(path).split('/')
    inst = FindComp(pcell, parts[0])
    if len(parts) == 1:
        return inst
    rest = '/'.join(parts[1:])           # masters name their instances' components by path
    if not isinstance(inst, Instance) or inst.named(rest) is None:
        return None
    return CompRef(inst, rest)


def oa_master_loader(libdir, tech):
    """A master loader reading "lib/cell" from libdir/cell/layout/layout.oa
    with oadb (layers named through the tech file). Labels are not geometry
    and are left out."""
    import os
    from oadb.layout import LayoutData, Rect as OARect, Text as OAText

    def load(name, params=None):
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


def make_InstanceArray(dloName, dX=0, dY=0, numRows=1, numCols=1, params=None, nodeSpec=None,
                       name=None, trans=None, **kw):
    """An array instance: numRows x numCols copies of the master, dX apart in
    x (columns) and dY in y (rows)."""
    inst = Instance(dloName, name, dict(params) if params else None)
    inst.array = (int(numRows), int(numCols), float(dX), float(dY))
    one = inst.shapes
    inst.shapes = []
    for r in range(int(numRows)):
        for c in range(int(numCols)):
            for l, b in one:
                b = b.copy()
                b.move(c * float(dX), r * float(dY))
                inst.shapes.append((l, b))
    return inst


def make_Instance(master, name=None, *rest, params=None, **kw):
    """make_Instance(master [?name n] [?params table]): an instance of the
    master (a PCell's with those parameters)."""
    name = kw.get('name', name)
    return Instance(master, name, dict(params) if params else None)


def Flatten(obj):
    """Replace an instance by its shapes (rectangles, and the polygons of a
    layout master); returns a Grouping."""
    if isinstance(obj, Instance):
        g = Grouping(obj.name)
        for i, (l, b) in enumerate(obj.shapes):
            pts = obj._geom.polys.get(i)
            if pts:                         # a polygon of the master, placed
                g.add(Polygon(l, [Point(iCoord(_q(x)), iCoord(_q(y)))
                                  for x, y in (obj._apply(px, py) for px, py in pts)]))
            else:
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


# ---- more runtime functions (following the runtime's own definitions) -------------

def Lock(obj):
    obj.props['locked'] = True
    return obj


def Unlock(obj):
    obj.props['locked'] = None
    return obj


def AlignLeftToCoord(obj, x):
    return _move(obj, float(x) - bbox(obj).left, 0)


def AlignRightToCoord(obj, x):
    return _move(obj, float(x) - bbox(obj).right, 0)


def AlignBottomToCoord(obj, y):
    return _move(obj, 0, float(y) - bbox(obj).bottom)


def AlignTopToCoord(obj, y):
    return _move(obj, 0, float(y) - bbox(obj).top)


def SetX(obj, v):
    """Point: its x; an enclosure rule (list): left and right."""
    if isinstance(obj, Point):
        obj.x = iCoord(_q(v))
    else:
        obj[0] = v
        obj[2] = v
    return obj


def SetY(obj, v):
    if isinstance(obj, Point):
        obj.y = iCoord(_q(v))
    else:
        obj[1] = v
        obj[3] = v
    return obj


def SetCoord(obj, direction, coord):
    {'NORTH': SetTop, 'SOUTH': SetBottom, 'EAST': SetRight, 'WEST': SetLeft}[direction](obj, coord)
    return obj


def Partition(x, n):
    """Split coordinate x n ways on the database grid: (quotient remainder)."""
    dbu = 1.0 / _state['tech'].dbu if _state.get('tech') else grid()
    xi, ni = int(round(float(x) / dbu)), int(round(float(n) / dbu)) if isinstance(n, iCoord) else int(n)
    return [iCoord(_q((xi // ni) * dbu)), iCoord(_q((xi % ni) * dbu))]


def Group(lst, i):
    return lst[i] if lst is not None and i < len(lst) else None


def Itemgetter(x, *rest):
    return x


def MakeTableFromArray(arr):
    t = _Table()
    for k, v in arr:
        t[k] = v
    return t


def Set(*args):
    """Set(box other): box takes other's edges; Set(box l b r t)."""
    if len(args) == 2:
        b, o = args[0], bbox(args[1])
        return bbox(b).set(o.left, o.bottom, o.right, o.top) and b
    if len(args) == 5:
        bbox(args[0]).set(*args[1:])
        return args[0]
    raise NotImplementedError('Set%r' % (args,))


def Get(table, key, default=None):
    v = table[key] if key in table else 'unbound'
    return default if v == 'unbound' else v


def ShapeFilter(layer=None):
    return layer


def GetPoints(obj):
    if isinstance(obj, Polygon):
        return list(obj.points)
    if isinstance(obj, ShapeRef) and obj._points:
        return obj.points()
    b = bbox(obj)
    return [b.location('UPPER_LEFT'), b.location('UPPER_RIGHT'),
            b.location('LOWER_RIGHT'), b.location('LOWER_LEFT')]



def ToPathList(box, width):
    """Points of a path running around box (width/2 inside its corner)."""
    b = bbox(box)
    h = Bisect(width)
    return [Point(b.left + h, b.bottom), Point(b.right, b.bottom), Point(b.right, b.top),
            Point(b.left, b.top), Point(b.left, b.bottom - h)]


def Box2list(cls, box):
    b = bbox(box)
    return [make_iCoord(b.left), make_iCoord(b.bottom), make_iCoord(b.right), make_iCoord(b.top)]


# ---- geometric booleans (the runtime's FgAnd/FgNot/FgXor over dbLayerAnd/...) -----

def _fig_inputs(obj, layer_filter):
    if isinstance(obj, Grouping):
        comps = _flat_shapes(obj)
        if layer_filter is not None:
            f = make_Layer(layer_filter)
            comps = [c for c in comps if c.layer == f]
        return comps
    return [obj]


def _flat_shapes(g):
    out = []
    for c in g.comps:
        if isinstance(c, Grouping):
            out += _flat_shapes(c)
        else:
            out.append(c)
    return out


def _region(shapes):
    import klayout.db as db
    u = _dbu()
    r = db.Region()
    for c in shapes:
        if isinstance(c, Rect):
            b = c.box
            r.insert(db.Box(*(int(round(v / u)) for v in (b.left, b.bottom, b.right, b.top))))
        elif isinstance(c, Path):
            r.insert(db.Path([db.Point(int(round(p.x / u)), int(round(p.y / u))) for p in c.points],
                             int(round(c.width / u))).polygon())
        elif isinstance(c, Polygon):
            r.insert(db.Polygon([db.Point(int(round(p.x / u)), int(round(p.y / u))) for p in c.points]))
        elif isinstance(c, Instance):
            for l, b in c.shapes:
                r.insert(db.Box(*(int(round(v / u)) for v in (b.left, b.bottom, b.right, b.top))))
    return r


def _dbu():
    return 1.0 / _state['tech'].dbu if _state.get('tech') else grid()


def _keyhole(poly):
    """Points of a klayout polygon, its holes joined to the hull as OA does:
    a slit from each hole's top-right vertex straight up to the hull."""
    pts = [(q.x, q.y) for q in poly.each_point_hull()]
    for h in range(poly.holes()):
        hole = [(q.x, q.y) for q in poly.each_point_hole(h)]
        px, py = max(hole)                     # rightmost, then topmost vertex
        k = hole.index((px, py))
        hole = hole[k:] + hole[:k]
        best = None                            # nearest horizontal edge above
        for i in range(len(pts)):
            (ax, ay), (bx, by) = pts[i], pts[(i + 1) % len(pts)]
            if ay == by and ay > py and min(ax, bx) <= px <= max(ax, bx):
                if best is None or ay < best[1]:
                    best = (i, ay)
        if best is None:
            continue
        i, top = best
        pts = pts[:i + 1] + [(px, top)] + hole + [(px, py), (px, top)] + pts[i + 1:]
    out = []                                   # drop repeats and collinear points
    for q in pts:
        if out and out[-1] == q:
            continue
        out.append(q)
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            if (b[0] - a[0]) * (c[1] - b[1]) == (b[1] - a[1]) * (c[0] - b[0]):
                del out[i]
                changed = True
                break
    return out


def _boolean(op):
    def f(obj, comp, resultLayer, filter=None, compFilter=None):
        a = _region(_fig_inputs(obj, filter))
        b = _region(_fig_inputs(comp, compFilter))
        res = {'and': a & b, 'not': a - b, 'xor': a ^ b}[op].merged()
        layer = make_Layer(resultLayer)
        u = _dbu()
        g = Grouping('')
        for poly in res.each():
            if poly.is_box():
                bb = poly.bbox()
                g.add(Rect(layer, Box(bb.left * u, bb.bottom * u, bb.right * u, bb.top * u)))
            else:
                g.add(Polygon(layer, [Point(x * u, y * u) for x, y in _keyhole(poly)]))
        return g
    f.__name__ = {'and': 'FgAnd', 'not': 'FgNot', 'xor': 'FgXor'}[op]
    return f


FgAnd, FgNot, FgXor = _boolean('and'), _boolean('not'), _boolean('xor')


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
    if isinstance(target, Grouping):
        #Add(group item ...) or Add(group (item ...)); one-element lists unwrap
        items = args[0] if len(args) == 1 and isinstance(args[0], (list, tuple)) else args
        for item in items:
            while isinstance(item, (list, tuple)) and len(item) == 1:
                item = item[0]
            target.add(item)
        return target
    raise NotImplementedError('Add on %r' % (target,))


def Open(what, arg=None, *rest, **kw):
    if what is Tech:
        return _state['tech']
    if isinstance(what, LibClass):         # Open(Lib name): the library, or nil
        return LibObj(arg) if arg in (_state.get('lib_paths') or {}) else None
    raise NotImplementedError('Open %r' % (what,))


def GetActiveCellView(lib=None):
    return _state['cellview']


def dbGetOverlaps(cv, region, lpp=None, depth=0, *rest):
    """The cell's shapes (on lpp: (layer) or (layer purpose)) whose boxes
    overlap or touch region."""
    want = None
    if lpp is not None:
        want = make_Layer(*lpp) if isinstance(lpp, (list, tuple)) else make_Layer(lpp)
    r = bbox(region)
    out = []
    for c in _leaves():
        if isinstance(c, Instance) or (want is not None and c.layer != want):
            continue
        b = c.bbox()
        if b.normal() and b.left <= r.right and r.left <= b.right and b.bottom <= r.top and r.bottom <= b.top:
            out.append(c)
    return out or None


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
             HandleException, Error, GetActiveCellView, dbGetOverlaps, FindInstTerm, GetInstPins, Dir, cdfGetCellCDF, cdfFindParamByName,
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
             make_EncRule, LEnc, REnc, BEnc, TEnc, XEnc, YEnc, IncX, IncY, IncL, IncB, IncR, IncT,
             SideEnc, EndEnc, SetL, SetB, SetR, SetT,
             make_Term, make_Pin, AddShape, GetShapeRefs, SetMustJoin, Find,
             Append, Pop, Len, Range, Subscript, Remove, Declare, SetArray, make_Dictionary,
             Has_key, Strip, Replace, Join, Search, Sub, atoi, strlen, last, stringToSymbol,
             warn, err, __Str__, fboundp, Name, GetName, GetLib, GetCellProps, GetProps, GetPath, Proxy, Eval,
             dbSetShapeColor, dbGetShapeColor, dbSetShapeColorLocked,
             dbIsShapeColoringAllowed, dbIsId, MakeGrouping,
             Abs, Max, Min, Not, FloorDiv, Sorted, Sort, lowerCase, upperCase, reverse,
             remove, copy, eq, neq, cmp, classp, slotValue, setSlotValue, IsInstance,
             CenterCenter, CenterLeft, CenterRight, Fix, Rotate180, Rotate270, GetArea,
             IsOnGrid, SnapTowards, make_iPoint, make_PointList, Compress, make_Instance, make_InstanceArray, FindCompRef, SetParams, Flatten,
             ConvertEnvobj2Table, Lock, Unlock, AlignLeftToCoord, AlignRightToCoord,
             AlignBottomToCoord, AlignTopToCoord, SetX, SetY, SetCoord, Partition, Group,
             Itemgetter, MakeTableFromArray, Set, Get, ShapeFilter, GetPoints,
             FgAnd, FgNot, FgXor, ToPathList, Box2list]
def HasNoArea(x, *rest):
    """Height or width of x's bounding box <= 0."""
    b = bbox(x)
    if not b.normal():
        return True
    return (b.top - b.bottom) <= 0 or (b.right - b.left) <= 0


def _lindex(lst, x):
    """SKILL lindex: x's 1-based position in lst (equal), or nil."""
    for i, e in enumerate(lst or []):
        if e == x:
            return i + 1
    return None


def _nconc(*lists):
    """SKILL nconc: the lists joined, the first non-nil one extended in place."""
    out = None
    for l in lists:
        if not l:
            continue
        if out is None:
            out = l if isinstance(l, list) else list(l)
        else:
            out.extend(l)
    return out


def _skill_type(x):
    """SKILL type(): the type's symbol (nil is a list; a string here is a string)."""
    if x is None or isinstance(x, (list, tuple)):
        return 'list'
    if isinstance(x, bool):
        return 'symbol'
    if isinstance(x, int):
        return 'fixnum'
    if isinstance(x, float):
        return 'flonum'
    if isinstance(x, str):
        return 'string'
    if isinstance(x, dict):
        return 'assocTable'
    if callable(x):
        return 'funobj'
    return 'standardObject' if hasattr(x, '_cls') else 'other'


ALIASES = {'ExpandDir': Expand, 'ExpandEdge': Expand, 'ValueError': ValueError_,
           'type': _skill_type, 'lindex': _lindex, 'nconc': _nconc, 'HasNoArea': HasNoArea,
           # symbols are Python strings here
           'symbolToString': lambda s: None if s is None else str(s),
           'stringToSymbol': lambda s: s}
# editing aids (stretch handles, abutment): no effect on the generated shapes
NILS = ['ApcStretchHandle', 'ApcAutoAbutment', 'ApcAddSupportingiPODEAbutment',
        'ApcAbutEnable', 'ApcAddSupportingShapeAbutment',
        'dbCreateTermNetExpr']   # inherited connections: no geometry
VARIABLES = {'DB_UNIT': 'DB_UNIT', 'USER_UNIT': 'USER_UNIT', 'Lib': Lib, 'Tech': Tech, 'iCoord': 'iCoord', 'Coord': 'Coord',
             'Direction': Direction, 'Location': Location, 'Orientation': Orientation,
             'TermType': TermType, 'GapStyle': GapStyle, 'SnapType': SnapType,
             'Rect': 'Rect', 'Pin': 'Pin', 'Grouping': 'Grouping', 'Layer': 'Layer',
             'Box': 'Box', 'Point': 'Point'}
VARIABLES.update({d: d for d in DIRECTIONS})
# the runtime's other global constants (snap modes, orientations, gap styles,
# term types, ...); location names stay as this module spells them
VARIABLES.update({k: k for k in ('CEIL', 'TRUNC', 'ROUND', 'FLOOR', 'ROUND_CEIL', 'MINIMUM',
                                 'DISTRIBUTE', 'MIN_CENTER', 'R0', 'R90', 'R180', 'R270', 'MX',
                                 'MY', 'MXR90', 'MYR90', 'TRUNCATE', 'EXTEND', 'BREAK', 'CONTINUE',
                                 'DB_UNIT', 'USER_UNIT', 'Instance', 'Net', 'Path', 'Polygon',
                                 'Text', 'Arc', 'Line', 'PointList', 'ParamArray',
                                 'ParamSpecArray', 'PhysicalComponent', 'DualCoordValue',
                                 'Dictionary', 'DefaultDict', 'LayerDict', 'RulesDict', 'CDF',
                                 'VARIABLE', 'tuple')})
VARIABLES.update({'ROUND_CEILING': 'CEIL', 'ROUND_FLOOR': 'TRUNC', 'ROUND_HALF_UP': 'ROUND',
                  'ANALOG': 'analog', 'CLOCK': 'clock', 'GROUND': 'ground', 'INPUT': 'input',
                  'OUTPUT': 'output', 'INPUT_OUTPUT': 'inputOutput', 'JUMPER': 'jumper',
                  'POWER': 'power', 'RESET': 'reset', 'SCAN': 'scan', 'SIGNAL': 'signal',
                  'SWITCH': 'switch', 'TIEHI': 'tieHi', 'TIELO': 'tieLo', 'TIEOFF': 'tieOff',
                  'Angle': 45.0, 'Index': 0, 'CaseLess': True, 'DotAll': True, 'MultiLine': True,
                  'Ruleset': True, 'DeviceContext': True, 'Last': None, 'LibCellPropTable': None,
                  'TempNodeSpec': None, 'MultiLineString': '\n\n\n'})
VARIABLES.update({'Unique': 'Unique', 're': re_, 'cdfNumeric': cdfNumeric, 'Term': 'Term',
                  'None': 'None',   # the runtime's "no value" marker (not nil)
                  'True': True, 'False': None})


def reset(cellview=None):
    """Start a new cell: forget the previous cell's components, pins and terms."""
    _state.update(cellview=cellview, comps=[], pins={}, terms={}, pcell=None)
    _unique[0] = 0


# methods the host runtime defines on its base classes; the library's own
# methods take precedence ((generic, class) -> function)
def _true(*args, **kw):
    return True


def _apcgen_init(self, *args, **kw):
    # the runtime's apcGen initializeInstance: its fresh __class__ table is
    # made by skillpp.makeInstance, its grid and cellview maps live in _state
    return self


def _apcgen_setup_grid(self, *args, **kw):
    # the runtime's apcGen setupGrid: iCoord on the tech's manufacturing grid
    return DefineGrid('iCoord', GetGridResolution(_state.get('tech')))


def _self(self, *args, **kw):
    return self


RUNTIME_METHODS = {('ApcInitClassData', 'pcObj'): _true,
                   # a GroupingObject is set up when made; the runtime's
                   # initializers only add the grouping bookkeeping
                   ('initializeInstance', 'CompoundComponent'): _self,
                   ('initializeInstance', 'Grouping'): _self,
                   ('setupGrid', 'apcGen'): _apcgen_setup_grid,
                   ('initializeInstance', 'apcGen'): _apcgen_init}


def install(skill, tech=None):
    """skill: interp's skill namespace (procedures, variables)."""
    import skillpp
    _state['tech'] = tech
    skillpp.native.update({'Box': Box, 'Point': Point})
    skillpp.native_bases.update({'Grouping': GroupingObject})
    for (gen, cls), f in RUNTIME_METHODS.items():
        name = '_runtime_%s__%s' % (gen, cls)
        skill.procedures[name] = f
        table = skillpp.generics.setdefault(gen, {})
        table.setdefault(cls, name)
        if gen not in skill.procedures or getattr(skill.procedures[gen], '__qualname__', '').startswith('load_context'):
            skill.procedures[gen] = skillpp.make_generic(gen)
    if _on_make not in skillpp.on_make:
        skillpp.on_make.append(_on_make)
    for f in FUNCTIONS:
        skill.procedures[f.__name__] = f
    for n, f in ALIASES.items():
        skill.procedures[n] = f
    for n in NILS:
        skill.procedures[n] = _nil
    import cdsvia
    skill.procedures['_dbiPDDCreateCdsVia'] = cdsvia._dbiPDDCreateCdsVia
    for k, v in VARIABLES.items():
        skill.variables[k] = v
