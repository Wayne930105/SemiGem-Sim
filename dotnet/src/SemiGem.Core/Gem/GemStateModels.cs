namespace SemiGem.Gem;

// =====================================================================================
// 1. Communication State Model (SEMI E30 §4.2)
// =====================================================================================
public enum CommState
{
    DISABLED,
    WAIT_CRA,       // 已送出 S1F13，等待 S1F14
    WAIT_DELAY,     // 失敗後等待 EstablishCommunicationsTimeout 再重送
    COMMUNICATING,
}

public enum CommTrigger
{
    Enable,           // 操作員 Enable → 立即送 S1F13
    Disable,
    CraReceived,      // 收到 S1F14 COMMACK=0
    CraFailed,        // T3 逾時 / COMMACK≠0 / 線路中斷
    DelayExpired,     // 延遲到期 → 重送 S1F13
    HostCrAccepted,   // Host 主動送 S1F13，設備回 COMMACK=0
    CommFailure,      // HSMS 斷線 / 通訊失敗
}

// =====================================================================================
// 2. Control State Model (SEMI E30 §4.3)
// =====================================================================================
public enum ControlState
{
    EQUIPMENT_OFFLINE = 1,   // 數值即 SVID ControlState 的 E30 慣用編碼
    ATTEMPT_ONLINE = 2,
    HOST_OFFLINE = 3,
    ONLINE_LOCAL = 4,
    ONLINE_REMOTE = 5,
}

public enum ControlTrigger
{
    OperatorOnline,     // 操作員切 ON-LINE → 送 S1F1
    S1F2Local,          // 收到 S1F2 且旋鈕在 LOCAL
    S1F2Remote,         // 收到 S1F2 且旋鈕在 REMOTE
    AttemptFailed,      // S1F0 / T3 逾時
    OperatorOffline,
    HostOffline,        // Host S1F15
    HostOnlineLocal,    // Host S1F17
    HostOnlineRemote,
    OperatorLocal,
    OperatorRemote,
}

// =====================================================================================
// 3. Equipment Process State Model（設備自訂，E30 未規範細節）
// =====================================================================================
public enum ProcessState
{
    IDLE = 1,
    SETUP = 2,       // 抽真空 + 升溫，等待腔體條件到位
    EXECUTING = 3,   // 晶圓加工中
    PAUSED = 4,      // 暫停：維持腔體條件，計時凍結
    ABORTING = 5,    // 強制中止：破真空 / 關閉加熱
    ALARM = 6,       // 重大警報：鎖定 START，須 Alarm Reset 復歸
}

public enum ProcessTrigger
{
    Start,
    SetupDone,
    Complete,
    Pause,
    PauseExec,
    ResumeSetup,
    ResumeExec,
    Stop,
    Abort,
    AbortDone,
    Alarm,
    AlarmReset,
}

/// <summary>E30 狀態模型工廠；轉移表與 Python 版 <c>semigem.gem.state_machines</c> 一一對應。</summary>
public static class GemStateModels
{
    public static bool IsOnline(this ControlState s) => s is ControlState.ONLINE_LOCAL or ControlState.ONLINE_REMOTE;

    public static StateMachine<CommState, CommTrigger> CreateCommunication(TimeProvider? clock = null)
    {
        const CommState D = CommState.DISABLED, W = CommState.WAIT_CRA, Y = CommState.WAIT_DELAY, C = CommState.COMMUNICATING;
        return new("Communication", D,
        [
            ([D], CommTrigger.Enable, W),
            ([W, Y, C], CommTrigger.Disable, D),
            ([W], CommTrigger.CraReceived, C),
            ([W], CommTrigger.CraFailed, Y),
            ([Y], CommTrigger.DelayExpired, W),
            ([W, Y], CommTrigger.HostCrAccepted, C),
            ([C], CommTrigger.CommFailure, Y),
        ],
        new Dictionary<CommState, string[]>
        {
            [D] = [],
            [W] = ["ENABLED", "NOT_COMMUNICATING"],
            [Y] = ["ENABLED", "NOT_COMMUNICATING"],
            [C] = ["ENABLED"],
        }, clock);
    }

    public static StateMachine<ControlState, ControlTrigger> CreateControl(TimeProvider? clock = null)
    {
        const ControlState EqOff = ControlState.EQUIPMENT_OFFLINE, Attempt = ControlState.ATTEMPT_ONLINE,
            HostOff = ControlState.HOST_OFFLINE, Local = ControlState.ONLINE_LOCAL, Remote = ControlState.ONLINE_REMOTE;
        return new("Control", EqOff,
        [
            ([EqOff], ControlTrigger.OperatorOnline, Attempt),
            ([Attempt], ControlTrigger.S1F2Local, Local),
            ([Attempt], ControlTrigger.S1F2Remote, Remote),
            ([Attempt], ControlTrigger.AttemptFailed, EqOff),
            ([Local, Remote, HostOff, Attempt], ControlTrigger.OperatorOffline, EqOff),
            ([Local, Remote], ControlTrigger.HostOffline, HostOff),
            ([HostOff], ControlTrigger.HostOnlineLocal, Local),
            ([HostOff], ControlTrigger.HostOnlineRemote, Remote),
            ([Remote], ControlTrigger.OperatorLocal, Local),
            ([Local], ControlTrigger.OperatorRemote, Remote),
        ],
        new Dictionary<ControlState, string[]>
        {
            [EqOff] = ["OFFLINE"], [Attempt] = ["OFFLINE"], [HostOff] = ["OFFLINE"],
            [Local] = ["ONLINE"], [Remote] = ["ONLINE"],
        }, clock);
    }

    public static StateMachine<ProcessState, ProcessTrigger> CreateProcess(TimeProvider? clock = null)
    {
        const ProcessState Idle = ProcessState.IDLE, Setup = ProcessState.SETUP, Exec = ProcessState.EXECUTING,
            Paused = ProcessState.PAUSED, Aborting = ProcessState.ABORTING, Alarm = ProcessState.ALARM;
        ProcessState[] running = [Setup, Exec, Paused];
        return new("Process", Idle,
        [
            ([Idle], ProcessTrigger.Start, Setup),
            ([Setup], ProcessTrigger.SetupDone, Exec),
            ([Exec], ProcessTrigger.Complete, Idle),
            ([Setup], ProcessTrigger.Pause, Paused),
            ([Exec], ProcessTrigger.PauseExec, Paused),
            ([Paused], ProcessTrigger.ResumeSetup, Setup),
            ([Paused], ProcessTrigger.ResumeExec, Exec),
            (running, ProcessTrigger.Stop, Idle),
            (running, ProcessTrigger.Abort, Aborting),
            ([Aborting], ProcessTrigger.AbortDone, Idle),
            ([Idle, .. running, Aborting], ProcessTrigger.Alarm, Alarm),
            ([Alarm], ProcessTrigger.AlarmReset, Idle),
        ], clock: clock);
    }
}
