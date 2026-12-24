# -*- coding: utf-8 -*-
"""局域网统一管理：控制窗口面板 API 与宿主能力注入。

LanApiMixin 提供本机面板的「局域网统一管理」卡片/配对弹窗所需方法
（exposed 到页面 callPython）；_ControlLanHost 把控制窗口的多窗口
操作能力注入 LanService（与消息服务同样只走面板既有入口与护栏）。
"""
import base64
import io
import json
import os
import webbrowser
from typing import Any, cast

from ..core import app_utils
from ..core.settings import (load_lan_service_enabled,
                             save_lan_service_enabled)
from ..device import game
from . import env_check
from .host_contract import ControlHost


def _capture_role_window(cw, role_id, hwnd=None, preview=False,
                         max_width=720, quality=72):
    """截取指定角色/句柄的游戏窗口（不抢焦点；不改变当前选中窗口）。

    preview=True 输出缩略 JPEG（实时预览用：降分辨率 + 有损压缩减小带宽）；
    否则输出 PNG（按需高清截图 / 现有 capture API）。
    """
    lock = getattr(cw, "_capture_lock", None)
    acquired = True
    if lock is not None:
        if preview:
            # 预览/视频流允许短暂等待，减少与主面板截屏争抢导致的掉帧
            acquired = lock.acquire(timeout=0.15)
        else:
            acquired = lock.acquire(blocking=False)
        if not acquired:
            return {"ok": False, "reason": "busy",
                    "detail": "已有截图操作进行中，请稍后重试"}
    try:
        wins = game.list_main_windows()
        target = None
        try:
            want_hwnd = int(hwnd or 0)
        except (TypeError, ValueError):
            want_hwnd = 0
        if want_hwnd:
            for win in wins:
                if int(getattr(win, "hwnd", 0) or 0) == want_hwnd:
                    target = win
                    break
        rid = str(role_id or "")
        if target is None and rid:
            for win in wins:
                if str(game.window_role_id(win) or "") == rid:
                    target = win
                    break
        if target is None:
            return {"ok": False, "reason": "no_window",
                    "detail": "未找到该角色的游戏窗口"}
        win_hwnd = int(getattr(target, "hwnd", 0) or 0)
        try:
            import win32gui
            if win_hwnd and win32gui.IsIconic(win_hwnd):
                return {"ok": False, "reason": "minimized",
                        "detail": "游戏窗口已最小化，请恢复窗口后再截图"}
        except Exception:
            pass
        img = target.capture(force_activate=False)
        if img is None:
            return {"ok": False, "reason": "capture_failed",
                    "detail": "截图失败"}
        buffer = io.BytesIO()
        if preview:
            # 预览/视频流：跳过全帧 numpy 黑帧统计（实测 ~20ms/帧）并把缩放
            # 算法降为 BILINEAR，把单帧耗时留给截屏与编码（目标 15fps）
            try:
                from PIL import Image
                out = cast(Any, img)
                orig_w = int(getattr(out, "width", 0) or 0)
                orig_h = int(getattr(out, "height", 0) or 0)
                if getattr(out, "mode", "RGB") != "RGB":
                    out = out.convert("RGB")
                try:
                    max_w = max(240, min(1280, int(max_width or 720)))
                except (TypeError, ValueError):
                    max_w = 720
                try:
                    q = max(40, min(90, int(quality or 72)))
                except (TypeError, ValueError):
                    q = 72
                width = int(getattr(out, "width", 0) or 0)
                height = int(getattr(out, "height", 0) or 0)
                if width > max_w:
                    ratio = max_w / float(width)
                    out = out.resize((max_w, max(1, int(round(height * ratio)))),
                                     Image.BILINEAR)
                out.save(buffer, format="JPEG", quality=q, optimize=False)
                return {"ok": True, "image": buffer.getvalue(),
                        "mime": "image/jpeg",
                        "w": orig_w or int(getattr(out, "width", 0) or 0),
                        "h": orig_h or int(getattr(out, "height", 0) or 0),
                        "preview_w": int(getattr(out, "width", max_w)),
                        "preview_h": int(getattr(out, "height", 0) or 0),
                        "black_ratio": 0.0, "black": False}
            except Exception as e:
                return {"ok": False, "reason": "encode_failed",
                        "detail": str(e)}
        stats = env_check.frame_stats(img)
        base = {"ok": True, "w": stats["w"], "h": stats["h"],
                "black_ratio": stats["black_ratio"],
                "black": stats["black_ratio"] >
                         env_check._BLACK_RATIO_THRESHOLD}
        cast(Any, img).save(buffer, format="PNG")
        return {**base, "image": buffer.getvalue(), "mime": "image/png"}
    except Exception as e:
        return {"ok": False, "reason": "error", "detail": str(e)}
    finally:
        if lock is not None and acquired:
            lock.release()


class _ControlLanHost:
    """LanService 的主进程能力注入（服务不 import UI）。"""

    def __init__(self, cw):
        self._cw = cw

    def log(self, msg, level="SYS"):
        try:
            app_utils.log(msg, level)
        except Exception:
            pass
        try:
            self._cw.add_logs([msg])
        except Exception:
            pass

    # ---- 状态 ----

    def fleet_state(self):
        return self._cw.get_fleet_state()

    def schemes(self):
        base = self._cw.get_schemes() or {}
        try:
            from ..core import schemes as core_schemes
            plans = core_schemes.task_plans()
        except Exception:
            plans = {}
        out = dict(base)
        out["tasks"] = plans
        return out

    # ---- 动作（全部走面板既有入口与护栏） ----

    def start_window(self, role_id, hwnd=None):
        return self._cw.start_window(role_id, hwnd)

    def stop_window(self, role_id):
        return self._cw.stop_window(role_id)

    def start_all(self):
        return self._cw.start_all()

    def stop_all(self):
        return self._cw.stop_all()

    def select_window(self, role_id, hwnd=None):
        result = self._cw.select_window(role_id, hwnd)
        if isinstance(result, dict) and result.get("status") == "success":
            try:
                if self._cw.webview_instance:
                    self._cw.webview_instance.evaluate_js(
                        "if(window.onRemoteWindowSelected){"
                        "window.onRemoteWindowSelected();}")
            except Exception:
                pass
        return result

    def switch_scheme(self, name):
        result = self._cw.switch_scheme(name)
        if isinstance(result, dict) and result.get("status") == "success":
            try:
                if self._cw.webview_instance:
                    self._cw.webview_instance.evaluate_js(
                        "if(window.syncInitData){window.syncInitData();}")
            except Exception:
                pass
        return result

    def capture(self, role_id, hwnd=None, preview=False, max_width=720,
                quality=72):
        return _capture_role_window(self._cw, role_id, hwnd,
                                    preview=preview, max_width=max_width,
                                    quality=quality)

    # ---- 配对通知（本机面板弹窗） ----

    def on_pair_request(self, req):
        if not self._cw.webview_instance:
            return
        payload = json.dumps(req, ensure_ascii=False)
        self._cw._push_js(
            "if(window.onLanPairRequest){window.onLanPairRequest(%s);}"
            % payload)

    def on_pair_approved(self, client):
        return None


class LanApiMixin(ControlHost):
    """控制窗口「局域网统一管理」面板 API（系统页卡片 + 配对弹窗）。"""

    def _ensure_lan_service(self):
        """惰性创建 LanService：关闭开关时完全不构造（不读/写局域网配置）。"""
        service = getattr(self, "_lan_service", None)
        if service is None:
            # 延迟导入：开关关闭时 lan_service/lan_http/lan_qr 完全不加载
            from .lan_service import LanService
            self._lan_service = LanService(
                host=_ControlLanHost(self),
                dashboard_dir=os.path.dirname(str(self.abs_path)))
            service = self._lan_service
        return service

    def get_lan_state(self):
        enabled = load_lan_service_enabled()
        service = getattr(self, "_lan_service", None)
        if service is None:
            return {"enabled": enabled, "running": False, "urls": [],
                    "clients": [], "pending": [], "error": "",
                    "url": ""}
        state = service.local_state()
        state["enabled"] = enabled
        urls = state.get("urls") if state.get("running") else []
        state["urls"] = urls
        state["url"] = urls[0] if urls else ""
        return state

    def set_lan_service_enabled(self, enabled):
        """开启/关闭局域网服务（持久化全局开关并立即启停）。"""
        want = bool(enabled)
        save_lan_service_enabled(want)
        if want:
            self.start_lan_service()
        else:
            self.stop_lan_service()
        return self.get_lan_state()

    def approve_lan_pair(self, request_id):
        service = getattr(self, "_lan_service", None)
        if service is None:
            return {"status": "error", "msg": "局域网服务未初始化"}
        result = service.approve_pair(request_id)
        if isinstance(result, dict) and result.get("status") == "success":
            self._push_js(
                "if(window.onLanPairResolved){window.onLanPairResolved(%s);}"
                % json.dumps(str(request_id or "")))
        return result

    def deny_lan_pair(self, request_id):
        service = getattr(self, "_lan_service", None)
        if service is None:
            return {"status": "error", "msg": "局域网服务未初始化"}
        result = service.deny_pair(request_id)
        if isinstance(result, dict) and result.get("status") == "success":
            self._push_js(
                "if(window.onLanPairResolved){window.onLanPairResolved(%s);}"
                % json.dumps(str(request_id or "")))
        return result

    def revoke_lan_client(self, client_id):
        service = getattr(self, "_lan_service", None)
        if service is None:
            return {"status": "error", "msg": "局域网服务未初始化"}
        return service.revoke_client(client_id)

    def get_lan_qr(self):
        """局域网统一页地址二维码（PNG data URL；手机/平板扫码打开）。"""
        url = self._lan_primary_url()
        if not url:
            return {"status": "error", "msg": "局域网服务未启动或端口不可用"}
        try:
            from . import lan_qr
            png = lan_qr.qr_png_bytes(url, scale=5)
        except Exception as e:
            return {"status": "error", "msg": f"二维码生成失败：{e}"}
        if not png:
            return {"status": "error", "msg": "二维码生成失败（地址过长）"}
        data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        return {"status": "success", "url": url, "data_url": data_url}

    def open_lan_dashboard(self):
        service = getattr(self, "_lan_service", None)
        if service is None:
            return {"status": "error", "msg": "局域网服务未初始化"}
        urls = service.local_state().get("urls") or []
        if not urls:
            return {"status": "error",
                    "msg": "局域网服务未启动或端口不可用"}
        url = urls[0]
        try:
            webbrowser.open(url)
        except Exception as e:
            return {"status": "error", "msg": f"打开浏览器失败：{e}"}
        return {"status": "success", "url": url}

    def start_lan_service(self):
        """启动局域网服务（HTTP + 自动发现 + SSE 状态推送，daemon 线程）。"""
        try:
            service = self._ensure_lan_service()
            return bool(service.start())
        except Exception as e:
            try:
                app_utils.log(
                    f"[局域网] 启动失败：{type(e).__name__}: {e}", "WARN")
            except Exception:
                pass
            return False

    def stop_lan_service(self):
        service = getattr(self, "_lan_service", None)
        if service is None:
            return
        try:
            service.stop()
        except Exception as e:
            try:
                app_utils.log(f"[局域网] 停止服务失败：{e}", "WARN")
            except Exception:
                pass

    # 供面板卡片按需显示主地址（不单独暴露）；统一页实际入口见 local_state
    def _lan_primary_url(self):
        service = getattr(self, "_lan_service", None)
        if service is None:
            return ""
        urls = service.local_urls()
        return urls[0] if urls else ""
