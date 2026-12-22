"""One-click processing as one job (openspec: auto-process-job).

The promises under test: the whole run holds one place in the engine queue
from its first model to its last; each model waits for the page to place it;
one model's failure is that model's alone.
"""
import asyncio
import hashlib
import struct

import numpy as np
import pytest
import trimesh

from agent import api_v2, auto_process, model_store
from agent.engine_job_queue import get_engine_job_queue
from agent.errors import APIError
from agent.jobs import read_job_status, write_job_status
from agent.models import JobStatus

IDENTITY = [1.0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
LIFTED = IDENTITY[:14] + [5.0, 1]


class _Tasks:
    """BackgroundTasks, but the task starts now and the test goes on."""

    def __init__(self):
        self.started = []

    def add_task(self, fn, *args):
        self.started.append(asyncio.ensure_future(fn(*args)))


@pytest.fixture
def key(tmp_path, monkeypatch):
    monkeypatch.setattr(model_store, "STORE_DIR", tmp_path / ".model_store")
    monkeypatch.setattr(api_v2, "JOBS_DIR", tmp_path)
    monkeypatch.setattr("agent.jobs.JOBS_DIR", tmp_path)
    monkeypatch.setenv("AGENT_COMPUTE_INLINE", "1")
    auto_process._batches.clear()
    m = trimesh.creation.icosphere(subdivisions=2, radius=8.0)
    v = np.asarray(m.vertices, "<f4")
    f = np.asarray(m.faces, "<u4")
    data = b"DSIMESH1" + struct.pack("<II", len(v), len(f)) + v.tobytes() + f.tobytes()
    key = hashlib.sha256(data).hexdigest()
    model_store.put_stream(key, [data])
    yield key
    auto_process._batches.clear()


@pytest.fixture
def engine(monkeypatch):
    """Stands in for the engine: records each run, and what the queue held then."""
    runs = []

    async def support(job_id, config):
        runs.append(("support", job_id, config, get_engine_job_queue().snapshot()["running_job_id"]))
        write_job_status(job_id, JobStatus.COMPLETED, has_support_mesh=True)

    async def ortho(job_id, **params):
        runs.append(("ortho", job_id, params, get_engine_job_queue().snapshot()["running_job_id"]))
        write_job_status(job_id, JobStatus.COMPLETED)

    monkeypatch.setattr(auto_process.run_support_generation, "__wrapped__", support)
    monkeypatch.setattr(auto_process.run_ortho_pipeline, "__wrapped__", ortho)
    return runs


async def _state(job_id, index, wanted, tries=200):
    for _ in range(tries):
        item = auto_process.snapshot(job_id)["items"][index]
        if item["state"] == wanted:
            return item
        await asyncio.sleep(0.01)
    raise AssertionError(f"item {index} never reached {wanted}: {auto_process.snapshot(job_id)}")


async def _start(kind, key, n=2, orient=None, config=None):
    tasks = _Tasks()
    request = auto_process.AutoProcessRequest(
        kind=kind,
        items=[{"id": f"m{i}", "key": key, "orient": orient} for i in range(n)],
        config=config or {},
    )
    response = await auto_process.start_auto_process(request, tasks)
    return response.data["jobId"], tasks


async def _place(job_id, index, matrix=LIFTED, config=None):
    return await auto_process.place_item(
        job_id, index, auto_process.PlacementRequest(matrix=matrix, config=config or {}))


def test_the_run_holds_one_place_in_the_queue_for_all_its_models(key, engine):
    async def scenario():
        job_id, tasks = await _start("support", key)
        other = asyncio.ensure_future(get_engine_job_queue().run("another-tab", _noop))
        await _state(job_id, 0, "awaiting_placement")
        assert auto_process.snapshot(job_id)["items"][1]["state"] == "waiting"
        first = (await _place(job_id, 0)).data["jobId"]
        await _state(job_id, 1, "awaiting_placement")
        assert not other.done()  # still behind the run, between its two models
        second = (await _place(job_id, 1)).data["jobId"]
        await asyncio.gather(*tasks.started, other)
        return job_id, first, second

    async def _noop():
        engine.append(("other",))

    job_id, first, second = asyncio.run(scenario())
    assert [run[0] for run in engine] == ["support", "support", "other"]
    assert [run[1] for run in engine[:2]] == [first, second]
    assert all(run[3] == job_id for run in engine[:2])
    assert read_job_status(job_id)["status"] == "completed"
    assert [i["state"] for i in auto_process.snapshot(job_id)["items"]] == ["finished", "finished"]


def test_a_model_runs_with_the_shared_config_plus_its_own(key, engine):
    async def scenario():
        job_id, tasks = await _start("support", key, n=1, config={"support_object_elevation": 5, "pad_enable": True})
        await _state(job_id, 0, "awaiting_placement")
        await _place(job_id, 0, config={"support_object_elevation": 7.5})
        await asyncio.gather(*tasks.started)

    asyncio.run(scenario())
    config = engine[0][2]
    assert config.support_object_elevation == 7.5 and config.pad_enable is True and config.supports_enable is True


def test_the_model_lands_where_the_page_placed_it(key, engine, tmp_path):
    async def scenario():
        job_id, tasks = await _start("ortho", key, n=1)
        await _state(job_id, 0, "awaiting_placement")
        child = (await _place(job_id, 0, matrix=LIFTED)).data["jobId"]
        await asyncio.gather(*tasks.started)
        return child

    child = asyncio.run(scenario())
    assert engine[0][0] == "ortho" and engine[0][2] == api_v2.V2OrthoProcessRequest().model_dump()
    placed, _ = model_store._placed_tables_from_file(tmp_path / child / "input" / "model.imesh")
    original, _ = model_store._placed_tables(key, IDENTITY)
    assert np.allclose(placed[:, 2], original[:, 2] + 5.0) and np.array_equal(placed[:, :2], original[:, :2])


def test_a_refused_placement_fails_that_model_and_the_run_goes_on(key, engine):
    async def scenario():
        job_id, tasks = await _start("support", key)
        await _state(job_id, 0, "awaiting_placement")
        with pytest.raises(APIError) as refused:
            await _place(job_id, 0, config={"support_base_diameter": 0})
        await _state(job_id, 1, "awaiting_placement")
        await _place(job_id, 1)
        await asyncio.gather(*tasks.started)
        return job_id, refused.value

    job_id, refused = asyncio.run(scenario())
    first, second = auto_process.snapshot(job_id)["items"]
    assert first["state"] == "failed" and first["code"] == refused.code == "SUPPORT_PARAM_INVALID"
    assert second["state"] == "finished" and len(engine) == 1


def test_a_page_that_stops_answering_does_not_hold_the_queue(key, engine, monkeypatch):
    monkeypatch.setattr(auto_process, "PLACEMENT_WAIT_SEC", 0.05)

    async def scenario():
        job_id, tasks = await _start("support", key, n=3)
        await asyncio.wait_for(asyncio.gather(*tasks.started), 2)  # one wait, not three
        return job_id

    job_id = asyncio.run(scenario())
    items = auto_process.snapshot(job_id)["items"]
    assert [(i["state"], i["code"]) for i in items] == [("failed", "JOB_TIMEOUT")] * 3
    assert engine == [] and read_job_status(job_id)["status"] == "completed"
    assert get_engine_job_queue().snapshot()["running_job_id"] is None


def test_a_guide_is_oriented_by_the_job_before_it_asks_for_the_placement(key, engine, monkeypatch):
    seen = []

    def orient(path, debug):
        seen.append(open(path, "rb").read())
        return {"rotation_rad": [0.5, 0, 1.25]}

    monkeypatch.setattr(api_v2, "_auto_orient_file", orient)

    async def scenario():
        job_id, tasks = await _start("support", key, n=1, orient="surg_guide")
        item = await _state(job_id, 0, "awaiting_placement")
        running = get_engine_job_queue().snapshot()["running_job_id"]
        await _place(job_id, 0)
        await asyncio.gather(*tasks.started)
        return job_id, item, running

    job_id, item, running = asyncio.run(scenario())
    assert item["rotationRad"] == [0.5, 0, 1.25]
    assert running == job_id  # oriented inside the run's place in the queue
    assert seen == [model_store.path_of(key).read_bytes()]  # the model as the page keeps it, unplaced


def test_a_key_the_store_does_not_hold_stops_the_run_before_it_starts(key):
    async def scenario():
        with pytest.raises(APIError) as refused:
            await _start("support", "3" * 64)
        return refused.value

    assert asyncio.run(scenario()).code == "MODEL_NOT_FOUND"
    assert auto_process._batches == {}


def test_only_a_model_that_waits_can_be_placed(key, engine):
    async def scenario():
        job_id, tasks = await _start("support", key)
        await _state(job_id, 0, "awaiting_placement")
        with pytest.raises(APIError):
            await _place(job_id, 1)
        with pytest.raises(APIError):
            await _place("nope", 0)
        await _place(job_id, 0)
        await _state(job_id, 1, "awaiting_placement")
        await _place(job_id, 1)
        await asyncio.gather(*tasks.started)

    asyncio.run(scenario())


def test_a_model_the_page_skips_does_not_hold_the_others_up(key, engine):
    async def scenario():
        job_id, tasks = await _start("support", key)
        await _state(job_id, 0, "awaiting_placement")
        await auto_process.skip_item(job_id, 0)
        await _state(job_id, 1, "awaiting_placement")
        await _place(job_id, 1)
        await asyncio.gather(*tasks.started)
        return job_id

    job_id = asyncio.run(scenario())
    assert [i["state"] for i in auto_process.snapshot(job_id)["items"]] == ["failed", "finished"]
    assert len(engine) == 1


def test_a_run_that_waits_in_the_queue_still_lists_its_models(key, engine):
    """Found with two browser tabs: the status of a waiting run had no
    ``autoProcess``, and the page read that as a lost run."""
    async def scenario():
        release = asyncio.Event()
        other = asyncio.ensure_future(get_engine_job_queue().run("another-tab", release.wait))
        await asyncio.sleep(0)
        job_id, tasks = await _start("support", key, n=1)
        await asyncio.sleep(0.05)
        waiting = (await api_v2.get_slice_job_status(job_id)).data
        release.set()
        await other
        await _state(job_id, 0, "awaiting_placement")
        await _place(job_id, 0)
        await asyncio.gather(*tasks.started)
        return waiting

    waiting = asyncio.run(scenario())
    assert waiting["status"] == "pending"
    assert [item["state"] for item in waiting["autoProcess"]["items"]] == ["waiting"]


def test_cancelling_a_run_keeps_what_is_done_and_ends_the_rest(key, engine, monkeypatch):
    """job-limits-and-cancel: the first model keeps its result, the model in
    hand and the one not started report JOB_CANCELLED, and the queue moves on."""
    in_hand = asyncio.Event()

    async def support(job_id, config):
        if in_hand.is_set():  # only the first model's run ends by itself
            await asyncio.sleep(100)
        in_hand.set()
        write_job_status(job_id, JobStatus.COMPLETED, has_support_mesh=True)

    monkeypatch.setattr(auto_process.run_support_generation, "__wrapped__", support)

    async def scenario():
        job_id, tasks = await _start("support", key, n=3)
        after = []

        async def next_tab():
            after.append("ran")

        other = asyncio.ensure_future(get_engine_job_queue().run("another-tab", next_tab))
        await _state(job_id, 0, "awaiting_placement")
        first = (await _place(job_id, 0)).data["jobId"]
        await _state(job_id, 1, "awaiting_placement")
        second = (await _place(job_id, 1)).data["jobId"]
        await _state(job_id, 1, "running")
        write_job_status(second, JobStatus.PROCESSING)
        assert (await api_v2.cancel_job(job_id)).data["cancelled"] is True
        await asyncio.gather(*tasks.started, other)
        return job_id, first, second, after

    job_id, first, second, after = asyncio.run(scenario())
    items = auto_process.snapshot(job_id)["items"]
    assert [item["state"] for item in items] == ["finished", "failed", "failed"]
    assert [item.get("code") for item in items] == [None, "JOB_CANCELLED", "JOB_CANCELLED"]
    assert read_job_status(first)["status"] == JobStatus.COMPLETED.value
    assert read_job_status(second)["error_code"] == "JOB_CANCELLED"
    assert read_job_status(job_id)["error_code"] == "JOB_CANCELLED"
    assert after == ["ran"]


def test_cancelling_the_model_in_hand_ends_the_run(key, engine, monkeypatch):
    """The page waits on the model's own job while it runs, so that is the id
    its Cancel button sends: the run ends, as it does by its own id."""

    async def support(job_id, config):
        await asyncio.sleep(100)

    monkeypatch.setattr(auto_process.run_support_generation, "__wrapped__", support)

    async def scenario():
        job_id, tasks = await _start("support", key, n=2)
        await _state(job_id, 0, "awaiting_placement")
        child = (await _place(job_id, 0)).data["jobId"]
        await _state(job_id, 0, "running")
        write_job_status(child, JobStatus.PROCESSING)
        answer = (await api_v2.cancel_job(child)).data
        await asyncio.gather(*tasks.started)
        return job_id, child, answer

    job_id, child, answer = asyncio.run(scenario())
    assert answer == {"jobId": child, "cancelled": True}
    assert [item.get("code") for item in auto_process.snapshot(job_id)["items"]] == ["JOB_CANCELLED", "JOB_CANCELLED"]
    assert read_job_status(child)["error_code"] == "JOB_CANCELLED"
    assert read_job_status(job_id)["error_code"] == "JOB_CANCELLED"
