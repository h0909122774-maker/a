# AutoCAD 自動標註 (AutoLISP)

`autodim.lsp`（UTF-8，AutoCAD 2021+）／`autodim_big5.lsp`（Big5，舊版 AutoCAD）內容相同。
用 `APPLOAD` 載入，或把檔案拖進 AutoCAD 視窗。

## 指令

| 指令 | 功能 |
|---|---|
| `AUTODIM` | 逐段標註：直線段 → 對齊尺寸（自動放外側）、弧 → 半徑、圓 → 直徑，可加總尺寸 |
| `ADIMTOTAL` | 只加整體水平 + 垂直總尺寸 |
| `ACLIST` | **設計意圖解讀**：把草圖分解成設計概念，依概念上色 (REDRAW 清除)，輸出 DSL 程式與模組化程度 |
| `ACDIM` | **依設計概念標註**：每個概念只標它的參數，重複的實例合併 |
| `ACCOMPLETE` | **以概念自動補全**：補上缺一邊的矩形、缺一端的長槽孔（畫在紅色圖層 `AC_COMPLETION`） |
| `ACMODEL` | 用**論文作者的預訓練模型**（外部 Python）解讀草圖，依模型的概念上色，並和規則版比對 |
| `ACEXPORT` / `ACIMPORT` | 同上，分成匯出 / 讀回兩步，中間手動執行 Python |

預訓練模型的安裝與使用見 [`bridge/README.md`](bridge/README.md)。橋接程式也能直接讀寫 DXF，不開 AutoCAD 就能跑。

## 與論文的對應

Yuezhi Yang, Hao Pan, *Discovering Design Concepts for CAD Sketches*, NeurIPS 2022
（[論文](https://arxiv.org/abs/2210.14451)、[程式碼](https://github.com/yyuezhi/SketchConcept)）

| 論文 | 本程式 |
|---|---|
| L0 圖元 Line / Point / Circle / Arc | 由 LINE、LWPOLYLINE（拆成線段/弧段）、ARC、CIRCLE、POINT 取出 |
| L0 約束 (SketchGraphs 型別) | 由幾何推論：Coincident、Horizontal、Vertical、Parallel、Perpendicular、Tangent、Equal、Concentric |
| L1 概念 `T -> λ(args).{t_i, R_T}` | 明確寫出的概念庫，在約束圖上做子圖比對（見下表） |
| 草圖分解 `S -> {t_i}`, `R_S` | 每個圖元只屬於一個概念；跨概念的約束列為 `R_S` |
| Modularity 指標 (Sec. 6) | 完全落在單一概念內的約束比例 |
| 設計意圖解讀 (Sec. 6.1, Fig. 3) | `ACLIST`：依概念上色 + 輸出 Fig. 1(b) 格式的程式，另存成 `<圖名>_concepts.txt` |
| 概念是「參數化結構」(Sec. 3) | `ACDIM`：依概念參數標註 |
| 自動補全 (Sec. 6.2, Fig. 5) | `ACCOMPLETE`：以概念為單位補全 |

**不同之處**：論文用 transformer + 向量量化從 SketchGraphs（約 100 萬張草圖）**學出**概念庫。
`ACLIST`/`ACDIM`/`ACCOMPLETE` 用的是**人工寫定**的概念庫（不需安裝任何東西）；
`ACMODEL` 則在 AutoCAD 外用 Python 執行作者的預訓練模型（見 `bridge/`）。人工概念庫
挑選的概念仿照論文中學到的結果（矩形 Fig. 4、line-arcs/長槽孔 Fig. 1、對齊平行線 Fig. 3）。

### 概念庫

| 概念 | 結構 (成員 + 內部約束) | `ACDIM` 標註的參數 |
|---|---|---|
| `T_Rect` | 4 Line，相鄰 Coincident+Perpendicular，對邊 Parallel | 長、寬 |
| `T_Square` | T_Rect 且鄰邊 Equal | `□邊長` |
| `T_Slot` | 2 Line (Parallel, Equal) + 2 Arc，各弧與兩線 Tangent | 圓心距、槽寬 |
| `T_NGon` | 閉合直線環，等長且頂點共圓 | `n×邊長` |
| `T_Profile` | 其他閉合的線/弧環 | 每段直線（放外側），弧併入半徑群組 |
| `T_ParallelPair` | 2 Line 平行、兩端對齊 | 長度、間距 |
| `T_Fillet` | Arc 與直線 Tangent（直線經由引數連到外部） | 併入半徑群組 `n×R` |
| `T_Concentric` | 同心圓 | 各直徑 + 定位 |
| `T_HolePattern` | 等徑圓 | `n×Ø`；等距排成一直線時加 `(n-1)×節距`；定位 |

跨概念參照：孔/同心圓位於水平矩形內時，從最近的矩形角標出水平與垂直定位尺寸。

## 測試

沒有 AutoCAD 也能測試邏輯：`tests/minilisp.py` 是一個迷你 AutoLISP 直譯器，並模擬 AutoCAD ActiveX 物件。

```
python3 tests/test_autodim.py        # 35 個情境：概念偵測、標註、補全、DSL 輸出
python3 tests/parencheck.py autodim.lsp
SKETCHCONCEPT_REPO=... SKETCHCONCEPT_PYTHON=... python3 tests/test_bridge.py   # 匯出 → 作者網路 → 讀回
```

模擬環境不等於真正的 AutoCAD，請先在測試圖上試用。

## 限制
- 只處理 2D、世界座標。
- 約束是由幾何推論的（AutoCAD 一般圖面沒有存約束），容差為圖面大小的 1e-7。
- 概念庫是固定的，不會從你的圖學習新概念。

## Python 版：畫圖時自動標註（`autocad_auto_dim.py`）

需求：Windows + 完整版 AutoCAD（LT 不支援）+ `pip install comtypes`。先開 AutoCAD 再執行。

| 指令 | 功能 |
|---|---|
| `python autocad_auto_dim.py` | 監看目前圖面，新畫的物件自動標註 |
| `python autocad_auto_dim.py --all` | 目前圖面既有物件也一起標註 |
| `python autocad_auto_dim.py 圖檔.dwg` | 開啟圖檔 → 全部標註 → 另存 `圖檔_標註.dwg` → 繼續監看 |
| `python autocad_auto_dim.py 圖檔.dwg --once` | 同上，標完就結束（可一次給多個檔案） |

標註內容：線 → 長度、相接兩線 → 角度、圓 → 直徑 + 中心線、弧 → 半徑 + 中心線、點 → X/Y 座標、聚合線 → 每段長度與轉角角度、立體 (3D 實體/曲面/網格) → 外框長寬高（圓柱、球、圓錐標 Ø）。
字高預設用標註型式的標準字高 (DIMTXT)，只有大於 200 的物件才等比例放大；`--text 數字` 可固定字高。
雙擊 `start_autodim.bat`（等同 `--all`）：每開一張圖就自動把整張圖標好；已有自動標註的圖會先刪掉舊的再重標，之後縮放、修改都會跟著更新。
監看模式下，刪除物件會一併刪除它的標註與中心線，修改物件（移動、拉伸、改半徑…）會重新標註。
**工程圖式（三視圖）**：`python autocad_auto_dim.py --views`，或在 AutoCAD 輸入 `ADVIEWS`（需載入 `autodim_toggle.lsp`、Python 在背景執行）。先清掉之前的自動標註，再每個視圖：孔中心串連位置尺寸（下方水平、左方垂直）、相同直徑只標一次寫成 `6XØ7`、相同圓角只標一次 `R8`、主圓心長中心線、各孔十字中心線；預設不標每段線長（`VIEW_SEGMENTS`）。
會建立圖層 `AUTO_DIM`（標註）、`中心線`（CENTER 線型）、`虛線`（HIDDEN 線型，設為目前圖層即可畫虛線）。
其他參數：`--now`（畫一段標一段）、`--no-save`、`-v`（除錯訊息）。設定值在檔案開頭。

**開關與組合件**
- 暫停/恢復：`APPLOAD` 載入 `autodim_toggle.lsp`，輸入 `ADOFF` 暫停、`ADON` 恢復、`ADSW` 切換（存在圖檔的 `USERI5`）；或在 Python 視窗按 `P`。暫停時畫的東西恢復後不會補標。
- 重疊的線、同位置同大小的圓只標一次（`DEDUPE`）。
- 圖層名稱以 `NODIM` 開頭，或列在 `SKIP_LAYERS` 的圖層不標註；組合件可把已標好的零件放這類圖層。
