"""guide-hole-keepout-perf, spec surgical-guide-keepout-performance.

_weld_and_build() moved its vertex weld and edge map from Python dict loops to
numpy, and stores the face adjacency as CSR arrays. _grow_patches() reads the
CSR arrays. Every intermediate result must stay identical to the loops it
replaced: the welded faces, each face's neighbour list (content AND order, since
the BFS order follows it), the edge map, every patch's face list, the drill
cylinders the keep-out finds, and the auto-orientation result.

The reference implementations below are verbatim copies of the code before the
change, kept here as the source of truth.
"""

import math
from collections import deque

import numpy as np
import pytest
import trimesh

import agent.auto_orient_surg_guide as sg


# ---------------------------------------------------------------------------
# Reference: _weld_and_build() and _grow_patches() before this change.
# ---------------------------------------------------------------------------

def _ref_weld_and_build(vertices, faces):
    v = np.ascontiguousarray(vertices, dtype=np.float32)
    nv = v.shape[0]
    inv_eps = 1.0 / 1e-4
    quant = np.floor(v * inv_eps + 0.5).astype(np.int64)
    rep_of_vertex = np.arange(nv, dtype=np.uint32)
    vmap = {}
    for i in range(nv):
        key = (int(quant[i, 0]), int(quant[i, 1]), int(quant[i, 2]))
        rep = vmap.get(key)
        if rep is None:
            vmap[key] = i
            rep_of_vertex[i] = i
        else:
            rep_of_vertex[i] = rep
    fi = rep_of_vertex[faces.astype(np.int64)]
    mesh = sg._Mesh(v, fi)
    m = fi.shape[0]
    p0 = v[fi[:, 0].astype(np.int64)]
    p1 = v[fi[:, 1].astype(np.int64)]
    p2 = v[fi[:, 2].astype(np.int64)]
    cr = np.cross(p1 - p0, p2 - p0)
    L = np.linalg.norm(cr, axis=1)
    n = np.zeros_like(cr)
    nz = L > 0.0
    n[nz] = cr[nz] / L[nz, None]
    mesh.face_n = n.astype(np.float32)
    mesh.face_c = ((p0 + p1 + p2) / 3.0).astype(np.float32)
    mesh.face_area = (L * 0.5).astype(np.float32)
    mesh.patch_id = np.full(m, -1, dtype=np.int32)
    edge_faces = {}
    adj = [[] for _ in range(m)]
    for f in range(m):
        a0, a1, a2 = int(fi[f, 0]), int(fi[f, 1]), int(fi[f, 2])
        for (i0, i1) in ((a0, a1), (a1, a2), (a2, a0)):
            key = (i0, i1) if i0 < i1 else (i1, i0)
            ef = edge_faces.get(key)
            if ef is None:
                edge_faces[key] = [f, -1]
            elif ef[1] == -1:
                ef[1] = f
                other = ef[0]
                if other >= 0:
                    adj[f].append(other)
                    adj[other].append(f)
    mesh.edge_faces = edge_faces
    mesh.adj = adj
    return mesh


def _ref_grow_patches(mesh):
    m = mesh.fi.shape[0]
    face_n = mesh.face_n
    patch_id = mesh.patch_id
    adj = mesh.adj
    cos_grow = math.cos(2.0 * math.pi / 180.0)
    face_n_norms = np.linalg.norm(face_n, axis=1)
    patches = []
    next_id = 0
    for f0 in range(m):
        if patch_id[f0] != -1:
            continue
        if face_n_norms[f0] < 0.5:
            patch_id[f0] = -2
            continue
        pid = next_id
        next_id += 1
        P = sg._Patch(id=pid)
        n_seed = face_n[f0]
        sx = n_seed[0]; sy = n_seed[1]; sz = n_seed[2]
        q = deque()
        q.append(f0)
        patch_id[f0] = pid
        while q:
            fidx = q.popleft()
            P.faces.append(fidx)
            for fn in adj[fidx]:
                if patch_id[fn] != -1:
                    continue
                if face_n_norms[fn] < 0.5:
                    patch_id[fn] = -2
                    continue
                n = face_n[fn]
                if n[0] * sx + n[1] * sy + n[2] * sz >= cos_grow:
                    patch_id[fn] = pid
                    q.append(fn)
        patches.append(P)
    for P in patches:
        if len(P.faces) < 5:
            continue
        fidx_arr = np.asarray(P.faces, dtype=np.int64)
        areas = mesh.face_area[fidx_arr].astype(np.float64)
        area_sum = float(areas.sum())
        P.area = area_sum
        if area_sum > 0.0:
            sum_n = (face_n[fidx_arr].astype(np.float64) * areas[:, None]).sum(axis=0)
            sum_c = (mesh.face_c[fidx_arr].astype(np.float64) * areas[:, None]).sum(axis=0)
            P.avg_normal = sg._normalize(sum_n.astype(np.float32))
            P.center = (sum_c / area_sum).astype(np.float32)
    return patches


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _soup_with_duplicates():
    """Random triangles whose vertices are partly duplicated: some copies sit
    within the 1e-4 weld grid, some just outside it, some on the x.xxxx5 grid
    boundary. Includes degenerate faces that weld down to a repeated vertex and
    an edge shared by three faces."""
    rng = np.random.default_rng(11)
    base = rng.uniform(-20, 20, size=(400, 3)).astype(np.float32)
    near = base[:150] + rng.uniform(-3e-5, 3e-5, size=(150, 3)).astype(np.float32)
    far = base[150:250] + np.float32(4e-4)
    edge = (np.round(base[250:300] * 1e4) / 1e4 + 5e-5).astype(np.float32)
    v = np.concatenate([base, near, far, edge])
    f = rng.integers(0, len(v), size=(1500, 3))
    f = np.concatenate([f, [[0, 400, 1], [400, 0, 2], [5, 6, 7], [6, 5, 8], [5, 6, 9]]])
    return v, f.astype(np.uint32)


def _noisy_box():
    m = trimesh.creation.box(extents=[30.0, 20.0, 10.0]).subdivide().subdivide().subdivide()
    rng = np.random.default_rng(3)
    v = m.vertices + rng.normal(scale=0.01, size=m.vertices.shape)
    return v.astype(np.float32), np.asarray(m.faces, np.uint32)


def _sleeve():
    """A drill sleeve: tube, outer diameter 10 mm, bore 6 mm, axis along Z.
    The keep-out finds both end faces as holes."""
    outer = trimesh.creation.cylinder(radius=5.0, height=6.0, sections=96)
    bore = trimesh.creation.cylinder(radius=3.0, height=8.0, sections=96)
    t = outer.difference(bore)
    return np.asarray(t.vertices, np.float32), np.asarray(t.faces, np.uint32)


def _icosphere():
    m = trimesh.creation.icosphere(subdivisions=4, radius=12.0)
    return np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)


MESHES = {
    "soup": _soup_with_duplicates,
    "noisy_box": _noisy_box,
    "sleeve": _sleeve,
    "icosphere": _icosphere,
}


def _neighbours(adj, m):
    return [list(adj[f]) for f in range(m)]


# ---------------------------------------------------------------------------
# Seam 1: _weld_and_build()
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", MESHES)
def test_welded_faces_match_reference(name):
    v, f = MESHES[name]()
    new = sg._weld_and_build(v, f)
    ref = _ref_weld_and_build(v, f)
    np.testing.assert_array_equal(new.fi, ref.fi)
    assert new.fi.dtype == ref.fi.dtype
    np.testing.assert_array_equal(new.face_n, ref.face_n)
    np.testing.assert_array_equal(new.face_c, ref.face_c)
    np.testing.assert_array_equal(new.face_area, ref.face_area)


@pytest.mark.parametrize("name", MESHES)
def test_neighbour_lists_match_reference_in_order(name):
    v, f = MESHES[name]()
    new = sg._weld_and_build(v, f)
    ref = _ref_weld_and_build(v, f)
    m = len(f)
    assert len(new.adj) == m
    assert _neighbours(new.adj, m) == ref.adj


@pytest.mark.parametrize("name", MESHES)
def test_edge_map_matches_reference(name):
    v, f = MESHES[name]()
    new = sg._weld_and_build(v, f)
    ref = _ref_weld_and_build(v, f)
    assert [tuple(x) for x in new.edge_faces.values()] == [tuple(x) for x in ref.edge_faces.values()]
    for key, val in ref.edge_faces.items():
        assert list(new.edge_faces.get(key)) == val
    assert new.edge_faces.get((10**9, 10**9 + 1)) is None


def test_adjacency_is_stored_as_csr_arrays():
    v, f = _noisy_box()
    mesh = sg._weld_and_build(v, f)
    indptr, indices = mesh.adj.indptr, mesh.adj.indices
    assert indptr.shape == (len(f) + 1,)
    assert indptr[-1] == indices.shape[0]


def test_degenerate_face_lists_itself_twice():
    """A face welded down to (a, a, b) meets its own edge twice: the loop paired
    it with itself and appended itself to its own list twice."""
    v = np.array([[0, 0, 0], [0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32)
    f = np.array([[0, 1, 2], [1, 2, 0], [0, 2, 3]], np.uint32)
    new = sg._weld_and_build(v, f)
    ref = _ref_weld_and_build(v, f)
    assert _neighbours(new.adj, 3) == ref.adj


# ---------------------------------------------------------------------------
# Seam 2: _grow_patches()
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", MESHES)
def test_patches_match_reference(name):
    v, f = MESHES[name]()
    new_mesh = sg._weld_and_build(v, f)
    new = sg._grow_patches(new_mesh)
    ref_mesh = _ref_weld_and_build(v, f)
    ref = _ref_grow_patches(ref_mesh)
    assert [P.faces for P in new] == [P.faces for P in ref]
    assert [P.id for P in new] == [P.id for P in ref]
    np.testing.assert_array_equal(new_mesh.patch_id, ref_mesh.patch_id)
    for a, b in zip(new, ref):
        assert a.area == b.area
        np.testing.assert_array_equal(a.avg_normal, b.avg_normal)
        np.testing.assert_array_equal(a.center, b.center)


def test_patch_growth_near_the_two_degree_threshold():
    """Faces tilted right at 2 degrees from the seed: the float64 fast path must
    hand these to the exact float32 test, so the decision is unchanged."""
    cos_grow = math.cos(2.0 * math.pi / 180.0)
    rows = []
    for k, eps in enumerate(np.linspace(-2e-6, 2e-6, 41)):
        ang = math.acos(min(1.0, cos_grow + eps))
        x0 = 3.0 * k
        # seed face flat, neighbour face sharing an edge and tilted by `ang`
        a = [x0, 0, 0]; b = [x0 + 1, 0, 0]; c = [x0 + 0.5, -1, 0]
        d = [x0 + 0.5, math.cos(ang), math.sin(ang)]
        rows.append((a, b, c, d))
    v = np.array([p for r in rows for p in r], np.float32)
    f = np.array([[4 * k, 4 * k + 1, 4 * k + 2] for k in range(len(rows))]
                 + [[4 * k + 1, 4 * k, 4 * k + 3] for k in range(len(rows))], np.uint32)
    new_mesh = sg._weld_and_build(v, f)
    ref_mesh = _ref_weld_and_build(v, f)
    assert [P.faces for P in sg._grow_patches(new_mesh)] == [P.faces for P in _ref_grow_patches(ref_mesh)]
    np.testing.assert_array_equal(new_mesh.patch_id, ref_mesh.patch_id)


# ---------------------------------------------------------------------------
# Seam 3: drill_cylinders_for_keepout() and auto-orientation
# ---------------------------------------------------------------------------

def _with_reference(monkeypatch):
    monkeypatch.setattr(sg, "_weld_and_build", _ref_weld_and_build)
    monkeypatch.setattr(sg, "_grow_patches", _ref_grow_patches)


def _cyl_key(cyls):
    return [(tuple(np.round(np.asarray(c["center"], float), 6)),
             tuple(np.round(np.asarray(c["axis"], float), 6)),
             round(float(c["radius"]), 6), round(float(c.get("length", 0.0)), 6)) for c in cyls]


@pytest.mark.parametrize("name", ["sleeve", "noisy_box"])
def test_keepout_cylinders_match_reference(name, monkeypatch):
    v, f = MESHES[name]()
    new = sg.drill_cylinders_for_keepout(v, f)
    _with_reference(monkeypatch)
    ref = sg.drill_cylinders_for_keepout(v, f)
    assert _cyl_key(new) == _cyl_key(ref)
    if name == "sleeve":
        assert len(new) == 2


def test_auto_orientation_matches_reference(monkeypatch):
    v, f = _sleeve()
    new = sg.compute_auto_orientation_surg_guide_detail(v, f, False, False)
    _with_reference(monkeypatch)
    ref = sg.compute_auto_orientation_surg_guide_detail(v, f, False, False)
    assert new["rotation_rad"] == ref["rotation_rad"]
    assert new["decision_faces"] == ref["decision_faces"]
