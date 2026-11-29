# -*- coding: utf-8 -*-
"""卜卦盘三才归位小游戏（300环妙趣横生变体）核心路径单测。

覆盖：
1. 齿轮循环模型与 2026-11-29 实机逐击标定一致（4 次点击回到原状）；
2. BFS 最短解：实机开局态 6 步、探索后态 5 步，回放必须达目标；
3. 全空间 3024 种排布全部可解且步数最短（独立反向 BFS 距离校验）；
4. 盘面点位吸附：槽位映射、碰撞/超距按识别失败处理；
5. 任务侧 _wait_handler：面板在场调用小游戏并占帧，不在场不接管。
"""
from collections import deque

from PIL import Image

from src.minigames import sanbaihuan_bugua as bg
from src.tasks import sanbaihuan as sb


# ---------------- 齿轮循环模型 ----------------

def test_gear_cycles_match_verified_observations():
    # 实机 2026-11-29 逐击验证的单步结果
    assert bg.apply_gear({"天": bg.SLOT_SW, "人": bg.SLOT_N,
                          "地": bg.SLOT_E, "太极": bg.SLOT_SE}, "N")["人"] \
        == bg.SLOT_NE                                   # 顶齿轮：人 顶→右上
    assert bg.apply_gear({"天": bg.SLOT_SW, "人": bg.SLOT_NE,
                          "地": bg.SLOT_E, "太极": bg.SLOT_SE}, "N")["人"] \
        == bg.SLOT_C                                    # 顶齿轮：人 右上→中
    st = {"天": bg.SLOT_SW, "人": bg.SLOT_NE,
          "地": bg.SLOT_E, "太极": bg.SLOT_SE}
    st = bg.apply_gear(st, "W")
    assert st["天"] == bg.SLOT_W                        # 左齿轮：天 左下→左
    st = bg.apply_gear(st, "N")
    assert st["人"] == bg.SLOT_C                        # 顶齿轮：人 右上→中
    st = bg.apply_gear(st, "W")
    assert st["人"] == bg.SLOT_SW and st["天"] == bg.SLOT_NW  # 左齿轮：中→左下
    st = bg.apply_gear(st, "N")
    assert st["天"] == bg.SLOT_N                        # 顶齿轮：左上→顶
    st = bg.apply_gear({"天": bg.SLOT_N, "地": bg.SLOT_E,
                        "人": bg.SLOT_SW, "太极": bg.SLOT_SE}, "E")
    assert st["地"] == bg.SLOT_SE and st["太极"] == bg.SLOT_C  # 右齿轮收尾
    # 每个齿轮点 4 次回到原状（4 循环，含实机未击过的底齿轮）
    base = {"天": bg.SLOT_N, "人": bg.SLOT_SW,
            "地": bg.SLOT_SE, "太极": bg.SLOT_C}
    for gear in bg.GEAR_ORDER:
        st = dict(base)
        for _ in range(4):
            st = bg.apply_gear(st, gear)
        assert st == base, gear


# ---------------- 求解器 ----------------

def _replay(state, seq):
    st = dict(state)
    for g in seq:
        st = bg.apply_gear(st, g)
    return st


def test_solve_real_open_states_reaches_goal():
    # 实机开局态（2026-11-29 面板首帧）：字面观测还原
    opening = {"人": bg.SLOT_N, "地": bg.SLOT_E,
               "天": bg.SLOT_SW, "太极": bg.SLOT_SE}
    seq = bg.solve(opening)
    assert seq is not None and len(seq) == 6          # 全空间最短距离实测 6
    assert _replay(opening, seq) == bg.GOAL_STATE
    # 误点一次顶齿轮后的探索态：实机 5 击完成（左→上→左→上→右；
    # 策略表可给出等价的另一条 5 步序，只约束步数与回放结果）
    mid = {"人": bg.SLOT_NE, "地": bg.SLOT_E,
           "天": bg.SLOT_SW, "太极": bg.SLOT_SE}
    seq = bg.solve(mid)
    assert seq is not None and len(seq) == 5
    assert _replay(mid, seq) == bg.GOAL_STATE
    # 已在目标：零步
    assert bg.solve(dict(bg.GOAL_STATE)) == []


def test_solve_all_states_optimal_and_reachable():
    """全空间 3024 种排布：策略表必须把每一种都解到目标且步数最短。

    独立反向 BFS 求到目标最短距离做基准（齿轮单向：逆操作=再点 3 次，
    不可直接反向），逐一核对 solve() 序列长度与回放结果。
    """
    rev = {}
    for st in bg._all_states():
        for g in bg.GEAR_ORDER:
            rev.setdefault(bg._key(bg.apply_gear(st, g)), []).append((st, g))
    dist = {bg._key(bg.GOAL_STATE): 0}
    q = deque([bg.GOAL_STATE])
    while q:
        cur = q.popleft()
        for prev, g in rev.get(bg._key(cur), ()):
            k = bg._key(prev)
            if k not in dist:
                dist[k] = dist[bg._key(cur)] + 1
                q.append(prev)
    assert len(dist) == 9 * 8 * 7 * 6                 # 全空间可达，无死局
    for st in bg._all_states():
        seq = bg.solve(st)
        assert seq is not None, st
        assert len(seq) == dist[bg._key(st)], st
        assert _replay(st, seq) == bg.GOAL_STATE, st


def test_solve_rejects_invalid_states():
    assert bg.solve(None) is None
    assert bg.solve({"天": bg.SLOT_N}) is None                      # 缺字形
    assert bg.solve({"天": bg.SLOT_N, "人": bg.SLOT_N,
                     "地": bg.SLOT_E, "太极": bg.SLOT_SE}) is None   # 槽位冲突
    assert bg.solve({"天": 9, "人": bg.SLOT_SW,
                     "地": bg.SLOT_E, "太极": bg.SLOT_SE}) is None   # 越界


# ---------------- 盘面点位吸附 ----------------

def test_state_from_points_snaps_and_rejects():
    exact = {"天": bg.SLOT_ANCHORS[bg.SLOT_N], "人": bg.SLOT_ANCHORS[bg.SLOT_SW],
             "地": bg.SLOT_ANCHORS[bg.SLOT_SE], "太极": bg.SLOT_ANCHORS[bg.SLOT_C]}
    st = bg.state_from_points(exact)
    assert st == {"天": bg.SLOT_N, "人": bg.SLOT_SW,
                  "地": bg.SLOT_SE, "太极": bg.SLOT_C}
    # 偏差 8px（实机实测最大偏差）仍吸附正确
    shifted = {k: (x + 8, y + 4) for k, (x, y) in exact.items()}
    assert bg.state_from_points(shifted) == st
    # 冲突：人与地吸到同一槽位 → 识别失败
    conflict = dict(exact)
    conflict["地"] = bg.SLOT_ANCHORS[bg.SLOT_SW]
    assert bg.state_from_points(conflict) is None
    # 超距：离所有锚点 >30px → 识别失败
    off = dict(exact)
    off["天"] = (bg.SLOT_ANCHORS[bg.SLOT_N][0] + 40,
                 bg.SLOT_ANCHORS[bg.SLOT_N][1] + 40)
    assert bg.state_from_points(off) is None


# ---------------- 任务侧接管 ----------------

class _BlankWin:
    def capture(self, force_activate=False):
        return Image.new("RGB", (1378, 831), (0, 0, 0))


def test_wait_handler_takes_over_bugua_panel(monkeypatch):
    monkeypatch.setattr(sb, "_txwz_tick", lambda *a: False)
    monkeypatch.setattr(sb.bugua_mini, "is_ready", lambda bgr: True)
    calls = []
    monkeypatch.setattr(sb.bugua_mini, "play",
                        lambda win, first_img=None, prefix="":
                        calls.append(first_img is not None) or (True, "已归位"))
    win = _BlankWin()
    img = win.capture()
    assert sb._wait_handler(win, [], None, img) is True
    assert calls == [True]          # 复用本轮已截帧，不重复截图
    # 面板不在场：不接管，交回 follow 正常链路
    monkeypatch.setattr(sb.bugua_mini, "is_ready", lambda bgr: False)
    assert sb._wait_handler(win, [], None, img) is False
    assert len(calls) == 1
