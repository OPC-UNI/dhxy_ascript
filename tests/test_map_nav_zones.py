# -*- coding: utf-8 -*-
"""map_nav 多分区特殊地图（波月洞 A/B）单元测试。

波月洞同一坐标平面上有 A/B 两个互不相连的区域，靠洞口传送连接；单一边界
会被两区之间的空洞骗过去（A* 在空洞里绕，永远进不了 B 区）。本文件覆盖
分区判定、传送 BFS、跨区步行驱动与传送检测。
"""
import json
import types
from pathlib import Path

from src.device import map_nav


class _Win:
    """测试用窗口桩（_special_model_anchor 只读 rect.width/height）。"""

    def __init__(self, w, h):
        self.rect = types.SimpleNamespace(width=w, height=h)


_ZONE_A = {"name": "A", "boundary": [[0, 0], [10, 0], [10, 10], [0, 10]],
           "trace": [[1, 5], [9, 5]]}
_ZONE_B = {"name": "B", "boundary": [[20, 0], [30, 0], [30, 10], [20, 10]],
           "trace": [[21, 5], [29, 5]]}


def _zone_route():
    return {
        "zones": [_ZONE_A, _ZONE_B],
        "links": [
            # A→B 的 B 落点锚点样品正常：不需要重标定
            {"from_zone": "A", "from": [9, 5], "to_zone": "B",
             "land": [21, 5]},
            # B→A 的 A 落点只有转场期样品（波月洞实况）：必须重标定
            {"from_zone": "B", "from": [21, 5], "to_zone": "A",
             "land": [9, 5], "land_recalibrate": True},
        ],
        "trace": [[1, 5], [9, 5], [21, 5], [29, 5]],
        "boundary": [[0, 0], [10, 0], [10, 10], [0, 10]],
    }


def test_walk_special_zones_cross_zone_via_trigger(monkeypatch):
    """A→B：先走到 A 区触发点，传送后在 B 区按 B 边界走到目标。"""
    route = _zone_route()
    calls = []
    monkeypatch.setattr(map_nav, "special_map_route", lambda name: route)
    monkeypatch.setattr(map_nav, "_special_read_pos",
                        lambda win: ("洞", 3, 8))
    monkeypatch.setattr(map_nav, "_LAST_SPECIAL_VIEW", {})

    def fake_walk(win, target, x, y, emit, **kw):
        calls.append((x, y, kw.get("zone"), kw.get("avoid"),
                      kw.get("tolerance"), kw.get("recalibrate")))
        state = kw.get("zone_state")
        # 只在走 A 区触发点时传送到 B；B 区最终步行不发生传送
        if state is not None and (x, y) == (9, 5):
            state["teleported"] = True
            state["pos"] = ("洞", 21, 5)
            state["zone"] = _ZONE_B
        return True, "已到达"

    monkeypatch.setattr(map_nav, "_walk_special_coordinate", fake_walk)
    emits = []
    ok, info = map_nav._walk_special_zones(
        object(), "洞", 27, 8, emits.append)
    assert ok and info == "已到达"
    assert len(calls) == 2
    assert calls[0][0:2] == (9, 5)
    assert calls[0][2]["name"] == "A"
    assert calls[0][4] == map_nav.SPECIAL_TRIGGER_TOLERANCE
    assert calls[0][5] is False       # 普通起点：锚点模型可用
    assert calls[1][0:2] == (27, 8)
    assert calls[1][2]["name"] == "B"
    # B 落点锚点样品正常：不强制重标定（避免探针把人物带偏绕路）
    assert calls[1][5] is False
    # B 区内步行必须避让 B 区的回程触发点
    assert (21, 5) in [tuple(p) for p in calls[1][3]]
    assert any("需传送 1 次" in m for m in emits)


def test_walk_special_zones_flagged_landing_forces_recalibrate(monkeypatch):
    """B→A：A 落点附近无稳态锚点样品（land_recalibrate）→ 重标定相机。"""
    route = _zone_route()
    calls = []
    monkeypatch.setattr(map_nav, "special_map_route", lambda name: route)
    monkeypatch.setattr(map_nav, "_special_read_pos",
                        lambda win: ("洞", 25, 8))
    monkeypatch.setattr(map_nav, "_LAST_SPECIAL_VIEW", {})

    def fake_walk(win, target, x, y, emit, **kw):
        calls.append((x, y, kw.get("zone"), kw.get("recalibrate")))
        state = kw.get("zone_state")
        if state is not None and (x, y) == (21, 5):
            state["teleported"] = True
            state["pos"] = ("洞", 9, 5)
            state["zone"] = _ZONE_A
        return True, "已到达"

    monkeypatch.setattr(map_nav, "_walk_special_coordinate", fake_walk)
    ok, info = map_nav._walk_special_zones(
        object(), "洞", 8, 8, lambda m: None)
    assert ok and info == "已到达"
    assert calls[0][0:2] == (21, 5)
    assert calls[0][3] is False       # 普通起点：锚点模型可用
    assert calls[1][0:2] == (8, 8)
    assert calls[1][2]["name"] == "A"
    # A 落点被标记：目标区步行必须重标定相机
    assert calls[1][3] is True


def test_walk_special_zones_no_link_returns_failure(monkeypatch):
    """目标在另一区但路网没有传送路线：明确失败，不按整图坐标乱走。"""
    route = {"zones": [_ZONE_A, _ZONE_B], "links": [],
             "trace": [[1, 5], [9, 5], [21, 5], [29, 5]]}
    monkeypatch.setattr(map_nav, "special_map_route", lambda name: route)
    monkeypatch.setattr(map_nav, "_special_read_pos",
                        lambda win: ("洞", 3, 5))
    emits = []
    ok, info = map_nav._walk_special_zones(
        object(), "洞", 27, 8, emits.append)
    assert not ok and "无传送路线" in info


def _recal_env(monkeypatch, model_raises=True, probe_raises=False,
               name_anchor=None):
    """传送后重标定测试环境：位置先停在起点、下一步直接到目标。"""
    map_nav._CANCEL.clear()
    seq = [("洞", 10, 10), ("洞", 10, 10), ("洞", 20, 10)]

    def read_pos(win):
        return seq.pop(0) if len(seq) > 1 else ("洞", 20, 10)

    class _W:
        def capture(self, force_activate=False):
            return object()

    monkeypatch.setattr(map_nav, "special_map_route", lambda name: None)
    monkeypatch.setattr(map_nav, "_special_read_pos", read_pos)
    monkeypatch.setattr(map_nav.game_map, "read_map_position",
                        lambda win, img=None: None)
    monkeypatch.setattr(map_nav, "_special_self_anchor",
                        lambda win, emit, box=None: name_anchor)
    if model_raises:
        def _no_model(*a, **k):
            raise AssertionError("recalibrate 不应调用描边锚点模型")
        monkeypatch.setattr(map_nav, "_special_model_anchor", _no_model)
    if probe_raises:
        def _no_probe(*a, **k):
            raise AssertionError("名字锚点成功时不应探针")
        monkeypatch.setattr(map_nav, "_special_probe", _no_probe)
    else:
        monkeypatch.setattr(map_nav, "_special_probe",
                            lambda *a, **k: (5.2, 19.8))
    monkeypatch.setattr(map_nav, "human_click",
                        lambda *a, **k: None)
    monkeypatch.setattr(map_nav, "is_in_battle_frame", lambda img: False)
    # 相机位移可测（0,0），避免走 mid-walk 的模型回退分支
    monkeypatch.setattr(map_nav, "_special_frame_shift",
                        lambda a, b: (0.0, 0.0, 0.99))
    monkeypatch.setattr(map_nav.time, "sleep", lambda s: None)
    return _W


