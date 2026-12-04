# -*- coding: utf-8 -*-
"""整理货物小游戏（300环「妙趣横生·整理货物」）核心路径单测。

覆盖：
1. 单格识别：五种货物模板 → 字母；模板外的棋子一律 "?"（特殊棋子）；
2. 网格原点由书脊模板位置推导（面板可拖动，固定坐标会错位）；
3. 整盘读取：8×8 几何对齐 + 分类（实机模板拼帧，含 ±2px 对齐余量）；
4. 四连通分组与特殊棋子候选；
5. 消除后的列内重力与前瞻选步（同分时优先制造后续大组）。
"""
import cv2
import numpy as np
from ascript.windows.system import R

from src.minigames import sanbaihuan_huowu as hw

GRID_BG = (26, 21, 16)   # BGR 网格底色（空位）

_TPL = {letter: cv2.imread(R.img(icon), cv2.IMREAD_COLOR)
        for letter, icon in hw.GOODS_TEMPLATES}
_SPINE = cv2.imread(R.img(hw.PANEL_TEMPLATE), cv2.IMREAD_COLOR)

M = hw.CELL_HALF + hw.CELL_SEARCH


def _cell_patch(piece28=None, dx=0, dy=0):
    """32×32 单格采样区：暗底 + 28×28 棋子（可偏移 ±dx/dy 模拟对齐误差）。"""
    patch = np.full((2 * M, 2 * M, 3), GRID_BG, np.uint8)
    if piece28 is not None:
        o = hw.CELL_SEARCH + dx
        patch[o:o + piece28.shape[0], o:o + piece28.shape[1]] = piece28
    return patch


def _special_icon():
    """非五种货物的棋子图标（类绿色问号特殊棋子，模板外的未知图形）。"""
    p = np.full((28, 28, 3), (30, 45, 30), np.uint8)
    cv2.circle(p, (14, 14), 12, (70, 190, 95), -1)
    cv2.putText(p, "?", (7, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                (245, 255, 245), 2)
    return p


def test_classify_cell_templates_empty_special():
    for letter, tpl in _TPL.items():
        for dx, dy in ((0, 0), (2, -2), (-2, 2)):
            assert hw.classify_cell(_cell_patch(tpl, dx, dy)) == letter
    # 空位：平色暗格
    assert hw.classify_cell(_cell_patch()) == "."
    # 模板之外的棋子一律按特殊棋子处理（用户规则：普通棋子只有五种）
    assert hw.classify_cell(_cell_patch(_special_icon())) == "?"


def test_locate_follows_dragged_panel():
    h, w = _SPINE.shape[:2]
    frame = np.full((831, 1378, 3), 20, np.uint8)
    x, y = 306, 315                       # 实测拖动后的书脊位置（默认 350,300）
    frame[y:y + h, x:x + w] = _SPINE
    origin = hw.locate(frame, fallback=True)
    assert origin == (x + w // 2 + hw.GRID_FROM_SPINE[0],
                      y + h // 2 + hw.GRID_FROM_SPINE[1])
    assert hw.is_ready(frame)
    # 面板不在场
    assert hw.locate(np.full((831, 1378, 3), 20, np.uint8)) is None
    assert hw.read_board(np.full((831, 1378, 3), 20, np.uint8)) is None


def test_is_ready_deep_check_finds_far_panel(monkeypatch):
    """面板被拖出条带：限频全帧兜底仍被发现（跟踪线程要能接管）。"""
    h, w = _SPINE.shape[:2]
    frame = np.full((831, 1378, 3), 20, np.uint8)
    frame[300:300 + h, 700:700 + w] = _SPINE      # 条带 (240..500) 之外
    monkeypatch.setattr(hw, "_LAST_FULL_CHECK", 0.0)
    assert hw.is_ready(frame)
    # 限频：紧接着的下一帧不再做全帧搜索
    frame2 = np.full((831, 1378, 3), 20, np.uint8)
    frame2[300:300 + h, 700:700 + w] = _SPINE
    assert not hw.is_ready(frame2)


def test_read_board_synthetic_frame():
    board = [
        "brgopbbr",
        "gobgrpog",
        ".g?brgob",
        "pboogbrp",
        "orgoopbo",
        "gogogbpg",
        "gbgppbgb",
        "ppogbogo",
    ]
    frame = np.full((831, 1378, 3), 20, np.uint8)
    sh, sw = _SPINE.shape[:2]
    frame[300:300 + sh, 350:350 + sw] = _SPINE     # 默认面板位置
    origin = (438, 274)
    assert hw.locate(frame) == origin
    special = _special_icon()
    for r in range(8):
        for c in range(8):
            t = board[r][c]
            if t == ".":
                continue
            patch = _TPL[t] if t != "?" else special
            dx, dy = ((r * 8 + c) % 3) - 1, ((r * 8 + c) // 3 % 3) - 1
            x, y = hw.cell_center(r, c, origin)
            frame[y - hw.CELL_HALF + dy:y - hw.CELL_HALF + dy + 28,
                  x - hw.CELL_HALF + dx:x - hw.CELL_HALF + dx + 28] = patch
    got = hw.read_board(frame)
    assert ["".join(row) for row in got] == board


def test_find_groups_and_special_candidates():
    grid = (
        ("g", "g", ".", ".", ".", ".", ".", "."),
        (".", "g", ".", "b", "b", ".", ".", "."),
        (".", ".", ".", ".", ".", ".", "?", "."),
        (".", ".", ".", ".", ".", ".", ".", "."),
        (".", ".", ".", ".", ".", ".", ".", "."),
        (".", ".", ".", ".", ".", ".", ".", "."),
        (".", ".", ".", ".", ".", ".", ".", "."),
        (".", ".", ".", ".", ".", ".", ".", "."),
    )
    groups = sorted((len(c) for c in hw.find_groups(grid)), reverse=True)
    assert groups == [3, 2]                 # g 三连 + b 二连；单格不出现
    assert hw.special_candidates(grid) == [(2, 6)]


def test_apply_move_column_gravity():
    grid = (
        ("g", ".", ".", ".", ".", ".", ".", "."),
        ("b", ".", ".", ".", ".", ".", ".", "."),
        ("b", ".", ".", ".", ".", ".", ".", "."),
        (".", ".", ".", ".", ".", ".", ".", "."),
        (".", ".", ".", ".", ".", ".", ".", "."),
        ("r", ".", ".", ".", ".", ".", ".", "."),
        ("r", ".", ".", ".", ".", ".", ".", "."),
        ("r", ".", ".", ".", ".", ".", ".", "."),
    )
    # 消除第 0 列 b 对：列内非空格 [g,r,r,r] 落底 → r4=g，r5~r7 的 r 不动
    moved = hw.apply_move(grid, [(1, 0), (2, 0)])
    assert [moved[y][0] for y in range(0, 4)] == [".", ".", ".", "."]
    assert moved[4][0] == "g"
    assert [moved[y][0] for y in range(5, 8)] == ["r", "r", "r"]


def test_best_move_prefers_merge_setup():
    # 第 5 列（上→下）：g g b b g —— 直接消 g 对只得 20；先消 b 对可让
    # 三个 g 连成大组（45）。同分情形下前瞻必须选 b 对。
    col = ("g", "g", "b", "b", "g")
    rows = []
    for r in range(8):
        line = ["."] * 8
        if r < len(col):
            line[5] = col[r]
        rows.append(tuple(line))
    grid = tuple(rows)
    value, cells = hw.best_move(grid)
    assert cells is not None
    assert sorted(cells) == [(2, 5), (3, 5)]   # 选 b 对而非 g 对
    assert value == 20 + 45
