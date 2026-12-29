"""Ribs instead of a hex grid for U-arch models (agent/u_arch_ribs.py and the
U-arch branch of run_ortho_pipeline).

Geometry: a horseshoe prism stands in for a U-arch base; its "hollow" is a
narrower horseshoe inside it, as the hollowing engine would return it (inward
normals, centred on the origin - the pipeline moves it onto the model).
"""

import asyncio
import json
import math

import numpy as np
import pytest
import trimesh
from shapely.geometry import LineString, Point, Polygon

import agent.ortho_pipeline as ortho_pipeline
from agent import u_arch_ribs
from agent.sla_operations import OperationResult, OperationType, load_trimesh

R_MID = 26.0
SPAN_DEG = 240.0
CAVITY_SPAN_DEG = 226.0   # 3 mm of wall at each end of the U


def _horseshoe_polygon(r_in, r_out, span_deg=SPAN_DEG, n=96):
    span = math.radians(span_deg)
    a = np.linspace(-span / 2, span / 2, n)
    outer = np.c_[r_out * np.cos(a), r_out * np.sin(a)]
    inner = np.c_[r_in * np.cos(a[::-1]), r_in * np.sin(a[::-1])]
    return Polygon(np.vstack([outer, inner]))


def _horseshoe(r_in, r_out, z0, z1, span_deg=SPAN_DEG):
    mesh = trimesh.creation.extrude_polygon(_horseshoe_polygon(r_in, r_out, span_deg), height=z1 - z0)
    mesh.apply_translation([0, 0, z0])
    return mesh


def _model():
    """A U-arch base: 12 mm wide, 15 mm tall, standing on the bed."""
    return _horseshoe(R_MID - 6, R_MID + 6, 0.0, 15.0)


def _cavity():
    """Its cavity after the pipeline's extend + align: 6 mm wide band, closed
    3 mm short of the base's ends, floor pushed 10 mm below its original 3 mm,
    top at 11 mm."""
    return _horseshoe(R_MID - 3, R_MID + 3, -7.0, 11.0, span_deg=CAVITY_SPAN_DEG)


# ---------------------------------------------------------------------------
# Rib layout
# ---------------------------------------------------------------------------

def _wall_angle(poly, point, direction):
    ring = poly.exterior
    s = ring.project(Point(point))
    a = np.asarray(ring.interpolate((s - 1.0) % ring.length).coords[0])
    b = np.asarray(ring.interpolate((s + 1.0) % ring.length).coords[0])
    t = (b - a) / np.linalg.norm(b - a)
    return math.degrees(math.acos(min(1.0, abs(float(np.dot(direction, t))))))


def test_ribs_start_at_60_degrees_to_their_wall_and_alternate():
    band = _horseshoe_polygon(R_MID - 3, R_MID + 3)
    layout = u_arch_ribs.layout_ribs(band, gap_max=5.0)

    assert len(layout.ribs) >= 10
    leans = []
    for p, q in layout.ribs:
        d = (q - p) / np.linalg.norm(q - p)
        # 60 degrees where the rib leaves its wall (one end or the other,
        # depending on which way the walk that placed it went)
        assert min(abs(_wall_angle(band, p, d) - 60.0), abs(_wall_angle(band, q, d) - 60.0)) <= 4.0
        # leaning forward or back relative to the arc: the sign of the tangential part
        theta = math.atan2(p[1], p[0])
        tangent = np.array([-math.sin(theta), math.cos(theta)])
        radial = np.array([math.cos(theta), math.sin(theta)])
        leans.append(np.sign(np.dot(d, tangent)) * np.sign(np.dot(d, radial)))
    # consecutive ribs lean opposite ways across the band
    assert all(a != b for a, b in zip(leans, leans[1:]))


def test_ribs_stay_inside_and_never_cross():
    band = _horseshoe_polygon(R_MID - 3, R_MID + 3)
    ribs = u_arch_ribs.layout_ribs(band, gap_max=5.0).ribs
    lines = [LineString([p, q]) for p, q in ribs]
    for line in lines:
        assert band.buffer(0.05).contains(line)
    for i, a in enumerate(lines):
        for b in lines[i + 1:]:
            assert a.distance(b) >= 0.5


def test_gap_between_ribs_on_a_wall_is_one_rib_at_most_the_hex_side():
    """The wall between one rib's end and the next one's start stands in for
    hexagon edge 2: as long as the rib, capped at gap_max."""
    band = _horseshoe_polygon(R_MID - 3, R_MID + 3)
    ribs = u_arch_ribs.layout_ribs(band, gap_max=5.0).ribs
    rib_len = 6.0 / math.sin(math.radians(60))           # ~6.9 mm across a 6 mm band
    expected = min(rib_len, 5.0)
    gaps = [np.linalg.norm(nxt[0] - cur[1]) for cur, nxt in zip(ribs, ribs[1:])]
    assert gaps, "no consecutive ribs"
    # measured as a chord on a curved wall, so allow a little either way
    assert np.median(gaps) == pytest.approx(expected, abs=1.0)


# ---------------------------------------------------------------------------
# The cut
# ---------------------------------------------------------------------------

def test_rib_cut_leaves_ribs_and_opens_the_bottom():
    model, cavity = _model(), _cavity()
    rc = u_arch_ribs.build_rib_cut(model, cavity, floor_z=3.0, rib_thickness=1.0, gap_max=5.0, drain_radius=1.5)
    assert rc.cut is not None and rc.ribs >= 10

    result = trimesh.boolean.difference([model, rc.cut], engine="manifold")
    # one piece: the ribs hold on to the walls
    assert len(result.split(only_watertight=False)) == 1
    # the cavity is split into cells by the ribs at mid height
    mid = u_arch_ribs._planar_polygons(result, 7.0)
    assert len(mid) == 1 and len(mid[0].interiors) >= rc.ribs
    # open at the bottom: at the bed the cavity reaches outside
    removed_at_bed = _horseshoe_polygon(R_MID - 6, R_MID + 6).area - sum(
        p.area for p in u_arch_ribs._planar_polygons(result, 0.2))
    assert removed_at_bed > 0.8 * _horseshoe_polygon(R_MID - 3, R_MID + 3, CAVITY_SPAN_DEG).area


def test_every_rib_has_a_drain_hole_at_the_bed():
    model, cavity = _model(), _cavity()
    rc = u_arch_ribs.build_rib_cut(model, cavity, floor_z=3.0, rib_thickness=1.0, gap_max=5.0, drain_radius=1.5)
    result = trimesh.boolean.difference([model, rc.cut], engine="manifold")
    ribs = u_arch_ribs.layout_ribs(_horseshoe_polygon(R_MID - 3, R_MID + 3, CAVITY_SPAN_DEG), gap_max=5.0).ribs
    for p, q in ribs:
        centre = (p + q) / 2
        # at the bed the rib's middle is drilled through; higher up it is solid
        assert not result.contains([[centre[0], centre[1], 0.5]])[0]
        assert result.contains([[centre[0], centre[1], 6.0]])[0]


def test_side_drains_go_through_the_shell_away_from_ribs():
    model, cavity = _model(), _cavity()
    rc = u_arch_ribs.build_rib_cut(model, cavity, floor_z=3.0, rib_thickness=1.0, gap_max=5.0, drain_radius=1.5)
    assert 1 <= rc.side_drains <= u_arch_ribs.SIDE_DRAIN_MAX


def _cylinder_axis(cyl):
    """A lying drain cylinder's axis: the normal shared by its cap's faces."""
    normals, counts = np.unique(np.round(cyl.face_normals, 4), axis=0, return_counts=True)
    return normals[np.argmax(counts)][:2]


def test_side_drains_are_drilled_square_to_the_shell():
    """Each shell drain's axis is along the outer surface's normal where it comes
    out; on the horseshoe that is radial, on either arc."""
    cells = u_arch_ribs.layout_ribs(_horseshoe_polygon(R_MID - 3, R_MID + 3, CAVITY_SPAN_DEG), gap_max=5.0).cells
    drains = u_arch_ribs.side_drain_meshes(_model(), cells, radius=1.5, bottom_z=0.0)
    assert drains
    for cyl in drains:
        centre = cyl.bounds.mean(axis=0)[:2]
        radial = centre / np.linalg.norm(centre)
        tilt = math.degrees(math.acos(min(1.0, abs(float(np.dot(_cylinder_axis(cyl), radial))))))
        assert tilt <= 3.0


def test_no_rib_cut_when_the_cavity_has_no_room():
    model = _model()
    sliver = _horseshoe(R_MID - 0.05, R_MID + 0.05, -7.0, 11.0)
    rc = u_arch_ribs.build_rib_cut(model, sliver, floor_z=3.0, rib_thickness=1.0, gap_max=5.0, drain_radius=1.5)
    assert rc.cut is None


# ---------------------------------------------------------------------------
# run_ortho_pipeline, U-arch branch
# ---------------------------------------------------------------------------

def _job(tmp_path, monkeypatch):
    job_id = "u_arch_ribs_job"
    job_dir = tmp_path / job_id
    (job_dir / "input").mkdir(parents=True)
    (job_dir / "output").mkdir()
    _model().export(str(job_dir / "input" / "model.stl"))
    monkeypatch.setattr(ortho_pipeline, "get_job_dir", lambda jid: job_dir)
    return job_id, job_dir


def test_u_arch_model_gets_ribs_from_a_hollow_with_no_closing(tmp_path, monkeypatch):
    job_id, job_dir = _job(tmp_path, monkeypatch)
    seen = {}

    async def fake_hollow(jd, config, input_file=None):
        seen["closing"] = config.hollowing_closing_distance
        seen["thickness"] = config.hollowing_min_thickness
        model = load_trimesh(input_file)
        centre = (model.bounds[0] + model.bounds[1]) / 2
        interior = _horseshoe(R_MID - 3, R_MID + 3, 3.0, 11.0, span_deg=CAVITY_SPAN_DEG)
        interior.apply_translation(-centre)          # the engine returns it centred
        interior.invert()                            # with inward normals
        out = jd / "output" / "model_hollow.stl"
        interior.export(str(out))
        return OperationResult(success=True, operation=OperationType.GENERATE_HOLLOW, job_id=jd.name,
                               hollow_mesh_path=out)

    monkeypatch.setattr(ortho_pipeline, "generate_hollow", fake_hollow)
    asyncio.run(ortho_pipeline.run_ortho_pipeline(job_id))

    status = json.loads((job_dir / "status.json").read_text())
    assert status["status"] == "completed", status
    assert seen == {"closing": 0.0, "thickness": 3.0}
    result = load_trimesh(job_dir / "output" / "ortho_result.imesh")
    model = _model()
    assert result.volume < model.volume - 1000.0      # hollowed, not returned as it was
    assert len(result.split(only_watertight=False)) == 1


def test_u_arch_model_is_kept_as_it_was_when_it_cannot_be_hollowed(tmp_path, monkeypatch):
    """An open scan has no inside: the engine fails and the model comes back
    unhollowed, as the U-arch branch always did - never a failed job."""
    job_id, job_dir = _job(tmp_path, monkeypatch)

    async def failing_hollow(jd, config, input_file=None):
        return OperationResult(success=False, operation=OperationType.GENERATE_HOLLOW, job_id=jd.name,
                               error="interior mesh is empty")

    monkeypatch.setattr(ortho_pipeline, "generate_hollow", failing_hollow)
    asyncio.run(ortho_pipeline.run_ortho_pipeline(job_id))

    status = json.loads((job_dir / "status.json").read_text())
    assert status["status"] == "completed"
    result = (job_dir / "output" / "ortho_result.imesh").read_bytes()
    assert result == (job_dir / "input" / "model_clean.imesh").read_bytes()


def test_u_arch_model_is_kept_as_it_was_when_ribs_cannot_be_built(tmp_path, monkeypatch):
    job_id, job_dir = _job(tmp_path, monkeypatch)

    async def fake_hollow(jd, config, input_file=None):
        out = jd / "output" / "model_hollow.stl"
        trimesh.creation.box(extents=[1, 1, 1]).export(str(out))
        return OperationResult(success=True, operation=OperationType.GENERATE_HOLLOW, job_id=jd.name,
                               hollow_mesh_path=out)

    def broken(*args, **kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(ortho_pipeline, "generate_hollow", fake_hollow)
    monkeypatch.setattr(u_arch_ribs, "build_rib_cut", broken)
    asyncio.run(ortho_pipeline.run_ortho_pipeline(job_id))

    status = json.loads((job_dir / "status.json").read_text())
    assert status["status"] == "completed"
    result = (job_dir / "output" / "ortho_result.imesh").read_bytes()
    assert result == (job_dir / "input" / "model_clean.imesh").read_bytes()
