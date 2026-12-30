"""agent-error-response-hygiene: raw error text stays on this computer.

Every test plants MARKER where an engine or a Python exception would put its
text, then looks for it in the response (must be absent) and in the job folder
or the agent log (must be present, under the traceId of the response).
"""
import asyncio
import json
import logging
import os
import pickle
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from agent import api_v2, auto_process, errors, jobs, main, ortho_pipeline
from agent.jobs import JobStatus, create_job, create_job_id, read_job_status, write_job_status

MARKER = "RAW-MARKER /Users/someone/secret.stl"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    return TestClient(main.app, raise_server_exceptions=False)


@pytest.fixture
def agent_log():
    """What the agent log received (its logger does not propagate to caplog)."""
    lines = []

    class Keep(logging.Handler):
        def emit(self, record):
            lines.append(logging.Formatter("%(message)s").format(record))

    handler = Keep()
    logger = logging.getLogger("agent")
    logger.addHandler(handler)
    yield lambda: "\n".join(lines)
    logger.removeHandler(handler)


def boom(*_args, **_kwargs):
    raise RuntimeError(MARKER)


async def async_boom(*_args, **_kwargs):
    raise RuntimeError(MARKER)


def new_job():
    job_id = create_job_id()
    create_job(job_id)
    return job_id


def on_disk(job_id):
    return json.loads(jobs.get_job_status_file(job_id).read_text())


# --- errors that belong to no job -------------------------------------------

def test_unhandled_exception(client, agent_log, monkeypatch):
    monkeypatch.setattr(main, "job_exists", boom)
    response = client.get("/api/jobs/0123456789ab")
    body = response.json()
    assert response.status_code == 500 and body["code"] == "INTERNAL_ERROR"
    assert MARKER not in response.text
    assert MARKER in agent_log() and body["data"]["traceId"] in agent_log()
    assert "/api/jobs/0123456789ab" in agent_log()


def test_exception_caught_by_an_endpoint(client, agent_log, monkeypatch):
    monkeypatch.setattr(api_v2, "create_job_id", boom)
    response = client.post("/api/v2/slices", json={"config": {}})
    body = response.json()
    assert response.status_code == 500 and body["code"] == "INTERNAL_ERROR"
    assert MARKER not in response.text
    assert MARKER in agent_log() and body["data"]["traceId"] in agent_log()


def test_known_geometry_failure(agent_log):
    def step():
        raise errors.ProcessingError("BASE_GENERATION_FAILED", MARKER)

    with pytest.raises(errors.APIError) as caught:
        asyncio.run(api_v2._run_step(step))
    assert caught.value.code == "BASE_GENERATION_FAILED"
    assert MARKER.encode() not in caught.value.to_response().body
    assert caught.value.log_detail == MARKER


def test_v1_upload_that_cannot_be_saved(client, agent_log, monkeypatch):
    monkeypatch.setattr(main, "open", boom, raising=False)
    response = client.post("/api/jobs", files={"file": ("a.stl", b"x")})
    assert response.status_code == 500
    assert MARKER not in response.text
    assert MARKER in agent_log()


def test_prz_that_cannot_be_read(client, agent_log, monkeypatch):
    def bad(_data):
        raise ValueError(MARKER)

    monkeypatch.setattr("agent.prz_decoder.parse_prz", bad)
    response = client.post("/api/v2/prz/parse", files={"file": ("a.prz", b"x")})
    assert response.status_code == 400
    assert MARKER not in response.text
    assert MARKER in agent_log()


@pytest.mark.parametrize("code", sorted(errors.factory_registry()))
def test_every_code_has_text_of_its_own(code):
    err = errors.error_for(code, log_detail=MARKER)
    assert err.code == code and err.message
    assert "test-value" not in err.message
    assert MARKER.encode() not in err.to_response().body


# --- failed jobs --------------------------------------------------------------

@pytest.mark.parametrize("code", [None, "SUPPORT_GENERATION_FAILED", "PAD_CONFIG_INVALID"])
def test_failed_job(client, code):
    job_id = new_job()
    write_job_status(job_id, JobStatus.FAILED, error_code=code, error_detail=MARKER)

    first = client.get(f"/api/v2/slices/{job_id}")
    second = client.get(f"/api/v2/slices/{job_id}")
    result = client.get(f"/api/v2/slices/{job_id}/gcode")
    v1 = client.get(f"/api/jobs/{job_id}")
    ortho = client.get(f"/api/jobs/{job_id}/ortho_result.stl")

    assert first.json()["code"] == (code or "JOB_FAILED")
    assert result.json()["code"] == ortho.json()["code"] == "JOB_FAILED"
    for response in (first, second, result, v1, ortho):
        assert MARKER not in response.text
    kept = on_disk(job_id)
    assert kept["error_detail"] == MARKER
    for response in (first, second, result, ortho):
        assert response.json()["data"]["traceId"] == kept["trace_id"]


@pytest.mark.parametrize("runner, step", [
    (jobs.run_support_generation, "generate_supports"),
    (jobs.run_support_points_export, "export_support_points"),
    (jobs.run_hollow_generation, "generate_hollow"),
])
def test_exception_in_a_job(client, monkeypatch, runner, step):
    monkeypatch.setattr(f"agent.sla_operations.{step}", async_boom)
    job_id = new_job()
    asyncio.run(runner.__wrapped__(job_id))
    response = client.get(f"/api/v2/slices/{job_id}")
    assert response.json()["code"] == "JOB_FAILED"
    assert MARKER not in response.text
    assert MARKER in on_disk(job_id)["error_detail"]


def test_ortho_process_that_died(client, monkeypatch):
    monkeypatch.setattr(ortho_pipeline, "run_in_process", async_boom)
    job_id = new_job()
    asyncio.run(ortho_pipeline.run_ortho_pipeline.__wrapped__(job_id))
    response = client.get(f"/api/v2/slices/{job_id}")
    assert MARKER not in response.text
    kept = on_disk(job_id)
    assert MARKER in kept["error_detail"]
    assert response.json()["data"]["traceId"] == kept["trace_id"]


def test_the_agents_own_reason_is_still_told(client):
    job_id = new_job()
    write_job_status(
        job_id, JobStatus.FAILED, error="Slicing timed out after 5 seconds", error_code="JOB_TIMEOUT"
    )
    assert client.get(f"/api/v2/slices/{job_id}").json()["message"] == "Slicing timed out after 5 seconds"


def test_cancelled_and_interrupted_jobs_keep_one_trace_id(client):
    cancelled, interrupted = new_job(), new_job()
    jobs.mark_job_cancelled(cancelled)
    assert jobs.interrupt_unfinished_jobs() == 1
    for job_id in (cancelled, interrupted):
        ids = {client.get(f"/api/v2/slices/{job_id}").json()["data"]["traceId"] for _ in range(2)}
        assert ids == {on_disk(job_id)["trace_id"]}


def test_job_failed_by_an_older_agent(client):
    job_id = new_job()
    old = {"status": "failed", "error": MARKER, "error_code": "INVALID_MODEL"}
    jobs.get_job_status_file(job_id).write_text(json.dumps(old))
    first = client.get(f"/api/v2/slices/{job_id}")
    second = client.get(f"/api/v2/slices/{job_id}")
    assert first.json()["code"] == "INVALID_MODEL"
    assert MARKER not in first.text + second.text
    assert first.json()["data"]["traceId"] == second.json()["data"]["traceId"]
    assert on_disk(job_id)["error_detail"] == MARKER


# --- one-click run --------------------------------------------------------------

def test_one_click_item(client, agent_log, monkeypatch):
    monkeypatch.setattr(auto_process, "_run_item", async_boom)
    job_id = new_job()
    item = auto_process._Item(id="a", key="k", orient=None)
    monkeypatch.setitem(
        auto_process._batches, job_id,
        auto_process._Batch(kind="support", config={}, ortho=None, items=[item]),
    )
    asyncio.run(auto_process._run_batch(job_id))
    response = client.get(f"/api/v2/slices/{job_id}")
    entry = response.json()["data"]["autoProcess"]["items"][0]
    assert entry["code"] == "JOB_FAILED" and entry["message"]
    assert MARKER not in response.text
    assert MARKER in agent_log()


# --- crossing from a compute process ----------------------------------------------

def test_error_survives_pickling():
    err = errors.internal_error(MARKER).with_context(reason="r")
    back = pickle.loads(pickle.dumps(err))
    assert (back.trace_id, back.log_detail, back.message, back.context) == (
        err.trace_id, MARKER, err.message, {"reason": "r"})


# --- documentation pages ------------------------------------------------------------

@pytest.mark.parametrize("value, status", [(None, 404), ("0", 404), ("1", 200)])
def test_documentation_pages(value, status):
    env = {k: v for k, v in os.environ.items() if k != "AGENT_ENABLE_API_DOCS"}
    if value is not None:
        env["AGENT_ENABLE_API_DOCS"] = value
    code = (
        "from fastapi.testclient import TestClient; from agent.main import app; c = TestClient(app);"
        "print('CODES', *[c.get(p).status_code for p in ('/docs', '/redoc', '/openapi.json')])"
    )
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert f"CODES {status} {status} {status}" in out.stdout
