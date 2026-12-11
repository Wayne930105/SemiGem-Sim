namespace SemiGem.Secs;

/// <summary>
/// SECS-II 訊息：Stream / Function / W-bit / System Bytes / Body。
/// 奇數 Function 為 Primary，偶數為 Secondary（回覆），F0 為 Transaction Abort。
/// </summary>
public sealed record SecsMessage(
    byte Stream,
    byte Function,
    bool WBit = false,
    SecsItem? Body = null,
    uint SystemBytes = 0,
    ushort DeviceId = 0)
{
    public string SF => $"S{Stream}F{Function}";

    public bool IsPrimary => Function % 2 == 1;

    /// <summary>建立對應的 Secondary 訊息；System Bytes 必須與 Primary 相同（Transaction 配對）。</summary>
    public SecsMessage Reply(SecsItem? body = null)
    {
        if (!IsPrimary) throw new InvalidOperationException($"{SF} is not a primary message");
        return new SecsMessage(Stream, (byte)(Function + 1), false, body, SystemBytes, DeviceId);
    }

    /// <summary>SxF0：E30 規定設備在 OFF-LINE / NOT COMMUNICATING 時以 SxF0 中止交易。</summary>
    public SecsMessage Abort() => new(Stream, 0, false, null, SystemBytes, DeviceId);

    /// <summary>輸出 SML；格式與 Python 版 <c>SecsMessage.to_sml()</c> 一致。</summary>
    public string ToSml()
    {
        var head = WBit ? $"{SF} W" : SF;
        return Body is null ? head + "." : $"{head}\n{Body.ToSml(1)}\n.";
    }
}
