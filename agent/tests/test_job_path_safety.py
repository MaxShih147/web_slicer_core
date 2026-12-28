"""
Request values must not reach the filesystem outside the job store.

Layout used here: JOBS_DIR is <tmp>/jobs, and complete, finished "jobs" are
planted OUTSIDE it, at <tmp> itself and at <tmp>/secret. Any route that follows
a crafted id therefore finds something real to serve or overwrite.

A decoded backslash ("..%5Csecret") stays one URL segment and is a directory
separator on Windows only; "%2e%2e" works on every platform.
"""

import json
import struct

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from agent import api_v2, jobs
from agent.errors import APIError
from agent.main import app
from agent.models import JobStatus


def _stl(marker: bytes = b"") -> bytes:
    body = struct.pack("<12fH", 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0)
    return marker.ljust(80, b"\0") + struct.pack("<I", 1) + body


SECRET = _stl(b"SECRET")

_OUTPUT_FILES = (
    "boolean.stl",
    "drain_holes.stl",
    "hex_grid.stl",
    "model.sl1",
    "model_cut_lower.stl",
    "model_cut_upper.stl",
    "model_hollow.stl",
    "model_hollow_aligned.stl",
    "model_support.stl",
    "ortho_result.stl",
    "support_points.json",
)


def _plant_job(folder) -> None:
    (folder / "input").mkdir(parents=True, exist_ok=True)
    (folder / "output").mkdir(exist_ok=True)
    (folder / "input" / "model.stl").write_bytes(SECRET)
    for name in _OUTPUT_FILES:
        (folder / "output" / name).write_bytes(SECRET)
    (folder / "status.json").write_text(json.dumps({"status": "completed", "layer_count": 1}))


def _snapshot(root) -> dict:
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def root(tmp_path, monkeypatch):
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    monkeypatch.setattr(jobs, "JOBS_DIR", jobs_dir)
    _plant_job(tmp_path)
    _plant_job(tmp_path / "secret")
    api_v2._pending_jobs.clear()
    yield tmp_path
    api_v2._pending_jobs.clear()


@pytest.fixture
def client(root):
    # Not used as a context manager: startup tasks must not run.
    return TestClient(app, raise_server_exceptions=False)


# (encoded for the URL, decoded). The first two name the planted jobs.
BAD_IDS = [
    pytest.param("%2e%2e", "..", id="dotdot"),
    pytest.param("..%5Csecret", "..\\secret", id="backslash"),
    pytest.param("%2e", ".", id="dot"),
    pytest.param("C%3Asecret", "C:secret", id="drive"),
    pytest.param("abc%0A", "abc\n", id="trailing-newline"),
    pytest.param("a" * 65, "a" * 65, id="too-long"),
]

# Routes whose body is validated before the handler runs need a valid one.
_BODIES = {
    "/api/v2/slices/{job_id}/config": {"json": {"config": {}}},
    "/api/v2/slices/{job_id}/models": {"json": {"models": [{}]}},
    "/api/v2/slices/{job_id}/upload": {"files": {"file": ("m.stl", _stl())}},
    "/api/v2/slices/{job_id}/upload-support": {"files": {"file": ("m.stl", _stl())}},
    "/api/v2/slices/{job_id}/cut": {"json": {"cut_height": 1.0}},
}

# Read from the app, so a route added later is covered without touching this.
# The v2 router is listed by itself: newer FastAPI versions do not flatten an
# included router into app.routes.
JOB_ROUTES = sorted(
    {
        (method, route.path)
        for route in [*app.routes, *api_v2.router.routes]
        if isinstance(route, APIRoute) and "{job_id}" in route.path
        for method in route.methods
    }
)


def _call(client, method, path, job_id):
    url = path.replace("{job_id}", job_id)
    for name, value in (("source_job_id", "source"), ("prior_id", "0"), ("idx", "0")):
        url = url.replace("{%s}" % name, value)
    assert "{" not in url, f"give {path} a value for its other path parameters"
    kwargs = _BODIES.get(path, {"json": {}} if method != "GET" else {})
    return client.request(method, url, **kwargs)


def _comparable(response, job_id):
    body = response.json()
    if isinstance(body.get("data"), dict):
        body["data"].pop("traceId", None)
    if "message" in body:
        body["message"] = body["message"].replace(job_id, "<id>")
    return response.status_code, body


def test_route_list_is_not_empty():
    assert ("GET", "/api/jobs/{job_id}") in JOB_ROUTES
    assert ("GET", "/api/v2/slices/{job_id}") in JOB_ROUTES


@pytest.mark.parametrize("encoded, decoded", BAD_IDS)
@pytest.mark.parametrize("method, path", JOB_ROUTES)
def test_malformed_job_id_is_an_unknown_job(client, root, method, path, encoded, decoded):
    before = _snapshot(root)

    response = _call(client, method, path, encoded)

    unknown = _call(client, method, path, "nosuchjob")
    assert response.status_code == 404
    assert _comparable(response, decoded) == _comparable(unknown, "nosuchjob")
    if path.startswith("/api/v2/"):
        assert response.json()["code"] == "JOB_NOT_FOUND"
    assert _snapshot(root) == before


@pytest.mark.parametrize("encoded, decoded", BAD_IDS)
class TestSharedCheck:
    def test_job_exists_is_false(self, root, encoded, decoded):
        assert jobs.job_exists(decoded) is False

    def test_no_path_is_built(self, root, encoded, decoded):
        with pytest.raises(APIError) as excinfo:
            jobs.get_job_dir(decoded)
        assert excinfo.value.code == "JOB_NOT_FOUND"


def test_generated_ids_pass_the_shared_check(root):
    job_id = jobs.create_job_id()
    assert jobs.create_job(job_id) == root / "jobs" / job_id
    assert jobs.job_exists(job_id)


class TestUseModelFrom:
    @pytest.fixture
    def job(self, client):
        source = jobs.create_job("source")
        (source / "output" / "boolean.stl").write_bytes(_stl(b"output"))
        (source / "output" / "sub").mkdir()
        (source / "output" / "sub" / "part.stl").write_bytes(_stl(b"sub"))
        (source / "input" / "model.stl").write_bytes(_stl(b"input"))
        return client.post("/api/v2/slices", json={}).json()["data"]["jobId"]

    def _use(self, client, job, source_id="source", **params):
        return client.post(f"/api/v2/slices/{job}/use-model-from/{source_id}", params=params)

    @pytest.mark.parametrize("encoded, decoded", BAD_IDS)
    def test_malformed_source_job(self, client, job, encoded, decoded):
        response = self._use(client, job, encoded)
        assert response.status_code == 404
        assert response.json()["code"] == "JOB_NOT_FOUND"
        assert api_v2._pending_jobs[job]["models"] == []

    @pytest.mark.parametrize(
        "source_file",
        [
            "../../../secret/output/boolean.stl",
            "..\\..\\..\\secret\\output\\boolean.stl",
            "../../../status.json",
            "../status.json",
            "sub/../../status.json",
            "<absolute>",
            "",
            ".",
            "..",
            "sub",
            "a\0b",
            "missing.stl",
        ],
    )
    def test_bad_source_file(self, client, root, job, source_file):
        if source_file == "<absolute>":
            source_file = str(root / "secret" / "output" / "boolean.stl")
        response = self._use(client, job, source_file=source_file)
        assert response.status_code == 404
        assert response.json()["code"] == "MODEL_NOT_FOUND"
        assert api_v2._pending_jobs[job]["models"] == []

    @pytest.mark.parametrize(
        "params, marker",
        [
            ({}, b"output"),
            ({"source_file": "boolean.stl"}, b"output"),
            ({"source_file": "model.stl"}, b"input"),
            ({"source_file": "sub/part.stl"}, b"sub"),
        ],
    )
    def test_legitimate_source_file(self, client, job, params, marker):
        response = self._use(client, job, **params)
        assert response.status_code == 200
        assert api_v2._pending_jobs[job]["models"][0]["stl_data"] == _stl(marker)

    def test_unknown_source_job_is_still_model_not_found(self, client, job):
        assert self._use(client, job, "nosuchjob").json()["code"] == "MODEL_NOT_FOUND"


class TestBooleanParent:
    @pytest.fixture(autouse=True)
    def fake_boolean(self, monkeypatch):
        async def perform(job_dir, mesh_a, mesh_b, operation):
            out = job_dir / "output" / "boolean.stl"
            out.write_bytes(_stl(b"result"))

            class Result:
                success = True
                boolean_mesh_path = out

            return Result()

        monkeypatch.setattr(api_v2, "perform_boolean", perform)

    def _boolean(self, client, parent):
        return client.post(
            "/api/v2/boolean",
            files={"mesh_a": ("a.stl", _stl(b"a")), "mesh_b": ("b.stl", _stl(b"b"))},
            data={"parent_job_id": parent},
        )

    @pytest.mark.parametrize(
        "parent", ["..", "../secret", "..\\secret", ".", "<absolute>", "nosuchjob", ""]
    )
    def test_malformed_or_unknown_parent_is_ignored(self, client, root, parent):
        if parent == "<absolute>":
            parent = str(root / "secret")
        response = self._boolean(client, parent)
        assert response.status_code == 200
        assert not list(root.rglob("debug"))
        job_id = response.json()["data"]["jobId"]
        assert jobs.read_job_status(job_id)["status"] == JobStatus.COMPLETED.value

    def test_real_parent_still_gets_debug_copies(self, client):
        parent = jobs.create_job("parent")
        assert self._boolean(client, "parent").status_code == 200
        names = sorted(p.name.split("_", 1)[1] for p in (parent / "debug").iterdir())
        assert names == [
            "difference_inputA.stl",
            "difference_inputB.stl",
            "difference_output.stl",
        ]
