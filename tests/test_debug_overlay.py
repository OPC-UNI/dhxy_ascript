"""任务统计（task_stats.json）累积/持久化逻辑测试（统计页后端）。

验证点：
- record_round 计入会话/当日/累计/当前模式；启动期多模式串不计模式
- _stats_tick 按增量计战斗场次与耗时并落盘；session 快照正确
- daily 按模式拆分（统计页「今日」视图数据源）
- 文件缺失/损坏→空结构；clear 删除文件；daily 90 天修剪
"""
import time
from datetime import datetime, timedelta

import pytest

from src.core import debug_overlay as do


@pytest.fixture
def stats_env(monkeypatch, tmp_path):
    """隔离：统计文件指向临时目录 + 重置会话统计全局（不得碰真实
    工程目录的 task_stats.json）。"""
    path = tmp_path / "task_stats.json"
    monkeypatch.setattr(do, "_stats_path", lambda: path)
    monkeypatch.setattr(do, "_stats_data", None)
    monkeypatch.setattr(do, "_session_rounds", 0)
    monkeypatch.setattr(do, "_session_battles", 0)
    monkeypatch.setattr(do, "_session_seconds", 0.0)
    monkeypatch.setattr(do, "_battle_no", 0)
    monkeypatch.setattr(do, "_last_battle_seen", 0)
    monkeypatch.setattr(do, "_last_tick", None)
    monkeypatch.setattr(do, "_session_started_at", 1000.0)
    monkeypatch.setattr(do, "_task", "修罗")
    yield path


def test_stats_path_is_per_role(monkeypatch, tmp_path):
    """成就文件按角色隔离：data/<角色ID>/task_stats.json（2026-11-11）。"""
    from src.core import user_data
    monkeypatch.setattr(user_data, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(user_data, "_probe_role_id", lambda: "1001")
    monkeypatch.setattr(user_data, "_ROLE_CACHE", {"id": None, "ts": 0.0})
    assert do._stats_path() == tmp_path / "data" / "1001" / "task_stats.json"
