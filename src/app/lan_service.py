# -*- coding: utf-8 -*-
"""局域网统一管理服务：自动发现、HTTP/JSON API 与按实例配对授权。

设计见 docs/adr/0003-lan-dashboard-symmetric-embedded-service.md 与
docs/adr/0004-lan-pairing-per-instance-approval.md：
- 每个程序实例主进程内嵌一个服务，同时托管局域网统一页静态文件；
- 同网段实例用标准库 UDP 组播/广播信标互相发现（无中心、无外部依赖）；
- HTTP 默认从 8710 起找空闲端口，提供 JSON API 与统一页；
- 浏览器首次访问某实例须申请配对，由该实例本机面板允许后签发令牌。

本模块只依赖标准库与 core.app_utils（配置持久化）；窗口/设备能力通过
host 注入（见下方 LanHost 约定），便于单测。
"""
import base64
import collections
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import socket
import threading
import time
import uuid

from ..core import app_utils
from .lan_http import create_lan_http_server

PROTOCOL_VERSION = 1

# 自动发现（同网段 UDP 组播 + 广播兜底；固定端口便于多实例共享）
DISCOVERY_PORT = 38917
MULTICAST_GROUP = "239.255.89.17"
BEACON_INTERVAL = 2.0
PEER_TIMEOUT = 8.0          # 连续 4 个信标间隔无更新判离线
MAX_PEERS = 64

# HTTP 端口：优先 8710，被占用顺延；全部占用回退系统分配
PREFERRED_PORT = 8710
PORT_TRIES = 20

# 配对授权
LAN_INSTANCE_ID_KEY = "lan_instance_id"
LAN_CLIENTS_KEY = "lan_authorized_clients"
PAIR_REQUEST_TTL = 120.0    # 申请/待取令牌有效期（秒）
PAIR_TOKEN_BYTES = 32
MAX_PENDING = 20

# 实时状态推送（SSE）：有订阅者时服务端按节拍检查变化并广播；无订阅不轮询
STATE_PUSH_INTERVAL = 1.0
SSE_QUEUE_MAX = 16

# 实时预览帧（JPEG 缩略）：短缓存 + 同键单飞，减少多浏览器/多窗口重复截图
FRAME_CACHE_TTL = 0.4
FRAME_CACHE_MAX = 48
LIVE_MAX_FPS = 20
LIVE_MAX_SECONDS = 300   # 单条实时流最长存活时间（防客户端异常残留）

# 日志环形缓冲（本实例全部 / 按角色 / ERROR 告警）
LOG_RING_MAX = 800
ROLE_LOG_RING_MAX = 400
ERROR_RING_MAX = 50

_FULLMATCH_HEX = re.compile(r"^[0-9a-f]{8,32}$")
_FULLMATCH_SHA = re.compile(r"^[0-9a-f]{64}$")
_FULLMATCH_ROLE = re.compile(r"^[0-9A-Za-z_-]{1,40}$")


def _token_hash(token):
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def _norm_client_label(label):
    text = " ".join(str(label or "").split())[:60]
    return text or "未知浏览器"


def _derive_display_name(device, install_root):
    """默认显示名：设备名 · 安装目录名（无需手填）。"""
    root = str(install_root or "").rstrip("\\/")
    base = os.path.basename(root)
    if not base:
        base = re.sub(r"[:\\/]", "", root) or "实例"
    name = str(device or "").strip() or "未知设备"
    return f"{name} · {base}"


def _default_install_root():
    try:
        from ..core import instance_lock
        return instance_lock.install_root()
    except Exception:
        return os.getcwd()


def _clean_clients(raw):
    """规整已授权浏览器记录（外部配置文件输入不可信）。"""
    out = []
    seen = set()
    for item in (raw if isinstance(raw, list) else []):
        if not isinstance(item, dict):
            continue
        cid = str(item.get("id") or "")
        th = str(item.get("token_hash") or "")
        if not re.fullmatch(r"[0-9a-f]{6,32}", cid) or cid in seen:
            continue
        if not _FULLMATCH_SHA.match(th):
            continue
        seen.add(cid)
        try:
            created = float(item.get("created_at") or 0)
        except (TypeError, ValueError):
            created = 0.0
        out.append({"id": cid, "token_hash": th,
                    "label": _norm_client_label(item.get("label")),
                    "ip": str(item.get("ip") or "")[:64],
                    "created_at": created})
    return out[:64]


def _public_client(client):
    return {"id": client["id"], "label": client["label"],
            "ip": client["ip"], "created_at": client["created_at"]}


def _public_request(req):
    return {"request_id": req["request_id"],
            "client_label": req["client_label"],
            "ip": req["ip"], "created_at": req["created_at"]}


class LanService:
    """单程序实例的局域网服务（发现 + HTTP API + 配对授权 + 日志缓冲）。

    host 需提供：
      fleet_state(), schemes(),
      start_window(role_id, hwnd=None), stop_window(role_id),
      start_all(), stop_all(), select_window(role_id, hwnd=None),
      switch_scheme(name), capture(role_id, hwnd=None),
      on_pair_request(req), on_pair_approved(client)
    可选 log 回调（默认静默；生产由宿主播到文件与面板日志）。
    """

    def __init__(self, host, *, instance_id=None, device_name=None,
                 display_name=None, install_root=None, dashboard_dir=None,
                 preferred_port=PREFERRED_PORT, port_tries=PORT_TRIES,
                 discovery_port=DISCOVERY_PORT,
                 multicast_group=MULTICAST_GROUP,
                 beacon_interval=BEACON_INTERVAL, peer_timeout=PEER_TIMEOUT,
                 enable_http=True, enable_discovery=True, persist=True,
                 clients=None, log=None, clock=time.time,
                 state_push_interval=STATE_PUSH_INTERVAL):
        self._host = host
        self._clock = clock
        self._log_cb = log or (lambda msg, level="SYS": None)
        self._persist = bool(persist)
        self._dashboard_dir = str(dashboard_dir) if dashboard_dir else ""
        self._preferred_port = int(preferred_port or 0)
        self._port_tries = max(1, int(port_tries or 1))
        self._discovery_port = int(discovery_port or DISCOVERY_PORT)
        self._multicast_group = str(multicast_group or MULTICAST_GROUP)
        self._beacon_interval = max(0.2, float(beacon_interval or BEACON_INTERVAL))
        self._peer_timeout = max(1.0, float(peer_timeout or PEER_TIMEOUT))
        self._enable_http = bool(enable_http)
        self._enable_discovery = bool(enable_discovery)
        self._state_push_interval = max(0.2, float(state_push_interval
                                                    or STATE_PUSH_INTERVAL))

        if instance_id is None:
            instance_id = (self._load_or_create_instance_id()
                           if self._persist else uuid.uuid4().hex[:16])
        self.instance_id = str(instance_id)
        self.device_name = str(device_name or socket.gethostname()
                               or "未知设备")
        if display_name is None:
            root = (install_root if install_root is not None
                    else _default_install_root())
            display_name = _derive_display_name(self.device_name, root)
        self.display_name = str(display_name)
        if clients is None:
            clients = self._load_clients() if self._persist else []
        self._clients = _clean_clients(clients)
        self._client_seen = {}

        self._pair_lock = threading.RLock()
        self._pending = {}
        self._peer_lock = threading.RLock()
        self._peers = {}

        self._frame_lock = threading.Lock()
        self._frame_cache = {}
        self._frame_inflight = {}

        self._sub_lock = threading.RLock()
        self._subscribers = set()
        self._last_state_sig = None
        self._state_thread = None

        self._log_lock = threading.Lock()
        self._log_seq = 0
        self._logs = collections.deque(maxlen=LOG_RING_MAX)
        self._role_logs = {}
        self._errors = collections.deque(maxlen=ERROR_RING_MAX)

        self._life_lock = threading.RLock()
        self._stop = threading.Event()
        self._started = False
        self.started_at = float(self._clock())
        self.http_port = 0
        self.last_start_error = ""
        self._httpd = None
        self._http_thread = None
        self._disc_sock = None
        self._disc_thread = None
        self._disc_joined_multicast = False

    # ---- 持久化 ----

    def _load_or_create_instance_id(self):
        try:
            raw = app_utils.kv_read_fresh(LAN_INSTANCE_ID_KEY, None)
        except Exception:
            raw = None
        if isinstance(raw, str) and _FULLMATCH_HEX.match(raw):
            return raw
        new_id = uuid.uuid4().hex[:16]
        try:
            app_utils.kv_save_merged(LAN_INSTANCE_ID_KEY, new_id)
        except Exception:
            pass
        return new_id

    def _load_clients(self):
        try:
            return _clean_clients(app_utils.kv_read_fresh(LAN_CLIENTS_KEY, []))
        except Exception:
            return []

    def _save_clients_locked(self):
        if not self._persist:
            return
        try:
            app_utils.kv_save_merged(LAN_CLIENTS_KEY,
                                     [dict(c) for c in self._clients])
        except Exception as e:
            self._log(f"保存授权列表失败：{e}", "WARN")

    # ---- 日志 ----

    def _log(self, msg, level="SYS"):
        try:
            self._log_cb(f"[局域网] {msg}", level)
        except Exception:
            pass

    def record_logs(self, lines):
        """记录本实例全局日志（系统日志 + 已带角色前缀的合并日志）。"""
        now = self._clock()
        with self._log_lock:
            for raw in (lines or []):
                text = str(raw).rstrip("\r\n")
                if not text.strip():
                    continue
                self._log_seq += 1
                item = {"seq": self._log_seq, "t": now, "text": text}
                self._logs.append(item)
                if "[ERROR]" in text:
                    self._errors.append(dict(item))

    def record_role_logs(self, key, lines):
        """记录某窗口的原始日志行（未加角色前缀，供统一页按窗口查看）。"""
        key = str(key or "")
        if not key:
            return
        now = self._clock()
        with self._log_lock:
            ring = self._role_logs.get(key)
            if ring is None:
                ring = collections.deque(maxlen=ROLE_LOG_RING_MAX)
                self._role_logs[key] = ring
            for raw in (lines or []):
                text = str(raw).rstrip("\r\n")
                if not text.strip():
                    continue
                self._log_seq += 1
                ring.append({"seq": self._log_seq, "t": now, "text": text})

    def get_logs(self, role=None, since=0, limit=LOG_RING_MAX):
        try:
            since = max(0, int(since or 0))
        except (TypeError, ValueError):
            since = 0
        role = str(role or "")
        with self._log_lock:
            if role:
                if not _FULLMATCH_ROLE.match(role):
                    return {"lines": [], "since": since, "head": self._log_seq}
                ring = self._role_logs.get(role)
                items = list(ring) if ring is not None else []
            else:
                items = list(self._logs)
            head = self._log_seq
        lines = [dict(i) for i in items if i["seq"] > since]
        if len(lines) > limit:
            lines = lines[-limit:]
        next_since = lines[-1]["seq"] if lines else since
        return {"lines": lines, "since": next_since, "head": head}

    def recent_errors(self, limit=20):
        try:
            limit = max(1, min(ERROR_RING_MAX, int(limit or 20)))
        except (TypeError, ValueError):
            limit = 20
        with self._log_lock:
            items = list(self._errors)[-limit:]
        return list(reversed(items))

    # ---- 配对授权 ----

    def _prune_pending_locked(self, now):
        cutoff = now - PAIR_REQUEST_TTL
        for rid in list(self._pending):
            req = self._pending[rid]
            if req["created_at"] < cutoff:
                if req["status"] == "pending":
                    req["status"] = "expired"
                if req["created_at"] < cutoff - PAIR_REQUEST_TTL:
                    self._pending.pop(rid, None)

    def request_pair(self, client_label="", ip=""):
        label = _norm_client_label(client_label)
        ip = str(ip or "")[:64]
        now = self._clock()
        with self._pair_lock:
            self._prune_pending_locked(now)
            for req in self._pending.values():
                if (req["status"] == "pending" and req["ip"] == ip
                        and now - req["created_at"] < 1.5):
                    return {"ok": True, "request_id": req["request_id"]}
            if len(self._pending) >= MAX_PENDING:
                return {"ok": False, "error": "配对请求过多，请稍后再试"}
            req = {"request_id": uuid.uuid4().hex[:16],
                   "client_label": label, "ip": ip, "created_at": now,
                   "status": "pending", "token": "", "decided_at": 0.0}
            self._pending[req["request_id"]] = req
            public = _public_request(req)
        self._log(f"收到配对请求：{label}（{ip or '未知来源'}）")
        try:
            self._host.on_pair_request(public)
        except Exception:
            pass
        return {"ok": True, "request_id": req["request_id"]}

    def pair_status(self, request_id):
        now = self._clock()
        rid = str(request_id or "")
        with self._pair_lock:
            self._prune_pending_locked(now)
            req = self._pending.get(rid)
            if req is None or now - req["created_at"] > PAIR_REQUEST_TTL:
                return {"ok": True, "state": "expired"}
            if req["status"] == "approved":
                return {"ok": True, "state": "approved", "token": req["token"]}
            return {"ok": True, "state": req["status"]}

    def approve_pair(self, request_id):
        now = self._clock()
        rid = str(request_id or "")
        with self._pair_lock:
            req = self._pending.get(rid)
            if (req is None or req["status"] != "pending"
                    or now - req["created_at"] > PAIR_REQUEST_TTL):
                return {"status": "error", "msg": "配对请求不存在或已过期"}
            token = secrets.token_urlsafe(PAIR_TOKEN_BYTES)
            client = {"id": uuid.uuid4().hex[:12],
                      "token_hash": _token_hash(token),
                      "label": req["client_label"], "ip": req["ip"],
                      "created_at": now}
            self._clients.append(client)
            self._save_clients_locked()
            req["status"] = "approved"
            req["token"] = token
            req["decided_at"] = now
            public = _public_client(client)
        self._log(f"已授权：{req['client_label']}（{req['ip'] or '未知来源'}）")
        try:
            self._host.on_pair_approved(public)
        except Exception:
            pass
        return {"status": "success", "client": public}

    def deny_pair(self, request_id):
        now = self._clock()
        rid = str(request_id or "")
        with self._pair_lock:
            req = self._pending.get(rid)
            if (req is None or req["status"] != "pending"
                    or now - req["created_at"] > PAIR_REQUEST_TTL):
                return {"status": "error", "msg": "配对请求不存在或已过期"}
            req["status"] = "denied"
            req["decided_at"] = now
            label, ip = req["client_label"], req["ip"]
        self._log(f"已拒绝配对请求：{label}（{ip or '未知来源'}）")
        return {"status": "success"}

    def revoke_client(self, client_id):
        cid = str(client_id or "")
        with self._pair_lock:
            match = next((c for c in self._clients if c["id"] == cid), None)
            if match is None:
                return {"status": "error", "msg": "已授权浏览器不存在"}
            self._clients = [c for c in self._clients if c["id"] != cid]
            self._save_clients_locked()
            self._client_seen.pop(cid, None)
        self._log(f"已撤销授权：{match['label']}（{match['ip'] or '未知来源'}）")
        return {"status": "success"}

    def list_clients(self):
        with self._pair_lock:
            return [{**_public_client(c),
                     "last_seen": self._client_seen.get(c["id"], 0.0)}
                    for c in self._clients]

    def list_pending(self):
        now = self._clock()
        with self._pair_lock:
            self._prune_pending_locked(now)
            reqs = [_public_request(r) for r in self._pending.values()
                    if (r["status"] == "pending"
                        and now - r["created_at"] <= PAIR_REQUEST_TTL)]
        return sorted(reqs, key=lambda r: r["created_at"])

    def authenticate(self, token):
        """校验令牌，返回客户端公开信息或 None。"""
        if not token or not isinstance(token, str):
            return None
        digest = _token_hash(token)
        with self._pair_lock:
            for client in self._clients:
                if hmac.compare_digest(client["token_hash"], digest):
                    self._client_seen[client["id"]] = self._clock()
                    return _public_client(client)
        return None

    # ---- 自动发现 ----

    def _open_discovery(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM,
                             socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            except OSError:
                pass
            sock.bind(("", self._discovery_port))
            try:
                mreq = (socket.inet_aton(self._multicast_group)
                        + socket.inet_aton("0.0.0.0"))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                                mreq)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
                self._disc_joined_multicast = True
            except OSError:
                self._disc_joined_multicast = False
            sock.settimeout(0.5)
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise
        self._disc_sock = sock
        self._disc_thread = threading.Thread(
            target=self._discovery_loop, args=(sock,), daemon=True,
            name="lan-discovery")
        self._disc_thread.start()

    def _close_discovery(self):
        sock = self._disc_sock
        self._disc_sock = None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def _beacon_payload(self):
        return {"proto": PROTOCOL_VERSION,
                "instance_id": self.instance_id,
                "device": self.device_name,
                "display_name": self.display_name,
                "http_port": int(self.http_port or 0),
                "pid": os.getpid(),
                "started_at": self.started_at}

    def _send_beacon(self, sock):
        raw = json.dumps(self._beacon_payload(),
                         separators=(",", ":")).encode("utf-8")
        # 组播 + 广播双发：部分交换机关闭组播或网卡多宿主时另一种仍可通，
        # 重复信标由 peer 表按 instance_id 去重覆盖。
        targets = [(self._multicast_group, self._discovery_port),
                   ("255.255.255.255", self._discovery_port)]
        for target in targets:
            try:
                sock.sendto(raw, target)
            except OSError:
                pass

    def _discovery_loop(self, sock):
        next_beacon = 0.0
        while not self._stop.is_set():
            now = self._clock()
            if now >= next_beacon:
                self._send_beacon(sock)
                next_beacon = now + self._beacon_interval
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                time.sleep(0.1)
                continue
            try:
                payload = json.loads(data.decode("utf-8"))
            except Exception:
                continue
            self._handle_peer_payload(payload, addr[0], self._clock())

    def _handle_peer_payload(self, payload, ip, now=None):
        """处理一条信标（纯函数式入口，单测可直接调用）。"""
        if not isinstance(payload, dict):
            return False
        if payload.get("proto") != PROTOCOL_VERSION:
            return False
        iid = str(payload.get("instance_id") or "")
        if not iid or iid == self.instance_id or len(iid) > 64:
            return False
        try:
            port = int(payload.get("http_port") or 0)
        except (TypeError, ValueError):
            return False
        if not (1 <= port <= 65535):
            return False
        try:
            started = float(payload.get("started_at") or 0)
        except (TypeError, ValueError):
            started = 0.0
        now = float(self._clock() if now is None else now)
        info = {"instance_id": iid,
                "device": str(payload.get("device") or "")[:80],
                "display_name": str(payload.get("display_name") or iid)[:120],
                "http_port": port,
                "ip": str(ip or ""),
                "protocol": PROTOCOL_VERSION,
                "pid": payload.get("pid") or 0,
                "started_at": started,
                "last_seen": now}
        with self._peer_lock:
            self._peers[iid] = info
            if len(self._peers) > MAX_PEERS:
                ordered = sorted(self._peers.values(),
                                 key=lambda p: p["last_seen"])
                for old in ordered[:len(self._peers) - MAX_PEERS]:
                    self._peers.pop(old["instance_id"], None)
        return True

    def discover_snapshot(self, now=None):
        now = float(self._clock() if now is None else now)
        with self._peer_lock:
            peers = []
            for peer in self._peers.values():
                last_seen = float(peer.get("last_seen") or 0)
                peers.append({**peer,
                              "online": (now - last_seen) <= self._peer_timeout,
                              "age": max(0.0, now - last_seen)})
        peers.sort(key=lambda p: (str(p.get("device") or ""),
                                  str(p.get("display_name") or ""),
                                  str(p.get("instance_id") or "")))
        self_info = self.public_info()
        self_info["online"] = bool(self._started)
        return {"ok": True, "protocol": PROTOCOL_VERSION,
                "self": self_info, "peers": peers, "now": now}

    def public_info(self):
        return {"instance_id": self.instance_id,
                "device": self.device_name,
                "display_name": self.display_name,
                "protocol": PROTOCOL_VERSION,
                "pid": os.getpid(),
                "http_port": int(self.http_port or 0),
                "started_at": self.started_at,
                "auth_required": True}

    def local_urls(self):
        port = int(self.http_port or 0)
        if not port:
            return []
        ips = []
        try:
            hostname = socket.gethostname()
            for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
                ip = info[4][0]
                if ip and not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
        except OSError:
            pass
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.connect(("10.255.255.255", 1))
                ip = probe.getsockname()[0]
                if ip and not ip.startswith("127.") and ip not in ips:
                    ips.insert(0, ip)
            finally:
                probe.close()
        except OSError:
            pass
        urls = [f"http://{ip}:{port}" for ip in ips]
        urls.append(f"http://127.0.0.1:{port}")
        return urls

    def local_state(self):
        return {"running": self.is_running(),
                "instance_id": self.instance_id,
                "device": self.device_name,
                "display_name": self.display_name,
                "port": int(self.http_port or 0),
                "urls": self.local_urls(),
                "clients": self.list_clients(),
                "pending": self.list_pending(),
                "error": self.last_start_error}

    # ---- 实时状态订阅（SSE） ----

    def subscribe(self):
        """注册一个 SSE 订阅队列（调用方负责 unsubscribe）。"""
        q = queue.Queue(maxsize=SSE_QUEUE_MAX)
        with self._sub_lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q):
        with self._sub_lock:
            self._subscribers.discard(q)

    def has_subscribers(self):
        with self._sub_lock:
            return bool(self._subscribers)

    def broadcast(self, event, payload):
        """向所有订阅者广播事件；队列满时丢弃最旧一条（状态快照可覆盖）。"""
        with self._sub_lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait((event, payload))
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait((event, payload))
                except queue.Full:
                    pass

    def _close_subscribers(self):
        with self._sub_lock:
            subs = list(self._subscribers)
        for q in subs:
            try:
                q.put_nowait((None, None))
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait((None, None))
                except queue.Full:
                    pass

    def _state_signature(self, payload):
        return json.dumps(
            {"state": payload.get("state"), "schemes": payload.get("schemes"),
             "recent_errors": payload.get("recent_errors")},
            sort_keys=True, ensure_ascii=False, default=str)

    def _publish_state_if_changed(self, force=False):
        """计算当前状态快照，变化（或 force）时广播 state 事件。"""
        with self._sub_lock:
            if not self._subscribers and not force:
                return False
        try:
            payload = self.state_payload()
            sig = self._state_signature(payload)
        except Exception:
            return False
        with self._sub_lock:
            if not force and sig == self._last_state_sig:
                return False
            self._last_state_sig = sig
        self.broadcast("state", payload)
        return True

    def push_state_now(self):
        """动作完成后立即推送一次状态（不等轮询节拍）。"""
        return self._publish_state_if_changed(force=True)

    def _state_watch_loop(self):
        """有 SSE 订阅者时按节拍检查状态变化并推送；无订阅时休眠不轮询。"""
        while not self._stop.is_set():
            with self._sub_lock:
                active = bool(self._subscribers)
            if not active:
                self._last_state_sig = None
                self._stop.wait(0.4)
                continue
            self._publish_state_if_changed(force=False)
            self._stop.wait(self._state_push_interval)

    # ---- 生命周期 ----

    def is_running(self):
        with self._life_lock:
            return bool(self._started)

    def start(self):
        with self._life_lock:
            if self._started:
                return True
            self.last_start_error = ""
            self._last_state_sig = None
            self._stop.clear()
            if self._enable_http:
                try:
                    srv = self._create_http_server()
                except Exception as e:
                    srv = None
                    self.last_start_error = str(e)
                    self._log(f"HTTP 服务启动失败：{e}", "WARN")
                self._httpd = srv
                if srv is not None:
                    self.http_port = int(srv.server_address[1])
                    self._http_thread = threading.Thread(
                        target=srv.serve_forever, kwargs={"poll_interval": 0.2},
                        daemon=True, name="lan-http")
                    self._http_thread.start()
                    self._state_thread = threading.Thread(
                        target=self._state_watch_loop, daemon=True,
                        name="lan-state-watch")
                    self._state_thread.start()
            if self._httpd is not None and self._enable_discovery:
                try:
                    self._open_discovery()
                except Exception as e:
                    self._log(f"自动发现启动失败：{e}", "WARN")
                    self._close_discovery()
            self._started = (self._httpd is not None) or (not self._enable_http)
            ok = self._started
            urls = self.local_urls() if ok else []
        if ok and self.http_port:
            self._log(f"服务已启动：{urls[0] if urls else self.http_port}")
        elif not ok:
            self._log("服务未启动（端口绑定失败）", "WARN")
        return ok

    def stop(self):
        with self._life_lock:
            if not self._started and self._httpd is None and self._disc_sock is None:
                return
            self._stop.set()
            httpd, self._httpd = self._httpd, None
            http_thread, self._http_thread = self._http_thread, None
            disc_thread, self._disc_thread = self._disc_thread, None
            state_thread, self._state_thread = self._state_thread, None
            self._started = False
            self.http_port = 0
        with self._pair_lock:
            self._pending.clear()
        self._close_subscribers()
        self._close_discovery()
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        for th in (state_thread, http_thread, disc_thread):
            if th is not None and th.is_alive():
                try:
                    th.join(timeout=1.5)
                except Exception:
                    pass

    def _create_http_server(self):
        return create_lan_http_server(self, self._preferred_port,
                                      self._port_tries)

    # ---- 状态与动作（HTTP handler 调用） ----

    def state_payload(self):
        state = self._host.fleet_state() or {}
        try:
            schemes = self._host.schemes() or {}
        except Exception:
            schemes = {}
        return {"ok": True, "instance": self.public_info(),
                "state": state, "schemes": schemes,
                "recent_errors": self.recent_errors(),
                "server_time": self._clock()}

    def handle_action(self, client, body):
        if not isinstance(body, dict):
            return 400, {"ok": False, "error": "请求体格式无效"}
        action = str(body.get("action") or "")
        role_id = str(body.get("role_id") or "")
        hwnd = body.get("hwnd")
        try:
            hwnd = int(hwnd) if hwnd else None
        except (TypeError, ValueError):
            hwnd = None
        name = str(body.get("name") or "")
        try:
            if action == "start_window":
                result = self._host.start_window(role_id, hwnd)
                target = role_id
            elif action == "stop_window":
                result = self._host.stop_window(role_id)
                target = role_id
            elif action == "start_all":
                result = self._host.start_all()
                target = "全部窗口"
            elif action == "stop_all":
                result = self._host.stop_all()
                target = "全部窗口"
            elif action == "select_window":
                result = self._host.select_window(role_id, hwnd)
                target = role_id
            elif action == "switch_scheme":
                result = self._host.switch_scheme(name)
                target = name
            else:
                return 400, {"ok": False, "error": "不支持的操作"}
        except Exception as e:
            self._log(f"远端操作 {action} 异常：{e}", "WARN")
            return 500, {"ok": False, "error": f"操作异常：{e}"}
        who = f"{client.get('label', '')}@{client.get('ip', '')}"
        self._log(f"远端操作：{action} {target}（{who}）")
        try:
            self.push_state_now()
        except Exception:
            pass
        return 200, {"ok": True, "action": action, "result": result}

    def capture_payload(self, role_id, hwnd=None):
        try:
            result = self._host.capture(str(role_id or ""), hwnd)
        except Exception as e:
            return {"ok": False, "reason": "error", "detail": str(e)}
        if not isinstance(result, dict):
            return {"ok": False, "reason": "error", "detail": "截图结果无效"}
        out = dict(result)
        image = out.get("image")
        if isinstance(image, (bytes, bytearray)):
            out["image"] = base64.b64encode(bytes(image)).decode("ascii")
            out["mime"] = "image/png"
        return out

    def frame_payload(self, role_id, hwnd=None, width=720, quality=72,
                      use_cache=True):
        """实时预览帧：缩略 JPEG 字节 + 短缓存 + 同键单飞（并发等待复用）。

        use_cache=False 供 /api/live 视频流逐帧取新图（跳过 0.4s 缓存）。
        """
        role_id = str(role_id or "")
        if not role_id or not _FULLMATCH_ROLE.match(role_id):
            return {"ok": False, "reason": "bad_request",
                    "detail": "缺少或无效的窗口角色"}
        try:
            hwnd_i = int(hwnd or 0)
        except (TypeError, ValueError):
            hwnd_i = 0
        try:
            width_i = max(240, min(1280, int(width or 720)))
        except (TypeError, ValueError):
            width_i = 720
        try:
            quality_i = max(40, min(90, int(quality or 72)))
        except (TypeError, ValueError):
            quality_i = 72
        key = (role_id, hwnd_i, width_i, quality_i)
        now = self._clock()
        with self._frame_lock:
            cached = self._frame_cache.get(key)
            if (use_cache and cached is not None
                    and now - float(cached.get("t") or 0) < FRAME_CACHE_TTL):
                return dict(cached["payload"])
            waiter = self._frame_inflight.get(key)
            if waiter is None:
                event = threading.Event()
                self._frame_inflight[key] = event
                owner = True
            else:
                event = waiter
                owner = False
        if not owner:
            event.wait(timeout=4.0)
            with self._frame_lock:
                cached = self._frame_cache.get(key)
                if cached is not None and float(cached.get("t") or 0) >= now:
                    return dict(cached["payload"])
            return {"ok": False, "reason": "busy",
                    "detail": "截图请求处理中，请稍后重试"}
        try:
            result = self._host.capture(role_id, hwnd_i or None, preview=True,
                                        max_width=width_i, quality=quality_i)
            if not isinstance(result, dict):
                result = {"ok": False, "reason": "error",
                          "detail": "截图结果无效"}
            result = dict(result)
            if result.get("ok") and isinstance(
                    result.get("image"), (bytes, bytearray)):
                result["image"] = bytes(result["image"])
            elif result.get("ok"):
                result = {"ok": False, "reason": "error",
                          "detail": "截图结果缺少图像数据"}
            done = self._clock()
            with self._frame_lock:
                self._frame_cache[key] = {"t": done, "payload": result}
                if len(self._frame_cache) > FRAME_CACHE_MAX:
                    ordered = sorted(
                        self._frame_cache.items(),
                        key=lambda kv: float(kv[1].get("t") or 0))
                    for old_key, _ in ordered[
                            :len(self._frame_cache) - FRAME_CACHE_MAX]:
                        self._frame_cache.pop(old_key, None)
            return dict(result)
        except Exception as e:
            return {"ok": False, "reason": "error", "detail": str(e)}
        finally:
            with self._frame_lock:
                self._frame_inflight.pop(key, None)
            event.set()
