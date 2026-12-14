"""Virtuoso's built-in cdsVia generator, _dbiPDDCreateCdsVia.

SKILL PCell vias made with the "cdsVia" template keep a pcGenCell that
reads the via's parameters and then calls this function, which Virtuoso
implements in C. It draws a row x column array of cuts on the cut layer,
then the two metal (or diffusion / poly) layers around the array, each
grown by its own X and Y enclosure (a negative enclosure leaves the layer
narrower than the cuts), then any implant layers around layer1 / layer2.

The geometry here was worked out from a library's saved default-parameter
supermasters: cuts cutLayerW wide (X) and cutLayerL tall (Y), xCutSpacing /
yCutSpacing between cut edges, the array placed by origin (centerCenter
centres it on 0,0). A layer direction that names sides (e.g. "RB")
puts the enclosure on those sides and the layer's default override on the
opposite ones; X, Y and XY are symmetric.
"""

import pycell


def _layer(x):
    """"M1", ("M1" "drawing") or a Layer -> Layer."""
    return pycell.make_Layer(x)


def _origin_offset(origin, w, h):
    """Lower-left corner of a w x h cut array for an origin keyword: the
    first word places it vertically (lower, center, upper), the second
    horizontally (Left, Center, Right)."""
    o = (origin or 'centerCenter').lower()
    for v, dy in (('lower', 0.0), ('center', -h / 2), ('upper', -h)):
        if o.startswith(v):
            rest = o[len(v):]
            break
    else:
        raise ValueError('cdsVia: unknown origin %r' % origin)
    dx = {'left': 0.0, 'center': -w / 2, 'right': -w}.get(rest)
    if dx is None:
        raise ValueError('cdsVia: unknown origin %r' % origin)
    return dx, dy


def _implants(spec):
    """An implant parameter: nil, or a list of ((layer purpose) enclosure)
    entries (one pair alone is accepted too)."""
    if not spec:
        return []
    if len(spec) == 2 and isinstance(spec[1], (int, float)) and not isinstance(spec[1], bool):
        spec = [spec]
    return [(e[0], float(e[1])) for e in spec]


def _sides(direction, ex, ey, dx, dy):
    """((left right) (bottom top)) enclosures. A direction naming sides (L, R,
    T, B, e.g. "RB") gives those sides the enclosure and the opposite ones the
    default override; X, Y and XY enclose both sides of each axis alike."""
    d = (direction or '').upper()
    dx = ex if dx is None else dx
    dy = ey if dy is None else dy
    x = (dx, ex) if 'R' in d else (ex, dx) if 'L' in d else (ex, ex)
    y = (ey, dy) if 'B' in d else (dy, ey) if 'T' in d else (ey, ey)
    return x, y


def _rect(layer, l, b, r, t):
    q = pycell.snap
    return pycell.Rect(_layer(layer), pycell.Box(q(l), q(b), q(r), q(t)))


def _dbiPDDCreateCdsVia(cv, cutLayer, layer1, layer2, row, column, origin, stackedVias,
                        cutLayerW, cutLayerL, xCutSpacing, yCutSpacing,
                        layer1XEnclosure, layer1YEnclosure, layer2XEnclosure, layer2YEnclosure,
                        layer1Direction=None, layer2Direction=None,
                        layer1XDefOverride=None, layer1YDefOverride=None,
                        layer2XDefOverride=None, layer2YDefOverride=None,
                        abutState=0, implantLayer1=None, implantLayer2=None,
                        diffusionSpacing=None, abutClass=None):
    row, column = int(row or 1), int(column or 1)
    w = column * cutLayerW + (column - 1) * xCutSpacing
    h = row * cutLayerL + (row - 1) * yCutSpacing
    x0, y0 = _origin_offset(origin, w, h)
    for i in range(row):
        for j in range(column):
            l = x0 + j * (cutLayerW + xCutSpacing)
            b = y0 + i * (cutLayerL + yCutSpacing)
            _rect(cutLayer, l, b, l + cutLayerW, b + cutLayerL)
    boxes = []
    for lay, ex, ey, d, dx, dy in (
            (layer1, layer1XEnclosure, layer1YEnclosure, layer1Direction,
             layer1XDefOverride, layer1YDefOverride),
            (layer2, layer2XEnclosure, layer2YEnclosure, layer2Direction,
             layer2XDefOverride, layer2YDefOverride)):
        (el, er), (eb, et) = _sides(d, ex, ey, dx, dy)
        box = (x0 - el, y0 - eb, x0 + w + er, y0 + h + et)
        boxes.append(box)
        _rect(lay, *box)
    for (l, b, r, t), spec in zip(boxes, (implantLayer1, implantLayer2)):
        for lay, e in _implants(spec):
            _rect(lay, l - e, b - e, r + e, t + e)
    return True
