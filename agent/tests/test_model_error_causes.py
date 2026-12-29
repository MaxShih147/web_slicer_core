"""clarify-model-error-causes: the parts of the error causes that
data/model_error_cases.json does not reach."""
import asyncio

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from agent import jobs, sla_operations
from agent.api_v2 import _stl_problem, _stl_problem_reason
from agent.auto_orient_surg_guide import compute_auto_orientation_surg_guide_detail
from agent.errors import ProcessingError, invalid_model
from agent.main import app
from agent.models import BooleanOperation, SLAConfig

client = TestClient(app, raise_server_exceptions=False, base_url="https://localhost:5179")


def _binary(count: int, facets: int, header: bytes = b"") -> bytes:
    return header.ljust(80, b"\0") + count.to_bytes(4, "little") + b"\xff" * (50 * facets)


@pytest.mark.parametrize("content, reason", [
    (b"", "EMPTY"),
    (_binary(0, 0), "EMPTY"),
    (b"solid empty\nendsolid empty\n", "EMPTY"),
    (b"hello world", "BAD_HEADER"),
    (b"plain text, not a model. " * 20, "BAD_HEADER"),
    (_binary(100, 40), "TRUNCATED"),
    # Longer than its header says: refused, but none of the three reasons.
    (_binary(1, 3), None),
    ("not bytes", None),
])
def test_reason_a_file_is_refused(content, reason):
    assert _stl_problem(content) is not None
    assert _stl_problem_reason(content) == reason


def test_context_leaves_out_what_is_unknown():
    error = invalid_model("x").with_context(reason=None, fields=[], values={})
    assert error.context == {}


def test_a_request_body_names_the_wrong_field():
    response = client.post("/api/v2/slices/x/ortho-process", json={"hollowing_min_thickness": "thick"})
    body = response.json()
    assert (response.status_code, body["code"]) == (400, "VALIDATION_ERROR")
    assert body["data"]["fields"] == ["hollowing_min_thickness"]


def test_a_drill_axis_that_needs_no_rotation_is_not_an_outcome(monkeypatch):
    monkeypatch.setattr(
        "agent.auto_orient_surg_guide.compute_auto_orientation_surg_guide_detail",
        lambda *args: {"found": True, "rotation_rad": [0.0, 0.0, 0.0]},
    )
    model = trimesh.creation.box((10, 10, 10)).export(file_type="stl")
    response = client.post("/api/v2/auto-orient", files={"file": ("m.stl", model)}, data={"mode": "2"})
    assert response.json()["data"] == {"rotation_rad": [0.0, 0.0, 0.0]}


def test_a_plain_box_has_no_drill_axis():
    box = trimesh.creation.box((10, 10, 10))
    detail = compute_auto_orientation_surg_guide_detail(box.vertices, box.faces)
    assert detail["found"] is False


def test_an_empty_result_inside_the_pipeline_keeps_its_code():
    small, big = trimesh.creation.box((2, 2, 2)), trimesh.creation.box((9, 9, 9))
    with pytest.raises(ProcessingError) as caught:
        sla_operations.boolean_meshes(small, big, BooleanOperation.DIFFERENCE)
    assert caught.value.code == "BOOLEAN_EMPTY_RESULT"


@pytest.mark.parametrize("closed, thickness, error, code", [
    (True, 3, "error: interior mesh is empty.", "HOLLOW_MODEL_TOO_THIN"),
    (False, 3, "error: interior mesh is empty.", "HOLLOW_INVALID_MESH"),
    (True, 3, "error: out of memory", "HOLLOW_GENERATION_FAILED"),
    (True, 0, "error: interior mesh is empty.", "HOLLOW_GENERATION_FAILED"),
])
def test_generate_hollow_job_says_why_it_failed(monkeypatch, tmp_path, closed, thickness, error, code):
    async def fails(job_dir, config, input_file=None):
        return sla_operations.OperationResult(
            success=False, operation=sla_operations.OperationType.GENERATE_HOLLOW,
            job_id=job_dir.name, error=error,
        )

    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    monkeypatch.setattr(sla_operations, "generate_hollow", fails)
    job = jobs.create_job_id()
    model = trimesh.creation.box((10, 10, 10))
    if not closed:
        model.update_faces(np.arange(len(model.faces)) > 1)
    model.export(jobs.create_job(job) / "input" / "model.stl")

    asyncio.run(jobs.run_hollow_generation(
        job, SLAConfig(hollowing_enable=True, hollowing_min_thickness=thickness)
    ))
    assert jobs.read_job_status(job)["error_code"] == code


def test_a_status_file_from_before_the_outcome_field(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    job = jobs.create_job_id()
    jobs.create_job(job)
    jobs.write_job_status(job, jobs.JobStatus.COMPLETED)
    assert "orthoOutcome" not in client.get(f"/api/v2/slices/{job}").json()["data"]
