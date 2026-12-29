"""Detect a base that has no chamfer and add one (openspec: auto-process-base-chamfer)."""

import numpy as np
import pytest
import trimesh

from agent.base_chamfer import chamfer_existing_base, detect_base_chamfer, wall_can_take_chamfer


def _box(extents=(20.0, 10.0, 8.0)):
    """A box standing on z = 0: flat bottom, vertical walls, no chamfer."""
    mesh = trimesh.creation.box(extents=extents)
    mesh.apply_translation([0.0, 0.0, extents[2] / 2.0])
    return mesh


def _chamfered_box(extents=(20.0, 10.0, 8.0), chamfer=0.9):
    """A box whose bottom edge is bevelled 45 degrees, as the base panel builds it."""
    hx, hy = extents[0] / 2.0, extents[1] / 2.0
    ring = lambda dx, dy, h: [[sx * dx, sy * dy, h] for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    pts = ring(hx, hy, extents[2]) + ring(hx, hy, chamfer) + ring(hx - chamfer, hy - chamfer, 0.0)
    return trimesh.convex.convex_hull(np.array(pts))


def test_box_with_vertical_walls_needs_a_chamfer():
    assert detect_base_chamfer(_box())["status"] == "apply"


def test_sphere_has_no_base():
    sphere = trimesh.creation.icosphere(subdivisions=3, radius=8.0)
    assert detect_base_chamfer(sphere)["status"] == "no_base"


def test_cone_tip_down_has_no_base():
    """A tiny flat spot at the lowest point is not a base: the bottom must
    cover a real share of the footprint."""
    cone = trimesh.creation.cone(radius=8.0, height=10.0, sections=48)
    cone.apply_transform(trimesh.transformations.rotation_matrix(np.pi, [1, 0, 0]))
    # Cut the tip off just above it, leaving a 0.2 mm flat spot.
    cone = cone.slice_plane([0, 0, cone.bounds[0][2] + 0.25], [0, 0, 1], cap=True)
    assert detect_base_chamfer(cone)["status"] == "no_base"


def _without_faces(mesh, which):
    mesh = mesh.copy()
    mesh.update_faces(~which(mesh.triangles_center))
    return mesh


def test_open_bottom_is_left_alone():
    holed = _without_faces(_box(), lambda c: (c[:, 2] < 1e-6) & (c[:, 0] > 0))
    assert detect_base_chamfer(holed)["status"] == "not_watertight"


def test_hole_far_above_the_base_does_not_stop_the_chamfer():
    """Scans often carry small holes; one in the top is no reason to skip the
    base, and the chamfer leaves it as it was."""
    holed = _without_faces(_box(), lambda c: (c[:, 2] > 8.0 - 1e-6) & (c[:, 0] > 0))
    assert detect_base_chamfer(holed)["status"] == "apply"
    out = chamfer_existing_base(holed)
    assert out is not None
    open_edges = out.edges_sorted[trimesh.grouping.group_rows(out.edges_sorted, require_count=1)]
    assert len(open_edges) > 0
    assert out.vertices[open_edges][:, :, 2].min() > 8.0 - 1e-6
    floor = out.vertices[np.abs(out.vertices[:, 2]) < 1e-6]
    np.testing.assert_allclose(floor[:, 0].min(), -10.0 + 0.9, atol=1e-6)


def test_base_with_a_chamfer_is_not_chamfered_again():
    assert detect_base_chamfer(_chamfered_box())["status"] == "already_chamfered"


def test_slivers_around_the_floor_are_not_a_chamfer():
    """Exported bases can have hair-thin, slightly tilted triangles along the
    floor's edge. They slope like a chamfer but rise next to nothing."""
    ring = lambda x, y, h: [[sx * x, sy * y, h] for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    base = trimesh.convex.convex_hull(np.array(
        ring(10.0, 5.0, 8.0) + ring(10.0, 5.0, 0.0002) + ring(9.999, 4.999, 0.0)))
    assert detect_base_chamfer(base)["status"] == "apply"
    assert chamfer_existing_base(base) is not None


def test_wall_too_low_for_a_chamfer_is_left_alone():
    """A 0.5 mm wall, then the side leans in at 18 degrees off flat: the
    chamfer cut at 0.9 mm would slice into that surface, not a straight wall."""
    ring = lambda r, h: [[r * np.cos(a), r * np.sin(a), h] for a in np.linspace(0, 2 * np.pi, 64, endpoint=False)]
    low_wall = trimesh.convex.convex_hull(np.array(ring(10, 0.0) + ring(10, 0.5) + ring(5, 2.0)))
    assert detect_base_chamfer(low_wall)["status"] == "base_too_thin"


def test_chamfering_a_box_bevels_only_the_bottom_edge():
    box = _box()
    out = chamfer_existing_base(box)

    assert out is not None
    assert out.is_watertight
    assert out.volume > 0
    # Stands where it stood.
    assert out.bounds[0][2] == pytest.approx(0.0, abs=1e-6)
    np.testing.assert_allclose(out.bounds[:, :2], box.bounds[:, :2], atol=1e-6)
    # Above the cut nothing moved: the top corners are still there.
    top = out.vertices[out.vertices[:, 2] > 0.9 + 1e-6]
    assert {tuple(np.round(v, 6)) for v in top} == {
        tuple(np.round(v, 6)) for v in box.vertices[box.vertices[:, 2] > 1.0]
    }
    # The floor is pulled 0.9 mm in on every side.
    floor = out.vertices[np.abs(out.vertices[:, 2]) < 1e-6]
    np.testing.assert_allclose(floor[:, 0].min(), -10.0 + 0.9, atol=1e-6)
    np.testing.assert_allclose(floor[:, 0].max(), 10.0 - 0.9, atol=1e-6)
    np.testing.assert_allclose(floor[:, 1].min(), -5.0 + 0.9, atol=1e-6)
    np.testing.assert_allclose(floor[:, 1].max(), 5.0 - 0.9, atol=1e-6)
    # A second run sees the chamfer.
    assert detect_base_chamfer(out)["status"] == "already_chamfered"


def test_chamfering_a_hollow_bottom_bevels_both_edges():
    """A ring-shaped floor (open-bottom model): the outer edge moves in and
    the hole's edge moves out, both by 0.9 mm."""
    ring = trimesh.creation.annulus(r_min=5.0, r_max=10.0, height=8.0, sections=64)
    ring.apply_translation([0, 0, 4.0])
    out = chamfer_existing_base(ring)

    assert out is not None
    assert out.is_watertight
    assert out.volume > 0
    floor = out.vertices[np.abs(out.vertices[:, 2]) < 1e-6]
    radius = np.linalg.norm(floor[:, :2], axis=1)
    # 64-gon inset: radii fall between the inscribed and circumscribed circles.
    assert radius.max() < 10.0 - 0.9 + 0.02
    assert radius.min() > 5.0 + 0.9 - 0.02
    assert detect_base_chamfer(out)["status"] == "already_chamfered"


def test_part_too_narrow_for_the_chamfer_is_left_alone():
    """1.5 mm wide: pulling both sides in by 0.9 mm leaves nothing."""
    assert chamfer_existing_base(_box(extents=(20.0, 1.5, 8.0))) is None


# ---------- In the ortho pipeline ----------

def _run_pipeline_on_horseshoe(tmp_path, monkeypatch, **kwargs):
    """Drive run_ortho_pipeline() on a U-shaped model with a flat base and
    vertical walls. The engine's hollow is stubbed to find no interior, so the
    pipeline ends through _complete_as_no_hollow() and its result is exactly
    the model it worked on. Returns (result mesh, cleaned input mesh)."""
    import asyncio

    import agent.ortho_pipeline as ortho_pipeline
    from agent.sla_operations import OperationResult, OperationType, load_trimesh
    from agent.tests.test_ortho_clean_mesh_reuse import _make_horseshoe

    job_dir = tmp_path / "job"
    (job_dir / "input").mkdir(parents=True)
    _make_horseshoe().export(str(job_dir / "input" / "model.stl"))
    monkeypatch.setattr(ortho_pipeline, "get_job_dir", lambda jid: job_dir)

    async def _no_interior(job_dir_, config, input_file=None):
        return OperationResult(success=False, operation=OperationType.GENERATE_HOLLOW,
                               job_id=job_dir_.name, error="interior mesh is empty")

    monkeypatch.setattr(ortho_pipeline, "generate_hollow", _no_interior)

    asyncio.run(ortho_pipeline.run_ortho_pipeline("job", **kwargs))

    import json
    assert json.loads((job_dir / "status.json").read_text())["status"] == "completed"
    # The page downloads the tables (ortho_result_indexed_v1), chamfered or not.
    result = load_trimesh(job_dir / "output" / "ortho_result.imesh")
    cleaned = load_trimesh(job_dir / "input" / "model_clean.imesh")
    return result, cleaned


def _floor_reach(mesh):
    """Largest distance from the arch centre of any vertex on the floor."""
    z0 = mesh.vertices[:, 2].min()
    floor = mesh.vertices[mesh.vertices[:, 2] < z0 + 1e-6]
    return float(np.linalg.norm(floor[:, :2], axis=1).max())


def test_pipeline_leaves_the_base_alone_by_default(tmp_path, monkeypatch):
    result, cleaned = _run_pipeline_on_horseshoe(tmp_path, monkeypatch)
    assert _floor_reach(result) == pytest.approx(_floor_reach(cleaned), abs=1e-4)


def test_pipeline_chamfers_the_base_when_asked(tmp_path, monkeypatch):
    result, cleaned = _run_pipeline_on_horseshoe(tmp_path, monkeypatch, chamfer_base=True)
    assert result.is_watertight
    assert _floor_reach(result) == pytest.approx(_floor_reach(cleaned) - 0.9, abs=0.05)
    assert detect_base_chamfer(result)["status"] == "already_chamfered"


def test_pipeline_goes_on_with_the_original_when_the_chamfer_fails(tmp_path, monkeypatch):
    import agent.ortho_pipeline as ortho_pipeline

    def _boom(mesh):
        raise RuntimeError("chamfer exploded")

    monkeypatch.setattr(ortho_pipeline, "chamfer_existing_base", _boom)
    result, cleaned = _run_pipeline_on_horseshoe(tmp_path, monkeypatch, chamfer_base=True)
    assert _floor_reach(result) == pytest.approx(_floor_reach(cleaned), abs=1e-4)


def test_ortho_request_carries_chamfer_base():
    from agent.api_v2 import V2OrthoProcessRequest

    assert V2OrthoProcessRequest().chamfer_base is False
    assert V2OrthoProcessRequest(chamfer_base=True).chamfer_base is True


def _uneven_u():
    """A U-shaped base (not convex) with dense, slightly uneven straight walls,
    like a scan's. Returns (mesh, outline points)."""
    from shapely.geometry import Polygon

    rng = np.random.default_rng(0)
    corners = np.array([(-10, -5), (10, -5), (10, 5), (4, 5), (4, -1), (-4, -1), (-4, 5), (-10, 5)], float)
    outline = []
    for a, b in zip(corners, np.roll(corners, -1, axis=0)):
        along = b - a
        across = np.array([-along[1], along[0]]) / np.linalg.norm(along)
        for t in np.sort(rng.uniform(0.0, 1.0, 60)):
            outline.append(a + along * t + across * rng.normal(0.0, 0.01))
    return trimesh.creation.extrude_polygon(Polygon(outline), height=8.0), outline


def test_many_cut_points_along_one_straight_edge_still_close_the_floor():
    """A scan's base wall is dense and a little uneven, and its cut points
    all drop onto the same straight inset edges. The floor triangles between
    those points can have no area, yet the floor needs them to stay closed."""
    out = chamfer_existing_base(_uneven_u()[0])
    assert out is not None
    assert out.is_watertight


def test_a_small_fold_in_the_wall_does_not_stop_the_chamfer():
    """Older base-gen walls carry tiny folds: two neighbouring wall columns
    swapped, so the outline crosses itself for a fraction of a millimetre.
    The chamfer is still built, and closed."""
    mesh, outline = _uneven_u()
    a, b = np.asarray(outline[10]), np.asarray(outline[11])
    v = mesh.vertices.copy()
    at_a = np.linalg.norm(v[:, :2] - a, axis=1) < 1e-9
    at_b = np.linalg.norm(v[:, :2] - b, axis=1) < 1e-9
    v[at_a, :2] = b + [0.0, 0.05]
    v[at_b, :2] = a + [0.0, 0.05]
    folded = trimesh.Trimesh(v, mesh.faces, process=False)

    out = chamfer_existing_base(folded)
    assert out is not None
    assert out.is_watertight


# ---------- Shapes the chamfer must leave alone ----------

def _minus(mesh, *cutters):
    return trimesh.boolean.difference([mesh, *cutters], engine="manifold")


def _block(x, y, z):
    """A solid spanning the given (min, max) ranges."""
    lo, hi = np.array([x, y, z], float).T
    mesh = trimesh.creation.box(extents=hi - lo)
    mesh.apply_translation((lo + hi) / 2.0)
    return mesh


def test_one_low_side_on_a_tall_base_is_left_alone():
    """Gum comes down to 0.5 mm along one side. The other walls are tall
    triangles; their height must not outvote what stands in the lowest 1 mm."""
    base = _minus(_box((30.0, 20.0, 18.0)), _block((12, 20), (-20, 20), (0.5, 20)))
    assert detect_base_chamfer(base)["status"] == "base_too_thin"


def test_a_narrow_tab_on_a_wide_base_keeps_its_footing():
    """The body is wide enough for the chamfer, the 1.5 mm tab is not."""
    base = trimesh.boolean.union(
        [_box((40.0, 20.0, 8.0)), _block((19, 30), (-0.75, 0.75), (0, 8))], engine="manifold")
    assert chamfer_existing_base(base) is None


@pytest.mark.parametrize("depth", [0.5, 1.0, 2.0])
def test_marks_engraved_under_the_base_are_kept(depth):
    """Shallow strokes would be filled by the new floor, deeper ones flared."""
    strokes = [_block((x, x + 1.2), (-3, 3), (-1, depth)) for x in (-6, 0, 6)]
    base = _minus(_box((40.0, 20.0, 18.0)), *strokes)
    applied = detect_base_chamfer(base)["status"] == "apply" and chamfer_existing_base(base) is not None
    assert not applied


@pytest.mark.parametrize("wall, chamfered", [(0.5, False), (1.0, False), (1.5, True), (3.0, True)])
def test_thin_hollow_wall_goes_without_the_chamfer(tmp_path, monkeypatch, wall, chamfered):
    """The cavity runs straight down through the floor, so the chamfer takes
    0.9 mm off the wall at the bed: a thin U-arch wall would have no rim left."""
    result, cleaned = _run_pipeline_on_horseshoe(
        tmp_path, monkeypatch, chamfer_base=True, hollowing_min_thickness=wall)
    pulled_in = _floor_reach(cleaned) - _floor_reach(result)
    assert pulled_in == pytest.approx(0.9 if chamfered else 0.0, abs=0.05)


@pytest.mark.parametrize("wall, closing, ok", [
    (0.5, 2.0, True),  # the default closing leaves the wall thick enough
    (1.0, 1.0, False),
    (1.0, 0.0, False),
    (1.5, 0.0, True),
])
def test_which_hollow_settings_leave_room_for_the_chamfer(wall, closing, ok):
    assert wall_can_take_chamfer(wall, closing) is ok
