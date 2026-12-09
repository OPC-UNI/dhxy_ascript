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

    def fake_match(bgr, icon, threshold=0.8, region=None, crop=None):
        seen[icon] = threshold
        return []

    monkeypatch.setattr(give_flow.game_map, "match_frame_all", fake_match)
    give_flow._match_icons(object(), ["item_zhenshoudan.png",
                                      "item_tianwaifeishi.png"])
    assert seen["item_zhenshoudan.png"] == 0.69
    assert seen["item_tianwaifeishi.png"] == give_flow.CANDIDATE_THRESHOLD


def test_lianyaoshi_cropped_templates_match_any_attribute_badge():
    """炼妖石模板裁角标：霄汉鼎 +10 款必须被定位（2026-11-30 实机漏交）。

    当日女儿国给与面板真帧：霄汉鼎模板带左上数量角标「2」+右下属性
    角标「+9」，面板里是 +10 款且无数量角标，整图匹配仅 0.616 < 0.8，
    从未被悬停读取（日志只读到云罗帐+8，报「属性均不满足 9-12」）。
    裁掉两个角标区后同一帧 1.000；同帧其它炼妖石模板异品最高 0.855，
    0.9 阈值下不得误命中。
    """
    import cv2
    import numpy as np
    from pathlib import Path
    from src.device import items

    band = cv2.imread(
        str(Path(__file__).resolve().parent / "fixtures"
            / "give_panel_lianyaoshi_plus10.png"), cv2.IMREAD_COLOR)
    assert band is not None
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    l, t, r, b = give_flow.GIVE_PANEL_BAND
    assert band.shape[:2] == (b - t, r - l)
    frame[t:b, l:r] = band

    hits = give_flow._match_icons(frame, ["item_xiaohanding.png"])
    pts = hits.get("item_xiaohanding.png") or []
    # 霄汉鼎 +10 在 (710,378) 格；裁角标后模板中心偏右上 ~(718,369)
    assert any(abs(x - 718) <= 8 and abs(y - 369) <= 8 for x, y in pts), pts

    others = [items.icon(k) for k in (
        "canghaizhu", "lantianyu", "lingxijiao",
        "yunluozhang", "wudipao", "pixiezhu", "lieyansha", "yimengfu")]
    assert give_flow._match_icons(frame, others) == {}


def test_lianyaoshi_target_survives_catalog_exclusion():
    """真帧 +10 霄汉鼎：类别外已登记物品的排除不得覆盖目标候选格。

    2026-11-30 实机同帧有猕猴桃/天书/珍兽丹等已登记物品，排除点都在
    其它格子；目标 (718,369) 附近无排除点，悬停照常发生。
    """
    import cv2
    import numpy as np
    from pathlib import Path
    from src.device import items

    band = cv2.imread(
        str(Path(__file__).resolve().parent / "fixtures"
            / "give_panel_lianyaoshi_plus10.png"), cv2.IMREAD_COLOR)
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    l, t, r, b = give_flow.GIVE_PANEL_BAND
    frame[t:b, l:r] = band
    cands = items.find_by_category_range("炼妖石", 9, 12)
    hits = give_flow._match_icons(frame, [c.icon for c in cands])
    pts = [pt for ps in hits.values() for pt in ps]
    assert pts, "真帧应命中霄汉鼎 +10 候选"
    names = {c.name for c in cands}
    skip = give_flow._nonfamily_cover_points(frame, "炼妖石", names)
    assert all(not give_flow._near_grid_point(pt, skip) for pt in pts)


def test_pick_and_give_attr_skips_out_of_range(monkeypatch):
    """同款 +8/+9 都命中模板：只递属性落在 9-12 区间的那一件。"""
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter([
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


def test_pick_and_give_attr_family_passes_catalog_exclusion(monkeypatch):
    """属性类别给与：family 触发目录排除，候选名集合传入（同名豁免）。"""
    seen = {}
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", skip=None:
        (seen.update(skip=skip) or iter([("当前储物格", {})])))
    monkeypatch.setattr(
        give_flow, "_nonfamily_cover_points",
        lambda bgr, family, names=(), region=None:
        (seen.update(family=family, names=set(names)) or []))
    give_flow.pick_and_give_attr(
        object(), [("item_lantianyu.png", "蓝田玉")], 9, 12,
        family="炼妖石")
    assert callable(seen["skip"])
    assert seen["skip"]("bgr") == []
    assert seen["family"] == "炼妖石" and seen["names"] == {"蓝田玉"}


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


def test_pick_and_give_attr_requires_attr_line(monkeypatch):
    """属性行未识别时不递（宁可下轮重试，不递错属性）。"""
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter([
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
        lambda win, icons, prefix="", **k: iter([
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


def test_attr_in_name_supports_fixed_and_range():
    """打造款名称前缀判定：「属性13的云罗帐」定值/「属性10的忆梦符」区间。"""
    assert give_flow.attr_in_name("属性13的云罗帐", 13)
    assert give_flow.attr_in_name("封装好的属性13的云罗帐", 13)
    assert not give_flow.attr_in_name("属性9的云罗帐", 13)
    assert not give_flow.attr_in_name("云罗帐", 13)
    assert give_flow.attr_in_name("属性10的沧海珠", 9, 12)
    assert not give_flow.attr_in_name("属性8的沧海珠", 9, 12)
    assert not give_flow.attr_in_name("属性13的沧海珠", 9, 12)


def test_pick_and_give_attr_category_accepts_crafted_name_prefix(monkeypatch):
    """类别型（属性13的炼妖石）接受聚灵台打造款「属性13的xxx」。

    用户 2026-11-30：属性13的炼妖石，所有类别为炼妖石的都可交，包括
    属性13的xxx 这样打造出来的。打造款提示框无独立抗性行，按名称前缀
    判定；属性不符的打造款（属性9）与普通款 +9 一样不递。
    """
    def _run(required_low, required_high, reads):
        monkeypatch.setattr(
            give_flow, "iter_slot_candidates",
            lambda win, icons, prefix="", **k: iter([
                ("当前储物格", {"item_canghaizhu.png": list(reads)}),
            ]))
        monkeypatch.setattr(give_flow, "read_tooltip",
                            lambda win, pt, kw: reads[pt])
        given = []
        monkeypatch.setattr(
            give_flow, "_click_and_give",
            lambda win, pt, name, prefix:
            given.append(name) or (True, f"已给与「{name}」"))
        monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
        ok, _info = give_flow.pick_and_give_attr(
            object(), [("item_canghaizhu.png", "沧海珠")],
            required_low, required_high)
        return ok, given

    # 定值 13：打造款「属性13的沧海珠」可交，「属性9的」不递
    reads = {(600, 320): ("属性9的沧海珠", None),
             (600, 365): ("属性13的沧海珠", None)}
    ok, given = _run(13, 13, reads)
    assert ok and given == ["属性13的沧海珠"]
    # 区间 9-12：打造款「属性10的忆梦符」同理
    reads = {(600, 320): ("属性10的沧海珠", None)}
    ok, given = _run(9, 12, reads)
    assert ok and given == ["属性10的沧海珠"]


def test_pick_and_give_attr_category_reads_generic_crafted_name(monkeypatch):
    """类别给与读名关键词并入类别名：认得出「属性13的炼妖石」通用打造款。

    2026-12-05 实机可乐可口：聚灵台为类别任务打造的道具直接叫「属性13的
    炼妖石」（不含具体石名），只按候选石名读名 → 悬停到了却读不到名称、
    被跳过（用户报告「悬停看到这个属性13的炼妖石，为什么没有选择提交」）。
    与背包预检 courtyard_craft._attr_verify 同口径：关键词 = 候选石名 |
    类别名，属性仍按名称前缀复核。
    """
    keywords = []
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter([
            ("当前储物格", {"item_canghaizhu.png": [(600, 320)]}),
        ]))

    def _read(win, pt, kw):
        keywords.append(kw)
        return ("属性13的炼妖石", None)

    monkeypatch.setattr(give_flow, "read_tooltip", _read)
    given = []
    monkeypatch.setattr(
        give_flow, "_click_and_give",
        lambda win, pt, name, prefix:
        given.append(name) or (True, f"已给与「{name}」"))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    ok, _info = give_flow.pick_and_give_attr(
        object(), [("item_canghaizhu.png", "沧海珠")], 13, 13,
        family="炼妖石")
    assert ok and given == ["属性13的炼妖石"]
    kw = keywords[0]
    assert kw.search("属性13的炼妖石") and kw.search("沧海珠")
    assert not kw.search("属性13的云罗帐")


def test_pick_and_give_level_skips_other_and_unknown_levels(monkeypatch):
    """宝宝装备等级给与：只递等级落在 1-2 的；3级/等级未识别一律跳过。"""
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter([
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
        lambda win, icons, prefix="", **k: iter([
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


def test_nonfamily_cover_points_skips_family_and_baby_gear(monkeypatch):
    """候选类别悬停排除：族外已登记物品命中才排除；宝宝装备不作证据。"""
    from src.device import items as catalog

    def _entry(pred):
        return next(e for e in catalog.ITEMS.values() if pred(e))

    hits = {_entry(lambda e: e.name == "海蓝石").icon: [(0.95, 200, 200)],
            _entry(lambda e: e.name == "木筝").icon: [(0.99, 300, 300)],
            # 忆梦符 2026-12-05 起 category=炼妖石（同名同图两条已合并）
            _entry(lambda e: e.name == "忆梦符").icon: [(0.96, 400, 400)]}
    monkeypatch.setattr(give_flow.game_map, "match_frame_all",
                        lambda bgr, icon, threshold=0.8, region=None,
                        crop=None: hits.get(icon, []))
    pts = give_flow._nonfamily_cover_points(
        "frame", "炼妖石", names={"忆梦符"})
    assert (200, 200) in pts          # 海蓝石：族外 → 跳过悬停
    assert (300, 300) not in pts      # 宝宝装备图标相似：不作排除证据
    assert (400, 400) not in pts      # 忆梦符：候选族内 → 保留悬停


def test_find_candidates_frame_drops_hits_near_exclusion(monkeypatch):
    """候选命中落在已登记非目标物品上 → 剔除，其余保留（同帧判定）。"""
    class _Win:
        def capture(self, force_activate=False):
            return object()

    monkeypatch.setattr(give_flow.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(give_flow, "_match_icons",
                        lambda bgr, icons, threshold:
                        {"a.png": [(600, 320), (700, 400)]})
    win = _Win()
    hits, dropped = give_flow._find_candidates_frame(
        win, ["a.png"], 0.8, skip=lambda bgr: [(601, 321)])
    assert hits == {"a.png": [(700, 400)]} and dropped == 1
    hits, dropped = give_flow._find_candidates_frame(win, ["a.png"], 0.8)
    assert hits == {"a.png": [(600, 320), (700, 400)]} and dropped == 0


def test_pick_and_give_reports_hover_name_miss_separately(monkeypatch):
    """图标命中但悬停名读不到 → 报「命中未读到名称」，不误报「未找到图标」。

    2026-11-28 实机：规范名用「配饰盒子」而游戏提示名是「佩饰盒子」，
    图标 0.9985 明明命中，日志却报「未找到候选物品图标」，误导排查。
    """
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter([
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


def test_pick_and_give_any_of_picks_first_accepted_candidate(monkeypatch):
    """多候选提交：每格一帧匹配全部候选图标，按候选顺序悬停读名，
    读不到/名称不符继续，第一个复核通过即给与（缺的候选不空转全格）。"""
    slots = [
        ("储物格 1/5", {"item_a.png": [(600, 320)],
                        "item_b.png": [(680, 320)]}),
        ("储物格 2/5", {"item_b.png": [(600, 365)]}),
    ]
    monkeypatch.setattr(
        give_flow, "iter_slot_candidates",
        lambda win, icons, prefix="", **k: iter(slots))
    reads = {("甲", 600): None,          # 甲悬停读不到名称（瞬态）
             ("乙", 680): "乙",           # 名称不完整 → 复核不通过
             ("乙", 600): "乙物品"}       # 命中
    monkeypatch.setattr(give_flow, "hover_item_name",
                        lambda win, pt, kw: reads.get((kw, pt[0])))
    given = []
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        given.append((pt, name)) or (True, f"已给与「{name}」"))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    status, info = give_flow.pick_and_give_any_of(object(), [
        ("item_a.png", "甲", lambda n: "甲" in n),
        ("item_b.png", "乙", lambda n: "乙物品" in n),
    ])
    assert status == "given" and "乙物品" in info
    assert given == [((600, 365), "乙物品")]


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
                            ("五叶属性卡", (250, 340, 470, 370), 1.0),
                            ("稀有五行属性卡！", (250, 340, 520, 370), 1.0),
                            ("气血：+10%", (250, 380, 470, 400), 1.0),
                        ], None))
    pattern = re.compile(r"稀有.{0,10}?(?:变身卡|属性卡)")
    name, _attr, _level = give_flow.read_tooltip_full(
        _Win(), (600, 400), pattern, band=(0, 0, 100, 100))
    assert name == "稀有五行属性卡！"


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


def test_pick_and_give_any_scans_storage_slots(monkeypatch):
    """第 1 格没有目标 → 切格后继续全格悬停（未登记物品可能在任意格）。"""
    monkeypatch.setattr(give_flow, "park_cursor", lambda win: None)
    monkeypatch.setattr(give_flow, "_grid_skip_state",
                        lambda win, keyword=None, possible=None:
                        ((850, 300), [], ()))
    monkeypatch.setattr(give_flow.bag, "find_box_one_close",
                        lambda win: _BoxBase())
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
        if state["slot"] == 2 and pt == (658, 429):
            return "稀有五行属性卡！"
        return None

    monkeypatch.setattr(give_flow, "hover_item_name", _hover)
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        (True, f"已给与「{name}」"))
    ok, info = give_flow.pick_and_give_any(
        object(), accept=lambda n: "稀有" in n, keyword="稀有", prefix="[300环] ")
    assert ok and "稀有五行属性卡" in info
    assert clicks == [(850, 300 + off) for off in give_flow.GIVE_SLOT_OFFSETS[:2]]


def test_empty_grid_points_detects_only_blank_cells():
    """空格判定只看格子底色：有物品的格不会被判空，纯底色格才跳过。"""
    import numpy as np

    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    empty_cell = (658, 429)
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
                        hovered.append(pt) or ("目标物品" if pt == (658, 429)
                                               else None))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    monkeypatch.setattr(give_flow, "_click_and_give",
                        lambda win, pt, name, prefix:
                        (True, f"已给与「{name}」"))
    cover = [(607, 327)]
    empty = ((811, 480),)
    ok, _info = give_flow._scan_grid_hover(
        object(), accept=lambda n: n == "目标物品", keyword="目标物品",
        tried=[], skip_pts=cover, empty_pts=empty)
    assert ok
    assert (607, 327) not in hovered       # 已登记物品：明确不是目标
    assert (811, 480) not in hovered       # 空格
    assert hovered[-1] == (658, 429)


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
                        lambda bgr, icon, threshold=0.8, region=None,
                        crop=None: hits.get(icon, []))
    pts = give_flow._catalog_cover_points("frame", keyword="玄铁令")
    assert (200, 200) in pts          # 名称不相关：可跳过悬停
    assert (100, 100) not in pts      # 名称同族：保留悬停（可能是目标）
    assert (300, 300) not in pts      # 宝宝装备：同族图标不参与排除


def test_names_related_strips_attr_prefix_and_tolerates_one_dropout():
    """「属性13的武袍」与登记名「武帝袍」：剥属性前缀 + 1 字掉字容差。

    2026-11-30 实机：追踪 OCR 掉「帝」，给与关键词「属性13的武袍」不得
    把已登记的武帝袍格子当成「明确不是目标」排除（宁可多悬停一格）。
    """
    assert give_flow.names_related("属性13的武袍", "武帝袍") is True
    assert give_flow.names_related("属性13的武帝袍", "武帝袍") is True
    assert give_flow.names_related("属性13的云罗帐", "武帝袍") is False


def test_catalog_cover_points_crops_bag_cell_templates(monkeypatch):
    """item_bag_* 整格模板按中心图标区 +0.95 匹配，普通图标保持原口径。

    2026-11-30 给与面板真帧：自动录入的 48x48 整格模板（神行符）原图
    匹配 best 0.54、一帧都命不中，裁中心区后 0.994——不裁这类已登记
    物品永远排除不掉，逐格悬停 ~2s/格白耗。
    """
    from src.device import items as catalog

    def _entry(name):
        return next(e for e in catalog.ITEMS.values() if e.name == name)

    calls = {}

    def _match(bgr, icon, threshold=0.8, region=None, crop=None):
        calls[icon] = (threshold, crop)
        return []

    monkeypatch.setattr(give_flow.game_map, "match_frame_all", _match)
    give_flow._catalog_cover_points("frame")
    assert calls[_entry("神行符").icon] == (
        give_flow.BAG_CELL_COVER_THRESHOLD, give_flow.BAG_CELL_CROP)
    # 2026-12-05 起炼妖石也统一为整格模板；预裁手写模板（猕猴桃）保持原口径
    assert calls[_entry("辟邪珠").icon] == (
        give_flow.BAG_CELL_COVER_THRESHOLD, give_flow.BAG_CELL_CROP)
    assert calls[_entry("猕猴桃").icon] == (
        give_flow.CATALOG_EXCLUDE_THRESHOLD, None)


def test_catalog_cover_points_alias_possible_excludes_impossible(monkeypatch):
    """类名别名按名称必要条件排除：海蓝石明确不是稀有卡→跳过悬停；
    五叶属性卡仍可能→保留悬停；宝宝装备同族图标不参与排除。"""
    from src.device import items as catalog

    def _entry(name):
        return next(e for e in catalog.ITEMS.values() if e.name == name)

    hits = {_entry("海蓝石").icon: [(0.95, 200, 200)],
            _entry("五叶属性卡").icon: [(0.95, 300, 300)],
            _entry("木筝").icon: [(0.99, 400, 400)]}
    monkeypatch.setattr(give_flow.game_map, "match_frame_all",
                        lambda bgr, icon, threshold=0.8, region=None,
                        crop=None: hits.get(icon, []))
    possible = lambda name: catalog.alias_catalog_possible("超级变身卡", name)
    pts = give_flow._catalog_cover_points("frame", possible=possible)
    assert (200, 200) in pts          # 海蓝石：不可能是变身卡 → 跳过
    assert (300, 300) not in pts      # 五叶属性卡：仍可能 → 照常悬停
    assert (400, 400) not in pts      # 宝宝装备：不参与排除


def test_pick_and_give_any_alias_passes_name_possible(monkeypatch):
    """正则别名把名称级可能判定传给模板排除（不再整段放弃排除）。"""
    import re

    calls = []
    monkeypatch.setattr(give_flow, "park_cursor", lambda win: None)
    monkeypatch.setattr(give_flow, "_grid_skip_state",
                        lambda win, keyword=None, possible=None:
                        (calls.append((keyword, possible)) or (850, 300),
                         [(556, 327)], ()))
    monkeypatch.setattr(give_flow.bag, "find_box_one_close",
                        lambda win: _BoxBase())
    monkeypatch.setattr(give_flow.bag, "is_slot_panel_open", lambda win: False)
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    hovered = []
    monkeypatch.setattr(give_flow, "hover_item_name",
                        lambda win, pt, kw, band=None:
                        hovered.append(pt) or None)
    possible = lambda name: name == "五叶属性卡"
    give_flow.pick_and_give_any(
        object(), accept=lambda n: False,
        keyword=re.compile("稀有.*(?:变身卡|属性卡)"),
        catalog_possible=possible)
    assert calls and calls[0][0] is None   # 正则关键词不按字符串名排除
    assert calls[0][1] is possible         # 名称级判定透传
    assert (556, 327) not in hovered       # 模板命中的非目标格不悬停
    assert (607, 327) in hovered           # 其余格照常悬停


# ---- 储物格切换（给与面板一次只显示一个储物格） ----

class _BoxBase:
    x, y = 850, 300


def test_iter_slot_candidates_scans_each_slot_once(monkeypatch):
    """从第 1 格按钮起逐格点击扫描：5 格各扫一次，不再单独扫当前格。

    2026-11-30 用户实机：面板打开时显示的格被「当前格扫描 + 点第 1 格」
    重复扫描，同一格悬停两遍。固定顺序逐格扫描不存在重复格。
    """
    scans = iter([{}, {"item_wudipao.png": [(600, 320)]}, {}, {}, {}])
    monkeypatch.setattr(give_flow, "_find_candidates_frame",
                        lambda win, icons, threshold, skip=None:
                        (next(scans), 0))
    monkeypatch.setattr(give_flow, "_hover", lambda *a, **k: True)
    monkeypatch.setattr(give_flow.bag, "find_box_one_close",
                        lambda win: _BoxBase())
    monkeypatch.setattr(give_flow.bag, "is_slot_panel_open", lambda win: True)
    clicks = []
    monkeypatch.setattr(give_flow, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(give_flow.time, "sleep", lambda s: None)
    slots = list(give_flow.iter_slot_candidates(object(), ["x"]))
    assert len(slots) == 5  # 每格恰好一次
    assert clicks == [(850, 300 + off) for off in give_flow.GIVE_SLOT_OFFSETS]
    assert slots[1][1] == {"item_wudipao.png": [(600, 320)]}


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


def test_choice_panel_options_reads_two_item_columns():
    """双选一面板两列「物品 <名称> + 雅誉 <N>」→ 候选（2026-12-09 实机）。

    追踪文案折行续行（行首「)」）被 OCR 漏读时只剩一种候选，面板这两列
    是当前面板全部可交物品的权威来源。坐标取自 18:57 实机截图 OCR。
    """
    items = [
        ("请从两种物品任选一种给予（雅誉不同）", (529, 264, 829, 285), 0.98),
        ("待给予", (672, 318, 716, 341), 1.00),
        ("物品", (676, 335, 709, 356), 1.00),       # 待给予框标签：无同列名称
        ("物品", (527, 381, 570, 404), 1.00),
        ("天书残卷四或六", (568, 382, 665, 403), 1.00),
        ("物品", (698, 382, 741, 404), 1.00),
        ("金丹", (736, 384, 769, 404), 1.00),
        ("雅誉", (527, 406, 573, 432), 1.00),
        ("3", (568, 411, 587, 428), 1.00),
        ("雅誉", (699, 408, 742, 431), 1.00),
        ("40", (738, 411, 757, 428), 1.00),
        ("确定", (672, 459, 718, 482), 1.00),
        ("NPC：嬤嬤", (518, 615, 608, 637), 0.76),
    ]
    assert give_flow.choice_panel_options(items) == [
        ("天书残卷四或六", 3), ("金丹", 40)]
    # 雅誉数字太小读不到：名称仍要读出（雅誉置 None）
    no_digits = [it for it in items if it[0] not in ("3", "40")]
    assert give_flow.choice_panel_options(no_digits) == [
        ("天书残卷四或六", None), ("金丹", None)]
    # 没有面板两列（只有左侧任务追踪文本）→ 不猜
    assert give_flow.choice_panel_options([
        ("找到一个金丹(40点雅誉)或天书残卷四或六(3点雅誉)",
         (21, 331, 221, 366), 0.97)]) == []


def test_npc_names_match_tolerates_one_char_ocr_error():
    """追踪面板 NPC 名 1 字 OCR 误读不得拦截给与（2026-11-27 实机）。

    「彩翼仙子」读成「彩算仙子」；2026-11-30 实机「山妖头领」行尾只读到
    误读的「山妖之」（末字「头」读成「之」且截断），短名/差异大仍严格
    拦截防给错。
    """
    assert give_flow.npc_names_match("彩算仙子", "彩翼仙子") is True
    assert give_flow.npc_names_match("彩翼仙子", "彩翼仙子") is True
    assert give_flow.npc_names_match("彩翼", "彩翼仙子") is True   # 截断
    assert give_flow.npc_names_match("山妖之", "山妖头领") is True  # 截断+末字误读
    assert give_flow.npc_names_match("黑熊精", "梅花仙") is False
    assert give_flow.npc_names_match("山妖之", "梅花仙子") is False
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


def test_merge_tooltip_rows_joins_split_title_drops_vertical_label():
    """提示框标题同行拆框合并 + 竖排分类标签过滤（2026-12-09 实机）。

    实机提示框标题被 OCR 拆成「天」「书残卷 第二」「卷」多个同行框，且
    深色半透明底透出左侧竖排「道具」标签——旧「最短行」名称启发式把
    「天」「道具」当物品名，卷号 matcher 全不命中卡死。合并后标题恢复。
    """
    lines = [
        ("道具", [520, 500, 538, 545], 0.90),        # 竖排标签：窄高框
        ("天", [560, 508, 580, 530], 0.80),          # 标题拆框碎片
        ("书残卷 第二", [580, 508, 700, 530], 0.92),
        ("卷", [700, 508, 720, 530], 0.85),
        ("蕴含灵宝神威的印鉴", [560, 535, 760, 555], 0.90),
    ]
    merged = give_flow._merge_tooltip_rows(lines)
    assert merged[0] == "天书残卷 第二卷"
    assert merged[1] == "蕴含灵宝神威的印鉴"
    assert all("道具" not in t for t in merged)
    # 无拆框的单行提示框原样保留
    assert give_flow._merge_tooltip_rows(
        [("灵心要诀", [560, 508, 640, 530], 0.99)]) == ["灵心要诀"]
    assert give_flow._merge_tooltip_rows([]) == []


def test_pick_choice_by_grid_submits_listed_item_when_names_unreadable(
        monkeypatch):
    """提示框名称读成碎片（「天」「卷一」）→ 按用户规则提交面板列出的物品。

    2026-12-09 实机：双选一面板只列了天书残卷（灵心要诀不在），悬停提示
    标题被 OCR 拆成「天」「卷一」碎片，卷号 matcher 全不命中，旧逻辑每轮
    「物品格没有可交物品」空转到用户停进程。用户规则：面板列出来的都是
    本次可交物品，没有高雅誉的就提交低雅誉的——识别不了时按格子顺序
    任选一格提交，不得空转。
    """
    cells = [(563, 515), (614, 515)]
    reads = {cells[0]: ("天", None, ["天", "卷一"]),
             cells[1]: ("卷一", None, ["卷一"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    status, info = give_flow.pick_choice_by_grid(
        win, [("天书卷号 [1, 2]", lambda n, lv, lines=None: False)])
    assert status == "given"
    # 第一格选中 + 点确定；读到的碎片名进描述
    assert clicks == [cells[0], CONFIRM_PT]
    assert "天" in info


def test_pick_choice_by_grid_stops_scan_on_top_priority_hit(monkeypatch):
    """最高优先候选命中即选物，不再悬停剩余格（2026-12-04 实机：12 级装备
    已命中仍逐格扫满 6 格，用户以为脚本不提交而手动停止）。"""
    cells = [(563, 515), (614, 515), (665, 515)]
    reads = {cells[0]: ("修罗战靴", 12, ["修罗战靴", "【等级】十二级"]),
             cells[1]: ("寒玉手", 11, ["寒玉手", "【等级】十一级"]),
             cells[2]: ("灵犀角", None, ["灵犀角", "抗混乱 +9.0%"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    seen = []
    monkeypatch.setattr(
        give_flow, "read_choice_cell",
        lambda win, pt, prefix="": seen.append(pt) or reads[pt])
    status, info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)", lambda n, lv: lv is not None
               and 11 <= lv <= 14),
              ("9-12属性的炼妖石(2雅誉)", lambda n, lv, lines=None: True)])
    assert status == "given" and "修罗战靴" in info
    assert seen == [cells[0]]                 # 命中后剩余格不再悬停
    assert clicks == [cells[0], (700, 470)]


def test_pick_choice_by_grid_scans_on_after_lower_priority_hit(monkeypatch):
    """低雅誉候选命中不提前停：继续扫描，更高优先候选出现时选高者。"""
    cells = [(563, 515), (614, 515)]
    reads = {cells[0]: ("灵犀角", None, ["灵犀角", "抗混乱 +9.0%"]),
             cells[1]: ("修罗战靴", 12, ["修罗战靴", "【等级】十二级"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    seen = []
    monkeypatch.setattr(
        give_flow, "read_choice_cell",
        lambda win, pt, prefix="": seen.append(pt) or reads[pt])
    status, info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)", lambda n, lv: lv is not None
               and 11 <= lv <= 14),
              ("9-12属性的炼妖石(2雅誉)",
               lambda n, lv, lines=None: any("抗混乱" in t
                                             for t in lines or ()))])
    assert status == "given" and "修罗战靴" in info
    assert seen == [cells[0], cells[1]]       # 低优先命中不提前停
    assert clicks == [cells[1], (700, 470)]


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


def test_pick_choice_by_grid_all_locked_returns_locked(monkeypatch):
    """所有候选都加锁 → locked（面板仍在，不得当缺物去打造）。"""
    cells = [(563, 515), (614, 515)]
    reads = {cells[0]: ("修罗战靴", 12, ["修罗战靴", "【等级】十二级"]),
             cells[1]: ("寒玉手", 11, ["寒玉手", "【等级】十一级"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state,
                                   unlocked=(-1, -1))
    _freeze_give_clock(monkeypatch)
    status, info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)", lambda n, lv: lv is not None
               and 11 <= lv <= 14)])
    assert status == "locked" and "加了锁" in info
    assert state["open"] is True
    assert clicks == [cells[0], CONFIRM_PT, cells[1], CONFIRM_PT]


def test_pick_choice_by_grid_late_close_counts_as_given(monkeypatch):
    """确定后面板延迟关闭：换件前复核发现已关 → 按已给与处理，不再点击。"""
    cells = [(563, 515), (614, 515)]
    reads = {cells[0]: ("修罗战靴", 12, ["修罗战靴", "【等级】十二级"]),
             cells[1]: ("寒玉手", 11, ["寒玉手", "【等级】十一级"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    _freeze_give_clock(monkeypatch)
    monkeypatch.setattr(give_flow, "_attempt_choice_give",
                        lambda *a, **k: ("failed", "已点确定但面板未关闭"))
    monkeypatch.setattr(give_flow, "_choice_panel_still_open",
                        lambda win: False)
    status, info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)", lambda n, lv: lv is not None
               and 11 <= lv <= 14)])
    assert status == "given" and "关闭延迟" in info
    assert clicks == []          # 面板已关：不再点下一件（会点进世界）


def test_pick_choice_and_give_switches_on_locked(monkeypatch):
    """图标路径：首件点确定后面板不关（加锁）→ 换下一件提交。"""
    class _Win:
        def capture(self, force_activate=False):
            return object()

    icon1, icon2 = "item_a.png", "item_b.png"
    pt1, pt2 = (613, 516), (664, 516)
    state = {"open": True}
    selected = {"pt": None}
    clicks = []
    clock = {"t": 1000.0}
    monkeypatch.setattr(give_flow.time, "time", lambda: clock["t"])
    monkeypatch.setattr(
        give_flow.time, "sleep",
        lambda s: clock.__setitem__("t", clock["t"] + float(s)))
    monkeypatch.setattr(give_flow.game_map, "bgr_frame", lambda img: img)

    def _click(win, x, y):
        clicks.append((x, y))
        if (x, y) == CONFIRM_PT:
            if selected["pt"] == pt2:
                state["open"] = False
        else:
            selected["pt"] = (x, y)

    monkeypatch.setattr(give_flow, "human_click", _click)
    monkeypatch.setattr(give_flow, "give_choice_panel_open",
                        lambda img: state["open"])
    monkeypatch.setattr(give_flow.game_map, "match_frame_multi",
                        lambda bgr, icons, threshold, regions:
                        {icon1: pt1, icon2: pt2})

    def _match(bgr, icon, threshold=0.8, region=None, fallback=True):
        if region == give_flow.GIVE_CHOICE_CONFIRM_BAND:
            return CONFIRM_PT
        return (692, 337)        # 待给予框命中

    monkeypatch.setattr(give_flow.game_map, "match_frame_np", _match)
    ok, info = give_flow.pick_choice_and_give(
        _Win(), [(icon1, "千年魂石"), (icon2, "天书残卷")])
    assert ok and "天书残卷" in info
    assert clicks == [pt1, CONFIRM_PT, pt2, CONFIRM_PT]


def test_pick_choice_by_grid_empty_and_unmatched(monkeypatch):
    """全空格 → empty（不点）；有物品但候选全不命中 → 按用户规则提交。

    双选一面板列出的物品都是本次可交的（用户 2026-11-28/2026-12-09
    规则），识别不出目标时按格子顺序任选提交，不得空转（2026-12-09
    实机天书残卷提示名读成碎片卡死 2 分钟）。
    """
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
    assert status == "given" and "天魔爪" in info
    assert clicks == [cells[0], CONFIRM_PT]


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


def test_pick_choice_by_grid_unreadable_tooltip_submits_listed(monkeypatch):
    """格里有物品但提示框读不到 → 仍按用户规则提交（不得据此去打造）。

    面板列出的都是可交物品；读不出名称不改变可交性。旧逻辑返回
    read_failed 空转（2026-12-09 实机卡死教训），现按格子顺序任选。
    """
    cells = [(600, 320)]
    reads = {cells[0]: (None, None, [])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    status, _info = give_flow.pick_choice_by_grid(
        win, [("11~14级装备(30雅誉)",
               lambda n, lv: n is not None or lv is not None)])
    assert status == "given"
    assert clicks == [cells[0], CONFIRM_PT]


def test_pick_choice_by_grid_skips_impossible_catalog_cells(monkeypatch):
    """双选一面板：已登记且名称明确不是目标的格子不悬停（海蓝石）。"""
    cells = [(563, 515), (614, 515)]
    reads = {cells[1]: ("五叶属性卡", None,
                        ["五叶属性卡", "稀有五行属性卡！"])}
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, reads, state)
    seen = {}

    def _cover(*a, **k):
        seen.update(k)
        return [cells[0]]

    monkeypatch.setattr(give_flow, "_catalog_cover_points", _cover)
    status, info = give_flow.pick_choice_by_grid(
        win, [("超级变身卡(5雅誉)",
               lambda n, lv, lines=None: any("属性卡" in t
                                             for t in (lines or ())))],
        catalog_possible=lambda n: n == "五叶属性卡")
    assert status == "given" and "五叶属性卡" in info
    assert clicks == [cells[1], (700, 470)]   # 海蓝石格未被悬停/点选
    # 双选一面板图标略小，排除用本面板 0.80 阈值与物品格搜索带
    assert seen["region"] == give_flow.GIVE_CHOICE_GRID_BAND
    assert seen["threshold"] == give_flow.CHOICE_CATALOG_EXCLUDE_THRESHOLD


def test_pick_choice_by_grid_all_cells_excluded_is_no_match(monkeypatch):
    """占用格全部按已登记图标排除 → no_match（可交物品确定不存在）。"""
    cells = [(563, 515)]
    state = {"open": True}
    win, clicks = _patch_grid_pick(monkeypatch, cells, {}, state)
    monkeypatch.setattr(give_flow, "_catalog_cover_points",
                        lambda *a, **k: [cells[0]])
    status, info = give_flow.pick_choice_by_grid(
        win, [("超级变身卡(5雅誉)", lambda n, lv, lines=None: True)],
        catalog_possible=lambda n: False)
    assert status == "no_match" and clicks == []
