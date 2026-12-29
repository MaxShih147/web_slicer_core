"""Models kept by content, so the page sends each one once (openspec: model-store).

A model is the page's own two tables (``stl_io`` indexed mesh), stored under
the SHA-256 of that file. A job names the model and says where it stands: a
4x4 matrix, column-major, as three.js keeps ``matrixWorld``. The placed copy
is made here, with the arithmetic three.js uses, so it is the file the page
would have uploaded.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .config import JOBS_DIR, KEEP_DAYS  # KEEP_DAYS: a model nobody asked for goes after this
from .stl_io import (
    INDEXED_SUFFIX,
    _FACE_DTYPE,
    parse_indexed_mesh,
    write_indexed_mesh,
)

logger = logging.getLogger(__name__)

STORE_DIR = JOBS_DIR / ".model_store"  # "." is not a job-id character

_KEY_RE = re.compile(r"^[0-9a-f]{64}$")
_CHUNK = 4 * 1024 * 1024
Placed = Tuple[str, Sequence[float]]  # (key, matrix)


def is_key(key) -> bool:
    return isinstance(key, str) and bool(_KEY_RE.match(key))


def path_of(key: str) -> Path:
    if not is_key(key):
        raise ValueError("not a model key")
    return STORE_DIR / f"{key}{INDEXED_SUFFIX}"


def has(key: str) -> bool:
    """Whether the model is here. Asking counts as use: it is kept KEEP_DAYS more."""
    if not is_key(key):
        return False
    path = path_of(key)
    try:
        os.utime(path)
    except OSError:
        return False
    return True


def missing(keys: Iterable[str]) -> List[str]:
    return [key for key in keys if not has(key)]


# How far the last row may be from 0 0 0 1. The page multiplies matrices in
# float64, which leaves errors near 1e-16 there; _placed divides by that row,
# as three.js does, so a model still lands where the page shows it.
_LAST_ROW_TOL = 1e-9


def matrix_problem(matrix) -> Optional[str]:
    """Why *matrix* cannot place a model, or None. Affine only: the last row is
    0 0 0 1, give or take rounding."""
    if not isinstance(matrix, (list, tuple)) or len(matrix) != 16:
        return "matrix must be 16 numbers"
    try:
        values = [float(v) for v in matrix]
    except (TypeError, ValueError):
        return "matrix must be 16 numbers"
    if not all(np.isfinite(values)):
        return "matrix holds a number that is not finite"
    if max(abs(values[3]), abs(values[7]), abs(values[11]), abs(values[15] - 1.0)) > _LAST_ROW_TOL:
        return "matrix is not affine"
    return None


def _file_key(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _temp_path() -> Path:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    return STORE_DIR / f".{uuid.uuid4().hex}.tmp"


def put_stream(key: str, chunks: Iterable[bytes]) -> None:
    """Keep an uploaded model under *key*.

    ValueError when the bytes are not an indexed mesh or do not hash to *key*:
    a wrong key would hand some later job another model.
    """
    target = path_of(key)
    tmp = _temp_path()
    digest = hashlib.sha256()
    try:
        with open(tmp, "wb") as f:
            for chunk in chunks:
                digest.update(chunk)
                f.write(chunk)
        if digest.hexdigest() != key:
            raise ValueError("content does not match its key")
        parse_indexed_mesh(memoryview(np.memmap(tmp, dtype=np.uint8, mode="r")))
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def adopt_file(path) -> str:
    """Keep the indexed mesh at *path* (a job's own result) and return its key."""
    key = _file_key(path)
    target = path_of(key)
    if has(key):
        return key
    tmp = _temp_path()
    try:
        try:
            os.link(path, tmp)  # same volume: no second copy on disk
        except OSError:
            shutil.copyfile(path, tmp)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return key


def _placed(key: str, matrix: Sequence[float]) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The model's tables where *matrix* puts it - float32 vertices, uint32
    faces - and the same vertices before rounding (float64).

    three.js Vector3.applyMatrix4, term for term in float64 and then rounded
    to float32, so the numbers are the ones the page's own export held. A
    mirroring matrix turns the solid inside-out; swapping each triangle's last
    two corners puts it right, as the page's withOutwardWinding does.
    """
    vertices, faces = parse_indexed_mesh(memoryview(np.fromfile(path_of(key), dtype=np.uint8)))
    e = [float(v) for v in matrix]
    x, y, z = (vertices[:, i].astype(np.float64) for i in range(3))
    w = 1.0 / (e[3] * x + e[7] * y + e[11] * z + e[15])
    exact = np.empty(vertices.shape, dtype=np.float64)
    exact[:, 0] = (e[0] * x + e[4] * y + e[8] * z + e[12]) * w
    exact[:, 1] = (e[1] * x + e[5] * y + e[9] * z + e[13]) * w
    exact[:, 2] = (e[2] * x + e[6] * y + e[10] * z + e[14]) * w
    linear = np.array([e[0:3], e[4:7], e[8:11]])
    if np.linalg.det(linear) < 0:
        faces = faces[:, [0, 2, 1]]
    return exact.astype(np.float32), faces, exact


def _placed_tables(key: str, matrix: Sequence[float]) -> Tuple[np.ndarray, np.ndarray]:
    vertices, faces, _ = _placed(key, matrix)
    return vertices, faces


def _exporter_normals(exact: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Each triangle's normal as three.js STLExporter writes it: from the
    placed vertices before they are rounded, (C - B) x (A - B), unit length.

    The engine was always given these. A normal worked out from the rounded
    corners differs in its last bits, and that moved one layer in 367 by a
    pixel in the comparison this was written against.
    """
    a, b, c = exact[faces[:, 0]], exact[faces[:, 1]], exact[faces[:, 2]]
    cb, ab = c - b, a - b
    normal = np.empty_like(cb)
    normal[:, 0] = cb[:, 1] * ab[:, 2] - cb[:, 2] * ab[:, 1]
    normal[:, 1] = cb[:, 2] * ab[:, 0] - cb[:, 0] * ab[:, 2]
    normal[:, 2] = cb[:, 0] * ab[:, 1] - cb[:, 1] * ab[:, 0]
    length = np.sqrt(normal[:, 0] * normal[:, 0] + normal[:, 1] * normal[:, 1] + normal[:, 2] * normal[:, 2])
    length[length == 0] = 1.0
    return (normal * (1.0 / length)[:, None]).astype(np.float32)


def _placed_tables_from_file(path) -> Tuple[np.ndarray, np.ndarray]:
    """The two tables of any indexed-mesh file, as stored (tests read a job's input with it)."""
    return parse_indexed_mesh(memoryview(np.fromfile(path, dtype=np.uint8)))


def write_placed(items: Sequence[Placed], stl_path=None, tables_path=None) -> None:
    """Write the placed models, in the order given, as one binary STL and/or
    as the two tables. Both hold the same triangles in the same order, so an
    engine reads the same model from either.

    Runs in a compute process: a 10M model is 190 MB in and 500 MB out.
    """
    placed = [_placed(key, matrix) for key, matrix in items]
    if tables_path is not None and len(placed) == 1:
        write_indexed_mesh(tables_path, *placed[0][:2])
    elif tables_path is not None:
        starts = np.cumsum([0] + [len(vertices) for vertices, _, _ in placed[:-1]])
        write_indexed_mesh(
            tables_path,
            np.concatenate([vertices for vertices, _, _ in placed]),
            np.concatenate([faces + np.uint32(start) for (_, faces, _), start in zip(placed, starts)]),
        )
    if stl_path is None:
        return
    with open(stl_path, "wb") as f:
        f.write(b"\x00" * 80)
        f.write(np.uint32(sum(len(faces) for _, faces, _ in placed)).astype("<u4").tobytes())
        for vertices, faces, exact in placed:
            records = np.zeros(len(faces), dtype=_FACE_DTYPE)
            records["normal"] = _exporter_normals(exact, faces)
            records["corners"] = vertices[faces]
            f.write(records.data)


def purge_stale(now: Optional[float] = None) -> int:
    """Remove models unused for KEEP_DAYS, and temp files a crash left. Returns how many."""
    if not STORE_DIR.is_dir():
        return 0
    limit = (time.time() if now is None else now) - KEEP_DAYS * 86400
    removed = 0
    for entry in STORE_DIR.iterdir():
        try:
            if entry.stat().st_mtime < limit:
                entry.unlink()
                removed += 1
        except OSError as exc:
            logger.warning("Could not remove stored model %s: %s", entry.name, exc)
    return removed
