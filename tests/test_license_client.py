"""雪松授权客户端单测：验签、过期/撤销/指纹、激活、心跳降级、后台心跳。"""
import base64
import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from Crypto.Signature import pss

from src.core import license_client as lc


@pytest.fixture(scope="module")
def rsa_key():
    return RSA.generate(2048)


@pytest.fixture(scope="module")
def public_pem(rsa_key):
    return rsa_key.publickey().export_key().decode()


def make_license(key, fingerprint, status="active", start_delta=-1, end_delta=30,
                 **extra):
    now = datetime.now(timezone.utc)
    payload = {
        "license_key": "LIC-DEVICE-TEST",
        "hardware_fingerprint": fingerprint,
        "status": status,
        "start_date": (now + timedelta(days=start_delta)).isoformat(),
        "end_date": (now + timedelta(days=end_delta)).isoformat(),
        "max_activations": 1,
        "authorization_code": "LIC-TEST-CODE",
    }
    payload.update(extra)
    data = json.dumps(payload)
    signature = pss.new(key, salt_bytes=32).sign(SHA256.new(data.encode()))
    outer = {
        "data": data,
        "signature": base64.b64encode(signature).decode(),
        "algorithm": "RSA-PSS-SHA256",
    }
    return base64.b64encode(json.dumps(outer).encode()).decode()


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append((url, json))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return FakeResponse(*item)


@pytest.fixture
def client(tmp_path, rsa_key, public_pem, monkeypatch):
    monkeypatch.setattr(lc, "machine_fingerprint", lambda: "fp-test")
    return lc.LicenseClient(
        "http://license.test", public_pem, app_version="2.13.0",
        data_dir=tmp_path / "_license")


def test_verify_component_error_not_reported_as_tampered(rsa_key, public_pem,
                                                        monkeypatch):
    """打包缺原生模块（OSError）须带出底层原因，不能误报签名被篡改。

    2026-11-20 v2.14.0 打包事故：pycryptodome 4.x 的 Crypto.Util._base64
    未被 Nuitka 收录，RSA.import_key 抛 OSError，旧实现统一报「签名校验
    失败」，SOURCE 正常、打包版全部无法激活且看不出原因。
    """
    lic = make_license(rsa_key, "fp-test")

    def _broken(_pem):
        raise OSError("Cannot load native module 'Crypto.Util._base64'")

    monkeypatch.setattr(lc.RSA, "import_key", _broken)
    with pytest.raises(lc.LicenseError) as ei:
        lc.verify_license_file(lic, public_pem, "fp-test")
    assert ei.value.code == "crypto"
    assert "Crypto.Util._base64" in ei.value.message


def test_pycryptodome_pinned_below_4_for_nuitka():
    """pycryptodome 必须锁 3.x，否则打包版验签全部失败。

    4.x 的 Crypto.IO.PEM 依赖 ctypes 动态加载的 Crypto.Util._base64
    （RSA.import_key 按需导入），Nuitka ImplicitImports 的原生模块清单
    是硬编码的、不认识它，打包后抛 OSError（2026-11-20 v2.14.0 打包版
    全部无法激活）。依赖被升级/放宽时让 CI 先失败，而不是带着坏包发版。
    """
    import Crypto
    major = int(str(Crypto.__version__).split(".")[0])
    assert major < 4, (
        "pycryptodome %s 与 Nuitka 打包不兼容（见 requirements.txt 注释）"
        % Crypto.__version__)


def test_check_offline_beyond_grace_blocks(client, rsa_key):
    """离线超过宽限期：必须联网校验成功，网络失败直接拦截。

    last_heartbeat 可被改文件冻结在线撤销/过期检查（2026-11-20 实测），
    超过 MAX_OFFLINE_SECONDS 后不允许再按离线放行。
    """
    lic = make_license(rsa_key, "fp-test")
    client._save_record({
        "license_key": "LIC-DEVICE-TEST", "license_file": lic,
        "public_key": client.public_key_pem,
        "last_heartbeat": time.time() - lc.MAX_OFFLINE_SECONDS - 60,
    })
    client._session = FakeSession([__import__("requests").ConnectionError("down")])
    with pytest.raises(lc.LicenseError) as ei:
        client.check(online=True)
    assert ei.value.code == "network"
    assert "联网" in ei.value.message


def test_check_future_heartbeat_forces_online(client, rsa_key):
    """last_heartbeat 在未来 = 记录被改/时钟回拨：不信任，强制联网。

    旧实现下未来时间戳让 elapsed 为负、心跳永不发送，撤销检查被冻结。
    """
    lic = make_license(rsa_key, "fp-test")
    client._save_record({
        "license_key": "LIC-DEVICE-TEST", "license_file": lic,
        "public_key": client.public_key_pem,
        "last_heartbeat": time.time() + 10 ** 9,
    })
    client._session = FakeSession([__import__("requests").ConnectionError("down")])
    with pytest.raises(lc.LicenseError) as ei:
        client.check(online=True)
    assert ei.value.code == "network"  # 未按离线放行（stale 强制在线）
    # 联网成功时正常放行并刷新心跳
    client._session = FakeSession([(200, {"code": lc.CODE_OK, "data": {
        "status": "active", "heartbeat_interval": 300}})])
    info = client.check(online=True)
    assert info["status"] == lc.STATUS_ACTIVE
    assert info["offline"] is False


def test_record_public_key_not_trusted(client):
    """整份 license.json 换成攻击者公钥 + 自签许可证不通过。

    信任锚是随包分发的产品公钥；记录文件里的 public_key 只是历史字段，
    参与验签等于把钥匙和锁放在同一个可改的抽屉里（2026-11-20 实测）。
    """
    forged_key = RSA.generate(2048)
    forged_lic = make_license(forged_key, "fp-test", end_delta=3650)
    client._save_record({
        "license_key": "LIC-DEVICE-FORGED", "license_file": forged_lic,
        "public_key": forged_key.publickey().export_key().decode(),
        "last_heartbeat": time.time() - 60,
    })
    with pytest.raises(lc.LicenseError) as ei:
        client.check(online=False)
    assert ei.value.code == "bad_license"


# ---------- 后台周期心跳（start_heartbeat_loop） ----------

def _seed_record(client, rsa_key, **extra):
    """写入一条本地许可证记录（服务端可下发的字段按需覆盖）。"""
    lic = make_license(rsa_key, "fp-test")
    rec = {
        "license_key": "LIC-DEVICE-TEST", "license_file": lic,
        "public_key": client.public_key_pem, "last_heartbeat": 0,
        "heartbeat_interval": 0.05,  # 配合 MIN_HEARTBEAT_LOOP_INTERVAL 的测试值
    }
    rec.update(extra)
    client._save_record(rec)
    return rec


def _start_heartbeat(client, session, monkeypatch):
    """测试用启动：把间隔下限压到 0.05s，返回收集到的日志 (level, msg)。"""
    monkeypatch.setattr(lc, "MIN_HEARTBEAT_LOOP_INTERVAL", 0.05)
    client._session = session
    logs = []
    client.start_heartbeat_loop(
        log=lambda msg, level="SYS": logs.append((level, msg)))
    return logs


def _wait_until(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class RepeatingSession:
    """每次心跳都返回同一成功响应（周期上报测试）。"""

    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append((url, json))
        return FakeResponse(200, self.payload)


class FailingSession:
    """心跳始终网络失败（连续失败告警测试）。"""

    def __init__(self, exc=None):
        self.exc = exc or requests.ConnectionError("down")
        self.calls = []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append((url, json))
        raise self.exc


class SequenceSession:
    """按顺序返回响应，最后一个响应重复使用（撤销→恢复测试）。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append((url, json))
        item = self.responses.pop(0) if len(self.responses) > 1 \
            else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return FakeResponse(*item)


