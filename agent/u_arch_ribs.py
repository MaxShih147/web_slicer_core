r"""Ribs instead of a hex grid for U-arch dental models with a base.

A U-arch model's base is a horseshoe 7-16 mm wide. Hollowed with the default
3 mm wall it leaves a band only a few millimetres wide: far too narrow for the
hex cells (10 mm across), so the ortho pipeline used to skip such models and
return them unhollowed. This module fills that band with straight ribs
instead, seen from above:

    outer wall  ────────____────────____────────
                    \  /    \      /    \
                     \/      \    /      \
    inner wall  ─────────────\__/────────\__────

Each rib crosses the band at 60 degrees to the band's direction, leaning
forward; consecutive ribs lean opposite ways. Between where one rib ends on a
wall and the next one starts, the wall itself is left as a gap as long as the
rib (at most one hex side): the ribs are edges 1 and 3 of a hexagon and the
wall stands in for edge 2, so the cells are half hexagons.

Drainage follows the hex path: the cavity is open at the bottom (the hollow's
floor is pushed below the bed), every rib gets a drain hole lying at the bed
through it, and a few holes go through the shell into the cavity at the bed.

Everything here is pure geometry; ortho_pipeline decides when to use it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np
import trimesh

RIB_ANGLE_DEG = 60.0
RASTER_MM = 0.2            # resolution of the band's centreline search
SMOOTH_MM = 3.0            # centreline smoothing window
TANGENT_MM = 2.5           # half window for the centreline direction
MIN_RIB_MM = 1.5           # shorter rib pieces are dropped
MAX_WALL_BEND_DEG = 20.0   # a rib does not start where the wall turns more than this
MIN_POCKET_MM2 = 3.0       # footprint pieces smaller than this are ignored
SIDE_DRAIN_MAX = 12        # as generate_side_wall_drains
SIDE_DRAIN_MIN_SPACING = 6.0

Point2 = np.ndarray
Segment = Tuple[Point2, Point2]


@dataclass
class RibLayout:
    """Ribs for one pocket of the hollow's footprint."""
    ribs: List[Segment] = field(default_factory=list)
    # one entry per cell between consecutive ribs: (centre, direction to its long wall)
    cells: List[Tuple[Point2, Point2]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Footprint and centreline
# ---------------------------------------------------------------------------

def _planar_polygons(mesh: trimesh.Trimesh, z: float):
    """Polygons (with holes) of the section at height z, in world XY."""
    sec = mesh.section(plane_origin=[0.0, 0.0, z], plane_normal=[0.0, 0.0, 1.0])
    if sec is None:
        return []
    to_planar = getattr(sec, "to_2D", None) or sec.to_planar
    path2d, _ = to_planar(to_2D=np.eye(4))
    return list(path2d.polygons_full)


def cavity_footprint(cavity: trimesh.Trimesh, z_from: float, z_to: float, step: float = 0.5):
    """Union of the cavity's sections from z_from to z_to: what the ribs must span."""
    from shapely.ops import unary_union

    parts = []
    for z in np.arange(z_from, z_to, step):
        parts += [p.buffer(0) for p in _planar_polygons(cavity, float(z))]
    if not parts:
        return []
    merged = unary_union(parts)
    return [g for g in getattr(merged, "geoms", [merged]) if g.area >= MIN_POCKET_MM2]


def _centreline(poly):
    """Tip-to-tip path through the middle of a pocket, and its distance field.

    The pocket is rasterised; the two tips are the ends of its longest
    geodesic, and the path between them is the cheapest one when stepping
    near a wall costs more (cost ~ 1 / distance-to-wall^2), which keeps it in
    the middle of the band rather than hugging the inside of a bend.
    """
    from PIL import Image, ImageDraw
    from scipy import ndimage
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    from shapely.geometry import LineString

    x0, y0, x1, y1 = poly.bounds
    x0 -= 1.0
    y0 -= 1.0
    w = int((x1 - x0 + 2.0) / RASTER_MM) + 1
    h = int((y1 - y0 + 2.0) / RASTER_MM) + 1
    img = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(img)
    draw.polygon([((x - x0) / RASTER_MM, (y - y0) / RASTER_MM) for x, y in poly.exterior.coords], fill=1)
    for ring in poly.interiors:
        draw.polygon([((x - x0) / RASTER_MM, (y - y0) / RASTER_MM) for x, y in ring.coords], fill=0)
    mask = np.array(img, dtype=bool)
    edt = ndimage.distance_transform_edt(mask) * RASTER_MM
    ys, xs = np.nonzero(mask)
    if len(ys) < 4:
        return None, edt, (x0, y0)
    index = -np.ones(mask.shape, dtype=np.int64)
    index[ys, xs] = np.arange(len(ys))

    rows, cols, cost, hops = [], [], [], []
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        y2, x2 = ys + dy, xs + dx
        ok = (y2 < h) & (x2 >= 0) & (x2 < w)
        ok[ok] &= mask[y2[ok], x2[ok]]
        a = index[ys[ok], xs[ok]]
        b = index[y2[ok], x2[ok]]
        step = math.hypot(dy, dx) * RASTER_MM
        clearance = np.minimum(edt[ys[ok], xs[ok]], edt[y2[ok], x2[ok]])
        c = step / (clearance + 0.05) ** 2
        rows += [a, b]
        cols += [b, a]
        cost += [c, c]
        hops += [np.full(len(a), step), np.full(len(a), step)]
    n = len(ys)
    rows = np.concatenate(rows)
    cols = np.concatenate(cols)
    weighted = coo_matrix((np.concatenate(cost), (rows, cols)), shape=(n, n)).tocsr()
    plain = coo_matrix((np.concatenate(hops), (rows, cols)), shape=(n, n)).tocsr()

    def farthest(src):
        d = dijkstra(plain, indices=src)
        d[~np.isfinite(d)] = -1.0
        return int(np.argmax(d))

    tip_a = farthest(int(np.argmax(edt[ys, xs])))
    tip_b = farthest(tip_a)
    _, pred = dijkstra(weighted, indices=tip_a, return_predecessors=True)
    path = [tip_b]
    while path[-1] != tip_a and pred[path[-1]] >= 0:
        path.append(int(pred[path[-1]]))
    pts = np.c_[xs[path] * RASTER_MM + x0, ys[path] * RASTER_MM + y0]
    k = max(3, int(SMOOTH_MM / RASTER_MM))
    if len(pts) > 2 * k:
        kernel = np.ones(k) / k
        pts = np.c_[np.convolve(pts[:, 0], kernel, "valid"), np.convolve(pts[:, 1], kernel, "valid")]
    if len(pts) < 2:
        return None, edt, (x0, y0)
    return LineString(pts), edt, (x0, y0)


def _width_at(edt, origin, p) -> float:
    i = int(round((p[1] - origin[1]) / RASTER_MM))
    j = int(round((p[0] - origin[0]) / RASTER_MM))
    i = min(max(i, 0), edt.shape[0] - 1)
    j = min(max(j, 0), edt.shape[1] - 1)
    return 2.0 * float(edt[i, j])


def _crossing(poly, p, d, backwards: bool):
    """Where the line through p along d leaves the pocket, ahead of p (or behind it)."""
    from shapely.geometry import LineString

    sgn = -1.0 if backwards else 1.0
    ray = LineString([p + sgn * d * 0.02, p + sgn * d * 100.0])
    hits = ray.intersection(poly.boundary)
    pts = [np.asarray(c) for g in getattr(hits, "geoms", [hits]) if not g.is_empty for c in g.coords]
    if not pts:
        return None
    return min(pts, key=lambda q: np.linalg.norm(q - p))


def _wall_tangent(poly, q):
    """Unit tangent of the pocket's boundary near q, over +/- TANGENT_MM."""
    from shapely.geometry import Point

    rings = [poly.exterior, *poly.interiors]
    ring = min(rings, key=lambda r: r.distance(Point(q)))
    s = ring.project(Point(q))
    length = ring.length
    a = np.asarray(ring.interpolate((s - TANGENT_MM) % length).coords[0])
    m = np.asarray(ring.interpolate(s % length).coords[0])
    b = np.asarray(ring.interpolate((s + TANGENT_MM) % length).coords[0])
    before, after = m - a, b - m
    nb, na = np.linalg.norm(before), np.linalg.norm(after)
    if nb < 1e-9 or na < 1e-9:
        return None
    # A wall that bends this much here is a tip or a corner, not a side of the band.
    if np.dot(before, after) / (nb * na) < math.cos(math.radians(MAX_WALL_BEND_DEG)):
        return None
    t = b - a
    return t / np.linalg.norm(t)


def _ring_normal(ring, q):
    """Unit normal of a ring near q, from the chord over +/- TANGENT_MM."""
    from shapely.geometry import Point

    s = ring.project(Point(q))
    a = np.asarray(ring.interpolate((s - TANGENT_MM) % ring.length).coords[0])
    b = np.asarray(ring.interpolate((s + TANGENT_MM) % ring.length).coords[0])
    t = b - a
    n = np.linalg.norm(t)
    if n < 1e-9:
        return None
    return np.array([-t[1], t[0]]) / n


def _frame(line, s):
    """Point, unit direction and left normal of the centreline at arclength s."""
    p = np.asarray(line.interpolate(s).coords[0])
    a = np.asarray(line.interpolate(max(s - TANGENT_MM, 0.0)).coords[0])
    b = np.asarray(line.interpolate(min(s + TANGENT_MM, line.length)).coords[0])
    t = b - a
    t = t / (np.linalg.norm(t) + 1e-12)
    return p, t, np.array([-t[1], t[0]])


# ---------------------------------------------------------------------------
# Ribs
# ---------------------------------------------------------------------------

def layout_ribs(poly, gap_max: float, angle_deg: float = RIB_ANGLE_DEG) -> RibLayout:
    """Ribs across one pocket, alternating +/-angle, built by walking the walls.

    Start in the middle of the band. A rib leaves its wall at `angle` to that
    wall's tangent, leaning forward, and runs to the other wall. The next rib
    starts on that other wall, g further on along it, with g = min(the rib's
    length, gap_max): the ribs are hexagon edges 1 and 3 and the wall is edge 2.
    The same walk is done backwards from the first rib, so the pattern covers
    the band from tip to tip. It stops at a tip: where the wall turns, where a
    rib would run along the band, or where it would cross another rib.
    """
    from shapely.geometry import LineString, Point

    layout = RibLayout()
    line, edt, origin = _centreline(poly)
    if line is None or line.length < 2.0:
        return layout
    ang = math.radians(angle_deg)
    ring = poly.exterior
    perimeter = ring.length

    def forward_at(q, direction):
        _, t, _ = _frame(line, line.project(Point(q)))
        return t * direction

    def rib_from(start, direction):
        """The rib leaving `start`, leaning `direction` (+1 forward, -1 back)."""
        t_wall = _wall_tangent(poly, start)
        if t_wall is None:
            return None
        fwd = forward_at(start, direction)
        if np.dot(t_wall, fwd) < 0:
            t_wall = -t_wall
        n_wall = np.array([-t_wall[1], t_wall[0]])
        if not poly.contains(Point(start + n_wall * 0.1)):
            n_wall = -n_wall
        d = math.cos(ang) * t_wall + math.sin(ang) * n_wall
        end = _crossing(poly, start, d, backwards=False)
        if end is None:
            return None
        length = float(np.linalg.norm(end - start))
        expected = max(_width_at(edt, origin, (start + end) / 2.0), 0.5) / math.sin(ang)
        if length < MIN_RIB_MM or length > 1.6 * expected:
            return None
        return end

    def side(q):
        """Which wall q is on: the sign of its offset from the centreline."""
        c, _, n = _frame(line, line.project(Point(q)))
        return 1.0 if np.dot(q - c, n) >= 0 else -1.0

    def along_wall(q, distance, direction):
        """The point `distance` further on along the wall from q."""
        s = ring.project(Point(q))
        fwd = forward_at(q, direction)
        ahead = np.asarray(ring.interpolate((s + 0.5) % perimeter).coords[0])
        sgn = 1.0 if np.dot(ahead - q, fwd) >= 0 else -1.0
        return np.asarray(ring.interpolate((s + sgn * distance) % perimeter).coords[0])

    # first rib: from a wall near the middle of the centreline; try a few
    # stations and both walls until one gives a clean rib
    first_start = first_end = None
    for offset in (0.0, 2.0, -2.0, 4.0, -4.0, 6.0, -6.0, 8.0, -8.0):
        p, t, n = _frame(line, min(max(line.length / 2.0 + offset, 0.0), line.length))
        for sign in (1.0, -1.0):
            start = _crossing(poly, p, math.cos(ang) * t + sign * math.sin(ang) * n, backwards=True)
            end = rib_from(start, +1) if start is not None else None
            if end is not None:
                first_start, first_end = start, end
                break
        if first_start is not None:
            break
    if first_start is None:
        return layout

    kept_lines = [LineString([first_start, first_end])]
    ribs = [(first_start, first_end)]

    def walk(start, end, direction, sink):
        progress = line.project(Point((start + end) / 2.0))
        for _ in range(500):
            gap = min(float(np.linalg.norm(end - start)), gap_max)
            # a bump in the wall can spoil one start point: slide on a little
            for extra in np.arange(0.0, gap_max + 0.01, 0.5):
                nxt_start = along_wall(end, gap + extra, direction)
                # sliding round a tip would put it on the wall it came from
                if side(nxt_start) != side(end):
                    nxt_end = None
                    break
                nxt_end = rib_from(nxt_start, direction)
                if nxt_end is not None:
                    break
            if nxt_end is None:
                return
            here = line.project(Point((nxt_start + nxt_end) / 2.0))
            if (here - progress) * direction <= 0:
                return
            rib = LineString([nxt_start, nxt_end])
            if any(rib.distance(other) < 0.5 for other in kept_lines):
                return
            kept_lines.append(rib)
            sink.append((nxt_start, nxt_end))
            start, end, progress = nxt_start, nxt_end, here

    ahead, behind = [], []
    walk(first_start, first_end, +1, ahead)
    # walking backwards the first rib's start is the end to go on from
    walk(first_end, first_start, -1, behind)
    # behind holds ribs built walking backwards; flip them into band order
    ordered = [(e, s) for s, e in reversed(behind)] + ribs + ahead
    layout.ribs = ordered

    # A cell between two ribs: its long side is the wall holding rib i's start
    # and rib i+1's end; a shell drain goes through the middle of that side.
    for (s0, e0), (s1, e1) in zip(ordered, ordered[1:]):
        centre = (s0 + e0 + s1 + e1) / 4.0
        side = (s0 + e1) / 2.0 - centre
        norm = np.linalg.norm(side)
        if norm > 1e-6:
            layout.cells.append((centre, side / norm))
    return layout


def _slab(p, q, thickness, z0, z1, overlap):
    v = q - p
    length = float(np.linalg.norm(v))
    u = v / length
    box = trimesh.creation.box(extents=[length + 2.0 * overlap, thickness, z1 - z0])
    rot = np.eye(4)
    rot[:2, :2] = [[u[0], -u[1]], [u[1], u[0]]]
    box.apply_transform(rot)
    c = (p + q) / 2.0
    box.apply_translation([c[0], c[1], (z0 + z1) / 2.0])
    return box


def _lying_cylinder(centre_xy, axis_xy, z, radius, length):
    """A cylinder lying in the XY plane, as generate_drain_holes builds them."""
    cyl = trimesh.creation.cylinder(radius=radius, height=length, sections=32)
    ry = trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0])
    rz = trimesh.transformations.rotation_matrix(math.atan2(axis_xy[1], axis_xy[0]), [0, 0, 1])
    transform = rz @ ry
    transform[:3, 3] = [centre_xy[0], centre_xy[1], z]
    cyl.apply_transform(transform)
    return cyl


def rib_meshes(ribs: Sequence[Segment], thickness: float, z0: float, z1: float, overlap: float = 1.0):
    """One vertical slab per rib, poking `overlap` into the walls."""
    return [_slab(p, q, thickness, z0, z1, overlap) for p, q in ribs]


def rib_drain_meshes(ribs: Sequence[Segment], thickness: float, radius: float, bottom_z: float):
    """A drain hole through every rib at the bed, like the hex grid's wall drains."""
    out = []
    for p, q in ribs:
        u = (q - p) / np.linalg.norm(q - p)
        normal = np.array([-u[1], u[0]])
        out.append(_lying_cylinder((p + q) / 2.0, normal, bottom_z, radius, thickness * 3.0))
    return out


def side_drain_meshes(outer_shell: trimesh.Trimesh, cells, radius: float, bottom_z: float,
                      max_holes: int = SIDE_DRAIN_MAX, min_spacing: float = SIDE_DRAIN_MIN_SPACING):
    """Holes from the cavity out through the shell at the bed, one per chosen cell.

    Like generate_side_wall_drains (same radius, height, count limit and
    spacing), but placed in the middle of a cell's long wall so a hole never
    lands on a rib. Cells are taken evenly along the band.
    """
    from shapely.geometry import LineString

    shell = None
    for lift in (1.0, 0.5, 2.0):
        polys = _planar_polygons(outer_shell, bottom_z + lift)
        if polys:
            shell = max(polys, key=lambda g: g.area)
            break
    if shell is None or not cells:
        return []
    count = min(max_holes, len(cells))
    picks = sorted({int(round(i)) for i in np.linspace(0, len(cells) - 1, count)})
    placed, out = [], []
    for i in picks:
        centre, direction = cells[i]
        ray = LineString([centre, centre + direction * 60.0])
        hit = ray.intersection(shell.exterior)
        pts = [np.asarray(c) for g in getattr(hit, "geoms", [hit]) if not g.is_empty for c in g.coords]
        if not pts:
            continue
        exit_pt = min(pts, key=lambda q: np.linalg.norm(q - centre))
        # Drill square to the shell where the hole comes out, not along the
        # cell's own direction, which leans whenever the cell is lopsided.
        axis = _ring_normal(shell.exterior, exit_pt)
        if axis is None:
            axis = direction
        elif np.dot(axis, direction) < 0:
            axis = -axis
        depth = float(np.dot(exit_pt - centre, axis))
        if depth <= 0:
            continue
        mid = exit_pt - axis * (depth / 2.0)
        if any(np.linalg.norm(mid - m) < min_spacing for m in placed):
            continue
        out.append(_lying_cylinder(mid, axis, bottom_z, radius, depth + 0.7))
        placed.append(mid)
    return out


# ---------------------------------------------------------------------------
# Whole cut
# ---------------------------------------------------------------------------

@dataclass
class RibCut:
    cut: Optional[trimesh.Trimesh]   # subtract from the model; None when nothing fits
    ribs: int = 0
    pockets: int = 0
    side_drains: int = 0


def _to_manifold(mesh):
    import manifold3d

    return manifold3d.Manifold(manifold3d.Mesh(
        vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
        tri_verts=np.asarray(mesh.faces, dtype=np.int32),
    ))


def _union(meshes):
    import manifold3d

    return manifold3d.Manifold.batch_boolean([_to_manifold(m) for m in meshes], manifold3d.OpType.Add)


def _to_trimesh(man):
    gl = man.to_mesh()
    return trimesh.Trimesh(vertices=gl.vert_properties[:, :3], faces=gl.tri_verts, process=True)


def build_rib_cut(
    input_mesh: trimesh.Trimesh,
    cavity: trimesh.Trimesh,
    floor_z: float,
    *,
    rib_thickness: float,
    gap_max: float,
    drain_radius: float,
) -> RibCut:
    """What to subtract from the model: the cavity minus the ribs, plus drains.

    cavity: the hollow interior as a solid (outward normals), already aligned
    to the model and with its floor pushed below the bed. floor_z: where the
    hollow's floor was before that, i.e. the height the ribs' layout is taken
    from upwards.
    """
    import manifold3d

    bottom_z = float(input_mesh.bounds[0][2])
    z_top = float(cavity.bounds[1][2])
    pockets = cavity_footprint(cavity, floor_z + 0.3, z_top - 0.2)
    layouts = [layout_ribs(p, gap_max) for p in pockets]
    ribs = [r for lay in layouts for r in lay.ribs]
    cells = [c for lay in layouts for c in lay.cells]
    if not ribs:
        return RibCut(cut=None, pockets=len(pockets))

    cav = _to_manifold(cavity)
    slabs = _union(rib_meshes(ribs, rib_thickness, float(cavity.bounds[0][2]) - 1.0, z_top + 1.0))
    notches = _union(rib_drain_meshes(ribs, rib_thickness, drain_radius, bottom_z))
    cut = (cav - slabs) + (notches ^ cav)
    sides = side_drain_meshes(input_mesh, cells, drain_radius, bottom_z)
    if sides:
        cut = cut + _union(sides)
    if cut.is_empty():
        return RibCut(cut=None, ribs=len(ribs), pockets=len(pockets))
    if cut.status() != manifold3d.Error.NoError:
        raise RuntimeError(f"rib cut is not a valid solid: {cut.status()}")
    return RibCut(cut=_to_trimesh(cut), ribs=len(ribs), pockets=len(pockets), side_drains=len(sides))
