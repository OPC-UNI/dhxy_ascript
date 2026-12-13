"""名望·蛟魔探秘钓鱼（入口窗口检测 / 失败面板看门狗）。

小游戏闭环复用 minigames/pochufengyin.py（mash 点击模式）。
"""
import time

from ...core.app_utils import log, human_click, norm_text
from ...device import map as game_map
from ...device.map import bgr_frame as _bgr_frame
from ...device import task_tracker
from ...device.battle import is_in_battle
from ...device.dialog_common import _fuzzy_contains
from ...minigames import pochufengyin as _pochu_minigame
from .common import TASK_TITLE

# ---- 蛟魔探秘（钓鱼小游戏，与破除封印共用 pochufengyin 闭环）----
# 入口选项「请将鱼竿借我一用！」点击后 armed 检测窗口标题
# mingwang_diaochushuizhongguaiwu.png（用户素材 25.png，277x24）；窗口
# 出现即复用共享闭环 play_pochufengyin（**点击模式**：开始后按钮为
# 「点击」，与客栈破除封印一致；用户 2026-11-10 更正）。该游戏单次
# 点击仅推进 ~0.1 刻度（真机日志 10 击 P≈1.06），须开冲刺连点
# （mash=True）才能到达目标带——三档节奏 ~3 击/秒 在倒计时内只推到
# P≈2（用户 2026-11-10 反馈「点击频率太低」）；且填充条停手会自动
# 回退（到带后停手即掉回 L 以下失败），连点后还有追帧延迟，故冲刺
# 模式停稳后持续补点维持、不按倒计时停手，标题消失即小游戏结束。
MINGWANG_DIAOYU_TITLE_ICON = "mingwang_diaochushuizhongguaiwu.png"
MINGWANG_DIAOYU_ARM_OPTION = "请将鱼竿借我一用！"          # 入口选项（arm 检测）
MINGWANG_DIAOYU_ARM_TIMEOUT = _pochu_minigame.POCHU_ARM_TIMEOUT      # armed 时限（秒）
MINGWANG_DIAOYU_CHECK_INTERVAL = _pochu_minigame.POCHU_CHECK_INTERVAL  # 检测限频（秒）
_mingwang_diaoyu_armed_at = 0.0   # 入口选项点击时间；>0 且未超时=检测开启
_mingwang_diaoyu_last_check = 0.0 # 上次窗口检测时间（限频）

# ---- 蛟魔探秘钓鱼失败重试（2026-11-17 用户规则）----
# 失败结果面板**标题仍在**、进度条下方居中显示红色「游戏失败」，面板
# 不自动关闭（2026-11-17 13:00 真机：脚本按位置猜成「命中区间」返回，
# 失败面板留在屏幕上，任务追踪点击被面板拦截，任务停住到 300s 跟踪
# 超时才自然重试）。失败后恢复链（用户指定）：
# 1. 点面板右上角 X 关闭（模板 pochu_guanbi.png，正样本 1.00/0.99、
#    非面板帧 ≤0.41；关闭后以标题模板消失确认）；
# 2. 点任务追踪绿色链接重走（复用 task_tracker.track_task，与 follow
#    引擎同一实现）→ 游戏自动寻路/原地重开 NPC 对话 → 入口选项重新
#    arm 钓鱼小游戏。
# 小游戏循环 fail_detect=True 检测「游戏失败」提前返回失败（面板仍在），
# 本链路负责关闭；另有 extras 看门狗兜底「标题消失误判结束、面板残留」
# 的路径。同一任务领取期间连续失败 DIAOYU_FAIL_RETRY_MAX 次后停止自动
# 重试并打一条 ERROR（防控制参数失准时无限重试空转）。
DIAOYU_FAIL_WATCH_INTERVAL = 1.0     # 失败面板看门狗检测限频（热路径，秒）
DIAOYU_FAIL_CLOSE_ICON = _pochu_minigame.POCHU_CLOSE_ICON
DIAOYU_FAIL_CLOSE_REGION = _pochu_minigame.POCHU_CLOSE_REGION
DIAOYU_FAIL_CLOSE_THRESHOLD = _pochu_minigame.POCHU_FAIL_THRESHOLD
DIAOYU_FAIL_CLOSE_TIMEOUT = 4.0      # 点 X 后等待面板关闭的时限（秒，含重试点击）
DIAOYU_FAIL_CLOSE_INTERVAL = 0.5     # 关闭确认轮询间隔（秒）
DIAOYU_FAIL_RETRY_MAX = 5            # 连续失败自动重试上限（同一任务领取期间）
_diaoyu_fail_watch_at = 0.0          # 看门狗上次检测时间（限频）
_diaoyu_fail_streak = 0              # 连续失败重试次数（成功/新领取复位）


def _arm_mingwang_diaoyu_check(opt):
    """钓鱼入口选项被点击 → 开启小游戏窗口检测（armed 门控）。"""
    global _mingwang_diaoyu_armed_at
    if opt == MINGWANG_DIAOYU_ARM_OPTION:
        _mingwang_diaoyu_armed_at = time.time()
        log(f"[名望] 已点击蛟魔探秘钓鱼入口选项，开启小游戏窗口检测"
            f"（{MINGWANG_DIAOYU_ARM_TIMEOUT}s 内有效）", "SYS")


def _diaoyu_fail_panel_present(bgr):
    """失败结果面板在场：标题 + 「游戏失败」双模板同一帧命中（场景锚点）。

    只用标题判在场不够——正常游戏中的面板也有标题（X 按钮此时不可用于
    关闭）；失败结果面板的区分信号是进度条下方的红字，模板
    pochu_youxishibai.png 真机交叉验证正样本 1.00 / 非面板帧 0.09~0.10。
    """
    if bgr is None:
        return False
    if game_map.match_frame_np(
            bgr, MINGWANG_DIAOYU_TITLE_ICON,
            threshold=_pochu_minigame.POCHU_THRESHOLD,
            region=_pochu_minigame.POCHU_REGION, fallback=False) is None:
        return False
    return game_map.match_frame_np(
        bgr, _pochu_minigame.POCHU_FAIL_ICON,
        threshold=_pochu_minigame.POCHU_FAIL_THRESHOLD,
        region=_pochu_minigame.POCHU_FAIL_REGION, fallback=False) is not None


def _diaoyu_panel_present(bgr):
    """钓鱼面板（任意状态）在场：标题模板命中。"""
    return bgr is not None and game_map.match_frame_np(
        bgr, MINGWANG_DIAOYU_TITLE_ICON,
        threshold=_pochu_minigame.POCHU_THRESHOLD,
        region=_pochu_minigame.POCHU_REGION, fallback=False) is not None


def _close_diaoyu_fail_panel(win):
    """点面板右上角 X 关闭失败结果面板，轮询标题模板确认关闭。

    前置条件：每轮点击前复查「标题 + 游戏失败」双模板（场景锚点 +
    目标唯一性，X 模板 16×20 单独使用不做唯一性假设）；面板已不在场
    （标题消失）直接按成功返回。X 点击无效时在
    DIAOYU_FAIL_CLOSE_TIMEOUT 内重试，超时返回失败由看门狗下轮再试。
    返回 (是否已关闭, 描述)。
    """
    deadline = time.time() + DIAOYU_FAIL_CLOSE_TIMEOUT
    clicks = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(DIAOYU_FAIL_CLOSE_INTERVAL)
            continue
        bgr = _bgr_frame(img)
        if not _diaoyu_panel_present(bgr):
            return True, f"失败面板已关闭（X 点击 {clicks} 次）"
        if not _diaoyu_fail_panel_present(bgr):
            # 面板在场但不是失败结果态（防御：正常游戏中的面板不得点 X）
            return False, "面板在场但非失败结果态，未点击 X"
        score, pt = game_map.best_match_np(
            bgr, DIAOYU_FAIL_CLOSE_ICON, region=DIAOYU_FAIL_CLOSE_REGION)
        if pt is None or score < DIAOYU_FAIL_CLOSE_THRESHOLD:
            log(f"[名望] 蛟魔探秘钓鱼失败：面板 X 未识别"
                f"（分数 {score:.2f}），下轮重试", "WARN")
            time.sleep(DIAOYU_FAIL_CLOSE_INTERVAL)
            continue
        human_click(win, pt[0], pt[1])
        clicks += 1
        log(f"[名望] 蛟魔探秘钓鱼失败：已点击面板 X 关闭 @({pt[0]},{pt[1]})"
            f"（第 {clicks} 次）", "SYS")
        time.sleep(DIAOYU_FAIL_CLOSE_INTERVAL)
    return False, (f"点击 X {clicks} 次后面板仍未关闭"
                   f"（{DIAOYU_FAIL_CLOSE_TIMEOUT:.0f}s 超时）")


def _retry_diaoyu_after_fail(win):
    """失败恢复链：关失败面板 → 点任务追踪绿字重走。

    任务追踪点击复用 task_tracker.track_task（与 follow 引擎同一实现，
    面板锚点/内容行/绿字定位共用）：点击后游戏自动寻路或在原地重新
    打开 NPC 对话（2026-11-17 13:04 实测点后 1s 出对话），入口选项
    「请将鱼竿借我一用！」由 DIALOG_OPTION_MAP 处理并重新 arm 钓鱼。
    返回 (是否已完成重试动作, 描述)。
    """
    closed, cinfo = _close_diaoyu_fail_panel(win)
    if not closed:
        return False, cinfo
    ok, info = task_tracker.track_task(win, TASK_TITLE)
    if ok:
        return True, f"{cinfo}；{info}（已重新点击任务追踪，重走蛟魔探秘）"
    return False, f"{cinfo}；任务追踪绿字点击失败: {info}"


def _maybe_retry_diaoyu_fail(win, items=None):
    """失败面板看门狗（extras 链每轮询调用，限频）：失败 → 关面板重走。

    覆盖两条失败路径：
    1. 小游戏循环 fail_detect 提前返回失败——窗口检测链路本轮已返回
       True，下一轮由本看门狗接管；
    2. 旧路径「标题瞬时消失误判结束」后面板重新出现在屏幕上（2026-11-17
       13:00 实机：循环按位置猜成命中区间返回成功，失败面板残留，任务
       追踪点击被面板拦截，任务卡到 300s 跟踪超时）——看门狗不依赖
       armed/小游戏返回结果，面板在场即恢复。
    items 门控：追踪面板 OCR 行不含「蛟魔探秘」时不截帧（其他任务零
    额外开销；失败面板不遮挡追踪面板，标题行每轮可见）。
    连续失败超过 DIAOYU_FAIL_RETRY_MAX 后停止自动重试并告警一次
    （防小游戏控制失准时无限空转）。返回是否已处理。
    """
    global _diaoyu_fail_watch_at, _diaoyu_fail_streak
    if _diaoyu_fail_streak >= DIAOYU_FAIL_RETRY_MAX:
        return False
    if items is not None and not any(
            "蛟魔探秘" in norm_text(txt)
            or _fuzzy_contains(norm_text(txt), "蛟魔探秘", threshold=0.8)
            for txt, _r, _s in items):
        return False
    now = time.time()
    if now - _diaoyu_fail_watch_at < DIAOYU_FAIL_WATCH_INTERVAL:
        return False
    _diaoyu_fail_watch_at = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if not _diaoyu_fail_panel_present(_bgr_frame(img)):
        return False
    _diaoyu_fail_streak += 1
    log(f"[名望] 蛟魔探秘钓鱼失败：检测到失败结果面板，关闭面板并重走任务"
        f"（连续第 {_diaoyu_fail_streak}/{DIAOYU_FAIL_RETRY_MAX} 次）", "SYS")
    ok, info = _retry_diaoyu_after_fail(win)
    log(f"[名望] 蛟魔探秘钓鱼失败重试: {info}", "SYS" if ok else "WARN")
    if _diaoyu_fail_streak >= DIAOYU_FAIL_RETRY_MAX:
        log(f"[名望] 蛟魔探秘钓鱼连续失败 {_diaoyu_fail_streak} 次，"
            f"停止自动重试（检查小游戏控制参数/站位）", "ERROR")
    return True


def _reset_diaoyu_fail_state():
    """钓鱼失败重试状态复位（新任务领取/小游戏成功时调用）。"""
    global _diaoyu_fail_watch_at, _diaoyu_fail_streak
    _diaoyu_fail_watch_at = 0.0
    _diaoyu_fail_streak = 0


def _mingwang_diaoyu_window_check(win):
    """检测并执行蛟魔探秘钓鱼小游戏（armed 门控 + 限频），返回是否已处理。

    与破除封印一致：入口选项被点击后（_arm_mingwang_diaoyu_check）才在
    POCHU_REGION 内匹配窗口标题 mingwang_diaochushuizhongguaiwu.png；
    窗口出现即阻塞执行共享闭环 pochufengyin.play_pochufengyin（**点击
    模式 + 冲刺连点 mash=True**：开始后按钮为「点击」，该游戏单击仅推进
    ~0.1 刻度，按三档节奏点不到目标带；fail_detect=True 检测「游戏失败」
    提前返回），标题消失即结束。检测限频
    MINGWANG_DIAOYU_CHECK_INTERVAL；未 armed/
    限频未到/未命中返回 False（热路径零成本）。extras 回调不携带整帧，
    armed 窗口内按限频自行截一帧（1s 一次）。
    失败结果面板在场时不再进入闭环（也不 disarm）——关闭面板与重走
    由 _maybe_retry_diaoyu_fail 看门狗负责。
    """
    global _mingwang_diaoyu_armed_at, _mingwang_diaoyu_last_check
    if _mingwang_diaoyu_armed_at <= 0 \
            or time.time() - _mingwang_diaoyu_armed_at \
            > MINGWANG_DIAOYU_ARM_TIMEOUT:
        return False
    if is_in_battle(win):
        return False
    now = time.time()
    if now - _mingwang_diaoyu_last_check < MINGWANG_DIAOYU_CHECK_INTERVAL:
        return False
    _mingwang_diaoyu_last_check = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    bgr = _bgr_frame(img)
    score, wpt = game_map.best_match_np(
        bgr, MINGWANG_DIAOYU_TITLE_ICON,
        region=_pochu_minigame.POCHU_REGION)
    if wpt is None or score < _pochu_minigame.POCHU_THRESHOLD:
        return False
    if _diaoyu_fail_panel_present(bgr):
        # 失败结果面板：交给看门狗关闭+重走，绝不再次进入闭环
        # （结果态没有可玩内容，进入只会空点面板按钮）
        return False
    log(f"[名望] 检测到蛟魔探秘钓鱼窗口 @({wpt[0]},{wpt[1]})"
        f"（匹配度 {score:.2f}）", "SYS")
    ok, info = _pochu_minigame.play_pochufengyin(
        win, MINGWANG_DIAOYU_TITLE_ICON, prefix="名望", label="蛟魔探秘钓鱼",
        mash=True, fail_detect=True)
    if ok:
        _mingwang_diaoyu_armed_at = 0.0
        _reset_diaoyu_fail_state()  # 成功：连续失败计数清零
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    return True
