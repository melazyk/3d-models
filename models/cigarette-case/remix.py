"""Cigarette box (MakerWorld #1160355, "cigarette_pack_v1") + Torpedo logo and
"ТОРПЕДО / МОСКВА" in raised relief on the front of the body, second colour.

The vendor geometry is used as-is (flip-top box with a printed hinge, two
objects: body + lid). Only the artwork is added: it sits on the flat front face
of the body as a separate part (filament 2), touching the face, `relief` mm proud.

    python models/cigarette-case/remix.py
    -> build/cigarette-case/cigarette-case-torpedo.3mf  (open in Bambu Studio)
       build/cigarette-case/{body,ink,lid}.stl, preview.png

Inputs (both gitignored -- third-party files):
  vendor/cigarette_pack_v1.3mf  -- original download from MakerWorld
  logo.svg                      -- FC Torpedo Moscow logo (Wikipedia)

Print: as in the original -- body upright, lid as laid out, no supports.
The relief is on a vertical wall, so the AMS swaps colour on every layer in the
logo/text zone (z ~ 3..60 mm of the body): expect extra purge and time.
"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import trimesh

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "build" / "cigarette-case"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

P = dict(
    vendor=HERE / "vendor" / "cigarette_pack_v1.3mf",
    logo=HERE / "logo.svg",
    logo_fills=None,          # None = every non-white fill of the SVG
    lines=("ТОРПЕДО", "МОСКВА"),
    relief=0.8,               # how far the artwork stands off the face
    bold=0.15,                # stroke growth per side (thin strokes print)
    # artwork box on the front face, body coords (x across, z up), mm
    area_w=50.0,
    z_top=14.0,               # lid skirt covers the face above z ~ 17
    z_bot=-36.0,
    logo_h=31.0,
    text_h=6.0,               # cap height
    gap=3.5,                  # logo <-> text, line <-> line
    # bottom of the body: vendor "3DCREATION" (0.2 mm deep) is filled, ours engraved
    old_sig_box=(-27.5, 27.5, -7.0, 5.0),   # x0, x1, y0, y1 of the area to fill
    old_sig_depth=0.2,
    signature="melazyk",
    sig_w=44.0,
    sig_h=10.0,
    sig_depth=0.4,
    base_color="#111111",
    ink_color="#F2F2F2",
)


# ---- vendor 3mf --------------------------------------------------------------
def _parse_mesh(xml: str) -> trimesh.Trimesh:
    v = np.array(re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', xml), float)
    f = np.array(re.findall(r'<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"', xml), int)
    return trimesh.Trimesh(v, f, process=True)


def load_vendor(path: Path):
    """(body, lid) in their own object frames (centred, body upright)."""
    with zipfile.ZipFile(path) as z:
        body = _parse_mesh(z.read("3D/Objects/object_1.model").decode())
        lid = _parse_mesh(z.read("3D/Objects/object_2.model").decode())
    return body, lid


# ---- artwork -----------------------------------------------------------------
def _text_poly(line: str, h: float):
    import cadquery as cq
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    t = cq.Workplane("XY").text(line, h, 1.0, fontPath=FONT,
                                halign="center", valign="bottom").val()

    def pts(w):
        out = []
        for e in w.Edges():
            n = max(4, int(e.Length() / 0.1))
            out += [e.positionAt(i / n) for i in range(n)]
        return [(q.x, q.y) for q in out]
    return unary_union([Polygon(pts(f.outerWire()), [pts(w) for w in f.innerWires()]).buffer(0)
                        for f in t.Faces() if f.normalAt().z < -0.5])


def artwork(p=P):
    """Ink as shapely geometry in face coords (x across, y = body z)."""
    from shapely import affinity
    from shapely.ops import unary_union

    from lib import svg2d

    pieces = []
    logo = svg2d.load(str(p["logo"]), fills=p["logo_fills"])
    logo = svg2d.fit(logo, p["area_w"], p["logo_h"])
    pieces.append(affinity.translate(logo, 0, p["z_top"] - logo.bounds[3]))
    y = logo.bounds[1] + p["z_top"] - logo.bounds[3] - p["gap"]
    for line in p["lines"]:
        t = _text_poly(line, p["text_h"])
        x0, y0, x1, y1 = t.bounds
        k = min(1.0, p["area_w"] / (x1 - x0))
        t = affinity.scale(t, k, k, origin=(0, 0))
        x0, y0, x1, y1 = t.bounds
        pieces.append(affinity.translate(t, -(x0 + x1) / 2, y - y1))
        y -= (y1 - y0) + p["gap"]
    ink = unary_union(pieces)
    if p["bold"] > 0:
        ink = ink.buffer(p["bold"], join_style="round")
    assert ink.bounds[1] >= p["z_bot"], f"artwork runs below z_bot: {ink.bounds}"
    return ink


def ink_mesh(body: trimesh.Trimesh, p=P) -> trimesh.Trimesh:
    """Artwork extruded outward from the front (-Y) face of the body."""
    from lib import svg2d

    y_face = body.bounds[0, 1]
    wp = svg2d.extrude(artwork(p), p["relief"])
    verts, tris = wp.val().tessellate(0.01, 0.1)
    v = np.array([(q.x, q.y, q.z) for q in verts])
    # face (x, y) + extrusion z  ->  body (x, y_face - z, y); viewed from -Y it reads right
    v = np.c_[v[:, 0], y_face - v[:, 2], v[:, 1]]
    m = trimesh.Trimesh(v, tris, process=True)
    m.fix_normals()
    return m


def resign_bottom(body: trimesh.Trimesh, p=P) -> trimesh.Trimesh:
    """Fill the vendor's engraved signature on the bottom, engrave ours instead."""
    from shapely import affinity

    from lib import svg2d

    zb = body.bounds[0, 2]
    x0, x1, y0, y1 = p["old_sig_box"]
    fill = trimesh.creation.box(
        bounds=[[x0, y0, zb], [x1, y1, zb + p["old_sig_depth"] + 0.3]])
    body = body.union(fill, engine="manifold")
    t = _text_poly(p["signature"], p["sig_h"])
    t = svg2d.fit(t, p["sig_w"], p["sig_h"] * 1.4)
    t = affinity.scale(t, -1, 1, origin=(0, 0))      # reads right when seen from below
    t = affinity.translate(t, 0, (y0 + y1) / 2)
    wp = svg2d.extrude(t, p["sig_depth"] + 0.5)
    verts, tris = wp.val().tessellate(0.01, 0.1)
    cut = trimesh.Trimesh([(q.x, q.y, q.z + zb - 0.5) for q in verts], tris, process=True)
    cut.fix_normals()
    return body.difference(cut, engine="manifold")


def check_face_flat(body: trimesh.Trimesh, ink: trimesh.Trimesh) -> None:
    """Every ink point must sit on the flat front face (no overhang past an edge)."""
    y_face = body.bounds[0, 1]
    xs = np.linspace(*ink.bounds[:, 0], 40)
    zs = np.linspace(*ink.bounds[:, 2], 40)
    X, Z = np.meshgrid(xs, zs)
    o = np.c_[X.ravel(), np.full(X.size, y_face - 5), Z.ravel()]
    loc, ri, _ = body.ray.intersects_location(o, np.tile([0, 1.0, 0], (len(o), 1)),
                                              multiple_hits=False)
    hit = np.full(len(o), np.inf)
    hit[ri] = loc[:, 1]
    bad = np.abs(hit - y_face) > 0.02
    assert not bad.any(), f"{bad.sum()} samples under the artwork are off the flat face"


# ---- output ------------------------------------------------------------------
def write_3mf(objects, path: Path) -> None:
    """objects: [(name, [(part_name, hex, extruder, mesh), ...], (tx, ty, tz)), ...]"""
    res, build, cfg, colors, oid = [], [], [], [], 0
    for name, parts, (tx, ty, tz) in objects:
        comps, cparts = [], []
        for pname, hexc, ext, m in parts:
            oid += 1
            colors.append(f'<base name="{escape(pname)}" displaycolor="{hexc.upper()}FF"/>')
            vs = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in m.vertices)
            ts = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.faces)
            res.append(f'<object id="{oid}" type="model" name="{escape(pname)}" pid="100" '
                       f'pindex="{len(colors) - 1}"><mesh><vertices>{vs}</vertices>'
                       f'<triangles>{ts}</triangles></mesh></object>')
            comps.append(f'<component objectid="{oid}"/>')
            cparts.append(f'  <part id="{oid}" subtype="normal_part">\n'
                          f'   <metadata key="name" value="{escape(pname)}"/>\n'
                          f'   <metadata key="extruder" value="{ext}"/>\n  </part>\n')
        oid += 1
        res.append(f'<object id="{oid}" type="model" name="{escape(name)}"><components>'
                   + "".join(comps) + "</components></object>")
        build.append(f'<item objectid="{oid}" transform="1 0 0 0 1 0 0 0 1 {tx} {ty} {tz}"/>')
        cfg.append(f' <object id="{oid}">\n  <metadata key="name" value="{escape(name)}"/>\n'
                   '  <metadata key="extruder" value="1"/>\n' + "".join(cparts) + " </object>\n")
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
             '<metadata name="Application">BambuStudio-01.10.00.00</metadata>\n'
             f'<resources><basematerials id="100">{"".join(colors)}</basematerials>'
             + "".join(res) + "</resources><build>" + "".join(build) + "</build></model>")
    from lib import multicolor
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", multicolor._CT)
        z.writestr("_rels/.rels", multicolor._RELS)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/model_settings.config",
                   '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n' + "".join(cfg) + "</config>\n")


def preview(body, ink, path: Path) -> None:
    """Front view (from -Y) of body + artwork."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(5, 6.5))
    for m, c in ((body, "#333333"), (ink, "#F2F2F2")):
        tri = m.vertices[m.faces]
        n = m.face_normals
        keep = n[:, 1] < -0.3
        for t in tri[keep]:
            ax.fill(t[:, 0], t[:, 2], color=c, lw=0)
    ax.set_aspect("equal")
    ax.set_facecolor("#9a9a9a")
    ax.set_title("front of body")
    fig.savefig(path, dpi=110, bbox_inches="tight")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    body, lid = load_vendor(P["vendor"])
    ink = ink_mesh(body, P)
    check_face_flat(body, ink)
    assert ink.is_watertight
    body = resign_bottom(body, P)
    assert body.is_watertight
    # lay out like the original plate: body upright, lid flipped (closed end down)
    zb = -body.bounds[0, 2]
    lid_p = lid.copy()
    lid_p.apply_transform(trimesh.transformations.rotation_matrix(np.pi, [1, 0, 0]))
    zl = -lid_p.bounds[0, 2]
    write_3mf([
        ("body", [("body", P["base_color"], 1, body), ("ink", P["ink_color"], 2, ink)],
         (128.0, 150.0, zb)),
        ("lid", [("lid", P["base_color"], 1, lid_p)], (128.0, 105.0, zl)),
    ], OUT / "cigarette-case-torpedo.3mf")
    body.export(OUT / "body.stl")
    ink.export(OUT / "ink.stl")
    lid_p.export(OUT / "lid.stl")
    preview(body, ink, OUT / "preview.png")
    b = ink.bounds
    print(f"ink: x {b[0,0]:.1f}..{b[1,0]:.1f}  z {b[0,2]:.1f}..{b[1,2]:.1f}  "
          f"relief {b[1,1]-b[0,1]:.2f} mm, watertight {ink.is_watertight}")
    print(f"wrote {OUT / 'cigarette-case-torpedo.3mf'}")


if __name__ == "__main__":
    main()
