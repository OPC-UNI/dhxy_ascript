"""多窗口注册表：迁移/勾选/选中/灰行/目标注入（不碰真实 config）。"""
import types

import pytest

from src.app import window_registry


def _win(hwnd, role, server="一生所爱", name="甲"):
    title = (f"大话西游2经典版 $Revision: 1 - {server} - "
             f"{name}（ID：{role}）")
    return types.SimpleNamespace(hwnd=hwnd, title=title)


def _info(hwnd, role, server="一生所爱", name="甲"):
    w = _win(hwnd, role, server, name)
    return {"hwnd": hwnd, "title": w.title, "role_id": str(role),
            "server": server, "name": name, "logged_in": True}


@pytest.fixture
def env(monkeypatch):
    store = {}
    ctx = {"infos": [], "wins": [], "targets": [], "selected": []}
    monkeypatch.setattr(window_registry.app_utils, "kv_read_fresh",
                        lambda key, default=None: store.get(key, default))
    monkeypatch.setattr(window_registry.app_utils, "kv_save_merged",
                        lambda key, value: store.__setitem__(key, value))
    monkeypatch.setattr(window_registry.user_data, "set_selected_role",
                        lambda rid: ctx["selected"].append(rid))
    monkeypatch.setattr(window_registry.game, "list_main_window_infos",
                        lambda: list(ctx["infos"]))
    monkeypatch.setattr(window_registry.game, "list_main_windows",
                        lambda: list(ctx["wins"]))
    monkeypatch.setattr(window_registry.game, "set_process_target",
                        lambda role, hwnd=0, title="", strict=False:
                        ctx["targets"].append((role, hwnd, strict)))
    monkeypatch.setattr(window_registry.game, "clear_process_target",
                        lambda: ctx["targets"].append(("clear",)))
    window_registry.reset_cache()
    yield store, ctx
    window_registry.reset_cache()


def test_closed_window_removed_and_selection_falls_back(env, monkeypatch):
    """窗口关闭移除/回落/重开恢复；新窗口默认加入，手动取消按角色记忆。"""
    store, ctx = env
    ctx["infos"] = [_info(1, 111, name="甲")]
    ctx["wins"] = [_win(1, 111, name="甲")]
    monkeypatch.setattr(window_registry.game, "bound_window_id", lambda: None)
    window_registry.ensure_initialized()  # 无旧绑定：选第一个已登录窗口 111
    # 新识别到的窗口 222 默认加入多开；手动取消勾选后保持未加入
    ctx["infos"].append(_info(2, 222, name="乙"))
    ctx["wins"].append(_win(2, 222, name="乙"))
    rows = {r["role_id"]: r for r in window_registry.list_rows()["rows"]}
    assert rows["222"]["enabled"] is True
    window_registry.set_enabled("222", False)
    window_registry.set_enabled("333", True)
    assert window_registry.enabled_roles() == ["111", "333"]

    # 111 关闭：不再出行（勾选状态仍按角色持久化），选中回落到 222
    ctx["infos"] = [_info(2, 222, name="乙")]
    ctx["wins"] = [_win(2, 222, name="乙")]
    data = window_registry.list_rows()

    by_role = {r["role_id"]: r for r in data["rows"] if r["role_id"]}
    assert set(by_role) == {"222"}
    assert data["selected"] == "222"
    assert data["selected_hwnd"] == 2
    assert by_role["222"]["selected"] is True
    assert by_role["222"]["enabled"] is False  # 手动取消勾选按角色记忆
    assert ctx["targets"][-1] == ("222", 2, False)
    saved = store[window_registry.STATE_KEY]
    assert saved["selected"] == "222"
    assert saved["roles"]["111"]["enabled"] is True  # 重开恢复勾选
    assert saved["roles"]["222"]["enabled"] is False
    assert saved["roles"]["333"]["enabled"] is True
    assert "111" not in by_role and "333" not in by_role

    # 111 重开：重新出现在窗口管理，保留勾选；当前窗口仍是 222
    ctx["infos"] = [_info(1, 111, name="甲"), _info(2, 222, name="乙")]
    ctx["wins"] = [_win(1, 111, name="甲"), _win(2, 222, name="乙")]
    data = window_registry.list_rows()
    by_role = {r["role_id"]: r for r in data["rows"] if r["role_id"]}
    assert by_role["111"]["live"] is True
    assert by_role["111"]["enabled"] is True
    assert by_role["111"]["selected"] is False
    assert by_role["222"]["selected"] is True
    assert by_role["222"]["enabled"] is False


def test_rows_carry_stable_tab_seq(env, monkeypatch):
    """窗口 Tab 固定顺序：seq 按角色首次出现顺序，选中/勾选不重排。

    2026-11-22 v2：Tab 在启动/停止/选中时跳位会点错，seq 必须在
    list_rows 多次调用间保持一致（角色 dict 插入序）。
    """
    store, ctx = env
    ctx["infos"] = [_info(1, 111, name="甲"), _info(2, 222, name="乙"),
                    _info(3, 333, name="丙")]
    ctx["wins"] = [_win(1, 111, name="甲"), _win(2, 222, name="乙"),
                   _win(3, 333, name="丙")]
    monkeypatch.setattr(window_registry.game, "bound_window_id", lambda: None)
    window_registry.ensure_initialized()      # 111 首个进入注册表
    first = {r["role_id"]: r["seq"] for r in window_registry.list_rows()["rows"]
             if r["role_id"]}
    assert first["111"] < first["222"] < first["333"]  # 活窗口出现顺序
    window_registry.set_enabled("222", True)
    window_registry.select("222", 2)
    second = {r["role_id"]: r["seq"] for r in window_registry.list_rows()["rows"]
              if r["role_id"]}
    assert second == first                    # 勾选/选中变化不改 seq
