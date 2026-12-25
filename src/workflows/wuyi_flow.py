"""巫医自动医治（跨任务共享流程：五环连续战败 / 种族比武 / 鬼王 / 阿三历练 / 天庭降妖）。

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
from PIL import Image

from ..core import app_utils
from ..core.app_utils import human_click, log, move_away, norm_text
from ..device import battle
from ..device import map as game_map
from ..device import map_nav  # 坐标化寻路（唯一路径）
from ..device import task_tracker
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device.dialog_common import (DIALOG_FRAME_THRESHOLD,
                                    _dialog_text_present,
                                    abort_if_kicked,
                                    dialog_frame_score)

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


# ---- 小地图巫医（天宫「普通」筛选 → 点「超级巫医」，2026-12-25 用户规则） ----
# 巫医也可以通过场景小地图到达：打开小地图 → 勾选底部「普通」筛选（显示
# 普通 NPC 名）→ 点击画布上「超级巫医」文字 → 游戏自动寻路，到达后自动
# 弹出巫医对话框。点击后必须取消「普通」勾选（残留勾选会吃其它点击，同
# 300环/客栈筛选规则）。注意：距离近时巫医对话框（模态）可能抢在关图前
# 弹出，模态对话框在场时鼠标点不到小地图控件，此时不做任何地图点击，
# 等对话框处理完（选项点掉、对话框消失）后再取消「普通」/关图。
MINIMAP_WUYI_CANVAS_SCALE = 2        # 画布 2x 放大 OCR：小字 NPC 名原名
                                     # 漏检（实测 洛阳城小地图 2x 可检出
                                     # 玄阴仙子/掌柜；天宫小地图重叠标签也被
                                     # 读出，1.6~2.5s/次，低频非热路径）
MINIMAP_WUYI_CLOSE_RIGHT_GAP = 45    # 小地图窗口右缘 = 关闭按钮中心 x - 45
                                     # （2026-12-25 实测：天宫 close(991,217)
                                     # 地图右缘≈950；洛阳 close(1111,227)
                                     # 地图区右缘≈1046）。map_nav 的
                                     # MINIMAP_CANVAS_DX1=+700 是宽窗标定，
                                     # 天宫窄窗（bar 499→右缘 950）按 +700
                                     # 会多出 ~190px 窗口外世界画面（世界
                                     # NPC 名可能误入 OCR），用关闭按钮
                                     # 锚点收紧右缘。
MINIMAP_WUYI_LABEL_MIN_SCORE = 0.55  # OCR 置信度门槛（同各区域 OCR 门槛）
MINIMAP_WUYI_ARRIVE_TIMEOUT = 90.0   # 点击后等巫医对话框超时（秒，同 heal）
MINIMAP_WUYI_POLL = 0.5              # 轮询间隔（秒）
MINIMAP_WUYI_EXPECT_REFRESH = 2.0    # 刷新 battle.wuyi_expected_at 的节奏
                                     # （保持战斗线程 2s 高发检查窗口）
MINIMAP_WUYI_SELF_HANDLE_GRACE = 5.0  # 对话框出现后等战斗线程点选项的宽限
                                      # （2s 检查节奏 + OCR 余量），超时自点
MINIMAP_WUYI_CLOSE_STEP_WAIT = 0.4   # 安全关图每步等待（秒）
MINIMAP_WUYI_DIALOG_GONE_TIMEOUT = 4.0  # 选项点击后等对话框消失上限（秒）


def _standard_dialog_present(img):
    """标准对话框模板门（模态对话框在场时禁止点击小地图控件）。"""
    return dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD


def _minimap_canvas_region(win, img):
    """场景小地图画布 OCR 区域：搜索条锚点换算 + 关闭按钮收紧右缘。"""
    bar = map_nav.locate_search_bar(win, img=img)
    if bar is None:
        return None
    w, h = img.size
    l = max(0, int(bar["x"] + map_nav.MINIMAP_CANVAS_DX0))
    t = max(0, int(bar["y"] + map_nav.MINIMAP_CANVAS_DY0))
    r = min(w, int(bar["x"] + map_nav.MINIMAP_CANVAS_DX1))
    # 小地图窗口宽度随场景不同（天宫窄窗/洛阳宽窗）：按关闭按钮锚点
    # 收紧右缘，避免多出窗口外世界画面里的 NPC 名被 OCR 误选
    close_pt = game_map.match_frame_np(
        game_map.bgr_frame(img), game_map.MINI_MAP_OPEN_ICON,
        region=game_map.MINI_MAP_REGION, fallback=False)
    if close_pt is not None:
        r = min(r, int(close_pt[0] - MINIMAP_WUYI_CLOSE_RIGHT_GAP))
    b = min(h, int(bar["y"] + map_nav.MINIMAP_CANVAS_DY1))
    if r - l < 50 or b - t < 50:
        return None
    return l, t, r, b


def _ocr_minimap_canvas(img, region):
    """2x 放大裁剪 OCR 小地图画布，返回全帧坐标 items。"""
    l, t, r, b = region
    sz = MINIMAP_WUYI_CANVAS_SCALE
    crop = img.crop((l, t, r, b)).resize(
        ((r - l) * sz, (b - t) * sz), Image.LANCZOS)
    items2, _ = game_map.ocr_zoom(crop)
    return [(txt, [l + rect[0] // sz, t + rect[1] // sz,
                   l + rect[2] // sz, t + rect[3] // sz], score)
            for txt, rect, score in items2]


def _label_click_center(rect, txt, needle, full_label=None):
    """NPC 名点击点：行内按 needle 实际位置取中心（合并行防点偏）。

    full_label 为完整 NPC 名（needles 首项）：
    - OCR 整行长度 ≈ 完整名长度：可能是误读（如「超红巫医」），取框中心；
    - 完整名未连续命中且行首是完整名前两字（如重叠标签被读成
      「超级平级巫医」/「超级平趣及巫医」）：目标标签左对齐在行首，
      按完整名长度取行首段中心（避免按尾词「巫医」取到右侧重叠点，
      实机点偏 ~18 格多走 60s）；
    - 其余情况按 needle 在行内的实际位置取比例中心。
    """
    cx = (rect[0] + rect[2]) // 2
    cy = (rect[1] + rect[3]) // 2
    nt = norm_text(txt or "")
    nn = norm_text(needle or "")
    nf = norm_text(full_label or "")
    w = rect[2] - rect[0]
    if nf:
        if len(nt) <= len(nf):
            return cx, cy
        if nf not in nt and nt.startswith(nf[:2]):
            ratio = (len(nf) / 2.0) / len(nt)
            return int(rect[0] + w * ratio), cy
    pos = nt.find(nn) if nn else -1
    if pos < 0 or len(nt) <= len(nn):
        return cx, cy
    ratio = (pos + len(nn) / 2.0) / len(nt)
    return int(rect[0] + w * ratio), cy


def _find_minimap_label(win, img, needles=("超级巫医", "巫医")):
    """小地图画布找 NPC 名：返回 ((cx, cy), 命中文本, 全部 OCR 文本)。

    未找到返回 (None, "", texts)；needles 按顺序优先（完整名优先于短名）。
    """
    region = _minimap_canvas_region(win, img)
    if region is None:
        return None, "", []
    try:
        items = _ocr_minimap_canvas(img, region)
    except Exception:  # noqa: BLE001 —— OCR 辅助异常按未找到处理
        return None, "", []
    texts = [t for t, _r, _s in items]
    norm_needles = [(raw, norm_text(raw)) for raw in needles
                    if norm_text(raw)]
    full_raw = norm_needles[0][0] if norm_needles else None
    for raw, needle in norm_needles:
        best = None
        for txt, rect, score in items:
            if score < MINIMAP_WUYI_LABEL_MIN_SCORE:
                continue
            if needle in norm_text(txt or ""):
                if best is None or score > best[0]:
                    best = (score, rect, txt)
        if best is not None:
            _score, rect, txt = best
            return (_label_click_center(rect, txt, raw, full_label=full_raw),
                    txt, texts)
    return None, "", texts


def _safe_close_action(win, hotkey, pt, prefix, label, button="primary"):
    """关图单步：高性能快捷键切换，发不出去/非高性能回退点击模板位置。"""
    if app_utils.high_perf_on():
        sent, _desc = app_utils.press_alt_hotkey(
            win, hotkey, f"关闭{label}", prefix=f"{prefix}[巫医][地图] ")
        if sent:
            return
    human_click(win, pt[0], pt[1], button=button)


def _safe_uncheck_putong(win, prefix):
    """对话框不在场时取消小地图「普通」筛选。返回 (已取消/未勾选, modal)。"""
    for attempt in range(2):
        img = win.capture(force_activate=False)
        if img is None:
            return False, False
        if _standard_dialog_present(img):
            return False, True
        boxes = game_map.minimap_filter_boxes(img)
        if boxes is None \
                or len(boxes) <= game_map.MINI_MAP_FILTER_PUTONG_INDEX:
            if attempt == 0:
                time.sleep(0.3)  # 刚开图筛选行渲染可能滞后
                continue
            log(f"{prefix}[巫医] 小地图筛选行未识别，无法取消「普通」筛选",
                "WARN")
            return False, False
        state, cx, cy = boxes[game_map.MINI_MAP_FILTER_PUTONG_INDEX]
        if not state:
            return True, False
        human_click(win, cx, cy)
        log(f"{prefix}[巫医] 已点击小地图「普通」筛选取消勾选 @({cx},{cy})",
            "SYS")
        time.sleep(0.4)
        img2 = win.capture(force_activate=False)
        if img2 is None:
            return False, False
        if _standard_dialog_present(img2):
            return False, True
        boxes2 = game_map.minimap_filter_boxes(img2)
        if boxes2 is not None \
                and len(boxes2) > game_map.MINI_MAP_FILTER_PUTONG_INDEX \
                and not boxes2[game_map.MINI_MAP_FILTER_PUTONG_INDEX][0]:
            return True, False
    return False, False


def _safe_close_maps(win, prefix, include_world=False, max_steps=4):
    """对话框不在场时关闭小地图（及跨图开出的世界地图）。

    每步动作前用当帧核验标准对话框模板：模态对话框在场立即停手，避免
    鼠标点击落到对话框/世界（用户 2026-12-25 巫医模态对话框教训）。
    返回 (地图已全部关闭, modal_seen)。
    """
    for _ in range(max_steps):
        img = win.capture(force_activate=False)
        if img is None:
            return False, False
        if _standard_dialog_present(img):
            return False, True
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        mini = None
        if game_map.minimap_open_verified(img):
            mini = game_map.match_frame_np(
                frame, game_map.MINI_MAP_OPEN_ICON,
                region=game_map.MINI_MAP_REGION, fallback=False)
        if mini is not None:
            _safe_close_action(win, "1", mini, prefix, "小地图", "primary")
            time.sleep(MINIMAP_WUYI_CLOSE_STEP_WAIT)
            continue
        if include_world:
            world = game_map.match_frame_np(frame,
                                            game_map.WORLD_MAP_OPEN_ICON)
            if world is not None:
                _safe_close_action(win, "2", world, prefix, "世界地图",
                                   "secondary")
                time.sleep(MINIMAP_WUYI_CLOSE_STEP_WAIT + 0.2)
                continue
        return True, False
    return False, False


def _safe_uncheck_and_close_maps(win, prefix, include_world=False):
    """取消「普通」筛选并关闭地图（对话框在场时全部跳过）。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False, False
    if _standard_dialog_present(img):
        return False, True
    ok_u, modal = _safe_uncheck_putong(win, prefix)
    if modal:
        return False, True
    if not ok_u:
        log(f"{prefix}[巫医] 「普通」筛选未能取消（地图可能已自动关闭）",
            "WARN")
    closed, modal = _safe_close_maps(win, prefix,
                                     include_world=include_world)
    return closed, modal


def _find_wuyi_option_in_frame(win, items, img_np, img, matched_text):
    """巫医对话框选项定位：分键缓存直点 → 绿字识别 → 2x 放大兜底。"""
    pt = battle._wuyi_cached_pt(img_np, matched_text)
    if pt is None and items:
        pt = battle.find_wuyi_option(items, img_np)
    if pt is None and img is not None:
        l, t, r, b = task_tracker.DIALOG_REGION
        crop = img.crop((l, t, r, b)).resize(((r - l) * 2, (b - t) * 2),
                                             Image.LANCZOS)
        items2, _ = game_map.ocr_zoom(crop)
        mapped = [(txt, [l + rect[0] // 2, t + rect[1] // 2,
                         l + rect[2] // 2, t + rect[3] // 2], score)
                  for txt, rect, score in items2]
        pt = battle.find_wuyi_option(mapped, img_np)
    return pt


def _wait_minimap_wuyi_dialog(win, click_ts, prefix, map_name, npc_name,
                              timeout=MINIMAP_WUYI_ARRIVE_TIMEOUT,
                              self_handle_grace=None):
    """等小地图点击后到达自动弹出的巫医对话框被处理。

    战斗线程在 wuyi_expected_at 窗口内按 2s 节奏检查（点击时已置一次
    初始窗口，检测到对话框时按 MINIMAP_WUYI_EXPECT_REFRESH 刷新窗口）；
    对话框出现后宽限 self_handle_grace 秒（默认
    MINIMAP_WUYI_SELF_HANDLE_GRACE），战斗线程仍未点击则自行兜底点击。
    诊断验证（主进程无战斗线程）传 self_handle_grace=0.0：对话框检测到
    当帧立即点击，不再空等宽限（用户反馈诊断巫医过慢）。
    返回 (是否成功, 描述)。
    """
    grace = (MINIMAP_WUYI_SELF_HANDLE_GRACE if self_handle_grace is None
             else float(self_handle_grace))
    deadline = time.time() + timeout
    dialog_seen_at = 0.0
    last_expect = 0.0
    battle_logged = False
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        if battle.last_wuyi_option_at >= click_ts:
            time.sleep(1.0)
            return True, f"巫医医治完成（{map_name}小地图点击{npc_name}）"
        now = time.time()
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(MINIMAP_WUYI_POLL)
            continue
        if is_in_battle_frame(img):
            if not battle_logged:
                battle_logged = True
                log(f"{prefix}[巫医] 前往{map_name}{npc_name}途中进入战斗，"
                    f"等待战斗结束并顺延超时", "INFO")
            t0 = time.time()
            time.sleep(2.0)
            deadline += time.time() - t0
            continue
        battle_logged = False
        if _standard_dialog_present(img):
            if now - last_expect >= MINIMAP_WUYI_EXPECT_REFRESH:
                # 对话框已在场：刷新预期窗口让战斗线程切入 2s 节奏
                battle.wuyi_expected_at = now
                last_expect = now
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            if abort_if_kicked(items):
                app_utils.raise_if_aborted()
            matched_text = next((t for t in battle.WUYI_DIALOG_TEXTS
                                 if _dialog_text_present(items, t)), None)
            if matched_text is not None:
                if not dialog_seen_at:
                    dialog_seen_at = time.time()
                    if grace > 0:
                        log(f"{prefix}[巫医] 巫医对话框已弹出，等待战斗线程点击"
                            f"「{battle.WUYI_OPTION_TEXT}」", "SYS")
                    else:
                        log(f"{prefix}[巫医] 巫医对话框已弹出，立即点击"
                            f"「{battle.WUYI_OPTION_TEXT}」", "SYS")
                if grace <= 0 or time.time() - dialog_seen_at >= grace:
                    pt = _find_wuyi_option_in_frame(
                        win, items, img_np, img, matched_text)
                    if pt is not None:
                        human_click(win, pt[0], pt[1])
                        battle.record_wuyi_option_pos(pt, matched_text)
                        move_away(win)
                        if grace > 0:
                            log(f"{prefix}[巫医] 战斗线程未及时处理，自行点击"
                                f"「{battle.WUYI_OPTION_TEXT}」@ ({pt[0]},{pt[1]})",
                                "WARN")
                        else:
                            log(f"{prefix}[巫医] 已点击"
                                f"「{battle.WUYI_OPTION_TEXT}」@ ({pt[0]},{pt[1]})",
                                "SYS")
                        time.sleep(1.0)
                        return True, "巫医医治完成（自行点击选项）"
        else:
            dialog_seen_at = 0.0
        time.sleep(MINIMAP_WUYI_POLL)
    return False, (f"点击{map_name}{npc_name}后等待巫医对话框超时"
                   f"（{timeout:.0f}s）")


def _cleanup_minimap_after_wuyi(win, prefix, include_world=False):
    """对话框处理完后清理可能残留的小地图/「普通」筛选/世界地图。

    先等模态对话框消失（选项点击后有 ~1s 关闭动画）；对话框仍在场时
    绝不点击地图控件（保留地图，下轮开图会统一取消筛选）。返回是否已
    无残留地图。
    """
    deadline = time.time() + MINIMAP_WUYI_DIALOG_GONE_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            break
        if not _standard_dialog_present(img):
            break
        time.sleep(0.3)
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if _standard_dialog_present(img):
        log(f"{prefix}[巫医] 巫医对话框仍在场，暂不清理残留小地图/「普通」"
            f"筛选（下次开图统一取消）", "WARN")
        return False
    mini_open = game_map.minimap_open_verified(img)
    world_open = False
    if include_world and not mini_open:
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        world_open = game_map.match_frame_np(
            frame, game_map.WORLD_MAP_OPEN_ICON) is not None
    if not mini_open and not world_open:
        return True
    if mini_open:
        ok_u, modal = _safe_uncheck_putong(win, prefix)
        if modal:
            log(f"{prefix}[巫医] 清理期间对话框再次出现，跳过关图", "WARN")
            return False
        if not ok_u:
            log(f"{prefix}[巫医] 清理「普通」筛选未生效", "WARN")
    closed, modal = _safe_close_maps(win, prefix,
                                     include_world=include_world)
    if modal:
        log(f"{prefix}[巫医] 清理关图期间对话框再次出现，跳过关图", "WARN")
        return False
    return closed


def heal_by_minimap(win, *, prefix="[巫医]", map_name="天宫",
                    npc_name="超级巫医",
                    label_needles=("超级巫医", "巫医"),
                    arrive_timeout=MINIMAP_WUYI_ARRIVE_TIMEOUT,
                    self_handle_grace=None):
    """小地图巫医流程：开图 → 勾「普通」→ 点 NPC 名 → 自动到达弹巫医框。

    适用于「点击小地图 NPC 名后自动寻路、到达自动弹出巫医对话框」的
    场景（天宫 超级巫医，用户 2026-12-25 规则）。点击后立即取消
    「普通」筛选并关闭小地图；模态巫医对话框抢在关图前弹出时跳过一切
    地图鼠标点击，待对话框处理后再清理。返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过巫医"
    pos = game_map.read_map_position(win)
    on_map = pos is not None and pos[0].strip() == map_name
    include_world = not on_map
    if on_map:
        ok, info = game_map.open_mini_map(win)
    else:
        ok, info = game_map.open_mini_map_by_name(win, map_name)
    if not ok:
        return False, f"打开{map_name}小地图失败：{info}"
    ok_f, finfo = map_nav.set_minimap_putong_filter(
        win, True, log_fn=lambda m: log(f"{prefix}[巫医][地图] {m}", "INFO"))
    if not ok_f:
        log(f"{prefix}[巫医] 勾选「普通」筛选失败：{finfo}", "WARN")
        _safe_uncheck_and_close_maps(win, prefix, include_world=include_world)
        return False, f"勾选「普通」筛选失败：{finfo}"
    img = win.capture(force_activate=False)
    if img is None:
        _safe_uncheck_and_close_maps(win, prefix, include_world=include_world)
        return False, "截图失败"
    if _standard_dialog_present(img):
        log(f"{prefix}[巫医] 有标准对话框遮挡，放弃本次小地图巫医", "WARN")
        _safe_uncheck_and_close_maps(win, prefix, include_world=include_world)
        return False, "有对话框遮挡，跳过巫医"
    pt, hit_txt, texts = _find_minimap_label(win, img, needles=label_needles)
    if pt is None:
        shown = "/".join(texts[:12]) if texts else "无文本"
        log(f"{prefix}[巫医] {map_name}小地图未找到「{npc_name}」"
            f"（画布 OCR: {shown}）", "WARN")
        _safe_uncheck_and_close_maps(win, prefix, include_world=include_world)
        return False, f"{map_name}小地图未找到「{npc_name}」"
    human_click(win, pt[0], pt[1])
    click_ts = time.time()
    battle.wuyi_expected_at = click_ts
    log(f"{prefix}[巫医] 已点击{map_name}小地图「{hit_txt}」@ ({pt[0]},{pt[1]})，"
        f"自动前往巫医处（到达后自动弹出医治对话框）", "SYS")
    maps_closed, modal_seen = _safe_uncheck_and_close_maps(
        win, prefix, include_world=include_world)
    if modal_seen:
        log(f"{prefix}[巫医] 巫医对话框已抢先弹出（模态），保留小地图不再点击，"
            f"待对话框处理后再取消「普通」/关图", "SYS")
    ok_w, info_w = _wait_minimap_wuyi_dialog(
        win, click_ts, prefix, map_name, npc_name, timeout=arrive_timeout,
        self_handle_grace=self_handle_grace)
    if modal_seen or not maps_closed:
        _cleanup_minimap_after_wuyi(win, prefix, include_world=include_world)
    return ok_w, info_w
