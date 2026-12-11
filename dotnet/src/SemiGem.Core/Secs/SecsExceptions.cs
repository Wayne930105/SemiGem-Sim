namespace SemiGem.Secs;

/// <summary>二進位資料無法依 E5 規則解析（設備端應回 S9F7 Illegal Data）。</summary>
public sealed class SecsDecodeException(string message) : FormatException(message);

/// <summary>訊息結構與 Handler 預期的格式不符（Dispatcher 應回 S9F7）。</summary>
public sealed class ItemFormatException(string message) : FormatException(message);

/// <summary>SML 文字語法錯誤。</summary>
public sealed class SmlSyntaxException(string message) : FormatException(message);
