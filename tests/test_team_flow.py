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


