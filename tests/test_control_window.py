"""任务模式多选保存/读取的「仅战斗」互斥逻辑测试。

验证点：
- 混合列表（仅战斗 + 其它任务）→ 剔除仅战斗、保留普通任务
  （页面禁用互斥下正常不出现，兜底旧数据/方案导入）
- 仅战斗单独选中 → 保留
- 非法模式过滤不受影响
"""
import inspect
import re

from src.app import control_window, message_api
from src.core import settings
from src.core.settings import (BATTLE_ONLY_MODE, TASK_MODES, _sanitize_modes,
                                _COUNT_KEYS, TASK_COUNT_DEFAULTS)


def test_all_exposed_methods_exist():
    """self.expose(self.X) 的每个 X 必须是类方法。

    __init__ 在窗口构造时立即执行 expose，缺失即启动崩溃（2026-11-12
    自动修理开关只加了模块级函数、漏类包装方法，启动 AttributeError）。
    """
    src = inspect.getsource(control_window.ControlWindow.__init__)
    names = set(re.findall(r"self\.expose\(self\.(\w+)\)", src))
    assert names  # 解析自检：正则失效时不得静默通过
    missing = sorted(n for n in names
                     if not hasattr(control_window.ControlWindow, n))
    assert missing == []


def test_settings_spec_covers_all_task_modes():
    """方案快照按 _COUNT_KEYS 展开时不得缺键——「仅战斗」加入
    TASK_MODES 后 TASK_COUNT_DEFAULTS 漏键导致切换方案 KeyError
    （2026-11-04 面板报错）的回归测试。

    默认次数用独立字面量锁定：若直接与实现同源的 TASK_COUNT_DEFAULTS
    比较，测试恒真，抓不到表漏键/串键。
    """
    from src.core import schemes
    expected = {
        "五环": 2, "客栈": 20, "修罗": 90, "抓鬼": 90, "鬼王": 90, "阿三历练": 90,
        "天庭降妖": 90,
        "五倍": 100,
        "种族比武": 10, "玄枢轶闻": 5, "名望": 5,
        "300环": 1,
        "仅战斗": 0,
    }
    assert set(TASK_COUNT_DEFAULTS) == set(TASK_MODES)
    spec = schemes._settings_spec()
    for mode in TASK_MODES:
        key = _COUNT_KEYS[mode]
        assert key in spec
        assert spec[key] == expected[mode]
    # 「仅战斗」互斥兜底：混合列表剔除仅战斗，单独选中保留
    assert _sanitize_modes(["仅战斗", "修罗"]) == ["修罗"]
    assert _sanitize_modes(["仅战斗"]) == [BATTLE_ONLY_MODE]


def _patch_kv_empty(monkeypatch):
    """模拟 KeyValue 未写入状态：get 一律返回默认值（测试不得依赖
    真实 config.json——用户在面板改过开关后断言「首次默认」会误报）。"""
    from ascript.windows.system.key_value import KeyValue
    monkeypatch.setattr(KeyValue, "get", lambda key, default=None: default)


# ---- 组号成员战斗动作持久化（2026-11-07） ----


def _patch_kv_store(monkeypatch, data=None):
    """KeyValue 内存存储打桩：get 读 store、kv_save_merged 写 store
    （save_group_actions 的合并写路径）。"""
    from ascript.windows.system.key_value import KeyValue
    from src.app import control_window
    store = dict(data or {})
    monkeypatch.setattr(KeyValue, "get",
                        lambda key, default=None: store.get(key, default))
    monkeypatch.setattr(control_window.app_utils, "kv_save_merged",
                        lambda key, value: store.__setitem__(key, value))
    return store


def _patch_role_store(monkeypatch, data=None):
    """角色 state.json 存储打桩：组号动作/快照按角色隔离（2026-11-11）。"""
    from src.app import control_window
    from src.core import user_data
    store = dict(data or {})
    monkeypatch.setattr(control_window.app_utils, "role_state_get",
                        lambda key, default=None: store.get(key, default))
    monkeypatch.setattr(control_window.app_utils, "role_state_set",
                        lambda key, value: store.__setitem__(key, value) or True)
    monkeypatch.setattr(user_data, "is_migrated", lambda: True)
    return store


def test_save_group_actions_merges_without_pruning(monkeypatch):
    """保存合并写入：已有账号条目保留（队员换队长/队伍变动后旧设置
    不丢，2026-11-07 需求——CDE 第一天设置、第二天直接读出）。"""
    from src.app import control_window
    store = _patch_role_store(monkeypatch, {
        "group_member_actions": {
            "oldA": {"char": "防御", "beast": "无"}}})
    r = control_window.save_group_actions({
        "idB": {"char": "攻击", "beast": "防御"}})
    assert r == {"status": "success"}
    saved = store["group_member_actions"]
    assert saved["oldA"] == {"char": "防御", "beast": "无"}
    assert saved["idB"] == {"char": "攻击", "beast": "防御"}
    # 同账号再存覆盖旧值
    r = control_window.save_group_actions({
        "idB": {"char": "技能2-3", "beast": "攻击"}})
    assert r == {"status": "success"}
    assert store["group_member_actions"]["idB"] == {"char": "技能2-3",
                                                    "beast": "攻击"}


# ---- 队伍检查快照：组号页打开自动展示（2026-11-11 用户需求） ----


# ---- 调试相关全局设置不进配置方案（2026-11-10 用户要求） ----


# ---- 任务启动 Tab 对齐绑定（2026-11-13 组号 pass 切 Tab 角色漂移修复） ----

class _TitleWin:
    def __init__(self, title):
        self.title = title


def _patch_binding_env(monkeypatch, title, bound):
    from src.core import app_utils as au
    from src.device import game
    from src.core import user_data
    saved, refreshed = [], []
    monkeypatch.setattr(game, "find_main_window", lambda: _TitleWin(title))
    monkeypatch.setattr(game, "bound_window_id", lambda: bound)
    monkeypatch.setattr(game, "save_bound_window", lambda win: saved.append(win))
    monkeypatch.setattr(user_data, "current_role_id",
                        lambda refresh=False: refreshed.append(refresh))
    monkeypatch.setattr(au, "log", lambda *args, **kwargs: None)
    return saved, refreshed


# ---- 运行期换号：绑定窗口关闭后跟随实际窗口（2026-11-13） ----

class _LogStub:
    def __init__(self):
        self.lines = []

    def add_logs(self, lines):
        self.lines.extend(lines)


# ---- 消息服务控制指令 host（/schemes /switch /start /stop 转调） ----

class _FakeWebview:
    def __init__(self):
        self.scripts = []

    def evaluate_js(self, script):
        self.scripts.append(script)


class _FakeTaskManager:
    def is_running(self, role=None):
        return False


class _FakeControlWindow:
    def __init__(self):
        self.calls = []
        self.webview_instance = None
        self._tm = _FakeTaskManager()
        self.switch_result = {"status": "success", "active": "方案A"}

    def is_running(self, role=None):
        return False

    def is_fleet_starting(self):
        return False

    def get_fleet_state(self):
        self.calls.append("get_fleet_state")
        return {"rows": []}

    def get_schemes(self):
        self.calls.append("get_schemes")
        return {"active": "默认", "names": ["默认"]}

    def switch_scheme(self, name):
        self.calls.append(("switch_scheme", name))
        return dict(self.switch_result)

    def start_task(self):
        self.calls.append("start_task")
        return {"status": "success", "running": True}

    def stop_window(self, role_id, hwnd=None):
        self.calls.append(("stop_window", role_id))
        return {"status": "success", "running": False}

    def start_all(self):
        self.calls.append("start_all")
        return {"status": "success", "running": True, "starting": 1}

    def stop_all(self):
        self.calls.append("stop_all")
        return {"status": "success", "running": False}

    def select_window(self, role_id, hwnd=None):
        self.calls.append(("select_window", role_id, hwnd))
        return {"status": "success", "selected": role_id,
                "selected_hwnd": hwnd or 0}

    def _message_disband(self):
        self.calls.append("message_disband")
        return {"ok": True, "message": "已解散队伍"}

    def _message_shout(self, text=""):
        self.calls.append(("message_shout", text))
        return {"ok": True, "message": "已喊话"}


# ---- 消息侧解散队伍 / 喊话（桩，不碰真实窗口） ----

class _FakeTm:
    def __init__(self, running=False):
        self._running = running

    def is_running(self, role=None):
        return self._running


class _MessageCwStub:
    """只带 _message_shout/_message_disband 所需属性的桩。"""

    def __init__(self, running=False):
        import threading
        self._game_op_lock = threading.Lock()
        self._tm = _FakeTm(running)
        self.events = []

    def _message_log(self, msg, level="INFO"):
        self.events.append((msg, level))


def _edge_coord_env(monkeypatch, point):
    """装配边缘目标查找的坐标反查场景（模板命中，跳过 OCR）。"""
    import types

    from src.app import diagnostics
    from src.device import battle
    from src.device import map as game_map
    from src.device import map_nav

    class _Host(diagnostics.DiagnosticsMixin):
        def __init__(self):
            self._verifying = True
            self.webview_instance = None
            self.logs = []

        def add_logs(self, lines):
            self.logs.extend(lines)

    host = _Host()
    monkeypatch.setattr(diagnostics.app_utils, "log", lambda *a, **k: None)
    monkeypatch.setattr(game_map, "bgr_frame", lambda img: img)
    monkeypatch.setattr(battle, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(game_map, "match_frame_all",
                        lambda *a, **k: [(0.95, 300, 260)])
    monkeypatch.setattr(game_map, "best_match_np",
                        lambda *a, **k: (0.95, (300, 260)))
    seen = {}

    def _coord(win, name, x, y, emit=None):
        seen["args"] = (name, x, y)
        if point is not None and emit:
            emit("坐标反查：角色 (38,50) 屏幕锚点 ≈(712,411) → "
                 "目标 (40,48) 屏幕点 ≈(754,427)")
        return point

    monkeypatch.setattr(map_nav, "special_coord_screen_point", _coord)
    win = types.SimpleNamespace(
        capture=lambda force_activate=False: "frame")
    return host, win, seen


def _demon_host(diagnostics):
    import types

    class _Host(diagnostics.DiagnosticsMixin):
        def __init__(self):
            self._tm = types.SimpleNamespace(is_running=lambda role=None: False)
            self._verifying = True
            self._map_nav_running = True
            self.webview_instance = None
            self.logs = []
            self.notified = []

        def add_logs(self, lines):
            self.logs.extend(lines)

        def _notify_demon_nav_result(self, kind, ok, info):
            self.notified.append((kind, ok, info))

    return _Host()


def _mock_demon_thread(monkeypatch, rec, nav_results=None):
    """打桩：任务栏读取/关闭 + 导航；返回导航调用记录。"""
    from src.app import diagnostics
    from src.device import map_nav, task_panel

    monkeypatch.setattr(task_panel, "read_first_group_task",
                        lambda win: ({"recognition": rec}, "ok"))
    monkeypatch.setattr(task_panel, "close_task_panel",
                        lambda win: (True, "已关闭"))
    monkeypatch.setattr(map_nav, "all_navigate_maps",
                        lambda: [rec.get("map")] if rec.get("map") else [])
    calls = []
    results = list(nav_results or [])

    def fake_nav(win, name, x, y, log_fn=None, verbose=True):
        calls.append((name, x, y))
        return results.pop(0) if results else (True, "arrived")

    monkeypatch.setattr(map_nav, "navigate_to_map_coordinate", fake_nav)
    monkeypatch.setattr(diagnostics.app_utils, "log",
                        lambda *a, **k: None)
    host = _demon_host(diagnostics)
    return host, calls


def _kill_rec():
    return {"kind": "kill", "task": "三藏逢魔", "map": "万寿山",
            "coords": [(37, 11)], "coord_a": (37, 11), "coord_b": None,
            "target": "天眼魔尊"}


# ---- 任务栏查询修罗任务（只识别不寻路，用户 2026-11-26） ----


def test_exit_game_continues_when_team_handling_fails(monkeypatch):
    """队伍处理失败（未组队时组队菜单打不开）不得阻止退出游戏。

    2026-11-22 用户实测：无队伍时 /exitgame confirm 停在
    「队伍处理失败：组队菜单未打开」，客户端没有退出；队伍处理应是
    尽力而为，失败记录并继续关闭客户端。
    """
    import threading

    from src.device import exit_game as exit_game_mod

    class _TM:
        def is_running(self, role=None):
            return False

    class _Host(message_api.MessageApiMixin):
        def __init__(self):
            self._game_op_lock = threading.RLock()
            self._tm = _TM()
            self.logs = []

        def _message_log(self, text, level="INFO"):
            self.logs.append((level, text))

    monkeypatch.setattr(message_api, "_selected_role", lambda: "111")
    monkeypatch.setattr(message_api.game, "find_main_window", lambda: object())
    monkeypatch.setattr(exit_game_mod, "leave_teams_for_exit",
                        lambda win, progress=None: (False, "组队菜单未打开"))
    monkeypatch.setattr(exit_game_mod, "exit_client",
                        lambda win, progress=None: (True, "游戏客户端已关闭"))
    result = _Host()._message_exit_game()
    assert result["ok"] is True
    assert "游戏客户端已关闭" in result["message"]
    assert "队伍处理跳过：组队菜单未打开" in result["message"]


