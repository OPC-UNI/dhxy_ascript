# -*- coding: utf-8 -*-
"""面板「系统」页一键自检：换机器/排障时定位环境层问题。

与 env_check（任务进程启动时的环境事实日志）和 capture_diag（诊断页
四通道深挖）互补：自检在面板主进程执行（任务 worker 由面板派生、
权限等级相同，结论对任务同样成立），产出结构化逐项结论（通过/警告/
失败 + 原因 + 修复建议），供卡片展示与复制报告。

检查项（2026-12-04 用户确认的 v1 范围）：
  权限与环境  本程序 vs 游戏进程提权一致性、远程会话、系统信息
  窗口状态    存在/身份、可见性（最小化/隐藏/客户区）、屏幕范围内
  截屏通道    PrintWindow(3) 是否真正成功、备用通道、黑帧、遮挡
  输入通道    WM_NULL 消息探测（UIPI 拒绝 = GetLastError 5）、Tab 子窗口
  资源与引擎  res 目录/关键模板、OCR 模型与区域引擎、日志目录/磁盘

只读探测：不点击不按键。仅当选中窗口任务未运行时才短暂激活游戏窗口
做截屏复测（结束后尽力恢复原前台窗口）；WM_NULL 对游戏无副作用。
设计约定见 2026-12-04 访谈：手动触发、系统页「使用环境」标题图标 →
结果弹窗（不占页面高度）、报告复制、结果持久化（KeyValue）；失败项
给出「会导致什么 + 怎么修」。
"""
import ctypes
import json
import os
import shutil
import threading
import time
from ctypes import wintypes

from .. import __version__
from ..core import app_utils
from ..core import user_data
from ..device import game
from . import capture_diag as cd
from . import env_check
from . import window_registry

# 最近一次自检结果（KeyValue；跨进程合并读写在 app_utils）
_LAST_KEY = "self_check_last"

_WM_NULL = 0x0000
_SMTO_ABORTIFHUNG = 0x0002
_GA_ROOT = 2

# 虚拟屏幕指标（屏幕范围判定：窗口是否大部分落在可见屏幕内）
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

# 自检结果等级（报告与卡片共用）
LEVEL_FAIL = "fail"
LEVEL_WARN = "warn"
LEVEL_PASS = "pass"
LEVEL_INFO = "info"
LEVEL_SKIP = "skip"

_VERDICT_TEXT = {
    LEVEL_PASS: "环境正常",
    LEVEL_WARN: "可以运行，但有风险",
    LEVEL_FAIL: "存在会导致任务失败的问题",
}

# 关键模板抽样（缺任何一个都说明安装目录不完整/被隔离）
_RES_SAMPLE_TEMPLATES = ("bag_box.png", "zudui_item.png",
                         "duiwumianban.png", "box_one_close.png")
# 磁盘余量告警线（MB）
_FREE_DISK_WARN_MB = 200


def _setup_extra_prototypes():
    """自检新增的只读查询原型（不影响 capture_diag 既有绑定）。"""
    try:
        cd.user32.WindowFromPoint.argtypes = [wintypes.POINT]
        cd.user32.WindowFromPoint.restype = wintypes.HWND
        cd.user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        cd.user32.GetAncestor.restype = wintypes.HWND
        cd.user32.IsWindow.argtypes = [wintypes.HWND]
        cd.user32.IsWindow.restype = wintypes.BOOL
    except Exception:
        pass


_setup_extra_prototypes()


def _item(key, group, name, level, detail, fix=""):
    return {"key": key, "group": group, "name": name, "level": level,
            "detail": detail, "fix": fix}


def _elev_text(value):
    return "是" if value else "否" if value is not None else "未知"


def _chan_on(s):
    """通道是否「真正有画面」：调用成功且黑帧比例低于阈值。"""
    return bool(s) and bool(s.get("ok")) and \
        s.get("black", 100.0) < cd.BLACK_THRESHOLD


def _chan_text(label, s):
    if s is None:
        return f"{label}=失败"
    if not s.get("ok"):
        return f"{label}=FALSE(err={s.get('err')})"
    if s.get("black", 100.0) >= cd.BLACK_THRESHOLD:
        return f"{label}=黑帧({s.get('black', 0):.1f}%)"
    return f"{label}=有画面"


# ---------------------------------------------------------------- 事实采集

def _app_facts():
    return {"version": __version__,
            "frozen": env_check._frozen_mode() == "冻结exe",
            "self_elevated": cd.process_is_elevated(
                cd.kernel32.GetCurrentProcess())}


def _system_facts():
    u = cd.user32
    return {"windows": env_check._windows_version(),
            "remote": env_check._remote_session(),
            "dpi": env_check._system_dpi(),
            "screen": env_check._screen_size(),
            "virtual_screen": (u.GetSystemMetrics(_SM_XVIRTUALSCREEN),
                               u.GetSystemMetrics(_SM_YVIRTUALSCREEN),
                               u.GetSystemMetrics(_SM_CXVIRTUALSCREEN),
                               u.GetSystemMetrics(_SM_CYVIRTUALSCREEN))}


def _window_facts(win):
    """窗口身份/状态/游戏进程权限（只读查询）。"""
    hwnd = int(getattr(win, "hwnd", 0) or 0)
    if not hwnd:
        return None
    u = cd.user32
    wr = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(wr))
    cl = wintypes.RECT()
    u.GetClientRect(hwnd, ctypes.byref(cl))
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe_path = cd.process_path(pid.value) if pid.value else None
    game_elev = None
    hproc = 0
    if pid.value:
        hproc = cd.kernel32.OpenProcess(
            cd.PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if hproc:
        game_elev = cd.process_is_elevated(hproc)
        cd.kernel32.CloseHandle(hproc)
    return {"hwnd": hwnd,
            "title": getattr(win, "title", None) or cd.win_text(hwnd),
            "class": cd.win_class(hwnd),
            "pid": int(pid.value),
            "process": os.path.basename(exe_path) if exe_path else "",
            "process_path": exe_path or "",
            "game_elevated": game_elev,
            "iconic": bool(u.IsIconic(hwnd)),
            "visible": bool(u.IsWindowVisible(hwnd)),
            "client": (int(cl.right), int(cl.bottom)),
            "rect": (int(wr.left), int(wr.top), int(wr.right), int(wr.bottom))}


def _probe_occlusion(win_facts):
    """网格采样 WindowFromPoint，统计游戏窗口被其它顶层窗口遮挡的比例。

    只在窗口可见时采样；在截屏通道/激活探测之前调用，反映用户点
    「自检」当下的真实遮挡情况（激活复测会把游戏置前掩盖问题）。
    """
    l, t, r, b = win_facts.get("rect") or (0, 0, 0, 0)
    self_root = int(win_facts.get("hwnd") or 0)
    if not self_root or r - l < 40 or b - t < 40:
        return None
    if win_facts.get("iconic") or not win_facts.get("visible"):
        return None
    u = cd.user32
    gw, gh = 24, 16  # 384 个采样点：点级调用极快，足够定位主要遮挡窗口
    total = covered = 0
    cover = {}
    for i in range(gw):
        for j in range(gh):
            x = int(l + (r - l) * (i + 0.5) / gw)
            y = int(t + (b - t) * (j + 0.5) / gh)
            total += 1
            h = u.WindowFromPoint(wintypes.POINT(x, y))
            if h:
                h = u.GetAncestor(h, _GA_ROOT) or h
            if not h or h != self_root:
                # 无窗口/桌面 = 游戏不在该点；其它根窗口 = 被遮挡
                covered += 1
                if h:
                    title = cd.win_text(h) or cd.win_class(h)
                    cover[title] = cover.get(title, 0) + 1
    return {"covered": covered / total * 100 if total else 0.0,
            "windows": sorted(cover.items(), key=lambda kv: -kv[1])[:3]}


def _probe_message(hwnd):
    """向目标窗口投递 WM_NULL，区分「送达」与「UIPI 拒绝」。

    SendMessageTimeout 返回 0 且 GetLastError=5（ACCESS_DENIED）即
    UIPI 拦截（提权不一致的确定性信号）；返回非 0 即送达。WM_NULL
    的窗口过程返回 0 属正常，不看结果值。
    """
    u = cd.user32
    try:
        u.SendMessageTimeoutW.argtypes = [
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
        u.SendMessageTimeoutW.restype = ctypes.c_size_t
    except Exception:
        pass
    ctypes.set_last_error(0)
    result = ctypes.c_size_t(0)
    ok = u.SendMessageTimeoutW(hwnd, _WM_NULL, 0, 0, _SMTO_ABORTIFHUNG, 500,
                               ctypes.byref(result))
    return {"call_ok": bool(ok), "ret": int(result.value),
            "err": int(ctypes.get_last_error())}


def _probe_input(win):
    """消息通道 + 点击目标（可见 Tab 子窗口）+ 前台状态。"""
    hwnd = int(getattr(win, "hwnd", 0) or 0)
    tabs = []
    try:
        tabs = game.list_tab_windows(win) or []
    except Exception:
        tabs = []
    visible_tabs = [t for t in tabs if t.get("visible")]
    target = int(visible_tabs[0]["hwnd"]) if visible_tabs else hwnd
    msg = _probe_message(target) if target else {}
    try:
        foreground = bool(cd.user32.GetForegroundWindow() == hwnd)
    except Exception:
        foreground = None
    return {"target_hwnd": target,
            "target_class": cd.win_class(target) if target else "",
            "tab_total": len(tabs), "tab_visible": len(visible_tabs),
            "foreground": foreground, **msg}


def _probe_resources():
    """资源根目录/关键模板 + OCR 模型文件（只查存在性，不加载）。"""
    from ascript.windows.system import R
    root = R.get_root()
    img_dir = os.path.join(root, "res", "img")
    models_dir = os.path.join(root, "res", "models")
    missing = [name for name in _RES_SAMPLE_TEMPLATES
               if not os.path.isfile(os.path.join(img_dir, name))]
    model_count = 0
    try:
        model_count = sum(1 for name in os.listdir(models_dir)
                          if name.lower().endswith(".onnx"))
    except OSError:
        pass
    return {"root": root,
            "img_dir": os.path.isdir(img_dir),
            "missing": missing,
            "models_ok": model_count >= 2,
            "model_count": model_count}


def _probe_ocr():
    """区域 OCR 引擎实测：预热 + 空白小图识别（不触发全帧引擎）。"""
    from PIL import Image
    from ..device import map as game_map
    t0 = time.time()
    game_map.warmup_ocr()
    img = Image.new("RGB", (160, 48), (255, 255, 255))
    items, _img_np = game_map.ocr_region(img, (0, 0, 160, 48))
    return True, f"区域引擎正常（空白图 {len(items)} 行，{time.time() - t0:.1f}s）"


def _probe_logs():
    """日志目录写探针 + 磁盘余量。"""
    day_dir = app_utils.log_day_dir()
    probe = day_dir / ".self_check_probe"
    probe.write_text("ok", encoding="utf-8")
    probe.unlink()
    usage = shutil.disk_usage(str(day_dir))
    return {"writable": True, "dir": str(day_dir),
            "free_mb": usage.free / (1024 * 1024)}


def collect_facts(win, task_running=False, allow_activate=False):
    """采集自检事实；每项独立兜底（探测失败写 None，评级时降级处理）。

    win 为任务目标窗口（None 时只跑不依赖游戏窗口的环境检查）。
    allow_activate 由调用方按「该窗口任务是否运行」决定（运行中跳过
    激活复测，避免抢前台干扰任务）。
    """
    facts = {"app": {}, "system": {}, "window": None, "channels": None,
             "occlusion": None, "input": None, "resources": None,
             "logs": None, "task_running": bool(task_running)}
    try:
        facts["app"] = _app_facts()
    except Exception:
        pass
    try:
        facts["system"] = _system_facts()
    except Exception:
        pass
    if win is not None:
        try:
            facts["window"] = _window_facts(win)
        except Exception:
            facts["window"] = None
    wf = facts["window"]
    if wf:
        # 遮挡先于通道探测：激活复测会把游戏置前，掩盖点击自检时的真实遮挡
        try:
            facts["occlusion"] = _probe_occlusion(wf)
        except Exception:
            facts["occlusion"] = None
        try:
            facts["input"] = _probe_input(win)
        except Exception:
            facts["input"] = None
        client_w, client_h = wf.get("client") or (0, 0)
        if not wf.get("iconic") and wf.get("visible") \
                and client_w > 0 and client_h > 0:
            try:
                facts["channels"] = cd.probe_channels(
                    wf["hwnd"], allow_activate=allow_activate,
                    restore_foreground=True)
            except Exception:
                facts["channels"] = None
    try:
        facts["resources"] = _probe_resources()
    except Exception as e:
        facts["resources"] = {"error": str(e)}
    res = facts["resources"] or {}
    if res.get("models_ok"):
        try:
            ok, detail = _probe_ocr()
        except Exception as e:
            ok, detail = False, f"OCR 引擎异常: {e}"
        res["ocr_ok"] = ok
        res["ocr_detail"] = detail
    try:
        facts["logs"] = _probe_logs()
    except Exception as e:
        facts["logs"] = {"writable": False, "dir": "", "free_mb": None,
                         "error": str(e)}
    return facts


# ---------------------------------------------------------------- 评级（纯函数）

def evaluate_facts(f):
    """事实 dict → (verdict, items)。纯函数，不访问系统（便于单测）。

    判定口径：游戏已提权而本程序未提权 = FAIL（UIPI 同时拒绝截屏与
    消息）；PrintWindow FALSE/黑帧 = FAIL；PrintWindow FALSE 时 SDK
    会静默回退屏幕抓取，此时被遮挡 = FAIL（识别读到遮挡窗口内容）；
    WM_NULL 被拒（err=5）= FAIL。其余按「会导致什么」降级为 WARN。
    """
    items = []
    app = f.get("app") or {}
    system = f.get("system") or {}
    win = f.get("window")
    channels = f.get("channels")
    occlusion = f.get("occlusion")
    input_ = f.get("input")
    resources = f.get("resources") or {}
    logs = f.get("logs") or {}
    task_running = bool(f.get("task_running"))

    def add(key, group, name, level, detail, fix=""):
        items.append(_item(key, group, name, level, detail, fix))

    # ---- 权限与环境 ----
    self_elev = app.get("self_elevated")
    game_elev = win.get("game_elevated") if win else None
    if win is None:
        add("elevation", "权限与环境", "提权一致性", LEVEL_SKIP,
            "未找到游戏窗口，无法读取游戏进程权限",
            "启动游戏并选中窗口后重跑自检")
    elif self_elev is None or game_elev is None:
        add("elevation", "权限与环境", "提权一致性", LEVEL_WARN,
            f"提权状态读取失败（本程序={_elev_text(self_elev)}，"
            f"游戏={_elev_text(game_elev)}）",
            "如怀疑权限问题，请以管理员身份重新运行本程序后再测")
    elif game_elev and not self_elev:
        add("elevation", "权限与环境", "提权一致性", LEVEL_FAIL,
            "游戏进程已提权、本程序未提权：UIPI 会拒绝 PrintWindow 截屏与"
            "静默消息输入，表现为识别全部失效（组队菜单打不开、背包打不开、"
            "任务自停）",
            "关闭本程序，右键啄木鸟 exe →「以管理员身份运行」，"
            "与游戏权限一致后重试")
    elif self_elev and not game_elev:
        add("elevation", "权限与环境", "提权一致性", LEVEL_PASS,
            "本程序已提权、游戏未提权：高权限进程可正常截屏与投递消息", "")
    else:
        add("elevation", "权限与环境", "提权一致性", LEVEL_PASS,
            f"本程序与游戏权限一致（{'均已提权' if self_elev else '均为普通权限'}）",
            "")

    remote = system.get("remote")
    if remote:
        add("remote", "权限与环境", "会话类型", LEVEL_WARN,
            "当前为远程桌面会话：截屏通道可能被远程会话改变"
            "（PrintWindow/BitBlt 可能黑帧）",
            "尽量在本机（非远程）运行任务；远程时先用诊断页"
            "「截屏通道诊断」确认能出画面")
    elif remote is None:
        add("remote", "权限与环境", "会话类型", LEVEL_WARN,
            "远程会话状态读取失败", "")
    else:
        add("remote", "权限与环境", "会话类型", LEVEL_PASS,
            "本机会话（非远程桌面）", "")

    screen = system.get("screen")
    screen_text = f"{screen[0]}x{screen[1]}" if screen else "未知"
    add("system", "权限与环境", "系统信息", LEVEL_INFO,
        f"{system.get('windows') or 'Windows 版本未知'} | "
        f"系统 DPI {system.get('dpi') or '未知'} | 屏幕 {screen_text} | "
        f"运行形态 {'冻结exe' if app.get('frozen') else '源码'} | "
        f"v{app.get('version') or ''}", "")

    # ---- 窗口状态 ----
    if win is None:
        add("window", "窗口状态", "游戏窗口", LEVEL_WARN,
            "未找到游戏窗口（游戏未启动、已最小化到托盘，或运行看板未选中窗口）",
            "启动游戏并保持窗口正常显示；多开时在运行看板选中要检查的窗口")
    else:
        add("window", "窗口状态", "游戏窗口", LEVEL_PASS,
            f"{win.get('title')} | {win.get('process') or '进程未知'}"
            f"(pid {win.get('pid')}) | hwnd={int(win.get('hwnd') or 0):#x}", "")
        client_w, client_h = win.get("client") or (0, 0)
        if win.get("iconic") or not win.get("visible") \
                or client_w <= 0 or client_h <= 0:
            add("visibility", "窗口状态", "可见性", LEVEL_FAIL,
                f"游戏窗口已最小化/隐藏或客户区无效（{client_w}x{client_h}）："
                f"截屏为空；最小化时任务还会被窗口看护自动停止",
                "恢复游戏窗口（不要最小化），保持正常显示")
        else:
            add("visibility", "窗口状态", "可见性", LEVEL_PASS,
                f"窗口正常显示，客户区 {client_w}x{client_h}", "")
            # 屏幕范围：窗口矩形与虚拟屏幕的交叠比例
            virt = system.get("virtual_screen")
            rect = win.get("rect") or (0, 0, 0, 0)
            if virt:
                vx, vy, vw, vh = virt
                l, t, r, b = rect
                ix = max(0, min(r, vx + vw) - max(l, vx))
                iy = max(0, min(b, vy + vh) - max(t, vy))
                area = max(0, r - l) * max(0, b - t)
                ratio = (ix * iy / area * 100) if area > 0 else 0.0
                if ratio >= 99:
                    add("onscreen", "窗口状态", "屏幕范围内", LEVEL_PASS,
                        "窗口完整位于屏幕内", "")
                elif ratio <= 0:
                    add("onscreen", "窗口状态", "屏幕范围内", LEVEL_FAIL,
                        "窗口完全在屏幕外：屏幕抓取通道拿不到任何画面",
                        "把游戏窗口移回屏幕内再重测")
                else:
                    add("onscreen", "窗口状态", "屏幕范围内", LEVEL_WARN,
                        f"窗口约 {100 - ratio:.0f}% 在屏幕外：屏幕抓取通道"
                        f"会拍到黑区/桌面", "把游戏窗口完整移回屏幕内")
        if task_running:
            add("task_running", "窗口状态", "任务状态", LEVEL_INFO,
                "本窗口任务运行中：已跳过激活复测（只读探测），"
                "其他窗口任务不受影响", "")

    # ---- 截屏通道 ----
    a_ok = False
    if win is None:
        for key, name in (("capture_a", "PrintWindow 通道"),
                          ("capture_backup", "备用通道"),
                          ("occlusion", "窗口遮挡")):
            add(key, "截屏通道", name, LEVEL_SKIP,
                "未找到游戏窗口，跳过截屏探测", "")
    elif channels is None:
        for key, name in (("capture_a", "PrintWindow 通道"),
                          ("capture_backup", "备用通道"),
                          ("occlusion", "窗口遮挡")):
            add(key, "截屏通道", name, LEVEL_SKIP,
                "窗口最小化/隐藏或无客户区，跳过截屏探测（恢复窗口后重测）", "")
    else:
        a = channels.get("a")
        a_ok = _chan_on(a)
        activated = channels.get("activated")
        a2 = activated.get("a2") if activated else None
        a2_text = ""
        if activated is not None:
            a2_text = "；激活后复测" + ("有画面" if _chan_on(a2) else "仍无画面")
        if a is None:
            add("capture_a", "截屏通道", "PrintWindow 通道", LEVEL_FAIL,
                "PrintWindow 通道未执行（GetWindowDC/位图创建失败）",
                "重启本程序重试；仍失败请用诊断页「截屏通道诊断」深挖")
        elif not a.get("ok"):
            detail = (f"PrintWindow 返回 FALSE（err={a.get('err')}，"
                      f"黑帧比例 {a.get('black', 0):.1f}%）：系统拒绝读取窗口画面")
            if game_elev and not self_elev:
                detail += "——与「游戏已提权、程序未提权」的 UIPI 拒绝一致"
            add("capture_a", "截屏通道", "PrintWindow 通道", LEVEL_FAIL,
                detail + a2_text,
                "统一提权：以管理员身份运行本程序；成功后本项应为 PASS")
        elif a.get("black", 100.0) >= cd.BLACK_THRESHOLD:
            add("capture_a", "截屏通道", "PrintWindow 通道", LEVEL_FAIL,
                f"PrintWindow 返回黑帧（黑帧比例 {a.get('black'):.1f}%，"
                f"阈值 {cd.BLACK_THRESHOLD}%）：识别会全部失效" + a2_text,
                "恢复窗口后重测；仍黑帧用诊断页「截屏通道诊断」"
                "定位呈现路径问题")
        else:
            add("capture_a", "截屏通道", "PrintWindow 通道", LEVEL_PASS,
                f"PrintWindow 正常（黑帧比例 {a.get('black', 0):.1f}%，"
                f"均色 {a.get('mean', 0):.1f}）", "")

        detail = "；".join([
            _chan_text("B WM_PRINT", channels.get("b")),
            _chan_text("C 窗口BitBlt", channels.get("c")),
            _chan_text("D 全屏BitBlt", channels.get("d"))])
        backup_ok = any(_chan_on(channels.get(k)) for k in ("b", "c", "d"))
        a_false = a is not None and not a.get("ok")
        if a_ok:
            add("capture_backup", "截屏通道", "备用通道", LEVEL_PASS, detail, "")
        elif backup_ok and a_false:
            add("capture_backup", "截屏通道", "备用通道", LEVEL_WARN,
                detail + "；备用通道有画面，但 SDK 截屏在 PrintWindow 失败时"
                "会静默回退屏幕抓取（ImageGrab）——游戏窗口被任何窗口遮挡时"
                "识别会读到遮挡内容",
                "统一提权后以 PrintWindow 为准；无法提权时保持游戏窗口"
                "始终在最前、不被遮挡")
        elif backup_ok:
            add("capture_backup", "截屏通道", "备用通道", LEVEL_WARN,
                detail + "；PrintWindow 黑帧但备用通道有画面，识别不可用",
                "用诊断页「截屏通道诊断」定位呈现路径问题")
        else:
            add("capture_backup", "截屏通道", "备用通道", LEVEL_FAIL,
                detail + "；全部截屏通道无画面，屏幕抓取与 PrintWindow 都失效",
                "确认显示器/远程会话正常；用诊断页「截屏通道诊断」深挖")

        occ = occlusion
        if occ is None:
            add("occlusion", "截屏通道", "窗口遮挡", LEVEL_SKIP,
                "遮挡探测未执行", "")
        else:
            cov = occ.get("covered", 0.0)
            names = "、".join(f"{t}({n}点)"
                              for t, n in (occ.get("windows") or [])) or "未知窗口"
            if cov < 5:
                add("occlusion", "截屏通道", "窗口遮挡", LEVEL_PASS,
                    "游戏窗口未被其他窗口遮挡", "")
            elif a_ok:
                add("occlusion", "截屏通道", "窗口遮挡", LEVEL_INFO,
                    f"约 {cov:.0f}% 画面被 {names} 遮挡"
                    f"（PrintWindow 正常，不影响识别）", "")
            elif a_false:
                add("occlusion", "截屏通道", "窗口遮挡", LEVEL_FAIL,
                    f"约 {cov:.0f}% 画面被 {names} 遮挡，且 PrintWindow 失败："
                    f"SDK 回退屏幕抓取会把遮挡窗口内容当成游戏画面"
                    f"（识别失败/组队菜单打不开的典型形态）",
                    "保持游戏窗口在最前、不被浏览器/聊天/本面板遮挡；"
                    "或统一提权恢复 PrintWindow")
            else:
                add("occlusion", "截屏通道", "窗口遮挡", LEVEL_WARN,
                    f"约 {cov:.0f}% 画面被 {names} 遮挡"
                    f"（PrintWindow 黑帧时遮挡会直接影响识别）", "")

    # ---- 输入通道 ----
    if win is None:
        for key, name in (("message", "消息通道"),
                          ("tabs", "点击目标"),
                          ("foreground", "前台状态")):
            add(key, "输入通道", name, LEVEL_SKIP,
                "未找到游戏窗口，跳过输入探测", "")
    elif input_ is None:
        add("message", "输入通道", "消息通道", LEVEL_WARN,
            "消息探测未执行（未取得目标窗口）", "")
        add("tabs", "输入通道", "点击目标", LEVEL_SKIP,
            "消息探测未执行，跳过点击目标枚举", "")
        add("foreground", "输入通道", "前台状态", LEVEL_SKIP,
            "消息探测未执行，跳过前台判定", "")
    else:
        err = int(input_.get("err") or 0)
        target = (f"{input_.get('target_class') or '?'} "
                  f"hwnd={int(input_.get('target_hwnd') or 0):#x}")
        if err == 5:
            add("message", "输入通道", "消息通道", LEVEL_FAIL,
                f"向游戏窗口投递 WM_NULL 被拒绝（ERROR_ACCESS_DENIED err=5，"
                f"目标 {target}）：UIPI 拦截消息，静默点击/按键不会生效",
                "统一提权：以管理员身份运行本程序（与游戏一致）")
        elif input_.get("call_ok"):
            add("message", "输入通道", "消息通道", LEVEL_PASS,
                f"消息通道可用（目标 {target}）", "")
        elif err == 1460:
            add("message", "输入通道", "消息通道", LEVEL_WARN,
                f"游戏窗口无响应（SendMessageTimeout 超时，目标 {target}）",
                "游戏可能卡死或仍在加载，稍后重试")
        elif err == 0:
            # SendMessageTimeout 成功必返回非 0；0 且无错误码按未知降级，
            # 绝不凭「没报错」当成通道可用
            add("message", "输入通道", "消息通道", LEVEL_WARN,
                f"消息探测返回 0 且无错误码（目标 {target}），通道状态未知",
                "重跑自检；仍异常请反馈报告")
        else:
            add("message", "输入通道", "消息通道", LEVEL_WARN,
                f"消息探测失败 err={err}（目标 {target}）", "")

        tab_visible = int(input_.get("tab_visible") or 0)
        tab_total = int(input_.get("tab_total") or 0)
        if tab_visible > 0:
            add("tabs", "输入通道", "点击目标", LEVEL_PASS,
                f"可见 Tab 子窗口 {tab_visible} 个（共 {tab_total} 个）", "")
        else:
            add("tabs", "输入通道", "点击目标", LEVEL_WARN,
                "未枚举到可见 Tab 子窗口：静默点击会回退主窗口，"
                "游戏可能不消费",
                "确认游戏窗口正常显示（非最小化/无遮挡）")
        fg = input_.get("foreground")
        if fg is True:
            add("foreground", "输入通道", "前台状态", LEVEL_INFO,
                "游戏窗口在前台", "")
        elif fg is False:
            add("foreground", "输入通道", "前台状态", LEVEL_INFO,
                "游戏窗口不在前台（静默模式点击不需要前台；"
                "组号切 Tab 等键盘操作需要）", "")

    # ---- 资源与引擎 ----
    if not resources:
        add("res", "资源与引擎", "资源目录", LEVEL_WARN,
            "资源探测未执行", "")
    elif resources.get("error"):
        add("res", "资源与引擎", "资源目录", LEVEL_FAIL,
            f"资源探测异常: {resources.get('error')}",
            "重新解压完整安装包")
    elif not resources.get("img_dir"):
        add("res", "资源与引擎", "资源目录", LEVEL_FAIL,
            f"资源目录缺失: {resources.get('root')}\\res\\img",
            "安装目录不完整（res 未解压/被杀软隔离），重新解压完整包")
    elif resources.get("missing"):
        add("res", "资源与引擎", "资源目录", LEVEL_FAIL,
            "关键模板缺失: " + "、".join(resources.get("missing") or []),
            "安装目录不完整（模板被杀软隔离/更新不完整），重新解压完整包")
    else:
        add("res", "资源与引擎", "资源目录", LEVEL_PASS,
            f"资源目录正常（{resources.get('root')}）", "")

    ocr_ok = resources.get("ocr_ok")
    ocr_detail = resources.get("ocr_detail") or ""
    if not resources or resources.get("error"):
        add("ocr", "资源与引擎", "OCR 引擎", LEVEL_WARN,
            "OCR 引擎未验证（资源探测未执行/异常）", "")
    elif not resources.get("models_ok"):
        add("ocr", "资源与引擎", "OCR 引擎", LEVEL_FAIL,
            f"OCR 模型缺失（res/models 下 .onnx 文件 "
            f"{resources.get('model_count', 0)} 个）",
            "安装目录不完整，重新解压完整包")
    elif ocr_ok is True:
        add("ocr", "资源与引擎", "OCR 引擎", LEVEL_PASS,
            ocr_detail or "区域 OCR 引擎正常", "")
    elif ocr_ok is False:
        add("ocr", "资源与引擎", "OCR 引擎", LEVEL_FAIL,
            f"OCR 引擎异常: {ocr_detail}",
            "重新解压完整包；仍失败请连同本报告反馈")
    else:
        add("ocr", "资源与引擎", "OCR 引擎", LEVEL_WARN,
            "OCR 引擎未验证", "")

    if logs.get("writable") is False:
        add("logs", "资源与引擎", "日志与磁盘", LEVEL_FAIL,
            f"日志目录不可写: {logs.get('dir') or '未知'}"
            f"（{logs.get('error') or '写入失败'}）",
            "检查目录权限/杀软拦截；日志不写会丢失排障依据")
    elif logs.get("free_mb") is not None and logs["free_mb"] < _FREE_DISK_WARN_MB:
        add("logs", "资源与引擎", "日志与磁盘", LEVEL_WARN,
            f"磁盘剩余 {logs['free_mb']:.0f}MB（低于 {_FREE_DISK_WARN_MB}MB）",
            "清理磁盘，避免截图/更新失败")
    elif logs.get("writable"):
        add("logs", "资源与引擎", "日志与磁盘", LEVEL_PASS,
            f"日志目录可写，磁盘剩余 {logs.get('free_mb', 0):.0f}MB", "")
    else:
        add("logs", "资源与引擎", "日志与磁盘", LEVEL_WARN,
            "日志目录探测未执行", "")

    levels = {it["level"] for it in items}
    if LEVEL_FAIL in levels:
        verdict = LEVEL_FAIL
    elif LEVEL_WARN in levels:
        verdict = LEVEL_WARN
    else:
        verdict = LEVEL_PASS
    return verdict, items


# ---------------------------------------------------------------- 状态与报告

def build_state(facts, verdict, items):
    """把事实与评级组装成可持久化/可推送的 state（含环境行）。"""
    app = facts.get("app") or {}
    system = facts.get("system") or {}
    win = facts.get("window") or {}
    summary = {lvl: sum(1 for it in items if it["level"] == lvl)
               for lvl in (LEVEL_FAIL, LEVEL_WARN, LEVEL_PASS,
                           LEVEL_INFO, LEVEL_SKIP)}
    if win:
        window_line = (f"{win.get('title')} | 游戏进程 "
                       f"{win.get('process') or '未知'} "
                       f"提权={_elev_text(win.get('game_elevated'))}")
    else:
        window_line = "未找到游戏窗口"
    screen = system.get("screen")
    env_line = (f"{system.get('windows') or 'Windows 版本未知'} | "
                f"DPI {system.get('dpi') or '未知'} | "
                f"屏幕 {f'{screen[0]}x{screen[1]}' if screen else '未知'} | "
                f"运行形态 {'冻结exe' if app.get('frozen') else '源码'} | "
                f"远程会话 {_elev_text(system.get('remote'))}")
    return {"time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "version": app.get("version") or "",
            "verdict": verdict,
            "verdict_text": _VERDICT_TEXT.get(verdict, verdict),
            "summary": summary,
            "window": window_line,
            "env_line": env_line,
            "items": items}


def build_report_text(state):
    """可复制报告：结论 + 环境 + 逐项（失败/警告在前）+ 修复建议。"""
    s = state.get("summary") or {}
    lines = [
        f"啄木鸟自检报告 v{state.get('version') or ''}",
        f"时间: {state.get('time') or ''}",
        f"结论: {str(state.get('verdict') or '').upper()} — "
        f"{state.get('verdict_text') or ''}"
        f"（失败 {s.get(LEVEL_FAIL, 0)} / 警告 {s.get(LEVEL_WARN, 0)} / "
        f"其它 {s.get(LEVEL_PASS, 0) + s.get(LEVEL_INFO, 0) + s.get(LEVEL_SKIP, 0)}）",
        f"窗口: {state.get('window') or '未找到游戏窗口'}",
        f"环境: {state.get('env_line') or ''}",
        "",
    ]
    order = {LEVEL_FAIL: 0, LEVEL_WARN: 1, LEVEL_PASS: 2,
             LEVEL_INFO: 3, LEVEL_SKIP: 4}
    for it in sorted(state.get("items") or [],
                     key=lambda i: order.get(i.get("level"), 9)):
        lines.append(f"[{str(it.get('level') or '').upper()}] "
                     f"{it.get('group')} / {it.get('name')}: "
                     f"{it.get('detail')}")
        if it.get("fix"):
            lines.append(f"  修复: {it['fix']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 面板混入

class SelfCheckMixin:
    """系统页环境自检的后端（标题图标 → 弹窗结果；混入 ControlWindow）。"""

    def run_self_check(self):
        """一键自检：后台线程采集事实 → 评级 → 持久化 → 回推页面。"""
        if getattr(self, "_self_check_running", False):
            return {"status": "error", "msg": "自检进行中，请稍候"}
        try:
            win = game.find_main_window()
        except Exception:
            win = None
        rid = ""
        try:
            rid = window_registry.selected_role() or user_data.current_role_id()
        except Exception:
            pass
        try:
            task_running = self._tm.is_running(rid) if rid \
                else self._tm.is_running()
        except Exception:
            task_running = False
        self._self_check_running = True
        threading.Thread(target=self._run_self_check,
                         args=(win, task_running),
                         daemon=True, name="self-check").start()
        return {"status": "success", "msg": "自检已开始（约 5~10 秒）"}

    def _run_self_check(self, win, task_running):
        """自检线程体：任何异常都收口为「自检异常」报告，不炸面板。"""
        t0 = time.time()
        try:
            app_utils.log(
                f"[自检] 开始：窗口={'有' if win is not None else '无'} "
                f"任务运行中={task_running}", "SYS")
            facts = collect_facts(win, task_running=task_running,
                                  allow_activate=not task_running)
            verdict, items = evaluate_facts(facts)
            state = build_state(facts, verdict, items)
            state["report"] = build_report_text(state)
            app_utils.kv_save_merged(_LAST_KEY, state)
            level = {LEVEL_PASS: "SYS", LEVEL_WARN: "WARN",
                     LEVEL_FAIL: "ERROR"}.get(verdict, "SYS")
            app_utils.log(
                f"[自检] 完成：{state['verdict_text']}"
                f"（失败 {state['summary'].get(LEVEL_FAIL, 0)} / "
                f"警告 {state['summary'].get(LEVEL_WARN, 0)}，"
                f"{time.time() - t0:.1f}s）", level)
        except Exception as e:  # noqa: BLE001 —— 自检线程不得抛
            import traceback
            app_utils.log(f"[自检] 异常: {e}\n{traceback.format_exc()}", "ERROR")
            state = {"time": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "version": __version__, "verdict": LEVEL_FAIL,
                     "verdict_text": f"自检异常: {e}", "summary": {},
                     "window": "", "env_line": "",
                     "items": [{"key": "error", "group": "自检",
                                "name": "执行异常", "level": LEVEL_FAIL,
                                "detail": str(e), "fix": "请重试；仍失败请反馈"}],
                     }
            state["report"] = build_report_text(state)
            try:
                app_utils.kv_save_merged(_LAST_KEY, state)
            except Exception:
                pass
        finally:
            self._self_check_running = False
        self._push_self_check_result(state)

    def _push_self_check_result(self, state):
        """结果回推页面（onSelfCheckResult，系统页自检卡片渲染）。"""
        if not self.webview_instance:
            return
        try:
            self.webview_instance.evaluate_js(
                "if(window.onSelfCheckResult){window.onSelfCheckResult(%s);}"
                % json.dumps(state, ensure_ascii=False))
        except Exception:
            pass

    def copy_self_check_report(self):
        """把最近一次报告写入系统剪贴板（不依赖页面 clipboard 权限）。"""
        try:
            state = app_utils.kv_read_fresh(_LAST_KEY, None) or {}
        except Exception:
            state = {}
        text = str(state.get("report") or "") if isinstance(state, dict) else ""
        if not text:
            return {"status": "error", "msg": "暂无自检报告，请先运行自检"}
        try:
            import win32clipboard
            import win32con
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(
                    text, win32con.CF_UNICODETEXT)
            finally:
                win32clipboard.CloseClipboard()
        except Exception as e:
            return {"status": "error", "msg": f"复制失败: {e}"}
        return {"status": "success", "msg": "自检报告已复制到剪贴板"}
