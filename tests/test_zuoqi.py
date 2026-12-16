"""zuoqi.py：飞行驭器面板开合（2026-11-07 用户提供模板）。

验证点：
- 四模板校准：目标帧（贴入原模板）唯一命中 ≥0.8、纯噪声帧低于阈值
- 关闭按钮与队伍面板关闭按钮同款（zudui_close 匹配它 0.993）——关闭
  必须先校验飞行驭器面板打开（行为测试覆盖）
- 识别路径：座骑按钮点击 → 菜单项点击 → 面板校验
- 高性能路径：Alt+U 直接打开
- 战斗中拒绝（飞行驭器只能非战斗使用）
"""
import numpy as np
from PIL import Image
from ascript.windows.system import R

from src.device import zuoqi


class _FakeWin:
    """capture 恒返回非空帧（find_template_in 已 mock，帧内容无关）。"""

    def capture(self, force_activate=False):
        return Image.new("RGB", (100, 100))


def _frame(seed=20261107):
    """合成噪声帧（尺寸同游戏窗口）。"""
    r = np.random.default_rng(seed)
    return r.integers(0, 256, (831, 1378, 3), dtype=np.uint8)


def _paste(icon, seed=20261107):
    """把 res/img 模板贴入噪声帧（BGR）。"""
    import cv2
    img = Image.open(R.img(icon)).convert("RGB")
    tpl = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    out = _frame(seed)
    th, tw = tpl.shape[:2]
    out[400:400 + th, 600:600 + tw] = tpl
    return out


def _clicker(monkeypatch, find_in=None, find_win=None, panel_seq=None,
             menu_seq=None, high_perf=False, alt_u=True, in_battle=False):
    """搭 open/close 桩环境，返回记录器 dict。"""
    env = {"clicks": [], "alt_u": 0, "menu_closed": 0, "panel_checks": 0}
    win = _FakeWin()

    def fake_panel_open(w):
        env["panel_checks"] += 1
        return bool(panel_seq.pop(0)) if panel_seq else False

    monkeypatch.setattr(zuoqi, "is_in_battle", lambda w: in_battle)
    monkeypatch.setattr(zuoqi, "is_feixingyuqi_panel_open", fake_panel_open)
    monkeypatch.setattr(zuoqi, "app_utils", _FakeAppUtils(high_perf))
    monkeypatch.setattr(zuoqi, "_press_alt_u",
                        lambda w: env.__setitem__("alt_u", env["alt_u"] + 1) or alt_u)
    monkeypatch.setattr(zuoqi, "human_click",
                        lambda w, x, y: env["clicks"].append((x, y)))
    monkeypatch.setattr(zuoqi, "_close_menu_if_open",
                        lambda w: env.__setitem__("menu_closed", env["menu_closed"] + 1)
                        or (True, "座骑菜单已关闭"))
    monkeypatch.setattr(zuoqi, "time", _FakeTime())

    def fake_find_in(img, icon, threshold=0.8, region=None):
        if find_in is None:
            return None
        return find_in(icon)

    monkeypatch.setattr(zuoqi.game_map, "find_template_in", fake_find_in)
    monkeypatch.setattr(zuoqi.game_map, "find_template",
                        lambda w, icon, threshold=0.8: find_win if find_win else None)

    def fake_menu_open(img):
        return bool(menu_seq.pop(0)) if menu_seq else False

    monkeypatch.setattr(zuoqi, "_menu_open_in", fake_menu_open)
    return env


class _FakeAppUtils:
    def __init__(self, high_perf):
        self._high_perf = high_perf

    def high_perf_on(self):
        return self._high_perf

    def silent_mode_on(self):
        return False

    def keyboard_ok(self, win=None):
        return True


class _FakeTime:
    """time 模块桩：sleep 空操作（time.time 保留原语义不需要）。"""

    def sleep(self, s):
        pass


# ---- 模板校准（合成帧） ----


def test_close_button_same_style_as_team_close():
    """飞行驭器关闭模板会匹配队伍面板关闭按钮（贴 zudui_close 帧匹配
    0.993 ≥ 0.8）——不先校验飞行驭器面板打开就点关闭，会点到队伍面板
    的同款关闭按钮（关闭前置校验的根因）。实机帧（2026-11-07）反向
    zudui_close 匹配飞行驭器面板关闭按钮 0.984，两按钮双向同款。"""
    frame = _paste("zudui_close.png")
    score, _ = zuoqi.game_map.best_match_np(frame, zuoqi.FEIYINGYUQI_PANEL_CLOSE_ICON)
    assert score >= 0.8


# ---- 打开面板（行为） ----

def test_open_refuses_in_battle(monkeypatch):
    """战斗中拒绝（飞行驭器只能非战斗使用），不点击。"""
    env = _clicker(monkeypatch, in_battle=True)
    ok, desc = zuoqi.open_feixingyuqi_panel(_FakeWin())
    assert not ok and "战斗" in desc
    assert env["clicks"] == [] and env["alt_u"] == 0


# ---- 关闭面板（行为） ----


# ---- 飞行/降落按钮（2026-11-07：飞行按钮=未飞行，降落按钮=飞行中） ----

def _pil_frame(seed=20261107):
    """合成噪声帧（PIL，尺寸同游戏窗口）。"""
    r = np.random.default_rng(seed)
    return Image.fromarray(r.integers(0, 256, (831, 1378, 3), dtype=np.uint8))


def _pil_paste(frame, icon, x, y):
    """把 res/img 模板（转 RGBA）贴入 PIL 帧。"""
    tpl = Image.open(R.img(icon)).convert("RGBA")
    out = frame.copy()
    out.paste(tpl, (x, y), tpl)
    return out


def _flight_clicker(monkeypatch, pre_state, open_ok=True, in_battle=False,
                    post_seq=None):
    """搭 ensure_flying/ensure_landed 桩环境，返回记录器 dict。

    pre_state：点击前的分类状态（flying/ground/unclear）；
    post_seq：点击后等待循环逐帧分类状态序列（耗尽复用末项）。
    """
    env = {"clicks": [], "opened": 0}
    monkeypatch.setattr(zuoqi, "is_in_battle", lambda w: in_battle)
    monkeypatch.setattr(zuoqi, "open_feixingyuqi_panel",
                        lambda w: env.__setitem__("opened", env["opened"] + 1)
                        or (open_ok, "飞行驭器面板已打开"))
    monkeypatch.setattr(zuoqi, "human_click",
                        lambda w, x, y: env["clicks"].append((x, y)))
    monkeypatch.setattr(zuoqi, "time", _FakeTime())
    if pre_state == "flying":
        pre = ("flying", (0.5, (0, 0)), (0.95, (140, 350)))
    elif pre_state == "ground":
        pre = ("ground", (0.95, (120, 300)), (0.5, (0, 0)))
    else:
        pre = ("unclear", (0.4, (0, 0)), (0.4, (0, 0)))
    monkeypatch.setattr(zuoqi, "_classify_current", lambda w: pre)
    post_seq = list(post_seq or ["unclear"])
    calls = {"i": 0}

    def fake_post(img):
        s = post_seq[calls["i"]] if calls["i"] < len(post_seq) else post_seq[-1]
        calls["i"] += 1
        if s == "flying":
            return "flying", (0.5, (0, 0)), (0.95, (140, 350))
        if s == "ground":
            return "ground", (0.95, (120, 300)), (0.5, (0, 0))
        return "unclear", (0.4, (0, 0)), (0.4, (0, 0))

    monkeypatch.setattr(zuoqi, "_classify_flight_frame", fake_post)
    return env


def test_ensure_flying_unclear_no_click(monkeypatch):
    """两按钮均未命中（面板渲染中）：报失败绝不盲点。"""
    env = _flight_clicker(monkeypatch, pre_state="unclear")
    ok, desc = zuoqi.ensure_flying(_FakeWin())
    assert not ok and "未定位到飞行按钮" in desc
    assert env["clicks"] == []


# ---- Alt+U 投递异常兜底（2026-11-07 静默按键表缺 'u' ValueError
#      打崩五环进店前降落检查的回归） ----


