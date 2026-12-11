<div align="center">

# SemiGem-Sim

**半導體設備狀態機與 SECS/GEM 通訊模擬平台**
*SEMI E30 GEM · E5 SECS-II · E37 HSMS — Equipment & Host Simulator in the Browser*

**🔗 線上 Demo：<https://semigem-sim.onrender.com>**　<sub>（Render 免費方案，閒置後首次開啟約需 30–60 秒喚醒）</sub>

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-asyncio-009688?logo=fastapi&logoColor=white)
![Vue](https://img.shields.io/badge/Vue-3%20%2B%20TypeScript-42b883?logo=vuedotjs&logoColor=white)
![Tailwind](https://img.shields.io/badge/Tailwind-v4-38BDF8?logo=tailwindcss&logoColor=white)
![ECharts](https://img.shields.io/badge/ECharts-5-AA344D)
[![CI](https://github.com/Wayne930105/SemiGem-Sim/actions/workflows/ci.yml/badge.svg)](https://github.com/Wayne930105/SemiGem-Sim/actions/workflows/ci.yml)
![.NET](https://img.shields.io/badge/.NET%2010-C%23%20core-512BD4?logo=dotnet&logoColor=white)

</div>

SemiGem-Sim 把一台「虛擬蝕刻機台」與一套「虛擬 EAP/MES Host」放進瀏覽器裡。
不需要安裝任何 SECS 工具，打開網頁就能親手操作 **S1F13 建立通訊 → ON-LINE REMOTE → S2F41 PP-SELECT / START → S6F11 事件上報 → S5F1 警報 → Interlock 復歸** 的完整雙向交握，並在右側的封包分析器逐筆檢視 SML、欄位說明與 HSMS 原始 Hex。

> 本專案是半導體設備軟體工程師求職作品集。重點不在畫面，而在 **狀態機嚴謹度、SEMI 標準還原度、Interlock 防呆邏輯與非同步併發安全**。

![劇本 04：過溫警報與 Interlock 復歸](docs/demo-overtemp-interlock.gif)

<sub>▲ 劇本 04 實機錄製：生產中注入加熱器 SSR 短路 → S5F1 ALID 1001 上報、Process 進入 ALARM、Heater Interlock 開路 → Host 再下 START 被 HCACK=2 拒絕 → 立即 Alarm Reset 被攔截（446°C 尚未降至 420°C 安全值）→ 冷卻後復歸成功、回到 IDLE。</sub>

---

## 目錄

- [快速開始](#快速開始)
- [面試官 3 分鐘導覽](#面試官-3-分鐘導覽)
- [系統架構](#系統架構)
- [SEMI E30 狀態模型](#semi-e30-狀態模型)
- [SEMI E5 / E37 實作重點](#semi-e5--e37-實作重點)
- [Interlock 防呆矩陣](#interlock-防呆矩陣)
- [GEM 資料字典](#gem-資料字典)
- [併發安全設計 (Async-safety)](#併發安全設計-async-safety)
- [技術亮點](#技術亮點)
- [C# / .NET 核心函式庫](#c--net-核心函式庫)
- [專案目錄結構](#專案目錄結構)
- [測試](#測試)
- [部署](#部署)
- [設計取捨與已知限制](#設計取捨與已知限制)

---

## 快速開始

### 方式 A：Docker（一行啟動，前後端合一）

```bash
docker build -t semigem-sim .
docker run --rm -p 8000:8000 semigem-sim
# 開啟 http://localhost:8000
```

### 方式 B：本機開發

```bash
# 後端：FastAPI 模擬引擎 (http://127.0.0.1:8000)
cd backend
python -m venv .venv
.venv/Scripts/activate            # macOS / Linux：source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn semigem.main:app --reload --port 8000

# 前端：Vite Dev Server (http://localhost:5173，/ws 自動代理到 :8000)
cd frontend
npm install
npm run dev
```

執行 `npm run build` 後，FastAPI 會自動把 `frontend/dist` 當成靜態網站提供，只需開一個埠。

---

## 面試官 3 分鐘導覽

| 步驟 | 操作（左欄） | 觀察重點 |
|---|---|---|
| ① | 開頁即可看到 HSMS `Select.req/rsp` → 設備自動送 `S1F13` → Host 回 `S1F14 COMMACK=0` | Communication 狀態圖由 `WAIT CRA` 亮到 `COMMUNICATING` |
| ② | **01 標準上線與自動生產流程** | Control：`EQUIPMENT OFF-LINE → ATTEMPT ON-LINE (S1F1) → ONLINE REMOTE`；Process：`IDLE → SETUP → EXECUTING → IDLE`；溫度/壓力曲線即時變化；`S2F42 HCACK=4` 後由 `S6F11 ProcessCompleted` 回報完成 |
| ③ | **02 動態綁定 CEID/RPTID** | `S2F33` 定義報告、`S2F35` 連結、`S2F37` 啟用；刻意送出錯誤得到 `DRACK=3/4`、`LRACK=4`；點選 `S6F11` 封包 → 「欄位解析」可看到事件瞬間的 VID 快照 |
| ④ | **03 LOCAL 模式拒絕遠端指令** | ONLINE-LOCAL 時 `S2F41 START → HCACK=2`；`PPID=NOT_EXIST → HCACK=3 / CPACK=2`；未知指令 → `HCACK=1` |
| ⑤ | **04 過溫警報與 Interlock 復歸** | 生產中注入過溫 → `S5F1 ALCD=0x82` → Process `ALARM`、Heater Interlock 開路 → Host START 被拒 → **Alarm Reset 被攔截（溫度未降至安全值）** → 冷卻後 Reset 成功 → `S5F1 ALCD=0x02` |
| ⑥ | **05 HSMS 斷線與自動重連** | `NOT CONNECTED` → Communication 退回 `WAIT DELAY`，依 ECID 2001 週期重試；Host 依 T5 重新 TCP 連線、Select；Control State 仍保持 ONLINE（兩個模型相互獨立） |
| ⑦ | **Custom SML** 下拉選單 | `S1F99` → 設備回 `S9F5`；`S7F1` → `S9F3`；結構錯誤 → `S9F7`；開啟「Host 無回應」後設備端 T3 逾時並補送 `S9F9` |

右欄可切換 **EVENT & INTERLOCK LOG**，所有被攔截的操作都會以 ⛔ 標示並寫出「為什麼被拒絕」。封包可匯出 `.sml` / `.log`。

---

## 系統架構

```mermaid
flowchart LR
    subgraph Browser["瀏覽器 · Vue 3 + TS + Tailwind（UI 呈現層）"]
        direction TB
        HC["Host / EAP 控制台<br/>劇本 · 故障注入"]
        SD["狀態轉移圖 (SVG)<br/>腔體儀表 (ECharts)<br/>SVID/ECID/CEID/ALID 表"]
        PA["HSMS / SML 封包分析器<br/>Event & Interlock Log"]
    end

    Browser <== "WebSocket /ws<br/>JSON：command ↔ state(4Hz) / packet / log / transition" ==> WS

    subgraph Server["FastAPI + asyncio（每條 WS 連線 = 一個獨立 Session）"]
        WS["SimulationSession<br/>指令路由 · 事件匯流排"]
        subgraph Host["Virtual Host (EAP)"]
            VH["自動回覆 S1F14 / S1F2 / S5F2 / S6F12<br/>UI 指令 → SECS-II 組包<br/>Scenario Runner"]
        end
        subgraph GEM["GEM 業務邏輯層"]
            direction TB
            SM["E30 狀態機 ×3<br/>Communication · Control · Process"]
            DISP["訊息 Dispatcher<br/>Comm Gate → Control Gate → Handler"]
            RPT["ReportManager<br/>S2F33/35/37 → S6F11"]
            ALM["Alarm / Interlock<br/>S5F1 · 復歸條件"]
            OUT[("Outbox Queue<br/>S5F1 / S6F11 序列上報")]
        end
        subgraph COMM["HSMS 通訊層"]
            LINK["SimulatedHsmsLink<br/>E37 Header · T3/T5 · Select/Linktest"]
            CODEC["E5 SECS-II Codec<br/>Item encode/decode · SML"]
        end
        subgraph HAL["硬體抽象層 (HAL)"]
            CH["ChamberHAL<br/>溫度/真空一階模型 · 故障注入"]
        end
    end

    WS --> VH
    WS --> SM
    VH <-->|"Primary / Secondary"| LINK
    LINK <-->|"真實二進位 Frame"| CODEC
    LINK <--> DISP
    DISP --> SM
    DISP --> RPT
    SM --> ALM
    ALM --> OUT
    RPT --> OUT
    OUT --> LINK
    SM <-->|"致動命令 / 感測值"| CH
```

**分層原則**

| 層 | 模組 | 只依賴 |
|---|---|---|
| UI 呈現層 | `frontend/src` | WebSocket JSON 協定 |
| GEM 業務邏輯層 | `semigem/gem` | HSMS 介面 (`send` / `on_message`)、HAL 介面 |
| HSMS 通訊層 | `semigem/hsms`、`semigem/secs` | 無（純協定） |
| 硬體抽象層 | `semigem/hal` | 無 |

GEM 層完全不知道底下是「記憶體內虛擬線路」或「真實 TCP Socket」，也不知道腔體是模擬器或 PLC —— 兩者都可替換。

---

## SEMI E30 狀態模型

所有狀態機皆為 **表驅動 (Table-driven)**：合法轉移逐條列在 `(來源狀態, trigger) → 目標狀態` 表中，表外的任何轉移都會拋出 `TransitionError` 並附上「目前狀態允許哪些 trigger」，不存在任何隱性跳轉。實作見 [`backend/semigem/gem/state_machines.py`](backend/semigem/gem/state_machines.py)。

### Communication State Model

```mermaid
stateDiagram-v2
    [*] --> DISABLED
    DISABLED --> ENABLED: 操作員 Enable
    ENABLED --> DISABLED: 操作員 Disable
    state ENABLED {
        state NOT_COMMUNICATING {
            WAIT_CRA --> WAIT_DELAY: T3 逾時 / COMMACK≠0 / 線路中斷
            WAIT_DELAY --> WAIT_CRA: EstablishCommTimeout 到期 → 重送 S1F13
        }
        [*] --> WAIT_CRA: 送出 S1F13
        WAIT_CRA --> COMMUNICATING: 收到 S1F14 COMMACK=0
        NOT_COMMUNICATING --> COMMUNICATING: Host S1F13 → 回 COMMACK=0
        COMMUNICATING --> WAIT_DELAY: HSMS 斷線
    }
```

### Control State Model

```mermaid
stateDiagram-v2
    [*] --> EQUIPMENT_OFFLINE
    state OFFLINE {
        EQUIPMENT_OFFLINE --> ATTEMPT_ONLINE: 操作員 ON-LINE → 送 S1F1
        ATTEMPT_ONLINE --> EQUIPMENT_OFFLINE: S1F0 / T3 逾時
        HOST_OFFLINE
    }
    state ONLINE {
        LOCAL --> REMOTE: 旋鈕 REMOTE
        REMOTE --> LOCAL: 旋鈕 LOCAL
    }
    ATTEMPT_ONLINE --> ONLINE: 收到 S1F2（依旋鈕進 LOCAL/REMOTE）
    ONLINE --> HOST_OFFLINE: Host S1F15 (OFLACK=0)
    HOST_OFFLINE --> ONLINE: Host S1F17 (ONLACK=0)
    ONLINE --> EQUIPMENT_OFFLINE: 操作員 OFF-LINE
    HOST_OFFLINE --> EQUIPMENT_OFFLINE: 操作員 OFF-LINE
```

### Equipment Process State Model

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> SETUP: S2F41 START (HCACK=4)
    SETUP --> EXECUTING: 溫度±3°C 且 壓力≤1.2×SP
    EXECUTING --> IDLE: 倒數完成 → CEID ProcessCompleted
    SETUP --> PAUSED: PAUSE
    EXECUTING --> PAUSED: PAUSE
    PAUSED --> SETUP: RESUME（回到暫停前狀態）
    PAUSED --> EXECUTING: RESUME
    SETUP --> IDLE: STOP
    EXECUTING --> IDLE: STOP
    PAUSED --> IDLE: STOP
    SETUP --> ABORTING: ABORT
    EXECUTING --> ABORTING: ABORT
    PAUSED --> ABORTING: ABORT
    ABORTING --> IDLE: 破真空完成 → CEID ProcessAborted
    IDLE --> ALARM: 重大警報
    SETUP --> ALARM: 重大警報（晶圓報廢）
    EXECUTING --> ALARM: 重大警報（晶圓報廢）
    PAUSED --> ALARM
    ABORTING --> ALARM
    ALARM --> IDLE: Alarm Reset（所有復歸條件成立）
```

---

## SEMI E5 / E37 實作重點

### E5 SECS-II Codec
- `Item` 為不可變物件，支援 `L / A / B / BOOLEAN / I1~I8 / U1~U8 / F4 / F8`，**完整實作 Format Byte、1~3 bytes 長度欄位與 Big-Endian 編碼**。
- 每一則訊息都會「真的」編成 HSMS Frame 再解碼後才交給對方，Codec 錯誤會直接讓整合測試失敗。
- 內建 **SML Parser**，Host 控制台可直接輸入任意 SML 送出（包含錯誤格式，用來測試設備端 S9Fx）。

### 支援訊息與回覆碼

| 訊息 | 方向 | 說明 / 回覆碼邏輯 |
|---|---|---|
| S1F1 / F2 | H↔E | Are You There；ATTEMPT ON-LINE 時由設備發送 |
| S1F3 / F4、S1F11 / F12 | H→E | 狀態變數查詢 / Namelist；未知 SVID 回零長度項目 |
| S1F13 / F14 | H↔E | **COMMACK** 0=Accepted / 1=Denied（Communication DISABLED） |
| S1F15 / F16 | H→E | **OFLACK** 0 → HOST OFF-LINE |
| S1F17 / F18 | H→E | **ONLACK** 0=Accepted / 1=Not Allowed（EQUIPMENT OFF-LINE）/ 2=Already ON-LINE |
| S2F13 / F14、S2F29 / F30 | H→E | Equipment Constant 查詢 / Namelist（含 min/max/default） |
| S2F15 / F16 | H→E | **EAC** 0=OK / 1=ECID 不存在 / 2=Busy（製程中改溫度）/ 3=超出範圍或違反交叉 Interlock |
| S2F33 / F34 | H→E | **DRACK** 0 / 2 格式錯 / 3 RPTID 已定義 / 4 VID 不存在；`L,0` 刪除全部；`VID L,0` 刪除單一報告並自動解除連結 |
| S2F35 / F36 | H→E | **LRACK** 0 / 3 CEID 已連結 / 4 CEID 不存在 / 5 RPTID 不存在；`RPTID L,0` 解除連結 |
| S2F37 / F38 | H→E | **ERACK** 0 / 1；`CEID L,0` 代表全部 |
| S2F41 / F42 | H→E | **HCACK** 0 OK / 1 Invalid Command / 2 Cannot Perform Now / 3 Parameter Invalid / 4 Accepted-完成後以事件回報 / 5 Already in Condition；逐參數回 **CPACK** 1 名稱不存在 / 2 值不合法 / 3 格式不合法 |
| S5F1 / F2 | E→H | **ALCD** bit8=Set/Clear，bit1-7=類別（1 人員安全、2 設備安全、4 參數錯誤） |
| S5F3 / F4、S5F5 / F6 | H→E | 警報啟用/停用、警報清單 |
| S6F11 / F12 | E→H | 依 S2F33/35/37 動態組包，**VID 值為事件觸發當下的快照** |
| S9F3 / F5 / F7 / F9 | E→H | 未知 Stream / Function、Illegal Data、T3 Transaction Timeout（附 MHEAD / SHEAD） |
| SxF0 | E→H | E30 規定：NOT COMMUNICATING 或 OFF-LINE 時以 Abort 拒絕 |

### E37 HSMS
- 10-byte Header：`SessionID | W-bit+Stream | Function | PType | SType | SystemBytes`，分析器的 **HEX** 分頁可直接驗證。
- Control Message：`Select.req/rsp`、`Linktest.req/rsp`（週期心跳）。
- 計時器：**T3** Reply Timeout（Demo 縮短為 5s）、**T5** Connect Separation、Linktest 週期。
- System Bytes 由兩端各自遞增（Host `0x0001xxxx`、Equipment `0x8000xxxx`），以 `(發送端, SystemBytes)` 配對 Transaction 並量測 RTT；逾時後的遲到回覆會被標記並丟棄。

---

## Interlock 防呆矩陣

| 動作 | 攔截條件 | 結果 |
|---|---|---|
| 任何 Host 訊息（S1F13 除外） | Communication ≠ COMMUNICATING | `SxF0` |
| 任何 Host 訊息（S1F13/S1F17 除外） | Control = OFF-LINE（三種子狀態） | `SxF0` |
| S2F41 任何指令 | Control ≠ ONLINE-REMOTE | `HCACK=2` |
| PP-SELECT | PPID 不存在 / 型別錯 / 製程非 IDLE / 已是該配方 | `HCACK=3 CPACK=2` / `CPACK=3` / `HCACK=2` / `HCACK=5` |
| START | 非 IDLE、未選配方、有 Active Alarm、EMO、Heater Interlock 開路、溫度 ≥ 上限-30°C | `HCACK=2`（原因寫入 Interlock Log，UI 即時顯示 START 前置條件） |
| RESUME | 仍有 Active Alarm | `HCACK=2` |
| S2F15 / 操作員改 EC | `TargetTempSetpoint > MaxTempAlarmLimit - 20`、製程中改溫度 | `EAC=3` / `EAC=2` |
| Alarm Reset | 1001：溫度未降至 `MaxTempAlarmLimit - 30`；1002：泵浦故障未排除；1003：EMO 未釋放 | 逐筆判斷，可部分解除；全部解除才 `ALARM → IDLE` |
| 過溫發生 | — | 硬體安全迴路切斷加熱器主電源（失控 SSR 一併斷電），重設前無法再加熱 |

---

## GEM 資料字典

| 類別 | ID | 名稱 | 格式 / 說明 |
|---|---|---|---|
| SVID | 1001 | Clock | A[16] `YYYYMMDDhhmmsscc` |
| SVID | 1002 | ControlState | U1：1 EqOffline · 2 AttemptOnline · 3 HostOffline · 4 OnlineLocal · 5 OnlineRemote |
| SVID | 1003 | ProcessState | U1：1 IDLE · 2 SETUP · 3 EXECUTING · 4 PAUSED · 5 ABORTING · 6 ALARM |
| SVID | 1004 / 1005 | ChamberTemp / ChamberPressure | F4（°C / Torr） |
| SVID | 1006 / 1007 | CurrentRecipe / ProcessedWaferCount | A / U4 |
| SVID | 1008 / 1009 | CommState / ProcessProgress | U1 |
| ECID | 2001 | EstablishCommTimeout | U2，S1F13 重送間隔（預設 5s） |
| ECID | 2002 | TargetTempSetpoint | F4，預設 350°C |
| ECID | 2003 | MaxTempAlarmLimit | F4，預設 450°C |
| ECID | 2004 | VacuumPumpTimeout | U2，SETUP 抽真空上限（預設 15s） |
| CEID | 3001 – 3009 | ControlStateChanged · ProcessStarted · ProcessCompleted · ProcessAborted · RecipeLoaded · ProcessStateChanged · ProcessStopped · AlarmSet · AlarmCleared | 預設除 ProcessStateChanged 外皆啟用 |
| ALID | 1001 | Chamber Over-Temperature | ALCD 類別 2（設備安全） |
| ALID | 1002 | Vacuum Pump Timeout | ALCD 類別 4（參數控制錯誤） |
| ALID | 1003 | Emergency Stop (EMO) Triggered | ALCD 類別 1（人員安全） |

配方：`ETCH_OXIDE_01`（0.05 Torr / 15s）、`CVD_SIN_02`（1.5 Torr / 20s）、`ASH_PR_03`（0.8 Torr / 10s）。

---

## 併發安全設計 (Async-safety)

設備同時存在 4 條會改變狀態的路徑：**Host 訊息處理、製程/物理 Tick、操作員面板、通訊建立背景任務**。設計原則：

1. **單一鎖序列化所有狀態轉移**：每條路徑都必須先取得 `GemEquipment.lock (asyncio.Lock)`。
2. **臨界區內絕不 await 網路 I/O**：需要等待回覆的 S5F1 / S6F11 在鎖內「快照」資料後放進 `Outbox Queue`，由獨立的 sender task 依序送出並等待 T3。避免「持鎖等 T3 數秒」讓整台設備卡死，也保證 **上報順序 = 事件發生順序**。
3. **Re-validate after await**：S1F13 / S1F1 背景任務在鎖外等待回覆，拿到結果重新取得鎖後，**先確認狀態仍是預期值** 才轉移（例如等待期間 Host 已先送 S1F13 建立通訊，或操作員已 Disable）。
4. **Entry Action 管理任務生命週期**：Communication State 進入 `WAIT_CRA` / `WAIT_DELAY` 時才啟動對應任務，離開時自動取消，不會殘留重複的重送計時器。

```mermaid
sequenceDiagram
    autonumber
    participant H as Virtual Host
    participant L as HSMS Link
    participant E as Equipment (lock)
    participant Q as Outbox / Sender
    H->>L: S2F41 W START (SB=0x00010012)
    L->>E: decode → on_message()
    activate E
    Note over E: Gate: COMMUNICATING ✓ ONLINE-REMOTE ✓<br/>Interlock: IDLE ✓ Recipe ✓ No Alarm ✓
    E->>E: process.fire("start") → SETUP
    E->>Q: 快照 VID → S6F11 ProcessStarted 入列
    E-->>L: S2F42 HCACK=4
    deactivate E
    L-->>H: S2F42（RTT 記錄）
    Q->>L: S6F11 W (SB=0x8000003A)
    L->>H: S6F11
    H-->>L: S6F12 ACKC6=0
    Note over E: Tick 迴圈（持鎖、無 I/O）<br/>SETUP 條件到位 → EXECUTING → 完成 → IDLE
    E->>Q: S6F11 ProcessCompleted 入列
```

---

## 技術亮點

- **標準還原度**：COMMACK / ONLACK / OFLACK / EAC / DRACK / LRACK / ERACK / HCACK / CPACK / ACKC5 / ACKC6 / ALCD 全部依 E5 定義回覆；E30 的 OFF-LINE 回 `SxF0`、T3 逾時補送 `S9F9`、未知訊息回 `S9F3/S9F5/S9F7` 都有實作。
- **Atomic 設定**：S2F33 / S2F35 / S2F15 採「先驗證整包、再一次套用」，任何一筆錯誤都不會留下半套設定。
- **事件快照語意**：S6F11 的 VID 值在事件發生瞬間於鎖內取得，而不是送出時才讀，符合 GEM 對事件資料的語意。
- **真實 Codec 路徑**：模擬線路仍走 E37 Header + E5 二進位編解碼，分析器顯示的 Hex 就是實際 Frame。
- **Session 隔離**：每個瀏覽器分頁擁有一台獨立的設備實例，公開部署時多位面試官同時操作互不干擾。
- **可觀測性**：每次狀態轉移、Interlock 攔截、警報、劇本步驟都即時推送到 UI，可匯出 `.sml` / `.log` 做離線分析。
- **HAL 可替換**：腔體模擬器以一階系統近似溫度/真空動態，並提供 SSR 失控、泵浦故障、EMO 三種故障注入；換成真實 IO 驅動不需動 GEM 層。

---

## C# / .NET 核心函式庫

設備端軟體在業界多以 C# / .NET 開發，因此協定核心另外提供一份 **C# 實作**（`dotnet/`），與 Python 版**逐位元組相容**：

| 模組 | 檔案 | 內容 |
|---|---|---|
| SEMI E5 | `Secs/SecsItem.cs` | 不可變 Item：14 種 Format 編解碼（`BinaryPrimitives` Big-Endian）、1~3 byte 長度欄位、巢狀深度與惡意長度防護、SML 輸出 |
| | `Secs/SecsMessage.cs` | `record`：S/F/W-bit/SystemBytes、`Reply()` 保留 System Bytes、`Abort()` 產生 SxF0 |
| | `Secs/SmlParser.cs` | SML 文字解析（`GeneratedRegex`），支援 `0x` / `0b` / `0o` 數值與範圍檢查 |
| SEMI E37 | `Hsms/HsmsCodec.cs` | 10-byte Header、Data / Control Frame、`TryReadFrame` 從 TCP 位元組流重組訊框 |
| SEMI E30 | `Gem/StateMachine.cs` | 泛型表驅動狀態機 `StateMachine<TState, TTrigger>`：非法轉移攔截、階層路徑、`Transitioned` 事件、執行緒安全 |
| | `Gem/GemStateModels.cs` | Communication / Control / Process 三套模型，轉移表與 Python 版一一對應 |

**跨語言 Golden Test**：`backend/tools/gen_golden_vectors.py` 以 Python 編碼器產生測試向量（SML + HSMS Frame Hex），C# 測試驗證「解碼 → 再編碼位元組一致」「SML 輸出一致」「解析 Python 的 SML 得到相同位元組」，確保兩套實作可以互通。

```bash
cd dotnet
dotnet test        # 78 passed（含 37 項跨語言 Golden Test、64 執行緒併發 Fire 測試）
```

---

## 專案目錄結構

```
FabEquip-GEM-Sim/
├── backend/
│   ├── semigem/
│   │   ├── main.py                  # FastAPI 進入點：/ws WebSocket、/api/health、靜態前端
│   │   ├── secs/                    # ── SEMI E5 ──
│   │   │   ├── items.py             #   SECS-II Item 編解碼、SML / 樹狀輸出
│   │   │   ├── message.py           #   SecsMessage（S/F/W-bit/SystemBytes、reply / abort）
│   │   │   ├── sml.py               #   SML 文字 Parser
│   │   │   └── catalog.py           #   訊息名稱、結構 Schema、Data Item 中文說明
│   │   ├── hsms/                    # ── SEMI E37 ──
│   │   │   ├── protocol.py          #   10-byte Header、Data / Control Frame
│   │   │   └── link.py              #   模擬 HSMS 連線：Select、Linktest、T3/T5、Transaction 配對
│   │   ├── gem/                     # ── SEMI E30 ──
│   │   │   ├── state_machines.py    #   表驅動狀態機 + Communication / Control / Process 模型
│   │   │   ├── equipment.py         #   設備核心：Dispatcher、Remote Command、Interlock、Alarm、Tick
│   │   │   ├── reports.py           #   動態事件報告 (S2F33/35/37 → S6F11)
│   │   │   └── dictionary.py        #   SVID / ECID / CEID / ALID / Recipe 資料字典
│   │   ├── hal/chamber.py           # 硬體抽象層：腔體溫度 / 真空物理模型與故障注入
│   │   ├── host/
│   │   │   ├── virtual_host.py      #   虛擬 EAP：自動回覆 + UI 指令組包
│   │   │   └── scenarios.py         #   5 個一鍵演示劇本
│   │   └── sim/session.py           # 每條 WS 連線一個 Session（Link + Equipment + Host）
│   ├── tests/                       # pytest：Codec、狀態機、整合流程
│   ├── tools/gen_golden_vectors.py  # 產生給 C# 測試用的跨語言測試向量
│   ├── requirements.txt
│   └── requirements-dev.txt
├── frontend/
│   ├── src/
│   │   ├── App.vue                  # 三欄式戰情室佈局
│   │   ├── composables/useSim.ts    # WebSocket Store（state / packet / log / transition）
│   │   ├── lib/diagrams.ts          # 三個狀態圖的 SVG 版面定義
│   │   └── components/
│   │       ├── HostConsole.vue      # Host 快捷指令、動態報告設定、Custom SML
│   │       ├── ScenarioFaultPanel.vue # 一鍵劇本、故障注入、Alarm Recovery
│   │       ├── StateDiagram.vue     # 狀態轉移圖（即時高亮狀態與轉移邊）
│   │       ├── ChamberPanel.vue     # 腔體儀表、指示燈、ECharts 趨勢圖
│   │       ├── OperatorPanel.vue    # 設備端操作面板 + START 前置條件
│   │       ├── DataTables.vue       # SVID / ECID(可編輯) / CEID·RPTID / ALID
│   │       ├── PacketAnalyzer.vue   # 封包分析器 + Event/Interlock Log + 匯出
│   │       └── SmlTree.vue          # SECS-II 樹狀欄位解析
│   └── vite.config.ts
├── dotnet/                          # C# / .NET 10 協定核心（與 Python 版位元組相容）
│   ├── src/SemiGem.Core/            #   Secs/（E5 Codec、SML）、Hsms/（E37 Frame）、Gem/（E30 狀態機）
│   └── tests/SemiGem.Core.Tests/    #   xUnit：Codec、Parser、HSMS、狀態機、跨語言 Golden Test
├── Dockerfile                       # 多階段建置：Node build → Python runtime
└── README.md
```

---

## 測試

```bash
cd backend
.venv/Scripts/python -m pytest -q     # 17 passed
```

| 測試檔 | 涵蓋 |
|---|---|
| `test_secs.py` | Item 巢狀編解碼、Format Byte / 長度欄位、截斷資料、HSMS Frame、SML Parser 正反例 |
| `test_state_machines.py` | 三個狀態模型的合法/非法轉移、ReportManager 的 Atomic 驗證與連帶解除連結 |
| `test_gem_flow.py` | 以加速時鐘跑完整流程：OFF-LINE 回 SxF0、ONLACK=1、HCACK 0/1/2/3/4、S6F11 內容、過溫 → Reset 攔截 → 復歸、斷線重連、S9F5 |

```bash
cd dotnet
dotnet test                            # 78 passed
```

| 測試檔 | 涵蓋 |
|---|---|
| `GoldenVectorTests.cs` | 以 Python 產生的 11 則訊息 + 4 則 Control Message 驗證 C# 位元組 / SML 完全一致 |
| `SecsItemTests.cs` | 長度欄位 1/2/3 bytes、Big-Endian、7 種畸形資料、巢狀深度上限、SML Parser 正反例、TCP 串流重組 |
| `StateMachineTests.cs` | 三套模型合法/非法轉移、ALARM 鎖定 START、各執行狀態皆可 ABORT、事件與歷史、64 執行緒同時 Start 只成功一次 |

---

## 部署

映像檔同時包含前端與後端，任何支援 Docker + WebSocket 的平台皆可部署：

| 平台 | 作法 |
|---|---|
| Render | Repo 內附 `render.yaml` Blueprint：[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Wayne930105/SemiGem-Sim)（Docker、免費方案、健康檢查 `/api/health`） |
| Fly.io | `fly launch`（偵測 Dockerfile）→ `fly deploy` |
| Hugging Face Spaces | 建立 Docker Space，`app_port: 8000` |

若前後端分開部署（例如前端放 GitHub Pages），建置前設定 `VITE_WS_URL=wss://your-backend/ws`。
可用環境變數 `SEMIGEM_MAX_SESSIONS`（預設 50）限制同時連線數。

---

## 設計取捨與已知限制

- **OFF-LINE 時的 S2F41**：需求文件希望以 HCACK 拒絕，但 E30 規定設備在 OFF-LINE 時對 S1F13 / S1F17 以外的 Primary 回 `SxF0`。本專案依 E30 實作：OFF-LINE → `S2F0`，ONLINE-LOCAL → `HCACK=2`。
- **HSMS 為記憶體內模擬線路**，不開真實 TCP 埠（雲端展示考量）；協定層 (Header / Codec / Transaction) 與真實實作一致，替換成 `asyncio.open_connection` 即可對接實體 Host。
- **未實作 Spooling (E30 §4.11)**：通訊中斷或 OFF-LINE 期間的事件只記錄於 Log 不保留重送。
- **計時器縮短**：T3=5s、EstablishCommTimeout=5s，方便現場展示；皆可透過 ECID / 參數調整。
- 範圍外（Roadmap）：S7 Process Program 上傳下載、S10 Terminal Services、E40 / E87 / E90 / E94（Process Job、Carrier、Substrate Tracking、Control Job）、真實 TCP HSMS-SS Passive Server。
