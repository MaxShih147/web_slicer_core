"""One-click processing as one job (openspec: auto-process-job).

The page used to send each model's steps one request at a time, so another
tab's job could run between two of its models, and a surgical guide was
oriented outside the queue altogether. Here the whole run is one job: it takes
one place in the engine queue and works through its models in order.

Per model:

1. orient    - surgical guide only: the angle is computed here.
2. placement - the job waits for the page to say where the model now stands
               (it applies the angle and drops the model to the plate; that
               logic stays in one place, the page).
3. run       - support generation or the ortho pipeline, as an ordinary job of
               its own (``jobId``), so every result endpoint and error code of
               the per-model flow applies unchanged.

A model that fails does not stop the others.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, BackgroundTasks
from pydantic import BaseModel

from . import api_v2, model_store
from .api_v2 import V2OrthoProcessRequest, V2Response, V2StoredModel
from .compute_process import run_in_process
from .engine_job_queue import get_engine_job_queue
from .errors import APIError, job_failed, job_not_found, missing_body, validation_error
from .jobs import (
    create_job, create_job_id, exception_text, mark_job_cancelled, run_support_generation, write_job_status,
)
from .models import JobStatus
from .ortho_pipeline import run_ortho_pipeline
from .sla_operations import GUIDE_ORIENT_TIMEOUT_SEC, EngineTimeoutError, time_limit

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2", tags=["v2"])

# How long the job waits for the page to place a model. The page answers on its
# next status poll; past this it is gone, and the queue is not held for it.
PLACEMENT_WAIT_SEC = 60

_IDENTITY = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


class AutoProcessItem(BaseModel):
    id: str  # the page's own name for the model; echoed back
    key: str
    # "surg_guide": this job computes the angle. None: the page already has it.
    orient: Optional[Literal["surg_guide"]] = None


class AutoProcessRequest(BaseModel):
    kind: Literal["support", "ortho"]
    items: List[AutoProcessItem]
    config: Dict[str, Any] = {}  # support: the engine config every model shares
    ortho: V2OrthoProcessRequest = V2OrthoProcessRequest()


class PlacementRequest(BaseModel):
    matrix: List[float]
    config: Dict[str, Any] = {}  # support: this model's own additions (its elevation)


@dataclass
class _Item:
    id: str
    key: str
    orient: Optional[str]
    state: str = "waiting"  # waiting | orienting | awaiting_placement | running | finished | failed
    rotation_rad: Optional[List[float]] = None
    job_id: Optional[str] = None
    code: Optional[str] = None
    message: Optional[str] = None
    placed: Optional[asyncio.Future] = None  # resolves to the coroutine function that runs the model


@dataclass
class _Batch:
    kind: str
    config: Dict[str, Any]
    ortho: V2OrthoProcessRequest
    items: List[_Item] = field(default_factory=list)
    index: int = 0
    finished_at: Optional[float] = None


_batches: Dict[str, _Batch] = {}
_KEEP_FINISHED_SEC = 3600


def snapshot(job_id: str) -> Optional[dict]:
    """What GET /slices/{job_id} reports as ``autoProcess``, or None for any other job."""
    batch = _batches.get(job_id)
    if batch is None:
        return None
    items = []
    for item in batch.items:
        entry: Dict[str, Any] = {"id": item.id, "state": item.state}
        if item.rotation_rad is not None:
            entry["rotationRad"] = item.rotation_rad
        if item.job_id is not None:
            entry["jobId"] = item.job_id
        if item.code is not None:
            entry["code"] = item.code
            entry["message"] = item.message
        items.append(entry)
    return {"index": batch.index, "count": len(batch.items), "items": items}


def run_of(job_id: str) -> Optional[str]:
    """The run that ``job_id`` is one model of, or None."""
    for run_id, batch in _batches.items():
        if any(item.job_id == job_id for item in batch.items):
            return run_id
    return None


def _forget_old_batches() -> None:
    now = time.monotonic()
    for job_id, batch in list(_batches.items()):
        if batch.finished_at is not None and now - batch.finished_at > _KEEP_FINISHED_SEC:
            del _batches[job_id]


def _fail(item: _Item, code: str, message: str) -> None:
    item.state = "failed"
    item.code = code
    item.message = message


async def _run_item(batch: _Batch, item: _Item) -> None:
    if item.orient == "surg_guide":
        item.state = "orienting"
        # The model as the page keeps it, unplaced: what POST /auto-orient is sent.
        detail = await run_in_process(
            api_v2._with_placed_model, item.key, _IDENTITY, api_v2._auto_orient_file, False,
            timeout_sec=time_limit(GUIDE_ORIENT_TIMEOUT_SEC),
        )
        item.rotation_rad = [float(v) for v in detail["rotation_rad"]]
    item.placed = asyncio.get_running_loop().create_future()
    item.state = "awaiting_placement"
    run = await asyncio.wait_for(item.placed, time_limit(PLACEMENT_WAIT_SEC))
    item.state = "running"
    await run()
    item.state = "finished"


async def _run_batch(job_id: str) -> None:
    batch = _batches[job_id]

    async def work() -> None:
        write_job_status(job_id, JobStatus.PROCESSING)
        page_gone = False
        for index, item in enumerate(batch.items):
            batch.index = index
            if page_gone:
                _fail(item, "JOB_TIMEOUT", "The page stopped answering before this model's turn")
                continue
            try:
                await _run_item(batch, item)
            except asyncio.TimeoutError:
                page_gone = True
                _fail(item, "JOB_TIMEOUT", f"The page did not place the model within {PLACEMENT_WAIT_SEC} seconds")
            except EngineTimeoutError as exc:
                _fail(item, "JOB_TIMEOUT", f"Orientation timed out after {exc.timeout_sec:g} seconds")
            except APIError as exc:
                logger.warning(
                    "[auto_process:%s] item %s failed: %s [traceId=%s] %s",
                    job_id, item.id, exc.code, exc.trace_id, exc.log_detail or "",
                )
                _fail(item, exc.code, exc.message)
            except Exception as exc:  # one model's failure is that model's alone
                logger.exception("[auto_process:%s] item %s failed", job_id, item.id)
                _fail(item, "JOB_FAILED", job_failed().message)  # its own text is in the log
        write_job_status(job_id, JobStatus.COMPLETED)

    try:
        await get_engine_job_queue().run(job_id, work)
        # Cancelled, or its page gone: the models done so far keep their result,
        # the one in hand and the ones not started say so. (After a full run
        # every model is finished or failed and this finds nothing.)
        for item in batch.items:
            if item.state not in ("finished", "failed"):
                if item.job_id is not None:
                    mark_job_cancelled(item.job_id)
                _fail(item, "JOB_CANCELLED", "The run was cancelled")
    except Exception as exc:
        logger.exception("[auto_process:%s] job failed", job_id)
        write_job_status(job_id, JobStatus.FAILED, error_detail=exception_text(exc))
    finally:
        batch.finished_at = time.monotonic()


@router.post("/auto-process", response_model=V2Response)
async def start_auto_process(request: AutoProcessRequest, background_tasks: BackgroundTasks):
    """Start a one-click run over stored models. Poll GET /slices/{jobId}: its
    ``autoProcess`` lists every model's state."""
    if not request.items:
        raise missing_body("items list is empty")
    # Every key is checked before the job exists: a missing one is the page's cue to upload it.
    api_v2._stored_models([V2StoredModel(key=item.key, matrix=_IDENTITY) for item in request.items])
    _forget_old_batches()
    job_id = create_job_id()
    create_job(job_id)
    _batches[job_id] = _Batch(
        kind=request.kind,
        config=dict(request.config),
        ortho=request.ortho,
        items=[_Item(id=item.id, key=item.key, orient=item.orient) for item in request.items],
    )
    background_tasks.add_task(_run_batch, job_id)
    return V2Response(success=True, message="Auto processing started", data={"jobId": job_id})


@router.post("/auto-process/{job_id}/items/{index}/placement", response_model=V2Response)
async def place_item(job_id: str, index: int, request: PlacementRequest):
    """Say where model *index* stands now, and (support) its own config
    additions. The model's job is made here and its id returned; the run starts
    at once. A request this refuses fails that model and the run moves on."""
    batch = _batches.get(job_id)
    if batch is None or not 0 <= index < len(batch.items):
        raise job_not_found(job_id)
    item = batch.items[index]
    if item.state != "awaiting_placement" or item.placed is None or item.placed.done():
        raise validation_error(f"model {index} is not waiting to be placed")

    child = create_job_id()
    try:
        stored = api_v2._stored_models([V2StoredModel(key=item.key, matrix=request.matrix)])
        pending = {
            "config": {**batch.config, **request.config},
            "models": [{"id": "stored_0", "type": "stored", "stored": stored}],
            "status": "created",
        }
        if batch.kind == "support":
            # What PUT /config then POST /generate-supports check and do, in that order.
            validation = api_v2._run_param_validation("slice", pending["config"])
            if not validation.ok:
                api_v2._raise_for_first_problem(validation.problems)
            sla_config = await api_v2._prepare_support_job(child, pending)

            async def run() -> None:
                await run_support_generation.__wrapped__(child, sla_config)
        else:
            await api_v2._prepare_ortho_job(child, pending)

            async def run() -> None:
                await run_ortho_pipeline.__wrapped__(child, **api_v2._ortho_params(batch.ortho))
    except APIError as exc:
        # Its folder may exist by now. Nothing will run it, and left "pending"
        # it would never be removed (agent-job-retention).
        mark_job_cancelled(child, exc.message)
        if not item.placed.done():
            item.placed.set_exception(exc)
        raise

    item.job_id = child
    if item.placed.done():  # the wait ran out while the model was being written
        mark_job_cancelled(child, "The model was placed too late")
        raise validation_error(f"model {index} is not waiting to be placed")
    item.placed.set_result(run)
    return V2Response(success=True, message="Model placed", data={"jobId": child})


@router.post("/auto-process/{job_id}/items/{index}/skip", response_model=V2Response)
async def skip_item(job_id: str, index: int):
    """The page could not get model *index* ready (turning it failed): the run
    goes on to the next model now instead of waiting out the placement limit."""
    batch = _batches.get(job_id)
    if batch is None or not 0 <= index < len(batch.items):
        raise job_not_found(job_id)
    item = batch.items[index]
    if item.state == "awaiting_placement" and item.placed is not None and not item.placed.done():
        item.placed.set_exception(APIError("JOB_FAILED", "The page skipped this model", 409))
    return V2Response(success=True, message="Model skipped")
