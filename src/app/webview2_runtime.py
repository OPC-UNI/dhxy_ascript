# -*- coding: utf-8 -*-
"""WebView2 运行环境预检与一键自动安装（打包版目标机常见缺失）。

部分电脑（Win10 LTSC 2019 / 精简镜像 / 没装过 Edge 的机器）没有预装
Microsoft Edge WebView2 Runtime：pywebview 会静默回退到 IE/MSHTML 内核，
现代 JS 无法运行，SDK 在 IE 窗口加载后才弹「缺少运行环境」框；且打包版
没有 tkinter，SDK 的安装进度窗做不出来（点完「是」后 1-2 分钟无任何
界面），装完还要求重启。

本模块在创建窗口 / webview.start 之前主动预检：
1. 运行时就绪 → 直接继续；若 pywebview 自己的注册表探测会漏判（非常规
   安装位置 / 注册表视图差异 / .NET 版本门），把找到的运行时目录写入
   webview.settings['WEBVIEW2_RUNTIME_PATH']，避免回退 IE。
2. 缺失 → 询问后下载官方 Evergreen Bootstrapper（约 2MB）并
   `/silent /install` 静默安装（无管理员权限时按官方规则装成 per-user），
   期间显示原生 Win32 进度窗（不依赖 tkinter，也不加载 pythonnet /
   WinForms，避免影响 pywebview 之后的初始化）；装完直接继续启动，
   无需重启。
3. 安装失败 → 给出原因与手动下载指引，并打开官方下载页。

检测口径与官方文档 / pywebview 6.x 一致：注册表
`EdgeUpdate\\Clients\\{F3017226-...}` 的 `pv`（64 位系统 HKLM 在
WOW6432Node 下、per-user 在 HKCU 下），并要求主版本 >= 86（pywebview
的实际判定），同时校验对应目录下的 msedgewebview2.exe 确实存在。
"""
import ctypes
import os
import subprocess
import tempfile
import threading
import time
import webbrowser
import winreg
from ctypes import wintypes

from ..core.app_utils import log

# 官方登记 GUID（与 pywebview 一致）：Evergreen Runtime + Beta/Dev/Canary
_RUNTIME_GUIDS = (
    "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",  # WebView2 Runtime
    "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",  # Beta
    "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}",  # Dev
    "{65C35B14-6C1D-4122-AC46-7148CC9D6497}",  # Canary
)
_MIN_VERSION = (86, 0, 622, 0)  # pywebview 6.x 要求的最低 WebView2 版本
_CLIENT_SUBKEY = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\%s"
_BOOTSTRAPPER_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
DOWNLOAD_PAGE_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"
_BOOTSTRAPPER_NAME = "MicrosoftEdgeWebview2Setup.exe"

# Win32 消息框
_MB_YESNO = 0x04
_MB_ICONWARNING = 0x30
_MB_ICONINFORMATION = 0x40
_IDYES = 6


def _message_box(text, title="啄木鸟", style=_MB_ICONINFORMATION):
    try:
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR,
                                  wintypes.LPCWSTR, wintypes.UINT]
        u.MessageBoxW.restype = ctypes.c_int
        return int(u.MessageBoxW(None, text, title, style))
    except Exception:
        return 0


# ---------------------------------------------------------------- 运行时探测

def _version_tuple(value):
    parts = []
    for piece in str(value or "").strip().split("."):
        try:
            parts.append(int(piece))
        except ValueError:
            break
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts[:4])


def version_supported(value):
    """版本不低于 pywebview 6.x 要求的 86.0.622.0。"""
    return _version_tuple(value) >= _MIN_VERSION


def _read_registry_entries():
    """收集注册表里的 WebView2 登记（pv + location）。读不到静默跳过。"""
    entries = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            for guid in _RUNTIME_GUIDS:
                try:
                    with winreg.OpenKey(
                            hive, _CLIENT_SUBKEY % guid, 0,
                            winreg.KEY_READ | view) as key:
                        pv = str(winreg.QueryValueEx(key, "pv")[0])
                        try:
                            location = str(
                                winreg.QueryValueEx(key, "location")[0])
                        except OSError:
                            location = ""
                        entries.append({"pv": pv, "location": location})
                except OSError:
                    continue
    return entries


def _scan_install_roots():
    """文件系统兜底：注册表登记被清理/损坏时按默认安装目录找运行时。"""
    found = []
    candidates = []
    for env_name in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(env_name)
        if base:
            candidates.append(os.path.join(
                base, "Microsoft", "EdgeWebView", "Application"))
    for root in candidates:
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for name in names:
            if os.path.isfile(os.path.join(root, name,
                                           "msedgewebview2.exe")):
                found.append({"pv": name, "location": root})
    return found


def _runtime_folder(entry):
    """登记项 → 含 msedgewebview2.exe 的运行时目录；无效返回空串。"""
    pv = str(entry.get("pv") or "").strip()
    location = str(entry.get("location") or "").strip()
    if not pv or not location:
        return ""
    folder = os.path.join(location, pv)
    if os.path.isfile(os.path.join(folder, "msedgewebview2.exe")):
        return folder
    return ""


def find_runtime():
    """找可用的 WebView2 运行时 → {'version', 'folder'}；没有返回 None。"""
    entries = []
    try:
        entries.extend(_read_registry_entries())
    except Exception:
        pass
    try:
        entries.extend(_scan_install_roots())
    except Exception:
        pass
    best_key, best = None, None
    for entry in entries:
        pv = str(entry.get("pv") or "").strip()
        if not version_supported(pv):
            continue
        folder = _runtime_folder(entry)
        if not folder:
            continue
        key = _version_tuple(pv)
        if best_key is None or key > best_key:
            best_key = key
            best = {"version": pv, "folder": folder}
    return best


def _dotnet_ok():
    """pywebview 的 .NET Framework >= 4.6.2 前置检查（Release >= 394802）。"""
    try:
        with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full") as key:
            return int(winreg.QueryValueEx(key, "Release")[0]) >= 394802
    except (OSError, ValueError, TypeError):
        return False


def pywebview_detects_runtime():
    """复刻 pywebview 6.x winforms._is_chromium() 的探测（不改任何状态）。

    pywebview 只读 HKCU 默认视图 / HKLM（64 位进程走 WOW6432Node 路径），
    且要求 .NET >= 4.6.2；这里判定「不改设置时 pywebview 是否自己就能
    选中 WebView2」，false 时才需要写入 WEBVIEW2_RUNTIME_PATH 兜底。
    """
    try:
        import webview
        if webview.settings.get("WEBVIEW2_RUNTIME_PATH"):
            return True
    except Exception:
        pass
    if not _dotnet_ok():
        return False
    try:
        from platform import machine
        is_x86 = machine() == "x86"
    except Exception:
        is_x86 = False
    for guid in _RUNTIME_GUIDS:
        for hive, is_hkcu in ((winreg.HKEY_CURRENT_USER, True),
                              (winreg.HKEY_LOCAL_MACHINE, False)):
            if is_x86 or is_hkcu:
                path = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\%s" % guid
            else:
                path = (r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate"
                        r"\Clients\%s" % guid)
            try:
                with winreg.OpenKey(hive, path) as key:
                    pv = str(winreg.QueryValueEx(key, "pv")[0])
            except OSError:
                continue
            # pywebview 的 _is_new_version 实际只比较主版本号
            try:
                if int(pv.split(".")[0]) >= _MIN_VERSION[0]:
                    return True
            except (ValueError, IndexError):
                continue
    return False


def configure_runtime(info=None):
    """pywebview 自己会漏判时，显式把找到的运行时目录交给它。"""
    if info is None:
        info = find_runtime()
    if not info:
        return False
    if pywebview_detects_runtime():
        return True
    try:
        import webview
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = info["folder"]
        log(f"[环境] pywebview 探测未命中，显式指定 WebView2 运行时: "
            f"{info['folder']}", "SYS")
        return True
    except Exception as e:
        log(f"[环境] 指定 WebView2 运行时目录失败: {e!r}", "WARN")
        return False


# ---------------------------------------------------------------- 下载与安装

def _download_bootstrapper(dest):
    """下载官方 Bootstrapper 到 dest；成功返回 None，失败返回错误文本。"""
    import requests
    last_error = "未知错误"
    for _attempt in range(2):
        try:
            with requests.get(_BOOTSTRAPPER_URL, stream=True,
                              timeout=(10, 120)) as resp:
                resp.raise_for_status()
                with open(dest, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=64 * 1024):
                        if chunk:
                            f.write(chunk)
            size = os.path.getsize(dest)
            with open(dest, "rb") as f:
                magic = f.read(2)
            # MZ 魔数已能排除 HTML 错误页；体积门只做下限保护
            # （不止依赖 500KB 等具体数值，防微软后续换更小的安装器误判）
            if magic == b"MZ" and size > 100 * 1024:
                return None
            last_error = f"下载到的安装器异常（{size} 字节）"
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
    return last_error


def _run_bootstrapper(exe_path):
    """静默安装并等待结束；成功返回 None，失败返回错误文本。"""
    try:
        result = subprocess.run(
            [exe_path, "/silent", "/install"], timeout=900,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        return f"安装程序启动失败: {type(e).__name__}: {e}"
    if result.returncode != 0:
        return f"安装程序返回错误码 {result.returncode}"
    return None


def _wait_runtime(timeout=10.0):
    deadline = time.time() + timeout
    while True:
        info = find_runtime()
        if info:
            return info
        if time.time() >= deadline:
            return None
        time.sleep(0.5)


def _install_worker(state):
    """后台线程：下载 → 静默安装 → 复查检测，结果写入 state。"""
    bootstrapper = os.path.join(tempfile.gettempdir(), _BOOTSTRAPPER_NAME)
    try:
        state["phase"] = "正在下载运行环境安装器…"
        err = _download_bootstrapper(bootstrapper)
        if err:
            state["error"] = f"下载安装器失败：{err}"
            return
        state["phase"] = "正在安装运行环境（约 1-2 分钟）…"
        err = _run_bootstrapper(bootstrapper)
        if err:
            state["error"] = err
            return
        state["phase"] = "正在确认安装结果…"
        info = _wait_runtime()
        if not info:
            state["error"] = "安装程序已结束，但仍未检测到 WebView2 运行环境"
            return
        state["ok"] = True
        state["info"] = info
    except Exception as e:  # noqa: BLE001 —— 安装线程不得抛
        state["error"] = f"{type(e).__name__}: {e}"
    finally:
        state["done"] = True
        try:
            os.remove(bootstrapper)
        except OSError:
            pass


# ---------------------------------------------------------------- 安装进度窗
# 原生 Win32 窗口（STATIC 文本 + msctls_progress32 进度条，主线程泵消息）：
# 打包版没有 tkinter；也不用 pythonnet/WinForms，避免提前创建 WinForms
# 窗口导致 pywebview 之后 setup_app() 的 SetCompatibleTextRenderingDefault
# 抛 InvalidOperationException。

_WM_SETFONT = 0x0030
_WM_CLOSE = 0x0010
_WM_DESTROY = 0x0002
_WM_CTLCOLORSTATIC = 0x0138
_COLOR_WINDOW = 5
_WS_POPUP = 0x80000000
_WS_VISIBLE = 0x10000000
_WS_CAPTION = 0x00C00000
_WS_CHILD = 0x40000000
_SS_NOPREFIX = 0x00000080
_PBS_SMOOTH = 0x00000001
_PBM_SETPOS = 0x0402
_ICC_PROGRESS_CLASS = 0x00000020
_PM_REMOVE = 0x0001
_WS_EX_TOPMOST = 0x00000008
_SW_SHOWNORMAL = 1
_COLOR_WINDOW_BRUSH = 6  # COLOR_WINDOW + 1
_IDC_ARROW = 32512
_DEFAULT_GUI_FONT = 17
_ERR_CLASS_ALREADY_EXISTS = 1410
_WINDOW_CLASS = "ZhuoMuNiaoWebView2Install"
_WINDOW_TITLE = "啄木鸟 - 安装运行环境"

_WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
    wintypes.WPARAM, wintypes.LPARAM)


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class _INITCOMMONCONTROLSEX(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("dwICC", wintypes.DWORD)]


def _progress_window_rect(width, height):
    """主屏居中坐标（单测/冒烟可替换为屏幕外坐标）。"""
    try:
        u = ctypes.WinDLL("user32", use_last_error=True)
        sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        return max(0, (sw - width) // 2), max(0, (sh - height) // 2)
    except Exception:
        return 100, 100


def _show_progress_and_wait(state, start_worker):
    """创建原生进度窗并泵消息，直到 state['done']；窗口创建后调用 start_worker。"""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.HWND, wintypes.HANDLE,
        wintypes.HINSTANCE, wintypes.LPVOID]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.SendMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SetWindowTextW.restype = wintypes.BOOL
    user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND,
        wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UpdateWindow.argtypes = [wintypes.HWND]
    # 注意：Win32 导出名没有 W 后缀（AdjustWindowRectEx 本身无字符串参数）
    user32.AdjustWindowRectEx.restype = wintypes.BOOL
    user32.AdjustWindowRectEx.argtypes = [
        ctypes.POINTER(wintypes.RECT), wintypes.DWORD,
        wintypes.BOOL, wintypes.DWORD]
    user32.LoadCursorW.restype = wintypes.HANDLE
    user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user32.GetSysColorBrush.restype = wintypes.HBRUSH
    user32.GetSysColorBrush.argtypes = [ctypes.c_int]
    gdi32.CreateFontW.restype = wintypes.HFONT
    gdi32.CreateFontW.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, wintypes.LPCWSTR]
    gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi32.GetStockObject.restype = wintypes.HANDLE
    gdi32.GetStockObject.argtypes = [ctypes.c_int]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    comctl32.InitCommonControlsEx.restype = wintypes.BOOL
    comctl32.InitCommonControlsEx.argtypes = [
        ctypes.POINTER(_INITCOMMONCONTROLSEX)]

    bg_brush = user32.GetSysColorBrush(_COLOR_WINDOW)  # 文本控件与窗口同白底

    def wnd_proc(hwnd, msg, wparam, lparam):
        if msg == _WM_CLOSE:
            if state.get("done"):
                user32.DestroyWindow(hwnd)
            return 0
        if msg == _WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        if msg == _WM_CTLCOLORSTATIC and bg_brush:
            return bg_brush
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    proc = _WNDPROC(wnd_proc)  # 必须全程持有引用，防 GC 后回调失效
    hinst = kernel32.GetModuleHandleW(None)
    wc = _WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
    wc.lpfnWndProc = proc
    wc.hInstance = hinst
    wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(_IDC_ARROW))
    wc.hbrBackground = ctypes.c_void_p(_COLOR_WINDOW_BRUSH)
    wc.lpszClassName = _WINDOW_CLASS
    if not user32.RegisterClassExW(ctypes.byref(wc)) and \
            ctypes.get_last_error() != _ERR_CLASS_ALREADY_EXISTS:
        raise OSError(f"RegisterClassExW 失败: "
                      f"{ctypes.get_last_error()}")

    style = _WS_POPUP | _WS_CAPTION | _WS_VISIBLE
    ex_style = _WS_EX_TOPMOST
    client_w, client_h = 452, 138
    rect = wintypes.RECT(0, 0, client_w, client_h)
    user32.AdjustWindowRectEx(ctypes.byref(rect), style, False, ex_style)
    win_w = rect.right - rect.left
    win_h = rect.bottom - rect.top
    x, y = _progress_window_rect(win_w, win_h)
    hwnd = user32.CreateWindowExW(
        ex_style, _WINDOW_CLASS, _WINDOW_TITLE, style,
        x, y, win_w, win_h, None, None, hinst, None)
    if not hwnd:
        raise OSError(f"CreateWindowExW 失败: {ctypes.get_last_error()}")

    font = 0
    msg = wintypes.MSG()

    def pump():
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0,
                                  _PM_REMOVE):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    try:
        font = gdi32.CreateFontW(
            -12, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0,
            "Microsoft YaHei UI")
        if not font:
            font = gdi32.GetStockObject(_DEFAULT_GUI_FONT)

        def add_static(text, sx, sy, sw, sh):
            handle = user32.CreateWindowExW(
                0, "STATIC", text,
                _WS_CHILD | _WS_VISIBLE | _SS_NOPREFIX,
                sx, sy, sw, sh, hwnd, None, hinst, None)
            if handle and font:
                user32.SendMessageW(handle, _WM_SETFONT, font, 1)
            return handle

        add_static("正在安装 Microsoft Edge WebView2 运行环境",
                   24, 18, 404, 24)
        phase_label = add_static("正在准备安装…", 24, 44, 404, 22)
        add_static("约需 1-2 分钟（需要联网），安装完成后程序将自动继续启动。",
                   24, 108, 404, 20)

        icc = _INITCOMMONCONTROLSEX()
        icc.dwSize = ctypes.sizeof(_INITCOMMONCONTROLSEX)
        icc.dwICC = _ICC_PROGRESS_CLASS
        comctl32.InitCommonControlsEx(ctypes.byref(icc))
        bar = user32.CreateWindowExW(
            0, "msctls_progress32", None,
            _WS_CHILD | _WS_VISIBLE | _PBS_SMOOTH,
            24, 78, 404, 22, hwnd, None, hinst, None)

        user32.ShowWindow(hwnd, _SW_SHOWNORMAL)
        user32.UpdateWindow(hwnd)
        start_worker()

        started = time.time()
        last_phase = None
        while not state.get("done"):
            pump()
            phase = str(state.get("phase") or "")
            if phase != last_phase and phase_label:
                user32.SetWindowTextW(phase_label, phase or "正在准备…")
                last_phase = phase
            if bar:
                # 往返式进度动画（不依赖系统 marquee 支持）
                tri = abs(((time.time() - started) * 0.8) % 2.0 - 1.0)
                user32.SendMessageW(bar, _PBM_SETPOS,
                                    int(15 + 70 * tri), 0)
            time.sleep(0.03)
    finally:
        user32.DestroyWindow(hwnd)
        pump()
        if font:
            gdi32.DeleteObject(font)


def _run_install_with_ui():
    """带进度窗执行安装；进度窗不可用时退化为无窗口等待。"""
    state = {"phase": "正在准备安装…", "done": False,
             "ok": False, "error": "", "info": None}
    worker = threading.Thread(target=_install_worker, args=(state,),
                              daemon=True, name="webview2-install")
    started = {"flag": False}

    def start_worker():
        worker.start()
        started["flag"] = True

    try:
        _show_progress_and_wait(state, start_worker)
    except Exception as e:  # noqa: BLE001 —— 进度窗失败不能阻断安装
        log(f"[环境] WebView2 安装进度窗不可用（{e!r}），改为静默安装", "WARN")
        if not started["flag"]:
            try:
                start_worker()
            except Exception as e2:  # noqa: BLE001
                log(f"[环境] 无法启动 WebView2 安装线程: {e2!r}", "ERROR")
                state["error"] = state["error"] or f"无法启动安装线程: {e2}"
                state["done"] = True
    if started["flag"]:
        worker.join()
    return state


# ---------------------------------------------------------------- 启动预检入口

def ensure_ready(interactive=True):
    """启动前确保 WebView2 可用；返回 True 表示可以继续启动程序。"""
    info = find_runtime()
    if info:
        configure_runtime(info)
        return True
    log("[环境] 未检测到 Microsoft Edge WebView2 运行环境", "WARN")
    if not interactive:
        return False
    choice = _message_box(
        "本软件需要 Microsoft Edge WebView2 运行环境，当前电脑尚未安装。\n\n"
        "是否现在自动下载并安装？（约 1-2 分钟，需要联网）\n"
        "安装完成后程序会自动继续启动，无需重启。",
        "缺少运行环境", _MB_YESNO | _MB_ICONWARNING)
    if choice != _IDYES:
        _message_box(
            "已取消。缺少 Microsoft Edge WebView2 运行环境，软件无法启动。\n"
            "请手动安装后重试：\n" + DOWNLOAD_PAGE_URL,
            "啄木鸟", _MB_ICONINFORMATION)
        return False
    log("[环境] 开始自动下载安装 WebView2 运行环境", "SYS")
    state = _run_install_with_ui()
    # 以「现在能否检出运行时」为准：安装器返回非 0 但其实装好了
    # （或并发实例已装好）也按成功继续启动
    info = state.get("info") or find_runtime()
    if info:
        configure_runtime(info)
        version = info.get("version") if info else "未知版本"
        log(f"[环境] WebView2 运行环境安装完成: {version}", "SYS")
        return True
    err = state.get("error") or "未知错误"
    log(f"[环境] WebView2 运行环境自动安装失败: {err}", "ERROR")
    _message_box(
        "自动安装 WebView2 运行环境失败：\n" + err + "\n\n"
        "请手动下载并安装 Microsoft Edge WebView2 运行时后重新启动程序：\n"
        + DOWNLOAD_PAGE_URL + "\n\n即将打开下载页面。",
        "缺少运行环境", _MB_ICONWARNING)
    try:
        webbrowser.open(DOWNLOAD_PAGE_URL)
    except Exception:
        pass
    return False
