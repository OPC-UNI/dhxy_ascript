# -*- coding: utf-8 -*-
"""整理货物（300环「妙趣横生」变体）：8×8 同色连通消除，累计 5000 分通关。

2026-12-03 实机全流程验证（洛阳 李道宗，窗口 1378×831 窗口相对坐标）：
- 入口：任务追踪「妙趣横生[江湖历练任务]」→ 点绿字到 NPC → 对话框选项
  「帮忙整理货物(达到5000即可)」（已在 TASK_ACCEPT_OPTIONS）→ 弹出
  「货物成山」面板（书页 + 8×8 货物网格 + 右侧分数/技能区）。
- 面板判据（用户 2026-12-03 指定）：左侧书脊「货物成山」模板
  sanbaihuan_huowu_panel.png —— 模板在场 = 游戏进行中，消失 = 游戏结束。
  实测：面板帧（含换车过渡空盘帧）1.000，世界/对话框/结算后帧 ≤0.144，
  阈值 0.9；连续 3 轮未命中判定面板关闭。
- 规则（实机标定，得分公式用面板分数对照验证）：
  * 点击任一格子 = 消除其四连通同类整组（n≥2 才可点，单格点击无响应）；
    得分 = 5×n²（实测 2 格 +20、5 格 +125、6 格 +180；面板分数是花体
    数字，OCR 会把 180 误读成 100——分数只用于日志，判定不依赖它）。
  * 消除后同列上方棋子向下掉落（列内重力，空位留在顶部），不补新棋子。
  * 无可行消除时自动换一车（第 N 关，累计分数保留，新盘面约 1~2s
    渐次填充）；换车时**会刷出特殊棋子（白发人物头像，不是五种货物
    之一），点击它即触发换车**——2026-12-03 两处无解均以此解卡。
  * 累计分数到 5000 即通关：面板自动关闭、追踪推进下一环（实测经验
    奖励弹窗 633096）；4 次换车（第 5 关）内未到 5000 按失败处理。
- 策略：得分对组大小平方敏感 → 尽量合并大组再消。每步在模拟盘面上做
  深度 5 / 束宽 8 的前瞻搜索（点击→重力→后续可得 5m² 总和最大化），
  取总收益最大的一步（离线随机盘面平均每车 ~1384 分，单步 ~0.2s）；
  实机一局以深度 3/束宽 6 即通关（第一~四关累计
  1195→3370→4260→5000+，第 4 关到线自动结束，全程未用技能）。
- 技能（绝境逢生/冰刃术/偷天换日，各 1 次）本局未使用也未标定：无解
  时优先找特殊棋子；确无特殊棋子时 Esc 关面板交回跟踪（本环被跳过），
  若实测无特殊棋子常见再补技能链。

import 期零副作用；面板内交互全部阻塞在 play() 内，任务侧只做「面板
在场即调用」（见 tasks/sanbaihuan.py `_wait_handler`）。
"""
import time

from ..core import debug_overlay
from ..core.app_utils import human_click, log
from ..device import map as game_map

# ---- 网格几何（2026-12-03 实机四关一致）----
GRID_ORIGIN = (438, 274)      # 首格中心（窗口相对坐标）
GRID_STEP = 43.3              # 格距（横纵实测 43.3）
GRID_N = 8                    # 8×8
CELL_HALF = 14                # 单格采样半宽（中心 28×28 区域均值/方差）

# ---- 空位判定：格内亮度标准差/均值（背景纯色方差低，棋子图标高对比）----
EMPTY_STD = 14.0              # 实测空位 std≤10，棋子 std≥35
EMPTY_MEAN = 50.0             # 极暗空位（26,21,16）均值兜底

# ---- 五种货物配色（RGB 均值，2026-12-03 四关实测稳定；BGR 帧解包后比较）----
# b 蓝钱袋(113,139,162) r 红苹果(168,81,73) g 绿翡翠(100,145,126)
# p 紫裙(127,111,155) o 金罐(133,112,70)；不匹配任何规则 → "?"（特殊
# 棋子/未知棋子，无解换车时作为候选）

# ---- 面板判据（用户 2026-12-03 指定：书脊模板消失=游戏结束）----
PANEL_TEMPLATE = "sanbaihuan_huowu_panel.png"
PANEL_BAND = (330, 280, 430, 580)   # 书脊搜索条带（含余量）
PANEL_THRESHOLD = 0.9               # 面板帧 1.000 / 负帧 ≤0.144
PANEL_MISS_POLLS = 3                # 连续未命中轮数 → 面板关闭

# ---- 节奏（秒）----
CLICK_GAP = 0.55              # 每次消除后等待盘面稳定（实测 <0.5s 落定，留余量）
SPECIAL_WAIT = 0.7            # 点特殊棋子后等待换车反应
STUCK_WAIT = 1.5              # 无解且无特殊棋子时的二次确认等待
FILL_TIMEOUT = 4.0            # 换车后新盘面填充等待上限（实测 1~2s）
POLL_GAP = 0.2                # 面板未命中/等待时的轮询间隔
GAME_TIMEOUT = 300.0          # 单局总超时（实测一局约 40~60s 通关）

# ---- 搜分/日志 ----
# 前瞻搜索：随机盘面离线模拟 10 局，平均每车真实得分 d2b6≈1046、
# d3b6≈1080、d5b8≈1384（单步最坏 ~190ms，远低于点击间隔）；深度/束宽
# 越大合并规划越远，5000 目标下留足余量。
SEARCH_DEPTH = 5              # 前瞻深度（本步 + 后续 4 步）
SEARCH_BEAM = 8               # 每层保留候选组数（按组大小降序）
SCORE_REGION = (830, 303, 905, 332)   # 当前分数数字区（OCR 仅日志用）
SCORE_LOG_EVERY = 10          # 每 N 次消除读一次分数
MAX_FAIL_STREAK = 4           # 连续点击盘面不变（识别错误兜底）上限

_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
_MEMO = {}


def classify_cell(cell):
    """单格 BGR 像素 → 类型字符（"." 空 / b r g p o / "?" 未知）。

    cell: H×W×3 BGR ndarray（格中心采样区）。
    """
    mean_b, mean_g, mean_r = cell.reshape(-1, 3).mean(axis=0)
    bright = cell.mean(axis=2)
    if bright.std() < EMPTY_STD or bright.mean() < EMPTY_MEAN:
        return "."
    if mean_r - mean_g > 60:
        return "r"
    if mean_g - mean_r > 30 and mean_g - mean_b > 10:
        return "g"
    if mean_b - mean_g > 25 and mean_r - mean_g > 5:
        return "p"
    if mean_b - mean_g > 18 and mean_r <= mean_g:
        return "b"
    if mean_r - mean_g > 15 and mean_g - mean_b > 30:
        return "o"
    return "?"


def cell_center(row, col):
    """格 (row, col) → 窗口相对点击中心坐标。"""
    x = int(GRID_ORIGIN[0] + GRID_STEP * col)
    y = int(GRID_ORIGIN[1] + GRID_STEP * row)
    return x, y


def read_board(bgr):
    """整盘读取 → 8×8 类型网格（元组套元组，可作 memo 键）。"""
    h, w = bgr.shape[:2]
    rows = []
    for r in range(GRID_N):
        y = int(GRID_ORIGIN[1] + GRID_STEP * r)
        line = []
        for c in range(GRID_N):
            x = int(GRID_ORIGIN[0] + GRID_STEP * c)
            l, t = max(0, x - CELL_HALF), max(0, y - CELL_HALF)
            rr, bb = min(w, x + CELL_HALF), min(h, y + CELL_HALF)
            if rr - l < 8 or bb - t < 8:
                line.append("?")
                continue
            line.append(classify_cell(bgr[t:bb, l:rr]))
        rows.append(tuple(line))
    return tuple(rows)


def find_groups(grid):
    """四连通同类分组（只返回 n≥2 的组），元素为 (row, col) 元组。"""
    seen = set()
    out = []
    for r in range(GRID_N):
        for c in range(GRID_N):
            t = grid[r][c]
            if t in ".?" or (r, c) in seen:
                continue
            stack = [(r, c)]
            seen.add((r, c))
            cells = []
            while stack:
                y, x = stack.pop()
                cells.append((y, x))
                for dy, dx in _DIRS:
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < GRID_N and 0 <= nx < GRID_N \
                            and (ny, nx) not in seen and grid[ny][nx] == t:
                        seen.add((ny, nx))
                        stack.append((ny, nx))
            if len(cells) >= 2:
                out.append(cells)
    return out


def special_candidates(grid):
    """无解时可点击的特殊棋子候选（非空且不认识的格子）。"""
    return [(r, c) for r in range(GRID_N) for c in range(GRID_N)
            if grid[r][c] == "?"]


def apply_move(grid, cells):
    """消除一组 → 列内重力落底后的新网格。"""
    ng = [list(row) for row in grid]
    for y, x in cells:
        ng[y][x] = "."
    for x in range(GRID_N):
        col = [ng[y][x] for y in range(GRID_N) if ng[y][x] != "."]
        col = ["."] * (GRID_N - len(col)) + col
        for y in range(GRID_N):
            ng[y][x] = col[y]
    return tuple(tuple(r) for r in ng)


def _search(grid, depth):
    """(value, first_cells)：从当前盘面起 future 可得的 5n² 总和最大序列。"""
    if depth <= 0:
        return 0, None
    key = (grid, depth)
    hit = _MEMO.get(key)
    if hit is not None:
        return hit
    if len(_MEMO) > 20000:
        _MEMO.clear()
    moves = sorted(find_groups(grid), key=len, reverse=True)
    if not moves:
        _MEMO[key] = (0, None)
        return _MEMO[key]
    best = (0, None)
    for cells in moves[:SEARCH_BEAM]:
        n = len(cells)
        sub, _ = _search(apply_move(grid, cells), depth - 1)
        v = 5 * n * n + sub
        if v > best[0]:
            best = (v, cells)
    _MEMO[key] = best
    return best


def best_move(grid, depth=SEARCH_DEPTH):
    """前瞻选最优一步（(value, cells)）；无可行组返回 (0, None)。"""
    return _search(grid, depth)


def mask_cells(grid, cells):
    """把指定格子标记为不可点（"?"），用于点击无效兜底。"""
    ng = [list(row) for row in grid]
    for y, x in cells:
        ng[y][x] = "?"
    return tuple(tuple(r) for r in ng)


def is_ready(frame_bgr):
    """单帧判定面板是否在场（wait_handler 每轮询触发，条带匹配 ~10ms）。"""
    if frame_bgr is None:
        return False
    score, _pt = game_map.best_match_np(
        frame_bgr, PANEL_TEMPLATE, region=PANEL_BAND)
    return score >= PANEL_THRESHOLD


def _ocr_score(img):
    """当前分数（OCR 仅日志；花体数字可能误读，判定不依赖）。"""
    try:
        items, _ = game_map.ocr_regions(img, (SCORE_REGION,))
    except Exception:
        return None
    text = "".join(t for t, _r, s in items if s >= 0.5)
    digits = "".join(ch for ch in text if ch.isdigit())
    return int(digits) if digits else None


def _click_cell(win, row, col):
    x, y = cell_center(row, col)
    human_click(win, x, y)


def _capture_bgr(win):
    img = win.capture(force_activate=False)
    if img is None:
        return None, None
    return img, game_map.bgr_frame(img)


def _press_esc(win):
    """Esc 关闭面板兜底（与其它小游戏同实现）。"""
    from ..core import app_utils
    if app_utils.silent_mode_on():
        from ..device import silent_click  # 延迟导入（避免模块级循环）
        return silent_click.send_silent_hotkey(win, (), "esc") is not None
    if app_utils.keyboard_ok(win):
        from ascript.windows.hardware.keyboard import Keyboard
        Keyboard.key("esc")
        return True
    return False


def _confirm_gone(win, polls=PANEL_MISS_POLLS):
    """面板连续未命中确认消失（防单帧掉分误判；消失后禁止再点世界）。"""
    for _ in range(polls):
        _img, bgr = _capture_bgr(win)
        if bgr is not None and is_ready(bgr):
            return False
        time.sleep(POLL_GAP)
    return True


def _wait_filled(win, deadline):
    """换车后等待新盘面填充：连续两帧盘面一致且存在可消除组才算就绪。"""
    t0 = time.time()
    last = None
    stable = 0
    while time.time() < deadline and time.time() - t0 < FILL_TIMEOUT:
        _img, bgr = _capture_bgr(win)
        if bgr is None or not is_ready(bgr):
            time.sleep(POLL_GAP)
            continue
        grid = read_board(bgr)
        if grid == last:
            stable += 1
            if stable >= 1 and find_groups(grid):
                return grid
        else:
            last = grid
            stable = 0
        time.sleep(POLL_GAP)
    return None


def play(win, first_img=None, prefix="300环"):
    """整理货物小游戏闭环（阻塞到面板关闭/无解放弃/超时）。

    返回 (是否正常结束(面板关闭), 描述)。
    """
    t_start = time.time()
    deadline = t_start + GAME_TIMEOUT
    log(f"[{prefix}]整理货物小游戏开始 {time.strftime('%H:%M:%S')}，"
        f"目标 5000 分（得分=5×n²，优先合并大组）", "SYS")
    debug_overlay.set_phase("整理货物")
    img = first_img
    clicks = 0
    panel_miss = 0
    fail_streak = 0
    fail_cells = set()
    clicked_grid = None
    clicked_cell = None
    last_score = None
    reason = "超时"
    while time.time() < deadline:
        if img is None:
            img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.1)
            continue
        bgr = game_map.bgr_frame(img)
        if not is_ready(bgr):
            panel_miss += 1
            img = None
            if panel_miss >= PANEL_MISS_POLLS:
                reason = "面板已关闭"
                break
            time.sleep(POLL_GAP)
            continue
        panel_miss = 0
        grid = read_board(bgr)
        # 上一步无效兜底：盘面与点击前完全一致 → 该格识别错误，屏蔽后重选
        if clicked_grid is not None and clicked_cell is not None \
                and grid == clicked_grid:
            fail_cells.add(clicked_cell)
            fail_streak += 1
            log(f"[{prefix}]整理货物：点击 {clicked_cell} 后盘面未变"
                f"（{fail_streak}/{MAX_FAIL_STREAK}），屏蔽该组", "WARN")
            clicked_grid = None
            clicked_cell = None
            if fail_streak >= MAX_FAIL_STREAK:
                reason = "连续点击无效"
                break
        elif clicked_grid is not None:
            fail_streak = 0
            fail_cells.clear()
            clicked_grid = None
            clicked_cell = None
        decision = mask_cells(grid, fail_cells) if fail_cells else grid
        moves = find_groups(decision)
        if moves:
            value, cells = best_move(decision)
            if cells is None:
                cells = max(moves, key=len)
            y, x = cells[0]
            _click_cell(win, y, x)
            clicked_grid = grid
            clicked_cell = (y, x)
            clicks += 1
            img = None
            time.sleep(CLICK_GAP)
            if clicks % SCORE_LOG_EVERY == 0:
                im_chk, bgr_chk = _capture_bgr(win)
                if bgr_chk is not None and is_ready(bgr_chk):
                    last_score = _ocr_score(im_chk)
                    log(f"[{prefix}]整理货物：已消除 {clicks} 次，"
                        f"当前分数 {last_score}，本步组大小 {len(cells)}"
                        f"（预期收益 {value}）", "SYS")
            continue
        # ---- 无可行消除：找特殊棋子换车 ----
        cands = special_candidates(decision)
        log(f"[{prefix}]整理货物：盘面无可行消除（已消除 {clicks} 次，"
            f"分数 {last_score}），特殊棋子候选 {cands}", "SYS")
        switched = None
        panel_lost = False
        for (y, x) in cands:
            _click_cell(win, y, x)
            time.sleep(SPECIAL_WAIT)
            _im2, bgr2 = _capture_bgr(win)
            if bgr2 is None:
                continue
            if not is_ready(bgr2):
                # 面板可能已关闭：确认后立即停手（绝不再点世界）
                if _confirm_gone(win):
                    panel_lost = True
                break
            grid2 = read_board(bgr2)
            if grid2 != grid:
                switched = grid2
                break
        if panel_lost:
            reason = "面板已关闭"
            break
        if switched is None:
            # 特殊棋子可能延迟刷出：等一下重读
            time.sleep(STUCK_WAIT)
            _im3, bgr3 = _capture_bgr(win)
            if bgr3 is None:
                continue
            if not is_ready(bgr3):
                if _confirm_gone(win):
                    reason = "面板已关闭"
                    break
                continue
            grid3 = read_board(bgr3)
            if find_groups(grid3) or special_candidates(grid3) != cands:
                switched = grid3
        if switched is None:
            reason = "无可行消除且无特殊棋子"
            break
        new_grid = _wait_filled(win, deadline)
        if new_grid is None:
            # 新盘面迟迟不可读：若面板已关闭按结束处理
            _im4, bgr4 = _capture_bgr(win)
            if bgr4 is None or not is_ready(bgr4):
                reason = "面板已关闭" if _confirm_gone(win) else "换车后盘面未就绪"
            else:
                reason = "换车后盘面未就绪"
            break
        log(f"[{prefix}]整理货物：特殊棋子触发换车，新盘面可消除组 "
            f"{len(find_groups(new_grid))} 个（分数保留）", "SYS")
        fail_cells.clear()
        fail_streak = 0
        clicked_grid = None
        clicked_cell = None
        img = None
    # ---- 收尾 ----
    if reason == "面板已关闭":
        # 面板已关闭：抓帧读最终分数不可能，用最近一次记录兜底
        cost = time.time() - t_start
        log(f"[{prefix}]整理货物结束（{reason}）：共消除 {clicks} 次，"
            f"最近分数 {last_score}，用时 {cost:.1f}s", "SYS")
        ok = True
    else:
        check_img = win.capture(force_activate=False)
        if check_img is not None and is_ready(game_map.bgr_frame(check_img)):
            log(f"[{prefix}]整理货物：{reason}，面板仍在，Esc 兜底关闭"
                f"（本环大概率被跳过）", "WARN")
            _press_esc(win)
        else:
            log(f"[{prefix}]整理货物结束（{reason}）：面板不在场", "WARN")
        ok = False
    return ok, f"整理货物结束（{reason}，消除 {clicks} 次，分数 {last_score}）"
