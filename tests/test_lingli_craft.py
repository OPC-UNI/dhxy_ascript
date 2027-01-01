# -*- coding: utf-8 -*-
"""老君丹房周易「灵力打造」流程单测：灵力门、扣灵力判定与遮挡清屏。"""
from src.workflows import lingli_craft as lc


class _Win:
    def capture(self, force_activate=False):
        return object()


def test_lingli_craft_insufficient_blocks_and_success_deducts(monkeypatch):
    """①灵力不足：选物即失败，不点「打造」，失败收尾关残留面板；②灵力
    足够：点面板「打造」按钮并轮询「灵力」扣减（5000→3080）判成功；
    ③非任务物品浮字快速失败；④周易被挡住时 Alt+4 清屏重查并收尾恢复。"""
    monkeypatch.setattr(lc.follow, "pause_round_timer", lambda: None)
    monkeypatch.setattr(lc.follow, "resume_round_timer", lambda: None)
    monkeypatch.setattr(lc.app_utils, "raise_if_aborted", lambda: None)
    monkeypatch.setattr(lc.time, "sleep", lambda _s: None)
    monkeypatch.setattr(lc.silent_click, "send_silent_move",
                        lambda *a, **k: None)
    monkeypatch.setattr(lc, "log", lambda *a, **k: None)
    residual = []
    monkeypatch.setattr(
        lc.task_panel, "close_residual_panel",
        lambda win, prefix=lc.task_panel.TAG:
        residual.append(prefix) or True)
    monkeypatch.setattr(lc, "_ocr_text", lambda img, box, min_score=0.5: "")
    slot_tooltip_lines = lc._slot_tooltip_lines  # 下方 ⑤b 用原函数（46 行会打桩）
    real_select_item = lc._select_item  # 下方 ①b 用原函数（① 会打桩）

    # ① 灵力不足：不点打造、关残留面板、失败返回
    clicks, closed = [], []
    monkeypatch.setattr(lc, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(lc, "_open_panel",
                        lambda win, tag: ((689, 616), "面板已打开"))
    monkeypatch.setattr(lc, "_select_item",
                        lambda win, anchor, entry, tag:
                        (None, "灵力不足：当前灵力 100，需要 1920（内丹精华）"))
    monkeypatch.setattr(lc, "_close_residual_ui",
                        lambda win, tag=lc.TAG: closed.append(1) or True)
    ok, info = lc.craft_item(_Win(), "内丹精华")
    assert not ok and "灵力不足" in info
    assert closed == [1] and clicks == []
    # 打造前先关残留任务栏（Alt+Q 面板会挡住导航的门派牌匾模板/面板）
    assert residual == [lc.TAG]

    # ①b _select_item 的灵力/单价核对：单价 > 灵力 → 失败不返回 state；
    # 1x 掉尾截断（灵力 964276→964、单价 14340→14，2026-12-30 实机）
    # 由多档放大交叉读数/复核兜底，不误判灵力不足
    monkeypatch.setattr(lc, "_switch_page", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(lc, "_slot_tooltip_lines",
                        lambda win, pt, row: ["内丹精华"])
    base_st = {"anchor": (689, 616), "page": 1, "pages": 2, "qty": 0,
               "total": None}

    def _seq_reader(states):
        seq = iter(states)
        return lambda win, img=None, anchor=None, cross_check=False: (
            next(seq, None))

    monkeypatch.setattr(lc, "read_panel_state", _seq_reader([
        dict(base_st, lingli=100, cost=1920, lingli_raw="100 | 100"),
        dict(base_st, lingli=100, cost=1920, lingli_raw="100 | 100"),
        dict(base_st, lingli=100, cost=1920, lingli_raw="100 | 100")]))
    state, sinfo = real_select_item(
        _Win(), (689, 616), lc.find_item("内丹精华"), "[测试] ")
    assert state is None and "灵力不足" in sinfo
    # 失败信息带 OCR 原文与数量留痕（核查读数是否掉尾截断）
    assert "OCR 原文" in sinfo and "数量 0" in sinfo

    # 灵力被截断读成 964：末次复核读到 964276 → 正常选中
    monkeypatch.setattr(lc, "read_panel_state", _seq_reader([
        dict(base_st, lingli=964, cost=1920),
        dict(base_st, lingli=964, cost=1920),
        dict(base_st, lingli=964276, cost=1920, qty=1)]))
    state, sinfo = real_select_item(
        _Win(), (689, 616), lc.find_item("内丹精华"), "[测试] ")
    assert state and state["lingli"] == 964276 and "灵力不足" not in sinfo

    # 整帧同错（单帧 1x/2x/3x 全读成掉尾前缀 854）：多帧复核的后续轮
    # 读到完整 854638（数量 1 = 游戏判可打造）→ 跨帧前缀合并纠正，
    # 不误判灵力不足（2027-01-01 实机 854 疑同款）
    monkeypatch.setattr(lc, "_slot_tooltip_lines",
                        lambda win, pt, row: ["属性13忆梦符"])
    monkeypatch.setattr(lc, "read_panel_state", _seq_reader([
        dict(base_st, lingli=854, cost=46325, lingli_raw="854 | 854"),
        dict(base_st, lingli=854, cost=46325, lingli_raw="854 | 854"),
        dict(base_st, lingli=854, cost=46325, lingli_raw="854 | 854"),
        dict(base_st, lingli=854638, cost=46325, qty=1,
             lingli_raw="854638 | 854638")]))
    state, sinfo = real_select_item(
        _Win(), (689, 616), lc.find_item("属性13忆梦符"), "[测试] ")
    assert state and state["lingli"] == 854638 and "灵力不足" not in sinfo
    assert "854638" in sinfo

    # 单价被截断读成 14（录入 14625）→ 触发交叉重读回 14340
    monkeypatch.setattr(lc, "_slot_tooltip_lines",
                        lambda win, pt, row: ["天外飞石"])
    monkeypatch.setattr(lc, "read_panel_state", _seq_reader([
        dict(base_st, lingli=964276, cost=14),
        dict(base_st, lingli=964276, cost=14340, qty=1),
        dict(base_st, lingli=964276, cost=14340, qty=1)]))
    state, sinfo = real_select_item(
        _Win(), (689, 616), lc.find_item("天外飞石"), "[测试] ")
    assert state and state["cost"] == 14340 and "14340" in sinfo
    monkeypatch.setattr(lc, "_slot_tooltip_lines",
                        lambda win, pt, row: ["内丹精华"])

    # ①c 多档读数合并：短读数是长读数前缀（掉尾截断）→ 丢弃短值
    assert lc._pick_int([964, 964276, 964276]) == 964276
    assert lc._pick_int([14, 14340, 14340]) == 14340
    assert lc._pick_int([970116, 970116, None]) == 970116
    assert lc._pick_int([None, None]) is None
    assert not lc._cost_plausible(14, 14625)
    assert lc._cost_plausible(14340, 14625) and lc._cost_plausible(5840, 6804)
    from PIL import Image
    _frame = Image.new("RGB", (1378, 831), "black")
    monkeypatch.setattr(
        lc, "_ocr_text",
        lambda img, box, min_score=0.5:
        "964" if img.size[0] == 1378 else "964276")
    assert lc._read_int_box(_frame, (700, 560, 800, 590))[0] == 964
    assert lc._read_int_box(
        _frame, (700, 560, 800, 590), cross_check=True)[0] == 964276
    monkeypatch.setattr(lc, "_ocr_text",
                        lambda img, box, min_score=0.5: "")

    # ② 灵力足够：点「打造」→ 灵力 5000→3080 → 成功并关面板
    states = iter([
        {"anchor": (689, 616), "page": 1, "pages": 2,
         "lingli": 5000, "cost": 1920, "qty": 1, "total": 1920},
        {"anchor": (689, 616), "page": 1, "pages": 2,
         "lingli": 3080, "cost": 1920, "qty": 1, "total": 1920},
    ])
    monkeypatch.setattr(lc, "read_panel_state",
                        lambda win, img=None, anchor=None: next(states, None))
    clicks.clear()
    monkeypatch.setattr(lc, "_select_item",
                        lambda win, anchor, entry, tag: (
                            {"anchor": anchor, "lingli": 5000,
                             "cost": 1920, "qty": 1}, "已选中"))
    closed2 = []
    monkeypatch.setattr(lc, "close_panel",
                        lambda win, tag=lc.TAG: closed2.append(1) or True)
    ok, info = lc.craft_item(_Win(), "内丹精华")
    assert ok and "灵力 5000 → 3080" in info
    assert clicks == [(689, 616)]
    assert closed2 == [1]

    # ③ 非当前任务所需物品：游戏浮字提示 → 快速失败（不等 15s 超时）
    monkeypatch.setattr(
        lc, "_ocr_text",
        lambda img, box, min_score=0.5: "不是当前任务所需物品，无法打造！")
    clicks.clear()
    ok, info = lc.craft_item(_Win(), "内丹精华")
    assert not ok and "不是当前任务所需物品" in info
    assert clicks == [(689, 616)]

    # ④ 周易被玩家昵称/称谓挡住：Alt+4 清屏后重查成功；收尾切回原状态
    monkeypatch.setattr(lc, "ZHOUI_VIEW_POLL", 0.05)
    monkeypatch.setattr(lc, "_pos_in_zhouyi_near", lambda p: True)
    monkeypatch.setattr(lc.game_map, "read_map_position",
                        lambda win, img=None: ("老君丹房", 47, 32))
    state = {"cleared": False}
    alt4 = []

    def fake_find(win, img=None):
        if state["cleared"]:
            return (700, 380), "模板 0.80"
        return None, "未找到周易（模板最高 0.37）"

    def fake_alt4(win, prefix=""):
        alt4.append(prefix)
        state["cleared"] = True

    monkeypatch.setattr(lc, "find_zhouyi", fake_find)
    monkeypatch.setattr(lc.app_utils, "press_alt4_clear", fake_alt4)
    lc._alt4_cleared = False
    pt, _desc = lc._goto_zhouyi_view(_Win(), "[测试] ")
    assert pt == (700, 380)
    assert len(alt4) == 1
    lc._restore_alt4(_Win(), "[测试] ")
    assert len(alt4) == 2
    assert lc._alt4_cleared is False

    # ⑤ 天书残卷标题 OCR 丢卷号：按描述行「残卷第一卷」复核名称
    lines = ["天书残卷", "使用灵力(阴阳解卦)凝结的天书",
             "残卷第一卷，可以在江湖历练任务中交给需要的NPC"]
    assert lc._lines_match_entry(lines, "天书残卷一")
    assert not lc._lines_match_entry(lines, "天书残卷五")
    # 灵力打造任务道具的道具悬停名「天书残卷三」与普通「天书残卷 第三卷」
    assert lc._lines_match_entry(["天书残卷三"], "天书残卷三")
    assert lc._lines_match_entry(["天书残卷 第三卷"], "天书残卷三")
    # 描述行被 OCR 拆行：拼接文本仍能取到卷号
    assert lc._lines_match_entry(["天书残卷", "残卷第", "一卷，可以交给NPC"],
                                 "天书残卷一")
    # 2026-12-30 实机（26/300 环灵力打造卡 3.5h、连续失败 67 次）：标题行
    # OCR 掉首字「一」读成「级孩子装备」，描述行又拆成「…凝结的一级」/
    # 「孩子装备，可以…」——逐行都不含完整名，整框拼接才命中。
    baby_lines = ["级孩子装备", "使用灵力(阴阳解卦)凝结的一级",
                  "孩子装备，可以在江湖历练任务", "中交给需要的NPC"]
    assert lc._lines_match_entry(baby_lines, "一级孩子装备")
    assert not lc._lines_match_entry(baby_lines, "二级孩子装备")
    assert not lc._lines_match_entry(
        ["内丹精华", "使用灵力(阴阳解卦)凝结的内丹精华"], "天外飞石")

    # ⑤b 悬停 OCR 框须覆盖完整 tooltip 描述行（旧框 y+45 裁掉第二行
    # 「残卷第一卷」→ 2026-12-24 实机名称复核连续 6 次失败）
    from PIL import Image
    frame = Image.new("RGB", (1378, 831), "black")
    boxes = []

    class _ImgWin:
        def capture(self, force_activate=False):
            return frame

    monkeypatch.setattr(
        lc.game_map, "ocr_regions",
        lambda img, regions, *a, **k: boxes.append(regions[0]) or ([], None))
    slot_tooltip_lines(_ImgWin(), (560, 345), 2)
    _l, _t, _r, _b = boxes[-1]
    assert _l <= 560 - 200 and _r <= 560 and _t <= 345 and _b >= 345 + 85
    slot_tooltip_lines(_ImgWin(), (560, 449), 4)
    _l, _t, _r, _b = boxes[-1]
    assert _t <= 449 - 140 and _b >= 449 - 60

    # ⑥ 灵力值 1x 读不到 → 3x 放大重识别兜底并保留 OCR 原文
    from PIL import Image
    frame = Image.new("RGB", (1000, 800), "white")
    monkeypatch.setattr(
        lc, "_ocr_text",
        lambda img, box, min_score=0.5:
        "5,000" if box[0] == 0 else "灵力")
    val, raw = lc._read_lingli(frame, (689, 616))
    assert val == 5000 and raw == "5,000"
