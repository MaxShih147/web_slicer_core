"""
Detect a dental model base that has no chamfer, and chamfer it.

openspec (frontend repo): auto-process-base-chamfer. The ortho pipeline calls
this before hollowing when the request carries ``chamfer_base``. The chamfer
matches the base panel's (``boundary_detection.generate_base(chamfer=True)``):
0.9 mm high at 45 degrees, the bottom edge pulled 0.9 mm inward.

Every rule here is cautious: when the shape is not clearly a flat base with a
straight wall, the model is left alone.
"""

import numpy as np
import trimesh

CHAMFER_HEIGHT = 0.9  # mm, same as the base panel
# A face belongs to the flat bottom when it faces down within this angle...
BOTTOM_MAX_TILT_DEG = 5.0
# ...and all its vertices lie within this height of the lowest point (mm).
BOTTOM_Z_TOL = 0.05
# The flat bottom must cover at least this share of the model's cross-section
# WALL_CHECK_HEIGHT above it: a small flat spot under a wider body is no base.
BOTTOM_MIN_SECTION_SHARE = 0.30
# A side face next to the bottom's outline reads as a chamfer when its normal
# points down this much (a 45 degree chamfer gives -0.707)...
CHAMFER_NORMAL_MAX_Z = -0.4
# ...and the base counts as chamfered when such faces line this share of the
# outline, by length.
CHAMFERED_MIN_RIM_SHARE = 0.5
# Up to this height above the floor (mm) the model must be a steep wall...
WALL_CHECK_HEIGHT = 1.0
# ...meaning faces whose normal is this close to horizontal (|z| < 0.5 allows
# walls drafted up to 30 degrees)...
WALL_MAX_NORMAL_Z = 0.5
# ...covering at least this share of that band, by the area inside it.
WALL_MIN_SHARE = 0.9
# Ceilings of marks cut into the underside (text, a number) face straight down
# like the floor does; more than this area of them (mm^2) means there are marks.
RECESS_MIN_AREA = 0.5
# A hollow wall loses CHAMFER_HEIGHT at the bed, where the cavity runs straight
# down through the floor. It must keep at least this much there (mm): the
# thinnest wall the page lets a user pick.
MIN_RIM_AT_BED = 0.5
# From this closing distance (mm, the default) the engine leaves the wall about
# 0.9 mm thicker than asked, which makes up for the chamfer. Measured on 0.5 to
# 3 mm walls; below it a 0.5 mm wall is cut through.
SAFE_CLOSING_DISTANCE = 2.0


def _bottom_faces(mesh, z0):
    """Mask of the faces forming the flat bottom at z0."""
    cos_tilt = np.cos(np.radians(BOTTOM_MAX_TILT_DEG))
    facing_down = mesh.face_normals[:, 2] <= -cos_tilt
    return facing_down & _on_floor(mesh, z0)


def _on_floor(mesh, z0):
    """Mask of the faces that lie within the floor's height, whatever way they face."""
    return (mesh.vertices[mesh.faces][:, :, 2] <= z0 + BOTTOM_Z_TOL).all(axis=1)


def wall_can_take_chamfer(wall_thickness: float, closing_distance: float) -> bool:
    """Whether a base hollowed with these settings keeps a rim at the bed once
    it is chamfered."""
    return (
        closing_distance >= SAFE_CLOSING_DISTANCE
        or wall_thickness >= CHAMFER_HEIGHT + MIN_RIM_AT_BED
    )


def detect_base_chamfer(mesh: trimesh.Trimesh) -> dict:
    """Say whether ``mesh`` has a flat base that should get a chamfer.

    Returns ``{"status": s}`` where ``s`` is one of ``apply``,
    ``already_chamfered``, ``no_base``, ``base_too_thin``, ``marked_base``
    (something shallow is cut into the underside, which a new floor would
    fill), ``not_watertight`` (an open edge near the floor; holes higher up
    are fine).
    """
    z0 = float(mesh.vertices[:, 2].min())
    if _open_edges_below(mesh, z0 + WALL_CHECK_HEIGHT):
        return {"status": "not_watertight"}

    bottom = _bottom_faces(mesh, z0)
    bottom_area = float(mesh.area_faces[bottom].sum())
    above = _section_area(mesh, z0 + WALL_CHECK_HEIGHT)
    if above <= 0.0 or bottom_area < BOTTOM_MIN_SECTION_SHARE * above:
        return {"status": "no_base"}

    if _rim_slope_share(mesh, z0) >= CHAMFERED_MIN_RIM_SHARE:
        return {"status": "already_chamfered"}
    if _wall_share(mesh, bottom, z0) < WALL_MIN_SHARE:
        return {"status": "base_too_thin"}
    if _recess_area(mesh, bottom, z0) > RECESS_MIN_AREA:
        return {"status": "marked_base"}
    return {"status": "apply"}


def _wall_share(mesh, bottom, z0):
    """Share, by area, of the surface just above the bottom that is steep wall.

    Looks from the floor up to WALL_CHECK_HEIGHT, a little above the chamfer
    cut, so the cut never lands on gum or tooth surface. Only the part of a
    face inside that band counts: a wall's triangles often run its full
    height, and would outvote a low spot next to them.
    """
    area = np.where(bottom, 0.0, mesh.area_faces) * _share_below(mesh, z0 + WALL_CHECK_HEIGHT)
    total = float(area.sum())
    if total <= 0.0:
        return 0.0
    steep = np.abs(mesh.face_normals[:, 2]) < WALL_MAX_NORMAL_Z
    return float(area[steep].sum()) / total


def _share_below(mesh, z):
    """For each face, the share of its area that lies below height ``z``."""
    low, mid, high = np.sort(mesh.vertices[mesh.faces][:, :, 2], axis=1).T
    # The cut-off tip is similar to the part of the face on its side of `mid`,
    # so its area goes with the square of its height.
    with np.errstate(divide="ignore", invalid="ignore"):
        tip = (z - low) ** 2 / ((high - low) * (mid - low))
        rest = 1.0 - (high - z) ** 2 / ((high - low) * (high - mid))
    return np.select([z >= high, z <= low, z < mid], [1.0, 0.0, tip], default=rest)


def _recess_area(mesh, bottom, z0):
    """Area of the downward-facing level faces a little above the floor: the
    ceilings of whatever is cut into the underside no deeper than the part of
    the model the chamfer rebuilds."""
    cos_tilt = np.cos(np.radians(BOTTOM_MAX_TILT_DEG))
    face_z = mesh.vertices[mesh.faces][:, :, 2]
    ceiling = (
        ~bottom
        & (mesh.face_normals[:, 2] <= -cos_tilt)
        & (face_z.min(axis=1) > z0 + BOTTOM_Z_TOL)
        & (face_z.max(axis=1) <= z0 + CHAMFER_HEIGHT)
    )
    return float(mesh.area_faces[ceiling].sum())


def _rim_slope_share(mesh, z0):
    """Share of the floor's outline, by length, whose neighbouring side face
    slopes down and outward the way a chamfer does.

    The floor here is every face within its height, also a tilted one: exports
    leave hair-thin tilted triangles along the edge, which are no chamfer.
    """
    pairs = mesh.face_adjacency
    in_bottom = _on_floor(mesh, z0)[pairs]
    rim = in_bottom[:, 0] != in_bottom[:, 1]
    if not rim.any():
        return 0.0
    side = np.where(in_bottom[rim, 0], pairs[rim, 1], pairs[rim, 0])
    edges = mesh.face_adjacency_edges[rim]
    lengths = np.linalg.norm(mesh.vertices[edges[:, 0]] - mesh.vertices[edges[:, 1]], axis=1)
    sloped = mesh.face_normals[side, 2] < CHAMFER_NORMAL_MAX_Z
    total = float(lengths.sum())
    return float(lengths[sloped].sum()) / total if total > 0 else 0.0


def _open_edges(mesh):
    """Edges used by only one face, as vertex index pairs."""
    return mesh.edges_sorted[trimesh.grouping.group_rows(mesh.edges_sorted, require_count=1)]


def _open_edges_below(mesh, z):
    """Whether any open edge reaches below height ``z``. Holes higher up (scans
    often have a few) do not matter: the chamfer never touches them."""
    edges = _open_edges(mesh)
    return len(edges) > 0 and float(mesh.vertices[edges][:, :, 2].min()) < z


def _shared_by_three_below(mesh, z):
    """Whether any edge below height ``z`` is used by more than two faces."""
    edges, counts = np.unique(mesh.edges_sorted, axis=0, return_counts=True)
    crowded = edges[counts > 2]
    return len(crowded) > 0 and float(mesh.vertices[crowded][:, :, 2].min()) < z


def _section_area(mesh, z):
    """Area of the model's horizontal cross-section at height ``z`` (mm^2).

    Adds up the closed outlines without merging them into polygons with
    holes: shapely's union fails on the self-touching outlines real scans
    give. A hole then counts as area instead of taking it away, which only
    makes the floor-share rule stricter.
    """
    section = mesh.section(plane_origin=[0.0, 0.0, z], plane_normal=[0.0, 0.0, 1.0])
    if section is None:
        return 0.0
    path, _ = section.to_2D()
    total = 0.0
    for points in path.discrete:
        if len(points) >= 3 and np.allclose(points[0], points[-1]):
            x, y = points[:, 0], points[:, 1]
            total += abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2.0
    return total


# ---------- Chamfer ----------

LOOP_Z_TOL = 1e-5  # mm: a cut loop's vertices all lie on the cut plane
# A self-crossing cut outline is untangled when that changes its area by no
# more than this share; more than that is not a small fold.
FOLD_MAX_AREA_CHANGE = 0.005
# A cut point may move this far at most on its way to the floor (mm). A
# straight edge moves CHAMFER_HEIGHT and a corner more, twice that at 60
# degrees; beyond it the part it stands on is too narrow to be inset.
MAX_INSET_MOVE = 2.0 * CHAMFER_HEIGHT + 0.01


def chamfer_existing_base(mesh: trimesh.Trimesh) -> "trimesh.Trimesh | None":
    """Bevel the bottom edge of a closed model standing on a flat base.

    Cuts the model CHAMFER_HEIGHT above its lowest point, keeps everything
    above, and closes it with a 45 degree band down to a floor pulled
    CHAMFER_HEIGHT inward (holes in the floor grow by the same amount).
    Each cut vertex drops to its nearest point on the inset outline, as the
    base panel's chamfer does.

    Returns the new mesh, or ``None`` when the chamfer cannot be built safely
    (the inset changes the outline's shape, a hole is as narrow as an engraved
    stroke, or the result is not closed); the caller then keeps the original.
    """
    import manifold3d

    z0 = float(mesh.vertices[:, 2].min())
    zc = z0 + CHAMFER_HEIGHT

    upper = trimesh.intersections.slice_mesh_plane(
        mesh, plane_normal=[0.0, 0.0, 1.0], plane_origin=[0.0, 0.0, zc], cap=False
    )
    upper.merge_vertices()
    loops, follow = _cut_loops(upper, zc)
    if not loops:
        return None

    groups = _group_outlines(upper.vertices, loops)
    if groups is None:
        return None

    vertices = [upper.vertices]
    faces = [upper.faces]
    next_index = len(upper.vertices)
    for outer, holes in groups:
        rings = _inset_rings(upper.vertices, outer, holes)
        if rings is None:
            return None
        # The new faces take their winding from the cut edge, which the upper
        # part already winds one way: a face across it must run it the other
        # way. A loop listed in the cut's own direction keeps _band's winding.
        along = {follow[loop[0]] == loop[1] for loop in [outer] + holes}
        if len(along) != 1:  # outer and holes disagree: the model is wound oddly
            return None
        along = along.pop()
        floor_points = []
        floor_offset = next_index
        for loop, ring in zip([outer] + holes, rings):
            dropped = _drop_onto(ring, upper.vertices[loop, :2])
            moved = np.linalg.norm(dropped - upper.vertices[loop, :2], axis=1)
            if moved.max() > MAX_INSET_MOVE:  # a narrow tab would lose its footing
                return None
            floor = np.column_stack([dropped, np.full(len(loop), z0)])
            below = np.arange(next_index, next_index + len(loop))
            vertices.append(floor)
            band = _band(np.asarray(loop), below)
            faces.append(band if along else band[:, ::-1])
            floor_points.append(dropped)
            next_index += len(loop)
        # manifold3d rather than earcut: the floor has runs of collinear points
        # (cut vertices dropped onto one straight inset edge), around which
        # earcut can leave triangles out once there is a hole. manifold3d keeps
        # every input edge, so the floor meets the band without gaps.
        # Its triangles run the loops' order; the band runs its floor edges the
        # same way when `along`, so the floor then turns over to meet them.
        tris = np.asarray(manifold3d.triangulate(floor_points), dtype=np.int64)
        faces.append((tris[:, ::-1] if along else tris) + floor_offset)

    out = trimesh.Trimesh(vertices=np.vstack(vertices), faces=np.vstack(faces), process=False)
    # Neighbouring cut vertices can drop onto the same floor point: weld them
    # first, then drop the band triangles that collapse to an edge. Only by
    # repeated vertex, not by area: floor triangles between collinear points
    # have none, yet the floor needs them to stay closed.
    out.merge_vertices()
    f = out.faces
    out.update_faces((f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2]))
    out.remove_unreferenced_vertices()
    # What was rebuilt must be closed. Holes the model already had higher up
    # stay as they were.
    if _open_edges_below(out, zc + LOOP_Z_TOL) or _shared_by_three_below(out, zc + LOOP_Z_TOL):
        return None
    floor = np.abs(out.triangles_center[:, 2] - z0) < LOOP_Z_TOL
    if not floor.any():
        return None
    if out.face_normals[floor, 2].mean() > 0:  # the model came in inside-out
        out.invert()
    return out


def _band(top, bottom):
    """Two triangles per segment between a closed top loop and the loop below it."""
    n = len(top)
    j = (np.arange(n) + 1) % n
    i = np.arange(n)
    return np.vstack([
        np.column_stack([top[i], bottom[i], top[j]]),
        np.column_stack([top[j], bottom[i], bottom[j]]),
    ])


def _cut_loops(upper, zc):
    """Vertex loops of the open edge the cut left, each in the direction the
    upper part's faces run it, and that direction as a ``{vertex: next}`` map.
    ``([], {})`` when the edge does not form simple closed loops."""
    fail = ([], {})
    boundary = trimesh.grouping.group_rows(upper.edges_sorted, require_count=1)
    if len(boundary) == 0:
        return fail
    directed = upper.edges[boundary]
    # Only the edge the cut left; a hole higher up is not ours to close.
    on_plane = (np.abs(upper.vertices[directed][:, :, 2] - zc) < LOOP_Z_TOL).all(axis=1)
    directed = directed[on_plane]
    follow = {}
    for a, b in directed:
        if a in follow:  # a vertex where two loops touch: not a simple outline
            return fail
        follow[int(a)] = int(b)

    loops = []
    seen = set()
    for start in follow:
        if start in seen:
            continue
        loop = [start]
        seen.add(start)
        v = follow[start]
        while v != start:
            if v in seen or v not in follow:
                return fail
            loop.append(v)
            seen.add(v)
            v = follow[v]
        if len(loop) < 3:
            return fail
        loops.append(loop)
    return loops, follow


def _group_outlines(vertices, loops):
    """Pair each outer loop with the holes directly inside it.

    Returns ``[(outer, [hole, ...]), ...]`` with outer loops counter-clockwise
    and holes clockwise, or ``None`` when the nesting is deeper than one hole
    level inside an outline that is itself inside another (an island inside a
    hole is still fine: it is another outer loop).
    """
    from shapely.geometry import Point, Polygon

    polys = [_repaired(Polygon(vertices[loop, :2])) for loop in loops]
    if any(p is None for p in polys):
        return None
    depth = []
    for i, loop in enumerate(loops):
        probe = Point(vertices[loop[0], :2])
        depth.append(sum(1 for k, p in enumerate(polys) if k != i and p.contains(probe)))

    def oriented(loop, ccw):
        xy = vertices[loop, :2]
        area2 = float(np.sum(xy[:, 0] * np.roll(xy[:, 1], -1) - np.roll(xy[:, 0], -1) * xy[:, 1]))
        return list(loop) if (area2 > 0) == ccw else list(loop[::-1])

    groups = []
    for i, loop in enumerate(loops):
        if depth[i] % 2:
            continue
        holes = [
            oriented(loops[k], ccw=False)
            for k in range(len(loops))
            if depth[k] == depth[i] + 1 and polys[i].contains(Point(vertices[loops[k][0], :2]))
        ]
        groups.append((oriented(loop, ccw=True), holes))
    return groups


def _inset_rings(vertices, outer, holes):
    """The outline pulled CHAMFER_HEIGHT into the material: one ring per loop,
    in the order ``[outer] + holes``; ``None`` if the inset changes the
    outline's shape, or a hole is a narrow engraved stroke. A narrow part of
    the outline that only shortens shows in how far its points then move."""
    from shapely.geometry import Polygon

    poly = _repaired(Polygon(vertices[outer, :2]))
    for hole in holes:
        cut = _repaired(Polygon(vertices[hole, :2]))
        if poly is None or cut is None:
            return None
        # Narrower than twice the chamfer all over: an engraved stroke, which
        # the chamfer would flare out of shape, not the opening of a cavity.
        if cut.buffer(-CHAMFER_HEIGHT).is_empty:
            return None
        poly = poly.difference(cut)
    if poly is None or poly.geom_type != "Polygon":
        return None
    inset = poly.buffer(-CHAMFER_HEIGHT, join_style=2, mitre_limit=5.0)
    if inset.is_empty or inset.geom_type != "Polygon" or len(inset.interiors) != len(holes):
        return None

    rings = [inset.exterior]
    free = list(inset.interiors)
    for hole in holes:
        probe = vertices[hole, :2]
        best = min(free, key=lambda r: _mean_distance(r, probe))
        free.remove(best)
        rings.append(best)
    return rings


def _repaired(poly):
    """``poly`` as a valid single polygon, or ``None``.

    Older base-gen walls carry tiny folds, so the cut outline can cross
    itself for a fraction of a millimetre. Such an outline is untangled; one
    whose untangling changes the area by more than FOLD_MAX_AREA_CHANGE is a
    real knot, and the chamfer is not attempted.
    """
    if poly.is_valid:
        return poly if poly.area > 0 else None
    raw = abs(poly.area)  # shoelace area of the tangled ring
    fixed = poly.buffer(0)
    if fixed.geom_type == "MultiPolygon":
        fixed = max(fixed.geoms, key=lambda g: g.area)
    if fixed.is_empty or fixed.geom_type != "Polygon" or raw <= 0:
        return None
    if abs(fixed.area - raw) > FOLD_MAX_AREA_CHANGE * raw:
        return None
    return fixed


def _mean_distance(ring, xy):
    import shapely

    return float(np.mean(shapely.distance(ring, shapely.points(xy))))


def _drop_onto(ring, xy):
    """Nearest point on ``ring`` for each of ``xy``."""
    import shapely

    pts = shapely.points(xy)
    along = shapely.line_locate_point(ring, pts)
    return shapely.get_coordinates(shapely.line_interpolate_point(ring, along))
