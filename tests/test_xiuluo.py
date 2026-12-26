"""xiuluo.py：巫医 NPC 识别窗口的遮挡对话框处理（2026-10-31 优化）。

验证点：
- NPC 模板可见时不 OCR 不点击，直接返回命中
- 模板被「阻止它为非作歹」对话框遮挡时点击屏幕中间取消（仅一次），
  取消后窗口顺延、模板恢复可见即返回
- 对话框持续存在也只点一次（防重复点击误点世界走位），超时取消
- 无对话框遮挡的普通漏检：只等待超时，不点击
"""
import numpy as np
import pytest
from PIL import Image

from src.tasks import xiuluo
from src.workflows import claim_flow

CENTER = xiuluo.SCREEN_CENTER_POS  # (689, 415)


@pytest.fixture(autouse=True)
def _reset_claim_walk_state(monkeypatch):
    """小地图走位/任务筛选状态跨用例隔离。"""
    monkeypatch.setattr(xiuluo, "_claim_arrived_by_walk", False)
    monkeypatch.setattr(xiuluo, "_claim_task_filter_on", None)
    monkeypatch.setattr(xiuluo, "_claim_map_kept_open", False)
    monkeypatch.setattr(xiuluo, "_claim_arrive_dialog_frame", None)
    monkeypatch.setattr(claim_flow, "_OPEN_CLAIM_FROM_MAP", None)


class _FakeClock:
    """可控时钟：sleep 推进虚拟时间，time 返回虚拟时间。"""

    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


class _FakeWin:
    def capture(self, force_activate=False):
        return Image.new("RGB", (60, 60))


@pytest.fixture
def world(monkeypatch):
    """装配 _find_wuyi_npc 的全部外部依赖，返回观测钩子。"""
    clock = _FakeClock()
    clicks = []
    logs = []
    monkeypatch.setattr(xiuluo, "time", clock)
    monkeypatch.setattr(xiuluo, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(xiuluo, "dialog_frame_score", lambda img: 0.99)
    monkeypatch.setattr(xiuluo, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(xiuluo, "move_away", lambda win: None)
    monkeypatch.setattr(xiuluo, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))

    state = {"clock": clock, "clicks": clicks, "logs": logs,
             "ocr_calls": 0, "match_calls": 0}

    def fake_match(frame, icon, *a, **k):
        state["match_calls"] += 1
        return state["match_ret"].pop(0) if len(state["match_ret"]) > 1 \
            else state["match_ret"][-1]

    def fake_ocr(img, regions):
        state["ocr_calls"] += 1
        return state["ocr_ret"], None

    monkeypatch.setattr(xiuluo.game_map, "match_frame_np", fake_match)
    monkeypatch.setattr(xiuluo.game_map, "ocr_regions", fake_ocr)
    return state


# ---- 巫医链超时路径：战斗线程已点击时不重复兜底点击（2026-11-04） ----

DIALOG_ITEMS = [("我是超级巫医，可以帮你医治召唤兽",
                 (400, 300, 900, 600), 0.96)]
NPC_PT = (678, 496)
OPTION_PT = (534, 408)


@pytest.fixture
def wuyi_chain(monkeypatch):
    """装配 _run_wuyi_chain 外部依赖：对话框恒在场、超时缩短为 1s。"""
    clock = _FakeClock()
    clock.t = 1000.0  # 真实时间戳语义（>0：区分「从未点击」的 last_wuyi_option_at=0）
    clicks = []
    logs = []
    monkeypatch.setattr(xiuluo, "time", clock)
    monkeypatch.setattr(xiuluo, "is_in_battle", lambda win: False)
    monkeypatch.setattr(xiuluo, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(xiuluo, "move_away", lambda win: None)
    monkeypatch.setattr(xiuluo, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    monkeypatch.setattr(xiuluo.game_map, "read_map_position",
                        lambda win: ("灵兽村", *xiuluo.WUYI_SPOT))
    monkeypatch.setattr(xiuluo.game_map, "ocr_regions",
                        lambda img, regions: (list(DIALOG_ITEMS), None))
    monkeypatch.setattr(xiuluo, "_find_wuyi_npc",
                        lambda win: (NPC_PT, ""))
    monkeypatch.setattr(xiuluo, "find_wuyi_option",
                        lambda items, img_np: OPTION_PT)
    monkeypatch.setattr(xiuluo, "WUYI_HANDLE_TIMEOUT", 1.0)  # 单轮即超时
    monkeypatch.setattr(xiuluo.battle, "last_wuyi_option_at", 0)
    monkeypatch.setattr(xiuluo.battle, "last_wuyi_option_pos", None)
    monkeypatch.setattr(xiuluo.battle, "_wuyi_pos_by_key", {})  # 分键缓存隔离
    return {"clock": clock, "clicks": clicks, "logs": logs}


# ---- 领取点到达判据地图名门控（2026-11-11 用户实机长安误判） ----


# ---- 2026-12-15 战败从轮回司回灵兽村停在长寿村：关图防误点 + 停滞恢复 ----


def test_walk_to_claim_spot_stuck_relocates_when_path_cancelled(monkeypatch):
    """寻路被取消停在途中地图不动 → 8s 后重新开图寻路（不再干等 90s 超时）。"""
    clock = _FakeClock()
    clock.t = 1000.0
    win = _FakeWin()
    monkeypatch.setattr(xiuluo, "time", clock)
    monkeypatch.setattr(xiuluo, "is_in_battle", lambda w: False)
    monkeypatch.setattr(xiuluo, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(xiuluo.game_map, "match_frame_np", lambda *a, **k: None)
    monkeypatch.setattr(xiuluo.game_map, "read_map_position",
                        lambda w, img=None: ("长寿村", 16, 38))
    opens = []
    monkeypatch.setattr(xiuluo, "_open_claim_map",
                        lambda w, pos=None: opens.append(pos) or (True, "已点击"))
    monkeypatch.setattr(xiuluo, "_close_claim_map_before_arrival",
                        lambda w: False)
    monkeypatch.setattr(xiuluo, "log", lambda *a, **k: None)
    ok, _info = xiuluo._walk_to_claim_spot(win)
    assert ok is False  # 位置一直不变：最终超时；但期间已重新寻路
    assert len(opens) == 1 + claim_flow.ARRIVE_STUCK_RETRIES


# ---- 入口等待：轮询内检测自动弹出的任务对话框（2026-11-16 五倍
#      实机 18:32 空等入口窗口 8s 教训，修罗同款对齐） ----


# ---- 缺人喊话内容（2026-11-12：设置内容 + {种族} 占位符替换） ----


# ---- 返程交接对齐五倍（2026-11-14：1 轮消失确认 + 返程前 has_task 复查） ----


# ---- 取消任务（2026-11-14 用户指定：流程同领取，选项「我想取消任务」） ----


# ---- 取消二次确认弹窗（2026-11-15 用户实机：你真的要取消任务？→「是」） ----

def _confirm_dialog_items():
    return [("你真的要取消任务？", [500, 300, 800, 322], 0.95),
            ("不是", [500, 350, 560, 372], 0.95),
            ("是", [500, 380, 530, 402], 0.95)]


def test_click_cancel_confirm_and_done_dialog_dismiss(monkeypatch):
    """取消流程对话框点击规则：①确认弹窗只有「不是」时不点击（子串陷阱：
    「是」是「不是」的子串）；②确认点「是」后游戏弹出取消成功对话框
    「你取消了任务了，看来我要亲自出手」——命中文案点文字行关闭一次，
    不命中不点屏（2026-12-26 实机：残留遮挡领取入口多耗 ~26s）。"""
    clicked = []
    monkeypatch.setattr(xiuluo, "human_click",
                        lambda w, x, y, **k: clicked.append((x, y)))
    monkeypatch.setattr(xiuluo, "move_away", lambda w: None)
    monkeypatch.setattr(xiuluo, "log", lambda *a, **k: None)
    monkeypatch.setattr(xiuluo.task_tracker, "is_green_text",
                        lambda img, rect: True)
    items = [("你真的要取消任务？", [500, 300, 800, 322], 0.95),
             ("不是", [500, 350, 560, 372], 0.95)]
    assert not xiuluo._click_cancel_confirm(_FakeWin(), items, None)
    assert clicked == []

    # ② _cancel_task 校验循环内关闭取消成功对话框
    clock = _FakeClock()
    clock.t = 1000.0
    center_clicks = []
    ocr_seq = []
    confirm_items = _confirm_dialog_items()
    done_items = [("你取消了任务了，看来我要亲自出手",
                   [430, 400, 760, 422], 0.96)]
    monkeypatch.setattr(xiuluo, "time", clock)
    monkeypatch.setattr(xiuluo, "is_in_battle", lambda w: False)
    monkeypatch.setattr(xiuluo, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(xiuluo, "dialog_frame_score", lambda img: 0.99)
    monkeypatch.setattr(xiuluo.task_tracker, "has_task", lambda *a, **k: True)
    monkeypatch.setattr(xiuluo, "_walk_to_claim_spot", lambda w: (True, "ok"))
    monkeypatch.setattr(xiuluo, "_click_entry_ensuring_dialog",
                        lambda *a, **k: (True, "ok", None, None, ([], None)))
    monkeypatch.setattr(xiuluo, "_click_cancel_option", lambda *a: True)
    monkeypatch.setattr(xiuluo, "_click_cancel_confirm", lambda *a: True)
    monkeypatch.setattr(xiuluo, "_close_kept_claim_map", lambda w: None)
    monkeypatch.setattr(xiuluo, "_task_absent_in_frame",
                        lambda img: (True, None))
    monkeypatch.setattr(xiuluo.game_map, "ocr_regions",
                        lambda img, regions: (ocr_seq.pop(0), None)
                        if ocr_seq else ([], None))
    monkeypatch.setattr(xiuluo, "_cancel_confirmed_at", None)
    monkeypatch.setattr(
        xiuluo, "_click_screen_center_safe",
        lambda w, img=None, **k: center_clicks.append((img, k.get("pt")))
        or True)

    # 确认弹窗帧 → 校验首帧（取消成功对话框在场）→ 关闭后下一轮校验
    ocr_seq[:] = [confirm_items, done_items, done_items]
    ok, info = xiuluo._cancel_task(_FakeWin())
    assert ok is True and info == "已取消修罗任务"
    assert len(center_clicks) == 1  # 只点一次
    # 点的是对话框文字行中心（不是屏幕中间，防穿透到世界）
    assert center_clicks[0][1] == (595, 411)
    # 文案不在场：不点屏
    center_clicks.clear()
    ocr_seq[:] = [confirm_items,
                  [("别的文案", [430, 400, 560, 422], 0.9)], []]
    ok, info = xiuluo._cancel_task(_FakeWin())
    assert ok is True and info == "已取消修罗任务"
    assert center_clicks == []


# ---- 取消校验的单帧消失判定（fast_absent 语义） ----


# ---- 战斗失败判定（用户 2026-11-14：战后任务仍在 / 落轮回司） ----

def test_battle_failure_signals_follow_and_manual_paths(monkeypatch):
    """战斗失败判定：follow 回调（落轮回司=dead（死亡优先于任务消失
    确认）；看打战斗结束任务仍在追踪（首帧后复核一次）=task）；手动
    寻路战后任务仍在追踪同样判失败（防随机遭遇按本轮完成）。"""
    monkeypatch.setattr(xiuluo, "log", lambda *a, **k: None)
    monkeypatch.setattr(xiuluo, "_battle_failed_reason", None)
    monkeypatch.setattr(xiuluo, "_fight_via_kanda", True)
    monkeypatch.setattr(xiuluo.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    assert xiuluo._on_battle_end(_FakeWin(), _FakeWin().capture()) is True
    assert xiuluo._battle_failed_reason == "dead"
    clock = _FakeClock()
    monkeypatch.setattr(xiuluo, "time", clock)
    monkeypatch.setattr(xiuluo, "_battle_failed_reason", None)
    monkeypatch.setattr(xiuluo.game_map, "read_map_position",
                        lambda w, img=None: ("长安城东", 100, 120))
    monkeypatch.setattr(
        xiuluo, "_task_absent_in_frame",
        lambda img: (False, [("前往长安城东消灭修罗",
                              (30, 240, 290, 262), 0.9)]))
    assert xiuluo._on_battle_end(_FakeWin(), _FakeWin().capture()) is True
    assert xiuluo._battle_failed_reason == "task"
    assert clock.t >= 0.5  # 战斗结束首帧后复核一次
    # 手动寻路等战斗结束：任务仍在追踪 = 战斗失败
    monkeypatch.setattr(xiuluo, "_wait_battle_end",
                        lambda win, timeout=60: (True, "战斗已结束"))
    monkeypatch.setattr(xiuluo.game_map, "read_map_position",
                        lambda *a, **k: ("龙窟一层", 10, 20))
    monkeypatch.setattr(xiuluo.team, "is_in_lunhuisi", lambda pos: False)
    monkeypatch.setattr(
        xiuluo, "_task_absent_in_frame",
        lambda img: (False, [("常规玩法", (10, 200, 200, 220), 0.9)]))
    ok, info = xiuluo._wait_manual_battle_end(_FakeWin())
    assert not ok and "仍在追踪" in info


# ---- 战斗失败恢复（取消重领 / 非队长归队） ----


def test_recover_battle_failure_lunhuisi_walks_not_talisman(monkeypatch):
    """落轮回司：回城符只有任务完成才能用（战斗失败/死亡不可用，用户
    2026-11-26 确认），一律走世界地图/小地图寻路回灵兽村。"""
    monkeypatch.setattr(xiuluo, "log", lambda *a, **k: None)
    monkeypatch.setattr(xiuluo, "time", _FakeClock())
    monkeypatch.setattr(xiuluo.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    calls = []
    monkeypatch.setattr(
        xiuluo, "_return_to_npc",
        lambda w: (_ for _ in ()).throw(
            AssertionError("战斗失败不得使用回城符")))
    monkeypatch.setattr(
        xiuluo, "_walk_to_claim_spot",
        lambda w, **k: calls.append("walk") or (True, "已到达领取点"))
    monkeypatch.setattr(xiuluo, "_cancel_task",
                        lambda w: (True, "已取消修罗任务"))
    monkeypatch.setattr(xiuluo, "_cancel_confirmed_at", None)
    monkeypatch.setattr(xiuluo, "_team_checked", True)
    status, _info = xiuluo._recover_battle_failure(_FakeWin(), False)
    assert status == "canceled" and calls == ["walk"]


# ---- claim_flow 批次 2 包装接线与到达判据（2026-11-18）----


# ---------------- 到达等待对话框处理（2026-11-22 12:17 实机） ----------------

class _Still:
    """站定判定桩：seconds 固定值。"""

    def __init__(self, sec):
        self.sec = sec

    def reset(self):
        pass

    def seconds(self, img):
        return self.sec


def _patch_arrival_dialog_env(monkeypatch, items, still_sec,
                              confirm=None, warning=False,
                              claim_found=False, green_row=False):
    clicks = []
    monkeypatch.setattr(xiuluo, "dialog_frame_score", lambda img: 0.99)
    monkeypatch.setattr(xiuluo.game_map, "ocr_region",
                        lambda img, region: (items, None))
    monkeypatch.setattr(
        xiuluo, "_find_claim_option",
        lambda *a: (1, 2, "选项", False, True) if claim_found else None)
    monkeypatch.setattr(xiuluo, "_handle_team_confirm", lambda *a: confirm)
    monkeypatch.setattr(xiuluo, "_handle_team_warning", lambda *a: warning)
    monkeypatch.setattr(xiuluo, "green_option_row_present",
                        lambda img, its: green_row)
    monkeypatch.setattr(xiuluo, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(xiuluo, "move_away", lambda w: None)
    monkeypatch.setattr(xiuluo.time, "sleep", lambda s: None)
    monkeypatch.setattr(xiuluo, "log", lambda *a, **k: None)
    monkeypatch.setattr(xiuluo, "_arrival_still", _Still(still_sec))
    return clicks


def test_arrival_dialog_signal_negatives_no_click(monkeypatch):
    """人物可能仍在寻路（位置区像素在变）或绿字选项不认识（如取消确认）：
    不点屏（防误选/误打断寻路）。"""
    img = np.zeros((831, 1378, 3), np.uint8)
    items = [("提示文案", [450, 400, 900, 420], 0.9)]
    clicks = _patch_arrival_dialog_env(monkeypatch, items, 0.5)
    assert xiuluo._arrival_dialog_signal(
        None, img, ("灵兽村", 60, 60)) == (None, None)
    assert clicks == []
    clicks2 = _patch_arrival_dialog_env(
        monkeypatch, [("你真的要取消任务？", [450, 400, 900, 420], 0.9)],
        5.0, green_row=True)
    assert xiuluo._arrival_dialog_signal(
        None, img, ("灵兽村", 60, 60)) == (None, None)
    assert clicks2 == []


# ---------------- 兼容无快捷寻路（手动寻路，用户 2026-11-20） ----------------


def test_click_markers_fight_flow_and_dialog_commit(monkeypatch):
    """单个标记 → 看打对话 → 战斗开始 → 等战斗结束；看打对话框出现=
    目标已确认：不进战斗也只重试当前对话框，不换标记。"""
    monkeypatch.setattr(xiuluo, "is_in_battle", lambda win: False)
    monkeypatch.setattr(xiuluo, "_task_markers",
                        lambda win, img=None: [(300, 260)])
    monkeypatch.setattr(xiuluo.time, "sleep", lambda s: None)
    clicks = []
    monkeypatch.setattr(xiuluo, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(xiuluo, "move_away", lambda win: None)
    monkeypatch.setattr(xiuluo, "log", lambda *a, **k: None)
    monkeypatch.setattr(xiuluo, "_wait_fight_dialog",
                        lambda win, timeout: "dialog")
    monkeypatch.setattr(xiuluo, "_wait_battle_start",
                        lambda win, timeout: True)
    monkeypatch.setattr(xiuluo, "_wait_manual_battle_end",
                        lambda win: (True, "战斗已结束（手动寻路回合）"))
    ok, info = xiuluo._click_markers_and_fight(_FakeWin())
    assert ok and info.startswith("战斗已结束")
    assert clicks == [(300, 260)]
    # 对话框出现后不进战斗：只重试当前对话框，不再试下一个标记
    clicks.clear()
    monkeypatch.setattr(xiuluo, "_task_markers",
                        lambda win, img=None: [(300, 260), (500, 300)])
    monkeypatch.setattr(xiuluo, "_wait_battle_start",
                        lambda win, timeout: False)
    retry = []
    monkeypatch.setattr(xiuluo, "_retry_fight_from_dialog",
                        lambda win: retry.append(1) or (False, "未进入战斗"))
    ok, info = xiuluo._click_markers_and_fight(_FakeWin())
    assert not ok and "未进入战斗" in info
    assert clicks == [(300, 260)]
    assert retry == [1]


def test_ocr_name_candidates_presses_alt4_before_scan_and_after_move(
        monkeypatch):
    """名字 OCR 前先 Alt+4 隐藏玩家昵称；点名字后人物被带走（moved）等
    站定重扫前再按一次（走动后暂时屏蔽自动恢复，用户 2026-12-20）。"""
    xiuluo.app_utils.reset_alt4_clear()
    events = []
    monkeypatch.setattr(
        xiuluo.app_utils, "press_alt4_clear",
        lambda win, prefix="": events.append(("alt4", prefix))
        or "已按 Alt+4 完全清屏")
    monkeypatch.setattr(xiuluo, "log", lambda *a, **k: None)
    monkeypatch.setattr(xiuluo, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(xiuluo, "dialog_frame_score", lambda img: 0.0)
    monkeypatch.setattr(
        xiuluo, "human_click",
        lambda win, x, y, **k: events.append(("click", (x, y))))
    monkeypatch.setattr(xiuluo, "move_away", lambda win: None)
    monkeypatch.setattr(xiuluo, "_wait_fight_dialog",
                        lambda win, timeout: None)
    monkeypatch.setattr(
        xiuluo, "_wait_settle_or_dialog",
        lambda win, timeout, last_pos: (None, ("龙窟一层", 12, 34)))
    reads = iter([("龙窟一层", 10, 20), ("龙窟一层", 12, 34),
                  ("龙窟一层", 12, 34)])
    monkeypatch.setattr(xiuluo.game_map, "read_map_position",
                        lambda win, img=None: next(reads, ("龙窟一层", 12, 34)))
    scans = []

    def fake_scan(win, img):
        scans.append(img)
        events.append(("scan", len(scans)))
        if len(scans) == 1:
            return [("狂风修罗", (100, 150), (90, 160, 150, 188))]
        return []

    monkeypatch.setattr(xiuluo, "_scan_name_targets", fake_scan)
    ok, info = xiuluo._ocr_name_candidates_and_fight(_FakeWin())
    assert ok is False and "点击 1 次" in info
    assert events == [("alt4", "[修罗][手动]"), ("scan", 1),
                      ("click", (100, 150)),
                      ("alt4", "[修罗][手动]"), ("scan", 2)]


