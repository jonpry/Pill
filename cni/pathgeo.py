#Copyright (C) 2026 Jon Pry
#
#This file is part of Pill.
#
#Pill is free software: you can redistribute it and/or modify
#it under the terms of the GNU General Public License as published by
#the Free Software Foundation, either version 2 of the License, or
#(at your option) any later version.

"""Path outlines (centre line, width, end style), as OpenAccess computes
a path's boundary: the right-hand offset of the centre line forward,
then the left-hand offset backward, corners at the intersections of the
offset lines (each offset rounded to whole database units first). A
two-point orthogonal path is a rectangle listed clockwise from its
lower-left corner."""

import math

import klayout.db as kdb

from .geo import PathStyle


def _ends(width, style, begin_ext, end_ext):
    if style == PathStyle.EXTEND:
        return width // 2, width // 2
    if style == PathStyle.VARIABLE:
        return begin_ext, end_ext
    return 0, 0


def _round(x):
    return int(math.copysign(math.floor(abs(x) + 0.5), x))


def _dedup(points):
    pts = [(p._x, p._y) for p in points]
    out = pts[:1]
    for q in pts[1:]:
        if q != out[-1]:
            out.append(q)
    return out


def boundary(points, width, style, begin_ext=0, end_ext=0):
    """[(x, y)] of the path's boundary polygon, in OA order."""
    pts = _dedup(points)
    if len(pts) < 2:
        return []
    b, e = _ends(width, style, begin_ext, end_ext)
    half = width / 2

    def unit(p, q):
        dx, dy = q[0] - p[0], q[1] - p[1]
        n = math.hypot(dx, dy)
        return dx / n, dy / n

    # extend the ends along their segments
    ux, uy = unit(pts[0], pts[1])
    first = (pts[0][0] - _round(ux * b), pts[0][1] - _round(uy * b))
    vx, vy = unit(pts[-2], pts[-1])
    last = (pts[-1][0] + _round(vx * e), pts[-1][1] + _round(vy * e))
    pts = [first] + pts[1:-1] + [last]

    segs = []
    for p, q in zip(pts, pts[1:]):
        dx, dy = unit(p, q)
        # right-hand normal, rounded
        rx, ry = _round(dy * half), _round(-dx * half)
        segs.append((p, q, rx, ry))

    def side(sign):
        out = []
        p, q, rx, ry = segs[0]
        out.append((p[0] + sign * rx, p[1] + sign * ry))
        for (p1, q1, ax, ay), (p2, q2, bx, by) in zip(segs, segs[1:]):
            a0 = (p1[0] + sign * ax, p1[1] + sign * ay)
            a1 = (q1[0] + sign * ax, q1[1] + sign * ay)
            b0 = (p2[0] + sign * bx, p2[1] + sign * by)
            b1 = (q2[0] + sign * bx, q2[1] + sign * by)
            out.append(_intersect(a0, a1, b0, b1))
        p, q, rx, ry = segs[-1]
        out.append((q[0] + sign * rx, q[1] + sign * ry))
        return out

    right, left = side(1), side(-1)
    if len(segs) == 1 and (pts[0][0] == pts[1][0] or pts[0][1] == pts[1][1]):
        xs = [x for x, _ in right + left]
        ys = [y for _, y in right + left]
        l, bt, r, t = min(xs), min(ys), max(xs), max(ys)
        return [(l, bt), (l, t), (r, t), (r, bt)]
    return right + left[::-1]


def _intersect(a0, a1, b0, b1):
    d1 = (a1[0] - a0[0], a1[1] - a0[1])
    d2 = (b1[0] - b0[0], b1[1] - b0[1])
    den = d1[0] * d2[1] - d1[1] * d2[0]
    if den == 0:
        return a1
    t = ((b0[0] - a0[0]) * d2[1] - (b0[1] - a0[1]) * d2[0]) / den
    return (_round(a0[0] + t * d1[0]), _round(a0[1] + t * d1[1]))


def path_region(points, width, style, begin_ext=0, end_ext=0):
    """The area of the path as a merged klayout Region."""
    r = kdb.Region()
    bd = boundary(points, width, style, begin_ext, end_ext)
    if len(bd) >= 3:
        r.insert(kdb.Polygon([kdb.Point(x, y) for x, y in bd], True))
    return r.merged()


def kpath(points, width, style, begin_ext=0, end_ext=0):
    """The path as a klayout Path (written to GDS as a PATH element)."""
    b, e = _ends(width, style, begin_ext, end_ext)
    return kdb.Path([kdb.Point(x, y) for x, y in _dedup(points)], width, b, e,
                    style == PathStyle.ROUND)


def path_polygon(points, width, style, begin_ext=0, end_ext=0):
    return boundary(points, width, style, begin_ext, end_ext)
