# -*- coding: utf-8 -*-
"""自动收尾：退出游戏 / 关机（按窗口配置，定时或任务完成触发，一次性）。

配置按窗口（角色 ID）独立保存在 config.json（auto_shutdown_windows，不进
配置方案）：每个窗口各自启用/取消/触发，互不阻塞；「应用到所有窗口」是把
同一份配置写到全部参与窗口（已加入多开且在线窗口 + 当前窗口），各窗口
仍各持一份、各自触发。触发或取消后该窗口本次解除（需重新启用）：
- exit_game：只作用于该配置所属窗口——停止该窗口任务并执行收尾前置后
  关闭该窗口的游戏客户端，不关闭电脑；触发判定只看该窗口 worker；未选中
  游戏窗口时不允许启用（未选中窗口时提供全局键仅用于关机）。
- shutdown：全局操作——触发后停止全部窗口任务、执行收尾前置并退出所有
  游戏客户端，经 60 秒倒计时关闭电脑；触发时解除全部窗口的自动收尾配置。

触发方式：
- 定时（timer）：今天晚于当前时间的绝对时刻 HH:MM（过期时刻保存直接拒绝，
  不滚到明天）；timer_at 跨重启保留，程序未运行期间错过的定时启动时解除。
- 任务完成（complete）：退出游戏操作只认该目标窗口的 worker——该窗口任务
  自然退出即触发；关机操作为全局——所有正在运行的窗口任务都自然退出才
  触发（TaskManager worker 结束通知：自然退出 / 异常退出计入，手动停止 /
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
import re
import subprocess
import threading
import time

from ..core import app_utils, debug_overlay, user_data
from ..core import settings as settings_module
from ..device import battle, binding, exit_game, game
from . import window_registry

_GLOBAL_ROLE = settings_module.AUTO_SHUTDOWN_GLOBAL_ROLE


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


def _empty_cfg():
    return {"enabled": False, "action": "shutdown", "trigger": "complete",
            "time": "23:00", "timer_at": None, "label": "",
            "target_role": "", "target_label": "", "target_hwnd": 0}


class AutoShutdownController:
    """自动收尾编排器（主进程内后台线程，daemon）。"""

    COUNTDOWN_SECONDS = 60
    BATTLE_WAIT_SECONDS = 300.0     # 其他任务战斗中：最多等 5 分钟
    GRACEFUL_WAIT_SECONDS = 600.0   # 五倍/修罗/种族比武返程后停止：最多等 10 分钟
    GRACEFUL_TASK_MODES = ("五倍", "修罗", "抓鬼", "鬼王", "阿三历练", "天庭降妖", "种族比武")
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
        # 各窗口配置：role -> cfg（含未启用记录，用于表单回显/结果记忆）
        self._windows = settings_module.load_auto_shutdown_windows()
        self._notes = {}        # role -> 上次结果文案（退出游戏完成/失败/定时过期）
        # role -> {"phase": None/"prep", "pending": None/"complete"/"timer", "reason": ""}
        self._runtime = {}
        # 全局关机流程（任一窗口的关机配置触发后进入，所有窗口状态一致展示）
        self._global = {"phase": "idle", "note": "", "pending": None,
                        "reason": "", "cfg": None, "countdown_end": 0.0}
        self._batch_outcomes = []

    # ---- 内部状态辅助 ----

    def _rt(self, role):
        return self._runtime.setdefault(
            role, {"phase": None, "pending": None, "reason": ""})

    def _reload_windows_locked(self):
        self._windows = settings_module.load_auto_shutdown_windows()

    def _enabled_roles_locked(self):
        return [r for r in sorted(self._windows)
                if self._windows[r].get("enabled")]

    def _has_complete_shutdown_locked(self):
        return any(cfg.get("enabled")
                   and cfg.get("action") == "shutdown"
                   and cfg.get("trigger") == "complete"
                   for cfg in self._windows.values())

    def _label_for_locked(self, role):
        cfg = self._windows.get(role) or {}
        label = cfg.get("target_label") or cfg.get("label") or ""
        if label:
            return str(label)
        return "未选择窗口" if role == _GLOBAL_ROLE else str(role)

    def _other_armed_locked(self, current_role):
        out = []
        for role in sorted(self._windows):
            cfg = self._windows[role]
            if role == current_role or not cfg.get("enabled"):
                continue
            out.append({
                "role": role,
                "label": self._label_for_locked(role),
                "action": cfg.get("action", "shutdown"),
                "trigger": cfg.get("trigger", "complete"),
                "time": cfg.get("time", ""),
            })
        return out

    def _disarm_roles_locked(self, roles):
        """持久化解除指定窗口配置（enabled=False，保留操作/触发/时刻回显）。"""
        changed = False
        for role in roles:
            try:
                settings_module.save_auto_shutdown(enabled=False, role=role)
                changed = True
            except Exception as e:  # noqa: BLE001
                self._log(f"解除自动收尾开关失败（{role}）：{e}", "WARN")
        if changed:
            try:
                self._reload_windows_locked()
            except Exception:
                pass

    # ---- 生命周期 ----

    def start(self):
        """启动后台线程：加载各窗口配置、处理过期定时、进入武装态。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._reload_windows_locked()
            now = self._now()
            # 旧版配置兼容：启用中的退出游戏缺少目标窗口时补绑自身角色
            changed = False
            for role, cfg in list(self._windows.items()):
                if cfg.get("enabled") and cfg.get("action") == "exit_game" \
                        and not (cfg.get("target_role") or cfg.get("target_hwnd")) \
                        and role != _GLOBAL_ROLE:
                    res = settings_module.save_auto_shutdown(
                        enabled=True, action="exit_game",
                        trigger=cfg["trigger"], time_str=cfg["time"], now=now,
                        target_role=role,
                        target_label=cfg.get("target_label") or cfg.get("label") or "",
                        label=cfg.get("label") or "", role=role)
                    if res.get("status") == "success":
                        changed = True
            if changed:
                self._reload_windows_locked()
            # 程序未运行期间错过的定时：解除并记 WARN（60 秒内补触发）
            expired_roles = []
            for role in sorted(self._windows):
                cfg = self._windows[role]
                if not cfg.get("enabled") or cfg.get("trigger") != "timer":
                    continue
                timer_at = cfg.get("timer_at")
                if timer_at is None:
                    res = settings_module.save_auto_shutdown(
                        enabled=True, action=cfg["action"], trigger="timer",
                        time_str=cfg["time"], now=now, role=role)
                    if res.get("status") == "success":
                        timer_at = res.get("timer_at")
                    else:
                        expired_roles.append(role)
                        continue
                if timer_at is not None \
                        and now - timer_at > self.MISSED_TIMER_GRACE:
                    expired_roles.append(role)
            for role in expired_roles:
                try:
                    settings_module.save_auto_shutdown(enabled=False, role=role)
                except Exception:
                    pass
                self._notes[role] = "定时时刻在程序未运行期间已过，本次定时已解除"
                label = self._label_for_locked(role)
                self._log(f"{label}：定时时刻在程序未运行期间已过，本次自动收尾"
                          "已解除（请重新启用）", "WARN")
            if expired_roles:
                self._reload_windows_locked()
            self._runtime = {}
            self._batch_outcomes = []
            self._global = {"phase": "idle", "note": "", "pending": None,
                            "reason": "", "cfg": None, "countdown_end": 0.0}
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

    def _current_role(self):
        try:
            rid = window_registry.selected_role()
            if rid:
                return str(rid)
        except Exception:
            pass
        try:
            rid = user_data.current_role_id()
            if rid:
                return str(rid)
        except Exception:
            pass
        return ""

    def get_state(self, role=None):
        """当前窗口的自动收尾状态（全局关机流程进行中时所有窗口一致）。"""
        with self._lock:
            now = self._now()
            g = self._global
            if g["phase"] != "idle":
                gcfg = g.get("cfg") or {}
                left = 0
                if g["phase"] == "countdown":
                    left = max(0, int(round(g["countdown_end"] - now)))
                phase = g["phase"]
                if phase == "prep":
                    status = (f"正在执行关机前置"
                              f"（{g.get('reason') or '自动收尾'}）…")
                elif phase == "countdown":
                    status = f"关机倒计时 {left} 秒，电脑即将关闭"
                elif phase == "done":
                    status = g.get("note") or "关机倒计时结束，电脑即将关闭"
                else:
                    status = g.get("note") or ""
                return {
                    "enabled": bool(gcfg.get("enabled")),
                    "action": "shutdown",
                    "trigger": gcfg.get("trigger", "complete"),
                    "time": gcfg.get("time", ""),
                    "timer_at": gcfg.get("timer_at"),
                    "target_role": "",
                    "target_label": "",
                    "phase": phase,
                    "status_text": status,
                    "countdown_left": left,
                    "can_cancel": phase == "countdown",
                    "note": g.get("note") or "",
                    "other_armed": [],
                }
            rid = str(role) if role is not None else self._current_role()
            if not rid:
                rid = _GLOBAL_ROLE
            cfg = self._windows.get(rid) or _empty_cfg()
            rt = self._runtime.get(rid) or {}
            note = self._notes.get(rid) or ""
            enabled = bool(cfg.get("enabled"))
            action = cfg.get("action", "shutdown")
            trigger = cfg.get("trigger", "complete")
            if rt.get("phase") == "prep":
                phase = "prep"
            elif enabled:
                phase = "armed"
            else:
                phase = "idle"
            if phase == "idle":
                status = note or "未启用"
            elif phase == "armed":
                status = "已启用：" + self._describe_cfg(cfg)
            else:
                status = (f"正在执行退出游戏"
                          f"（{rt.get('reason') or '自动收尾'}）…")
            return {
                "enabled": enabled,
                "action": action,
                "trigger": trigger,
                "time": cfg.get("time", ""),
                "timer_at": cfg.get("timer_at"),
                "target_role": (cfg.get("target_role") or ""
                                if action == "exit_game" else ""),
                "target_label": (cfg.get("target_label")
                                 or cfg.get("label") or ""
                                 if action == "exit_game" else ""),
                "phase": phase,
                "status_text": status,
                "countdown_left": 0,
                "can_cancel": phase == "armed",
                "note": note,
                "other_armed": self._other_armed_locked(rid),
            }

    def update_config(self, patch=None):
        """保存当前窗口的自动收尾配置。

        patch：enabled / action / trigger / time，可选 apply_all=True 把同一
        配置写到所有参与窗口（已加入多开且在线窗口 + 当前窗口；各窗口独立
        持有、各自触发/取消）。apply_all 只对退出游戏生效——关机本身是全局
        操作，始终只写当前窗口一份配置，其他窗口的配置不受影响（切到其他
        窗口仍可继续设置）。
        """
        if not isinstance(patch, dict):
            return {"status": "error", "msg": "参数无效"}
        with self._lock:
            if self._global["phase"] in ("prep", "countdown", "done"):
                return {"status": "error",
                        "msg": "自动收尾执行中，无法修改设置"}
            bound = self._bound_window()
            current_role = str(bound.get("role") or "")
            cur_cfg = (self._windows.get(current_role)
                       if current_role else None) or {}
            will_action = patch.get("action")
            if will_action is None:
                will_action = (cur_cfg.get("action")
                               or settings_module.AUTO_SHUTDOWN_DEFAULT_ACTION)
            will_action = str(will_action)
            if will_action not in settings_module.AUTO_SHUTDOWN_ACTIONS:
                return {"status": "error", "msg": "收尾操作无效"}
            captured = None
            if will_action == "exit_game":
                armed_same = (cur_cfg.get("enabled")
                              and cur_cfg.get("action") == "exit_game"
                              and (cur_cfg.get("target_role")
                                   or cur_cfg.get("target_hwnd")))
                if armed_same:
                    captured = {
                        "role": str(cur_cfg.get("target_role") or current_role),
                        "label": str(cur_cfg.get("target_label")
                                     or cur_cfg.get("label") or ""),
                        "hwnd": int(cur_cfg.get("target_hwnd") or 0)}
                else:
                    captured = self._capture_target()
                if not captured.get("role") and not captured.get("hwnd"):
                    return {"status": "error",
                            "msg": "未选中游戏窗口，无法设置退出游戏，请先选择窗口"}
                if not current_role:
                    current_role = str(captured.get("role") or "")
            if not current_role:
                if will_action == "exit_game":
                    return {"status": "error",
                            "msg": "未选中游戏窗口，无法设置退出游戏，请先选择窗口"}
                current_role = _GLOBAL_ROLE
            cur_label = str((captured or {}).get("label") or "")
            if not cur_label:
                cur_label = self._short_name_from_title(
                    bound.get("title"), current_role,
                    int(bound.get("hwnd") or 0))
            apply_all = (bool(patch.get("apply_all"))
                         and will_action == "exit_game")
            if apply_all:
                targets = self._apply_targets()
                if not targets:
                    targets = [{"role": current_role, "label": cur_label,
                                "hwnd": int(bound.get("hwnd") or 0)}]
            else:
                targets = [{"role": current_role, "label": cur_label,
                            "hwnd": int(bound.get("hwnd") or 0)}]
            if will_action == "exit_game" and not apply_all:
                targets[0] = {
                    "role": str(captured.get("role") or current_role),
                    "label": str(captured.get("label") or cur_label),
                    "hwnd": int(captured.get("hwnd") or 0)}
            had_shutdown = self._has_complete_shutdown_locked()
            updated_roles = []
            for target in targets:
                role = str(target.get("role") or "")
                if not role:
                    continue
                tlabel = str(target.get("label") or "")
                kwargs = dict(
                    enabled=patch.get("enabled"),
                    action=patch.get("action"),
                    trigger=patch.get("trigger"),
                    time_str=patch.get("time"),
                    now=self._now(), label=tlabel, role=role)
                if will_action == "exit_game":
                    kwargs.update(target_role=role, target_label=tlabel,
                                  target_hwnd=int(target.get("hwnd") or 0))
                result = settings_module.save_auto_shutdown(**kwargs)
                if result.get("status") != "success":
                    self._reload_windows_locked()
                    return result
                updated_roles.append(role)
            if not updated_roles:
                return {"status": "error", "msg": "未找到可设置的窗口"}
            self._reload_windows_locked()
            for role in updated_roles:
                rt = self._runtime.get(role)
                if rt is not None:
                    if rt.get("phase") != "prep":
                        rt["phase"] = None
                        rt["reason"] = ""
                    rt["pending"] = None
                self._notes.pop(role, None)
            if not self._has_complete_shutdown_locked():
                self._batch_outcomes = []
                self._global["pending"] = None
            elif not had_shutdown:
                self._batch_outcomes = []
            cur_after = (self._windows.get(current_role)
                         or self._windows.get(updated_roles[0]) or {})
            enabled_now = bool(cur_after.get("enabled"))
            describe = self._describe_cfg(cur_after) if cur_after else ""
            names = "、".join(self._label_for_locked(r) for r in updated_roles)
        if enabled_now:
            if apply_all and len(updated_roles) > 1:
                self._log(f"已启用（应用到 {len(updated_roles)} 个窗口：{names}）："
                          f"{describe}", "SYS")
            else:
                self._log(f"已启用：{describe}", "SYS")
        else:
            self._log("已关闭自动收尾", "SYS")
        self._wake.set()
        return {"status": "success", "state": self.get_state()}

    def cancel(self):
        """取消当前窗口已武装的自动收尾；关机倒计时态取消全局关机。"""
        abort_shutdown = False
        with self._lock:
            g = self._global
            if g["phase"] == "countdown":
                abort_shutdown = True
                msg_text = "已取消关机"
                self._global = {"phase": "idle", "note": "", "pending": None,
                                "reason": "", "cfg": None, "countdown_end": 0.0}
                self._disarm_roles_locked(self._enabled_roles_locked())
            elif g["phase"] == "prep":
                return {"status": "error", "msg": "当前没有可取消的自动收尾"}
            else:
                rid = self._current_role() or _GLOBAL_ROLE
                cfg = self._windows.get(rid) or {}
                if not cfg.get("enabled"):
                    return {"status": "error",
                            "msg": "当前没有可取消的自动收尾"}
                msg_text = "已取消自动收尾"
                try:
                    settings_module.save_auto_shutdown(enabled=False, role=rid)
                    self._reload_windows_locked()
                except Exception:
                    pass
                self._notes.pop(rid, None)
                rt = self._runtime.get(rid)
                if rt is not None and rt.get("phase") != "prep":
                    rt["pending"] = None
                    rt["phase"] = None
                    rt["reason"] = ""
                if not self._has_complete_shutdown_locked():
                    self._batch_outcomes = []
                    self._global["pending"] = None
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

    @staticmethod
    def _target_matches_entry(role_key, cfg, key, role, hwnd):
        rk = str(role_key or "")
        if rk and rk != _GLOBAL_ROLE:
            if str(role or "") == rk or str(key or "") == rk:
                return True
        trole = str(cfg.get("target_role") or "")
        if trole and (str(role or "") == trole or str(key or "") == trole):
            return True
        thwnd = int(cfg.get("target_hwnd") or 0)
        return bool(thwnd and thwnd == int(hwnd or 0))

    def on_worker_exit(self, key, role, outcome, hwnd=0):
        """worker 结束通知（在 TaskManager 监听线程调用，只更新判定状态）。

        退出游戏操作只认各自窗口配置绑定的目标 worker；关机操作看全部
        运行窗口（任一窗口存在任务完成关机配置时按全局批次判定）。
        """
        should_wake = False
        warn_crash = outcome == "crash"
        no_trigger = []
        with self._lock:
            if self._global["phase"] != "idle":
                return
            for r, cfg in list(self._windows.items()):
                if not (cfg.get("enabled")
                        and cfg.get("action") == "exit_game"
                        and cfg.get("trigger") == "complete"):
                    continue
                if not self._target_matches_entry(r, cfg, key, role, hwnd):
                    continue
                rt = self._rt(r)
                if outcome in ("natural", "crash"):
                    if rt.get("phase") != "prep" and rt.get("pending") is None:
                        rt["pending"] = "complete"
                        should_wake = True
                else:
                    no_trigger.append((self._label_for_locked(r), [outcome]))
            if self._has_complete_shutdown_locked():
                self._batch_outcomes.append(outcome)
                if not self._tm.is_running():
                    outcomes = self._batch_outcomes
                    self._batch_outcomes = []
                    if outcomes and all(o in ("natural", "crash")
                                        for o in outcomes):
                        if self._global.get("pending") is None:
                            self._global["pending"] = "complete"
                            should_wake = True
                    else:
                        no_trigger.append((None, list(outcomes)))
            else:
                self._batch_outcomes = []
        if warn_crash:
            self._log("有窗口任务异常退出（exitcode≠0），按已结束计入", "WARN")
        for r_label, outs in no_trigger:
            if r_label is None:
                self._log(f"任务已结束但含非自然退出（{outs}），"
                          f"不触发任务完成自动收尾", "SYS")
            else:
                self._log(f"{r_label}：任务已结束但含非自然退出"
                          f"（{outs}），不触发任务完成自动收尾", "SYS")
        if should_wake:
            self._wake.set()

    # ---- 后台节拍 ----

    def _tick(self):
        if self._stop.is_set():
            return
        plan = None
        now = self._now()
        with self._lock:
            if self._global["phase"] != "idle":
                return
            if self._global.get("pending"):
                raw = self._global["pending"]
                self._global["pending"] = None
                plan = ("shutdown", None,
                        "任务完成" if raw == "complete" else "定时")
            if plan is None:
                # 定时到点：关机优先于单窗口退出游戏
                for role in sorted(self._windows):
                    cfg = self._windows[role]
                    if not (cfg.get("enabled")
                            and cfg.get("trigger") == "timer"):
                        continue
                    timer_at = cfg.get("timer_at")
                    if timer_at is None or now < timer_at:
                        continue
                    if cfg.get("action") == "shutdown":
                        plan = ("shutdown", None, "定时")
                        break
                    rt = self._rt(role)
                    if rt.get("phase") != "prep" and rt.get("pending") is None:
                        rt["pending"] = "timer"
            if plan is None:
                for role in sorted(self._runtime):
                    rt = self._runtime[role]
                    if rt.get("pending") and rt.get("phase") != "prep":
                        raw = rt["pending"]
                        rt["pending"] = None
                        plan = ("exit", role,
                                "任务完成" if raw == "complete" else "定时")
                        break
            if plan is None:
                if not self._has_complete_shutdown_locked():
                    self._batch_outcomes = []
                return
            if plan[0] == "shutdown":
                _, _, reason = plan
                snap = {}
                for role in sorted(self._windows):
                    cfg = self._windows[role]
                    if cfg.get("enabled") and cfg.get("action") == "shutdown":
                        snap = dict(cfg)
                        break
                self._global.update({"phase": "prep", "note": "",
                                     "pending": None, "reason": reason,
                                     "cfg": snap, "countdown_end": 0.0})
                self._runtime = {}
                self._batch_outcomes = []
                self._disarm_roles_locked(self._enabled_roles_locked())
        if plan is None:
            return
        if plan[0] == "shutdown":
            self._run_shutdown(plan[2], only_bound=False)
        else:
            self._run_shutdown(plan[2], only_bound=True, role=plan[1])

    # ---- 收尾主流程 ----

    def _run_shutdown(self, reason, only_bound=False, role=None):
        if only_bound:
            self._run_exit_game(role, reason)
        else:
            self._run_global_shutdown(reason)

    def _run_exit_game(self, role, reason):
        with self._lock:
            cfg = dict(self._windows.get(role) or {})
            rt = self._rt(role)
            rt["phase"] = "prep"
            rt["pending"] = None
            rt["reason"] = reason
            target = {
                "role": str(cfg.get("target_role")
                            or (role if role != _GLOBAL_ROLE else "")),
                "label": str(cfg.get("target_label") or cfg.get("label")
                             or role),
                "hwnd": int(cfg.get("target_hwnd") or 0)}
        # 触发即解除该窗口本次配置
        try:
            settings_module.save_auto_shutdown(enabled=False, role=role)
            self._reload_windows_locked()
        except Exception as e:  # noqa: BLE001
            self._log(f"解除自动收尾开关失败：{e}", "WARN")
        label = target["label"]
        action_label = (f"退出游戏（{label}）" if label
                        else "退出游戏（当前窗口）")
        self._log(f"已触发自动收尾（{reason} · {action_label}），开始执行前置处理",
                  "SYS")
        self._emit_event("shutdown_start", "开始执行退出游戏",
                         f"触发方式：{reason}；操作：{action_label}")
        try:
            self._stop_tasks_for_shutdown(reason, only_bound=True,
                                          target=target)
            lock = getattr(self._host, "_game_op_lock", None) \
                if self._host is not None else None
            acquired = True
            if lock is not None:
                acquired = bool(lock.acquire(timeout=self.PREP_LOCK_TIMEOUT))
                if not acquired:
                    self._log("等待游戏操作锁超时，继续执行收尾前置", "WARN")
            try:
                game_ok = self._prep_game_windows(only_bound=True,
                                                  target=target)
            finally:
                if lock is not None and acquired:
                    try:
                        lock.release()
                    except Exception:
                        pass
            note = ("已退出游戏" if game_ok
                    else "退出游戏未完全成功（目标窗口仍未关闭）")
            with self._lock:
                rt = self._rt(role)
                rt["phase"] = None
                rt["pending"] = None
                rt["reason"] = ""
                self._notes[role] = note
            self._log(f"{label}：{note}" if label else note,
                      "SYS" if game_ok else "WARN")
        except Exception as e:  # noqa: BLE001 —— 编排异常不得让线程崩掉
            self._log(f"收尾前置异常：{type(e).__name__}: {e}", "ERROR")
            with self._lock:
                rt = self._rt(role)
                if rt.get("phase") == "prep":
                    rt["phase"] = None
                    rt["reason"] = ""
                    self._notes[role] = f"收尾前置异常：{type(e).__name__}"

    def _run_global_shutdown(self, reason):
        self._log(f"已触发自动收尾（{reason} · 关机），开始执行前置处理", "SYS")
        self._emit_event("shutdown_start", "开始执行关机前置",
                         f"触发方式：{reason}；操作：关机")
        try:
            self._stop_tasks_for_shutdown(reason, only_bound=False)
            lock = getattr(self._host, "_game_op_lock", None) \
                if self._host is not None else None
            acquired = True
            if lock is not None:
                acquired = bool(lock.acquire(timeout=self.PREP_LOCK_TIMEOUT))
                if not acquired:
                    self._log("等待游戏操作锁超时，继续执行收尾前置", "WARN")
            try:
                self._prep_game_windows(only_bound=False)
            finally:
                if lock is not None and acquired:
                    try:
                        lock.release()
                    except Exception:
                        pass
            ok, msg = _run_shutdown_command(
                ["/s", "/t", str(int(self.COUNTDOWN_SECONDS))])
            if not ok:
                self._log(f"执行系统关机命令失败：{msg}", "ERROR")
                with self._lock:
                    self._global.update({"phase": "idle",
                                         "note": "关机命令执行失败"})
                return
            with self._lock:
                self._global["phase"] = "countdown"
                self._global["countdown_end"] = (self._now()
                                                 + self.COUNTDOWN_SECONDS)
            self._log(f"关机前置完成，已发起系统关机（{int(self.COUNTDOWN_SECONDS)} "
                      f"秒倒计时，可在面板取消）", "SYS")
            while not self._stop.is_set():
                with self._lock:
                    if self._global["phase"] != "countdown":
                        return
                    left = self._global["countdown_end"] - self._now()
                if left <= 0:
                    break
                self._stop.wait(min(0.25, max(0.05, left)))
            if self._stop.is_set():
                return
            with self._lock:
                if self._global["phase"] != "countdown":
                    return
                self._global["phase"] = "done"
                self._global["note"] = "关机倒计时结束，电脑即将关闭"
            self._log("关机倒计时结束，电脑即将关闭", "SYS")
        except Exception as e:  # noqa: BLE001 —— 编排异常不得让线程崩掉
            self._log(f"收尾前置异常：{type(e).__name__}: {e}", "ERROR")
            with self._lock:
                if self._global["phase"] == "prep":
                    self._global["phase"] = "idle"
                    self._global["note"] = f"收尾前置异常：{type(e).__name__}"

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

    # ---- 窗口 / 目标解析 ----

    def _bound_window(self):
        """实时解析当前选中窗口：role（角色 ID）+ hwnd + title。"""
        role = None
        hwnd = 0
        title = ""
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
        try:
            raw = game.bound_window_id()
        except Exception:
            raw = None
        if isinstance(raw, dict):
            title = str(raw.get("title") or "")
            hwnd = hwnd or int(raw.get("hwnd") or 0)
        elif isinstance(raw, str):
            title = raw
        return {"role": str(role) if role else None,
                "hwnd": int(hwnd or 0), "title": title}

    @staticmethod
    def _short_name_from_title(title, role="", hwnd=0):
        """窗口标题 → 角色显示名（无角色信息退回 role / 句柄）。"""
        title = str(title or "")
        if title:
            try:
                parts = [p.strip() for p in title.split(" - ")]
                if len(parts) >= 3:
                    name = re.sub(r"（ID：\d+）\s*$", "", parts[-1]).strip()
                    if name:
                        return name
            except Exception:
                pass
            try:
                short = binding.short_label_from_title(title)
                if short:
                    return short
            except Exception:
                pass
        return str(role or (f"窗口{hwnd}" if hwnd else ""))

    def _capture_target(self):
        """捕获此刻选中的窗口（角色/显示名/句柄）。"""
        bound = self._bound_window()
        role = str(bound.get("role") or "")
        hwnd = int(bound.get("hwnd") or 0)
        if not role and not hwnd:
            return {"role": "", "label": "", "hwnd": 0}
        label = self._short_name_from_title(bound.get("title"), role, hwnd)
        return {"role": role, "label": label, "hwnd": hwnd}

    def _apply_targets(self):
        """「应用到所有窗口」的目标：已加入多开且在线（已登录）的窗口 + 当前窗口。"""
        out = []
        seen = set()
        try:
            rows = (window_registry.list_rows() or {}).get("rows") or []
        except Exception:
            rows = []
        for row in rows:
            rid = str(row.get("role_id") or "")
            if not rid or rid in seen:
                continue
            if not row.get("live", True) or not row.get("logged_in", False):
                continue
            if not (row.get("enabled") or row.get("selected")):
                continue
            seen.add(rid)
            out.append({
                "role": rid,
                "label": str(row.get("name") or row.get("label") or rid),
                "hwnd": int(row.get("hwnd") or 0)})
        cur = self._capture_target()
        if cur.get("role") and cur["role"] not in seen:
            out.append({"role": cur["role"], "label": cur["label"],
                        "hwnd": cur["hwnd"]})
        return out

    def _target_matches_bound(self, target, bound):
        """worker 目标是否属于指定绑定窗口；绑定身份全未知时不过滤。"""
        brole = str((bound or {}).get("role") or "")
        bhwnd = int((bound or {}).get("hwnd") or 0)
        if not brole and not bhwnd:
            return True
        if brole and (str(target.get("role") or "") == brole
                      or str(target.get("key") or "") == brole):
            return True
        thwnd = int(target.get("hwnd") or 0)
        return bool(bhwnd and thwnd and bhwnd == thwnd)

    def _find_window_obj(self, wins, target):
        """从主窗口列表中定位目标窗口对象；定位不到返回 None。

        目标有身份（角色/句柄）时严格匹配，绝不回退到其他窗口。
        """
        target = target or {}
        hwnd = int(target.get("hwnd") or 0)
        role = str(target.get("role") or "")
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
        if hwnd or role:
            return None  # 目标窗口已不在场：不回退其他窗口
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

    def _stop_tasks_for_shutdown(self, reason, only_bound=False, target=None):
        tm = self._tm
        if not tm.is_running():
            return
        try:
            targets = list(tm.running_targets())
        except Exception:
            targets = []
        if only_bound:
            bound = target or {}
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
        for t in targets:
            key = t.get("key")
            role = t.get("role")
            label = t.get("label") or t.get("title") or key
            win = wins.get(int(t.get("hwnd") or 0)) \
                if t.get("hwnd") else None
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

    def _prep_game_windows(self, only_bound=False, target=None):
        wins = self._list_main_windows()
        bound_win = None
        if only_bound:
            if wins:
                bound_win = self._find_window_obj(wins, target)
            if bound_win is None:
                self._log("未找到目标窗口，跳过退出游戏前置", "WARN")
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
            scope_note = "（目标窗口）" if only_bound else ""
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
        self._log("目标窗口的游戏客户端已关闭" if only_bound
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
        if cfg.get("action") == "exit_game":
            label = (cfg.get("target_label") or cfg.get("label")
                     or cfg.get("target_role") or "")
            if label:
                return f"退出游戏（{cond} · 目标 {label}）"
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
