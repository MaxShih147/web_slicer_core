"""Slice saved to the file library by the service itself (openspec: slice-saved-by-service)."""

import base64
import json
import shutil
import threading
import uuid
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agent import library_save
from agent.jobs import JobStatus, create_job, get_job_dir, write_job_status


class _Library(BaseHTTPRequestHandler):
    """Stands in for the file library: keeps what was posted, answers like it."""

    posts: list = []
    status = 201

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        msg = message_from_bytes(
            b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body
        )
        parts = {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in msg.get_payload()}
        type(self).posts.append({"path": self.path, "origin": self.headers.get("Origin"), "parts": parts})
        out = json.dumps({"success": True, "data": {"id": "lib-1", "display_name": "a"}}).encode()
        if self.status != 201:
            out = json.dumps({"success": False, "code": "ORIGIN_FORBIDDEN"}).encode()
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):
        pass


@pytest.fixture()
def library():
    _Library.posts = []
    _Library.status = 201
    server = HTTPServer(("127.0.0.1", 0), _Library)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture()
def done_job(monkeypatch):
    job_id = f"test_{uuid.uuid4().hex}"
    job_dir = create_job(job_id)
    (job_dir / "output").mkdir(exist_ok=True)
    (job_dir / "output" / "model_preview.zip").write_bytes(b"PREVIEWZIP")
    write_job_status(job_id, JobStatus.COMPLETED, layer_count=3, estimated_print_time=3436.6, resin_volume_ml=0.385)
    monkeypatch.setattr(library_save, "_pack_prz", lambda job_id, request, out: out.write_bytes(b"PRZBYTES"))
    yield job_id
    shutil.rmtree(job_dir, ignore_errors=True)


def _request(library_url, **over):
    return {
        "library_url": library_url,
        "client_token": "rec-1",
        "filename": "crown.prz",
        "display_name": "crown",
        "metadata": {"source": "sliced", "print_data": {"layerHeight": {"value": "0.05", "unit": "mm"}}},
        "thumbnail_png_b64": base64.b64encode(b"PNG").decode(),
        **over,
    }


def test_refuses_a_library_that_is_not_on_this_computer(done_job):
    for url in ("http://example.com:5182", "ftp://127.0.0.1", "http://127.0.0.1.evil.com", ""):
        with pytest.raises(ValueError):
            library_save.keep_request(done_job, _request(url), origin="http://localhost:5173")


def test_saves_the_file_the_previews_and_the_card_data(done_job, library):
    library_save.keep_request(done_job, _request(library), origin="http://localhost:5173")
    state = library_save.save_now(done_job)

    assert state == {"state": "saved", "slicedFile": {"id": "lib-1", "display_name": "a"}}
    (post,) = _Library.posts
    assert post["path"] == "/api/v2/sliced-files"
    assert post["origin"] == "http://localhost:5173"
    parts = post["parts"]
    assert parts["file"] == b"PRZBYTES"
    assert parts["preview"] == b"PREVIEWZIP"
    assert parts["thumbnail"] == b"PNG"
    assert parts["client_token"] == b"rec-1"
    assert parts["display_name"] == b"crown"
    # The service fills in what only it knows, in the page's own format.
    assert json.loads(parts["metadata"]) == {
        "source": "sliced",
        "print_data": {
            "layerHeight": {"value": "0.05", "unit": "mm"},
            "estimatedPrintTime": {"value": "3436.60", "unit": "s"},
            "resinVolume": {"value": "0.39", "unit": "ml"},
            "volume": {"value": "0.39", "unit": "ml"},
        },
    }
    assert library_save.state_of(done_job) == state


def test_a_saved_job_is_not_sent_again(done_job, library):
    library_save.keep_request(done_job, _request(library), origin="http://localhost:5173")
    library_save.save_now(done_job)
    library_save.save_now(done_job)
    assert len(_Library.posts) == 1


def test_a_refusal_is_kept_as_failed_and_can_be_tried_again(done_job, library):
    library_save.keep_request(done_job, _request(library), origin="http://localhost:5173")
    _Library.status = 403
    assert library_save.save_now(done_job)["state"] == "failed"
    _Library.status = 201
    assert library_save.save_now(done_job)["state"] == "saved"


def test_a_library_that_is_not_running_is_failed_not_an_error(done_job):
    library_save.keep_request(done_job, _request("http://127.0.0.1:9"), origin="http://localhost:5173")
    assert library_save.save_now(done_job)["state"] == "failed"


def test_without_a_request_nothing_is_saved(done_job):
    assert library_save.save_now(done_job) is None
    assert library_save.state_of(done_job) is None


# ── the HTTP entry ──────────────────────────────────────────────────────────

from fastapi.testclient import TestClient  # noqa: E402

from agent.main import app  # noqa: E402

_ORIGIN = {"Origin": "https://slicergo-dental.phrozen3d.info"}


def test_entry_keeps_the_request_of_a_running_job_and_saves_a_finished_one(done_job, library):
    client = TestClient(app)
    write_job_status(done_job, JobStatus.PROCESSING)
    res = client.post(f"/api/v2/slices/{done_job}/library-save", json=_request(library), headers=_ORIGIN)
    assert res.json()["data"] == {"librarySave": {"state": "waiting"}}
    assert _Library.posts == []

    write_job_status(done_job, JobStatus.COMPLETED, estimated_print_time=1, resin_volume_ml=1)
    # Empty body: the request kept earlier is used.
    res = client.post(f"/api/v2/slices/{done_job}/library-save", headers=_ORIGIN)
    assert res.json()["data"]["librarySave"]["state"] == "saved"
    assert _Library.posts[0]["origin"] == _ORIGIN["Origin"]
    status = client.get(f"/api/v2/slices/{done_job}").json()["data"]
    assert status["librarySave"]["slicedFile"] == {"id": "lib-1", "display_name": "a"}


def test_entry_refuses_a_library_elsewhere_and_an_empty_first_request(done_job):
    client = TestClient(app)
    res = client.post(f"/api/v2/slices/{done_job}/library-save", json=_request("http://example.com"), headers=_ORIGIN)
    assert res.status_code in (400, 422)
    assert client.post(f"/api/v2/slices/{done_job}/library-save", headers=_ORIGIN).status_code in (400, 422)
    assert client.post("/api/v2/slices/nope/library-save", headers=_ORIGIN).status_code == 404


def test_health_lists_the_capability():
    assert "slice_library_save_v1" in TestClient(app).get("/api/health", headers=_ORIGIN).json()["capabilities"]
