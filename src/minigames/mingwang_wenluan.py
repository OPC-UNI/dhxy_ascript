# -*- coding: utf-8 -*-
"""名望·紊乱兽元（魔族·中级）：盘丝娘娘 → 狮驼岭(100,38) 点紊乱兽元 → 化兽珠净化战斗。

流程（2026-12-31 / 2027-01-01 实机标定，山水云烟-飘过小虎鱼，魔族中级卡片）：
- 山河名望看板接取「紊乱兽元」（中级，魔族）→ 逆天魔台词「少侠可前往
  盘丝洞，看看盘丝娘娘有啥需要帮忙的。」（无选项，点屏关闭）→ 追踪
  「看看盘丝洞的盘丝娘娘有啥需要帮忙的。」点绿字「盘丝娘娘」自动寻路
  （长安 → 盘丝洞[25,39]）到盘丝娘娘处自动弹三选项对话「先天迷人的身段
  只是一方面，想克敌制胜主要还是要靠后天勤奋地练法。」选「<山河名望>」
  （DIALOG_OPTION_MAP）→ 三选项对话「真是气煞我也，让他们修炼兽元的
  时候收着点，又不听我的话，现在练的兽元紊乱，还得老娘动手去帮他们。」
  选「是逆天魔遣我过来帮忙的。」→ 无选项台词「少侠的本事，我自然是
  信的过的，便有劳少侠出手帮忙了」（DIALOG_SKIP_TEXTS 点屏推进）。
- 追踪变为「请少侠前往狮驼岭(100,38)处，进入战斗后使用化兽珠驱除紊乱
  兽元。」：「狮驼岭(100,38)」是亮绿下划线导航链接（实测文字行 y257-266
  / 下划线 y=270 x102..216），「化兽珠」是纯绿字物品说明链接、无下划线，
  **严禁点击**——green_picker 只点坐标链接下划线，无待办链接返回
  PICK_FAIL 拒绝行级兜底（同织云布雾/地狱永镇）。
- 点坐标链接自动寻路到 狮驼岭[100,38]（经长安境传送）。到达时「紊乱
  兽元」实体（黄字可点目标）正被人物/坐骑挡住看不到：状态机先 OCR
  世界区找黄字「紊乱兽元」标签（找到点标签上方 WL_CLICK_UP px，实测
  标签 (884,518) → 点 (880,470) 弹对话），找不到（被挡住）则右击地面
  走开一步（实测 (760,470) 从 [100,38] 走到 [86,35]，走开即露出标签）
  后再找。
- 点击紊乱兽元 → 对话「紊乱兽元：和我一起，获取无穷的力量吧」两选项
  （接受净化吧！/取消）选「接受净化吧！」（DIALOG_OPTION_MAP）→ 进入
  净化战斗（battle 线程按注入的战斗计划 run_wenluan_battle 接管）。
- 战斗（2027-01-01 实机多场标定，与 300环天下无贼战斗型同款机制）：
  开场「你获得了化兽珠。」×6（普通背包，本角色在「貳」储物格 r2c3，
  提示框「奇妙的珠子，可以化解紊乱兽元」，模板 item_huashouzhu.png）；
  敌方为 2 排 × 5 列斜向站位的一/二/三紊乱兽元（黑/蓝/橙狐，名字前缀
  一/二/三 = 需 1/2/3 次「炸」，同天下无贼一步倒/两步倒/三步倒）。每
  回合人物阶段：点「道具」开背包 → 右键「化兽珠」→ 左键点目标怪（躯干
  中心）→ 召唤兽阶段（4 按钮）点「防御」。化兽珠命中 = 十字范围：目标
  + 同排左右相邻 + 另一排同列，各 -1 HP（实机：点 L0 → L0/L1/R0 倒地；
  点 L1 → L0/L1/L2/R1 倒地；点 L2 → L2 倒地、L1/L3(二) 与 R2(三) 存活
  降 HP）。
- 倒地（HP 归零）的紊乱兽元**不会消失**、名字标签仍在（一紊乱兽元），
  不用管也不需要再对它用化兽珠（用户 2027-01-01 规则）；因此本模块不做
  标签刷新（标签分不清存活/倒地），HP 模型只在开场读一次标签（按已知
  站形补齐），之后每次出手成功按十字扣减。
- 第 10 回合必败（用户 2027-01-01：回合数到 10 回合就会失败；实机怨气
  30 → +8/回合，第 10 回合 100 判负）：按「最少回合」十字求解（复用
  天下无贼 plan_firecracker_placements）尽快清完（实机三种站形均 3 回合
  可清）。战败弹无选项台词「快滚，看老子给这具身体，带来他想都不敢想的
  力量！？」（DIALOG_SKIP_TEXTS 点屏）→ 追踪文案不变，状态机回
  「找紊乱兽元点击」再战。
- 场地/按钮（同天下无贼战斗型）：右侧竖栏 8 按钮=人物阶段、4 按钮=
  召唤兽阶段；顶部红色倒计时出现=本回合可操作窗口；进场先取消自动
  （上一场常规战斗的自动会抢提交人物行动）。

状态机（follow extras 通道）：
- phase 0：点坐标链接后等寻路启动（位移门）→ 到达 狮驼岭(100,38)
  （位置连续稳定 + 地名/坐标匹配追踪文案解析值）→ phase 1。
- phase 1：限频 OCR 世界区找黄字「紊乱兽元」标签点击；看不到（被人物
  挡住）则限频右击地面走开一步后再找。有对话框先交共享对话链处理
  （选项「接受净化吧！」由 DIALOG_OPTION_MAP 点）。
- 战斗期间追踪签名不在（空签名不计缺失）、战斗计划由 battle 线程阻塞
  执行；触发词连续 WL_ABSENT_RESET 轮缺失复位（清状态并撤掉本模块注入
  的战斗计划）。

import 期零副作用；不 import tasks/*。
"""
import re
import time

from ..core.app_utils import log, human_click, norm_text
from ..core import app_utils
from ..device import bag as bag_lib
from ..device import battle as battle_lib
from ..device import items as item_catalog
from ..device import map as game_map
from ..device import task_tracker
from . import tianxiawuzei as _txwz
from .mingwang_common import (_seal_dialog_blocking, _seal_frame, _seal_pos,
                              _seal_sig)

# ============================== 追踪阶段（盘丝娘娘 → 狮驼岭） ==============================
# 追踪触发词：第二阶段的坐标链接文案。第一阶段「看看盘丝洞的盘丝娘娘有啥
# 需要帮忙的」不含这些词——该阶段由引擎默认绿字点击「盘丝娘娘」自动寻路，
# 本状态机不介入（任务标题「紊乱兽元」两阶段都在，不能作触发词）。多短词
# OR 兜底 OCR 拆行/漏字。
WL_TASK_KEYWORDS = ("化兽珠", "驱除紊乱兽元")
WL_DEFAULT_MAP = "狮驼岭"        # 追踪文案解析失败时的兜底目标地图（实机）
WL_TARGET_RE = re.compile(         # 原文「前往狮驼岭(100,38)处」（全/半角括号与逗号）
    r"前往\s*([\u4e00-\u9fff]{2,8}?)\s*[（(]\s*(\d+)\s*[，,]\s*(\d+)\s*[)）]")
WL_ABSENT_RESET = 5               # 触发词连续缺失轮询数 → 复位（空 OCR 帧不计）
WL_POS_CHECK_INTERVAL = 1.0       # 位置地名 OCR 最小间隔（秒；轮询热路径限频）
WL_ARRIVE_POLLS = 3               # 到达判定：位置连续稳定轮询数（同五庄封印/显形镜）
WL_POS_TOLERANCE = 3              # 坐标稳定容差（像素，同显形镜）
WL_ARRIVE_TOLERANCE = 3           # 到达目标坐标容差（像素；实机到达即精确 [100,38]）
WL_MOVE_DELTA = 5                 # 判定寻路已启动的位移阈值（同显形镜）
WL_MOVE_STUCK_MAX = 4             # 点链接后位置连续不变轮询数 → 重试链接
WL_STUCK_CYCLES_ARRIVE = 3        # 已在目标地图且连续重试周期仍无位移 → 视为到达
# 坐标链接下划线：2027-01-01 实机下划线 y=270 x102..216（长 115px），文字
# 笔画连排 ≤13px → 20px 阈值可区分（同 task_tracker 统一下划线规则）；
# 「化兽珠」是纯绿字无下划线（实测 y273-284 无长绿行），不会进 runs。
WL_UNDERLINE_MIN_LEN = 20
# 点击 y = 下划线段所在行 y - 8：实测文字行 y257-266 / 下划线 y270（中心
# 262），实机按 (159,262) 点「狮驼岭(100,38)」链接触发自动寻路成功。
WL_UNDERLINE_Y_OFFSET = 8

# ---- 到达后找紊乱兽元点击（2027-01-01 实机：到达[100,38]时被人物挡住） ----
# 世界区 OCR 双图块（排除左侧追踪面板）：区域快引擎 Det.limit_side_len=736
# （max 缩放），单区域宽/高超过 736 会缩图导致 ~20px 的黄字标签漏检
# （2027-01-01 实测：1090 宽整块区域读不出「紊乱兽元」，730 宽分块
# 0.93 命中）。两块各 ≤736 且横向重叠 350px（> 标签宽 66px），跨分界
# 标签至少完整落在一块里。
WL_WORLD_REGIONS = ((250, 130, 990, 790), (640, 130, 1370, 790))
WL_LABEL_SCORE = 0.55             # 世界区 OCR 行置信度下限（同各任务模块）
WL_SEARCH_INTERVAL = 1.5          # 世界区找标签最小间隔（秒；热路径限频）
# 标签中心 → 点击点（上移像素）：实测标签「紊乱兽元」中心 (884,518)，
# 目标精灵在标签上方约 48px，按 (880,470) 点击弹「接受净化吧！」对话。
WL_CLICK_UP = 45
WL_CLICK_COOLDOWN = 2.5           # 点击目标后等待对话/战斗出现的冷却（秒）
# 走开一步右击点（窗口坐标，轮换；实机 (760,470) 从 [100,38] 走到 [86,35]
# 后目标标签「紊乱兽元」在 (884,518) 可见）。避开 NPC 孙空悟 (862,546) /
# 狮驼鼠怪 (766,689) 的点击区。
WL_STEP_POINTS = ((760, 470), (610, 520), (620, 380))
WL_STEP_ASIDE_INTERVAL = 5.0      # 两次「走开一步」最小间隔（秒）

# ============================== 战斗（净化紊乱兽元） ==============================
WL_PLAN_KIND = "mingwang_wenluan"  # battle.set_battle_plan 的 kind 标识
# 2 排 × 5 列网格：位置为怪物精灵包围盒中心（2027-01-01 实机多帧标定：
# 左排 (486,196)/(426,309)/(366,416)/(306,529)/(236,640)，右排
# (626,236)/(564,348)/(506,456)/(445,566)/(386,676)；右排 = 左排 +
# (+140,+40)）。两排自上而下为列序（同天下无贼网格约定）。
WL_GRID_ROWS = (
    ((486, 196), (426, 309), (366, 416), (306, 529), (236, 640)),
    ((626, 236), (564, 348), (506, 456), (445, 566), (386, 676)),
)
# 名字标签 OCR 区（相对精灵中心）：实测「一紊乱兽元」标签框约占
# x -35..+48、y +35..+61（如 L0 精灵 (486,196) 标签框 (451,231)-(534,257)）。
WL_LABEL_OFFSETS = (-44, 30, 56, 68)
# 站形表（行序同 WL_GRID_ROWS：左排/右排；0=该格无怪）。实机已见：
# - 10 怪全 1（2027-01-01）；
# - 左 1 2 1 2 1 / 右 1 0 1 0 1（8 怪，2026-12-31~2027-01-01 多场）；
# - 左 0 2 1 2 0 / 右 1 1 3 1 1（8 怪，含三紊乱兽元，2027-01-01）。
# 选型时尝试行交换与列翻转（同天下无贼 _snap_to_formations）。
WL_FORMATIONS = (
    ((1, 1, 1, 1, 1), (1, 1, 1, 1, 1)),
    ((1, 2, 1, 2, 1), (1, 0, 1, 0, 1)),
    ((0, 2, 1, 2, 0), (1, 1, 3, 1, 1)),
)
# 化兽珠（2027-01-01 用户提供模板 42x45，阈值 0.9；实测同格自匹配
# 0.999/0.977、异格最高 0.814）。普通背包，本角色在「貳」储物格 r2c3：
# bag_box 锚点 (29,311) → 格中心 (236,587) = 锚点 + (BAG_GRID_DX[3],
# BAG_GRID_DY[2])。
WL_PEARL_ICON = item_catalog.icon("huashouzhu")
WL_PEARL_THRESHOLD = 0.9
WL_PEARL_CELL_OFFSET = (bag_lib.BAG_GRID_DX[3], bag_lib.BAG_GRID_DY[2])
WL_PEARL_ROI = 28                  # 固定格 ROI 校验半径（模板 42x45）
WL_BAG_ANCHOR_T = 0.8
WL_BAG_OPEN_TIMEOUT = 3.0
WL_PEARL_RENDER_WAIT = 0.55        # 开包/切格后图标淡入渲染等待（同天下无贼）
WL_PEARL_CLICK_WAIT = 0.45         # 右键后等背包收起/进入选怪
# 每回合节奏（同天下无贼战斗型，按本战斗实测放宽等待）：
WL_TURN_WAIT_TIMEOUT = 90.0        # 等人物操作栏（含开场「获得化兽珠」日志）
WL_BEAST_WAIT_TIMEOUT = 10.0       # 人物出手后等召唤兽栏（实测可晚至 ~4s 才切）
WL_BEAST_CHAR_GRACE = 5.0          # 人物栏持续超过该时长 → 化兽珠未生效
WL_AUTO_CANCEL_RECHECK = 0.6       # 等人物栏期间取消自动战斗的检查节奏（秒）
WL_AUTO_CANCEL_RECHECK_AFTER_CLICK = 2.0  # 取消点击后的复查间隔（防误判连点）
WL_AUTO_CANCEL_MAX_CLICKS = 4      # 单场战斗取消点击上限（防误判持续点战场）
WL_BATTLE_TOTAL_TIMEOUT = 600.0    # 整场兜底（正常 3~5 回合）
WL_MAX_USES = 12                   # 单场化兽珠使用上限（防模型漂移空转）

# ---- 追踪阶段状态机 ----
_wl_phase = 0                 # 0=等寻路到达；1=到达后找紊乱兽元点击
_wl_map = None                # 追踪文案解析出的目标地图名
_wl_coord = None              # 解析出的目标坐标 (x, y) 或 None（仅地图兜底）
_wl_missing = 0               # 触发词连续缺失轮询数（≥WL_ABSENT_RESET 复位）
_wl_pos_at = 0.0              # 上次位置检测时间（限频）
_wl_need_move = True          # 点链接后须先见位移才允许判到达（防对话吞点击）
_wl_walk_from = None          # 位移验证起点位置
_wl_move_stuck = 0            # 点链接后位置连续不变轮询数
_wl_stuck_cycles = 0          # 已在目标地图时连续重试周期数
_wl_stable = 0                # 位置连续稳定轮询数（到达判定）
_wl_last_pos = None           # 上次位置
_wl_search_at = 0.0           # 上次世界区找「紊乱兽元」标签时间（限频）
_wl_step_at = 0.0             # 上次「走开一步」时间
_wl_step_idx = 0              # 走开一步右击点轮换下标
_wl_click_at = 0.0            # 上次点击紊乱兽元时间（冷却）


def _reset_wenluan_state():
    """紊乱兽元状态机复位（新任务领取成功/触发词连续缺失/任务结束）。"""
    global _wl_phase, _wl_map, _wl_coord, _wl_missing, _wl_pos_at, \
        _wl_need_move, _wl_walk_from, _wl_move_stuck, _wl_stuck_cycles, \
        _wl_stable, _wl_last_pos, _wl_search_at, _wl_step_at, _wl_step_idx, \
        _wl_click_at
    _wl_phase = 0
    _wl_map = None
    _wl_coord = None
    _wl_missing = 0
    _wl_pos_at = 0.0
    _wl_need_move = True
    _wl_walk_from = None
    _wl_move_stuck = 0
    _wl_stuck_cycles = 0
    _wl_stable = 0
    _wl_last_pos = None
    _wl_search_at = 0.0
    _wl_step_at = 0.0
    _wl_step_idx = 0
    _wl_click_at = 0.0
    plan = battle_lib.battle_plan()
    if plan is not None and plan.get("kind") == WL_PLAN_KIND:
        battle_lib.clear_battle_plan()


def _wl_trigger(sig):
    """追踪面板文案是否触发紊乱兽元阶段（坐标链接+化兽珠文案）。"""
    return any(kw in sig for kw in WL_TASK_KEYWORDS)


def _wl_stall_veto(sig):
    """站定看门狗豁免：紊乱兽元阶段状态机自管寻路到达与点击目标。"""
    return _wl_trigger(sig)


def _wl_ensure_plan():
    """触发器在即注入化兽珠净化战斗计划（battle 线程进场确认后接管）。"""
    plan = battle_lib.battle_plan()
    if plan is not None and plan.get("kind") == WL_PLAN_KIND:
        return
    battle_lib.set_battle_plan({"kind": WL_PLAN_KIND,
                                "handler": run_wenluan_battle})
    log("[名望] 紊乱兽元：已注入化兽珠净化战斗计划", "SYS")


# ------------------------------ 追踪链接与目标解析 ------------------------------

def _wl_pending_runs(img_np):
    """追踪面板区坐标链接的亮绿下划线段 [(row_y, x0, x1), ...]。

    「化兽珠」纯绿字无下划线不会进 runs；面板被遮挡/标题条模板未命中
    返回 []。img_np 为 RGB 整帧。
    """
    region = task_tracker.track_content_region(img_np)
    if region is None:
        return []
    l, t, r, b = region
    return task_tracker.underline_runs(img_np, l, t, r, b,
                                       min_len=WL_UNDERLINE_MIN_LEN,
                                       all_runs=True)


def _wl_run_point(run):
    """下划线段 → 可点击点：段中点 x、下划线行上方 WL_UNDERLINE_Y_OFFSET。"""
    row_y, start, end = run
    return int((start + end) // 2), int(row_y - WL_UNDERLINE_Y_OFFSET)


def _wl_link_point(img_np):
    """坐标链接点击点（最靠前的亮绿下划线段）；无则 None。"""
    runs = _wl_pending_runs(img_np)
    if not runs:
        return None
    return _wl_run_point(runs[0])


def _wl_green_picker(items, img_np):
    """track_task green_picker：紊乱兽元只点坐标链接下划线，绝不点化兽珠。

    触发词在但无亮绿下划线（过渡帧）→ PICK_FAIL 等待重试：行级兜底可能
    点到「化兽珠」物品说明绿字（点开物品说明）。非本任务阶段返回 None
    回退引擎行级选择（盘丝娘娘阶段默认点「盘丝娘娘」链接）。
    """
    if not _wl_trigger(_seal_sig(items)):
        return None
    pt = _wl_link_point(img_np)
    if pt is None:
        return task_tracker.PICK_FAIL
    return pt


def _wl_click_link(win, img_np):
    """点击坐标链接（最靠前的亮绿下划线段）；无则返回 False。"""
    pt = _wl_link_point(img_np)
    if pt is None:
        return False
    human_click(win, pt[0], pt[1])
    log(f"[名望] 紊乱兽元：已点击追踪坐标链接 @({pt[0]},{pt[1]})", "SYS")
    return True


def _wl_parse_target(items):
    """从追踪面板原文解析目标地图与坐标，返回 (地图名, (x, y) 或 None)。

    原文「请少侠前往狮驼岭(100,38)处，进入战斗后使用化兽珠驱除紊乱兽元。」
    可能被 OCR 拆成多行，按面板列原文拼接后正则；正则失败时在「前往」后
    窗口内找已知世界地图名兜底（坐标 None）。解析失败返回 None。
    """
    text = "".join(t for t, r, s in items
                   if s >= 0.55 and r[0] < task_tracker.PANEL_MAX_X)
    m = WL_TARGET_RE.search(text)
    if m is not None:
        return m.group(1), (int(m.group(2)), int(m.group(3)))
    i = text.find("前往")
    if i >= 0:
        window = text[i + 2:i + 14]
        for key in sorted(getattr(game_map, "WORLD_MAP_LABELS", {}),
                          key=len, reverse=True):
            if len(key) >= 3 and key in window:
                return key, None
    return None


def _wl_map_match(current, target):
    """当前位置地名与目标地图是否一致（等长 ≥3 字容 1 字 OCR 误读）。"""
    if not current or not target:
        return False
    current = current.strip()
    target = target.strip()
    if current == target:
        return True
    if len(current) == len(target) >= 3:
        return sum(a != b for a, b in zip(current, target)) <= 1
    return False


def _wl_same_pos(a, b):
    """位置是否视为同一（地名相同、坐标差 ≤ WL_POS_TOLERANCE）。"""
    return (a is not None and b is not None
            and a[0].strip() == b[0].strip()
            and abs(a[1] - b[1]) <= WL_POS_TOLERANCE
            and abs(a[2] - b[2]) <= WL_POS_TOLERANCE)


# ------------------------------ 世界区找紊乱兽元点击 ------------------------------

def _wl_target_label_ok(text):
    """OCR 文案是否「紊乱兽元」黄字标签（抗形近误读 素乱兽元 等）。"""
    t = norm_text(text or "")
    if not t or len(t) > 8:
        return False
    if "兽元" in t or "乱兽" in t:
        return True
    return ("紊" in t or "素" in t) and "乱" in t


def _wl_locate_target(img_np):
    """世界区 OCR 找黄字「紊乱兽元」标签，返回点击点（标签中心上移
    WL_CLICK_UP）或 None。img_np 为 RGB 整帧。"""
    items, _ = game_map.ocr_regions(img_np, WL_WORLD_REGIONS)
    for txt, rect, score in items:
        if score < WL_LABEL_SCORE or not _wl_target_label_ok(txt):
            continue
        cx = (int(rect[0]) + int(rect[2])) // 2
        cy = (int(rect[1]) + int(rect[3])) // 2 - WL_CLICK_UP
        return (cx, max(0, cy))
    return None


# ------------------------------ 追踪阶段状态机 ------------------------------

def _wl_step_arrival(win, items, img_np, now):
    """phase 0：等寻路启动 → 到达 狮驼岭(100,38) → phase 1。

    点坐标链接后须先见位移（寻路启动）才允许判到达：追踪文案在盘丝娘娘
    第三屏无选项台词期间就切换为坐标文案，follow 外层先点一次链接可能
    被对话框吞掉，原地「位置稳定」不得误判到达。无位移达
    WL_MOVE_STUCK_MAX 轮询 → 对话框在场交共享推进（点击链接会被对话框
    吞掉），无对话框则重试坐标链接；已在目标地图且连续
    WL_STUCK_CYCLES_ARRIVE 个周期仍无位移（断点续跑时已站在目的地）→
    视为已到达放行。到达判定：位置连续 WL_ARRIVE_POLLS 轮稳定 + 地名/
    坐标匹配追踪文案解析值（解析失败只按地名）。
    返回是否已处理（到达/重试链接/推进对话）。
    """
    global _wl_map, _wl_coord, _wl_stable, _wl_last_pos, _wl_need_move, \
        _wl_walk_from, _wl_move_stuck, _wl_stuck_cycles, _wl_phase, \
        _wl_search_at, _wl_step_at, _wl_step_idx
    if _wl_map is None:
        tgt = _wl_parse_target(items)
        if tgt is not None:
            _wl_map, _wl_coord = tgt[0], tgt[1]
            coord = (f"({_wl_coord[0]},{_wl_coord[1]})" if _wl_coord
                     else "(坐标未读出)")
            log(f"[名望] 紊乱兽元：目标 {_wl_map}{coord}，点击坐标链接后"
                f"前往并点击场景中的紊乱兽元", "SYS")
    pos = _seal_pos(win, items)
    if pos is None:
        return False  # 位置不可读（加载/飞行过渡帧）：下轮再查
    if _wl_same_pos(pos, _wl_last_pos):
        _wl_stable += 1
    else:
        _wl_stable = 1
    _wl_last_pos = pos
    if _wl_need_move:
        if _wl_walk_from is None:
            _wl_walk_from = pos
        if (pos[0].strip() != _wl_walk_from[0].strip()
                or abs(pos[1] - _wl_walk_from[1]) > WL_MOVE_DELTA
                or abs(pos[2] - _wl_walk_from[2]) > WL_MOVE_DELTA):
            _wl_need_move = False
            _wl_stable = 0
            _wl_move_stuck = 0
            _wl_stuck_cycles = 0
            log("[名望] 紊乱兽元：寻路已启动，前往目标地点", "INFO")
        else:
            _wl_move_stuck += 1
            if _wl_move_stuck >= WL_MOVE_STUCK_MAX:
                _wl_move_stuck = 0
                # 对话框在场先让对话处理（点击链接会被对话框吞掉）
                blocking, no_option = _seal_dialog_blocking(win, items,
                                                            img_np)
                if blocking:
                    return no_option
                target_map = _wl_map or WL_DEFAULT_MAP
                if _wl_map_match(pos[0], target_map):
                    _wl_stuck_cycles += 1
                else:
                    _wl_stuck_cycles = 0
                if _wl_stuck_cycles >= WL_STUCK_CYCLES_ARRIVE:
                    _wl_need_move = False
                    _wl_stable = 0
                    log("[名望] 紊乱兽元：多次点击链接仍无位移，"
                        "视为已到达", "WARN")
                elif _wl_click_link(win, img_np):
                    log("[名望] 紊乱兽元：寻路未启动，已重新点击追踪坐标链接",
                        "WARN")
                    _wl_walk_from = pos
            return False
    if _wl_stable < WL_ARRIVE_POLLS:
        return False
    target_map = _wl_map or WL_DEFAULT_MAP
    if not _wl_map_match(pos[0], target_map):
        return False  # 跨图寻路途中，尚未到达目标地图
    if _wl_coord is not None and (
            abs(pos[1] - _wl_coord[0]) > WL_ARRIVE_TOLERANCE
            or abs(pos[2] - _wl_coord[1]) > WL_ARRIVE_TOLERANCE):
        return False  # 已到目标地图但坐标未到（寻路终点不同/途中）
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    _wl_phase = 1
    _wl_search_at = 0.0
    _wl_step_at = now
    _wl_step_idx = 0
    log(f"[名望] 紊乱兽元：已到达{pos[0]}[{pos[1]},{pos[2]}]，"
        f"寻找并点击场景中的紊乱兽元", "SYS")
    return True


def _wl_step_find_target(win, items, img_np, now):
    """phase 1（已到达）：找场景中的「紊乱兽元」点击 / 走开一步再找。

    到达时紊乱兽元实体被人物/坐骑挡住（黄字标签不可见）：限频 OCR 世界
    区找标签（找到点标签上移 WL_CLICK_UP 处）；看不到时限频右击地面
    走开一步（轮换 WL_STEP_POINTS），走开后标签露出再点。点击后进入
    对话「和我一起，获取无穷的力量吧」→ 「接受净化吧！」（选项表）→
    战斗（battle 线程计划接管）；战败对话结束后回到本步骤再点再战。
    返回是否已处理（点击了目标/走开一步/推进了对话）。
    """
    global _wl_search_at, _wl_step_at, _wl_step_idx, _wl_click_at
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option  # 有绿字选项对话：交选项表（接受净化吧！）
    if now - _wl_click_at < WL_CLICK_COOLDOWN:
        return False
    if now - _wl_search_at < WL_SEARCH_INTERVAL:
        return False
    _wl_search_at = now
    rgb, _bgr = _seal_frame(win, items)
    if rgb is None:
        return False
    pt = _wl_locate_target(rgb)
    if pt is not None:
        human_click(win, pt[0], pt[1])
        _wl_click_at = now
        log(f"[名望] 紊乱兽元：已点击场景中的紊乱兽元 @({pt[0]},{pt[1]})，"
            f"等待净化对话/战斗", "SYS")
        return True
    if now - _wl_step_at >= WL_STEP_ASIDE_INTERVAL:
        x, y = WL_STEP_POINTS[_wl_step_idx % len(WL_STEP_POINTS)]
        _wl_step_idx += 1
        _wl_step_at = now
        human_click(win, x, y, button="secondary")
        log(f"[名望] 紊乱兽元：场景中未看到紊乱兽元（可能被人物挡住），"
            f"右击地面 @({x},{y}) 走开一步后再找", "SYS")
        return True
    return False


def _handle_wenluan(win, items, img_np):
    """紊乱兽元执行状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「化兽珠」「驱除紊乱兽元」等第二阶段的坐标
    链接文案（第一阶段「看看盘丝洞的盘丝娘娘…」由引擎默认绿字点击
    「盘丝娘娘」，本状态机不介入）。到达狮驼岭(100,38) 后找场景中的
    紊乱兽元点击（看不到则走开一步再找）→ 对话选「接受净化吧！」
    （DIALOG_OPTION_MAP）→ 净化战斗（battle 线程计划 run_wenluan_battle
    接管）。触发词连续 WL_ABSENT_RESET 轮缺失复位（空 OCR 帧为战斗
    心跳/加载过渡，不计缺失）并撤掉本模块注入的战斗计划。
    返回是否已处理。
    """
    global _wl_missing, _wl_pos_at
    sig = _seal_sig(items)
    if not _wl_trigger(sig):
        if sig and not battle_lib.watch_in_battle():
            _wl_missing += 1
            if _wl_missing >= WL_ABSENT_RESET:
                _reset_wenluan_state()
        return False
    _wl_missing = 0
    _wl_ensure_plan()
    now = time.time()
    if _wl_phase == 0:
        if now - _wl_pos_at < WL_POS_CHECK_INTERVAL:
            return False
        _wl_pos_at = now
        return _wl_step_arrival(win, items, img_np, now)
    return _wl_step_find_target(win, items, img_np, now)


# ============================== 净化战斗（battle 计划 handler） ==============================

def _wl_label_rect(center):
    """精灵中心 → 名字标签 OCR 区域（相对偏移见 WL_LABEL_OFFSETS）。"""
    x, y = center
    l, t, r, b = WL_LABEL_OFFSETS
    return (x + l, y + t, x + r, y + b)


def _wl_label_from_items(items):
    """OCR 行 → 怪物 HP 类型（一=1 / 二=2 / 三=3）；读不出返回 None。

    标签文案「一紊乱兽元」常被 OCR 读成「一素乱兽元」「一ª乱兽元」或
    丢前缀只剩「紊乱兽元」：先按「兽/乱/紊/素」确认是怪物标签行，再按
    前缀字判 1/2/3；无前缀返回 None（由站形补齐）。
    """
    for txt, _rect, score in items:
        if score < 0.5:
            continue
        t = norm_text(txt)
        if not t:
            continue
        if not any(k in t for k in ("兽", "乱", "紊", "素")):
            continue
        if "三" in t:
            return 3
        if "二" in t or "两" in t:
            return 2
        if "一" in t:
            return 1
        return None
    return None


def _wl_grid_from_ocr(img):
    """OCR 十个固定格的名字标签，返回 {(row, col): 1/2/3/None}。"""
    grid = {}
    for r, row in enumerate(WL_GRID_ROWS):
        for c, center in enumerate(row):
            items, _ = game_map.ocr_region(img, _wl_label_rect(center))
            grid[(r, c)] = _wl_label_from_items(items)
    return grid


def _wl_snap_to_formations(grid):
    """把 OCR 网格按已知站形补齐（未知格填站形值，0 = 该格没怪）。

    规则同天下无贼 _snap_to_formations：已知格必须与站形完全一致（含 0）；
    多个站形同时一致时取「未知格被断言存活」最少的解释；仍并列时取
    总怪数少、原方向、定义靠前的站形。行/列翻转都尝试。返回 (hp, 命中
    标签数)；无任何站形匹配时未知格按 1（旧行为：宁可多打几回合）。
    """
    best = None
    for pi, pat in enumerate(WL_FORMATIONS):
        for swap_rows in (False, True):
            for flip_cols in (False, True):
                values = {}
                missing = 0
                ok = True
                for r in range(2):
                    pr = 1 - r if swap_rows else r
                    for c in range(5):
                        pc = 4 - c if flip_cols else c
                        v = pat[pr][pc]
                        values[(r, c)] = v
                        known = grid.get((r, c))
                        if known is not None:
                            if known != v:
                                ok = False
                                break
                        elif v > 0:
                            missing += 1
                    if not ok:
                        break
                if not ok:
                    continue
                total = sum(1 for v in values.values() if v > 0)
                key = (missing, total, swap_rows, flip_cols, pi)
                if best is None or key < best[0]:
                    best = (key, values)
    if best is None:
        return ({k: (1 if v is None else v) for k, v in grid.items()}, 0)
    known_n = sum(1 for v in grid.values() if v is not None)
    return best[1], known_n


def _wl_grid_click_point(cell):
    """格子 → 点怪屏幕坐标（精灵包围盒中心；实机点躯干中心均生效）。"""
    x, y = WL_GRID_ROWS[cell[0]][cell[1]]
    return x, y


def _wl_read_hp(win):
    """开场首读：截帧 OCR 十格名字标签 → 站形补齐 HP 网格。

    返回 hp 字典；截帧失败返回 None。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return None
    raw = _wl_grid_from_ocr(img)
    hp, matched = _wl_snap_to_formations(raw)
    log(f"[名望] 紊乱兽元：名字标签 {raw}", "SYS")
    log(f"[名望] 紊乱兽元：HP 网格 {hp}（标签命中 {matched}）", "SYS")
    return hp


def _wl_bag_anchor(bgr):
    """背包面板标志 bag_box 的中心坐标；未打开返回 None。"""
    return game_map.match_frame_np(bgr, bag_lib.BAG_BOX_ICON,
                                   threshold=WL_BAG_ANCHOR_T,
                                   fallback=False)


def _wl_find_pearl_on_frame(bgr):
    """当前帧（当前储物格）定位化兽珠，返回图标中心或 None。

    主路径：bag_box 锚点 + 固定格偏移（面板可拖动、内部布局恒定），
    小 ROI 模板校验（阈值 0.9）；兜底全背包面板搜索（防物品排序/格位
    变化），同阈值 0.9（异格最高 0.814，余量充足）。
    """
    anchor = _wl_bag_anchor(bgr)
    if anchor is None:
        return None
    pt = (anchor[0] + WL_PEARL_CELL_OFFSET[0],
          anchor[1] + WL_PEARL_CELL_OFFSET[1])
    r = WL_PEARL_ROI
    region = (max(0, pt[0] - r), max(0, pt[1] - r), pt[0] + r, pt[1] + r)
    score, _hit = game_map.best_match_np(bgr, WL_PEARL_ICON, region=region)
    if score >= WL_PEARL_THRESHOLD:
        return pt
    region = (max(0, anchor[0] - 40), max(0, anchor[1] - 40),
              anchor[0] + 420, anchor[1] + 420)
    score, hit = game_map.best_match_np(bgr, WL_PEARL_ICON, region=region)
    if score >= WL_PEARL_THRESHOLD and hit != (0, 0):
        return hit
    return None


def _wl_slot_switch_base(bgr):
    """储物格切换基准按钮（box_one_close）中心；背包面板不在场返回 None。

    bag_box 先判面板在场（防止面板已关时对战场盲点），再在同一帧上定位
    按钮（同天下无贼 _slot_switch_base）。
    """
    if _wl_bag_anchor(bgr) is None:
        return None
    return game_map.match_frame_np(bgr, bag_lib.BOX_ONE_CLOSE_ICON,
                                   threshold=0.8, fallback=False)


def _wl_find_pearl(win):
    """在已打开的背包中定位化兽珠，返回图标中心或 None。

    背包跨场景记住上次使用的储物格（给与/任务储物格等流程会切换），
    当前格未找到时逐格切换（box_one_close + bag.SLOT_OFFSETS）重查：
    每次点击前用新帧复检背包面板仍在前台，面板已关闭立即中止，绝不向
    战场盲点（同天下无贼 _find_firecracker）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return None
    bgr = game_map.bgr_frame(img)
    pt = _wl_find_pearl_on_frame(bgr)
    if pt is not None:
        return pt
    base = _wl_slot_switch_base(bgr)
    if base is None:
        log("[名望] 紊乱兽元：未定位到储物格切换按钮（box_one_close），"
            "无法切格查找化兽珠", "INFO")
        return None
    log("[名望] 紊乱兽元：当前储物格未找到化兽珠，逐格切换查找", "INFO")
    for i, offset in enumerate(bag_lib.SLOT_OFFSETS):
        if i > 0:
            img = win.capture(force_activate=False)
            if img is None:
                return None
            bgr = game_map.bgr_frame(img)
            base = _wl_slot_switch_base(bgr)
            if base is None:
                log("[名望] 紊乱兽元：切格途中背包面板丢失，中止查找", "WARN")
                return None
        human_click(win, base[0], base[1] + offset)
        deadline = time.time() + WL_PEARL_RENDER_WAIT
        while True:
            time.sleep(0.12)  # 等待储物格界面切换（同 bag.find_item_with_slots）
            img = win.capture(force_activate=False)
            if img is None:
                return None
            pt = _wl_find_pearl_on_frame(game_map.bgr_frame(img))
            if pt is not None:
                if offset:
                    log(f"[名望] 紊乱兽元：切换储物格 {i + 1} 后找到化兽珠",
                        "SYS")
                return pt
            if time.time() >= deadline:
                break
    return None


def _wl_open_daoju_bag(win):
    """人物阶段点右侧「道具」开背包；返回 (是否成功, bag_box 锚点)。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False, None
    bgr = game_map.bgr_frame(img)
    pt = game_map.match_frame_np(bgr, _txwz.BATTLE_DAOJU_ICON, threshold=0.9,
                                 region=_txwz.BATTLE_BAR_REGION,
                                 fallback=False)
    if pt is None:
        return False, None
    human_click(win, pt[0], pt[1])
    deadline = time.time() + WL_BAG_OPEN_TIMEOUT
    while time.time() < deadline:
        time.sleep(0.25)
        img = win.capture(force_activate=False)
        if img is None:
            continue
        anchor = _wl_bag_anchor(game_map.bgr_frame(img))
        if anchor is not None:
            return True, anchor
    return False, None


def _wl_close_bag_safe(win):
    try:
        bag_lib.close_bag(win)
    except Exception as e:
        log(f"[名望] 紊乱兽元：关闭背包异常: {e}", "WARN")


def _wl_use_pearl(win, cell):
    """人物阶段：开道具栏 → 右键化兽珠 → 左键点目标怪。

    整段持背包锁（与摄妖香等其它背包流程互斥）。返回是否已出手（右键
    成功且背包已收起）；点怪是否命中由下一回合的存活情况体现。
    """
    with app_utils._BAG_LOCK:
        ok, _anchor = _wl_open_daoju_bag(win)
        if not ok:
            log("[名望] 紊乱兽元：道具栏未打开，本回合不出手", "WARN")
            return False
        time.sleep(WL_PEARL_RENDER_WAIT)  # 图标淡入渲染
        pt = _wl_find_pearl(win)
        if pt is None:
            log("[名望] 紊乱兽元：背包中未找到化兽珠", "WARN")
            _wl_close_bag_safe(win)
            return False
        human_click(win, pt[0], pt[1], button="secondary")
        time.sleep(WL_PEARL_CLICK_WAIT)
        img = win.capture(force_activate=False)
        if img is not None and _wl_bag_anchor(game_map.bgr_frame(img)) is not None:
            log("[名望] 紊乱兽元：右键后背包仍打开（可能不在操作窗口），"
                "本回合不点怪", "WARN")
            _wl_close_bag_safe(win)
            return False
        x, y = _wl_grid_click_point(cell)
        human_click(win, x, y)
        log(f"[名望] 紊乱兽元：右键化兽珠 @({pt[0]},{pt[1]}) → "
            f"点紊乱兽元 {cell} @({x},{y})", "SYS")
        return True


def _wl_defend(win):
    """召唤兽阶段点「防御」。返回是否点击。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False
    pt = game_map.match_frame_np(game_map.bgr_frame(img),
                                 _txwz.BATTLE_DEFEND_ICON,
                                 threshold=0.9,
                                 region=_txwz.BATTLE_BAR_REGION,
                                 fallback=False)
    if pt is None:
        log("[名望] 紊乱兽元：召唤兽栏未识别到「防御」", "WARN")
        return False
    human_click(win, pt[0], pt[1])
    log(f"[名望] 紊乱兽元：召唤兽防御 @({pt[0]},{pt[1]})", "SYS")
    return True


def _wl_wait_phase(win, want, timeout, allow_end=True, cancel_state=None):
    """等待右侧竖栏进入指定阶段（同天下无贼 _wait_phase 逻辑）。

    返回 want / 'ended' / 'timeout'；want='beast' 时人物栏持续
    WL_BEAST_CHAR_GRACE 秒仍在（化兽珠未生效）提前返回 'char'。
    want='char' 期间顺手取消自动战斗（上一场常规战斗挂上的自动会跨场
    持续、抢提交人物行动），cancel_state 限制复查间隔与点击上限。
    """
    deadline = time.time() + timeout
    char_since = 0.0
    char_bar_since = 0.0
    last_auto_check = 0.0
    while time.time() < deadline:
        if allow_end and battle_lib.battle_ended(win):
            return "ended"
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.12)
            continue
        bgr = game_map.bgr_frame(img)
        if want == "char":
            if cancel_state is None:
                due = time.time() - last_auto_check >= WL_AUTO_CANCEL_RECHECK
            else:
                due = (time.time() >= cancel_state["next_check"]
                       and cancel_state["clicks"] < WL_AUTO_CANCEL_MAX_CLICKS)
            if due:
                last_auto_check = time.time()
                if cancel_state is not None:
                    cancel_state["next_check"] = (
                        time.time() + WL_AUTO_CANCEL_RECHECK)
                if battle_lib.cancel_auto_frame(win, bgr):  # 自动中才点击
                    if cancel_state is not None:
                        cancel_state["clicks"] += 1
                        cancel_state["next_check"] = (
                            time.time() + WL_AUTO_CANCEL_RECHECK_AFTER_CLICK)
                        if (cancel_state["clicks"] >= WL_AUTO_CANCEL_MAX_CLICKS
                                and not cancel_state["warned"]):
                            cancel_state["warned"] = True
                            log(f"[名望] 紊乱兽元：取消自动已点击 "
                                f"{WL_AUTO_CANCEL_MAX_CLICKS} 次仍反复命中，"
                                "本场停止重试（疑似绿字误判）", "WARN")
        phase = battle_lib.bar_phase(bgr)
        if phase == want:
            if want == "char":
                # 顶部红色倒计时出现 = 本回合可操作窗口；倒计时渲染可能
                # 比按钮栏晚一拍，按钮栏稳定 1.5s 仍未出数字时按按钮栏放行
                if _txwz.turn_red_pixels(bgr) >= _txwz.TURN_RED_MIN:
                    return "char"
                now = time.time()
                if not char_bar_since:
                    char_bar_since = now
                elif now - char_bar_since >= 1.5:
                    return "char"
            else:
                return want
        else:
            char_bar_since = 0.0
        if want == "beast":
            now = time.time()
            if phase == "char":
                if not char_since:
                    char_since = now
                elif now - char_since >= WL_BEAST_CHAR_GRACE:
                    return "char"
            else:
                char_since = 0.0
        time.sleep(0.12)
    return "timeout"


def run_wenluan_battle(win):
    """紊乱兽元净化战斗主流程（战斗线程阻塞调用，由 battle 计划注入）。

    轮询人物操作栏（8 按钮 + 顶部红色倒计时）→ 按十字求解计划用化兽珠
    （道具 → 化兽珠 → 点目标怪）→ 等召唤兽栏（4 按钮）→ 防御，直到
    战斗结束/超时。返回是否正常结束流程（不代表战斗胜负）。
    倒地怪不消失、标签仍在：HP 模型只在开场读一次标签（站形补齐），
    之后每次出手成功按十字扣减，不按标签刷新（会复活倒地怪）。
    第 10 回合必败：计划由 plan_firecracker_placements 求最少回合序列
    （复用天下无贼十字求解器，实机三种站形均 3 回合可清）。
    """
    log("[名望] 紊乱兽元：战斗开始（化兽珠十字净化 → 召唤兽防御）", "SYS")
    started = time.time()
    hp = None
    uses = 0
    seen_char = False
    cancel_state = {"clicks": 0, "next_check": 0.0, "warned": False}
    if battle_lib.cancel_auto(win):  # 尽早取消（自动中才点击）
        cancel_state["clicks"] = 1
        cancel_state["next_check"] = (
            time.time() + WL_AUTO_CANCEL_RECHECK_AFTER_CLICK)
    while time.time() - started < WL_BATTLE_TOTAL_TIMEOUT:
        phase = _wl_wait_phase(win, "char", WL_TURN_WAIT_TIMEOUT,
                               allow_end=seen_char, cancel_state=cancel_state)
        if phase == "ended":
            log("[名望] 紊乱兽元：战斗已结束", "SYS")
            return True
        if phase != "char":
            log(f"[名望] 紊乱兽元：等待人物操作栏失败（{phase}）", "WARN")
            return seen_char
        seen_char = True
        if hp is None:
            hp = _wl_read_hp(win)
            if hp is None:
                time.sleep(0.5)
                continue
            seq = _txwz.plan_firecracker_placements(hp)
            log(f"[名望] 紊乱兽元：计划 {len(seq) if seq else '?'} 回合：{seq}",
                "SYS")
        seq = _txwz.plan_firecracker_placements(hp)
        center = seq[0] if seq else _txwz.greedy_center(hp)
        if center is None:
            log("[名望] 紊乱兽元：模型内已无存活紊乱兽元，等待战斗结束",
                "SYS")
            time.sleep(1.0)
            continue
        uses += 1
        if uses > WL_MAX_USES:
            log(f"[名望] 紊乱兽元：已使用 {WL_MAX_USES} 个化兽珠仍未结束，"
                "停止", "WARN")
            return False
        ok = _wl_use_pearl(win, center)
        phase = _wl_wait_phase(win, "beast", WL_BEAST_WAIT_TIMEOUT)
        if phase == "beast":
            # 进入召唤兽阶段 = 化兽珠出手已被游戏接受：此时才扣模型 HP
            # （点怪未命中/被吞时停留在人物阶段或选怪态，不扣血）
            if ok:
                for cell in _txwz.cross_cells(center):
                    if cell in hp:
                        hp[cell] -= 1
                log(f"[名望] 紊乱兽元：第 {uses} 个化兽珠目标 {center}，"
                    f"模型剩余 HP {sum(max(0, v) for v in hp.values())}", "SYS")
            _wl_defend(win)
        elif phase == "char":
            log("[名望] 紊乱兽元：人物操作栏仍在（化兽珠未生效），"
                "本回合跳过召唤兽防御", "WARN")
        elif phase == "ended":
            log("[名望] 紊乱兽元：战斗已结束", "SYS")
            break
        time.sleep(0.3)
    log("[名望] 紊乱兽元：流程结束", "SYS")
    return True
