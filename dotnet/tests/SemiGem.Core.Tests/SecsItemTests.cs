using SemiGem.Hsms;
using SemiGem.Secs;

namespace SemiGem.Core.Tests;

public class SecsItemTests
{
    [Fact]
    public void Encodes_list_header_as_child_count()
    {
        var item = SecsItem.L(SecsItem.U4(1), SecsItem.A("AB"));
        // 01 02 = <L [2]>；B1 04 00000001 = <U4 1>；41 02 4142 = <A "AB">
        Assert.Equal("0102B104000000014102" + "4142", Convert.ToHexString(item.Encode()));
    }

    [Theory]
    [InlineData(255, "41FF")]
    [InlineData(256, "420100")]
    [InlineData(65536, "43010000")]
    public void Chooses_minimum_length_byte_count(int length, string expectedHeader)
    {
        var encoded = SecsItem.A(new string('x', length)).Encode();
        Assert.StartsWith(expectedHeader, Convert.ToHexString(encoded.AsSpan(0, expectedHeader.Length / 2)));
        Assert.Equal(length, SecsItem.Decode(encoded).Text.Length);
    }

    [Fact]
    public void Numbers_are_big_endian()
    {
        Assert.Equal("A9021234", Convert.ToHexString(SecsItem.U2(0x1234).Encode()));
        Assert.Equal("7104FFFFFFFE", Convert.ToHexString(SecsItem.I4(-2).Encode()));
        Assert.Equal("910443AF8000", Convert.ToHexString(SecsItem.F4(351f).Encode()));
    }

    [Fact]
    public void Roundtrips_nested_structure()
    {
        var item = SecsItem.L(
            SecsItem.U4(7), SecsItem.U4(3005),
            SecsItem.L(SecsItem.L(SecsItem.U4(10), SecsItem.L(SecsItem.F4(351.25f), SecsItem.Boolean(true), SecsItem.I8(-1)))));
        var decoded = SecsItem.Decode(item.Encode());
        Assert.Equal(item, decoded);
        Assert.Equal(3005, decoded[1].AsInt64());
        Assert.Equal(351.25, decoded[2][0][1][0].AsDouble());
        Assert.True(decoded[2][0][1][1].AsBool());
    }

    [Theory]
    [InlineData("", "unexpected end of data")]
    [InlineData("00", "length-byte count of 0")]
    [InlineData("FD01", "unknown format code")]           // 0o77 未定義
    [InlineData("41", "unexpected end of data (length bytes)")]
    [InlineData("4105414243", "truncated")]
    [InlineData("B10300000001", "not multiple of 4")]
    [InlineData("0105", "exceeds remaining data")]          // <L [5]> 但沒有子項目
    public void Rejects_malformed_data(string hex, string expectedMessage)
    {
        var ex = Assert.Throws<SecsDecodeException>(() => SecsItem.Decode(Convert.FromHexString(hex)));
        Assert.Contains(expectedMessage, ex.Message);
    }

    [Fact]
    public void Rejects_trailing_bytes()
    {
        Assert.Throws<SecsDecodeException>(() => SecsItem.Decode(Convert.FromHexString("A50101FF")));
    }

    [Fact]
    public void Rejects_excessive_nesting()
    {
        var data = new byte[(SecsItem.MaxDepth + 2) * 2];
        for (int i = 0; i < data.Length; i += 2) { data[i] = 0x01; data[i + 1] = 0x01; }
        Assert.Throws<SecsDecodeException>(() => SecsItem.Decode(data));
    }

    [Fact]
    public void Accessors_validate_shape()
    {
        var list = SecsItem.L(SecsItem.U4(1));
        Assert.Throws<ItemFormatException>(() => list.Text);
        Assert.Throws<ItemFormatException>(() => list[1]);
        Assert.Throws<ItemFormatException>(() => list.ExpectList(2));
        Assert.Throws<ItemFormatException>(() => SecsItem.U4(1, 2).AsInt64());
        Assert.Equal(2, SecsItem.B(2).AsInt64());                       // HCACK 等 1-byte <B> 可直接取整數
        Assert.Equal([1L, 2L], SecsItem.U4(1, 2).AsInt64List());         // 向量寫法
        Assert.Equal([1L, 2L], SecsItem.L(SecsItem.U4(1), SecsItem.U2(2)).AsInt64List()); // List 寫法
    }

    [Fact]
    public void Formats_sml()
    {
        var item = SecsItem.L(SecsItem.A("START"), SecsItem.L(), SecsItem.B(0x82), SecsItem.F4(0.05f));
        Assert.Equal("<L [4]\n  <A \"START\">\n  <L [0]>\n  <B 0x82>\n  <F4 0.05>\n>", item.ToSml());
    }
}

public class SmlParserTests
{
    [Fact]
    public void Parses_remote_command()
    {
        var msg = SmlParser.ParseMessage("""
            S2F41 W
              <L [2]
                <A "PP-SELECT">
                <L [1] <L [2] <A "PPID"> <A "ETCH_OXIDE_01">>>
              >.
            """);
        Assert.Equal("S2F41", msg.SF);
        Assert.True(msg.WBit);
        Assert.Equal("PP-SELECT", msg.Body![0].Text);
        Assert.Equal("ETCH_OXIDE_01", msg.Body[1][0][1].Text);
    }

    [Theory]
    [InlineData("<U1 0x10 0b11 0o7 9>", "A5041003070" + "9")]
    [InlineData("<BOOL T 0 TRUE>", "250301" + "0001")]
    [InlineData("<I2 -1>", "6902FFFF")]
    public void Parses_number_literals(string sml, string expectedHex)
    {
        Assert.Equal(expectedHex, Convert.ToHexString(SmlParser.ParseItem(sml).Encode()));
    }

    [Theory]
    [InlineData("S1F1 W <U1 256>.", "數值格式錯誤")]
    [InlineData("S1F1 W <X 1>.", "未知的 SECS-II 格式")]
    [InlineData("S1F1 W <L <U1 1>.", "缺少 '>'")]
    [InlineData("<U1 1>", "必須以 SxFy 開頭")]
    [InlineData("S200F1", "Stream 需 ≤ 127")]
    [InlineData("S1F1 W <U1 1> extra", "多餘內容")]
    public void Reports_syntax_errors(string sml, string expected)
    {
        var ex = Assert.Throws<SmlSyntaxException>(() => SmlParser.ParseMessage(sml));
        Assert.Contains(expected, ex.Message);
    }
}

public class HsmsCodecTests
{
    [Fact]
    public void Encodes_wbit_stream_and_system_bytes()
    {
        var frame = HsmsCodec.EncodeData(new SecsMessage(1, 13, true, SecsItem.L(), 0x80000001));
        Assert.Equal("0000000C" + "0000" + "81" + "0D" + "00" + "00" + "80000001" + "0100", Convert.ToHexString(frame));
    }

    [Fact]
    public void Reply_keeps_system_bytes_for_transaction_matching()
    {
        var primary = new SecsMessage(2, 41, true, null, 0x00010002, 1);
        var reply = primary.Reply(SecsItem.L(SecsItem.B(0), SecsItem.L()));
        Assert.Equal((byte)42, reply.Function);
        Assert.False(reply.WBit);
        Assert.Equal(primary.SystemBytes, reply.SystemBytes);
        Assert.Equal(primary.DeviceId, reply.DeviceId);
        Assert.Equal((byte)0, primary.Abort().Function);
        Assert.Throws<InvalidOperationException>(() => reply.Reply());
    }

    [Fact]
    public void Rejects_length_mismatch_and_oversized_frames()
    {
        var frame = HsmsCodec.EncodeData(new SecsMessage(1, 1, true));
        Assert.Throws<FormatException>(() => HsmsCodec.DecodeFrame(frame.AsSpan(0, frame.Length - 1)));
        Assert.Throws<FormatException>(() => HsmsCodec.DecodeFrame(frame, maxLength: 5));
    }

    [Fact]
    public void Reassembles_frames_from_a_tcp_stream()
    {
        var a = HsmsCodec.EncodeData(new SecsMessage(1, 1, true, null, 1));
        var b = HsmsCodec.EncodeControl(SType.LinktestReq, 2);
        byte[] stream = [.. a, .. b];

        // 只收到部分資料 → 尚無完整訊框
        Assert.False(HsmsCodec.TryReadFrame(stream.AsSpan(0, 6), out _));

        Assert.True(HsmsCodec.TryReadFrame(stream, out var first));
        Assert.Equal(a.Length, first);
        Assert.True(HsmsCodec.TryReadFrame(stream.AsSpan(first), out var second));
        Assert.Equal(SType.LinktestReq, HsmsCodec.DecodeFrame(stream.AsSpan(first, second)).Header.SType);
    }
}
