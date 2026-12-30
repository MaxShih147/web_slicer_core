"""Surgical-guide auto-orientation.

1:1 Python port of the C++/WASM module
``wasm-impl/Orientation/Orientation/src/auto_orient_surg_guide.cpp``
(``compute_auto_orientation_SurgGuide_mod``, module = 2).

Goal: find the "drill-hole end face" patch and rotate the model so that face
points to -Z (drill entrance facing down — the print orientation for a guide).

The public entry is :func:`compute_auto_orientation_surg_guide`, which mirrors
the C++ signature: given a float vertex array (N,3) and a uint triangle index
array (M,3), it returns ``[rx, ry, rz]`` Euler radians intended to be applied
with Three.js Euler order ``'ZYX'`` (matching the existing frontend pipeline).

Kept deliberately faithful to the C++ (same thresholds, same vertex-weld eps,
same scanline voxel test) so behaviour can be diffed against the wasm build.
Numerics use float32 to match the original.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

# --------------------------------------------------------------------------- #
#  Drill-hole shape standards (a real end-face is a ring / C-shape)            #
#  Outer-diameter range measured (PCA major-axis extent) over 60 good guide    #
#  models: 110 rings, min 6.6 / median 9.4 / max 12.8 mm. Aspect ratio of a    #
#  true ring is ≈1; elongated slabs (mis-detections) are far higher.           #
# --------------------------------------------------------------------------- #
RING_OUTER_DIAM_MIN = 5.5    # mm
RING_OUTER_DIAM_MAX = 14.0   # mm
RING_MAX_ASPECT = 1.5        # PCA long/short

# --------------------------------------------------------------------------- #
#  小工具 / vector helpers (port of dao_math)                                  #
# --------------------------------------------------------------------------- #


def _clampf(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def _norm(a: np.ndarray) -> float:
    return float(math.sqrt(float(a[0]) * float(a[0])
                           + float(a[1]) * float(a[1])
                           + float(a[2]) * float(a[2])))


def _normalize(a: np.ndarray) -> np.ndarray:
    n = _norm(a)
    if n <= 0.0:
        return np.zeros(3, dtype=np.float32)
    return (a / n).astype(np.float32)


def _cross(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.array([
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ], dtype=np.float32)


def _dot(a: np.ndarray, b: np.ndarray) -> float:
    return float(a[0] * b[0] + a[1] * b[1] + a[2] * b[2])


def _build_orthonormal_basis(n_in: np.ndarray):
    """Port of buildOrthonormalBasis: build (ex, ey) spanning the plane ⟂ n."""
    n = _normalize(n_in)
    if _norm(n) < 1e-6:
        n = np.array([0.0, 0.0, 1.0], dtype=np.float32)

    if abs(float(n[2])) < 0.9:
        t = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    else:
        t = np.array([0.0, 1.0, 0.0], dtype=np.float32)

    ex = _normalize(_cross(t, n))
    ey = _cross(n, ex)
    return ex, ey


def _normal_to_euler_xyz_align_to_minus_z(n_in: np.ndarray) -> np.ndarray:
    """Port of normal_to_euler_XYZ_align_to_minusZ.

    Returns [rx, ry, rz] (radians) for a rotation that maps the input normal
    onto -Z. The decomposition corresponds to R = Rz*Ry*Rx, i.e. Three.js
    Euler order 'ZYX' (despite the legacy "XYZ" in the C++ name, which only
    refers to the [rx,ry,rz] component ordering).
    """
    out = np.zeros(3, dtype=np.float32)

    nx0, ny0, nz0 = float(n_in[0]), float(n_in[1]), float(n_in[2])
    l2 = nx0 * nx0 + ny0 * ny0 + nz0 * nz0
    if l2 <= 0.0:
        return out
    L = math.sqrt(l2)
    nx, ny, nz = nx0 / L, ny0 / L, nz0 / L

    if nz <= -0.999999:
        return out
    if nz >= 0.999999:
        out[1] = math.pi
        return out

    zx, zy, zz = -nx, -ny, -nz

    refx, refy, refz = 1.0, 0.0, 0.0
    if abs(nx) > 0.9 and abs(ny) < 0.5:
        refx, refy, refz = 0.0, 1.0, 0.0

    ndotref = nx * refx + ny * refy + nz * refz
    xx = refx - nx * ndotref
    xy = refy - ny * ndotref
    xz = refz - nz * ndotref
    xlen2 = xx * xx + xy * xy + xz * xz
    if xlen2 < 1e-12:
        refx = 0.0 if refx == 1.0 else 1.0
        refy = 0.0
        refz = 0.0
        ndotref = nx * refx + ny * refy + nz * refz
        xx = refx - nx * ndotref
        xy = refy - ny * ndotref
        xz = refz - nz * ndotref
        xlen2 = xx * xx + xy * xy + xz * xz
    invx = 1.0 / math.sqrt(xlen2)
    xx *= invx
    xy *= invx
    xz *= invx

    yx = zy * xz - zz * xy
    yy = zz * xx - zx * xz
    yz = zx * xy - zy * xx
    ylen2 = yx * yx + yy * yy + yz * yz
    invy = 1.0 / math.sqrt(max(1e-30, ylen2))
    yx *= invy
    yy *= invy
    yz *= invy

    xx = yy * zz - yz * zy
    xy = yz * zx - yx * zz
    xz = yx * zy - yy * zx
    xlen2 = xx * xx + xy * xy + xz * xz
    invx = 1.0 / math.sqrt(max(1e-30, xlen2))
    xx *= invx
    xy *= invx
    xz *= invx

    r00, r01, r02 = xx, xy, xz   # noqa: F841  (kept for parity / clarity)
    r10, r11 = yx, yy
    r20, r21, r22 = zx, zy, zz

    ry = -math.asin(max(-1.0, min(1.0, r20)))
    cy = math.cos(ry)

    if abs(cy) > 1e-6:
        rx = math.atan2(r21, r22)
        rz = math.atan2(r10, r00)
    else:
        rx = 0.0
        rz = math.atan2(-r01, r11)

    out[0] = rx
    out[1] = ry
    out[2] = rz
    return out


# --------------------------------------------------------------------------- #
#  幾何結構 / geometry structures                                              #
# --------------------------------------------------------------------------- #


@dataclass
class _Patch:
    id: int
    faces: list = field(default_factory=list)      # face indices
    avg_normal: np.ndarray = field(default_factory=lambda: np.zeros(3, np.float32))
    area: float = 0.0
    max_angle_deg: float = 0.0
    boundary_edges: int = 0
    vertical_walls: int = 0
    center: np.ndarray = field(default_factory=lambda: np.zeros(3, np.float32))


@dataclass
class _GuideResult:
    found: bool = False
    dir: np.ndarray = field(default_factory=lambda: np.array([0, 0, 1], np.float32))
    # debug/visualization: triangle indices (into the input faces array)
    decision_faces: list = field(default_factory=list)   # chosen drill end-face patch
    step_faces: list = field(default_factory=list)        # internal step faces used for tiebreak
    candidate_faces: list = field(default_factory=list)   # other (non-chosen) drill candidates
    cylinders: list = field(default_factory=list)         # per-candidate drill cylinder {center,axis,radius}
    mesh: object = None                                   # welded mesh (reused for concave debug)


# --------------------------------------------------------------------------- #
#  Mesh container holding the welded topology (built once, shared by stages)   #
# --------------------------------------------------------------------------- #


class _Mesh:
    """Holds welded vertices/faces + face normals/centroids + edge adjacency."""

    def __init__(self, verts: np.ndarray, faces_idx: np.ndarray):
        # verts: original (N,3) float32; faces use *welded* (rep) indices but
        # vertex coordinates are still looked up from the original array, just
        # like load_vtx(v, rep_idx) in the C++.
        self.v = verts
        # per-face welded vertex indices
        self.fi = faces_idx                      # (M,3) uint32
        self.face_n = None                       # (M,3) float32 normals
        self.face_c = None                       # (M,3) float32 centroids
        self.face_area = None                    # (M,) float32 areas
        self.patch_id = None                     # (M,) int32, -1 unassigned / -2 degenerate
        self.edge_faces = {}                     # (a,b)->[f0,f1]; _EdgeFaceMap or dict
        self.adj = []                            # face adjacency; _CsrAdjacency or list of lists


class _CsrAdjacency:
    """Face adjacency as CSR arrays: the neighbours of face f are
    indices[indptr[f]:indptr[f+1]], in the order the edge-map loop appended
    them. ``adj[f]`` returns them as a list, like the list of lists it replaces.
    """

    __slots__ = ("indptr", "indices")

    def __init__(self, indptr: np.ndarray, indices: np.ndarray):
        self.indptr = indptr
        self.indices = indices

    def __len__(self) -> int:
        return self.indptr.shape[0] - 1

    def __getitem__(self, f: int) -> list:
        return self.indices[self.indptr[f]:self.indptr[f + 1]].tolist()

    @classmethod
    def from_lists(cls, adj: list) -> "_CsrAdjacency":
        lens = np.fromiter((len(a) for a in adj), np.int64, len(adj))
        indptr = np.zeros(len(adj) + 1, np.int64)
        np.cumsum(lens, out=indptr[1:])
        indices = np.fromiter((x for a in adj for x in a), np.int64, int(indptr[-1]))
        return cls(indptr, indices)


class _EdgeFaceMap:
    """The edge map {(a, b): [f0, f1]} as sorted arrays.

    f0 is the first face that used the edge, f1 the second (-1 if none). The
    third and later faces are not recorded, as in the dict loop. ``get`` looks
    a key up by binary search; ``values`` yields (f0, f1) in the order each
    edge was first seen, which is the dict's insertion order.
    """

    __slots__ = ("_keys", "_f0", "_f1", "_first", "_nv")

    def __init__(self, keys: np.ndarray, f0: np.ndarray, f1: np.ndarray,
                 first_seen: np.ndarray, nv: int):
        self._keys = keys          # sorted packed keys a * nv + b
        self._f0 = f0
        self._f1 = f1
        self._first = first_seen   # processing position of the first use
        self._nv = nv

    def __len__(self) -> int:
        return self._keys.shape[0]

    def get(self, key, default=None):
        a, b = int(key[0]), int(key[1])
        if not (0 <= a < self._nv and 0 <= b < self._nv):
            return default
        k = a * self._nv + b
        i = int(np.searchsorted(self._keys, k))
        if i < self._keys.shape[0] and int(self._keys[i]) == k:
            return [int(self._f0[i]), int(self._f1[i])]
        return default

    def values(self):
        order = np.argsort(self._first, kind="stable")
        return zip(self._f0[order].tolist(), self._f1[order].tolist())


def _weld_vertices(v: np.ndarray, inv_eps: float) -> np.ndarray:
    """Representative of every vertex: the lowest index with the same
    quantized position. Same result as the first-seen dict loop it replaces:
    lexsort is stable, so the first index in each run of equal keys is the
    lowest one."""
    nv = v.shape[0]
    rep_of_vertex = np.arange(nv, dtype=np.uint32)
    if nv == 0:
        return rep_of_vertex
    quant = np.floor(v * inv_eps + 0.5).astype(np.int64)   # (N,3)
    order = np.lexsort((quant[:, 2], quant[:, 1], quant[:, 0]))
    qs = quant[order]
    starts = np.empty(nv, dtype=bool)
    starts[0] = True
    np.any(qs[1:] != qs[:-1], axis=1, out=starts[1:])
    group = np.cumsum(starts) - 1
    rep_of_vertex[order] = order[starts][group].astype(np.uint32)
    return rep_of_vertex


def _build_edge_map(fi: np.ndarray, nv: int):
    """Edge map + face adjacency, identical to the per-face dict loop:

        for f in faces, for (i0, i1) in its 3 edges:
            first use of the edge  -> edge_faces[key] = [f, -1]
            second use             -> edge_faces[key][1] = f,
                                      adj[f].append(first), adj[first].append(f)
            third and later uses   -> ignored

    Edge uses are numbered s = f * 3 + k in loop order. A stable sort by key
    keeps uses of one edge in loop order, so the first two are f0 and f1. Each
    pairing appends at time s1 (second use): first to adj[f1], then to adj[f0].
    Sorting the appends by (target face, time) gives every list its loop order.
    """
    m = fi.shape[0]
    a = fi.astype(np.int64)
    b = a[:, [1, 2, 0]]
    lo = np.minimum(a, b).ravel()
    hi = np.maximum(a, b).ravel()
    key = lo * nv + hi
    del a, b, lo, hi
    order = np.argsort(key, kind="stable")
    ks = key[order]
    del key
    starts = np.empty(ks.shape[0], dtype=bool)
    if ks.shape[0]:
        starts[0] = True
        np.not_equal(ks[1:], ks[:-1], out=starts[1:])
    gstart = np.flatnonzero(starts)
    gend = np.empty_like(gstart)
    gend[:-1] = gstart[1:]
    if gstart.shape[0]:
        gend[-1] = ks.shape[0]
    paired = (gend - gstart) >= 2
    s0 = order[gstart]
    f0 = s0 // 3
    f1 = np.full(gstart.shape[0], -1, np.int64)
    s1 = order[gstart[paired] + 1]
    f1[paired] = s1 // 3
    edge_map = _EdgeFaceMap(ks[gstart], f0, f1, s0, nv)
    del order, ks, starts, gend

    pf0 = f0[paired]
    pf1 = f1[paired]
    target = np.concatenate([pf1, pf0])
    value = np.concatenate([pf0, pf1])
    when = np.concatenate([2 * s1, 2 * s1 + 1])
    o = np.lexsort((when, target))
    indices = value[o]
    indptr = np.zeros(m + 1, np.int64)
    np.cumsum(np.bincount(target, minlength=m), out=indptr[1:])
    return edge_map, _CsrAdjacency(indptr, indices)


def _weld_and_build(vertices: np.ndarray, faces: np.ndarray) -> _Mesh:
    """Step 1-3: vertex weld (eps=1e-4 quantization) + FaceInfo + edge map."""
    v = np.ascontiguousarray(vertices, dtype=np.float32)
    nv = v.shape[0]
    eps = 1e-4
    inv_eps = 1.0 / eps

    # --- Step 1: vertex weld via quantization ---
    rep_of_vertex = _weld_vertices(v, inv_eps)

    fi = rep_of_vertex[faces.astype(np.int64)]             # (M,3) uint32, welded

    mesh = _Mesh(v, fi)
    m = fi.shape[0]

    # --- Step 2: FaceInfo (normals + centroids) ---
    p0 = v[fi[:, 0].astype(np.int64)]
    p1 = v[fi[:, 1].astype(np.int64)]
    p2 = v[fi[:, 2].astype(np.int64)]
    e1 = p1 - p0
    e2 = p2 - p0
    cr = np.cross(e1, e2)
    L = np.linalg.norm(cr, axis=1)
    n = np.zeros_like(cr)
    nz = L > 0.0
    n[nz] = cr[nz] / L[nz, None]
    mesh.face_n = n.astype(np.float32)
    mesh.face_c = ((p0 + p1 + p2) / 3.0).astype(np.float32)
    mesh.face_area = (L * 0.5).astype(np.float32)
    mesh.patch_id = np.full(m, -1, dtype=np.int32)

    # --- Step 3: edge map + adjacency ---
    mesh.edge_faces, mesh.adj = _build_edge_map(fi, nv)
    return mesh


def _grow_patches(mesh: _Mesh) -> list[_Patch]:
    """Step 4-5: 2° region growing into flat patches, then per-patch stats."""
    m = mesh.fi.shape[0]
    face_n = mesh.face_n
    adj = mesh.adj
    if not isinstance(adj, _CsrAdjacency):
        adj = _CsrAdjacency.from_lists(adj)
    cos_grow = math.cos(2.0 * math.pi / 180.0)

    # The BFS runs on plain Python lists: numpy element access costs far more
    # than list access in a loop over every face. patch_id is written back to
    # mesh.patch_id when the BFS ends.
    #
    # Degenerate test: face_n is float32 and np.linalg.norm(axis=1) on it
    # returns float32, compared with 0.5 exactly as before.
    degenerate = (np.linalg.norm(face_n, axis=1) < 0.5).tolist()
    ptr = adj.indptr.tolist()
    nbr = adj.indices.tolist()
    patch_id = mesh.patch_id.tolist()

    # Growth test: the float32 dot n·seed >= cos(2°). It is first evaluated in
    # float64 from the same float32 components. The float32 result differs from
    # it by a few 1e-8 for unit normals, so outside a 1e-6 band around the
    # threshold both give the same answer. Inside the band the original float32
    # expression decides, so every decision is bit-identical to before.
    face_n64 = face_n.astype(np.float64).tolist()
    c32 = float(np.float32(cos_grow))
    grow_hi = c32 + 1e-6
    grow_lo = c32 - 1e-6

    patches: list[_Patch] = []
    next_id = 0

    from collections import deque
    for f0 in range(m):
        if patch_id[f0] != -1:
            continue
        if degenerate[f0]:
            patch_id[f0] = -2
            continue

        pid = next_id
        next_id += 1
        P = _Patch(id=pid)
        faces_of_patch = P.faces
        sx, sy, sz = face_n64[f0]
        # Seed components kept as numpy float32 scalars for the exact test, so
        # it stays in float32 end-to-end, matching _dot()'s multiply/add order
        # and precision exactly.
        n_seed = face_n[f0]
        sx32 = n_seed[0]; sy32 = n_seed[1]; sz32 = n_seed[2]

        q = deque()
        q.append(f0)
        patch_id[f0] = pid
        while q:
            fidx = q.popleft()
            faces_of_patch.append(fidx)
            for j in range(ptr[fidx], ptr[fidx + 1]):
                fn = nbr[j]
                if patch_id[fn] != -1:
                    continue
                if degenerate[fn]:
                    patch_id[fn] = -2
                    continue
                nx, ny, nz = face_n64[fn]
                d = nx * sx + ny * sy + nz * sz
                if d >= grow_hi:
                    grows = True
                elif d <= grow_lo:
                    grows = False
                else:
                    n = face_n[fn]
                    grows = bool(n[0] * sx32 + n[1] * sy32 + n[2] * sz32 >= cos_grow)
                if grows:
                    patch_id[fn] = pid
                    q.append(fn)
        patches.append(P)

    mesh.patch_id[:] = patch_id

    # --- Step 5: per-patch avgNormal / area / center ---
    # Every consumer of these fields (drill-candidate filtering, quasi-candidate
    # refinement) rejects patches with < 5 faces before reading .area/.avg_normal/
    # .center (via "len(P.faces) < 5 or ..." short-circuit), so patches below that
    # size are skipped here entirely and keep the _Patch dataclass defaults
    # (area=0.0, avg_normal=zeros, center=zeros). Area is reused from
    # mesh.face_area (already computed by _weld_and_build with the same formula)
    # instead of being recomputed per face. maxAngleDeg is no longer computed:
    # it has no reader (field kept on _Patch for compatibility, same as the
    # equivalent port in model_classifier.py's _DrillPatchInfo).
    face_area = mesh.face_area
    face_c = mesh.face_c
    for P in patches:
        if len(P.faces) < 5:
            continue
        fidx_arr = np.asarray(P.faces, dtype=np.int64)
        areas = face_area[fidx_arr].astype(np.float64)
        area_sum = float(areas.sum())
        P.area = area_sum
        if area_sum > 0.0:
            sum_n = (face_n[fidx_arr].astype(np.float64) * areas[:, None]).sum(axis=0)
            sum_c = (face_c[fidx_arr].astype(np.float64) * areas[:, None]).sum(axis=0)
            P.avg_normal = _normalize(sum_n.astype(np.float32))
            P.center = (sum_c / area_sum).astype(np.float32)

    return patches


def _patch_has_hole_by_scanlines(mesh: _Mesh, P: _Patch,
                                 ex: np.ndarray, ey: np.ndarray) -> bool:
    """Port of patch_has_hole_by_scanlines: 2D voxel rasterize + scan for a
    solid → empty → solid pattern (a hole) along rows and columns."""
    if not P.faces:
        return False

    v = mesh.v
    fi = mesh.fi
    origin = P.center

    def project_pos(vid: int) -> tuple:
        p = v[vid]
        qx = float(p[0]) - float(origin[0])
        qy = float(p[1]) - float(origin[1])
        qz = float(p[2]) - float(origin[2])
        u = qx * float(ex[0]) + qy * float(ex[1]) + qz * float(ex[2])
        vv = qx * float(ey[0]) + qy * float(ey[1]) + qz * float(ey[2])
        return u, vv

    umin = vmin = 1e30
    umax = vmax = -1e30
    for fidx in P.faces:
        for k in range(3):
            u, vv = project_pos(int(fi[fidx, k]))
            umin = min(umin, u); umax = max(umax, u)
            vmin = min(vmin, vv); vmax = max(vmax, vv)

    width = umax - umin
    height = vmax - vmin
    if not (width > 0.0 and height > 0.0):
        return False

    voxel = 0.3
    pad = voxel * 0.5
    u0 = umin - pad
    v0 = vmin - pad
    u1 = umax + pad
    v1 = vmax + pad
    nx = int(math.ceil((u1 - u0) / voxel))
    ny = int(math.ceil((v1 - v0) / voxel))
    if nx <= 0 or ny <= 0:
        return False

    occ = np.zeros((ny, nx), dtype=np.uint8)

    def point_in_tri_2d(px, py, ax, ay, bx, by, cx, cy) -> bool:
        v0x = bx - ax; v0y = by - ay
        v1x = cx - ax; v1y = cy - ay
        v2x = px - ax; v2y = py - ay
        dot00 = v0x * v0x + v0y * v0y
        dot01 = v0x * v1x + v0y * v1y
        dot02 = v0x * v2x + v0y * v2y
        dot11 = v1x * v1x + v1y * v1y
        dot12 = v1x * v2x + v1y * v2y
        denom = dot00 * dot11 - dot01 * dot01
        if abs(denom) < 1e-12:
            return False
        inv = 1.0 / denom
        uu = (dot11 * dot02 - dot01 * dot12) * inv
        vv = (dot00 * dot12 - dot01 * dot02) * inv
        eps = -1e-4
        return (uu >= eps) and (vv >= eps) and (uu + vv <= 1.0 - eps)

    # 1) rasterize each patch face into the grid
    for fidx in P.faces:
        u_a, v_a = project_pos(int(fi[fidx, 0]))
        u_b, v_b = project_pos(int(fi[fidx, 1]))
        u_c, v_c = project_pos(int(fi[fidx, 2]))

        tumin = min(u_a, u_b, u_c); tumax = max(u_a, u_b, u_c)
        tvmin = min(v_a, v_b, v_c); tvmax = max(v_a, v_b, v_c)

        ix0 = int(math.floor((tumin - u0) / voxel)) - 1
        ix1 = int(math.floor((tumax - u0) / voxel)) + 1
        iy0 = int(math.floor((tvmin - v0) / voxel)) - 1
        iy1 = int(math.floor((tvmax - v0) / voxel)) + 1
        if ix0 < 0: ix0 = 0
        if iy0 < 0: iy0 = 0
        if ix1 >= nx: ix1 = nx - 1
        if iy1 >= ny: iy1 = ny - 1

        for iy in range(iy0, iy1 + 1):
            for ix in range(ix0, ix1 + 1):
                if occ[iy, ix]:
                    continue
                x0 = u0 + ix * voxel
                y0 = v0 + iy * voxel
                x1 = x0 + voxel
                y1 = y0 + voxel
                xc = 0.5 * (x0 + x1)
                yc = 0.5 * (y0 + y1)
                if (point_in_tri_2d(x0, y0, u_a, v_a, u_b, v_b, u_c, v_c)
                        or point_in_tri_2d(x1, y0, u_a, v_a, u_b, v_b, u_c, v_c)
                        or point_in_tri_2d(x0, y1, u_a, v_a, u_b, v_b, u_c, v_c)
                        or point_in_tri_2d(x1, y1, u_a, v_a, u_b, v_b, u_c, v_c)
                        or point_in_tri_2d(xc, yc, u_a, v_a, u_b, v_b, u_c, v_c)):
                    occ[iy, ix] = 1

    # 2) scan: solid → empty(>=2.4mm) → solid, both side solids >= 0.6mm
    empty_min = 2.4
    solid_min = 0.6
    step = voxel

    def has_hole(horizontal: bool) -> bool:
        outer = ny if horizontal else nx
        inner = nx if horizontal else ny
        for line in range(outer):
            state = 0
            s1 = empty = s2 = 0.0
            for k in range(inner):
                solid = (occ[line, k] != 0) if horizontal else (occ[k, line] != 0)
                if solid:
                    if state == 0:
                        state = 1; s1 = step
                    elif state == 1:
                        s1 += step
                    elif state == 2:
                        state = 3; s2 = step
                    elif state == 3:
                        s2 += step
                else:
                    if state == 1:
                        state = 2; empty = step
                    elif state == 2:
                        empty += step
                    elif state == 3:
                        if empty >= empty_min and s1 >= solid_min and s2 >= solid_min:
                            return True
                        state = 0; s1 = empty = s2 = 0.0
                if state == 3 and empty >= empty_min and s1 >= solid_min and s2 >= solid_min:
                    return True
            if state == 3 and empty >= empty_min and s1 >= solid_min and s2 >= solid_min:
                return True
        return False

    return has_hole(True) or has_hole(False)


def _is_drill_patch_by_edges(mesh: _Mesh, P: _Patch, ignore_angle: bool = False,
                             has_hole: bool = False) -> bool:
    """Port of isDrillPatchByEdges (stage 2).

    has_hole: the caller has already run the scanline test on this patch and it
    passed, so it is not run a second time.
    """
    if len(P.faces) < 5 or P.area <= 0.0:
        return False

    n_patch = _normalize(P.avg_normal)
    if _norm(n_patch) < 0.5:
        return False

    ex, ey = _build_orthonormal_basis(n_patch)
    v = mesh.v
    fi = mesh.fi
    center = P.center

    def project_to_plane(vid: int) -> tuple:
        p = v[vid]
        qx = float(p[0]) - float(center[0])
        qy = float(p[1]) - float(center[1])
        qz = float(p[2]) - float(center[2])
        u = qx * float(ex[0]) + qy * float(ex[1]) + qz * float(ex[2])
        vv = qx * float(ey[0]) + qy * float(ey[1]) + qz * float(ey[2])
        return u, vv

    # overall patch extent filter, measured along the patch's PRINCIPAL AXES
    # (PCA) rather than a fixed-axis bbox — otherwise a tilted long strip gets
    # framed as nearly square and slips past the long/short-ratio check below.
    vids2d = np.unique(fi[np.asarray(P.faces, dtype=np.int64)].reshape(-1).astype(np.int64))
    if vids2d.shape[0] < 3:
        return False
    # Batched plane projection (replaces a per-vertex project_to_plane() loop):
    # same double-precision arithmetic as project_to_plane() (q and the basis
    # vectors are cast to float64 before the matmul), just vectorized.
    q = v[vids2d].astype(np.float64) - center.astype(np.float64)
    pts2d = np.column_stack([q @ ex.astype(np.float64), q @ ey.astype(np.float64)])
    centered = pts2d - pts2d.mean(axis=0)
    # principal axes of the projected point cloud — direct 2x2 covariance via
    # dot products (ddof=1, matching np.cov's default) instead of np.cov,
    # avoiding its broadcasting/masked-array overhead for this fixed 2D case.
    cx = centered[:, 0]; cy = centered[:, 1]
    denom = centered.shape[0] - 1
    cxx = np.dot(cx, cx) / denom
    cxy = np.dot(cx, cy) / denom
    cyy = np.dot(cy, cy) / denom
    _eigvals, eigvecs = np.linalg.eigh(np.array([[cxx, cxy], [cxy, cyy]]))
    proj = centered @ eigvecs            # coords along the two principal axes
    extents = proj.max(axis=0) - proj.min(axis=0)
    long_edge = float(extents.max())   # PCA major-axis extent ≈ ring outer diameter
    short_edge = float(extents.min())
    if not (long_edge > 0.0 and short_edge > 0.0):
        return False
    # stage 2: outer diameter must match the standard drill-hole size
    if long_edge < RING_OUTER_DIAM_MIN or long_edge > RING_OUTER_DIAM_MAX:
        return False
    # stage 1: a true ring / C-shape is ~circular (aspect ≈ 1); reject slabs
    if long_edge > RING_MAX_ASPECT * short_edge:
        return False

    if not has_hole and not _patch_has_hole_by_scanlines(mesh, P, ex, ey):
        return False

    # collect "connection edges" between patch and ~perpendicular hole walls
    cos_perp = math.cos(87.0 * 3.14159265 / 180.0)
    conn_edges: list[tuple] = []
    umin = vmin = 1e30
    umax = vmax = -1e30
    edge_faces = mesh.edge_faces
    face_n = mesh.face_n
    patch_id = mesh.patch_id

    for fidx in P.faces:
        a0, a1, a2 = int(fi[fidx, 0]), int(fi[fidx, 1]), int(fi[fidx, 2])
        for (a, b) in ((a0, a1), (a1, a2), (a2, a0)):
            key = (a, b) if a < b else (b, a)
            ef = edge_faces.get(key)
            if ef is None:
                continue
            if ef[0] == fidx:
                other = ef[1]
            elif ef[1] == fidx:
                other = ef[0]
            else:
                continue
            if other < 0:
                continue
            if patch_id[other] == P.id:
                continue
            n_wall = face_n[other]
            lw = _norm(n_wall)
            if lw < 0.5:
                continue
            n_wall = n_wall / lw
            d = abs(_dot(n_wall, n_patch))
            if d > cos_perp:
                continue  # not a ~90° wall
            conn_edges.append((a, b))
            ua, va = project_to_plane(a)
            ub, vb = project_to_plane(b)
            umin = min(umin, ua, ub); umax = max(umax, ua, ub)
            vmin = min(vmin, va, vb); vmax = max(vmax, va, vb)

    if len(conn_edges) < 4:
        return False

    min_diameter = 3.0
    max_diameter = 35.0
    dx = umax - umin
    dy = vmax - vmin
    if dx <= 0.0 or dy <= 0.0:
        return False
    minD = min(dx, dy)
    maxD = max(dx, dy)
    if minD < min_diameter or maxD > max_diameter:
        return False

    if ignore_angle:
        return True  # quasi-candidate: passed shape/size/hole/wall, skip 220° gate

    # walk edge chains; accumulate turning angle; >= 220° → drill end face
    angle_threshold = 220.0 * 3.14159265 / 180.0
    n_edges = len(conn_edges)
    edge_used = [False] * n_edges

    for start in range(n_edges):
        if edge_used[start]:
            continue
        v0 = conn_edges[start][0]
        v1 = conn_edges[start][1]
        seq = [v0, v1]
        edge_used[start] = True

        # forward from v1
        cur = v1
        while True:
            nxt = None
            nxt_idx = -1
            for ei in range(n_edges):
                if edge_used[ei]:
                    continue
                e = conn_edges[ei]
                if e[0] == cur:
                    nxt = e[1]; nxt_idx = ei; break
                if e[1] == cur:
                    nxt = e[0]; nxt_idx = ei; break
            if nxt_idx == -1:
                break
            edge_used[nxt_idx] = True
            seq.append(nxt)
            cur = nxt
            if cur == v0:
                break

        # backward from v0
        cur = v0
        while True:
            prv = None
            prv_idx = -1
            for ei in range(n_edges):
                if edge_used[ei]:
                    continue
                e = conn_edges[ei]
                if e[0] == cur:
                    prv = e[1]; prv_idx = ei; break
                if e[1] == cur:
                    prv = e[0]; prv_idx = ei; break
            if prv_idx == -1:
                break
            edge_used[prv_idx] = True
            seq.insert(0, prv)
            cur = prv

        if len(seq) < 3:
            continue

        accum = 0.0
        for i in range(len(seq) - 2):
            p0u, p0v = project_to_plane(seq[i])
            p1u, p1v = project_to_plane(seq[i + 1])
            p2u, p2v = project_to_plane(seq[i + 2])
            t0x, t0y = p1u - p0u, p1v - p0v
            t1x, t1y = p2u - p1u, p2v - p1v
            len0 = math.sqrt(t0x * t0x + t0y * t0y)
            len1 = math.sqrt(t1x * t1x + t1y * t1y)
            if len0 < 1e-4 or len1 < 1e-4:
                continue
            t0x /= len0; t0y /= len0
            t1x /= len1; t1y /= len1
            d = _clampf(t0x * t1x + t0y * t1y, -1.0, 1.0)
            accum += math.acos(d)

        if accum >= angle_threshold:
            return True

    return False


def _pick_best_drill_patch_stage3(drill_patches: list[_Patch]):
    """Port of pick_best_drill_patch_stage3: choose the patch whose normal best
    agrees (positive dot) with all other drill patches."""
    if not drill_patches:
        return None
    best = None
    best_score = -1e30
    m = len(drill_patches)
    for i in range(m):
        Pi = drill_patches[i]
        ni = _normalize(Pi.avg_normal)
        if _norm(ni) < 1e-6:
            continue
        score = 0.0
        for j in range(m):
            Pj = drill_patches[j]
            nj = _normalize(Pj.avg_normal)
            if _norm(nj) < 1e-6:
                continue
            d = float(ni[0] * nj[0] + ni[1] * nj[1] + ni[2] * nj[2])
            if d < 0.0:
                d = 0.0
            score += d
        if score > best_score:
            best_score = score
            best = Pi
    return best


# ======================== 入口端判別 (解兩端平手) ========================
#
# 已鎖定目標導孔 (best drill patch) 後，剩下的只是「軸的哪一端朝下」。導孔內
# 部不是單純圓筒，而是有階梯狀結構，這些階梯「踏面」幾乎都朝向入口那一側。
# 策略：
#   1. 以導孔軸為中心軸取一個圓柱範圍 (半徑 ≈ 孔半徑 × 1.5)
#   2. 排除「兩端被偵測到的端面平台」本身 (所有 drill patch 的面) —— 它們對稱
#      會互相抵消，無法分辨入口
#   3. 只統計圓柱內、法向接近 ±軸 (夾角 < tol) 的「內部踏面」，面積加權
#   4. 朝 +軸 / -軸 哪邊踏面面積多，那一側就是入口 → 該方向朝下 (-Z)


def _choose_entrance_direction(mesh: _Mesh, drill_patches: list, best: _Patch):
    """Return (entrance_dir, plus_area, minus_area).

    entrance_dir is ±best.avg_normal — the drill entrance side, which should be
    rotated to face -Z (down).
    """
    axis = _normalize(best.avg_normal)
    ax = axis.astype(np.float64)
    center = best.center.astype(np.float64)

    fi = mesh.fi
    # estimate hole radius from the chosen end-face patch (max radial distance)
    vids = np.unique(fi[np.asarray(best.faces, dtype=np.int64)].reshape(-1).astype(np.int64))
    pts = mesh.v[vids].astype(np.float64)
    dd = pts - center
    along_v = dd @ ax
    perp_v = dd - along_v[:, None] * ax
    R = float(np.linalg.norm(perp_v, axis=1).max()) if len(vids) else 0.0
    if R <= 0.0:
        return axis, 0.0, 0.0

    cyl_radius = R * 1.5
    axial_limit = R * 6.0
    cos_tol = math.cos(25.0 * math.pi / 180.0)  # 法向需接近 ±軸 (±25°)

    m = fi.shape[0]
    # 排除兩端端面平台：所有被偵測為 drill patch 的面
    drill_mask = np.zeros(m, dtype=bool)
    drill_faces: list[int] = []
    for P in drill_patches:
        drill_faces.extend(P.faces)
    if drill_faces:
        drill_mask[np.asarray(drill_faces, dtype=np.int64)] = True

    fc = mesh.face_c.astype(np.float64)
    fn = mesh.face_n.astype(np.float64)
    d = fc - center
    along = d @ ax
    perp = d - along[:, None] * ax
    radial = np.linalg.norm(perp, axis=1)
    dotn = fn @ ax

    sel = ((~drill_mask)
           & (radial < cyl_radius)
           & (np.abs(along) < axial_limit)
           & (np.abs(dotn) > cos_tol))

    areas = mesh.face_area
    plus = float(areas[sel & (dotn > 0.0)].sum())    # 踏面朝 +軸
    minus = float(areas[sel & (dotn < 0.0)].sum())   # 踏面朝 -軸

    # 踏面朝向多的那一側 = 入口
    entrance = axis if plus >= minus else (-axis).astype(np.float32)
    step_faces = np.where(sel)[0].tolist()
    return entrance, plus, minus, step_faces


def _find_guide_direction(vertices: np.ndarray, faces: np.ndarray,
                          debug: bool = False) -> _GuideResult:
    """Port of find_guide_direction."""
    res = _GuideResult()
    if vertices is None or faces is None or len(vertices) == 0 or len(faces) == 0:
        return res

    mesh = _weld_and_build(vertices, faces)
    if mesh.fi.shape[0] == 0:
        return res
    res.mesh = mesh

    patches = _grow_patches(mesh)
    if not patches:
        res.found = True
        res.dir = np.array([0, 0, 1], dtype=np.float32)
        return res

    drill_patches: list[_Patch] = []
    for P in patches:
        if len(P.faces) < 5 or P.area <= 0.0:
            continue
        if not _is_drill_patch_by_edges(mesh, P):
            continue
        drill_patches.append(P)

    # one cylinder per through-hole (pair the two detected end faces)
    res.cylinders = _build_drill_cylinders(mesh, drill_patches)

    if debug:
        print(f"[surg] patches={len(patches)} drill_candidates={len(drill_patches)}")
        for P in drill_patches:
            n = P.avg_normal
            c = P.center
            print(f"  drill patch id={P.id} faces={len(P.faces)} area={P.area:.3f} "
                  f"n=({n[0]:.4f},{n[1]:.4f},{n[2]:.4f}) "
                  f"center=({c[0]:.2f},{c[1]:.2f},{c[2]:.2f})")

    if not drill_patches:
        # Last resort: no drill hole detected. Orient so the tooth-fitting
        # (concave) side faces up — entrance(down) = opposite of that.
        up = _concave_up_direction(mesh)
        if up is not None:
            refined = _refine_up_with_quasi_candidates(mesh, patches, up)
            res.found = True
            res.dir = _normalize(-refined)   # entrance(down) = opposite of up
            if debug:
                snapped = not np.allclose(refined, up)
                print(f"[surg] FALLBACK: concave-up=({up[0]:.3f},{up[1]:.3f},{up[2]:.3f}) "
                      f"{'snapped to quasi-candidate ' if snapped else ''}"
                      f"-> up=({refined[0]:.3f},{refined[1]:.3f},{refined[2]:.3f})")
        return res

    best = _pick_best_drill_patch_stage3(drill_patches)
    if best is None:
        return res

    res.found = True
    res.decision_faces = list(best.faces)
    # other drill candidates (not chosen) — for debug highlighting
    other_faces: list = []
    for P in drill_patches:
        if P is not best:
            other_faces.extend(P.faces)
    res.candidate_faces = other_faces

    # Decide which end faces DOWN by voting the tooth-fitting-side concave-face
    # normals along the drill axis (bore-internal concavities excluded via the
    # cylinders). Tooth-fitting concavities point out toward the teeth = the
    # up-facing end; the entrance (down) is the opposite end.
    res.dir = _normalize(_entrance_dir_by_concave(mesh, best, res.cylinders, debug))

    if debug:
        n = res.dir
        print(f"[surg] chosen drill patch id={best.id} "
              f"dir=({n[0]:.4f},{n[1]:.4f},{n[2]:.4f})")
    return res


# --------------------------------------------------------------------------- #
#  Concave-face detection (debug: tooth-fitting side has many local concavities) #
# --------------------------------------------------------------------------- #


def _patch_outer_diam(mesh: _Mesh, P: _Patch) -> float:
    """Outer diameter of a patch = PCA major-axis extent of its projected points."""
    axis = _normalize(P.avg_normal)
    ex, ey = _build_orthonormal_basis(axis)
    fi = mesh.fi
    c = P.center.astype(np.float64)
    vids = np.unique(fi[np.asarray(P.faces, dtype=np.int64)].reshape(-1).astype(np.int64))
    pts = mesh.v[vids].astype(np.float64) - c
    p2 = np.stack([pts @ ex.astype(np.float64), pts @ ey.astype(np.float64)], axis=1)
    p2 -= p2.mean(axis=0)
    _ev, vec = np.linalg.eigh(np.cov(p2.T))
    pr = p2 @ vec
    ext = pr.max(axis=0) - pr.min(axis=0)
    return float(ext.max())


def _drill_axis_for_keepout(mesh: _Mesh, candidates: list, tolerance: float):
    """The guide's own drill direction, for a guide that may stand at any angle.

    Args:
        mesh: the welded mesh the candidates were grown on
        candidates: patches that passed the size, aspect and scanline tests
        tolerance: how nearly two normals must agree to share a direction, as
            the absolute dot product

    Returns:
        ``(axis, source)``. Only the line matters, not which end is which.

        ``"edges"``: the end face the orientation path would settle on.

        ``"area_vote"``: no candidate passed that path's edge test, so the
        direction that the most end-face area agrees on is taken. The edge test
        can fail for a sound hole: an opening onto a slot never turns the 220
        degrees it asks for, and it measures the rim along axes that turn with
        the model, so one guide's rim read 5.35mm upright and 2.94mm tilted
        against a 3.0mm minimum.

        ``"none"``: there is no candidate, hence no hole and no axis.
    """
    if not candidates:
        return None, "none"

    # The candidates have been through the scanlines already.
    passed = [P for P in candidates if _is_drill_patch_by_edges(mesh, P, has_hole=True)]
    best = _pick_best_drill_patch_stage3(passed)
    if best is not None:
        return _normalize(best.avg_normal), "edges"

    normals = np.array([_normalize(P.avg_normal) for P in candidates], dtype=np.float64)
    areas = np.array([P.area for P in candidates], dtype=np.float64)
    votes = (np.abs(normals @ normals.T) >= tolerance) @ areas
    return normals[int(np.argmax(votes))], "area_vote"


def find_drill_cylinders_for_keepout(
    vertices: np.ndarray,
    faces: np.ndarray,
    axis_tolerance: float = 0.9,
) -> tuple:
    """Every drill-hole end face, for keeping supports out of the holes.

    NOT the orientation path, and it must not become one. Orientation needs the
    ONE end face that defines the drill direction, and
    ``_is_drill_patch_by_edges`` earns that by also demanding connection edges
    onto perpendicular hole walls - a test that a guide whose hole opens onto a
    slot can fail. Measured on one stent: three patches pass the scanline test
    (so all three genuinely have a hole in them), two of them pointing straight
    down with aspect ratios of 1.01 and 1.04, and only one survives that last
    stage. The other is the second drill hole, and supports were landing on its
    rim because nothing downstream knew it was there.

    So for the keep-out the test stops at the scanline stage - "this patch has a
    hole in it" - and adds one condition of its own instead: the patch must face
    along Z, or along the guide's own drill direction. That is what rejects the
    third of those three, whose normal was [0.48, -0.88, 0.03].

    Z alone is not enough. Auto-orientation stands the holes up, but the user
    can turn the guide by hand before growing supports, and past about 26
    degrees every hole was missed and supports grew inside it. The drill
    direction turns with the model, so it holds at any angle. Z is kept beside
    it so that whatever was found by Z is still found.

    Args:
        vertices: (N,3) model vertices, in the frame the supports are grown in
        faces: (M,3) triangle indices
        axis_tolerance: how nearly the end face must point along Z or along the
            drill direction, as the absolute dot product

    Returns:
        ``(cylinders, axis_source)``. The cylinders are ``{center, axis, radius,
        length}`` per end face, the same loose search envelopes
        ``_build_drill_cylinders`` gives the orientation path. For the source,
        see ``_drill_axis_for_keepout``.
    """
    mesh = _weld_and_build(np.asarray(vertices, np.float32), np.asarray(faces, np.uint32))

    # Every patch with a hole in it, whichever way it faces: the drill direction
    # has to be read off these before any of them can be judged by it.
    candidates: list[_Patch] = []
    for P in _grow_patches(mesh):
        if len(P.faces) < 5 or P.area <= 0.0:
            continue
        n = _normalize(P.avg_normal)
        if _norm(n) < 0.5:
            continue
        ex, ey = _build_orthonormal_basis(n)
        vids = np.unique(mesh.fi[np.asarray(P.faces, dtype=np.int64)].reshape(-1).astype(np.int64))
        if vids.shape[0] < 3:
            continue
        q = mesh.v[vids] - np.asarray(P.center, dtype=np.float64)
        pts = np.column_stack([q @ np.asarray(ex, np.float64), q @ np.asarray(ey, np.float64)])
        centred = pts - pts.mean(axis=0)
        _vals, vecs = np.linalg.eigh(np.cov(centred.T))
        extents = (centred @ vecs).max(axis=0) - (centred @ vecs).min(axis=0)
        long_edge, short_edge = float(extents.max()), float(extents.min())
        if not (long_edge > 0.0 and short_edge > 0.0):
            continue
        if long_edge < RING_OUTER_DIAM_MIN or long_edge > RING_OUTER_DIAM_MAX:
            continue
        if long_edge > RING_MAX_ASPECT * short_edge:
            continue
        if not _patch_has_hole_by_scanlines(mesh, P, ex, ey):
            continue
        candidates.append(P)

    axis, source = _drill_axis_for_keepout(mesh, candidates, axis_tolerance)
    found = []
    for P in candidates:
        n = _normalize(P.avg_normal)
        if abs(float(n[2])) >= axis_tolerance or abs(float(n @ axis)) >= axis_tolerance:
            found.append(P)
    return _build_drill_cylinders(mesh, found), source


def drill_cylinders_for_keepout(
    vertices: np.ndarray,
    faces: np.ndarray,
    axis_tolerance: float = 0.9,
) -> list:
    """The cylinders of ``find_drill_cylinders_for_keepout``, without the source."""
    return find_drill_cylinders_for_keepout(vertices, faces, axis_tolerance)[0]


def _build_drill_cylinders(mesh: _Mesh, drill_patches: list) -> list:
    """One cylinder per detected candidate end face (no pairing).

    axis = end-face normal, radius = outer Ø / 2, center = face center. The
    frontend extends each cylinder both ways along the axis to envelop the bore;
    overlapping cylinders (e.g. from the two ends of the same hole) are fine."""
    out = []
    for P in drill_patches:
        ax = _normalize(P.avg_normal)
        r = _patch_outer_diam(mesh, P) / 2.0
        out.append({
            "center": [float(x) for x in P.center],
            "axis": [float(ax[0]), float(ax[1]), float(ax[2])],
            "radius": float(r),
            "length": float(max(r * 10.0, 40.0)),  # both-ways extent (envelops bore)
        })
    return out


def detect_concave_faces(mesh: _Mesh, cylinders: list = None,
                         ratio_thresh: float = 0.55) -> list:
    """Faces sitting in a local concavity: most neighbours lie on the front
    (+normal) side of the face. These cluster on the tooth-fitting side of a
    surgical guide (the side that hugs the teeth).

    If ``cylinders`` is given, faces whose center falls inside any drill-hole
    cylinder are excluded — bore-wall step concavities must not pollute the
    tooth-fitting-side signal. Returns triangle indices.

    Interior edges are processed in fixed 16K-edge batches rather than as
    one edge at a time or as a single model-wide batch: per-batch face-
    index/center/normal/dot temporaries are released before the next batch
    starts, so working memory is bounded by the chunk size instead of
    growing with the model's total edge count. Math and accumulation
    semantics are unchanged from a plain per-edge loop — float64 throughout,
    an explicit 3-component dot product (no reduction that could reorder
    the sum), the same `> 1e-6` test, and each side's vote decided
    independently from its own face normal; `votes`/`total` are persisted
    across all batches, so a face whose incident edges land in different
    batches still accumulates exactly as if processed in one pass.
    """
    fc = mesh.face_c.astype(np.float64)
    fn = mesh.face_n.astype(np.float64)
    m = mesh.fi.shape[0]
    votes = np.zeros(m, dtype=np.float64)
    total = np.zeros(m, dtype=np.float64)

    chunk_edges = 16384

    def _accumulate_chunk(f0_list, f1_list):
        f0_arr = np.asarray(f0_list, dtype=np.int64)
        f1_arr = np.asarray(f1_list, dtype=np.int64)

        fc0 = fc[f0_arr]
        fc1 = fc[f1_arr]
        dx = fc1[:, 0] - fc0[:, 0]
        dy = fc1[:, 1] - fc0[:, 1]
        dz = fc1[:, 2] - fc0[:, 2]

        fn0 = fn[f0_arr]
        fn1 = fn[f1_arr]
        dot0 = dx * fn0[:, 0] + dy * fn0[:, 1] + dz * fn0[:, 2]
        dot1 = (-dx) * fn1[:, 0] + (-dy) * fn1[:, 1] + (-dz) * fn1[:, 2]

        mask0 = (dot0 > 1e-6).astype(np.float64)
        mask1 = (dot1 > 1e-6).astype(np.float64)

        np.add.at(total, f0_arr, 1.0)
        np.add.at(total, f1_arr, 1.0)
        np.add.at(votes, f0_arr, mask0)
        np.add.at(votes, f1_arr, mask1)

    buf_f0: list = []
    buf_f1: list = []
    for (f0, f1) in mesh.edge_faces.values():
        if f1 < 0:
            continue
        buf_f0.append(f0)
        buf_f1.append(f1)
        if len(buf_f0) >= chunk_edges:
            _accumulate_chunk(buf_f0, buf_f1)
            buf_f0 = []
            buf_f1 = []
    if buf_f0:
        _accumulate_chunk(buf_f0, buf_f1)

    with np.errstate(invalid="ignore", divide="ignore"):
        ratio = np.where(total > 0, votes / total, 0.0)
    concave = np.where(ratio >= ratio_thresh)[0]

    if cylinders:
        cc = fc[concave]
        inside = np.zeros(concave.shape[0], dtype=bool)
        for cyl in cylinders:
            c = np.asarray(cyl["center"], dtype=np.float64)
            a = np.asarray(cyl["axis"], dtype=np.float64)
            r = float(cyl["radius"])
            half = float(cyl.get("length", r * 10.0)) / 2.0
            d = cc - c
            along = d @ a
            radial = np.linalg.norm(d - along[:, None] * a, axis=1)
            inside |= (np.abs(along) <= half) & (radial <= r)
        concave = concave[~inside]

    return concave.tolist()


def _entrance_dir_by_concave(mesh: _Mesh, best: _Patch, cylinders: list,
                            debug: bool = False) -> np.ndarray:
    """Decide which end of the drill axis faces DOWN, by voting the
    tooth-fitting-side concave-face normals along the axis.

    Tooth-fitting concavities (bore-internal ones excluded via ``cylinders``)
    point out toward the teeth = the up-facing end. The area-weighted sum of
    (concave normal · axis) tells which end the teeth are on; the entrance
    (down) is the opposite end. Returns the direction to align to -Z (down)."""
    axis = _normalize(best.avg_normal)
    concave = detect_concave_faces(mesh, cylinders)
    if not concave:
        return axis
    idx = np.asarray(concave, dtype=np.int64)
    n = mesh.face_n[idx].astype(np.float64)
    area = mesh.face_area[idx].astype(np.float64)
    a = axis.astype(np.float64)
    vote = float(np.sum((n @ a) * area))
    if debug:
        end = "-axis" if vote > 0 else "+axis"
        print(f"[surg] concave normal vote along axis = {vote:.2f} -> entrance(down) = {end}")
    # vote>0: concave normals lean toward +axis → teeth up at +axis → entrance
    #         (down) = -axis. vote<0 → entrance = +axis.
    return (-axis).astype(np.float32) if vote > 0 else axis


def _concave_up_direction(mesh: _Mesh) -> "np.ndarray | None":
    """Last-resort orientation when no drill hole is found: the area-weighted
    average of ALL concave-face normals points toward the tooth-fitting side
    (the up-facing side). Returns that up direction, or None if no concavities.
    No cylinder exclusion here (there is no detected hole to exclude)."""
    concave = detect_concave_faces(mesh)
    if not concave:
        return None
    idx = np.asarray(concave, dtype=np.int64)
    n = mesh.face_n[idx].astype(np.float64)
    area = mesh.face_area[idx].astype(np.float64)
    s = (n * area[:, None]).sum(axis=0)
    nn = float(np.linalg.norm(s))
    if nn < 1e-9:
        return None
    return (s / nn).astype(np.float32)


def _refine_up_with_quasi_candidates(mesh: _Mesh, patches: list,
                                     up: np.ndarray) -> np.ndarray:
    """Snap the fallback up-direction to the nearest *quasi-candidate* plane.

    Quasi-candidates pass the drill shape/size/hole/wall gates but were rejected
    only by the 220° turning-angle test (e.g. holes whose rim mesh is broken).
    If one's normal is within 30° of the concave-vote ``up``, use that plane's
    normal (it's a real hole rim → more precise than the rough concave average).
    Otherwise keep ``up``."""
    cos30 = math.cos(30.0 * math.pi / 180.0)
    up64 = up.astype(np.float64)
    best_n = None
    best_abs = cos30
    for P in patches:
        if len(P.faces) < 5 or P.area <= 0.0:
            continue
        if not _is_drill_patch_by_edges(mesh, P, ignore_angle=True):
            continue
        n = _normalize(P.avg_normal).astype(np.float64)
        d = float(n @ up64)
        if abs(d) > best_abs:
            best_abs = abs(d)
            best_n = n if d > 0 else -n   # take the side facing up
    return best_n.astype(np.float32) if best_n is not None else up


# --------------------------------------------------------------------------- #
#  Public entry                                                                #
# --------------------------------------------------------------------------- #


def compute_auto_orientation_surg_guide(vertices: np.ndarray,
                                        faces: np.ndarray,
                                        debug: bool = False) -> list:
    """Compute surgical-guide auto-orientation Euler angles.

    Parameters
    ----------
    vertices : (N,3) array-like of float — model vertices (local space).
    faces    : (M,3) array-like of int   — triangle vertex indices.
    debug    : if True, print detected drill patches and the chosen direction.

    Returns
    -------
    [rx, ry, rz] : list of 3 floats (radians), to be applied with Euler
    order 'ZYX'. Returns [0,0,0] when no drill end face is found (no rotation),
    mirroring the C++ fallback.
    """
    return compute_auto_orientation_surg_guide_detail(vertices, faces, debug)["rotation_rad"]


def compute_auto_orientation_surg_guide_detail(vertices: np.ndarray,
                                               faces: np.ndarray,
                                               debug: bool = False,
                                               with_concave: bool = False) -> dict:
    """Same as :func:`compute_auto_orientation_surg_guide` but also returns the
    triangle indices used for debug visualization.

    Returns
    -------
    {
        "rotation_rad": [rx, ry, rz],     # radians, apply with Euler order 'ZYX'
        "decision_faces": [int, ...],      # chosen drill end-face patch triangles
        "step_faces": [int, ...],          # internal step faces (tiebreak only)
        "found": bool,                     # False: no drill axis, rotation is a plain 0
    }
    Triangle indices are into the input ``faces`` array.
    """
    v = np.ascontiguousarray(vertices, dtype=np.float32)
    f = np.ascontiguousarray(faces, dtype=np.uint32)
    if v.ndim != 2 or v.shape[1] != 3:
        raise ValueError("vertices must be (N,3)")
    if f.ndim != 2 or f.shape[1] != 3:
        raise ValueError("faces must be (M,3)")

    r = _find_guide_direction(v, f, debug=debug)
    concave = (detect_concave_faces(r.mesh, r.cylinders)
               if with_concave and r.mesh is not None else [])
    if not r.found:
        return {"found": False, "rotation_rad": [0.0, 0.0, 0.0], "decision_faces": [],
                "step_faces": [], "candidate_faces": [], "concave_faces": concave,
                "cylinders": r.cylinders}

    # drill direction aligned to -Z (entrance facing down)
    out = _normal_to_euler_xyz_align_to_minus_z(r.dir)
    return {
        "found": True,
        "rotation_rad": [float(out[0]), float(out[1]), float(out[2])],
        "decision_faces": [int(x) for x in r.decision_faces],
        "step_faces": [int(x) for x in r.step_faces],
        "candidate_faces": [int(x) for x in r.candidate_faces],
        "concave_faces": concave,
        "cylinders": r.cylinders,
    }


# --------------------------------------------------------------------------- #
#  CLI: run against an STL and print the detected orientation                  #
# --------------------------------------------------------------------------- #

if __name__ == "__main__":
    import sys
    import trimesh

    if len(sys.argv) < 2:
        print("usage: python -m agent.auto_orient_surg_guide <model.stl>")
        sys.exit(1)

    path = sys.argv[1]
    mesh = trimesh.load(path)
    if isinstance(mesh, trimesh.Scene):
        mesh = trimesh.util.concatenate(mesh.dump())

    verts = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.uint32)
    print(f"loaded {path}: {len(verts)} verts, {len(faces)} faces")

    rad = compute_auto_orientation_surg_guide(verts, faces, debug=True)
    deg = [r * 180.0 / math.pi for r in rad]
    print(f"rotation_rad = {rad}")
    print(f"rotation_deg = {deg}")
