"""组队流程编排（五倍 / 修罗 / 种族比武共用）。

只做任务无关的编排：检查队伍、自动建队、缺人补人、喊话、非队长保持
与自动归队。任务差异全部由构造参数注入：

- prefix：日志前缀（如 "[五倍]"），派生 "[创建队伍]"/"[归队]" 后缀
- min_members：最少人数，可传 int 或返回 int 的 callable
- auto_rejoin：读取自动归队开关的 callable
- shout_text：读取本轮喊话内容的 callable（空字符串=不喊话）
- check/recog/shout interval：沿用任务模块的校准常量

组队机制本身仍在 device/team.py；本模块只负责流程与日志。
"""
import re
import time

from ascript.windows.hardware.keyboard import Keyboard

from ..core import app_utils
from ..core.app_utils import log
from ..device import battle
from ..device import tab_group
from ..device import team
from ..device.battle import is_in_battle, is_in_battle_frame


# 战斗中队伍检查顺延（2026-11-26 实机教训）：12:39:48 首次检查按钮未命中，
# 重试 sleep 2s 跨进 12:39:51 的第 29 场战斗，12:39:54 在战斗中把「组队
# 菜单中无『队伍信息』」当确定性未组队，队长被误转保持模式跳过核心流程。
# 战斗中组队按钮/菜单不可读、队伍面板会干扰战斗——队伍身份一律不在战斗
# 期间判定。该描述刻意不含「未组队」「非队长」字样，不触发
# team.is_definitive_not_leader（调用方按瞬态失败在战后重查）。
BATTLE_DEFER_INFO = "战斗中，队伍检查顺延到战斗结束后重查"

# 组号模式当前画面不在队长 Tab（pass 切回失败残留/用户切走）时的队伍
# 检查顺延信息：先尝试切回队长 Tab，切不回按瞬态失败顺延——不得在
# 队员屏上开队伍面板判身份（队员账号的面板必然没有「解散队伍」，会被
# 误判确定性非队长 → 队长任务转永久保持模式；2026-12-31 修罗实机）。
# 描述刻意不含「未组队」「非队长」字样，防触发 is_definitive_not_leader。
OFF_LEADER_DEFER_INFO = "当前画面不是队长 Tab，队伍检查顺延到切回队长 Tab 后"

# 申请态独立快轮询间隔（秒）：队伍信息检查与申请检查分开处理（用户
# 2026-12-17 规则）——zudui_item2（申请待处理态）单帧条带模板匹配
# 很轻量，等待补人期间按此节奏独立快查，有申请立即打开申请面板补人，
# 不必等队伍信息检查的 10s 间隔。
APPLY_POLL_INTERVAL = 1.0


# ---- 条状区暂离检测与组号归队（阿三历练/天庭降妖共用，2026-12-22） ----
# 战斗结束后死亡队员不一定回轮回司而是留在原地：队长视角条状区
# （580,57-938,134）出现「暂离」标记（多人暂离=多个）；发现后检查队伍
# 信息，组号模式切到队员 Tab，同条状区「归队」按钮点击即归队（可能走
# 过去，有耗时）。战斗结束后 + 领取任务前各查一次。
STRIP_AWAY_CLEAR_TIMEOUT = 60.0    # 点归队后等队长视角暂离标记减少上限（秒）
STRIP_AWAY_POLL_INTERVAL = 1.0     # 等待轮询间隔（秒）
_strip_away_non_group_noted = {}   # prefix -> bool（非组号提示去重）


def wait_strip_away_cleared(win, expect_max, timeout=STRIP_AWAY_CLEAR_TIMEOUT,
                            interval=STRIP_AWAY_POLL_INTERVAL,
                            is_battle_fn=None):
    """等队长视角条状区暂离标记数降到 expect_max 及以下（归队走回耗时）。"""
    battle_fn = is_battle_fn or is_in_battle_frame
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(interval)
            continue
        if battle_fn(img):
            return False, "等待归队期间进入战斗，中止等待"
        last = len(team.scan_strip_zanli(img))
        if last <= expect_max:
            return True, f"条状区暂离标记已清除（剩余 {last} 处）"
        time.sleep(interval)
    return False, (f"等待 {int(timeout)}s 后条状区仍有 {last} 处暂离标记"
                   f"（可能仍在走回归队，稍后复查）")


def handle_strip_away(win, *, prefix, stage="", img=None,
                      is_battle_fn=None, wait_cleared_fn=None):
    """条状区暂离检测 → 队伍信息检查 → 组号切 Tab 点归队 → 等归队生效。

    触发点：战斗结束胜利路径（_on_battle_end）与领取任务前（run_loop）。
    prefix：任务日志前缀（如「阿三历练」「天庭降妖」）；stage 拼进日志标签。
    返回 (是否检测到暂离, 描述)；异常吞掉只告警，不阻断主流程。
    """
    tag = f"[{prefix}][{stage}]" if stage else f"[{prefix}]"
    battle_fn = is_battle_fn or is_in_battle_frame
    wait_fn = wait_cleared_fn or (
        lambda w, emax: wait_strip_away_cleared(
            w, emax, is_battle_fn=battle_fn))
    try:
        if not team.STRIP_REJOIN_ENABLED:
            return False, "条状区归队开关关闭"
        if tab_group.pass_active:
            return False, "组号 pass 进行中，跳过暂离检查"
        if img is None:
            img = win.capture(force_activate=False)
        if img is None:
            return False, "截图失败"
        if battle_fn(img):
            return False, "战斗中，跳过暂离检查"
        hits = team.scan_strip_zanli(img)
        if not hits:
            _strip_away_non_group_noted[prefix] = False
            return False, "条状区无暂离标记"
        log(f"{tag} 条状区检测到 {len(hits)} 处队员暂离标记", "WARN")
        # 检查队伍信息（确认暂离成员；面板读不到时按条状区标记继续）
        ok, _away, info = team.scan_away_members(win)
        if ok:
            log(f"{tag} 队伍信息检查: {info}", "SYS")
        else:
            log(f"{tag} 队伍信息检查失败: {info}（按条状区标记继续）", "WARN")
        if not tab_group.active():
            if not _strip_away_non_group_noted.get(prefix, False):
                _strip_away_non_group_noted[prefix] = True
                log(f"{tag} 非组号模式，无法切换队员 Tab 点击归队（请人工处理）",
                    "WARN")
            return True, "非组号模式跳过归队"
        img2 = win.capture(force_activate=False)
        if img2 is None:
            log(f"{tag} 队伍信息检查后截图失败，跳过归队", "WARN")
            return True, "截图失败"
        if battle_fn(img2):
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
        cleared, wait_info = wait_fn(win, expect_max)
        log(f"{tag} 归队等待: {wait_info}", "SYS" if cleared else "WARN")
        return True, f"{pass_info}；{wait_info}"
    except Exception as e:
        log(f"{tag} 暂离检查异常: {e}", "WARN")
        return False, f"暂离检查异常: {e}"


class TeamWaitGiveUp(Exception):
    """队长缺人等待命中切换条件（超时/到点）：放弃本次运行该任务。

    由 monitor_team_and_fill 在非战斗的安全点（面板/补人动作结束后）
    抛出，任务主循环捕获后正常返回结束原因（队列继续下一任务）；
    keep_alive / 非等待状态不抛出。
    """


def wait_give_up_reason(policy, wait_since, now):
    """组队等待切换判定：返回放弃原因字符串，未命中返回 None。

    policy：{"timeout_minutes": int|None, "deadline": (时, 分)|None}；
    - 超时：本次连续缺人等待（wait_since 起）≥ timeout_minutes 分钟
    - 到点：本地时间 ≥ 每日截止时刻
    """
    if not policy:
        return None
    minutes = policy.get("timeout_minutes")
    if minutes and wait_since is not None and now - wait_since >= minutes * 60:
        return (f"组队等待超时（已等待 {minutes} 分钟仍未组满），"
                f"放弃本次任务，切换下一任务")
    deadline = policy.get("deadline")
    if deadline:
        lt = time.localtime(now)
        dh, dm = deadline
        if (lt.tm_hour, lt.tm_min) >= (dh, dm):
            return (f"已过组队等待截止时刻 {dh:02d}:{dm:02d}，仍未组满，"
                    f"放弃本次任务，切换下一任务")
    return None


def _in_battle(win):
    """战斗判定：战斗线程确认态优先（零成本内存读），单帧判定兜底。

    战斗线程的确认态覆盖战斗全程；进场确认前约 1s 的窗口由单帧模板
    判定补位。组号 pass 期间 is_in_battle 恒 True，检查同样顺延。
    """
    return battle.watch_in_battle() or is_in_battle(win)


class TeamFlow:
    """一个任务模式的组队流程实例（持有喊话限频状态）。"""

    def __init__(self, *, prefix, min_members, auto_rejoin, shout_text,
                 check_retry_interval=10, recog_retry_interval=3,
                 shout_min_interval=30, kick_overdue=None, kick_timeout=None,
                 wait_policy=None):
        self.prefix = prefix
        self.create_prefix = prefix + "[创建队伍]"
        self.rejoin_prefix = prefix + "[归队]"
        self._min_members = min_members
        self._auto_rejoin = auto_rejoin
        self._shout_text = shout_text
        self.check_retry_interval = check_retry_interval
        self.recog_retry_interval = recog_retry_interval
        self.shout_min_interval = shout_min_interval
        # 暂离超时自动请离（修罗设置开关/超时）：None = 保持原行为
        # （始终请离、默认阈值）；callable/常量由任务注入。关闭时组号
        # 暂离队员归队 pass 仍照常执行（仅不请离）。
        self._kick_overdue = kick_overdue
        self._kick_timeout = kick_timeout
        # 组队等待切换条件读取器（修罗/五倍注入）：callable 返回
        # {"timeout_minutes": int|None, "deadline": (时, 分)|None} 或 None。
        # 默认 None：其余任务行为不变。
        self._wait_policy = wait_policy
        self._shout_last_at = 0.0

    def wait_policy(self):
        """当前生效的组队等待切换条件；未启用或组号模式返回 None。"""
        if self._wait_policy is None:
            return None
        try:
            policy = self._wait_policy()
        except Exception:
            return None
        if not policy or tab_group.active():
            return None
        return policy

    def deadline_give_up_reason(self, now=None):
        """到点条件判定（无任务时跳过/正常轮次入口用）：已过截止时刻返回原因。"""
        policy = self.wait_policy()
        if not policy or not policy.get("deadline"):
            return None
        now = time.time() if now is None else now
        return wait_give_up_reason(policy, None, now)

    def _team_min(self):
        value = self._min_members
        return value() if callable(value) else value

    def _kick_overdue_now(self):
        value = self._kick_overdue
        if value is None:
            return True
        return bool(value() if callable(value) else value)

    def _kick_timeout_now(self):
        value = self._kick_timeout
        return value() if callable(value) else value

    def check_team_ready(self, win, create_if_missing=False,
                         away_handling=True):
        """领取前队伍检查：一次面板开关，结果顺带更新悬浮层队伍行。

        战斗期间不检查；检查期间开打的结果一并作废（见 BATTLE_DEFER_INFO）
        ——战斗中组队菜单/面板读数不可信，交调用方战后重查。
        away_handling=False：只读身份/人数，不替暂离队员归队、不请离
        （战斗失败恢复的轮回司身份检查用，见 team.check_team_min）。
        """
        if _in_battle(win):
            return "not_leader", BATTLE_DEFER_INFO
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            # 组号：画面在队员 Tab——队员屏开面板必然「无解散队伍」，
            # 不得当作身份结论；先切回，切不回按瞬态顺延
            return "not_leader", OFF_LEADER_DEFER_INFO
        status, info, members = team.check_team_min(
            win, min_members=self._team_min(), allow_kick=True,
            create_if_missing=create_if_missing, prefix=self.create_prefix,
            kick_timeout=self._kick_timeout_now(),
            kick_overdue=self._kick_overdue_now(),
            away_handling=away_handling)
        if _in_battle(win):
            # 检查期间进入战斗：本次读到的身份/人数可能来自战斗界面或
            # 被战斗打断的菜单，不能作为任何确定性结论；不写悬浮层
            return "not_leader", BATTLE_DEFER_INFO
        team.update_overlay_team(status, info, members)
        return status, info

    def check_team_with_retry(self, win, tries=3, create_if_missing=False,
                              away_handling=True):
        """队伍检查带瞬态失败重试：截窗失败/面板打不开可能是瞬时问题，
        一次失败即转非队长保持模式会把队长永久挂起。未组队与明确非队长
        是确定性状态，不重试。

        已确认队长（team.known_leader() is True）时身份未决（菜单打不开/
        按钮未命中/截图失败）**不返回「非队长」**：返回 wait 交调用方按
        队长继续重试（用户 2026-11-14：只有明确证据——菜单无「队伍信息」
        （duiwuxinxi）或面板打开后无「解散队伍」（jiesanduiwu）——才判
        非队长；瞬态两三次失败不能把队长降级）。"""
        last = ("not_leader", "队伍检查未执行")
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            # 组号：画面在队员 Tab（pass 切回失败残留/用户切走）——先切回
            # 队长 Tab，切不回直接顺延（不重试 3 轮、不转「已确认队长」
            # 的 wait 结论，交调用方按瞬态失败在下一轮重查）
            return "not_leader", OFF_LEADER_DEFER_INFO
        for i in range(tries):
            if _in_battle(win):
                # 战斗中不判身份：不打开组队菜单、不消耗重试，直接交
                # 调用方按瞬态处理（战后再重查）
                return "not_leader", BATTLE_DEFER_INFO
            status, info = self.check_team_ready(
                win, create_if_missing=create_if_missing,
                away_handling=away_handling)
            last = (status, info)
            if info == BATTLE_DEFER_INFO:
                # 检查期间开打：结果已作废，战斗中菜单不可读，不再重试
                return "not_leader", BATTLE_DEFER_INFO
            if status != "not_leader":
                return status, info
            # 确定性非队长（未组队 / 面板打开且无解散按钮）：立即返回
            if team.is_definitive_not_leader(info):
                return status, info
            if i < tries - 1:
                log(f"{self.prefix} {info}，瞬态失败重试"
                    f"（{i + 1}/{tries - 1}）", "WARN")
                time.sleep(2.0)
        status, info = last
        if status == "not_leader" and team.known_leader() is True \
                and info != OFF_LEADER_DEFER_INFO:
            # 身份未决但已确认过队长：保持队长状态（wait），调用方继续
            # 重试/等待，不转保持模式；画面不在队长 Tab 不在此列（保持
            # not_leader 顺延，调用方按瞬态失败重查并重试切回）
            return "wait", f"{info}（已确认队长，保持队长状态重试）"
        return last

    def auto_create_team_once(self, win):
        """执行一次自动创建队伍（调用方已做开关门控）。"""
        try:
            ok, info = team.ensure_team_created(win, prefix=self.create_prefix)
        except Exception as e:
            ok, info = False, f"创建队伍异常: {e}"
        log(f"{self.create_prefix} {info}", "SYS" if ok else "WARN")

    def maybe_tab_bars_pass(self, win):
        """组号模式：点完任务追踪（寻路中）检查队员血蓝。"""
        try:
            if tab_group.active():
                tab_group.member_bars_pass(win)
        except Exception as e:
            log(f"{self.prefix} 组号队员血蓝 pass 异常: {e}", "WARN")

    def shout_recruit(self, win):
        """缺人自动喊话：输入内容 → Enter 发送到游戏当前默认频道。

        整段打字+回车持跨进程聊天输入互斥（主进程远程 /shout 可能与
        本喊话同时发生，不互斥会把两条文案拼成一条）；等锁超时放弃本
        轮、不记时间戳，下轮重试。静默模式走 WM_CHAR 逐字符注入，无需
        前台；投递失败同样不记时间戳。
        """
        text = self._shout_text()
        with app_utils.chat_input_lock() as locked:
            if not locked:
                log(f"{self.prefix} 喊话等待输入锁超时，下轮重试", "WARN")
                return
            if app_utils.silent_mode_on():
                from ..device import silent_click  # 延迟导入：避免模块级循环
                info = silent_click.send_silent_text(win, text, end_enter=True)
                if info is None:
                    log(f"{self.prefix} 静默喊话投递失败（窗口不存在）", "WARN")
                    return
                self._shout_last_at = time.time()
                log(f"{self.prefix} 已静默喊话: {text}", "SYS")
                return
            # 键盘事件只进前台窗口；喊话偶现静默丢失，先激活游戏窗口
            win.activate()
            time.sleep(0.5)
            # 游戏聊天输入常驻（无需 Enter 打开）：直接输入 + Enter 发送
            Keyboard.input(text)
            time.sleep(0.8)  # 等待剪贴板粘贴完成（中文走 Ctrl+V）
            Keyboard.key("enter")  # 发送
            time.sleep(0.5)
            self._shout_last_at = time.time()
            log(f"{self.prefix} 已自动喊话: {text}", "SYS")

    def keep_alive(self, win, info):
        """非队长：核心流程不执行，保持任务运行（战斗线程自动操作）。

        置位 battle.wuyi_fast_idle：队伍共享的巫医对话框由队长触发，
        本进程不设 wuyi_expected_at，空闲节奏提升到 2s。自动归队（条带
        识别）：按 REJOIN_POLL_INTERVAL 轮询非战斗画面条状区「归队」
        按钮模板，命中直接点击归队；REJOIN_RETRY_INTERVAL 放慢重试。
        """
        log(f"{self.prefix} {info}，跳过核心流程，仅保持战斗线程运行", "SYS")
        battle.wuyi_fast_idle = True
        auto_rejoin = self._auto_rejoin()
        log(f"{self.prefix} 自动归队: "
            f"{'开（条状区出现归队按钮自动点击归队）' if auto_rejoin else '关'}",
            "SYS")
        next_rejoin_at = 0.0
        while True:
            time.sleep(1)
            if tab_group.active() and not tab_group.pass_active \
                    and not tab_group.ensure_leader_tab(win):
                # 组号：画面因 pass 切回失败残留在队员 Tab——先切回队长
                # Tab（归队轮询读的是当前画面条状区，队员屏会读错账号）
                continue
            if not auto_rejoin or tab_group.pass_active:
                continue
            now = time.time()
            if now < next_rejoin_at:
                continue
            next_rejoin_at = now + team.REJOIN_POLL_INTERVAL
            # 战斗判定只在轮询到期时执行（is_in_battle 是截窗+模板匹配）
            if is_in_battle(win):
                continue
            try:
                handled, desc = team.maybe_rejoin(
                    win, prefix=self.rejoin_prefix)
                if handled:
                    log(f"{self.rejoin_prefix} {desc}",
                        "SYS" if desc.startswith("已归队") else "WARN")
                    next_rejoin_at = time.time() + team.REJOIN_RETRY_INTERVAL
            except Exception as e:
                log(f"{self.rejoin_prefix} 归队检查异常: {e}", "WARN")

    def wait_apply_pending(self, win, duration):
        """预检 wait 后的面板开合间隔等待（不打开面板），期间独立快查申请。

        每 APPLY_POLL_INTERVAL 秒截一帧查 zudui_item2 / 申请加入面板
        （命中即确定性有申请）：有申请立即返回 True，调用方直接进入监控
        处理申请（不必等满整段间隔）；等满无申请返回 False。战斗中不查
        （照常计时，与原 sleep 语义一致）。
        """
        deadline = time.time() + duration
        while True:
            now = time.time()
            if now >= deadline:
                return False
            if not battle.watch_in_battle():
                img = win.capture(force_activate=False)
                if img is not None and not is_in_battle_frame(img) \
                        and team.has_pending_apply(img):
                    return True
            time.sleep(min(APPLY_POLL_INTERVAL,
                           max(0.0, deadline - time.time())))

    def monitor_team_and_fill(self, win, create_if_missing=False,
                              wait_since=None):
        """队长缺人监控循环（领取前与被拒后共用）。

        检查队伍信息与检查申请分开（用户 2026-12-17）：
        - 申请检查：每 APPLY_POLL_INTERVAL 秒截一帧查 zudui_item2 /
          申请加入面板（单帧条带模板匹配，轻量）——命中即有申请，立即
          fill_team 补人（不等队伍信息检查的 10s 间隔）；战斗中跳过；
          补人成功后立即做一次队伍信息检查更新人数/缺口。补人失败按
          check_retry_interval 退避，避免快轮询紧循环重复开面板。
        - 队伍信息检查：按 check_retry_interval 查人数/身份；有申请时按
          缺口一次补满（缺 N 补 N）；缺人按间隔重查、人满返回；非队长
          转保持模式（不返回）。缺人且无申请人时按 shout_min_interval
          限频喊话招募。
        - 组队等待切换（2026-12-25，修罗/五倍注入）：本次连续缺人等待
          超过设定分钟数，或已过每日截止时刻 → 抛 TeamWaitGiveUp 放弃
          本次运行该任务（由任务主循环捕获正常返回）；战斗中顺延，不
          打断当前面板/补人动作。wait_since 为本次等待起点（预检缺人
          时由调用方传入走位前时刻；None 按进入监控起算）。
        """
        policy = self.wait_policy()
        if wait_since is None:
            wait_since = time.time()
        shortfall = None  # 最近一次人数检查的缺口；None=未知按 1 人保守补
        battle_wait_logged = False
        next_check_at = 0.0   # 下次队伍信息检查时间（首次立即检查）
        apply_retry_at = 0.0  # 补人失败后的退避截止（防紧循环重复开面板）
        while True:
            # 战斗中不查队伍、不补人（组队菜单/申请面板会干扰战斗且读数
            # 不可信）；战斗线程确认态是内存读，先短路免截帧；非战斗时
            # 本帧同时给申请人证据判定复用。只在进入等待时记一条，不刷屏，
            # 3s 轮询便于战斗结束立即恢复检查
            in_battle = battle.watch_in_battle()
            img = None
            if not in_battle:
                img = win.capture(force_activate=False)
                in_battle = img is not None and is_in_battle_frame(img)
            if in_battle:
                if not battle_wait_logged:
                    battle_wait_logged = True
                    log(f"{self.prefix} 战斗中，队伍检查/补人顺延到战斗结束后",
                        "INFO")
                time.sleep(self.recog_retry_interval)
                continue
            battle_wait_logged = False
            now = time.time()
            reason = wait_give_up_reason(policy, wait_since, now)
            if reason:
                raise TeamWaitGiveUp(reason)
            # 申请独立快查：zudui_item2 / 申请加入面板命中即有申请，
            # 立即打开申请面板允许加入（不等队伍信息检查的慢间隔）
            if img is not None and now >= apply_retry_at \
                    and team.has_pending_apply(img):
                ok_fill, fill_info = team.fill_team(
                    win, target=self._team_min(), max_allow=shortfall or 1)
                log(f"{self.prefix} 补人: {fill_info}",
                    "SYS" if ok_fill else "INFO")
                next_check_at = 0.0  # 补人后立即重查队伍（更新人数/缺口）
                if ok_fill:
                    continue
                # 补人失败（申请面板未开/识别失败等）：退避到下次队伍检查
                # 再试，避免快轮询紧循环重复开面板；本次仍立即做一次队伍
                # 检查（原行为：补人失败后继续查队伍状态）
                apply_retry_at = time.time() + self.check_retry_interval
            now = time.time()
            if now < next_check_at:
                # 未到队伍信息检查时间：短睡等下次申请快查（期间不打开
                # 任何面板，zudui_item2 命中随时可提前进入补人）
                time.sleep(min(APPLY_POLL_INTERVAL, next_check_at - now))
                continue
            status, info = self.check_team_with_retry(
                win, create_if_missing=create_if_missing)
            create_if_missing = False  # 自动创建只在首次检查内执行
            if status == "not_leader":
                if team.is_definitive_not_leader(info):
                    self.keep_alive(win, info)  # 无限循环，用户手动停止
                # 瞬态失败（遮挡/加载/按钮未命中等）：不退出监控，按间隔重查；
                # 战斗中/识别失败用快节奏，战后立即恢复检查
                interval = (self.recog_retry_interval
                            if "识别失败" in info or info == BATTLE_DEFER_INFO
                            else self.check_retry_interval)
                log(f"{self.prefix} {info}（瞬态失败，{interval}s 后重查）",
                    "WARN")
                next_check_at = time.time() + interval
                continue
            if status == "ready":
                return
            # 人数不足信息里解析缺口（识别失败/申请态无人数时保留旧值）
            m = re.search(r"队伍人数不足（(\d+)/(\d+)", info)
            if m:
                shortfall = max(0, int(m.group(2)) - int(m.group(1)))
            interval = (self.recog_retry_interval if "识别失败" in info
                        else self.check_retry_interval)
            # 缺人自动喊话（间隔限频；有申请人正在补时不喊话）
            if self._shout_text() and \
                    time.time() - self._shout_last_at >= self.shout_min_interval:
                try:
                    self.shout_recruit(win)
                except Exception as e:
                    log(f"{self.prefix} 喊话失败: {e}", "WARN")
            log(f"{self.prefix} {info}，暂无申请人可补，{interval}s 后重查",
                "WARN")
            # 不阻塞 sleep：期间继续按 APPLY_POLL_INTERVAL 快查申请
            next_check_at = time.time() + interval
