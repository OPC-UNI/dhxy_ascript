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


def _patch_courtyard_entry(monkeypatch):
    """已在庭院 + 聚灵台对话框已命中的公共桩。"""
    monkeypatch.setattr(cc.game_map, "read_map_position",
                        lambda win: ("高级庭院", 111, 47))
    monkeypatch.setattr(cc, "_move_to_juling", lambda win, pos: (True, "已在聚灵台旁"))
    monkeypatch.setattr(cc, "_click_juling",
                        lambda win: (True, (["聚灵台的灵气储存量：17615/20000"],
                                            None)))
    monkeypatch.setattr(cc, "_log_spirit_info", lambda items: None)
    monkeypatch.setattr(cc.claim_flow, "click_claim_option",
                        lambda *a, **k: True)
    monkeypatch.setattr(cc, "_close_residual_ui", lambda win: False)


def test_craft_item_already_crafted_is_success(monkeypatch):
    """点「我要打造物品」后游戏提示已打造过 → 成功退出、不再确认/等待。"""
    _patch_courtyard_entry(monkeypatch)
    monkeypatch.setattr(cc, "_wait_panel_or_done",
                        lambda win: ("already", None))
    called = []
    monkeypatch.setattr(cc, "_wait_confirm_dialog",
                        lambda win: called.append("confirm"))
    ok, info = cc.craft_item(_Win(), "灵宝天威印", prefix="[300环] ")
    assert ok and "已打造过" in info
    assert called == []


def test_craft_item_panel_confirm_progress(monkeypatch):
    """面板 → 选物 → 打造 → 确认 → 进度条消失 → 关面板。"""
    _patch_courtyard_entry(monkeypatch)
    clicks = []
    monkeypatch.setattr(cc, "_wait_panel_or_done",
                        lambda win: ("panel", (700, 500)))
    monkeypatch.setattr(cc.game_map, "bgr_frame", lambda img: None)
    monkeypatch.setattr(cc, "_select_craft_item", lambda *a: True)
    monkeypatch.setattr(cc, "_wait_confirm_dialog",
                        lambda win: (611, 487,
                                     "你确定要用2400点灵气打造<灵宝天威印>吗？"))
    monkeypatch.setattr(cc, "_wait_progress_done",
                        lambda win: (True, "打造进度条已消失"))
    monkeypatch.setattr(cc, "_close_panel_if_open",
                        lambda win: True)
    monkeypatch.setattr(cc, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    ok, info = cc.craft_item(_Win(), "灵宝天威印")
    assert ok and info == "打造进度条已消失"
    assert clicks == [(700, 500), (611, 487)]


def test_craft_item_no_panel_fails_and_closes_panel(monkeypatch):
    """面板未出现 → 失败返回，并尝试关闭残留面板（失败收尾）。"""
    _patch_courtyard_entry(monkeypatch)
    monkeypatch.setattr(cc, "_wait_panel_or_done", lambda win: (None, None))
    closed = []
    monkeypatch.setattr(cc, "_close_residual_ui",
                        lambda win: closed.append(1) or False)
    ok, info = cc.craft_item(_Win(), "灵宝天威印")
    assert not ok and "未出现打造面板" in info
    assert closed == [1]


def test_craft_item_pauses_follow_round_timer(monkeypatch):
    """打造全程暂停 follow 单轮耗时看门狗（2026-12-06 用户规则）。

    300环 pre_click_handler 在「点击前判定」阶段同步跑完整打造（实机
    92s），旧实现被误报成「同步窗口调用阻塞，疑似游戏窗口无响应」。
    """
    class _Clock:
        t = 1000.0

        @classmethod
        def perf_counter(cls):
            return cls.t

    logs = []
    monkeypatch.setattr(fw, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    monkeypatch.setattr(fw, "time", _Clock)
    timer = fw._RoundTimer("300环")
    timer.start()
    monkeypatch.setattr(fw._ROUND_TIMER_LOCAL, "timer", timer, raising=False)
    _patch_courtyard_entry(monkeypatch)

    def _wait_panel(win):
        _Clock.t += 92.0        # 跑图 + 等打造进度标志
        return ("already", None)

    monkeypatch.setattr(cc, "_wait_panel_or_done", _wait_panel)
    ok, _info = cc.craft_item(_Win(), "灵宝天威印")
    assert ok
    _Clock.t += 0.5
    timer.finish()
    assert logs == []           # 打造 92s 不计入单轮耗时


def test_match_icon_band_then_limited_full_fallback(monkeypatch):
    """条带未命中 → 全帧兜底；限频窗口内不再全帧（性能规则 3）。"""
    calls = []

    def _best(bgr, icon, region=None):
        calls.append(region)
        if region is not None:
            return 0.5, (0, 0)
        return 0.95, (700, 300)

    monkeypatch.setattr(cc.game_map, "best_match_np", _best)
    cc._LAST_FULL_CHECK.clear()
    score, pt = cc._match_icon(None, "x.png", (0, 0, 10, 10), 0.9, "t")
    assert pt == (700, 300) and score == 0.95
    score2, pt2 = cc._match_icon(None, "x.png", (0, 0, 10, 10), 0.9, "t")
    assert pt2 is None
    assert len(calls) == 3      # 带区、全帧兜底、带区（兜底被限频）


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


def test_bag_has_item_searches_registered_craftable(monkeypatch):
    """背包预检：同名多图标（灵宝天威印两款印鉴）逐格批量匹配 → 关包。

    用户 2026-11-28：背包已有任务物品就跳过打造，没有才打造。2026-12-09
    实机：灵宝天威印有橙金/暗红两款图标，预检必须两款都扫（旧款整图带
    数量角标仅 0.68 未命中，裁中心区 0.968）。
    """
    calls = []
    monkeypatch.setattr(cc.bag, "open_bag",
                        lambda win: calls.append("open") or (True, "ok"))
    monkeypatch.setattr(cc.bag, "close_bag",
                        lambda win: calls.append("close") or (True, "ok"))
    scanned = []

    def _scan(win, entries, low, high, tag, family=None, verify=None):
        scanned.append([e.icon for e in entries])
        return True, "当前储物格「灵宝天威印」"

    monkeypatch.setattr(cc, "_scan_category_slots", _scan)
    found, info = cc.bag_has_item(_Win(), "灵宝天威印")
    assert found is True and "背包已有" in info
    assert scanned == [["item_lingbaotianweiyin.png",
                        "item_lingbaotianweiyin_b.png"]]
    assert calls == ["open", "close"]
    # 两款图标都未命中 → 返回 False（调用方继续打造），背包同样已关闭
    monkeypatch.setattr(cc, "_scan_category_slots",
                        lambda *a, **k: (False, "已扫当前格与 4 个储物格"))
    found2, _info2 = cc.bag_has_item(_Win(), "灵宝天威印")
    assert found2 is False
    assert calls == ["open", "close", "open", "close"]


def test_bag_has_item_skips_iconless_craftable(monkeypatch):
    """无图标模板的可打造条目（琼浆玉液）：背包预检跳过、不去开包。

    2026-12-15 用户规则：琼浆玉液可庭院打造但暂无图标模板。预检返回
    None 让调用方按需要打造继续（游戏侧已打造过提示兜底）。
    """
    opened = []
    monkeypatch.setattr(cc.bag, "open_bag",
                        lambda win: opened.append(1) or (True, "ok"))
    found, info = cc.bag_has_item(_Win(), "琼浆玉液")
    assert found is None and "未登记可打造图标模板" in info
    assert opened == []


def test_bag_has_item_multientry_verify_uses_bag_tooltip_band(monkeypatch):
    """同名多图标悬停复核必须用背包提示框参数（2026-12-10 实机）。

    背包面板在屏幕左侧，提示框标题行右缘可低至 ~300：给与面板的默认
    右缘过滤（min_right=400）会把名称行整行删掉，悬停复核恒 None，
    预检误判「未拥有」直接去庭院打造（实机：灵宝天威印在贰格、图标
    1.00 命中仍报背包未找到；用户截图确认背包有物）。
    """
    monkeypatch.setattr(cc.bag, "open_bag", lambda win: (True, "ok"))
    monkeypatch.setattr(cc.bag, "close_bag", lambda win: (True, "ok"))
    captured = {}

    def _hover(win, pt, keyword, **kw):
        captured.update(kw)
        return keyword
    monkeypatch.setattr(cc.give_flow, "hover_item_name", _hover)

    def _scan(win, entries, low, high, tag, family=None, verify=None):
        assert len(entries) == 2 and verify is not None  # 两款图标同名
        ok = verify(win, (10, 20), "灵宝天威印")
        return (True, "当前储物格「灵宝天威印」") if ok \
            else (False, "已扫当前格与 5 个储物格")
    monkeypatch.setattr(cc, "_scan_category_slots", _scan)

    found, info = cc.bag_has_item(_Win(), "灵宝天威印")
    assert found is True and "背包已有" in info
    assert captured["min_right"] == 0
    assert captured["max_dy"] == cc.BAG_TOOLTIP_MAX_DY


def test_bag_has_item_attr_verify_accepts_task_item_or_matching_attr(monkeypatch):
    """属性类任务（属性13的云罗帐）：任务道具名称前缀或普通款 +13 都算已有。

    2026-11-28 用户实机确认真实形态：庭院打造任务道具名称自带「属性13
    的」前缀、图标无角标、提示框无抗性行；普通同名炼妖石抗性行 +13 同样
    符合要求可交；+8/+9 不符不能当已有（否则跳过打造又递错物品）。
    """
    monkeypatch.setattr(cc.bag, "open_bag", lambda win: (True, "ok"))
    monkeypatch.setattr(cc.bag, "close_bag", lambda win: (True, "ok"))
    monkeypatch.setattr(cc.give_flow, "park_cursor", lambda win: None)
    match = types.SimpleNamespace(x=100, y=200)

    def _fake_find(win, icon, label, threshold=0.8, accept=None):
        assert accept is not None          # 属性类任务必须带复核回调
        return (match if accept(match) else None), "检索"

    monkeypatch.setattr(cc.bag, "find_item_with_slots", _fake_find)

    def _found(name_line, attr):
        monkeypatch.setattr(cc.give_flow, "read_tooltip",
                            lambda win, pt, kw, **k: (name_line, attr))
        found, info = cc.bag_has_item(_Win(), "云罗帐", attr_value=13)
        return found, info

    # 普通款：+13 符合要求算已有；+8/属性未识别 不算
    assert _found("云罗帐", 13)[0] is True
    assert _found("云罗帐", 8)[0] is False
    assert _found("云罗帐", None)[0] is False
    # 任务道具（名称自带「属性13的」前缀）：无抗性行也算已有
    assert _found("属性13的云罗帐", None)[0] is True
    assert _found("属性13的云罗帐", 13)[0] is True
    # 实机背包提示名另一种写法（2026-11-28 22:06 日志）同样命中前缀
    assert _found("封装好的属性13的云罗帐", None)[0] is True


def test_bag_has_category_item_matches_any_member_attr(monkeypatch):
    """类别型背包预检（属性13的炼妖石）：类别任一成员图标命中 + 属性达标。

    用户 2026-11-30：所有类别为炼妖石的都是候选，包括聚灵台打造的
    「属性13的xxx」；普通款抗性行 +9 不符不算已有，+13 或打造款名称
    前缀算已有；区间型按 [low, high] 判定。类别无登记图标 → None。
    """
    monkeypatch.setattr(cc.bag, "open_bag", lambda win: (True, "ok"))
    monkeypatch.setattr(cc.bag, "close_bag", lambda win: (True, "ok"))
    monkeypatch.setattr(cc.bag, "find_bag_box", lambda win: None)
    monkeypatch.setattr(cc.bag, "find_box_one_close", lambda win: None)
    monkeypatch.setattr(cc.give_flow, "park_cursor", lambda win: None)
    monkeypatch.setattr(cc.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)

    class _W:
        def capture(self, force_activate=False):
            return object()

    monkeypatch.setattr(
        cc.game_map, "match_frame_all",
        lambda bgr, icon, threshold=0.8, region=None, **k:
        ([(0.99, 600, 320)] if icon == "item_canghaizhu.png" else []))
    reads = {(600, 320): ("沧海珠", 9)}
    monkeypatch.setattr(
        cc.give_flow, "read_tooltip",
        lambda win, pt, kw, **k: reads[(pt[0], pt[1])])
    # 普通款 +9 不符合属性13 → 未拥有（继续打造）
    assert cc.bag_has_category_item(_W(), "炼妖石", 13, 13)[0] is False
    # 普通款 +13 → 已有
    reads[(600, 320)] = ("沧海珠", 13)
    assert cc.bag_has_category_item(_W(), "炼妖石", 13, 13)[0] is True
    # 打造款「属性13的沧海珠」（无抗性行）→ 已有
    reads[(600, 320)] = ("属性13的沧海珠", None)
    assert cc.bag_has_category_item(_W(), "炼妖石", 13, 13)[0] is True
    # 区间型：属性 10 落在 9-12 → 已有；打造款属性 8 不符
    reads[(600, 320)] = ("沧海珠", 10)
    assert cc.bag_has_category_item(_W(), "炼妖石", 9, 12)[0] is True
    reads[(600, 320)] = ("属性8的沧海珠", None)
    assert cc.bag_has_category_item(_W(), "炼妖石", 9, 12)[0] is False
    # 类别无登记图标：无法判定（调用方按需要打造继续）
    assert cc.bag_has_category_item(_W(), "不存在类别", 1, 2)[0] is None


def test_attr_verify_accepts_crafted_category_named_task_item(monkeypatch):
    """打造款「属性13的炼妖石」（标题即类别名）按类别关键词读名后接受。

    2026-11-30 实机背包：聚灵台打造的任务道具提示名就是「属性13的炼妖石」
    （不是具体石名），图标还会命中某个候选模板（实机辟邪珠 1.0）；按
    模板石名读名会把它当成未读到，白跑一趟庭院。
    """
    monkeypatch.setattr(cc.give_flow, "park_cursor", lambda win: None)
    keywords = []

    def _read(win, pt, kw, **k):
        keywords.append(kw)
        return ("属性13的炼妖石", None)

    monkeypatch.setattr(cc.give_flow, "read_tooltip", _read)
    assert cc._attr_verify(None, (170, 700), "辟邪珠", 13, 13, "[300环]",
                           category="炼妖石") is True
    assert hasattr(keywords[0], "search")
    assert keywords[0].search("属性13的炼妖石")

    # 同格读到的普通款属性 9 仍不达标（打造款名称前缀才走 attr_in_name）
    monkeypatch.setattr(cc.give_flow, "read_tooltip",
                        lambda win, pt, kw, **k: ("辟邪珠", 9))
    assert cc._attr_verify(None, (170, 700), "辟邪珠", 13, 13, "[300环]",
                           category="炼妖石") is False


def test_scan_category_frame_skips_registered_non_target_cells(monkeypatch):
    """同帧认出已登记非目标物品（修罗玉/夜叉石格）→ 跳过悬停读名。

    2026-11-30 实机：蓝田玉裁角标模板 0.933/0.918 弱命中修罗玉/夜叉石
    格，逐格悬停 40s 白耗；物品目录整格模板去角标后 0.99+ 认出这些格，
    非目标分数更高才跳过（双模板比分数，宁可多悬停）。
    """
    reads = []
    monkeypatch.setattr(cc.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(
        cc.game_map, "match_frame_all",
        lambda bgr, icon, threshold=0.8, region=None, **k:
        ([(0.93, 221, 701), (0.92, 271, 753)]
         if icon == "item_lantianyu.png" else []))
    monkeypatch.setattr(
        cc.give_flow, "bag_cover_points",
        lambda bgr, family, names=(), region=None:
        [(0.99, 216, 708), (0.91, 266, 759)])
    monkeypatch.setattr(
        cc.give_flow, "read_tooltip",
        lambda win, pt, kw, **k: reads.append(pt) or ("蓝田玉", 13))
    monkeypatch.setattr(cc.give_flow, "park_cursor", lambda win: None)
    found, name = cc._scan_category_frame(
        _Win(), object(), ["item_lantianyu.png"],
        {"item_lantianyu.png": "蓝田玉"}, None, 13, 13, "[300环]", "炼妖石")
    assert (found, name) == (True, "蓝田玉")
    # 第一个命中被更高分的非目标物品覆盖 → 跳过；第二个分数不低于
    # 覆盖分 → 照常悬停（弱分不能误跳候选格）
    assert reads == [(271, 753)]


def test_scan_category_frame_crops_item_bag_templates(monkeypatch):
    """自动录入的整格模板（item_bag_*）按中心图标区裁剪匹配。

    2026-12-05 实机：五溪散 48x48 整格模板（含数量/属性角标）不裁时在
    当前格 <0.6 完全不命中，裁中心区 0.996——类别扫描必须与给与面板/
    模板排除同口径，否则 +13 药草类炼妖石永远进不了悬停复核。
    """
    calls = []

    def _match(bgr, icon, threshold=0.8, region=None, crop=None):
        calls.append((icon, crop))
        return [(0.996, 292, 587)] if icon == "item_bag_11a3039f.png" else []

    monkeypatch.setattr(cc.game_map, "match_frame_all", _match)
    monkeypatch.setattr(cc.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(cc.give_flow, "bag_cover_points", lambda *a, **k: [])
    monkeypatch.setattr(cc.give_flow, "read_tooltip",
                        lambda win, pt, kw, **k: ("五溪散", 13))
    monkeypatch.setattr(cc.give_flow, "park_cursor", lambda win: None)
    found, name = cc._scan_category_frame(
        _Win(), object(), ["item_bag_11a3039f.png"],
        {"item_bag_11a3039f.png": "五溪散"}, None, 13, 13, "[300环]",
        "炼妖石")
    assert (found, name) == (True, "五溪散")
    # 预裁好的手写模板（宝宝装备等非整格条目）不再二次裁剪
    found2, _ = cc._scan_category_frame(
        _Win(), object(), ["item_zhuangzi.png"],
        {"item_zhuangzi.png": "庄子"}, None, 1, 1, "[300环]", "宝宝装备")
    assert found2 is False
    assert calls == [("item_bag_11a3039f.png", cc.give_flow.BAG_CELL_CROP),
                     ("item_zhuangzi.png", None)]


def test_scan_category_slots_scans_all_storage_tabs(monkeypatch):
    """定位储物格按钮前先清提示框，并按可用储物格数扫描全部页签。

    2026-11-30 实机：首格悬停留下的提示框盖住储物格列，box_one_close
    0.825→0.65 定位失败，预检只扫当前格就放弃；且旧偏移只有 4 格，
    伍格里的属性13炼妖石永远找不到。
    """
    events = []
    monkeypatch.setattr(cc.give_flow, "park_cursor",
                        lambda win: events.append("park"))
    monkeypatch.setattr(cc.bag, "find_bag_box", lambda win: None)
    monkeypatch.setattr(cc.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(cc, "_scan_category_frame", lambda *a, **k: (False, ""))
    base = types.SimpleNamespace(x=414, y=597)

    def _anchor(win):
        events.append(("anchor", events[-1] if events else None))
        return base

    monkeypatch.setattr(cc.bag, "find_box_one_close", _anchor)
    monkeypatch.setattr(cc.bag, "storage_slot_offsets",
                        lambda win, b: [0, 35, 70, 105, 140])
    monkeypatch.setattr(cc.bag, "is_slot_panel_open", lambda win: True)
    clicks = []
    monkeypatch.setattr(cc, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)

    class _W:
        def capture(self, force_activate=False):
            return object()

    entry = cc.item_catalog.item("pixiezhu")
    found, desc = cc._scan_category_slots(_W(), [entry], 13, 13, "[300环]")
    assert found is False
    assert ("anchor", "park") in events   # 提示框已清掉才定位储物格按钮
    assert clicks == [(414, 597), (414, 632), (414, 667), (414, 702),
                      (414, 737)]
    assert "5 个储物格" in desc


def test_bag_has_item_undeterminable_cases(monkeypatch):
    """未登记可打造模板/开包失败 → None（无法判定，调用方按需要打造继续）。"""
    calls = []
    monkeypatch.setattr(cc.bag, "open_bag",
                        lambda win: calls.append("open") or (False, "失败"))
    monkeypatch.setattr(cc.bag, "close_bag",
                        lambda win: calls.append("close") or (True, "ok"))
    # 未登记的灵宝物品没有图标模板：不打开背包
    assert cc.bag_has_item(_Win(), "灵宝某某印")[0] is None
    assert calls == []
    # 已登记物品但开包失败：返回 None，未开包无需关闭
    assert cc.bag_has_item(_Win(), "灵宝诸天印")[0] is None
    assert calls == ["open"]


def test_find_craft_halo_locates_gold_selection_box():
    """光圈 = 金色虚线选中框：按金色像素聚类定位其中心（换物品也能用）。"""
    frame = np.zeros((300, 400, 3), np.uint8)
    btn = (300, 250)  # 网格带 = 按钮中心 + (-280,-310,60,-40) → 覆盖 (20,0)-(360,210)
    cv2.rectangle(frame, (180, 130), (220, 170), (0, 200, 255), 2)  # BGR 金色
    halo = cc._find_craft_halo(frame, btn)
    assert halo is not None
    (cx, cy), area = halo
    assert abs(cx - 200) <= 3 and abs(cy - 150) <= 3
    assert area >= cc.HALO_MIN_AREA
    # 无金色像素 → 未命中
    assert cc._find_craft_halo(np.zeros((300, 400, 3), np.uint8), btn) is None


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


def test_bag_has_category_level_reads_tooltip_level(monkeypatch):
    """等级类别型扫描：提示框「等级：N级」落在 1-2 才算已有。

    1级/2级算已有，3级/等级未识别不算（宁可重试，不误报）；类别无
    登记图标 → None（调用方按需要打造继续）。
    """
    _patch_bag_scan(monkeypatch)
    monkeypatch.setattr(
        cc.game_map, "match_frame_all",
        lambda bgr, icon, threshold=0.8, region=None, **k:
        ([(0.99, 600, 320)] if icon == "item_cubuyi.png" else []))
    reads = {"level": 1}
    monkeypatch.setattr(
        cc.give_flow, "read_tooltip_level",
        lambda win, pt, kw, **k: ("粗布衣", reads["level"]))
    assert cc.bag_has_category_level(_BagWin(), "宝宝装备", 1, 2)[0] is True
    reads["level"] = 2
    assert cc.bag_has_category_level(_BagWin(), "宝宝装备", 1, 2)[0] is True
    reads["level"] = 3
    assert cc.bag_has_category_level(_BagWin(), "宝宝装备", 1, 2)[0] is False
    reads["level"] = None
    assert cc.bag_has_category_level(_BagWin(), "宝宝装备", 1, 2)[0] is False
    assert cc.bag_has_category_level(_BagWin(), "不存在类别", 1, 2)[0] is None


def test_bag_has_named_attr_scans_same_name_icon(monkeypatch):
    """具名属性扫描（属性13的忆梦符）：同名条目图标参与定位，属性复核。

    普通款抗性行 +13 算已有，+9 不算；打造款名称「属性13的…」前缀
    也算已有（用户 2026-11-28/30 口径）。忆梦符 +9/+13 两条同名同图
    2026-12-05 已合并为一条（整格模板裁中心区后完全相同）。
    """
    _patch_bag_scan(monkeypatch)
    seen_icons = set()

    def _match(bgr, icon, threshold=0.8, region=None, **k):
        seen_icons.add(icon)
        if icon == "item_yimengfu.png":
            return [(0.99, 600, 320)]
        return []

    monkeypatch.setattr(cc.game_map, "match_frame_all", _match)
    reads = {"r": ("忆梦符", 13)}
    monkeypatch.setattr(
        cc.give_flow, "read_tooltip",
        lambda win, pt, kw, **k: reads["r"])
    assert cc.bag_has_named_attr(_BagWin(), "忆梦符", 13, 13)[0] is True
    assert "item_yimengfu.png" in seen_icons
    reads["r"] = ("忆梦符", 9)
    assert cc.bag_has_named_attr(_BagWin(), "忆梦符", 13, 13)[0] is False
    reads["r"] = ("属性13的忆梦符", None)
    assert cc.bag_has_named_attr(_BagWin(), "忆梦符", 13, 13)[0] is True


def test_bag_has_alias_skips_known_and_hover_rest(monkeypatch):
    """超级变身卡：空格/已登记非同类卡跳过，悬停提示框任意行命中正则即找到。"""
    _patch_bag_scan(monkeypatch)
    base = types.SimpleNamespace(x=414, y=597)
    monkeypatch.setattr(cc.bag, "find_box_one_close", lambda win: base)
    monkeypatch.setattr(cc.bag, "storage_slot_offsets", lambda win, b: [0])
    monkeypatch.setattr(cc.bag, "is_slot_panel_open", lambda win: True)
    clicks = []
    monkeypatch.setattr(cc, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(cc.bag, "find_bag_box", lambda win: (400, 300))
    monkeypatch.setattr(cc.bag, "bag_grid_points",
                        lambda anchor: [(410, 500), (460, 500), (510, 500)])
    monkeypatch.setattr(cc.bag, "bag_empty_cells",
                        lambda img, anchor: [(410, 500)])
    monkeypatch.setattr(
        cc.give_flow, "bag_cover_points",
        lambda bgr, family, names=(), region=None: [(0.99, 460, 500)])
    hovered = []

    def _lines(win, pt, **k):
        hovered.append(pt)
        return ["五叶属性卡", "稀有五行属性卡！"] if pt == (510, 500) else []

    monkeypatch.setattr(cc.give_flow, "read_tooltip_lines", _lines)
    found, info = cc.bag_has_alias(_BagWin(), "超级变身卡")
    assert found is True and "稀有五行属性卡" in info
    assert hovered == [(510, 500)]      # 空格与已登记非同类格跳过
    assert clicks == [(414, 597)]       # 扫第 1 个储物格
    # 全格都读到但不命中 → 未找到（结果里带读到的行）
    monkeypatch.setattr(
        cc.give_flow, "read_tooltip_lines",
        lambda win, pt, **k: ["海蓝石"])
    found2, info2 = cc.bag_has_alias(_BagWin(), "超级变身卡")
    assert found2 is False and "未找到" in info2 and "海蓝石" in info2


def test_bag_has_registered_requires_matching_hover_name(monkeypatch):
    """珍兽丹：图标命中后必须悬停读到规范名才算找到（数量角标阈值兜底）。"""
    _patch_bag_scan(monkeypatch)
    match = types.SimpleNamespace(x=100, y=200)
    monkeypatch.setattr(
        cc.bag, "find_item_with_slots",
        lambda win, icon, label, threshold=0.8, accept=None:
        ((match if accept is not None and accept(match) else None), "检索"))
    monkeypatch.setattr(cc.give_flow, "read_tooltip",
                        lambda win, pt, kw, **k: ("珍兽丹", None))
    assert cc.bag_has_registered(_BagWin(), "珍兽丹")[0] is True
    monkeypatch.setattr(cc.give_flow, "read_tooltip",
                        lambda win, pt, kw, **k: ("海蓝石", None))
    assert cc.bag_has_registered(_BagWin(), "珍兽丹")[0] is False
    assert cc.bag_has_registered(_BagWin(), "不存在物品")[0] is None
