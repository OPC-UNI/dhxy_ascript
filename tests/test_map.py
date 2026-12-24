"""map.py 纯逻辑与模板匹配快速接口测试（合成帧 + 仓库内真实模板）。"""
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from ascript.windows.system import R

from src.device import map as game_map

from .conftest import make_bgr_frame, make_minimap_window_pil, paste_template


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
    """capture 返回固定帧的窗口桩（close_map_if_open 只取帧给匹配/校验）。"""

    def __init__(self, image=None):
        self.frame = image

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
    """高性能：关闭小地图走 Alt+1 切换（须窗口结构校验）；模板误检不切换。"""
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
    ok, info = game_map.close_mini_map(
        _FrameWin(make_minimap_window_pil(checked=False)))
    assert ok is True and "Alt+1" in info
    assert clicks == [] and hotkeys == ["1"]

    # 2026-12-21 锄遗聚宝误检：右上区模板命中但无筛选行结构 → 不切换
    # （Alt+1 是 toggle，误检时按下去会把本来关闭的真小地图打开）
    hotkeys.clear()
    anchor = _tpl(game_map.MINI_MAP_OPEN_ICON)
    world = paste_template(make_bgr_frame(seed=7), anchor, 1080, 205)
    monkeypatch.setattr(
        game_map, "match_frame_np",
        lambda frame, icon, region=None, fallback=True: (1111, 227))
    ok, _info = game_map.close_mini_map(
        _FrameWin(Image.fromarray(cv2.cvtColor(world, cv2.COLOR_BGR2RGB))))
    assert ok is False and hotkeys == [] and clicks == []

    # trusted=True（调用方确证小地图在场，如庭院场景地图窗口无筛选行）：
    # 跳过结构校验直接 Alt+1 切换关闭
    hotkeys.clear()
    hits[:] = [(1111, 227), (1111, 227), (1111, 227), None]
    monkeypatch.setattr(
        game_map, "match_frame_np",
        lambda frame, icon, region=None, fallback=True:
            hits.pop(0) if hits else None)
    ok, info = game_map.close_mini_map(
        _FrameWin(Image.fromarray(cv2.cvtColor(world, cv2.COLOR_BGR2RGB))),
        trusted=True)
    assert ok is True and "Alt+1" in info and hotkeys == ["1"]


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
    """合成小地图窗口帧（BGR）：窗口锚点 + 五个勾选框（第 4 个为「任务」）。"""
    pil = make_minimap_window_pil(checked=checked,
                                  putong_checked=putong_checked)
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


def _minimap_options_pil(checked=(True, True, True), wrapped=False,
                         row_y=667):
    """合成小地图帧 + 筛选行下方三个选项勾选框（2026-12-25 实机几何）。

    宽窗一行三框：x=463/646/793、y=row_y+23；窄窗换行两行：第一行
    x=554/701（y+23）、第二行 x=610（y+42）。勾选态画框内近白像素。
    """
    from PIL import ImageDraw
    im = make_minimap_window_pil(row_y=row_y).copy()
    draw = ImageDraw.Draw(im)
    draw.rectangle([320, row_y + 13, 1000, row_y + 55],
                   fill=(95, 110, 105))
    if wrapped:
        centers = [(554, row_y + 23), (701, row_y + 23), (610, row_y + 42)]
    else:
        centers = [(463, row_y + 23), (646, row_y + 23), (793, row_y + 23)]
    for (cx, cy), on in zip(centers, checked):
        draw.rectangle([cx - 8, cy - 8, cx + 8, cy + 8], fill=(40, 40, 40))
        if on:
            draw.rectangle([cx - 3, cy - 3, cx, cy], fill=(235, 235, 235))
    return im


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
    """小地图底部行：任务筛选取消勾选、公开版筛选、下方三个选项与清屏步骤。"""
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

    # 2026-12-23 高级庭院场景地图窗口较矮：筛选行 y≈601、x 483~755，
    # 放宽后的搜索带必须能结构校验通过（否则 close_maps 静默不关图）
    cy = make_minimap_window_pil(
        checked=False, anchor_xy=(903, 283), row_y=601,
        row_xs=(483, 551, 619, 687, 755))
    boxes = game_map.minimap_filter_boxes(cy)
    assert boxes is not None and len(boxes) == 5
    assert [b[2] for b in boxes] == [601] * 5
    assert game_map.minimap_open_verified(cy) is True

    # map_nav 公开版「任务」筛选（客栈方式2）：未勾选→点击→复检已勾选；
    # 筛选行识别不到时绝不盲点
    from src.device import map_nav
    frames2 = [_minimap_filter_frame(checked=False),
               _minimap_filter_frame(checked=True)]
    imgs2 = [Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
             for f in frames2]

    class _Win2(_Win):
        def __init__(self):
            super().__init__()
            self.frames = imgs2

        def capture(self, force_activate=False):
            im = self.frames[min(self.n, len(self.frames) - 1)]
            self.n += 1
            return im

    clicks2 = []
    monkeypatch.setattr(map_nav, "human_click",
                        lambda w, x, y: clicks2.append((x, y)))
    monkeypatch.setattr(map_nav.time, "sleep", lambda s: None)
    monkeypatch.setattr(map_nav, "log", lambda *a, **k: None)
    ok, info = map_nav.set_minimap_task_filter(_Win2(), True)
    assert ok and "已勾选「任务」筛选" in info and len(clicks2) == 1
    clicks2.clear()
    monkeypatch.setattr(map_nav, "_task_filter_box", lambda img: None)
    ok, info = map_nav.set_minimap_task_filter(_Win2(), False)
    assert not ok and clicks2 == []

    # ---- 小地图下方三个选项（清屏自动勾选，2026-12-25）----
    # 宽窗一行三框 / 窄窗换行 2+1 框；勾选态由框内近白像素判定
    boxes = game_map.minimap_option_boxes(_minimap_options_pil())
    assert boxes == [(True, 463, 690), (True, 646, 690), (True, 793, 690)]
    wrapped = _minimap_options_pil(checked=(True, False, True), wrapped=True)
    assert game_map.minimap_option_boxes(wrapped) == [
        (True, 554, 690), (False, 701, 690), (True, 610, 709)]

    # ensure_minimap_options：只点未勾选的框（点击后翻转状态即视为生效）
    monkeypatch.setattr(game_map, "time", _Clock())
    monkeypatch.setattr(game_map, "log", lambda *a, **k: None)

    class _OptWin:
        def __init__(self, checked=(True, False, True), click_works=True):
            self.state = list(checked)
            self.click_works = click_works

        def capture(self, force_activate=False):
            return _minimap_options_pil(checked=tuple(self.state))

    opt_clicks = []

    def fake_opt_click(w, x, y, **k):
        opt_clicks.append((x, y))
        if w.click_works:
            for i, center in enumerate(((463, 690), (646, 690), (793, 690))):
                if (x, y) == center:
                    w.state[i] = not w.state[i]

    monkeypatch.setattr(game_map, "human_click", fake_opt_click)
    ok, info = game_map.ensure_minimap_options(_OptWin())
    assert ok is True and "已全部勾选" in info
    assert opt_clicks == [(646, 690)]

    # 点击不生效：同框重试有限次后失败（不会把已勾选的再点取消）
    opt_clicks.clear()
    ok, _info = game_map.ensure_minimap_options(_OptWin(click_works=False))
    assert ok is False and len(opt_clicks) == game_map.MINIMAP_OPTION_MAX_CLICKS

    # 未打开小地图（无筛选行）→ 不识别，确保函数不盲点
    blank = Image.new("RGB", (1378, 831))
    assert game_map.minimap_option_boxes(blank) is None
    blank_win = type("_BlankWin", (), {
        "capture": lambda self, force_activate=False: blank})()
    opt_clicks.clear()
    ok_blank, info_blank = game_map.ensure_minimap_options(blank_win)
    assert ok_blank is False and "未识别" in info_blank and opt_clicks == []

    # ---- 清屏步骤编排：开图 → 勾选 → 关图（同 Alt+6 幂等节奏；无图跳过）----
    from src.device import clear_screen
    calls3 = []
    win_stub = type("_WinStub", (), {
        "capture": lambda self, force_activate=False:
            calls3.append("capture") or object()})()

    def fake_open(win):
        calls3.append("open")
        return True, "小地图已打开"

    def fake_ensure_ok(win, img=None):
        calls3.append("ensure")
        return True, "小地图下方三个选项已勾选"

    def fake_close(win, quiet=False, guard_map=None, trusted=False):
        calls3.append(("close", trusted))
        return True, "小地图已关闭"

    monkeypatch.setattr(clear_screen.game_map, "open_mini_map", fake_open)
    monkeypatch.setattr(clear_screen.game_map, "ensure_minimap_options",
                        fake_ensure_ok)
    monkeypatch.setattr(clear_screen.game_map, "close_mini_map", fake_close)
    ok, info = clear_screen.ensure_minimap_options(win_stub)
    assert ok is True and calls3 == ["open", "ensure", ("close", True)]
    # 选项区识别不到（布局不符/场景不适用）：按跳过返回成功，不阻断清屏
    # 幂等标记；仍关闭小地图（trusted=False 走结构校验防误检切换）
    calls3.clear()
    monkeypatch.setattr(
        clear_screen.game_map, "ensure_minimap_options",
        lambda win, img=None: calls3.append("ensure") or (False, "选项区未识别"))
    monkeypatch.setattr(clear_screen.game_map, "minimap_option_boxes",
                        lambda frame: None)
    ok, info = clear_screen.ensure_minimap_options(win_stub)
    assert ok is True and "跳过" in info
    assert calls3 == ["open", "ensure", "capture", ("close", False)]
    # 识别到勾选框但点击未生效（真失败）：不写幂等标记，下次启动清屏重试
    calls3.clear()
    monkeypatch.setattr(clear_screen.game_map, "minimap_option_boxes",
                        lambda frame: [(False, 463, 690), (True, 646, 690),
                                       (True, 793, 690)])
    ok, _info = clear_screen.ensure_minimap_options(win_stub)
    assert ok is False
    assert calls3 == ["open", "ensure", "capture", ("close", False)]
    # 开图失败（室内等无小地图场景）：跳过且不算失败，不勾选也不关图
    calls3.clear()
    monkeypatch.setattr(clear_screen.game_map, "open_mini_map",
                        lambda win: (False, "点击后小地图未打开"))
    ok, info = clear_screen.ensure_minimap_options(win_stub)
    assert ok is True and "跳过" in info and calls3 == []


