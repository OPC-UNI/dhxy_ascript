# -*- coding: utf-8 -*-
"""WebView2 运行环境预检单测：探测优先级、pywebview 漏判兜底、缺失安装流程。"""
from src.app import webview2_runtime as wv


def _install_tree(tmp_path, pv):
    folder = tmp_path / pv
    folder.mkdir(parents=True)
    (folder / "msedgewebview2.exe").write_bytes(b"MZ")
    return str(tmp_path)


def test_find_runtime_and_override_selection(tmp_path, monkeypatch):
    """探测：选主版本达标且 msedgewebview2.exe 真实存在的最高版本；
    低版本/空目录视为未安装。兜底：pywebview 自己的注册表探测漏判时
    显式指定运行时目录，它自己能探测到时不改动设置。"""
    loc = _install_tree(tmp_path, "90.0.1.0")
    _install_tree(tmp_path, "149.0.4022.98")
    monkeypatch.setattr(wv, "_read_registry_entries", lambda: [
        {"pv": "85.0.1.0", "location": loc},   # 主版本 < 86 不可用
        {"pv": "90.0.1.0", "location": loc},
        {"pv": "149.0.4022.98", "location": loc},
        {"pv": "200.0.0.1", "location": loc},  # 目录不存在，忽略
    ])
    monkeypatch.setattr(wv, "_scan_install_roots", lambda: [])
    info = wv.find_runtime()
    assert info["version"] == "149.0.4022.98"
    assert info["folder"].endswith("149.0.4022.98")

    monkeypatch.setattr(wv, "_read_registry_entries", lambda: [
        {"pv": "85.0.1.0", "location": loc},
        {"pv": "0.0.0.0", "location": loc},
    ])
    assert wv.find_runtime() is None

    import webview
    old = webview.settings.get("WEBVIEW2_RUNTIME_PATH")
    try:
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = None
        monkeypatch.setattr(wv, "pywebview_detects_runtime", lambda: False)
        assert wv.configure_runtime(info) is True
        assert webview.settings["WEBVIEW2_RUNTIME_PATH"] == info["folder"]
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = None
        monkeypatch.setattr(wv, "pywebview_detects_runtime", lambda: True)
        assert wv.configure_runtime(info) is True
        assert webview.settings["WEBVIEW2_RUNTIME_PATH"] is None
    finally:
        webview.settings["WEBVIEW2_RUNTIME_PATH"] = old


def test_ensure_ready_installs_when_missing_and_guides_on_failure(monkeypatch):
    """缺失时询问并自动安装，装完直接继续启动（无需重启）；
    取消或自动安装失败时返回 False，失败时显示原因并打开下载页。"""
    info = {"version": "149.0.0.0", "folder": r"C:\wv2\149"}
    boxes, opened = [], []
    monkeypatch.setattr(wv, "_message_box",
                        lambda *a, **k: boxes.append(a) or wv._IDYES)
    monkeypatch.setattr(wv.webbrowser, "open",
                        lambda url: opened.append(url))

    # 已安装：直接放行，不弹框
    monkeypatch.setattr(wv, "find_runtime", lambda: info)
    monkeypatch.setattr(wv, "configure_runtime", lambda info=None: True)
    assert wv.ensure_ready() is True
    assert boxes == []

    # 缺失 → 选是 → 安装成功 → 继续启动
    monkeypatch.setattr(wv, "_run_install_with_ui",
                        lambda: {"ok": True, "info": info, "error": ""})
    missing = lambda: None  # noqa: E731
    monkeypatch.setattr(wv, "find_runtime", missing)
    assert wv.ensure_ready() is True
    assert len(boxes) == 1 and "WebView2" in boxes[0][0]

    # 缺失 → 选否：给出取消提示，不安装
    boxes.clear()
    monkeypatch.setattr(wv, "_message_box",
                        lambda *a, **k: boxes.append(a) or 7)
    monkeypatch.setattr(wv, "_run_install_with_ui",
                        lambda: (_ for _ in ()).throw(AssertionError("不应安装")))
    assert wv.ensure_ready() is False
    assert len(boxes) == 2 and "已取消" in boxes[-1][0]

    # 缺失 → 选是 → 安装失败：显示原因并打开下载页
    boxes.clear()
    monkeypatch.setattr(wv, "_message_box",
                        lambda *a, **k: boxes.append(a) or wv._IDYES)
    monkeypatch.setattr(wv, "_run_install_with_ui", lambda: {
        "ok": False, "info": None, "error": "下载安装器失败：超时"})
    assert wv.ensure_ready() is False
    assert any("下载安装器失败：超时" in b[0] for b in boxes)
    assert opened == [wv.DOWNLOAD_PAGE_URL]
