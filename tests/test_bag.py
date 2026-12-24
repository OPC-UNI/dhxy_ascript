# -*- coding: utf-8 -*-
"""bag 摄妖香寻路期续用入口单测（门控逻辑，不触真实游戏与背包）。

验证点（use_sheyaoxiang_if_due 是替代定时续用线程的寻路期入口）：
- 开关关闭 / 未到期 / 非队长 / 战斗中 → 跳过，不执行使用流程
- 到期且条件满足 → 执行使用，成功才记录时间戳，失败不记录（下轮
  寻路重试）
"""
import pytest

from src.core import app_utils
from src.device import bag


class _FakeWin:
    def __init__(self, hwnd=0x123):
        self.hwnd = hwnd


@pytest.fixture(autouse=True)
def _cleanup(monkeypatch):
    yield
    app_utils.set_current_task_mode("")
    app_utils.set_silent_mode(False)


def _mock_gates(monkeypatch, switch_on=True, due=True, skip_nonleader=False,
                in_battle=False):
    """打桩开关/到期/队长/战斗四个门，返回 use 调用记录。"""
    from src.device import battle as battle_mod
    from src.core import settings as core_settings
    monkeypatch.setattr(core_settings, "load_use_sheyaoxiang",
                        lambda: switch_on)
    monkeypatch.setattr(app_utils, "sheyaoxiang_due", lambda _w: due)
    monkeypatch.setattr(app_utils, "sheyaoxiang_skip_nonleader",
                        lambda *a, **k: skip_nonleader)
    monkeypatch.setattr(battle_mod, "watch_in_battle", lambda: in_battle)
    monkeypatch.setattr(battle_mod, "is_in_battle", lambda _w: in_battle)
    calls = []
    monkeypatch.setattr(bag, "use_sheyaoxiang",
                        lambda _w: calls.append(_w) or (True, "使用完成"))
    marks = []
    monkeypatch.setattr(app_utils, "sheyaoxiang_mark_used", marks.append)
    return calls, marks


# ---- 背包按钮搜索条带（2026-11-07 用户标定右下角托盘区） ----


# ---- 任务储物格通用入口（各任务模块共用，2026-11-10）----
class _TaskBoxWin:
    def capture(self, force_activate=False):
        from PIL import Image
        import numpy as np
        return Image.fromarray(np.zeros((831, 1378, 3), dtype=np.uint8))


def _patch_task_box(monkeypatch, state):
    monkeypatch.setattr(bag, "is_bag_open", lambda w: True)
    monkeypatch.setattr(bag, "find_bag_box", lambda w: (500, 300))
    monkeypatch.setattr(bag.time, "sleep", lambda s: None)

    def fake_match(frame, icon, region=None):
        if state.get("opened"):
            return ((0.99, (1, 1)) if icon == bag.BOX_TASK_SELECTED_ICON
                    else (0.1, (0, 0)))
        return ((0.1, (0, 0)) if icon == bag.BOX_TASK_SELECTED_ICON
                else (0.99, (800, 400)))

    monkeypatch.setattr(bag.game_map, "best_match_np", fake_match)


def test_open_task_box_already_open_no_click(monkeypatch):
    """选中态分数更高 → 任务储物格已打开，不点击。"""
    _patch_task_box(monkeypatch, {"opened": True})
    monkeypatch.setattr(bag, "human_click",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("已打开不应点击")))
    ok, info = bag.open_task_box(_TaskBoxWin(), prefix="名望")
    assert ok and "已在背包中打开" in info


# ---- 背包在场双锚点 / 遮挡时 Alt+E 关闭（2026-11-17 名望五庄封印实机）----


def test_bag_open_on_frame_closed_world(monkeypatch):
    """世界帧（面板关闭）两锚点都低分 → 判未打开（实测 0.542/0.651）。"""
    monkeypatch.setattr(bag.game_map, "match_frame_np",
                        lambda frame, icon, **k: None)
    monkeypatch.setattr(bag.game_map, "best_match_multi_np",
                        lambda frame, icons, region=None: {
                            bag.BOX_TASK_SELECTED_ICON: (0.542, (0, 0)),
                            bag.BOX_TASK_ICON: (0.651, (0, 0))})
    assert bag.bag_open_on_frame(object()) is False


def test_close_bag_closed_does_not_press_hotkey(monkeypatch):
    """面板确实不在场：不按 Alt+E（防把已关背包重新打开）。"""
    monkeypatch.setattr(bag, "_find_bag_box", lambda w: None)
    monkeypatch.setattr(bag, "is_bag_open", lambda w: False)
    monkeypatch.setattr(bag, "_press_bag_hotkey",
                        lambda w: (_ for _ in ()).throw(
                            AssertionError("已关闭不应按热键")))
    ok, info = bag.close_bag(_TaskBoxWin())
    assert ok and info == "背包未打开"


# ---- 切储物格前复检面板在前台（2026-11-26 实机误点地图教训）----

def test_find_item_with_slots_aborts_when_bag_covered(monkeypatch):
    """背包被地图/面板盖住：切格前复检中止，绝不向未知窗口盲点。

    2026-11-26 修罗手动寻路：空闲摄妖香线程切储物格的点击落到同时
    打开的地图上，人物寻路去了 (176,7) 而不是任务坐标 (200,35)。
    """
    monkeypatch.setattr(bag, "find_item_in_bag", lambda *a, **k: [])
    monkeypatch.setattr(bag, "_match_all_template", lambda *a, **k: [])
    base = type("R", (), {"x": 446, "y": 579})()
    monkeypatch.setattr(bag, "find_box_one_close", lambda w: base)
    monkeypatch.setattr(bag, "storage_slot_offsets", lambda w, b: bag.SLOT_OFFSETS)
    monkeypatch.setattr(bag, "is_slot_panel_open", lambda w: False)
    monkeypatch.setattr(bag.time, "sleep", lambda s: None)
    clicks = []
    monkeypatch.setattr(bag, "human_click", lambda *a, **k: clicks.append(a))
    item, desc = bag.find_item_with_slots(
        object(), "sheyaoxiang.png", "摄妖香", threshold=0.69)
    assert item is None
    assert "不在前台" in desc
    assert clicks == []  # 面板已不在前台，一次储物格点击都不能发


def test_find_item_with_slots_switches_in_give_panel(monkeypatch):
    """给与面板在场时固定顺序逐格扫描：每格只扫一次，不重复悬停复核。

    给与面板与背包共用储物格列，最多 5 格（壹～伍）——只点 4 格会让
    第 5 格里的物品永远找不到（2026-11-30 用户实机：伍格 +13 炼妖石）。
    2026-12-24 300环天书残卷预检：面板记住的当前格（貳格）被读三次
    （直接检测 + 0.5s 复检 + 切回该格重扫），8 件候选各悬停一遍白耗
    ~25s——改为从第 1 格起固定顺序点击扫描，每格只扫一次。
    """
    base = type("R", (), {"x": 446, "y": 579})()
    cur = {"slot": 2}
    clicks, checked = [], []
    cands = [object(), object()]

    def fake_click(w, x, y, **k):
        clicks.append((x, y))
        cur["slot"] = bag.SLOT_OFFSETS.index(y - base.y) + 1

    monkeypatch.setattr(bag, "find_item_in_bag",
                        lambda *a, **k: list(cands) if cur["slot"] == 2 else [])
    monkeypatch.setattr(bag, "_match_all_template", lambda *a, **k: [])
    monkeypatch.setattr(bag, "find_box_one_close", lambda w: base)
    monkeypatch.setattr(bag, "storage_slot_offsets", lambda w, b: bag.SLOT_OFFSETS)
    monkeypatch.setattr(bag, "slot_panel_on_frame", lambda frame: True)
    monkeypatch.setattr(bag, "park_cursor", lambda w: None)
    monkeypatch.setattr(bag, "log", lambda *a, **k: None)
    monkeypatch.setattr(bag.time, "sleep", lambda s: None)
    monkeypatch.setattr(bag, "human_click", fake_click)

    class _W:
        def capture(self, force_activate=False):
            import numpy as np
            from PIL import Image
            return Image.fromarray(np.zeros((831, 1378, 3), dtype=np.uint8))

    def accept(m):
        checked.append(cur["slot"])
        return False

    item, desc = bag.find_item_with_slots(_W(), "jiuzhuan.png", "九转还魂汤",
                                          accept=accept)
    assert item is None
    assert "切换 5 个储物格" in desc
    assert clicks == [(446, 579), (446, 614), (446, 649), (446, 684),
                      (446, 719)]
    assert checked == [2, 2]  # 貳格 2 件候选只复核一遍（不再读三次）


