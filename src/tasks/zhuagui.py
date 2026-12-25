"""抓鬼任务自动化（模式基本同修罗，2026-12-22 免费版实机验证流程）。

流程：续跑检查 → 地府 (36,54) 点领取模板 zhuagui_lingqu.png
→ 对话框点「我来帮你（支持伙伴助战）」→ 校验「抓鬼任务」进追踪面板
→ 点击追踪绿色下划线目标名自动寻路 → 到达后对话框点「妖孽，受死吧」
开打 → battle.watch_loop 自动战斗 → 任务消失后背包任务储物格右键
「三界符」回地府 → 再领循环（次数上限结束）。

一轮 7 杀（用户 2026-12-25 确认）：每杀完一场任务追踪会更新到下一处
目标（「请前往…捉拿…」签名变化），follow 继续点新目标名寻路开打，
依次杀完 7 次、任务消失才算本轮完成、才使用三界符返程。因此「战后
任务仍在追踪」是多杀正常推进、不是战败信号（战败只认落轮回司）。

返程落点（用户 2026-12-25）：三界符也可能返回到长安 (447,23) 附近，
那里同样有领取模板（任务卷轴），找到模板即可领取。

暗雷任务（用户 2026-12-25）：任务追踪中有「暗雷」关键字时，到达目的地
后不是对话开打，而是先落下（飞行驭器降落）再自己走动（右键点地面）
遇敌——共享状态机 `workflows/anlei_flow.py`（与天庭降妖共用），经
follow extras 在开打对话框处理之前运行；暗雷动作命中也置位本轮开打
进入标记（整轮完成/任务消失后同样用三界符返程）。

战斗失败（落轮回司）→ 队长地图寻路走回地府领取点直接重新领取
（**无取消任务流程**，用户 2026-12-22 确认），非队长转
保持模式 + 自动归队。自动巫医走洛阳城共享流程（wuyi_flow）；自动修理
复用 repair；「兼容无快捷寻路」仅预留开关（手动寻路链路二期实现）。
"""
import re
import time

import cv2
import numpy as np
from PIL import Image  # 对话框区域 2x 放大重识别（开打选项 OCR 漏检兜底）

from ..core.app_utils import (human_click, log, move_away, norm_text)
from ..core import app_utils
from ..device import task_tracker
from ..device import map as game_map
from ..device import team
from ..core import debug_overlay
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device import repair
from ..core.settings import (load_task_counts, load_zhuagui_settings,
                             load_zhuagui_shout_switch,
                             load_zhuagui_shout_text,
                             load_zhuagui_check_team,
                             load_zhuagui_auto_create_team,
                             load_zhuagui_auto_rejoin,
                             load_zhuagui_auto_kick_away,
                             load_zhuagui_kick_away_minutes,
                             load_zhuagui_auto_wuyi,
                             load_zhuagui_wuyi_interval,
                             load_zhuagui_auto_repair,
                             load_zhuagui_repair_interval,
                             load_zhuagui_tab_group,
                             load_zhuagui_manual_nav)
from ..workflows.team_flow import TeamFlow
from ..workflows import return_flow
from ..workflows import claim_flow
from ..workflows import wuyi_flow  # 洛阳城巫医自动医治（跨任务共享）
from ..workflows import anlei_flow as _anlei  # 暗雷任务到达→降落→右键走位遇敌
from ..device import tab_group
from ..device.dialog_common import (PositionStillness,
                            DIALOG_FRAME_THRESHOLD,
                            SCREEN_CENTER_POS,
                            _click_green_option_once,
                            _norm_dialog_present,
                            dialog_frame_score)

# 任务模式与追踪面板标题（2026-12-22 实机：追踪标题「抓鬼任务[日常任务]」，
# 经典版为「抓鬼任务[常规玩法]」——匹配串只取任务名，两版本都命中）
TASK_MODE = "抓鬼"
TASK_TITLE = "抓鬼任务"
# has_task 兜底匹配串：标题整行被区域 OCR 漏检时用内容链接行
# 「请前往…场景，捉拿…」（仅抓鬼任务内容含「捉拿」）
TASK_FALLBACK_TEXTS = ("捉拿",)
# 多杀轮次进度签名（用户 2026-12-25）：一轮 7 杀每杀完一场任务追踪
# 更新到下一处目标。默认签名（标题+首行）的长固定前缀把目标变化稀释进
# 相似阈值 0.8（同地图换目标只差 1~2 字，相似度 ≥0.92 被当 OCR 抖动
# 过滤，follow 不点新链接）——改用任务内容行归一签名（剥掉标题，按
# 视觉行合并碎片），阈值 0.9：2 字变化（~0.86-0.89）检出、1 字 OCR
# 误读（~0.93-0.94）仍过滤（同五环 0.9 校准口径）。
TRACK_SIGNATURE_RATIO = 0.9
_SIG_DIGITS_ONLY_RE = re.compile(r"^\d+$")

# ---- 领取任务（地府 36,54 钟馗） ----
DIFU = "地府"
# 返程落点二（用户 2026-12-25）：三界符也可能返回到长安 (447,23) 附近，
# 那里同样有领取模板（任务卷轴），找到模板即可领取。
ALT_MAP = "长安"
ALT_CLAIM_SPOT = (447, 23)
# 抓鬼领取模板（用户 2026-12-22 提供的「任务」卷轴素材 40x19 RGB）
LINGQU_ICON = "zhuagui_lingqu.png"
CLAIM_SPOT = (36, 54)
CLAIM_NEAR_TOLERANCE = 15
WALK_ARRIVE_TOLERANCE = 5
CLAIM_COORD = CLAIM_SPOT
# 小地图固定像素兜底（res/map_nav_affines.json 地府内置标定换算：
# 338.1+4.8649*36≈513，648.6-4.8571*54≈386；坐标标定路径失败时回退）
DIFU_MAP_POS = (513, 386)
CLAIM_DIALOG_OPTION = "我来帮你（支持伙伴助战）"  # 2026-12-22 实机 OCR 原文
CLAIM_OPTION_TAIL = "我来帮你"                  # 换行/漏字兜底
CLAIM_OPTION_NEEDLES = (norm_text(CLAIM_DIALOG_OPTION),
                        norm_text(CLAIM_OPTION_TAIL))
CLAIM_OPTION_CACHE_KEY = "zhuagui_claim_option"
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
# 队伍不足提示/确认弹窗文案：TODO 待经典版实机校准（默认最少 5 人时
# 监控循环补满才领取，不会触发；留空表示不做该弹窗处理）
TEAM_WARNING_TEXT = ""
TEAM_CONFIRM_TEXT = ""
TEAM_CONFIRM_ACCEPT = "确定"
TEAM_CONFIRM_DECLINE = "我再想想"
_CLAIM_COUNT_RE = re.compile(re.escape("今日已完成次数") + r"\s*[:：]?\s*(\d+)")

# ---- 领取前队伍检查 ----
TEAM_CHECK_RETRY_INTERVAL = 10
TEAM_RECOG_RETRY_INTERVAL = 3
SHOUT_MIN_INTERVAL = 30
_shout_text = ""
_team_flow = TeamFlow(
    prefix="[抓鬼]",
    min_members=lambda: load_zhuagui_settings()["min_members"],
    auto_rejoin=load_zhuagui_auto_rejoin, shout_text=lambda: _shout_text,
    check_retry_interval=TEAM_CHECK_RETRY_INTERVAL,
    recog_retry_interval=TEAM_RECOG_RETRY_INTERVAL,
    shout_min_interval=SHOUT_MIN_INTERVAL,
    kick_overdue=load_zhuagui_auto_kick_away,
    kick_timeout=lambda: load_zhuagui_kick_away_minutes() * 60)

# ---- 对话开打（寻路到达后出现对话框；等价修罗看打） ----
FIGHT_DIALOG_OPTION = "妖孽，受死吧"  # 2026-12-22 实机 OCR 原文
FIGHT_OPTION_CACHE_KEY = "zhuagui_fight_option"
_fight_via_kanda = False        # 本轮战斗是否由「妖孽，受死吧」进入（决定战后返程）
_fight_cached_used = False      # 当前这次开打对话框出现已试过缓存点击
_battle_failed_reason = None    # None / "dead"（落轮回司；多杀轮次任务仍在属正常）
_battle_recovery_pending = False
_reclaim_after_failure = False  # 战斗失败恢复后下一轮跳过续跑检查直接重领
_rejoin_deferred = False        # 战斗失败后队员归队推迟（与修罗同款）
_team_checked = False           # 首次领取成功前检查队伍一次
_task_gone_last_round = False
_returned_last_round = False
_claim_arrived_by_walk = False
_claim_task_filter_on = None
_claim_map_kept_open = False
_arrival_still = PositionStillness()
_lunhuisi_retry_count = 3

# ---- 返程（任务储物格 → 三界符右键 → 回地府；共享 return_flow） ----
RETURN_ICON = "zhuagui_huichengfu.png"
RETURN_LABEL = "三界符"
_return_flow = return_flow.ReturnFlow(
    prefix="[抓鬼]", item_icon=RETURN_ICON,
    item_label=RETURN_LABEL, target_label="地府/长安",
    success_info="已返程（地府或长安落点）",
    open_box=lambda win: _open_task_box(win),
    open_box_retries=1, read_position=True, pos_poll_interval=0.5,
    close_optimized=True, close_failure_detail=True,
    bag_closed_label=RETURN_LABEL)


def _in_claim_map(pos):
    """位置是否在抓鬼领取地图（地府或返程落点长安）。"""
    return claim_flow.in_claim_map(pos, DIFU) \
        or claim_flow.in_claim_map(pos, ALT_MAP)


def _near_claim_spot(pos, tolerance):
    """位置是否在任一领取点附近（地府 36,54 / 长安 447,23）。"""
    return claim_flow.near_claim_spot(pos, DIFU, CLAIM_SPOT, tolerance) \
        or claim_flow.near_claim_spot(
            pos, ALT_MAP, ALT_CLAIM_SPOT, tolerance)


def _find_claim_option(items, img_np, needles=CLAIM_OPTION_NEEDLES):
    return claim_flow.find_claim_option(items, img_np, needles)


def _click_claim_option(win, items, img_np, learn=True):
    return claim_flow.click_claim_option(
        win, items, img_np, needles=CLAIM_OPTION_NEEDLES,
        prefix="[抓鬼]", cache_key=CLAIM_OPTION_CACHE_KEY, learn=learn)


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


def _track_signature_key(items, img_np):
    """抓鬼任务文本签名键：任务内容行归一拼接（不含标题/倒计时行）。

    供 follow 多杀进度判定（见 TRACK_SIGNATURE_RATIO）：一轮 7 杀每杀完
    一场追踪内容更新到下一处目标，签名变化即点新目标名继续寻路开打。
    纯数字碎片行与倒计时行（含「剩余」）不参与；同行 OCR 碎片按视觉行
    合并后拼接，行序无关（排序去重）。标题/内容读取失败返回空串
    （follow 走任务块 2x 重识别兜底）。
    """
    task = task_tracker.find_task(
        task_tracker.group_tasks(
            items, task_tracker.panel_row_xmax(np.asarray(img_np))),
        TASK_TITLE)
    if task is None:
        return ""
    rows = []
    for txt, rect, _score in task["lines"]:
        stripped = norm_text(txt)
        if not stripped or _SIG_DIGITS_ONLY_RE.match(stripped):
            continue
        if "剩余" in stripped:
            continue  # 倒计时行逐秒变化，不作进度信号
        rows.append((list(rect), stripped))
    if not rows:
        return ""
    parts = []
    for _mrect, members in task_tracker.merge_same_line(rows):
        members.sort(key=lambda m: m[0][0])
        parts.append("".join(t for _rect, t in members))
    return "|".join(sorted(set(parts)))


def _claim_verify_wait(win, pre_sig, t_opt, polls):
    return claim_flow.claim_verify_wait(
        win, pre_sig, t_opt, polls, prefix="[抓鬼]",
        interval=claim_flow.CLAIM_VERIFY_POLL_INTERVAL,
        probe_fn=_probe_task_block)


def _handle_team_warning(win, items, img_np):
    """队伍不足提示弹窗（文案待实机校准：空串时不处理）。"""
    if not TEAM_WARNING_TEXT or not _norm_dialog_present(
            items, TEAM_WARNING_TEXT):
        return False
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    log("[抓鬼] 队伍人数不足提示对话框，已点击屏幕中间关闭", "WARN")
    return True


def _handle_team_confirm(win, items, img_np):
    """领取确认弹窗（文案待实机校准：空串时不处理）。"""
    if not TEAM_CONFIRM_TEXT or not _norm_dialog_present(
            items, TEAM_CONFIRM_TEXT):
        return None
    min_members = load_zhuagui_settings()["min_members"]
    if min_members >= 5:
        _click_green_option_once(win, items, img_np, TEAM_CONFIRM_DECLINE,
                                 prefix="抓鬼")
        log("[抓鬼] 队伍不足 5 人，按设置（最少 5 人）点「我再想想」，等待补人",
            "WARN")
        return "declined"
    _click_green_option_once(win, items, img_np, TEAM_CONFIRM_ACCEPT,
                             prefix="抓鬼")
    log(f"[抓鬼] 队伍不足 5 人，按设置（最少 {min_members} 人）"
        "点「确定」接受领取", "SYS")
    return "accepted"


def _set_claim_task_filter(state):
    global _claim_task_filter_on
    _claim_task_filter_on = state


def _open_claim_map(win, pos=None):
    """地图感知导航到地府领取点（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.open_claim_map(
        win, pos, map_name=DIFU,
        map_pos=DIFU_MAP_POS, prefix="[抓鬼]",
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
    cross = bool(from_map and from_map != DIFU)
    if not hp and cross:
        pos = game_map.read_map_position(win, img=img)
        if pos is None or pos[0].strip() != from_map:
            log("[抓鬼] 关图前位置已变/读取失败（传送开始？），"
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
            game_map.close_maps(win)
            return False
    world_kwargs = {"quiet": True}
    if not hp and cross:
        world_kwargs["guard_map"] = from_map
    game_map.close_world_map(win, **world_kwargs)
    return False


def _walk_to_claim_spot(win, just_returned=False):
    """寻路到领取点附近（队长身份下执行）。

    领取点：地府 (36,54)；返程落点二（用户 2026-12-25）：长安 (447,23)
    附近，那里同样有领取模板（任务卷轴）。已在任一领取点附近（±15）
    且领取模板可见 → 直接返回；否则打开地府小地图点领取点坐标寻路
    并等待到达（±5 或领取模板可见）。
    just_returned=True（三界符刚返程）：领取模板可见直接信任，免位置
    OCR（地府/长安落点通用）；位置近但模板未渲染时给 3s 宽限轮询。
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
        log("[抓鬼] 位置近但领取入口未出现，改走小地图重走领取点", "WARN")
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
    log("[抓鬼] 已点击地府小地图领取点位置，自动寻路中", "SYS")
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
            log("[抓鬼] 已到达领取点附近（领取按钮可见）", "SYS")
            return True, "已到达领取点附近"
        if _near_claim_spot(pos, WALK_ARRIVE_TOLERANCE):
            log("[抓鬼] 已到达领取点附近", "SYS")
            return True, "已到达领取点附近"
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            stuck.reset()
        elif stuck.feed(pos, time.time()):
            log(f"[抓鬼] 寻路异常：位置停在 {pos[0]}[{pos[1]},{pos[2]}] 未动"
                f"（第 {stuck.retries}/{stuck.max_retries} 次），"
                f"判定寻路被取消，重新寻路", "WARN")
            ok2, info2 = _open_claim_map(win, pos)
            if ok2:
                log("[抓鬼] 已点击地府小地图领取点位置，重新寻路中", "SYS")
                time.sleep(1.0)
                if _close_claim_map_before_arrival(win):
                    return True, "已到达领取点附近（任务对话框已自动弹出）"
            else:
                log(f"[抓鬼] 重新寻路失败: {info2}", "WARN")
        polls += 1
        if polls % 5 == 0:
            log(f"[抓鬼] 前往领取点中... 当前位置: {pos or '识别失败'}", "INFO")
        time.sleep(2.0)
    return False, (f"寻路到领取点超时（未到达地府 "
                   f"{CLAIM_SPOT[0]},{CLAIM_SPOT[1]} 或长安 "
                   f"{ALT_CLAIM_SPOT[0]},{ALT_CLAIM_SPOT[1]} 附近）")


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
    _arrival_still.reset()
    return claim_flow.relocate_to_claim_spot(
        win, prefix="[抓鬼]", map_name=DIFU,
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


def _entry_dialog_guard(win, items, img_np):
    """入口点击后等待对话框期间的阻断提示处理（队伍不足警告）。"""
    if _handle_team_warning(win, items, img_np):
        return "队伍人数不足提示对话框已关闭"
    return None


def _click_entry_ensuring_dialog(win, allow_auto_dialog=False):
    """点击领取入口（任务标记）并确保对话框出现（共享重试骨架）。"""
    return claim_flow.click_entry_ensuring_dialog(
        win, log_tag="[抓鬼]", option_needles=CLAIM_OPTION_NEEDLES,
        option_cache_key=CLAIM_OPTION_CACHE_KEY,
        allow_auto_dialog=allow_auto_dialog,
        wait_entry_fn=_wait_claim_entry,
        relocate_fn=_relocate_to_claim_spot,
        open_map_fn=_open_claim_map,
        reloc_arrived_fn=_entry_reloc_arrived,
        dialog_guard_fn=_entry_dialog_guard,
        map_name=DIFU,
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
    """在地府领取点附近领取抓鬼任务（前提：已走到领取点附近）。

    点击领取模板 → 对话框点「我来帮你（支持伙伴助战）」→ 校验
    「抓鬼任务」进入追踪面板。领取后 3 条系统提示框自动消失不阻断流程；
    实机未见「今日已完成次数」文案（保留解析兼容）。返回 (ok, 描述, 校验帧)。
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
            return False, "任务追踪中仍有抓鬼任务，跳过领取（续跑跟踪）", None
    auto_dialog_ok = _claim_arrived_by_walk \
        and _claim_task_filter_on is not False
    seen = None
    if auto_dialog_ok:
        seen = claim_flow.wait_auto_claim_dialog(win, CLAIM_OPTION_NEEDLES)
        if seen is not None:
            log("[抓鬼] 小地图走位到达后任务对话框已自动弹出，"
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
            win, CLAIM_OPTION_CACHE_KEY, "领取选项", prefix="[抓鬼] ")
    if not used_cached:
        claimed = False
        if seen is not None:
            items, img_np = seen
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
            confirm = _handle_team_confirm(win, items, img_np)
            if confirm == "declined":
                if allow_fill:
                    log("[抓鬼] 领取被拒：队伍人数不足，进入监控补人循环",
                        "WARN")
                    _monitor_team_and_fill(
                        win, create_if_missing=create_team_if_missing)
                    return False, "队伍已补齐（监控循环判定），下轮重试领取", None
                return False, ("队伍人数不足，已点「我再想想」"
                               "（检查队伍开关关闭，不补人）"), None
            if _handle_team_warning(win, items, img_np):
                if allow_fill:
                    log("[抓鬼] 领取被拒：队伍人数不足，进入监控补人循环",
                        "WARN")
                    _monitor_team_and_fill(
                        win, create_if_missing=create_team_if_missing)
                    return False, "队伍已补齐（监控循环判定），下轮重试领取", None
                return False, "队伍人数不足，提示对话框已关闭", None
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
    track_gate = task_tracker.TrackGate(min_interval=0.0)
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        polls += 1
        need_dialog = polls <= 2 or used_cached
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
            found_frame = (items, img_np)
            break
        if not need_dialog:
            _claim_verify_wait(win, pre_sig, t_opt, polls)
            continue
        if count is None:
            raw = re.sub(r"\s", "", "".join(
                t for t, r, s in items
                if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X))
            m = _CLAIM_COUNT_RE.search(raw)
            if m:
                count = int(m.group(1))
                log(f"[抓鬼] 今日已完成次数：{count}", "SYS")
        confirm = _handle_team_confirm(win, items, img_np)
        if confirm == "declined":
            if allow_fill:
                log("[抓鬼] 领取被拒：队伍人数不足，进入监控补人循环", "WARN")
                _monitor_team_and_fill(
                    win, create_if_missing=create_team_if_missing)
                return False, "队伍已补齐（监控循环判定），下轮重试领取", None
            return False, ("队伍人数不足，已点「我再想想」"
                           "（检查队伍开关关闭，不补人）"), None
        if _handle_team_warning(win, items, img_np):
            if allow_fill:
                log("[抓鬼] 领取被拒：队伍人数不足，进入监控补人循环", "WARN")
                _monitor_team_and_fill(
                    win, create_if_missing=create_team_if_missing)
                return False, "队伍已补齐（监控循环判定），下轮重试领取", None
            return False, "队伍人数不足，提示对话框已关闭", None
        if used_cached:
            if _find_claim_option(items, img_np) is not None:
                option_seen = True
                app_utils.fixed_pos_clear(CLAIM_OPTION_CACHE_KEY)
                log("[抓鬼] 缓存坐标未点中领取选项（选项仍在），"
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
            log("[抓鬼] 任务块 2x 重识别检出任务", "SYS")
            img2 = win.capture(force_activate=False)
            if img2 is not None:
                items, img_np = task_tracker.ocr_follow(img2)
                found_frame = (items, img_np)
                break
        _claim_verify_wait(win, pre_sig, t_opt, polls)
    if found_frame is not None:
        tail = f"（今日已完成次数：{count}）" if count is not None else ""
        return True, f"抓鬼任务已领取{tail}", found_frame
    if used_cached:
        app_utils.fixed_pos_clear(CLAIM_OPTION_CACHE_KEY)
        log("[抓鬼] 缓存坐标点击后任务未进追踪，已清除领取选项缓存"
            "（下一轮识别重学）", "WARN")
    ok2, info2 = _relocate_to_claim_spot(win)
    if not ok2:
        log(f"[抓鬼] {info2}", "WARN")
    elif task_tracker.has_new_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                                   pre_sig):
        log("[抓鬼] 重走领取点后新任务已出现在追踪面板", "SYS")
        return True, "抓鬼任务已领取", None
    try:
        titles = [t["title"] for t in task_tracker.read_tasks(win)]
        log(f"[抓鬼] 验证失败，追踪面板当前标题: "
            f"{' / '.join(titles) if titles else '(无标题行)'}", "WARN")
    except Exception:
        pass
    return False, "已点击领取选项，但任务追踪中未检测到任务（重走领取点后仍无）", None


_fight_fb_last_at = 0.0


def _click_fight_option_fallback(win, items, img_np):
    """「妖孽，受死吧」选项偶发未被区域 OCR 检出时的 2x 放大兜底。"""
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
    needle = norm_text(FIGHT_DIALOG_OPTION)
    for txt, rect, score in items2:
        if score < 0.55 or needle not in norm_text(txt):
            continue
        rect2 = [l + rect[0] // 2, t + rect[1] // 2,
                 l + rect[2] // 2, t + rect[3] // 2]
        if rect2[0] < task_tracker.PANEL_MAX_X:
            continue
        frame = np.asarray(img)[:, :, :3]
        if not task_tracker.is_green_text(frame, rect2):
            continue
        cx, cy = task_tracker.green_text_center(frame, rect2,
                                                prefer_underline=False)
        human_click(win, cx, cy)
        log(f"[抓鬼] 「妖孽，受死吧」选项区域 OCR 漏检，"
            f"2x 放大重识别后已点击 @({cx},{cy})", "INFO")
        app_utils.fixed_pos_set(FIGHT_OPTION_CACHE_KEY, win, cx, cy)
        move_away(win)
        return True
    return False


def _handle_fight_dialog(win, items, img_np):
    """对话开打：出现对话框 → 点击绿色选项「妖孽，受死吧」进入战斗。

    点击成功即标记本轮战斗由开打对话框进入（战后据此决定是否返程）。
    限定对话框区域（x≥PANEL_MAX_X），避免误点追踪面板绿字链接。
    高性能：检测到开打对话后按缓存坐标直点（首次识别路径成功后记录），
    同一对话框只试一次缓存，未生效下次轮询回退识别路径并刷新缓存。
    """
    global _fight_via_kanda, _fight_cached_used
    needle = norm_text(FIGHT_DIALOG_OPTION)
    present = any(score >= 0.55 and needle in norm_text(txt)
                  and rect[0] >= task_tracker.PANEL_MAX_X
                  and task_tracker.is_green_text(img_np, rect)
                  for txt, rect, score in items)
    if not present:
        _fight_cached_used = False
        if _click_fight_option_fallback(win, items, img_np):
            _fight_via_kanda = True
            return True
        return False
    if not _fight_cached_used and app_utils.high_perf_click(
            win, FIGHT_OPTION_CACHE_KEY, "「妖孽，受死吧」",
            prefix="[抓鬼] "):
        _fight_cached_used = True
        _fight_via_kanda = True
        return True
    for txt, rect, score in items:
        if score >= 0.55 and needle in norm_text(txt) \
                and rect[0] >= task_tracker.PANEL_MAX_X \
                and task_tracker.is_green_text(img_np, rect):
            cx, cy = task_tracker.green_text_center(
                img_np, rect, prefer_underline=False)
            human_click(win, cx, cy)
            log("[抓鬼] 已点击「妖孽，受死吧」进入战斗", "SYS")
            app_utils.fixed_pos_set(FIGHT_OPTION_CACHE_KEY, win, cx, cy)
            _fight_via_kanda = True
            return True
    return False


def _extra_dialog_handler(win, items, img_np):
    """follow extras：暗雷任务（追踪含「暗雷」）到达→降落→右键走位遇敌，
    其余流程走开打对话框「妖孽，受死吧」。

    暗雷状态机执行了动作（降落/走位）即置位 _fight_via_kanda：暗雷任务
    由任务到达流程进入战斗，整轮完成（任务消失）后同样走三界符返程
    （若整轮只打过暗雷、没点过「妖孽，受死吧」，旧标记会漏掉返程）。
    """
    global _fight_via_kanda
    if _anlei.handle_anlei(win, items, tag="[抓鬼]"):
        _fight_via_kanda = True
        return True
    return _handle_fight_dialog(win, items, img_np)


def _on_battle_end(win, img=None):
    """战斗结束回调（follow_task 注入）：判定任务战斗是否失败。

    失败信号只认落轮回司（死亡复活点，不限进入战斗的来源）。

    抓鬼一轮 7 杀（用户 2026-12-25 确认）：每杀完一场任务追踪会更新到
    下一处目标、任务仍在追踪面板——「战后任务仍在追踪」是多杀正常
    推进，不能作战败信号（旧单杀假设会首杀后即误判战败、走回地府
    重领，整轮 7 杀被打断）。未落轮回司的战斗结束一律放行，由 follow
    按签名变化继续跟踪下一处目标；任务消失即本轮完成。
    返回 True 表示已判定失败（_battle_failed_reason 记录原因），follow
    立即退出跟踪，由主循环走回领取点重新领取恢复流程。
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
        log(f"[抓鬼] 战斗结束落点在轮回司 "
            f"（{pos[0]}[{pos[1]},{pos[2]}]），判定战斗失败", "WARN")
        return True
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
    """自动巫医（洛阳城共享流程；组号模式成功后遍历队员 Tab 点巫医框）。"""
    ok, info = wuyi_flow.heal(win, prefix="[抓鬼]")
    if ok and tab_group.active():
        tab_group.member_wuyi_pass(win)
    return ok, info


def _build_shout_text(template=None):
    if template is None:
        template = load_zhuagui_shout_text()
    return template


def _open_task_box(win):
    return return_flow.open_task_box(win, "[抓鬼]")


def _return_to_npc(win):
    return _return_flow.run(win)


def _follow_to_done(win, first_items=None):
    """跟踪任务直到完成（共享实现在 workflows/claim_flow.py）。

    一轮 7 杀（用户 2026-12-25）：每杀完一场任务追踪更新到下一处目标
    （follow 按 _track_signature_key 签名变化点新目标链接继续寻路开打），
    第 7 杀后任务消失才本轮完成、才返程。task_gone_polls=2：多杀任务
    两场之间面板可能瞬时为空，2 轮确认防误判完成提前返程（同五倍
    黄袍怪多杀）；返程前 _task_still_tracked_before_return 复查兜底。
    battle_end_handler=_on_battle_end：战斗失败判定（落轮回司）。
    """
    global _fight_via_kanda, _battle_failed_reason
    _fight_via_kanda = False
    _battle_failed_reason = None
    return claim_flow.follow_to_done(
        win, first_items, title=TASK_TITLE, prefix="抓鬼",
        extra_dialog_handler=_extra_dialog_handler,
        fallback_keywords=TASK_FALLBACK_TEXTS,
        post_track_handler=_maybe_tab_bars_pass,
        signature_key=_track_signature_key,
        signature_ratio=TRACK_SIGNATURE_RATIO,
        task_gone_polls=2,
        battle_extras_tpl_gate=True, recovery=_walk_to_claim_spot,
        recovery_window=CLAIM_FOLLOW_RECOVER_WINDOW,
        battle_end_handler=_on_battle_end,
        walk_track_skip=True)


def _task_still_tracked_before_return(win):
    """返程前复查任务追踪是否仍在（兜住 follow 单轮消失确认的误判）。"""
    return task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                                 fast_absent=True)


def _recover_battle_failure(win, check_team):
    """战斗失败恢复（用户 2026-12-22 指定：走路回地府领取点重新领取）。

    抓鬼不设「取消任务」流程：队长地图寻路走回地府领取点（36,54），
    下一轮跳过续跑检查直接重新领取（_reclaim_after_failure）；走回后
    若任务已不在追踪（如胜利后死亡）按本轮完成处理。非队长转保持+
    自动归队。返回 ("reclaim"|"completed"|"failed", 描述)。
    """
    global _battle_recovery_pending, _task_gone_last_round, \
        _returned_last_round, _rejoin_deferred, _reclaim_after_failure
    if check_team:
        status, info = _check_team_with_retry(win, away_handling=False)
        if status == "not_leader":
            if team.is_definitive_not_leader(info):
                log(f"[抓鬼] 战斗失败，非队长：转保持模式并自动归队（{info}）",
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
        log(f"[抓鬼] 战斗失败后回地府领取点失败（第 {attempt + 1}/"
            f"{_lunhuisi_retry_count} 次）：{last_info}", "WARN")
        time.sleep(3.0)
    else:
        _battle_recovery_pending = True
        return "failed", f"战斗失败后回地府领取点失败: {last_info}"
    _returned_last_round = True
    _rejoin_deferred = True
    _battle_recovery_pending = False
    _task_gone_last_round = True
    if not task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS):
        return "completed", "战斗失败判定后任务已不在追踪，按本轮完成处理"
    _reclaim_after_failure = True
    return "reclaim", "战斗失败：已走回地府领取点，重新领取抓鬼任务"


def run_loop(win, cycle_interval=1.0):
    """抓鬼主循环：领任务 → 寻路 → 对话开打 → 战斗 → 返程 → 循环。

    结束条件：完成任务次数达到设置上限（默认 90）或自动关机优雅停止。
    返回结束原因描述。
    """
    global _fight_via_kanda, _battle_failed_reason, _battle_recovery_pending, \
        _team_checked, _task_gone_last_round, \
        _returned_last_round, _shout_text, _rejoin_deferred, \
        _reclaim_after_failure, _fight_cached_used
    _fight_via_kanda = False
    _battle_failed_reason = None
    _battle_recovery_pending = False
    _team_checked = False
    _task_gone_last_round = False
    _returned_last_round = False
    _rejoin_deferred = False
    _reclaim_after_failure = False
    _fight_cached_used = False
    _anlei.reset_anlei_state()  # 暗雷状态机复位（防上一任务/上一轮残留）
    max_rounds = load_task_counts().get(TASK_MODE, 0)
    log(f"[抓鬼] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}", "SYS")
    check_team = load_zhuagui_check_team()
    manual_nav = load_zhuagui_manual_nav()
    log(f"[抓鬼] 兼容无快捷寻路: {manual_nav}（抓鬼手动寻路链路二期实现，"
        "当前仅保留开关）", "SYS")
    auto_wuyi = load_zhuagui_auto_wuyi()
    wuyi_interval = max(1, load_zhuagui_wuyi_interval())
    log(f"[抓鬼] 自动巫医: {'开' if auto_wuyi else '关'}"
        + (f"（每 {wuyi_interval} 轮，洛阳城巫医）" if auto_wuyi else ""), "SYS")
    auto_repair = load_zhuagui_auto_repair()
    repair_interval = max(1, load_zhuagui_repair_interval())
    log(f"[抓鬼] 自动修理装备: {'开' if auto_repair else '关'}"
        + (f"（每 {repair_interval} 场战斗）" if auto_repair else ""), "SYS")
    log(f"[抓鬼] 检查队伍: "
        f"{'开（领取前检查队伍）' if check_team else '关（跳过队伍检查，直接领取）'}",
        "SYS")
    auto_kick = load_zhuagui_auto_kick_away()
    auto_kick_txt = (f"开（{load_zhuagui_kick_away_minutes()} 分钟未归队请离）"
                     if auto_kick else "关（不自动请离，组号队员归队照常）")
    log(f"[抓鬼] 暂离超时自动请离: {auto_kick_txt}", "SYS")
    _shout_text = _build_shout_text() if load_zhuagui_shout_switch() else ""
    if _shout_text:
        log(f"[抓鬼] 缺人自动喊话: 开（{_shout_text}，"
            f"最短间隔 {SHOUT_MIN_INTERVAL}s）", "SYS")
    auto_create = load_zhuagui_auto_create_team()
    log(f"[抓鬼] 自动创建队伍: "
        f"{'开（无队伍时任务开始自动创建）' if auto_create else '关'}", "SYS")
    pending_apply_clear = True
    if not is_in_battle(win):
        pending_apply_clear = False
        hit, apply_clear_info = team.clear_pending_apply(win)
        if hit:
            log(f"[抓鬼] 启动清场: {apply_clear_info}", "SYS")
    else:
        log("[抓鬼] 战斗中，申请待处理态清场顺延至战斗结束", "INFO")
    pending_create = auto_create
    create_defer_logged = False
    if pending_create and not check_team:
        if not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        else:
            create_defer_logged = True
            log("[抓鬼] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
    done = app_utils.task_progress_done(win, TASK_MODE)
    if done:
        log(f"[抓鬼] 恢复当天进度: 已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[抓鬼] 当天进度已达上限 {done}/{max_rounds}，无需再执行", "SYS")
        return f"已完成 {done} 次抓鬼任务，达到次数上限 {max_rounds}"
    tab_group.init_task(win, TASK_MODE, load_zhuagui_tab_group())
    group_leader_confirmed = False
    group_team_count = None
    group_min_members = None
    if tab_group.active():
        if not check_team:
            log("[抓鬼] 组号模式要求开启「检查队伍」开关（抓鬼设置），"
                "停止任务，请开启后重新启动", "ERROR")
            return "组号模式：请先在抓鬼设置开启「检查队伍」开关后重新启动"
        ok_leader, leader_info, panel_names = tab_group.startup_check(
            win, create_if_missing=pending_create)
        pending_create = False
        if not ok_leader:
            if "未组队" in leader_info:
                tab_group.deactivate_group(reason=leader_info)
                log(f"[抓鬼] {leader_info}，组号降级为普通非队长模式继续运行",
                    "WARN")
            else:
                log(f"[抓鬼] {leader_info}，停止任务（组号模式要求队长带队，"
                    "请在队长 Tab 下启动）", "ERROR")
                return f"组号模式：{leader_info}，请在队长 Tab 下启动任务"
        else:
            missing, member_info = tab_group.startup_member_check(
                win, panel_names)
            if missing:
                names = "、".join(f"{m['name']}({m['id']})" for m in missing)
                log(f"[抓鬼] 组号队员 {names} 未设置战斗动作，停止任务"
                    f"（请在「组号」设置面板设置后重新启动）", "ERROR")
                return (f"组号模式：请在「组号」设置面板为 {names} "
                        "设置战斗动作后重新启动")
            log(f"[抓鬼] 组号启动检查: {member_info}", "SYS")
            team.record_leader_status(True)
            group_leader_confirmed = True
            group_team_count = tab_group.startup_team_count(panel_names)
            group_min_members = load_zhuagui_settings()["min_members"]
            if group_team_count is not None:
                log(f"[抓鬼] 组号启动检查：队伍面板可读成员 {group_team_count} 人"
                    f"（人数下限，满 {group_min_members} 人免首次领取前队伍检查）",
                    "INFO")
            acts = tab_group.leader_battle_actions()
            log(f"[抓鬼] 组号队长战斗动作: 人物 {acts['char']}，"
                f"召唤兽 {acts['beast']}", "SYS")
    round_no = 0
    while True:
        round_no += 1
        log(f"[抓鬼] ==== 第 {round_no} 轮 ====", "SYS")
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            time.sleep(cycle_interval)
            continue
        if pending_apply_clear and not is_in_battle(win):
            pending_apply_clear = False
            hit, apply_clear_info = team.clear_pending_apply(win)
            if hit:
                log(f"[抓鬼] 启动清场: {apply_clear_info}", "SYS")
        if pending_create and not check_team and not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        elif pending_create and not check_team and not create_defer_logged:
            create_defer_logged = True
            log("[抓鬼] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
        if _battle_recovery_pending and not is_in_battle(win):
            debug_overlay.set_phase("战斗失败恢复")
            status, rinfo = _recover_battle_failure(win, check_team)
            if status == "completed":
                _battle_recovery_pending = False
                log(f"[抓鬼] {rinfo}", "SYS")
                done += 1
                app_utils.task_progress_add(win, TASK_MODE, done)
                total = max_rounds if max_rounds > 0 else "∞"
                debug_overlay.set_progress(f"{done}/{total}")
                debug_overlay.record_round()
                log(f"[抓鬼] 本轮抓鬼任务完成（{done}/{total}）", "SYS")
                if 0 < max_rounds <= done:
                    return f"已完成 {done} 次抓鬼任务，达到次数上限 {max_rounds}"
                continue
            log(f"[抓鬼] {rinfo}", "SYS" if status == "reclaim" else "WARN")
            continue
        claim_items = None
        repair_round = False
        if _task_gone_last_round:
            task_present = False
        else:
            task_present = _task_state(win)
        if task_present:
            log("[抓鬼] 任务追踪中已有抓鬼任务，直接跟踪", "SYS")
            team.record_leader_status(True)
            _team_checked = True
        else:
            if _task_gone_last_round:
                _task_gone_last_round = False
                log("[抓鬼] 上一轮已确认任务完成，跳过任务检查，直接领取", "INFO")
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
                        log(f"[抓鬼] 组号启动检查已确认队伍 {group_team_count}/"
                            f"{group_min_members} 人，跳过首次领取前队伍检查",
                            "SYS")
                    elif group_team_count is not None:
                        log(f"[抓鬼] 组号启动检查读到 {group_team_count}/"
                            f"{group_min_members} 人，走位后进入监控循环补人",
                            "SYS")
                    else:
                        log("[抓鬼] 组号启动检查已确认队长（人数未读到），"
                            "走位后进入监控循环检查", "SYS")
                else:
                    img0 = win.capture(force_activate=False)
                    pos0 = game_map.read_map_position(win, img=img0) \
                        if img0 is not None else None
                    frame0 = cv2.cvtColor(np.asarray(img0), cv2.COLOR_RGB2BGR) \
                        if img0 is not None else None
                    at_spot = _near_claim_spot(pos0, CLAIM_NEAR_TOLERANCE) \
                        or (frame0 is not None
                            and (pos0 is None or _in_claim_map(pos0))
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
                            log(f"[抓鬼] {info}（瞬态失败，"
                                f"{interval}s 后原地重查）", "WARN")
                            time.sleep(interval)
            elif pending_create and not is_in_battle(win):
                pending_create = False
                _auto_create_team_once(win)
            debug_overlay.set_phase("前往领取点")
            ok, info = _walk_to_claim_spot(win, just_returned=just_returned)
            if not ok:
                log(f"[抓鬼] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            _rejoin_deferred = False
            if not check_team:
                team.record_leader_status(True)
            if check_team and not _team_checked:
                if pre_status == "ready":
                    log("[抓鬼] 走位前队伍检查已通过（人数满足），直接领取",
                        "SYS")
                else:
                    if pre_status == "wait":
                        _team_flow.wait_apply_pending(
                            win, TEAM_CHECK_RETRY_INTERVAL)
                    debug_overlay.set_phase("检查队伍")
                    log("[抓鬼] 首次领取前进入队伍监控循环（缺人自动补）",
                        "SYS")
                    _monitor_team_and_fill(
                        win, create_if_missing=pending_create)
                    pending_create = False
                    log("[抓鬼] 队伍人数满足要求，开始领取", "SYS")
            debug_overlay.set_phase("领取任务")
            ok, info, claim_items = _claim_task(
                win, allow_fill=check_team,
                create_team_if_missing=pending_create,
                ignore_existing=reclaim_after_failure)
            if not ok:
                log(f"[抓鬼] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            log(f"[抓鬼] {info}", "SYS")
            team.record_leader_status(True)
            _team_checked = True
            _fight_via_kanda = False
            _anlei.reset_anlei_state()  # 新任务/新一轮：暗雷状态从零开始
            wuyi_round = auto_wuyi and round_no % wuyi_interval == 0
            repair_round = auto_repair and repair.is_due(
                win, TASK_MODE, repair_interval)
            if wuyi_round:
                debug_overlay.set_phase("自动巫医")
                ok2, info2 = _auto_wuyi(win)
                log(f"[抓鬼][巫医] {info2}", "SYS" if ok2 else "WARN")
            if repair_round:
                debug_overlay.set_phase("自动修理")
                ok3, info3 = repair.auto_repair(
                    win, TASK_MODE, prefix="抓鬼")
                log(f"[抓鬼][修理] {info3}", "SYS" if ok3 else "WARN")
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
                    log("[抓鬼] 跟踪失败且人在轮回司，按战斗失败处理", "WARN")
                    failed_by_battle = True
            if failed_by_battle:
                _battle_failed_reason = None
                debug_overlay.set_phase("战斗失败恢复")
                status, rinfo = _recover_battle_failure(win, check_team)
                if status == "completed":
                    log(f"[抓鬼] {rinfo}", "SYS")
                    completed_via_failure = True
                elif status == "reclaim":
                    log(f"[抓鬼] {rinfo}", "SYS")
                    continue
                else:
                    log(f"[抓鬼] {rinfo}", "WARN")
                    time.sleep(cycle_interval)
                    continue
            else:
                log(f"[抓鬼] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
        if not completed_via_failure:
            if _task_still_tracked_before_return(win):
                _task_gone_last_round = False
                log("[抓鬼] 返程前复查任务仍在追踪，跳过返程继续跟踪", "WARN")
                time.sleep(cycle_interval)
                continue
            _task_gone_last_round = True
            if _fight_via_kanda:
                debug_overlay.set_phase("返程")
                ok, info = _return_to_npc(win)
                if not ok:
                    log(f"[抓鬼] {info}", "WARN")
                    time.sleep(cycle_interval)
                    continue
                _returned_last_round = True
        done += 1
        app_utils.task_progress_add(win, TASK_MODE, done)
        total = max_rounds if max_rounds > 0 else "∞"
        debug_overlay.set_progress(f"{done}/{total}")
        debug_overlay.record_round()
        log(f"[抓鬼] 本轮抓鬼任务完成（{done}/{total}）", "SYS")
        if 0 < max_rounds <= done:
            return f"已完成 {done} 次抓鬼任务，达到次数上限 {max_rounds}"
        if app_utils.graceful_stop_requested():
            log("[抓鬼] 收到自动关机请求，本轮返程完成后停止任务", "SYS")
            return "收到自动关机请求，本轮返程完成后停止任务"
