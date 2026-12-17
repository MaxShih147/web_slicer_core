# 量測（2026-12-09，Mac Studio）

條件：
- 模型：`正畸模型/U型口掃檔_有生成基座/` 5 檔、`正畸模型/實心基座模型/` 6 檔、`正畸模型/U型口掃檔/` 6 檔。病患資料，不列檔名，以 base_1–5、solid_1–6、nobase_1–6 代稱。
- 每檔先照一鍵處理的方式擺正：前端 `autoOrient`，並等背景 BVH 完成後才擺正（BVH 會重排三角形順序，擺正結果受影響）。匯出的 STL 與一鍵處理實際上傳的逐位元相同。
- 參數：前端預設（壁厚 3、品質 0.5、底部延伸 10、蜂巢半徑 5、牆厚 1、排液孔半徑 1.5）。
- 引擎：prusa（`third_party/prusaslicer_build/src/slicer-engine`）；另以 kuroshio 驗一次。
- Python：venv（python 3.12、trimesh 5.2.2）；另以 devstack 後端的 `/usr/bin/python3`（3.9、trimesh 4.11.2）驗一次。

## U 型加底座

| 檔 | 底座寬度（z=1.5 mm） | 斜牆 | 側壁排液孔 | 移除體積 / 模型體積 (mm³) | 時間 |
|---|---|---:|---:|---|---:|
| base_1 | 7.3–15.2 | 13 | 12 | 4466 / 18069 | 2.5 s |
| base_2 | 9.7–16.0 | 13 | 12 | 5282 / 19410 | 2.6 s |
| base_3 | 8.5–13.5 | 14 | 12 | 3688 / 14582 | 1.9 s |
| base_4 | 7.5–13.5 | 12 | 11 | 2996 / 12218 | 1.7 s |
| base_5 | 7.0–12.0 | 14 | 12 | 1532 / 10810 | 1.9 s |

devstack Python（trimesh 4.11）結果相同。

kuroshio 挖空：斜牆 12–14 道、側壁排液孔 11–12 個，1.5–2.4 s，全部完成。

變更前：5 檔都回傳原模型（約 0.7 s）。

## 實心底座

solid_1–6 的 `ortho_result.stl` 與變更前（同一引擎）逐位元相同。

## 沒有底座的 U 型口掃

- devstack Python（trimesh 4.11）：6 檔判為 U 型，挖空失敗（`interior mesh is empty`），回傳原模型，completed。與變更前結果相同，多約 0.3 s。
- venv Python（trimesh 5.2）：6 檔不判為 U 型，走蜂巢流程、挖空失敗、工作 failed。與變更前相同（既有問題，見 design Risks）。
