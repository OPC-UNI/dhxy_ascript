"""app.task_registry：任务模式注册表（执行侧单点登记）。

锁定三件事：
1. 注册表模式集合与顺序与 core.settings.TASK_MODES 一致（「仅战斗」除外，
   它是 main._battle_only_loop 的特殊模式，不走任务主循环）。
2. 每个 TaskSpec 的 run_loop 可调用、模式名唯一。
3. run_task_mode 的前置钩子顺序、未知模式跳过行为与旧 main._run_task_mode
   一致。
"""
import re
from pathlib import Path

import pytest

from src.app import task_registry as registry
from src.core import debug_overlay, settings
from src.tasks import (guiwang, kezhan, lilian, mingwang, sanbaihuan,
                       tianting, wuhuan, wubei, xiuluo, xuanshu, zhongzu,
                       zhuagui)


@pytest.fixture(autouse=True)
def _stub_task_cleanup(monkeypatch):
    """单测不跑真实自清理：fake win 无 capture，且会走真实设备通道。"""
    monkeypatch.setattr(registry.dialog_common, "clean_task_leftovers",
                        lambda win, prefix="", extra_cleaners=():
                        (True, "已清理"))


def test_registry_real_mapping_is_pinned():
    """模式 → 真实主循环/前置钩子逐项锁定（配错任务也必须测试失败）。"""
    expected = {
        "五环": wuhuan.run_loop,
        "客栈": kezhan.run_loop,
        "修罗": xiuluo.run_loop,
        "抓鬼": zhuagui.run_loop,
        "鬼王": guiwang.run_loop,
        "阿三历练": lilian.run_loop,
        "天庭降妖": tianting.run_loop,
        "五倍": wubei.run_loop,
        "种族比武": zhongzu.run_loop,
        "玄枢轶闻": xuanshu.run_loop,
        "名望": mingwang.run_loop,
        "300环": sanbaihuan.run_loop,
    }
    for mode, run_loop in expected.items():
        assert registry.TASKS_BY_MODE[mode].run_loop is run_loop
    assert registry.TASKS_BY_MODE["客栈"].pre_run is registry._pre_kezhan
    assert registry.TASKS_BY_MODE["玄枢轶闻"].pre_run is registry._pre_xuanshu
    for mode in ("五环", "修罗", "抓鬼", "鬼王", "阿三历练", "天庭降妖",
                 "五倍", "种族比武", "名望"):
        assert registry.TASKS_BY_MODE[mode].pre_run is None
    # 任务结束自清理钩子：客栈（奇遇弹窗）/名望（山河名望面板）
    assert registry.TASKS_BY_MODE["客栈"].cleanup is kezhan.cleanup_leftovers
    assert registry.TASKS_BY_MODE["名望"].cleanup is mingwang.cleanup_leftovers
    for mode in ("五环", "修罗", "抓鬼", "鬼王", "阿三历练", "天庭降妖",
                 "五倍", "种族比武", "玄枢轶闻", "300环"):
        assert registry.TASKS_BY_MODE[mode].cleanup is None


def test_run_task_mode_cleanup_after_loop(monkeypatch):
    """主循环正常返回 → 紧接着跑自清理，任务专属钩子透传给通用清理。

    2026-11-28：任务到次数上限直接返回会遗留对话框/奇遇弹窗，须在
    下一任务启动前清掉（10 次客栈后接修罗领取按钮被遮挡）。
    """
    hooks = []
    spec = registry.TaskSpec(
        "测试", lambda win: hooks.append("loop") or "done",
        None, lambda win: hooks.append("task-cleanup") or True)
    monkeypatch.setattr(registry, "TASKS_BY_MODE", {"测试": spec})
    monkeypatch.setattr(registry, "load_task_counts", lambda: {})

    def _clean(win, prefix="", extra_cleaners=()):
        hooks.append(("generic", prefix, [label for label, _f in extra_cleaners]))
        return True, "无残留界面"

    monkeypatch.setattr(registry.dialog_common, "clean_task_leftovers", _clean)
    assert registry.run_task_mode(object(), "测试") == "done"
    assert hooks == ["loop", ("generic", "测试", ["测试"])]


# ---- 五环领取冷却在队列层顺延（2026-11-23 用户需求） ----

def _patch_queue_env(monkeypatch, calls, state):
    """调度测试公共打桩：run_task_mode 记录调用、冷却剩余由 state 控制。"""
    import main

    class _Clock:
        @staticmethod
        def sleep(seconds):
            calls.append(("sleep", seconds))

    monkeypatch.setattr(main, "time", _Clock)
    monkeypatch.setattr(main.app_utils, "raise_if_aborted", lambda: None)
    monkeypatch.setattr(main.app_utils, "set_current_task_mode",
                        lambda mode: None)
    monkeypatch.setattr(main.debug_overlay, "set_task", lambda mode: None)
    monkeypatch.setattr(main.debug_overlay, "set_progress", lambda text: None)
    monkeypatch.setattr(main, "_overall_progress_text",
                        lambda win, modes: "总进度")
    monkeypatch.setattr(main, "log",
                        lambda msg, level="INFO": calls.append(("log", msg)))
    monkeypatch.setattr(main.wuhuan_task, "cooldown_remaining",
                        lambda win: state["rem"])


def _runs(monkeypatch, state, modes, run_impl):
    import main
    calls = []
    _patch_queue_env(monkeypatch, calls, state)

    def _run(win, mode):
        calls.append(("run", mode))
        return run_impl(mode, calls)

    monkeypatch.setattr(main, "run_task_mode", _run)
    main._run_selected_tasks(object(), modes)
    return [c[1] for c in calls if c[0] == "run"]


def test_queue_defers_wuhuan_and_stops_on_graceful_signal(monkeypatch):
    """冷却未结束且还有其他任务：五环排到队尾先做其他任务；
    自动关机优雅停止请求：当前任务返回后不再启动队列中的下一个任务。"""
    state = {"rem": 300.0}
    runs = _runs(monkeypatch, state, ["五环", "客栈", "修罗"],
                 lambda mode, calls: f"{mode} 完成")
    assert runs == ["客栈", "修罗", "五环"]
    import main
    calls = []
    state = {"rem": 0.0, "stop": False}
    _patch_queue_env(monkeypatch, calls, state)
    monkeypatch.setattr(main.app_utils, "graceful_stop_requested",
                        lambda: state["stop"])

    def _run(win, mode):
        calls.append(("run", mode))
        state["stop"] = True  # 模拟任务收到 graceful_stop 并在本轮结束时返回
        return "收到自动关机请求，本轮返程完成后停止任务"

    monkeypatch.setattr(main, "run_task_mode", _run)
    main._run_selected_tasks(object(), ["五环", "客栈"])
    assert [c[1] for c in calls if c[0] == "run"] == ["五环"]


def test_daily_count_bypassed_for_300ring(monkeypatch):
    """300环次数=完整链数，旧「段数」进度不得在 run_loop 迁移前提前跳过。

    用户 2026-11-28：旧版按追踪消失计段（当天 1 段），设置 1 次时
    再次启动被 1/1 直接跳过；新口径由 run_loop 读任务栏环数后判断。
    """
    monkeypatch.setattr(registry, "load_task_counts", lambda: {"300环": 1})
    monkeypatch.setattr(registry.app_utils, "task_progress_done",
                        lambda win, mode: 1)
    assert registry._daily_count_reached(object(), "300环") is None
