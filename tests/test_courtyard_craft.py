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
    """craft_item 路径：①已打造过提示 → 成功退出、不再确认/等待；
    ②面板未出现 → 失败返回并关闭残留面板（失败收尾）；
    ③聚灵台模板搜索前若庭院小地图仍开 → 走 trusted 关闭（无底部筛选行
    的庭院地图窗口普通关不掉，2026-12-23）；
    ⑥背包全格悬停的目录排除（family 为空不误排未分类已登记物品）。"""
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
    # 宝宝装备类别只认宝宝装备提示框：人物装备胸甲【等级】二级不算
    # （2026-12-30 实机误报），宝宝装备「宝宝的…」+「等级：1级」才算。
    player_equip = ["胸甲", "铁的背心甲，能增加一些防御", "【等级】二级",
                    "【装备部位】衣服", "【装备角色】男", "【品质】贴身"]
    assert cc._lines_level_hit(player_equip, 1, 2,
                               category="宝宝装备") is None
    assert cc._lines_level_hit(["木剑", "宝宝的武器，可以增加攻击",
                                "等级：1级"], 1, 2,
                               category="宝宝装备") == "等级：1级"
    assert cc._lines_level_hit(["一级孩子装备"], 1, 2,
                               category="宝宝装备") == "一级孩子装备"
    assert cc._lines_level_hit(["木剑", "宝宝的武器", "等级：3级"], 1, 2,
                               category="宝宝装备") is None

    # ⑥ 背包全格悬停的目录排除：family 为空（具名/全格悬停扫描）时不能
    #    拿空串比对类别——自动录入物品 category 为空，旧写法把它们整批
    #    当候选族排除出 cover，已登记物品逐格悬停（2026-12-30 诊断宝宝
    #    装备 5 格 2 分钟：cover 只剩炼妖石）。整格模板须按中心区裁剪匹配。
    seen = []

    def _fake_match_all(bgr, icon, threshold=0.8, region=None, crop=None):
        seen.append((icon, threshold, crop))
        if icon == "item_bag_5295acc7.png":   # 孔明灯：category=""
            return [(0.99, 100, 200)]
        return []

    monkeypatch.setattr(cc.game_map, "match_frame_all", _fake_match_all)
    pts = cc.give_flow.bag_cover_points("bgr", "", set(),
                                        region=(0, 0, 300, 300))
    assert pts == [(0.99, 100, 200)]
    assert ("item_bag_5295acc7.png", 0.95,
            cc.item_catalog.BAG_CELL_CROP) in seen
    assert all(not icon.startswith("item_zhuangzi")
               for icon, _t, _c in seen)      # 宝宝装备不作排除证据
    # 给与面板非候选类别排除同样按中心区裁剪匹配整格模板
    seen.clear()
    nf = cc.give_flow._nonfamily_cover_points("bgr", "炼妖石", set())
    assert nf == [(100, 200)]
    assert ("item_bag_5295acc7.png", 0.95,
            cc.item_catalog.BAG_CELL_CROP) in seen
    # 全格悬停扫描确实跳过 cover 命中的格中心
    hovers = []
    monkeypatch.setattr(cc.bag, "find_bag_box", lambda win: (100, 100))
    monkeypatch.setattr(cc.bag, "bag_empty_cells", lambda img, anchor: [])
    monkeypatch.setattr(cc.give_flow, "bag_cover_points",
                        lambda bgr, fam, names=(), region=None:
                        [(0.99, 155, 274)])
    monkeypatch.setattr(cc.give_flow, "read_tooltip_lines",
                        lambda win, pt, **k: hovers.append(pt) or [])
    found, hit, tried, skipped = cc._scan_lines_slot(
        None, object(), lambda lines: None, set(), "[T] ")
    assert not found and skipped == 1 and len(hovers) == 23
    assert (155, 274) not in hovers

    # ⑦ 三级不可培养配饰背包预检（2026-12-30 用户：盒子有模板不该再逐格
    #    检查其它物品）：普通款三级佩饰盒子 + 灵力打造款不可培养配饰3 都
    #    有图标模板 → 先模板批量定位（悬停读名复核），模板未命中才退回
    #    类名全格悬停兜底
    acc_icons = {e.icon for e in cc._accessory_icon_entries()}
    assert {cc.item_catalog.item("sanjipeishihezi").icon,
            cc.item_catalog.icon("bag_ef71c7ec")} <= acc_icons
    monkeypatch.setattr(cc.bag, "open_bag", lambda win: (True, "ok"))
    monkeypatch.setattr(cc.bag, "close_bag", lambda win: (True, "ok"))
    icon_scans, alias_scans = [], []
    monkeypatch.setattr(
        cc, "_scan_category_slots",
        lambda win, entries, low, high, tag, family=None, verify=None:
        icon_scans.append(sorted(e.icon for e in entries))
        or (True, "储物格 3「三级佩饰盒子」"))
    monkeypatch.setattr(
        cc, "_scan_alias_slots",
        lambda win, pattern, possible, tag:
        alias_scans.append(1) or (True, "三级佩饰盒子", [], 0, "储物格 3"))
    found, info = cc.bag_has_accessory(None)
    assert found and "三级不可培养配饰" in info and "储物格 3" in info
    assert len(icon_scans) == 1 and alias_scans == []
    assert set(icon_scans[0]) >= acc_icons
    # 模板全未命中 → 退回类名全格悬停兜底（尚未录入模板的打造款形态）
    monkeypatch.setattr(
        cc, "_scan_category_slots",
        lambda *a, **k: (False, "切换 5 个储物格后仍未找到"))
    found, info = cc.bag_has_accessory(None)
    assert found and alias_scans == [1] and "背包找到类名" in info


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


