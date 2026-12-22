"""zhuagui.py：抓鬼任务核心状态判定测试。

覆盖：
- 开打对话框只点对话区绿色「妖孽，受死吧」（追踪面板左区同文案不点）
- 战斗失败判定：落轮回司=dead；开打进入的战斗结束后任务仍在追踪=task
- 战斗失败恢复：队长走回地府领取点直接重新领取（无取消任务流程）；
  任务已消失按本轮完成；非队长转保持模式 + 自动归队
"""
import numpy as np
import pytest

from src.tasks import zhuagui


class _Win:
    def capture(self, force_activate=False):
        return None


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch):
    monkeypatch.setattr(zhuagui, "_fight_via_kanda", False)
    monkeypatch.setattr(zhuagui, "_fight_cached_used", False)
    monkeypatch.setattr(zhuagui, "_battle_failed_reason", None)
    monkeypatch.setattr(zhuagui, "_battle_recovery_pending", False)
    monkeypatch.setattr(zhuagui, "_reclaim_after_failure", False)
    monkeypatch.setattr(zhuagui, "_task_gone_last_round", False)
    monkeypatch.setattr(zhuagui, "_returned_last_round", False)
    monkeypatch.setattr(zhuagui, "_rejoin_deferred", False)


def _fight_items():
    return [("没想到我躲在这里，也会被你们发现，休想抓我回去。",
             [437, 394, 790, 414], 0.99),
            ("妖孽，受死吧", [443, 431, 537, 450], 0.99),
            ("我认错人了", [444, 458, 517, 479], 0.99)]


def test_handle_fight_dialog_clicks_dialog_option_only(monkeypatch):
    """开打对话框：命中绿色「妖孽，受死吧」→ 点击并标记本轮开打进入；
    追踪面板左区（x<PANEL_MAX_X）同文案不点（防误点任务链接）。"""
    clicks = []
    monkeypatch.setattr(zhuagui, "human_click",
                        lambda w, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(zhuagui, "move_away", lambda w: None)
    monkeypatch.setattr(zhuagui, "log", lambda *a, **k: None)
    monkeypatch.setattr(zhuagui.app_utils, "high_perf_click",
                        lambda *a, **k: False)
    monkeypatch.setattr(zhuagui.app_utils, "fixed_pos_set",
                        lambda *a, **k: None)
    monkeypatch.setattr(zhuagui.task_tracker, "is_green_text",
                        lambda img, rect: True)
    monkeypatch.setattr(zhuagui.task_tracker, "green_text_center",
                        lambda img, rect, prefer_underline=False: (490, 440))
    items = _fight_items()
    img_np = np.zeros((831, 1378, 3), np.uint8)
    assert zhuagui._handle_fight_dialog(_Win(), items, img_np) is True
    assert clicks == [(490, 440)]
    assert zhuagui._fight_via_kanda is True
    # 仅追踪面板左区出现同文案：不点击
    clicks.clear()
    zhuagui._fight_via_kanda = False
    tracker_items = [("妖孽，受死吧", [20, 260, 140, 280], 0.99)]
    assert zhuagui._handle_fight_dialog(_Win(), tracker_items, img_np) is False
    assert clicks == []


def test_on_battle_end_failure_signals(monkeypatch):
    """战斗结束落轮回司=dead；由「妖孽，受死吧」进入的战斗结束后
    任务仍在追踪（首帧后复核一次）=task；随机战斗任务仍在不算失败。"""
    monkeypatch.setattr(zhuagui, "log", lambda *a, **k: None)
    monkeypatch.setattr(zhuagui, "_fight_via_kanda", True)
    monkeypatch.setattr(zhuagui.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    img = np.zeros((10, 10, 3), np.uint8)
    assert zhuagui._on_battle_end(_Win(), img) is True
    assert zhuagui._battle_failed_reason == "dead"
    clock = type("Clock", (), {
        "t": 0.0,
        "sleep": lambda self, s: setattr(self, "t", self.t + s)})()
    monkeypatch.setattr(zhuagui, "time", clock)
    monkeypatch.setattr(zhuagui, "_battle_failed_reason", None)
    monkeypatch.setattr(zhuagui.game_map, "read_map_position",
                        lambda w, img=None: ("大唐境内", 370, 129))
    monkeypatch.setattr(
        zhuagui, "_task_absent_in_frame",
        lambda img: (False, [("抓鬼任务[日常任务]",
                              (20, 240, 180, 260), 0.9)]))
    assert zhuagui._on_battle_end(_Win(), img) is True
    assert zhuagui._battle_failed_reason == "task"
    monkeypatch.setattr(zhuagui, "_battle_failed_reason", None)
    monkeypatch.setattr(zhuagui, "_fight_via_kanda", False)
    assert zhuagui._on_battle_end(_Win(), img) is False


def test_recover_battle_failure_walks_back_and_reclaims(monkeypatch):
    """战斗失败恢复：队长走回地府领取点直接重新领取（无取消任务流程），
    任务仍在追踪 → 置重新领取标志；任务已消失 → 按本轮完成；
    非队长 → 保持模式 + 自动归队。"""
    monkeypatch.setattr(zhuagui, "log", lambda *a, **k: None)
    walks = []
    monkeypatch.setattr(
        zhuagui, "_walk_to_claim_spot",
        lambda w, just_returned=False:
        walks.append(just_returned) or (True, "已到达领取点"))
    monkeypatch.setattr(zhuagui.task_tracker, "has_task",
                        lambda w, title, fallbacks: True)
    status, _info = zhuagui._recover_battle_failure(_Win(), check_team=False)
    assert status == "reclaim"
    assert walks == [False]
    assert zhuagui._reclaim_after_failure is True
    assert zhuagui._task_gone_last_round is True
    assert zhuagui._returned_last_round is True
    # 任务已消失（如胜利后死亡）：按本轮完成
    monkeypatch.setattr(zhuagui, "_reclaim_after_failure", False)
    monkeypatch.setattr(zhuagui, "_task_gone_last_round", False)
    monkeypatch.setattr(zhuagui.task_tracker, "has_task",
                        lambda w, title, fallbacks: False)
    status, _info = zhuagui._recover_battle_failure(_Win(), check_team=False)
    assert status == "completed"
    assert zhuagui._reclaim_after_failure is False
    # 非队长：保持模式 + 自动归队，不走路
    kept = []
    monkeypatch.setattr(
        zhuagui, "_check_team_with_retry",
        lambda w, **k: ("not_leader", "未组队"))
    monkeypatch.setattr(zhuagui.team, "is_definitive_not_leader",
                        lambda info: True)
    monkeypatch.setattr(zhuagui, "_keep_alive",
                        lambda w, info: kept.append(info))
    status, _info = zhuagui._recover_battle_failure(_Win(), check_team=True)
    assert status == "failed"
    assert kept == ["未组队"]
    assert len(walks) == 2
