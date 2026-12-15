"""名望任务入口：主循环 / 领取→跟踪编排 / 对话总调度 / 诊断验证入口。

各子任务实现见本包：shadu.py 沙都修罗；wuzhuang.py 五庄封印；
lingligao.py 灵力镐；chuanyinshi.py 传音石；tiangong.py 天宫奇遇；
jiamo.py 蛟魔复仇；shahai.py 沙海迷踪/净化水晶丛林；diaoyu.py 蛟魔
探秘；race.py 种族判定；claim.py 领取面板/任务栏刷新。
"""
import time

from ...core.app_utils import log
from ...core import app_utils
from ...core import debug_overlay
from ...core.settings import load_task_counts
from ...device import map as game_map
from ...device.map import bgr_frame as _bgr_frame
from ...device.battle import is_in_battle
from ...minigames import mowangchongju as _mowang_minigame
from ...minigames import xinghun as _xinghun_minigame
from ...workflows.follow import follow_task

from . import (chuanyinshi, dialogs, diaoyu, jiamo, lingligao, shadu,
               shahai, tiangong, wuzhuang)
from .claim import (CLAIM_LOCATIONS, CLAIM_POINTS, CLAIM_SHANHE_ICON,
                    CLAIM_SHANHE_THRESHOLD, MAP_CLAIM_ARRIVE_TIMEOUT,
                    TRACK_TASK_TIMEOUT, _claim_and_open_panel,
                    _close_shanhe_panel, _close_shanhe_panel_safely,
                    _dismiss_claim_dialog, _find_panel_anchor,
                    _open_claim_panel, _refresh_skip_reason, _task_in_tracker,
                    claim_panel_task, navigate_to_claim_by_map_label)
from .common import TASK_MODE, TASK_TITLE, _seal_frame, _seal_sig
from .dialogs import DIALOG_OPTION_MAP, DIALOG_SKIP_TEXTS
from .race import (_detect_race_with_retries, _load_cached_race,
                   _save_cached_race, detect_race)

FOLLOW_TIMEOUT = 300        # 跟踪任务总超时（秒；战斗等待时间不计入，同 xuanshu）


def _mingwang_green_picker(items, img_np):
    """名望追踪链接精确点击：五庄封印 → 蕴灵石头 → 老君丹房门口 → 星魂归位。

    星魂归位（minigames/xinghun.green_picker）：四象禁地阶段引擎若补点
    追踪绿字，只允许点「四象禁地」回中心，绝不点星宿石链接。
    """
    for picker in (wuzhuang._seal_green_picker,
                   lingligao._pick_green_picker,
                   tiangong._tgqy_green_picker,
                   _xinghun_minigame.green_picker):
        pt = picker(items, img_np)
        if pt is not None:
            return pt
    return None


def _handle_dialog_options(win, items, img_np):
    """名望任务对话表（extra_dialog_handler）：文案命中 → 点对应绿字。

    类似 xuanshu 内层轮询的 DIALOG_OPTION_MAP 处理，交由共享 follow_task
    的 extras 通道调用（优先级高于引擎内置表与剧情对话兜底）。
    沙海迷踪/净化水晶丛林入口选项点击成功后 arm 各自「开始」按钮检测
    窗口；蛟魔探秘钓鱼入口选项点击成功后 arm 小游戏窗口检测（与玄枢
    钓鱼同款闭环），失败结果面板看门狗（_maybe_retry_diaoyu_fail）
    在最前面处理——面板在场时须先关闭+重走，防其他处理器点击被拦截。
    沙海迷踪「开始」点击成功后 arm 小游戏弹窗检测
    （_maybe_play_shahai）：弹窗出现即阻塞执行「记住混沌」闭环到结束。
    表值支持候选选项元组：按顺序逐个尝试，点到哪个算哪个。
    五庄封印执行状态机（追踪双链接/坐标稳定到达/任务储物格用唤风符）、
    灵力镐状态机（追踪「前往大唐边境，使用灵力镐」→ 点链接 → 到达 →
    任务储物格用镐；用镐后出现「开采石头」小游戏窗口 → 钓鱼同款
    长按模式闭环）、传音石引导（魔王重聚：读中央提示跨图/按方向寻路
    收敛 → 魔王护卫战斗，实现见 minigames/mowangchongju）、天宫
    奇遇状态机（追踪「前往老君丹房门口」→ 到达天宫(13,99) → 任务储物格
    用偷丹葫芦 → 「魔取仙丹」顺序解封小游戏）、蛟魔复仇暗雷战斗状态机
    （追踪「请在<地图>仔细搜查（暗雷战斗）」→ 到达目标地图后降落）、
    沙都修罗搜索状态机（追踪文案触发 → 蟠桃园固定路点/全图巡查找 NPC）与星魂归位
    四象禁地闭环（minigames/xinghun.handle：找星魂→星宿石→归位，
    追踪含「星宿石」时触发）在最前面处理；其余任务无对应追踪文案时
    零操作。
    开采石头窗口检测排在灵力镐状态机之前：窗口在场时须先阻塞执行
    小游戏，防状态机同时重试用镐（打开背包干扰小游戏）；魔取仙丹
    窗口检测同理排在天宫奇遇状态机之前。沙海迷踪小游戏弹窗为模态
    窗口，检测放在最前（在场时其它处理器零操作）。
    返回是否已处理。
    """
    if shahai._maybe_play_shahai(win):
        return True
    if diaoyu._maybe_retry_diaoyu_fail(win, items):
        return True
    if wuzhuang._handle_wuzhuang_seal(win, items, img_np):
        return True
    if lingligao._pick_mining_window_check(win):
        return True
    if lingligao._handle_lingligao(win, items, img_np):
        return True
    if chuanyinshi._handle_chuanyinshi(win, items, img_np):
        return True
    if tiangong._maybe_play_tgqy(win):
        return True
    if _xinghun_minigame.handle(win, items, img_np,
                                frame_fn=_seal_frame,
                                prefix="[名望] "):
        return True
    if tiangong._handle_tiangong_qiyu(win, items, img_np):
        return True
    if jiamo._handle_jiamo_anlei(win, items, img_np):
        return True
    if shadu._handle_shadu_xiuluo(win, items, img_np):
        return True
    if shahai._maybe_click_shahai_start(win):
        return True
    if shahai._maybe_click_qingxi_start(win):
        return True
    if diaoyu._mingwang_diaoyu_window_check(win):
        return True
    return dialogs._click_known_dialog_option(win, items, img_np)


def _stall_veto_handler(win, items, img_np, img=None):
    """统一站定看门狗豁免：名望子任务状态机自管寻路/等待的阶段。

    follow 默认开启的寻路停滞看门狗在人物站定 15s 时补点追踪链接。
    下列子状态机在等待到达/结果/引导期间 extras 处理器返回 False
    （本帧不动作），人物站定属正常等待，且状态机自带重点链接/重试
    逻辑；不豁免会让通用补点与状态机打架（重复点追踪链接、把人物
    引离搜索点/引导路线）。其余名望任务（普通交还、蛟魔暗雷等）
    照常启用看门狗（蛟魔 phase 0 跨图寻路断点正是需要补点的场景）。
    """
    sig = _seal_sig(items or [])
    if wuzhuang.SEAL_TASK_KEYWORD in sig or wuzhuang._seal_phase == 1:
        return True
    if lingligao._pick_trigger(sig):
        return True
    if tiangong._tgqy_trigger(sig):
        return True
    if shadu._shadu_trigger(sig):
        return True
    if _mowang_minigame._trigger(sig):
        return True
    return False


def _follow_task(win, timeout=FOLLOW_TIMEOUT):
    """跟踪「山河名望」任务直到完成（复用 workflows.follow 引擎）。

    extra_dialog_handler 处理本模块任务对话表；skip_texts 传本模块
    DIALOG_SKIP_TEXTS（无选项多屏剧情台词命中即连点屏幕中间推进，
    同玄枢轶闻；不再是空表禁用）；引擎不内置任何玄枢专属小游戏检测；
    story_known_texts 传本模块对话表——
    否则本任务的带选项对话不在已知表内，选项未渲染时会被剧情兜底
    误点屏幕中间关闭；green_picker 让五庄封印按当前目标链接
    （按解析出的封印点元素）、灵力镐按「蕴灵石头」链接精确点击，
    其他任务无对应链接时自动退回引擎默认行级选择。
    返回 (是否完成, 描述)。
    """
    if wuzhuang._seal_phase == 1 \
            and time.time() - wuzhuang._seal_use_at > 60.0:
        # 上次跟踪超时后任务仍在：状态机可能卡在等结果，重新开始封印
        # 流程（新任务领取已在 _post_claim_flow 复位；战斗时长不在此
        # 判定——follow 每次调用独立，超时重入时已过战斗）
        log("[名望] 五庄封印：上次跟踪中断后任务仍在，重新开始封印流程",
            "WARN")
        wuzhuang._reset_seal_state()
    return follow_task(win, TASK_TITLE, prefix="名望", timeout=timeout,
                       extra_dialog_handler=_handle_dialog_options,
                       green_picker=_mingwang_green_picker,
                       stall_veto_handler=_stall_veto_handler,
                       skip_texts=DIALOG_SKIP_TEXTS,
                       story_known_texts=DIALOG_OPTION_MAP)


def _start_track(win, timeout=TRACK_TASK_TIMEOUT):
    """等待追踪面板出现「山河名望」后启动跟踪（follow_task 至任务完成）。

    返回 (是否完成, 描述)。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _task_in_tracker(win):
            return _follow_task(win)
        time.sleep(0.5)
    return False, f"任务追踪中未出现「{TASK_TITLE}」"



def cleanup_leftovers(win):
    """任务结束自清理钩子（app.task_registry.TaskSpec.cleanup）：关名望面板。

    用户 2026-11-17 规则：名望结束须关闭山河名望面板——残留面板遮挡
    后续任务的追踪面板/对话框区，后续任务模块不会处理它。次数达到上限
    直接返回时面板可能仍在（领取链路异常中断等），这里补关一次；面板
    本就未打开时零动作，不点屏（领取面板在场时点屏幕中心可能误点
    「接取」，故 clear_dialog 一律关闭）。标准对话框由通用自清理处理。
    返回是否检测到并处理了残留面板。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False
    score, _pt = game_map.best_match_np(_bgr_frame(img), CLAIM_SHANHE_ICON)
    if score < CLAIM_SHANHE_THRESHOLD:
        return False  # 面板未打开：无残留可报
    ok, desc = _close_shanhe_panel(win)
    log(f"[名望] 自清理：{desc}", "SYS" if ok else "WARN")
    return True  # 检测到面板即算本轮已处理（下一轮复查仍在则重试关闭）


def _resume_tracking(win):
    """已有追踪任务时直接跟踪至完成（续跑，不重新领取）。

    对齐玄枢轶闻 run_cycle 的「追踪已有任务 → 直接跟踪」分支。
    跟进前先确保山河名望面板已关闭（残留面板覆盖任务追踪/对话区）。
    返回 (是否完成, 描述)。
    """
    closed, cinfo = _close_shanhe_panel(win)
    if not closed:
        log(f"[名望] {cinfo}", "WARN")
    debug_overlay.set_phase("跟踪山河名望")
    return _start_track(win)


def _post_claim_flow(win):
    """领取后链路：关闭领取对话框 → 关残留面板 → 跟踪至任务完成。

    任务已点击领取，跟踪失败返回 False 由主循环下一轮走续跑分支处理
    （不重走领取链重复接取）。新任务领取成功即复位五庄封印/灵力镐/
    传音石/天宫奇遇/蛟魔复仇暗雷战斗状态机，防上一轮状态残留。
    返回 (是否完成, 描述)。
    """
    wuzhuang._reset_seal_state()
    lingligao._reset_pick_state()
    _mowang_minigame.reset()
    _xinghun_minigame.reset()  # 星魂归位状态（新任务防上一轮残留）
    tiangong._reset_tgqy_state()
    jiamo._reset_jiamo_state()
    shadu._reset_shadu_state()  # 新任务领取：全图巡查模式/已扫点复位
    diaoyu._reset_diaoyu_fail_state()  # 新任务领取：钓鱼失败重试计数清零
    dismissed, dinfo = _dismiss_claim_dialog(win)
    log(f"[名望] {dinfo}", "SYS" if dismissed else "INFO")
    ok, info = _resume_tracking(win)
    return ok, f"{dinfo}；{info}"


def run_cycle(win, race=None):
    """执行一轮名望：已有任务则续跑跟踪至完成；否则领取后跟踪至完成。

    种族判定在 run_loop 中需要领取时才执行（种族不随轮次变化）。
    race：已判定种族；任务已从追踪面板消失但种族未判定时本轮跳过
    领取（下一轮 run_loop 会重判，不猜测领取点）。
    返回 (状态, 描述)；状态：done 任务完成 / daily_done 今日任务已全部
    完成（提示对话框 + 面板已关闭）/ not_found 无目标任务 / fail 本轮
    失败。
    """
    # 已有追踪任务：跳过领取直接跟踪到完成（对齐玄枢轶闻 run_cycle）
    if _task_in_tracker(win):
        log("[名望] 追踪面板已有「山河名望」任务，跳过领取直接续跑跟踪", "SYS")
        ok, info = _resume_tracking(win)
        return ("done", info) if ok else ("fail", info)
    if race is None:
        return "fail", "种族未判定，跳过本轮领取（下一轮重判）"
    ok, info = _open_claim_panel(win, race)
    if not ok:
        return "fail", info
    debug_overlay.set_phase("领取名望任务")
    status, info = claim_panel_task(win)
    if status == "daily_done":
        # 今日任务已全部完成（用户 2026-11-15 规则）：面板已关闭，
        # 直接结束本次任务（不进入跟踪、不计数）
        return "daily_done", info
    if status != "claimed":
        return status, info
    # 领取已点击成功：跟踪未完成也按 fail 返回（任务已在追踪面板，
    # 下一轮走续跑分支，不会重走领取链重复接取）
    ok, pinfo = _post_claim_flow(win)
    if ok:
        return "done", f"{info}；{pinfo}"
    return "fail", f"{info}；{pinfo}"


def verify_claim_flow(win):
    """诊断页-名望领取验证：走完整第一阶段链路（与任务流程一致，
    无额外延时）——种族判定 → 前往该种族领取点（魔族大唐边境/仙族
    天宫/鬼族地府）→ 点击 NPC（鬼族谛听到达即直接弹出面板）→ 点
    绿色选项「开启山河名望志」→ 打开任务领取面板。

    不领取面板内任务（面板领取见 verify_claim_task_flow）；其他种族
    （人族/龙族等）在判定后返回待补充。返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本次验证"
    race, info = detect_race(win)
    if race is None:
        return False, info
    _save_cached_race(win, race)  # 诊断结果同步写入角色种族缓存
    log(f"[名望] 验证种族判定: {info}", "SYS")
    if race not in CLAIM_POINTS:
        return False, (f"{race}领取流程待补充"
                       f"（当前仅实现 {'、'.join(CLAIM_POINTS)}）")
    return _open_claim_panel(win, race)


def verify_map_claim_flow(win, race):
    """诊断页-名望-种族领取验证：**仅走小地图快捷领取方式**。

    不做种族判定、不走旧「坐标寻路 + NPC 模板」路线（也不受小地图快捷
    领取开关影响，诊断始终用新方式）：打开该种族地图小地图（已在目标
    地图直接开，否则经世界地图）→ 勾选底部「任务」筛选 → 点击固定位置
    黄色任务 NPC 名（魔族 逆天魔 / 仙族 武尊神 / 鬼族 谛听，只点一次）
    → 等待游戏自动寻路/传送并在到达后自动打开对话框 → 点绿色选项
    「开启山河名望志」→ 打开山河名望面板后停止（不领取面板内任务）；
    鬼族谛听到达即直接弹出面板（无对话框）。
    race：已指定的种族（"魔族"/"仙族"/"鬼族"）。
    返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本次验证"
    claim = CLAIM_POINTS.get(race)
    if claim is None:
        return False, f"{race}领取点未配置（当前仅实现 {'、'.join(CLAIM_POINTS)}）"
    img = win.capture(force_activate=False)
    if img is None:
        return False, "窗口截图失败（游戏窗口可能已最小化）"
    if _find_panel_anchor(_bgr_frame(img)) is not None:
        return True, "山河名望面板已打开"
    ok, info = navigate_to_claim_by_map_label(win, claim)
    if not ok:
        return False, info
    log(f"[名望] 验证{race}小地图快捷领取：{info}", "SYS")
    return _claim_and_open_panel(win, claim,
                                 timeout=MAP_CLAIM_ARRIVE_TIMEOUT)


def verify_claim_task_flow(win):
    """诊断页-测试领取名望任务：面板已开则直接识别领取；未开则先走
    第一阶段链路（种族判定 → 领取点 → 打开面板）再识别领取。

    领取后继续：关闭领取对话框（对话框门控 + 点屏幕中间）→ 校验任务
    追踪「山河名望」→ follow_task 跟踪至任务完成（含任务对话表）。
    领取目标：按 CLAIM_TASKS 当前种族可用的已实现任务（高级优先，
    魔族「蛟魔复仇」/仙族「五庄封印」/两族「沙都修罗」等）。
    返回 (是否成功, 描述)；成功=follow_task 跟踪至任务完成。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本次验证"
    img = win.capture(force_activate=False)
    if img is None:
        return False, "窗口截图失败（游戏窗口可能已最小化）"
    if _find_panel_anchor(_bgr_frame(img)) is None:
        race, info = detect_race(win)
        if race is None:
            return False, info
        _save_cached_race(win, race)  # 诊断结果同步写入角色种族缓存
        log(f"[名望] 验证种族判定: {info}", "SYS")
        if race not in CLAIM_POINTS:
            return False, (f"{race}领取流程待补充"
                           f"（当前仅实现 {'、'.join(CLAIM_POINTS)}）")
        ok, info = _open_claim_panel(win, race)
        if not ok:
            return False, info
    status, info = claim_panel_task(win)
    if status != "claimed":
        return False, info
    ok, pinfo = _post_claim_flow(win)
    return ok, f"{info}；{pinfo}"


def run_loop(win, cycle_interval=3.0):
    """名望任务主循环：跟踪完成的任务 → 回去继续领取 → 往复执行。

    结束条件（满足其一即返回结束原因，同玄枢轶闻）：
    1. 完成任务次数达到设置的次数上限（通用设置-任务次数）
    2. 任务栏不存在当前已实现的任务且当天刷新次数已用尽（刷新流程见
       _refresh_until_supported；用尽后当天再次启动直接跳过领取，用户
       2026-11-21 规则）
    3. 种族不在已实现领取点内（当前实现魔族/仙族/鬼族）
    4. 今日任务全部完成：点击接取后出现「今日还请多加歇息，明日再来吧」
       （2026-11-15 用户规则，面板已由领取链路关闭）

    启动时追踪面板已有「山河名望」→ 跳过种族判定与领取，直接续跑跟踪
    （对齐玄枢轶闻 run_cycle 的已有任务分支）。种族判定按角色持久缓存：
    判过一次后跨轮次/跨启动直接复用，不再重复打开人物属性面板（2026-11-10
    用户反馈：完成一轮返回领取前又重判种族）；仅无缓存且需要领取时判一次。

    返回结束原因描述。
    """
    max_rounds = load_task_counts().get(TASK_MODE, 0)
    done = app_utils.task_progress_done(win, TASK_MODE)  # 当天已完成（跨重启持久）
    log(f"[名望] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}"
        f"，当天已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[名望] 当天进度已达上限 {done}/{max_rounds}，无需再执行", "SYS")
        return f"已完成 {done} 次名望任务，达到次数上限 {max_rounds}"

    race = _load_cached_race(win)  # 当天角色缓存（每天判一次，跨天重判）
    if race is not None:
        log(f"[名望] 使用当天已缓存的种族判定: {race}"
            f"（每日判一次，不重开人物属性面板）", "SYS")
    round_no = 0
    while True:
        round_no += 1
        log(f"[名望] ==== 第 {round_no} 轮 ====", "SYS")
        if not _task_in_tracker(win):
            # 当天刷新次数已用尽且无已实现任务：不再领取（用户 2026-11-21
            # 规则——卡片不会自己变化，再走领取链路只会空跑）
            skip_reason = _refresh_skip_reason(win)
            if skip_reason:
                log(f"[名望] {skip_reason}", "SYS")
                return skip_reason
            if race is None:
                debug_overlay.set_phase("种族判定")
                race, info = _detect_race_with_retries(win)
                if race is None:
                    return f"名望领取失败：{info}"
                _save_cached_race(win, race)
                log(f"[名望] {info}", "SYS")
            if race not in CLAIM_POINTS:
                msg = (f"{race}领取流程待补充（当前仅实现："
                       f"{'、'.join(f'{r} {d}' for r, d in CLAIM_LOCATIONS.items())}）")
                log(f"[名望] {msg}", "WARN")
                return msg
        status, info = run_cycle(win, race)
        if status == "done":
            done += 1
            app_utils.task_progress_add(win, TASK_MODE, done)
            total = max_rounds if max_rounds > 0 else "∞"
            debug_overlay.set_progress(f"{done}/{total}")
            debug_overlay.record_round()  # 统计页：完成轮次计数
            log(f"[名望] {info}（{done}/{total}）", "SYS")
            if 0 < max_rounds <= done:
                return f"已完成 {done} 次名望任务，达到次数上限 {max_rounds}"
        elif status == "daily_done":
            # 今日任务全部完成（用户 2026-11-15 规则）：不再重试领取
            log(f"[名望] {info}", "SYS")
            return f"名望今日任务已全部完成：{info}"
        elif status == "not_found":
            # 卡片列表本轮内不会变化（每日刷新），重试无意义；结束前
            # 关闭山河名望面板（用户 2026-11-17 规则：名望结束须关闭
            # 面板——残留面板遮挡后续任务的追踪面板/对话框区，后续
            # 任务模块不会处理它）
            cdesc = _close_shanhe_panel_safely(win, "无已实现任务",
                                               clear_dialog=False)
            log(f"[名望] {info}；{cdesc}", "WARN")
            return f"名望领取失败：{info}（{cdesc}）"
        else:
            log(f"[名望] {info}", "WARN")
        time.sleep(cycle_interval)
