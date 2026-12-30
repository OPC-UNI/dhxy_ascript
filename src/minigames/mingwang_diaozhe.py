"""名望·钓者丹心（人族·中级）：翠花 → 姜小丫 → 钓鱼小游戏（长按运输+短段长按维持）。

流程（2026-12-30 实机全流程标定，佳期良年-道影，人族中级卡片）：
- 山河名望看板接取「钓者丹心」→ 瑶姬之魂台词「少侠可前去女儿村，看看
  翠花遇到什么麻烦了。」（无选项；对话模板门控点屏/剧情兜底推进）→
  追踪「看看女儿村的翠花遇到什么麻烦了」→ 引擎默认绿字点击「翠花」
  自动寻路（长安驿站传送到女儿村，扣 360 两路费）→ 自动弹翠花三选项
  对话「药园里那些平时没有毒性的药草竟也开始携带剧毒…」选「是瑶姬大人
  遣我过来帮忙的。」（DIALOG_OPTION_MAP）→ 无选项台词「原来是少侠，早便
  听闻少侠智勇双全…劳烦少侠找到姜小丫那丫头，取几株莲星草回来吧。」
  （正文内嵌绿字 姜小丫/莲星草，剧情兜底按最宽文字行中心点屏即推进）→
  追踪「找到姜小丫，讨要几株莲星草。」：**「姜小丫」是亮绿下划线导航
  链接（实测下划线 y=270 x54..98），「莲星草」是纯绿字物品说明链接、
  严禁点击**——green_picker 只点「姜小丫」，读不到返回 PICK_FAIL 拒绝
  行级兜底。
- 点「姜小丫」自动寻路（女儿村内）到姜小丫处 → 自动弹三选项对话
  「小鱼儿呀小鱼儿，快快上勾呀，让我也跟老祖宗一样，成为大英雄呀！」
  选「看我的吧！」（DIALOG_OPTION_MAP；点击后 arm 窗口检测）→ 弹出
  「钓鱼」小游戏窗口（标题美术复用 xuanshu_diaoyu.png，与玄枢钓鱼/客栈
  愿者上钩同款：窗口帧 1.000 / 非窗口帧 ≤0.44；「开始」按钮复用
  kezhan_pochufengyin_kaishi 0.999，提示「请长按按钮，保持游标停留在N
  区间的位置」，本次实测目标带「1区间」= L=0.0 R=1.1 C=0.5）。
- 小游戏（复用 minigames/pochufengyin 长按引擎：hold=True + hold_catch=True
  + fail_detect=True，长按按钮 xuanshu_diaoyu_changan.png；2026-12-30 探针
  实机验证：长按运输→回落→短段长按维持，命中区间 P=0.23∈[0.0,1.1]）→
  成功（游标停在目标区间到倒计时结束）→ 窗口关闭、追踪面板消失 →
  follow 判定任务完成（一次成功即完成整个任务）。
- 失败（倒计时结束游标不在带内）：红字「游戏失败」（fail_detect 提前返回
  失败）→ 看门狗等失败对话退场、失败面板关闭（面板仍在时点右上角 X，
  已自动关闭则跳过）→ 点击任务追踪「姜小丫」绿字重走（游戏原地重开
  姜小丫对话 → 选项「看我的吧！」重新 arm → 新一局窗口出现）；连续
  失败 DZ_FAIL_RETRY_MAX 次停止自动重试并告警一次。

import 期零副作用；不 import tasks/*。
"""
import time

from ..core.app_utils import log, norm_text
from ..device import map as game_map
from ..device import task_tracker
from ..device.map import bgr_frame as _bgr_frame
from ..device.battle import is_in_battle
from ..device.dialog_common import dialog_frame_score, DIALOG_FRAME_THRESHOLD
from . import pochufengyin as _pochu_minigame
from .mingwang_common import TASK_TITLE, _seal_link_point, _seal_sig

# ---- 钓者丹心（人族）：翠花 → 姜小丫 → 钓鱼小游戏 ----
DZ_TASK_GATE = "钓者丹心"                    # 失败看门狗 items 门控（追踪标题行）
DZ_TRACK_KEYWORDS = ("讨要几株莲星草", "找到姜小丫")  # 跟踪阶段触发词
DZ_LINK_KEYWORDS = ("姜小丫",)               # 导航绿字（「莲星草」物品链接严禁点击）
DZ_TITLE_ICON = "xuanshu_diaoyu.png"         # 「钓鱼」窗口标题（玄枢/客栈共用美术）
DZ_HOLD_ICON = "xuanshu_diaoyu_changan.png"  # 「长按」按钮（开始后出现）
DZ_ARM_OPTION = "看我的吧！"                 # 姜小丫对话入口选项（点击后 arm 窗口检测）
DZ_ARM_TIMEOUT = _pochu_minigame.POCHU_ARM_TIMEOUT        # armed 时限（秒）
DZ_CHECK_INTERVAL = _pochu_minigame.POCHU_CHECK_INTERVAL  # 检测限频（秒）
DZ_FAIL_WATCH_INTERVAL = 1.0     # 失败看门狗检测限频（热路径，秒）
DZ_FAIL_RETRY_DELAY = 2.0        # 判负后等失败对话/面板退场的重试延迟（秒）
DZ_FAIL_CLOSE_TIMEOUT = 4.0      # 点 X 后等待失败面板关闭的时限（秒）
DZ_FAIL_RETRY_MAX = 5            # 连续失败自动重试上限（同一任务领取期间）
_dz_armed_at = 0.0           # 入口选项点击时间；>0 且未超时=窗口检测开启
_dz_last_check = 0.0         # 上次窗口检测时间（限频）
_dz_fail_streak = 0          # 连续失败重试次数（成功/新领取复位）
_dz_retry_at = 0.0           # >0 = 待重试（到点后看门狗关面板/退场后重走）
_dz_retry_watch_at = 0.0     # 看门狗上次检测时间（限频）


def _reset_diaozhe_state():
    """钓者丹心状态复位（新任务领取成功/跨任务防残留）。"""
    global _dz_armed_at, _dz_last_check, _dz_fail_streak, _dz_retry_at, \
        _dz_retry_watch_at
    _dz_armed_at = 0.0
    _dz_last_check = 0.0
    _dz_fail_streak = 0
    _dz_retry_at = 0.0
    _dz_retry_watch_at = 0.0


def _reset_diaozhe_fail_state():
    """失败重试计数清零（小游戏成功时调用）。"""
    global _dz_fail_streak, _dz_retry_at, _dz_retry_watch_at
    _dz_fail_streak = 0
    _dz_retry_at = 0.0
    _dz_retry_watch_at = 0.0


def _arm_diaozhe_check(opt):
    """姜小丫「看我的吧！」选项被点击 → 开启钓鱼窗口检测（armed 门控）。"""
    global _dz_armed_at
    if opt == DZ_ARM_OPTION:
        _dz_armed_at = time.time()
        log(f"[名望] 已点击钓者丹心钓鱼选项，开启钓鱼窗口检测"
            f"（{DZ_ARM_TIMEOUT}s 内有效）", "SYS")


def _dz_trigger(sig):
    """追踪面板文案是否触发钓者丹心跟踪阶段（讨要莲星草）。"""
    return any(kw in sig for kw in DZ_TRACK_KEYWORDS)


def _dz_link_point(items, img_np):
    """定位「姜小丫」导航绿字，返回点击点或 None。

    「莲星草」是纯绿文字物品说明链接（无下划线），严禁点击；只按
    「姜小丫」定位（下划线吸附）。限定追踪面板列（panel_row_xmax，
    排除居中对话框同名文案）。未读出返回 None，由调用方等待重试
    （禁止行级兜底）。
    """
    xmax = task_tracker.panel_row_xmax(img_np)
    panel = [it for it in items
             if it[2] >= 0.55 and it[1][0] < xmax]
    for kw in DZ_LINK_KEYWORDS:
        pt = _seal_link_point(panel, img_np, kw)
        if pt is not None:
            return pt
    return None


def _dz_green_picker(items, img_np):
    """track_task green_picker：钓者丹心只点「姜小丫」导航绿字。

    触发词在但链接未读出 → 返回 PICK_FAIL 等待重试：引擎行级兜底可能
    点到同一行的「莲星草」物品说明绿字（点开物品说明）。第一阶段
    「看看女儿村的翠花遇到什么麻烦了」不含触发词 → 返回 None 交引擎
    默认选择（点「翠花」链接）。
    """
    if not _dz_trigger(_seal_sig(items)):
        return None
    pt = _dz_link_point(items, img_np)
    if pt is None:
        return task_tracker.PICK_FAIL
    return pt


def _dz_fail_panel_present(bgr):
    """钓者丹心「游戏失败」结果态：标题 + 游戏失败双模板同一帧命中。"""
    return _pochu_minigame.pochu_fail_panel_present(bgr, DZ_TITLE_ICON)


def _close_dz_fail_panel(win):
    """点面板右上角 X 关闭「游戏失败」结果面板，轮询标题模板确认关闭。"""
    return _pochu_minigame.close_pochu_fail_panel(
        win, DZ_TITLE_ICON, prefix="名望", label="钓者丹心",
        timeout=DZ_FAIL_CLOSE_TIMEOUT)


def _schedule_dz_retry():
    """判负 → 计数并安排一次重走；超上限停止自动重试并告警一次。"""
    global _dz_fail_streak, _dz_retry_at, _dz_retry_watch_at
    _dz_fail_streak += 1
    if _dz_fail_streak > DZ_FAIL_RETRY_MAX:
        _dz_retry_at = 0.0  # 封顶后清掉残留的待重试
        if _dz_fail_streak == DZ_FAIL_RETRY_MAX + 1:
            log(f"[名望] 钓者丹心连续失败 {DZ_FAIL_RETRY_MAX} 次，"
                f"停止自动重试（检查小游戏控制参数/站位）", "ERROR")
        return
    _dz_retry_at = time.time() + DZ_FAIL_RETRY_DELAY
    _dz_retry_watch_at = 0.0
    log(f"[名望] 钓者丹心钓鱼失败，{DZ_FAIL_RETRY_DELAY:.0f}s 后重走任务"
        f"（连续第 {_dz_fail_streak}/{DZ_FAIL_RETRY_MAX} 次）", "SYS")


def _maybe_retry_diaozhe_fail(win, items=None):
    """失败重试看门狗（extras 链每轮询调用，限频）。返回是否已处理。

    判负后：失败对话在场时先等剧情兜底点屏关闭（不叠操作）→ 失败结果
    面板仍在则点右上角 X 关闭（该变体失败面板可能自动关闭，已不在场
    直接跳过）→ 点任务追踪「姜小丫」绿字重走（游戏原地重开姜小丫对话
    → 选项「看我的吧！」由对话表处理并重新 arm → 新一局窗口出现；
    绿字用 _dz_green_picker 只点「姜小丫」不点「莲星草」）。items 门控：
    追踪面板 OCR 行不含「钓者丹心」时不截帧（其他任务零开销）。每次
    失败只重走一次（点击失败/未触发对话由 follow 超时轮次兜底）。
    """
    global _dz_retry_at, _dz_retry_watch_at
    if _dz_retry_at <= 0:
        return False
    if _dz_armed_at > 0:
        # 入口选项已被重新点击（新一局进行中/即将开始）：取消待重试，
        # 防止重试链接在游戏窗口出现后被误点
        _dz_retry_at = 0.0
        return False
    if items is not None and not any(
            DZ_TASK_GATE in norm_text(txt) for txt, _r, _s in items):
        return False
    now = time.time()
    if now < _dz_retry_at \
            or now - _dz_retry_watch_at < DZ_FAIL_WATCH_INTERVAL:
        return False
    _dz_retry_watch_at = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        # 失败提示对话仍在：交给剧情兜底点屏关闭，不叠操作
        return False
    bgr = _bgr_frame(img)
    if _pochu_minigame.pochu_panel_present(bgr, DZ_TITLE_ICON):
        closed, cinfo = _close_dz_fail_panel(win)
        if not closed:
            log(f"[名望] 钓者丹心失败重试：{cinfo}", "WARN")
            _dz_retry_at = 0.0  # 交由 follow 超时轮次兜底，避免空转
            return True
    else:
        cinfo = "失败面板已不在场"
    ok, info = task_tracker.track_task(
        win, TASK_TITLE, green_picker=_dz_green_picker)
    _dz_retry_at = 0.0  # 单次尝试：失败由 follow 超时轮次兜底
    log(f"[名望] 钓者丹心失败重试：{cinfo}；"
        f"{'已点击任务追踪绿字重走' if ok else '任务追踪绿字点击失败'}"
        f"（{info}）", "SYS" if ok else "WARN")
    return True


def _diaozhe_window_check(win):
    """检测并执行钓者丹心钓鱼小游戏（armed 门控 + 限频），返回是否已处理。

    「看我的吧！」选项点击后（_arm_diaozhe_check）才在 POCHU_REGION 内
    匹配窗口标题 xuanshu_diaoyu.png；窗口出现即阻塞执行共享闭环
    play_pochufengyin（**长按运输 + 短段长按维持** hold=True +
    hold_catch=True + 「长按」按钮模板 + fail_detect=True 检测「游戏失败」
    提前返回），标题消失即结束。失败结果面板在场时不再进入闭环（也不
    disarm）——关闭面板与重走由 _maybe_retry_diaozhe_fail 看门狗负责。
    未 armed/限频未到/未命中返回 False（热路径零成本）。
    """
    global _dz_armed_at, _dz_last_check
    if _dz_armed_at <= 0 \
            or time.time() - _dz_armed_at > DZ_ARM_TIMEOUT:
        return False
    if is_in_battle(win):
        return False
    now = time.time()
    if now - _dz_last_check < DZ_CHECK_INTERVAL:
        return False
    _dz_last_check = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    bgr = _bgr_frame(img)
    score, wpt = game_map.best_match_np(
        bgr, DZ_TITLE_ICON, region=_pochu_minigame.POCHU_REGION)
    if wpt is None or score < _pochu_minigame.POCHU_THRESHOLD:
        return False
    if _dz_fail_panel_present(bgr):
        # 失败结果面板：交给看门狗关闭+重走，绝不再次进入闭环
        # （结果态没有可玩内容，进入只会空点面板按钮）
        return False
    log(f"[名望] 检测到钓者丹心钓鱼窗口 @({wpt[0]},{wpt[1]})"
        f"（匹配度 {score:.2f}）", "SYS")
    ok, info = _pochu_minigame.play_pochufengyin(
        win, DZ_TITLE_ICON, prefix="名望", label="钓者丹心",
        hold=True, action_icon=DZ_HOLD_ICON, hold_catch=True,
        fail_detect=True)
    if ok:
        _dz_armed_at = 0.0
        _reset_diaozhe_fail_state()  # 成功：连续失败计数清零
    elif "游戏失败" in info:
        _dz_armed_at = 0.0
        _schedule_dz_retry()
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    return True
