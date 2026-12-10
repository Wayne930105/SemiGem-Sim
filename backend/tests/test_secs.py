import pytest

from semigem.hsms.protocol import decode_frame, encode_data
from semigem.secs.items import Fmt, Item, SecsDecodeError
from semigem.secs.message import SecsMessage
from semigem.secs.sml import SmlSyntaxError, parse_message


def test_item_roundtrip_nested():
    body = Item.L(Item.U4(1001), Item.A("ETCH"), Item.F4(350.5), Item.BOOLEAN(True),
                  Item.B(0x80, 0x02), Item.L(), Item.I4(-5, 7))
    decoded, end = Item.decode(body.encode())
    assert end == len(body.encode())
    assert decoded.to_python() == [1001, "ETCH", 350.5, True, [0x80, 0x02], [], [-5, 7]]


def test_format_byte_and_length():
    # <U4 1> = format 0o54 <<2 | 1 byte length = 0xB1, length 4
    assert Item.U4(1).encode() == bytes([0xB1, 0x04, 0, 0, 0, 1])
    # <L [2]> 長度欄位 = 子項目數
    assert Item.L(Item.U1(1), Item.U1(2)).encode()[:2] == bytes([0x01, 0x02])
    # 長字串使用 2 bytes 長度欄位
    assert Item.A("x" * 300).encode()[:3] == bytes([0x42, 0x01, 0x2C])


def test_decode_rejects_truncated():
    with pytest.raises(SecsDecodeError):
        Item.decode(bytes([0xB1, 0x04, 0, 0]))


def test_hsms_frame_roundtrip():
    msg = SecsMessage(2, 41, True, Item.L(Item.A("START"), Item.L()), system_bytes=0x1234)
    frame = encode_data(msg)
    header, decoded = decode_frame(frame)
    assert header.byte2 == 0x82 and header.byte3 == 41 and header.system_bytes == 0x1234
    assert decoded.wbit and decoded.body == msg.body


def test_sml_parse():
    msg = parse_message('''S2F41 W
      <L [2] <A "PP-SELECT"> <L [1] <L [2] <A "PPID"> <A "ETCH_OXIDE_01">>>>.''')
    assert (msg.stream, msg.function, msg.wbit) == (2, 41, True)
    assert msg.body[1][0][1].text == "ETCH_OXIDE_01"
    assert parse_message("S1F1 W.").body is None
    assert parse_message("s5f3 w <L <B 0x80> <U4>>").body[1].fmt == Fmt.U4


def test_sml_errors():
    with pytest.raises(SmlSyntaxError):
        parse_message("<L>")
    with pytest.raises(SmlSyntaxError):
        parse_message("S1F3 W <U4 abc>")
    with pytest.raises(SmlSyntaxError):
        parse_message("S1F3 W <L <U4 1>")
