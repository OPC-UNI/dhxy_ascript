"""天庭降妖任务自动化（参考阿三历练，2026-12-25 第一阶段：领取 + 巫医）。

用户 2026-12-25 规则与当前实现范围：
1. 领取点：天宫 (151,114) 点击「任务」卷轴模板（复用阿三历练/抓鬼的
   zhuagui_lingqu.png）→ 弹出领取对话框。
2. 点击对话框绿色选项「为民除害，义不容辞」；任务最低 3 人，不足 3 人
   时点击后弹出「前途凶险，还是请少侠组成3人以上的队伍再来吧！」→
   点屏关闭提示；检查队伍开启时进入监控补人循环（同鬼王），关闭时本轮
   领取失败。
3. 天庭任务不一定有任务追踪（快捷寻路）；有时追踪标题为「天庭任务
   [常规玩法]」（TASK_TITLE 取「天庭任务」）。领取成功判定：追踪面板
   出现新任务为首选证据；无追踪面板时在选项点击后经过
   CLAIM_RESULT_SETTLE 宽限仍无队伍不足提示（且对话框已推进/关闭）则
   按领取对话已受理确认领取。
4. 自动巫医（天宫小地图法，用户 2026-12-25 规则）：在天宫打开小地图 →
   勾选底部「普通」筛选 → 2x OCR 画布找「超级巫医」并点击 → 游戏自动
   寻路，到达后自动弹出巫医对话框。点击后立即取消「普通」勾选并关闭
   小地图；若距离近、巫医对话框（模态）抢在关图前弹出，则跳过一切
   小地图鼠标点击（模态对话框在场时点不到小地图控件），等对话框中
   选项被处理、对话框消失后再取消「普通」/关图（共享实现在
   workflows/wuyi_flow.py 的 heal_by_minimap）。
5. 对话开打选项文案（用户 2026-12-25）：到达任务目标后看打对话框的
   绿色选项为「妖孽，看剑」——常量与 `_handle_fight_dialog` 处理器已
   按阿三历练同款预留（完整/尾部「看剑」匹配，限对话框区绿字，含 2x
   放大兜底与缓存键），待任务处理流程接入时调用。
6. 暗雷任务（用户 2026-12-25）：任务追踪中有「暗雷」时，到达目的地后
   需要先落下（飞行驭器降落）再自己走动遇敌——状态机实现在
   `src/workflows/anlei_flow.py`（`handle_anlei`，与抓鬼共享），经
   `_extra_dialog_handler` 预留为 follow extras 入口。
6.5 战后检查（用户 2026-12-25 规则）：`_on_battle_end`（供 follow
   battle_end_handler 注入）在非战败路径调用 `_handle_strip_away`
   （共享实现在 workflows/team_flow.py）：队长视角条状区暂离标记 →
   队伍信息检查 → 组号切队员 Tab 点条状区「归队」→ 等标记清除；领取前
   再检查一次兜底。
7. 返程（用户 2026-12-25）：每轮 6 次接取后使用「天庭焰光旗」返回领取
   点附近；目前缺图标模板，走背包任务储物格从下往上悬停读名查找（一般
   在最后一个物品格），命中右键使用——`_return_to_npc` 已按 ReturnFlow
   接口就绪（`item_keywords=RETURN_KEYWORDS`）。
8. 尚未接入（后续单独处理）：领取后每个天庭任务的处理方式、每轮 6 次
   接取后调用 `_return_to_npc` 的调度。当前领取成功后记录并停止本轮
   任务进程，避免空转。
"""
import re
import time

import cv2
import numpy as np
from PIL import Image

from ..core.app_utils import (human_click, human_move, log, move_away,
                              norm_text)
from ..core import app_utils
from ..device import task_tracker
from ..device import map as game_map
from ..device import team
from ..core import debug_overlay
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device import repair
from ..core.settings import (load_task_counts, load_tianting_settings,
                             load_tianting_shout_switch,
                             load_tianting_shout_text,
                             load_tianting_check_team,
                             load_tianting_auto_create_team,
                             load_tianting_auto_rejoin,
                             load_tianting_auto_kick_away,
                             load_tianting_kick_away_minutes,
                             load_tianting_auto_wuyi,
                             load_tianting_wuyi_interval,
                             load_tianting_auto_repair,
                             load_tianting_repair_interval,
                             load_tianting_tab_group)
from ..workflows.team_flow import TeamFlow
from ..workflows import team_flow
from ..workflows import claim_flow
from ..workflows import return_flow
from ..workflows import wuyi_flow  # 巫医自动医治（小地图流程）
from ..workflows import anlei_flow as _anlei  # 暗雷任务到达→降落→走位遇敌（共享）
from ..device import tab_group
from ..device.dialog_common import (DIALOG_FRAME_THRESHOLD,
                                    SCREEN_CENTER_POS,
                                    _dialog_box_items,
                                    _norm_dialog_present,
                                    click_first_green_option,
                                    dialog_frame_score,
                                    green_option_row_present)

# 任务模式与追踪面板标题（用户 2026-12-25：若存在任务追踪，标题为
# 「天庭任务[常规玩法]」）。匹配串取任务名「天庭任务」——不与其它任务
# 标题冲突；不加「常规玩法」兜底（修罗/阿三历练也带该徽标，会误命中）。
TASK_MODE = "天庭降妖"
TASK_TITLE = "天庭任务"
# has_task 兜底匹配串：暂无（任务内容文案待实机确认后补充）
TASK_FALLBACK_TEXTS = ()

# ---- 领取任务（天宫 151,114） ----
MAP_NAME = "天宫"
# 领取模板：用户 2026-12-25 指定复用阿三历练领取模板（「任务」卷轴）
LINGQU_ICON = "zhuagui_lingqu.png"
CLAIM_SPOT = (151, 114)
CLAIM_NEAR_TOLERANCE = 15
WALK_ARRIVE_TOLERANCE = 5
CLAIM_COORD = CLAIM_SPOT
# 小地图固定像素兜底（res/map_nav_affines.json 天宫：sx=2.3377/sy=-2.3358/
# ax=368.6/ay=654.0 → 368.6+2.3377*151≈722，654-2.3358*114≈388）
TIANGONG_MAP_POS = (722, 388)
CLAIM_DIALOG_OPTION = "为民除害，义不容辞"
CLAIM_OPTION_TAIL = "义不容辞"
CLAIM_OPTION_SHORT = "为民除害"
CLAIM_OPTION_NEEDLES = (norm_text(CLAIM_DIALOG_OPTION),
                        norm_text(CLAIM_OPTION_TAIL),
                        norm_text(CLAIM_OPTION_SHORT))
CLAIM_OPTION_CACHE_KEY = "tianting_claim_option"
# 领取对话框页的取消/离开选项（2026-12-25 实机原文「妖怪厉害，你另请
# 高明（取消任务）」）：诊断「验证领取任务」时点它关闭对话框而不领取；
# 点屏幕中间不能关闭该页（该 NPC 对话框需选项推进）。
CLAIM_CANCEL_OPTION = "妖怪厉害，你另请高明"
CLAIM_CANCEL_NEEDLES = (norm_text(CLAIM_CANCEL_OPTION),)
# 队伍不足 3 人提示（用户 2026-12-25 原文：「前途凶险，还是请少侠组成
# 3人以上的队伍再来吧！」；「前途凶险」作短兜底，容忍后半句 OCR 漏字）
TEAM_WARNING_TEXT = "前途凶险，还是请少侠组成3人以上的队伍再来吧"
TEAM_WARNING_TEXTS = (TEAM_WARNING_TEXT, "前途凶险")
CLAIM_TEAM_REJECT_INFO = "队伍人数不足（需 3 人以上），提示对话框已关闭"
# 选项点击后等「队伍不足提示」/追踪渲染的宽限（期内无警告且追踪未出现
# → 无追踪面板时按领取对话已受理确认领取）
CLAIM_RESULT_SETTLE = 3.0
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
_CLAIM_COUNT_RE = re.compile(re.escape("今日已完成次数") + r"\s*[:：]?\s*(\d+)")

# ---- 对话开打（到达任务目标后自动触发对话框；用户 2026-12-25 原文
#      「妖孽，看剑」；待任务处理流程接入时调用 _handle_fight_dialog） ----
FIGHT_DIALOG_OPTION = "妖孽，看剑"
FIGHT_OPTION_TAIL = "看剑"
FIGHT_OPTION_NEEDLES = (norm_text(FIGHT_DIALOG_OPTION),
                        norm_text(FIGHT_OPTION_TAIL))
FIGHT_OPTION_CACHE_KEY = "tianting_fight_option"
_fight_via_kanda = False        # 本轮战斗是否由开打对话框进入
_fight_cached_used = False      # 当前这次开打对话框出现已试过缓存点击
_battle_failed_reason = None    # None / "task"（战后任务仍在）/ "dead"（落轮回司）

# ---- 自动巫医（天宫小地图「普通」筛选 → 点「超级巫医」） ----
WUYI_MAP = MAP_NAME
WUYI_NPC = "超级巫医"
WUYI_LABEL_NEEDLES = ("超级巫医", "巫医")

# ---- 领取前队伍检查 ----
TEAM_CHECK_RETRY_INTERVAL = 10
TEAM_RECOG_RETRY_INTERVAL = 3
SHOUT_MIN_INTERVAL = 30
_shout_text = ""
_team_flow = TeamFlow(
    prefix="[天庭降妖]",
    min_members=lambda: load_tianting_settings()["min_members"],
    auto_rejoin=load_tianting_auto_rejoin, shout_text=lambda: _shout_text,
    check_retry_interval=TEAM_CHECK_RETRY_INTERVAL,
    recog_retry_interval=TEAM_RECOG_RETRY_INTERVAL,
    shout_min_interval=SHOUT_MIN_INTERVAL,
    kick_overdue=load_tianting_auto_kick_away,
    kick_timeout=lambda: load_tianting_kick_away_minutes() * 60)

# ---- 每轮接取次数（用户 2026-12-25：每轮 6 次接取后用天庭焰光旗返程） ----
CLAIM_TIMES_PER_CYCLE = 6
_accepted_in_cycle = 0

# ---- 返程（任务储物格右键「天庭焰光旗」；暂无图标模板，走背包任务储物格
#      从下往上悬停读名查找，一般命中最后一个物品格，2026-12-25 用户规则） ----
RETURN_LABEL = "天庭焰光旗"
# 悬停读名关键词（兼容「旗/棋」写法及 OCR 误读；命中即同一道具）
RETURN_KEYWORDS = ("天庭焰光旗", "天庭焰光棋", "天庭焰光")
_return_flow = None

_team_checked = False           # 首次领取成功前检查队伍一次
_task_gone_last_round = False
_returned_last_round = False
_claim_arrived_by_walk = False
_claim_task_filter_on = None
_claim_map_kept_open = False


def _in_claim_map(pos):
    return claim_flow.in_claim_map(pos, MAP_NAME)


def _near_claim_spot(pos, tolerance):
    return claim_flow.near_claim_spot(pos, MAP_NAME, CLAIM_SPOT, tolerance)


def _find_claim_option(items, img_np, needles=CLAIM_OPTION_NEEDLES):
    return claim_flow.find_claim_option(items, img_np, needles)


def _click_claim_option(win, items, img_np, learn=True):
    return claim_flow.click_claim_option(
        win, items, img_np, needles=CLAIM_OPTION_NEEDLES,
        prefix="[天庭降妖]", cache_key=CLAIM_OPTION_CACHE_KEY, learn=learn)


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
        win, pre_sig, t_opt, polls, prefix="[天庭降妖]",
        interval=claim_flow.CLAIM_VERIFY_POLL_INTERVAL,
        probe_fn=_probe_task_block)


# ---- 领取对话框（队伍不足提示 / 结果对话链关闭） ----

def _dialog_region_items(items):
    """仅取对话框区行（x≥PANEL_MAX_X），避免追踪面板内容行误命中。"""
    return [it for it in (items or [])
            if it[1][0] >= task_tracker.PANEL_MAX_X]


def _handle_team_warning(win, items, img_np):
    """队伍不足 3 人提示（用户 2026-12-25 原文）：点屏幕中间关闭。

    返回是否已处理。人数不足时选项已点击但任务不会发放，由调用方按
    检查队伍开关决定进入补人循环或本轮失败。
    """
    region_items = _dialog_region_items(items)
    if not any(_norm_dialog_present(region_items, t)
               for t in TEAM_WARNING_TEXTS):
        return False
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    move_away(win)
    log(f"[天庭降妖] 队伍人数不足（需 3 人以上），已点击屏幕中间关闭提示"
        f"对话框", "WARN")
    return True


def _claim_result_dialog_present(items):
    """领取结果/收尾对话链是否在场（限对话区任意文本行）。"""
    region_items = [it for it in (items or [])
                    if it[2] >= 0.55
                    and it[1][0] >= task_tracker.PANEL_MAX_X]
    return bool(region_items)


def _dismiss_claim_result_dialog(win, items, img_np):
    """关闭领取结果对话链当前页：有绿字选项点第一个绿字，否则点屏幕
    中间。领取选项本身仍在（对话未切换）时不点绿字选项，防把领取选项
    再点一遍，改点屏幕中间推进（同阿三历练）。绿字选项判定只用对话框
    框内行，框外世界浮字（队友/NPC 名整行绿字）不算选项（同阿三历练
    2026-12-26 空转教训）。"""
    region_items = [it for it in (items or []) if it[2] >= 0.55
                    and it[1][0] >= task_tracker.PANEL_MAX_X]
    box_items = _dialog_box_items(region_items)
    if green_option_row_present(img_np, box_items) \
            and _find_claim_option(items, img_np) is None:
        ok, txt = click_first_green_option(win, items, img_np,
                                           prefix="天庭降妖")
        if ok:
            log(f"[天庭降妖] 已点击领取结果提示选项「{txt}」", "SYS")
            return True
        log("[天庭降妖] 领取结果提示框内绿字选项无框内可点行，"
            "改点屏幕中间关闭", "WARN")
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    move_away(win)
    log("[天庭降妖] 已点击屏幕中间关闭领取结果对话框", "SYS")
    return True


def _dismiss_claim_result_dialogs(win, items=None, img_np=None, timeout=None):
    """领取确认后关闭领取结果对话链（共享实现在 claim_flow）。"""
    return claim_flow.dismiss_claim_dialogs(
        win, _claim_result_dialog_present, _dismiss_claim_result_dialog,
        items, img_np,
        timeout=(claim_flow.CLAIM_DIALOG_DISMISS_WAIT
                 if timeout is None else timeout))


def _set_claim_task_filter(state):
    global _claim_task_filter_on
    _claim_task_filter_on = state


def _mark_claim_map_kept_open():
    global _claim_map_kept_open
    _claim_map_kept_open = True


def _open_claim_map(win, pos=None):
    """地图感知导航到天宫领取点 (151,114)（共享 claim_flow）。"""
    return claim_flow.open_claim_map(
        win, pos, map_name=MAP_NAME,
        map_pos=TIANGONG_MAP_POS, prefix="[天庭降妖]",
        on_filter_state=_set_claim_task_filter,
        map_coord=CLAIM_COORD)


def _close_claim_map_before_arrival(win):
    """点完小地图目标点后关地图（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.close_claim_map_before_arrival(
        win, map_name=MAP_NAME, prefix="[天庭降妖]",
        option_needles=CLAIM_OPTION_NEEDLES,
        filter_state_fn=lambda: _claim_task_filter_on,
        on_map_kept_open=_mark_claim_map_kept_open)


def _walk_to_claim_spot(win, just_returned=False):
    """寻路到天宫领取点 (151,114) 附近（队长身份下执行）。

    已在领取点附近（±15）且领取模板可见 → 直接返回；否则打开小地图
    点领取点坐标寻路并等待到达（±5 或领取模板可见）。
    just_returned=True（返程道具刚回城，预留）：领取模板可见直接信任。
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
        log("[天庭降妖] 位置近但领取入口未出现，改走小地图重走领取点", "WARN")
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
    log("[天庭降妖] 已点击天宫小地图领取点位置，自动寻路中", "SYS")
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
            log("[天庭降妖] 已到达领取点附近（领取按钮可见）", "SYS")
            return True, "已到达领取点附近"
        if _near_claim_spot(pos, WALK_ARRIVE_TOLERANCE):
            log("[天庭降妖] 已到达领取点附近", "SYS")
            return True, "已到达领取点附近"
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            stuck.reset()
        elif stuck.feed(pos, time.time()):
            log(f"[天庭降妖] 寻路异常：位置停在 {pos[0]}[{pos[1]},{pos[2]}] 未动"
                f"（第 {stuck.retries}/{stuck.max_retries} 次），"
                f"判定寻路被取消，重新寻路", "WARN")
            ok2, info2 = _open_claim_map(win, pos)
            if ok2:
                log("[天庭降妖] 已点击天宫小地图领取点位置，重新寻路中", "SYS")
                time.sleep(1.0)
                if _close_claim_map_before_arrival(win):
                    return True, "已到达领取点附近（任务对话框已自动弹出）"
            else:
                log(f"[天庭降妖] 重新寻路失败: {info2}", "WARN")
        polls += 1
        if polls % 5 == 0:
            log(f"[天庭降妖] 前往领取点中... 当前位置: {pos or '识别失败'}",
                "INFO")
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
        win, prefix="[天庭降妖]", map_name=MAP_NAME,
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
        win, log_tag="[天庭降妖]", option_needles=CLAIM_OPTION_NEEDLES,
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


def _claim_task(win, allow_fill=False, create_team_if_missing=False,
                ignore_existing=False):
    """在天宫领取点附近领取天庭降妖任务（前提：已走到领取点附近）。

    点击领取模板 → 对话框点「为民除害，义不容辞」→ 校验：
    - 队伍不足 3 人提示 → 关提示；检查队伍开启时进入监控补人循环
    - 追踪面板出现「天庭任务」→ 领取成功，关闭结果对话链
    - 无任务追踪（无快捷寻路）→ 选项点击后宽限期内无警告且对话框已
      推进/关闭 → 按领取对话已受理确认领取
    返回 (ok, 描述, 校验帧)。
    """
    global _claim_map_kept_open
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
            return False, "任务追踪中仍有天庭任务，跳过领取（续跑跟踪）", None
    auto_dialog_ok = _claim_arrived_by_walk \
        and _claim_task_filter_on is not False
    seen = None
    if auto_dialog_ok:
        seen = claim_flow.wait_auto_claim_dialog(win, CLAIM_OPTION_NEEDLES)
        if seen is not None:
            log("[天庭降妖] 小地图走位到达后任务对话框已自动弹出，"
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
            win, CLAIM_OPTION_CACHE_KEY, "领取选项", prefix="[天庭降妖] ")
    claimed = False
    clicked_option = False
    if not used_cached:
        if seen is not None:
            items, img_np = seen
            if _handle_team_warning(win, items, img_np):
                if allow_fill:
                    log("[天庭降妖] 领取被拒：队伍人数不足（需 3 人以上），"
                        "进入监控补人循环", "WARN")
                    _monitor_team_and_fill(
                        win, create_if_missing=create_team_if_missing)
                    return False, "队伍已补齐（监控循环判定），下轮重试领取", None
                return False, CLAIM_TEAM_REJECT_INFO, None
            claimed = _click_claim_option(win, items, img_np)
            if claimed:
                clicked_option = True
                t_opt = time.time()
        polls = 0
        deadline = time.time() + CLAIM_DIALOG_TIMEOUT
        while not claimed and time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.3)
                continue
            if is_in_battle_frame(img):
                time.sleep(0.5)
                continue
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            if _handle_team_warning(win, items, img_np):
                if allow_fill:
                    log("[天庭降妖] 领取被拒：队伍人数不足（需 3 人以上），"
                        "进入监控补人循环", "WARN")
                    _monitor_team_and_fill(
                        win, create_if_missing=create_team_if_missing)
                    return False, "队伍已补齐（监控循环判定），下轮重试领取", None
                return False, CLAIM_TEAM_REJECT_INFO, None
            claimed = _click_claim_option(win, items, img_np)
            if claimed:
                clicked_option = True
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
    # 点击证据：确实点到过绿色选项，或缓存盲点后见到标准对话框模板
    # （used_cached 路径）。无证据时不走「对话框已受理」兜底。
    dialog_evidence = clicked_option
    option_gone_at = None
    accepted_dialog = False
    track_gate = task_tracker.TrackGate(min_interval=0.0)
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        polls += 1
        need_dialog = polls <= 1 or used_cached
        if not need_dialog and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            need_dialog = True
        if need_dialog and used_cached:
            dialog_evidence = True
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
            # 任务进追踪即确认领取（对齐修罗/抓鬼/阿三历练）
            found_frame = (items, img_np)
            break
        if _handle_team_warning(win, items, img_np):
            if allow_fill:
                log("[天庭降妖] 领取被拒：队伍人数不足（需 3 人以上），"
                    "进入监控补人循环", "WARN")
                _monitor_team_and_fill(
                    win, create_if_missing=create_team_if_missing)
                return False, "队伍已补齐（监控循环判定），下轮重试领取", None
            return False, CLAIM_TEAM_REJECT_INFO, None
        if dialog_evidence:
            dialog_lines = [it for it in items
                            if it[2] >= 0.55
                            and it[1][0] >= task_tracker.PANEL_MAX_X]
            option_here = need_dialog and _find_claim_option(
                items, img_np) is not None
            if option_here:
                option_gone_at = None
                if used_cached:
                    app_utils.fixed_pos_clear(CLAIM_OPTION_CACHE_KEY)
                    log("[天庭降妖] 缓存坐标未点中领取选项（选项仍在），"
                        "清除缓存改识别补点", "WARN")
                    _click_claim_option(win, items, img_np, learn=False)
                    used_cached = False
                    clicked_option = True
                    dialog_evidence = True
                else:
                    # 选项仍在（点击未生效）：识别补点一次
                    if _click_claim_option(win, items, img_np):
                        clicked_option = True
                        dialog_evidence = True
                        t_opt = time.time()
            elif not need_dialog or dialog_lines:
                # 对话框已消失，或对话区已读到文本但无领取选项：
                # 宽限 CLAIM_RESULT_SETTLE 防队伍不足提示页渲染滞后
                if option_gone_at is None:
                    option_gone_at = time.time()
                elif time.time() - option_gone_at >= CLAIM_RESULT_SETTLE:
                    accepted_dialog = True
                    break
        if count is None and need_dialog:
            raw_count = re.sub(r"\s", "", "".join(
                t for t, r, s in items
                if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X))
            m = _CLAIM_COUNT_RE.search(raw_count)
            if m:
                count = int(m.group(1))
                log(f"[天庭降妖] 今日已完成次数：{count}", "SYS")
        if polls >= 2 \
                and not task_tracker.has_task_in(
                    items, img_np, TASK_TITLE, TASK_FALLBACK_TEXTS) \
                and task_tracker.panel_visible(img=img) \
                and _task_in_tracker_zoom(img):
            log("[天庭降妖] 任务块 2x 重识别检出任务", "SYS")
            img2 = win.capture(force_activate=False)
            if img2 is not None:
                items, img_np = task_tracker.ocr_follow(img2)
                found_frame = (items, img_np)
                break
        _claim_verify_wait(win, pre_sig, t_opt, polls)
    if found_frame is not None:
        _dismiss_claim_result_dialogs(win, found_frame[0], found_frame[1])
        tail = f"（今日已完成次数：{count}）" if count is not None else ""
        return True, f"天庭任务已领取{tail}", found_frame
    if accepted_dialog:
        _dismiss_claim_result_dialogs(win)
        log("[天庭降妖] 未检测到任务追踪（无快捷寻路），"
            "按领取对话框已受理确认领取", "SYS")
        tail = f"（今日已完成次数：{count}）" if count is not None else ""
        return True, f"天庭任务已领取（按领取对话框确认）{tail}", None
    if used_cached:
        app_utils.fixed_pos_clear(CLAIM_OPTION_CACHE_KEY)
        log("[天庭降妖] 缓存坐标点击后任务未进追踪，已清除领取选项缓存"
            "（下一轮识别重学）", "WARN")
    ok2, info2 = _relocate_to_claim_spot(win)
    if not ok2:
        log(f"[天庭降妖] {info2}", "WARN")
    elif task_tracker.has_new_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                                   pre_sig):
        log("[天庭降妖] 重走领取点后新任务已出现在追踪面板", "SYS")
        return True, "天庭任务已领取", None
    try:
        titles = [t["title"] for t in task_tracker.read_tasks(win)]
        log(f"[天庭降妖] 验证失败，追踪面板当前标题: "
            f"{' / '.join(titles) if titles else '(无标题行)'}", "WARN")
    except Exception:
        pass
    return False, "已点击领取选项，但未确认到领取成功（重走领取点后仍无）", None


_fight_fb_last_at = 0.0


def _fight_row_match(items, img_np):
    """对话框区绿色开打选项行（完整「妖孽，看剑」→尾部「看剑」）。"""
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
            log(f"[天庭降妖] 开打选项区域 OCR 漏检，2x 放大重识别后已点击 "
                f"「{txt}」@({cx},{cy})", "INFO")
            app_utils.fixed_pos_set(FIGHT_OPTION_CACHE_KEY, win, cx, cy)
            move_away(win)
            return True
    return False


def _handle_fight_dialog(win, items, img_np):
    """对话开打：出现对话框 → 点击绿色选项「妖孽，看剑」进入战斗。

    点击成功即标记本轮战斗由开打对话框进入。限定对话框区域
    （x≥PANEL_MAX_X），避免误点追踪面板绿字链接；区域 OCR 漏检时走
    2x 放大兜底（同阿三历练）。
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
            win, FIGHT_OPTION_CACHE_KEY, "「妖孽，看剑」",
            prefix="[天庭降妖] "):
        _fight_cached_used = True
        _fight_via_kanda = True
        return True
    txt, rect = matched
    cx, cy = task_tracker.green_text_center(
        img_np, rect, prefer_underline=False)
    human_click(win, cx, cy)
    log(f"[天庭降妖] 已点击「{txt}」进入战斗", "SYS")
    app_utils.fixed_pos_set(FIGHT_OPTION_CACHE_KEY, win, cx, cy)
    _fight_via_kanda = True
    return True


def _open_task_box(win):
    return return_flow.open_task_box(win, "[天庭降妖]")


def _get_return_flow():
    global _return_flow
    if _return_flow is None:
        _return_flow = return_flow.ReturnFlow(
            prefix="[天庭降妖]", item_icon=None, item_label=RETURN_LABEL,
            target_label=MAP_NAME, success_info="已使用天庭焰光旗返程",
            open_box=lambda win: _open_task_box(win),
            open_box_retries=1, read_position=True, pos_poll_interval=0.5,
            preflight=None, template_exists=None,
            close_optimized=True, close_failure_detail=True,
            bag_closed_label=RETURN_LABEL, item_keywords=RETURN_KEYWORDS)
    return _return_flow


def _return_to_npc(win):
    """任务储物格右键「天庭焰光旗」返回天宫领取点附近。"""
    return _get_return_flow().run(win)


def _handle_strip_away(win, img=None, stage=""):
    """条状区暂离检测 → 队伍信息检查 → 组号切 Tab 点归队 → 等归队生效。

    触发点：战斗结束胜利路径（_on_battle_end）与领取任务前（run_loop）。
    共享实现在 workflows/team_flow.py；返回 (是否检测到暂离, 描述)。
    """
    return team_flow.handle_strip_away(
        win, prefix="天庭降妖", stage=stage, img=img,
        is_battle_fn=is_in_battle_frame)


def _on_battle_end(win, img=None):
    """战斗结束回调（供 follow battle_end_handler 注入）：天庭战后检查。

    用户 2026-12-25 规则：天庭任务需要有战后检查（组号暂离/归队）。
    1. 战斗结束后落在轮回司 → 判定战斗失败（_battle_failed_reason="dead"，
       跳过战后暂离检查；失败恢复走回领取点后由领取前检查兜底）。
    2. 由开打对话框进入且战斗结束后任务仍在追踪（复核一次）→
       _battle_failed_reason="task"。
    3. 其余（胜利/未判失败）→ 条状区暂离检测与组号归队
       （_handle_strip_away stage="战后"）：队长视角条状区暂离标记 →
       队伍信息检查 → 组号切队员 Tab 点条状区「归队」→ 等标记清除。
    返回 True 表示已判定战斗失败（调用方按失败处理），False 正常结束。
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
        log(f"[天庭降妖] 战斗结束落点在轮回司 "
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
                log("[天庭降妖] 战斗结束但任务仍在追踪面板，判定战斗失败",
                    "WARN")
                return True
    _handle_strip_away(win, img=img, stage="战后")
    return False


def _handle_anlei_dialog(win, items, img_np=None):
    """暗雷任务到达目的地后：降落 → 右键点地面走动遇敌（预留 follow extras）。"""
    return _anlei.handle_anlei(win, items, tag="[天庭降妖]")


def _extra_dialog_handler(win, items, img_np):
    """follow extras 预留：暗雷到达/降落/走位 → 看打对话框「妖孽，看剑」。

    战后组号暂离检查由 follow 的 battle_end_handler=_on_battle_end 触发
    （见 `_follow_to_done` 预留，接入任务跟踪时一并传入）。
    """
    if _handle_anlei_dialog(win, items, img_np):
        return True
    if _handle_fight_dialog(win, items, img_np):
        return True
    return False


def _task_absent_in_frame(img):
    """单帧判定追踪面板已无天庭任务（共享实现在 task_tracker）。"""
    return task_tracker.task_absent_in_frame(
        img, TASK_TITLE, TASK_FALLBACK_TEXTS)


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
    """自动巫医：天宫小地图勾「普通」→ 点「超级巫医」（到达自动弹框）。

    组号模式成功后遍历队员 Tab 点击各自自动弹出的巫医对话框。
    """
    ok, info = wuyi_flow.heal_by_minimap(
        win, prefix="[天庭降妖]", map_name=WUYI_MAP, npc_name=WUYI_NPC,
        label_needles=WUYI_LABEL_NEEDLES)
    if ok and tab_group.active():
        tab_group.member_wuyi_pass(win)
    return ok, info


def _build_shout_text(template=None):
    if template is None:
        template = load_tianting_shout_text()
    return template


def _handle_claimed_task(win, claim_items=None):
    """领取成功后的任务处理入口（各天庭任务处理方式后续单独接入）。

    当前版本只实现领取与巫医流程：记录本轮已接取次数并返回 "unsupported"，
    调用方据结束原因停止本轮任务进程（不误计完成次数）。
    """
    global _accepted_in_cycle
    _accepted_in_cycle = _accepted_in_cycle % CLAIM_TIMES_PER_CYCLE + 1
    log(f"[天庭降妖] 已接取天庭任务（本轮第 {_accepted_in_cycle}/"
        f"{CLAIM_TIMES_PER_CYCLE} 次）；后续任务处理流程（每个任务单独"
        f"处理）与天庭焰光棋返程尚未接入", "WARN")
    return "unsupported"


def verify_claim_flow(win):
    """验证天庭降妖领取链路（诊断页按钮，不改变任务状态）。

    与领取流程一致、时序无额外延时：走位到天宫领取点 (151,114) → 点击
    领取任务模板打开对话框 → 定位绿色领取选项「为民除害，义不容辞」
    （仅移动鼠标定位，不点击——点击即领取/触发队伍不足提示）→ 点屏幕
    中间关闭对话框。不领取任务、不检查队伍（单人也可验证）。
    返回 (是否成功, 描述)。
    """
    tag = "[天庭降妖][验证]"
    if is_in_battle(win):
        return False, "战斗中，无法验证领取"
    ok, info = _walk_to_claim_spot(win)
    if not ok:
        return False, f"走位失败: {info}"
    ok, info, _src2, _pt2, seen = _click_entry_ensuring_dialog(win)
    if not ok:
        return False, info
    if seen is not None:
        items, img_np = seen
    else:
        img = win.capture(force_activate=False)
        if img is None:
            return False, "截图失败"
        items, img_np = game_map.ocr_regions(
            img, (task_tracker.DIALOG_REGION,))
    found = _find_claim_option(items, img_np)
    if found is None:
        return False, "领取对话框已出现，但未识别到绿色领取选项"
    cx, cy, txt, fallback, _cacheable = found
    human_move(win.rect.left + cx, win.rect.top + cy)  # 仅定位，不点击
    suffix = "（兜底匹配）" if fallback else ""
    log(f"{tag} 已定位领取选项「{txt}」@({cx},{cy}){suffix}，仅定位不点击",
        "SYS")
    # 关闭对话框：该对话框点屏幕中间不推进（2026-12-25 实机），点 NPC 的
    # 取消选项「妖怪厉害，你另请高明（取消任务）」关闭（未领取任务）。
    cancel = claim_flow.find_claim_option(
        items, img_np, CLAIM_CANCEL_NEEDLES)
    if cancel is not None:
        ccx, ccy, ctxt, _cfb, _ccache = cancel
        human_click(win, ccx, ccy)
        log(f"{tag} 已点击取消选项「{ctxt}」关闭领取对话框（未领取任务）",
            "SYS")
        return True, (f"领取链路正常（选项「{txt}」已定位；已点取消选项"
                      f"「{ctxt}」关闭对话框，未领取任务）")
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    log(f"{tag} 未识别到取消选项，已点击屏幕中间关闭领取对话框（未领取任务）",
        "WARN")
    return True, f"领取链路正常（选项「{txt}」已定位，未领取任务）"


def verify_wuyi_flow(win):
    """验证天庭降妖巫医流程（诊断页按钮，不改变任务状态）。

    与 _auto_wuyi 同一链路（天宫小地图勾「普通」→ 2x OCR 点「超级巫医」
    → 自动寻路到达后自动弹出巫医对话框 → 点击「全部医治和修复」并清理
    「普通」/小地图，模态对话框抢先弹出时跳过小地图点击）。主进程没有
    战斗线程：heal_by_minimap 在对话框出现后用自身兜底逻辑点击选项，
    与任务进程中战斗线程点击等效。返回 (是否成功, 描述)。
    """
    # 主进程没有战斗线程：对话框出现当帧直接点击选项（不空等 5s 宽限）
    return wuyi_flow.heal_by_minimap(
        win, prefix="[天庭降妖][验证]", map_name=WUYI_MAP, npc_name=WUYI_NPC,
        label_needles=WUYI_LABEL_NEEDLES, self_handle_grace=0.0)


def run_loop(win, cycle_interval=1.0):
    """天庭降妖主循环（当前阶段：领取 + 巫医）。

    结束条件：完成任务次数达到设置上限，或领取成功后后续任务处理尚未
    接入（返回说明）。返回结束原因描述。
    """
    global _team_checked, _task_gone_last_round, _returned_last_round, \
        _shout_text, _accepted_in_cycle, _battle_failed_reason, \
        _fight_via_kanda, _fight_cached_used
    _team_checked = False
    _task_gone_last_round = False
    _returned_last_round = False
    _accepted_in_cycle = 0
    _battle_failed_reason = None
    _fight_via_kanda = False
    _fight_cached_used = False
    max_rounds = load_task_counts().get(TASK_MODE, 0)
    log(f"[天庭降妖] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}",
        "SYS")
    check_team = load_tianting_check_team()
    auto_wuyi = load_tianting_auto_wuyi()
    wuyi_interval = max(1, load_tianting_wuyi_interval())
    log(f"[天庭降妖] 自动巫医: {'开' if auto_wuyi else '关'}"
        + (f"（每 {wuyi_interval} 轮，{WUYI_MAP}小地图「{WUYI_NPC}」）"
           if auto_wuyi else ""), "SYS")
    auto_repair = load_tianting_auto_repair()
    repair_interval = max(1, load_tianting_repair_interval())
    log(f"[天庭降妖] 自动修理装备: {'开' if auto_repair else '关'}"
        + (f"（每 {repair_interval} 场战斗）" if auto_repair else ""), "SYS")
    log(f"[天庭降妖] 检查队伍: "
        f"{'开（领取前检查队伍）' if check_team else '关（跳过队伍检查，直接领取）'}",
        "SYS")
    auto_kick = load_tianting_auto_kick_away()
    auto_kick_txt = (f"开（{load_tianting_kick_away_minutes()} 分钟未归队请离）"
                     if auto_kick else "关（不自动请离，组号队员归队照常）")
    log(f"[天庭降妖] 暂离超时自动请离: {auto_kick_txt}", "SYS")
    _shout_text = _build_shout_text() if load_tianting_shout_switch() else ""
    if _shout_text:
        log(f"[天庭降妖] 缺人自动喊话: 开（{_shout_text}，"
            f"最短间隔 {SHOUT_MIN_INTERVAL}s）", "SYS")
    auto_create = load_tianting_auto_create_team()
    log(f"[天庭降妖] 自动创建队伍: "
        f"{'开（无队伍时任务开始自动创建）' if auto_create else '关'}", "SYS")
    pending_apply_clear = True
    if not is_in_battle(win):
        pending_apply_clear = False
        hit, apply_clear_info = team.clear_pending_apply(win)
        if hit:
            log(f"[天庭降妖] 启动清场: {apply_clear_info}", "SYS")
    else:
        log("[天庭降妖] 战斗中，申请待处理态清场顺延至战斗结束", "INFO")
    pending_create = auto_create
    create_defer_logged = False
    if pending_create and not check_team:
        if not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        else:
            create_defer_logged = True
            log("[天庭降妖] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
    done = app_utils.task_progress_done(win, TASK_MODE)
    if done:
        log(f"[天庭降妖] 恢复当天进度: 已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[天庭降妖] 当天进度已达上限 {done}/{max_rounds}，无需再执行",
            "SYS")
        return f"已完成 {done} 次天庭降妖任务，达到次数上限 {max_rounds}"
    tab_group.init_task(win, TASK_MODE, load_tianting_tab_group())
    group_leader_confirmed = False
    group_team_count = None
    group_min_members = None
    if tab_group.active():
        if not check_team:
            log("[天庭降妖] 组号模式要求开启「检查队伍」开关（天庭降妖设置），"
                "停止任务，请开启后重新启动", "ERROR")
            return "组号模式：请先在天庭降妖设置开启「检查队伍」开关后重新启动"
        ok_leader, leader_info, panel_names = tab_group.startup_check(
            win, create_if_missing=pending_create)
        pending_create = False
        if not ok_leader:
            if "未组队" in leader_info:
                tab_group.deactivate_group(reason=leader_info)
                log(f"[天庭降妖] {leader_info}，组号降级为普通非队长模式继续运行",
                    "WARN")
            else:
                log(f"[天庭降妖] {leader_info}，停止任务（组号模式要求队长带队，"
                    "请在队长 Tab 下启动）", "ERROR")
                return f"组号模式：{leader_info}，请在队长 Tab 下启动任务"
        else:
            missing, member_info = tab_group.startup_member_check(
                win, panel_names)
            if missing:
                names = "、".join(f"{m['name']}({m['id']})" for m in missing)
                log(f"[天庭降妖] 组号队员 {names} 未设置战斗动作，停止任务"
                    f"（请在「组号」设置面板设置后重新启动）", "ERROR")
                return (f"组号模式：请在「组号」设置面板为 {names} "
                        "设置战斗动作后重新启动")
            log(f"[天庭降妖] 组号启动检查: {member_info}", "SYS")
            team.record_leader_status(True)
            group_leader_confirmed = True
            group_team_count = tab_group.startup_team_count(panel_names)
            group_min_members = load_tianting_settings()["min_members"]
            if group_team_count is not None:
                log(f"[天庭降妖] 组号启动检查：队伍面板可读成员 {group_team_count} 人"
                    f"（人数下限，满 {group_min_members} 人免首次领取前队伍检查）",
                    "INFO")
            acts = tab_group.leader_battle_actions()
            log(f"[天庭降妖] 组号队长战斗动作: 人物 {acts['char']}，"
                f"召唤兽 {acts['beast']}", "SYS")
    round_no = 0
    while True:
        # 组号护栏：pass 切回失败残留自动切回；用户手动切到队员 Tab 只
        # 等待（不抢切回），等待期间不计轮次、不刷轮次日志
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            time.sleep(cycle_interval)
            continue
        round_no += 1
        log(f"[天庭降妖] ==== 第 {round_no} 轮 ====", "SYS")
        if pending_apply_clear and not is_in_battle(win):
            pending_apply_clear = False
            hit, apply_clear_info = team.clear_pending_apply(win)
            if hit:
                log(f"[天庭降妖] 启动清场: {apply_clear_info}", "SYS")
        if pending_create and not check_team and not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        elif pending_create and not check_team and not create_defer_logged:
            create_defer_logged = True
            log("[天庭降妖] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
        claim_items = None
        repair_round = False
        if _task_gone_last_round:
            task_present = False
        else:
            task_present = _task_state(win)
        if task_present:
            log("[天庭降妖] 任务追踪中已有天庭任务，直接跟踪", "SYS")
            team.record_leader_status(True)
            _team_checked = True
        else:
            if _task_gone_last_round:
                _task_gone_last_round = False
                log("[天庭降妖] 上一轮已确认任务完成，跳过任务检查，直接领取",
                    "INFO")
            # 领取前暂离检查（战斗结束检查的兜底，避免暂离遗漏）
            _handle_strip_away(win, stage="领取前")
            just_returned = _returned_last_round
            _returned_last_round = False
            pre_status = None
            if check_team and not _team_checked:
                if group_leader_confirmed:
                    if group_team_count is not None \
                            and group_team_count >= group_min_members:
                        pre_status = "ready"
                        log(f"[天庭降妖] 组号启动检查已确认队伍 {group_team_count}/"
                            f"{group_min_members} 人，跳过首次领取前队伍检查",
                            "SYS")
                    elif group_team_count is not None:
                        log(f"[天庭降妖] 组号启动检查读到 {group_team_count}/"
                            f"{group_min_members} 人，走位后进入监控循环补人",
                            "SYS")
                    else:
                        log("[天庭降妖] 组号启动检查已确认队长（人数未读到），"
                            "走位后进入监控循环检查", "SYS")
                else:
                    img0 = win.capture(force_activate=False)
                    pos0 = game_map.read_map_position(win, img=img0) \
                        if img0 is not None else None
                    frame0 = cv2.cvtColor(np.asarray(img0), cv2.COLOR_RGB2BGR) \
                        if img0 is not None else None
                    at_spot = _in_claim_map(pos0) \
                        and _near_claim_spot(pos0, CLAIM_NEAR_TOLERANCE) \
                        or (frame0 is not None
                            and (pos0 is None or pos0[0].strip() == MAP_NAME)
                            and game_map.match_frame_np(
                                frame0, LINGQU_ICON) is not None)
                    if not at_spot:
                        while True:
                            status, info = _check_team_with_retry(
                                win, create_if_missing=pending_create,
                                away_handling=True)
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
                            log(f"[天庭降妖] {info}（瞬态失败，"
                                f"{interval}s 后原地重查）", "WARN")
                            time.sleep(interval)
            elif pending_create and not is_in_battle(win):
                pending_create = False
                _auto_create_team_once(win)
            debug_overlay.set_phase("前往领取点")
            ok, info = _walk_to_claim_spot(win, just_returned=just_returned)
            if not ok:
                log(f"[天庭降妖] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            if not check_team:
                team.record_leader_status(True)
            if check_team and not _team_checked:
                if pre_status == "ready":
                    log("[天庭降妖] 走位前队伍检查已通过（人数满足），直接领取",
                        "SYS")
                else:
                    if pre_status == "wait":
                        _team_flow.wait_apply_pending(
                            win, TEAM_CHECK_RETRY_INTERVAL)
                    debug_overlay.set_phase("检查队伍")
                    log("[天庭降妖] 首次领取前进入队伍监控循环（缺人自动补）",
                        "SYS")
                    _monitor_team_and_fill(
                        win, create_if_missing=pending_create)
                    pending_create = False
                    log("[天庭降妖] 队伍人数满足要求，开始领取", "SYS")
            debug_overlay.set_phase("领取任务")
            ok, info, claim_items = _claim_task(
                win, allow_fill=check_team,
                create_team_if_missing=pending_create)
            if not ok:
                log(f"[天庭降妖] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            log(f"[天庭降妖] {info}", "SYS")
            team.record_leader_status(True)
            _team_checked = True
            wuyi_round = auto_wuyi and round_no % wuyi_interval == 0
            repair_round = auto_repair and repair.is_due(
                win, TASK_MODE, repair_interval)
            if wuyi_round:
                debug_overlay.set_phase("自动巫医")
                ok2, info2 = _auto_wuyi(win)
                log(f"[天庭降妖][巫医] {info2}", "SYS" if ok2 else "WARN")
            if repair_round:
                debug_overlay.set_phase("自动修理")
                ok3, info3 = repair.auto_repair(
                    win, TASK_MODE, prefix="天庭降妖")
                log(f"[天庭降妖][修理] {info3}", "SYS" if ok3 else "WARN")
        status = _handle_claimed_task(win, claim_items)
        if status == "unsupported":
            return ("天庭任务已领取；领取与巫医流程已实现，后续每个任务的"
                    "处理方式及天庭焰光棋返程待接入")
