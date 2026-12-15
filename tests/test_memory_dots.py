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

def test_parse_top_and_stage_hint():
    assert mem.parse_top("第 1 次灰尘 剩余 36 秒") == (1, 36)
    assert mem.parse_top("第2次灰尘剩余8秒") == (2, 8)
    assert mem.parse_top("第三次灰尘 剩余 10 秒") == (3, 10)
    assert mem.parse_top("") == (None, None)
    assert mem.top_present("第 1 次灰尘 剩余 36 秒") is True
    assert mem.top_present("无法识别的乱码") is False
    memory = "请记下灰尘出现的位置，3秒后灰尘将消失无踪"
    click = "请找到被灰尘侵蚀脏污的地方：点击一次让灰尘浮现，再点击一次擦拭灰尘！"
    assert mem.stage_hint(memory) == "memory"
    assert mem.stage_hint(click) == "click"
    assert mem.stage_hint("游戏规则") is None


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


def test_track_and_pick_dots_confirmation():
    entries = []
    mem.track_dots(entries, [(100, 100, 200)], 1.0)
    assert mem.pick_dots(entries) == [(100, 100)]  # 单帧兜底保留
    mem.track_dots(entries, [(102, 101, 180)], 1.3)
    assert entries[0]["hits"] == 2
    assert mem.pick_dots(entries) == [(102, 101)]


# ---- 面板/开始按钮模板门 ----

def test_panel_and_start_template_thresholds():
    anchor = cv2.imread(R.img(mem.CHENAI.panel_icon), cv2.IMREAD_COLOR)
    assert mem.is_ready(_noise()) is False
    l, t, r, b = mem.CHENAI.panel_band
    ah, aw = anchor.shape[:2]
    px, py = (l + r) // 2 - aw // 2, (t + b) // 2 - ah // 2
    frame = _noise()
    frame[py:py + ah, px:px + aw] = anchor
    assert mem.is_ready(frame) is True

    # 2026-11-28 实机回归：旧锚点裁片顶部含卷轴上方 2 行世界背景，异图
    # 掉到 0.835<0.9，规则面板从未接管、「开始」未点击（任务卡死教训）。
    # 规则面板条带取自异图实机失败帧（修罗古城背景），新锚点必须命中。
    l, t, r, b = mem.CHENAI.panel_band
    frame = _noise()
    frame[t:b, l:r] = cv2.imread(str(FIXTURES / "chenai_rule_band.png"))
    assert mem.is_ready(frame) is True
    # 交叉验证：300环开锁面板同条带（相近米色面板）不得误判接管
    frame = _noise()
    frame[t:b, l:r] = cv2.imread(str(FIXTURES / "chenai_kaisuo_band.png"))
    assert mem.is_ready(frame) is False

    start = cv2.imread(R.img(mem.CHENAI.start_icon), cv2.IMREAD_COLOR)
    assert mem._start_center(_noise(), mem.CHENAI) is None
    l, t, r, b = mem.CHENAI.start_band
    sh, sw = start.shape[:2]
    px, py = (l + r) // 2 - sw // 2, (t + b) // 2 - sh // 2
    frame = _noise()
    frame[py:py + sh, px:px + sw] = start
    assert mem._start_center(frame, mem.CHENAI) == (px + sw // 2,
                                                    py + sh // 2)


# ---- 主循环状态机 ----

def test_play_records_dots_and_purifies(monkeypatch):
    dots = [(420, 380), (500, 450)]
    state = {"frames": 0, "top_calls": 0, "purified": None}

    def fake_ocr(img, region):
        if region == mem.CHENAI.top_region:
            state["top_calls"] += 1
            if state["top_calls"] <= 6:
                return "第 1 次灰尘 剩余 30 秒"
            return None
        return None

    def fake_gated(img, region, cache, force=False):
        if region == mem.CHENAI.bottom_region:
            return "请记下灰尘出现的位置，3秒后灰尘将消失无踪" \
                if state["frames"] <= 2 else \
                "点击一次让灰尘浮现，再点击一次擦拭灰尘！"
        return None

    def fake_find(bgr, region=None):
        state["frames"] += 1
        if state["frames"] <= 2:
            return [(x, y, 200) for x, y in dots]
        return []

    def fake_purify(win, ds, profile, prefix, round_no=None):
        state["purified"] = list(ds)
        return ([{"x": x, "y": y, "t1": 1.0, "t2": 2.0, "retry": 0.0,
                  "cleared": True} for x, y in ds], None)

    monkeypatch.setattr(mem, "TOP_OCR_INTERVAL", 0.0)
    monkeypatch.setattr(mem, "BOTTOM_OCR_INTERVAL", 0.0)
    monkeypatch.setattr(mem, "POLL_INTERVAL", 0.0)
    monkeypatch.setattr(mem, "MEMORY_MIN_SEC", 0.0)
    monkeypatch.setattr(mem.time, "sleep", lambda s: None)
    monkeypatch.setattr(mem, "is_ready", lambda bgr, profile=mem.CHENAI: True)
    monkeypatch.setattr(mem, "_start_center",
                        lambda bgr, profile: None)  # 已过规则面板
    monkeypatch.setattr(mem, "_ocr", fake_ocr)
    monkeypatch.setattr(mem, "_text_gated", fake_gated)
    monkeypatch.setattr(mem, "find_dots", fake_find)
    monkeypatch.setattr(mem, "_purify_dots", fake_purify)
    win = _FakeWin([_pil(_frame())])
    ok, info = mem.play(win)
    assert ok and "1 批" in info
    assert state["purified"] == dots


def test_play_adopts_next_batch_seed(monkeypatch):
    """上一批收尾返回新一批种子：主循环直接进记忆记录并擦净下一批。"""
    first_dets = [(420, 380, 200), (500, 450, 200)]
    seed_dets = [(420, 380, 200), (560, 450, 200)]
    state = {"frames": 0, "mode": "first", "tops": 0,
             "mem_frames": 0, "purified": []}
    memory = "请记下灰尘出现的位置，3秒后灰尘将消失无踪"
    click = "点击一次让灰尘浮现，再点击一次擦拭灰尘！"

    def fake_ocr(img, region):
        if region == mem.CHENAI.top_region:
            state["tops"] += 1
            if state["tops"] > 40:
                return None
            return "第 1 次灰尘 剩余 30 秒" if state["mode"] == "first" \
                else "第 2 次灰尘 剩余 20 秒"
        return None

    def fake_gated(img, region, cache, force=False):
        if region != mem.CHENAI.bottom_region:
            return None
        if state["mode"] == "first":
            return memory if state["frames"] <= 2 else click
        if state["mode"] == "seed":
            state["mem_frames"] += 1
            return memory if state["mem_frames"] <= 2 else click
        return click

    def fake_find(bgr, region=None):
        state["frames"] += 1
        if state["mode"] == "first":
            return list(first_dets)
        if state["mode"] == "seed":
            return list(seed_dets)
        return []

    def fake_purify(win, ds, profile, prefix, round_no=None):
        state["purified"].append((list(ds), round_no))
        recs = [{"x": x, "y": y, "t1": 1.0, "t2": 2.0, "retry": 0.0,
                 "cleared": True} for x, y in ds]
        if state["mode"] == "first":
            state["mode"] = "seed"
            state["mem_frames"] = 0
            seed = {"round": 2, "remain": 20, "dets": list(seed_dets),
                    "seen_at": mem.time.time()}
            return recs, seed
        state["mode"] = "done"
        return recs, None

    monkeypatch.setattr(mem, "TOP_OCR_INTERVAL", 0.0)
    monkeypatch.setattr(mem, "BOTTOM_OCR_INTERVAL", 0.0)
    monkeypatch.setattr(mem, "POLL_INTERVAL", 0.0)
    monkeypatch.setattr(mem, "MEMORY_MIN_SEC", 0.0)
    monkeypatch.setattr(mem.time, "sleep", lambda s: None)
    monkeypatch.setattr(mem, "is_ready", lambda bgr, profile=mem.CHENAI: True)
    monkeypatch.setattr(mem, "_start_center",
                        lambda bgr, profile: None)
    monkeypatch.setattr(mem, "_ocr", fake_ocr)
    monkeypatch.setattr(mem, "_text_gated", fake_gated)
    monkeypatch.setattr(mem, "find_dots", fake_find)
    monkeypatch.setattr(mem, "_purify_dots", fake_purify)
    win = _FakeWin([_pil(_frame())])
    ok, info = mem.play(win)
    assert ok and "2 批" in info
    assert state["purified"] == [
        ([(420, 380), (500, 450)], 1),
        ([(420, 380), (560, 450)], 2),
    ]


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


def test_purify_dots_pair_clicks_then_verified(monkeypatch):
    """单点两击成对（同点两击间隔 PAIR_GAP），终局复检确认擦净，无补擦。"""
    clean = _pil(_frame(200))
    win = _FakeWin([clean, clean])  # 点前锚点复核帧 + 终局复检帧
    clicks = _patch_clicks(monkeypatch)
    recs, seed = mem._purify_dots(win, [(500, 400)], mem.CHENAI, "测试")
    assert clicks == [(500, 400), (500, 400)]
    assert seed is None
    assert recs[0]["cleared"] is True and recs[0]["retry"] == 0.0


def test_purify_dots_defers_residue_then_retries(monkeypatch):
    """上一对残留在下一点锚点帧回查发现，整批点完复检确认后单点补擦。"""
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


def test_purify_dots_stops_when_panel_closed(monkeypatch):
    """面板锚点未命中：一次点击都不发出（防坐标落到世界）。"""
    win = _FakeWin([_pil(_frame(200))])
    clicks = _patch_clicks(monkeypatch)
    monkeypatch.setattr(mem, "is_ready",
                        lambda bgr, profile=mem.CHENAI: False)
    recs, seed = mem._purify_dots(win, [(500, 400)], mem.CHENAI, "测试")
    assert recs == [] and seed is None and clicks == []


# ---- 换批判定（新一批黑点不得当残留补擦）----

def test_round_advanced_bottom_hint_first(monkeypatch):
    """底部提示为主判据；底部点击提示在场时忽略顶部轮次抖动。"""
    texts = {}

    def fake_ocr(img, region):
        return texts.get(region)

    monkeypatch.setattr(mem, "_ocr", fake_ocr)
    top, bottom = mem.CHENAI.top_region, mem.CHENAI.bottom_region
    memory = "请记下灰尘出现的位置，3秒后灰尘将消失无踪"
    click = "点击一次让灰尘浮现，再点击一次擦拭灰尘！"

    texts[top] = "第 2 次灰尘 剩余 33 秒"
    texts[bottom] = memory
    assert mem._round_advanced(None, mem.CHENAI, 1) == (2, 33)
    # 顶部仍是旧轮次（OCR 滞后/误读）：底部分明是记忆提示 → 换批，轮次未知
    texts[top] = "第 1 次灰尘 剩余 33 秒"
    assert mem._round_advanced(None, mem.CHENAI, 1) == (None, 33)
    # 底部点击提示在场：仍是本批点击阶段，顶部误读不得判换批
    texts[top] = "第 2 次灰尘 剩余 33 秒"
    texts[bottom] = click
    assert mem._round_advanced(None, mem.CHENAI, 1) is None
    # 底部无文字时退回顶部轮次比较（只认恰好 +1，防 OCR 误读）
    texts[bottom] = None
    assert mem._round_advanced(None, mem.CHENAI, 1) == (2, 33)
    texts[top] = "第 3 次灰尘 剩余 33 秒"
    assert mem._round_advanced(None, mem.CHENAI, 1) is None
    texts[top] = "第 1 次灰尘 剩余 36 秒"
    assert mem._round_advanced(None, mem.CHENAI, 1) is None
    assert mem._round_advanced(None, mem.CHENAI, None) is None


def test_purify_dots_takes_next_round_dots_as_memory_seed(monkeypatch):
    """复检帧已换批：旧点位的深色点是新一批黑点，不补擦、记擦净并交种子。"""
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


def test_purify_dots_retry_stops_when_next_round_starts(monkeypatch):
    """补擦复检途中换批：立即停手不补点，返回新一批种子并改正残留判定。"""
    clean = _pil(_frame(200))
    residue = _dark_dot_frame(400, 400)
    new_dots = [(408, 400, 190)]
    # 帧序：点前锚点 → 终局复检（仍旧批）→ 补擦前复检（已换批）
    win = _FakeWin([clean, residue, residue])
    clicks = _patch_clicks(monkeypatch)
    state = {"checks": 0}

    def fake_adv(img, profile, round_no):
        state["checks"] += 1
        # 第 1 次（终局复检）未换批，第 2 次（补擦前二次复检）已换批
        return None if state["checks"] == 1 else (2, 33)

    monkeypatch.setattr(mem, "_round_advanced", fake_adv)
    monkeypatch.setattr(mem, "find_dots", lambda bgr, region=None: new_dots)
    recs, seed = mem._purify_dots(win, [(400, 400)], mem.CHENAI, "测试",
                                  round_no=1)
    assert clicks == [(400, 400), (400, 400)]  # 没有发出补擦单击
    assert recs[0]["cleared"] is True and recs[0]["retry"] == 0.0
    assert seed is not None and seed["dets"] == new_dots
