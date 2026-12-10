"""
HSMS 連線模擬層 (Simulated HSMS-SS Link)
=========================================
以記憶體內的「虛擬 TCP 線路」連接 Host (H) 與 Equipment (E)，但每一則訊息都
**真的經過 E37 Header + E5 二進位編碼 → 解碼** 才送到對方，確保 Codec 與真實傳輸一致。

HSMS 連線狀態 (E37)：
    NOT CONNECTED ──TCP connect──▶ CONNECTED/NOT SELECTED ──Select.req/rsp──▶ SELECTED
          ▲                                                                       │
          └──────────────────── 斷線 / Separate.req ───────────────────────────────┘

計時器：
    T3  Reply Timeout       ：Primary(W) 送出後等待 Secondary 的最長時間
    T5  Connect Separation  ：TCP 連線失敗後，主動端重新連線的間隔
    T6  Control Transaction ：Select / Linktest 等控制交易逾時
    Linktest                ：定期心跳，偵測半開連線
"""
from __future__ import annotations

import asyncio
import random
import time
from enum import Enum
from typing import Callable, Protocol

from ..secs import catalog
from ..secs.message import SecsMessage
from .protocol import STYPE_NAMES, SType, decode_frame, encode_control, encode_data


class LinkState(str, Enum):
    NOT_CONNECTED = "NOT_CONNECTED"
    NOT_SELECTED = "NOT_SELECTED"
    SELECTED = "SELECTED"


class LinkDown(Exception):
    """HSMS 未處於 SELECTED，無法傳送"""


class ReplyTimeout(Exception):
    """T3 Reply Timeout"""


class HsmsEndpoint(Protocol):
    async def on_message(self, msg: SecsMessage) -> SecsMessage | None: ...
    async def on_link_state(self, state: LinkState) -> None: ...


Recorder = Callable[[dict], None]
_OTHER = {"H": "E", "E": "H"}
_DIR = {"H": "H->E", "E": "E->H"}


class SimulatedHsmsLink:
    def __init__(self, recorder: Recorder, log: Callable[[str, str, str], None], *,
                 t3: float = 5.0, t5: float = 3.0, t6: float = 2.0, linktest: float = 30.0) -> None:
        self.recorder = recorder
        self.log = log
        self.t3, self.t5, self.t6, self.linktest_interval = t3, t5, t6, linktest
        self.state = LinkState.NOT_CONNECTED
        self.fault_disconnect = False          # 故障注入：實體線路中斷
        self._endpoints: dict[str, HsmsEndpoint] = {}
        # 各端獨立的 System Bytes 計數器（Host 由 0x00010000 起，Equipment 由 0x80000000 起，方便肉眼辨識）
        self._sb = {"H": 0x0001_0000, "E": 0x8000_0000}
        # 尚未收到回覆的 Transaction：(發送端, SystemBytes) -> (future, packet id, 送出時間)
        self._pending: dict[tuple[str, int], tuple[asyncio.Future, int, float]] = {}
        self._seq = 0
        self._tasks: set[asyncio.Task] = set()
        self._supervisor: asyncio.Task | None = None
        self._last_rx = time.monotonic()

    # ------------------------------------------------------------------ 生命週期
    def attach(self, side: str, endpoint: HsmsEndpoint) -> None:
        self._endpoints[side] = endpoint

    async def start(self) -> None:
        self._supervisor = asyncio.create_task(self._supervise())
        # 等待第一次 Select 完成，讓設備啟動時即可送出 S1F13
        for _ in range(50):
            if self.state == LinkState.SELECTED:
                break
            await asyncio.sleep(0.05)

    async def stop(self) -> None:
        if self._supervisor:
            self._supervisor.cancel()
        for t in list(self._tasks):
            t.cancel()
        self._fail_pending(LinkDown("session closed"))

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ------------------------------------------------------------------ 連線監督 (Active Side = Host)
    async def _supervise(self) -> None:
        last_linktest = time.monotonic()
        while True:
            if self.state == LinkState.NOT_CONNECTED:
                if self.fault_disconnect:
                    self._record_event("H", "TCP", "Connect Failed",
                                       f"TCP connect refused — T5 Connect Separation {self.t5:.0f}s 後重試", "error")
                    await asyncio.sleep(self.t5)
                    continue
                await self._connect()
                last_linktest = time.monotonic()
            elif self.state == LinkState.SELECTED and time.monotonic() - last_linktest > self.linktest_interval:
                last_linktest = time.monotonic()
                await self._control_transaction("H", SType.LINKTEST_REQ, SType.LINKTEST_RSP)
            await asyncio.sleep(0.2)

    async def _connect(self) -> None:
        self.log("hsms", "info", "TCP 連線建立 (Host Active → Equipment Passive)")
        await self._set_state(LinkState.NOT_SELECTED)
        ok = await self._control_transaction("H", SType.SELECT_REQ, SType.SELECT_RSP)
        if ok:
            await self._set_state(LinkState.SELECTED)
            self.log("hsms", "info", "HSMS Select 完成 → SELECTED")

    async def _control_transaction(self, side: str, req: SType, rsp: SType) -> bool:
        sb = self._next_sb(side)
        self._record_control(side, req, sb)
        await asyncio.sleep(random.uniform(0.005, 0.02))
        if self.fault_disconnect:
            return False
        self._record_control(_OTHER[side], rsp, sb)
        return True

    async def _set_state(self, state: LinkState) -> None:
        if state == self.state:
            return
        self.state = state
        for ep in self._endpoints.values():
            await ep.on_link_state(state)

    async def inject_disconnect(self, active: bool) -> None:
        """故障注入：模擬網路線拔除 / Host 端 TCP 斷線"""
        self.fault_disconnect = active
        if active and self.state != LinkState.NOT_CONNECTED:
            self._record_event("E", "TCP", "Connection Lost", "TCP 連線中斷 (故障注入) → HSMS NOT CONNECTED", "error")
            self._fail_pending(LinkDown("TCP connection lost"))
            await self._set_state(LinkState.NOT_CONNECTED)
        elif not active:
            self.log("hsms", "info", "實體線路已恢復，等待 T5 後重新連線")

    def _fail_pending(self, exc: Exception) -> None:
        for fut, _, _ in self._pending.values():
            if not fut.done():
                fut.set_exception(exc)
        self._pending.clear()

    # ------------------------------------------------------------------ 資料訊息傳輸
    def _next_sb(self, side: str) -> int:
        self._sb[side] = (self._sb[side] + 1) & 0xFFFF_FFFF
        return self._sb[side]

    async def send(self, side: str, msg: SecsMessage) -> SecsMessage | None:
        """由 side ('H' 或 'E') 送出訊息；若為 W-bit Primary，等待 Secondary 回覆 (受 T3 限制)"""
        if self.state != LinkState.SELECTED:
            raise LinkDown(f"HSMS 狀態為 {self.state.value}，無法送出 {msg.sf}")
        if msg.is_primary:
            msg.system_bytes = self._next_sb(side)

        frame = encode_data(msg)
        reply_to, rtt = None, None
        if not msg.is_primary:
            pending = self._pending.get((_OTHER[side], msg.system_bytes))
            if pending:
                reply_to = pending[1]
                rtt = round((time.perf_counter() - pending[2]) * 1000, 1)
        packet_id = self._record_data(side, msg, frame, reply_to, rtt)

        fut: asyncio.Future | None = None
        if msg.is_primary and msg.wbit:
            fut = asyncio.get_running_loop().create_future()
            self._pending[(side, msg.system_bytes)] = (fut, packet_id, time.perf_counter())

        self._spawn(self._deliver(_OTHER[side], frame))

        if fut is None:
            return None
        try:
            return await asyncio.wait_for(fut, self.t3)
        except asyncio.TimeoutError:
            self._pending.pop((side, msg.system_bytes), None)
            self._record_event(side, "T3", "Reply Timeout",
                               f"{msg.sf} (SB=0x{msg.system_bytes:08X}) 等待回覆逾時 T3={self.t3:.0f}s", "error")
            raise ReplyTimeout(f"T3 timeout waiting reply for {msg.sf}") from None

    async def _deliver(self, to_side: str, frame: bytes) -> None:
        # 模擬網路延遲 (Latency)
        await asyncio.sleep(random.uniform(0.008, 0.035))
        if self.state != LinkState.SELECTED:
            return  # 傳輸途中斷線，封包遺失
        self._last_rx = time.monotonic()
        _, msg = decode_frame(frame)
        if msg is None:
            return
        if msg.is_primary:
            endpoint = self._endpoints.get(to_side)
            if endpoint is None:
                return
            reply = await endpoint.on_message(msg)
            if reply is not None and msg.wbit:
                reply.system_bytes = msg.system_bytes
                try:
                    await self.send(to_side, reply)
                except LinkDown:
                    pass
        else:
            pending = self._pending.pop((to_side, msg.system_bytes), None)
            if pending is None:
                self._record_event(to_side, msg.sf, "Unexpected Reply",
                                   f"收到無對應 Transaction 的 {msg.sf}（可能已 T3 逾時），丟棄", "error")
                return
            fut = pending[0]
            if not fut.done():
                fut.set_result(msg)

    # ------------------------------------------------------------------ 封包紀錄 (給 UI 分析器)
    def _new_id(self) -> int:
        self._seq += 1
        return self._seq

    def _record_data(self, side: str, msg: SecsMessage, frame: bytes,
                     reply_to: int | None, rtt: float | None) -> int:
        pid = self._new_id()
        category = msg.category
        if category is None:
            if msg.function == 0 or msg.stream == 9:
                category = "error"
            elif (msg.stream, msg.function) == (5, 1):
                category = "alarm"
            else:
                category = "normal"
        self.recorder({
            "id": pid, "ts": time.time() * 1000, "dir": _DIR[side], "kind": "data",
            "sf": msg.sf, "stream": msg.stream, "function": msg.function, "wbit": msg.wbit,
            "name": catalog.message_name(msg.stream, msg.function),
            "sb": f"0x{msg.system_bytes:08X}", "replyTo": reply_to, "rtt": rtt,
            "sml": msg.to_sml(), "tree": catalog.annotate(msg),
            "headerHex": frame[4:14].hex(" ").upper(), "bodyHex": frame[14:].hex(" ").upper(),
            "length": len(frame) - 4, "category": category, "note": msg.note,
        })
        return pid

    def _record_control(self, side: str, stype: SType, sb: int) -> None:
        frame = encode_control(stype, sb)
        self.recorder({
            "id": self._new_id(), "ts": time.time() * 1000, "dir": _DIR[side], "kind": "control",
            "sf": STYPE_NAMES[stype], "stream": None, "function": None, "wbit": False,
            "name": f"HSMS Control Message (SType={int(stype)})",
            "sb": f"0x{sb:08X}", "replyTo": None, "rtt": None,
            "sml": f"{STYPE_NAMES[stype]}  SessionID=0xFFFF  SType={int(stype)}",
            "tree": None, "headerHex": frame[4:14].hex(" ").upper(), "bodyHex": "",
            "length": len(frame) - 4, "category": "control", "note": None,
        })

    def _record_event(self, side: str, sf: str, name: str, note: str, category: str) -> None:
        self.recorder({
            "id": self._new_id(), "ts": time.time() * 1000, "dir": _DIR[side], "kind": "event",
            "sf": sf, "stream": None, "function": None, "wbit": False, "name": name,
            "sb": "", "replyTo": None, "rtt": None, "sml": f"// {note}", "tree": None,
            "headerHex": "", "bodyHex": "", "length": 0, "category": category, "note": note,
        })
        self.log("hsms", "error" if category == "error" else "info", note)
