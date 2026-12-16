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


def test_find_claim_option_merged_row_not_cacheable(monkeypatch):
    """OCR 把上下两个选项合并成高框：中心按比例估算，不可写缓存。

    2026-11-22 实机：修罗领取对话框「闲来无事，要我帮忙吗」与
    「我想取消任务」相邻行被合并后，补点把取消行的点写进领取缓存，
    此后每轮领取都点成取消。单行框实测 19~23px，合并框 ≥38px。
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


def _patch_click_env(monkeypatch, found):
    calls = {}
    monkeypatch.setattr(claim_flow, "find_claim_option",
                        lambda *a: found)
    monkeypatch.setattr(claim_flow, "human_click",
                        lambda win, x, y: calls.setdefault("click", (x, y)))
    monkeypatch.setattr(claim_flow.app_utils, "fixed_pos_set",
                        lambda key, win, x, y: calls.setdefault(
                            "cache", (key, x, y)))
    monkeypatch.setattr(claim_flow, "move_away",
                        lambda win: calls.setdefault("move", True))
    monkeypatch.setattr(claim_flow, "log", lambda *a: None)
    return calls


def test_click_claim_option_not_cacheable_skips_cache(monkeypatch):
    """合并框/兜底词命中的坐标不可靠：点击但不写缓存。"""
    calls = _patch_click_env(monkeypatch, (10, 20, "文案", False, False))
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


