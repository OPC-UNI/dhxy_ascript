"""阿三历练任务自动化（历练任务[常规玩法]，参考修罗/抓鬼实现，2026-12-22）。

流程：
0. 任务追踪中已有历练任务（续跑）→ 跳过领取，直接跟踪
1. 领任务：东海渔村 (136,15) 点领取模板（同抓鬼「任务」卷轴
   zhuagui_lingqu.png）→ 对话框点「好了好了，我帮你做事还不成吗，
   求你不要再说了！」→ 结算：
   - 队伍平均等级太高 → 对话框「您队伍的平均等级太高，把这个机会让
     给低等级玩家吧。」→ 点屏关闭，任务终止（需低等级角色）
   - 领取成功 → 对话框「各位且去<地图>的（x，y），找到<目标名>，降服
     超度它吧。」（地图/坐标/目标名可变）→ 解析目的地与目标名并点屏
     关闭对话链 → 校验追踪面板「历练任务[常规玩法]」
2. 寻路：有快捷寻路，校验追踪面板出现后直接点击追踪绿色链接自动寻路
   （follow_task）；到达后等自动触发的开打对话框
3. 对话开打：到达后对话框绿色选项「让你捣蛋，我来收拾你了！」进入战斗
4. 战斗失败（落轮回司/战后任务仍在追踪）→ 队长地图寻路回东海渔村
   领取点直接重新领取（无取消任务流程，同抓鬼/鬼王），非队长转保持
   模式并自动归队
4.5 条状区暂离归队（阿三历练新手任务）：战斗结束后死亡队员不一定回
   轮回司而是留在原地 → 队长视角条状区（580,57 - 938,134）出现「暂离」
   标记（多人暂离=多个）；检测到后检查队伍信息，组号模式切到队员 Tab
   点击同条状区「归队」按钮（可能走过去，有耗时）；战斗结束后与领取
   任务前各检查一次
5. 返程：战斗结束后任务储物格右键回城符返程（模板 lilian_huichengfu.png）
6. 自动巫医：东渔村 (150,9) 巫医（共享 wuyi_flow，参数化地图/坐标）
7. 循环往复；达到次数上限时结束任务进程
"""
import re
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image  # 对话框区域 2x 放大重识别（开打选项 OCR 漏检兜底）

from ..core.app_utils import (human_click, log, move_away, norm_text)
from ..core import app_utils
from ..device import task_tracker
from ..device import map as game_map
from ..device import map_nav
from ..device import team
from ..core import debug_overlay
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device import repair
from ..core.settings import (load_task_counts, load_lilian_settings,
                             load_lilian_shout_switch,
                             load_lilian_shout_text,
                             load_lilian_check_team,
                             load_lilian_auto_create_team,
                             load_lilian_auto_rejoin,
                             load_lilian_auto_kick_away,
                             load_lilian_kick_away_minutes,
                             load_lilian_auto_wuyi,
                             load_lilian_wuyi_interval,
                             load_lilian_auto_repair,
                             load_lilian_repair_interval,
                             load_lilian_tab_group)
from ..workflows.team_flow import TeamFlow
from ..workflows import return_flow
from ..workflows import claim_flow
from ..workflows import wuyi_flow  # 巫医自动医治（地图/坐标参数化）
from ..device import tab_group
from ..device.dialog_common import (DIALOG_FRAME_THRESHOLD,
                            SCREEN_CENTER_POS,
                            _norm_dialog_present,
                            click_first_green_option,
                            dialog_frame_score,
                            green_option_row_present)

# 任务模式与追踪面板标题（2026-12-22 实机：追踪标题「历练任务[常规玩法]」）。
# 匹配串取分类徽标「常规玩法」（同修罗）：避免「历练任务」与 300环
# 「xxxx[江湖历练任务]」子串冲突，且黄色徽标前缀被 OCR 漏读时徽标仍命中。
TASK_MODE = "阿三历练"
TASK_TITLE = "常规玩法"
# has_task 兜底匹配串：标题整行被区域 OCR 漏检时用内容链接行（实机
# 「请速到…附近尝试收服妖怪…」：「尝试收服」稳定且仅历练任务出现）
TASK_FALLBACK_TEXTS = ("尝试收服",)

# ---- 领取任务（东海渔村 136,15 阿三） ----
MAP_NAME = "东海渔村"
LINGQU_ICON = "zhuagui_lingqu.png"   # 用户 2026-12-22 指定同抓鬼领取模板
CLAIM_SPOT = (136, 15)
CLAIM_NEAR_TOLERANCE = 15
WALK_ARRIVE_TOLERANCE = 5
CLAIM_COORD = CLAIM_SPOT
# 小地图固定像素兜底（res/map_nav_affines.json 东海渔村：sx=2.5/sy=-2.5/
# ax=300/ay=650 → 300+2.5*136≈640，650-2.5*15≈613）
DONGHAI_MAP_POS = (640, 613)
CLAIM_DIALOG_OPTION = "好了好了，我帮你做事还不成吗，求你不要再说了！"
CLAIM_OPTION_TAIL = "求你不要再说了"
CLAIM_OPTION_SHORT = "我帮你做事"
CLAIM_OPTION_NEEDLES = (norm_text(CLAIM_DIALOG_OPTION),
                        norm_text(CLAIM_OPTION_TAIL),
                        norm_text(CLAIM_OPTION_SHORT))
CLAIM_OPTION_CACHE_KEY = "lilian_claim_option"
# 领取成功对话框（用户 2026-12-22 原文：「各位且去大唐边境的（476，92），
# 找到悲伤的土妖，降服超度它吧。」其中地图+坐标与目标名可变）
CLAIM_SUCCESS_TEXT = "各位且去"
CLAIM_SUCCESS_TAIL = "降服超度"
# 领取成功对话链收尾页（同鬼王：只作关闭判据，不作成功证据）
CLAIM_SUCCESS_CLOSE_PAGE_TEXTS = ("这就去",)
CLAIM_DEST_RE = re.compile(
    r"去\s*([\u4e00-\u9fff]{2,10}?)\s*的?\s*"
    r"[（(]\s*(\d{1,4})\s*[,，]\s*(\d{1,4})\s*[)）]")
CLAIM_TARGET_RE = re.compile(r"找到\s*([^，,。！!]{2,8})")
COORD_RE = re.compile(r"[（(]\s*(\d{1,4})\s*[,，]\s*(\d{1,4})\s*[)）]")
# 领取被拒：实机 2026-12-22 高等级角色点领取选项后出现
# 「您队伍的平均等级太高，把这个机会让给低等级玩家吧。」（点屏关闭）
CLAIM_REJECT_TEXT = "平均等级太高"
CLAIM_REJECT_INFO = ("队伍平均等级太高，无法领取历练任务"
                     "（请使用低等级角色或调整队伍）")
CLAIM_ARRIVE_TIMEOUT = 90
CLAIM_NEAR_BTN_GRACE = 3.0
ENTRY_FIRST_WAIT = 4.5
CLAIM_BUTTON_TIMEOUT = 20
CLAIM_DIALOG_APPEAR_TIMEOUT = 4
CLAIM_DIALOG_TIMEOUT = 15
CLAIM_DIALOG_FIXED_WAIT = (0.8, 1.2)
TASK_BLOCK_REGION = (0, 225, 400, 310)   # 标题徽标 OCR 漏检兜底裁剪区
CLAIM_VERIFY_WAIT = 5
CLAIM_VERIFY_WAIT_STALE = 20
CLAIM_FOLLOW_RECOVER_WINDOW = 30
_CLAIM_COUNT_RE = re.compile(re.escape("今日已完成次数") + r"\s*[:：]?\s*(\d+)")

# ---- 自动巫医（东海渔村 150,9；共享 wuyi_flow 参数化地图/坐标） ----
WUYI_MAP = MAP_NAME
WUYI_SPOT = (150, 9)

# ---- 领取前队伍检查 ----
TEAM_CHECK_RETRY_INTERVAL = 10
TEAM_RECOG_RETRY_INTERVAL = 3
SHOUT_MIN_INTERVAL = 30
_shout_text = ""
_team_flow = TeamFlow(
    prefix="[阿三历练]",
    min_members=lambda: load_lilian_settings()["min_members"],
    auto_rejoin=load_lilian_auto_rejoin, shout_text=lambda: _shout_text,
    check_retry_interval=TEAM_CHECK_RETRY_INTERVAL,
    recog_retry_interval=TEAM_RECOG_RETRY_INTERVAL,
    shout_min_interval=SHOUT_MIN_INTERVAL,
    kick_overdue=load_lilian_auto_kick_away,
    kick_timeout=lambda: load_lilian_kick_away_minutes() * 60)

# ---- 对话开打（寻路到达后自动触发对话框） ----
FIGHT_DIALOG_OPTION = "让你捣蛋，我来收拾你了！"
FIGHT_OPTION_TAIL = "我来收拾你了"
FIGHT_OPTION_NEEDLES = (norm_text(FIGHT_DIALOG_OPTION),
                        norm_text(FIGHT_OPTION_TAIL))
FIGHT_OPTION_CACHE_KEY = "lilian_fight_option"
_fight_via_kanda = False        # 本轮战斗是否由开打对话框进入（决定战后返程）
_fight_cached_used = False      # 当前这次开打对话框出现已试过缓存点击
_battle_failed_reason = None    # None / "task"（战后任务仍在）/ "dead"（落轮回司）
_battle_recovery_pending = False
_reclaim_after_failure = False  # 战斗失败恢复后下一轮跳过续跑检查直接重领
_rejoin_deferred = False        # 战斗失败后队员归队推迟（与修罗/抓鬼同款）
_team_checked = False           # 首次领取成功前检查队伍一次
_task_gone_last_round = False
_returned_last_round = False
_claim_arrived_by_walk = False
_claim_task_filter_on = None
_claim_map_kept_open = False
_claim_rejected_level = False   # 领取被拒：队伍平均等级太高（任务终止）
_lunhuisi_retry_count = 3

# ---- 返程（任务储物格 → 回城符右键；用户 2026-12-22 提供 48x48 模板） ----
RETURN_ICON = "lilian_huichengfu.png"
RETURN_LABEL = "回城符"
_return_flow = None
_TEMPLATE_EXISTS_CACHE = {}


def _in_claim_map(pos):
    return claim_flow.in_claim_map(pos, MAP_NAME)


def _near_claim_spot(pos, tolerance):
    return claim_flow.near_claim_spot(pos, MAP_NAME, CLAIM_SPOT, tolerance)


def _find_claim_option(items, img_np, needles=CLAIM_OPTION_NEEDLES):
    return claim_flow.find_claim_option(items, img_np, needles)


def _click_claim_option(win, items, img_np, learn=True):
    return claim_flow.click_claim_option(
        win, items, img_np, needles=CLAIM_OPTION_NEEDLES,
        prefix="[阿三历练]", cache_key=CLAIM_OPTION_CACHE_KEY, learn=learn)


def _task_block_region(img_np):
    return task_tracker.task_block_region(img_np)


def _task_in_tracker_zoom(img):
    """任务块裁剪 2x 放大重识别（面板 OCR 漏检兜底）。"""
    try:
        region = _task_block_region(np.asarray(img)) or TASK_BLOCK_REGION
        l, t, r, b = region
        crop = img.crop((l, t, r, b)).resize(((r - l) * 2, (b - t) * 2),
                                             Image.LANCZOS)
        items2, _ = game_map.ocr_image(crop)
        for txt, _, score in items2:
            if score < 0.55:
                continue
            if TASK_TITLE in txt or any(ft in txt for ft in TASK_FALLBACK_TEXTS):
                return True
    except Exception:
        pass
    return False


def _probe_task_block(win):
    return claim_flow.probe_task_block(
        win, TASK_TITLE, TASK_FALLBACK_TEXTS,
        lambda img_np: _task_block_region(img_np) or TASK_BLOCK_REGION)


def _claim_verify_wait(win, pre_sig, t_opt, polls):
    return claim_flow.claim_verify_wait(
        win, pre_sig, t_opt, polls, prefix="[阿三历练]",
        interval=claim_flow.CLAIM_VERIFY_POLL_INTERVAL,
        probe_fn=_probe_task_block)


# ---- 领取对话框（成功提示/目的地解析/等级被拒） ----

def _dialog_region_items(items):
    """仅取对话框区行（x≥PANEL_MAX_X），避免追踪面板内容行误命中。"""
    return [it for it in (items or [])
            if it[1][0] >= task_tracker.PANEL_MAX_X]


def _claim_success_present(items):
    """领取成功对话框是否在场（限对话区，防追踪面板同词内容行误命中）。"""
    region_items = _dialog_region_items(items)
    if any(_norm_dialog_present(region_items, t)
           for t in (CLAIM_SUCCESS_TEXT, CLAIM_SUCCESS_TAIL)):
        return True
    dest, _target, _raw = _parse_dest_from_items(items)
    return dest is not None


def _claim_success_close_present(items):
    """领取成功对话链收尾页「这就去」是否在场（限对话区）。"""
    region_items = _dialog_region_items(items)
    return any(_norm_dialog_present(region_items, t)
               for t in CLAIM_SUCCESS_CLOSE_PAGE_TEXTS)


def _claim_success_dialog_present(items):
    return (_claim_success_present(items)
            or _claim_success_close_present(items))


def _parse_dest_from_items(items):
    """从领取成功对话框 OCR 行解析目的地与目标名。

    返回 ((地图名, x, y) 或 None, 目标名或 None, 全文)。
    原文「各位且去大唐边境的（476，92），找到悲伤的土妖，降服超度它吧。」
    地图与坐标可直接匹配；括号/标点被 OCR 误读时回退「坐标前最近的
    已知地图名」（同修罗/鬼王目的地解析思路）。目标名按「找到」后
    短名提取（仅作日志对照；寻路走追踪绿色链接，无需坐标手动寻路）。
    """
    lines = [t for t, r, s in (items or [])
             if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X]
    raw = "".join(t for t in lines if t).strip()
    plain = re.sub(r"\s", "", raw)
    aliases = getattr(game_map, "WORLD_MAP_NAME_ALIASES", None) or {}
    dest = None
    m = CLAIM_DEST_RE.search(plain)
    if m is not None:
        name = aliases.get(m.group(1), m.group(1))
        dest = (name, int(m.group(2)), int(m.group(3)))
    else:
        cm = COORD_RE.search(plain)
        if cm is not None:
            names = set(map_nav.all_navigate_maps()) | set(aliases.keys())
            best = None
            for n in names:
                if not n:
                    continue
                pos = plain.rfind(n, 0, cm.start())
                if pos < 0:
                    continue
                key = (pos, len(n))
                if best is None or key > best[0]:
                    best = (key, n)
            if best is not None:
                name = aliases.get(best[1], best[1])
                dest = (name, int(cm.group(1)), int(cm.group(2)))
    target = None
    tm = CLAIM_TARGET_RE.search(plain)
    if tm is not None:
        target = tm.group(1).strip()
    return dest, target, raw


def _handle_claim_reject(win, items, img_np):
    """队伍平均等级过高提示：点屏关闭并返回 True（调用方终止领取）。"""
    if not _norm_dialog_present(_dialog_region_items(items),
                                CLAIM_REJECT_TEXT):
        return False
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    move_away(win)
    log("[阿三历练] 提示「您队伍的平均等级太高，把这个机会让给低等级玩家吧。」"
        "已点击屏幕中间关闭", "WARN")
    return True


def _dismiss_claim_success_dialog(win, items, img_np):
    """关闭领取成功对话链当前页：有绿字选项点第一个绿字，否则点屏幕中间。

    若领取选项本身仍在（对话未切换、选项列表尚未消失），不点绿字选项——
    防把「好了好了，我帮你做事…」再点一遍，改点屏幕中间推进。
    """
    region_items = [it for it in (items or []) if it[2] >= 0.55
                    and it[1][0] >= task_tracker.PANEL_MAX_X]
    if green_option_row_present(img_np, region_items) \
            and _find_claim_option(items, img_np) is None:
        ok, txt = click_first_green_option(win, items, img_np, prefix="阿三历练")
        if ok:
            log(f"[阿三历练] 已点击领取成功提示选项「{txt}」", "SYS")
        return ok
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    move_away(win)
    log("[阿三历练] 已点击屏幕中间关闭领取提示对话框", "SYS")
    return True


def _log_claim_success(items):
    """解析并记录领取成功提示（返回 (目的地, 目标名)）。"""
    dest, target, raw = _parse_dest_from_items(items)
    log(f"[阿三历练] 领取成功提示已出现: {raw[:120]}"
        + (f"（目的地 {dest[0]} ({dest[1]},{dest[2]})，目标 "
           f"{target or '未解析'}）" if dest
           else "（未解析到目的地坐标）"), "SYS")
    return dest, target


def _dismiss_claim_result_dialogs(win, items=None, img_np=None,
                                  timeout=None, log_success=True):
    """确认领取后解析并关闭领取成功对话链（共享实现在 claim_flow）。

    对齐修罗阻止对话处理：确认帧已含成功提示时同帧解析并点屏（零额外
    截图/OCR）；未含时对话框模板门短轮询等待成功提示出现再点；多页/
    吞点击由共享辅助按冷却重点。成功提示解析仅作日志（寻路走追踪
    绿色链接）。返回是否处理了成功提示。
    """
    on_seen = _log_claim_success if log_success else None
    return claim_flow.dismiss_claim_dialogs(
        win, _claim_success_dialog_present, _dismiss_claim_success_dialog,
        items, img_np, on_seen=on_seen,
        timeout=(claim_flow.CLAIM_DIALOG_DISMISS_WAIT
                 if timeout is None else timeout))


def _set_claim_task_filter(state):
    global _claim_task_filter_on
    _claim_task_filter_on = state


def _open_claim_map(win, pos=None):
    """地图感知导航到东海渔村领取点（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.open_claim_map(
        win, pos, map_name=MAP_NAME,
        map_pos=DONGHAI_MAP_POS, prefix="[阿三历练]",
        on_filter_state=_set_claim_task_filter,
        map_coord=CLAIM_COORD)


def _close_claim_map_before_arrival(win):
    """点完小地图目标点后关地图（高性能 Alt+1；关不掉回退标准关图）。"""
    global _claim_map_kept_open
    img = win.capture(force_activate=False)
    if img is None:
        return False
    from_map = claim_flow.claim_open_from_map()
    hp = app_utils.high_perf_on()
    cross = bool(from_map and from_map != MAP_NAME)
    if not hp and cross:
        pos = game_map.read_map_position(win, img=img)
        if pos is None or pos[0].strip() != from_map:
            log("[阿三历练] 关图前位置已变/读取失败（传送开始？），"
                "不点击等地图自关", "INFO")
            return False
    bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    pt = game_map.match_frame_np(
        bgr, game_map.MINI_MAP_OPEN_ICON,
        region=game_map.MINI_MAP_REGION, fallback=False)
    if pt is not None:
        if hp:
            sent, _ = app_utils.press_alt_hotkey(
                win, "1", "关闭小地图", prefix="[地图] ")
            if not sent:
                human_click(win, pt[0], pt[1])
        else:
            human_click(win, pt[0], pt[1])
        time.sleep(0.5)
        if game_map.is_mini_map_open(win):
            if _claim_task_filter_on is not False:
                auto = claim_flow.wait_auto_claim_dialog(
                    win, CLAIM_OPTION_NEEDLES, timeout=0.0)
                if auto is not None:
                    _claim_map_kept_open = True
                    log("[阿三历练] 任务对话框已自动弹出（模态），保留地图",
                        "SYS")
                    return True
            game_map.close_maps(win)
            return False
    world_kwargs = {"quiet": True}
    if not hp and cross:
        world_kwargs["guard_map"] = from_map
    game_map.close_world_map(win, **world_kwargs)
    return False


def _walk_to_claim_spot(win, just_returned=False):
    """寻路到东海渔村领取点（136,15）附近（队长身份下执行）。

    已在领取点附近（±15）且领取模板可见 → 直接返回；否则打开小地图
    点领取点坐标寻路并等待到达（±5 或领取模板可见）。
    just_returned=True（回城符刚回城）：领取模板可见直接信任，免位置 OCR。
    """
    global _claim_arrived_by_walk, _claim_task_filter_on, _claim_map_kept_open
    _claim_arrived_by_walk = False
    _claim_task_filter_on = None
    _claim_map_kept_open = False
    if is_in_battle(win):
        return False, "战斗中，跳过本轮寻路"
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截图失败"
    frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    btn_visible = game_map.match_frame_np(frame, LINGQU_ICON) is not None
    if just_returned and btn_visible:
        return True, "已在领取点附近（领取按钮可见）"
    pos = game_map.read_map_position(win, img=img)
    if btn_visible and _in_claim_map(pos):
        return True, "已在领取点附近（领取按钮可见）"
    if _near_claim_spot(pos, CLAIM_NEAR_TOLERANCE):
        deadline = time.time() + CLAIM_NEAR_BTN_GRACE
        while time.time() < deadline:
            if game_map.find_template(win, LINGQU_ICON) is not None:
                return True, "已在领取点附近（领取按钮可见）"
            time.sleep(0.5)
        log("[阿三历练] 位置近但领取入口未出现，改走小地图重走领取点", "WARN")
    if pos is None and just_returned:
        img = win.capture(force_activate=False)
        if img is not None:
            if game_map.find_template_in(img, LINGQU_ICON) is not None:
                return True, "已在领取点附近（领取按钮可见，等待传送加载完成）"
            pos2 = game_map.read_map_position(win, img=img)
            if _near_claim_spot(pos2, CLAIM_NEAR_TOLERANCE):
                return True, "已在领取点附近（等待传送加载完成）"
    ok, info = _open_claim_map(win, pos)
    if not ok:
        return False, info
    log("[阿三历练] 已点击东海渔村小地图领取点位置，自动寻路中", "SYS")
    time.sleep(1.0)
    _claim_arrived_by_walk = True
    if _close_claim_map_before_arrival(win):
        return True, "已到达领取点附近（任务对话框已自动弹出）"
    deadline = time.time() + CLAIM_ARRIVE_TIMEOUT
    polls = 0
    stuck = claim_flow.ArrivalStuckWatch()
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(2.0)
            continue
        if is_in_battle_frame(img):
            stuck.reset()
            time.sleep(2.0)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        pos = game_map.read_map_position(win, img=img)
        if _in_claim_map(pos) \
                and game_map.match_frame_np(frame, LINGQU_ICON) is not None:
            log("[阿三历练] 已到达领取点附近（领取按钮可见）", "SYS")
            return True, "已到达领取点附近"
        if _near_claim_spot(pos, WALK_ARRIVE_TOLERANCE):
            log("[阿三历练] 已到达领取点附近", "SYS")
            return True, "已到达领取点附近"
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            stuck.reset()
        elif stuck.feed(pos, time.time()):
            log(f"[阿三历练] 寻路异常：位置停在 {pos[0]}[{pos[1]},{pos[2]}] 未动"
                f"（第 {stuck.retries}/{stuck.max_retries} 次），"
                f"判定寻路被取消，重新寻路", "WARN")
            ok2, info2 = _open_claim_map(win, pos)
            if ok2:
                log("[阿三历练] 已点击东海渔村小地图领取点位置，重新寻路中", "SYS")
                time.sleep(1.0)
                if _close_claim_map_before_arrival(win):
                    return True, "已到达领取点附近（任务对话框已自动弹出）"
            else:
                log(f"[阿三历练] 重新寻路失败: {info2}", "WARN")
        polls += 1
        if polls % 5 == 0:
            log(f"[阿三历练] 前往领取点中... 当前位置: {pos or '识别失败'}", "INFO")
        time.sleep(2.0)
    return False, (f"寻路到领取点超时（未到达{MAP_NAME} "
                   f"{CLAIM_SPOT[0]},{CLAIM_SPOT[1]} 附近）")


def _relocate_arrival(win, img, frame, pos):
    """重走领取点的到达判据（任务专属信号，供 claim_flow 轮询注入）。"""
    if _in_claim_map(pos) \
            and game_map.match_frame_np(frame, LINGQU_ICON) is not None:
        return "已重走到领取点附近（领取按钮可见）"
    if _near_claim_spot(pos, WALK_ARRIVE_TOLERANCE):
        return "已重走到领取点附近"
    return None


def _relocate_to_claim_spot(win):
    """小地图点击领取点坐标重新寻路（领取校验兜底）。"""
    return claim_flow.relocate_to_claim_spot(
        win, prefix="[阿三历练]", map_name=MAP_NAME,
        open_map_fn=_open_claim_map,
        close_map_fn=_close_claim_map_before_arrival,
        arrival_fn=_relocate_arrival, timeout=CLAIM_ARRIVE_TIMEOUT)


def _wait_claim_entry(win, timeout, allow_auto_dialog=False,
                      auto_dialog_needles=CLAIM_OPTION_NEEDLES):
    """等待领取入口（任务标记模板）出现，返回 (pt, 来源) 或 (None, None)。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.5)
            continue
        if is_in_battle_frame(img):
            time.sleep(2.0)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        pt = game_map.match_frame_np(frame, LINGQU_ICON)
        if pt is not None:
            return pt, "领取任务按钮"
        time.sleep(1.5)
    return None, None


def _entry_reloc_arrived(img, pos):
    """入口重定位到达判据：地图名门控 + 领取模板可见。"""
    return _in_claim_map(pos) and game_map.match_frame_np(
        cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR),
        LINGQU_ICON) is not None


def _click_entry_ensuring_dialog(win, allow_auto_dialog=False):
    """点击领取入口（任务标记）并确保对话框出现（共享重试骨架）。"""
    return claim_flow.click_entry_ensuring_dialog(
        win, log_tag="[阿三历练]", option_needles=CLAIM_OPTION_NEEDLES,
        option_cache_key=CLAIM_OPTION_CACHE_KEY,
        allow_auto_dialog=allow_auto_dialog,
        wait_entry_fn=_wait_claim_entry,
        relocate_fn=_relocate_to_claim_spot,
        open_map_fn=_open_claim_map,
        reloc_arrived_fn=_entry_reloc_arrived,
        dialog_guard_fn=None,
        map_name=MAP_NAME,
        entry_missing_msg="到达后未出现领取任务按钮",
        entry_missing_after_relocate_msg="到达后未出现领取任务按钮（重走领取点后仍无）",
        entry_first_wait=ENTRY_FIRST_WAIT,
        button_timeout=CLAIM_BUTTON_TIMEOUT,
        dialog_appear_timeout=CLAIM_DIALOG_APPEAR_TIMEOUT,
        dialog_timeout=CLAIM_DIALOG_TIMEOUT,
        dialog_fixed_wait=CLAIM_DIALOG_FIXED_WAIT,
        relocate_arrive_timeout=CLAIM_ARRIVE_TIMEOUT)


def _close_kept_claim_map(win):
    global _claim_map_kept_open
    if _claim_map_kept_open:
        game_map.close_maps(win, quiet=True)
        _claim_map_kept_open = False


def _claim_task(win, ignore_existing=False):
    """在东海渔村领取点附近领取历练任务（前提：已走到领取点附近）。

    点击领取模板 → 对话框点领取选项 → 校验：
    - 队伍平均等级太高提示 → 点屏关闭并终止（_claim_rejected_level）
    - 领取成功提示（含目的地/目标名）→ 解析并关闭对话链，校验追踪
      面板「历练任务[常规玩法]」（寻路走追踪绿色链接）
    返回 (ok, 描述, 校验帧)。
    """
    global _claim_map_kept_open, _claim_rejected_level
    _claim_rejected_level = False
    img0 = win.capture(force_activate=False)
    if tab_group.pass_active:
        return False, "战斗中，跳过本轮领取", None
    if img0 is None:
        if is_in_battle(win):
            return False, "战斗中，跳过本轮领取", None
    elif is_in_battle_frame(img0):
        return False, "战斗中，跳过本轮领取", None
    pre_sig = None
    if img0 is not None and not ignore_existing:
        items0, _ = task_tracker.ocr_track(img0)
        pre_sig = task_tracker.task_signature_in(items0, TASK_TITLE)
        if pre_sig is not None:
            return False, "任务追踪中仍有历练任务，跳过领取（续跑跟踪）", None
    auto_dialog_ok = _claim_arrived_by_walk \
        and _claim_task_filter_on is not False
    seen = None
    if auto_dialog_ok:
        seen = claim_flow.wait_auto_claim_dialog(win, CLAIM_OPTION_NEEDLES)
        if seen is not None:
            log("[阿三历练] 小地图走位到达后任务对话框已自动弹出，"
                "跳过入口点击直接处理选项", "SYS")
    if seen is None:
        ok, info, _src2, _pt2, seen = _click_entry_ensuring_dialog(
            win, allow_auto_dialog=auto_dialog_ok)
        if not ok:
            return False, info, None
    t_opt = time.time()
    used_cached = False
    if seen is None:
        used_cached = app_utils.high_perf_click(
            win, CLAIM_OPTION_CACHE_KEY, "领取选项", prefix="[阿三历练] ")
    claimed = False
    if not used_cached:
        if seen is not None:
            items, img_np = seen
            if _handle_claim_reject(win, items, img_np):
                _claim_rejected_level = True
                return False, CLAIM_REJECT_INFO, None
            claimed = _click_claim_option(win, items, img_np)
            if claimed:
                t_opt = time.time()
        polls = 0
        deadline = time.time() + CLAIM_DIALOG_TIMEOUT
        while not claimed and time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.3)
                continue
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            if _handle_claim_reject(win, items, img_np):
                _claim_rejected_level = True
                return False, CLAIM_REJECT_INFO, None
            claimed = _click_claim_option(win, items, img_np)
            if claimed:
                t_opt = time.time()
            polls += 1
            if not claimed and polls % 4 == 0 \
                    and task_tracker.has_task(win, TASK_TITLE,
                                              TASK_FALLBACK_TEXTS):
                claimed = True
            time.sleep(0.3)
        if not claimed:
            return False, "领取对话框处理失败", None
    _close_kept_claim_map(win)
    deadline = time.time() + (CLAIM_VERIFY_WAIT_STALE if pre_sig is not None
                              else CLAIM_VERIFY_WAIT)
    count = None
    found_frame = None
    polls = 0
    option_seen = False
    success_seen = False
    success_dest = None
    success_target = None
    track_gate = task_tracker.TrackGate(min_interval=0.0)
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        polls += 1
        # 对话框区域 OCR 门控（对齐修罗）：首轮无条件 + 之后仅对话框
        # 模板命中（~9ms）才做，避免无对话框轮次白付区域 OCR
        need_dialog = polls <= 1 or used_cached
        if not need_dialog and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            need_dialog = True
        track_items = track_gate.ocr(img, skip_when_absent=True)
        if need_dialog:
            dialog_items, img_np = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            track_gate.paste_track(img, img_np)
            items = sorted(track_items + dialog_items,
                           key=lambda x: x[1][1])
        else:
            items = track_items
            img_np = np.zeros_like(np.asarray(img))
            track_gate.paste_track(img, img_np)
        if task_tracker.has_new_task_in(items, img_np, TASK_TITLE,
                                        TASK_FALLBACK_TEXTS, pre_sig):
            # 任务进追踪即确认领取（对齐修罗/抓鬼）：成功对话链交
            # _dismiss_claim_result_dialogs 在循环外快速逐页关闭
            found_frame = (items, img_np)
            break
        if need_dialog:
            if _handle_claim_reject(win, items, img_np):
                _claim_rejected_level = True
                return False, CLAIM_REJECT_INFO, None
            if _claim_success_present(items):
                if not success_seen:
                    success_seen = True
                    success_dest, success_target = _log_claim_success(items)
                elif success_dest is None:
                    # 首帧 OCR 不完整（目的地行漏读）：后续帧补解析
                    dest2, target2, raw2 = _parse_dest_from_items(items)
                    if dest2 is not None:
                        success_dest, success_target = dest2, target2
                        log(f"[阿三历练] 领取成功提示补解析: {raw2[:120]}"
                            f"（目的地 {success_dest[0]} "
                            f"({success_dest[1]},{success_dest[2]})，目标 "
                            f"{success_target or '未解析'}）", "SYS")
            if count is None:
                raw_count = re.sub(r"\s", "", "".join(
                    t for t, r, s in items
                    if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X))
                m = _CLAIM_COUNT_RE.search(raw_count)
                if m:
                    count = int(m.group(1))
                    log(f"[阿三历练] 今日已完成次数：{count}", "SYS")
            if used_cached:
                if _find_claim_option(items, img_np) is not None:
                    option_seen = True
                    app_utils.fixed_pos_clear(CLAIM_OPTION_CACHE_KEY)
                    log("[阿三历练] 缓存坐标未点中领取选项（选项仍在），"
                        "清除缓存改识别补点", "WARN")
                    _click_claim_option(win, items, img_np, learn=False)
                    used_cached = False
                elif option_seen:
                    used_cached = False
        if polls >= 2 \
                and not task_tracker.has_task_in(
                    items, img_np, TASK_TITLE, TASK_FALLBACK_TEXTS) \
                and task_tracker.panel_visible(img=img) \
                and _task_in_tracker_zoom(img):
            log("[阿三历练] 任务块 2x 重识别检出任务", "SYS")
            img2 = win.capture(force_activate=False)
            if img2 is not None:
                items, img_np = task_tracker.ocr_follow(img2)
                found_frame = (items, img_np)
                break
        _claim_verify_wait(win, pre_sig, t_opt, polls)
    if found_frame is not None:
        _dismiss_claim_result_dialogs(win, found_frame[0], found_frame[1])
        tail = f"（今日已完成次数：{count}）" if count is not None else ""
        return True, f"历练任务已领取{tail}", found_frame
    if success_seen:
        _dismiss_claim_result_dialogs(win, log_success=False)
        tail = (f"（目的地 {success_dest[0]} "
                f"({success_dest[1]},{success_dest[2]})，目标 "
                f"{success_target or '未解析'}）"
                if success_dest else "（目的地解析失败）")
        return False, ("已点击领取选项并出现领取成功提示，但任务追踪中"
                       f"未检测到任务{tail}"), None
    if used_cached:
        app_utils.fixed_pos_clear(CLAIM_OPTION_CACHE_KEY)
        log("[阿三历练] 缓存坐标点击后任务未进追踪，已清除领取选项缓存"
            "（下一轮识别重学）", "WARN")
    ok2, info2 = _relocate_to_claim_spot(win)
    if not ok2:
        log(f"[阿三历练] {info2}", "WARN")
    elif task_tracker.has_new_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                                   pre_sig):
        log("[阿三历练] 重走领取点后新任务已出现在追踪面板", "SYS")
        return True, "历练任务已领取", None
    try:
        titles = [t["title"] for t in task_tracker.read_tasks(win)]
        log(f"[阿三历练] 验证失败，追踪面板当前标题: "
            f"{' / '.join(titles) if titles else '(无标题行)'}", "WARN")
    except Exception:
        pass
    return False, "已点击领取选项，但任务追踪中未检测到任务（重走领取点后仍无）", None


def _task_absent_in_frame(img):
    """单帧判定追踪面板已无历练任务（共享实现在 task_tracker）。"""
    return task_tracker.task_absent_in_frame(
        img, TASK_TITLE, TASK_FALLBACK_TEXTS)


_fight_fb_last_at = 0.0


def _fight_row_match(items, img_np):
    """对话框区绿色开打选项行（完整选项→尾部兜底）。"""
    for needle in FIGHT_OPTION_NEEDLES:
        for txt, rect, score in items:
            if score >= 0.55 and needle and needle in norm_text(txt) \
                    and rect[0] >= task_tracker.PANEL_MAX_X \
                    and task_tracker.is_green_text(img_np, rect):
                return txt, rect
    return None


def _click_fight_option_fallback(win, items, img_np):
    """开打选项偶发未被区域 OCR 检出时的 2x 放大兜底。"""
    global _fight_fb_last_at
    has_story = any(s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X
                    and r[2] - r[0] >= 120
                    and not task_tracker.is_green_text(img_np, r)
                    for t, r, s in items)
    if not has_story:
        return False
    now = time.time()
    if now - _fight_fb_last_at < 5.0:
        return False
    _fight_fb_last_at = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    l, t, r, b = task_tracker.DIALOG_REGION
    crop = img.crop((l, t, r, b)).resize(((r - l) * 2, (b - t) * 2),
                                         Image.LANCZOS)
    items2, _ = game_map.ocr_zoom(crop)
    frame = np.asarray(img)[:, :, :3]
    for needle in FIGHT_OPTION_NEEDLES:
        for txt, rect, score in items2:
            if score < 0.55 or not needle or needle not in norm_text(txt):
                continue
            rect2 = [l + rect[0] // 2, t + rect[1] // 2,
                     l + rect[2] // 2, t + rect[3] // 2]
            if rect2[0] < task_tracker.PANEL_MAX_X:
                continue
            if not task_tracker.is_green_text(frame, rect2):
                continue
            cx, cy = task_tracker.green_text_center(frame, rect2,
                                                    prefer_underline=False)
            human_click(win, cx, cy)
            log(f"[阿三历练] 开打选项区域 OCR 漏检，2x 放大重识别后已点击 "
                f"「{txt}」@({cx},{cy})", "INFO")
            app_utils.fixed_pos_set(FIGHT_OPTION_CACHE_KEY, win, cx, cy)
            move_away(win)
            return True
    return False


def _handle_fight_dialog(win, items, img_np):
    """对话开打：出现对话框 → 点击绿色选项「让你捣蛋，我来收拾你了！」
    进入战斗。点击成功即标记本轮战斗由开打对话框进入（战后据此返程）。
    限定对话框区域（x≥PANEL_MAX_X），避免误点追踪面板绿字链接。
    """
    global _fight_via_kanda, _fight_cached_used
    matched = _fight_row_match(items, img_np)
    if matched is None:
        _fight_cached_used = False
        if _click_fight_option_fallback(win, items, img_np):
            _fight_via_kanda = True
            return True
        return False
    if not _fight_cached_used and app_utils.high_perf_click(
            win, FIGHT_OPTION_CACHE_KEY, "「让你捣蛋，我来收拾你了！」",
            prefix="[阿三历练] "):
        _fight_cached_used = True
        _fight_via_kanda = True
        return True
    txt, rect = matched
    cx, cy = task_tracker.green_text_center(
        img_np, rect, prefer_underline=False)
    human_click(win, cx, cy)
    log(f"[阿三历练] 已点击「{txt}」进入战斗", "SYS")
    app_utils.fixed_pos_set(FIGHT_OPTION_CACHE_KEY, win, cx, cy)
    _fight_via_kanda = True
    return True


# ---- 条状区暂离检测与组号归队（2026-12-22 用户规则） ----
# 阿三历练新手任务：战斗结束后死亡队员不一定回轮回司而是留在原地，
# 队长视角条状区（580,57 - 938,134）出现「暂离」标记（多人暂离=多个）；
# 发现后检查队伍信息，组号模式切到队员 Tab，同条状区「归队」按钮点击
# 即归队（可能走过去，有耗时）。战斗结束后 + 领取任务前各查一次。
STRIP_AWAY_CLEAR_TIMEOUT = 60.0    # 点归队后等队长视角暂离标记减少上限（秒）
STRIP_AWAY_POLL_INTERVAL = 1.0     # 等待轮询间隔（秒）
_strip_away_non_group_noted = False  # 非组号提示去重（无暂离标记后复位）


def _wait_strip_away_cleared(win, expect_max,
                             timeout=STRIP_AWAY_CLEAR_TIMEOUT):
    """等队长视角条状区暂离标记数降到 expect_max 及以下（归队走回耗时）。"""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(STRIP_AWAY_POLL_INTERVAL)
            continue
        if is_in_battle_frame(img):
            return False, "等待归队期间进入战斗，中止等待"
        last = len(team.scan_strip_zanli(img))
        if last <= expect_max:
            return True, f"条状区暂离标记已清除（剩余 {last} 处）"
        time.sleep(STRIP_AWAY_POLL_INTERVAL)
    return False, (f"等待 {int(timeout)}s 后条状区仍有 {last} 处暂离标记"
                   f"（可能仍在走回归队，稍后复查）")


def _handle_strip_away(win, img=None, stage=""):
    """条状区暂离检测 → 队伍信息检查 → 组号切 Tab 点归队 → 等归队生效。

    触发点：战斗结束胜利路径（_on_battle_end）与领取任务前（run_loop）。
    返回 (是否检测到暂离, 描述)；异常吞掉只告警，不阻断主流程。
    """
    global _strip_away_non_group_noted
    tag = f"[阿三历练][{stage}]" if stage else "[阿三历练]"
    try:
        if not team.STRIP_REJOIN_ENABLED:
            return False, "条状区归队开关关闭"
        if tab_group.pass_active:
            return False, "组号 pass 进行中，跳过暂离检查"
        if img is None:
            img = win.capture(force_activate=False)
        if img is None:
            return False, "截图失败"
        if is_in_battle_frame(img):
            return False, "战斗中，跳过暂离检查"
        hits = team.scan_strip_zanli(img)
        if not hits:
            _strip_away_non_group_noted = False
            return False, "条状区无暂离标记"
        log(f"{tag} 条状区检测到 {len(hits)} 处队员暂离标记", "WARN")
        # 检查队伍信息（确认暂离成员；面板读不到时按条状区标记继续）
        ok, _away, info = team.scan_away_members(win)
        if ok:
            log(f"{tag} 队伍信息检查: {info}", "SYS")
        else:
            log(f"{tag} 队伍信息检查失败: {info}（按条状区标记继续）", "WARN")
        if not tab_group.active():
            if not _strip_away_non_group_noted:
                _strip_away_non_group_noted = True
                log(f"{tag} 非组号模式，无法切换队员 Tab 点击归队（请人工处理）",
                    "WARN")
            return True, "非组号模式跳过归队"
        img2 = win.capture(force_activate=False)
        if img2 is None:
            log(f"{tag} 队伍信息检查后截图失败，跳过归队", "WARN")
            return True, "截图失败"
        if is_in_battle_frame(img2):
            log(f"{tag} 队伍信息检查期间进入战斗，推迟归队", "WARN")
            return True, "进入战斗，推迟归队"
        clicked, pass_info = tab_group.member_strip_rejoin_pass(win)
        log(f"{tag} 组号条状区归队: {pass_info}",
            "SYS" if clicked else "WARN")
        if not clicked:
            return True, pass_info
        if not tab_group.ensure_leader_tab(win):
            log(f"{tag} 切回队长 Tab 失败，跳过归队等待", "WARN")
            return True, pass_info
        expect_max = max(0, len(hits) - clicked)
        cleared, wait_info = _wait_strip_away_cleared(win, expect_max)
        log(f"{tag} 归队等待: {wait_info}", "SYS" if cleared else "WARN")
        return True, f"{pass_info}；{wait_info}"
    except Exception as e:
        log(f"{tag} 暂离检查异常: {e}", "WARN")
        return False, f"暂离检查异常: {e}"


def _on_battle_end(win, img=None):
    """战斗结束回调（follow_task 注入）：判定任务战斗是否失败。

    两种失败信号（同修罗/抓鬼/鬼王）：
    1. 战斗结束后落在轮回司（死亡复活点，不限进入战斗的来源）；
    2. 战斗结束后任务仍在追踪面板（仅开打对话框进入的战斗判定；
       首帧后短窗复核一次，仍在才判失败）。
    未判失败（胜利）时追加条状区暂离检测与组号归队（新手任务队员
    死亡留原地→暂离）；失败路径交由恢复流程走回领取点后再由领取前
    检查兜底（避免在轮回司替队员归队白跑）。
    """
    global _battle_failed_reason
    if img is None:
        img = win.capture(force_activate=False)
    pos = game_map.read_map_position(win, img=img) if img is not None else None
    for _ in range(2):
        if pos is not None:
            break
        time.sleep(0.5)
        img2 = win.capture(force_activate=False)
        if img2 is None:
            continue
        img = img2
        pos = game_map.read_map_position(win, img=img)
    if pos is not None and team.is_in_lunhuisi(pos):
        _battle_failed_reason = "dead"
        log(f"[阿三历练] 战斗结束落点在轮回司 "
            f"（{pos[0]}[{pos[1]},{pos[2]}]），判定战斗失败", "WARN")
        return True
    if _fight_via_kanda and img is not None:
        absent, items = _task_absent_in_frame(img)
        if items is not None and not absent:
            time.sleep(0.5)
            img2 = win.capture(force_activate=False)
            absent2, items2 = _task_absent_in_frame(img2) \
                if img2 is not None else (absent, items)
            if items2 is not None and not absent2:
                _battle_failed_reason = "task"
                log("[阿三历练] 战斗结束但任务仍在追踪面板，判定战斗失败",
                    "WARN")
                return True
    _handle_strip_away(win, img=img, stage="战后")
    return False


def _check_team_with_retry(win, tries=3, create_if_missing=False,
                           away_handling=True):
    return _team_flow.check_team_with_retry(
        win, tries, create_if_missing, away_handling=away_handling)


def _monitor_team_and_fill(win, create_if_missing=False):
    return _team_flow.monitor_team_and_fill(win, create_if_missing)


def _keep_alive(win, info):
    return _team_flow.keep_alive(win, info)


def _auto_create_team_once(win):
    return _team_flow.auto_create_team_once(win)


def _maybe_tab_bars_pass(win):
    return _team_flow.maybe_tab_bars_pass(win)


def _task_state(win):
    return claim_flow.task_state(win, TASK_TITLE, TASK_FALLBACK_TEXTS)


def _auto_wuyi(win):
    """自动巫医（东海渔村 150,9 巫医；组号模式成功后遍历队员 Tab）。"""
    ok, info = wuyi_flow.heal(
        win, prefix="[阿三历练]", map_name=WUYI_MAP, spot=WUYI_SPOT)
    if ok and tab_group.active():
        tab_group.member_wuyi_pass(win)
    return ok, info


def _build_shout_text(template=None):
    if template is None:
        template = load_lilian_shout_text()
    return template


def _open_task_box(win):
    return return_flow.open_task_box(win, "[阿三历练]")


def _template_exists(icon):
    """模板文件是否存在（R.img 对缺失模板会打印警告，按缺失处理）。"""
    if icon in _TEMPLATE_EXISTS_CACHE:
        return _TEMPLATE_EXISTS_CACHE[icon]
    try:
        from ascript.windows.system import R
        exists = Path(R.img(icon)).exists()
    except Exception:
        exists = False
    _TEMPLATE_EXISTS_CACHE[icon] = exists
    return exists


def _return_preflight():
    if not _template_exists(RETURN_ICON):
        return f"{RETURN_LABEL}模板未提供（待补充 {RETURN_ICON}）"
    return None


def _get_return_flow():
    global _return_flow
    if _return_flow is None:
        _return_flow = return_flow.ReturnFlow(
            prefix="[阿三历练]", item_icon=RETURN_ICON,
            item_label=RETURN_LABEL, target_label=MAP_NAME,
            success_info="已使用回城符返程",
            open_box=lambda win: _open_task_box(win),
            open_box_retries=1, read_position=True, pos_poll_interval=0.5,
            preflight=_return_preflight, template_exists=_template_exists,
            close_optimized=True, close_failure_detail=True,
            bag_closed_label=RETURN_LABEL)
    return _return_flow


def _return_to_npc(win):
    return _get_return_flow().run(win)


def _follow_to_done(win, first_items=None):
    """跟踪任务直到完成（共享实现在 workflows/claim_flow.py）。

    task_gone_polls=1：单杀任务任务消失即完成，返程前 has_task 复查兜底。
    battle_end_handler=_on_battle_end：战斗失败判定。
    """
    global _fight_via_kanda, _battle_failed_reason
    _fight_via_kanda = False
    _battle_failed_reason = None
    return claim_flow.follow_to_done(
        win, first_items, title=TASK_TITLE, prefix="阿三历练",
        extra_dialog_handler=_handle_fight_dialog,
        fallback_keywords=TASK_FALLBACK_TEXTS,
        post_track_handler=_maybe_tab_bars_pass,
        task_gone_polls=1,
        battle_extras_tpl_gate=True, recovery=_walk_to_claim_spot,
        recovery_window=CLAIM_FOLLOW_RECOVER_WINDOW,
        battle_end_handler=_on_battle_end,
        walk_track_skip=True)


def _task_still_tracked_before_return(win):
    """返程前复查任务追踪是否仍在（兜住 follow 单轮消失确认的误判）。"""
    return task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                                 fast_absent=True)


def _recover_battle_failure(win, check_team):
    """战斗失败恢复（同抓鬼/鬼王：走回东海渔村领取点直接重新领取）。

    阿三历练不设「取消任务」流程：队长地图寻路走回东海渔村领取点 (136,15)，
    下一轮跳过续跑检查直接重新领取（_reclaim_after_failure）；走回后
    若任务已不在追踪（如胜利后死亡）按本轮完成处理。非队长转保持+
    自动归队。
    返回 ("reclaim"|"completed"|"failed", 描述)。
    """
    global _battle_recovery_pending, _task_gone_last_round, \
        _returned_last_round, _rejoin_deferred, _reclaim_after_failure
    if check_team:
        status, info = _check_team_with_retry(win, away_handling=False)
        if status == "not_leader":
            if team.is_definitive_not_leader(info):
                log(f"[阿三历练] 战斗失败，非队长：转保持模式并自动归队（{info}）",
                    "WARN")
                _keep_alive(win, info)
                return "failed", f"保持模式异常退出（{info}）"
            _battle_recovery_pending = True
            return "failed", f"战斗失败后队伍身份无法判定（{info}）"
    last_info = ""
    for attempt in range(_lunhuisi_retry_count):
        ok, last_info = _walk_to_claim_spot(win, just_returned=False)
        if ok:
            break
        log(f"[阿三历练] 战斗失败后回{MAP_NAME}领取点失败（第 {attempt + 1}/"
            f"{_lunhuisi_retry_count} 次）：{last_info}", "WARN")
        time.sleep(3.0)
    else:
        _battle_recovery_pending = True
        return "failed", f"战斗失败后回{MAP_NAME}领取点失败: {last_info}"
    _returned_last_round = True
    _rejoin_deferred = True
    _battle_recovery_pending = False
    _task_gone_last_round = True
    if not task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS):
        return "completed", "战斗失败判定后任务已不在追踪，按本轮完成处理"
    _reclaim_after_failure = True
    return "reclaim", "战斗失败：已走回领取点，重新领取历练任务"


def run_loop(win, cycle_interval=1.0):
    """阿三历练主循环：领任务 → 寻路 → 对话开打 → 战斗 → 返程 → 循环。

    结束条件：完成任务次数达到设置上限（默认 90）或自动关机优雅停止。
    返回结束原因描述。
    """
    global _fight_via_kanda, _battle_failed_reason, _battle_recovery_pending, \
        _team_checked, _task_gone_last_round, \
        _returned_last_round, _shout_text, _rejoin_deferred, \
        _reclaim_after_failure, _fight_cached_used, \
        _claim_rejected_level
    _fight_via_kanda = False
    _battle_failed_reason = None
    _battle_recovery_pending = False
    _team_checked = False
    _task_gone_last_round = False
    _returned_last_round = False
    _rejoin_deferred = False
    _reclaim_after_failure = False
    _fight_cached_used = False
    _claim_rejected_level = False
    max_rounds = load_task_counts().get(TASK_MODE, 0)
    log(f"[阿三历练] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}", "SYS")
    check_team = load_lilian_check_team()
    auto_wuyi = load_lilian_auto_wuyi()
    wuyi_interval = max(1, load_lilian_wuyi_interval())
    log(f"[阿三历练] 自动巫医: {'开' if auto_wuyi else '关'}"
        + (f"（每 {wuyi_interval} 轮，{WUYI_MAP}巫医 {WUYI_SPOT}）"
           if auto_wuyi else ""), "SYS")
    auto_repair = load_lilian_auto_repair()
    repair_interval = max(1, load_lilian_repair_interval())
    log(f"[阿三历练] 自动修理装备: {'开' if auto_repair else '关'}"
        + (f"（每 {repair_interval} 场战斗）" if auto_repair else ""), "SYS")
    log(f"[阿三历练] 检查队伍: "
        f"{'开（领取前检查队伍）' if check_team else '关（跳过队伍检查，直接领取）'}",
        "SYS")
    auto_kick = load_lilian_auto_kick_away()
    auto_kick_txt = (f"开（{load_lilian_kick_away_minutes()} 分钟未归队请离）"
                     if auto_kick else "关（不自动请离，组号队员归队照常）")
    log(f"[阿三历练] 暂离超时自动请离: {auto_kick_txt}", "SYS")
    _shout_text = _build_shout_text() if load_lilian_shout_switch() else ""
    if _shout_text:
        log(f"[阿三历练] 缺人自动喊话: 开（{_shout_text}，"
            f"最短间隔 {SHOUT_MIN_INTERVAL}s）", "SYS")
    auto_create = load_lilian_auto_create_team()
    log(f"[阿三历练] 自动创建队伍: "
        f"{'开（无队伍时任务开始自动创建）' if auto_create else '关'}", "SYS")
    pending_apply_clear = True
    if not is_in_battle(win):
        pending_apply_clear = False
        hit, apply_clear_info = team.clear_pending_apply(win)
        if hit:
            log(f"[阿三历练] 启动清场: {apply_clear_info}", "SYS")
    else:
        log("[阿三历练] 战斗中，申请待处理态清场顺延至战斗结束", "INFO")
    pending_create = auto_create
    create_defer_logged = False
    if pending_create and not check_team:
        if not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        else:
            create_defer_logged = True
            log("[阿三历练] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
    done = app_utils.task_progress_done(win, TASK_MODE)
    if done:
        log(f"[阿三历练] 恢复当天进度: 已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[阿三历练] 当天进度已达上限 {done}/{max_rounds}，无需再执行", "SYS")
        return f"已完成 {done} 次历练任务，达到次数上限 {max_rounds}"
    tab_group.init_task(win, TASK_MODE, load_lilian_tab_group())
    group_leader_confirmed = False
    group_team_count = None
    group_min_members = None
    if tab_group.active():
        if not check_team:
            log("[阿三历练] 组号模式要求开启「检查队伍」开关（阿三历练设置），"
                "停止任务，请开启后重新启动", "ERROR")
            return "组号模式：请先在阿三历练设置开启「检查队伍」开关后重新启动"
        ok_leader, leader_info, panel_names = tab_group.startup_check(
            win, create_if_missing=pending_create)
        pending_create = False
        if not ok_leader:
            if "未组队" in leader_info:
                tab_group.deactivate_group(reason=leader_info)
                log(f"[阿三历练] {leader_info}，组号降级为普通非队长模式继续运行",
                    "WARN")
            else:
                log(f"[阿三历练] {leader_info}，停止任务（组号模式要求队长带队，"
                    "请在队长 Tab 下启动）", "ERROR")
                return f"组号模式：{leader_info}，请在队长 Tab 下启动任务"
        else:
            missing, member_info = tab_group.startup_member_check(
                win, panel_names)
            if missing:
                names = "、".join(f"{m['name']}({m['id']})" for m in missing)
                log(f"[阿三历练] 组号队员 {names} 未设置战斗动作，停止任务"
                    f"（请在「组号」设置面板设置后重新启动）", "ERROR")
                return (f"组号模式：请在「组号」设置面板为 {names} "
                        "设置战斗动作后重新启动")
            log(f"[阿三历练] 组号启动检查: {member_info}", "SYS")
            team.record_leader_status(True)
            group_leader_confirmed = True
            group_team_count = tab_group.startup_team_count(panel_names)
            group_min_members = load_lilian_settings()["min_members"]
            if group_team_count is not None:
                log(f"[阿三历练] 组号启动检查：队伍面板可读成员 {group_team_count} 人"
                    f"（人数下限，满 {group_min_members} 人免首次领取前队伍检查）",
                    "INFO")
            acts = tab_group.leader_battle_actions()
            log(f"[阿三历练] 组号队长战斗动作: 人物 {acts['char']}，"
                f"召唤兽 {acts['beast']}", "SYS")
    round_no = 0
    while True:
        round_no += 1
        log(f"[阿三历练] ==== 第 {round_no} 轮 ====", "SYS")
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            time.sleep(cycle_interval)
            continue
        if pending_apply_clear and not is_in_battle(win):
            pending_apply_clear = False
            hit, apply_clear_info = team.clear_pending_apply(win)
            if hit:
                log(f"[阿三历练] 启动清场: {apply_clear_info}", "SYS")
        if pending_create and not check_team and not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        elif pending_create and not check_team and not create_defer_logged:
            create_defer_logged = True
            log("[阿三历练] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
        if _battle_recovery_pending and not is_in_battle(win):
            debug_overlay.set_phase("战斗失败恢复")
            status, rinfo = _recover_battle_failure(win, check_team)
            if status == "completed":
                _battle_recovery_pending = False
                log(f"[阿三历练] {rinfo}", "SYS")
                done += 1
                app_utils.task_progress_add(win, TASK_MODE, done)
                total = max_rounds if max_rounds > 0 else "∞"
                debug_overlay.set_progress(f"{done}/{total}")
                debug_overlay.record_round()
                log(f"[阿三历练] 本轮历练任务完成（{done}/{total}）", "SYS")
                if 0 < max_rounds <= done:
                    return f"已完成 {done} 次历练任务，达到次数上限 {max_rounds}"
                continue
            log(f"[阿三历练] {rinfo}", "SYS" if status == "reclaim" else "WARN")
            continue
        claim_items = None
        repair_round = False
        if _task_gone_last_round:
            task_present = False
        else:
            task_present = _task_state(win)
        if task_present:
            log("[阿三历练] 任务追踪中已有历练任务，直接跟踪", "SYS")
            team.record_leader_status(True)
            _team_checked = True
        else:
            if _task_gone_last_round:
                _task_gone_last_round = False
                log("[阿三历练] 上一轮已确认任务完成，跳过任务检查，直接领取", "INFO")
            # 领取前暂离检查（战斗结束检查的兜底，避免暂离遗漏）
            _handle_strip_away(win, stage="领取前")
            reclaim_after_failure = _reclaim_after_failure
            _reclaim_after_failure = False
            just_returned = _returned_last_round
            _returned_last_round = False
            pre_status = None
            if check_team and not _team_checked:
                if group_leader_confirmed:
                    if group_team_count is not None \
                            and group_team_count >= group_min_members:
                        pre_status = "ready"
                        log(f"[阿三历练] 组号启动检查已确认队伍 {group_team_count}/"
                            f"{group_min_members} 人，跳过首次领取前队伍检查",
                            "SYS")
                    elif group_team_count is not None:
                        log(f"[阿三历练] 组号启动检查读到 {group_team_count}/"
                            f"{group_min_members} 人，走位后进入监控循环补人",
                            "SYS")
                    else:
                        log("[阿三历练] 组号启动检查已确认队长（人数未读到），"
                            "走位后进入监控循环检查", "SYS")
                else:
                    img0 = win.capture(force_activate=False)
                    pos0 = game_map.read_map_position(win, img=img0) \
                        if img0 is not None else None
                    frame0 = cv2.cvtColor(np.asarray(img0), cv2.COLOR_RGB2BGR) \
                        if img0 is not None else None
                    at_spot = _near_claim_spot(pos0, CLAIM_NEAR_TOLERANCE) \
                        or (frame0 is not None
                            and (pos0 is None or pos0[0].strip() == MAP_NAME)
                            and game_map.match_frame_np(
                                frame0, LINGQU_ICON) is not None)
                    if not at_spot:
                        while True:
                            status, info = _check_team_with_retry(
                                win, create_if_missing=pending_create,
                                away_handling=not _rejoin_deferred)
                            pending_create = False
                            if status == "not_leader" \
                                    and team.is_definitive_not_leader(info):
                                _keep_alive(win, info)
                            if status != "not_leader":
                                pre_status = status
                                break
                            interval = (TEAM_RECOG_RETRY_INTERVAL
                                        if "识别失败" in info
                                        else TEAM_CHECK_RETRY_INTERVAL)
                            log(f"[阿三历练] {info}（瞬态失败，"
                                f"{interval}s 后原地重查）", "WARN")
                            time.sleep(interval)
            elif pending_create and not is_in_battle(win):
                pending_create = False
                _auto_create_team_once(win)
            debug_overlay.set_phase("前往领取点")
            ok, info = _walk_to_claim_spot(win, just_returned=just_returned)
            if not ok:
                log(f"[阿三历练] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            _rejoin_deferred = False
            if not check_team:
                team.record_leader_status(True)
            if check_team and not _team_checked:
                if pre_status == "ready":
                    log("[阿三历练] 走位前队伍检查已通过（人数满足），直接领取",
                        "SYS")
                else:
                    if pre_status == "wait":
                        _team_flow.wait_apply_pending(
                            win, TEAM_CHECK_RETRY_INTERVAL)
                    debug_overlay.set_phase("检查队伍")
                    log("[阿三历练] 首次领取前进入队伍监控循环（缺人自动补）",
                        "SYS")
                    _monitor_team_and_fill(
                        win, create_if_missing=pending_create)
                    pending_create = False
                    log("[阿三历练] 队伍人数满足要求，开始领取", "SYS")
            debug_overlay.set_phase("领取任务")
            ok, info, claim_items = _claim_task(
                win, ignore_existing=reclaim_after_failure)
            if not ok:
                log(f"[阿三历练] {info}", "ERROR" if _claim_rejected_level
                    else "WARN")
                if _claim_rejected_level:
                    _claim_rejected_level = False
                    return info
                time.sleep(cycle_interval)
                continue
            log(f"[阿三历练] {info}", "SYS")
            team.record_leader_status(True)
            _team_checked = True
            _fight_via_kanda = False
            wuyi_round = auto_wuyi and round_no % wuyi_interval == 0
            repair_round = auto_repair and repair.is_due(
                win, TASK_MODE, repair_interval)
            if wuyi_round:
                debug_overlay.set_phase("自动巫医")
                ok2, info2 = _auto_wuyi(win)
                log(f"[阿三历练][巫医] {info2}", "SYS" if ok2 else "WARN")
            if repair_round:
                debug_overlay.set_phase("自动修理")
                ok3, info3 = repair.auto_repair(
                    win, TASK_MODE, prefix="阿三历练")
                log(f"[阿三历练][修理] {info3}", "SYS" if ok3 else "WARN")
        ok, info = _follow_to_done(
            win, first_items=None if repair_round else claim_items)
        completed_via_failure = False
        if not ok:
            failed_by_battle = _battle_failed_reason is not None
            if not failed_by_battle:
                img = win.capture(force_activate=False)
                pos = game_map.read_map_position(win, img=img) \
                    if img is not None else None
                if team.is_in_lunhuisi(pos):
                    _battle_failed_reason = "dead"
                    log("[阿三历练] 跟踪失败且人在轮回司，按战斗失败处理", "WARN")
                    failed_by_battle = True
            if failed_by_battle:
                _battle_failed_reason = None
                debug_overlay.set_phase("战斗失败恢复")
                status, rinfo = _recover_battle_failure(win, check_team)
                if status == "completed":
                    log(f"[阿三历练] {rinfo}", "SYS")
                    completed_via_failure = True
                elif status == "reclaim":
                    log(f"[阿三历练] {rinfo}", "SYS")
                    continue
                else:
                    log(f"[阿三历练] {rinfo}", "WARN")
                    time.sleep(cycle_interval)
                    continue
            else:
                log(f"[阿三历练] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
        if not completed_via_failure:
            if _task_still_tracked_before_return(win):
                _task_gone_last_round = False
                log("[阿三历练] 返程前复查任务仍在追踪，跳过返程继续跟踪", "WARN")
                time.sleep(cycle_interval)
                continue
            _task_gone_last_round = True
            if _fight_via_kanda:
                debug_overlay.set_phase("返程")
                ok, info = _return_to_npc(win)
                if not ok:
                    log(f"[阿三历练] {info}", "WARN")
                    time.sleep(cycle_interval)
                    continue
                _returned_last_round = True
        done += 1
        app_utils.task_progress_add(win, TASK_MODE, done)
        total = max_rounds if max_rounds > 0 else "∞"
        debug_overlay.set_progress(f"{done}/{total}")
        debug_overlay.record_round()
        log(f"[阿三历练] 本轮历练任务完成（{done}/{total}）", "SYS")
        if 0 < max_rounds <= done:
            return f"已完成 {done} 次历练任务，达到次数上限 {max_rounds}"
        if app_utils.graceful_stop_requested():
            log("[阿三历练] 收到自动关机请求，本轮返程完成后停止任务", "SYS")
            return "收到自动关机请求，本轮返程完成后停止任务"
