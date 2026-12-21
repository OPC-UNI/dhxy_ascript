"""kezhan.py：奇遇对话框第三幕（单选项「我知道了」）识别与点击，
三才锁阴阵任务（循法固阵：引灯→镇煞→定魂 按序点击）的进度计数与链接定位。

奇遇 2026-10-31 实测：开箱奇遇第三幕「掌柜却倏然现身…封口费」无匹配键，
弹窗遗留遮挡掌柜模板致任务终止。OCR 行取自当天用户截图实测数据。
三才 2026-11-02 用户截图实测：初始文案「根据钟馗所示，依据点灯、镇鬼、
固魂之序加固镇煞阵法、引灯阵法、定魂阵法三处三才锁阴阵阵法。」，三个
追踪点嵌描述行内（镇煞阵法 y271-284/x145-203、引灯阵法 y288-301/x26-82、
定魂阵法 y288-301/x99-158，下划线各自 y287/y304），文案阅读序≠点击序。
"""
import time

from src.tasks import kezhan
from src.device import task_tracker
from src.minigames import duchong, pochufengyin, yinlv


# 截图实测 OCR 行（txt, rect, score）；对话框区域行（x≥400）
QIYU_3RD_ITEMS = [
    ("客栈奇遇", (619, 287, 768, 351), 1.0),
    ("概率获得奖励加成！", (629, 352, 786, 377), 1.0),
    ("箱中宝物莹莹发光，你伸手欲取，掌柜却倏然现身，一把收走，回头",
     (462, 388, 927, 417), 1.0),
    ("塞给你些银子当作封口费。", (464, 410, 646, 434), 1.0),
    ("（恭喜少侠获得额外收益）", (469, 432, 675, 470), 0.94),
    ("我知道了", (653, 505, 723, 531), 1.0),
]


# 2026-11-09 用户截图实测 OCR 行（区域 400,270,980,600）：
# 横幅 (619,287,770,350)、副标题 (630,353,782,375) 缩进但非选项、
# 叙述行左对齐 x≈466-472（末行底缘 464）、选项「我知道了……」(653,507)
QIYU_REAL_ITEMS = [
    ("客栈奇遇", (619, 287, 770, 350), 1.00),
    ("概率获得奖励加成！", (630, 353, 782, 375), 1.00),
    ("你推开银票，厉声质问。围观人群被你正气所慑，纷纷支持。大使为",
     (467, 392, 921, 411), 0.99),
    ("息事宁人，被迫退钱并给了你一笔额外补偿。", (466, 411, 764, 432), 1.00),
    ("(恭喜少侠获得额外收益)", (472, 437, 672, 464), 0.95),
    ("我知道了……", (653, 507, 748, 529), 0.93),
]


# ---- 三才锁阴阵任务（循法固阵）----
# 初始布局 OCR 行与下划线位置取自用户 2026-11-02 截图实测
SANCAI_INITIAL_ITEMS = [
    ("任务追踪", (83, 205, 167, 225), 1.0),
    ("循法固阵[客栈任务]", (16, 229, 159, 252), 1.0),
    ("根据钟馗所示，依据点灯、镇", (22, 250, 224, 272), 1.0),
    ("鬼、固魂之序加固镇煞阵法、", (21, 265, 216, 290), 1.0),
    ("引灯阵法、定魂阵法三处三才", (21, 284, 221, 306), 1.0),
    ("锁阴阵阵法。", (22, 302, 109, 322), 1.0),
]


def _frame(underlines=(), glyphs=()):
    """白色 RGB 帧（1378x831）。underlines: (y, x0, x1) 亮绿实线段；
    glyphs: (y0, y1, x0, x1) 亮绿字形块。"""
    import numpy as np
    f = np.full((831, 1378, 3), 255, np.uint8)
    for y, x0, x1 in underlines:
        f[y, x0:x1 + 1] = (0, 208, 17)
    for y0, y1, x0, x1 in glyphs:
        f[y0:y1, x0:x1] = (0, 208, 17)
    return f


# 初始布局下划线（实测：镇煞 y287 x144-203；引灯 y304 x24-83；定魂 y304 x99-158）
SANCAI_UNDERLINES = ((287, 144, 203), (304, 24, 83), (304, 99, 158))


# ---- 智戏成空任务（凤巢：风吟印→炎阳印→水镜印 依次开启三处封印）----
# 初始布局取自用户 2026-11-12 截图实测（截图 1.5x 放大，此处为 1378x831
# 窗口坐标）：关键词行「水镜印、风吟印、炎阳印三处」(23,285)-(219,305)，
# 三个链接下划线 y=304 x24-68 / 84-128 / 144-188——阅读序（水镜→风吟→
# 炎阳）≠ 点击序（风吟→炎阳→水镜，任务原文「按风火水三相轮回之序开启」）。
ZHIXI_INITIAL_ITEMS = [
    ("任务追踪", (84, 205, 167, 225), 1.0),
    ("智戏成空[客栈任务]", (21, 232, 161, 251), 1.0),
    ("根据客栈掌柜所示，前往凤巢", (23, 251, 219, 271), 1.0),
    ("按风火水三相轮回之序开启", (23, 269, 220, 288), 1.0),
    ("水镜印、风吟印、炎阳印三处", (23, 285, 219, 305), 0.99),
    ("封印。", (21, 302, 67, 323), 1.0),
]
ZHIXI_UNDERLINES = ((304, 24, 68), (304, 84, 128), (304, 144, 188))
# 阶段 1/2 的文案排版未实机标定，按「剩余链接重新成行」建模：定位按
# 关键词 + 最近下划线实线段，与具体折行布局无关（同一函数亦服务三才）
ZHIXI_STAGE1_ITEMS = [
    ("智戏成空[客栈任务]", (21, 232, 161, 251), 1.0),
    ("第一处封印已开启，再去开启", (23, 251, 219, 271), 1.0),
    ("炎阳印、水镜印两处封印。", (23, 269, 219, 289), 1.0),
]
ZHIXI_STAGE2_ITEMS = [
    ("智戏成空[客栈任务]", (21, 232, 161, 251), 1.0),
    ("第二处封印已开启，再去开启", (23, 251, 219, 271), 1.0),
    ("水镜印一处封印。", (23, 269, 219, 289), 1.0),
]
ZHIXI_DONE_ITEMS = [
    ("智戏成空[客栈任务]", (21, 232, 161, 251), 1.0),
    ("封印已经全部开启", (23, 251, 219, 271), 1.0),
    ("回去告知掌柜", (23, 269, 160, 289), 1.0),
]


def test_zhixi_picker_handles_relayout_and_reorder():
    """追踪文案变化导致链接换行、剩余链接阅读序调换：按关键词逐帧定位。

    用户 2026-11-12 提醒：每点一处追踪文案即改写，三个链接位置随之变化。
    定位不缓存坐标（每帧按关键词在行内位置比例 + 最近下划线实线段重定位），
    换行/换位/阅读序变化均不影响。
    """
    items = [("智戏成空[客栈任务]", (21, 232, 161, 251), 1.0),
             ("第一处封印已开启，再去开启", (23, 251, 219, 271), 1.0),
             # 剩余链接换行且阅读序调换（炎阳印在后）
             ("水镜印、炎阳印两处封印。", (23, 269, 219, 289), 1.0)]
    f = _frame(underlines=((288, 24, 68), (288, 84, 128)))
    assert kezhan._zhixi_picker(items, f) == (106, 286)  # 第二段下划线=炎阳印


# ---- 破除封印结束后的任务推进校验（2026-12-07 误报成功教训）----

def _pochu_advance_env(monkeypatch, keys):
    """推进校验桩：假时钟 + 固定帧/区域/OCR + 进度键序列。"""
    import numpy as np

    clock = {"t": 1000.0}
    monkeypatch.setattr(kezhan.time, "time", lambda: clock["t"])
    monkeypatch.setattr(kezhan.time, "sleep",
                        lambda s: clock.__setitem__("t", clock["t"] + s))
    monkeypatch.setattr(kezhan.task_tracker, "track_content_region",
                        lambda img_np: (0, 200, 300, 500))
    monkeypatch.setattr(kezhan.game_map, "ocr_region",
                        lambda img, region: (["行"], None))
    seq = iter(keys)
    monkeypatch.setattr(kezhan, "_order_progress_key",
                        lambda items, img_np: next(seq))

    class _Win:
        def capture(self, force_activate=False):
            return np.zeros((831, 1378, 3), dtype=np.uint8)

    return _Win()


def test_pochu_false_success_schedules_retry(monkeypatch):
    """小游戏报成功但任务未推进：按失败安排重走，不等 300s 跟踪超时。

    实机链路：结束判定误报「命中区间」→ 校验发现进度键未变 → 走
    _schedule_pochu_retry，由失败重试看门狗关面板/等对话后重点追踪。
    """
    import numpy as np

    scheduled = []
    monkeypatch.setattr(kezhan, "_maybe_retry_pochu_fail", lambda win: False)
    monkeypatch.setattr(kezhan, "_maybe_retry_diaoyu_fail", lambda win: False)
    monkeypatch.setattr(kezhan.task_tracker, "group_tasks",
                        lambda items, xmax: [])
    monkeypatch.setattr(kezhan.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(kezhan.task_tracker, "find_task",
                        lambda tasks, title: None)
    monkeypatch.setattr(kezhan, "_kj_frame",
                        lambda win, items:
                        np.zeros((831, 1378, 3), dtype=np.uint8))
    monkeypatch.setattr(kezhan, "is_in_battle_frame", lambda bgr: False)
    monkeypatch.setattr(kezhan._duchong_minigame, "can_enter", lambda: False)
    monkeypatch.setattr(kezhan, "_order_progress_key",
                        lambda items, img_np: "根据逍遥散仙所示前去破除封")
    monkeypatch.setattr(kezhan.game_map, "best_match_np",
                        lambda *a, **k: (1.0, (709, 488)))
    monkeypatch.setattr(kezhan, "_play_pochufengyin",
                        lambda win: (True, "破除封印结束（P=5.03 命中区间）"))
    monkeypatch.setattr(kezhan, "_wait_pochu_task_advance",
                        lambda win, prev_key: False)
    monkeypatch.setattr(kezhan, "_schedule_pochu_retry",
                        lambda: scheduled.append(1))
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    kezhan._reset_pochu_fail_state()
    kezhan._yinlv_armed_at = 0.0
    kezhan._pochu_armed_at = time.time()
    kezhan._pochu_last_check = 0.0
    try:
        assert kezhan._handle_follow_extras(
            object(), [], np.zeros((831, 1378, 3), dtype=np.uint8)) is True
        assert scheduled == [1]
        assert kezhan._pochu_armed_at == 0.0
    finally:
        kezhan._pochu_armed_at = 0.0
        kezhan._pochu_last_check = 0.0
        kezhan._reset_pochu_fail_state()
    # 关失败面板前复核结果态：面板在场但非失败结果态（正常游戏中）
    # 绝不点 X（防误关）
    clicks = []

    class _Win:
        def capture(self, force_activate=False):
            return np.zeros((831, 1378, 3), dtype=np.uint8)

    monkeypatch.setattr(kezhan, "_pochu_panel_present", lambda bgr: True)
    monkeypatch.setattr(kezhan, "_pochu_fail_panel_present", lambda bgr: False)
    monkeypatch.setattr(kezhan, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    closed, info = kezhan._close_pochu_fail_panel(_Win())
    assert closed is False and "非失败结果态" in info
    assert clicks == []


# ---- 任务消失判定：面板缺席处理已统一到 workflows.follow._confirm_task_gone
#      （2026-11-12 用户规则：缺席+站定=完成、缺席+寻路中=任务仍在），
#      客栈不再传 per-task 参数 ----

# ---- 阿旺走近点按屏幕左右侧取侧（2026-11-11 用户规则） ----
class _AwangWin:
    """窗口宽 1376：中心 688，中间区 508~868（±180）。"""

    class rect:
        width = 1376
        height = 828

    def capture(self, **k):
        return None  # 默认无帧：_check_awang 的晚到对话框兜底跳过


class _AwangVerifyWin:
    """按序返回预置帧的窗口（帧耗尽后返回 None）。"""

    class rect:
        width = 1376
        height = 828

    def __init__(self, frames):
        self._frames = list(frames)

    def capture(self, **k):
        return self._frames.pop(0) if self._frames else None


def test_awang_click_result_and_self_click_point(monkeypatch):
    """位置变化=人物起步（moved）——只是走过去，不算点到（2026-11-30
    比武场实测：走到位不自动弹对话，须重新定位重点）；走近后遮挡兜底点
    优先按角色名标签动态锚点换算（2026-12-21 比武场：锚点 (689,649) →
    (779,595) 落在阿旺立绘内；旧固定锚点 y=380 的 (779,340) 落在屋顶），
    锚点读不到才退回固定锚点。"""
    monkeypatch.setattr(kezhan.time, "sleep", lambda s: None)
    monkeypatch.setattr(kezhan, "dialog_frame_score", lambda img: 0.1)
    reads = iter([("洛阳城", 1, 1), ("洛阳城", 1, 9)])
    monkeypatch.setattr(kezhan.game_map, "read_map_position",
                        lambda w, img=None: next(reads))
    assert kezhan._awang_click_result(
        _AwangVerifyWin([object(), object()])) == "moved"
    win = _AwangFrameWin()
    # 走近阿旺左侧（人物锚点右侧 90px 是阿旺）/ 右侧
    assert kezhan._awang_self_click_point(
        win, False, anchor=(689, 649)) == (779, 595)
    assert kezhan._awang_self_click_point(
        win, True, anchor=(689, 649)) == (599, 595)
    assert kezhan._awang_self_click_point(win, False) == (779, 340)


# ---- 阿旺名字世界区 OCR（2026-11-19 参考星魂归位场景标签条带扫法） ----
class _AwangFrameWin:
    class rect:
        width = 1378
        height = 831

    def capture(self, **k):
        import numpy as np
        return np.zeros((831, 1378, 3), np.uint8)


class _AwangPilWin:
    class rect:
        width = 1378
        height = 831

    def capture(self, **k):
        from PIL import Image
        return Image.new("RGB", (1378, 831), (0, 0, 0))


def test_check_awang_relocates_then_uses_player_anchor_fallback(monkeypatch):
    """走近后阿旺名字瞬时遮挡的恢复链（2026-12-21 比武场实测）：先重定位
    重试（重试命中即点交互点 (778,586)）；重试仍失败才按角色名标签锚点
    兜底 (779,595)，不再用固定锚点 (779,340)。阿旺名字 OCR 前仍先按
    Alt+4 隐藏玩家昵称（用户 2026-12-20）。"""
    monkeypatch.setattr(kezhan.time, "sleep", lambda s: None)
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    monkeypatch.setattr(kezhan, "dialog_frame_score", lambda img: 0.1)
    monkeypatch.setattr(kezhan, "_wait_awang_arrival", lambda win: None)
    monkeypatch.setattr(kezhan, "_find_awang", lambda win: None)
    monkeypatch.setattr(kezhan, "_track_panel_region",
                        lambda img: (0, 200, 260, 600))
    clicks = []
    monkeypatch.setattr(
        kezhan, "human_click",
        lambda win, x, y, button="primary": clicks.append((button, x, y)))
    anchor_calls = []
    monkeypatch.setattr(
        kezhan.map_nav, "player_screen_anchor",
        lambda win, img=None, box=None: anchor_calls.append(1) or (689, 649))

    events = []
    kezhan.app_utils.reset_alt4_clear()
    monkeypatch.setattr(
        kezhan.app_utils, "press_alt4_clear",
        lambda win, prefix="": events.append(("alt4", prefix))
        or "已按 Alt+4 完全清屏")
    ocr_results = [
        [("阿旺", (950, 618, 976, 635), 0.95)],   # 初始定位 @(963,626)
        [],                                        # 走近后第 1 次：未命中
        [],                                        # 重试 1：未命中
        [],                                        # 重试 2：未命中 → 兜底
    ]

    def _ocr(img, bands):
        events.append(("ocr", bands))
        return ocr_results.pop(0), None

    monkeypatch.setattr(kezhan.game_map, "ocr_regions", _ocr)
    win = _AwangPilWin()

    ok, info = kezhan._check_awang(win)
    assert ok and info == "已点击阿旺"
    assert clicks == [("secondary", 873, 626), ("primary", 779, 595)]
    assert anchor_calls == [1]
    assert events[0] == ("alt4", "[客栈]")
    assert events[1][0] == "ocr"
    assert len([e for e in events if e[0] == "ocr"]) == 4

    # 重定位重试命中：直接点交互点，不走锚点兜底
    clicks.clear()
    events.clear()
    ocr_results[:] = [
        [("阿旺", (950, 618, 976, 635), 0.95)],
        [],                                        # 第 1 次：未命中
        [("阿旺", (762, 618, 795, 635), 0.90)],   # 重试 1：读到 @(778,626)
    ]
    ok, info = kezhan._check_awang(win)
    assert ok
    assert clicks == [("secondary", 873, 626), ("primary", 778, 586)]
    assert anchor_calls == [1]  # 未再调用兜底锚点


# ---- 音律小游戏：动态追亮点（2026-11-13 用户规则 + 实机验证） ----
class _YinlvWin:
    """最小窗口桩：capture 返回固定形状 np 帧（_play_yinlv 只做转换）。"""

    def __init__(self):
        import numpy as np
        self.frame = np.zeros((20, 20, 3), np.uint8)

    def capture(self, force_activate=False):
        return self.frame


def _patch_yinlv(monkeypatch, clicks, glows, window_hits,
                 locate_timeout=5.0):
    """给 _play_yinlv 装桩：开始按钮+编钟必中；窗口横幅前 window_hits
    次检查命中、之后消失（连续 YINLV_END_MISSES 次未命中才停）；
    glows 为逐轮询的高亮钟下标（耗尽后恒无高亮）。sleep/轮询/防抖
    置零免真等待。"""
    bells = {icon: (100 + i, 200)
             for i, icon in enumerate(yinlv.YINLV_BELLS)}
    monkeypatch.setattr(yinlv, "YINLV_LOCATE_TIMEOUT", locate_timeout)
    monkeypatch.setattr(yinlv, "YINLV_GLOW_POLL", 0.0)
    monkeypatch.setattr(yinlv, "YINLV_GLOW_COOLDOWN", 0.0)
    monkeypatch.setattr(yinlv.time, "sleep", lambda s: None)
    monkeypatch.setattr(yinlv, "is_in_battle_frame", lambda bgr: False)
    monkeypatch.setattr(yinlv, "_yinlv_locate_bells", lambda bgr: bells)
    monkeypatch.setattr(yinlv, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    monkeypatch.setattr(yinlv, "log", lambda *a, **k: None)
    state = {"checks": 0, "glow": list(glows)}

    def fake_glow(bgr, rois):
        return state["glow"].pop(0) if state["glow"] else None

    monkeypatch.setattr(yinlv, "_yinlv_glow_index", fake_glow)

    def fake_match(bgr, icon, threshold=0.8, region=None, fallback=True):
        if icon == yinlv.YINLV_START_ICON:
            return (668, 552)
        if icon == kezhan.YINLV_WINDOW_ICON:
            state["checks"] += 1
            return (677, 262) if state["checks"] <= window_hits else None
        return None

    monkeypatch.setattr(yinlv.game_map, "match_frame_np", fake_match)
    return state


def _patch_extras_for_yinlv(monkeypatch, play_result, tracks):
    """给 _handle_follow_extras 装桩：armed 命中 → _play_yinlv 返回
    play_result；记录重新寻路的 track_task 调用。"""
    monkeypatch.setattr(kezhan.task_tracker, "find_task",
                        lambda tasks, title: None)
    monkeypatch.setattr(kezhan.task_tracker, "group_tasks",
                        lambda items, xmax=None: [])
    monkeypatch.setattr(kezhan.task_tracker, "panel_row_xmax",
                        lambda img: None)
    monkeypatch.setattr(kezhan, "_kj_frame", lambda win, items: object())
    monkeypatch.setattr(kezhan, "_bug_button_pt", lambda bgr: None)
    monkeypatch.setattr(kezhan, "is_in_battle_frame", lambda bgr: False)
    monkeypatch.setattr(kezhan.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (1.0, (677, 262)))
    monkeypatch.setattr(kezhan, "_play_yinlv",
                        lambda win, banner_pt=None: play_result)
    monkeypatch.setattr(kezhan.task_tracker, "track_task",
                        lambda win, title, **k: tracks.append(k) or (True, "ok"))
    monkeypatch.setattr(kezhan.time, "sleep", lambda s: None)
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    monkeypatch.setattr(kezhan, "_yinlv_armed_at", time.time())
    monkeypatch.setattr(kezhan, "_yinlv_last_check", 0.0)


# ---- 拍毒虫小游戏（药圃除害，2026-11-12 实机录制标定） ----


def _patch_duchong_play(monkeypatch, states, swat_results, clicks,
                        button_pt=(680, 553)):
    """给 _play_duchong 装桩：固定面板按钮、可编排任务签名与单局结果。"""
    import numpy as np
    monkeypatch.setattr(duchong, "_duchong_finished", None)
    monkeypatch.setattr(duchong, "_duchong_next_try", 0.0)
    monkeypatch.setattr(duchong.time, "sleep", lambda s: None)
    monkeypatch.setattr(duchong, "log", lambda *a, **k: None)
    monkeypatch.setattr(duchong, "_bug_capture",
                        lambda win: np.zeros((10, 10, 3), np.uint8))
    monkeypatch.setattr(duchong, "_bug_button_pt", lambda img: button_pt)
    monkeypatch.setattr(duchong, "_bug_dialog_present", lambda img: False)
    monkeypatch.setattr(
        duchong, "_swat_round",
        lambda win, deadline, ignore_panel_until=0.0: swat_results.pop(0))
    monkeypatch.setattr(duchong, "human_click",
                        lambda win, x, y, **k: clicks.append((x, y)))
    state_iter = iter(states)
    monkeypatch.setattr(duchong, "_bug_task_state",
                        lambda win, task_title=None: next(state_iter, states[-1]))


# ---- 除异觉宝小游戏（玄石探秘分支，2026-11-16 实机复现：点入口选项
# 「注入玄蕴试试看」后面板干等，从未点「开始」）----
def _patch_extras_for_chuyijuebao(monkeypatch, score, play_result, calls):
    import numpy as np
    monkeypatch.setattr(kezhan, "_kj_frame",
                        lambda win, items: np.zeros((831, 1378, 3), np.uint8))
    monkeypatch.setattr(kezhan, "is_in_battle_frame", lambda bgr: False)
    monkeypatch.setattr(kezhan, "_bug_button_pt", lambda bgr: None)
    monkeypatch.setattr(kezhan, "_yinlv_armed_at", 0.0)
    monkeypatch.setattr(kezhan, "_pochu_armed_at", 0.0)
    monkeypatch.setattr(kezhan, "_chuyijuebao_last_check", 0.0)
    monkeypatch.setattr(kezhan.task_tracker, "find_task",
                        lambda tasks, title: None)
    monkeypatch.setattr(kezhan.task_tracker, "group_tasks",
                        lambda items, xmax=None: [])
    monkeypatch.setattr(kezhan.task_tracker, "panel_row_xmax",
                        lambda img: None)
    monkeypatch.setattr(kezhan.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (score, (712, 720)))
    monkeypatch.setattr(kezhan, "_play_chuyijuebao",
                        lambda win: calls.append(1) or play_result)
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)


# ---- 掌柜被人物遮挡的走开拉开（2026-11-28 用户反馈）----
def _walk_win():
    class _WalkWin:
        def capture(self, force_activate=False):
            return object()
    return _WalkWin()


def _walk_clock(monkeypatch):
    clock = iter(range(100))
    monkeypatch.setattr(kezhan.time, "time", lambda: float(next(clock)))
    monkeypatch.setattr(kezhan.time, "sleep", lambda s: None)


def test_at_inn_never_presses_alt_c(monkeypatch):
    """洛阳客栈是室内场景不能飞行（2026-11-28 用户规则）：_at_inn 只用
    普通位置读取，不得触发 Alt+C 恢复。"""
    monkeypatch.setattr(kezhan.game_map, "read_map_position",
                        lambda w, img=None: (kezhan.KEZHAN_MAP, 24, 7))
    recovered = []
    monkeypatch.setattr(kezhan.game_map, "read_position_with_recovery",
                        lambda w: recovered.append(w))
    assert kezhan._at_inn(object()) is True
    assert recovered == []


# ---- 活力值不足继续领取（2026-12-04 用户截图实测对话框）----
# 「您的活力值在领取本次客栈任务后将不足1800，获得的金钱和师门贡献
# 奖励减半，还要继续领取吗？」选项「不差那点小钱，快给我任务吧。」/
# 「钱少了？那可不行，我一会再来。」。客栈设置开关默认关闭。
_VITALITY_ITEMS = [
    ("您的活力值在领取本次客栈任务后将不足1800，获得的金钱和师门",
     [435, 385, 930, 415], 0.98),
    ("贡献奖励减半，还要继续领取吗？", [435, 412, 780, 438], 0.97),
    ("不差那点小钱，快给我任务吧。", [440, 448, 700, 472], 0.99),
    ("钱少了？那可不行，我一会再来。", [440, 476, 720, 500], 0.99),
]


def test_run_loop_stops_on_vitality_limit(monkeypatch):
    """活力不足结束任务循环：不空转重试（只跑一轮）。"""
    calls = []
    monkeypatch.setattr(kezhan, "load_task_counts",
                        lambda: {kezhan.TASK_MODE: 20})
    monkeypatch.setattr(kezhan.app_utils, "task_progress_done",
                        lambda w, m: 0)
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    monkeypatch.setattr(
        kezhan, "run_cycle",
        lambda w: calls.append(1) or
        ("vitality_limit", kezhan.VITALITY_LIMIT_INFO))
    assert kezhan.run_loop(object()) == "活力值不足（已完成 0 次）"
    assert len(calls) == 1


# ---- 领取对话链（2026-12-15：移除写死瑶池的快速链 + 确认帧复用） ----


