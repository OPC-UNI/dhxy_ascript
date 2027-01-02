# -*- coding: utf-8 -*-
"""tab_group 静默切 Tab 兜底单测（不触真实游戏与鼠标）。

验证点：
- _switch_next_by_click：Tab 条点击通道的下一序号计算（TCM_GETCURSEL+1
  取模）、可见子窗口句柄变化判定、失败重试同一序号（防竞态连切）、
  无控件/读数失败时返回 None
- _switch_next 路由：键盘不可用（静默+后台）走点击通道，可用走 Ctrl+Tab
- _pass_foreground_ok：静默模式免前台检查，非静默走 _ensure_foreground
"""
import pytest

from src.core import app_utils
from src.device import tab_group

TAB_HWND = 0x777


class _FakeWin:
    def __init__(self, hwnd=0x123):
        self.hwnd = hwnd


class _CapWin(_FakeWin):
    """带 capture 的假窗口（归队 pass 内帧级战斗判定用）。"""

    def __init__(self, frame=None):
        super().__init__()
        self.frame = frame

    def capture(self, force_activate=False):
        return self.frame


def _list_tabs_script(script):
    """按调用次数脚本化的可见子窗口枚举（script[i] = 第 i+1 次调用的可见 hwnd）。

    返回 (list_tab_windows 替身, 调用计数 dict)。
    """
    state = {"calls": 0}

    def list_tabs(_win):
        i = min(state["calls"], len(script) - 1)
        state["calls"] += 1
        visible = script[i]
        return [{"hwnd": h, "visible": h == visible, "title": f"角色（ID：{h}）",
                 "id": f"id{h:x}"} for h in (0xA, 0xB, 0xC)]

    return list_tabs, state


@pytest.fixture(autouse=True)
def _no_switch_settle(monkeypatch):
    """切换等待归零：单测不睡 0.8s。"""
    monkeypatch.setattr(tab_group, "TAB_SWITCH_SETTLE", 0.0)


# 模块级组号状态（init_task/pass 直接改写全局变量，不受 monkeypatch 管理）
_GROUP_STATE_ATTRS = ("_active", "_mode", "_leader_id", "_tab_count",
                      "_logged_count", "_members", "_team_member_ids",
                      "_acted_ids", "_no_members_logged", "pass_active",
                      "_last_bars_pass_at", "_last_rejoin_pass_at",
                      "_off_leader_log_at", "_switch_fail_streak",
                      "_switch_fail_alerted", "_switch_defer_reason",
                      "_stray_off_leader")


@pytest.fixture(autouse=True)
def _reset_screen_state(monkeypatch):
    """画面归属判定的模块状态隔离（Tab 状态缓存/切换静默期/不一致限频）。"""
    for name, value in (("_last_tab_state", None),
                        ("_last_tab_state_at", 0.0),
                        ("_tab_switch_at", 0.0),
                        ("_tab_mismatch_log_at", 0.0),
                        ("_TAB_STATE_TTL", 0.0)):  # 用例内连续调用须重新采样
        monkeypatch.setattr(tab_group, name, value)


@pytest.fixture(autouse=True)
def _restore_group_state(monkeypatch):
    """用例结束后恢复组号模块状态：init_task 会置 _active/_leader_id，
    泄漏到其他测试文件会改变 on_leader_screen 等判定。"""
    for name in _GROUP_STATE_ATTRS:
        monkeypatch.setattr(tab_group, name, getattr(tab_group, name))


@pytest.fixture(autouse=True)
def _silent_mode_off():
    """每个测试结束复位静默开关（防污染其他测试）。"""
    yield
    app_utils.set_silent_mode(False)


def _mock_silent_click(monkeypatch, clicks, tab=None, count=3, cur=0,
                       names=None):
    """打桩 silent_click 的 Tab 条原语：clicks 记录点击序号。

    names 缺省 = 全部已登录（角色名，!= 游戏标题）。
    """
    from src.device import silent_click
    monkeypatch.setattr(silent_click, "tab_control_hwnd", lambda _w: tab)
    monkeypatch.setattr(silent_click, "tab_item_count", lambda _t: count)
    monkeypatch.setattr(silent_click, "tab_current_index", lambda _t: cur)
    monkeypatch.setattr(silent_click, "physical_buttons_down", lambda: False)
    names = names if names is not None else [f"角色{i}" for i in range(count)]
    monkeypatch.setattr(silent_click, "tab_items",
                        lambda _w, _c: [(n, (0, 0, 174, 23)) for n in names])

    def click(_w, index):
        clicks.append(index)
        return {"hwnd": tab, "index": index, "point": (97, 13),
                "msg_results": (0, 0)}

    monkeypatch.setattr(silent_click, "send_silent_tab_click", click)


# ---- _switch_next_by_click ----


def test_switch_next_by_click_defers_while_physical_button_down(monkeypatch):
    """物理鼠标按键按下：不注入 Tab 点击（防拖动），标记主动跳过。

    2026-11-28 用户实测：合成 DOWN 与按着的左键叠加，客户端把 Tab
    拖到物理光标位置（可拖出成独立窗口）。
    """
    clicks = []
    _mock_silent_click(monkeypatch, clicks, tab=TAB_HWND, count=3, cur=0)
    from src.device import silent_click
    monkeypatch.setattr(silent_click, "physical_buttons_down", lambda: True)
    monkeypatch.setattr(tab_group, "TAB_INPUT_IDLE_WAIT", 0.0)
    list_tabs, _ = _list_tabs_script([0xA, 0xA])
    monkeypatch.setattr(tab_group.game, "list_tab_windows", list_tabs)
    assert tab_group._switch_next_by_click(_FakeWin()) is None
    assert clicks == []  # 一次点击都不投递
    assert tab_group._switch_defer_reason == "物理鼠标按键按下中"


# ---- _next_logged_index ----


# ---- _switch_next 路由 ----


@pytest.fixture(autouse=True)
def _reset_switch_fail_streak():
    """每个用例从干净失败链开始（模块级状态，用例内会累加）。"""
    tab_group._switch_fail_streak = 0
    tab_group._switch_fail_alerted = False


def _fail_switch_env(monkeypatch, results):
    """切 Tab 失败告警测试环境：静默点击通道返回 results 序列，记录日志。"""
    logs = []
    monkeypatch.setattr(tab_group, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))
    monkeypatch.setattr(app_utils, "keyboard_ok", lambda _w: False)
    it = iter(results)
    monkeypatch.setattr(tab_group, "_switch_next_by_click", lambda _w: next(it))
    monkeypatch.setattr(tab_group.game, "list_tab_windows",
                        lambda _w: [{"id": "286958560", "visible": True,
                                     "hwnd": 0xA, "title": "队长（ID：286958560）"}])
    monkeypatch.setattr(tab_group, "_tab_count", 2)
    return logs


# ---- pass 前置门 ----


# ---- todo3 归队 pass ----


def _make_rejoin_env(monkeypatch, children, switches):
    """归队 pass 测试环境：假激活状态 + 脚本化 Tab 枚举与切换。"""
    monkeypatch.setattr(tab_group, "_active", True)
    monkeypatch.setattr(tab_group, "_leader_id", "id-leader")
    monkeypatch.setattr(tab_group, "_tab_count", 3)  # _for_each_member 循环上限
    monkeypatch.setattr(tab_group, "_try_enter_pass", lambda: True)
    monkeypatch.setattr(tab_group, "_exit_pass", lambda: None)
    monkeypatch.setattr(tab_group, "_pass_foreground_ok", lambda win: True)
    monkeypatch.setattr(tab_group, "_last_rejoin_pass_at", 0.0)
    monkeypatch.setattr(tab_group.game, "list_tab_windows",
                        lambda win: list(children))
    it = iter(switches)
    monkeypatch.setattr(tab_group, "_switch_next",
                        lambda win: next(it, None))
    returned = []
    monkeypatch.setattr(tab_group, "return_to_leader",
                        lambda win: returned.append(1))
    return returned


def test_rejoin_pass_skips_non_member_tab(monkeypatch):
    """非组员 Tab 即使角色名与暂离昵称相近，也不执行归队（2026-11-27）。

    归队 pass 与其余队员 pass 一致只操作启动检查确认在队伍中的 Tab
    （only_members）：C（碧桃浪子）不在队伍里，名字与暂离的「碧桃娘子」
    模糊比 0.75 会命中 _name_similar——修复前会被切过去开面板点归队。
    """
    children = [
        {"id": "id-leader", "title": "队长号（ID：id-leader）", "visible": True},
        {"id": "id-c", "title": "碧桃浪子（ID：id-c）", "visible": False},
        {"id": "id-m1", "title": "碧桃娘子（ID：id-m1）", "visible": False},
    ]
    _make_rejoin_env(monkeypatch, children, ["id-c", "id-m1", "id-leader"])
    monkeypatch.setattr(tab_group, "_team_member_ids", {"id-m1"})
    called = []

    def _maybe_rejoin(win, prefix="[组队]"):
        called.append(win)
        return True, "已归队（归队按钮已消失）"

    import src.device.team as team_mod
    monkeypatch.setattr(team_mod, "rejoin_from_away", _maybe_rejoin)
    from src.device import battle as battle_mod
    monkeypatch.setattr(battle_mod, "is_in_battle_frame", lambda img: False)

    done, _info, matched = tab_group.member_rejoin_pass(
        _CapWin(), ["碧桃娘子"])
    assert done == 1
    assert len(called) == 1  # 只有组员 Tab（id-m1）执行了归队
    assert matched == {"碧桃娘子"}
    # 条状区归队 pass：同样只操作确认组员 Tab，命中归队按钮才计入
    strip_calls = []
    monkeypatch.setattr(
        team_mod, "rejoin_from_strip",
        lambda w, prefix="[组队]", img=None:
        strip_calls.append(prefix)
        or (True, "已归队（条状区归队按钮已消失）"))
    it2 = iter(["id-c", "id-m1"])
    monkeypatch.setattr(tab_group, "_switch_next",
                        lambda win: next(it2, None))
    done2, info2 = tab_group.member_strip_rejoin_pass(
        _CapWin(frame=object()))
    assert done2 == 1 and "条状区归队" in info2
    assert strip_calls == ["[组号]"]
    # 队员 Tab 战斗中（帧级判定）：跳过不点
    monkeypatch.setattr(battle_mod, "is_in_battle_frame",
                        lambda img: True)
    it3 = iter(["id-m1"])
    monkeypatch.setattr(tab_group, "_switch_next",
                        lambda win: next(it3, None))
    done3, _info3 = tab_group.member_strip_rejoin_pass(
        _CapWin(frame=object()))
    assert done3 == 0 and len(strip_calls) == 1


# ---- 主进程诊断护栏：切回绑定角色 Tab ----

def _bound_tab_env(monkeypatch, bound_id="123456", logged_ids=("123456", "999999"),
                   cur_id="999999", switches=("123456",)):
    """ensure_bound_tab 测试环境（绑定账号 ID 为数字，同真实格式）。"""
    monkeypatch.setattr(tab_group.game, "bound_window_id",
                        lambda: {"id": f"（ID：{bound_id}）", "hwnd": 1,
                                 "title": f"角色（ID：{bound_id}）"})
    children = [{"id": i, "title": f"角色（ID：{i}）", "visible": i == cur_id}
                for i in logged_ids]
    monkeypatch.setattr(tab_group.game, "list_tab_windows",
                        lambda win: list(children))
    monkeypatch.setattr(tab_group, "_current_id", lambda win: cur_id)
    it = iter(switches)
    monkeypatch.setattr(tab_group, "_switch_next", lambda win: next(it, None))


# ---- 组号成员战斗动作（2026-11-07：按账号设置/启动检查/队长解析） ----


class _ScanWin(_FakeWin):
    """带 capture 的假窗口（scan_group_members 开面板后截帧）。"""

    def capture(self, force_activate=False):
        return object()  # 面板帧内容不参与（panel_member_names 已打桩）


def _scan_env(monkeypatch, children, panel_names, saved=None,
              open_ok=True, open_info="队伍面板已打开"):
    """scan_group_members 打桩：Tab 枚举 + 队伍面板昵称 + 已存动作。

    panel_names=None 模拟面板昵称读不到（宽松路径）。
    """
    monkeypatch.setattr(tab_group.game, "list_tab_windows",
                        lambda win: list(children))
    import src.device.team as team_mod
    monkeypatch.setattr(team_mod, "is_team_panel_open",
                        lambda win: (False, "队伍面板未打开"))
    monkeypatch.setattr(team_mod, "open_team_panel",
                        lambda win: (open_ok, open_info))
    monkeypatch.setattr(team_mod, "close_team_panel",
                        lambda win: (True, "队伍面板已关闭"))
    monkeypatch.setattr(team_mod, "panel_member_names",
                        lambda img: panel_names)
    monkeypatch.setattr(tab_group, "load_group_actions",
                        lambda: saved or {})


def _scan_children():
    """3 个 Tab：队长可见 + 2 个队员（其一在队伍、其一不在）。"""
    return [
        {"id": "idL", "title": "队长甲（ID：idL）", "visible": True},
        {"id": "idM1", "title": "碧桃娘子（ID：idM1）", "visible": False},
        {"id": "idM2", "title": "陌生人（ID：idM2）", "visible": False},
    ]


def test_startup_member_check_gating(monkeypatch):
    """启动成员检查：确认在队伍中的队员未设置 → 返回缺失名单（停止
    任务）；已确认者写入 _team_member_ids。"""
    def _scan_ret(members):
        return (True, "ok", {"leader": {"id": "idL", "name": "队长甲",
                                        "char": None, "beast": None},
                             "members": members})

    members = [
        {"id": "idM1", "name": "碧桃娘子", "in_team": True,
         "char": "攻击", "beast": "防御"},
        {"id": "idM2", "name": "陌生人", "in_team": True,
         "char": None, "beast": None},
        {"id": "idM3", "name": "局外人", "in_team": False,
         "char": None, "beast": None},
    ]
    monkeypatch.setattr(tab_group, "scan_group_members",
                        lambda win, pn=None: _scan_ret(members))
    missing, info = tab_group.startup_member_check(_ScanWin())
    assert [m["id"] for m in missing] == ["idM2"]
    assert "陌生人" in info
    assert tab_group._team_member_ids == {"idM1", "idM2"}
    # 全部设置 → 不拦截
    members[1] = {"id": "idM2", "name": "陌生人", "in_team": True,
                  "char": "技能1-1", "beast": "攻击"}
    monkeypatch.setattr(tab_group, "scan_group_members",
                        lambda win, pn=None: _scan_ret(members))
    missing, info = tab_group.startup_member_check(_ScanWin())
    assert missing is None and "全部设置" in info
    assert tab_group._team_member_ids == {"idM1", "idM2"}
    # 启动检查未确认在队伍的 Tab：即使有已存动作也只点自动
    # （其账号可能不在队伍，取消自动执行动作会干扰它自己的场景）
    monkeypatch.setattr(tab_group, "_team_member_ids", set())
    monkeypatch.setattr(tab_group, "_acted_ids", set())
    calls = []
    monkeypatch.setattr(tab_group, "_act_one",
                        lambda w, t, a, w2: calls.append("act") or True)
    monkeypatch.setattr(tab_group, "_auto_one",
                        lambda w, t, w2: calls.append("auto"))
    monkeypatch.setattr(tab_group, "load_group_actions",
                        lambda: {"idM1": {"char": "攻击", "beast": "防御"}})
    tab_group._member_one(_FakeWin(), "idM1", 1.0, act_configured=True)
    assert calls == ["auto"]


# ---- 只操作确认组员（2026-11-07 基本原则：比对后才是组号） ----


# ---- 队长屏归属判定（2026-11-13 手动切队员 Tab 误判任务消失修复） ----

class _TitleWin:
    def __init__(self, title):
        self.title = title


def _group_active(monkeypatch, leader="286958560", mode="修罗", pass_on=False):
    """激活组号模式（active() 需 _mode 与当前任务模式一致）。"""
    monkeypatch.setattr(tab_group, "_active", True)
    monkeypatch.setattr(tab_group, "_mode", mode)
    monkeypatch.setattr(tab_group, "_leader_id", leader)
    monkeypatch.setattr(tab_group, "pass_active", pass_on)
    monkeypatch.setattr(app_utils, "_current_task_mode", mode)


def test_on_leader_screen_uses_visible_tab_over_title(monkeypatch):
    """标题与可见 Tab 不一致时按可见子窗口判定（2026-11-16 实机修正）。

    手动切 Tab 时窗口标题与画面不同步：用户切回队长后若标题仍是队员、
    画面已是队长——旧实现只看标题会误暂停；反之标题已变队长、画面还是
    队员时会误处理另一 Tab 的画面（无对话框的队长屏记「检测到对话框」，
    2026-11-16 11:21 实机日志）。可见子窗口是切 Tab 成败判定的同一
    直接信号（return_to_leader/ensure_leader_tab 同源）。
    """
    _group_active(monkeypatch)
    monkeypatch.setattr(tab_group, "_current_id", lambda win: "286958560")
    assert tab_group.on_leader_screen(
        _TitleWin("服务器 - 队员（ID：214369642）")) is True
    # 可见 Tab 是队员 → 非队长屏（标题仍写队长也一样）
    monkeypatch.setattr(tab_group, "_current_id", lambda win: "214369642")
    monkeypatch.setattr(tab_group, "_last_tab_state", None)
    monkeypatch.setattr(tab_group, "_tab_switch_at", 0.0)
    assert tab_group.on_leader_screen(
        _TitleWin("服务器 - 队长（ID：286958560）")) is False


def test_switch_fallback_and_stray_recovery(monkeypatch):
    """键盘 Ctrl+Tab 静默失效 → 改走 Tab 条点击通道兜底；切回队长失败
    置残留标记，pass 外的等待点据此自愈切回（2026-12-31 修罗实机：
    血蓝 pass 切回失败后无任何重试，整场停在队员 Tab，任务线程又在
    队员屏继续手动寻路 → 队伍检查判非队长 → 永久保持模式）。"""
    logs = []
    monkeypatch.setattr(tab_group, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))
    state = {"cur": "idB", "key_hot": 0, "click": 0, "click_ok": False}
    monkeypatch.setattr(app_utils, "keyboard_ok", lambda _w: True)
    monkeypatch.setattr(tab_group, "_ensure_foreground", lambda _w: True)

    class _KB:
        @staticmethod
        def key_hot(*a, **k):
            state["key_hot"] += 1

    monkeypatch.setattr(tab_group, "Keyboard", _KB)
    monkeypatch.setattr(
        tab_group, "_current",
        lambda _w: (0xA if state["cur"] == "idA" else 0xB, state["cur"]))
    monkeypatch.setattr(tab_group, "_current_id", lambda _w: state["cur"])

    def _click(_w):
        state["click"] += 1
        if state["click_ok"]:
            state["cur"] = "idA"
            return "idA"
        return None

    monkeypatch.setattr(tab_group, "_switch_next_by_click", _click)
    monkeypatch.setattr(tab_group, "_leader_id", "idA")
    monkeypatch.setattr(tab_group, "_active", True)
    monkeypatch.setattr(tab_group, "pass_active", False)
    from src.device import silent_click
    monkeypatch.setattr(silent_click, "physical_buttons_down", lambda: False)

    # 用户手动切到队员 Tab（非 pass 残留）：ensure 只返回 False 等待，不抢
    # 切回队长（2027-01-02 用户实机：手动切到队员 1~5s 就被拉回队长）
    monkeypatch.setattr(tab_group, "_stray_off_leader", False)
    assert tab_group.ensure_leader_tab(_FakeWin()) is False
    assert state["cur"] == "idB"
    assert state["key_hot"] == 0 and state["click"] == 0

    # 键盘通道两次未生效 → 改走点击通道（首次点击也失败）
    tab_group.return_to_leader(_FakeWin())
    assert state["key_hot"] == 2 and state["click"] == 1
    assert any("Ctrl+Tab 未生效" in m for _lv, m in logs)
    assert any("切回队长 Tab 失败" in m for _lv, m in logs)
    assert tab_group.stray_off_leader() is True

    # pass 进行中：护栏不切 Tab（屏幕本来就是队员 Tab），不算残留
    monkeypatch.setattr(tab_group, "pass_active", True)
    assert tab_group.ensure_leader_tab(_FakeWin()) is False
    assert state["key_hot"] == 2 and state["click"] == 1
    assert tab_group.stray_off_leader() is False
    monkeypatch.setattr(tab_group, "pass_active", False)

    # pass 结束后的等待点自愈：点击通道生效切回队长，残留清除
    state["click_ok"] = True
    assert tab_group.ensure_leader_tab(_FakeWin()) is True
    assert state["cur"] == "idA"
    assert tab_group.stray_off_leader() is False


