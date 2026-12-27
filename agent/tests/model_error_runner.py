"""Runs one case of data/model_error_cases.json through the agent's HTTP API.

Used by test_model_error_cases.py and by agent/tools/model_error_report.py, so
the report shows what the tests saw. ``case["do"]`` names a flow below and its
arguments; ``case["do"]["stub"]``, when present, names the step that is replaced.
"""
import contextlib
import json
import re
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from agent import config, jobs, ortho_pipeline, sla_operations
from agent.main import app

from .model_error_shapes import shape

DATA_DIR = Path(__file__).with_name("data")
CASES_FILE = DATA_DIR / "model_error_cases.json"
API = "/api/v2"
# Differ on every run, or repeat what the case already says.
_VOLATILE = ("traceId", "jobId", "retryable", "resultPath", "currentConfig")
# Of a success, only what tells the user something about the outcome.
_OUTCOME_KEYS = ("status", "supportOutcome", "orthoOutcome", "orientOutcome", "rotation_rad", "loops")


def load_cases() -> list:
    return json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]


def engine_name():
    """"prusa" | "kuroshio", or None when there is no engine to run."""
    path = Path(config.SLICER_ENGINE_CLI)
    if not path.is_file():
        return None
    return "kuroshio" if "kuroshio" in path.name.lower() else "prusa"


def pinned(case: dict, key: str, engine) -> dict:
    """``current`` / ``expected`` of a case: one result, or one per engine."""
    result = case[key]
    return result if "http" in result else result[engine]


def runs_on(case: dict, engine) -> bool:
    return not case["engines"] or engine in case["engines"]


def run_case(case: dict, jobs_dir: Path) -> dict:
    do = dict(case["do"])
    flow = _FLOWS[do.pop("flow")]
    with mock.patch.object(jobs, "JOBS_DIR", Path(jobs_dir)), _stub(do.pop("stub", None)):
        client = TestClient(app, raise_server_exceptions=False, base_url="https://localhost:5179")
        return _result(flow(client, **do))


# ─── results ──────────────────────────────────────────────────────────────────

def _result(response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {"http": response.status_code, "success": True, "code": None, "message": "", "data": {"file": True}}
    data = {k: v for k, v in (body.get("data") or {}).items() if k not in _VOLATILE and v is not None}
    if body.get("success"):
        data = {k: v for k, v in data.items() if k in _OUTCOME_KEYS}
        if data.get("loops"):
            data["loops"] = len(data["loops"])
    return {
        "http": response.status_code,
        "success": body.get("success"),
        "code": body.get("code"),
        "message": _stable(body.get("message") or ""),
        "data": data,
    }


def _stable(message: str) -> str:
    """Replace what changes on every run: file paths, ids and log timestamps."""
    message = re.sub(r"[A-Za-z]:[\\/][^\s:'\"|]+", "<path>", message)
    message = re.sub(r"\[\d{4}-\d\d-\d\d [\d:.]+\] \[0x[0-9a-f]+\]", "<time>", message)
    message = re.sub(r"Job '?[0-9a-f-]{8,}'?", "Job <id>", message)
    return message.replace("\r\n", "\n")


# ─── replaced steps ───────────────────────────────────────────────────────────

def _engine_prints(stdout="", raises=None):
    async def run_engine_cli(cmd, *args, **kwargs):
        if raises:
            raise raises
        return 1, stdout.encode(), b""

    return mock.patch.object(sla_operations, "run_engine_cli", run_engine_cli)


def _stub(name):
    if name is None:
        return contextlib.nullcontext()
    if name.startswith("engine:"):
        return _engine_prints(f'PHZ_ERROR {{"code":"{name[7:]}"}}\n')
    return {
        "engine_timeout": lambda: _engine_prints(raises=sla_operations.EngineTimeoutError(600)),
        "no_hex_cells": lambda: mock.patch.object(ortho_pipeline, "generate_hex_grid", return_value=None),
        "boolean_fails": lambda: mock.patch.object(
            sla_operations, "boolean_operation", return_value=(False, "Boolean operation failed", None)
        ),
        "boundary_crashes": lambda: mock.patch(
            "agent.boundary_detection.generate_base", side_effect=RuntimeError("unexpected")
        ),
    }[name]()


# ─── flows ────────────────────────────────────────────────────────────────────

def _file(data, name="model.stl"):
    return {"file": (name, data)}


def _job(client, model, run, config=None, points=None, body=None):
    """Upload, configure and run a job. Returns the first refusal, or the final status."""
    job = client.post(f"{API}/slices", json={}).json()["data"]["jobId"]
    url = f"{API}/slices/{job}"
    steps = []
    if model:
        steps.append(lambda: client.post(f"{url}/upload", files=_file(shape(model))))
    if config is not None:
        steps.append(lambda: client.put(f"{url}/config", json={"config": config, "isAppend": True}))
    if points is not None:
        steps.append(lambda: client.post(f"{url}/support-points", json=_points(client, points)))
    steps.append(lambda: client.post(f"{url}/{run}", **({} if body is None else {"json": body})))
    for step in steps:
        response = step()
        if response.status_code >= 400:
            return response
    # TestClient runs background tasks before it returns, so the job has ended.
    return client.get(url)


def _points(client, spec):
    """A support point file as the engine exports it for ``model``, then changed."""
    job = client.post(f"{API}/slices", json={}).json()["data"]["jobId"]
    url = f"{API}/slices/{job}"
    client.post(f"{url}/upload", files=_file(shape(spec["of"])))
    client.post(f"{url}/export-support-points")
    points = client.get(f"{url}/support-points").json()
    if spec.get("empty"):
        points["points"] = []
    if "base_radius_mm" in spec:
        points["points"][0]["base_radius_mm"] = spec["base_radius_mm"]
    return points


def _run_twice(client, model):
    job = client.post(f"{API}/slices", json={}).json()["data"]["jobId"]
    client.post(f"{API}/slices/{job}/upload", files=_file(shape(model)))
    client.post(f"{API}/slices/{job}/execute")
    return client.post(f"{API}/slices/{job}/execute")


def _interrupted(client):
    job = jobs.create_job_id()
    jobs.create_job(job)
    jobs.write_job_status(job, jobs.JobStatus.PROCESSING)
    jobs.interrupt_unfinished_jobs()
    return client.get(f"{API}/slices/{job}")


def _boolean(client, a, b, operation):
    return client.post(
        f"{API}/boolean",
        files={"mesh_a": ("a.stl", shape(a)), "mesh_b": ("b.stl", shape(b))},
        data={"operation": operation},
    )


_FLOWS = {
    "support": lambda c, model, **kw: _job(c, model, "generate-supports", **kw),
    "points": lambda c, model, **kw: _job(c, model, "export-support-points", **kw),
    "slice": lambda c, model, **kw: _job(c, model, "execute", **kw),
    "ortho": lambda c, model, body=None: _job(c, model, "ortho-process", body=body or {}),
    "detect_boundary": lambda c, model: c.post(f"{API}/detect-boundary", files=_file(shape(model))),
    "smooth_boundary": lambda c, loops: c.post(f"{API}/smooth-boundary", json={"loops": loops}),
    "generate_base": lambda c, model, **form: c.post(
        f"{API}/generate-base", files=_file(shape(model)), data=form
    ),
    "apply_boundary_and_base": lambda c, model, **params: c.post(
        f"{API}/apply-boundary-and-base", files=_file(shape(model)), data={"data": json.dumps(params)}
    ),
    "auto_orient": lambda c, model: c.post(
        f"{API}/auto-orient", files=_file(shape(model)), data={"mode": "2"}
    ),
    "confirm_type": lambda c, model, target_type: c.post(
        f"{API}/confirm-model-type", files=_file(shape(model)), data={"target_type": target_type}
    ),
    "boolean": _boolean,
    "job_status": lambda c, job: c.get(f"{API}/slices/{job}"),
    "run_twice": _run_twice,
    "interrupted_job": _interrupted,
    "foreign_origin": lambda c: c.post(
        f"{API}/slices", json={}, headers={"origin": "https://example.invalid"}
    ),
}
