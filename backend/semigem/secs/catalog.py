"""
SECS-II 訊息目錄與欄位說明 (Message Catalog)
=============================================
提供封包分析器所需的：
    1. 訊息名稱 (S1F13 -> Establish Communications Request)
    2. 訊息結構 Schema，用於在樹狀結構上標註 Data Item 名稱 (COMMACK、RPTID...)
    3. Data Item 中文說明與代碼表

Schema 迷你語法：
    "NAME"                 -> 葉節點 (Data Item)
    ("L", "名稱", [...])    -> 固定長度 List，依序對應子 Schema
    ("L*", "名稱", child)   -> 可變長度 List，每個元素都套用同一 child Schema
"""
from __future__ import annotations

from typing import Any

from .items import Item
from .message import SecsMessage

MESSAGE_NAMES: dict[tuple[int, int], str] = {
    (1, 1): "Are You There Request", (1, 2): "On Line Data",
    (1, 3): "Selected Equipment Status Request", (1, 4): "Selected Equipment Status Data",
    (1, 11): "Status Variable Namelist Request", (1, 12): "Status Variable Namelist Reply",
    (1, 13): "Establish Communications Request", (1, 14): "Establish Communications Request Ack",
    (1, 15): "Request OFF-LINE", (1, 16): "OFF-LINE Acknowledge",
    (1, 17): "Request ON-LINE", (1, 18): "ON-LINE Acknowledge",
    (2, 13): "Equipment Constant Request", (2, 14): "Equipment Constant Data",
    (2, 15): "New Equipment Constant Send", (2, 16): "New Equipment Constant Ack",
    (2, 29): "Equipment Constant Namelist Request", (2, 30): "Equipment Constant Namelist",
    (2, 33): "Define Report", (2, 34): "Define Report Acknowledge",
    (2, 35): "Link Event Report", (2, 36): "Link Event Report Acknowledge",
    (2, 37): "Enable/Disable Event Report", (2, 38): "Enable/Disable Event Report Ack",
    (2, 41): "Host Command Send", (2, 42): "Host Command Acknowledge",
    (5, 1): "Alarm Report Send", (5, 2): "Alarm Report Acknowledge",
    (5, 3): "Enable/Disable Alarm Send", (5, 4): "Enable/Disable Alarm Ack",
    (5, 5): "List Alarms Request", (5, 6): "List Alarm Data",
    (6, 11): "Event Report Send", (6, 12): "Event Report Acknowledge",
    (9, 1): "Unrecognized Device ID", (9, 3): "Unrecognized Stream Type",
    (9, 5): "Unrecognized Function Type", (9, 7): "Illegal Data",
    (9, 9): "Transaction Timer Timeout", (9, 11): "Data Too Long",
}


def message_name(stream: int, function: int) -> str:
    if function == 0:
        return "Abort Transaction"
    return MESSAGE_NAMES.get((stream, function), "Unknown / Custom Message")


_PAIR = lambda a, b: ("L", "", [a, b])  # noqa: E731

SCHEMAS: dict[tuple[int, int], Any] = {
    (1, 2): ("L", "OnLineData", ["MDLN", "SOFTREV"]),
    (1, 3): ("L*", "SVID 清單", "SVID"),
    (1, 4): ("L*", "SV 清單", "SV"),
    (1, 11): ("L*", "SVID 清單", "SVID"),
    (1, 12): ("L*", "SV Namelist", ("L", "", ["SVID", "SVNAME", "UNITS"])),
    (1, 13): ("L", "", ["MDLN", "SOFTREV"]),
    (1, 14): ("L", "", ["COMMACK", ("L", "", ["MDLN", "SOFTREV"])]),
    (1, 16): "OFLACK",
    (1, 18): "ONLACK",
    (2, 13): ("L*", "ECID 清單", "ECID"),
    (2, 14): ("L*", "ECV 清單", "ECV"),
    (2, 15): ("L*", "EC 設定", _PAIR("ECID", "ECV")),
    (2, 16): "EAC",
    (2, 29): ("L*", "ECID 清單", "ECID"),
    (2, 30): ("L*", "EC Namelist", ("L", "", ["ECID", "ECNAME", "ECMIN", "ECMAX", "ECDEF", "UNITS"])),
    (2, 33): ("L", "", ["DATAID", ("L*", "Report 定義", _PAIR("RPTID", ("L*", "VID 清單", "VID")))]),
    (2, 34): "DRACK",
    (2, 35): ("L", "", ["DATAID", ("L*", "Event 連結", _PAIR("CEID", ("L*", "RPTID 清單", "RPTID")))]),
    (2, 36): "LRACK",
    (2, 37): ("L", "", ["CEED", ("L*", "CEID 清單", "CEID")]),
    (2, 38): "ERACK",
    (2, 41): ("L", "", ["RCMD", ("L*", "參數清單", _PAIR("CPNAME", "CPVAL"))]),
    (2, 42): ("L", "", ["HCACK", ("L*", "參數錯誤清單", _PAIR("CPNAME", "CPACK"))]),
    (5, 1): ("L", "", ["ALCD", "ALID", "ALTX"]),
    (5, 2): "ACKC5",
    (5, 3): ("L", "", ["ALED", "ALID"]),
    (5, 4): "ACKC5",
    (5, 5): "ALID",
    (5, 6): ("L*", "Alarm 清單", ("L", "", ["ALCD", "ALID", "ALTX"])),
    (6, 11): ("L", "", ["DATAID", "CEID", ("L*", "Report 清單", _PAIR("RPTID", ("L*", "V 清單", "V")))]),
    (6, 12): "ACKC6",
    (9, 1): "MHEAD", (9, 3): "MHEAD", (9, 5): "MHEAD", (9, 7): "MHEAD", (9, 9): "SHEAD", (9, 11): "MHEAD",
}

DATA_ITEM_DOCS: dict[str, str] = {
    "MDLN": "Equipment Model Type：機台型號 (A ≤ 20)",
    "SOFTREV": "Software Revision：設備軟體版本 (A ≤ 20)",
    "COMMACK": "Establish Communication Ack：0=Accepted, 1=Denied (Try Again)",
    "OFLACK": "OFF-LINE Ack：0=OFF-LINE Acknowledge",
    "ONLACK": "ON-LINE Ack：0=Accepted, 1=Not Allowed, 2=Equipment Already ON-LINE",
    "SVID": "Status Variable ID：狀態變數代碼",
    "SV": "Status Variable Value：狀態變數值",
    "SVNAME": "Status Variable Name",
    "UNITS": "工程單位",
    "ECID": "Equipment Constant ID：設備常數代碼",
    "ECV": "Equipment Constant Value",
    "ECNAME": "Equipment Constant Name",
    "ECMIN": "常數允許最小值", "ECMAX": "常數允許最大值", "ECDEF": "常數預設值",
    "EAC": "Equipment Ack：0=OK, 1=常數不存在, 2=Busy, 3=超出範圍 (Interlock)",
    "DATAID": "Data ID：資料識別碼，用於關聯多區塊資料",
    "RPTID": "Report ID：報告代碼",
    "VID": "Variable ID：可為 SVID / DVID / ECID",
    "V": "Variable Data：事件觸發瞬間的變數快照值",
    "DRACK": "Define Report Ack：0=OK, 1=空間不足, 2=格式錯誤, 3=RPTID 已定義, 4=VID 不存在",
    "CEID": "Collected Event ID：收集事件代碼",
    "LRACK": "Link Report Ack：0=OK, 1=空間不足, 2=格式錯誤, 3=CEID 已連結, 4=CEID 不存在, 5=RPTID 不存在",
    "CEED": "Collection Event Enable/Disable：TRUE=Enable, FALSE=Disable",
    "ERACK": "Enable/Disable Event Ack：0=OK, 1=Denied (至少一個 CEID 不存在)",
    "RCMD": "Remote Command：遠端指令名稱",
    "CPNAME": "Command Parameter Name",
    "CPVAL": "Command Parameter Value",
    "HCACK": "Host Command Ack：0=OK, 1=Invalid Command, 2=Cannot Perform Now, "
             "3=Parameter Invalid, 4=Accepted (稍後以事件回報完成), 5=Rejected Already in Condition, 6=No Such Object",
    "CPACK": "Command Parameter Ack：1=參數名稱不存在, 2=參數值不合法, 3=參數格式不合法",
    "ALCD": "Alarm Code：bit8=1 Alarm Set / 0 Cleared；bit1-7=類別 (1 人員安全, 2 設備安全, 3 參數警告, 4 參數錯誤, 5 不可回復錯誤…)",
    "ALID": "Alarm ID：警報代碼",
    "ALTX": "Alarm Text (A ≤ 120)",
    "ALED": "Alarm Enable/Disable：bit8=1 Enable, 0 Disable",
    "ACKC5": "Alarm Ack：0=Accepted, >0=Error",
    "ACKC6": "Event Report Ack：0=Accepted, >0=Error",
    "MHEAD": "SECS Message Header：觸發錯誤之訊息 10-byte Header",
    "SHEAD": "Stored Header：逾時 Transaction 之 Primary Header",
}


def annotate(msg: SecsMessage) -> dict | None:
    """將 Body 轉為樹狀 JSON，並依 Schema 補上 label / desc，供前端顯示欄位說明"""
    if msg.body is None:
        return None
    tree = msg.body.to_tree()
    schema = SCHEMAS.get((msg.stream, msg.function))
    if schema is not None:
        _apply(tree, schema)
    return tree


def _apply(node: dict, schema: Any) -> None:
    if isinstance(schema, str):
        node["label"] = schema
        if schema in DATA_ITEM_DOCS:
            node["desc"] = DATA_ITEM_DOCS[schema]
        return
    kind, label, child = schema
    if label:
        node["label"] = label
    if node.get("fmt") != "L":
        return
    children = node.get("children", [])
    if kind == "L":
        for sub_node, sub_schema in zip(children, child):
            _apply(sub_node, sub_schema)
    else:
        for sub_node in children:
            _apply(sub_node, child)


def describe_body(body: Item | None) -> str:
    return "" if body is None else body.to_sml()
