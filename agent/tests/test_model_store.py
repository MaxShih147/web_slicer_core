"""Model store (openspec: model-store): a model is uploaded once, under the
SHA-256 of its two tables; a job then names it and says where it stands.

The promise under test: a job given a key and a matrix gets the very file an
upload of the placed model would have given it.
"""
import asyncio
import hashlib
import io
import json
import os
import struct
import time

import numpy as np
import pytest
import trimesh
from fastapi.testclient import TestClient

from agent import api_v2, model_store, stl_io
from agent.main import app

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
# three.js Matrix4.compose of position (10, -4, 2.5), a turn about Z and X, scale (1, 1.5, 2).
MOVED = [
    0.8660254037844387, 0.5, 0, 0,
    -0.5303300858899106, 0.9185586535436918, 1.0606601717798212, 0,
    0.7071067811865475, -1.2247448713915890, 1.4142135623730951, 0,
    10, -4, 2.5, 1,
]
MIRRORED = [-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 3, 0, 0, 1]


def _indexed(vertices, faces) -> bytes:
    v = np.asarray(vertices, dtype="<f4")
    f = np.asarray(faces, dtype="<u4")
    return b"DSIMESH1" + struct.pack("<II", len(v), len(f)) + v.tobytes() + f.tobytes()


def _sphere():
    m = trimesh.creation.icosphere(subdivisions=3, radius=12.0)
    return np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.uint32)


def _three_apply(vertices, e):
    """Vector3.applyMatrix4, one vertex at a time, in Python floats (= JS numbers)."""
    out = np.empty_like(vertices)
    for i, (x, y, z) in enumerate(vertices.astype(np.float64).tolist()):
        w = 1 / (e[3] * x + e[7] * y + e[11] * z + e[15])
        out[i] = (
            (e[0] * x + e[4] * y + e[8] * z + e[12]) * w,
            (e[1] * x + e[5] * y + e[9] * z + e[13]) * w,
            (e[2] * x + e[6] * y + e[10] * z + e[14]) * w,
        )
    return out


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(model_store, "STORE_DIR", tmp_path / ".model_store")
    monkeypatch.setattr(api_v2, "JOBS_DIR", tmp_path)
    monkeypatch.setattr("agent.jobs.JOBS_DIR", tmp_path)
    monkeypatch.setenv("AGENT_COMPUTE_INLINE", "1")
    api_v2._pending_jobs.clear()
    yield
    api_v2._pending_jobs.clear()


@pytest.fixture
def client(store):
    return TestClient(app)


def _put(client, data: bytes):
    key = hashlib.sha256(data).hexdigest()
    r = client.put(f"/api/v2/models/{key}", files={"file": ("model.imesh", io.BytesIO(data))})
    return key, r


def test_a_model_is_kept_under_the_hash_of_its_file(client):
    data = _indexed(*_sphere())
    key, r = _put(client, data)
    assert r.status_code == 200 and r.json()["data"]["key"] == key
    assert model_store.path_of(key).read_bytes() == data
    r = client.post("/api/v2/models/missing", json={"keys": [key, "0" * 64]})
    assert r.json()["data"]["missing"] == ["0" * 64]


def test_content_that_does_not_match_its_key_is_refused(client):
    data = _indexed(*_sphere())
    r = client.put(f"/api/v2/models/{'1' * 64}", files={"file": ("model.imesh", io.BytesIO(data))})
    assert r.status_code == 422 and r.json()["code"] == "INVALID_MODEL"
    assert not model_store.has("1" * 64)
    assert list(model_store.STORE_DIR.iterdir()) == []


def test_a_file_that_is_not_the_two_tables_is_refused(client):
    key, r = _put(client, b"solid nope\nendsolid\n")
    assert r.status_code == 422
    assert not model_store.has(key)


@pytest.mark.parametrize("key", ["../evil", "A" * 64, "abc"])
def test_a_key_that_is_not_a_hash_is_refused(client, key):
    assert client.post("/api/v2/models/missing", json={"keys": [key]}).status_code == 400


@pytest.mark.parametrize("matrix", [IDENTITY, MOVED])
def test_placing_gives_the_numbers_three_js_gives(store, matrix):
    vertices, faces = _sphere()
    key = hashlib.sha256(_indexed(vertices, faces)).hexdigest()
    model_store.put_stream(key, [_indexed(vertices, faces)])
    placed, placed_faces = model_store._placed_tables(key, matrix)
    assert placed.dtype == np.float32
    assert placed.tobytes() == _three_apply(vertices, matrix).tobytes()
    assert np.array_equal(placed_faces, faces)


def test_a_mirroring_matrix_swaps_the_last_two_corners(store):
    vertices, faces = _sphere()
    data = _indexed(vertices, faces)
    key = hashlib.sha256(data).hexdigest()
    model_store.put_stream(key, [data])
    _, placed_faces = model_store._placed_tables(key, MIRRORED)
    assert np.array_equal(placed_faces, faces[:, [0, 2, 1]])


def test_a_job_given_a_key_gets_the_file_an_upload_would_have_given_it(client, tmp_path):
    vertices, faces = _sphere()
    key, _ = _put(client, _indexed(vertices, faces))

    def landed(attach):
        job_id = client.post("/api/v2/slices", json={}).json()["data"]["jobId"]
        attach(job_id)
        pending = api_v2._pending_jobs[job_id]
        import asyncio
        folder = tmp_path / f"landed-{job_id}"
        folder.mkdir()
        asyncio.run(api_v2._land_model(pending["models"][0], folder / "model.stl"))
        return (folder / "model.stl").read_bytes(), (folder / "model.imesh").read_bytes()

    uploaded = _indexed(_three_apply(vertices, MOVED), faces)
    by_upload = landed(lambda job: client.post(
        f"/api/v2/slices/{job}/upload", files={"file": ("model.imesh", io.BytesIO(uploaded))}))
    by_key = landed(lambda job: client.post(
        f"/api/v2/slices/{job}/stored-models", json={"models": [{"key": key, "matrix": MOVED}]}))
    # The tables are the same file; the STL holds the same corners. Its normals
    # are the page's exporter's (next test), not ones from the rounded corners.
    assert by_key[1] == by_upload[1]
    record = stl_io._FACE_DTYPE
    assert np.array_equal(np.frombuffer(by_key[0], record, offset=84)["corners"],
                          np.frombuffer(by_upload[0], record, offset=84)["corners"])


def test_the_stl_carries_the_normals_the_pages_exporter_writes(store, tmp_path):
    """three.js STLExporter: (C - B) x (A - B) of the placed vertices before rounding, unit length."""
    import math

    vertices, faces = _sphere()
    data = _indexed(vertices, faces)
    key = hashlib.sha256(data).hexdigest()
    model_store.put_stream(key, [data])
    model_store.write_placed([(key, MOVED)], tmp_path / "placed.stl")
    written = np.fromfile(tmp_path / "placed.stl", stl_io._FACE_DTYPE, offset=84)["normal"]

    e = MOVED
    placed = [tuple((e[r] * x + e[4 + r] * y + e[8 + r] * z + e[12 + r]) * (1 / (e[3] * x + e[7] * y + e[11] * z + e[15]))
                    for r in range(3)) for x, y, z in vertices.astype(np.float64).tolist()]
    expected = np.empty((len(faces), 3), np.float32)
    for i, (ia, ib, ic) in enumerate(faces.tolist()):
        a, b, c = placed[ia], placed[ib], placed[ic]
        cb = [c[k] - b[k] for k in range(3)]
        ab = [a[k] - b[k] for k in range(3)]
        n = [cb[1] * ab[2] - cb[2] * ab[1], cb[2] * ab[0] - cb[0] * ab[2], cb[0] * ab[1] - cb[1] * ab[0]]
        scale = 1 / (math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) or 1)
        expected[i] = [n[0] * scale, n[1] * scale, n[2] * scale]
    assert written.tobytes() == expected.tobytes()


def test_several_models_make_one_plate_in_the_order_given(client, tmp_path):
    vertices, faces = _sphere()
    key, _ = _put(client, _indexed(vertices, faces))
    job_id = client.post("/api/v2/slices", json={}).json()["data"]["jobId"]
    r = client.post(f"/api/v2/slices/{job_id}/stored-models", json={"models": [
        {"key": key, "matrix": MOVED}, {"key": key, "matrix": MIRRORED}]})
    assert r.status_code == 200
    import asyncio
    out = tmp_path / "plate.stl"
    asyncio.run(api_v2._land_model(api_v2._pending_jobs[job_id]["models"][0], out))
    triangles = stl_io.read_binary_stl_triangles(out)
    first = _three_apply(vertices, MOVED)[faces]
    second = _three_apply(vertices, MIRRORED)[faces[:, [0, 2, 1]]]
    assert np.array_equal(triangles, np.concatenate([first, second]))
    assert not out.with_suffix(".imesh").exists()


def test_a_key_the_store_does_not_hold_is_named(client):
    job_id = client.post("/api/v2/slices", json={}).json()["data"]["jobId"]
    r = client.post(f"/api/v2/slices/{job_id}/stored-models",
                    json={"models": [{"key": "2" * 64, "matrix": IDENTITY}]})
    assert r.status_code == 404 and r.json()["code"] == "MODEL_NOT_FOUND"
    assert "2" * 64 in r.json()["message"]


def test_a_matrix_the_page_multiplied_out_may_be_off_by_rounding(client, tmp_path):
    """The page sends world x inverse(world) for a one-click result. Its last
    number then comes out a hair off 1 about one time in three."""
    vertices, faces = _sphere()
    key, _ = _put(client, _indexed(vertices, faces))
    rounded = [1.0000000000000002, 0, 0, 0, 4.336808689942018e-19, 1, 0, 0,
               3.469446951953614e-18, 0, 1.0000000000000002, 1e-17,
               0.1405926590223529, 0.015145660332531887, 0.0000010474344538380365, 1.0000000000000002]
    job_id = client.post("/api/v2/slices", json={}).json()["data"]["jobId"]
    r = client.post(f"/api/v2/slices/{job_id}/stored-models", json={"models": [{"key": key, "matrix": rounded}]})
    assert r.status_code == 200, r.json()
    out = tmp_path / "placed.stl"
    asyncio.run(api_v2._land_model(api_v2._pending_jobs[job_id]["models"][0], out))
    assert np.array_equal(stl_io.read_binary_stl_triangles(out), _three_apply(vertices, rounded)[faces])


@pytest.mark.parametrize("matrix", [[1, 2, 3], IDENTITY[:15] + [2], IDENTITY[:15] + [1.0001],
                                    IDENTITY[:3] + [0.001] + IDENTITY[4:], IDENTITY[:12] + [float("nan"), 0, 0, 1]])
def test_a_matrix_that_cannot_place_a_model_is_refused(client, matrix):
    key, _ = _put(client, _indexed(*_sphere()))
    job_id = client.post("/api/v2/slices", json={}).json()["data"]["jobId"]
    body = json.dumps({"models": [{"key": key, "matrix": matrix}]}).replace("NaN", "1e999")
    r = client.post(f"/api/v2/slices/{job_id}/stored-models", content=body,
                    headers={"content-type": "application/json"})
    assert r.status_code in (400, 422)


def test_a_model_nobody_asked_for_in_fourteen_days_is_removed(store):
    data = _indexed(*_sphere())
    key = hashlib.sha256(data).hexdigest()
    model_store.put_stream(key, [data])
    old = time.time() - 15 * 86400
    os.utime(model_store.path_of(key), (old, old))
    assert model_store.purge_stale() == 1 and not model_store.has(key)
    model_store.put_stream(key, [data])
    os.utime(model_store.path_of(key), (old, old))
    assert model_store.has(key)  # asked for: kept
    assert model_store.purge_stale() == 0


def test_a_job_result_is_kept_without_a_second_copy(store, tmp_path):
    data = _indexed(*_sphere())
    result = tmp_path / "ortho_result.imesh"
    result.write_bytes(data)
    key = model_store.adopt_file(result)
    assert key == hashlib.sha256(data).hexdigest()
    assert os.path.samefile(model_store.path_of(key), result)


def test_the_scan_check_reads_a_stored_model_as_it_reads_an_upload(client, monkeypatch):
    seen = []
    monkeypatch.setattr(api_v2, "_confirm_file", lambda path, target: seen.append(open(path, "rb").read()) or True)
    vertices, faces = _sphere()
    key, _ = _put(client, _indexed(vertices, faces))
    uploaded = _indexed(_three_apply(vertices, MOVED), faces)
    r1 = client.post("/api/v2/confirm-model-type", data={"target_type": "intraoral_scan"},
                     files={"file": ("model.imesh", io.BytesIO(uploaded))})
    r2 = client.post("/api/v2/confirm-model-type",
                     data={"target_type": "intraoral_scan", "model_key": key, "matrix": json.dumps(MOVED)})
    assert r1.json()["data"] == r2.json()["data"] == {"confirmed": True}
    assert seen[0] == seen[1]


def test_a_finished_ortho_result_is_in_the_store_and_the_status_names_it(client, tmp_path):
    from agent import ortho_pipeline
    from agent.jobs import create_job

    data = _indexed(*_sphere())
    job_dir = create_job("ortho001")
    (job_dir / "output" / "ortho_result.imesh").write_bytes(data)
    (job_dir / "status.json").write_text(json.dumps({"status": "completed", "has_ortho_result": True}))

    ortho_pipeline._keep_result_in_model_store("ortho001")

    key = hashlib.sha256(data).hexdigest()
    assert model_store.has(key)
    status = client.get("/api/v2/slices/ortho001").json()["data"]
    assert status["orthoResultModel"] == key and status["hasOrthoResult"] is True


def test_a_failed_ortho_run_names_no_model(client):
    from agent import ortho_pipeline
    from agent.jobs import create_job

    job_dir = create_job("ortho002")
    (job_dir / "status.json").write_text(json.dumps({"status": "failed", "error": "x"}))
    ortho_pipeline._keep_result_in_model_store("ortho002")
    assert "ortho_result_model" not in json.loads((job_dir / "status.json").read_text())
