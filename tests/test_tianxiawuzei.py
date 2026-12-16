# -*- coding: utf-8 -*-
"""天下无贼（300环）小游戏：检测/分类/幽灵抑制与失败重试驱动。

覆盖核心路径：黄色计分条开场门、候选过滤、直方图分类、幽灵候选抑制、
任务侧「对局结束但未推进 → 重走追踪链接」的状态机。
"""
import numpy as np

from src.minigames import tianxiawuzei as txwz
from src.tasks import sanbaihuan


def _frame():
    return np.zeros((831, 1378, 3), np.uint8)


def _items(panel_text="", dialog_text=""):
    items = []
    if panel_text:
        items.append((panel_text, [20, 240, 300, 260], 0.99))
    if dialog_text:
        items.append((dialog_text, [450, 380, 900, 400], 0.99))
    return items


def _apply(hp, cell):
    for c in txwz.cross_cells(cell):
        hp[c] -= 1


# ---- 战斗型：取消自动 + 爆竹储物格切换（2026-11-27 用户规则） ----

class _FakeWin:
    """capture 按序返回预置帧（PIL RGB），其余能力由测试打桩。"""

    def __init__(self, frames):
        self._frames = list(frames)
        self._i = 0

    def capture(self, **kwargs):
        f = self._frames[min(self._i, len(self._frames) - 1)]
        self._i += 1
        from PIL import Image
        return Image.fromarray(f[:, :, ::-1])  # BGR → PIL RGB


def _rand_frame(seed):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, (831, 1378, 3), dtype=np.uint8)


def _paste_center(frame_bgr, icon, center):
    """把模板中心贴到指定坐标（真实模板匹配，不桩匹配函数）。"""
    from PIL import Image
    from ascript.windows.system import R
    tpl = np.asarray(Image.open(R.img(icon)).convert("RGB"))[:, :, ::-1]
    h, w = tpl.shape[:2]
    x, y = center[0] - w // 2, center[1] - h // 2
    frame_bgr[y:y + h, x:x + w] = tpl


def test_wait_phase_cancel_clicks_capped_with_diag(monkeypatch):
    """取消点击反复命中（点击无效/绿字误判）时限次 + 只告警一次 + 存现场帧。

    2026-11-29 实机：绿字「取消」覆盖率恒 0.943、连点 55 次不消失，
    整场刷屏并持续点战场。cancel_state 传入后：首点后复查间隔拉长、
    整场最多 AUTO_CANCEL_MAX_CLICKS 次，第二次点击（首点无效）存诊断帧。
    """
    from src.device import battle as battle_lib
    frame = _rand_frame(20261130)
    calls, diag, logs = [], [], []
    monkeypatch.setattr(txwz, "AUTO_CANCEL_RECHECK_AFTER_CLICK", 0.01)
    monkeypatch.setattr(txwz, "AUTO_CANCEL_MAX_CLICKS", 3)
    monkeypatch.setattr(battle_lib, "battle_ended", lambda win: False)
    monkeypatch.setattr(battle_lib, "cancel_auto_frame",
                        lambda win, img: calls.append(1) or True)
    monkeypatch.setattr(txwz, "_bar_phase", lambda bgr: None)
    monkeypatch.setattr(txwz, "turn_red_pixels", lambda bgr: 0)
    monkeypatch.setattr(txwz, "_dump_cancel_diag", lambda img: diag.append(1))
    monkeypatch.setattr(txwz, "log",
                        lambda msg, level="INFO": logs.append((level, msg)))
    state = {"clicks": 0, "next_check": 0.0, "warned": False}
    assert txwz._wait_phase(_FakeWin([frame]), "char", timeout=0.8,
                            cancel_state=state) == "timeout"
    assert len(calls) == 3            # 单场点击上限
    assert len(diag) == 1             # 首点后仍命中 → 诊断帧一次
    assert [lv for lv, _ in logs].count("WARN") == 1


def _bag_frames(with_item_slot=None, count=4, bag_on=True):
    """预置 count 个「背包面板」帧；指定 slot 的帧里有大型爆竹。"""
    from src.device import bag as bag_lib
    anchor, base = (56, 436), (387, 476)
    frames = []
    for i in range(count):
        f = _rand_frame(2026112700 + i)
        if bag_on or i == 0:
            _paste_center(f, bag_lib.BAG_BOX_ICON, anchor)
            _paste_center(f, bag_lib.BOX_ONE_CLOSE_ICON, base)
        if i == with_item_slot:
            _paste_center(f, txwz.FIRECRACKER_ICON,
                          (anchor[0] + txwz.FIRECRACKER_CELL_OFFSET[0],
                           anchor[1] + txwz.FIRECRACKER_CELL_OFFSET[1]))
        frames.append(f)
    return frames, base


def test_find_firecracker_aborts_when_bag_closed(monkeypatch):
    """切格途中背包被关掉：立即中止，绝不向战场盲点。"""
    frames, base = _bag_frames(with_item_slot=None)
    frames[1] = frames[2] = frames[3] = _rand_frame(99)  # 首格点击后背包关闭
    monkeypatch.setattr(txwz, "FIRECRACKER_RENDER_WAIT", 0.0)
    clicks = []
    monkeypatch.setattr(txwz, "human_click",
                        lambda w, x, y, **k: clicks.append((x, y)))
    assert txwz._find_firecracker(_FakeWin(frames)) is None
    assert clicks == [(base[0], base[1])]  # 只点了第 1 格，未继续盲点


def test_txwz_entry_option_ignores_tracking_panel(monkeypatch):
    """追踪面板标题「天下无贼」不得当入口：只看对话框区行（x≥400）。"""
    from src.device import battle as battle_lib
    battle_lib.clear_battle_plan()
    sanbaihuan._TXWZ_STATE.update(ended_at=0.0, retry_at=0.0, retries=0,
                                  battle_seen=False, entry_kind=None)
    monkeypatch.setattr(battle_lib, "watch_in_battle", lambda: False)
    items = _items("天下无贼[江湖历练任务]渔村村长频频遭贼骚扰，过去查探一下。")
    assert not sanbaihuan._txwz_tick(None, items, None, object())
    assert battle_lib.battle_plan() is None
    assert sanbaihuan._TXWZ_STATE["entry_kind"] is None


