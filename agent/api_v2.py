"""
API v2 endpoints - DS-Online compatible API.

This module provides API endpoints that match the DS-Online frontend's expected format.
Both v1 (/api/jobs) and v2 (/api/v2/slices) share the same underlying job manager.
"""

import asyncio
import io
import json
import logging
import math
import shutil
import time
import traceback as tb
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Literal, Optional, Tuple

if TYPE_CHECKING:
    from .prz_decoder import PrzFile

import trimesh
from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.concurrency import iterate_in_threadpool

from .error_codes import ALL as ALL_ERROR_CODES
from . import model_store, param_rules
from .config import JOBS_DIR, engines_read_tables
from .compute_process import run_in_process
from .errors import (
    job_cancelled,
    job_timeout,
    APIError,
    ProcessingError,
    config_validation_error,
    error_for,
    factory_registry,
    file_not_found,
    internal_error,
    invalid_model,
    job_already_executed,
    job_not_found,
    job_still_processing,
    missing_body,
    model_not_found,
    no_drain_holes,
    no_hex_grid_cells,
    support_param_invalid,
    support_point_param_invalid,
    validation_error,
)
from . import profiling
from .jobs import (
    create_job,
    create_job_id,
    delete_trash,
    exception_text,
    get_drain_holes_path,
    get_hollow_mesh_path,
    get_input_model_path,
    get_job_dir,
    get_job_progress,
    get_support_points_path,
    job_exists,
    job_folder_expired,
    job_in_engine_queue,
    list_job_ids,
    list_trash,
    move_job_to_trash,
    touch_job,
    read_job_status,
    run_slicing,
    run_support_generation,
    run_support_points_export,
    run_hollow_generation,
    run_cut_operation,
    write_job_status,
)
from .models import (
    SUPPORT_POINT_RADIUS_FLOOR_F32,
    SUPPORT_POSITIVE_FIELDS,
    SUPPORT_SIZE_FLOOR_MM,
    BooleanOperation,
    JobStatus,
    SLAConfig,
    _extract_prz_timing_config,
    gate_blur,
)
from .engine_job_queue import get_engine_job_queue
from .sla_operations import (
    BASE_TIMEOUT_SEC,
    GUIDE_ORIENT_TIMEOUT_SEC,
    MODEL_CHECK_TIMEOUT_SEC,
    MODEL_PLACE_TIMEOUT_SEC,
    ORTHO_STEP_TIMEOUT_SEC,
    EngineTimeoutError,
    time_limit,
    generate_drain_holes,
    generate_hex_grid,
    load_trimesh,
    parse_binary_stl,
    perform_boolean,
    write_binary_stl,
    braces_output_dir,
    pad_output_path,
    support_pillars_output_path,
    support_tree_output_path,
    write_prior_supports_input,
    write_support_points_input,
)
from .stl_io import INDEXED_SUFFIX, indexed_to_stl_bytes, is_indexed_mesh, parse_indexed_mesh

logger = logging.getLogger(__name__)


# ============================================================================
# V2 API Models (DS-Online compatible)
# ============================================================================

class V2Response(BaseModel):
    """Standard v2 response wrapper."""
    success: bool
    message: Optional[str] = None
    data: Optional[Dict[str, Any]] = None


class V2SliceCreateRequest(BaseModel):
    """Request to create a new slice job."""
    config: Optional[Dict[str, Any]] = None
    # Full Mechado config (Title Case "Print.*") for PRZ physical print-time sync;
    # kept separate from the snake_case slicing `config`. Optional / backward-compatible.
    prz_config: Optional[Dict[str, Any]] = None
    # Per-job geometry: model bounding-box center offset [x, y] from display center.
    # Frontend-only value (not part of the reusable Mechado printer profile), so it
    # rides as a top-level field rather than being injected into prz_config.
    center: Optional[List[float]] = None


class V2ConfigUpdateRequest(BaseModel):
    """Request to update slice job config."""
    config: Dict[str, Any]
    isAppend: bool = True
    # Full Mechado config (Title Case "Print.*") for PRZ physical print-time sync;
    # kept separate from the snake_case slicing `config`. Optional / backward-compatible.
    prz_config: Optional[Dict[str, Any]] = None


class SupportParamValidateRequest(BaseModel):
    """POST /support-params/validate — spec: "整組參數，不做白名單". Every
    SLAConfig field (snake_case, matching SupportEditor.vue's data-field
    attributes) rides as a top-level key alongside the four control fields
    below; extra="allow" is what makes that possible without a whitelist."""
    model_config = ConfigDict(extra="allow")

    flow: Literal["support", "slice", "slice_imported"]
    manual_point_count: Optional[int] = None
    per_point: Optional[List[Dict[str, Any]]] = None
    printer_bounds: Optional[Dict[str, float]] = None


class ValidateProblemOut(BaseModel):
    code: str
    fields: List[str]
    suggestion: str
    values: Dict[str, float] = {}


class ClampedFieldOut(BaseModel):
    field: str
    original: float
    effective: float


class SupportParamValidateResponse(BaseModel):
    ok: bool
    problems: List[ValidateProblemOut]
    clamped: List[ClampedFieldOut]
    unknown: List[str]


class V2ModelsAddRequest(BaseModel):
    """Request to add models to a slice job."""
    models: List[Dict[str, Any]]


class V2StoredModel(BaseModel):
    """A model in the model store, and where it stands (model-store)."""
    key: str
    matrix: List[float]


class V2StoredModelsRequest(BaseModel):
    """The models of a job, by key. Several make one plate, in this order."""
    models: List[V2StoredModel]


class V2ModelsMissingRequest(BaseModel):
    keys: List[str]


class V2CutRequest(BaseModel):
    """Request to cut model at a specified Z height."""
    cut_height: float
    keep_mode: str = "both"  # "both", "upper", or "lower"


class V2ExtendBottomRequest(BaseModel):
    """Request to extend bottom vertices of hollow mesh."""
    bottom_z_threshold: float = 0.5  # mm above mesh min Z to select vertices
    extension_distance: float = 10.0  # mm to extend downward


class V2BooleanRequest(BaseModel):
    """Request for boolean operation on two meshes."""
    operation: str = "difference"  # "union", "difference", or "intersection"


class V2GenerateDrainHolesRequest(BaseModel):
    """Request to generate drain hole cylinders at hex grid wall edges."""
    hex_cell_radius: float = 5.0
    wall_thickness: float = 1.0
    grid_count: int = 10
    drain_radius: float = 1.5
    bottom_z: float = 0.0


class V2GenerateHexGridRequest(BaseModel):
    """Request to generate honeycomb hex grid infill mesh."""
    hex_cell_radius: float = 5.0
    wall_thickness: float = 1.0
    grid_count: int = 10
    pyramid_height: float = 3.0
    fallback_height: float = 20.0
    bottom_z: float = 0.0


class V2OrthoProcessRequest(BaseModel):
    """Request for consolidated ortho processing pipeline."""
    hollowing_min_thickness: float = 3.0
    hollowing_quality: float = 0.5
    hollowing_closing_distance: float = 2.0
    bottom_z_threshold: float = 0.5
    extension_distance: float = 10.0
    hex_cell_radius: float = 5.0
    hex_wall_thickness: float = 1.0
    hex_grid_count: int = 10
    hex_pyramid_height: float = 3.0
    drain_hole_radius: float = 1.5
    # Chamfer a flat base that has none before hollowing (openspec:
    # auto-process-base-chamfer). Older frontends leave it out: no change.
    chamfer_base: bool = False


# ============================================================================
# V2 Job State (in-memory for pending jobs before execute)
# ============================================================================

# Store for jobs that are created but not yet executed
# Key: job_id, Value: {config: dict, models: list, status: str}
_pending_jobs: Dict[str, Dict[str, Any]] = {}

# Store for parsed PRZ file sessions
# Key: session_id (UUID v4 str)
# Value: (PrzFile, last_access_timestamp)  — PrzFile holds a memoryview into the raw bytes
_prz_sessions: Dict[str, Tuple["PrzFile", float]] = {}


# ============================================================================
# Helpers
# ============================================================================

def _require_pending(job_id: str) -> dict:
    """Return pending job dict, or raise JOB_NOT_FOUND / JOB_ALREADY_EXECUTED."""
    if job_id in _pending_jobs:
        _touch_pending(job_id)
        return _pending_jobs[job_id]
    if job_exists(job_id):
        raise job_already_executed(job_id)
    raise job_not_found(job_id)


_STL_HEADER_BYTES = 84
_STL_FACE_BYTES = 50
# admesh reads bytes 84..211 to decide binary vs ASCII: any byte > 127 there
# means binary (bundled_deps/admesh/admesh/stlinit.cpp, stl_open_count_facets).
_ADMESH_SNIFF = slice(84, 84 + 128)
# UTF-8 BOM and whitespace that may precede "solid" in an ASCII STL.
_STL_LEADING_JUNK = bytes([0xEF, 0xBB, 0xBF, 0x20, 0x09, 0x0D, 0x0A])


def _stl_problem(content: bytes) -> Optional[str]:
    """Why *content* is not an STL the engine will read as intended, or None.

    Header and size only -- no mesh is parsed (agent-large-model-perf D2,
    spec stl-upload-validation). The rules follow how slicer-engine's admesh
    reads the file, not the frontend import check:

    * binary: admesh takes the facet count from the FILE SIZE, not the header,
      so a binary STL is accepted only when its size is exactly
      84 + 50 * header_count. Trailing bytes a multiple of 50 long would
      otherwise be sliced as extra (garbage) triangles.
    * ASCII: accepted only when admesh would also read it as ASCII (no byte
      > 127 in bytes 84..211), it starts with "solid" (up to 5 leading BOM /
      whitespace bytes allowed) and holds at least one "facet".
    """
    # add_models_to_slice_job() stores whatever the JSON body held (a str, a
    # list, ...); only real bytes can be an STL.
    if not isinstance(content, (bytes, bytearray, memoryview)):
        return f"expected file bytes, got {type(content).__name__}"
    content = bytes(content)
    size = len(content)
    if size >= _STL_HEADER_BYTES:
        faces = int.from_bytes(content[80:84], "little")
        if faces > 0 and size == _STL_HEADER_BYTES + faces * _STL_FACE_BYTES:
            return None
    if any(b > 127 for b in content[_ADMESH_SNIFF]):
        # Only reachable with size > 84: the sniff window starts at byte 84.
        faces = int.from_bytes(content[80:84], "little")
        if faces == 0:
            return "binary STL declares no triangles"
        return (
            f"binary STL size {size} does not match its header "
            f"({faces} triangles need exactly {_STL_HEADER_BYTES + faces * _STL_FACE_BYTES} bytes)"
        )
    # At most 5 leading BOM / whitespace bytes, as three's STLLoader allows.
    if content[:10].lstrip(_STL_LEADING_JUNK)[:5].lower() != b"solid":
        return "not a binary STL and does not start with 'solid'"
    if content.find(b"facet") == -1:
        return "ASCII STL contains no triangles"
    return None


def _stl_problem_reason(content: Any) -> Optional[str]:
    """BAD_HEADER / TRUNCATED / EMPTY for content _stl_problem() turned down,
    or None when it is none of these (data.reason is then left out)."""
    if not isinstance(content, (bytes, bytearray, memoryview)):
        return None
    content = bytes(content)
    size = len(content)
    if size == 0:
        return "EMPTY"
    if content[:10].lstrip(_STL_LEADING_JUNK)[:5].lower() == b"solid" and content.find(b"facet") == -1:
        return "EMPTY"
    if size < _STL_HEADER_BYTES:
        return "BAD_HEADER"
    faces = int.from_bytes(content[80:84], "little")
    if faces == 0:
        return "EMPTY"
    # Text or random bytes read as a count give billions of triangles; a real
    # count stays under 2**24 (an 800 MB file).
    if faces >= 1 << 24:
        return "BAD_HEADER"
    if size < _STL_HEADER_BYTES + faces * _STL_FACE_BYTES:
        return "TRUNCATED"
    return None


_MODEL_SUFFIXES = (".stl", INDEXED_SUFFIX)


def _validate_model_bytes(content: bytes, field: str = "model") -> None:
    """Raise invalid_model unless *content* is a sound indexed mesh or STL."""
    if not is_indexed_mesh(content):
        _validate_stl_bytes(content, field)
        return
    try:
        parse_indexed_mesh(content)
    except ValueError as exc:
        raise invalid_model(f"{field}: {exc}")


def _validate_stl_bytes(content: bytes, field: str = "model") -> None:
    """Raise invalid_model if *content* is not an STL the engine reads as intended."""
    problem = _stl_problem(content)
    if problem is not None:
        raise error_for(
            "INVALID_MODEL",
            message=f"{field} STL content is corrupted or format is invalid: {problem}",
        ).with_context(reason=_stl_problem_reason(content))


def _config_validation_message(exc: ValidationError) -> str:
    """add-support-param-validation Task 4.2: field name(s) + reason for a
    SLAConfig construction failure, e.g. 'pad_wall_slope: pad_wall_slope must
    be between 45 and 90 degrees, got 35'. Never called with an empty
    ValidationError (pydantic always reports at least one error)."""
    return "; ".join(
        f"{'.'.join(str(loc) for loc in err['loc'])}: {err['msg']}" for err in exc.errors()
    )


def _is_support_param_error(err: Dict[str, Any]) -> bool:
    """fix-support-zero-param-engine-hang D2: does this pydantic error belong
    to one of SUPPORT_POSITIVE_FIELDS? Only loc[0] is checked, not the error
    type, so any future constraint on these fields maps the same way. A
    model_validator error has an empty loc and is never a support error."""
    loc = err.get("loc") or ()
    return len(loc) >= 1 and loc[0] in SUPPORT_POSITIVE_FIELDS


def _config_error_from_validation(exc: ValidationError) -> APIError:
    """Turn an SLAConfig ValidationError into the API error to raise.

    SUPPORT_PARAM_INVALID if ANY failing field is a support positive field
    (with every error, support or not, listed in data.errors), otherwise
    CONFIG_VALIDATION_ERROR exactly as before. data.errors carries only
    loc/msg: exc.errors() items can hold a ValueError in ctx, which is not
    JSON-serialisable."""
    errors = exc.errors()
    message = _config_validation_message(exc)
    if any(_is_support_param_error(err) for err in errors):
        details = [{"loc": list(err["loc"]), "msg": err["msg"]} for err in errors]
        return support_param_invalid(message, errors=details)
    # A model_validator error has an empty loc: no field to name.
    fields = list(dict.fromkeys(str(err["loc"][0]) for err in errors if err["loc"]))
    return config_validation_error(message).with_context(fields=fields)


def _save_model_to_job(model_data: dict, input_path) -> None:
    """Write model bytes to *input_path*, raising INVALID_MODEL / VALIDATION_ERROR as needed.

    Skips _validate_stl_bytes() only when
    model_data["validated"] is exactly True — set solely by upload_model_file()
    right after that same content already passed _validate_stl_bytes() once.
    Any other source (add_models_to_slice_job() accepting arbitrary request bodies, or a future
    write point that forgets to set the flag) defaults to "needs validation"
    (missing key, False, or any non-True value) and gets the full parse here —
    this is the only validation these sources ever receive before landing on disk.
    """
    # Server-side markers first: isinstance() on a type JSON cannot produce, so
    # a request body carrying "landed"/"spooled" keys never reaches these.
    landed = model_data.get("landed")
    if isinstance(landed, _LandedModel):
        if not landed.path.is_file():
            raise model_not_found("The model saved for this job is no longer on disk")
        # Under its own kind: tables landed alone must not end up named .stl.
        target = Path(input_path).with_suffix(landed.path.suffix)
        if not _same_file(landed.path, target):
            shutil.copyfile(landed.path, target)
        return
    spooled = model_data.get("spooled")
    if isinstance(spooled, _SpooledModel):
        if not spooled.path.is_file():
            raise model_not_found("The model spooled for this job is no longer on disk")
        if model_data.get("validated") is not True:
            _validate_stl_bytes(spooled.path.read_bytes(), "model")
        # A rename on the same volume (the spool lives under JOBS_DIR); copy +
        # delete if it ever is not.
        shutil.move(str(spooled.path), str(input_path))
        del model_data["spooled"]
        model_data["landed"] = _LandedModel(Path(input_path))
        return
    if "stl_data" in model_data:
        content = model_data["stl_data"]
        if model_data.get("validated") is not True:
            _validate_stl_bytes(content, "model")
        with open(input_path, "wb") as f:
            f.write(content)
        tables = model_data.get("indexed_data")
        tables_path = Path(input_path).with_suffix(INDEXED_SUFFIX)
        # bytes only: JSON from add_models_to_slice_job() cannot hold them.
        if isinstance(tables, bytes):
            tables_path.write_bytes(tables)
        else:
            tables_path.unlink(missing_ok=True)
    elif "vertices" in model_data:
        raise validation_error("Direct vertex data is not yet supported; please use file upload")
    else:
        raise missing_body("Model must contain stl_data; please use file upload")


# ---------------------------------------------------------------------------
# Pending-job model memory (agent-large-model-perf D3, D4; spec pending-job-memory)
# ---------------------------------------------------------------------------
#
# A pending job keeps its uploaded model as bytes until something writes it to
# input/model.stl. Two things bound that memory without changing any result:
#
#  * D3: once an endpoint has landed the model and kept the job pending
#    (generate-supports, export-support-points, generate-hollow, cut), the
#    bytes are dropped and the entry points at the file it wrote.
#  * D4: bytes of a job idle past a threshold move to a spool file; the job
#    stays and later calls read the file.
#
# Both markers are instances of these private classes. JSON can only produce
# dicts/lists/strings/numbers, so a client cannot forge one through
# add_models_to_slice_job() and make the agent copy an arbitrary file.

_MODEL_BYTES_KEYS = ("stl_data", "indexed_data")
PENDING_SPOOL_DIR = JOBS_DIR / ".pending_spool"  # "." is not a job-id character
_DEFAULT_SPOOL_IDLE_SEC = 600.0
_SPOOL_SCAN_INTERVAL_SEC = 60.0


@dataclass(frozen=True)
class _LandedModel:
    path: Path


@dataclass(frozen=True)
class _SpooledModel:
    path: Path


@dataclass(frozen=True)
class _StoredModels:
    """Models from the model store, each with its placing matrix (model-store)."""
    items: Tuple[Tuple[str, Tuple[float, ...]], ...]


def _stored_models(models: List[V2StoredModel]) -> _StoredModels:
    """Check a request's stored models. MODEL_NOT_FOUND names the keys the
    store does not hold, so the page uploads those and asks again."""
    if not models:
        raise missing_body("models list is empty")
    for model in models:
        if not model_store.is_key(model.key):
            raise validation_error("model key must be a SHA-256 in lowercase hex")
        problem = model_store.matrix_problem(model.matrix)
        if problem is not None:
            raise validation_error(problem)
    gone = model_store.missing(model.key for model in models)
    if gone:
        raise model_not_found(f"Not in the model store: {', '.join(gone)}")
    return _StoredModels(tuple((m.key, tuple(float(v) for v in m.matrix)) for m in models))


async def _caller_gone(http: Request) -> None:
    """Return when the caller of ``http`` has left. The body is read by now,
    so the next thing the request receives is its disconnect.

    Not ``http.is_disconnected()``: behind the origin guard (a
    BaseHTTPMiddleware) that never turns true.
    """
    while (await http.receive())["type"] != "http.disconnect":
        pass


async def _for_caller(http: Optional[Request], work):
    """Await ``work`` for the caller of a request, and end it when the caller
    has gone (an aborted request, a closed tab): cancelling it is what kills
    the compute process. A run past its limit answers JOB_TIMEOUT.

    ``http`` is None when the endpoint function is called directly (tests).
    """
    task = asyncio.ensure_future(work)
    gone = asyncio.ensure_future(_caller_gone(http)) if http is not None else None
    try:
        await asyncio.wait({task, gone} if gone else {task}, return_when=asyncio.FIRST_COMPLETED)
        if not task.done():
            task.cancel()
            await asyncio.wait({task})
            raise job_cancelled("The caller left before the result was ready")
        return task.result()
    except EngineTimeoutError as exc:
        raise job_timeout(f"The computation was ended after {exc.timeout_sec:g} seconds") from None
    finally:
        task.cancel()  # nothing once done; a cancelled handler (shutdown) takes it along
        if gone:
            gone.cancel()


async def _compute(http: Optional[Request], limit_sec: float, fn, *args, **kwargs):
    """``fn`` in a compute process, under ``limit_sec``, for as long as the caller waits.

    A known failure (ProcessingError) is reported with its own error code.
    """
    try:
        return await _for_caller(
            http, run_in_process(fn, *args, timeout_sec=time_limit(limit_sec), **kwargs)
        )
    except ProcessingError as exc:
        raise error_for(exc.code, log_detail=str(exc)) from exc


async def _land_model(model_data: dict, input_path) -> None:
    """_save_model_to_job, plus models named by key: those are placed and
    written in a compute process, then the entry points at the file."""
    stored = model_data.get("stored")
    if not isinstance(stored, _StoredModels):
        _save_model_to_job(model_data, input_path)
        return
    gone = model_store.missing(key for key, _ in stored.items)
    if gone:
        raise model_not_found(f"Not in the model store: {', '.join(gone)}")
    tables_path = Path(input_path).with_suffix(INDEXED_SUFFIX)
    # Engines that read the tables get those alone: the STL is 0.9 s and
    # 258 MB per 5M triangles, written only to be read once.
    tables_only = await asyncio.to_thread(engines_read_tables)
    keep_tables = tables_only or len(stored.items) == 1
    if tables_only:
        Path(input_path).unlink(missing_ok=True)
    elif not keep_tables:
        tables_path.unlink(missing_ok=True)
    await _compute(
        None, MODEL_PLACE_TIMEOUT_SEC,
        model_store.write_placed,
        list(stored.items),
        None if tables_only else str(input_path),
        str(tables_path) if keep_tables else None,
    )
    del model_data["stored"]
    model_data["landed"] = _LandedModel(tables_path if tables_only else Path(input_path))


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _touch_pending(job_id: str) -> None:
    pending = _pending_jobs.get(job_id)
    if pending is not None:
        pending["last_access"] = time.monotonic()


def _release_landed_model(pending: dict, input_path) -> None:
    """Drop models[0]'s bytes once they are on disk at *input_path* (D3)."""
    models = pending.get("models") or []
    if not models or "stl_data" not in models[0]:
        return
    released = {k: v for k, v in models[0].items() if k not in _MODEL_BYTES_KEYS}
    released["landed"] = _LandedModel(Path(input_path))
    models[0] = released


def _spool_idle_seconds() -> float:
    raw = os.getenv("AGENT_PENDING_SPOOL_IDLE_SEC")
    try:
        value = float(raw) if raw is not None else _DEFAULT_SPOOL_IDLE_SEC
    except ValueError:
        return _DEFAULT_SPOOL_IDLE_SEC
    return value if value > 0 else _DEFAULT_SPOOL_IDLE_SEC


def _spool_path(job_id: str) -> Path:
    return PENDING_SPOOL_DIR / f"{job_id}.stl"


def _write_spool_file(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _discard_spool(job_id: str) -> None:
    try:
        _spool_path(job_id).unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Could not remove spool file for job %s: %s", job_id, exc)


def clear_pending_spool() -> None:
    """Startup: _pending_jobs is empty, so every spool file is an orphan."""
    if not PENDING_SPOOL_DIR.is_dir():
        return
    for entry in PENDING_SPOOL_DIR.iterdir():
        try:
            entry.unlink()
        except OSError as exc:
            logger.warning("Could not remove stale spool file %s: %s", entry.name, exc)


async def _spool_idle_pending_jobs(now: Optional[float] = None) -> int:
    """Move models[0] bytes of idle pending jobs to spool files (D4).

    Returns how many jobs were spooled. A job touched, removed or changed
    while its file was being written is left as it was and the file dropped.
    """
    now = time.monotonic() if now is None else now
    idle = _spool_idle_seconds()
    spooled = 0
    for job_id, pending in list(_pending_jobs.items()):
        models = pending.get("models") or []
        if not models or "stl_data" not in models[0]:
            continue
        last = pending.get("last_access")
        if last is None:
            # Created outside create_slice_job (tests): start the clock now.
            pending["last_access"] = now
            continue
        if now - last < idle:
            continue
        model = models[0]
        data = model["stl_data"]
        if not isinstance(data, (bytes, bytearray)):
            continue  # a raw JSON value from add_models; nothing worth spooling
        path = _spool_path(job_id)
        try:
            await asyncio.to_thread(_write_spool_file, path, bytes(data))
        except Exception as exc:
            logger.warning("Spooling idle job %s failed, kept in memory: %s", job_id, exc)
            continue
        current = _pending_jobs.get(job_id)
        if (
            current is not pending
            or not current.get("models")
            or current["models"][0] is not model
            or current.get("last_access") != last
        ):
            _discard_spool(job_id)
            continue
        # The tables are only a faster copy: an idle job drops them, and the
        # backend reads the STL instead.
        replaced = {k: v for k, v in model.items() if k not in _MODEL_BYTES_KEYS}
        replaced["spooled"] = _SpooledModel(path)
        models[0] = replaced
        spooled += 1
        logger.info("Pending job %s idle %.0fs: model moved to spool", job_id, now - last)
    return spooled


async def pending_job_spool_loop() -> None:
    """Background task started from main.lifespan, like prz_session_cleanup_loop."""
    while True:
        await asyncio.sleep(_SPOOL_SCAN_INTERVAL_SEC)
        try:
            await _spool_idle_pending_jobs()
        except Exception:
            logger.warning("Pending job spool scan failed", exc_info=True)


# ---------------------------------------------------------------------------
# Job retention (agent-job-retention D3-D5)
# ---------------------------------------------------------------------------

_RETENTION_FIRST_RUN_SEC = 60
_RETENTION_INTERVAL_SEC = 6 * 3600


def _claim_expired_job(job_id: str, retention_sec: float) -> Tuple[bool, Optional[Path]]:
    """Make an expired job stop existing: (claimed, folder left to delete).

    Must stay free of awaits: nothing may use the job between the checks and
    the rename. The folder goes first, so a rename that fails leaves the whole
    job in place instead of a folder without its pending entry.
    """
    if job_in_engine_queue(job_id):
        return False, None
    pending = _pending_jobs.get(job_id)
    if pending is not None:
        # Monotonic, unlike the folder's mtime: the two are judged separately.
        last = pending.setdefault("last_access", time.monotonic())
        if time.monotonic() - last <= retention_sec:
            return False, None

    trash = None
    if job_exists(job_id):
        if not job_folder_expired(job_id, retention_sec, submitted=pending is None):
            return False, None
        try:
            trash = move_job_to_trash(job_id)
        except OSError as exc:
            logger.warning("Could not remove expired job %s, will retry: %s", job_id, exc)
            return False, None
    elif pending is None:
        return False, None

    if pending is not None:
        del _pending_jobs[job_id]
        _discard_spool(job_id)
    return True, trash


async def remove_expired_jobs(retention_sec: float) -> int:
    """Remove every job unused for longer than *retention_sec*; returns how many."""
    for trash in list_trash():
        await asyncio.to_thread(delete_trash, trash)

    removed = 0
    for job_id in dict.fromkeys([*list_job_ids(), *_pending_jobs]):
        try:
            claimed, trash = _claim_expired_job(job_id, retention_sec)
            if claimed and (trash is None or await asyncio.to_thread(delete_trash, trash)):
                removed += 1
        except Exception:
            logger.warning("Could not remove expired job %s", job_id, exc_info=True)
        await asyncio.sleep(0)  # let requests in between jobs
    if removed:
        logger.info("Removed %d expired job(s)", removed)
    return removed


async def job_retention_loop(retention_sec: float) -> None:
    """Background task started from main.lifespan unless retention is off."""
    await asyncio.sleep(_RETENTION_FIRST_RUN_SEC)
    while True:
        try:
            await remove_expired_jobs(retention_sec)
        except Exception:
            logger.warning("Job retention round failed", exc_info=True)
        await asyncio.sleep(_RETENTION_INTERVAL_SEC)


# Derived from agent/error_codes.py + agent/errors.py at import time — no
# hand-maintained code -> factory dict (unify-error-code-registry Task 4.1).
# A registered code with no matching factory must fail HERE, at load, rather
# than silently degrading to JOB_FAILED the first time a job hits that code.
_ERROR_CODE_FACTORIES = factory_registry()

_codes_without_factories = [
    spec.code for spec in ALL_ERROR_CODES if spec.code not in _ERROR_CODE_FACTORIES
]
if _codes_without_factories:
    raise RuntimeError(
        "agent/error_codes.py declares codes with no matching factory in "
        f"agent/errors.py: {_codes_without_factories}"
    )


def _error_from_status(status_data: dict) -> APIError:
    """Return the most specific APIError for a failed job based on its stored error_code."""
    return error_for(
        status_data.get("error_code"),
        message=status_data.get("error"),
        trace_id=status_data.get("trace_id"),
    )


async def _run_step(step, *args, **kwargs):
    """Run a geometry step in a worker thread and report a known failure
    (ProcessingError) with its own error code."""
    try:
        return await asyncio.to_thread(step, *args, **kwargs)
    except ProcessingError as exc:
        raise error_for(exc.code, log_detail=str(exc)) from exc


def _job_status_or_raise(job_id: str) -> dict:
    """Read job status, raising JOB_NOT_FOUND if the job doesn't exist."""
    if not job_exists(job_id):
        raise job_not_found(job_id)
    return read_job_status(job_id)


def _require_completed(status_data: dict, job_id: str) -> None:
    """Raise the appropriate error if the job is not completed."""
    status = status_data["status"]
    if status == JobStatus.FAILED.value:
        raise error_for(
            "JOB_FAILED", message=status_data.get("error"), trace_id=status_data.get("trace_id")
        )
    if status != JobStatus.COMPLETED.value:
        raise job_still_processing()


# ============================================================================
# V2 Router
# ============================================================================

router = APIRouter(prefix="/api/v2", tags=["v2-slices"])


# --- 切片管線量測旁路（add-slice-pipeline-profiling, design D1/D3） ------------
# 計時只放在 Server-Timing header，不動任何 response body；旗標關閉時不加 header，
# 量測失敗只記 debug log。``response`` 為 None 表示被直接呼叫（非經由 HTTP），略過。


def _set_srv_handle(response: Optional[Response], started: float) -> None:
    if response is None or not profiling.is_enabled():
        return
    try:
        dur_ms = (time.perf_counter() - started) * 1000.0
        response.headers["Server-Timing"] = f"srv-handle;dur={dur_ms:.1f}"
    except Exception:
        logger.debug("srv-handle Server-Timing failed", exc_info=True)


def _set_completed_breakdown(response: Optional[Response], job_id: str) -> None:
    """COMPLETED 狀態回應：引擎分解 + since-complete（皆為後端同一 perf_counter 時鐘）。"""
    if response is None or not profiling.is_enabled():
        return
    try:
        now = time.perf_counter()
        snap = profiling.snapshot(job_id)
        if snap is None:
            return
        extra = {}
        completed_at = snap["marks"].get("completed")
        if completed_at is not None:
            extra["since-complete"] = (now - completed_at) * 1000.0
        value = profiling.server_timing(job_id, extra=extra)
        if value:
            response.headers["Server-Timing"] = value
    except Exception:
        logger.debug("status Server-Timing failed for job %s", job_id, exc_info=True)


async def _timed_prz_stream(job_id: str, job_dir, chunks):
    """包住 PRZ 編碼串流，記錄 prz-encode（第一次被拉取 → 串流結束）。

    StreamingResponse 在編碼前就送出 header，所以耗時只能寫進 profile 紀錄，
    由之後的 GET /slices/{id} 帶出（design D1）。編碼仍透過
    ``iterate_in_threadpool`` 在執行緒上跑——與 StreamingResponse 對同步
    generator 的處理相同，不會改成佔住 event loop。只在完整送完時記錄；
    中途斷線或編碼失敗不記，避免把不完整的區間當成數據。
    """
    started = time.perf_counter()
    finished = False
    try:
        async for chunk in iterate_in_threadpool(chunks):
            yield chunk
        finished = True
    finally:
        if finished:
            try:
                profiling.add_span(job_id, "prz-encode", (time.perf_counter() - started) * 1000.0)
                profiling.write_profile_json(job_id, job_dir)
            except Exception:
                logger.debug("prz-encode profiling failed for job %s", job_id, exc_info=True)


def _evict_expired_sessions() -> None:
    """Evict PRZ sessions whose last_access timestamp is older than 1800 seconds."""
    now = time.time()
    expired = [sid for sid, (_, ts) in list(_prz_sessions.items()) if now - ts > 1800]
    for sid in expired:
        _prz_sessions.pop(sid, None)
        logger.debug("PRZ session evicted (TTL): %s", sid)


async def prz_session_cleanup_loop() -> None:
    """Background task: evict PRZ sessions idle for > 30 minutes.

    Scans every 5 minutes; removes sessions whose last_access timestamp is
    older than 1800 seconds.  Call via asyncio.create_task() at app startup.
    """
    while True:
        await asyncio.sleep(300)
        _evict_expired_sessions()


@router.post("/slices", response_model=V2Response)
async def create_slice_job(request: V2SliceCreateRequest):
    """
    Create a new slice job (DS-Online compatible).

    Unlike v1, this just creates a job ID and stores initial config.
    Models are added separately, and slicing starts on execute.
    """
    try:
        # fix-support-zero-param-engine-hang D4: validate the initial config
        # before any job exists, through the DS-Online -> SLAConfig conversion
        # that /generate-supports, /export-support-points and /generate-hollow
        # use. SLAConfig only, no param_rules (some rules need support points
        # that arrive after the job is created). The converter only reads the
        # config, so what gets stored below is exactly what the caller sent.
        if request.config:
            try:
                _convert_v2_config_to_sla(request.config)
            except ValidationError as exc:  # a ValueError subclass: keep it first
                raise _config_error_from_validation(exc)
            except (TypeError, AttributeError, ValueError) as exc:
                # A malformed structure the converter can't walk, e.g.
                # "Print": null or a non-numeric "center". Rejected rather than
                # let through, so a 0 hidden in it can't reach a pending job.
                raise config_validation_error("config has an invalid structure", log_detail=str(exc))
        job_id = create_job_id()
        _pending_jobs[job_id] = {
            "config": request.config or {},
            "models": [],
            "status": "created",
            "last_access": time.monotonic(),
        }
        if request.prz_config is not None:
            _pending_jobs[job_id]["prz_config"] = request.prz_config
        if request.center is not None:
            _pending_jobs[job_id]["center"] = request.center
        return V2Response(success=True, message="Slice job created", data={"jobId": job_id})
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(str(exc))


def _raise_for_first_problem(problems: List[ValidateProblemOut]) -> None:
    """slice-config-intake Task 5.2: turn the first param_rules problem into
    the matching registry-derived APIError (422). Reuses _ERROR_CODE_FACTORIES
    (unify-error-code-registry) rather than a second code->factory mapping."""
    problem = problems[0]
    if problem.code == "SUPPORT_PARAM_INVALID":
        # Only reachable when SLAConfig itself failed, so every problem here is
        # a field validation error; list them all (support or not) in
        # data.errors, and name each field in the message, which a bare
        # pydantic msg ("Input should be ...") does not.
        raise support_param_invalid(
            "; ".join(f"{'.'.join(p.fields)}: {p.suggestion}" for p in problems),
            errors=[{"loc": p.fields, "msg": p.suggestion} for p in problems],
        )
    code = problem.code if problem.code in _ERROR_CODE_FACTORIES else "CONFIG_VALIDATION_ERROR"
    raise error_for(code, message=problem.suggestion).with_context(fields=problem.fields, values=problem.values)


@router.put("/slices/{job_id}/config", response_model=V2Response)
async def update_slice_job_config(job_id: str, request: V2ConfigUpdateRequest):
    """
    Update the config for a slice job.

    Validates against the merged (existing + incoming) config using the same
    param_rules.py / _run_param_validation() the /validate endpoint uses
    (slice-config-intake spec.md: "MUST NOT 另寫一套判斷") — a violation is
    rejected with 422 and the config is not saved. Uses the 'slice' profile
    (the superset of support_params + slice_only) since at save time it is
    not yet known whether this job will end up self-generating supports,
    importing them, or skipping them — 'slice' is the conservative choice
    that catches everything 'support' would and more.
    """
    pending = _require_pending(job_id)

    merged_config = {**pending["config"], **request.config} if request.isAppend else dict(request.config)
    validation = _run_param_validation("slice", merged_config)
    if not validation.ok:
        _raise_for_first_problem(validation.problems)

    if request.isAppend:
        pending["config"].update(request.config)
    else:
        pending["config"] = request.config

    if request.prz_config is not None:
        pending["prz_config"] = request.prz_config

    return V2Response(success=True, message="Config updated")


_SLA_CONFIG_FIELDS = set(SLAConfig.model_fields.keys())


def _run_param_validation(
    flow: str,
    raw_params: Dict[str, Any],
    *,
    manual_point_count: Optional[int] = None,
    per_point: Optional[List[Dict[str, Any]]] = None,
    printer_bounds: Optional[Dict[str, float]] = None,
) -> SupportParamValidateResponse:
    """Shared core of POST /support-params/validate and (Task 5.2) PUT
    /config's own validation — D6: pure function, no job, no disk, no engine.

    unknown[] fields are dropped before evaluation (SLAConfig.extra stays
    'ignore', design.md Non-Goal) rather than passed through; clamped[] is
    computed from the RAW pre-validation values, then merged into a full
    SLAConfig to get the actual effective values the rules run against —
    if that construction fails (a genuinely malformed value, e.g. an
    out-of-range pad_wall_slope or an unrecognised enum), each pydantic
    error becomes a problems[] entry instead of raising, so this function
    never throws.
    """
    unknown = sorted(k for k in raw_params if k not in _SLA_CONFIG_FIELDS)
    known_params = {k: v for k, v in raw_params.items() if k in _SLA_CONFIG_FIELDS}

    merged = SLAConfig().model_dump()
    merged.update(known_params)

    clamped = [
        ClampedFieldOut(field=c.field, original=c.original, effective=c.effective)
        for c in param_rules.compute_clamps(merged)
    ]

    try:
        effective = SLAConfig(**merged).model_dump()
    except ValidationError as exc:
        problems = [
            ValidateProblemOut(
                code="SUPPORT_PARAM_INVALID" if _is_support_param_error(err) else "CONFIG_VALIDATION_ERROR",
                fields=[str(loc) for loc in err["loc"]],
                suggestion=err["msg"],
            )
            for err in exc.errors()
        ]
        # fix-support-zero-param-engine-hang D2: support problems first, so
        # PUT /config's _raise_for_first_problem() raises SUPPORT_PARAM_INVALID.
        # sorted() is stable: pydantic's order holds within each group.
        problems.sort(key=lambda p: p.code != "SUPPORT_PARAM_INVALID")
        return SupportParamValidateResponse(ok=False, problems=problems, clamped=clamped, unknown=unknown)

    rule_problems = param_rules.evaluate(
        flow,
        effective,
        manual_point_count=manual_point_count,
        printer_bounds=printer_bounds,
        per_point=per_point,
    )
    problems = [
        ValidateProblemOut(code=p.code, fields=list(p.fields), suggestion=p.suggestion, values=p.values)
        for p in rule_problems
    ]
    return SupportParamValidateResponse(ok=len(problems) == 0, problems=problems, clamped=clamped, unknown=unknown)


@router.post("/support-params/validate", response_model=SupportParamValidateResponse)
async def validate_support_params(request: SupportParamValidateRequest):
    """Stateless pre-check: predicts 7 of the engine's validate() failures
    without invoking the engine (design.md D6). Never builds a job, never
    touches disk. See support-param-validation spec.md."""
    body = request.model_dump()
    flow = body.pop("flow")
    manual_point_count = body.pop("manual_point_count")
    per_point = body.pop("per_point")
    printer_bounds = body.pop("printer_bounds")
    return _run_param_validation(
        flow, body, manual_point_count=manual_point_count, per_point=per_point, printer_bounds=printer_bounds
    )


@router.post("/slices/{job_id}/models", response_model=V2Response)
async def add_models_to_slice_job(job_id: str, request: V2ModelsAddRequest):
    """
    Add models to a slice job.

    Each model should contain vertex data or a reference to an uploaded file.
    """
    pending = _require_pending(job_id)

    if not request.models:
        raise missing_body("models list is empty")

    model_ids = []
    for i, model in enumerate(request.models):
        model_id = f"model_{i}_{len(pending['models'])}"
        # "validated" is placed after **model so a client-supplied "validated"
        # key in the request body can never mark this item as pre-validated
        # (see design.md D5: this path's content is never _validate_stl_bytes()'d).
        pending["models"].append({"id": model_id, **model, "validated": False})
        model_ids.append(model_id)

    return V2Response(
        success=True,
        message=f"Added {len(model_ids)} model(s)",
        data={"modelIds": model_ids},
    )


@router.post("/slices/{job_id}/upload", response_model=V2Response)
async def upload_model_file(
    job_id: str, file: UploadFile = File(...), response: Response = None
):
    """
    Upload an STL file to a slice job.

    This is the recommended way to add models - upload the file directly.
    The file will be stored and used when execute is called.
    """
    started = time.perf_counter()
    pending = _require_pending(job_id)

    if not file or not file.filename:
        raise missing_body("No file provided")

    if not file.filename.lower().endswith(_MODEL_SUFFIXES):
        raise validation_error(f"Only {' and '.join(_MODEL_SUFFIXES)} files are supported")

    try:
        content = await file.read()
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(f"Failed to read uploaded file: {exc}")

    if not content:
        raise missing_body("Uploaded file is empty")

    model = {}
    if is_indexed_mesh(content):
        # The engine reads STL only, so the job gets one; the tables go beside
        # it for the steps this backend computes itself (stl_io.backend_copy).
        model["indexed_data"] = content
        try:
            content = await asyncio.to_thread(indexed_to_stl_bytes, content)
        except ValueError as exc:
            raise invalid_model(f"{file.filename} content is corrupted or format is invalid: {exc}")
    else:
        _validate_stl_bytes(content, file.filename)

    model_id = f"file_{len(pending['models'])}"
    model.update({
        "id": model_id,
        "filename": file.filename,
        "stl_data": content,
        "type": "file_upload",
        "validated": True,
    })
    pending["models"].append(model)

    _set_srv_handle(response, started)
    return V2Response(
        success=True,
        message=f"File '{file.filename}' uploaded",
        data={"modelId": model_id, "filename": file.filename},
    )


@router.post("/slices/{job_id}/upload-support", response_model=V2Response)
async def upload_support_file(
    job_id: str, file: UploadFile = File(...), response: Response = None
):
    """
    Upload a separate support-mesh STL for the slice job.

    The support is kept distinct from the model (it is NOT merged) and is landed
    as input/support.stl on execute. run_slicing then passes it to the slicer via
    --import-support-stl, with self-generated supports/pad disabled. Sharing the
    model's world origin (Contract A) keeps the two aligned without a transform.
    """
    started = time.perf_counter()
    pending = _require_pending(job_id)

    if not file or not file.filename:
        raise missing_body("No support file provided")

    if not file.filename.lower().endswith(".stl"):
        raise validation_error("Only .stl files are supported for supports")

    try:
        content = await file.read()
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(f"Failed to read uploaded support file: {exc}")

    if not content:
        raise missing_body("Uploaded support file is empty")

    _validate_stl_bytes(content, file.filename)

    # The engine refuses a support mesh and a support point list together, so
    # the guard has to work in both directions - not just when the list arrives
    # second.
    if pending.get("support_points") is not None:
        raise validation_error(
            "A support mesh cannot be combined with a supplied support point list"
        )

    pending["support_stl"] = content

    _set_srv_handle(response, started)
    return V2Response(
        success=True,
        message=f"Support file '{file.filename}' uploaded",
        data={"filename": file.filename, "bytes": len(content)},
    )


@router.post("/models/missing", response_model=V2Response)
async def models_missing(request: V2ModelsMissingRequest):
    """Which of these keys the model store does not hold (model-store)."""
    for key in request.keys:
        if not model_store.is_key(key):
            raise validation_error("model key must be a SHA-256 in lowercase hex")
    return V2Response(success=True, data={"missing": model_store.missing(request.keys)})


@router.put("/models/{key}", response_model=V2Response)
async def put_model(key: str, file: UploadFile = File(...)):
    """Keep a model (the two tables) under the SHA-256 of its file (model-store).

    Written to disk as it arrives, never held whole in memory.
    """
    if not model_store.is_key(key):
        raise validation_error("model key must be a SHA-256 in lowercase hex")
    if not model_store.has(key):
        try:
            await _put_model_stream(key, file)
        except ValueError as exc:
            raise invalid_model(f"model content is corrupted or format is invalid: {exc}")
    return V2Response(success=True, data={"key": key})


async def _put_model_stream(key: str, file: UploadFile) -> None:
    # UploadFile.file is the spooled temp file Starlette already wrote; reading
    # and hashing it is blocking work, so it leaves the event loop.
    def chunks():
        file.file.seek(0)
        while chunk := file.file.read(4 * 1024 * 1024):
            yield chunk

    await asyncio.to_thread(model_store.put_stream, key, chunks())


@router.post("/slices/{job_id}/stored-models", response_model=V2Response)
async def use_stored_models(job_id: str, request: V2StoredModelsRequest):
    """Give a job its model(s) from the model store, each where its matrix puts
    it. In place of POST /upload: nothing is sent but keys and matrices."""
    pending = _require_pending(job_id)
    stored = _stored_models(request.models)
    model_id = f"stored_{len(pending['models'])}"
    pending["models"].append({"id": model_id, "type": "stored", "stored": stored})
    return V2Response(success=True, message="Stored model(s) attached", data={"modelId": model_id})


@router.post("/slices/{job_id}/execute", response_model=V2Response)
async def execute_slice_job(
    job_id: str, background_tasks: BackgroundTasks, response: Response = None
):
    """
    Execute the slice job (start slicing).

    This triggers the actual slicing engine process.
    """
    started = time.perf_counter()
    if job_id not in _pending_jobs:
        if job_exists(job_id):
            raise job_already_executed(job_id)
        raise job_not_found(job_id)

    _touch_pending(job_id)
    pending = _pending_jobs[job_id]

    if not pending["models"]:
        raise model_not_found("No models have been added to this job")

    try:
        config = pending["config"]
        # Build and check the slicing config BEFORE create_job, so a rejected
        # config leaves no empty job directory and the pending job stays
        # (mechado-dimension-compensation D4). _inject_retract_overrides only
        # touches the in-memory dict (it skips keys already present, so a
        # retry is harmless) and must run before _build_sla_config, whose
        # mechado extraction reads the retract keys it fills in.
        prz_cfg = pending.get("prz_config")
        if prz_cfg is not None:
            _inject_retract_overrides(prz_cfg)
        sla_config = _build_sla_config(prz_cfg, config, pending.get("center"))
        # Mechado-supplied shrinkage never passes through PUT /config's
        # param_rules check, so run that one rule here (not the full evaluate()).
        if sla_config is not None:
            problem = param_rules.check_shrinkage_compensation(sla_config.model_dump())
            if problem is not None:
                raise error_for(problem.code, message=problem.suggestion).with_context(
                    fields=list(problem.fields), values=problem.values
                )

        job_dir = create_job(job_id)
        input_path = job_dir / "input" / "model.stl"
        await _land_model(pending["models"][0], input_path)
        # Land the separate support mesh (if uploaded) as input/support.stl.
        # run_slicing detects it and passes --import-support-stl to the slicer.
        support_blob = pending.get("support_stl")
        if support_blob:
            with open(job_dir / "input" / "support.stl", "wb") as f:
                f.write(support_blob)
        # Land a caller supplied support point list as input/support_points.json,
        # byte for byte. run_slicing passes it via --import-support-points.
        points_blob = pending.get("support_points")
        if points_blob is not None:
            write_support_points_input(job_dir, points_blob)
        prior_blob = pending.get("prior_supports")
        if prior_blob is not None:
            write_prior_supports_input(job_dir, prior_blob)
        # Persist the Mechado prz_config (NOT the snake_case slicing config) so
        # run_slicing computes the PRZ physical print time from the same source
        # as the PRZ download path. It already went through the same
        # _inject_retract_overrides pre-process as the download path above, for
        # bit-wise consistency (design D5).
        if prz_cfg is not None:
            with open(job_dir / "prz_config.json", "w") as f:
                json.dump(prz_cfg, f)
        del _pending_jobs[job_id]
        _discard_spool(job_id)
        background_tasks.add_task(run_slicing, job_id, sla_config)
        _set_srv_handle(response, started)
        return V2Response(success=True, message="Slicing started", data={"currentConfig": config})
    except APIError:
        raise
    except ValidationError as exc:
        raise _config_error_from_validation(exc)
    except Exception as exc:
        raise internal_error(str(exc))


@router.post("/slices/{job_id}/generate-supports", response_model=V2Response)
async def generate_supports_only(job_id: str, background_tasks: BackgroundTasks):
    """
    Generate support mesh only (without slicing).

    This allows users to preview supports before committing to a full slice.
    The support mesh can be fetched via GET /api/jobs/{job_id}/support.stl
    """
    if job_id not in _pending_jobs:
        if job_exists(job_id):
            status = read_job_status(job_id)
            if status.get("has_support_mesh"):
                return V2Response(success=True, message="Supports already generated", data={"hasSupportMesh": True})
        raise job_not_found(job_id)

    _touch_pending(job_id)
    pending = _pending_jobs[job_id]

    if not pending["models"]:
        raise model_not_found("No models have been added to this job")

    sla_config = await _prepare_support_job(job_id, pending)
    background_tasks.add_task(run_support_generation, job_id, sla_config)
    return V2Response(success=True, message="Support generation started", data={"currentConfig": pending["config"]})


async def _prepare_support_job(job_id: str, pending: dict) -> Optional[SLAConfig]:
    """Make the job folder of a support generation and land its inputs; returns
    the engine config to run it with. Shared with the one-click job, which runs
    the generation itself instead of handing it to the queue."""
    try:
        job_dir = create_job(job_id)
        input_path = job_dir / "input" / "model.stl"
        await _land_model(pending["models"][0], input_path)
        points_blob = pending.get("support_points")
        if points_blob is not None:
            write_support_points_input(job_dir, points_blob)
        prior_blob = pending.get("prior_supports")
        if prior_blob is not None:
            write_prior_supports_input(job_dir, prior_blob)
        config = pending["config"]
        config["supports_enable"] = True
        sla_config = _convert_v2_config_to_sla(config)
        pending["model_saved"] = True
        pending["job_dir"] = str(job_dir)
        _release_landed_model(pending, input_path)
        return sla_config
    except APIError:
        raise
    except ValidationError as exc:
        raise _config_error_from_validation(exc)
    except Exception as exc:
        raise internal_error(str(exc))


@router.post("/slices/{job_id}/export-support-points", response_model=V2Response)
async def export_support_points_only(job_id: str, background_tasks: BackgroundTasks):
    """
    Compute the support points for this job's model and write them out as JSON.

    Produces no mesh and no archive: the engine stops right after the support
    point step. The result is fetched with
    GET /slices/{job_id}/support-points.
    """
    if job_id not in _pending_jobs:
        if job_exists(job_id) and get_support_points_path(job_id) is not None:
            return V2Response(
                success=True,
                message="Support points already exported",
                data={"hasSupportPoints": True},
            )
        raise job_not_found(job_id)

    _touch_pending(job_id)
    pending = _pending_jobs[job_id]

    if not pending["models"]:
        raise model_not_found("No models have been added to this job")

    try:
        job_dir = create_job(job_id)
        input_path = job_dir / "input" / "model.stl"
        await _land_model(pending["models"][0], input_path)
        config = pending["config"]
        # Forced here as well as in the operation itself: with supports off the
        # engine skips the support point step and hands back an empty list with
        # no error, which the caller cannot tell apart from "none needed".
        config["supports_enable"] = True
        sla_config = _convert_v2_config_to_sla(config)
        pending["model_saved"] = True
        pending["job_dir"] = str(job_dir)
        background_tasks.add_task(run_support_points_export, job_id, sla_config)
        _release_landed_model(pending, input_path)
        return V2Response(
            success=True,
            message="Support point export started",
            data={"currentConfig": config},
        )
    except APIError:
        raise
    except ValidationError as exc:
        raise _config_error_from_validation(exc)
    except Exception as exc:
        raise internal_error(str(exc))


@router.get("/slices/{job_id}/support-points")
async def get_support_points(job_id: str):
    """
    Return the support point list the engine computed, verbatim.

    The bytes on disk are served unchanged - not parsed and re-serialized -
    so what the caller receives is exactly what the engine wrote, fingerprint
    and all. Re-encoding here would risk moving a float in the last digit and
    silently breaking the round trip.
    """
    if not job_exists(job_id):
        raise job_not_found(job_id)

    points_path = get_support_points_path(job_id)
    if points_path is None:
        raise file_not_found("Support points have not been exported for this job")

    return Response(
        content=points_path.read_bytes(),
        media_type="application/json",
    )


# How many bad points a SUPPORT_POINT_PARAM_INVALID message names before it
# switches to "and N more".
_MAX_LISTED_BAD_POINTS = 10


@router.post("/slices/{job_id}/support-points", response_model=V2Response)
async def set_support_points(job_id: str, request: Request):
    """
    Supply a custom support point list for this job.

    The body is stored as given and landed as input/support_points.json when the
    job runs. The backend performs NO normalisation and fills in NO defaults: a
    size key that the caller left out means "fall back to the global setting",
    and making that decision is the engine's job. Adding one here would freeze a
    value the caller never chose.
    """
    pending = _require_pending(job_id)

    try:
        raw = await request.body()
    except Exception as exc:
        raise internal_error(f"Failed to read support point body: {exc}")

    if not raw:
        raise missing_body("No support point list provided")

    # Parsed only to reject a body the engine would refuse anyway; the ORIGINAL
    # bytes are what gets stored.
    try:
        parsed = json.loads(raw)
    except Exception as exc:
        raise validation_error("Support point list is not valid JSON", log_detail=str(exc))

    if not isinstance(parsed, dict):
        raise validation_error("Support point list must be a JSON object")

    # Checked before it is used: len() on a number raises TypeError, which would
    # leave the caller with a 500 for what is plainly a malformed request.
    if not isinstance(parsed.get("points"), list):
        raise validation_error("Support point list must have a 'points' array")

    # The engine refuses this combination outright. Caught here so the caller is
    # told before a job runs, rather than after.
    if pending.get("support_stl"):
        raise validation_error(
            "A support point list cannot be combined with an uploaded support mesh"
        )

    # fix-support-zero-param-engine-hang D5: a base_radius_mm of 0 hangs the
    # engine's support clustering. The engine stores it as a float and reads
    # `v >= 0` as "this point sets its own size", so reject
    # 0 <= v < SUPPORT_POINT_RADIUS_FLOOR_F32 (1e-4 as a float holds it): that
    # covers -0.0 and tiny positives that become 0.0f, while negatives (follow
    # the global setting) and a missing key pass. The float form of the floor
    # lets a radius the engine itself exported (1e-4 written back at float
    # precision) through again. NaN is not caught here (0 <= NaN is False) and needs no catching: a
    # NaN literal is not valid JSON to the engine, which rejects the whole file
    # and fails the job instead of hanging. Non-object points and non-numeric
    # values are likewise left to the engine as before.
    bad = []
    for i, point in enumerate(parsed["points"]):
        if not isinstance(point, dict) or "base_radius_mm" not in point:
            continue
        value = point["base_radius_mm"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if 0 <= value < SUPPORT_POINT_RADIUS_FLOOR_F32:
            bad.append((i, value))
    if bad:
        # The message names at most _MAX_LISTED_BAD_POINTS points and states the
        # hint once, so a list with thousands of zero radii can't blow up the
        # response; data.errors still has every point (spec: list all of them).
        listed = ", ".join(
            f"points[{i}].base_radius_mm (got {value!r})" for i, value in bad[:_MAX_LISTED_BAD_POINTS]
        )
        more = len(bad) - _MAX_LISTED_BAD_POINTS
        if more > 0:
            listed += f" and {more} more"
        raise support_point_param_invalid(
            f"{listed}: must be at least {SUPPORT_SIZE_FLOOR_MM}; use a positive radius, "
            f"or omit it / use a negative value to follow the global base diameter",
            errors=[
                {"loc": ["points", i, "base_radius_mm"], "msg": f"must be at least {SUPPORT_SIZE_FLOOR_MM}"}
                for i, _ in bad
            ],
        )

    pending["support_points"] = raw

    return V2Response(
        success=True,
        message="Support point list accepted",
        data={"points": len(parsed["points"]), "bytes": len(raw)},
    )


@router.get("/slices/{job_id}/support-pillars")
async def get_support_pillars(job_id: str):
    """
    The pillars the last support generation produced for this job.

    This is what a caller hands back as prior-supports on the next generation so
    a newly placed support can brace to what is already on the plate. Served as
    the engine wrote it.
    """
    if not job_exists(job_id):
        raise job_not_found(job_id)

    path = support_pillars_output_path(get_job_dir(job_id))
    if not path.exists():
        raise support_points_required(
            "No support pillars for this job; run generate-supports first"
        )

    return FileResponse(path, media_type="application/json", filename=path.name)


@router.get("/slices/{job_id}/support-tree")
async def get_support_tree(job_id: str):
    """
    The last generation's support as data rather than triangles.

    Heads, pillars, junctions, pedestals and one record per BAR of bracing. A
    caller drawing the support itself wants this instead of the STL: an STL is
    one lump, with no way to point at a single bar and no way to take that bar
    away. Bars carry `reaches`, the caller's handle for a pillar carried in from
    an earlier generation, which says exactly which bars die with which support.

    Served as the engine wrote it.
    """
    if not job_exists(job_id):
        raise job_not_found(job_id)

    path = support_tree_output_path(get_job_dir(job_id))
    if not path.exists():
        raise support_points_required(
            "No support tree for this job; run generate-supports first"
        )

    return FileResponse(path, media_type="application/json", filename=path.name)


@router.get("/slices/{job_id}/pad.stl")
async def get_pad_stl(job_id: str):
    """
    The pad on its own, if this job's generation made one.

    The support mesh export merges the pad into it, which is right for printing.
    A caller drawing the support from --export-support-tree needs it apart: a pad
    is an extruded footprint, not pillars and bracing, so the tree cannot carry
    it and the caller would be missing the slab under everything.
    """
    if not job_exists(job_id):
        raise job_not_found(job_id)

    path = pad_output_path(get_job_dir(job_id))
    if not path.exists():
        raise support_points_required(
            "No pad for this job; it may be disabled or nothing was generated"
        )

    return FileResponse(path, media_type="model/stl", filename=path.name)


@router.get("/slices/{job_id}/braces/{prior_id}.stl")
async def get_brace_stl(job_id: str, prior_id: int):
    """
    One brace this job's generation grew to a prior pillar.

    Served separately from the support mesh so the caller can drop just this
    brace when the pillar it reaches goes away, without regenerating the support
    it was grown with.
    """
    if not job_exists(job_id):
        raise job_not_found(job_id)

    path = braces_output_dir(get_job_dir(job_id)) / f"brace_{prior_id}.stl"
    if not path.exists():
        raise error_for(
            "SUPPORT_POINTS_REQUIRED", message=f"No brace to pillar {prior_id} for this job"
        )

    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@router.post("/slices/{job_id}/prior-supports", response_model=V2Response)
async def set_prior_supports(job_id: str, request: Request):
    """
    Supply the pillars of an already generated support for this job.

    They let a newly placed support brace to what is already on the plate: the
    engine queries and braces to them, and counts them towards the new pillar's
    link budget so it does not grow redundant auxiliary props — but it never
    re-emits their geometry, so the support mesh the caller already holds stays
    valid and unchanged.

    Like the support point list, the body is stored as given and the backend
    fills in nothing.
    """
    pending = _require_pending(job_id)

    try:
        raw = await request.body()
    except Exception as exc:
        raise internal_error(f"Failed to read prior support body: {exc}")

    if not raw:
        raise missing_body("No prior pillar list provided")

    try:
        parsed = json.loads(raw)
    except Exception as exc:
        raise validation_error("Prior pillar list is not valid JSON", log_detail=str(exc))

    if not isinstance(parsed, dict):
        raise validation_error("Prior pillar list must be a JSON object")

    if not isinstance(parsed.get("pillars"), list):
        raise validation_error("Prior pillar list must have a 'pillars' array")

    pending["prior_supports"] = raw

    return V2Response(
        success=True,
        message="Prior pillar list accepted",
        data={"pillars": len(parsed["pillars"]), "bytes": len(raw)},
    )


@router.post("/slices/{job_id}/generate-hollow", response_model=V2Response)
async def generate_hollow_only(job_id: str, background_tasks: BackgroundTasks):
    """
    Generate hollow interior mesh only (without slicing).

    This allows users to preview the hollow interior before committing to a full slice.
    The hollow mesh can be fetched via GET /api/jobs/{job_id}/hollow.stl
    """
    if job_id not in _pending_jobs:
        if job_exists(job_id):
            status = read_job_status(job_id)
            if status.get("has_hollow_mesh"):
                return V2Response(success=True, message="Hollow already generated", data={"hasHollowMesh": True})
        raise job_not_found(job_id)

    _touch_pending(job_id)
    pending = _pending_jobs[job_id]

    if not pending["models"]:
        raise model_not_found("No models have been added to this job")

    try:
        job_dir = create_job(job_id)
        input_path = job_dir / "input" / "model.stl"
        await _land_model(pending["models"][0], input_path)
        config = pending["config"]
        config["hollowing_enable"] = True
        sla_config = _convert_v2_config_to_sla(config)
        pending["model_saved"] = True
        pending["job_dir"] = str(job_dir)
        background_tasks.add_task(run_hollow_generation, job_id, sla_config)
        _release_landed_model(pending, input_path)
        return V2Response(success=True, message="Hollow generation started", data={"currentConfig": config})
    except APIError:
        raise
    except ValidationError as exc:
        raise _config_error_from_validation(exc)
    except Exception as exc:
        raise internal_error(str(exc))


@router.post("/slices/{job_id}/cut", response_model=V2Response)
async def cut_model(job_id: str, request: V2CutRequest, background_tasks: BackgroundTasks):
    """
    Cut model at specified Z height.

    This uses the slicing engine's --cut option to split the model into upper and lower parts.
    The upper part can be fetched via GET /api/jobs/{job_id}/cut.stl
    """
    if request.keep_mode not in ("both", "upper", "lower"):
        raise validation_error(
            f"keep_mode must be 'both', 'upper', or 'lower'; got '{request.keep_mode}'"
        ).with_context(fields=["keep_mode"])

    if job_id not in _pending_jobs:
        if job_exists(job_id):
            status = read_job_status(job_id)
            if status.get("has_cut_mesh"):
                return V2Response(success=True, message="Cut already performed", data={"hasCutMesh": True})
        raise job_not_found(job_id)

    _touch_pending(job_id)
    pending = _pending_jobs[job_id]

    if not pending["models"]:
        raise model_not_found("No models have been added to this job")

    try:
        job_dir = create_job(job_id)
        input_path = job_dir / "input" / "model.stl"
        await _land_model(pending["models"][0], input_path)
        pending["model_saved"] = True
        pending["job_dir"] = str(job_dir)
        background_tasks.add_task(run_cut_operation, job_id, request.cut_height, request.keep_mode)
        _release_landed_model(pending, input_path)
        return V2Response(
            success=True,
            message="Cut operation started",
            data={"cutHeight": request.cut_height, "keepMode": request.keep_mode},
        )
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(str(exc))


@router.post("/slices/{job_id}/extend-bottom", response_model=V2Response)
async def extend_bottom(job_id: str, request: V2ExtendBottomRequest, http: Request = None):
    """
    Extend bottom vertices of the hollow mesh downward.

    Synchronous operation — reads hollow.stl, moves bottom vertices down,
    recomputes normals, and overwrites the file.
    """
    if not job_exists(job_id):
        raise job_not_found(job_id)

    if request.bottom_z_threshold < 0:
        raise validation_error("bottom_z_threshold must be >= 0").with_context(fields=["bottom_z_threshold"])
    if request.extension_distance < 0:
        raise validation_error("extension_distance must be >= 0").with_context(fields=["extension_distance"])

    hollow_path = get_hollow_mesh_path(job_id)
    if hollow_path is None:
        raise model_not_found("Hollow mesh not found for this job")

    moved = await _compute(
        http, ORTHO_STEP_TIMEOUT_SEC, _extend_bottom_file, hollow_path, request.bottom_z_threshold, request.extension_distance
    )

    return V2Response(
        success=True,
        message=f"Extended {moved} vertices by {request.extension_distance}mm",
        data={"vertices_moved": moved},
    )


def _extend_bottom_file(hollow_path, bottom_z_threshold: float, extension_distance: float) -> int:
    """Move the hollow's bottom vertices down in place; returns how many moved.

    Runs in a compute process (see compute_process).
    """
    try:
        triangles = parse_binary_stl(hollow_path)
    except Exception as exc:
        raise invalid_model(f"Hollow mesh could not be parsed: {exc}")

    if not triangles:
        raise error_for("INVALID_MODEL", message="Hollow mesh is empty or invalid")

    # Find mesh min Z
    min_z = float("inf")
    for _, v1, v2, v3 in triangles:
        for v in [v1, v2, v3]:
            min_z = min(min_z, v[2])

    z1 = min_z + bottom_z_threshold

    # Extend vertices below threshold and recompute normals
    moved_vertices = set()
    new_triangles = []
    for _, v1, v2, v3 in triangles:
        # Move vertices that are at or below z1
        verts = []
        for v in [v1, v2, v3]:
            if v[2] <= z1:
                moved_vertices.add(v)
                verts.append((v[0], v[1], v[2] - extension_distance))
            else:
                verts.append(v)

        # Recompute face normal
        e1 = (verts[1][0] - verts[0][0], verts[1][1] - verts[0][1], verts[1][2] - verts[0][2])
        e2 = (verts[2][0] - verts[0][0], verts[2][1] - verts[0][1], verts[2][2] - verts[0][2])
        nx = e1[1] * e2[2] - e1[2] * e2[1]
        ny = e1[2] * e2[0] - e1[0] * e2[2]
        nz = e1[0] * e2[1] - e1[1] * e2[0]
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if length > 0:
            nx /= length
            ny /= length
            nz /= length
        normal = (nx, ny, nz)

        new_triangles.append((normal, verts[0], verts[1], verts[2]))

    try:
        # Overwrite hollow.stl
        write_binary_stl(hollow_path, new_triangles, "hollow extended")
    except Exception as exc:
        raise internal_error(f"Failed to write extended hollow mesh: {exc}")

    return len(moved_vertices)


@router.post("/slices/{job_id}/generate-drain-holes", response_model=V2Response)
async def generate_drain_holes_endpoint(job_id: str, request: V2GenerateDrainHolesRequest, http: Request = None):
    """
    Generate drain hole cylinders at hex grid wall edge midpoints.

    Synchronous operation — generates drain cylinders using trimesh and saves
    the result to job_dir/output/model_drain_holes.stl.
    The STL can be fetched via GET /api/jobs/{job_id}/drain_holes.stl
    """
    if not job_exists(job_id):
        raise job_not_found(job_id)

    if request.drain_radius < 0:
        raise validation_error("drain_radius must be >= 0").with_context(fields=["drain_radius"])
    if request.hex_cell_radius <= 0:
        raise validation_error("hex_cell_radius must be > 0").with_context(fields=["hex_cell_radius"])
    if request.wall_thickness < 0:
        raise validation_error("wall_thickness must be >= 0").with_context(fields=["wall_thickness"])

    try:
        faces = await _compute(
            http, ORTHO_STEP_TIMEOUT_SEC, _drain_holes_file,
            get_job_dir(job_id) / "output",
            hex_cell_radius=request.hex_cell_radius,
            wall_thickness=request.wall_thickness,
            grid_count=request.grid_count,
            drain_radius=request.drain_radius,
            bottom_z=request.bottom_z,
        )
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(str(exc))

    if faces is None:
        raise no_drain_holes()

    return V2Response(
        success=True,
        message=f"Drain holes generated ({faces} faces)",
        data={
            "resultPath": f"/api/jobs/{job_id}/drain_holes.stl",
            "faces": faces,
        },
    )


def _drain_holes_file(output_dir, **params) -> Optional[int]:
    """Write model_drain_holes.stl; returns its face count, None if there are no holes.

    Runs in a compute process (see compute_process).
    """
    output_dir.mkdir(exist_ok=True)
    mesh = generate_drain_holes(**params)
    if mesh is None:
        return None
    try:
        mesh.export(str(output_dir / "model_drain_holes.stl"))
    except Exception as exc:
        raise internal_error(f"Failed to save drain holes mesh: {exc}")
    return len(mesh.faces)


@router.post("/slices/{job_id}/generate-hex-grid", response_model=V2Response)
async def generate_hex_grid_endpoint(job_id: str, request: V2GenerateHexGridRequest, http: Request = None):
    """
    Generate honeycomb hex grid infill mesh using raycasting against hollow mesh.

    Synchronous operation — loads hollow.stl, raycasts to determine cell heights,
    builds hex grid geometry, and saves result to model_hex_grid.stl.
    The STL can be fetched via GET /api/jobs/{job_id}/hex_grid.stl
    """
    if not job_exists(job_id):
        raise job_not_found(job_id)

    if request.hex_cell_radius <= 0:
        raise validation_error("hex_cell_radius must be > 0").with_context(fields=["hex_cell_radius"])
    if request.wall_thickness < 0:
        raise validation_error("wall_thickness must be >= 0").with_context(fields=["wall_thickness"])

    hollow_path = get_hollow_mesh_path(job_id)
    if hollow_path is None:
        raise model_not_found("Hollow mesh not found for this job")

    try:
        # Reset boolean debug counter and prepare debug folder
        global _boolean_step_counter
        _boolean_step_counter = 0
        job_dir = get_job_dir(job_id)
        debug_dir = job_dir / "debug"
        if debug_dir.exists():
            shutil.rmtree(debug_dir)
        debug_dir.mkdir(exist_ok=True)
    except Exception as exc:
        raise internal_error(str(exc))

    faces = await _compute(
        http, ORTHO_STEP_TIMEOUT_SEC, _hex_grid_file,
        job_dir,
        hollow_path,
        get_input_model_path(job_id),
        radius=request.hex_cell_radius,
        fallback_height=request.fallback_height,
        pyramid_height=request.pyramid_height,
        wall_thickness=request.wall_thickness,
        grid_count=request.grid_count,
        bottom_z=request.bottom_z,
    )

    if faces is None:
        raise no_hex_grid_cells()

    return V2Response(
        success=True,
        message=f"Hex grid generated ({faces} faces)",
        data={
            "resultPath": f"/api/jobs/{job_id}/hex_grid.stl",
            "faces": faces,
        },
    )


def _hex_grid_file(job_dir, hollow_path, input_model_path, **params) -> Optional[int]:
    """Write model_hex_grid.stl; returns its face count, None if no cell fits.

    Runs in a compute process (see compute_process).
    """
    debug_dir = job_dir / "debug"
    try:
        hollow_mesh = load_trimesh(hollow_path)
    except APIError:
        raise
    except Exception as exc:
        raise invalid_model(f"Failed to load hollow mesh: {exc}")

    try:
        # The engine centers the model's bounding box at origin before hollowing.
        # Undo this by translating the hollow mesh by the input model's bbox center.
        if input_model_path is not None:
            input_mesh = load_trimesh(input_model_path)
            input_center = (input_mesh.bounds[0] + input_mesh.bounds[1]) / 2
            hollow_mesh.apply_translation(input_center)
            shutil.copy2(input_model_path, debug_dir / "input_model_outer.stl")

        logger.info(
            f"generate-hex-grid: hollow bounds={hollow_mesh.bounds.tolist()}, "
            f"bottom_z={params['bottom_z']}"
        )

        # Save aligned hollow for frontend use and debug
        output_dir = job_dir / "output"
        hollow_mesh.export(str(output_dir / "model_hollow_aligned.stl"))
        hollow_mesh.export(str(debug_dir / "hollow_for_raycasting.stl"))

        mesh = generate_hex_grid(hollow_mesh=hollow_mesh, **params)
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(str(exc))

    if mesh is None:
        return None

    try:
        output_dir.mkdir(exist_ok=True)
        mesh.export(str(output_dir / "model_hex_grid.stl"))
    except Exception as exc:
        raise internal_error(f"Failed to save hex grid mesh: {exc}")
    return len(mesh.faces)


@router.post("/boolean")
async def boolean_operation_endpoint(
    mesh_a: UploadFile = File(..., description="First mesh (STL)"),
    mesh_b: UploadFile = File(..., description="Second mesh (STL)"),
    operation: str = Form(default="difference", description="Boolean operation: union, difference, or intersection"),
    parent_job_id: str = Form(default="", description="Parent job ID for debug export"),
    http: Request = None,
):
    """
    Perform boolean operation on two meshes (experimental).
    """
    try:
        return await _boolean_operation_impl(mesh_a, mesh_b, operation, parent_job_id or None, http)
    except APIError:
        raise
    except Exception as exc:
        logger.exception(f"Boolean {operation} failed")
        raise internal_error(str(exc))


_boolean_step_counter = 0


def _mark_boolean_failed(job_id: Optional[str], exc: Exception) -> None:
    """Never leave a boolean job "processing": retention would skip it for ever.

    Must not raise, so the caller still reports the original error.
    """
    if job_id is None or not job_exists(job_id):
        return
    try:
        if isinstance(exc, APIError):  # past its limit, or the caller left: say which
            write_job_status(
                job_id, JobStatus.FAILED, error=exc.message, error_code=exc.code,
                error_detail=exc.log_detail, trace_id=exc.trace_id,
            )
        else:
            write_job_status(job_id, JobStatus.FAILED, error_detail=exception_text(exc))
    except Exception:
        logger.warning("Could not mark boolean job %s as failed", job_id, exc_info=True)


async def _boolean_operation_impl(mesh_a, mesh_b, operation, parent_job_id=None, http=None):
    global _boolean_step_counter
    _boolean_step_counter += 1
    step = _boolean_step_counter

    try:
        bool_op = BooleanOperation(operation)
    except ValueError:
        raise validation_error(
            f"Invalid operation '{operation}'; must be 'union', 'difference', or 'intersection'"
        ).with_context(fields=["operation"])

    for f, name in [(mesh_a, "mesh_a"), (mesh_b, "mesh_b")]:
        if not f or not f.filename:
            raise missing_body(f"{name} file is required")
        if not f.filename.lower().endswith(_MODEL_SUFFIXES):
            raise validation_error(f"{name} must be an STL file or an indexed mesh")

    try:
        mesh_a_content = await mesh_a.read()
        mesh_b_content = await mesh_b.read()
    except Exception as exc:
        raise internal_error(f"Failed to read uploaded files: {exc}")

    _validate_model_bytes(mesh_a_content, "mesh_a")
    _validate_model_bytes(mesh_b_content, "mesh_b")
    suffix_a, suffix_b = (
        INDEXED_SUFFIX if is_indexed_mesh(c) else ".stl" for c in (mesh_a_content, mesh_b_content)
    )

    # The parent's id is in the form, out of JobUsageMiddleware's sight.
    if parent_job_id:
        touch_job(parent_job_id)

    job_id = None
    try:
        job_id = create_job_id()
        job_dir = create_job(job_id)
        write_job_status(job_id, JobStatus.PROCESSING)
        input_dir = job_dir / "input"
        mesh_a_path = input_dir / f"mesh_a{suffix_a}"
        mesh_b_path = input_dir / f"mesh_b{suffix_b}"

        with open(mesh_a_path, "wb") as f:
            f.write(mesh_a_content)
        with open(mesh_b_path, "wb") as f:
            f.write(mesh_b_content)

        # Debug: save inputs/output to parent job's debug/ folder
        debug_dir = None
        if parent_job_id and job_exists(parent_job_id):
            debug_dir = get_job_dir(parent_job_id) / "debug"
            debug_dir.mkdir(exist_ok=True)
            shutil.copy2(mesh_a_path, debug_dir / f"step{step}_{operation}_inputA{suffix_a}")
            shutil.copy2(mesh_b_path, debug_dir / f"step{step}_{operation}_inputB{suffix_b}")

        result = await _for_caller(http, perform_boolean(job_dir, mesh_a_path, mesh_b_path, bool_op))
    except APIError as exc:
        _mark_boolean_failed(job_id, exc)
        raise
    except Exception as exc:
        _mark_boolean_failed(job_id, exc)
        raise internal_error(str(exc))

    if not result.success:
        err = error_for(result.error_code or "BOOLEAN_FAILED")
        write_job_status(
            job_id, JobStatus.FAILED, error=err.message, error_code=result.error_code,
            error_detail=result.error, trace_id=err.trace_id,
        )
        raise err

    try:
        if debug_dir and result.boolean_mesh_path and result.boolean_mesh_path.exists():
            shutil.copy2(result.boolean_mesh_path, debug_dir / f"step{step}_{operation}_output{suffix_a}")

        write_job_status(job_id, JobStatus.COMPLETED)
    except Exception as exc:
        _mark_boolean_failed(job_id, exc)
        raise

    return V2Response(
        success=True,
        message=f"Boolean {operation} completed",
        data={
            "jobId": job_id,
            "operation": operation,
            "resultPath": f"/api/jobs/{job_id}/boolean{suffix_a}",
        },
    )


@router.get("/slices/{job_id}/preview.zip")
async def get_preview_zip_v2(job_id: str):
    """
    Get a ZIP of downscaled WebP preview images for layer display.
    Pre-generated in background after slicing; generated on-demand if not ready.
    """
    started = time.perf_counter()
    status_data = _job_status_or_raise(job_id)
    _require_completed(status_data, job_id)

    job_dir = get_job_dir(job_id)
    sl1_path = job_dir / "output" / "model.sl1"
    engine_preview_path = job_dir / "output" / "model_preview.zip"
    preview_path = job_dir / "output" / "preview.zip"

    if not sl1_path.exists():
        raise file_not_found(".sl1 archive not found")

    # Prefer the engine-generated preview ZIP (much faster)
    if engine_preview_path.exists():
        resp = FileResponse(engine_preview_path, media_type="application/zip", filename="preview.zip")
        _set_srv_handle(resp, started)
        return resp

    # Fallback: Python-generated preview
    import asyncio
    from .preview_service import generate_preview_zip
    try:
        await asyncio.get_event_loop().run_in_executor(None, generate_preview_zip, sl1_path, preview_path)
    except Exception as exc:
        raise internal_error(f"Failed to generate preview: {exc}")

    resp = FileResponse(preview_path, media_type="application/zip", filename="preview.zip")
    _set_srv_handle(resp, started)
    return resp


def _rle_sl1_to_png_zip(sl1_path) -> bytes:
    """[layer-rle] Convert an RLE-layer .sl1 to a ZIP of layer PNGs on demand.

    Used by the layers.zip endpoint when the engine emitted RLE layers (the
    fast PRZ path) but a PNG-expecting consumer (rare frontend fallback) asks
    for layer PNGs. The decoded bitmaps are identical to the original PNG path.
    """
    import io
    import zipfile

    from .prz_decoder import rle_layer_to_png
    from .prz_encoder import sl1_layer_names

    with zipfile.ZipFile(sl1_path) as zf:
        names = zf.namelist()
        # 層檔列舉統一走 sl1_layer_names（單一真值來源）。此路徑僅在 RLE 模式被呼叫，
        # 故選出的即 .rle 層檔（.rle 優先）。
        rle_names = [n for n in sl1_layer_names(names) if n.endswith(".rle")]
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as oz:
            for name in rle_names:
                # 共用單層解碼 helper；整包語意：解析度缺失（helper 回 None）即整包無效 → raise。
                png = rle_layer_to_png(zf, name)
                if png is None:
                    raise validation_error("cannot determine layer resolution for RLE->PNG")
                oz.writestr(name[:-4] + ".png", png)
        return out.getvalue()


@router.get("/slices/{job_id}/layers.zip")
async def get_layers_zip_v2(job_id: str):
    """
    Get layer PNGs as a ZIP. Standard PNG .sl1 is served directly (zero
    processing). If the engine emitted RLE layers (fast PRZ path), they are
    converted back to PNG on demand for this rare PNG-expecting fallback.
    """
    status_data = _job_status_or_raise(job_id)
    _require_completed(status_data, job_id)

    sl1_path = get_job_dir(job_id) / "output" / "model.sl1"
    if not sl1_path.exists():
        raise file_not_found(".sl1 archive not found")

    import zipfile
    with zipfile.ZipFile(sl1_path) as zf:
        has_rle = any(n.endswith(".rle") for n in zf.namelist())

    if not has_rle:
        return FileResponse(sl1_path, media_type="application/zip", filename="layers.zip")

    png_zip = await asyncio.get_event_loop().run_in_executor(
        None, _rle_sl1_to_png_zip, sl1_path
    )
    return Response(
        content=png_zip,
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=layers.zip"},
    )


def _decode_preview_rgb(field: Optional[dict]) -> Optional["np.ndarray"]:
    """Decode a preview field { width, height, rgb_b64 } into (H, W, 3) uint8.
    Returns None if missing/invalid; encoder will fall back to a black preview."""
    if not isinstance(field, dict):
        return None
    width = field.get("width")
    height = field.get("height")
    b64 = field.get("rgb_b64")
    if not (isinstance(width, int) and isinstance(height, int) and isinstance(b64, str)):
        return None
    if width <= 0 or height <= 0:
        return None
    import base64
    import numpy as np
    try:
        raw = base64.b64decode(b64, validate=False)
    except Exception:
        return None
    if len(raw) != width * height * 3:
        return None
    return np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3)


def prz_stream(job_id: str, status_data: dict, body: Dict[str, Any]):
    """The .prz of a completed job, as chunks. ``body`` is download.prz's body:
    optional previews, and a config that overrides the job's own."""
    sl1_path = get_job_dir(job_id) / "output" / "model.sl1"
    if not sl1_path.exists():
        raise file_not_found(".sl1 archive not found")
    body = dict(body)
    preview_small_rgb = _decode_preview_rgb(body.pop("preview_small", None))
    preview_large_rgb = _decode_preview_rgb(body.pop("preview_large", None))
    config = _resolve_prz_download_config(job_id, body)
    _inject_retract_overrides(config)

    try:
        timing = _extract_prz_timing_config(config)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors())

    from .prz_encoder import encode_prz_streaming

    stream = encode_prz_streaming(
        config=config,
        sl1_path=sl1_path,
        timing=timing,
        resin_volume_mm3=(status_data.get("resin_volume_ml") or 0) * 1000,
        preview_small_rgb=preview_small_rgb,
        preview_large_rgb=preview_large_rgb,
    )
    return stream


@router.post("/slices/{job_id}/download.prz")
async def download_prz_v2(job_id: str, request: Request):
    """
    Generate and stream a PRZ file from the .sl1 layers + posted config.

    POST body is JSON:
      - Mechado config fields (same structure as default profile), AND
      - optional `preview_small`: { width, height, rgb_b64 } (raw RGB Uint8Array, base64)
      - optional `preview_large`: { width, height, rgb_b64 }
    The encoder will Lanczos-resize previews to PRZ's 116×116 / 290×290 slots.
    """
    status_data = _job_status_or_raise(job_id)
    _require_completed(status_data, job_id)

    # config body 與 preview 皆為 optional。容忍空 body（不視為錯誤），
    # 以便支援「config 已存在 job 內」的新流程。
    raw = await request.body()
    if raw:
        try:
            body = json.loads(raw)
        except Exception:
            raise validation_error("Request body must be valid JSON")
        if not isinstance(body, dict):
            raise validation_error("Request body must be a JSON object")
    else:
        body = {}

    stream = prz_stream(job_id, status_data, body)
    if profiling.is_enabled():
        stream = _timed_prz_stream(job_id, get_job_dir(job_id), stream)

    return StreamingResponse(
        stream,
        media_type="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename=model.prz"},
    )


@router.post("/slices/{job_id}/library-save", response_model=V2Response)
async def save_slice_to_library(job_id: str, request: Request):
    """
    Have the service save this slice to the file library when it is done
    (openspec: slice-saved-by-service).

    JSON body: library_url (this computer only), client_token, filename,
    display_name, metadata, thumbnail_png_b64, preview_small, preview_large.
    Sent again, it replaces what was kept. With an empty body the request kept
    earlier is used. A job that is already completed is saved before the answer.
    """
    import asyncio
    from . import library_save

    if not job_exists(job_id):
        raise job_not_found(job_id)
    raw = await request.body()
    if raw:
        try:
            library_save.keep_request(job_id, json.loads(raw), request.headers.get("origin"))
        except (ValueError, TypeError, AttributeError) as exc:
            raise validation_error("The library-save request is not valid", log_detail=str(exc))
    elif not library_save.has_request(job_id):
        raise validation_error("No library-save request was kept for this job")
    state = None
    if read_job_status(job_id)["status"] == JobStatus.COMPLETED.value:
        state = await asyncio.to_thread(library_save.save_now, job_id)
    return V2Response(success=True, data={"librarySave": state or {"state": "waiting"}})


@router.post("/detect-boundary", response_model=V2Response)
async def detect_boundary_endpoint(file: UploadFile = File(...), http: Request = None):
    """Detect boundary edges on an uploaded STL mesh and return boundary loop points."""
    import asyncio
    import tempfile
    from .boundary_detection import detect_boundary

    with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        result = await _compute(http, BASE_TIMEOUT_SEC, detect_boundary, tmp_path)
    finally:
        import os
        os.unlink(tmp_path)

    if not result.loops:
        return V2Response(success=True, message="No boundary loops found", data={"loops": []})

    loops_data = []
    for i, loop in enumerate(result.loops):
        loops_data.append({
            "index": i,
            "vertex_count": len(loop.vertex_indices),
            "perimeter": round(loop.perimeter, 2),
            "centroid": loop.centroid.tolist(),
            "points": loop.points.tolist(),
            "is_main": i == result.main_loop_index,
        })

    return V2Response(
        success=True,
        data={
            "total_boundary_edges": result.total_boundary_edges,
            "loop_count": len(result.loops),
            "main_loop_index": result.main_loop_index,
            "loops": loops_data,
        },
    )


@router.post("/smooth-boundary", response_model=V2Response)
async def smooth_boundary_endpoint(request: Request):
    """
    Smooth boundary loop points using Taubin smoothing.

    Accepts raw points and smoothing parameters, returns smoothed points.
    No STL upload needed — works purely on point data.
    """
    import numpy as np
    from .boundary_detection import smooth_boundary_loop

    body = await request.json()
    loops = body.get("loops", [])
    iterations = body.get("iterations", 20)
    lam = body.get("lambda", 0.5)
    mu = body.get("mu", -0.53)

    smoothed_loops = []
    for loop in loops:
        points = np.array(loop["points"], dtype=np.float64)
        smoothed = await _run_step(
            smooth_boundary_loop, points, iterations=iterations, lam=lam, mu=mu
        )
        smoothed_loops.append({
            "points": smoothed.tolist(),
            "perimeter": round(float(np.sum(np.linalg.norm(
                np.diff(smoothed, axis=0, append=smoothed[:1]), axis=1
            ))), 2),
        })

    return V2Response(success=True, data={"loops": smoothed_loops})


@router.post("/apply-boundary")
async def apply_boundary_endpoint(
    file: UploadFile = File(...),
    data: str = Form(...),
    http: Request = None,
):
    """
    Apply smoothed boundary to mesh vertices with gradual falloff.

    Accepts STL file + JSON data with original/smoothed points.
    Returns modified STL file.
    """
    import asyncio
    import json
    import tempfile
    from .boundary_detection import apply_boundary_to_mesh

    params = json.loads(data)
    original_points = params["original_points"]
    smoothed_points = params["smoothed_points"]
    falloff_rings = params.get("falloff_rings", 3)

    with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        stl_bytes = await _compute(
            http, BASE_TIMEOUT_SEC, apply_boundary_to_mesh,
            tmp_path,
            original_points,
            smoothed_points,
            falloff_rings,
        )
    finally:
        import os
        os.unlink(tmp_path)

    return Response(
        content=stl_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename=model.stl"},
    )


@router.post("/generate-base")
async def generate_base_endpoint(
    file: UploadFile = File(...),
    elevation: float = Form(0.1),
    chamfer: bool = Form(False),
    http: Request = None,
):
    """
    Generate base for dental mesh: wall + bottom.

    Backend auto-detects boundary and generates wall + bottom face. The mesh is
    used as given: the front end orients it first. Its old `skip_orient` field
    is still sent and has no effect.
    Returns combined STL (original + wall + bottom).
    """
    import asyncio
    import tempfile
    from .boundary_detection import generate_base

    with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        stl_bytes = await _compute(
            http, BASE_TIMEOUT_SEC, generate_base,
            tmp_path,
            elevation=elevation,
            chamfer=chamfer,
        )
    finally:
        import os
        os.unlink(tmp_path)

    return Response(
        content=stl_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename=model_with_base.stl"},
    )


@router.post("/apply-boundary-and-base")
async def apply_boundary_and_base_endpoint(
    file: UploadFile = File(...),
    data: str = Form(...),
    http: Request = None,
):
    """
    Consolidated base generation: apply the smoothed boundary AND generate the
    base in a single call, parsing the STL only once. Avoids the second upload +
    parse + vertex-merge that calling /apply-boundary then /generate-base incurs.

    ``data`` is JSON with: original_points, smoothed_points, falloff_rings,
    elevation, chamfer. Returns the combined STL. The mesh is used as given
    (see /generate-base); `skip_orient` in ``data`` has no effect.
    """
    import asyncio
    import json
    import os
    import tempfile
    from .boundary_detection import apply_boundary_then_base

    params = json.loads(data)
    with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name

    try:
        stl_bytes = await _compute(
            http, BASE_TIMEOUT_SEC, apply_boundary_then_base,
            tmp_path,
            params["original_points"],
            params["smoothed_points"],
            params.get("elevation", 0.1),
            params.get("chamfer", False),
            params.get("falloff_rings", 3),
        )
    finally:
        os.unlink(tmp_path)

    return Response(
        content=stl_bytes,
        media_type="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename=model_with_base.stl"},
    )


def _with_placed_model(key: str, matrix, fn, *args):
    """Run ``fn(path, *args)`` on a stored model placed by *matrix*. In a compute process.

    The placed tables are written out and read back, so *fn* gets exactly the
    file an upload of the same model would have given it.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"model{INDEXED_SUFFIX}"
        model_store.write_placed([(key, matrix)], None, path)
        return fn(str(path), *args)


def _stored_form_model(model_key: Optional[str], matrix: Optional[str]) -> Tuple[str, Tuple[float, ...]]:
    """The (key, matrix) of a form that names a stored model in place of a file."""
    try:
        values = json.loads(matrix) if matrix else None
    except ValueError:
        values = None
    return _stored_models([V2StoredModel(key=model_key, matrix=values if isinstance(values, list) else [])]).items[0]


def _auto_orient_file(path: str, debug: bool) -> dict:
    """Read the STL and compute the surgical-guide orientation. Runs in a compute process."""
    import numpy as np

    from .auto_orient_surg_guide import compute_auto_orientation_surg_guide_detail

    mesh = load_trimesh(path)
    vertices = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.uint32)
    return compute_auto_orientation_surg_guide_detail(vertices, faces, False, debug)


@router.post("/auto-orient", response_model=V2Response)
async def auto_orient_endpoint(
    file: Optional[UploadFile] = File(None),
    mode: int = Form(2),
    debug: bool = Form(False),
    model_key: Optional[str] = Form(None),
    matrix: Optional[str] = Form(None),
    http: Request = None,
):
    """
    Compute dental auto-orientation Euler angles for an uploaded model.

    Accepts a local-space STL. Returns ``data.rotation_rad = [rx, ry, rz]``
    (radians) to be applied with Euler order 'ZYX' on the frontend.

    When ``debug`` is true, also returns the debug mesh info (decision/candidate/
    concave face indices + drill cylinders) for visualization. Default is off —
    those arrays are large, so they are only computed/sent on demand.

    Currently only surgical-guide mode (2) is ported to the backend; other
    modes still run in the frontend WASM module.
    """
    import os
    import tempfile

    if mode != 2:
        return V2Response(
            success=False,
            message=f"auto-orient mode {mode} is not supported on the backend yet",
        )

    if isinstance(model_key, str):
        # model-store: the model is already here; nothing was uploaded.
        detail = await _compute(
            http, GUIDE_ORIENT_TIMEOUT_SEC,
            _with_placed_model, *_stored_form_model(model_key, matrix), _auto_orient_file, debug
        )
    else:
        if file is None:
            raise missing_body("No file provided")
        with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
            tmp.write(await file.read())
            tmp_path = tmp.name

        try:
            detail = await _compute(http, GUIDE_ORIENT_TIMEOUT_SEC, _auto_orient_file, tmp_path, debug)
        finally:
            os.unlink(tmp_path)

    data = {"rotation_rad": detail["rotation_rad"]}
    if not detail["found"]:
        # Not an error: the model keeps its orientation (design D5).
        data["orientOutcome"] = "AUTO_ORIENT_NO_DRILL_AXIS"
    if debug:
        data.update({
            "decision_faces": detail["decision_faces"],
            "step_faces": detail["step_faces"],
            "candidate_faces": detail["candidate_faces"],
            "concave_faces": detail.get("concave_faces", []),
            "cylinders": detail.get("cylinders", []),
        })
    return V2Response(success=True, data=data)


def _read_model_or_invalid(path: str):
    try:
        mesh = load_trimesh(path)
        if len(mesh.faces) == 0:
            raise ValueError("empty mesh")
    except APIError:
        raise
    except Exception as exc:
        raise invalid_model(
            f"STL content is corrupted or format is invalid: {exc}"
        ).with_context(reason=None if is_indexed_mesh(path) else _stl_problem_reason(Path(path).read_bytes()))
    return mesh


def _classify_file(path: str):
    """Read the STL and classify it. Runs in a compute process.

    Each step's failure keeps the error code it had: unreadable or empty STL ->
    INVALID_MODEL, anything the classifier raises -> INTERNAL_ERROR.
    """
    from . import model_classifier

    mesh = _read_model_or_invalid(path)
    try:
        return model_classifier.classify_dental_model(mesh)
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(f"Classification failed unexpectedly: {exc}")


def _confirm_file(path: str, target) -> bool:
    """Read the STL and confirm its type. Runs in a compute process; errors as _classify_file."""
    from . import model_classifier

    mesh = _read_model_or_invalid(path)
    try:
        return model_classifier.confirm_dental_model_type(mesh, target)
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(f"Confirmation failed unexpectedly: {exc}")


@router.post("/classify-model", response_model=V2Response)
async def classify_model_endpoint(file: UploadFile = File(...), http: Request = None):
    """
    Classify an uploaded dental STL model and return its type.

    Accepts multipart/form-data with a single 'file' field (STL).
    Returns data.model_type as a string code (e.g. "other", "crown").
    """
    import os
    import tempfile

    if not file or not file.filename:
        raise missing_body("No file provided")

    if not file.filename.lower().endswith(".stl"):
        raise validation_error("Only .stl files are supported")

    try:
        content = await file.read()
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(f"Failed to read uploaded file: {exc}")

    if not content:
        raise missing_body("Uploaded file is empty")

    with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        model_type = await _compute(http, MODEL_CHECK_TIMEOUT_SEC, _classify_file, tmp_path)
    finally:
        os.unlink(tmp_path)

    return V2Response(success=True, data={"model_type": model_type.value})


@router.post("/confirm-model-type", response_model=V2Response)
async def confirm_model_type_endpoint(
    file: Optional[UploadFile] = File(None),
    target_type: str = Form(...),
    model_key: Optional[str] = Form(None),
    matrix: Optional[str] = Form(None),
    http: Request = None,
):
    """
    Confirm whether an uploaded dental STL model is of a specified type.

    Accepts multipart/form-data with a 'file' field (STL) and a 'target_type' field
    (one of the DentalModelType string values).  Returns data.confirmed as a boolean.
    The actual model type is never revealed in the response.
    """
    import os
    import tempfile

    from .model_classifier import DentalModelType

    try:
        parsed_target = DentalModelType(target_type)
    except ValueError:
        raise validation_error(
            f"Invalid target_type '{target_type}'. "
            f"Must be one of: {', '.join(t.value for t in DentalModelType)}"
        ).with_context(fields=["target_type"])

    if isinstance(model_key, str):
        # model-store: the model is already here; nothing was uploaded.
        confirmed = await _compute(
            http, MODEL_CHECK_TIMEOUT_SEC,
            _with_placed_model, *_stored_form_model(model_key, matrix), _confirm_file, parsed_target
        )
        return V2Response(success=True, data={"confirmed": confirmed})

    if not file or not file.filename:
        raise missing_body("No file provided")

    if not file.filename.lower().endswith(_MODEL_SUFFIXES):
        raise validation_error(f"Only {' and '.join(_MODEL_SUFFIXES)} files are supported")

    try:
        content = await file.read()
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(f"Failed to read uploaded file: {exc}")

    if not content:
        raise missing_body("Uploaded file is empty")

    with tempfile.NamedTemporaryFile(suffix=".stl", delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    # Read and classify in one hop to a compute process: a 5M read alone takes
    # seconds, and on the event loop it stalled every other request
    # (intraoral-scan-confirm-perf D2).
    try:
        confirmed = await _compute(http, MODEL_CHECK_TIMEOUT_SEC, _confirm_file, tmp_path, parsed_target)
    finally:
        os.unlink(tmp_path)

    return V2Response(success=True, data={"confirmed": confirmed})


@router.post("/slices/{job_id}/cancel", response_model=V2Response)
async def cancel_job(job_id: str):
    """End a job that waits in the queue or runs (job-limits-and-cancel).

    Waiting, it leaves the queue. Running, its engine or compute process is
    killed and the next job starts. A one-click run ends as a whole, named by
    its own id or by the job of the model it is on: the models already done
    keep their result. Either way the job then reports JOB_CANCELLED.
    ``cancelled`` is false when there was nothing to end (the job was never
    submitted, or is already over); its status is left as it is.
    """
    from . import auto_process

    if not job_exists(job_id):
        raise job_not_found(job_id)
    cancelled = await get_engine_job_queue().cancel(auto_process.run_of(job_id) or job_id)
    return V2Response(
        success=True,
        message="Job cancelled" if cancelled else "Job was not waiting or running",
        data={"jobId": job_id, "cancelled": cancelled},
    )


@router.get("/slices/{job_id}", response_model=V2Response)
async def get_slice_job_status(job_id: str, response: Response = None):
    """
    Get the status of a slice job.
    """
    from . import auto_process  # imports this module

    # Check disk status first (for jobs that have been executed/generated)
    if job_exists(job_id):
        status_data = read_job_status(job_id)
        if status_data["status"] != "pending":
            if status_data["status"] == JobStatus.FAILED.value:
                # Return 200 with structured failure info so polling clients can
                # distinguish "still running" (success:true) from "failed" (success:false)
                # without interpreting a 409 as a client-side error.
                err = _error_from_status(status_data)
                failure_data = {"retryable": err.retryable, "traceId": err.trace_id}
                # The engine's own fields and values for this code
                # (engine-error-code-table Task 8.2). Omitted, never null,
                # when there are none: same rule as `progress` below.
                if status_data.get("error_fields") is not None:
                    failure_data["fields"] = status_data["error_fields"]
                if status_data.get("error_values") is not None:
                    failure_data["values"] = status_data["error_values"]
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    status_code=200,
                    content={
                        "success": False,
                        "code": err.code,
                        "message": err.message,
                        "data": failure_data,
                    },
                )
            response_data = {
                "jobId": job_id,
                "status": status_data["status"],
                "layerCount": status_data.get("layer_count"),
                "estimatedPrintTime": status_data.get("estimated_print_time"),
                "resinVolumeMl": status_data.get("resin_volume_ml"),
                "error": status_data.get("error"),
                # Neutral support outcome (e.g. SUPPORT_NOT_NEEDED) rides on the
                # success:true path — a "no supports needed" result is NOT a
                # failure and must not block downstream slicing.
                "supportOutcome": status_data.get("support_outcome"),
                "hasSupportMesh": status_data.get("has_support_mesh", False),
                "hasHollowMesh": status_data.get("has_hollow_mesh", False),
                "hasCutMesh": status_data.get("has_cut_mesh", False),
                "hasOrthoResult": status_data.get("has_ortho_result", False),
            }
            if "ortho_progress" in status_data:
                response_data["orthoProgress"] = status_data["ortho_progress"]
            # Only when hollowing was skipped (agent/ortho_pipeline.py).
            if status_data.get("ortho_outcome"):
                response_data["orthoOutcome"] = status_data["ortho_outcome"]
            # model-store: the result is already in the store under this key,
            # so a later job names it instead of getting it uploaded back.
            if status_data.get("ortho_result_model"):
                response_data["orthoResultModel"] = status_data["ortho_result_model"]
            items = auto_process.snapshot(job_id)
            if items is not None:
                response_data["autoProcess"] = items
            from . import library_save
            saved = library_save.state_of(job_id)
            if saved is not None:
                response_data["librarySave"] = saved

            # Slice progress (percent + STAGE_* identifier) lives in the agent's
            # in-memory store, not status.json. The field is OMITTED entirely when
            # unavailable — never 0 or null, which a polling client would read as
            # the progress going backwards. Terminal jobs have already had their
            # entry cleared, so a COMPLETED response carries no progress.
            progress = get_job_progress(job_id)
            if progress is not None:
                response_data["progress"] = progress

            # Engine breakdown only once the job is COMPLETED (design D1).
            if status_data["status"] == JobStatus.COMPLETED.value:
                _set_completed_breakdown(response, job_id)

            return V2Response(success=True, data=response_data)

    # Check pending jobs (not yet executed)
    if job_id in _pending_jobs:
        _touch_pending(job_id)
        return V2Response(
            success=True,
            data={
                "jobId": job_id,
                # A job folder at this point means the job was submitted
                # (generate-supports / generate-hollow keep the table entry)
                # and status.json still says "pending": it waits in the queue.
                "status": JobStatus.PENDING.value if job_exists(job_id) else _pending_jobs[job_id]["status"],
                "config": _pending_jobs[job_id]["config"],
                "modelCount": len(_pending_jobs[job_id]["models"]),
            },
        )

    # Executed and waiting in the engine queue: execute / ortho-process drop the
    # job from _pending_jobs, and status.json stays "pending" until its turn.
    if job_exists(job_id):
        data = {"jobId": job_id, "status": JobStatus.PENDING.value}
        # A one-click run lists its models while it waits too: the page reads them every poll.
        items = auto_process.snapshot(job_id)
        if items is not None:
            data["autoProcess"] = items
        return V2Response(success=True, data=data)

    raise job_not_found(job_id)


@router.get("/slices/{job_id}/uchars", response_model=V2Response)
async def get_slice_uchars(job_id: str):
    """
    Get layer data as unsigned char arrays (for DS-Online compatibility).

    Note: This returns layer count and paths. Actual pixel data would need
    to be fetched separately due to size.
    """
    status_data = _job_status_or_raise(job_id)
    _require_completed(status_data, job_id)

    layer_count = status_data.get("layer_count", 0)

    # Return layer metadata (actual data fetched via /layers/{idx}.png)
    return V2Response(
        success=True,
        data={
            "uchars": {
                "layerCount": layer_count,
                "layerEndpoint": f"/api/v2/slices/{job_id}/layers/{{idx}}.png",
            }
        },
    )


@router.get("/slices/{job_id}/gcode", response_model=V2Response)
async def get_slice_gcode(job_id: str, response: Response = None):
    """
    Get G-code for the slice job.

    Note: the engine SLA output is .sl1 (images), not G-code.
    This endpoint returns metadata about the slicing result.
    """
    started = time.perf_counter()
    status_data = _job_status_or_raise(job_id)
    _require_completed(status_data, job_id)

    _set_srv_handle(response, started)
    # SLA doesn't produce G-code in the traditional sense
    # Return slicing metadata instead
    return V2Response(
        success=True,
        message="SLA slicing produces layer images, not G-code",
        data={
            "gcode": None,
            "layerCount": status_data.get("layer_count", 0),
            "estimatedPrintTime": status_data.get("estimated_print_time"),
            "resinVolumeMl": status_data.get("resin_volume_ml"),
            "format": "sl1",
        }
    )


@router.post("/slices/{job_id}/ortho-process", response_model=V2Response)
async def ortho_process(job_id: str, request: V2OrthoProcessRequest, background_tasks: BackgroundTasks):
    """
    Run the consolidated ortho processing pipeline server-side.

    Performs all 10 steps (hollow, extend, align, hex grid, drain holes,
    side wall drains, 4x boolean ops) as a single background task.

    The final result can be downloaded via GET /api/jobs/{job_id}/ortho_result.stl
    Poll GET /api/v2/slices/{job_id} for progress updates in orthoProgress field.
    """
    pending = _require_pending(job_id)

    if not pending["models"]:
        raise model_not_found("No models have been added to this job")

    await _prepare_ortho_job(job_id, pending)

    from .ortho_pipeline import run_ortho_pipeline

    background_tasks.add_task(run_ortho_pipeline, job_id, **_ortho_params(request))
    return V2Response(success=True, message="Ortho processing pipeline started", data={"jobId": job_id})


def _ortho_params(request: V2OrthoProcessRequest) -> Dict[str, Any]:
    """The keyword arguments run_ortho_pipeline takes."""
    return request.model_dump()


async def _prepare_ortho_job(job_id: str, pending: dict) -> None:
    """Make the job folder of an ortho run and land its model. Shared with the one-click job."""
    try:
        job_dir = create_job(job_id)
        input_path = job_dir / "input" / "model.stl"
        await _land_model(pending["models"][0], input_path)
        _pending_jobs.pop(job_id, None)
        _discard_spool(job_id)
    except APIError:
        raise
    except Exception as exc:
        raise internal_error(str(exc))


# ============================================================================
# PRZ Parser Endpoint
# ============================================================================

_PRZ_MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500 MB


def _ndarray_to_png_bytes(arr) -> bytes:
    """Encode a uint8 numpy ndarray as PNG bytes (grayscale or RGB)."""
    from io import BytesIO
    from PIL import Image
    buf = BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


@router.post("/prz/parse")
async def parse_prz_endpoint(file: UploadFile = File(..., description="PRZ V3.0 binary file")):
    """
    Parse a PRZ V3.0 file and return its header fields plus base64 preview images.

    Accepts multipart/form-data with a 'file' field containing a .prz binary.
    Returns JSON: header fields, preview_small_b64 (PNG base64), preview_large_b64 (PNG base64),
    layer_count, and session_id for subsequent layer image requests.
    """
    import base64
    import dataclasses

    from .prz_decoder import parse_prz

    file_data = await file.read()
    if len(file_data) > _PRZ_MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 500 MB)")

    try:
        prz = parse_prz(file_data)
    except ValueError as exc:
        logger.warning("PRZ file could not be read: %s", exc)
        raise HTTPException(status_code=400, detail="The file is not a valid PRZ file")

    session_id = str(uuid.uuid4())
    _prz_sessions[session_id] = (prz, time.time())

    return {
        "header": dataclasses.asdict(prz.header),
        "preview_small_b64": base64.b64encode(_ndarray_to_png_bytes(prz.preview_small)).decode(),
        "preview_large_b64": base64.b64encode(_ndarray_to_png_bytes(prz.preview_large)).decode(),
        "layer_count": prz.header.total_layers,
        "session_id": session_id,
    }


@router.get("/prz/{session_id}/layer/{index}")
async def get_prz_layer(session_id: str, index: int):
    """
    Return a single decoded PRZ layer as a grayscale PNG.

    Requires a session_id obtained from POST /prz/parse.
    Each successful call resets the session TTL (30 minutes).
    """
    entry = _prz_sessions.get(session_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"PRZ session not found: {session_id}")

    prz, _ = entry
    layer_count = prz.header.total_layers
    if index < 0 or index >= layer_count:
        raise HTTPException(
            status_code=422,
            detail=f"Layer index {index} out of range [0, {layer_count})",
        )

    arr = prz.decode_layer_image(index)
    _prz_sessions[session_id] = (prz, time.time())  # reset TTL

    return Response(content=_ndarray_to_png_bytes(arr), media_type="image/png")


@router.delete("/prz/{session_id}", status_code=204)
async def delete_prz_session(session_id: str):
    """
    Release a PRZ session from server memory.

    Call this when the viewer is closed to free the cached PRZ file immediately
    rather than waiting for the TTL to expire.
    """
    if session_id not in _prz_sessions:
        raise HTTPException(status_code=404, detail=f"PRZ session not found: {session_id}")
    _prz_sessions.pop(session_id)
    return Response(status_code=204)


# ============================================================================
# Helper Functions
# ============================================================================

# SLAConfig snake_case key → Mechado "Print.*" Title Case key
_SLA_RETRACT_TO_MECHADO = {
    "retract_distance":               "Retract Distance",
    "bottom_retract_distance":        "Bottom Retract Distance",
    "retract_second_distance":        "Retract Second Distance",
    "bottom_retract_second_distance": "Bottom Retract Second Distance",
}


def _inject_retract_overrides(config: Dict[str, Any]) -> None:
    """Guarantee retract keys land in the nested Mechado `Print` section.

    The PRZ encoder reads via `_get_float(config, "Print.Retract Distance")`,
    which splits on `.` and requires NESTED dict structure:
        config["Print"]["Retract Distance"]

    Frontend may send any of these source formats; this function normalises
    them all into the nested form expected by the encoder (priority order):

      1. Nested Mechado:     config["Print"]["Retract Distance"]   ← canonical
      2. Top-level Mechado:  config["Retract Distance"]
      3. Dotted-flat:        config["Print.Retract Distance"]
      4. SLAConfig snake:    config["retract_distance"]

    Mutates `config` in-place: ensures `config["Print"]` is a dict and contains
    every available retract key under its Mechado Title Case name.
    """
    print_section = config.get("Print")
    if not isinstance(print_section, dict):
        print_section = {}
        config["Print"] = print_section

    for sla_key, mechado_key in _SLA_RETRACT_TO_MECHADO.items():
        if mechado_key in print_section:
            continue  # canonical nested form already present
        if mechado_key in config:
            print_section[mechado_key] = config[mechado_key]
            continue
        dotted = f"Print.{mechado_key}"
        if dotted in config:
            print_section[mechado_key] = config[dotted]
            continue
        if sla_key in config:
            print_section[mechado_key] = config[sla_key]


# blur 閘控的真值來源已移至 `models.gate_blur`，因為 `prz_encoder` 也要用它，而
# prz_encoder 是本模組的下游——留在這裡會迫使它反向匯入整個路由模組。此別名保留
# 既有呼叫點與測試中的 `_gate_blur` 名稱。
_gate_blur = gate_blur


def _convert_v2_config_to_sla(config: Dict[str, Any]) -> Optional[SLAConfig]:
    """
    Convert DS-Online config format to SLAConfig.

    DS-Online uses keys like "Layer Height", we use "layer_height".
    """
    if not config:
        return None

    # Map DS-Online config keys to SLAConfig fields
    mapping = {
        "Layer Height": "layer_height",
        "Exposure Time": "exposure_time",
        "Bottom Exposure Time": "initial_exposure_time",
        "Machine Type": "printer_model",
        "Resin": "sla_material_settings_id",
        "Center": "center",
        "Anti-aliasing": "anti_aliasing",
        "Anti-aliasing Level": "anti_aliasing_level",
        "Grey Level": "gray_level",
        "Image Blur Pixel": "blur",
        "Shrinkage Compensation": "shrinkage_compensation",
        "Shrinkage Compensation X": "shrinkage_compensation_x",
        "Shrinkage Compensation Y": "shrinkage_compensation_y",
        "Shrinkage Compensation Z": "shrinkage_compensation_z",
        "Tolerance Compensation": "tolerance_compensation",
        "Tolerance Compensation A": "tolerance_compensation_a",
        "Tolerance Compensation B": "tolerance_compensation_b",
        "Bottom Tolerance Compensation": "bottom_tolerance_compensation",
        "Bottom Tolerance Compensation A": "bottom_tolerance_compensation_a",
        "Bottom Tolerance Compensation B": "bottom_tolerance_compensation_b",
        "Bottom Layer Count": "bottom_layer_count",
        "Retract Distance": "retract_distance",
        "Bottom Retract Distance": "bottom_retract_distance",
        "Retract Second Distance": "retract_second_distance",
        "Bottom Retract Second Distance": "bottom_retract_second_distance",
    }

    sla_dict = {}

    # Handle Print section if present
    print_config = config.get("Print", config)

    # First, load direct snake_case keys (v1 compatibility) as base values
    for key in SLAConfig.model_fields:
        if key in config:
            sla_dict[key] = config[key]

    # Then apply DS-Online key mapping (overrides snake_case if both exist)
    for ds_key, sla_key in mapping.items():
        if ds_key in print_config:
            sla_dict[sla_key] = print_config[ds_key]

    # `Image Blur` 開關閘控（見 _gate_blur）。必須在 mapping 迴圈之後套用，才能作用在
    # 已解析出的強度值上——不論它來自 snake `blur` 還是 DS-Online 的 `Image Blur Pixel`。
    blur_gated = _gate_blur(print_config.get("Image Blur"), sla_dict.get("blur"))
    if blur_gated is not None:
        sla_dict["blur"] = blur_gated

    # Handle "Image Size" array -> display_pixels_x, display_pixels_y
    image_size = print_config.get("Image Size")
    if isinstance(image_size, list) and len(image_size) >= 2:
        sla_dict["display_pixels_x"] = image_size[0]
        sla_dict["display_pixels_y"] = image_size[1]

    # Handle "Bed Size" array -> display_width, display_height
    bed_size = print_config.get("Bed Size")
    if isinstance(bed_size, list) and len(bed_size) >= 2:
        sla_dict["display_width"] = bed_size[0]
        sla_dict["display_height"] = bed_size[1]

    # Handle "Center" array -> center_x, center_y
    # External center values are offsets from display center,
    # so add display_width/2 and display_height/2 to get absolute position.
    center = print_config.get("center")
    if isinstance(center, list) and len(center) >= 2:
        dw = sla_dict.get("display_width", SLAConfig.model_fields["display_width"].default)
        dh = sla_dict.get("display_height", SLAConfig.model_fields["display_height"].default)
        sla_dict["center_x"] = center[0] + dw / 2
        sla_dict["center_y"] = center[1] + dh / 2

    if sla_dict:
        return SLAConfig(**sla_dict)
    return None


# 尺寸補償分組對照表：(開關欄位, {mechado Print 鍵: SLAConfig 欄位})。
# 前端不送開關鍵；某組只要寫入任一個非 None 值，就打開該組開關。
# 數值照原樣傳遞：倍率已是百分比，偏移正負號與引擎語意一致，不換算、不翻轉。
_MECHADO_COMPENSATION_GROUPS: Tuple[Tuple[str, Dict[str, str]], ...] = (
    ("shrinkage_compensation", {
        "Shrinkage Compensation X": "shrinkage_compensation_x",
        "Shrinkage Compensation Y": "shrinkage_compensation_y",
        "Shrinkage Compensation Z": "shrinkage_compensation_z",
    }),
    # A = 內徑（a > 0 孔變小）、B = 外徑（b > 0 外輪廓變大），單位 mm。
    ("tolerance_compensation", {
        "Tolerance Compensation A": "tolerance_compensation_a",
        "Tolerance Compensation B": "tolerance_compensation_b",
    }),
    # 底部層的層數沿用 `Print."Bottom Layer Count"`（上方已萃取為 bottom_layer_count）。
    ("bottom_tolerance_compensation", {
        "Bottom Tolerance Compensation A": "bottom_tolerance_compensation_a",
        "Bottom Tolerance Compensation B": "bottom_tolerance_compensation_b",
    }),
)


def _extract_sla_from_mechado(
    mechado: Dict[str, Any],
    center: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """從完整三段式 mechado config 萃取 SLAConfig 切片參數（回傳 dict，未建模）。

    方案 B（單一真相）：DS-Online 前端只送一份完整 mechado config（含 Machine /
    Print / Advanced 三段），後端由此萃取出引擎切片所需的 snake_case 欄位。

    與 `_convert_v2_config_to_sla` 的差異：本函式理解三段式巢狀結構，並涵蓋
    `Machine` 與 `Advanced` 區段（舊函式僅讀 `Print` 或頂層 snake，會丟失這兩段）。

    重要約定：
      - `display_width`/`display_height` 取自 `Machine.bed_size[2]`/`[3]`
        （bed_size 結構為 [x0, y0, x1, y1]，前兩元素為原點，非幅面尺寸）。
      - `Advanced.Anti-aliasing Level` 與 `Advanced.Image Blur Pixel` 在 mechado
        中已是後端刻度（前端 uiToDefault 已套 UI→backend 轉換），此處直接複製，
        不可再套任何刻度轉換。
      - `blur` 額外受 `Advanced."Image Blur"` 開關閘控（見 `_gate_blur`）。開關與刻度
        正交：閘控只決定要不要套用，不改變強度值本身。
      - `printer_model` 取自 `Machine.machine_type`（前端不另傳）。
      - 尺寸補償（見 `_MECHADO_COMPENSATION_GROUPS`）：`Print."Shrinkage
        Compensation X/Y/Z"`（百分比）、`"Tolerance Compensation A/B"` 與
        `"Bottom Tolerance Compensation A/B"`（mm）照原樣複製，不換算、不翻轉正負號。
        某組收到任一個非 None 值，就打開該組開關；mechado 中的開關鍵不讀。
        沒收到時開關維持 SLAConfig 預設（關閉）。
      - 任一來源欄位缺失時，留給 SLAConfig 預設值，不拋錯（僅記 log）。

    NOTE: 萃取出的 `anti_aliasing_level` 為切片控制值（引擎刻度 0/1/2），僅供
    SLAConfig / 切片引擎使用，不代表 PRZ 最終的顯示內容。
    """
    machine = mechado.get("Machine") or {}
    print_c = mechado.get("Print") or {}
    advanced = mechado.get("Advanced") or {}
    out: Dict[str, Any] = {}

    def put(key: str, val: Any) -> None:
        """僅在來源存在（非 None）時寫入；缺值留給 SLAConfig 預設。"""
        if val is not None:
            out[key] = val

    # ── 核心 9 欄位（對應前端 uiToBackendSlicing 權威清單）──────────────
    put("layer_height", print_c.get("Layer Height"))                      # 1

    image_size = machine.get("image_size")
    if isinstance(image_size, list) and len(image_size) >= 2:
        put("display_pixels_x", image_size[0])                            # 2
        put("display_pixels_y", image_size[1])                            # 3

    bed_size = machine.get("bed_size")                                    # [x0, y0, x1, y1]
    if isinstance(bed_size, list) and len(bed_size) >= 4:
        put("display_width", bed_size[2])                                 # 4  (索引標準)
        put("display_height", bed_size[3])                                # 5  (索引標準)

    put("anti_aliasing", advanced.get("Anti-aliasing"))                  # 6
    put("anti_aliasing_level", advanced.get("Anti-aliasing Level"))      # 7  直接複製
    put("gray_level", advanced.get("Grey Level"))                        # 8
    # 9  強度直接複製（不得二次刻度轉換），但受 `Image Blur` 開關閘控——見 _gate_blur
    put("blur", _gate_blur(advanced.get("Image Blur"),
                           advanced.get("Image Blur Pixel")))

    # ── 隨附欄位（非幾何 9 欄，但 SLAConfig 需要）────────────────────────
    put("printer_model", machine.get("machine_type"))
    put("exposure_time", print_c.get("Exposure Time"))
    put("initial_exposure_time", print_c.get("Bottom Exposure Time"))
    put("bottom_layer_count", print_c.get("Bottom Layer Count"))
    for sla_key, mechado_key in _SLA_RETRACT_TO_MECHADO.items():
        put(sla_key, print_c.get(mechado_key))

    # ── 尺寸補償：收到某組任一個非 None 值 → 打開該組開關 ────────────────
    for switch_key, key_map in _MECHADO_COMPENSATION_GROUPS:
        received = False
        for mechado_key, sla_key in key_map.items():
            val = print_c.get(mechado_key)
            if val is not None:
                put(sla_key, val)
                received = True
        if received:
            out[switch_key] = True

    # ── center：相對位移 → 絕對座標（依賴正確的 display_width/height）─────
    if isinstance(center, list) and len(center) >= 2:
        dw = out.get("display_width", SLAConfig.model_fields["display_width"].default)
        dh = out.get("display_height", SLAConfig.model_fields["display_height"].default)
        out["center_x"] = center[0] + dw / 2
        out["center_y"] = center[1] + dh / 2

    # 缺關鍵幾何欄位時記 log（不拋錯），便於除錯靜默退預設的情況。
    for critical in ("layer_height", "display_width", "display_height"):
        if critical not in out:
            logger.warning(
                "_extract_sla_from_mechado: missing '%s' in mechado config; "
                "SLAConfig default will be used", critical,
            )

    return out


def _resolve_prz_download_config(job_id: str, config: Dict[str, Any]) -> Dict[str, Any]:
    """解析 download.prz 的 config 來源（design：config body 改 optional）。

    - body 顯式提供（非空）config → 以 body 為優先，直接回傳。
    - body 未提供 config → 降級從 job 持久化的 `prz_config.json` 讀取。
    - 兩者皆無 → 拋出 validation error（無可用 config 生成 PRZ）。
    """
    if config:
        return config
    prz_config_path = get_job_dir(job_id) / "prz_config.json"
    if prz_config_path.exists():
        with open(prz_config_path) as f:
            return json.load(f)
    raise validation_error(
        "No config provided in request body and no persisted "
        "prz_config.json found for this job"
    )


def _build_sla_config(
    prz_config: Optional[Dict[str, Any]],
    snake_config: Optional[Dict[str, Any]],
    center: Optional[List[float]] = None,
) -> Optional[SLAConfig]:
    """組裝最終 SLAConfig：mechado 萃取為 base、snake config 欄位級覆蓋（design D3）。

    優先序（last-write-wins，欄位級）：
        _extract_sla_from_mechado(prz_config, center)   ← base
            └─ snake_config（PUT /config 傳入）的非 None 欄位逐欄覆蓋

    - 新流程：只送 mechado（snake_config 為空）→ 純萃取結果。
    - 舊流程：無 mechado、僅 snake_config → base 為空，行為退回
      `_convert_v2_config_to_sla(snake_config)`，與變更前一致。
    """
    snake = snake_config or {}
    merged: Dict[str, Any] = {}
    if prz_config is not None:
        merged.update(_extract_sla_from_mechado(prz_config, center))
    merged.update({k: v for k, v in snake.items() if v is not None})
    if merged:
        return SLAConfig(**merged)
    return _convert_v2_config_to_sla(snake)
