"""
SLA-engine selection: SLA_ENGINE_BIN routes /execute slicing (run_slicing,
--export-sla) to a separate engine (kuroshio) while support generation and
every other operation keep SLICER_ENGINE_BIN. A slice that asks the engine to
generate its own supports (supports_enable) always stays on the slicer engine.

The contract test at the bottom runs the real engine and is skipped unless
SLA_ENGINE_BIN points at an executable.
"""

import asyncio
import importlib
import json
import os
import struct
import zipfile
from pathlib import Path

import pytest

from agent import config, jobs
from agent.models import SLAConfig


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(asyncio.new_event_loop())


@pytest.fixture
def reload_config(monkeypatch):
    def _reload(**env):
        for key in ("SLA_ENGINE_BIN", "SLICER_ENGINE_BIN", "PRUSA_SLICER_BIN"):
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return importlib.reload(config)

    yield _reload
    monkeypatch.undo()
    importlib.reload(config)


class TestSlaEngineConfig:
    def test_defaults_to_slicer_engine(self, reload_config):
        cfg = reload_config(SLICER_ENGINE_BIN="/opt/engine/slicer-engine")
        assert cfg.SLA_ENGINE_CLI == Path("/opt/engine/slicer-engine")

    def test_env_selects_separate_engine(self, reload_config):
        cfg = reload_config(SLICER_ENGINE_BIN="/opt/engine/slicer-engine", SLA_ENGINE_BIN="/opt/kuroshio/kuroshio")
        assert cfg.SLA_ENGINE_CLI == Path("/opt/kuroshio/kuroshio")
        assert cfg.SLICER_ENGINE_CLI == Path("/opt/engine/slicer-engine")


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    job_id = "slicejob"
    d = tmp_path / job_id
    (d / "input").mkdir(parents=True)
    (d / "output").mkdir()
    (d / "input" / "model.stl").write_bytes(b"solid x\nendsolid x\n")
    return job_id, d


def _capture_cmd(monkeypatch):
    seen = {}

    async def fake_exec(*cmd, **kw):
        seen["cmd"] = list(cmd)
        raise RuntimeError("stop after spawn")

    monkeypatch.setattr(jobs.asyncio, "create_subprocess_exec", fake_exec)
    return seen


class TestRunSlicingUsesSlaEngine:
    def test_imported_or_no_supports_use_sla_engine(self, job, monkeypatch):
        job_id, _ = job
        seen = _capture_cmd(monkeypatch)
        monkeypatch.setattr(jobs, "SLA_ENGINE_CLI", Path("/opt/kuroshio/kuroshio"))
        monkeypatch.setattr(jobs, "SLICER_ENGINE_CLI", Path("/opt/engine/slicer-engine"))
        _run(jobs.run_slicing(job_id, SLAConfig()))
        assert seen["cmd"][0] == "/opt/kuroshio/kuroshio"
        assert "--export-sla" in seen["cmd"]

    def test_engine_generated_supports_stay_on_slicer_engine(self, job, monkeypatch):
        job_id, _ = job
        seen = _capture_cmd(monkeypatch)
        monkeypatch.setattr(jobs, "SLA_ENGINE_CLI", Path("/opt/kuroshio/kuroshio"))
        monkeypatch.setattr(jobs, "SLICER_ENGINE_CLI", Path("/opt/engine/slicer-engine"))
        _run(jobs.run_slicing(job_id, SLAConfig(supports_enable=True)))
        assert seen["cmd"][0] == "/opt/engine/slicer-engine"


# ---------------------------------------------------------------------------
# Contract with the real SLA engine (skipped without SLA_ENGINE_BIN)
# ---------------------------------------------------------------------------

_ENGINE = os.getenv("SLA_ENGINE_BIN", "").strip()
needs_engine = pytest.mark.skipif(
    not (_ENGINE and os.access(_ENGINE, os.X_OK)),
    reason="SLA_ENGINE_BIN not set to an executable",
)


def _write_box(path: Path, size, z0=0.0):
    sx, sy, sz = size

    def corner(i):
        return (sx if i & 1 else 0.0, sy if i & 2 else 0.0, z0 + (sz if i & 4 else 0.0))

    quads = [(0, 4, 6, 2), (1, 3, 7, 5), (0, 1, 5, 4), (2, 6, 7, 3), (0, 2, 3, 1), (4, 5, 7, 6)]
    tris = []
    for a, b, c, d in quads:
        tris += [(a, b, c), (a, c, d)]
    with open(path, "wb") as f:
        f.write(b"\0" * 80 + struct.pack("<I", len(tris)))
        for t in tris:
            f.write(struct.pack("<3f", 0, 0, 0))
            for i in t:
                f.write(struct.pack("<3f", *corner(i)))
            f.write(b"\0\0")


@needs_engine
class TestSlaEngineContract:
    def test_box_with_imported_support(self, job, monkeypatch):
        job_id, d = job
        monkeypatch.setattr(jobs, "SLA_ENGINE_CLI", Path(_ENGINE))
        _write_box(d / "input" / "model.stl", (10.0, 8.0, 2.0), z0=3.0)
        _write_box(d / "input" / "support.stl", (4.0, 4.0, 3.0))
        cfg = SLAConfig(display_pixels_x=7536, display_pixels_y=3240, display_width=165.6,
                        display_height=71.0, center_x=82.8, center_y=35.5,
                        anti_aliasing=True, anti_aliasing_level=1, gray_level=1)
        _run(jobs.run_slicing(job_id, cfg))
        status = json.loads((d / "status.json").read_text())
        assert status["status"] == "completed", status
        with zipfile.ZipFile(d / "output" / "model.sl1") as zf:
            names = zf.namelist()
            assert "prusaslicer.ini" in names and "config.ini" in names
            layers = [n for n in names if n.startswith("model") and n.endswith(".rle")]
            assert len(layers) == 100  # 5 mm stack / 0.05 mm
        layer_count, _print_time, resin = jobs.parse_sl1_metadata(d / "output" / "model.sl1")
        assert layer_count == 100
        # 10 x 8 x 2 mm model + 4 x 4 x 3 mm support = 0.208 ml
        assert resin == pytest.approx(0.208, rel=0.01)
        assert (d / "output" / "model_preview.zip").exists()
