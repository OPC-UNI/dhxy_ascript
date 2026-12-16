"""多开舰队行数据：管理列表顺序固定（2026-11-22 v2）。"""
from src.app import fleet_api, window_registry


class _TM:
    def running_targets(self):
        return []


class _Host(fleet_api.FleetApiMixin):
    def __init__(self):
        self._tm = _TM()
        self._fleet_starting = False


def _row(role_id, label, seq, selected=False):
    return {
        "key": role_id, "role_id": role_id, "label": label, "server": "",
        "name": "", "hwnd": 0, "title": label, "live": True,
        "logged_in": True, "enabled": True, "selected": selected,
        "selectable": True, "duplicate": False, "seq": seq,
    }


def test_start_rejects_kicked_window(monkeypatch):
    """启动前 fresh 复检：标题已登录但被顶号 → 拒绝启动（2026-11-22）。"""
    host = _Host()
    monkeypatch.setattr(window_registry, "enabled_roles", lambda: ["111"])
    monkeypatch.setattr(window_registry, "resolve_target",
                        lambda rid, hwnd=None: {
                            "role_id": "111", "hwnd": 1, "title": "t",
                            "logged_in": False})
    result = host._fleet_start_one("111", 1)
    assert result["status"] == "error"
    assert "顶号" in result["msg"]
