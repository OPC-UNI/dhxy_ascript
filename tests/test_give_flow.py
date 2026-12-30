# -*- coding: utf-8 -*-
"""给与面板类别型选物：提示框属性复核 + 逐储物格扫描（同款 +8/+9 不得递错）。"""
from src.device import task_info
from src.workflows import give_flow


def test_pick_and_give_attr_continues_after_bad_slot(monkeypatch):
    """第 1 格只有 +8（图标命中但属性不达标）→ 必须继续扫后续储物格。

    2026-11-27 实机教训：第 3 格云罗帐+8 图标命中即返回，漏掉后面
    储物格里的 +9 武帝袍，任务卡在给与面板。
    """
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter([
            ("储物格 1/5", {"item_yunluozhang.png": [(600, 320)]}),
            ("储物格 2/5", {}),
            ("储物格 3/5", {"item_wudipao.png": [(603, 365)]}),
        ]))
    reads = {600: ("云罗帐", 8), 603: ("武帝袍", 9)}
    monkeypatch.setattr(give_flow, "read_tooltip",
                        lambda win, pt, kw: reads[pt[0]])
    given = []
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        given.append((pt, name))
                        or (True, f"已给与「{name}」"))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    ok, info = give_flow.pick_and_give_attr(
        object(),
        [("item_yunluozhang.png", "云罗帐"), ("item_wudipao.png", "武帝袍")],
        9, 12)
    assert ok and given == [((603, 365), "武帝袍")]
    assert "武帝袍" in info

    # 周易灵力打造款名称匹配（用户 2026-12-24）：
    # - 9-12级炼妖石（无属性行）；属性13炼妖石（面板名无「的」）
    # - 一级孩子装备 / 11级装备名称自带等级；普通款仍是「等级：N级」
    assert give_flow.attr_in_name("9-12级炼妖石", 9, 12)
    assert not give_flow.attr_in_name("9-12级炼妖石", 13)
    assert give_flow.attr_in_name("属性13炼妖石", 13)
    assert give_flow.parse_level_from_name("一级孩子装备") == 1
    assert give_flow.parse_level_from_name("11级装备") == 11
    assert give_flow.parse_level_from_name("木剑") is None

    # 候选图标全部扫完无命中时 allow_unknown 才走提示框文字行全格悬停：
    # 打造款「一级孩子装备」/未登记木剑（等级：1级）都能命中。
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter([("储物格 1/5", {})]))
    fb = []
    monkeypatch.setattr(
        give_flow, "pick_and_give_any",
        lambda win, accept, keyword, prefix="", **k:
        fb.append((accept, keyword, k))
        or (True, "已给与「一级孩子装备」"))
    ok, _info = give_flow.pick_and_give_level(
        object(), [("icon", "一级孩子装备")], 1, 2, allow_unknown=True)
    assert ok and len(fb) == 1
    accept, _kw, _k = fb[0]
    assert accept("一级孩子装备") and accept("等级：1级")
    assert not accept("等级：3级")

    fb.clear()
    ok, _info = give_flow.pick_and_give_attr(
        object(), [("icon", "五溪散")], 9, 12, allow_unknown=True)
    assert ok and len(fb) == 1
    accept, _kw, _k = fb[0]
    assert accept("9-12级炼妖石") and accept("抗昏睡 +10.0%")
    assert not accept("抗昏睡 +8.0%") and not accept("属性13炼妖石")
    # 炼妖石属性是整数（+N.0%）；人物装备带小数的属性（「物理吸收率
    # +11.3%」）不能当炼妖石属性（2026-12-30 实机 462339810 预检误判）
    assert accept("抗水 +11.0%") and not accept("物理吸收率 +11.3%")
    assert not accept("抗昏睡 +11.3%")
    assert give_flow.parse_attr_from_text("物理吸收率 +11.3%") is None
    assert give_flow.parse_attr_from_text("抗混 乱 +10.0%") == 10
    assert give_flow.parse_attr_from_text("抗水 +9") == 9

    # allow_unknown=False（缺物快路径）：不做全格悬停兜底
    fb.clear()
    ok, _info = give_flow.pick_and_give_level(
        object(), [("icon", "一级孩子装备")], 1, 2)
    assert not ok and fb == []

    # 宝宝装备（family=宝宝装备）全格兜底按提示框整框判定：人物装备
    # 【等级】二级（带装备部位/装备角色/品质字段）不得当宝宝装备
    # （2026-12-30 实机胸甲误报），宝宝装备「宝宝的…」+「等级：1级」才算。
    fb.clear()
    ok, _info = give_flow.pick_and_give_level(
        object(), [("icon", "粗布衣")], 1, 2, family="宝宝装备",
        allow_unknown=True)
    assert ok and len(fb) == 1
    _accept, _kw, k = fb[0]
    accept_lines = k.get("accept_lines")
    assert accept_lines is not None
    assert accept_lines(["胸甲", "铁的背心甲，能增加一些防御", "【等级】二级",
                         "【装备部位】衣服", "【装备角色】男",
                         "【品质】贴身"]) is None
    assert accept_lines(["木剑", "宝宝的武器，可以增加攻击", "等级：1级"])
    assert accept_lines(["一级孩子装备"])
    assert accept_lines(["木剑", "宝宝的武器", "等级：3级"]) is None
    # _scan_grid_hover accept_lines 分支：人物装备行跳过，宝宝装备行选中给与
    calls = []
    current = {"lines": ["胸甲", "【等级】二级", "【装备部位】衣服"]}
    monkeypatch.setattr(give_flow, "read_tooltip_lines",
                        lambda win, pt, **k: list(current["lines"]))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        calls.append(name) or (True, f"已给与「{name}」"))
    accept_baby = lambda lines: give_flow.baby_equip_level_hit(lines, 1, 2)
    assert give_flow._scan_grid_hover(
        object(), None, None, [], accept_lines=accept_baby) == (None, "")
    assert calls == []
    current["lines"] = ["木剑", "宝宝的武器，可以增加攻击", "等级：1级"]
    monkeypatch.setattr(give_flow, "_grid_points", lambda: [(600, 320)])
    res, _info = give_flow._scan_grid_hover(
        object(), None, None, [], accept_lines=accept_baby)
    assert res is True and calls == ["等级：1级"]


def test_read_tooltip_full_ignores_task_tracker_lines(monkeypatch):
    """带区扫进追踪面板文字时，追踪行不得被当成物品名（2026-11-30 实机）。

    实机悬停「天书残卷 第七卷」：带区左缘（-430）把追踪行「天书残卷
    一或」扫进来，它比标题行短被 min(key=len) 选成物品名，卷号 accept
    在追踪文案上判定通过 → 给了第七卷，NPC 拒收「给我东西干嘛。」。
    追踪行（x<400）按右缘过滤，只认提示框标题。
    """
    class _Win:
        def capture(self, force_activate=False):
            return "frame"

    orig_read_tooltip_all = give_flow.read_tooltip_all
    monkeypatch.setattr(give_flow, "_hover", lambda win, x, y: True)
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow.game_map, "ocr_region",
                        lambda img, band: ([
                            # 追踪面板行（带区裁切后起点 x=128，右缘 < 400）
                            ("找到一个天书残卷一或", (128, 250, 300, 270), 0.97),
                            # 提示框标题行（画在光标左侧，右缘 ≥ 470）
                            ("天书残卷 第七卷", (250, 345, 450, 372), 0.99),
                            # 提示框描述行（也含关键词，但更长不参与取名）
                            ("天书残卷（残缺的天书，收集全部可获经文力量）",
                             (250, 380, 520, 400), 0.90),
                        ], None))
    name, _attr, _level = give_flow.read_tooltip_full(
        _Win(), (558, 480), "天书残卷", band=(0, 0, 900, 600))
    assert name == "天书残卷 第七卷"

    # 标题行 OCR 只读「天书残卷」（丢卷号）时，整框行 accept_lines 用
    # 描述行「残卷第一卷」复核可交（2026-12-23 实机给与面板空转 7min）
    monkeypatch.setattr(give_flow, "iter_slot_candidates",
                        lambda win, icons, prefix="", **k: iter([
                            ("储物格 1/5", {"icon": [(600, 320)]})]))
    monkeypatch.setattr(
        give_flow, "read_tooltip_all",
        lambda win, pt, kw, *a, **k: (
            "天书残卷",
            ["天书残卷", "使用灵力(阴阳解卦)凝结的天书",
             "残卷第一卷，可以在江湖历练任务中交给需要的NPC"],
            None, None))
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        (True, f"已给与「{name}」"))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    status, _info = give_flow.pick_and_give_status(
        object(), "icon", accept=lambda n: task_info.volume_of(n) in {1},
        keyword="天书残卷",
        accept_lines=lambda lines: any(
            task_info.volume_any(t) == 1 for t in lines))
    assert status == "given"

    # 2026-12-30 五环 水晶珠链 实机：悬停提示框带区里更短的噪声行「转水晶」
    # 盖过真标题「水晶珠链」→ 只取最短行判 accept 永远不匹配、面板保留
    # 每 5s 重试永不恢复。read_tooltip_checked 逐行判 accept（含关键词的
    # 任一行通过即命中），且读不到通过行时必须更新帧重新识别（park 移开
    # 光标清提示框 → 重新悬停 → 重截新帧再 OCR），而不是沿用旧帧结论。
    import numpy as np

    class _Frame:
        size = (1378, 831)

    calls = []

    class _Win2:
        def capture(self, force_activate=False):
            calls.append("capture")
            return _Frame()

    monkeypatch.setattr(give_flow, "_hover", lambda win, x, y: True)
    monkeypatch.setattr(give_flow, "read_tooltip_all", orig_read_tooltip_all)
    monkeypatch.setattr(give_flow, "park_cursor",
                        lambda win: calls.append("park"))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    accept_chain = lambda n: "水晶珠链" in n
    band = (381, 108, 1081, 508)

    # 同帧里真标题与噪声行都在 → 逐行 accept 命中真标题，不触发重读
    seq = iter([
        [("转水晶", (600, 220, 660, 250), 0.9),
         ("水晶珠链", (600, 260, 700, 290), 0.99)],
    ])
    monkeypatch.setattr(give_flow.game_map, "ocr_region",
                        lambda img, band: (next(seq), None))
    hit, _lines, seen = give_flow.read_tooltip_checked(
        _Win2(), (811, 378), "水晶", accept=accept_chain, band=band)
    assert hit == "水晶珠链" and seen == ["转水晶", "水晶珠链"]
    assert calls == ["capture"]

    # 第一帧只读到异常噪声行 → 更新帧重读（park → 重悬停 → 新截图）命中
    calls.clear()
    seq = iter([
        [("转水晶", (600, 220, 660, 250), 0.9)],
        [("转水晶", (600, 220, 660, 250), 0.9),
         ("水晶珠链", (600, 260, 700, 290), 0.99)],
    ])
    monkeypatch.setattr(give_flow.game_map, "ocr_region",
                        lambda img, band: (next(seq), None))
    hit, _lines, seen = give_flow.read_tooltip_checked(
        _Win2(), (811, 378), "水晶", accept=accept_chain, band=band)
    assert hit == "水晶珠链" and seen == ["转水晶", "水晶珠链"]
    assert calls == ["capture", "park", "capture"]

    # 1x 首读 + 重读都异常 → 带区 2x 放大补识兜底命中（映射回原帧坐标）
    calls.clear()
    seq = iter([
        [("转水晶", (600, 220, 660, 250), 0.9)],
        [("转水晶", (600, 220, 660, 250), 0.9)],
    ])
    monkeypatch.setattr(give_flow.game_map, "ocr_region",
                        lambda img, band: (next(seq), None))
    # 提示框标题在原帧 (606,218)-(695,244)；带区 (381,108) 起点、2x 放大
    zitems = [("水晶珠链", [450, 220, 628, 272], 0.99)]
    monkeypatch.setattr(give_flow.game_map, "ocr_zoom",
                        lambda crop: (zitems, None))

    class _Win3:
        def capture(self, force_activate=False):
            calls.append("capture")
            return np.zeros((831, 1378, 3), dtype=np.uint8)

    hit, _lines, seen = give_flow.read_tooltip_checked(
        _Win3(), (811, 378), "水晶", accept=accept_chain, band=band)
    assert hit == "水晶珠链" and "转水晶" in seen
    assert calls == ["capture", "park", "capture", "capture"]

    # pick_and_give_any_of 端到端：异常帧 → 更新帧重读 → 命中给与；
    # 全部帧只剩噪声行 → 仍不匹配（不误给），日志带读到的名称
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter([
            ("储物格 1/5",
             {"fuzhuangdian_xianglian.png": [(811, 378)]})]))
    given = []
    monkeypatch.setattr(
        give_flow, "_click_and_give",
        lambda win, pt, name, prefix:
        given.append((pt, name)) or (True, f"已给与「{name}」"))
    calls.clear()
    seq = iter([
        [("转水晶", (600, 220, 660, 250), 0.9)],
        [("转水晶", (600, 220, 660, 250), 0.9),
         ("水晶珠链", (600, 260, 700, 290), 0.99)],
    ])
    monkeypatch.setattr(give_flow.game_map, "ocr_region",
                        lambda img, band: (next(seq), None))
    status, info = give_flow.pick_and_give_any_of(
        _Win2(), [("fuzhuangdian_xianglian.png", "水晶", accept_chain)])
    assert status == "given" and given == [((811, 378), "水晶珠链")]
    assert calls == ["capture", "park", "capture"]

    calls.clear()
    given.clear()
    seq = iter([[("转水晶", (600, 220, 660, 250), 0.9)] for _ in range(2)])
    monkeypatch.setattr(give_flow.game_map, "ocr_region",
                        lambda img, band: (next(seq), None))
    status, info = give_flow.pick_and_give_any_of(
        _Win2(), [("fuzhuangdian_xianglian.png", "水晶", accept_chain)])
    assert status == "transient" and "转水晶" in info and given == []


# ---- 储物格切换（给与面板一次只显示一个储物格） ----

class _BoxBase:
    x, y = 850, 300


def test_iter_slot_candidates_aborts_when_panel_gone(monkeypatch):
    """切格前面板丢失（被地图/其它面板遮挡）→ 立即中止，绝不盲点。"""
    monkeypatch.setattr(give_flow, "_find_candidates_frame",
                        lambda *a, **k: ({}, 0))
    monkeypatch.setattr(give_flow, "_hover", lambda *a, **k: True)
    monkeypatch.setattr(give_flow.bag, "find_box_one_close",
                        lambda win: _BoxBase())
    monkeypatch.setattr(give_flow.bag, "is_slot_panel_open", lambda win: False)
    clicks = []
    monkeypatch.setattr(give_flow, "human_click",
                        lambda *a, **k: clicks.append(1))
    slots = list(give_flow.iter_slot_candidates(object(), ["x"]))
    assert len(slots) == 0 and clicks == []  # 前台复检失败，不点击


# ---- 双选一给与面板（2026-11-27 实机「千年魂石或天书残卷一或二」） ----


def test_pick_choice_and_give_does_not_confirm_without_selection(monkeypatch):
    """点选后待给予框没显示目标物品 → 不点确定（不给错/空给）。"""
    class _Win:
        def capture(self, force_activate=False):
            return object()

    clicks = []
    monkeypatch.setattr(give_flow, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(give_flow.game_map, "match_frame_multi",
                        lambda *a, **k: {"item_qiannianhuns.png": (613, 516)})
    monkeypatch.setattr(give_flow.game_map, "match_frame_np",
                        lambda *a, **k: None)
    ok, info = give_flow.pick_choice_and_give(
        _Win(), [("item_qiannianhuns.png", "千年魂石")])
    assert not ok and clicks == [(613, 516)]
    assert "未点确定" in info


# ---- 双选一面板逐格悬停（等级类别「11~14级装备」，用户 2026-11-28） ----

def _blank_frame():
    import numpy as np
    from PIL import Image
    arr = np.zeros((831, 1378, 3), dtype=np.uint8)
    for x, y in give_flow.choice_cell_points():
        arr[y - 22:y + 22, x - 22:x + 22] = give_flow.GIVE_CHOICE_CELL_BG
    return arr, Image


CONFIRM_PT = (700, 470)


def _patch_grid_pick(monkeypatch, occupied, reads, status_open, unlocked=None):
    import numpy as np
    from PIL import Image

    class _Win:
        def capture(self, force_activate=False):
            return Image.fromarray(np.zeros((831, 1378, 3), np.uint8))

    clicks = []
    selected = {"pt": None}
    monkeypatch.setattr(give_flow, "park_cursor", lambda win: None)
    monkeypatch.setattr(give_flow, "give_choice_panel_open",
                        lambda img: status_open["open"])
    monkeypatch.setattr(give_flow, "choice_occupied_cells",
                        lambda img: list(occupied))
    monkeypatch.setattr(give_flow, "read_choice_cell",
                        lambda win, pt, prefix="": reads[pt])
    monkeypatch.setattr(give_flow, "cell_selected", lambda img, pt: True)
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(give_flow.game_map, "match_frame_np",
                        lambda *a, **k: CONFIRM_PT)

    def _click(win, x, y):
        clicks.append((x, y))
        if (x, y) == CONFIRM_PT:
            # unlocked=None：任意件点确定都成功（旧测试口径）；
            # unlocked=pt：只有该件未加锁，点确定后面板才关闭
            if unlocked is None or selected["pt"] == unlocked:
                status_open["open"] = False
        else:
            selected["pt"] = (x, y)   # 点物品格 = 选中该件

    monkeypatch.setattr(give_flow, "human_click", _click)
    return _Win(), clicks


def _freeze_give_clock(monkeypatch):
    """确定超时轮询用假时钟：sleep 推进时间，避免空转 3s。"""
    clock = {"t": 1000.0}
    monkeypatch.setattr(give_flow.time, "time", lambda: clock["t"])
    monkeypatch.setattr(
        give_flow.time, "sleep",
        lambda s: clock.__setitem__("t", clock["t"] + float(s)))


def test_pick_choice_by_grid_switches_on_locked_item(monkeypatch):
    """首格物品加锁（点确定后面板不关闭）→ 换下一件匹配格提交。

    2026-12-04 用户规则：二选一的物品可能被加锁，确定后提示「xxx加了锁，
    请先解锁」面板不关；换一个提交。
    """
    cells = [(563, 515), (614, 515)]
    reads = {cells[0]: ("修罗战靴", 12, ["修罗战靴", "【等级】十二级"]),
             cells[1]: ("寒玉手", 11, ["寒玉手", "【等级】十一级"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state,
                                   unlocked=cells[1])
    _freeze_give_clock(monkeypatch)
    status, info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)", lambda n, lv: lv is not None
               and 11 <= lv <= 14)])
    assert status == "given" and "寒玉手" in info
    # 第 1 格确定后不关面板 → 换第 2 格 → 确定 → 面板关闭
    assert clicks == [cells[0], CONFIRM_PT, cells[1], CONFIRM_PT]


