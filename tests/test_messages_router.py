"""消息路由：解析/白名单/限频/查询与控制指令。"""
from src.app.messages.channel_base import InboundCommand, SendResult
from src.app.messages.router import MessageRouter, parse_command


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeHost:
    def __init__(self):
        self.running = True
        self.status = {"task": "五环", "progress": "1/2", "phase": "领取任务",
                       "battle": "第 1 场", "team": "队长 · 5 人",
                       "bars": "血 90% 蓝 80%"}
        self.progress = {"percent": 50, "done": 5, "total": 10,
                         "per_task": {"五环": {"done": 1, "count": 2},
                                      "修罗": {"done": 4, "count": 0}}}
        self.capture_result = {"ok": True, "image": b"png", "w": 100,
                               "h": 50, "black": False}
        self.log_result = {"ok": True, "lines": ["a", "b"],
                           "path": "logs/x.log"}
        self.log_n = None
        self.capture_calls = 0
        self.identity_text = "角色A"
        self.game_present = True
        self.exit_result = {"ok": True, "message": "游戏客户端已关闭"}
        self.exit_calls = []
        self.scheme_list = {"active": "默认", "names": ["默认", "方案A"]}
        self.switch_result = {"status": "success", "active": "方案A"}
        self.switch_calls = []
        self.start_result = {"status": "success", "running": True}
        self.stop_result = {"status": "success", "running": False}
        self.start_calls = 0
        self.stop_calls = 0
        # 多窗口 all：逐窗口行数据 + 全部启停
        self.any_running = True
        self.fleet_starting = False
        self.fleet_rows = [
            {"role_id": "111", "label": "角色A", "live": True, "enabled": True,
             "running": True, "can_start": False, "selected": True,
             "seq": 0, "hwnd": 111,
             "status": {"task": "修罗", "phase": "战斗中 · 第 3 场"},
             "progress": {"percent": 51, "done": 51, "total": 100}},
            {"role_id": "222", "label": "角色B", "live": True, "enabled": True,
             "running": False, "can_start": True, "selected": False,
             "seq": 1, "hwnd": 222, "status": None,
             "progress": {"percent": 83, "done": 10, "total": 12}},
        ]
        self.start_all_result = {"status": "success", "running": True,
                                 "starting": 1}
        self.stop_all_result = {"status": "success", "running": False}
        self.start_all_calls = 0
        self.stop_all_calls = 0
        self.select_calls = []
        self.disband_result = {"ok": True, "message": "已解散队伍"}
        self.shout_result = {"ok": True, "message": "已喊话：百次五倍来人，效率队"}
        self.disband_calls = 0
        self.shout_calls = []

    def is_running(self):
        return self.running

    def runtime_status(self):
        return self.status

    def task_progress(self):
        return self.progress

    def identity(self):
        return self.identity_text

    def capture(self):
        self.capture_calls += 1
        return self.capture_result

    def log_tail(self, n):
        self.log_n = n
        return self.log_result

    def game_window_present(self):
        return self.game_present

    def exit_game(self, progress=None):
        self.exit_calls.append(progress)
        if progress is not None:
            progress("正在停止任务…")
        return dict(self.exit_result)

    def list_schemes(self):
        return dict(self.scheme_list)

    def switch_scheme(self, name):
        self.switch_calls.append(name)
        return dict(self.switch_result)

    def start_task(self):
        self.start_calls += 1
        self.running = bool(self.start_result.get("running"))
        return dict(self.start_result)

    def stop_task(self):
        self.stop_calls += 1
        self.running = bool(self.stop_result.get("running"))
        return dict(self.stop_result)

    def start_all(self):
        self.start_all_calls += 1
        return dict(self.start_all_result)

    def stop_all(self):
        self.stop_all_calls += 1
        return dict(self.stop_all_result)

    def is_any_running(self):
        return self.any_running

    def is_fleet_starting(self):
        return self.fleet_starting

    def fleet_state(self):
        return {"rows": [dict(r) for r in self.fleet_rows]}

    def select_window(self, role_id, hwnd=None):
        self.select_calls.append((role_id, hwnd))
        return {"status": "success", "selected": role_id,
                "selected_hwnd": hwnd or 0}

    def disband_team(self):
        self.disband_calls += 1
        return dict(self.disband_result)

    def shout(self, text=""):
        self.shout_calls.append(text)
        return dict(self.shout_result)


class FakeAdapter:
    def __init__(self):
        self.texts = []
        self.photos = []
        self.fail = False

    def send_text(self, chat_id, text):
        if self.fail:
            return SendResult(False, "send failed")
        self.texts.append((chat_id, text))
        return SendResult(True)

    def send_photo(self, chat_id, image, caption="", filename=""):
        if self.fail:
            return SendResult(False, "photo failed")
        self.photos.append((chat_id, image, caption))
        return SendResult(True)


def _incoming(text, chat_id="42"):
    return InboundCommand(channel="telegram", chat_id=chat_id, text=text)


def _router(host=None, clock=None):
    records = []
    router = MessageRouter(host or FakeHost(),
                           clock=clock or Clock(),
                           record=records.append)
    return router, records


def test_exit_game_requires_confirmation():
    host = FakeHost()
    router, _ = _router(host)
    adapter = FakeAdapter()
    router.dispatch(adapter, _incoming("/exitgame"), ["42"])
    assert "confirm" in adapter.texts[-1][1]
    assert host.exit_calls == []
    router.dispatch(adapter, _incoming("/exitgame confirm"), ["42"])
    assert len(host.exit_calls) == 1
    assert "正在停止任务" in adapter.texts[-2][1]
    assert "游戏客户端已关闭" in adapter.texts[-1][1]
    assert adapter.texts[-1][1].startswith("角色：角色A\n✔")


def test_whitelist_rejected_silently():
    router, records = _router()
    adapter = FakeAdapter()
    router.dispatch(adapter, _incoming("/status", chat_id="999"), ["42"])
    assert adapter.texts == []
    assert records[-1]["rejected"] is True
    assert records[-1]["error"] == "chat_id 未授权"


def test_rate_limit_and_notice():
    clock = Clock()
    router, records = _router(clock=clock)
    adapter = FakeAdapter()
    for _ in range(5):
        router.dispatch(adapter, _incoming("/status"), ["42"])
    assert len(adapter.texts) == 5
    router.dispatch(adapter, _incoming("/status"), ["42"])
    assert records[-1]["error"] == "限频"
    assert "操作太频繁" in adapter.texts[-1][1]
    router.dispatch(adapter, _incoming("/status"), ["42"])
    assert records[-1]["error"] == "限频"
    clock.advance(4.0)
    router.dispatch(adapter, _incoming("/status"), ["42"])
    assert records[-1]["error"] == ""


def test_window_list_hides_closed_and_switch_rejects_unknown():
    """窗口关闭即从清单移除：列表只显示活窗口，切换按未知窗口处理。"""
    host = FakeHost()
    host.fleet_rows[1]["live"] = False
    router, _ = _router(host)
    adapter = FakeAdapter()
    router.dispatch(adapter, _incoming("/window"), ["42"])
    text = adapter.texts[-1][1]
    assert text.startswith("多窗口（1 个 / 1 个运行中）")
    assert "角色B" not in text
    assert "窗口已关闭" not in text
    router.dispatch(adapter, _incoming("/window 2"), ["42"])
    assert "未找到该窗口" in adapter.texts[-1][1]
    assert host.select_calls == []
    router.dispatch(adapter, _incoming("/window 不存在"), ["42"])
    assert "未找到该窗口" in adapter.texts[-1][1]


