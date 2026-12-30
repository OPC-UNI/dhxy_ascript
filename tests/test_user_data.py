"""角色数据目录（data/<角色ID>/）迁移与隔离测试（2026-11-11）。

覆盖：
- 角色 ID 解析（标题 / 角色键 / _default 兜底）
- 旧版 config/schemes/task_stats 迁移：按角色拆 state、方案/成就/
  高性能缓存只复制给迁移时当前角色（用户 2026-11-11 选择 B）
- 根目录旧文件原样保留（回滚安全）、迁移幂等
- 非 ID 键进 _default 并保留 legacy 原样
- 角色间 state/高性能缓存隔离
- 迁移时无绑定 → 首次绑定真实角色后认领 _default 数据
"""
import json

import pytest

from src.core import user_data

# conftest 的 autouse fixture 会把 _probe_role_id 换成固定值；模块导入时
# 先捕获原函数（角色解析顺序测试需要）。
_ORIGINAL_PROBE = user_data._probe_role_id


@pytest.fixture
def role_env(tmp_path, monkeypatch):
    monkeypatch.setattr(user_data, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(user_data, "_probe_role_id", lambda: "1001")
    monkeypatch.setattr(user_data, "_ROLE_CACHE", {"id": None, "ts": 0.0})
    yield tmp_path


def _write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _legacy(tmp_path):
    cfg = {
        "task_progress": {
            "（ID：1001）": {"date": "2026-11-11", "modes": {"修罗": 5}},
            "（ID：2002）": {"date": "2026-11-10", "modes": {"五倍": 2}},
            "大话西游2经典版": {"date": "2026-11-09", "modes": {"修罗": 1}},
        },
        "sheyaoxiang_last_use": {"（ID：1001）": 111, "（ID：2002）": 222},
        "clear_screen_state": {"（ID：1001）": 10, "（ID：2002）": 20},
        "mingwang_race": {
            "（ID：1001）": {"date": "2026-11-11", "race": "魔族"},
            "": {"date": "2026-11-10", "race": "仙族"},
        },
        "group_member_actions": {"m1": {"char": "攻击", "beast": "防御"}},
        "group_last_scan": {"leader": {"id": "m1"}},
        "group_detected": True,
        "high_perf_cache": {"btn": [800, 600, 1, 2]},
        "bound_window_id": {"id": "（ID：1001）", "hwnd": 1,
                            "title": "大话西游2经典版 - 服务器 - 角色（ID：1001）"},
    }
    _write_json(tmp_path / "config.json", cfg)
    _write_json(tmp_path / "schemes.json",
                {"active": "默认", "默认": {"task_modes": ["修罗"]},
                 "另一套": {"task_modes": ["五倍"]}})
    _write_json(tmp_path / "task_stats.json",
                {"total": {"rounds": 9, "battles": 3, "seconds": 60,
                           "modes": {}}, "daily": {}})
    return cfg


def test_migrate_splits_state_and_copies_current_only(role_env):
    _legacy(role_env)
    before = {name: (role_env / name).read_text(encoding="utf-8")
              for name in ("config.json", "schemes.json", "task_stats.json")}
    result = user_data.migrate_if_needed()
    assert result["migrated"] is True
    assert result["role"] == "1001"

    root = role_env / "data"
    cur = root / "1001"
    assert json.loads((cur / "schemes.json").read_text(encoding="utf-8"))["active"] == "默认"
    assert json.loads((cur / "task_stats.json").read_text(
        encoding="utf-8"))["total"]["rounds"] == 9
    assert json.loads((cur / "high_perf_cache.json").read_text(
        encoding="utf-8")) == {"btn": [800, 600, 1, 2]}

    state = user_data.read_state("1001")
    assert state["task_progress"]["modes"] == {"修罗": 5}
    assert state["sheyaoxiang_last_use"] == 111
    assert state["clear_screen_state"] == 10
    assert state["mingwang_race"]["race"] == "魔族"
    # 组号相关状态归迁移时当前角色
    assert state["group_member_actions"]["m1"]["char"] == "攻击"
    assert state["group_last_scan"]["leader"]["id"] == "m1"
    assert state["group_detected"] is True

    # 其他角色只拿自己的 state，不继承方案/成就/高性能缓存（用户选择 B）
    other = root / "2002"
    assert (other / "state.json").exists()
    assert not (other / "schemes.json").exists()
    assert not (other / "task_stats.json").exists()
    assert not (other / "high_perf_cache.json").exists()
    assert user_data.read_state("2002")["task_progress"]["modes"] == {"五倍": 2}

    # 非 ID 键进 _default，完整原映射保留在 legacy
    default = user_data.read_state(user_data.DEFAULT_ROLE)
    assert default["task_progress"]["modes"] == {"修罗": 1}
    assert default["mingwang_race"]["race"] == "仙族"
    assert "大话西游2经典版" in default["legacy"]["task_progress"]
    assert "" in default["legacy"]["mingwang_race"]

    # 根目录旧文件原样保留（回滚安全）
    for name, content in before.items():
        assert (role_env / name).read_text(encoding="utf-8") == content

    meta = user_data.read_meta()
    assert meta["layout"] == user_data.LAYOUT_VERSION
    assert meta["migration_role"] == "1001"
    assert "2002" in meta["known_roles"]
    assert set(meta["copied"]) == {"schemes", "stats", "high_perf"}
    assert meta["stats_imported"] is True


def _patch_remove(monkeypatch, root):
    from src.core import app_utils

    def fake(keys):
        data = json.loads((root / "config.json").read_text(encoding="utf-8"))
        n = 0
        for key in keys:
            if key in data:
                del data[key]
                n += 1
        (root / "config.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return n
    monkeypatch.setattr(app_utils, "kv_remove_many_merged", fake)


# ---- 角色解析顺序：绑定记录优先（2026-11-13 组号 pass 切 Tab 漂移修复） ----

class _TitleWin:
    def __init__(self, title):
        self.title = title


def test_probe_role_prefers_binding_over_live_title(monkeypatch):
    """组号 pass 切到队员 Tab 时窗口标题短暂变成队员账号：绑定窗口仍在，
    角色仍取绑定记录（队长），不随标题漂移；未绑定才退回实时标题。"""
    from src.device import game
    monkeypatch.setattr(
        game, "bound_window_id",
        lambda: {"id": "（ID：286958560）", "hwnd": 1,
                 "title": "服务器 - 队长（ID：286958560）"})
    monkeypatch.setattr(
        game, "find_bound_window",
        lambda: _TitleWin("服务器 - 队员（ID：214369642）"))
    monkeypatch.setattr(
        game, "find_main_window",
        lambda: _TitleWin("服务器 - 队员（ID：214369642）"))
    assert _ORIGINAL_PROBE() == "286958560"

    # 未绑定：退回实时标题（首次运行/绑定丢失场景）
    monkeypatch.setattr(game, "bound_window_id", lambda: None)
    monkeypatch.setattr(game, "find_bound_window", lambda: None)
    assert _ORIGINAL_PROBE() == "214369642"


def test_probe_role_unbound_without_any_game_window(monkeypatch):
    """游戏窗口全部关闭（客户端未启动）：按未绑定处理（None → _default）。

    2026-11-19 用户反馈：此前无窗口时沿用绑定记录，面板会继续展示
    上一次绑定角色的方案列表/进度/成就；绑定记录保留，游戏重新打开
    后按绑定恢复该角色。

    2026-12-30 用户反馈（多窗口模式）：窗口在登录界面 / 被顶号（不存在
    已登录窗口）时成就页同样不得展示上一个角色的数据——get_task_stats
    按注册表选中行登录态取角色，无已登录窗口 → _default 空统计。
    """
    from src.device import game
    monkeypatch.setattr(
        game, "bound_window_id",
        lambda: {"id": "（ID：111）", "hwnd": 1,
                 "title": "服务器 - A（ID：111）"})
    monkeypatch.setattr(game, "find_bound_window", lambda: None)
    monkeypatch.setattr(game, "find_main_window", lambda: None)
    assert _ORIGINAL_PROBE() is None

    from src.app import control_window, window_registry
    from src.core import debug_overlay
    read_roles = []

    def _fake_read(role=None):
        read_roles.append(role)
        return {"total": {"rounds": 3, "battles": 0, "seconds": 60,
                          "modes": {}}, "daily": {}, "session": None}

    monkeypatch.setattr(control_window.game, "list_main_window_infos",
                        lambda: [])
    monkeypatch.setattr(debug_overlay, "read_task_stats", _fake_read)
    # 统计文件按显式角色取路径：_default 不会回落到上一个角色目录
    assert debug_overlay._stats_path("_default").parent.name == "_default"
    assert debug_overlay._stats_path("111").parent.name == "111"

    # 窗口未登录（登录界面 / 被顶号）或标题无 ID（无选中行）：未绑定
    for rows in ([{"role_id": "111", "label": "一生所爱甲",
                   "logged_in": False, "selected": True}],
                 [{"role_id": None, "logged_in": False, "selected": False}]):
        monkeypatch.setattr(window_registry, "list_rows",
                            lambda infos=None, _rows=rows: {"rows": _rows})
        data = control_window.ControlWindow.get_task_stats(object())
        assert read_roles[-1] == user_data.DEFAULT_ROLE == "_default"
        assert data["role"] == {"id": "_default", "label": ""}

    # 选中窗口已登录：按该角色读取统计数据
    monkeypatch.setattr(window_registry, "list_rows", lambda infos=None: {
        "rows": [{"role_id": "111", "label": "一生所爱甲",
                  "logged_in": True, "selected": True}]})
    data = control_window.ControlWindow.get_task_stats(object())
    assert read_roles[-1] == "111"
    assert data["role"] == {"id": "111", "label": "一生所爱甲"}


