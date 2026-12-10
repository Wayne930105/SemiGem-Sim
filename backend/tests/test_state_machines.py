import pytest

from semigem.gem.reports import ReportManager
from semigem.gem.state_machines import (CommState, ControlState, ProcessState, TransitionError,
                                        make_comm_sm, make_control_sm, make_process_sm)
from semigem.secs.items import Item


def test_comm_model_happy_path_and_illegal():
    sm = make_comm_sm()
    with pytest.raises(TransitionError):
        sm.fire("cra_received")              # DISABLED 不可能收到 CRA
    sm.fire("enable")
    assert sm.state == CommState.WAIT_CRA and sm.path() == ["ENABLED", "NOT_COMMUNICATING", "WAIT_CRA"]
    sm.fire("cra_failed")
    sm.fire("delay_expired")
    sm.fire("cra_received")
    assert sm.state == CommState.COMMUNICATING
    sm.fire("comm_failure")
    assert sm.state == CommState.WAIT_DELAY


def test_control_model_rules():
    sm = make_control_sm()
    with pytest.raises(TransitionError):
        sm.fire("host_offline")              # EQUIPMENT OFF-LINE 不接受 S1F15
    with pytest.raises(TransitionError):
        sm.fire("host_online_remote")        # 只有 HOST OFF-LINE 才接受 S1F17
    sm.fire("operator_online")
    sm.fire("s1f2_remote")
    assert ControlState(sm.state).is_online
    sm.fire("host_offline")
    assert sm.state == ControlState.HOST_OFFLINE
    sm.fire("host_online_local")
    assert sm.state == ControlState.ONLINE_LOCAL


def test_process_model_locks_start_in_alarm():
    sm = make_process_sm()
    sm.fire("start")
    sm.fire("alarm")
    assert sm.state == ProcessState.ALARM
    with pytest.raises(TransitionError):
        sm.fire("start")
    sm.fire("alarm_reset")
    assert sm.state == ProcessState.IDLE


def _rm():
    return ReportManager([1, 2], [1, 2], lambda v: v in (10, 11), lambda v: Item.U4(v))


def test_define_report_is_atomic():
    rm = _rm()
    assert rm.define([(1, [10]), (2, [99])]) == 4     # VID 99 不存在 → 整包拒絕
    assert rm.reports == {}
    assert rm.define([(1, [10, 11])]) == 0
    assert rm.define([(1, [10])]) == 3                # RPTID 已定義
    assert rm.link([(1, [1])]) == 0
    assert rm.link([(1, [1])]) == 3                   # CEID 已連結
    assert rm.link([(9, [1])]) == 4
    assert rm.link([(2, [5])]) == 5
    assert rm.define([(1, [])]) == 0                  # 刪除報告會連帶解除連結
    assert rm.links[1] == []


def test_event_body_snapshot():
    rm = _rm()
    rm.define([(7, [10, 11])])
    rm.link([(2, [7])])
    body = rm.build_event_body(5, 2)
    assert body.to_python() == [5, 2, [[7, [10, 11]]]]
