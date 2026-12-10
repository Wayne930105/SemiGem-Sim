"""
GEM 資料字典 (Data Dictionary)：SVID / ECID / CEID / ALID / Recipe
===================================================================
集中定義所有 ID，Host 端與 Equipment 端共用同一份字典（等同真實專案中的 GEM Manual / SECS Spec）。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from ..secs.items import Fmt


class SVID(IntEnum):
    CLOCK = 1001
    CONTROL_STATE = 1002
    PROCESS_STATE = 1003
    CHAMBER_TEMP = 1004
    CHAMBER_PRESSURE = 1005
    CURRENT_RECIPE = 1006
    PROCESSED_WAFER_COUNT = 1007
    COMM_STATE = 1008
    PROCESS_PROGRESS = 1009


class ECID(IntEnum):
    ESTABLISH_COMM_TIMEOUT = 2001
    TARGET_TEMP_SETPOINT = 2002
    MAX_TEMP_ALARM_LIMIT = 2003
    VACUUM_PUMP_TIMEOUT = 2004


class CEID(IntEnum):
    CONTROL_STATE_CHANGED = 3001
    PROCESS_STARTED = 3002
    PROCESS_COMPLETED = 3003
    PROCESS_ABORTED = 3004
    RECIPE_LOADED = 3005
    PROCESS_STATE_CHANGED = 3006
    PROCESS_STOPPED = 3007
    ALARM_SET = 3008
    ALARM_CLEARED = 3009


class ALID(IntEnum):
    CHAMBER_OVER_TEMP = 1001
    VACUUM_PUMP_TIMEOUT = 1002
    EMO_TRIGGERED = 1003


@dataclass(frozen=True)
class VariableDef:
    vid: int
    name: str
    kind: str          # "SV" | "EC"
    fmt: Fmt
    units: str
    desc: str
    minimum: float | None = None
    maximum: float | None = None
    default: float | None = None


SV_DEFS: dict[int, VariableDef] = {d.vid: d for d in [
    VariableDef(SVID.CLOCK, "Clock", "SV", Fmt.A, "", "設備時間 YYYYMMDDhhmmsscc (E30 TimeFormat=2)"),
    VariableDef(SVID.CONTROL_STATE, "ControlState", "SV", Fmt.U1, "",
                "1=EqOffline 2=AttemptOnline 3=HostOffline 4=OnlineLocal 5=OnlineRemote"),
    VariableDef(SVID.PROCESS_STATE, "ProcessState", "SV", Fmt.U1, "",
                "1=IDLE 2=SETUP 3=EXECUTING 4=PAUSED 5=ABORTING 6=ALARM"),
    VariableDef(SVID.CHAMBER_TEMP, "ChamberTemp", "SV", Fmt.F4, "degC", "腔體溫度 (TC 量測值)"),
    VariableDef(SVID.CHAMBER_PRESSURE, "ChamberPressure", "SV", Fmt.F4, "Torr", "腔體真空度 (Baratron 量測值)"),
    VariableDef(SVID.CURRENT_RECIPE, "CurrentRecipe", "SV", Fmt.A, "", "目前選取的 PPID"),
    VariableDef(SVID.PROCESSED_WAFER_COUNT, "ProcessedWaferCount", "SV", Fmt.U4, "pcs", "累計完成片數"),
    VariableDef(SVID.COMM_STATE, "CommState", "SV", Fmt.U1, "", "1=DISABLED 2=WAIT_CRA 3=WAIT_DELAY 4=COMMUNICATING"),
    VariableDef(SVID.PROCESS_PROGRESS, "ProcessProgress", "SV", Fmt.U1, "%", "目前晶圓加工進度"),
]}

EC_DEFS: dict[int, VariableDef] = {d.vid: d for d in [
    VariableDef(ECID.ESTABLISH_COMM_TIMEOUT, "EstablishCommTimeout", "EC", Fmt.U2, "s",
                "S1F13 重送間隔 (WAIT DELAY 時間)", 1, 120, 5),
    VariableDef(ECID.TARGET_TEMP_SETPOINT, "TargetTempSetpoint", "EC", Fmt.F4, "degC",
                "製程目標溫度；必須低於 MaxTempAlarmLimit - 20 (Interlock)", 25, 600, 350),
    VariableDef(ECID.MAX_TEMP_ALARM_LIMIT, "MaxTempAlarmLimit", "EC", Fmt.F4, "degC",
                "過溫警報上限，超過即觸發 ALID 1001 並切斷加熱器", 100, 650, 450),
    VariableDef(ECID.VACUUM_PUMP_TIMEOUT, "VacuumPumpTimeout", "EC", Fmt.U2, "s",
                "SETUP 階段抽真空最長允許時間，逾時觸發 ALID 1002", 5, 120, 15),
]}

CE_DEFS: dict[int, tuple[str, str]] = {
    CEID.CONTROL_STATE_CHANGED: ("ControlStateChanged", "Control State 任何轉移"),
    CEID.PROCESS_STARTED: ("ProcessStarted", "收到 START 並進入 SETUP"),
    CEID.PROCESS_COMPLETED: ("ProcessCompleted", "晶圓加工完成回到 IDLE"),
    CEID.PROCESS_ABORTED: ("ProcessAborted", "ABORT 指令或重大警報中斷製程"),
    CEID.RECIPE_LOADED: ("RecipeLoaded", "PP-SELECT 成功載入配方"),
    CEID.PROCESS_STATE_CHANGED: ("ProcessStateChanged", "Process State 任何轉移"),
    CEID.PROCESS_STOPPED: ("ProcessStopped", "STOP 指令正常停止"),
    CEID.ALARM_SET: ("AlarmSet", "任何 Alarm 發生"),
    CEID.ALARM_CLEARED: ("AlarmCleared", "任何 Alarm 解除"),
}
# 預設啟用的事件（ProcessStateChanged 量大，預設停用，由 Host 以 S2F37 自行開啟）
CE_DEFAULT_ENABLED = {int(c) for c in CE_DEFS if c != CEID.PROCESS_STATE_CHANGED}


@dataclass(frozen=True)
class AlarmDef:
    alid: int
    name: str
    altx: str
    category: int   # ALCD bit1-7
    clear_hint: str


ALARM_DEFS: dict[int, AlarmDef] = {a.alid: a for a in [
    AlarmDef(ALID.CHAMBER_OVER_TEMP, "ChamberOverTemp", "Chamber Over-Temperature", 2,
             "腔體溫度需降至 MaxTempAlarmLimit - 30°C 以下"),
    AlarmDef(ALID.VACUUM_PUMP_TIMEOUT, "VacuumPumpTimeout", "Vacuum Pump Timeout", 4,
             "需排除真空泵浦故障"),
    AlarmDef(ALID.EMO_TRIGGERED, "EmoTriggered", "Emergency Stop (EMO) Triggered", 1,
             "需釋放 EMO 緊急停止按鈕"),
]}


@dataclass(frozen=True)
class Recipe:
    ppid: str
    desc: str
    pressure: float     # 製程壓力 Torr
    duration: float     # 加工時間 s


RECIPES: dict[str, Recipe] = {r.ppid: r for r in [
    Recipe("ETCH_OXIDE_01", "SiO2 乾式蝕刻 (CF4/CHF3)", 0.05, 15),
    Recipe("CVD_SIN_02", "PECVD SiN 沉積", 1.5, 20),
    Recipe("ASH_PR_03", "光阻灰化 (O2 Plasma)", 0.8, 10),
]}
