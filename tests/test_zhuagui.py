"""zhuagui.py：抓鬼任务核心状态判定测试。

覆盖：
- 开打对话框只点对话区绿色「妖孽，受死吧」（追踪面板左区同文案不点）
- 一轮 7 杀：战后任务仍在追踪属正常推进、不判战败（只认落轮回司）；
  follow 注入多杀消失确认轮数 2 与战斗失败回调；暗雷任务 extras 先走
  暗雷状态机（到达→降落→右键走位→遇敌）并置位本轮开打进入标记
- 战斗失败恢复：队长走回领取点直接重新领取（无取消任务流程）；
  任务已消失按本轮完成；非队长转保持模式 + 自动归队
- 返程落点二：长安 (447,23) 附近模板可见即可领取
"""
import difflib

from PIL import Image
import numpy as np
import pytest

from src.tasks import zhuagui


class _Win:
    def capture(self, force_activate=False):
        return None


class _FrameWin:
    def capture(self, force_activate=False):
        return Image.new("RGB", (40, 40))


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch):
    monkeypatch.setattr(zhuagui, "_fight_via_kanda", False)
    monkeypatch.setattr(zhuagui, "_fight_cached_used", False)
    monkeypatch.setattr(zhuagui, "_battle_failed_reason", None)
    monkeypatch.setattr(zhuagui, "_battle_recovery_pending", False)
    monkeypatch.setattr(zhuagui, "_reclaim_after_failure", False)
    monkeypatch.setattr(zhuagui, "_task_gone_last_round", False)
    monkeypatch.setattr(zhuagui, "_returned_last_round", False)
    monkeypatch.setattr(zhuagui, "_rejoin_deferred", False)


def _fight_items():
    return [("没想到我躲在这里，也会被你们发现，休想抓我回去。",
             [437, 394, 790, 414], 0.99),
            ("妖孽，受死吧", [443, 431, 537, 450], 0.99),
            ("我认错人了", [444, 458, 517, 479], 0.99)]


def test_resume_existing_task_progress_reconcile(monkeypatch):
    """启动时已有抓鬼任务（如已在 3/7）：按追踪「目前次数：[x/7]」对账
    击杀进度——首次（无基线）补记本轮已杀 2 只；重启（有基线）不重复
    计；落盘丢失补差；done 超前重锚基线。追踪行 OCR 丢标点也能解析。"""
    zg = zhuagui
    monkeypatch.setattr(zg, "log", lambda *a, **k: None)
    monkeypatch.setattr(zg.debug_overlay, "set_progress", lambda *a, **k: None)
    # OCR 解析：带/丢标点
    assert zg._parse_tracker_progress(
        [("目前次数：[3/7]", [0, 0, 10, 10], 0.99)]) == (3, 7)
    assert zg._parse_tracker_progress(
        [("目前次数37", [0, 0, 10, 10], 0.99)]) == (3, 7)
    state = {"done": 0, "base": None, "prog": (3, 7)}
    monkeypatch.setattr(zg.app_utils, "task_progress_done",
                        lambda w, mode: state["done"])
    monkeypatch.setattr(zg.app_utils, "task_progress_add",
                        lambda w, mode, d: state.update(done=int(d)))
    monkeypatch.setattr(zg, "_read_tracker_progress",
                        lambda w: state["prog"])
    monkeypatch.setattr(zg, "_round_state_get", lambda w: state["base"])
    monkeypatch.setattr(
        zg, "_round_state_set",
        lambda w, base: state.update(base=(None if base is None
                                           else int(base))))

    class _W:
        pass

    # 首次启动已有任务 3/7：本轮已杀 2 只未计过 → 补记 2，基线 0
    assert zg._reconcile_existing_task_progress(_W()) == (3, 7, 2)
    assert state["done"] == 2 and state["base"] == 0
    # 重启（已有基线、进度已含 2 杀）：不重复补记
    assert zg._reconcile_existing_task_progress(_W()) == (3, 7, 0)
    assert state["done"] == 2 and state["base"] == 0
    # 落盘丢写（done 落后于基线+已杀）：只补差额
    state["done"] = 1
    assert zg._reconcile_existing_task_progress(_W()) == (3, 7, 1)
    assert state["done"] == 2
    # done 超前（基线过期）：不补记，按 done-已杀重锚基线
    state["done"] = 5
    state["prog"] = (2, 7)
    assert zg._reconcile_existing_task_progress(_W()) == (2, 7, 0)
    assert state["done"] == 5 and state["base"] == 4
    # 未读到进度行：跳过对账不改进度
    state["prog"] = None
    assert zg._reconcile_existing_task_progress(_W()) is None
    assert state["done"] == 5


def test_handle_fight_dialog_clicks_dialog_option_only(monkeypatch):
    """开打对话框：命中绿色「妖孽，受死吧」→ 点击并标记本轮开打进入；
    追踪面板左区（x<PANEL_MAX_X）同文案不点（防误点任务链接）。"""
    clicks = []
    monkeypatch.setattr(zhuagui, "human_click",
                        lambda w, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(zhuagui, "move_away", lambda w: None)
    monkeypatch.setattr(zhuagui, "log", lambda *a, **k: None)
    monkeypatch.setattr(zhuagui.app_utils, "high_perf_click",
                        lambda *a, **k: False)
    monkeypatch.setattr(zhuagui.app_utils, "fixed_pos_set",
                        lambda *a, **k: None)
    monkeypatch.setattr(zhuagui.task_tracker, "is_green_text",
                        lambda img, rect: True)
    monkeypatch.setattr(zhuagui.task_tracker, "green_text_center",
                        lambda img, rect, prefer_underline=False: (490, 440))
    items = _fight_items()
    img_np = np.zeros((831, 1378, 3), np.uint8)
    assert zhuagui._handle_fight_dialog(_Win(), items, img_np) is True
    assert clicks == [(490, 440)]
    assert zhuagui._fight_via_kanda is True
    # 仅追踪面板左区出现同文案：不点击
    clicks.clear()
    zhuagui._fight_via_kanda = False
    tracker_items = [("妖孽，受死吧", [20, 260, 140, 280], 0.99)]
    assert zhuagui._handle_fight_dialog(_Win(), tracker_items, img_np) is False
    assert clicks == []
    # 任务提示对话框「各位且去…降服超度它吧」（点追踪链接重放）不是开打
    # 对话：不触发 2x 放大兜底（2026-12-26 抓鬼，2x OCR 白烧 ~0.95s）
    zoom_calls = []
    monkeypatch.setattr(zhuagui.game_map, "ocr_zoom",
                        lambda crop: zoom_calls.append(1) or ([], None))
    monkeypatch.setattr(zhuagui, "_fight_fb_last_at", 0.0)
    monkeypatch.setattr(zhuagui.task_tracker, "is_green_text",
                        lambda img, rect: False)
    instr = [("各位且去五指山的(185，45)找到酉时二刻仔细鬼，降服超度它吧",
              [434, 380, 872, 404], 0.99)]
    assert zhuagui._handle_fight_dialog(_FrameWin(), instr, img_np) is False
    assert zoom_calls == []


def test_claim_dialog_reward_menu_and_away_retry(monkeypatch):
    """领取对话框两种特殊页面（2026-12-26 经典版实机）：
    1) 有未领奖励时点击领取模板出现「领取奖励/驱邪捉鬼/我只是路过」
       菜单 → 先点「领取奖励」，再点「驱邪捉鬼」接受任务；
    2) 「少侠还有队员暂离未归队…」→ 点「等待队员归队」→ 执行组员归队
       → 中止本轮领取重新领取。"""
    zg = zhuagui
    monkeypatch.setattr(zg, "log", lambda *a, **k: None)
    monkeypatch.setattr(zg, "_handle_team_confirm", lambda *a, **k: None)
    monkeypatch.setattr(zg, "_handle_team_warning", lambda *a, **k: False)
    monkeypatch.setattr(zg, "_close_kept_claim_map", lambda w: None)
    monkeypatch.setattr(zg, "_relocate_to_claim_spot", lambda w: (False, "no"))
    monkeypatch.setattr(zg, "dialog_frame_score", lambda img: 0.99)
    monkeypatch.setattr(zg.task_tracker, "ocr_track", lambda img: ([], None))
    monkeypatch.setattr(zg.task_tracker, "has_task", lambda *a, **k: False)
    monkeypatch.setattr(zg.task_tracker, "has_new_task_in",
                        lambda *a, **k: True)
    monkeypatch.setattr(zg.tab_group, "pass_active", False)
    monkeypatch.setattr(zg, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(zg, "_claim_away_last_at", 0.0)

    class _Gate:
        def __init__(self, *a, **k):
            pass

        def ocr(self, img, **k):
            return []

        def paste_track(self, img, img_np):
            pass

    monkeypatch.setattr(zg.task_tracker, "TrackGate", _Gate)

    class _W:
        def capture(self, force_activate=False):
            return object()

    clicks = []
    frames = [
        [("能者很多，但能守约的却未必很多！做的不错！加油！",
          [437, 382, 792, 400], 0.99),
         ("领取奖励（请预留2个道具栏空位）", [437, 402, 664, 420], 0.99),
         ("驱邪捉鬼", [435, 417, 501, 438], 0.99),
         ("我只是路过", [434, 433, 513, 457], 0.99)],
        [("驱邪捉鬼", [435, 417, 501, 438], 0.99),
         ("我只是路过", [434, 433, 513, 457], 0.99)],
    ]
    state = {"i": 0}
    empty = np.zeros((831, 1378, 3), np.uint8)

    def _ocr_region(img, region):
        items = frames[min(state["i"], len(frames) - 1)]
        state["i"] += 1
        return items, empty

    monkeypatch.setattr(zg.game_map, "ocr_regions", _ocr_region)
    monkeypatch.setattr(zg.game_map, "ocr_region", _ocr_region)

    def _has(items, needle):
        return any(needle in t for t, _r, _s in items)

    def _click(kind, needle):
        def _fn(w, items, img_np):
            if not _has(items, needle):
                return False
            clicks.append(kind)
            return True
        return _fn

    monkeypatch.setattr(zg, "_click_claim_reward",
                        _click("reward", zg.CLAIM_REWARD_OPTION))
    monkeypatch.setattr(zg, "_click_claim_option",
                        _click("accept", "我来帮你"))
    monkeypatch.setattr(zg, "_click_claim_menu_option",
                        _click("menu", zg.CLAIM_ACCEPT_MENU_OPTION))
    real_away = zg._handle_claim_away_dialog
    monkeypatch.setattr(zg, "_handle_claim_away_dialog", lambda *a, **k: False)
    monkeypatch.setattr(
        zg, "_click_entry_ensuring_dialog",
        lambda w, allow_auto_dialog=False:
        (True, "ok", None, None, (frames[0], empty)))
    monkeypatch.setattr(zg.time, "sleep", lambda s: None)
    ok, info, _frame = zg._claim_task(_W())
    assert ok is True and clicks == ["reward", "menu"]

    # 接受后出现队员暂离确认对话框：点等待队员归队 + 归队 → 返回重领
    monkeypatch.setattr(zg, "_handle_claim_away_dialog", real_away)
    away_opt = []
    rejoin = []
    monkeypatch.setattr(
        zg, "_click_green_option_once",
        lambda w, items, img_np, text, prefix="":
        away_opt.append(text) or True)
    monkeypatch.setattr(zg, "_wait_dialog_closed", lambda w: True)
    monkeypatch.setattr(
        zg, "_rejoin_away_members",
        lambda w, stage="": rejoin.append(stage) or None)
    accept_frame = [("我来帮你（支持伙伴助战）", [435, 400, 700, 422], 0.99)]
    away_items = [("少侠还有队员暂离未归队，是否等待其归队后再领取任务？",
                   [436, 380, 827, 401], 0.99),
                  ("继续领取", [435, 400, 500, 422], 0.99),
                  ("等待队员归队", [433, 416, 529, 438], 0.95)]
    monkeypatch.setattr(zg.task_tracker, "has_new_task_in",
                        lambda *a, **k: False)
    monkeypatch.setattr(zg.task_tracker, "has_task_in",
                        lambda *a, **k: False)
    monkeypatch.setattr(
        zg, "_click_entry_ensuring_dialog",
        lambda w, allow_auto_dialog=False:
        (True, "ok", None, None, (accept_frame, empty)))
    monkeypatch.setattr(
        zg, "_click_claim_option",
        lambda w, items, img_np: any("我来帮你" in t for t, _r, _s in items))
    monkeypatch.setattr(
        zg.game_map, "ocr_region", lambda img, region: (away_items, empty))
    ok2, info2, _f2 = zg._claim_task(_W())
    assert ok2 is False and "队员暂离未归队" in info2
    assert away_opt == ["等待队员归队"]
    assert rejoin == ["领取暂离"]
    """一轮 7 杀：杀完一场任务追踪更新到下一处目标（任务仍在面板）
    不是战败；落轮回司才判失败。follow 注入 2 轮消失确认 + 战斗失败回调。"""
    monkeypatch.setattr(zhuagui, "log", lambda *a, **k: None)
    monkeypatch.setattr(zhuagui, "_fight_via_kanda", True)
    strip_calls = []
    monkeypatch.setattr(
        zhuagui, "_handle_strip_away",
        lambda w, img=None, stage="": strip_calls.append(stage) or (False, ""))
    prog = {"done": 0, "recorded": []}
    monkeypatch.setattr(zhuagui.app_utils, "task_progress_done",
                        lambda w, mode: prog["done"])
    monkeypatch.setattr(zhuagui.app_utils, "task_progress_add",
                        lambda w, mode, d: prog.update(done=int(d)))
    monkeypatch.setattr(zhuagui.debug_overlay, "record_rounds",
                        lambda n=1: prog["recorded"].append(n))
    monkeypatch.setattr(zhuagui.debug_overlay, "set_progress",
                        lambda *a, **k: None)
    monkeypatch.setattr(zhuagui.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    img = np.zeros((10, 10, 3), np.uint8)
    assert zhuagui._on_battle_end(_Win(), img) is True
    assert zhuagui._battle_failed_reason == "dead"
    assert strip_calls == []  # 战败路径不查暂离（回领取点后领取前兜底）
    assert prog["done"] == 0  # 战败不计击杀进度
    clock = type("Clock", (), {
        "t": 0.0,
        "sleep": lambda self, s: setattr(self, "t", self.t + s)})()
    monkeypatch.setattr(zhuagui, "time", clock)
    monkeypatch.setattr(zhuagui, "_battle_failed_reason", None)
    monkeypatch.setattr(zhuagui.game_map, "read_map_position",
                        lambda w, img=None: ("大唐境内", 370, 129))
    # 第 1-6 杀结束：任务仍在追踪（下一处目标）→ 不判战败；非战败路径
    # 追加条状区暂离检查与组号归队，并按击杀数记 1 次进度（一轮 7 杀
    # = 7 次，任务次数设置按击杀数口径）
    assert zhuagui._on_battle_end(_Win(), img) is False
    assert zhuagui._battle_failed_reason is None
    assert strip_calls == ["战后"]
    assert prog["done"] == 1 and prog["recorded"] == [1]
    assert zhuagui._on_battle_end(_Win(), img) is False
    assert prog["done"] == 2 and prog["recorded"] == [1, 1]
    # follow 多杀参数：2 轮消失确认（防两场间面板瞬时为空误判完成）
    captured = {}
    monkeypatch.setattr(
        zhuagui.claim_flow, "follow_to_done",
        lambda win, first_items, **kw: captured.update(kw)
        or (True, "ok"))
    assert zhuagui._follow_to_done(_Win())[0] is True
    assert captured["task_gone_polls"] == 2
    assert captured["battle_end_handler"] is zhuagui._on_battle_end
    assert captured["signature_key"] is zhuagui._track_signature_key
    assert captured["signature_ratio"] == zhuagui.TRACK_SIGNATURE_RATIO
    assert captured["extra_dialog_handler"] is zhuagui._extra_dialog_handler
    # 暗雷任务：extras 先走暗雷状态机（到达→降落→右键走位→遇敌），
    # 命中即置位本轮开打进入（整轮完成同样用三界符返程）；未命中回落
    # 开打对话框处理
    monkeypatch.setattr(zhuagui._anlei, "handle_anlei",
                        lambda w, its, tag=None: True)
    zhuagui._fight_via_kanda = False
    assert zhuagui._extra_dialog_handler(_Win(), [], None) is True
    assert zhuagui._fight_via_kanda is True
    monkeypatch.setattr(zhuagui._anlei, "handle_anlei",
                        lambda w, its, tag=None: False)
    zhuagui._fight_via_kanda = False
    monkeypatch.setattr(zhuagui, "_handle_fight_dialog",
                        lambda w, its, img_np: "fight")
    assert zhuagui._extra_dialog_handler(_Win(), [], None) == "fight"
    # 多杀进度签名：只留任务内容行（剥标题），换目标检出、单字误读与
    # 倒计时行过滤；同一行 OCR 拆碎合并后签名不变
    img_np = np.zeros((831, 1378, 3), np.uint8)

    def _items(target, extra=None):
        its = [("抓鬼任务[日常任务]", [20, 240, 180, 259], 0.95),
               (f"请前往大唐境内场景，捉拿{target}（0/160）",
                [20, 262, 360, 281], 0.95)]
        if extra:
            its.append((extra, [20, 284, 180, 303], 0.9))
        return its

    k1 = zhuagui._track_signature_key(_items("幽灵鬼"), img_np)
    k2 = zhuagui._track_signature_key(_items("冤魂鬼"), img_np)
    k_noise = zhuagui._track_signature_key(_items("幽云鬼"), img_np)
    k_timer = zhuagui._track_signature_key(
        _items("幽灵鬼", "剩余时间 00:59"), img_np)
    assert k1 != k2 and k1 == k_timer
    assert difflib.SequenceMatcher(None, k1, k2).ratio() \
        < zhuagui.TRACK_SIGNATURE_RATIO
    assert difflib.SequenceMatcher(None, k1, k_noise).ratio() \
        >= zhuagui.TRACK_SIGNATURE_RATIO
    split = [("抓鬼任务[日常任务]", [20, 240, 180, 259], 0.95),
             ("请前往大唐境内场景，捉拿", [20, 262, 200, 281], 0.95),
             ("幽灵鬼（0/160）", [205, 262, 300, 281], 0.95)]
    assert zhuagui._track_signature_key(split, img_np) == k1


def test_recover_battle_failure_walks_back_and_reclaims(monkeypatch):
    """战斗失败恢复：队长走回领取点直接重新领取（无取消任务流程），
    任务仍在追踪 → 置重新领取标志；任务已消失 → 按本轮完成；
    非队长 → 保持模式 + 自动归队。返程落点二：长安 (447,23) 附近
    模板可见即可领取（位置门与模板宽限轮询覆盖长安落点）。"""
    monkeypatch.setattr(zhuagui, "log", lambda *a, **k: None)
    walks = []
    real_walk = zhuagui._walk_to_claim_spot
    monkeypatch.setattr(
        zhuagui, "_walk_to_claim_spot",
        lambda w, just_returned=False:
        walks.append(just_returned) or (True, "已到达领取点"))
    monkeypatch.setattr(zhuagui.task_tracker, "has_task",
                        lambda w, title, fallbacks: True)
    status, _info = zhuagui._recover_battle_failure(_Win(), check_team=False)
    assert status == "reclaim"
    assert walks == [False]
    assert zhuagui._reclaim_after_failure is True
    assert zhuagui._task_gone_last_round is True
    assert zhuagui._returned_last_round is True
    # 任务已消失（如胜利后死亡）：按本轮完成
    monkeypatch.setattr(zhuagui, "_reclaim_after_failure", False)
    monkeypatch.setattr(zhuagui, "_task_gone_last_round", False)
    monkeypatch.setattr(zhuagui.task_tracker, "has_task",
                        lambda w, title, fallbacks: False)
    status, _info = zhuagui._recover_battle_failure(_Win(), check_team=False)
    assert status == "completed"
    assert zhuagui._reclaim_after_failure is False
    # 非队长：保持模式 + 自动归队，不走路
    kept = []
    monkeypatch.setattr(
        zhuagui, "_check_team_with_retry",
        lambda w, **k: ("not_leader", "未组队"))
    monkeypatch.setattr(zhuagui.team, "is_definitive_not_leader",
                        lambda info: True)
    monkeypatch.setattr(zhuagui, "_keep_alive",
                        lambda w, info: kept.append(info))
    status, _info = zhuagui._recover_battle_failure(_Win(), check_team=True)
    assert status == "failed"
    assert kept == ["未组队"]
    assert len(walks) == 2
    # 返程落点二（长安 447,23）：领取地图/领取点判定与「模板可见即到达」
    assert zhuagui._in_claim_map(("地府", 36, 54)) is True
    assert zhuagui._in_claim_map(("长安", 447, 23)) is True
    assert zhuagui._in_claim_map(("大唐境内", 447, 23)) is False
    assert zhuagui._near_claim_spot(("长安", 447, 23), 15) is True
    assert zhuagui._near_claim_spot(("长安", 100, 100), 15) is False
    monkeypatch.setattr(zhuagui, "is_in_battle", lambda w: False)
    monkeypatch.setattr(zhuagui.game_map, "match_frame_np",
                        lambda frame, icon, **k: (100, 100))
    monkeypatch.setattr(zhuagui.game_map, "read_map_position",
                        lambda w, img=None: ("长安", 447, 23))
    ok, _info = real_walk(_FrameWin(), just_returned=False)
    assert ok is True
    # 刚返程模板尚未渲染：位置近给宽限，模板出现即按到达处理
    finds = []
    monkeypatch.setattr(zhuagui.game_map, "match_frame_np",
                        lambda frame, icon, **k: None)
    monkeypatch.setattr(
        zhuagui.game_map, "find_template",
        lambda w, icon: finds.append(icon) or (100, 100))
    ok, _info = real_walk(_FrameWin(), just_returned=True)
    assert ok is True
    assert finds == [zhuagui.LINGQU_ICON]
