"""minigames/pochufengyin.py：破除封印（点击）/钓鱼·开采石头（长按）共用闭环控制。

覆盖各推进方式的控制语义：
- 纯长按（锁定持握）：按住后进入目标区间也继续按住（假定游戏锁定
  游标），仅冲出右缘余量才松开回落、回到 L 以下再按住；结束/战斗
  打断必须抬起
- 长按运输 + 短段长按维持（hold_catch，钓鱼/开采石头）：长按推过带上缘
  →松手回落→回 C 后短段长按/松手围绕 C 保持到窗口结束，倒计时 ≤3s 不停手
- 点击：走 human_click 连点，绝不使用长按通道
- 冲刺连点（mash）：rapid_click_burst 按每击推进量冲进目标带后维持泵
"""
import numpy as np

from src.minigames import pochufengyin


class _Hold:
    """MouseHold 替身：记录按下/抬起事件与当时的截图轮次（类级共享）。"""
    events = []

    def __init__(self, win, x, y, button="primary"):
        self.win = win
        self.x, self.y = x, y

    def start(self):
        type(self).events.append(("start", self.win.n, self.x, self.y))
        return True

    def stop(self):
        type(self).events.append(("stop", self.win.n))


class _Win:
    def __init__(self):
        self.n = 0

    def capture(self, force_activate=False):
        self.n += 1
        return np.zeros((831, 1378, 3), dtype=np.uint8)


def _install(monkeypatch, *, p_values, title_frames, zone_frames=None,
             target_x=908):
    """安装模板/测量替身：标题前 title_frames 帧可见，之后消失。

    p_values 按已开始后的轮询顺序消费（每轮一个刻度值，None=无填充）。
    zone_frames 不为 None 时，仅前 zone_frames 帧能匹配到目标带（模拟
    填充前缘遮住括号导致模板掉分）。
    """
    win = _Win()
    ps = iter(p_values)

    def _match(bgr, icon, threshold=0.8, region=None, fallback=True):
        if icon == "title":
            return (700, 500) if win.n <= title_frames else None
        if icon in ("action", pochufengyin.POCHU_CLICK_ICON):
            return (950, 600)  # 长按/点击按钮中心
        if icon == pochufengyin.POCHU_TARGET_ICON:
            if zone_frames is not None and win.n > zone_frames:
                return None
            return (target_x, 500)  # 目标带中心（默认 C≈8.49）
        return None            # 「开始」按钮不出现在测试帧

    def _fill(bgr):
        try:
            v = next(ps)
        except StopIteration:
            return None
        if v is None or v <= 0:
            return None
        return int(round(pochufengyin.POCHU_SCALE_X0
                         + v / 10.0 * pochufengyin.POCHU_SCALE_W))

    monkeypatch.setattr(pochufengyin, "MouseHold", _Hold)
    monkeypatch.setattr(pochufengyin.game_map, "match_frame_np", _match)
    monkeypatch.setattr(pochufengyin, "pochu_fill_edge", _fill)
    monkeypatch.setattr(pochufengyin, "_pochu_countdown", lambda *a, **k: None)
    monkeypatch.setattr(pochufengyin, "_pochu_ocr_gated", lambda *a, **k: None)
    monkeypatch.setattr(pochufengyin, "is_in_battle_frame", lambda bgr: False)
    # 点击前新帧窗口复检默认放行；复检本身另有专门用例（_window_present
    # 会多截一帧，仿真里的标题轮次按 capture 计数，不能让它改变时序）
    monkeypatch.setattr(pochufengyin, "_window_present",
                        lambda win, icon: True)
    monkeypatch.setattr(pochufengyin, "POCHU_TICK_PACE", 0.0)
    monkeypatch.setattr(pochufengyin, "POCHU_HOLD_TICK_PACE", 0.0)
    monkeypatch.setattr(pochufengyin, "POCHU_END_WINDOW", 0.0)
    return win


def test_hold_mode_releases_on_battle_interrupt(monkeypatch):
    """长按中途战斗打断：返回前必须抬起按键（防鼠标卡在按下状态）。"""
    _Hold.events = []
    win = _install(monkeypatch, p_values=[0.0, 0.0, 0.0], title_frames=99)
    monkeypatch.setattr(pochufengyin, "is_in_battle_frame",
                        lambda bgr: win.n >= 3)
    ok, info = pochufengyin.play_pochufengyin(
        win, "title", prefix="玄枢轶闻", label="钓鱼",
        hold=True, action_icon="action")
    assert not ok and "中断" in info
    assert [e[0] for e in _Hold.events] == ["start", "stop"]


class _FakeClock:
    """伪时钟：每次取时推进 0.05s（一轮询约 0.25s），维持泵积分器可测。"""

    def __init__(self, t0=1000.0):
        self.t = t0

    def time(self):
        self.t += 0.05
        return self.t

    def sleep(self, s):
        self.t += s

    @staticmethod
    def strftime(fmt):
        import time as _t
        return _t.strftime(fmt)


def _install_mash(monkeypatch, *, per_click, decay=0.0, title_frames=14,
                  lag_frames=0, target_x=908):
    """冲刺模式仿真：rapid_click_burst 每击把填充推进 per_click 刻度。

    decay>0 时每次测量（_fill）前先回退 decay 刻度，模拟真机
    「填充条自动回退」（用户 2026-11-10 实测：不补点即掉出目标带）；
    lag_frames>0 时点击效果延迟若干轮询才反映到填充条，模拟连点追帧
    延迟（2026-11-10 实测 14 连点约 1s 后才到位；2026-11-19 破除封印
    就是按显示值停泵后队列点击继续把游标推过右缘）。伪时钟让泵的
    时间门按轮询推进。
    返回 (win, state, clicks)；state={"p": 当前刻度, "clicks": 总击数,
    "peak": 全程最高填充刻度}；clicks 记录 (x, y, times, 捕获轮次,
    点击时 P)。默认每击 0.1 刻度（2026-11-10 真机日志 10 击 P≈1.06）。
    """
    win = _Win()
    state = {"p": 0.0, "clicks": 0, "peak": 0.0, "queue": []}
    clicks = []

    def _burst(w, x, y, times=1, press=0.02):
        clicks.append((x, y, times, win.n, state["p"]))
        state["clicks"] += times
        if lag_frames:
            state["queue"].append([win.n + lag_frames, per_click * times])
        else:
            state["p"] = min(10.0, state["p"] + per_click * times)

    def _match(bgr, icon, threshold=0.8, region=None, fallback=True):
        if icon == "title":
            return (700, 500) if win.n <= title_frames else None
        if icon in ("action", pochufengyin.POCHU_CLICK_ICON):
            return (950, 600)
        if icon == pochufengyin.POCHU_TARGET_ICON:
            return (target_x, 500)   # 默认 C≈8.49，L≈7.97 R≈9.01
        return None             # 「开始」按钮不出现（按钮已是流程态）

    def _fill(bgr):
        for item in state["queue"]:
            if len(item) == 2 and item[0] <= win.n:
                state["p"] = min(10.0, state["p"] + item[1])
                item.append(True)     # 已兑现，不再重复应用
        state["peak"] = max(state["peak"], state["p"])
        if decay:
            state["p"] = max(0.0, state["p"] - decay)
        return int(round(pochufengyin.POCHU_SCALE_X0
                         + state["p"] / 10.0 * pochufengyin.POCHU_SCALE_W))

    monkeypatch.setattr(pochufengyin, "MouseHold", _Hold)
    monkeypatch.setattr(pochufengyin, "rapid_click_burst", _burst)
    monkeypatch.setattr(pochufengyin, "human_click",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("冲刺模式不应走 human_click")))
    monkeypatch.setattr(pochufengyin.game_map, "match_frame_np", _match)
    monkeypatch.setattr(pochufengyin, "pochu_fill_edge", _fill)
    monkeypatch.setattr(pochufengyin, "_pochu_countdown", lambda *a, **k: None)
    monkeypatch.setattr(pochufengyin, "_pochu_ocr_gated", lambda *a, **k: None)
    monkeypatch.setattr(pochufengyin, "is_in_battle_frame", lambda bgr: False)
    # 点击前窗口复检默认放行（专门用例单独覆盖）
    monkeypatch.setattr(pochufengyin, "_window_present",
                        lambda win, icon: True)
    monkeypatch.setattr(pochufengyin, "POCHU_TICK_PACE", 0.0)
    monkeypatch.setattr(pochufengyin, "POCHU_END_WINDOW", 0.0)
    monkeypatch.setattr(pochufengyin, "time", _FakeClock())
    return win, state, clicks


def _mash_band():
    """仿真目标带：target 模板白括号实测刻度，冲刺模式不偏移
    （2026-11-19 破封失败标定：游戏判定的就是括号区间）。"""
    lo = pochufengyin.pochu_tick(
        908 - pochufengyin.POCHU_ZONE_HALF)
    hi = pochufengyin.pochu_tick(
        908 + pochufengyin.POCHU_ZONE_HALF)
    return lo, hi


def _wrap_fail_match(monkeypatch, win, fail_from):
    """在已安装的 match 替身上叠加「游戏失败」模板命中（第 fail_from 轮起）。"""
    base = pochufengyin.game_map.match_frame_np

    def _match(bgr, icon, threshold=0.8, region=None, fallback=True):
        if icon == pochufengyin.POCHU_FAIL_ICON:
            return (680, 590) if win.n >= fail_from else None
        return base(bgr, icon, threshold=threshold, region=region,
                    fallback=fallback)

    monkeypatch.setattr(pochufengyin.game_map, "match_frame_np", _match)


def test_fail_detect_stops_and_reports_failure(monkeypatch):
    """fail_detect：失败结果面板（标题仍在 + 「游戏失败」红字）连续 2 轮
    命中即停止全部操作并返回失败。2026-11-17 蛟魔探秘真机：失败面板
    不自动关闭，旧逻辑等标题消失后按位置猜命中会误报成功、任务卡住。"""
    win, _state, clicks = _install_mash(monkeypatch, per_click=0.2,
                                        title_frames=99)
    _wrap_fail_match(monkeypatch, win, fail_from=3)
    ok, info = pochufengyin.play_pochufengyin(
        win, "title", prefix="名望", label="蛟魔探秘钓鱼",
        mash=True, fail_detect=True)
    assert not ok and "游戏失败" in info
    # 第 3 轮首命中（确认计数 1）、第 4 轮确认即返回：之后不再点击
    assert win.n == 4
    assert clicks and max(c[3] for c in clicks) < 4


def test_no_click_when_window_vanished_before_click(monkeypatch):
    """点击前新帧复检窗口：标题模板不在即不点击（2026-11-20 用户规则：
    窗口消失后残留点击落到世界画面会让角色走动，实测 [23,61]→[28,68]）。"""
    win, _state, clicks = _install_mash(monkeypatch, per_click=0.2,
                                        decay=0.1, title_frames=14)
    monkeypatch.setattr(pochufengyin, "_window_present",
                        lambda w, icon: w.n < 6)
    pochufengyin.play_pochufengyin(
        win, "title", prefix="客栈", label="破除封印", mash=True)
    assert clicks
    # 第 6 帧起复检失败：之后不再有任何点击（含缓存按钮坐标）
    assert max(c[3] for c in clicks) < 6


# ---- 长按运输 + 短段长按维持（hold_catch；开采石头 2026-11-10、
# 钓鱼 2026-11-12 用户技巧）----
def _install_catch(monkeypatch, *, p_values, title_frames):
    """hold_catch 仿真：脚本化填充位置 + 伪时钟 + MouseHold 事件记录。

    目标带同 _install（C≈8.49、L≈7.97、R≈9.01）；CATCH_MIN_GAP 置 0
    便于脚本轮询驱动重运输/维持按住；维持段按住与松手都走 MouseHold
    （_Hold.events 记录，与运输段同一通道——不再用 rapid_click_burst，
    静默连点会丢 UP 把按钮卡在按下状态，2026-11-12 实机教训）。
    """
    win = _install(monkeypatch, p_values=p_values, title_frames=title_frames)
    monkeypatch.setattr(pochufengyin, "time", _FakeClock())
    monkeypatch.setattr(pochufengyin, "POCHU_CATCH_MIN_GAP", 0.0)
    return win


def test_hold_catch_releases_on_window_end(monkeypatch):
    """窗口在长按运输中断（标题消失）→ finally 必须抬手，不卡按下状态。"""
    _Hold.events = []
    win = _install_catch(
        monkeypatch, p_values=[0.0, 8.0, 8.2], title_frames=4)
    ok, info = pochufengyin.play_pochufengyin(
        win, "title", prefix="名望", label="开采石头",
        hold=True, action_icon="action", hold_catch=True)
    assert ok
    assert [e[0] for e in _Hold.events] == ["start", "stop"]
