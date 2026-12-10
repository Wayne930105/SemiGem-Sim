"""
GEM 設備核心 (Equipment Engine)
================================

職責：把 E30 三個狀態機、E5 訊息處理、動態報告、警報管理與 HAL 腔體整合成一台「設備」。

併發模型 (Async-safety)
-----------------------
* 整個模擬跑在單一 asyncio event loop，所有會改變設備狀態的路徑：
      ① Host 訊息處理 (on_message)    ② 製程/物理 Tick 迴圈
      ③ 操作員面板動作 (op_*)          ④ 通訊建立/上線背景任務
  都必須先取得 `self.lock` (asyncio.Lock) 才能讀改寫狀態 → 狀態轉移被完全序列化。
* **臨界區內絕不 await 網路 I/O**：需要等待回覆的上報 (S5F1 / S6F11) 先在 lock 內「快照」資料，
  丟進 `_outbox` 佇列，由獨立的 sender task 依序送出並等待 T3。
  如此避免「持鎖等待 T3 (最長數秒)」造成整台設備卡死，也保證事件上報順序 = 事件發生順序。
* 背景任務 (S1F13 / S1F1) 在 lock 外等待回覆，拿到結果後重新取得 lock，
  並**再次確認狀態仍符合預期**（可能已被其他路徑改變，例如 Host 先送了 S1F13）才轉移。
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Callable

from ..hal.chamber import ChamberHAL
from ..hsms.link import LinkDown, LinkState, ReplyTimeout, SimulatedHsmsLink
from ..hsms.protocol import data_header
from ..secs.items import Fmt, Item, ItemFormatError
from ..secs.message import SecsMessage
from .dictionary import (ALARM_DEFS, ALID, CE_DEFAULT_ENABLED, CE_DEFS, CEID, EC_DEFS, ECID,
                         RECIPES, SV_DEFS, SVID)
from .reports import ReportManager
from .state_machines import (CommState, ControlState, ProcessState, StateMachine, TransitionError,
                             make_comm_sm, make_control_sm, make_process_sm)

Emit = Callable[[str, dict], None]

KNOWN_STREAMS = {1, 2, 5, 6, 9}
RUNNING = (ProcessState.SETUP, ProcessState.EXECUTING, ProcessState.PAUSED)
COMM_CODE = {CommState.DISABLED: 1, CommState.WAIT_CRA: 2, CommState.WAIT_DELAY: 3, CommState.COMMUNICATING: 4}


class OperationRejected(Exception):
    """操作被 Interlock 攔截（原因字串會回傳 UI）"""


@dataclass
class ProcessRuntime:
    setup_elapsed: float = 0.0
    exec_total: float = 0.0
    exec_remaining: float = 0.0
    abort_remaining: float = 0.0
    progress: float = 0.0


class GemEquipment:
    MDLN = "SGS-ETCH300"
    SOFTREV = "1.0.0"
    TICK = 0.2  # 物理 / 製程模擬步長 (s)

    def __init__(self, link: SimulatedHsmsLink, emit: Emit, speed: float = 1.0) -> None:
        self.link = link
        self.emit = emit
        self.speed = speed
        self.lock = asyncio.Lock()

        self.comm: StateMachine = make_comm_sm()
        self.control: StateMachine = make_control_sm()
        self.process: StateMachine = make_process_sm()
        for sm in (self.comm, self.control, self.process):
            sm.add_listener(self._on_transition)

        self.chamber = ChamberHAL()
        self.ec: dict[int, float] = {e: d.default for e, d in EC_DEFS.items()}
        self.remote_switch = True              # 操作面板上的 LOCAL / REMOTE 旋鈕
        self.current_recipe = ""
        self.wafer_count = 0
        self.rt = ProcessRuntime()
        self.active_alarms: dict[int, float] = {}
        self.alarm_enabled: set[int] = {int(a) for a in ALARM_DEFS}
        self.reports = ReportManager(CE_DEFS, CE_DEFAULT_ENABLED, self.vid_exists, self.vid_item)

        self._dataid = 0
        self._outbox: asyncio.Queue[SecsMessage] = asyncio.Queue()
        self._tasks: set[asyncio.Task] = set()
        self._comm_task: asyncio.Task | None = None

        self._handlers: dict[tuple[int, int], Callable[[SecsMessage], SecsMessage | None]] = {
            (1, 1): self._h_s1f1, (1, 3): self._h_s1f3, (1, 11): self._h_s1f11,
            (1, 15): self._h_s1f15, (1, 17): self._h_s1f17,
            (2, 13): self._h_s2f13, (2, 15): self._h_s2f15, (2, 29): self._h_s2f29,
            (2, 33): self._h_s2f33, (2, 35): self._h_s2f35, (2, 37): self._h_s2f37,
            (2, 41): self._h_s2f41,
            (5, 3): self._h_s5f3, (5, 5): self._h_s5f5,
        }
        self._rcmds = {
            "PP-SELECT": self._rcmd_pp_select, "START": self._rcmd_start, "PAUSE": self._rcmd_pause,
            "RESUME": self._rcmd_resume, "STOP": self._rcmd_stop, "ABORT": self._rcmd_abort,
        }
        link.attach("E", self)

    # =================================================================== 生命週期
    async def start(self) -> None:
        self._spawn(self._tick_loop())
        self._spawn(self._sender_loop())
        await self.op_comm_enable()

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _log(self, level: str, message: str, source: str = "equipment") -> None:
        self.emit("log", {"ts": time.time() * 1000, "level": level, "source": source, "message": message})

    def _interlock(self, message: str) -> None:
        self._log("interlock", message, source="interlock")

    # =================================================================== 狀態轉移監聽 (Entry Actions)
    def _on_transition(self, sm: StateMachine, src: str, dst: str, trigger: str) -> None:
        self.emit("transition", {"machine": sm.name, "from": src, "to": dst, "trigger": trigger,
                                 "ts": time.time() * 1000})
        self._log("state", f"[{sm.name}] {src} → {dst}  (trigger: {trigger})", source="state")
        if sm is self.comm:
            # Communication State 的 Entry Action：每個狀態負責啟動/停止自己的背景任務
            state = CommState(dst)
            if state == CommState.WAIT_CRA:
                self._set_comm_task(self._establish_comm())
            elif state == CommState.WAIT_DELAY:
                self._set_comm_task(self._wait_delay())
            else:
                self._set_comm_task(None)
        elif sm is self.control:
            self._trigger_event(CEID.CONTROL_STATE_CHANGED)
        elif sm is self.process:
            self._trigger_event(CEID.PROCESS_STATE_CHANGED)

    def _set_comm_task(self, coro) -> None:
        current = asyncio.current_task()
        if self._comm_task and not self._comm_task.done() and self._comm_task is not current:
            self._comm_task.cancel()
        self._comm_task = self._spawn(coro) if coro is not None else None

    # =================================================================== Communication State 背景任務
    async def _establish_comm(self) -> None:
        """WAIT CRA：送出 S1F13 並等待 S1F14（不持有 lock）"""
        msg = SecsMessage(1, 13, True, Item.L(Item.A(self.MDLN), Item.A(self.SOFTREV)),
                          note="Equipment-initiated Establish Communications")
        ok, why = False, ""
        try:
            reply = await self._send_primary(msg)
            if reply is not None and reply.function == 14:
                commack = reply.body[0].as_int()
                ok, why = commack == 0, f"COMMACK={commack}"
            else:
                why = f"收到 {reply.sf if reply else 'None'}"
        except (LinkDown, ReplyTimeout) as exc:
            why = str(exc)
        except ItemFormatError:
            why = "S1F14 格式錯誤"
        async with self.lock:
            if self.comm.state != CommState.WAIT_CRA:
                return  # 等待期間狀態已被改變（例如 Host 主動 S1F13 已建立通訊 / 操作員 Disable）
            if ok:
                self.comm.fire("cra_received")
            else:
                self._log("warn", f"S1F13 建立通訊失敗（{why}），"
                                  f"{self.ec[ECID.ESTABLISH_COMM_TIMEOUT]:.0f}s 後重送 (WAIT DELAY)")
                self.comm.fire("cra_failed")

    async def _wait_delay(self) -> None:
        await asyncio.sleep(self.ec[ECID.ESTABLISH_COMM_TIMEOUT])
        async with self.lock:
            if self.comm.state == CommState.WAIT_DELAY:
                self.comm.fire("delay_expired")

    async def on_link_state(self, state: LinkState) -> None:
        async with self.lock:
            if state != LinkState.SELECTED and self.comm.state == CommState.COMMUNICATING:
                self._log("error", "HSMS 連線中斷 → Communication State 退回 NOT COMMUNICATING")
                self.comm.fire("comm_failure")

    async def _send_primary(self, msg: SecsMessage) -> SecsMessage | None:
        """送出設備端 Primary；T3 逾時依 E5 規範補送 S9F9 Transaction Timer Timeout"""
        try:
            return await self.link.send("E", msg)
        except ReplyTimeout:
            shead = data_header(msg).pack()
            s9 = SecsMessage(9, 9, False, Item.B(*shead), note=f"T3 timeout on {msg.sf}")
            try:
                await self.link.send("E", s9)
            except LinkDown:
                pass
            raise

    # =================================================================== 上報 (S5F1 / S6F11)
    def _report_blocker(self) -> str | None:
        if self.comm.state != CommState.COMMUNICATING:
            return f"Communication State={self.comm.state.value}"
        if not ControlState(self.control.state).is_online:
            return f"Control State={self.control.state.value} (OFF-LINE 不上報)"
        return None

    def _trigger_event(self, ceid: int) -> None:
        """收集事件觸發點（必須在 lock 內呼叫，以確保 VID 快照與狀態一致）"""
        name = CE_DEFS[ceid][0]
        if not self.reports.is_enabled(ceid):
            return
        blocker = self._report_blocker()
        if blocker:
            self._log("debug", f"CEID {ceid} {name} 未上報：{blocker}（Spooling 未啟用）")
            return
        self._dataid += 1
        body = self.reports.build_event_body(self._dataid, ceid)
        rpts = self.reports.links.get(ceid, [])
        self._outbox.put_nowait(SecsMessage(6, 11, True, body,
                                            note=f"CEID {ceid} {name}  (RPTID: {rpts or '無連結'})"))

    def _queue_alarm_report(self, alid: int, is_set: bool) -> None:
        a = ALARM_DEFS[alid]
        if alid not in self.alarm_enabled:
            self._log("debug", f"ALID {alid} 已被 S5F3 停用，不送 S5F1")
            return
        blocker = self._report_blocker()
        if blocker:
            self._log("warn", f"S5F1 ALID {alid} 未上報：{blocker}")
            return
        alcd = (0x80 if is_set else 0x00) | a.category
        self._outbox.put_nowait(SecsMessage(
            5, 1, True, Item.L(Item.B(alcd), Item.U4(alid), Item.A(a.altx)),
            note=f"ALARM {'SET' if is_set else 'CLEARED'}  ALCD=0x{alcd:02X}", category="alarm"))

    async def _sender_loop(self) -> None:
        while True:
            msg = await self._outbox.get()
            try:
                reply = await self._send_primary(msg)
                if reply is not None and reply.function == 0:
                    self._log("warn", f"Host 以 {reply.sf} 拒絕 {msg.sf}")
            except (LinkDown, ReplyTimeout) as exc:
                self._log("error", f"{msg.sf} 上報失敗：{exc}")

    # =================================================================== 變數存取 (VID)
    def vid_exists(self, vid: int) -> bool:
        return vid in SV_DEFS or vid in EC_DEFS

    def _sv_value(self, vid: int):
        if vid == SVID.CLOCK:
            now = time.time()
            return time.strftime("%Y%m%d%H%M%S", time.localtime(now)) + f"{int(now * 100) % 100:02d}"
        return {
            SVID.CONTROL_STATE: ControlState(self.control.state).code,
            SVID.PROCESS_STATE: ProcessState(self.process.state).code,
            SVID.CHAMBER_TEMP: round(self.chamber.temp_reading, 2),
            SVID.CHAMBER_PRESSURE: self.chamber.pressure_reading,
            SVID.CURRENT_RECIPE: self.current_recipe,
            SVID.PROCESSED_WAFER_COUNT: self.wafer_count,
            SVID.COMM_STATE: COMM_CODE[self.comm.state],
            SVID.PROCESS_PROGRESS: int(self.rt.progress),
        }[vid]

    def vid_item(self, vid: int) -> Item:
        if vid in SV_DEFS:
            d, value = SV_DEFS[vid], self._sv_value(vid)
        elif vid in EC_DEFS:
            d, value = EC_DEFS[vid], self.ec[vid]
        else:
            return Item.L()  # E5：未知變數回傳零長度項目
        return Item.A(value) if d.fmt == Fmt.A else Item.num(d.fmt, value)

    # =================================================================== Host 訊息進入點
    async def on_message(self, msg: SecsMessage) -> SecsMessage | None:
        async with self.lock:
            return self._dispatch(msg)

    def _dispatch(self, msg: SecsMessage) -> SecsMessage | None:
        key = (msg.stream, msg.function)
        # ---- Gate 1：Communication State ----
        if key == (1, 13):
            return self._h_s1f13(msg)
        if self.comm.state != CommState.COMMUNICATING:
            self._interlock(f"{msg.sf} 拒絕：Communication State={self.comm.state.value}，須先完成 S1F13/S1F14")
            return msg.abort(note="NOT COMMUNICATING → 以 SxF0 中止 Transaction")
        # ---- Gate 2：Control State（E30：OFF-LINE 時僅回應 S1F13 / S1F17）----
        if not ControlState(self.control.state).is_online:
            if key == (1, 17):
                return self._h_s1f17(msg)
            self._interlock(f"{msg.sf} 拒絕：Control State={self.control.state.value} (OFF-LINE)，E30 規定回 SxF0")
            return msg.abort(note=f"Equipment OFF-LINE ({self.control.state.value}) → SxF0")
        # ---- Dispatch ----
        handler = self._handlers.get(key)
        if handler is None:
            s9f = 3 if msg.stream not in KNOWN_STREAMS else 5
            self._send_s9(s9f, msg, "Unrecognized Stream" if s9f == 3 else "Unrecognized Function")
            return None
        try:
            return handler(msg)
        except (ItemFormatError, AttributeError, TypeError, IndexError) as exc:
            self._send_s9(7, msg, f"Illegal Data：{exc}")
            return None

    def _send_s9(self, function: int, offending: SecsMessage, reason: str) -> None:
        mhead = data_header(offending).pack()
        s9 = SecsMessage(9, function, False, Item.B(*mhead), note=f"{offending.sf} → {reason}")
        self._log("error", f"送出 S9F{function}：{offending.sf} {reason}")
        self._spawn(self._safe_send(s9))

    async def _safe_send(self, msg: SecsMessage) -> None:
        try:
            await self.link.send("E", msg)
        except LinkDown:
            pass

    # =================================================================== Stream 1
    def _h_s1f13(self, msg: SecsMessage) -> SecsMessage:
        mdln = Item.L(Item.A(self.MDLN), Item.A(self.SOFTREV))
        if self.comm.state == CommState.DISABLED:
            self._interlock("S1F13 拒絕：Communication State=DISABLED（操作員尚未 Enable）")
            return msg.reply(Item.L(Item.B(1), mdln), note="COMMACK=1 Denied (DISABLED)", category="error")
        if self.comm.state != CommState.COMMUNICATING:
            self.comm.fire("host_cr_accepted")
        return msg.reply(Item.L(Item.B(0), mdln), note="COMMACK=0 Accepted")

    def _h_s1f1(self, msg: SecsMessage) -> SecsMessage:
        return msg.reply(Item.L(Item.A(self.MDLN), Item.A(self.SOFTREV)))

    def _h_s1f3(self, msg: SecsMessage) -> SecsMessage:
        svids = msg.body.as_int_list() if msg.body is not None else []
        svids = svids or list(SV_DEFS)
        return msg.reply(Item.L(*(self.vid_item(v) if v in SV_DEFS else Item.L() for v in svids)))

    def _h_s1f11(self, msg: SecsMessage) -> SecsMessage:
        svids = (msg.body.as_int_list() if msg.body is not None else []) or list(SV_DEFS)
        rows = []
        for v in svids:
            d = SV_DEFS.get(v)
            rows.append(Item.L(Item.U4(v), Item.A(d.name if d else ""), Item.A(d.units if d else "")))
        return msg.reply(Item.L(*rows))

    def _h_s1f15(self, msg: SecsMessage) -> SecsMessage:
        self.control.fire("host_offline")
        return msg.reply(Item.B(0), note="OFLACK=0 → HOST OFF-LINE")

    def _h_s1f17(self, msg: SecsMessage) -> SecsMessage:
        state = ControlState(self.control.state)
        if state.is_online:
            return msg.reply(Item.B(2), note="ONLACK=2 Already ON-LINE")
        if state != ControlState.HOST_OFFLINE:
            self._interlock(f"S1F17 拒絕：{state.value} 由操作員控制，Host 無權要求上線")
            return msg.reply(Item.B(1), note=f"ONLACK=1 Not Allowed ({state.value})", category="error")
        self.control.fire("host_online_remote" if self.remote_switch else "host_online_local")
        return msg.reply(Item.B(0), note="ONLACK=0 Accepted")

    # =================================================================== Stream 2：EC
    def _h_s2f13(self, msg: SecsMessage) -> SecsMessage:
        ecids = (msg.body.as_int_list() if msg.body is not None else []) or list(EC_DEFS)
        return msg.reply(Item.L(*(self.vid_item(e) if e in EC_DEFS else Item.L() for e in ecids)))

    def _h_s2f15(self, msg: SecsMessage) -> SecsMessage:
        changes = {}
        for pair in msg.body.items:
            ecid_item, ecv_item = pair.expect_list(2)
            changes[ecid_item.as_int()] = ecv_item.as_number()
        eac, reason = self._validate_ec(changes)
        if eac:
            self._interlock(f"S2F15 拒絕 EAC={eac}：{reason}")
            return msg.reply(Item.B(eac), note=f"EAC={eac} {reason}", category="error")
        self._apply_ec(changes)
        return msg.reply(Item.B(0), note="EAC=0 OK")

    def _h_s2f29(self, msg: SecsMessage) -> SecsMessage:
        ecids = (msg.body.as_int_list() if msg.body is not None else []) or list(EC_DEFS)
        rows = []
        for e in ecids:
            d = EC_DEFS.get(e)
            if d is None:
                rows.append(Item.L(Item.U4(e), Item.A(""), Item.A(""), Item.A(""), Item.A(""), Item.A("")))
                continue
            mk = (lambda v: Item.num(d.fmt, v))
            rows.append(Item.L(Item.U4(e), Item.A(d.name), mk(d.minimum), mk(d.maximum), mk(d.default),
                               Item.A(d.units)))
        return msg.reply(Item.L(*rows))

    def _validate_ec(self, changes: dict[int, float]) -> tuple[int, str]:
        """回傳 (EAC, 原因)。EC 變更同樣是 all-or-nothing"""
        for ecid, value in changes.items():
            d = EC_DEFS.get(ecid)
            if d is None:
                return 1, f"ECID {ecid} 不存在"
            if not (d.minimum <= value <= d.maximum):
                return 3, f"{d.name}={value} 超出範圍 [{d.minimum}, {d.maximum}]"
        merged = {**self.ec, **changes}
        if merged[ECID.TARGET_TEMP_SETPOINT] > merged[ECID.MAX_TEMP_ALARM_LIMIT] - 20:
            return 3, "Interlock：TargetTempSetpoint 必須低於 MaxTempAlarmLimit - 20°C"
        if ECID.TARGET_TEMP_SETPOINT in changes and self.process.state in RUNNING:
            return 2, "製程進行中禁止變更溫度設定值 (Busy)"
        return 0, ""

    def _apply_ec(self, changes: dict[int, float]) -> None:
        for ecid, value in changes.items():
            d = EC_DEFS[ecid]
            self.ec[ecid] = float(value) if d.fmt in (Fmt.F4, Fmt.F8) else int(value)
            self._log("info", f"ECID {ecid} {d.name} ← {self.ec[ecid]}")

    # =================================================================== Stream 2：動態報告
    def _h_s2f33(self, msg: SecsMessage) -> SecsMessage:
        _dataid, defs = msg.body.expect_list(2)
        entries = []
        for d in defs.items:
            rptid, vids = d.expect_list(2)
            entries.append((rptid.as_int(), vids.as_int_list()))
        drack = self.reports.define(entries)
        notes = {0: "OK", 1: "Insufficient space", 2: "Invalid format", 3: "RPTID already defined",
                 4: "VID does not exist"}
        if drack:
            self._interlock(f"S2F33 拒絕 DRACK={drack} {notes[drack]}")
        return msg.reply(Item.B(drack), note=f"DRACK={drack} {notes[drack]}", category="error" if drack else None)

    def _h_s2f35(self, msg: SecsMessage) -> SecsMessage:
        _dataid, links = msg.body.expect_list(2)
        entries = []
        for d in links.items:
            ceid, rptids = d.expect_list(2)
            entries.append((ceid.as_int(), rptids.as_int_list()))
        lrack = self.reports.link(entries)
        notes = {0: "OK", 1: "Insufficient space", 2: "Invalid format", 3: "CEID already linked",
                 4: "CEID does not exist", 5: "RPTID does not exist"}
        if lrack:
            self._interlock(f"S2F35 拒絕 LRACK={lrack} {notes[lrack]}")
        return msg.reply(Item.B(lrack), note=f"LRACK={lrack} {notes[lrack]}", category="error" if lrack else None)

    def _h_s2f37(self, msg: SecsMessage) -> SecsMessage:
        ceed, ceids = msg.body.expect_list(2)
        erack = self.reports.enable(ceed.as_bool(), ceids.as_int_list())
        return msg.reply(Item.B(erack), note="ERACK=0 OK" if erack == 0 else "ERACK=1 CEID does not exist",
                         category="error" if erack else None)

    # =================================================================== Stream 2：Remote Command
    def _h_s2f41(self, msg: SecsMessage) -> SecsMessage:
        rcmd_item, params_item = msg.body.expect_list(2)
        rcmd = rcmd_item.text.strip().upper()
        params: dict[str, Item] = {}
        for p in params_item.items:
            name, value = p.expect_list(2)
            params[name.text.strip().upper()] = value

        def reply(hcack: int, cpacks: list[tuple[str, int]] | None = None, note: str = "") -> SecsMessage:
            body = Item.L(Item.B(hcack), Item.L(*(Item.L(Item.A(n), Item.B(c)) for n, c in (cpacks or []))))
            label = {0: "OK", 1: "Invalid Command", 2: "Cannot Perform Now", 3: "Parameter Invalid",
                     4: "Accepted, completion signaled later", 5: "Rejected, Already in Condition"}[hcack]
            return msg.reply(body, note=f"HCACK={hcack} {label}" + (f" — {note}" if note else ""),
                             category=None if hcack in (0, 4) else "error")

        # ---- Interlock #1：只有 ONLINE-REMOTE 才接受遠端控制 ----
        if self.control.state != ControlState.ONLINE_REMOTE:
            reason = f"Control State={self.control.state.value}，僅 ONLINE-REMOTE 接受遠端指令"
            self._interlock(f"S2F41 {rcmd} 拒絕：{reason}")
            return reply(2, note=reason)
        handler = self._rcmds.get(rcmd)
        if handler is None:
            self._interlock(f"S2F41 未知指令 RCMD='{rcmd}'")
            return reply(1, note=f"未知 RCMD '{rcmd}'")
        return handler(params, reply)

    @staticmethod
    def _unexpected_params(params: dict[str, Item], allowed: set[str]) -> list[tuple[str, int]]:
        return [(n, 1) for n in params if n not in allowed]

    def _rcmd_pp_select(self, params, reply) -> SecsMessage:
        bad = self._unexpected_params(params, {"PPID"})
        if bad:
            return reply(3, bad, "含有未定義參數")
        if "PPID" not in params:
            return reply(3, [("PPID", 2)], "缺少必要參數 PPID")
        if params["PPID"].fmt != Fmt.A:
            return reply(3, [("PPID", 3)], "PPID 必須為 <A>")
        ppid = params["PPID"].text
        if ppid not in RECIPES:
            self._interlock(f"PP-SELECT 拒絕：PPID '{ppid}' 不存在於配方庫")
            return reply(3, [("PPID", 2)], f"PPID '{ppid}' 不存在")
        if self.process.state != ProcessState.IDLE:
            reason = f"Process State={self.process.state.value}，僅 IDLE 可切換配方"
            self._interlock(f"PP-SELECT 拒絕：{reason}")
            return reply(2, note=reason)
        if ppid == self.current_recipe:
            return reply(5, note=f"{ppid} 已是目前配方")
        self.current_recipe = ppid
        self._log("info", f"Recipe {ppid} 載入完成")
        self._trigger_event(CEID.RECIPE_LOADED)
        return reply(0, note=f"Recipe {ppid} loaded")

    def start_interlocks(self) -> list[str]:
        """START 的所有前置條件；任何一條不成立即拒絕（設計為純函式，UI 也用它顯示「為何不能開始」）"""
        reasons = []
        if self.process.state != ProcessState.IDLE:
            reasons.append(f"Process State={self.process.state.value}（需為 IDLE）")
        if not self.current_recipe:
            reasons.append("尚未 PP-SELECT 選取配方")
        if self.active_alarms:
            reasons.append(f"存在未解除警報 ALID {sorted(self.active_alarms)}")
        if self.chamber.emo:
            reasons.append("EMO 緊急停止按下中")
        if self.chamber.heater_interlock:
            reasons.append("加熱器安全迴路 (Heater Interlock) 開路")
        if self.chamber.temp >= self.ec[ECID.MAX_TEMP_ALARM_LIMIT] - 30:
            reasons.append("腔體溫度高於安全啟動值")
        return reasons

    def _rcmd_start(self, params, reply) -> SecsMessage:
        bad = self._unexpected_params(params, set())
        if bad:
            return reply(3, bad, "START 不接受參數")
        reasons = self.start_interlocks()
        if reasons:
            self._interlock("START 被 Interlock 攔截：" + "；".join(reasons))
            return reply(2, note="；".join(reasons))
        self.process.fire("start")
        recipe = RECIPES[self.current_recipe]
        self.rt = ProcessRuntime(exec_total=recipe.duration, exec_remaining=recipe.duration)
        self._log("info", f"製程開始：{recipe.ppid} — 抽真空至 {recipe.pressure} Torr、"
                          f"升溫至 {self.ec[ECID.TARGET_TEMP_SETPOINT]}°C")
        self._trigger_event(CEID.PROCESS_STARTED)
        return reply(4, note="完成時以 S6F11 ProcessCompleted 回報")

    def _rcmd_pause(self, params, reply) -> SecsMessage:
        state = self.process.state
        if state == ProcessState.PAUSED:
            return reply(5, note="已處於 PAUSED")
        if state == ProcessState.SETUP:
            self.process.fire("pause")
        elif state == ProcessState.EXECUTING:
            self.process.fire("pause_exec")
        else:
            self._interlock(f"PAUSE 拒絕：Process State={state.value}")
            return reply(2, note=f"Process State={state.value} 無法暫停")
        return reply(0)

    def _rcmd_resume(self, params, reply) -> SecsMessage:
        state = self.process.state
        if state in (ProcessState.SETUP, ProcessState.EXECUTING):
            return reply(5, note="製程已在執行中")
        if state != ProcessState.PAUSED:
            self._interlock(f"RESUME 拒絕：Process State={state.value}")
            return reply(2, note=f"Process State={state.value} 無法恢復")
        if self.active_alarms:
            self._interlock("RESUME 拒絕：仍有未解除警報")
            return reply(2, note="仍有未解除警報")
        # 由轉移歷史判斷暫停前所在狀態（SETUP 或 EXECUTING）
        resumed_from = next(h.source for h in reversed(self.process.history) if h.dest == "PAUSED")
        self.process.fire("resume_exec" if resumed_from == "EXECUTING" else "resume_setup")
        return reply(0)

    def _rcmd_stop(self, params, reply) -> SecsMessage:
        if self.process.state not in RUNNING:
            self._interlock(f"STOP 拒絕：Process State={self.process.state.value}")
            return reply(2, note=f"Process State={self.process.state.value} 無製程可停止")
        self.process.fire("stop")
        self._log("info", "製程正常停止 (STOP)，晶圓未完成加工")
        self._trigger_event(CEID.PROCESS_STOPPED)
        return reply(0)

    def _rcmd_abort(self, params, reply) -> SecsMessage:
        if self.process.state not in RUNNING:
            self._interlock(f"ABORT 拒絕：Process State={self.process.state.value}")
            return reply(2, note=f"Process State={self.process.state.value} 無製程可中止")
        self.process.fire("abort")
        self.rt.abort_remaining = 3.0
        self._log("warn", "ABORT：關閉加熱器、緊急破真空中…")
        return reply(4, note="中止完成時以 S6F11 ProcessAborted 回報")

    # =================================================================== Stream 5：Alarm
    def _h_s5f3(self, msg: SecsMessage) -> SecsMessage:
        aled, alid = msg.body.expect_list(2)
        enable = bool(aled.as_int() & 0x80)
        targets = alid.as_int_list() or list(ALARM_DEFS)
        if any(a not in ALARM_DEFS for a in targets):
            return msg.reply(Item.B(1), note="ACKC5=1 ALID 不存在", category="error")
        for a in targets:
            (self.alarm_enabled.add if enable else self.alarm_enabled.discard)(a)
        return msg.reply(Item.B(0), note=f"ACKC5=0 ({'Enable' if enable else 'Disable'} {targets})")

    def _h_s5f5(self, msg: SecsMessage) -> SecsMessage:
        alids = (msg.body.as_int_list() if msg.body is not None else []) or list(ALARM_DEFS)
        rows = []
        for a in alids:
            d = ALARM_DEFS.get(a)
            if d is None:
                continue
            alcd = (0x80 if a in self.active_alarms else 0) | d.category
            rows.append(Item.L(Item.B(alcd), Item.U4(a), Item.A(d.altx)))
        return msg.reply(Item.L(*rows))

    def _set_alarm(self, alid: int, detail: str) -> None:
        alid = int(alid)  # 統一以純 int 儲存（避免 IntEnum repr 出現在訊息中）
        if alid in self.active_alarms:
            return
        self.active_alarms[alid] = time.time()
        a = ALARM_DEFS[alid]
        self._log("alarm", f"ALARM SET  ALID {alid} {a.altx} — {detail}", source="alarm")
        if alid == ALID.CHAMBER_OVER_TEMP:
            # 硬體安全迴路：切斷加熱器主電源接觸器（失控的 SSR 也一併被斷電）
            self.chamber.heater_interlock = True
            self.chamber.heater_runaway = False
            self._interlock("Heater Interlock 動作：加熱器主電源接觸器開路")
        self._queue_alarm_report(alid, is_set=True)
        prev = ProcessState(self.process.state)
        if prev != ProcessState.ALARM:
            self.process.fire("alarm")
            if prev in (*RUNNING, ProcessState.ABORTING):
                self._log("error", f"製程被警報中斷，晶圓 ({self.current_recipe}) 判定報廢")
                self._trigger_event(CEID.PROCESS_ABORTED)
        self._trigger_event(CEID.ALARM_SET)

    def _alarm_clear_blocker(self, alid: int) -> str | None:
        if alid == ALID.CHAMBER_OVER_TEMP:
            safe = self.ec[ECID.MAX_TEMP_ALARM_LIMIT] - 30
            if self.chamber.temp > safe:
                return f"ChamberTemp {self.chamber.temp:.1f}°C 尚未降至安全值 {safe:.1f}°C 以下"
        elif alid == ALID.VACUUM_PUMP_TIMEOUT:
            if self.chamber.pump_failure:
                return "真空泵浦故障尚未排除"
        elif alid == ALID.EMO_TRIGGERED:
            if self.chamber.emo:
                return "EMO 緊急停止按鈕仍處於按下狀態"
        return None

    # =================================================================== 物理 / 製程 Tick
    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(self.TICK / self.speed)
            async with self.lock:
                self._tick(self.TICK)

    def _apply_actuators(self) -> None:
        running = self.process.state in RUNNING
        recipe = RECIPES.get(self.current_recipe)
        self.chamber.heater_on = running
        self.chamber.pump_on = running
        self.chamber.heater_setpoint = self.ec[ECID.TARGET_TEMP_SETPOINT]
        self.chamber.pressure_setpoint = recipe.pressure if recipe else 0.5

    def _tick(self, dt: float) -> None:
        self._apply_actuators()
        self.chamber.step(dt)

        # ---- 警報條件偵測 ----
        if self.chamber.temp > self.ec[ECID.MAX_TEMP_ALARM_LIMIT]:
            self._set_alarm(ALID.CHAMBER_OVER_TEMP,
                            f"ChamberTemp {self.chamber.temp:.1f}°C > {self.ec[ECID.MAX_TEMP_ALARM_LIMIT]}°C")
        if self.chamber.emo:
            self._set_alarm(ALID.EMO_TRIGGERED, "EMO 按鈕被按下，所有致動器斷電")

        state = self.process.state
        recipe = RECIPES.get(self.current_recipe)
        if state == ProcessState.SETUP:
            self.rt.setup_elapsed += dt
            temp_ok, pressure_ok = self.chamber.at_setpoint()
            if temp_ok and pressure_ok:
                self.process.fire("setup_done")
                self._log("info", "腔體條件到位 (Temp/Pressure in spec) → 開始加工")
            elif not pressure_ok and self.rt.setup_elapsed > self.ec[ECID.VACUUM_PUMP_TIMEOUT]:
                self._set_alarm(ALID.VACUUM_PUMP_TIMEOUT,
                                f"{self.ec[ECID.VACUUM_PUMP_TIMEOUT]:.0f}s 內未達 {self.chamber.pressure_setpoint} Torr "
                                f"(目前 {self.chamber.pressure:.3g} Torr)")
        elif state == ProcessState.EXECUTING:
            if recipe and self.chamber.pressure > max(recipe.pressure * 10, 2.0):
                self._set_alarm(ALID.VACUUM_PUMP_TIMEOUT, f"加工中真空失效 ({self.chamber.pressure:.3g} Torr)")
                return
            self.rt.exec_remaining = max(0.0, self.rt.exec_remaining - dt)
            self.rt.progress = 100 * (1 - self.rt.exec_remaining / self.rt.exec_total) if self.rt.exec_total else 100
            if self.rt.exec_remaining <= 0:
                self.wafer_count += 1
                self.process.fire("complete")
                self._log("info", f"晶圓加工完成 ({self.current_recipe})，累計 {self.wafer_count} 片")
                self._trigger_event(CEID.PROCESS_COMPLETED)
        elif state == ProcessState.ABORTING:
            self.rt.abort_remaining -= dt
            if self.rt.abort_remaining <= 0:
                self.process.fire("abort_done")
                self._trigger_event(CEID.PROCESS_ABORTED)

    # =================================================================== 操作員面板 (Equipment-side)
    async def op_comm_enable(self) -> str:
        async with self.lock:
            self.comm.fire("enable")
        return "Communication ENABLED → 送出 S1F13"

    async def op_comm_disable(self) -> str:
        async with self.lock:
            self.comm.fire("disable")
        return "Communication DISABLED"

    async def op_go_online(self) -> str:
        async with self.lock:
            if self.control.state == ControlState.HOST_OFFLINE:
                raise OperationRejected("目前為 HOST OFF-LINE，需由 Host 送 S1F17 要求上線")
            self.control.fire("operator_online")
            self._spawn(self._attempt_online())
        return "ATTEMPT ON-LINE → 送出 S1F1"

    async def _attempt_online(self) -> None:
        ok, why = False, ""
        if self.comm.state != CommState.COMMUNICATING:
            why = "通訊尚未建立 (NOT COMMUNICATING)"
        else:
            try:
                reply = await self._send_primary(SecsMessage(1, 1, True, note="ATTEMPT ON-LINE"))
                ok = reply is not None and reply.function == 2
                why = "" if ok else f"Host 回覆 {reply.sf if reply else 'None'}"
            except (LinkDown, ReplyTimeout) as exc:
                why = str(exc)
        async with self.lock:
            if self.control.state != ControlState.ATTEMPT_ONLINE:
                return
            if ok:
                self.control.fire("s1f2_remote" if self.remote_switch else "s1f2_local")
            else:
                self._log("warn", f"ATTEMPT ON-LINE 失敗：{why} → 退回 EQUIPMENT OFF-LINE")
                self.control.fire("attempt_failed")

    async def op_go_offline(self) -> str:
        async with self.lock:
            self.control.fire("operator_offline")
        return "Control State → EQUIPMENT OFF-LINE"

    async def op_set_remote(self, remote: bool) -> str:
        async with self.lock:
            self.remote_switch = remote
            if remote and self.control.state == ControlState.ONLINE_LOCAL:
                self.control.fire("operator_remote")
            elif not remote and self.control.state == ControlState.ONLINE_REMOTE:
                self.control.fire("operator_local")
        return f"LOCAL/REMOTE 旋鈕 → {'REMOTE' if remote else 'LOCAL'}"

    async def op_alarm_reset(self) -> str:
        async with self.lock:
            if not self.active_alarms:
                raise OperationRejected("目前沒有 Active Alarm")
            blocked, cleared = [], []
            for alid in sorted(self.active_alarms):
                reason = self._alarm_clear_blocker(alid)
                if reason:
                    blocked.append(f"ALID {alid}：{reason}")
                    continue
                del self.active_alarms[alid]
                cleared.append(alid)
                if alid == ALID.CHAMBER_OVER_TEMP:
                    self.chamber.heater_interlock = False
                self._log("alarm", f"ALARM CLEARED  ALID {alid} {ALARM_DEFS[alid].altx}", source="alarm")
                self._queue_alarm_report(alid, is_set=False)
                self._trigger_event(CEID.ALARM_CLEARED)
            if not self.active_alarms and self.process.state == ProcessState.ALARM:
                self.process.fire("alarm_reset")
            if blocked:
                msg = "Alarm Reset 被 Interlock 攔截 → " + "；".join(blocked)
                self._interlock(msg)
                raise OperationRejected(msg + (f"（已解除 {cleared}）" if cleared else ""))
        return f"已解除警報 {cleared}，Process State 復歸 IDLE"

    async def op_set_ec(self, ecid: int, value: float) -> str:
        async with self.lock:
            eac, reason = self._validate_ec({ecid: value})
            if eac:
                self._interlock(f"EC 變更拒絕 (EAC={eac})：{reason}")
                raise OperationRejected(reason)
            self._apply_ec({ecid: value})
        return f"ECID {ecid} 已更新"

    async def op_fault(self, name: str, active: bool) -> str:
        async with self.lock:
            if name == "over_temp":
                if self.chamber.heater_interlock:
                    raise OperationRejected("Heater Interlock 已開路，加熱器無電源，無法再注入過溫")
                self.chamber.heater_runaway = True
                self._log("warn", "故障注入：加熱器 SSR 短路失控，溫度急速上升", source="fault")
            elif name == "pump_failure":
                self.chamber.pump_failure = active
                self._log("warn", f"故障注入：真空泵浦故障 {'發生' if active else '排除'}", source="fault")
            elif name == "emo":
                self.chamber.emo = active
                self._log("warn", f"故障注入：EMO {'按下' if active else '釋放'}", source="fault")
            else:
                raise OperationRejected(f"未知的故障類型 {name}")
        return f"{name} = {active}"

    # =================================================================== UI 快照
    def snapshot(self) -> dict:
        recipe = RECIPES.get(self.current_recipe)
        svids = []
        for vid, d in SV_DEFS.items():
            svids.append({"id": vid, "name": d.name, "value": self.vid_item(vid).to_python(),
                          "units": d.units, "fmt": d.fmt.name, "desc": d.desc})
        ecids = [{"id": e, "name": d.name, "value": self.ec[e], "units": d.units, "fmt": d.fmt.name,
                  "desc": d.desc, "min": d.minimum, "max": d.maximum, "default": d.default}
                 for e, d in EC_DEFS.items()]
        ceids = [{"id": int(c), "name": n, "desc": desc, "enabled": self.reports.is_enabled(c),
                  "rptids": self.reports.links.get(c, [])} for c, (n, desc) in CE_DEFS.items()]
        alarms = [{"alid": a, "name": d.name, "altx": d.altx, "category": d.category,
                   "active": a in self.active_alarms, "enabled": a in self.alarm_enabled,
                   "since": self.active_alarms.get(a, 0) * 1000 or None, "clearHint": d.clear_hint,
                   "blocker": self._alarm_clear_blocker(a) if a in self.active_alarms else None}
                  for a, d in ALARM_DEFS.items()]
        start_block = self.start_interlocks()
        if self.control.state != ControlState.ONLINE_REMOTE:
            start_block.insert(0, f"Control State={self.control.state.value}（需 ONLINE-REMOTE）")
        return {
            "mdln": self.MDLN, "softrev": self.SOFTREV,
            "comm": {"state": self.comm.state.value, "path": self.comm.path()},
            "control": {"state": self.control.state.value, "path": self.control.path(),
                        "remoteSwitch": self.remote_switch},
            "process": {"state": self.process.state.value, "recipe": self.current_recipe,
                        "progress": round(self.rt.progress, 1),
                        "remaining": round(self.rt.exec_remaining, 1), "total": self.rt.exec_total,
                        "setupElapsed": round(self.rt.setup_elapsed, 1),
                        "waferCount": self.wafer_count,
                        "targetPressure": recipe.pressure if recipe else None},
            "chamber": self.chamber.snapshot(),
            "svids": svids, "ecids": ecids, "ceids": ceids,
            "reports": self.reports.snapshot()["reports"],
            "alarms": alarms,
            "recipes": [{"ppid": r.ppid, "desc": r.desc, "pressure": r.pressure, "duration": r.duration}
                        for r in RECIPES.values()],
            "faults": {"heaterRunaway": self.chamber.heater_runaway, "pumpFailure": self.chamber.pump_failure,
                       "emo": self.chamber.emo},
            "startInterlocks": start_block,
            "outboxPending": self._outbox.qsize(),
        }

    def state_models(self) -> dict:
        return {sm.name: sm.edges() for sm in (self.comm, self.control, self.process)}


__all__ = ["GemEquipment", "OperationRejected", "TransitionError"]
