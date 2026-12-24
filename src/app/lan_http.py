# -*- coding: utf-8 -*-
"""局域网服务的 HTTP 层：静态页 + JSON API + 实时预览帧二进制响应。

由 lan_service.LanService 启动线程托管；请求经 server.lan 访问服务
对象（不反向 import lan_service，避免循环依赖）。
"""
import json
import os
import queue
import struct
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 64 * 1024


class _LanHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上 SO_REUSEADDR 会允许两个实例同时绑定同一端口（实测
    # 第二次 bind 成功）；必须关闭，端口被占时才能顺延到下一个空闲端口。
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        # 浏览器断开/连接重置属常态，不在控制台刷堆栈
        pass


_FAVICON_PATH = "/favicon" + ".ico"
_STATIC_FILES = {
    "/": ("lan_dashboard.html", "text/html; charset=utf-8"),
    "/index.html": ("lan_dashboard.html", "text/html; charset=utf-8"),
    "/lan_dashboard.css": ("lan_dashboard.css", "text/css; charset=utf-8"),
    "/lan_dashboard.js": ("lan_dashboard.js",
                          "application/javascript; charset=utf-8"),
    _FAVICON_PATH: (None, "image/x-icon"),
}


class _LanRequestHandler(BaseHTTPRequestHandler):
    server_version = "ZhuomuniaoLan/1"

    def log_message(self, fmt, *args):  # 静默访问日志
        pass

    # ---- 响应辅助 ----

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers",
                         "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Max-Age", "600")

    def _bytes(self, status, data, content_type, cache="no-store"):
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self._cors()
            self.end_headers()
            if data:
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._bytes(status, body, "application/json; charset=utf-8")

    def _unauthorized(self):
        self._json(401, {"ok": False, "error": "unauthorized"})

    def _send_frame(self, data, meta):
        try:
            self.send_response(200)
            self.send_header("Content-Type", meta.get("mime") or "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Expose-Headers",
                             "X-Capture-Black, X-Capture-W, X-Capture-H, "
                             "X-Frame-Time")
            self.send_header("X-Capture-Black",
                             "1" if meta.get("black") else "0")
            self.send_header("X-Capture-W", str(meta.get("w") or 0))
            self.send_header("X-Capture-H", str(meta.get("h") or 0))
            self.send_header("X-Frame-Time",
                             str(self.server.lan._clock()))
            self._cors()
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _serve_static(self, filename, content_type):
        if filename is None:
            return self._bytes(204, b"", content_type)
        svc = self.server.lan
        base = getattr(svc, "_dashboard_dir", "")
        if not base:
            return self._bytes(404, b"dashboard not found",
                               "text/plain; charset=utf-8")
        try:
            with open(os.path.join(base, filename), "rb") as fh:
                data = fh.read()
        except OSError:
            return self._bytes(404, b"dashboard not found",
                               "text/plain; charset=utf-8")
        return self._bytes(200, data, content_type, cache="no-cache")

    def _bearer_client(self):
        header = str(self.headers.get("Authorization") or "")
        token = ""
        if header.lower().startswith("bearer "):
            token = header[7:].strip()
        if not token:
            return None
        return self.server.lan.authenticate(token)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return None, "Content-Length 无效"
        if length < 0 or length > MAX_BODY:
            return None, "请求体过大"
        if length == 0:
            return {}, ""
        try:
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return None, "请求体不是合法 JSON"
        if not isinstance(data, dict):
            return None, "请求体必须是 JSON 对象"
        return data, ""

    def _live_write(self, kind, payload):
        self.wfile.write(bytes([kind]) + struct.pack(">I", len(payload)))
        self.wfile.write(payload)
        self.wfile.flush()

    def _serve_live(self, svc, role, hwnd, query):
        """悬停实时视频流：长度前缀帧（type=1 JPEG / type=2 JSON 错误）。

        每 fps 间隔取一帧新图（跳过短缓存）；客户端 abort 后写失败自动退出；
        单连接最长 LIVE_MAX_SECONDS，服务停止时退出。
        """
        from .lan_service import LIVE_MAX_FPS, LIVE_MAX_SECONDS
        try:
            width = int((query.get("w") or ["560"])[0])
        except (TypeError, ValueError):
            width = 560
        width = max(240, min(960, width))
        try:
            quality = int((query.get("q") or ["68"])[0])
        except (TypeError, ValueError):
            quality = 68
        quality = max(40, min(85, quality))
        try:
            fps = int((query.get("fps") or ["15"])[0])
        except (TypeError, ValueError):
            fps = 15
        fps = max(1, min(LIVE_MAX_FPS, fps))
        interval = 1.0 / fps
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-zju-frames")
            self.send_header("Cache-Control", "no-store, no-transform")
            self.send_header("Connection", "close")
            self._cors()
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        self.close_connection = True
        deadline = time.monotonic() + LIVE_MAX_SECONDS
        last_err_at = 0.0
        try:
            while (not svc._stop.is_set()
                   and time.monotonic() < deadline):
                start = time.monotonic()
                result = svc.frame_payload(role, hwnd, width, quality,
                                           use_cache=False)
                image = result.get("image")
                if result.get("ok") and isinstance(image, (bytes, bytearray)):
                    self._live_write(1, bytes(image))
                    last_err_at = 0.0
                else:
                    now = time.monotonic()
                    # 错误帧限频发送（避免最小化/无窗口时每帧刷 JSON）
                    if last_err_at == 0.0 or now - last_err_at >= 0.8:
                        last_err_at = now
                        meta = {k: v for k, v in result.items()
                                if k != "image"}
                        payload = json.dumps(meta, ensure_ascii=False,
                                             separators=(",", ":")).encode(
                                                 "utf-8")
                        self._live_write(2, payload)
                elapsed = time.monotonic() - start
                sleep = interval - elapsed
                if sleep > 0:
                    time.sleep(sleep)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError,
                OSError):
            pass
        finally:
            svc.unsubscribe_from_live = getattr(svc, "unsubscribe_from_live",
                                                None)

    def _sse_write(self, event, payload):
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        chunk = ("event: %s\ndata: %s\n\n" % (event, data)).encode("utf-8")
        self.wfile.write(chunk)
        self.wfile.flush()

    def _serve_events(self, svc):
        """SSE 长连接：连接即推当前状态；变化由服务端 watcher 广播；无事件 10s 发心跳。"""
        q = svc.subscribe()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self._cors()
            self.end_headers()
            try:
                self._sse_write("state", svc.state_payload())
            except Exception:
                pass
            while True:
                try:
                    event, payload = q.get(timeout=10.0)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if event is None:
                    break
                self._sse_write(event, payload)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError,
                OSError):
            pass
        finally:
            svc.unsubscribe(q)

    # ---- 路由 ----

    def do_OPTIONS(self):
        try:
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self._cors()
            self.end_headers()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_GET(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            svc = self.server.lan
            if path in _STATIC_FILES:
                name, ctype = _STATIC_FILES[path]
                return self._serve_static(name, ctype)
            if path == "/api/info":
                return self._json(200, {"ok": True, **svc.public_info()})
            if path == "/api/discover":
                return self._json(200, svc.discover_snapshot())
            if path == "/api/pair/status":
                rid = (query.get("request_id") or [""])[0]
                return self._json(200, svc.pair_status(rid))
            if path in ("/api/state", "/api/logs", "/api/capture",
                        "/api/frame", "/api/events", "/api/live"):
                client = self._bearer_client()
                if client is None:
                    return self._unauthorized()
                if path == "/api/events":
                    return self._serve_events(svc)
                if path == "/api/live":
                    role = (query.get("role") or [""])[0]
                    if not role:
                        return self._json(400, {"ok": False,
                                                "error": "缺少窗口角色"})
                    hwnd_raw = (query.get("hwnd") or [""])[0]
                    try:
                        hwnd = int(hwnd_raw) if hwnd_raw else None
                    except ValueError:
                        hwnd = None
                    return self._serve_live(svc, role, hwnd, query)
                if path == "/api/state":
                    return self._json(200, svc.state_payload())
                if path == "/api/logs":
                    role = (query.get("role") or [""])[0]
                    since = (query.get("since") or ["0"])[0]
                    payload = svc.get_logs(role=role or None, since=since)
                    payload.update({"ok": True,
                                    "server_time": svc._clock()})
                    return self._json(200, payload)
                role = (query.get("role") or [""])[0]
                hwnd_raw = (query.get("hwnd") or [""])[0]
                try:
                    hwnd = int(hwnd_raw) if hwnd_raw else None
                except ValueError:
                    hwnd = None
                if path == "/api/frame":
                    width = ((query.get("w") or query.get("width")
                              or ["720"])[0])
                    quality = ((query.get("q") or query.get("quality")
                                or ["72"])[0])
                    result = svc.frame_payload(role, hwnd, width, quality)
                    image = result.get("image")
                    if result.get("ok") and isinstance(
                            image, (bytes, bytearray)):
                        return self._send_frame(bytes(image), result)
                    status = (404 if result.get("reason") == "no_window"
                              else 409)
                    return self._json(status, {k: v for k, v in result.items()
                                               if k != "image"})
                return self._json(200, svc.capture_payload(role, hwnd))
            return self._json(404, {"ok": False, "error": "not found"})
        except Exception as e:
            try:
                self._json(500, {"ok": False, "error": str(e)})
            except Exception:
                pass

    def do_POST(self):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = parsed.path
            svc = self.server.lan
            if path == "/api/pair/request":
                body, err = self._read_json()
                if err:
                    return self._json(400, {"ok": False, "error": err})
                ip = self.client_address[0] if self.client_address else ""
                result = svc.request_pair(body.get("client_label"), ip)
                if result.get("ok"):
                    return self._json(200, result)
                return self._json(429, result)
            if path == "/api/action":
                client = self._bearer_client()
                if client is None:
                    return self._unauthorized()
                body, err = self._read_json()
                if err:
                    return self._json(400, {"ok": False, "error": err})
                status, payload = svc.handle_action(client, body)
                return self._json(status, payload)
            return self._json(404, {"ok": False, "error": "not found"})
        except Exception as e:
            try:
                self._json(500, {"ok": False, "error": str(e)})
            except Exception:
                pass


def create_lan_http_server(service, preferred_port=0, port_tries=1):
    """按「首选端口顺延 → 系统分配回退」绑定 HTTP 服务；失败抛最后一个 OSError。"""
    preferred = int(preferred_port or 0)
    attempts = max(1, int(port_tries or 1)) if preferred else 1
    last_err = None
    for off in range(attempts):
        port = (preferred + off) if preferred else 0
        try:
            srv = _LanHttpServer(("0.0.0.0", port), _LanRequestHandler)
            srv.lan = service
            return srv
        except OSError as e:
            last_err = e
    if preferred:
        try:
            srv = _LanHttpServer(("0.0.0.0", 0), _LanRequestHandler)
            srv.lan = service
            return srv
        except OSError as e:
            last_err = e
    raise last_err or OSError("无法绑定 HTTP 端口")
