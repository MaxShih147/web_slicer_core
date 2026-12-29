"""
Hollow-engine selection: HOLLOW_ENGINE_BIN routes --export-hollow-stl to a
separate engine (kuroshio) while every other operation keeps using
SLICER_ENGINE_BIN. Unset, hollowing uses the slicer engine as before.

The contract tests at the bottom run the real hollow engine and are skipped
unless HOLLOW_ENGINE_BIN points at an executable.
"""

import asyncio
import importlib
import os
import struct
from pathlib import Path

import pytest

from agent import config, sla_operations
from agent.models import SLAConfig


def _run(coro):
    """Run a coroutine on a private loop and leave a fresh loop installed.

    asyncio.run() unsets the current loop on exit, which breaks fixtures of
    later tests that call asyncio.get_event_loop() on Python 3.9.
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()
        asyncio.set_event_loop(asyncio.new_event_loop())


@pytest.fixture
def reload_config(monkeypatch):
    """Reload agent.config under a patched environment, restore afterwards."""

    def _reload(**env):
        for key in ("HOLLOW_ENGINE_BIN", "SLICER_ENGINE_BIN", "PRUSA_SLICER_BIN"):
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return importlib.reload(config)

    yield _reload
    monkeypatch.undo()
    importlib.reload(config)


class TestHollowEngineConfig:
    def test_defaults_to_slicer_engine(self, reload_config):
        cfg = reload_config(SLICER_ENGINE_BIN="/opt/engine/slicer-engine")
        assert cfg.HOLLOW_ENGINE_CLI == Path("/opt/engine/slicer-engine")

    def test_env_selects_separate_engine(self, reload_config):
        cfg = reload_config(
            SLICER_ENGINE_BIN="/opt/engine/slicer-engine",
            HOLLOW_ENGINE_BIN="/opt/kuroshio/kuroshio",
        )
        assert cfg.HOLLOW_ENGINE_CLI == Path("/opt/kuroshio/kuroshio")
        assert cfg.SLICER_ENGINE_CLI == Path("/opt/engine/slicer-engine")

    def test_blank_env_is_ignored(self, reload_config):
        cfg = reload_config(SLICER_ENGINE_BIN="/opt/engine/slicer-engine", HOLLOW_ENGINE_BIN="  ")
        assert cfg.HOLLOW_ENGINE_CLI == Path("/opt/engine/slicer-engine")


@pytest.fixture
def job_dir(tmp_path):
    d = tmp_path / "job-1"
    (d / "input").mkdir(parents=True)
    (d / "output").mkdir()
    return d


class TestGenerateHollowUsesHollowEngine:
    def test_command_starts_with_hollow_engine(self, job_dir, monkeypatch):
        seen = {}

        async def fake_run(cmd, stderr_file=None, stdout_file=None, **_kwargs):
            seen["cmd"] = cmd
            return 1, b"", b"stub"

        monkeypatch.setattr(sla_operations, "run_engine_cli", fake_run)
        monkeypatch.setattr(sla_operations, "HOLLOW_ENGINE_CLI", Path("/opt/kuroshio/kuroshio"))
        monkeypatch.setattr(sla_operations, "SLICER_ENGINE_CLI", Path("/opt/engine/slicer-engine"))
        _run(sla_operations.generate_hollow(job_dir, SLAConfig(hollowing_enable=True)))
        assert seen["cmd"][0] == "/opt/kuroshio/kuroshio"
        assert seen["cmd"][1] == "--export-hollow-stl"


# ---------------------------------------------------------------------------
# Contract with the real hollow engine (skipped without HOLLOW_ENGINE_BIN)
# ---------------------------------------------------------------------------

_ENGINE = os.getenv("HOLLOW_ENGINE_BIN", "").strip()
needs_engine = pytest.mark.skipif(
    not (_ENGINE and os.access(_ENGINE, os.X_OK)),
    reason="HOLLOW_ENGINE_BIN not set to an executable",
)


def _write_box(path: Path, size):
    """Binary STL of an axis-aligned box with outward facets."""
    sx, sy, sz = size

    def corner(i):
        return (sx if i & 1 else 0.0, sy if i & 2 else 0.0, sz if i & 4 else 0.0)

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
class TestHollowEngineContract:
    def test_box_cavity_is_centred_and_faces_inward(self, job_dir, monkeypatch):
        trimesh = pytest.importorskip("trimesh")
        monkeypatch.setattr(sla_operations, "HOLLOW_ENGINE_CLI", Path(_ENGINE))
        _write_box(job_dir / "input" / "model.stl", (20.0, 30.0, 16.0))
        cfg = SLAConfig(
            hollowing_enable=True,
            hollowing_min_thickness=3.0,
            hollowing_quality=0.5,
            hollowing_closing_distance=0.0,
        )
        result = _run(sla_operations.generate_hollow(job_dir, cfg))
        assert result.success, result.error
        mesh = trimesh.load(result.hollow_mesh_path)
        assert mesh.is_watertight
        assert mesh.volume < 0  # facets face into the cavity; ortho step 8 flips them
        # Centred frame: the 14 x 24 x 10 cavity is symmetric about the origin.
        assert mesh.bounds.ravel().tolist() == pytest.approx([-7, -12, -5, 7, 12, 5], abs=1e-3)

    def test_too_thin_reports_engine_error(self, job_dir, monkeypatch):
        monkeypatch.setattr(sla_operations, "HOLLOW_ENGINE_CLI", Path(_ENGINE))
        _write_box(job_dir / "input" / "model.stl", (40.0, 40.0, 4.0))
        cfg = SLAConfig(hollowing_enable=True)
        cfg.hollowing_min_thickness = 3.0
        result = _run(sla_operations.generate_hollow(job_dir, cfg))
        assert not result.success
        assert "interior mesh is empty" in result.error
