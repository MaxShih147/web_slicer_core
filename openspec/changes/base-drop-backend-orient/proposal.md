# base-drop-backend-orient（後端）

## Why

自動轉正有三份：畫面的模型管理層、底座面板、以及這裡的 `auto_orient_mesh`。畫面從 v1.0.6 起一律送 `skip_orient: true`，這一份沒有任何呼叫端使用。留著它，`/generate-base` 少帶一個欄位就會把模型再轉一次，模型會離開使用者看到的邊界線。

## What Changes

- 刪除 `auto_orient_mesh` 與 `_compute_boundary_plane_normal`。
- `generate_base`、`apply_boundary_then_base` 拿掉 `skip_orient` 參數。模型照收到的方向使用。
- `/generate-base` 與 `/apply-boundary-and-base` 仍接受請求帶 `skip_orient`，但不讀取它。

## Non-goals

- 導板的自動轉正（`/auto-orient`）不變。

## Impact

- 前端 change：DS-Online `base-entry-import-verdict-and-shared-orient`。
- 舊畫面（v1.0.6、v1.0.7）一律送 `skip_orient: true`，結果不變。已實測舊畫面配新後端。
