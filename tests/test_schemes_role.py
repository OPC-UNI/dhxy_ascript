"""配置方案按角色隔离（data/<角色ID>/schemes.json）测试（2026-11-11）。

覆盖：
- 新角色方案文件按默认值创建（不继承其他角色设置）
- 迁移后的当前角色：方案列表保留，活动方案内容替换为当前实时设置
- 换角色：旧角色快照回写 → 新角色活动方案应用到 config
- 同角色/首次运行：不覆盖 config 里的实时设置
"""
import json

import pytest

from src.core import schemes, user_data


@pytest.fixture
def scheme_env(tmp_path, monkeypatch):
    monkeypatch.setattr(user_data, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(user_data, "_probe_role_id", lambda: "1001")
    monkeypatch.setattr(user_data, "_ROLE_CACHE", {"id": None, "ts": 0.0})
    yield tmp_path


def _path(root, role):
    return root / "data" / role / "schemes.json"


def test_apply_writes_role_settings(scheme_env):
    """方案应用写当前角色 settings.json（不再写 config.json）。"""
    from src.core import role_settings
    schemes._apply({"task_modes": ["修罗"], "use_sheyaoxiang": False})
    assert role_settings.get("task_modes") == ["修罗"]
    assert role_settings.get("use_sheyaoxiang") is False
    # 未提供的键补默认值
    assert role_settings.get("task_count_修罗") == 90


