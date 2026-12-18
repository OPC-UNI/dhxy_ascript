"""wuhuan.py：五环文本签名键（_wuhuan_text_key）归一稳定性与链接行
精确定位（_wuhuan_link_picker）。"""
from difflib import SequenceMatcher

import numpy as np

from src.device import items as item_catalog
from src.device import task_tracker
from src.tasks import wuhuan


def _make(rows):
    """合成 OCR items：[(txt, [x0, y0, x1, y1], score), ...]。"""
    return [(t, [x0, y0, x1, y1], 0.95) for t, x0, y0, x1, y1 in rows]


# 2026-10-31 实测日志中的链接行 OCR 变体（同一视觉行「去找大雁塔二层
# (13，47)情缘」被区域 OCR 以不同方式拆分/合并，签名随之翻转、每 2s
# 重复点击 22 轮）
_A = _make([  # 拆分成「去找大雁塔二」+「情缘」
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大雁塔二", 20, 249, 150, 276),
    ("情缘", 180, 249, 224, 276),
    ("24载的替身[1/5]", 19, 262, 139, 293),
    ("剩余时间：00:59:41", 22, 286, 164, 306),
])
_B = _make([  # 拆分成「47情缘」+「去找大雁塔二」（括号丢失变体）
    ("五环[五环]", 14, 233, 100, 253),
    ("47情缘", 150, 249, 224, 276),
    ("去找大雁塔二", 20, 249, 150, 276),
    ("24载的替身[1/5]", 19, 262, 139, 293),
])
_C = _make([  # 整行合并且坐标读成 1347 混入文案
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大雁塔二层1347情缘", 20, 249, 224, 276),
    ("24载的替身[1/5]", 19, 262, 139, 293),
])
_D = _make([  # 拆分成「去找大雁塔二」+「(13，47)情缘」
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大雁塔二", 20, 249, 150, 276),
    ("(13，47)情缘", 150, 249, 224, 276),
])
_E = _make([  # 场景玩家名随走动混入面板区域（签名污染实测形态）
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大雁塔二", 20, 249, 150, 276),
    ("(13，47)情缘", 150, 249, 224, 276),
    ("日行千里", 30, 340, 140, 360),
    ("老谭酸菜面", 30, 365, 160, 385),
    ("醉饮江天", 30, 390, 160, 410),
])
_F = _make([  # 链接行整个漏检（仅标题+替身行）
    ("五环[五环]", 14, 233, 100, 253),
    ("24载的替身[1/5]", 19, 262, 139, 293),
])
_G = _make([  # 真实推进：换到下一个子目标
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大唐边境(193,144)惯骗[3/5]", 20, 249, 260, 276),
])


def _sig(items):
    return wuhuan._wuhuan_text_key(items, None)


# ---- 面板 OCR 漏检的任务块 2x 重识别兜底（2026-12-10 实测）----

_DEGRADED = _make([  # 面板压明亮纹理：区域引擎只剩链接行尾部碎片
    ("五环[五环]", 14, 233, 100, 253),
    ("7,160)李冰", 141, 249, 219, 273),
    ("剩余时间：00:57:58", 19, 284, 168, 307),
])
_RECOVERED = _make([  # 同帧任务块 2x 重识别结果（全帧坐标）
    ("五环[五环]", 22, 232, 100, 251),
    ("去找大唐边境(187,160)李冰", 22, 251, 222, 271),
    ("冰的替身[1/5]", 23, 268, 123, 287),
    ("剩余时间：00:57:58", 22, 285, 165, 305),
])


def test_text_key_zoom_fallback_recovers_signature(monkeypatch):
    """正常读取无链接行（只剩尾部碎片）时，2x 重识别兜底出签名。

    2026-12-10 实机：签名恒空导致领取后 45~160s 不点追踪链接。
    """
    monkeypatch.setattr(wuhuan, "_wuhuan_zoom_items",
                        lambda _img: _RECOVERED)
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    sig = wuhuan._wuhuan_text_key(_DEGRADED, img)
    assert sig and "去找" in sig


# ---- 链接行精确定位（_wuhuan_link_picker）----

def _frame_with_link_fragments():
    """2026-10-31 实测面板形态：链接行拆成「去找大雁塔二」+「情缘」两
    碎片、替身行亮绿带下划线、剩余时间行沾绿（框重叠 3.2%）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 25:145:4] = (0, 255, 0)   # 替身行文字（亮绿笔画）
    img[287, 24:115] = (0, 255, 0)         # 替身行下划线
    img[255:268, 21:120:4] = (0, 255, 0)   # 「去找大雁塔二」碎片（亮绿）
    img[255:268, 182:222:4] = (0, 255, 0)  # 「情缘」碎片（亮绿）
    img[270, 189:220] = (0, 255, 0)        # 链接行尾下划线（31px 实线）
    return img


def _panel_items():
    return _make([
        ("五环[五环]", 14, 233, 100, 253),
        ("去找大雁塔二", 21, 251, 120, 271),
        ("情缘", 182, 252, 222, 272),
        ("24载的替身[1/5]", 19, 262, 139, 293),
        ("剩余时间：00:59:41", 22, 283, 162, 304),
    ])


def test_link_picker_refuses_when_link_line_missing():
    """链接行整段漏检（只剩替身行/剩余时间行）→ PICK_FAIL，不点任何行。

    旧路径点中替身行下划线 (69,285)（同为亮绿带下划线，颜色无法区分，
    2026-10-31 点错教训）。
    """
    img = _frame_with_link_fragments()
    items = [it for it in _panel_items() if "去找" not in it[0]
             and it[0] != "情缘"]
    assert wuhuan._wuhuan_link_picker(items, img) == task_tracker.PICK_FAIL


def _frame_with_link_fragments_no_underline():
    """链接行渲染过渡帧：碎片亮绿、行尾下划线尚未渲染（2026-11-19
    浮字劫持实测帧型——下划线检出时 green_text_center 直接点下划线，
    不会回退到「最右绿块」，浮字也就抢不走点击）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 25:145:4] = (0, 255, 0)   # 替身行文字（亮绿笔画）
    img[287, 24:115] = (0, 255, 0)         # 替身行下划线
    img[255:268, 21:120:4] = (0, 255, 0)   # 「去找大雁塔二」碎片（亮绿）
    img[255:268, 182:222:4] = (0, 255, 0)  # 「情缘」碎片（亮绿）
    return img


def test_link_picker_ignores_change_float_row():
    """任务变化绿色浮字提示（同帧、x≈200 起、与链接行纵向重叠）不得
    参与同行合并或成为点击目标。

    2026-11-19 五环实测：进度键变化确认的同一帧弹浮字，旧行采集只按
    panel_row_xmax(≥400) 过滤行首，浮字行并入链接行合并框；链接行
    过渡帧下划线未检出 → green_text_center 回退取最右绿块点到浮字
    (258,262)，浮字不可点、人物原地 93s 不动（等进度键抖动重新点链接
    才恢复）。修复后左列外浮字行被排除并从像素帧抹黑。
    """
    img = _frame_with_link_fragments_no_underline()
    img[252:269, 202:330] = (0, 255, 0)    # 浮字绿色文字块（连续实心）
    items = _make([
        ("五环[五环]", 14, 233, 100, 253),
        ("去找大雁塔二", 21, 251, 120, 271),
        ("情缘", 182, 252, 222, 272),
        ("24载的替身[1/5]", 19, 262, 139, 293),
        # 浮字（同文案，落在追踪 OCR 区域「区域左缘+300」内）
        ("去找大雁塔二层(13，47)情缘", 202, 250, 330, 274),
    ])
    pt = wuhuan._wuhuan_link_picker(items, img)
    # 修复前 ≈(265,262)（浮字中心）；修复后落在面板链接行碎片上
    assert pt[0] < 202, f"点到浮字区: {pt}"
    assert 250 <= pt[1] <= 275, f"点击行不在链接行: {pt}"


# ---- 进服装店前降落检查（2026-11-07：飞行中无法点击进店，到达布店
#      门口先 ensure_landed 再点入口；检查失败不阻断，超时兜底） ----

def _buy_env(monkeypatch, land_ok=True):
    """搭 _buy_equipments 桩环境（地图/寻路/店内交互全 mock），
    返回 (事件列表, 点击列表)。商店面板在点「我想买点东西」前不渲染
    （find_template 返回 None），模拟真实时序——面板未开时进店点击必须
    照常发生（_enter_cloth_shop 的「面板已开直接成功」短路不得提前触发）。"""
    events = []
    clicks = []
    state = {"shop_open": False}
    monkeypatch.setattr(
        wuhuan.game_map, "near_and_still",
        lambda win, name, x, y, tol=5: (False, ("长安", x, y)))
    monkeypatch.setattr(wuhuan.map_nav, "start_navigation",
                        lambda *a, **k: (True, "已点击", (0, 0)))
    monkeypatch.setattr(wuhuan, "close_scene_panels",
                        lambda win, prefix: events.append("panels"))
    monkeypatch.setattr(wuhuan, "_wait_near",
                        lambda win, target, timeout, desc, interval:
                        events.append("arrived") or (True, "已到达"))
    monkeypatch.setattr(wuhuan.zuoqi, "ensure_landed",
                        lambda win: events.append("landed")
                        or (land_ok, "已降落" if land_ok else "面板内未定位到降落按钮"))
    monkeypatch.setattr(wuhuan.zuoqi, "close_feixingyuqi_panel",
                        lambda win: events.append("closed")
                        or (True, "飞行驭器面板已关闭"))
    monkeypatch.setattr(wuhuan, "human_click",
                        lambda win, x, y: clicks.append((x, y)))

    def _click_option(win, option, timeout=4, prefix=""):
        state["shop_open"] = True  # 点击选项后商店面板开始渲染
        return True, "已点击"

    monkeypatch.setattr(wuhuan, "_click_dialog_green_option", _click_option)
    finds = {wuhuan.FUZHUANGDIAN_XIANGLIAN_ICON: (100, 100),
             wuhuan.GOUMAI_ICON: (200, 200)}
    monkeypatch.setattr(wuhuan.game_map, "find_template",
                        lambda win, icon, threshold=None:
                        finds.get(icon) if state["shop_open"] else None)
    monkeypatch.setattr(wuhuan, "precise_click", lambda *a, **k: None)
    monkeypatch.setattr(wuhuan, "log", lambda msg, level="INFO": None)
    monkeypatch.setattr(wuhuan.time, "sleep", lambda s: None)
    return events, clicks


class _FakeWalk:
    """WalkGuard 桩：固定站定/寻路中状态。"""

    def __init__(self, walking):
        self._walking = walking
        self.calls = 0

    def walking(self, win, img=None):
        self.calls += 1
        return self._walking


def _wait_template_env(monkeypatch, walking=False, frames=("dialog", "button")):
    """搭 _wait_template 对话框守卫桩环境，返回 (dismissed, walk, win)。"""
    clock = {"t": 0.0}
    monkeypatch.setattr(wuhuan.time, "time", lambda: clock["t"])

    def _sleep(sec):
        clock["t"] += sec
    monkeypatch.setattr(wuhuan.time, "sleep", _sleep)
    seq = iter(frames)

    class _Win:
        def capture(self, force_activate=False):
            return next(seq, frames[-1])

    monkeypatch.setattr(
        wuhuan.game_map, "find_template_in",
        lambda img, icon, threshold=0.8, region=None:
        (300, 300) if img == "button" else None)
    monkeypatch.setattr(wuhuan, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wuhuan, "dialog_frame_score", lambda img: 0.99)
    dismissed = []

    def _clear(win, prefix=""):
        dismissed.append(prefix)
        return True, True
    monkeypatch.setattr(wuhuan, "clear_blocking_dialog", _clear)
    walk = _FakeWalk(walking)
    monkeypatch.setattr(wuhuan, "WalkGuard", lambda: walk)
    monkeypatch.setattr(wuhuan, "log", lambda msg, level="INFO": None)
    return dismissed, walk, _Win()


def test_wait_template_dismisses_blocking_dialog_only_when_still(monkeypatch):
    """2026-11-23 五环实机：云游大师处对话框遮挡领取按钮。

    等待按钮时同帧命中对话框模板且人物站定 → 点屏幕中间关闭后继续等，
    按钮出现即返回；寻路中（未站定）不得点屏（会取消自动寻路）。
    """
    dismissed, walk, win = _wait_template_env(monkeypatch, walking=False)
    ok = wuhuan._wait_template(win, wuhuan.TASK_LINGQU_CHANGAN_ICON, 10,
                               dismiss_dialog="五环")
    assert ok is True
    assert dismissed == ["五环"]
    assert walk.calls >= 1
    dismissed, walk, win = _wait_template_env(
        monkeypatch, walking=True, frames=("dialog",))
    ok = wuhuan._wait_template(win, wuhuan.TASK_LINGQU_CHANGAN_ICON, 3,
                               dismiss_dialog="五环")
    assert ok is False
    assert dismissed == []
    assert walk.calls >= 1


# ---- 五环可交装备与按次数准备（用户 2026-12-02：项链/夜魔斗篷/神行靴
#      任意一件可交；准备件数 = 还需完成次数，不足差额才购买） ----


# ---- 无选项剧情对话点屏推进（2026-11-10：NPC 剧情台词常驻屏幕命中
#      对话框模板门（实测 0.9886），对话区每 0.5s 全量 OCR 成为 CPU
#      大头，与修罗 NPC 收尾对话 2026-11-09 同款） ----

_STORY_ITEMS = _make([
    ("我被人骗了", 435, 395, 510, 416),
    ("有人骗走了我的20万两银子", 556, 395, 878, 415),
    ("哥哥以后你一定要小心这种人啊", 436, 412, 644, 433),
])
_BLANK_FRAME = np.zeros((831, 1378, 3), np.uint8)


def _story_env(monkeypatch, score=0.99, green=False):
    """搭 _dismiss_story_dialog 桩环境，返回点屏次数列表。

    共享实现 StoryDialogDismisser 在 dialog_common 中取模板分与点屏，
    桩打在 dialog_common 上；实例状态（streak/last_click/寻路判定）逐
    用例重置。寻路时间戳桩返回从未寻路；无帧可查（win=None）按未寻路
    放行，与旧行为一致。
    """
    from src.device import dialog_common
    clicks = []
    monkeypatch.setattr(dialog_common, "dialog_frame_score", lambda img: score)
    monkeypatch.setattr(wuhuan.task_tracker, "is_green_text",
                        lambda img, rect: green)
    monkeypatch.setattr(dialog_common, "_click_dialog_text",
                        lambda win, pt, prefix="":
                        clicks.append(("text", tuple(pt))))
    monkeypatch.setattr(dialog_common, "_click_screen_center",
                        lambda win, times=1, prefix="": clicks.append(("center", times)))
    monkeypatch.setattr(dialog_common, "log", lambda msg, level="INFO": None)
    monkeypatch.setattr(dialog_common.app_utils, "track_walk_idle_seconds",
                        lambda: 1e9)
    dismisser = wuhuan._story_dismisser
    dismisser.streak = 0
    dismisser.last_click_at = 0.0
    dismisser._reset_walk()
    wuhuan._give_expected_until = 0.0
    return clicks


def test_story_dialog_no_click_with_green_option(monkeypatch):
    """对话区有整行绿字选项（提交装备/巫医等）不是剧情对话，不点屏。

    2026-11-15 起选项判定区分「整行绿字」与「行内绿字高亮」：选项行
    为纯绿字（正文像素≈0），须用真实像素构造（见
    dialog_common.green_option_row_present）。
    """
    from src.device import task_tracker
    clicks = _story_env(monkeypatch, green=task_tracker.is_green_text)
    frame = _BLANK_FRAME.copy()
    l, t, r, b = _STORY_ITEMS[0][1]
    w = r - l
    for i in range(600):  # 纯绿字选项行（无白色正文）
        frame[t + i // w, l + i % w] = (60, 220, 60)
    for _ in range(3):
        assert wuhuan._dismiss_story_dialog(
            None, _STORY_ITEMS, frame) is False
    assert clicks == []


def test_partial_congrats_dialog_counted_not_dismissed(monkeypatch):
    """2026-12-18 实机：完成恭喜对话框 OCR 只读出首句「恭喜你完成了」时
    必须按完成计入并点屏关闭，不得落到剧情兜底点屏（旧实现被当无选项
    剧情推进，导致补查漏检并误报「未出现完成恭喜对话框」）。"""
    items = [("恭喜你完成了", [430, 380, 640, 410], 0.95)]
    monkeypatch.setattr(wuhuan, "_congrats_seen_this_follow", False)
    clicks = []
    monkeypatch.setattr(wuhuan, "_click_screen_center",
                        lambda win, times=1, prefix="": clicks.append(times))
    monkeypatch.setattr(wuhuan, "_dismiss_story_dialog",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("完成恭喜对话框不得走剧情点屏")))
    assert wuhuan._handle_submit_dialog(object(), items, None) is True
    assert wuhuan._congrats_seen_this_follow is True
    assert clicks == [1]
    # 补查窗口同样识别部分文案（返回单次完成，交给补查计入流程）
    class _Clock:
        t = 0.0

        def time(self):
            return self.t

        def sleep(self, sec):
            self.t += sec

    clock = _Clock()
    monkeypatch.setattr(wuhuan.time, "time", clock.time)
    monkeypatch.setattr(wuhuan.time, "sleep", clock.sleep)
    monkeypatch.setattr(wuhuan, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wuhuan.game_map, "ocr_region",
                        lambda img, region: (items, None))

    class _Win:
        def capture(self, force_activate=False):
            return object()

    assert wuhuan._wait_completion_dialog(_Win(), timeout=5.0) == "single"


def test_combat_fail_wuyi_navigates_and_clicks_npc(monkeypatch):
    """连续战败处理：坐标寻路到洛阳城 (325,104)、点击巫医 NPC、
    等战斗线程点「全部医治和修复」（用户 2026-12-15 规则；共享
    workflows/wuyi_flow.py，2026-12-17 抽取）。"""
    from src.device import battle as battle_mod
    from src.device import map_nav
    from src.workflows import wuyi_flow

    class _Clock:
        t = 1000.0

        def time(self):
            return self.t

        def sleep(self, s):
            self.t += s

    clock = _Clock()
    monkeypatch.setattr(wuyi_flow, "time", clock)
    monkeypatch.setattr(wuyi_flow, "log", lambda *a, **k: None)
    monkeypatch.setattr(wuyi_flow, "is_in_battle", lambda w: False)
    monkeypatch.setattr(wuyi_flow, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wuyi_flow.game_map, "read_map_position",
                        lambda w, img=None: ("长安", 1, 1))
    monkeypatch.setattr(wuyi_flow, "wait_arrive",
                        lambda w, prefix="[巫医]": True)
    monkeypatch.setattr(wuyi_flow.game_map, "close_maps",
                        lambda w, quiet=False: None)
    monkeypatch.setattr(wuyi_flow, "find_npc",
                        lambda w: ((600, 300), "名牌模板 测试"))
    nav = []
    monkeypatch.setattr(
        map_nav, "start_navigation",
        lambda w, name, x, y, log_fn=None, trusted=False:
        nav.append((name, x, y, trusted)) or (True, "ok", (1, 1)))
    clicks = []

    def _click(w, x, y, **k):
        clicks.append((x, y))
        battle_mod.last_wuyi_option_at = clock.t

    monkeypatch.setattr(wuyi_flow, "human_click", _click)
    monkeypatch.setattr(wuyi_flow, "move_away", lambda w: None)
    monkeypatch.setattr(battle_mod, "last_wuyi_option_at", 0.0)
    monkeypatch.setattr(battle_mod, "wuyi_expected_at", 0.0)
    ok, info = wuhuan._wuyi_heal(object())
    assert ok is True, info
    assert nav == [("洛阳城", 325, 104, True)]
    assert clicks == [(600, 300)]
    assert battle_mod.wuyi_expected_at == clock.t - 1.0  # 点击 NPC 后通知战斗线程


# ---- 领取冷却（昨天与今天的领取时间间隔提示，2026-11-23 用户需求） ----
# 实测提示对话框：「你距离下次领取5环任务还差5分钟，等等再来吧！」
# （用户截图 2026-11-23，出现在点「我可以帮助这些人」之后；点活力值
# 「不差那点小钱…」后同样可能弹出）。
_COOLDOWN_ITEMS = _make([
    ("你距离下次领取5环任务还差5分钟，等等再来吧！", 435, 390, 930, 430),
])


class _FakeClaimWin:
    """领取流程最小窗口桩（capture 返回非空帧即可）。"""

    def capture(self, force_activate=False):
        return object()


def test_run_loop_daily_limit_reconciles_missed_completion(monkeypatch):
    """每日上限证明今日已完成两次：本地计数落后时回补进度与统计页。

    2026-12-07 实机（可乐可口）：第二环以给与收尾，完成恭喜对话框与
    剧情点屏同帧竞态被关，8s 补查未命中 → 计数停在 1；下一轮领取立即
    命中每日上限「今天你已经完成过此任务两次」。按游戏口径补回漏计，
    任务进度（task_progress）与统计页（record_rounds）与实际一致。
    """
    added, rounds = [], []
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 2})
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 1)
    monkeypatch.setattr(wuhuan.task_tracker, "has_task",
                        lambda win, title: False)
    monkeypatch.setattr(wuhuan, "cooldown_remaining", lambda win: 0.0)
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wuhuan, "_prepare",
                        lambda win, need: (True, "准备完成"))
    monkeypatch.setattr(wuhuan, "_daily_complete_open", lambda win: False)
    monkeypatch.setattr(wuhuan, "_claim_task",
                        lambda win, wait_cooldown=False:
                        (False, wuhuan.DAILY_LIMIT_INFO))
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_add",
                        lambda win, mode, done: added.append((mode, done)))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_rounds",
                        lambda count=1: rounds.append(count))
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    info = wuhuan.run_loop(object())
    assert "已完成 2 次" in info
    assert added == [("五环", 2)]
    assert rounds == [1]          # 漏计 1 次补进统计页
    # 计数已对齐（done=2）时不补统计；进度只幂等重写同值
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 2)
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 0})
    added.clear()
    rounds.clear()
    info = wuhuan.run_loop(object())
    assert "已完成 2 次" in info
    assert added == [("五环", 2)] and rounds == []


def _pending_gone_env(monkeypatch, has_task_seq, follow_seq, dialog_seq):
    """待确认完成的环境桩：has_task/follow/补查按序返回，收集计数。"""
    added, rounds, stat_rounds, logs = [], [], [], []
    has_iter = iter(has_task_seq)
    follow_iter = iter(follow_seq)
    dialog_iter = iter(dialog_seq)
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 2})
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 0)
    monkeypatch.setattr(wuhuan.task_tracker, "has_task",
                        lambda win, title: next(has_iter))
    monkeypatch.setattr(wuhuan, "cooldown_remaining", lambda win: 0.0)
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wuhuan, "_prepare",
                        lambda win, need: (True, "准备完成"))
    monkeypatch.setattr(wuhuan, "_daily_complete_open", lambda win: False)
    monkeypatch.setattr(wuhuan, "_claim_task",
                        lambda win, wait_cooldown=False:
                        (True, "五环任务已领取"))
    monkeypatch.setattr(wuhuan, "_follow_wuhuan",
                        lambda win: next(follow_iter))
    monkeypatch.setattr(wuhuan, "_wait_completion_dialog",
                        lambda win: next(dialog_iter))
    monkeypatch.setattr(wuhuan, "_click_screen_center",
                        lambda *a, **k: None)
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_add",
                        lambda win, mode, done: added.append((mode, done)))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_rounds",
                        lambda count=1: rounds.append(count))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_round",
                        lambda: stat_rounds.append(1))
    monkeypatch.setattr(wuhuan.debug_overlay, "set_progress", lambda t: None)
    monkeypatch.setattr(wuhuan.time, "sleep", lambda s: None)
    monkeypatch.setattr(wuhuan, "log",
                        lambda msg, *a, **k: logs.append(msg))
    return added, rounds, stat_rounds, logs


def test_run_loop_pending_gone_counted_when_returning_to_claim(monkeypatch):
    """任务消失但未见完成对话框：返回领取时复查仍无任务 → 补计完成。

    2026-12-09 实机（可乐可口）：第一次完成 07:53 任务消失后 8s 补查
    未命中对话框，旧逻辑直接丢弃（0 次），第二次完成走每日完成只到 1。
    用户规则：任务消失且回去领取时即可判定一次完成——返回领取复查
    （已过补查窗口+轮次间隔）仍无任务即补计，不依赖完成对话框。
    """
    gone = (True, "任务已从任务追踪中消失（本轮跟踪 9 次点击）")
    # has_task：准备阶段的 tracked 预检 + 两轮开头各一次
    added, rounds, stat_rounds, _logs = _pending_gone_env(
        monkeypatch, has_task_seq=[False, False, False],
        follow_seq=[gone, gone], dialog_seq=[None, "daily"])
    info = wuhuan.run_loop(object())
    assert "已完成 2 次" in info
    assert added == [("五环", 1), ("五环", 2)]
    assert rounds == []             # 每日完成已对齐，无需回补统计
    assert stat_rounds == [1, 1]    # 补计轮 + 本轮各记一次统计


