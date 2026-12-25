"""dialog_common.py 与 app_utils.norm_text：对话文案匹配（原文不"纠正"）。"""
from src.device import dialog_common
from src.core.app_utils import norm_text


def _item(txt, x=500, y=400, score=0.95):
    return (txt, [x, y, x + 100, y + 30], score)


# ---- StoryDialogDismisser：无选项剧情对话点屏推进（2026-11-10 实测
#      剧情台词常驻屏幕命中对话门，对话区每 0.5s 全量 OCR 空烧） ----

_STORY = [_item("我被人骗了", 435, 395),
          _item("有人骗走了我的20万两银子", 556, 395)]


def _dismiss_env(monkeypatch, score=0.99, green=False, known=(),
                 idle=1e9, allow=None):
    import numpy as np
    clicks = []
    monkeypatch.setattr(dialog_common, "dialog_frame_score", lambda img: score)
    # green 传常量（全部行视为绿字）或真实判定函数（按帧像素判绿，
    # 供行内高亮/整行选项的区分测试）
    check = green if callable(green) else (lambda img, rect: green)
    monkeypatch.setattr(dialog_common.task_tracker, "is_green_text", check)
    monkeypatch.setattr(dialog_common, "_click_dialog_text",
                        lambda win, pt, prefix="":
                        clicks.append(("text", tuple(pt))))
    monkeypatch.setattr(dialog_common, "_click_screen_center",
                        lambda win, times=1, prefix="", settle=0.3:
                        clicks.append(("center", times)))
    monkeypatch.setattr(dialog_common, "log", lambda msg, level="INFO": None)
    # 寻路保护：默认帧位置区像素不变（站定）+ 从未点过追踪寻路
    monkeypatch.setattr(dialog_common.app_utils, "track_walk_idle_seconds",
                        lambda: idle)
    gate = dialog_common.StoryDialogDismisser(known_texts=known,
                                              allow_dismiss=allow)
    return gate, clicks, np.zeros((831, 1378, 3), np.uint8)


def _dismiss(gate, frame, prefix=""):
    return gate.try_dismiss(None, _STORY, frame, prefix=prefix, img=frame)


def _paint_rect(frame, rect, color, count, start=0):
    """在 rect 内从第 start 个像素起涂 count 个 color（逐行铺，控制像素数）。"""
    x0, y0, x1, y1 = rect
    w = x1 - x0
    for i in range(start, start + count):
        y = y0 + i // w
        if y >= y1:
            break
        frame[y, x0 + i % w] = color


def test_story_dismiss_static_polls_then_click(monkeypatch):
    """连续 2 轮询命中后点对话框文字行推进（文字行目标优先）；
    已知对话文案（选项未渲染时）只等待，不当剧情对话点屏。"""
    gate, clicks, frame = _dismiss_env(monkeypatch)
    assert _dismiss(gate, frame, "测试") is False
    assert _dismiss(gate, frame, "测试") is True  # 第 2 轮确认即点（文字行目标）
    assert clicks == [("text", (485, 410))]
    gate2, clicks2, frame2 = _dismiss_env(monkeypatch, known=("有人骗走了我的",))
    for _ in range(3):
        assert gate2.try_dismiss(None, _STORY, frame2) is False
    assert clicks2 == []

    # 对话区有整行绿字选项（有待点的对话）不点屏（2026-12-18 客栈灵龟
    # 封印：OCR 只读出说话人名「长相思」，选项行漏检——像素绿字判据兜住）
    from src.device import task_tracker
    gate, clicks, frame = _dismiss_env(monkeypatch,
                                       green=task_tracker.is_green_text)
    # 整行绿字选项：纯绿色文字、无白色正文（实测选项行正文像素≈0）
    _paint_rect(frame, _STORY[0][1], (60, 220, 60), 600)
    for _ in range(3):
        assert gate.try_dismiss(None, _STORY, frame) is False
    assert clicks == []

    # OCR 漏读选项行（items 只有说话人名一行、不绿），但像素上选项行在场
    l, t, _r, _b = dialog_common.DIALOG_BOX_REGION
    gate2, clicks2, frame2 = _dismiss_env(
        monkeypatch, green=task_tracker.is_green_text)
    gate2._walking = lambda *a, **k: False     # 站定（旧逻辑会点屏幕中间）
    _paint_rect(frame2, [l + 20, t + 50, l + 220, t + 70],
                (60, 220, 60), 2000)          # 10 行整行绿字选项
    speaker = [("长相思", [l + 20, t + 10, l + 90, t + 28], 0.99)]
    for _ in range(3):
        assert gate2.try_dismiss(None, speaker, frame2) is False
    assert clicks2 == []

    # 单行无选项剧情对话（2026-12-23 双窗口「我那锦鲤呢？」实机卡死）：
    # 框内仅 1 行也是合法正文（旧 <2 门槛拒点 → 退回行走/盲帧路径，
    # 动画背景地图寻路误判卡死）；行走中也可直接点文字行推进。
    gate3, clicks3, frame3 = _dismiss_env(monkeypatch)
    gate3._walking = lambda *a, **k: True      # 行走中（对话框消费点击）
    line = [("我那锦鲤呢？", [435, 380, 527, 402], 1.0)]
    pt, txt = dialog_common._dialog_text_click_target(line)
    assert pt == (481, 391) and txt == "我那锦鲤呢？"
    assert gate3.try_dismiss(None, line, frame3, img=frame3) is False
    assert gate3.try_dismiss(None, line, frame3, img=frame3) is True
    assert clicks3 == [("text", (481, 391))]
    # 框内单行瞬时飘字（经验提示）仍不点
    assert dialog_common._dialog_text_click_target(
        [("恭喜你，你的召唤兽得到了24246点经验",
          [430, 380, 900, 402], 0.99)])[0] is None




# ---- 盲帧中心点击宽限（2026-12-22 客栈灵兔封印：OCR 只读出框外角色名
#      「长相思」、像素绿字判据未命中 → 立刻点屏幕中间把选项对话框点掉）----

def test_story_dismiss_blind_frame_guard(monkeypatch):
    """站定盲帧（框内无可读行、只有框外角色名）不立刻点屏幕中间。

    ① 新帧仍盲：先记盲态等宽限，到期才回退中心点击，且不启动快速翻页；
    ② 新帧读到框内正文行：按文字行推进，快速翻页照常；
    ③ 新帧区域 OCR 仍盲、框内 2x 放大补识读出绿字选项行：不点屏。
    """
    import time
    import numpy as np
    from src.device import task_tracker
    l, t, r, b = dialog_common.DIALOG_BOX_REGION
    speaker = [("长相思", [450, 565, 520, 585], 0.99)]   # 框外世界浮字

    class _Win:
        def __init__(self, frame):
            self.frame = frame
            self.captures = 0

        def capture(self, force_activate=False):
            self.captures += 1
            return self.frame

    # ① 新帧仍盲：宽限内不点，宽限到期才点屏幕中间（不跑快速翻页）
    gate, clicks, frame = _dismiss_env(monkeypatch,
                                       green=task_tracker.is_green_text)
    gate._walking = lambda *a, **k: False
    monkeypatch.setattr(dialog_common, "STORY_BLIND_CENTER_DELAY", 0.05)
    fast = []
    monkeypatch.setattr(gate, "_fast_advance", lambda *a, **k: fast.append(1))
    monkeypatch.setattr(dialog_common.game_map, "ocr_regions",
                        lambda img, regions: (speaker, frame))
    monkeypatch.setattr(dialog_common.game_map, "ocr_zoom",
                        lambda img: ([], img))
    win = _Win(frame)
    assert gate.try_dismiss(win, speaker, frame, img=frame) is False  # streak=1
    assert gate.try_dismiss(win, speaker, frame, img=frame) is False  # 盲态起始
    assert win.captures and clicks == []       # 做了新帧复核、未点屏
    time.sleep(0.08)
    assert gate.try_dismiss(win, speaker, frame, img=frame) is True   # 宽限到期
    assert clicks == [("center", 1)]
    assert fast == []

    # ② 新帧读到框内正文行：按文字行推进（不点中心），快速翻页照常
    gate2, clicks2, frame2 = _dismiss_env(monkeypatch,
                                          green=task_tracker.is_green_text)
    gate2._walking = lambda *a, **k: False
    fresh = [("第一行正文", [l + 10, t + 20, l + 120, t + 40], 0.99),
             ("第二行最宽的正文行", [l + 10, t + 45, l + 210, t + 65], 0.99)]
    fast2 = []
    monkeypatch.setattr(gate2, "_fast_advance", lambda *a, **k: fast2.append(1))
    monkeypatch.setattr(dialog_common.game_map, "ocr_regions",
                        lambda img, regions: (fresh, frame2))
    win2 = _Win(frame2)
    assert gate2.try_dismiss(win2, speaker, frame2, img=frame2) is False
    assert gate2.try_dismiss(win2, speaker, frame2, img=frame2) is True
    assert clicks2 == [("text", (l + 110, t + 55))]
    assert fast2 == [1]
    # 框外世界浮字（玩家/NPC 名字）不参与点屏目标（2026-12-05 实机教训）
    pt, txt = dialog_common._dialog_text_click_target(
        [("有情有义星想本成", [430, 340, 830, 370], 0.99)] + fresh)
    assert txt == "第二行最宽的正文行" and pt == (l + 110, t + 55)

    # ③ 新帧区域 OCR 仍盲，框内 2x 放大补识读出绿字选项行 → 不点屏
    gate3, clicks3, frame3 = _dismiss_env(monkeypatch,
                                          green=task_tracker.is_green_text)
    gate3._walking = lambda *a, **k: False
    green_frame = np.zeros_like(frame3)
    opt_rect = [l + 20, t + 50, l + 220, t + 70]
    _paint_rect(green_frame, opt_rect, (60, 220, 60), 2000)
    seen = {}

    def _zoom(crop):
        seen["shape"] = crop.shape
        # 放大坐标系里的选项行（映射回全帧后恰为 opt_rect）+ 低分噪声
        return ([("消耗灵气，破除封印",
                  [(opt_rect[0] - l) * 2, (opt_rect[1] - t) * 2,
                   (opt_rect[2] - l) * 2, (opt_rect[3] - t) * 2], 0.98),
                 ("低分噪声", [10, 10, 60, 30], 0.40)], crop)

    monkeypatch.setattr(dialog_common.game_map, "ocr_regions",
                        lambda img, regions: (speaker, green_frame))
    monkeypatch.setattr(dialog_common.game_map, "ocr_zoom", _zoom)
    win3 = _Win(frame3)
    for _ in range(3):
        assert gate3.try_dismiss(win3, speaker, frame3, img=frame3) is False
    assert clicks3 == []
    assert seen["shape"] == ((b - t) * 2, (r - l) * 2, 3)

    # ④ 行走中（像素差分误判/真寻路）盲帧：仍做新帧复核 + 框内 2x 放大
    #    补识，读出正文行按文字行推进（对话框消费点击，不点屏幕中间）。
    #    2026-12-25 名望领取前残留对话框教训：位置条背景动画让站定帧差
    #    恒超阈值，旧顺序先走 walking 分支，放大补识进不去 → 反复 8s 超时。
    gate4, clicks4, frame4 = _dismiss_env(monkeypatch)
    gate4._walking = lambda *a, **k: True
    line_rect = [l + 10, t + 45, l + 210, t + 65]
    zoom_line = [("呃……",
                  [(line_rect[0] - l) * 2, (line_rect[1] - t) * 2,
                   (line_rect[2] - l) * 2, (line_rect[3] - t) * 2], 0.97)]
    monkeypatch.setattr(dialog_common.game_map, "ocr_regions",
                        lambda img, regions: ([], frame4))
    monkeypatch.setattr(dialog_common.game_map, "ocr_zoom",
                        lambda crop: (zoom_line, crop))
    win4 = _Win(frame4)
    # 区域 OCR 整区为空（连框外角色名都没读到）也能走放大补识
    # （dialog_known=True：领取前门/自清理已确认模板在场）
    assert gate4.try_dismiss(win4, [], frame4, img=frame4,
                             dialog_known=True) is False  # streak=1
    assert gate4.try_dismiss(win4, [], frame4, img=frame4,
                             dialog_known=True) is True
    assert clicks4 == [("text", ((line_rect[0] + line_rect[2]) // 2,
                                 (line_rect[1] + line_rect[3]) // 2))]


# ---- 连点推进的对话框在场复检（2026-11-11：对话提前结束后的多余
#      点击会落到世界画面、取消自动寻路） ----


class _FakeWin:
    def capture(self, force_activate=False):
        return "frame"


def test_click_screen_center_stops_when_dialog_closes(monkeypatch):
    """连点 >1 次：首检确认对话框在场后逐次复检，对话框消失即停。"""
    clicks = []
    scores = iter([0.99, 0.99, 0.65])  # 首检、第 1 次复检、第 2 次复检
    monkeypatch.setattr(dialog_common, "dialog_frame_score",
                        lambda img: next(scores))
    monkeypatch.setattr(dialog_common, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(dialog_common, "move_away", lambda win: None)
    monkeypatch.setattr(dialog_common, "log", lambda msg, level="INFO": None)
    monkeypatch.setattr(dialog_common.time, "sleep", lambda s: None)
    dialog_common._click_screen_center(_FakeWin(), times=4, prefix="测试")
    assert len(clicks) == 2


# ---- PositionStillness：寻路停滞看门狗的逐轮静止计时（2026-11-13 徐卿卿腿） ----


# ---- 对话区 OCR 门控：屏幕归属（2026-11-13 组号 pass/手动切 Tab） ----

def test_dialog_ocr_skip_off_leader_skips(monkeypatch):
    """当前画面不是队长 Tab（pass 进行中/用户手动切走）时按无对话框
    跳过：队员屏的对话框不是本任务的，门控放行会让队长侧 OCR/点击。"""
    from src.core import app_utils
    from src.device import tab_group
    monkeypatch.setattr(app_utils, "high_perf_on", lambda: True)
    monkeypatch.setattr(dialog_common, "dialog_frame_score",
                        lambda frame: 0.99)  # 模板命中也不放行
    monkeypatch.setattr(tab_group, "on_leader_screen", lambda win: False)
    assert dialog_common.dialog_ocr_skip(None, object()) is True
    # 队长屏：模板命中正常放行
    monkeypatch.setattr(tab_group, "on_leader_screen", lambda win: True)
    assert dialog_common.dialog_ocr_skip(None, object()) is False
    # 不传 win（非组号调用/单测兼容）：不检查归属
    assert dialog_common.dialog_ocr_skip(None) is False


# ---- 绿字选项行判定：行内绿色链接 vs 整行绿字选项（2026-11-17 实机）----

def _glyph_blocks(frame, rect, blocks, color):
    """在 rect 内按 (x0, x1) 列块画细字块（模拟稀疏字形像素）。"""
    for x0, x1 in blocks:
        frame[55:62, rect[0] + x0:rect[0] + x1] = color


def test_green_option_row_inline_map_link_not_option():
    """剧情行内绿色地图链接（「吹到了暖玉轩。」）不是选项行。

    2026-11-17 名望五庄封印实机：OCR 拆行后该行 3 白字 + 3 绿字，
    白/绿像素比 0.84（≤1.0）被旧判据当成选项行 → 点屏兜底永不触发、
    follow 空转 5 分钟超时。绿字列覆盖仅约一半，必须判为非选项。
    """
    import numpy as np
    frame = np.zeros((100, 200, 3), np.uint8)
    rect = [20, 50, 123, 72]
    _glyph_blocks(frame, rect, [(2, 9), (22, 29), (42, 49)],
                  (255, 255, 255))                 # 白字「吹到了」
    _glyph_blocks(frame, rect, [(62, 69), (82, 89), (98, 103)],
                  (0, 255, 0))                     # 绿字「暖玉轩」
    items = [("吹到了暖玉轩。", rect, 0.96)]
    assert dialog_common.green_option_row_present(frame, items) is False


# ---- 寻路判定背景动画误判兜底：坐标 OCR 复核（2026-11-17 五庄观实机）----


# ---- 门控模板2：半透明 NPC 对话盒右下角（2026-11-18 采桃仙女实机） ----
# 标准模板在亮背景场景被半透明对话盒削弱到 0.766 < 0.79，对话区 OCR
# 被跳过、绿色选项永不点击 → 任务卡死。模板2（右下角）与原模板取高分补门。

def _pasted(tpl_name, seed=7, x=600, y=470):
    import cv2
    from ascript.windows.system import R as _R
    from tests.conftest import make_bgr_frame
    tpl = cv2.imread(str(_R.img(tpl_name)))
    frame = make_bgr_frame(seed=seed)
    h, w = tpl.shape[:2]
    frame[y:y + h, x:x + w] = tpl
    return frame


# ---- 剧情对话快速翻页：纯像素绿字选项行判据（2026-11-27） ----

def _dialog_box_frame():
    """空白对话框文字区帧（DIALOG_BOX_REGION 内画内容）。"""
    import numpy as np
    frame = np.zeros((831, 1378, 3), np.uint8)
    l, t, r, b = dialog_common.DIALOG_BOX_REGION
    frame[t:b, l:r] = (40, 40, 40)  # 暗色对话框底
    return frame


# ---- 未配置选项的对话框默认点第一个选项（用户 2026-11-28 规则，300环） ----

def test_click_first_green_option_picks_top_row(monkeypatch):
    """取最上方的整行绿字选项；行内绿色链接/放弃选项/框外浮名不参与。

    2026-11-28 实机（300环千古一题的榜单题）：问题行过长不进诗句库、
    四个玩家名选项均未配置，剧情点屏兜底又被整行绿字拦下，任务卡到
    超时。兜底须只认可点击的整行绿字选项，不能点到放弃选项或世界浮名。
    """
    frame = _dialog_box_frame()
    l, t, _r, b = dialog_common.DIALOG_BOX_REGION
    # 最靠上的行内绿字链接（白正文 + 绿字混排）：不是选项
    frame[t + 20:t + 38, l + 15:l + 515] = (230, 230, 230)
    frame[t + 20:t + 38, l + 120:l + 200] = (20, 210, 20)
    items = [("这是带绿色链接的剧情行", [l + 15, t + 20, l + 515, t + 38], 0.99)]
    # 放弃选项：任何路径都不点
    frame[t + 46:t + 64, l + 15:l + 215] = (20, 210, 20)
    items.append(("放弃本次任务", [l + 15, t + 46, l + 215, t + 64], 0.99))
    # 第一/第二个选项（整行绿字）
    frame[t + 72:t + 90, l + 15:l + 215] = (20, 210, 20)
    items.append(("乱世乆久夏", [l + 15, t + 72, l + 215, t + 90], 0.99))
    frame[t + 98:t + 116, l + 15:l + 215] = (20, 210, 20)
    items.append(("芳心收割机", [l + 15, t + 98, l + 215, t + 116], 0.99))
    # 对话框下方框外的绿字（世界浮名）：不参与
    frame[b + 10:b + 28, l + 15:l + 115] = (20, 210, 20)
    items.append(("路过的玩家", [l + 15, b + 10, l + 115, b + 28], 0.99))
    clicks = []
    monkeypatch.setattr(dialog_common, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(dialog_common, "move_away", lambda win: None)
    monkeypatch.setattr(dialog_common, "log", lambda msg, level="INFO": None)

    ok, txt = dialog_common.click_first_green_option(None, items, frame,
                                                     prefix="测试")
    assert ok is True and txt == "乱世乆久夏"
    assert len(clicks) == 1
    x, y = clicks[0]
    assert l <= x <= l + 215 and t + 72 <= y <= t + 90
    # 点击选项记录 UI 避让窗口（普通 6s；开战选项 20s）
    assert dialog_common.last_option_click_text() == "乱世乆久夏"
    assert 0 < dialog_common.option_click_grace_left() <= 6.0
    dialog_common.mark_option_clicked("我来助你平静。")
    assert dialog_common.option_click_grace_left() > 15.0

    # 无整行绿字选项（纯剧情对话）：不点击
    clicks.clear()
    ok, txt = dialog_common.click_first_green_option(None, items[:1], frame,
                                                     prefix="测试")
    assert ok is False and txt == ""
    assert clicks == []


# ---- 任务结束自清理（2026-11-28 用户需求：残留对话框/奇遇遮挡下一任务） ----

class _CleanWin:
    def __init__(self, frame):
        self._frame = frame

    def capture(self, force_activate=False):
        return self._frame


def _clean_env(monkeypatch, in_battle=False, score=0.0):
    import numpy as np
    from src.device import battle, tab_group
    frame = np.zeros((831, 1378, 3), np.uint8)
    logs = []
    monkeypatch.setattr(dialog_common.time, "sleep", lambda s: None)
    monkeypatch.setattr(dialog_common, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    monkeypatch.setattr(dialog_common, "dialog_frame_score", lambda img: score)
    monkeypatch.setattr(dialog_common, "_clean_panel_open", lambda f: "")
    monkeypatch.setattr(battle, "is_in_battle_frame", lambda img: in_battle)
    monkeypatch.setattr(tab_group, "on_leader_screen", lambda win: True)
    return _CleanWin(frame), logs


def test_clean_task_leftovers_option_dialog_not_auto_chosen(monkeypatch):
    """残留选项对话框不自动选择（错选会取消/接取错误任务），记 WARN 早退。"""
    win, logs = _clean_env(monkeypatch, score=0.99)
    items = [("领取任务", [500, 400, 600, 430], 0.99)]
    monkeypatch.setattr(dialog_common.game_map, "ocr_regions",
                        lambda img, regions: (items, img))
    monkeypatch.setattr(dialog_common, "green_option_row_present",
                        lambda img_np, rows: True)
    clicks = []

    class _Dismisser:
        def try_dismiss(self, *a, **k):
            clicks.append(1)
            return True

    monkeypatch.setattr(dialog_common, "StoryDialogDismisser", _Dismisser)
    ok, info = dialog_common.clean_task_leftovers(win, prefix="客栈")
    assert ok is False and "选项对话框" in info
    assert clicks == []
    assert any(level == "WARN" for _msg, level in logs)


