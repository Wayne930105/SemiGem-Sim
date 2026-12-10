"""
SEMI E30 GEM 狀態機引擎
=======================

設計原則
--------
1. **表驅動 (Table-driven)**：所有合法轉移以 (來源狀態, 觸發事件) -> 目標狀態 明確列出，
   沒有列在表中的組合一律視為非法轉移並拋出 `TransitionError`（附帶原因），
   絕不允許「隱性」或「順便」的狀態跳躍。
2. **階層式狀態 (Hierarchical)**：E30 的狀態模型是巢狀的 (例如 ENABLED > NOT COMMUNICATING > WAIT CRA)。
   本實作以「葉狀態 (leaf state)」作為唯一真實狀態，並以 PARENTS 表描述其祖先，
   避免同時維護多個變數導致不一致。
3. **非同步安全 (Async-safe)**：狀態機本身是純同步物件；所有 `fire()` 呼叫都必須在
   `GemEquipment.lock` (asyncio.Lock) 的臨界區內進行，由上層保證序列化。
4. **可觀測 (Observable)**：每次轉移都通知 listener，用於觸發 CEID、推播 UI 與寫入稽核紀錄。
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Iterable


class TransitionError(Exception):
    """非法狀態轉移。reason 會回傳給 UI / 記錄於 Interlock Log"""

    def __init__(self, machine: str, state: str, trigger: str, reason: str = "") -> None:
        self.machine, self.state, self.trigger = machine, state, trigger
        self.reason = reason or f"{machine}: 狀態 {state} 不允許觸發 '{trigger}'"
        super().__init__(self.reason)


@dataclass(frozen=True)
class TransitionRecord:
    machine: str
    source: str
    dest: str
    trigger: str
    ts: float


Listener = Callable[["StateMachine", str, str, str], None]


class StateMachine:
    def __init__(self, name: str, initial: Enum,
                 transitions: Iterable[tuple[Iterable[Enum] | Enum, str, Enum]],
                 parents: dict[Enum, list[str]] | None = None) -> None:
        self.name = name
        self.state = initial
        self.parents = parents or {}
        self._table: dict[tuple[Enum, str], Enum] = {}
        for sources, trigger, dest in transitions:
            srcs = [sources] if isinstance(sources, Enum) else list(sources)
            for src in srcs:
                key = (src, trigger)
                if key in self._table:
                    raise ValueError(f"duplicate transition {key}")
                self._table[key] = dest
        self._listeners: list[Listener] = []
        self.history: list[TransitionRecord] = []

    def add_listener(self, fn: Listener) -> None:
        self._listeners.append(fn)

    def can(self, trigger: str) -> bool:
        return (self.state, trigger) in self._table

    def allowed_triggers(self) -> list[str]:
        return sorted(t for (s, t) in self._table if s == self.state)

    def fire(self, trigger: str) -> Enum:
        dest = self._table.get((self.state, trigger))
        if dest is None:
            allowed = ", ".join(self.allowed_triggers()) or "(none)"
            raise TransitionError(self.name, self.state.value, trigger,
                                  f"{self.name} 狀態機：{self.state.value} 不接受 '{trigger}'（允許：{allowed}）")
        source = self.state
        self.state = dest
        self.history.append(TransitionRecord(self.name, source.value, dest.value, trigger, time.time()))
        del self.history[:-200]
        for fn in self._listeners:
            fn(self, source.value, dest.value, trigger)
        return dest

    def path(self) -> list[str]:
        return [*self.parents.get(self.state, []), self.state.value]

    def edges(self) -> list[dict]:
        return [{"from": s.value, "trigger": t, "to": d.value} for (s, t), d in self._table.items()]


# =====================================================================================
# 1. Communication State Model (E30 §4.2)
# =====================================================================================
class CommState(str, Enum):
    DISABLED = "DISABLED"
    WAIT_CRA = "WAIT_CRA"            # 已送出 S1F13，等待 S1F14 (Establish Comm Request Ack)
    WAIT_DELAY = "WAIT_DELAY"        # 失敗後等待 EstablishCommunicationsTimeout 再重送
    COMMUNICATING = "COMMUNICATING"


def make_comm_sm() -> StateMachine:
    C = CommState
    not_comm = [C.WAIT_CRA, C.WAIT_DELAY]
    return StateMachine(
        "Communication", C.DISABLED,
        [
            (C.DISABLED, "enable", C.WAIT_CRA),                    # 操作員 Enable → 立即送 S1F13
            ([C.WAIT_CRA, C.WAIT_DELAY, C.COMMUNICATING], "disable", C.DISABLED),
            (C.WAIT_CRA, "cra_received", C.COMMUNICATING),         # 收到 S1F14 COMMACK=0
            (C.WAIT_CRA, "cra_failed", C.WAIT_DELAY),              # T3 逾時 / COMMACK≠0 / 線路中斷
            (C.WAIT_DELAY, "delay_expired", C.WAIT_CRA),           # 延遲到期 → 重送 S1F13
            (not_comm, "host_cr_accepted", C.COMMUNICATING),       # Host 主動送 S1F13，設備回 COMMACK=0
            (C.COMMUNICATING, "comm_failure", C.WAIT_DELAY),       # HSMS 斷線 / 通訊失敗
        ],
        parents={
            C.DISABLED: [],
            C.WAIT_CRA: ["ENABLED", "NOT_COMMUNICATING"],
            C.WAIT_DELAY: ["ENABLED", "NOT_COMMUNICATING"],
            C.COMMUNICATING: ["ENABLED"],
        },
    )


# =====================================================================================
# 2. Control State Model (E30 §4.3)
# =====================================================================================
class ControlState(str, Enum):
    EQUIPMENT_OFFLINE = "EQUIPMENT_OFFLINE"
    ATTEMPT_ONLINE = "ATTEMPT_ONLINE"
    HOST_OFFLINE = "HOST_OFFLINE"
    ONLINE_LOCAL = "ONLINE_LOCAL"
    ONLINE_REMOTE = "ONLINE_REMOTE"

    @property
    def code(self) -> int:
        """SVID ControlState 的 E30 慣用編碼"""
        return {"EQUIPMENT_OFFLINE": 1, "ATTEMPT_ONLINE": 2, "HOST_OFFLINE": 3,
                "ONLINE_LOCAL": 4, "ONLINE_REMOTE": 5}[self.value]

    @property
    def is_online(self) -> bool:
        return self in (ControlState.ONLINE_LOCAL, ControlState.ONLINE_REMOTE)


def make_control_sm() -> StateMachine:
    S = ControlState
    online = [S.ONLINE_LOCAL, S.ONLINE_REMOTE]
    return StateMachine(
        "Control", S.EQUIPMENT_OFFLINE,
        [
            (S.EQUIPMENT_OFFLINE, "operator_online", S.ATTEMPT_ONLINE),   # 操作員切 ON-LINE → 送 S1F1
            (S.ATTEMPT_ONLINE, "s1f2_local", S.ONLINE_LOCAL),             # 收到 S1F2 且旋鈕在 LOCAL
            (S.ATTEMPT_ONLINE, "s1f2_remote", S.ONLINE_REMOTE),           # 收到 S1F2 且旋鈕在 REMOTE
            (S.ATTEMPT_ONLINE, "attempt_failed", S.EQUIPMENT_OFFLINE),    # S1F0 / T3 逾時
            ([*online, S.HOST_OFFLINE, S.ATTEMPT_ONLINE], "operator_offline", S.EQUIPMENT_OFFLINE),
            (online, "host_offline", S.HOST_OFFLINE),                     # Host S1F15
            (S.HOST_OFFLINE, "host_online_local", S.ONLINE_LOCAL),        # Host S1F17
            (S.HOST_OFFLINE, "host_online_remote", S.ONLINE_REMOTE),
            (S.ONLINE_REMOTE, "operator_local", S.ONLINE_LOCAL),
            (S.ONLINE_LOCAL, "operator_remote", S.ONLINE_REMOTE),
        ],
        parents={
            S.EQUIPMENT_OFFLINE: ["OFFLINE"], S.ATTEMPT_ONLINE: ["OFFLINE"], S.HOST_OFFLINE: ["OFFLINE"],
            S.ONLINE_LOCAL: ["ONLINE"], S.ONLINE_REMOTE: ["ONLINE"],
        },
    )


# =====================================================================================
# 3. Equipment Process State Model（製程狀態機，設備自訂，E30 未規範細節）
# =====================================================================================
class ProcessState(str, Enum):
    IDLE = "IDLE"
    SETUP = "SETUP"            # 抽真空 + 升溫，等待腔體條件到位
    EXECUTING = "EXECUTING"    # 晶圓加工中（倒數計時）
    PAUSED = "PAUSED"          # 暫停：維持腔體條件，計時凍結
    ABORTING = "ABORTING"      # 強制中止：緊急破真空 / 關閉加熱
    ALARM = "ALARM"            # 重大警報：鎖定 START，須 Alarm Reset 復歸

    @property
    def code(self) -> int:
        return list(ProcessState).index(self) + 1


def make_process_sm() -> StateMachine:
    P = ProcessState
    running = [P.SETUP, P.EXECUTING, P.PAUSED]
    return StateMachine(
        "Process", P.IDLE,
        [
            (P.IDLE, "start", P.SETUP),
            (P.SETUP, "setup_done", P.EXECUTING),
            (P.EXECUTING, "complete", P.IDLE),
            (P.SETUP, "pause", P.PAUSED),
            (P.EXECUTING, "pause_exec", P.PAUSED),
            (P.PAUSED, "resume_setup", P.SETUP),
            (P.PAUSED, "resume_exec", P.EXECUTING),
            (running, "stop", P.IDLE),
            (running, "abort", P.ABORTING),
            (P.ABORTING, "abort_done", P.IDLE),
            ([P.IDLE, *running, P.ABORTING], "alarm", P.ALARM),
            (P.ALARM, "alarm_reset", P.IDLE),
        ],
    )
