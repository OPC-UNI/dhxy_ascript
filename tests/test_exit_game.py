"""退出游戏流程：队伍处理/多 Tab 切换/客户端关闭（全部桩，不碰真实窗口）。"""
from PIL import Image

from src.device import exit_game


class FakeWin:
    def __init__(self, tabs=("1",)):
        self.tabs = list(tabs)
        self.captures = 0

    def capture(self, force_activate=False):
        self.captures += 1
        return Image.new("RGB", (20, 20), "white")


class WindowSeq:
    def __init__(self, values):
        self.values = list(values)
        self.index = 0

    def __call__(self):
        if self.index < len(self.values):
            value = self.values[self.index]
            self.index += 1
            return value
        return self.values[-1] if self.values else None


def _patch_tabs(monkeypatch, state):
    monkeypatch.setattr(exit_game.game, "list_tab_windows",
                        lambda win: [{"id": tid} for tid in state["tabs"]])
    monkeypatch.setattr(exit_game.tab_group, "current_tab_id",
                        lambda win: state["cur"])

    def switch(_win):
        tabs = state["tabs"]
        if state["cur"] not in tabs or len(tabs) < 2:
            return None
        idx = tabs.index(state["cur"])
        state["cur"] = tabs[(idx + 1) % len(tabs)]
        return state["cur"]

    monkeypatch.setattr(exit_game.tab_group, "switch_next_logged", switch)


def test_member_leaves_then_leader_disbands(monkeypatch):
    state = {"tabs": ["1", "2"], "cur": "1"}
    _patch_tabs(monkeypatch, state)
    results = [(True, "已离开队伍"), (True, "已解散队伍")]
    calls = []

    def leave(_win):
        calls.append(state["cur"])
        return results.pop(0)

    monkeypatch.setattr(exit_game.team, "leave_or_disband_team", leave)
    ok, info = exit_game.leave_teams_for_exit(FakeWin(["1", "2"]))
    assert ok is True
    assert "已解散队伍" in info
    assert calls == ["1", "2"]


def test_exit_client_three_tabs_shrink(monkeypatch):
    """队长 Tab 先退出后剩两个 Tab：每次重新枚举并继续退出剩余 Tab。"""
    win1 = FakeWin(["1", "2", "3"])
    win2 = FakeWin(["2", "3"])
    win3 = FakeWin(["3"])
    calls = []
    monkeypatch.setattr(exit_game, "_open_and_click_exit",
                        lambda w: (calls.append(w), (True, "ok"))[1])
    monkeypatch.setattr(
        exit_game.game, "find_main_window",
        WindowSeq([win1, win2, win2, win3, win3, None]))
    monkeypatch.setattr(exit_game.game, "list_tab_windows",
                        lambda w: [{"id": tid} for tid in w.tabs])
    monkeypatch.setattr(exit_game.time, "sleep", lambda s: None)
    ok, info = exit_game.exit_client(win1)
    assert ok is True
    assert len(calls) == 3


def test_pick_shutdown_option_whitelist_then_first():
    """关机前置选项选择：白名单安全词优先（取消优先于确定），无命中点第一个。"""
    assert exit_game.pick_shutdown_option(["确定", "取消"]) == 1
    assert exit_game.pick_shutdown_option(["继续", "好的"]) == 1
    assert exit_game.pick_shutdown_option(["接受", "继续"]) == 0
    assert exit_game.pick_shutdown_option([]) == -1


