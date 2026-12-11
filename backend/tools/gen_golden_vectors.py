"""
產生 Python ↔ C# 跨語言相容性測試向量
=====================================
以 Python 版 SECS-II / HSMS 編碼器為基準，輸出 SML 文字與 HSMS 訊框 Hex，
C# 測試 (dotnet/tests/SemiGem.Core.Tests/GoldenVectorTests.cs) 會驗證：
    1. 解碼 Python 產生的位元組 → 再編碼 → 位元組完全一致
    2. C# 輸出的 SML 與 Python 一致
    3. C# 解析 Python 的 SML → 編碼結果與 Python 一致

執行：cd backend && python -m tools.gen_golden_vectors
"""
from __future__ import annotations

import json
from pathlib import Path

from semigem.hsms.protocol import SType, encode_control, encode_data
from semigem.secs.items import Fmt, Item
from semigem.secs.message import SecsMessage
from semigem.secs.sml import parse_message

OUT = Path(__file__).resolve().parents[2] / "dotnet/tests/SemiGem.Core.Tests/golden/secs_vectors.json"


def vectors() -> list[tuple[str, SecsMessage]]:
    L, A, U4 = Item.L, Item.A, Item.U4
    return [
        ("S1F1 Are You There (no body)", SecsMessage(1, 1, True, None, 0x00010001)),
        ("S1F13 Establish Comm", SecsMessage(1, 13, True, L(), 0x80000001)),
        ("S1F14 COMMACK=0 + MDLN/SOFTREV", SecsMessage(1, 14, False, L(Item.B(0), L(A("SGS-ETCH300"), A("1.0.0"))), 0x80000001)),
        ("S2F41 PP-SELECT with CPNAME/CPVAL", SecsMessage(2, 41, True, L(A("PP-SELECT"), L(L(A("PPID"), A("ETCH_OXIDE_01")))), 0x00010002)),
        ("S2F42 HCACK=2", SecsMessage(2, 42, False, L(Item.B(2), L()), 0x00010002)),
        ("S2F33 Define Report", SecsMessage(2, 33, True, L(U4(1), L(L(U4(10), L(U4(1004), U4(1005), U4(1006))))), 0x00010003)),
        ("S5F1 Alarm Set ALID 1001", SecsMessage(5, 1, True, L(Item.B(0x82), U4(1001), A("Chamber Over-Temperature")), 0x80000010)),
        ("S6F11 Event Report with values", SecsMessage(6, 11, True, L(U4(7), U4(3005), L(L(U4(10), L(Item.F4(351.25), Item.F4(0.05), A("ETCH_OXIDE_01"))))), 0x80000011)),
        ("All numeric formats", SecsMessage(9, 99, False, L(
            Item.num(Fmt.I1, -1, 127), Item.num(Fmt.I2, -32768, 1234), Item.I4(-123456),
            Item.num(Fmt.I8, -9223372036854775808, 42), Item.U1(0, 255), Item.U2(65535),
            Item.num(Fmt.U8, 18446744073709551615), Item.F8(3.141592653589793, -0.5), Item.F4(1e-07),
            Item.BOOLEAN(True, False), Item.B(), Item.U4(), A(""),
        ), 0x12345678, 0x0001)),
        ("Two length bytes (A of 300 chars)", SecsMessage(10, 3, False, L(Item.B(0), A("X" * 300)), 0x00000099)),
        ("Escaped string", SecsMessage(10, 5, False, A('say "hi" \\ bye'), 0x0000009A)),
    ]


def _sml_lossless(msg: SecsMessage) -> bool:
    parsed = parse_message(msg.to_sml())
    a = parsed.body.encode() if parsed.body is not None else b""
    b = msg.body.encode() if msg.body is not None else b""
    return a == b


def main() -> None:
    data = {
        "messages": [
            {
                "name": name,
                "sml": msg.to_sml(),
                "frameHex": encode_data(msg).hex().upper(),
                "bodyHex": msg.body.encode().hex().upper() if msg.body is not None else "",
                "stream": msg.stream, "function": msg.function, "wbit": msg.wbit,
                "systemBytes": msg.system_bytes, "deviceId": msg.device_id,
                # SML 以 6 位有效數字輸出浮點數；若重新解析後位元組不變，才要求 C# 解析 SML 也得到相同位元組
                "smlLossless": _sml_lossless(msg),
            }
            for name, msg in vectors()
        ],
        "controls": [
            {"stype": int(st), "systemBytes": sb, "status": status,
             "frameHex": encode_control(st, sb, status).hex().upper()}
            for st, sb, status in [
                (SType.SELECT_REQ, 0x00010001, 0), (SType.SELECT_RSP, 0x00010001, 0),
                (SType.LINKTEST_REQ, 0x00010005, 0), (SType.SEPARATE_REQ, 0x00010009, 0),
            ]
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {len(data['messages'])} messages + {len(data['controls'])} controls -> {OUT}")


if __name__ == "__main__":
    main()
