# -*- coding: utf-8 -*-
"""任务栏（Alt+Q 任务面板）模块单测。

覆盖：
- 双标题条模板定位（位置/宽度动态，面板拖动后跟随）
- 分组展开/折叠图标双模板比分数
- OCR 行碎片合并、分组行/子任务行识别
- 任务目的段落截取
- 打开/关闭/展开/选中/读取全流程状态机（伪窗口 + 伪 OCR）
"""
import numpy as np
import cv2

from ascript.windows.system import R

from src.device import task_panel as tp


class _FakeClock:
    """伪时钟：sleep 推进时间，避免轮询循环真实等待。"""

    def __init__(self, t0=1000.0):
        self.t = t0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s

    @staticmethod
    def strftime(fmt):
        import time as _t
        return _t.strftime(fmt)


def _tpl_bgr(name):
    img = cv2.imdecode(np.fromfile(R.img(name), dtype=np.uint8),
                       cv2.IMREAD_COLOR)
    assert img is not None, f"模板缺失/解码失败: {name}"
    return img


def _noise_frame(h=831, w=1378, seed=20261123):
    return np.random.default_rng(seed).integers(
        0, 256, (h, w, 3), dtype=np.uint8)


def _paste(frame, name, x, y):
    tpl = _tpl_bgr(name)
    th, tw = tpl.shape[:2]
    frame[y:y + th, x:x + tw] = tpl
    return frame


# 实测坐标（2026-11-23，长相思窗口 1378x831）
LIST_POS = (435, 295)
DETAIL_POS = (659, 295)


def _panel_frame(list_pos=LIST_POS, detail_pos=DETAIL_POS):
    frame = _noise_frame()
    _paste(frame, tp.TASK_PANEL_LIST_ICON, *list_pos)
    _paste(frame, tp.TASK_PANEL_DETAIL_ICON, *detail_pos)
    return frame


# ---- 面板定位 ----


def test_locate_panel_follows_panel_move():
    """面板可拖动：两栏位置整体移动后区域跟随（宽度不变）。"""
    panel = tp.locate_panel(_panel_frame((383, 346), (607, 346)))
    assert panel is not None
    assert panel["list_header"] == (383, 346, 603, 367)
    assert panel["detail_header"] == (607, 346, 898, 367)
    assert panel["list_region"][2] - panel["list_region"][0] == 205
    assert panel["detail_region"][2] - panel["detail_region"][0] == 287


# ---- 分组展开状态（双模板比分数） ----

def _icon_state_frame(icon, cx, cy):
    frame = _noise_frame()
    if icon:
        _paste(frame, icon, cx - 4, cy - 4)  # 模板 9x9，中心对齐
    return frame


# ---- OCR 行合并与分组/子任务识别 ----

def _items(*rows):
    return [(txt, rect, 0.99) for txt, rect in rows]


EXPANDED_ITEMS = _items(
    ("任务列表", (445, 297, 516, 316)),
    ("追踪", (593, 296, 634, 316)),
    ("日遣灵遂愿[1]", (436, 314, 541, 337)),
    ("遣灵遂愿", (452, 335, 519, 358)),
    ("田常规玩法[3]", (437, 355, 541, 377)),
    ("日降魔任务[1]", (437, 374, 541, 396)),
    ("三藏逢魔", (451, 394, 520, 417)),
    # 实机只读探针 2026-11-24：选中行右缘标记 OCR 读作「[~]」
    ("[~]", (601, 396, 630, 415)),
    ("田门派试炼[1]", (437, 414, 541, 436)),
    ("田长安之围[2]", (437, 432, 541, 455)),
)
COLLAPSED_ITEMS = [it for it in EXPANDED_ITEMS if it[0] != "三藏逢魔"
                   and it[0] != "[~]"]


# ---- 任务目的截取 ----

DETAIL_ITEMS = _items(
    ("任务详情", (779, 297, 850, 316)),
    ("分享", (915, 295, 950, 316)),
    ("任务目的：", (661, 317, 732, 336)),
    ("三藏黑松林迷路，误入黄袍怪老巢，性", (673, 334, 931, 354)),
    ("命危急。义士速赶至万寿山，消灭天眼", (661, 351, 931, 370)),
    ("魔尊(万寿山，37，11)，为营救三藏而战", (662, 368, 931, 388)),
    ("任务轮次：8/10（剩余56分29秒）", (661, 402, 887, 423)),
    ("今日已完成60次。", (660, 418, 779, 439)),
)


# ---- 开关面板 / 全流程状态机 ----

def _fake_panel():
    return {"list_region": (0, 0, 100, 100),
            "detail_region": (200, 0, 300, 100),
            "list_header": (0, 0, 100, 10),
            "detail_header": (200, 0, 300, 10)}


def _fake_ocr_factory(panel, state):
    """伪 OCR：任务列表按调用次数返回折叠态→展开态；详情区返回样例。"""
    def fake_ocr(_img, region):
        if tuple(region) == tuple(panel["list_region"]):
            state["list_calls"] += 1
            if state["list_calls"] <= state["collapsed_until"]:
                return list(COLLAPSED_ITEMS), None
            return list(EXPANDED_ITEMS), None
        return list(DETAIL_ITEMS), None
    return fake_ocr


class _FakeImg:
    size = (1000, 1000)


def test_close_task_panel_requires_two_absent_frames(monkeypatch):
    """单帧空档（重绘瞬态）不算关闭：须连续两帧标题条都不在场。"""
    monkeypatch.setattr(tp, "time", _FakeClock())
    calls = {"locate": 0}

    def fake_locate(_b):
        calls["locate"] += 1
        # 1-2: 打开中；3: 点击后瞬态空档；4: 又渲染出面板；5-6: 真正关闭
        return _fake_panel() if calls["locate"] in (1, 2, 4) else None

    monkeypatch.setattr(tp, "_capture_valid_bgr",
                        lambda _w: (object(), object()))
    monkeypatch.setattr(tp, "locate_panel", fake_locate)
    monkeypatch.setattr(tp, "_match_close_button",
                        lambda _b: (0.99, (944, 259)))
    clicks = []
    monkeypatch.setattr(tp, "human_click",
                        lambda _w, x, y: clicks.append((x, y)))
    ok, _info = tp.close_task_panel(object())
    # 瞬态空档（第 3 帧）不算关闭：须等到第 5-6 帧连续缺席才返回成功
    assert ok and clicks == [(944, 259)] and calls["locate"] >= 6


def test_read_first_group_task_expands_and_skips_selected_child(monkeypatch):
    """已展开且第一个子任务已选中（右侧 [√]）→ 只点展开图标，不重复点子任务。"""
    monkeypatch.setattr(tp, "time", _FakeClock())
    panel = _fake_panel()
    monkeypatch.setattr(tp, "_capture_bgr", lambda _w: (object(), object()))
    monkeypatch.setattr(tp, "locate_panel", lambda _b: panel)
    # 首次读列表为折叠态，点击图标后变为展开态（实机样例带 [√] 选中标记）
    state = {"list_calls": 0, "collapsed_until": 1}
    from src.device import map as game_map
    monkeypatch.setattr(game_map, "ocr_region",
                        _fake_ocr_factory(panel, state))
    monkeypatch.setattr(tp, "group_expanded_state",
                        lambda _b, _r: ("collapsed", (446, 386), (0.80, 0.97)))
    clicks = []
    monkeypatch.setattr(tp, "human_click",
                        lambda _w, x, y: clicks.append((x, y)))
    result, info = tp.read_first_group_task(object())
    assert result is not None, info
    # 只点折叠图标；子任务行已选中（[√]）→ 跳过点击（用户 2026-11-24）
    assert clicks == [(446, 386)]
    assert result["task"] == "三藏逢魔"
    assert result["objective_text"].startswith("三藏黑松林迷路")
    assert "任务轮次" not in result["objective_text"]
    rec = result["recognition"]
    assert rec["kind"] == "kill"
    assert rec["map"] == "万寿山"
    assert rec["coords"] == [(37, 11)]
    assert rec["target"] == "天眼魔尊"

    # 分组子行只有当前环行「急人所急」、缺「历练征程」（2026-12-30 675
    # 实机环数刷新 41 连败）：child_keyword 指定时不能拿任意子行当已
    # 展开直接返回——按图标状态点击展开，等到目标子行才算就绪。
    GROUP_PV = _items(
        ("江湖历练任务[2]", (437, 419, 541, 441)),
        ("急人所急", (451, 438, 520, 460)),
    )
    GROUP_FULL = _items(
        ("江湖历练任务[2]", (437, 419, 541, 441)),
        ("历练征程", (451, 438, 520, 460)),
        ("急人所急", (451, 457, 520, 479)),
    )
    seq = {"n": 0}

    def fake_ocr_kw(_img, region):
        if tuple(region) == tuple(panel["list_region"]):
            seq["n"] += 1
            return list(GROUP_PV if seq["n"] == 1 else GROUP_FULL), None
        return list(DETAIL_ITEMS), None
    monkeypatch.setattr(game_map, "ocr_region", fake_ocr_kw)
    monkeypatch.setattr(tp, "group_expanded_state",
                        lambda _b, _r: ("collapsed", (446, 430),
                                        (0.80, 0.97)))
    clicks.clear()
    ok, ekw_info, grp = tp.ensure_group_expanded(
        object(), "江湖历练任务", child_keyword="历练征程")
    assert ok and grp is not None and clicks == [(446, 430)], ekw_info

    # 图标称已展开但缺目标子行：点图标收起刷新后重展开（有限次，不
    # 无限连点）；一直缺则失败并保留目标子行关键字原因。
    def fake_ocr_bad(_img, region):
        if tuple(region) == tuple(panel["list_region"]):
            return list(GROUP_PV), None
        return list(DETAIL_ITEMS), None
    monkeypatch.setattr(game_map, "ocr_region", fake_ocr_bad)
    monkeypatch.setattr(tp, "group_expanded_state",
                        lambda _b, _r: ("expanded", (446, 430),
                                        (0.97, 0.80)))
    clicks.clear()
    ok, bad_info, _grp = tp.ensure_group_expanded(
        object(), "江湖历练任务", child_keyword="历练征程")
    assert ok is False and len(clicks) == 3, bad_info
    assert "历练征程" in bad_info

    # 2026-12-31 实机：任务多时分组贴列表底边，展开后子行「历练征程」被
    # 截在可视区外读不到（日志「子行 无 / 当前环数 未知」）。下面用
    # 列表区底 611、分组行底 578（余量 33px ≤ 60）复现：
    panel_b = {"list_region": (436, 317, 641, 611),
               "detail_region": (660, 317, 947, 611),
               "list_header": (435, 295, 655, 316),
               "detail_header": (659, 295, 950, 316)}
    BOTTOM_PART = _items(
        ("江湖历练任务[2]", (437, 556, 572, 578)),
        ("急人所急", (451, 577, 520, 597)),
    )
    BOTTOM_FULL = _items(
        ("江湖历练任务[2]", (437, 507, 572, 529)),
        ("急人所急", (451, 528, 520, 550)),
        ("历练征程", (451, 549, 520, 570)),
    )
    monkeypatch.setattr(tp, "locate_panel", lambda _b: panel_b)
    monkeypatch.setattr(tp, "_capture_bgr", lambda _w: (object(), object()))

    # a) 已展开 + 分组贴底：向下滚动 1 次露出子行 → 直接成功，不点图标
    st = {"scrolled": False, "scrolls": 0}

    def fake_ocr_b(_img, region):
        if tuple(region) == tuple(panel_b["list_region"]):
            return list(BOTTOM_FULL if st["scrolled"] else BOTTOM_PART), None
        return list(DETAIL_ITEMS), None

    def fake_scroll_b(_w, lines, prefix=tp.TAG):
        st["scrolls"] += 1
        st["scrolled"] = True
        return True, f"列表滚动 {lines:+d} 行"

    monkeypatch.setattr(game_map, "ocr_region", fake_ocr_b)
    monkeypatch.setattr(tp, "group_expanded_state",
                        lambda _b, _r: ("expanded", (446, 569), (0.97, 0.80)))
    monkeypatch.setattr(tp, "scroll_list", fake_scroll_b)
    clicks.clear()
    ok, info, grp = tp.ensure_group_expanded(
        object(), "江湖历练任务", child_keyword="历练征程")
    assert ok and grp is not None and st["scrolls"] == 1 and clicks == [], info

    # b) 折叠态起始：点图标展开后子行仍贴底 → 轮询里滚动露出子行
    st2 = {"phase": 0, "scrolls": 0}
    BOTTOM_COLLAPSED = _items(("江湖历练任务[2]", (437, 556, 572, 578)))

    def state_b(_b, _r):
        return (("collapsed", (446, 569), (0.80, 0.97))
                if st2["phase"] == 0
                else ("expanded", (446, 569), (0.97, 0.80)))

    def fake_ocr_c(_img, region):
        if tuple(region) != tuple(panel_b["list_region"]):
            return list(DETAIL_ITEMS), None
        if st2["phase"] == 0:
            return list(BOTTOM_COLLAPSED), None
        return list(BOTTOM_FULL if st2["phase"] >= 2
                    else BOTTOM_PART), None

    def fake_click_c(_w, x, y):
        clicks.append((x, y))
        st2["phase"] = 1

    def fake_scroll_c(_w, lines, prefix=tp.TAG):
        st2["scrolls"] += 1
        st2["phase"] = 2
        return True, f"列表滚动 {lines:+d} 行"

    monkeypatch.setattr(game_map, "ocr_region", fake_ocr_c)
    monkeypatch.setattr(tp, "group_expanded_state", state_b)
    monkeypatch.setattr(tp, "human_click", fake_click_c)
    monkeypatch.setattr(tp, "scroll_list", fake_scroll_c)
    clicks.clear()
    ok, info, grp = tp.ensure_group_expanded(
        object(), "江湖历练任务", child_keyword="历练征程")
    assert ok and grp is not None and clicks == [(446, 569)], info
    assert st2["scrolls"] == 1

    # c) reveal_group_children（probe_chain 列表判定）：贴底展开但子行全
    #    读不到 → 滚动 1 次读到子行
    sr = {"scrolled": False, "scrolls": 0}
    BOTTOM_GROUP_ONLY = _items(
        ("江湖历练任务[2]", (437, 556, 572, 578)))

    def fake_ocr_r(_img, region):
        if tuple(region) == tuple(panel_b["list_region"]):
            return list(BOTTOM_FULL if sr["scrolled"]
                        else BOTTOM_GROUP_ONLY), None
        return list(DETAIL_ITEMS), None

    def fake_scroll_r(_w, lines, prefix=tp.TAG):
        sr["scrolls"] += 1
        sr["scrolled"] = True
        return True, f"列表滚动 {lines:+d} 行"

    monkeypatch.setattr(game_map, "ocr_region", fake_ocr_r)
    monkeypatch.setattr(tp, "group_expanded_state",
                        lambda _b, _r: ("expanded", (446, 569), (0.97, 0.80)))
    monkeypatch.setattr(tp, "scroll_list", fake_scroll_r)
    _rows_r, group_r, ch_r, rinfo = tp.reveal_group_children(
        object(), "江湖历练任务")
    assert sr["scrolls"] == 1 and group_r is not None
    assert [c["text"] for c in ch_r] == ["急人所急", "历练征程"]
    assert "向下滚动 1 次后读到子行" in rinfo

    # d) 第一屏没有目标分组（上方分组全展开把列表拉长）：ensure 先滚动
    #    列表找到分组行再展开（2026-12-31 实机：第一屏只到帮派玩法子项）
    FIRST_SCREEN = _items(
        ("常规玩法[7]", (437, 317, 541, 339)),
        ("五环任务", (451, 336, 520, 358)),
        ("雁塔除妖[1]", (437, 355, 541, 377)),
        ("雁塔除妖", (451, 374, 520, 396)),
        ("帮派玩法[5]", (437, 393, 541, 415)),
        ("日日勤耕", (451, 412, 520, 434)),
    )
    LOWER = _items(
        ("江湖历练任务[2]", (437, 419, 541, 441)),
        ("急人所急", (451, 438, 520, 460)),
        ("历练征程", (451, 457, 520, 479)),
    )
    sf = {"pos": "top", "scrolls": []}

    def fake_scroll_d(_w, lines, prefix=tp.TAG):
        sf["scrolls"].append(lines)
        if lines < 0:
            sf["pos"] = "lower"
        return True, f"列表滚动 {lines:+d} 行"

    def fake_ocr_d(_img, region):
        if tuple(region) == tuple(panel_b["list_region"]):
            return list(LOWER if sf["pos"] == "lower"
                        else FIRST_SCREEN), None
        return list(DETAIL_ITEMS), None

    monkeypatch.setattr(tp, "scroll_list", fake_scroll_d)
    monkeypatch.setattr(game_map, "ocr_region", fake_ocr_d)
    monkeypatch.setattr(tp, "group_expanded_state",
                        lambda _b, _r: ("expanded", (446, 430), (0.97, 0.80)))
    clicks.clear()
    ok, info, grp = tp.ensure_group_expanded(
        object(), "江湖历练任务", child_keyword="历练征程")
    assert ok and grp is not None and clicks == [], info
    assert sf["scrolls"] == [3, -3]  # 先上滚到顶（无变化）再向下找到


NO_MARKER_ITEMS = [it for it in EXPANDED_ITEMS if it[0] != "[~]"]


# ---- 修罗任务（用户 2026-11-26 实机截图）：常规玩法分组 + 按任务名选中 ----

# 任务列表实机形态：常规玩法[2] 下有「山河名望」（第一个）与「修罗任务」
# 两条子任务，必须先按任务名挑中修罗任务，不能取第一个子任务
XIULUO_LIST_ITEMS = _items(
    ("任务列表", (445, 297, 516, 316)),
    ("追踪", (593, 296, 634, 316)),
    ("天常规玩法[2]", (437, 355, 541, 377)),
    ("山河名望", (451, 374, 520, 397)),
    ("修罗任务", (451, 393, 520, 416)),
    ("田门派试炼[1]", (437, 414, 541, 436)),
)

# 任务详情实机形态：任务目的 → 任务状态 → … → 任务提示（玩法说明）
XIULUO_DETAIL_ITEMS = _items(
    ("任务详情", (779, 297, 850, 316)),
    ("分享", (915, 295, 950, 316)),
    ("任务目的：", (661, 317, 732, 336)),
    ("前往凤巢六层(84,55)处消灭修罗。", (661, 334, 931, 354)),
    ("任务状态：", (661, 402, 732, 423)),
    ("当前环数：10/10", (660, 418, 779, 439)),
    ("今日已完成次数：7", (660, 436, 800, 457)),
    ("当前拥有混沌之气：357", (660, 454, 840, 475)),
    ("任务提示：", (660, 472, 732, 493)),
    ("1.小鬼/天庭/鬼王/修罗每日共享任务", (660, 490, 931, 511)),
    ("次数，一共为90次；", (660, 508, 800, 529)),
)


def test_trim_hint_lines_drops_hint_section():
    """任务提示段（玩法说明）整段不返回；其上方的任务状态行保留。"""
    out = tp.trim_hint_lines(XIULUO_DETAIL_ITEMS)
    texts = [it[0] for it in out]
    assert "任务状态：" in texts and "当前拥有混沌之气：357" in texts
    assert "任务提示：" not in texts
    assert not any("每日共享" in t or "一共为90次" in t for t in texts)


# ---- 标签页切换 / 列表滚动 / 关键字扫描（300环 日常活动页） ----

TAB_ITEMS = [
    ("当前任务", (456, 273, 534, 295), 1.0),
    ("日常活动", (559, 270, 636, 291), 1.0),
    ("周常副本", (659, 273, 738, 294), 1.0),
    ("其他任务", (759, 271, 841, 296), 1.0),
]

DAILY_ROWS = _items(
    ("常规玩法[6]", (436, 317, 541, 339)),
    ("五环任务", (452, 334, 519, 355)),
    ("客栈任务", (452, 355, 519, 376)),
    ("雁塔除妖[1]", (436, 457, 541, 479)),
    ("江湖历练任务[1]", (436, 527, 572, 551)),
    ("历练征程", (452, 549, 519, 570)),
    ("街坊玩法[4]", (436, 587, 541, 609)),
)

NO_TARGET_ROWS = [it for it in DAILY_ROWS if "江湖历练" not in it[0]
                  and "历练征程" not in it[0]]


class _Img:
    size = (1378, 831)


def _fake_tab_ocr(panel, list_rows, tabs=TAB_ITEMS):
    def fake_ocr(_img, region):
        if tuple(region) == tuple(panel["list_region"]):
            return list(list_rows), None
        return list(tabs), None
    return fake_ocr


