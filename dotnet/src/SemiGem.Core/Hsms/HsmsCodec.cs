using System.Buffers.Binary;
using SemiGem.Secs;

namespace SemiGem.Hsms;

/// <summary>HSMS Session Type（SEMI E37 Table 5）。</summary>
public enum SType : byte
{
    Data = 0,
    SelectReq = 1,
    SelectRsp = 2,
    DeselectReq = 3,
    DeselectRsp = 4,
    LinktestReq = 5,
    LinktestRsp = 6,
    RejectReq = 7,
    SeparateReq = 9,
}

/// <summary>
/// HSMS 10-byte Header。
/// <code>
/// ┌──────────────┬──────────────┬───────┬───────┬──────────┬──────────┬────────────────┐
/// │ Length (4B)  │ SessionID(2) │ Byte2 │ Byte3 │ PType(1) │ SType(1) │ SystemBytes(4) │
/// └──────────────┴──────────────┴───────┴───────┴──────────┴──────────┴────────────────┘
///  Data Message : Byte2 = W-bit(bit7) | Stream，Byte3 = Function，SType = 0
///  Control Msg  : SessionID = 0xFFFF，SType = Select / Linktest / Separate …
///  Length 欄位  : 不含自身 4 bytes，= 10 + len(Text)
/// </code>
/// </summary>
public readonly record struct HsmsHeader(ushort SessionId, byte Byte2, byte Byte3, byte PType, SType SType, uint SystemBytes)
{
    public const int Size = 10;

    public void WriteTo(Span<byte> dest)
    {
        if (dest.Length < Size) throw new ArgumentException("destination too small", nameof(dest));
        BinaryPrimitives.WriteUInt16BigEndian(dest, SessionId);
        dest[2] = Byte2;
        dest[3] = Byte3;
        dest[4] = PType;
        dest[5] = (byte)SType;
        BinaryPrimitives.WriteUInt32BigEndian(dest[6..], SystemBytes);
    }

    public static HsmsHeader Read(ReadOnlySpan<byte> raw)
    {
        if (raw.Length != Size) throw new FormatException("HSMS header must be 10 bytes");
        return new HsmsHeader(BinaryPrimitives.ReadUInt16BigEndian(raw), raw[2], raw[3], raw[4],
            (SType)raw[5], BinaryPrimitives.ReadUInt32BigEndian(raw[6..]));
    }

    public static HsmsHeader ForData(SecsMessage msg) =>
        new(msg.DeviceId, (byte)((msg.WBit ? 0x80 : 0) | (msg.Stream & 0x7F)), msg.Function, 0, SType.Data, msg.SystemBytes);
}

/// <summary>HSMS 訊框 (frame) 編解碼。與 Python 版 <c>semigem.hsms.protocol</c> 位元組相容。</summary>
public static class HsmsCodec
{
    /// <summary>單一 HSMS 訊息長度上限（防止錯誤或惡意的 Length 欄位造成大量配置）。</summary>
    public const int DefaultMaxMessageLength = 16 * 1024 * 1024;

    public static byte[] EncodeData(SecsMessage msg)
    {
        var text = msg.Body?.Encode() ?? [];
        var frame = new byte[4 + HsmsHeader.Size + text.Length];
        BinaryPrimitives.WriteUInt32BigEndian(frame, (uint)(HsmsHeader.Size + text.Length));
        HsmsHeader.ForData(msg).WriteTo(frame.AsSpan(4));
        text.CopyTo(frame, 4 + HsmsHeader.Size);
        return frame;
    }

    /// <summary>Control Message；Select.rsp 的 Byte3 為 SelectStatus（0 = Communication Established）。</summary>
    public static byte[] EncodeControl(SType stype, uint systemBytes, byte status = 0)
    {
        var frame = new byte[4 + HsmsHeader.Size];
        BinaryPrimitives.WriteUInt32BigEndian(frame, HsmsHeader.Size);
        new HsmsHeader(0xFFFF, 0, status, 0, stype, systemBytes).WriteTo(frame.AsSpan(4));
        return frame;
    }

    /// <summary>解出 Header 與 Data Message（Control Message 的 Message 為 null）。</summary>
    public static (HsmsHeader Header, SecsMessage? Message) DecodeFrame(ReadOnlySpan<byte> frame, int maxLength = DefaultMaxMessageLength)
    {
        if (frame.Length < 4 + HsmsHeader.Size) throw new FormatException("HSMS frame shorter than 14 bytes");
        uint length = BinaryPrimitives.ReadUInt32BigEndian(frame);
        if (length > maxLength) throw new FormatException($"HSMS length {length} exceeds limit {maxLength}");
        if (length != frame.Length - 4) throw new FormatException("HSMS length field mismatch");

        var header = HsmsHeader.Read(frame.Slice(4, HsmsHeader.Size));
        if (header.SType != SType.Data) return (header, null);

        SecsItem? body = frame.Length > 4 + HsmsHeader.Size ? SecsItem.Decode(frame[(4 + HsmsHeader.Size)..]) : null;
        var msg = new SecsMessage((byte)(header.Byte2 & 0x7F), header.Byte3, (header.Byte2 & 0x80) != 0,
            body, header.SystemBytes, header.SessionId);
        return (header, msg);
    }

    /// <summary>
    /// 從 TCP 位元組串流中切出完整訊框（TCP 不保證訊息邊界，需依 Length 欄位重組）。
    /// 回傳 false 代表資料尚不足一個完整訊框。
    /// </summary>
    public static bool TryReadFrame(ReadOnlySpan<byte> buffer, out int frameLength, int maxLength = DefaultMaxMessageLength)
    {
        frameLength = 0;
        if (buffer.Length < 4) return false;
        uint length = BinaryPrimitives.ReadUInt32BigEndian(buffer);
        if (length < HsmsHeader.Size || length > maxLength)
            throw new FormatException($"invalid HSMS length {length}");
        if (buffer.Length < 4 + length) return false;
        frameLength = 4 + (int)length;
        return true;
    }
}
