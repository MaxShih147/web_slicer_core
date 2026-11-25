"""POST /api/v2/confirm-model-type (intraoral-scan-confirm-perf, design D2).

1. Error codes and statuses stay what they were before the read moved off the
   event loop: unreadable STL / no faces -> INVALID_MODEL 422, a classifier
   crash -> INTERNAL_ERROR 500.
2. While one request reads and classifies a model, the event loop keeps
   serving: a ticker coroutine keeps running during a slow read.
"""

import asyncio
import io
import time

import pytest
import trimesh
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from agent import api_v2, model_classifier
from agent.api_v2 import router
from agent.errors import APIError


def _box_stl() -> bytes:
    buf = io.BytesIO()
    trimesh.creation.box().export(buf, file_type="stl")
    return buf.getvalue()


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    app.add_exception_handler(APIError, lambda request, exc: exc.to_response())
    return TestClient(app)


def _post(client, content: bytes, target="intraoral_scan"):
    return client.post(
        "/api/v2/confirm-model-type",
        files={"file": ("model.stl", content, "application/octet-stream")},
        data={"target_type": target},
    )


class TestResponsesUnchanged:
    def test_closed_box_is_not_an_intraoral_scan(self, client):
        r = _post(client, _box_stl())
        assert r.status_code == 200
        assert r.json()["data"] == {"confirmed": False}

    def test_garbage_is_invalid_model(self, client):
        r = _post(client, b"this is not an stl file at all" * 10)
        assert r.status_code == 422
        assert r.json()["code"] == "INVALID_MODEL"

    def test_header_only_binary_is_invalid_model(self, client):
        r = _post(client, b"\x00" * 84)
        assert r.status_code == 422
        assert r.json()["code"] == "INVALID_MODEL"

    def test_classifier_crash_is_internal_error(self, client, monkeypatch):
        def boom(mesh, target):
            raise RuntimeError("classifier blew up")

        monkeypatch.setattr(model_classifier, "confirm_dental_model_type", boom)
        r = _post(client, _box_stl())
        assert r.status_code == 500
        assert r.json()["code"] == "INTERNAL_ERROR"


def test_event_loop_keeps_running_during_a_slow_read(monkeypatch):
    """A 0.6 s blocking read must not stop a coroutine ticking every 10 ms."""
    real_mesh = trimesh.creation.box()

    def slow_read(path):
        time.sleep(0.6)
        return real_mesh

    # Whichever reader the endpoint uses, it is the slow one.
    monkeypatch.setattr(api_v2, "load_trimesh", slow_read)
    monkeypatch.setattr(api_v2, "load_stl_mesh", slow_read, raising=False)

    async def scenario():
        ticks = []
        done = asyncio.Event()

        async def ticker():
            while not done.is_set():
                ticks.append(time.perf_counter())
                await asyncio.sleep(0.01)

        task = asyncio.create_task(ticker())
        await asyncio.sleep(0.05)
        upload = UploadFile(file=io.BytesIO(_box_stl()), filename="model.stl")
        result = await api_v2.confirm_model_type_endpoint(file=upload, target_type="intraoral_scan")
        done.set()
        await task
        gaps = [b - a for a, b in zip(ticks, ticks[1:])]
        return result, max(gaps)

    result, longest_gap = asyncio.run(scenario())
    assert result.data == {"confirmed": False}
    assert longest_gap < 0.3
