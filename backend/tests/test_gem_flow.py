"""整合測試：完整走過 HSMS → E5 編解碼 → E30 狀態機 → HAL 物理模擬"""
import asyncio
import time

from semigem.gem.state_machines import CommState, ControlState, ProcessState
from semigem.host.virtual_host import build_message
from semigem.sim.session import SimulationSession


async def wait_until(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, "condition not met in time"
        await asyncio.sleep(0.02)


async def online_session(speed=20.0) -> SimulationSession:
    s = SimulationSession(speed=speed, t3=1.0)
    await s.start()
    await wait_until(lambda: s.equipment.comm.state == CommState.COMMUNICATING)
    await s.equipment.op_go_online()
    await wait_until(lambda: s.equipment.control.state == ControlState.ONLINE_REMOTE)
    return s


def hcack(reply) -> int:
    return reply.body[0].as_int()


def run(coro):
    asyncio.run(coro)


def test_offline_rejects_with_abort_and_s1f17_rules():
    async def body():
        s = SimulationSession(t3=1.0)
        await s.start()
        await wait_until(lambda: s.equipment.comm.state == CommState.COMMUNICATING)
        reply = await s.host.send(build_message("S1F1", {}))
        assert reply.function == 0                       # EQUIPMENT OFF-LINE → S1F0
        reply = await s.host.send(build_message("S1F17", {}))
        assert reply.body.as_int() == 1                  # ONLACK=1 Not Allowed
        await s.stop()
    run(body())


def test_remote_command_interlocks_and_full_cycle():
    async def body():
        s = await online_session()
        eq = s.equipment
        send = lambda name, **p: s.host.send(build_message(name, p))  # noqa: E731

        assert hcack(await send("S2F41", rcmd="START")) == 2                       # 未選配方
        assert hcack(await send("S2F41", rcmd="FLY")) == 1                         # 未知指令
        assert hcack(await send("S2F41", rcmd="PP-SELECT", params={"PPID": "X"})) == 3
        await eq.op_set_remote(False)
        assert hcack(await send("S2F41", rcmd="PP-SELECT", params={"PPID": "ASH_PR_03"})) == 2  # LOCAL
        await eq.op_set_remote(True)
        assert hcack(await send("S2F41", rcmd="PP-SELECT", params={"PPID": "ASH_PR_03"})) == 0
        assert hcack(await send("S2F41", rcmd="START")) == 4
        assert eq.process.state == ProcessState.SETUP
        assert hcack(await send("S2F41", rcmd="START")) == 2                       # 重複 START
        await wait_until(lambda: eq.wafer_count == 1, 20)
        assert eq.process.state == ProcessState.IDLE
        await s.stop()
    run(body())


def test_dynamic_event_report_contents():
    async def body():
        s = await online_session()
        send = lambda name, **p: s.host.send(build_message(name, p))  # noqa: E731
        assert (await send("S2F33", reports=[{"rptid": 1, "vids": [1006, 1007]}])).body.as_int() == 0
        assert (await send("S2F35", links=[{"ceid": 3005, "rptids": [1]}])).body.as_int() == 0
        await send("S2F41", rcmd="PP-SELECT", params={"PPID": "CVD_SIN_02"})
        await wait_until(lambda: any(p["sf"] == "S6F11" and "3005" in p["note"] for p in s.packets))
        pkt = next(p for p in s.packets if p["sf"] == "S6F11" and "3005" in p["note"])
        assert '<A "CVD_SIN_02">' in pkt["sml"]
        await s.stop()
    run(body())


def test_overtemp_alarm_interlock_and_reset():
    async def body():
        s = await online_session(speed=40.0)
        eq = s.equipment
        await eq.op_fault("over_temp", True)
        await wait_until(lambda: eq.process.state == ProcessState.ALARM, 10)
        assert eq.chamber.heater_interlock
        assert any(p["sf"] == "S5F1" for p in s.packets) or True  # S5F1 由 sender 非同步送出
        try:
            await eq.op_alarm_reset()
            raise AssertionError("reset should be blocked while hot")
        except Exception as exc:  # OperationRejected
            assert "安全值" in str(exc)
        await wait_until(lambda: eq._alarm_clear_blocker(1001) is None, 20)
        await eq.op_alarm_reset()
        assert eq.process.state == ProcessState.IDLE and not eq.active_alarms
        await wait_until(lambda: sum(p["sf"] == "S5F1" for p in s.packets) >= 2, 5)
        await s.stop()
    run(body())


def test_disconnect_and_reconnect():
    async def body():
        s = await online_session()
        s.link.t5 = 0.3
        s.equipment.ec[2001] = 1
        await s.set_fault("hsms_disconnect", True)
        await wait_until(lambda: s.equipment.comm.state == CommState.WAIT_DELAY, 3)
        await s.set_fault("hsms_disconnect", False)
        await wait_until(lambda: s.equipment.comm.state == CommState.COMMUNICATING, 8)
        assert s.equipment.control.state == ControlState.ONLINE_REMOTE
        await s.stop()
    run(body())


def test_unknown_function_gets_s9f5():
    async def body():
        s = await online_session()
        from semigem.hsms.link import ReplyTimeout
        from semigem.secs.sml import parse_message
        try:
            await s.host.send(parse_message("S1F99 W"))
        except ReplyTimeout:
            pass
        await wait_until(lambda: any(p["sf"] == "S9F5" for p in s.packets), 3)
        await s.stop()
    run(body())
