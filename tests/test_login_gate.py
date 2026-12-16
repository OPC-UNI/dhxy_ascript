"""已登录判定 + 顶号任务中止。

2026-11-22 用户规则：
1. 「其它玩家已经用这个账号登录，请立即退出游戏」属于未登录状态
   （标题仍带 ID，需画面兜底）。
2. 任务进程复用 follow/战斗线程已有的对话区 OCR 命中顶号 → 立即中止
   （方案 A，零额外截图/OCR）。
"""
import types

import numpy as np
import pytest

from src.core import app_utils
from src.device import dialog_common, game


class _Win:
    def __init__(self, title, hwnd=1):
        self.title = title
        self.hwnd = hwnd
        self.captures = 0

    def capture(self, force_activate=False):
        assert force_activate is False  # 轮询截图禁止抢前台
        self.captures += 1
        return object()


def _items(*texts, score=0.9):
    return [(t, [0, 0, 1, 1], score) for t in texts]


@pytest.fixture(autouse=True)
def _clean_cache(monkeypatch):
    game.reset_kicked_cache()
    app_utils.reset_session_abort()
    monkeypatch.setattr(app_utils, "log", lambda *a, **k: None)
    # 顶号画面检测开关默认关闭；本文件测的是检测逻辑本身，统一打开，
    # 开关关闭的零检测行为由 test_switch_off_skips_screen_check 单独覆盖
    from src.core import settings as core_settings
    monkeypatch.setattr(core_settings, "load_kicked_detect", lambda: True)
    yield
    game.reset_kicked_cache()
    app_utils.reset_session_abort()


def test_detect_capture_failure_is_not_kicked(monkeypatch):
    """截图失败按未命中（继续按标题判定），不误报未登录。"""
    win = _Win("大话西游2经典版 - 一生所爱 - 甲（ID：111）")
    win.capture = lambda force_activate=False: None
    assert game._detect_kicked_dialog(win) is False


def test_switch_off_skips_screen_check(monkeypatch):
    """顶号画面检测开关关闭（默认，2026-12-01）：零截窗/零 OCR。

    关闭时 window_logged_in 只按标题账号 ID 判定；启动前 fresh 复检
    同样跳过画面检测（开关是总开关，不是缓存开关）。
    """
    from src.core import settings as core_settings
    monkeypatch.setattr(core_settings, "load_kicked_detect", lambda: False)
    win = _Win("大话西游2经典版 - 一生所爱 - 甲（ID：111）")
    calls = []
    monkeypatch.setattr(game, "_detect_kicked_dialog",
                        lambda w: calls.append(w) or True)
    assert game.kicked_dialog_visible(win) is False
    assert game.kicked_dialog_visible(win, fresh=True) is False
    assert game.window_logged_in(win) is True   # 标题已登录 = 已登录
    assert calls == []


def test_abort_if_kicked_sets_session_abort_once(monkeypatch):
    """顶号 OCR 命中：置会话中止标志 + ERROR 仅一次 + 主线程抛出。"""
    logs = []
    monkeypatch.setattr(app_utils, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))
    assert dialog_common.abort_if_kicked(
        _items("其它玩家已经用这个账号登录，请立即退出游戏"), where="[修罗]")
    assert "[修罗]" in app_utils.session_abort_reason()
    assert sum(1 for lv, _ in logs if lv == "ERROR") == 1
    # 重复命中（follow/战斗线程先后发现）不重复告警
    assert dialog_common.abort_if_kicked(_items("请立即退出游戏"))
    assert sum(1 for lv, _ in logs if lv == "ERROR") == 1
    with pytest.raises(app_utils.SessionAbort):
        app_utils.raise_if_aborted()


