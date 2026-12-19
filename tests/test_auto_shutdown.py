"""自动收尾（退出游戏 / 关机）：按窗口配置、应用到所有窗口、触发编排、取消与优雅停止。"""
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


def _patch_selection(monkeypatch, sel):
    monkeypatch.setattr(auto_shutdown.window_registry, "selected_role",
                        lambda: sel["role"])
    monkeypatch.setattr(auto_shutdown.window_registry, "selected_hwnd",
                        lambda: sel["hwnd"])
    monkeypatch.setattr(auto_shutdown.user_data, "current_role_id", lambda: "")
    monkeypatch.setattr(auto_shutdown.game, "bound_window_id", lambda: None)


def test_timer_save_future_only_and_rejects_past(monkeypatch):
    """按窗口保存：定时仅限今天更晚时刻（过期拒绝）；各窗口独立；退出游戏需
    目标身份且目标持久化；旧版单份配置迁移到当前角色。"""
    store = _patch_kv(monkeypatch)
    now = datetime(2026, 6, 1, 11, 0, 0).timestamp()
    rejected = settings.save_auto_shutdown(
        enabled=True, action="shutdown", trigger="timer",
        time_str="10:00", now=now, role="A")
    assert rejected["status"] == "error" and "已过" in rejected["msg"]
    assert settings.load_auto_shutdown_windows() == {}
    r1 = settings.save_auto_shutdown(
        enabled=True, action="shutdown", trigger="timer",
        time_str="23:30", now=now, role="A")
    assert r1["status"] == "success"
    assert abs((r1["timer_at"] - now) - (12 * 3600 + 30 * 60)) < 2
    a = settings.load_auto_shutdown("A")
    assert a["enabled"] is True and a["action"] == "shutdown"
    assert a["trigger"] == "timer" and a["time"] == "23:30"
    assert a["timer_at"] == r1["timer_at"]
    # B 窗口独立，不受 A 影响
    assert settings.load_auto_shutdown("B")["enabled"] is False
    r2 = settings.save_auto_shutdown(enabled=False, role="A")
    assert r2["status"] == "success" and r2["timer_at"] is None
    a = settings.load_auto_shutdown("A")
    assert a["enabled"] is False and a["time"] == "23:30"
    assert settings.save_auto_shutdown(trigger="bogus", role="A")["status"] == "error"
    assert settings.save_auto_shutdown(action="bogus", role="A")["status"] == "error"
    assert settings.save_auto_shutdown(time_str="25:99", role="A")["status"] == "error"
    # 退出游戏启用必须绑定目标窗口身份；目标随配置持久化、停用后清空
    r_bad = settings.save_auto_shutdown(
        enabled=True, action="exit_game", trigger="complete",
        time_str="00:00", now=now, role=settings.AUTO_SHUTDOWN_GLOBAL_ROLE)
    assert r_bad["status"] == "error" and "窗口" in r_bad["msg"]
    r3 = settings.save_auto_shutdown(
        enabled=True, action="exit_game", trigger="complete",
        time_str="00:00", now=now, target_role="B",
        target_label="角色乙", target_hwnd=456, label="角色乙", role="B")
    assert r3["status"] == "success" and r3["timer_at"] is None
    b = settings.load_auto_shutdown("B")
    assert b["action"] == "exit_game" and b["trigger"] == "complete"
    assert b["target_role"] == "B" and b["target_label"] == "角色乙"
    assert b["target_hwnd"] == 456 and b["label"] == "角色乙"
    assert settings.load_auto_shutdown("A")["action"] == "shutdown"
    settings.save_auto_shutdown(enabled=False, role="B")
    b = settings.load_auto_shutdown("B")
    assert b["target_role"] == "" and b["target_hwnd"] == 0
    # 旧版单份配置（auto_shutdown 单 dict）迁移到当前角色
    store.clear()
    store[settings.AUTO_SHUTDOWN_LEGACY_KEY] = {
        "enabled": True, "action": "shutdown", "trigger": "complete",
        "time": "22:00", "timer_at": None}
    monkeypatch.setattr(settings.user_data, "current_role_id", lambda: "C")
    migrated = settings.load_auto_shutdown_windows()
    assert "C" in migrated and migrated["C"]["time"] == "22:00"
    assert settings.AUTO_SHUTDOWN_KEY in store


def test_completion_trigger_per_window_and_shutdown_global(monkeypatch):
    """任务完成触发：退出游戏按窗口独立（切到 B 仍可设置 B；A 结束只退出 A）；
    应用到所有窗口=每个窗口各自配置；关机全局：A 未运行任务时 B 自然结束即
    触发，含手动停止不触发。"""
    _patch_kv(monkeypatch)
    sel = {"role": "A", "hwnd": 1000}
    _patch_selection(monkeypatch, sel)
    tm = _RunningTm(False)
    reasons = []
    ctl = auto_shutdown.AutoShutdownController(
        tm, host=None, now_fn=lambda: 1_000_000.0)

    def _fake_run(reason, only_bound=False, role=None):
        reasons.append((reason, only_bound, role))
        with ctl._lock:
            if only_bound:
                ctl._rt(role)["phase"] = None
                ctl._notes[role] = "已退出游戏"
            else:
                ctl._global["phase"] = "idle"

    monkeypatch.setattr(ctl, "_run_shutdown", _fake_run)

    # 1) A 启用退出游戏后切到 B：A 的配置保留，B 仍可独立设置
    res = ctl.update_config({"enabled": True, "action": "exit_game",
                             "trigger": "complete", "time": "23:30"})
    assert res["status"] == "success"
    assert res["state"]["phase"] == "armed"
    assert res["state"]["target_role"] == "A"
    sel.update(role="B", hwnd=2000)
    b_state = ctl.get_state()
    assert b_state["phase"] == "idle" and b_state["enabled"] is False
    assert [o["role"] for o in b_state["other_armed"]] == ["A"]
    res_b = ctl.update_config({"enabled": True, "action": "exit_game",
                               "trigger": "complete", "time": "23:30"})
    assert res_b["status"] == "success" and res_b["state"]["phase"] == "armed"
    tm.running = True
    ctl.on_worker_exit("A", "A", "natural", 1000)
    ctl._tick()
    assert reasons == [("任务完成", True, "A")]
    assert ctl.get_state("B")["phase"] == "armed"  # B 不受 A 影响
    ctl.on_worker_exit("B", "B", "natural", 2000)
    ctl._tick()
    assert reasons[-1] == ("任务完成", True, "B")
    tm.running = False

    # 2) 应用到所有窗口：把同一配置写到所有参与窗口（各窗口独立持有）
    sel.update(role="A", hwnd=1000)
    monkeypatch.setattr(ctl, "_apply_targets", lambda: [
        {"role": "A", "label": "甲", "hwnd": 1000},
        {"role": "B", "label": "乙", "hwnd": 2000}])
    res_all = ctl.update_config({"enabled": True, "action": "exit_game",
                                 "trigger": "complete", "time": "23:30",
                                 "apply_all": True})
    assert res_all["status"] == "success"
    assert res_all["state"]["phase"] == "armed"
    assert ctl.get_state("B")["phase"] == "armed"
    reasons.clear()
    tm.running = True
    ctl.on_worker_exit("B", "B", "natural", 2000)  # B 先结束：只退出 B
    ctl._tick()
    assert reasons == [("任务完成", True, "B")]
    assert ctl.get_state("A")["phase"] == "armed"
    ctl.on_worker_exit("A", "A", "manual", 1000)  # A 手动停止不触发
    ctl._tick()
    assert reasons == [("任务完成", True, "B")]
    ctl.on_worker_exit("A", "A", "natural", 1000)
    ctl._tick()
    assert reasons[-1] == ("任务完成", True, "A")
    tm.running = False

    # 3) 关机全局：A 窗口没有运行任务，B 设置任务完成关机 → B 自然结束即触发
    sel.update(role="B", hwnd=2000)
    res_sd = ctl.update_config({"enabled": True, "action": "shutdown",
                                "trigger": "complete", "time": "23:30"})
    assert res_sd["status"] == "success"
    reasons.clear()
    tm.running = False  # B 结束后无任务在运行（A 本来就空闲）
    ctl.on_worker_exit("B", "B", "natural", 2000)
    ctl._tick()
    assert reasons == [("任务完成", False, None)]
    assert reasons and settings.load_auto_shutdown("B")["enabled"] is False

    # 含手动停止的一批不触发
    reasons.clear()
    ctl.update_config({"enabled": True, "action": "shutdown",
                       "trigger": "complete", "time": "23:30"})
    tm.running = False
    ctl.on_worker_exit("B", "B", "manual", 2000)
    ctl._tick()
    assert reasons == []

    # 关机是全局操作：apply_all 不会把关机配置复制到其他窗口
    sel.update(role="A", hwnd=1000)
    assert ctl.update_config({"enabled": True, "action": "exit_game",
                              "trigger": "complete",
                              "time": "23:30"})["status"] == "success"
    sel.update(role="B", hwnd=2000)
    assert ctl.update_config({"enabled": True, "action": "shutdown",
                              "trigger": "complete", "time": "23:30",
                              "apply_all": True})["status"] == "success"
    assert settings.load_auto_shutdown("A")["enabled"] is True
    assert settings.load_auto_shutdown("A")["action"] == "exit_game"


def test_timer_trigger_runs_prep_in_order_for_both_actions(monkeypatch):
    """定时触发：清理对话框 → 解散队伍 → 退游戏；关机操作再执行 shutdown
    命令；退出游戏操作只处理配置所属窗口且不关机、切到其他窗口不改变目标；
    触发即解除本次武装。"""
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

    sel = {"role": "888", "hwnd": 555}
    _patch_selection(monkeypatch, sel)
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
    timer_at = settings.load_auto_shutdown("888")["timer_at"]
    clock["now"] = timer_at + 1
    ctl._tick()
    assert order == ["dialogs", "team", ("exit", False)]
    assert commands == [["/s", "/t", "0"]]
    assert [e[0] for e in host.events] == ["shutdown_start"]
    assert ctl.get_state()["phase"] == "done"
    assert store[settings.AUTO_SHUTDOWN_KEY]["888"]["enabled"] is False
    assert store[settings.AUTO_SHUTDOWN_KEY]["888"]["timer_at"] is None

    # 2) 退出游戏操作：只处理配置所属窗口（单窗口退出）、不执行系统关机
    #    命令；启用后切换选中窗口也不改变目标
    order.clear()
    commands.clear()
    host2 = _Host()
    ctl2 = auto_shutdown.AutoShutdownController(
        tm, host=host2, now_fn=lambda: clock["now"], sleep_fn=lambda s: None)
    state["windows"][:] = [_Win(666), _Win(555)]
    sel.update(role="888", hwnd=555)
    res2 = ctl2.update_config({"enabled": True, "action": "exit_game",
                               "trigger": "timer", "time": "23:50"})
    assert res2["status"] == "success"
    sel.update(role="999", hwnd=666)  # 启用后切到另一窗口
    clock["now"] = settings.load_auto_shutdown("888")["timer_at"] + 1
    ctl2._tick()
    assert order == ["dialogs", "team", ("exit", True)]
    assert commands == []
    st_a = ctl2.get_state("888")
    assert st_a["phase"] == "idle" and st_a["note"] == "已退出游戏"
    assert ctl2.get_state("999")["phase"] == "idle"
    assert store[settings.AUTO_SHUTDOWN_KEY]["888"]["enabled"] is False


def test_cancel_armed_and_countdown_disarms(monkeypatch):
    """取消：已启用态只解除当前窗口（其他窗口配置保留）；倒计时态
    shutdown /a + 事件推送并解除全部窗口配置。"""
    store = _patch_kv(monkeypatch)
    sel = {"role": "A", "hwnd": 1000}
    _patch_selection(monkeypatch, sel)
    tm = _RunningTm(False)
    host = _Host()
    commands = []
    monkeypatch.setattr(auto_shutdown, "_run_shutdown_command",
                        lambda args: (commands.append(list(args)),
                                      (True, ""))[1])
    now = datetime(2026, 8, 1, 10, 0, 0).timestamp()
    ctl = auto_shutdown.AutoShutdownController(
        tm, host=host, now_fn=lambda: now, sleep_fn=lambda s: None)
    assert ctl.cancel()["status"] == "error"
    # A、B 各自武装；在 B 取消只解除 B，A 保留
    assert ctl.update_config({"enabled": True, "action": "shutdown",
                              "trigger": "timer", "time": "23:30"}
                             )["status"] == "success"
    sel.update(role="B", hwnd=2000)
    assert ctl.update_config({"enabled": True, "action": "exit_game",
                              "trigger": "complete", "time": "23:30"}
                             )["status"] == "success"
    r_b = ctl.cancel()
    assert r_b["status"] == "success" and r_b["state"]["phase"] == "idle"
    assert settings.load_auto_shutdown("B")["enabled"] is False
    assert settings.load_auto_shutdown("A")["enabled"] is True
    sel.update(role="A", hwnd=1000)
    r_a = ctl.cancel()
    assert r_a["status"] == "success" and r_a["state"]["phase"] == "idle"
    assert r_a["state"]["note"] == ""
    assert r_a["state"]["status_text"] == "未启用"
    assert settings.load_auto_shutdown("A")["enabled"] is False
    assert commands == []
    # 倒计时态：任意窗口取消关机 → shutdown /a + 事件 + 解除全部开启配置
    settings.save_auto_shutdown(enabled=True, action="shutdown",
                                trigger="timer", time_str="23:30", now=now,
                                role="A")
    settings.save_auto_shutdown(enabled=True, action="exit_game",
                                trigger="complete", time_str="23:30", now=now,
                                target_role="B", target_hwnd=2000, role="B")
    ctl._reload_windows_locked()
    ctl._global.update({"phase": "countdown", "countdown_end": now + 60,
                        "cfg": {"enabled": True, "action": "shutdown",
                                "trigger": "timer", "time": "23:30"}})
    sel.update(role="B", hwnd=2000)
    st = ctl.get_state()
    assert st["phase"] == "countdown" and st["can_cancel"] is True
    assert st["countdown_left"] == 60
    res = ctl.cancel()
    assert res["status"] == "success" and res["state"]["phase"] == "idle"
    assert commands == [["/a"]]
    assert [e[0] for e in host.events] == ["shutdown_cancel"]
    assert settings.load_auto_shutdown("A")["enabled"] is False
    assert settings.load_auto_shutdown("B")["enabled"] is False
    assert store[settings.AUTO_SHUTDOWN_KEY]["A"]["enabled"] is False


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
