"""任务进度汇总测试（从 core.settings 拆出的 device.progress）。"""
import time

from src.device import progress


def _today():
    return time.strftime("%Y-%m-%d")


def test_fresh_progress_reads_today_state(monkeypatch):
    monkeypatch.setattr(
        progress.user_data, "get_state",
        lambda *a, **k: {"date": _today(),
                         "modes": {"客栈": 3, "五倍": 2.0, "bad": "x"}})
    monkeypatch.setattr(progress.user_data, "is_migrated", lambda: True)
    assert progress._fresh_progress_modes() == {"客栈": 3, "五倍": 2}


def test_task_progress_summary_300ring_uses_ring_progress(monkeypatch):
    """300环展示口径=任务栏目前环数；次数上限仍是完整链数（用户 2026-11-28）。"""
    monkeypatch.setattr(progress, "load_selected_modes", lambda: ["300环"])
    monkeypatch.setattr(progress, "load_task_counts", lambda: {"300环": 1})
    monkeypatch.setattr(progress, "_fresh_progress_modes", lambda: {})
    monkeypatch.setattr(progress.app_utils, "ring_progress_get",
                        lambda role=None, mode="300环": (168, 300, 0))
    result = progress.task_progress_summary()
    assert result["total"] == 300 and result["done"] == 168
    assert result["percent"] == 56
    item = result["per_task"]["300环"]
    assert item["detail"] == "168/300"
    assert item["done"] == 168 and item["count"] == 300
    assert item["chain_done"] == 0 and item["chain_count"] == 1


