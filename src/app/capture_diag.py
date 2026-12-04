# -*- coding: utf-8 -*-
"""截屏通道诊断（集成版）：四通道对比 + 环境事实，结果逐行走日志回调。

高级设置-「截屏通道诊断」按钮使用。与 scripts/capture_diag.py（独立版：
自写 utf-8 日志文件与 BMP，供无 App 环境的异机直接运行）同源——
通道代码修改时两处需同步。

只读操作（截图/系统信息查询），不点击不按键；allow_activate=True 时
额外尝试把游戏窗口置前并复测 A/C 通道——任务运行中调用方应传 False
避免抢前台干扰任务。

通道：
  A. PrintWindow(flags=3 = PW_CLIENTONLY | PW_RENDERFULLCONTENT)  产品现状路径
  B. PrintWindow(flags=0)                                         WM_PRINT 路径
  C. 窗口区域 BitBlt（GetWindowDC + BitBlt，屏幕拷贝语义）
  D. 全屏 BitBlt（GetDC(NULL) + BitBlt，验证屏幕本身是否有画面）

判定（与 App 自检同阈值：三通道均 <16 的像素占比 >50% 判黑帧）：
  A 有画面         → 未复现黑帧
  A 黑、C 有画面   → 屏幕有画面但 PrintWindow 拿不到（呈现路径/DWM 合成问题）
  A 黑、C 黑、D 有画面 → 游戏窗口本身未渲染或被全黑覆盖
  A/C/D 全黑       → 屏幕本身无画面（显示器/会话问题）
  B 有画面而 A 黑  → 游戏响应 WM_PRINT，可作优先兜底通道
"""
import ctypes
import struct
import time
import winreg
from ctypes import wintypes

# ---------------------------------------------------------------- Win32 绑定

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
PW_CLIENTONLY = 1
PW_RENDERFULLCONTENT = 2
GWL_STYLE = -16
GWL_EXSTYLE = -20
TOKEN_QUERY = 0x0008
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_ELEVATION = 20
SM_REMOTESESSION = 4096
# 与 App 自检同阈值：三通道均 <16 的像素占比 >50% 判黑帧
BLACK_THRESHOLD = 50


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("DeviceName", ctypes.c_wchar * 32),
                ("DeviceString", ctypes.c_wchar * 128), ("StateFlags", wintypes.DWORD),
                ("DeviceID", ctypes.c_wchar * 128), ("DeviceKey", ctypes.c_wchar * 128)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                ("szDevice", ctypes.c_wchar * 32)]


def _setup_prototypes():
    u, g, k, a, d = user32, gdi32, kernel32, advapi32, dwmapi

    u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u.GetWindowTextLengthW.restype = ctypes.c_int
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, ctypes.c_int]
    u.GetWindowTextW.restype = ctypes.c_int
    u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, ctypes.c_int]
    u.GetClassNameW.restype = ctypes.c_int
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.IsWindowVisible.restype = wintypes.BOOL
    u.IsIconic.argtypes = [wintypes.HWND]
    u.IsIconic.restype = wintypes.BOOL
    u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u.GetWindowRect.restype = wintypes.BOOL
    u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u.GetClientRect.restype = wintypes.BOOL
    u.GetWindowDC.argtypes = [wintypes.HWND]
    u.GetWindowDC.restype = wintypes.HDC
    u.GetDC.argtypes = [wintypes.HWND]
    u.GetDC.restype = wintypes.HDC
    u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    u.ReleaseDC.restype = ctypes.c_int
    u.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_uint]
    u.PrintWindow.restype = wintypes.BOOL
    u.GetForegroundWindow.argtypes = []
    u.GetForegroundWindow.restype = wintypes.HWND
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.SetForegroundWindow.restype = wintypes.BOOL
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    u.GetSystemMetrics.argtypes = [ctypes.c_int]
    u.GetSystemMetrics.restype = ctypes.c_int
    u.GetDpiForSystem.argtypes = []
    u.GetDpiForSystem.restype = ctypes.c_uint
    u.EnumDisplayDevicesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                      ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD]
    u.EnumDisplayDevicesW.restype = wintypes.BOOL
    u.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
    u.GetMonitorInfoW.restype = wintypes.BOOL

    g.CreateCompatibleDC.argtypes = [wintypes.HDC]
    g.CreateCompatibleDC.restype = wintypes.HDC
    g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    g.SelectObject.restype = wintypes.HGDIOBJ
    g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    g.DeleteObject.restype = wintypes.BOOL
    g.DeleteDC.argtypes = [wintypes.HDC]
    g.DeleteDC.restype = wintypes.BOOL
    g.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int,
                         wintypes.DWORD]
    g.BitBlt.restype = wintypes.BOOL
    g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, ctypes.c_uint,
                            ctypes.c_uint, ctypes.c_void_p,
                            ctypes.POINTER(BITMAPINFO), ctypes.c_uint]
    g.GetDIBits.restype = ctypes.c_int

    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    k.GetCurrentProcess.argtypes = []
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                             wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    k.QueryFullProcessImageNameW.restype = wintypes.BOOL

    a.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                   ctypes.POINTER(wintypes.HANDLE)]
    a.OpenProcessToken.restype = wintypes.BOOL
    a.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                      wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    a.GetTokenInformation.restype = wintypes.BOOL

    d.DwmIsCompositionEnabled.argtypes = [ctypes.POINTER(wintypes.BOOL)]
    d.DwmIsCompositionEnabled.restype = ctypes.c_int

    try:
        get_lp = getattr(u, "GetWindowLongPtrW")
    except AttributeError:
        get_lp = u.GetWindowLongW
    get_lp.argtypes = [wintypes.HWND, ctypes.c_int]
    get_lp.restype = ctypes.c_ssize_t
    return get_lp


_get_window_long = _setup_prototypes()

_MonitorEnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

# ---------------------------------------------------------------- 环境事实

def win_text(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def win_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def windows_version():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            name = winreg.QueryValueEx(k, "ProductName")[0]
            build = winreg.QueryValueEx(k, "CurrentBuildNumber")[0]
            try:
                disp = winreg.QueryValueEx(k, "DisplayVersion")[0]
            except OSError:
                disp = ""
            return f"{name}{(' ' + disp) if disp else ''} build {build}"
    except OSError:
        return "读取失败"


def process_is_elevated(proc_handle):
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(proc_handle, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        val = wintypes.DWORD()
        ret = wintypes.DWORD()
        if not advapi32.GetTokenInformation(token, TOKEN_ELEVATION, ctypes.byref(val),
                                            ctypes.sizeof(val), ctypes.byref(ret)):
            return None
        return bool(val.value)
    finally:
        kernel32.CloseHandle(token)


def process_path(pid):
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(32768)
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return None
        return buf.value
    finally:
        kernel32.CloseHandle(h)


def appcompat_layers(exe_path):
    """注册表里为该 exe 设置的兼容模式层（以兼容模式运行等）。"""
    hits = []
    roots = ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM"))
    views = ((0, ""), (winreg.KEY_WOW64_64KEY, "64"), (winreg.KEY_WOW64_32KEY, "32"))
    for base, base_name in roots:
        for view, tag in views:
            try:
                with winreg.OpenKey(
                        base,
                        r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers",
                        0, winreg.KEY_READ | view) as k:
                    i = 0
                    while True:
                        try:
                            vn, vv, _ = winreg.EnumValue(k, i)
                        except OSError:
                            break
                        if vn.lower() == (exe_path or "").lower():
                            hits.append(f"{base_name}/Layers{('/' + tag) if tag else ''}: {vv}")
                        i += 1
            except OSError:
                pass
    return hits or ["无（未设置兼容模式）"]


def overlay_test_mode():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\Dwm",
                            0, winreg.KEY_READ) as k:
            return str(winreg.QueryValueEx(k, "OverlayTestMode")[0])
    except OSError:
        return "未设置（系统默认，MPO 按驱动规则启用）"


def display_adapters():
    res = []
    i = 0
    while True:
        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(dd)
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
            break
        if dd.StateFlags & 0x1:  # DISPLAY_DEVICE_ACTIVE
            res.append(f"{dd.DeviceString} | {dd.DeviceID}")
        i += 1
    return res or ["枚举失败"]


def list_monitors():
    out = []

    @_MonitorEnumProc
    def cb(hmon, _hdc, _rect, _lparam):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            out.append(f"矩形=({r.left},{r.top},{r.right},{r.bottom}) "
                       f"主屏={'是' if info.dwFlags & 0x1 else '否'} 设备={info.szDevice}")
        return True

    user32.EnumDisplayMonitors(None, None, cb, 0)
    return out or ["枚举失败"]


def describe_foreground():
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "无前台窗口（句柄为空）"
    return f"hwnd={hwnd:#x} 类名={win_class(hwnd)!r} 标题={win_text(hwnd)!r}"


# ---------------------------------------------------------------- 截屏通道

def _frame_stats(data, w, h):
    n = w * h
    if n <= 0:
        return {"w": w, "h": h, "mean": 0.0, "black": 0.0, "bright": 0.0}
    try:
        # 向量化快路径：整窗 1.1M/全屏 2.1M 像素的逐素 Python 循环约
        # 1~3 秒，自检（四通道 + 激活复测）会明显超时。判定与下方循环
        # 完全等价（三通道均 <16 判黑、均 ≥200 判亮）。
        import numpy as np
        a = np.frombuffer(data, dtype=np.uint8, count=n * 4).reshape(h, w, 4)
        rgb = a[:, :, :3]
        return {"w": w, "h": h,
                "mean": float(rgb.astype(np.float32).mean()),
                "black": float((rgb < 16).all(axis=2).mean() * 100.0),
                "bright": float((rgb >= 200).all(axis=2).mean() * 100.0)}
    except Exception:
        pass  # numpy 缺失/字节数异常：回退逐素统计
    s_r = s_g = s_b = 0
    black = 0
    bright = 0
    for i in range(0, len(data), 4):
        b = data[i]
        g = data[i + 1]
        r = data[i + 2]
        s_b += b
        s_g += g
        s_r += r
        if b < 16 and g < 16 and r < 16:
            black += 1
        elif r >= 200 and g >= 200 and b >= 200:
            bright += 1
    return {"w": w, "h": h,
            "mean": (s_r + s_g + s_b) / (3 * n) if n else 0.0,
            "black": black / n * 100 if n else 0.0,
            "bright": bright / n * 100 if n else 0.0}


def _get_bits(mem, bmp, w, h):
    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = h  # 正数：自下而上（与 BMP 落盘同序；统计与顺序无关）
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    got = gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
    return buf.raw, got


def _log_stats(log_fn, label, stats):
    if stats is None:
        log_fn(f"[{label}] 像素统计失败")
        return
    log_fn(f"[{label}] 像素: {stats['w']}x{stats['h']} mean={stats['mean']:.1f} "
           f"黑帧比例={stats['black']:.1f}% 亮区比例={stats['bright']:.1f}%")


def capture_printwindow(hwnd, flags, label, log_fn):
    cl = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cl))
    w, h = cl.right, cl.bottom
    if w <= 0 or h <= 0:
        log_fn(f"[{label}] 客户端区无效 {w}x{h}，跳过")
        return None
    hdc = user32.GetWindowDC(hwnd)
    if not hdc:
        log_fn(f"[{label}] GetWindowDC 失败 err={ctypes.get_last_error()}")
        return None
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        t0 = time.perf_counter()
        ok = user32.PrintWindow(hwnd, mem, flags)
        dt = (time.perf_counter() - t0) * 1000
        err = ctypes.get_last_error() if not ok else 0
        data, got = _get_bits(mem, bmp, w, h)
        stats = _frame_stats(data, w, h)
        log_fn(f"[{label}] PrintWindow(flags={flags}) 返回={'TRUE' if ok else 'FALSE'} "
               f"err={err} 耗时={dt:.1f}ms GetDIBits={got}")
        _log_stats(log_fn, label, stats)
        if stats is not None:
            # ok/err 供结构化调用方（自检）区分「调用失败」与「真黑帧」
            stats = dict(stats, ok=bool(ok), err=int(err))
        return stats
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(hwnd, hdc)


def _capture_bitblt(hdc, w, h, label, log_fn, release_hdc, release_hwnd):
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        t0 = time.perf_counter()
        ok = gdi32.BitBlt(mem, 0, 0, w, h, hdc, 0, 0, SRCCOPY | CAPTUREBLT)
        dt = (time.perf_counter() - t0) * 1000
        err = ctypes.get_last_error() if not ok else 0
        data, got = _get_bits(mem, bmp, w, h)
        stats = _frame_stats(data, w, h)
        log_fn(f"[{label}] BitBlt 返回={'TRUE' if ok else 'FALSE'} err={err} "
               f"耗时={dt:.1f}ms GetDIBits={got}")
        _log_stats(log_fn, label, stats)
        if stats is not None:
            stats = dict(stats, ok=bool(ok), err=int(err))
        return stats
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        if release_hdc:
            user32.ReleaseDC(release_hwnd, hdc)


def capture_window_bitblt(hwnd, label, log_fn):
    wr = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(wr))
    w, h = wr.right - wr.left, wr.bottom - wr.top
    hdc = user32.GetWindowDC(hwnd)
    if not hdc:
        log_fn(f"[{label}] GetWindowDC 失败 err={ctypes.get_last_error()}")
        return None
    return _capture_bitblt(hdc, w, h, label, log_fn, release_hdc=True, release_hwnd=hwnd)


def capture_screen_bitblt(label, log_fn):
    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    hdc = user32.GetDC(None)
    if not hdc:
        log_fn(f"[{label}] GetDC(NULL) 失败 err={ctypes.get_last_error()}")
        return None
    return _capture_bitblt(hdc, w, h, label, log_fn, release_hdc=True, release_hwnd=None)


# ---------------------------------------------------------------- 主流程

def _noop(_msg):
    """默认日志回调（结构化调用方不需要逐行输出时使用）。"""


def probe_channels(hwnd, allow_activate=False, log_fn=None,
                   restore_foreground=False):
    """四通道探测 + 可选激活复测，返回结构化结果（诊断按钮与自检共用）。

    返回 {"iconic", "client", "a", "b", "c", "d", "activated"}：
    各通道为 capture_* 的统计 dict（含 ok/err/black/mean），失败为
    None；activated 仅在 allow_activate 且窗口非最小化时非 None
    （{"ok", "fg_is_game", "a2", "c2"}）。restore_foreground=True 时
    激活复测后尽力把前台还给原窗口（自检用；诊断按钮保持原行为）。
    """
    if log_fn is None:
        log_fn = _noop
    cl = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cl))
    iconic = bool(user32.IsIconic(hwnd))
    prev_fg = user32.GetForegroundWindow() if restore_foreground else 0

    log_fn("---- 截屏通道对比 ----")
    if iconic:
        log_fn("注意：游戏窗口当前最小化，此时各通道黑帧属预期，请恢复窗口后重测")
    time.sleep(0.3)
    a = capture_printwindow(hwnd, PW_CLIENTONLY | PW_RENDERFULLCONTENT,
                            "A 现状路径", log_fn)
    time.sleep(0.3)
    b = capture_printwindow(hwnd, 0, "B WM_PRINT 路径", log_fn)
    time.sleep(0.3)
    c = capture_window_bitblt(hwnd, "C 窗口 BitBlt", log_fn)
    time.sleep(0.3)
    d = capture_screen_bitblt("D 全屏 BitBlt", log_fn)

    activated = None
    if allow_activate and not iconic:
        log_fn("---- 激活游戏窗口后复测 ----")
        activated_ok = bool(user32.SetForegroundWindow(hwnd))
        time.sleep(0.8)
        fg_after = user32.GetForegroundWindow()
        log_fn(f"SetForegroundWindow 返回={'TRUE' if activated_ok else 'FALSE'} | "
               f"激活后前台: {'游戏窗口' if fg_after == hwnd else describe_foreground()}")
        after_a = capture_printwindow(hwnd, PW_CLIENTONLY | PW_RENDERFULLCONTENT,
                                      "A2 激活后现状路径", log_fn)
        time.sleep(0.3)
        after_c = capture_window_bitblt(hwnd, "C2 激活后窗口 BitBlt", log_fn)
        activated = {"ok": activated_ok, "fg_is_game": fg_after == hwnd,
                     "a2": after_a, "c2": after_c}
        if restore_foreground and prev_fg and prev_fg != hwnd \
                and user32.IsWindow(prev_fg):
            try:
                user32.SetForegroundWindow(prev_fg)
                log_fn("已恢复原前台窗口")
            except Exception:
                pass
    else:
        log_fn("跳过激活复测" + ("（窗口最小化）" if iconic else "（任务运行中）"))
    return {"iconic": iconic, "client": (int(cl.right), int(cl.bottom)),
            "a": a, "b": b, "c": c, "d": d, "activated": activated}


def run_diag(hwnd, log_fn, allow_activate=True):
    """对 hwnd 执行四通道截屏诊断 + 环境事实，逐行 log_fn(msg)。

    msg 不含时间戳与级别，由调用方统一包装写入日志系统。返回
    (ok, info)：ok 为诊断是否完整跑完，info 为一行结论文案。
    """
    log_fn("==== 截屏通道诊断开始 ====")
    log_fn(f"Windows: {windows_version()}")
    log_fn(f"远程会话: {bool(user32.GetSystemMetrics(SM_REMOTESESSION))} | "
           f"系统 DPI: {user32.GetDpiForSystem()} | 屏幕: "
           f"{user32.GetSystemMetrics(0)}x{user32.GetSystemMetrics(1)}")
    for m in list_monitors():
        log_fn(f"显示器: {m}")
    for a in display_adapters():
        log_fn(f"显卡: {a}")
    dwm_on = wintypes.BOOL()
    dwmapi.DwmIsCompositionEnabled(ctypes.byref(dwm_on))
    log_fn(f"DWM 合成: {'开启' if dwm_on.value else '关闭'} | "
           f"MPO OverlayTestMode: {overlay_test_mode()}")
    self_elev = process_is_elevated(kernel32.GetCurrentProcess())
    log_fn(f"App 进程: 提权={'是' if self_elev else '否' if self_elev is not None else '未知'}")

    wr = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(wr))
    cl = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(cl))
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    iconic = bool(user32.IsIconic(hwnd))
    style = _get_window_long(hwnd, GWL_STYLE)
    exstyle = _get_window_long(hwnd, GWL_EXSTYLE)
    log_fn(f"游戏窗口: hwnd={hwnd:#x} 类名={win_class(hwnd)!r} 标题={win_text(hwnd)!r}")
    log_fn(f"  窗口矩形=({wr.left},{wr.top},{wr.right},{wr.bottom}) "
           f"客户端={cl.right}x{cl.bottom} 最小化={'是' if iconic else '否'} "
           f"style={style:#x} exstyle={exstyle:#x} PID={pid.value}")

    exe_path = process_path(pid.value)
    game_elev = None
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if hproc:
        game_elev = process_is_elevated(hproc)
        kernel32.CloseHandle(hproc)
    log_fn(f"游戏进程: 路径={exe_path or '读取失败'} 提权="
           f"{'是' if game_elev else '否' if game_elev is not None else '未知'}")
    if exe_path:
        for layer in appcompat_layers(exe_path):
            log_fn(f"兼容模式: {layer}")
    log_fn(f"当前前台窗口: {describe_foreground()}")

    ch = probe_channels(hwnd, allow_activate=allow_activate, log_fn=log_fn)
    a, b, c, d = ch["a"], ch["b"], ch["c"], ch["d"]
    activated = ch["activated"]
    after_a = activated["a2"] if activated else None
    after_c = activated["c2"] if activated else None
    activated_ok = activated["ok"] if activated else None

    # ---- 判定 ----
    pa = a["black"] if a else None
    pb = b["black"] if b else None
    pc = c["black"] if c else None
    pd = d["black"] if d else None
    parts = []
    if iconic:
        parts.append("游戏窗口最小化，黑帧属预期，请恢复窗口后重测")
    elif pa is not None and pa < BLACK_THRESHOLD:
        parts.append("未复现黑帧（A 通道有画面）")
    else:
        if pc is not None and pc < BLACK_THRESHOLD:
            parts.append("屏幕窗口区域有画面但 PrintWindow 拿不到（呈现路径/DWM 合成问题）")
        elif pd is not None and pd < BLACK_THRESHOLD:
            parts.append("全屏有画面但窗口区域黑（游戏窗口未渲染或被全黑覆盖）")
        elif pa is not None:
            parts.append("屏幕与窗口区域均无画面（显示器/会话问题，与截屏方式无关）")
        else:
            parts.append("截屏通道全部失败（窗口 DC 获取异常）")
    if pb is not None and pb < BLACK_THRESHOLD and (pa is None or pa >= BLACK_THRESHOLD):
        parts.append("PrintWindow(flags=0) 有画面，可作优先兜底通道")
    if game_elev and self_elev is False:
        parts.append("游戏进程已提权（可解释未在前台/激活失败）")
    if activated_ok is False:
        parts.append("无法把游戏窗口置前（提权差异或前台锁）")
    elif activated_ok is True:
        a2pct = f"{after_a['black']:.1f}%" if after_a else "N/A"
        c2pct = f"{after_c['black']:.1f}%" if after_c else "N/A"
        parts.append(f"激活正常，激活后 A 黑帧比例={a2pct} C={c2pct}")
    info = "；".join(parts) if parts else "诊断完成"
    log_fn(f"==== 诊断结束: {info} ====")
    return True, info
