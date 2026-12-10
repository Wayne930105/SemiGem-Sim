"""
動態事件報告管理 (Dynamic Event Report Configuration, E30 §4.2.1 / E5 S2F33~S2F37)
================================================================================

    CEID ──(S2F35 Link)──▶ [RPTID, ...] ──(S2F33 Define)──▶ [VID, ...]
      │
      └─(S2F37 Enable/Disable)

事件觸發時，依連結關係把「當下」的 VID 值打包成 S6F11。
所有修改都採 **先完整驗證、後一次套用** (all-or-nothing)，任何一筆錯誤整包拒絕，
避免設定只套用一半造成 Host 與設備的報告定義不一致。
"""
from __future__ import annotations

from typing import Callable, Iterable

from ..secs.items import Item


class ReportManager:
    def __init__(self, ceids: Iterable[int], default_enabled: Iterable[int],
                 vid_exists: Callable[[int], bool], vid_item: Callable[[int], Item]) -> None:
        self.reports: dict[int, list[int]] = {}
        self.links: dict[int, list[int]] = {int(c): [] for c in ceids}
        self.enabled: set[int] = set(default_enabled)
        self._vid_exists = vid_exists
        self._vid_item = vid_item

    # ------------------------------------------------------------------ S2F33
    def define(self, entries: list[tuple[int, list[int]]]) -> int:
        """回傳 DRACK"""
        if not entries:  # L,0 → 刪除所有報告與連結
            self.reports.clear()
            for ceid in self.links:
                self.links[ceid] = []
            return 0
        seen: set[int] = set()
        for rptid, vids in entries:
            if rptid in seen:
                return 2
            seen.add(rptid)
            if vids and rptid in self.reports:
                return 3
            if any(not self._vid_exists(v) for v in vids):
                return 4
        for rptid, vids in entries:
            if vids:
                self.reports[rptid] = list(vids)
            else:  # VID 清單為空 → 刪除該報告，並自動解除所有 CEID 對它的連結
                self.reports.pop(rptid, None)
                for ceid, rpts in self.links.items():
                    self.links[ceid] = [r for r in rpts if r != rptid]
        return 0

    # ------------------------------------------------------------------ S2F35
    def link(self, entries: list[tuple[int, list[int]]]) -> int:
        """回傳 LRACK"""
        seen: set[int] = set()
        for ceid, rptids in entries:
            if ceid not in self.links:
                return 4
            if ceid in seen:
                return 2
            seen.add(ceid)
            if any(r not in self.reports for r in rptids):
                return 5
            if rptids and self.links[ceid]:
                return 3
        for ceid, rptids in entries:
            self.links[ceid] = list(rptids)
        return 0

    # ------------------------------------------------------------------ S2F37
    def enable(self, ceed: bool, ceids: list[int]) -> int:
        """回傳 ERACK；CEID 清單為空代表全部"""
        targets = ceids or list(self.links)
        if any(c not in self.links for c in targets):
            return 1
        for c in targets:
            (self.enabled.add if ceed else self.enabled.discard)(c)
        return 0

    def is_enabled(self, ceid: int) -> bool:
        return ceid in self.enabled

    # ------------------------------------------------------------------ S6F11
    def build_event_body(self, dataid: int, ceid: int) -> Item:
        """在事件發生「當下」快照所有 VID（必須在設備 lock 內呼叫）"""
        reports = [
            Item.L(Item.U4(rptid), Item.L(*(self._vid_item(v) for v in self.reports.get(rptid, []))))
            for rptid in self.links.get(ceid, [])
        ]
        return Item.L(Item.U4(dataid), Item.U4(ceid), Item.L(*reports))

    def snapshot(self) -> dict:
        return {
            "reports": [{"rptid": r, "vids": v} for r, v in sorted(self.reports.items())],
            "links": {str(c): r for c, r in self.links.items()},
            "enabled": sorted(self.enabled),
        }
