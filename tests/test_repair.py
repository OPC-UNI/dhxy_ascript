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


def test_record_and_due_isolated_by_mode(win):
    app_utils.set_current_task_mode("修罗")
    for _ in range(3):
        repair.record_battle(win)
    assert repair.battles_today(win, "修罗") == 3
    assert repair.battles_today(win, "五倍") == 0
    assert repair.is_due(win, "修罗", 3) is True
    assert repair.is_due(win, "修罗", 4) is False
    app_utils.set_current_task_mode("五倍")
    repair.record_battle(win)
    assert repair.battles_today(win, "五倍") == 1
    assert repair.battles_today(win, "修罗") == 3  # 各自独立


def test_record_ignores_other_task_modes(win):
    app_utils.set_current_task_mode("客栈")
    repair.record_battle(win)
    entry = user_data.get_state(repair._REPAIR_COUNT_KEY,
                                user_data.role_id_from_char_key("（ID：888888）"))
    assert not entry or not entry.get("modes")


def test_daily_reset(win):
    role = user_data.role_id_from_char_key("（ID：888888）")
    user_data.set_state(repair._REPAIR_COUNT_KEY,
                        {"date": "2000-01-01", "modes": {"修罗": 99}}, role)
    assert repair.battles_today(win, "修罗") == 0
    assert repair.is_due(win, "修罗", 30) is False
    # 新的一天从 0 开始累计
    app_utils.set_current_task_mode("修罗")
    repair.record_battle(win)
    assert repair.battles_today(win, "修罗") == 1


def test_mark_attempted_resets_counter(win):
    app_utils.set_current_task_mode("修罗")
    for _ in range(5):
        repair.record_battle(win)
    repair.mark_attempted(win, "修罗")
    assert repair.battles_today(win, "修罗") == 0


def test_count_isolated_by_role():
    w1 = _FakeWin("xxx（ID：1001）")
    w2 = _FakeWin("xxx（ID：1002）")
    app_utils.set_current_task_mode("修罗")
    repair.record_battle(w1)
    repair.record_battle(w1)
    assert repair.battles_today(w1, "修罗") == 2
    assert repair.battles_today(w2, "修罗") == 0


def test_match_dialog_two_variants(monkeypatch):
    monkeypatch.setattr(repair, "REPAIR_DIALOGS",
                        (("有装备需要修理", "修理全部装备"),
                         ("无装备需要修理", "我知道了")))
    items = [("你的装备有装备需要修理，是否花费银两", [500, 300, 900, 340], 0.96)]
    assert repair.match_dialog(items) == ("有装备需要修理", "修理全部装备")
    items = [("当前无装备需要修理，请回吧", [500, 300, 900, 340], 0.96)]
    assert repair.match_dialog(items) == ("无装备需要修理", "我知道了")
    assert repair.match_dialog([("客官慢走", [500, 300, 900, 340], 0.96)]) is None


def test_default_dialog_map_has_equipment():
    """真实配置：有装备弹窗长文案（分片段匹配）→「确认修理」。"""
    items = [("小隐隐于野，中隐隐于市，大隐隐于朝。阁下想修理装备吗？",
              [500, 300, 900, 340], 0.96)]
    spec = repair.match_dialog(items)
    assert spec is not None
    assert spec[1] == "确认修理"


def test_default_dialog_map_no_equipment():
    """真实配置：无装备弹窗→「算了，还是看看」。"""
    items = [("你身上的装备完好无损，无需修理", [500, 300, 900, 340], 0.96)]
    spec = repair.match_dialog(items)
    assert spec is not None
    assert spec[1] == "算了，还是看看"


def test_default_materials_configured():
    """用户提供的模板/坐标/文案齐全时 _configured() 为真。

    模板文件在 res/img/luoyang_xiuli.png（仓库内），防资料被误删；
    坐标/文案为 2026-11-12 用户实测值。
    """
    assert repair._configured() is True


def test_unconfigured_chain_fails_without_clicking(win, monkeypatch):
    monkeypatch.setattr(repair, "REPAIR_SPOT", None)
    monkeypatch.setattr(repair, "REPAIR_DIALOGS", ())
    ok, info = repair._run_repair_chain(win)
    assert ok is False
    assert "未配置" in info


def test_configured_requires_all_materials(monkeypatch):
    monkeypatch.setattr(repair, "REPAIR_NPC_ICON", "x.png")
    monkeypatch.setattr(repair, "REPAIR_SPOT", (3, 4))
    monkeypatch.setattr(repair, "REPAIR_DIALOGS", (("文案", "选项"),))
    monkeypatch.setattr(repair.game_map, "template_size", lambda icon: (10, 10))
    assert repair._configured() is True
    monkeypatch.setattr(repair, "REPAIR_DIALOGS", (("文案", ""),))
    assert repair._configured() is False
    # 模板文件缺失同样按未配置处理（不空找模板/不走位）
    monkeypatch.setattr(repair, "REPAIR_DIALOGS", (("文案", "选项"),))
    monkeypatch.setattr(repair.game_map, "template_size", lambda icon: None)
    assert repair._configured() is False


def test_repair_chain_coord_nav(win, monkeypatch):
    """修理走位走 map_nav 坐标点击（洛阳城修理点，2026-11-30 起唯一路径）。"""
    started = {}

    def _start(w, map_name, x, y, log_fn=None, on_map_open=None):
        started["args"] = (map_name, x, y)
        return True, "已点击", (783, 458)

    monkeypatch.setattr(repair, "_configured", lambda: True)
    monkeypatch.setattr(repair.tab_group, "pass_active", False)
    monkeypatch.setattr(repair.battle, "is_in_battle", lambda w: False)
    monkeypatch.setattr(repair.game_map, "read_map_position",
                        lambda w: ("凤巢五层", 38, 46))  # 不在修理点
    monkeypatch.setattr(repair.map_nav, "start_navigation", _start)
    monkeypatch.setattr(repair.game_map, "close_maps",
                        lambda *a, **k: None)
    monkeypatch.setattr(repair.time, "sleep", lambda s: None)
    monkeypatch.setattr(repair, "_wait_arrive", lambda w, p: (True, ""))
    monkeypatch.setattr(repair, "_find_repair_npc",
                        lambda w, p: (None, "到达后未识别到修理 NPC"))
    monkeypatch.setattr(repair, "log", lambda *a, **k: None)
    ok, info = repair._run_repair_chain(win)
    assert ok is False and "未识别" in info
    assert started["args"] == (repair.LUOYANG, *repair.REPAIR_SPOT)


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


def test_wait_arrive_near_spot(monkeypatch):
    win = _patch_wait_arrive(
        monkeypatch, timeout=6,
        positions=[("洛阳城", 321, 111)], npc_hits=[False])
    ok, _info = repair._wait_arrive(win, "修罗")
    assert ok is True


def test_wait_arrive_nameplate_plus_position_missing_twice(monkeypatch):
    """走到 NPC 旁位置显示会消失：名牌可见且连续 2 轮读不到位置才到达。"""
    win = _patch_wait_arrive(
        monkeypatch, timeout=20,
        positions=[("洛阳城", 310, 100), None, None, None],
        npc_hits=[True, True, True])
    ok, _info = repair._wait_arrive(win, "修罗")
    assert ok is True


def test_wait_arrive_position_missing_without_nameplate_waits(monkeypatch):
    """位置读不到但名牌未命中（走路中 OCR 抖动）不得提前判到达。"""
    win = _patch_wait_arrive(
        monkeypatch, timeout=12,
        positions=[("洛阳城", 310, 100), None, None, None],
        npc_hits=[False, False, False])
    ok, info = repair._wait_arrive(win, "修罗")
    assert ok is False and "超时" in info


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
