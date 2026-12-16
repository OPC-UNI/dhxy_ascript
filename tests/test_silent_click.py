"""静默点击模块单测（纯函数/投递序列，不触真实游戏与鼠标）。

验证点：
- _diff_ratio 帧差统计：相同帧 0、阈值过滤（≤32 不计变化）、占比/均值正确
- click_target 目标选择：优先可见 Tab 子窗口；无子窗口回退主窗口；无句柄返回 None
- send_silent_click 投递序列：MOVEMOVE→LBUTTONDOWN→LBUTTONUP、中心坐标、
  lParam 打包、wParam 按键位、消息全部投给目标句柄（不移动鼠标/不激活窗口）
- 坐标空间：x/y 与 human_click 同空间（win.rect 相对），经屏幕换算为
  目标窗口客户区坐标
"""
import ctypes
from ctypes import wintypes

import numpy as np
import pytest

from src.device import silent_click
from src.device.silent_click import (MK_LBUTTON, MK_RBUTTON, WM_LBUTTONDOWN, WM_LBUTTONUP,
                              WM_MOUSEMOVE, WM_RBUTTONDOWN, WM_RBUTTONUP,
                              WM_CHAR, WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN,
                              WM_SYSKEYUP)

_RECT_PTR = ctypes.POINTER(wintypes.RECT)


class _FakeWin:
    """click_target/send_silent_click 所需的最小窗口替身（hwnd + rect）。"""

    def __init__(self, hwnd, rect=(10, 5, 1388, 836)):
        self.hwnd = hwnd
        self.rect = type("Rect", (), {"left": rect[0], "top": rect[1]})()


class _FakeWinNoRect:
    """无 rect 属性的窗口替身（回退用目标窗口矩形做坐标基准）。"""

    def __init__(self, hwnd):
        self.hwnd = hwnd


class _FakeUser32:
    """可编程 user32 替身：记录投递消息序列，客户区/窗口矩形可配置。"""

    def __init__(self, client=(1366, 768), winrect=(100, 50, 1466, 818)):
        self.client = client
        self.winrect = winrect
        self.msgs = []

    def GetClientRect(self, hwnd, rect_ptr):
        rect = ctypes.cast(rect_ptr, _RECT_PTR).contents
        rect.right, rect.bottom = self.client
        return True

    def GetWindowRect(self, hwnd, rect_ptr):
        rect = ctypes.cast(rect_ptr, _RECT_PTR).contents
        rect.left, rect.top, rect.right, rect.bottom = self.winrect
        return True

    def SendMessageW(self, hwnd, msg, wparam, lparam):
        self.msgs.append((hwnd, msg, wparam, lparam))
        return 0

    def SendMessageTimeoutW(self, hwnd, msg, wparam, lparam, flags,
                            timeout, result_ptr):
        """生产投递路径（SMTO_BLOCK|SMTO_ABORTIFHUNG）；默认不超时。"""
        value = self.SendMessageW(hwnd, msg, wparam, lparam)
        res = ctypes.cast(result_ptr,
                          ctypes.POINTER(ctypes.c_size_t)).contents
        res.value = int(value) & 0xFFFFFFFFFFFFFFFF
        return 1

    def GetForegroundWindow(self):
        return 0

    def GetClassNameW(self, hwnd, buf, n):
        buf.value = "Win32Window"
        return len(buf.value)

    def GetAsyncKeyState(self, vk):
        """物理按键状态替身：默认全部松开（0）；用例可改写 keys。"""
        return self.keys.get(vk, 0) if hasattr(self, "keys") else 0


# ---- 帧差统计 ----


# ---- 点击目标选择 ----


# ---- 消息投递序列 ----

def test_send_silent_click_center_sequence(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_click(_FakeWin(0x123))
    # 未给坐标：目标窗口客户区中心；屏幕点 = 目标窗口矩形左上 + 中心
    assert info["point"] == (683, 384)
    assert info["screen_point"] == (100 + 683, 50 + 384)
    assert info["client"] == (1366, 768)
    # 序列：移到点击点 → 按下 → 抬起 → 移到左下角中性区（防悬停高亮残留）
    assert [m[1] for m in fake.msgs] == [WM_MOUSEMOVE, WM_LBUTTONDOWN,
                                         WM_LBUTTONUP, WM_MOUSEMOVE]
    assert [m[2] for m in fake.msgs] == [0, MK_LBUTTON, 0, 0]
    assert [m[3] for m in fake.msgs] == [(384 << 16) | 683] * 3 + [((768 - 20) << 16) | 20]
    assert all(m[0] == 0x123 for m in fake.msgs)


def test_send_silent_click_burst_sequence(monkeypatch):
    """批量连点：一次移动 + 连续 按下/抬起 × times + 一次移开。

    冲刺连点小游戏走该序列（整批只定位一次、逐击无 50ms 填充延迟）。
    """
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_click_burst(
        _FakeWin(0x123), x=100, y=200, times=3, press=0, interval=0)
    assert info["times"] == 3
    assert info["point"] == (10, 155)
    assert [m[1] for m in fake.msgs] == (
        [WM_MOUSEMOVE] + [WM_LBUTTONDOWN, WM_LBUTTONUP] * 3 + [WM_MOUSEMOVE])
    assert [m[2] for m in fake.msgs] == [0] + [MK_LBUTTON, 0] * 3 + [0]
    lp = (155 << 16) | 10
    assert [m[3] for m in fake.msgs] == [lp] * 7 + [((768 - 20) << 16) | 20]
    assert all(m[0] == 0x123 for m in fake.msgs)


# ---- 消息投递超时（2026-12-05 五环 87s 日志空洞教训） ----

class _TimeoutUser32(_FakeUser32):
    """超时模拟：timeout_msgs 里的消息按 SendMessageTimeout 超时返回
    （0 且不写结果、不调 SendMessageW——模拟消息留在目标队列未处理）。
    attempts 记录每次投递尝试（含超时消息，msgs 只记实际送达）。"""

    def __init__(self, timeout_msgs=(), **kwargs):
        super().__init__(**kwargs)
        self.timeout_msgs = set(timeout_msgs)
        self.attempts = []

    def SendMessageTimeoutW(self, hwnd, msg, wparam, lparam, flags,
                            timeout, result_ptr):
        self.attempts.append(msg)
        if msg in self.timeout_msgs:
            return 0
        return super().SendMessageTimeoutW(hwnd, msg, wparam, lparam,
                                           flags, timeout, result_ptr)


@pytest.fixture
def _fast_move_retry(monkeypatch):
    """超时重试间隔清零：用例不真等重试间隔。"""
    monkeypatch.setattr(silent_click, "SILENT_MOVE_RETRY_INTERVAL", 0.0)


def test_silent_click_move_timeout_aborts_before_press(
        monkeypatch, _fast_move_retry):
    """移动消息（兼作窗口响应探测）超时：放弃本次点击——不把按下/抬起
    塞进积压队列（窗口恢复后重放会变成多余点击/双击）；移动按重试
    次数重投。"""
    fake = _TimeoutUser32(timeout_msgs={WM_MOUSEMOVE})
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_click(_FakeWin(0x123), x=100, y=200)
    assert info is not None and info["timed_out"] is True
    assert WM_LBUTTONDOWN not in fake.attempts
    assert WM_LBUTTONUP not in fake.attempts
    assert fake.attempts.count(WM_MOUSEMOVE) == \
        silent_click.SILENT_MOVE_RETRIES + 1


def test_silent_click_down_timeout_keeps_pair_no_resend(
        monkeypatch, _fast_move_retry):
    """按下超时：仍补发抬起（成对、不留按住状态），且绝不重发按下
    （超时消息可能稍后仍被处理，重发就是双击）。"""
    fake = _TimeoutUser32(timeout_msgs={WM_LBUTTONDOWN})
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_click(_FakeWin(0x123), x=100, y=200)
    assert info["timed_out"] is True
    assert fake.attempts == [WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP]
    assert fake.attempts.count(WM_LBUTTONDOWN) == 1
    assert fake.msgs and fake.msgs[-1][1] == WM_LBUTTONUP  # 抬起已实际投递


# ---- 纯投递流程（静默回蓝路径：只投递+日志，不做帧差判定） ----


# ---- 静默按键投递序列（键盘消息通道可行性验证） ----


# ---- 静默粘贴（剪贴板打桩，不污染真实剪贴板） ----


# ---- Tab 条只读探测（SysTabControl32；仅 int-only 消息：带指针
# 消息跨进程不封送，2026-11-04 实测令客户端崩溃退出） ----

_TAB_HWND = 0x777


class _FakeUser32Tab(_FakeUser32):
    """含 Tab 条子窗口枚举与 TCM 读数的可编程 user32 替身。

    children: [(hwnd, 类名)]；tcm: {消息号: 返回值}。
    """

    def __init__(self, main_hwnd=0x123, children=None, tcm=None,
                 client=(1366, 768)):
        super().__init__(client=client)
        self.main_hwnd = main_hwnd
        self.children = children if children is not None \
            else [(0x777, "SysTabControl32")]
        self.tcm = tcm if tcm is not None else {}

    def EnumChildWindows(self, hwnd, cb, lparam):
        for h, _cls in self.children:
            cb(ctypes.c_void_p(h), lparam)
        return True

    def GetParent(self, hwnd):
        return self.main_hwnd

    def GetClassNameW(self, hwnd, buf, n):
        for h, cls in self.children:
            if int(hwnd) == h:
                buf.value = cls
                return len(cls)
        buf.value = "Win32Window"
        return 10

    def SendMessageW(self, hwnd, msg, wparam, lparam):
        self.msgs.append((hwnd, msg, wparam, lparam))
        return self.tcm.get(msg, 0)


# ---- 静默切 Tab 点击（UIA 矩形 + DOWN/UP 最小序列，2026-11-04 实机验证） ----

# Tab 项矩形为 Tab 条客户区坐标（_uia_tab_items 读取时已减去控件窗口
# 原点，缓存后与窗口位置无关）：Tab 0 中心 (89,13)、Tab 1 中心 (263,13)、
# Tab 2 中心 (437,13)。
_FAKE_TAB_ITEMS = [("甲", (2, 2, 176, 25)), ("乙", (176, 2, 350, 25)),
                   ("丙", (350, 2, 524, 25))]


@pytest.fixture
def _clear_tab_rects_cache(monkeypatch):
    monkeypatch.setattr(silent_click, "_tab_rects_cache", {})


def test_send_silent_tab_click_blocked_while_physical_button_down(
        monkeypatch, _clear_tab_rects_cache):
    """物理按键按下时不投递 Tab 点击：合成 DOWN 会与按着的左键叠加，
    客户端把 Tab 拖到物理光标位置（2026-11-28 用户实测）。"""
    fake = _FakeUser32Tab(tcm={silent_click.TCM_GETITEMCOUNT: 3})
    fake.keys = {silent_click.VK_LBUTTON: 0x8000}
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click, "_uia_tab_items",
                        lambda _w, _c: list(_FAKE_TAB_ITEMS))
    assert silent_click.send_silent_tab_click(_FakeWin(0x123), 1) is None
    assert not any(m[1] in (WM_LBUTTONDOWN, WM_LBUTTONUP) for m in fake.msgs)


