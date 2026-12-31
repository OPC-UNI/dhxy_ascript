# -*- coding: utf-8 -*-
"""预览「WebView2 运行环境预检」的启动界面流程（开发/演示用）。

复用的就是生产代码 src/app/webview2_runtime.py 里的询问框、原生进度窗、
取消/失败提示框，只是把「首次探测」模拟成未安装，默认模式用桩替换下载与
安装步骤（不联网、不真正安装）。

用法（仓库根目录，源码环境）：
    .venv\\Scripts\\python.exe scripts\\preview_webview2_flow.py
        默认演示：弹出真实询问框 → 点「否」看取消提示后退出；
        点「是」看约 7 秒的原生进度窗（模拟下载/安装阶段）后自动成功继续。

    .venv\\Scripts\\python.exe scripts\\preview_webview2_flow.py --fail
        失败路径演示：不下载，直接弹自动安装失败框并给出下载指引。

    .venv\\Scripts\\python.exe scripts\\preview_webview2_flow.py --real
        真实安装路径：真的下载微软官方 Evergreen Bootstrapper 并
        `/silent /install` 静默安装（约 1-2 分钟，需联网；本机已有
        WebView2 时由官方安装器做更新/修复）。
"""
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from src.app import webview2_runtime as w  # noqa: E402


def _simulate_first_detection_missing():
    """只让第一次 find_runtime 查不到运行时，后续复查走真实探测。"""
    real_read, real_scan = w._read_registry_entries, w._scan_install_roots
    first = {"flag": True}

    def fake_read():
        return [] if first["flag"] else real_read()

    def fake_scan():
        if first["flag"]:
            first["flag"] = False
            return []
        return real_scan()

    w._read_registry_entries = fake_read
    w._scan_install_roots = fake_scan


def main():
    mode = "sim"
    if "--real" in sys.argv:
        mode = "real"
    elif "--fail" in sys.argv:
        mode = "fail"

    _simulate_first_detection_missing()
    fake_info = {
        "version": "149.0.4022.98（演示）",
        "folder": r"C:\Program Files (x86)\Microsoft\EdgeWebView\Application",
    }
    if mode == "sim":
        def fake_download(dest):
            time.sleep(1.5)  # 模拟下载安装器阶段
            return None

        def fake_run(exe_path):
            time.sleep(4.5)  # 模拟静默安装阶段
            return None

        def fake_wait(timeout=10.0):
            time.sleep(1.0)  # 模拟确认安装结果阶段
            return fake_info

        w._download_bootstrapper = fake_download
        w._run_bootstrapper = fake_run
        w._wait_runtime = fake_wait
    elif mode == "fail":
        w._download_bootstrapper = \
            lambda dest: "ConnectionError: 模拟断网（预览）"
        w.webbrowser.open = \
            lambda url: print("[预览] 此处会打开浏览器下载页:", url)

    print("[预览] 模式=%s，模拟首次探测未安装 WebView2" % mode)
    ok = w.ensure_ready()
    print("[预览] ensure_ready() ->", ok)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
