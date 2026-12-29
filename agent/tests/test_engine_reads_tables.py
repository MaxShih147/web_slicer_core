"""An engine that reads the two tables gets them as they are (openspec:
engine-reads-indexed-mesh).

The promise under test: with such engines the STL is never written, the
engine is given the tables, and the tables hold the triangles the STL held, in
the same order. With any other engine nothing changes.
"""
import asyncio
import hashlib
import io
import stat
import struct
from pathlib import Path

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from agent import api_v2, config, jobs, model_store, ortho_pipeline, sla_operations, stl_io
from agent.main import app
from agent.models import SLAConfig
from agent.tests.test_model_store import IDENTITY, MIRRORED, MOVED, _indexed, _sphere, _three_apply


def _engine(tmp_path, name, help_text):
    path = tmp_path / name
    path.write_text(f"#!/bin/sh\ncat <<'EOF'\n{help_text}\nEOF\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def engines(tmp_path, monkeypatch):
    """Point the three engine settings at fakes; returns (reads tables, does not)."""
    monkeypatch.delenv(config.ENGINE_READS_TABLES_ENV, raising=False)
    config._reads_tables.cache_clear()
    yes = _engine(tmp_path, "new-engine", "INPUT is an STL or an indexed mesh (.imesh)")
    no = _engine(tmp_path, "old-engine", "INPUT.stl")

    def use(slicer, hollow, sla):
        monkeypatch.setattr(config, "SLICER_ENGINE_CLI", slicer)
        monkeypatch.setattr(config, "HOLLOW_ENGINE_CLI", hollow)
        monkeypatch.setattr(config, "SLA_ENGINE_CLI", sla)

    yield use, yes, no
    config._reads_tables.cache_clear()


@pytest.mark.skipif(not hasattr(stat, "S_IXUSR") or __import__("sys").platform == "win32", reason="shell fakes")
class TestWhichEnginesReadTables:
    def test_every_engine_must_read_them(self, engines):
        use, yes, no = engines
        use(yes, yes, yes)
        assert config.engines_read_tables() is True
        use(no, yes, yes)
        assert config.engines_read_tables() is False
        use(yes, yes, no)
        assert config.engines_read_tables() is False

    def test_an_engine_that_cannot_be_asked_does_not(self, engines, tmp_path):
        use, yes, _ = engines
        use(yes, yes, tmp_path / "not-there")
        assert config.engines_read_tables() is False

    def test_the_setting_wins_over_asking(self, engines, monkeypatch):
        use, yes, no = engines
        use(yes, yes, yes)
        monkeypatch.setenv(config.ENGINE_READS_TABLES_ENV, "0")
        assert config.engines_read_tables() is False
        use(no, no, no)
        monkeypatch.setenv(config.ENGINE_READS_TABLES_ENV, "1")
        assert config.engines_read_tables() is True


def test_the_engine_is_given_the_stl_when_there_is_one_else_the_tables(tmp_path):
    stl = tmp_path / "model.stl"
    assert stl_io.engine_copy(stl) == tmp_path / "model.imesh"
    stl.write_bytes(b"x")
    assert stl_io.engine_copy(stl) == stl


# ---------------------------------------------------------------------------
# Landing a stored model
# ---------------------------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(model_store, "STORE_DIR", tmp_path / ".model_store")
    monkeypatch.setattr(api_v2, "JOBS_DIR", tmp_path)
    monkeypatch.setattr("agent.jobs.JOBS_DIR", tmp_path)
    monkeypatch.setenv("AGENT_COMPUTE_INLINE", "1")
    api_v2._pending_jobs.clear()
    yield TestClient(app)
    api_v2._pending_jobs.clear()


def _land(client, tmp_path, models):
    job_id = client.post("/api/v2/slices", json={}).json()["data"]["jobId"]
    assert client.post(f"/api/v2/slices/{job_id}/stored-models", json={"models": models}).status_code == 200
    model = api_v2._pending_jobs[job_id]["models"][0]
    out = tmp_path / f"job-{job_id}" / "model.stl"
    out.parent.mkdir()
    asyncio.run(api_v2._land_model(model, out))
    return out, model


def _put(client, data):
    key = hashlib.sha256(data).hexdigest()
    assert client.put(f"/api/v2/models/{key}", files={"file": ("model.imesh", io.BytesIO(data))}).status_code == 200
    return key


def test_one_model_lands_as_its_tables_alone(client, tmp_path, monkeypatch):
    monkeypatch.setenv(config.ENGINE_READS_TABLES_ENV, "1")
    vertices, faces = _sphere()
    key = _put(client, _indexed(vertices, faces))
    out, model = _land(client, tmp_path, [{"key": key, "matrix": MOVED}])
    assert not out.exists()
    assert out.with_suffix(".imesh").read_bytes() == _indexed(_three_apply(vertices, MOVED), faces)
    assert model["landed"].path == out.with_suffix(".imesh")


def test_a_plate_lands_as_one_pair_of_tables_holding_the_stl_s_triangles_in_order(client, tmp_path, monkeypatch):
    vertices, faces = _sphere()
    key = _put(client, _indexed(vertices, faces))
    models = [{"key": key, "matrix": MOVED}, {"key": key, "matrix": MIRRORED}, {"key": key, "matrix": IDENTITY}]
    stl, _ = _land(client, tmp_path, models)
    monkeypatch.setenv(config.ENGINE_READS_TABLES_ENV, "1")
    out, _ = _land(client, tmp_path, models)
    assert not out.exists()
    placed, placed_faces = stl_io.parse_indexed_mesh(out.with_suffix(".imesh").read_bytes())
    assert len(placed) == 3 * len(vertices)
    assert np.array_equal(placed[placed_faces], stl_io.read_binary_stl_triangles(stl))


def test_a_landed_model_is_copied_under_its_own_kind(client, tmp_path, monkeypatch):
    """A second landing of the same model elsewhere must not put tables in a file named .stl."""
    monkeypatch.setenv(config.ENGINE_READS_TABLES_ENV, "1")
    vertices, faces = _sphere()
    key = _put(client, _indexed(vertices, faces))
    out, model = _land(client, tmp_path, [{"key": key, "matrix": IDENTITY}])
    other = tmp_path / "elsewhere" / "model.stl"
    other.parent.mkdir()
    asyncio.run(api_v2._land_model(model, other))
    assert not other.exists()
    assert other.with_suffix(".imesh").read_bytes() == out.with_suffix(".imesh").read_bytes()


def test_engines_that_read_only_stl_get_what_they_always_got(client, tmp_path, monkeypatch):
    monkeypatch.setenv(config.ENGINE_READS_TABLES_ENV, "0")
    vertices, faces = _sphere()
    key = _put(client, _indexed(vertices, faces))
    out, model = _land(client, tmp_path, [{"key": key, "matrix": MOVED}])
    assert out.exists() and out.with_suffix(".imesh").exists()
    assert model["landed"].path == out
    plate, _ = _land(client, tmp_path, [{"key": key, "matrix": MOVED}, {"key": key, "matrix": IDENTITY}])
    assert plate.exists() and not plate.with_suffix(".imesh").exists()


# ---------------------------------------------------------------------------
# The command line
# ---------------------------------------------------------------------------

@pytest.fixture
def tables_job(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    folder = tmp_path / "tablesjob"
    (folder / "input").mkdir(parents=True)
    (folder / "output").mkdir()
    vertices, faces = _sphere()
    (folder / "input" / "model.imesh").write_bytes(_indexed(vertices, faces))
    seen = []

    async def fake_cli(cmd, *args, **kwargs):
        seen.append(list(cmd))
        return 1, b"", b""

    monkeypatch.setattr(sla_operations, "run_engine_cli", fake_cli)
    monkeypatch.setattr(jobs, "run_engine_cli", fake_cli, raising=False)
    return folder, seen


def test_support_generation_names_the_tables(tables_job):
    folder, seen = tables_job
    asyncio.run(sla_operations.generate_supports(folder, SLAConfig()))
    assert seen[-1][-1] == str(folder / "input" / "model.imesh")


def test_support_point_export_names_the_tables(tables_job):
    folder, seen = tables_job
    asyncio.run(sla_operations.export_support_points(folder, SLAConfig()))
    assert str(folder / "input" / "model.imesh") in seen[-1]


def test_hollowing_names_the_tables(tables_job):
    folder, seen = tables_job
    asyncio.run(sla_operations.generate_hollow(folder, SLAConfig()))
    assert str(folder / "input" / "model.imesh") in seen[-1]


def test_slicing_names_the_tables(tables_job):
    folder, seen = tables_job
    asyncio.run(jobs.run_slicing(folder.name, SLAConfig()))
    assert seen[-1][-1] == str(folder / "input" / "model.imesh")


def test_an_stl_that_is_there_is_still_what_the_engine_gets(tables_job):
    folder, seen = tables_job
    (folder / "input" / "model.stl").write_bytes(b"solid x\nendsolid x\n")
    asyncio.run(sla_operations.generate_supports(folder, SLAConfig()))
    assert seen[-1][-1] == str(folder / "input" / "model.stl")


# ---------------------------------------------------------------------------
# The dental-model run: its cleaned model
# ---------------------------------------------------------------------------

def _cube_stl(path):
    trimesh.creation.box(extents=(10, 10, 10)).export(str(path))


def test_the_cleaned_model_is_written_as_tables_alone(tmp_path, monkeypatch):
    monkeypatch.setenv(config.ENGINE_READS_TABLES_ENV, "1")
    _cube_stl(tmp_path / "model.stl")
    ortho_pipeline.clean_input_for_manifold(tmp_path / "model.stl", tmp_path / "clean.stl")
    assert not (tmp_path / "clean.stl").exists()
    vertices, faces = stl_io.parse_indexed_mesh((tmp_path / "clean.imesh").read_bytes())
    assert len(faces) == 12 and len(vertices) == 8


def test_the_cleaned_model_keeps_its_stl_for_an_engine_that_needs_one(tmp_path, monkeypatch):
    monkeypatch.setenv(config.ENGINE_READS_TABLES_ENV, "0")
    _cube_stl(tmp_path / "model.stl")
    ortho_pipeline.clean_input_for_manifold(tmp_path / "model.stl", tmp_path / "clean.stl")
    assert (tmp_path / "clean.stl").exists() and (tmp_path / "clean.imesh").exists()
