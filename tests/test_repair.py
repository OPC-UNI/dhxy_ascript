"""自动修理装备（repair.py）单元测试：计数口径、自然日重置、弹窗映射、到达判定。"""
import numpy as np
import pytest

from src.core import app_utils
from src.device import repair
from src.core import user_data


class _FakeWin:
    """仅提供标题（char_key 取标题中的账号 ID）。"""

    def __init__(self, title="[大话西游2_经典版] xxx（ID：888888）"):
        self.title = title


@pytest.fixture
def win():
    return _FakeWin()


@pytest.fixture(autouse=True)
def _reset_mode():
    yield
    app_utils.set_current_task_mode("")


def test_default_dialog_map_has_equipment():
    """真实配置：有装备弹窗长文案（分片段匹配）→「确认修理」。"""
    items = [("小隐隐于野，中隐隐于市，大隐隐于朝。阁下想修理装备吗？",
              [500, 300, 900, 340], 0.96)]
    spec = repair.match_dialog(items)
    assert spec is not None
    assert spec[1] == "确认修理"


def _patch_wait_arrive(monkeypatch, timeout, positions, npc_hits):
    """搭 _wait_arrive 环境：假时钟 + 按轮询序列返回位置/名牌命中。

    positions/npc_hits 用尽后重复最后一个值（模拟人物停在远处/名牌常驻）。
    """
    class _Clock:
        def __init__(self):
            self.now = 0.0

        def time(self):
            return self.now

        def sleep(self, s):
            self.now += s

    clock = _Clock()
    monkeypatch.setattr(repair, "time", clock)  # 只替换 repair 模块的时间源
    monkeypatch.setattr(repair, "REPAIR_ARRIVE_TIMEOUT", timeout)
    monkeypatch.setattr(repair, "log", lambda *a, **k: None)
    monkeypatch.setattr(repair.tab_group, "pass_active", False)
    monkeypatch.setattr(repair.battle, "is_in_battle_frame",
                        lambda img: False)

    pos_it, npc_it = iter(positions), iter(npc_hits)
    last_pos = [positions[-1]]
    last_npc = [npc_hits[-1]]

    def _pos(w, img=None):
        try:
            last_pos[0] = next(pos_it)
        except StopIteration:
            pass
        return last_pos[0]

    def _match(img_np, icon, threshold=0.8, region=None, fallback=True):
        try:
            last_npc[0] = next(npc_it)
        except StopIteration:
            pass
        return (100, 100) if last_npc[0] else None

    monkeypatch.setattr(repair.game_map, "read_map_position", _pos)
    monkeypatch.setattr(repair.game_map, "match_frame_np", _match)
    frame = np.zeros((4, 4, 3), dtype=np.uint8)
    win = _FakeWin()
    win.capture = lambda force_activate=False: frame
    return win


def test_wait_arrive_far_nameplate_visible_is_not_arrival(monkeypatch):
    """2026-12-04~06 失败根因回归：名牌远处可见但人物未到，不算到达。

    旧逻辑「NPC 模板可见即到达」在走位途中（28~30s）提前返回，点击时
    人物仍在走路，落空取消寻路 → 12s 等不到修理对话框。
    """
    win = _patch_wait_arrive(
        monkeypatch, timeout=6,
        positions=[("洛阳城", 290, 60)], npc_hits=[True])
    ok, _info = repair._wait_arrive(win, "修罗")
    assert ok is False


def test_repair_map_failure_closes_residual_maps(win, monkeypatch):
    """坐标寻路失败 → 清理场景面板（残留地图污染 follow 追踪 OCR）。

    2026-11-16 实机：修理失败后世界地图仍在场，其左缘竖排「世界地图」
    被 follow 读进任务签名，空转 62s 直到跨图寻路关掉地图。
    """
    monkeypatch.setattr(repair, "_configured", lambda: True)
    monkeypatch.setattr(repair.tab_group, "pass_active", False)
    monkeypatch.setattr(repair.battle, "is_in_battle", lambda w: False)
    monkeypatch.setattr(repair.game_map, "read_map_position",
                        lambda w: ("凤巢五层", 38, 46))
    monkeypatch.setattr(repair.map_nav, "start_navigation",
                        lambda *a, **k: (False, "点击洛阳城后小地图未打开", None))
    closed = []
    monkeypatch.setattr(repair.dialog_common, "close_scene_panels",
                        lambda w, p="", quiet=False: closed.append(p))
    monkeypatch.setattr(repair, "log", lambda *a, **k: None)
    ok, info = repair._run_repair_chain(win)
    assert ok is False and "小地图未打开" in info
    assert closed == ["修理"]
