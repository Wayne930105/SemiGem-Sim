using System.Text.Json;
using SemiGem.Hsms;
using SemiGem.Secs;

namespace SemiGem.Core.Tests;

/// <summary>
/// 跨語言相容性：測試向量由 Python 版編碼器產生（backend/tools/gen_golden_vectors.py），
/// C# 版必須逐位元組一致，確保兩套實作可以互通。
/// </summary>
public class GoldenVectorTests
{
    public sealed record MessageVector(string Name, string Sml, string FrameHex, string BodyHex,
        int Stream, int Function, bool Wbit, uint SystemBytes, ushort DeviceId, bool SmlLossless)
    {
        public override string ToString() => Name;
    }

    public sealed record ControlVector(int Stype, uint SystemBytes, byte Status, string FrameHex);

    private sealed record VectorFile(List<MessageVector> Messages, List<ControlVector> Controls);

    private static readonly Lazy<VectorFile> File = new(() =>
    {
        var path = Path.Combine(AppContext.BaseDirectory, "golden", "secs_vectors.json");
        var json = System.IO.File.ReadAllText(path);
        return JsonSerializer.Deserialize<VectorFile>(json, new JsonSerializerOptions { PropertyNameCaseInsensitive = true })!;
    });

    public static TheoryData<MessageVector> Messages() => [.. File.Value.Messages];

    public static TheoryData<ControlVector> Controls() => [.. File.Value.Controls];

    [Theory]
    [MemberData(nameof(Messages))]
    public void Decode_then_reencode_is_byte_identical(MessageVector v)
    {
        var frame = Convert.FromHexString(v.FrameHex);
        var (header, msg) = HsmsCodec.DecodeFrame(frame);

        Assert.Equal(SType.Data, header.SType);
        Assert.NotNull(msg);
        Assert.Equal(v.Stream, msg.Stream);
        Assert.Equal(v.Function, msg.Function);
        Assert.Equal(v.Wbit, msg.WBit);
        Assert.Equal(v.SystemBytes, msg.SystemBytes);
        Assert.Equal(v.DeviceId, msg.DeviceId);
        Assert.Equal(v.FrameHex, Convert.ToHexString(HsmsCodec.EncodeData(msg)));
    }

    [Theory]
    [MemberData(nameof(Messages))]
    public void Sml_output_matches_python(MessageVector v)
    {
        var (_, msg) = HsmsCodec.DecodeFrame(Convert.FromHexString(v.FrameHex));
        Assert.Equal(v.Sml, msg!.ToSml());
    }

    [Theory]
    [MemberData(nameof(Messages))]
    public void Parsing_python_sml_reproduces_the_message(MessageVector v)
    {
        var parsed = SmlParser.ParseMessage(v.Sml);
        Assert.Equal(v.Stream, parsed.Stream);
        Assert.Equal(v.Function, parsed.Function);
        Assert.Equal(v.Wbit, parsed.WBit);
        Assert.Equal(v.Sml, parsed.ToSml());
        if (v.SmlLossless)
            Assert.Equal(v.BodyHex, parsed.Body is null ? "" : Convert.ToHexString(parsed.Body.Encode()));
    }

    [Theory]
    [MemberData(nameof(Controls))]
    public void Control_messages_match_python(ControlVector v)
    {
        var frame = HsmsCodec.EncodeControl((SType)v.Stype, v.SystemBytes, v.Status);
        Assert.Equal(v.FrameHex, Convert.ToHexString(frame));

        var (header, msg) = HsmsCodec.DecodeFrame(frame);
        Assert.Null(msg);
        Assert.Equal(0xFFFF, header.SessionId);
        Assert.Equal((SType)v.Stype, header.SType);
    }
}
