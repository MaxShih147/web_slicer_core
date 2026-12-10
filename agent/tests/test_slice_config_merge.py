"""
Tests for optimize-slice-config-flow 階段 3（API center 欄位）& 階段 4（execute 合併）。

涵蓋 specs/slice-config-intake/spec.md 場景：
  - POST /slices 接受 center 頂層欄位；未帶 center 的舊請求不報錯（向後相容）
  - execute 合併：base(mechado) ← override(snake)，欄位級 last-write-wins
      (a) 新流程只送 mechado → 純萃取
      (b) mechado + PUT snake 覆蓋 → 被覆蓋欄位取 snake 值，其餘取 mechado
      (c) 舊流程（無 mechado、僅 snake）→ 等同 _convert_v2_config_to_sla(snake)
"""

import asyncio

from agent.api_v2 import (
    _build_sla_config,
    _convert_v2_config_to_sla,
    _pending_jobs,
    create_slice_job,
    V2SliceCreateRequest,
)


def _mechado():
    return {
        "Machine": {
            "machine_type": "sonic_4k_2022",
            "image_size": [3840, 2160],
            "bed_size": [0.0, 0.0, 134.0, 75.0],
        },
        "Print": {"Layer Height": 0.05},
        "Advanced": {
            "Anti-aliasing": True,
            "Anti-aliasing Level": 2,
            "Grey Level": 0,
            # 刻意不帶 `Image Blur` 開關：本 fixture 代表舊 config，用來鎖住
            # `_gate_blur` 三態語意中的「鍵不存在 → 直接複製」向後相容態。
            # 補上開關會讓這裡改測「開啟」態，反而失去這層保護。
            # 三態的完整覆蓋見 test_extract_sla_from_mechado.py::TestBlurSwitchGating。
            "Image Blur Pixel": 1,
        },
    }


class TestCreateSliceJobCenterField:
    """階段 3.2：API center 欄位與向後相容。"""

    def test_center_stored_in_pending(self):
        """帶 center 的 POST /slices 應將 center 存入 _pending_jobs。"""
        req = V2SliceCreateRequest(prz_config=_mechado(), center=[10.0, -5.0])
        resp = asyncio.run(create_slice_job(req))
        job_id = resp.data["jobId"]
        try:
            assert _pending_jobs[job_id]["center"] == [10.0, -5.0]
            assert _pending_jobs[job_id]["prz_config"] is not None
        finally:
            _pending_jobs.pop(job_id, None)

    def test_legacy_request_without_center_ok(self):
        """未帶 center 的舊請求應成功建立、不報錯，且 pending 不含 center key。"""
        req = V2SliceCreateRequest(config={"layer_height": 0.05})  # 無 center / 無 prz_config
        resp = asyncio.run(create_slice_job(req))
        job_id = resp.data["jobId"]
        try:
            assert resp.success is True
            assert "center" not in _pending_jobs[job_id]
        finally:
            _pending_jobs.pop(job_id, None)


class TestExecuteMergeStrategy:
    """階段 4.2：base(mechado) ← override(snake) 三條路徑。"""

    def test_new_flow_pure_extraction(self):
        """(a) 只送 mechado → SLAConfig 完全來自萃取。"""
        sla = _build_sla_config(_mechado(), snake_config=None, center=[10.0, -5.0])
        assert sla.layer_height == 0.05
        assert sla.display_width == 134.0
        assert sla.display_height == 75.0
        assert sla.anti_aliasing_level == 2
        assert sla.printer_model == "sonic_4k_2022"
        assert sla.center_x == 77.0   # 10 + 134/2
        assert sla.center_y == 32.5   # -5 + 75/2

    def test_put_snake_overrides_mechado(self):
        """(b) mechado + PUT {layer_height:0.10} → layer_height 取 0.10，其餘維持 mechado。"""
        sla = _build_sla_config(_mechado(), snake_config={"layer_height": 0.10})
        assert sla.layer_height == 0.10            # snake 覆蓋
        assert sla.display_width == 134.0          # 未被覆蓋 → mechado 萃取值
        assert sla.anti_aliasing_level == 2

    def test_legacy_flow_matches_old_converter(self):
        """(c) 無 mechado、僅 snake → 等同 _convert_v2_config_to_sla(snake)，逐欄位。"""
        snake = {
            "layer_height": 0.05,
            "printer_model": "sonic_4k_2022",
            "display_pixels_x": 3840,
            "display_pixels_y": 2160,
            "display_width": 134.0,
            "display_height": 75.0,
            "anti_aliasing": True,
            "anti_aliasing_level": 2,
            "gray_level": 0,
            "blur": 1,
        }
        new_sla = _build_sla_config(prz_config=None, snake_config=snake)
        old_sla = _convert_v2_config_to_sla(snake)
        for field in (
            "layer_height", "printer_model", "display_pixels_x", "display_pixels_y",
            "display_width", "display_height", "anti_aliasing", "anti_aliasing_level",
            "gray_level", "blur",
        ):
            assert getattr(new_sla, field) == getattr(old_sla, field), f"欄位 {field} 不一致"


def _mechado_with_compensation():
    """`_mechado()` 加上前端會送的 7 個尺寸補償鍵（不改動 `_mechado()` 本身）。"""
    mechado = _mechado()
    mechado["Print"].update({
        "Shrinkage Compensation X": 100.4,
        "Shrinkage Compensation Y": 100.4,
        "Shrinkage Compensation Z": 100,
        "Tolerance Compensation A": -0.05,
        "Tolerance Compensation B": 0.02,
        "Bottom Tolerance Compensation A": -0.04,
        "Bottom Tolerance Compensation B": 0.03,
    })
    return mechado


class TestCompensationReachesEngineConfig:
    """mechado-dimension-compensation：補償值經合併後真的寫進引擎的 config.ini。"""

    def test_seven_keys_written_to_config_ini(self, tmp_path):
        from agent.sla_operations import generate_config_ini

        sla = _build_sla_config(_mechado_with_compensation(), snake_config=None)
        ini_path = tmp_path / "config.ini"
        generate_config_ini(sla, ini_path)
        lines = ini_path.read_text().splitlines()

        for expected in (
            "shrinkage_compensation = 1",
            "tolerance_compensation = 1",
            "bottom_tolerance_compensation = 1",
            "shrinkage_compensation_x = 100.4",
            "shrinkage_compensation_y = 100.4",
            "shrinkage_compensation_z = 100.0",
            "tolerance_compensation_a = -0.05",
            "tolerance_compensation_b = 0.02",
            "bottom_tolerance_compensation_a = -0.04",
            "bottom_tolerance_compensation_b = 0.03",
        ):
            assert expected in lines, f"config.ini 缺少 `{expected}`"

    def test_snake_switch_overrides_auto_enabled_switch(self):
        """design D3：snake config 明確送 False 時，蓋掉從 mechado 自動打開的開關。"""
        sla = _build_sla_config(
            _mechado_with_compensation(),
            snake_config={"shrinkage_compensation": False},
        )
        assert sla.shrinkage_compensation is False
        assert sla.shrinkage_compensation_x == 100.4   # 數值仍取 mechado
        assert sla.tolerance_compensation is True      # 其他組不受影響