"""The ortho pipeline keeps its model as the two tables once it has cleaned it,
and hands its result out the same way (openspec: ortho-indexed-result).

The cleaned model used to be written as an STL and read straight back, which
welds every corner again (6 s on a 5M scan); the result went out as an STL
that the page welded once more.
"""

import json

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

import agent.ortho_pipeline as ortho_pipeline
from agent.main import app
from agent.sla_operations import load_trimesh
from agent.stl_io import INDEXED_SUFFIX, backend_copy, is_indexed_mesh, parse_indexed_mesh


def _same_mesh(a, b):
    assert np.array_equal(a.vertices, b.vertices)
    assert np.array_equal(a.faces, b.faces)


def test_cleaning_keeps_the_tables_and_they_read_as_the_stl_does(tmp_path):
    source = tmp_path / "model.stl"
    trimesh.creation.icosphere(subdivisions=4, radius=12.0).export(str(source))
    cleaned = tmp_path / "model_clean.stl"

    ortho_pipeline.clean_input_for_manifold(source, cleaned)

    tables = backend_copy(cleaned)
    assert tables.suffix == INDEXED_SUFFIX
    _same_mesh(load_trimesh(tables), load_trimesh(cleaned))


@pytest.fixture
def job(tmp_path, monkeypatch):
    for mod in ("agent.jobs", "agent.api_v2", "agent.config"):
        monkeypatch.setattr(f"{mod}.JOBS_DIR", tmp_path, raising=False)
    job_dir = tmp_path / "abcd1234"
    (job_dir / "input").mkdir(parents=True)
    (job_dir / "output").mkdir()
    return job_dir


def test_a_model_left_unhollowed_goes_out_as_its_tables(job):
    source = job / "input" / "model.stl"
    trimesh.creation.box(extents=(10, 8, 6)).export(str(source))
    cleaned = job / "input" / "model_clean.stl"
    ortho_pipeline.clean_input_for_manifold(source, cleaned)

    ortho_pipeline._complete_as_no_hollow(job.name, job, cleaned, job / "output", {}, 10)

    result = job / "output" / f"ortho_result{INDEXED_SUFFIX}"
    _same_mesh(load_trimesh(result), load_trimesh(cleaned))
    assert json.loads((job / "status.json").read_text())["has_ortho_result"] is True


def test_a_computed_result_is_written_as_tables(job):
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=9.0)

    path = ortho_pipeline._write_ortho_result(job / "output", mesh)

    assert path.name == f"ortho_result{INDEXED_SUFFIX}"
    vertices, faces = parse_indexed_mesh(path.read_bytes())
    assert np.array_equal(vertices, np.asarray(mesh.vertices, np.float32))
    assert np.array_equal(faces, mesh.faces)


@pytest.fixture
def client(job):
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def test_health_says_the_result_comes_as_tables(client):
    assert "ortho_result_indexed_v1" in client.get("/api/health").json()["capabilities"]


def test_the_result_is_served_as_tables_and_as_an_stl_for_an_older_page(client, job):
    mesh = trimesh.creation.icosphere(subdivisions=3, radius=9.0)
    ortho_pipeline._write_ortho_result(job / "output", mesh)
    (job / "status.json").write_text(json.dumps({"status": "completed", "has_ortho_result": True}))

    tables = client.get(f"/api/jobs/{job.name}/ortho_result.imesh")
    assert tables.status_code == 200 and is_indexed_mesh(tables.content)

    stl = client.get(f"/api/jobs/{job.name}/ortho_result.stl")
    assert stl.status_code == 200
    assert len(stl.content) == 84 + 50 * len(mesh.faces)
    served = job / "served.stl"
    served.write_bytes(stl.content)
    _same_mesh(load_trimesh(served), load_trimesh(job / "output" / f"ortho_result{INDEXED_SUFFIX}"))


def test_a_result_kept_as_an_stl_is_still_served(client, job):
    """A job finished by the version before this one."""
    trimesh.creation.box(extents=(4, 4, 4)).export(str(job / "output" / "ortho_result.stl"))
    (job / "status.json").write_text(json.dumps({"status": "completed", "has_ortho_result": True}))

    assert client.get(f"/api/jobs/{job.name}/ortho_result.stl").status_code == 200
    assert client.get(f"/api/jobs/{job.name}/ortho_result.imesh").status_code == 404
