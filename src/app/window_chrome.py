"""无边框主窗口的原生窗口行为（最大化工作区约束 + 缩放矩形计算 + 窗口圆角）。

主窗口用 pywebview frameless 去掉系统标题栏后（顶部自绘标题栏），
WinForms 也去掉了系统边框。窗口内容铺满整窗（不再留表单 Padding 外框，
此前 5px 外框看起来像整窗内边距）：

- 边缘缩放：页面识别窗口最外 5px 热区并显示缩放光标，拖拽时把
  「拖动起始矩形 + 鼠标位移」经快通道发回 Python，由 resize_rect 计算
  新矩形后 SetWindowPos（control_window 的 appWindowResize 拦截）；
- 最大化：WM_GETMINMAXINFO 把最大化范围约束到当前显示器工作区（不盖任务栏）；
- 窗口圆角：Win11 优先 DWM 原生圆角（DWMWA_WINDOW_CORNER_PREFERENCE = ROUND），
  Win10 回退 SetWindowRgn 圆角区域（WM_SIZE 随外框重算，最大化/最小化撤销，
  还原恢复）；圆角半径与页面 CSS --r-window 保持一致；安装时清掉
  DwmExtendFrameIntoClientArea 的 1px 扩展玻璃框（pywebview shadow=True 会加上它：
  Win10 圆角区域窗口聚焦时 DWM 会在圆角外画出 1px 直角边框线）；
- WndProc 仍保留 WM_NCHITTEST 边框命中（未被 WebView2 覆盖的表单边缘兜底）。

必须在窗口所属 GUI 线程安装（本模块只做 Win32 调用，不依赖 pythonnet）。
"""
import ctypes
from ctypes import wintypes

# 兜底命中边框宽度（逻辑像素）；页面侧缩放热区同宽
FRAME_BORDER = 5
# 窗口圆角半径（逻辑像素）；与页面 CSS --r-window 保持一致
WINDOW_CORNER_RADIUS = 12

WM_NCHITTEST = 0x0084
WM_GETMINMAXINFO = 0x0024
WM_SIZE = 0x0005
# Win11 DWM 圆角偏好（Win10 1809 不认识该属性，返回错误 → 走圆角窗口区域回退）
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2
HTCLIENT = 1
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17
GWL_WNDPROC = -4
GWL_STYLE = -16
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
WM_SYSCOMMAND = 0x0112
TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
MONITOR_DEFAULTTONEAREST = 2


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class _MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", wintypes.POINT),
        ("ptMaxSize", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("ptMinTrackSize", wintypes.POINT),
        ("ptMaxTrackSize", wintypes.POINT),
    ]


class _MARGINS(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def rounded_region_box(width, height, radius):
    """圆角窗口区域参数 (宽, 高, 直径)；尺寸非法或不圆角返回 None。

    用于 CreateRoundRectRgn：宽高取窗口外框物理像素，半径按 DPI 缩放后
    限制在短边一半以内（半径翻倍为圆角直径）。
    """
    try:
        width = int(width)
        height = int(height)
        radius = int(radius)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0 or radius <= 0:
        return None
    radius = min(radius, width // 2, height // 2)
    if radius <= 0:
        return None
    return width, height, radius * 2


def hit_test_code(dx, dy, width, height, border):
    """窗口内坐标 → 系统缩放命中码；不在边框热区返回 None。

    dx/dy 相对窗口左上角；border 为缩放热区宽度（物理像素）。
    """
    try:
        width = int(width)
        height = int(height)
        dx = int(dx)
        dy = int(dy)
        border = max(1, int(border))
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    left = dx < border
    right = dx >= width - border
    top = dy < border
    bottom = dy >= height - border
    if top and left:
        return HTTOPLEFT
    if top and right:
        return HTTOPRIGHT
    if bottom and left:
        return HTBOTTOMLEFT
    if bottom and right:
        return HTBOTTOMRIGHT
    if left:
        return HTLEFT
    if right:
        return HTRIGHT
    if top:
        return HTTOP
    if bottom:
        return HTBOTTOM
    return None


def resize_rect(left, top, width, height, edge, dx, dy, min_w, min_h):
    """按拖动边缘计算缩放后的窗口矩形 (left, top, right, bottom)（逻辑像素）。

    left/top/width/height 为拖动起始矩形，edge 为被拖动的边（n/s/e/w 组合，
    如 'nw'、'se'），dx/dy 为鼠标位移。触到最小尺寸时停住被拖动的那条边，
    对边不漂移。
    """
    left, top = float(left), float(top)
    right = left + float(width)
    bottom = top + float(height)
    dx, dy = float(dx), float(dy)
    min_w, min_h = float(min_w), float(min_h)
    edge = edge or ""
    if "e" in edge:
        right = max(left + min_w, right + dx)
    elif "w" in edge:
        left = min(right - min_w, left + dx)
    if "s" in edge:
        bottom = max(top + min_h, bottom + dy)
    elif "n" in edge:
        top = min(bottom - min_h, top + dy)
    return left, top, right, bottom


def get_dpi_scale(hwnd):
    """窗口所在显示器的 DPI 缩放系数（96 DPI = 1.0）。"""
    try:
        user32 = ctypes.windll.user32
        dpi = int(user32.GetDpiForWindow(wintypes.HWND(int(hwnd))))
        return dpi / 96.0 if dpi > 0 else 1.0
    except Exception:
        return 1.0


def is_window_maximized(hwnd):
    """窗口当前是否处于最大化状态。"""
    try:
        return bool(ctypes.windll.user32.IsZoomed(wintypes.HWND(int(hwnd))))
    except Exception:
        return False


def get_work_area(hwnd):
    """窗口所在显示器工作区 (left, top, right, bottom)（物理像素）。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        wt = wintypes
        user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
        user32.MonitorFromWindow.restype = wt.HANDLE
        user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(_MONITORINFO)]
        user32.GetMonitorInfoW.restype = wt.BOOL
        monitor = user32.MonitorFromWindow(
            wt.HWND(int(hwnd)), MONITOR_DEFAULTTONEAREST)
        if not monitor:
            return None
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        work = info.rcWork
        return (int(work.left), int(work.top), int(work.right), int(work.bottom))
    except Exception:
        return None


def snap_rect(hwnd, edge):
    """半屏贴靠目标矩形 (left, top, right, bottom)；edge 仅 left/right。"""
    if edge not in ("left", "right"):
        return None
    work = get_work_area(hwnd)
    if not work:
        return None
    left, top, right, bottom = work
    width = right - left
    if width <= 0 or bottom <= top:
        return None
    half = width // 2
    if edge == "left":
        return (left, top, left + half, bottom)
    return (left + half, top, right, bottom)


def set_window_rect(hwnd, left, top, right, bottom):
    """设置窗口外框矩形（物理像素），不改变 Z 序、不激活。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        wt = wintypes
        user32.SetWindowPos.argtypes = [
            wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wt.UINT]
        user32.SetWindowPos.restype = wt.BOOL
        return bool(user32.SetWindowPos(
            wt.HWND(int(hwnd)), None,
            int(left), int(top), int(right - left), int(bottom - top),
            SWP_NOZORDER | SWP_NOACTIVATE))
    except Exception:
        return False


def show_system_menu(hwnd):
    """在鼠标位置弹出系统窗口菜单（必须在其 GUI 线程调用）。"""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        wt = wintypes
        user32.GetSystemMenu.argtypes = [wt.HWND, wt.BOOL]
        user32.GetSystemMenu.restype = wt.HMENU
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
        user32.GetCursorPos.restype = wt.BOOL
        user32.SetForegroundWindow.argtypes = [wt.HWND]
        user32.SetForegroundWindow.restype = wt.BOOL
        user32.TrackPopupMenuEx.argtypes = [
            wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int,
            wt.HWND, ctypes.c_void_p]
        user32.TrackPopupMenuEx.restype = ctypes.c_int
        user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.PostMessageW.restype = wt.BOOL
        h = wt.HWND(int(hwnd))
        menu = user32.GetSystemMenu(h, False)
        if not menu:
            return False
        pt = wt.POINT()
        if not user32.GetCursorPos(ctypes.byref(pt)):
            return False
        user32.SetForegroundWindow(h)
        cmd = user32.TrackPopupMenuEx(
            menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, h, None)
        # 菜单关闭后通知窗口（KB135788：避免菜单残留/失焦）
        user32.PostMessageW(h, 0, 0, 0)
        if cmd:
            user32.PostMessageW(h, WM_SYSCOMMAND, int(cmd) & 0xFFFF, 0)
        return True
    except Exception:
        return False


class FramelessResizeHook:
    """子类化顶层窗口 WndProc：边框缩放命中 + 最大化工作区约束 + 窗口圆角。"""

    def __init__(self, hwnd, border_px=FRAME_BORDER,
                 corner_radius=WINDOW_CORNER_RADIUS):
        self.hwnd = int(hwnd)
        self.border_px = max(1, int(border_px))
        self.corner_radius = max(0, int(corner_radius))
        self._installed = False
        self._use_region = False  # True=Win10 圆角窗口区域回退（Win11 走 DWM 原生圆角）
        self.rounded_by = ""      # 圆角实现：'dwm'（Win11 原生）/ 'region'（Win10 回退）/ ''
        self._gdi32 = None
        self._user32 = None
        self._old_proc = None
        self._proc_ref = None

    # ---- 安装/卸载 ----
    def install(self):
        if self._installed:
            return
        if not hasattr(ctypes, "WinDLL"):
            raise OSError("FramelessResizeHook requires Windows")
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        wt = wintypes
        lresult = ctypes.c_ssize_t
        proc_type = ctypes.WINFUNCTYPE(lresult, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        set_long.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]
        set_long.restype = ctypes.c_void_p
        user32.CallWindowProcW.argtypes = [
            ctypes.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.CallWindowProcW.restype = lresult
        user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
        user32.GetWindowRect.restype = wt.BOOL
        user32.IsZoomed.argtypes = [wt.HWND]
        user32.IsZoomed.restype = wt.BOOL
        user32.IsIconic.argtypes = [wt.HWND]
        user32.IsIconic.restype = wt.BOOL
        user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
        user32.MonitorFromWindow.restype = wt.HANDLE
        user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(_MONITORINFO)]
        user32.GetMonitorInfoW.restype = wt.BOOL
        user32.SetWindowRgn.argtypes = [wt.HWND, ctypes.c_void_p, wt.BOOL]
        user32.SetWindowRgn.restype = ctypes.c_int
        self._set_long = set_long
        self._user32 = user32

        def _proc(hwnd, msg, wparam, lparam):
            try:
                if msg == WM_NCHITTEST:
                    code = self._hit_test(hwnd, lparam)
                    if code is not None:
                        return code
                elif msg == WM_GETMINMAXINFO:
                    self._call_old(hwnd, msg, wparam, lparam)
                    self._clamp_maximized(hwnd, lparam)
                    return 0
                elif msg == WM_SIZE:
                    result = self._call_old(hwnd, msg, wparam, lparam)
                    try:
                        self._apply_round_region(hwnd)
                    except Exception:
                        pass
                    return result
            except Exception:
                pass
            return self._call_old(hwnd, msg, wparam, lparam)

        self._proc_ref = proc_type(_proc)
        old = set_long(self.hwnd, GWL_WNDPROC,
                       ctypes.cast(self._proc_ref, ctypes.c_void_p))
        if not old:
            self._proc_ref = None
            raise ctypes.WinError(ctypes.get_last_error())
        self._old_proc = ctypes.c_void_p(old)
        self._installed = True
        # 补齐系统菜单/最小化/最大化样式位（FormBorderStyle.None 会清掉）：
        # Alt+Space、任务栏右键菜单与 Win+方向键按标准窗口行为工作。
        try:
            user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
            user32.SetWindowLongW.restype = ctypes.c_long
            style = int(user32.GetWindowLongW(self.hwnd, GWL_STYLE)) & 0xFFFFFFFF
            want = style | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
            if want != style:
                user32.SetWindowLongW(self.hwnd, GWL_STYLE, want)
                user32.SetWindowPos.argtypes = [
                    wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                    ctypes.c_int, ctypes.c_int, wt.UINT]
                user32.SetWindowPos(
                    self.hwnd, None, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER |
                    SWP_NOACTIVATE | SWP_FRAMECHANGED)
        except Exception:
            pass
        # 先清掉 pywebview（shadow=True）加的 1px 扩展玻璃框：否则 Win10 圆角区域窗口
        # 聚焦时 DWM 会沿窗口矩形在圆角外画出 1px 直角边框线（失焦虽消失，但聚焦必现）
        self._clear_extended_frame()
        # 窗口圆角：Win11 优先 DWM 原生圆角；Win10（不识别该属性）用圆角窗口区域回退
        try:
            if self.corner_radius > 0:
                dwm_ok = self._enable_dwm_round()
                self._use_region = not dwm_ok
                self.rounded_by = "dwm" if dwm_ok else "region"
                self._apply_round_region(self.hwnd)
        except Exception:
            pass

    def uninstall(self):
        """恢复原窗口过程（窗口销毁/测试清理用；幂等）。"""
        if not self._installed:
            return
        try:
            if self._use_region:
                self._user32.SetWindowRgn(self.hwnd, None, False)
        except Exception:
            pass
        try:
            self._set_long(self.hwnd, GWL_WNDPROC, self._old_proc)
        except Exception:
            pass
        self._installed = False
        self._use_region = False
        self.rounded_by = ""
        self._old_proc = None
        self._proc_ref = None

    # ---- 窗口圆角 ----
    def _clear_extended_frame(self):
        """清除窗口 1px 扩展玻璃框（DwmExtendFrameIntoClientArea 归零）。"""
        try:
            dwmapi = ctypes.WinDLL("dwmapi")
            fn = dwmapi.DwmExtendFrameIntoClientArea
            fn.argtypes = [wintypes.HWND, ctypes.c_void_p]
            fn.restype = ctypes.c_long
            margins = _MARGINS(0, 0, 0, 0)
            fn(wintypes.HWND(self.hwnd), ctypes.byref(margins))
        except Exception:
            pass

    def _enable_dwm_round(self):
        """请求 Win11 DWM 原生圆角；系统不认识该属性（Win10）返回 False。"""
        try:
            dwmapi = ctypes.WinDLL("dwmapi")
            fn = dwmapi.DwmSetWindowAttribute
            fn.argtypes = [wintypes.HWND, wintypes.DWORD,
                           ctypes.c_void_p, wintypes.DWORD]
            fn.restype = ctypes.c_long
            pref = ctypes.c_int(DWMWCP_ROUND)
            hr = fn(wintypes.HWND(self.hwnd),
                    DWMWA_WINDOW_CORNER_PREFERENCE,
                    ctypes.cast(ctypes.byref(pref), ctypes.c_void_p),
                    ctypes.sizeof(pref))
            return int(hr) == 0
        except Exception:
            return False

    def _gdi(self):
        if self._gdi32 is None:
            gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
            gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
            gdi32.CreateRoundRectRgn.restype = ctypes.c_void_p
            gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
            gdi32.DeleteObject.restype = wintypes.BOOL
            self._gdi32 = gdi32
        return self._gdi32

    def _apply_round_region(self, hwnd):
        """按当前窗口外框更新圆角区域；最大化/最小化时撤销（直边贴满工作区）。"""
        if not self._use_region:
            return
        user32 = self._user32
        if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
            user32.SetWindowRgn(hwnd, None, True)
            return
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return
        radius = int(round(self.corner_radius * (get_dpi_scale(hwnd) or 1.0)))
        box = rounded_region_box(
            rect.right - rect.left, rect.bottom - rect.top, radius)
        if not box:
            return
        width, height, diameter = box
        rgn = self._gdi().CreateRoundRectRgn(
            0, 0, width + 1, height + 1, diameter, diameter)
        if rgn and not user32.SetWindowRgn(hwnd, rgn, True):
            # 失败时区域所有权未移交系统，手动释放避免 GDI 句柄泄漏
            try:
                self._gdi().DeleteObject(rgn)
            except Exception:
                pass

    # ---- 消息处理 ----
    def _call_old(self, hwnd, msg, wparam, lparam):
        if self._old_proc is None:
            return 0
        return self._user32.CallWindowProcW(
            self._old_proc, hwnd, msg, wparam, lparam)

    def _hit_test(self, hwnd, lparam):
        user32 = self._user32
        if user32.IsZoomed(hwnd) or user32.IsIconic(hwnd):
            return None
        raw = int(lparam) & 0xFFFFFFFF
        x = ctypes.c_short(raw & 0xFFFF).value
        y = ctypes.c_short((raw >> 16) & 0xFFFF).value
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        return hit_test_code(
            x - rect.left, y - rect.top,
            rect.right - rect.left, rect.bottom - rect.top,
            self.border_px,
        )

    def _clamp_maximized(self, hwnd, lparam):
        user32 = self._user32
        try:
            mmi = _MINMAXINFO.from_address(int(lparam))
            monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
            if not monitor:
                return
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                return
            work, mon_rect = info.rcWork, info.rcMonitor
            mmi.ptMaxPosition.x = work.left - mon_rect.left
            mmi.ptMaxPosition.y = work.top - mon_rect.top
            mmi.ptMaxSize.x = work.right - work.left
            mmi.ptMaxSize.y = work.bottom - work.top
        except Exception:
            pass
