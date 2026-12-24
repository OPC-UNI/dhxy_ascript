# -*- coding: utf-8 -*-
"""庭院聚灵台打造流程核心路径单测。

覆盖：
1. 游戏提示「已经打造过需要的任务品」→ 按成功返回（不再重复消耗灵气）；
2. 面板 → 打造 → 二次确认 → 进度条消失的完整动作序列；
3. 带区匹配未命中才全帧兜底，且兜底限频（性能规则）。
"""
import types

import cv2
import numpy as np

from src.workflows import courtyard_craft as cc
from src.workflows import follow as fw


class _Win:
    def __init__(self):
        self.rect = types.SimpleNamespace(width=1378, height=831)

    def capture(self, force_activate=False):
        return object()


def _patch_courtyard_entry(monkeypatch, mini_open=False):
    """已在庭院 + 聚灵台对话框已命中的公共桩。"""
    monkeypatch.setattr(cc.game_map, "read_map_position",
                        lambda win: ("高级庭院", 111, 47))
    monkeypatch.setattr(cc.game_map, "is_mini_map_open",
                        lambda win: mini_open)
    monkeypatch.setattr(cc.game_map, "close_world_map",
                        lambda win, quiet=False: (False, "未打开"))
    monkeypatch.setattr(cc, "_move_to_juling", lambda win, pos: (True, "已在聚灵台旁"))
    monkeypatch.setattr(cc, "_click_juling",
                        lambda win: (True, (["聚灵台的灵气储存量：17615/20000"],
                                            None)))
    monkeypatch.setattr(cc, "_log_spirit_info", lambda items: None)
    monkeypatch.setattr(cc.claim_flow, "click_claim_option",
                        lambda *a, **k: True)
    monkeypatch.setattr(cc, "_close_residual_ui", lambda win: False)


def test_craft_item_already_crafted_and_no_panel(monkeypatch):
    """craft_item 三条路径：①已打造过提示 → 成功退出、不再确认/等待；
    ②面板未出现 → 失败返回并关闭残留面板（失败收尾）；
    ③聚灵台模板搜索前若庭院小地图仍开 → 走 trusted 关闭（无底部筛选行
    的庭院地图窗口普通关不掉，2026-12-23）。"""
    _patch_courtyard_entry(monkeypatch)
    monkeypatch.setattr(cc, "_wait_panel_or_done",
                        lambda win: ("already", None))
    called = []
    monkeypatch.setattr(cc, "_wait_confirm_dialog",
                        lambda win: called.append("confirm"))
    ok, info = cc.craft_item(_Win(), "灵宝天威印", prefix="[300环] ")
    assert ok and "已打造过" in info
    assert called == []

    _patch_courtyard_entry(monkeypatch)
    monkeypatch.setattr(cc, "_wait_panel_or_done", lambda win: (None, None))
    closed = []
    monkeypatch.setattr(cc, "_close_residual_ui",
                        lambda win: closed.append(1) or False)
    ok, info = cc.craft_item(_Win(), "灵宝天威印")
    assert not ok and "未出现打造面板" in info
    assert closed == [1]

    _patch_courtyard_entry(monkeypatch, mini_open=True)
    trusted = []
    monkeypatch.setattr(cc.game_map, "close_maps",
                        lambda win, quiet=False, trusted_mini=False:
                        trusted.append(trusted_mini) or True)
    monkeypatch.setattr(cc, "_wait_panel_or_done",
                        lambda win: ("already", None))
    ok, _info = cc.craft_item(_Win(), "灵宝天威印")
    assert ok and trusted == [True]

    # ④ 灵气储存量不足（所需 3000 > 储存 1000）→ 不点打造、不等确认框，
    # 失败收尾关面板并返回「灵气不足」供 300环 改走灵力打造。
    _patch_courtyard_entry(monkeypatch)
    monkeypatch.setattr(cc, "_log_spirit_info", lambda items: 1000)
    monkeypatch.setattr(cc, "_wait_panel_or_done",
                        lambda win: ("panel", (803, 565)))
    monkeypatch.setattr(cc.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(cc, "_read_craft_cost", lambda img, btn: 3000)
    confirms = []
    monkeypatch.setattr(cc, "_wait_confirm_dialog",
                        lambda win: confirms.append(1) or None)
    closed = []
    monkeypatch.setattr(cc, "_close_residual_ui",
                        lambda win: closed.append(1) or False)
    ok, info = cc.craft_item(_Win(), "灵宝天威印")
    assert not ok and "灵气不足" in info and "3000" in info and "1000" in info
    assert confirms == [] and closed == [1]
    # 储量充足（9300 ≥ 3000）时照常选中，不误报灵气不足
    assert cc._select_craft_item(_Win(), None, (803, 565), storage=9300) \
        == (True, "")
    assert cc._select_craft_item(_Win(), None, (803, 565), storage=1000) \
        == (False, "灵气不足：所需灵气 3000，灵气储存量 1000")

    # ⑤ 背包兜底文字行判定：周易灵力打造款/未登记普通款（2026-12-24）
    assert cc._lines_attr_hit(["9-12级炼妖石"], 9, 12) == "9-12级炼妖石"
    assert cc._lines_attr_hit(["抗昏睡 +10.0%"], 9, 12) == "抗昏睡 +10.0%"
    assert cc._lines_attr_hit(["属性13炼妖石"], 9, 12) is None
    assert cc._lines_level_hit(["一级孩子装备"], 1, 2) == "一级孩子装备"
    assert cc._lines_level_hit(["等级：1级"], 1, 2) == "等级：1级"
    assert cc._lines_level_hit(["等级：3级"], 1, 2) is None


def test_wait_progress_done_requires_two_absent_frames(monkeypatch):
    """进度标志：出现后连续两帧未命中才算完成（单帧抖动不误判）。"""
    scores = iter([0.95, 0.95, 0.2, 0.2])
    monkeypatch.setattr(cc.game_map, "best_match_np",
                        lambda bgr, icon, region=None:
                        (next(scores), (0, 0)))
    monkeypatch.setattr(cc.game_map, "bgr_frame", lambda img: None)
    monkeypatch.setattr(cc.time, "sleep", lambda _s: None)
    monkeypatch.setattr(cc.app_utils, "raise_if_aborted", lambda: None)
    ok, info = cc._wait_progress_done(_Win())
    assert ok and "已消失" in info


# ---- 300环物品诊断：背包扫描（用户 2026-11-30）----

class _BagWin:
    def capture(self, force_activate=False):
        return object()


def _patch_bag_scan(monkeypatch):
    """背包扫描公共桩：开/关包、单储物格当前格、无目录排除。"""
    monkeypatch.setattr(cc.bag, "open_bag", lambda win: (True, "ok"))
    monkeypatch.setattr(cc.bag, "close_bag", lambda win: (True, "ok"))
    monkeypatch.setattr(cc.bag, "find_bag_box", lambda win: None)
    monkeypatch.setattr(cc.bag, "find_box_one_close", lambda win: None)
    monkeypatch.setattr(cc.give_flow, "park_cursor", lambda win: None)
    monkeypatch.setattr(cc.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)


