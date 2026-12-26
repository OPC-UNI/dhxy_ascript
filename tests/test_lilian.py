"""lilian.py：阿三历练任务核心判定测试。

覆盖：
- 领取选项匹配、等级过高提示、领取成功目的地/目标名解析与对话关闭
- 开打选项只点对话区绿色选项；战斗失败信号（轮回司/任务仍在）
- 领取点导航走东海渔村地图坐标；自动巫医走东海渔村 (150,9)
- 战斗失败恢复：走回领取点重新领取（无取消任务流程）、任务已消失按完成、
  非队长转保持模式 + 自动归队
"""
import numpy as np
import pytest
from PIL import Image

from src.device.dialog_common import SCREEN_CENTER_POS
from src.tasks import lilian

_REAL_IS_GREEN_TEXT = lilian.task_tracker.is_green_text
_REAL_GREEN_OPTION_ROW_PRESENT = lilian.green_option_row_present


class _Win:
    def capture(self, force_activate=False):
        return None


class _ImgWin:
    def capture(self, force_activate=False):
        return Image.new("RGB", (1378, 831))


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch):
    monkeypatch.setattr(lilian, "_fight_via_kanda", False)
    monkeypatch.setattr(lilian, "_fight_cached_used", False)
    monkeypatch.setattr(lilian, "_battle_failed_reason", None)
    monkeypatch.setattr(lilian, "_battle_recovery_pending", False)
    monkeypatch.setattr(lilian, "_reclaim_after_failure", False)
    monkeypatch.setattr(lilian, "_task_gone_last_round", False)
    monkeypatch.setattr(lilian, "_returned_last_round", False)
    monkeypatch.setattr(lilian, "_rejoin_deferred", False)
    monkeypatch.setattr(lilian, "log", lambda *a, **k: None)
    monkeypatch.setattr(lilian, "move_away", lambda w: None)


def _img():
    return np.zeros((831, 1378, 3), np.uint8)


def test_claim_option_reject_success_dest_and_dismiss(monkeypatch):
    """实机领取对话框：绿色选项匹配；队伍平均等级过高提示；
    成功后提示解析可变地图/坐标/目标名（仅对话区，追踪面板同词不算）；
    成功提示页点屏关闭或点首个绿字选项。"""
    img = _img()
    monkeypatch.setattr(lilian.task_tracker, "is_green_text",
                        lambda f, rect: True)
    monkeypatch.setattr(
        lilian.task_tracker, "green_text_center",
        lambda f, rect, prefer_underline=False:
        ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2))
    items = [("好了好了，我帮你做事还不成吗，求你不要再说了！",
              [433, 423, 778, 444], 1.0)]
    found = lilian._find_claim_option(items, img)
    assert found is not None and found[2] == items[0][0]
    assert found[3] is False and found[4] is True  # 非兜底、可缓存
    # 其他选项不命中领取 needles
    assert lilian._find_claim_option(
        [("我这有点装备想跟你换点钱花", [434, 439, 636, 462], 1.0)],
        img) is None
    # 领取成功提示（原文分两行 OCR）：解析地图/坐标/目标名（变量）
    succ = [("各位且去大唐边境的（476，92），找", [438, 360, 940, 380], 0.99),
            ("到悲伤的土妖，降服超度它吧。", [438, 380, 780, 400], 0.99)]
    assert lilian._claim_success_present(succ) is True
    assert lilian._parse_dest_from_items(succ)[:2] == (
        ("大唐边境", 476, 92), "悲伤的土妖")
    succ2 = [("各位且去长安城的（120，45），找到愤怒的花妖，降服超度它吧。",
              [438, 360, 940, 400], 0.99)]
    assert lilian._parse_dest_from_items(succ2)[:2] == (
        ("长安城", 120, 45), "愤怒的花妖")
    # 追踪面板左区同词内容行不算成功提示（防面板内容误判）
    trk = [("找到悲伤的土妖，降服超度它吧", [20, 260, 320, 280], 0.99)]
    assert lilian._claim_success_present(trk) is False
    # 收尾页「这就去」只作关闭判据、不作成功证据；限对话区
    tail = [("这就去", [438, 400, 500, 420], 0.99)]
    assert lilian._claim_success_present(tail) is False
    assert lilian._claim_success_close_present(tail) is True
    assert lilian._claim_success_close_present(
        [("这就去", [20, 260, 140, 280], 0.99)]) is False
    clicks = []
    monkeypatch.setattr(lilian, "human_click",
                        lambda w, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(lilian.task_tracker, "is_green_text",
                        lambda f, rect: False)
    assert lilian._dismiss_claim_success_dialog(_Win(), succ, img) is True
    assert clicks == [SCREEN_CENTER_POS]
    # 有绿字选项行：点首个绿字选项而非屏幕中间
    monkeypatch.setattr(lilian, "green_option_row_present",
                        lambda img_np, rows: True)
    picked = []
    monkeypatch.setattr(
        lilian, "click_first_green_option",
        lambda w, it, im, prefix="": picked.append(prefix) or (True, "这就去"))
    clicks.clear()
    assert lilian._dismiss_claim_success_dialog(_Win(), succ, img) is True
    assert clicks == [] and picked == ["阿三历练"]
    # 框外整行绿字世界浮字（队友/NPC 名，对话区 OCR 会一并读入）不算选项：
    # 仍点屏幕中间关闭并记日志（2026-12-26 阿三历练第 1~3 轮空转超时回归）
    monkeypatch.setattr(lilian.task_tracker, "is_green_text",
                        _REAL_IS_GREEN_TEXT)
    monkeypatch.setattr(lilian, "green_option_row_present",
                        _REAL_GREEN_OPTION_ROW_PRESENT)
    arr = np.zeros((831, 1378, 3), np.uint8)
    arr[380:400, 438:780] = (255, 255, 255)   # 框内正文行（白字）
    arr[520:545, 600:680] = (0, 255, 0)       # 框外整行绿字浮字（y>框底）
    mixed = [("巫医", [600, 520, 680, 545], 0.99),
             ("各位且去大唐边境的（476，92），找", [438, 380, 780, 400], 0.99)]
    called = []
    monkeypatch.setattr(
        lilian, "click_first_green_option",
        lambda *a, **k: called.append(1) or (False, ""))
    clicks.clear()
    assert lilian._dismiss_claim_success_dialog(_Win(), mixed, arr) is True
    assert clicks == [SCREEN_CENTER_POS] and called == []
    # 队伍平均等级过高提示：命中点屏关闭；成功提示不命中
    reject = [("您队伍的平均等级太高，把这个机会让给低等",
               [538, 422, 841, 442], 1.0),
              ("级玩家吧。", [537, 439, 609, 460], 1.0)]
    clicks.clear()
    assert lilian._handle_claim_reject(_Win(), reject, img) is True
    assert clicks == [SCREEN_CENTER_POS]
    assert lilian._handle_claim_reject(_Win(), succ, img) is False
    assert clicks == [SCREEN_CENTER_POS]
    # 追踪标题实机原文「历练任务[常规玩法]」（2026-12-22）：TASK_TITLE 须命中；
    # 300环「江湖历练任务」不得误命中；标题行漏检时内容行「尝试收服」兜底
    monkeypatch.setattr(lilian.task_tracker, "panel_row_xmax",
                        lambda np_img: 400)
    trk = [("历练任务[常规玩法]", [12, 222, 156, 244], 1.0),
           ("请速到大唐境内（392，205）", [17, 242, 209, 262], 0.98),
           ("附近尝试收服妖怪悲伤的木魅", [17, 258, 216, 281], 1.0)]
    assert lilian.task_tracker.has_task_in(
        trk, img, lilian.TASK_TITLE, lilian.TASK_FALLBACK_TEXTS)
    assert not lilian.task_tracker.has_task_in(
        [("急人所急[江湖历练任务]", [12, 222, 300, 244], 1.0)], img,
        lilian.TASK_TITLE, lilian.TASK_FALLBACK_TEXTS)
    assert lilian.task_tracker.has_task_in(
        trk[2:], img, lilian.TASK_TITLE, lilian.TASK_FALLBACK_TEXTS)
    # 确认领取后的成功对话链关闭（对齐修罗快速路径）：确认帧已含成功提示
    # → 同帧点击一次（免重截+OCR），下一帧对话框模板消失即返回
    dismissed = []
    monkeypatch.setattr(lilian, "_dismiss_claim_success_dialog",
                        lambda w, it, im: dismissed.append(1) or True)
    monkeypatch.setattr(lilian.claim_flow, "dialog_frame_score",
                        lambda im: 0.1)
    monkeypatch.setattr(lilian.claim_flow, "is_in_battle_frame",
                        lambda f: False)
    assert lilian._dismiss_claim_result_dialogs(_ImgWin(), succ, img) is True
    assert dismissed == [1]


def test_fight_dialog_and_battle_failure_signals(monkeypatch):
    """开打对话框只点对话区绿色选项；战斗结束落轮回司=dead；
    开打进入的战斗结束后任务仍在追踪（复核一次）=task。"""
    clicks = []
    monkeypatch.setattr(lilian, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(lilian.app_utils, "high_perf_click",
                        lambda *a, **k: False)
    monkeypatch.setattr(lilian.app_utils, "fixed_pos_set",
                        lambda *a, **k: None)
    monkeypatch.setattr(lilian.task_tracker, "is_green_text",
                        lambda img, rect: True)
    monkeypatch.setattr(lilian.task_tracker, "green_text_center",
                        lambda img, rect, prefer_underline=False: (490, 440))
    img = _img()
    items = [("让你捣蛋，我来收拾你了！", [443, 431, 640, 450], 0.99),
             ("我只是路过的", [444, 458, 560, 479], 0.99)]
    assert lilian._handle_fight_dialog(_Win(), items, img) is True
    assert clicks == [(490, 440)]
    assert lilian._fight_via_kanda is True
    # 仅追踪面板左区出现同文案：不点击
    clicks.clear()
    lilian._fight_via_kanda = False
    tracker_items = [("让你捣蛋，我来收拾你了！", [20, 260, 180, 280], 0.99)]
    assert lilian._handle_fight_dialog(_Win(), tracker_items, img) is False
    assert clicks == []
    # 战斗结束：落轮回司 = dead
    monkeypatch.setattr(lilian, "time",
                        type("Clock", (), {
                            "sleep": lambda self, s: None,
                            "time": lambda self: 0.0})())
    monkeypatch.setattr(lilian.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    assert lilian._on_battle_end(_Win(), img) is True
    assert lilian._battle_failed_reason == "dead"
    # 开打进入的战斗结束后任务仍在追踪（首帧后复核仍存在）= task
    monkeypatch.setattr(lilian, "_battle_failed_reason", None)
    monkeypatch.setattr(lilian, "_fight_via_kanda", True)
    monkeypatch.setattr(lilian.game_map, "read_map_position",
                        lambda w, img=None: ("大唐边境", 476, 92))
    monkeypatch.setattr(
        lilian, "_task_absent_in_frame",
        lambda frame: (False, [("历练任务[常规玩法]",
                                (20, 240, 180, 260), 0.9)]))
    assert lilian._on_battle_end(_Win(), img) is True
    assert lilian._battle_failed_reason == "task"
    # 非开打进入的战斗：任务仍在不算失败
    monkeypatch.setattr(lilian, "_battle_failed_reason", None)
    monkeypatch.setattr(lilian, "_fight_via_kanda", False)
    assert lilian._on_battle_end(_Win(), img) is False
    # 战斗结束未判失败 → 调用战后条状区暂离检查；失败路径不检查
    real_handle_strip_away = lilian._handle_strip_away
    away_calls = []
    monkeypatch.setattr(lilian, "_handle_strip_away",
                        lambda w, img=None, stage="":
                        away_calls.append(stage) or (False, "ok"))
    monkeypatch.setattr(lilian, "_battle_failed_reason", None)
    monkeypatch.setattr(lilian, "_fight_via_kanda", False)
    assert lilian._on_battle_end(_Win(), img) is False
    assert away_calls == ["战后"]
    away_calls.clear()
    monkeypatch.setattr(lilian.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    assert lilian._on_battle_end(_Win(), img) is True
    assert away_calls == []
    monkeypatch.setattr(lilian, "_handle_strip_away", real_handle_strip_away)
    # 条状区暂离：检测→队伍信息检查→组号切 Tab 归队→等标记清除。
    # 多个暂离命中（expect_max=命中数-点击数）、非组号只检查不切 Tab、
    # 战斗中跳过、等待循环标记数下降即返回。
    monkeypatch.setattr(lilian, "is_in_battle_frame", lambda f: False)
    hits = [(1.0, 660, 123), (1.0, 732, 123)]
    monkeypatch.setattr(lilian.team, "scan_strip_zanli", lambda f: hits)
    scans = []
    monkeypatch.setattr(
        lilian.team, "scan_away_members",
        lambda w: scans.append(1)
        or (True, [(1, "甲", "女人")], "暂离成员: 第 2 名「甲」(女人)"))
    monkeypatch.setattr(lilian.tab_group, "active", lambda: True)
    monkeypatch.setattr(lilian.tab_group, "pass_active", False)
    monkeypatch.setattr(lilian.tab_group, "member_strip_rejoin_pass",
                        lambda w: (2, "已点击 2 名队员条状区归队"))
    monkeypatch.setattr(lilian.tab_group, "ensure_leader_tab",
                        lambda w: True)
    waits = []
    real_wait_away_cleared = lilian._wait_strip_away_cleared
    monkeypatch.setattr(
        lilian, "_wait_strip_away_cleared",
        lambda w, emax: waits.append(emax)
        or (True, "条状区暂离标记已清除（剩余 0 处）"))
    detected, _info = lilian._handle_strip_away(_ImgWin(), stage="领取前")
    assert detected is True
    assert scans == [1] and waits == [0]
    # 非组号：检查队伍信息但不切 Tab 归队
    monkeypatch.setattr(lilian.tab_group, "active", lambda: False)
    waits.clear()
    detected2, _info2 = lilian._handle_strip_away(_ImgWin())
    assert detected2 is True and waits == []
    # 战斗中不检查
    monkeypatch.setattr(lilian, "is_in_battle_frame", lambda f: True)
    scans.clear()
    detected3, _info3 = lilian._handle_strip_away(_ImgWin())
    assert detected3 is False and scans == []
    # 等待循环：暂离标记 2→1→0 即返回
    monkeypatch.setattr(lilian, "is_in_battle_frame", lambda f: False)
    counts = [2, 1]
    monkeypatch.setattr(
        lilian.team, "scan_strip_zanli",
        lambda f: ([(1.0, 660, 123)] * counts.pop(0)) if counts else [])
    monkeypatch.setattr(lilian, "STRIP_AWAY_POLL_INTERVAL", 0.0)
    monkeypatch.setattr(lilian, "_wait_strip_away_cleared",
                        real_wait_away_cleared)
    ok, _winfo = lilian._wait_strip_away_cleared(_ImgWin(), 0, timeout=5.0)
    assert ok is True
    # 模块常量开关关闭：阿三历练队长侧条状区归队跳过
    monkeypatch.setattr(lilian.team, "STRIP_REJOIN_ENABLED", False)
    detected_s, info_s = lilian._handle_strip_away(_ImgWin())
    assert detected_s is False and "开关" in info_s


def test_claim_map_navigation_and_wuyi_use_donghai_spots(monkeypatch):
    """领取点导航走东海渔村 (136,15) 小地图坐标；已在领取点附近按钮可见
    免寻路；自动巫医走东海渔村 (150,9)（共享 wuyi_flow 参数化）。"""
    calls = []
    monkeypatch.setattr(
        lilian.claim_flow, "open_claim_map",
        lambda w, pos, **kw: calls.append((pos, kw)) or (True, "ok"))
    ok, _info = lilian._open_claim_map(_Win(), ("长安城", 1, 1))
    assert ok is True
    assert calls[0][0] == ("长安城", 1, 1)
    assert calls[0][1]["map_name"] == "东海渔村"
    assert calls[0][1]["map_coord"] == (136, 15)
    assert calls[0][1]["map_pos"] == lilian.DONGHAI_MAP_POS
    # 已在领取点附近且按钮可见：不导航
    walk_calls = []
    monkeypatch.setattr(lilian, "is_in_battle", lambda w: False)
    monkeypatch.setattr(lilian.game_map, "match_frame_np",
                        lambda frame, icon, **k: (600, 400))
    monkeypatch.setattr(lilian.game_map, "read_map_position",
                        lambda w, img=None: ("东海渔村", 136, 15))
    monkeypatch.setattr(lilian, "_open_claim_map",
                        lambda w, pos=None:
                        walk_calls.append(pos) or (True, "ok"))
    ok, info = lilian._walk_to_claim_spot(_ImgWin())
    assert ok is True and "领取点附近" in info and walk_calls == []
    # 在其他地图：开图导航到领取点（关闭地图后按到达处理）
    monkeypatch.setattr(lilian.game_map, "match_frame_np",
                        lambda frame, icon, **k: None)
    monkeypatch.setattr(lilian.game_map, "read_map_position",
                        lambda w, img=None: ("长安城", 1, 1))
    monkeypatch.setattr(lilian, "_close_claim_map_before_arrival",
                        lambda w: True)
    ok, _info = lilian._walk_to_claim_spot(_ImgWin())
    assert ok is True and walk_calls == [("长安城", 1, 1)]
    # 自动巫医：传东海渔村 (150,9) 给共享 wuyi_flow；组号成功后跑队员 pass
    healed = []
    monkeypatch.setattr(
        lilian.wuyi_flow, "heal",
        lambda win, **kw: healed.append(kw) or (True, "巫医医治完成"))
    monkeypatch.setattr(lilian.tab_group, "active", lambda: True)
    passes = []
    monkeypatch.setattr(lilian.tab_group, "member_wuyi_pass",
                        lambda win: passes.append(win))
    assert lilian._auto_wuyi("W")[0] is True
    assert healed == [{"prefix": "[阿三历练]", "map_name": "东海渔村",
                       "spot": (150, 9)}]
    assert passes == ["W"]


def test_recover_battle_failure_walks_back_and_reclaims(monkeypatch):
    """战斗失败恢复：队长走回东海渔村领取点直接重新领取；
    任务已消失按本轮完成；非队长转保持模式 + 自动归队。"""
    walks = []
    monkeypatch.setattr(
        lilian, "_walk_to_claim_spot",
        lambda w, just_returned=False:
        walks.append(just_returned) or (True, "已到达领取点"))
    monkeypatch.setattr(lilian.task_tracker, "has_task",
                        lambda w, title, fallbacks: True)
    status, _info = lilian._recover_battle_failure(_Win(), check_team=False)
    assert status == "reclaim"
    assert walks == [False]
    assert lilian._reclaim_after_failure is True
    assert lilian._task_gone_last_round is True
    assert lilian._returned_last_round is True
    # 任务已消失（如胜利后死亡）：按本轮完成
    monkeypatch.setattr(lilian, "_reclaim_after_failure", False)
    monkeypatch.setattr(lilian, "_task_gone_last_round", False)
    monkeypatch.setattr(lilian.task_tracker, "has_task",
                        lambda w, title, fallbacks: False)
    status, _info = lilian._recover_battle_failure(_Win(), check_team=False)
    assert status == "completed"
    assert lilian._reclaim_after_failure is False
    # 非队长：保持模式 + 自动归队，不走路
    kept = []
    monkeypatch.setattr(
        lilian, "_check_team_with_retry",
        lambda w, **k: ("not_leader", "未组队"))
    monkeypatch.setattr(lilian.team, "is_definitive_not_leader",
                        lambda info: True)
    monkeypatch.setattr(lilian, "_keep_alive",
                        lambda w, info: kept.append(info))
    status, _info = lilian._recover_battle_failure(_Win(), check_team=True)
    assert status == "failed"
    assert kept == ["未组队"]
    assert len(walks) == 2
