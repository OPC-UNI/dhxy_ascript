"""自动收尾（退出游戏 / 关机）：定时/任务完成触发、前置编排、取消与优雅停止。"""
import threading
from datetime import datetime

import pytest

from src.app import auto_shutdown
from src.core import settings


@pytest.fixture(autouse=True)
def _quiet_log(monkeypatch):
    monkeypatch.setattr(auto_shutdown.app_utils, "log", lambda *a, **k: None)


def _patch_kv(monkeypatch):
    """全局配置存储打桩（KeyValue.get / settings._kv_save）。"""
    from ascript.windows.system.key_value import KeyValue
    store = {}
    monkeypatch.setattr(KeyValue, "get",
                        lambda key, default=None: store.get(key, default))
    monkeypatch.setattr(settings, "_kv_save",
                        lambda key, value: store.__setitem__(key, value))
    return store


class _Host:
    def __init__(self):
        self._game_op_lock = threading.Lock()
        self.logs = []
        self.events = []

    def add_logs(self, lines):
        self.logs.extend(lines)

    def emit_message_event(self, key, title, detail=""):
        self.events.append((key, title, detail))


class _RunningTm:
    def __init__(self, running=False):
        self.running = running
        self.stops = []
        self.graceful = []

    def is_running(self, role=None):
        return self.running

    def running_targets(self):
        return []

    def stop(self, role_id=None, reason="manual"):
        self.running = False
        self.stops.append((role_id, reason))

    def request_graceful_stop(self, role_id):
        self.graceful.append(role_id)
        return True


def test_timer_save_future_only_and_rejects_past(monkeypatch):
    """定时仅限今天晚于当前时刻：11:00 设 10:00 直接拒绝（不滚到明天）；
    启用+定时算今天绝对时间戳；停用清 timer_at；非法入参拒绝。"""
    _patch_kv(monkeypatch)
    now = datetime(2026, 6, 1, 11, 0, 0).timestamp()
    rejected = settings.save_auto_shutdown(
        enabled=True, action="shutdown", trigger="timer",
        time_str="10:00", now=now)
    assert rejected["status"] == "error" and "已过" in rejected["msg"]
    assert settings.load_auto_shutdown()["enabled"] is False
    r1 = settings.save_auto_shutdown(
        enabled=True, action="shutdown", trigger="timer",
        time_str="23:30", now=now)
    assert r1["status"] == "success"
    assert abs((r1["timer_at"] - now) - (12 * 3600 + 30 * 60)) < 2
    assert settings.load_auto_shutdown() == {
        "enabled": True, "action": "shutdown", "trigger": "timer",
        "time": "23:30", "timer_at": r1["timer_at"]}
    r2 = settings.save_auto_shutdown(enabled=False)
    assert r2["status"] == "success" and r2["timer_at"] is None
    loaded = settings.load_auto_shutdown()
    assert loaded["enabled"] is False and loaded["time"] == "23:30"
    assert settings.save_auto_shutdown(trigger="bogus")["status"] == "error"
    assert settings.save_auto_shutdown(action="bogus")["status"] == "error"
    assert settings.save_auto_shutdown(time_str="25:99")["status"] == "error"
    # 任务完成触发不受时刻过期限制；操作可为退出游戏
    r3 = settings.save_auto_shutdown(
        enabled=True, action="exit_game", trigger="complete",
        time_str="00:00", now=now)
    assert r3["status"] == "success" and r3["timer_at"] is None
    loaded = settings.load_auto_shutdown()
    assert loaded["action"] == "exit_game" and loaded["trigger"] == "complete"


def test_completion_trigger_requires_all_windows_natural_exit(monkeypatch):
    """任务完成触发：全部运行窗口自然/异常退出才触发；手动停止不算；
    启用时无任务运行不会凭空触发，启用时已在跑的任务算数。"""
    _patch_kv(monkeypatch)
    tm = _RunningTm(False)
    reasons = []
    ctl = auto_shutdown.AutoShutdownController(
        tm, host=None, now_fn=lambda: 1_000_000.0)
    monkeypatch.setattr(ctl, "_run_shutdown", lambda reason: (
        reasons.append(reason), setattr(ctl, "_phase", "idle")))

    res = ctl.update_config({"enabled": True, "action": "shutdown",
                             "trigger": "complete", "time": "23:30"})
    assert res["status"] == "success" and res["state"]["phase"] == "armed"
    ctl._tick()  # 启用时无任务在运行
    assert reasons == []

    tm.running = True
    ctl._tick()  # 观察到任务启动
    ctl.on_worker_exit("A", None, "natural")  # B 仍在运行，不触发
    assert ctl._pending_trigger is None
    tm.running = False
    ctl.on_worker_exit("B", None, "crash")  # 异常退出按已结束计入
    assert ctl._pending_trigger == "complete"
    ctl._tick()
    assert reasons == ["任务完成"]
    assert settings.load_auto_shutdown()["enabled"] is False

    # 含手动停止的一批不触发
    reasons.clear()
    tm.running = True
    ctl.update_config({"enabled": True, "action": "shutdown",
                       "trigger": "complete", "time": "23:30"})
    ctl.on_worker_exit("A", None, "natural")
    tm.running = False
    ctl.on_worker_exit("B", None, "manual")
    ctl._tick()
    assert reasons == []

    # 退出游戏操作：任务完成触发只看当前绑定窗口（其他窗口退出不算；
    # 绑定窗口手动停止不算；绑定窗口自然结束才触发）
    ctl.cancel()
    reasons.clear()
    monkeypatch.setattr(auto_shutdown.window_registry, "selected_role",
                        lambda: "A")
    monkeypatch.setattr(auto_shutdown.window_registry, "selected_hwnd",
                        lambda: 0)
    monkeypatch.setattr(auto_shutdown.game, "bound_window_id", lambda: None)
    res2 = ctl.update_config({"enabled": True, "action": "exit_game",
                              "trigger": "complete", "time": "23:30"})
    assert res2["status"] == "success"
    tm.running = True
    ctl.on_worker_exit("B", "B", "natural", 0)  # 其他窗口结束不算
    ctl._tick()
    assert reasons == []
    ctl.on_worker_exit("A", "A", "manual", 0)  # 绑定窗口手动停止不触发
    ctl._tick()
    assert reasons == []
    ctl.on_worker_exit("A", "A", "natural", 0)  # 绑定窗口自然结束才触发
    ctl._tick()
    assert reasons == ["任务完成"]


def test_timer_trigger_runs_prep_in_order_for_both_actions(monkeypatch):
    """定时触发：清理对话框 → 解散队伍 → 退游戏；关机操作再执行 shutdown
    命令，退出游戏操作只处理当前绑定窗口且不关机；触发即解除本次武装。"""
    store = _patch_kv(monkeypatch)
    tm = _RunningTm(False)
    clock = {"now": datetime(2026, 6, 1, 10, 0, 0).timestamp()}
    commands = []
    order = []
    state = {"windows": []}

    class _Win:
        def __init__(self, hwnd):
            self.hwnd = hwnd
            self.title = f"win{hwnd}"

    monkeypatch.setattr(auto_shutdown.window_registry, "selected_role",
                        lambda: "888")
    monkeypatch.setattr(auto_shutdown.window_registry, "selected_hwnd",
                        lambda: 555)
    monkeypatch.setattr(auto_shutdown.game, "list_main_windows",
                        lambda: list(state["windows"]))
    monkeypatch.setattr(auto_shutdown.exit_game, "clear_shutdown_dialogs",
                        lambda win: (
                            order.append("dialogs"), (True, "无残留界面"))[1])
    monkeypatch.setattr(auto_shutdown.exit_game, "leave_teams_for_exit",
                        lambda win, progress=None: (
                            order.append("team"), (True, "已解散队伍"))[1])

    def _exit(win, progress=None, single_window=False):
        order.append(("exit", single_window))
        state["windows"].clear()
        return True, "游戏客户端已关闭"

    monkeypatch.setattr(auto_shutdown.exit_game, "exit_client", _exit)
    monkeypatch.setattr(auto_shutdown, "_run_shutdown_command",
                        lambda args: (commands.append(list(args)),
                                      (True, ""))[1])

    # 1) 关机操作：shutdown /s /t 0 + 倒计时结束态
    host = _Host()
    ctl = auto_shutdown.AutoShutdownController(
        tm, host=host, now_fn=lambda: clock["now"], sleep_fn=lambda s: None)
    ctl.COUNTDOWN_SECONDS = 0
    state["windows"][:] = [_Win(555), _Win(666)]
    res = ctl.update_config({"enabled": True, "action": "shutdown",
                             "trigger": "timer", "time": "23:30"})
    assert res["status"] == "success"
    timer_at = settings.load_auto_shutdown()["timer_at"]
    clock["now"] = timer_at + 1
    ctl._tick()
    assert order == ["dialogs", "team", ("exit", False)]
    assert commands == [["/s", "/t", "0"]]
    assert [e[0] for e in host.events] == ["shutdown_start"]
    assert ctl.get_state()["phase"] == "done"
    assert store[settings.AUTO_SHUTDOWN_KEY]["enabled"] is False
    assert store[settings.AUTO_SHUTDOWN_KEY]["timer_at"] is None

    # 2) 退出游戏操作：只处理当前绑定窗口（单窗口退出）、不执行系统关机命令
    order.clear()
    commands.clear()
    host2 = _Host()
    ctl2 = auto_shutdown.AutoShutdownController(
        tm, host=host2, now_fn=lambda: clock["now"], sleep_fn=lambda s: None)
    state["windows"][:] = [_Win(666), _Win(555)]
    res2 = ctl2.update_config({"enabled": True, "action": "exit_game",
                               "trigger": "timer", "time": "23:50"})
    assert res2["status"] == "success"
    clock["now"] = settings.load_auto_shutdown()["timer_at"] + 1
    ctl2._tick()
    assert order == ["dialogs", "team", ("exit", True)]
    assert commands == []
    st2 = ctl2.get_state()
    assert st2["phase"] == "idle" and st2["note"] == "已退出游戏"
    assert store[settings.AUTO_SHUTDOWN_KEY]["enabled"] is False


def test_cancel_armed_and_countdown_disarms(monkeypatch):
    """取消：已启用态仅解除；倒计时态 shutdown /a + 事件推送；均为解除武装。"""
    store = _patch_kv(monkeypatch)
    tm = _RunningTm(False)
    host = _Host()
    commands = []
    monkeypatch.setattr(auto_shutdown, "_run_shutdown_command",
                        lambda args: (commands.append(list(args)),
                                      (True, ""))[1])
    now = datetime(2026, 6, 1, 10, 0, 0).timestamp()
    settings.save_auto_shutdown(enabled=True, action="shutdown",
                                trigger="timer", time_str="23:30", now=now)
    ctl = auto_shutdown.AutoShutdownController(
        tm, host=host, now_fn=lambda: now, sleep_fn=lambda s: None)
    assert ctl.get_state()["phase"] == "armed"
    assert ctl.get_state()["can_cancel"] is True
    r0 = ctl.cancel()
    assert r0["status"] == "success" and commands == []
    assert r0["state"]["phase"] == "idle"
    # 取消不留“已取消”结果态：note 为空，状态文案回到未启用
    assert r0["state"]["note"] == ""
    assert r0["state"]["status_text"] == "未启用"
    assert store[settings.AUTO_SHUTDOWN_KEY]["enabled"] is False

    settings.save_auto_shutdown(enabled=True, action="shutdown",
                                trigger="timer", time_str="23:30", now=now)
    ctl._phase = "countdown"
    ctl._countdown_end = now + 60
    assert ctl.get_state()["can_cancel"] is True
    assert ctl.get_state()["countdown_left"] == 60
    res = ctl.cancel()
    assert res["status"] == "success"
    assert commands == [["/a"]]
    assert res["state"]["phase"] == "idle"
    assert res["state"]["can_cancel"] is False
    assert res["state"]["note"] == ""
    assert [e[0] for e in host.events] == ["shutdown_cancel"]
    assert ctl.cancel()["status"] == "error"


def test_graceful_decision_wubei_xiuluo_vs_other_tasks(monkeypatch):
    """五倍/修罗/种族比武：战斗/返程中优雅等待返程后退出；未开打立即强停；
    其他任务战斗中战后强停、非战斗立即强停。"""
    _patch_kv(monkeypatch)

    class _Win:
        def __init__(self, hwnd):
            self.hwnd = hwnd
            self.title = f"win{hwnd}"

    class _StopTm:
        def __init__(self, targets):
            self._targets = targets
            self.alive = {t["key"]: True for t in targets}
            self.stopped = []
            self.graceful = []

        def is_running(self, role=None):
            if role is None:
                return any(self.alive.values())
            return bool(self.alive.get(str(role), False))

        def running_targets(self):
            return [dict(t) for t in self._targets if self.alive.get(t["key"])]

        def stop(self, role_id=None, reason="manual"):
            if role_id is None:
                for k in self.alive:
                    self.alive[k] = False
            else:
                self.alive[str(role_id)] = False
            self.stopped.append((role_id, reason))

        def request_graceful_stop(self, role_id):
            self.graceful.append(str(role_id))
            self.alive[str(role_id)] = False  # 模拟本轮返程后任务自然退出
            return True

    targets = [
        {"key": "111", "role": "111", "hwnd": 101, "label": "A"},
        {"key": "222", "role": "222", "hwnd": 202, "label": "B"},
        {"key": "333", "role": "333", "hwnd": 303, "label": "C"},
        {"key": "444", "role": "444", "hwnd": 404, "label": "D"},
    ]
    wins = {101: _Win(101), 202: _Win(202), 303: _Win(303), 404: _Win(404)}
    statuses = {
        "111": {"task": "五倍", "phase": "战斗中 · 第 3 场"},  # 战斗/返程中 → 优雅
        "222": {"task": "客栈", "phase": ""},                 # 非战斗 → 立即
        "333": {"task": "五倍", "phase": ""},                 # 未开打 → 立即
        "444": {"task": "客栈", "phase": ""},                 # 战斗中 → 战后停
    }
    calls = {"404": 0}

    def _in_battle(win):
        hwnd = int(getattr(win, "hwnd", 0) or 0)
        if hwnd == 404:
            calls["404"] += 1
            return calls["404"] <= 4
        return False

    monkeypatch.setattr(auto_shutdown.battle, "is_in_battle", _in_battle)
    monkeypatch.setattr(auto_shutdown.game, "list_main_windows",
                        lambda: list(wins.values()))
    monkeypatch.setattr(auto_shutdown.debug_overlay, "read_runtime_status",
                        lambda role=None: statuses.get(str(role)))
    tm = _StopTm(targets)
    ctl = auto_shutdown.AutoShutdownController(
        tm, host=_Host(), now_fn=lambda: 1000.0, sleep_fn=lambda s: None)
    ctl._stop_tasks_for_shutdown("定时")
    assert tm.graceful == ["111"]
    stopped_keys = [k for k, _r in tm.stopped]
    assert "111" not in stopped_keys
    assert set(stopped_keys) == {"222", "333", "444"}
    assert all(reason == "shutdown" for _k, reason in tm.stopped)
    assert not any(tm.alive.values())
