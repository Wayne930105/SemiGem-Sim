"""
SEMI E37 HSMS 封包格式
======================

    ┌──────────────┬──────────────────────── Header (10 bytes) ─────────────────────────┬──────────┐
    │ Length (4B)  │ SessionID(2) │ Byte2 │ Byte3 │ PType(1) │ SType(1) │ SystemBytes(4) │ Text ... │
    └──────────────┴──────────────┴───────┴───────┴──────────┴──────────┴────────────────┴──────────┘

    Data Message  : Byte2 = W-bit(bit7) | Stream, Byte3 = Function, SType = 0
    Control Msg   : SessionID = 0xFFFF, SType = Select/Linktest/Separate...
    Length 欄位   : 不含自身 4 bytes，= 10 + len(Text)
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum

from ..secs.items import Item
from ..secs.message import SecsMessage

HEADER_FMT = ">HBBBBI"  # SessionID, Byte2, Byte3, PType, SType, SystemBytes


class SType(IntEnum):
    DATA = 0
    SELECT_REQ = 1
    SELECT_RSP = 2
    DESELECT_REQ = 3
    DESELECT_RSP = 4
    LINKTEST_REQ = 5
    LINKTEST_RSP = 6
    REJECT_REQ = 7
    SEPARATE_REQ = 9


STYPE_NAMES = {
    SType.SELECT_REQ: "Select.req", SType.SELECT_RSP: "Select.rsp",
    SType.DESELECT_REQ: "Deselect.req", SType.DESELECT_RSP: "Deselect.rsp",
    SType.LINKTEST_REQ: "Linktest.req", SType.LINKTEST_RSP: "Linktest.rsp",
    SType.REJECT_REQ: "Reject.req", SType.SEPARATE_REQ: "Separate.req",
}


@dataclass(frozen=True)
class HsmsHeader:
    session_id: int
    byte2: int
    byte3: int
    ptype: int
    stype: int
    system_bytes: int

    def pack(self) -> bytes:
        return struct.pack(HEADER_FMT, self.session_id, self.byte2, self.byte3,
                           self.ptype, self.stype, self.system_bytes)

    @classmethod
    def unpack(cls, raw: bytes) -> "HsmsHeader":
        if len(raw) != 10:
            raise ValueError("HSMS header must be 10 bytes")
        return cls(*struct.unpack(HEADER_FMT, raw))


def data_header(msg: SecsMessage) -> HsmsHeader:
    byte2 = (0x80 if msg.wbit else 0) | (msg.stream & 0x7F)
    return HsmsHeader(msg.device_id, byte2, msg.function & 0xFF, 0, SType.DATA, msg.system_bytes)


def encode_data(msg: SecsMessage) -> bytes:
    header = data_header(msg).pack()
    text = msg.body.encode() if msg.body is not None else b""
    return struct.pack(">I", len(header) + len(text)) + header + text


def encode_control(stype: SType, system_bytes: int, status: int = 0) -> bytes:
    # Select.rsp 的 Byte3 為 SelectStatus (0 = Communication Established)
    header = HsmsHeader(0xFFFF, 0, status, 0, stype, system_bytes).pack()
    return struct.pack(">I", len(header)) + header


def decode_frame(frame: bytes) -> tuple[HsmsHeader, SecsMessage | None]:
    """解出 Header 與 Data Message（Control Message 回傳 None）"""
    (length,) = struct.unpack(">I", frame[:4])
    if length != len(frame) - 4:
        raise ValueError("HSMS length field mismatch")
    header = HsmsHeader.unpack(frame[4:14])
    if header.stype != SType.DATA:
        return header, None
    body = None
    if len(frame) > 14:
        body, end = Item.decode(frame, 14)
        if end != len(frame):
            raise ValueError("trailing bytes after SECS-II body")
    msg = SecsMessage(header.byte2 & 0x7F, header.byte3, bool(header.byte2 & 0x80),
                      body, header.system_bytes, header.session_id)
    return header, msg
