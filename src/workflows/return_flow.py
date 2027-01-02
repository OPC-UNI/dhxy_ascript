"""返程流程编排（五倍 / 修罗 / 种族比武共用）。

任务差异全部由构造参数注入：回程道具模板/名称、目标地图名、开箱重试
次数、传送后位置识别策略，以及任务侧已有的开箱/模板检查函数。返程
机制（背包/地图/点击）仍在 device 层；本模块只负责流程顺序与日志。
"""
import time
from pathlib import Path

import cv2
import numpy as np
from ascript.windows.system import R

from ..core import app_utils
from ..core.app_utils import human_click, log
from ..device import bag
from ..device import map as game_map
from ..device import tab_group
from ..device.battle import (BATTLE_END_POS_AFTER, _end_poll_advance,
                             is_in_battle, is_in_battle_frame, watch_in_battle)
from . import give_flow  # 悬停读提示框名称（无模板返程道具名称查找）

# 任务储物格按钮双模板（选中/未选中态）与搜索参数
BOX_TASK_ICON = "box_task.png"
BOX_TASK_SELECTED_ICON = "box_task_selected.png"
TASK_BOX_THRESHOLD = 0.8
TASK_BOX_TIMEOUT = 10
TASK_BOX_OFFSET = (351, 305)
TASK_BOX_BAND_MARGIN = 55
# 返程道具等待与轮询
RETURN_ITEM_TIMEOUT = 15
RETURN_POLL_INTERVAL = 0.5
# 等待战斗结束：与战斗线程 watch_loop 同一套结束证据（battle.
# _end_poll_advance，CLAUDE.md 性能规则 6 的校准资产）：
#   - 坐标快速信号（主）：进战斗满 BATTLE_END_POS_AFTER 后地图坐标
#     可读（场景已恢复 = 战斗实质结束）连续 BATTLE_END_POS_POLLS 轮询
#     确认（0.5s×2 ≈1s）；回合演出的操作条/回合横幅隐藏间隙坐标仍
#     不可读，天然免疫误判（用户 2026-11-22 确认：坐标信号实机从未
#     误判，如 12:05:03「第 1 场战斗结束（坐标信号）」）；
#   - 模板路径（兜底）：非战斗帧连续 4 轮询（2s 窗口）确认，任一战斗
#     帧清零（防回合间隙误判）。
# 原实现 2s 单帧判非战斗，被 2026-11-22 12:28 修罗手动寻路回合的
# 演出间隙骗过：开打 10s 后误判结束、返程在战斗中开背包连续失败。
BATTLE_END_POLL = 0.5
# 传送后位置识别窗口（实测加载超 3s 时 3s 时限会失败）
POSITION_WAIT = 5


def wait_battle_end(win, timeout=60):
    """等待当前战斗结束（战斗操作由 battle.watch_loop 线程完成）。

    结束证据与战斗线程同一套：坐标快速信号（2 轮询）+ 模板 2s 窗口
    兜底，共享同一证据计数（battle._end_poll_advance）。本函数可能在
    战斗中段才被调用（观测不到进场时刻），以本次等待中首次观测到
    战斗帧作为 BATTLE_END_POS_AFTER 坐标启用门起点——门未开只走
    模板路径（保守，不影响正确性）。

    战斗线程已确认战斗中（battle.watch_in_battle）时不再重复截图/
    模板判定/坐标 OCR，只等线程确认结束（2026-11-25 py-spy 实测：
    原实现与 watch_loop 完全并发重复，修罗手动寻路回合双路坐标 OCR
    各占任务进程 ~17% 采样）。线程确认结束后仍走本函数自己的 2s
    模板窗口复核（结束时序与原先一致，也给战斗线程留出战后补血蓝/
    巫医点击的收尾时间）。线程未确认战斗（等待前已结束/尚未确认
    进场）时保持原逻辑不变；会话中止时线程可能已退出、状态会残留，
    此时不采信共享状态、回退帧级判定（防死等）。
    """
    deadline = time.time() + timeout
    out_polls = 0
    first_battle_at = None
    while True:
        if tab_group.pass_active:
            time.sleep(0.3)
            continue
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            # 组号：画面在队员 Tab（pass 切回失败残留会先自愈切回；用户
            # 手动切走只等待不抢切回）——不得在队员屏上判战斗结束继续
            # 流程（2026-12-31）；等待时长不计入战斗结束超时（2027-01-02）
            deadline += BATTLE_END_POLL
            time.sleep(BATTLE_END_POLL)
            continue
        now = time.time()
        if watch_in_battle() and not app_utils.session_abort_reason():
            # 战斗线程已确认战斗中：本函数不再重复截图/判定/OCR，只保留
            # 超时计时（战斗时间仍计入本函数超时，与原语义一致）
            if first_battle_at is None:
                first_battle_at = now
            if now > deadline:
                return False, f"等待战斗结束超时（{timeout}s）"
            time.sleep(BATTLE_END_POLL)
            continue
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(BATTLE_END_POLL)
            continue
        # 单帧复用：战斗判定用 BGR，地图位置 OCR 用原 PIL 帧（RGB）
        battle_frame = is_in_battle_frame(
            cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR))
        now = time.time()
        if battle_frame and first_battle_at is None:
            first_battle_at = now
        elapsed = now - first_battle_at if first_battle_at is not None else 0.0
        pos_readable = False
        if elapsed >= BATTLE_END_POS_AFTER:
            # 进场满 10s 才启用坐标信号：防开场过渡帧坐标短暂可读误判
            pos_readable = game_map.read_map_position(win, img=img) is not None
        out_polls, ended = _end_poll_advance(
            True, battle_frame, pos_readable, elapsed, out_polls)
        if ended:
            return True, "战斗已结束"
        if now > deadline:
            return False, f"等待战斗结束超时（{timeout}s）"
        time.sleep(BATTLE_END_POLL)


def open_task_box(win, prefix):
    """打开背包并确保任务储物格已打开。返回 (是否成功, 描述)。

    双模板比分数判定（选中态/未选中态互相弱匹配）；以 bag_box 为锚点
    限定搜索条带，带区全未命中才全帧兜底。每轮询只截一帧。
    """
    if not bag.is_bag_open(win):
        ok, info = bag.open_bag(win)
        if not ok:
            return False, f"打开背包失败: {info}"
    else:
        log(f"{prefix} 背包已打开，跳过开包", "INFO")
    region = None
    anchor = bag.find_bag_box(win)
    if anchor is not None:
        bx, by = anchor
        region = (bx + TASK_BOX_OFFSET[0] - TASK_BOX_BAND_MARGIN,
                  by + TASK_BOX_OFFSET[1] - TASK_BOX_BAND_MARGIN,
                  bx + TASK_BOX_OFFSET[0] + TASK_BOX_BAND_MARGIN,
                  by + TASK_BOX_OFFSET[1] + TASK_BOX_BAND_MARGIN)
    deadline = time.time() + TASK_BOX_TIMEOUT
    clicked = False
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(RETURN_POLL_INTERVAL)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        sel_score, _ = game_map.best_match_np(
            frame, BOX_TASK_SELECTED_ICON, region=region)
        task_score, task_pt = game_map.best_match_np(
            frame, BOX_TASK_ICON, region=region)
        if sel_score < TASK_BOX_THRESHOLD and task_score < TASK_BOX_THRESHOLD \
                and region is not None:
            # 带区全未命中：全帧兜底（仅此分支触发）
            sel_score, _ = game_map.best_match_np(
                frame, BOX_TASK_SELECTED_ICON)
            task_score, task_pt = game_map.best_match_np(
                frame, BOX_TASK_ICON)
        if sel_score >= TASK_BOX_THRESHOLD and sel_score > task_score:
            return True, "任务储物格已在背包中打开"
        if task_score >= TASK_BOX_THRESHOLD:
            if not clicked:
                human_click(win, task_pt[0], task_pt[1])
                log(f"{prefix} 已点击任务储物格按钮，等待打开...", "SYS")
                clicked = True
            time.sleep(RETURN_POLL_INTERVAL)
            continue
        time.sleep(RETURN_POLL_INTERVAL)
    if clicked:
        return False, "已点击任务储物格按钮，但未检测到选中态（打开失败）"
    return False, "背包中未找到任务储物格按钮"


def _template_present(icon, template_exists=None):
    if template_exists is not None:
        return template_exists(icon)
    try:
        return Path(R.img(icon)).exists()
    except Exception:
        # R.img 对不存在的模板会打印警告，GBK 控制台下可能抛异常
        return False


def find_return_item(win, icon, label, template_exists=None):
    """在已打开的任务储物格中查找返程道具，返回 (pt 或 None, 描述)。"""
    if not _template_present(icon, template_exists):
        return None, f"{label}模板未提供（待补充 {icon}）"
    deadline = time.time() + RETURN_ITEM_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(RETURN_POLL_INTERVAL)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        pt = game_map.match_frame_np(frame, icon)
        if pt is not None:
            return pt, f"已在任务储物格中找到{label}"
        time.sleep(RETURN_POLL_INTERVAL)
    return None, f"任务储物格中未找到{label}"


# ---- 无图标模板返程道具：任务储物格从下往上悬停读名（2026-12-25）----
# 天庭降妖「天庭焰光旗」暂无图标模板：打开背包任务储物格后按 6x4 物品格
# 从下往上、同行从右往左悬停读提示框名称（最后一行/最后一格最快命中；
# 用户 2026-12-25：一般在储物格最后一个）。读名口径同背包预检
# courtyard_craft.BAG_TOOLTIP_MAX_DY=260：背包在屏幕左侧，提示框标题右缘
# 可低至 ~300，不能按给与面板右缘过滤（min_right=400）；提示框在悬停点
# 上方 ~140px，纵向 ±260px 过滤掉左侧任务追踪文字。
RETURN_TOOLTIP_MAX_DY = 260


def _grid_points_bottom_up(anchor):
    """背包 6x4 物品格从下往上、同行从右往左枚举 [(行号, 列号, 点), ...]。"""
    cols = len(bag.BAG_GRID_DX)
    rows = len(bag.BAG_GRID_DY)
    pts = bag.bag_grid_points(anchor)
    out = []
    for r in range(rows - 1, -1, -1):
        for c in range(cols - 1, -1, -1):
            out.append((r + 1, c + 1, pts[r * cols + c]))
    return out


def find_return_item_by_name(win, keywords, label, prefix=""):
    """已打开的任务储物格中按名称悬停查找返程道具（无图标模板时用）。

    keywords 为可接受名称/关键词（str 或 tuple，如「天庭焰光旗」及 OCR
    易混写法），匹配提示框任意文字行。扫描顺序从下往上、同行从右往左，
    空格按底色跳过（bag_empty_cells），占用格悬停读提示框全部行。
    返回 (点击点 或 None, 描述)。
    """
    if isinstance(keywords, str):
        keywords = (keywords,)
    kws = [k for k in keywords if k]
    if not kws:
        return None, f"{label}缺少查找关键词"
    tag = f"{prefix} " if prefix else "[返程] "
    give_flow.park_cursor(win)
    anchor = bag.find_bag_box(win)
    if anchor is None:
        return None, "未找到背包面板锚点 bag_box，无法定位物品格"
    img = win.capture(force_activate=False)
    if img is None:
        return None, "截图失败"
    empty = set(bag.bag_empty_cells(img, anchor))
    tried = 0
    for row, col, pt in _grid_points_bottom_up(anchor):
        if pt in empty:
            continue
        tried += 1
        lines = give_flow.read_tooltip_lines(
            win, pt, min_right=0, max_dy=RETURN_TOOLTIP_MAX_DY)
        hit = next((line for line in lines
                    if any(k in (line or "") for k in kws)), None)
        if hit is not None:
            give_flow.park_cursor(win)  # 清提示框防遮挡后续关包/面板
            log(f"{tag}任务储物格从下往上扫描第 {tried} 个占用格"
                f"（第 {row} 行第 {col} 列）读到「{hit}」，命中{label}",
                "SYS")
            return pt, f"任务储物格第 {row} 行第 {col} 列读到「{hit}」"
    return None, (f"任务储物格从下往上扫描 {tried} 个占用格未找到{label}"
                  f"（名称关键词 {'/'.join(kws)}）")


def use_return_item_by_name(win, keywords, label, target, prefix,
                            bag_closed_label=None):
    """按名称找到返程道具并右键使用，返回 (是否成功, 描述)。"""
    pt, info = find_return_item_by_name(win, keywords, label, prefix=prefix)
    if pt is None:
        return False, info
    if not bag.is_bag_open(win):
        return False, (f"右键{bag_closed_label or label}前背包已被关闭，"
                       f"未使用（下轮重试）")
    human_click(win, pt[0], pt[1], button="secondary")
    log(f"{prefix} 已右键使用{label} ({pt[0]}, {pt[1]})，返回{target}"
        f"（{info}）", "SYS")
    time.sleep(1.0)  # 等待传送生效
    return True, f"已右键使用{label}"


def use_return_item(win, icon, label, target, prefix,
                    bag_closed_label=None, template_exists=None):
    """识别返程道具并右键使用，返回 (是否成功, 描述)。"""
    pt, info = find_return_item(
        win, icon, label, template_exists=template_exists)
    if pt is None:
        return False, info
    # 保险：右键前确认背包仍打开（持背包锁下不可达，防未来遗漏锁）
    if not bag.is_bag_open(win):
        return False, (f"右键{bag_closed_label or label}前背包已被关闭，"
                       f"未使用（下轮重试）")
    human_click(win, pt[0], pt[1], button="secondary")
    log(f"{prefix} 已右键使用{label} ({pt[0]}, {pt[1]})，返回{target}", "SYS")
    time.sleep(1.0)  # 等待传送生效
    return True, f"已右键使用{label}"


def close_return_panels(win, prefix, optimized=False, failure_detail=True):
    """返程收尾：关闭世界地图、小地图、背包（尽力而为，失败仅记日志）。

    optimized=False：任一打开才走完整关闭流程（五倍旧行为）。
    optimized=True：地图未打开时跳过 close_maps 的双帧确认（修罗/种族比武）。
    """
    img = win.capture(force_activate=False)
    if optimized:
        if img is None:
            game_map.close_maps(win)
            ok, info = bag.close_bag(win)
            _log_close(ok, info, prefix, failure_detail)
            return
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        found = game_map.match_frame_multi(
            frame, (game_map.WORLD_MAP_OPEN_ICON,
                    game_map.MINI_MAP_OPEN_ICON,
                    bag.BAG_BOX_ICON))
        maps_open = found[game_map.WORLD_MAP_OPEN_ICON] is not None \
            or found[game_map.MINI_MAP_OPEN_ICON] is not None
        bag_open = found[bag.BAG_BOX_ICON] is not None
        if not maps_open and not bag_open:
            log(f"{prefix} 世界地图/小地图/背包均未打开，无需关闭", "INFO")
            return
        if maps_open:
            game_map.close_maps(win)
        if bag_open:
            ok, info = bag.close_bag(win)
            _log_close(ok, info, prefix, failure_detail)
        return
    if img is not None:
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        found = game_map.match_frame_multi(
            frame, (game_map.WORLD_MAP_OPEN_ICON,
                    game_map.MINI_MAP_OPEN_ICON,
                    bag.BAG_BOX_ICON))
        if not any(found.values()):
            log(f"{prefix} 世界地图/小地图/背包均未打开，无需关闭", "INFO")
            return
    game_map.close_maps(win)
    ok, info = bag.close_bag(win)
    _log_close(ok, info, prefix, failure_detail)


def _log_close(ok, info, prefix, failure_detail):
    if ok:
        log(f"{prefix} {info}", "SYS")
    elif failure_detail:
        log(f"{prefix} 背包关闭失败: {info}", "WARN")
    else:
        log(f"{prefix} {info}", "WARN")


class ReturnFlow:
    """一个任务模式的返程流程实例。"""

    def __init__(self, *, prefix, item_icon, item_label, target_label,
                 success_info, open_box, open_box_retries=1,
                 open_box_retry_delay=2.0, read_position=True,
                 pos_poll_interval=RETURN_POLL_INTERVAL, post_sleep=0.0,
                 preflight=None, template_exists=None,
                 close_optimized=True, close_failure_detail=True,
                 bag_closed_label=None, item_keywords=None):
        self.prefix = prefix
        self.item_icon = item_icon
        self.item_label = item_label
        self.target_label = target_label
        self.success_info = success_info
        self.open_box = open_box
        self.open_box_retries = open_box_retries
        self.open_box_retry_delay = open_box_retry_delay
        self.read_position = read_position
        self.pos_poll_interval = pos_poll_interval
        self.post_sleep = post_sleep
        self.preflight = preflight
        self.template_exists = template_exists
        self.close_optimized = close_optimized
        self.close_failure_detail = close_failure_detail
        self.bag_closed_label = bag_closed_label
        # 无图标模板返程道具：给名称关键词时改走任务储物格从下往上悬停读名
        # （item_icon 不参与）；None 保持既有模板匹配路径。
        self.item_keywords = item_keywords

    def run(self, win):
        """执行返程，返回 (是否成功, 描述)。"""
        # 前置：确保战斗已结束（意外遭遇战会遮挡背包按钮）
        if is_in_battle(win):
            ok, info = wait_battle_end(win, timeout=60)
            if not ok:
                return False, info
        if self.preflight is not None:
            err = self.preflight()
            if err:
                return False, err
        with app_utils._BAG_LOCK:
            ok = False
            info = ""
            for attempt in range(self.open_box_retries):
                ok, info = self.open_box(win)
                if ok:
                    break
                if attempt < self.open_box_retries - 1:
                    log(f"{self.prefix} 背包打开失败（第 {attempt + 1} 次）："
                        f"{info}，等待结算过渡后重试", "WARN")
                    time.sleep(self.open_box_retry_delay)
            if not ok:
                return False, info
            if self.item_keywords:
                ok, info = use_return_item_by_name(
                    win, self.item_keywords, self.item_label,
                    self.target_label, self.prefix,
                    bag_closed_label=self.bag_closed_label)
            else:
                ok, info = use_return_item(
                    win, self.item_icon, self.item_label, self.target_label,
                    self.prefix, bag_closed_label=self.bag_closed_label,
                    template_exists=self.template_exists)
            if not ok:
                # 道具未使用：也关闭背包与地图保持界面干净；下一轮领取
                # 会走世界地图寻路兜底
                close_return_panels(
                    win, self.prefix, optimized=self.close_optimized,
                    failure_detail=self.close_failure_detail)
                return False, info
            close_return_panels(
                win, self.prefix, optimized=self.close_optimized,
                failure_detail=self.close_failure_detail)
        if self.read_position:
            deadline = time.time() + POSITION_WAIT
            pos = None
            while time.time() < deadline:
                pos = game_map.read_map_position(win)
                if pos is not None:
                    break
                time.sleep(self.pos_poll_interval)
            if pos is not None:
                log(f"{self.prefix} 返程后位置: "
                    f"{pos[0]} {pos[1]},{pos[2]}", "SYS")
            else:
                log(f"{self.prefix} 返程后位置识别失败（不影响本轮返程）",
                    "INFO")
        else:
            time.sleep(self.post_sleep)
        return True, self.success_info
