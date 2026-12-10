"""
一鍵演示劇本 (Quick Scenarios)
==============================
每個劇本都是一段 async 腳本，透過「真實的」Host 訊息與操作員面板 API 驅動設備，
不走任何後門 —— 面試官在封包分析器看到的就是完整的 SECS/GEM 交握過程。
"""
from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Awaitable, Callable

from ..gem.dictionary import CEID, ECID, SVID
from ..gem.equipment import OperationRejected
from ..gem.state_machines import CommState, ControlState, ProcessState, TransitionError
from .virtual_host import build_message

if TYPE_CHECKING:
    from ..sim.session import SimulationSession


class ScenarioAborted(Exception):
    pass


class ScenarioRunner:
    def __init__(self, session: "SimulationSession") -> None:
        self.s = session
        self.current: str | None = None
        self.step = ""
        self._task: asyncio.Task | None = None
        self.catalog: dict[str, tuple[str, str, Callable[[], Awaitable[None]]]] = {
            "standard_production": ("標準上線與自動生產流程",
                                    "S1F13 建立通訊 → ON-LINE REMOTE → PP-SELECT → START → 完工回報",
                                    self._standard_production),
            "dynamic_report": ("動態綁定 CEID/RPTID 事件上報",
                               "S2F33 定義報告 → S2F35 連結事件 → S2F37 啟用 → 觸發 S6F11（含錯誤碼示範）",
                               self._dynamic_report),
            "local_reject": ("LOCAL 模式拒絕遠端指令",
                             "切換 ONLINE-LOCAL 後送 START / PP-SELECT，驗證 HCACK=2 與參數錯誤 HCACK=3",
                             self._local_reject),
            "overtemp_interlock": ("過溫警報與 Interlock 復歸",
                                   "生產中注入過溫 → S5F1 → START 被鎖定 → Reset 被攔截 → 降溫後復歸",
                                   self._overtemp_interlock),
            "hsms_reconnect": ("HSMS 斷線與自動重連",
                               "拔線 → NOT COMMUNICATING → 週期重送 S1F13 → 恢復後重新建立通訊",
                               self._hsms_reconnect),
        }

    # ------------------------------------------------------------------ 控制
    def describe(self) -> list[dict]:
        return [{"id": k, "title": v[0], "desc": v[1]} for k, v in self.catalog.items()]

    def start(self, name: str) -> str:
        if name not in self.catalog:
            raise ValueError(f"未知劇本 {name}")
        if self._task and not self._task.done():
            raise ValueError(f"劇本「{self.catalog[self.current][0]}」執行中")
        self.current = name
        self._task = asyncio.create_task(self._run(name))
        return f"開始執行：{self.catalog[name][0]}"

    def cancel(self) -> str:
        if self._task and not self._task.done():
            self._task.cancel()
            return "劇本已中止"
        return "沒有執行中的劇本"

    async def _run(self, name: str) -> None:
        title, _, fn = self.catalog[name]
        self._log(f"▶ 劇本開始：{title}")
        try:
            await fn()
            self._log(f"✔ 劇本完成：{title}")
        except asyncio.CancelledError:
            self._log(f"■ 劇本被中止：{title}")
        except (ScenarioAborted, OperationRejected, TransitionError, ValueError) as exc:
            self._log(f"✖ 劇本失敗：{exc}", level="error")
        finally:
            self.current, self.step = None, ""

    # ------------------------------------------------------------------ 工具
    def _log(self, message: str, level: str = "scenario") -> None:
        self.s.emit("log", {"ts": time.time() * 1000, "level": level, "source": "scenario", "message": message})

    def _step(self, text: str) -> None:
        self.step = text
        self._log(f"  • {text}")

    async def _wait(self, predicate: Callable[[], bool], timeout: float, what: str) -> None:
        deadline = time.monotonic() + timeout
        while not predicate():
            if time.monotonic() > deadline:
                raise ScenarioAborted(f"等待逾時：{what}")
            await asyncio.sleep(0.1)

    async def _host(self, name: str, **params):
        reply = await self.s.host.send(build_message(name, params))
        await asyncio.sleep(0.6)  # 讓觀看者跟得上節奏
        return reply

    @property
    def eq(self):
        return self.s.equipment

    async def _ensure_online_remote(self) -> None:
        eq = self.eq
        if self.s.link.fault_disconnect:
            await self.s.set_fault("hsms_disconnect", False)
        self.s.host.mute = False
        await self._wait(lambda: self.s.link.state.value == "SELECTED", 15, "HSMS SELECTED")
        if eq.comm.state == CommState.DISABLED:
            self._step("操作員 Enable 通訊 → 設備送出 S1F13")
            await eq.op_comm_enable()
        if eq.comm.state != CommState.COMMUNICATING:
            self._step("Host 主動送 S1F13 Establish Communications")
            await self._host("S1F13")
        await self._wait(lambda: eq.comm.state == CommState.COMMUNICATING, 15, "COMMUNICATING")
        if not eq.remote_switch:
            await eq.op_set_remote(True)
        if eq.control.state == ControlState.HOST_OFFLINE:
            self._step("Host 送 S1F17 Request ON-LINE")
            await self._host("S1F17")
        elif eq.control.state == ControlState.EQUIPMENT_OFFLINE:
            self._step("操作員切換 ON-LINE → 設備送 S1F1，收到 S1F2 後進入 ONLINE")
            await eq.op_go_online()
        await self._wait(lambda: eq.control.state == ControlState.ONLINE_REMOTE, 10, "ONLINE-REMOTE")

    async def _ensure_idle(self) -> None:
        eq = self.eq
        if eq.process.state in (ProcessState.SETUP, ProcessState.EXECUTING, ProcessState.PAUSED):
            self._step("清場：送 STOP 結束進行中的製程")
            await self._host("S2F41", rcmd="STOP")
        if eq.process.state == ProcessState.ALARM:
            for f in ("pump_failure", "emo"):
                await eq.op_fault(f, False)
            self._step("清場：等待異常排除後 Alarm Reset")
            await self._wait(lambda: all(eq._alarm_clear_blocker(a) is None for a in eq.active_alarms), 60, "警報條件排除")
            await eq.op_alarm_reset()
        await self._wait(lambda: eq.process.state == ProcessState.IDLE, 10, "IDLE")

    # ------------------------------------------------------------------ 劇本 1
    async def _standard_production(self) -> None:
        await self._ensure_online_remote()
        await self._ensure_idle()
        self._step("S1F1 Are You There → 確認機台型號 / 軟體版本")
        await self._host("S1F1")
        self._step("S1F3 讀取目前狀態變數")
        await self._host("S1F3", svids=[SVID.CONTROL_STATE, SVID.PROCESS_STATE, SVID.CHAMBER_TEMP,
                                         SVID.CHAMBER_PRESSURE])
        self._step("S2F41 PP-SELECT PPID=ASH_PR_03")
        await self._host("S2F41", rcmd="PP-SELECT", params={"PPID": "ASH_PR_03"})
        count = self.eq.wafer_count
        self._step("S2F41 START → HCACK=4（非同步完成）")
        await self._host("S2F41", rcmd="START")
        self._step("等待 SETUP（抽真空 / 升溫）→ EXECUTING → ProcessCompleted")
        await self._wait(lambda: self.eq.wafer_count > count, 90, "ProcessCompleted")
        self._step("S1F3 確認 ProcessedWaferCount 已累加")
        await self._host("S1F3", svids=[SVID.PROCESSED_WAFER_COUNT, SVID.PROCESS_STATE])

    # ------------------------------------------------------------------ 劇本 2
    async def _dynamic_report(self) -> None:
        await self._ensure_online_remote()
        await self._ensure_idle()
        self._step("S2F37 先停用全部事件，S2F35 清除連結、S2F33 L,0 刪除全部報告定義")
        await self._host("S2F37", ceed=False, ceids=[])
        await self._host("S2F33", dataid=100, reports=[])
        self._step("S2F33 定義 RPTID 10 = [Clock, CurrentRecipe, ProcessState]、RPTID 20 = [ChamberTemp, ChamberPressure, WaferCount]")
        await self._host("S2F33", dataid=101, reports=[
            {"rptid": 10, "vids": [SVID.CLOCK, SVID.CURRENT_RECIPE, SVID.PROCESS_STATE]},
            {"rptid": 20, "vids": [SVID.CHAMBER_TEMP, SVID.CHAMBER_PRESSURE, SVID.PROCESSED_WAFER_COUNT]},
        ])
        self._step("錯誤示範：重複定義 RPTID 10 → DRACK=3；引用不存在 VID 9999 → DRACK=4")
        await self._host("S2F33", dataid=102, reports=[{"rptid": 10, "vids": [SVID.CLOCK]}])
        await self._host("S2F33", dataid=103, reports=[{"rptid": 30, "vids": [9999]}])
        self._step("S2F35 連結 RecipeLoaded→[10]、ProcessStarted→[10,20]、ProcessCompleted→[10,20]")
        await self._host("S2F35", dataid=104, links=[
            {"ceid": CEID.RECIPE_LOADED, "rptids": [10]},
            {"ceid": CEID.PROCESS_STARTED, "rptids": [10, 20]},
            {"ceid": CEID.PROCESS_COMPLETED, "rptids": [10, 20]},
        ])
        self._step("錯誤示範：連結不存在的 CEID 9999 → LRACK=4")
        await self._host("S2F35", dataid=105, links=[{"ceid": 9999, "rptids": [10]}])
        self._step("S2F37 啟用 3 個 CEID")
        await self._host("S2F37", ceed=True, ceids=[CEID.RECIPE_LOADED, CEID.PROCESS_STARTED, CEID.PROCESS_COMPLETED])
        recipe = "CVD_SIN_02" if self.eq.current_recipe != "CVD_SIN_02" else "ETCH_OXIDE_01"
        self._step(f"觸發事件：PP-SELECT {recipe} → 設備自動送出 S6F11 (CEID {int(CEID.RECIPE_LOADED)} + RPTID 10)")
        await self._host("S2F41", rcmd="PP-SELECT", params={"PPID": recipe})
        self._step("觀察右側封包分析器中 S6F11 的 VID 快照值")
        await asyncio.sleep(1.0)

    # ------------------------------------------------------------------ 劇本 3
    async def _local_reject(self) -> None:
        await self._ensure_online_remote()
        await self._ensure_idle()
        self._step("操作員將 LOCAL/REMOTE 旋鈕切到 LOCAL → ONLINE-LOCAL")
        await self.eq.op_set_remote(False)
        await asyncio.sleep(0.8)
        self._step("Host 送 S2F41 START → 預期 HCACK=2 Cannot Perform Now")
        await self._host("S2F41", rcmd="START")
        self._step("Host 送 S2F41 PP-SELECT → 預期 HCACK=2")
        await self._host("S2F41", rcmd="PP-SELECT", params={"PPID": "ETCH_OXIDE_01"})
        self._step("LOCAL 模式下讀取類訊息仍允許：S1F3 正常回覆")
        await self._host("S1F3", svids=[SVID.CONTROL_STATE])
        self._step("切回 REMOTE")
        await self.eq.op_set_remote(True)
        await asyncio.sleep(0.8)
        self._step("參數錯誤示範：PP-SELECT PPID=NOT_EXIST → HCACK=3 / CPACK=2")
        await self._host("S2F41", rcmd="PP-SELECT", params={"PPID": "NOT_EXIST"})
        self._step("未知指令示範：RCMD=EXPLODE → HCACK=1")
        await self._host("S2F41", rcmd="EXPLODE")
        self._step("狀態錯誤示範：IDLE 狀態下送 PAUSE → HCACK=2")
        await self._host("S2F41", rcmd="PAUSE")

    # ------------------------------------------------------------------ 劇本 4
    async def _overtemp_interlock(self) -> None:
        eq = self.eq
        await self._ensure_online_remote()
        await self._ensure_idle()
        if not eq.current_recipe:
            await self._host("S2F41", rcmd="PP-SELECT", params={"PPID": "ETCH_OXIDE_01"})
        self._step("S2F41 START 開始生產")
        await self._host("S2F41", rcmd="START")
        await self._wait(lambda: eq.process.state == ProcessState.EXECUTING, 40, "EXECUTING")
        await asyncio.sleep(2)
        self._step("故障注入：加熱器 SSR 短路 → 溫度飆升")
        await eq.op_fault("over_temp", True)
        await self._wait(lambda: eq.process.state == ProcessState.ALARM, 20, "ALARM")
        self._step("S5F1 ALID 1001 已上報；Process → ALARM；Heater Interlock 開路")
        await asyncio.sleep(1)
        self._step("Host 嘗試 START → 預期 HCACK=2（Interlock 鎖定）")
        await self._host("S2F41", rcmd="START")
        self._step("操作員立即按 Alarm Reset → 預期被攔截（溫度尚未降至安全區間）")
        try:
            await eq.op_alarm_reset()
        except OperationRejected as exc:
            self._log(f"    ↳ 攔截成功：{exc}")
        self._step("等待腔體自然冷卻至 MaxTempAlarmLimit - 30°C 以下…")
        await self._wait(lambda: eq._alarm_clear_blocker(1001) is None, 90, "降溫")
        self._step("再次 Alarm Reset → S5F1 (ALCD bit8=0) 解除，Process 復歸 IDLE")
        await eq.op_alarm_reset()

    # ------------------------------------------------------------------ 劇本 5
    async def _hsms_reconnect(self) -> None:
        eq = self.eq
        await self._ensure_online_remote()
        self._step("故障注入：拔除網路線 → HSMS NOT CONNECTED")
        await self.s.set_fault("hsms_disconnect", True)
        await self._wait(lambda: eq.comm.state != CommState.COMMUNICATING, 5, "NOT COMMUNICATING")
        timeout = eq.ec[ECID.ESTABLISH_COMM_TIMEOUT]
        self._step(f"Communication → NOT COMMUNICATING；設備每 {timeout:.0f}s (ECID 2001) 嘗試 S1F13，Host 每 T5 嘗試 TCP 重連")
        await asyncio.sleep(max(8.0, timeout * 1.8))
        self._step("恢復網路線")
        await self.s.set_fault("hsms_disconnect", False)
        self._step("HSMS Select 完成後，下一次 WAIT DELAY 到期即重送 S1F13 → COMMUNICATING")
        await self._wait(lambda: eq.comm.state == CommState.COMMUNICATING, timeout + 15, "COMMUNICATING")
        self._step("通訊恢復；Control State 保持 ONLINE（E30：通訊與控制為獨立狀態模型）")
