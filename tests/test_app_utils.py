"""app_utils 输入哨兵测试（2026-10-31 fail-safe 致任务线程裸崩的修复）。

验证点：
- Mouse 调用抛 fail-safe 异常 → 转 UserAbort（用户中断哨兵）
- 非 fail-safe 异常原样穿透，不被误转
- 消息兜底：后端替换/异常被包装后仍按 "fail-safe" 文案识别
- UserAbort 继承 BaseException：任务循环的 except Exception 兜底不吞它

fail-safe 异常类型随 SDK 变化：1.3.31+ 为 MouseFailSafeError（原生
SendInput，pydirectinput 已从依赖中移除），旧 SDK 为
pydirectinput.FailSafeException。这里优先导入新类型，旧环境下回退，
避免在只装 requirements.txt 的 CI 全新环境里 collection failure。
"""
import datetime
import os
import time

import pytest

try:  # ascript 1.3.31+
    from ascript.windows.hardware.mouse import MouseFailSafeError as FailSafeException
except ImportError:  # 旧 SDK：fail-safe 由 pydirectinput 抛出
    from pydirectinput import FailSafeException

from src.core import app_utils


class _FakeMouse:
    """可编程 Mouse 替身（monkeypatch 到 app_utils.Mouse）。"""

    def __init__(self, exc=None):
        self.exc = exc
        self.calls = []

    def mouse_move(self, x, y, move_duration=None):
        self.calls.append(("mouse_move", x, y))
        if self.exc is not None:
            raise self.exc

    def click(self, button="primary"):
        self.calls.append(("click", button))
        if self.exc is not None:
            raise self.exc

    def scroll(self, lines, x=None, y=None, direction="v"):
        self.calls.append(("scroll", lines, x, y))
        if self.exc is not None:
            raise self.exc

    def mouse_down(self, button="primary"):
        self.calls.append(("mouse_down", button))
        if self.exc is not None:
            raise self.exc

    def mouse_up(self, button="primary"):
        self.calls.append(("mouse_up", button))
        if self.exc is not None:
            raise self.exc


class _FakeWin:
    """human_click 坐标换算所需的最小窗口替身。"""

    def __init__(self, left=678, top=68):
        self.rect = type("Rect", (), {"left": left, "top": top})()


@pytest.fixture
def fake_mouse(monkeypatch):
    fake = _FakeMouse()
    monkeypatch.setattr(app_utils, "Mouse", fake)
    return fake


def test_user_abort_is_base_exception_not_swallowed():
    # 继承 BaseException 是设计契约：except Exception 兜底不得吞用户中断
    assert issubclass(app_utils.UserAbort, BaseException)
    assert not issubclass(app_utils.UserAbort, Exception)
    with pytest.raises(app_utils.UserAbort):
        try:
            raise app_utils.UserAbort("人工接管")
        except Exception:  # noqa: BLE001 —— 本测试专门验证不被该分支吞掉
            pytest.fail("except Exception 不应吞掉 UserAbort")


def test_ensure_alt4_clear_presses_once_until_reset(monkeypatch):
    """Alt+4 为暂时屏蔽：站定期间只按一次（连按会取消屏蔽），人物走动
    reset 后才重按；按键失败不置生效标记（下次仍重试）。"""
    presses = []
    app_utils.reset_alt4_clear()
    monkeypatch.setattr(
        app_utils, "press_alt4_clear",
        lambda win, prefix="": presses.append(prefix)
        or "已按 Alt+4 完全清屏")
    win = _FakeWin()
    assert app_utils.ensure_alt4_clear(win, prefix="[测]")[0] is True
    assert app_utils.ensure_alt4_clear(win, prefix="[测]")[0] is False
    assert len(presses) == 1
    app_utils.reset_alt4_clear()  # 走动后自动恢复
    assert app_utils.ensure_alt4_clear(win)[0] is True
    assert len(presses) == 2
    app_utils.reset_alt4_clear()
    monkeypatch.setattr(
        app_utils, "press_alt4_clear",
        lambda win, prefix="": "游戏窗口未在前台（激活失败），Alt+4 清屏未发送")
    assert app_utils.ensure_alt4_clear(win)[0] is False
    assert app_utils.ensure_alt4_clear(win)[0] is False


# ---- 静默点击模式（2026-11-03 静默修罗领取/巫医：点击走消息通道） ----


def test_human_click_silent_mode_delegates(monkeypatch):
    monkeypatch.setattr(app_utils, "_SILENT_CLICK", True)
    calls = []
    monkeypatch.setattr("src.device.silent_click.send_silent_click",
                        lambda w, x=None, y=None, button="primary", park=True:
                        calls.append((w, x, y, button, park)))
    fake_mouse = _FakeMouse()
    monkeypatch.setattr(app_utils, "Mouse", fake_mouse)
    win = _FakeWin()
    app_utils.human_click(win, 100, 200)
    app_utils.human_click(win, 50, 60, button="secondary")
    app_utils.human_click(win, 70, 80, park=False)  # 成串连点不移开光标
    assert calls == [(win, 100, 200, "primary", True),
                     (win, 50, 60, "secondary", True),
                     (win, 70, 80, "primary", False)]
    assert fake_mouse.calls == []  # 物理鼠标零操作


# ---- 长按（钓鱼小游戏「长按」按钮：按住保持、松开抬起） ----


def test_mouse_hold_start_failure_releases_lock(monkeypatch):
    """静默长按按下失败（窗口坐标不可用）：不保持状态且不泄漏输入锁。"""
    monkeypatch.setattr(app_utils, "_SILENT_CLICK", True)
    monkeypatch.setattr("src.device.silent_click.begin_silent_hold",
                        lambda *a, **k: None)
    hold = app_utils.MouseHold(_FakeWin(), 10, 20)
    assert hold.start() is False
    assert not hold.active
    assert not app_utils._INPUT_LOCK._is_owned()


# ---- 寻路信号（摄妖香续用双通道的时钟） ----


def test_sheyaoxiang_idle_due_uptime_cap(monkeypatch):
    """进程刚启动（从未寻路）不判空闲：重启后空闲兜底线程不会立刻在
    任务寻路/开图期间抢开背包（2026-11-26 实机误点地图教训）。"""
    fake_time = {"t": 2000.0}
    monkeypatch.setattr(app_utils.time, "time", lambda: fake_time["t"])
    monkeypatch.setattr(app_utils, "_last_track_walk", 0.0)
    monkeypatch.setattr(app_utils, "sheyaoxiang_due", lambda _w: True)
    fake_time["t"] = 2000.0 + 3 * 60  # 启动 3 分钟：从未寻路也不算空闲
    assert not app_utils.sheyaoxiang_idle_due(
        _win(), 10, uptime_seconds=3 * 60)
    # 进程已运行满 10 分钟：仍未寻路才按长期空闲处理
    assert app_utils.sheyaoxiang_idle_due(
        _win(), 10, uptime_seconds=10 * 60)


def _win():
    return type("W", (), {"hwnd": 1})()


# ---- kv_read_fresh：主进程读任务进程运行时写入（2026-11-07） ----


def test_kv_read_fresh_reads_disk_not_snapshot(monkeypatch):
    """kv_read_fresh 锁内重读磁盘文件取键值；KeyValue.get 读本进程
    旧快照读不到对侧进程 kv_save_merged 的写入（组号入口不展示的
    根因回归测试）。"""
    from ascript.windows.system.key_value import KeyValue

    class _FakeLock:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    disk = {"group_detected": True}
    monkeypatch.setattr(KeyValue, "_initialize", lambda: None)
    monkeypatch.setattr(KeyValue, "_lock", _FakeLock())
    monkeypatch.setattr(KeyValue, "_load_data", lambda: dict(disk))
    monkeypatch.setattr(KeyValue, "get", lambda key, default=None: default)  # 旧快照恒无
    assert app_utils.kv_read_fresh("group_detected", False) is True
    assert app_utils.kv_read_fresh("missing", "dft") == "dft"
    # 文件读取异常回退 default
    monkeypatch.setattr(KeyValue, "_load_data",
                        lambda: (_ for _ in ()).throw(OSError("disk")))
    assert app_utils.kv_read_fresh("group_detected", False) is False


# ---- norm_name_for_cmp：角色名易混字符归一化（2026-11-09） ----


# ---- 角色维度状态按角色隔离（data/<角色>/state.json，2026-11-11） ----


class _RoleWin:
    def __init__(self, title):
        self.title = title


def _patch_role_data(monkeypatch, tmp_path):
    from ascript.windows.system.key_value import KeyValue
    from src.core import user_data
    monkeypatch.setattr(user_data, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(user_data, "_probe_role_id", lambda: "1001")
    monkeypatch.setattr(user_data, "_ROLE_CACHE", {"id": None, "ts": 0.0})
    monkeypatch.setattr(user_data, "is_migrated", lambda: False)
    monkeypatch.setattr(KeyValue, "get", lambda key, default=None: default)
    return user_data


# ---- 角色键：绑定窗口优先（2026-11-13 组号 pass 切 Tab 漂移修复） ----

class _HwndWin:
    def __init__(self, title, hwnd):
        self.title = title
        self.hwnd = hwnd


