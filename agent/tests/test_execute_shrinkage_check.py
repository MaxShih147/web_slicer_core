"""
Tests for execute rejecting 0% shrinkage compensation before creating the job
directory — mechado-dimension-compensation Task 5.3 (design D4).

The frontend's slice flow only sends a mechado `prz_config` and never calls
PUT /config, so the D9 rule (param_rules.check_shrinkage_compensation) never
saw mechado-supplied shrinkage values. execute now runs that one rule against
the final SLAConfig before `create_job`, so a 0% axis is rejected with 422
instead of reaching the engine as a singular object transform.

Drives the real endpoint functions directly, the same way as
test_config_validation_422.py.
"""

import asyncio

import pytest
from fastapi import BackgroundTasks

from agent import api_v2, jobs
from agent.errors import APIError

_MINIMAL_STL = (
    b"solid test\n"
    b"facet normal 0 0 1\nouter loop\n"
    b"vertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\n"
    b"endloop\nendfacet\n"
    b"endsolid test\n"
)


def _mechado(**print_keys):
    mechado = {
        "Machine": {
            "machine_type": "sonic_4k_2022",
            "image_size": [3840, 2160],
            "bed_size": [0.0, 0.0, 134.0, 75.0],
        },
        "Print": {"Layer Height": 0.05},
        "Advanced": {},
    }
    mechado["Print"].update(print_keys)
    return mechado


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def make_pending(tmp_path, monkeypatch):
    """Register a pending job carrying only a mechado prz_config (the
    DS-Online slice flow: no PUT /config, empty snake config)."""
    monkeypatch.setattr(jobs, "JOBS_DIR", tmp_path)
    created = []

    def _make(job_id, prz_config):
        api_v2._pending_jobs[job_id] = {
            "config": {},
            "prz_config": prz_config,
            "models": [{"stl_data": _MINIMAL_STL}],
            "status": "created",
        }
        created.append(job_id)
        return job_id

    yield _make
    for job_id in created:
        api_v2._pending_jobs.pop(job_id, None)


_ZERO_X = {
    "Shrinkage Compensation X": 0,
    "Shrinkage Compensation Y": 100.4,
    "Shrinkage Compensation Z": 100,
}


class TestExecuteRejectsZeroShrinkage:
    def test_zero_axis_returns_422_without_job_dir(self, make_pending, tmp_path):
        """spec: mechado 送來 0%"""
        job_id = make_pending("job-shrink-0", _mechado(**_ZERO_X))
        background = BackgroundTasks()

        with pytest.raises(APIError) as exc_info:
            _run(api_v2.execute_slice_job(job_id, background))

        assert exc_info.value.http_status == 422
        assert exc_info.value.code == "SHRINKAGE_COMPENSATION_INVALID"
        assert exc_info.value.retryable is False
        assert background.tasks == []
        assert not (tmp_path / job_id).exists()
        assert job_id in api_v2._pending_jobs

    def test_fixed_via_put_config_then_execute_succeeds(self, make_pending, tmp_path):
        """spec: 改正後可以再執行"""
        job_id = make_pending("job-shrink-fix", _mechado(**_ZERO_X))
        with pytest.raises(APIError):
            _run(api_v2.execute_slice_job(job_id, BackgroundTasks()))

        fixed = _mechado(**{
            "Shrinkage Compensation X": 100.4,
            "Shrinkage Compensation Y": 100.4,
            "Shrinkage Compensation Z": 100,
        })
        _run(api_v2.update_slice_job_config(
            job_id, api_v2.V2ConfigUpdateRequest(config={}, prz_config=fixed),
        ))

        background = BackgroundTasks()
        result = _run(api_v2.execute_slice_job(job_id, background))
        assert result.success is True
        assert len(background.tasks) == 1
        assert (tmp_path / job_id).is_dir()
        assert job_id not in api_v2._pending_jobs

    def test_no_shrinkage_keys_is_not_checked(self, make_pending):
        """spec: 收縮補償沒打開時不檢查"""
        job_id = make_pending("job-shrink-absent", _mechado())
        result = _run(api_v2.execute_slice_job(job_id, BackgroundTasks()))
        assert result.success is True
