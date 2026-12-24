# -*- coding: utf-8 -*-
"""局域网统一管理服务：发现、配对授权、HTTP API 与日志缓冲核心路径。"""
import http.client
import json
import struct
import urllib.error
import urllib.request

from src.app.lan_service import LanService


class _Host:
    def __init__(self):
        self.pair_requests = []
        self.approved = []
        self.actions = []

    def fleet_state(self):
        return {"rows": [{"role_id": "111", "label": "角色甲",
                          "running": False, "can_start": True,
                          "status": None,
                          "progress": {"done": 1, "total": 2,
                                       "percent": 50}}],
                "running_count": 0, "starting": False}

    def schemes(self):
        return {"active": "默认", "names": ["默认", "方案A"]}

    def start_window(self, role_id, hwnd=None):
        self.actions.append(("start_window", role_id, hwnd))
        return {"status": "success"}

    def stop_window(self, role_id):
        self.actions.append(("stop_window", role_id))
        return {"status": "success"}

    def start_all(self):
        self.actions.append(("start_all",))
        return {"status": "success"}

    def stop_all(self):
        self.actions.append(("stop_all",))
        return {"status": "success"}

    def select_window(self, role_id, hwnd=None):
        self.actions.append(("select_window", role_id, hwnd))
        return {"status": "success"}

    def switch_scheme(self, name):
        self.actions.append(("switch_scheme", name))
        return {"status": "success"}

    def capture(self, role_id, hwnd=None, **kwargs):
        self.actions.append(("capture", role_id, hwnd))
        if kwargs.get("preview"):
            return {"ok": True, "image": b"\xff\xd8\xff\xe0jpeg", "w": 10,
                    "h": 20, "black_ratio": 0.0, "black": False,
                    "mime": "image/jpeg", "preview_w": 10, "preview_h": 20}
        return {"ok": True, "image": b"\x89PNGdata", "w": 10, "h": 20,
                "black_ratio": 0.0, "black": False}

    def on_pair_request(self, req):
        self.pair_requests.append(req)

    def on_pair_approved(self, client):
        self.approved.append(client)


class _Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def _service(host=None, clock=None, **kwargs):
    host = host or _Host()
    params = dict(instance_id="a" * 16, device_name="PC-A",
                  display_name="PC-A · 一号", persist=False, clients=[],
                  enable_discovery=False, enable_http=False,
                  preferred_port=0, clock=clock or _Clock(), log=lambda *a: None)
    params.update(kwargs)
    return LanService(host, **params), host


def test_discovery_beacon_updates_peers_and_marks_offline():
    clock = _Clock(1000.0)
    svc, _ = _service(clock=clock, peer_timeout=8.0)
    good = {"proto": 1, "instance_id": "b" * 16, "device": "PC-B",
            "display_name": "PC-B · 二号", "http_port": 8711,
            "pid": 42, "started_at": 900.0}
    assert svc._handle_peer_payload(good, "192.168.1.8", 1000.0) is True
    # 自身信标/错误协议/非法端口一律忽略
    assert svc._handle_peer_payload({**good, "instance_id": svc.instance_id},
                                    "192.168.1.1", 1000.0) is False
    assert svc._handle_peer_payload({**good, "instance_id": "c" * 16,
                                     "proto": 99}, "192.168.1.9",
                                    1000.0) is False
    assert svc._handle_peer_payload({**good, "instance_id": "d" * 16,
                                     "http_port": 0}, "192.168.1.9",
                                    1000.0) is False
    snap = svc.discover_snapshot(now=1002.0)
    assert len(snap["peers"]) == 1
    peer = snap["peers"][0]
    assert peer["instance_id"] == "b" * 16 and peer["online"] is True
    assert peer["ip"] == "192.168.1.8" and peer["http_port"] == 8711
    # 超过超时窗口判离线但记录保留（统一页显示离线灰行）
    snap2 = svc.discover_snapshot(now=1009.0)
    assert snap2["peers"][0]["online"] is False
    assert len(svc._peers) == 1


def test_pairing_approval_issues_token_and_revoke_blocks():
    clock = _Clock(2000.0)
    svc, host = _service(clock=clock)
    first = svc.request_pair("Chrome · Windows", "192.168.1.20")
    assert first["ok"] and len(host.pair_requests) == 1
    # 同 IP 短时间重复申请复用同一 request_id，不刷屏
    again = svc.request_pair("Chrome · Windows", "192.168.1.20")
    assert again["request_id"] == first["request_id"]
    rid = first["request_id"]
    assert svc.pair_status(rid)["state"] == "pending"
    result = svc.approve_pair(rid)
    assert result["status"] == "success"
    assert host.approved and host.approved[0]["id"] == result["client"]["id"]
    status = svc.pair_status(rid)
    assert status["state"] == "approved" and status["token"]
    token = status["token"]
    assert svc.authenticate(token)["label"] == "Chrome · Windows"
    assert svc.authenticate("wrong-token") is None
    # 撤销后令牌立即失效
    client_id = svc.list_clients()[0]["id"]
    assert svc.revoke_client(client_id)["status"] == "success"
    assert svc.authenticate(token) is None
    assert svc.list_clients() == []
    # 过期申请拒绝批准/拒绝操作
    expired = svc.request_pair("Firefox", "192.168.1.21")
    clock.now += 500.0
    assert svc.approve_pair(expired["request_id"])["status"] == "error"
    assert svc.pair_status(expired["request_id"])["state"] == "expired"


def test_http_api_requires_token_and_actions_delegate(tmp_path):
    (tmp_path / "lan_dashboard.html").write_text("<html>dash</html>",
                                                 encoding="utf-8")
    svc, host = _service(dashboard_dir=str(tmp_path), enable_http=True,
                         preferred_port=0)
    assert svc.start()
    base = f"http://127.0.0.1:{svc.http_port}"

    def call(path, method="GET", body=None, token=None):
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(base + path, data=data, headers=headers,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=3) as resp:
                raw = resp.read()
                return resp.status, raw, dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    try:
        code, raw, _ = call("/")
        assert code == 200 and b"dash" in raw
        code, raw, _ = call("/api/state")
        assert code == 401 and json.loads(raw)["error"] == "unauthorized"
        # 配对申请 → 本机批准 → 拿令牌访问
        code, raw, _ = call("/api/pair/request", "POST",
                            {"client_label": "测试浏览器"})
        assert code == 200
        rid = json.loads(raw)["request_id"]
        assert host.pair_requests
        assert svc.approve_pair(rid)["status"] == "success"
        _, raw, _ = call("/api/pair/status?request_id=" + rid)
        token = json.loads(raw)["token"]
        code, raw, _ = call("/api/state", token=token)
        data = json.loads(raw)
        assert code == 200
        assert data["state"]["rows"][0]["label"] == "角色甲"
        assert data["schemes"]["names"] == ["默认", "方案A"]
        # 动作转调宿主方法
        code, raw, _ = call("/api/action", "POST",
                            {"action": "start_window", "role_id": "111",
                             "hwnd": 5}, token=token)
        assert code == 200 and json.loads(raw)["result"]["status"] == "success"
        call("/api/action", "POST", {"action": "switch_scheme",
                                     "name": "方案A"}, token=token)
        assert host.actions[:1] == [("start_window", "111", 5)]
        assert ("switch_scheme", "方案A") in host.actions
        # 不支持的动作拒绝
        code, _, _ = call("/api/action", "POST", {"action": "exit_game"},
                          token=token)
        assert code == 400
        # 按需截图以 JSON + base64 返回
        code, raw, _ = call("/api/capture?role=111", token=token)
        shot = json.loads(raw)
        assert shot["ok"] and shot["image"] and shot["mime"] == "image/png"
        # 实时状态推送（SSE）：未授权 401；授权后连接即推当前 state
        code, _, _ = call("/api/events")
        assert code == 401
        conn = http.client.HTTPConnection("127.0.0.1", svc.http_port, timeout=3)
        conn.request("GET", "/api/events",
                     headers={"Authorization": "Bearer " + token})
        resp = conn.getresponse()
        try:
            assert resp.status == 200
            assert resp.getheader("Content-Type", "").startswith(
                "text/event-stream")
            first = resp.fp.readline().decode("utf-8").strip()
            assert first == "event: state"
            data_line = resp.fp.readline().decode("utf-8").strip()
            payload = json.loads(data_line[len("data: "):])
            assert payload["state"]["rows"][0]["label"] == "角色甲"
        finally:
            conn.close()
        # 实时预览帧：二进制 JPEG（非 base64 JSON），未授权 401
        code, raw, _ = call("/api/frame?role=111&w=640&q=70")
        assert code == 401
        code, raw, headers = call("/api/frame?role=111&w=640&q=70",
                                  token=token)
        assert code == 200 and raw == b"\xff\xd8\xff\xe0jpeg"
        assert headers.get("Content-Type") == "image/jpeg"
        assert headers.get("X-Capture-Black") == "0"
        # 悬停实时视频流：长度前缀帧（type=1 JPEG），未授权 401
        code, _, _ = call("/api/live?role=111")
        assert code == 401
        live_conn = http.client.HTTPConnection("127.0.0.1", svc.http_port,
                                               timeout=3)
        live_conn.request("GET", "/api/live?role=111&w=360&q=60&fps=5",
                          headers={"Authorization": "Bearer " + token})
        live_resp = live_conn.getresponse()
        try:
            assert live_resp.status == 200
            assert live_resp.getheader("Content-Type") == \
                "application/x-zju-frames"
            hdr = live_resp.read(5)
            assert hdr and hdr[0] == 1
            length = struct.unpack(">I", hdr[1:5])[0]
            assert live_resp.read(length) == b"\xff\xd8\xff\xe0jpeg"
        finally:
            live_conn.close()
    finally:
        svc.stop()


def test_logs_role_filter_and_error_history(tmp_path):
    clock = _Clock(3000.0)
    svc, _ = _service(clock=clock)
    svc.record_logs(["10:00:00 [SYS] 系统启动", "10:00:01 [ERROR] 出错了"])
    svc.record_role_logs("111", ["[系统] 任务已启动", "[ERROR] 角色错误"])
    svc.record_role_logs("222", ["[系统] 另一个角色"])
    clock.now += 1.0
    svc.record_logs(["10:00:02 [WARN] 轻微警告"])

    role_logs = svc.get_logs(role="111", since=0)
    texts = [item["text"] for item in role_logs["lines"]]
    assert texts == ["[系统] 任务已启动", "[ERROR] 角色错误"]
    # since 只返回新行
    since = role_logs["since"]
    svc.record_role_logs("111", ["[系统] 新行"])
    newer = svc.get_logs(role="111", since=since)
    assert [item["text"] for item in newer["lines"]] == ["[系统] 新行"]
    # 全实例日志（不带 role）含系统行，且告警最新在前
    all_logs = svc.get_logs(role=None, since=0)
    assert len(all_logs["lines"]) == 3
    errors = svc.recent_errors()
    assert [e["text"] for e in errors] == ["10:00:01 [ERROR] 出错了"]
    # 非法角色名不查内部字典
    assert svc.get_logs(role="../bad", since=0)["lines"] == []
