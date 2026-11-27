"""SVG artwork -> CadQuery faces (for inlays / emboss / engrave).

    from lib import svg2d
    shp = svg2d.load("logo.svg")                 # shapely (Multi)Polygon, SVG units
    shp = svg2d.fit(shp, 36, 36)                 # scaled to fit 36x36 mm, centred at 0,0
    faces = svg2d.to_faces(shp)                  # list[cq.Face] on XY
    solid = svg2d.extrude(shp, 0.6)              # cq.Workplane

Which paths count as "ink": every filled shape whose fill is not white/none
(default), or only the fills listed in `fills=["#000000", ...]`. Inside one path
sub-paths combine with even-odd (holes in letters work); separate paths of ink
colour are unioned, and a later *non*-ink (e.g. white) path drawn on top is cut out,
so layered logos (white details over a dark shield) come out right.
Needs: svgelements, shapely (see requirements.txt).
"""
from __future__ import annotations

import cadquery as cq
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

_WHITE = {"#ffffff", "#fff", "white"}


def _hex(c) -> str | None:
    if c is None or getattr(c, "value", None) is None:
        return None
    if c.alpha == 0:
        return None
    return c.hexrgb.lower()


def _path_polys(path, step: float):
    """Even-odd polygon of one svgelements Path (already transformed)."""
    shape = None
    for sub in path.as_subpaths():
        sp = type(path)(sub)
        n = max(8, int(sp.length(error=1e-3) / step))
        pts = [(p.x, p.y) for p in (sp.point(i / n) for i in range(n + 1))
               if p is not None]
        if len(pts) < 3:
            continue
        poly = Polygon(pts).buffer(0)
        if poly.is_empty:
            continue
        shape = poly if shape is None else shape.symmetric_difference(poly)
    return shape


def load(path: str, *, fills: list[str] | None = None, step: float = 0.25):
    """Ink region of an SVG as a shapely geometry in SVG user units, Y up."""
    import svgelements as se

    svg = se.SVG.parse(path, reify=True)
    want = {f.lower() for f in fills} if fills else None
    ink = None
    for el in svg.elements():
        if not isinstance(el, se.Shape):
            continue
        fill = _hex(el.fill)
        if fill is None:
            continue
        geo = _path_polys(se.Path(el), step)
        if geo is None or geo.is_empty:
            continue
        is_ink = (fill in want) if want else (fill not in _WHITE)
        if is_ink:
            ink = geo if ink is None else ink.union(geo)
        elif ink is not None:
            ink = ink.difference(geo)  # light detail painted over the ink
    if ink is None:
        raise ValueError(f"{path}: no filled ink shapes found")
    return affinity.scale(ink, 1, -1, origin=(0, 0))  # SVG is Y-down


def fit(geo, w: float, h: float):
    """Uniformly scale `geo` to fit a w x h box, centred on the origin."""
    x0, y0, x1, y1 = geo.bounds
    k = min(w / (x1 - x0), h / (y1 - y0))
    geo = affinity.translate(geo, -(x0 + x1) / 2, -(y0 + y1) / 2)
    return affinity.scale(geo, k, k, origin=(0, 0))


def _polys(geo):
    geo = unary_union(geo).buffer(0)
    if isinstance(geo, Polygon):
        return [geo]
    if isinstance(geo, MultiPolygon):
        return list(geo.geoms)
    return [g for g in getattr(geo, "geoms", []) if isinstance(g, Polygon)]


def _wire(ring) -> cq.Wire:
    pts = [cq.Vector(x, y, 0) for x, y in list(ring.coords)[:-1]]
    return cq.Wire.makePolygon(pts, close=True)


def to_faces(geo, min_area: float = 0.05) -> list[cq.Face]:
    out = []
    for poly in _polys(geo):
        if poly.area < min_area:
            continue
        poly = poly.simplify(0.02)
        holes = [_wire(r) for r in poly.interiors if Polygon(r).area >= min_area]
        out.append(cq.Face.makeFromWires(_wire(poly.exterior), holes))
    return out


def extrude(geo, height: float) -> cq.Workplane:
    solids = [cq.Solid.extrudeLinear(f, cq.Vector(0, 0, height)) for f in to_faces(geo)]
    return cq.Workplane("XY").add(solids).combine()
