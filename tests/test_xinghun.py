"""xinghun（星魂归位·四象禁地）小游戏单元测试。

锁住（2026-11-17 用户实机全流程）：
- 触发条件：任务名 + 「星宿石」同时在场（NPC 入口阶段零操作）
- green_picker：场景阶段只点「四象禁地」（不点星宿石链接）
- 场景标签识别：只认「X之星魂」标签，对话「此乃X之星魂」不算；
  玩家名/叠绘残片同排的合并行由行内子串定位（2026-11-24 实机）
- 找星魂：点标签 → 走位结束 → 点石柱（标签上方 68px / 遮挡回退）
- 石柱重试上限与跳过、无星魂可见时回中心/游走搜索
- 星宿石链接点击 → 「星魂归位！」→ 回中心 → 下一轮
- 任务文案连续缺失复位
截图/OCR/点击全部桩替换（不依赖真机画面）。
"""
import time

import numpy as np
import pytest

from src.minigames import xinghun as xh

# 四象禁地阶段追踪面板 OCR 行（2026-11-17 实机）
TRACKER_ITEMS = [
    ("[日常]星魂归位[山河名望]", [14, 232, 204, 252], 0.97),
    ("在四象禁地（160，50）附近", [21, 250, 220, 273], 0.99),
    ("找到星魂，点击星魂移动，对", [21, 267, 221, 290], 1.0),
    ("应带到箕之星宿石、房之星宿", [20, 283, 221, 308], 0.998),
    ("石、心之星宿石、角之星宿石", [23, 304, 220, 324], 1.0),
    ("氐之星宿石、尾之星宿石处", [36, 320, 221, 340], 0.96),
]
ENTRY_ITEMS = [
    ("·[日常]星魂归位[山河名望]", [14, 232, 204, 252], 0.97),
    ("看看天庭的星官角木蛟遇到什", [21, 250, 220, 272], 0.99),
    ("么麻烦了。", [22, 268, 90, 289], 0.99),
]
_FRAME = np.zeros((831, 1378, 3), np.uint8)


def _frame_fn(win, items):
    return _FRAME, _FRAME


@pytest.fixture(autouse=True)
def _reset_state():
    xh.reset()
    yield
    xh.reset()


# ---- 触发条件 / green_picker ----


def test_green_picker_refuses_click_after_done_or_left_scene(monkeypatch):
    """全部归位/已离场：返回 PICK_FAIL，引擎不得回落行级绿字点击。

    返回 None 会让引擎点面板上唯一的绿字（「四象禁地」链接），
    正是最后一个星魂归位后该避免的动作（2026-11-22 用户实机）。
    """
    monkeypatch.setattr(xh, "_link_point", lambda *a, **k: (65, 261))
    xh._done = xh.XH_SOUL_TOTAL
    assert xh.green_picker(TRACKER_ITEMS, _FRAME) == xh.task_tracker.PICK_FAIL
    xh._done = 2
    xh._left_scene = True
    assert xh.green_picker(TRACKER_ITEMS, _FRAME) == xh.task_tracker.PICK_FAIL
    xh._left_scene = False
    assert xh.green_picker(TRACKER_ITEMS, _FRAME) == (65, 261)


def test_soul_labels_yellow_fallback_recovers_stacked_pair(monkeypatch):
    """两星魂同点叠绘：常规 OCR 读成乱码时，黄字段兜底同时读出两个标签。

    2026-12-29 实机：房/箕两星魂在四象禁地同一位置，标签上下叠绘成一块
    （y 512~533 与 528~548），主条带整行漏检、左缘带读成「盛兰之景」
    (0.63) → 连续数分钟「视野内无星魂」游走。黄字段隔离放大 OCR 读回
    房之星魂(1.00)/箕之星魂(0.99)；点哪个石柱以对话文案为准（覆盖标签）。
    """
    yellow_calls = []

    def _yellow(img, bands=None):
        yellow_calls.append(bands)
        return [("房之星魂", (417, 512, 483, 533), 1.0),
                ("箕之星魂", (417, 528, 483, 548), 0.99)]

    monkeypatch.setattr(xh.game_map, "ocr_region", lambda img, region: (
        [("盛兰之景", [411, 505, 490, 555], 0.63)], None))
    monkeypatch.setattr(xh.world_target, "yellow_text_lines", _yellow)
    cands = xh._soul_labels(_win(), TRACKER_ITEMS, _frame_fn, time.time(),
                            force=True)
    assert cands == [("房", (417, 512, 483, 533)),
                     ("箕", (417, 528, 483, 548))]
    assert yellow_calls == [(xh.XH_SCAN_REGION, xh.XH_SCAN_LEFT_REGION)]
    # 叠绘标签各自的石柱点 = 标签框顶上方 68px
    assert xh._pillar_point(cands, "箕") == (450, 460)
    # 「此乃X之星魂。」对话是带魂元素的第二证据，冲突时覆盖标签 OCR 结果
    assert xh._dialog_soul_element(TRACKER_ITEMS + SOUL_DIALOG_ITEMS) == "尾"
    assert xh._dialog_soul_element(TRACKER_ITEMS) is None


# ---- 场景标签识别 ----


def test_search_clicks_embedded_label_not_row_center(monkeypatch):
    """合并行（队友名+标签）：点标签子矩形中心，不是整行中心（队友名字）。"""
    clicks = []
    yellow_calls = []
    monkeypatch.setattr(xh, "human_click", lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(xh.game_map, "ocr_region", lambda img, region: (
        [("箕之星宿石", [724, 488, 811, 515], 1.0),
         ("孤独つ魅 角之星魂星魂", [494, 505, 677, 531], 0.945)], None))
    monkeypatch.setattr(xh.world_target, "yellow_text_lines",
                        lambda *a, **k: yellow_calls.append(1) or [])
    assert xh.handle(_win(), TRACKER_ITEMS, _FRAME, frame_fn=_frame_fn) is True
    assert clicks == [(610, 518)]      # 子矩形 577~644 中心（整行中心 585 会点到名字）
    assert xh._target == "角" and xh._walk_at > 0
    assert yellow_calls == []          # 主条带已命中：不走黄字段兜底（热路径零额外开销）
    # 走位结束后石柱点 = 子矩形中心 x、标签框顶上方 68px
    assert xh._pillar_point([("角", [577, 505, 644, 531])], "角") == (610, 437)


# ---- 找星魂阶段 ----

def _win():
    return object()


def test_pillar_retry_limit_skips_soul(monkeypatch):
    """点石柱连续 3 次无对话 → 该星魂本轮跳过（防死循环）。"""
    monkeypatch.setattr(xh, "human_click", lambda *a, **k: None)
    monkeypatch.setattr(xh, "_soul_labels", lambda *a, **k: [])
    monkeypatch.setattr(xh, "_click_green_option_once", lambda *a, **k: False)
    xh._target = "尾"
    xh._pillar_tries = xh.XH_PILLAR_RETRY_MAX
    xh._pillar_at = time.time() - xh.XH_PILLAR_RETRY_INTERVAL - 1
    xh.handle(_win(), TRACKER_ITEMS, _FRAME, frame_fn=_frame_fn)
    assert "尾" in xh._bad
    assert xh._target is None


# ---- 星宿石 / 归位 / 回中心 ----

SOUL_DIALOG_ITEMS = [
    ("此乃尾之星魂。", [435, 380, 539, 402], 0.99),
    ("催动法力，让星魂跟随自己移动。", [436, 401, 657, 421], 1.0),
    ("我就摸摸星宿石而已。", [434, 416, 584, 440], 1.0),
]
ARRIVE_DIALOG_ITEMS = [
    ("感觉差不多到对应的星位了，是否让星魂归位？", [437, 381, 751, 400], 1.0),
    ("星魂归位！", [436, 401, 508, 421], 0.998),
    ("好像还没到对应的星位，再走走。", [434, 416, 657, 439], 1.0),
]


def test_return_phase_skips_after_all_souls_done(monkeypatch):
    """六个全部归位：任务自动收尾，不再点「四象禁地」回中心链接。

    2026-11-22 用户实机：最后一个星魂归位后游戏自动把人物传出四象
    禁地，此时点回中心链接会落到新地图上。
    """
    clicks = []
    xh._phase = 2
    xh._done = xh.XH_SOUL_TOTAL
    xh._phase_at = time.time() - xh.XH_PHASE_DELAY - 1
    monkeypatch.setattr(xh, "human_click", lambda w, x, y: clicks.append((x, y)))
    monkeypatch.setattr(xh, "_link_point", lambda *a, **k: (65, 261))
    monkeypatch.setattr(xh, "_pos", lambda *a, **k: ("四象禁地", 160, 50))
    assert xh.handle(_win(), TRACKER_ITEMS, _FRAME, frame_fn=_frame_fn) is False
    assert clicks == []
    assert xh._phase == 2 and xh._link_tries == 0


# ---- 复位 ----


# ---- 入场阻挡对话（2026-11-17 用户补充：刚进四象禁地有对话影响找星魂）----

class _DismissStub:
    def __init__(self, ret):
        self.ret = ret

    def try_dismiss(self, *a, **k):
        return self.ret


