"""名望·取人参果（仙族·初级）：清风 → 人参果园 → 「摇落人参果」长按小游戏。

流程（2026-12-30 实机全流程标定，佳期良年-道影）：
- 领取后追踪「看看五庄观的清风遇到什么麻烦了。」→ 引擎默认绿字点击
  「清风」自动寻路（长安→五庄观）到清风处自动弹三选项对话，选「武尊神
  遣我过来帮忙一下。」（DIALOG_OPTION_MAP）→ 无选项交代台词「三界上下，
  人参果树便只有这一棵…」点屏推进（DIALOG_SKIP_TEXTS）→ 追踪「点击
  人参果树，催动法力将奇怪的人参果摇下来。」→ 默认绿字点击「人参果树」
  自动寻路到人参果园（28,33）→ 自动弹人参果树对话「请在人参果树下打坐，
  催动法力将奇怪的人参果摇下来。」选「开始打坐催动法力。」→ 弹出
  「摇落人参果」小游戏窗口。
- 小游戏（复用 minigames/pochufengyin 长按引擎：hold=True +
  hold_catch=True + fail_detect=True）：点「开始」进入 10 秒倒计时（按钮
  变「长按」），1~10 区间随机高亮一个目标带（提示「请长按按钮，将游标
  保持在N区间的位置」，target 模板命中 0.985 定位带中心）；长按推进
  ~2.7 刻度/秒、松手回落 ~1.0 刻度/秒（2026-12-30 实测：按住 3.2s
  P 0→8.5，松手 2.5s P 8.47→5.98，进带不锁定）→ 长按运输推过带上缘后
  松手回落至带中心 C、切换短段长按 bang-bang 维持到倒计时结束。游标在
  目标带内倒计时结束 = 成功：奖励飘字（经验/积分/5 点名望）+ 人参果树
  台词「少侠已成功将奇怪的人参果摇落…」（无选项）、追踪面板消失 →
  follow 判定完成（一次成功即完成整个任务，无需重复摇果）。
- 失败（倒计时结束游标不在带内）：红字「游戏失败」（模板
  pochu_youxishibai 实测 0.993）+ 人参果树对话「这次没有成功摇落人参果，
  请少侠再接再厉，不屈不挠，再次挑战！」（无选项，点屏关闭）→ 失败面板
  不自动关闭（X 模板 pochu_guanbi 命中 0.994），由本模块看门狗关闭 X 后
  重点任务追踪绿字重走：游戏原地重开人参果树对话 → 入口选项由对话表
  处理并重新 arm → 新一局窗口出现。
- 窗口标题模板 mingwang_yaoluorenshenguo.png（188x21，**整片裁在弹窗
  深色标题条内**——含窗口外背景的裁片在别的站位只有 0.94~0.97 且受
  世界背景影响；条内裁片全帧 1.000、非窗口帧 ≤0.30）。「开始」按钮/
  目标高亮带模板复用 kezhan_pochufengyin_kaishi/target（实测 1.000 /
  0.985），「长按」按钮复用通用美术 xuanshu_diaoyu_changan（0.999）。

import 期零副作用；不 import tasks/*。
"""
import time

from ..core.app_utils import log, norm_text
from ..device import map as game_map
from ..device import task_tracker
from ..device.map import bgr_frame as _bgr_frame
from ..device.battle import is_in_battle
from . import pochufengyin as _pochu_minigame
from .mingwang_common import TASK_TITLE

# 窗口标题模板（「摇落人参果」金色标题，裁在弹窗标题条内）
RSG_TITLE_ICON = "mingwang_yaoluorenshenguo.png"
# 「长按」按钮（同引擎通用美术，与玄枢钓鱼/开采石头同一按钮图形）
RSG_HOLD_ICON = "xuanshu_diaoyu_changan.png"
# 人参果树对话入口选项（点击后 arm 小游戏窗口检测）
RSG_ARM_OPTION = "开始打坐催动法力。"
RSG_ARM_TIMEOUT = _pochu_minigame.POCHU_ARM_TIMEOUT        # armed 时限（秒）
RSG_CHECK_INTERVAL = _pochu_minigame.POCHU_CHECK_INTERVAL  # 检测限频（秒）
# 失败看门狗（对齐蛟魔探秘钓鱼）：
# - items 门控：追踪面板 OCR 行不含「取人参果」时不截帧（其他任务零开销）
# - 失败结果面板不自动关闭：点 X 关闭（标题+游戏失败双模板复核，正常游戏
#   中的面板绝不点 X）→ 重点任务追踪绿字重走
# - 同一任务领取期间连续失败 RSG_FAIL_RETRY_MAX 次后停止自动重试并告警
RSG_TASK_GATE = "取人参果"
RSG_FAIL_WATCH_INTERVAL = 1.0     # 失败面板看门狗检测限频（热路径，秒）
RSG_FAIL_CLOSE_TIMEOUT = 4.0      # 点 X 后等待面板关闭的时限（秒）
RSG_FAIL_RETRY_MAX = 5            # 连续失败自动重试上限（同一任务领取期间）
_rsg_armed_at = 0.0               # 入口选项点击时间；>0 且未超时=窗口检测开启
_rsg_last_check = 0.0             # 上次窗口检测时间（限频）
_rsg_fail_watch_at = 0.0          # 看门狗上次检测时间（限频）
_rsg_fail_streak = 0              # 连续失败重试次数（成功/新领取复位）


def _reset_renshenguo_state():
    """取人参果状态复位（新任务领取成功/跨任务防残留）。"""
    global _rsg_armed_at, _rsg_last_check, _rsg_fail_watch_at, _rsg_fail_streak
    _rsg_armed_at = 0.0
    _rsg_last_check = 0.0
    _rsg_fail_watch_at = 0.0
    _rsg_fail_streak = 0


def _reset_renshenguo_fail_state():
    """失败重试计数清零（小游戏成功时调用）。"""
    global _rsg_fail_watch_at, _rsg_fail_streak
    _rsg_fail_watch_at = 0.0
    _rsg_fail_streak = 0


def _arm_renshenguo_check(opt):
    """人参果树打坐选项被点击 → 开启「摇落人参果」窗口检测（armed 门控）。"""
    global _rsg_armed_at
    if opt == RSG_ARM_OPTION:
        _rsg_armed_at = time.time()
        log(f"[名望] 已点击取人参果打坐选项，开启摇落人参果窗口检测"
            f"（{RSG_ARM_TIMEOUT}s 内有效）", "SYS")


def _rsg_fail_panel_present(bgr):
    """摇落人参果「游戏失败」结果态：标题 + 游戏失败双模板同一帧命中。"""
    return _pochu_minigame.pochu_fail_panel_present(bgr, RSG_TITLE_ICON)


def _close_rsg_fail_panel(win):
    """点面板右上角 X 关闭「游戏失败」结果面板，轮询标题模板确认关闭。"""
    return _pochu_minigame.close_pochu_fail_panel(
        win, RSG_TITLE_ICON, prefix="名望", label="取人参果",
        timeout=RSG_FAIL_CLOSE_TIMEOUT)


def _retry_rsg_after_fail(win):
    """失败恢复链：关失败面板 → 点任务追踪绿字重走。

    任务追踪绿字点击复用 task_tracker.track_task（与 follow 引擎同一
    实现）：点击「人参果树」链接后游戏原地重开人参果树对话，入口选项
    「开始打坐催动法力。」由 DIALOG_OPTION_MAP 处理并重新 arm。
    返回 (是否已完成重试动作, 描述)。
    """
    closed, cinfo = _close_rsg_fail_panel(win)
    if not closed:
        return False, cinfo
    ok, info = task_tracker.track_task(win, TASK_TITLE)
    if ok:
        return True, f"{cinfo}；{info}（已重新点击任务追踪，重走取人参果）"
    return False, f"{cinfo}；任务追踪绿字点击失败: {info}"


def _maybe_retry_renshenguo_fail(win, items=None):
    """失败面板看门狗（extras 链每轮询调用，限频）：失败 → 关面板重走。

    失败对话「这次没有成功摇落人参果…」由 DIALOG_SKIP_TEXTS 点屏关闭
    后，面板标题重新可见，本看门狗才命中（对话框盖住标题时双模板判定
    不命中，避免误点）。items 门控：追踪面板 OCR 行不含「取人参果」时
    不截帧（其他任务零开销）。连续失败超过 RSG_FAIL_RETRY_MAX 后停止
    自动重试并告警一次（防小游戏控制失准时无限空转）。返回是否已处理。
    """
    global _rsg_fail_watch_at, _rsg_fail_streak
    if _rsg_fail_streak >= RSG_FAIL_RETRY_MAX:
        return False
    if items is not None and not any(
            RSG_TASK_GATE in norm_text(txt) for txt, _r, _s in items):
        return False
    now = time.time()
    if now - _rsg_fail_watch_at < RSG_FAIL_WATCH_INTERVAL:
        return False
    _rsg_fail_watch_at = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if not _rsg_fail_panel_present(_bgr_frame(img)):
        return False
    _rsg_fail_streak += 1
    log(f"[名望] 取人参果摇落失败：检测到失败结果面板，关闭面板并重走任务"
        f"（连续第 {_rsg_fail_streak}/{RSG_FAIL_RETRY_MAX} 次）", "SYS")
    ok, info = _retry_rsg_after_fail(win)
    log(f"[名望] 取人参果摇落失败重试: {info}", "SYS" if ok else "WARN")
    if _rsg_fail_streak >= RSG_FAIL_RETRY_MAX:
        log(f"[名望] 取人参果连续失败 {_rsg_fail_streak} 次，"
            f"停止自动重试（检查小游戏控制参数/站位）", "ERROR")
    return True


def _renshenguo_window_check(win):
    """检测并执行「摇落人参果」小游戏（armed 门控 + 限频），返回是否已处理。

    打坐选项点击后（_arm_renshenguo_check）才在 POCHU_REGION 内匹配窗口
    标题 RSG_TITLE_ICON；窗口出现即阻塞执行共享闭环
    play_pochufengyin（**长按运输 + 短段长按维持** hold=True +
    hold_catch=True + 「长按」按钮模板 + fail_detect=True 检测「游戏失败」
    提前返回），标题消失即结束。失败结果面板在场时不再进入闭环（也不
    disarm）——关闭面板与重走由 _maybe_retry_renshenguo_fail 看门狗负责。
    未 armed/限频未到/未命中返回 False（热路径零成本）。
    """
    global _rsg_armed_at, _rsg_last_check
    if _rsg_armed_at <= 0 \
            or time.time() - _rsg_armed_at > RSG_ARM_TIMEOUT:
        return False
    if is_in_battle(win):
        return False
    now = time.time()
    if now - _rsg_last_check < RSG_CHECK_INTERVAL:
        return False
    _rsg_last_check = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    bgr = _bgr_frame(img)
    score, wpt = game_map.best_match_np(
        bgr, RSG_TITLE_ICON, region=_pochu_minigame.POCHU_REGION)
    if wpt is None or score < _pochu_minigame.POCHU_THRESHOLD:
        return False
    if _rsg_fail_panel_present(bgr):
        # 失败结果面板：交给看门狗关闭+重走，绝不再次进入闭环
        # （结果态没有可玩内容，进入只会空点面板按钮）
        return False
    log(f"[名望] 检测到摇落人参果窗口 @({wpt[0]},{wpt[1]})"
        f"（匹配度 {score:.2f}）", "SYS")
    ok, info = _pochu_minigame.play_pochufengyin(
        win, RSG_TITLE_ICON, prefix="名望", label="摇落人参果",
        hold=True, action_icon=RSG_HOLD_ICON, hold_catch=True,
        fail_detect=True)
    if ok:
        _rsg_armed_at = 0.0
        _reset_renshenguo_fail_state()  # 成功：连续失败计数清零
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    return True
