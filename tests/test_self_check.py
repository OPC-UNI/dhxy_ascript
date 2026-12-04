# -*- coding: utf-8 -*-
"""系统页一键自检的评级/报告核心路径测试。

只覆盖「错了会误判环境、误导排障方向」的分支：提权不一致（UIPI）、
PrintWindow 失败/黑帧与遮挡合成结论、窗口最小化、无窗口降级、全正常。
采集层（真实 Win32 调用）不做单测，靠实机自检验证。
"""
from src.app import self_check as sc


def _deep(base, over):
    """dict 深度合并（列表/标量整体覆盖）。"""
    if not isinstance(base, dict) or not isinstance(over, dict):
        return over
    out = dict(base)
    for k, v in over.items():
        out[k] = _deep(base.get(k), v) if isinstance(base.get(k), dict) \
            and isinstance(v, dict) else v
    return out


def _facts(**over):
    base = {
        "app": {"version": "test", "frozen": True, "self_elevated": False},
        "system": {"windows": "Windows 10", "remote": False, "dpi": 96,
                   "screen": (1920, 1080),
                   "virtual_screen": (0, 0, 1920, 1080)},
        "window": {"hwnd": 0x100, "title": "大话西游2经典版 - 角色（ID：1）",
                   "class": "DHXYJYMainFrame", "pid": 1,
                   "process": "xy2_tab_x64.exe", "process_path": "C:/xy2.exe",
                   "game_elevated": False, "iconic": False, "visible": True,
                   "client": (1378, 831), "rect": (0, 0, 1378, 831)},
        "channels": {"iconic": False, "client": (1378, 831),
                     # PrintWindow(3) 正常；备用通道同款
                     "a": {"ok": True, "err": 0, "black": 1.0, "mean": 180.0},
                     "b": {"ok": True, "err": 0, "black": 2.0, "mean": 180.0},
                     "c": {"ok": True, "err": 0, "black": 2.0, "mean": 180.0},
                     "d": {"ok": True, "err": 0, "black": 0.5, "mean": 180.0},
                     "activated": None},
        "occlusion": {"covered": 0.0, "windows": []},
        "input": {"target_hwnd": 0x200, "target_class": "Win32Window",
                  "tab_total": 5, "tab_visible": 1, "foreground": True,
                  "call_ok": True, "ret": 0, "err": 0},
        "resources": {"root": "C:/app", "img_dir": True, "missing": [],
                      "models_ok": True, "model_count": 4,
                      "ocr_ok": True, "ocr_detail": "区域引擎正常"},
        "logs": {"writable": True, "dir": "C:/app/logs", "free_mb": 5000.0},
        "task_running": False,
    }
    return _deep(base, over)


def _item(items, key):
    return next(it for it in items if it["key"] == key)


def test_elevation_mismatch_and_uipi_message_fail():
    """游戏提权、程序未提权：提权项与消息项都判 FAIL，修复指向管理员运行。"""
    f = _facts(window={"game_elevated": True},
               input={"call_ok": False, "err": 5})
    verdict, items = sc.evaluate_facts(f)
    assert verdict == sc.LEVEL_FAIL
    elev = _item(items, "elevation")
    assert elev["level"] == sc.LEVEL_FAIL
    assert "管理员" in elev["fix"]
    msg = _item(items, "message")
    assert msg["level"] == sc.LEVEL_FAIL
    assert "UIPI" in msg["detail"]
    # 报告把 FAIL 排在 PASS 前（复制给作者时一眼看到问题）
    state = sc.build_state(f, verdict, items)
    state["report"] = sc.build_report_text(state)
    assert state["report"].index("[FAIL]") < state["report"].index("[PASS]")


def test_printwindow_false_with_occlusion_fails():
    """PrintWindow FALSE + 被遮挡：明确得出「SDK 回退屏幕抓取会读到遮挡内容」。"""
    f = _facts(window={"game_elevated": True},
               channels={"a": {"ok": False, "err": 5, "black": 0.0}},
               occlusion={"covered": 42.0, "windows": [("浏览器", 120)]})
    verdict, items = sc.evaluate_facts(f)
    assert verdict == sc.LEVEL_FAIL
    a = _item(items, "capture_a")
    assert a["level"] == sc.LEVEL_FAIL and "UIPI" in a["detail"]
    backup = _item(items, "capture_backup")
    assert backup["level"] == sc.LEVEL_WARN and "静默回退" in backup["detail"]
    occ = _item(items, "occlusion")
    assert occ["level"] == sc.LEVEL_FAIL and "屏幕抓取" in occ["detail"]


def test_minimized_window_fails_and_skips_capture():
    """窗口最小化：可见性 FAIL，截屏探测跳过（不是把黑帧当成通道故障）。"""
    f = _facts(window={"iconic": True}, channels=None, occlusion=None)
    verdict, items = sc.evaluate_facts(f)
    assert verdict == sc.LEVEL_FAIL
    assert _item(items, "visibility")["level"] == sc.LEVEL_FAIL
    assert _item(items, "capture_a")["level"] == sc.LEVEL_SKIP
    assert _item(items, "occlusion")["level"] == sc.LEVEL_SKIP


def test_no_window_warns_and_skips_window_checks():
    """没有游戏窗口：不误判 FAIL，窗口相关项跳过，整体 WARN。"""
    f = _facts(window=None, channels=None, occlusion=None, input=None)
    verdict, items = sc.evaluate_facts(f)
    assert verdict == sc.LEVEL_WARN
    assert _item(items, "window")["level"] == sc.LEVEL_WARN
    assert _item(items, "elevation")["level"] == sc.LEVEL_SKIP
    assert _item(items, "capture_a")["level"] == sc.LEVEL_SKIP
    assert _item(items, "occlusion")["level"] == sc.LEVEL_SKIP
    assert _item(items, "message")["level"] == sc.LEVEL_SKIP
    assert _item(items, "tabs")["level"] == sc.LEVEL_SKIP


def test_all_normal_passes_and_report_contains_items():
    """全正常：PASS，报告包含结论/窗口/逐项。"""
    f = _facts()
    verdict, items = sc.evaluate_facts(f)
    assert verdict == sc.LEVEL_PASS
    state = sc.build_state(f, verdict, items)
    state["report"] = sc.build_report_text(state)
    assert "啄木鸟自检报告" in state["report"]
    assert "窗口:" in state["report"]
    assert "[PASS]" in state["report"]
    assert "提权一致性" in state["report"]
