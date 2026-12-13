"""名望·沙海迷踪 / 净化水晶丛林入口与「开始」按钮检测。

小游戏闭环实现在 minigames/shahai.py；本模块只保留入口/armed 检测。
"""
import time

from ...core.app_utils import log, human_click
from ...device import map as game_map
from ...device.map import bgr_frame as _bgr_frame
from ...minigames import shahai as _shahai_minigame
from ...minigames.shahai import (SHAHAI_GAME_ARM_TIMEOUT,
                                 SHAHAI_GAME_CHECK_INTERVAL,
                                 _shahai_game_present)

# ---- 沙海迷踪（高级任务）执行入口 ----
# 入口对话选项「少侠准备好清理地图了吗？」→「我已经准备好了」（在
# DIALOG_OPTION_MAP 中）；点击选项后识别「开始」按钮并点击进入小游戏
# （用户 2026-11-10 入口流程；2026-11-11 补全小游戏闭环，见下方）。
SHAHAI_DIALOG_TEXT = "少侠准备好清理地图了吗？"
SHAHAI_START_ICON = "mingwang_chenjiuditu_kaishi.png"  # 「开始」按钮（用户素材 24.png，115x25）
SHAHAI_START_THRESHOLD = 0.8   # 开始按钮匹配阈值（静态 UI，实测待校准）
SHAHAI_ARM_TIMEOUT = 20.0      # 点击入口选项后检测「开始」按钮的时限（秒）
_shahai_armed_at = 0.0         # 入口选项点击时间；>0 且未超时=检测开启
_shahai_game_armed_at = 0.0    # 「开始」点击时间；>0 且未超时=小游戏弹窗检测开启
_shahai_game_last_check = 0.0  # 小游戏弹窗检测上次时间（armed 限频）

# ---- 沙海迷踪「记住混沌」小游戏（2026-11-11 用户完整流程 + 实测截图；
# 同日实机验证通过，两下间隔按用户修正为 0.2s）----
# 流程：点击「开始」进入 → 地图卷轴出现深黑色混沌墨团（记忆阶段，底部
# 提示「请记住混沌出现的位置，3秒后混沌将侵入地图之中」）→ 约 3 秒后墨团
# 淡出、底部提示切换为「点击令混沌显形，显形后再次点击将其净化！」→ 按
# 记录坐标逐个「点两下」（第一下显形，间隔 0.2s 第二下净化；中部横条
# 出现「此处混沌已消散！＝成功」/「此处并非混沌所在＝点错」）→ 不退出，
# 等待下一批墨团（顶部「第 N 次地图」递增）→ 循环。顶部「剩余 X 秒」为
# 每轮倒计时（OCR 超时保护），弹窗关闭或结算文字（通关/失败）即结束。
# 区域为用户标定 363,262-1031,630（窗口相对坐标）；2.png（有黑点，第 2 次
# 地图 剩余 8 秒）/3.png（无黑点，点击阶段）实测：黑点 RGB 最大通道 < 60
# （墨团 BGR≈(17,25,29)），窗口尺度面积约 130~330px；最大通道 <60 的固定
# 山体墨点在标定图最大仅 ~32px（缩放图尺度），叠加面积/形状与边缘余量
# 过滤即可排除（阈值放到 65 会出现山体误检）。
# 文本条带左缘取 400（task_tracker.PANEL_MAX_X）：避开任务追踪面板右缘
# x<400 的文字，防游戏世界/追踪文案误触发弹窗在场判定；弹窗文案实测
# x≥541（2.png/3.png 按区域缩放映射），400~1031 完整覆盖。
# 中文轮次（OCR 偶发把「第 2 次」读成「第二次」）

# ---- 净化水晶丛林（混沌）执行入口 ----
# 入口对话「糟糕，水晶丛林竟真被混沌缠上了，得赶快净化这些混沌！」
# →「马上净化水晶丛林上的混沌。」（在 DIALOG_OPTION_MAP 中）：点击选项
# 后识别「开始」按钮 mingwang_qingxishuijing_kaishi.png（用户 图4，
# 118×24）并点击，无需其它操作，等待进入战斗，战斗结束即任务完成
# （用户 2026-11-10 规则，同沙海迷踪模子）。模板与沙海「开始」按钮为
# 同款（互匹配 0.87~0.91），但 armed 窗口由各自入口对话触发、互斥。
QINGXI_DIALOG_TEXT = "糟糕，水晶丛林竟真被混沌缠上了，得赶快净化这些混沌！"
QINGXI_ARM_OPTION = "马上净化水晶丛林上的混沌。"
QINGXI_START_ICON = "mingwang_qingxishuijing_kaishi.png"
QINGXI_START_THRESHOLD = 0.8   # 开始按钮匹配阈值（静态 UI；非目标探针帧 ≤0.70）
QINGXI_ARM_TIMEOUT = 20.0      # 点击入口选项后检测「开始」按钮的时限（秒）
_qingxi_armed_at = 0.0         # 入口选项点击时间；>0 且未超时=检测开启


def _arm_shahai_start():
    """arm 沙海迷踪「开始」按钮检测窗口（入口选项点击成功后调用）。"""
    global _shahai_armed_at
    _shahai_armed_at = time.time()


def _click_armed_start(win, armed_at, icon, threshold, timeout, label):
    """armed 窗口内检测「开始」按钮，出现即点击（进入战斗）。

    共用实现（沙海迷踪 / 净化水晶丛林）：窗口超时自动关闭（战斗由
    follow_task 等待）；未 armed / 限频路径零成本。返回
    (是否已点击, 更新后的 armed 时间戳)。
    """
    if armed_at <= 0:
        return False, armed_at
    if time.time() - armed_at > timeout:
        log(f"[名望] {label}「开始」按钮检测窗口超时（未出现），"
            f"由任务追踪变化兜底", "WARN")
        return False, 0.0
    img = win.capture(force_activate=False)
    if img is None:
        return False, armed_at
    score, pt = game_map.best_match_np(_bgr_frame(img), icon)
    if score < threshold:
        return False, armed_at
    human_click(win, pt[0], pt[1])
    log(f"[名望] {label}：已点击「开始」@({pt[0]},{pt[1]})"
        f"（匹配 {score:.3f}），等待后续流程", "SYS")
    return True, 0.0


def _maybe_click_shahai_start(win):
    """armed 窗口内检测沙海迷踪「开始」按钮，出现即点击进入小游戏。

    用户 2026-11-10 规则：入口对话选「我已经准备好了」后识别
    mingwang_chenjiuditu_kaishi 并点击。点击成功后 arm 小游戏弹窗
    检测窗口（_maybe_play_shahai），由后续轮询阻塞执行「记住混沌」
    闭环直到弹窗关闭。窗口超时自动关闭。返回是否已点击。
    """
    global _shahai_armed_at, _shahai_game_armed_at, _shahai_game_last_check
    clicked, _shahai_armed_at = _click_armed_start(
        win, _shahai_armed_at, SHAHAI_START_ICON, SHAHAI_START_THRESHOLD,
        SHAHAI_ARM_TIMEOUT, "沙海迷踪")
    if clicked:
        _shahai_game_armed_at = time.time()
        _shahai_game_last_check = 0.0
    return clicked


# ---- 沙海迷踪小游戏：黑点检测 / 阶段识别 / 点击净化 ----














def play_shahai_miyong(win, first_img=None, prefix="名望"):
    """沙海迷踪闭环（实现在 minigames/shahai.py，任务侧保留薄包装）。"""
    return _shahai_minigame.play_shahai_miyong(
        win, first_img=first_img, prefix=prefix)


def _maybe_play_shahai(win):
    """armed 窗口内检测沙海迷踪小游戏弹窗并阻塞执行闭环，返回是否已处理。

    点击「开始」后 arm（_maybe_click_shahai_start）；检测限频
    SHAHAI_GAME_CHECK_INTERVAL，未 armed/限频未到/未命中零操作。
    命中后捕获的帧直接传给 play_shahai_miyong 复用（不重复截窗）。
    """
    global _shahai_game_armed_at, _shahai_game_last_check
    if _shahai_game_armed_at <= 0:
        return False
    if time.time() - _shahai_game_armed_at > SHAHAI_GAME_ARM_TIMEOUT:
        _shahai_game_armed_at = 0.0
        log("[名望] 沙海迷踪小游戏弹窗未出现，检测窗口超时", "WARN")
        return False
    now = time.time()
    if now - _shahai_game_last_check < SHAHAI_GAME_CHECK_INTERVAL:
        return False
    _shahai_game_last_check = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if not _shahai_game_present(img):
        return False
    _shahai_game_armed_at = 0.0
    ok, info = play_shahai_miyong(win, first_img=img)
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    return True


def _arm_qingxi_start():
    """arm 净化水晶丛林「开始」按钮检测窗口（入口选项点击成功后调用）。"""
    global _qingxi_armed_at
    _qingxi_armed_at = time.time()


def _maybe_click_qingxi_start(win):
    """armed 窗口内检测净化水晶丛林「开始」按钮，出现即点击（进入战斗）。

    用户 2026-11-10 规则：入口对话选「马上净化水晶丛林上的混沌。」后
    识别 mingwang_qingxishuijing_kaishi 并点击，无需其它操作，等待进入
    战斗，战斗结束即任务完成（同沙海迷踪）。窗口超时自动关闭。
    返回是否已点击。
    """
    global _qingxi_armed_at
    clicked, _qingxi_armed_at = _click_armed_start(
        win, _qingxi_armed_at, QINGXI_START_ICON, QINGXI_START_THRESHOLD,
        QINGXI_ARM_TIMEOUT, "净化水晶丛林")
    return clicked
