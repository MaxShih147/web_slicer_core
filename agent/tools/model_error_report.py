"""Before/after table of the model error cases (clarify-model-error-causes 1.8).

    python -m agent.tools.model_error_report --out DIR

Runs every case with the engine SLICER_ENGINE_BIN names and writes to DIR:

  report-<engine>.md        one row per case: before, now, and the target
  responses-<engine>.json   the full responses, for the DS-Online tests

"Now" always comes from this run. "Before" is the recorded ``current`` result.
A development tool: it needs agent/tests, which a packaged agent does not carry.
"""
import argparse
import contextlib
import hashlib
import io
import json
import logging
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from agent import config
from agent.engine_job_queue import reset_engine_job_queue_for_tests
from agent.tests import model_error_runner as runner

_KINDS = {"change": "要修改", "keep": "已完善", "control": "正常模型"}


def _commit(path: Path) -> str:
    run = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--short", "HEAD"], capture_output=True, text=True
    )
    return run.stdout.strip() or "不明"


def _cell(result) -> str:
    if result is None:
        return "—"
    text = f"`{result['code']}`" if result.get("code") else "成功"
    data = {k: v for k, v in result.get("data", {}).items() if k not in ("status", "file", "loops")}
    if data:
        text += " " + ", ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in data.items())
    return f"{result['http']} {text}".replace("|", "\\|")


def _status(case) -> str:
    if case["kind"] != "change":
        return "不改"
    if case["status"] == "done":
        return "已完成"
    return f"未修改（{case['note']}）" if "note" in case else "未修改"


def run_all(engine) -> dict:
    results = {}
    for case in runner.load_cases():
        if not runner.runs_on(case, engine):
            continue
        reset_engine_job_queue_for_tests()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as jobs_dir:
            with contextlib.redirect_stdout(io.StringIO()):
                results[case["id"]] = runner.run_case(case, Path(jobs_dir))
    return results


def render(engine, results: dict) -> str:
    cli = Path(config.SLICER_ENGINE_CLI)
    sha = hashlib.sha256(cli.read_bytes()).hexdigest()[:12] if engine else "—"
    lines = [
        f"# 模型功能錯誤對照表：{engine or '沒有引擎'}",
        "",
        f"- 日期：{date.today().isoformat()}",
        f"- 後端 commit：`{_commit(Path(__file__).parent)}`",
        f"- 引擎：`{cli.name}`，sha256 `{sha}`",
        "- 「現在」是這次實際執行的結果。「修改前」是清單的紀錄。",
        "- 「模擬」表示替換了其中一個步驟，不是真實觸發。",
        "",
        "| 功能 | 發生什麼事 | 類別 | 觸發 | 修改前 | 現在 | 目標 | 狀態 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for case in runner.load_cases():
        now = results.get(case["id"])
        skipped = now is None
        lines.append("| " + " | ".join([
            case["feature"],
            f"{case['item']}<br>`{case['id']}`",
            _KINDS[case["kind"]],
            "模擬" if case["trigger"] == "stub" else "真實",
            "—" if skipped else _cell(runner.pinned(case, "current", engine)),
            "略過：需要引擎" if skipped else _cell(now),
            "—" if skipped else _cell(runner.pinned(case, "expected", engine)),
            _status(case),
        ]) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args(argv).out
    logging.disable(logging.CRITICAL)
    engine = runner.engine_name()
    results = run_all(engine)
    out.mkdir(parents=True, exist_ok=True)
    name = engine or "no-engine"
    (out / f"report-{name}.md").write_text(render(engine, results), encoding="utf-8", newline="\n")
    (out / f"responses-{name}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{name}: {len(results)} cases -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
