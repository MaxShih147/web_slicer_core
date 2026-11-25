"""intraoral-scan-confirm-perf, spec auto-process-performance:
"intraoral_scan 目標在沒有開放邊緣時提早回傳不得改變確認結果" (design D3).

A mesh with no open edge can never be confirmed as an intraoral scan, so
confirm_dental_model_type(mesh, INTRAORAL_SCAN) answers False from the open
edge count alone, without PCA or the flat-plane statistics.
"""

import numpy as np
import pytest
import trimesh

import agent.model_classifier as mc


@pytest.fixture
def spies(monkeypatch):
    calls = {"flat_plane": 0, "pca": 0}
    real_fp = mc.large_outer_flat_plane_stats
    real_pca = mc.convex_hull_area_weighted_pca_detail

    def fp(mesh):
        calls["flat_plane"] += 1
        return real_fp(mesh)

    def pca(mesh):
        calls["pca"] += 1
        return real_pca(mesh)

    monkeypatch.setattr(mc, "large_outer_flat_plane_stats", fp)
    monkeypatch.setattr(mc, "convex_hull_area_weighted_pca_detail", pca)
    return calls


def _closed_mesh():
    return trimesh.creation.box(extents=[60.0, 40.0, 20.0])


def _open_mesh():
    """An icosphere with a cap cut off: open edges, so no early exit."""
    sphere = trimesh.creation.icosphere(subdivisions=3, radius=25.0)
    keep = sphere.triangles_center[:, 2] < 15.0
    mesh = trimesh.Trimesh(sphere.vertices, sphere.faces[keep], process=False)
    mesh.remove_unreferenced_vertices()
    return mesh


def test_closed_mesh_is_not_an_intraoral_scan_without_pca_or_flat_plane(spies):
    assert mc.confirm_dental_model_type(_closed_mesh(), mc.DentalModelType.INTRAORAL_SCAN) is False
    assert spies == {"flat_plane": 0, "pca": 0}


def test_early_exit_agrees_with_full_classification():
    mesh = _closed_mesh()
    assert mc.confirm_dental_model_type(mesh, mc.DentalModelType.INTRAORAL_SCAN) is (
        mc.classify_dental_model(mesh) == mc.DentalModelType.INTRAORAL_SCAN
    )


@pytest.mark.parametrize("l1", [None, 5.0, 60.0, 400.0])
def test_no_open_edge_can_never_reach_p3(l1):
    """Guards the arithmetic behind the early exit: with no open edge the
    large-open-boundary signal stays below STRONG_SIGNAL_MIN whatever the size,
    so the drill plan never answers "大型開放邊界". If the open-boundary
    constants change so this fails, the early exit is no longer safe."""
    f = mc.ModelFeatures()
    f.axis_l1_mm, f.axis_l2_mm, f.axis_l3_mm = l1, (l1 or 0) * 0.6 or None, (l1 or 0) * 0.3 or None
    f.open_edge_count = 0
    f.boundary_loop_count = 0
    f.total_open_edge_length_mm = 0.0
    f.largest_loop_length_mm = 0.0
    f.flat_plane_candidate_found = False
    mc._compute_derived_ratios(f)
    sig = mc._compute_signals(f)
    assert sig.large_open_boundary_score < mc.STRONG_SIGNAL_MIN
    _, skip_reason = mc._get_drill_detection_plan(f, sig)
    assert skip_reason != "大型開放邊界"


def test_open_mesh_runs_the_full_extraction(spies):
    mesh = _open_mesh()
    assert mc.open_boundary_stats(mesh)["open_edge_count"] > 0
    got = mc.confirm_dental_model_type(mesh, mc.DentalModelType.INTRAORAL_SCAN)
    assert spies == {"flat_plane": 1, "pca": 1}
    assert got is (mc.classify_dental_model(mesh) == mc.DentalModelType.INTRAORAL_SCAN)


@pytest.mark.parametrize(
    "target", [t for t in mc.DentalModelType if t != mc.DentalModelType.INTRAORAL_SCAN]
)
def test_other_targets_still_extract_everything_on_a_closed_mesh(target, spies, monkeypatch):
    monkeypatch.setattr(mc, "detect_drill_holes", lambda mesh: {"valid": False, "found": None, "candidate_count": None})
    mc.confirm_dental_model_type(_closed_mesh(), target)
    assert spies["flat_plane"] == 1 and spies["pca"] == 1


def test_classify_still_extracts_everything_on_a_closed_mesh(spies, monkeypatch):
    monkeypatch.setattr(mc, "detect_drill_holes", lambda mesh: {"valid": False, "found": None, "candidate_count": None})
    mc.classify_dental_model(_closed_mesh())
    assert spies == {"flat_plane": 1, "pca": 1}
