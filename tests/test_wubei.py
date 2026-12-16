"""wubei.py：黄袍怪多杀任务战斗结束后的追踪链接重点点击。

点击位置回归 2026-11-03：旧实现点 OCR 文本矩形中心——整行
「前往平顶山消灭黄袍怪」矩形中心 (99,261) 落在可点击链接「平顶山」
右缘外（同帧对比 follow 路径 green_text_center 点 (76,268)），偏 23px
点到非链接文字偶现点击无反应。修正后点下划线中心（链接专属标记）。
"""
import numpy as np
import pytest

from src.device import demon_task
from src.tasks import wubei


@pytest.fixture(autouse=True)
def _reset_claim_walk_state(monkeypatch):
    """小地图走位/任务筛选状态跨用例隔离。"""
    monkeypatch.setattr(wubei, "_arrive_by_walk", False)
    monkeypatch.setattr(wubei, "_claim_task_filter_on", None)
    monkeypatch.setattr(wubei, "_claim_map_kept_open", False)
    monkeypatch.setattr(wubei, "_claim_arrive_dialog_frame", None)
    monkeypatch.setattr(wubei.claim_flow, "_OPEN_CLAIM_FROM_MAP", None)
    # 默认追踪面板不在场：_FakeWin 的 60x60 帧小于标题条模板，真实
    # panel_visible 会触发 cv2 尺寸断言且随 3s 全帧限频在用例间抖动。
    # 需要面板在场的用例自行 patch 为 True（后者覆盖本夹具）。
    monkeypatch.setattr(wubei.task_tracker, "panel_visible",
                        lambda **k: False)


# ---- 巫医链：轮询点击时间戳立即返回 / 超时兜底（2026-11-04 对齐修罗） ----

import pytest
from PIL import Image

DIALOG_ITEMS = [("我是超级巫医，可以帮你医治召唤兽",
                 (400, 300, 900, 600), 0.96)]
NPC_PT = (661, 187)
OPTION_PT = (534, 399)


class _FakeClock:
    """可控时钟：sleep 推进虚拟时间，time 返回虚拟时间。"""

    def __init__(self):
        self.t = 1000.0  # 真实时间戳语义（>0：区分 last_wuyi_option_at=0）

    def time(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


class _FakeWin:
    def capture(self, force_activate=False):
        return Image.new("RGB", (60, 60))


@pytest.fixture
def wuyi_chain(monkeypatch):
    """装配 wubei._run_wuyi_chain 外部依赖：NPC 立即可见、超时缩短为 1s。"""
    clock = _FakeClock()
    clicks = []
    monkeypatch.setattr(wubei, "time", clock)
    monkeypatch.setattr(wubei, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wubei, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(wubei, "move_away", lambda win: None)
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(wubei.game_map, "read_map_position",
                        lambda win: (wubei.BAOXIANGGUO, *wubei.WUYI_SPOT))
    monkeypatch.setattr(wubei.game_map, "find_template",
                        lambda win, icon, *a, **k: NPC_PT)
    monkeypatch.setattr(wubei.game_map, "ocr_regions",
                        lambda img, regions: (list(DIALOG_ITEMS), None))
    monkeypatch.setattr(wubei, "find_wuyi_option",
                        lambda items, img_np: OPTION_PT)
    monkeypatch.setattr(wubei, "WUYI_HANDLE_TIMEOUT", 1.0)  # 单轮即超时
    monkeypatch.setattr(wubei.battle, "last_wuyi_option_at", 0)
    monkeypatch.setattr(wubei.battle, "last_wuyi_option_pos", None)
    monkeypatch.setattr(wubei.battle, "_wuyi_pos_by_key", {})  # 分键缓存隔离
    return {"clock": clock, "clicks": clicks}


# ---- 黄袍怪多杀：重点链接后队员回血回蓝 pass（组号专用，2026-11-06） ----

HPG_ITEMS = [("前往平顶山消灭黄袍怪", [14, 249, 185, 269], 0.99)]
HPG_FRAME = np.zeros((831, 1378, 3), dtype=np.uint8)


def _hpg_env(monkeypatch):
    """装配 _handle_huangpaoguai 外部依赖：虚拟时钟、链接点击恒成功、
    pass 调用记录、战斗共享标志恒 False（战斗结束沿由 _hpg_was_in_battle
    直置模拟）。"""
    clock = _FakeClock()
    passes = []
    monkeypatch.setattr(wubei, "time", clock)
    monkeypatch.setattr(wubei, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(wubei, "_click_track_link", lambda *a, **k: True)
    monkeypatch.setattr(wubei, "_maybe_tab_bars_pass", lambda win: passes.append(1))
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    wubei._reset_huangpaoguai_state()
    return clock, passes


# ---- 显形镜：配额耗尽后「进度流程进行中」冻结替换计时（2026-11-10） ----

def test_xj_dialog_present_short_keyword():
    """长句 OCR 截断时短关键词兜底命中白龙马对话框（2026-11-10 两轮漏判）；
    金兜洞显形对话「那妖怪已经显形了…」同样视为命中（2026-12-16）。"""
    truncated = [("一阵光芒闪过，白龙马出现", (400, 300, 900, 340), 0.9)]
    assert wubei._xj_dialog_present(truncated) is True
    reveal = [("那妖怪已经显形了，查看任务栏提示，速速前去，与同伴们一起消灭它吧！",
               (437, 383, 927, 402), 0.95)]
    assert wubei._xj_dialog_present(reveal) is True
    unrelated = [("阴都大帝：尔等何人", (400, 300, 900, 340), 0.9)]
    assert wubei._xj_dialog_present(unrelated) is False


# ---- 显形镜：到达锚点/地图门/翻侧上限（2026-11-11 半路用镜修复） ----


def _patch_xj_follow_arrival_env(monkeypatch, engine_result):
    """装配显形镜自动寻路到达→统一引擎调用环境。

    engine_result = (ok, info, hit, confirmed_fight_flags=(confirmed, fight))。
    返回 (used, calls)：用镜点击记录、统一引擎调用 kwargs 记录。
    """
    monkeypatch.setattr(wubei, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(wubei, "_xj_pos", lambda win, items: ("平顶山", 187, 27))
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    used, calls = [], []

    def fake_use(win, items, img_np):
        used.append(1)
        return True

    def fake_engine(win, **kwargs):
        calls.append(kwargs)
        ok, info, hit, confirmed, fight = engine_result
        wubei._manual_xj_spot_confirmed = confirmed
        wubei._fight_via_kanda = fight
        return ok, info, hit

    monkeypatch.setattr(wubei, "_click_xianxingjing_use", fake_use)
    monkeypatch.setattr(wubei, "_wait_xj_use_dialog",
                        lambda win, timeout=None: True)
    monkeypatch.setattr(wubei, "_xj_spot_fight", fake_engine)
    monkeypatch.setattr(wubei, "_xj_phase", 0)
    monkeypatch.setattr(wubei, "_xj_stable", wubei.XIANXINGJING_ARRIVE_POLLS - 1)
    monkeypatch.setattr(wubei, "_xj_anchor", ("平顶山", 187, 27))
    monkeypatch.setattr(wubei, "_xj_last_pos", ("平顶山", 187, 27))
    monkeypatch.setattr(wubei, "_xj_use_count", 0)
    monkeypatch.setattr(wubei, "_xj_need_move", False)
    monkeypatch.setattr(wubei, "_xj_move_stuck", 0)
    monkeypatch.setattr(wubei, "_xj_walk_side", None)
    monkeypatch.setattr(wubei, "_xj_missing", 0)
    monkeypatch.setattr(wubei, "_xj_veto_click_at", 0.0)
    monkeypatch.setattr(wubei, "_xj_flip_count", 0)
    monkeypatch.setattr(wubei, "_xj_quota_exhausted_at", 0.0)
    monkeypatch.setattr(wubei, "_xj_warned", False)
    monkeypatch.setattr(wubei, "_xj_wrong_dialog_clicked_at", 0.0)
    monkeypatch.setattr(wubei, "_manual_xj_spot_confirmed", False)
    monkeypatch.setattr(wubei, "_fight_via_kanda", False)
    return used, calls


_XJ_ARRIVAL_ITEMS = [("前往平顶山、平顶山处使用", (40, 260, 200, 280), 0.99),
                     ("显形镜查探。", (40, 276, 140, 292), 0.99)]


def test_xj_follow_arrival_calls_unified_engine(monkeypatch):
    """自动寻路到达 A/B 用镜后，同步调用与手动寻路共用的统一引擎
    （_xj_spot_fight：先找模板→走开重扫→Alt+A→OCR 白龙马→开打），
    参数与手动腿一致（白龙马文案判定 + 目标名「白龙马」+ 落点坐标）。"""
    used, calls = _patch_xj_follow_arrival_env(
        monkeypatch, (True, "战斗已结束（手动寻路回合）", (500, 300),
                      True, True))
    # 用镜后先等显形/剧情对话框出现，再进统一引擎（防首帧无对话框误点
    # 常驻 NPC 任务牌，2026-12-16 12:45/12:50/12:55）
    monkeypatch.setattr(wubei, "_wait_xj_use_dialog",
                        lambda win, timeout=None: calls.append({"wait": True})
                        or True)
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    with pytest.raises(wubei._XianxingEngineDone) as ei:
        wubei._handle_xianxingjing_track(object(), _XJ_ARRIVAL_ITEMS, img)
    assert ei.value.ok is True and "战斗已结束" in ei.value.info
    assert used == [1] and wubei._xj_use_count == 1
    assert calls[0] == {"wait": True}
    kw = calls[1]
    assert kw["log_tag"] == "[五倍]"
    assert kw["expect_bailongma"] is True
    assert kw["target_names"] == ("白龙马",)
    assert kw["target_map"] == "平顶山"
    assert kw["target_coord"] == (187, 27)
    assert kw["wait"] == (wubei.MANUAL_TEMPLATE_WAIT
                          + wubei.MANUAL_XJ_USE_WAIT)


def test_xj_follow_confirmed_failure_replaces_task(monkeypatch):
    """本处已确认白龙马目标但统一引擎未完成（模板/名字/开打失败）：
    与手动同语义不再换另一处用镜，直接替换任务。"""
    _patch_xj_follow_arrival_env(
        monkeypatch, (False, "到达后未出现白龙马任务模板/开打对话", None,
                      True, False))
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    with pytest.raises(wubei.ReplaceTaskError) as ei:
        wubei._handle_xianxingjing_track(object(), _XJ_ARRIVAL_ITEMS, img)
    assert "已确认白龙马目标" in str(ei.value)
    assert wubei._xj_need_replace is True


# ---- 显形镜：无本买卖对话框（用镜前后均点「偶然路过」关闭，2026-11-12） ----

def _patch_xj_wuben_env(monkeypatch):
    """装配无本买卖对话框环境（共享选项点击路径的依赖一并替换）。"""
    from src.device import dialog_common
    clicks, logs = [], []
    monkeypatch.setattr(wubei, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(wubei, "log",
                        lambda msg, level="INFO": logs.append(msg))
    monkeypatch.setattr(dialog_common, "log",
                        lambda msg, level="INFO": logs.append(msg))
    monkeypatch.setattr(dialog_common, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(dialog_common, "move_away", lambda win: None)
    monkeypatch.setattr(dialog_common.app_utils, "fixed_pos_set",
                        lambda *a, **k: None)
    monkeypatch.setattr(wubei, "_xj_block_clicked_at", 0.0)
    return clicks, logs


def _wuben_items():
    return [("无本的买卖最好做", (400, 260, 900, 290), 0.95),
            ("偶然路过", (430, 300, 560, 330), 0.95)]


# ---- 领取点到达判据地图名门控（2026-11-11 用户规则：五倍必须宝象国） ----


def _manual_rec(kind, map_name="平顶山", a=(187, 27), b=(269, 28),
                max_rounds=None):
    if max_rounds is None:
        max_rounds = 1 if kind == "kill" else (5 if kind == "huangpao"
                                               else None)
    return {"task": "测试任务", "kind": kind, "map": map_name,
            "coords": [c for c in (a, b) if c],
            "coord_a": a, "coord_b": b,
            "max_rounds": max_rounds,
            "reclaim": kind == "reclaim",
            "reclaim_reason": "测试需重领" if kind == "reclaim" else "",
            "target": "目标", "item": None, "item_icon": None}


def test_manual_nav_round_huangpao_multi(monkeypatch):
    """黄袍 5 杀：首杀寻路，之后复用命中模板直接再杀，不重新寻路。

    两场战斗之间（结算界面恢复后的间隙）须补调组号队员血蓝 pass
    （用户 2026-11-24：多杀期间队员得不到回血回蓝检查）。
    """
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "_manual_close_task_panel", lambda w: True)
    monkeypatch.setattr(wubei, "time", _FakeClock())
    rec = _manual_rec("huangpao", "平顶山", (302, 22), None,
                      max_rounds=5)
    nav, pref, bars = [], [], []
    monkeypatch.setattr(wubei, "_manual_navigate",
                        lambda w, m, c: nav.append((m, c)) or (True, "ok"))
    monkeypatch.setattr(wubei, "_maybe_tab_bars_pass",
                        lambda w: bars.append(1))

    def fake_fight(w, preferred_pt=None, wait=None, **k):
        pref.append(preferred_pt)
        return True, "结束", (321, 222)

    monkeypatch.setattr(wubei, "_manual_template_fight", fake_fight)

    def no_final_read(w):
        raise AssertionError("黄袍 5 杀打满后不应再读任务栏确认")

    monkeypatch.setattr(wubei, "_manual_read_task_after_battle",
                        no_final_read)
    ok, info = wubei._manual_nav_round(
        _FakeWin(), pre_result={"recognition": rec})
    assert ok is True and "5 次战斗" in info and "直接返程" in info
    assert nav == [("平顶山", (302, 22))]  # 只在首杀寻路
    # 首杀全量搜索；之后复用首杀命中的模板点
    assert pref == [None, (321, 222), (321, 222), (321, 222), (321, 222)]
    # 第 2~5 场开打前各补调一次（共 4 次）；首杀由寻路 on_walk_start 触发
    assert bars == [1, 1, 1, 1]


def _xj_manual_dialog_env(monkeypatch, items, tpl_pts=None):
    """装配 _manual_template_fight 显形镜腿的对话框场景（虚拟时钟）。"""
    clock = _FakeClock()
    monkeypatch.setattr(wubei, "time", clock)
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wubei, "dialog_frame_score", lambda img: 0.99)
    monkeypatch.setattr(wubei.game_map, "ocr_region",
                        lambda img, region: (list(items), None))
    monkeypatch.setattr(wubei.game_map, "match_frame_all",
                        lambda *a, **k: list(tpl_pts or []))
    monkeypatch.setattr(wubei.world_target, "find_named_points",
                        lambda *a, **k: [])
    monkeypatch.setattr(wubei, "_manual_xj_spot_confirmed", False)
    clicks = []
    monkeypatch.setattr(wubei, "_click_screen_center",
                        lambda win, times=1, prefix="": clicks.append(times))
    monkeypatch.setattr(wubei, "dc_last_center_click_at", lambda: 0.0)
    return clock, clicks


def test_manual_template_fight_dialog_dismissed_before_template(monkeypatch):
    """用户 2026-12-16：命中白龙马/显形对话框先点屏幕中间 dismiss 对话框，
    再识别任务模板和后续逻辑（旧序「对话框在场先找模板」已废弃）。"""
    items = [("那妖怪已经显形了，查看任务栏提示，速速前去，与同伴们一起消灭它吧！",
              [430, 520, 950, 560], 0.95)]
    clock, clicks = _xj_manual_dialog_env(monkeypatch, items)
    state = {"dialog": True}

    def _center(win, times=1, prefix=""):
        clicks.append(times)
        state["dialog"] = False  # 点屏关闭对话框

    monkeypatch.setattr(wubei, "_click_screen_center", _center)
    monkeypatch.setattr(wubei, "dialog_frame_score",
                        lambda img: 0.99 if state["dialog"] else 0.0)
    scans = []

    def _match(bgr, icon, threshold=0.8):
        scans.append(state["dialog"])
        return [(0.95, 500, 300)] if not state["dialog"] else []

    monkeypatch.setattr(wubei.game_map, "match_frame_all", _match)
    tried = []

    def fake_try(win, pts, preferred_pt=None, source="任务模板", window=None,
                 budget=None):
        tried.append(list(pts))
        return True, "战斗已结束（手动寻路回合）", (500, 300)

    monkeypatch.setattr(wubei, "_manual_try_task_points", fake_try)
    ok, info, hit = wubei._manual_template_fight(
        _FakeWin(), expect_bailongma=True, wait=1.0)
    assert ok is True and hit == (500, 300)
    assert clicks == [1]                    # 先点屏关闭对话框
    assert scans and scans[0] is False      # 对话框关闭后才扫模板
    assert tried == [[(0.95, 500, 300)]]
    assert wubei._manual_xj_spot_confirmed is True


def test_manual_template_fight_multi_template_prefers_target_name(monkeypatch):
    """多个「任务」模板候选（常驻 NPC 独角兕 + 显形目标白龙马）：
    按黄字目标名位置排序，离目标名最近的候选先点（2026-12-16 金兜洞）。"""
    clock, clicks = _xj_manual_dialog_env(monkeypatch, [])
    monkeypatch.setattr(wubei, "dialog_frame_score", lambda img: 0.0)
    pts = [(0.973, 1016, 185), (0.968, 866, 265)]
    monkeypatch.setattr(wubei.game_map, "match_frame_all",
                        lambda *a, **k: list(pts))
    monkeypatch.setattr(wubei.world_target, "find_named_points",
                        lambda img, names, **k: [("白龙马", (850, 345))])
    tried = []

    def fake_try(win, pts2, preferred_pt=None, source="任务模板", window=None,
                 budget=None):
        tried.append(list(pts2))
        return True, "战斗已结束（手动寻路回合）", (pts2[0][1], pts2[0][2])

    monkeypatch.setattr(wubei, "_manual_try_task_points", fake_try)
    ok, info, hit = wubei._manual_template_fight(
        _FakeWin(), expect_bailongma=True, target_names=("白龙马",), wait=1.0)
    assert ok is True and hit == (866, 265)      # 白龙马任务牌先点
    assert tried[0][0] == (0.968, 866, 265)
    # 目标名未识别：保持分数顺序（误点对话框由候选循环关闭后换下一候选）
    monkeypatch.setattr(wubei.world_target, "find_named_points",
                        lambda *a, **k: [])
    ok, info, hit = wubei._manual_template_fight(
        _FakeWin(), expect_bailongma=True, target_names=("白龙马",), wait=1.0)
    assert ok is True and hit == (1016, 185)


def _step_aside_env(monkeypatch, pos, after_pos, tpl_pts=(), named=(),
                    anchor=None):
    """装配 _manual_step_aside_rescan：人物在目标旁、地图轻推成功。

    anchor：角色名标签屏幕位置 (x, y)，用于地图边判定（默认读不到）。
    """
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wubei, "dialog_frame_score", lambda img: 0.0)
    monkeypatch.setattr(wubei.game_map, "read_map_position",
                        lambda w, img=None: pos)
    monkeypatch.setattr(wubei.world_target, "player_anchor",
                        lambda w, img=None: anchor)
    monkeypatch.setattr(wubei.map_nav, "special_map_entry", lambda name: None)
    moved = []

    def _nav(w, name, x, y, log_fn=None, trusted=False):
        moved.append((name, x, y))
        return True, "ok", (1, 1)

    monkeypatch.setattr(wubei.map_nav, "start_navigation", _nav)
    monkeypatch.setattr(wubei.game_map, "close_maps",
                        lambda w, quiet=False: None)
    monkeypatch.setattr(wubei, "_manual_wait_step_movement",
                        lambda w, start: ("settled", after_pos))
    monkeypatch.setattr(wubei.game_map, "match_frame_all",
                        lambda *a, **k: list(tpl_pts))
    monkeypatch.setattr(wubei.world_target, "find_named_points",
                        lambda img, names, **k: list(named))
    tried = []

    def _try(win, pts, preferred_pt=None, source="任务模板", window=None,
             budget=None):
        tried.append((list(pts), source))
        return True, "战斗已结束（手动寻路回合）", (pts[0][1], pts[0][2])

    monkeypatch.setattr(wubei, "_manual_try_task_points", _try)
    return moved, tried


def _manual_alt_ocr_env(monkeypatch, points):
    """装配 _manual_template_fight 的「模板→Alt+A→名字 OCR」兜底场景。"""
    clock = _FakeClock()
    monkeypatch.setattr(wubei, "time", clock)
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    state = {"battle": False}

    def _is_battle(img):
        return state["battle"]

    monkeypatch.setattr(wubei, "is_in_battle_frame", _is_battle)
    monkeypatch.setattr(wubei, "dialog_frame_score", lambda img: 0.0)
    monkeypatch.setattr(wubei.game_map, "match_frame_all",
                        lambda *a, **k: [])
    monkeypatch.setattr(wubei.game_map, "ocr_region",
                        lambda img, region: ([], None))
    monkeypatch.setattr(wubei, "_manual_close_block_dialog",
                        lambda *a, **k: False)
    monkeypatch.setattr(wubei, "_xj_fight_dialog_open",
                        lambda items, img_np=None: False)
    hotkeys = []
    monkeypatch.setattr(wubei.app_utils, "press_alt_hotkey",
                        lambda win, key, label, prefix="": (
                            hotkeys.append(key) or (True, "alt")))
    clicked = []
    point_values = set(points.values())

    def _click(win, x, y, **k):
        clicked.append((x, y))
        if (x, y) in point_values:
            state["battle"] = True  # 点中名字后进入战斗

    monkeypatch.setattr(wubei, "human_click", _click)
    monkeypatch.setattr(wubei, "move_away", lambda win: None)
    monkeypatch.setattr(wubei, "_manual_wait_battle_end",
                        lambda win: (True, "战斗已结束（手动寻路回合）"))
    named = []

    def _named(img, names, **k):
        named.append(list(names))
        return [(t, pt) for t, pt in points.items()]

    monkeypatch.setattr(wubei.world_target, "find_named_points", _named)
    # 走开重扫单独用例覆盖；本环境保持「模板→Alt+A→名字 OCR」原链路
    monkeypatch.setattr(wubei, "_manual_step_aside_rescan",
                        lambda *a, **k: (False, "", None))
    return state, hotkeys, clicked, named


def test_xj_fight_dialog_open_requires_green_option():
    """显形对话正文含「消灭它」不是开打对话框（2026-12-16 12:50 金兜洞
    B 处误判：白色正文被当开打框→置目标已确认→替换任务）；必须是对话
    框区的绿字选项行才算打开。"""
    reveal = [("那妖怪已经显形了，查看任务栏提示，速速前去，与同伴们一起消灭它吧！",
               (437, 383, 927, 402), 0.95)]
    white = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert wubei._xj_fight_dialog_open(reveal, white) is False
    assert wubei._xj_fight_dialog_open(reveal, None) is False
    green = np.zeros((831, 1378, 3), dtype=np.uint8)
    rect = (700, 500, 860, 530)
    green[rect[1]:rect[3], rect[0]:rect[2]] = (0, 200, 0)  # RGB 绿
    assert wubei._xj_fight_dialog_open(
        [("证明实力", rect, 0.95)], green) is True


def test_manual_try_task_points_closes_wrong_dialog_then_next(monkeypatch):
    """第一个任务模板候选点开未登记 NPC 对话框（无选项）：点屏关闭后
    继续点第二个候选并开打（2026-12-16 两个任务模板只点了第一个的修复）。"""
    clock = _FakeClock()
    monkeypatch.setattr(wubei, "time", clock)
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "_manual_phase", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "move_away", lambda win: None)
    monkeypatch.setattr(wubei, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wubei, "dc_last_center_click_at", lambda: 0.0)
    monkeypatch.setattr(wubei, "_manual_xj_spot_confirmed", False)
    monkeypatch.setattr(wubei, "_fight_via_kanda", False)
    state = {"phase": "idle"}
    clicks = []

    def _click(win, x, y, **k):
        clicks.append((x, y))
        state["phase"] = "dialog1" if (x, y) == (500, 300) else "fight"

    monkeypatch.setattr(wubei, "human_click", _click)
    centers = []

    def _center(win, times=1, prefix=""):
        centers.append(times)
        state["phase"] = "idle"  # 点屏关闭误点对话框

    monkeypatch.setattr(wubei, "_click_screen_center", _center)
    white = np.zeros((831, 1378, 3), dtype=np.uint8)
    story = [("独角兕：少侠可有要事？", (500, 400, 800, 430), 0.95)]
    monkeypatch.setattr(wubei.game_map, "ocr_region",
                        lambda img, region: (story if state["phase"] == "dialog1"
                                             else [], white))
    monkeypatch.setattr(wubei, "_xj_fight_dialog_open",
                        lambda items, img_np=None: state["phase"] == "fight")
    monkeypatch.setattr(wubei, "dialog_frame_score",
                        lambda img: 0.99 if state["phase"] == "dialog1" else 0.0)
    monkeypatch.setattr(wubei, "_handle_fight_dialog",
                        lambda w, it, np_: True)
    monkeypatch.setattr(wubei, "_manual_wait_battle_start", lambda w: True)
    monkeypatch.setattr(wubei, "_manual_wait_battle_end",
                        lambda w: (True, "战斗已结束（手动寻路回合）"))
    ok, info, hit = wubei._manual_try_task_points(
        _FakeWin(), [(0.973, 500, 300), (0.968, 600, 400)])
    assert ok is True and hit == (600, 400)
    assert clicks == [(500, 300), (600, 400)]   # 第二个候选被点击
    assert centers == [1]                       # 误点对话框先点屏关闭
    assert wubei._manual_xj_spot_confirmed is True
    assert wubei._fight_via_kanda is True


def test_manual_close_wrong_candidate_dialog_paths(monkeypatch):
    """未登记 NPC 对话框关闭：未知绿字选项不盲点（防误接其他任务）；
    无选项剧情框点屏幕中间并等对话框消失；已知关闭选项直接点选项。"""
    clock = _FakeClock()
    monkeypatch.setattr(wubei, "time", clock)
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "_manual_phase", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "dc_last_center_click_at", lambda: 0.0)
    green = np.zeros((831, 1378, 3), dtype=np.uint8)
    rect = (700, 480, 820, 510)
    green[rect[1]:rect[3], rect[0]:rect[2]] = (0, 200, 0)  # RGB 绿
    clicks = []
    monkeypatch.setattr(wubei, "human_click",
                        lambda w, x, y, **k: clicks.append((x, y)))
    unknown = [("领取任务", rect, 0.95)]
    assert wubei._manual_close_wrong_candidate_dialog(
        _FakeWin(), unknown, green) is False
    assert clicks == []
    monkeypatch.setattr(wubei, "_wait_dialog_gone",
                        lambda win, timeout=1.5: True)
    close_opt = [("离开", rect, 0.95)]
    assert wubei._manual_close_wrong_candidate_dialog(
        _FakeWin(), close_opt, green) is True
    assert len(clicks) == 1
    white = np.zeros((831, 1378, 3), dtype=np.uint8)
    centers = []
    monkeypatch.setattr(wubei, "_click_screen_center",
                        lambda win, times=1, prefix="": centers.append(times))
    story = [("独角兕：少侠可有要事？", (500, 400, 800, 430), 0.95)]
    assert wubei._manual_close_wrong_candidate_dialog(
        _FakeWin(), story, white) is True
    assert centers == [1]


# ---- 入口等待：自动对话框轮询 + 任务勾选走位驻足规则
# （2026-11-16 实机 18:32：黄字「降魔侍卫」走位终点 ≈86,86 不在落点
#  盒内，坐标门控不通过；自动对话框已在场仍空等入口窗口 8s）

def _entry_wait_env(monkeypatch, positions, dialog_score=0.0):
    """装配 _wait_claim_entry：领取按钮每轮命中、位置按序列返回、无战斗。"""
    clock = _FakeClock()
    monkeypatch.setattr(wubei, "time", clock)
    monkeypatch.setattr(wubei, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wubei, "dialog_frame_score", lambda img: dialog_score)
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(
        wubei.game_map, "match_frame_multi",
        lambda frame, icons: {wubei.LINGQU_ICON: (818, 358),
                              wubei.XIANGMOSHIWEI_ICON: None})
    state = {"i": 0}

    def fake_read(win, img=None):
        i = min(state["i"], len(positions) - 1)
        state["i"] += 1
        return positions[i]

    monkeypatch.setattr(wubei.game_map, "read_map_position", fake_read)
    return state


# ---- 战斗失败重新领取（用户 2026-11-14：五倍不取消任务，直接重领） ----


def test_recover_battle_failure_lunhuisi_walks_not_talisman(monkeypatch):
    """落轮回司：回城符只有任务完成才能用（战斗失败/死亡不可用，用户
    2026-11-26 确认），一律走世界地图/小地图寻路回宝象国。"""
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "time", _FakeClock())
    monkeypatch.setattr(wubei.game_map, "read_map_position",
                        lambda w, img=None: ("轮回司", 38, 20))
    calls = []
    monkeypatch.setattr(
        wubei, "_return_to_npc",
        lambda w: (_ for _ in ()).throw(
            AssertionError("战斗失败不得使用回城符")))
    monkeypatch.setattr(
        wubei, "_walk_to_claim_spot",
        lambda w, **k: calls.append("walk") or (True, "已到达领取点"))
    monkeypatch.setattr(wubei, "_team_checked", True)
    monkeypatch.setattr(wubei, "_battle_recovery_pending", True)
    monkeypatch.setattr(wubei, "_rejoin_deferred", False)
    status, _info = wubei._recover_battle_failure(_FakeWin(), False)
    assert status == "reclaim" and calls == ["walk"]
    assert wubei._battle_recovery_pending is False
    assert wubei._rejoin_deferred is True


# ---- 暂离超时自动请离设置注入（与修罗同款，2026-11-15） ----


# ---- claim_flow 批次 2 包装接线与到达判据（2026-11-18）----


# ---- 领取前后对话框清障与同文案任务受理（2026-11-22 实机 18:38 用户实报）----

def _claim_guard_env(monkeypatch, dialog_scores, claim_option=None,
                     green_rows=False):
    """装配 _claim_start_dialog_guard：对话框模板按序列返回、记录点击。"""
    seq = list(dialog_scores)

    def fake_score(img):
        return seq.pop(0) if len(seq) > 1 else seq[0]

    monkeypatch.setattr(wubei, "dialog_frame_score", fake_score)
    region_items = ([("未知选项", (500, 400, 900, 430), 0.9)]
                    if green_rows else [])
    monkeypatch.setattr(wubei.game_map, "ocr_region",
                        lambda img, region: (list(region_items),
                                             np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(wubei, "_find_claim_option",
                        lambda items, img_np: claim_option)
    monkeypatch.setattr(wubei, "green_option_row_present",
                        lambda img_np, items: green_rows)
    clicks = []
    monkeypatch.setattr(wubei, "human_click",
                        lambda w, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(wubei, "move_away", lambda w: None)
    monkeypatch.setattr(wubei.game_map, "read_map_position",
                        lambda w, img=None: ("宝象国", 90, 84))
    monkeypatch.setattr(wubei.time, "sleep", lambda s: None)
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    return clicks


def test_claim_start_guard_does_not_click_unknown_green_options(monkeypatch):
    """无领取选项但含未知绿字选项的对话框：不点屏（防误选未知选项）。"""
    clicks = _claim_guard_env(monkeypatch, [0.99], green_rows=True)
    img = np.zeros((831, 1378, 3), np.uint8)
    seen, had = wubei._claim_start_dialog_guard(_FakeWin(), img)
    assert seen is None and had is True
    assert clicks == []


def _claim_task_same_task_env(monkeypatch, *, option_still, dialog_score=0.99,
                              pos=("宝象国", 94, 84)):
    """装配 _claim_task 替换领取校验循环：入口成功、选项已点、签名不变。"""
    clock = _FakeClock()
    monkeypatch.setattr(wubei, "time", clock)
    monkeypatch.setattr(wubei, "is_in_battle", lambda w: False)
    monkeypatch.setattr(wubei, "is_in_battle_frame", lambda img: False)
    # 同文案替换领取场景：追踪面板在场（pre_sig 非空才走同文案受理分支）
    monkeypatch.setattr(wubei.task_tracker, "panel_visible",
                        lambda **k: True)
    monkeypatch.setattr(wubei.task_tracker, "ocr_track", lambda img: ([], None))
    monkeypatch.setattr(wubei.task_tracker, "task_signature_in",
                        lambda items, title: "sig")
    monkeypatch.setattr(wubei, "_claim_start_dialog_guard",
                        lambda w, img: (None, False))
    monkeypatch.setattr(wubei, "_arrive_by_walk", False)
    monkeypatch.setattr(wubei, "CLAIM_VERIFY_WAIT_STALE", 2.0)
    monkeypatch.setattr(wubei, "CLAIM_DIALOG_TIMEOUT", 0)
    monkeypatch.setattr(wubei, "log", lambda *a, **k: None)
    monkeypatch.setattr(wubei, "_click_entry_ensuring_dialog",
                        lambda w, **k: (True, "x", "src", (1, 1), ([], None)))
    monkeypatch.setattr(wubei, "_click_claim_option",
                        lambda w, items, img_np: True)
    monkeypatch.setattr(wubei, "_claim_verify_wait",
                        lambda *a, **k: clock.sleep(1.0))

    class _Gate:
        def __init__(self, min_interval=0.0):
            pass

        def ocr(self, img, skip_when_absent=False):
            return []

        def paste_track(self, img, img_np):
            pass

    monkeypatch.setattr(wubei.task_tracker, "TrackGate", _Gate)
    monkeypatch.setattr(wubei.game_map, "ocr_region",
                        lambda img, region: ([], np.zeros((831, 1378, 3), np.uint8)))
    monkeypatch.setattr(wubei.task_tracker, "has_new_task_in",
                        lambda *a, **k: False)
    monkeypatch.setattr(wubei.task_tracker, "has_task_in",
                        lambda *a, **k: True)
    monkeypatch.setattr(wubei, "_find_claim_option",
                        lambda items, img_np:
                        (534, 399, "除魔卫国，义不容辞", False, True)
                        if option_still else None)
    monkeypatch.setattr(wubei, "dialog_frame_score", lambda img: dialog_score)
    monkeypatch.setattr(wubei, "_last_replace_at", 0.0)
    monkeypatch.setattr(wubei, "_replace_fail_streak", 0)
    monkeypatch.setattr(wubei.game_map, "read_map_position",
                        lambda w, img=None: pos)
    monkeypatch.setattr(wubei.task_tracker, "read_tasks", lambda w: [])
    relocated = []
    monkeypatch.setattr(wubei, "_relocate_to_claim_spot",
                        lambda w: relocated.append(1) or (False, "x"))
    return relocated


