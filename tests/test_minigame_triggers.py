"""小游戏触发时机回归：对话/面板触发门控与 extras 链顺序。

这些测试不依赖真机画面，锁住「未触发不执行」「触发后才执行」「多触发
同时命中时的优先级」三类行为；小游戏实现搬到 minigames/ 后仍必须通过。
"""
import time

from src.minigames import duchong
from src.tasks import kezhan, xuanshu
from src.minigames import mingwang_shahai


# ---- 客栈：拍毒虫优先于已 armed 的音律 ----
def test_kezhan_duchong_priority_over_armed_yinlv(monkeypatch):
    import numpy as np

    monkeypatch.setattr(kezhan, "_kj_frame",
                        lambda win, items: np.zeros((10, 10, 3), np.uint8))
    monkeypatch.setattr(kezhan, "is_in_battle_frame", lambda bgr: False)
    monkeypatch.setattr(kezhan, "_bug_button_pt", lambda bgr: (680, 553))
    monkeypatch.setattr(duchong, "_duchong_next_try", 0.0)
    monkeypatch.setattr(kezhan, "_yinlv_armed_at", time.time())
    monkeypatch.setattr(kezhan, "_yinlv_last_check", 0.0)
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    monkeypatch.setattr(kezhan.game_map, "best_match_np",
                        lambda *a, **k: (0.99, (677, 262)))
    monkeypatch.setattr(kezhan.task_tracker, "find_task", lambda *a: None)
    monkeypatch.setattr(kezhan.task_tracker, "group_tasks",
                        lambda items, xmax=None: [])
    monkeypatch.setattr(kezhan.task_tracker, "panel_row_xmax",
                        lambda img: None)

    calls = []
    monkeypatch.setattr(kezhan, "_play_duchong",
                        lambda win: calls.append("duchong") or (True, "ok"))
    monkeypatch.setattr(kezhan, "_play_yinlv",
                        lambda win, banner_pt=None: calls.append("yinlv")
                        or (kezhan.YINLV_DONE, "ok"))

    assert kezhan._handle_follow_extras(object(), [], None) is True
    assert calls == ["duchong"]  # 面板按钮在场时不再进入音律检测


# ---- 客栈：愿者上钩钓鱼（2026-12-04 用户规则：命中 xuanshu_diaoyu 即钓鱼）----
def _patch_extras_for_diaoyu(monkeypatch, play_result, fail_present=False):
    """装桩 extras 链：只让钓鱼标题检测命中，其余分支全部旁路。"""
    import numpy as np

    calls = []
    monkeypatch.setattr(kezhan, "_kj_frame",
                        lambda win, items: np.zeros((831, 1378, 3), np.uint8))
    monkeypatch.setattr(kezhan, "is_in_battle_frame", lambda bgr: False)
    monkeypatch.setattr(kezhan, "_maybe_retry_pochu_fail", lambda win: False)
    monkeypatch.setattr(kezhan, "_maybe_retry_diaoyu_fail", lambda win: False)
    monkeypatch.setattr(kezhan, "_bug_button_pt", lambda bgr: None)
    monkeypatch.setattr(duchong, "_duchong_next_try", 0.0)
    monkeypatch.setattr(kezhan, "_yinlv_armed_at", 0.0)
    monkeypatch.setattr(kezhan, "_pochu_armed_at", 0.0)
    # 除异觉宝与钓鱼同用 best_match_np：除异觉宝限频跳过，钓鱼标题命中
    monkeypatch.setattr(kezhan, "_chuyijuebao_last_check", time.time())
    monkeypatch.setattr(kezhan, "_diaoyu_last_check", 0.0)
    monkeypatch.setattr(kezhan.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (0.99, (706, 488)))
    monkeypatch.setattr(kezhan, "_diaoyu_fail_panel_present",
                        lambda bgr: fail_present)
    monkeypatch.setattr(kezhan, "_play_diaoyu",
                        lambda win: calls.append(1) or play_result)
    monkeypatch.setattr(kezhan.task_tracker, "find_task", lambda *a: None)
    monkeypatch.setattr(kezhan.task_tracker, "group_tasks",
                        lambda items, xmax=None: [])
    monkeypatch.setattr(kezhan.task_tracker, "panel_row_xmax",
                        lambda img: None)
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    return calls


def test_xuanshu_jiguan_requires_dialog_text(monkeypatch):
    calls = []
    monkeypatch.setattr(xuanshu, "_diaoyu_window_check", lambda *a, **k: False)
    monkeypatch.setattr(xuanshu, "_play_jiguan_puzzle",
                        lambda *a, **k: calls.append("jiguan") or (True, "ok"))
    monkeypatch.setattr(xuanshu.game_map, "find_template_in",
                        lambda *a, **k: None)  # 锄遗聚宝不在场
    assert xuanshu._follow_wait_handler(object(), [], None, None) is False
    assert calls == []  # 没有提示对话，不进入机关流程


# ---- 名望：沙海弹窗检测未 armed 时零截图/零执行 ----
def test_mingwang_shahai_play_not_armed_noop(monkeypatch):
    calls = []

    class _Win:
        def capture(self, **kwargs):
            calls.append("capture")
            return object()

    monkeypatch.setattr(mingwang_shahai, "_shahai_game_armed_at", 0.0)
    monkeypatch.setattr(mingwang_shahai._shahai_minigame, "play_shahai_miyong",
                        lambda *a, **k: calls.append("play") or (True, "ok"))
    assert mingwang_shahai._maybe_play_shahai(_Win()) is False
    assert calls == []
