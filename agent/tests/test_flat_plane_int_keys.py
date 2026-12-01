"""classifier-plane-group-int-keys, spec auto-process-performance:
"FlatPlane 分組改整數鍵不得改變分類結果".

large_outer_flat_plane_stats() groups faces by quantized normal (0.01) and
plane offset (0.2 mm). The grouping moved from a 4-column float
np.unique(axis=0) to one int64 key. Which faces share a group must not change,
and -0.0 / 0.0 stay in the same group (numpy 2.5.2 float unique merges them).
"""

import numpy as np
import pytest
import trimesh

import agent.model_classifier as mc


# ---------------------------------------------------------------------------
# Reference: the float grouping and the whole function before this change.
# ---------------------------------------------------------------------------

def _float_group_inverse(normals, offsets):
    keys = np.column_stack([np.round(normals, 2), (np.round(offsets / 0.2) * 0.2)[:, None]])
    _, inv = np.unique(keys, axis=0, return_inverse=True)
    return inv.ravel()


def _reference_flat_plane_stats(mesh):
    normals = mesh.face_normals
    areas = mesh.area_faces
    centroids = mesh.vertices[mesh.faces].mean(axis=1)
    offsets = np.einsum("ij,ij->i", normals, centroids)
    qn = np.round(normals, 2)
    qo = np.round(offsets / 0.2) * 0.2
    wn = normals * areas[:, None]
    wc = centroids * areas[:, None]
    keys = np.column_stack([qn, qo[:, None]])
    _, inv, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    g = len(counts)
    if g == 0:
        return {}
    ga = np.bincount(inv, weights=areas, minlength=g)
    gwn = np.column_stack([np.bincount(inv, weights=wn[:, d], minlength=g) for d in range(3)])
    gwc = np.column_stack([np.bincount(inv, weights=wc[:, d], minlength=g) for d in range(3)])
    first = np.full(g, len(normals), dtype=np.int64)
    np.minimum.at(first, inv, np.arange(len(normals), dtype=np.int64))
    best = float(ga.max())
    tied = np.where(ga == best)[0]
    bi = int(tied[first[tied].argmin()])
    avg_n = gwn[bi] / best
    avg_c = gwc[bi] / best
    nn = np.linalg.norm(avg_n)
    if nn < 1e-9:
        return {}
    n_unit = avg_n / nn
    signed = (mesh.vertices - avg_c) @ n_unit
    eps = max(0.05, float(np.linalg.norm(mesh.bounds[1] - mesh.bounds[0])) * 0.001)
    nv = len(mesh.vertices)
    pos = int(np.sum(signed > eps)) / nv
    neg = int(np.sum(signed < -eps)) / nv
    if neg <= pos:
        opp, depth = neg, float(max(0.0, -float(signed.min())))
    else:
        opp, depth = pos, float(max(0.0, float(signed.max())))
    return {
        "area_mm2": best,
        "area_ratio": best / float(mesh.area),
        "face_count": int(counts[bi]),
        "one_side": opp <= 0.01,
        "opposite_ratio": opp,
        "opposite_depth_mm": depth,
    }


def _same_partition(a, b):
    """True when two label arrays split the faces into the same groups."""
    a = np.asarray(a).ravel()
    b = np.asarray(b).ravel()
    pairs = set(zip(a.tolist(), b.tolist()))
    return len(pairs) == len(set(a.tolist())) == len(set(b.tolist()))


# ---------------------------------------------------------------------------
# Seam 2: the grouping function.
# ---------------------------------------------------------------------------

def _random_normals_offsets(seed, m=50_000):
    rng = np.random.default_rng(seed)
    n = rng.normal(size=(m, 3))
    n /= np.linalg.norm(n, axis=1)[:, None]
    # values sitting on the rounding half-way point x.xx5
    k = m // 10
    n[:k] = np.round(n[:k], 2) + 0.005 * np.sign(rng.normal(size=(k, 3)))
    # signed zeros
    n[k:k + 500, 0] = -0.0
    n[k + 500:k + 1000, 0] = 0.0
    o = rng.uniform(-60.0, 60.0, m)
    o[:k] = np.round(o[:k] / 0.2) * 0.2 + 0.1
    o[k:k + 300] = -0.0
    # many faces share a handful of planes
    o[k + 1000:k + 6000] = 12.34
    n[k + 1000:k + 6000] = [0.0, 0.0, 1.0]
    return n, o


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_grouping_matches_float_grouping(seed):
    n, o = _random_normals_offsets(seed)
    inv = mc.group_faces_by_quantized_plane(n, o)
    assert inv.shape == (len(n),)
    assert _same_partition(inv, _float_group_inverse(n, o))


def test_signed_zero_lands_in_one_group():
    n = np.array([[0.0, 0.0, 1.0], [-0.0, 0.0, 1.0], [0.0, -0.0, 1.0]])
    o = np.array([0.0, -0.0, 0.0])
    inv = mc.group_faces_by_quantized_plane(n, o)
    assert len(set(inv.tolist())) == 1


def test_non_finite_values_still_group_like_float():
    n, o = _random_normals_offsets(3, m=2_000)
    n[5] = [np.nan, np.nan, np.nan]
    o[7] = np.inf
    inv = mc.group_faces_by_quantized_plane(n, o)
    assert _same_partition(inv, _float_group_inverse(n, o))


# ---------------------------------------------------------------------------
# Seam 1: large_outer_flat_plane_stats() output.
# ---------------------------------------------------------------------------

def _plate_with_noise():
    rng = np.random.default_rng(7)
    m = trimesh.creation.box(extents=[50.0, 30.0, 5.0])
    m = m.subdivide().subdivide().subdivide()
    v = m.vertices.copy()
    top = v[:, 2] > 0
    v[top, 2] += rng.normal(scale=0.02, size=int(top.sum()))
    return trimesh.Trimesh(v, m.faces, process=False)


@pytest.mark.parametrize("make", [
    lambda: trimesh.creation.box(extents=[60.0, 40.0, 20.0]),
    lambda: trimesh.creation.icosphere(subdivisions=4, radius=15.0),
    lambda: trimesh.creation.cylinder(radius=10.0, height=8.0, sections=64),
    _plate_with_noise,
])
def test_flat_plane_stats_equal_reference(make):
    mesh = make()
    assert mc.large_outer_flat_plane_stats(mesh) == _reference_flat_plane_stats(mesh)
