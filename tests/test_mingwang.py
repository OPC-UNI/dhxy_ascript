"""src/tasks/mingwang.py：名望任务第一阶段（种族判定 + 魔族领取入口）。

验证点：
- 模板校准：四个用户素材（renwushuxing / shijie_datangbianjing /
  mingwang_nitianmo / mingwang_shanhemingwang）贴入合成帧可命中，
  纯噪声帧低于阈值
- 种族判定：魔族/仙族角色列表文案 → 对应种族；同票/无关键词不判定
- 种族条带：标题牌匹配框右侧 120px、上下扩边
- 领取点坐标判定容差
- detect_race：面板已在时不再点按钮，OCR 区域为标题牌右侧条带，
  识别后关闭面板

2026-12-20 名望回归单文件：具体子任务状态机迁入 src/minigames/mingwang_*.py，
任务编排（领取/种族/对话表/主循环）在 src/tasks/mingwang.py。
"""
import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image
from ascript.windows.system import R

from src.device import map as game_map
from src.minigames import (mingwang_diaoyu as _mw_diaoyu,
                           mingwang_jiamo as _mw_jiamo,
                           mingwang_lingligao as _mw_lingligao,
                           mingwang_shadu as _mw_shadu,
                           mingwang_shahai as _mw_shahai,
                           mingwang_tiangong as _mw_tiangong,
                           mingwang_wuzhuang as _mw_wuzhuang)
from src.minigames import moqushendan as moqu
from src.minigames import mowangchongju as _mw_mowang
from src.minigames import pochufengyin as _pochu_minigame
from src.minigames import shahai
from src.tasks import mingwang


@pytest.fixture(autouse=True)
def _reset_shahai_state(monkeypatch):
    """沙海迷踪全局状态跨用例隔离（入口/小游戏 armed 时间戳）。"""
    for name in ("_shahai_armed_at", "_shahai_game_armed_at",
                 "_shahai_game_last_check"):
        monkeypatch.setattr(_mw_shahai, name, 0.0)


@pytest.fixture(autouse=True)
def _reset_tgqy_state(monkeypatch):
    """天宫奇遇全局状态跨用例隔离（状态机/armed 时间戳）。"""
    for name, value in (
            ("_tgqy_phase", 0), ("_tgqy_stable", 0),
            ("_tgqy_last_pos", None), ("_tgqy_need_move", False),
            ("_tgqy_walk_from", None), ("_tgqy_move_stuck", 0),
            ("_tgqy_use_at", 0.0), ("_tgqy_use_retries", 0),
            ("_tgqy_missing", 0), ("_tgqy_bag_close_at", 0.0),
            ("_tgqy_link_at", 0.0), ("_tgqy_game_armed_at", 0.0),
            ("_tgqy_game_last_check", 0.0), ("_tgqy_game_retry_at", 0.0)):
        monkeypatch.setattr(_mw_tiangong, name, value)

# 模板 → 匹配阈值（与 mingwang 常量一致；世界地图标签统一由
# map.WORLD_MAP_LABELS 提供，阈值同 WORLD_MAP_LABEL_THRESHOLD）
TEMPLATES = (
    (mingwang.RENWUSHUXING_ICON, mingwang.ATTR_TEMPLATE_THRESHOLD),
    (game_map.world_map_label_icon(mingwang.CLAIM_POINTS["魔族"]["map"]), 0.8),
    (game_map.world_map_label_icon(mingwang.CLAIM_POINTS["仙族"]["map"]), 0.8),
    (game_map.world_map_label_icon(mingwang.CLAIM_POINTS["鬼族"]["map"]), 0.8),
    (mingwang.CLAIM_SHANHE_ICON, mingwang.CLAIM_SHANHE_THRESHOLD),
    (_mw_wuzhuang.SEAL_ITEM_ICON, _mw_wuzhuang.SEAL_ITEM_THRESHOLD),
    (_mw_lingligao.PICK_ITEM_ICON, _mw_lingligao.PICK_ITEM_THRESHOLD),
    (_mw_mowang.CHUANYIN_ITEM_ICON, _mw_mowang.CHUANYIN_ITEM_THRESHOLD),
    (_mw_lingligao.PICK_MINING_TITLE_ICON, _pochu_minigame.POCHU_THRESHOLD),
    (_pochu_minigame.POCHU_FAIL_ICON,
     _pochu_minigame.POCHU_FAIL_THRESHOLD),
    (_mw_diaoyu.DIAOYU_FAIL_CLOSE_ICON, _mw_diaoyu.DIAOYU_FAIL_CLOSE_THRESHOLD),
    (game_map.world_map_label_icon(_mw_shadu.SHADU_MAP), 0.8),  # 世界地图标签
    (_mw_shadu.SHADU_NPC_ICON, _mw_shadu.SHADU_NPC_THRESHOLD),
    (_mw_shahai.SHAHAI_START_ICON, _mw_shahai.SHAHAI_START_THRESHOLD),
    (_mw_shahai.QINGXI_START_ICON, _mw_shahai.QINGXI_START_THRESHOLD),
    (_mw_tiangong.TGQY_ITEM_ICON, _mw_tiangong.TGQY_ITEM_THRESHOLD),
    (mingwang.REFRESH_ICON, mingwang.REFRESH_THRESHOLD),
    (moqu.MOQUSHENDAN_TITLE_ICON, moqu.MOQUSHENDAN_TITLE_THRESHOLD),
)

MOZU_ITEMS = [
    ("男魔角色", [540, 10, 610, 28], 0.95),
    ("夺命妖", [540, 34, 580, 50], 0.92),
    ("逆天魔", [540, 100, 580, 116], 0.93),
    ("女魔角色", [540, 150, 610, 168], 0.94),
    ("狐美人", [540, 190, 580, 206], 0.9),
]

XIANZU_ITEMS = [
    ("智圣仙", [540, 10, 580, 26], 0.94),
    ("女仙角色", [540, 90, 610, 108], 0.95),
    ("玄剑娥", [540, 120, 580, 136], 0.9),
    ("霓裳仙", [540, 180, 580, 196], 0.92),
]


class _FakeWin:
    """capture 按序返回帧（PIL）；帧用尽后返回最后一帧。"""

    def __init__(self, frames):
        self.frames = list(frames)
        self.calls = 0

    def capture(self, force_activate=False):
        self.calls += 1
        idx = min(self.calls - 1, len(self.frames) - 1)
        return self.frames[idx]


def _noise_bgr(seed=20261110):
    r = np.random.default_rng(seed)
    return r.integers(0, 256, (831, 1378, 3), dtype=np.uint8)


def _paste_bgr(icon, x=600, y=300, seed=20261110):
    tpl = cv2.imread(R.img(icon), cv2.IMREAD_COLOR)
    frame = _noise_bgr(seed)
    th, tw = tpl.shape[:2]
    frame[y:y + th, x:x + tw] = tpl
    return frame


def _pil(bgr):
    return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))


def test_race_from_items_guizu():
    """鬼族：2026-12-07 实机条带文案「猎魂引鬼」+ 等级/气血 → 鬼族。

    条带 OCR 读到的是角色自身信息（角色名后带种族字，同「逆天魔魔」
    「紫微神仙」），「猎魂引鬼」含「鬼」即计票。
    """
    race, counts, lines = mingwang._race_from_items(
        [("猎魂引鬼", [0, 0, 80, 20], 0.98),
         ("等级飞升200级", [0, 22, 100, 42], 0.99),
         ("气血6511636", [0, 44, 90, 64], 0.99)])
    assert race == "鬼族"
    assert counts["鬼族"] == 1 and counts["魔族"] == 0 and counts["仙族"] == 0
    assert "猎魂引鬼" in lines
    # 鬼族角色名全部收录（用户 2026-12-07 提供）：种族字漏读时靠角色名
    # 也能判定——女鬼 墨衣行/幽梦影/夜溪灵/镜花影，男鬼 无涯子/祭剑魂/
    # 猎魂引/南冠客
    for name in ("墨衣行", "幽梦影", "夜溪灵", "镜花影",
                 "无涯子", "祭剑魂", "猎魂引", "南冠客"):
        race, counts, _lines = mingwang._race_from_items(
            [(name, [0, 0, 60, 20], 0.95)])
        assert race == "鬼族", name
        assert counts["鬼族"] == 1 and counts["仙族"] == 0


# ---- 山河名望任务栏（2026-11-10 实机截图标定的 6 卡 OCR 结果） ----
LIVE_ANCHOR = (392, 252, 425, 287)  # maodian 匹配框（中心 408,269，33x35）

LIVE_CARD_ITEMS = {
    (0, 0): [("高級", [399, 298, 422, 338], 0.80),
             ("蛟魔复仇", [458, 307, 537, 333], 1.0),
             ("火云戈壁的风沙里，徒留", [404, 347, 575, 369], 1.0),
             ("永世难解的仇怨。", [404, 363, 524, 386], 1.0),
             ("接取", [462, 409, 514, 437], 1.0)],
    (0, 1): [("初级", [599, 299, 623, 337], 1.0),
             ("朱雀火羽", [662, 308, 735, 332], 1.0),
             ("神鸟自天火中降生，仅是", [605, 347, 776, 369], 1.0),
             ("一片羽毛便可焚天灭地。", [606, 363, 770, 385], 1.0),
             ("接取", [663, 409, 715, 437], 1.0)],
    (0, 2): [("初级", [802, 299, 824, 338], 0.98),
             ("溯梦清灵", [862, 308, 937, 332], 0.98),
             ("你寻寻觅觅的从前，只在", [807, 347, 977, 369], 1.0),
             ("睡梦中清晰，醒来时便", [806, 364, 977, 386], 1.0),
             ("已散如云烟。", [807, 380, 896, 404], 1.0),
             ("接取", [864, 410, 915, 435], 1.0)],
    (1, 0): [("高級", [399, 459, 422, 499], 0.77),
             ("沙海迷踪", [460, 470, 535, 493], 1.0),
             ("陈旧卷轴上的浊息，掩盖", [404, 508, 574, 530], 1.0),
             ("看沧海桑田间失落的族群", [405, 525, 574, 547], 0.96),
             ("接取", [463, 571, 513, 596], 1.0)],
    (1, 1): [("心", [641, 459, 641, 498], 0.64),
             ("初级", [597, 460, 624, 498], 0.99),
             ("瑶池论道", [660, 470, 737, 491], 1.0),
             ("辨玄论道，其中关节不在", [605, 508, 776, 530], 1.0),
             ("辩，而在于道。", [605, 525, 710, 547], 1.0),
             ("接取", [663, 570, 714, 598], 1.0)],
    (1, 2): [("任务栏未解锁", [844, 515, 937, 535], 1.0),
             ("完成本族高级进阶任务", [816, 541, 968, 560], 1.0)],
}


def _live_rects():
    return {(r, c): rect for r, c, rect in mingwang._card_rects(LIVE_ANCHOR)}


def _live_frame(with_button=True, skip_buttons=()):
    """实机布局合成帧：贴入锚点与 5 个接取按钮。"""
    frame = _noise_bgr(seed=20261113)
    tpl = cv2.imread(R.img(mingwang.PANEL_MAODIAN_ICON), cv2.IMREAD_COLOR)
    l, t = LIVE_ANCHOR[0], LIVE_ANCHOR[1]
    frame[t:t + tpl.shape[0], l:l + tpl.shape[1]] = tpl
    btn = cv2.imread(R.img(mingwang.PANEL_JIEQU_ICON), cv2.IMREAD_COLOR)
    bh, bw = btn.shape[:2]
    for cx, cy in ((487, 423), (688, 423), (889, 423), (487, 584), (688, 584)):
        if not with_button and (cx, cy) == (487, 423):
            continue
        if (cx, cy) in skip_buttons:
            continue
        frame[cy - bh // 2:cy - bh // 2 + bh,
              cx - bw // 2:cx - bw // 2 + bw] = btn
    return frame


def _patch_live_cards(monkeypatch):
    rects = _live_rects()

    def fake_ocr(img, region):
        for key, rect in rects.items():
            if tuple(region) == tuple(rect):
                return LIVE_CARD_ITEMS[key], np.asarray(img)
        return [], np.asarray(img)

    monkeypatch.setattr(mingwang.game_map, "ocr_region", fake_ocr)
    monkeypatch.setattr(mingwang.task_tracker, "ocr_track",
                        lambda img: ([], np.asarray(img)))


def test_run_loop_stops_on_daily_full(monkeypatch):
    """今日任务全部完成 → 主循环结束（不计次、不重试领取）。"""
    monkeypatch.setattr(mingwang, "load_task_counts", lambda: {"名望": 5})
    monkeypatch.setattr(mingwang.app_utils, "task_progress_done",
                        lambda w, m: 0)
    monkeypatch.setattr(mingwang.app_utils, "task_progress_add",
                        lambda w, m, d: (_ for _ in ()).throw(
                            AssertionError("daily_done 不应计数")))
    monkeypatch.setattr(mingwang, "_load_cached_race", lambda w: "魔族")
    monkeypatch.setattr(mingwang, "_task_in_tracker", lambda w: False)
    monkeypatch.setattr(mingwang, "run_cycle",
                        lambda w, race=None: ("daily_done", "今日任务已全部完成"))
    info = mingwang.run_loop(object())
    assert "今日任务已全部完成" in info and "达到次数上限" not in info


def test_pending_tracking_counted_after_battle(monkeypatch):
    """上一轮 follow 超时未确认完成 → 战后追踪面板消失补计 1 次。

    2026-12-22 实机（286958560）：第 5 次名望沙都修罗搜索阻塞使 follow
    300s 超时恰逢点击怪物开战，返回 fail 未计数；战斗期各轮跳过；战后
    任务实际已完成（追踪面板消失），旧逻辑直接走领取链路命中「今日还请
    多加歇息」结束，进度停在 4/5。现按「任务追踪消失=任务结束」补计。
    run_cycle 只对「见到任务进入追踪面板」的跟踪失败返回 pending——
    任务从未出现时不进入补计，避免领取未生效也误计一次。
    """
    # ① run_cycle 状态映射：见到任务在追踪 → pending；从未出现 → fail
    monkeypatch.setattr(mingwang, "_task_in_tracker", lambda w: False)
    monkeypatch.setattr(mingwang, "_open_claim_panel",
                        lambda w, r: (True, "面板已打开"))
    monkeypatch.setattr(mingwang, "claim_panel_task",
                        lambda w: ("claimed", "已领取高级任务「沙都修罗」"))
    monkeypatch.setattr(mingwang.debug_overlay, "set_phase",
                        lambda *a: None)
    seen = {"v": True}
    monkeypatch.setattr(
        mingwang, "_post_claim_flow",
        lambda w: (False, "第 5 轮跟踪后任务信息无变化（超时）", seen["v"]))
    assert mingwang.run_cycle(object(), race="仙族")[0] == "pending"
    seen["v"] = False
    assert mingwang.run_cycle(object(), race="仙族")[0] == "fail"

    # ② run_loop：pending → 战斗轮跳过 → 战后面板无任务补计（4→5 到上限）
    added, rounds = [], []
    cycle_calls = []
    battle_seq = iter([True, False])  # 第 2 轮战斗中跳过；第 3 轮已结束

    def _run_cycle(win, race=None):
        cycle_calls.append(race)
        return "pending", "已领取高级任务「沙都修罗」……超时"

    monkeypatch.setattr(mingwang, "load_task_counts", lambda: {"名望": 5})
    monkeypatch.setattr(mingwang.app_utils, "task_progress_done",
                        lambda w, m: 4)
    monkeypatch.setattr(mingwang.app_utils, "task_progress_add",
                        lambda w, m, d: added.append((m, d)))
    monkeypatch.setattr(mingwang, "_load_cached_race", lambda w: "仙族")
    monkeypatch.setattr(mingwang, "_refresh_skip_reason", lambda w: None)
    monkeypatch.setattr(mingwang, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(mingwang, "is_in_battle",
                        lambda w: next(battle_seq))
    monkeypatch.setattr(mingwang, "run_cycle", _run_cycle)
    monkeypatch.setattr(mingwang.debug_overlay, "set_progress",
                        lambda t: None)
    monkeypatch.setattr(mingwang.debug_overlay, "record_round",
                        lambda: rounds.append(1))
    monkeypatch.setattr(mingwang.time, "sleep", lambda s: None)
    info = mingwang.run_loop(object())
    assert "达到次数上限 5" in info
    assert added == [("名望", 5)]
    assert cycle_calls == ["仙族"] and rounds == [1]


def test_known_dialog_table_skips_xinghun_arrive_when_task_active(monkeypatch):
    """星魂归位任务在场时，通用对话表不得抢点到达确认「星魂归位！」。

    2026-12-09 实机「心」归位：状态机因追踪「星宿石」行漏检未处理该帧，
    通用表抢先点掉到达选项 → _done/phase 未推进、重复点星宿石链接卡死。
    任务不在追踪面板（无「星魂归位」任务名）时保留兜底点击。
    """
    clicked = []
    monkeypatch.setattr(
        mingwang, "_click_green_option_once",
        lambda *a, **k: clicked.append(a[3]) or True)
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    tracker = ("[日常]星魂归位[山河名望]", [14, 232, 204, 252], 0.97)
    arrive = ("感觉差不多到对应的星位了，是否让星魂归位？",
              [437, 381, 751, 400], 1.0)
    option = ("星魂归位！", [436, 401, 508, 421], 0.998)
    # 任务名在场：跳过，等待星魂状态机处理
    assert mingwang._click_known_dialog_option(
        object(), [tracker, arrive, option], frame) is False
    assert clicked == []
    # 任务名不在场：保留通用表兜底
    assert mingwang._click_known_dialog_option(
        object(), [arrive, option], frame) is True
    assert clicked == ["星魂归位！"]
    # 魔王重聚·魔王二大王交付传音石（2026-12-18 实机 OCR：开场与
    # 大大王/盘丝娘不同，实际为「老牛派过来的？稀客啊！」）
    clicked.clear()
    delivery = [
        ("魔王二大王", [446, 350, 539, 370], 1.0),
        ("老牛派过来的？稀客啊！", [437, 381, 598, 401], 1.0),
        ("这是牛魔王遣我送来的传音石。", [436, 401, 641, 421], 1.0),
        ("取消", [437, 419, 469, 437], 1.0),
    ]
    assert mingwang._click_known_dialog_option(
        object(), delivery, frame) is True
    assert clicked == ["这是牛魔王遣我送来的传音石。"]


def _patch_cards_with(monkeypatch, overrides):
    """按实机布局返回卡片 OCR；overrides: {(row,col): items} 覆盖指定卡。"""
    rects = _live_rects()

    def fake_ocr(img, region):
        for key, rect in rects.items():
            if tuple(region) == tuple(rect):
                return overrides.get(key, LIVE_CARD_ITEMS[key]), np.asarray(img)
        return [], np.asarray(img)

    monkeypatch.setattr(mingwang.game_map, "ocr_region", fake_ocr)
    monkeypatch.setattr(mingwang.time, "sleep", lambda s: None)


# ---- 沙海迷踪「记住混沌」小游戏：黑点检测 / 阶段识别 / 点两下净化 ----
@pytest.fixture
def shahai_fixtures():
    """用户实测标定截图目录（2.png 有 3 个黑点 / 3.png 无黑点）。"""
    return Path(__file__).resolve().parent / "fixtures"


def _box_frame(color=(200, 200, 200)):
    return np.full((831, 1378, 3), color, np.uint8)


# ---- 沙都修罗（高级）：追踪文案触发 → 蟠桃园五路点找 NPC → 点名字上方 ----


def _patch_shadu_search(monkeypatch, calls, pos=("蟠桃园", 300, 300),
                        engaged=True):
    """沙都搜索桩（坐标化唯一路径）：按发生顺序记录导航与 NPC 点击。

    calls 元素：("nav", (x, y)) 为一次 start_navigation 调用，
    ("click", (x, y)) 为一次点击（NPC）。路点顺序桩成原顺序（调用
    顺序不是本组用例的断言目标，就近排序另有专项用例）；点击接管
    默认成功，engaged=False 模拟「点中但未进战斗/对话」。
    """
    from src.device import map_nav

    _mw_shadu._reset_shadu_state()  # 巡查状态跨用例复位（防前序用例残留）

    def _start(w, map_name, x, y, log_fn=None, on_map_open=None):
        calls.append(("nav", (x, y)))
        return True, "已点击", (0, 0)

    monkeypatch.setattr(map_nav, "start_navigation", _start)
    monkeypatch.setattr(_mw_shadu, "close_scene_panels",
                        lambda w, p="", quiet=False: None)
    monkeypatch.setattr(_mw_shadu.game_map, "read_map_position",
                        lambda w, img=None: pos)
    monkeypatch.setattr(_mw_shadu.game_map, "near_and_still",
                        lambda w, name, x, y, tol=5: (False, (x, y)))
    monkeypatch.setattr(_mw_shadu, "_shadu_waypoint_order",
                        lambda p: list(enumerate(_mw_shadu.SHADU_WAYPOINTS, 1)))
    monkeypatch.setattr(_mw_shadu, "_shadu_wait_still",
                        lambda w, t: True)
    monkeypatch.setattr(
        _mw_shadu, "_shadu_click_and_verify",
        lambda w, pt: (calls.append(("click", (pt[0], pt[1]))),
                       (engaged, "点击后已进入战斗"))[1])
    monkeypatch.setattr(_mw_shadu.time, "sleep", lambda s: None)
    monkeypatch.setattr(_mw_shadu, "_shadu_wait_arrive",
                        lambda w, t: (True, "已到达"))


def test_shadu_search_unverified_click_stays_local(monkeypatch):
    """点中文案但未接管：立即返回失败留在本区域，不得继续走远路点。

    2026-12-05 死循环回归：点击后角色走到怪旁未进战斗，旧逻辑继续
    下一个路点/冷却后从第 1 路点重走，越走越远。现要求「未接管」
    直接返回 False 交给限频重试，且只发生一次导航与一次点击。
    """
    calls = []
    order_fn = _mw_shadu._shadu_waypoint_order
    _patch_shadu_search(monkeypatch, calls,
                        pos=(_mw_shadu.SHADU_MAP, 111, 130), engaged=False)
    # 本用例验证就近优先：站在第 5 路点，重搜应从第 5 路点开始
    monkeypatch.setattr(_mw_shadu, "_shadu_waypoint_order", order_fn)
    monkeypatch.setattr(_mw_shadu, "_shadu_scan_npc",
                        lambda w: ((640, 280), "找到「沙都修罗」"))
    ok, info = _mw_shadu._shadu_search_npc(object())
    assert ok is False and "未接管" in info
    assert calls == [("nav", (111, 130)), ("click", (640, 280))]


def test_shadu_patrol_pick_sweeps_serpentine_not_global_nearest():
    """巡查按蛇形循环序推进：底行不再被全局最近贪心拖到第 56 点。

    2026-12-16 实机：扫完 y=148 行西端 (6,148) 后，旧全局最近贪心因
    (6,124)/(6,172) 等距按索引选北，一路向北扫完整张图上半部，底行
    y=196（(6,196)/(30,196) 覆盖实机怪物 [16,196]）直到第 56/63 点
    才到。现应从最近网格点起步沿蛇形顺序推进，底行 2 步内到达。
    """
    pts = _mw_shadu._shadu_patrol_points()
    # 固定路点终点附近切入巡查：最近点起步后沿蛇形推进到底行
    pos = (_mw_shadu.SHADU_MAP, 33, 171)
    seen = set()
    picks = []
    for _ in range(3):
        idx, target = _mw_shadu._shadu_patrol_pick(pos, seen)
        picks.append(target)
        seen.add(idx)
        pos = (_mw_shadu.SHADU_MAP, target[0], target[1])
    assert picks == [(30, 172), (6, 172), (6, 196)]
    # 整轮按序扫完全部网格点（不重复不遗漏），扫完才返回 None
    pos = (_mw_shadu.SHADU_MAP, 33, 171)
    seen = set()
    order = []
    while True:
        idx, target = _mw_shadu._shadu_patrol_pick(pos, seen)
        if idx is None:
            break
        assert idx not in seen
        order.append(target)
        seen.add(idx)
        pos = (_mw_shadu.SHADU_MAP, target[0], target[1])
    assert len(order) == len(pts) and set(order) == set(pts)
    # 除整轮回绕那一步外相邻巡查点间距 ≤ 步长（从脚下连续推进不跳图）
    steps = [max(abs(a[0] - b[0]), abs(a[1] - b[1]))
             for a, b in zip(order, order[1:])]
    assert sum(1 for s in steps if s > _mw_shadu.SHADU_PATROL_STEP) <= 1


def _shadu_win():
    return _FakeWin([_pil(_noise_bgr(seed=20261115))])


def test_shadu_scan_npc_presses_alt4_only_before_text_ocr(monkeypatch):
    """模板命中不按 Alt+4（玩家名字不会挡住 NPC 本体模板）；模板未命中
    走文字名字 OCR 前才按 Alt+4 隐藏玩家昵称（用户 2026-12-20）。"""
    from src.core import app_utils
    events = []
    app_utils.reset_alt4_clear()
    monkeypatch.setattr(
        _mw_shadu.app_utils, "press_alt4_clear",
        lambda win, prefix="": events.append(("alt4", prefix))
        or "已按 Alt+4 完全清屏")
    frame = np.zeros((20, 20, 3), np.uint8)
    monkeypatch.setattr(_mw_shadu.game_map, "best_match_np",
                        lambda frame, icon, region=None: (0.95, (500, 300)))
    pt, info = _mw_shadu._shadu_scan_npc(_FakeWin([frame]))
    assert pt == (500, 300) and "模板命中" in info
    assert events == []          # 模板命中：不按 Alt+4
    # 模板未命中 → Alt+4 后 OCR 文案
    monkeypatch.setattr(_mw_shadu.game_map, "best_match_np",
                        lambda frame, icon, region=None: (0.2, None))

    def _locate(img):
        events.append(("locate",))
        return (640, 280), "文案找到「沙都修罗」", [], None

    monkeypatch.setattr(_mw_shadu, "_shadu_locate_frame", _locate)
    app_utils.reset_alt4_clear()
    pt, _info = _mw_shadu._shadu_scan_npc(_FakeWin([frame]))
    assert pt == (640, 280)
    assert events == [("alt4", "[名望]"), ("locate",)]


# ---- 蛟魔探秘钓鱼失败重试（关面板 X → 点任务追踪重走，用户 2026-11-17）----
def _diaoyu_fail_frame(seed=20261117, x_visible=True):
    """合成失败结果面板帧：标题/「游戏失败」/X 模板按真机坐标贴入。"""
    frame = _noise_bgr(seed)
    icons = [(_mw_diaoyu.MINGWANG_DIAOYU_TITLE_ICON, (592, 459)),
             (_pochu_minigame.POCHU_FAIL_ICON, (646, 576))]
    if x_visible:
        icons.append((_mw_diaoyu.DIAOYU_FAIL_CLOSE_ICON, (991, 469)))
    for icon, (x, y) in icons:
        tpl = cv2.imread(R.img(icon), cv2.IMREAD_COLOR)
        th, tw = tpl.shape[:2]
        frame[y:y + th, x:x + tw] = tpl
    return frame


def _diaoyu_items():
    return [("·[日常]蛟魔探秘[山河名望]", [14, 230, 205, 253], 0.98),
            ("请前往火云湖边，将捣乱者从", [21, 249, 221, 274], 0.99)]


# ---- 五庄封印执行：追踪双链接 → 坐标稳定到达 → 任务储物格用唤风符 ----
SEAL_ITEMS_LIVE = [
    ("[日常]五庄封印[山河名望]", [18, 230, 205, 253], 0.97),
    ("在五庄观找到火藏之位和木藏", [22, 251, 222, 271], 1.0),
    ("之位的风暴封印处，使用唤风", [23, 267, 222, 288], 1.0),
    ("符补充封印灵力。", [21, 282, 141, 306], 0.98),
]


def _seal_frame_with_underlines():
    """实机布局：火藏/木藏下划线（亮绿横段）画在对应文字下方。"""
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    for x0, x1, y in ((114, 173, 270), (189, 218, 270), (24, 53, 287)):
        frame[y:y + 2, x0:x1 + 1] = (0, 255, 0)  # RGB 亮绿
    return frame


def _patch_seal_sm(monkeypatch, pos=("五庄观", 100, 100)):
    """五庄封印状态机替换：位置可变、用符/点链接记录、对话门关闭。"""
    state = {"pos": pos, "use": 0, "click": 0}
    monkeypatch.setattr(_mw_wuzhuang, "_seal_pos",
                        lambda w, items: state["pos"])
    monkeypatch.setattr(_mw_wuzhuang, "_seal_dialog_blocking",
                        lambda w, items, img: (False, False))

    def _use(win):
        state["use"] += 1
        return True, "已使用唤风符"

    def _click(win, items, img, link_idx=None):
        state["click"] += 1
        return True

    monkeypatch.setattr(_mw_wuzhuang, "_use_task_item", _use)
    monkeypatch.setattr(_mw_wuzhuang, "_click_seal_link", _click)
    return state


def test_seal_no_use_when_stationary_at_start(monkeypatch):
    """封印链接出现时人物静止在清风对话点（同五庄观）→ 不得原地用符。

    2026-11-20 实机：链接出现 7 秒内就在对话点右键唤风符，白耗一张，
    15s 后重试才在真封印点生效。无位移 → 点当前封印链接启动寻路。
    """
    state = _patch_seal_sm(monkeypatch, pos=("五庄观", 160, 50))
    _mw_wuzhuang._reset_seal_state()
    frame = _seal_frame_red_green(fire_red=False)
    for _ in range(6):
        assert _mw_wuzhuang._handle_wuzhuang_seal(
            object(), SEAL_ITEMS_LIVE, frame) is False
    assert state["use"] == 0
    assert state["click"] == 1            # 4 轮询无位移 → 点当前封印链接
    assert _mw_wuzhuang._seal_need_move is True
    _mw_wuzhuang._reset_seal_state()
    # 封印点从追踪文案动态解析（五行任选两个，实机已见金土/水火/火木；
    # OCR 形近字归一 全→金、未/本→木、士→土、灭→火；追踪拆行不影响）
    assert _mw_wuzhuang._seal_parse_links(
        "山河名望在五庄观找到金藏之位和土藏") == ["金", "土"]
    assert _mw_wuzhuang._seal_parse_links(
        "找到水藏之位和火藏之位的风暴封印处") == ["水", "火"]
    assert _mw_wuzhuang._seal_parse_links("找到火藏之位和木藏") == ["火", "木"]
    assert _mw_wuzhuang._seal_parse_links("找到全藏之位和士藏") == ["金", "土"]
    assert _mw_wuzhuang._seal_parse_links("找到火藏之位和未藏") == ["火", "木"]
    assert _mw_wuzhuang._seal_parse_links("没有链接的文案") == []


def _seal_frame_red_green(fire_red=True, wood_red=False):
    """火藏/木藏链接着色帧（游戏纯色：亮绿 (0,255,0) / 红 (255,0,0)）。"""
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    frame[248:274, 110:178] = (255, 0, 0) if fire_red else (0, 255, 0)
    frame[248:274, 185:222] = (255, 0, 0) if wood_red else (0, 255, 0)
    return frame


# ---- 领取入口链（自动对话框模式）：等绿色选项，绝不发生世界点击 ----
def test_claim_entry_auto_dialog_only_no_world_click(monkeypatch):
    """等待自动对话框期间只等绿色选项：不点 NPC/不点屏幕中间（世界点击
    会取消游戏自动寻路），超时直接返回失败。"""
    win = _FakeWin([_pil(_noise_bgr(seed=20261118))])
    monkeypatch.setattr(mingwang, "MAP_CLAIM_ARRIVE_TIMEOUT", 0.05)
    monkeypatch.setattr(mingwang, "is_in_battle_frame", lambda bgr: False)
    monkeypatch.setattr(mingwang.game_map, "ocr_region",
                        lambda img, region=None: ([], np.asarray(img)))
    monkeypatch.setattr(mingwang, "_click_claim_option", lambda *a, **k: False)
    clicks = []
    monkeypatch.setattr(mingwang, "human_click",
                        lambda *a, **k: clicks.append(a))
    monkeypatch.setattr(mingwang.time, "sleep", lambda s: None)
    ok, info = mingwang._claim_and_open_panel(
        win, mingwang.CLAIM_POINTS["仙族"], timeout=0.05)
    assert not ok and "超时" in info and clicks == []


# ---- 灵力镐：追踪「前往大唐边境，使用灵力镐」→ 点蕴灵石头 → 到达 → 用镐（2026-11-10）----
def _pick_frame():
    """合成帧：实机追踪文案两行 + 两处链接下划线（灵力镐 / 蕴灵石头）。

    2026-11-10 实机截图：行1「前往大唐边境，使用 灵力镐」（灵力镐 为
    物品说明链接）、行2「，用合适的力道开凿 蕴灵石头」（蕴灵石头 为
    导航链接）、行3「(412,45)。」。两者都是亮绿带下划线——必须只点
    蕴灵石头（点灵力镐会开物品说明，用户反馈点错）。
    """
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    frame[246:264, 10:200] = (30, 200, 30)      # 行1 绿字
    frame[266:268, 150:200] = (0, 255, 0)       # 灵力镐下划线（错误目标）
    frame[268:286, 10:230] = (30, 200, 30)      # 行2 绿字
    frame[288:290, 140:210] = (0, 255, 0)       # 蕴灵石头下划线（正确目标）
    return frame


PICK_ITEMS = [
    ("前往大唐边境，使用", [10, 246, 145, 264], 0.95),
    ("灵力镐", [150, 246, 200, 264], 0.92),
    ("，用合适的力道开凿", [10, 268, 135, 286], 0.95),
    ("蕴灵石头", [140, 268, 210, 286], 0.93),
    ("(412,45)。", [10, 290, 90, 306], 0.90),
]


def test_lingligao_link_point_targets_stone_not_pickaxe():
    """只点「蕴灵石头」下划线，绝不点「灵力镐」下划线（物品说明）。"""
    pt = _mw_lingligao._pick_link_point(PICK_ITEMS, _pick_frame())
    assert pt is not None
    x, y = pt
    assert 140 <= x <= 210 and y == 286          # 蕴灵石头下划线上方 2px
    assert not (150 <= x <= 200 and y == 264)    # 不是灵力镐下划线


def _patch_pick_sm(monkeypatch):
    """灵力镐状态机替换：位置可变、用镐/点链接记录、背包/对话框关闭。"""
    state = {"pos": ("大唐边境", 477, 180), "use": 0, "click": 0}
    monkeypatch.setattr(_mw_lingligao, "_seal_sig",
                        lambda items: "山河名望 前往大唐边境，使用灵力镐")
    monkeypatch.setattr(_mw_lingligao, "_seal_pos",
                        lambda win, items: state["pos"])
    monkeypatch.setattr(_mw_lingligao, "_seal_dialog_blocking",
                        lambda win, items, img: (False, False))
    monkeypatch.setattr(_mw_lingligao, "_bag_box_on_frame",
                        lambda win, items: False)

    def _use(win):
        state["use"] += 1
        return True, "已使用灵力镐"

    def _click(win, items, img):
        state["click"] += 1
        _mw_lingligao._pick_link_at = 0.0
        return True

    monkeypatch.setattr(_mw_lingligao, "_use_task_item", _use)
    monkeypatch.setattr(_mw_lingligao, "_click_pick_link", _click)
    return state


def _patch_mining_check(monkeypatch, title_score):
    _mw_lingligao._reset_pick_state()
    win = _FakeWin([_pil(_noise_bgr(seed=55))])
    monkeypatch.setattr(_mw_lingligao, "is_in_battle", lambda w: False)
    monkeypatch.setattr(mingwang.game_map, "best_match_np",
                        lambda frame, icon, region=None, **k:
                        (title_score, (600, 500)) if icon
                        == _mw_lingligao.PICK_MINING_TITLE_ICON
                        else (0.0, None))
    calls = []

    def _play(win_, icon, prefix="名望", label="", **kw):
        calls.append((icon, label, kw))
        return True, "开采石头结束"

    monkeypatch.setattr(_pochu_minigame, "play_pochufengyin", _play)
    monkeypatch.setattr(mingwang.time, "sleep", lambda s: None)
    return win, calls


# ---- 蛟魔复仇（暗雷战斗）：到达文案地图后降落 ----
JIAMO_SIG = ("日常蛟魔复仇山河名望仙族兵士逃窜而去请在女儿村仔细搜查"
             "可不能让让他就这么走了暗雷战斗")


def _patch_jiamo(monkeypatch, sig, pos, land_ok=True):
    """蛟魔复仇状态机替换：追踪文案、位置读取、共享帧/站定守卫、
    降落/关面板/走位记录。"""
    state = {"land": 0, "close": 0, "sig": sig, "pos": pos, "ok": land_ok,
             "pos_reads": 0, "walk": 0, "walking": False, "frame_reads": 0,
             "dialog_score": 0.0, "guard_resets": 0}
    monkeypatch.setattr(_mw_jiamo, "_seal_sig", lambda items: state["sig"])

    def _pos(win, items):
        state["pos_reads"] += 1
        return state["pos"]

    monkeypatch.setattr(_mw_jiamo, "_seal_pos", _pos)

    def _frame(win, items):
        state["frame_reads"] += 1
        blank = np.zeros((800, 1400, 3), np.uint8)
        return blank, blank

    monkeypatch.setattr(_mw_jiamo, "_seal_frame", _frame)
    monkeypatch.setattr(_mw_jiamo, "dialog_frame_score",
                        lambda frame: state["dialog_score"])

    class _Guard:
        def reset(self):
            state["guard_resets"] += 1

        def walking(self, win=None, img=None):
            return state["walking"]

    monkeypatch.setattr(_mw_jiamo, "_jiamo_walk_guard", _Guard())

    def _land(win):
        state["land"] += 1
        return state["ok"], ("已降落（无需降落）" if state["ok"]
                             else "战斗中不可使用飞行驭器")

    def _close(win):
        state["close"] += 1
        return True, "飞行驭器面板已关闭"

    def _walk(win):
        state["walk"] += 1
        return "已点击世界地面模拟行走，等待暗雷遇敌"

    monkeypatch.setattr(_mw_jiamo.zuoqi, "ensure_landed", _land)
    monkeypatch.setattr(_mw_jiamo.zuoqi, "close_feixingyuqi_panel", _close)
    monkeypatch.setattr(_mw_jiamo, "_jiamo_walk_click", _walk)
    return state


def _jiamo_poll(state, pos=None):
    """绕过位置 OCR 限频跑一轮（可顺带更新桩位置）。"""
    if pos is not None:
        state["pos"] = pos
    _mw_jiamo._jiamo_pos_at = 0.0
    return _mw_jiamo._handle_jiamo_anlei(object(), [], None)


def _jiamo_seed_stable(pos):
    """预置「位移已见 + 稳定 2 轮」：再一轮同位置即达 JIAMO_ARRIVE_POLLS。"""
    _mw_jiamo._jiamo_move_seen = True
    _mw_jiamo._jiamo_walk_from = pos
    _mw_jiamo._jiamo_stable = _mw_jiamo.JIAMO_ARRIVE_POLLS - 1
    _mw_jiamo._jiamo_last_pos = pos


def test_jiamo_waits_move_before_landing(monkeypatch):
    """先寻路后降落：在目标地图但未见位移 → 不降落；见位移并稳定后才降落。

    回归 2026-11-15 用户实机问题：点击寻路前已在目标地图，旧逻辑立即
    降落，随后寻路起飞白降落一次。
    """
    state = _patch_jiamo(monkeypatch, JIAMO_SIG, ("女儿村", 88, 40))
    _mw_jiamo._reset_jiamo_state()
    # 已在目标地图但未见位移：不降落（等寻路启动）
    assert _jiamo_poll(state) is False
    assert state["land"] == 0 and _mw_jiamo._jiamo_phase == 0
    assert _jiamo_poll(state) is False
    assert state["land"] == 0
    # 位移出现（寻路启动）→ 位置稳定 3 轮后降落
    assert _jiamo_poll(state, ("女儿村", 95, 45)) is False
    assert _mw_jiamo._jiamo_move_seen is True
    assert _jiamo_poll(state) is False
    assert _jiamo_poll(state) is False
    assert state["land"] == 0
    assert _jiamo_poll(state) is True
    assert state["land"] == 1 and state["close"] == 1
    assert _mw_jiamo._jiamo_phase == 1


def _tgqy_link_frame():
    """追踪行「前往老君丹房门口，使用偷丹」+ 两段亮绿下划线。

    行框 22..221 共 13 字：老君丹房门口=第 2..7 字，偷丹=第 11..12 字。
    返回 (RGB 帧, items, 两段下划线起止 x)。
    """
    img = np.zeros((320, 400, 3), np.uint8)

    def x(char_idx):
        return int(22 + (221 - 22) * char_idx / 13)

    img[268:270, x(2):x(8)] = (0, 255, 0)    # 老君丹房门口（可导航）
    img[268:270, x(11):x(13)] = (0, 255, 0)  # 偷丹（物品说明，不可点）
    items = [("前往老君丹房门口，使用偷丹", [22, 251, 221, 272], 0.96)]
    return img, items, x(2), x(8), x(11)


# ---- 魔取仙丹小游戏：金色亮起判定 / 演示顺序录制 / 按钮三态 ----
def _moqu_rgb_frame(lit_names=()):
    """合成 RGB 帧：指定葫芦 ROI 填金色（亮起），其余暗金（未亮）。"""
    frame = np.zeros((640, 800, 3), np.uint8)
    for g in moqu.MOQUSHENDAN_GOURDS:
        l, t, r, b = g["roi"]
        frame[t:b, l:r] = ((240, 210, 120) if g["name"] in lit_names
                           else (120, 110, 90))
    return frame


def _seal_dynamic_env(monkeypatch, colors, pos=("五庄观", 100, 100)):
    """动态元素状态机测试环境：颜色按关键词桩、点击记录。"""
    items = [
        ("[日常]五庄封印[山河名望]", [14, 232, 204, 252], 0.97),
        ("在五庄观找到金藏之位和土藏", [22, 251, 222, 271], 1.0),
        ("之位的风暴封印处，使用唤风", [23, 267, 222, 288], 1.0),
    ]
    monkeypatch.setattr(_mw_wuzhuang, "_seal_pos", lambda w, it: pos)
    monkeypatch.setattr(_mw_wuzhuang, "_seal_link_color",
                        lambda it, img, kws: colors.get(kws[0]) if kws else None)
    clicked = []
    monkeypatch.setattr(_mw_wuzhuang, "_click_seal_link",
                        lambda w, it, img, link_idx=None:
                        clicked.append(link_idx) or True)
    return items, clicked


# ---- 任务栏刷新（用户 2026-11-21 规则：无已实现任务时刷新卡片）----
def _cards_with_titles(titles):
    """按实机卡片矩形构造指定标题的卡片列表（titles: {(row,col): 标题}）。"""
    rects = _live_rects()
    return [{"row": r, "col": c, "rect": rects[(r, c)],
             "level": "高级", "title": title}
            for (r, c), title in titles.items()]


def _patch_refresh_state(monkeypatch):
    """角色状态内存桩（隔离 user_data 文件）。"""
    store = {}
    monkeypatch.setattr(
        mingwang.app_utils, "char_state_get",
        lambda key, win, default=None: store.get(key, default))
    monkeypatch.setattr(
        mingwang.app_utils, "char_state_set",
        lambda key, win, value: store.__setitem__(key, value))
    return store


