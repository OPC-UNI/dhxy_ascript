"""巫医自动医治（跨任务共享流程：五环连续战败 / 种族比武 / 鬼王 / 阿三历练）。

默认目标为洛阳城 (325,104)（2026-12-15 五环实机标定；2026-12-17 从五环
抽取共享，原样保留时序/阈值）；heal/wait_arrive 支持传入 map_name/spot/
tolerance 复用到其他地图（如阿三历练东海渔村 (150,9)，2026-12-22）。
1. 位置检查：是否在洛阳城 (325,104) 巫医坐标附近（±WUYI_NEAR_TOLERANCE）；
   读不到按不在处理——走去巫医无害。
2. 不在 → 坐标寻路 `map_nav.start_navigation(洛阳城, 325, 104, trusted=True)`
   → 关地图 → 等待到达（位置 ±容差 / 已见洛阳城且位置连续 2 轮缺失算
   到达——走到 NPC 旁位置显示会消失；途中战斗等待并顺延截止，超时 90s）。
3. 到达后 3s 窗口识别巫医 NPC：先试既有巫医名牌模板
   （xiuluo_lingshoucunwuyi.png / wubei_baoxiangguowuyi.png，阈值 0.8），
   未命中再世界区 2x OCR 找「巫医」名牌（洛阳城无专属模板）。
4. 点击 NPC 打开医治对话框，设置 battle.wuyi_expected_at 通知战斗线程
   切入 2s 高频检查；轮询 battle.last_wuyi_option_at 等战斗线程点
   「全部医治和修复」（12s 超时）。
5. 超时兜底：自行 OCR 对话框点选项（优先分键缓存直点）；对话框已出现
   但点不到选项按「战斗线程将继续处理」返回。

调用方传入 prefix（如 "[五环]" / "[种族比武]"），日志统一
`{prefix}[巫医] ...`；失败仅返回 (False, 描述)，不抛异常、不阻塞任务。
"""
import time

import cv2
import numpy as np

from ..core.app_utils import human_click, log, move_away, norm_text
from ..device import battle
from ..device import map as game_map
from ..device import map_nav  # 坐标化寻路（唯一路径）
from ..device import task_tracker
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device.dialog_common import _dialog_text_present

WUYI_MAP = "洛阳城"
WUYI_SPOT = (325, 104)               # 洛阳城巫医坐标（用户 2026-12-15 实测）
WUYI_NEAR_TOLERANCE = 5              # 到达判定容差（对齐修理 ±5）
WUYI_ARRIVE_TIMEOUT = 90             # 跨图寻路到达超时（秒，途中战斗顺延）
WUYI_NPC_TIMEOUT = 3                 # 到达后识别巫医 NPC 的窗口（秒）
WUYI_HANDLE_TIMEOUT = 12             # 点击 NPC 后等待医治对话框超时（秒）
WUYI_NPC_ICONS = ("xiuluo_lingshoucunwuyi.png",
                  "wubei_baoxiangguowuyi.png")  # 既有巫医名牌模板（名牌图样各图相近）
WUYI_NPC_THRESHOLD = 0.8
WUYI_NAME_TEXT = "巫医"              # OCR 名牌兜底文案（洛阳城无专属模板）


def _near(pos, map_name=WUYI_MAP, spot=WUYI_SPOT,
          tolerance=WUYI_NEAR_TOLERANCE):
    return game_map.is_at_position(pos, map_name, spot[0], spot[1],
                                   tolerance)


def _find_nameplate(img):
    """世界区 OCR 找「巫医」名牌（2x 放大快引擎），返回中心坐标或 None。"""
    w, h = img.size
    top, bottom = 120, min(h, 780)
    arr = np.asarray(img.crop((0, top, w, bottom)))
    big = cv2.resize(arr, (arr.shape[1] * 2, arr.shape[0] * 2),
                     interpolation=cv2.INTER_LANCZOS4)
    try:
        items, _ = game_map.ocr_zoom(big)
    except Exception:
        return None
    for txt, rect, score in items:
        if score < 0.55:
            continue
        if WUYI_NAME_TEXT not in norm_text(txt or ""):
            continue
        cx = (rect[0] + rect[2]) // 4
        cy = top + (rect[1] + rect[3]) // 4
        # 追踪面板区域（面板在左上）的同词文案不算；其余一律是名牌
        if cx < task_tracker.PANEL_MAX_X and cy < 520:
            continue
        return cx, cy
    return None


def find_npc(win):
    """到达后识别洛阳城巫医 NPC：先试既有巫医名牌模板，未命中走 OCR 名牌。"""
    deadline = time.time() + WUYI_NPC_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if is_in_battle_frame(img):
            t0 = time.time()
            time.sleep(2.0)
            deadline += time.time() - t0
            continue
        for icon in WUYI_NPC_ICONS:
            pt = game_map.find_template_in(img, icon,
                                           threshold=WUYI_NPC_THRESHOLD)
            if pt is not None:
                return pt, f"名牌模板 {icon}"
        pt = _find_nameplate(img)
        if pt is not None:
            return pt, "OCR 名牌「巫医」"
        time.sleep(0.5)
    return None, ""


def wait_arrive(win, prefix="[巫医]", map_name=WUYI_MAP, spot=WUYI_SPOT,
                tolerance=WUYI_NEAR_TOLERANCE):
    """等走到目标地图巫医坐标附近（位置 ±容差 / 已见该图且位置连续缺失）。"""
    deadline = time.time() + WUYI_ARRIVE_TIMEOUT
    seen_map = False
    unread = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if is_in_battle_frame(img):
            t0 = time.time()
            time.sleep(2.0)
            deadline += time.time() - t0
            continue
        pos = game_map.read_map_position(win, img=img)
        if _near(pos, map_name, spot, tolerance):
            log(f"{prefix}[巫医] 已到达{map_name}巫医附近"
                f"（{pos[0]} {pos[1]},{pos[2]}）", "SYS")
            return True
        if pos is not None:
            unread = 0
            if pos[0].strip() == map_name:
                seen_map = True
            time.sleep(1.5)
            continue
        # 位置显示缺失：已见目标地图且连续 2 轮（走到 NPC 旁位置显示会消失）
        if seen_map:
            unread += 1
            if unread >= 2:
                log(f"{prefix}[巫医] 已到达{map_name}巫医附近（位置显示消失）",
                    "SYS")
                return True
        time.sleep(1.5)
    return False


def heal(win, prefix="[巫医]", map_name=WUYI_MAP, spot=WUYI_SPOT,
         tolerance=WUYI_NEAR_TOLERANCE):
    """前往 map_name (spot) 巫医处医治召唤兽。返回 (是否成功, 描述)。

    map_name/spot/tolerance 缺省为洛阳城 (325,104)（五环/种族比武）；
    其他任务可在自己的领取地图复用同一流程（如阿三历练东海渔村 (150,9)）。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过巫医"
    pos = game_map.read_map_position(win)
    if not _near(pos, map_name, spot, tolerance):
        ok, info, _pt = map_nav.start_navigation(
            win, map_name, spot[0], spot[1],
            log_fn=lambda m: log(f"{prefix}[巫医][坐标] {m}", "INFO"),
            trusted=True)
        if not ok:
            return False, f"坐标寻路失败: {info}"
        log(f"{prefix}[巫医] 已按坐标 {spot} 点击{map_name}地图点，"
            f"自动寻路中", "SYS")
        time.sleep(1.0)
        game_map.close_maps(win)
        if not wait_arrive(win, prefix=prefix, map_name=map_name, spot=spot,
                           tolerance=tolerance):
            return False, (f"走到{map_name}巫医附近超时"
                           f"（{WUYI_ARRIVE_TIMEOUT}s）")
    pt, how = find_npc(win)
    if pt is None:
        return False, f"到达后 {WUYI_NPC_TIMEOUT}s 内未识别到巫医 NPC"
    human_click(win, pt[0], pt[1])
    click_ts = time.time()
    # 通知战斗线程：医治对话框即将出现，切入 2s 高频检查
    battle.wuyi_expected_at = click_ts
    log(f"{prefix}[巫医] 已点击巫医 NPC ({pt[0]},{pt[1]})（{how}），"
        f"等待医治对话框处理", "SYS")
    deadline = click_ts + WUYI_HANDLE_TIMEOUT
    while time.time() < deadline:
        if battle.last_wuyi_option_at >= click_ts:
            time.sleep(1.0)
            return True, f"巫医医治完成（{how}）"
        time.sleep(0.5)
    # 超时兜底：战斗线程未点上——自行 OCR 对话框点「全部医治和修复」
    matched = None
    items = img_np = None
    for _ in range(2):
        img = win.capture(force_activate=False)
        if img is not None:
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            matched = next((t for t in battle.WUYI_DIALOG_TEXTS
                            if _dialog_text_present(items, t)), None)
            if matched is not None:
                break
        time.sleep(1.0)
    if matched is None:
        return False, "点击巫医后未出现医治对话框"
    pt_opt = battle._wuyi_cached_pt(img_np, matched)
    if pt_opt is None and items:
        pt_opt = battle.find_wuyi_option(items, img_np)
    if pt_opt is None:
        return True, "医治对话框已出现（战斗线程将继续处理）"
    human_click(win, pt_opt[0], pt_opt[1])
    battle.record_wuyi_option_pos(pt_opt, matched)
    move_away(win)
    log(f"{prefix}[巫医] 等待超时，自行点击「全部医治和修复」"
        f"@ ({pt_opt[0]},{pt_opt[1]})", "WARN")
    time.sleep(1.0)
    return True, "医治对话框超时未关闭，已自行点击选项"
