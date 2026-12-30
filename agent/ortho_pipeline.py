"""
Consolidated server-side ortho processing pipeline.

Runs the full orthodontic auto-processing pipeline in a single server-side job:
  1. Generate hollow (slicing engine CLI)
  2. Extend bottom vertices
  3. Align hollow to input model
  4. Generate hex grid (raycast against aligned hollow)
  5. Generate drain holes (hex wall edge cylinders)
  6. Generate side wall drains (2D cross-section approach)
  7. Boolean union(hex_grid, drain_holes)
  8. Flip hollow normals -> Boolean intersection(flipped, step7)
  9. Boolean union(side_wall_drains, step8)
 10. Boolean difference(input_model, step9) -> ortho_result.stl

This eliminates 15+ HTTP round-trips and ~43MB of transfer, replacing them
with a single upload (~2MB) and download (~3.7MB).
"""

import asyncio
import json
import logging
import math
import os
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import trimesh

from .base_chamfer import chamfer_existing_base, detect_base_chamfer, wall_can_take_chamfer
from .compute_process import run_in_process
from .engine_job_queue import serialized_engine_job
from .errors import ProcessingError
from .jobs import exception_text, failure_record, get_job_dir, write_job_status
from .models import BooleanOperation, JobStatus, SLAConfig
from .sla_operations import (
    EngineTimeoutError,
    boolean_meshes,
    compute_hex_grid_layout,
    generate_drain_holes,
    generate_hex_grid,
    generate_hollow,
    hollow_failure_code,
    load_trimesh,
    time_limit,
)
from .config import engines_read_tables
from .stl_io import INDEXED_SUFFIX, backend_copy, write_indexed_mesh

logger = logging.getLogger(__name__)


# =============================================================================
# 2D Geometry Utilities (ported from geoUtils.js)
# =============================================================================

def poly_area_2d(poly: np.ndarray) -> float:
    """
    Compute signed area of a 2D polygon using the Shoelace formula.

    Args:
        poly: Nx2 numpy array of 2D points

    Returns:
        Signed area (positive = CCW, negative = CW)
    """
    n = len(poly)
    if n < 3:
        return 0.0
    x = poly[:, 0]
    y = poly[:, 1]
    return float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y) / 2.0)


def point_in_polygon_2d(poly: np.ndarray, px: float, py: float) -> bool:
    """
    Test if a point is inside a 2D polygon using ray casting.

    Vectorized over polygon edges (NumPy elementwise ops replace the
    per-edge Python loop) -- same parity-toggle ray-casting test as before,
    evaluated for all edges at once. Each edge's crossing condition and
    x-intercept are computed independently of every other edge, so this is
    a mathematically exact reformulation (sequential XOR-toggle == parity of
    the true-count) with no floating-point reordering relative to the
    scalar version.

    Args:
        poly: Nx2 numpy array of 2D points
        px, py: Test point coordinates

    Returns:
        True if point is inside
    """
    x = poly[:, 0]
    y = poly[:, 1]
    xj = np.roll(x, 1)
    yj = np.roll(y, 1)
    crosses = (y > py) != (yj > py)
    # crosses[i] True implies y[i] != yj[i] (same value can't straddle py on
    # both sides), so the divisor below is never 0 where it's actually used;
    # substitute a dummy 1.0 divisor elsewhere so no edge -- horizontal or
    # otherwise -- ever hits an actual 0/0 division.
    denom = np.where(crosses, yj - y, 1.0)
    xints = (xj - x) * (py - y) / denom + x
    hits = crosses & (px < xints)
    return bool(np.count_nonzero(hits) % 2)


def ray_seg_intersect_2d(
    ox: float, oy: float, dx: float, dy: float,
    ax: float, ay: float, bx: float, by: float,
) -> Optional[float]:
    """
    2D ray-segment intersection test.

    Args:
        ox, oy: Ray origin
        dx, dy: Ray direction (not necessarily normalized)
        ax, ay: Segment start
        bx, by: Segment end

    Returns:
        Parameter t along ray, or None if no intersection
    """
    ex = bx - ax
    ey = by - ay
    denom = dx * ey - dy * ex
    if abs(denom) < 1e-12:
        return None
    t = ((ax - ox) * ey - (ay - oy) * ex) / denom
    u = ((ax - ox) * dy - (ay - oy) * dx) / denom
    if 0 <= u <= 1 and t >= 0:
        return t
    return None


def _ray_polygon_nearest_hit_t(
    ox: float, oy: float, dx: float, dy: float,
    ax: np.ndarray, ay: np.ndarray, ex: np.ndarray, ey: np.ndarray,
) -> Optional[float]:
    """
    Vectorized nearest-hit search over a fixed polygon's edges for a single
    ray -- replaces the per-edge Python loop in evaluate_sample_idx()
    (inside generate_side_wall_drains()) that called ray_seg_intersect_2d()
    once per edge and kept the caller-side "t > 0.01 and t < best_t"
    running minimum. ray_seg_intersect_2d() itself is unchanged.

    ax, ay, ex, ey: precomputed per-edge arrays -- edge start coordinates
    and edge vectors (b - a), where b is the next polygon point (wrapping
    from the last point back to the first). Built once per
    generate_side_wall_drains() call and reused across every
    evaluate_sample_idx() call in that call, since the polygon itself never
    changes within one generate_side_wall_drains() call.

    Same qualifying conditions as ray_seg_intersect_2d() plus its caller:
    abs(denom) >= 1e-12, inclusive 0 <= u <= 1, and t > 0.01 (which
    subsumes ray_seg_intersect_2d()'s own t >= 0 check, since 0.01 > 0).
    Returns the smallest qualifying t, or None if no edge qualifies. Ties
    in t select the same value regardless of which edge produced it, since
    only the winning t -- not an edge index -- is ever retained by the
    caller, exactly mirroring what the scalar loop's "best_t" accumulator
    recorded.
    """
    denom = dx * ey - dy * ex
    valid = np.abs(denom) >= 1e-12
    # valid=False entries (parallel, collinear, or zero-length edges) never
    # contribute -- masked out via `hit` below -- so substitute a dummy 1.0
    # divisor there rather than dividing by the real (possibly zero) denom.
    safe_denom = np.where(valid, denom, 1.0)
    dax = ax - ox
    day = ay - oy
    t = (dax * ey - day * ex) / safe_denom
    u = (dax * dy - day * dx) / safe_denom
    hit = valid & (u >= 0) & (u <= 1) & (t > 0.01)
    if not np.any(hit):
        return None
    return float(np.min(np.where(hit, t, np.inf)))


# =============================================================================
# Mesh Slicing (ported from drillService.js sliceMeshAtZ_World)
# =============================================================================

def compute_face_z_bounds(mesh: trimesh.Trimesh) -> Tuple[np.ndarray, np.ndarray]:
    """
    Compute per-face Z min/max directly from mesh.vertices/mesh.faces.

    Uses Z-only arrays rather than mesh.triangles to avoid materialising the
    full (F, 3, 3) triangle array, and preserves the mesh's native Z dtype
    (no float32 downcast).

    Returns:
        (face_z_min, face_z_max), each shape (F,)
    """
    vertex_z = np.asarray(mesh.vertices[:, 2])
    faces = np.asarray(mesh.faces)

    face_z_min = vertex_z[faces[:, 0]].copy()
    np.minimum(face_z_min, vertex_z[faces[:, 1]], out=face_z_min)
    np.minimum(face_z_min, vertex_z[faces[:, 2]], out=face_z_min)

    face_z_max = vertex_z[faces[:, 0]].copy()
    np.maximum(face_z_max, vertex_z[faces[:, 1]], out=face_z_max)
    np.maximum(face_z_max, vertex_z[faces[:, 2]], out=face_z_max)

    return face_z_min, face_z_max


def slice_mesh_at_z(
    mesh: trimesh.Trimesh,
    z_world: float,
    eps: float = 1e-3,
    face_z_bounds: Optional[Tuple[np.ndarray, np.ndarray]] = None,
) -> List[np.ndarray]:
    """
    Slice a mesh at a world-space Z plane, returning 2D polyline loops.

    A per-face Z min/max broad-phase filter first narrows the face loop down
    to only faces whose Z range straddles z_world (a face outside that range
    cannot contain any d0*d1<0 edge crossing, so this filter is exact, not
    an approximation). The remaining scalar edge/intersection loop and the
    spatial-hash loop-chaining below are unchanged.

    Args:
        mesh: trimesh.Trimesh to slice
        z_world: Z plane in world coordinates
        eps: Endpoint merge tolerance (mm)
        face_z_bounds: Optional pre-computed (face_z_min, face_z_max) from
            compute_face_z_bounds(mesh), reused across repeated slices of the
            same mesh (e.g. the outer-shell retry lifts). If omitted, computed
            internally from the mesh as passed in -- never cached beyond this
            call, so a mutated mesh always gets fresh bounds.

    Returns:
        List of Nx2 numpy arrays (closed 2D polyline loops)
    """
    vertices = mesh.vertices
    faces = mesh.faces
    segments = []

    if face_z_bounds is not None:
        face_z_min, face_z_max = face_z_bounds
    else:
        face_z_min, face_z_max = compute_face_z_bounds(mesh)

    candidate_face_ids = np.flatnonzero(
        (face_z_min < z_world) & (face_z_max > z_world)
    )

    for face_id in candidate_face_ids:
        face = faces[face_id]
        v0, v1, v2 = vertices[face[0]], vertices[face[1]], vertices[face[2]]
        pts = []
        for p0, p1 in [(v0, v1), (v1, v2), (v2, v0)]:
            d0 = p0[2] - z_world
            d1 = p1[2] - z_world
            if d0 * d1 < 0:
                t = d0 / (d0 - d1)
                x = p0[0] + t * (p1[0] - p0[0])
                y = p0[1] + t * (p1[1] - p0[1])
                pts.append((x, y))
        if len(pts) == 2:
            segments.append(pts)

    if not segments:
        return []

    # Chain segments into closed loops using spatial hashing
    eps_key = eps * 2

    def key(x, y):
        return (round(x / eps_key), round(y / eps_key))

    adj: Dict[tuple, list] = {}
    for si, seg in enumerate(segments):
        for ei in range(2):
            k = key(seg[ei][0], seg[ei][1])
            adj.setdefault(k, []).append((si, ei))

    used = [False] * len(segments)
    loops = []

    for start_si in range(len(segments)):
        if used[start_si]:
            continue
        used[start_si] = True
        loop_pts = [segments[start_si][0], segments[start_si][1]]
        cur_key = key(loop_pts[-1][0], loop_pts[-1][1])
        start_key = key(loop_pts[0][0], loop_pts[0][1])

        for _ in range(len(segments)):
            neighbors = adj.get(cur_key)
            if not neighbors:
                break
            found = False
            for si, ei in neighbors:
                if used[si]:
                    continue
                used[si] = True
                other_ei = 1 - ei
                loop_pts.append(segments[si][other_ei])
                cur_key = key(segments[si][other_ei][0], segments[si][other_ei][1])
                found = True
                break
            if not found:
                break
            if cur_key == start_key:
                break

        if len(loop_pts) >= 3:
            loops.append(np.array(loop_pts, dtype=np.float64))

    return loops


# =============================================================================
# Side Wall Drains (ported from drillService.js generateSideWallDrains)
# =============================================================================

def generate_side_wall_drains(
    outer_shell: trimesh.Trimesh,
    inner_shell: trimesh.Trimesh,
    drain_radius: float = 1.5,
    hollow_wall_thickness: float = 3.0,
    bottom_z: float = 0.0,
    hex_cell_radius: float = 5.0,
    hex_wall_thickness: float = 1.0,
) -> Optional[trimesh.Trimesh]:
    """
    Generate side-wall drain cylinders using 2D cross-section approach.

    Algorithm:
    1. Slice outer+inner mesh at Z=0 to get 2D contours
    2. Pick largest loop by area
    3. Resample outer polygon at 360 uniform arc-length samples
    4. Bin into 12 angular sectors, evaluate candidates per bin
    5. Score candidates: surface normal -> ray to inner wall -> hex-wall-hit count
    6. Slide-search +/-5 positions for best score
    7. Enforce min spacing (6mm), build 3D cylinders via trimesh

    Args:
        outer_shell: Outer shell mesh (the original model)
        inner_shell: Inner shell mesh (the hollow)
        drain_radius: Cylinder radius (mm)
        hollow_wall_thickness: Shell thickness T (mm)
        bottom_z: Z position of the print bed
        hex_cell_radius: Hex cell radius for wall-hit scoring
        hex_wall_thickness: Hex wall thickness for wall-hit scoring

    Returns:
        trimesh.Trimesh of merged cylinders, or None if no drains placed
    """
    T = hollow_wall_thickness
    max_holes = 12
    min_spacing = 6.0

    def nearest_hex_center_2d(x: float, y: float) -> Tuple[float, float]:
        s = hex_cell_radius + hex_wall_thickness / 2
        c_step = s * math.sqrt(3)
        r_step = s * 1.5
        r = round(y / r_step)
        x0 = x - ((c_step * 0.5) if (r & 1) else 0)
        q = round(x0 / c_step)
        cx = q * c_step + ((c_step * 0.5) if (r & 1) else 0)
        cy = r * r_step
        return cx, cy

    def wall_hit_score(p_out_x, p_out_y, p_in_x, p_in_y, dir_x, dir_y, r):
        inset = 0.8
        step = 0.4
        perp_x = -dir_y
        perp_y = dir_x
        dx = p_in_x - p_out_x
        dy = p_in_y - p_out_y
        full_len = math.sqrt(dx * dx + dy * dy)
        if full_len < inset * 2 + step:
            return 0
        start_t = inset / full_len
        end_t = 1 - inset / full_len
        hits = 0
        frac = start_t
        while frac <= end_t + 1e-9:
            sx = p_out_x + dx * frac
            sy = p_out_y + dy * frac
            for off in [0, 0.8 * r, -0.8 * r]:
                tx = sx + perp_x * off
                ty = sy + perp_y * off
                hcx, hcy = nearest_hex_center_2d(tx, ty)
                ddx = tx - hcx
                ddy = ty - hcy
                if math.sqrt(ddx * ddx + ddy * ddy) >= hex_cell_radius:
                    hits += 1
            frac += step / full_len
        return hits

    z_drain = bottom_z

    # Slice the inner shell first. It's only ever sliced at one Z level, so
    # there's no retry to reuse bounds across -- slice_mesh_at_z() builds
    # and holds its own face_z_bounds internally for this one call, and they
    # go out of scope as soon as it returns.
    inner_loops = slice_mesh_at_z(inner_shell, z_drain)

    # Outer shell bounds are computed once here (not cached on the mesh
    # object or globally, so a mutated mesh never sees stale bounds) and
    # reused across the retry lifts below, since none of those retries
    # change outer_shell itself.
    outer_face_z_bounds = compute_face_z_bounds(outer_shell)

    outer_slice_lift = 1.0
    z_outer_slice = z_drain + outer_slice_lift
    outer_loops = slice_mesh_at_z(outer_shell, z_outer_slice, face_z_bounds=outer_face_z_bounds)
    if len(outer_loops) == 0:
        z_outer_slice = z_drain + 0.5
        outer_loops = slice_mesh_at_z(outer_shell, z_outer_slice, face_z_bounds=outer_face_z_bounds)
    if len(outer_loops) == 0:
        z_outer_slice = z_drain + 2.0
        outer_loops = slice_mesh_at_z(outer_shell, z_outer_slice, face_z_bounds=outer_face_z_bounds)

    if len(outer_loops) == 0 or len(inner_loops) == 0:
        logger.warning(
            f"[SideWallDrains] No valid cross-section. "
            f"outerLoops={len(outer_loops)}, innerLoops={len(inner_loops)}"
        )
        return None

    # Pick largest loop by absolute area
    outer_poly = max(outer_loops, key=lambda lp: abs(poly_area_2d(lp)))
    inner_poly = max(inner_loops, key=lambda lp: abs(poly_area_2d(lp)))

    # Precompute inner_poly edge arrays once for this call (inner_poly is
    # fixed for the remainder of generate_side_wall_drains()), so the ray
    # search inside evaluate_sample_idx() below does a single NumPy pass
    # per candidate instead of a per-edge Python loop. inner_b wraps the
    # last polygon point back to the first, matching the scalar loop's
    # `j = (i + 1) % len(inner_poly)`.
    inner_ax = inner_poly[:, 0]
    inner_ay = inner_poly[:, 1]
    inner_bx = np.roll(inner_ax, -1)
    inner_by = np.roll(inner_ay, -1)
    inner_ex = inner_bx - inner_ax
    inner_ey = inner_by - inner_ay

    # Resample outer_poly at uniform arc length
    N_SAMPLES = 360
    n_pts = len(outer_poly)
    diffs = np.roll(outer_poly, -1, axis=0) - outer_poly
    seg_lengths = np.linalg.norm(diffs, axis=1)
    total_len = float(seg_lengths.sum())
    if total_len < 1e-9:
        return None

    seg_step = total_len / N_SAMPLES
    cumulative = np.concatenate([[0], np.cumsum(seg_lengths)])

    samples = []
    for s in range(N_SAMPLES):
        target_dist = s * seg_step
        # Find which segment this falls on
        seg_idx = int(np.searchsorted(cumulative[1:], target_dist, side='right'))
        seg_idx = min(seg_idx, n_pts - 1)
        seg_start_dist = cumulative[seg_idx]
        sl = seg_lengths[seg_idx]
        frac = (target_dist - seg_start_dist) / sl if sl > 1e-9 else 0.0
        frac = min(frac, 1.0)
        p = outer_poly[seg_idx] * (1 - frac) + outer_poly[(seg_idx + 1) % n_pts] * frac
        samples.append((p[0], p[1], seg_idx % n_pts))

    # Compute centroid of outer_poly
    cx_cent = float(outer_poly[:, 0].mean())
    cy_cent = float(outer_poly[:, 1].mean())

    # Assign samples to angular bins
    bins: List[Optional[dict]] = [None] * max_holes
    for si, (sx, sy, seg_idx) in enumerate(samples):
        angle = math.atan2(sy - cy_cent, sx - cx_cent)
        bin_idx = int(((angle + math.pi) / (2 * math.pi)) * max_holes) % max_holes
        if bins[bin_idx] is None:
            bins[bin_idx] = {"px": sx, "py": sy, "angle": angle, "seg_idx": seg_idx, "sample_idx": si}

    # Evaluate a sample index for side-wall drain placement
    N = len(samples)
    p_len = len(outer_poly)
    sample_spacing = total_len / N
    delta_idx_per_step = max(1, round(0.3 / sample_spacing))

    def evaluate_sample_idx(idx):
        sx, sy, seg_i = samples[idx]
        p_prev = outer_poly[(seg_i - 1 + p_len) % p_len]
        p_next = outer_poly[(seg_i + 2) % p_len]
        tx = p_next[0] - p_prev[0]
        ty = p_next[1] - p_prev[1]
        t_len = math.sqrt(tx * tx + ty * ty)
        if t_len < 1e-9:
            return None
        nx = -ty / t_len
        ny = tx / t_len
        # Ensure normal points inward
        if not point_in_polygon_2d(outer_poly, sx + nx * 0.1, sy + ny * 0.1):
            nx = -nx
            ny = -ny
        # Ray to inner wall
        best_t = _ray_polygon_nearest_hit_t(
            sx, sy, nx, ny, inner_ax, inner_ay, inner_ex, inner_ey,
        )
        if best_t is None:
            return None
        if best_t < 0.6 * T or best_t > 3.0 * T:
            return None
        pi_x = sx + nx * best_t
        pi_y = sy + ny * best_t
        score = wall_hit_score(sx, sy, pi_x, pi_y, nx, ny, drain_radius)
        return {
            "p_out_x": sx, "p_out_y": sy,
            "p_in_x": pi_x, "p_in_y": pi_y,
            "dir_x": nx, "dir_y": ny,
            "D2": best_t, "score": score,
        }

    cylinders = []
    placed = []
    skip_reasons = {"no_bin": 0, "no_inner_hit": 0, "too_close": 0}

    for b in range(max_holes):
        cand = bins[b]
        if cand is None:
            skip_reasons["no_bin"] += 1
            continue

        orig_result = evaluate_sample_idx(cand["sample_idx"])
        if orig_result is None:
            skip_reasons["no_inner_hit"] += 1
            continue

        # Slide search +/-5 positions
        best = orig_result
        best_abs_step = 0
        for step in range(1, 6):
            for sign in [1, -1]:
                try_idx = (cand["sample_idx"] + sign * step * delta_idx_per_step) % N
                res = evaluate_sample_idx(try_idx)
                if res is None:
                    continue
                if res["score"] < best["score"] or (res["score"] == best["score"] and step < best_abs_step):
                    best = res
                    best_abs_step = step

        p_out_x = best["p_out_x"]
        p_out_y = best["p_out_y"]
        p_in_x = best["p_in_x"]
        p_in_y = best["p_in_y"]
        dir_x = best["dir_x"]
        dir_y = best["dir_y"]
        D2 = best["D2"]

        center_x = (p_out_x + p_in_x) / 2
        center_y = (p_out_y + p_in_y) / 2

        # Spacing check
        too_close = False
        for prev_cx, prev_cy in placed:
            ddx = center_x - prev_cx
            ddy = center_y - prev_cy
            if math.sqrt(ddx * ddx + ddy * ddy) < min_spacing:
                too_close = True
                break
        if too_close:
            skip_reasons["too_close"] += 1
            continue

        # Build 3D cylinder
        L = D2 + 0.3 + 0.4
        cyl = trimesh.creation.cylinder(
            radius=drain_radius,
            height=L,
            sections=32,
        )
        angle = math.atan2(dir_y, dir_x)
        ry = trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0])
        rz = trimesh.transformations.rotation_matrix(angle, [0, 0, 1])
        transform = rz @ ry
        transform[:3, 3] = [center_x, center_y, z_drain]
        cyl.apply_transform(transform)
        cylinders.append(cyl)
        placed.append((center_x, center_y))

    logger.info(
        f"[SideWallDrains] Placed {len(placed)} cylinders. "
        f"Skipped: no_bin={skip_reasons['no_bin']}, "
        f"no_inner_hit={skip_reasons['no_inner_hit']}, "
        f"too_close={skip_reasons['too_close']}"
    )

    if not cylinders:
        return None

    return trimesh.util.concatenate(cylinders)


# =============================================================================
# Mesh Helpers
# =============================================================================

def flip_mesh_faces(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """
    Flip all face normals by inverting the mesh.
    Equivalent to JS flipSTLFaces().
    """
    mesh.invert()
    return mesh


def extend_bottom_vertices(
    mesh: trimesh.Trimesh,
    threshold: float = 0.5,
    distance: float = 10.0,
) -> int:
    """
    Extend bottom vertices of a mesh downward.

    Vertices within `threshold` mm of the mesh min Z are moved down by `distance` mm.

    Args:
        mesh: Mesh to modify in-place
        threshold: Z threshold above mesh min to select vertices (mm)
        distance: Distance to extend vertices downward (mm)

    Returns:
        Number of vertices moved
    """
    verts = mesh.vertices
    min_z = float(verts[:, 2].min())
    z_cutoff = min_z + threshold

    mask = verts[:, 2] <= z_cutoff
    count = int(mask.sum())
    verts[mask, 2] -= distance
    mesh.vertices = verts
    return count


# =============================================================================
# Pipeline Orchestrator
# =============================================================================

def _update_progress(job_id: str, step: int, total_steps: int, description: str, status_data: dict):
    """Update job status.json with ortho pipeline progress."""
    status_data["status"] = "processing"
    status_data["ortho_progress"] = {
        "step": step,
        "total_steps": total_steps,
        "description": description,
    }
    status_file = get_job_dir(job_id) / "status.json"
    with open(status_file, "w") as f:
        json.dump(status_data, f)


def clean_input_for_manifold(in_path: Path, out_path: Path, weld_tol: float = 0.5) -> dict:
    """
    Pre-clean an input STL so manifold3d's CSG accepts it. No-op when input
    is already clean. Writes result to out_path.

    Why: legacy base-gen produced shells where bottom-face triangulation did
    not share vertex IDs with the wall ring. After STL roundtrip this becomes
    a watertight-looking but non-manifold mesh (3 zero-area slivers per
    perimeter vertex + 6 faces sharing the wall edge), which manifold3d
    silently turns into an empty Manifold and every downstream boolean
    collapses to empty.

    Three-step repair, all of which are no-ops on a healthy input:
      1) drop zero-area triangles (earcut slivers);
      2) merge near-coincident vertices at 1e-3 mm (float roundtrip noise);
      3) weld remaining boundary verts whose distance ≤ weld_tol mm
         (closes the residual seam between bottom face and wall ring).
    """
    from collections import defaultdict
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    source = backend_copy(in_path)
    if source == Path(in_path):
        mesh = trimesh.load(str(in_path))
        if isinstance(mesh, trimesh.Scene):
            mesh = trimesh.util.concatenate(mesh.dump())
    else:
        mesh = load_trimesh(source)

    stats = {"zero_area_dropped": 0, "merged_verts": 0, "boundary_welded": 0}

    keep = mesh.area_faces > 1e-9
    if not keep.all():
        stats["zero_area_dropped"] = int((~keep).sum())
        mesh.update_faces(keep)
        mesh.remove_unreferenced_vertices()

    before = len(mesh.vertices)
    mesh.merge_vertices(digits_vertex=3)
    stats["merged_verts"] = before - len(mesh.vertices)

    edges_sorted = mesh.edges_sorted
    boundary_idx = trimesh.grouping.group_rows(edges_sorted, require_count=1)
    bd_verts = np.unique(edges_sorted[boundary_idx])
    if len(bd_verts) > 0:
        pos = mesh.vertices[bd_verts]
        pairs = cKDTree(pos).query_pairs(r=weld_tol)
        if pairs:
            i = np.array([p[0] for p in pairs])
            j = np.array([p[1] for p in pairs])
            n_bd = len(bd_verts)
            g = csr_matrix(
                (np.ones(len(i) * 2), (np.r_[i, j], np.r_[j, i])),
                shape=(n_bd, n_bd),
            )
            _, lab = connected_components(g, directed=False)
            groups = defaultdict(list)
            for idx, l in enumerate(lab):
                groups[l].append(idx)
            remap = np.arange(len(mesh.vertices))
            welded = 0
            for members in groups.values():
                if len(members) < 2:
                    continue
                rep = bd_verts[members[0]]
                for m in members[1:]:
                    remap[bd_verts[m]] = rep
                    welded += 1
            new_faces = remap[mesh.faces]
            valid = (
                (new_faces[:, 0] != new_faces[:, 1])
                & (new_faces[:, 1] != new_faces[:, 2])
                & (new_faces[:, 0] != new_faces[:, 2])
            )
            new_faces = new_faces[valid]
            mesh = trimesh.Trimesh(vertices=mesh.vertices, faces=new_faces, process=True)
            mesh.remove_unreferenced_vertices()
            stats["boundary_welded"] = welded

    # The STL is the engine's; one that reads the tables below needs none.
    if engines_read_tables():
        Path(out_path).unlink(missing_ok=True)
    else:
        mesh.export(str(out_path))
    # The same mesh as the two tables, for this pipeline's own later steps:
    # reading the STL back welds every corner again (6 s on a 5M scan), the
    # tables need only their vertices checked.
    write_indexed_mesh(Path(out_path).with_suffix(INDEXED_SUFFIX), mesh.vertices, mesh.faces)
    return stats


def _write_ortho_result(output_dir: Path, mesh: "trimesh.Trimesh") -> Path:
    """Write the pipeline's result as the two tables.

    The page reads them as they are; an STL made it weld every corner again.
    A page that asks for the STL gets one made then (main.get_ortho_result).
    """
    path = output_dir / f"ortho_result{INDEXED_SUFFIX}"
    write_indexed_mesh(path, mesh.vertices, mesh.faces)
    return path


def _cleanup_hollow_intermediates(job_dir: Path, output_dir: Path, job_id: str) -> None:
    """Remove the engine's hollow intermediate files produced during ortho pipeline."""
    for p in [
        output_dir / "model_hollow.stl",
        job_dir / "stderr_hollow.log",
        job_dir / "config_hollow.json",
    ]:
        if p.exists():
            p.unlink()
    logger.info(f"[ortho_pipeline:{job_id}] Cleaned up intermediate files")


def _chamfer_base_if_missing(job_id, job_dir, input_path, input_mesh):
    """Chamfer the model's base when it has a flat base without one.

    Returns the (path, mesh) the rest of the pipeline works on: the chamfered
    model, or the input untouched when there is nothing to do or anything goes
    wrong. A failure here never fails the pipeline (openspec:
    auto-process-base-chamfer).
    """
    import time

    started = time.perf_counter()
    try:
        verdict = detect_base_chamfer(input_mesh)
        chamfered = chamfer_existing_base(input_mesh) if verdict["status"] == "apply" else None
        elapsed = time.perf_counter() - started
        if chamfered is None:
            logger.info(
                f"[ortho_pipeline:{job_id}] Base chamfer: {verdict['status']}, not applied ({elapsed:.2f}s)"
            )
            return input_path, input_mesh
        chamfered_path = job_dir / "input" / "model_chamfered.stl"
        # Both forms, as the pre-clean leaves them: the STL only for an engine
        # that does not read the tables. The tables are also what the result is
        # copied from when nothing is hollowed, and the page downloads those.
        if not engines_read_tables():
            chamfered.export(str(chamfered_path))
        write_indexed_mesh(chamfered_path.with_suffix(INDEXED_SUFFIX), chamfered.vertices, chamfered.faces)
        logger.info(f"[ortho_pipeline:{job_id}] Base chamfer: applied ({elapsed:.2f}s)")
        return chamfered_path, chamfered
    except Exception as exc:
        logger.warning(f"[ortho_pipeline:{job_id}] Base chamfer failed, going on without it: {exc}")
        return input_path, input_mesh


# ---------------------------------------------------------------------------
# Pre-hollow model type classification
# ---------------------------------------------------------------------------

_U_ARCH_FILL_RATIO_THRESHOLD = 0.80
_U_ARCH_SECTION_Z_FRACS = (0.05, 0.075, 0.10)
_U_ARCH_MIN_VALID_SECTIONS = 2
_U_ARCH_MIN_MATCHING_SECTIONS = 2


def _is_u_arch_from_low_sections(mesh: "trimesh.Trimesh") -> bool:
    """Return True if the mesh appears to be a U-arch dental model.

    Slices at three low normalised Z heights and computes
    fill_ratio = section_area / convex_hull_area for each valid slice.
    U-arch models have a large central opening that reduces fill_ratio well
    below the threshold; full-base models have nearly solid cross-sections.

    Fails safe: any exception returns False so the pipeline continues to the
    normal hollow path.

    mesh is only read here (bounds/section), never mutated, so the caller's
    instance is safe to reuse afterwards (see run_ortho_pipeline Step 3).
    """
    try:
        from scipy.spatial import ConvexHull as _ConvexHull

        m = mesh
        bb = m.bounds
        z_min = float(bb[0][2])
        height = float(bb[1][2]) - z_min
        if height < 1.0:
            return False

        valid_count = 0
        matching_count = 0

        for z_frac in _U_ARCH_SECTION_Z_FRACS:
            try:
                z_act = z_min + z_frac * height
                section = m.section(plane_origin=[0, 0, z_act], plane_normal=[0, 0, 1])
                if section is None or len(section.entities) == 0:
                    continue
                path2d, _ = section.to_2D()

                all_pts = []
                total_area = 0.0
                for ent in path2d.entities:
                    pts = path2d.vertices[ent.points]
                    if len(pts) < 3:
                        continue
                    all_pts.extend(pts.tolist())
                    total_area += abs(poly_area_2d(pts))

                if len(all_pts) < 3 or total_area < 1.0:
                    continue

                hull_area = float(_ConvexHull(np.array(all_pts)).volume)
                if hull_area < 1.0:
                    continue

                valid_count += 1
                if total_area / hull_area < _U_ARCH_FILL_RATIO_THRESHOLD:
                    matching_count += 1

            except Exception:
                continue

        return (
            valid_count >= _U_ARCH_MIN_VALID_SECTIONS
            and matching_count >= _U_ARCH_MIN_MATCHING_SECTIONS
        )

    except Exception:
        return False


def _complete_as_no_hollow(
    job_id: str,
    job_dir: Path,
    input_path: Path,
    output_dir: Path,
    status_data: dict,
    total_steps: int,
    reason: str = "",
) -> None:
    """Copy the cleaned input as the result and write completed status (no-hollow path)."""
    if reason:
        logger.info(f"[ortho_pipeline:{job_id}] {reason}; outputting cleaned input mesh.")
    # Its tables when the pre-clean kept them (it always does), else the STL.
    source = backend_copy(input_path)
    ortho_result_path = output_dir / f"ortho_result{source.suffix}"
    shutil.copyfile(str(source), str(ortho_result_path))
    _cleanup_hollow_intermediates(job_dir, output_dir, job_id)
    status_data["status"] = "completed"
    status_data["ortho_progress"] = {
        "step": total_steps,
        "total_steps": total_steps,
        "description": "Complete",
    }
    status_data["has_ortho_result"] = True
    # Not an error: the job completed, but the model was left solid (design D5).
    status_data["ortho_outcome"] = "ORTHO_HOLLOW_SKIPPED"
    status_data["output_path"] = str(ortho_result_path)
    status_file = get_job_dir(job_id) / "status.json"
    with open(status_file, "w") as f:
        json.dump(status_data, f)


# The U-arch hollow is taken with no closing distance. Closing rounds the
# cavity by first eroding the model by (wall + closing): a 2 mm closing removes
# every part of a base narrower than 2 * (3 + 2) = 10 mm, and a U-arch base is
# 7-16 mm wide, so the cavity broke into a few pockets. With 0 it follows the
# base all the way round (measured on five U-arch bases: one piece each, apart
# from slivers).
_U_ARCH_HOLLOW_CLOSING_DISTANCE = 0.0


async def _run_u_arch_rib_path(
    job_id: str,
    job_dir: Path,
    input_path: Path,
    input_mesh: "trimesh.Trimesh",
    output_dir: Path,
    status_data: dict,
    total_steps: int,
    *,
    hollowing_min_thickness: float,
    hollowing_quality: float,
    bottom_z_threshold: float,
    extension_distance: float,
    hex_cell_radius: float,
    hex_wall_thickness: float,
    drain_hole_radius: float,
) -> None:
    """Hollow a U-arch model with ribs instead of hex cells.

    The cavity is opened at the bottom exactly as on the hex path (floor
    pushed below the bed, aligned to the model), then split by ribs at
    +/-60 degrees with a drain hole through each at the bed, plus drains
    through the shell. When the model cannot be hollowed (an open scan has no
    inside) or no rib fits, the model is returned as it was - what this path
    always did before.
    """
    from .u_arch_ribs import build_rib_cut

    def keep_as_is(reason: str) -> None:
        _complete_as_no_hollow(
            job_id, job_dir, input_path, output_dir, status_data, total_steps,
            reason=f"Pre-hollow: U-arch detected, {reason}",
        )

    _update_progress(job_id, 1, total_steps, "Generating hollow mesh...", status_data)
    logger.info(f"[ortho_pipeline:{job_id}] U-arch: generating hollow (closing distance "
                f"{_U_ARCH_HOLLOW_CLOSING_DISTANCE})")
    config = SLAConfig(
        hollowing_enable=True,
        hollowing_min_thickness=hollowing_min_thickness,
        hollowing_quality=hollowing_quality,
        hollowing_closing_distance=_U_ARCH_HOLLOW_CLOSING_DISTANCE,
    )
    result = await generate_hollow(job_dir, config, input_file=input_path)
    if not result.success:
        keep_as_is(f"no hollow interior ({result.error})")
        return
    hollow_mesh = load_trimesh(result.hollow_mesh_path)
    if len(hollow_mesh.faces) == 0:
        keep_as_is("hollow interior is empty")
        return

    _update_progress(job_id, 2, total_steps, "Extending bottom vertices...", status_data)
    extend_bottom_vertices(hollow_mesh, threshold=bottom_z_threshold, distance=extension_distance)
    floor_z = float(hollow_mesh.bounds[0][2]) + extension_distance

    _update_progress(job_id, 3, total_steps, "Aligning hollow to input model...", status_data)
    shift = (input_mesh.bounds[0] + input_mesh.bounds[1]) / 2
    hollow_mesh.apply_translation(shift)
    floor_z += float(shift[2])
    cavity = hollow_mesh.copy()
    flip_mesh_faces(cavity)

    _update_progress(job_id, 4, total_steps, "Generating ribs...", status_data)
    try:
        rib_cut = build_rib_cut(
            input_mesh, cavity, floor_z,
            rib_thickness=hex_wall_thickness,
            gap_max=hex_cell_radius,
            drain_radius=drain_hole_radius,
        )
    except Exception as exc:  # geometry this path cannot handle: keep the old outcome
        logger.warning(f"[ortho_pipeline:{job_id}] U-arch ribs failed: {exc}")
        keep_as_is(f"ribs could not be built ({exc})")
        return
    if rib_cut.cut is None:
        keep_as_is("no rib fits the hollow")
        return
    logger.info(
        f"[ortho_pipeline:{job_id}] U-arch ribs: {rib_cut.ribs} ribs in {rib_cut.pockets} "
        f"pocket(s), {rib_cut.side_drains} side drains"
    )

    _update_progress(job_id, 10, total_steps, "Computing final difference...", status_data)
    result_mesh = boolean_meshes(input_mesh, rib_cut.cut, BooleanOperation.DIFFERENCE)
    ortho_result_path = _write_ortho_result(output_dir, result_mesh)
    _cleanup_hollow_intermediates(job_dir, output_dir, job_id)

    status_data["status"] = "completed"
    status_data["ortho_progress"] = {
        "step": total_steps,
        "total_steps": total_steps,
        "description": "Complete",
    }
    status_data["has_ortho_result"] = True
    status_data["output_path"] = str(ortho_result_path)
    with open(get_job_dir(job_id) / "status.json", "w") as f:
        json.dump(status_data, f)
    logger.info(f"[ortho_pipeline:{job_id}] Pipeline completed (U-arch ribs)")


# The whole pipeline runs in a process of its own (see compute_process), so the
# agent keeps answering while it runs and a pipeline that never ends can be
# killed. The limit is the hollow step's own 120 s plus 120 s for steps 2-10
# (longest measured 19.9 s x 2.5 slow machine x 2 margin, floor 120 s).
ORTHO_PIPELINE_TIMEOUT_SEC = 240


def _ortho_pipeline_in_process(job_id: str, params: dict) -> None:
    """Entry point of the compute process."""
    import asyncio

    asyncio.run(_run_ortho_pipeline_steps(job_id, **params))


def _keep_result_in_model_store(job_id: str) -> None:
    """Put the finished result in the model store and say so in the status
    (model-store): the page then names it in later jobs, no upload. Best
    effort - without the key the page uploads the model as it always did."""
    from . import model_store

    job_dir = get_job_dir(job_id)
    result = job_dir / "output" / f"ortho_result{INDEXED_SUFFIX}"
    status_file = job_dir / "status.json"
    try:
        status_data = json.loads(status_file.read_text())
        if status_data.get("status") != "completed" or not result.is_file():
            return
        status_data["ortho_result_model"] = model_store.adopt_file(result)
        tmp = status_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(status_data))
        os.replace(tmp, status_file)
    except Exception:
        logger.warning(f"[ortho_pipeline:{job_id}] result not kept in the model store", exc_info=True)


@serialized_engine_job
async def run_ortho_pipeline(job_id: str, **params):
    """Run the ortho pipeline for ``job_id`` in a process of its own.

    Takes the keyword arguments of ``_run_ortho_pipeline_steps``. The steps
    write the job's status themselves; this only reports what they cannot:
    the process was killed at its time limit, or died.
    """
    try:
        await run_in_process(
            _ortho_pipeline_in_process, job_id, params,
            timeout_sec=time_limit(ORTHO_PIPELINE_TIMEOUT_SEC),
        )
        await asyncio.to_thread(_keep_result_in_model_store, job_id)
    except Exception as e:
        logger.exception(f"[ortho_pipeline:{job_id}] Pipeline process failed")
        status_file = get_job_dir(job_id) / "status.json"
        try:
            status_data = json.loads(status_file.read_text())
        except (OSError, ValueError):
            status_data = {}
        status_data.update(failure_record(
            job_id,
            "JOB_TIMEOUT" if isinstance(e, EngineTimeoutError) else None,
            error_detail=exception_text(e),
        ))
        with open(status_file, "w") as f:
            json.dump(status_data, f)


async def _run_ortho_pipeline_steps(
    job_id: str,
    hollowing_min_thickness: float = 3.0,
    hollowing_quality: float = 0.5,
    hollowing_closing_distance: float = 2.0,
    bottom_z_threshold: float = 0.5,
    extension_distance: float = 10.0,
    hex_cell_radius: float = 5.0,
    hex_wall_thickness: float = 1.0,
    hex_grid_count: int = 10,
    hex_pyramid_height: float = 3.0,
    drain_hole_radius: float = 1.5,
    chamfer_base: bool = False,
):
    """
    Run the full ortho auto-processing pipeline server-side.

    This is the main orchestrator that replaces 15+ frontend HTTP round-trips
    with a single background task.

    Args:
        job_id: Job ID (directory must exist with input/model.stl)
        hollowing_*: engine hollow parameters
        bottom_z_threshold: Z threshold for bottom vertex selection (mm)
        extension_distance: Distance to extend bottom vertices (mm)
        hex_*: Hex grid parameters
        drain_hole_radius: Drain hole cylinder radius (mm)
        chamfer_base: chamfer a flat base that has none, before hollowing
    """
    import asyncio

    job_dir = get_job_dir(job_id)
    input_path = job_dir / "input" / "model.stl"
    output_dir = job_dir / "output"
    output_dir.mkdir(exist_ok=True)

    total_steps = 10
    status_data: dict = {}

    try:
        # Say "processing" before the pre-clean: on a 5M scan it takes ~19 s, and
        # until the agent stayed responsive nobody could see the job still said
        # "pending" (which the page shows as waiting in the queue).
        _update_progress(job_id, 1, total_steps, "Preparing model...", status_data)

        # ===== Pre-clean input for manifold3d =====
        # Repairs legacy base-gen output where the bottom face and wall ring
        # didn't share vertices. No-op on healthy meshes.
        cleaned_path = job_dir / "input" / "model_clean.stl"
        clean_stats = clean_input_for_manifold(input_path, cleaned_path)
        logger.info(f"[ortho_pipeline:{job_id}] Pre-clean: {clean_stats}")
        input_path = cleaned_path

        # ===== Load cleaned input once, reused for U-arch classification and =====
        # ===== Step 3/6/10 below (see openspec Task 2: cleaned mesh reuse)   =====
        # From the tables the pre-clean kept beside the STL: the same arrays,
        # without welding every corner of the STL again.
        input_mesh = load_trimesh(backend_copy(input_path))

        # ===== Pre-hollow model type classification =====
        # A U-arch base is too narrow for hex cells: it gets ribs instead
        # (see agent/u_arch_ribs.py), or stays unhollowed when that cannot be done.
        # Classified on the model as it came in: the U-arch check reads low
        # sections, which the chamfer below would change on short models.
        is_u_arch = _is_u_arch_from_low_sections(input_mesh)

        closing = _U_ARCH_HOLLOW_CLOSING_DISTANCE if is_u_arch else hollowing_closing_distance
        if chamfer_base and not wall_can_take_chamfer(hollowing_min_thickness, closing):
            logger.info(
                f"[ortho_pipeline:{job_id}] Base chamfer: skipped, a {hollowing_min_thickness} mm "
                f"wall would be too thin at the bed"
            )
        elif chamfer_base:
            input_path, input_mesh = _chamfer_base_if_missing(job_id, job_dir, input_path, input_mesh)

        if is_u_arch:
            await _run_u_arch_rib_path(
                job_id, job_dir, input_path, input_mesh, output_dir, status_data, total_steps,
                hollowing_min_thickness=hollowing_min_thickness,
                hollowing_quality=hollowing_quality,
                bottom_z_threshold=bottom_z_threshold,
                extension_distance=extension_distance,
                hex_cell_radius=hex_cell_radius,
                hex_wall_thickness=hex_wall_thickness,
                drain_hole_radius=drain_hole_radius,
            )
            return

        # ===== Step 1: Generate hollow =====
        _update_progress(job_id, 1, total_steps, "Generating hollow mesh...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 1: Generating hollow")

        config = SLAConfig(
            hollowing_enable=True,
            hollowing_min_thickness=hollowing_min_thickness,
            hollowing_quality=hollowing_quality,
            hollowing_closing_distance=hollowing_closing_distance,
        )
        result = await generate_hollow(job_dir, config, input_file=input_path)
        if not result.success:
            raise ProcessingError(
                hollow_failure_code(input_path, config, result.error),
                f"Hollow interior mesh could not be generated: {result.error}",
            )

        hollow_mesh = load_trimesh(result.hollow_mesh_path)

        # ===== Decide whether the hollow interior is usable =====
        # This is a product decision, not a generation failure. The hollow STL was
        # produced successfully; we now test whether it is wide enough for hex-grid
        # infill processing.
        #
        # Why per-component (not total bbox):
        #   A hollow may consist of several disconnected narrow spaces whose union
        #   bbox looks adequate, but no individual space can accommodate a hex cell.
        #
        # Why XY minimum width via rotating calipers (not AABB):
        #   Oblique strip-shaped hollows inflate their AABB in both X and Y even
        #   though the actual narrow dimension is smaller than one hex diameter.
        #
        # Fixed geometric threshold: hollow must be at least this wide to be
        # worth processing.  Not tied to hex_cell_radius so the skip decision
        # does not shift when hex parameters change.
        # A radial center-opening check (see helper below) supplements the
        # width gate for large components: it detects the characteristic
        # "open center + narrow outer band" of U-arch hollows that ConvexHull
        # min_width overestimates by filling the concave interior.
        _MIN_HOLLOW_WIDTH_MM    = 18.0
        _RADIAL_SIZE_GATE_MM    = 45.0  # radial check only on large components
        _RADIAL_RAY_COUNT       = 72    # rays from bbox center (one per 5°)
        _RADIAL_BAND_MM         = 2.0   # perpendicular half-band width per ray
        _RADIAL_GAP_MM          = 4.0   # t-gap threshold to split ray segments
        _RADIAL_MIN_PTS_RAY     = 5     # skip ray if fewer valid points
        _RADIAL_MIN_PTS_SEG     = 3     # skip segment if fewer points
        _RADIAL_CENTER_CLEAR_MM = 8.0   # first segment must start beyond this
        _RADIAL_NARROW_RATIO    = 0.25  # min fraction of narrow+clear rays
        _RADIAL_MIN_VALID_RAYS  = 20    # require at least this many valid rays
        _RADIAL_MIN_NARROW_RAYS = 6     # and at least this many narrow+clear rays
        _legacy_threshold = 1.5 * 2.0 * hex_cell_radius  # log comparison only
        logger.info(
            f"[ortho_pipeline:{job_id}] Hollow fit check: "
            f"fixed={_MIN_HOLLOW_WIDTH_MM}mm, "
            f"legacy_hex={_legacy_threshold:.1f}mm (r={hex_cell_radius})"
        )

        _total_bb = hollow_mesh.bounds
        _total_xy_w = float(_total_bb[1][0] - _total_bb[0][0])
        _total_xy_h = float(_total_bb[1][1] - _total_bb[0][1])

        def _min_width_xy(_comp):
            """XY minimum width of a mesh component via rotating calipers on its
            convex hull. Falls back to min(AABB_X, AABB_Y) on failure."""
            try:
                from scipy.spatial import ConvexHull
                _vxy = _comp.vertices[:, :2]
                _hull = ConvexHull(_vxy)
                _hpts = _vxy[_hull.vertices]
                _n = len(_hpts)
                _mw = float('inf')
                for _j in range(_n):
                    _e = _hpts[(_j + 1) % _n] - _hpts[_j]
                    _elen = float(np.linalg.norm(_e))
                    if _elen < 1e-9:
                        continue
                    _perp = np.array([-_e[1], _e[0]]) / _elen
                    _proj = _hpts @ _perp
                    _mw = min(_mw, float(_proj.max() - _proj.min()))
                return _mw
            except Exception as _hull_exc:
                logger.warning(
                    f"[ortho_pipeline:{job_id}] ConvexHull/calipers failed "
                    f"({_hull_exc}); falling back to AABB min for this component."
                )
                _cbb = _comp.bounds
                return min(
                    float(_cbb[1][0] - _cbb[0][0]),
                    float(_cbb[1][1] - _cbb[0][1]),
                )

        def _radial_center_opening_stats_xy(_comp):
            """Detect 'center-opening + narrow outer band' in XY projection.

            Fires _RADIAL_RAY_COUNT rays from the XY bbox center.  For each
            ray, XY vertices within _RADIAL_BAND_MM of the ray line (and
            strictly ahead of the center) are sorted by radial distance, then
            split into segments at gaps > _RADIAL_GAP_MM.

            A ray is 'narrow-and-clear' when:
              - its first valid segment starts beyond _RADIAL_CENTER_CLEAR_MM
                (center region is empty → U opening), AND
              - the minimum segment span is < _MIN_HOLLOW_WIDTH_MM
                (outer band is a narrow hollow channel → U arm).

            Full-base hollows are distinguished by their large flat top/bottom
            cavity faces: those faces project many XY vertices near the bbox
            center, so first_start ≈ 0 and the center-clear condition fails.
            """
            _vxy = _comp.vertices[:, :2]
            _cbb = _comp.bounds
            _cx = float(_cbb[0][0] + _cbb[1][0]) / 2.0
            _cy = float(_cbb[0][1] + _cbb[1][1]) / 2.0
            _ctr = np.array([_cx, _cy])

            _valid = 0
            _narrow = 0
            _all_spans: list[float] = []
            _no_pts_rays = 0
            _no_seg_rays = 0

            for _i in range(_RADIAL_RAY_COUNT):
                _theta = 2.0 * np.pi * _i / _RADIAL_RAY_COUNT
                _dir = np.array([np.cos(_theta), np.sin(_theta)])
                _nrm = np.array([-_dir[1], _dir[0]])

                _rel = _vxy - _ctr
                _t   = _rel @ _dir
                _d   = np.abs(_rel @ _nrm)

                _mask = (_t > 0.0) & (_d <= _RADIAL_BAND_MM)
                if int(_mask.sum()) < _RADIAL_MIN_PTS_RAY:
                    _no_pts_rays += 1
                    continue

                _ts = np.sort(_t[_mask])
                _gaps = np.diff(_ts)
                _splits = np.where(_gaps > _RADIAL_GAP_MM)[0] + 1
                _segs = [
                    _s for _s in np.split(_ts, _splits)
                    if len(_s) >= _RADIAL_MIN_PTS_SEG
                ]
                if not _segs:
                    _no_seg_rays += 1
                    continue

                _valid += 1
                _first_start = float(_segs[0][0])
                _center_clear = _first_start > _RADIAL_CENTER_CLEAR_MM
                _spans = [float(_s[-1] - _s[0]) for _s in _segs]
                _min_span = min(_spans)
                _all_spans.append(_min_span)

                if _center_clear and _min_span < _MIN_HOLLOW_WIDTH_MM:
                    _narrow += 1

            _ratio = _narrow / _valid if _valid > 0 else 0.0
            return {
                "valid_ray_count":     _valid,
                "narrow_ray_count":    _narrow,
                "narrow_ray_ratio":    _ratio,
                "no_pts_rays":         _no_pts_rays,
                "no_seg_rays":         _no_seg_rays,
                "min_segment_span":    float(min(_all_spans)) if _all_spans else float("inf"),
                "median_segment_span": float(np.median(_all_spans)) if _all_spans else float("inf"),
            }

        _hollow_fits = False
        _skip_reasons: list[str] = []
        try:
            # repair=False: this block only reads component .vertices/.bounds
            # (width/radial checks) and .faces length (100-face significance
            # gate). trimesh's default repair=True runs fill_holes() on every
            # component before we ever look at it, which only patches
            # single-triangle/quad boundary holes using existing vertices
            # (no new vertices), so it cannot change the geometry we inspect
            # here — it only costs time.
            _components = hollow_mesh.split(only_watertight=False, repair=False)
            _significant = [c for c in _components if len(c.faces) >= 100]
            if not _significant:
                logger.warning(
                    f"[ortho_pipeline:{job_id}] Hollow split: all components < 100 faces; "
                    f"using whole mesh as single component."
                )
                _significant = [hollow_mesh]

            for _c in _significant:
                _mw = _min_width_xy(_c)
                _cbb = _c.bounds
                _cmax = max(
                    float(_cbb[1][0] - _cbb[0][0]),
                    float(_cbb[1][1] - _cbb[0][1]),
                )

                if _mw < _MIN_HOLLOW_WIDTH_MM:
                    _skip_reasons.append(
                        f"min_w={_mw:.1f} < {_MIN_HOLLOW_WIDTH_MM}"
                    )
                    continue

                # Component passed the width gate.  For large components, run
                # the radial center-opening check.  ConvexHull min_width
                # overestimates for U-arch hollows because the hull fills the
                # concave interior; radial rays from the XY bbox center detect
                # the characteristic "open center + narrow outer hollow band".
                if _cmax >= _RADIAL_SIZE_GATE_MM:
                    _rstats = _radial_center_opening_stats_xy(_c)
                    if (
                        _rstats["valid_ray_count"] >= _RADIAL_MIN_VALID_RAYS
                        and _rstats["narrow_ray_count"] >= _RADIAL_MIN_NARROW_RAYS
                        and _rstats["narrow_ray_ratio"] >= _RADIAL_NARROW_RATIO
                        and _rstats["min_segment_span"] < _MIN_HOLLOW_WIDTH_MM
                    ):
                        logger.info(
                            f"[ortho_pipeline:{job_id}] Center-opening U-arch detected "
                            f"(narrow_ratio={_rstats['narrow_ray_ratio']:.2f} "
                            f"narrow={_rstats['narrow_ray_count']} "
                            f"min_span={_rstats['min_segment_span']:.1f}mm); "
                            f"component excluded from fits."
                        )
                        _skip_reasons.append(
                            f"center-opening: narrow_ratio={_rstats['narrow_ray_ratio']:.2f} "
                            f"narrow={_rstats['narrow_ray_count']} "
                            f"min_span={_rstats['min_segment_span']:.1f}"
                        )
                        continue

                _hollow_fits = True
                break

        except Exception as _split_exc:
            logger.warning(
                f"[ortho_pipeline:{job_id}] Hollow split failed ({_split_exc}); "
                f"falling back to total AABB min check."
            )
            _hollow_fits = min(_total_xy_w, _total_xy_h) >= _MIN_HOLLOW_WIDTH_MM

        if not _hollow_fits:
            _reason_str = (
                "; ".join(_skip_reasons)
                if _skip_reasons
                else "no significant component passed the hollow fit check"
            )
            _complete_as_no_hollow(
                job_id, job_dir, input_path, output_dir, status_data, total_steps,
                reason=f"Hollow interior did not pass fit check ({_reason_str})",
            )
            return

        # ===== Step 2: Extend bottom vertices =====
        _update_progress(job_id, 2, total_steps, "Extending bottom vertices...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 2: Extending bottom vertices")

        moved = extend_bottom_vertices(hollow_mesh, threshold=bottom_z_threshold, distance=extension_distance)
        logger.info(f"  Extended {moved} vertices by {extension_distance}mm")

        # ===== Step 3: Align hollow to input =====
        _update_progress(job_id, 3, total_steps, "Aligning hollow to input model...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 3: Aligning hollow")

        # input_mesh already loaded above (shared with U-arch classification).
        input_center = (input_mesh.bounds[0] + input_mesh.bounds[1]) / 2
        hollow_mesh.apply_translation(input_center)

        # Get bounding box for bottom_z
        bottom_z = float(input_mesh.bounds[0][2])

        # Compute grid layout once so hex grid and drain holes share the same
        # centre, column/row count, and cell spacing. hollow_mesh is already
        # translated to the input model's centre at this point.
        grid_layout = compute_hex_grid_layout(
            radius=hex_cell_radius,
            wall_thickness=hex_wall_thickness,
            grid_count=hex_grid_count,
            hollow_mesh=hollow_mesh,
        )

        # ===== Step 4: Generate hex grid =====
        _update_progress(job_id, 4, total_steps, "Generating hex grid...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 4: Generating hex grid")

        hex_mesh = generate_hex_grid(
            radius=hex_cell_radius,
            fallback_height=20.0,
            pyramid_height=hex_pyramid_height,
            wall_thickness=hex_wall_thickness,
            grid_count=hex_grid_count,
            bottom_z=bottom_z,
            hollow_mesh=hollow_mesh,
            layout=grid_layout,
        )
        # The cells are what gets cut out of the model, so without one inside the
        # cavity there is nothing worth hollowing: the model stays solid.
        if hex_mesh is None or hex_mesh.metadata.get("cavity_too_low"):
            _complete_as_no_hollow(
                job_id, job_dir, input_path, output_dir, status_data, total_steps,
                reason="No hex cell fits the hollow interior",
            )
            return

        # ===== Step 5: Generate drain holes =====
        _update_progress(job_id, 5, total_steps, "Generating drain holes...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 5: Generating drain holes")

        drain_mesh = generate_drain_holes(
            hex_cell_radius=hex_cell_radius,
            wall_thickness=hex_wall_thickness,
            grid_count=hex_grid_count,
            drain_radius=drain_hole_radius,
            bottom_z=bottom_z,
            layout=grid_layout,
        )

        # ===== Step 6: Generate side wall drains =====
        _update_progress(job_id, 6, total_steps, "Generating side wall drains...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 6: Generating side wall drains")

        side_wall_mesh = generate_side_wall_drains(
            outer_shell=input_mesh,
            inner_shell=hollow_mesh,
            drain_radius=drain_hole_radius,
            hollow_wall_thickness=hollowing_min_thickness,
            bottom_z=0,
            hex_cell_radius=hex_cell_radius,
            hex_wall_thickness=hex_wall_thickness,
        )

        # ===== Step 7: Boolean union(hex_grid, drain_holes) =====
        _update_progress(job_id, 7, total_steps, "Boolean union: hex grid + drain holes...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 7: Boolean union(hex, drain)")

        if drain_mesh is not None:
            step7_mesh = boolean_meshes(hex_mesh, drain_mesh, BooleanOperation.UNION)
        else:
            step7_mesh = hex_mesh

        # ===== Step 8: Flip hollow -> Boolean intersection =====
        _update_progress(job_id, 8, total_steps, "Boolean intersection with flipped hollow...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 8: Flip hollow + intersection")

        flipped_hollow = hollow_mesh.copy()
        flip_mesh_faces(flipped_hollow)
        step8_mesh = boolean_meshes(flipped_hollow, step7_mesh, BooleanOperation.INTERSECTION)

        # ===== Step 9: Boolean union(side_wall_drains, step8) =====
        _update_progress(job_id, 9, total_steps, "Boolean union: side wall drains...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 9: Union side wall drains")

        if side_wall_mesh is not None:
            step9_mesh = boolean_meshes(side_wall_mesh, step8_mesh, BooleanOperation.UNION)
        else:
            step9_mesh = step8_mesh

        # ===== Step 10: Boolean difference(input_model, step9) =====
        _update_progress(job_id, 10, total_steps, "Computing final difference...", status_data)
        logger.info(f"[ortho_pipeline:{job_id}] Step 10: Final boolean difference")

        result_mesh = boolean_meshes(input_mesh, step9_mesh, BooleanOperation.DIFFERENCE)
        _write_ortho_result(output_dir, result_mesh)

        # ===== Cleanup engine intermediate outputs =====
        _cleanup_hollow_intermediates(job_dir, output_dir, job_id)

        # ===== Done =====
        logger.info(f"[ortho_pipeline:{job_id}] Pipeline completed successfully")

        status_data["status"] = "completed"
        status_data["ortho_progress"] = {
            "step": total_steps,
            "total_steps": total_steps,
            "description": "Complete",
        }
        status_data["has_ortho_result"] = True
        status_file = get_job_dir(job_id) / "status.json"
        with open(status_file, "w") as f:
            json.dump(status_data, f)

    except Exception as e:
        logger.exception(f"[ortho_pipeline:{job_id}] Pipeline failed")
        # The hollow step is the only one that runs the engine; the agent kills
        # it past its limit (generate_hollow) and that is a timeout, not a crash.
        error_code = (
            "JOB_TIMEOUT" if isinstance(e, EngineTimeoutError) else (e.code if isinstance(e, ProcessingError) else None)
        )
        status_data.update(failure_record(job_id, error_code, error_detail=exception_text(e)))
        status_file = get_job_dir(job_id) / "status.json"
        with open(status_file, "w") as f:
            json.dump(status_data, f)
