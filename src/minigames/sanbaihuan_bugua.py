# -*- coding: utf-8 -*-
"""卜卦盘三才归位（300环「妙趣横生」变体）：齿轮转格 BFS 求解。

2026-11-29 实机标定（可乐可口 36096466，长安凌紫萱；用户讲解目标排布）：
- 入口：任务追踪「妙趣横生[江湖历练任务]」（文案「听闻凌紫萱有一块
  『卜卦盘』…」）→ 凌紫萱对话 → 选项「拿来让我试试。」（已在
  TASK_ACCEPT_OPTIONS）→ 弹出卜卦盘面板。面板判据一律以面板锚点模板
  为准（同标题「妙趣横生」还会随机出别的玩法）。
- 盘面：8 个外圈槽位 + 中心格。4 个凸瓣槽位（顶/右/底/左）离盘心远
  （半径约 125px），4 个斜角格（右上/右下/左下/左上）离盘心近（约
  88px），中心格在盘心。开局四个字形（天/人/地/太极）随机分布在其
  中 4 个槽位；目标是唯一的：天=顶部凸瓣、人=左下斜角格、地=右下
  斜角格、太极=中心格（用户 2026-11-29 讲解 + 左侧石刻示意一致）。
- 机制（实机逐击验证）：点一个齿轮 = 该齿轮周围 4 格绕齿轮轴 90°
  顺时针各转一位（上→右→下→左）。四个齿轮分别驱动四个循环：
    顶部齿轮：顶→右上→中→左上→顶
    右侧齿轮：右上→右→右下→中→右上
    底部齿轮：中→右下→底→左下→中
    左侧齿轮：左上→中→左下→左→左上
  （顶/右两齿轮的循环在实机逐格核对过；底/左按同款顺时针规则，
  底齿轮未实击过，机制由四齿轮对称性推得。）
- 求解：齿轮操作不可交换（逆操作=再点 3 次），必须按有向图求最短
  序列；对 9P4=3024 种排布做反向 BFS 建全局策略表（全空间可达，
  无需担心死局——实机开局态 6 步、探索后态 5 步最短，最坏 9 步）。
- 完成判定：三才归位后盘面出现金色结算动画（约 2s，期间锚点模板
  掉分到 0.816）→ 面板自动关闭 → 任务追踪推进下一环（实机由
  妙趣横生推进到「安抚灵兽」），无额外确认步骤。

图像标定（2026-11-29 实机截帧，窗口 1378×831 窗口相对坐标）：
- 面板锚点 sanbaihuan_bugua_gear.png（58×58 顶部齿轮）：面板在场
  1.000（结算动画帧 0.816），对话框/他账号世界帧 ≤0.273，阈值 0.85；
- 字形模板 36~40px（金白笔画）：真实帧各槽位实测 0.876~1.000（最低
  为右上角光照差异下的人字），非面板帧最高 0.618，阈值 0.85；匹配点
  吸附到最近的槽位锚点（实测偏差 ≤8px，容差 30px），四个字形必须
  落在四个不同槽位，否则按识别失败处理（成功动画期中心横幅遮挡
  太极为已知不可读窗口，由面板关闭兜底）；
- 槽位锚点为字形实测中心（见 SLOT_ANCHORS）；底部凸瓣槽位实机未
  落过字形，锚点由瓣位数块中心 (688,530) 标定；
- 齿轮点击点：顶 (686,339)、右 (749,397)、底 (686,460)、左 (626,397)，
  实机逐击命中（齿轮命中区半径约 30px，坐标不敏感）。

import 期零副作用；面板内交互全部阻塞在 play() 内，任务侧只做「面板
在场即调用」（见 tasks/sanbaihuan.py `_wait_handler`）。
"""
import itertools
import time
from collections import deque

from ..core.app_utils import human_click, log
from ..device import map as game_map

# ---- 槽位（索引与 SLOT_ANCHORS 一一对应）----
SLOT_N, SLOT_NE, SLOT_E, SLOT_SE = 0, 1, 2, 3
SLOT_S, SLOT_SW, SLOT_W, SLOT_NW, SLOT_C = 4, 5, 6, 7, 8
SLOT_NAMES = ("N", "NE", "E", "SE", "S", "SW", "W", "NW", "C")
SLOT_LABELS = ("顶", "右上", "右", "右下", "底", "左下", "左", "左上", "中")
# 字形实测中心（2026-11-29 截帧；与槽位一一对应）
SLOT_ANCHORS = ((681, 272), (748, 340), (810, 399), (750, 461), (688, 530),
                (624, 463), (560, 397), (622, 335), (686, 402))
SLOT_SNAP = 30.0                      # 匹配点吸附到槽位锚点的最大距离（实测 ≤8）

# ---- 齿轮与循环（click 后该齿轮周围 4 格顺时针转一位）----
GEAR_ORDER = ("N", "E", "S", "W")
GEAR_POINTS = {"N": (686, 339), "E": (749, 397),
               "S": (686, 460), "W": (626, 397)}
GEAR_LABELS = {"N": "顶部齿轮", "E": "右侧齿轮", "S": "底部齿轮", "W": "左侧齿轮"}
GEAR_CYCLES = {
    "N": {SLOT_N: SLOT_NE, SLOT_NE: SLOT_C, SLOT_C: SLOT_NW, SLOT_NW: SLOT_N},
    "E": {SLOT_NE: SLOT_E, SLOT_E: SLOT_SE, SLOT_SE: SLOT_C, SLOT_C: SLOT_NE},
    "S": {SLOT_C: SLOT_SE, SLOT_SE: SLOT_S, SLOT_S: SLOT_SW, SLOT_SW: SLOT_C},
    "W": {SLOT_NW: SLOT_C, SLOT_C: SLOT_SW, SLOT_SW: SLOT_W, SLOT_W: SLOT_NW},
}
SYMBOLS = ("天", "人", "地", "太极")
# 目标局面（用户 2026-11-29 讲解，唯一解）：天上/人左下/地右下/太极居中
GOAL_STATE = {"天": SLOT_N, "人": SLOT_SW, "地": SLOT_SE, "太极": SLOT_C}

# ---- 面板判据 ----
PANEL_TEMPLATE = "sanbaihuan_bugua_gear.png"
PANEL_BAND = (600, 270, 780, 410)      # 顶部齿轮搜索条带
PANEL_THRESHOLD = 0.85                 # 在场 1.000 / 结算动画 0.816 / 负帧 ≤0.273
PLATE_BAND = (530, 240, 880, 570)      # 盘面字形搜索区（避开左下石刻示意 x<530）
SYMBOL_TEMPLATES = (
    ("天", "sanbaihuan_bugua_tian.png"),
    ("人", "sanbaihuan_bugua_ren.png"),
    ("地", "sanbaihuan_bugua_di.png"),
    ("太极", "sanbaihuan_bugua_taiji.png"),
)
SYMBOL_THRESHOLD = 0.85                # 真实 ≥0.876 / 负帧 ≤0.618

# ---- 节奏（实机逐击 0.55~0.9s 均稳定；旋转动画期间不读数）----
GEAR_CLICK_GAP = 0.55                  # 齿轮点击间隔
POST_SEQ_SETTLE = 0.45                 # 一轮点击后的落定等待
STABLE_READ_GAP = 0.15                 # 双读一致间隔（防动画中间态误读）
READ_RETRY = 0.12                      # 截图失败/读数失败重试间隔
GONE_GAP = 0.25                        # 面板关闭双帧确认间隔
BAD_READ_TIMEOUT = 5.0                 # 面板在场但盘面持续读不出的放弃时长
SOLVED_CLOSE_WAIT = 3.0                # 已归位后面板关闭等待上限
PLAY_TIMEOUT = 60.0                    # 单次进入面板的求解总时限
MAX_CLICKS = 30                        # 单次进入的总点击上限（最坏 9 步/盘）

# ---- 全局策略表（首次求解时反向 BFS 建一次，全空间 O(1) 查询）----
_NEXT_GEAR = None                      # {state_key: 通向目标的齿轮}
_STATE_SPACE = None                    # 全部 3024 种排布（建表用）


def _key(state):
    return tuple(sorted(state.items()))


def _all_states():
    """全部 9P4=3024 种字形排布（每个字形落一个不同槽位）。"""
    return [dict(zip(SYMBOLS, perm))
            for perm in itertools.permutations(range(9), len(SYMBOLS))]


def apply_gear(state, gear):
    """单击一个齿轮后的新盘面（该齿轮周围 4 格各顺时针转一位）。"""
    cycle = GEAR_CYCLES[gear]
    return {sym: cycle.get(slot, slot) for sym, slot in state.items()}


def _build_policy():
    """反向 BFS：对全部排布求出「离目标的下一步齿轮」。

    齿轮操作不可交换（逆操作不是单次点击），到目标的最短序列必须在
    有向图上求：枚举每状态每齿轮的一步后继，从目标沿反边 BFS——全
    空间 3024 种排布均可达目标（实机路线一致，最坏 9 步）。
    """
    global _NEXT_GEAR, _STATE_SPACE
    if _NEXT_GEAR is not None:
        return
    states = _all_states()
    _STATE_SPACE = states
    rev = {}                                   # 后继 key -> [(前驱 state, 齿轮)]
    for st in states:
        for g in GEAR_ORDER:
            rev.setdefault(_key(apply_gear(st, g)), []).append((st, g))
    goal_key = _key(GOAL_STATE)
    next_gear = {}
    seen = {goal_key}
    q = deque([GOAL_STATE])
    while q:
        cur = q.popleft()
        for prev, g in rev.get(_key(cur), ()):
            k = _key(prev)
            if k in seen:
                continue
            seen.add(k)
            next_gear[k] = g                    # prev 点 g 就离目标更近一步
            q.append(prev)
    _NEXT_GEAR = next_gear


def solve(state):
    """当前盘面 → 最短齿轮点击序列（齿轮名列表）；不可解/非法返回 None。

    纯函数接口供单测；全空间可解（3024 种排布均达目标），返回 None
    只可能是盘面识别异常（槽位冲突/读错字形）。
    """
    if not isinstance(state, dict) or set(state) != set(SYMBOLS):
        return None
    if sorted(state.values()) != sorted(set(state.values())):
        return None                             # 有重复槽位
    if any(not isinstance(v, int) or not 0 <= v <= 8 for v in state.values()):
        return None
    if state == GOAL_STATE:
        return []
    _build_policy()
    seq = []
    cur = dict(state)
    for _ in range(12):                         # 最坏实测 9 步，12 为保护上限
        g = _NEXT_GEAR.get(_key(cur))
        if g is None:
            return None
        seq.append(g)
        cur = apply_gear(cur, g)
        if cur == GOAL_STATE:
            return seq
    return None


def state_from_points(points):
    """字形匹配中心 {symbol: (x, y)} → 盘面 {symbol: slot}；非法返回 None。

    吸附规则：每个字形取最近的槽位锚点（距离 ≤SLOT_SNAP）；四个字形
    必须落在四个不同槽位——碰撞/超距都视为识别失败，不猜、不盲点。
    """
    state = {}
    for sym in SYMBOLS:
        pt = points.get(sym)
        if not pt:
            return None
        best, best_d = None, None
        for idx, (ax, ay) in enumerate(SLOT_ANCHORS):
            d = ((pt[0] - ax) ** 2 + (pt[1] - ay) ** 2) ** 0.5
            if best_d is None or d < best_d:
                best, best_d = idx, d
        if best_d is None or best_d > SLOT_SNAP:
            return None
        if best in state.values():
            return None
        state[sym] = best
    return state


def _fmt_state(state):
    return " ".join(f"{sym}@{SLOT_LABELS[state[sym]]}" for sym in SYMBOLS)


def _capture(win):
    """窗口截图（不抢焦点）；失败重试一次。"""
    for _ in range(2):
        img = win.capture(force_activate=False)
        if img is not None:
            return img
        time.sleep(0.15)
    return None


def _panel_present(bgr):
    """顶部齿轮锚点在面板条带内命中即面板在场。"""
    score, _pt = game_map.best_match_np(bgr, PANEL_TEMPLATE, region=PANEL_BAND)
    return score >= PANEL_THRESHOLD


def is_ready(frame_bgr):
    """单帧判定卜卦盘面板是否在场（wait_handler 每轮询触发）。"""
    try:
        return _panel_present(frame_bgr)
    except Exception:
        return False


def _read_state(bgr):
    """读盘面：四个字形各取盘区最高分匹配点 → 吸附槽位；失败返回 None。"""
    points = {}
    for sym, tpl in SYMBOL_TEMPLATES:
        score, pt = game_map.best_match_np(bgr, tpl, region=PLATE_BAND)
        if score < SYMBOL_THRESHOLD:
            return None
        points[sym] = pt
    return state_from_points(points)


def _wait_close(win):
    """已归位后等面板关闭（结算动画期锚点掉分，双帧确认）。"""
    deadline = time.time() + SOLVED_CLOSE_WAIT
    misses = 0
    while time.time() < deadline:
        time.sleep(0.2)
        frame = _capture(win)
        if frame is None:
            continue
        if _panel_present(game_map.bgr_frame(frame)):
            misses = 0
        else:
            misses += 1
            if misses >= 2:
                return True
    return False


def play(win, first_img=None, prefix="300环"):
    """面板内完整求解（阻塞到面板关闭/超时）。返回 (是否完成, 描述)。

    流程：读盘面（双读一致才动）→ 已归位则等面板关闭 → BFS 最短序列
    逐击齿轮（每击前复检面板在场）→ 落定后重读盘面，循环到面板关闭。
    点击序列中途若有一下被吞，重读后按新盘面重新求解（自愈）。
    """
    try:
        return _play(win, first_img, prefix)
    except Exception as exc:  # 小游戏异常不得打断任务主循环
        log(f"[{prefix}] 卜卦盘小游戏异常：{exc!r}", "ERROR")
        return False, f"卜卦盘小游戏异常：{exc!r}"


def _play(win, first_img, prefix):
    deadline = time.time() + PLAY_TIMEOUT
    frame = first_img if first_img is not None else _capture(win)
    total_clicks = 0
    prev_state = None
    bad_since = None
    log(f"[{prefix}] 卜卦盘三才归位开始 {time.strftime('%H:%M:%S')}", "SYS")
    while time.time() < deadline:
        if frame is None:
            time.sleep(READ_RETRY)
            frame = _capture(win)
            continue
        bgr = game_map.bgr_frame(frame)
        if not _panel_present(bgr):
            # 面板关闭双帧确认（旋转/结算动画期间锚点可能短暂掉分）
            time.sleep(GONE_GAP)
            frame = _capture(win)
            if frame is not None and _panel_present(game_map.bgr_frame(frame)):
                prev_state = None
                continue
            return True, "卜卦盘面板已关闭（按完成处理）"
        state = _read_state(bgr)
        if state is None:
            if bad_since is None:
                bad_since = time.time()
            elif time.time() - bad_since >= BAD_READ_TIMEOUT:
                return False, (f"盘面识别失败：面板在场但 "
                               f"{BAD_READ_TIMEOUT:.0f}s 内读不出四个字形")
            time.sleep(READ_RETRY)
            frame = _capture(win)
            continue
        bad_since = None
        if state != prev_state:
            # 双读一致才动：防把旋转动画中间态当真盘面
            prev_state = state
            time.sleep(STABLE_READ_GAP)
            frame = _capture(win)
            continue
        if state == GOAL_STATE:
            if _wait_close(win):
                return True, "盘面已三才归位，面板已关闭"
            return False, (f"盘面已三才归位但 {SOLVED_CLOSE_WAIT:.1f}s 内"
                           f"面板未关闭（按已成功处理）")
        seq = solve(state)
        if seq is None:
            return False, (f"盘面 {_fmt_state(state)} 无解（识别可能异常），"
                           f"停手不盲点")
        if total_clicks + len(seq) > MAX_CLICKS:
            return False, (f"点击次数将超上限（{total_clicks}+{len(seq)} > "
                           f"{MAX_CLICKS}），停止求解")
        log(f"[{prefix}] 卜卦盘：盘面 {_fmt_state(state)} → "
            f"{len(seq)} 步：{'→'.join(GEAR_LABELS[g] for g in seq)}", "SYS")
        for g in seq:
            frame = _capture(win)
            if frame is None:
                break
            if not _panel_present(game_map.bgr_frame(frame)):
                break  # 交回主循环走面板关闭确认
            human_click(win, GEAR_POINTS[g][0], GEAR_POINTS[g][1])
            total_clicks += 1
            time.sleep(GEAR_CLICK_GAP)
        prev_state = None
        time.sleep(POST_SEQ_SETTLE)
        frame = _capture(win)
    return False, f"超时（{PLAY_TIMEOUT:.0f}s）未完成三才归位"
