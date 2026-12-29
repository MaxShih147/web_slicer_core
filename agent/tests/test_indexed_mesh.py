"""Indexed mesh uploads (indexed-mesh-upload): a vertex table and a triangle
index table in one file, instead of a triangle-soup STL.

The promise under test: the same model sent either way gives the backend the
very same arrays, so no computation downstream can tell which one was sent.
"""
import io
import json
import struct

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from agent import api_v2, boundary_detection, stl_io
from agent.main import app
from agent.sla_operations import load_trimesh


def _indexed(vertices, faces) -> bytes:
    v = np.asarray(vertices, dtype="<f4")
    f = np.asarray(faces, dtype="<u4")
    return b"DSIMESH1" + struct.pack("<II", len(v), len(f)) + v.tobytes() + f.tobytes()


def _stl(vertices, faces) -> bytes:
    """What the page sends today for the same model: every corner written out."""
    v = np.asarray(vertices, dtype=np.float32)
    rec = np.zeros(len(faces), dtype=stl_io._FACE_DTYPE)
    rec["corners"] = v[np.asarray(faces)]
    return b"\0" * 80 + struct.pack("<I", len(faces)) + rec.tobytes()


def _sphere():
    m = trimesh.creation.icosphere(subdivisions=4, radius=12.0)
    return np.asarray(m.vertices, np.float32), np.asarray(m.faces)


def _shuffled():
    # The page's BVH reorders triangles, so vertices are not in first-use order.
    v, f = _sphere()
    return v, f[np.random.default_rng(3).permutation(len(f))]


def _unwelded_with_spare_and_signed_zero():
    v, f = _sphere()
    v = np.vstack([v, [[99, 99, 99]], v[:1], v[:40] * 0 + [0.0, 5, 5], v[:1] * 0 + [-0.0, 5, 5]])
    n = len(_sphere()[0])
    f = np.vstack([f, [[n + 1, 1, 2]], [[n + 2, 3, 4]], [[len(v) - 1, 5, 6]]])
    return v.astype(np.float32), f


def _with_nan():
    v, f = _sphere()
    v = v.copy()
    v[7] = np.nan
    return v, f


@pytest.mark.parametrize("make", [_sphere, _shuffled, _unwelded_with_spare_and_signed_zero, _with_nan])
def test_both_formats_read_to_the_same_arrays(tmp_path, make):
    v, f = make()
    (tmp_path / "a.stl").write_bytes(_stl(v, f))
    (tmp_path / "b.imesh").write_bytes(_indexed(v, f))
    want, got = load_trimesh(tmp_path / "a.stl"), load_trimesh(tmp_path / "b.imesh")
    np.testing.assert_array_equal(got.vertices, want.vertices)
    np.testing.assert_array_equal(got.faces, want.faces)


def test_boundary_tools_read_to_the_same_arrays(tmp_path):
    v, f = _shuffled()
    f = f[v[f].mean(axis=1)[:, 2] > 0]  # an open cap: has a rim
    (tmp_path / "a.stl").write_bytes(_stl(v, f))
    (tmp_path / "b.imesh").write_bytes(_indexed(v, f))
    load = lambda p: boundary_detection.clean_mesh(boundary_detection.load_mesh(tmp_path / p))
    want, got = load("a.stl"), load("b.imesh")
    np.testing.assert_array_equal(got.vertices, want.vertices)
    np.testing.assert_array_equal(got.faces, want.faces)


@pytest.mark.parametrize("data", [
    b"DSIMESH1",
    _indexed(*_sphere())[:-1],
    _indexed(*_sphere()) + b"x",
    _indexed(np.zeros((3, 3)), np.zeros((0, 3))),
    _indexed(np.zeros((3, 3)), [[0, 1, 3]]),       # points past the vertex table
    b"DSIMESH1" + struct.pack("<II", 2**32 - 1, 2**32 - 1),
])
def test_a_broken_file_is_refused(tmp_path, data):
    path = tmp_path / "bad.imesh"
    path.write_bytes(data)
    with pytest.raises(ValueError):
        load_trimesh(path)


@pytest.fixture
def client(tmp_path, monkeypatch):
    for mod in ("agent.jobs", "agent.api_v2", "agent.config"):
        monkeypatch.setattr(f"{mod}.JOBS_DIR", tmp_path, raising=False)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        yield c


def _post(client, url, files, data=None):
    return client.post(url, files=files, data=data or {})


def test_health_says_the_format_is_understood(client):
    assert "indexed_mesh_v1" in client.get("/api/health").json()["capabilities"]


def test_boolean_answers_in_the_format_it_was_sent(client):
    v, f = _sphere()
    b = trimesh.creation.box(extents=[4, 4, 30]).export(file_type="stl")
    out = {}
    for name, blob in (("mesh_a.stl", _stl(v, f)), ("mesh_a.imesh", _indexed(v, f))):
        r = _post(client, "/api/v2/boolean",
                  {"mesh_a": (name, blob), "mesh_b": ("mesh_b.stl", b)}, {"operation": "union"})
        assert r.status_code == 200, r.text
        path = r.json()["data"]["resultPath"]
        assert path.endswith(".imesh") == name.endswith(".imesh")
        got = client.get(path)
        assert got.status_code == 200
        out[name] = got.content
    tris = np.frombuffer(out["mesh_a.stl"][84:], dtype=stl_io._FACE_DTYPE)["corners"]
    blob = out["mesh_a.imesh"]
    nv, nf = struct.unpack("<II", blob[8:16])
    verts = np.frombuffer(blob, "<f4", nv * 3, 16).reshape(-1, 3)
    faces = np.frombuffer(blob, "<u4", nf * 3, 16 + nv * 12).reshape(-1, 3)
    np.testing.assert_array_equal(verts[faces], tris)


def test_boolean_refuses_a_broken_indexed_mesh_as_an_invalid_model(client):
    b = trimesh.creation.box().export(file_type="stl")
    r = _post(client, "/api/v2/boolean",
              {"mesh_a": ("mesh_a.imesh", _indexed(np.zeros((3, 3)), [[0, 1, 9]])), "mesh_b": ("mesh_b.stl", b)},
              {"operation": "union"})
    assert r.status_code == 422 and r.json()["code"] == "INVALID_MODEL", r.text


def test_confirm_model_type_takes_both_and_agrees(client):
    v, f = _sphere()
    answers = []
    for name, blob in (("model.stl", _stl(v, f)), ("model.imesh", _indexed(v, f))):
        r = _post(client, "/api/v2/confirm-model-type", {"file": (name, blob)}, {"target_type": "intraoral_scan"})
        assert r.status_code == 200, r.text
        answers.append(r.json()["data"]["confirmed"])
    assert answers[0] == answers[1]


def test_a_job_upload_gives_the_engine_an_stl_and_keeps_the_tables(client, tmp_path):
    """The engine reads STL only; the backend's own reads take the tables."""
    v, f = _shuffled()
    job = client.post("/api/v2/slices", json={}).json()["data"]["jobId"]
    r = _post(client, f"/api/v2/slices/{job}/upload", {"file": ("model.imesh", _indexed(v, f))})
    assert r.status_code == 200, r.text
    target = tmp_path / "landed" / "model.stl"
    target.parent.mkdir()
    api_v2._save_model_to_job(api_v2._pending_jobs[job]["models"][0], target)
    tris = stl_io.read_binary_stl_triangles(target)
    np.testing.assert_array_equal(tris, v[f])
    assert target.with_suffix(".imesh").read_bytes() == _indexed(v, f)
