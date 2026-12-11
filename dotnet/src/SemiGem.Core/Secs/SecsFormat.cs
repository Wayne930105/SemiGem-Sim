namespace SemiGem.Secs;

/// <summary>
/// SECS-II Format Code（SEMI E5 Table 1，規格以八進位表示）。
/// Format Byte = (FormatCode &lt;&lt; 2) | 長度欄位 byte 數 (1~3)。
/// </summary>
public enum SecsFormat : byte
{
    L = 0b000_000,        // 0o00 List
    B = 0b001_000,        // 0o10 Binary
    BOOLEAN = 0b001_001,  // 0o11
    A = 0b010_000,        // 0o20 ASCII
    I8 = 0b011_000,       // 0o30
    I1 = 0b011_001,       // 0o31
    I2 = 0b011_010,       // 0o32
    I4 = 0b011_100,       // 0o34
    F8 = 0b100_000,       // 0o40
    F4 = 0b100_100,       // 0o44
    U8 = 0b101_000,       // 0o50
    U1 = 0b101_001,       // 0o51
    U2 = 0b101_010,       // 0o52
    U4 = 0b101_100,       // 0o54
}

public static class SecsFormatExtensions
{
    /// <summary>數值型別每個元素佔用的 byte 數；非數值型別回傳 0。</summary>
    public static int ElementSize(this SecsFormat f) => f switch
    {
        SecsFormat.I1 or SecsFormat.U1 => 1,
        SecsFormat.I2 or SecsFormat.U2 => 2,
        SecsFormat.I4 or SecsFormat.U4 or SecsFormat.F4 => 4,
        SecsFormat.I8 or SecsFormat.U8 or SecsFormat.F8 => 8,
        _ => 0,
    };

    public static bool IsInteger(this SecsFormat f) => f is SecsFormat.I1 or SecsFormat.I2 or SecsFormat.I4
        or SecsFormat.I8 or SecsFormat.U1 or SecsFormat.U2 or SecsFormat.U4 or SecsFormat.U8;

    public static bool IsFloat(this SecsFormat f) => f is SecsFormat.F4 or SecsFormat.F8;

    public static bool IsNumeric(this SecsFormat f) => f.IsInteger() || f.IsFloat();

    public static bool IsDefinedFormat(byte code) => Enum.IsDefined(typeof(SecsFormat), code);
}
