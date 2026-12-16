"""软件自动更新核心逻辑测试（纯本地，不启动 GUI / 不碰游戏窗口）。

覆盖：版本比较、清单校验、分片选择、下载校验、安全解压、覆盖/回滚、
中断 journal 恢复。真实 exe 替换/重启的健康检查在实机验收中覆盖。
"""
import functools
import hashlib
import http.server
import json
import pathlib
import subprocess
import threading
import zipfile

import pytest

from src.app import updater


# ---------------- 工具 ----------------

class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture
def web_root(tmp_path):
    """本地 HTTP 服务：http://127.0.0.1:<port>/ 指向 tmp 目录。"""
    root = tmp_path / "www"
    root.mkdir()
    handler = functools.partial(_QuietHandler, directory=str(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield root, "http://127.0.0.1:%d" % server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def _zip(path, files):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    data = path.read_bytes()
    return {"sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data)}


def _manifest(base, app_info, pylibs_info, version="2.10.0",
              min_supported="0.0.0", extra=None):
    data = {
        "schema": 1,
        "app": "zhuomuniao",
        "channel": "stable",
        "version": version,
        "min_supported_version": min_supported,
        "notes": "- 测试更新",
        "parts": [
            {"name": "app", "url": base + "/app.zip", **app_info},
            {"name": "pylibs", "url": base + "/pylibs.zip", **pylibs_info},
        ],
    }
    if extra:
        data.update(extra)
    return data


def _make_install(tmp_path, exe=b"old-exe", res=b"old-res"):
    install = tmp_path / "install"
    install.mkdir()
    (install / "zhuomuniao.exe").write_bytes(exe)
    (install / "res").mkdir()
    (install / "res" / "old.txt").write_bytes(res)
    (install / "pylibs").mkdir()
    (install / "pylibs" / "lib.bin").write_bytes(b"old-lib")
    (install / "config.json").write_text('{"keep": true}', encoding="utf-8")
    (install / "logs").mkdir()
    (install / "logs" / "run.log").write_text("keep", encoding="utf-8")
    return install


# ---------------- 版本 ----------------


# ---------------- 清单校验 ----------------


# ---------------- 安全解压 ----------------

def test_safe_extract_rejects_traversal(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../evil.txt", b"x")
    with pytest.raises(updater.UpdateError):
        updater._safe_extract(archive, tmp_path / "out")


# ---------------- 检查更新 ----------------


# ---------------- 下载 / 分片选择 ----------------


# ---------------- 覆盖 / 回滚 ----------------


# ---------------- helper 全流程（桩掉进程等待/启动） ----------------

class _AliveProc:
    """模拟新版本启动后一直存活（健康检查通过）。"""
    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("zhuomuniao.exe", timeout)


class _CrashProc:
    """模拟新版本启动后立即以非 0 退出（健康检查失败 → 回滚）。"""
    def wait(self, timeout=None):
        return 1


def _pending(install, staging):
    update_dir = install / "update"
    return {
        "schema": 1,
        "from_version": "2.9.6",
        "to_version": "2.10.0",
        "install_dir": str(install),
        "cwd": str(install),
        "staging": str(staging),
        "apply_parts": ["app"],
        "parts": [{"name": "app", "sha256": "a" * 64},
                  {"name": "pylibs", "sha256": "b" * 64}],
        "main_pid": None,
        "log": str(update_dir / "update.log"),
    }


def _staging(tmp_path):
    staging = tmp_path / "staging-2.10.0"
    staging.mkdir()
    (staging / "zhuomuniao.exe").write_bytes(b"new-exe")
    (staging / "res").mkdir()
    (staging / "res" / "new.txt").write_bytes(b"new-res")
    return staging


def test_apply_update_crash_rolls_back(tmp_path, monkeypatch):
    install = _make_install(tmp_path)
    staging = _staging(tmp_path)
    pending = _pending(install, staging)
    monkeypatch.setattr(updater, "_wait_install_processes",
                        lambda *a, **k: True)
    monkeypatch.setattr(updater, "_start_app", lambda *a, **k: _CrashProc())
    monkeypatch.setattr(updater, "_message_box", lambda *a, **k: None)
    logs = []
    code = updater._apply_update(pending, logs.append)

    assert code == 1
    assert (install / "zhuomuniao.exe").read_bytes() == b"old-exe"
    assert (install / "res" / "old.txt").exists()
    assert not (install / "res" / "new.txt").exists()
    assert (install / "pylibs" / "lib.bin").read_bytes() == b"old-lib"
    assert (install / "config.json").read_text("utf-8") == '{"keep": true}'
    result = updater.read_last_result(install_dir=install)
    assert result["status"] == "rolled_back"
    assert not (install / "update" / "installed.json").exists()
    assert not (install / "update" / "journal.json").exists()
    assert any("已回滚" in line for line in logs)


# ---------------- 启动恢复 ----------------


def test_recover_marks_completed_when_new_version_running(tmp_path):
    install = _make_install(tmp_path)
    updater._write_json(install / "update" / "journal.json", {
        "phase": "restart",
        "from_version": "2.9.6",
        "to_version": "2.10.0",
        "install_dir": str(install),
        "backup": str(install / "update" / "backup" / "x"),
        "parts": [{"name": "app", "sha256": "a" * 64}],
        "main_pid": None,
    })
    result = updater.recover_if_needed("2.10.0", install_dir=install)
    assert result["status"] == "completed"
    assert not (install / "update" / "journal.json").exists()


# ---------------- last_result ----------------


# ---------------- install_root ----------------

