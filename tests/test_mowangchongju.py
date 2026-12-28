"""mowangchongju（魔王重聚·传音石寻人）小游戏单元测试。

锁住：提示文案解析（地图提示/方向四档）、红点识别、行走到达/停滞、
引导动作分发（跨图/按方向/战斗）、交付阶段不触发、使用上限与状态复位。
截图/OCR/点击/道具使用全部桩替换（不依赖真机画面）。
"""
import time

import numpy as np
import pytest
from PIL import Image

from src.minigames import mowangchongju as mw

GUIDE_SIG = "山河名望 使用传音石找到魔王和魔王护卫的位置并在他附近使用传音石"
DELIVER_SIG = ("山河名望 已经通过了魔王护卫的考验请将传音石交给魔王三大王")


@pytest.fixture(autouse=True)
def _reset_state():
    mw.reset()


def _items():
    return [("使用传音石找到魔王和魔王护卫", [10, 250, 230, 270], 0.95)]


def test_parse_hint_direction_levels():
    """目标地图内 → 方向 + 距离级别逐级收敛（四档实机文案）。"""
    assert mw._parse_hint(
        "传音石微微颤抖，魔王应该在西北很远的地方。") == (
            "dir", ("西北", "far"))
    assert mw._parse_hint(
        "传音石朝着西北方向剧烈震动，应该不远了。") == (
            "dir", ("西北", "mid"))
    assert mw._parse_hint(
        "传音石振动得越发激烈，魔王应该就在东方不远处。") == (
            "dir", ("东", "near"))
    assert mw._parse_hint(
        "传音石几乎崩裂开来，魔王就在附近偏西北方向。") == (
            "dir", ("西北", "adjacent"))
    # 无方向词但「就在附近」：方向 None，继续用传音石触发战斗
    assert mw._parse_hint(
        "传音石几乎崩裂开来，魔王就在附近。") == (
            "dir", (None, "adjacent"))
    # 正邪可判（追踪符）：同格式提示文案解析一致（2026-12-28 实机）
    assert mw._parse_hint(
        "追踪符有所感应，偷袭者应该不在附近，而在万寿山地图。") == (
            "map", "万寿山")
    assert mw._parse_hint(
        "追踪符振动的越发激烈，偷袭者应该就在西北方向不远处。") == (
            "dir", ("西北", "near"))
    # 触发词互斥：追踪符文案不得触发传音石（旧「在他附近」是泛词教训）
    zx_sig = "山河名望 使用追踪符找到偷袭者的位置并在他附近使用追踪符"
    assert mw._trigger(zx_sig) is False
    assert mw._trigger(GUIDE_SIG) is True


def _patch_actions(monkeypatch, hint=(None, None)):
    """桩：提示、跨图/寻路动作、关地图、道具使用。"""
    st = {"uses": 0, "ok": True, "hint": hint, "go": [], "walk": [],
          "closed": 0, "hint_kw": []}

    def _use(win):
        st["uses"] += 1
        return st["ok"], "已使用传音石"

    def _close(win):
        st["closed"] += 1
        return True

    def _read_hint(win, keyword="传音"):
        st["hint_kw"].append(keyword)
        return st["hint"]

    # 帧桩：无帧（对话框门不命中）
    monkeypatch.setattr(mw, "_frame", lambda win, items, fn: (None, None))
    monkeypatch.setattr(mw, "_read_hint", _read_hint)
    monkeypatch.setattr(mw, "_close_map", _close)
    monkeypatch.setattr(mw, "_go_map",
                        lambda win, name, prefix, item_name="传音石":
                        st["go"].append(name) or True)
    monkeypatch.setattr(mw, "_walk_step",
                        lambda win, direction, level, prefix, **k:
                        st["walk"].append((direction, level)) or True)
    return st, _use


def test_dialog_present_defers_use(monkeypatch):
    """标准对话框在场 → 暂不使用传音石（交给 follow 引擎推进对话）。

    2026-11-15 实机：牛魔王交付传音石对话常驻时处理器每轮询都被调用，
    只做零操作等待；须有一行限频日志，否则「卡在对话」无从排查。
    """
    st, use = _patch_actions(monkeypatch)
    logs = []
    monkeypatch.setattr(mw, "_frame", lambda win, items, fn: (None, "bgr"))
    monkeypatch.setattr(mw, "dialog_frame_score",
                        lambda frame: mw.DIALOG_FRAME_THRESHOLD + 0.1)
    monkeypatch.setattr(mw, "log", lambda msg, level="INFO": logs.append(msg))
    assert mw.handle(object(), _items(), None, use_item=use) is False
    assert st["uses"] == 0 and st["hint_kw"] == []
    assert any("对话框在场" in line for line in logs)
    # profiles 分发（2026-12-28 泛化）：追踪符 profile 命中 → 用其道具/
    # 提示关键字/日志称呼，且不触发传音石分支
    st2, _use2 = _patch_actions(monkeypatch,
                                hint=("dir", ("西北", "far")))
    zx_calls = []

    def _use_zx(win):
        zx_calls.append("zx")
        return True, "已使用追踪符"

    prof = {"keywords": ("使用追踪符",), "use_item": _use_zx,
            "hint_keyword": "追踪", "item_name": "追踪符",
            "target_name": "偷袭者"}
    items = [("使用追踪符找到偷袭者的位置，并在他附近使用追踪符。",
              [20, 248, 220, 272], 0.99)]
    assert mw.handle(object(), items, None,
                     profiles=(mw.MOWANG_PROFILE, prof)) is True
    assert zx_calls == ["zx"] and st2["uses"] == 0
    assert st2["hint_kw"] == ["追踪"]
    assert st2["walk"] == [("西北", "far")]


def _patch_go_map(monkeypatch, detail_open):
    """桩：世界地图 → 标签 → 详情图整段走共享 open_mini_map_by_name，
    在场与否可控（跨图导航不再自写截图匹配）。"""
    st = {"walk": [], "closed": 0}
    monkeypatch.setattr(
        mw.game_map, "open_mini_map_by_name",
        lambda win, name, prefix="[地图] ":
        (detail_open,
         "本图小地图已打开" if detail_open
         else f"点击{name}后小地图未打开"))
    monkeypatch.setattr(mw, "_walk_click",
                        lambda win, x, y:
                        st["walk"].append((x, y)) or True)
    monkeypatch.setattr(mw, "_close_map",
                        lambda win: st.__setitem__("closed",
                                                   st["closed"] + 1))
    return st


class _FakeWin:
    """桩窗口：capture 返回占位帧（_find_dot 已被替换）。"""
    def capture(self, force_activate=True):
        return object()


def _patch_scale_step(monkeypatch, map_name, affine):
    """桩：小地图已开 + 红点固定 + 位置区读地图名 + 标定表比例可控。"""
    calls = {"click": [], "closed": 0}
    monkeypatch.setattr(mw.game_map, "is_world_map_open", lambda win: False)
    monkeypatch.setattr(mw.game_map, "is_mini_map_open", lambda win: True)
    monkeypatch.setattr(mw, "_find_dot", lambda img: (600, 400))
    monkeypatch.setattr(mw.game_map, "read_map_position",
                        lambda win, img=None: (map_name, 50, 20)
                        if map_name else None)
    monkeypatch.setattr(mw.map_nav, "affine_for",
                        lambda win, name: affine)
    monkeypatch.setattr(
        mw, "_walk_click",
        lambda win, x, y: calls["click"].append((x, y)) or True)
    monkeypatch.setattr(
        mw, "_close_map",
        lambda win: calls.__setitem__("closed", calls["closed"] + 1))
    return calls


def _patch_walk_step(monkeypatch, click_results):
    """桩：小地图已开 + 红点固定；_walk_click 按序返回结果并记录点击。"""
    st = {"clicks": [], "fly": 0, "close_fly": 0, "closed": 0,
          "fly_ok": True, "fly_info": "已起飞（降落按钮出现，降落分 0.95）"}
    seq = list(click_results)

    def _click(win, x, y):
        st["clicks"].append((x, y))
        return seq.pop(0) if seq else False

    monkeypatch.setattr(mw.game_map, "is_world_map_open", lambda win: False)
    monkeypatch.setattr(mw.game_map, "is_mini_map_open", lambda win: True)
    monkeypatch.setattr(mw, "_find_dot", lambda img: (600, 400))
    monkeypatch.setattr(mw.game_map, "read_map_position",
                        lambda win, img=None: None)  # 比例查询回退基准
    monkeypatch.setattr(mw, "_walk_click", _click)
    monkeypatch.setattr(
        mw, "_close_map",
        lambda win: st.__setitem__("closed", st["closed"] + 1))

    def _fly(win):
        st["fly"] += 1
        return st["fly_ok"], st["fly_info"]

    monkeypatch.setattr(mw.zuoqi, "ensure_flying", _fly)
    monkeypatch.setattr(
        mw.zuoqi, "close_feixingyuqi_panel",
        lambda win: st.__setitem__("close_fly", st["close_fly"] + 1)
        or (True, "飞行驭器面板已关闭"))
    return st


def test_walk_step_takeoff_retry_when_no_move(monkeypatch):
    """点击目标点后人物不动（空洞/不可走区域）→ 起飞后重新移动一次。

    2026-11-24 用户规则：地面寻路两次都没起步时先起飞（飞可越过地面
    障碍直达目标点），关飞行驭器面板后重走同一提示方向。
    """
    st = _patch_walk_step(monkeypatch, [False, False, True])
    assert mw._walk_step(_FakeWin(), "东", "mid", "[测] ") is True
    assert st["fly"] == 1 and st["close_fly"] == 1
    assert len(st["clicks"]) == 3          # 原点击 + 半步兜底 + 起飞后重走
    assert st["closed"] == 2               # 起飞前关地图 + 重走后关地图


class _FakeTime:
    """假时钟：sleep 不真睡、time 每次前进 0.1s（避免真等 6s 超时）。"""
    def __init__(self, start=1000.0):
        self.t = start

    def time(self):
        self.t += 0.1
        return self.t

    def sleep(self, _s):
        pass


