"""dialog_common.py 与 app_utils.norm_text：对话文案匹配（原文不"纠正"）。"""
from src.device import dialog_common
from src.core.app_utils import norm_text


def _item(txt, x=500, y=400, score=0.95):
    return (txt, [x, y, x + 100, y + 30], score)


def test_dialog_text_present_fuzzy_tolerance():
    """文案检测为模糊匹配：抗 OCR 单字误读（设计行为）；无关文案不命中。

    逐字精确匹配（选项文案不"纠正"用字）是选项定位路径的契约
    （_find_fight_option 类 norm+精确子串），与本函数无关。
    """
    items = [_item("幸苦方丈，多亏了您")]
    assert dialog_common._dialog_text_present(items, "幸苦方丈")
    assert dialog_common._dialog_text_present(items, "辛苦方丈")  # 1 字误读容差
    assert not dialog_common._dialog_text_present(items, "道长请留步")


def test_dialog_text_present_joined_line():
    """跨行拆框拼接：文案被 OCR 拆成两行时，全文拼接可命中。"""
    items = [_item("各位少侠"), _item("请留步听我说")]
    assert dialog_common._dialog_text_present(items, "请留步听我说")


def test_norm_dialog_present_ignores_punct():
    items = [_item("我可要走了；你，留步！")]
    assert dialog_common._norm_dialog_present(items, "我可要走了你留步")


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
    """连续 2 轮询命中后点对话框文字行推进（文字行目标优先）。"""
    gate, clicks, frame = _dismiss_env(monkeypatch)
    assert _dismiss(gate, frame, "测试") is False
    assert _dismiss(gate, frame, "测试") is True  # 第 2 轮确认即点（文字行目标）
    assert clicks == [("text", (485, 410))]


def test_story_dismiss_walking_clicks_dialog_text(monkeypatch):
    """行走中改点对话框文字行：点击被对话框消费，不取消自动寻路。

    2026-12-04 实机（名望净化水晶·龙宫）：剧情页行走中左键点文字行，
    对话推进/关闭且坐标连续变化（寻路继续）；同一时刻点选项对话框
    正文（未被消费）会穿透到世界、寻路停止——故无文字行目标时仍不点。
    """
    import numpy as np
    gate, clicks, _ = _dismiss_env(monkeypatch)
    monkeypatch.setattr(dialog_common, "STORY_MOVE_BACKOFF", 0.0)  # 每次都比对
    for i in range(10):
        frame = np.zeros((831, 1378, 3), np.uint8)
        frame[60:90, 45:222] = (i * 10) % 256  # 坐标文字区域逐次变化
        _dismiss(gate, frame)
    assert clicks == [("text", (485, 410))]


def test_story_dismiss_walking_no_text_target_waits(monkeypatch):
    """行走中只读到单行碎片（无法确认正文位置）：不冒险点屏。"""
    import numpy as np
    gate, clicks, _ = _dismiss_env(monkeypatch)
    monkeypatch.setattr(dialog_common, "STORY_MOVE_BACKOFF", 0.0)
    for i in range(6):
        frame = np.zeros((831, 1378, 3), np.uint8)
        frame[60:90, 45:222] = (i * 10) % 256
        assert gate.try_dismiss(None, _STORY[:1], frame, img=frame) is False
    assert clicks == []


def test_story_dismiss_track_grace_clicks_dialog_text(monkeypatch):
    """刚点过任务追踪：起步窗口内也按文字行点屏（点击被对话框消费）。"""
    gate, clicks, frame = _dismiss_env(
        monkeypatch, idle=dialog_common.STORY_MOVE_TRACK_GRACE - 0.5)
    for _ in range(10):
        _dismiss(gate, frame)
    assert clicks == [("text", (485, 410))]


def test_story_dismiss_no_frame_allows_click(monkeypatch):
    """无帧可查（截窗失败/无窗口）按未寻路放行：点文字行推进。"""
    gate, clicks, _ = _dismiss_env(monkeypatch)
    for _ in range(5):
        gate.try_dismiss(None, _STORY, None, img=None)
    assert clicks == [("text", (485, 410))]


def test_story_dismiss_requires_dialog_frame(monkeypatch):
    """无标准对话框边框（商店面板实测 0.653 < 0.79）不点——世界点击
    会误触走位。"""
    gate, clicks, frame = _dismiss_env(monkeypatch, score=0.65)
    for _ in range(3):
        assert gate.try_dismiss(None, _STORY, frame) is False
    assert clicks == []


def test_story_dismiss_skips_green_option(monkeypatch):
    """对话区有整行绿字选项（有待点的对话）不点屏。"""
    from src.device import task_tracker
    gate, clicks, frame = _dismiss_env(monkeypatch,
                                       green=task_tracker.is_green_text)
    # 整行绿字选项：纯绿色文字、无白色正文（实测选项行正文像素≈0）
    _paint_rect(frame, _STORY[0][1], (60, 220, 60), 600)
    for _ in range(3):
        assert gate.try_dismiss(None, _STORY, frame) is False
    assert clicks == []


def test_story_dismiss_inline_green_highlight_not_option(monkeypatch):
    """行内绿色高亮（物品名链接混排白色正文）不算选项，剧情对话照常点屏。

    2026-11-15 实机：魔王重聚牛魔王交付传音石台词「来，就是这块传音石，
    少侠拿好，用它能找到魔王护卫的位置……」整行含「传音石」「魔王护卫」
    两个绿字链接。旧判定「任一行有绿字即视为选项对话」令点屏兜底永不
    触发，mowangchongju 又因对话框在场拒绝使用传音石 → 任务卡死。
    """
    from src.device import task_tracker
    gate, clicks, frame = _dismiss_env(monkeypatch,
                                       green=task_tracker.is_green_text)
    # 高亮行：绿色链接字 + 大量白色正文同处一个 OCR 行（实测 绿 400 /
    # 正文 1368）；第二行为纯白叙述
    _paint_rect(frame, _STORY[0][1], (60, 220, 60), 200)
    _paint_rect(frame, _STORY[0][1], (255, 255, 255), 900, start=300)
    _paint_rect(frame, _STORY[1][1], (255, 255, 255), 900)
    assert _dismiss(gate, frame) is False
    assert _dismiss(gate, frame) is True
    assert clicks == [("text", (485, 410))]


def test_story_dismiss_skips_known_text(monkeypatch):
    """已知对话文案（选项未渲染时）只等待，不当剧情对话点屏。"""
    gate, clicks, frame = _dismiss_env(monkeypatch, known=("有人骗走了我的",))
    for _ in range(3):
        assert gate.try_dismiss(None, _STORY, frame) is False
    assert clicks == []


def test_story_dismiss_known_name_label_above_box_not_blocking(monkeypatch):
    """面板上方的 NPC 名字标签不算「已知对话」：剧情对话照常点屏推进。

    2026-12-05 实机可乐可口（千古一题凤姑娘）：名字标签「凤姑娘」命中
    共用选项表的「凤姑娘」（玄枢轶闻），旧实现把整段剧情对话当成
    「选项未渲染的已知对话」永久拒点——对话框模板命中（0.989）却 1 分钟
    无任何动作。已知对话表只查对话框文字区（框内），名字标签/世界浮字
    不参与。
    """
    gate, clicks, frame = _dismiss_env(monkeypatch, known=("凤姑娘",))
    items = [
        ("凤姑娘", [463, 347, 523, 372], 0.98),       # 名字标签（框外）
        ("堂堂三界，还有人比我懂得更多的吗？", [435, 381, 939, 402], 0.99),
        ("端坐的翰林学士也解不开！", [435, 398, 613, 418], 0.99),
    ]
    assert gate.try_dismiss(None, items, frame, img=frame) is False
    assert gate.try_dismiss(None, items, frame, img=frame) is True
    assert clicks == [("text", (687, 391))]


def test_story_dismiss_allow_dismiss_veto(monkeypatch):
    """allow_dismiss 回调整体抑制（如五环给与面板预期窗口）。"""
    gate, clicks, frame = _dismiss_env(monkeypatch, allow=lambda: False)
    for _ in range(3):
        assert gate.try_dismiss(None, _STORY, frame) is False
    assert clicks == []


def test_story_dismiss_page_changed_clicks_without_two_poll_confirm(monkeypatch):
    """点屏后对话框文字区已变化（新一页）：跳过 2 轮确认直接点下一页。

    2026-11-28 300环实测（白晶晶多页对话 21:40:52→21:40:59 每页 ~7s）：
    快速翻页被打断后正常链每页要重新等 2 轮确认。换页本身证明上次点击
    已被对话框消费，可直接点；同页不变仍保持 2 轮确认（渲染过渡兜底）。
    """
    gate, clicks, frame = _dismiss_env(monkeypatch)
    monkeypatch.setattr(dialog_common.time, "sleep", lambda s: None)
    assert _dismiss(gate, frame) is False        # 首屏第 1 轮
    assert _dismiss(gate, frame) is True         # 第 2 轮确认后点击
    assert clicks == [("text", (485, 410))]
    # 同页不变：仍需 2 轮确认（间隔按测试时钟归零）
    gate.last_click_at = 0.0
    assert _dismiss(gate, frame) is False
    gate.last_click_at = 0.0
    assert _dismiss(gate, frame) is True
    assert clicks == [("text", (485, 410))] * 2
    # 换页（文字区像素变化）：单轮直接点击
    gate.last_click_at = 0.0
    l, t, r, b = dialog_common.DIALOG_BOX_REGION
    frame[t:b, l:r] = 200
    assert _dismiss(gate, frame) is True
    assert clicks == [("text", (485, 410))] * 3


def test_fast_advance_waits_out_walking_then_clicks(monkeypatch):
    """换页后判「移动」：快速翻页内等待复核放行，继续点下一页。

    2026-11-28 300环实测：白晶晶多页对话每页 ~7s，卡在换页后背景动画
    误判寻路直接 break 回正常链（再等 3s 坐标复核 + 2 轮确认）。现在
    误判期间在快速翻页内等待（quick_verify ~1.2s 放行），真寻路才交回。
    """
    import numpy as np
    clicks = []
    score = {"v": 0.99}
    frames = {"f": None}

    class _Win:
        def capture(self, force_activate=False):
            return frames["f"]

    def _click(win, times=1, prefix="", settle=0.3):
        clicks.append(times)
        score["v"] = 0.5  # 点击后对话框关闭（末页）

    monkeypatch.setattr(dialog_common, "dialog_frame_score",
                        lambda img: score["v"])
    monkeypatch.setattr(dialog_common, "_click_screen_center", _click)
    monkeypatch.setattr(dialog_common, "log", lambda *a, **k: None)
    monkeypatch.setattr(dialog_common.time, "sleep", lambda s: None)
    old = np.zeros((831, 1378, 3), np.uint8)
    new = old.copy()
    l, t, r, _b = dialog_common.DIALOG_BOX_REGION  # 换页像素落在面板文字区内
    new[t + 20:t + 30, l + 20:r - 20] = 120
    frames["f"] = new
    gate = dialog_common.StoryDialogDismisser()
    walks = iter([True, True, False])  # 两次误判「移动」后坐标复核放行
    monkeypatch.setattr(gate, "_walking",
                        lambda win, img=None, quick_verify=False, page=False:
                        next(walks))
    assert gate._fast_advance(_Win(), prefix="测试", img=old) == 1
    assert clicks == [1]


def test_fast_advance_walking_wait_has_cap(monkeypatch):
    """持续判「移动」（真寻路）：等满 STORY_FAST_WALK_WAIT 后放弃点屏。"""
    import numpy as np
    clicks = []
    score = {"v": 0.99}
    new = np.zeros((831, 1378, 3), np.uint8)
    old = new.copy()
    l, t, r, _b = dialog_common.DIALOG_BOX_REGION  # 换页像素落在面板文字区内
    new[t + 20:t + 30, l + 20:r - 20] = 120

    class _Win:
        def capture(self, force_activate=False):
            return new

    monkeypatch.setattr(dialog_common, "dialog_frame_score",
                        lambda img: score["v"])
    monkeypatch.setattr(dialog_common, "_click_screen_center",
                        lambda win, times=1, prefix="", settle=0.3:
                        clicks.append(times))
    monkeypatch.setattr(dialog_common, "log", lambda *a, **k: None)
    monkeypatch.setattr(dialog_common.time, "sleep", lambda s: None)
    monkeypatch.setattr(dialog_common, "STORY_FAST_WALK_WAIT", 0.0)
    gate = dialog_common.StoryDialogDismisser()
    monkeypatch.setattr(gate, "_walking", lambda *a, **k: True)
    assert gate._fast_advance(_Win(), prefix="测试", img=old) == 0
    assert clicks == []


def test_walking_quick_verify_needs_two_reads_but_skips_3s_wait(monkeypatch):
    """quick_verify：首次判移动即读坐标（不熬 3s），两次一致才放行。"""
    import time as _time
    from src.device import dialog_common as dc
    d = dc.StoryDialogDismisser()
    monkeypatch.setattr(d._walk._move, "walking", lambda *a, **k: True)
    reads = iter([("五庄观", 7, 31), ("五庄观", 7, 31)])
    called = []
    monkeypatch.setattr(dc.game_map, "read_map_position",
                        lambda win, img=None: called.append(1) or next(reads))
    d._walk._moving_since = _time.time()  # 刚判移动：正常路径此时不 OCR
    assert d._walking(None, quick_verify=True) is True   # 首次读数仅作基线
    assert called == [1]
    d._walk._verify_at = 0.0                              # 模拟已过刷新周期
    assert d._walking(None, quick_verify=True) is False  # 两次一致 → 站定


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


def test_click_screen_center_nonstandard_dialog_keeps_fixed_clicks(monkeypatch):
    """非标准对话框（模板不在场）保持旧的固定连点行为。"""
    clicks = []
    monkeypatch.setattr(dialog_common, "dialog_frame_score", lambda img: 0.6)
    monkeypatch.setattr(dialog_common, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(dialog_common, "move_away", lambda win: None)
    monkeypatch.setattr(dialog_common, "log", lambda msg, level="INFO": None)
    monkeypatch.setattr(dialog_common.time, "sleep", lambda s: None)
    dialog_common._click_screen_center(_FakeWin(), times=4, prefix="测试")
    assert len(clicks) == 4


def test_click_screen_center_single_click_no_capture(monkeypatch):
    """单次点击不做模板复检（无多余点击，零额外截窗开销）。"""
    calls = []

    class _Win:
        def capture(self, force_activate=False):
            calls.append(force_activate)
            return "frame"

    monkeypatch.setattr(dialog_common, "dialog_frame_score",
                        lambda img: (_ for _ in ()).throw(AssertionError))
    monkeypatch.setattr(dialog_common, "human_click", lambda win, x, y: None)
    monkeypatch.setattr(dialog_common, "move_away", lambda win: None)
    monkeypatch.setattr(dialog_common, "log", lambda msg, level="INFO": None)
    monkeypatch.setattr(dialog_common.time, "sleep", lambda s: None)
    dialog_common._click_screen_center(_Win(), times=1, prefix="测试")
    assert calls == []


# ---- MoveWatch：人物移动直接信号（任务消失确认共用，2026-11-12） ----
def test_move_watch_static_then_standing(monkeypatch):
    """位置区像素不变：首帧建基线（按移动），连续不变后判站定。"""
    import numpy as np
    monkeypatch.setattr(dialog_common.app_utils,
                        "track_walk_idle_seconds", lambda: 1e9)
    frame = np.zeros((831, 1378, 3), np.uint8)
    watch = dialog_common.MoveWatch()
    assert watch.walking(None, frame) is True   # 首帧无基线：偏移动
    assert watch.walking(None, frame) is False  # 连续不变=站定


def test_move_watch_moving_detected(monkeypatch):
    """位置区像素变化 → 移动（阈值 0.3，站立 ≤0.26 / 行走 ≥0.50 标定）。"""
    import numpy as np
    monkeypatch.setattr(dialog_common.app_utils,
                        "track_walk_idle_seconds", lambda: 1e9)
    monkeypatch.setattr(dialog_common, "STORY_MOVE_BACKOFF", 0.0)
    watch = dialog_common.MoveWatch()
    frame = np.zeros((831, 1378, 3), np.uint8)
    assert watch.walking(None, frame) is True
    frame2 = np.zeros_like(frame)
    frame2[60:90, 45:222] = 200  # 地图位置文字区域变化（坐标刷新）
    assert watch.walking(None, frame2) is True


def test_move_watch_unknown_without_frame(monkeypatch):
    """无帧可查返回 None（调用方自定默认方向，本类不猜测）。"""
    monkeypatch.setattr(dialog_common.app_utils,
                        "track_walk_idle_seconds", lambda: 1e9)
    watch = dialog_common.MoveWatch()
    assert watch.walking(None, None) is None


# ---- PositionStillness：寻路停滞看门狗的逐轮静止计时（2026-11-13 徐卿卿腿） ----

def test_position_stillness_accumulates_and_move_resets():
    """位置区不变累计静止秒数；位置文字变化（移动）归零重计。"""
    import numpy as np
    watch = dialog_common.PositionStillness()
    frame = np.zeros((831, 1378, 3), np.uint8)
    assert watch.seconds(frame, now=100.0) == 0.0  # 首帧建基线
    assert watch.seconds(frame, now=101.5) == 1.5  # 连续静止：累计
    moved = frame.copy()
    moved[60:90, 45:222] = 200                     # 地图位置文字区域变化
    assert watch.seconds(moved, now=103.0) == 0.0  # 检测到移动：归零
    assert watch.seconds(moved, now=104.0) == 1.0  # 之后继续累计


def test_position_stillness_reset_and_no_frame():
    """reset()/无帧可查：归零并清基线（下帧从 0 重新累计）。"""
    import numpy as np
    watch = dialog_common.PositionStillness()
    frame = np.zeros((831, 1378, 3), np.uint8)
    watch.seconds(frame, now=1.0)
    assert watch.seconds(frame, now=2.0) == 1.0
    watch.reset()
    assert watch.seconds(frame, now=3.0) == 0.0
    assert watch.seconds(None, now=4.0) == 0.0     # 无帧：归零并清基线
    assert watch.seconds(frame, now=5.0) == 0.0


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


def test_green_option_row_full_green_still_option():
    """整行绿字（无白色正文）仍是选项行——防本次修改放宽选项保护。"""
    import numpy as np
    frame = np.zeros((100, 200, 3), np.uint8)
    rect = [20, 50, 123, 72]
    for x0 in range(2, 100, 16):
        _glyph_blocks(frame, rect, [(x0, min(x0 + 8, 103))], (0, 255, 0))
    items = [("是武尊神遣我过来帮忙的。", rect, 0.95)]
    assert dialog_common.green_option_row_present(frame, items) is True


# ---- 寻路判定背景动画误判兜底：坐标 OCR 复核（2026-11-17 五庄观实机）----

def test_walking_false_positive_verified_by_position(monkeypatch):
    """像素判移动持续 3s 后，两次坐标 OCR 一致 → 按站定放行点屏。

    位置文字区是半透明标签条，背后世界动画让像素差分持续超阈值——
    2026-11-17 五庄观实机对话在场连续 3 分钟「寻路中」，任务空转到
    follow 超时（结束后自愈）。坐标 OCR 两次一致 = 人物实际站定。
    """
    import time as _time
    from src.device import dialog_common as dc
    d = dc.StoryDialogDismisser()
    monkeypatch.setattr(d._walk._move, "walking", lambda *a, **k: True)
    monkeypatch.setattr(dc.game_map, "read_map_position",
                        lambda win, img=None: ("五庄观", 7, 31))
    d._walk._moving_since = _time.time() - dc.STORY_MOVE_VERIFY_AFTER - 1
    d._walk._verify_at = 0.0
    d._walk._verify_pos = ("五庄观", 7, 31)
    assert d._walking(None) is False  # 坐标一致 → 站定放行
    # 记录本会话站定坐标：快速翻页逐页复查的单次读数基准
    assert d._walk._standing_pos == ("五庄观", 7, 31)


def test_walking_page_single_read_after_confirmed_standing(monkeypatch):
    """快速翻页逐页复查：已确认站定坐标后单次读数命中即放行。

    2026-12-03 300环实测：背景动画每页都误判「移动」，旧实现每页
    重走两次读数 + 1.2s 间隔，页均 2~3s（15:45:36→38→41 三页 6s）。
    逐页复查只需一次坐标 OCR 命中本会话已确认的站定坐标。
    """
    from src.device import dialog_common as dc
    d = dc.StoryDialogDismisser()
    monkeypatch.setattr(d._walk._move, "walking", lambda *a, **k: True)
    reads = []
    monkeypatch.setattr(dc.game_map, "read_map_position",
                        lambda win, img=None:
                        reads.append(1) or ("五庄观", 7, 31))
    d._walk._standing_pos = ("五庄观", 7, 31)
    d._walk._verify_at = 0.0
    assert d._walk.walking_page(None) is False
    assert len(reads) == 1  # 单次读数即放行（不等第二次 1.2s 读数）


def test_walking_page_position_change_reverts_to_strict(monkeypatch):
    """逐页复查读到不同坐标：作废站定基准并按移动处理（真寻路不误放行）。"""
    from src.device import dialog_common as dc
    d = dc.StoryDialogDismisser()
    monkeypatch.setattr(d._walk._move, "walking", lambda *a, **k: True)
    monkeypatch.setattr(dc.game_map, "read_map_position",
                        lambda win, img=None: ("五庄观", 9, 31))
    d._walk._standing_pos = ("五庄观", 7, 31)
    d._walk._verify_at = 0.0
    assert d._walk.walking_page(None) is True
    assert d._walk._standing_pos is None


def test_walking_still_true_when_position_changes(monkeypatch):
    """坐标 OCR 与上次不同 → 仍按移动处理（真寻路不误放行）。"""
    import time as _time
    from src.device import dialog_common as dc
    d = dc.StoryDialogDismisser()
    monkeypatch.setattr(d._walk._move, "walking", lambda *a, **k: True)
    monkeypatch.setattr(dc.game_map, "read_map_position",
                        lambda win, img=None: ("五庄观", 8, 31))
    d._walk._moving_since = _time.time() - dc.STORY_MOVE_VERIFY_AFTER - 1
    d._walk._verify_at = 0.0
    d._walk._verify_pos = ("五庄观", 7, 31)
    assert d._walking(None) is True


def test_walking_verify_not_run_early(monkeypatch):
    """像素判移动未满 3s：不付坐标 OCR，直接按移动处理。"""
    import time as _time
    from src.device import dialog_common as dc
    d = dc.StoryDialogDismisser()
    monkeypatch.setattr(d._walk._move, "walking", lambda *a, **k: True)
    called = []
    monkeypatch.setattr(dc.game_map, "read_map_position",
                        lambda win, img=None: called.append(1) or None)
    d._walk._moving_since = _time.time() - 1.0
    assert d._walking(None) is True
    assert called == []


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


def test_dialog_frame_score_npc_corner_template_hits():
    """模板2 在条带内命中即放行（亮背景半透明对话盒场景，原模板 0.766）。"""
    frame = _pasted(dialog_common.DIALOG_FRAME_ICON2)
    score = dialog_common.dialog_frame_score(frame)
    assert score >= dialog_common.DIALOG_FRAME_THRESHOLD
    assert score > 0.99


def test_dialog_frame_score_original_template_unchanged():
    """原模板路径不受影响：模板1 命中照常返回模板1 分数。"""
    frame = _pasted(dialog_common.DIALOG_FRAME_ICON, seed=11)
    score = dialog_common.dialog_frame_score(frame)
    assert score >= dialog_common.DIALOG_FRAME_THRESHOLD
    assert score > 0.99


def test_dialog_frame_score_no_dialog_frame_stays_low():
    """无可匹配模板的噪声帧：两模板都不命中，门控保持关闭。"""
    from tests.conftest import make_bgr_frame
    score = dialog_common.dialog_frame_score(make_bgr_frame(seed=3))
    assert score < dialog_common.DIALOG_FRAME_THRESHOLD


# ---- 剧情对话快速翻页：纯像素绿字选项行判据（2026-11-27） ----

def _dialog_box_frame():
    """空白对话框文字区帧（DIALOG_BOX_REGION 内画内容）。"""
    import numpy as np
    frame = np.zeros((831, 1378, 3), np.uint8)
    l, t, r, b = dialog_common.DIALOG_BOX_REGION
    frame[t:b, l:r] = (40, 40, 40)  # 暗色对话框底
    return frame


def test_green_option_row_px_detects_full_green_line():
    """整行绿字（选项行）：判为选项行 → 快速翻页必须停。"""
    frame = _dialog_box_frame()
    l, t, _r, _b = dialog_common.DIALOG_BOX_REGION
    # 一行连续绿字：绿像素占满该行文字列，无白色正文
    frame[t + 60:t + 78, l + 15:l + 300] = (20, 210, 20)  # BGR 绿
    assert dialog_common.green_option_row_present_px(frame)
    # 下一行白字正文（与选项行间留空行）
    frame[t + 90:t + 108, l + 15:l + 400] = (230, 230, 230)
    assert dialog_common.green_option_row_present_px(frame)


def test_green_option_row_px_rejects_inline_green_link():
    """行内绿字链接（白正文 + 少量绿字）不算选项行 → 快速翻页放行。"""
    frame = _dialog_box_frame()
    l, t, _r, _b = dialog_common.DIALOG_BOX_REGION
    # 白字正文行中嵌一小段绿字（物品链接）
    frame[t + 60:t + 78, l + 15:l + 380] = (230, 230, 230)
    frame[t + 60:t + 78, l + 120:l + 200] = (20, 210, 20)
    assert not dialog_common.green_option_row_present_px(frame)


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


def test_clean_task_leftovers_battle_skips_untouched(monkeypatch):
    """战斗中自清理整段跳过：不跑任务钩子、不点屏（战斗线程在操作）。"""
    win, _ = _clean_env(monkeypatch, in_battle=True)
    called = []
    ok, info = dialog_common.clean_task_leftovers(
        win, prefix="客栈",
        extra_cleaners=[("奇遇", lambda w: called.append(w) or True)])
    assert ok is False and "战斗" in info
    assert called == []


def test_clean_task_leftovers_off_leader_tab_skips(monkeypatch):
    """组号模式屏幕不是队长 Tab（pass 中/手动切走）：不点击队员画面。"""
    win, _ = _clean_env(monkeypatch)
    from src.device import tab_group
    monkeypatch.setattr(tab_group, "on_leader_screen", lambda w: False)
    called = []
    ok, info = dialog_common.clean_task_leftovers(
        win, prefix="修罗",
        extra_cleaners=[("面板", lambda w: called.append(w) or True)])
    assert ok is False and "队长 Tab" in info
    assert called == []


def test_clean_task_leftovers_extra_cleaner_then_quiet(monkeypatch):
    """任务专属钩子报告残留 → 计入清理结果；连续干净帧后才判定完成。"""
    win, _ = _clean_env(monkeypatch)
    state = {"n": 0}

    def cleaner(_win):
        state["n"] += 1
        return state["n"] == 1  # 首轮检测到并处理，之后无残留

    ok, info = dialog_common.clean_task_leftovers(
        win, prefix="客栈", extra_cleaners=[("奇遇弹窗", cleaner)])
    assert ok is True
    assert "奇遇弹窗" in info
    assert state["n"] >= 2  # 处理后又复查，未凭单帧宣告干净


def test_clean_task_leftovers_standard_dialog_dismissed(monkeypatch):
    """标准对话框模板命中 → 交 StoryDialogDismisser 点屏推进。"""
    win, _ = _clean_env(monkeypatch)
    scores = [0.99, 0.0, 0.0]
    monkeypatch.setattr(dialog_common, "dialog_frame_score",
                        lambda img: scores.pop(0) if scores else 0.0)
    monkeypatch.setattr(dialog_common.game_map, "ocr_regions",
                        lambda img, regions: ([], img))
    monkeypatch.setattr(dialog_common, "green_option_row_present",
                        lambda img_np, rows: False)
    calls = []

    class _Dismisser:
        def try_dismiss(self, win, items, img_np, prefix="", img=None):
            calls.append(prefix)
            return True

    monkeypatch.setattr(dialog_common, "StoryDialogDismisser", _Dismisser)
    ok, info = dialog_common.clean_task_leftovers(win, prefix="客栈")
    assert ok is True and "对话框" in info
    assert calls == ["客栈"]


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


# ---- 点屏目标限定对话框面板内（2026-12-05 双窗口行走中误点实机） ----

def test_dialog_click_target_ignores_float_text_outside_panel():
    """框外世界浮字（玩家/NPC 名字）不得作为点击目标。

    2026-12-05 双窗口实机：行走中对话区 OCR 读到面板上方的玩家名/NPC
    名浮字（y≈346-372），旧实现按「最宽行」选中它点击 → 落点在对话框
    外、穿透世界取消自动寻路。候选行中心必须在 DIALOG_BOX_REGION 内。
    """
    l, t, _r, _b = dialog_common.DIALOG_BOX_REGION
    items = [
        # 面板上方的长名字浮字（更宽）：框外，不参与
        ("有情有义星想本成", [430, 340, 830, 370], 0.99),
        ("短对话行", [l + 10, t + 20, l + 90, t + 40], 0.99),
        ("第二条对话行", [l + 10, t + 45, l + 170, t + 65], 0.99),
    ]
    pt, txt = dialog_common._dialog_text_click_target(items)
    assert txt == "第二条对话行"
    assert pt == (l + 90, t + 55)


def test_dialog_click_target_excludes_xp_float_text():
    """「获得 xx 经验」瞬时飘字不参与点屏目标（内容兜底）。"""
    l, t, _r, _b = dialog_common.DIALOG_BOX_REGION
    items = [
        ("您获得了125000经验", [l + 10, t + 20, l + 400, t + 40], 0.99),
        ("对话正文行", [l + 10, t + 50, l + 200, t + 70], 0.99),
        ("另一条正文", [l + 10, t + 80, l + 180, t + 100], 0.99),
    ]
    assert dialog_common._is_transient_float_line("您获得了125000经验")
    assert dialog_common._is_transient_float_line("你得到120点经验")
    assert dialog_common._is_transient_float_line(
        "恭喜你，你的召唤兽小骨头得到了1500点经验")
    # OCR 漏读「得到」但保留「恭喜」的召唤兽经验飘字同样排除
    assert dialog_common._is_transient_float_line(
        "恭喜你你的召唤兽小骨头提升了不少经验")
    assert not dialog_common._is_transient_float_line("这位老者很有经验")
    _pt, txt = dialog_common._dialog_text_click_target(items)
    assert txt == "对话正文行"


def test_dialog_click_target_excludes_contribution_float_text():
    """「您的师门贡献增加了xx点」奖励飘字不参与点屏目标（2026-12-14 实报）。

    飘字透过半透明对话框面板被对话区 OCR 读到，且通常是最宽行；旧
    内容过滤只认「经验」→ 被当剧情正文点击（12-08 起日志累计 52 次）。
    """
    l, t, _r, _b = dialog_common.DIALOG_BOX_REGION
    items = [
        ("您的师门贡献增加了232222点", [l + 10, t + 20, l + 400, t + 40], 0.99),
        ("对话正文行", [l + 10, t + 50, l + 200, t + 70], 0.99),
        ("另一条正文", [l + 10, t + 80, l + 180, t + 100], 0.99),
    ]
    assert dialog_common._is_transient_float_line("您的师门贡献增加了232222点")
    # OCR 把「点经验」拆到第二行时，首行片段（无「经验」）同样排除
    # （2026-12-09 日志 14 次召唤兽经验飘字被点击）
    assert dialog_common._is_transient_float_line(
        "恭喜你！你的召唤兽吉祥果得到了24246")
    # 合法剧情/选项文案（含「贡献」但无增加/获得/得到）不误伤
    assert not dialog_common._is_transient_float_line(
        "我们也可以为服务器的比武大会贡献力量，放心吧。")
    _pt, txt = dialog_common._dialog_text_click_target(items)
    assert txt == "对话正文行"


def test_story_dismiss_walking_no_click_when_only_outside_text(monkeypatch):
    """行走中且框内无文字行（只有框外浮字）：不点屏、不取消寻路。"""
    gate, clicks, frame = _dismiss_env(monkeypatch)
    monkeypatch.setattr(gate, "_walking", lambda *a, **k: True)
    items = [("长相思", [450, 346, 523, 372], 0.99)]  # 面板上方玩家名浮字
    assert gate.try_dismiss(None, items, frame, img=frame) is False
    assert gate.try_dismiss(None, items, frame, img=frame) is False
    assert clicks == []


def test_fast_advance_transient_overlay_not_clicked(monkeypatch):
    """稳定后回到原页（瞬时飘字造成的假换页）：不点屏、继续等真换页。

    2026-12-05 用户实报：带标准对话框时出现「获得 xx 经验」飘字，自动
    消失前被当成换页 → 多点一次。快速翻页等稳定帧后与上一页快照比对，
    回到原页即视为瞬时浮层。
    """
    import numpy as np
    clicks = []
    l, t, r, _b = dialog_common.DIALOG_BOX_REGION
    old = np.zeros((831, 1378, 3), np.uint8)
    changed = old.copy()
    changed[t + 20:t + 30, l + 20:r - 20] = 120  # 瞬时浮层帧
    seq = [changed, old, old]  # 循环首帧变化 → 等稳定后回到原页

    class _Win:
        def capture(self, force_activate=False):
            return seq.pop(0) if seq else old

    monkeypatch.setattr(dialog_common, "dialog_frame_score",
                        lambda img: 0.99)
    monkeypatch.setattr(dialog_common, "_click_screen_center",
                        lambda win, times=1, prefix="", settle=0.3:
                        clicks.append(times))
    monkeypatch.setattr(dialog_common.time, "sleep", lambda s: None)
    monkeypatch.setattr(dialog_common, "STORY_FAST_PAGE_TIMEOUT", 0.0)
    monkeypatch.setattr(dialog_common, "log", lambda *a, **k: None)
    gate = dialog_common.StoryDialogDismisser()
    monkeypatch.setattr(gate, "_walking", lambda *a, **k: False)
    assert gate._fast_advance(_Win(), prefix="测试", img=old) == 0
    assert clicks == []


def test_click_green_option_filters_txwz_decoy(monkeypatch):
    """天下无贼诱饵选项「天下无贼，只是一个梦。」永不参与候选。

    2026-12-09 用户实机：渔村村长入口选项是裸「天下无贼」，与诱饵行
    互为子串——子串直配会同时命中诱饵，误点诱饵只走一段剧情、不进
    任务，白跑一轮。排除表与「放弃」同层（click_green_option_safe）。
    """
    seen = {}
    monkeypatch.setattr(
        dialog_common, "_click_green_option_once",
        lambda win, items, img_np, text, prefix="":
        seen.update(items=items, text=text) or True)
    items = [_item("天下无贼，只是一个梦。", 500, 450),
             _item("天下无贼", 450, 420)]
    assert dialog_common.click_green_option_safe(
        None, items, None, "天下无贼")
    assert [t for t, _r, _s in seen["items"]] == ["天下无贼"]
    assert seen["text"] == "天下无贼"
