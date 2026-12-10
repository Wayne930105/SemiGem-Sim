"""
極簡 SML (SECS Message Language) Parser
=======================================
讓虛擬 Host 可以直接輸入 SML 文字送出任意訊息，例如：

    S2F41 W
      <L [2]
        <A "START">
        <L [0]>
      >.

支援型別：L / A / B / BOOLEAN / U1~U8 / I1~I8 / F4 / F8；`[n]` 長度提示會被忽略（以實際內容為準）。
"""
from __future__ import annotations

import re

from .items import FLOAT_FORMATS, Fmt, Item, NUMERIC_FORMATS
from .message import SecsMessage


class SmlSyntaxError(ValueError):
    pass


_TOKEN = re.compile(
    r'\s*(?:(?P<lt><)|(?P<gt>>)|(?P<len>\[\s*\d+\s*\])|"(?P<str>(?:[^"\\]|\\.)*)"|(?P<word>[^\s<>"\[\]]+))'
)
_HEADER = re.compile(r"^S(\d+)F(\d+)$", re.IGNORECASE)
_ALIASES = {"BOOL": "BOOLEAN"}


def _tokenize(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            if text[pos:].strip() == "":
                break
            raise SmlSyntaxError(f"無法解析的字元於位置 {pos}: {text[pos:pos + 10]!r}")
        kind = m.lastgroup
        value = m.group(kind)
        if kind == "str":
            value = value.replace('\\"', '"').replace("\\\\", "\\")
        tokens.append((kind, value))
        pos = m.end()
    return tokens


def parse_message(text: str) -> SecsMessage:
    text = text.strip()
    if text.endswith("."):  # SML 訊息結尾的句點
        text = text[:-1]
    tokens = _tokenize(text)
    if not tokens or tokens[0][0] != "word" or not _HEADER.match(tokens[0][1]):
        raise SmlSyntaxError("訊息必須以 SxFy 開頭，例如：S1F1 W")
    m = _HEADER.match(tokens[0][1])
    stream, function = int(m.group(1)), int(m.group(2))
    if stream > 127 or function > 255:
        raise SmlSyntaxError("Stream 需 ≤ 127、Function 需 ≤ 255")
    idx = 1
    wbit = False
    if idx < len(tokens) and tokens[idx][0] == "word" and tokens[idx][1].upper() == "W":
        wbit = True
        idx += 1
    body = None
    if idx < len(tokens) and tokens[idx][0] == "lt":
        body, idx = _parse_item(tokens, idx)
    if idx != len(tokens):
        raise SmlSyntaxError(f"訊息結尾有多餘內容：{tokens[idx][1]!r}")
    return SecsMessage(stream, function, wbit, body)


def _parse_item(tokens: list[tuple[str, str]], idx: int) -> tuple[Item, int]:
    if tokens[idx][0] != "lt":
        raise SmlSyntaxError("Item 必須以 '<' 開頭")
    idx += 1
    if idx >= len(tokens) or tokens[idx][0] != "word":
        raise SmlSyntaxError("'<' 後面必須接格式代碼，例如 <U4 1>")
    fmt_name = tokens[idx][1].upper()
    fmt_name = _ALIASES.get(fmt_name, fmt_name)
    try:
        fmt = Fmt[fmt_name]
    except KeyError as exc:
        raise SmlSyntaxError(f"未知的 SECS-II 格式：{fmt_name}") from exc
    idx += 1
    if idx < len(tokens) and tokens[idx][0] == "len":
        idx += 1

    if fmt == Fmt.L:
        children = []
        while idx < len(tokens) and tokens[idx][0] != "gt":
            child, idx = _parse_item(tokens, idx)
            children.append(child)
        return Item.L(*children), _expect_gt(tokens, idx)

    raw: list[str] = []
    while idx < len(tokens) and tokens[idx][0] in ("str", "word"):
        raw.append(tokens[idx][1])
        idx += 1
    idx = _expect_gt(tokens, idx)
    try:
        if fmt == Fmt.A:
            return Item.A(" ".join(raw)), idx
        if fmt == Fmt.B:
            return Item.B(*(int(v, 0) for v in raw)), idx
        if fmt == Fmt.BOOLEAN:
            return Item.BOOLEAN(*(v.upper() in ("TRUE", "T", "1") for v in raw)), idx
        if fmt in NUMERIC_FORMATS:
            conv = float if fmt in FLOAT_FORMATS else (lambda s: int(s, 0))
            return Item.num(fmt, *(conv(v) for v in raw)), idx
    except ValueError as exc:
        raise SmlSyntaxError(f"<{fmt.name}> 數值格式錯誤：{' '.join(raw)}") from exc
    raise SmlSyntaxError(f"不支援的格式 {fmt.name}")


def _expect_gt(tokens: list[tuple[str, str]], idx: int) -> int:
    if idx >= len(tokens) or tokens[idx][0] != "gt":
        raise SmlSyntaxError("缺少 '>' 結尾")
    return idx + 1
