"""map.py 纯逻辑与模板匹配快速接口测试（合成帧 + 仓库内真实模板）。"""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from ascript.windows.system import R

from src.device import map as game_map

from .conftest import make_bgr_frame, paste_template


def _tpl(icon):
    return cv2.imread(R.img(icon), cv2.IMREAD_COLOR)


# ---- 文案解析 ----


# ---- 引擎输出转换 ----

class _FakeRes:
    def __init__(self, boxes, txts, scores):
        self.boxes = boxes
        self.txts = txts
        self.scores = scores


# ---- OCR 引擎预热/懒加载 ----


# ---- 模板快速接口（真实模板） ----


def test_match_frame_all_multi_instance():
    tpl = _tpl("auto.png")
    frame = paste_template(make_bgr_frame(), tpl, 200, 500)
    frame = paste_template(frame, tpl, 900, 650)
    pts = game_map.match_frame_all(frame, "auto.png")
    assert len(pts) == 2


def test_match_green_link_shaped_rejects_solid_green():
    """实心绿色区域（血条等）覆盖率可达 1.0，形状校验必须拒绝。

    2026-11-29 实机：右上血条对「取消」模板覆盖率 0.992（模板绿字块
    全落在绿色血条上），全帧定位若裸用覆盖率匹配会点到血条/头像区。
    """
    tpl = _tpl("auto_cancel.png")
    frame = make_bgr_frame(seed=11)
    h, w = tpl.shape[:2]
    frame[100:100 + h, 20:20 + w] = (0, 220, 0)  # 纯亮绿实心块
    plain_score, _ = game_map.match_green_link_np(frame, "auto_cancel.png")
    assert plain_score >= 0.95          # 纯覆盖率会误命中
    shaped_score, pt = game_map.match_green_link_shaped_np(
        frame, "auto_cancel.png")
    assert shaped_score == 0.0 and pt == (0, 0)


# ---- 模板缓存 ----


# ---- 世界地图标签全表（按地图名导航用）----


# ---- 关闭地图：确认等待（动画瞬态不点击，2026-11-15 玄枢轶闻跨地图传送） ----
# 跨地图传送时小地图随传送自动关闭，关闭动画期间仍能双帧匹配到渐隐帧；
# 此时点击关闭按钮会落到游戏世界取消寻路、把人物带走（玄枢轶闻实测：
# 点了关闭的 5 个跨地图轮全失败、没点的 2 轮全成功）→ 关小地图对齐
# 世界地图，带 1s 确认等待，复检消失即不点击。

class _Clock:
    """可控时钟：sleep 推进虚拟时间，time 返回虚拟时间。"""

    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


class _FrameWin:
    """capture 返回固定合成帧的窗口桩（close_map_if_open 只取帧给匹配）。"""

    def __init__(self):
        self.frame = np.zeros((20, 20, 3), dtype=np.uint8)

    def capture(self, force_activate=False):
        return self.frame


def _patch_close_env(monkeypatch, hits):
    """装配 close_map_if_open 依赖：match_frame_np 按序返回 hits（None=未命中）。"""
    monkeypatch.setattr(game_map, "time", _Clock())
    seq = list(hits)

    def fake_match(frame, icon, region=None, fallback=True):
        return seq.pop(0) if seq else None

    monkeypatch.setattr(game_map, "match_frame_np", fake_match)
    monkeypatch.setattr(game_map, "log", lambda *a, **k: None)
    clicks = []

    def fake_click(win, x, y, button="primary"):
        clicks.append((x, y, button))

    monkeypatch.setattr(game_map, "human_click", fake_click)
    return clicks


# ---- 高性能关闭地图走 Alt+1/Alt+2 切换（2026-12-15 关图误点落到世界教训） ----
# 跨地图传送时地图被游戏自动关闭，渐隐帧仍命中关闭模板；此时点击模板位置
# 会落到游戏世界（右键=走到该点并取消自动寻路，修罗战败回灵兽村停在长寿村
# (16,38) 直到超时）→ 高性能模式改用切换快捷键关图，不点击。

def test_close_mini_map_high_perf_toggles_hotkey(monkeypatch):
    """高性能：关闭小地图走 Alt+1 切换，不点击模板位置。"""
    monkeypatch.setattr(game_map, "time", _Clock())
    hits = [(1111, 227), (1111, 227), (1111, 227), None]
    monkeypatch.setattr(
        game_map, "match_frame_np",
        lambda frame, icon, region=None, fallback=True:
            hits.pop(0) if hits else None)
    monkeypatch.setattr(game_map, "log", lambda *a, **k: None)
    clicks, hotkeys = [], []
    monkeypatch.setattr(game_map, "human_click",
                        lambda win, x, y, button="primary":
                        clicks.append((x, y, button)))
    monkeypatch.setattr(game_map.app_utils, "high_perf_on", lambda: True)
    monkeypatch.setattr(
        game_map.app_utils, "press_alt_hotkey",
        lambda win, key, label, prefix="":
            hotkeys.append(key) or (True, "ok"))
    ok, info = game_map.close_mini_map(_FrameWin())
    assert ok is True and "Alt+1" in info
    assert clicks == [] and hotkeys == ["1"]


def test_close_world_map_guard_map_skips_click_when_position_changed(
        monkeypatch):
    """非高性能点击关闭 + 同帧位置守卫：位置已变（传送开始）→ 不点击等自关。"""
    monkeypatch.setattr(game_map, "time", _Clock())
    monkeypatch.setattr(game_map, "log", lambda *a, **k: None)
    monkeypatch.setattr(
        game_map, "find_template",
        lambda win, icon, threshold=0.8, region=None: (280, 343))
    monkeypatch.setattr(game_map.app_utils, "high_perf_on", lambda: False)
    monkeypatch.setattr(game_map, "read_map_position",
                        lambda win, img=None: ("长寿村", 16, 38))
    clicks = []
    monkeypatch.setattr(game_map, "human_click",
                        lambda win, x, y, button="primary":
                        clicks.append((x, y, button)))
    ok, info = game_map.close_world_map(_FrameWin(), guard_map="轮回司")
    assert ok is False and "跳过" in info
    assert clicks == []


# ---- 地图打开失败诊断帧（2026-11-16 用户要求：失败瞬间截帧） ----

class _DumpWin:
    """capture 返回固定 PIL 帧（诊断帧落盘用）。"""

    def __init__(self):
        from PIL import Image
        self.img = Image.fromarray(np.zeros((831, 1378, 3), dtype=np.uint8))

    def capture(self, force_activate=False):
        return self.img


class _PilWin:
    """capture 返回 PIL 帧的窗口桩（click_world_map_label 用）。"""

    def __init__(self, frame_bgr):
        self.frame = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))

    def capture(self, force_activate=False):
        return self.frame


# ---- 高性能开图（Alt+1 小地图 / Alt+2 世界地图，2026-11-18 用户要求）----
# 高性能开关打开：快捷键开图（位置漂移免疫、可后台静默投递），未发出/
# 未生效回退点击路径；开关关闭：维持原模板识别点击方案（不按快捷键）。

def _patch_hotkey_env(monkeypatch, opens, sent=True):
    """装配开图依赖：is_*_open 按序返回 opens、记录快捷键与点击。"""
    monkeypatch.setattr(game_map, "time", _Clock())
    seq = list(opens)
    monkeypatch.setattr(game_map, "is_world_map_open",
                        lambda w: seq.pop(0) if seq else True)
    monkeypatch.setattr(game_map, "is_mini_map_open",
                        lambda w: seq.pop(0) if seq else True)
    hotkeys = []

    def fake_hotkey(win, key, label, prefix=""):
        hotkeys.append(key)
        return sent, "hotkey"

    monkeypatch.setattr(game_map.app_utils, "press_alt_hotkey", fake_hotkey)
    monkeypatch.setattr(game_map, "log", lambda *a, **k: None)
    return hotkeys


# ---- 小地图「任务」筛选勾选状态（模板匹配，跨场景通用；2026-11-16）----

def _minimap_filter_frame(checked, putong_checked=False):
    """合成小地图窗口帧：窗口锚点 + 五个勾选框（第 4 个为「任务」）。"""
    frame = make_bgr_frame(seed=20261116)
    anchor = _tpl(game_map.MINI_MAP_OPEN_ICON)
    ah, aw = anchor.shape[:2]
    frame = paste_template(frame, anchor, 1000, 200)
    ax, ay = 1000 + aw // 2, 200 + ah // 2
    on = _tpl(game_map.MINI_MAP_TASK_ON_ICON)
    off = _tpl(game_map.MINI_MAP_TASK_OFF_ICON)
    # 大唐边境实测：锚点(1090,219) 下五个勾选框中心
    # x 295/363/431/499/567、y 667 → 相对锚点 -795/-727/-659/-591/-523、+448
    for i, dx in enumerate((-795, -727, -659, -591, -523)):
        on_box = (checked and i == game_map.MINI_MAP_FILTER_TASK_INDEX) or (
            putong_checked and i == game_map.MINI_MAP_FILTER_PUTONG_INDEX)
        tpl = on if on_box else off
        th, tw = tpl.shape[:2]
        cx, cy = ax + dx, ay + 448
        frame = paste_template(frame, tpl, cx - tw // 2, cy - th // 2)
    return frame


def test_near_and_still_requires_same_position(monkeypatch):
    """附近且两次读数相同才算站定；移动中/不在附近/读不到都不成立。"""
    seq = [("长安", 130, 128), ("长安", 130, 128)]
    monkeypatch.setattr(game_map, "read_map_position",
                        lambda win: seq.pop(0))
    still, pos = game_map.near_and_still(None, "长安", 130, 128, 5)
    assert still is True and pos == ("长安", 130, 128)

    seq[:] = [("长安", 130, 128), ("长安", 133, 129)]
    still, _pos = game_map.near_and_still(None, "长安", 130, 128, 5)
    assert still is False  # 附近但仍在走

    seq[:] = [("长安", 200, 200), ("长安", 200, 200)]
    still, pos = game_map.near_and_still(None, "长安", 130, 128, 5)
    assert still is False and pos == ("长安", 200, 200)
    assert len(seq) == 1  # 不在附近只读一次

    monkeypatch.setattr(game_map, "read_map_position", lambda win: None)
    still, pos = game_map.near_and_still(None, "长安", 130, 128, 5)
    assert still is False and pos is None


def test_uncheck_minimap_task_filter_clicks_when_checked(monkeypatch):
    """已勾选 → 点「任务」勾选框 → 复检未勾选；点击点在第 4 个框。"""
    frames = [_minimap_filter_frame(checked=True),
              _minimap_filter_frame(checked=False)]
    imgs = [Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
            for f in frames]

    class _Win:
        def __init__(self):
            self.n = 0

        def capture(self, force_activate=False):
            img = imgs[min(self.n, len(imgs) - 1)]
            self.n += 1
            return img

    clicks = []
    monkeypatch.setattr(game_map, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(game_map.time, "sleep", lambda s: None)
    monkeypatch.setattr(game_map, "log", lambda *a, **k: None)
    ok, info = game_map.uncheck_minimap_task_filter(_Win())
    assert ok is True and "取消勾选" in info
    assert len(clicks) == 1
    x, y = clicks[0]
    assert 120 <= x <= 1120 and 630 <= y <= 700  # 筛选行内


