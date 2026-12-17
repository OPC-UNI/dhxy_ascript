"""zhongzu.py：种族比武任务（参考修罗）。

验证点：
- 任务对话五选一绿色选项匹配（进入战斗/开始战斗/开始采集/开始开采/
  开始训练），非绿字/追踪面板区域行不参与
- 领取 NPC 模板组：缺失模板跳过、同屏多个候选取最右侧
- 领取 NPC 点击门控：人物坐标不在领取点附近时不点击（NPC 可见不算到位）
- 到达领取点先 Alt+4 清屏再识别 NPC 模板（每次领取只按一次）
- 领取对话框选项匹配：完整文案 → 尾部 → 短兜底
- 领取三件套未标定时 run_loop 安全结束（不空转、不乱点）
- 新增种族比武设置键默认值与方案快照一致
"""
import numpy as np

from src.app import control_window
from src.core import role_settings, schemes, settings
from src.device import task_tracker
from src.tasks import zhongzu
from src.workflows import team_flow

IMG = np.zeros((200, 200, 3), dtype=np.uint8)


def _patch_green(monkeypatch, green=True):
    monkeypatch.setattr(task_tracker, "is_green_text",
                        lambda img, rect: green)
    monkeypatch.setattr(zhongzu, "green_option_center",
                        lambda img, rect, nlen, tlen:
                        (rect[0] + 10, rect[1] + 10))


def _dialog_items(text, x=500):
    return [(text, [x, 100, x + 180, 130], 0.9)]


def test_find_claim_npc_picks_rightmost(monkeypatch):
    """领取 NPC 模板组：同屏两个候选时取最右侧（用户 2026-11-12 规则）。"""
    monkeypatch.setattr(zhongzu, "_claim_npc_icons",
                        lambda: ("a.png", "b.png"))
    hits = {"a.png": [(0.95, 400, 300), (0.91, 700, 305)],
            "b.png": [(0.88, 702, 302)]}
    calls = []

    def _fake_all(frame, icon, threshold=0.8):
        calls.append((icon, threshold))
        return hits[icon]

    monkeypatch.setattr(zhongzu.game_map, "match_frame_all", _fake_all)
    assert zhongzu._find_claim_npc_np(IMG) == (702, 302)
    # 模板组逐个匹配，统一走 CLAIM_NPC_THRESHOLD
    assert [c[0] for c in calls] == ["a.png", "b.png"]
    assert all(c[1] == zhongzu.CLAIM_NPC_THRESHOLD for c in calls)


def test_decide_claim_npc_click_rules():
    """点击点必须在精灵模板上：名称只用于分选；不对齐时的取舍规则。"""
    # 两候选（同模型侍卫 + 昊天）：名称 x 对齐昊天候选 → 点昊天
    cands = [(0.92, 700, 320), (0.88, 812, 417)]
    pt, _why = zhongzu._decide_claim_npc_click(cands, (830, 476, True))
    assert pt == (812, 417)
    # 只有侍卫候选、短名指向别处 → 按短名行正上方（88px）点击
    pt, _why = zhongzu._decide_claim_npc_click([(0.92, 700, 320)],
                                               (830, 476, True))
    assert pt == (830, 388)
    # 只有长名行且不对齐 → 不点（长名会粘行漂移）
    pt, _why = zhongzu._decide_claim_npc_click([(0.92, 700, 320)],
                                               (600, 450, False))
    assert pt is None
    # 无候选：无可靠名称不点；有短名按短名上方
    assert zhongzu._decide_claim_npc_click([], None)[0] is None
    assert zhongzu._decide_claim_npc_click(
        [], (830, 476, True))[0] == (830, 388)
    # 无名称：取最右侧候选（原规则）
    assert zhongzu._decide_claim_npc_click(cands, None)[0] == (812, 417)


def _name_entry_win():
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)

    class _Win:
        def capture(self, force_activate=False):
            return frame

    return _Win()


def _patch_name_entry_env(monkeypatch, cands, name_info):
    here = (zhongzu.CHANGAN, *zhongzu.CLAIM_SPOT)
    monkeypatch.setattr(zhongzu, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(zhongzu, "_claim_npc_candidates",
                        lambda frame: list(cands))
    monkeypatch.setattr(zhongzu.game_map, "read_map_position",
                        lambda win, img=None: here)
    monkeypatch.setattr(zhongzu, "_find_claim_npc_name",
                        lambda img: name_info)
    monkeypatch.setattr(zhongzu, "log", lambda *a, **k: None)
    return here


def test_wait_claim_entry_gates_click_by_coordinate(monkeypatch):
    """坐标不在领取点附近时不得点击（用户 2026-11-12 坐标门控）。"""
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    logs = []
    far_x = zhongzu.CLAIM_SPOT[0] + zhongzu.CLAIM_NEAR_TOLERANCE + 5

    class _Win:
        def capture(self, force_activate=False):
            return frame

    monkeypatch.setattr(zhongzu, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(zhongzu, "_claim_npc_candidates",
                        lambda frame: [(0.98, 818, 358)])
    monkeypatch.setattr(zhongzu, "_find_claim_npc_name", lambda img: None)
    monkeypatch.setattr(zhongzu.game_map, "read_map_position",
                        lambda win, img=None: (zhongzu.CHANGAN, far_x,
                                               zhongzu.CLAIM_SPOT[1]))
    monkeypatch.setattr(zhongzu, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    monkeypatch.setattr(zhongzu.time, "sleep", lambda s: None)

    assert zhongzu._wait_claim_entry(_Win(), 0.05) == (None, None)
    assert any("坐标不在领取点附近" in msg for msg, _ in logs)


def _patch_role_defaults(monkeypatch):
    """load_* 首次默认：role_settings.get 一律返回默认值。"""
    monkeypatch.setattr(role_settings, "get",
                        lambda key, default=None, role=None: default)


# ---- 缺人自动喊话（2026-11-12 新增：开关 + 可设置内容） ----

class _Clock:
    """可控时钟：sleep 推进虚拟时间，time 返回虚拟时间。"""

    def __init__(self, t=1_000_000.0):
        self.t = t

    def time(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


def _run_monitor_once(monkeypatch, shout_text, last_at):
    """跑一轮监控：首次缺人等待、第二次人满返回；返回喊话次数。"""
    calls = {"checks": 0, "shouts": 0}

    class _Win:
        def capture(self, force_activate=False):
            return IMG

    def fake_check(win, create_if_missing=False):
        calls["checks"] += 1
        if calls["checks"] == 1:
            return "waiting", "队伍人数不足（3/5），等待申请人"
        return "ready", "队伍已满"

    monkeypatch.setattr(zhongzu._team_flow, "check_team_with_retry", fake_check)
    monkeypatch.setattr(zhongzu.team, "has_pending_apply", lambda img: False)
    monkeypatch.setattr(
        zhongzu._team_flow, "shout_recruit",
        lambda win: calls.__setitem__("shouts", calls["shouts"] + 1))
    monkeypatch.setattr(team_flow, "time", _Clock())
    monkeypatch.setattr(zhongzu, "_shout_text", shout_text)
    monkeypatch.setattr(zhongzu._team_flow, "_shout_last_at", last_at)
    zhongzu._monitor_team_and_fill(_Win())
    return calls


def test_monitor_shout_when_short_and_no_applicant(monkeypatch):
    """缺人等待且无申请人可补时喊话招募。"""
    calls = _run_monitor_once(monkeypatch, "种族比武来人", 0.0)
    assert calls["checks"] == 2
    assert calls["shouts"] == 1


# ---- claim_flow 批次 2 包装接线与到达判据（2026-11-18）----


# ---- 自动巫医（洛阳城，2026-12-17：参考修罗开关 + 共享 wuyi_flow） ----

def test_auto_wuyi_uses_luoyang_flow_and_member_pass(monkeypatch):
    """自动巫医接线：调用共享洛阳城巫医流程；组号队长成功后跑队员 pass；
    战斗中安全门（不寻路、不点击）。"""
    from src.workflows import wuyi_flow
    orig_heal = wuyi_flow.heal
    calls = []
    monkeypatch.setattr(
        wuyi_flow, "heal",
        lambda win, prefix="[巫医]": (
            calls.append(prefix) or (True, "巫医医治完成")))
    monkeypatch.setattr(zhongzu.tab_group, "active", lambda: False)
    passes = []
    monkeypatch.setattr(zhongzu.tab_group, "member_wuyi_pass",
                        lambda win: passes.append(win))
    assert zhongzu._auto_wuyi("W") == (True, "巫医医治完成")
    assert calls == ["[种族比武]"] and passes == []
    # 组号模式：队长医治成功后逐个队员 Tab 点各自巫医对话框
    monkeypatch.setattr(zhongzu.tab_group, "active", lambda: True)
    assert zhongzu._auto_wuyi("W")[0] is True
    assert passes == ["W"]
    # 医治失败不切队员 Tab
    passes.clear()
    monkeypatch.setattr(wuyi_flow, "heal",
                        lambda win, prefix="[巫医]": (False, "战斗中，跳过巫医"))
    assert zhongzu._auto_wuyi("W") == (False, "战斗中，跳过巫医")
    assert passes == []
    # 战斗中跳过巫医（共享 wuyi_flow 安全门）：不寻路、不点击
    nav_calls = []
    monkeypatch.setattr(wuyi_flow, "heal", orig_heal)
    monkeypatch.setattr(wuyi_flow, "is_in_battle", lambda w: True)
    monkeypatch.setattr(wuyi_flow, "log", lambda *a, **k: None)
    monkeypatch.setattr(
        wuyi_flow.map_nav, "start_navigation",
        lambda *a, **k: nav_calls.append(a) or (True, "ok", (1, 1)))
    ok, info = zhongzu._auto_wuyi("W")
    assert ok is False and "战斗中" in info
    assert nav_calls == []


