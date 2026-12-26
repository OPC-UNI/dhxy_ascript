"""guiwang.py：鬼王任务核心判定测试。

覆盖：
- 领取选项/队伍不足 3 人提示/领取成功目的地解析与提示关闭
- 开打选项只点对话区绿色「休要狡辩，看打！」；战斗失败信号（轮回司/任务仍在）
- 阎王书房领取点导航走特殊地图坐标寻路
- 战斗失败恢复：走回领取点重新领取（无取消任务流程）、任务已消失按完成、
  非队长转保持模式 + 自动归队
"""
import numpy as np
import pytest

from src.device.dialog_common import SCREEN_CENTER_POS
from src.tasks import guiwang


class _Win:
    def capture(self, force_activate=False):
        return None


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch):
    monkeypatch.setattr(guiwang, "_fight_via_kanda", False)
    monkeypatch.setattr(guiwang, "_fight_cached_used", False)
    monkeypatch.setattr(guiwang, "_battle_failed_reason", None)
    monkeypatch.setattr(guiwang, "_battle_recovery_pending", False)
    monkeypatch.setattr(guiwang, "_reclaim_after_failure", False)
    monkeypatch.setattr(guiwang, "_task_gone_last_round", False)
    monkeypatch.setattr(guiwang, "_returned_last_round", False)
    monkeypatch.setattr(guiwang, "_rejoin_deferred", False)
    monkeypatch.setattr(guiwang, "log", lambda *a, **k: None)
    monkeypatch.setattr(guiwang, "move_away", lambda w: None)


def _img():
    return np.zeros((831, 1378, 3), np.uint8)


def test_claim_option_team_warning_and_success_dest(monkeypatch):
    """实机领取对话框：绿色选项匹配；成功后提示解析目的地；
    队伍不足提示点屏关闭；无绿字选项的成功提示点屏关闭。"""
    img = _img()
    monkeypatch.setattr(guiwang.task_tracker, "is_green_text",
                        lambda f, rect: True)
    monkeypatch.setattr(
        guiwang.task_tracker, "green_text_center",
        lambda f, rect, prefer_underline=False:
        ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2))
    items = [("在下愿为三界出一份力！", [436, 450, 596, 471], 0.996)]
    found = guiwang._find_claim_option(items, img)
    assert found is not None
    assert found[2] == "在下愿为三界出一份力！"
    assert found[3] is False and found[4] is True  # 非兜底、可缓存
    # 其他选项（取消全队任务）不命中领取 needles
    assert guiwang._find_claim_option(
        [("鬼王厉害，你另请高明（取消玩家全队任务）",
          [437, 468, 731, 486], 0.99)], img) is None
    # 成功提示 + 目的地解析（实机原文分三行 OCR）
    succ = [("刚收到鬼差信报，在蟠桃园(127，141)处发现赤虎鬼王，为免其",
             [438, 360, 940, 380], 0.99),
            ("危害人间，我已下令招募三界有志之士前往捉拿，成功者",
             [438, 380, 940, 400], 0.99),
            ("这事情就有劳阁下了！", [438, 400, 600, 420], 0.99)]
    assert guiwang._claim_success_present(succ) is True
    assert guiwang._parse_dest_from_items(succ)[0] == ("蟠桃园", 127, 141)
    # 收尾无选项页「这就去」：只作关闭判据、不作成功证据；跟踪面板区不命中
    tail = [("这就去", [438, 400, 500, 420], 0.99)]
    assert guiwang._claim_success_present(tail) is False
    assert guiwang._claim_success_close_present(tail) is True
    assert guiwang._claim_success_close_present(succ) is False
    assert guiwang._claim_success_close_present(
        [("这就去", [20, 260, 140, 280], 0.99)]) is False
    clicks = []
    monkeypatch.setattr(guiwang, "human_click",
                        lambda w, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(guiwang.task_tracker, "is_green_text",
                        lambda f, rect: False)
    assert guiwang._dismiss_claim_success_dialog(_Win(), succ, img) is True
    assert clicks == [SCREEN_CENTER_POS]
    # 队伍不足 3 人提示：命中点屏关闭，非本提示不点击
    clicks.clear()
    warn = [("鬼王无比厉害，请多找几位帮手再来找我（队伍成员必须三个或以上）。",
             [436, 381, 913, 401], 0.998)]
    assert guiwang._handle_team_warning(_Win(), warn, img) is True
    assert clicks == [SCREEN_CENTER_POS]
    assert guiwang._handle_team_warning(_Win(), succ, img) is False
    assert clicks == [SCREEN_CENTER_POS]
    # 确认领取后成功对话链关闭：确认帧已含成功提示 → 同帧点屏一次，
    # 下一帧对话框模板消失即返回（共享辅助，对齐修罗确认帧复用）
    dismissed = []
    monkeypatch.setattr(guiwang, "_dismiss_claim_success_dialog",
                        lambda w, it, im: dismissed.append(1) or True)
    monkeypatch.setattr(guiwang.claim_flow, "dialog_frame_score",
                        lambda im: 0.1)
    monkeypatch.setattr(guiwang.claim_flow, "is_in_battle_frame",
                        lambda f: False)

    class _CapWin:
        def capture(self, force_activate=False):
            return object()

    assert guiwang._dismiss_claim_result_dialogs(
        _CapWin(), succ, img) is True
    assert dismissed == [1]


def test_fight_dialog_and_battle_failure_signals(monkeypatch):
    """开打对话框只点对话区绿色选项；战斗结束落轮回司=dead；
    开打进入的战斗结束后任务仍在追踪（复核一次）=task。"""
    clicks = []
    monkeypatch.setattr(guiwang, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(guiwang.app_utils, "high_perf_click",
                        lambda *a, **k: False)
    monkeypatch.setattr(guiwang.app_utils, "fixed_pos_set",
                        lambda *a, **k: None)
    monkeypatch.setattr(guiwang.task_tracker, "is_green_text",
                        lambda img, rect: True)
    monkeypatch.setattr(guiwang.task_tracker, "green_text_center",
                        lambda img, rect, prefer_underline=False: (490, 440))
    img = _img()
    items = [("休要狡辩，看打！", [443, 431, 537, 450], 0.99),
             ("休要多嘴", [444, 458, 517, 479], 0.99)]
    assert guiwang._handle_fight_dialog(_Win(), items, img) is True
    assert clicks == [(490, 440)]
    assert guiwang._fight_via_kanda is True
    # 仅追踪面板左区出现同文案：不点击
    clicks.clear()
    guiwang._fight_via_kanda = False
    tracker_items = [("看打！", [20, 260, 140, 280], 0.99)]
    assert guiwang._handle_fight_dialog(_Win(), tracker_items, img) is False
    assert clicks == []
    # 战斗结束：落轮回司 = dead
    monkeypatch.setattr(guiwang, "time",
                        type("Clock", (), {
                            "sleep": lambda self, s: None,
                            "time": lambda self: 0.0})())
    monkeypatch.setattr(guiwang.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    assert guiwang._on_battle_end(_Win(), img) is True
    assert guiwang._battle_failed_reason == "dead"
    # 开打进入的战斗结束后任务仍在追踪（首帧后复核仍存在）= task
    monkeypatch.setattr(guiwang, "_battle_failed_reason", None)
    monkeypatch.setattr(guiwang, "_fight_via_kanda", True)
    monkeypatch.setattr(guiwang.game_map, "read_map_position",
                        lambda w, img=None: ("大唐境内", 370, 129))
    monkeypatch.setattr(
        guiwang, "_task_absent_in_frame",
        lambda frame: (False, [("鬼王任务[日常任务]",
                                (20, 240, 180, 260), 0.9)]))
    assert guiwang._on_battle_end(_Win(), img) is True
    assert guiwang._battle_failed_reason == "task"
    # 非开打进入的战斗：任务仍在不算失败
    monkeypatch.setattr(guiwang, "_battle_failed_reason", None)
    monkeypatch.setattr(guiwang, "_fight_via_kanda", False)
    assert guiwang._on_battle_end(_Win(), img) is False


def test_claim_spot_navigation_uses_special_map_navigation(monkeypatch):
    """阎王书房无小地图/世界地图标签：领取点导航走
    map_nav.navigate_to_map_coordinate（嵌套特殊地图入口）；手动寻路
    位移启动回调接组号队员血蓝 pass（摄妖香 → 血蓝，用户 2026-12-26）。"""
    calls = []
    kws = []
    monkeypatch.setattr(
        guiwang.map_nav, "navigate_to_map_coordinate",
        lambda win, target, x, y, **kw:
        (calls.append((target, x, y)), kws.append(kw)) and (True, "ok"))
    ok, _info = guiwang._navigate_to_claim_spot(_Win())
    assert ok is True
    assert calls == [("阎王书房", 21, 10)]
    # on_walk_start：摄妖香续用 → 组号队员血蓝 pass
    events = []
    monkeypatch.setattr(
        guiwang.follow, "maybe_sheyaoxiang",
        lambda w: events.append("sheyaoxiang"))
    monkeypatch.setattr(guiwang.tab_group, "active", lambda: True)
    monkeypatch.setattr(guiwang.tab_group, "member_bars_pass",
                        lambda w: events.append("bars"))
    kws[0]["on_walk_start"]()
    assert events == ["sheyaoxiang", "bars"]
    monkeypatch.setattr(guiwang.map_nav, "navigate_to_map_coordinate",
                        lambda *a, **k: (False, "未触发传送"))
    ok, info = guiwang._navigate_to_claim_spot(_Win())
    assert ok is False and "未触发传送" in info
    # 站在远处 (1,12) 时即使「任务」模板可见也必须走过去（阎王书房小
    # 房间整屏可见）；坐标到领取点附近才免寻路
    class _ImgWin:
        def capture(self, force_activate=False):
            return np.zeros((831, 1378, 3), np.uint8)
    monkeypatch.setattr(guiwang, "is_in_battle", lambda w: False)
    monkeypatch.setattr(guiwang.game_map, "match_frame_np",
                        lambda frame, icon, **k: (900, 500))
    monkeypatch.setattr(guiwang.game_map, "read_map_position",
                        lambda w, img=None: ("阎王书房", 1, 12))
    calls.clear()
    monkeypatch.setattr(guiwang.map_nav, "navigate_to_map_coordinate",
                        lambda win, target, x, y, **kw:
                        calls.append((target, x, y)) or (True, "ok"))
    ok, _info = guiwang._walk_to_claim_spot(_ImgWin())
    assert ok is True and calls == [("阎王书房", 21, 10)]
    monkeypatch.setattr(guiwang.game_map, "read_map_position",
                        lambda w, img=None: ("阎王书房", 21, 10))
    calls.clear()
    ok, info = guiwang._walk_to_claim_spot(_ImgWin())
    assert ok is True and calls == []
    assert "领取点附近" in info
    # 无快捷追踪的按目的地坐标手动寻路：同样挂行走起步回调
    kws.clear()
    monkeypatch.setattr(
        guiwang.map_nav, "navigate_to_map_coordinate",
        lambda win, target, x, y, **kw:
        (calls.append((target, x, y)), kws.append(kw)) and (False, "无标定"))
    ok, info = guiwang._manual_nav_round(_Win(), ("蟠桃园", 127, 141))
    assert ok is False and "无标定" in info
    assert kws and "on_walk_start" in kws[0]


def test_recover_battle_failure_walks_back_and_reclaims(monkeypatch):
    """战斗失败恢复：队长走回阎王书房领取点直接重新领取；
    任务已消失按本轮完成；非队长转保持模式 + 自动归队。"""
    walks = []
    monkeypatch.setattr(
        guiwang, "_walk_to_claim_spot",
        lambda w, just_returned=False:
        walks.append(just_returned) or (True, "已到达领取点"))
    monkeypatch.setattr(guiwang.task_tracker, "has_task",
                        lambda w, title, fallbacks: True)
    status, _info = guiwang._recover_battle_failure(_Win(), check_team=False)
    assert status == "reclaim"
    assert walks == [False]
    assert guiwang._reclaim_after_failure is True
    assert guiwang._task_gone_last_round is True
    assert guiwang._returned_last_round is True
    # 任务已消失（如胜利后死亡）：按本轮完成
    monkeypatch.setattr(guiwang, "_reclaim_after_failure", False)
    monkeypatch.setattr(guiwang, "_task_gone_last_round", False)
    monkeypatch.setattr(guiwang.task_tracker, "has_task",
                        lambda w, title, fallbacks: False)
    status, _info = guiwang._recover_battle_failure(_Win(), check_team=False)
    assert status == "completed"
    assert guiwang._reclaim_after_failure is False
    # 非队长：保持模式 + 自动归队，不走路
    kept = []
    monkeypatch.setattr(
        guiwang, "_check_team_with_retry",
        lambda w, **k: ("not_leader", "未组队"))
    monkeypatch.setattr(guiwang.team, "is_definitive_not_leader",
                        lambda info: True)
    monkeypatch.setattr(guiwang, "_keep_alive",
                        lambda w, info: kept.append(info))
    status, _info = guiwang._recover_battle_failure(_Win(), check_team=True)
    assert status == "failed"
    assert kept == ["未组队"]
    assert len(walks) == 2
