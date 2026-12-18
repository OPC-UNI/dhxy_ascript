# -*- coding: utf-8 -*-
"""自动收尾：退出游戏 / 关机（定时或任务完成触发，一次性）。

操作（全局配置 config.json，不进配置方案；一次只武装一个操作，触发或显式
取消后自动解除）：
- exit_game：停止当前绑定窗口的任务并执行关机前置后关闭该窗口的游戏客户端，
  不关闭电脑；触发判定也只看该窗口（其他窗口不受影响）。
- shutdown：全局操作——停止全部窗口任务、执行关机前置并退出所有游戏客户端后，
  经 60 秒倒计时关闭电脑。

触发方式：
- 定时（timer）：今天晚于当前时间的绝对时刻 HH:MM（过期时刻保存直接拒绝，
  不滚到明天）；timer_at 跨重启保留，程序未运行期间错过的定时启动时解除。
- 任务完成（complete）：退出游戏操作只看当前绑定窗口的任务——该窗口任务
  自然退出即触发；关机操作为全局——所有正在运行的窗口任务都自然退出才触发
  （TaskManager worker 结束通知：自然退出 / 异常退出计入，手动停止 /
  窗口关闭 / 最小化不算；启用时没有任务在运行不会凭空触发，启用时已有
  任务在跑的自然结束算数）。

关机前置（详见 docs/adr/0001、docs/adr/0002）：
- 定时触发时停止所有窗口任务：
  * 五倍/修罗/种族比武：探测到战斗中或本轮返程中 → 发协作式优雅停止
    请求（任务在本轮返程/收尾完成后自然退出），总等待上限 10 分钟，
    超时强杀；未开打阶段（领取/跟踪等）立即强停。
  * 其他任务：「战斗中」最多等 5 分钟战后强停（4 轮询 2s 窗口确认战斗
    结束，同战斗线程结束校准资产）；非战斗立即强停。
- 持 ControlWindow._game_op_lock（与 /exitgame、/disband、/shout 互斥）：
  逐游戏主窗口 清残留对话框（含选项对话框白名单选择）→ 逐已登录 Tab
  解散/离开队伍 → 退出游戏客户端；退出失败再清理重试一次；仍有关不掉的
  客户端则强杀游戏进程兜底。
- 任何一步失败只记 WARN 并继续；即使关游戏失败也照常关机（记 ERROR +
  事件推送）。
- 关机操作在 `shutdown /s /t 60` 后进入 60 秒倒计时：面板显示倒计时与
  「取消关机」按钮（`shutdown /a`，本次解除，需重新启用）；只认显式取消。
  取消不留“已取消”结果态（不写 note，直接回到未启用），面板在配置弹窗内
  给一行操作确认。
- 消息服务事件推送：「开始执行关机前置」/「开始执行退出游戏」「已取消关机」
  （不新增指令）。
"""
import subprocess
import threading
import time

from ..core import app_utils, debug_overlay, user_data
from ..core import settings as settings_module
from ..device import battle, exit_game, game
from . import window_registry


def _run_shutdown_command(args):
    """执行 Windows shutdown 命令；返回 (是否成功, 错误描述)。"""
    try:
        proc = subprocess.run(
            ["shutdown"] + list(args), capture_output=True, text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:  # noqa: BLE001 —— 命令执行失败只记录
        return False, f"{type(e).__name__}: {e}"
    if proc.returncode == 0:
        return True, ""
    detail = (proc.stderr or proc.stdout or "").strip()
    return False, detail or f"exitcode={proc.returncode}"


class AutoShutdownController:
    """自动收尾编排器（主进程内后台线程，daemon）。"""

    COUNTDOWN_SECONDS = 60
    BATTLE_WAIT_SECONDS = 300.0     # 其他任务战斗中：最多等 5 分钟
    GRACEFUL_WAIT_SECONDS = 600.0   # 五倍/修罗/种族比武返程后停止：最多等 10 分钟
    GRACEFUL_TASK_MODES = ("五倍", "修罗", "种族比武")
    TICK_INTERVAL = 0.5
    SETTLE_SECONDS = 4.0            # 五倍/修罗/种族比武探测战斗或返程的观察窗
    SETTLE_POLL = 0.5
    BATTLE_POLL = 0.5
    BATTLE_END_POLLS = 4            # 非战斗帧连续确认数（0.5s×4=2s，同战斗线程校准）
    PREP_LOCK_TIMEOUT = 120.0
    MISSED_TIMER_GRACE = 60.0       # 程序未运行期间错过的定时在此窗口内补触发
    KILL_WAIT_SECONDS = 5.0

    def __init__(self, tm, host=None, now_fn=None, sleep_fn=None):
        self._tm = tm
        self._host = host
        self._now = now_fn or time.time
        self._sleep = sleep_fn or time.sleep
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._cfg = settings_module.load_auto_shutdown()
        self._phase = "armed" if self._cfg.get("enabled") else "idle"
        self._note = ""
        self._trigger_reason = ""
        self._action = self._cfg.get("action", "shutdown")
        self._pending_trigger = None
        self._seen_running = False
        self._batch_outcomes = []
        self._countdown_end = 0.0

    # ---- 生命周期 ----

    def start(self):
        """启动后台线程：加载配置、处理过期定时、进入武装态。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            cfg = settings_module.load_auto_shutdown()
            self._cfg = cfg
            now = self._now()
            expired = False
            if cfg.get("enabled") and cfg.get("trigger") == "timer":
                timer_at = cfg.get("timer_at")
                if timer_at is None:
                    res = settings_module.save_auto_shutdown(
                        enabled=True, action=cfg["action"],
                        trigger=cfg["trigger"], time_str=cfg["time"], now=now)
                    if res.get("status") == "success":
                        self._cfg = settings_module.load_auto_shutdown()
                        cfg = self._cfg
                        timer_at = cfg.get("timer_at")
                    else:
                        expired = True
                if timer_at is not None and now - timer_at > self.MISSED_TIMER_GRACE:
                    expired = True
            if expired:
                settings_module.save_auto_shutdown(enabled=False)
                self._cfg = settings_module.load_auto_shutdown()
                self._phase = "idle"
                self._note = "定时时刻在程序未运行期间已过，本次定时已解除"
                self._log("定时时刻在程序未运行期间已过，本次自动收尾已解除"
                          "（请重新启用）", "WARN")
            else:
                self._phase = "armed" if self._cfg.get("enabled") else "idle"
                self._seen_running = (bool(self._tm.is_running())
                                      if self._phase == "armed" else False)
            self._batch_outcomes = []
            self._pending_trigger = None
            self._thread = threading.Thread(target=self._run_loop, daemon=True,
                                            name="auto-shutdown")
            self._thread.start()

    def stop(self):
        """停止后台线程（应用退出时调用；不取消已发起的系统关机）。"""
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive() \
                and thread is not threading.current_thread():
            thread.join(timeout=1.5)

    def _run_loop(self):
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception as e:  # noqa: BLE001 —— 后台线程不得因异常退出
                self._log(f"后台节拍异常：{type(e).__name__}: {e}", "WARN")
            self._wake.wait(self.TICK_INTERVAL)
            self._wake.clear()

    # ---- 对外状态 / 配置接口（ControlWindow API 转调） ----

    def get_state(self):
        with self._lock:
            cfg = self._cfg
            phase = self._phase
            now = self._now()
            left = 0
            if phase == "countdown":
                left = max(0, int(round(self._countdown_end - now)))
            note = self._note
            trigger = cfg.get("trigger", "complete")
            action = cfg.get("action", "shutdown")
            if phase == "idle":
                status = note or "未启用"
            elif phase == "armed":
                status = "已启用：" + self._describe_cfg(cfg)
            elif phase == "prep":
                if self._action == "exit_game":
                    status = f"正在执行退出游戏（{self._trigger_reason or '自动收尾'}）…"
                else:
                    status = f"正在执行关机前置（{self._trigger_reason or '自动收尾'}）…"
            elif phase == "countdown":
                status = f"关机倒计时 {left} 秒，电脑即将关闭"
            elif phase == "done":
                status = note or "关机倒计时结束，电脑即将关闭"
            else:
                status = note or ""
            return {
                "enabled": bool(cfg.get("enabled")),
                "action": action,
                "trigger": trigger,
                "time": cfg.get("time", ""),
                "timer_at": cfg.get("timer_at"),
                "phase": phase,
                "status_text": status,
                "countdown_left": left,
                "can_cancel": phase in ("armed", "countdown"),
                "note": note,
            }

    def update_config(self, patch=None):
        """页面保存配置（enabled / action / trigger / time 的完整或部分字段）。"""
        if not isinstance(patch, dict):
            return {"status": "error", "msg": "参数无效"}
        with self._lock:
            if self._phase in ("prep", "countdown", "done"):
                return {"status": "error",
                        "msg": "自动收尾执行中，无法修改设置"}
            result = settings_module.save_auto_shutdown(
                enabled=patch.get("enabled"),
                action=patch.get("action"),
                trigger=patch.get("trigger"),
                time_str=patch.get("time"),
                now=self._now())
            if result.get("status") != "success":
                return result
            self._cfg = settings_module.load_auto_shutdown()
            self._batch_outcomes = []
            self._pending_trigger = None
            if self._cfg.get("enabled"):
                self._phase = "armed"
                self._action = self._cfg.get("action", "shutdown")
                self._seen_running = bool(self._tm.is_running())
            else:
                self._phase = "idle"
                self._seen_running = False
            self._note = ""
            enabled_now = bool(self._cfg.get("enabled"))
            describe = self._describe_cfg(self._cfg)
        if enabled_now:
            self._log(f"已启用：{describe}", "SYS")
        else:
            self._log("已关闭自动收尾", "SYS")
        self._wake.set()
        return {"status": "success", "state": self.get_state()}

    def cancel(self):
        """取消已武装的自动收尾或进行中的关机倒计时：解除本次（需重新启用）。

        倒计时态先 `shutdown /a` 中止系统关机并推送「已取消关机」事件；
        武装态仅解除本次自动收尾并记日志。
        """
        abort_shutdown = False
        with self._lock:
            if self._phase == "countdown":
                abort_shutdown = True
                msg_text = "已取消关机"
            elif self._phase == "armed":
                msg_text = "已取消自动收尾"
            else:
                return {"status": "error", "msg": "当前没有可取消的自动收尾"}
            self._phase = "idle"
            # 取消不留“已取消”结果态：直接回落到未启用（弹窗内在配置表单上给一行确认）
            self._note = ""
            # 触发时已解除；这里再持久化一次幂等兜底，确保取消后必须重新启用
            try:
                settings_module.save_auto_shutdown(enabled=False)
                self._cfg = settings_module.load_auto_shutdown()
            except Exception:
                pass
        if abort_shutdown:
            ok, msg = _run_shutdown_command(["/a"])
            if ok:
                self._log("已取消关机（本次自动收尾已解除，需重新启用）", "SYS")
            else:
                self._log(f"已取消关机（shutdown /a 返回异常：{msg}）", "WARN")
            self._emit_event("shutdown_cancel", "已取消关机", "")
        else:
            self._log("已取消自动收尾", "SYS")
        self._wake.set()
        return {"status": "success", "msg": msg_text,
                "state": self.get_state()}

    # ---- 任务完成触发：TaskManager worker 结束回调 ----

    def on_worker_exit(self, key, role, outcome, hwnd=0):
        """worker 结束通知（在 TaskManager 监听线程调用，只更新判定状态）。

        退出游戏操作只看当前绑定窗口的 worker；关机操作看全部运行窗口。
        """
        should_wake = False
        warn_crash = outcome == "crash"
        no_trigger = None
        with self._lock:
            if self._phase != "armed":
                return
            cfg = self._cfg
            if not cfg.get("enabled") or cfg.get("trigger") != "complete":
                return
            action = cfg.get("action", "shutdown")
            if action == "exit_game":
                target = {"key": key, "role": role, "hwnd": hwnd}
                if not self._target_matches_bound(target, self._bound_window()):
                    return
                self._seen_running = True
                if outcome in ("natural", "crash"):
                    self._pending_trigger = "complete"
                    should_wake = True
                else:
                    no_trigger = [outcome]
            else:
                # 关机是全局操作：所有运行窗口都自然结束才触发
                self._seen_running = True
                self._batch_outcomes.append(outcome)
                if not self._tm.is_running():
                    outcomes = self._batch_outcomes
                    self._batch_outcomes = []
                    if outcomes and all(o in ("natural", "crash")
                                        for o in outcomes):
                        self._pending_trigger = "complete"
                        should_wake = True
                    else:
                        no_trigger = list(outcomes)
        if warn_crash:
            self._log("有窗口任务异常退出（exitcode≠0），按已结束计入", "WARN")
        if should_wake:
            self._wake.set()
        elif no_trigger is not None:
            self._log(f"任务已结束但含非自然退出（{no_trigger}），"
                      f"不触发任务完成自动收尾", "SYS")

    # ---- 后台节拍 ----

    def _tick(self):
        run_reason = None
        with self._lock:
            if self._phase != "armed":
                return
            cfg = self._cfg
            if not cfg.get("enabled"):
                return
            trigger = cfg.get("trigger", "")
            if trigger == "complete":
                if cfg.get("action") == "exit_game":
                    if self._bound_worker_running():
                        self._seen_running = True
                elif self._tm.is_running():
                    self._seen_running = True
            if self._pending_trigger:
                self._pending_trigger = None
                self._action = cfg.get("action", "shutdown")
                self._phase = "prep"
                self._trigger_reason = "任务完成"
                self._disarm_locked()
                run_reason = "任务完成"
            else:
                timer_at = cfg.get("timer_at")
                if trigger == "timer" and timer_at is not None \
                        and self._now() >= timer_at:
                    self._action = cfg.get("action", "shutdown")
                    self._phase = "prep"
                    self._trigger_reason = "定时"
                    self._disarm_locked()
                    run_reason = "定时"
        if run_reason:
            self._run_shutdown(run_reason)

    def _disarm_locked(self):
        """触发即解除本次自动收尾（持久化 enabled=False）。"""
        try:
            settings_module.save_auto_shutdown(enabled=False)
        except Exception as e:  # noqa: BLE001
            self._log(f"解除自动收尾开关失败：{e}", "WARN")
        try:
            self._cfg = settings_module.load_auto_shutdown()
        except Exception:
            pass

    # ---- 关机主流程 ----

    def _run_shutdown(self, reason):
        action = self._action or "shutdown"
        only_bound = action == "exit_game"
        action_label = "退出游戏（当前窗口）" if only_bound else "关机"
        self._log(f"已触发自动收尾（{reason} · {action_label}），开始执行前置处理",
                  "SYS")
        event_title = ("开始执行退出游戏" if only_bound
                       else "开始执行关机前置")
        self._emit_event("shutdown_start", event_title,
                         f"触发方式：{reason}；操作：{action_label}")
        with self._lock:
            self._trigger_reason = reason
            self._action = action
        try:
            self._stop_tasks_for_shutdown(reason, only_bound=only_bound)
            lock = getattr(self._host, "_game_op_lock", None) \
                if self._host is not None else None
            acquired = True
            if lock is not None:
                acquired = bool(lock.acquire(timeout=self.PREP_LOCK_TIMEOUT))
                if not acquired:
                    self._log("等待游戏操作锁超时，继续执行收尾前置", "WARN")
            try:
                game_ok = self._prep_game_windows(only_bound=only_bound)
            finally:
                if lock is not None and acquired:
                    try:
                        lock.release()
                    except Exception:
                        pass
            if only_bound:
                note = ("已退出游戏" if game_ok
                        else "退出游戏未完全成功（当前窗口仍未关闭）")
                with self._lock:
                    self._phase = "idle"
                    self._note = note
                self._log(note, "SYS" if game_ok else "WARN")
                return
            ok, msg = _run_shutdown_command(
                ["/s", "/t", str(int(self.COUNTDOWN_SECONDS))])
            if not ok:
                self._log(f"执行系统关机命令失败：{msg}", "ERROR")
                with self._lock:
                    self._phase = "idle"
                    self._note = "关机命令执行失败"
                return
            with self._lock:
                self._phase = "countdown"
                self._countdown_end = self._now() + self.COUNTDOWN_SECONDS
            self._log(f"关机前置完成，已发起系统关机（{int(self.COUNTDOWN_SECONDS)} "
                      f"秒倒计时，可在面板取消）", "SYS")
            while not self._stop.is_set():
                with self._lock:
                    if self._phase != "countdown":
                        return
                    left = self._countdown_end - self._now()
                if left <= 0:
                    break
                self._stop.wait(min(0.25, max(0.05, left)))
            if self._stop.is_set():
                return
            with self._lock:
                if self._phase != "countdown":
                    return
                self._phase = "done"
                self._note = "关机倒计时结束，电脑即将关闭"
            self._log("关机倒计时结束，电脑即将关闭", "SYS")
        except Exception as e:  # noqa: BLE001 —— 编排异常不得让线程崩掉
            self._log(f"收尾前置异常：{type(e).__name__}: {e}", "ERROR")
            with self._lock:
                if self._phase == "prep":
                    self._phase = "idle"
                    self._note = f"收尾前置异常：{type(e).__name__}"

    # ---- 停止任务（定时触发的等待规则） ----

    def _poll_battle(self, win):
        if win is None:
            return False
        try:
            return bool(battle.is_in_battle(win))
        except Exception:
            return False

    def _observe_battle(self, win, polls=3, interval=0.4):
        """连续采样判断是否处于战斗（连续 2 帧命中即确认）。"""
        if win is None:
            return False
        streak = 0
        for idx in range(max(1, polls)):
            if self._poll_battle(win):
                streak += 1
                if streak >= 2:
                    return True
            else:
                streak = 0
            if idx < polls - 1:
                self._sleep(interval)
        return False

    @staticmethod
    def _graceful_phase_match(phase):
        phase = str(phase or "")
        return phase == "返程" or phase.startswith("战斗中")

    def _probe_graceful_state(self, win, role, phase):
        """五倍/修罗/种族比武：探测当前是否战斗中/本轮返程中（需等待本轮
        走完返程）。运行状态文件（2s 节拍）表明战斗/返程直接命中；否则
        在观察窗内采样帧与状态文件（覆盖刚结束战斗到写入返程的间隙）。"""
        if self._graceful_phase_match(phase):
            return True
        deadline = self._now() + self.SETTLE_SECONDS
        max_rounds = int(self.SETTLE_SECONDS / max(0.05, self.SETTLE_POLL)) + 1
        streak = 0
        for _ in range(max_rounds):
            try:
                status = debug_overlay.read_runtime_status(role) or {}
            except Exception:
                status = {}
            if self._graceful_phase_match(status.get("phase")):
                return True
            if win is not None and self._poll_battle(win):
                streak += 1
                if streak >= 2:
                    return True
            else:
                streak = 0
            if self._now() >= deadline:
                return False
            self._sleep(self.SETTLE_POLL)
        return False

    # ---- 当前绑定窗口（退出游戏操作只作用于该窗口） ----

    def _bound_window(self):
        """当前绑定/选中窗口：role（角色 ID）+ hwnd（句柄），未知为 None/0。"""
        role = None
        hwnd = 0
        try:
            role = window_registry.selected_role()
            hwnd = int(window_registry.selected_hwnd() or 0)
        except Exception:
            role, hwnd = None, 0
        if not role:
            try:
                role = user_data.current_role_id()
            except Exception:
                role = None
        if not hwnd:
            try:
                raw = game.bound_window_id()
                if isinstance(raw, dict):
                    hwnd = int(raw.get("hwnd") or 0)
            except Exception:
                hwnd = 0
        return {"role": str(role) if role else None, "hwnd": hwnd}

    @staticmethod
    def _matches_bound(key, role, bound):
        """worker 的 key/role 是否属于绑定窗口；绑定角色未知时不过滤。"""
        brole = bound.get("role") if bound else None
        if not brole:
            return True
        return str(role or "") == brole or str(key or "") == brole

    def _target_matches_bound(self, target, bound):
        if self._matches_bound(target.get("key"), target.get("role"), bound):
            return True
        bhwnd = int((bound or {}).get("hwnd") or 0)
        thwnd = int(target.get("hwnd") or 0)
        return bool(bhwnd and thwnd and bhwnd == thwnd)

    def _bound_worker_running(self):
        try:
            targets = list(self._tm.running_targets())
        except Exception:
            return bool(self._tm.is_running())
        if not targets:
            return False
        bound = self._bound_window()
        if not bound.get("role") and not bound.get("hwnd"):
            return True
        return any(self._target_matches_bound(t, bound) for t in targets)

    def _find_bound_window_obj(self, wins):
        """从主窗口列表中定位当前绑定窗口对象；定位不到返回 None。"""
        bound = self._bound_window()
        hwnd = int(bound.get("hwnd") or 0)
        role = bound.get("role")
        if hwnd:
            for w in wins:
                if int(getattr(w, "hwnd", 0) or 0) == hwnd:
                    return w
        if role:
            for w in wins:
                try:
                    if str(game.window_role_id(w) or "") == role:
                        return w
                except Exception:
                    continue
            for w in wins:
                if role in str(getattr(w, "title", "") or ""):
                    return w
        try:
            current = game.find_main_window()
        except Exception:
            current = None
        if current is not None:
            chwnd = int(getattr(current, "hwnd", 0) or 0)
            for w in wins:
                if not chwnd or int(getattr(w, "hwnd", 0) or 0) == chwnd:
                    return w
        return wins[0] if len(wins) == 1 else None

    @staticmethod
    def _same_window(w, target):
        th = int(getattr(target, "hwnd", 0) or 0)
        if th:
            return int(getattr(w, "hwnd", 0) or 0) == th
        return (str(getattr(w, "title", "") or "")
                == str(getattr(target, "title", "") or ""))

    def _stop_tasks_for_shutdown(self, reason, only_bound=False):
        tm = self._tm
        if not tm.is_running():
            return
        try:
            targets = list(tm.running_targets())
        except Exception:
            targets = []
        if only_bound:
            bound = self._bound_window()
            targets = [t for t in targets
                       if self._target_matches_bound(t, bound)]
            if not targets:
                return
        elif not targets:
            tm.stop(reason="shutdown")
            return
        wins = {}
        try:
            for w in self._list_main_windows():
                wins[int(getattr(w, "hwnd", 0) or 0)] = w
        except Exception:
            wins = {}
        pending = []
        for target in targets:
            key = target.get("key")
            role = target.get("role")
            label = target.get("label") or target.get("title") or key
            win = wins.get(int(target.get("hwnd") or 0)) \
                if target.get("hwnd") else None
            try:
                status = debug_overlay.read_runtime_status(role) or {}
            except Exception:
                status = {}
            mode = str(status.get("task") or "")
            phase = str(status.get("phase") or "")
            if mode in self.GRACEFUL_TASK_MODES \
                    and self._probe_graceful_state(win, role, phase):
                sent = False
                try:
                    sent = bool(tm.request_graceful_stop(key))
                except Exception:
                    sent = False
                if sent:
                    self._log(f"{label}：{mode} 战斗/返程中 → 等本轮返程完成后"
                              f"停止（最多 {int(self.GRACEFUL_WAIT_SECONDS // 60)} 分钟）", "SYS")
                    pending.append({"key": key, "label": label, "win": win,
                                    "kind": "graceful",
                                    "deadline": self._now() + self.GRACEFUL_WAIT_SECONDS,
                                    "out_polls": 0})
                    continue
            if mode not in self.GRACEFUL_TASK_MODES and self._observe_battle(win):
                self._log(f"{label}：{mode or '任务'} 战斗中 → 等战斗结束后再停"
                          f"（最多 {int(self.BATTLE_WAIT_SECONDS // 60)} 分钟）", "SYS")
                pending.append({"key": key, "label": label, "win": win,
                                "kind": "battle_wait",
                                "deadline": self._now() + self.BATTLE_WAIT_SECONDS,
                                "out_polls": 0})
                continue
            self._log(f"{label}：{mode or '任务'} 非战斗/非返程 → 立即停止任务", "SYS")
            try:
                tm.stop(key, reason="shutdown")
            except Exception as e:  # noqa: BLE001
                self._log(f"{label}：停止任务异常 {e}", "WARN")
        while pending and not self._stop.is_set():
            for item in list(pending):
                key = item["key"]
                try:
                    alive = bool(tm.is_running(key))
                except Exception:
                    alive = False
                if not alive:
                    self._log(f"{item['label']}：任务已停止", "SYS")
                    pending.remove(item)
                    continue
                if self._now() >= item["deadline"]:
                    self._log(f"{item['label']}：等待超时，强制停止任务", "WARN")
                    try:
                        tm.stop(key, reason="shutdown")
                    except Exception as e:  # noqa: BLE001
                        self._log(f"{item['label']}：强制停止异常 {e}", "WARN")
                    pending.remove(item)
                    continue
                if item["kind"] == "battle_wait":
                    if self._poll_battle(item["win"]):
                        item["out_polls"] = 0
                    else:
                        item["out_polls"] += 1
                        if item["out_polls"] >= self.BATTLE_END_POLLS:
                            self._log(f"{item['label']}：战斗已结束，停止任务", "SYS")
                            try:
                                tm.stop(key, reason="shutdown")
                            except Exception as e:  # noqa: BLE001
                                self._log(f"{item['label']}：停止任务异常 {e}", "WARN")
                            pending.remove(item)
            if pending and not self._stop.is_set():
                self._sleep(self.BATTLE_POLL)
        if self._stop.is_set() or only_bound:
            return
        try:
            if tm.is_running():
                self._log("仍有任务在运行，强制停止全部任务", "WARN")
                tm.stop(reason="shutdown")
        except Exception as e:  # noqa: BLE001
            self._log(f"停止剩余任务异常：{e}", "WARN")

    # ---- 游戏侧收尾前置（退出游戏） ----

    def _list_main_windows(self):
        try:
            return list(game.list_main_windows())
        except Exception:
            return []

    def _window_still_open(self, win):
        """窗口是否仍在当前主窗口列表中（防退游戏流程连带关闭后重复处理）。"""
        hwnd = int(getattr(win, "hwnd", 0) or 0)
        if not hwnd:
            return True
        for w in self._list_main_windows():
            if int(getattr(w, "hwnd", 0) or 0) == hwnd:
                return True
        return False

    def _prep_game_windows(self, only_bound=False):
        wins = self._list_main_windows()
        bound_win = None
        if only_bound:
            if wins:
                bound_win = self._find_bound_window_obj(wins)
            if bound_win is None:
                self._log("未找到当前绑定窗口，跳过退出游戏前置", "WARN")
                return True
            wins = [bound_win]
        if not wins:
            self._log("未检测到游戏主窗口，跳过游戏侧收尾前置", "SYS")
            return True

        def _remaining():
            all_w = self._list_main_windows()
            if only_bound:
                return [w for w in all_w
                        if bound_win is not None and self._same_window(w, bound_win)]
            return all_w

        for win in wins:
            if not self._window_still_open(win):
                continue  # 前一个窗口的退出流程已连带关闭该窗口
            title = str(getattr(win, "title", "") or "?")
            scope_note = "（当前绑定窗口）" if only_bound else ""
            self._log(f"收尾前置：处理窗口 {title}{scope_note}", "SYS")
            try:
                ok, info = exit_game.clear_shutdown_dialogs(win)
                self._log(f"对话框清理：{info}", "SYS" if ok else "WARN")
            except Exception as e:  # noqa: BLE001
                self._log(f"对话框清理异常：{type(e).__name__}: {e}", "WARN")
            try:
                ok, info = exit_game.leave_teams_for_exit(win)
                self._log(f"队伍处理：{info}", "SYS" if ok else "WARN")
            except Exception as e:  # noqa: BLE001
                self._log(f"队伍处理异常：{type(e).__name__}: {e}", "WARN")
            ok = False
            try:
                if only_bound:
                    ok, info = exit_game.exit_client(win, single_window=True)
                else:
                    ok, info = exit_game.exit_client(win)
                self._log(f"退出游戏：{info}", "SYS" if ok else "WARN")
            except Exception as e:  # noqa: BLE001
                self._log(f"退出游戏异常：{type(e).__name__}: {e}", "WARN")
            if not ok:
                try:
                    exit_game.clear_shutdown_dialogs(win)
                    if only_bound:
                        ok, info = exit_game.exit_client(win, single_window=True)
                    else:
                        ok, info = exit_game.exit_client(win)
                    self._log(f"退出游戏重试：{info}", "SYS" if ok else "WARN")
                except Exception as e:  # noqa: BLE001
                    self._log(f"退出游戏重试异常：{type(e).__name__}: {e}", "WARN")
        remaining = _remaining()
        if remaining:
            self._log("部分游戏客户端未正常退出，强制结束游戏进程", "WARN")
            try:
                count = exit_game.kill_game_clients(remaining)
            except Exception as e:  # noqa: BLE001
                count = 0
                self._log(f"强制结束游戏进程异常：{type(e).__name__}: {e}", "WARN")
            if count:
                self._log(f"已尝试强制结束 {count} 个游戏进程", "SYS")
            deadline = self._now() + self.KILL_WAIT_SECONDS
            while self._now() < deadline and _remaining():
                self._sleep(0.3)
            remaining = _remaining()
        if remaining:
            tail = "" if only_bound else "，继续关机"
            self._log(f"游戏客户端仍未关闭（剩余 {len(remaining)} 个窗口）{tail}",
                      "ERROR")
            return False
        self._log("当前绑定窗口的游戏客户端已关闭" if only_bound
                  else "游戏客户端已全部关闭", "SYS")
        return True

    # ---- 文案 / 日志 / 事件 ----

    def _describe_cfg(self, cfg):
        action_label = ("退出游戏" if cfg.get("action") == "exit_game"
                        else "关机")
        trigger = cfg.get("trigger", "complete")
        if trigger == "timer":
            when = self._format_ts(cfg.get("timer_at"))
            time_text = cfg.get("time", "")
            cond = f"定时 {when}" if when else f"定时 {time_text}"
        else:
            cond = "任务完成后"
        return f"{action_label}（{cond}）"

    def _format_ts(self, ts):
        if not ts:
            return ""
        try:
            now = self._now()
            lt = time.localtime(ts)
            if time.strftime("%Y-%m-%d", lt) == time.strftime(
                    "%Y-%m-%d", time.localtime(now)):
                return "今天 " + time.strftime("%H:%M", lt)
            return time.strftime("%Y-%m-%d %H:%M", lt)
        except Exception:
            return ""

    def _log(self, text, level="SYS"):
        line = f"[自动收尾] {text}"
        try:
            app_utils.log(line, level)
        except Exception:
            pass
        host = self._host
        if host is not None:
            try:
                stamp = time.strftime("%H:%M:%S")
                host.add_logs([f"{stamp} [{level}] {line}"])
            except Exception:
                pass

    def _emit_event(self, key, title, detail=""):
        host = self._host
        if host is None:
            return
        try:
            host.emit_message_event(key, title, detail)
        except Exception:
            pass
