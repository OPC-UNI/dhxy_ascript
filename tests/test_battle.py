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


# ---- 战斗帧判定（真实模板 + 条带语义） ----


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


# ---- 战斗结束证据推进（_end_poll_advance：坐标快速结束信号 + 模板路径） ----

def test_end_poll_advance_pos_signal_shortcuts_end():
    """坐标可读（战斗实质结束）连续 2 轮询即确认，比模板路径（4 轮询）快。"""
    out = 0
    out, ended = battle._end_poll_advance(True, True, True, 60.0, out)
    assert (out, ended) == (1, False)
    out, ended = battle._end_poll_advance(True, True, True, 60.0, out)
    assert (out, ended) == (2, True)


# ---- 巫医选项定位 ----


# ---- 巫医检查节奏 ----


# ---- 巫医空闲 OCR 降级（2026-11-04：站立场景差分门恒击穿，空检降级限频） ----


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


def _wuyi_img_np(green_band):
    """构造巫医 OCR 帧：对话框区外置黑、指定条带内放亮绿选项文字。"""
    img_np = np.zeros((831, 1378, 3), dtype=np.uint8)
    l, t, r, b = green_band
    img_np[t:b, l:r] = (0, 186, 0)  # RGB 亮绿（与任务绿字同款）
    return img_np


WUYI_TEXT_XIULUO = "我是超级巫医，可以帮你医治召唤兽"
WUYI_TEXT_WUBEI = "召唤兽和坐骑都是上天赐给我们的好朋友，要好好对待它们，会保佑你的。"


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


def test_cancel_auto_frame_green_link_overrides_weak_gray(monkeypatch):
    """2026-11-28 捕捉环实机回归：取消自动灰模板=0.845，差 0.005 未达
    0.85 点击门（自动面板半透明、后景随战斗场景漂移，灰模板实测
    0.687~0.883），但面板「取消」绿字链接覆盖率 1.000——绿字路径须
    点击取消，否则自动战斗抢走捕捉操作（21:04:56 实机）。
    自动模板达标但取消链接/模板都未达可点击阈值：不盲点弱匹配坐标。"""
    clicks, logs = _cancel_auto_env(monkeypatch, {
        battle.AUTO_CANCEL_ICON: (0.845, (76, 780)),
        battle.AUTO_ICON: (1.000, (1341, 678)),
        battle.AUTO2_ICON: (0.435, (166, 40)),
    }, green=(1.000, (76, 780)))
    assert battle._cancel_auto_frame(object(), _battle_frame()) is True
    assert clicks == [(76, 780)]
    assert any("取消链接覆盖率" in m for _lv, m in logs)
    clicks, _logs = _cancel_auto_env(monkeypatch, {
        battle.AUTO_CANCEL_ICON: (0.40, (145, 780)),
        battle.AUTO_ICON: (1.000, (1341, 678)),
        battle.AUTO2_ICON: (0.435, (166, 40)),
    })
    assert battle._cancel_auto_frame(object(), _battle_frame()) is False
    assert clicks == []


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


# ---- 捕捉战斗计划：第 2 回合人物逃跑 + 召唤兽防御（用户 2026-11-27 规则） ----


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


def test_handle_battle_noop_actions_keeps_auto(monkeypatch):
    """战斗动作均设为「无」：进入第 1 回合不取消自动战斗，已在自动中
    直接保持并返回 auto_ok（用户 2026-12-26 规则）。"""
    import time as time_mod
    calls = []
    monkeypatch.setattr(battle.tab_group, "leader_battle_actions",
                        lambda: {"char": "无", "beast": "无"})
    monkeypatch.setattr(battle, "_wait_icon",
                        lambda win, icon, timeout, want_found=True: True)
    monkeypatch.setattr(battle, "is_in_battle", lambda win: True)
    monkeypatch.setattr(battle, "_cancel_auto_frame",
                        lambda w, img: calls.append("cancel") or True)
    monkeypatch.setattr(battle, "_cancel_auto",
                        lambda w: calls.append("cancel") or True)
    monkeypatch.setattr(battle, "_auto_panel_visible", lambda img: True)
    monkeypatch.setattr(battle, "_do_action",
                        lambda *a, **k: calls.append("action") or False)
    monkeypatch.setattr(battle, "_click_auto_button",
                        lambda *a, **k: calls.append("auto") or True)
    monkeypatch.setattr(battle, "log", lambda *a, **k: None)
    monkeypatch.setattr(time_mod, "sleep", lambda s: None)

    class _W:
        def capture(self, *a, **k):
            return _battle_frame()

    assert battle.handle_battle(_W()) == "auto_ok"
    assert calls == []  # 不取消自动、不做动作、不重复点自动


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


# ---- 洛阳城修理弹窗兜底（2026-12-01 用户规则） ----


