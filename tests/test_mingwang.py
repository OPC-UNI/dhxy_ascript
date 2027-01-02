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

import cv2
import numpy as np
from PIL import Image

from src.minigames import (mingwang_diaozhe as _mw_diaozhe,
                           mingwang_diyu as _mw_diyu,
                           mingwang_guishou as _mw_guishou,
                           mingwang_jiamo as _mw_jiamo,
                           mingwang_lanruo as _mw_lr,
                           mingwang_mingdeng as _mw_mingdeng,
                           mingwang_moku as _mw_mk,
                           mingwang_qingteng as _mw_qt,
                           mingwang_renshenguo as _mw_rsg,
                           mingwang_shadu as _mw_shadu,
                           mingwang_wenluan as _mw_wl,
                           mingwang_wuzhuang as _mw_wuzhuang,
                           mingwang_yaoyuan as _mw_yy,
                           mingwang_zhiyun as _mw_zhiyun)
from src.tasks import mingwang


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


# ---- 任务卡标题识别（2027-01-02 实机：「不灭明灯」被 OCR 读成「不天明灯」）----

def test_card_title_fuzzy_pick_and_summary(monkeypatch):
    """标题模糊匹配：4 字标题单字替换误读 0.75 仍命中（旧 0.8 阈值漏配
    高级卡被跳过）；非已实现标题不误领；级别优先（高级>中级>初级）不变；
    同卡命中多个标题时相似度高者胜；日志摘要模糊命中标注「OCR→规范名」。"""
    def _card(row, col, level, title):
        return {"row": row, "col": col, "level": level, "title": title,
                "rect": (0, 0, 190, 154)}

    # 2027-01-02 实机 214369642 任务栏识别原样（第 6 张高级卡误读）
    cards = [
        _card(0, 0, "初级", "镜照千业"),
        _card(0, 1, "中级", "奇异蜘蛛"),
        _card(0, 2, "中级", "长业难灭"),
        _card(1, 0, "中级", "旧世难忘"),
        _card(1, 1, "中级", "受刑星官"),
        _card(1, 2, "高级", "不天明灯"),
    ]
    card, task = mingwang._pick_card(cards)
    assert task["title"] == "不灭明灯"
    assert (card["row"], card["col"]) == (1, 2)
    summary = mingwang._card_summary(cards)
    assert "高级·不天明灯→不灭明灯" in summary
    assert "中级·受刑星官" in summary  # 精确命中不标注

    # 全部未实现（含与已实现标题近似的「长业难灭」）→ 不选卡
    assert mingwang._pick_card(cards[:4]) == (None, None)

    # 级别优先：精确命中的初级卡让位于模糊命中的高级卡
    _c, task2 = mingwang._pick_card([_card(0, 0, "初级", "织云布雾"),
                                     _card(0, 1, "高级", "不天明灯")])
    assert task2["title"] == "不灭明灯"

    # 卡片级别与任务级别不一致不匹配（不跨级误配）
    assert mingwang._pick_card([_card(0, 0, "初级", "不天明灯")]) == (None, None)

    # 同一张卡命中多个已实现标题：相似度最高者胜（不能首个命中即返回）
    monkeypatch.setattr(mingwang, "CLAIM_TASKS", (
        {"title": "甲乙丙戊", "level": None},
        {"title": "甲乙丙丁", "level": None},
    ))
    _c, task3 = mingwang._pick_card([_card(0, 0, "高级", "甲乙丙丁")])
    assert task3["title"] == "甲乙丙丁"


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

    # ③ daily_done：今日任务全部完成 → 主循环结束（不计次、不重试领取）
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
    info_daily = mingwang.run_loop(object())
    assert ("今日任务已全部完成" in info_daily
            and "达到次数上限" not in info_daily)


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
    # 正邪可判（2026-12-28 实机）：被偷袭 NPC 开场选「谛听大人派我来帮您。」
    clicked.clear()
    ambush = [
        ("影长叹", [465, 349, 522, 370], 1.0),
        ("竟然有人偷袭我，明明不该有人知道我来了这里。",
         [437, 381, 762, 402], 1.0),
        ("究竟发生了什么，以您的身手怎会受如此重伤？",
         [435, 401, 751, 420], 0.996),
        ("谛听大人派我来帮您。", [436, 418, 585, 438], 1.0),
        ("我只是路过，不关我事。", [436, 434, 597, 454], 0.999),
    ]
    assert mingwang._click_known_dialog_option(
        object(), ambush, frame) is True
    assert clicked == ["谛听大人派我来帮您。"]
    # 织云布雾（2026-12-30 实机）：天宫织云女仙开场三选项选「武尊神遣我
    # 过来帮忙一下。」（另两项「天界云雾竟是人工布下的？」「我路过…」）
    clicked.clear()
    zhiyun_dlg = [
        ("织云女仙", [456, 350, 531, 371], 1.0),
        ("近日沾染上浊气的彩云越来越多，以致遮蔽天界的云雾屏障日益稀薄。",
         [436, 392, 893, 415], 0.999),
        ("女仙们日夜赶工布下彩云，可有人能帮忙布云？",
         [438, 411, 737, 430], 0.999),
        ("天界云雾竟是人工布下的？", [437, 430, 617, 450], 0.944),
        ("武尊神遣我过来帮忙一下。", [436, 445, 615, 467], 0.996),
        ("我路过，溜达溜达。", [435, 462, 568, 485], 1.0),
    ]
    assert mingwang._click_known_dialog_option(
        object(), zhiyun_dlg, frame) is True
    assert clicked == ["武尊神遣我过来帮忙一下。"]
    # 取人参果（2026-12-30 实机）：五庄观清风开场三选项选「武尊神遣我过来
    # 帮忙一下。」；人参果树打坐对话两选项选「开始打坐催动法力。」
    clicked.clear()
    qingfeng = [
        ("清风", [473, 349, 514, 372], 0.999),
        ("这、这该如何是好，人参果三千年一开花，三千年一结果，再三千年才得熟",
         [435, 380, 940, 403], 0.998),
        ("人参果和西方魔窟有什么关系？", [436, 432, 648, 456], 0.995),
        ("武尊神遣我过来帮忙一下。", [434, 448, 615, 475], 0.997),
        ("我路过，溜达溜达。", [434, 467, 567, 492], 1.0),
    ]
    assert mingwang._click_known_dialog_option(
        object(), qingfeng, frame) is True
    assert clicked == ["武尊神遣我过来帮忙一下。"]
    clicked.clear()
    tree = [
        ("人参果树", [456, 349, 532, 370], 1.0),
        ("请在人参果树下打坐，催动法力将奇怪的人参果摇下来。",
         [436, 380, 809, 403], 0.997),
        ("开始打坐催动法力。", [435, 401, 566, 420], 1.0),
        ("我路过，溜达溜达。", [433, 416, 567, 439], 1.0),
    ]
    assert mingwang._click_known_dialog_option(
        object(), tree, frame) is True
    assert clicked == ["开始打坐催动法力。"]

    # 领取入口链（自动对话框模式）：等绿色选项期间绝不发生世界点击
    # （世界点击会取消游戏自动寻路），超时直接返回失败。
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

    _mw_shadu._reset_shadu_state()  # 搜索状态跨用例复位（防前序用例残留）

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


def test_shadu_search_and_click_approach(monkeypatch):
    """① 点中文案但未接管：立即返回失败留在本区域，不得继续走远路点。

    2026-12-05 死循环回归：点击后角色走到怪旁未进战斗，旧逻辑继续
    下一个路点/冷却后从第 1 路点重走，越走越远。现要求「未接管」
    直接返回 False 交给限频重试，且只发生一次导航与一次点击。

    ② 固定路点本轮扫完未找到：清空已扫记录、下一轮重新搜索（2026-12-31
    用户：全图巡查意义不大，去掉网格巡查；固定路点循环搜索不卡死）。

    ③ 远距点击无响应 → 右键走近 NPC 再重扫重点：2026-12-31 实机
    「沙都修罗」在屏幕下方 ≈280px，点文案上方 40px 连续 3 轮无反应
    （人物未起步、无战斗/对话）。点击短时无响应后须右键点 NPC 侧向
    90px 走近（朝屏幕中间一侧），等走位结束重扫定位后再点，战斗/
    对话接管才算成功；点击让人物自己起步（自动走近）也等站定重扫再点。

    ④ 扫描 NPC：模板命中不按 Alt+4（玩家名字不会挡住 NPC 本体模板）；
    模板未命中走文字名字 OCR 前才按 Alt+4 隐藏玩家昵称（用户 2026-12-20）。
    """
    calls = []
    order_fn = _mw_shadu._shadu_waypoint_order
    real_scan_npc = _mw_shadu._shadu_scan_npc
    real_click_verify = _mw_shadu._shadu_click_and_verify
    _patch_shadu_search(monkeypatch, calls,
                        pos=(_mw_shadu.SHADU_MAP, 111, 130), engaged=False)
    # 本用例验证就近优先：站在第 5 路点，重搜应从第 5 路点开始
    monkeypatch.setattr(_mw_shadu, "_shadu_waypoint_order", order_fn)
    monkeypatch.setattr(_mw_shadu, "_shadu_scan_npc",
                        lambda w: ((640, 280), "找到「沙都修罗」"))
    ok, info = _mw_shadu._shadu_search_npc(object())
    assert ok is False and "未接管" in info
    assert calls == [("nav", (111, 130)), ("click", (640, 280))]
    # ② 本轮固定路点全部扫完未找到 → 清空已扫记录（不再切全图巡查）
    calls.clear()
    monkeypatch.setattr(_mw_shadu, "_shadu_scan_npc",
                        lambda w: (None, "模板/文案均未找到"))
    ok, info = _mw_shadu._shadu_search_npc(object())
    assert ok is False and "下一轮" in info
    assert len(calls) == len(_mw_shadu.SHADU_WAYPOINTS)
    assert _mw_shadu._shadu_waypoint_seen == set()
    monkeypatch.setattr(_mw_shadu, "_shadu_scan_npc", real_scan_npc)
    # ③ 远距点击无响应 → 右键走近 → 重扫 → 再点 → 接管
    monkeypatch.setattr(_mw_shadu, "_shadu_click_and_verify",
                        real_click_verify)
    from src.core import app_utils
    frame = np.zeros((20, 20, 3), np.uint8)
    win = _FakeWin([frame])
    win.rect = type("R", (), {"width": 1378})()
    state = {"battle": False}
    hits = []

    def _click(win, x, y, button="primary", park=True):
        hits.append((x, y, button))
        if button == "primary" and sum(
                1 for h in hits if h[2] == "primary") == 2:
            state["battle"] = True

    monkeypatch.setattr(_mw_shadu, "human_click", _click)
    monkeypatch.setattr(_mw_shadu, "is_in_battle_frame",
                        lambda bgr: state["battle"])
    monkeypatch.setattr(_mw_shadu, "dialog_frame_score", lambda bgr: 0.0)
    monkeypatch.setattr(_mw_shadu.game_map, "read_map_position",
                        lambda w, img=None: (_mw_shadu.SHADU_MAP, 126, 33))
    rescans = []

    def _rescan(w):
        rescans.append(1)
        return (520, 500), "文案找到「沙都修罗」"

    monkeypatch.setattr(_mw_shadu, "_shadu_scan_npc", _rescan)
    monkeypatch.setattr(_mw_shadu, "SHADU_CLICK_RESPONSE_WAIT", 0.0)
    ok, _einfo = _mw_shadu._shadu_click_and_verify(win, (710, 677))
    assert ok is True and rescans == [1]
    # 首点左键 NPC → 无响应 → 右键 NPC 左侧 90px（朝屏幕中间一侧）→
    # 重扫定位 (520,500) → 再点左键 → 战斗接管
    assert hits == [(710, 677, "primary"), (620, 677, "secondary"),
                    (520, 500, "primary")]
    # ③b 点击后人物起步（自动走近）→ 等站定重扫再点（不走近）
    state2 = {"battle": False, "moved": False, "polls": 0}
    hits.clear()
    rescans.clear()

    def _click2(win, x, y, button="primary", park=True):
        hits.append((x, y, button))
        state2["moved"] = True
        if sum(1 for h in hits if h[2] == "primary") == 2:
            state2["battle"] = True

    def _pos2(w, img=None):
        if not state2["moved"]:
            return (_mw_shadu.SHADU_MAP, 126, 33)
        state2["polls"] += 1
        if state2["polls"] <= 2:      # 前两轮在走动（位置变化）
            return (_mw_shadu.SHADU_MAP, 126, 33 + state2["polls"])
        return (_mw_shadu.SHADU_MAP, 128, 35)   # 站定

    monkeypatch.setattr(_mw_shadu, "human_click", _click2)
    monkeypatch.setattr(_mw_shadu, "is_in_battle_frame",
                        lambda bgr: state2["battle"])
    monkeypatch.setattr(_mw_shadu.game_map, "read_map_position", _pos2)
    ok, _einfo = _mw_shadu._shadu_click_and_verify(win, (710, 677))
    assert ok is True and rescans == [1]
    assert hits == [(710, 677, "primary"), (520, 500, "primary")]
    # ④ 模板命中不按 Alt+4；模板未命中才在文字 OCR 前按
    monkeypatch.setattr(_mw_shadu, "_shadu_scan_npc", real_scan_npc)
    events = []
    app_utils.reset_alt4_clear()
    monkeypatch.setattr(
        _mw_shadu.app_utils, "press_alt4_clear",
        lambda win, prefix="": events.append(("alt4", prefix))
        or "已按 Alt+4 完全清屏")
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


# ---- 五庄封印执行：追踪双链接 → 坐标稳定到达 → 任务储物格用唤风符 ----
SEAL_ITEMS_LIVE = [
    ("[日常]五庄封印[山河名望]", [18, 230, 205, 253], 0.97),
    ("在五庄观找到火藏之位和木藏", [22, 251, 222, 271], 1.0),
    ("之位的风暴封印处，使用唤风", [23, 267, 222, 288], 1.0),
    ("符补充封印灵力。", [21, 282, 141, 306], 0.98),
]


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


def test_move_gate_before_use_or_landing(monkeypatch):
    """先见位移再动作（同一门控规则覆盖两个状态机）：

    ① 五庄封印：封印链接出现时人物静止在清风对话点（同五庄观）→ 不得
    原地用符（2026-11-20 实机：链接出现 7 秒内就在对话点右键唤风符，
    白耗一张）。无位移 → 点当前封印链接启动寻路；封印点从追踪文案动态
    解析（五行任选两个，OCR 形近字归一 全→金、未/本→木、士→土、灭→火；
    追踪拆行不影响）。

    ② 蛟魔复仇暗雷：在目标地图但未见位移 → 不降落；见位移并稳定 3 轮
    后才降落（2026-11-15 实机：点击寻路前已在目标地图，旧逻辑立即降落，
    随后寻路起飞白降落一次）。
    """
    # ① 五庄封印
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
    assert _mw_wuzhuang._seal_parse_links(
        "山河名望在五庄观找到金藏之位和土藏") == ["金", "土"]
    assert _mw_wuzhuang._seal_parse_links(
        "找到水藏之位和火藏之位的风暴封印处") == ["水", "火"]
    assert _mw_wuzhuang._seal_parse_links("找到火藏之位和木藏") == ["火", "木"]
    assert _mw_wuzhuang._seal_parse_links("找到全藏之位和士藏") == ["金", "土"]
    assert _mw_wuzhuang._seal_parse_links("找到火藏之位和未藏") == ["火", "木"]
    assert _mw_wuzhuang._seal_parse_links("没有链接的文案") == []
    # ② 蛟魔复仇暗雷
    state2 = _patch_jiamo(monkeypatch, JIAMO_SIG, ("女儿村", 88, 40))
    _mw_jiamo._reset_jiamo_state()
    # 已在目标地图但未见位移：不降落（等寻路启动）
    assert _jiamo_poll(state2) is False
    assert state2["land"] == 0 and _mw_jiamo._jiamo_phase == 0
    assert _jiamo_poll(state2) is False
    assert state2["land"] == 0
    # 位移出现（寻路启动）→ 位置稳定 3 轮后降落
    assert _jiamo_poll(state2, ("女儿村", 95, 45)) is False
    assert _mw_jiamo._jiamo_move_seen is True
    assert _jiamo_poll(state2) is False
    assert _jiamo_poll(state2) is False
    assert state2["land"] == 0
    assert _jiamo_poll(state2) is True
    assert state2["land"] == 1 and state2["close"] == 1
    assert _mw_jiamo._jiamo_phase == 1


def _seal_frame_red_green(fire_red=True, wood_red=False):
    """火藏/木藏链接着色帧（游戏纯色：亮绿 (0,255,0) / 红 (255,0,0)）。"""
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    frame[248:274, 110:178] = (255, 0, 0) if fire_red else (0, 255, 0)
    frame[248:274, 185:222] = (255, 0, 0) if wood_red else (0, 255, 0)
    return frame


# ---- 织云布雾（仙族，2026-12-30 实机标定）：坐标链接 → 蟠桃园布云 ----
ZY_SIG_ITEMS = [
    ("进入蟠桃园后，使用背包中的", [20, 245, 222, 272], 1.0),
    ("云小舟，再使用天庭彩云在", [20, 266, 222, 288], 1.0),
]


def _zy_picker_frame(green=True):
    """合成 RGB 追踪帧：4 段亮绿/红下划线（3 处坐标链接，第 3 处跨行
    折成两段；实测 y304 三段 x24..88/105..161/177..217，y321 续行
    x24..57）+ 一段 <20px 的短绿字笔画（不算下划线）。"""
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    color = (0, 255, 0) if green else (255, 0, 0)
    for y, x0, x1 in ((304, 24, 88), (304, 105, 161), (304, 177, 217),
                      (321, 24, 57)):
        frame[y, x0:x1 + 1] = color
    frame[275, 25:41] = (0, 255, 0)  # 短绿字笔画（<20px）不应当作下划线
    return frame


def _patch_zy_sm(monkeypatch, pos=("蟠桃园", 50, 50)):
    """织云布雾状态机桩：位置/待布下划线段/点击/用道具可观察。"""
    state = {"pos": pos, "uses": [], "clicks": [],
             "pending": [(304, 24, 88), (304, 105, 161),
                         (304, 177, 217), (321, 24, 57)]}
    monkeypatch.setattr(_mw_zhiyun, "_seal_sig",
                        lambda items: "进入蟠桃园后，使用背包中的织云小舟")
    monkeypatch.setattr(_mw_zhiyun, "_zy_pending_runs",
                        lambda img: list(state["pending"]))
    monkeypatch.setattr(_mw_zhiyun, "_seal_pos",
                        lambda w, items: state["pos"])
    monkeypatch.setattr(_mw_zhiyun, "_seal_dialog_blocking",
                        lambda w, items, img: (False, False))
    monkeypatch.setattr(_mw_zhiyun, "_bag_box_on_frame",
                        lambda w, items: False)
    monkeypatch.setattr(_mw_zhiyun, "human_click",
                        lambda w, x, y: state["clicks"].append((x, y)))
    monkeypatch.setattr(_mw_zhiyun, "log", lambda *a, **k: None)

    def _use(win, icon, label, threshold=0.8, find_timeout=10.0):
        state["uses"].append(label)
        return True, f"已使用{label}"

    monkeypatch.setattr(_mw_zhiyun, "_use_task_item", _use)
    _mw_zhiyun._reset_zhiyun_state()
    return state


def test_zhiyun_pending_picker_and_flow(monkeypatch):
    """① 待布点=亮绿下划线（红=已完成）：只点坐标链接，无则拒绝兜底。

    ② 到达判定须先见位移再连续稳定且在蟠桃园 → 织云小舟 → 天庭彩云；
    链接变红（亮绿下划线段数减少）才点下一处/进入等任务消失；
    未变红按间隔限次重试；原地无位移重试后放行（断点续跑）。
    """
    monkeypatch.setattr(_mw_zhiyun.task_tracker, "track_content_region",
                        lambda img: (7, 227, 239, 557))
    frame = _zy_picker_frame(green=True)
    runs = _mw_zhiyun._zy_pending_runs(frame)
    assert runs == [(304, 24, 88), (304, 105, 161),
                    (304, 177, 217), (321, 24, 57)]
    assert _mw_zhiyun._zy_link_point(frame) == (56, 296)
    red_frame = _zy_picker_frame(green=False)
    assert _mw_zhiyun._zy_pending_runs(red_frame) == []
    # green_picker：布云阶段只点坐标下划线；无待布链接拒绝行级兜底
    # （行级兜底会点到「织云小舟」「天庭彩云」物品说明绿字）；
    # 第一阶段的「织云女仙」链接不归本状态机（返回 None 交默认选择）
    assert _mw_zhiyun._zhiyun_green_picker(ZY_SIG_ITEMS, frame) == (56, 296)
    assert _mw_zhiyun._zhiyun_green_picker(ZY_SIG_ITEMS, red_frame) \
        == _mw_zhiyun.task_tracker.PICK_FAIL
    first_phase = [("看看天庭的织云女仙遇到什么", [21, 250, 221, 273], 1.0)]
    assert _mw_zhiyun._zhiyun_green_picker(first_phase, frame) is None

    # ② 状态机：先位移、稳定 3 轮且在蟠桃园 → 布云
    state = _patch_zy_sm(monkeypatch, pos=("天宫", 232, 49))
    win = object()
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    state["pos"] = ("蟠桃园", 100, 60)   # 寻路启动（跨图位移）
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    state["pos"] = ("蟠桃园", 112, 70)
    for _ in range(2):                   # 稳定 1、2 轮：尚不布云
        assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    assert state["uses"] == []
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is True
    assert state["uses"] == ["织云小舟", "天庭彩云"]
    assert _mw_zhiyun._zy_phase == 1
    # 布云后未变红：宽限内/未到重试间隔不动作
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    _mw_zhiyun._zy_use_at = time.time() - 10
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    assert state["uses"] == ["织云小舟", "天庭彩云"]
    # 链接变红（4→3 段）→ 点下一处待布坐标链接并重新武装位移门
    state["pending"] = [(304, 105, 161), (304, 177, 217), (321, 24, 57)]
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is True
    assert state["clicks"] == [(133, 296)]
    assert _mw_zhiyun._zy_phase == 0 and _mw_zhiyun._zy_need_move is True
    # 未变红 → 间隔后重试天庭彩云，次数用尽后停手
    state["uses"].clear()
    _mw_zhiyun._zy_phase = 1
    _mw_zhiyun._zy_pending_at_click = 3
    _mw_zhiyun._zy_use_at = time.time() - 20
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is True
    assert state["uses"] == ["天庭彩云"]
    assert _mw_zhiyun._zy_use_retries == 1
    _mw_zhiyun._zy_use_at = time.time() - 20
    _mw_zhiyun._zy_use_retries = _mw_zhiyun.ZY_USE_RETRY_MAX
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    assert state["uses"] == ["天庭彩云"]
    # ③ 原地无位移：不立刻布云；无位移重点 2 次、第 3 周期放行到达
    _mw_zhiyun._reset_zhiyun_state()
    state["uses"].clear()
    state["clicks"].clear()
    state["pos"] = ("蟠桃园", 50, 50)
    state["pending"] = [(304, 24, 88), (304, 105, 161),
                        (304, 177, 217), (321, 24, 57)]
    for _ in range(11):
        assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    assert state["uses"] == [] and len(state["clicks"]) == 2
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    assert _mw_zhiyun._zy_need_move is False
    for _ in range(2):
        assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is True
    assert state["uses"] == ["织云小舟", "天庭彩云"]
    # 三处全部变红（无亮绿下划线）→ 进入等任务消失（follow 判定完成）
    state["pending"] = []
    _mw_zhiyun._zy_phase = 1
    _mw_zhiyun._zy_use_at = time.time() - 10
    assert _mw_zhiyun._handle_zhiyun(win, ZY_SIG_ITEMS, None) is False
    assert _mw_zhiyun._zy_phase == 2
    _mw_zhiyun._reset_zhiyun_state()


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


# ---- 三尸为乱（鬼族，2026-12-28 实机标定）「鬼手寻踪」小游戏 ----
def _guishou_rgb_frame(lit_names=()):
    """合成 RGB 帧：指定尸虫 ROI 填绿色（显现），其余保持暗色。"""
    frame = np.zeros((831, 1378, 3), np.uint8)
    for w in _mw_guishou.GUISHOU_WORMS:
        l, t, r, b = w["roi"]
        frame[t:b, l:r] = ((0, 200, 150) if w["name"] in lit_names
                           else (60, 50, 40))
    return frame


def test_guishou_demo_order_and_play_flow(monkeypatch):
    """① 演示：尸虫依次显现并累计保持，按「首次显现」先后记录顺序。

    ② 成功：观看 → 按演示顺序点击四个尸虫 → 确认提交 → 窗口关闭。
    ③ 失败：提交后窗口未关闭 → 点重播 ↻ 重看演示重试至上限 → 失败返回。
    """
    # ① 真实 _record_demo + 合成帧序列（顺序不写死）
    order = ("右", "下", "左", "上")
    stages = [()] + [order[:i] for i in range(1, 5)] + [(), ()]
    frames = [Image.fromarray(_guishou_rgb_frame(st)) for st in stages]
    seq, info = _mw_guishou._record_demo(_FakeWin(frames))
    assert seq == list(order) and "右→下→左→上" in info
    assert all(_mw_guishou.worm_lit_map(_guishou_rgb_frame(order)).values())
    assert not any(_mw_guishou.worm_lit_map(_guishou_rgb_frame()).values())

    # ② 成功路径：观看 → 按序点击 → 确认，标题未命中（窗口关闭进入战斗）
    clicks = []
    monkeypatch.setattr(_mw_guishou, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(_mw_guishou.time, "sleep", lambda s: None)
    monkeypatch.setattr(_mw_guishou, "log", lambda *a, **k: None)
    monkeypatch.setattr(_mw_guishou, "_record_demo",
                        lambda win, prefix="": (seq, "演示顺序"))
    spot_clicks = [_mw_guishou._worm(n)["click"] for n in seq]
    btn = _mw_guishou.GUISHOU_BTN_POS
    win = _FakeWin([Image.fromarray(_guishou_rgb_frame(seq))])
    labels = iter([("观看", None, ""), ("确认", None, "")])
    monkeypatch.setattr(_mw_guishou, "_wait_button_label",
                        lambda w, timeout=0: next(labels))
    monkeypatch.setattr(_mw_guishou, "_window_closed", lambda w: (True, None))
    ok, info = _mw_guishou.play_guishou(win)
    assert ok and "鬼手寻踪通过" in info
    assert clicks == [btn] + spot_clicks + [btn]

    # ③ 失败路径：窗口始终未关闭 → 第 2 次用重播按钮 ↻ 重看 → 3 次后失败
    clicks.clear()
    labels = iter([("观看", None, "")] + [("确认", None, "")] * 10)
    monkeypatch.setattr(_mw_guishou, "_window_closed", lambda w: (False, None))
    ok2, info2 = _mw_guishou.play_guishou(win)
    assert ok2 is False and "未通过" in info2
    assert clicks[0] == btn and clicks[1:5] == spot_clicks
    assert clicks[5] == btn and clicks[6] == _mw_guishou.GUISHOU_REPLAY_POS


# ---- 地狱永镇（鬼族高级，2026-12-30 实机标定）：坐标链接 + 狱守令两次用令 ----
def test_diyu_picker_dialog_and_two_use_flow(monkeypatch):
    """① 坐标链接=亮绿下划线（「狱守令」无下划线不点；无待办链接拒绝兜底）。

    ② 「麻烦少侠拿上这枚狱守令…」对话框点白色正文行「的封印。」，
    不点最宽行（会命中坐标链接只寻路不关框）。

    ③ 状态机：先位移稳定到达地狱迷宫一层 → 第 1 次用令（触发暗雷战斗）
    → 间隔+对话清掉后补用第 2 次 → 坐标链接变红点下一处/全部变红等任务
    消失；修补未生效限次重试用令；phase 0 触发词缺席复位。

    ④ 任务登记（高级·地狱永镇）与领取对话选项表。
    """
    # ④ 登记
    assert any(t["title"] == "地狱永镇" and t["level"] == "高级"
               for t in mingwang.CLAIM_TASKS)
    assert mingwang.DIALOG_OPTION_MAP.get(
        "少侠来得及时，请少侠助我加固地狱之封印。") == "谛听大人派我来帮您。"

    # ① 待办坐标链接（实测 mw5/mw8 两段：y270 x56..202 / y287 x24..170）
    monkeypatch.setattr(_mw_diyu.task_tracker, "track_content_region",
                        lambda img: (7, 227, 239, 557))
    frame = _diyu_rgb_frame()
    runs = _mw_diyu._diyu_pending_runs(frame)
    assert runs == [(270, 56, 202), (287, 24, 170)]
    assert _mw_diyu._diyu_link_point(frame) == (129, 262)
    sig_items = [("前往地狱迷宫一层(22，5)、", [20, 249, 209, 273], 1.0),
                 ("地狱迷宫一层(19,7)，使用", [20, 269, 221, 288], 1.0),
                 ("狱守令，修补地狱的封印。", [20, 283, 201, 307], 1.0)]
    assert _mw_diyu._diyu_green_picker(sig_items, frame) == (129, 262)
    red_frame = _diyu_rgb_frame(runs=())
    assert _mw_diyu._diyu_green_picker(sig_items, red_frame) \
        == _mw_diyu.task_tracker.PICK_FAIL
    mamen_items = [("马面遇到一些麻烦了，少侠可否助上一臂之力？",
                    [20, 249, 222, 273], 1.0)]
    assert _mw_diyu._diyu_green_picker(mamen_items, frame) is None

    # ② 特殊对话：点非链接正文行「的封印。」(469,409)
    clicks = []
    monkeypatch.setattr(_mw_diyu, "_click_dialog_text",
                        lambda w, pt, prefix="": clicks.append(tuple(pt)))
    monkeypatch.setattr(_mw_diyu, "log", lambda *a, **k: None)
    _mw_diyu._reset_diyu_state()
    dlg_items = [
        ("麻烦少侠拿上这枚狱守令，加固地狱迷宫一层（22，5)、"
         "地狱迷宫一层（19，7", [433, 378, 942, 404], 1.0),
        ("的封印。", [435, 397, 503, 421], 1.0),
    ]
    assert _mw_diyu._handle_diyu_dialog(object(), dlg_items, None) is True
    assert clicks == [(469, 409)]
    # 防抖：1s 内重复调用不再点击
    assert _mw_diyu._handle_diyu_dialog(object(), dlg_items, None) is True
    assert clicks == [(469, 409)]
    other_items = [("近来周边似乎有人鬼鬼祟祟，似乎在窥探地狱封印。",
                    [436, 382, 777, 400], 1.0)]
    assert _mw_diyu._handle_diyu_dialog(object(), other_items, None) is False

    # ③ 状态机
    state = _patch_diyu_sm(monkeypatch, pos=("地狱迷宫四层", 6, 19))
    win = object()
    f = state["frame"]
    poll = lambda: _mw_diyu._handle_diyu_yongzhen(win, [], f)  # noqa: E731
    assert poll() is False                      # 马面处：尚未见位移
    state["pos"] = ("地狱迷宫一层", 30, 20)     # 寻路启动（跨图位移）
    assert poll() is False
    state["pos"] = ("地狱迷宫一层", 22, 5)      # 到达封印点
    assert poll() is False and poll() is False
    assert state["uses"] == []
    assert poll() is True                       # 稳定 3 轮 → 第 1 次用令
    assert state["uses"] == ["狱守令"] and _mw_diyu._diyu_phase == 1
    assert poll() is False                      # 宽限内不补用
    _mw_diyu._diyu_use_at = time.time() - 20    # 战斗+对话已过（无对话框）
    assert poll() is True                       # 补用第 2 次（修补）
    assert state["uses"] == ["狱守令", "狱守令"]
    assert _mw_diyu._diyu_phase == 2
    # 修补后链接未变红：限次重试用令，次数用尽后停手
    _mw_diyu._diyu_use_at = time.time() - 20
    assert poll() is True
    assert len(state["uses"]) == 3 and _mw_diyu._diyu_use_retries == 1
    _mw_diyu._diyu_use_retries = _mw_diyu.DIYU_USE_RETRY_MAX
    _mw_diyu._diyu_use_at = time.time() - 20
    assert poll() is False and len(state["uses"]) == 3
    # 第一处链接变红（下划线少一段）→ 点剩余坐标链接并重新武装位移门
    f = _diyu_rgb_frame(runs=((287, 24, 170),))
    assert poll() is True
    assert state["clicks"] == [(97, 279)]
    assert _mw_diyu._diyu_phase == 0 and _mw_diyu._diyu_need_move is True
    # 全部变红 → phase 3 只等任务从追踪面板消失（follow 判定完成）
    f = _diyu_rgb_frame(runs=())
    _mw_diyu._diyu_phase = 2
    _mw_diyu._diyu_pending_at_click = 1
    _mw_diyu._diyu_use_at = time.time() - 20
    assert poll() is False and _mw_diyu._diyu_phase == 3
    # phase 0 触发词连续缺席 → 复位
    _mw_diyu._reset_diyu_state()
    monkeypatch.setattr(_mw_diyu, "_seal_sig", lambda items: "")
    for _ in range(_mw_diyu.DIYU_ABSENT_RESET):
        assert poll() is False
    _mw_diyu._reset_diyu_state()


def _diyu_rgb_frame(runs=((270, 56, 202), (287, 24, 170))):
    """合成 RGB 追踪帧：坐标链接亮绿下划线（红=已修补靠删段模拟）。"""
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    for y, x0, x1 in runs:
        frame[y, x0:x1 + 1] = (0, 255, 0)
    return frame


def _patch_diyu_sm(monkeypatch, pos=("地狱迷宫四层", 6, 19)):
    """地狱永镇状态机桩：位置/用令/点击/共享帧/对话可观察。"""
    state = {"pos": pos, "uses": [], "clicks": [],
             "frame": _diyu_rgb_frame()}
    monkeypatch.setattr(_mw_diyu, "_seal_sig",
                        lambda items: "前往地狱迷宫一层225地狱迷宫一层197"
                                      "使用狱守令修补地狱的封印")
    monkeypatch.setattr(_mw_diyu, "_seal_pos",
                        lambda w, items: state["pos"])
    monkeypatch.setattr(_mw_diyu, "_seal_dialog_blocking",
                        lambda w, items, img: (False, False))
    monkeypatch.setattr(_mw_diyu, "_bag_box_on_frame",
                        lambda w, items: False)
    monkeypatch.setattr(_mw_diyu, "human_click",
                        lambda w, x, y: state["clicks"].append((x, y)))
    monkeypatch.setattr(_mw_diyu, "log", lambda *a, **k: None)

    def _use(win, icon, label, threshold=0.8, find_timeout=10.0):
        state["uses"].append(label)
        return True, f"已使用{label}"

    monkeypatch.setattr(_mw_diyu, "_use_task_item", _use)
    _mw_diyu._reset_diyu_state()
    return state


# ---- 取人参果（仙族，2026-12-30 实机标定）：「摇落人参果」长按小游戏 ----
def test_renshenguo_arm_window_and_fail_retry(monkeypatch):
    """打坐选项 arm 窗口检测 → 长按 hold_catch + fail_detect 闭环。

    失败结果面板不自动关闭（标题+游戏失败双模板门控）：看门狗关面板 X
    后重点任务追踪绿字重走；items 门控非本任务零截帧；连续失败到上限
    停止自动重试；成功后 disarm 并清零失败计数。
    """
    state = {"play": [], "closed": [], "track": [], "fail": False,
             "ok": True}
    monkeypatch.setattr(_mw_rsg, "log", lambda *a, **k: None)
    monkeypatch.setattr(_mw_rsg, "is_in_battle", lambda w: False)
    monkeypatch.setattr(_mw_rsg, "_bgr_frame", lambda img: img)
    monkeypatch.setattr(_mw_rsg, "_rsg_fail_panel_present",
                        lambda bgr: state["fail"])
    monkeypatch.setattr(_mw_rsg.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (1.0, (706, 486)))

    class _W:
        def capture(self, force_activate=False):
            return np.zeros((831, 1378, 3), np.uint8)

    def _play(win, title, prefix="", label="", **kw):
        state["play"].append((title, label, kw))
        return state["ok"], "结果"

    monkeypatch.setattr(_mw_rsg._pochu_minigame, "play_pochufengyin", _play)
    _mw_rsg._reset_renshenguo_state()
    # ① 未 armed：不检测
    assert _mw_rsg._renshenguo_window_check(_W()) is False
    assert state["play"] == []
    # ② 打坐选项点击 → arm（其他选项不 arm）→ 窗口在场 → 长按闭环
    _mw_rsg._arm_renshenguo_check("我路过，溜达溜达。")
    assert _mw_rsg._rsg_armed_at == 0.0
    _mw_rsg._arm_renshenguo_check(_mw_rsg.RSG_ARM_OPTION)
    assert _mw_rsg._rsg_armed_at > 0
    assert _mw_rsg._renshenguo_window_check(_W()) is True
    assert len(state["play"]) == 1
    title, label, kw = state["play"][0]
    assert title == _mw_rsg.RSG_TITLE_ICON and label == "摇落人参果"
    assert kw == {"hold": True, "action_icon": _mw_rsg.RSG_HOLD_ICON,
                  "hold_catch": True, "fail_detect": True}
    assert _mw_rsg._rsg_armed_at == 0.0        # 成功 disarm
    # ③ 失败面板看门狗：items 门控 → 关面板 + 点追踪绿字重走
    monkeypatch.setattr(_mw_rsg, "_close_rsg_fail_panel",
                        lambda win: (state["closed"].append(1) or True,
                                     "已关闭"))
    monkeypatch.setattr(_mw_rsg.task_tracker, "track_task",
                        lambda w, t, **k: (state["track"].append(t) or True,
                                           "已点击"))
    state["fail"] = True
    other_items = [("看看五庄观的清风遇到什么麻烦了。",
                    [20, 250, 220, 272], 1.0)]
    assert _mw_rsg._maybe_retry_renshenguo_fail(_W(), other_items) is False
    assert state["closed"] == []
    items = [("[日常]取人参果[山河名望]", [17, 230, 206, 254], 0.99)]
    assert _mw_rsg._maybe_retry_renshenguo_fail(_W(), items) is True
    assert state["closed"] == [1]
    assert state["track"] == [mingwang.TASK_TITLE]
    assert _mw_rsg._rsg_fail_streak == 1
    # 连续失败到上限：停止自动重试（不再关面板/重点链接）
    _mw_rsg._rsg_fail_streak = _mw_rsg.RSG_FAIL_RETRY_MAX
    _mw_rsg._rsg_fail_watch_at = 0.0
    assert _mw_rsg._maybe_retry_renshenguo_fail(_W(), items) is False
    assert state["closed"] == [1]
    _mw_rsg._reset_renshenguo_state()


# ---- 不灭明灯（鬼族高级，2026-12-30 实机标定）：地下鬼岛轮换鬼水汲取 ----
MD_SIG_ITEMS = [
    ("·[日常]不灭明灯[山河名望]", [21, 232, 202, 250], 0.964),
    ("前往地下鬼岛处，汲取东方鬼", [23, 252, 220, 271], 1.0),
    ("水和南方鬼水。", [22, 269, 125, 288], 1.0),
    ("当前状态：东方鬼水0/2份，", [21, 285, 215, 306], 1.0),
    ("南方鬼水0/1份。", [22, 303, 134, 322], 1.0),
]


def _patch_md_sm(monkeypatch, pos=("兰若寺", 144, 80)):
    """不灭明灯状态机桩：位置/提示框/点击/对话框选项可观察。"""
    state = {"pos": pos, "clicks": [], "toast": [], "options": []}
    monkeypatch.setattr(
        _mw_mingdeng, "_seal_sig",
        lambda items: "不灭明灯山河名望前往地下鬼岛处汲取东方鬼水和南方鬼水")
    monkeypatch.setattr(_mw_mingdeng, "_seal_pos",
                        lambda w, items: state["pos"])
    monkeypatch.setattr(_mw_mingdeng, "_seal_dialog_blocking",
                        lambda w, items, img: (False, False))
    monkeypatch.setattr(_mw_mingdeng, "_md_toast_items",
                        lambda w, items: state["toast"])
    monkeypatch.setattr(_mw_mingdeng, "_md_label_point",
                        lambda w, items: _mw_mingdeng.MD_LABEL_FALLBACK)
    monkeypatch.setattr(_mw_mingdeng, "human_click",
                        lambda w, x, y: state["clicks"].append((x, y)))
    monkeypatch.setattr(_mw_mingdeng, "log", lambda *a, **k: None)

    def _opt(win, items, img, text, prefix=""):
        state["options"].append(text)
        return True

    monkeypatch.setattr(_mw_mingdeng, "_click_green_option_once", _opt)
    _mw_mingdeng._reset_mingdeng_state()
    return state


def test_mingdeng_picker_dialog_and_collect_flow(monkeypatch):
    """① 登记（高级·不灭明灯）与兰若寺开场选项/跳过台词表。

    ② green_picker：汲取阶段只点「地下鬼岛」绿字（「东方鬼水」「南方
    鬼水」绿字说明不得点）；集满拒绝兜底；兰若寺阶段返回 None 交默认选择。

    ③ 回放对话只点白字行「方寸水壶」；鬼水对话需要则「汲取X方鬼水。」
    不需要则「哇好冷的水」；防抖；非鬼水对话不拦截。

    ④ 状态机：到达地下鬼岛前不动作 → 到达进入收集期 → 提示框播报所需
    方位才点浮名标签（防抖）→ 不需要的方位不点 → 全部集满进入终态不再
    点 → 触发词连续缺席复位。
    """
    # ① 登记与对话表
    assert any(t["title"] == "不灭明灯" and t["level"] == "高级"
               for t in mingwang.CLAIM_TASKS)
    assert mingwang.DIALOG_OPTION_MAP.get(
        "业火灯近日燃烧的越来越猛烈了") == "谛听大人派我前来帮忙。"
    assert mingwang.DIALOG_SKIP_TEXTS.get("我兰若寺湖水能缓和业火之力") == 1

    # ② green_picker
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert _mw_mingdeng._mingdeng_green_picker(MD_SIG_ITEMS, frame) \
        == (83, 261)
    _mw_mingdeng._md_phase = 2
    assert _mw_mingdeng._mingdeng_green_picker(MD_SIG_ITEMS, frame) \
        == _mw_mingdeng.task_tracker.PICK_FAIL
    _mw_mingdeng._md_phase = 0
    lanruo = [("兰若寺大师姐正在请求少侠帮助，", [20, 250, 222, 273], 1.0)]
    assert _mw_mingdeng._mingdeng_green_picker(lanruo, frame) is None

    # ③ 回放对话：只点白字行「方寸水壶」子串中心 (478,409)
    dlg_clicks = []
    monkeypatch.setattr(_mw_mingdeng, "_click_dialog_text",
                        lambda w, pt, prefix="": dlg_clicks.append(tuple(pt)))
    monkeypatch.setattr(_mw_mingdeng, "log", lambda *a, **k: None)
    replay = [
        ("兰若寺大师姐", [441, 350, 548, 370], 1.0),
        ("请少侠前往地下鬼岛处，汲取2份东方鬼水和1份南方鬼水，等你找到鬼水，",
         [437, 381, 933, 402], 1.0),
        ("这方寸水壶便有用了。", [436, 399, 579, 419], 1.0),
    ]
    now = time.time()
    assert _mw_mingdeng._handle_md_replay_dialog(
        object(), replay, None, now) is True
    assert dlg_clicks == [(478, 409)]
    assert _mw_mingdeng._handle_md_replay_dialog(
        object(), replay, None, now + 0.1) is True   # 防抖不重复点
    assert dlg_clicks == [(478, 409)]

    # 鬼水对话：状态需要东方 → 点「汲取东方鬼水」；不需要 → 点「哇好冷的水」
    state = _patch_md_sm(monkeypatch)
    _mw_mingdeng._md_status = {"东方": (0, 2), "南方": (0, 1)}
    wdlg = [
        ("东方鬼水", [457, 348, 532, 370], 1.0),
        ("东方鬼水已经凝聚而成，携带着大量鬼岛的冰寒之气，请将其吸入方寸水壶",
         [437, 381, 940, 402], 1.0),
        ("之中！", [436, 397, 481, 418], 0.99),
        ("汲取东方鬼水。", [437, 419, 537, 437], 1.0),
        ("哇好冷的水，我害怕！", [436, 435, 584, 455], 0.99),
    ]
    now = time.time()
    assert _mw_mingdeng._handle_md_water_dialog(
        object(), wdlg, None, now) is True
    assert state["options"] == ["汲取东方鬼水"]
    assert _mw_mingdeng._handle_md_water_dialog(
        object(), wdlg, None, now + 0.1) is True    # 防抖
    assert state["options"] == ["汲取东方鬼水"]
    state["options"].clear()
    _mw_mingdeng._md_option_click_at = 0.0
    _mw_mingdeng._md_option_clicks = 0
    _mw_mingdeng._md_status = {"东方": (2, 2), "南方": (0, 1)}
    assert _mw_mingdeng._handle_md_water_dialog(
        object(), wdlg, None, now) is True
    assert state["options"] == ["哇好冷的水"]
    # 非鬼水对话（兰若寺湖水台词）不拦截
    lanruo_dlg = [
        ("我兰若寺湖水能缓和业火之力，寻常水脉不可替代，唯有地下鬼岛的鬼水能",
         [437, 381, 940, 402], 1.0),
        ("暂时起到代替作用，就劳烦少侠走一趟了。", [437, 398, 719, 418], 1.0),
    ]
    assert _mw_mingdeng._handle_md_water_dialog(
        object(), lanruo_dlg, None, now) is False

    # ④ 状态机
    state = _patch_md_sm(monkeypatch, pos=("兰若寺", 144, 80))
    win = object()
    assert _mw_mingdeng._handle_mingdeng(win, MD_SIG_ITEMS, None) is False
    assert _mw_mingdeng._md_phase == 0
    state["pos"] = ("地下鬼岛", 1, 137)
    assert _mw_mingdeng._handle_mingdeng(win, MD_SIG_ITEMS, None) is False
    assert _mw_mingdeng._md_phase == 1          # 到达进入收集期
    assert _mw_mingdeng._md_status == {"东方": (0, 2), "南方": (0, 1)}
    # 西方鬼水经过（不需要）→ 不点
    state["toast"] = [("！现在西方鬼水过来了！", [540, 446, 699, 466], 1.0)]
    assert _mw_mingdeng._handle_mingdeng(win, MD_SIG_ITEMS, None) is False
    assert state["clicks"] == []
    # 东方鬼水经过且未集满 → 点 NPC 浮名标签，防抖内不重复点
    state["toast"] = [("！现在东方鬼水过来了！", [540, 446, 699, 466], 1.0)]
    assert _mw_mingdeng._handle_mingdeng(win, MD_SIG_ITEMS, None) is True
    assert state["clicks"] == [_mw_mingdeng.MD_LABEL_FALLBACK]
    assert _mw_mingdeng._handle_mingdeng(win, MD_SIG_ITEMS, None) is False
    assert state["clicks"] == [_mw_mingdeng.MD_LABEL_FALLBACK]
    # 状态全部集满 → phase 2 不再点任何鬼水（等 follow 判定任务消失）
    _mw_mingdeng._md_label_click_at = 0.0
    done_items = MD_SIG_ITEMS[:2] + [
        ("当前状态：东方鬼水2/2份，", [21, 285, 215, 306], 1.0),
        ("南方鬼水1/1份。", [22, 303, 134, 322], 1.0),
    ]
    assert _mw_mingdeng._handle_mingdeng(win, done_items, None) is False
    assert _mw_mingdeng._md_phase == 2
    assert _mw_mingdeng._handle_mingdeng(win, done_items, None) is False
    assert state["clicks"] == [_mw_mingdeng.MD_LABEL_FALLBACK]
    # 触发词连续缺席 → 复位
    monkeypatch.setattr(_mw_mingdeng, "_seal_sig", lambda items: "")
    for _ in range(_mw_mingdeng.MD_ABSENT_RESET):
        assert _mw_mingdeng._handle_mingdeng(win, [], None) is False
    assert _mw_mingdeng._md_phase == 0 and _mw_mingdeng._md_status is None
    _mw_mingdeng._reset_mingdeng_state()


# ---- 钓者丹心（人族中级，2026-12-30 实机标定）：姜小丫链接 + 钓鱼长按小游戏 ----
DZ_SIG_ITEMS = [
    ("·[日常]钓者丹心[山河名望]", [15, 229, 206, 253], 0.98),
    ("找到姜小丫，讨要几株莲星草", [20, 248, 222, 275], 1.0),
]


def test_diaozhe_picker_arm_window_and_fail_retry(monkeypatch):
    """① 登记（中级·钓者丹心）与翠花/姜小丫对话选项表。

    ② green_picker：讨要莲星草阶段只点「姜小丫」导航绿字（「莲星草」
    物品说明链接不得点）；读不到拒绝行级兜底；翠花阶段返回 None。

    ③ 「看我的吧！」arm 窗口检测 → 长按 hold_catch + fail_detect 闭环；
    失败看门狗等对话退场、关失败面板（若仍在）后重点任务追踪「姜小丫」
    绿字重走；连续失败到上限停止自动重试；成功后 disarm 并清零计数。
    """
    # ① 登记与对话表
    assert any(t["title"] == "钓者丹心" and t["level"] == "中级"
               for t in mingwang.CLAIM_TASKS)
    assert mingwang.DIALOG_OPTION_MAP.get(
        "药园里那些平时没有毒性的药草") == "是瑶姬大人遣我过来帮忙的。"
    assert mingwang.DIALOG_OPTION_MAP.get("小鱼儿呀小鱼儿") == "看我的吧！"

    # ② green_picker（实测下划线 y=270 x54..98 → 点 (76, 268)）
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    frame[270, 54:99] = (0, 255, 0)
    assert _mw_diaozhe._dz_green_picker(DZ_SIG_ITEMS, frame) == (76, 268)
    # 触发词在但「姜小丫」链接未读出 → 拒绝行级兜底（防误点莲星草）
    no_link = [("讨要几株莲星草", [20, 248, 160, 275], 1.0)]
    assert _mw_diaozhe._dz_green_picker(no_link, frame) \
        == _mw_diaozhe.task_tracker.PICK_FAIL
    cuihua = [("看看女儿村的翠花遇到什么麻烦了", [19, 248, 223, 289], 1.0)]
    assert _mw_diaozhe._dz_green_picker(cuihua, frame) is None

    # ③ armed 窗口检测与失败重试
    state = {"play": [], "closed": [], "track": [], "fail": False, "ok": True,
             "panel": True}
    monkeypatch.setattr(_mw_diaozhe, "log", lambda *a, **k: None)
    monkeypatch.setattr(_mw_diaozhe, "is_in_battle", lambda w: False)
    monkeypatch.setattr(_mw_diaozhe, "_bgr_frame", lambda img: img)
    monkeypatch.setattr(_mw_diaozhe, "_dz_fail_panel_present",
                        lambda bgr: state["fail"])
    monkeypatch.setattr(_mw_diaozhe._pochu_minigame, "pochu_panel_present",
                        lambda bgr, icon: state["panel"])
    monkeypatch.setattr(_mw_diaozhe.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (1.0, (706, 488)))
    monkeypatch.setattr(_mw_diaozhe, "dialog_frame_score",
                        lambda img: 0.0)

    class _W:
        def capture(self, force_activate=False):
            return np.zeros((831, 1378, 3), np.uint8)

    def _play(win, title, prefix="", label="", **kw):
        state["play"].append((title, label, kw))
        return state["ok"], ("钓者丹心游戏失败" if not state["ok"] else "结果")

    monkeypatch.setattr(_mw_diaozhe._pochu_minigame, "play_pochufengyin",
                        _play)
    _mw_diaozhe._reset_diaozhe_state()
    # 未 armed：不检测
    assert _mw_diaozhe._diaozhe_window_check(_W()) is False
    # 「看我的吧！」选项点击 → arm（其他选项不 arm）→ 窗口在场 → 长按闭环
    _mw_diaozhe._arm_diaozhe_check("我路过，溜达溜达。")
    assert _mw_diaozhe._dz_armed_at == 0.0
    _mw_diaozhe._arm_diaozhe_check(_mw_diaozhe.DZ_ARM_OPTION)
    assert _mw_diaozhe._dz_armed_at > 0
    assert _mw_diaozhe._diaozhe_window_check(_W()) is True
    assert len(state["play"]) == 1
    title, label, kw = state["play"][0]
    assert title == _mw_diaozhe.DZ_TITLE_ICON and label == "钓者丹心"
    assert kw == {"hold": True, "action_icon": _mw_diaozhe.DZ_HOLD_ICON,
                  "hold_catch": True, "fail_detect": True}
    assert _mw_diaozhe._dz_armed_at == 0.0        # 成功 disarm
    # 判负：disarm 并安排重试
    _mw_diaozhe._arm_diaozhe_check(_mw_diaozhe.DZ_ARM_OPTION)
    _mw_diaozhe._dz_last_check = 0.0          # 绕过检测限频
    state["ok"] = False
    assert _mw_diaozhe._diaozhe_window_check(_W()) is True
    assert _mw_diaozhe._dz_armed_at == 0.0
    assert _mw_diaozhe._dz_retry_at > 0
    assert _mw_diaozhe._dz_fail_streak == 1
    # 看门狗：items 门控 → 等对话退场 → 关失败面板（若仍在）→ 点追踪重走
    monkeypatch.setattr(_mw_diaozhe, "_close_dz_fail_panel",
                        lambda win: (state["closed"].append(1) or True,
                                     "已关闭"))
    monkeypatch.setattr(_mw_diaozhe.task_tracker, "track_task",
                        lambda w, t, **k: (state["track"].append(t) or True,
                                           "已点击"))
    other_items = [("看看女儿村的翠花遇到什么麻烦了", [20, 250, 220, 272], 1.0)]
    assert _mw_diaozhe._maybe_retry_diaozhe_fail(_W(), other_items) is False
    assert state["closed"] == []
    state["fail"] = True
    _mw_diaozhe._dz_retry_at = time.time() - 1.0
    _mw_diaozhe._dz_retry_watch_at = 0.0
    assert _mw_diaozhe._maybe_retry_diaozhe_fail(_W(), DZ_SIG_ITEMS) is True
    assert state["closed"] == [1]
    assert state["track"] == [mingwang.TASK_TITLE]
    # 连续失败到上限：停止自动重试（不再安排重走）
    _mw_diaozhe._dz_fail_streak = _mw_diaozhe.DZ_FAIL_RETRY_MAX
    _mw_diaozhe._schedule_dz_retry()
    assert _mw_diaozhe._dz_retry_at == 0.0
    _mw_diaozhe._reset_diaozhe_state()


# ---- 紊乱兽元（魔族中级，2026-12-31/2027-01-01 实机标定）：坐标链接 →
# ---- 狮驼岭(100,38) 点紊乱兽元 → 化兽珠净化战斗（十字 + 最少回合） ----

WL_SIG_ITEMS = [
    ("·[日常]紊乱兽元[山河名望]", [14, 232, 204, 252], 0.97),
    ("请少侠前往狮驼岭(100，38)", [21, 250, 219, 273], 0.96),
    ("处，进入战斗后使用化兽珠", [21, 267, 222, 290], 0.98),
    ("驱除紊乱兽元。", [21, 284, 125, 307], 0.99),
]


def test_wenluan_picker_parse_battle_arrival_and_target(monkeypatch):
    """① green_picker：只点坐标链接下划线（「化兽珠」纯绿字严禁点击），
    无下划线返回 PICK_FAIL 拒绝行级兜底；非触发阶段回退引擎默认。
    ② 目标解析：原文「前往狮驼岭(100,38)」→ (地名, 坐标)，坐标读不出时
    只认已知地图名兜底。
    ③ 名字标签 一/二/三 → HP 1/2/3（抗形近误读），站形补齐。
    ④ 净化战斗计划：开场读 HP → 十字最少回合序列 → 化兽珠 → 防御循环；
    出手被吞不扣血（下回合重打同一目标）；复位只撤本模块战斗计划。
    ⑤ 到达状态机：位移门（对话吞点击不误判）→ 到达狮驼岭[100,38] →
    phase 1 找标签点击；看不到（被人物挡住）先右击地面走开一步。
    """
    # ① green_picker
    other = [("看看盘丝洞的盘丝娘娘有啥需要帮忙的", [20, 248, 223, 274], 1.0)]
    assert _mw_wl._wl_green_picker(other, np.zeros((831, 1378, 3),
                                                 np.uint8)) is None
    monkeypatch.setattr(_mw_wl, "_wl_pending_runs",
                        lambda img: [(270, 102, 216)])
    assert _mw_wl._wl_green_picker(WL_SIG_ITEMS, None) == (159, 262)
    monkeypatch.setattr(_mw_wl, "_wl_pending_runs", lambda img: [])
    assert _mw_wl._wl_green_picker(WL_SIG_ITEMS, None) == (
        _mw_wl.task_tracker.PICK_FAIL)
    # ② 目标解析
    assert _mw_wl._wl_parse_target(WL_SIG_ITEMS) == ("狮驼岭", (100, 38))
    garbled = [("请少侠前往狮驼岭处，进入战斗后使用化兽珠",
                [21, 250, 222, 290], 0.95)]
    assert _mw_wl._wl_parse_target(garbled) == ("狮驼岭", None)
    assert _mw_wl._wl_parse_target(other) is None
    # ③ 标签解析与站形补齐
    lf = _mw_wl._wl_label_from_items
    assert lf([("一紊乱兽元", [0, 0, 80, 20], 0.9)]) == 1
    assert lf([("二紊乱兽元", [0, 0, 80, 20], 0.9)]) == 2
    assert lf([("三紊乱兽元", [0, 0, 80, 20], 0.9)]) == 3
    assert lf([("一素乱兽元", [0, 0, 80, 20], 0.9)]) == 1
    assert lf([("紊乱兽元", [0, 0, 80, 20], 0.9)]) is None
    assert lf([("一夫当关", [0, 0, 80, 20], 0.9)]) is None
    # 8 怪站形 0 2 1 2 0 / 1 1 3 1 1：仅 L1/L3 读「二」、R2 读「三」即可唯一锁定
    grid = {(r, c): None for r in range(2) for c in range(5)}
    grid[(0, 1)] = 2
    grid[(0, 3)] = 2
    grid[(1, 2)] = 3
    hp, matched = _mw_wl._wl_snap_to_formations(grid)
    assert matched == 3
    assert hp == {(0, 0): 0, (0, 1): 2, (0, 2): 1, (0, 3): 2, (0, 4): 0,
                  (1, 0): 1, (1, 1): 1, (1, 2): 3, (1, 3): 1, (1, 4): 1}
    # 8 怪站形 1 2 1 2 1 / 1 0 1 0 1（L0 一 L1 二 仍能锁定）
    grid2 = {(r, c): None for r in range(2) for c in range(5)}
    grid2[(0, 0)] = 1
    grid2[(0, 1)] = 2
    hp2, _m = _mw_wl._wl_snap_to_formations(grid2)
    assert hp2[(0, 4)] == 1 and hp2[(1, 1)] == 0 and hp2[(1, 2)] == 1
    # 10 怪全 1 站形
    grid3 = {(r, c): 1 for r in range(2) for c in range(5)}
    hp3, matched3 = _mw_wl._wl_snap_to_formations(grid3)
    assert matched3 == 10 and all(v == 1 for v in hp3.values())


    # ④ 净化战斗计划 → 化兽珠 → 防御循环；⑤ 到达状态机 → phase 1 找目标标签
    from src.device import battle as battle_lib
    hp0 = {(0, 0): 0, (0, 1): 2, (0, 2): 1, (0, 3): 2, (0, 4): 0,
           (1, 0): 1, (1, 1): 1, (1, 2): 3, (1, 3): 1, (1, 4): 1}
    _mw_wl._reset_wenluan_state()
    monkeypatch.setattr(_mw_wl, "log", lambda *a, **k: None)
    monkeypatch.setattr(_mw_wl.battle_lib, "cancel_auto", lambda win: False)
    monkeypatch.setattr(_mw_wl, "_wl_read_hp", lambda win: dict(hp0))
    pearl_calls = []
    results = iter([False, True, True, True])  # 第 1 次出手被吞

    def _use(win, cell):
        pearl_calls.append(cell)
        return next(results)

    monkeypatch.setattr(_mw_wl, "_wl_use_pearl", _use)
    defended = []
    monkeypatch.setattr(_mw_wl, "_wl_defend",
                        lambda win: defended.append(1) or True)
    char_n = {"n": 0}

    def _wait(win, want, timeout, allow_end=True, cancel_state=None):
        if want == "char":
            char_n["n"] += 1
            return "char" if char_n["n"] <= 4 else "ended"
        return "beast"

    monkeypatch.setattr(_mw_wl, "_wl_wait_phase", _wait)
    monkeypatch.setattr(_mw_wl.time, "sleep", lambda s: None)
    assert _mw_wl.run_wenluan_battle(object()) is True
    # 0 2 1 2 0 / 1 1 3 1 1 的十字最少回合序列 = L2 → R1 → R3；第 1 次被吞重打
    assert pearl_calls == [(0, 2), (0, 2), (1, 1), (1, 3)]
    assert len(defended) == 4
    # 复位：只撤本模块计划，不动别的计划
    battle_lib.set_battle_plan({"kind": _mw_wl.WL_PLAN_KIND,
                                "handler": lambda w: None})
    _mw_wl._reset_wenluan_state()
    assert battle_lib.battle_plan() is None
    battle_lib.set_battle_plan({"kind": "other", "handler": lambda w: None})
    _mw_wl._reset_wenluan_state()
    assert (battle_lib.battle_plan() or {}).get("kind") == "other"
    battle_lib.clear_battle_plan()

    # ⑤ 到达状态机 → phase 1 找目标标签
    _mw_wl._reset_wenluan_state()
    monkeypatch.setattr(_mw_wl, "log", lambda *a, **k: None)
    monkeypatch.setattr(_mw_wl, "_seal_dialog_blocking",
                        lambda win, items, img: (False, False))
    poses = iter([("盘丝洞", 25, 39), ("盘丝洞", 25, 39), ("盘丝洞", 30, 12),
                  ("狮驼岭", 100, 38), ("狮驼岭", 100, 38),
                  ("狮驼岭", 100, 38)])
    monkeypatch.setattr(_mw_wl, "_seal_pos",
                        lambda win, items: next(poses))
    frame = np.zeros((831, 1378, 3), np.uint8)
    # 前两轮原地不动（对话期间）→ 不判到达；见位移后到狮驼岭稳定 3 轮 → 到达
    assert _mw_wl._wl_step_arrival(object(), WL_SIG_ITEMS, frame, 0.0) is False
    assert _mw_wl._wl_step_arrival(object(), WL_SIG_ITEMS, frame, 1.0) is False
    assert _mw_wl._wl_step_arrival(object(), WL_SIG_ITEMS, frame, 2.0) is False
    assert _mw_wl._wl_step_arrival(object(), WL_SIG_ITEMS, frame, 3.0) is False
    assert _mw_wl._wl_step_arrival(object(), WL_SIG_ITEMS, frame, 4.0) is False
    assert _mw_wl._wl_step_arrival(object(), WL_SIG_ITEMS, frame, 5.0) is True
    assert _mw_wl._wl_phase == 1
    assert _mw_wl._wl_map == "狮驼岭" and _mw_wl._wl_coord == (100, 38)
    # phase 1：找不到标签 → 右击地面走开一步；找到 → 点标签上方
    clicks = []
    monkeypatch.setattr(_mw_wl, "human_click",
                        lambda w, x, y, button="primary":
                        clicks.append((x, y, button)))
    monkeypatch.setattr(_mw_wl, "_seal_frame",
                        lambda win, items: (frame, frame))
    monkeypatch.setattr(_mw_wl, "_wl_locate_target", lambda img: None)
    assert _mw_wl._wl_step_find_target(object(), WL_SIG_ITEMS, frame,
                                       11.0) is True
    assert clicks == [(760, 470, "secondary")]
    monkeypatch.setattr(_mw_wl, "_wl_locate_target",
                        lambda img: (884, 473))
    assert _mw_wl._wl_step_find_target(object(), WL_SIG_ITEMS, frame,
                                       20.0) is True
    assert clicks[-1] == (884, 473, "primary")
    _mw_wl._reset_wenluan_state()


# ---- 兰若灯火（初级，2027-01-01 实机标定）：兰若寺大师姐 → 清理灯笼小游戏 ----

def test_lanruo_register_dialog_and_arm(monkeypatch):
    """① 登记（初级·兰若灯火）与对话表/skip 台词。

    ② 点「少侠可以开始清理灯笼了吗。」→「我已经准备好了」才 arm 小游戏
    面板检测（沙海迷踪同选项不误 arm）；「库存的灯笼都发霉了」选
    「谛听大人派我过来帮忙。」。

    ③ 新任务领取复位 armed（防上一轮状态残留）。
    """
    assert any(t["title"] == "兰若灯火" and t["level"] == "初级"
               for t in mingwang.CLAIM_TASKS)
    assert mingwang.DIALOG_OPTION_MAP.get("库存的灯笼都发霉了") \
        == "谛听大人派我过来帮忙。"
    assert mingwang.DIALOG_OPTION_MAP.get("少侠可以开始清理灯笼了吗") \
        == _mw_lr.LR_ARM_OPTION
    for text in ("请少侠前去协助兰若寺大师姐", "一批库存的灯笼无人看管",
                 "当少侠准备好时", "好像清理的不是很干净",
                 "这批库存的灯笼都清理成功了"):
        assert mingwang.DIALOG_SKIP_TEXTS.get(text) == 1, text

    clicked = []
    monkeypatch.setattr(
        mingwang, "_click_green_option_once",
        lambda *a, **k: clicked.append(a[3]) or True)
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    _mw_lr._reset_lanruo_state()
    start_dlg = [
        ("兰若寺大师姐", [437, 350, 548, 370], 1.0),
        ("少侠可以开始清理灯笼了吗。", [436, 381, 628, 401], 1.0),
        ("我已经准备好了。", [437, 402, 548, 421], 1.0),
        ("我还得再准备一会儿。", [436, 419, 583, 438], 1.0),
    ]
    assert mingwang._click_known_dialog_option(
        object(), start_dlg, frame) is True
    assert clicked == ["我已经准备好了"]
    assert _mw_lr._lr_armed_at > 0
    # 沙海迷踪「我已经准备好了」选项不 arm 兰若灯火（armed 仅由本任务对话置位）
    _mw_lr._reset_lanruo_state()
    clicked.clear()
    shahai_dlg = [
        ("少侠准备好清理地图了吗？", [437, 381, 660, 401], 1.0),
        ("我已经准备好了", [437, 402, 548, 421], 1.0),
    ]
    assert mingwang._click_known_dialog_option(
        object(), shahai_dlg, frame) is True
    assert clicked == ["我已经准备好了"]
    assert _mw_lr._lr_armed_at == 0.0
    # 开场对话「库存的灯笼都发霉了」→ 谛听大人派我过来帮忙。
    clicked.clear()
    open_dlg = [
        ("兰若寺大师姐", [436, 350, 549, 371], 1.0),
        ("库存的灯笼都发霉了，得找人帮忙清理一下。",
         [437, 381, 733, 400], 1.0),
        ("为什么兰若寺的弟子都用灯笼呢？", [436, 399, 660, 422], 0.997),
        ("谛听大人派我过来帮忙。", [435, 416, 598, 440], 0.988),
        ("我只是路过，不关我事。", [436, 435, 597, 454], 1.0),
    ]
    assert mingwang._click_known_dialog_option(
        object(), open_dlg, frame) is True
    assert clicked == ["谛听大人派我过来帮忙。"]
    # 新任务领取复位 armed
    _mw_lr._arm_lanruo_check()
    monkeypatch.setattr(mingwang, "_dismiss_claim_dialog",
                        lambda w: (False, "无领取对话框"))
    monkeypatch.setattr(mingwang, "_resume_tracking",
                        lambda w: (True, "ok", True))
    ok, _info, seen = mingwang._post_claim_flow(object())
    assert ok and seen
    assert _mw_lr._lr_armed_at == 0.0


# ---- 清藤苏生（初级，2027-01-01 实机标定）：蓬莱掌门 → 空玉瓶接灵泉 → 枯藤 ----

QT_SIG_ITEMS = [
    ("·[日常]清藤苏生[山河名望]", [14, 232, 204, 254], 0.97),
    ("前往灵泉之下，使用背包中的", [21, 251, 221, 271], 0.99),
    ("空玉瓶接取灵泉吧。", [23, 269, 154, 287], 0.99),
]


def test_qingteng_register_picker_and_item_flow(monkeypatch):
    """① 登记（初级·清藤苏生）/对话表/skip 台词；沧浪君台词与追踪同文
    不得进 skip 表（行走中会点屏取消寻路）。

    ② green_picker：只点「灵泉之下」导航绿字（下划线吸附；「空玉瓶」物品
    链接严禁点击），无下划线拒绝行级兜底，非触发阶段回退引擎默认。

    ③ 位移门：原地不动先重点链接不误用瓶；位移后稳定 3 轮 → 到达瀛洲
    用空玉瓶一次 → phase 1（追踪未切换宽限后限次重试）；追踪切到浇灌
    阶段（触发词消失 5 轮）→ 状态复位。
    """
    # ① 登记与对话表
    assert any(t["title"] == "清藤苏生" and t["level"] == "初级"
               for t in mingwang.CLAIM_TASKS)
    assert mingwang.DIALOG_OPTION_MAP.get("甘霖滋养万物") == "<山河名望>"
    assert mingwang.DIALOG_OPTION_MAP.get(
        "龙首木的藤蔓竟然开始有枯萎之状") == "发生何事？"
    assert mingwang.DIALOG_OPTION_MAP.get("一根枯黄的藤蔓") == "将灵泉倾倒其上"
    for text in ("少侠，大事不好", "如果藤蔓全部枯萎了会怎么样",
                 "昔年龙首木将蓬莱岛抬起", "这么严重", "万幸藤蔓枯萎的速度"):
        assert mingwang.DIALOG_SKIP_TEXTS.get(text) == 1, text
    assert "蓬莱掌门似乎遇上了麻烦" not in mingwang.DIALOG_SKIP_TEXTS

    # ② green_picker（实测下划线 y=270 x54..83）
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    frame[270, 54:84] = (0, 255, 0)
    pt = _mw_qt._qt_green_picker(QT_SIG_ITEMS, frame)
    assert pt is not None and abs(pt[0] - 69) <= 8 and abs(pt[1] - 266) <= 8
    # 触发词在但「灵泉之下」链接行未读出（只剩空玉瓶物品链接行）→ 拒绝
    # 行级兜底等待重试（防误点空玉瓶物品说明）
    only_bottle = [
        ("·[日常]清藤苏生[山河名望]", [14, 232, 204, 254], 0.97),
        ("空玉瓶接取灵泉吧。", [23, 269, 154, 287], 0.99),
    ]
    no_underline = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert _mw_qt._qt_green_picker(only_bottle, no_underline) \
        == _mw_qt.task_tracker.PICK_FAIL
    other = [("蓬莱掌门似乎遇上了麻烦，快去", [19, 249, 222, 272], 0.99)]
    assert _mw_qt._qt_green_picker(other, frame) is None

    # ③ 到达 → 用空玉瓶 → 追踪切换复位
    state = {"pos": None, "used": [], "clicks": []}
    monkeypatch.setattr(_mw_qt, "log", lambda *a, **k: None)
    monkeypatch.setattr(_mw_qt, "_seal_dialog_blocking",
                        lambda w, items, img: (False, False))
    monkeypatch.setattr(_mw_qt, "_seal_pos",
                        lambda win, items: state["pos"])
    monkeypatch.setattr(_mw_qt, "human_click",
                        lambda w, x, y: state["clicks"].append((x, y)))

    def _use(win, icon, label, threshold, timeout):
        state["used"].append((icon, label, threshold))
        return True, f"已使用{label}"

    monkeypatch.setattr(_mw_qt, "_use_task_item", _use)
    _mw_qt._reset_qingteng_state()
    img = np.zeros((831, 1378, 3), np.uint8)
    # 原地不动 5 轮（蓬莱掌门对话点）：第 4 轮重点「灵泉之下」链接，不误用瓶
    state["pos"] = ("瀛洲", 85, 64)
    for _ in range(5):
        _mw_qt._handle_qingteng(object(), QT_SIG_ITEMS, img)
    assert state["used"] == []
    assert len(state["clicks"]) == 1
    # 见位移后稳定 3 轮 → 到达瀛洲灵泉之下并用瓶一次
    state["pos"] = ("瀛洲", 145, 48)
    for _ in range(4):
        _mw_qt._handle_qingteng(object(), QT_SIG_ITEMS, img)
    assert len(state["used"]) == 1
    assert state["used"][0][1] == "空玉瓶"
    assert state["used"][0][2] == _mw_qt.QT_ITEM_THRESHOLD
    assert _mw_qt._qt_phase == 1
    # 用瓶后追踪未切换：宽限内不重试；宽限+间隔过后重试一次（限次）
    _mw_qt._qt_use_at = time.time() - 1.0
    assert _mw_qt._handle_qingteng(object(), QT_SIG_ITEMS, img) is False
    _mw_qt._qt_use_at = time.time() - 10.0
    assert _mw_qt._handle_qingteng(object(), QT_SIG_ITEMS, img) is True
    assert len(state["used"]) == 2 and _mw_qt._qt_use_attempts == 2
    # 追踪切到浇灌阶段（触发词消失）连续 QT_ABSENT_RESET 轮 → 状态复位
    phase_c = [("既已接取灵泉，即刻便去浇灌", [20, 249, 222, 272], 0.99),
               ("龙首木枯藤吧。", [20, 266, 127, 291], 0.99)]
    for _ in range(_mw_qt.QT_ABSENT_RESET):
        _mw_qt._handle_qingteng(object(), phase_c, img)
    assert _mw_qt._qt_phase == 0 and _mw_qt._qt_use_at == 0.0


# ---- 药园虫患（初级，2027-01-01 实机标定）：菖小蒲 → 拍毒虫（复用客栈引擎） ----

YY_SIG_ITEMS = [
    ("·[日常]药园虫患[山河名望]", [14, 232, 204, 254], 0.97),
    ("帮菖小蒲消灭毒虫", [19, 249, 148, 272], 0.99),
]


def test_yaoyuan_register_and_panel_entry(monkeypatch):
    """① 登记（初级·药园虫患）/对话表/skip 台词。

    ② 面板入口：追踪含「菖小蒲/消灭毒虫」且拍毒虫面板按钮模板命中才
    阻塞执行 duchong.play(win, "山河名望", prefix="名望")；触发词不在 /
    按钮未命中 / 退避期不进入；执行失败调用 backoff 退避防连点。
    """
    assert any(t["title"] == "药园虫患" and t["level"] == "初级"
               for t in mingwang.CLAIM_TASKS)
    assert mingwang.DIALOG_OPTION_MAP.get("药园的毒草真是越长越多了") \
        == "是瑶姬大人遣我过来帮忙的。"
    assert mingwang.DIALOG_OPTION_MAP.get("请少侠帮忙消灭毒虫吧") == "开始吧！"
    for text in ("女儿村的菖小蒲似乎遇到了些麻烦",
                 "药园里的毒虫马上要出来进食",
                 "这下药园的药草都能健康成长"):
        assert mingwang.DIALOG_SKIP_TEXTS.get(text) == 1, text

    calls = []
    state = {"ok": True, "backoff": [], "can_enter": True, "button": None}
    monkeypatch.setattr(_mw_yy, "log", lambda *a, **k: None)
    monkeypatch.setattr(_mw_yy, "_seal_frame",
                        lambda win, items: (None, object()))
    monkeypatch.setattr(_mw_yy._duchong_minigame, "can_enter",
                        lambda: state["can_enter"])
    monkeypatch.setattr(_mw_yy._duchong_minigame, "_bug_button_pt",
                        lambda bgr: state["button"])

    def _play(win, task_title, prefix=""):
        calls.append((task_title, prefix))
        return state["ok"], "拍毒虫完成"

    monkeypatch.setattr(_mw_yy._duchong_minigame, "play", _play)
    monkeypatch.setattr(_mw_yy._duchong_minigame, "backoff",
                        lambda *a, **k: state["backoff"].append(1))
    _mw_yy._reset_yaoyuan_state()
    frame = np.zeros((831, 1378, 3), np.uint8)
    # 触发词不在（其他任务）：不检测不进入
    other = [("·[日常]兰若灯火[山河名望]", [14, 232, 204, 254], 0.97)]
    assert _mw_yy._handle_yaoyuan(object(), other, frame) is False
    # 触发词在但面板按钮未命中：不进入
    assert _mw_yy._handle_yaoyuan(object(), YY_SIG_ITEMS, frame) is False
    assert calls == []
    # 面板按钮命中 → 阻塞执行 duchong.play（任务标题 山河名望 / prefix 名望）
    state["button"] = (679, 550)
    _mw_yy._yy_last_check = 0.0
    assert _mw_yy._handle_yaoyuan(object(), YY_SIG_ITEMS, frame) is True
    assert calls == [("山河名望", "名望")]
    assert state["backoff"] == []
    # 退避期不进入
    state["can_enter"] = False
    _mw_yy._yy_last_check = 0.0
    assert _mw_yy._handle_yaoyuan(object(), YY_SIG_ITEMS, frame) is False
    assert len(calls) == 1
    # 执行失败 → backoff 退避防连点
    state["can_enter"] = True
    state["ok"] = False
    _mw_yy._yy_last_check = 0.0
    assert _mw_yy._handle_yaoyuan(object(), YY_SIG_ITEMS, frame) is True
    assert state["backoff"] == [1]
    _mw_yy._reset_yaoyuan_state()


# ---- 魔窟练兵（魔族·中级，2027-01-02 实机操作通关并标定）：牛魔王 ----
# ---- → 「魔王军点兵」气泡记忆动作小游戏 ----

MK_SIG_ITEMS = [
    ("·[日常]魔窟练兵[山河名望]", [14, 232, 204, 254], 0.97),
    ("看看魔王寨的牛魔王有什么需", [20, 251, 221, 272], 0.99),
    ("要帮忙的。", [20, 267, 96, 289], 1.0),
]

_MK_BUB_LINES = {
    "atk": ("勇猛直前，无", "所畏惧"),
    "def": ("无敌牛皮、坚", "韧不破"),
    "cast": ("紊乱兽元之法", "，尽在掌握"),
}


def _mk_bub(top=None, bot=None):
    """合成气泡 OCR 行：上槽 y305-347（上一招）、下槽 y356-399（最新一招）。"""
    items = []
    if top:
        items += [(t, [694, 305 + i * 19, 803, 329 + i * 19], 0.99)
                  for i, t in enumerate(_MK_BUB_LINES[top])]
    if bot:
        items += [(t, [694, 356 + i * 20, 803, 381 + i * 20], 0.99)
                  for i, t in enumerate(_MK_BUB_LINES[bot])]
    return items


def test_moku_register_dialog_and_minigame_flow(monkeypatch):
    """① 登记（中级·魔窟练兵）/对话表/skip 台词（skip 键与追踪行区分）。

    ② 气泡台词分类（实机 OCR + 形近误读）与提示气泡判定。

    ③ _record_demo：稳态槽位对确认——瞬态错对（上槽不符/上槽缺失）拒绝、
    连续同招式可确认、提示气泡收尾返回完整序列。

    ④ _play_input：按序逐个点图标（每步等「剩余」→ 点 → 等受理 → 下一招），
    点对位置=标题中心相对偏移（攻击/施法/攻击/防御）；点错即「失败」返回；
    受理超时补点一次。

    ⑤ _handle_moku：触发词不在（任务追踪消失）不动作；面板未命中不进入；
    命中阻塞 play_moku；连续失败达上限停止进入；_reset_moku_state 复位。

    ⑥ _wait_success_close：成功后被动等面板自动关闭（零点击——任务追踪中
    任务消失后不再继续操作窗口）。
    """
    # ① 登记与对话表
    assert any(t["title"] == "魔窟练兵" and t["level"] == "中级"
               for t in mingwang.CLAIM_TASKS)
    assert mingwang.DIALOG_OPTION_MAP.get(
        "咱们魔族的风格就是：有肉一块吃，有酒一块喝，至于有怪，"
        "还是你自己杀") == "<山河名望>"
    assert mingwang.DIALOG_OPTION_MAP.get("一群懒得要死的家伙") \
        == "是逆天魔遣我过来帮忙的。"
    assert mingwang.DIALOG_OPTION_MAP.get("那正好，俺来出招") == "看我的吧！"
    assert mingwang.DIALOG_SKIP_TEXTS.get("去看看魔王寨的牛魔王") == 1
    # 追踪行「看看魔王寨的牛魔王…」不含 skip 键（行走中不会误命中点屏）
    assert "去看看" not in "".join(t for t, _r, _s in MK_SIG_ITEMS)

    # ② 分类与提示判定
    cb = _mw_mk._classify_bubble
    for text, want in (("勇猛直前，无", "atk"), ("所畏惧", "atk"),
                       ("勇狂直前", "atk"), ("无敌牛皮、坚", "def"),
                       ("韧不破", "def"), ("无散牛皮、韧不破", "def"),
                       ("紊乱兽元之法", "cast"), ("，尽在掌握", "cast"),
                       ("素乱兽元之法，尽在掌握", "cast")):
        assert cb(text) == want, text
    assert cb("斧头帮小虾米") is None and cb("") is None
    assert _mw_mk._is_prompt("请少侠按照俺演示招式顺序依次演练")
    assert not _mw_mk._is_prompt("勇猛直前，无所畏惧")

    # ③ _record_demo（脚本化气泡帧序列）
    script = [
        [], _mk_bub(bot="atk"), _mk_bub(bot="atk"),
        _mk_bub(top="atk", bot="cast"), _mk_bub(top="atk", bot="cast"),
        _mk_bub(top="def", bot="cast"), _mk_bub(top="def", bot="cast"),
        _mk_bub(bot="cast"), _mk_bub(bot="cast"),
        _mk_bub(top="cast", bot="atk"), _mk_bub(top="cast", bot="atk"),
        _mk_bub(top="atk", bot="def"), _mk_bub(top="atk", bot="def"),
        [("请少侠按照俺", [694, 323, 803, 347], 0.99),
         ("演示招式顺序", [694, 341, 803, 364], 0.99),
         ("依次演练", [712, 359, 784, 380], 0.99)],
    ]

    def _ocr(img, regions):
        if tuple(regions[0]) == _mw_mk.MK_BUBBLE_REGION:
            return script.pop(0), None
        return [], None

    monkeypatch.setattr(_mw_mk.game_map, "ocr_regions", _ocr)
    monkeypatch.setattr(_mw_mk.time, "sleep", lambda s: None)
    monkeypatch.setattr(_mw_mk, "log", lambda *a, **k: None)
    win = _FakeWin([Image.fromarray(np.zeros((831, 1378, 3), np.uint8))])
    seq, sinfo = _mw_mk._record_demo(win, (156, 299))
    assert seq == ["atk", "cast", "atk", "def"]
    assert "4 招" in sinfo

    # ④ _play_input：成功路径（点击位置=标题中心+图标偏移）
    clicks = []
    monkeypatch.setattr(_mw_mk, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    statuses = iter([(True, "剩余5秒", None), (True, "", None),
                     (True, "剩余5秒", None), (True, "", None),
                     (True, "剩余5秒", None), (True, "", None),
                     (True, "剩余5秒", None), (True, "成功", None),
                     (True, "成功", None)])
    monkeypatch.setattr(_mw_mk, "_wait_status",
                        lambda w, pt, pred, timeout, confirm=1:
                        next(statuses))
    ok, iinfo = _mw_mk._play_input(object(), (156, 299),
                                   ["atk", "cast", "atk", "def"])
    assert ok and "4 招" in iinfo
    assert clicks == [(93, 447), (217, 447), (93, 447), (154, 447)]
    # 点错 → 状态行「失败」立即返回失败（不再继续点）
    clicks.clear()
    statuses = iter([(True, "剩余5秒", None), (True, "失败", None)])
    ok, iinfo = _mw_mk._play_input(object(), (156, 299), ["atk", "cast"])
    assert ok is False and "失败" in iinfo and clicks == [(93, 447)]
    # 受理超时（点击被吞）→ 补点一次同图标后成功
    clicks.clear()
    statuses = iter([(True, "剩余5秒", None),
                     (False, "剩余5秒", None), (True, "成功", None),
                     (True, "成功", None)])
    ok, iinfo = _mw_mk._play_input(object(), (156, 299), ["atk"])
    assert ok and clicks == [(93, 447), (93, 447)]

    # ⑤ _handle_moku 触发门控
    plays = []
    monkeypatch.setattr(_mw_mk, "_seal_frame",
                        lambda w, items: (None, object()))
    monkeypatch.setattr(_mw_mk.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (0.1, (0, 0)))
    monkeypatch.setattr(_mw_mk, "play_moku",
                        lambda win, pt, prefix="名望":
                        (plays.append(pt) or True, "作答成功"))
    _mw_mk._reset_moku_state()
    other = [("·[日常]药园虫患[山河名望]", [14, 232, 204, 254], 0.97)]
    assert _mw_mk._handle_moku(object(), other, None) is False
    assert plays == []
    _mw_mk._mk_last_check = 0.0
    assert _mw_mk._handle_moku(object(), MK_SIG_ITEMS, None) is False
    assert plays == []
    monkeypatch.setattr(_mw_mk.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (1.0, (156, 299)))
    _mw_mk._mk_last_check = 0.0
    assert _mw_mk._handle_moku(object(), MK_SIG_ITEMS, None) is True
    assert plays == [(156, 299)]
    # 连续失败达上限后停止自动进入（不再调 play_moku）
    _mw_mk._mk_fail_streak = _mw_mk.MK_PLAY_FAIL_MAX
    _mw_mk._mk_last_check = 0.0
    assert _mw_mk._handle_moku(object(), MK_SIG_ITEMS, None) is False
    assert len(plays) == 1
    _mw_mk._reset_moku_state()
    assert _mw_mk._mk_fail_streak == 0

    # ⑥ 成功收尾：只截帧等标题模板消失，全程零点击
    close_clicks = []
    monkeypatch.setattr(_mw_mk, "human_click",
                        lambda *a, **k: close_clicks.append(a))
    scores = iter([1.0, 0.05])
    monkeypatch.setattr(_mw_mk.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (next(scores),
                                                        (156, 299)))
    ok, cinfo = _mw_mk._wait_success_close(
        _FakeWin([_pil(_noise_bgr(seed=20270102))]), (156, 299), "作答成功")
    assert ok and "自动关闭" in cinfo and close_clicks == []
