using SemiGem.Gem;

namespace SemiGem.Core.Tests;

public class StateMachineTests
{
    [Fact]
    public void Communication_happy_path_and_hierarchy()
    {
        var sm = GemStateModels.CreateCommunication();
        Assert.Equal(["DISABLED"], sm.Path());

        sm.Fire(CommTrigger.Enable);
        Assert.Equal(["ENABLED", "NOT_COMMUNICATING", "WAIT_CRA"], sm.Path());

        sm.Fire(CommTrigger.CraFailed);      // T3 逾時
        sm.Fire(CommTrigger.DelayExpired);   // 重送 S1F13
        sm.Fire(CommTrigger.CraReceived);
        Assert.Equal(CommState.COMMUNICATING, sm.State);
        Assert.Equal(["ENABLED", "COMMUNICATING"], sm.Path());
    }

    [Fact]
    public void Illegal_transition_is_rejected_and_state_is_unchanged()
    {
        var sm = GemStateModels.CreateCommunication();
        var ex = Assert.Throws<TransitionException>(() => sm.Fire(CommTrigger.CraReceived));
        Assert.Equal(CommState.DISABLED, sm.State);
        Assert.Contains("DISABLED 不接受 'CraReceived'", ex.Message);
        Assert.Contains("允許：Enable", ex.Message);
    }

    [Fact]
    public void Control_cannot_jump_from_offline_to_remote()
    {
        var sm = GemStateModels.CreateControl();
        Assert.False(sm.CanFire(ControlTrigger.HostOnlineRemote));  // S1F17 在 EQUIPMENT_OFFLINE 不可用
        Assert.False(sm.TryFire(ControlTrigger.OperatorRemote, out var reason));
        Assert.NotNull(reason);

        sm.Fire(ControlTrigger.OperatorOnline);
        sm.Fire(ControlTrigger.S1F2Remote);
        Assert.Equal(ControlState.ONLINE_REMOTE, sm.State);
        Assert.Equal(5, (int)sm.State);            // SVID ControlState 編碼
        Assert.True(sm.State.IsOnline());

        sm.Fire(ControlTrigger.HostOffline);       // S1F15
        Assert.Equal(["OFFLINE", "HOST_OFFLINE"], sm.Path());
        sm.Fire(ControlTrigger.HostOnlineLocal);   // S1F17
        Assert.Equal(ControlState.ONLINE_LOCAL, sm.State);
    }

    [Fact]
    public void Process_alarm_locks_out_start_until_reset()
    {
        var sm = GemStateModels.CreateProcess();
        sm.Fire(ProcessTrigger.Start);
        sm.Fire(ProcessTrigger.SetupDone);
        sm.Fire(ProcessTrigger.Alarm);
        Assert.Equal(ProcessState.ALARM, sm.State);

        Assert.Equal([ProcessTrigger.AlarmReset], sm.AllowedTriggers());
        Assert.Throws<TransitionException>(() => sm.Fire(ProcessTrigger.Start));

        sm.Fire(ProcessTrigger.AlarmReset);
        Assert.Equal(ProcessState.IDLE, sm.State);
    }

    [Theory]
    [InlineData(ProcessState.SETUP)]
    [InlineData(ProcessState.EXECUTING)]
    [InlineData(ProcessState.PAUSED)]
    public void Abort_is_allowed_from_every_running_state(ProcessState running)
    {
        var sm = GemStateModels.CreateProcess();
        sm.Fire(ProcessTrigger.Start);
        if (running != ProcessState.SETUP) sm.Fire(ProcessTrigger.SetupDone);
        if (running == ProcessState.PAUSED) sm.Fire(ProcessTrigger.PauseExec);
        Assert.Equal(running, sm.State);

        sm.Fire(ProcessTrigger.Abort);
        Assert.Equal(ProcessState.ABORTING, sm.State);
        sm.Fire(ProcessTrigger.AbortDone);
        Assert.Equal(ProcessState.IDLE, sm.State);
    }

    [Fact]
    public void Raises_event_and_records_history()
    {
        var sm = GemStateModels.CreateProcess();
        var seen = new List<string>();
        sm.Transitioned += (_, r) => seen.Add($"{r.Source}->{r.Destination}:{r.Trigger}");

        sm.Fire(ProcessTrigger.Start);
        sm.Fire(ProcessTrigger.Stop);

        Assert.Equal(["IDLE->SETUP:Start", "SETUP->IDLE:Stop"], seen);
        Assert.Equal(2, sm.History.Count);
    }

    [Fact]
    public void Duplicate_transition_definitions_are_rejected()
    {
        Assert.Throws<ArgumentException>(() => new StateMachine<CommState, CommTrigger>("dup", CommState.DISABLED,
        [
            ([CommState.DISABLED], CommTrigger.Enable, CommState.WAIT_CRA),
            ([CommState.DISABLED], CommTrigger.Enable, CommState.COMMUNICATING),
        ]));
    }

    [Fact]
    public void Concurrent_fires_never_corrupt_state()
    {
        // 多執行緒同時嘗試 Start：只有一個會成功，其餘全部被攔截
        var sm = GemStateModels.CreateProcess();
        int ok = 0, rejected = 0;
        Parallel.For(0, 64, i =>
        {
            if (sm.TryFire(ProcessTrigger.Start, out _)) Interlocked.Increment(ref ok);
            else Interlocked.Increment(ref rejected);
        });
        Assert.Equal(1, ok);
        Assert.Equal(63, rejected);
        Assert.Equal(ProcessState.SETUP, sm.State);
    }
}
