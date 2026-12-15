#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Write generated masters to GDS through klayout.

Layers map to (OA layer number, datatype): datatype 0 for the drawing
purpose, the purpose number for other purposes (65000 - n for OA's
negative built-in purposes).
"""

import klayout.db as kdb

from .comps import Rect, Polygon, Path, Text, Dot, Grouping, Instance, InstanceArray
from .geo import _units


def datatype(purpose_number):
    if purpose_number in (-1, 0xffffffff):
        return 0
    if purpose_number >= 1 << 31:
        purpose_number -= 1 << 32
    return 65000 - purpose_number if purpose_number < 0 else purpose_number


def _ktrans(t):
    """klayout Trans of an OA transform (MX = M0, MY = M90, MXR90 = M45,
    MYR90 = M135)."""
    code = {0: kdb.Trans.R0, 1: kdb.Trans.R90, 2: kdb.Trans.R180, 3: kdb.Trans.R270,
            4: kdb.Trans.M90, 5: kdb.Trans.M135, 6: kdb.Trans.M0, 7: kdb.Trans.M45}[t._o.value]
    return kdb.Trans(code, t._x, t._y)


class Writer:
    def __init__(self):
        self.layout = kdb.Layout()
        self.layout.dbu = 1.0 / _units.dbu
        self._cells = {}
        self._layers = {}

    def _layer(self, layer, tech):
        key = (layer._layer, layer._purpose)
        li = self._layers.get(key)
        if li is None:
            n = tech._layer_number(layer._layer)
            dt = datatype(tech._purpose_number(layer._purpose))
            li = self._layers[key] = self.layout.layer(n, dt)
        return li

    def cell(self, master, name=None):
        c = self._cells.get(id(master))
        if c is not None:
            return c
        if name is None:
            base = master._cell
            name = base
            i = 1
            while self.layout.has_cell(name):
                name = '%s_%d' % (base, i)
                i += 1
        c = self.layout.create_cell(name)
        self._cells[id(master)] = c
        for comp in master.getLeafComps():
            self._emit(c, comp, master.tech)
        return c

    def _emit(self, cell, comp, tech):
        if isinstance(comp, Instance):
            sub = self.cell(comp._master)
            t = _ktrans(comp._trans)
            if isinstance(comp, InstanceArray) and (comp._rows > 1 or comp._cols > 1):
                cell.insert(kdb.CellInstArray(sub.cell_index(), t, kdb.Vector(comp._dx, 0),
                                              kdb.Vector(0, comp._dy), comp._cols, comp._rows))
            else:
                cell.insert(kdb.CellInstArray(sub.cell_index(), t))
            return
        if isinstance(comp, Grouping):
            return
        li = self._layer(comp._layer, tech)
        shapes = cell.shapes(li)
        if isinstance(comp, Rect):
            b = comp._b
            if b.isInverted():
                return
            shapes.insert(kdb.Box(b._l, b._b, b._r, b._t))
        elif isinstance(comp, Path):
            from .pathgeo import kpath
            shapes.insert(kpath(comp._pts, comp._w, comp._style, comp._bext, comp._eext))
        elif isinstance(comp, Polygon):
            shapes.insert(kdb.Polygon([kdb.Point(p._x, p._y) for p in comp._pts]))
        elif isinstance(comp, Text):
            t = kdb.Text(comp._text, kdb.Trans(comp._o._x, comp._o._y))
            t.size = comp._h
            shapes.insert(t)
        elif isinstance(comp, Dot):
            b = comp._box()
            shapes.insert(kdb.Box(b._l, b._b, b._r, b._t))

    def write(self, path):
        self.layout.write(path)


def write_gds(master, path, top=None):
    w = Writer()
    w.cell(master, top)
    w.write(path)
    return w.layout


def component_region(comp, filter):
    """The merged geometry of a component on the filter's layers (all
    layers flattened together), database units."""
    r = kdb.Region()
    from .comps import _leaves, PhysicalCompRef
    for c in _leaves(comp):
        if isinstance(c, Instance):
            sub = kdb.Region()
            for leaf in c._master.getLeafComps():
                sub += component_region(leaf, filter)
            r += sub.transformed(_ktrans(c._trans))
            continue
        if not hasattr(c, '_layer') or not filter.includes(c._layer):
            continue
        if isinstance(c, Rect):
            b = c._b
            if not b.isInverted():
                r.insert(kdb.Box(b._l, b._b, b._r, b._t))
        elif isinstance(c, Path):
            r += c._region()
        elif isinstance(c, Polygon):
            r.insert(kdb.Polygon([kdb.Point(p._x, p._y) for p in c._pts]))
    return r
