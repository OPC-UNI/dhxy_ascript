"""鬼王任务自动化（参考修罗/抓鬼实现，2026-12-22）。

流程：
0. 任务追踪中已有鬼王任务（续跑）→ 跳过领取，直接跟踪
1. 领任务：阎王书房 (21,10) 附近（特殊地图，无小地图、无世界地图标签，
   经地府→阎王殿→阎王书房逐级进入，map_nav.navigate_to_map_coordinate
   递归导航）→ 点击领取模板（用户 2026-12-22 指定复用抓鬼领取模板
   zhuagui_lingqu.png，「任务」卷轴）→ 对话框绿色选项「在下愿为三界出
   一份力！」
2. 点击选项后：
   - 队伍不足 3 人 → 对话框「鬼王无比厉害，请多找几位帮手再来找我
     （队伍成员必须三个或以上）。」→ 领取失败（检查队伍开启时关闭
     提示后进入监控补人循环）
   - 队伍 ≥3 人 → 对话框「刚收到鬼差信报，在蟠桃园(127，141)处发现
     赤虎鬼王…这事情就有劳阁下了！」→ 领取成功；有快捷任务追踪次数
     时追踪面板出现「鬼王任务[日常任务]」（标题匹配串取「鬼王任务」）
3. 寻路：点击任务追踪绿色链接自动寻路（follow_task）；无追踪面板但
   领取对话框已确认成功时，按对话框目的地坐标手动寻路（可关开关
   「兼容无快捷寻路」）
4. 对话开打：到达后对话框绿色选项「休要狡辩，看打！」（尾部「看打！」
   兜底）进入战斗
5. 战斗失败（落轮回司/战后任务仍在追踪）→ 队长地图寻路回阎王书房领取点
   直接重新领取（无取消任务流程，同抓鬼），非队长转保持模式并自动归队
6. 返程：战斗结束后任务储物格右键回城符返程（模板 guiwang_huichengfu.png，
   用户 2026-12-22 提供）
7. 循环往复；达到次数上限时结束任务进程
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
from ..device import map_nav  # 特殊地图嵌套入口导航（阎王书房）
from ..device import team
from ..core import debug_overlay
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device import repair
from ..core.settings import (load_task_counts, load_guiwang_settings,
                             load_guiwang_shout_switch,
                             load_guiwang_shout_text,
                             load_guiwang_check_team,
                             load_guiwang_auto_create_team,
                             load_guiwang_auto_rejoin,
                             load_guiwang_auto_kick_away,
                             load_guiwang_kick_away_minutes,
                             load_guiwang_auto_wuyi,
                             load_guiwang_wuyi_interval,
                             load_guiwang_auto_repair,
                             load_guiwang_repair_interval,
                             load_guiwang_tab_group,
                             load_guiwang_manual_nav)
from ..workflows.team_flow import TeamFlow
from ..workflows import return_flow
from ..workflows import claim_flow
from ..workflows import wuyi_flow  # 洛阳城巫医自动医治（跨任务共享）
from ..workflows import follow  # 手动寻路行走期插队（摄妖香续用 + 组号队员血蓝 pass）
from ..device import tab_group
from ..device.dialog_common import (DIALOG_FRAME_THRESHOLD,
                            SCREEN_CENTER_POS,
                            _dialog_box_items,
                            _norm_dialog_present,
                            click_first_green_option,
                            dialog_frame_score,
                            green_option_row_present)

# 任务模式与追踪面板标题（用户 2026-12-22：追踪标题「鬼王任务[日常任务]」，
# 与抓鬼同款只取任务名匹配串，兼容经典版/免费版方括号前缀差异）
TASK_MODE = "鬼王"
TASK_TITLE = "鬼王任务"
# has_task 兜底匹配串：标题整行被区域 OCR 漏检时用内容行
# （内容行「请前往…处捉拿赤虎鬼王」含「捉拿」「鬼王」）
TASK_FALLBACK_TEXTS = ("捉拿", "鬼王")

# ---- 领取任务（阎王书房 21,10 地藏王） ----
MAP_NAME = "阎王书房"
# 领取模板：用户 2026-12-22 指定复用抓鬼领取模板（「任务」卷轴，实机
# 当前帧匹配 0.999）
LINGQU_ICON = "zhuagui_lingqu.png"
CLAIM_SPOT = (21, 10)
CLAIM_NEAR_TOLERANCE = 10
WALK_ARRIVE_TOLERANCE = 5
CLAIM_DIALOG_OPTION = "在下愿为三界出一份力"     # 实机选项原文带「！」，
                                                # norm_text 去标点后匹配
CLAIM_OPTION_TAIL = "出一份力"
CLAIM_OPTION_NEEDLES = (norm_text(CLAIM_DIALOG_OPTION),
                        norm_text(CLAIM_OPTION_TAIL))
CLAIM_OPTION_CACHE_KEY = "guiwang_claim_option"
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
# 队伍不足提示（实机 2026-12-22 原文：「鬼王无比厉害，请多找几位帮手
# 再来找我（队伍成员必须三个或以上）。」；取句首核心句，括号部分 OCR
# 漏读仍可命中）
TEAM_WARNING_TEXT = "鬼王无比厉害，请多找几位帮手再来找我"
# 领取成功对话框（用户 2026-12-22 原文：「刚收到鬼差信报，在蟠桃园
# (127，141)处发现赤虎鬼王，为免其危害人间，我已下令招募三界有志
# 之士前往捉拿，成功者重重有赏！这事情就有劳阁下了！」）
CLAIM_SUCCESS_TEXT = "刚收到鬼差信报"
CLAIM_SUCCESS_TAIL = "这事情就有劳阁下了"
# 领取成功对话链收尾页（用户 2026-12-22 实机：点掉成功提示后出现无选项
# 对话框「这就去」，点屏幕中间可关闭）。只作关闭判据，不作成功证据；
# 不关会残留在屏幕上——手动寻路分支不跑 follow，没有通用剧情对话兜底。
CLAIM_SUCCESS_CLOSE_PAGE_TEXTS = ("这就去",)
CLAIM_DEST_RE = re.compile(
    r"在([\u4e00-\u9fff]{2,8})\s*[（(]\s*(\d{1,4})\s*[,，]\s*(\d{1,4})\s*[)）]")
COORD_RE = re.compile(r"[（(]\s*(\d{1,4})\s*[,，]\s*(\d{1,4})\s*[)）]")
_CLAIM_COUNT_RE = re.compile(re.escape("今日已完成次数") + r"\s*[:：]?\s*(\d+)")

# ---- 领取前队伍检查 ----
TEAM_CHECK_RETRY_INTERVAL = 10
TEAM_RECOG_RETRY_INTERVAL = 3
SHOUT_MIN_INTERVAL = 30
_shout_text = ""
_team_flow = TeamFlow(
    prefix="[鬼王]",
    min_members=lambda: load_guiwang_settings()["min_members"],
    auto_rejoin=load_guiwang_auto_rejoin, shout_text=lambda: _shout_text,
    check_retry_interval=TEAM_CHECK_RETRY_INTERVAL,
    recog_retry_interval=TEAM_RECOG_RETRY_INTERVAL,
    shout_min_interval=SHOUT_MIN_INTERVAL,
    kick_overdue=load_guiwang_auto_kick_away,
    kick_timeout=lambda: load_guiwang_kick_away_minutes() * 60)

# ---- 对话开打（寻路到达后出现对话框） ----
FIGHT_DIALOG_OPTION = "休要狡辩，看打！"
FIGHT_OPTION_TAIL = "看打！"
FIGHT_OPTION_NEEDLES = (norm_text(FIGHT_DIALOG_OPTION),
                        norm_text(FIGHT_OPTION_TAIL))
FIGHT_OPTION_CACHE_KEY = "guiwang_fight_option"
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
_claim_manual_dialog = False    # 本次领取以对话框证据确认（成功提示已出现但
                                # 无追踪面板）→ 主循环走手动寻路
_claim_dest = None              # 从领取成功对话框解析的目的地 (地图名,x,y)
_lunhuisi_retry_count = 3

# ---- 返程（任务储物格 → 回城符右键；模板用户 2026-12-22 提供）----
RETURN_LABEL = "回城符"
RETURN_ICON = "guiwang_huichengfu.png"
_return_flow = None

# ---- 手动寻路（无快捷任务追踪次数；按领取对话框地址坐标） ----
MANUAL_FIGHT_DIALOG_TIMEOUT = 15.0   # 到达目的地后等开打对话框/标记
MANUAL_BATTLE_START_TIMEOUT = 10.0   # 点击开打选项后等进入战斗
MANUAL_BATTLE_TIMEOUT = 300.0        # 战斗超时（战斗线程自动操作）
MANUAL_MARKER_CLICK_INTERVAL = 2.0   # 目的地任务标记点击最小间隔
MANUAL_MARKER_MAX_CLICKS = 3


def _in_claim_map(pos):
    return claim_flow.in_claim_map(pos, MAP_NAME)


def _near_claim_spot(pos, tolerance):
    return claim_flow.near_claim_spot(pos, MAP_NAME, CLAIM_SPOT, tolerance)


def _find_claim_option(items, img_np, needles=CLAIM_OPTION_NEEDLES):
    return claim_flow.find_claim_option(items, img_np, needles)


def _click_claim_option(win, items, img_np, learn=True):
    return claim_flow.click_claim_option(
        win, items, img_np, needles=CLAIM_OPTION_NEEDLES,
        prefix="[鬼王]", cache_key=CLAIM_OPTION_CACHE_KEY, learn=learn)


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
        win, pre_sig, t_opt, polls, prefix="[鬼王]",
        interval=claim_flow.CLAIM_VERIFY_POLL_INTERVAL,
        probe_fn=_probe_task_block)


def _handle_team_warning(win, items, img_np):
    """队伍不足 3 人提示（实机原文见 TEAM_WARNING_TEXT）：点屏幕中间关闭。

    返回是否已处理。人数不足时选项已点击但任务不会发放，由调用方
    按检查队伍开关决定进入补人循环或本轮失败。
    """
    if not _norm_dialog_present(items, TEAM_WARNING_TEXT):
        return False
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    move_away(win)
    log("[鬼王] 队伍人数不足（需 3 人以上），已点击屏幕中间关闭提示对话框",
        "WARN")
    return True


def _claim_success_present(items):
    """领取成功对话框是否在场（「刚收到鬼差信报…这事情就有劳阁下了！」）。"""
    return any(_norm_dialog_present(items, t)
               for t in (CLAIM_SUCCESS_TEXT, CLAIM_SUCCESS_TAIL))


def _claim_success_close_present(items):
    """领取成功对话链收尾页「这就去」是否在场（限对话区，防面板误命中）。"""
    region_items = [it for it in items
                    if it[1][0] >= task_tracker.PANEL_MAX_X]
    return any(_norm_dialog_present(region_items, t)
               for t in CLAIM_SUCCESS_CLOSE_PAGE_TEXTS)


def _parse_dest_from_items(items):
    """从领取成功对话框 OCR 行解析目的地，返回 ((地图名, x, y) 或 None, 全文)。

    优先按原文「在<地图>(x，y)」直接匹配；括号/标点被 OCR 误读时回退
    「坐标 + 坐标前最近的已知地图名」（同修罗手动目的地解析思路）。
    """
    lines = [t for t, r, s in (items or [])
             if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X]
    raw = "".join(t for t in lines if t).strip()
    plain = re.sub(r"\s", "", raw)
    aliases = getattr(game_map, "WORLD_MAP_NAME_ALIASES", None) or {}
    m = CLAIM_DEST_RE.search(plain)
    if m is not None:
        name = aliases.get(m.group(1), m.group(1))
        return (name, int(m.group(2)), int(m.group(3))), raw
    cm = COORD_RE.search(plain)
    if cm is None:
        return None, raw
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
    if best is None:
        return None, raw
    name = aliases.get(best[1], best[1])
    return (name, int(cm.group(1)), int(cm.group(2))), raw


def _dismiss_claim_success_dialog(win, items, img_np):
    """关闭领取成功对话链当前页（成功提示页或收尾页「这就去」）：无绿字
    选项点屏幕中间；有选项点第一个绿字。绿字选项判定只用对话框框内行，
    框外世界浮字（队友/NPC 名整行绿字）不算选项（同阿三历练 2026-12-26
    空转教训）。"""
    region_items = [it for it in items if it[2] >= 0.55
                    and it[1][0] >= task_tracker.PANEL_MAX_X]
    box_items = _dialog_box_items(region_items)
    if green_option_row_present(img_np, box_items):
        ok, txt = click_first_green_option(win, items, img_np, prefix="鬼王")
        if ok:
            log(f"[鬼王] 已点击领取成功提示选项「{txt}」", "SYS")
            return True
        log("[鬼王] 领取成功提示框内绿字选项无框内可点行，"
            "改点屏幕中间关闭", "WARN")
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    move_away(win)
    log("[鬼王] 已点击屏幕中间关闭领取成功提示对话框", "SYS")
    return True


def _claim_dialog_chain_present(items):
    """领取成功对话链是否在场（成功提示页或收尾页「这就去」）。"""
    return (_claim_success_present(items)
            or _claim_success_close_present(items))


def _log_claim_success(items):
    """解析并记录领取成功提示，返回目的地 ((地图, x, y) 或 None)。"""
    dest, raw = _parse_dest_from_items(items)
    log(f"[鬼王] 领取成功提示已出现: {raw[:120]}"
        + (f"（目的地 {dest[0]} ({dest[1]},{dest[2]})）" if dest
           else "（未解析到目的地坐标）"), "SYS")
    return dest


def _dismiss_claim_result_dialogs(win, items=None, img_np=None,
                                  timeout=None, log_success=True):
    """确认领取后关闭领取成功对话链（成功提示页 + 收尾页「这就去」）。

    共享实现在 workflows/claim_flow.dismiss_claim_dialogs：对齐修罗
    确认帧复用（确认帧已含成功提示/收尾页时同帧解析并点屏，零额外
    截图/OCR）+ 对话框模板门短轮询等成功提示渲染 + 多页/吞点击按
    冷却重点。成功提示解析仅作日志与手动寻路目的地。返回是否处理过
    成功对话链。
    """
    on_seen = _log_claim_success if log_success else None
    return claim_flow.dismiss_claim_dialogs(
        win, _claim_dialog_chain_present, _dismiss_claim_success_dialog,
        items, img_np, on_seen=on_seen,
        timeout=(claim_flow.CLAIM_DIALOG_DISMISS_WAIT
                 if timeout is None else timeout))


def _set_claim_task_filter(state):
    global _claim_task_filter_on
    _claim_task_filter_on = state


def _navigate_to_claim_spot(win):
    """导航到阎王书房 (21,10) 领取点（特殊地图嵌套入口递归导航）。

    阎王书房无小地图、世界地图无标签：地府 (24,65) → 阎王殿 (8,34) →
    阎王书房，由 map_nav.navigate_to_map_coordinate 经 SPECIAL_MAP_ENTRIES
    的嵌套 parent 递归完成，进入后按 HUD 坐标右健小步走到目标（±3 格）。
    """
    log(f"[鬼王] 前往{MAP_NAME}领取点 ({CLAIM_SPOT[0]},{CLAIM_SPOT[1]})",
        "SYS")
    ok, info = map_nav.navigate_to_map_coordinate(
        win, MAP_NAME, CLAIM_SPOT[0], CLAIM_SPOT[1],
        log_fn=lambda m: log(f"[鬼王] {m}", "INFO"),
        on_walk_start=lambda: _manual_walk_start(win))
    if not ok:
        return False, f"寻路到{MAP_NAME}领取点失败: {info}"
    log(f"[鬼王] 已到达{MAP_NAME}领取点附近", "SYS")
    return True, f"已到达{MAP_NAME}领取点附近"


def _walk_to_claim_spot(win, just_returned=False):
    """寻路到阎王书房领取点（21,10）附近（队长身份下执行）。

    已在阎王书房领取点附近且领取模板可见 → 免寻路；附近但模板未渲染给
    3s 短窗口（与抓鬼/修罗一致），仍无或不在附近 → 递归特殊地图导航。
    just_returned=True（回城符刚传送）：落点地图未知（可能在地府或书房），
    位置识别失败时短等加载，不跳过本次导航。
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
    pos = game_map.read_map_position(win, img=img)
    if pos is None and just_returned:
        # 回城符传送加载未完成：短等位置可读（不盲目按世界地图重走）
        deadline = time.time() + 5.0
        while pos is None and time.time() < deadline:
            time.sleep(0.5)
            img2 = win.capture(force_activate=False)
            if img2 is not None:
                img = img2
                pos = game_map.read_map_position(win, img=img)
    # 到达判据必须坐标在领取点附近（±CLAIM_NEAR_TOLERANCE）：阎王书房是
    # 小房间，整间屋子在视口内，站在 (1,12) 也能看到 (21,10) 的「任务」
    # 卷轴模板——只看模板可见会误判已到达、原地不走去领（2026-12-22 实机）
    if _near_claim_spot(pos, CLAIM_NEAR_TOLERANCE):
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        if game_map.match_frame_np(frame, LINGQU_ICON) is not None:
            return True, "已在领取点附近（领取按钮可见）"
        deadline = time.time() + CLAIM_NEAR_BTN_GRACE
        while time.time() < deadline:
            if game_map.find_template(win, LINGQU_ICON) is not None:
                return True, "已在领取点附近（领取按钮可见）"
            time.sleep(0.5)
        log("[鬼王] 位置近但领取入口未出现，重新寻路领取点", "WARN")
    ok, info = _navigate_to_claim_spot(win)
    if not ok:
        return False, info
    return True, info


def _relocate_to_claim_spot(win):
    """重新导航到领取点（领取入口/对话框重试兜底）。"""
    if is_in_battle(win):
        return False, "战斗中，跳过重走"
    ok, info = _navigate_to_claim_spot(win)
    if not ok:
        return False, info
    return True, "已重走到领取点附近"


def _wait_claim_entry(win, timeout, allow_auto_dialog=False,
                      auto_dialog_needles=CLAIM_OPTION_NEEDLES):
    """等待领取入口（「任务」卷轴模板）出现，返回 (pt, 来源) 或 (None, None)。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.5)
            continue
        if is_in_battle_frame(img):
            time.sleep(2.0)
            continue
        if allow_auto_dialog and _claim_task_filter_on is not False \
                and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items_d, img_np_d = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            if _find_claim_option(items_d, img_np_d,
                                  auto_dialog_needles) is not None:
                return None, "自动对话框"
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        pt = game_map.match_frame_np(frame, LINGQU_ICON)
        if pt is not None:
            return pt, "领取任务按钮"
        time.sleep(1.5)
    return None, None


def _entry_reloc_arrived(img, pos):
    """入口重定位到达判据：已到领取点附近 + 地图名门控 + 领取模板可见。"""
    return _near_claim_spot(pos, WALK_ARRIVE_TOLERANCE) \
        and game_map.match_frame_np(
            cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR),
            LINGQU_ICON) is not None


def _click_entry_ensuring_dialog(win, allow_auto_dialog=False):
    """点击领取入口（任务模板）并确保对话框出现（共享重试骨架）。"""
    return claim_flow.click_entry_ensuring_dialog(
        win, log_tag="[鬼王]", option_needles=CLAIM_OPTION_NEEDLES,
        option_cache_key=CLAIM_OPTION_CACHE_KEY,
        allow_auto_dialog=allow_auto_dialog,
        wait_entry_fn=_wait_claim_entry,
        relocate_fn=_relocate_to_claim_spot,
        open_map_fn=_relocate_to_claim_spot,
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


def _claim_task(win, allow_fill=False, create_team_if_missing=False,
                ignore_existing=False, manual_enabled=True):
    """在阎王书房领取点附近领取鬼王任务（前提：已走到领取点附近）。

    点击领取模板 → 对话框点「在下愿为三界出一份力！」→ 校验：
    - 队伍不足 3 人提示 → 关闭提示；检查队伍开启时进入监控补人循环
    - 成功提示「刚收到鬼差信报…」→ 关提示并校验追踪面板「鬼王任务」；
      无追踪面板（无快捷任务追踪次数）时按提示里的目的地改走手动寻路
    返回 (ok, 描述, 校验帧)。
    """
    global _claim_manual_dialog, _claim_dest
    _claim_manual_dialog = False
    _claim_dest = None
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
            return False, "任务追踪中仍有鬼王任务，跳过领取（续跑跟踪）", None
    ok, info, _src2, _pt2, seen = _click_entry_ensuring_dialog(win)
    if not ok:
        return False, info, None
    t_opt = time.time()
    used_cached = False
    if seen is None:
        used_cached = app_utils.high_perf_click(
            win, CLAIM_OPTION_CACHE_KEY, "领取选项", prefix="[鬼王] ")
    claimed = False
    if not used_cached:
        if seen is not None:
            items, img_np = seen
            if _handle_team_warning(win, items, img_np):
                return False, "队伍人数不足（需 3 人以上），提示对话框已关闭", None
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
            if is_in_battle_frame(img):
                time.sleep(0.5)
                continue
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            if _handle_team_warning(win, items, img_np):
                if allow_fill:
                    log("[鬼王] 领取被拒：队伍人数不足（需 3 人以上），"
                        "进入监控补人循环", "WARN")
                    _monitor_team_and_fill(
                        win, create_if_missing=create_team_if_missing)
                    return False, "队伍已补齐（监控循环判定），下轮重试领取", None
                return False, "队伍人数不足（需 3 人以上），提示对话框已关闭", None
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
    deadline = time.time() + (CLAIM_VERIFY_WAIT_STALE if pre_sig is not None
                              else CLAIM_VERIFY_WAIT)
    count = None
    found_frame = None
    polls = 0
    option_seen = False
    success_seen = False
    success_dest = None
    success_frame = None
    track_gate = task_tracker.TrackGate(min_interval=0.0)
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        polls += 1
        # 对话框区域 OCR 门控（对齐修罗）：前 2 轮无条件 + 之后仅对话框
        # 模板命中（~9ms）才做，避免无对话框轮次白付区域 OCR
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
            # 任务进追踪即确认领取（对齐修罗/抓鬼）：成功对话链交
            # _dismiss_claim_result_dialogs 在循环外快速关闭
            found_frame = (items, img_np)
            break
        if _handle_team_warning(win, items, img_np):
            if allow_fill:
                log("[鬼王] 领取被拒：队伍人数不足（需 3 人以上），"
                    "进入监控补人循环", "WARN")
                _monitor_team_and_fill(
                    win, create_if_missing=create_team_if_missing)
                return False, "队伍已补齐（监控循环判定），下轮重试领取", None
            return False, "队伍人数不足（需 3 人以上），提示对话框已关闭", None
        if _claim_success_present(items):
            if not success_seen:
                success_seen = True
                success_dest = _log_claim_success(items)
                success_frame = (items, img_np)
            if manual_enabled and not task_tracker.panel_visible(img=img):
                # 无快捷寻路（追踪面板缺席）：成功提示即确认领取，立即
                # 结束校验交手动寻路（旧实现空等到校验 deadline）
                break
        if count is None and need_dialog:
            raw_count = re.sub(r"\s", "", "".join(
                t for t, r, s in items
                if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X))
            m = _CLAIM_COUNT_RE.search(raw_count)
            if m:
                count = int(m.group(1))
                log(f"[鬼王] 今日已完成次数：{count}", "SYS")
        if used_cached:
            if _find_claim_option(items, img_np) is not None:
                option_seen = True
                app_utils.fixed_pos_clear(CLAIM_OPTION_CACHE_KEY)
                log("[鬼王] 缓存坐标未点中领取选项（选项仍在），"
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
            log("[鬼王] 任务块 2x 重识别检出任务", "SYS")
            img2 = win.capture(force_activate=False)
            if img2 is not None:
                items, img_np = task_tracker.ocr_follow(img2)
                found_frame = (items, img_np)
                break
        _claim_verify_wait(win, pre_sig, t_opt, polls)
    if found_frame is not None:
        _dismiss_claim_result_dialogs(win, found_frame[0], found_frame[1],
                                      log_success=not success_seen)
        tail = f"（今日已完成次数：{count}）" if count is not None else ""
        return True, f"鬼王任务已领取{tail}", found_frame
    if success_seen:
        _dismiss_claim_result_dialogs(
            win, success_frame[0] if success_frame else None,
            success_frame[1] if success_frame else None, log_success=False)
        if manual_enabled:
            _claim_manual_dialog = True
            _claim_dest = success_dest
            tail = (f"（目的地 {success_dest[0]} "
                    f"({success_dest[1]},{success_dest[2]})）"
                    if success_dest else "（目的地解析失败）")
            return True, ("鬼王任务已领取（对话框确认，无追踪面板，"
                          f"改走手动寻路）{tail}"), None
        return False, ("鬼王任务已由对话框确认领取，但未进追踪面板"
                       "且未开启兼容无快捷寻路"), None
    if used_cached:
        app_utils.fixed_pos_clear(CLAIM_OPTION_CACHE_KEY)
        log("[鬼王] 缓存坐标点击后任务未进追踪，已清除领取选项缓存"
            "（下一轮识别重学）", "WARN")
    ok2, info2 = _relocate_to_claim_spot(win)
    if not ok2:
        log(f"[鬼王] {info2}", "WARN")
    elif task_tracker.has_new_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                                   pre_sig):
        log("[鬼王] 重走领取点后新任务已出现在追踪面板", "SYS")
        return True, "鬼王任务已领取", None
    try:
        titles = [t["title"] for t in task_tracker.read_tasks(win)]
        log(f"[鬼王] 验证失败，追踪面板当前标题: "
            f"{' / '.join(titles) if titles else '(无标题行)'}", "WARN")
    except Exception:
        pass
    return False, "已点击领取选项，但任务追踪中未检测到任务（重走领取点后仍无）", None


def _task_absent_in_frame(img):
    """单帧判定追踪面板已无鬼王任务（共享实现在 task_tracker）。"""
    return task_tracker.task_absent_in_frame(
        img, TASK_TITLE, TASK_FALLBACK_TEXTS)


_fight_fb_last_at = 0.0


def _fight_row_match(items, img_np):
    """对话框区绿色开打选项行（完整「休要狡辩，看打！」→尾部「看打！」）。"""
    for needle in FIGHT_OPTION_NEEDLES:
        for txt, rect, score in items:
            if score >= 0.55 and needle and needle in norm_text(txt) \
                    and rect[0] >= task_tracker.PANEL_MAX_X \
                    and task_tracker.is_green_text(img_np, rect):
                return txt, rect
    return None


def _click_fight_option_fallback(win, items, img_np):
    """「休要狡辩，看打！」选项偶发未被区域 OCR 检出时的 2x 放大兜底。"""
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
            log(f"[鬼王] 开打选项区域 OCR 漏检，2x 放大重识别后已点击 "
                f"「{txt}」@({cx},{cy})", "INFO")
            app_utils.fixed_pos_set(FIGHT_OPTION_CACHE_KEY, win, cx, cy)
            move_away(win)
            return True
    return False


def _handle_fight_dialog(win, items, img_np):
    """对话开打：出现对话框 → 点击绿色选项「休要狡辩，看打！」进入战斗。

    点击成功即标记本轮战斗由开打对话框进入（战后据此决定是否返程）。
    限定对话框区域（x≥PANEL_MAX_X），避免误点追踪面板绿字链接。
    高性能：检测到开打对话后按缓存坐标直点（首次识别路径成功后记录），
    同一对话框只试一次缓存，未生效下次轮询回退识别路径并刷新缓存。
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
            win, FIGHT_OPTION_CACHE_KEY, "「休要狡辩，看打！」",
            prefix="[鬼王] "):
        _fight_cached_used = True
        _fight_via_kanda = True
        return True
    txt, rect = matched
    cx, cy = task_tracker.green_text_center(
        img_np, rect, prefer_underline=False)
    human_click(win, cx, cy)
    log(f"[鬼王] 已点击「{txt}」进入战斗", "SYS")
    app_utils.fixed_pos_set(FIGHT_OPTION_CACHE_KEY, win, cx, cy)
    _fight_via_kanda = True
    return True


def _on_battle_end(win, img=None):
    """战斗结束回调（follow_task 注入）：判定任务战斗是否失败。

    两种失败信号（同修罗/抓鬼）：
    1. 战斗结束后落在轮回司（死亡复活点，不限进入战斗的来源）；
    2. 战斗结束后任务仍在追踪面板（仅开打对话框进入的战斗判定；
       首帧后短窗复核一次，仍在才判失败）。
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
        log(f"[鬼王] 战斗结束落点在轮回司 "
            f"（{pos[0]}[{pos[1]},{pos[2]}]），判定战斗失败", "WARN")
        return True
    if not _fight_via_kanda or img is None:
        return False
    absent, items = _task_absent_in_frame(img)
    if items is not None and not absent:
        time.sleep(0.5)
        img2 = win.capture(force_activate=False)
        absent2, items2 = _task_absent_in_frame(img2) \
            if img2 is not None else (absent, items)
        if items2 is not None and not absent2:
            _battle_failed_reason = "task"
            log("[鬼王] 战斗结束但任务仍在追踪面板，判定战斗失败", "WARN")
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


def _manual_walk_start(win):
    """手动寻路位移启动后的行走期插队（共享实现在 workflows/follow.py）。

    摄妖香续用 → 组号队员血蓝 pass（用户 2026-12-26：鬼王手动寻路也要
    给组号补血蓝；与修罗/五倍同一条共享回调，顺序与 follow 点任务追踪
    后一致）；只在位移已启动、地图已关闭的行走期调用。
    """
    follow.manual_walk_start(win, prefix="[鬼王]")


def _task_state(win):
    return claim_flow.task_state(win, TASK_TITLE, TASK_FALLBACK_TEXTS)


def _auto_wuyi(win):
    """自动巫医（洛阳城共享流程；组号模式成功后遍历队员 Tab 点巫医框）。"""
    ok, info = wuyi_flow.heal(win, prefix="[鬼王]")
    if ok and tab_group.active():
        tab_group.member_wuyi_pass(win)
    return ok, info


def _build_shout_text(template=None):
    if template is None:
        template = load_guiwang_shout_text()
    return template


def _open_task_box(win):
    return return_flow.open_task_box(win, "[鬼王]")


def _get_return_flow():
    global _return_flow
    if _return_flow is None:
        _return_flow = return_flow.ReturnFlow(
            prefix="[鬼王]", item_icon=RETURN_ICON,
            item_label=RETURN_LABEL, target_label=MAP_NAME,
            success_info="已使用回城符返程",
            open_box=lambda win: _open_task_box(win),
            open_box_retries=1, read_position=True, pos_poll_interval=0.5,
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
        win, first_items, title=TASK_TITLE, prefix="鬼王",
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


def _recover_battle_failure(win, check_team, assume_task=False):
    """战斗失败恢复（同抓鬼：走回阎王书房领取点直接重新领取）。

    鬼王不设「取消任务」流程：队长地图寻路走回阎王书房领取点 (21,10)，
    下一轮跳过续跑检查直接重新领取（_reclaim_after_failure）；走回后
    若任务已不在追踪（如胜利后死亡）按本轮完成处理（assume_task=True
    时无追踪面板，一律按重新领取处理）。非队长转保持+自动归队。
    返回 ("reclaim"|"completed"|"failed", 描述)。
    """
    global _battle_recovery_pending, _task_gone_last_round, \
        _returned_last_round, _rejoin_deferred, _reclaim_after_failure
    if check_team:
        status, info = _check_team_with_retry(win, away_handling=False)
        if status == "not_leader":
            if team.is_definitive_not_leader(info):
                log(f"[鬼王] 战斗失败，非队长：转保持模式并自动归队（{info}）",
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
        log(f"[鬼王] 战斗失败后回{MAP_NAME}领取点失败（第 {attempt + 1}/"
            f"{_lunhuisi_retry_count} 次）：{last_info}", "WARN")
        time.sleep(3.0)
    else:
        _battle_recovery_pending = True
        return "failed", f"战斗失败后回{MAP_NAME}领取点失败: {last_info}"
    _returned_last_round = True
    _rejoin_deferred = True
    _battle_recovery_pending = False
    _task_gone_last_round = True
    if not assume_task and not task_tracker.has_task(
            win, TASK_TITLE, TASK_FALLBACK_TEXTS):
        return "completed", "战斗失败判定后任务已不在追踪，按本轮完成处理"
    _reclaim_after_failure = True
    return "reclaim", "战斗失败：已走回领取点，重新领取鬼王任务"


def _wait_battle_start(win, timeout=10.0):
    """点击开打选项后等战斗场景出现。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is not None and is_in_battle_frame(img):
            return True
        time.sleep(0.5)
    return False


def _manual_nav_round(win, dest):
    """无快捷任务追踪次数的回合：按领取对话框地址坐标手动寻路开打。

    dest：_parse_dest_from_items 的 (地图名, x, y)；None 表示解析失败。
    到达后等待开打对话框（「休要狡辩，看打！」）出现；未出现时尝试
    点击目的地「任务」标记（与领取模板同一「任务」卷轴）触发对话。
    返回 (ok, info)；ok=True 表示战斗已结束，_fight_via_kanda 已置位。
    """
    global _fight_via_kanda, _battle_failed_reason
    _fight_via_kanda = False
    if dest is None:
        return False, "领取对话框未解析出目的地（对话框全文见日志）"
    map_name, gx, gy = dest
    log(f"[鬼王][手动] 目的地: {map_name} ({gx},{gy})，开始手动寻路", "SYS")
    debug_overlay.set_phase("手动寻路")
    ok, info = map_nav.navigate_to_map_coordinate(
        win, map_name, gx, gy,
        log_fn=lambda m: log(f"[鬼王][手动] {m}", "INFO"),
        on_walk_start=lambda: _manual_walk_start(win))
    if not ok:
        return False, f"手动寻路失败: {info}"
    deadline = time.time() + MANUAL_FIGHT_DIALOG_TIMEOUT
    marker_clicks = 0
    last_marker_at = 0.0
    in_battle = False
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if is_in_battle_frame(img):
            in_battle = True
            break
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            if _handle_fight_dialog(win, items, img_np):
                if _wait_battle_start(win, MANUAL_BATTLE_START_TIMEOUT):
                    in_battle = True
                    break
                log("[鬼王][手动] 点击开打选项后未进入战斗", "WARN")
                return False, "点击开打选项后未进入战斗"
            time.sleep(0.5)
            continue
        now = time.time()
        if marker_clicks < MANUAL_MARKER_MAX_CLICKS \
                and now - last_marker_at >= MANUAL_MARKER_CLICK_INTERVAL:
            frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
            pt = game_map.match_frame_np(frame, LINGQU_ICON)
            if pt is not None:
                human_click(win, pt[0], pt[1])
                marker_clicks += 1
                last_marker_at = now
                log(f"[鬼王][手动] 点击任务标记 ({pt[0]}, {pt[1]}) "
                    "触发对话", "SYS")
                time.sleep(1.0)
                continue
        time.sleep(0.5)
    if not in_battle:
        return False, "到达目的地后未出现开打对话框"
    _fight_via_kanda = True
    log("[鬼王][手动] 已进入战斗，等待战斗结束（战斗线程自动操作）", "SYS")
    ok_end, info_end = return_flow.wait_battle_end(
        win, timeout=MANUAL_BATTLE_TIMEOUT)
    if not ok_end:
        return False, f"等待战斗结束失败: {info_end}"
    img = win.capture(force_activate=False)
    pos = game_map.read_map_position(win, img=img) if img is not None else None
    if team.is_in_lunhuisi(pos):
        _battle_failed_reason = "dead"
        return False, "手动寻路战斗结束落点在轮回司，判定战斗失败"
    if task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                             fast_absent=True):
        _battle_failed_reason = "task"
        return False, "手动寻路战斗结束但任务仍在追踪面板，判定战斗失败"
    return True, "手动寻路鬼王任务完成"


def run_loop(win, cycle_interval=1.0):
    """鬼王主循环：领任务 → 寻路 → 对话开打 → 战斗 → 返程 → 循环。

    结束条件：完成任务次数达到设置上限（默认 90）或自动关机优雅停止。
    返回结束原因描述。
    """
    global _fight_via_kanda, _battle_failed_reason, _battle_recovery_pending, \
        _team_checked, _task_gone_last_round, \
        _returned_last_round, _shout_text, _rejoin_deferred, \
        _reclaim_after_failure, _fight_cached_used, \
        _claim_manual_dialog, _claim_dest
    _fight_via_kanda = False
    _battle_failed_reason = None
    _battle_recovery_pending = False
    _team_checked = False
    _task_gone_last_round = False
    _returned_last_round = False
    _rejoin_deferred = False
    _reclaim_after_failure = False
    _fight_cached_used = False
    _claim_manual_dialog = False
    _claim_dest = None
    max_rounds = load_task_counts().get(TASK_MODE, 0)
    log(f"[鬼王] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}", "SYS")
    check_team = load_guiwang_check_team()
    manual_nav = load_guiwang_manual_nav()
    log(f"[鬼王] 兼容无快捷寻路: {'开' if manual_nav else '关'}", "SYS")
    auto_wuyi = load_guiwang_auto_wuyi()
    wuyi_interval = max(1, load_guiwang_wuyi_interval())
    log(f"[鬼王] 自动巫医: {'开' if auto_wuyi else '关'}"
        + (f"（每 {wuyi_interval} 轮，洛阳城巫医）" if auto_wuyi else ""), "SYS")
    auto_repair = load_guiwang_auto_repair()
    repair_interval = max(1, load_guiwang_repair_interval())
    log(f"[鬼王] 自动修理装备: {'开' if auto_repair else '关'}"
        + (f"（每 {repair_interval} 场战斗）" if auto_repair else ""), "SYS")
    log(f"[鬼王] 检查队伍: "
        f"{'开（领取前检查队伍）' if check_team else '关（跳过队伍检查，直接领取）'}",
        "SYS")
    auto_kick = load_guiwang_auto_kick_away()
    auto_kick_txt = (f"开（{load_guiwang_kick_away_minutes()} 分钟未归队请离）"
                     if auto_kick else "关（不自动请离，组号队员归队照常）")
    log(f"[鬼王] 暂离超时自动请离: {auto_kick_txt}", "SYS")
    _shout_text = _build_shout_text() if load_guiwang_shout_switch() else ""
    if _shout_text:
        log(f"[鬼王] 缺人自动喊话: 开（{_shout_text}，"
            f"最短间隔 {SHOUT_MIN_INTERVAL}s）", "SYS")
    auto_create = load_guiwang_auto_create_team()
    log(f"[鬼王] 自动创建队伍: "
        f"{'开（无队伍时任务开始自动创建）' if auto_create else '关'}", "SYS")
    pending_apply_clear = True
    if not is_in_battle(win):
        pending_apply_clear = False
        hit, apply_clear_info = team.clear_pending_apply(win)
        if hit:
            log(f"[鬼王] 启动清场: {apply_clear_info}", "SYS")
    else:
        log("[鬼王] 战斗中，申请待处理态清场顺延至战斗结束", "INFO")
    pending_create = auto_create
    create_defer_logged = False
    if pending_create and not check_team:
        if not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        else:
            create_defer_logged = True
            log("[鬼王] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
    done = app_utils.task_progress_done(win, TASK_MODE)
    if done:
        log(f"[鬼王] 恢复当天进度: 已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[鬼王] 当天进度已达上限 {done}/{max_rounds}，无需再执行", "SYS")
        return f"已完成 {done} 次鬼王任务，达到次数上限 {max_rounds}"
    tab_group.init_task(win, TASK_MODE, load_guiwang_tab_group())
    group_leader_confirmed = False
    group_team_count = None
    group_min_members = None
    if tab_group.active():
        if not check_team:
            log("[鬼王] 组号模式要求开启「检查队伍」开关（鬼王设置），"
                "停止任务，请开启后重新启动", "ERROR")
            return "组号模式：请先在鬼王设置开启「检查队伍」开关后重新启动"
        ok_leader, leader_info, panel_names = tab_group.startup_check(
            win, create_if_missing=pending_create)
        pending_create = False
        if not ok_leader:
            if "未组队" in leader_info:
                tab_group.deactivate_group(reason=leader_info)
                log(f"[鬼王] {leader_info}，组号降级为普通非队长模式继续运行",
                    "WARN")
            else:
                log(f"[鬼王] {leader_info}，停止任务（组号模式要求队长带队，"
                    "请在队长 Tab 下启动）", "ERROR")
                return f"组号模式：{leader_info}，请在队长 Tab 下启动任务"
        else:
            missing, member_info = tab_group.startup_member_check(
                win, panel_names)
            if missing:
                names = "、".join(f"{m['name']}({m['id']})" for m in missing)
                log(f"[鬼王] 组号队员 {names} 未设置战斗动作，停止任务"
                    f"（请在「组号」设置面板设置后重新启动）", "ERROR")
                return (f"组号模式：请在「组号」设置面板为 {names} "
                        "设置战斗动作后重新启动")
            log(f"[鬼王] 组号启动检查: {member_info}", "SYS")
            team.record_leader_status(True)
            group_leader_confirmed = True
            group_team_count = tab_group.startup_team_count(panel_names)
            group_min_members = load_guiwang_settings()["min_members"]
            if group_team_count is not None:
                log(f"[鬼王] 组号启动检查：队伍面板可读成员 {group_team_count} 人"
                    f"（人数下限，满 {group_min_members} 人免首次领取前队伍检查）",
                    "INFO")
            acts = tab_group.leader_battle_actions()
            log(f"[鬼王] 组号队长战斗动作: 人物 {acts['char']}，"
                f"召唤兽 {acts['beast']}", "SYS")
    round_no = 0
    while True:
        # 组号护栏：pass 切回失败残留自动切回；用户手动切到队员 Tab 只
        # 等待（不抢切回），等待期间不计轮次、不刷轮次日志
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            time.sleep(cycle_interval)
            continue
        round_no += 1
        log(f"[鬼王] ==== 第 {round_no} 轮 ====", "SYS")
        if pending_apply_clear and not is_in_battle(win):
            pending_apply_clear = False
            hit, apply_clear_info = team.clear_pending_apply(win)
            if hit:
                log(f"[鬼王] 启动清场: {apply_clear_info}", "SYS")
        if pending_create and not check_team and not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        elif pending_create and not check_team and not create_defer_logged:
            create_defer_logged = True
            log("[鬼王] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
        if _battle_recovery_pending and not is_in_battle(win):
            debug_overlay.set_phase("战斗失败恢复")
            status, rinfo = _recover_battle_failure(
                win, check_team, assume_task=_claim_manual_dialog)
            if status == "completed":
                _battle_recovery_pending = False
                log(f"[鬼王] {rinfo}", "SYS")
                done += 1
                app_utils.task_progress_add(win, TASK_MODE, done)
                total = max_rounds if max_rounds > 0 else "∞"
                debug_overlay.set_progress(f"{done}/{total}")
                debug_overlay.record_round()
                log(f"[鬼王] 本轮鬼王任务完成（{done}/{total}）", "SYS")
                if 0 < max_rounds <= done:
                    return f"已完成 {done} 次鬼王任务，达到次数上限 {max_rounds}"
                continue
            log(f"[鬼王] {rinfo}", "SYS" if status == "reclaim" else "WARN")
            continue
        claim_items = None
        repair_round = False
        manual_round = False
        manual_dest = None
        if _task_gone_last_round:
            task_present = False
        else:
            task_present = _task_state(win)
        if task_present:
            log("[鬼王] 任务追踪中已有鬼王任务，直接跟踪", "SYS")
            team.record_leader_status(True)
            _team_checked = True
        else:
            if _task_gone_last_round:
                _task_gone_last_round = False
                log("[鬼王] 上一轮已确认任务完成，跳过任务检查，直接领取", "INFO")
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
                        log(f"[鬼王] 组号启动检查已确认队伍 {group_team_count}/"
                            f"{group_min_members} 人，跳过首次领取前队伍检查",
                            "SYS")
                    elif group_team_count is not None:
                        log(f"[鬼王] 组号启动检查读到 {group_team_count}/"
                            f"{group_min_members} 人，走位后进入监控循环补人",
                            "SYS")
                    else:
                        log("[鬼王] 组号启动检查已确认队长（人数未读到），"
                            "走位后进入监控循环检查", "SYS")
                else:
                    img0 = win.capture(force_activate=False)
                    pos0 = game_map.read_map_position(win, img=img0) \
                        if img0 is not None else None
                    # 只认坐标在领取点附近（阎王书房小房间模板全屏可见，
                    # 不能拿模板可见当已到达）
                    at_spot = _near_claim_spot(pos0, CLAIM_NEAR_TOLERANCE)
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
                            log(f"[鬼王] {info}（瞬态失败，"
                                f"{interval}s 后原地重查）", "WARN")
                            time.sleep(interval)
            elif pending_create and not is_in_battle(win):
                pending_create = False
                _auto_create_team_once(win)
            debug_overlay.set_phase("前往领取点")
            ok, info = _walk_to_claim_spot(win, just_returned=just_returned)
            if not ok:
                log(f"[鬼王] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            _rejoin_deferred = False
            if not check_team:
                team.record_leader_status(True)
            if check_team and not _team_checked:
                if pre_status == "ready":
                    log("[鬼王] 走位前队伍检查已通过（人数满足），直接领取",
                        "SYS")
                else:
                    if pre_status == "wait":
                        _team_flow.wait_apply_pending(
                            win, TEAM_CHECK_RETRY_INTERVAL)
                    debug_overlay.set_phase("检查队伍")
                    log("[鬼王] 首次领取前进入队伍监控循环（缺人自动补）",
                        "SYS")
                    _monitor_team_and_fill(
                        win, create_if_missing=pending_create)
                    pending_create = False
                    log("[鬼王] 队伍人数满足要求，开始领取", "SYS")
            debug_overlay.set_phase("领取任务")
            ok, info, claim_items = _claim_task(
                win, allow_fill=check_team,
                create_team_if_missing=pending_create,
                ignore_existing=reclaim_after_failure,
                manual_enabled=manual_nav)
            if not ok:
                log(f"[鬼王] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            log(f"[鬼王] {info}", "SYS")
            team.record_leader_status(True)
            _team_checked = True
            _fight_via_kanda = False
            manual_round = _claim_manual_dialog
            manual_dest = _claim_dest
            wuyi_round = auto_wuyi and round_no % wuyi_interval == 0
            repair_round = auto_repair and repair.is_due(
                win, TASK_MODE, repair_interval)
            if wuyi_round:
                debug_overlay.set_phase("自动巫医")
                ok2, info2 = _auto_wuyi(win)
                log(f"[鬼王][巫医] {info2}", "SYS" if ok2 else "WARN")
            if repair_round:
                debug_overlay.set_phase("自动修理")
                ok3, info3 = repair.auto_repair(
                    win, TASK_MODE, prefix="鬼王")
                log(f"[鬼王][修理] {info3}", "SYS" if ok3 else "WARN")
        if manual_round:
            ok, info = _manual_nav_round(win, manual_dest)
        else:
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
                    log("[鬼王] 跟踪失败且人在轮回司，按战斗失败处理", "WARN")
                    failed_by_battle = True
            if failed_by_battle:
                _battle_failed_reason = None
                debug_overlay.set_phase("战斗失败恢复")
                status, rinfo = _recover_battle_failure(
                    win, check_team,
                    assume_task=manual_round or _claim_manual_dialog)
                if status == "completed":
                    log(f"[鬼王] {rinfo}", "SYS")
                    completed_via_failure = True
                elif status == "reclaim":
                    log(f"[鬼王] {rinfo}", "SYS")
                    continue
                else:
                    log(f"[鬼王] {rinfo}", "WARN")
                    time.sleep(cycle_interval)
                    continue
            else:
                log(f"[鬼王] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
        if not completed_via_failure:
            if _task_still_tracked_before_return(win):
                _task_gone_last_round = False
                log("[鬼王] 返程前复查任务仍在追踪，跳过返程继续跟踪", "WARN")
                time.sleep(cycle_interval)
                continue
            _task_gone_last_round = True
            if _fight_via_kanda:
                debug_overlay.set_phase("返程")
                ok, info = _return_to_npc(win)
                if not ok:
                    log(f"[鬼王] {info}", "WARN")
                    time.sleep(cycle_interval)
                    continue
                _returned_last_round = True
        done += 1
        app_utils.task_progress_add(win, TASK_MODE, done)
        total = max_rounds if max_rounds > 0 else "∞"
        debug_overlay.set_progress(f"{done}/{total}")
        debug_overlay.record_round()
        log(f"[鬼王] 本轮鬼王任务完成（{done}/{total}）", "SYS")
        if 0 < max_rounds <= done:
            return f"已完成 {done} 次鬼王任务，达到次数上限 {max_rounds}"
        if app_utils.graceful_stop_requested():
            log("[鬼王] 收到自动关机请求，本轮返程完成后停止任务", "SYS")
            return "收到自动关机请求，本轮返程完成后停止任务"
