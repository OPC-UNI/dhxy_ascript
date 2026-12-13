"""名望·种族判定（人物属性面板条带 OCR + 每角色每天缓存）。"""
import time

import cv2

from ascript.windows.hardware.keyboard import Keyboard

from ...core.app_utils import log, human_click, norm_text
from ...core import app_utils
from ...device import map as game_map
from ...device.map import bgr_frame as _bgr_frame
from ...device.battle import is_in_battle
from ...device.dialog_common import close_scene_panels

# ---- 种族判定（人物属性面板） ----
ATTR_PANEL_BTN_POS = (1230, 95)        # 打开人物属性面板的按钮（用户标定）
RENWUSHUXING_ICON = "renwushuxing.png"  # 人物属性竖排标题牌（用户素材 16.png，32x178）
ATTR_TEMPLATE_THRESHOLD = 0.8          # 标题牌匹配阈值（静态面板，实测待校准）
ATTR_BTN_EXCLUDE_PX = 80               # 打开按钮区域排除半径（标题牌与按钮同图形的误匹配防护）
ATTR_OPEN_TIMEOUT = 5.0                # 点击按钮后等待面板打开的时限（秒）
ATTR_CLOSE_TIMEOUT = 2.0               # 每种关闭方式后等待面板消失的时限（秒）
RACE_STRIP_WIDTH = 120                 # 标题牌右侧种族名称区宽度（用户规则）
RACE_STRIP_Y_PAD = 20                  # 条带上下扩边（角色列表可能高于标题牌）
RACE_OCR_MIN_SCORE = 0.55              # 区域 OCR 行置信度下限（同各任务模块）
RACE_MAX_ATTEMPTS = 2                  # 种族判定失败（面板/OCR 瞬态）重试次数
# 种族关键词（文案内出现任一词即计一票）：魔族角色列表含「男魔角色/女魔
# 角色/逆天魔/混天魔/绝影魔」等；仙族列表含「女仙角色/精灵仙/霓裳仙」等。
# 条带内同时出现两族字样（OCR 噪声/界面混排）视为无法判定。
# 2026-11-10 实机：条带 OCR 实际读到的是角色自身信息（如「逆天魔魔」+
# 等级/气血），角色名即图3/图4 列表中的一项。人、魔、仙、鬼四族完整
# 角色名单均收录（用户 2026-12-07 提供）：男人 猛壮士/逍遥生/剑侠客/
# 飞剑侠/纯阳子/神秀生，女人 俏千金/英女侠/飞燕女/燕山雪/红拂女/玲珑女
# ——人族**不收录单字「人」**（魔族角色「狐美人」含「人」，会误计人族
# 票造成平票）；男魔 夺命妖/虎头怪/巨魔王/逆天魔/
# 混天魔/绝影魔，女魔 骨精灵/狐美人/小蛮妖/媚灵狐/九尾狐/霜月灵——部分
# 角色名不含「魔」。仙族部分角色名不含「仙」
# （神天兵/龙战将/紫微神/青阳使/武尊神/舞天姬/玄天姬/云中君），**必须
# 按角色名单补关键词**，否则仙族账号读不出种族（2026-11-10 用户新增
# 仙族时确认；2026-12-07 用户提供完整列表）：男仙 智圣仙/神天兵/龙战将/
# 武尊神/紫微神/青阳使，女仙 玄剑娥/精灵仙/舞天姬/玄天姬/霓裳仙/云中君。
# 2026-12-07 实机（鬼族账号「猎魂引鬼」）：条带 OCR 文案
# ['猎魂引鬼','等级飞升200级','气血6511636']——角色名「猎魂引」后带
# 种族字「鬼」（与「逆天魔魔」「紫微神仙」同构），故鬼族以「鬼」判定；
# 角色名本身也全部收录（用户 2026-12-07 提供鬼族角色列表：女鬼
# 墨衣行/幽梦影/夜溪灵/镜花影，男鬼 无涯子/祭剑魂/猎魂引/南冠客），
# 防止某帧种族字未被读出。
RACE_KEYWORDS = {
    # 人族无单字兜底（「狐美人」等魔族角色含「人」，见上方说明）
    "人族": ("人族", "猛壮士", "逍遥生", "剑侠客", "飞剑侠", "纯阳子",
             "神秀生", "俏千金", "英女侠", "飞燕女", "燕山雪", "红拂女",
             "玲珑女"),
    "魔族": ("魔", "夺命妖", "虎头怪", "巨魔王", "逆天魔", "混天魔",
             "绝影魔", "骨精灵", "狐美人", "小蛮妖", "媚灵狐", "九尾狐",
             "霜月灵"),
    "仙族": ("仙", "智圣仙", "神天兵", "龙战将", "武尊神", "紫微神",
             "青阳使", "玄剑娥", "精灵仙", "舞天姬", "玄天姬", "霓裳仙",
             "云中君"),
    "鬼族": ("鬼", "墨衣行", "幽梦影", "夜溪灵", "镜花影",
             "无涯子", "祭剑魂", "猎魂引", "南冠客"),
}
# 种族判定缓存（角色维度持久化，**每天一次**）：同一天内跨轮次/跨启动
# 复用、不再重复打开人物属性面板（2026-11-10 用户反馈：完成一轮后返回
# 领取前又重判种族）；角色可能转种族，跨天自动重判（用户 2026-11-10
# 规则）。诊断页重判成功会覆盖当天缓存，可作手动刷新。
RACE_CACHE_KEY = "mingwang_race"



def _find_attr_rect(bgr):
    """定位人物属性标题牌，返回匹配框 (l, t, r, b)；未命中返回 None。

    标题牌与右上打开按钮可能是同图形：优先取按钮区域（
    ATTR_PANEL_BTN_POS ± ATTR_BTN_EXCLUDE_PX）之外的候选，避免面板
    未打开时把按钮当标题牌（接着按「右侧 120px」会读到窗口边缘）；
    全部候选都在按钮区域时才退回最高分候选。
    """
    size = game_map.template_size(RENWUSHUXING_ICON)
    if size is None:
        return None
    w, h = size
    matches = game_map.match_frame_all(bgr, RENWUSHUXING_ICON,
                                       threshold=ATTR_TEMPLATE_THRESHOLD)
    if not matches:
        return None
    chosen = None
    for _score, cx, cy in matches:  # 按分数降序
        if (abs(cx - ATTR_PANEL_BTN_POS[0]) <= ATTR_BTN_EXCLUDE_PX
                and abs(cy - ATTR_PANEL_BTN_POS[1]) <= ATTR_BTN_EXCLUDE_PX):
            continue
        chosen = (cx, cy)
        break
    if chosen is None:
        chosen = (matches[0][1], matches[0][2])
    cx, cy = int(chosen[0]), int(chosen[1])
    l, t = cx - w // 2, cy - h // 2
    return l, t, l + w, t + h


def _attr_panel_rect(win):
    """当前帧匹配人物属性标题牌，返回匹配框或 None（同时返回帧/BGR）。"""
    img = win.capture(force_activate=False)
    if img is None:
        return None, None, None
    bgr = _bgr_frame(img)
    return _find_attr_rect(bgr), img, bgr


def _wait_attr_panel(win, timeout=ATTR_OPEN_TIMEOUT):
    """确保人物属性面板打开，返回标题牌匹配框；失败返回 None。

    面板可能已打开（上轮残留）——先查一帧，未命中才点击按钮（避免
    切换式按钮把已打开的面板关掉）。
    """
    rect, _img, _bgr = _attr_panel_rect(win)
    if rect is not None:
        log("[名望] 人物属性面板已打开，跳过按钮点击", "INFO")
        return rect
    human_click(win, ATTR_PANEL_BTN_POS[0], ATTR_PANEL_BTN_POS[1])
    log(f"[名望] 已点击 {ATTR_PANEL_BTN_POS} 打开人物属性面板", "SYS")
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.5)
        rect, _img, _bgr = _attr_panel_rect(win)
        if rect is not None:
            return rect
    return None


def _press_esc(win):
    """Esc 关闭面板兜底：静默模式走消息投递，物理模式仅前台可发键。"""
    if app_utils.silent_mode_on():
        from ...device import silent_click  # 延迟导入（避免模块级循环）
        return silent_click.send_silent_hotkey(win, (), "esc") is not None
    if app_utils.keyboard_ok(win):
        Keyboard.key("esc")
        return True
    return False


def _close_attr_panel(win, rect=None):
    """关闭人物属性面板（三级兜底）：右键标题牌 → 再点按钮 → Esc。

    rect 省略时先定位面板；面板不存在视为已关闭。每次动作前重截一帧
    复核（防面板已自动关闭时右键落到游戏世界），每级动作后轮询标题牌
    消失。返回 (是否关闭, 描述)。关闭方式为首次实现的三级兜底
    （用户未指定），真机跑通后按实际生效的一级收敛。
    """
    fresh, _img, _bgr = _attr_panel_rect(win)
    if fresh is not None:
        rect = fresh
    elif rect is not None:
        return True, "人物属性面板已关闭"
    else:
        return True, "人物属性面板未打开"
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    log(f"[名望] 关闭人物属性面板：右键标题牌 @({cx},{cy})", "INFO")
    human_click(win, cx, cy, button="secondary")
    for attempt in range(3):
        if attempt == 1:
            log(f"[名望] 面板仍在，再次点击 {ATTR_PANEL_BTN_POS} 关闭", "WARN")
            human_click(win, ATTR_PANEL_BTN_POS[0], ATTR_PANEL_BTN_POS[1])
        elif attempt == 2:
            log("[名望] 面板仍在，Esc 兜底关闭", "WARN")
            if not _press_esc(win):
                break
        deadline = time.time() + ATTR_CLOSE_TIMEOUT
        while time.time() < deadline:
            rect, _img, _bgr = _attr_panel_rect(win)
            if rect is None:
                return True, "人物属性面板已关闭"
            time.sleep(0.4)
    return False, "人物属性面板关闭失败（右键/按钮/Esc 均未生效）"


def _race_strip_rect(rect, img_size):
    """种族名称 OCR 条带：标题牌右侧 120px、上下各扩 RACE_STRIP_Y_PAD。"""
    l, t, r, b = rect
    w, h = img_size
    return (max(0, r), max(0, t - RACE_STRIP_Y_PAD),
            min(w, r + RACE_STRIP_WIDTH), min(h, b + RACE_STRIP_Y_PAD))


def _race_from_items(items, min_score=RACE_OCR_MIN_SCORE):
    """按 OCR 文案判定种族，返回 (种族或 None, 票数字典, 有效文案行)。

    每行文案命中该族任一关键词即计一票（仙族含角色名 武尊神/云中君/
    玄剑娥——这些名字不含「仙」字）；取票多者。两边同票（含 0 票）
    视为无法判定。其他种族（龙族/神巫）不在此表内（后续 TODO）。
    """
    counts = {race: 0 for race in RACE_KEYWORDS}
    lines = []
    for txt, _rect, score in items:
        if score < min_score:
            continue
        text = norm_text(txt)
        if not text:
            continue
        lines.append(text)
        for race, keywords in RACE_KEYWORDS.items():
            if any(kw in text for kw in keywords):
                counts[race] += 1
    best = max(counts, key=counts.get)
    top = counts[best]
    if top <= 0:
        return None, counts, lines
    if sum(1 for c in counts.values() if c == top) > 1:
        return None, counts, lines  # 两族同票：界面混排/噪声，不判定
    return best, counts, lines


def _ocr_race_strip(img, strip):
    """OCR 种族条带，返回 (种族或 None, 票数, 文案行, 描述)。

    先区域快引擎（原尺寸检测）；未判定出种族时 2x 放大走全帧引擎兜底
    （小块 2x 裁剪依赖 'min'/736 的放大检出小字，同修罗任务块规则；
    本路径只取文案、不映射坐标）。两路都未判定时文案取并集（去重）
    供调用方日志校准。识别结果不足不再重试，由调用方决定是否重开面板。
    """
    items, _ = game_map.ocr_region(img, strip)
    race, counts, lines = _race_from_items(items)
    if race is not None:
        return race, counts, lines, "区域 OCR"
    try:
        from PIL import Image
        crop = img.crop(strip)
        big = crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS)
        items2, _ = game_map.ocr_image(big)
        race2, counts2, lines2 = _race_from_items(items2)
        if race2 is not None:
            return race2, counts2, lines2, "2x 放大 OCR"
        merged = list(dict.fromkeys(lines + lines2))
        best = counts2 if sum(counts2.values()) > sum(counts.values()) else counts
        return None, best, merged, "区域 OCR + 2x 放大 OCR"
    except Exception as e:  # 放大兜底失败不影响主路径
        return None, counts, lines, f"2x 放大 OCR 失败: {e}"


def detect_race(win):
    """种族判定（打开人物属性面板 → OCR 标题牌右侧条带 → 关闭面板）。

    返回 (种族字符串 或 None, 描述)。判定不出时描述带 OCR 文案（最多
    8 行）供真机校准；面板打开/关闭失败同样返回 None。
    """
    if is_in_battle(win):
        return None, "战斗中，无法打开人物属性面板判定种族"
    # 场景前置：清理残留地图/物品栏（可能遮挡右上按钮或后续寻路）
    close_scene_panels(win, "名望", quiet=True)
    rect = _wait_attr_panel(win)
    if rect is None:
        return None, f"人物属性面板未打开（未找到 {RENWUSHUXING_ICON}）"

    race, counts, lines = None, {r: 0 for r in RACE_KEYWORDS}, []
    try:
        # 面板打开动画/列表渲染可能未完成：最多两轮 OCR（第二轮重截帧）
        for attempt in (1, 2):
            img = win.capture(force_activate=False)
            if img is None:
                continue
            bgr = _bgr_frame(img)
            rect2 = _find_attr_rect(bgr)
            if rect2 is not None:
                rect = rect2
            strip = _race_strip_rect(rect, img.size)
            race, counts, lines, via = _ocr_race_strip(img, strip)
            log(f"[名望] 种族判定第 {attempt} 轮（{via}）条带 {strip}，"
                f"文案 {lines[:8] or '(无)'}", "INFO")
            if race is not None:
                break
            if attempt == 1:
                time.sleep(0.6)  # 等列表渲染完成再重读一帧
    finally:
        closed, cinfo = _close_attr_panel(win, rect)
        if not closed:
            log(f"[名望] {cinfo}", "WARN")
        elif race is not None:
            log(f"[名望] {cinfo}", "INFO")

    votes = " / ".join(f"{r} {counts[r]} 票" for r in RACE_KEYWORDS)
    if race is None:
        return None, (f"种族未识别（{votes}，文案 {lines[:8] or '(无)'}）")
    desc = f"种族 {race}（{votes}）"
    return race, desc


def _load_cached_race(win):
    """读取当天角色种族缓存；无缓存/跨天/脏值返回 None（跨天重判）。"""
    entry = app_utils.char_state_get(RACE_CACHE_KEY, win)
    if not isinstance(entry, dict):
        return None
    if entry.get("date") != time.strftime("%Y-%m-%d"):
        return None
    race = entry.get("race")
    return race if race in RACE_KEYWORDS else None


def _save_cached_race(win, race):
    """写入当天角色种族缓存（合并写；角色可转种族，跨天重判）。"""
    app_utils.char_state_set(
        RACE_CACHE_KEY, win,
        {"date": time.strftime("%Y-%m-%d"), "race": race})


def _detect_race_with_retries(win):
    """种族判定（面板/OCR 瞬态重试）。返回 (种族或 None, 描述)。"""
    info = ""
    for attempt in range(1, RACE_MAX_ATTEMPTS + 1):
        race, info = detect_race(win)
        if race is not None:
            return race, info
        log(f"[名望] 种族判定第 {attempt}/{RACE_MAX_ATTEMPTS} 次失败：{info}",
            "WARN")
        if attempt < RACE_MAX_ATTEMPTS:
            time.sleep(2.0)  # 面板/OCR 瞬态，稍候重判
    return None, info
