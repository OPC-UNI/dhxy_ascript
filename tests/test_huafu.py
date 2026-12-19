# -*- coding: utf-8 -*-
"""300环 画符（灵心巧手）：窗口锚点、符纸几何、笔画提取方向与 wait_handler 接入。"""
import cv2
import numpy as np
from PIL import Image
from ascript.windows.system import R

from src.minigames import huafu
from src.tasks import sanbaihuan


def _blank_frame():
    return np.zeros((831, 1378, 3), np.uint8)


def test_dot_starts_at_sharp_entry_not_thick_belly():
    """点：左上尖锋入笔、右下顿笔成肚——尖端才是起笔（用户 2026-11-27）。"""
    frame = _blank_frame()
    l, t, r, b = 528, 258, 679, 603
    frame[t:b, l:r] = (200, 180, 80)  # 黄纸（BGR）
    # 泪滴形「点」：左上尖锋 (l+30, t+120) → 右下圆肚（半径约 11）
    poly = np.array([[l + 30, t + 120], [l + 40, t + 122], [l + 49, t + 127],
                     [l + 55, t + 134], [l + 54, t + 143], [l + 46, t + 146],
                     [l + 38, t + 141], [l + 32, t + 131]], np.int32)
    cv2.fillPoly(frame, [poly], (10, 10, 10))
    paths = huafu._stroke_paths(Image.fromarray(frame), (l, t, r, b))
    assert len(paths) == 1
    pts, _bx = paths[0]
    # 起笔在尖端（左上），而不是圆肚（右下）
    assert abs(pts[0][0] - (l + 31)) <= 6 and abs(pts[0][1] - (t + 121)) <= 6
    assert pts[-1][0] > pts[0][0] and pts[-1][1] > pts[0][1]


def _paper_with_two_widths():
    """合成符纸：同一张纸上一条粗笔（14px）与一条细笔（4px）。"""
    frame = _blank_frame()
    l, t, r, b = 528, 258, 679, 603
    frame[t:b, l:r] = (200, 180, 80)
    frame[t + 153:t + 167, l + 30:l + 90] = (10, 10, 10)   # 粗 14px
    frame[t + 218:t + 222, l + 30:l + 90] = (10, 10, 10)   # 细 4px
    return frame, (l, t, r, b)


def test_wait_handler_restart_resumes_tracking(monkeypatch):
    """画符 2 次不通过返回待重走：关窗期间重走任务链接（退避后不重复点）。"""
    picks = iter([True, False, False, False])
    monkeypatch.setattr(sanbaihuan.huafu_mini, "is_ready",
                        lambda bgr: next(picks, False))
    monkeypatch.setattr(sanbaihuan.huafu_mini, "play",
                        lambda win, prefix="": (False, "已关闭制符窗口", True))
    monkeypatch.setattr(sanbaihuan, "_txwz_tick", lambda *a: False)
    monkeypatch.setattr(sanbaihuan.app_utils, "mark_track_walk", lambda: None)
    # 静默门（2026-11-28）：本用例只验证「等待期不占帧 + 退避重走」契约，
    # 寻路/对话判定由 test_sanbaihuan 的重走静默门用例单独覆盖
    monkeypatch.setattr(sanbaihuan._RESTART_WALK, "walking",
                        lambda win=None, img=None: False)
    monkeypatch.setitem(sanbaihuan._HUAFU_STATE, "pending", False)
    monkeypatch.setitem(sanbaihuan._HUAFU_STATE, "restarts", 0)
    tracks = []
    monkeypatch.setattr(sanbaihuan.task_tracker, "track_task",
                        lambda win, title, **kw: tracks.append(title) or (True, "ok"))
    frame = Image.fromarray(_blank_frame())
    assert sanbaihuan._wait_handler(None, [], None, frame)  # 检测窗口 → play
    assert sanbaihuan._HUAFU_STATE["pending"]
    # 等待期不得占住本帧（否则 follow 内置对话链点不了「交给我吧」）
    assert not sanbaihuan._wait_handler(None, [], None, frame)  # 下一轮询重走
    assert tracks == [sanbaihuan.TASK_TITLE]
    sanbaihuan._wait_handler(None, [], None, frame)         # 退避期不重复点击
    assert len(tracks) == 1


def test_play_activates_only_in_physical_mode(monkeypatch):
    """静默模式运笔走窗口消息，禁止激活抢前台；物理鼠标模式才激活
    （用户 2026-11-28 反馈画符每次把窗口拉到前台）。"""
    frame = Image.fromarray(_blank_frame())

    class _Win:
        def __init__(self):
            self.activations = 0

        def capture(self, force_activate=False):
            assert force_activate is False
            return frame

        def is_active(self):
            return False

        def activate(self):
            self.activations += 1
            return True

    monkeypatch.setattr(huafu, "_locate", lambda img: (593, 624))
    monkeypatch.setattr(huafu, "_recipe_strokes",
                        lambda *a: ([[(600, 300), (620, 320)]], "t", 1.0))
    monkeypatch.setattr(huafu, "_wait_window_gone", lambda win, t: True)
    monkeypatch.setattr(huafu.app_utils, "drag_path", lambda *a, **k: None)
    monkeypatch.setattr(huafu.app_utils, "human_click", lambda *a, **k: None)

    monkeypatch.setattr(huafu.app_utils, "silent_mode_on", lambda: True)
    win = _Win()
    assert huafu.play(win)[0]
    assert win.activations == 0, "静默模式不得激活窗口"

    monkeypatch.setattr(huafu.app_utils, "silent_mode_on", lambda: False)
    win = _Win()
    assert huafu.play(win)[0]
    assert win.activations == 1, "物理鼠标模式必须先激活"

    # 诊断「帮我画符」入口：没有画符窗口直接结束（不等待、不调用画符）；
    # 已有画符窗口则执行画符并回推结果（与上面 play 同一链路）
    host, diagnostics = _diag_host()
    called = []
    monkeypatch.setattr(diagnostics.app_utils, "log", lambda *a, **k: None)
    monkeypatch.setattr(huafu, "is_ready", lambda frame: False)
    monkeypatch.setattr(huafu, "play",
                        lambda *a, **k: called.append(1) or (True, "x", False))
    host._run_huafu_verify(_frame_win())
    assert called == []
    assert host._verifying is False
    assert "onHuafuVerifyResult(false" in host.scripts[-1]
    monkeypatch.setattr(huafu, "is_ready", lambda frame: True)
    monkeypatch.setattr(
        huafu, "play",
        lambda w, prefix="": called.append(prefix) or (True, "画符完成（2 笔）", False))
    host._verifying = True
    host._run_huafu_verify(_frame_win())
    assert called == ["诊断"]
    assert host._verifying is False
    assert "onHuafuVerifyResult(true" in host.scripts[-1]


def _diag_host():
    """诊断 mixin 桩：记录日志与回推前端脚本。"""
    from src.app import diagnostics

    class _Host(diagnostics.DiagnosticsMixin):
        def __init__(self):
            self._verifying = True
            self.logs = []
            self.scripts = []
            self.webview_instance = self

        def add_logs(self, lines):
            self.logs.extend(lines)

        def evaluate_js(self, script):
            self.scripts.append(script)

    return _Host(), diagnostics


def _frame_win():
    return type("_W", (), {
        "capture": lambda self, force_activate=False: object()})()


