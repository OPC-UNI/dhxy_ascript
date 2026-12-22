"""workflows.claim_flow：领取共享流程测试（批次 1 + 批次 2）。"""
import numpy as np
import pytest

from src.workflows import claim_flow


class _Clock:
    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


class _Win:
    def capture(self, force_activate=False):
        return np.zeros((60, 60, 3), np.uint8)


def test_merged_row_option_not_cacheable_end_to_end(monkeypatch):
    """OCR 把上下两个选项合并成高框：中心按比例估算，不可写缓存。

    2026-11-22 实机：修罗领取对话框「闲来无事，要我帮忙吗」与
    「我想取消任务」相邻行被合并后，补点把取消行的点写进领取缓存，
    此后每轮领取都点成取消。单行框实测 19~23px，合并框 ≥38px。
    合并框/兜底词命中的坐标只点击、不写缓存。
    """
    monkeypatch.setattr(claim_flow.task_tracker, "is_green_text",
                        lambda img, rect: True)
    monkeypatch.setattr(claim_flow, "green_option_center",
                        lambda img, rect, nlen, ntxt, target=None: (520, 461))
    needles = (claim_flow.norm_text("闲来无事，要我帮忙吗"),
               claim_flow.norm_text("帮忙"))
    merged = [("闲来无事，要我帮忙吗", [436, 440, 590, 479], 0.9)]
    found = claim_flow.find_claim_option(merged, None, needles)
    assert found[:4] == (520, 461, "闲来无事，要我帮忙吗", False)
    assert found[4] is False  # 合并高框：只点不学

    calls = {}
    monkeypatch.setattr(claim_flow, "find_claim_option",
                        lambda *a: (10, 20, "文案", False, False))
    monkeypatch.setattr(claim_flow, "human_click",
                        lambda win, x, y: calls.setdefault("click", (x, y)))
    monkeypatch.setattr(claim_flow.app_utils, "fixed_pos_set",
                        lambda key, win, x, y: calls.setdefault(
                            "cache", (key, x, y)))
    monkeypatch.setattr(claim_flow, "move_away",
                        lambda win: calls.setdefault("move", True))
    monkeypatch.setattr(claim_flow, "log", lambda *a: None)
    assert claim_flow.click_claim_option(
        object(), [], None, needles=("x",), prefix="[测试]",
        cache_key="option_x") is True
    assert calls["click"] == (10, 20)
    assert "cache" not in calls


# ---- 小地图走位到达自动弹出的任务对话框（2026-11-16 用户提示）----

def test_wait_auto_claim_dialog_returns_frame_on_option(monkeypatch):
    """对话框门控命中 + 对话区命中领取绿色选项 → 返回该帧（供同帧点击）。"""
    calls = []
    monkeypatch.setattr(claim_flow, "dialog_frame_score", lambda img: 0.99)
    monkeypatch.setattr(
        claim_flow.game_map, "ocr_region",
        lambda img, region: calls.append(region)
        or ([("闲来无事，要我帮忙吗", [450, 400, 700, 420], 0.95)], None))
    monkeypatch.setattr(claim_flow, "find_claim_option",
                        lambda items, img_np, needles: (1, 2, "txt", False))
    frame = claim_flow.wait_auto_claim_dialog(_Win(), ("x",), timeout=0.0)
    assert frame is not None and frame[0]
    assert calls == [claim_flow.task_tracker.DIALOG_REGION]


# ---- 地图感知导航 / 重走领取点（批次 2，2026-11-18）----

class _FrameWin:
    def __init__(self, frame=None):
        self.captures = 0
        self.frame = frame

    def capture(self, force_activate=False):
        self.captures += 1
        if self.frame is not None:
            return self.frame
        return np.zeros((60, 60, 3), np.uint8)


class _SeqWin:
    """按序列返回帧（None 表示截图失败），用尽后返回零帧。"""

    def __init__(self, frames):
        self.frames = list(frames)
        self.captures = 0

    def capture(self, force_activate=False):
        self.captures += 1
        if self.frames:
            return self.frames.pop(0)
        return np.zeros((60, 60, 3), np.uint8)


def _patch_open_env(monkeypatch, pos=("宝象国", 1, 2), battle=False,
                    mini=(True, "ok"), city=(True, "ok"),
                    filter_state=True):
    calls = {"mini": [], "city": [], "click": [], "filter": [],
             "read_pos": []}
    monkeypatch.setattr(claim_flow, "is_in_battle_frame", lambda img: battle)
    monkeypatch.setattr(
        claim_flow.game_map, "read_map_position",
        lambda win, img=None: calls["read_pos"].append(img) or pos)
    monkeypatch.setattr(claim_flow.game_map, "open_mini_map",
                        lambda win: calls["mini"].append(1) or mini)
    monkeypatch.setattr(
        claim_flow.game_map, "open_mini_map_by_name",
        lambda win, map_name: calls["city"].append(map_name) or city)
    monkeypatch.setattr(
        claim_flow.game_map, "minimap_task_filter_state",
        lambda win: calls["filter"].append(1) or filter_state)
    monkeypatch.setattr(claim_flow, "human_click",
                        lambda win, x, y: calls["click"].append((x, y)))
    monkeypatch.setattr(
        claim_flow.game_map, "uncheck_minimap_task_filter",
        lambda win: (True, "「任务」筛选未勾选"))
    monkeypatch.setattr(claim_flow, "log", lambda *a, **k: None)
    return calls


def test_arrival_stuck_watch_triggers_then_caps():
    """到达等待寻路被取消检测：位置连续不变达阈值触发重寻路，上限封顶。"""
    w = claim_flow.ArrivalStuckWatch(stationary_sec=8.0, max_retries=2)
    pos = ("长寿村", 16, 38)
    assert w.feed(pos, 0.0) is False
    assert w.feed(pos, 7.9) is False
    assert w.feed(pos, 8.0) is True   # 8s 不变 → 判定寻路被取消（第 1 次）
    assert w.retries == 1
    assert w.feed(pos, 9.0) is False  # 重新计时
    assert w.feed(pos, 17.0) is True  # 第 2 次
    assert w.retries == 2
    assert w.feed(pos, 18.0) is False
    assert w.feed(pos, 30.0) is False  # 达到上限不再触发
    # 位置变化 / 读不出（None）重新计时
    w2 = claim_flow.ArrivalStuckWatch(stationary_sec=8.0, max_retries=2)
    assert w2.feed(pos, 0.0) is False
    assert w2.feed(pos, 5.0) is False
    assert w2.feed(("长寿村", 17, 38), 8.0) is False
    assert w2.feed(("长寿村", 17, 38), 13.0) is False
    assert w2.feed(None, 15.0) is False
    assert w2.feed(("长寿村", 17, 38), 16.0) is False
    assert w2.feed(("长寿村", 17, 38), 24.0) is True


def test_relocate_returns_on_arrival(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(claim_flow, "time", clock)
    monkeypatch.setattr(claim_flow, "is_in_battle", lambda win: False)
    monkeypatch.setattr(claim_flow, "is_in_battle_frame", lambda img: False)
    read_imgs = []
    monkeypatch.setattr(
        claim_flow.game_map, "read_map_position",
        lambda win, img=None: read_imgs.append(img) or ("宝象国", 94, 84))
    monkeypatch.setattr(claim_flow, "log", lambda *a, **k: None)
    seen = []

    def _arrival(win, img, frame, pos):
        seen.append((img, frame, pos))
        return "已重走到领取点附近"

    # RGB (10,20,30) 帧：转 BGR 后应为 (30,20,10)
    frame_rgb = np.full((60, 60, 3), (10, 20, 30), np.uint8)
    win = _FrameWin(frame_rgb)
    ok, info = claim_flow.relocate_to_claim_spot(
        win, prefix="[测试]", map_name="宝象国",
        open_map_fn=lambda w: (True, "已点击"),
        close_map_fn=lambda w: False, arrival_fn=_arrival, timeout=30)
    assert ok is True and info == "已重走到领取点附近"
    assert seen and seen[0][2] == ("宝象国", 94, 84)
    # 同帧复用：位置 OCR 与到达判据拿到的是同一帧
    assert read_imgs[0] is seen[0][0]
    # PIL(RGB) 帧给对话框判定；BGR 帧给模板匹配（绿字判定依赖 RGB）
    assert seen[0][0][0, 0].tolist() == [10, 20, 30]
    assert seen[0][1][0, 0].tolist() == [30, 20, 10]
    assert win.captures == 1  # 每轮询一帧




# ---- 入口点击重试骨架（2026-12-22 从修罗下沉，抓鬼接入前抽取）----

def _entry_items():
    return [("我来帮你", [450, 400, 560, 420], 0.95)]


def test_click_entry_success_returns_same_frame_option(monkeypatch):
    """入口命中 → 瞬时点击 → 对话框选项命中：返回同帧供点选项。"""
    calls = {"clicks": [], "waits": [], "auto": []}
    items = _entry_items()
    needles = (claim_flow.norm_text("我来帮你"),)

    def fake_wait_entry(win, timeout, allow_auto_dialog=False,
                        auto_dialog_needles=()):
        calls["waits"].append((timeout, allow_auto_dialog,
                               auto_dialog_needles))
        return (120, 240), "领取任务按钮"

    monkeypatch.setattr(
        claim_flow, "wait_auto_claim_dialog",
        lambda win, ns, timeout=0.0: calls["auto"].append(timeout) or None)
    monkeypatch.setattr(claim_flow.app_utils, "high_perf_on", lambda: False)
    monkeypatch.setattr(
        claim_flow, "precise_click",
        lambda win, x, y, move_duration=0:
        calls["clicks"].append((x, y, move_duration)))
    monkeypatch.setattr(claim_flow.game_map, "ocr_regions",
                        lambda img, regions: (items, "np"))
    monkeypatch.setattr(claim_flow, "find_claim_option",
                        lambda its, img_np, ns: (450, 410, "我来帮你",
                                                 False, True))
    monkeypatch.setattr(claim_flow, "log", lambda *a, **k: None)
    out = claim_flow.click_entry_ensuring_dialog(
        _Win(), log_tag="[抓鬼]", option_needles=needles,
        wait_entry_fn=fake_wait_entry,
        relocate_fn=lambda w: (True, "unused"),
        open_map_fn=lambda w: (True, "unused"),
        reloc_arrived_fn=lambda img, pos: False,
        entry_first_wait=1.5, button_timeout=9)
    assert out == (True, "已点击领取任务按钮", "领取任务按钮", (120, 240),
                   (items, "np"))
    assert calls["clicks"] == [(120, 240, 0)]
    assert calls["waits"] == [(1.5, False, needles)]
    assert calls["auto"] == []  # allow_auto_dialog=False：首轮不查自动对话框


def test_click_entry_missing_entry_relocates_once_then_fails(monkeypatch):
    """入口未出现：首轮小地图重走领取点一次；重走失败/重走后仍无
    分别返回对应失败信息；第 2 次尝试用完整入口窗口并启用自动对话框检查。"""
    logs = []
    waits = []

    def fake_wait_entry(win, timeout, allow_auto_dialog=False,
                        auto_dialog_needles=()):
        waits.append((timeout, allow_auto_dialog))
        return None, None

    monkeypatch.setattr(claim_flow, "wait_auto_claim_dialog",
                        lambda win, ns, timeout=0.0: None)
    monkeypatch.setattr(claim_flow, "log",
                        lambda msg, level="INFO": logs.append(msg))
    out = claim_flow.click_entry_ensuring_dialog(
        _Win(), log_tag="[抓鬼]", option_needles=("x",),
        wait_entry_fn=fake_wait_entry,
        relocate_fn=lambda w: (False, "重走失败"),
        open_map_fn=lambda w: (True, "unused"),
        reloc_arrived_fn=lambda img, pos: False,
        entry_missing_msg="到达后未出现任务入口",
        entry_missing_after_relocate_msg="到达后仍无入口",
        entry_first_wait=1.5, button_timeout=9)
    assert out == (False, "到达后未出现任务入口", None, None, None)
    assert waits == [(1.5, False)]
    assert any("重走失败" in m for m in logs)
    waits.clear()
    relocated = []
    out = claim_flow.click_entry_ensuring_dialog(
        _Win(), log_tag="[抓鬼]", option_needles=("x",),
        wait_entry_fn=fake_wait_entry,
        relocate_fn=lambda w: relocated.append(1) or (True, "已重走到达"),
        open_map_fn=lambda w: (True, "unused"),
        reloc_arrived_fn=lambda img, pos: False,
        entry_missing_msg="到达后未出现任务入口",
        entry_missing_after_relocate_msg="到达后仍无入口",
        entry_first_wait=1.5, button_timeout=9)
    assert out == (False, "到达后仍无入口", None, None, None)
    assert relocated == [1]
    assert waits == [(1.5, False), (9, True)]


def test_click_entry_dialog_missing_relocates_then_guard_fails(monkeypatch):
    """点击后对话框未出现：开图重定位 + 轮询到达判据，第 2 次尝试用
    完整对话框窗口；阻断提示（队伍不足警告）由 dialog_guard_fn 直接
    终止并作为失败原因返回。"""
    clock = _Clock()
    monkeypatch.setattr(claim_flow, "time", clock)
    monkeypatch.setattr(claim_flow.app_utils, "high_perf_on", lambda: False)
    monkeypatch.setattr(claim_flow, "precise_click", lambda *a, **k: None)
    monkeypatch.setattr(claim_flow, "log", lambda *a, **k: None)
    ocr_calls = []
    monkeypatch.setattr(claim_flow.game_map, "ocr_regions",
                        lambda img, regions: ocr_calls.append(1) or ([], None))
    monkeypatch.setattr(claim_flow, "find_claim_option",
                        lambda its, img_np, ns: None)
    monkeypatch.setattr(claim_flow, "wait_auto_claim_dialog",
                        lambda win, ns, timeout=0.0: None)
    monkeypatch.setattr(claim_flow.game_map, "read_map_position",
                        lambda win, img=None: ("地府", 36, 54))
    monkeypatch.setattr(claim_flow, "is_in_battle_frame", lambda img: False)
    closed = []
    monkeypatch.setattr(claim_flow.game_map, "close_maps",
                        lambda win: closed.append(1))
    opens = []
    arrived = []

    def fake_reloc_arrived(img, pos):
        arrived.append(pos)
        return len(arrived) >= 2  # 第 2 轮轮询到达

    def fake_wait_entry(win, timeout, **k):
        return (120, 240), "领取任务按钮"

    out = claim_flow.click_entry_ensuring_dialog(
        _Win(), log_tag="[抓鬼]", option_needles=("x",),
        wait_entry_fn=fake_wait_entry,
        relocate_fn=lambda w: (True, "unused"),
        open_map_fn=lambda w: opens.append(1) or (True, "已打开小地图"),
        reloc_arrived_fn=fake_reloc_arrived,
        dialog_appear_timeout=0.1, dialog_timeout=0.7,
        dialog_missing_msg="对话框始终未出现")
    assert out == (False, "对话框始终未出现", "领取任务按钮",
                   (120, 240), None)
    assert opens == [1] and closed == [1]
    assert arrived and arrived[0] == ("地府", 36, 54)
    # 首次短窗口 1 次 OCR + 重定位后第 2 次完整窗口（0.7s / 0.3s 步进）3 次
    assert len(ocr_calls) == 4

    # 阻断提示：dialog_guard_fn 返回描述即终止（只点了入口，未点选项）
    clicked = []
    monkeypatch.setattr(claim_flow, "precise_click",
                        lambda *a, **k: clicked.append(1))
    monkeypatch.setattr(
        claim_flow, "find_claim_option",
        lambda its, img_np, ns: (450, 410, "我来帮你", False, True))
    out = claim_flow.click_entry_ensuring_dialog(
        _Win(), log_tag="[修罗]", option_needles=("x",),
        wait_entry_fn=fake_wait_entry,
        relocate_fn=lambda w: (True, "unused"),
        open_map_fn=lambda w: (True, "unused"),
        reloc_arrived_fn=lambda img, pos: True,
        dialog_guard_fn=lambda w, its, np_: "队伍数量小于 3，无法领取")
    assert out == (False, "队伍数量小于 3，无法领取", None, None, None)
    assert clicked == [1]
