using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;

namespace SemiGem.Secs;

/// <summary>
/// 極簡 SML (SECS Message Language) Parser，語法與 Python 版 <c>semigem.secs.sml</c> 相同：
/// <code>
/// S2F41 W
///   &lt;L [2]
///     &lt;A "START"&gt;
///     &lt;L [0]&gt;
///   &gt;.
/// </code>
/// 支援 L / A / B / BOOLEAN / U1~U8 / I1~I8 / F4 / F8；<c>[n]</c> 長度提示會被忽略（以實際內容為準）。
/// </summary>
public static partial class SmlParser
{
    private enum Kind { Lt, Gt, Len, Str, Word }

    private readonly record struct Token(Kind Kind, string Value);

    [GeneratedRegex("""\G\s*(?:(?<lt><)|(?<gt>>)|(?<len>\[\s*\d+\s*\])|"(?<str>(?:[^"\\]|\\.)*)"|(?<word>[^\s<>"\[\]]+))""")]
    private static partial Regex TokenRegex();

    [GeneratedRegex(@"^S(\d+)F(\d+)$", RegexOptions.IgnoreCase)]
    private static partial Regex HeaderRegex();

    public static SecsMessage ParseMessage(string text)
    {
        text = text.Trim();
        if (text.EndsWith('.')) text = text[..^1]; // SML 訊息結尾的句點
        var tokens = Tokenize(text);

        if (tokens.Count == 0 || tokens[0].Kind != Kind.Word || HeaderRegex().Match(tokens[0].Value) is not { Success: true } m)
            throw new SmlSyntaxException("訊息必須以 SxFy 開頭，例如：S1F1 W");
        if (!int.TryParse(m.Groups[1].Value, out var stream) || !int.TryParse(m.Groups[2].Value, out var function)
            || stream > 127 || function > 255)
            throw new SmlSyntaxException("Stream 需 ≤ 127、Function 需 ≤ 255");

        int idx = 1;
        bool wbit = false;
        if (idx < tokens.Count && tokens[idx] is { Kind: Kind.Word } w && w.Value.Equals("W", StringComparison.OrdinalIgnoreCase))
        {
            wbit = true;
            idx++;
        }
        SecsItem? body = null;
        if (idx < tokens.Count && tokens[idx].Kind == Kind.Lt) body = ParseItem(tokens, ref idx);
        if (idx != tokens.Count) throw new SmlSyntaxException($"訊息結尾有多餘內容：'{tokens[idx].Value}'");
        return new SecsMessage((byte)stream, (byte)function, wbit, body);
    }

    /// <summary>只解析單一 Item，例如 <c>&lt;U4 1 2 3&gt;</c>。</summary>
    public static SecsItem ParseItem(string text)
    {
        var tokens = Tokenize(text.Trim());
        int idx = 0;
        if (tokens.Count == 0) throw new SmlSyntaxException("空白輸入");
        var item = ParseItem(tokens, ref idx);
        if (idx != tokens.Count) throw new SmlSyntaxException($"Item 結尾有多餘內容：'{tokens[idx].Value}'");
        return item;
    }

    private static List<Token> Tokenize(string text)
    {
        var tokens = new List<Token>();
        int pos = 0;
        var regex = TokenRegex();
        while (pos < text.Length)
        {
            var m = regex.Match(text, pos);
            if (!m.Success || m.Length == 0)
            {
                if (string.IsNullOrWhiteSpace(text[pos..])) break;
                throw new SmlSyntaxException($"無法解析的字元於位置 {pos}: '{text.Substring(pos, Math.Min(10, text.Length - pos))}'");
            }
            if (m.Groups["lt"].Success) tokens.Add(new(Kind.Lt, "<"));
            else if (m.Groups["gt"].Success) tokens.Add(new(Kind.Gt, ">"));
            else if (m.Groups["len"].Success) tokens.Add(new(Kind.Len, m.Groups["len"].Value));
            else if (m.Groups["str"].Success) tokens.Add(new(Kind.Str, Unescape(m.Groups["str"].Value)));
            else tokens.Add(new(Kind.Word, m.Groups["word"].Value));
            pos += m.Length;
        }
        return tokens;
    }

    private static string Unescape(string s)
    {
        var sb = new StringBuilder(s.Length);
        for (int i = 0; i < s.Length; i++)
        {
            if (s[i] == '\\' && i + 1 < s.Length) { sb.Append(s[++i]); continue; }
            sb.Append(s[i]);
        }
        return sb.ToString();
    }

    private static SecsItem ParseItem(List<Token> tokens, ref int idx)
    {
        if (tokens[idx].Kind != Kind.Lt) throw new SmlSyntaxException("Item 必須以 '<' 開頭");
        idx++;
        if (idx >= tokens.Count || tokens[idx].Kind != Kind.Word)
            throw new SmlSyntaxException("'<' 後面必須接格式代碼，例如 <U4 1>");
        var name = tokens[idx].Value.ToUpperInvariant();
        if (name == "BOOL") name = "BOOLEAN";
        if (!Enum.TryParse<SecsFormat>(name, ignoreCase: false, out var format) || !Enum.IsDefined(format) || int.TryParse(name, out _))
            throw new SmlSyntaxException($"未知的 SECS-II 格式：{name}");
        idx++;
        if (idx < tokens.Count && tokens[idx].Kind == Kind.Len) idx++;

        if (format == SecsFormat.L)
        {
            var children = new List<SecsItem>();
            while (idx < tokens.Count && tokens[idx].Kind != Kind.Gt) children.Add(ParseItem(tokens, ref idx));
            ExpectGt(tokens, ref idx);
            return SecsItem.L(children);
        }

        var raw = new List<string>();
        while (idx < tokens.Count && tokens[idx].Kind is Kind.Str or Kind.Word) raw.Add(tokens[idx++].Value);
        ExpectGt(tokens, ref idx);
        try
        {
            return format switch
            {
                SecsFormat.A => SecsItem.A(string.Join(' ', raw)),
                SecsFormat.B => SecsItem.B([.. raw.Select(v => checked((byte)ParseInteger(v)))]),
                SecsFormat.BOOLEAN => SecsItem.Boolean([.. raw.Select(v => v.ToUpperInvariant() is "TRUE" or "T" or "1")]),
                SecsFormat.F4 => SecsItem.F4([.. raw.Select(v => float.Parse(v, NumberStyles.Float, CultureInfo.InvariantCulture))]),
                SecsFormat.F8 => SecsItem.F8([.. raw.Select(v => double.Parse(v, NumberStyles.Float, CultureInfo.InvariantCulture))]),
                _ => SecsItem.Numeric(format, [.. raw.Select(v => (decimal)ParseInteger(v))]),
            };
        }
        catch (Exception ex) when (ex is FormatException or OverflowException)
        {
            throw new SmlSyntaxException($"<{format}> 數值格式錯誤：{string.Join(' ', raw)}");
        }
    }

    /// <summary>接受十進位、0x 十六進位、0b 二進位、0o 八進位（對齊 Python 的 int(s, 0)）。</summary>
    private static Int128 ParseInteger(string s)
    {
        bool neg = s.StartsWith('-');
        var body = neg || s.StartsWith('+') ? s[1..] : s;
        Int128 value;
        if (body.Length > 2 && body[0] == '0' && char.ToLowerInvariant(body[1]) is 'x' or 'b' or 'o')
        {
            int radix = char.ToLowerInvariant(body[1]) switch { 'x' => 16, 'b' => 2, _ => 8 };
            value = 0;
            foreach (var c in body[2..])
            {
                int d = Convert.ToInt32(c.ToString(), 16);
                if (d >= radix) throw new FormatException(s);
                value = checked(value * radix + d);
            }
        }
        else
        {
            value = Int128.Parse(body, NumberStyles.None, CultureInfo.InvariantCulture);
        }
        return neg ? -value : value;
    }

    private static void ExpectGt(List<Token> tokens, ref int idx)
    {
        if (idx >= tokens.Count || tokens[idx].Kind != Kind.Gt) throw new SmlSyntaxException("缺少 '>' 結尾");
        idx++;
    }
}
