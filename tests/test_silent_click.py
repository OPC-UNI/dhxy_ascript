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



def test_diff_ratio_threshold_filters_small_changes():
    # 全帧差 16（≤32 阈值）：不算变化像素，均值差仍为 16
    a = np.zeros((10, 10, 3), dtype=np.int16)
    b = a + 16
    pct, mean = silent_click._diff_ratio(a, b)
    assert pct == 0.0
    assert abs(mean - 16.0) < 1e-6


# ---- 点击目标选择 ----

def test_click_target_prefers_visible_tab(monkeypatch):
    monkeypatch.setattr(silent_click.game, "list_tab_windows",
                        lambda w: [{"hwnd": 0x111, "visible": False},
                                   {"hwnd": 0x222, "visible": True}])
    assert silent_click.click_target(_FakeWin(0x123)) == 0x222


def test_click_target_falls_back_to_main_hwnd(monkeypatch):
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    assert silent_click.click_target(_FakeWin(0x123)) == 0x123


def test_click_target_no_hwnd(monkeypatch):
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    assert silent_click.click_target(_FakeWin(0)) is None


def test_click_target_enum_failure_falls_back(monkeypatch):
    def boom(_w):
        raise RuntimeError("EnumChildWindows 失败")
    monkeypatch.setattr(silent_click.game, "list_tab_windows", boom)
    assert silent_click.click_target(_FakeWin(0x123)) == 0x123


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


def test_send_silent_click_custom_point(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    # x/y 与 human_click 同空间（win.rect 相对）：win.rect=(10,5)、
    # 目标窗口 rect=(100,50)→客户区坐标 = (110-100, 205-50) = (10,155)
    info = silent_click.send_silent_click(_FakeWin(0x123), x=100, y=200)
    assert info["point"] == (10, 155)
    assert info["screen_point"] == (110, 205)
    assert fake.msgs[0][3] == (155 << 16) | 10


def test_send_silent_click_park_false_skips_away_move(monkeypatch):
    """park=False：成串连点（300环拼图交换，用户 2026-11-28 反馈不要每次
    跳左下角）不投末尾移出消息，光标停在点击点走向下一个交换点；
    截帧前的统一移开由调用方负责。"""
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_click(_FakeWin(0x123), x=100, y=200,
                                          park=False)
    assert [m[1] for m in fake.msgs] == [WM_MOUSEMOVE, WM_LBUTTONDOWN,
                                         WM_LBUTTONUP]
    assert info["msg_results"] == (0, 0, 0, 0)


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


def test_send_silent_click_right_button_sequence(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_click(_FakeWin(0x123), button="secondary")
    assert info["button"] == "secondary"
    assert [m[1] for m in fake.msgs] == [WM_MOUSEMOVE, WM_RBUTTONDOWN,
                                         WM_RBUTTONUP, WM_MOUSEMOVE]
    assert [m[2] for m in fake.msgs] == [0, MK_RBUTTON, 0, 0]
    assert [m[3] for m in fake.msgs] == [(384 << 16) | 683] * 3 + [((768 - 20) << 16) | 20]


def test_send_silent_click_invalid_button(monkeypatch):
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    with pytest.raises(ValueError):
        silent_click.send_silent_click(_FakeWin(0x123), button="middle")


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


def test_silent_burst_stops_after_timeout(monkeypatch, _fast_move_retry):
    """连点超时：当前击的抬起补投后立即停批，不逐击塞满积压队列。"""
    fake = _TimeoutUser32(timeout_msgs={WM_LBUTTONUP})
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_click_burst(
        _FakeWin(0x123), x=100, y=200, times=5, press=0, interval=0)
    assert info["timed_out"] is True
    assert info["times"] == 1          # 第一击（按下成功、抬起超时）后停
    assert fake.attempts.count(WM_LBUTTONDOWN) == 1
    # 超时路径不投移出消息（少一次 2s 等待）
    assert fake.attempts[-1] == WM_LBUTTONUP


# ---- 纯投递流程（静默回蓝路径：只投递+日志，不做帧差判定） ----

def test_send_and_report_custom_point(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    logs = []
    ok, info = silent_click.send_and_report(_FakeWin(0x123), logs.append,
                                            button="secondary", x=1316, y=105)
    assert ok
    assert "右键" in info and "(1316,105)" in info
    assert [m[1] for m in fake.msgs] == [WM_MOUSEMOVE, WM_RBUTTONDOWN,
                                         WM_RBUTTONUP, WM_MOUSEMOVE]
    # win.rect=(10,5)→屏幕(1326,110)；目标窗口 rect=(100,50)→客户区(1226,60)
    assert fake.msgs[0][3] == (60 << 16) | 1226
    assert fake.msgs[3][3] == ((768 - 20) << 16) | 20
    assert any("已投递" in l for l in logs)
    assert any("窗口(1316,105)" in l for l in logs)
    assert any("请自行观察游戏效果" in l for l in logs)


def test_send_and_report_no_window(monkeypatch):
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    logs = []
    ok, info = silent_click.send_and_report(_FakeWin(0), logs.append,
                                            button="primary")
    assert not ok
    assert "未找到可投递的游戏窗口" in info


def test_send_silent_click_custom_point_no_rect_fallback(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    # 无 rect 的窗口替身：回退用目标窗口矩形做基准（客户区=屏幕偏移 0）
    info = silent_click.send_silent_click(_FakeWinNoRect(0x123), x=100, y=200)
    assert info["point"] == (100, 200)
    assert info["screen_point"] == (200, 250)


# ---- 静默按键投递序列（键盘消息通道可行性验证） ----

def test_send_silent_hotkey_alt_c_sequence(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_hotkey(_FakeWin(0x123), ("alt",), "c")
    assert info["modifiers"] == ["alt"] and info["key"] == "c"
    # Alt 组合全走 WM_SYSKEY*：Alt 按下 → C 按下 → C 抬起 → Alt 抬起
    assert [m[1] for m in fake.msgs] == [WM_SYSKEYDOWN, WM_SYSKEYDOWN,
                                         WM_SYSKEYUP, WM_SYSKEYUP]
    assert [m[2] for m in fake.msgs] == [0x12, 0x43, 0x43, 0x12]
    assert fake.msgs[1][3] & (1 << 29)      # C 键消息带 Alt 上下文位
    assert fake.msgs[2][3] & (1 << 31)      # C 键抬起带转换位
    assert fake.msgs[3][3] & (1 << 31)      # Alt 抬起带转换位
    assert all(m[0] == 0x123 for m in fake.msgs)


def test_send_silent_hotkey_alt_u_sequence(monkeypatch):
    """Alt+U（飞行驭器面板打开，高性能+静默路径）走 WM_SYSKEY* 序列，
    键码 0x55（VK_U）——2026-11-07 按键表缺 'u' 打崩任务的回归测试。"""
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_hotkey(_FakeWin(0x123), ("alt",), "u")
    assert info["modifiers"] == ["alt"] and info["key"] == "u"
    assert [m[1] for m in fake.msgs] == [WM_SYSKEYDOWN, WM_SYSKEYDOWN,
                                         WM_SYSKEYUP, WM_SYSKEYUP]
    assert [m[2] for m in fake.msgs] == [0x12, 0x55, 0x55, 0x12]


def test_send_silent_hotkey_ctrl_tab_sequence(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_hotkey(_FakeWin(0x123), ("ctrl",), "tab")
    assert info["modifiers"] == ["ctrl"] and info["key"] == "tab"
    # Ctrl 组合走 WM_KEY*，主键消息无 Alt 上下文位
    assert [m[1] for m in fake.msgs] == [WM_KEYDOWN, WM_KEYDOWN, WM_KEYUP, WM_KEYUP]
    assert [m[2] for m in fake.msgs] == [0x11, 0x09, 0x09, 0x11]
    assert not fake.msgs[1][3] & (1 << 29)
    assert fake.msgs[2][3] & (1 << 31)  # 抬起转换位


def test_send_silent_hotkey_invalid(monkeypatch):
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    with pytest.raises(ValueError):
        silent_click.send_silent_hotkey(_FakeWin(0x123), ("shift",), "c")
    with pytest.raises(ValueError):
        silent_click.send_silent_hotkey(_FakeWin(0x123), ("alt",), "alt")


def test_send_silent_hotkey_enter_plain(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_hotkey(_FakeWin(0x123), (), "enter")
    assert info["modifiers"] == [] and info["key"] == "enter"
    assert [m[1] for m in fake.msgs] == [WM_KEYDOWN, WM_KEYUP]
    assert [m[2] for m in fake.msgs] == [0x0D, 0x0D]
    assert not fake.msgs[0][3] & (1 << 29)  # 无 Alt 上下文位
    assert fake.msgs[1][3] & (1 << 31)      # 抬起转换位


def test_send_silent_hotkey_main_window_target(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    # 存在可见子窗口（click_target 会选 0x222），但 main_window=True 投主窗口
    monkeypatch.setattr(silent_click.game, "list_tab_windows",
                        lambda w: [{"hwnd": 0x222, "visible": True}])
    info = silent_click.send_silent_hotkey(_FakeWin(0x123), ("ctrl",), "tab",
                                           main_window=True)
    assert info["main_window"] is True
    assert all(m[0] == 0x123 for m in fake.msgs)


def test_send_silent_hotkey_with_char(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_hotkey(_FakeWin(0x123), (), "enter",
                                           char=0x0D)
    assert [m[1] for m in fake.msgs] == [WM_KEYDOWN, WM_CHAR, WM_KEYUP]
    assert [m[2] for m in fake.msgs] == [0x0D, 0x0D, 0x0D]
    assert fake.msgs[2][3] & (1 << 31)  # 抬起转换位


# ---- 静默粘贴（剪贴板打桩，不污染真实剪贴板） ----

def test_send_silent_paste_sequence(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    clip = []
    monkeypatch.setattr(silent_click, "set_clipboard_text", clip.append)
    info = silent_click.send_silent_paste(_FakeWin(0x123), "测试粘贴")
    assert clip == ["测试粘贴"]
    assert [(m[1], m[2], m[3]) for m in fake.msgs] == [(0x0302, 0, 0)]  # WM_PASTE


def test_send_silent_unichar_sequence(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    # 返回值非零=该字符已消费（记录进 msg_results）
    def _send(hwnd, msg, wparam, lparam):
        fake.msgs.append((hwnd, msg, wparam, lparam))
        return 1
    monkeypatch.setattr(fake, "SendMessageW", _send)
    info = silent_click.send_silent_unichar(_FakeWin(0x123), "测")
    assert info["text"] == "测"
    assert [(m[1], m[2], m[3]) for m in fake.msgs] == [(0x0109, ord("测"), 0)]
    assert info["msg_results"] == (1,)


def test_dump_child_windows_no_hwnd():
    from src.device import game as game_mod
    assert game_mod.dump_child_windows(type("W", (), {"hwnd": 0})()) == ["窗口句柄无效"]


def test_send_silent_char_sequence(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_char(_FakeWin(0x123), "测")
    assert info["text"] == "测"
    assert [(m[1], m[2]) for m in fake.msgs] == [(WM_CHAR, ord("测"))]
    assert info["msg_results"] == (0,)


def test_send_silent_text_with_enter(monkeypatch):
    fake = _FakeUser32(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click.game, "list_tab_windows", lambda w: [])
    info = silent_click.send_silent_text(_FakeWin(0x123), "测试", end_enter=True)
    assert info["text"] == "测试" and info["end_enter"] is True
    # 逐字符 WM_CHAR + 回车 WM_CHAR(0x0D)
    assert [(m[1], m[2]) for m in fake.msgs] == [
        (WM_CHAR, ord("测")), (WM_CHAR, ord("试")), (WM_CHAR, 0x0D)]
    assert info["msg_results"] == (0, 0, 0)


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


def test_tab_control_hwnd_found(monkeypatch):
    fake = _FakeUser32Tab()
    monkeypatch.setattr(silent_click, "user32", fake)
    assert silent_click.tab_control_hwnd(_FakeWin(0x123)) == 0x777


def test_tab_control_hwnd_skips_other_classes_and_children(monkeypatch):
    fake = _FakeUser32Tab(children=[(0x111, "Win32Window"),
                                    (0x222, "Static"),
                                    (0x777, "SysTabControl32")])
    monkeypatch.setattr(silent_click, "user32", fake)
    assert silent_click.tab_control_hwnd(_FakeWin(0x123)) == 0x777


def test_tab_control_hwnd_not_found(monkeypatch):
    fake = _FakeUser32Tab(children=[(0x111, "Win32Window")])
    monkeypatch.setattr(silent_click, "user32", fake)
    assert silent_click.tab_control_hwnd(_FakeWin(0x123)) is None


def test_tab_control_hwnd_no_main_hwnd(monkeypatch):
    fake = _FakeUser32Tab()
    monkeypatch.setattr(silent_click, "user32", fake)
    assert silent_click.tab_control_hwnd(_FakeWin(0)) is None


def test_tab_control_hwnd_non_direct_child_skipped(monkeypatch):
    # GetParent 不是主窗口的子窗口（孙窗口）不当作 Tab 条
    fake = _FakeUser32Tab(main_hwnd=0x999, children=[(0x777, "SysTabControl32")])
    monkeypatch.setattr(silent_click, "user32", fake)
    assert silent_click.tab_control_hwnd(_FakeWin(0x123)) is None


# ---- 静默切 Tab 点击（UIA 矩形 + DOWN/UP 最小序列，2026-11-04 实机验证） ----

# Tab 项矩形为 Tab 条客户区坐标（_uia_tab_items 读取时已减去控件窗口
# 原点，缓存后与窗口位置无关）：Tab 0 中心 (89,13)、Tab 1 中心 (263,13)、
# Tab 2 中心 (437,13)。
_FAKE_TAB_ITEMS = [("甲", (2, 2, 176, 25)), ("乙", (176, 2, 350, 25)),
                   ("丙", (350, 2, 524, 25))]


@pytest.fixture
def _clear_tab_rects_cache(monkeypatch):
    monkeypatch.setattr(silent_click, "_tab_rects_cache", {})


def test_send_silent_tab_click_sequence(monkeypatch, _clear_tab_rects_cache):
    fake = _FakeUser32Tab(tcm={silent_click.TCM_GETITEMCOUNT: 3})
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click, "_uia_tab_items",
                        lambda _w, _c: list(_FAKE_TAB_ITEMS))
    info = silent_click.send_silent_tab_click(_FakeWin(0x123), 1)
    assert info is not None and info["hwnd"] == _TAB_HWND and info["index"] == 1
    assert info["point"] == (263, 13)  # (176+350)//2, (2+25)//2
    # 序列：TCM 计数读数 → 仅 DOWN+UP 两条鼠标消息（无移动/无移出）
    assert fake.msgs[0][1] == silent_click.TCM_GETITEMCOUNT
    mouse = fake.msgs[1:]
    assert [m[1] for m in mouse] == [WM_LBUTTONDOWN, WM_LBUTTONUP]
    assert all(m[0] == _TAB_HWND for m in mouse)
    assert mouse[0][2] == MK_LBUTTON and mouse[1][2] == 0
    assert mouse[0][3] == mouse[1][3] == (13 << 16) | 263
    assert info["msg_results"] == (0, 0)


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


def test_physical_buttons_down_checks_left_right_middle(monkeypatch):
    """物理按键状态查询：左/右/中任一按下为 True；只有低位标记不算。"""
    fake = _FakeUser32()
    fake.keys = {}
    monkeypatch.setattr(silent_click, "user32", fake)
    assert silent_click.physical_buttons_down() is False
    for vk in (silent_click.VK_LBUTTON, silent_click.VK_RBUTTON,
               silent_click.VK_MBUTTON):
        fake.keys = {vk: 0x8000}
        assert silent_click.physical_buttons_down() is True
    fake.keys = {silent_click.VK_LBUTTON: 0x0001}  # 上次按下标记位
    assert silent_click.physical_buttons_down() is False


def test_send_silent_tab_click_out_of_range(monkeypatch, _clear_tab_rects_cache):
    fake = _FakeUser32Tab(tcm={silent_click.TCM_GETITEMCOUNT: 3})
    monkeypatch.setattr(silent_click, "user32", fake)
    assert silent_click.send_silent_tab_click(_FakeWin(0x123), 3) is None
    assert silent_click.send_silent_tab_click(_FakeWin(0x123), -1) is None
    assert not any(m[1] in (WM_LBUTTONDOWN, WM_LBUTTONUP) for m in fake.msgs)


def test_send_silent_tab_click_no_tab_control(monkeypatch, _clear_tab_rects_cache):
    fake = _FakeUser32Tab(children=[(0x111, "Win32Window")])
    monkeypatch.setattr(silent_click, "user32", fake)
    assert silent_click.send_silent_tab_click(_FakeWin(0x123), 0) is None


def test_send_silent_tab_click_no_uia_items(monkeypatch, _clear_tab_rects_cache):
    fake = _FakeUser32Tab(tcm={silent_click.TCM_GETITEMCOUNT: 3})
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click, "_uia_tab_items",
                        lambda _w, _c: None)
    assert silent_click.send_silent_tab_click(_FakeWin(0x123), 1) is None
    assert not any(m[1] in (WM_LBUTTONDOWN, WM_LBUTTONUP) for m in fake.msgs)


def test_send_silent_tab_click_uia_count_mismatch(monkeypatch,
                                                  _clear_tab_rects_cache):
    fake = _FakeUser32Tab(tcm={silent_click.TCM_GETITEMCOUNT: 3})
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click, "_uia_tab_items",
                        lambda _w, _c: _FAKE_TAB_ITEMS[:2])  # UIA 少一个
    assert silent_click.send_silent_tab_click(_FakeWin(0x123), 1) is None


def test_tab_items_cache_reuse_and_count_invalidate(monkeypatch,
                                                    _clear_tab_rects_cache):
    fake = _FakeUser32Tab()
    monkeypatch.setattr(silent_click, "user32", fake)
    calls = []

    def _uia(_w, count):
        calls.append(count)
        return list(_FAKE_TAB_ITEMS[:count])
    monkeypatch.setattr(silent_click, "_uia_tab_items", _uia)
    win = _FakeWin(0x123)
    assert silent_click.tab_items(win, 3) == _FAKE_TAB_ITEMS
    assert silent_click.tab_items(win, 3) == _FAKE_TAB_ITEMS
    assert calls == [3]  # 第二次命中缓存
    # Tab 数变化 → 失效重读
    assert silent_click.tab_items(win, 2) == _FAKE_TAB_ITEMS[:2]
    assert calls == [3, 2]


def test_tab_items_cache_invalidates_on_control_resize(monkeypatch,
                                                       _clear_tab_rects_cache):
    # 窗口缩放改变 Tab 项布局：客户区尺寸变化 → 失效重读；
    # 仅移动窗口（尺寸不变）不触发重读（矩形是客户区坐标）
    fake = _FakeUser32Tab(client=(1366, 768))
    monkeypatch.setattr(silent_click, "user32", fake)
    calls = []

    def _uia(_w, count):
        calls.append(count)
        return list(_FAKE_TAB_ITEMS[:count])
    monkeypatch.setattr(silent_click, "_uia_tab_items", _uia)
    win = _FakeWin(0x123)
    silent_click.tab_items(win, 3)
    fake.winrect = (900, 300, 2266, 1068)  # 移动：尺寸不变 → 命中缓存
    silent_click.tab_items(win, 3)
    assert calls == [3]
    fake.client = (1200, 700)  # 缩放：客户区尺寸变化 → 重读
    silent_click.tab_items(win, 3)
    assert calls == [3, 3]


def test_invalidate_tab_items_forces_reread(monkeypatch, _clear_tab_rects_cache):
    fake = _FakeUser32Tab()
    monkeypatch.setattr(silent_click, "user32", fake)
    calls = []

    def _uia(_w, count):
        calls.append(count)
        return list(_FAKE_TAB_ITEMS[:count])
    monkeypatch.setattr(silent_click, "_uia_tab_items", _uia)
    win = _FakeWin(0x123)
    silent_click.tab_items(win, 3)
    silent_click.tab_items(win, 3)
    silent_click.invalidate_tab_items(win)
    silent_click.tab_items(win, 3)
    assert calls == [3, 3]


def test_send_silent_tab_click_coords_survive_window_move(monkeypatch,
                                                          _clear_tab_rects_cache):
    # 2026-11-10 回归：缓存建立后拖动窗口，点击中心必须仍是客户区坐标
    # (263,13)（旧实现按当前窗口原点重算屏幕矩形 → 越界/点不到）
    fake = _FakeUser32Tab(tcm={silent_click.TCM_GETITEMCOUNT: 3})
    monkeypatch.setattr(silent_click, "user32", fake)
    monkeypatch.setattr(silent_click, "_uia_tab_items",
                        lambda _w, _c: list(_FAKE_TAB_ITEMS))
    win = _FakeWin(0x123)
    silent_click.tab_items(win, 3)  # 建立缓存（窗口在 (100,50)）
    fake.winrect = (900, 300, 2266, 1068)  # 窗口被拖动
    info = silent_click.send_silent_tab_click(win, 1)
    assert info is not None and info["point"] == (263, 13)
    lp = (13 << 16) | 263
    assert [m[1] for m in fake.msgs[-2:]] == [WM_LBUTTONDOWN, WM_LBUTTONUP]
    assert fake.msgs[-1][3] == lp


def test_send_silent_tab_click_stale_rect_refresh(monkeypatch,
                                                  _clear_tab_rects_cache):
    # 缓存矩形越界（布局已变）：失效重读一次，用新矩形投递
    fake = _FakeUser32Tab(tcm={silent_click.TCM_GETITEMCOUNT: 3})
    monkeypatch.setattr(silent_click, "user32", fake)
    stale = [("甲", (5000, 2, 5174, 25)), ("乙", (5174, 2, 5348, 25)),
             ("丙", (5348, 2, 5522, 25))]
    seq = [stale, list(_FAKE_TAB_ITEMS)]
    monkeypatch.setattr(silent_click, "_uia_tab_items",
                        lambda _w, _c: seq.pop(0))
    info = silent_click.send_silent_tab_click(_FakeWin(0x123), 1)
    assert info is not None and info["point"] == (263, 13)


def test_send_silent_tab_click_out_of_bounds_no_click(monkeypatch,
                                                      _clear_tab_rects_cache):
    # 越界矩形重读后仍越界：放弃投递（不点错 Tab 切错账号）
    fake = _FakeUser32Tab(tcm={silent_click.TCM_GETITEMCOUNT: 3})
    monkeypatch.setattr(silent_click, "user32", fake)
    stale = [("甲", (5000, 2, 5174, 25)), ("乙", (5174, 2, 5348, 25)),
             ("丙", (5348, 2, 5522, 25))]
    monkeypatch.setattr(silent_click, "_uia_tab_items",
                        lambda _w, _c: list(stale))
    assert silent_click.send_silent_tab_click(_FakeWin(0x123), 1) is None
    assert not any(m[1] in (WM_LBUTTONDOWN, WM_LBUTTONUP) for m in fake.msgs)
