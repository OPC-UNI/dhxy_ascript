"""xuanshu.py：任务签名相似判定（follow 轮询防抖核心）、
任务消失弹窗守卫（2026-10-31 客栈奇遇弹窗遗留教训）与
钓鱼小游戏接入（2026-11-10，复用客栈破除封印闭环）。"""
import time
from pathlib import Path

from PIL import Image

from src.device import dialog_common
from src.tasks import xuanshu
from src.minigames import chuyijuebao
from src.workflows import follow as engine


def test_signatures_similar_identical():
    assert engine._signatures_similar("常规玩法|前往龙窟五层消灭修罗",
                                       "常规玩法|前往龙窟五层消灭修罗")


def test_signatures_similar_ocr_jitter():
    """1~2 字符 OCR 抖动（标点/单字误读）视为同一状态。"""
    a = "常规玩法|前往龙窟五层消灭修罗"
    b = "常规玩法|前往龙窟五层消灭修罹"  # 单字误读
    assert engine._signatures_similar(a, b)


def test_signatures_similar_different():
    """目标文案整体不同（仅共享标题前缀）→ 视为任务状态变化。"""
    a = "常规玩法|前往龙窟五层消灭修罗"
    b = "常规玩法|任务已完成返回领取奖励"
    assert not engine._signatures_similar(a, b)


class _GuardWin:
    def __init__(self, img=Image.new("RGB", (60, 60))):
        self.img = img

    def capture(self, force_activate=False):
        return self.img


def test_task_gone_dialog_guard_no_handler():
    assert engine._task_gone_dialog_guard(_GuardWin(), None) is False


def test_task_gone_dialog_guard_battle_frame_skips(monkeypatch):
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: True)
    ocr_calls = []
    monkeypatch.setattr(xuanshu.game_map, "ocr_region",
                        lambda *a, **k: ocr_calls.append(1) or ([], None))
    assert engine._task_gone_dialog_guard(_GuardWin(), lambda *a: True) \
        is False
    assert ocr_calls == []


def test_task_gone_dialog_guard_handled(monkeypatch):
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(xuanshu.game_map, "ocr_region",
                        lambda img, region: ([("我知道了", (650, 500, 720, 530), 1.0)], None))
    assert engine._task_gone_dialog_guard(
        _GuardWin(), lambda win, items, img_np: True) is True


def test_task_gone_dialog_guard_not_handled(monkeypatch):
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(xuanshu.game_map, "ocr_region",
                        lambda img, region: ([], None))
    assert engine._task_gone_dialog_guard(
        _GuardWin(), lambda win, items, img_np: False) is False


def test_task_gone_dialog_guard_extras_raise_swallowed(monkeypatch):
    # 业务异常吞掉放行（与 _confirm_guard_dialog 同约定）
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(xuanshu.game_map, "ocr_region",
                        lambda img, region: ([("x", (400, 300, 500, 320), 1.0)], None))

    def _raise(*a, **k):
        raise RuntimeError("business")

    assert engine._task_gone_dialog_guard(_GuardWin(), _raise) is False


# ---- 红色杂气团块检测（打包版用户反馈「杂气多时点不完」的修复：超面积团块拆分） ----
def _qi_region(w=900, h=585):
    """QI_REGION 尺寸的黑色 RGB 帧（BGR 全 0）。"""
    import numpy as np
    return np.zeros((h, w, 3), np.uint8)


def _red_dot(f, cx, cy, r):
    """在区域帧上画红色实心圆（RGB 帧 → R=220,G=30,B=30）。"""
    import cv2
    cv2.circle(f, (int(cx), int(cy)), int(r), (220, 30, 30), -1)


def test_find_red_qi_merged_clump_split():
    """3 个杂气重叠连通成超面积团块 → 拆分成多个点击目标（打包版用户
    反馈「杂气多时点不完」的根因场景：合并团块被面积上限整体过滤）。"""
    f = _qi_region()
    for cx, cy in ((300, 200), (330, 215), (360, 200)):  # 相邻 34px，r18 必连通
        _red_dot(f, cx, cy, 18)
    clusters, oversized = chuyijuebao._find_red_qi_clusters(f)
    assert oversized == 1  # 三个圆连成一个超面积团块
    assert len(clusters) >= 3
    assert all(c[7] for c in clusters)  # 全部为拆分目标
    # 各峰落在三个圆心附近（±6px，返回窗口相对坐标，先回换算区域坐标）
    centers = sorted((c[0] - chuyijuebao.QI_REGION[0], c[1] - chuyijuebao.QI_REGION[1])
                     for c in clusters)
    assert centers[0][0] < 310 and centers[0][0] > 290
    assert centers[-1][0] > 350 and centers[-1][0] < 370


def test_find_red_qi_single_clusters_unchanged():
    """分散的单个杂气（面积区间内）→ 保持原质心单目标行为。"""
    f = _qi_region()
    _red_dot(f, 200, 150, 15)
    _red_dot(f, 500, 300, 15)
    clusters, oversized = chuyijuebao._find_red_qi_clusters(f)
    assert oversized == 0
    assert len(clusters) == 2
    assert all(not c[7] for c in clusters)


def test_find_red_qi_oversized_single_peak_clicked():
    """单个超大杂气（面积>2500 但≤10000）→ 单峰仍点击（大号单杂气）。"""
    f = _qi_region()
    _red_dot(f, 400, 300, 32)  # 面积 π*32²≈3217 > 2500
    clusters, oversized = chuyijuebao._find_red_qi_clusters(f)
    assert oversized == 1
    assert len(clusters) == 1
    assert clusters[0][7]
    assert abs(clusters[0][0] - chuyijuebao.QI_REGION[0] - 400) <= 3
    assert abs(clusters[0][1] - chuyijuebao.QI_REGION[1] - 300) <= 3


def test_find_red_qi_giant_blob_skipped():
    """超大面积单峰（>QI_SPLIT_MAX_AREA）→ 视为大块静态红物不点击。"""
    f = _qi_region()
    _red_dot(f, 400, 300, 70)  # 面积 π*70²≈15394 > 10000
    clusters, oversized = chuyijuebao._find_red_qi_clusters(f)
    assert oversized == 1
    assert clusters == []


def test_find_red_qi_noise_filtered():
    """面积低于 QI_AREA_MIN 的小红点 → 过滤（红色文字等噪点）。"""
    f = _qi_region()
    _red_dot(f, 100, 100, 5)  # 面积 ≈78 < 250
    clusters, oversized = chuyijuebao._find_red_qi_clusters(f)
    assert clusters == [] and oversized == 0


def test_observe_click_effects_static_object_confirmed_then_blacklisted():
    """静态红物：点击后窗口红像素不变 → 确认无效；同位置第二次点击拉黑。"""
    f = _qi_region()
    _red_dot(f, 400, 300, 15)
    pending = {(chuyijuebao.QI_REGION[0] + 400, chuyijuebao.QI_REGION[1] + 300):
               (700, 0.0, 1, False)}  # 点击时窗口红像素数 700
    chuyijuebao._observe_click_effects(pending, f, now=chuyijuebao.QI_NOEFFECT_DELAY + 0.1)
    assert pending[(chuyijuebao.QI_REGION[0] + 400, chuyijuebao.QI_REGION[1] + 300)][3] is True


def test_observe_click_effects_effective_click_cleared():
    """有效点击：杂气被消除后窗口红像素明显减少 → 观察记录清除。"""
    f = _qi_region()  # 全黑：点击后杂气已消失
    pos = (chuyijuebao.QI_REGION[0] + 400, chuyijuebao.QI_REGION[1] + 300)
    pending = {pos: (700, 0.0, 1, False)}
    chuyijuebao._observe_click_effects(pending, f, now=chuyijuebao.QI_NOEFFECT_DELAY + 0.1)
    assert pos not in pending


# ---- 锄遗聚宝批量极速连点（杂气走到石头即消失：吞吐优先） ----
def _fake_find_template_always_present():
    """start 检查（第 1 次调用）返回 None（无开始按钮），主图检查恒在。"""
    n = {"n": 0}
    def _find(*a, **k):
        n["n"] += 1
        return None if n["n"] == 1 else (1, 1)
    return _find


def test_play_chuyijuebao_batch_clicks_all_targets(monkeypatch):
    """同帧 3 个独立杂气 → 批量极速连点一轮点完全部（rapid_click 3 次）。"""
    import numpy as np
    clicks = []
    f = _qi_region()
    for cx, cy in ((300, 200), (500, 200), (700, 200)):
        _red_dot(f, cx, cy, 15)
    monkeypatch.setattr(chuyijuebao, "close_scene_panels", lambda *a, **k: None)
    monkeypatch.setattr(chuyijuebao.clear_screen, "ensure_activity_closed",
                        lambda win: (True, "测试：跳过活动侧栏收起"))
    monkeypatch.setattr(chuyijuebao.game_map, "find_template",
                        _fake_find_template_always_present())
    monkeypatch.setattr(chuyijuebao, "_capture_qi_region", lambda win: f)
    monkeypatch.setattr(chuyijuebao, "rapid_click",
                        lambda win, x, y, press=0.02: clicks.append((x, y, press)))
    monkeypatch.setattr(chuyijuebao, "precise_click",
                        lambda *a, **k: clicks.append("precise"))
    ok, info = xuanshu._play_chuyijuebao(object(), timeout=2.0)
    assert not ok  # 主图恒在 → 超时返回
    rapid = [c for c in clicks if isinstance(c, tuple)]
    assert len(rapid) == 3  # 一轮批量点完 3 个目标，无 precise 路径
    assert "precise" not in clicks


def test_play_chuyijuebao_single_target_uses_precise(monkeypatch):
    """同帧仅 1 个杂气 → 保持单目标 precise_click 路径（逐击重截窗）。"""
    clicks = []
    f = _qi_region()
    _red_dot(f, 400, 300, 15)
    monkeypatch.setattr(chuyijuebao, "close_scene_panels", lambda *a, **k: None)
    monkeypatch.setattr(chuyijuebao.clear_screen, "ensure_activity_closed",
                        lambda win: (True, "测试：跳过活动侧栏收起"))
    monkeypatch.setattr(chuyijuebao.game_map, "find_template",
                        _fake_find_template_always_present())
    monkeypatch.setattr(chuyijuebao, "_capture_qi_region", lambda win: f)
    monkeypatch.setattr(chuyijuebao, "precise_click",
                        lambda *a, **k: clicks.append("precise"))
    monkeypatch.setattr(chuyijuebao, "rapid_click",
                        lambda *a, **k: clicks.append("rapid"))
    ok, info = xuanshu._play_chuyijuebao(object(), timeout=1.5)
    assert not ok
    assert clicks == ["precise"]  # 仅 1 击（后续轮次被 2s 防抖拦住）


# ---- 面板标题条带检测（客栈玄石探秘入口，2026-11-16 实机标定） ----
def _frame_with_title(x, y, w=1378, h=831, seed=7):
    """噪声背景帧上贴入真实标题模板（返回 (帧, 模板左上角坐标)）。"""
    import cv2
    import numpy as np
    from ascript.windows.system import R
    frame = np.random.default_rng(seed).integers(0, 256, (h, w, 3),
                                                 dtype=np.uint8)
    tpl = cv2.imdecode(np.fromfile(R.img(chuyijuebao.CHUYIJUEBAO_ICON),
                                   dtype=np.uint8), cv2.IMREAD_COLOR)
    frame[y:y + tpl.shape[0], x:x + tpl.shape[1]] = tpl
    return frame


def test_panel_present_title_in_band():
    """真实标题模板落在实测位置 (649,708) → 条带命中（分数 ≥0.9）。"""
    frame = _frame_with_title(649, 708)  # 2026-11-16 实机标题 bbox 左上角
    present, score = chuyijuebao.panel_present(frame)
    assert present and score >= 0.9


def test_panel_present_title_outside_band_not_detected():
    """标题出现在条带外 → 不命中（条带是标定资产，不做全帧兜底）。"""
    frame = _frame_with_title(649, 300)
    present, _score = chuyijuebao.panel_present(frame)
    assert not present


def test_panel_present_small_frame_graceful():
    """异常帧小于条带 → 按未命中返回，不抛 cv2 异常（测试桩 10x10 帧）。"""
    import numpy as np
    present, score = chuyijuebao.panel_present(np.zeros((10, 10, 3), np.uint8))
    assert not present and score == 0.0
    assert chuyijuebao.panel_present(None) == (False, 0.0)


# ---- 钓鱼小游戏（2026-11-10：与客栈破除封印同款窗口，仅标题模板不同）----


def test_diaoyu_arm_only_entry_option():
    """只有入口选项「先钓一下再说！」被点击才开启窗口检测。"""
    xuanshu._diaoyu_armed_at = 0.0
    xuanshu._arm_diaoyu_check("别的选项")
    assert xuanshu._diaoyu_armed_at == 0.0
    xuanshu._arm_diaoyu_check(xuanshu.DIAOYU_ENTRY_OPTION)
    assert xuanshu._diaoyu_armed_at > 0.0


def test_diaoyu_window_check_unarmed_no_match(monkeypatch):
    """未 armed：不跑模板匹配（热路径零成本）。"""
    calls = []
    monkeypatch.setattr(xuanshu.game_map, "best_match_np",
                        lambda *a, **k: calls.append(1) or (0.0, None))
    xuanshu._diaoyu_armed_at = 0.0
    img = Image.new("RGB", (1378, 831))
    assert xuanshu._diaoyu_window_check(object(), img) is False
    assert calls == []


def test_diaoyu_window_check_detects_and_plays(monkeypatch):
    """armed 且标题命中 → 以钓鱼标题/标签调用共享闭环，成功后关闭检测。"""
    import numpy as np
    xuanshu._diaoyu_armed_at = time.time()
    xuanshu._diaoyu_last_check = 0.0
    seen = {}

    monkeypatch.setattr(xuanshu.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (0.99, (600, 500)))

    def _play(win, icon, prefix="客栈", label="破除封印",
              hold=False, action_icon=None, hold_catch=False,
              fail_detect=False):
        seen.update(icon=icon, prefix=prefix, label=label, hold=hold,
                    action_icon=action_icon, hold_catch=hold_catch,
                    fail_detect=fail_detect,
                    region=xuanshu._pochu_minigame.POCHU_REGION)
        return True, "钓鱼结束"

    monkeypatch.setattr(xuanshu._pochu_minigame, "play_pochufengyin", _play)
    # 失败结果面板不在场（标题匹配用 best_match_np 桩，面板守卫用 match_frame_np）
    monkeypatch.setattr(xuanshu.game_map, "match_frame_np",
                        lambda *a, **k: None)
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert xuanshu._diaoyu_window_check(object(), img, prefix="玄枢轶闻") is True
    assert seen["icon"] == "xuanshu_diaoyu.png"
    assert seen["prefix"] == "玄枢轶闻"
    assert seen["label"] == "钓鱼"
    # 长按模式 + 长按按钮模板（钓鱼与破除封印的唯一推进方式差异）
    assert seen["hold"] is True
    assert seen["action_icon"] == "xuanshu_diaoyu_changan.png"
    # 长按运输 + 短段长按维持：进带不锁定，长按推过带上缘→松手回落→
    # 回 C 后反复短按保持在 C 附近（2026-11-12 用户技巧）
    assert seen["hold_catch"] is True
    # 失败检测开启（2026-11-20：判负提前返回 + 重试看门狗）
    assert seen["fail_detect"] is True
    # 区域与客栈破除封印完全一致（用户要求）
    assert seen["region"] == (314, 458, 1058, 645)
    assert xuanshu._diaoyu_armed_at == 0.0  # 成功后关闭检测


def test_diaoyu_window_check_keeps_armed_on_failure(monkeypatch):
    """闭环失败（如战斗打断）保持 armed，窗口仍在时下轮询重试。"""
    import numpy as np
    xuanshu._diaoyu_armed_at = time.time()
    xuanshu._diaoyu_last_check = 0.0
    monkeypatch.setattr(xuanshu.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (0.99, (600, 500)))
    monkeypatch.setattr(xuanshu._pochu_minigame, "play_pochufengyin",
                        lambda *a, **k: (False, "战斗开始，钓鱼中断"))
    monkeypatch.setattr(xuanshu.game_map, "match_frame_np",
                        lambda *a, **k: None)
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert xuanshu._diaoyu_window_check(object(), img) is True
    assert xuanshu._diaoyu_armed_at > 0.0


def test_diaoyu_fail_clears_armed_and_schedules_retry(monkeypatch):
    """判负（游戏失败）：关闭 armed 并安排重试（面板由看门狗关闭）。"""
    import numpy as np
    xuanshu._reset_diaoyu_fail_state()
    xuanshu._diaoyu_armed_at = time.time()
    xuanshu._diaoyu_last_check = 0.0
    monkeypatch.setattr(xuanshu.game_map, "best_match_np",
                        lambda bgr, icon, region=None: (0.99, (600, 500)))
    monkeypatch.setattr(xuanshu.game_map, "match_frame_np",
                        lambda *a, **k: None)   # 失败面板不在场 → 进入闭环
    monkeypatch.setattr(xuanshu._pochu_minigame, "play_pochufengyin",
                        lambda *a, **k: (False, "钓鱼游戏失败（P=1.2）"))
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert xuanshu._diaoyu_window_check(object(), img) is True
    assert xuanshu._diaoyu_armed_at == 0.0
    assert xuanshu._diaoyu_fail_streak == 1
    assert xuanshu._diaoyu_retry_at > 0.0
    xuanshu._reset_diaoyu_fail_state()


def test_diaoyu_retry_waits_dialog_then_close_and_track(monkeypatch):
    """看门狗：失败对话在场先等；退场后关失败面板并重点任务链接一次。"""
    import numpy as np

    class _Win:
        def capture(self, force_activate=False):
            return np.zeros((831, 1378, 3), dtype=np.uint8)

    win = _Win()
    calls = {"track": 0, "closed": 0}
    state = {"dialog": True, "panel": True}

    monkeypatch.setattr(xuanshu.dialog_common, "dialog_frame_score",
                        lambda img: 0.99 if state["dialog"] else 0.10)
    monkeypatch.setattr(xuanshu, "_diaoyu_panel_present",
                        lambda bgr: state["panel"])

    def _close(w):
        calls["closed"] += 1
        return True, "失败面板已关闭"

    monkeypatch.setattr(xuanshu, "_close_diaoyu_fail_panel", _close)

    def _track(w, title, **kw):
        calls["track"] += 1
        return True, "已点击绿字"

    monkeypatch.setattr(xuanshu.task_tracker, "track_task", _track)

    xuanshu._reset_diaoyu_fail_state()
    xuanshu._diaoyu_armed_at = 0.0
    xuanshu._diaoyu_retry_at = 1.0  # 已到点
    # 1) 失败对话仍在：不操作
    xuanshu._diaoyu_retry_watch_at = 0.0
    assert xuanshu._maybe_retry_diaoyu_fail(win) is False
    assert calls == {"track": 0, "closed": 0}
    # 2) 对话退场、失败面板在场：关面板 + 重走
    state["dialog"] = False
    xuanshu._diaoyu_retry_watch_at = 0.0
    assert xuanshu._maybe_retry_diaoyu_fail(win) is True
    assert calls == {"track": 1, "closed": 1}
    assert xuanshu._diaoyu_retry_at == 0.0
    xuanshu._reset_diaoyu_fail_state()


def test_diaoyu_retry_streak_cap():
    """连续失败超上限：停止自动重试（不安排重走）。"""
    xuanshu._reset_diaoyu_fail_state()
    for _ in range(xuanshu.DIAOYU_FAIL_RETRY_MAX + 1):
        xuanshu._schedule_diaoyu_retry()
    assert xuanshu._diaoyu_fail_streak == xuanshu.DIAOYU_FAIL_RETRY_MAX + 1
    assert xuanshu._diaoyu_retry_at == 0.0
    xuanshu._reset_diaoyu_fail_state()


# ---- 领取链路危险选项过滤（2026-11-10 玄枢轶闻实测） ----

def test_click_green_option_filters_abandon(monkeypatch):
    """放弃类选项永不参与候选。

    「放弃本次玄枢轶闻任务」与「领取玄枢轶闻」「玄枢轶闻」互为子串：
    搜「领取玄枢轶闻」时 0.8 模糊匹配命中「玄枢轶闻」与放弃行，搜
    「玄枢轶闻」时子串直配命中放弃行（2026-11-10 日志实测 3 次误点，
    放弃会丢掉已领取任务）。包装层先剔除放弃行再交给共享实现。
    """
    seen = {}
    monkeypatch.setattr(
        dialog_common, "_click_green_option_once",
        lambda win, items, img_np, text, prefix="": seen.update(
            items=items, text=text, prefix=prefix) or True)
    items = [("放弃本次玄枢轶闻任务", [500, 450, 640, 470], 0.99),
             ("玄枢轶闻", [450, 420, 530, 440], 0.99)]
    assert dialog_common.click_green_option_safe(
        None, items, None, "领取玄枢轶闻", "玄枢轶闻")
    assert [t for t, _, _ in seen["items"]] == ["玄枢轶闻"]
    assert seen["text"] == "领取玄枢轶闻"
    assert seen["prefix"] == "玄枢轶闻"


# ---- 任务消失确认：面板缺席即任务结束（用户 2026-11-12 规则） ----
class _GoneClock:
    """可控时钟：sleep 推进虚拟时间，time/perf_counter 返回虚拟时间。"""

    def __init__(self):
        self.t = 0.0

    def time(self):
        return self.t

    def perf_counter(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


def _patch_gone_env(monkeypatch, region, occluded=False):
    """装配 _confirm_task_gone 依赖。

    region=None 模拟标题条未命中；occluded 为遮挡负条件桩结果。
    """
    clock = _GoneClock()
    ocr_calls = []
    logs = []

    monkeypatch.setattr(engine, "time", clock)
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "_task_gone_region", lambda img_np: region)
    monkeypatch.setattr(engine, "_task_gone_occluded",
                        lambda img, bgr=None: occluded)
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.game_map, "ocr_regions",
                        lambda img, regions: ocr_calls.append(1) or ([], None))
    monkeypatch.setattr(engine, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    return ocr_calls, logs


def test_confirm_task_gone_panel_missing_is_done(monkeypatch):
    """面板缺席即判任务结束（用户 2026-11-12 规则）。

    「任务追踪消失=任务结束」：游戏在无追踪任务时把面板自动收起（只剩
    左缘小箭头）——玄枢/五环/名望/客栈均如此；修罗/五倍的任务完成由
    战斗驱动（战斗结束路径判定），不走这里。
    """
    ocr_calls, logs = _patch_gone_env(monkeypatch, region=None)
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法") is True
    assert ocr_calls  # 回退静态条带采集证据
    assert any("追踪面板不在场，按任务消失判定" in m for m, _ in logs)


def test_confirm_task_gone_panel_missing_occluded_not_done(monkeypatch):
    """面板缺席但其它大面板在场（背包/地图/队伍/对话框）→ 不判完成。

    这些面板打开时会盖住追踪面板，标题条同样未命中——不排除遮挡会把
    「被盖住」误判成任务完成。证据帧照常 OCR，遮挡只在判定帧检查。
    """
    ocr_calls, logs = _patch_gone_env(monkeypatch, region=None, occluded=True)
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法") is False
    assert ocr_calls  # 证据帧照常 OCR
    assert any("被遮挡" in m for m, _ in logs)


def test_confirm_task_gone_absent_during_battle_gap_not_done(monkeypatch):
    """战斗线程仍在战斗（动画间隙帧）+面板缺席 → 不采集证据、不判完成。

    战斗 UI 会遮住追踪面板，面板缺席不能当作消失证据（任务仍在战斗
    途中）。
    """
    ocr_calls, logs = _patch_gone_env(monkeypatch, region=None)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: True)
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法") is False
    assert ocr_calls == []
    assert any("窗口耗尽但战斗未结束" in m for m, _ in logs)


def test_confirm_task_gone_panel_visible_no_task_is_done(monkeypatch):
    """面板在场且连续轮询无任务 → 正常判定任务消失（完成）。"""
    ocr_calls, _logs = _patch_gone_env(monkeypatch, region=(0, 210, 400, 470))
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法") is True
    assert len(ocr_calls) >= engine.TASK_GONE_CONFIRM_POLLS


# ---- 寻路期低对比复核（2026-11-19 修罗走路误判完成教训） ----


def test_confirm_task_gone_low_contrast_saves_walking_false_alarm(monkeypatch):
    """面板在场、条带漏读，但同帧 3x 对比度增强检出任务 → 不判完成。

    半透明追踪面板背后的地形/建筑在走路时变化，白/绿字对比度不足会
    整行漏检（与 2026-11-08 同类）。修罗 1 轮确认下同一帧重读一次即
    判完成，实测灵兽村→北俱芦洲路上 4 次假完成（任务实际还在）。
    """
    ocr_calls, logs = _patch_gone_env(monkeypatch, region=(0, 210, 400, 470))
    enh_calls = []
    monkeypatch.setattr(
        engine.task_tracker, "ocr_track_enhanced",
        lambda img_np: enh_calls.append(1) or
        [("前往大唐边境消灭修罗", [84, 258, 220, 280], 0.98)])
    monkeypatch.setattr(
        engine.task_tracker, "has_task_in",
        lambda items, img_np, title, fb=():
            any("消灭修罗" in t for t, _r, _s in items))
    assert engine._confirm_task_gone(
        _GuardWin(), "常规玩法", fallback_texts=("消灭修罗",),
        polls=1, low_contrast_recheck=True) is False
    assert enh_calls  # 判定帧对同一帧做一次增强复核
    assert any("低对比复核" in m for m, _ in logs)


def test_confirm_task_gone_low_contrast_off_by_default(monkeypatch):
    """未开启（战斗结束/默认路径）不付增强 OCR，判完成保持原逻辑。"""
    ocr_calls, _logs = _patch_gone_env(monkeypatch, region=(0, 210, 400, 470))
    called = []
    monkeypatch.setattr(engine.task_tracker, "ocr_track_enhanced",
                        lambda img_np: called.append(1) or [])
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法", polls=1) is True
    assert ocr_calls and not called


def test_confirm_task_gone_low_contrast_skips_panel_absent(monkeypatch):
    """面板缺席（游戏收起=任务结束）不走低对比复核，保留返程快路径。"""
    ocr_calls, _logs = _patch_gone_env(monkeypatch, region=None)
    called = []
    monkeypatch.setattr(engine.task_tracker, "ocr_track_enhanced",
                        lambda img_np: called.append(1) or [])
    assert engine._confirm_task_gone(
        _GuardWin(), "常规玩法", polls=1, low_contrast_recheck=True) is True
    assert ocr_calls and not called


def test_confirm_task_gone_post_battle_panel_missing_is_done(monkeypatch):
    """战斗结束路径：面板缺席即判任务消失、跳过遮挡检查（返程快路径）。

    用户 2026-11-11 确认：战斗结束后任务追踪会消失、随即打开背包返程
    ——返程快路径不查遮挡（对话由 _task_gone_dialog_guard 兜底），
    省 ~0.55s。
    """
    ocr_calls, logs = _patch_gone_env(monkeypatch, region=None, occluded=True)
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法",
                                      check_occluders=False) is True
    assert ocr_calls  # 回退静态条带采集证据（原逻辑）
    assert any("追踪面板不在场，按任务消失判定" in m for m, _ in logs)


# ---- follow 战斗结束转换：动画间隙不得消费 was_battle（2026-11-11） ----

def test_follow_battle_gap_keeps_battle_end_fastpath(monkeypatch):
    """战斗线程确认在战斗中的动画间隙帧（操作条/回合横幅单帧漏匹配）
    必须仍按战斗处理：不消费 was_battle、不进任务消失确认；线程确认
    结束后的首个非战斗帧走 check_occluders=False 快路径。

    回归 2026-11-11 13:49/13:52：间隙帧消费 was_battle 后，真战斗结束
    退回严格路径空等 6s 并「不判定消失」，返程慢 10s（黄袍怪那次连烧
    3 个 6s 窗口）。
    """
    clock = _GoneClock()
    battle_states = [False,              # 外层循环战斗门
                     True, True, False]  # 内层：间隙 ×2（线程仍在战斗）→ 结束
    frames = [True, False, False, False]  # 战斗帧 → 间隙帧 ×2 → 结束帧
    confirms, confirm_at, confirm_kw = [], [], []

    class _Win:
        def capture(self, force_activate=False):
            return object()

    task = {"title": "常规玩法", "lines": [("前往龙窟五层消灭修罗", None)],
            "text": "常规玩法"}
    monkeypatch.setattr(engine, "time", clock)
    monkeypatch.setattr(engine, "log", lambda *a, **k: None)
    monkeypatch.setattr(engine, "battle_watch_in_battle",
                        lambda: battle_states.pop(0) if battle_states else False)
    monkeypatch.setattr(engine, "is_in_battle", lambda win: False)
    monkeypatch.setattr(engine, "is_in_battle_frame",
                        lambda img: frames.pop(0) if frames else False)

    def _confirm(win, title, fb=(), first_img=None, polls=2,
                 check_occluders=True, **kwargs):
        confirms.append(check_occluders)
        confirm_at.append(clock.t)
        confirm_kw.append(kwargs)
        return True

    monkeypatch.setattr(engine, "_confirm_task_gone", _confirm)
    monkeypatch.setattr(engine, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    monkeypatch.setattr(engine, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(engine.app_utils, "mark_track_walk", lambda: None)
    monkeypatch.setattr(engine.debug_overlay, "set_phase", lambda *a: None)
    monkeypatch.setattr(engine.tab_group, "pass_active", False)
    monkeypatch.setattr(engine.tab_group, "active", lambda: False)
    monkeypatch.setattr(engine.task_tracker, "ocr_follow",
                        lambda img: ([("常规玩法", [10, 240, 180, 258], 0.99)],
                                     None))
    monkeypatch.setattr(engine.task_tracker, "group_tasks",
                        lambda items, xmax=0: [])
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.task_tracker, "find_task",
                        lambda tasks, title: task if not confirms else None)
    monkeypatch.setattr(engine.task_tracker, "task_signature",
                        lambda t: "常规玩法|前往龙窟五层消灭修罗")
    monkeypatch.setattr(engine.task_tracker, "track_task",
                        lambda win, title, **k: (True, "已点击"))

    ok, _info = engine.follow_task(_Win(), "常规玩法", timeout=30)
    assert ok is True
    # 间隙帧（线程确认仍在战斗）不得触发确认、不得消费 was_battle：
    # 确认只发生在战斗线程确认结束后的第 4 拍（t=2.0），且走快路径
    # （check_occluders=False）
    assert confirms == [False]
    assert confirm_at == [2.0]
    # 战斗结束路径不开启低对比复核（完成由战斗驱动，返程快路径不变）
    assert "low_contrast_recheck" not in confirm_kw[0]


# ---- follow 战斗结束回调：须先于任务消失确认（修罗战斗失败，2026-11-14） ----

def test_follow_battle_end_handler_aborts_before_gone_check(monkeypatch):
    """battle_end_handler 返回 True：follow 立即失败返回，不进入任务
    消失确认——死亡落轮回司时面板被收起，若先确认会把战败误判成完成。"""
    clock = _GoneClock()
    frames = [True, False]  # 内层：战斗帧 → 战斗结束首帧
    confirms, handler_calls = [], []

    class _Win:
        def capture(self, force_activate=False):
            return object()

    task = {"title": "常规玩法", "lines": [("前往龙窟五层消灭修罗", None)],
            "text": "常规玩法"}
    monkeypatch.setattr(engine, "time", clock)
    monkeypatch.setattr(engine, "log", lambda *a, **k: None)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "is_in_battle", lambda win: False)
    monkeypatch.setattr(engine, "is_in_battle_frame",
                        lambda img: frames.pop(0) if frames else False)
    monkeypatch.setattr(
        engine, "_confirm_task_gone",
        lambda *a, **k: confirms.append(1) or True)
    monkeypatch.setattr(engine, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    monkeypatch.setattr(engine, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(engine.app_utils, "mark_track_walk", lambda: None)
    monkeypatch.setattr(engine.debug_overlay, "set_phase", lambda *a: None)
    monkeypatch.setattr(engine.tab_group, "pass_active", False)
    monkeypatch.setattr(engine.tab_group, "active", lambda: False)
    monkeypatch.setattr(engine.task_tracker, "ocr_follow",
                        lambda img: ([("常规玩法", [10, 240, 180, 258], 0.99)],
                                     None))
    monkeypatch.setattr(engine.task_tracker, "group_tasks",
                        lambda items, xmax=0: [])
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.task_tracker, "find_task",
                        lambda tasks, title: task)
    monkeypatch.setattr(engine.task_tracker, "task_signature",
                        lambda t: "常规玩法|前往龙窟五层消灭修罗")
    monkeypatch.setattr(engine.task_tracker, "track_task",
                        lambda win, title, **k: (True, "已点击"))

    def _handler(win, img):
        handler_calls.append(clock.t)
        return True

    ok, info = engine.follow_task(_Win(), "常规玩法", timeout=30,
                                  battle_end_handler=_handler)
    assert ok is False
    assert info == "战斗结束判定为战斗失败"
    assert handler_calls  # 战斗结束首帧调用一次
    assert confirms == []  # 回调先于任务消失确认，确认不得执行


# ---- 任务消失确认：面板缺席即任务结束（用户 2026-11-12 规则） ----
def _patch_follow_minimal(monkeypatch, confirms):
    """装配 follow_task 最小环境：任务从未出现在面板，首个确认即返回。"""
    class _Win:
        def capture(self, force_activate=False):
            return object()

    def _confirm(win, title, fb=(), first_img=None, polls=2, **kwargs):
        confirms.append(kwargs)
        return True

    monkeypatch.setattr(engine, "log", lambda *a, **k: None)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "is_in_battle", lambda win: False)
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(engine, "tab_group", type(
        "T", (), {"pass_active": False, "active": staticmethod(lambda: False)}))
    monkeypatch.setattr(engine.task_tracker, "ocr_follow",
                        lambda img: ([], None))
    monkeypatch.setattr(engine.task_tracker, "group_tasks",
                        lambda items, xmax=0: [])
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.task_tracker, "find_task",
                        lambda tasks, title: None)
    monkeypatch.setattr(engine, "_confirm_task_gone", _confirm)
    monkeypatch.setattr(engine, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    return _Win()


def test_follow_task_confirm_no_per_task_flags(monkeypatch):
    """面板缺席判定不带任何 per-task 参数（用户 2026-11-12 全局规则）。"""
    confirms = []
    win = _patch_follow_minimal(monkeypatch, confirms)
    ok, _info = engine.follow_task(win, "常规玩法", timeout=30)
    assert ok is False  # 任务从未出现：假完成防护生效，回主循环重试
    assert "require_standing" not in confirms[0]
    assert "task_gone_require_standing" not in confirms[0]
    # 寻路过程（非战斗结束首拍）开启低对比复核（2026-11-19 用户设计）
    assert confirms[0].get("low_contrast_recheck") is True


# ---- follow 点击尝试失败但任务已完成：按完成返回（2026-11-13） ----
def _patch_follow_track_fail(monkeypatch, gone_ok):
    """装配 follow_task：任务在面板 → track_task 失败（完成过渡帧标题/
    内容仍在、绿字链接已消失，点不到绿字）→ _confirm_task_gone 结论由
    gone_ok 决定。"""
    class _Win:
        def capture(self, force_activate=False):
            return object()

    task = {"title": "常规玩法", "lines": [("前往大理寺墙外附近寻", None)],
            "text": "常规玩法"}
    calls = {"confirm": 0}
    monkeypatch.setattr(engine, "log", lambda *a, **k: None)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "is_in_battle", lambda win: False)
    monkeypatch.setattr(engine, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(engine, "tab_group", type(
        "T", (), {"pass_active": False, "active": staticmethod(lambda: False)}))
    monkeypatch.setattr(engine.task_tracker, "ocr_follow",
                        lambda img: ([("常规玩法[每日]", [10, 240, 180, 258],
                                       0.99)], None))
    monkeypatch.setattr(engine.task_tracker, "group_tasks",
                        lambda items, xmax=0: items)
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.task_tracker, "find_task",
                        lambda tasks, title: task)
    monkeypatch.setattr(engine.task_tracker, "task_signature",
                        lambda t: "常规玩法|前往大理寺墙外附近寻")
    monkeypatch.setattr(engine.task_tracker, "track_task",
                        lambda win, title, **k:
                        (False, "任务追踪中未找到「常规玩法」"))

    def _confirm(*a, **k):
        calls["confirm"] += 1
        return gone_ok

    monkeypatch.setattr(engine, "_confirm_task_gone", _confirm)
    monkeypatch.setattr(engine, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    return _Win(), calls


def test_follow_task_track_fail_after_completion_is_done(monkeypatch):
    """track_task 点不到绿字但任务消失确认命中 → 按完成返回。

    回归 2026-11-13 客栈第 20 次完成记漏：进度变化确认落在完成瞬间
    （确认前对话框/extras 持续复位 changed_once），确认后补的那次
    track_task 点不到绿字返回失败，整轮 fail 使完成次数少记 1。
    """
    win, calls = _patch_follow_track_fail(monkeypatch, gone_ok=True)
    ok, info = engine.follow_task(win, "常规玩法", timeout=30)
    assert ok is True
    assert "任务已从任务追踪中消失" in info
    assert calls["confirm"] == 1


def test_follow_task_track_fail_task_present_is_fail(monkeypatch):
    """track_task 失败且任务消失确认未通过（任务仍在/未决）：保持失败。"""
    win, calls = _patch_follow_track_fail(monkeypatch, gone_ok=False)
    ok, info = engine.follow_task(win, "常规玩法", timeout=30)
    assert ok is False
    assert info == "任务追踪中未找到「常规玩法」"
    assert calls["confirm"] == 1


# ---- 玄枢轶闻：全部任务共用一条面板缺席规则（用户 2026-11-12） ----
def test_run_cycle_uses_shared_confirm_rule(monkeypatch):
    """玄枢轶闻两条 follow 路径都不传 per-task 面板参数。

    面板缺席判定统一在 _confirm_task_gone（任务追踪消失=任务结束）：
    续跑跟踪与领取后跟踪两个调用点行为一致。
    """
    seen = []
    monkeypatch.setattr(xuanshu, "is_in_battle", lambda win: False)
    monkeypatch.setattr(xuanshu.debug_overlay, "set_phase", lambda *a: None)

    def _fake_follow(win, title=xuanshu.TASK_TITLE, **kwargs):
        seen.append(kwargs)
        return True, "任务已从任务追踪中消失"

    monkeypatch.setattr(xuanshu, "follow_task", _fake_follow)

    # 路径 1：任务已在追踪面板，直接续跑跟踪
    monkeypatch.setattr(xuanshu.task_tracker, "has_task",
                        lambda win, title: True)
    status, _info = xuanshu.run_cycle(object())
    assert status == "done"
    assert "task_gone_require_panel" not in seen[0]
    assert seen[0]["wait_handler"] is xuanshu._follow_wait_handler
    assert seen[0]["option_click_handler"] is xuanshu._arm_diaoyu_check
    # 停留看门狗两个调用点一致：全轮次启用（None，2026-12-10 石精腿卡死
    # 实机后由按腿白名单改全轮次）
    assert seen[0]["stall_recheck"] is True
    assert seen[0]["stall_recheck_target"] is None

    # 路径 2：无任务 → 领取后紧接跟踪
    monkeypatch.setattr(xuanshu.task_tracker, "has_task",
                        lambda win, title: False)
    monkeypatch.setattr(xuanshu, "navigate_to_task",
                        lambda win: (True, "已领取玄枢轶闻任务", ([], None)))
    status, _info = xuanshu.run_cycle(object())
    assert status == "done"
    assert "task_gone_require_panel" not in seen[1]
    assert seen[1]["wait_handler"] is xuanshu._follow_wait_handler
    assert seen[1]["option_click_handler"] is xuanshu._arm_diaoyu_check
    assert seen[1]["stall_recheck"] is True
    assert seen[1]["stall_recheck_target"] is None


# ---- 面板缺席时的遮挡负条件（用户 2026-11-12 规则配套） ----
def test_task_gone_occluded_dialog_not_occluder(monkeypatch):
    """标准对话框不算遮挡（用户 2026-11-12 确认：对话框不挡追踪面板）。

    对话框在场时面板照样可读，面板缺席即任务结束——把对话框当遮挡会
    让已完成任务卡在消失确认循环里空转（15:03 实测空转到 300s 超时）。
    遮挡名单只剩背包/世界地图/小地图/组号队伍面板。
    """
    calls = []
    monkeypatch.setattr(xuanshu.game_map, "match_frame_np",
                        lambda img, icon, **k: calls.append(icon) or None)
    monkeypatch.setattr(engine.tab_group, "active", lambda: False)
    assert engine._task_gone_occluded(Image.new("RGB", (1378, 831))) is False
    assert len(calls) == 3  # 仅查背包/世界地图/小地图三个模板


def test_task_gone_occluded_no_occluder(monkeypatch):
    """无遮挡面板 → False（继续按面板缺席判完成）。"""
    monkeypatch.setattr(xuanshu.game_map, "match_frame_np",
                        lambda img, icon, **k: None)
    monkeypatch.setattr(engine.tab_group, "active", lambda: False)
    frame = Image.new("RGB", (1378, 831))
    assert engine._task_gone_occluded(frame) is False


def test_task_gone_occluded_bag_panel(monkeypatch):
    """背包面板标志模板命中 → 判遮挡。"""
    monkeypatch.setattr(xuanshu.game_map, "match_frame_np",
                        lambda img, icon, **k: (1, 1) if "bag_box" in icon
                        else None)
    assert engine._task_gone_occluded(Image.new("RGB", (1378, 831))) is True


def test_task_gone_occluded_team_only_in_tab_group_mode(monkeypatch):
    """队伍面板检查只在组号模式跑（用户 2026-11-12：单人省 ~0.36s）。

    单人模式队伍面板不会在跟随期间残留前台，跳过含 OCR 兜底的队伍
    检查（遮挡检查 ~0.55s → ~0.19s）；组号模式保留（战斗线程做队伍
    操作时残留面板会盖住追踪面板）。
    """
    import src.device.team as team_mod
    calls = []
    monkeypatch.setattr(xuanshu.game_map, "match_frame_np",
                        lambda img, icon, **k: None)
    monkeypatch.setattr(team_mod, "panel_visible_in",
                        lambda img: calls.append(1) or True)
    frame = Image.new("RGB", (1378, 831))

    # 单人模式：不调用队伍面板检查
    monkeypatch.setattr(engine.tab_group, "active", lambda: False)
    assert engine._task_gone_occluded(frame) is False
    assert calls == []

    # 组号模式：调用队伍面板检查（命中即遮挡）
    monkeypatch.setattr(engine.tab_group, "active", lambda: True)
    assert engine._task_gone_occluded(frame) is True
    assert calls == [1]


def test_handle_dialogs_option_click(monkeypatch):
    """共享对话框处理链：DIALOG_OPTION_MAP 命中 → 点绿字选项即已处理。"""
    dtxt, opt = next(iter(engine.DEFAULT_DIALOG_OPTION_MAP.items()))
    clicks = []
    monkeypatch.setattr(engine, "click_green_option_safe",
                        lambda win, items, img_np, o, prefix="": (
                            clicks.append(o) or True))
    items = [(dtxt, (500, 300, 600, 320), 0.99)]
    assert engine._handle_dialogs(object(), items, None, None) is True
    assert clicks == [opt]


def test_handle_dialogs_first_option_fallback(monkeypatch):
    """未配置选项的对话框默认点第一个选项（用户 2026-11-28 规则，300环）。

    仅 opt-in 调用方启用（其他任务零影响）；已知选项文案在场（本帧点过
    但未点到，多为 OCR 抖动）时不抢点，交下一轮重试。
    """
    fallback = []
    monkeypatch.setattr(engine, "click_green_option_safe",
                        lambda *a, **k: False)
    monkeypatch.setattr(engine, "dialog_frame_score", lambda img: 0.99)
    monkeypatch.setattr(engine, "click_first_green_option",
                        lambda win, items, img_np, prefix="": (
                            fallback.append(1) or (True, "乱世乆久夏")))
    items = [("以下哪位大侠获得最新季度天梯赛后赛巅峰组季军荣誉",
              (435, 382, 810, 400), 0.99),
             ("乱世乆久夏", (435, 400, 527, 422), 0.99)]
    # 默认关：其他任务的对话框链行为不变
    assert engine._handle_dialogs(object(), items, None, None) is False
    assert fallback == []
    # opt-in + 无配置选项 → 点第一个选项
    assert engine._handle_dialogs(object(), items, None, None,
                                  first_option_fallback=True) is True
    assert fallback == [1]
    # 已知选项文案在场（点击失败）→ 不抢点
    fallback.clear()
    assert engine._handle_dialogs(object(), items, None, None,
                                  known_green_options=("乱世乆久夏",),
                                  first_option_fallback=True) is False
    assert fallback == []
    # 无标准对话框模板（世界画面/无边框面板）→ 不点
    fallback.clear()
    monkeypatch.setattr(engine, "dialog_frame_score", lambda img: 0.6)
    assert engine._handle_dialogs(object(), items, None, None,
                                  first_option_fallback=True) is False
    assert fallback == []


def test_follow_task_dialog_present_does_not_block_gone(monkeypatch):
    """面板缺席 + 标准对话框在场 → 直接判任务完成，不等对话框推进。

    用户 2026-11-12 确认对话框不挡追踪面板：修复前遮挡负条件把对话框
    当遮挡，任务完成后要等收尾剧情对话点完（多页时白等 10s+）甚至
    空转到 300s 超时。现在对话框不参与完成判定。
    """
    events = []
    confirms = []
    win = _patch_follow_minimal(monkeypatch, confirms)

    def _confirm(win, title, fb=(), first_img=None, polls=2, **kwargs):
        events.append("confirm")
        confirms.append(kwargs)
        return True

    monkeypatch.setattr(engine, "_confirm_task_gone", _confirm)
    monkeypatch.setattr(engine, "_handle_dialogs",
                        lambda *a, **k: events.append("dialog") or False)

    ok, _info = engine.follow_task(win, "常规玩法", timeout=30)
    assert ok is False  # 任务从未出现：假完成防护（原语义）
    assert events == ["confirm"]  # 不因对话框推迟完成判定



def test_confirm_task_gone_off_leader_paused(monkeypatch):
    """屏幕不是队长 Tab（用户手动切到队员 Tab / pass 中途开始）：队员屏
    本来就没有任务追踪，面板缺席不构成完成证据——放弃本次确认，交回
    外层轮询（follow 的队长屏护栏会暂停，切回队长后重新确认）。"""
    ocr_calls, logs = _patch_gone_env(monkeypatch, region=None)
    monkeypatch.setattr(engine.tab_group, "on_leader_screen",
                        lambda win: False)
    assert engine._confirm_task_gone(_GuardWin(), "常规玩法") is False
    assert not ocr_calls  # 不采集证据（不 OCR 队员屏）
    assert any("屏幕已不是队长 Tab" in m for m, _ in logs)


def test_task_gone_dialog_guard_off_leader_skips(monkeypatch):
    """任务消失后的对话框复核：屏幕不是队长 Tab 时连截图都不做
    （护栏在截图/OCR 之前——队员屏的对话框不是本任务的）。"""
    called = []
    win = _GuardWin()
    monkeypatch.setattr(win, "capture",
                        lambda force_activate=False: called.append("capture"))
    monkeypatch.setattr(engine.tab_group, "on_leader_screen",
                        lambda win: False)
    ok = engine._task_gone_dialog_guard(
        win, lambda w, items, img: called.append("handler") or True)
    assert ok is False and called == []


# ---- 领取链路的「世界点击」防护（2026-11-13 用户实机） ----
# 现象：玄枢轶闻回到领取点附近后又走到 [117,136]、本轮领取失败，下一轮
# 走回领取点才领到。原因是寻路未停稳时点领取按钮/缓存选项，点击落到游戏
# 世界（既重新指定目的地又把对话框关掉）。两道门：站定确认 + 缓存选项
# 点击前同帧对话框模板复检。

def _pos_frame(offset):
    """位置文字区带白色方块的地图帧（offset 变化=人物在走）。"""
    import numpy as np
    arr = np.zeros((831, 1378, 3), dtype="uint8")
    l, t = 45, 60
    arr[t:t + 20, l + (offset % 150):l + (offset % 150) + 10] = 255
    return Image.fromarray(arr)


class _MoveWin:
    """按序返回帧的假窗口（帧序列代表位置区像素变化）。"""

    def __init__(self, frames):
        self.frames = frames
        self.i = 0

    def capture(self, force_activate=False):
        img = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return img


def test_wait_option_visible_requires_dialog_frame(monkeypatch):
    """无对话框时世界里的同文案文字（NPC 头顶浮标/任务浮字）不算选项：
    对话框边框模板未命中 → 不判「选项已出现」（否则缓存坐标点到世界）。"""
    clock = _GoneClock()
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(dialog_common, "dialog_frame_score", lambda frame: 0.5)
    ocr_calls = []
    monkeypatch.setattr(
        dialog_common.game_map, "ocr_regions",
        lambda img, regions: ocr_calls.append(1)
        or ([("玄枢轶闻", (490, 427, 600, 447), 0.99)], None))
    assert dialog_common._wait_option_visible(_GuardWin(), "玄枢轶闻", None) is False
    assert not ocr_calls  # 模板未命中连 OCR 都不做


def test_wait_option_visible_with_dialog_frame(monkeypatch):
    """对话框模板在场 + 选项行可见 → 判定选项已渲染。"""
    clock = _GoneClock()
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(dialog_common, "dialog_frame_score", lambda frame: 0.98)
    monkeypatch.setattr(
        dialog_common.game_map, "ocr_regions",
        lambda img, regions: ([("玄枢轶闻", (490, 427, 600, 447), 0.99)], None))
    assert dialog_common._wait_option_visible(_GuardWin(), "玄枢轶闻", None) is True


def test_cached_option_click_blocked_when_dialog_closed(monkeypatch):
    """渲染等待（0.3s）内对话框关闭：点击前复检不通过 → 不点缓存坐标
    （同一点击会落在游戏世界把人物带走），清缓存回退识别路径。"""
    clock = _GoneClock()
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(dialog_common.app_utils, "high_perf_on", lambda: True)
    monkeypatch.setattr(dialog_common.app_utils, "fixed_pos_get",
                        lambda key, win: (490, 427))
    cleared = []
    monkeypatch.setattr(dialog_common.app_utils, "fixed_pos_clear",
                        lambda key: cleared.append(key))
    monkeypatch.setattr(dialog_common, "_wait_option_visible", lambda *a, **k: True)
    monkeypatch.setattr(dialog_common, "_dialog_option_visible_now",
                        lambda win, text: False)
    clicks = []
    monkeypatch.setattr(dialog_common, "human_click",
                        lambda *a, **k: clicks.append(a))
    monkeypatch.setattr(dialog_common.game_map, "ocr_regions",
                        lambda img, regions: ([], None))
    logs = []
    monkeypatch.setattr(dialog_common, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))

    ok, _info = dialog_common.click_dialog_green_option(_GuardWin(), "玄枢轶闻")
    assert ok is False
    assert clicks == []                      # 没有点到世界
    assert cleared == ["option_玄枢轶闻"]     # 缓存作废，下轮回退识别
    assert any("复检" in m for m, _ in logs)


def test_wait_claim_still_true_when_static(monkeypatch):
    """位置区像素连续不变 → 站定，放行领取按钮点击。"""
    clock = _GoneClock()
    monkeypatch.setattr(xuanshu, "time", clock)
    monkeypatch.setattr(xuanshu.app_utils, "track_walk_idle_seconds",
                        lambda: 100.0)
    ok, info = xuanshu._wait_claim_still(_MoveWin([_pos_frame(0)]))
    assert ok is True and info == "人物已站定"


def test_wait_claim_still_false_while_walking(monkeypatch):
    """位置区像素持续变化（寻路未停）→ 超时返回 False，本轮不点领取。"""
    clock = _GoneClock()
    monkeypatch.setattr(xuanshu, "time", clock)
    monkeypatch.setattr(xuanshu.app_utils, "track_walk_idle_seconds",
                        lambda: 100.0)
    frames = [_pos_frame(i * 20) for i in range(60)]
    ok, info = xuanshu._wait_claim_still(_MoveWin(frames))
    assert ok is False and "站定" in info


# ---- 跨地图传送后的地图清理（2026-11-15 用户实机） ----
# 现象：不在洛阳城时经世界地图 → 洛阳 → 小地图点任务点，游戏用飞行旗
# 传送、小地图随传送自关；关闭动画期间仍能双帧匹配到渐隐帧，此时主动
# 点关闭按钮落到游戏世界——取消寻路、把人物从领取点带走 → 站定门超时
# 或错误位置点到「任务」浮标，领取失败。当日实测：点了关闭的 5 个跨地图
# 轮全失败、没点（小地图已自关）的 2 轮全成功。修复：跨地图轮只等自关，
# 城内轮才主动关。

def test_close_after_map_click_cross_city_waits_autoclose(monkeypatch):
    """跨地图轮：小地图渐隐后消失 → 只等待，不点任何关闭。"""
    monkeypatch.setattr(xuanshu, "time", _GoneClock())
    seq = [True, True, False]  # 前两次仍匹配（渐隐帧），随后消失
    monkeypatch.setattr(xuanshu.game_map, "is_mini_map_open",
                        lambda win: seq.pop(0) if seq else False)
    calls = []
    monkeypatch.setattr(xuanshu.game_map, "close_mini_map",
                        lambda *a, **k: calls.append("close_mini_map"))
    monkeypatch.setattr(xuanshu, "close_scene_panels",
                        lambda *a, **k: calls.append("close_panels"))
    xuanshu._close_after_map_click(_GuardWin(), cross_city=True)
    assert calls == []


def test_close_after_map_click_cross_city_timeout_falls_back(monkeypatch):
    """跨地图轮小地图未自关（非传送路径，如位置识别失败误走世界地图）：
    超时后走带确认等待的常规关闭兜底，不整体清屏。"""
    monkeypatch.setattr(xuanshu, "time", _GoneClock())
    monkeypatch.setattr(xuanshu.game_map, "is_mini_map_open",
                        lambda win: True)
    calls = []
    monkeypatch.setattr(xuanshu.game_map, "close_mini_map",
                        lambda *a, **k: calls.append("close_mini_map"))
    monkeypatch.setattr(xuanshu, "close_scene_panels",
                        lambda *a, **k: calls.append("close_panels"))
    xuanshu._close_after_map_click(_GuardWin(), cross_city=True)
    assert calls == ["close_mini_map"]


def test_close_after_map_click_in_city_closes_panels(monkeypatch):
    """城内轮：小地图仍开着，主动 close_scene_panels（点击落在面板上安全）。"""
    calls = []
    monkeypatch.setattr(xuanshu, "close_scene_panels",
                        lambda win, prefix="", quiet=False:
                        calls.append(("panels", prefix, quiet)))
    monkeypatch.setattr(xuanshu.game_map, "close_mini_map",
                        lambda *a, **k: calls.append("close_mini_map"))
    xuanshu._close_after_map_click(_GuardWin(), cross_city=False)
    assert calls == [("panels", "玄枢轶闻", False)]


def _patch_navigate_env(monkeypatch, pos, calls):
    """装配 navigate_to_task 寻路段依赖（到达桩失败返回，不触达领取段）。"""
    monkeypatch.setattr(xuanshu, "time", _GoneClock())
    monkeypatch.setattr(xuanshu, "is_in_battle", lambda win: False)
    monkeypatch.setattr(xuanshu, "close_scene_panels",
                        lambda win, *a, **k: calls.append("close_panels"))
    monkeypatch.setattr(xuanshu, "human_click",
                        lambda win, x, y: calls.append("click_map_point"))
    monkeypatch.setattr(xuanshu.game_map, "read_map_position", lambda win: pos)
    monkeypatch.setattr(xuanshu.game_map, "open_mini_map", lambda win: (True, "ok"))
    monkeypatch.setattr(xuanshu.game_map, "open_mini_map_by_name",
                        lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(xuanshu.game_map, "is_mini_map_open", lambda win: False)
    monkeypatch.setattr(xuanshu.game_map, "close_mini_map",
                        lambda *a, **k: calls.append("close_mini_map"))
    monkeypatch.setattr(xuanshu, "wait_arrive", lambda win: (False, "到达桩未完成"))


def test_navigate_to_task_cross_city_does_not_press_close(monkeypatch):
    """目标非坐标（TASK_MAP_POS 为空）：点完任务点不主动关小地图
    （等传送自关）→ 无关闭点击。"""
    calls = []
    monkeypatch.setattr(xuanshu, "TASK_MAP_POS", None)
    _patch_navigate_env(monkeypatch, ("长安", 100, 100), calls)
    ok, info, pre = xuanshu.navigate_to_task(_GuardWin())
    assert ok is False and info == "到达桩未完成" and pre is None
    assert calls == ["close_panels", "click_map_point"]


def test_navigate_to_task_in_city_closes_after_click(monkeypatch):
    """目标非坐标：在洛阳城点完任务点照旧主动清理（close_scene_panels）。"""
    calls = []
    monkeypatch.setattr(xuanshu, "TASK_MAP_POS", None)
    _patch_navigate_env(monkeypatch, ("洛阳城", 100, 100), calls)
    ok, info, pre = xuanshu.navigate_to_task(_GuardWin())
    assert ok is False and info == "到达桩未完成" and pre is None
    assert calls == ["close_panels", "click_map_point", "close_panels"]


def test_navigate_to_task_coord_nav_uses_task_coord(monkeypatch):
    """目标为坐标（默认配置）：走 map_nav 坐标点击，不点固定像素任务点。"""
    calls = []
    _patch_navigate_env(monkeypatch, ("长安", 100, 100), calls)

    def _start(win, map_name, x, y, log_fn=None, on_map_open=None):
        calls.append(("nav", map_name, x, y))
        return False, "导航桩失败", None

    monkeypatch.setattr(xuanshu.map_nav, "start_navigation", _start)
    ok, info, pre = xuanshu.navigate_to_task(_GuardWin())
    assert ok is False and info == "导航桩失败" and pre is None
    assert ("nav", xuanshu.LUOYANG_CITY, *xuanshu.TASK_MAP_POS) in calls
    assert "click_map_point" not in calls  # 不再走固定像素点击


# ---- 战斗结束补点恢复（battle_resume_reclick，五环 2026-11-14 用户规则） ----
# 五环点任务链接发起的自动寻路会被战斗打断：正常情况胜利推进使子目标
# 链接变化、follow 点新链接；异常情况（战败「你输了」/遭遇战打断后未
# 恢复）战斗结束但签名不变，旧实现会空等到跟踪超时。开启后战斗线程
# 确认结束起宽限 BATTLE_RECLICK_GRACE 秒等面板更新，仍未变化且人物
# 连续站定 BATTLE_RECLICK_STILL 秒时补点任务链接重新寻路（重新进入
# 战斗），每次战斗结束至多 BATTLE_RECLICK_MAX 次。

class _StaticWin:
    """固定像素帧的窗口桩（位置区不变 = 人物站定）。"""

    def __init__(self):
        self.img = _pos_frame(0)

    def capture(self, force_activate=False):
        return self.img


class _MovingWin:
    """逐次生成位置区移动方块的窗口桩（人物在走，站定计时不累积）。"""

    def __init__(self):
        self.n = 0

    def capture(self, force_activate=False):
        self.n += 1
        return _pos_frame(self.n * 20)


def _patch_follow_reclick_env(monkeypatch, battle_seq):
    """装配 follow_task 战后补点场景：固定任务签名 + 战斗帧序列。

    battle_seq：内层轮询按序消费的战斗帧布尔序列（耗尽后恒 False）。
    返回 (clock, clicks, state)：clicks 记录 track_task 调用时刻，
    state["done"] 在第二次点击（补点）后置位，随后 find_task 判任务
    消失让 follow 走完成路径返回。
    """
    import numpy as np
    clock = _GoneClock()
    state = {"done": False}
    clicks = []
    battle = {"n": 0}
    task = {"title": "五环[五环]",
            "lines": [("去找大唐境内(223,21)武痴", None)], "text": "五环"}

    def _is_battle_frame(img):
        n = battle["n"]
        battle["n"] += 1
        return battle_seq[n] if n < len(battle_seq) else False

    def _track(win, title, **k):
        clicks.append(clock.t)
        if len(clicks) >= 2:
            state["done"] = True
        return True, "已点击"

    monkeypatch.setattr(engine, "time", clock)
    # PositionStillness 的时间取 dialog_common 模块命名空间（站定计时与
    # 假时钟同源，否则真实时间差恒 ~0 永不满足站定时长）
    monkeypatch.setattr(dialog_common, "time", clock)
    monkeypatch.setattr(engine, "log", lambda *a, **k: None)
    monkeypatch.setattr(engine, "battle_watch_in_battle", lambda: False)
    monkeypatch.setattr(engine, "is_in_battle", lambda win: False)
    monkeypatch.setattr(engine, "is_in_battle_frame", _is_battle_frame)
    # 组号模块整体打桩（不触发真实的 Tab 枚举/切 Tab 链路）
    monkeypatch.setattr(engine, "tab_group", type(
        "T", (), {"pass_active": False,
                  "active": staticmethod(lambda: False),
                  "on_leader_screen": staticmethod(lambda win: True),
                  "note_off_leader": staticmethod(lambda *a: None)}))
    monkeypatch.setattr(engine.task_tracker, "ocr_follow",
                        lambda img: ([], None))
    monkeypatch.setattr(engine.task_tracker, "group_tasks",
                        lambda items, xmax=0: items)
    monkeypatch.setattr(engine.task_tracker, "panel_row_xmax",
                        lambda img_np: 400)
    monkeypatch.setattr(engine.task_tracker, "find_task",
                        lambda tasks, title: None if state["done"] else task)
    monkeypatch.setattr(engine.task_tracker, "task_signature",
                        lambda t: "五环五环|去找大唐境内武痴")
    monkeypatch.setattr(engine.task_tracker, "track_task", _track)
    monkeypatch.setattr(engine.task_tracker, "track_content_region",
                        lambda img_np: None)
    monkeypatch.setattr(engine.game_map, "ocr_region",
                        lambda img, region: ([], np.zeros_like(np.asarray(img))))
    monkeypatch.setattr(engine, "dialog_ocr_skip", lambda img, win=None: True)
    monkeypatch.setattr(engine, "_handle_dialogs", lambda *a, **k: False)
    monkeypatch.setattr(engine, "_confirm_task_gone",
                        lambda *a, **k: state["done"])
    monkeypatch.setattr(engine, "_task_gone_dialog_guard",
                        lambda *a, **k: False)
    monkeypatch.setattr(engine, "_maybe_sheyaoxiang", lambda win: None)
    monkeypatch.setattr(engine.app_utils, "mark_track_walk", lambda: None)
    monkeypatch.setattr(engine.debug_overlay, "set_phase", lambda *a: None)
    return clock, clicks, state


def test_follow_battle_end_reclick_when_task_unchanged(monkeypatch):
    """战斗结束、任务签名不变且人物站定 → 宽限期后补点任务链接恢复寻路。

    用户 2026-11-14 规则：异常情况（战败/遭遇战打断寻路）战斗结束后
    寻路没有变，也需要点击重新寻路重新进入战斗。
    """
    win = _StaticWin()
    clock, clicks, _state = _patch_follow_reclick_env(
        monkeypatch, [True] * 4)
    ok, info = engine.follow_task(win, "五环", timeout=60,
                                  prefix="五环", battle_resume_reclick=True)
    assert ok is True, info
    assert len(clicks) == 2, f"应补点一次：{clicks}"
    # 内层首轮 t=0.5 起为战斗帧，4 轮后 t=2.5 战斗线程确认结束；
    # 补点须在宽限期之后（等胜利推进的面板更新）
    assert clicks[1] >= 2.5 + engine.BATTLE_RECLICK_GRACE - 1e-9


def test_follow_battle_end_no_reclick_while_walking(monkeypatch):
    """战斗结束后人物仍在移动（寻路正常恢复）→ 不补点：站定才是
    寻路中断的直接信号，移动中补点会白白重排寻路。"""
    win = _MovingWin()
    clock, clicks, _state = _patch_follow_reclick_env(
        monkeypatch, [True] * 4)
    ok, info = engine.follow_task(win, "五环", timeout=20,
                                  prefix="五环", battle_resume_reclick=True)
    assert ok is False
    assert "无变化（超时）" in info
    assert len(clicks) == 1, f"移动中不应补点：{clicks}"


def test_follow_battle_reclick_default_uses_unified_stall_watchdog(
        monkeypatch):
    """默认走统一站定看门狗（≥STALL_RECHECK_SECONDS），不再是永不补点。

    battle_resume_reclick 仍是战后的快速通道（宽限 8s + 站定 3s）；
    2026-12-15 统一后未开启它的任务由函数级看门狗兜底：战后站定
    15s 且签名不变同样补点任务链接，不再空等到跟踪超时。
    """
    win = _StaticWin()
    clock, clicks, _state = _patch_follow_reclick_env(
        monkeypatch, [True] * 4)
    ok, info = engine.follow_task(win, "五环", timeout=20, prefix="五环")
    assert ok is True, info
    assert len(clicks) == 2, f"统一看门狗应补点一次：{clicks}"
    assert clicks[1] >= engine.STALL_RECHECK_SECONDS - 1e-9
