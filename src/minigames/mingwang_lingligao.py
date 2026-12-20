"""名望·灵力镐（大唐边境蕴灵石头 → 到达 → 任务储物格用镐 → 开采石头）。"""
import time

from ..core.app_utils import log, human_click
from ..device import map as game_map
from ..device.map import bgr_frame as _bgr_frame
from ..device import task_tracker
from ..device.battle import is_in_battle
from ..device import items as item_catalog
from . import pochufengyin as _pochu_minigame
from .mingwang_common import (_bag_box_on_frame, _close_bag_quiet,
                              _seal_dialog_blocking, _seal_link_point,
                              _seal_pos, _seal_sig, _use_task_item)

# ---- 灵力镐（魔族）：追踪「前往大唐边境，使用灵力镐」→ 点蕴灵石头 → 到达 → 任务储物格用镐 ----
# 用户 2026-11-10 流程：任务追踪出现「前往大唐边境，使用灵力镐」→ 点击
# 任务追踪绿色文案**蕴灵石头**自动寻路 → 到达目的地（位置连续
# 稳定且在目标地图）→ 打开背包任务储物格（与修罗回城符/唤风符同格）→
# 右键使用灵力镐（mingwang_lingligao.png）。到达判定复用五庄封印/五倍
# 显形镜的「位置连续稳定」逻辑；用镐后任务推进（子目标变化/任务完成/
# 进入战斗）由 follow 引擎与 battle 线程继续托管，本状态机触发词消失即
# 复位（连续 PICK_ABSENT_RESET 轮不见触发词）。
# **初始须先见位移**（_pick_need_move=True）：魔族领取点与执行地图同为
# 大唐边境，若领取后站在领取点原地（位置稳定）就直接用镐会打空——链接
# 点击后必须看到位移（寻路已启动）才允许到达/用镐；点链接后长时间无位移
# 连续 PICK_STUCK_CYCLES_USE 个重点周期仍不动，视为已在目的地（链接点击
# 后原地不动），放行用镐。
PICK_TASK_KEYWORDS = ("灵力镐", "灵力稿", "灵力搞")  # 追踪触发词（含 OCR 形近字）
PICK_MAP = "大唐边境"                  # 目标地图（到达判定须在此图）
# 绿色链接定位关键词（按顺序取首个命中）。2026-11-10 实机截图标定：
# 追踪文案为「前往大唐边境，使用 灵力镐 /，用合适的力道开凿 蕴灵石头
# (412,45)。」——两处都是亮绿链接，但可导航的是**蕴灵石头**；「灵力镐」
# 点开的是物品说明（用户反馈点错）。因此只按蕴灵石头定位（短词「蕴灵」
# 作 OCR 截断/形近兜底），其余绿字一律不点，未读到时等待重试。
PICK_LINK_KEYWORDS = ("蕴灵石头", "蕴灵")
PICK_ARRIVE_POLLS = 3                   # 位置连续稳定轮询数判定到达（同封印）
PICK_POS_TOLERANCE = 3                  # 坐标稳定容差（像素）
PICK_MOVE_DELTA = 5                     # 判定寻路已启动的位移阈值
PICK_MOVE_STUCK_MAX = 4                 # 点链接后位置连续不变轮询数 → 重点链接
PICK_STUCK_CYCLES_USE = 3               # 连续重点周期仍无位移 → 视为已在目的地，允许用镐
PICK_LINK_RETRY_AFTER = 20.0            # 原地静止且不在目标地图时的重点链接间隔（秒）
PICK_USE_GRACE = 3.0                    # 用镐后等待任务推进的宽限（秒）
PICK_USE_RETRY_AFTER = 15.0             # 触发词仍在时的用镐重试间隔（秒）
PICK_USE_RETRY_MAX = 2                  # 最多重试用镐次数
PICK_ABSENT_RESET = 5                   # 触发词连续缺失轮询数 → 状态复位
PICK_BAG_CLOSE_INTERVAL = 2.0           # 残留背包检测/关闭最小间隔（秒）
PICK_ITEM_ICON = item_catalog.icon("lingligao")  # 灵力镐（用户素材，46×42）
PICK_ITEM_LABEL = "灵力镐"
PICK_ITEM_THRESHOLD = 0.8               # 物品图标匹配阈值（静态图标）
PICK_ITEM_FIND_TIMEOUT = 10.0           # 任务储物格中查找灵力镐的时限（秒）

# ---- 用镐后「开采石头」小游戏（2026-11-10 用户规则）----
# 使用灵力镐后出现窗口标题 kaicaishitou.png（用户素材，164×17）→ 复用
# 破除封印/钓鱼同款进度条小游戏闭环 pochufengyin.play_pochufengyin。
# **长按运输 + 点按维持（hold=True + hold_catch=True，2026-11-10 用户
# 技巧）**：开始后按钮为「长按」，长按推进极快（~2.4 刻度/秒）、目标带
# 仅 ~1 刻度宽且进带不锁定——钓鱼式按住到结束必然冲过目标带、松手又
# 整体回退判失败。改为：长按把填充推过带上缘 → 松手让它回落 → 回到
# C（带中心）后改为短段长按 bang-bang 维持（P≤C-LO 按住、P≥C-HI 松手，
# 围绕 C 振荡到窗口结束），掉出带下重新长按（见 pochufengyin.POCHU_CATCH_*）。「长按」
# 按钮为小游戏通用美术，复用玄枢钓鱼模板 xuanshu_diaoyu_changan.png。
# 窗口检测同蛟魔探秘钓鱼：armed 门控（用镐成功起 PICK_MINING_ARM_TIMEOUT
# 内有效）+ 限频（每 PICK_MINING_CHECK_INTERVAL 在 POCHU_REGION 内匹配
# 标题），命中即阻塞执行到标题消失；未 armed 零成本。
PICK_MINING_TITLE_ICON = "kaicaishitou.png"
PICK_MINING_HOLD_ICON = "xuanshu_diaoyu_changan.png"  # 「长按」按钮（同引擎通用美术）
PICK_MINING_ARM_TIMEOUT = _pochu_minigame.POCHU_ARM_TIMEOUT
PICK_MINING_CHECK_INTERVAL = _pochu_minigame.POCHU_CHECK_INTERVAL
# 状态机（对齐五庄封印）：0=等到达/用镐；1=已用镐等任务推进。
# 不做战斗判定——战斗由 follow_task/battle 线程托管。
_pick_phase = 0
_pick_stable = 0            # 位置连续稳定轮询数
_pick_last_pos = None       # 上次位置
_pick_need_move = True      # 触发词出现后须位置先变化才允许用镐（领取点防打空）
_pick_walk_from = None      # 移动验证起点位置
_pick_move_stuck = 0        # 位置连续不变轮询数
_pick_stuck_cycles = 0      # 连续重点周期数（≥PICK_STUCK_CYCLES_USE 放行用镐）
_pick_use_at = 0.0          # 上次用镐时间（宽限窗口起点）
_pick_use_retries = 0       # 用镐重试次数
_pick_missing = 0           # 触发词连续缺失轮询数（≥5 复位）
_pick_bag_close_at = 0.0    # 上次残留背包检测时间（限频）
_pick_link_at = 0.0         # 上次点击链接时间（重点间隔）
_pick_mining_armed_at = 0.0  # 用镐成功时间；>0 且未超时=开采石头窗口检测开启
_pick_mining_last_check = 0.0  # 上次开采石头窗口检测时间（限频）


def _reset_pick_state():
    """灵力镐状态机复位（新任务领取成功/跨任务防残留）。"""
    global _pick_phase, _pick_stable, _pick_last_pos, _pick_need_move, \
        _pick_walk_from, _pick_move_stuck, _pick_stuck_cycles, _pick_use_at, \
        _pick_use_retries, _pick_missing, _pick_bag_close_at, _pick_link_at, \
        _pick_mining_armed_at, _pick_mining_last_check
    _pick_phase = 0
    _pick_stable = 0
    _pick_last_pos = None
    _pick_need_move = True
    _pick_walk_from = None
    _pick_move_stuck = 0
    _pick_stuck_cycles = 0
    _pick_use_at = 0.0
    _pick_use_retries = 0
    _pick_missing = 0
    _pick_bag_close_at = 0.0
    _pick_link_at = 0.0
    _pick_mining_armed_at = 0.0
    _pick_mining_last_check = 0.0


def _pick_trigger(sig):
    """追踪面板文案是否触发灵力镐流程（触发词含 OCR 形近字）。"""
    return any(kw in sig for kw in PICK_TASK_KEYWORDS)


def _pick_link_point(items, img_np):
    """定位「蕴灵石头」绿色链接，返回点击点或 None。

    实机文案见 PICK_LINK_KEYWORDS 注释：只认蕴灵石头（可导航），
    「灵力镐」是物品说明链接，**不得点击**。按 PICK_LINK_KEYWORDS
    顺序用 _seal_link_point 的比例定位 + 下划线吸附；限定追踪面板列
    （panel_row_xmax，动态内容区左缘），排除居中对话框同名文案。
    未读出返回 None，由调用方等待重试（禁止行级兜底）。
    """
    xmax = task_tracker.panel_row_xmax(img_np)
    panel = [it for it in items
             if it[2] >= 0.55 and it[1][0] < xmax]
    for kw in PICK_LINK_KEYWORDS:
        pt = _seal_link_point(panel, img_np, kw)
        if pt is not None:
            return pt
    return None


def _pick_green_picker(items, img_np):
    """track_task green_picker：灵力镐任务只点「蕴灵石头」链接。

    触发词在但链接未读出 → 返回 task_tracker.PICK_FAIL 等待重试：
    引擎行级兜底会选中首条绿字下划线（实机即「灵力镐」，点开物品
    说明——2026-11-10 用户反馈点错），必须拒绝兜底。非灵力镐任务
    返回 None，回退引擎行级选择。
    """
    if not _pick_trigger(_seal_sig(items)):
        return None
    pt = _pick_link_point(items, img_np)
    if pt is None:
        return task_tracker.PICK_FAIL
    return pt


def _click_pick_link(win, items, img_np):
    """点击「蕴灵石头」导航链接；未识别到返回 False（下轮询重试）。"""
    global _pick_link_at
    pt = _pick_link_point(items, img_np)
    if pt is None:
        return False
    human_click(win, pt[0], pt[1])
    _pick_link_at = time.time()
    log(f"[名望] 灵力镐：已点击「蕴灵石头」追踪链接 "
        f"@({pt[0]},{pt[1]})", "SYS")
    return True


def _pick_wait_arrival(win, items, img_np, now):
    """phase 0：等位移启动 → 位置稳定到达 → 任务储物格用灵力镐。

    到达判定同五庄封印/五倍显形镜（连续 PICK_ARRIVE_POLLS 次坐标差
    ≤PICK_POS_TOLERANCE 即到达），且须位于目标地图。**初始/每次点
    链接后须先见位移**（寻路已启动）才允许用镐——魔族领取点与执行
    地图同为大唐边境，站在领取点原地用镐会打空；连续
    PICK_STUCK_CYCLES_USE 个重点周期仍无位移视为已在目的地，放行。
    """
    global _pick_stable, _pick_last_pos, _pick_need_move, _pick_walk_from, \
        _pick_move_stuck, _pick_stuck_cycles, _pick_phase, _pick_use_at, \
        _pick_link_at
    pos = _seal_pos(win, items)
    if pos is None:
        return False
    if _pick_last_pos is not None \
            and abs(pos[1] - _pick_last_pos[1]) <= PICK_POS_TOLERANCE \
            and abs(pos[2] - _pick_last_pos[2]) <= PICK_POS_TOLERANCE:
        _pick_stable += 1
    else:
        _pick_stable = 1
    _pick_last_pos = pos
    if _pick_need_move:
        if _pick_walk_from is None:
            _pick_walk_from = pos
        if (abs(pos[1] - _pick_walk_from[1]) > PICK_MOVE_DELTA
                or abs(pos[2] - _pick_walk_from[2]) > PICK_MOVE_DELTA):
            _pick_need_move = False
            _pick_stable = 0
            _pick_move_stuck = 0
            _pick_stuck_cycles = 0
        else:
            _pick_move_stuck += 1
            if _pick_move_stuck >= PICK_MOVE_STUCK_MAX:
                _pick_move_stuck = 0
                _pick_stuck_cycles += 1
                if _pick_stuck_cycles >= PICK_STUCK_CYCLES_USE:
                    # 连续多次重点仍不动：已在目的地（链接点击后原地
                    # 不动），放行到达判定
                    _pick_need_move = False
                    _pick_stable = 0
                    log("[名望] 灵力镐：多次点击链接仍无位移，"
                        "视为已在目的地", "WARN")
                else:
                    if _click_pick_link(win, items, img_np):
                        log("[名望] 灵力镐：寻路未启动，已重新点击链接",
                            "WARN")
                    _pick_walk_from = pos
            return False
    if _pick_stable < PICK_ARRIVE_POLLS:
        return False
    if pos[0].strip() != PICK_MAP:
        # 寻路中/尚未到达目标地图：原地静止超时则重点链接重新寻路
        # （跨图/中途被打断时寻路已停，但链接仍在追踪面板上）
        if now - _pick_link_at >= PICK_LINK_RETRY_AFTER \
                and _click_pick_link(win, items, img_np):
            _pick_walk_from = pos
            _pick_stable = 0
            log(f"[名望] 灵力镐：当前在{pos[0]}（非{PICK_MAP}），"
                f"已重新点击链接寻路", "WARN")
        return False
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option  # 对话框在场时不操作背包
    ok, info = _use_task_item(win, PICK_ITEM_ICON, PICK_ITEM_LABEL,
                              PICK_ITEM_THRESHOLD, PICK_ITEM_FIND_TIMEOUT)
    if not ok:
        _pick_stable = 0
        log(f"[名望] 灵力镐：{info}，稍后重试", "WARN")
        return False
    _pick_phase = 1
    _pick_use_at = time.time()
    _arm_pick_mining_check()
    log(f"[名望] 灵力镐：已在{PICK_MAP}使用灵力镐，等待任务推进", "SYS")
    return True


def _arm_pick_mining_check():
    """用镐成功 → 开启「开采石头」小游戏窗口检测（armed 门控）。"""
    global _pick_mining_armed_at
    _pick_mining_armed_at = time.time()
    log(f"[名望] 已使用灵力镐，开启开采石头窗口检测"
        f"（{PICK_MINING_ARM_TIMEOUT}s 内有效）", "SYS")


def _pick_mining_window_check(win):
    """检测并执行「开采石头」小游戏（armed 门控 + 限频），返回是否已处理。

    用户 2026-11-10 规则：使用灵力镐后检查 kaicaishitou 模板出现，
    操作与破除封印/钓鱼共用闭环（**长按运输 + 点按维持**——长按把
    填充推过目标带上缘，松手回落至带中心 C 后点按保持在 [L,R] 内，
    见 pochufengyin.hold_catch）——窗口出现即阻塞执行
    pochufengyin.play_pochufengyin（hold=True + hold_catch=True +
    「长按」按钮模板），标题消失即结束。检测限频
    PICK_MINING_CHECK_INTERVAL；未 armed/限频未到/未命中返回 False
    （热路径零成本）。**须排在灵力镐状态机之前调用**：窗口在场时
    相位机不得重试用镐（打开背包干扰小游戏）；armed 窗口外的调用零成本。
    """
    global _pick_mining_armed_at, _pick_mining_last_check
    if _pick_mining_armed_at <= 0 \
            or time.time() - _pick_mining_armed_at > PICK_MINING_ARM_TIMEOUT:
        return False
    if is_in_battle(win):
        return False
    now = time.time()
    if now - _pick_mining_last_check < PICK_MINING_CHECK_INTERVAL:
        return False
    _pick_mining_last_check = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    score, wpt = game_map.best_match_np(
        _bgr_frame(img), PICK_MINING_TITLE_ICON,
        region=_pochu_minigame.POCHU_REGION)
    if wpt is None or score < _pochu_minigame.POCHU_THRESHOLD:
        return False
    log(f"[名望] 检测到开采石头窗口 @({wpt[0]},{wpt[1]})"
        f"（匹配度 {score:.2f}）", "SYS")
    ok, info = _pochu_minigame.play_pochufengyin(
        win, PICK_MINING_TITLE_ICON, prefix="名望", label="开采石头",
        hold=True, action_icon=PICK_MINING_HOLD_ICON, hold_catch=True)
    if ok:
        _pick_mining_armed_at = 0.0
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    return True


def _pick_check_outcome(win, items, img_np, now):
    """phase 1：用镐后等任务推进（触发词变化/任务消失/进入战斗）。

    触发词仍在时按 PICK_USE_RETRY_AFTER 间隔限次重试用镐（任务推进可能
    需多次使用）；触发词消失由 _handle_lingligao 连续缺失复位。不做
    完成判定：任务整体消失由 follow 引擎判定，战斗由 battle 线程托管。
    """
    global _pick_use_at, _pick_use_retries
    if now - _pick_use_at < PICK_USE_GRACE:
        return False
    if now - _pick_use_at >= PICK_USE_RETRY_AFTER \
            and _pick_use_retries < PICK_USE_RETRY_MAX:
        _pick_use_retries += 1
        ok, info = _use_task_item(win, PICK_ITEM_ICON, PICK_ITEM_LABEL,
                                  PICK_ITEM_THRESHOLD,
                                  PICK_ITEM_FIND_TIMEOUT)
        log(f"[名望] 灵力镐：任务未推进，重试用镐"
            f"（{info}，{_pick_use_retries}/{PICK_USE_RETRY_MAX}）", "WARN")
        if ok:
            _pick_use_at = now
            _arm_pick_mining_check()
        return ok
    return False


def _handle_lingligao(win, items, img_np):
    """灵力镐执行状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「灵力镐」（前往大唐边境，使用灵力镐）。
    返回是否已处理（点击链接/使用灵力镐）。非本任务/等待阶段返回
    False，不影响既有对话处理。不做战斗判定：战斗由 follow_task
    跳过、battle 线程托管。
    """
    global _pick_missing, _pick_phase, _pick_bag_close_at
    if _pick_phase == 1:
        # 用镐后残留背包限频补关（对话框可能遮挡 bag_box 导致关闭失败）
        now = time.time()
        if now - _pick_bag_close_at >= PICK_BAG_CLOSE_INTERVAL \
                and _bag_box_on_frame(win, items):
            _pick_bag_close_at = now
            log("[名望] 灵力镐：检测到残留背包，尝试关闭", "INFO")
            _close_bag_quiet(win)
    if not _pick_trigger(_seal_sig(items)):
        _pick_missing += 1
        if _pick_missing >= PICK_ABSENT_RESET:
            _reset_pick_state()
        return False
    _pick_missing = 0
    now = time.time()
    if _pick_phase == 1:
        return _pick_check_outcome(win, items, img_np, now)
    return _pick_wait_arrival(win, items, img_np, now)
