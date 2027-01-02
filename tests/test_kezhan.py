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
    Alt+4 隐藏玩家昵称（用户 2026-12-20）。
    位置变化=人物起步（moved）不算点到（2026-11-30 比武场实测：走到位
    不自动弹对话，须重新定位重点）；走近后遮挡兜底点优先按角色名标签
    动态锚点换算（2026-12-21 比武场：锚点 (689,649) → (779,595) 落在
    阿旺立绘内；旧固定锚点 y=380 的 (779,340) 落在屋顶），读不到才退回
    固定锚点。"""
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

    # ---- 位置变化=人物起步（moved）与走近遮挡自点锚点（2026-12-21） ----
    reads = iter([("洛阳城", 1, 1), ("洛阳城", 1, 9)])
    monkeypatch.setattr(kezhan.game_map, "read_map_position",
                        lambda w, img=None: next(reads))
    assert kezhan._awang_click_result(
        _AwangVerifyWin([object(), object()])) == "moved"
    awin = _AwangFrameWin()
    # 走近阿旺左侧（人物锚点右侧 90px 是阿旺）/ 右侧
    assert kezhan._awang_self_click_point(
        awin, False, anchor=(689, 649)) == (779, 595)
    assert kezhan._awang_self_click_point(
        awin, True, anchor=(689, 649)) == (599, 595)
    assert kezhan._awang_self_click_point(awin, False) == (779, 340)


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


def test_inn_entry_modes_order_and_priority(monkeypatch):
    """进入客栈三种方式（用户 2026-12-24 规则）：
    - 方式2：勾「任务」→ 点掌柜 → 点击后立即取消「任务」勾选；
    - 方式1：走到洛阳城 (381,18) → 降落 → 点屏幕入口 (750,410)；
    - 方式3 优先：飞行旗模板命中先点旗；没有旗走方式2；失败降级方式1。"""
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    monkeypatch.setattr(kezhan, "close_scene_panels", lambda *a, **k: None)
    monkeypatch.setattr(kezhan.app_utils, "reset_alt4_clear", lambda *a: None)
    monkeypatch.setattr(kezhan.time, "sleep", lambda s: None)

    # ---- 方式2：勾选 → 点击掌柜 → 立即取消勾选（顺序契约） ----
    events = []
    monkeypatch.setattr(kezhan, "human_click",
                        lambda w, x, y: events.append(("click", x, y)))
    monkeypatch.setattr(
        kezhan.map_nav, "set_minimap_task_filter",
        lambda w, checked, log_fn=None:
        events.append(("filter", bool(checked))) or (True, "ok"))
    monkeypatch.setattr(kezhan, "_claim_dialog_present",
                        lambda w, img=None: (True, [], None))
    monkeypatch.setattr(kezhan, "_wait_inn_after_entry",
                        lambda w, timeout, handle_fast_travel=False:
                        events.append(("wait", timeout)) or (True, "到达"))
    ok, _info = kezhan._enter_inn_by_zhanggui_label(object())
    assert ok
    assert [e[0] for e in events][:4] == ["filter", "click", "filter", "wait"]
    assert events[0][1] is True and events[2][1] is False
    assert events[1][1:] == kezhan.LUOYANG_SHOUXIANG_PIXEL

    # ---- 方式1：走位到门口 → 降落 → 点入口平面 ----
    events2 = []
    monkeypatch.setattr(kezhan, "_walk_to_luoyang_pos",
                        lambda w, pos, timeout, desc: events2.append(
                            ("walk", pos)) or (True, "到达"))
    monkeypatch.setattr(kezhan.zuoqi, "ensure_landed",
                        lambda w: events2.append(("land",)) or (True, "已降落"))
    monkeypatch.setattr(kezhan.zuoqi, "close_feixingyuqi_panel",
                        lambda w: events2.append(("panel",)))
    monkeypatch.setattr(kezhan, "human_click",
                        lambda w, x, y: events2.append(("click", x, y)))
    monkeypatch.setattr(kezhan, "_wait_inn_after_entry",
                        lambda w, timeout, handle_fast_travel=False:
                        events2.append(("wait",)) or (True, "到达"))
    ok, _info = kezhan._enter_inn_by_door(object())
    assert ok
    assert [e[0] for e in events2][:4] == ["walk", "land", "panel", "click"]
    assert events2[0][1] == kezhan.LUOYANG_INN_DOOR_POS
    assert events2[3][1:] == kezhan.INN_ENTER_CLICK_POS

    # ---- 方式3 优先：有飞行旗模板 → 点旗；无旗 → 方式2；失败 → 方式1 ----
    events3 = []
    monkeypatch.setattr(kezhan, "is_in_battle", lambda w: False)
    monkeypatch.setattr(kezhan, "_clear_qiyu_popup", lambda w: False)
    monkeypatch.setattr(kezhan.game_map, "open_mini_map_by_name",
                        lambda w, name: (True, "开图"))
    orig_find_flag = kezhan._find_inn_flag
    monkeypatch.setattr(kezhan, "_find_inn_flag",
                        lambda w, img=None: (894, 581))
    monkeypatch.setattr(kezhan, "_enter_inn_by_flag",
                        lambda w, pt: events3.append(("by_flag", pt))
                        or (True, "飞入"))
    monkeypatch.setattr(kezhan, "_enter_inn_by_zhanggui_label",
                        lambda w: events3.append(("by_zhanggui",))
                        or (True, "进入"))
    monkeypatch.setattr(kezhan, "_enter_inn_by_door",
                        lambda w: events3.append(("by_door",))
                        or (True, "进入"))
    ok, _info = kezhan._go_to_inn(object())
    assert ok and events3 == [("by_flag", (894, 581))]

    # 飞行旗模板命中 → 点击点下移到黄色旗面中心（点白字只走路）；
    # 同位置无旗只剩「客栈」地图名（0.613）低于阈值按未找到处理
    monkeypatch.setattr(kezhan.game_map, "best_match_in",
                        lambda img, icon: (0.992, (894, 581)))
    assert orig_find_flag(object(), img=object()) == (891, 592)
    monkeypatch.setattr(kezhan.game_map, "best_match_in",
                        lambda img, icon: (0.613, (894, 581)))
    assert orig_find_flag(object(), img=object()) is None

    events3.clear()
    monkeypatch.setattr(kezhan, "_find_inn_flag", lambda w, img=None: None)
    ok, _info = kezhan._go_to_inn(object())
    assert ok and events3 == [("by_zhanggui",)]

    events3.clear()
    monkeypatch.setattr(kezhan, "_enter_inn_by_zhanggui_label",
                        lambda w: events3.append(("by_zhanggui",))
                        or (False, "失败"))
    ok, _info = kezhan._go_to_inn(object())
    assert ok and events3 == [("by_zhanggui",), ("by_door",)]


# ---- 飞行旗次数用尽（2026-12-25 用户实机）----
# 实测 OCR 行（1378x831，区域 400,270,980,600）；点击点探针标定见
# kezhan.LUOYANG_SHOUXIANG_PIXEL 注释。
_EXHAUSTED_FLAG_ITEMS = [
    ("你要到洛阳客栈(24，9)去吗？", [436, 379, 635, 398], 0.963),
    ("孔明灯剩余次数不足，无法使用快捷飞行，请及时补充！",
     [436, 394, 809, 417], 0.999),
    ("快送我去", [435, 417, 501, 436], 1.0),
    ("重做路标", [435, 447, 505, 471], 0.999),
    ("(将路标修改为当前站立的坐标)", [499, 452, 715, 469], 0.961),
    ("删除路标", [437, 466, 502, 488], 0.999),
    ("收起来", [435, 482, 486, 504], 0.999),
]
_NORMAL_FLAG_ITEMS = [it for it in _EXHAUSTED_FLAG_ITEMS
                      if "剩余次数不足" not in it[0]]


class _FlagFrameWin:
    """capture 恒返回非空帧的窗口桩（快送/飞行旗判定用）。"""
    class rect:
        width = 1378
        height = 831

    def capture(self, force_activate=False):
        return object()


def test_flag_exhausted_dialog_close_and_zhanggui_click_avoids_flag(monkeypatch):
    """飞行旗次数用尽/多路标选择列表与方式2点击点（2026-12-25/30 用户实机）：
    - 次数不足对话框点「收起来」关闭，不点「快送我去」；方式3 立即失败
      不空等传送超时；正常快送对话框仍点「快送我去」；
    - 高级飞行旗仅剩最后一次（2027-01-02：飞行棋版式无「收起来」）：
      点「快送我去」传送；点击后对话框不关则点「什么也不做」关框降级；
    - 点旗只弹对话框不关图：次数不足后 _go_to_inn 复用开着的图走方式2；
    - 同点多飞行路标选择列表（2026-12-30 用户截图 OCR 样本）：优先点
      飞行旗（>孔明灯），不点「调整路标」；飞行旗次数 0 选孔明灯、全 0
      仍点首选行走现有次数不足流程；点选后不关小地图并继续等传送，
      点选超限（无响应）交外层降级；
    - 方式2 点击点在「掌柜」黄字左半（x=873 < 旗杆 x=884），不再压中
      飞行旗（旧值 (883,605) 正中旗杆会重开飞行旗对话框）。"""
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    clock = {"t": 1000.0}
    monkeypatch.setattr(kezhan.time, "time", lambda: clock["t"])
    monkeypatch.setattr(kezhan.time, "sleep",
                        lambda s: clock.__setitem__("t", clock["t"] + s))
    real_by_zhanggui = kezhan._enter_inn_by_zhanggui_label
    real_try_fast_travel = kezhan._try_fast_travel
    real_wait_after_entry = kezhan._wait_inn_after_entry
    real_enter_by_flag = kezhan._enter_inn_by_flag
    frame_score = {"v": 0.6}
    monkeypatch.setattr(kezhan, "dialog_frame_score",
                        lambda img: frame_score["v"])

    # ---- _try_fast_travel：次数不足先点收起来；正常对话框照旧点快送 ----
    calls = []
    monkeypatch.setattr(
        kezhan.game_map, "ocr_regions",
        lambda img, regions: (list(_EXHAUSTED_FLAG_ITEMS), None))
    monkeypatch.setattr(
        kezhan, "_click_green_option_fuzzy",
        lambda w, items, np, text: calls.append(("fuzzy", text)) or True)
    monkeypatch.setattr(
        kezhan, "_click_green_option_once",
        lambda w, items, np, text, prefix="":
        calls.append(("once", text)) or True)
    assert kezhan._try_fast_travel(_FlagFrameWin(), object()) \
        == kezhan.FAST_TRAVEL_EXHAUSTED
    assert calls == [("fuzzy", kezhan.FLAG_DIALOG_CLOSE_OPTION)]

    # 收起来后对话框仍在（关闭超时）→ 不判已关闭，交调用方重试
    frame_score["v"] = 0.95
    assert kezhan._try_fast_travel(_FlagFrameWin(), object()) is None
    frame_score["v"] = 0.6

    calls.clear()
    monkeypatch.setattr(
        kezhan.game_map, "ocr_regions",
        lambda img, regions: (list(_NORMAL_FLAG_ITEMS), None))
    monkeypatch.setattr(kezhan, "_click_fast_travel_option",
                        lambda w, items, np: calls.append(("fast",)) or True)
    monkeypatch.setattr(kezhan, "_try_flag_dialog",
                        lambda w, items, np: False)
    assert kezhan._try_fast_travel(_FlagFrameWin(), object()) \
        == kezhan.FAST_TRAVEL_CLICKED
    assert calls == [("fast",)]

    # ---- 高级飞行旗仅剩最后一次（2027-01-02 用户截图 OCR 样本）：正文
    # 「飞行棋剩余次数不足…」，选项 快送我去/重新做路标/什么也不做（无
    # 「收起来」）→ 点「快送我去」消耗最后一次传送；点后对话框不关 →
    # 点「什么也不做」关框降级 ----
    last_use_items = [
        ("你要到洛阳客栈(22，10)吗？", [436, 371, 637, 391], 0.97),
        ("飞行棋剩余次数不足，无法使用快捷飞行，请及时补充！",
         [436, 395, 812, 419], 0.99),
        ("快送我去", [435, 420, 501, 439], 1.0),
        ("重新做路标", [435, 450, 517, 474], 0.99),
        ("什么也不做", [435, 479, 517, 502], 0.99),
    ]
    monkeypatch.setattr(
        kezhan.game_map, "ocr_regions",
        lambda img, regions: (list(last_use_items), None))
    calls.clear()
    monkeypatch.setattr(
        kezhan, "_click_green_option_fuzzy",
        lambda w, items, np, text: calls.append(("fuzzy", text)) or True)
    frame_score["v"] = 0.6
    assert kezhan._try_fast_travel(_FlagFrameWin(), object()) \
        == kezhan.FAST_TRAVEL_CLICKED
    assert calls == [("fuzzy", kezhan.FAST_DIALOG_OPTION)]

    # 「快送我去」点了对话框不关（次数确为 0 等）：点「什么也不做」关框降级
    def _click_dismiss_closes(w, items, np, text):
        calls.append(("fuzzy", text))
        if text == kezhan.FAST_DIALOG_DISMISS_OPTION:
            frame_score["v"] = 0.6
        return True

    calls.clear()
    frame_score["v"] = 0.95
    monkeypatch.setattr(kezhan, "_click_green_option_fuzzy",
                        _click_dismiss_closes)
    assert kezhan._try_fast_travel(_FlagFrameWin(), object()) \
        == kezhan.FAST_TRAVEL_EXHAUSTED
    assert calls == [("fuzzy", kezhan.FAST_DIALOG_OPTION),
                     ("fuzzy", kezhan.FAST_DIALOG_DISMISS_OPTION)]
    frame_score["v"] = 0.6

    # ---- 等待循环中才出现次数不足：同样立即返回 ----
    monkeypatch.setattr(kezhan, "_try_fast_travel",
                        lambda w, img: kezhan.FAST_TRAVEL_EXHAUSTED)
    monkeypatch.setattr(kezhan, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(kezhan.map_nav, "cancel_requested", lambda: False)
    ok, info = kezhan._wait_inn_after_entry(_FlagFrameWin(), 15,
                                            handle_fast_travel=True)
    assert not ok and info == kezhan.FLAG_EXHAUSTED_INFO

    # ---- 方式3：次数不足立即失败（不调等待传送超时） ----
    wait_called = []
    monkeypatch.setattr(kezhan, "_wait_inn_after_entry",
                        lambda *a, **k: wait_called.append(1) or (True, "到达"))
    monkeypatch.setattr(kezhan, "human_click", lambda w, x, y: None)
    ok, info = kezhan._enter_inn_by_flag(_FlagFrameWin(), (891, 592))
    assert not ok and info == kezhan.FLAG_EXHAUSTED_INFO
    assert wait_called == []

    # ---- _go_to_inn：小地图仍在场 → 复用图直接走方式2，不关图重开 ----
    events = []
    monkeypatch.setattr(kezhan, "is_in_battle", lambda w: False)
    monkeypatch.setattr(kezhan, "_clear_qiyu_popup", lambda w: False)
    monkeypatch.setattr(kezhan, "close_scene_panels",
                        lambda *a, **k: events.append("close"))
    monkeypatch.setattr(kezhan.game_map, "open_mini_map_by_name",
                        lambda w, name: events.append("open") or (True, "开图"))
    monkeypatch.setattr(kezhan.game_map, "is_mini_map_open", lambda w: True)
    monkeypatch.setattr(kezhan, "_find_inn_flag", lambda w, img=None: (891, 592))
    monkeypatch.setattr(
        kezhan, "_enter_inn_by_flag",
        lambda w, pt: events.append("flag")
        or (False, kezhan.FLAG_EXHAUSTED_INFO))
    monkeypatch.setattr(kezhan, "_enter_inn_by_zhanggui_label",
                        lambda w: events.append("zhanggui") or (True, "进入"))
    ok, _info = kezhan._go_to_inn(object())
    assert ok and events == ["close", "open", "flag", "zhanggui"]

    # ---- 方式2 点击点避开旗杆（x=884）、落在「掌柜」黄字内 ----
    monkeypatch.setattr(kezhan, "_enter_inn_by_zhanggui_label",
                        real_by_zhanggui)
    monkeypatch.setattr(kezhan.map_nav, "set_minimap_task_filter",
                        lambda w, checked, log_fn=None: (True, "ok"))
    monkeypatch.setattr(kezhan, "_claim_dialog_present",
                        lambda w, img=None: (True, [], None))
    monkeypatch.setattr(kezhan, "_wait_inn_after_entry",
                        lambda *a, **k: (True, "到达"))
    clicks = []
    monkeypatch.setattr(kezhan, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    ok, _info = kezhan._enter_inn_by_zhanggui_label(object())
    assert ok and clicks == [(873, 605)]
    assert 871 <= clicks[0][0] <= 881      # 「掌」黄字 x871-881
    assert clicks[0][0] < 884               # 旗杆 x=884 左侧

    # ---- 多飞行路标选择列表（2026-12-30 用户截图 OCR 实测样本）----
    chooser_items = [
        ("调整路标", [1053, 603, 1126, 632], 1.0),
        ("高级飞行旗剩余次数9", [799, 604, 993, 631], 0.98),
        ("调整路标", [1053, 626, 1125, 655], 1.0),
        ("孔明灯", [797, 628, 857, 654], 1.0),
        ("剩余次数277", [913, 628, 1007, 654], 1.0),
    ]
    monkeypatch.setattr(
        kezhan.game_map, "find_template_in",
        lambda img, icon, threshold=0.8, region=None: (1111, 227))
    monkeypatch.setattr(
        kezhan.game_map, "ocr_regions",
        lambda img, regions: ((list(chooser_items), None)
                              if regions == (kezhan.FLAG_CHOOSER_REGION,)
                              else ([], None)))
    monkeypatch.setattr(kezhan, "_click_fast_travel_option",
                        lambda w, items, np: False)
    monkeypatch.setattr(kezhan, "_try_flag_dialog",
                        lambda w, items, np: False)
    monkeypatch.setattr(kezhan, "move_away", lambda w: None)
    monkeypatch.setattr(kezhan, "_try_fast_travel", real_try_fast_travel)
    clicks.clear()
    assert kezhan._try_fast_travel(_FlagFrameWin(), object()) \
        == kezhan.FAST_TRAVEL_CHOOSER_CLICKED
    assert len(clicks) == 1
    cx, cy = clicks[0]
    assert 799 <= cx <= 890 and 604 <= cy <= 631   # 「高级飞行旗」链接内
    assert cx < 1053                               # 不点「调整路标」
    target = kezhan._flag_chooser_target(chooser_items)
    assert target["key"] == kezhan.FLAG_CHOOSER_FLAG_KEY
    assert target["count"] == 9

    # 优先级与兜底：飞行旗次数 0 → 选孔明灯；都 0 → 仍点首选行（触发
    # 游戏次数不足对话框走现有收起来→方式2）；无锚点文本不误选
    t_flag0 = kezhan._flag_chooser_target([
        ("调整路标", [1053, 603, 1126, 632], 1.0),
        ("高级飞行旗剩余次数0", [799, 604, 993, 631], 1.0),
        ("调整路标", [1053, 626, 1125, 655], 1.0),
        ("孔明灯", [797, 628, 857, 654], 1.0),
        ("剩余次数277", [913, 628, 1007, 654], 1.0),
    ])
    assert t_flag0["key"] == kezhan.FLAG_CHOOSER_KONGMING_KEY
    assert t_flag0["count"] == 277
    t_all0 = kezhan._flag_chooser_target([
        ("调整路标", [1053, 603, 1126, 632], 1.0),
        ("高级飞行旗剩余次数0", [799, 604, 993, 631], 1.0),
        ("孔明灯剩余次数0", [797, 628, 900, 654], 1.0),
    ])
    assert t_all0["key"] == kezhan.FLAG_CHOOSER_FLAG_KEY
    assert kezhan._flag_chooser_target([
        ("开启孔明灯、飞行旗快捷传送", [479, 676, 700, 693], 1.0),
    ]) is None

    # 点选后继续等传送/快送对话框，点选超上限（无响应）交外层降级
    monkeypatch.setattr(kezhan, "_wait_inn_after_entry", real_wait_after_entry)
    monkeypatch.setattr(kezhan, "_try_fast_travel",
                        lambda w, img: kezhan.FAST_TRAVEL_CHOOSER_CLICKED)
    monkeypatch.setattr(kezhan, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(kezhan.map_nav, "cancel_requested", lambda: False)
    ok, info = kezhan._wait_inn_after_entry(_FlagFrameWin(), 15,
                                            handle_fast_travel=True)
    assert not ok and info == kezhan.FLAG_CHOOSER_NO_RESPONSE_INFO
    panel_calls = []
    monkeypatch.setattr(kezhan, "close_scene_panels",
                        lambda *a, **k: panel_calls.append(1))
    waits = []
    monkeypatch.setattr(
        kezhan, "_wait_inn_after_entry",
        lambda w, t, handle_fast_travel=False:
        waits.append((t, handle_fast_travel)) or (True, "到达"))
    monkeypatch.setattr(kezhan, "_enter_inn_by_flag", real_enter_by_flag)
    ok, _info = kezhan._enter_inn_by_flag(_FlagFrameWin(), (891, 592))
    assert ok and panel_calls == []
    assert waits == [(kezhan.FLAG_ENTER_TIMEOUT, True)]


def test_claim_stand_walk_and_zhanggui_alt4_ocr(monkeypatch):
    """领取站位与掌柜兜底（用户 2026-12-24 规则）：
    - 掌柜在 (18,11)，不在附近先走到 (23,9)（容差 1 格）再领取；
    - 模板识别不到 → Alt+4 清昵称后 OCR「掌柜」，点名字上方 NPC 本体；
    - 领取对话已在场（方式2 自动弹出）→ 哨兵点，不再走位/找掌柜；
    - _at_inn 只用普通位置读取（室内不触发 Alt+C）。"""
    assert kezhan._near_zhanggui_pos(("洛阳客栈", 18, 11)) is True
    assert kezhan._near_zhanggui_pos(("洛阳客栈", 23, 9)) is True
    assert kezhan._near_zhanggui_pos(("洛阳客栈", 24, 7)) is False
    assert kezhan._near_zhanggui_pos(("洛阳城", 18, 11)) is False
    assert kezhan._near_zhanggui_pos(None) is False

    # 走位目标 (23,9)、容差 1 格（默认 ±3 会认为 24,7 已到位不移动）
    from PIL import Image
    walk_calls = []
    monkeypatch.setattr(
        kezhan.map_nav, "walk_special_coordinate",
        lambda w, target, x, y, log_fn=None, tolerance=None:
        walk_calls.append((target, x, y, tolerance)) or (True, "到达"))
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    ok, _info = kezhan._walk_to_claim_stand(object())
    assert ok and walk_calls == [(kezhan.KEZHAN_MAP, 23, 9, 1)]

    # ---- Alt+4 清屏 → 模板失败 → OCR「掌柜」→ 名字中心上移点 NPC 本体 ----
    img = Image.new("RGB", (1378, 831), (0, 0, 0))

    class _Win:
        def capture(self, force_activate=False):
            return img

    alt4 = []
    monkeypatch.setattr(kezhan.app_utils, "ensure_alt4_clear",
                        lambda w, prefix="": alt4.append(prefix) or (True, ""))
    monkeypatch.setattr(kezhan, "_zhanggui_on_frame", lambda im: None)
    monkeypatch.setattr(kezhan.game_map, "ocr_zoom",
                        lambda im: ([("掌柜", (80, 100, 160, 144), 0.99)], None))
    pt = kezhan._find_zhanggui_alt4(_Win())
    assert alt4
    assert pt == (360, 601 - kezhan.ZHANGGUI_NAME_CLICK_UP)

    # ---- 不在掌柜附近 → 先走 (23,9) 再找掌柜 ----
    monkeypatch.setattr(kezhan, "_clear_qiyu_popup", lambda w: False)
    monkeypatch.setattr(kezhan, "_at_inn", lambda w: True)
    monkeypatch.setattr(kezhan, "_claim_dialog_present",
                        lambda w, img=None: (False, None, None))
    poses = iter([("洛阳客栈", 24, 7), ("洛阳客栈", 23, 9),
                  ("洛阳客栈", 23, 9)])
    monkeypatch.setattr(kezhan.game_map, "read_map_position",
                        lambda w, img=None: next(poses))
    walked = []
    monkeypatch.setattr(kezhan, "_walk_to_claim_stand",
                        lambda w: walked.append(1) or (True, "已到达"))
    monkeypatch.setattr(kezhan, "_find_zhanggui", lambda w: (413, 539))
    pt, _info = kezhan._ensure_zhanggui(object())
    assert pt == (413, 539) and walked == [1]

    # ---- 领取对话已在场（方式2 自动弹出）→ 哨兵点，不再走位/找掌柜 ----
    monkeypatch.setattr(kezhan, "_claim_dialog_present",
                        lambda w, img=None: (True, [], None))
    monkeypatch.setattr(kezhan, "_walk_to_claim_stand",
                        lambda w: walked.append(2) or (True, "已到达"))
    pt, _info = kezhan._ensure_zhanggui(object())
    assert pt == kezhan.CLAIM_DIALOG_OPEN_PT and len(walked) == 1

    # ---- _at_inn 只用普通位置读取（室内不触发 Alt+C 恢复） ----
    recovered = []
    monkeypatch.setattr(kezhan.game_map, "read_map_position",
                        lambda w, img=None: (kezhan.KEZHAN_MAP, 24, 7))
    monkeypatch.setattr(kezhan.game_map, "read_position_with_recovery",
                        lambda w: recovered.append(w))
    assert kezhan._at_inn(object()) is True
    assert recovered == []


# ---- 对话选项兜底防误点 + 未知选项自愈（2027-01-01 灵涧传讯灵兽大冒险
#      实机 + 2026-01-02 用户规则）----
# 1) 兜底搜索区限定 DIALOG_BOX_REGION：旧实现左缘 qrect[0]-20 伸到框外
#    世界，把人物绿色光效当选项连点 19 次；2) 无选项台词屏框内无绿字
#    选项 → 不点，交 follow 剧情点屏推进；3) 对话表没有的整行绿字选项
#    （如点「与客栈掌柜聊聊」后弹出的未知对话）默认点第一个选项自愈，
#    否则常驻屏幕卡到跟踪超时（874 日志第 3–5 轮 300s×2）。

def test_dialog_options_selfheal_and_fallback_box_guard(monkeypatch):
    import numpy as np
    from src.device import dialog_common
    qtxt = "灵兽村近日打算举办一场名为“灵兽大冒险”的竞技活动，到时记得去参加"
    clicks = []
    monkeypatch.setattr(kezhan, "_qiyu_match", lambda f: (0.0, None, 0))
    monkeypatch.setattr(kezhan, "dialog_frame_score", lambda f: 0.99)
    monkeypatch.setattr(kezhan, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(dialog_common, "human_click",
                        lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(kezhan, "move_away", lambda w: None)
    monkeypatch.setattr(dialog_common, "move_away", lambda w: None)
    monkeypatch.setattr(kezhan, "log", lambda *a, **k: None)
    monkeypatch.setattr(dialog_common, "log", lambda *a, **k: None)

    # ---- 兜底框守卫：框外绿光不点，框内绿字块可点 ----
    frame = np.full((831, 1378, 3), 255, np.uint8)
    items = [(qtxt, [437, 384, 935, 397], 0.99)]
    frame[410:481, 414:422] = (0, 208, 17)  # 框外绿光（实机 x≈414-421）
    assert kezhan._click_green_option_fallback(
        None, items, frame, "灵兽大冒险") is False
    assert kezhan._click_green_dots_below(
        None, items, frame, "灵兽大冒险") is False
    assert clicks == []
    frame[430:444, 470:530] = (0, 208, 17)  # 框内真有选项绿字块
    assert kezhan._click_green_option_fallback(
        None, items, frame, "灵兽大冒险") is True
    assert len(clicks) == 1
    l, t, r, b = kezhan.DIALOG_BOX_REGION
    assert l <= clicks[0][0] <= r and t <= clicks[0][1] <= b

    # ---- 无选项台词屏：框内无绿字选项 → 不点，返回 False 交剧情点屏 ----
    clicks.clear()
    frame2 = np.zeros((831, 1378, 3), np.uint8)
    items2 = [(qtxt, [437, 384, 935, 397], 0.99)]

    class _Win:
        def capture(self, force_activate=False):
            return frame2

    monkeypatch.setattr(kezhan.game_map, "ocr_regions",
                        lambda img, regions: (list(items2), frame2))
    monkeypatch.setattr(kezhan.game_map, "ocr_zoom", lambda crop: ([], None))
    assert kezhan._handle_dialog_options(
        _Win(), items2, frame2, frame=frame2) is False
    assert clicks == []

    # ---- 未知选项对话：表里没有的问题行 → 默认点第一个框内绿字选项 ----
    frame3 = np.zeros((831, 1378, 3), np.uint8)
    items3 = [("测试问题行", [450, 380, 900, 400], 0.99),
              ("测试选项", [460, 440, 600, 458], 0.99)]
    frame3[440:458, 460:600] = (0, 208, 17)
    assert kezhan._handle_dialog_options(
        None, items3, frame3, frame=frame3) is True
    assert len(clicks) == 1
    cx, cy = clicks[0]
    assert 460 <= cx <= 600 and 440 <= cy <= 458


# ---- 领取对话链（2026-12-15：移除写死瑶池的快速链 + 确认帧复用） ----


