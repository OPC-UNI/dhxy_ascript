"""workflows.team_flow：组队流程编排的共享实现测试。"""
import time

import pytest

from src.device import silent_click
from src.workflows import team_flow


@pytest.fixture(autouse=True)
def _not_in_battle(monkeypatch):
    """默认非战斗（战斗门单独用例覆盖）：_in_battle 不在单测里截窗。"""
    monkeypatch.setattr(team_flow, "_in_battle", lambda win: False)


def _flow(**overrides):
    kwargs = dict(prefix="[测试]", min_members=5,
                  auto_rejoin=lambda: False, shout_text=lambda: "")
    kwargs.update(overrides)
    return team_flow.TeamFlow(**kwargs)


def test_check_team_guards_known_leader_and_battle_defer(monkeypatch):
    """队伍检查守卫：
    (a) 已确认队长 + 身份未决（菜单打不开）：不返回非队长，保持队长重试
        （用户 2026-11-14：瞬态失败不能把队长降级；只有明确证据才判非队长）；
    (b) 战斗中不开组队菜单、不判身份（2026-11-26 队长误转保持模式教训）；
    (c) 检查期间开打：确定性「未组队」结论作废，不写悬浮层。
    """
    # (a)
    with monkeypatch.context() as m:
        calls = []
        m.setattr(
            team_flow.TeamFlow, "check_team_ready",
            lambda self, win, create_if_missing=False, **kw:
            calls.append(1) or ("not_leader", "队长无法判定（组队菜单未打开）"))
        m.setattr(team_flow.team, "known_leader", lambda: True)
        m.setattr(team_flow, "log", lambda *a, **k: None)
        m.setattr(team_flow, "time", type(
            "T", (), {"sleep": staticmethod(lambda s: None),
                      "time": staticmethod(lambda: 0.0)})())
        status, info = _flow().check_team_with_retry(object())
        assert status == "wait"
        assert "已确认队长" in info
        assert len(calls) == 3  # 仍先做满瞬态重试
    # (b)
    checks = []
    monkeypatch.setattr(team_flow, "_in_battle", lambda win: True)
    monkeypatch.setattr(team_flow.team, "check_team_min",
                        lambda *a, **k: checks.append(1))
    status, info = _flow().check_team_ready(object())
    assert status == "not_leader"
    assert info == team_flow.BATTLE_DEFER_INFO
    # 顺延描述不得被当成确定性非队长（否则调用方转保持模式）
    assert not team_flow.team.is_definitive_not_leader(info)
    assert checks == []
    # (c)
    seq = iter([False, True])  # 检查前非战，检查后已开战
    monkeypatch.setattr(team_flow, "_in_battle", lambda win: next(seq))
    overlay = []
    monkeypatch.setattr(
        team_flow.team, "check_team_min",
        lambda *a, **k: ("not_leader", "未组队（菜单中无「队伍信息」）", []))
    monkeypatch.setattr(team_flow.team, "update_overlay_team",
                        lambda *a: overlay.append(a))
    status, info = _flow().check_team_ready(object())
    assert status == "not_leader"
    assert info == team_flow.BATTLE_DEFER_INFO
    assert overlay == []


class _Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def time(self):
        return self.t

    def sleep(self, dt):
        self.t += dt

    def localtime(self, ts=None):
        return time.localtime(self.t if ts is None else ts)


def _patch_fast_env(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(team_flow, "time", clock)
    monkeypatch.setattr(team_flow, "log", lambda *a, **k: None)
    monkeypatch.setattr(team_flow, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(team_flow.battle, "watch_in_battle", lambda: False)
    return clock


class _Win:
    def capture(self, force_activate=False):
        return object()


def test_monitor_apply_and_wait_pending_quick_checks(monkeypatch):
    """申请检查与队伍信息检查分开（用户 2026-12-17）：缺人等待期间
    zudui_item2 命中即立即补人（不等 10s 队伍检查间隔）；队伍信息检查
    仍按 check_retry_interval 节奏；补人成功后立即重查队伍并返回。
    预检 wait 后的间隔等待（wait_apply_pending）：独立快查有申请立即
    返回 True，无申请等满。"""
    clock = _patch_fast_env(monkeypatch)
    t0 = clock.t
    # 队伍检查：前两次缺人（3/5），第三次人满 ready
    checks = []

    def fake_check(self, win, create_if_missing=False):
        checks.append(clock.t)
        if len(checks) <= 2:
            return "wait", "队伍人数不足（3/5，当前: 甲、乙、丙）"
        return "ready", "队伍满足人数要求（5 人）"

    monkeypatch.setattr(team_flow.TeamFlow, "check_team_with_retry", fake_check)
    # 申请在第二次队伍检查（t0+10s）之后才出现；补人后面板清空
    filled = {"done": False}
    monkeypatch.setattr(
        team_flow.team, "has_pending_apply",
        lambda img: (not filled["done"]) and clock.t >= t0 + 12.0)
    fills = []

    def fake_fill(win, target=5, max_allow=1):
        fills.append((clock.t, target, max_allow))
        filled["done"] = True
        return True, "已允许 1 名申请人"

    monkeypatch.setattr(team_flow.team, "fill_team", fake_fill)
    _flow(shout_text=lambda: "").monitor_team_and_fill(_Win())
    assert len(checks) == 3
    assert checks[1] - checks[0] >= 9.5   # 队伍信息检查仍按 10s 节奏
    assert fills and fills[0][1] == 5 and fills[0][2] == 2  # 缺 2 补 2
    # 申请在检查间隔内（t0+12s）被独立快查捕获并立即补人，不等 t0+20s
    assert checks[1] + 1.5 <= fills[0][0] <= checks[1] + 3.5
    assert checks[2] - fills[0][0] < 1.0  # 补人成功后立即重查队伍
    # wait_apply_pending：有申请立即返回，无申请等满
    clock.t = 1000.0
    monkeypatch.setattr(
        team_flow.team, "has_pending_apply",
        lambda img: clock.t >= 1002.0)
    flow = _flow()
    assert flow.wait_apply_pending(_Win(), 10) is True
    assert 1.0 <= clock.t - 1000.0 <= 3.5
    monkeypatch.setattr(team_flow.team, "has_pending_apply", lambda img: False)
    t1 = clock.t
    assert flow.wait_apply_pending(_Win(), 3) is False
    assert clock.t - t1 >= 3.0


def test_team_wait_timeout_gives_up_and_restarts_episode(monkeypatch):
    """组队等待超时（单次连续等待）：达到阈值抛 TeamWaitGiveUp；
    下一次监控（新等待回合）重新起算完整预算，不因上一回合超时立即放弃。"""
    clock = _patch_fast_env(monkeypatch)
    monkeypatch.setattr(team_flow.team, "has_pending_apply", lambda img: False)

    def fake_check(self, win, create_if_missing=False):
        return "wait", "队伍人数不足（3/5，当前: 甲、乙、丙）"

    monkeypatch.setattr(team_flow.TeamFlow, "check_team_with_retry", fake_check)
    flow = _flow(shout_text=lambda: "",
                 wait_policy=lambda: {"timeout_minutes": 2, "deadline": None})
    t0 = clock.t
    with pytest.raises(team_flow.TeamWaitGiveUp) as ei:
        flow.monitor_team_and_fill(_Win())
    assert "超时" in str(ei.value) and "2 分钟" in str(ei.value)
    assert clock.t - t0 >= 120.0
    # 新的等待回合重新起算：第一次检查缺人、10s 后第二次检查人满即返回
    calls = {"n": 0}

    def fake_check2(self, win, create_if_missing=False):
        calls["n"] += 1
        if calls["n"] == 1:
            return "wait", "队伍人数不足（3/5，当前: 甲、乙、丙）"
        return "ready", "队伍满足人数要求（5 人）"

    monkeypatch.setattr(team_flow.TeamFlow, "check_team_with_retry",
                        fake_check2)
    t1 = clock.t
    flow.monitor_team_and_fill(_Win())
    assert calls["n"] == 2
    assert clock.t - t1 < 30.0  # 重查间隔 10s 人满返回，未立即超时


def test_team_wait_deadline_gives_up_and_group_mode_disabled(monkeypatch):
    """到点条件：过每日截止时刻仍在缺人等待立即放弃（开面板前）；
    到点前不命中；组号模式不启用该切换。"""
    clock = _patch_fast_env(monkeypatch)
    now = time.mktime((2026, 12, 25, 18, 0, 0, 0, 0, -1))
    clock.t = now
    checks = []
    monkeypatch.setattr(
        team_flow.TeamFlow, "check_team_with_retry",
        lambda self, win, create_if_missing=False:
        checks.append(1) or ("ready", "队伍满足人数要求（5 人）"))
    monkeypatch.setattr(team_flow.team, "has_pending_apply", lambda img: False)
    flow = _flow(shout_text=lambda: "",
                 wait_policy=lambda: {"timeout_minutes": None,
                                      "deadline": (18, 0)})
    with pytest.raises(team_flow.TeamWaitGiveUp) as ei:
        flow.monitor_team_and_fill(_Win())
    assert "18:00" in str(ei.value)
    assert checks == []  # 在开面板检查前就放弃
    clock.t = now - 60
    assert flow.deadline_give_up_reason() is None  # 到点前不命中
    # 组号模式不启用：同一条件照常等待到人满返回
    clock.t = now
    monkeypatch.setattr(team_flow.tab_group, "active", lambda: True)
    flow.monitor_team_and_fill(_Win())
    assert checks == [1]


def test_team_wait_settings_and_task_wiring():
    """组队等待切换设置：默认关闭、修罗/五倍独立、数值校验、
    策略装配；修罗/五倍主流程注入读取器并捕获放弃异常。"""
    import inspect

    from src.core import schemes, settings
    from src.tasks import wubei, xiuluo

    assert settings.load_xiuluo_team_wait_policy() is None
    assert settings.load_wubei_team_wait_policy() is None
    assert settings.load_xiuluo_team_wait_timeout_minutes() == 30
    assert settings.load_xiuluo_team_wait_deadline_time() == "18:00"
    assert settings.save_xiuluo_team_wait_timeout_minutes(0)["status"] == "error"
    assert settings.save_xiuluo_team_wait_timeout_minutes(361)["status"] == "error"
    assert settings.save_xiuluo_team_wait_deadline_time("25:00")["status"] == "error"
    settings.save_xiuluo_team_wait_timeout_switch(True)
    assert settings.save_xiuluo_team_wait_timeout_minutes(45)["minutes"] == 45
    assert settings.load_xiuluo_team_wait_policy() == {
        "timeout_minutes": 45, "deadline": None}
    assert settings.load_wubei_team_wait_policy() is None  # 两任务互不影响
    settings.save_wubei_team_wait_deadline_switch(True)
    settings.save_wubei_team_wait_deadline_time("19:30")
    assert settings.load_wubei_team_wait_policy() == {
        "timeout_minutes": None, "deadline": (19, 30)}
    spec = schemes._settings_spec()
    assert spec[settings._XIULUO_TEAM_WAIT_TIMEOUT_KEY] is False
    assert spec[settings._WUBEI_TEAM_WAIT_TIMEOUT_MIN_KEY] == 30
    assert spec[settings._WUBEI_TEAM_WAIT_DEADLINE_TIME_KEY] == "18:00"
    # 任务接线：读取器注入 + 主循环捕获（缺失则修罗崩 / 五倍吞成无限异常循环）
    assert xiuluo._team_flow._wait_policy is settings.load_xiuluo_team_wait_policy
    assert wubei._team_flow._wait_policy is settings.load_wubei_team_wait_policy
    assert "except TeamWaitGiveUp" in inspect.getsource(xiuluo.run_loop)
    assert "except TeamWaitGiveUp" in inspect.getsource(wubei.run_loop)


