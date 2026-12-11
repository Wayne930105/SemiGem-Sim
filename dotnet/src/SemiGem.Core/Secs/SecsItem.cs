using System.Buffers;
using System.Buffers.Binary;
using System.Globalization;
using System.Text;

namespace SemiGem.Secs;

/// <summary>
/// 不可變 (immutable) 的 SECS-II 資料項目（SEMI E5 §9）。
/// <code>
/// ┌───────────────┬──────────────────────┬──────────────┐
/// │ Format Byte   │ Length Bytes (1~3)   │ Item Body    │
/// └───────────────┴──────────────────────┴──────────────┘
///  bit7..2 = Format Code，bit1..0 = 長度欄位 byte 數
///  List 的長度 = 子項目個數；其他型別的長度 = 資料 byte 數；數值一律 Big-Endian
/// </code>
/// 與 Python 版 <c>semigem.secs.items.Item</c> 位元組完全相容（見 GoldenVectorTests）。
/// </summary>
public sealed class SecsItem : IEquatable<SecsItem>
{
    /// <summary>單一 Item 長度欄位最多 3 bytes → 上限 16,777,215。</summary>
    public const int MaxLength = 0xFF_FFFF;

    /// <summary>解碼時允許的最大巢狀深度，避免惡意封包造成堆疊溢位。</summary>
    public const int MaxDepth = 64;

    private readonly SecsItem[]? _children;
    private readonly string? _text;
    private readonly Array? _values; // byte[] / bool[] / sbyte[] / short[] / int[] / long[] / ushort[] / uint[] / ulong[] / float[] / double[]

    public SecsFormat Format { get; }

    private SecsItem(SecsFormat format, SecsItem[]? children = null, string? text = null, Array? values = null)
    {
        Format = format;
        _children = children;
        _text = text;
        _values = values;
    }

    // ================================================================== 建構子
    public static SecsItem L(params SecsItem[] items) => new(SecsFormat.L, children: [.. items]);
    public static SecsItem L(IEnumerable<SecsItem> items) => new(SecsFormat.L, children: [.. items]);
    public static SecsItem A(string text) => new(SecsFormat.A, text: text ?? string.Empty);
    public static SecsItem B(params byte[] v) => new(SecsFormat.B, values: (byte[])v.Clone());
    public static SecsItem Boolean(params bool[] v) => new(SecsFormat.BOOLEAN, values: (bool[])v.Clone());
    public static SecsItem U1(params byte[] v) => new(SecsFormat.U1, values: (byte[])v.Clone());
    public static SecsItem U2(params ushort[] v) => new(SecsFormat.U2, values: (ushort[])v.Clone());
    public static SecsItem U4(params uint[] v) => new(SecsFormat.U4, values: (uint[])v.Clone());
    public static SecsItem U8(params ulong[] v) => new(SecsFormat.U8, values: (ulong[])v.Clone());
    public static SecsItem I1(params sbyte[] v) => new(SecsFormat.I1, values: (sbyte[])v.Clone());
    public static SecsItem I2(params short[] v) => new(SecsFormat.I2, values: (short[])v.Clone());
    public static SecsItem I4(params int[] v) => new(SecsFormat.I4, values: (int[])v.Clone());
    public static SecsItem I8(params long[] v) => new(SecsFormat.I8, values: (long[])v.Clone());
    public static SecsItem F4(params float[] v) => new(SecsFormat.F4, values: (float[])v.Clone());
    public static SecsItem F8(params double[] v) => new(SecsFormat.F8, values: (double[])v.Clone());

    /// <summary>以任意數值格式建立 Item（SML Parser 使用）。整數超出該格式範圍時拋出 OverflowException。</summary>
    public static SecsItem Numeric(SecsFormat format, IReadOnlyList<decimal> values) => format switch
    {
        SecsFormat.U1 => U1([.. values.Select(v => checked((byte)v))]),
        SecsFormat.U2 => U2([.. values.Select(v => checked((ushort)v))]),
        SecsFormat.U4 => U4([.. values.Select(v => checked((uint)v))]),
        SecsFormat.U8 => U8([.. values.Select(v => checked((ulong)v))]),
        SecsFormat.I1 => I1([.. values.Select(v => checked((sbyte)v))]),
        SecsFormat.I2 => I2([.. values.Select(v => checked((short)v))]),
        SecsFormat.I4 => I4([.. values.Select(v => checked((int)v))]),
        SecsFormat.I8 => I8([.. values.Select(v => checked((long)v))]),
        SecsFormat.F4 => F4([.. values.Select(v => (float)v)]),
        SecsFormat.F8 => F8([.. values.Select(v => (double)v)]),
        _ => throw new ArgumentException($"{format} is not numeric", nameof(format)),
    };

    // ================================================================== 存取器
    /// <summary>List 為子項目數；A 為字元數；其他為元素個數。</summary>
    public int Count => Format switch
    {
        SecsFormat.L => _children!.Length,
        SecsFormat.A => _text!.Length,
        _ => _values!.Length,
    };

    public IReadOnlyList<SecsItem> Items => Format == SecsFormat.L
        ? _children!
        : throw new ItemFormatException($"expected <L>, got <{Format}>");

    public SecsItem this[int index]
    {
        get
        {
            var items = Items;
            if ((uint)index >= (uint)items.Count)
                throw new ItemFormatException($"list too short: need index {index}, size {items.Count}");
            return items[index];
        }
    }

    public IReadOnlyList<SecsItem> ExpectList(int? size = null)
    {
        var items = Items;
        if (size is { } n && items.Count != n)
            throw new ItemFormatException($"expected <L [{n}]>, got <L [{items.Count}]>");
        return items;
    }

    public string Text => Format == SecsFormat.A
        ? _text!
        : throw new ItemFormatException($"expected <A>, got <{Format}>");

    public ReadOnlySpan<byte> Bytes => Format == SecsFormat.B
        ? (byte[])_values!
        : throw new ItemFormatException($"expected <B>, got <{Format}>");

    /// <summary>取得單一整數（接受任何整數格式，也接受 1 byte 的 &lt;B&gt;）。</summary>
    public long AsInt64()
    {
        if ((Format.IsInteger() || Format == SecsFormat.B) && _values!.Length == 1)
            return Format == SecsFormat.U8 ? checked((long)(ulong)_values.GetValue(0)!) : Convert.ToInt64(_values.GetValue(0), CultureInfo.InvariantCulture);
        throw new ItemFormatException($"expected single integer, got <{Format} [{Count}]>");
    }

    public double AsDouble()
    {
        if (Format.IsNumeric() && _values!.Length == 1)
            return Convert.ToDouble(_values.GetValue(0), CultureInfo.InvariantCulture);
        throw new ItemFormatException($"expected single numeric, got <{Format}>");
    }

    public bool AsBool()
    {
        if (Format == SecsFormat.BOOLEAN && _values!.Length == 1) return ((bool[])_values)[0];
        if (Format is SecsFormat.B or SecsFormat.U1 && _values!.Length == 1) return ((byte[])_values)[0] != 0;
        throw new ItemFormatException($"expected BOOLEAN, got <{Format}>");
    }

    /// <summary>接受 &lt;L &lt;U4 x&gt; &lt;U4 y&gt;&gt; 或向量 &lt;U4 x y&gt; 兩種寫法（S2F35 / S2F37 常見）。</summary>
    public IReadOnlyList<long> AsInt64List()
    {
        if (Format == SecsFormat.L) return [.. _children!.Select(c => c.AsInt64())];
        if (Format.IsInteger())
            return [.. _values!.Cast<object>().Select(v => Convert.ToInt64(v, CultureInfo.InvariantCulture))];
        throw new ItemFormatException($"expected integer list, got <{Format}>");
    }

    // ================================================================== 二進位編碼
    public byte[] Encode()
    {
        var writer = new ArrayBufferWriter<byte>(64);
        WriteTo(writer);
        return writer.WrittenSpan.ToArray();
    }

    public void WriteTo(IBufferWriter<byte> writer)
    {
        if (Format == SecsFormat.L)
        {
            WriteHeader(writer, Format, _children!.Length);
            foreach (var child in _children) child.WriteTo(writer);
            return;
        }

        if (Format == SecsFormat.A)
        {
            var data = Encoding.ASCII.GetBytes(_text!); // 非 ASCII 字元以 '?' 取代
            WriteHeader(writer, Format, data.Length);
            writer.Write(data);
            return;
        }

        int size = Format is SecsFormat.B or SecsFormat.BOOLEAN ? 1 : Format.ElementSize();
        int length = _values!.Length * size;
        WriteHeader(writer, Format, length);
        var span = writer.GetSpan(Math.Max(length, 1))[..length];
        switch (_values)
        {
            case byte[] a: a.CopyTo(span); break;
            case bool[] a: for (int i = 0; i < a.Length; i++) span[i] = a[i] ? (byte)1 : (byte)0; break;
            case sbyte[] a: for (int i = 0; i < a.Length; i++) span[i] = unchecked((byte)a[i]); break;
            case short[] a: for (int i = 0; i < a.Length; i++) BinaryPrimitives.WriteInt16BigEndian(span[(i * 2)..], a[i]); break;
            case ushort[] a: for (int i = 0; i < a.Length; i++) BinaryPrimitives.WriteUInt16BigEndian(span[(i * 2)..], a[i]); break;
            case int[] a: for (int i = 0; i < a.Length; i++) BinaryPrimitives.WriteInt32BigEndian(span[(i * 4)..], a[i]); break;
            case uint[] a: for (int i = 0; i < a.Length; i++) BinaryPrimitives.WriteUInt32BigEndian(span[(i * 4)..], a[i]); break;
            case long[] a: for (int i = 0; i < a.Length; i++) BinaryPrimitives.WriteInt64BigEndian(span[(i * 8)..], a[i]); break;
            case ulong[] a: for (int i = 0; i < a.Length; i++) BinaryPrimitives.WriteUInt64BigEndian(span[(i * 8)..], a[i]); break;
            case float[] a: for (int i = 0; i < a.Length; i++) BinaryPrimitives.WriteSingleBigEndian(span[(i * 4)..], a[i]); break;
            case double[] a: for (int i = 0; i < a.Length; i++) BinaryPrimitives.WriteDoubleBigEndian(span[(i * 8)..], a[i]); break;
        }
        writer.Advance(length);
    }

    private static void WriteHeader(IBufferWriter<byte> writer, SecsFormat format, int length)
    {
        int n = length switch
        {
            < 0x100 => 1,
            < 0x1_0000 => 2,
            <= MaxLength => 3,
            _ => throw new InvalidOperationException($"item too long for SECS-II (max {MaxLength:N0})"),
        };
        var span = writer.GetSpan(4);
        span[0] = (byte)(((byte)format << 2) | n);
        for (int i = 0; i < n; i++) span[1 + i] = (byte)(length >> (8 * (n - 1 - i)));
        writer.Advance(1 + n);
    }

    // ================================================================== 二進位解碼
    /// <summary>解碼完整的 Item；結尾若有多餘位元組視為錯誤。</summary>
    public static SecsItem Decode(ReadOnlySpan<byte> data)
    {
        int offset = 0;
        var item = Decode(data, ref offset);
        if (offset != data.Length)
            throw new SecsDecodeException($"trailing {data.Length - offset} byte(s) after item");
        return item;
    }

    /// <summary>從 data[offset..] 解出一個 Item，並把 offset 推進到下一個 Item。</summary>
    public static SecsItem Decode(ReadOnlySpan<byte> data, ref int offset) => Decode(data, ref offset, 0);

    private static SecsItem Decode(ReadOnlySpan<byte> data, ref int offset, int depth)
    {
        if (depth > MaxDepth) throw new SecsDecodeException($"nesting deeper than {MaxDepth}");
        if (offset >= data.Length) throw new SecsDecodeException("unexpected end of data (format byte)");

        byte formatByte = data[offset];
        int nLen = formatByte & 0x03;
        if (nLen == 0) throw new SecsDecodeException("length-byte count of 0 is illegal");
        byte code = (byte)(formatByte >> 2);
        if (!SecsFormatExtensions.IsDefinedFormat(code))
            throw new SecsDecodeException($"unknown format code 0o{Convert.ToString(code, 8)}");
        var format = (SecsFormat)code;
        if (offset + 1 + nLen > data.Length) throw new SecsDecodeException("unexpected end of data (length bytes)");

        int length = 0;
        for (int i = 0; i < nLen; i++) length = (length << 8) | data[offset + 1 + i];
        offset += 1 + nLen;

        if (format == SecsFormat.L)
        {
            // 每個子項目至少 2 bytes，先檢查可避免惡意的超大 count 造成大量配置
            if ((long)length * 2 > data.Length - offset)
                throw new SecsDecodeException($"<L [{length}]> exceeds remaining data");
            var children = new SecsItem[length];
            for (int i = 0; i < length; i++) children[i] = Decode(data, ref offset, depth + 1);
            return new SecsItem(SecsFormat.L, children: children);
        }

        if (offset + length > data.Length) throw new SecsDecodeException($"item <{format}> truncated");
        var chunk = data.Slice(offset, length);
        offset += length;

        switch (format)
        {
            case SecsFormat.A: return new SecsItem(format, text: Encoding.ASCII.GetString(chunk));
            case SecsFormat.B: return new SecsItem(format, values: chunk.ToArray());
            case SecsFormat.BOOLEAN:
                {
                    var a = new bool[length];
                    for (int i = 0; i < length; i++) a[i] = chunk[i] != 0;
                    return new SecsItem(format, values: a);
                }
        }

        int size = format.ElementSize();
        if (length % size != 0) throw new SecsDecodeException($"<{format}> length {length} not multiple of {size}");
        int n = length / size;
        Array values = format switch
        {
            SecsFormat.U1 => chunk.ToArray(),
            SecsFormat.I1 => Fill(new sbyte[n], chunk, (s, i) => unchecked((sbyte)s[i])),
            SecsFormat.I2 => Fill(new short[n], chunk, (s, i) => BinaryPrimitives.ReadInt16BigEndian(s[(i * 2)..])),
            SecsFormat.U2 => Fill(new ushort[n], chunk, (s, i) => BinaryPrimitives.ReadUInt16BigEndian(s[(i * 2)..])),
            SecsFormat.I4 => Fill(new int[n], chunk, (s, i) => BinaryPrimitives.ReadInt32BigEndian(s[(i * 4)..])),
            SecsFormat.U4 => Fill(new uint[n], chunk, (s, i) => BinaryPrimitives.ReadUInt32BigEndian(s[(i * 4)..])),
            SecsFormat.I8 => Fill(new long[n], chunk, (s, i) => BinaryPrimitives.ReadInt64BigEndian(s[(i * 8)..])),
            SecsFormat.U8 => Fill(new ulong[n], chunk, (s, i) => BinaryPrimitives.ReadUInt64BigEndian(s[(i * 8)..])),
            SecsFormat.F4 => Fill(new float[n], chunk, (s, i) => BinaryPrimitives.ReadSingleBigEndian(s[(i * 4)..])),
            SecsFormat.F8 => Fill(new double[n], chunk, (s, i) => BinaryPrimitives.ReadDoubleBigEndian(s[(i * 8)..])),
            _ => throw new SecsDecodeException($"unsupported format {format}"),
        };
        return new SecsItem(format, values: values);
    }

    private delegate T ReadAt<T>(ReadOnlySpan<byte> span, int index);

    private static T[] Fill<T>(T[] target, ReadOnlySpan<byte> chunk, ReadAt<T> read)
    {
        for (int i = 0; i < target.Length; i++) target[i] = read(chunk, i);
        return target;
    }

    // ================================================================== SML 呈現
    /// <summary>輸出 SML 文字；格式與 Python 版 <c>Item.to_sml()</c> 一致。</summary>
    public string ToSml(int indent = 0)
    {
        var sb = new StringBuilder();
        AppendSml(sb, indent);
        return sb.ToString();
    }

    private void AppendSml(StringBuilder sb, int indent)
    {
        var pad = new string(' ', indent * 2);
        if (Format == SecsFormat.L)
        {
            if (_children!.Length == 0) { sb.Append(pad).Append("<L [0]>"); return; }
            sb.Append(pad).Append("<L [").Append(_children.Length).Append(']').Append('\n');
            foreach (var child in _children)
            {
                child.AppendSml(sb, indent + 1);
                sb.Append('\n');
            }
            sb.Append(pad).Append('>');
            return;
        }
        sb.Append(pad).Append('<').Append(Format).Append(SmlValues()).Append('>');
    }

    private string SmlValues()
    {
        if (Format == SecsFormat.A)
            return " \"" + _text!.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";
        if (_values!.Length == 0) return " [0]";
        var inv = CultureInfo.InvariantCulture;
        return Format switch
        {
            SecsFormat.B => string.Concat(((byte[])_values).Select(b => $" 0x{b:X2}")),
            SecsFormat.BOOLEAN => string.Concat(((bool[])_values).Select(b => b ? " TRUE" : " FALSE")),
            SecsFormat.F4 => string.Concat(((float[])_values).Select(v => " " + FormatG6(v))),
            SecsFormat.F8 => string.Concat(((double[])_values).Select(v => " " + FormatG6(v))),
            _ => string.Concat(_values.Cast<IFormattable>().Select(v => " " + v.ToString(null, inv))),
        };
    }

    /// <summary>對齊 Python 的 <c>f"{v:.6g}"</c>（.NET 為大寫 E，轉成小寫）。</summary>
    private static string FormatG6(double v) => v.ToString("G6", CultureInfo.InvariantCulture).ToLowerInvariant();

    public override string ToString() => ToSml();

    // ================================================================== 相等性
    /// <summary>結構相等：格式與編碼後位元組完全相同。</summary>
    public bool Equals(SecsItem? other) =>
        other is not null && Format == other.Format && Encode().AsSpan().SequenceEqual(other.Encode());

    public override bool Equals(object? obj) => Equals(obj as SecsItem);

    public override int GetHashCode()
    {
        var hash = new HashCode();
        hash.AddBytes(Encode());
        return hash.ToHashCode();
    }
}
