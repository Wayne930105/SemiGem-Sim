"""
SEMI E5 (SECS-II) 資料項目 (Data Item) 模型
=============================================

SECS-II 訊息本體 (Message Text) 由「Item」遞迴組成，每個 Item 的二進位編碼為：

    ┌───────────────┬──────────────────────┬──────────────┐
    │ Format Byte   │ Length Bytes (1~3)   │ Item Body    │
    └───────────────┴──────────────────────┴──────────────┘
    Format Byte: bit7..bit2 = Format Code (6 bits，E5 以八進位定義)
                 bit1..bit0 = 長度欄位佔用的 byte 數 (1~3)

    * List (L) 的長度欄位代表「子項目個數」
    * 其他型別的長度欄位代表「資料 byte 數」
    * 所有數值皆為 Big-Endian

本模組提供：
    - Item 建構子 (Item.L / Item.A / Item.U4 ...)
    - 二進位 encode / decode（HSMS 傳輸真的會走這一層，確保 Codec 正確）
    - SML (SECS Message Language) 文字呈現與 UI 樹狀結構輸出
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import Any


class Fmt(IntEnum):
    """SECS-II Format Code（八進位，依 SEMI E5 Table 1）"""

    L = 0o00
    B = 0o10
    BOOLEAN = 0o11
    A = 0o20
    I8 = 0o30
    I1 = 0o31
    I2 = 0o32
    I4 = 0o34
    F8 = 0o40
    F4 = 0o44
    U8 = 0o50
    U1 = 0o51
    U2 = 0o52
    U4 = 0o54


# 數值型別 → struct 格式字元
_STRUCT_CODE: dict[Fmt, str] = {
    Fmt.I1: "b", Fmt.I2: "h", Fmt.I4: "i", Fmt.I8: "q",
    Fmt.U1: "B", Fmt.U2: "H", Fmt.U4: "I", Fmt.U8: "Q",
    Fmt.F4: "f", Fmt.F8: "d",
}
INT_FORMATS = {Fmt.I1, Fmt.I2, Fmt.I4, Fmt.I8, Fmt.U1, Fmt.U2, Fmt.U4, Fmt.U8}
FLOAT_FORMATS = {Fmt.F4, Fmt.F8}
NUMERIC_FORMATS = INT_FORMATS | FLOAT_FORMATS


class SecsDecodeError(ValueError):
    """二進位資料無法依 E5 規則解析（將導致 S9F7 Illegal Data）"""


class ItemFormatError(ValueError):
    """訊息結構與預期格式不符（Handler 取值時拋出，Dispatcher 會回 S9F7）"""


@dataclass(frozen=True, slots=True)
class Item:
    """不可變 (immutable) 的 SECS-II Item。

    value 的型別依 fmt 而定：
        L        -> tuple[Item, ...]
        A        -> str
        B        -> bytes
        BOOLEAN  -> tuple[bool, ...]
        數值型別 -> tuple[int | float, ...]（SECS-II 允許陣列）
    """

    fmt: Fmt
    value: Any

    # ------------------------------------------------------------------ 建構子
    @staticmethod
    def L(*items: "Item") -> "Item":
        return Item(Fmt.L, tuple(items))

    @staticmethod
    def A(text: str) -> "Item":
        return Item(Fmt.A, str(text))

    @staticmethod
    def B(*values: int) -> "Item":
        return Item(Fmt.B, bytes(values))

    @staticmethod
    def BOOLEAN(*values: bool) -> "Item":
        return Item(Fmt.BOOLEAN, tuple(bool(v) for v in values))

    @staticmethod
    def num(fmt: Fmt, *values: int | float) -> "Item":
        if fmt not in NUMERIC_FORMATS:
            raise ValueError(f"{fmt.name} is not numeric")
        cast = float if fmt in FLOAT_FORMATS else int
        return Item(fmt, tuple(cast(v) for v in values))

    @staticmethod
    def U1(*v: int) -> "Item": return Item.num(Fmt.U1, *v)
    @staticmethod
    def U2(*v: int) -> "Item": return Item.num(Fmt.U2, *v)
    @staticmethod
    def U4(*v: int) -> "Item": return Item.num(Fmt.U4, *v)
    @staticmethod
    def I4(*v: int) -> "Item": return Item.num(Fmt.I4, *v)
    @staticmethod
    def F4(*v: float) -> "Item": return Item.num(Fmt.F4, *v)
    @staticmethod
    def F8(*v: float) -> "Item": return Item.num(Fmt.F8, *v)

    # ------------------------------------------------------------------ 存取器
    @property
    def items(self) -> tuple["Item", ...]:
        if self.fmt != Fmt.L:
            raise ItemFormatError(f"expected <L>, got <{self.fmt.name}>")
        return self.value

    def __len__(self) -> int:
        return len(self.value)

    def __getitem__(self, idx: int) -> "Item":
        items = self.items
        if idx >= len(items):
            raise ItemFormatError(f"list too short: need index {idx}, size {len(items)}")
        return items[idx]

    def expect_list(self, size: int | None = None) -> tuple["Item", ...]:
        items = self.items
        if size is not None and len(items) != size:
            raise ItemFormatError(f"expected <L [{size}]>, got <L [{len(items)}]>")
        return items

    @property
    def text(self) -> str:
        if self.fmt != Fmt.A:
            raise ItemFormatError(f"expected <A>, got <{self.fmt.name}>")
        return self.value

    def as_int(self) -> int:
        """取得單一整數值（接受任何整數格式，亦接受 1 byte 的 <B>）"""
        if self.fmt in INT_FORMATS and len(self.value) == 1:
            return int(self.value[0])
        if self.fmt == Fmt.B and len(self.value) == 1:
            return self.value[0]
        raise ItemFormatError(f"expected single integer, got <{self.fmt.name} [{len(self.value)}]>")

    def as_number(self) -> float:
        if self.fmt in NUMERIC_FORMATS and len(self.value) == 1:
            return self.value[0]
        raise ItemFormatError(f"expected single numeric, got <{self.fmt.name}>")

    def as_bool(self) -> bool:
        if self.fmt == Fmt.BOOLEAN and len(self.value) == 1:
            return self.value[0]
        if self.fmt in (Fmt.B, Fmt.U1) and len(self.value) == 1:
            return self.value[0] != 0
        raise ItemFormatError(f"expected BOOLEAN, got <{self.fmt.name}>")

    def as_int_list(self) -> list[int]:
        """接受 <L <U4 x> <U4 y>> 或向量 <U4 x y> 兩種寫法"""
        if self.fmt == Fmt.L:
            return [i.as_int() for i in self.value]
        if self.fmt in INT_FORMATS:
            return [int(v) for v in self.value]
        raise ItemFormatError(f"expected integer list, got <{self.fmt.name}>")

    def to_python(self) -> Any:
        if self.fmt == Fmt.L:
            return [i.to_python() for i in self.value]
        if self.fmt == Fmt.A:
            return self.value
        if self.fmt == Fmt.B:
            return list(self.value) if len(self.value) != 1 else self.value[0]
        vals = list(self.value)
        if self.fmt == Fmt.F4:
            vals = [float(f"{v:.6g}") for v in vals]
        return vals[0] if len(vals) == 1 else vals

    # ------------------------------------------------------------------ 二進位編碼
    def encode(self) -> bytes:
        if self.fmt == Fmt.L:
            payload = b"".join(child.encode() for child in self.value)
            return _item_header(self.fmt, len(self.value)) + payload
        if self.fmt == Fmt.A:
            data = self.value.encode("ascii", errors="replace")
        elif self.fmt == Fmt.B:
            data = bytes(self.value)
        elif self.fmt == Fmt.BOOLEAN:
            data = bytes(1 if v else 0 for v in self.value)
        else:
            code = _STRUCT_CODE[self.fmt]
            data = struct.pack(">" + code * len(self.value), *self.value)
        return _item_header(self.fmt, len(data)) + data

    @classmethod
    def decode(cls, data: bytes, offset: int = 0) -> tuple["Item", int]:
        """從 data[offset:] 解出一個 Item，回傳 (item, 下一個 offset)"""
        if offset >= len(data):
            raise SecsDecodeError("unexpected end of data (format byte)")
        format_byte = data[offset]
        n_len = format_byte & 0x03
        if n_len == 0:
            raise SecsDecodeError("length-byte count of 0 is illegal")
        try:
            fmt = Fmt(format_byte >> 2)
        except ValueError as exc:
            raise SecsDecodeError(f"unknown format code 0o{format_byte >> 2:o}") from exc
        if offset + 1 + n_len > len(data):
            raise SecsDecodeError("unexpected end of data (length bytes)")
        length = int.from_bytes(data[offset + 1: offset + 1 + n_len], "big")
        offset += 1 + n_len

        if fmt == Fmt.L:
            children = []
            for _ in range(length):
                child, offset = cls.decode(data, offset)
                children.append(child)
            return Item(Fmt.L, tuple(children)), offset

        chunk = data[offset: offset + length]
        if len(chunk) != length:
            raise SecsDecodeError(f"item <{fmt.name}> truncated")
        offset += length
        if fmt == Fmt.A:
            return Item(Fmt.A, chunk.decode("ascii", errors="replace")), offset
        if fmt == Fmt.B:
            return Item(Fmt.B, bytes(chunk)), offset
        if fmt == Fmt.BOOLEAN:
            return Item(Fmt.BOOLEAN, tuple(b != 0 for b in chunk)), offset
        code = _STRUCT_CODE[fmt]
        size = struct.calcsize(code)
        if length % size:
            raise SecsDecodeError(f"<{fmt.name}> length {length} not multiple of {size}")
        return Item(fmt, struct.unpack(">" + code * (length // size), chunk)), offset

    # ------------------------------------------------------------------ SML / UI 呈現
    def to_sml(self, indent: int = 0) -> str:
        pad = "  " * indent
        if self.fmt == Fmt.L:
            if not self.value:
                return f"{pad}<L [0]>"
            inner = "\n".join(child.to_sml(indent + 1) for child in self.value)
            return f"{pad}<L [{len(self.value)}]\n{inner}\n{pad}>"
        return f"{pad}<{self.fmt.name}{_sml_values(self)}>"

    def to_tree(self) -> dict:
        """輸出給前端封包分析器的樹狀 JSON（Catalog 會再補上欄位名稱與說明）"""
        if self.fmt == Fmt.L:
            return {"fmt": "L", "count": len(self.value), "children": [c.to_tree() for c in self.value]}
        return {"fmt": self.fmt.name, "value": _sml_values(self).strip()}


def _item_header(fmt: Fmt, length: int) -> bytes:
    if length < 0x100:
        n = 1
    elif length < 0x10000:
        n = 2
    elif length < 0x1000000:
        n = 3
    else:
        raise ValueError("item too long for SECS-II (max 16,777,215)")
    return bytes([(int(fmt) << 2) | n]) + length.to_bytes(n, "big")


def _sml_values(item: Item) -> str:
    if item.fmt == Fmt.A:
        escaped = item.value.replace("\\", "\\\\").replace('"', '\\"')
        return f' "{escaped}"'
    if item.fmt == Fmt.B:
        return "".join(f" 0x{b:02X}" for b in item.value) if item.value else " [0]"
    if item.fmt == Fmt.BOOLEAN:
        return "".join(" TRUE" if v else " FALSE" for v in item.value) if item.value else " [0]"
    if not item.value:
        return " [0]"
    if item.fmt in FLOAT_FORMATS:
        return "".join(f" {v:.6g}" for v in item.value)
    return "".join(f" {v}" for v in item.value)
