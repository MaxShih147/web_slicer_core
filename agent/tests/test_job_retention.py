"""agent-job-retention: jobs nobody uses any more are removed from disk.

Every test runs on its own JOBS_DIR under tmp_path; none touches agent/jobs.
"""

import asyncio
import io
import json
import logging
import os
import shutil
import time
from pathlib import Path

import pytest
import trimesh
from fastapi import BackgroundTasks, UploadFile
from fastapi.testclient import TestClient

from agent import api_v2, auto_process, config, jobs, main, model_store
from agent.engine_job_queue import get_engine_job_queue
from agent.errors import APIError, model_not_found
from agent.job_usage import job_ids_in_path
from agent.models import JobStatus

DAY = 86400.0
RETENTION = 14 * DAY


@pytest.fixture()
def store(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    monkeypatch.setattr(jobs, "JOBS_DIR", root)
    monkeypatch.setattr(api_v2, "JOBS_DIR", root)
    monkeypatch.setattr(api_v2, "PENDING_SPOOL_DIR", root / ".pending_spool")
    monkeypatch.setattr(api_v2, "_pending_jobs", {})
    return root


@pytest.fixture()
def client(store):
    # No "with": the lifespan (background loops) must not run here.
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.fixture()
def agent_log(caplog):
    """main.py turns propagation off for the agent logger; caplog needs it on."""
    logger = logging.getLogger("agent")
    before = logger.propagate
    logger.propagate = True
    caplog.set_level(logging.INFO, logger="agent")
    yield caplog
    logger.propagate = before


def _age(path: Path, days: float) -> None:
    """Set the folder's and status.json's mtime *days* back."""
    when = time.time() - days * DAY
    status = path / "status.json"
    if status.exists():
        os.utime(status, (when, when))
    os.utime(path, (when, when))


def _job(job_id: str, days: float = 15, status: JobStatus = JobStatus.COMPLETED) -> Path:
    path = jobs.create_job(job_id)
    (path / "output" / "model_boolean_union.stl").write_bytes(b"result")
    jobs.write_job_status(job_id, status)
    _age(path, days)
    return path


def _pending(job_id: str, idle_days: float = 15) -> dict:
    api_v2._pending_jobs[job_id] = {
        "config": {},
        "models": [],
        "status": "pending",
        "last_access": time.monotonic() - idle_days * DAY,
    }
    return api_v2._pending_jobs[job_id]


def _spool(job_id: str) -> Path:
    path = api_v2._spool_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"model")
    return path


def _sweep() -> int:
    return asyncio.run(api_v2.remove_expired_jobs(RETENTION))


def _api_code(call) -> str:
    with pytest.raises(APIError) as excinfo:
        call()
    return excinfo.value.code


class TestSetting:
    @pytest.mark.parametrize(
        "raw, bundled, hours",
        [
            ("48", True, 48),
            ("48", False, 48),
            ("0.5", False, 0.5),
            ("0", True, None),
            ("0", False, None),
            (None, True, 336),
            (None, False, None),
            *[
                (bad, bundled, 336 if bundled else None)
                for bad in ("-1", "abc", "", "nan", "inf", "-inf")
                for bundled in (True, False)
            ],
        ],
    )
    def test_retention_hours(self, monkeypatch, raw, bundled, hours):
        for name, value in (
            ("AGENT_JOB_RETENTION_HOURS", raw),
            ("BUNDLE_JOBS_DIR", "somewhere" if bundled else None),
        ):
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)
        assert config.job_retention_hours() == hours


class TestWhatIsRemoved:
    @pytest.mark.parametrize("status", [JobStatus.COMPLETED, JobStatus.FAILED])
    def test_expired_job_is_gone_and_reads_as_not_found(self, client, status):
        path = _job("old", status=status)
        assert _sweep() == 1
        assert not path.exists()
        response = client.get("/api/v2/slices/old")
        assert response.status_code == 404
        assert response.json()["code"] == "JOB_NOT_FOUND"

    def test_recent_job_is_untouched(self, store):
        path = _job("recent", days=13)
        assert _sweep() == 0
        assert (path / "output" / "model_boolean_union.stl").read_bytes() == b"result"

    def test_newer_status_file_keeps_the_job(self, store):
        path = _job("rewritten")
        os.utime(path / "status.json")
        assert _sweep() == 0 and path.exists()

    def test_newer_folder_keeps_the_job(self, store):
        path = _job("touched")
        os.utime(path)
        assert _sweep() == 0 and path.exists()

    def test_time_in_the_future_keeps_the_job(self, store):
        path = _job("future", days=-30)
        assert _sweep() == 0 and path.exists()

    @pytest.mark.parametrize("content", [None, "{not json", "[]", b"\xff\xfe\x00"])
    def test_missing_or_corrupt_status_uses_the_folder_time(self, store, content):
        old, recent = _job("old"), _job("recent")
        for path in (old, recent):
            if content is None:
                (path / "status.json").unlink()
            elif isinstance(content, bytes):
                (path / "status.json").write_bytes(content)
            else:
                (path / "status.json").write_text(content)
        # Corrupt status.json is new here; only the folder's time may count.
        for path, days in ((old, 15), (recent, 13)):
            when = time.time() - days * DAY
            os.utime(path, (when, when))
        assert _sweep() == 1
        assert not old.exists() and recent.exists()

    def test_other_entries_stay(self, store):
        named = store / "not a job"
        named.mkdir()
        spool = _spool("someone")
        loose = store / "looks-like-an-id"
        loose.write_bytes(b"a file, not a folder")
        # The model store ages its own files.
        stored = store / model_store.STORE_DIR.name / "model.imesh"
        stored.parent.mkdir()
        stored.write_bytes(b"model")
        for path in (named, spool.parent, loose, stored.parent):
            _age(path, 400)
        assert _sweep() == 0
        assert stored.is_file()
        assert named.is_dir() and spool.is_file() and loose.is_file()


class TestBusyJobs:
    @pytest.mark.parametrize("status", [JobStatus.PENDING, JobStatus.PROCESSING])
    def test_submitted_job_is_never_removed(self, store, status):
        path = _job("busy", days=400, status=status)
        assert _sweep() == 0 and path.exists()

    def test_running_and_waiting_jobs_are_never_removed(self, store):
        # COMPLETED on disk and idle in memory: only the queue protects them.
        paths = [_job("running", days=400), _job("waiting", days=400)]
        _pending("running", 400)
        _pending("waiting", 400)

        async def scenario():
            gate = asyncio.Event()
            queue = get_engine_job_queue()
            tasks = [asyncio.create_task(queue.run(j, gate.wait)) for j in ("running", "waiting")]
            await asyncio.sleep(0.01)
            assert queue.snapshot() == {
                "running_job_id": "running",
                "pending_job_ids": ["waiting"],
            }
            removed = await api_v2.remove_expired_jobs(RETENTION)
            gate.set()
            await asyncio.gather(*tasks)
            return removed

        assert asyncio.run(scenario()) == 0
        assert all(p.exists() for p in paths)
        assert set(api_v2._pending_jobs) == {"running", "waiting"}


    def test_cancelled_job_expires_like_any_other(self, store):
        path = _job("cancelled", days=0, status=JobStatus.PROCESSING)

        async def scenario():
            queue = get_engine_job_queue()
            run = asyncio.create_task(queue.run("cancelled", asyncio.Event().wait))
            await asyncio.sleep(0.01)
            assert await queue.cancel("cancelled")
            await run

        asyncio.run(scenario())
        _age(path, 15)
        assert _sweep() == 1 and not path.exists()

    @pytest.mark.parametrize("too_late", [False, True])
    def test_one_click_model_that_never_ran_can_expire(self, store, monkeypatch, too_late):
        """Its folder is made before the placement is accepted; left "pending"
        with nothing to run it, it would be kept until the next restart."""

        async def scenario():
            item = auto_process._Item(id="m", key="k", orient=None, state="awaiting_placement")
            item.placed = asyncio.get_running_loop().create_future()
            batch = auto_process._Batch(
                kind="ortho", config={}, ortho=auto_process.V2OrthoProcessRequest(), items=[item]
            )

            async def prepare(job_id, pending):
                jobs.create_job(job_id)
                if too_late:
                    item.placed.cancel()
                else:
                    raise model_not_found("gone")

            monkeypatch.setattr(auto_process, "_batches", {"run": batch})
            monkeypatch.setattr(api_v2, "_stored_models", lambda models: None)
            monkeypatch.setattr(api_v2, "_prepare_ortho_job", prepare)
            with pytest.raises(APIError) as excinfo:
                await auto_process.place_item("run", 0, auto_process.PlacementRequest(matrix=[]))
            if not too_late:
                item.placed.exception()  # seen, so asyncio does not complain
            return excinfo.value.code

        assert asyncio.run(scenario()) == ("VALIDATION_ERROR" if too_late else "MODEL_NOT_FOUND")
        [path] = store.iterdir()
        assert jobs.read_job_status(path.name)["status"] == "failed"
        _age(path, 15)
        assert _sweep() == 1 and not path.exists()


class TestPendingJobs:
    # PENDING too: the case that would be skipped for ever once out of the table.
    @pytest.mark.parametrize("status", [JobStatus.COMPLETED, JobStatus.PENDING])
    def test_folder_spool_and_entry_all_go(self, store, status):
        path = _job("idle", status=status)
        _pending("idle")
        spool = _spool("idle")
        assert _sweep() == 1
        assert not path.exists() and not spool.exists()
        assert "idle" not in api_v2._pending_jobs

    def test_without_a_folder(self, store):
        _pending("idle")
        spool = _spool("idle")
        assert _sweep() == 1
        assert not spool.exists() and not api_v2._pending_jobs

    def test_not_idle_long_enough(self, store):
        path = _job("used")
        _pending("used", idle_days=13)
        _pending("memory-only", idle_days=13)
        assert _sweep() == 0
        assert path.exists() and set(api_v2._pending_jobs) == {"used", "memory-only"}

    def test_idle_entry_with_a_recently_used_folder(self, store):
        path = _job("polled", days=1)
        _pending("polled")
        assert _sweep() == 0
        assert path.exists() and "polled" in api_v2._pending_jobs

    def test_execute_still_works_before_expiry(self, store):
        created = asyncio.run(api_v2.create_slice_job(api_v2.V2SliceCreateRequest()))
        job_id = created.data["jobId"]
        stl = trimesh.creation.box(extents=[2, 2, 2]).export(file_type="stl")
        asyncio.run(
            api_v2.upload_model_file(job_id, UploadFile(filename="m.stl", file=io.BytesIO(stl)))
        )
        api_v2._pending_jobs[job_id]["last_access"] -= 13 * DAY
        assert _sweep() == 0
        assert asyncio.run(api_v2.execute_slice_job(job_id, BackgroundTasks())).success

    def test_everything_stays_when_the_folder_cannot_be_renamed(self, store, monkeypatch):
        path = _job("locked", status=JobStatus.PENDING)
        _pending("locked")
        spool = _spool("locked")
        with monkeypatch.context() as patch:
            patch.setattr(jobs.os, "rename", _refuse)
            assert _sweep() == 0
        assert path.exists() and spool.exists() and "locked" in api_v2._pending_jobs
        code = _api_code(
            lambda: asyncio.run(api_v2.execute_slice_job("locked", BackgroundTasks()))
        )
        assert code == "MODEL_NOT_FOUND"  # no model here; NOT "already executed"

        _pending("locked")
        assert _sweep() == 1
        assert not path.exists() and not spool.exists() and not api_v2._pending_jobs


def _refuse(*args, **kwargs):
    raise PermissionError("in use")


class TestFailures:
    def test_rename_failure_only_affects_that_job(self, store, monkeypatch, agent_log):
        paths = {name: _job(name) for name in ("a", "b", "c")}
        real = os.rename

        def rename(src, dst):
            if Path(src).name == "b":
                _refuse()
            real(src, dst)

        with monkeypatch.context() as patch:
            patch.setattr(jobs.os, "rename", rename)
            assert _sweep() == 2
        assert [n for n, p in paths.items() if p.exists()] == ["b"]
        assert any(r.levelno == logging.WARNING and "b" in r.getMessage() for r in agent_log.records)
        assert _sweep() == 1

    @pytest.mark.skipif(os.name != "nt", reason="open files block a rename on Windows only")
    def test_file_open_in_another_program(self, store):
        held, other = _job("held"), _job("other")
        with open(held / "output" / "model_boolean_union.stl", "rb"):
            assert _sweep() == 1
            assert held.exists() and not other.exists()
        assert _sweep() == 1
        assert not held.exists()

    def test_delete_failure_is_retried_next_round(self, client, store, monkeypatch, agent_log):
        _job("a")
        with monkeypatch.context() as patch:
            patch.setattr(jobs.shutil, "rmtree", _refuse)
            assert _sweep() == 0
        assert [p.name for p in store.iterdir()] == [".trash-a"]
        assert client.get("/api/v2/slices/a").json()["code"] == "JOB_NOT_FOUND"
        assert any(r.levelno == logging.WARNING for r in agent_log.records)
        _sweep()
        assert list(store.iterdir()) == []

    def test_job_is_already_gone_while_its_files_are_being_deleted(self, store, monkeypatch):
        _job("a")
        seen = []
        real = shutil.rmtree

        def rmtree(path, *args, **kwargs):
            seen.append(jobs.job_exists("a"))
            real(path, *args, **kwargs)

        monkeypatch.setattr(jobs.shutil, "rmtree", rmtree)
        _sweep()
        assert seen == [False]

    def test_number_removed_is_logged(self, store, agent_log):
        _job("a")
        _job("b")
        _sweep()
        assert any("2" in r.getMessage() and r.levelno == logging.INFO for r in agent_log.records)


class TestUsage:
    @pytest.mark.parametrize(
        "path, ids",
        [
            ("/api/v2/slices/a", ["a"]),
            ("/api/v2/slices/a/preview.zip", ["a"]),
            ("/api/v2/auto-process/a/items/0/placement", ["a"]),
            ("/api/v2/auto-process", []),
            ("/api/jobs/a/boolean.stl", ["a"]),
            ("/api/v2/slices", []),
            ("/api/v2/slices/", []),
            ("/api/v2/prz/a/layer/1", []),
            ("/", []),
        ],
    )
    def test_ids_in_path(self, path, ids):
        assert job_ids_in_path(path) == ids

    @pytest.mark.parametrize("url", ["/api/v2/slices/{}", "/api/jobs/{}/boolean.stl"])
    def test_status_and_download_keep_the_job(self, client, url):
        (jobs.JOBS_DIR).mkdir(exist_ok=True)
        path = _job("used")
        client.get(url.format("used"))
        assert time.time() - path.stat().st_mtime < 60
        assert _sweep() == 0 and path.exists()

    def test_at_most_once_in_ten_minutes(self, store):
        path = _job("a")
        for minutes, updated in ((9, False), (11, True), (-60, True)):
            before = time.time() - minutes * 60
            os.utime(path, (before, before))
            jobs.touch_job("a")
            assert (abs(path.stat().st_mtime - before) > 1) is updated

    def test_unknown_job_creates_nothing(self, client, store):
        assert client.get("/api/v2/slices/nope").json()["code"] == "JOB_NOT_FOUND"
        client.get("/api/jobs/nope/boolean.stl")
        assert list(store.iterdir()) == []

    @pytest.mark.parametrize("bad", ["..%5Csecret", "..", "%2E%2E%5Csecret", "ok%0A"])
    def test_nothing_outside_the_store_is_touched(self, client, store, bad):
        secret = store.parent / "secret"
        secret.mkdir()
        for path in (secret, store.parent, store):
            _age(path, 15)
        before = [p.stat().st_mtime for p in (secret, store.parent, store)]
        client.get(f"/api/v2/slices/{bad}")
        client.get(f"/api/jobs/{bad}/boolean.stl")
        client.post(f"/api/v2/auto-process/{bad}/items/0/skip")
        jobs.touch_job("..\\secret")
        jobs.touch_job("../secret")
        assert [p.stat().st_mtime for p in (secret, store.parent, store)] == before

    def test_failure_to_record_does_not_change_the_response(self, client, monkeypatch, agent_log):
        path = _job("a")
        expected = client.get("/api/v2/slices/a").json()
        _age(path, 15)
        monkeypatch.setattr(jobs.os, "utime", _refuse)
        response = client.get("/api/v2/slices/a")
        assert response.status_code == 200 and response.json() == expected
        assert any(r.levelno == logging.WARNING for r in agent_log.records)


def _post_boolean(client, parent=""):
    stl = trimesh.creation.box(extents=[2, 2, 2]).export(file_type="stl")
    return client.post(
        "/api/v2/boolean",
        files={"mesh_a": ("a.stl", stl), "mesh_b": ("b.stl", stl)},
        data={"operation": "union", "parent_job_id": parent},
    )


class TestBoolean:
    @pytest.fixture(autouse=True)
    def _fake_boolean(self, monkeypatch):
        def fake(mesh_a, mesh_b, operation, output):
            Path(output).write_bytes(b"result")
            return True, None, None

        monkeypatch.setenv("AGENT_COMPUTE_INLINE", "1")  # or the fake is not seen
        monkeypatch.setattr("agent.sla_operations.boolean_operation", fake)

    def test_parent_counts_as_used(self, client):
        parent = _job("parent")
        (parent / "debug").mkdir()  # otherwise creating it would update the time
        _age(parent, 15)
        assert _post_boolean(client, "parent").status_code == 200
        assert time.time() - parent.stat().st_mtime < 60

    def test_unknown_parent_creates_nothing(self, client, store):
        assert _post_boolean(client, "nope").status_code == 200
        assert not (store / "nope").exists()

    def test_malformed_parent_is_not_recorded(self, client, store):
        secret = store.parent / "secret"
        (secret / "debug").mkdir(parents=True)
        _age(secret, 15)
        before = secret.stat().st_mtime
        _post_boolean(client, "../secret")
        assert secret.stat().st_mtime == before

    def _only_status(self, store) -> str:
        [path] = [p for p in store.iterdir() if p.name != "parent"]
        return json.loads((path / "status.json").read_text())["status"]

    def test_exception_marks_the_job_failed(self, client, store, monkeypatch):
        def boom(*args):
            raise RuntimeError("boom")

        monkeypatch.setattr("agent.sla_operations.boolean_operation", boom)
        response = _post_boolean(client)
        assert response.status_code == 500
        assert response.json()["code"] == "INTERNAL_ERROR"
        assert "boom" not in response.text
        assert self._only_status(store) == "failed"

    def test_exception_after_the_operation_marks_the_job_failed(self, client, store, monkeypatch):
        _job("parent")
        real = shutil.copy2

        def copy2(src, dst):
            if str(dst).endswith("_output.stl"):
                raise OSError("disk full")
            return real(src, dst)

        monkeypatch.setattr(api_v2.shutil, "copy2", copy2)
        response = _post_boolean(client, "parent")
        assert response.status_code == 500 and "disk full" not in response.text
        assert self._only_status(store) == "failed"


class TestLoop:
    def test_first_round_after_a_minute_then_every_six_hours(self, monkeypatch, agent_log):
        sleeps, rounds = [], []

        async def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 4:
                raise asyncio.CancelledError

        async def failing(retention_sec):
            rounds.append((len(sleeps), retention_sec))
            raise RuntimeError("boom")

        monkeypatch.setattr(api_v2.asyncio, "sleep", sleep)
        monkeypatch.setattr(api_v2, "remove_expired_jobs", failing)
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(api_v2.job_retention_loop(5.0))
        assert sleeps == [60, 6 * 3600, 6 * 3600, 6 * 3600]
        assert rounds == [(1, 5.0), (2, 5.0), (3, 5.0)]

    @pytest.mark.parametrize("raw, expected", [("2", [7200.0]), ("0", [])])
    def test_lifespan_starts_and_cancels_it(self, store, monkeypatch, raw, expected):
        started, cancelled = [], []

        async def loop(retention_sec):
            started.append(retention_sec)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.append(retention_sec)
                raise

        monkeypatch.setenv("AGENT_JOB_RETENTION_HOURS", raw)
        monkeypatch.setattr(main, "job_retention_loop", loop)
        with TestClient(main.app) as client:
            assert client.get("/api/health").status_code == 200
        assert started == expected and cancelled == expected
