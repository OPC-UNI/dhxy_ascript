"""workflows.team_flow：组队流程编排的共享实现测试。"""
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


def test_check_team_with_retry_known_leader_unclear_keeps_leader(monkeypatch):
    """已确认队长 + 身份未决（菜单打不开）：不返回非队长，保持队长重试。

    用户 2026-11-14：瞬态两三次失败不能把队长降级；只有明确证据
    （菜单无队伍信息 / 面板无解散队伍）才判非队长。
    """
    calls = []
    monkeypatch.setattr(
        team_flow.TeamFlow, "check_team_ready",
        lambda self, win, create_if_missing=False, **kw:
        calls.append(1) or ("not_leader", "队长无法判定（组队菜单未打开）"))
    monkeypatch.setattr(team_flow.team, "known_leader", lambda: True)
    monkeypatch.setattr(team_flow, "log", lambda *a, **k: None)
    monkeypatch.setattr(team_flow, "time", type(
        "T", (), {"sleep": staticmethod(lambda s: None),
                  "time": staticmethod(lambda: 0.0)})())
    status, info = _flow().check_team_with_retry(object())
    assert status == "wait"
    assert "已确认队长" in info
    assert len(calls) == 3  # 仍先做满瞬态重试


def test_check_team_ready_defers_in_battle(monkeypatch):
    """战斗中不开组队菜单、不判身份（2026-11-26 队长误转保持模式教训）。"""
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


def test_check_team_ready_invalidates_result_if_battle_starts(monkeypatch):
    """检查期间开打：确定性「未组队」结论作废，不写悬浮层。"""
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


def test_monitor_apply_checked_separately_from_team_check(monkeypatch):
    """申请检查与队伍信息检查分开（用户 2026-12-17）：缺人等待期间
    zudui_item2 命中即立即补人（不等 10s 队伍检查间隔）；队伍信息检查
    仍按 check_retry_interval 节奏；补人成功后立即重查队伍并返回。"""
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


def test_wait_apply_pending_returns_early_when_apply_appears(monkeypatch):
    """预检 wait 后的间隔等待：独立快查有申请立即返回 True，无申请等满。"""
    clock = _patch_fast_env(monkeypatch)
    monkeypatch.setattr(
        team_flow.team, "has_pending_apply",
        lambda img: clock.t >= 1002.0)
    flow = _flow()
    t0 = clock.t
    assert flow.wait_apply_pending(_Win(), 10) is True
    assert 1.0 <= clock.t - t0 <= 3.5
    monkeypatch.setattr(team_flow.team, "has_pending_apply", lambda img: False)
    t1 = clock.t
    assert flow.wait_apply_pending(_Win(), 3) is False
    assert clock.t - t1 >= 3.0


