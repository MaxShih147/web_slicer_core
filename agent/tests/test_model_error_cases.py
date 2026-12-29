"""
clarify-model-error-causes group 1: every error case of the model features, run
through the real HTTP API and compared with data/model_error_cases.json.

  status "baseline"  the case still behaves as ``current`` says
  status "done"      the case behaves as ``expected`` says

To change one case: set it to "done", see it fail here, then change the code.

Runs with the engine SLICER_ENGINE_BIN names (default: the bundled one). A case
that needs an engine is skipped, never passed, when there is none.
"""
import pytest

from .model_error_runner import engine_name, load_cases, pinned, run_case, runs_on

CASES = load_cases()
ENGINE = engine_name()


def mismatches(want: dict, got: dict) -> list:
    """Every pinned key must match; ``data`` as a whole, so an extra field shows."""
    return [f"{k}: expected {want[k]!r}, got {got.get(k)!r}" for k in want if want[k] != got.get(k)]


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case(case, tmp_path):
    if not runs_on(case, ENGINE):
        pytest.skip(f"needs one of {case['engines']}, engine is {ENGINE}")
    want = pinned(case, "expected" if case["status"] == "done" else "current", ENGINE)
    problems = mismatches(want, run_case(case, tmp_path))
    assert not problems, f"{case['item']} ({case['status']}, {ENGINE})\n" + "\n".join(problems)


def test_the_list_is_well_formed():
    assert len({c["id"] for c in CASES}) == len(CASES)
    for case in CASES:
        assert case["status"] in ("baseline", "done"), case["id"]
        assert case["kind"] in ("change", "keep", "control"), case["id"]
        assert set(case["engines"]) <= {"prusa", "kuroshio"}, case["id"]
        # A replaced step must never be reported as a real failure.
        assert (case["trigger"] == "stub") == ("stub" in case["do"]), case["id"]


def test_a_wrong_expectation_is_reported():
    got = {"http": 422, "code": "A", "data": {"fields": ["x"]}}
    assert mismatches({"http": 422, "code": "A"}, got) == []
    assert mismatches({"code": "B"}, got) == ["code: expected 'B', got 'A'"]
    assert mismatches({"data": {}}, got) == ["data: expected {}, got {'fields': ['x']}"]
