"""battle.py：技能坐标解析、文案规范化、战斗帧判定、巫医选项定位。"""
import cv2
import numpy as np
from PIL import Image
from ascript.windows.system import R

from src.device import battle

from .conftest import make_bgr_frame, paste_template


def _make_noisy_pil(seed, w=1378, h=831):
    """合成 PIL 帧（随机噪声，与真实截帧同尺寸，差分必超门限）。"""
    r = np.random.default_rng(seed)
    return Image.fromarray(r.integers(0, 256, (h, w, 3), dtype=np.uint8))


def _tpl(icon):
    return cv2.imread(R.img(icon), cv2.IMREAD_COLOR)


# ---- 纯逻辑 ----

def test_char_skill_pos():
    assert battle.char_skill_pos("技能1-1") == battle.SKILL_GRID_ORIGIN
    assert battle.char_skill_pos("技能3-5") == (
        battle.SKILL_GRID_ORIGIN[0] + battle.SKILL_GRID_STEP[0] * 2,
        battle.SKILL_GRID_ORIGIN[1] + battle.SKILL_GRID_STEP[1] * 4)
    assert battle.char_skill_pos("技能0-1") is None
    assert battle.char_skill_pos("技能1-9") is None
    assert battle.char_skill_pos("自动") is None


# ---- 战斗帧判定（真实模板 + 条带语义） ----

def test_is_in_battle_frame_bar_hit(monkeypatch):
    """操作条按钮出现在底部条带内 → 判为战斗。"""
    monkeypatch.setattr(battle, "_last_full_check", 0.0)
    tpl = _tpl("fashu.png")
    frame = make_bgr_frame()
    l, t, r, b = battle._bar_band(frame)
    frame = paste_template(frame, tpl, (l + r) // 2, (t + b) // 2)
    assert battle.is_in_battle_frame(frame)


def test_is_in_battle_frame_plain(monkeypatch):
    monkeypatch.setattr(battle, "_last_full_check", 0.0)
    assert not battle.is_in_battle_frame(make_bgr_frame())


def test_is_in_battle_frame_banner_hit(monkeypatch):
    """回合横幅命中 → 判为战斗（操作条隐藏的回合间隙）。"""
    monkeypatch.setattr(battle, "_last_full_check", 0.0)
    tpl = _tpl("round_banner.png")
    frame = make_bgr_frame()
    l, t, r, b = battle.BANNER_BAND
    frame = paste_template(frame, tpl, (l + r) // 2, (t + b) // 2)
    assert battle.is_in_battle_frame(frame)


def test_is_in_battle_frame_pil_banner_skips_button_match(monkeypatch):
    """PIL 帧横幅命中：在 PIL 裁条带上短路，不再跑操作条模板匹配。"""
    monkeypatch.setattr(battle, "_last_full_check", 0.0)
    tpl = _tpl("round_banner.png")
    frame = make_bgr_frame()
    l, t, r, b = battle.BANNER_BAND
    frame = paste_template(frame, tpl, (l + r) // 2, (t + b) // 2)
    pil = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))

    def _boom(*a, **k):
        raise AssertionError("横幅命中后不应再匹配操作条")

    monkeypatch.setattr(battle.game_map, "match_frame_multi", _boom)
    assert battle.is_in_battle_frame(pil)


# ---- 右侧动作栏阶段（8 按钮=人物 / 4 按钮=召唤兽，通用战斗接入） ----

def _paste_center(frame, tpl, center):
    """模板中心贴到指定坐标（paste_template 按左上角贴，这里换算）。"""
    return paste_template(frame, tpl,
                          center[0] - tpl.shape[1] // 2,
                          center[1] - tpl.shape[0] // 2)


def test_bar_phase_char_beast_and_eight_first():
    """8 按钮栏判人物、4 按钮栏判召唤兽；8 按钮必须优先判（4 按钮模板
    在人物栏上也能命中，先 4 后 8 会把人物阶段误判成召唤兽阶段）。"""
    l, t, r, b = battle.BATTLE_BAR_REGION
    center = ((l + r) // 2, (t + b) // 2)
    char_frame = _paste_center(make_bgr_frame(),
                               _tpl(battle.BATTLE_BAR_CHAR_ICON), center)
    assert battle.bar_phase(char_frame) == "char"
    beast_frame = _paste_center(make_bgr_frame(),
                                _tpl(battle.BATTLE_BAR_BEAST_ICON), center)
    assert battle.bar_phase(beast_frame) == "beast"
    assert battle.bar_phase(make_bgr_frame()) is None


class _PhaseWin:
    """按序返回帧的窗口替身（阶段轮询用）。"""

    def __init__(self, frames):
        self._frames = list(frames)
        self._i = 0

    def capture(self, *a, **k):
        f = self._frames[min(self._i, len(self._frames) - 1)]
        self._i += 1
        return f


def test_wait_bar_phase_returns_beast_frame(monkeypatch):
    """轮询到 4 按钮栏出现即返回该帧（供召唤兽动作定位复用）。"""
    monkeypatch.setattr(battle, "BAR_POLL_INTERVAL", 0.0)
    monkeypatch.setattr(battle, "is_in_battle_frame", lambda img: True)
    phases = iter([None, "char", "beast"])
    monkeypatch.setattr(battle, "bar_phase", lambda img: next(phases, "beast"))
    win = _PhaseWin([_battle_frame()] * 5)
    res, img, last, present = battle._wait_bar_phase(win, "beast", 5.0)
    assert res == "ok" and last == "beast" and present is True
    assert img is not None


def test_run_beast_stage_skips_when_char_bar_persists(monkeypatch):
    """人物阶段一直不切换：不误点召唤兽按钮，超时记 WARN 跳过。"""
    msgs = []
    monkeypatch.setattr(battle, "log",
                        lambda m, level="INFO": msgs.append((level, m)))
    monkeypatch.setattr(battle, "_wait_bar_phase",
                        lambda win, want, timeout: ("timeout", None, "char", True))
    calls = []
    monkeypatch.setattr(battle, "_do_action",
                        lambda *a, **k: calls.append((a, k)) or True)
    assert battle._run_beast_stage(object(), "防御", round_no=1) is False
    assert calls == []  # 一次召唤兽操作都不发
    assert any(lv == "WARN" and "跳过召唤兽操作" in m for lv, m in msgs)


def test_run_beast_stage_acts_on_beast_bar(monkeypatch):
    monkeypatch.setattr(
        battle, "_wait_bar_phase",
        lambda win, want, timeout: ("ok", _battle_frame(), "beast", True))
    calls = []

    def _do(_win, action, label, frame=None, round_no=None):
        calls.append((action, label, round_no))
        return True
    monkeypatch.setattr(battle, "_do_action", _do)
    assert battle._run_beast_stage(object(), "防御", round_no=2) is True
    assert calls == [("防御", "召唤兽", 2)]


def test_run_beast_stage_falls_back_when_phase_unknown(monkeypatch):
    """阶段模板未命中但操作条在场（旧布局/渲染差异）：保持旧行为尝试。"""
    monkeypatch.setattr(
        battle, "_wait_bar_phase",
        lambda win, want, timeout: ("timeout", None, None, True))
    calls = []
    monkeypatch.setattr(battle, "_do_action",
                        lambda *a, **k: calls.append((a, k)) or True)
    assert battle._run_beast_stage(object(), "防御", round_no=1) is True
    assert len(calls) == 1


# ---- 战斗结束证据推进（_end_poll_advance：坐标快速结束信号 + 模板路径） ----

def test_end_poll_advance_pos_signal_shortcuts_end():
    """坐标可读（战斗实质结束）连续 2 轮询即确认，比模板路径（4 轮询）快。"""
    out = 0
    out, ended = battle._end_poll_advance(True, True, True, 60.0, out)
    assert (out, ended) == (1, False)
    out, ended = battle._end_poll_advance(True, True, True, 60.0, out)
    assert (out, ended) == (2, True)


def test_end_poll_advance_pos_on_scene_frame_shortcuts_end():
    """场景帧坐标可读（模板已先恢复的设备形态）连续 2 轮询同样快速确认。

    实测 2026-11-06：模板与坐标几乎同时恢复，坐标证据只挂在战斗帧上
    时永远不会累积（胜利画面不再匹配战斗模板），结束仍走 4 轮询模板
    路径——坐标证据必须覆盖非战斗帧。
    """
    out, ended = battle._end_poll_advance(True, False, True, 60.0, 0)
    assert (out, ended) == (1, False)
    out, ended = battle._end_poll_advance(True, False, True, 60.0, out)
    assert (out, ended) == (2, True)


def test_end_poll_advance_pos_signal_resets_when_unreadable():
    """坐标证据中断（战斗帧坐标不可读）即清零，防战斗画面 OCR 噪声累计。"""
    out, ended = battle._end_poll_advance(True, True, True, 60.0, 0)
    assert (out, ended) == (1, False)
    out, ended = battle._end_poll_advance(True, True, False, 60.0, out)
    assert (out, ended) == (0, False)


def test_end_poll_advance_pos_gated_before_min_elapsed():
    """进场未满 BATTLE_END_POS_AFTER：坐标可读也不作证据（开场过渡帧防误判）。"""
    out, ended = battle._end_poll_advance(
        True, True, True, battle.BATTLE_END_POS_AFTER - 1, 0)
    assert (out, ended) == (0, False)


def test_end_poll_advance_template_path_needs_four():
    """模板路径：连续 4 轮询非战斗帧才确认（回合间隙防抖窗口保持）。"""
    out = 0
    for _ in range(battle.BATTLE_END_CONFIRM_POLLS - 1):
        out, ended = battle._end_poll_advance(True, False, False, 0.0, out)
        assert not ended
    out, ended = battle._end_poll_advance(True, False, False, 0.0, out)
    assert ended


def test_end_poll_advance_template_reset_on_battle_frame():
    """模板证据被战斗帧打断即清零（回合间隙横幅复现不误判结束）。"""
    out, _ = battle._end_poll_advance(True, False, False, 0.0, 0)
    assert out == 1
    out, ended = battle._end_poll_advance(True, True, False, 60.0, out)
    assert (out, ended) == (0, False)


def test_end_poll_advance_not_in_battle_always_clear():
    """未在战斗：任何输入都不累积证据（开场帧防提前结束）。"""
    out, ended = battle._end_poll_advance(False, False, True, 0.0, 3)
    assert (out, ended) == (0, False)


def test_end_poll_advance_mixed_evidence_shares_counter():
    """坐标证据与模板证据共享计数：坐标 1 次 + 非战斗帧 3 次 = 模板 4 次确认。"""
    out, ended = battle._end_poll_advance(True, True, True, 60.0, 0)
    assert (out, ended) == (1, False)
    for _ in range(battle.BATTLE_END_CONFIRM_POLLS - 1):
        out, ended = battle._end_poll_advance(True, False, False, 0.0, out)
    assert ended


# ---- 巫医选项定位 ----

def test_find_wuyi_option():
    img_np = np.zeros((831, 1378, 3), dtype=np.uint8)
    # 选项绿字块（x≥PANEL_MAX_X 的对话框区域）
    img_np[400:440, 500:800] = (0, 186, 0)
    items = [("全部医治和修复", [500, 400, 800, 440], 0.96)]
    cx, cy = battle.find_wuyi_option(items, img_np)
    assert 500 <= cx <= 800 and 400 <= cy <= 440


def test_find_wuyi_option_rejects_panel_side():
    """追踪面板侧（x<PANEL_MAX_X）的同文案行不得被点击。"""
    img_np = np.zeros((831, 1378, 3), dtype=np.uint8)
    img_np[400:440, 10:300] = (0, 186, 0)
    items = [("全部医治和修复", [10, 400, 300, 440], 0.96)]
    assert battle.find_wuyi_option(items, img_np) is None


# ---- 巫医检查节奏 ----

def test_wuyi_check_interval_post_battle_window():
    """战后高发窗口内 → 2s 高频。"""
    now = 100.0
    assert battle._wuyi_check_interval(now, now - 5.0, 0.0) \
        == battle.WUYI_CHECK_INTERVAL


def test_wuyi_check_interval_expected_window():
    """主流程点 NPC 后预期窗口内 → 2s 高频（战后窗口已过）。"""
    now = 100.0
    assert battle._wuyi_check_interval(now, now - 20.0, now - 5.0) \
        == battle.WUYI_CHECK_INTERVAL


def test_wuyi_check_interval_idle():
    """两窗口之外（含预期窗口过期）→ 10s 兜底。"""
    now = 100.0
    assert battle._wuyi_check_interval(now, now - 20.0, 0.0) \
        == battle.WUYI_IDLE_CHECK_INTERVAL
    assert battle._wuyi_check_interval(now, now - 20.0, now - 16.0) \
        == battle.WUYI_IDLE_CHECK_INTERVAL


def test_wuyi_check_interval_fast_idle():
    """非队长保持模式（wuyi_fast_idle）→ 空闲节奏提升到 2s。"""
    old = battle.wuyi_fast_idle
    battle.wuyi_fast_idle = True
    try:
        now = 100.0
        assert battle._wuyi_check_interval(now, now - 20.0, 0.0) \
            == battle.WUYI_CHECK_INTERVAL
    finally:
        battle.wuyi_fast_idle = old


# ---- 巫医空闲 OCR 降级（2026-11-04：站立场景差分门恒击穿，空检降级限频） ----

def test_wuyi_ocr_gate_not_degraded_passes(monkeypatch):
    monkeypatch.setattr(battle, "_wuyi_degraded", False)
    assert battle._wuyi_ocr_gate(100.0, idle=True)


def test_wuyi_ocr_gate_window_not_throttled(monkeypatch):
    """窗口期检查（idle=False）不受降级限频。"""
    monkeypatch.setattr(battle, "_wuyi_degraded", True)
    monkeypatch.setattr(battle, "_wuyi_last_ocr", 100.0)
    assert battle._wuyi_ocr_gate(100.5, idle=False)


def test_wuyi_ocr_gate_degraded_idle_throttled(monkeypatch):
    """降级态空闲检查：兜底间隔内跳过，达间隔放行。"""
    monkeypatch.setattr(battle, "_wuyi_degraded", True)
    monkeypatch.setattr(battle, "_wuyi_last_ocr", 100.0)
    assert not battle._wuyi_ocr_gate(100.0 + battle.WUYI_DEGRADE_RECHECK - 0.1,
                                     idle=True)
    assert battle._wuyi_ocr_gate(100.0 + battle.WUYI_DEGRADE_RECHECK, idle=True)


def test_wuyi_noise_streak_degrades_and_recovers(monkeypatch):
    """空闲连续空检 → 降级（兜底间隔内跳过 OCR）→ 命中文案恢复。"""
    battle._wuyi_prev_roi = None
    battle._wuyi_degraded = False
    battle._wuyi_noise_streak = 0
    battle._wuyi_last_ocr = 0.0
    battle._wuyi_option_missing_warned = False
    battle._wuyi_pos_by_key.clear()  # 无缓存走识别路径
    clock = [100.0]
    monkeypatch.setattr(battle.time, "time", lambda: clock[0])
    ocr_n = [0]
    items_slot = [[]]
    monkeypatch.setattr(battle.game_map, "ocr_regions",
                        lambda img, regions: (ocr_n.__setitem__(0, ocr_n[0] + 1)
                                              or (list(items_slot[0]), None)))
    # 命中后选项定位与点击打桩：只验证降级恢复，不实际点击
    monkeypatch.setattr(battle, "find_wuyi_option", lambda items, img_np: None)
    seed = [0]

    def check():
        seed[0] += 1
        return battle._handle_wuyi_dialog(object(), img=_make_noisy_pil(seed[0]),
                                          idle=True)

    for _ in range(battle.WUYI_DEGRADE_STREAK):  # 连续空检喂满降级
        assert check() is False
    assert ocr_n[0] == battle.WUYI_DEGRADE_STREAK
    assert battle._wuyi_degraded is True
    clock[0] += 0.5
    assert check() is False                  # 降级态兜底间隔内：跳过 OCR
    assert ocr_n[0] == battle.WUYI_DEGRADE_STREAK
    clock[0] += battle.WUYI_DEGRADE_RECHECK  # 达兜底间隔：重查一次
    assert check() is False
    assert ocr_n[0] == battle.WUYI_DEGRADE_STREAK + 1
    items_slot[0] = [("我是超级巫医，可以帮你医治召唤兽",
                      [500, 400, 800, 440], 0.96)]
    clock[0] += battle.WUYI_DEGRADE_RECHECK  # 降级态：达兜底间隔才 OCR
    assert check() is False                  # 命中文案：恢复快节奏
    assert battle._wuyi_degraded is False
    assert battle._wuyi_noise_streak == 0


def test_handle_wuyi_dialog_reuses_frame(monkeypatch):
    """img 传入时复用轮询帧：不二次截窗（win 无 capture 属性即证）。"""
    battle._wuyi_prev_roi = None
    battle._wuyi_option_missing_warned = False
    battle._wuyi_degraded = False
    battle._wuyi_noise_streak = 0
    monkeypatch.setattr(battle.game_map, "ocr_regions",
                        lambda img, regions: ([], None))
    assert battle._handle_wuyi_dialog(object(), img=_make_noisy_pil(1)) is False


def test_wuyi_click_degrades_immediately(monkeypatch):
    """点击「全部医治和修复」成功 → 立即降级（无需再空检 4 次）。"""
    battle._wuyi_prev_roi = None
    battle._wuyi_option_missing_warned = False
    battle._wuyi_degraded = False
    battle._wuyi_noise_streak = 0
    battle._wuyi_pos_by_key.clear()  # 无缓存走识别路径
    clicks = []
    monkeypatch.setattr(battle, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(battle, "move_away", lambda win: None)
    monkeypatch.setattr(battle.game_map, "ocr_regions",
                        lambda img, regions: (
                            [("我是超级巫医，可以帮你医治召唤兽",
                              [500, 300, 900, 340], 0.96)], None))
    # 选项定位打桩（真实定位另有 test_find_wuyi_option 覆盖）
    monkeypatch.setattr(battle, "find_wuyi_option",
                        lambda items, img_np: (650, 420))
    assert battle._handle_wuyi_dialog(object(), img=_make_noisy_pil(1)) is True
    assert clicks == [(650, 420)]           # 选项中心被点击
    assert battle._wuyi_degraded is True    # 点击成功即降级
    assert battle._wuyi_noise_streak == battle.WUYI_DEGRADE_STREAK


def _wuyi_img_np(green_band):
    """构造巫医 OCR 帧：对话框区外置黑、指定条带内放亮绿选项文字。"""
    img_np = np.zeros((831, 1378, 3), dtype=np.uint8)
    l, t, r, b = green_band
    img_np[t:b, l:r] = (0, 186, 0)  # RGB 亮绿（与任务绿字同款）
    return img_np


WUYI_TEXT_XIULUO = "我是超级巫医，可以帮你医治召唤兽"
WUYI_TEXT_WUBEI = "召唤兽和坐骑都是上天赐给我们的好朋友，要好好对待它们，会保佑你的。"


def test_wuyi_click_uses_cached_position(monkeypatch):
    """高性能直点：同弹窗缓存点条带内有绿字 → 直接点击，不重新识别选项。"""
    battle._wuyi_prev_roi = None
    battle._wuyi_option_missing_warned = False
    battle._wuyi_degraded = False
    battle._wuyi_noise_streak = 0
    battle._wuyi_pos_by_key.clear()
    battle.record_wuyi_option_pos((534, 408), WUYI_TEXT_XIULUO)
    clicks = []
    monkeypatch.setattr(battle, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(battle, "move_away", lambda win: None)
    img_np = _wuyi_img_np((494, 398, 574, 418))  # 缓存点周围绿字
    monkeypatch.setattr(battle.game_map, "ocr_regions",
                        lambda img, regions: (
                            [(WUYI_TEXT_XIULUO, [500, 300, 900, 340], 0.96)],
                            img_np))

    def _boom(*a, **k):
        raise AssertionError("有缓存不应再识别选项")

    monkeypatch.setattr(battle, "find_wuyi_option", _boom)
    assert battle._handle_wuyi_dialog(object(), img=_make_noisy_pil(1)) is True
    assert clicks == [(534, 408)]


def test_wuyi_click_cross_dialog_cache_not_reused(monkeypatch):
    """不同弹窗（不同文案）缓存互不复用：五倍弹窗不得直点修罗缓存坐标
    （2026-11-05 14:01:35 五倍直点修罗 (534,410) 教训）。"""
    battle._wuyi_prev_roi = None
    battle._wuyi_option_missing_warned = False
    battle._wuyi_degraded = False
    battle._wuyi_noise_streak = 0
    battle._wuyi_pos_by_key.clear()
    battle.record_wuyi_option_pos((534, 410), WUYI_TEXT_XIULUO)  # 修罗弹窗缓存
    clicks = []
    monkeypatch.setattr(battle, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(battle, "move_away", lambda win: None)
    img_np = _wuyi_img_np((610, 410, 690, 430))  # 五倍选项条带（另一位置）
    monkeypatch.setattr(battle.game_map, "ocr_regions",
                        lambda img, regions: (
                            [(WUYI_TEXT_WUBEI, [500, 300, 900, 340], 0.96)],
                            img_np))
    monkeypatch.setattr(battle, "find_wuyi_option",
                        lambda items, np_img: (650, 420))
    assert battle._handle_wuyi_dialog(object(), img=_make_noisy_pil(1)) is True
    assert clicks == [(650, 420)]               # 走识别流程，未复用修罗坐标
    assert battle.last_wuyi_option_pos == (650, 420)  # 全局最新坐标已刷新
    # 分键缓存：五倍键已建立、修罗键未被覆盖
    assert battle._wuyi_pos_by_key[battle._wuyi_cache_key(WUYI_TEXT_WUBEI)] \
        == (650, 420)
    assert battle._wuyi_pos_by_key[battle._wuyi_cache_key(WUYI_TEXT_XIULUO)] \
        == (534, 410)


def test_wuyi_cache_keyed_by_text_and_mode(monkeypatch):
    """缓存按（任务模式, 命中文案）分键：模式或文案不同均不得命中。"""
    battle._wuyi_pos_by_key.clear()
    monkeypatch.setattr(battle, "current_task_mode", lambda: "修罗")
    battle.record_wuyi_option_pos((534, 408), WUYI_TEXT_XIULUO)
    monkeypatch.setattr(battle, "current_task_mode", lambda: "五倍")
    assert battle._wuyi_cached_pt(
        _wuyi_img_np((494, 398, 574, 418)), WUYI_TEXT_XIULUO) is None  # 模式不同
    assert battle._wuyi_cached_pt(
        _wuyi_img_np((494, 398, 574, 418)), WUYI_TEXT_WUBEI) is None    # 文案不同
    battle.record_wuyi_option_pos((650, 420), WUYI_TEXT_WUBEI)
    assert battle._wuyi_cached_pt(
        _wuyi_img_np((610, 410, 690, 430)), WUYI_TEXT_WUBEI) == (650, 420)
    monkeypatch.setattr(battle, "current_task_mode", lambda: "修罗")
    assert battle._wuyi_cached_pt(
        _wuyi_img_np((494, 398, 574, 418)), WUYI_TEXT_XIULUO) == (534, 408)


def test_record_without_text_does_not_pollute_keyed_cache(monkeypatch):
    """无文案上下文的记录（旧调用方）只更新全局最新坐标，不进分键缓存。"""
    battle._wuyi_pos_by_key.clear()
    monkeypatch.setattr(battle, "current_task_mode", lambda: "修罗")
    battle.record_wuyi_option_pos((123, 456))
    assert battle.last_wuyi_option_pos == (123, 456)
    assert battle._wuyi_pos_by_key == {}


def test_wuyi_click_cache_green_check_still_guards(monkeypatch):
    """同弹窗缓存但条带无绿字（布局漂移/误场景）→ 走识别流程。"""
    battle._wuyi_prev_roi = None
    battle._wuyi_option_missing_warned = False
    battle._wuyi_degraded = False
    battle._wuyi_noise_streak = 0
    battle._wuyi_pos_by_key.clear()
    battle.record_wuyi_option_pos((534, 408), WUYI_TEXT_XIULUO)
    clicks = []
    monkeypatch.setattr(battle, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(battle, "move_away", lambda win: None)
    img_np = _wuyi_img_np((610, 410, 690, 430))  # 绿字不在缓存点条带
    monkeypatch.setattr(battle.game_map, "ocr_regions",
                        lambda img, regions: (
                            [(WUYI_TEXT_XIULUO, [500, 300, 900, 340], 0.96)],
                            img_np))
    monkeypatch.setattr(battle, "find_wuyi_option",
                        lambda items, np_img: (650, 420))
    assert battle._handle_wuyi_dialog(object(), img=_make_noisy_pil(1)) is True
    assert clicks == [(650, 420)]  # 绿字校验拦截缓存直点，识别结果被点击


def test_handle_hezi_reuses_frame(monkeypatch):
    """bgr 传入时复用轮询帧：开关全开且无盒子时不截窗。"""
    monkeypatch.setattr(battle, "current_task_mode", lambda: "修罗")
    monkeypatch.setattr(battle, "load_xiuluo_hezi", lambda: True)
    monkeypatch.setattr(battle.team, "known_leader", lambda: True)
    monkeypatch.setattr(battle.game_map, "match_frame_np", lambda *a, **k: None)
    assert battle._handle_hezi(object(), bgr=make_bgr_frame()) is False


# ---- 取消自动（自动中判定，2026-11-23 用户实机规则） ----

def _cancel_auto_env(monkeypatch, scores, green=(0.0, (0, 0))):
    """_cancel_auto_frame 测试环境：模板分数/绿字覆盖率打桩 + 点击/日志记录。"""
    clicks, logs = [], []
    monkeypatch.setattr(battle.game_map, "best_match_np",
                        lambda img, icon, region=None: scores.get(
                            icon, (0.0, (0, 0))))
    monkeypatch.setattr(battle.game_map, "match_green_link_shaped_np",
                        lambda img, icon, region=None: green)
    monkeypatch.setattr(battle, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(battle, "_park_mouse", lambda win: None)
    monkeypatch.setattr(battle, "_wait_auto_button", lambda win, t: True)
    monkeypatch.setattr(battle, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))
    return clicks, logs


def _battle_frame():
    return np.zeros((831, 1378, 3), dtype=np.uint8)


def test_cancel_auto_frame_either_template_reaches_threshold(monkeypatch):
    """用户实机场景（09:21:23）：取消自动=0.883、自动=1.000——两者任一
    达到 0.9 即自动中，须点击取消自动。旧「取消分数须高于自动分数」
    比较恒不成立，自动从未被取消。"""
    clicks, logs = _cancel_auto_env(monkeypatch, {
        battle.AUTO_CANCEL_ICON: (0.883, (76, 780)),
        battle.AUTO_ICON: (1.000, (1341, 678)),
        battle.AUTO2_ICON: (0.435, (166, 40)),
    })
    assert battle._cancel_auto_frame(object(), _battle_frame()) is True
    assert clicks == [(76, 780)]
    assert any("检测到自动战斗" in m for _lv, m in logs)


def test_cancel_auto_frame_never_clicks_unlocated_cancel(monkeypatch):
    """自动模板达标但取消模板未达可点击阈值：不盲点弱匹配坐标。"""
    clicks, _logs = _cancel_auto_env(monkeypatch, {
        battle.AUTO_CANCEL_ICON: (0.40, (145, 780)),
        battle.AUTO_ICON: (1.000, (1341, 678)),
        battle.AUTO2_ICON: (0.435, (166, 40)),
    })
    assert battle._cancel_auto_frame(object(), _battle_frame()) is False
    assert clicks == []


def test_cancel_auto_frame_high_cancel_alone_is_auto(monkeypatch):
    """取消自动模板单独 ≥0.9 同样判定自动中（自动按钮不可见时）。"""
    clicks, _logs = _cancel_auto_env(monkeypatch, {
        battle.AUTO_CANCEL_ICON: (0.95, (76, 780)),
        battle.AUTO_ICON: (0.36, (120, 40)),
        battle.AUTO2_ICON: (0.43, (166, 40)),
    })
    assert battle._cancel_auto_frame(object(), _battle_frame()) is True
    assert clicks == [(76, 780)]


def test_cancel_auto_frame_non_auto_quiet(monkeypatch):
    """明确非自动（两模板均远低于阈值）：不点击、不输出日志。"""
    clicks, logs = _cancel_auto_env(monkeypatch, {
        battle.AUTO_CANCEL_ICON: (0.39, (145, 780)),
        battle.AUTO_ICON: (0.36, (120, 40)),
        battle.AUTO2_ICON: (0.43, (166, 40)),
    })
    assert battle._cancel_auto_frame(object(), _battle_frame()) is False
    assert clicks == [] and logs == []


def test_cancel_auto_frame_green_link_overrides_weak_gray(monkeypatch):
    """2026-11-28 捕捉环实机回归：取消自动灰模板=0.845，差 0.005 未达
    0.85 点击门（自动面板半透明、后景随战斗场景漂移，灰模板实测
    0.687~0.883），但面板「取消」绿字链接覆盖率 1.000——绿字路径须
    点击取消，否则自动战斗抢走捕捉操作（21:04:56 实机）。"""
    clicks, logs = _cancel_auto_env(monkeypatch, {
        battle.AUTO_CANCEL_ICON: (0.845, (76, 780)),
        battle.AUTO_ICON: (1.000, (1341, 678)),
        battle.AUTO2_ICON: (0.435, (166, 40)),
    }, green=(1.000, (76, 780)))
    assert battle._cancel_auto_frame(object(), _battle_frame()) is True
    assert clicks == [(76, 780)]
    assert any("取消链接覆盖率" in m for _lv, m in logs)


def test_cancel_auto_frame_green_link_band_fallback(monkeypatch):
    """面板条带未命中时全带兜底（面板漂移保险），以全带结果点击。"""
    clicks, _logs = _cancel_auto_env(monkeypatch, {})
    calls = []

    def fake_match(img, icon, region=None):
        calls.append(region)
        return (0.2, (0, 0)) if region == battle.AUTO_PANEL_BAND \
            else (0.95, (76, 780))

    monkeypatch.setattr(battle.game_map,
                        "match_green_link_shaped_np", fake_match)
    assert battle._cancel_auto_frame(object(), _battle_frame()) is True
    assert calls[0] == battle.AUTO_PANEL_BAND
    assert clicks == [(76, 780)]


def test_cancel_auto_frame_band_green_vegetation_rejected(monkeypatch):
    """2026-12-03 天下无贼采药丛林图实机回归：面板条带 (0,660,360,831)
    同时覆盖世界场景，成片亮绿植被让纯覆盖率给 1.000，旧实现反复点击
    战场 @(192,670)/(200,670)。形状校验须拒绝实心绿块：不点击、不报
    检测到自动战斗（真实模板 + 合成帧走真实掩码匹配）。"""
    clicks, logs = [], []
    monkeypatch.setattr(battle.game_map, "best_match_np",
                        lambda img, icon, region=None: (0.0, (0, 0)))
    monkeypatch.setattr(battle, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(battle, "_park_mouse", lambda win: None)
    monkeypatch.setattr(battle, "_wait_auto_button", lambda win, t: True)
    monkeypatch.setattr(battle, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    frame[665:695, 100:260] = (0, 220, 0)  # 条带内成片亮绿（植被）
    assert battle._cancel_auto_frame(object(), frame) is False
    assert clicks == []
    assert not any("检测到自动战斗" in m for _lv, m in logs)


def test_cancel_auto_frame_weak_link_logs_unconfirmed(monkeypatch):
    """弱匹配日志不得再写「非自动状态」：操作条「自动」按钮自动/手动
    两态都在场（实机恒 1.000），其分数不构成非自动证据——2026-11-28
    用户按该日志排障被误导（实际自动中）。"""
    clicks, logs = _cancel_auto_env(monkeypatch, {
        battle.AUTO_CANCEL_ICON: (0.845, (76, 780)),
        battle.AUTO_ICON: (1.000, (1341, 678)),
        battle.AUTO2_ICON: (0.435, (166, 40)),
    }, green=(0.60, (76, 780)))
    assert battle._cancel_auto_frame(object(), _battle_frame()) is False
    assert clicks == []
    assert logs and "未确认自动状态" in logs[0][1]
    assert "非自动状态" not in logs[0][1]


# ---- 捕捉战斗计划：第 2 回合人物逃跑 + 召唤兽防御（用户 2026-11-27 规则） ----

def test_capture_plan_round2_flee_and_beast_defend(monkeypatch):
    """第 2 回合：人物「逃跑」后仍要给召唤兽点「防御」。

    实机 2026-11-27：19:17:19 点「逃跑」后旧实现只等人物操作条消失，
    而召唤兽操作条同样带 FASHU 图标，永远等不到消失，空耗到 30s 倒计时
    （19:18:00 才进下一回合）。用户规则：第 2 回合人物逃跑、召唤兽防御。
    """
    class _FakeTime:
        def sleep(self, _s):
            pass

        def time(self):
            return 0.0

    monkeypatch.setattr(battle, "time", _FakeTime())
    calls = []
    ended = {"n": 0}

    def _battle_ended(_win):
        ended["n"] += 1
        return ended["n"] >= 3  # 第 1、2 回合存活，循环第 3 次判定战斗结束

    monkeypatch.setattr(battle, "_battle_ended", _battle_ended)
    monkeypatch.setattr(battle, "_wait_icon",
                        lambda win, icon, timeout, want_found=True: want_found)
    monkeypatch.setattr(battle, "_cancel_auto", lambda win: None)
    monkeypatch.setattr(battle, "_cancel_auto_frame", lambda win, img: False)
    monkeypatch.setattr(battle, "_find_capture_target",
                        lambda win, names: (369, 429))
    monkeypatch.setattr(battle, "human_click",
                        lambda win, x, y, button="left": calls.append(
                            ("click", x, y)))
    monkeypatch.setattr(battle, "_click_template",
                        lambda win, icon: calls.append(("tpl", icon)) or True)

    def _do_action(_win, action, label, frame=None, round_no=None):
        calls.append(("act", action, label, round_no))
        return True

    monkeypatch.setattr(battle, "_do_action", _do_action)

    class _Win:
        def capture(self, force_activate=False, **kw):
            return _battle_frame()

    battle.set_battle_plan({"kind": "capture", "target_names": ("猴宝宝",)})
    try:
        battle._run_battle_plan(_Win(), battle.battle_plan())
    finally:
        battle.clear_battle_plan()

    assert ("tpl", battle.ZHUOBO_ICON) in calls
    assert ("act", "防御", "召唤兽", 1) in calls
    assert ("tpl", battle.TAOPAO_ICON) in calls          # 第 2 回合逃跑
    assert ("act", "防御", "召唤兽", 2) in calls          # 召唤兽防御（回归点）
    assert calls.index(("tpl", battle.TAOPAO_ICON)) \
        < calls.index(("act", "防御", "召唤兽", 2))


# ---- 队员配置动作：先等操作条再取消自动（2026-11-24 顺序修正） ----

class _FakeMemberWin:
    """队员动作测试用窗口：截帧返回固定战斗帧。"""

    def capture(self, *a, **k):
        return _battle_frame()


def _member_action_env(monkeypatch, *, bar_found, cancelled=True,
                       battle_alive=True, auto_clicked=True):
    """perform_member_actions 测试环境：记录关键调用顺序。"""
    import time as time_mod
    monkeypatch.setattr(time_mod, "sleep", lambda s: None)
    calls = []

    def _wait_icon(win, icon, timeout, want_found=True):
        calls.append(("wait_bar", want_found))
        return bar_found

    monkeypatch.setattr(battle, "_wait_icon", _wait_icon)
    # 阶段判定打桩：首帧人物阶段，召唤兽阶段等待直接命中
    monkeypatch.setattr(battle, "bar_phase", lambda img: "char")
    monkeypatch.setattr(battle, "_wait_bar_phase",
                        lambda win, want, timeout: ("ok", None, want, True))
    monkeypatch.setattr(
        battle, "_cancel_auto_frame",
        lambda w, img: (calls.append(("cancel_auto",)), cancelled)[1])
    monkeypatch.setattr(
        battle, "_do_action",
        lambda w, action, label, frame=None, round_no=None:
        (calls.append(("action", label, action)), True)[1])
    monkeypatch.setattr(battle, "_member_battle_alive",
                        lambda w: battle_alive)
    monkeypatch.setattr(
        battle, "_click_auto_button",
        lambda w: (calls.append(("click_auto",)), auto_clicked)[1])
    monkeypatch.setattr(battle, "_park_mouse", lambda w: None)
    return calls


def test_perform_member_actions_no_bar_never_cancels(monkeypatch):
    """操作条未出现（单回合战斗结束）：不得先取消自动——取消后既无
    操作条可操作、也点不回自动（2026-11-24 10:19 实机教训）。"""
    calls = _member_action_env(monkeypatch, bar_found=False)
    status = battle.perform_member_actions(
        _FakeMemberWin(), {"char": "攻击", "beast": "攻击"})
    assert status == "等不到操作条（未改动自动状态）"
    assert calls == [("wait_bar", True)]  # 只等操作条，未取消、未点自动


def test_perform_member_actions_bar_then_cancel_then_actions(monkeypatch):
    """操作条在场才取消自动，随后人物/召唤兽动作、最后点自动（与
    队长 handle_battle 同序）。"""
    calls = _member_action_env(monkeypatch, bar_found=True)
    status = battle.perform_member_actions(
        _FakeMemberWin(), {"char": "攻击", "beast": "攻击"})
    assert status == "已执行配置动作并点自动"
    assert calls[0] == ("wait_bar", True)
    assert calls[1] == ("cancel_auto",)
    assert ("action", "人物", "攻击") in calls
    assert ("action", "召唤兽", "攻击") in calls
    assert calls[-1] == ("click_auto",)


def test_perform_member_actions_battle_end_rearms_after_cancel(monkeypatch):
    """已取消自动后战斗提前结束：尽量点回自动，状态串说明补点来源。"""
    calls = _member_action_env(monkeypatch, bar_found=True, battle_alive=False)
    status = battle.perform_member_actions(
        _FakeMemberWin(), {"char": "攻击", "beast": "攻击"})
    assert status == "战斗已结束（已点回自动）"
    assert ("click_auto",) in calls


# ---- 后续场次进场调度：自动面板探测，未自动才重做操作（2026-11-29） ----

def _entry_env(monkeypatch, state=True, battle_ok=True, auto_ok=True):
    calls = []

    def _probe(win):
        calls.append(("probe", state))
        return state

    monkeypatch.setattr(battle, "_probe_auto_active", _probe)
    monkeypatch.setattr(battle, "_click_famen",
                        lambda win: calls.append("famen"))
    monkeypatch.setattr(
        battle, "handle_battle",
        lambda win: (calls.append("handle"),
                     "auto_ok" if battle_ok else "no_auto")[1])
    monkeypatch.setattr(
        battle, "_click_auto_once",
        lambda win, tag=None: (calls.append("auto"), auto_ok)[1])
    monkeypatch.setattr(
        battle, "_member_auto_pass_hook",
        lambda win, wait_auto, act_configured=False:
        calls.append(("member", wait_auto, act_configured)))
    return calls


def test_subsequent_entry_auto_on_does_not_repeat_actions(monkeypatch):
    """已在自动战斗且非例行场：不点自动、不重做操作（只付一次面板探测
    成本；每 5 场例行的点击见下一个用例）。"""
    calls = _entry_env(monkeypatch, state=True)
    for battle_no in (2, 3, 4, 5, 7):
        calls.clear()
        assert battle._subsequent_battle_entry(
            object(), battle_no, False) is False
        assert ("probe", True) in calls
        assert "handle" not in calls and "auto" not in calls


def test_subsequent_entry_fifth_battle_auto_on_clicks_auto(monkeypatch):
    """自动中 + 第 6 场（每 5 场例行，2026-11-30 用户规则）：点一次自动
    刷新剩余回合，随后同步组号队员（单号为空操作）。"""
    calls = _entry_env(monkeypatch, state=True)
    assert battle._subsequent_battle_entry(object(), 6, False) is False
    assert "handle" not in calls
    assert "auto" in calls
    assert calls.index("auto") < calls.index(("member", False, False))


def test_subsequent_entry_fifth_battle_no_auto_redoes_without_routine(
        monkeypatch):
    """第 6 场探测到未自动：只走重做路径（内部点自动），不叠加例行点击
    （2026-11-30 用户规则：碰撞时重新操作优先）。"""
    calls = _entry_env(monkeypatch, state=False)
    assert battle._subsequent_battle_entry(object(), 6, False) is False
    assert "handle" in calls
    assert "auto" not in calls


def test_subsequent_entry_no_auto_redoes_battle_actions(monkeypatch):
    """取消/自动两个面板模板都没命中：按战斗设置重做操作并点自动。

    重做走 handle_battle（法门与点自动都在其内），成功后组号队员补
    执行一次配置动作；不再额外单点自动或重复点法门。
    """
    calls = _entry_env(monkeypatch, state=False)
    assert battle._subsequent_battle_entry(object(), 3, False) is False
    assert "handle" in calls
    assert "auto" not in calls and "famen" not in calls
    assert ("member", True, True) in calls


def test_subsequent_entry_no_auto_failure_keeps_pending(monkeypatch):
    """重做后仍未挂上自动：返回 pending=True，下一场继续检测。"""
    calls = _entry_env(monkeypatch, state=False, battle_ok=False)
    assert battle._subsequent_battle_entry(object(), 3, False) is True
    assert not any(isinstance(c, tuple) and c[0] == "member" for c in calls)


def test_subsequent_entry_state_unknown_falls_back_to_auto_click(monkeypatch):
    """探测未判定（战斗结束/截图失败）：旧兜底，每 5 场点一次自动。"""
    calls = _entry_env(monkeypatch, state=None)
    battle._subsequent_battle_entry(object(), 6, False)
    assert "auto" in calls
    assert ("member", False, False) in calls


def test_auto_panel_visible_and_probe(monkeypatch):
    """自动面板判定：取消/自动任一绿字链接在场即自动中，两个都没有则
    不在；连续 3 轮未命中才判未在自动战斗（面板短暂闪烁不误判）。"""
    import time as time_mod
    monkeypatch.setattr(time_mod, "sleep", lambda s: None)
    monkeypatch.setattr(battle, "is_in_battle_frame", lambda img: True)
    l, t, r, b = battle.AUTO_PANEL_BAND
    center = ((l + r) // 2, (t + b) // 2)
    panel_frame = _paste_center(make_bgr_frame(),
                                _tpl(battle.AUTO_CANCEL_ICON), center)
    assert battle._auto_panel_visible(panel_frame) is True

    class _ProbeWin:
        def __init__(self, frame):
            self._frame = frame

        def capture(self, *a, **k):
            return self._frame

    assert battle._probe_auto_active(_ProbeWin(panel_frame)) is True
    assert battle._probe_auto_active(_ProbeWin(make_bgr_frame())) is False


def test_handle_hezi_battle_only_switch_gate(monkeypatch):
    """仅战斗模式：身份恒为未知，完全由「自动抢盒子」开关决定——
    关闭（默认）直接返回不匹配，打开才进入盒子识别。"""
    monkeypatch.setattr(battle, "current_task_mode", lambda: "仅战斗")
    monkeypatch.setattr(battle.team, "known_leader", lambda: None)
    state = {"on": False}
    monkeypatch.setattr(battle, "load_battle_only_hezi", lambda: state["on"])
    calls = []

    def _match(*a, **k):
        calls.append(1)
        return None

    monkeypatch.setattr(battle.game_map, "match_frame_np", _match)
    assert battle._handle_hezi(object(), bgr=make_bgr_frame()) is False
    assert calls == []  # 开关关闭：不匹配
    state["on"] = True
    assert battle._handle_hezi(object(), bgr=make_bgr_frame()) is False
    assert calls  # 开关打开：进入盒子识别


# ---- 洛阳城修理弹窗兜底（2026-12-01 用户规则） ----

def test_luoyang_position_cache():
    """位置缓存：洛阳城判定、超龄失效、None 不清除；与 repair 地名一致。"""
    from src.device import repair
    assert battle.LUOYANG_MAP == repair.LUOYANG
    battle.note_map_position(("洛阳城", 321, 110))
    assert battle.in_luoyang_recent()
    battle.note_map_position(("长安城", 1, 1))
    assert not battle.in_luoyang_recent()
    battle.note_map_position(None)  # 读取失败不清除最近已知位置
    assert not battle.in_luoyang_recent()
    battle.note_map_position(("洛阳城", 1, 1))
    assert battle.in_luoyang_recent(max_age=60)
    assert not battle.in_luoyang_recent(max_age=-1)  # 缓存超龄按未知
    battle._last_map_name = None
    battle._last_map_at = 0.0


def test_at_lunhuisi_notes_position_cache(monkeypatch):
    """归队轮询读到的位置顺带写入 battle 缓存（零额外 OCR 的喂数点）。"""
    from src.device import team
    frame = Image.new("RGB", (1378, 831))
    win = type("_Win", (), {
        "capture": staticmethod(lambda force_activate=False: frame)})
    monkeypatch.setattr(team.game_map, "read_map_position",
                        lambda w, img=None: ("洛阳城", 321, 110))
    battle._last_map_name = None
    battle._last_map_at = 0.0
    ok, _info = team._at_lunhuisi(win())
    assert ok is False                      # 洛阳城不在轮回司
    assert battle.in_luoyang_recent()       # 但位置缓存已写入
    battle._last_map_name = None
    battle._last_map_at = 0.0


def test_watch_loop_luoyang_repair_fallback(monkeypatch):
    """洛阳城非战斗分支：按 2s 节奏跑修理兜底，复用轮询帧（无任务流程
    的仅战斗窗口也能点掉队伍共享修理弹窗）。"""
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    polls = {"n": 0}

    def _abort_after_first():
        polls["n"] += 1
        return None if polls["n"] == 1 else "test-abort"

    repair_calls = []

    def _repair(win, img=None):
        repair_calls.append(img is frame)
        return False

    monkeypatch.setattr(battle, "session_abort_reason", _abort_after_first)
    monkeypatch.setattr(battle, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(battle, "load_auto_refill", lambda: False)
    monkeypatch.setattr(battle, "_handle_wuyi_dialog", lambda *a, **k: False)
    monkeypatch.setattr(battle, "_handle_hezi", lambda *a, **k: False)
    monkeypatch.setattr(battle, "_handle_repair_dialog", _repair)
    monkeypatch.setattr(battle.tab_group, "pass_active", False)
    monkeypatch.setattr(battle.tab_group, "on_leader_screen", lambda win: True)
    monkeypatch.setattr(battle, "log", lambda *a, **k: None)
    battle.note_map_position(("洛阳城", 321, 110))
    win = type("_Win", (), {
        "capture": staticmethod(lambda force_activate=False: frame)})
    battle.watch_loop(win())
    assert repair_calls == [True]  # 复用轮询帧、恰好一次
    battle._last_map_name = None
    battle._last_map_at = 0.0
