# -*- coding: utf-8 -*-
"""庭院聚灵台打造物品流程（300环「急人所急」等需要灵宝物品时）。

用户 2026-11-27 实机流程：
0. 打造前先查背包（用户 2026-11-28，见 bag_has_item）：背包已有任务
   所需物品即跳过打造，不白跑庭院、不白耗灵气；查不到/无法判定才打造。
   属性类任务（「属性13的云罗帐」）同名不同属性图标互命中，按悬停提示框
   属性行复核（attr_value），属性不符不算已有；
1. 走到长安 (165,125)，点「管家」NPC 名 → 对话框；
2. 选「送我回自己的庭院」→ 回到高级庭院；
3. 打开小地图，走到 (112,47) 聚灵台旁；
4. 点聚灵台 → 选「我要打造物品」，同时识别对话框信息
   （聚灵台的灵气储存量：20000/20000、每小时回灵：150/600）；
5. 打造面板中金色虚线光圈标记要打造的物品（可能有多个，任选其一）→
   点击光圈物品（「所需灵气」0 → 具体值，如实机 3000）→ 点「打造」；
6. 二次确认「你确定要用3000点灵气打造属性13的忆梦符吗？」→ 点「确定」；
7. 下方「打造物品」进度标志与进度条出现，消失 = 打造完成。

灵气不足兜底（2026-12-23）：选中后「所需灵气」大于聚灵台对话框
「灵气储存量」时不再白点「打造」等确认框超时——直接返回「灵气不足：
所需灵气 X，灵气储存量 Y」，失败收尾关闭打造面板（Esc 关不掉本面板，
先 Esc 后点右上角 X 并复查，2026-12-31 实机补），由 300环 路由
改走老君丹房灵力打造（若该物品在周易清单内）。

2026-11-27 实机标定（可乐可口 36096466）：
- 管家模板 40x18：长安 (170,123) 帧命中 (618,300) 0.994，次优 0.426；
  点击后对话框四选项，目标「送我回自己的庭院」绿字 (497,443)；
- 聚灵台模板 78x30：庭院 (111,47) 帧命中 (745,253) 0.9999；
- 聚灵台对话框是自绘面板（无标准对话框边框），信息行与绿色选项同区：
  「聚灵台的灵气储存量：17615/20000」「每小时回灵：150/600」；
- 已打造过本任务所需物品时，点「我要打造物品」不打开面板，而是显示
  「你已经打造过需要的任务品了！」（2026-11-27 实机）——视为流程成功
  （物品已在背包/任务储物格），不再重复消耗灵气；
- 打造按钮 57x22、二次确认「确定」56x24 为用户提供的面板/确认框模板；
- 高级庭院小地图坐标导航首采 3 个悬停样本（(647,393)→(79,81) 等），
  点击 (112,47) 偏差 0，1.2s 到达 (111,47)；
- 打造面板（2026-11-27 实机，打造按钮 (803,565)）：6×5 物品格，需打造
  物品带金色虚线光圈（实机包围盒 (736,376)-(778,433)）；点击光圈后
  「所需灵气」0→3000；点「打造」弹确认「你确定要用3000点灵气打造属性
  13的忆梦符吗？」；确认后底部 (690,700) 出现「打造物品」进度标志与
  进度条，约 20~40s 后消失（打造完成）。

打造进度标志（用户 2026-11-27 提供 54x14「打造物品」黄字）：出现 =
正在打造，连续两帧消失 = 打造完成（见 _wait_progress_done）。
"""
import re
import time

import cv2
import numpy as np

from ..core import app_utils
from ..core.app_utils import human_click, log, norm_text
from ..device import bag
from ..device import items as item_catalog
from ..device import map as game_map
from ..device import map_nav
from ..device import silent_click
from ..device import task_info
from ..device import task_panel
from ..device import task_tracker
from . import claim_flow
from . import follow
from . import give_flow

TAG = "[庭院打造] "

# ---- 长安超级管家 ----
BUTLER_MAP = "长安城"
BUTLER_POS = (165, 125)          # 用户 2026-11-27 提供
BUTLER_ICON = "courtyard_craft_butler.png"   # 40x18「管家」名
# 搜索条带：实机 (170,123) 帧模板中心 (618,300)，向四周留足余量；
# 带区未命中才全帧兜底（限频，见 _match_icon）。
BUTLER_BAND = (450, 180, 850, 450)
BUTLER_THRESHOLD = 0.9           # 实机 0.994 / 次优 0.426
BUTLER_FIND_TIMEOUT = 12.0
BUTLER_RETRY_INTERVAL = 2.0
# 管家对话框选项（用户 2026-11-27 提供，精确子串）
BUTLER_OPTION = "送我回自己的庭院"
BUTLER_OPTION_NEEDLES = (norm_text(BUTLER_OPTION),)

# ---- 庭院聚灵台 ----
COURTYARD_MAP_KEYWORD = "庭院"    # 初级/中级/高级庭院通用
COURTYARD_POS = (112, 47)        # 用户 2026-11-27 提供（高级庭院）
COURTYARD_ARRIVE_TOLERANCE = 5   # 聚灵台旁到达容差（像素）
COURTYARD_ENTER_TIMEOUT = 30.0   # 点「送我回自己的庭院」后等场景切换
JULING_ICON = "courtyard_craft_juling.png"   # 78x30 橙色火焰
# 实机 (111,47) 帧模板中心 (745,253)；带区向四周留 ≥130px
JULING_BAND = (500, 120, 1000, 430)
JULING_THRESHOLD = 0.9           # 实机 0.9999
JULING_FIND_TIMEOUT = 10.0
JULING_OPTION = "我要打造物品"
JULING_OPTION_NEEDLES = (norm_text(JULING_OPTION),)
# 点「我要打造物品」但本任务已打造过时的系统浮字（2026-11-27 实机）
ALREADY_CRAFTED_NEEDLE = "已经打造过"
ALREADY_CRAFTED_REGION = (400, 380, 1000, 520)

# ---- 打造面板 / 二次确认 ----
CRAFT_BTN_ICON = "courtyard_craft_btn.png"       # 57x22「打造」
CRAFT_BTN_THRESHOLD = 0.9
CRAFT_BTN_BAND = (250, 120, 1150, 720)           # 面板位置未知时的宽条带
# 打造面板右上角关闭 X 相对「打造」按钮中心的偏移（2026-12-31 实机：
# 按钮 (803,565) → X 中心 (844,259)）。Esc 关不掉本面板（实机灵气不足
# 失败后连按 3 次 Esc，11s 后截图面板仍在，脚本转灵力打造时面板残留），
# 与灵力打造面板同款须点 X 关闭。
CRAFT_CLOSE_OFFSET = (41, -306)
CRAFT_CONFIRM_ICON = "courtyard_craft_confirm.png"  # 56x24「确定」
CRAFT_CONFIRM_THRESHOLD = 0.9
# 实机确认框「确定」中心 (611,487)（用户 2026-11-27 截图模板 1.0000 命中）
CRAFT_CONFIRM_BAND = (450, 380, 800, 560)
# 确认框文案门控：模板命中后再 OCR 对话区，必须同时见到「打造」与「灵气」
# 才点确定（「确定」按钮是通用控件，防误点其它确认框）
CONFIRM_TEXT_NEEDLES = ("打造", "灵气")
CONFIRM_OCR_REGION = task_tracker.DIALOG_REGION

# ---- 打造面板物品格与光圈（2026-11-27 实机标定，按钮中心 (803,565)）----
# 面板 6×5 物品格：相对「打造」按钮中心的网格区域（左/上/右/下）。
# 实机网格约 (525,262)-(858,505)，按钮 (803,565)。
CRAFT_GRID_REL = (-280, -310, 60, -40)
# 「所需灵气」数值行（按钮左侧底部信息区；只取需求行，避开下一行
# 「现有灵气」，防未选中时把现有值误当需求值）。实机「所需灵气 3000」
# 行 y≈555-575。
CRAFT_COST_REGION_REL = (-260, -17, -20, 10)
# 光圈 = 金色虚线选中框（RGB 高红高绿低蓝）；按金色像素聚类定位，
# 不依赖具体物品图标（换任务物品也能用）。实机光圈像素 ~350-400、
# 包围盒 (736,376)-(778,433)（相对按钮中心 (-67,-189)-(-25,-132)）。
HALO_MIN_R = 170
HALO_MIN_G = 110
HALO_MAX_B = 110
HALO_MIN_RB = 90
HALO_MIN_AREA = 120              # 金色像素聚类最小面积
HALO_MERGE_DIST = 55             # 虚线断点合并距离（px）
CRAFT_SELECT_RETRIES = 2         # 光圈点击重试次数
CRAFT_SELECT_WAIT = 0.6          # 点击光圈后等选中渲染

# 打造进度标志（用户 2026-11-27 提供 54x14「打造物品」黄字）：点击确定
# 后出现 = 正在打造，连续两帧消失 = 打造完成。实机标志中心 (690,700)、
# 下方为进度条，20~40s 消失；搜索带覆盖标志与进度条（固定底部 UI）。
CRAFT_PROGRESS_ICON = "courtyard_craft_progress.png"
CRAFT_PROGRESS_BAND = (580, 640, 800, 750)
CRAFT_PROGRESS_THRESHOLD = 0.85
CRAFT_PROGRESS_APPEAR_TIMEOUT = 10.0
CRAFT_PROGRESS_GONE_TIMEOUT = 120.0
CRAFT_PROGRESS_POLL = 0.5

# ---- 等待/轮询节奏 ----
DIALOG_WAIT_TIMEOUT = 10.0       # NPC/聚灵台对话框选项出现
DIALOG_POLL_INTERVAL = 0.5
PANEL_WAIT_TIMEOUT = 12.0        # 「我要打造物品」→ 面板出现
PANEL_POLL_INTERVAL = 0.6
CONFIRM_WAIT_TIMEOUT = 10.0
CONFIRM_POLL_INTERVAL = 0.4
STAND_POLL_INTERVAL = 0.5
STAND_TIMEOUT = 4.0
FULL_CHECK_INTERVAL = 3.0        # 带区未命中→全帧兜底的限频（性能规则）
_LAST_FULL_CHECK = {}


def _match_icon(bgr, icon, band, threshold, key):
    """带区匹配 + 限频全帧兜底，返回 (score, (x,y) 或 None)。

    与 map.best_match_np 同算法（TM_CCOEFF_NORMED 灰度、返回匹配中心）。
    新增检测点必须配搜索条带：带区未命中才全帧兜底，且兜底按
    FULL_CHECK_INTERVAL 限频（性能规则 3）。
    """
    score, pt = game_map.best_match_np(bgr, icon, region=band)
    if score >= threshold:
        return score, pt
    now = time.time()
    if now - _LAST_FULL_CHECK.get(key, 0.0) >= FULL_CHECK_INTERVAL:
        _LAST_FULL_CHECK[key] = now
        fscore, fpt = game_map.best_match_np(bgr, icon)
        if fscore >= threshold:
            return fscore, fpt
        return max(score, fscore), None
    return score, None


def _log_spirit_info(items):
    """记录聚灵台对话框的灵气信息（用户 2026-11-27 要求识别）。

    实机文案：「聚灵台的灵气储存量：17615/20000」「每小时回灵：150/600」。
    识别失败只提示、不阻断流程（信息行是浮层文字，偶发 OCR 漏读）。
    读到储存量时同步记入灵气读数缓存（_note_spirit_reading），供下一环
    按回灵速率估算庭院灵气是否明确不够、直接走灵力打造（2026-12-31）。
    返回当前灵气储存量（int）或 None（未读到则跳过灵气不足预检）。
    """
    text = "".join(t for t, _r, s in (items or []) if s >= 0.5)
    storage = re.search(r"灵气储存量[：:]\s*(\d+)\s*/\s*(\d+)", text)
    regen = re.search(r"每小时回灵[：:]\s*(\d+)\s*/\s*(\d+)", text)
    if storage:
        log(f"{TAG}灵气储存量 {storage.group(1)}/{storage.group(2)}", "SYS")
        _note_spirit_reading(int(storage.group(1)), int(storage.group(2)),
                             int(regen.group(1)) if regen else None)
    if regen:
        log(f"{TAG}每小时回灵 {regen.group(1)}/{regen.group(2)}", "SYS")
    if not storage and not regen:
        log(f"{TAG}聚灵台对话框未识别到灵气信息（忽略）", "WARN")
    return int(storage.group(1)) if storage else None


# ---- 聚灵台灵气读数缓存（2026-12-31 用户：明确灵气不够时直接灵力打造）----
# 每次打开聚灵台对话框记下「灵气储存量 X/上限」「每小时回灵 R/上限」和
# 时间（用户 2026-12-31：回灵最低 150/小时、最高 600/小时，对话框可读到
# 当前值）；下一环打造前按回灵速率外推当前储量，估算明确低于本次所需
# 灵气时直接跳过庭院走老君丹房灵力打造，不再每环白跑一趟聚灵台才发现
# 「灵气不足」；外推会在估算跨过所需值时自动回到庭院尝试（日志给出预计
# 回够时间）。只用于「跳过庭院」的提前判断，不做相反方向；回灵读不到
# 时取下限 150/h（宁可晚回庭院，不虚估提前空跑）。
SPIRIT_CAP_DEFAULT = 20000
SPIRIT_REGEN_MIN = 150          # 每小时回灵下限（用户 2026-12-31）
SPIRIT_REGEN_MAX = 600          # 每小时回灵上限（用户 2026-12-31）
SPIRIT_REGEN_DEFAULT = SPIRIT_REGEN_MIN
_SPIRIT_STATE = {"storage": None, "cap": SPIRIT_CAP_DEFAULT,
                 "regen": SPIRIT_REGEN_DEFAULT, "at": 0.0}


def _note_spirit_reading(storage, cap=None, regen=None):
    """记录一次聚灵台灵气读数（供后续估算/提前跳过庭院使用）。"""
    if storage is None:
        return
    try:
        st = int(storage)
    except (TypeError, ValueError):
        return
    try:
        reg = int(regen) if regen is not None else SPIRIT_REGEN_DEFAULT
    except (TypeError, ValueError):
        reg = SPIRIT_REGEN_DEFAULT
    _SPIRIT_STATE.update(
        storage=st,
        cap=int(cap or SPIRIT_CAP_DEFAULT),
        regen=max(SPIRIT_REGEN_MIN, min(reg, SPIRIT_REGEN_MAX)),
        at=time.time())


def spirit_estimate():
    """按最近一次聚灵台读数外推当前灵气储量 → dict 或 None（无读数）。"""
    if _SPIRIT_STATE.get("storage") is None:
        return None
    elapsed = max(0.0, time.time() - float(_SPIRIT_STATE.get("at") or 0.0))
    regen = max(0, int(_SPIRIT_STATE.get("regen") or 0))
    cap = int(_SPIRIT_STATE.get("cap") or SPIRIT_CAP_DEFAULT)
    base = int(_SPIRIT_STATE["storage"])
    est = min(cap, base + regen * elapsed / 3600.0)
    return {"storage": base, "estimate": int(est), "cap": cap,
            "regen": regen, "elapsed": elapsed}


def spirit_known_insufficient(cost):
    """按最近读数外推：庭院灵气是否明确不够 cost 点（True=可跳过庭院）。"""
    try:
        cost = int(cost or 0)
    except (TypeError, ValueError):
        return False
    est = spirit_estimate()
    return bool(cost > 0 and est is not None and est["estimate"] < cost)


def spirit_insufficient_note(cost):
    """跳过庭院直接灵力打造时的日志说明；无读数/够用时返回空串。"""
    if not spirit_known_insufficient(cost):
        return ""
    est = spirit_estimate()
    mins = int(est["elapsed"] // 60)
    need = int(cost) - est["estimate"]
    reg = max(1, est["regen"])
    eta = (need * 60 + reg - 1) // reg
    return (f"庭院灵气估算不足（上次读数 {est['storage']} + 回灵约 "
            f"{est['regen']}/h × {mins} 分钟 ≈ {est['estimate']} < "
            f"所需 {int(cost)}，预计约 {eta} 分钟后可回够）")


def _wait_green_option(win, needles, timeout=DIALOG_WAIT_TIMEOUT):
    """轮询对话框绿字选项，命中返回 (items, img_np)；超时 None。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(DIALOG_POLL_INTERVAL)
            continue
        items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if claim_flow.find_claim_option(items, img_np, needles) is not None:
            return items, img_np
        time.sleep(DIALOG_POLL_INTERVAL)
    return None


def _wait_map_keyword(win, keyword, timeout):
    """轮询 HUD 地名包含 keyword（如「庭院」），返回 (pos, img) 或 None。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(DIALOG_POLL_INTERVAL)
            continue
        pos = game_map.read_map_position(win, img=img)  # 同帧复用
        if pos is not None and keyword in pos[0]:
            return pos, img
        time.sleep(DIALOG_POLL_INTERVAL)
    return None


def _wait_stand(win, timeout=STAND_TIMEOUT):
    """世界点击前的站定判定：地图坐标连续两次读数相同。

    用户规则 13：点屏推进/世界点击必须先确认人物站定（行走中点击会
    取消寻路、人物停下或走去错误点）。坐标不可读按未站定处理，超时
    返回 False。
    """
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        pos = game_map.read_map_position(win)
        if pos is not None and pos == last:
            return True
        last = pos
        time.sleep(STAND_POLL_INTERVAL)
    return False


def _wait_panel_or_done(win):
    """点「我要打造物品」后等打造面板；已打造过则命中浮字。

    返回 ("panel", (x,y)) / ("already", None) / (None, None)。
    """
    deadline = time.time() + PANEL_WAIT_TIMEOUT
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is not None:
            bgr = game_map.bgr_frame(img)
            score, pt = _match_icon(bgr, CRAFT_BTN_ICON, CRAFT_BTN_BAND,
                                    CRAFT_BTN_THRESHOLD, "craft_btn")
            if pt is not None:
                log(f"{TAG}打造面板已打开（打造按钮 {score:.2f}）", "SYS")
                return "panel", pt
            items, _ = game_map.ocr_region(img, ALREADY_CRAFTED_REGION)
            txt = "".join(t for t, _r, s in items if s >= 0.5)
            if ALREADY_CRAFTED_NEEDLE in txt:
                return "already", None
        time.sleep(PANEL_POLL_INTERVAL)
    return None, None


def _cost_region(btn_pt):
    """「所需灵气」需求行区域（相对打造按钮中心）。"""
    l, t, r, b = CRAFT_COST_REGION_REL
    return (btn_pt[0] + l, btn_pt[1] + t,
            btn_pt[0] + r, btn_pt[1] + b)


def _read_craft_cost(img, btn_pt):
    """OCR 打造面板「所需灵气」数值；未选中返回 0/None。

    只 OCR 需求行（不含下一行「现有灵气」），防未选中时把现有值误当
    需求值。实机选中前 0、点击光圈后 3000。
    """
    if img is None:
        return None
    items, _ = game_map.ocr_region(img, _cost_region(btn_pt))
    text = "".join(t for t, _r, s in items if s >= 0.4)
    m = re.search(r"所需灵气[：:\s]*([0-9]+)", text)
    return int(m.group(1)) if m else None


def _find_craft_halo(frame_bgr, btn_pt):
    """面板物品格内金色光圈（虚线选中框）中心，返回 ((x,y), 面积) 或 None。

    用户 2026-11-27：光圈标记要打造的物品，可能有多个，任选其一。
    光圈是金色虚线框（RGB 高红高绿低蓝），按金色像素连通域 + 近邻合并
    定位——不依赖具体物品图标，换任务物品也能用。实机面板（按钮
    (803,565)）光圈包围盒 (736,376)-(778,433)，面积 ~350-400。
    """
    l = btn_pt[0] + CRAFT_GRID_REL[0]
    t = btn_pt[1] + CRAFT_GRID_REL[1]
    r = btn_pt[0] + CRAFT_GRID_REL[2]
    b = btn_pt[1] + CRAFT_GRID_REL[3]
    h, w = frame_bgr.shape[:2]
    l, t = max(0, int(l)), max(0, int(t))
    r, b = min(w, int(r)), min(h, int(b))
    if r - l < 20 or b - t < 20:
        return None
    roi = frame_bgr[t:b, l:r]
    blue = roi[:, :, 0].astype(int)
    green = roi[:, :, 1].astype(int)
    red = roi[:, :, 2].astype(int)
    mask = ((red > HALO_MIN_R) & (green > HALO_MIN_G)
            & (blue < HALO_MAX_B) & (red - blue > HALO_MIN_RB))
    mask = mask.astype(np.uint8)
    n, _labels, stats, _cents = cv2.connectedComponentsWithStats(mask, 8)
    boxes = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < 6:
            continue
        boxes.append([int(x), int(y), int(x + bw), int(y + bh), int(area)])
    # 合并相近碎块（虚线框断点）
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, c = boxes[i], boxes[j]
                if (a[0] - HALO_MERGE_DIST <= c[2]
                        and c[0] - HALO_MERGE_DIST <= a[2]
                        and a[1] - HALO_MERGE_DIST <= c[3]
                        and c[1] - HALO_MERGE_DIST <= a[3]):
                    boxes[i] = [min(a[0], c[0]), min(a[1], c[1]),
                                max(a[2], c[2]), max(a[3], c[3]),
                                a[4] + c[4]]
                    boxes.pop(j)
                    merged = True
                    break
            if merged:
                break
    if not boxes:
        return None
    best = max(boxes, key=lambda bx: bx[4])
    if best[4] < HALO_MIN_AREA:
        return None
    cx = l + (best[0] + best[2]) // 2
    cy = t + (best[1] + best[3]) // 2
    return (cx, cy), best[4]


def _select_craft_item(win, frame_bgr, btn_pt, storage=None):
    """在打造面板点击光圈物品并确认已选中（所需灵气 > 0）。

    已选中（所需灵气 > 0）直接返回；否则按金色光圈定位点击，OCR 复核
    「所需灵气」从 0 变为具体值后成功。用户 2026-11-27：光圈是「要打造
    的物品」，可能有多个，任选其一。

    storage（灵气储存量）给出时校验「所需灵气 ≤ 储存量」；不足返回
    (False, "灵气不足：...")，不点「打造」（由调用方失败收尾关面板并
    改走灵力打造）。返回 (ok, 失败原因/成功为空串)。
    """
    def _cost_too_high(cost):
        if storage is None or cost <= storage:
            return ""
        # 需求行 OCR 复核一次（防把 3000 误读成极大值）：仍超储量才判定
        fresh = win.capture(force_activate=False)
        cost2 = _read_craft_cost(fresh, btn_pt)
        if not cost2 or cost2 <= storage:
            return ""
        log(f"{TAG}灵气不足（所需灵气 {cost2}，灵气储存量 {storage}），"
            f"不执行庭院打造", "WARN")
        return f"灵气不足：所需灵气 {cost2}，灵气储存量 {storage}"

    img = win.capture(force_activate=False)
    cost = _read_craft_cost(img, btn_pt)
    if cost:
        err = _cost_too_high(cost)
        if err:
            return False, err
        log(f"{TAG}打造面板已选中物品（所需灵气 {cost}）", "SYS")
        return True, ""
    for _attempt in range(1, CRAFT_SELECT_RETRIES + 1):
        halo = _find_craft_halo(frame_bgr, btn_pt)
        if halo is None:
            log(f"{TAG}打造面板未找到光圈物品（金色像素不足）", "WARN")
            return False, "打造面板未找到/未选中光圈物品"
        pt, area = halo
        human_click(win, pt[0], pt[1])
        log(f"{TAG}已点击光圈物品 @{pt}（金色像素 {area}）", "SYS")
        time.sleep(CRAFT_SELECT_WAIT)
        img = win.capture(force_activate=False)
        cost = _read_craft_cost(img, btn_pt)
        if cost:
            err = _cost_too_high(cost)
            if err:
                return False, err
            log(f"{TAG}物品已选中（所需灵气 {cost}）", "SYS")
            return True, ""
        if img is not None:
            frame_bgr = game_map.bgr_frame(img)
    log(f"{TAG}光圈物品选中失败（所需灵气仍为 0/未识别）", "WARN")
    return False, "打造面板未找到/未选中光圈物品"


def _wait_confirm_dialog(win):
    """等二次确认框：确定模板命中 + 对话区 OCR 含「打造」「灵气」。

    返回 (x, y, 对话框文案) 或 None。文案门控防「确定」通用按钮误点
    （模板 56x24 与其它确认框相似）。
    """
    deadline = time.time() + CONFIRM_WAIT_TIMEOUT
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(CONFIRM_POLL_INTERVAL)
            continue
        bgr = game_map.bgr_frame(img)
        score, pt = _match_icon(bgr, CRAFT_CONFIRM_ICON, CRAFT_CONFIRM_BAND,
                                CRAFT_CONFIRM_THRESHOLD, "craft_confirm")
        if pt is not None:
            items, _ = game_map.ocr_region(img, CONFIRM_OCR_REGION)
            text = "".join(t for t, _r, s in items if s >= 0.55)
            if all(n in text for n in CONFIRM_TEXT_NEEDLES):
                return pt[0], pt[1], text
            # 模板命中但文案不符：可能是其它确认框，不点，继续等
        time.sleep(CONFIRM_POLL_INTERVAL)
    return None


def _wait_progress_done(win):
    """等待打造进度标志消失（打造完成）。

    用户 2026-11-27 提供的进度标志为「打造物品」黄字（54x14）：出现 =
    正在打造，连续两帧消失 = 完成（防渲染瞬态误判）。点击确定后先等
    标志出现（最长 CRAFT_PROGRESS_APPEAR_TIMEOUT），再等到消失
    （最长 CRAFT_PROGRESS_GONE_TIMEOUT）。
    """
    deadline = time.time() + CRAFT_PROGRESS_APPEAR_TIMEOUT
    seen = False
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is not None:
            score, _pt = game_map.best_match_np(
                game_map.bgr_frame(img), CRAFT_PROGRESS_ICON,
                region=CRAFT_PROGRESS_BAND)
            if score >= CRAFT_PROGRESS_THRESHOLD:
                seen = True
                log(f"{TAG}打造进行中（进度标志匹配 {score:.2f}）", "SYS")
                break
        time.sleep(CRAFT_PROGRESS_POLL)
    if not seen:
        return False, "确认后未出现打造进度标志"
    gone = 0
    deadline = time.time() + CRAFT_PROGRESS_GONE_TIMEOUT
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is None:
            continue
        score, _pt = game_map.best_match_np(
            game_map.bgr_frame(img), CRAFT_PROGRESS_ICON,
            region=CRAFT_PROGRESS_BAND)
        if score < CRAFT_PROGRESS_THRESHOLD:
            gone += 1
            if gone >= 2:
                return True, "打造进度标志已消失（打造完成）"
        else:
            gone = 0
        time.sleep(CRAFT_PROGRESS_POLL)
    return False, "打造进度标志未消失"


def _panel_visible(win):
    """打造按钮模板是否仍在场（面板未关）。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False
    score, _pt = game_map.best_match_np(
        game_map.bgr_frame(img), CRAFT_BTN_ICON, region=CRAFT_BTN_BAND)
    return score >= CRAFT_BTN_THRESHOLD


def _click_panel_close(win):
    """点打造面板右上角 X（相对打造按钮锚点偏移），返回是否已点击。

    面板可定位（打造按钮模板命中）才点，定位不到返回 False 不盲点。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False
    score, pt = game_map.best_match_np(
        game_map.bgr_frame(img), CRAFT_BTN_ICON, region=CRAFT_BTN_BAND)
    if score < CRAFT_BTN_THRESHOLD:
        return False
    cx, cy = pt[0] + CRAFT_CLOSE_OFFSET[0], pt[1] + CRAFT_CLOSE_OFFSET[1]
    human_click(win, cx, cy)
    log(f"{TAG}已点击打造面板关闭按钮 @({cx},{cy})", "INFO")
    return True


def _send_esc(win):
    """按一次 Esc（静默模式走窗口消息；可关管家/聚灵台对话框）。"""
    if app_utils.silent_mode_on():
        silent_click.send_silent_hotkey(win, (), "esc")
    else:
        from ascript.windows.hardware.keyboard import Keyboard
        Keyboard.key("esc")  # 物理模式：需游戏窗口在前台


def _close_panel(win):
    """关闭打造面板：先试 Esc，面板仍在则点右上角 X 关闭并复查。

    2026-12-31 实机：灵气不足失败后 _close_residual_ui 连按 3 次 Esc
    面板仍未关闭（11s 后截图仍在），脚本已转去老君丹房导致面板残留；
    Esc 关不掉打造面板（与灵力打造面板同款），必须点右上角 X。
    返回是否已确认面板关闭。
    """
    if not _panel_visible(win):
        return False
    _send_esc(win)
    for _ in range(3):
        time.sleep(0.2)
        if not _panel_visible(win):
            break
    used_x = False
    for _ in range(2):
        if not _panel_visible(win):
            break
        if not _click_panel_close(win):
            break
        used_x = True
        time.sleep(0.4)
    closed = not _panel_visible(win)
    if closed:
        log(f"{TAG}已关闭打造面板（{'右上角 X' if used_x else 'Esc'}）",
            "INFO")
    else:
        log(f"{TAG}关闭打造面板失败：面板仍在场", "WARN")
    return closed


def _close_panel_if_open(win):
    """打造面板仍在场时关闭（Esc 无效点 X）并复查（防挡住后续点击）。"""
    return _close_panel(win)


def _dialog_option_visible(win):
    """管家/聚灵台对话框是否仍在场（任一目标绿字选项可见）。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False
    items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
    return any(claim_flow.find_claim_option(items, img_np, needles)
               is not None
               for needles in (BUTLER_OPTION_NEEDLES, JULING_OPTION_NEEDLES))


def _close_residual_ui(win):
    """失败收尾：关闭残留打造面板（Esc 无效点右上角 X）+ 对话框。

    残留面板/对话框会挡住 follow 的任务链接点击与后续打造。打造面板
    Esc 关不掉（2026-12-31 实机：灵气不足失败后连按 Esc 面板仍在），
    统一走 _close_panel（Esc 后仍可见即点 X）；聚灵台/管家对话框继续
    用 Esc 循环关闭并复查。
    """
    closed = False
    if _panel_visible(win):
        closed = _close_panel(win)
    pressed = False
    for _ in range(3):
        if not _dialog_option_visible(win):
            break
        _send_esc(win)
        pressed = True
        time.sleep(0.3)
    if pressed:
        log(f"{TAG}已按 Esc 关闭残留对话框", "INFO")
    return closed or pressed


def _open_butler_dialog(win):
    """在长安 (165,125) 找到「管家」名并点击，等对话框选项出现。"""
    ok, info = map_nav.navigate_to_map_coordinate(
        win, BUTLER_MAP, BUTLER_POS[0], BUTLER_POS[1],
        log_fn=lambda m: log(f"{TAG}[地图] {m}", "INFO"))
    if not ok:
        return False, f"导航到{BUTLER_MAP}管家失败：{info}"
    deadline = time.time() + BUTLER_FIND_TIMEOUT
    last_score = 0.0
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        # 世界点击前站定（规则 13：行走中点击会取消寻路/带走人物）
        if not _wait_stand(win):
            time.sleep(0.5)
            continue
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(BUTLER_RETRY_INTERVAL)
            continue
        bgr = game_map.bgr_frame(img)
        score, pt = _match_icon(bgr, BUTLER_ICON, BUTLER_BAND,
                                BUTLER_THRESHOLD, "butler")
        last_score = score
        if pt is not None:
            human_click(win, pt[0], pt[1])
            log(f"{TAG}已点击长安管家 @{pt}（匹配 {score:.2f}）", "SYS")
            frame = _wait_green_option(win, BUTLER_OPTION_NEEDLES)
            if frame is not None:
                return True, frame
            log(f"{TAG}管家对话框未出现目标选项，重试点击", "WARN")
        time.sleep(BUTLER_RETRY_INTERVAL)
    return False, f"未找到长安管家（最佳匹配 {last_score:.2f}）"


def _enter_courtyard(win):
    """点「送我回自己的庭院」并等待进入庭院场景。返回 (ok, info, pos)。"""
    ok, frame = _open_butler_dialog(win)
    if not ok:
        return False, frame, None
    items, img_np = frame
    if not claim_flow.click_claim_option(
            win, items, img_np, needles=BUTLER_OPTION_NEEDLES, prefix=TAG):
        return False, "点击管家选项失败", None
    log(f"{TAG}已点「{BUTLER_OPTION}」，等待进入庭院", "SYS")
    res = _wait_map_keyword(win, COURTYARD_MAP_KEYWORD,
                            COURTYARD_ENTER_TIMEOUT)
    if res is None:
        return False, f"{COURTYARD_ENTER_TIMEOUT:.0f}s 内未进入庭院", None
    pos, _img = res
    log(f"{TAG}已回到庭院 {pos[0]} [{pos[1]},{pos[2]}]", "SYS")
    return True, f"已进入 {pos[0]}", pos


def _move_to_juling(win, pos):
    """在庭院内走到聚灵台旁 (112,47)；已在附近则跳过。"""
    if abs(pos[1] - COURTYARD_POS[0]) <= COURTYARD_ARRIVE_TOLERANCE \
            and abs(pos[2] - COURTYARD_POS[1]) <= COURTYARD_ARRIVE_TOLERANCE:
        return True, "已在聚灵台旁"
    ok, info = map_nav.navigate_within_map(
        win, pos[0], COURTYARD_POS[0], COURTYARD_POS[1],
        log_fn=lambda m: log(f"{TAG}[地图] {m}", "INFO"))
    return ok, info


def _click_juling(win):
    """点击庭院聚灵台，等「我要打造物品」对话框。返回 (ok, frame)。"""
    deadline = time.time() + JULING_FIND_TIMEOUT
    last_score = 0.0
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        if not _wait_stand(win):
            time.sleep(0.5)
            continue
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        bgr = game_map.bgr_frame(img)
        score, pt = _match_icon(bgr, JULING_ICON, JULING_BAND,
                                JULING_THRESHOLD, "juling")
        last_score = score
        if pt is not None:
            human_click(win, pt[0], pt[1])
            log(f"{TAG}已点击聚灵台 @{pt}（匹配 {score:.2f}）", "SYS")
            frame = _wait_green_option(win, JULING_OPTION_NEEDLES)
            if frame is not None:
                return True, frame
            log(f"{TAG}聚灵台对话框未出现目标选项，重试点击", "WARN")
        time.sleep(0.6)
    return False, f"未找到聚灵台（最佳匹配 {last_score:.2f}）"


# ---- 打造前背包预检（用户 2026-11-28）----
# 背包提示框的名称行读取规则（2026-11-30 实机标定）：提示框画在背包
# 面板左缘，标题行右缘可低至 ~300（蓝田玉标题 (348,569)-(415,593)，
# 左列格子按同一位移 → ~313），给与面板的右缘过滤
# （give_flow.TOOLTIP_LINE_MIN_RIGHT=400）会把标题误删；但左缘的
# 「任务追踪」文字也可能含物品名（「属性13的云罗帐」），不过滤会把
# 追踪行当物品名。改用纵向距离：提示框标题实测在悬停点上方 ~140px，
# 追踪文字（y≤345）与物品格（y≥585）相距 ≥260px——名称行只认悬停点
# 纵向 ±260px 内的匹配行，追踪文案自然出局。
BAG_TOOLTIP_MAX_DY = 260


def _attr_verify(win, pt, name, low, high, tag, category=""):
    """悬停背包格 → 读出物品名/属性行，判定是否满足任务属性要求。

    任务接受两种形态（用户 2026-11-28 实机确认真实形态；2026-11-30
    类别型给与同样适用）：
    - 庭院聚灵台打造的任务道具「属性13的<石名>」：图标无角标、名称自带
      「属性N的」前缀、提示框无独立抗性行（背包内实测提示名「封装好的
      属性13的云罗帐」，同样含前缀）；
    - 普通同名炼妖石：提示框抗性行落在要求区间（+13 符合属性13 的要求），
      名称不含前缀。
    属性行在场时以属性行为准（名称前缀与属性行矛盾按不符合处理）。
    名称/属性都读不到按未拥有处理——宁可多跑一趟庭院（游戏侧「已经打造
    过需要的任务品了」兜底，不会重复消耗灵气），也不能把属性不符（+8/+9）
    的普通款当成已有去给与。

    category：类别型给与的类别名（如「炼妖石」）。聚灵台打造的任务
    道具可能直接以「属性13的炼妖石」命名（2026-11-30 实机背包：打造款
    标题就是类别名，不是具体石名），且其图标可能命中任一候选模板——
    按模板对应石名读名会漏认（实机辟邪珠模板命中的格子提示名是
    「属性13的炼妖石」，读名关键词对不上被当成未读到）。类别名并入
    读名关键词，打造款名称前缀照常由 attr_in_name 判定。
    """
    keyword = name
    if category and category not in (name or ""):
        keyword = re.compile(f"(?:{re.escape(name)}|{re.escape(category)})")
    seen, attr = give_flow.read_tooltip(win, pt, keyword, min_right=0,
                                        max_dy=BAG_TOOLTIP_MAX_DY)
    give_flow.park_cursor(win)  # 提示框可能遮挡其它格/面板锚点
    if seen is None:
        log(f"{tag}背包「{name}」悬停未读到物品名，按未拥有处理", "INFO")
        return False
    matched = (attr is not None and low <= attr <= high) \
        or (attr is None and give_flow.attr_in_name(seen, low, high))
    req = f"属性{low}" if low == high else f"属性{low}-{high}"
    extra = f"，提示框属性 {attr}" if attr is not None else ""
    log(f"{tag}背包「{seen}」{'符合' if matched else '不符合'}"
        f"{req} 的要求{extra}", "INFO")
    return matched


def _attr_accept(win, name, low, high, tag):
    """背包图标命中后的属性复核回调（bag.find_item_with_slots 的 accept）。

    MatchResult → _attr_verify；low/high 为属性要求（定值 high=low）。
    """
    def accept(match):
        pt = (int(getattr(match, "x", 0)), int(getattr(match, "y", 0)))
        return _attr_verify(win, pt, name, low, high, tag)
    return accept


def _level_verify(win, pt, name, low, high, tag, category=""):
    """悬停背包格 → 读提示框「等级：N级」行 → 是否落在要求区间。

    等级类别型给与（「找到1级或2级宝宝装备」）的背包扫描复核，与
    _attr_verify 同一读名方式（背包提示框左缘、纵向距离过滤）。名称或
    等级行读不到按不满足处理（宁可多跑一趟，不误报/误递）。
    """
    keyword = name
    if category and category not in (name or ""):
        keyword = re.compile(f"(?:{re.escape(name)}|{re.escape(category)})")
    seen, level = give_flow.read_tooltip_level(
        win, pt, keyword, min_right=0, max_dy=BAG_TOOLTIP_MAX_DY)
    give_flow.park_cursor(win)  # 提示框可能遮挡其它格/面板锚点
    if seen is None:
        log(f"{tag}背包「{name}」悬停未读到物品名，按不满足处理", "INFO")
        return False
    # 周易灵力打造款名称自带等级（「一级孩子装备」，用户 2026-12-24），
    # 没有普通装备的「等级：N级」行；普通款仍以等级行为准。
    if level is None:
        level = give_flow.parse_level_from_name(seen)
    matched = level is not None and low <= level <= high
    req = f"等级{low}" if low == high else f"等级{low}-{high}"
    extra = f"，提示框等级 {level}级" if level is not None else "，等级未识别"
    log(f"{tag}背包「{seen}」{'符合' if matched else '不符合'}{req} 的要求"
        f"{extra}", "INFO")
    return matched


def _lines_attr_hit(lines, low, high):
    """提示框全部行 → 属性达标行（属性行或打造款名称/区间名称）。"""
    for text in lines or ():
        attr = give_flow.parse_attr_from_text(text)
        if attr is not None:
            if low <= attr <= high:
                return text
            continue
        if give_flow.attr_in_name(text, low, high):
            return text
    return None


def _lines_level_hit(lines, low, high, category=""):
    """提示框全部行 → 等级达标行（「等级：N级」行或打造款名称自带等级）。

    category="宝宝装备" 时只认宝宝装备提示框（见 give_flow.
    baby_equip_level_hit）：人物装备「胸甲」的「【等级】二级」不算
    （2026-12-30 实机误报为 1级或2级宝宝装备已有）。其他等级类别
    （「11~14级装备」等普通装备）沿用通用等级行判定。
    """
    if category == "宝宝装备":
        return give_flow.baby_equip_level_hit(lines, low, high)
    for text in lines or ():
        level = give_flow.parse_tooltip_level(text)
        if level is None:
            level = give_flow.parse_level_from_name(text)
        if level is not None and low <= level <= high:
            return text
    return None


def bag_has_item(win, item_name="", prefix=TAG, attr_value=None):
    """背包里是否已有该任务物品（按物品目录的可打造条目图标检索）。

    300环给与环接到可打造物品时先查背包：已有则跳过打造，不白跑庭院、
    不白耗灵气。单图标条目检索走 bag.find_item_with_slots（含储物格
    切换）；同名多条目（灵宝天威印两款印鉴图标，2026-12-09 实机）
    走 _scan_category_slots 逐储物格一帧批量匹配全部同名图标，命中后
    悬停复核名称/属性。
    attr_value：属性类任务（「属性13的云罗帐」）要求的属性值；给出时
    图标命中后悬停复核——庭院打造任务道具（名称带「属性N的」前缀）或
    抗性行等于要求值的普通同名炼妖石都算已有；属性不符（+8/+9）不算
    （见 _attr_accept）。None 时按提示名复核。
    返回 (found, info)：True=命中；False=未命中；None=无法判定（物品
    未登记可打造图标模板，如未登记的灵宝物品、或开包失败），调用方
    按「需要打造」继续。打开背包后无论结果都关闭，防面板残留挡住
    后续任务链接点击。
    """
    tag = prefix or TAG
    entry = item_catalog.find_craftable(item_name)
    if entry is None:
        return None, f"「{item_name}」未登记可打造图标模板，跳过背包检查"
    if not entry.icon:
        # 可打造兜底条目（_CRAFT_EXTRA_ENTRIES，如琼浆玉液）无图标；物品
        # 目录若已由背包采集登记了同名图标条目（自动 item_bag_*），借用
        # 其模板做背包预检（2026-12-23 录入琼浆玉液后生效）
        alt = item_catalog.find_by_name(entry.name)
        if alt is not None and alt.icon:
            entry = alt
    if not entry.icon:
        return None, f"「{item_name}」未登记可打造图标模板，跳过背包检查"
    entries = [e for e in item_catalog.find_all_by_name(entry.name)
               if e.icon] or [entry]
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"
    try:
        if len(entries) > 1:
            def _verify(w, pt, seen_name):
                if attr_value is not None:
                    return _attr_verify(w, pt, seen_name,
                                        attr_value, attr_value, tag)
                # 背包面板在屏幕左侧：提示框标题行右缘可低至 ~300，给与
                # 面板的默认右缘过滤（min_right=400）会把名称行整行删掉，
                # 悬停复核恒 None、预检误判未拥有直接去庭院打造（2026-
                # 12-10 实机：灵宝天威印在贰格、图标 1.00 命中仍报未找到）。
                # 与 _attr_verify 同一背包读名口径：不按右缘过滤，按悬停
                # 点纵向距离（BAG_TOOLTIP_MAX_DY）排除左侧任务追踪文字。
                return give_flow.hover_item_name(
                    w, pt, seen_name, min_right=0,
                    max_dy=BAG_TOOLTIP_MAX_DY) is not None
            found, desc = _scan_category_slots(
                win, entries, attr_value or 0, attr_value or 0, tag,
                family=entry.category or "", verify=_verify)
        else:
            accept = _attr_accept(win, entry.name, attr_value,
                                  attr_value, tag) \
                if attr_value is not None else None
            hit, desc = bag.find_item_with_slots(
                win, entry.icon, entry.name, accept=accept)
            found = hit is not None
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    if found:
        return True, f"背包已有「{entry.name}」（{desc}）"
    return False, f"背包未找到「{entry.name}」（{desc}）"


# ---- 天书残卷按卷号背包预检（2026-12-23）----
_SHORT_TIANSHU_RE = re.compile(r"^天书残卷")


def _tianshu_volume_from_lines(lines):
    """提示框文本行 → 天书卷号（标题行优先，其次描述行「残卷X卷」）。

    只认两种形态，避免把左侧任务追踪行（「找到天书残卷五、七…」）
    误当提示框：
    - 短标题行（≤10 字、以「天书残卷」开头）：「天书残卷五」/
      「天书残卷 第七卷」；OCR 偶发丢卷号时只剩「天书残卷」→ 返回 None
      落到描述行；
    - 描述行：含「残卷」+「可以在」/「交给需要」且带「第X卷」。
    """
    for t in lines or ():
        s = (t or "").strip()
        if len(s) <= 10 and _SHORT_TIANSHU_RE.match(s):
            v = task_info.volume_of(s)
            if v is not None:
                return v
    for t in lines or ():
        s = t or ""
        if "残卷" in s and ("可以在" in s or "交给需要" in s):
            v = task_info.volume_any(s)
            if v is not None:
                return v
    return None


def _volume_verify(win, pt, volumes, tag):
    """悬停背包格 → 读提示框卷号 → 是否在任务可交卷号集合内。

    天书残卷标题行 OCR 偶发丢卷号（只读出「天书残卷」），描述行
    「残卷第一卷，可以在江湖历练任务中交给需要的NPC」仍带卷号
    （2026-12-23 实机），按整框行取卷号（见 _tianshu_volume_from_lines）。
    """
    lines = give_flow.read_tooltip_lines(
        win, pt, min_right=0, max_dy=BAG_TOOLTIP_MAX_DY)
    give_flow.park_cursor(win)
    vol = _tianshu_volume_from_lines(lines)
    if vol is None:
        log(f"{tag}背包「天书残卷」悬停未读到提示框卷号，按未拥有处理",
            "INFO")
        return False
    matched = vol in volumes
    log(f"{tag}背包「天书残卷」提示框卷号 {vol} "
        f"{'符合' if matched else '不符合'}要求 {sorted(volumes)}", "INFO")
    return matched


def bag_has_volumes(win, volumes, prefix=TAG):
    """背包是否已有任一要求卷号的天书残卷（灵力打造前置预检）。

    天书各卷图标相同（通用模板定位），卷号由悬停提示框复核（见
    _volume_verify）。返回 (found, info)：True=已有可交卷；False=扫描
    全部储物格均无；None=无法判定（卷号空/开包失败）。打开背包后无论
    结果都关闭，防面板残留挡住后续任务链接点击。
    """
    tag = prefix or TAG
    vols = sorted({int(v) for v in (volumes or ()) if v})
    if not vols:
        return None, "天书残卷卷号为空，跳过背包预检"
    icon = item_catalog.icon("tianshu")
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"
    try:
        def _accept(match):
            pt = (int(getattr(match, "x", 0)),
                  int(getattr(match, "y", 0)))
            return _volume_verify(win, pt, set(vols), tag)
        hit, desc = bag.find_item_with_slots(
            win, icon, "天书残卷", accept=_accept)
        found = hit is not None
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    if found:
        return True, f"背包已有符合卷号 {vols} 的「天书残卷」（{desc}）"
    return False, f"背包未找到符合卷号 {vols} 的天书残卷（{desc}）"


# ---- 类别型属性给与的背包预检（用户 2026-11-30）----
# 「属性13的炼妖石」/「9-12属性的炼妖石」：类别下所有已登记物品都是
# 候选（登记表 attr_value 只是采集样本的属性），背包里任意一件达标物品
# ——普通款抗性行落在要求区间、或聚灵台打造的「属性N的<石名>」任务道具
# 名称前缀落在区间——都算已有，缺物才去庭院打造。
# 物品格搜索带：相对 bag_box 面板标志中心（6×4 格、51px 格距，
# 2026-11-29 长相思实机标定，见 bag-item-register skill），格子图标
# 48x48，带区四周留 ≥5px 余量；bag_box 被遮挡时含 None（全帧兜底，
# 同 bag 物品检索路径）。
BAG_ITEM_GRID_REL = (26, 145, 338, 356)
CATEGORY_BAG_THRESHOLD = 0.8
CATEGORY_BAG_DEDUPE = 12    # 同格近似模板互命中（忆梦符两款同图）去重


def _bag_grid_region(base):
    """bag_box 面板标志中心 → 背包物品格搜索带；锚点缺失返回 None（全帧）。"""
    if base is None:
        return None
    bx, by = base
    l, t, r, b = BAG_ITEM_GRID_REL
    return (bx + l, by + t, bx + r, by + b)


def _category_covered(x, y, score, cover):
    """类别命中点是否被同帧高置信认作已登记非目标物品（分数更高者胜）。

    cover 为 give_flow.bag_cover_points 的 [(score, x, y), ...]。仅当
    非目标物品的识别分数**高于**该类别命中分数才跳过悬停——相似模板
    互匹配按双模板比分数判定（CLAUDE.md 规则），宁可多悬停。
    """
    return any(cs > score and abs(x - cx) <= give_flow.CATALOG_CELL_TOLERANCE
               and abs(y - cy) <= give_flow.CATALOG_CELL_TOLERANCE
               for cs, cx, cy in cover)


def _scan_category_frame(win, img, icons, names, region, low, high, tag,
                         family="", verify=None):
    """一帧内批量匹配类别全部图标 → 逐命中悬停复核属性。

    icons/names：候选图标与对应物品名（悬停读提示名的关键词，同图异名
    条目共用一个图标）。同一格附近多个模板命中只悬停一次。悬停前先用
    同帧物品目录高置信识别非候选类别已登记物品（如修罗玉/夜叉石格），
    识别分数更高者直接跳过悬停（2026-11-30：蓝田玉裁角标模板 0.933
    弱命中这两类格，逐格悬停 40s 空耗）。返回 (found, 命中名称)。

    verify：命中复核回调 (win, pt, 候选名) → bool；None 用属性行复核
    （_attr_verify，类别型属性给与）。等级类别给与/具名属性/诊断页按
    需求传入各自复核（_level_verify 等）。
    """
    if img is None:
        return False, ""
    bgr = game_map.bgr_frame(img)
    hits = []
    for icon in icons:
        threshold = item_catalog.threshold_for_icon(icon) \
            or CATEGORY_BAG_THRESHOLD
        # 整格截图模板（full_cell，如自动录入的 item_bag_*.png）按中心
        # 图标区匹配，裁剪参数统一由物品目录判定（icon_match_crop）：
        # 2026-12-05 实机五溪散整格模板未裁时在当前格 <0.6 完全不命中
        # （整格底色/角标随格子渲染变化），裁中心区 0.996。
        crop = item_catalog.icon_match_crop(icon)
        for score, x, y in game_map.match_frame_all(
                bgr, icon, threshold=threshold, region=region, crop=crop):
            hits.append((float(score), int(x), int(y), icon))
    if not hits:
        return False, ""
    cover = give_flow.bag_cover_points(bgr, family, set(names.values()),
                                       region=region)
    hits.sort(key=lambda h: h[0], reverse=True)
    seen_pts = []
    skipped = 0
    for score, x, y, icon in hits:
        if any(abs(x - px) <= CATEGORY_BAG_DEDUPE
               and abs(y - py) <= CATEGORY_BAG_DEDUPE
               for px, py in seen_pts):
            continue
        seen_pts.append((x, y))
        if cover and _category_covered(x, y, score, cover):
            skipped += 1
            continue
        if verify is not None:
            ok = verify(win, (x, y), names[icon])
        else:
            ok = _attr_verify(win, (x, y), names[icon], low, high, tag,
                              category=family)
        if ok:
            return True, names[icon]
    if skipped:
        log(f"{tag}背包类别扫描跳过 {skipped} 格已登记非目标物品"
            f"（不悬停）", "INFO")
    return False, ""


def _scan_category_slots(win, entries, low, high, tag, family=None,
                         verify=None):
    """背包逐储物格扫描类别图标（从第 1 格起固定顺序，每格只扫一次）。

    与 bag.find_item_with_slots / _scan_lines_slots 同一策略：不单独
    预扫「当前显示的格」，按页签从第 1 格起逐格点击后再扫——面板
    记住上次用过的储物格，预扫再点回该格会让同一格悬停复核两遍。
    与 bag.find_item_with_slots 同一储物格切换节奏（35px 步长），覆盖
    该角色的全部储物格（4 格或 5 格，见 bag.storage_slot_offsets）——
    只扫 4 格会漏掉伍格（2026-11-30 实机：属性13炼妖石在伍格，预检
    空跑一趟庭院）。定位储物格按钮前先清悬停提示框：提示框会盖住
    储物格列，box_one_close 0.825→0.65 定位失败（实机 16:27 预检
    只扫当前格就放弃）。定位不到储物格按钮时只扫当前显示的格子。
    切格前复检带储物格列的面板在前台，绝不对未知窗口盲点。
    返回 (found, 过程描述)。

    family：候选族（类别型给与传类别名；具名物品传其所属类别），用于
    同帧目录排除；None 取首个条目的类别。verify 见 _scan_category_frame。
    """
    family = (entries[0].category if entries else "") \
        if family is None else family
    names = {}
    for entry in entries:
        names.setdefault(entry.icon, entry.name)
    icons = list(names)
    region = _bag_grid_region(bag.find_bag_box(win))
    give_flow.park_cursor(win)  # 清掉上一次悬停残留的提示框
    box = bag.find_box_one_close(win)
    if box is None:
        img = win.capture(force_activate=False)
        found, hit = _scan_category_frame(win, img, icons, names, region,
                                          low, high, tag, family,
                                          verify=verify)
        if found:
            return True, f"当前储物格「{hit}」"
        return False, "未找到储物格切换按钮（只扫当前储物格）"
    offsets = bag.storage_slot_offsets(win, box)
    for i, offset in enumerate(offsets):
        give_flow.park_cursor(win)
        if not bag.is_slot_panel_open(win):
            return False, (f"背包面板不在前台（第 {i + 1} 格前检测丢失，"
                           f"可能被遮挡），中止储物格切换")
        human_click(win, box.x, box.y + offset)
        time.sleep(0.1)
        img = win.capture(force_activate=False)
        found, hit = _scan_category_frame(win, img, icons, names, region,
                                          low, high, tag, family,
                                          verify=verify)
        if found:
            return True, f"储物格 {i + 1}「{hit}」"
    return False, f"切换 {len(offsets)} 个储物格后仍未找到"


def bag_has_category_item(win, category, low, high, prefix=TAG):
    """类别型属性给与：背包里是否已有属性达标的同类物品（用户 2026-11-30）。

    300环「属性13的炼妖石」/「9-12属性的炼妖石」接到时先查背包、缺物
    才去庭院打造。类别下所有已登记物品都是候选——attr_value 只是采集
    样本的属性，同一物品实例可能是 +8/+9/+10/+13；聚灵台打造款名称带
    「属性N的」前缀且无抗性行。检索走 _scan_category_slots（每储物格
    一帧批量匹配类别全部图标，命中后悬停复核，见 _attr_verify）。
    返回 (found, info)：True=已有；False=没有；None=无法判定（类别无
    登记图标/开包失败），调用方按需要打造继续。打开背包后无论结果都
    关闭，防面板残留挡住后续任务链接点击。
    """
    tag = prefix or TAG
    entries = [e for e in item_catalog.find_by_category(category) if e.icon]
    if not entries:
        return None, f"类别「{category}」未登记图标模板，跳过背包检查"
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"
    possible = {e.name for e in entries}
    try:
        found, desc = _scan_category_slots(win, entries, low, high, tag)
        if not found:
            # 周易/聚灵台打造款可能不在已登记图标模板里（如周易灵力打造
            # 「9-12级炼妖石」「属性13炼妖石」，用户 2026-12-24）：图标
            # 路径未命中时按提示框文字行（属性行或打造款名称）全格悬停兜底。
            f2, hit, _tried, _skipped, desc2 = _scan_lines_slots(
                win, lambda lines: _lines_attr_hit(lines, low, high),
                possible, tag)
            if f2:
                found, desc = True, f"悬停读到「{hit}」（{desc2}）"
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    req = f"属性{low}" if low == high else f"属性{low}-{high}"
    if found:
        return True, f"背包已有{req}的{category}（{desc}）"
    return False, f"背包未找到{req}的{category}（{desc}）"


# ---- 300环物品诊断：背包扫描（用户 2026-11-30）----
# 诊断页六类物品需求（属性13的炼妖石 / 9-12属性的炼妖石 / 属性13的
# 忆梦符 / 1级或2级宝宝装备 / 超级变身卡 / 珍兽丹）的背包识别。链路与
# 打造前背包预检一致（开背包 → 逐储物格 → 物品目录图标批量定位 →
# 悬停提示框复核），只识别、不打造、不给与。属性炼妖石复用
# bag_has_category_item；其余五类见下。

def bag_has_named_attr(win, name, low, high, prefix=TAG):
    """属性类具名物品（「属性13的忆梦符」）：背包同名条目逐格扫描。

    与 bag_has_item 的差别：同名物品可能有多款图标（忆梦符两款），取
    find_all_by_name 的全部条目批量定位；属性复核同 _attr_verify（普通
    款提示框抗性行落在区间，或打造款名称「属性N的」前缀达标）。只识别
    不打造/不给与（诊断页复用）。返回 (found, info)。
    """
    tag = prefix or TAG
    entries = [e for e in item_catalog.find_all_by_name(name) if e.icon]
    if not entries:
        return None, f"物品「{name}」未登记图标模板，跳过背包检查"
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"
    family = next((e.category for e in entries if e.category), "")

    def verify(w, pt, item_name):
        # 具名候选只按物品名读提示行（不并入类别关键词：同族的其它
        # 炼妖石打造款「属性13的炼妖石」不能当成忆梦符报已有）
        return _attr_verify(w, pt, item_name, low, high, tag)

    try:
        found, desc = _scan_category_slots(win, entries, low, high, tag,
                                           family=family, verify=verify)
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    req = f"属性{low}" if low == high else f"属性{low}-{high}"
    if found:
        return True, f"背包已有{req}的{name}（{desc}）"
    return False, f"背包未找到{req}的{name}（{desc}）"


def bag_has_category_level(win, category, low, high, prefix=TAG):
    """等级类别型给与（宝宝装备 1级或2级）：背包类别成员逐格扫描。

    类别下全部已登记图标取候选（登记 attr_value 只是采集样本等级，
    不能用来缩小候选），命中后悬停读提示框「等级：N级」行复核区间。
    只识别不打造/不给与（诊断页复用）。返回 (found, info)。
    """
    tag = prefix or TAG
    entries = [e for e in item_catalog.find_by_category(category) if e.icon]
    if not entries:
        return None, f"类别「{category}」未登记图标模板，跳过背包检查"
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"

    def verify(w, pt, item_name):
        return _level_verify(w, pt, item_name, low, high, tag,
                             category=category)

    possible = {e.name for e in entries}
    try:
        found, desc = _scan_category_slots(win, entries, low, high, tag,
                                           family=category, verify=verify)
        if not found:
            # 灵力打造款「一级孩子装备」/未登记普通款（用户 2026-12-24：
            # 木剑等「等级：N级」）：图标模板未命中时按提示框文字行兜底。
            f2, hit, _tried, _skipped, desc2 = _scan_lines_slots(
                win, lambda lines: _lines_level_hit(lines, low, high, category),
                possible, tag)
            if f2:
                found, desc = True, f"悬停读到「{hit}」（{desc2}）"
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    req = f"{low}" if low == high else f"{low}-{high}"
    if found:
        return True, f"背包已有{req}级{category}（{desc}）"
    return False, f"背包未找到{req}级{category}（{desc}）"


def bag_has_level(win, low, high, prefix=TAG):
    """背包是否有等级达标的装备（「11~14级装备」等未登记类别）。

    图标模板未覆盖的等级类别（普通装备各等级/周易灵力打造款「11级
    装备」名称自带等级，用户 2026-12-24）：先按物品目录模板排除已
    登记的非人物装备格（材料/消耗品/炼妖石/宝宝装备等必不是 11~14
    级人物装备，2026-12-31 用户：已录入的模板不该再逐格检查），再对
    其余格悬停读提示框文字行，按「等级：N级」/【等级】N级/打造款名称
    等级判定区间。已登记的人物装备（夜魔斗篷/神行靴/水晶珠链等）保留
    悬停复核等级。只识别不打造/不给与。返回 (found, info)。
    """
    tag = prefix or TAG
    possible = {e.name for e in item_catalog.ITEMS.values()
                if e.category == "人物装备"}
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"
    try:
        found, hit, tried, skipped, desc = _scan_lines_slots(
            win, lambda lines: _lines_level_hit(lines, low, high),
            possible, tag, baby_cover=True)
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    req = f"{low}" if low == high else f"{low}-{high}"
    if found:
        return True, f"背包已有{req}级装备（{desc}「{hit}」）"
    read = "、".join(dict.fromkeys(tried))
    if len(read) > 120:
        read = read[:120] + "…"
    detail = f"，读到 {read}" if read else ""
    return False, (f"背包未找到{req}级装备（{desc}，跳过 {skipped} 格"
                   f"{detail}）")


def bag_has_registered(win, name, prefix=TAG):
    """已登记单个物品（如珍兽丹）：背包图标定位 + 悬停名复核。

    与 bag_has_item 的差别：不要求 craftable（珍兽丹等普通物品也要能
    查）；图标命中后必须悬停读到含规范名的提示行才算找到（数量角标
    模板阈值放宽到 0.69 后防误命中）。只识别不打造/不给与（诊断页
    复用）。返回 (found, info)。
    """
    tag = prefix or TAG
    entries = [e for e in item_catalog.find_all_by_name(name) if e.icon]
    if not entries:
        return None, f"物品「{name}」未登记图标模板，跳过背包检查"
    entry = entries[0]
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"

    def accept(match):
        pt = (int(getattr(match, "x", 0)), int(getattr(match, "y", 0)))
        seen, _attr = give_flow.read_tooltip(
            win, pt, entry.name, min_right=0, max_dy=BAG_TOOLTIP_MAX_DY)
        give_flow.park_cursor(win)
        if seen:
            log(f"{tag}背包悬停读到「{seen}」", "INFO")
        return seen is not None and entry.name in seen

    try:
        hit, desc = bag.find_item_with_slots(win, entry.icon, entry.name,
                                             accept=accept)
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    if hit is not None:
        return True, f"背包已有「{entry.name}」（{desc}）"
    return False, f"背包未找到「{entry.name}」（{desc}）"


def _near_cover_point(pt, cover, tol=give_flow.CATALOG_CELL_TOLERANCE):
    """格中心是否被同帧已登记物品命中点覆盖（附近即跳过悬停）。"""
    return any(abs(pt[0] - x) <= tol and abs(pt[1] - y) <= tol
               for _s, x, y in cover)


def _scan_lines_slot(win, img, accept_lines, possible_names, tag,
                     baby_cover=False):
    """当前储物格全格悬停：提示框全部行交给 accept_lines 判定。

    空格与同帧已登记非同类物品的格子跳过悬停（物品目录模板批量排除，
    possible_names 为名称仍可能满足目标的已登记物品，不作排除证据）；
    baby_cover=True 允许宝宝装备模板也作排除证据（目标确定不是宝宝装备
    时用，见 bag_cover_points）。未登记物品的格子逐一悬停读提示框全部
    行。返回 (found, 命中行, 读到行列表, 跳过格数)。
    """
    anchor = bag.find_bag_box(win)
    if anchor is None:
        log(f"{tag}背包面板锚点 bag_box 未命中，跳过本格扫描", "WARN")
        return False, "", [], 0
    bgr = game_map.bgr_frame(img)
    cover = give_flow.bag_cover_points(
        bgr, "", possible_names, region=_bag_grid_region(anchor),
        baby_cover=baby_cover)
    empty = set(bag.bag_empty_cells(img, anchor))
    tried, skipped = [], 0
    for pt in bag.bag_grid_points(anchor):
        if pt in empty or _near_cover_point(pt, cover):
            skipped += 1
            continue
        lines = give_flow.read_tooltip_lines(
            win, pt, min_right=0, max_dy=BAG_TOOLTIP_MAX_DY)
        if not lines:
            continue
        tried.extend(lines)
        hit = accept_lines(lines)
        if hit:
            return True, hit, tried, skipped
    return False, "", tried, skipped


def _scan_lines_slots(win, accept_lines, possible_names, tag,
                      baby_cover=False):
    """背包逐储物格全格悬停扫描（按页签切换，扫过的格不重复）。

    与 _scan_category_slots 同一储物格切换节奏：从第 1 格页签起按
    storage_slot_offsets 逐格点击再扫（不单独扫当前格，避免同一格
    悬停两遍）；定位不到储物格按钮时只扫当前显示的格子。返回
    (found, 命中行, 读到行列表, 跳过格数, 过程描述)。
    """
    give_flow.park_cursor(win)  # 清残留提示框，防盖住储物格列
    box = bag.find_box_one_close(win)
    if box is None:
        img = win.capture(force_activate=False)
        if img is None:
            return False, "", [], 0, "截帧失败"
        found, hit, tried, skipped = _scan_lines_slot(
            win, img, accept_lines, possible_names, tag,
            baby_cover=baby_cover)
        return found, hit, tried, skipped, "当前储物格"
    offsets = bag.storage_slot_offsets(win, box)
    tried, skipped = [], 0
    for i, offset in enumerate(offsets):
        give_flow.park_cursor(win)
        if not bag.is_slot_panel_open(win):
            return (False, "", tried, skipped,
                    f"背包面板不在前台（第 {i + 1} 格前检测丢失，"
                    f"可能被遮挡），中止储物格切换")
        human_click(win, box.x, box.y + offset)
        time.sleep(0.1)
        img = win.capture(force_activate=False)
        if img is None:
            continue
        found, hit, slot_tried, slot_skipped = _scan_lines_slot(
            win, img, accept_lines, possible_names, tag,
            baby_cover=baby_cover)
        tried.extend(slot_tried)
        skipped += slot_skipped
        if found:
            return True, hit, tried, skipped, f"储物格 {i + 1}"
    return False, "", tried, skipped, f"已扫 {len(offsets)} 个储物格"


def _pattern_lines_accept(pattern):
    """提示框行匹配正则 → accept_lines（返回命中行 / None）。"""
    def accept(lines):
        return next((text for text in lines if pattern.search(text)), None)
    return accept


def _scan_alias_slot(win, img, pattern, possible_names, tag):
    """兼容旧调用：当前储物格悬停匹配别名正则。"""
    return _scan_lines_slot(win, img, _pattern_lines_accept(pattern),
                            possible_names, tag)


def _scan_alias_slots(win, pattern, possible_names, tag):
    """兼容旧调用：逐储物格悬停匹配别名正则。"""
    return _scan_lines_slots(win, _pattern_lines_accept(pattern),
                             possible_names, tag)


def bag_has_alias(win, task_name, prefix=TAG):
    """任务文案类名别名（「超级变身卡」）：背包全格悬停匹配提示框。

    实际物品名是「稀有xx变身卡」/「稀有xx属性卡」（2026-11-29 用户
    口径），物品目录没有这个名称，只能逐格悬停读提示框全部行、任意
    行命中 TASK_ALIAS_PATTERNS 正则即找到。同帧先用物品目录认出已
    登记物品：名称明确不可能是同类卡的（「海蓝石」）与空格跳过悬停
    （用户 2026-11-30 名称必要条件）。只识别不给与（诊断页复用）。
    返回 (found, info)。
    """
    tag = prefix or TAG
    pattern = item_catalog.alias_hover_pattern(task_name)
    if pattern is None:
        return None, f"「{task_name}」未配置类名别名规则（TASK_ALIAS_PATTERNS）"
    possible = {e.name for e in item_catalog.ITEMS.values()
                if item_catalog.alias_catalog_possible(task_name, e.name)}
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"
    try:
        found, hit, tried, skipped, desc = _scan_alias_slots(
            win, pattern, possible, tag)
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    if found:
        return True, f"背包找到类名「{task_name}」的物品：{hit}（{desc}）"
    read = "、".join(dict.fromkeys(tried))
    if len(read) > 120:
        read = read[:120] + "…"
    detail = f"，读到 {read}" if read else ""
    return False, (f"背包未找到类名「{task_name}」的物品"
                   f"（{desc}，跳过 {skipped} 格{detail}）")


# ---- 三级不可培养配饰背包预检（图标模板优先，2026-12-30）----
ACCESSORY_TASK_NAME = "三级不可培养配饰"


def _accessory_icon_entries():
    """三级不可培养配饰的已登记图标条目（普通款盒子 + 灵力打造款）。

    2026-12-24 实机：普通款「三级佩饰盒子」(sanjipeishihezi) 与周易灵力
    打造款「不可培养配饰3」(item_bag_ef71c7ec，自动录入) 图标模板不同；
    两款名称都命中类名别名正则（TASK_ALIAS_PATTERNS）。
    """
    pat = item_catalog.alias_hover_pattern(ACCESSORY_TASK_NAME)
    if pat is None:
        return []
    return [e for e in item_catalog.ITEMS.values()
            if e.icon and any(pat.search(nm or "")
                              for nm in item_catalog.entry_names(e))]


def bag_has_accessory(win, prefix=TAG):
    """三级不可培养配饰背包预检：图标模板优先，类名全格悬停兜底。

    2026-12-24 起预检曾直接走类名全格悬停（普通款「三级佩饰盒子」与
    周易灵力打造款「不可培养配饰3」图标模板不同）；现两款都已登记
    图标模板（2026-12-30 用户指出有模板不该再逐格检查其它物品）→
    先按模板批量定位候选格、悬停读提示框按别名正则复核；模板全未命中
    才退回类名全格悬停兜底（尚未录入模板的打造款形态，如庭院打造款）。
    返回 (found, info)，打开背包后无论结果都关闭。
    """
    tag = prefix or TAG
    name = ACCESSORY_TASK_NAME
    pattern = item_catalog.alias_hover_pattern(name)
    if pattern is None:
        return None, f"「{name}」未配置类名别名规则（TASK_ALIAS_PATTERNS）"
    entries = _accessory_icon_entries()
    possible = {e.name for e in item_catalog.ITEMS.values()
                if item_catalog.alias_catalog_possible(name, e.name)}
    ok, info = bag.open_bag(win)
    if not ok:
        return None, f"打开背包失败：{info}"
    tried, skipped = [], 0
    try:
        if entries:
            def _verify(w, pt, _icon_name):
                lines = give_flow.read_tooltip_lines(
                    w, pt, min_right=0, max_dy=BAG_TOOLTIP_MAX_DY)
                give_flow.park_cursor(w)
                return any(pattern.search(t or "") for t in lines)

            found, icon_desc = _scan_category_slots(
                win, entries, 0, 0, tag, family="", verify=_verify)
            if found:
                return True, f"背包已有「{name}」物品（{icon_desc}）"
        found, hit, tried, skipped, desc = _scan_alias_slots(
            win, pattern, possible, tag)
    finally:
        closed, cinfo = bag.close_bag(win)
        if not closed:
            log(f"{tag}关闭背包失败：{cinfo}", "WARN")
    if found:
        return True, f"背包找到类名「{name}」的物品：{hit}（{desc}）"
    read = "、".join(dict.fromkeys(tried))
    if len(read) > 120:
        read = read[:120] + "…"
    detail = f"，读到 {read}" if read else ""
    return False, (f"背包未找到类名「{name}」的物品"
                   f"（{desc}，跳过 {skipped} 格{detail}）")


def craft_item(win, item_name="", prefix=TAG):
    """完整庭院打造流程：长安管家 → 庭院聚灵台 → 打造 → 确认 → 等完成。

    item_name 仅用于日志/确认框文案核对（面板光圈不按名称选，用户
    2026-11-27：可能有多个，任选其一）。
    返回 (ok, info)。失败时尽量用 Esc 关闭残留对话框/面板，避免挡住
    后续跟踪点击。

    打造是已知合法长流程（跑图 + 20~90s 等进度标志）：全程暂停 follow
    外循环单轮耗时看门狗，避免被误报成同步窗口调用阻塞/窗口无响应
    （2026-12-06 用户规则：打造不计入单轮耗时）。
    """
    tag = prefix or TAG
    # 预计所需灵气（2026-12-30 实机面板清单：ItemDef.craft_cost / 面板
    # 泛用槽；实际以点选光圈物品后「所需灵气」读数与储存量校验为准）
    est_cost = item_catalog.courtyard_craft_cost(item_name)
    cost_note = f"（预计所需灵气 {est_cost}）" if est_cost else ""
    log(f"{tag}开始庭院打造{item_name and f'「{item_name}」' or ''}{cost_note}",
        "SYS")
    success = False  # 仅流程成功时置位（阶段 ok 会被后续步骤覆盖）
    follow.pause_round_timer()
    try:
        # 残留任务栏（Alt+Q）会盖住屏幕中央：管家/聚灵台/打造面板模板
        # 与选项点击都会落空（300环环数刷新与对话撞车后可能未关掉）
        task_panel.close_residual_panel(win, tag)
        pos = game_map.read_map_position(win)
        if pos is not None and COURTYARD_MAP_KEYWORD in pos[0]:
            log(f"{tag}已在{pos[0]}，直接前往聚灵台", "SYS")
        else:
            ok, info, pos = _enter_courtyard(win)
            if not ok:
                return False, info
        ok, info = _move_to_juling(win, pos)
        if not ok:
            return False, f"走到聚灵台失败：{info}"
        # 找聚灵台模板前确保地图已关闭（2026-12-23 实机残留小地图盖住
        # 聚灵台，模板匹配 0.95→0.90 甚至找不到）：右上区小地图模板命中
        # 即确认在场，trusted 关闭（跳过结构校验，兜底庭院窗口布局差异/
        # 渲染延迟）；小地图未开时清掉残留世界地图。
        if game_map.is_mini_map_open(win):
            game_map.close_maps(win, quiet=True, trusted_mini=True)
        else:
            game_map.close_world_map(win, quiet=True)
        ok, frame = _click_juling(win)
        if not ok:
            return False, frame
        items, img_np = frame
        storage = _log_spirit_info(items)
        if not claim_flow.click_claim_option(
                win, items, img_np, needles=JULING_OPTION_NEEDLES, prefix=tag):
            return False, f"点击「{JULING_OPTION}」失败"
        kind, pt = _wait_panel_or_done(win)
        if kind == "already":
            log(f"{tag}游戏提示已打造过所需任务品，跳过打造", "SYS")
            _close_residual_ui(win)  # 聚灵台对话框若仍在场则关闭
            success = True
            return True, "所需任务品已打造过（无需重复打造）"
        if kind != "panel" or pt is None:
            return False, f"{PANEL_WAIT_TIMEOUT:.0f}s 内未出现打造面板"
        img = win.capture(force_activate=False)
        if img is None:
            return False, "打造面板未找到/未选中光圈物品"
        sel_ok, sel_err = _select_craft_item(
            win, game_map.bgr_frame(img), pt, storage=storage)
        if not sel_ok:
            return False, sel_err or "打造面板未找到/未选中光圈物品"
        human_click(win, pt[0], pt[1])
        log(f"{tag}已点击「打造」@{pt}", "SYS")
        confirm = _wait_confirm_dialog(win)
        if confirm is None:
            return False, "未出现「确定要用灵气打造」二次确认框"
        cx, cy, ctext = confirm
        log(f"{tag}二次确认：{ctext[:40]}", "SYS")
        human_click(win, cx, cy)
        ok_prog, pinfo = _wait_progress_done(win)
        if not ok_prog:
            return False, pinfo
        _close_panel_if_open(win)  # 打造完成后面板可能仍开着，挡住后续点击
        success = True
        return True, pinfo
    finally:
        try:
            if not success:
                # 失败清理：面板/对话框残留会挡住 follow 的任务链接点击
                try:
                    _close_residual_ui(win)
                except Exception:  # noqa: BLE001 —— 收尾不得掩盖原始失败
                    pass
        finally:
            follow.resume_round_timer()
