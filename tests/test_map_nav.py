# -*- coding: utf-8 -*-
"""map_nav（地图坐标导航）单元测试。

覆盖：层级图名称解析/下拉全表、HUD 地名匹配、搜索条锚点几何、
悬停浮层坐标解析、像素↔坐标线性变换求解（含单轴散布不足的方形格
补全与异常样本拒绝）、到达判定。

实机机制（2026-11-20）：地图窗口悬停读坐标 → 线性标定 → 悬停校验
后点击地图点寻路；比例/方向/残差门槛见 map_nav 模块常量注释。
"""
import base64
import json
import types
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from src.device import map_nav


class _Win:
    """测试用窗口桩（affine_for 只读 rect.width/height）。"""

    def __init__(self, w, h):
        self.rect = types.SimpleNamespace(width=w, height=h)


@pytest.fixture(autouse=True)
def _isolate_affine_caches(monkeypatch, tmp_path):
    """标定/层块模板缓存隔离：持久化文件指向 tmp 目录，不读写真实角色数据。"""
    monkeypatch.setattr(
        map_nav, "_persisted_affines_path",
        lambda: tmp_path / "map_nav_affines.json")
    monkeypatch.setattr(
        map_nav, "_persisted_layer_tiles_path",
        lambda: tmp_path / "map_nav_layer_tiles.json")
    monkeypatch.setattr(
        map_nav, "_layer_tile_table_path",
        lambda: tmp_path / "builtin_layer_tiles.json")
    map_nav.reset_affine_cache()
    map_nav.reset_layer_tile_cache()
    yield
    map_nav.reset_affine_cache()
    map_nav.reset_layer_tile_cache()


# ---------------- 层级图与下拉 ----------------


# ---------------- HUD 地名匹配与到达 ----------------


# ---------------- 搜索条锚点几何 ----------------


def _patch_no_template(monkeypatch):
    """让模板路径不命中（OCR 兜底分支测试用）。"""
    monkeypatch.setattr(map_nav.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(map_nav.game_map, "best_match_np",
                        lambda *a, **k: (0.0, (0, 0)))


# ---------------- 悬停浮层坐标解析 ----------------


# ---------------- 线性变换求解 ----------------

def _samples(ax, ay, sx, sy, points):
    """按模型生成样本：points=[(px,py), ...] → [(px,py,gx,gy), ...]。"""
    out = []
    for px, py in points:
        gx = round((px - ax) / sx)
        gy = round((py - ay) / sy)
        out.append((px, py, gx, gy))
    return out


# ---------------- 层块页定位 ----------------

# 2026-11-20 凤巢层块页真机 OCR 原始输出（「凤巢一层」被拆成「凤巢」+「层」，
# 「凤巢二层」整段被读成「凤巢」——直接子串匹配失败的现场）
FENGCHAO_OCR = [
    ("凤巢", (647, 235, 692, 256), 0.973),
    ("凤巢三层", (841, 235, 919, 255), 0.996),
    ("凤巢", (457, 236, 504, 254), 0.976),
    ("层", (510, 237, 530, 254), 1.000),
    ("方寸后", (309, 358, 372, 385), 1.000),
    ("凤巢四层", (456, 372, 532, 395), 0.996),
    ("凤巢五层", (648, 373, 723, 394), 0.974),
    ("凤巢六层", (842, 374, 919, 395), 0.926),
    ("方", (331, 383, 380, 412), 0.998),
    ("长", (345, 413, 372, 454), 0.967),
    ("长寿", (320, 465, 374, 490), 1.000),
    ("凤巢七层", (455, 512, 531, 533), 0.982),
    ("普陀山", (305, 561, 366, 585), 0.999),
]


def _patch_layer_ocr(monkeypatch, items):
    monkeypatch.setattr(map_nav.game_map, "ocr_regions",
                        lambda img, regions: (items, None))


# 2026-11-20 龙窟层块页真机 OCR：同排标签 y 中心 245/246 抖动 1px——
# 旧合并按 (cy,x) 排序会把「三层」排到「二层」前并负间距合砖（点砖缝）
LONGKU_OCR = [
    ("龙窟二层", (647, 234, 726, 258), 1.0),
    ("龙窟一层", (455, 235, 531, 256), 1.0),
    ("龙窟三层", (841, 235, 918, 256), 1.0),
    ("方寸后", (309, 358, 372, 385), 1.0),
    ("龙窟五层", (648, 374, 724, 395), 1.0),
    ("龙窟六层", (841, 374, 918, 395), 1.0),
    ("龙窟四层", (456, 375, 531, 395), 1.0),
    ("方", (333, 384, 377, 410), 1.0),
    ("长", (347, 416, 371, 453), 0.97),
    ("长寿", (321, 465, 374, 490), 1.0),
    ("龙窟七层", (454, 514, 531, 535), 1.0),
    ("普陀山", (305, 561, 366, 585), 1.0),
]


# ---------------- 层块页坐标缓存（2026-11-25） ----------------

def _layer_page_win(frame):
    class _W:
        rect = types.SimpleNamespace(width=1378, height=831)

        def capture(self, force_activate=False):
            return frame

    return _W()


def _layer_page_frame(seed):
    rng = np.random.default_rng(seed)
    return Image.fromarray(rng.integers(0, 255, (831, 1378, 3), dtype=np.uint8))


def test_layer_tile_cache_text_mismatch_falls_back_to_ocr(monkeypatch):
    """模板命中但小区域读回别的层名（防误配点错层块）→ 回退整页 OCR。"""
    frame = _layer_page_frame(7)
    win = _layer_page_win(frame)
    ocr = []
    texts = iter(["别的层名", "凤巢七层"])
    monkeypatch.setattr(map_nav, "_rect_text", lambda *a, **k: next(texts, ""))
    monkeypatch.setattr(map_nav, "locate_layer_tile",
                        lambda img, base, layer: ocr.append(1) or (200, 150))
    assert map_nav._wait_layer_tile(win, "凤巢", "凤巢七层", 1.0) == (200, 150)
    assert map_nav._wait_layer_tile(win, "凤巢", "凤巢七层", 1.0) == (200, 150)
    assert len(ocr) == 2  # 第二次文本确认失败 → OCR 兜底


def _tile_entry(frame, base, layer, center):
    """按生产同款裁剪/编码构造层块模板条目（灰度 PNG base64）。"""
    gray = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2GRAY)
    x0, y0, x1, y1 = map_nav._layer_tile_title_rect(center)
    tpl = gray[y0:y1, x0:x1]
    ok, buf = cv2.imencode(".png", tpl)
    assert ok
    return {"base": base, "pt": [center[0], center[1]],
            "w": int(tpl.shape[1]), "h": int(tpl.shape[0]),
            "png_b64": base64.b64encode(buf.tobytes()).decode("ascii")}


def _write_tile_file(path, layer, entry):
    path.write_text(json.dumps(
        {"version": 1, "layouts": {"1378x831": {layer: entry}}},
        ensure_ascii=False), encoding="utf-8")


# ---------------- 内置标定表与会话缓存 ----------------


# ---------------- 标定修正的角色持久化（2026-11-22 用户需求） ----------------


# ---------------- 大雁塔寻路面板：目的地链接 ----------------

def _link_frame():
    """合成帧：黄色链接行 + 两行绿色步骤（RGB）。"""
    img = np.zeros((120, 200, 3), dtype=np.uint8)
    img[10:30, 10:150] = (255, 255, 0)     # 黄色链接
    img[50:70, 10:150] = (0, 255, 0)       # 绿色行
    img[90:110, 10:190] = (0, 255, 0)      # 绿色行（更靠下）
    return img


def _stub_rect_text(monkeypatch, fn):
    """桩掉黄带文本校验（单测不跑 OCR 引擎）。fn(rect) -> 文本。"""
    monkeypatch.setattr(map_nav, "_rect_text",
                        lambda img, rect, *a, **k: fn(tuple(rect)))


# 真机 OCR（2026-11-20 21:11，人在 大雁塔二层 打开寻路面板，窄区域）：
# 从字段显示层名后「大雁塔二层」和「到」被识别成一行——只认行首「到」
# 会漏掉锚点，报「寻路面板未出现」。
XUNLU_TOP_OCR_LAYER2 = [
    ("从", (514, 351, 534, 368), 0.999),
    ("大雁塔二层到", (534, 349, 679, 371), 1.000),
    ("搜索", (804, 350, 851, 373), 0.999),
]


def test_xunlu_destination_link_guards(monkeypatch):
    """大雁塔寻路面板目的地链接两道门：①目的地行还没滚进可视区时，
    最靠下的黄带是别的层的链接（真机 灵兽村→大雁塔四层 点成「大雁塔
    三层」开错图）→ 文本校验后拒绝；②链接点错层（开出三层地图）必须
    失败并关图，不能带着错图点坐标。"""
    # ① 文本校验拒绝别的层的黄带链接
    img = np.zeros((140, 420, 3), dtype=np.uint8)
    img[30:44, 33:106] = (255, 255, 0)   # 「大雁塔二层」
    img[60:74, 33:106] = (255, 255, 0)   # 「大雁塔三层」（更靠下）
    lines = [("到大雁塔二层", 66, 37, (20, 28, 120, 48)),
             ("到大雁塔三层", 66, 67, (20, 58, 120, 78))]
    checked = []

    def fake_text(img_, rect, *a, **k):
        checked.append(tuple(rect))
        return "大雁塔三层" if rect[1] >= 55 else "大雁塔二层"

    monkeypatch.setattr(map_nav, "_rect_text", fake_text)
    assert map_nav.find_destination_link(img, lines, "大雁塔四层",
                                         region=(0, 0, 420, 140)) is None
    assert checked  # 确实做了文本校验，而不是直接点最靠下黄带

    # ② 开出错层地图 → 失败并关图
    dao, search, frm = (650, 350, 675, 370), (805, 350, 851, 373), \
                       (514, 351, 533, 368)
    clicks = []
    monkeypatch.setattr(map_nav.game_map, "open_world_map",
                        lambda win: (True, "ok"))
    monkeypatch.setattr(map_nav, "_close_xunlu_panel_if_open",
                        lambda win: False)
    monkeypatch.setattr(map_nav, "_find_xunlu_anchors",
                        lambda img, allow_ocr=True: (dao, search, frm))
    monkeypatch.setattr(map_nav, "_type_text", lambda win, text: (True, ""))
    monkeypatch.setattr(map_nav, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(map_nav.game_map, "ocr_regions",
                        lambda img, regions: (
                            [("寻路", (364, 615, 402, 639), 0.999)], None))
    monkeypatch.setattr(map_nav, "find_destination_link",
                        lambda img, lines, dest, region=None: (574, 512))
    monkeypatch.setattr(map_nav, "locate_search_bar",
                        lambda win, img=None, allow_ocr=True: {"x": 499,
                                                               "y": 217})
    monkeypatch.setattr(map_nav, "_read_map_window_title",
                        lambda img: "大雁塔三层")
    closed = []
    monkeypatch.setattr(map_nav.game_map, "close_maps",
                        lambda win, quiet=False: closed.append(True))
    monkeypatch.setattr(map_nav.time, "sleep", lambda s: None)

    class _Win:
        rect = type("R", (), {"width": 1378, "height": 831})()

        def capture(self, force_activate=False):
            return object()

    emits = []
    ok, info = map_nav._open_xunlu_destination(_Win(), "大雁塔四层",
                                               emits.append)
    assert not ok
    assert "大雁塔三层" in info and "大雁塔四层" in info
    assert closed            # 错图已关
    assert (574, 512) in clicks  # 链接点过（随后才校验标题）


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))


def test_aim_and_click_corrects_stale_affine_direction(monkeypatch):
    """标定过期时的偏差修正方向必须收敛（px -= ex*sx）。

    回归 2026-11-20 审查发现的符号反了：旧实现 px += ex*sx 会让偏差
    每轮翻倍，3 次用尽报「不收敛」。
    """
    true = {"sx": 1.5, "sy": -1.5, "ax": 300.0, "ay": 600.0}
    stale = {"sx": 1.5, "sy": -1.5, "ax": 310.0, "ay": 600.0}

    def fake_hover(win, px, py):
        gx = int(round((px - true["ax"]) / true["sx"]))
        gy = int(round((py - true["ay"]) / true["sy"]))
        return (gx, gy)

    monkeypatch.setattr(map_nav, "_hover_coord", fake_hover)
    clicks = []
    monkeypatch.setattr(map_nav, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    ok, pt, err = map_nav._aim_and_click(
        object(), stale, None, 100, 100, lambda m: None)
    assert ok, err
    assert clicks and clicks[0] == pt
    # 真实目标像素 = (300+1.5*100, 600-1.5*100) = (450, 450)
    assert abs(pt[0] - 450) <= 2 and abs(pt[1] - 450) <= 2


# ---------------- 到达等待：停滞补寻路 + 生产日志降噪 ----------------

def _arrival_win():
    class _AW:
        def capture(self, force_activate=False):
            return object()
    return _AW()


def test_wait_arrival_restart_hint_when_stalled(monkeypatch):
    """位置 5s 不变 → 返回补寻路提示（由上层重新开图再点一次）。"""
    map_nav._CANCEL.clear()
    monkeypatch.setattr(map_nav, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(map_nav.game_map, "read_map_position",
                        lambda win, img=None: ("灵兽村", 10, 10))
    monkeypatch.setattr(map_nav, "ARRIVE_RESTART_STALL", 0.0)
    monkeypatch.setattr(map_nav, "ARRIVE_STALL_TIMEOUT", 99.0)
    monkeypatch.setattr(map_nav, "ARRIVE_POLL_INTERVAL", 0.0)
    ok, info = map_nav._wait_arrival(
        _arrival_win(), "大雁塔四层", "大雁塔四层", 108, 37,
        lambda m: None, allow_restart=True)
    assert not ok and info == map_nav.ARRIVE_RESTART_TEXT


def test_wait_arrival_pauses_while_off_leader_tab(monkeypatch):
    """组号画面不在队长 Tab：到达等待暂停并尝试切回，不读队员屏位置
    判到达（2026-12-31 修罗实机：血蓝 pass 切回失败后任务线程在队员屏
    继续了整段手动寻路）；切回后照常判定到达。"""
    map_nav._CANCEL.clear()
    events = []
    monkeypatch.setattr(map_nav, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(map_nav, "watch_in_battle", lambda: False)
    monkeypatch.setattr(map_nav, "ARRIVE_POLL_INTERVAL", 0.0)
    monkeypatch.setattr(map_nav.tab_group, "active", lambda: True)
    guard = iter([False, True])
    monkeypatch.setattr(map_nav.tab_group, "ensure_leader_tab",
                        lambda win: events.append("guard") or next(guard, True))
    monkeypatch.setattr(map_nav.game_map, "read_map_position",
                        lambda win, img=None: events.append("pos")
                        or ("灵兽村", 10, 10))

    class _AW:
        def capture(self, force_activate=False):
            events.append("capture")
            return object()

    ok, _info = map_nav._wait_arrival(
        _AW(), "灵兽村", None, 10, 10, lambda m: None)
    assert ok
    assert events == ["guard", "guard", "capture", "pos"]  # 切回前不截帧不读位置
    # 一直切不回：持续暂停重试（不截帧/不读位置判到达，不会在队员屏上
    # 判到达后继续打怪/寻路流程）
    events.clear()
    left = iter([False, False, False, True])
    monkeypatch.setattr(map_nav.tab_group, "ensure_leader_tab",
                        lambda win: events.append("guard") or next(left, True))
    ok2, _info2 = map_nav._wait_arrival(
        _AW(), "灵兽村", None, 10, 10, lambda m: None)
    assert ok2
    assert events == ["guard"] * 4 + ["capture", "pos"]
    # 进层等待（层间步行）同样门控：不在队长 Tab 不截帧、不读队员屏位置
    # 判进层（2027-01-02 实机：进层等待无门控，任务线程在队员窗口开了小
    # 地图并点击了地图坐标点）
    events.clear()
    seq = iter([False, True])
    monkeypatch.setattr(map_nav.tab_group, "ensure_leader_tab",
                        lambda win: events.append("guard") or next(seq, True))
    monkeypatch.setattr(map_nav.game_map, "read_map_position",
                        lambda win, img=None: events.append("pos")
                        or ("凤巢五层", 30, 23))
    assert map_nav._wait_map_name(_AW(), "凤巢五层", 5.0, lambda m: None)
    assert events == ["guard", "guard", "capture", "pos"]
    # 瞄准后点击地图坐标点前复核队长 Tab（不点击队员屏地图点）
    calls = []
    monkeypatch.setattr(map_nav, "_ensure_leader_tab_for_nav",
                        lambda win, emit=None: calls.append("guard"))
    monkeypatch.setattr(map_nav, "_hover_coord",
                        lambda win, px, py: (100, 100))
    monkeypatch.setattr(map_nav, "human_click",
                        lambda win, x, y: calls.append(("click", x, y)))
    aff = {"ax": 0, "ay": 0, "sx": 1, "sy": 1}
    ok3, pt, err = map_nav._aim_and_click(
        object(), aff, None, 100, 100, lambda m: None)
    assert ok3, err
    assert calls == ["guard", ("click", 100, 100)]


# ---------------- 特殊地图（莲花洞等，世界地图无标签） ----------------


def test_navigate_special_enters_via_parent_entry(monkeypatch):
    """未进入时经父地图入口坐标导航；进场（HUD 改名）即成功。"""
    pos_seq = [("宝象国", 110, 102), ("莲花洞", 83, 10)]
    monkeypatch.setattr(map_nav, "_read_pos",
                        lambda win: pos_seq.pop(0) if pos_seq else
                        ("莲花洞", 83, 10))
    calls = []

    def fake_impl(win, target, x, y, emit, verbose=False,
                  allow_restart=False, on_walk_start=None, enter_name=None):
        calls.append((target, x, y, enter_name))
        return True, "已进入莲花洞 (83,10)"

    monkeypatch.setattr(map_nav, "_navigate_impl", fake_impl)
    monkeypatch.setattr(map_nav, "_enter_special_by_npc",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("不应走 NPC 兜底")))
    monkeypatch.setattr(map_nav, "_walk_special_coordinate",
                        lambda *a, **k: (True, "已到达莲花洞 (74,20)"))
    emits = []
    ok, info = map_nav.navigate_to_map_coordinate(
        object(), "莲花洞", 75, 21, log_fn=emits.append)
    assert ok and "已到达莲花洞" in info
    assert calls == [("平顶山", 102, 42, "莲花洞")]
    assert any("经平顶山入口" in m for m in emits)

    # 嵌套特殊父地图（阎王书房 ← 阎王殿 ← 地府）：递归进父特殊地图、
    # 在阎王殿内走到 (8,34) 踩点传送进书房，再在书房内走到目标
    state = {"pos": ("地府", 20, 40)}
    nested_calls = []
    monkeypatch.setattr(map_nav, "_read_pos", lambda win: state["pos"])
    monkeypatch.setattr(map_nav, "_wait_special_enter",
                        lambda *a, **k: False)
    monkeypatch.setattr(map_nav, "_special_trigger_nudge",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("已传送不应补点")))

    def fake_nested_impl(win, target, x, y, emit, **kw):
        nested_calls.append((target, x, y))
        assert (target, x, y) == ("地府", 24, 65)
        state["pos"] = ("阎王殿", 51, 19)      # 地府入口踩点进入阎王殿
        return True, "已进入阎王殿"

    def fake_nested_walk(win, target, x, y, emit, **kw):
        nested_calls.append((target, x, y))
        if target == "阎王殿":
            assert (x, y) == (8, 34)
            state["pos"] = ("阎王书房", 28, 4)  # 阎王殿入口踩点进书房
            return False, "洞内步行时场景变化：阎王书房"
        assert (target, x, y) == ("阎王书房", 30, 10)
        return True, "已到达阎王书房 (30,10)"

    monkeypatch.setattr(map_nav, "_navigate_impl", fake_nested_impl)
    monkeypatch.setattr(map_nav, "_walk_special_zones", fake_nested_walk)
    entry2 = map_nav.special_map_entry("阎王书房")
    assert entry2["parent"] == "阎王殿" and entry2["entry"] == (8, 34)
    assert entry2["portal"] == (29, 4)
    ok, info = map_nav._navigate_special_map(
        object(), "阎王书房", 30, 10, entry2, lambda m: None)
    assert ok and "已到达阎王书房" in info
    assert nested_calls == [("地府", 24, 65), ("阎王殿", 8, 34),
                            ("阎王书房", 30, 10)]


def test_special_dialog_entry_orders_plaque_and_switches(monkeypatch):
    """门派使者入口（老君丹房）：多块牌匾先点 y 第二大的；头像不匹配
    点关闭选项换 y 最大的；头像匹配太上老君选「天宫」→ 传送进图；
    找不到牌匾明确失败。_navigate_special_map 到达父地图入口后走该入口。"""
    map_nav._CANCEL.clear()
    monkeypatch.setattr(map_nav.game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(
        map_nav.game_map, "match_frame_all",
        lambda bgr, icon, threshold=0.8, **kw: [
            (0.99, 100, 300), (0.99, 200, 500), (0.99, 300, 400)])
    # 牌匾候选顺序：y 从大到小 [500,400,300] → 先点第二大的 400
    assert map_nav._special_dialog_template_order(
        object(), "laojun_menpai.png", 0.8) == [
            (300, 400), (200, 500), (100, 300)]

    entry = map_nav.special_map_entry("老君丹房")
    assert entry["dialog_entry"]["portrait"] == "laojun_avatar.png"
    state = {"dialog": False, "plaque_clicks": [], "options": [],
             "avatar": 0.55}
    events = []

    # 到达长安 385,9 后先降落再找门派牌匾（飞行中看不到模板，2026-12-20）
    monkeypatch.setattr(
        map_nav.zuoqi, "ensure_landed",
        lambda win: (events.append("land"),
                     (True, "已降落（飞行按钮出现）"))[1])
    monkeypatch.setattr(
        map_nav.zuoqi, "close_feixingyuqi_panel",
        lambda win: (events.append("close"),
                     (True, "飞行驭器面板已关闭"))[1])

    class _W:
        def capture(self, force_activate=False):
            return object()

    def fake_click(win, x, y, **kw):
        state["plaque_clicks"].append((x, y))
        events.append(("click", x, y))
        state["dialog"] = True
        state["avatar"] = 0.55 if len(state["plaque_clicks"]) == 1 else 1.0

    from src.device import dialog_common

    def fake_option(win, text, timeout=10.0, abort_text=None, prefix=""):
        state["options"].append(text)
        state["dialog"] = False
        return True, "ok"

    monkeypatch.setattr(map_nav, "human_click", fake_click)
    monkeypatch.setattr(map_nav, "_special_dialog_open",
                        lambda img: state["dialog"])
    monkeypatch.setattr(map_nav.game_map, "best_match_np",
                        lambda bgr, icon: (state["avatar"], (0, 0)))
    monkeypatch.setattr(dialog_common, "click_dialog_green_option",
                        fake_option)
    monkeypatch.setattr(map_nav, "_wait_special_enter",
                        lambda win, target, timeout, emit: True)
    monkeypatch.setattr(map_nav.time, "sleep", lambda s: None)
    ok, info = map_nav._enter_special_by_dialog(
        _W(), "老君丹房", entry, lambda m: None)
    assert ok and "老君丹房" in info
    assert events[:2] == ["land", "close"]   # 先降落+关面板，再找牌匾
    assert state["plaque_clicks"] == [(300, 400), (200, 500)]
    assert events[2:] == [("click", 300, 400), ("click", 200, 500)]
    assert state["options"] == ["我还是去找别的使者吧", "天宫"]

    # 放宽阈值重扫（2026-12-30 实机 462352610 连续 8 次「已尝试全部 1 块
    # 门派牌匾」）：高阈值只匹配到 1 块其他使者牌匾（头像不对），全试错
    # 后 0.6 档补出太上老君牌匾 → 头像匹配成功
    state.update(dialog=False, plaque_clicks=[], options=[])
    relaxed_th = []

    def fake_match_relaxed(bgr, icon, threshold=0.8, **kw):
        relaxed_th.append(threshold)
        if threshold >= 0.8:
            return [(0.99, 460, 324)]
        return [(0.99, 460, 324), (0.95, 720, 497)]

    monkeypatch.setattr(map_nav.game_map, "match_frame_all",
                        fake_match_relaxed)
    ok, info = map_nav._enter_special_by_dialog(
        _W(), "老君丹房", entry, lambda m: None)
    assert ok and state["plaque_clicks"] == [(460, 324), (720, 497)]
    assert relaxed_th[:3] == [0.8, 0.8, 0.6]
    assert state["options"] == ["我还是去找别的使者吧", "天宫"]

    # 找不到牌匾 → 多帧重查 + 放宽重扫后换位重走入口，仍失败 → 明确失败
    monkeypatch.setattr(map_nav, "SPECIAL_DIALOG_BOARD_POLL", 0.0)
    state.update(dialog=False, plaque_clicks=[], options=[])
    monkeypatch.setattr(map_nav.game_map, "match_frame_all",
                        lambda *a, **k: [])
    repos_calls = []
    monkeypatch.setattr(
        map_nav, "_navigate_impl",
        lambda win, target, x, y, emit, **kw:
        (repos_calls.append((target, x, y)), (False, "无位移"))[1])
    ok, info = map_nav._enter_special_by_dialog(
        _W(), "老君丹房", entry, lambda m: None)
    assert not ok and "门派" in info
    assert repos_calls[0] == ("长安城", 385, 31)   # 换位偏移点（入口+22格）

    # 残留任务栏（Alt+Q）盖住门派牌匾：先关任务栏再重找牌匾（2027-01-01
    # 实机 300环：环数刷新后任务栏未关 → 牌匾模板全落空 → 灵力打造失败
    # 被误判无法提交物品结束任务）；关掉后同帧重找命中即正常进入
    from src.device import task_panel
    state.update(dialog=False, plaque_clicks=[], options=[], avatar=1.0)
    monkeypatch.setattr(
        map_nav, "human_click",
        lambda win, x, y, **kw: (state["plaque_clicks"].append((x, y)),
                                 state.__setitem__("dialog", True)))
    blocking = {"panel": True, "closed": []}
    monkeypatch.setattr(
        task_panel, "locate_panel",
        lambda bgr: object() if blocking["panel"] else None)

    def fake_close_residual(win, prefix=task_panel.TAG):
        blocking["closed"].append(prefix)
        blocking["panel"] = False
        return True

    monkeypatch.setattr(task_panel, "close_residual_panel",
                        fake_close_residual)
    monkeypatch.setattr(
        map_nav.game_map, "match_frame_all",
        lambda bgr, icon, threshold=0.8, **kw:
        [] if blocking["panel"] else [(0.99, 720, 497)])
    emits = []
    ok, info = map_nav._enter_special_by_dialog(
        _W(), "老君丹房", entry, emits.append)
    assert ok and blocking["closed"] == ["地图导航"]
    assert any("任务栏挡住门派牌匾" in m for m in emits)
    assert state["plaque_clicks"] == [(720, 497)]
    assert state["options"] == ["天宫"]

    # _navigate_special_map：到父地图入口（长安城 385,9）后走门派对话入口
    pos_seq = [("宝象国", 100, 100), ("长安", 385, 9)]
    calls = []
    monkeypatch.setattr(map_nav, "_read_pos",
                        lambda win: pos_seq.pop(0) if pos_seq else
                        ("长安", 385, 9))
    monkeypatch.setattr(
        map_nav, "_navigate_impl",
        lambda win, target, x, y, emit, **kw: (
            calls.append((target, x, y, kw.get("enter_name"))),
            (True, "到达 长安 (385,9)"))[1])
    monkeypatch.setattr(map_nav, "_enter_special_by_dialog",
                        lambda *a, **k: (True, "已通过门派使者入口进入老君丹房"))
    monkeypatch.setattr(map_nav, "_walk_special_zones",
                        lambda *a, **k: (True, "已到达老君丹房 (50,30)"))
    ok, info = map_nav._navigate_special_map(
        object(), "老君丹房", 50, 30, entry, lambda m: None)
    assert ok and calls == [("长安城", 385, 9, "老君丹房")]


# ---------------- 洞内按坐标步行（无小地图/不用角色名） ----------------


def test_walk_special_coordinate_converges_and_probe_failure(monkeypatch):
    """右键小步 + 每步用到达坐标重解 B：无角色名锚点也能收敛到 ±3 格；
    探针全部无位移 → 明确失败（不空转/不无限连点）。"""
    map_nav._CANCEL.clear()
    true_b = (12.0, 40.0)   # world = M * screen + B
    state = {"pos": ("莲花洞", 30, 30), "clicks": []}

    def fake_click(win, px, py, button="primary"):
        assert button == "secondary"       # 用户 2026-11-23：洞内小步用右键
        state["clicks"].append((px, py))
        wx = map_nav.SPECIAL_WALK_SX * px + true_b[0]
        wy = map_nav.SPECIAL_WALK_SY * py + true_b[1]
        state["pos"] = ("莲花洞", int(round(wx)), int(round(wy)))

    class _W:
        def capture(self, force_activate=False):
            return object()

    monkeypatch.setattr(map_nav, "human_click", fake_click)
    # 主循环先尝试用同一帧读位置（桩帧不是图像 → 返回 None 走重试函数）
    monkeypatch.setattr(map_nav.game_map, "read_map_position",
                        lambda win, img=None: None)
    monkeypatch.setattr(map_nav, "_special_read_pos",
                        lambda win: state["pos"])
    monkeypatch.setattr(map_nav, "_special_wait_step",
                        lambda win, before, emit:
                        (state["pos"], state["pos"] != before))
    # 相机位移跟踪：假世界固定 B（无相机滚动）
    monkeypatch.setattr(map_nav, "_special_probe",
                        lambda win, target, emit, deadline: true_b)
    monkeypatch.setattr(map_nav, "_special_self_anchor",
                        lambda win, emit, box=None: None)
    monkeypatch.setattr(map_nav, "_special_frame_shift",
                        lambda img0, img1: None)
    monkeypatch.setattr(map_nav, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(map_nav.time, "sleep", lambda s: None)
    emits = []
    ok, info = map_nav._walk_special_coordinate(
        _W(), "莲花洞", 75, 21, emits.append, use_route=False)
    assert ok and "误差" in info
    assert abs(state["pos"][1] - 75) <= map_nav.SPECIAL_WALK_TOLERANCE
    assert abs(state["pos"][2] - 21) <= map_nav.SPECIAL_WALK_TOLERANCE
    assert state["clicks"]
    assert any("洞内步行到达" in m for m in emits)

    # 探针无位移 → 明确失败（不空转/不无限连点）
    map_nav._CANCEL.clear()
    map_nav._LAST_SPECIAL_VIEW.clear()
    state["pos"] = ("莲花洞", 30, 30)
    monkeypatch.setattr(map_nav, "_special_probe",
                        lambda win, target, emit, deadline: None)
    ok, info = map_nav._walk_special_coordinate(
        _W(), "莲花洞", 75, 21, lambda m: None, use_route=False)
    assert not ok and "探针" in info
    # 起点离目标近（±8 格终点预判圈内）但尚未点击：不是点击映射偏差，
    # 不得把剩余距离当偏置修正（2026-12-24 (31,11)→(23,9) 被修正到出口
    # 白传送出客栈的教训）——首击应仍指向目标点本身
    map_nav._CANCEL.clear()
    map_nav._LAST_SPECIAL_VIEW.clear()
    state["pos"] = ("莲花洞", 30, 30)
    state["clicks"] = []
    monkeypatch.setattr(map_nav, "_special_probe",
                        lambda win, target, emit, deadline: true_b)
    ok, info = map_nav._walk_special_coordinate(
        _W(), "莲花洞", 23, 28, lambda m: None, use_route=False,
        tolerance=1)
    assert ok
    assert state["clicks"] == [(229, 245)]
    # 描边外目标：落到边界最近可走点（避免点进空洞）
    route = {"boundary": [[0, 0], [10, 0], [10, 10], [0, 10]]}
    assert map_nav._special_route_waypoints(
        route, ("莲花洞", 2, 2), 15, 5) == [(10, 5)]
    wps = map_nav._special_route_waypoints(
        route, ("莲花洞", 2, 2), 15, 15)
    assert wps == [(10, 10)]


def test_special_live_anchor_sparse_prefers_name_ocr(monkeypatch):
    """锚点模型样品稀疏处不可信（老君丹房环带中部偏差 130px+）→ 名字标签
    OCR 优先（先模型预测附近小框）；密集处直接用模型免 OCR；OCR 读不到
    （人多/遮挡）退模型。"""
    route = {"trace": [[0, 0], [10, 0]],
             "self_anchor": {"window": [1378, 831],
                             "samples": [[0, 0, 700, 500],
                                         [10, 0, 700, 500]]}}
    monkeypatch.setattr(map_nav, "special_map_route", lambda name: route)

    class _W:
        rect = types.SimpleNamespace(width=1378, height=831)

    calls = []
    monkeypatch.setattr(
        map_nav, "_special_self_anchor",
        lambda win, emit, box=None: calls.append(box) or (720.0, 480.0))
    # 近样品 (1,1)：模型足够准，直接用模型，不触发 OCR
    a, src = map_nav._special_live_anchor(_W(), "M", ("M", 1, 1),
                                          lambda m: None)
    assert src == "model" and not calls
    assert abs(a[0] - 700.0) < 1e-6 and abs(a[1] - 500.0) < 1e-6
    # 稀疏 (10,10)：距最近样品 10 格 > 信任半径 → 小框 OCR 真值优先
    a, src = map_nav._special_live_anchor(_W(), "M", ("M", 10, 10),
                                          lambda m: None)
    assert src == "name" and a == (720.0, 480.0) and calls[0] is not None
    # OCR 读不到 → 退模型（覆盖半径内）
    monkeypatch.setattr(map_nav, "_special_self_anchor",
                        lambda win, emit, box=None: None)
    a, src = map_nav._special_live_anchor(_W(), "M", ("M", 10, 10),
                                          lambda m: None)
    assert src == "model" and a is not None

    # 行走中段同帧名字标签复标定：B = W - M*A（长距离行走防相位相关漂移）
    class _WT:
        title = "… - 「可乐可口」（ID：1）"

    class _WT2:
        title = "… - 山水云烟 - 飘过小虎鱼（ID：457251272）"

    img = types.SimpleNamespace(size=(1378, 831))
    names = []
    monkeypatch.setattr(
        map_nav, "_name_label_anchor",
        lambda im, name, box=None: names.append(name) or (0.99, 685, 464))
    b0 = (33 - map_nav.SPECIAL_WALK_SX * 680,
          32 - map_nav.SPECIAL_WALK_SY * 465)
    b1 = map_nav._special_reanchor_on_frame(img, _WT(), ("M", 33, 32), b0)
    assert b1 is not None
    assert abs(b1[0] - (33 - map_nav.SPECIAL_WALK_SX * 685)) < 1e-6
    assert abs(b1[1] - (32 - map_nav.SPECIAL_WALK_SY * 464)) < 1e-6
    # 角色名不带「」（如「飘过小虎鱼」）同样要能解析出名字做复标定
    b2 = map_nav._special_reanchor_on_frame(img, _WT2(), ("M", 33, 32), b0)
    assert b2 is not None and names[-1] == "飘过小虎鱼"


# ---------------- 特殊地图探图路网 ----------------

_ROUTE = {
    "center": [57, 26],
    "arms": {
        "1,-1": [[57, 26], [65, 18], [74, 9]],
        "-1,1": [[57, 26], [50, 33], [41, 41], [32, 49], [23, 57]],
        "-1,-1": [[57, 26], [49, 18], [40, 9]],
        "1,1": [[57, 26], [63, 31], [72, 39], [81, 47], [85, 55]],
    },
}


# ---------------- 当前地图内坐标导航（庭院等无世界标签场景） ----------------


