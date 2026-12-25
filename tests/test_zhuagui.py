"""zhuagui.py：抓鬼任务核心状态判定测试。

覆盖：
- 开打对话框只点对话区绿色「妖孽，受死吧」（追踪面板左区同文案不点）
- 一轮 7 杀：战后任务仍在追踪属正常推进、不判战败（只认落轮回司）；
  follow 注入多杀消失确认轮数 2 与战斗失败回调；暗雷任务 extras 先走
  暗雷状态机（到达→降落→右键走位→遇敌）并置位本轮开打进入标记
- 战斗失败恢复：队长走回领取点直接重新领取（无取消任务流程）；
  任务已消失按本轮完成；非队长转保持模式 + 自动归队
- 返程落点二：长安 (447,23) 附近模板可见即可领取
"""
import difflib

from PIL import Image
import numpy as np
import pytest

from src.tasks import zhuagui


class _Win:
    def capture(self, force_activate=False):
        return None


class _FrameWin:
    def capture(self, force_activate=False):
        return Image.new("RGB", (40, 40))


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


def test_on_battle_end_and_multi_kill_round(monkeypatch):
    """一轮 7 杀：杀完一场任务追踪更新到下一处目标（任务仍在面板）
    不是战败；落轮回司才判失败。follow 注入 2 轮消失确认 + 战斗失败回调。"""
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
    # 第 1-6 杀结束：任务仍在追踪（下一处目标）→ 不判战败
    assert zhuagui._on_battle_end(_Win(), img) is False
    assert zhuagui._battle_failed_reason is None
    # follow 多杀参数：2 轮消失确认（防两场间面板瞬时为空误判完成）
    captured = {}
    monkeypatch.setattr(
        zhuagui.claim_flow, "follow_to_done",
        lambda win, first_items, **kw: captured.update(kw)
        or (True, "ok"))
    assert zhuagui._follow_to_done(_Win())[0] is True
    assert captured["task_gone_polls"] == 2
    assert captured["battle_end_handler"] is zhuagui._on_battle_end
    assert captured["signature_key"] is zhuagui._track_signature_key
    assert captured["signature_ratio"] == zhuagui.TRACK_SIGNATURE_RATIO
    assert captured["extra_dialog_handler"] is zhuagui._extra_dialog_handler
    # 暗雷任务：extras 先走暗雷状态机（到达→降落→右键走位→遇敌），
    # 命中即置位本轮开打进入（整轮完成同样用三界符返程）；未命中回落
    # 开打对话框处理
    monkeypatch.setattr(zhuagui._anlei, "handle_anlei",
                        lambda w, its, tag=None: True)
    zhuagui._fight_via_kanda = False
    assert zhuagui._extra_dialog_handler(_Win(), [], None) is True
    assert zhuagui._fight_via_kanda is True
    monkeypatch.setattr(zhuagui._anlei, "handle_anlei",
                        lambda w, its, tag=None: False)
    zhuagui._fight_via_kanda = False
    monkeypatch.setattr(zhuagui, "_handle_fight_dialog",
                        lambda w, its, img_np: "fight")
    assert zhuagui._extra_dialog_handler(_Win(), [], None) == "fight"
    # 多杀进度签名：只留任务内容行（剥标题），换目标检出、单字误读与
    # 倒计时行过滤；同一行 OCR 拆碎合并后签名不变
    img_np = np.zeros((831, 1378, 3), np.uint8)

    def _items(target, extra=None):
        its = [("抓鬼任务[日常任务]", [20, 240, 180, 259], 0.95),
               (f"请前往大唐境内场景，捉拿{target}（0/160）",
                [20, 262, 360, 281], 0.95)]
        if extra:
            its.append((extra, [20, 284, 180, 303], 0.9))
        return its

    k1 = zhuagui._track_signature_key(_items("幽灵鬼"), img_np)
    k2 = zhuagui._track_signature_key(_items("冤魂鬼"), img_np)
    k_noise = zhuagui._track_signature_key(_items("幽云鬼"), img_np)
    k_timer = zhuagui._track_signature_key(
        _items("幽灵鬼", "剩余时间 00:59"), img_np)
    assert k1 != k2 and k1 == k_timer
    assert difflib.SequenceMatcher(None, k1, k2).ratio() \
        < zhuagui.TRACK_SIGNATURE_RATIO
    assert difflib.SequenceMatcher(None, k1, k_noise).ratio() \
        >= zhuagui.TRACK_SIGNATURE_RATIO
    split = [("抓鬼任务[日常任务]", [20, 240, 180, 259], 0.95),
             ("请前往大唐境内场景，捉拿", [20, 262, 200, 281], 0.95),
             ("幽灵鬼（0/160）", [205, 262, 300, 281], 0.95)]
    assert zhuagui._track_signature_key(split, img_np) == k1


def test_recover_battle_failure_walks_back_and_reclaims(monkeypatch):
    """战斗失败恢复：队长走回领取点直接重新领取（无取消任务流程），
    任务仍在追踪 → 置重新领取标志；任务已消失 → 按本轮完成；
    非队长 → 保持模式 + 自动归队。返程落点二：长安 (447,23) 附近
    模板可见即可领取（位置门与模板宽限轮询覆盖长安落点）。"""
    monkeypatch.setattr(zhuagui, "log", lambda *a, **k: None)
    walks = []
    real_walk = zhuagui._walk_to_claim_spot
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
    # 返程落点二（长安 447,23）：领取地图/领取点判定与「模板可见即到达」
    assert zhuagui._in_claim_map(("地府", 36, 54)) is True
    assert zhuagui._in_claim_map(("长安", 447, 23)) is True
    assert zhuagui._in_claim_map(("大唐境内", 447, 23)) is False
    assert zhuagui._near_claim_spot(("长安", 447, 23), 15) is True
    assert zhuagui._near_claim_spot(("长安", 100, 100), 15) is False
    monkeypatch.setattr(zhuagui, "is_in_battle", lambda w: False)
    monkeypatch.setattr(zhuagui.game_map, "match_frame_np",
                        lambda frame, icon, **k: (100, 100))
    monkeypatch.setattr(zhuagui.game_map, "read_map_position",
                        lambda w, img=None: ("长安", 447, 23))
    ok, _info = real_walk(_FrameWin(), just_returned=False)
    assert ok is True
    # 刚返程模板尚未渲染：位置近给宽限，模板出现即按到达处理
    finds = []
    monkeypatch.setattr(zhuagui.game_map, "match_frame_np",
                        lambda frame, icon, **k: None)
    monkeypatch.setattr(
        zhuagui.game_map, "find_template",
        lambda w, icon: finds.append(icon) or (100, 100))
    ok, _info = real_walk(_FrameWin(), just_returned=True)
    assert ok is True
    assert finds == [zhuagui.LINGQU_ICON]
