"""Binary STL read / vertex merge / write with numpy (agent-large-model-perf D5).

boolean_operation() used to go through ``trimesh.load(process=True)`` to read
its inputs (5M faces: 12.4 s) and ``Trimesh(process=True)`` + ``export`` to
write its result. These functions do the same work directly on arrays.

``merge_triangle_vertices`` reproduces what ``trimesh.load(process=True)``
does to a binary STL *exactly* -- same vertices in the same order, same faces
-- so the repair sequence that still runs on trimesh objects (whose steps walk
vertices and edges in order) sees the very arrays it saw before:

1. ``remove_infinite_values``: drop every face with a NaN/Inf corner.
2. ``merge_vertices``: corners equal after ``round(v * 10**digits)`` are one
   vertex (``digits`` from ``trimesh.tol.merge``), kept in order of first
   occurrence (``unique_rows(keep_order=True)``). Degenerate and duplicate
   faces are kept, as ``trimesh.load`` keeps them (``validate=False``).
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional, Tuple

import numpy as np

HEADER_BYTES = 84
FACE_BYTES = 50

# One binary STL record. Explicit little-endian: the format is, whatever the CPU.
_FACE_DTYPE = np.dtype(
    [("normal", "<f4", (3,)), ("corners", "<f4", (3, 3)), ("attr", "<u2")]
)
assert _FACE_DTYPE.itemsize == FACE_BYTES


def _read_binary_stl_records(path) -> Optional[np.ndarray]:
    """All ``_FACE_DTYPE`` records of a binary STL, or None (see below)."""
    path = Path(path)
    size = path.stat().st_size
    if size < HEADER_BYTES:
        return None
    with open(path, "rb") as f:
        head = f.read(HEADER_BYTES)
        n = int.from_bytes(head[80:84], "little")
        if n == 0 or size != HEADER_BYTES + n * FACE_BYTES:
            return None
        records = np.fromfile(f, dtype=_FACE_DTYPE, count=n)
    if len(records) != n:
        return None
    return records


def read_binary_stl_triangles(path) -> Optional[np.ndarray]:
    """``(n, 3, 3) float32`` corners of a binary STL, or None.

    None unless the file is exactly ``84 + 50 * n`` bytes with ``n > 0`` --
    ASCII STL, padded or truncated files are left to ``trimesh.load``.
    """
    records = _read_binary_stl_records(path)
    if records is None:
        return None
    return np.ascontiguousarray(records["corners"])


def _merge_digits() -> int:
    import trimesh

    return int(trimesh.util.decimal_to_digits(trimesh.tol.merge))


def merge_triangle_vertices(
    triangles: np.ndarray, digits: Optional[int] = None
) -> Tuple[np.ndarray, np.ndarray]:
    """Weld ``(n, 3, 3)`` triangle corners exactly as ``trimesh.load`` does.

    Returns ``(vertices float64 (v, 3), faces int64 (m, 3))``, element-for-
    element equal to ``trimesh.load(path, process=True)``'s
    ``vertices`` / ``faces`` for the same binary STL.
    """
    digits = _merge_digits() if digits is None else digits
    tris = np.asarray(triangles)
    finite = np.isfinite(tris).all(axis=(1, 2))
    if not finite.all():
        tris = tris[finite]
    corners = tris.reshape(-1, 3).astype(np.float64)
    if len(corners) == 0:
        return np.zeros((0, 3), dtype=np.float64), np.zeros((0, 3), dtype=np.int64)

    keys = np.round(corners * (10 ** digits)).astype(np.int64)
    grouped = _group_by_hash(keys)
    if grouped is None:
        grouped = _group_exact(keys)
    first, inverse = grouped

    # Groups come numbered in sort order; renumber them in order of first
    # occurrence, as unique_rows(keep_order=True) does.
    order = np.argsort(first, kind="stable")
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    vertices = corners[first[order]]
    faces = rank[inverse].reshape(-1, 3).astype(np.int64)
    return vertices, faces


def _mix64_inplace(h: np.ndarray, tmp: np.ndarray) -> None:
    """splitmix64 finalizer on uint64 *h*, in place (a bijection)."""
    for shift, mul in ((30, 0xBF58476D1CE4E5B9), (27, 0x94D049BB133111EB)):
        np.right_shift(h, np.uint64(shift), out=tmp)
        np.bitwise_xor(h, tmp, out=h)
        np.multiply(h, np.uint64(mul), out=h)
    np.right_shift(h, np.uint64(31), out=tmp)
    np.bitwise_xor(h, tmp, out=h)


def _row_hash(u: np.ndarray) -> np.ndarray:
    """One uint64 per (x, y, z) uint64 row: mix(mix(mix(x) ^ y) ^ z).

    Chained, not a xor of per-column products: that cheaper combine collided
    on ~17% of a sphere's vertices (related coordinates), which only costs
    speed -- collisions send the caller to the exact path -- but all of it."""
    h = u[:, 0] + np.uint64(0x9E3779B97F4A7C15)
    tmp = np.empty_like(h)
    _mix64_inplace(h, tmp)
    np.bitwise_xor(h, u[:, 1], out=h)
    _mix64_inplace(h, tmp)
    np.bitwise_xor(h, u[:, 2], out=h)
    _mix64_inplace(h, tmp)
    return h


def _group_by_hash(keys: np.ndarray):
    """Group equal int64 rows by sorting one 64-bit hash per row.

    Returns ``(first, inverse)``: for each group the lowest row index holding
    it, and each row's group number. Returns None if two different rows share
    a hash (then the caller groups exactly); that check makes the result
    exact, the hash only makes it fast.
    """
    u = keys.view(np.uint64)
    with np.errstate(over="ignore"):
        h = _row_hash(u)
    # Stable: within a run of equal hashes rows stay in index order, so a
    # run's first element is that group's first occurrence.
    order = np.argsort(h, kind="stable")
    hs = h[order]
    starts = np.empty(len(hs), dtype=bool)
    starts[0] = True
    np.not_equal(hs[1:], hs[:-1], out=starts[1:])
    # Exactness: every row must equal the row before it in its hash run. One
    # contiguous row gather is far cheaper than per-column fancy indexing.
    ks = keys[order]
    differs = (ks[1:] != ks[:-1]).any(axis=1)
    del ks
    if (differs & ~starts[1:]).any():
        return None
    group_sorted = np.cumsum(starts) - 1
    inverse = np.empty(len(keys), dtype=np.int64)
    inverse[order] = group_sorted
    first = order[starts]
    return first, inverse


def _group_exact(keys: np.ndarray):
    """Exact fallback for a hash collision: np.unique on whole rows."""
    rows = np.ascontiguousarray(keys).view(np.dtype((np.void, keys.dtype.itemsize * 3))).ravel()
    _, first, inverse = np.unique(rows, return_index=True, return_inverse=True)
    return first, inverse.reshape(-1)


def load_binary_stl_mesh(path) -> Optional["trimesh.Trimesh"]:
    """A binary STL as ``trimesh.load(path)`` gives it, or None.

    The file is read and welded with numpy and built with ``process=False``:
    vertices, faces and face_normals equal what ``trimesh.load(process=True)``
    gives. The file's own normals are handed to trimesh just as its STL loader
    does, so trimesh applies the same rule to them (kept when they agree with
    the winding, recomputed when not); they are filtered by the same
    finite-corner mask the weld uses. None for anything the binary reader
    turns down (ASCII, length mismatch, zero faces): the caller leaves those
    to ``trimesh.load`` (intraoral-scan-confirm-perf D1).
    """
    import trimesh

    records = _read_binary_stl_records(path)
    if records is None:
        return None
    tris = np.ascontiguousarray(records["corners"])
    normals = records["normal"]
    finite = np.isfinite(tris).all(axis=(1, 2))
    if not finite.all():
        normals = normals[finite]
    vertices, faces = merge_triangle_vertices(tris)
    return trimesh.Trimesh(
        vertices=vertices, faces=faces, face_normals=normals, process=False
    )


def face_normals(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Unit right-hand-rule normals, float32; zero for degenerate faces."""
    v = np.asarray(vertices, dtype=np.float64)
    tri = v[np.asarray(faces)]
    with np.errstate(invalid="ignore", over="ignore"):
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        length = np.linalg.norm(n, axis=1)
    ok = np.isfinite(length) & (length > 0)
    n[ok] /= length[ok, None]
    n[~ok] = 0.0
    return n.astype(np.float32)


def write_binary_stl(path, vertices: np.ndarray, faces: np.ndarray, header: bytes = b"") -> None:
    """Write an indexed mesh as a binary STL in one buffer."""
    with open(path, "wb") as f:
        _write_binary_stl_to(f, vertices, faces, header)


def _write_binary_stl_to(f, vertices: np.ndarray, faces: np.ndarray, header: bytes = b"") -> None:
    faces = np.asarray(faces)
    records = np.zeros(len(faces), dtype=_FACE_DTYPE)
    records["normal"] = face_normals(vertices, faces)
    records["corners"] = np.asarray(vertices, dtype=np.float32)[faces]
    f.write(header[:80].ljust(80, b"\x00"))
    f.write(np.uint32(len(faces)).astype("<u4").tobytes())
    f.write(records.data)


# ---------------------------------------------------------------------------
# Indexed mesh: the page's own two tables, sent as they are (indexed-mesh-upload)
# ---------------------------------------------------------------------------
#
# magic "DSIMESH1" | uint32 vertices | uint32 triangles
# | float32 x,y,z per vertex | uint32 a,b,c per triangle      (little-endian)
#
# About 36% of the STL's size, and the corners need no welding: only the
# vertex table is checked, a sixth of the rows.

INDEXED_SUFFIX = ".imesh"
INDEXED_MAGIC = b"DSIMESH1"
_INDEXED_HEADER_BYTES = 16


def is_indexed_mesh(source) -> bool:
    """Whether *source* (bytes or a path) starts with the indexed-mesh magic."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source[:8]) == INDEXED_MAGIC
    with open(source, "rb") as f:
        return f.read(8) == INDEXED_MAGIC


def parse_indexed_mesh(data) -> Tuple[np.ndarray, np.ndarray]:
    """The two tables as stored: ``(v, 3) float32`` and ``(n, 3) uint32``.

    ValueError when the sizes disagree or a triangle points past the vertex
    table: native code downstream indexes with these numbers unchecked.
    """
    if len(data) < _INDEXED_HEADER_BYTES or not is_indexed_mesh(data):
        raise ValueError("not an indexed mesh")
    n_vertices, n_faces = (int(n) for n in np.frombuffer(data, "<u4", 2, 8))
    if n_faces == 0:
        raise ValueError("indexed mesh declares no triangles")
    expected = _INDEXED_HEADER_BYTES + (n_vertices + n_faces) * 12
    if len(data) != expected:
        raise ValueError(
            f"indexed mesh size {len(data)} does not match its header ({expected} bytes)"
        )
    vertices = np.frombuffer(data, "<f4", n_vertices * 3, _INDEXED_HEADER_BYTES).reshape(-1, 3)
    faces = np.frombuffer(
        data, "<u4", n_faces * 3, _INDEXED_HEADER_BYTES + n_vertices * 12
    ).reshape(-1, 3)
    if int(faces.max()) >= n_vertices:
        raise ValueError("indexed mesh has a triangle pointing past its vertex table")
    return vertices, faces


def read_indexed_mesh(path) -> Tuple[np.ndarray, np.ndarray]:
    """``(vertices float64, faces int64)``, element-for-element what
    ``merge_triangle_vertices`` gives for an STL of the same triangles.

    The page welds by exact coordinates, this backend by coordinates rounded to
    ``tol.merge``, and the page reorders triangles for its ray casts. So the
    table still gets the backend's weld (on vertices, not corners) and its
    order of first use; everything downstream then sees the arrays it always saw.
    """
    vertices, faces = parse_indexed_mesh(Path(path).read_bytes())
    finite = np.isfinite(vertices).all(axis=1)
    if not finite.all():
        faces = faces[finite[faces].all(axis=1)]
        vertices = np.where(finite[:, None], vertices, 0)  # unused now; dropped below
    if len(faces) == 0:
        return np.zeros((0, 3), dtype=np.float64), np.zeros((0, 3), dtype=np.int64)
    corners = faces.ravel()

    keys = np.round(vertices.astype(np.float64) * (10 ** _merge_digits())).astype(np.int64)
    grouped = _group_by_hash(keys)
    first, inverse = grouped if grouped is not None else _group_exact(keys)
    if len(first) < len(vertices):
        corners = inverse[corners]
        n_groups = len(first)
    else:
        n_groups = len(vertices)

    # First corner using each vertex: written back to front, the first use lands last.
    unused = len(corners)
    first_corner = np.full(n_groups, unused, dtype=np.int64)
    first_corner[corners[::-1]] = np.arange(len(corners) - 1, -1, -1)
    order = np.argsort(first_corner, kind="stable")
    order = order[: int(np.count_nonzero(first_corner < unused))]
    rank = np.empty(n_groups, dtype=np.int64)
    rank[order] = np.arange(len(order))
    # The coordinates of the first corner itself, as the weld keeps them.
    kept = vertices[faces.ravel()[first_corner[order]]].astype(np.float64)
    return kept, rank[corners].reshape(-1, 3)


def write_indexed_mesh(path, vertices: np.ndarray, faces: np.ndarray) -> None:
    """Write a mesh as the two tables."""
    vertices = np.asarray(vertices, dtype="<f4")
    faces = np.asarray(faces, dtype="<u4")
    with open(path, "wb") as f:
        f.write(INDEXED_MAGIC)
        f.write(np.array([len(vertices), len(faces)], dtype="<u4").tobytes())
        f.write(np.ascontiguousarray(vertices).tobytes())
        f.write(np.ascontiguousarray(faces).tobytes())


def indexed_to_stl_bytes(data) -> bytes:
    """The same triangles as a binary STL, for the engine, which reads only that."""
    vertices, faces = parse_indexed_mesh(data)
    buffer = io.BytesIO()
    _write_binary_stl_to(buffer, vertices, faces)
    return buffer.getvalue()


def engine_copy(stl_path) -> Path:
    """The file to hand an engine: the STL when there is one, else the tables
    landed in its place (config.engines_read_tables)."""
    stl_path = Path(stl_path)
    return stl_path if stl_path.exists() else stl_path.with_suffix(INDEXED_SUFFIX)


def backend_copy(stl_path) -> Path:
    """The indexed tables kept beside a job's STL, else the STL itself."""
    tables = Path(stl_path).with_suffix(INDEXED_SUFFIX)
    return tables if tables.exists() else Path(stl_path)
