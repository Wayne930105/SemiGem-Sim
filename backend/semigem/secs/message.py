"""SECS-II 訊息 (Stream / Function / W-bit / System Bytes / Body)"""
from __future__ import annotations

from dataclasses import dataclass, field

from .items import Item


@dataclass
class SecsMessage:
    stream: int
    function: int
    wbit: bool = False
    body: Item | None = None
    system_bytes: int = 0
    device_id: int = 0
    # 以下欄位不會被編碼進封包，僅用於 UI 封包分析器的註記
    note: str | None = field(default=None, compare=False)
    category: str | None = field(default=None, compare=False)

    @property
    def sf(self) -> str:
        return f"S{self.stream}F{self.function}"

    @property
    def is_primary(self) -> bool:
        """E5：奇數 Function 為 Primary，偶數為 Secondary（回覆），F0 為 Abort"""
        return self.function % 2 == 1

    def reply(self, body: Item | None = None, note: str | None = None,
              category: str | None = None) -> "SecsMessage":
        """建立對應的 Secondary 訊息，System Bytes 必須與 Primary 相同（Transaction 配對）"""
        return SecsMessage(self.stream, self.function + 1, False, body, self.system_bytes,
                           self.device_id, note=note, category=category)

    def abort(self, note: str | None = None) -> "SecsMessage":
        """SxF0：Transaction Abort（E30 規定設備在不允許的狀態下以 SxF0 回覆）"""
        return SecsMessage(self.stream, 0, False, None, self.system_bytes, self.device_id,
                           note=note, category="error")

    def to_sml(self) -> str:
        head = f"{self.sf}{' W' if self.wbit else ''}"
        if self.body is None:
            return f"{head}."
        return f"{head}\n{self.body.to_sml(1)}\n."
