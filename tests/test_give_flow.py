# -*- coding: utf-8 -*-
"""给与面板类别型选物：提示框属性复核 + 逐储物格扫描（同款 +8/+9 不得递错）。"""
from src.workflows import give_flow


def test_tooltip_attr_parsing():
    """属性行「抗水 +9.0%」→ 9；百分号丢失时用「抗X +N」兜底。"""
    assert give_flow._tooltip_attr(
        [("抗水 +9.0%", (0, 0, 0, 0), 0.97)]) == 9
    assert give_flow._tooltip_attr(
        [("抗封印 1 +9.0%", (0, 0, 0, 0), 0.91)]) == 9
    assert give_flow._tooltip_attr(
        [("抗雷+8.0", (0, 0, 0, 0), 0.90)]) == 8
    assert give_flow._tooltip_attr(
        [("蓝田玉", (0, 0, 0, 0), 1.0)]) is None


def test_tooltip_level_parsing():
    """宝宝装备提示框「等级：1级」→ 1（全/半角冒号），无等级行 → None。"""
    assert give_flow._tooltip_level(
        [("等级：1级", (0, 0, 0, 0), 0.999)]) == 1
    assert give_flow._tooltip_level(
        [("等级: 12 级", (0, 0, 0, 0), 0.90)]) == 12
    assert give_flow._tooltip_level(
        [("宝宝的乐器，普通的木筝", (0, 0, 0, 0), 0.96)]) is None
    # 描述行里的「N级」没有「等级」前缀，不得当等级行
    assert give_flow._tooltip_level(
        [("1级宝宝装备", (0, 0, 0, 0), 0.99)]) is None


def test_match_icons_uses_catalog_threshold_per_icon(monkeypatch):
    """带数量角标的珍兽丹模板用目录阈值 0.69，其余模板仍用给与默认 0.85。"""
    seen = {}

    def fake_match(bgr, icon, threshold=0.8, region=None):
        seen[icon] = threshold
        return []

    monkeypatch.setattr(give_flow.game_map, "match_frame_all", fake_match)
    give_flow._match_icons(object(), ["item_zhenshoudan.png",
                                      "item_tianwaifeishi.png"])
    assert seen["item_zhenshoudan.png"] == 0.69
    assert seen["item_tianwaifeishi.png"] == give_flow.CANDIDATE_THRESHOLD


def test_pick_and_give_attr_skips_out_of_range(monkeypatch):
    """同款 +8/+9 都命中模板：只递属性落在 9-12 区间的那一件。"""
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="": iter([
            ("当前储物格", {"item_lantianyu.png": [(600, 320), (600, 365)]}),
        ]))
    reads = iter([("蓝田玉", 8), ("蓝田玉", 9)])
    monkeypatch.setattr(give_flow, "read_tooltip",
                        lambda win, pt, kw: next(reads))
    given = []

    def _click(win, pt, name, prefix):
        given.append((pt, name))
        return True, f"已给与「{name}」"

    monkeypatch.setattr(give_flow, "_click_and_give", _click)
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    ok, info = give_flow.pick_and_give_attr(
        object(), [("item_lantianyu.png", "蓝田玉")], 9, 12)
    assert ok and given == [((600, 365), "蓝田玉")]
    assert "蓝田玉" in info


def test_pick_and_give_attr_continues_after_bad_slot(monkeypatch):
    """第 1 格只有 +8（图标命中但属性不达标）→ 必须继续扫后续储物格。

    2026-11-27 实机教训：第 3 格云罗帐+8 图标命中即返回，漏掉后面
    储物格里的 +9 武帝袍，任务卡在给与面板。
    """
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="": iter([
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


def test_pick_and_give_attr_requires_attr_line(monkeypatch):
    """属性行未识别时不递（宁可下轮重试，不递错属性）。"""
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="": iter([
            ("当前储物格", {"item_canghaizhu.png": [(600, 320)]}),
        ]))
    monkeypatch.setattr(give_flow, "read_tooltip",
                        lambda win, pt, kw: ("沧海珠", None))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    called = []
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda *a, **k: called.append(1) or (True, ""))
    ok, info = give_flow.pick_and_give_attr(
        object(), [("item_canghaizhu.png", "沧海珠")], 9, 12)
    assert not ok and called == []
    assert "属性均不满足 9-12" in info


def test_pick_and_give_attr_named_item_accepts_two_forms(monkeypatch):
    """「属性13的忆梦符」：任务道具名称前缀或普通同名款 +13 都可交。

    聚灵台打造的任务道具显示名自带「属性N的」前缀、提示框没有独立抗性
    行（2026-11-27 实机日志「已选择『属性13的忆梦符』」，2026-11-28 用户
    截图「属性13的云罗帐」「任务道具」）；普通同名炼妖石抗性行 +13 同样
    符合要求（用户 2026-11-28 确认），+8/+9 不符不能递。
    """
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="": iter([
            ("当前储物格", {"item_yimengfu.png": [(600, 320)]}),
        ]))
    given = []
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        given.append(name) or (True, f"已给与「{name}」"))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)

    def _run(name_line, attr, named):
        monkeypatch.setattr(give_flow, "read_tooltip",
                            lambda win, pt, kw: (name_line, attr))
        return give_flow.pick_and_give_attr(
            object(), [("item_yimengfu.png", "忆梦符")], 13, 13,
            named_attr_item=named)

    # 任务道具（名称自带属性前缀、无抗性行）：递给
    ok, _info = _run("属性13的忆梦符", None, True)
    assert ok and given == ["属性13的忆梦符"]
    # 普通款（名称无前缀，抗性行 +13）：符合属性13 的要求，递给
    ok2, _info2 = _run("忆梦符", 13, True)
    assert ok2 and given == ["属性13的忆梦符", "忆梦符"]
    # 普通款属性不符（+9）：不递
    ok3, _info3 = _run("忆梦符", 9, True)
    assert not ok3 and given == ["属性13的忆梦符", "忆梦符"]
    # 名称前缀属性不符（属性9、属性行未识别）：不递
    ok4, _info4 = _run("属性9的忆梦符", None, True)
    assert not ok4 and given == ["属性13的忆梦符", "忆梦符"]
    # 名称前缀但属性行矛盾（+9）：不递（属性行为准，防误识别）
    ok5, _info5 = _run("属性13的忆梦符", 9, True)
    assert not ok5 and given == ["属性13的忆梦符", "忆梦符"]


def test_pick_and_give_level_skips_other_and_unknown_levels(monkeypatch):
    """宝宝装备等级给与：只递等级落在 1-2 的；3级/等级未识别一律跳过。"""
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="": iter([
            ("当前储物格", {"item_zhuangzi.png": [(600, 320), (600, 365)],
                          "item_cubuyi.png": [(650, 320)]}),
        ]))
    reads = iter([("庄子", 3), ("庄子", None), ("粗布衣", 1)])
    monkeypatch.setattr(give_flow, "read_tooltip_level",
                        lambda win, pt, kw: next(reads))
    given = []
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        given.append((pt, name)) or (True, f"已给与「{name}」"))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    ok, info = give_flow.pick_and_give_level(
        object(), [("item_zhuangzi.png", "庄子"),
                   ("item_cubuyi.png", "粗布衣")], 1, 2)
    assert ok and given == [((650, 320), "粗布衣")]
    assert "粗布衣" in info


def test_pick_and_give_level_reports_miss(monkeypatch):
    """全部候选等级不达标 → 不点给与并报等级区间。"""
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="": iter([
            ("当前储物格", {"item_muzheng.png": [(600, 320)]}),
        ]))
    monkeypatch.setattr(give_flow, "read_tooltip_level",
                        lambda win, pt, kw: ("木筝", 3))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    called = []
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda *a, **k: called.append(1) or (True, ""))
    ok, info = give_flow.pick_and_give_level(
        object(), [("item_muzheng.png", "木筝")], 1, 2)
    assert not ok and called == []
    assert "等级均不满足 1-2 级" in info


def test_pick_and_give_reports_hover_name_miss_separately(monkeypatch):
    """图标命中但悬停名读不到 → 报「命中未读到名称」，不误报「未找到图标」。

    2026-11-28 实机：规范名用「配饰盒子」而游戏提示名是「佩饰盒子」，
    图标 0.9985 明明命中，日志却报「未找到候选物品图标」，误导排查。
    """
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="": iter([
            ("当前储物格", {"item_sanjipeishihezi.png": [(557, 479)]}),
        ]))
    monkeypatch.setattr(give_flow, "hover_item_name",
                        lambda win, pt, kw: None)
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    called = []
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda *a, **k: called.append(1) or (True, ""))
    ok, info = give_flow.pick_and_give(
        object(), "item_sanjipeishihezi.png",
        accept=lambda n: True, keyword="三级配饰盒子")
    assert not ok and called == []
    assert "命中 1 处但悬停未读到名称" in info
    assert "三级配饰盒子" in info


def test_read_tooltip_full_accepts_regex_keyword(monkeypatch):
    """类名别名用正则取提示行：「五叶属性卡」不中，「稀有五行属性卡！」命中。"""
    import re

    class _Win:
        def capture(self, force_activate=False):
            return "frame"

    monkeypatch.setattr(give_flow, "_hover", lambda win, x, y: True)
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow.game_map, "ocr_region",
                        lambda img, band: ([
                            ("五叶属性卡", (0, 0, 10, 10), 1.0),
                            ("稀有五行属性卡！", (0, 0, 10, 10), 1.0),
                            ("气血：+10%", (0, 0, 10, 10), 1.0),
                        ], None))
    pattern = re.compile(r"稀有.{0,10}?(?:变身卡|属性卡)")
    name, _attr, _level = give_flow.read_tooltip_full(
        _Win(), (600, 400), pattern, band=(0, 0, 100, 100))
    assert name == "稀有五行属性卡！"


def test_pick_and_give_any_scans_storage_slots(monkeypatch):
    """当前储物格没有目标 → 切格后继续全格悬停（未登记物品可能在任意格）。"""
    monkeypatch.setattr(give_flow, "park_cursor", lambda win: None)
    monkeypatch.setattr(give_flow, "_grid_skip_state",
                        lambda win, use_catalog, keyword=None: ((850, 300), [], ()))
    monkeypatch.setattr(give_flow.bag, "is_slot_panel_open", lambda win: True)
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    state = {"slot": 0}
    clicks = []

    def _click(win, x, y):
        state["slot"] += 1
        clicks.append((x, y))

    monkeypatch.setattr(give_flow, "human_click", _click)

    def _hover(win, pt, keyword, band=None):
        # 第 2 个储物格（切格一次后）的某格才出现目标提示行
        if state["slot"] == 1 and pt == (648, 410):
            return "稀有五行属性卡！"
        return None

    monkeypatch.setattr(give_flow, "hover_item_name", _hover)
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        (True, f"已给与「{name}」"))
    ok, info = give_flow.pick_and_give_any(
        object(), accept=lambda n: "稀有" in n, keyword="稀有", prefix="[300环] ")
    assert ok and "稀有五行属性卡" in info
    assert clicks == [(850, 300 + give_flow.GIVE_SLOT_OFFSETS[0])]


def test_empty_grid_points_detects_only_blank_cells():
    """空格判定只看格子底色：有物品的格不会被判空，纯底色格才跳过。"""
    import numpy as np

    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    empty_cell = (648, 410)
    for pt in give_flow._grid_points():
        x, y = pt
        img[y - 16:y + 16, x - 16:x + 16] = give_flow.GIVE_CELL_BG
    # 一个有物品的格：画一块亮色
    x, y = empty_cell
    img[y - 10:y + 10, x - 10:x + 10] = (200, 200, 200)
    empties = give_flow._empty_grid_points(img)
    assert empty_cell not in empties
    assert len(empties) == len(give_flow._grid_points()) - 1


def test_scan_grid_hover_skips_registered_and_empty_cells(monkeypatch):
    """模板命中（已登记非目标）与空格都不悬停；目标格照常悬停。"""
    hovered = []
    monkeypatch.setattr(give_flow, "hover_item_name",
                        lambda win, pt, kw, band=None:
                        hovered.append(pt) or ("目标物品" if pt == (648, 410)
                                               else None))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        (True, f"已给与「{name}」"))
    cover = [(603, 320)]
    empty = ((783, 455),)
    ok, _info = give_flow._scan_grid_hover(
        object(), accept=lambda n: n == "目标物品", keyword="目标物品",
        tried=[], skip_pts=cover, empty_pts=empty)
    assert ok
    assert (603, 320) not in hovered       # 已登记物品：明确不是目标
    assert (783, 455) not in hovered       # 空格
    assert hovered[-1] == (648, 410)


def test_catalog_cover_points_keeps_related_names(monkeypatch):
    """目标名与已登记物品名同族（玄铁令/玄铁晶石）时不参与排除。"""
    from src.device import items as catalog

    def _entry(name):
        return next(e for e in catalog.ITEMS.values() if e.name == name)

    hits = {_entry("玄铁晶石").icon: [(0.95, 100, 100)],
            _entry("海蓝石").icon: [(0.95, 200, 200)],
            # 宝宝装备同族图标高度相似（木筝/宝螺筝 0.933）：不作排除证据
            _entry("木筝").icon: [(0.99, 300, 300)]}

    monkeypatch.setattr(give_flow.game_map, "match_frame_all",
                        lambda bgr, icon, threshold=0.8, region=None:
                        hits.get(icon, []))
    pts = give_flow._catalog_cover_points("frame", keyword="玄铁令")
    assert (200, 200) in pts          # 名称不相关：可跳过悬停
    assert (100, 100) not in pts      # 名称同族：保留悬停（可能是目标）
    assert (300, 300) not in pts      # 宝宝装备：同族图标不参与排除


def test_pick_and_give_any_alias_keeps_registered_cells(monkeypatch):
    """正则别名（超级变身卡）不做已登记图标排除：同类卡也可能可交。"""
    import re

    calls = []
    monkeypatch.setattr(give_flow, "park_cursor", lambda win: None)
    monkeypatch.setattr(give_flow, "_grid_skip_state",
                        lambda win, use_catalog, keyword=None:
                        (calls.append(use_catalog) or (850, 300),
                         [], ()))
    monkeypatch.setattr(give_flow.bag, "is_slot_panel_open", lambda win: False)
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    hovered = []
    monkeypatch.setattr(give_flow, "hover_item_name",
                        lambda win, pt, kw, band=None:
                        hovered.append(pt) or None)
    give_flow.pick_and_give_any(
        object(), accept=lambda n: False,
        keyword=re.compile("稀有.*(?:变身卡|属性卡)"))
    assert calls == [False]                # 别名场景不计算目录排除
    assert (558, 320) in hovered           # 已登记物品的格子仍要悬停


# ---- 储物格切换（给与面板一次只显示一个储物格） ----

class _BoxBase:
    x, y = 850, 300


def test_iter_slot_candidates_yields_all_slots(monkeypatch):
    """当前格 + 5 个储物格逐一产出；格内无候选产出空 hits。"""
    scans = iter([{}, {},
                  {"item_wudipao.png": [(600, 320)]}, {}, {}, {}])
    monkeypatch.setattr(give_flow, "find_candidates_multi",
                        lambda win, icons, threshold=0.85: next(scans))
    monkeypatch.setattr(give_flow, "_hover", lambda *a, **k: True)
    monkeypatch.setattr(give_flow.bag, "find_box_one_close",
                        lambda win: _BoxBase())
    monkeypatch.setattr(give_flow.bag, "is_slot_panel_open", lambda win: True)
    clicks = []
    monkeypatch.setattr(give_flow, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    slots = list(give_flow.iter_slot_candidates(object(), ["x"]))
    assert len(slots) == 6  # 当前格 + 5 格
    assert clicks == [(850, 300 + off) for off in give_flow.GIVE_SLOT_OFFSETS]
    assert slots[2][1] == {"item_wudipao.png": [(600, 320)]}


def test_iter_slot_candidates_aborts_when_panel_gone(monkeypatch):
    """切格前面板丢失（被地图/其它面板遮挡）→ 立即中止，绝不盲点。"""
    monkeypatch.setattr(give_flow, "find_candidates_multi",
                        lambda *a, **k: {})
    monkeypatch.setattr(give_flow, "_hover", lambda *a, **k: True)
    monkeypatch.setattr(give_flow.bag, "find_box_one_close",
                        lambda win: _BoxBase())
    monkeypatch.setattr(give_flow.bag, "is_slot_panel_open", lambda win: False)
    clicks = []
    monkeypatch.setattr(give_flow, "human_click",
                        lambda *a, **k: clicks.append(1))
    slots = list(give_flow.iter_slot_candidates(object(), ["x"]))
    assert len(slots) == 1 and clicks == []  # 只有当前格，未盲点


# ---- 双选一给与面板（2026-11-27 实机「千年魂石或天书残卷一或二」） ----

def test_pick_choice_and_give_selects_then_confirms(monkeypatch):
    """点物品格图标 → 待给予框复核 → 点确定；面板关闭判成功。"""
    class _Win:
        def capture(self, force_activate=False):
            return object()

    clicks = []
    monkeypatch.setattr(give_flow, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(give_flow.game_map, "match_frame_multi",
                        lambda bgr, icons, threshold, regions:
                        {"item_qiannianhuns.png": (613, 516)})

    def _match(bgr, icon, threshold=0.8, region=None, fallback=True):
        if region == give_flow.GIVE_CHOICE_PENDING_BAND:
            return (692, 337)
        if region == give_flow.GIVE_CHOICE_CONFIRM_BAND:
            return (698, 476)
        return None

    monkeypatch.setattr(give_flow.game_map, "match_frame_np", _match)
    monkeypatch.setattr(give_flow, "give_choice_panel_open", lambda img: False)
    ok, info = give_flow.pick_choice_and_give(
        _Win(), [("item_qiannianhuns.png", "千年魂石")])
    assert ok and clicks == [(613, 516), (698, 476)]
    assert "千年魂石" in info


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


def test_choice_panel_detected_from_dialog_items():
    """双选一面板：follow 的 OCR 掩码帧上模板失效，用对话区文本判定。"""
    items = [
        ("请从两种物品任选一种给予（雅誉不同）", (527, 270, 828, 284), 0.93),
        ("雅誉", (527, 407, 570, 431), 0.99),
        ("雅誉", (698, 408, 740, 431), 0.99),
    ]
    assert give_flow.give_choice_panel_in_items(items)
    # 说明行 OCR 漏读：两行「雅誉」需求行兜底
    assert give_flow.give_choice_panel_in_items([
        ("雅誉", (527, 407, 570, 431), 0.99),
        ("雅誉", (698, 408, 740, 431), 0.99)])
    # 左侧任务追踪文本里的「雅誉」不算（rect[0] < 400）
    assert not give_flow.give_choice_panel_in_items([
        ("找到一个千年魂石(40点雅誉)或天书残卷一或二(3点雅誉)",
         (21, 284, 199, 306), 0.97)])
    assert not give_flow.give_choice_panel_in_items([])


def test_npc_names_match_tolerates_one_char_ocr_error():
    """追踪面板 NPC 名 1 字 OCR 误读不得拦截给与（2026-11-27 实机）。

    「彩翼仙子」读成「彩算仙子」；短名/差异大仍严格拦截防给错。
    """
    assert give_flow.npc_names_match("彩算仙子", "彩翼仙子") is True
    assert give_flow.npc_names_match("彩翼仙子", "彩翼仙子") is True
    assert give_flow.npc_names_match("彩翼", "彩翼仙子") is True   # 截断
    assert give_flow.npc_names_match("黑熊精", "梅花仙") is False
    assert give_flow.npc_names_match("阿旺", "阿王") is False     # 短名严格
    assert give_flow.npc_names_match("", "彩翼仙子") is True      # 无可比对
    assert give_flow.npc_names_match("彩翼仙子", "") is True


# ---- 双选一面板逐格悬停（等级类别「11~14级装备」，用户 2026-11-28） ----

def _blank_frame():
    import numpy as np
    from PIL import Image
    arr = np.zeros((831, 1378, 3), dtype=np.uint8)
    for x, y in give_flow.choice_cell_points():
        arr[y - 22:y + 22, x - 22:x + 22] = give_flow.GIVE_CHOICE_CELL_BG
    return arr, Image


def test_cn_number_and_choice_tooltip_level():
    """提示框等级：中文「【等级】十一级」（高级装备）与阿拉伯「等级：1级」
    （宝宝装备）都支持；「等级需求 100级或3转」不得误读。"""
    assert give_flow.cn_number("十一") == 11
    assert give_flow.cn_number("十四") == 14
    assert give_flow.cn_number("十六") == 16
    assert give_flow.cn_number("二十") == 20
    assert give_flow.cn_number("一百六十") == 160
    assert give_flow.cn_number("") is None
    assert give_flow.parse_tooltip_level("【等级】十一级") == 11
    assert give_flow.parse_tooltip_level("【等级】十四级") == 14
    assert give_flow.parse_tooltip_level("等级：1级") == 1
    assert give_flow.parse_tooltip_level("等级需求 100级或3转") is None
    assert give_flow.parse_tooltip_level("来自修罗界的战爪，威力无穷。") is None


def test_choice_occupied_cells_detects_items():
    """物品格占用判定：空格纯底色 → 空；有图标 → 只报该格。"""
    arr, Image = _blank_frame()
    img = Image.fromarray(arr)
    assert give_flow.choice_occupied_cells(img) == []
    pts = give_flow.choice_cell_points()
    x, y = pts[3]
    arr[y - 22:y + 22, x - 22:x + 22] = (200, 60, 30)
    assert give_flow.choice_occupied_cells(Image.fromarray(arr)) == [(x, y)]


def _patch_grid_pick(monkeypatch, occupied, reads, status_open):
    import numpy as np
    from PIL import Image

    class _Win:
        def capture(self, force_activate=False):
            return Image.fromarray(np.zeros((831, 1378, 3), np.uint8))

    clicks = []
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
                        lambda *a, **k: (700, 470))

    def _click(win, x, y):
        clicks.append((x, y))
        status_open["open"] = False  # 点确定后面板关闭

    monkeypatch.setattr(give_flow, "human_click", _click)
    return _Win(), clicks


def test_pick_choice_by_grid_picks_level_in_range(monkeypatch):
    """逐格悬停：11 级装备满足 11~14 区间 → 选中并点确定。"""
    cells = [(600, 320), (651, 320)]
    reads = {cells[0]: ("天魔爪", 11, ["天魔爪", "【等级】十一级"]),
             cells[1]: ("玄铁令", 16, ["玄铁令", "【等级】十六级"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    status, info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)", lambda n, lv: lv is not None
               and 11 <= lv <= 14)])
    assert status == "given" and "天魔爪" in info
    assert clicks == [(600, 320), (700, 470)]


def test_pick_choice_by_grid_empty_and_no_match(monkeypatch):
    """全空格 → empty（不点）；等级不符 → no_match（绝不递出）。"""
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, [], {}, state)
    status, _info = give_flow.pick_choice_by_grid(win, [])
    assert status == "empty" and clicks == []

    cells = [(600, 320)]
    reads = {cells[0]: ("天魔爪", 16, ["天魔爪", "【等级】十六级"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    status, info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)", lambda n, lv: lv is not None
               and 11 <= lv <= 14)])
    assert status == "no_match" and "天魔爪" in info and clicks == []


def test_close_choice_panel_clicks_x(monkeypatch):
    """关闭双选一面板：点右上角 X（Esc 无效），面板标题消失判成功。"""
    import numpy as np
    from PIL import Image

    class _Win:
        def capture(self, force_activate=False):
            return Image.fromarray(np.zeros((831, 1378, 3), np.uint8))

    state = {"open": True}
    clicks = []
    monkeypatch.setattr(give_flow, "give_choice_panel_open",
                        lambda img: state["open"])
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(give_flow.game_map, "best_match_np",
                        lambda *a, **k: (0.99, (866, 251)))

    def _click(win, x, y):
        clicks.append((x, y))
        state["open"] = False

    monkeypatch.setattr(give_flow, "human_click", _click)
    assert give_flow.close_choice_panel(_Win()) is True
    assert clicks == [(866, 251)]
    # 面板已不在场：直接成功、不再点
    state["open"] = False
    assert give_flow.close_choice_panel(_Win()) is True
    assert clicks == [(866, 251)]


def test_pick_choice_by_grid_read_failed_never_crafts(monkeypatch):
    """格里有物品但提示框一次都读不到 → read_failed（不得据此去庭院打造）。"""
    cells = [(600, 320)]
    reads = {cells[0]: (None, None, [])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    status, _info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)",
               lambda n, lv: n is not None or lv is not None)])
    assert status == "read_failed" and clicks == []
