# -*- coding: utf-8 -*-
"""300环（江湖历练）任务核心路径单测。

只覆盖三件事：
1. 任务栏状态判定（有环数标记=续跑，无标记=领取）；
2. 按状态选择萧举人对话框选项；
3. 萧举人对话框无标准边框，立绘模板门控（低分帧不 OCR）。
"""
import numpy as np
import pytest
import time

from src.tasks import sanbaihuan as sb


class _Clock:
    def __init__(self, t0=1000.0):
        self.t = t0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += s


class _Win:
    def capture(self, force_activate=False):
        return object()


# ---- 日常活动页状态判定 ----


# ---- 领取/续跑选项选择 ----


# ---- 萧举人对话框：立绘模板门控 ----


# ---- 给与类（天书残卷按卷号选物） ----


# ---- 给与类（类别型：属性13的炼妖石，2026-11-27 实机）----


# ---- 给与类（区间型：9-12属性的炼妖石，2026-11-27 可乐可口实机）----


# ---- 给与类（等级类别型：1级或2级宝宝装备，2026-11-27 实机）----


# ---- 给与类（多选一：千年魂石或天书残卷一或二，2026-11-27 实机）----

_GIVE_TEXT = ("急人所急江湖历练任务快去找到一个千年魂石(40点雅誉)"
              "或天书残卷一或二(3点雅誉)，并将其交给梅花仙")


# 2026-12-09 实机双选一面板两列 OCR（坐标取自 18:57 截图）：追踪文案
# 折行续行被漏读只剩金丹时，面板仍列着天书残卷四或六(3雅誉)/金丹(40雅誉)
_CHOICE_PANEL_ITEMS = [
    ("请从两种物品任选一种给予（雅誉不同）", (529, 264, 829, 285), 0.98),
    ("待给予", (672, 318, 716, 341), 1.00),
    ("物品", (676, 335, 709, 356), 1.00),
    ("物品", (527, 381, 570, 404), 1.00),
    ("天书残卷四或六", (568, 382, 665, 403), 1.00),
    ("物品", (698, 382, 741, 404), 1.00),
    ("金丹", (736, 384, 769, 404), 1.00),
    ("雅誉", (527, 406, 573, 432), 1.00),
    ("3", (568, 411, 587, 428), 1.00),
    ("雅誉", (699, 408, 742, 431), 1.00),
    ("40", (738, 411, 757, 428), 1.00),
    ("确定", (672, 459, 718, 482), 1.00),
    ("NPC：嬤嬤", (518, 615, 608, 637), 0.76),
]


# ---- 捕捉类环（贵人相助，2026-11-27 实机）----

def test_give_text_best_uses_zoom_when_truncated(monkeypatch):
    """追踪文本丢字时用追踪区 2x 重识别补全（2026-11-27 实机截图）。

    实机截图区域 OCR 只读出「快去找到一个天」；2x 重识别读出「天书残卷
    五、七 / 八或九(3点雅誉) / 交给彩翼仙子」，卷号 {5,7,8,9} 全部补回。
    """
    base = "任务追踪急人所急[江湖历练任务]快去找到一个天"
    zoom = ("任务追踪·急人所急[江湖历练任务]快去找到一个天书残卷五、七"
            "八或九(3点雅誉)，并将其交给彩翼仙子")
    calls = []
    monkeypatch.setattr(sb, "_give_text_zoom",
                        lambda win: (calls.append(1), zoom)[1])
    assert sb._give_text_best(object(), base) == zoom
    assert len(calls) == 1

    # 完整且非天书文案：不重识别（零额外 OCR）
    kiwi = ("任务追踪急人所急[江湖历练任务]快去找到一个猕猴桃(4点雅誉)，"
            "并将其交给黑熊精")
    assert sb._give_text_best(object(), kiwi) == kiwi
    assert len(calls) == 1

    # 天书文案即使看着完整也复核一次：区域 OCR 会整段丢行首绿字
    tianshu = ("任务追踪急人所急[江湖历练任务]快去找到一个天书残卷五"
               "(3点雅誉)，并将其交给彩翼仙子")
    assert sb._give_text_best(object(), tianshu) == zoom
    assert len(calls) == 2


# ---- 答题类（千古一题） ----

def _quiz_qitems(question):
    """合成答题帧 OCR：问题行 + 4 个选项 + 世界浮名（不参与）。"""
    return [
        (question, [436, 382, 546, 403], 0.99),
        ("都尉朝天跃马归", [434, 400, 544, 421], 1.0),
        ("青云之交不可攀", [434, 417, 544, 438], 1.0),
        ("银鞍紫轻照云日", [435, 433, 544, 454], 0.9),
        ("扶摇直上九万里", [434, 450, 544, 472], 0.997),
        ("幽冥地鬼", [620, 500, 700, 520], 1.0),
    ]


def _patch_quiz(monkeypatch, qitems, green=None):
    calls = {"safe": [], "once": []}
    if green is None:
        green = {t for t, _r, _s in qitems
                 if t.startswith(("都尉", "青云", "银鞍", "扶摇"))}
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _img: 0.99)
    monkeypatch.setattr(sb.game_map, "ocr_region",
                        lambda _img, _region: (qitems, None))
    monkeypatch.setattr(sb.task_tracker, "is_green_text",
                        lambda _img, _rect: any(
                            t in green and _rect == r
                            for t, r, _s in qitems))
    monkeypatch.setattr(sb, "click_green_option_safe",
                        lambda _w, _its, _img, text, prefix="":
                        calls["safe"].append(text) or True)
    monkeypatch.setattr(sb, "_click_green_option_once",
                        lambda _w, _its, _img, text, prefix="":
                        calls["once"].append(text) or True)
    return calls


def _patch_quiz_session(monkeypatch):
    """会话补点测试环境：可控时钟/对话模板分/追踪签名/点链接记录。"""
    clock = _Clock()
    monkeypatch.setattr(sb.time, "time", clock.time)
    state = {"score": 0.99, "sig": "千古一题灵儿"}
    monkeypatch.setattr(sb, "dialog_frame_score", lambda _img: state["score"])
    monkeypatch.setattr(sb, "_track_sig_key", lambda _its, _img: state["sig"])
    clicks = []
    monkeypatch.setattr(sb.task_tracker, "track_task",
                        lambda _w, _t, **k: clicks.append(k) or (True, "ok"))
    monkeypatch.setattr(sb.app_utils, "mark_track_walk", lambda: None)
    monkeypatch.setattr(sb, "log", lambda *a, **k: None)
    sb._QUIZ_SESSION.update(seen=False, sig="", reclicked=False, gone_at=0.0)
    items = [("千古一题[江湖历练任务]", (9, 230, 191, 252), 0.997)]
    frame = np.zeros((831, 1378, 3), np.uint8)
    return clock, state, clicks, items, frame


def test_quiz_tick_fallback_and_session_reclick(monkeypatch):
    """千古一题两段：①开场白点开始选项、题库未收录兜底点第一个（最上方）
    绿色选项；②对话关闭而追踪文案未变（同型连环环）→ 立即补点追踪链接
    一次，不再等 15s 寻路看门狗；已补点/新对话后会话重新武装。"""
    calls = _patch_quiz(monkeypatch, _quiz_qitems("甲乙丙丁戊己庚"))
    intro = [
        ("·千古一题[江湖历练任务]", [9, 230, 191, 252], 0.997),
        ("呵，原来是来寻求答案的，那也是知道的规矩了！来吧，回答我的千古三题",
         [435, 381, 940, 401], 0.999),
        ("这人到底靠谱不……也罢横竖一试", [435, 417, 664, 437], 0.973),
        ("找你有其他事情", [435, 435, 544, 456], 0.999),
    ]
    assert sb._quiz_tick(None, intro, object()) is True
    assert calls["safe"] == ["这人到底靠谱不"]

    sb._QUIZ_FALLBACK.update(text="", at=0.0)
    items = [("·千古一题[江湖历练任务]", [9, 230, 191, 252], 0.997)] \
        + _quiz_qitems("甲乙丙丁戊己庚")
    assert sb._quiz_tick(None, items, object()) is True
    assert calls["once"] == ["都尉朝天跃马归"]  # 第一个选项，不再随机

    # ---- 问答会话结束补点（2026-11-28 用户反馈）----
    clock, state, clicks, s_items, frame = _patch_quiz_session(monkeypatch)
    assert sb._quiz_session_tick(None, s_items, frame) is False  # 对话在场
    state["score"] = 0.0
    assert sb._quiz_session_tick(None, s_items, frame) is False  # 宽限期
    clock.sleep(sb.QUIZ_RECLICK_GRACE + 0.1)
    assert sb._quiz_session_tick(None, s_items, frame) is True
    assert len(clicks) == 1 and clicks[0]["pre_items"] is not None
    assert sb._quiz_session_tick(None, s_items, frame) is False  # 已补点不重复
    assert len(clicks) == 1
    state["score"] = 0.99
    assert sb._quiz_session_tick(None, s_items, frame) is False  # 新对话重新武装
    state["score"] = 0.0
    assert sb._quiz_session_tick(None, s_items, frame) is False
    clock.sleep(sb.QUIZ_RECLICK_GRACE + 0.1)
    assert sb._quiz_session_tick(None, s_items, frame) is True
    assert len(clicks) == 2


# ---- 追踪签名（见多识广环目标切换，2026-11-27 实机） ----

def _track_items(title, first_line):
    return [(title, (30, 250, 210, 274), 0.99),
            (first_line, (39, 268, 330, 290), 0.99)]


def _give_sig_items(target_line, first="快去找到一个天书残卷一或二"):
    return [
        ("·急人所急[江湖历练任务]", (13, 231, 189, 252), 0.99),
        (first, (23, 251, 209, 271), 0.99),
        (target_line, (22, 265, 222, 290), 0.99),
    ]


def test_give_ring_signature_detects_target_change():
    """给与环同物品换 NPC：签名须检出（2026-12-05 实机「没有寻路」）。

    给完「天书残卷一或二 → 阎罗王」，下一环同样要天书残卷一或二、只换
    目标（张小虎）。默认签名（标题+首行）只到物品名，两环完全相同 →
    follow 不点新链接，人物站定约 2.5 分钟（直到 OCR 抖动碰巧改签名）。
    签名按「环名|给与目标」后，2 字目标切换立即检出；同一目标的 1↔2 字
    读法抖动仍按未变化过滤。
    """
    from src.workflows.follow import _signatures_similar

    sb._reset_give_target_mem()
    a = sb._track_sig_key(_give_sig_items("(3点雅誉)，并将其交给阎罗"), None)
    b = sb._track_sig_key(_give_sig_items("(3点雅誉)，并将其交给张小"), None)
    assert a and b and a != b
    assert not _signatures_similar(a, b)      # 阎罗 → 张小：立即检出
    assert _signatures_similar(
        b, sb._track_sig_key(
            _give_sig_items("(3点雅誉)，并将其交给张小虎"), None))
    # 目标名未读出（行尾截断）：沿用同环记忆目标（张小），不退回默认
    # 签名——「环名|目标」↔默认签名相似度仅 ~0.29，同一任务会被当成
    # 变化反复点链接/重查背包（2026-12-06 实机 18:34）。
    c = sb._track_sig_key(_give_sig_items("(3点雅誉)，并将其交给"), None)
    assert c == b
    assert _signatures_similar(c, b)


# ---- 庭院打造类给与（灵宝物品，用户 2026-11-27） ----

def _give_track_items(first, second):
    return [("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.994),
            (first, (30, 252, 220, 270), 0.918),
            (second, (30, 268, 199, 289), 0.966)]


# ---- 给与环追踪链接定位（_give_link_picker，2026-11-28 实机）----
# 实机帧型：物品名与目标名都是亮绿文字，物品名无下划线（点了不寻路）；
# 「灵儿」换行拆成行尾「灵」+ 下一行「儿」，单字下划线 15px 低于
# has_underline 的 20px 阈值，行级选择按亮绿占比点中物品链接，人物
# 原地站了 2 分钟（2026-11-28 00:27:54~00:28:45 日志）。

def _give_picker_frame():
    """物品行亮绿无下划线 + 给与行行首「石」/行尾「灵」（15px 下划线）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[254:268, 122:218:4] = (0, 255, 0)   # 物品行「属性13的炼妖」笔画
    img[272:285, 25:38:4] = (0, 255, 0)     # 给与行行首「石」（物品名续行）
    img[271:285, 205:218:4] = (0, 255, 0)   # 给与行行尾「灵」
    img[287, 204:219] = (0, 255, 0)         # 「灵」下划线（15px，短于 20px）
    return img


def _give_picker_items():
    return [
        ("急人所急[江湖历练任务]", [13, 231, 190, 252], 0.99),
        ("快去找到一个属性13的炼妖", [22, 251, 219, 271], 1.0),
        ("石(5点雅誉)，并将其交给灵", [36, 266, 222, 290], 0.98),
    ]


def test_give_link_picker_clicks_target_not_item_link():
    """给与环点「交给」后的目标名（灵儿），不点物品名链接。

    修复前行级选择点物品行中点 (210,265)（亮绿占比 9.97% > 给与行
    8.67%），点击不触发寻路；修复后落点在目标名「灵」上 (211,285)。
    """
    assert sb._give_link_picker(_give_picker_items(), _give_picker_frame()) \
        == (211, 285)


# ---- 画符/开锁关窗重走：对话或寻路中途不得点追踪链接 ----
# 2026-11-28 实机死循环：关窗后的 NPC 台词链由 follow 推进，10s 间隔的
# 重走点击落在对话中途 → 整段任务对话从头重放（重走第 1~19 次、对话框
# 反复回到「雷鸟」第一页）。重走必须先过 _track_restart_idle 静默门。

def _restart_env(monkeypatch, score, walking):
    calls = []
    monkeypatch.setattr(sb, "dialog_frame_score", lambda img: score)
    monkeypatch.setattr(sb._RESTART_WALK, "walking",
                        lambda win=None, img=None: walking)
    monkeypatch.setattr(sb.task_tracker, "track_task",
                        lambda *a, **k: (calls.append(1), (True, ""))[1])
    monkeypatch.setattr(sb.app_utils, "mark_track_walk", lambda: None)
    return calls


def test_huafu_restart_skips_while_dialog_open(monkeypatch):
    """对话框在场：台词/选项正由 follow 推进，点链接会重放整段对话。"""
    calls = _restart_env(monkeypatch, sb.DIALOG_FRAME_THRESHOLD + 0.1, False)
    sb._huafu_restart(object(), object())
    assert calls == []


# ---- 当前环数（用户 2026-11-28：任务栏→日常活动→江湖历练→历练征程） ----


def _fake_row(text, rect, cy):
    return {"cy": cy, "text": text, "rect": rect,
            "items": [(text, rect, 0.99)]}


# ---- 每周限制（用户 2026-11-29：每周领取一次 / 暂停续跑≤15次）----


# ---- 本周已完成提示（用户 2026-12-06 实机：萧举人领取回复标准对话框）----


def test_run_loop_week_done_dialog_marks_week_and_ends(monkeypatch):
    """①领取时游戏提示本周已完成：补记周记录、结束本次 300环（不进
    fail_streak 重试空领，不进入跟踪）；②追踪面板消失但任务栏复核失败
    （2026-12-30 实机 462349065 天下无贼战后血蓝全空、Alt+Q 打不开任务
    栏，旧逻辑按追踪消失计完成把 123/300 环链误记完成并写当天进度）→
    退避重试复核，仍失败不计完成、不写当天进度，回主循环等待恢复。"""
    follow_calls, claim_calls = [], []
    real_probe_chain = sb.probe_chain  # ③的 _prep_run_loop 会打桩 probe_chain
    real_read_chain = sb.read_chain_progress  # 同上（_prep_run_loop 打桩）
    _prep_run_loop(monkeypatch,
                   ("none", 0, sb.TOTAL_RINGS, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    monkeypatch.setattr(sb, "_claim_or_continue",
                        lambda w, st, p=sb.TAG: (False, sb.WEEK_DONE_INFO))
    marked = []
    monkeypatch.setattr(sb, "mark_claimed_this_week",
                        lambda w, week=None: marked.append(week))
    ret = sb.run_loop(object())
    assert ret == sb.WEEK_DONE_INFO
    assert marked == [None]
    assert follow_calls == [] and claim_calls == []

    # ② 追踪消失 + 任务栏复核失败 → 重试后仍失败，不计完成
    follow_calls.clear()
    claim_calls.clear()
    _prep_run_loop(monkeypatch,
                   ("none", 0, sb.TOTAL_RINGS, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    monkeypatch.setattr(sb.time, "sleep", lambda _s: None)
    monkeypatch.setattr(sb, "mark_claimed_this_week",
                        lambda w, week=None: None)
    monkeypatch.setattr(sb, "_ring_stats_reset", lambda: None)
    monkeypatch.setattr(sb, "_ring_stats_note", lambda ring: None)
    stats_complete = []
    monkeypatch.setattr(sb, "_ring_stats_complete",
                        lambda: stats_complete.append(1))
    pubs = []
    monkeypatch.setattr(
        sb, "_publish_ring",
        lambda w, ring=None, total=None, chains_done=None:
        pubs.append((ring, total, chains_done)))
    logs = []
    monkeypatch.setattr(sb, "log",
                        lambda msg, level="SYS": logs.append((level, msg)))
    seq = iter([("none", 0, sb.TOTAL_RINGS, "任务栏状态读取完成")]
               + [(None, None, None,
                   "打开任务栏失败：两次 Alt+Q 后仍未打开任务栏")]
               * (sb.END_VERIFY_ATTEMPTS + 1))

    def _probe(w, p=sb.TAG):
        try:
            return next(seq)
        except StopIteration:
            raise _StopLoop()

    monkeypatch.setattr(sb, "probe_chain", _probe)
    n_follow = {"n": 0}

    def _follow_gone(win, title, **kw):
        n_follow["n"] += 1
        if n_follow["n"] == 1:
            return True, "追踪面板任务消失"
        raise _StopLoop()

    monkeypatch.setattr(sb, "follow_task", _follow_gone)
    try:
        sb.run_loop(object())
    except _StopLoop:
        pass
    assert n_follow["n"] == 1 and claim_calls == ["none"]
    assert stats_complete == []
    assert all(cd != 1 for _r, _t, cd in pubs)   # 未写当天进度 chains_done=1
    assert sum("重试复核" in m for _lv, m in logs) == sb.END_VERIFY_ATTEMPTS
    assert any(lv == "WARN" and "任务栏复核仍失败" in m and "不计完成" in m
               for lv, m in logs)
    assert not any("本轮完成" in m for _lv, m in logs)

    # ③ 无法提交物品（背包没有且庭院/灵力打造均失败，开关默认打开）：
    # follow 回调抛出的 GiveItemUnavailable 被 run_loop 捕获 → 结束本次
    # 300环（清战斗计划、ERROR 留痕），不再原地无限重试
    logs.clear()
    follow_calls.clear()
    claim_calls.clear()
    _prep_run_loop(monkeypatch,
                   ("none", 0, sb.TOTAL_RINGS, "任务栏状态读取完成"),
                   follow_calls, claim_calls)
    monkeypatch.setitem(sb._RING_STATE, "active", True)
    cleared = []
    monkeypatch.setattr(sb.battle_lib, "clear_battle_plan",
                        lambda: cleared.append(1) or None)
    monkeypatch.setattr(sb, "log",
                        lambda msg, level="SYS": logs.append((level, msg)))

    def _follow_raise(win, title, **kwargs):
        raise sb.GiveItemUnavailable(
            "无法提交物品「灵宝天威印」：背包没有且庭院打造与灵力打造"
            "均失败（灵力不足：当前灵力 100，需要 14745）")

    monkeypatch.setattr(sb, "follow_task", _follow_raise)
    ret = sb.run_loop(object())
    assert "结束300环任务" in ret and "灵宝天威印" in ret
    assert sb._RING_STATE["active"] is False
    assert len(cleared) == 2  # 跟踪前一次 + 结束任务时一次
    assert any(lv == "ERROR" and "结束任务" in m for lv, m in logs)

    # ⑤ 任务多时分组贴列表底边：子行被截在可视区外读不到（2026-12-31
    #    实机 19:17 江湖历练任务[2] 贴底 → 子行读成「无」）→ _panel_rows
    #    调 reveal_group_children 向下滚动露出子行
    real_panel_rows = sb._panel_rows
    grp_cut = _fake_row("江湖历练任务[2]", (436, 556, 572, 578), 567)
    ch_rank = _fake_row("急人所急", (452, 577, 520, 597), 588)
    ch_ring = _fake_row("历练征程", (452, 549, 520, 570), 559)
    monkeypatch.setattr(
        sb.task_panel, "scan_list_for",
        lambda *a, **k: (grp_cut, "当前可见区已找到「江湖历练任务」"))
    monkeypatch.setattr(sb.task_panel, "read_list_rows",
                        lambda w: ([grp_cut], "ok"))
    rev = []
    monkeypatch.setattr(
        sb.task_panel, "reveal_group_children",
        lambda w, kw, prefix="": rev.append(kw) or (
            [grp_cut, ch_rank, ch_ring], grp_cut, [ch_rank, ch_ring],
            "向下滚动 1 次后读到子行"))
    g_row, g_children, pinfo = real_panel_rows(object())
    assert rev == [sb.TASK_GROUP_KEYWORD]
    assert [c["text"] for c in g_children] == ["急人所急", "历练征程"]
    assert "向下滚动 1 次后读到子行" in pinfo

    # ④ 暂停态详情首帧未刷新（空/上一任务残留）→ 轮询重读到暂停详情，
    #    不得误判 none 触发「本周已领取过」直接结束（2026-12-31 16:16
    #    实机暂停 191/300 被读成 none 周日提前退出）；详情始终读不到
    #    有效内容时返回未知（None）交上层重试，也不按 none 处理。
    clock = [0.0]
    monkeypatch.setattr(sb.time, "time", lambda: clock[0])
    monkeypatch.setattr(sb.time, "sleep",
                        lambda s: clock.__setitem__(0, clock[0] + 1.0))
    monkeypatch.setattr(sb.task_panel, "open_task_panel",
                        lambda w, p: (True, "已打开"))
    monkeypatch.setattr(sb.task_panel, "close_task_panel",
                        lambda w, p: (True, "已关闭"))
    monkeypatch.setattr(sb.task_panel, "read_detail_lines_zoom",
                        lambda w, zoom=2.0: ([], "ok"))
    monkeypatch.setattr(sb, "log", lambda *a, **k: None)
    group_row = _fake_row("日江湖历练任务[1]", (436, 539, 569, 562), 550)
    child_row = _fake_row("历练征程", (450, 559, 519, 581), 570)
    monkeypatch.setattr(sb, "_panel_rows",
                        lambda w, p: (group_row, [child_row], "已读取"))
    monkeypatch.setattr(sb.task_panel, "select_row",
                        lambda w, row, prefix="": (True, "ok"))
    monkeypatch.setattr(sb, "_read_ring_from_child",
                        lambda w, p=sb.TAG: ((191, 300), "ok"))
    detail_seq = iter([
        ([], "ok"),  # 首帧空白（切页/选中尚未刷新）
        ([("任务目的：上一任务残留", (660, 320, 930, 340), 0.99)], "ok"),
        ([("现在处于暂停状态", (660, 430, 930, 455), 0.99),
          ("目前环数：191/300", (660, 517, 797, 541), 0.99),
          ("本周免费暂停次数：2/15", (660, 532, 833, 558), 0.99)], "ok"),
    ])
    monkeypatch.setattr(sb.task_panel, "read_detail_lines",
                        lambda w: next(detail_seq, ([], "ok")))
    assert real_probe_chain(object()) == ("paused", 191, 300,
                                          "任务栏状态读取完成")
    monkeypatch.setattr(sb.task_panel, "read_detail_lines",
                        lambda w: ([], "ok"))
    st, ring, total, info = real_probe_chain(object())
    assert st is None and "详情读取失败" in info

    # open_task_panel 返回 False 也可能是面板实际已打开（两次 Alt+Q 的
    # 投递/超时交错）：probe_chain / read_chain_progress 失败路径同样要
    # 兜底关闭并登记残留——残留任务栏盖住门派牌匾会让灵力打造失败被
    # 误判「无法提交物品」结束 300环（2027-01-01 实机）
    sb._RING_STATE["panel_left"] = False
    closes = []
    monkeypatch.setattr(sb.task_panel, "open_task_panel",
                        lambda w, p, abort_check=None:
                        (False, "两次 Alt+Q 后仍未打开任务栏"))
    monkeypatch.setattr(sb.task_panel, "close_task_panel",
                        lambda w, p: closes.append(p) or (True, "任务栏已关闭"))
    st, ring, total, pinfo = real_probe_chain(object())
    assert st is None and "打开任务栏失败" in pinfo
    assert closes == [sb.TAG] and sb._RING_STATE["panel_left"] is False
    closes.clear()
    monkeypatch.setattr(sb.task_panel, "close_task_panel",
                        lambda w, p: closes.append(p) or (False, "仍开着"))
    ring2, info2 = real_read_chain(object())
    assert ring2 is None and "两次读取失败" in info2
    assert closes == [sb.TAG, sb.TAG] and sb._RING_STATE["panel_left"] is True
    sb._RING_STATE.update(panel_left=False, panel_retry_at=0.0)  # 复位全局态


# ---- 环数刷新止损（用户 2026-11-28：寻路不刷新 + 战斗中立即放弃） ----

def _ring_state(monkeypatch):
    monkeypatch.setitem(sb._RING_STATE, "no", 10)
    monkeypatch.setitem(sb._RING_STATE, "total", sb.TOTAL_RINGS)
    monkeypatch.setitem(sb._RING_STATE, "read_at",
                        time.time() - sb.RING_REFRESH_INTERVAL - 1)
    monkeypatch.setitem(sb._RING_STATE, "active", True)
    monkeypatch.setitem(sb._RING_STATE, "panel_left", False)
    monkeypatch.setitem(sb._RING_STATE, "panel_retry_at", 0.0)


# ---- 成就统计：300环轮次按环数计（用户 2026-12-04） ----

def _ring_stats_env(monkeypatch, stat_ring=None):
    counted = []
    monkeypatch.setattr(sb.debug_overlay, "record_rounds",
                        lambda n: counted.append(n))
    monkeypatch.setitem(sb._RING_STATE, "stat_ring", stat_ring)
    return counted


def _ring_stats_persist_env(monkeypatch):
    """持久化基线环境：state.json 用内存 dict 模拟（跨进程重启）。"""
    saved = {}
    counted = []
    monkeypatch.setitem(sb._RING_STATE, "stat_ring", None)
    monkeypatch.setitem(sb._RING_STATE, "role", "role-x")
    monkeypatch.setattr(sb.user_data, "get_state",
                        lambda key, role=None, default=None:
                        saved.get(key, default))
    monkeypatch.setattr(sb.user_data, "set_state",
                        lambda key, value, role=None:
                        saved.__setitem__(key, value))
    monkeypatch.setattr(sb.debug_overlay, "record_rounds",
                        lambda n: counted.append(n))
    return saved, counted


# ---- run_loop 路由：剧情环（追踪消失但任务栏 running）不去萧举人 ----

class _StopLoop(Exception):
    pass


def _prep_run_loop(monkeypatch, state, follow_calls, claim_calls):
    """run_loop 依赖最小化：任务栏恒返回 state，follow 捕获参数后中止。"""
    monkeypatch.setattr(sb.settings, "load_task_counts", lambda: {})
    monkeypatch.setattr(sb.app_utils, "ring_progress_done", lambda w, m: 0)
    monkeypatch.setattr(sb, "is_in_battle", lambda w: False)
    monkeypatch.setattr(sb, "probe_chain", lambda w, p=sb.TAG: state)
    monkeypatch.setattr(sb, "track_state", lambda w, p=sb.TAG: (False, False))
    monkeypatch.setattr(sb, "_publish_ring", lambda *a, **k: None)
    # 环数成就打点不落真实统计（run_loop 会经 _ring_stats_note 调它）
    monkeypatch.setattr(sb.debug_overlay, "record_rounds", lambda n=1: None)
    monkeypatch.setattr(sb, "read_chain_progress",
                        lambda w, p=sb.TAG: ((168, 300), "已读到目前环数"))
    monkeypatch.setattr(sb, "_claim_or_continue",
                        lambda w, st, p=sb.TAG: claim_calls.append(st)
                        or (True, "已点击洛阳萧举人"))
    # 跟踪前任务栏关闭兜底（伪窗口无 capture，视为未打开）
    monkeypatch.setattr(sb.task_panel, "ensure_task_panel_closed",
                        lambda w, prefix=sb.TAG: (True, "任务栏未打开"))

    def _follow(win, title, **kwargs):
        follow_calls.append(kwargs)
        raise _StopLoop()

    monkeypatch.setattr(sb, "follow_task", _follow)


# ---- 对话区 OCR 补充门控（2026-12-04 性能方案 1+2）----


# ---- 双选一面板：等级类别给与 + 缺物庭院打造（用户 2026-11-28）----

_LV_GIVE_TEXT = ("急人所急[江湖历练任务]快去找到一个11~14级装备(30点雅誉)"
                 "或猕猴桃(4点雅誉)，并将其交给空慈方丈")


def test_choice_give_suspect_level_and_locked_craft_fallback(monkeypatch):
    """双选一给与 tick 边界分支：
    ① 等级区间读错（归一修复后仍可疑 + 2x 也没救回）：本轮不给与、不打造；
    ② 面板列出的可交物品全部加锁（locked）：面板列的物品一定是本次可交
       物品，全锁=本环无其它可交物 → 等同缺物，关面板走打造兜底（候选
       按雅誉顺序逐个尝试，贵的打造不了换便宜的，2026-12-31 用户规则）；
    ③ 读格异常（error/read_failed/no_panel）不触发打造，保持原重试。"""
    # 2026-12-30：1114级装备 → 11-14级装备 由 normalize_task_ocr 确定性
    # 修复；这里用无法拆分的 9999 验证异常值拦截路径仍生效。
    assert sb.normalize_task_ocr("找到一个1114级装备") == "找到一个11-14级装备"
    suspect_text = ("急人所急[江湖历练任务]快去找到一个9999级装备(30点雅誉)"
                    "或猕猴桃(4点雅誉)，并将其交给空慈方丈")
    locked_text = ("急人所急[江湖历练任务]快去找到一个11~14级装备(30点雅誉)"
                   "或天书残卷四或六(3点雅誉)，并将其交给空慈方丈")
    items_s = [(suspect_text, (10, 260, 300, 280), 0.99)]
    items_l = [(locked_text, (10, 260, 300, 280), 0.99)]
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    monkeypatch.setattr(sb, "_give_text_zoom", lambda win: "")
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: True)
    monkeypatch.setattr(sb.give_flow, "read_give_npc",
                        lambda win, **k: "空慈方丈")
    monkeypatch.setattr(sb, "log", lambda *a, **k: None)
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: True)
    monkeypatch.setattr(sb, "_CHOICE_GIVE_STATE",
                        {"key": None, "fails": 0, "alerted": False})
    monkeypatch.setattr(sb, "_CHOICE_CRAFT_STATE",
                        {"key": None, "done": False, "fails": 0,
                         "last_try": 0.0})
    state = {"status": "given", "info": ""}
    called = []
    monkeypatch.setattr(sb.give_flow, "pick_choice_by_grid",
                        lambda *a, **k: called.append("grid")
                        or (state["status"], state["info"]))
    monkeypatch.setattr(sb.give_flow, "close_choice_panel",
                        lambda *a, **k: called.append("close") or True)
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, name, prefix="":
                        called.append(f"courtyard:{name}")
                        or (False, "灵气不足"))
    monkeypatch.setattr(sb.lingli_craft, "craft_item",
                        lambda win, name, prefix="":
                        called.append(f"lingli:{name}")
                        or ((False, "灵力不足") if name == "11级装备"
                            else (True, "ok")))
    reclicks = []
    monkeypatch.setattr(sb.task_tracker, "track_task",
                        lambda win, title, **k:
                        reclicks.append((title, k.get("green_picker")))
                        or (True, "ok"))

    # ① 可疑等级区间：不给与不打造
    assert sb._extra_dialog_handler(object(), items_s, object()) is True
    assert called == [] and reclicks == []

    # ② 全部加锁（locked）→ 等同缺物：关面板 → 按雅誉顺序逐个打造；
    # 打造成功后立即补点追踪链接返回给与 NPC（不等 15s 看门狗 / 环数刷新）
    # 2026-12-30 庭院面板清单后 天书残卷四 也可庭院打造（庭院优先，灵力兜底）
    called.clear()
    sb._LAST_GIVE_TRY = 0.0
    state.update(status="locked",
                 info="候选物品均已尝试但确定后面板未关闭（可能加了锁，"
                      "请先解锁）：修罗战靴")
    assert sb._extra_dialog_handler(object(), items_l, object()) is True
    assert called == ["grid", "close", "courtyard:11-14级装备",
                      "courtyard:天书残卷四", "lingli:11级装备",
                      "lingli:天书残卷四"]
    assert sb._CHOICE_CRAFT_STATE["done"] is True
    assert reclicks == [(sb.TASK_TITLE, sb._give_link_picker)]

    # ③ 读格异常：不触发打造（保持原失败重试）
    for status in ("error", "read_failed", "no_panel"):
        called.clear()
        sb._LAST_GIVE_TRY = 0.0
        state.update(status=status, info="读格异常")
        assert sb._extra_dialog_handler(object(), items_l, object()) is True
        assert called == ["grid"]
    assert len(reclicks) == 1  # 未打造不补点


# ---- 整理货物（妙趣横生变体，2026-12-03 实机全流程验证） ----



# ---- 周易灵力打造清单映射 + 300环打造路线（庭院优先，灵力兜底） ----

def test_lingli_mapping_and_craft_routes(monkeypatch):
    """周易面板清单匹配 + 300环打造路线：①任务文案 → 周易物品条目
    （属性前缀/炼妖石区间/天书卷号/三级不可培养配饰/等级类别/别名）；
    ②灵宝天威印（庭院+周易均可）庭院失败后灵力兜底；③金丹（仅周易）
    直接灵力打造；④双选一文案 pre_click 不提前打造；⑤双选一候选
    庭院优先、周易清单兜底。"""
    lc = sb.lingli_craft
    assert lc.find_item("属性13的忆梦符").name == "属性13忆梦符"
    assert lc.find_item("9-12属性的炼妖石").name == "9-12级炼妖石"
    assert lc.find_item("天书残卷一或二").name == "天书残卷一"
    assert lc.find_item("三级不可培养配饰（或三级佩饰盒子）").name \
        == "不可培养配饰3"
    # 佩饰盒子 OCR 级别/配佩误读自动归一三级：给与解析/灵力映射/预检一致
    assert lc.find_item("三级不可培养佩饰").name == "不可培养配饰3"
    assert lc.find_item("二级不可培养佩饰").name == "不可培养配饰3"
    assert sb.parse_required_item(
        "急人所急[江湖历练任务]快去找到一个二级不可培养佩饰"
        "(2点雅誉)，并将其交给胜天籁") == "三级不可培养配饰"
    bad_items = [("急人所急[江湖历练任务]快去找到一个二级不可培养佩饰"
                  "(2点雅誉)，并将其交给胜天籁",
                  (10, 220, 320, 290), 0.99)]
    assert "三级不可培养配饰" in sb._task_text_from_items(bad_items)
    assert sb._task_text_from_items(bad_items).count("二级") == 0
    bad_plans, _ = sb._give_plan(sb._task_text_from_items(bad_items),
                                 "二级不可培养佩饰", None)
    assert {n for _k, n, _e in bad_plans} == {"三级佩饰盒子", "不可培养配饰3"}
    assert bad_plans and bad_plans[0][0] == "registered"
    # OCR 抖动归一（2026-12-30 用户要求）：数字连写/漏符号/漏字/符号误读
    assert sb.normalize_task_ocr("找到一个1114级装备") == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个1114装备") == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个11～14级装备") \
        == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个11——14级装备") \
        == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个11—14及装备") \
        == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个11-14装备") == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个11 14级装备") \
        == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个11-14级装各") \
        == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个11-14级装") \
        == "找到一个11-14级装备"
    assert sb.normalize_task_ocr("找到一个1级或2宝宝装备") \
        == "找到一个1-2级宝宝装备"
    assert sb.normalize_task_ocr("找到一个912属性的炼妖石") \
        == "找到一个9-12属性的炼妖石"
    assert sb.normalize_task_ocr("找到一个9 12属性的炼妖石") \
        == "找到一个9-12属性的炼妖石"
    assert sb.normalize_task_ocr("找到一个属性912的炼妖石") \
        == "找到一个属性9-12的炼妖石"
    assert sb.normalize_task_ocr("找到一个1级或2级宝宝装备(4点雅誉)") \
        == "找到一个1-2级宝宝装备(4点雅誉)"
    assert sb.normalize_task_ocr("找到一个12级宝宝装备(4点雅誉)") \
        == "找到一个1-2级宝宝装备(4点雅誉)"
    # 2026-12-31 实机「1级或2级宝宝支备」：装→支需确定性归一为装备，
    # 否则 lingli find_item 映射不到周易「一级孩子装备」、无灵力兜底
    assert sb.normalize_task_ocr("找到一个1级或2级宝宝支备(4点雅誉)") \
        == "找到一个1-2级宝宝装备(4点雅誉)"
    assert sb.normalize_task_ocr("找到一个11-14级支备") \
        == "找到一个11-14级装备"
    assert lc.find_item("1-2级宝宝支备").name == "一级孩子装备"
    # 等级类别：庭院路线归一成立时，灵力路线必须同步有周易条目兜底
    # （未在确定性修复表内的残留脏类别也不得丢掉灵力路线）
    _lk, _li, _lt, _lent = sb._lingli_craft_key([
        ("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
        ("快去找到一个1级或2级宝宝奇备(4点雅誉)，并将其交给村长",
         (30, 252, 330, 295), 0.99)])
    assert _lent is not None and _lent.name == "一级孩子装备"
    # 归一抹平的脏类别（未在确定性修复表内）仍须触发 2x 重识别
    assert sb._give_level_inexact(
        "急人所急[江湖历练任务]快去找到一个1-2级宝宝装备(4点雅誉)"
        "，并将其交给村长") is False
    assert sb._give_level_inexact(
        "急人所急[江湖历练任务]快去找到一个1级或2级宝宝奇备(4点雅誉)"
        "，并将其交给村长") is True
    # 漏字物品名唯一近似恢复（「千年寒」→「千年寒铁」）；歧义不猜
    dropped = ("急人所急[江湖历练任务]快去找到一个千年寒(3点雅誉)"
               "，并将其交给郭小二")
    assert sb.parse_required_item(dropped) == "千年寒铁"
    dropped_plans, _ = sb._give_plan(dropped, "千年寒", None)
    assert [(k, n) for k, n, _e in dropped_plans] == [("registered", "千年寒铁")]
    assert sb._resolve_item_name_ocr("灵宝天印") == "灵宝天印"  # 两印歧义不猜
    assert lc.find_item("1级或2级宝宝装备").name == "一级孩子装备"
    assert lc.find_item("11~14级装备").name == "11级装备"
    assert lc.find_item("天外石").name == "天外飞石"
    assert lc.find_item("金丹").page == 2
    assert lc.find_item("不存在的物品") is None

    monkeypatch.setattr(sb, "log", lambda *a, **k: None)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_craft_fail_end",
                        lambda: True)
    monkeypatch.setattr(sb.task_tracker, "track_task",
                        lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(sb, "COURTYARD_CRAFT_ATTEMPTS", 1)
    monkeypatch.setattr(sb.courtyard_craft, "bag_has_item",
                        lambda *a, **k: (False, "无"))
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: (False, "灵气不足"))
    _real_lingli_precheck = sb._lingli_bag_precheck
    monkeypatch.setattr(sb, "_lingli_bag_precheck",
                        lambda *a, **k: (False, "无"))
    calls = []

    def fake_lingli(win, name, prefix=""):
        calls.append(name)
        return True, "ok"

    monkeypatch.setattr(sb.lingli_craft, "craft_item", fake_lingli)
    items = [("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
             ("快去找到一个灵宝天威印(7点雅誉），并将其交给殷丞相",
              (30, 252, 300, 275), 0.99)]
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(None, items, None)
    assert calls == ["灵宝天威印"]
    assert sb._CRAFT_TASK_STATE["done"] is True

    calls.clear()
    items_jd = [("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
                ("快去找到一个金丹(40点雅誉），并将其交给殷丞相",
                 (30, 252, 300, 275), 0.99)]
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(None, items_jd, None)
    assert calls == ["金丹"]

    # 2026-12-30 庭院面板清单（27 项替代口头约定）：
    # ① 面板新增物品（此前只走灵力打造）现在庭院可打造、庭院优先
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: True)
    for t in ("找到一个千年寒铁(3点雅誉)，并将其交给崔无眠",
              "找到一个星梦石(3点雅誉)，并将其交给翠花",
              "找到一个灵心要诀(14点雅誉)，并将其交给殷丞相",
              "找到一个超级变身卡(5点雅誉)，并将其交给殷夫人",
              "找到一个天书残卷一或二(3点雅誉)，并将其交给阎罗王"):
        ks = [("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
              ("快去" + t, (30, 252, 330, 295), 0.99)]
        assert sb._courtyard_craft_key(ks)[0] is not None, t
    # 面板无卷二/六：只要求卷二或六时不算庭院可打造；面板外具体石名
    #（口头约定遗留的辟邪珠等）也不再视为可打造
    ks = [("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
          ("快去找到一个天书残卷二或六(3点雅誉)，并将其交给阎罗王",
           (30, 252, 330, 295), 0.99)]
    assert sb._courtyard_craft_key(ks)[0] is None
    assert not sb._is_courtyard_craftable("属性13的辟邪珠",
                                          "找到一个属性13的辟邪珠")
    # ② 类名/卷号类物品的背包预检沿用灵力预检同一套专门复核（超级变身卡/
    #    三级不可培养配饰全格悬停、天书残卷按卷号），不退化成纯图标检索
    pre_at = []
    monkeypatch.setattr(
        sb, "_lingli_bag_precheck",
        lambda win, item, text, entry=None:
        pre_at.append(item) or (False, "无"))
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: (True, "ok"))
    for t, want in (
            ("找到一个超级变身卡(5点雅誉)，并将其交给殷夫人", "超级变身卡"),
            ("找到一个天书残卷一或二(3点雅誉)，并将其交给阎罗王",
             "天书残卷一或二"),
            ("找到一个三级不可培养配饰(2点雅誉)，并将其交给胜天籁",
             "三级不可培养配饰")):
        ks = [("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
              ("快去" + t, (30, 252, 330, 295), 0.99)]
        sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
        sb._courtyard_craft_guard_impl(None, ks, None)
        assert pre_at == [want], t
        pre_at.clear()
    # 恢复后续用例依赖的打桩
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: (False, "灵气不足"))
    monkeypatch.setattr(sb, "_lingli_bag_precheck",
                        lambda *a, **k: (False, "无"))
    calls.clear()

    # 多选一（二选一）也要背包预检 + 缺物按雅誉顺序逐个尝试打造：贵的
    # 无法打造就换便宜的（2026-12-31 用户规则）。
    calls.clear()
    vols_scan = []
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_volumes",
        lambda win, vols, prefix="":
        vols_scan.append(sorted(vols)) or (False, "无"))

    def fake_lingli_multi(win, name, prefix=""):
        calls.append(name)
        if name == "千年魂石":
            return False, "灵力不足：当前灵力 1000，需要 57809"
        return True, "ok"

    monkeypatch.setattr(sb.lingli_craft, "craft_item", fake_lingli_multi)
    items_multi = [
        ("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
        ("快去找到一个千年魂石(40点雅誉)或天书残卷一或二(3点雅誉)"
         "，并将其交给殷丞相", (30, 252, 330, 295), 0.99)]
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(None, items_multi, None)
    assert vols_scan == [[1, 2]]
    assert calls == ["千年魂石", "天书残卷一"]  # 贵的失败 → 换便宜的
    assert sb._CRAFT_TASK_STATE["done"] is True

    # 背包预检命中任一候选（已有天书残卷）→ 跳过打造
    calls.clear()
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_volumes",
        lambda win, vols, prefix="":
        vols_scan.append(sorted(vols)) or (True, "已有"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(None, items_multi, None)
    assert calls == [] and sb._CRAFT_TASK_STATE["done"] is True
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_volumes",
        lambda win, vols, prefix="":
        vols_scan.append(sorted(vols)) or (False, "无"))

    offers = [sb.task_info.GiveOffer(name="千年魂石", honor=40),
              sb.task_info.GiveOffer(name="天书残卷一", honor=3)]
    _k, name, route = sb._choice_craft_key(offers, "殷丞相")
    # 2026-12-30 庭院面板清单：千年魂石/天书残卷均可庭院打造（庭院优先）
    assert route == "courtyard" and name == "千年魂石"
    offers2 = [sb.task_info.GiveOffer(name="千年魂石", honor=40),
               sb.task_info.GiveOffer(name="灵宝天威印", honor=3)]
    _k, name, route = sb._choice_craft_key(offers2, "殷丞相")
    assert route == "courtyard" and name == "千年魂石"
    # 面板无卷二/六：天书残卷二或六 无庭院候选 -> 键为空
    assert sb._choice_craft_key(
        [sb.task_info.GiveOffer(name="天书残卷二或六", honor=3)],
        "殷丞相") == (None, "", "")

    # 双选一面板缺物兜底：候选顺序逐个尝试，贵项庭院/灵力都失败后换
    # 便宜的 9-12级炼妖石成功（2026-12-31）
    fb_cy, fb_ll, fb_closed = [], [], []
    monkeypatch.setattr(
        sb.courtyard_craft, "craft_item",
        lambda win, name, prefix="":
        fb_cy.append(name) or (False, "灵气不足"))
    monkeypatch.setattr(
        sb.lingli_craft, "craft_item",
        lambda win, name, prefix="":
        fb_ll.append(name) or (
            (True, "ok") if name == "9-12级炼妖石" else (False, "灵力不足")))
    monkeypatch.setattr(sb.give_flow, "close_choice_panel",
                        lambda win, prefix="": fb_closed.append(1) or True)
    sb._CHOICE_CRAFT_STATE.update(key=None, done=False, fails=0,
                                   last_try=0.0)
    offers_z = [sb.task_info.GiveOffer(name="灵宝诸天印", honor=21),
                sb.task_info.GiveOffer(name="9-12属性的炼妖石", honor=2)]
    assert sb._choice_craft_fallback(None, offers_z, "小马") is True
    assert fb_closed == [1]
    assert fb_cy == ["灵宝诸天印", "9-12属性的炼妖石"]
    assert fb_ll == ["灵宝诸天印", "9-12级炼妖石"]
    assert sb._CHOICE_CRAFT_STATE["done"] is True
    # 恢复后续 ⑥ 依赖的打桩
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: (False, "灵气不足"))
    monkeypatch.setattr(sb.lingli_craft, "craft_item", fake_lingli)

    # ⑥ 打造开关（2026-12-19 用户规则，默认均开）：
    # 庭院关 → 重叠物品（灵宝天威印）直接走灵力打造
    calls.clear()
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: False)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: True)
    sb._courtyard_craft_guard_impl(None, items, None)
    assert calls == ["灵宝天威印"]
    # 灵力关 → 只走庭院（庭院失败也不走灵力兜底）；背包没有 + 庭院
    # 失败 → 默认打开的「无法提交物品时结束任务」开关触发结束任务
    calls.clear()
    called_cy = []
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: False)
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, name, prefix="":
                        called_cy.append(name) or (False, "灵气不足"))
    with pytest.raises(sb.GiveItemUnavailable):
        sb._courtyard_craft_guard_impl(None, items, None)
    assert called_cy == ["灵宝天威印"] and calls == []
    # 都关 → 跳过打造（不调任何 craft_item）
    called_cy.clear()
    calls.clear()
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: False)
    sb._courtyard_craft_guard_impl(None, items, None)
    assert called_cy == [] and calls == []
    assert sb._CRAFT_TASK_STATE["key"] is None
    # 双选一 _choice_craft_key 同样服从开关
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: True)
    _k, name, route = sb._choice_craft_key(offers, "殷丞相")
    assert route == "lingli" and name == "千年魂石"
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: False)
    # 2026-12-30 庭院面板清单后 千年魂石 也可庭院打造：只开庭院走庭院
    _k, name, route = sb._choice_craft_key(offers, "殷丞相")
    assert route == "courtyard" and name == "千年魂石"
    _k, name, route = sb._choice_craft_key(offers2, "殷丞相")
    assert route == "courtyard" and name == "千年魂石"

    # ⑦ 天书残卷背包预检按卷号走 bag_has_volumes；旧给与面板无可交物品
    #    → 关面板去打造（庭院优先，灵力兜底），不再空转
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_give_honor_high_first",
                        lambda: True)
    vols_calls = []
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_volumes",
        lambda win, vols, prefix="":
        vols_calls.append(sorted(vols)) or (True, "已有"))
    found, _binfo = _real_lingli_precheck(
        None, "天书残卷五、七、八或九",
        "急人所急[江湖历练任务]快去找到一个天书残卷五、七、八或九"
        "(3点雅誉)，并将其交给彩翼仙子", None)
    assert found is True and vols_calls == [[5, 7, 8, 9]]

    # ⑦a 换环过渡帧 1x 丢卷号（2026-12-30 18:41 实机「天书残卷」）→ 2x
    #     重识别补回卷号再按卷号背包预检，不再「卷号未解析」跳过直接打造
    lost = ("急人所急[江湖历练任务]快去找到一个天书残卷(3点雅誉)，"
            "并将其交给鱼老")
    fixed = ("急人所急[江湖历练任务]快去找到一个天书残卷第一卷(3点雅誉)，"
             "并将其交给鱼老")
    zoom_calls = []
    _real_zoom = sb._give_text_zoom
    _real_precheck = sb._lingli_bag_precheck
    monkeypatch.setattr(sb, "_give_text_zoom",
                        lambda win: zoom_calls.append(1) or fixed)
    assert sb._craft_text_best(object(), lost) == fixed
    assert zoom_calls == [1]
    assert sb._craft_text_best(object(), fixed) == fixed  # 带卷号不重读
    assert zoom_calls == [1]
    vols_calls.clear()
    crafted = []
    monkeypatch.setattr(sb, "_lingli_bag_precheck", _real_lingli_precheck)
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: crafted.append(1) or (True, "ok"))
    items_lost = [("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
                  ("快去找到一个天书残卷(3点雅誉)，并将其交给鱼老",
                   (30, 252, 330, 295), 0.99)]
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(object(), items_lost, None)
    assert vols_calls == [[1]] and crafted == []
    assert sb._CRAFT_TASK_STATE["done"] is True
    monkeypatch.setattr(sb, "_give_text_zoom", _real_zoom)
    monkeypatch.setattr(sb, "_lingli_bag_precheck",
                        lambda *a, **k: (False, "无"))
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: (False, "灵气不足"))

    closed = []
    monkeypatch.setattr(sb.give_flow, "close_give_panel",
                        lambda win, prefix="": closed.append(1) or True)
    calls.clear()
    sb._CHOICE_CRAFT_STATE.update(key=None, done=False, fails=0, last_try=0.0)
    ret = sb._old_give_craft_fallback(
        None,
        "急人所急[江湖历练任务]快去找到一个天书残卷五、七、八或九"
        "(3点雅誉)，并将其交给彩翼仙子", "彩翼仙子")
    assert ret is True and closed == [1]
    assert calls == ["天书残卷五"]

    # ⑦b 灵力打造同名异款（用户 2026-12-24）：
    # - 三级不可培养配饰：打造成品「不可培养配饰3」（模板不同）也可交；
    # - 1级或2级孩子装备：打造成品「一级孩子装备」；普通「木剑」等级1；
    # - 超级变身卡：成品名「超级变身卡」，普通为稀有xx属性卡；
    # - 双选一孩子装备缺物庭院优先（2026-12-30 实机聚灵台可打造 1级
    #   宝宝装备）、庭院失败/关闭灵力兜底。
    alias_calls, acc_calls = [], []
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_accessory",
        lambda win, prefix="":
        acc_calls.append(prefix or "") or (True, "已有"))
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_alias",
        lambda win, task_name, prefix="":
        alias_calls.append(task_name) or (True, "已有"))
    acc_text = ("急人所急[江湖历练任务]快去找到一个三级不可培养配饰"
                "(2点雅誉)，并将其交给胜天籁")
    found, _binfo = _real_lingli_precheck(
        None, "三级不可培养配饰", acc_text, None)
    assert found is True and len(acc_calls) == 1 and alias_calls == []
    found, _binfo = _real_lingli_precheck(
        None, "二级不可培养佩饰",
        "急人所急[江湖历练任务]快去找到一个二级不可培养佩饰"
        "(2点雅誉)，并将其交给胜天籁", None)
    assert found is True and len(acc_calls) == 2 and alias_calls == []
    found, _binfo = _real_lingli_precheck(
        None, "超级变身卡",
        "急人所急[江湖历练任务]快去找到一个超级变身卡"
        "(5点雅誉)，并将其交给殷夫人", None)
    assert found is True and alias_calls == ["超级变身卡"]

    ent = sb.item_catalog.find_by_name("三级佩饰盒子")
    k_text = ("急人所急[江湖历练任务]快去找到一个三级佩饰盒子"
              "(2点雅誉)，并将其交给胜天籁")
    plans, _ = sb._give_plan(k_text, "三级佩饰盒子", ent)
    reg_names = [n for k, n, _e in plans if k == "registered"]
    assert "三级佩饰盒子" in reg_names
    assert "不可培养配饰3" in reg_names  # 2026-12-24 采集的独立模板条目
    assert all(k != "alias" for k, _n, _e in plans)
    plans, _ = sb._give_plan(k_text, "三级佩饰盒子", ent, allow_alt=True)
    assert [k for k, _n, _e in plans][-1] == "alias"
    pat = sb.item_catalog.alias_hover_pattern("三级不可培养配饰")
    assert sb._entry_tooltip_matcher(ent, pat)("不可培养配饰3")
    assert not sb._entry_tooltip_matcher(ent, pat)("二级佩饰盒子")

    matchers, _ = sb._choice_matchers(
        [sb.task_info.GiveOffer(name="三级不可培养配饰")])
    assert matchers[0][1]("不可培养配饰3", None, ["不可培养配饰3"])
    lm, _ = sb._choice_matchers(
        [sb.task_info.GiveOffer(name="1级或2级孩子装备")])
    assert lm[0][1]("一级孩子装备", None, ["一级孩子装备"])
    assert lm[0][1]("木剑", 1, ["木剑", "宝宝的武器，可以增加攻击",
                               "等级：1级"])
    assert not lm[0][1]("木剑", 3, ["木剑", "宝宝的武器，可以增加攻击",
                                   "等级：3级"])
    # 人物装备胸甲【等级】二级不是宝宝装备（2026-12-30 实机误报）
    assert not lm[0][1]("胸甲", 2, [
        "胸甲", "铁的背心甲，能增加一些防御", "【等级】二级",
        "【装备部位】衣服", "【装备角色】男", "【品质】贴身"])
    # 普通装备等级类别（11~14级装备）仍认人物装备【等级】行
    lm_gear, _ = sb._choice_matchers(
        [sb.task_info.GiveOffer(name="11~14级装备")])
    assert lm_gear[0][1]("胸甲", 12, [
        "胸甲", "【等级】十二级", "【装备部位】衣服"])
    # 300环给与面板 NPC 名仅做日志记录、不再强制比对拦截（用户 2026-12-30）：
    # 2 字短名异体字「嬤娘/嬤嬤」vs「嬷嬷」不得原地卡住给与。
    logs = []
    monkeypatch.setattr(sb, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))
    monkeypatch.setattr(sb, "_give_target_zoom", lambda win: "嬤嬤")
    assert sb._give_npc_guard(None, "嬤娘", "嬷嬷") == "嬤娘"
    assert logs and "仅记录，不拦截" in logs[-1][1]
    # 2x 重识别与面板一致时仍采用复核名（日志/缓存键口径不变）
    monkeypatch.setattr(sb, "_give_target_zoom", lambda win: "太白金星")
    assert sb._give_npc_guard(None, "太白星", "太白金星") == "太白金星"
    cp = sb._choice_catalog_possible(
        [sb.task_info.GiveOffer(name="三级不可培养配饰")])
    assert cp("不可培养配饰3") is True and cp("海蓝石") is False

    _k, cname, route = sb._choice_craft_key(
        [sb.task_info.GiveOffer(name="1级或2级宝宝装备")], "村长")
    assert route == "courtyard" and cname == "1-2级宝宝装备"
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: False)
    _k, cname, route = sb._choice_craft_key(
        [sb.task_info.GiveOffer(name="1级或2级宝宝装备")], "村长")
    assert route == "lingli" and cname == "一级孩子装备"
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: True)
    lvl_calls = []
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_category_level",
        lambda win, cat, low, high, prefix="":
        lvl_calls.append((cat, low, high)) or (True, "已有"))
    found, _ = _real_lingli_precheck(
        None, "1级或2级孩子装备",
        "急人所急[江湖历练任务]快去找到一个1级或2级孩子装备"
        "(4点雅誉)，并将其交给村长", None)
    assert found is True and lvl_calls == [("宝宝装备", 1, 2)]
    gear_calls = []
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_level",
        lambda win, low, high, prefix="":
        gear_calls.append((low, high)) or (True, "已有"))
    found, _ = _real_lingli_precheck(
        None, "11~14级装备",
        "急人所急[江湖历练任务]快去找到一个11~14级装备"
        "(30点雅誉)，并将其交给空慈方丈", None)
    assert found is True and gear_calls == [(11, 14)]

    # 2026-12-30 实机：守卫遇 1-2 级宝宝装备缺物 → 聚灵台先打造（背包
    # 预检走 bag_has_category_level），庭院失败再灵力打造兜底。
    lv_text = ("急人所急[江湖历练任务]快去找到一个1级或2级宝宝装备"
               "(4点雅誉)，并将其交给村长")
    lv_items = [(lv_text, (10, 252, 330, 280), 0.99)]
    lv_scan = []
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_category_level",
        lambda win, cat, low, high, prefix="":
        lv_scan.append((cat, low, high)) or (False, "背包未找到"))
    cy_craft, lc_craft = [], []
    monkeypatch.setattr(
        sb.courtyard_craft, "craft_item",
        lambda win, name, prefix="":
        cy_craft.append(name) or (False, "灵气不足"))
    monkeypatch.setattr(
        sb.lingli_craft, "craft_item",
        lambda win, name, prefix="":
        lc_craft.append(name) or (True, "ok"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(None, lv_items, None)
    assert lv_scan == [("宝宝装备", 1, 2)]
    assert cy_craft == ["1-2级宝宝装备"]
    assert lc_craft == ["一级孩子装备"] and sb._CRAFT_TASK_STATE["done"]
    # 2026-12-31 实机 OCR「宝宝支备」：归一后必须照常庭院优先 + 灵力
    # 兜底（脏名称曾使 lingli 路线缺失，灵气不足直接结束任务）
    lv_scan.clear()
    cy_craft.clear()
    lc_craft.clear()
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    dirty_items = [(lv_text.replace("宝宝装备", "宝宝支备"),
                    (10, 252, 330, 280), 0.99)]
    sb._courtyard_craft_guard_impl(None, dirty_items, None)
    assert lv_scan == [("宝宝装备", 1, 2)]
    assert cy_craft == ["1-2级宝宝装备"]
    assert lc_craft == ["一级孩子装备"] and sb._CRAFT_TASK_STATE["done"]
    # 恢复后续 ⑨ 依赖的打桩（宝宝装备预检未命中 → 庭院失败 → 灵力兜底）
    monkeypatch.setattr(sb.lingli_craft, "craft_item", fake_lingli)
    monkeypatch.setattr(
        sb.courtyard_craft, "craft_item",
        lambda win, name, prefix="":
        called_cy.append(name) or (False, "灵气不足"))
    monkeypatch.setattr(
        sb.courtyard_craft, "bag_has_category_level",
        lambda *a, **k: (False, "无"))

    # ⑧ 环数刷新：站定门用 WalkGuard；读数回退按 OCR 掉位忽略；
    #    1x 小字 1/300 由 2x 放大复核纠正为 11/300
    monkeypatch.setattr(sb.app_utils, "ring_progress_set",
                        lambda *a, **k: None)
    monkeypatch.setattr(sb.debug_overlay, "set_progress",
                        lambda *a, **k: None)
    monkeypatch.setattr(sb, "_ring_stats_note", lambda *a, **k: None)
    from src.device import dialog_common as dc
    dc._LAST_OPTION_CLICK.update(at=0.0, text="", grace=0.0)
    sb._RING_STATE.update(no=12, total=300, active=True, read_at=0.0)
    assert sb._publish_ring(None, 1, 300) is False
    assert sb._RING_STATE["no"] == 12
    assert sb._publish_ring(None, 13, 300) is True
    assert sb._RING_STATE["no"] == 13
    sb._RING_STATE["read_at"] = 0.0  # 上次刷新间隔已到

    reads = []
    tw_idle = {"v": 20.0}
    monkeypatch.setattr(sb.app_utils, "track_walk_idle_seconds",
                        lambda: tw_idle["v"])
    monkeypatch.setattr(sb, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(sb.battle_lib, "watch_in_battle", lambda: False)
    monkeypatch.setattr(sb, "dialog_frame_score", lambda img: 0.0)
    monkeypatch.setattr(sb, "read_chain_progress",
                        lambda win, prefix="":
                        reads.append(1) or ((20, 300), "ok"))
    monkeypatch.setattr(sb._RING_WALK, "walking",
                        lambda win=None, img=None, quick_verify=False: True)
    assert sb._ring_refresh_tick(None, [], None) is False and reads == []
    monkeypatch.setattr(sb._RING_WALK, "walking",
                        lambda win=None, img=None, quick_verify=False: False)
    # 刚点过追踪链接起步窗口内不刷新（2026-12-30 18:55 庭院打造完点链接
    # 7s 后到期环数刷新打断寻路，人物站定空等 15s 看门狗才补点）
    tw_idle["v"] = 3.0
    assert sb._ring_refresh_tick(None, [], None) is False and reads == []
    tw_idle["v"] = 20.0
    assert sb._ring_refresh_tick(None, [], None) is True
    assert reads == [1] and sb._RING_STATE["no"] == 20

    # 环数刷新后立即补点追踪链接恢复寻路（不等 15s 看门狗）；战斗中不点
    reclicks2, marked = [], []
    monkeypatch.setattr(
        sb.task_tracker, "track_task",
        lambda win, title, **k:
        reclicks2.append((title, k.get("green_picker"))) or (True, "ok"))
    monkeypatch.setattr(sb.app_utils, "mark_track_walk",
                        lambda: marked.append(1))
    assert sb._reclick_track_after_refresh(object()) is True
    assert reclicks2 == [(sb.TASK_TITLE, sb._give_link_picker)]
    assert marked == [1]
    monkeypatch.setattr(sb.battle_lib, "watch_in_battle", lambda: True)
    assert sb._reclick_track_after_refresh(object()) is False
    assert len(reclicks2) == 1
    monkeypatch.setattr(sb.battle_lib, "watch_in_battle", lambda: False)

    # ⑧b 对话框选项点击保护窗口：点开战选项「我来助你平静」后 20s 内
    #    环数刷新不投递 Alt+Q（2026-12-23 实机：点完 2s 后恰逢进战斗）；
    #    窗口过期且未进战斗后恢复刷新。
    reads.clear()
    sb._RING_STATE["read_at"] = 0.0
    dc.mark_option_clicked("我来助你平静。")
    assert dc.option_click_grace_left() > 15.0
    assert sb._ring_refresh_tick(None, [], None) is False and reads == []
    dc._LAST_OPTION_CLICK["at"] -= 30.0
    assert dc.option_click_grace_left() == 0.0
    assert sb._ring_refresh_tick(None, [], None) is True and reads == [1]
    assert sb._RING_STATE["no"] == 20

    monkeypatch.setattr(sb.task_panel, "ensure_group_expanded",
                        lambda *a, **k: (True, "ok", None))
    row = _fake_row("历练征程", (450, 540, 520, 560), 550)
    monkeypatch.setattr(sb.task_panel, "read_list_rows",
                        lambda w: ([row], "ok"))
    monkeypatch.setattr(sb.task_panel, "find_group_row",
                        lambda rows, kw: rows[0])
    monkeypatch.setattr(sb.task_panel, "first_child_row",
                        lambda rows, g, kw=None: rows[0])
    monkeypatch.setattr(sb.task_panel, "select_row",
                        lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(
        sb.task_panel, "read_detail_lines",
        lambda w: ([("目前环数：1/300", (500, 300, 700, 320), 0.99)], "ok"))
    monkeypatch.setattr(
        sb.task_panel, "read_detail_lines_zoom",
        lambda w, zoom=2.0:
        ([("目前环数：11/300", (500, 300, 700, 320), 0.99)], "ok"))
    ring, _info = sb._read_ring_from_child(object())
    assert ring == (11, 300)

    # ⑧c 分组子行只有「急人所急」缺「历练征程」（2026-12-30 675 实机
    #    环数刷新 41 连败）：_read_ring_from_child 必须把目标子行关键字
    #    传给 ensure_group_expanded 要求展开；缺子行时保留真实失败原因，
    #    不被「任务详情无目前环数」覆盖（不进详情轮询）。
    kw_seen = []

    def _fake_ensure(win, keyword=None, prefix=None, abort_check=None,
                     child_keyword=None):
        kw_seen.append(child_keyword)
        return True, "ok", None
    monkeypatch.setattr(sb.task_panel, "ensure_group_expanded",
                        _fake_ensure)
    monkeypatch.setattr(sb.task_panel, "first_child_row",
                        lambda rows, g, kw=None:
                        rows[0] if kw is None or kw in rows[0]["text"]
                        else None)
    row_jr = _fake_row("急人所急", (450, 460, 520, 480), 470)
    monkeypatch.setattr(sb.task_panel, "read_list_rows",
                        lambda w: ([row_jr], "ok"))
    detail_calls = []
    monkeypatch.setattr(sb.task_panel, "read_detail_lines",
                        lambda w: detail_calls.append(1) or (
                            [("急人所急", (500, 300, 700, 320), 0.99)],
                            "ok"))
    ring, fail_info = sb._read_ring_from_child(object())
    assert ring is None and kw_seen == ["历练征程"]
    assert detail_calls == []
    assert "未找到「历练征程」子行" in fail_info

    # ⑨ 缺目标 / 追踪 1x 读坏时的守卫触发（941/810 实机）：
    # 941：给与目标换行读不出（签名退回默认）；810：1x 读成「912属性
    # 的炼」（丢连字符+截断）。两者都要照常背包预检 + 打造。
    sb._reset_give_target_mem()
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    calls.clear()
    items_nl = [
        ("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
        ("快去找到一个1级或2级宝宝装备(4点雅誉)",
         (30, 252, 330, 280), 0.99),
    ]
    sb._courtyard_craft_guard_impl(None, items_nl, None)
    assert calls == ["一级孩子装备"]
    assert sb._CRAFT_TASK_STATE["done"] is True

    calls.clear()
    cy_names = []
    sb._reset_give_target_mem()
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    monkeypatch.setattr(sb.courtyard_craft, "bag_has_category_item",
                        lambda *a, **k: (False, "无"))
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, name, prefix="":
                        cy_names.append(name) or (False, "灵气不足"))
    monkeypatch.setattr(
        sb, "_give_text_zoom",
        lambda win: "急人所急[江湖历练任务]快去找到一个9-12属性的炼妖石"
                    "(2点雅誉)，并将其交给乌鸡国御林军")
    items_912 = [
        ("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
        ("快去找到一个912属性的炼", (30, 252, 330, 280), 0.99),
    ]
    sb._courtyard_craft_guard_impl(object(), items_912, None)
    assert cy_names == ["9-12属性的炼妖石"]
    assert calls == ["9-12级炼妖石"]
    assert sb._CRAFT_TASK_STATE["done"] is True

    # 缺物判定：空面板/属性全不达标/等级全不达标 = 真缺物；
    # 「悬停未读到名称」属瞬态，不触发打造。
    assert sb._give_panel_absent(
        "给与面板未找到候选物品图标（12 个模板，扫 5 个储物格）")
    assert sb._give_panel_absent(
        "候选物品属性均不满足 9-12（扫 5 个储物格，读到 ['忆梦符+8']）")
    assert sb._give_panel_absent(
        "候选物品等级均不满足 1-2 级（扫 5 个储物格，读到 ['木剑 3级']）")
    assert not sb._give_panel_absent(
        "候选图标命中 2 处但悬停未读到名称（扫 5 个储物格）")

    # 旧给与面板类别分支（candidates 非空）缺物 → 关面板去打造兜底；
    # 瞬态失败不触发；给与成功清打造状态（防下一环同物品复用 done）。
    fb_calls = []
    monkeypatch.setattr(sb, "_old_give_craft_fallback",
                        lambda win, text, target:
                        fb_calls.append((text, target)) or True)
    monkeypatch.setattr(sb.give_flow, "give_choice_panel_in_items",
                        lambda items: False)
    monkeypatch.setattr(sb.give_flow, "give_panel_open", lambda img_np: True)
    monkeypatch.setattr(sb, "_capture_tick", lambda win, items: False)
    panel_text = ("急人所急[江湖历练任务]快去找到一个9-12属性的炼妖石"
                  "(2点雅誉)，并将其交给乌鸡国御林军")
    items_panel = [
        ("急人所急[江湖历练任务]", (30, 231, 189, 253), 0.99),
        ("快去找到一个9-12属性的炼妖石(2点雅誉)，并将其交给乌鸡国御林军",
         (30, 252, 330, 295), 0.99),
    ]
    monkeypatch.setattr(sb, "_give_text_best", lambda win, text: panel_text)
    monkeypatch.setattr(sb, "_log_give_structure", lambda *a, **k: None)
    monkeypatch.setattr(sb.give_flow, "read_give_npc", lambda win, **k: "")
    monkeypatch.setattr(sb, "_give_panel_log", lambda *a, **k: None)
    monkeypatch.setattr(sb.give_flow, "pick_and_give_attr",
                        lambda *a, **k:
                        (False, "给与面板未找到候选物品图标"
                                "（10 个模板，扫 5 个储物格）"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    sb._extra_dialog_handler(object(), items_panel, object())
    assert len(fb_calls) == 1

    monkeypatch.setattr(sb.give_flow, "pick_and_give_attr",
                        lambda *a, **k:
                        (False, "候选图标命中 2 处但悬停未读到名称"
                                "（扫 5 个储物格）"))
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    sb._extra_dialog_handler(object(), items_panel, object())
    assert len(fb_calls) == 1

    # 预检误判「已有」（done=True → alt_ok）与给与面板「属性均不满足」
    # 矛盾：以给与面板为准解锁打造兜底并清预检状态（2026-12-30 实机
    # 462339810 预检把「物理吸收率 +11.3%」误当炼妖石，卡死 3h45m）
    monkeypatch.setattr(sb.give_flow, "pick_and_give_attr",
                        lambda *a, **k:
                        (False, "候选物品属性均不满足 9-12"
                                "（扫 5 个储物格，读到 ['忆梦符+8']）"))
    sb._CRAFT_TASK_STATE.update(key=("x",), done=True, fails=0)
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    sb._extra_dialog_handler(object(), items_panel, object())
    assert len(fb_calls) == 2
    assert sb._CRAFT_TASK_STATE["done"] is False

    monkeypatch.setattr(sb.give_flow, "pick_and_give_attr",
                        lambda *a, **k: (True, "已给与「9-12级炼妖石」"))
    sb._CRAFT_TASK_STATE.update(key=("x",), done=True, fails=2)
    sb._CHOICE_CRAFT_STATE.update(key=("x",), done=True, fails=2,
                                   last_try=1.0)
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    sb._extra_dialog_handler(object(), items_panel, object())
    assert sb._CRAFT_TASK_STATE["done"] is False
    assert sb._CHOICE_CRAFT_STATE["done"] is False

    # P0-4（2026-12-31）：已打造过仍无可交物品 → 不再静默留着给与面板
    # 空转：关面板、WARN（连续 3 次升级一条 ERROR）、不重复打造。
    logs4 = []
    monkeypatch.setattr(sb, "log",
                        lambda msg, level="INFO": logs4.append((level, msg)))
    done_offers = [sb.task_info.GiveOffer(name="灵宝天威印", honor=7)]
    done_cands = sb._choice_craft_candidates(done_offers, "殷丞相")
    assert done_cands
    sb._CHOICE_CRAFT_STATE.update(
        key=sb._choice_craft_ring_key(done_cands), done=True, fails=0,
        last_try=0.0, done_miss=0, alerted=False)
    closed4, craft4 = [], []
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda *a, **k: craft4.append(1) or (True, "ok"))
    for _ in range(3):
        assert sb._choice_craft_fallback(
            None, done_offers, "殷丞相",
            close_fn=lambda win, prefix="": closed4.append(1) or True
        ) is True
    assert len(closed4) == 3 and craft4 == []
    assert [lv for lv, _m in logs4] == ["WARN", "WARN", "ERROR"]
    assert "已打造过仍无可交物品" in logs4[-1][1]
    assert sb._CHOICE_CRAFT_STATE["done"] is True

    # alt_ok 同时认面板兜底那本账：打造成功（_CHOICE_CRAFT_STATE.done）
    # 后允许 allow_unknown 悬停认打造款成品（2026-12-31 P0-4）
    seen_alt = []
    monkeypatch.setattr(
        sb.give_flow, "pick_and_give_attr",
        lambda *a, **k: seen_alt.append(k.get("allow_unknown"))
        or (True, "已给与「9-12级炼妖石」"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._CHOICE_CRAFT_STATE.update(key=("x",), done=True, fails=0,
                                   last_try=0.0)
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    sb._extra_dialog_handler(object(), items_panel, object())
    assert seen_alt == [True]

    # 未登记等级类别分支补矛盾解锁（原 if not alt_ok 缺 alt_ok 解锁）：
    # 预检假「已有」但面板明确没有 → 清预检态并照常去打造兜底
    lv_panel_text = ("急人所急[江湖历练任务]快去找到一个11~14级装备"
                     "(30点雅誉)，并将其交给空慈方丈")
    monkeypatch.setattr(sb, "_give_text_best",
                        lambda win, text: lv_panel_text)
    lv_fb = []
    monkeypatch.setattr(sb, "_old_give_craft_fallback",
                        lambda win, text, target:
                        lv_fb.append((text, target)) or True)
    monkeypatch.setattr(sb.give_flow, "pick_and_give_level",
                        lambda *a, **k:
                        (False, "给与面板未找到候选物品图标"
                                "（0 个模板，扫 5 个储物格）"))
    sb._CRAFT_TASK_STATE.update(key=("x",), done=True, fails=0)
    sb._CHOICE_CRAFT_STATE.update(key=None, done=False, fails=0,
                                   last_try=0.0)
    monkeypatch.setattr(sb, "_LAST_GIVE_TRY", 0.0)
    sb._extra_dialog_handler(object(), items_panel, object())
    assert len(lv_fb) == 1 and sb._CRAFT_TASK_STATE["done"] is False

    # ⑩ 无法提交物品时结束任务开关（用户 2026-12-31，默认打开）：
    # 背包没有 + 庭院打造失败 + 灵力打造失败 → 抛 GiveItemUnavailable
    # 结束本次 300环（由 run_loop 捕获）；开关关闭保持旧行为继续重试。
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: True)
    monkeypatch.setattr(sb, "_lingli_bag_precheck",
                        lambda *a, **k: (False, "背包未找到「灵宝天威印」"))
    cy_fail, ll_fail = [], []
    monkeypatch.setattr(
        sb.courtyard_craft, "craft_item",
        lambda win, name, prefix="":
        cy_fail.append(name)
        or (False, "灵气不足：所需灵气 3000，灵气储存量 1000"))
    monkeypatch.setattr(
        sb.lingli_craft, "craft_item",
        lambda win, name, prefix="":
        ll_fail.append(name)
        or (False, "灵力不足：当前灵力 100，需要 14745（灵宝天威印）"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    with pytest.raises(sb.GiveItemUnavailable) as ei:
        sb._courtyard_craft_guard_impl(None, items, None)
    assert cy_fail == ["灵宝天威印"] and ll_fail == ["灵宝天威印"]
    assert "背包没有" in str(ei.value) and "灵力不足" in str(ei.value)
    assert "庭院打造与灵力打造均失败" in str(ei.value)
    assert sb._CRAFT_TASK_STATE["done"] is False
    # 开关关闭 → 旧行为：不结束任务，失败计数累加继续跟踪重试
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_craft_fail_end",
                        lambda: False)
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(None, items, None)
    assert sb._CRAFT_TASK_STATE["done"] is False
    assert sb._CRAFT_TASK_STATE["fails"] == 1
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_craft_fail_end",
                        lambda: True)
    # 背包预检无法判定（None，如未登记图标模板）不提前结束：防背包其实
    # 有货时误结束任务，交后续给与面板/兜底确认
    monkeypatch.setattr(sb.courtyard_craft, "bag_has_item",
                        lambda *a, **k: (None, "未登记背包图标模板"))
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(None, items, None)
    assert sb._CRAFT_TASK_STATE["done"] is False
    monkeypatch.setattr(sb.courtyard_craft, "bag_has_item",
                        lambda *a, **k: (False, "无"))
    # 给与面板兜底：面板无可交物品且全部打造路线失败 → 直接结束任务
    monkeypatch.setattr(sb.give_flow, "close_choice_panel",
                        lambda win, prefix="": True)
    sb._CHOICE_CRAFT_STATE.update(key=None, done=False, fails=0, last_try=0.0)
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    offers_one = [sb.task_info.GiveOffer(name="灵宝天威印", honor=7)]
    with pytest.raises(sb.GiveItemUnavailable) as ei2:
        sb._choice_craft_fallback(None, offers_one, "殷丞相")
    assert "给与面板无可交物品" in str(ei2.value)

    # ⑩ 庭院灵气明确不够（聚灵台上次读数 + 回灵外推 < 本次所需）→ 跳过
    #    庭院直接灵力打造（2026-12-31 用户）：单候选与多选一两条路
    st = {"storage": 940, "cap": 20000, "regen": 600, "at": time.time()}
    monkeypatch.setattr(sb.courtyard_craft, "_SPIRIT_STATE", st)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_courtyard_craft",
                        lambda: True)
    monkeypatch.setattr(sb.settings, "load_sanbaihuan_lingli_craft",
                        lambda: True)
    cy_skip, ll_skip = [], []
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, name, prefix="":
                        cy_skip.append(name) or (False, "灵气不足"))
    monkeypatch.setattr(sb.lingli_craft, "craft_item",
                        lambda win, name, prefix="":
                        ll_skip.append(name) or (True, "ok"))
    monkeypatch.setattr(sb, "log", lambda *a, **k: None)
    sb._CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    sb._courtyard_craft_guard_impl(None, items, None)   # 灵宝天威印 2400
    assert cy_skip == [] and ll_skip == ["灵宝天威印"]
    assert sb._CRAFT_TASK_STATE["done"] is True
    # 多选一（11~14级装备 或 天书卷）：庭院候选都明确不够 → 全部跳过，
    # 直接灵力候选；庭院 craft_item 一次都不调
    cy_skip.clear()
    ll_skip.clear()
    cands = [
        (("level", 11, 14, "杨戬"), "11-14级装备", "courtyard"),
        (("item", "tianshu", "杨戬"), "天书残卷五", "courtyard"),
        (("lingli", "11级装备", "杨戬"), "11级装备", "lingli"),
        (("lingli", "天书残卷五", "杨戬"), "天书残卷五", "lingli"),
    ]
    ok, _info, label = sb._try_craft_candidates(None, cands, "杨戬")
    assert ok and label == "灵力打造" and cy_skip == []
    assert ll_skip == ["11级装备"]
    # 灵气恢复到够（估算 ≥ 所需）自动回到庭院优先
    st["storage"] = 5000
    st["at"] = time.time()
    cy_skip.clear()
    ll_skip.clear()
    monkeypatch.setattr(sb.courtyard_craft, "craft_item",
                        lambda win, name, prefix="":
                        cy_skip.append(name) or (True, "ok"))
    ok2, _info2, label2 = sb._try_craft_candidates(None, cands, "杨戬")
    assert ok2 and label2 == "庭院打造" and cy_skip == ["11-14级装备"]
