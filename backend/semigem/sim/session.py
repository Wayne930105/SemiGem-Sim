"""
模擬 Session：每一條 WebSocket 連線擁有一組獨立的 (HSMS Link + Equipment + Virtual Host)
=====================================================================================
部署到公開網址時，多位面試官同時操作也不會互相干擾。
"""
from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any

from ..gem.equipment import GemEquipment, OperationRejected
from ..gem.state_machines import TransitionError
from ..hsms.link import LinkDown, ReplyTimeout, SimulatedHsmsLink
from ..host.scenarios import ScenarioRunner
from ..host.virtual_host import DICTIONARY, CommandError, VirtualHost, build_message
from ..secs.sml import SmlSyntaxError, parse_message


class SimulationSession:
    def __init__(self, speed: float = 1.0, t3: float = 5.0) -> None:
        self.queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=10000)
        self.packets: deque[dict] = deque(maxlen=3000)
        self.logs: deque[dict] = deque(maxlen=1000)
        self.link = SimulatedHsmsLink(self._on_packet, self._link_log, t3=t3)
        self.equipment = GemEquipment(self.link, self.emit, speed=speed)
        self.host = VirtualHost(self.link, self.emit)
        self.scenarios = ScenarioRunner(self)
        self.created = time.time()

    # ------------------------------------------------------------------ 事件匯流排
    def emit(self, kind: str, data: dict) -> None:
        if kind == "log":
            if data.get("level") == "debug":
                return
            self.logs.append(data)
        try:
            self.queue.put_nowait({"type": kind, "data": data})
        except asyncio.QueueFull:
            pass  # 前端斷線時避免記憶體無限成長

    def _on_packet(self, packet: dict) -> None:
        self.packets.append(packet)
        self.emit("packet", packet)

    def _link_log(self, source: str, level: str, message: str) -> None:
        self.emit("log", {"ts": time.time() * 1000, "level": level, "source": source, "message": message})

    # ------------------------------------------------------------------ 生命週期
    async def start(self) -> None:
        await self.link.start()
        await self.equipment.start()

    async def stop(self) -> None:
        self.scenarios.cancel()
        await self.equipment.stop()
        await self.link.stop()

    # ------------------------------------------------------------------ 故障注入
    async def set_fault(self, name: str, active: bool) -> str:
        if name == "hsms_disconnect":
            await self.link.inject_disconnect(active)
            return f"HSMS 斷線 = {active}"
        if name == "host_mute":
            self.host.mute = active
            self._link_log("fault", "warn", f"故障注入：Host 無回應模式 {'開啟' if active else '關閉'}")
            return f"Host 無回應 = {active}"
        return await self.equipment.op_fault(name, active)

    # ------------------------------------------------------------------ UI 指令
    async def handle(self, cmd: dict[str, Any]) -> dict:
        """所有 UI 指令的單一入口；回傳 {ok, message, reply?}"""
        kind = cmd.get("type")
        try:
            if kind == "host.send":
                msg = build_message(cmd["name"], cmd.get("params") or {})
                return await self._host_send(msg)
            if kind == "host.sml":
                return await self._host_send(parse_message(cmd["text"]))
            if kind == "operator":
                return {"ok": True, "message": await self._operator(cmd["action"], cmd.get("value"))}
            if kind == "fault":
                return {"ok": True, "message": await self.set_fault(cmd["name"], bool(cmd.get("active", True)))}
            if kind == "scenario.start":
                return {"ok": True, "message": self.scenarios.start(cmd["name"])}
            if kind == "scenario.cancel":
                return {"ok": True, "message": self.scenarios.cancel()}
            return {"ok": False, "message": f"未知指令類型 {kind}"}
        except (OperationRejected, TransitionError, CommandError, SmlSyntaxError,
                LinkDown, ReplyTimeout, ValueError, KeyError) as exc:
            return {"ok": False, "message": str(exc) or exc.__class__.__name__}

    async def _host_send(self, msg) -> dict:
        reply = await self.host.send(msg)
        if reply is None:
            return {"ok": True, "message": f"{msg.sf} 已送出"}
        return {"ok": reply.function != 0, "message": f"{msg.sf} → {reply.sf}",
                "reply": reply.body.to_python() if reply.body is not None else None}

    async def _operator(self, action: str, value: Any) -> str:
        eq = self.equipment
        actions = {
            "comm_enable": eq.op_comm_enable, "comm_disable": eq.op_comm_disable,
            "online": eq.op_go_online, "offline": eq.op_go_offline,
            "alarm_reset": eq.op_alarm_reset,
        }
        if action in actions:
            return await actions[action]()
        if action == "remote":
            return await eq.op_set_remote(bool(value))
        if action == "set_ec":
            return await eq.op_set_ec(int(value["ecid"]), float(value["value"]))
        raise ValueError(f"未知操作 {action}")

    # ------------------------------------------------------------------ 快照
    def snapshot(self) -> dict:
        snap = self.equipment.snapshot()
        snap["hsms"] = {"state": self.link.state.value, "t3": self.link.t3, "t5": self.link.t5,
                        "linktest": self.link.linktest_interval, "faultDisconnect": self.link.fault_disconnect}
        snap["faults"].update({"hsmsDisconnect": self.link.fault_disconnect, "hostMute": self.host.mute})
        snap["scenario"] = {"running": self.scenarios.current, "step": self.scenarios.step}
        snap["serverTime"] = time.time() * 1000
        return snap

    def hello(self) -> dict:
        return {
            "dictionary": DICTIONARY,
            "scenarios": self.scenarios.describe(),
            "stateModels": self.equipment.state_models(),
            "packets": list(self.packets),
            "logs": list(self.logs),
        }
