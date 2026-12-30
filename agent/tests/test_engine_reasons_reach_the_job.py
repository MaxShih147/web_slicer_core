"""
clarify-model-error-causes tasks 4.2, 4.9 and 4.10: the reason the engine gives
must reach status.json on every flow.

  - support generation keeps INVALID_MODEL, MODEL_MESH_UNSLICEABLE,
    PAD_GENERATION_FAILED and EXPOSURE_TIME_OUT_OF_RANGE
  - the support point export records an error code at all
  - a slice hands the engine a bed outline it can check the model against;
    the two support flows do not, because they do not know the printer

The engine is stubbed; no slicer binary runs.
"""
import asyncio
import json

import pytest

from agent import jobs, sla_operations
from agent.models import JobStatus, SLAConfig

EXPOSURE_LINE = (
    'PHZ_ERROR {"code":"EXPOSURE_TIME_OUT_OF_RANGE","fields":["exposure_time"],'
    '"values":{"min_exposure_time":0,"max_exposure_time":100,"exposure_time":500}}\n'
)


def _line(code):
    return f'PHZ_ERROR {{"code":"{code}"}}\n'


# (what the engine prints on stdout, on stderr, the code the job must record)
REASONS = [
    (_line("INVALID_MODEL"), "", "INVALID_MODEL"),
    ("", "Error: file is empty: model.stl\n", "INVALID_MODEL"),
    ("", "C:/job/input/model.stl: Loading of a model file failed.\n", "INVALID_MODEL"),
    (_line("MODEL_MESH_UNSLICEABLE"), "", "MODEL_MESH_UNSLICEABLE"),
    ("", "The model can not be sliced.\n", "MODEL_MESH_UNSLICEABLE"),
    (_line("PAD_GENERATION_FAILED"), "", "PAD_GENERATION_FAILED"),
    ("", "No pad can be generated for this model\n", "PAD_GENERATION_FAILED"),
    (EXPOSURE_LINE, "", "EXPOSURE_TIME_OUT_OF_RANGE"),
    ("", "Initial exposition time is out of printer profile bounds.\n", "EXPOSURE_TIME_OUT_OF_RANGE"),
    (_line("MODEL_OUT_OF_BOUNDS"), "", "MODEL_OUT_OF_BOUNDS"),
    (_line("SUPPORT_ELEVATION_TOO_LOW"), "", "SUPPORT_ELEVATION_TOO_LOW"),
]
FLOWS = {
    "support": jobs.run_support_generation,
    "points": jobs.run_support_points_export,
}


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    (tmp_path / "job" / "input").mkdir(parents=True)
    (tmp_path / "job" / "output").mkdir()
    return tmp_path / "job"


def _stub(monkeypatch, stdout="", stderr="", writes=None):
    async def run_engine_cli(cmd, *args, **kwargs):
        if writes is not None:
            writes.parent.mkdir(parents=True, exist_ok=True)
            writes.write_text("{}")
        return 1, stdout.encode(), stderr.encode()

    monkeypatch.setattr(sla_operations, "run_engine_cli", run_engine_cli)


def _run(flow, job, config=None):
    asyncio.run(FLOWS[flow](job.name, config))
    return json.loads((job / "status.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize("stdout,stderr,code", REASONS)
def test_the_job_records_the_engines_reason(flow, stdout, stderr, code, job, monkeypatch):
    _stub(monkeypatch, stdout, stderr)
    status = _run(flow, job)
    assert status["status"] == JobStatus.FAILED.value
    assert status["error_code"] == code


@pytest.mark.parametrize("flow", FLOWS)
def test_the_job_records_the_engines_numbers(flow, job, monkeypatch):
    _stub(monkeypatch, EXPOSURE_LINE)
    status = _run(flow, job)
    assert status["error_fields"] == ["exposure_time"]
    assert status["error_values"]["max_exposure_time"] == 100


@pytest.mark.parametrize("stdout", ["", "No support/pad mesh generated\n"])
def test_a_points_export_without_a_file_or_a_reason_uses_the_fallback(stdout, job, monkeypatch):
    """No list was written, so nothing on stdout may turn this into a success."""
    _stub(monkeypatch, stdout, "something went wrong")
    status = _run("points", job)
    assert status["status"] == JobStatus.FAILED.value
    assert status["error_code"] == "SUPPORT_GENERATION_FAILED"
    assert "something went wrong" in status["error_detail"]
    assert "something went wrong" not in status["error"]


def test_a_points_export_that_wrote_its_file_still_succeeds(job, monkeypatch):
    _stub(monkeypatch, writes=sla_operations.support_points_output_path(job))
    status = _run("points", job)
    assert status["status"] == JobStatus.COMPLETED.value
    assert status["error_code"] is None


# ─── The bed outline ─────────────────────────────────────────────────────────

def _bed(ini):
    return [l for l in ini.read_text().splitlines() if l.startswith("bed_shape")]


@pytest.mark.parametrize("flow", FLOWS)
def test_the_support_flows_give_the_engine_no_outline_to_check(flow, job, monkeypatch):
    """The caller does not send the printer's size with these two, so the config
    holds the default 120 x 68. Checking against it would refuse a model that
    fits the caller's larger printer."""
    _stub(monkeypatch)
    _run(flow, job)
    assert _bed(job / "config.ini") == ["bed_shape = 120.0,68.0"]


def test_a_slice_gives_the_engine_the_printers_outline(job, monkeypatch):
    async def no_engine(*args, **kwargs):
        raise RuntimeError("stop after the config is written")

    monkeypatch.setattr(jobs.asyncio, "create_subprocess_exec", no_engine)
    config = SLAConfig(display_width=165.6, display_height=71)
    asyncio.run(jobs.run_slicing(job.name, config))
    assert _bed(job / "config.ini") == ["bed_shape = 0x0,165.6x0,165.6x71.0,0x71.0"]
