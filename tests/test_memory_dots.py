# -*- coding: utf-8 -*-
"""记忆黑点小游戏通用闭环（300环「妙趣横生·擦拭古籍」）核心路径单测。

覆盖：
1. 顶部轮次/倒计时解析 + 底部记忆/点击阶段判定；
2. 真实面板帧黑点检测校准（有黑点帧 5/5、无黑点帧 0 误检）；
3. 面板锚点/「开始」按钮模板阈值门（防低分点击世界）；
4. 主循环：记录黑点 → 阶段切换 → 逐点两下 → 面板关闭结束；
5. 两下点击的残留复检与补点（浮现态/已擦净/面板已关）。
"""
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image
from ascript.windows.system import R

from src.minigames import memory_dots as mem
from src.minigames import mingwang_lanruo as lr

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _pil(bgr):
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def _frame(value=200):
    return np.full((831, 1378, 3), value, np.uint8)


def _noise(seed=20261128):
    r = np.random.default_rng(seed)
    return r.integers(0, 256, (831, 1378, 3), dtype=np.uint8)


class _FakeWin:
    """按顺序返回帧；耗尽后复用最后一帧（防循环等帧卡死）。"""

    def __init__(self, frames):
        self.frames = list(frames)
        self.last = self.frames[0] if self.frames else None

    def capture(self, force_activate=False):
        if self.frames:
            self.last = self.frames.pop(0)
        return self.last


# ---- 文本解析 ----


# ---- 真实面板帧黑点检测 ----

def test_find_dots_real_frame_calibration():
    """2026-11-28 实机截帧裁出的检测区：记忆帧 5 个、点击阶段无黑点帧 0。"""
    dots = mem.find_dots(cv2.imread(str(FIXTURES / "chenai_dots.png")),
                         region=(0, 0, 625, 275))
    assert len(dots) == 5, dots
    got = sorted((x, y) for x, y, _a in dots)
    expected = sorted([(697 - 380, 383 - 300), (504 - 380, 456 - 300),
                       (600 - 380, 456 - 300), (793 - 380, 456 - 300),
                       (888 - 380, 456 - 300)])
    for (x, y), (ex, ey) in zip(got, expected):
        assert abs(x - ex) <= 3 and abs(y - ey) <= 3, (got, expected)
    assert mem.find_dots(
        cv2.imread(str(FIXTURES / "chenai_clean.png")),
        region=(0, 0, 625, 275)) == []


# ---- 面板/开始按钮模板门 ----


# ---- 主循环状态机 ----


# ---- 两击成对 / 延迟复检 / 补擦 ----

def _dark_dot_frame(x, y):
    frame = _frame(200)
    cv2.circle(frame, (x, y), 12, (20, 20, 20), -1)
    return _pil(frame)


def _patch_clicks(monkeypatch):
    clicks = []

    def fake_burst(win, x, y, times=1, press=0.0, interval=0.0):
        clicks.append((x, y))
        return times

    monkeypatch.setattr(mem, "rapid_click_burst", fake_burst)
    monkeypatch.setattr(mem, "is_ready",
                        lambda bgr, profile=mem.CHENAI: True)
    monkeypatch.setattr(mem, "_round_advanced",
                        lambda img, profile, round_no: None)
    monkeypatch.setattr(mem.time, "sleep", lambda s: None)
    return clicks


def test_purify_dots_residue_retry_and_next_round_seed(monkeypatch):
    """① 上一对残留在下一点锚点帧回查发现，整批点完复检确认后单点补擦。
    ② 复检帧已换批：旧点位的深色点是新一批黑点，不补擦、记擦净并交种子。
    """
    clean = _pil(_frame(200))
    residue = _dark_dot_frame(400, 400)
    # 帧序：dot1 前锚点 → dot2 前锚点（回查到 dot1 残留）→ 终局复检
    # （仍残留）→ 补擦前二次复检（仍残留）→ 补擦后复检（已擦净）
    win = _FakeWin([clean, residue, residue, residue, clean])
    clicks = _patch_clicks(monkeypatch)
    recs, seed = mem._purify_dots(win, [(400, 400), (500, 400)],
                                  mem.CHENAI, "测试")
    assert clicks == [(400, 400), (400, 400), (500, 400), (500, 400),
                      (400, 400)]  # 最后一击为单点补擦
    assert seed is None
    assert recs[0]["cleared"] is True and recs[0]["retry"] > 0
    assert recs[1]["cleared"] is True

    new_dots = [(420, 380, 200), (560, 450, 180)]
    win = _FakeWin([_pil(_frame(200))])
    clicks = _patch_clicks(monkeypatch)
    monkeypatch.setattr(mem, "_round_advanced",
                        lambda img, profile, round_no: (2, 33))
    monkeypatch.setattr(mem, "find_dots", lambda bgr, region=None: new_dots)
    # 复检帧用带点帧更贴近实机（点在旧坐标上）；is_ready 已被 patch
    recs, seed = mem._purify_dots(win, [(400, 400)], mem.CHENAI, "测试",
                                  round_no=1)
    assert clicks == [(400, 400), (400, 400)]  # 只有成对两击，无补擦
    assert recs[0]["cleared"] is True and recs[0]["retry"] == 0.0
    assert seed is not None and seed["round"] == 2 and seed["remain"] == 33
    assert seed["dets"] == new_dots


# ---- 名望·兰若灯火：自定义霉污检测（参考帧差分）与窗口 arm ----

def _lanruo_frame(crop=None):
    """以干净灯笼参考帧铺满检测区（crop 非空时整块替换为带霉污裁片）。"""
    ref = cv2.imdecode(np.fromfile(str(R.img(lr.LR_REF_ICON)),
                                   dtype=np.uint8), cv2.IMREAD_COLOR)
    frame = np.zeros((831, 1378, 3), np.uint8)
    l, t, r, b = lr.LR_DETECT_REGION
    frame[t:b, l:r] = ref if crop is None else crop
    return frame


def test_lanruo_molds_hints_and_window_check(monkeypatch):
    """兰若灯火：① 霉污检测（2027-01-01 真实帧裁片）——干净参考帧 0 误检、
    带霉污帧 3/3 命中（含贴近灯笼右下边缘的第三处，暖色掩码在此与纸边
    粘连漏检）；顶部「第 N 处霉污」轮次 + 底部记忆/点击提示判定。
    ② armed 门控：未点「我已经准备好了」不截帧；arm 后规则面板/游戏面板
    在场 → 阻塞执行 memory_dots.play(LR_PROFILE) 并 disarm（失败批次须
    重新点选项）；面板未出现保持 armed 等下一轮。"""
    text_hints = mem.parse_top("第 2 处霉污 剩余 9 秒")
    assert text_hints == (2, 9)
    assert mem.top_present("第 1 处霉污 剩余 15 秒", lr.LR_PROFILE)
    assert mem.stage_hint(
        "请记下霉污出现的顺序以及所在位置，3秒后霉污将深入灯笼消失无踪",
        lr.LR_PROFILE) == "memory"
    assert mem.stage_hint(
        "请找到被霉污的地方，点击一次让霉污浮现，再点击一次净化霉污！",
        lr.LR_PROFILE) == "click"

    assert lr.LR_PROFILE.dot_finder is lr.find_molds
    assert lr.LR_PROFILE.dot_probe is lr.mold_present
    clean = _lanruo_frame()
    assert mem._profile_dots(clean, lr.LR_PROFILE) == []
    crop = cv2.imdecode(
        np.fromfile(str(FIXTURES / "lanruo_mold.png"), dtype=np.uint8),
        cv2.IMREAD_COLOR)
    frame = _lanruo_frame(crop)
    dets = mem._profile_dots(frame, lr.LR_PROFILE)
    assert len(dets) == 3, dets
    got = sorted((x, y) for x, y, _area in dets)
    expected = sorted([(698, 458), (598, 532), (891, 529)])
    for (x, y), (ex, ey) in zip(got, expected):
        assert abs(x - ex) <= 4 and abs(y - ey) <= 4, (got, expected)
    assert lr.mold_present(frame, 698, 458) is True
    assert lr.mold_present(frame, 760, 480) is False   # 干净灯笼处

    # ② armed 门控与窗口检测
    calls = []
    monkeypatch.setattr(lr, "log", lambda *a, **k: None)
    monkeypatch.setattr(lr, "is_in_battle", lambda w: False)
    monkeypatch.setattr(lr, "_bgr_frame", lambda img: img)
    state = {"ready": True}

    class _W:
        def capture(self, force_activate=False):
            return np.zeros((831, 1378, 3), np.uint8)

    monkeypatch.setattr(lr._mem_minigame, "is_ready",
                        lambda bgr, profile=None: state["ready"])
    monkeypatch.setattr(lr._mem_minigame, "is_rule_panel",
                        lambda bgr, profile=None: False)

    def _play(win, first_img=None, prefix="", profile=None):
        calls.append((prefix, profile))
        return True, "ok"

    monkeypatch.setattr(lr._mem_minigame, "play", _play)
    lr._reset_lanruo_state()
    win = _W()
    assert lr._lanruo_window_check(win) is False      # 未 armed：不检测
    lr._arm_lanruo_check()
    assert lr._lanruo_window_check(win) is True
    assert calls == [("名望", lr.LR_PROFILE)]
    assert lr._lr_armed_at == 0.0                     # 进入一局即 disarm
    assert lr._lanruo_window_check(win) is False      # 须重新点选项 arm
    # 面板未渲染：保持 armed，下一轮（过限频）再检
    lr._reset_lanruo_state()
    lr._arm_lanruo_check()
    state["ready"] = False
    assert lr._lanruo_window_check(win) is False
    assert lr._lr_armed_at > 0
    state["ready"] = True
    lr._lr_last_check = 0.0
    assert lr._lanruo_window_check(win) is True
    assert len(calls) == 2
    lr._reset_lanruo_state()


