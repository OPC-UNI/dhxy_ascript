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
    monkeypatch.setattr(lc, "_ocr_text", lambda img, box, min_score=0.5: "")
    slot_tooltip_lines = lc._slot_tooltip_lines  # 下方 ⑤b 用原函数（46 行会打桩）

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

    # ①b _select_item 的灵力核对：单价 > 灵力 → 失败不返回 state
    monkeypatch.setattr(lc, "_switch_page", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(
        lc, "read_panel_state",
        lambda win, img=None, anchor=None: {
            "anchor": anchor or (689, 616), "page": 1, "pages": 2,
            "lingli": 100, "cost": 1920, "qty": 0, "total": None})
    monkeypatch.setattr(lc, "_slot_tooltip_lines",
                        lambda win, pt, row: ["内丹精华"])
    state, sinfo = lc._select_item(
        _Win(), (689, 616), lc.find_item("内丹精华"), "[测试] ")
    assert state is None and "灵力不足" in sinfo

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
