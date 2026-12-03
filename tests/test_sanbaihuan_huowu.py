# -*- coding: utf-8 -*-
"""整理货物小游戏（300环「妙趣横生·整理货物」）核心路径单测。

覆盖：
1. 单格颜色分类（五种货物 / 空位 / 未知特殊棋子）；
2. 四连通分组与特殊棋子候选；
3. 消除后的列内重力（向下落底，空位留在顶部）；
4. 前瞻选步：同分时优先制造后续大组的一步（5n² 计分）；
5. 整盘读取：8×8 几何对齐 + 分类（合成帧）。
"""
import numpy as np

from src.minigames import sanbaihuan_huowu as hw

# 五种货物 BGR 基准色（2026-12-03 实机四关均值，RGB 换序）
COLORS = {
    "b": (162, 139, 113),   # 蓝钱袋
    "r": (73, 81, 168),     # 红苹果
    "g": (126, 145, 100),   # 绿翡翠
    "p": (155, 111, 127),   # 紫裙
    "o": (70, 112, 133),    # 金罐
}
EMPTY = (30, 38, 45)
SPECIAL = (185, 195, 200)   # 白发特殊棋子（高亮无匹配规则）


def _cell(color, noise=30, seed=0):
    """带纹理的单格（实机棋子有图案，亮度方差高；纯色会被判空）。

    纹理按像素整亮度抖动（三通道同幅），保证亮度 std ≈ noise/√3 > 14；
    若三通道独立抖动，通道均值会把 std 压掉 √3 倍而被误判为空位。
    """
    rng = np.random.default_rng(seed)
    base = np.array(color, np.float64)
    pix = base + rng.uniform(-noise, noise, (28, 28, 1))
    return np.clip(pix, 0, 255).astype(np.uint8)


def test_classify_cell_palette_empty_special():
    for t, color in COLORS.items():
        assert hw.classify_cell(_cell(color)) == t
    # 空位：低对比平色（亮度方差 < EMPTY_STD）
    assert hw.classify_cell(_cell(EMPTY, noise=2)) == "."
    # 特殊棋子：不属于五种货物色控 → "?"
    assert hw.classify_cell(_cell(SPECIAL)) == "?"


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
    frame = np.zeros((831, 1378, 3), np.uint8)
    frame[:, :] = EMPTY                       # 世界背景：平色近空位
    rng = np.random.default_rng(7)
    for r in range(8):
        for c in range(8):
            x, y = hw.cell_center(r, c)
            t = board[r][c]
            if t == ".":
                patch = _cell(EMPTY, noise=2, seed=r * 8 + c)
            else:
                patch = _cell(COLORS.get(t, SPECIAL), seed=r * 8 + c)
            frame[y - 20:y + 20, x - 20:x + 20] = np.resize(patch, (40, 40, 3))
    frame = np.clip(frame.astype(np.int16) +
                    rng.integers(-2, 3, frame.shape), 0, 255).astype(np.uint8)
    got = hw.read_board(frame)
    assert ["".join(row) for row in got] == board
