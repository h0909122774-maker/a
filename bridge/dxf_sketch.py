"""Read and write DXF files for the SketchConcept bridge, so it can run without AutoCAD.

  read_dxf(path)                -> {"prims": [...], "constraints": [...]}
      Same L0 sketch graph that ACEXPORT (autodim.lsp) writes: the primitives are taken from
      LINE, LWPOLYLINE/POLYLINE (split into line and arc segments), ARC, CIRCLE and POINT in
      model space, and the constraints are inferred from the geometry with the same rules as
      ac:infer.

  write_concepts_dxf(src, dst, prims, assignment)
      Copies the drawing and draws every primitive the model assigned to a concept again on a
      layer SC_CONCEPT_<library id>_<instance>, coloured per instance like ACIMPORT does.

Needs ezdxf (pip install ezdxf). Only the standard library otherwise.
"""
import math

ENTITY_TYPES = ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "POINT")


# ---------------------------------------------------------------- vectors

def _sub(a, b): return (a[0] - b[0], a[1] - b[1])
def _dot(u, v): return u[0] * v[0] + u[1] * v[1]
def _cross(u, v): return u[0] * v[1] - u[1] * v[0]
def _norm(v): return math.hypot(v[0], v[1])


def _unit(v):
    n = _norm(v)
    return (v[0] / n, v[1] / n) if n > 0 else v


def _xy(p): return (float(p[0]), float(p[1]))


# ---------------------------------------------------------------- DXF -> primitives

def _arc_prim(e):
    """ARC entity -> ("Arc", [centre, r, start, end, mid]) in WCS."""
    ocs = e.ocs()
    c, r = e.dxf.center, float(e.dxf.radius)
    sa, ea = math.radians(e.dxf.start_angle), math.radians(e.dxf.end_angle)
    span = (ea - sa) % (2 * math.pi) or 2 * math.pi
    ma = sa + span / 2

    def at(a):
        return _xy(ocs.to_wcs((c[0] + r * math.cos(a), c[1] + r * math.sin(a), c[2])))
    return [_xy(ocs.to_wcs(c)), r, at(sa), at(ea), at(ma)]


def _extract(e, out):
    t = e.dxftype()
    if t == "LINE":
        out.append(("Line", [_xy(e.dxf.start), _xy(e.dxf.end)]))
    elif t in ("LWPOLYLINE", "POLYLINE"):
        if t == "POLYLINE" and not e.is_2d_polyline:
            return  # 3D polylines and meshes are not sketch geometry
        for v in e.virtual_entities():  # LINE / ARC segments, bulges resolved, in vertex order
            _extract(v, out)
    elif t == "ARC":
        out.append(("Arc", _arc_prim(e)))
    elif t == "CIRCLE":
        out.append(("Circle", [_xy(e.ocs().to_wcs(e.dxf.center)), float(e.dxf.radius)]))
    elif t == "POINT":
        out.append(("Point", [_xy(e.dxf.location)]))


def _bbox_diag(raw):
    xs, ys = [], []
    for t, g in raw:
        if t == "Line":
            pts = g
        elif t == "Circle":
            pts = [(g[0][0] - g[1], g[0][1] - g[1]), (g[0][0] + g[1], g[0][1] + g[1])]
        elif t == "Arc":
            pts = g[2:]
        else:
            pts = g
        xs += [p[0] for p in pts]
        ys += [p[1] for p in pts]
    if not xs:
        return 0.0
    return math.hypot(max(xs) - min(xs), max(ys) - min(ys))


def prims_from_entities(entities):
    """Entities (in drawing order) -> (prims, tol). Zero-length segments are dropped, as in ac:addline."""
    raw = []
    for e in entities:
        if e.dxftype() in ENTITY_TYPES:
            _extract(e, raw)
    tol = 1e-7 * max(1.0, _bbox_diag(raw))  # same scale-relative tolerance as ac:build
    prims = []
    for t, g in raw:
        if t == "Line" and _norm(_sub(g[1], g[0])) <= tol:
            continue
        if t == "Arc" and _norm(_sub(g[3], g[2])) <= tol:
            continue  # degenerate bulge segment
        prims.append({"type": t, "g": [list(x) if isinstance(x, tuple) else x for x in g]})
    return prims, tol


# ---------------------------------------------------------------- constraints (port of ac:infer)

def _ends(p):
    t, g = p["type"], p["g"]
    if t == "Line":
        return g
    if t == "Arc":
        return [g[2], g[3]]
    if t == "Point":
        return g
    return []


def infer_constraints(prims, tol):
    """Same rules as ac:infer in autodim.lsp; returns [[type, i], [type, i, j], ...] with i < j."""
    n = len(prims)
    ty = [p["type"] for p in prims]
    g = [p["g"] for p in prims]
    ends = [_ends(p) for p in prims]
    d = [_unit(_sub(x[1], x[0])) if t == "Line" else None for t, x in zip(ty, g)]
    ln = [_norm(_sub(x[1], x[0])) if t == "Line" else None for t, x in zip(ty, g)]

    def peq(p, q): return _norm(_sub(p, q)) < tol
    def eq(a, b): return abs(a - b) < tol

    def shared(i, j):
        for p in ends[i]:
            for q in ends[j]:
                if peq(p, q):
                    return p
        return None

    def par(i, j): return abs(_cross(d[i], d[j])) < 1e-6
    def tan_la(l, a, q): return abs(_dot(d[l], _sub(q, g[a][0]))) < 10 * tol

    def tan_aa(a, b, q):
        c1, c2 = g[a][0], g[b][0]
        dist = _norm(_sub(c2, c1))
        return dist > tol and abs(_cross(_sub(q, c1), _unit(_sub(c2, c1)))) < 10 * tol

    out = []
    comp = list(range(n))
    shr = {}
    # pass 1: single-primitive constraints, coincident ends, connected components
    for i in range(n):
        if ty[i] == "Line":
            if abs(d[i][1]) < 1e-6:
                out.append(["Horizontal", i])
            if abs(d[i][0]) < 1e-6:
                out.append(["Vertical", i])
        for j in range(i + 1, n):
            q = shared(i, j)
            shr[i, j] = q
            if q is not None:
                out.append(["Coincident", i, j])
                if comp[i] != comp[j]:
                    old = comp[j]
                    comp = [comp[i] if c == old else c for c in comp]
    # pass 2: pairwise constraints (Parallel / Equal of lines and arcs only inside a component)
    for i in range(n):
        for j in range(i + 1, n):
            ti, tj, q, same = ty[i], ty[j], shr[i, j], comp[i] == comp[j]
            if ti == "Line" and tj == "Line":
                if same and par(i, j):
                    out.append(["Parallel", i, j])
                if q is not None and abs(_dot(d[i], d[j])) < 1e-6:
                    out.append(["Perpendicular", i, j])
                if same and (q is not None or par(i, j)) and eq(ln[i], ln[j]):
                    out.append(["Equal", i, j])
            elif q is not None and ti == "Line" and tj == "Arc":
                if tan_la(i, j, q):
                    out.append(["Tangent", i, j])
            elif q is not None and ti == "Arc" and tj == "Line":
                if tan_la(j, i, q):
                    out.append(["Tangent", i, j])
            elif q is not None and ti == "Arc" and tj == "Arc":
                if tan_aa(i, j, q):
                    out.append(["Tangent", i, j])
            if ti in ("Arc", "Circle") and tj in ("Arc", "Circle"):
                if (same or ti == tj == "Circle") and eq(g[i][1], g[j][1]):
                    out.append(["Equal", i, j])
                if peq(g[i][0], g[j][0]):
                    out.append(["Concentric", i, j])
    return out


def read_dxf(path):
    """DXF file -> {"prims", "constraints"}, the same structure ACEXPORT writes."""
    import ezdxf
    doc = ezdxf.readfile(path)
    prims, tol = prims_from_entities(doc.modelspace())
    return {"prims": prims, "constraints": infer_constraints(prims, tol)}


# ---------------------------------------------------------------- results -> DXF

def write_concepts_dxf(src, dst, prims, assignment):
    """assignment: [(prim_id, instance_key, library_id), ...] as in the _concepts.lsp file.

    The source drawing is kept as it is; the assigned primitives are drawn on top of it on one
    layer per concept instance (SC_CONCEPT_<library>_<instance>), colours 1..6 in turn."""
    import ezdxf
    doc = ezdxf.readfile(src) if src else ezdxf.new()
    msp = doc.modelspace()
    order = []
    for _, inst, lib in assignment:
        if (inst, lib) not in order:
            order.append((inst, lib))
    for k, (inst, lib) in enumerate(order):
        name = "SC_CONCEPT_%d_%d" % (lib, inst)
        if name not in doc.layers:
            doc.layers.add(name, color=1 + k % 6)
    for pid, inst, lib in assignment:
        p = prims[pid]
        a = {"layer": "SC_CONCEPT_%d_%d" % (lib, inst)}
        t, g = p["type"], p["g"]
        if t == "Line":
            msp.add_line(g[0], g[1], dxfattribs=a)
        elif t == "Circle":
            msp.add_circle(g[0], g[1], dxfattribs=a)
        elif t == "Arc":
            c, r, p1, p2, m = g
            a1 = math.degrees(math.atan2(p1[1] - c[1], p1[0] - c[0]))
            a2 = math.degrees(math.atan2(p2[1] - c[1], p2[0] - c[0]))
            am = math.degrees(math.atan2(m[1] - c[1], m[0] - c[0]))
            if (am - a1) % 360 > (a2 - a1) % 360:  # mid is not on the CCW a1 -> a2 side
                a1, a2 = a2, a1
            msp.add_arc(c, r, a1, a2, dxfattribs=a)
        else:
            msp.add_point(g[0], dxfattribs=a)
    doc.saveas(dst)
    return len(order)
