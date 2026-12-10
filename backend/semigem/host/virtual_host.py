"""
虛擬 Host (EAP / MES) 模擬
==========================
* 被動行為：自動回覆設備端 Primary（S1F13→S1F14、S1F1→S1F2、S5F1→S5F2、S6F11→S6F12）
* 主動行為：由 UI 指令組出標準 SECS-II 訊息送往設備
* 故障注入：mute = Host 程式當機 / 無回應，用來驗證設備端 T3 逾時與重送機制
"""
from __future__ import annotations

import time
from typing import Any, Callable

from ..gem.dictionary import CE_DEFS, EC_DEFS, SV_DEFS
from ..hsms.link import LinkState, SimulatedHsmsLink
from ..secs.items import Fmt, Item, ItemFormatError
from ..secs.message import SecsMessage

Emit = Callable[[str, dict], None]


class CommandError(ValueError):
    pass


class VirtualHost:
    def __init__(self, link: SimulatedHsmsLink, emit: Emit) -> None:
        self.link = link
        self.emit = emit
        self.mute = False
        self.events_received = 0
        link.attach("H", self)

    def _log(self, level: str, message: str) -> None:
        self.emit("log", {"ts": time.time() * 1000, "level": level, "source": "host", "message": message})

    # ------------------------------------------------------------------ 被動回覆
    async def on_link_state(self, state: LinkState) -> None:
        return None

    async def on_message(self, msg: SecsMessage) -> SecsMessage | None:
        if self.mute:
            self._log("warn", f"Host 無回應模式：忽略 {msg.sf}")
            return None
        key = (msg.stream, msg.function)
        if key == (1, 13):
            return msg.reply(Item.L(Item.B(0), Item.L()), note="COMMACK=0 (Host)")
        if key == (1, 1):
            return msg.reply(Item.L(), note="Host S1F2 <L [0]>")
        if key == (5, 1):
            return msg.reply(Item.B(0), note="ACKC5=0")
        if key == (6, 11):
            self._on_event_report(msg)
            return msg.reply(Item.B(0), note="ACKC6=0")
        if msg.stream == 9:
            self._log("error", f"Host 收到 {msg.sf}：設備回報訊息錯誤")
            return None
        return msg.abort(note="Host 不支援此訊息") if msg.wbit else None

    def _on_event_report(self, msg: SecsMessage) -> None:
        """把 S6F11 解析成人類可讀格式，證明 Host 端能依動態定義還原資料"""
        try:
            dataid, ceid_item, reports = msg.body.expect_list(3)
            ceid = ceid_item.as_int()
            parts = []
            for rpt in reports.items:
                rptid, values = rpt.expect_list(2)
                parts.append(f"RPT{rptid.as_int()}={values.to_python()}")
            name = CE_DEFS.get(ceid, ("?",))[0]
            self.events_received += 1
            self._log("event", f"收到事件 CEID {ceid} {name} " + ("  ".join(parts) if parts else "(無連結報告)"))
        except ItemFormatError as exc:
            self._log("error", f"S6F11 解析失敗：{exc}")

    # ------------------------------------------------------------------ 主動送出
    async def send(self, msg: SecsMessage) -> SecsMessage | None:
        return await self.link.send("H", msg)


def _ints(values: Any) -> list[int]:
    if values is None or values == "":
        return []
    if isinstance(values, str):
        values = [v for v in values.replace(",", " ").split() if v]
    try:
        return [int(v) for v in values]
    except (TypeError, ValueError) as exc:
        raise CommandError(f"ID 清單格式錯誤：{values}") from exc


def build_message(name: str, p: dict[str, Any]) -> SecsMessage:
    """UI 快捷指令 → SECS-II 訊息（Host 端與設備共用同一份資料字典取得格式）"""
    name = name.upper()
    if name == "S1F1":
        return SecsMessage(1, 1, True)
    if name == "S1F3":
        return SecsMessage(1, 3, True, Item.L(*(Item.U4(v) for v in _ints(p.get("svids")))))
    if name == "S1F11":
        return SecsMessage(1, 11, True, Item.L(*(Item.U4(v) for v in _ints(p.get("svids")))))
    if name == "S1F13":
        return SecsMessage(1, 13, True, Item.L())
    if name == "S1F15":
        return SecsMessage(1, 15, True)
    if name == "S1F17":
        return SecsMessage(1, 17, True)
    if name == "S2F13":
        return SecsMessage(2, 13, True, Item.L(*(Item.U4(v) for v in _ints(p.get("ecids")))))
    if name == "S2F15":
        ecid = int(p["ecid"])
        d = EC_DEFS.get(ecid)
        fmt = d.fmt if d else Fmt.F4
        return SecsMessage(2, 15, True, Item.L(Item.L(Item.U4(ecid), Item.num(fmt, float(p["value"])))))
    if name == "S2F29":
        return SecsMessage(2, 29, True, Item.L(*(Item.U4(v) for v in _ints(p.get("ecids")))))
    if name == "S2F33":
        reports = p.get("reports", [])
        return SecsMessage(2, 33, True, Item.L(Item.U4(int(p.get("dataid", 1))), Item.L(*(
            Item.L(Item.U4(int(r["rptid"])), Item.L(*(Item.U4(v) for v in _ints(r.get("vids")))))
            for r in reports))))
    if name == "S2F35":
        links = p.get("links", [])
        return SecsMessage(2, 35, True, Item.L(Item.U4(int(p.get("dataid", 1))), Item.L(*(
            Item.L(Item.U4(int(lk["ceid"])), Item.L(*(Item.U4(v) for v in _ints(lk.get("rptids")))))
            for lk in links))))
    if name == "S2F37":
        return SecsMessage(2, 37, True, Item.L(Item.BOOLEAN(bool(p.get("ceed", True))),
                                               Item.L(*(Item.U4(v) for v in _ints(p.get("ceids"))))))
    if name == "S2F41":
        rcmd = str(p.get("rcmd", "")).strip()
        if not rcmd:
            raise CommandError("RCMD 不可為空")
        params = p.get("params") or {}
        return SecsMessage(2, 41, True, Item.L(Item.A(rcmd), Item.L(*(
            Item.L(Item.A(k), Item.A(str(v))) for k, v in params.items()))))
    if name == "S5F3":
        alid = p.get("alid")
        return SecsMessage(5, 3, True, Item.L(Item.B(0x80 if p.get("enable", True) else 0),
                                              Item.U4(int(alid)) if alid not in (None, "") else Item.U4()))
    if name == "S5F5":
        return SecsMessage(5, 5, True, Item.U4(*_ints(p.get("alids"))))
    raise CommandError(f"不支援的快捷指令 {name}")


DICTIONARY = {
    "svids": [{"id": k, "name": v.name} for k, v in SV_DEFS.items()],
    "ecids": [{"id": k, "name": v.name} for k, v in EC_DEFS.items()],
    "ceids": [{"id": int(k), "name": v[0]} for k, v in CE_DEFS.items()],
}
