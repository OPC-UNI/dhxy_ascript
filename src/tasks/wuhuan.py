"""五环任务自动化。

流程：
0. 任务追踪中已有「五环[五环]」任务（续跑）→ 跳过准备与领取，直接跟踪
1. 准备（任务开始一次）：按还需完成的次数准备可交装备——水晶珠链 /
   夜魔斗篷 / 神行靴任意组合、可重复，件数 = 还需完成的五环次数（用户
   2026-12-02）。打开背包逐储物格统计已有件数，已达到需求则跳过购买；
   不足的差额确保在长安（不在则世界地图点击长安）
   → 坐标化寻路到布店门口（长安 130,128 附近）
   → 到达门口先确保降落（飞行中无法点击进店：开飞行驭器面板识别飞行
     状态、飞行中自动点降落，检查失败不阻断）→ 进入服装店 →
     点老板（牛记布店固定坐标 643,463）→ 对话框点「我想买点东西」
   → 轮询等待商店面板打开（水晶珠链图标出现）→ 匹配图标后鼠标移过去
     点击差额次数 → 点购买（差额件数 2 级装备；服装店可买到的即水晶珠链）
2. 任务循环（次数按通用设置-任务次数）：
   - 到云游大师：坐标化寻路到长安 95,175 附近
     → 点击领取任务按钮 → 对话框点绿色选项「我可以帮助这些人」→ 任务出现在追踪面板
   - 点击五环任务追踪绿字 → 战斗（战斗线程自动处理）或提交装备
     （对话点「刚好我这里有，送你啦」→ 给与面板按 300环同款链路
     ——逐储物格图标定位 + 悬停提示名复核——提交水晶珠链/夜魔斗篷/
     神行靴任意一件 → 点给与按钮完成；图标全部未命中判定缺装备并终止）
     → 继续点击绿字 → 任务从追踪消失即完成一次
3. 完成后回到云游大师领取下一次；达到次数上限、领取时出现活力值不足
   对话框（按五环设置分流：开关开启点「不差那点小钱，快给我任务吧。」
   花钱领取继续任务；关闭点「那可不行，我一会再来。」结束任务）或跟踪
   期间出现「恭喜你完成了今天五环任务」对话框（今日五环全部完成）即结束任务进程
4. 五环领取冷却（2026-11-23 用户需求）：昨天与今天领取存在时间间隔，
   领取链任意环节（点领取按钮后 / 点「我可以帮助这些人」后 / 点活力值
   继续选项后）都可能出现「你距离下次领取5环任务还差X分钟，等等再来吧！」
   提示对话框。识别后按提示时长 + 安全余量（60s）持久化冷却截止（按角色
   存 state.json，跨重启生效）、点屏关闭提示并结束本次领取；任务调度
   （main._run_selected_tasks）把五环排到队尾先执行其他任务，其他任务
   完成时若冷却已结束则优先回到五环；其余任务都做完仍未到点则在云游
   大师处等待到点再领取。剩余时长超过单次等待上限（2 小时）时本轮跳过，
   冷却记录保留（稍后重跑即可直接跳过）。
"""
import re
import time

import cv2
import numpy as np
from PIL import Image

from ..core.app_utils import log, human_click, precise_click, move_away, norm_text
from ..core import app_utils  # 高性能模式共享设施（固定位置缓存点击）
from ..core import user_data  # 领取冷却截止时间持久化（按角色 state.json）
from ..device import bag  # 背包操作（储物格切换搜索）
from ..device import battle  # 巫医医治对话框处理/预期窗口（战斗线程）
from ..device import items as item_catalog  # 物品目录（统一物品模板/名称/储物位置）
from ..device import map as game_map  # 地图操作（世界地图/小地图/位置识别）
from ..device import map_nav  # 坐标化寻路（2026-11-30 起为唯一寻路路径）
from ..device import task_tracker  # 任务追踪面板操作
from ..device.battle import is_in_battle, is_in_battle_frame  # 战斗状态判定（统一在 battle.py 中实现）
from ..core import debug_overlay  # 调试信息悬浮层（任务进度更新）
from ..core.settings import (load_task_counts,                # 任务次数上限（通用设置）
                             load_wuhuan_vitality_continue)   # 活力不足继续任务开关（五环设置）
from ..workflows.follow import (follow_task,
                               DEFAULT_DIALOG_OPTION_MAP as DIALOG_OPTION_MAP)  # 共享跟踪引擎/默认对话表
from ..workflows import give_flow  # 300环同款给与链路（图标定位+悬停读名）
from ..device.dialog_common import click_dialog_green_option as _click_dialog_green_option  # 选项缓存点击
from ..device import zuoqi  # 飞行驭器（进服装店前降落检查：飞行中无法点击进店）
from ..device.dialog_common import (_dialog_text_present,
                            _click_screen_center,
                            clear_blocking_dialog,  # 对话框遮挡领取按钮守卫
                            close_scene_panels,
                            dialog_frame_score,  # 对话框模板门（同帧复用）
                            green_option_center,
                            DIALOG_FRAME_THRESHOLD,
                            StoryDialogDismisser,
                            WalkGuard)  # 点屏前确认人物站定（CLAUDE.md 规则 13）

# 任务追踪面板中的任务标题
WUHUAN_TITLE = "五环"
# 五环子目标关键词：追踪链接行格式「去找{地图}(x, y){子目标}」（实测
# 「去找大唐境内(223, 21)武痴[1/5]」、「去找大唐边境(193, 144)惯骗[3/5]」），
# 链接行内容采集失败时按关键词兜底点击
WUHUAN_SUB_KEYWORDS = ["替身", "武痴", "惯骗","盗号贼", "食婴鬼"]
# 签名污染行判定（_wuhuan_text_key 用）：去标点后纯数字的行
# （计数碎片「1/51」→151、无标签倒计时「00:59:16」→005916）
_DIGITS_ONLY_RE = re.compile(r"^\d+$")
# 链接行标记：五环追踪链接行恒为「去找{地图}(x, y){子目标}」格式；
# 「去我」为「去找」的常见 OCR 误读
_LINK_MARK_RE = re.compile(r"去找|去我|前往")
# 链接行剥离项（签名归一用）：回合计数 [3/5]（碎片行拆分抖动，剥离后
# 签名稳定，真实计数变化由进度键/坐标变化检出）、坐标括号段（含右括号
# 丢失变体）、残留括号、括号丢失时的坐标数字（「1347情缘」，2026-10-31
# 实测区域 OCR 把 (13，47) 读成 1347 混入文案）
_LINK_STRIP_RE = re.compile(
    r"[\[［【]\s*\d+\s*/\s*\d+\s*[\]］】]?"
    r"|[\(（][^\)）]*[\)）]?"
    r"|[\(（\)）\[\]［］【】]"
    r"|\d{2,}")

# ---- 长安与服装店（用户实测坐标/模板） ----
# 世界地图标签统一由 map.WORLD_MAP_LABELS 维护，调用 open_mini_map_by_name
# 只传地图名（位置地名「长安」经 WORLD_MAP_NAME_ALIASES 归一到标签「长安城」）
CHANGAN_CITY = "长安"                              # 位置识别地名（模糊匹配）
CLOTH_SHOP_ENTER_POS = (750, 373)                  # 进入服装店的点击点
CLOTH_SHOP_TARGET_POS = (130, 128)                 # 布店门口地图坐标（长安 130,128）
YUNYOU_TARGET_POS = (88, 173)                      # 云游大师附近地图坐标（长安 95,175；
                                                   # 2026-11-21 用户按坐标化实测微调，
                                                   # 原 88,175）
MAP_POS_TOLERANCE = 5                              # 到达判定容差（坐标 OCR 噪声）
SHOP_OWNER_POS = (643, 463)                         # 牛记布店老板坐标（进店后点击开始对话）
FUZHUANGDIAN_XIANGLIAN_ICON = item_catalog.icon("xianglian")  # 服装店项链（21.png）
GOUMAI_ICON = "goumai.png"                          # 购买按钮（24.png）
BUY_DIALOG_OPTION = "我想买点东西"
CLAIM_DIALOG_TEXT = "在我初入江湖时，有幸得到前辈大侠相助"  # 领取对话框文案
CLAIM_DIALOG_OPTION = "我可以帮助这些人"            # 领取对话框绿色选项
VITALITY_DIALOG_TEXT = "您的活力值在领取本次五环任务后将不足1800"  # 活力值不足对话框文案
VITALITY_DIALOG_OPTION = "那可不行，我一会再来。"    # 活力值不足时点击的选项（开关关闭：点击后结束任务）
VITALITY_CONTINUE_OPTION = "不差那点小钱，快给我任务吧。"  # 开关开启时点击的选项（点击后领取成功继续任务）
VITALITY_LIMIT_INFO = "活力值不足（领取本次五环任务后将不足1800）"  # 结束状态描述
TASK_LINGQU_CHANGAN_ICON = "task_lingqu_changan.png"  # 长安云游大师的领取任务按钮（与洛阳城模板不同，实测 1.0）
# ---- 提交装备（给与）流程 ----
SUBMIT_DIALOG_TEXT = "我在这里练级，打了好久都打不过夜叉和猪怪。"  # 提交装备对话文案
SUBMIT_DIALOG_OPTION = "刚好我这里有，送你啦"              # 对话绿色选项
# 任务开场白对话（到达 NPC 自动弹出，无选项）：「李冰冰的替身…遇到了
# 麻烦，快去帮助他吧」——点屏幕中间推进（见 _handle_submit_dialog 开头）
INTRO_DIALOG_TEXT = "快去帮助他吧"
# 本轮跟踪是否出现过单次完成恭喜对话框「恭喜你完成了一次五环任务，
# 今日还能再完成一次…」——完成次数的计数信号（用户确认：完成提示以
# 对话框文案为准）。「任务从追踪中消失」只是面板现象，可能瞬时不可读
# 误判（实测 2026-10-13 08:46:36 面板空 2~3s 被误判完成计 1 次，
# 任务实际仍在）：消失当下不计数，回到领取点时复查仍无任务才补计
# （pending_gone，2026-12-09 用户规则：任务消失且回去领取时即可判定
# 一次完成；距首次消失已过 8s 补查窗口 + 轮次间隔，不会误计瞬时抖动）
_congrats_seen_this_follow = False
# ---- 无选项剧情对话点屏推进（2026-11-10 CPU 高峰实测） ----
# 五环途中的 NPC 剧情台词（如「我被人骗了…20万两银子…」）是标准对话框、
# 无绿字选项；wuhuan 的 follow 传 skip_texts={} 禁用了通用点屏推进（防
# 误触提交对话的绿字选项），此类对话无人处理 → 常驻屏幕，对话区模板门
# 每轮命中、每 0.5s 全量区域 OCR（一次 100-170ms，占任务线程 20-35%
# wall，与修罗 NPC 收尾对话 2026-11-09 同款）。兜底点屏幕中间推进/关闭
# （共享实现 dialog_common.StoryDialogDismisser）。follow 侧的通用兜底
# 传 story_dialog_dismiss=False 关闭、改用本实例：只有这里能挂「给与
# 面板预期窗口内不点」的任务专属抑制。
_give_expected_until = 0.0   # 给与面板预期截止（此窗口内不做剧情对话点屏，
                             # 防把手持给与流程的 NPC 对话误推进关闭）
_last_give_try = 0.0         # 提交装备上次尝试时间（瞬态失败限频，见
                             # GIVE_RETRY_INTERVAL）
_story_dismisser = StoryDialogDismisser(
    known_texts=DIALOG_OPTION_MAP,  # 已知选项对话：选项未渲染时只等待
    allow_dismiss=lambda: time.time() >= _give_expected_until)
GIVE_ICON = "give_title.png"          # 给与面板标志（横幅「给与」静态标题区，32x114）
GIVE_BTN_ICON = "give_btn.png"                      # 给与按钮（28.png，OCR 读作「给子」）
XIANGLIAN_ICON = item_catalog.icon("xianglian")       # 水晶珠链（服装店 2 级装备，提示名实机复核 2026-12-02；给与面板匹配 1.0）
MISSING_EQUIPMENT_INFO = "缺少五环装备"              # 终止原因描述
# ---- 五环可交装备（用户 2026-12-02）----
# 水晶珠链（服装店 2 级装备，悬停提示首行；「项链」只是它的通用别名，
# 背包目录名 2026-12-02 实机复核更正）/ 夜魔斗篷 / 神行靴，任意一件
# 可交、次数可重复（做两轮就交任意两件，两件水晶珠链也行）。需要准备
# 的件数 = 还需完成的五环次数；背包已有件数不足的差额去服装店购买
# 水晶珠链（服装店能识别并买到的装备即它）。
EQUIPMENT_NAMES = ("水晶珠链", "夜魔斗篷", "神行靴")
# 悬停提示名关键词：名称里可能被 OCR 读错的字不能进关键词（「夜魔斗篷」
# 实机提示框 OCR 会漏「篷」的竹字头读成「逢」，用稳定前缀「夜魔」；
# 水晶珠链用「水晶」）——关键词只负责定位名称行，完整名称由
# EQUIPMENT_ACCEPT_NAMES 复核。
EQUIPMENT_HOVER_KEYWORDS = {"水晶珠链": "水晶", "夜魔斗篷": "夜魔",
                            "神行靴": "神行"}
# 名称复核允许的 OCR 变体（图标命中后悬停读名，防给错；变体只放宽同形字）
EQUIPMENT_ACCEPT_NAMES = {
    "水晶珠链": ("水晶珠链",),
    "夜魔斗篷": ("夜魔斗篷", "夜魔斗逢", "夜魔斗蓬"),
    "神行靴": ("神行靴",),
}
# 背包统计阈值（与 bag-item-register 采集脚本「已登记图标跳过」同 0.9）：
# 宁可少算多买一件（项链可再买），也不把别的装备弱匹配算成已有导致
# 提交时缺装备。
EQUIP_COUNT_THRESHOLD = 0.9
# 每日五环上限（游戏提示「今天你已经完成过此任务两次」）：次数设置
# 为 0（不限）时，准备装备按每日上限算件数。
WUHUAN_DAILY_MAX = 2
# 提交装备瞬态失败的重试间隔（面板仍在：悬停未读到名称/给与按钮未
# 定位，不代表缺装备）；缺物判定（图标全未命中）不受限频，立即终止。
GIVE_RETRY_INTERVAL = 5.0
# ---- 完成标记 ----
COMPLETE_DIALOG_TEXT = "恭喜你完成了今天五环任务"    # 今日五环全部完成的对话框文案
COMPLETE_INFO = "今日五环任务已完成"                 # 结束状态描述
# 单次完成的恭喜对话框（完成一次五环后出现「恭喜你完成了一次五环
# 任务，今日还能再完成一次…」，无绿色选项、无需处理，任务追踪中没有
# 五环任务时直接领取下一次即可）：文案与每日完成对话框相近，OCR 个别
# 字误读时模糊匹配可能混淆（实测 0.87 过阈值），须以「还能再完成」
# 作为区分特征排除
CONGRATS_MARK_TEXT = "还能再完成"                    # 区分特征：出现即非每日完成
# 每日两次上限对话框（领取时出现「互助友爱，铭记在心即可，今天你已经
# 完成过此任务两次，请明天再来！」，今日两次五环均已完成的结束信号）
DAILY_LIMIT_TEXT = "互助友爱，铭记在心即可，今天你已经完成过此任务两次，请明天再来！"
DAILY_LIMIT_INFO = "今日两次五环均已完成（请明天再来）"   # 结束状态描述
# ---- 领取冷却（昨天与今天的领取时间间隔，2026-11-23 用户需求） ----
# 实测提示对话框「你距离下次领取5环任务还差5分钟，等等再来吧！」（截图
# 2026-11-23）。出现在领取链任意环节：点领取任务按钮后直接替换领取对话
# 框、点「我可以帮助这些人」后、点活力值「不差那点小钱…」后。识别后把
# 冷却截止时间持久化（跨重启），任务调度据此先执行其他任务、稍后返回。
COOLDOWN_DIALOG_TEXT = "下次领取5环任务还差"   # 主判定文案（模糊匹配，抗个别误读）
COOLDOWN_MARKERS = ("还差", "领取", "再来")     # 兜底组合标记（主判定漏配时）
COOLDOWN_TIME_RE = re.compile(r"还差(.{0,16})")  # 提示时长片段（还差5分钟…）
COOLDOWN_SAFETY_MARGIN = 60        # 比提示时间多等 60s（提示按分钟表述，宁晚勿早）
COOLDOWN_DEFAULT_SECONDS = 600     # 提示时间解析失败兜底（10 分钟后重试）
# 解析失败补救重读：提示数字是纯红字（实测 RGB 255,0,0），对话框淡入/
# 半透明帧里红色对比度不足，区域 OCR 会把数字整颗漏掉（2026-11-30
# 09:19 实测读出「还差分钟」→ 按 10 分钟兜底，实际提示 5 分钟）。失败
# 路径重截帧、把对话框区红色像素提亮为白再 2x OCR 重读（实测画面整体
# 变暗到 42% 仍能命中）；两次仍失败才用默认值兜底。
COOLDOWN_REPARSE_ATTEMPTS = 2
COOLDOWN_REPARSE_DELAY = 0.3       # 每次重读前的等待（让对话框淡入完成）
COOLDOWN_RED_MIN = 60              # 红字判定：红色通道下限（变暗帧仍高于背景）
COOLDOWN_RED_DIFF = 40             # 红字判定：R 比 G/B 高出的最小差值
# 单次最多在云游大师处等待时长：剩余更久（隔天早跑等场景）时本轮跳过，
# 冷却记录保留（稍后重跑直接跳过），避免整个任务进程空等数小时
COOLDOWN_MAX_WAIT = 2 * 3600
COOLDOWN_CHECK_INTERVAL = 60       # 等待期剩余时长刷新/日志节奏（秒）
COOLDOWN_INFO = "五环领取冷却中"     # 调度哨兵：main 据此把五环排到队尾
COOLDOWN_SKIP_INFO = "五环领取冷却剩余时间超过单次等待上限，本次跳过五环"
_WUHUAN_COOLDOWN_KEY = "wuhuan_cooldown"  # state.json 键：{"until": 时间戳, ...}
# 跟踪总超时（秒）：一轮五环含 5 个子目标与多场战斗，实测耗时约 9 分半，
# 默认 300s 会中途超时重启（日志出现「跟踪后任务信息无变化（超时）」）
WUHUAN_FOLLOW_TIMEOUT = 1800
# 签名变化判定相似阈值（follow_task 参数）：同图链接变化（「去找长安城东
# 李冰冰的替身」→「去找长安城东食婴鬼手下的手下」，地图同为长安城东）
# 归一签名相似度实测 0.846，默认 0.8 阈值将其过滤为 OCR 噪声而不点击、
# 任务卡住须人工点链接恢复（2026-11-01 两轮实测各卡 2.5/7.4 分钟）；
# 0.9 可检出（单字误读相似度 ≥0.923 仍被过滤，两字以上误读由确认轮询
# 收敛、误点击只是重复点同一链接无害）
WUHUAN_SIG_RATIO = 0.9

# ---- 时序参数（秒） ----
CLOTH_SHOP_ARRIVE_TIMEOUT = 90  # 寻路到布店门口的超时
# 进入服装店的超时（到达门口后）。每轮迭代含 点入口1s + 对话框选项最长4s
# + 商店面板最长 SHOP_OPEN_TIMEOUT，单次重试最坏约 11s——15s 只够一轮，
# 面板渲染慢未命中时来不及重试（2026-11-10 误判教训），放宽到 30s
SHOP_ENTER_TIMEOUT = 30
# 点「我想买点东西」后等待商店面板渲染打开的轮询超时：实测点击到面板
# 完整渲染有数百毫秒到数秒延迟，固定 0.3s sleep 后单次匹配会在面板渲染
# 前判定「未找到服装店项链」并使整个准备阶段失败（2026-11-10 实测：
# 失败后同一状态截图项链模板匹配 0.9999、购买按钮 1.0000，纯时序竞态）
SHOP_OPEN_TIMEOUT = 6.0
CLAIM_ARRIVE_TIMEOUT = 90       # 寻路到云游大师附近的超时
CLAIM_BUTTON_TIMEOUT = 20       # 到达后等待领取任务按钮出现的超时
CLAIM_DIALOG_TIMEOUT = 15       # 领取对话框处理超时
CLAIM_VERIFY_TIMEOUT = 25       # 领取后任务出现在追踪面板的校验超时（任务渲染较慢，实测 15s 压线）
GIVE_PANEL_TIMEOUT = 10         # 等待给与面板出现的超时


class MissingEquipment(Exception):
    """给与面板中未找到五环装备（切换全部储物格后）。"""


class DailyComplete(Exception):
    """检测到今日五环任务全部完成的恭喜对话框。"""


class SingleComplete(Exception):
    """检测到单次完成恭喜对话框：本轮完成，立即结束本轮跟踪。

    对话框即完成证据（用户确认：完成提示以对话框文案为准），
    无需等任务从追踪面板消失——实测任务消失延迟约 100 秒，
    期间 follow 空转且对话框关闭后补查落空漏计数（2026-11-03）。
    """


def _wait_template(win, icon, timeout, dismiss_dialog=None):
    """等待模板出现（战斗中跳过等待）；返回是否出现。

    单帧判定：战斗状态、模板匹配与对话框门共用一帧（原先每轮询截 2 次窗）。
    dismiss_dialog：目标模板被对话框遮挡时传入日志前缀启用守卫——同一帧
    命中标准对话框模板且人物已站定（WalkGuard，CLAUDE.md 规则 13：寻路中
    点屏幕中间会取消自动寻路）即点屏幕中间关闭并顺延等待窗口。2026-11-23
    五环实机：云游大师处对话框遮挡领取按钮，连续 3 轮干等 20s 超时（第 4
    轮弹窗自行消失才领到）。默认 None=旧行为（给与面板等待不能误关正在
    处理的提交对话框）。
    """
    deadline = time.time() + timeout
    walk = WalkGuard() if dismiss_dialog else None
    dismiss_budget = 2  # 关不掉的对话框不无限点屏/无限顺延，到预算后只等超时
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.5)
            continue
        if is_in_battle_frame(img):
            time.sleep(2.0)
            continue
        if game_map.find_template_in(img, icon) is not None:
            return True
        if walk is not None and dismiss_budget > 0 \
                and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD \
                and walk.walking(win, img) is not True:
            had, _clicked = clear_blocking_dialog(win, dismiss_dialog)
            if had:
                dismiss_budget -= 1
                log(f"[{dismiss_dialog}] 目标模板被对话框遮挡，"
                    f"已点屏幕中间关闭并继续等待", "WARN")
                deadline += 3.0  # 关闭对话/按钮重渲染：等待窗口顺延
                continue
        time.sleep(1.5)
    return False


def _near_pos(pos, target):
    """判断位置是否在目标地图坐标附近（地名精确匹配，容差抗 OCR 噪声）。

    精确匹配避免误判相邻地图（如「长安城东」不是「长安」）；
    复用 game_map.is_at_position（地名由正则提取不含空白，原 strip 无实际作用）。
    """
    return game_map.is_at_position(pos, CHANGAN_CITY,
                                   target[0], target[1], MAP_POS_TOLERANCE)


def _wait_near(win, target, timeout, desc, interval):
    """等待走到长安目标坐标附近（战斗中跳过）。返回 (是否到达, 描述)。

    interval 为轮询间隔（到达判定非防抖点，1~2s 由调用方按场景传入）。
    """
    deadline = time.time() + timeout
    polls = 0
    while time.time() < deadline:
        if is_in_battle(win):
            time.sleep(interval)
            continue
        pos = game_map.read_map_position(win)
        if _near_pos(pos, target):
            return True, pos
        polls += 1
        if polls % 5 == 0:
            log(f"[五环] 前往{desc}中... 当前位置: {pos or '识别失败'}", "INFO")
        time.sleep(interval)
    return False, f"寻路到{desc}超时（未到达长安 {target[0]},{target[1]} 附近）"


def _wait_shop_open(win, timeout=SHOP_OPEN_TIMEOUT):
    """轮询等待服装店商品面板出现（项链图标可见即视为已打开）。

    点「我想买点东西」到面板渲染完成有数百毫秒到数秒延迟，固定短
    sleep 后单次模板匹配会误判「未找到项链」（性能规则 7：固定 sleep
    等状态切换 → 改为轮询目标状态的直接信号）。timeout=0 时只查当前
    帧一次（复用已确认场景的快速断言）。返回 (是否打开, 项链坐标或 None)。
    """
    deadline = time.time() + timeout
    while True:
        pt = game_map.find_template(win, FUZHUANGDIAN_XIANGLIAN_ICON)
        if pt is not None:
            return True, pt
        if time.time() >= deadline:
            return False, None
        time.sleep(0.4)


def _enter_cloth_shop(win, tag="[五环]"):
    """走到布店门口并进入服装店、点老板打开商店对话框。

    与购买流程的进店段一致：坐标化寻路到布店位置 → 等待到达布店门口
    → 降落检查 → 点入口 → 点老板 → 对话框点「我想买点东西」→ 轮询
    确认商店面板打开（项链图标可见）才返回成功——选项点击成功不代表
    面板已渲染，未打开则继续重试进店（2026-11-10 时序竞态教训）。
    诊断页「测试进入布店」复用本链路（tag 加验证标记）。
    """
    # 坐标化寻路到布店门口（2026-11-21 起统一路径，2026-11-30 固化：
    # 原固定像素回滚分支已移除）。已在门口且站定（±MAP_POS_TOLERANCE，
    # 与 _wait_near 到达判据同容差）时跳过开图+标定点击（省 ~2s，且不在
    # 地图上重复点自己脚下重新寻路）。仍在走动不跳过——进店点击需要停稳。
    still, pos = game_map.near_and_still(
        win, CHANGAN_CITY, *CLOTH_SHOP_TARGET_POS, MAP_POS_TOLERANCE)
    if still:
        log(f"{tag} 已在布店门口附近"
            f"（{pos[0]}[{pos[1]},{pos[2]}]），跳过寻路", "SYS")
    else:
        ok, info, _pt = map_nav.start_navigation(
            win, CHANGAN_CITY, CLOTH_SHOP_TARGET_POS[0],
            CLOTH_SHOP_TARGET_POS[1],
            log_fn=lambda m: log(f"{tag}[坐标] {m}", "INFO"))
        if not ok:
            return False, info
        log(f"{tag} 已按坐标 {CLOTH_SHOP_TARGET_POS} 点击长安城地图点，"
            f"自动寻路中", "SYS")
    # 寻路期间不得再点击关闭小地图（2026-11-20 用户实机：点小地图寻路后
    # 关闭小地图的那一次点击会落到游戏世界、终止自动寻路）——到达站定后
    # 再清理场景面板，点击才安全。
    # 等待到达布店门口（长安 130,128 附近）后再进入，避免未到位就点击
    ok, info = _wait_near(win, CLOTH_SHOP_TARGET_POS, CLOTH_SHOP_ARRIVE_TIMEOUT,
                          "布店", 1.0)
    if not ok:
        return False, info
    log(f"{tag} 已到达布店门口", "SYS")
    close_scene_panels(win, "五环")
    # 飞行中无法点击进入服装店（空中进店点击无效，用户 2026-11-07 确认）：
    # 进店前先确保降落——开飞行驭器面板识别飞行状态（降落按钮在场=飞行中，
    # 点降落；未飞行空操作），再关面板防遮挡进店点击。仅在任务开始准备装备
    # 不足时购买（_buy_equipments 每任务至多一次），面板开合开销可接受。
    # 降落检查失败不阻断：真飞行中进店点击会失败、由 SHOP_ENTER_TIMEOUT
    # 兜底后整轮重试（下轮再查降落），瞬态检查失败不影响正常进店
    ok, info = zuoqi.ensure_landed(win)
    log(f"{tag}[飞行驭器] 降落检查: {info}", "INFO" if ok else "WARN")
    zuoqi.close_feixingyuqi_panel(win)
    # 进入服装店：点入口 → 点老板坐标开始对话 → 对话框点「我想买点东西」
    # → 轮询确认商店面板打开。面板已开（上次流程遗留/渲染慢于本检查）时
    # 直接成功返回——入口/老板坐标都落在商店面板内部，已开面板继续盲点
    # 会把点击打进面板商品格
    deadline = time.time() + SHOP_ENTER_TIMEOUT
    while time.time() < deadline:
        ok, _pt = _wait_shop_open(win, timeout=0.0)
        if ok:
            log(f"{tag} 商店面板已打开", "SYS")
            return True, "已进入服装店，商店对话框已打开"
        human_click(win, CLOTH_SHOP_ENTER_POS[0], CLOTH_SHOP_ENTER_POS[1])
        time.sleep(1.0)  # 等待进店
        human_click(win, SHOP_OWNER_POS[0], SHOP_OWNER_POS[1])
        log(f"{tag} 已点击服装店老板", "SYS")
        ok, info = _click_dialog_green_option(win, BUY_DIALOG_OPTION, timeout=4,
                                             prefix="五环")
        if not ok:
            continue
        # 选项点击成功 ≠ 面板已渲染：轮询等项链图标出现再判定进店成功
        ok, _pt = _wait_shop_open(win)
        if ok:
            return True, "已进入服装店，商店对话框已打开"
        log(f"{tag} 已点击「{BUY_DIALOG_OPTION}」但商店面板 {SHOP_OPEN_TIMEOUT:.0f}s 内未出现，重试进店", "WARN")
    return False, "进入服装店后未出现购买对话框"


def _buy_equipments(win, count):
    """进入服装店购买 count 件 2 级装备（水晶珠链）。返回 (是否成功, 描述)。

    count = 背包可交装备与还需完成次数的差额（用户 2026-12-02：做几次
    五环就备几件，不做固定 2 件）。
    """
    ok, info = _enter_cloth_shop(win)
    if not ok:
        return False, info
    # 进店成功时面板已确认打开（_enter_cloth_shop 内轮询确认）；此处再取
    # 一次水晶珠链位置直接用于点击（单帧快速断言，非单次判定的成败依据）
    ok, pt = _wait_shop_open(win, timeout=0.0)
    if not ok:
        return False, "商店中未找到服装店水晶珠链"
    precise_click(win, pt[0], pt[1], times=count, interval=0.4)  # 0.4s 间隔避免被识别为双击
    log(f"[五环] 已点击水晶珠链 {count} 次", "SYS")
    # 点购买完成
    pt = game_map.find_template(win, GOUMAI_ICON)
    if pt is None:
        return False, "未找到购买按钮"
    human_click(win, pt[0], pt[1])
    log("[五环] 已点击购买", "SYS")
    return True, f"已购买 {count} 件 2 级装备"


def verify_cloth_shop_flow(win):
    """诊断页-测试进入布店按钮：走真实进店链路，商店对话框打开即成功。

    与任务购买流程的进店段完全一致（走位 → 降落检查 → 点入口 →
    点老板 → 点「我想买点东西」），到商店对话框打开即停止——不购买
    任何装备。返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，无法测试进入布店（请先结束战斗）"
    ok, info = _enter_cloth_shop(win, tag="[五环][验证]")
    if not ok:
        return False, info
    # 商店对话框打开信号：项链图标在场（进店链路已轮询确认，此处取位置
    # 仅用于验证日志）
    ok, pt = _wait_shop_open(win, timeout=0.0)
    if not ok:
        return False, "商店对话框中未找到服装店项链（未真正进入商店）"
    log(f"[五环][验证] 商店对话框已打开，项链图标 ({pt[0]}, {pt[1]})（未购买）", "SYS")
    return True, f"已进入布店（商店对话框已打开，未购买；项链图标 ({pt[0]}, {pt[1]})）"


def _click_green_option_if(win, items, img_np, pred, needle=None):
    """点击满足谓词的对话框绿色选项（x≥PANEL_MAX_X）。

    限定对话框区域避免误点追踪面板的绿字链接；点击后移走鼠标
    （悬停变色会干扰后续绿字判定）。needle 为选项文案（规范化后）：
    行合并相邻文字时按比例取选项自身中心（防缓存毒化）。
    返回点击坐标 (cx, cy) 或 None。
    """
    for txt, rect, score in items:
        if score >= 0.55 and pred(txt) \
                and rect[0] >= task_tracker.PANEL_MAX_X \
                and task_tracker.is_green_text(img_np, rect):
            opt_len = len(needle) if needle else 0
            cx, cy = green_option_center(img_np, rect, opt_len, len(norm_text(txt)))
            human_click(win, cx, cy)
            log(f"[五环] 已点击绿色选项「{txt}」", "SYS")
            move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
            return cx, cy
    return None


def _click_green_option(win, items, img_np, text):
    """点击指定文案的绿色选项（忽略标点差异的子串匹配）。

    OCR 对中文标点误读常见（如「，」读成「；」），去标点后按子串匹配。
    识别点击成功即记录选项固定位置（高性能模式缓存用，位置漂移自愈）。
    返回点击坐标 (cx, cy) 或 None。
    """
    needle = norm_text(text)
    pos = _click_green_option_if(win, items, img_np,
                                 lambda t: needle in norm_text(t), needle=needle)
    if pos is not None:
        app_utils.fixed_pos_set(f"option_{text}", win, pos[0], pos[1])
    return pos


def _daily_complete_open(win):
    """每日完成对话框是否打开（「恭喜你完成了今天五环任务」）。

    完成对话框可能在 follow 收尾后弹出——任务消失返回后无人再查，
    流程会继续领取（实测 2026-10-13 对话框已开但流程仍在反复尝试
    领取，世界地图被对话框遮挡打不开）。须排除单次恭喜对话框
    （含「还能再完成」特征即非每日完成）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False
    items, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
    return (_dialog_text_present(items, COMPLETE_DIALOG_TEXT)
            and not _dialog_text_present(items, CONGRATS_MARK_TEXT))


def _wait_completion_dialog(win, timeout=8.0):
    """任务消失后补查完成对话框（任务消失与对话框渲染存在竞态）。

    实测 2026-10-22：任务先从追踪面板消失（follow 随即返回），恭喜
    对话框稍后才渲染——两轮完成均在对话框出现前结束检查导致漏计数。
    follow 返回后补查一段窗口期，命中即判定本轮完成。
    返回 "daily"（今日全部完成）/ "single"（单次完成）/ None（未见）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.5)
            continue
        if is_in_battle_frame(img):
            time.sleep(1.5)  # 战斗画面遮挡对话框：跳过本帧
            continue
        items, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if _dialog_text_present(items, COMPLETE_DIALOG_TEXT) \
                and not _dialog_text_present(items, CONGRATS_MARK_TEXT):
            return "daily"
        if _dialog_text_present(items, CONGRATS_MARK_TEXT):
            return "single"
        time.sleep(1.5)
    return None


# ---- 领取冷却（跨重启持久化 + 提示对话框识别/解析/关闭） ----

def _cooldown_role(win):
    """当前角色的数据目录名（与 task_progress 同一角色维度）。"""
    return user_data.role_id_from_char_key(app_utils.char_key(win))


def _cooldown_until(win):
    """持久化的冷却截止时间戳（无记录/坏值返回 0）。"""
    try:
        entry = user_data.get_state(_WUHUAN_COOLDOWN_KEY,
                                    _cooldown_role(win), None)
    except Exception:
        return 0.0
    if not isinstance(entry, dict):
        return 0.0
    try:
        return float(entry.get("until") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def cooldown_remaining(win):
    """距下次可领取五环任务的剩余秒数（0=可领取/无冷却记录）。

    跨重启持久（state.json，按角色）；任务调度（main）与领取流程共用。
    """
    return max(0.0, _cooldown_until(win) - time.time())


def format_duration(seconds):
    """时长的可读文案（日志/UI 用）：1小时5分 / 5分30秒 / 30秒。"""
    total = int(max(0.0, float(seconds)) + 0.5)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}小时{minutes}分"
    if minutes:
        return f"{minutes}分{secs}秒"
    return f"{secs}秒"


def _note_cooldown(win, seconds):
    """记录冷却截止（提示时长 + 安全余量），返回截止时间戳。

    同一段冷却被重复识别（遗留对话框/多次轮询）时取较早的截止时间
    ——提示文案是对话框渲染时刻的快照，越晚消费只会把截止时间推算
    得越迟，取较早值避免冷却被无谓拉长。
    """
    now = time.time()
    until = now + max(0, int(seconds)) + COOLDOWN_SAFETY_MARGIN
    existing = _cooldown_until(win)
    if existing > now:
        until = min(until, existing)
    try:
        user_data.set_state(_WUHUAN_COOLDOWN_KEY,
                            {"until": until,
                             "seconds": int(seconds),
                             "set_at": now},
                            _cooldown_role(win))
    except Exception as e:
        log(f"[五环] 领取冷却记录持久化失败: {e}", "WARN")
    return until


def _clear_cooldown(win):
    """领取成功后清除冷却记录（下一段间隔由游戏重新计时）。"""
    role = _cooldown_role(win)
    try:
        if user_data.get_state(_WUHUAN_COOLDOWN_KEY, role, None) is None:
            return

        def _drop(data):
            data.pop(_WUHUAN_COOLDOWN_KEY, None)
            return data

        user_data.update_state(_drop, role)
    except Exception:
        pass


def _cooldown_dialog_present(items):
    """冷却提示对话框是否在场（主判定模糊匹配 + 组合标记兜底）。"""
    if _dialog_text_present(items, COOLDOWN_DIALOG_TEXT):
        return True
    joined = norm_text("".join(t[0] for t in items))
    return all(m in joined for m in COOLDOWN_MARKERS)


def _parse_cooldown_seconds(items):
    """从冷却提示对话框 OCR 行解析剩余时长（秒）；无法解析返回 None。

    兼容「5分钟」「1小时20分钟」「30秒」与数字/单位间空格（norm_text
    去空格标点）；单位整体丢失时按分钟折算（最常见表述）。只看
    「还差」之后的片段（前面「领取5环任务」含数字，不能整句扫描）。
    """
    joined = norm_text("".join(t[0] for t in items))
    m = COOLDOWN_TIME_RE.search(joined)
    if not m:
        return None
    total = 0
    matched = False
    for num, unit in re.findall(r"(\d+)(小时|时|分钟|分|秒钟|秒)?", m.group(1)):
        matched = True
        n = int(num)
        if unit in ("小时", "时"):
            total += n * 3600
        elif unit in ("分钟", "分"):
            total += n * 60
        elif unit in ("秒钟", "秒"):
            total += n
        else:
            total += n * 60  # 单位丢失：按分钟
    return total if matched and total > 0 else None


def _reparse_cooldown_red(win):
    """解析失败补救：重截帧，红色数字提亮为白后 2x OCR 重读剩余时长。

    首轮 OCR 的帧可能是对话框淡入帧（红色数字低对比被整颗漏掉），
    重截一帧并把 DIALOG_REGION 内红色像素（R 显著高于 G/B）提亮为白
    ——整行其余文字不动，锚点与单位保留——再 2x 放大走快引擎识别
    （调用方 _parse_cooldown_seconds 解析）。两次重读仍失败返回 None，
    由调用方按默认值兜底。
    """
    if win is None:
        return None
    for _attempt in range(COOLDOWN_REPARSE_ATTEMPTS):
        time.sleep(COOLDOWN_REPARSE_DELAY)
        img = win.capture(force_activate=False)
        if img is None:
            continue
        l, t, r, b = task_tracker.DIALOG_REGION
        crop = np.asarray(img)[t:b, l:r].astype(np.int16)
        red = ((crop[:, :, 0] - np.maximum(crop[:, :, 1], crop[:, :, 2])
                > COOLDOWN_RED_DIFF) & (crop[:, :, 0] > COOLDOWN_RED_MIN))
        if not red.any():
            continue
        crop[red] = 255
        zoom = Image.fromarray(np.clip(crop, 0, 255).astype(np.uint8)).resize(
            ((r - l) * 2, (b - t) * 2), Image.LANCZOS)
        items, _ = game_map.ocr_zoom(zoom)
        seconds = _parse_cooldown_seconds(items)
        if seconds is not None:
            log(f"[五环] 冷却提示首帧漏读（红色数字低对比），"
                f"红色提亮重读命中 {format_duration(seconds)}", "INFO")
            return seconds
    return None


def _consume_cooldown_dialog(win, items, close=True):
    """识别冷却提示对话框：持久化截止时间并（默认）点屏关闭。

    返回剩余秒数（含安全余量前的提示值）或 None（对话框不在场）。
    首轮解析失败先走红色提亮重读补救；仍失败按 COOLDOWN_DEFAULT_SECONDS
    兜底并 WARN——宁可约 10 分钟后重试，也不在提示在场时反复戳领取选项。
    close=False 供诊断验证链路（不点任何位置，由用户手动关闭）。
    """
    if not _cooldown_dialog_present(items):
        return None
    seconds = _parse_cooldown_seconds(items)
    if seconds is None:
        seconds = _reparse_cooldown_red(win)
    if seconds is None:
        seconds = COOLDOWN_DEFAULT_SECONDS
        joined = norm_text("".join(t[0] for t in items))
        m = COOLDOWN_TIME_RE.search(joined)
        hint = (m.group(1) if m else joined)[-16:] or "(空)"
        log(f"[五环] 冷却提示时长解析失败（OCR 片段「{hint}」），"
            f"按 {format_duration(seconds)} 兜底", "WARN")
    until = _note_cooldown(win, seconds)
    log(f"[五环] 距下次领取五环任务还差 {format_duration(seconds)}"
        f"（冷却至 {time.strftime('%H:%M:%S', time.localtime(until))}，"
        f"含 {COOLDOWN_SAFETY_MARGIN}s 安全余量）", "SYS")
    if close:
        # 关闭提示对话框，防遮挡后续队列任务；中心点击对无选项对话框
        # 即推进/关闭（与完成恭喜对话框同款处理）
        _click_screen_center(win, times=1, prefix="五环")
    return seconds


def _wait_cooldown(win):
    """在云游大师处等待领取冷却结束。返回 (是否成功, 描述)。

    只在五环是当前最后一项任务时由 _claim_task(wait_cooldown=True) 调用
    ——其他任务优先由 main 调度执行，不做无效等待。等待期每
    COOLDOWN_CHECK_INTERVAL 秒刷新剩余时间并记一条日志（长等待时
    面板/日志仍能看出进度）。
    """
    debug_overlay.set_phase("等待五环冷却")
    next_log = 0.0
    try:
        while True:
            app_utils.raise_if_aborted()  # 顶号等会话中止：等待期间也及时退出
            remaining = cooldown_remaining(win)
            if remaining <= 0:
                log("[五环] 领取冷却已结束，开始领取", "SYS")
                return True, "五环领取冷却已结束"
            if time.time() >= next_log:
                log(f"[五环] 五环领取冷却中，距可领取还差 "
                    f"{format_duration(remaining)}，在云游大师处等待", "SYS")
                next_log = time.time() + COOLDOWN_CHECK_INTERVAL
            time.sleep(min(remaining, 10.0))
    finally:
        debug_overlay.set_phase("")


def _handle_claim_blockers(win, items, img_np, cooldown_handled=False):
    """领取对话链中的结束条件对话框：冷却提示/今日两次已满/活力值不足。

    活力值不足按五环设置分流：开关开启点「不差那点小钱，快给我
    任务吧。」花钱领取继续任务（选项点击即领取成功，任务进入追踪
    面板，由调用方轮询检出）；关闭则点「那可不行，我一会再来。」
    后结束任务。所有领取轮询路径（主循环/选项后窗口/兜底/校验）
    每轮询调用，避免高性能缓存直点后选项不可见时漏检。
    冷却提示：持久化截止时间、关闭提示并返回 COOLDOWN_INFO（调度层
    据此推迟五环；是否就地等待由 _claim_task 的 wait_cooldown 决定）。
    cooldown_handled：调用方已在本帧消费过冷却提示（入口防御），跳过。
    返回 (是否结束, 结束描述或 None, 是否已点继续选项)。
    """
    if not cooldown_handled and _consume_cooldown_dialog(win, items) is not None:
        return True, COOLDOWN_INFO, False
    if _dialog_text_present(items, DAILY_LIMIT_TEXT):
        log(f"[五环] 检测到「{DAILY_LIMIT_TEXT}」", "SYS")
        return True, DAILY_LIMIT_INFO, False
    if _dialog_text_present(items, VITALITY_DIALOG_TEXT):
        if load_wuhuan_vitality_continue():
            if _click_green_option(win, items, img_np, VITALITY_CONTINUE_OPTION):
                log("[五环] 活力值不足，已点击「不差那点小钱，快给我任务吧。」继续任务", "SYS")
                return False, None, True
            return False, None, False  # 选项未渲染/OCR 未读出，下次轮询重试
        if _click_green_option(win, items, img_np, VITALITY_DIALOG_OPTION):
            log("[五环] 活力值不足，已点击「那可不行，我一会再来。」", "SYS")
            return True, VITALITY_LIMIT_INFO, False
    return False, None, False


def _wait_tracked(win, timeout):
    """轮询等待任务出现在追踪面板；同时检测领取冷却提示对话框。

    入口防御点继续选项后确认领取成功用（遗留对话框场景，频率低）。
    返回 "tracked"（任务已出现）/ "cooldown"（出现冷却提示，已持久化
    截止时间并关闭对话框）/ None（超时）。单帧判定：每轮询只截一帧，
    面板标题条定位 + 内容区 OCR 与对话框区 OCR 复用同一帧。
    战斗中跳过（战斗画面遮挡面板）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_in_battle(win):
            time.sleep(2.0)
            continue
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        img_np = np.asarray(img)
        region = task_tracker.track_content_region(img_np)
        if region is not None:
            items, _ = game_map.ocr_region(img, region)
            if task_tracker.has_task_in(items, img_np, WUHUAN_TITLE):
                return "tracked"
        dialog_items, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if _consume_cooldown_dialog(win, dialog_items) is not None:
            return "cooldown"
        time.sleep(1.0)
    return None


def _walk_near_yunyou(win, tag="[五环]"):
    """走到云游大师附近并清理场景面板（不点领取按钮）。返回 (成功, 描述)。

    领取冷却等待前先走位：等待时间覆盖寻路耗时，到点即点领取按钮。
    """
    # 坐标化寻路（2026-11-21 起统一路径，2026-11-30 固化：原固定像素
    # 回滚分支已移除）。已在云游大师附近且站定（±MAP_POS_TOLERANCE，与
    # _wait_near 同容差）：跳过开图+标定点击（省 ~2s，且不在地图上重复
    # 点自己脚下重新寻路）。仍在走动不跳过——领取按钮点击需要停稳。
    still, pos = game_map.near_and_still(
        win, CHANGAN_CITY, *YUNYOU_TARGET_POS, MAP_POS_TOLERANCE)
    if still:
        log(f"{tag} 已在云游大师附近"
            f"（{pos[0]}[{pos[1]},{pos[2]}]），跳过寻路", "SYS")
    else:
        ok, info, _pt = map_nav.start_navigation(
            win, CHANGAN_CITY, YUNYOU_TARGET_POS[0], YUNYOU_TARGET_POS[1],
            log_fn=lambda m: log(f"{tag}[坐标] {m}", "INFO"))
        if not ok:
            return False, info
        log(f"{tag} 已按坐标 {YUNYOU_TARGET_POS} 点击长安城地图点，"
            f"自动寻路中", "SYS")
    # 寻路期间不得再点击关闭小地图（2026-11-20 用户实机：跨地图到长安后
    # 点小地图寻路，关闭小地图的那一次点击终止了自动寻路）——到达站定后
    # 再清理场景面板。
    # 等待到达云游大师附近（长安 95,175 附近）后再点击领取按钮，避免未到位就点击
    ok, info = _wait_near(win, YUNYOU_TARGET_POS, CLAIM_ARRIVE_TIMEOUT,
                          "云游大师", 2.0)
    if not ok:
        return False, info
    log(f"{tag} 已到达云游大师附近", "SYS")
    close_scene_panels(win, "五环")
    return True, "已到达云游大师附近"


def _click_yunyou_claim_btn(win, tag="[五环]"):
    """等待领取任务按钮出现并点击（打开领取对话框）。返回 (成功, 描述)。

    到达时可能有对话框遮挡领取按钮（NPC 欢迎语/残留弹窗）——等待期间
    由 _wait_template 的对话框守卫点屏关闭后继续等（与玄枢领取按钮的
    clear_blocking_dialog 守卫同款，2026-11-23 五环实机）。
    """
    # 按钮随站位渲染位置变化，必须识图定位，不缓存
    if not _wait_template(win, TASK_LINGQU_CHANGAN_ICON,
                          CLAIM_BUTTON_TIMEOUT, dismiss_dialog="五环"):
        return False, "到达后未出现领取任务按钮"
    pt = game_map.find_template(win, TASK_LINGQU_CHANGAN_ICON)
    if pt is None:
        return False, "领取任务按钮出现后又消失，未点击"
    human_click(win, pt[0], pt[1])
    log(f"{tag} 已点击领取任务", "SYS")
    return True, f"已点击领取任务按钮 ({pt[0]}, {pt[1]})"


def _walk_to_yunyou_claim_btn(win, tag="[五环]"):
    """走到云游大师并点击领取任务按钮（打开领取对话框）。

    先走位（_walk_near_yunyou）再点领取按钮（_click_yunyou_claim_btn），
    诊断页「测试领取五环」与正常领取共用。
    """
    ok, info = _walk_near_yunyou(win, tag)
    if not ok:
        return False, info
    return _click_yunyou_claim_btn(win, tag)


def _claim_task(win, wait_cooldown=False):
    """到云游大师领取五环任务。返回 (是否成功, 描述)。

    wait_cooldown=True：领取冷却未结束、且调度已确认五环是当前最后
    一项任务 → 先走到云游大师处等待到点（提示时长 + 安全余量）再点
    领取按钮。其他场景（还有别的任务）检测到冷却提示即返回
    COOLDOWN_INFO，由 main 调度推迟五环。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本轮领取"
    # 入口防御：上一轮遗留的限次/活力/冷却对话框未关闭时（如高性能直点
    # 后领取失败），会挡住后续小地图打开——先检测并处理（每轮一次
    # 对话框区域 OCR，约 100-170ms）
    img = win.capture(force_activate=False)
    if img is not None:
        items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        # 冷却提示：持久化截止时间并关闭对话框。非等待场景直接返回
        # COOLDOWN_INFO（调度先做其他任务）；等待场景继续走下方等待分支
        cooled = _consume_cooldown_dialog(win, items) is not None
        if cooled and not wait_cooldown:
            return False, COOLDOWN_INFO
        ended, info, continued = _handle_claim_blockers(
            win, items, img_np, cooldown_handled=cooled)
        if ended:
            return False, info
        if continued:
            # 已点「不差那点小钱…」：选项点击即领取成功，任务进入
            # 追踪面板（渲染较慢，实测 15s 压线）。轮询确认后直接
            # 返回，不再走寻路重领——任务已在追踪时重领会误触
            # NPC 其它对话。该选项后也可能弹冷却提示（用户 2026-11-23），
            # _wait_tracked 同步检测并持久化
            outcome = _wait_tracked(win, CLAIM_VERIFY_TIMEOUT)
            if outcome == "tracked":
                _clear_cooldown(win)
                return True, "活力值不足已点继续领取，五环任务已领取"
            if outcome == "cooldown":
                return False, COOLDOWN_INFO
    # 领取冷却等待（调度仅在五环为最后一项任务时以 wait_cooldown 调用）：
    # 先走到云游大师，原地等到点再点领取按钮，不空转重试
    remaining_before_wait = cooldown_remaining(win)
    if wait_cooldown and remaining_before_wait > 0:
        log(f"[五环] 距下次可领取还差 "
            f"{format_duration(remaining_before_wait)}，前往云游大师处等待", "SYS")
        ok, info = _walk_near_yunyou(win)
        if not ok:
            return False, info
        ok, info = _wait_cooldown(win)
        if not ok:
            return False, info
    # 走位到云游大师并点击领取任务按钮（打开领取对话框）
    ok, info = _walk_to_yunyou_claim_btn(win)
    if not ok:
        return False, info
    # 高性能：领取选项坐标已缓存 → 固定等待渲染后直点（免首轮 OCR）；
    # 生效与否由下方任务出现轮询判定并兜底。点前先查冷却提示：提示
    # 对话框可能直接替代领取对话框（无绿色选项），缓存坐标点下去会把
    # 提示关掉、丢失剩余时间
    if app_utils.high_perf_on():
        pos = app_utils.fixed_pos_get(f"option_{CLAIM_DIALOG_OPTION}", win)
        if pos is not None:
            time.sleep(app_utils.HIGH_PERF_DIALOG_WAIT)
            img = win.capture(force_activate=False)
            if img is not None:
                items, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
                if _consume_cooldown_dialog(win, items) is not None:
                    return False, COOLDOWN_INFO
            human_click(win, pos[0], pos[1])
            log(f"[五环][高性能] 已按缓存坐标点击「{CLAIM_DIALOG_OPTION}」 ({pos[0]}, {pos[1]})", "SYS")
    # 对话框：活力值不足按设置分流（点继续/点结束，见 _handle_claim_blockers）；
    # 正常则点击「我可以帮助这些人」完成领取。
    # 每轮询截一帧 + 面板差分门 + 对话框区域 OCR（任务出现与对话框
    # 判定同帧复用；面板门复用静态结论，任务进追踪必开）
    deadline = time.time() + CLAIM_DIALOG_TIMEOUT
    claimed = False
    track_gate = task_tracker.TrackGate(min_interval=0.0)  # 面板差分门（四段循环共用；
        # 领取校验短窗口关键检测，不限频——同修罗 _claim_task（2026-10-28）
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.2)
            continue
        track_items = track_gate.ocr(img)
        dialog_items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        track_gate.paste_track(img, img_np)
        items = sorted(track_items + dialog_items, key=lambda x: x[1][1])
        if task_tracker.has_task_in(items, img_np, WUHUAN_TITLE):
            claimed = True
            break
        ended, info, _continued = _handle_claim_blockers(win, items, img_np)
        if ended:
            return False, info
        if _click_green_option(win, items, img_np, CLAIM_DIALOG_OPTION):
            claimed = True
            # 活力值不足/今日两次已满提示在点击领取选项之后出现：重新截帧并轮询几秒。
            # 任务出现在追踪面板 = 领取成功，限次/活力对话框不会再出现 → 提前退出
            # （否则成功路径白白等满 4s 窗口，日志实测 ~5s 空档）
            vdeadline = time.time() + 4
            while time.time() < vdeadline:
                img = win.capture(force_activate=False)
                if img is None:
                    time.sleep(0.5)
                    continue
                track_items = track_gate.ocr(img)
                dialog_items, img_np = game_map.ocr_region(
                    img, task_tracker.DIALOG_REGION)
                track_gate.paste_track(img, img_np)
                items = sorted(track_items + dialog_items, key=lambda x: x[1][1])
                if task_tracker.has_task_in(items, img_np, WUHUAN_TITLE):
                    break
                ended, info, _continued = _handle_claim_blockers(win, items, img_np)
                if ended:
                    return False, info
                time.sleep(0.8)
            break
        time.sleep(0.5)
    if not claimed:
        # 兜底：OCR 噪声导致指定文案未匹配时，点含「五环/帮助」的绿色选项
        deadline = time.time() + CLAIM_DIALOG_TIMEOUT
        while time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.5)
                continue
            track_items = track_gate.ocr(img)
            dialog_items, img_np = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            track_gate.paste_track(img, img_np)
            items = sorted(track_items + dialog_items, key=lambda x: x[1][1])
            if task_tracker.has_task_in(items, img_np, WUHUAN_TITLE):
                claimed = True
                break
            ended, info, _continued = _handle_claim_blockers(win, items, img_np)
            if ended:
                return False, info
            _click_green_option_if(win, items, img_np,
                                   lambda t: "五环" in t or "帮助" in t)
            time.sleep(0.5)
    if not claimed:
        return False, "领取对话框处理失败"
    # 校验任务出现在追踪面板；期间检测今日两次已满对话框
    # （点击领取选项后 NPC 回复「互助友爱…请明天再来」时任务不会出现）。
    # 任务渲染较慢，实测 15s 压线（日志 19:09），放宽到 25s
    deadline = time.time() + CLAIM_VERIFY_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        track_items = track_gate.ocr(img)
        dialog_items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        track_gate.paste_track(img, img_np)
        items = sorted(track_items + dialog_items, key=lambda x: x[1][1])
        if task_tracker.has_task_in(items, img_np, WUHUAN_TITLE):
            break
        ended, info, _continued = _handle_claim_blockers(win, items, img_np)
        if ended:
            return False, info
        time.sleep(1.0)
    if not task_tracker.has_task(win, WUHUAN_TITLE):
        return False, "已点击领取选项，但任务追踪中未检测到任务"
    _clear_cooldown(win)  # 领取成功：旧冷却记录作废（下一段间隔重新计时）
    return True, "五环任务已领取"


def verify_claim_flow(win):
    """诊断页-测试领取五环按钮：走到云游大师点领取任务按钮，对话面板
    出现即成功——不点任何选项、不真正领取。

    与领取流程一致到点击领取任务按钮为止；领取对话框/活力值不足/
    今日两次已满/领取冷却提示任一对话框出现均为面板出现证据。对话框
    停留不关闭（点屏幕中间是否会关领取对话框未实测，任何关闭尝试都
    可能误触绿色选项完成领取），由用户手动关闭。返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，无法测试领取（请先结束战斗）"
    if task_tracker.has_task(win, WUHUAN_TITLE):
        return False, "任务追踪中已有五环任务，无法测试领取（请先完成当前任务）"
    ok, info = _walk_to_yunyou_claim_btn(win, tag="[五环][验证]")
    if not ok:
        return False, info
    # 轮询对话面板出现：任一领取链对话框均为面板出现证据（每轮询
    # 截一帧 + 对话框区域 OCR，复用领取超时参数）
    deadline = time.time() + CLAIM_DIALOG_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        items, _img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        # 冷却提示：命中也记录截止时间（诊断观察到的冷却对后续任务运行
        # 有效）；不点屏关闭（诊断链路不改动界面状态）
        cooled = _consume_cooldown_dialog(win, items, close=False)
        if cooled is not None:
            log(f"[五环][验证] 出现领取冷却提示（距下次领取约 "
                f"{format_duration(cooled)}）", "SYS")
            return True, (f"出现领取冷却提示（距下次领取约 "
                          f"{format_duration(cooled)}，未领取，请手动关闭对话框）")
        if _dialog_text_present(items, CLAIM_DIALOG_TEXT):
            log("[五环][验证] 领取对话框已出现（未领取）", "SYS")
            return True, "领取对话框已出现（未领取，请手动关闭对话框）"
        if _dialog_text_present(items, VITALITY_DIALOG_TEXT):
            log("[五环][验证] 出现活力值不足对话框", "SYS")
            return True, "出现活力值不足对话框（未领取，请手动关闭对话框）"
        if _dialog_text_present(items, DAILY_LIMIT_TEXT):
            log("[五环][验证] 出现今日两次已满对话框", "SYS")
            return True, "出现今日两次已满对话框（未领取，请手动关闭对话框）"
        time.sleep(0.5)
    return False, "点击领取任务按钮后未出现对话面板"


def _equipment_entries():
    """可交五环装备的物品目录条目（水晶珠链/夜魔斗篷/神行靴，用户 2026-12-02）。"""
    entries = []
    for name in EQUIPMENT_NAMES:
        hits = item_catalog.find_all_by_name(name)
        if not hits:
            log(f"[五环] 物品目录未登记「{name}」，本次不使用该装备", "WARN")
            continue
        entries.append(hits[0])
    return entries


def _equip_name_accepted(entry, name):
    """悬停提示名是否确实是该装备（允许已实机确认的同形字 OCR 变体）。"""
    if not name:
        return False
    allowed = EQUIPMENT_ACCEPT_NAMES.get(entry.name, (entry.name,))
    return any(a in name for a in allowed)


def _count_equipments(win, entries):
    """背包普通储物格里可交装备的件数（逐储物格高置信图标命中）。

    返回 {名称: 件数}；背包打不开/物品目录为空返回 None（调用方按需求
    全量购买兜底）。阈值 0.9 与采集脚本「已登记图标跳过」一致：宁可
    少算多买一件，不把别的装备弱匹配算成已有导致提交缺口。同一储物格
    内被多个模板命中同一格只计一件；逐格切换统计，普通储物格与给与
    面板同列（任务储物格不可交，不统计）。
    """
    if not entries:
        return {}
    if not bag.is_bag_open(win):
        ok, info = bag.open_bag(win)
        if not ok:
            log(f"[五环] 打开背包统计装备失败: {info}", "WARN")
            return None
    anchor = bag.find_bag_box(win)
    region = None
    if anchor is not None:
        bx, by = anchor
        region = (max(0, bx + bag.BAG_GRID_DX[0] - 34),
                  max(0, by + bag.BAG_GRID_DY[0] - 34),
                  bx + bag.BAG_GRID_DX[-1] + 34,
                  by + bag.BAG_GRID_DY[-1] + 34)
    base = bag.find_box_one_close(win)
    if base is None:
        slots = [None]
        log("[五环] 未找到储物格切换按钮，只统计当前储物格", "WARN")
    else:
        slots = bag.storage_slot_offsets(win, base)
    counts = {e.name: 0 for e in entries}
    for i, off in enumerate(slots):
        if off is not None:
            if not bag.is_slot_panel_open(win):
                log(f"[五环] 背包面板不在前台，停止装备统计"
                    f"（已统计 {i} 个储物格）", "WARN")
                break
            human_click(win, base.x, base.y + off)
            time.sleep(0.1)  # 等待储物格切换
        img = win.capture(force_activate=False)
        if img is None:
            continue
        bgr = game_map.bgr_frame(img)
        slot_pts = []
        for ent in entries:
            for _score, x, y in game_map.match_frame_all(
                    bgr, ent.icon, threshold=EQUIP_COUNT_THRESHOLD,
                    region=region):
                # 同一格多模板命中只计一件（本格内去重；不同储物格同
                # 坐标是不同物品，必须分别计）
                if any(abs(x - px) <= 12 and abs(y - py) <= 12
                       for px, py in slot_pts):
                    continue
                slot_pts.append((x, y))
                counts[ent.name] += 1
    return counts


def _prepare(win, need):
    """任务开始前准备：按还需完成的五环次数准备可交装备。

    need：还需完成的次数（= 需要的可交装备件数）。背包已有件数达到
    需求则跳过购买；不足的差额到服装店购买水晶珠链（服装店可识别并
    买到的 2 级装备即它）。返回 (是否成功, 描述)。
    """
    if need <= 0:
        return True, "无需准备装备"
    entries = _equipment_entries()
    counts = _count_equipments(win, entries)
    ok2, info2 = bag.close_bag(win)
    if not ok2:
        log(f"[五环] {info2}", "WARN")
    if counts is None:
        log(f"[五环] 无法统计背包装备，按需求购买 {need} 件", "WARN")
        return _buy_equipments(win, need)
    have = sum(counts.values())
    detail = "、".join(f"{n}×{c}" for n, c in counts.items())
    if have >= need:
        log(f"[五环] 背包可交装备 {have} 件 ≥ 需要 {need} 件"
            f"（{detail}），跳过购买", "SYS")
        return True, f"背包已有 {have} 件可交装备，跳过购买"
    short = need - have
    log(f"[五环] 背包可交装备 {have} 件 < 需要 {need} 件（{detail}），"
        f"还需购买 {short} 件水晶珠链", "SYS")
    return _buy_equipments(win, short)


def _dismiss_story_dialog(win, items, img_np):
    """无绿字选项的剧情对话点屏推进（守卫见 StoryDialogDismisser）。

    本实例额外带「给与面板预期窗口内不点」抑制（allow_dismiss），
    见 _give_expected_until。返回是否已点击。
    """
    return _story_dismisser.try_dismiss(win, items, img_np, prefix="五环")


def _handle_submit_dialog(win, items, img_np):
    """处理五环提交装备流程（follow_task 的附加对话处理回调）。

    完成标记优先：对话「恭喜你完成了今天五环任务」出现 → 抛 DailyComplete
    结束任务循环（今日五环全部完成）。
    阶段一：对话「我在这里练级…」出现 → 点绿色选项「刚好我这里有，送你啦」；
    阶段二：给与面板打开 → 按 300环同款链路（逐储物格图标定位 + 悬停
    提示名复核）提交水晶珠链/夜魔斗篷/神行靴任意一件（用户 2026-12-02）。
    给与面板打开时优先走阶段二（跨轮询续接）；
    三类装备图标全部未命中（判缺物）→ 抛 MissingEquipment 终止任务；
    瞬态失败（提示名未读到/给与按钮未定位）保留面板下轮重试。
    兜底：无绿字选项的标准对话框（NPC 剧情台词）点屏幕中间推进/关闭
    （见 _dismiss_story_dialog）——不处理会常驻屏幕持续触发对话区 OCR。
    返回是否已处理。
    """
    # 完成标记优先：每日五环全部完成出现恭喜对话框 → 抛异常结束任务循环。
    # 「恭喜你完成了一次五环任务（今日还能再完成一次）」是单次完成的
    # 恭喜对话框，与每日完成文案相近，OCR 误读时模糊匹配会混淆，
    # 含「还能再完成」特征即非每日完成，不得结束任务。
    # 单次对话框先判（特征词直接命中即可计数，不依赖与每日文案的
    # 模糊匹配——2026-10-22 实测两轮完成因该匹配未命中漏计数）
    if _dialog_text_present(items, CONGRATS_MARK_TEXT):
        # 单次完成恭喜对话框：本轮真实完成的计数信号——置位标记并抛
        # SingleComplete 立即结束本轮 follow（对话框即完成证据，无需等
        # 任务从追踪面板消失；run_loop 捕获后直接计入——2026-11-03 实测
        # 任务消失延迟约 100 秒，期间 follow 空转且对话框关闭后补查漏计数）
        global _congrats_seen_this_follow
        if not _congrats_seen_this_follow:
            _congrats_seen_this_follow = True
            log("[五环] 检测到单次完成恭喜对话框，本轮完成", "SYS")
        raise SingleComplete()
    if _dialog_text_present(items, COMPLETE_DIALOG_TEXT):
        log(f"[五环] 检测到「{COMPLETE_DIALOG_TEXT}」，今日五环任务已完成", "SYS")
        raise DailyComplete()
    # 任务开场白对话（到达 NPC 自动弹出，无选项）：点屏幕中间推进一次
    # （多页对话由下一轮询自愈）。必须先于跟踪绿字处理——开场白与追踪
    # 面板变化常同窗口期出现，不处理会对着打开中的对话框点任务绿字
    # （实测 2026-10-13：点击「去找长安」绿字时开场白对话正打开）
    if _dialog_text_present(items, INTRO_DIALOG_TEXT):
        _click_screen_center(win, times=1, prefix="五环")
        return True
    # 阶段二优先：给与面板已打开（对话已处理过），继续完成给与
    if game_map.find_template(win, GIVE_ICON) is not None:
        return _do_give(win)
    # 阶段一：对话出现 → 点绿色选项
    if _dialog_text_present(items, SUBMIT_DIALOG_TEXT):
        if not _click_green_option(win, items, img_np, SUBMIT_DIALOG_OPTION):
            return False  # 绿色选项尚未渲染，下次轮询再试
        log("[五环] 检测到提交装备对话，已点击「刚好我这里有，送你啦」", "SYS")
        global _give_expected_until
        _give_expected_until = time.time() + GIVE_PANEL_TIMEOUT + 5
        # 等待给与面板出现
        if not _wait_template(win, GIVE_ICON, GIVE_PANEL_TIMEOUT):
            log("[五环] 给与面板未出现", "WARN")
            return True
        return _do_give(win)
    # 兜底：无绿字选项的剧情对话（NPC 台词）→ 点屏幕中间推进/关闭。
    # 不处理会常驻屏幕，对话区模板门每轮命中、每 0.5s 全量 OCR
    return _dismiss_story_dialog(win, items, img_np)


def _do_give(win):
    """给与面板已打开：提交任意一件可交装备（300环同款链路）。

    give_flow.pick_and_give_any_of：逐储物格**一帧同时匹配**水晶珠链/
    夜魔斗篷/神行靴三种图标 → 命中格按候选顺序悬停读名复核 → 第一个
    通过的选中并点给与（用户 2026-12-02：三种都可以提交，不要求特定
    装备）。每格只扫一次，缺的候选不会各自空扫全部储物格。全部候选
    图标一个都没命中（判缺物）才抛 MissingEquipment 终止任务；瞬态
    失败（提示名未读到/给与按钮未定位）保留面板，按 GIVE_RETRY_INTERVAL
    节流后下一轮重试，不能当缺装备处理。
    """
    global _give_expected_until, _last_give_try
    now = time.time()
    if now - _last_give_try < GIVE_RETRY_INTERVAL:
        return True  # 瞬态失败限频：面板仍在，稍后重试
    _last_give_try = now
    entries = _equipment_entries()
    candidates = [
        (ent.icon, EQUIPMENT_HOVER_KEYWORDS.get(ent.name, ent.name),
         lambda n, e=ent: _equip_name_accepted(e, n))
        for ent in entries
    ]
    status, info = give_flow.pick_and_give_any_of(
        win, candidates, prefix="五环")
    if status == "given":
        _give_expected_until = 0.0  # 给与完成：剧情对话点屏推进恢复正常
        _last_give_try = 0.0
        log(f"[五环] 提交装备：{info}", "SYS")
        return True
    if status == "absent":
        raise MissingEquipment(
            "给与面板未找到可交装备（水晶珠链/夜魔斗篷/神行靴，已切换全部储物格）")
    log(f"[五环] 提交装备瞬态失败：{info}，保留面板下一轮重试", "WARN")
    return True  # 面板仍在，下次轮询从阶段二继续


# 任务块 2x 放大重识别缓存（同一帧的签名/进度键/点击回调共用一次 OCR，
# 按帧对象身份缓存——follow 每轮询新建帧数组，不会复用旧结论）
_zoom_cache_ref = None
_zoom_cache_items = []
_zoom_cache_log_at = 0.0


def _wuhuan_zoom_items(img_np):
    """任务块 2x 放大重识别（面板 OCR 漏检兜底），返回全帧坐标 items。

    2026-12-10 实机：领取后人物站在长安水边树影前，追踪面板半透明、
    链接行压在明亮纹理上，区域快引擎只读出尾部碎片「7,160)李冰」、
    子目标行整行丢失——文本签名/进度键恒空，follow 不点链接，领取后
    空等 45~160s（两个账号当天均复现）。任务块 2x 放大 + ocr_zoom
    同帧读全（实现与实测见 task_tracker.ocr_task_block_zoom）。
    同一帧缓存结果：签名与进度键同轮询调用只付一次 OCR（~0.17s）。
    不可用/异常返回 []（调用方按原语义退化为「内容不可读」）。
    """
    global _zoom_cache_ref, _zoom_cache_items, _zoom_cache_log_at
    if img_np is None:
        return []
    if img_np is _zoom_cache_ref:
        return _zoom_cache_items
    try:
        _zoom_cache_items = task_tracker.ocr_task_block_zoom_cached(img_np)
    except Exception as e:
        log(f"[五环] 任务块放大重识别异常: {e}", "WARN")
        _zoom_cache_items = []
    _zoom_cache_ref = img_np
    if _zoom_cache_items and time.time() - _zoom_cache_log_at >= 10.0:
        _zoom_cache_log_at = time.time()
        log("[五环] 追踪面板 OCR 漏检，任务块 2x 重识别恢复读取"
            f"（{len(_zoom_cache_items)} 行）", "INFO")
    return _zoom_cache_items


def _wuhuan_progress_key(items, img_np):
    """五环进度键：追踪面板中亮绿子目标关键词集合（去重、行序无关）。

    子目标推进时链接行文案变化（如「…武痴」→「…盗号贼」），新链接行
    亮绿、旧行变暗；只统计亮绿关键词行：暗绿条目（同一视觉行被 OCR
    拆出的重复行框、已完成子目标的残留行）不进键——日志 19:09:30-48
    键在「替身+」↔「替身|替身+」间震荡（暗绿替身条目出现/消失），
    亮绿集合恒为 {替身} 稳定；19:09:54 真实推进「惯骗+|替身」亮绿集
    {惯骗}≠{替身} 检出；19:09:57 旧行移除「惯骗|惯骗+」→「惯骗+」
    亮绿集同为 {惯骗}，不再误触发。
    旧行先于新行移除/渲染的过渡帧亮绿集短暂不变 → 延迟一拍检出
    （不误点击），文本签名兜底。
    正常读取为空（子目标行漏检）时用 2x 重识别兜底——退化帧里进度键
    是除文本签名外的独立推进信号，不能随漏检一起失效。
    """
    key = _wuhuan_progress_key_items(items, img_np)
    if key:
        return key
    zitems = _wuhuan_zoom_items(img_np)
    if zitems:
        return _wuhuan_progress_key_items(zitems, img_np)
    return ""


# 关键词行亮绿判定：排除邻行亮绿串色（2026-12-15 五环连败卡死实测）。
# 追踪面板行 OCR 框存在纵向重叠（实测链接行框底 271、下一行「24载的
# 替身[1/5]」框顶 262，重叠 9px），旧的 bright_green_ratio > 0 把邻行
# 亮绿像素算进暗绿条目：盗号贼环节键在「盗号贼」↔「替身|盗号贼」间
# 反复翻转，每次翻转都被当作任务推进点击旧链接、重进战斗（连败 25 分钟）。
# 上下各收 30% 高度取行内文字带判占比，并要求占比不低于最强关键词行的
# 一半（真亮绿行同 UI 字体占比同量级，串色条只有邻行边缘少量像素）。
WUHUAN_KEY_BRIGHT_SHRINK = 0.30      # 行框上下收缩比例（排除邻行重叠区）
WUHUAN_KEY_BRIGHT_MIN_RATIO = 0.03   # 行内亮绿占比绝对下限（真亮绿行同 UI 字体远高于此）
WUHUAN_KEY_BRIGHT_CONTAM_RATIO = 0.5 # 相对最强关键词行的占比下限


def _wuhuan_key_row_bright_ratio(img_np, rect):
    """关键词行的亮绿占比（只取行框中间文字带，避开上下邻行 OCR 框重叠）。"""
    l, t, r, b = rect
    trim = int((b - t) * WUHUAN_KEY_BRIGHT_SHRINK)
    if b - t - 2 * trim >= 4:
        rect = [l, t + trim, r, b - trim]
    return task_tracker.bright_green_ratio(img_np, rect)


def _wuhuan_progress_key_items(items, img_np):
    hits = []  # (关键词, 行内亮绿占比)
    for txt, rect, score in items:
        if score < 0.55 or rect[0] >= task_tracker.PANEL_MAX_X:
            continue
        for kw in WUHUAN_SUB_KEYWORDS:
            if kw in txt:
                ratio = _wuhuan_key_row_bright_ratio(img_np, rect)
                if ratio > 0:
                    hits.append((kw, ratio))
                break
    if not hits:
        return ""
    top = max(ratio for _kw, ratio in hits)
    thresh = max(WUHUAN_KEY_BRIGHT_MIN_RATIO,
                 top * WUHUAN_KEY_BRIGHT_CONTAM_RATIO)
    found = {kw for kw, ratio in hits if ratio >= thresh}
    return "|".join(sorted(found))


def _wuhuan_link_picker(items, img_np):
    """五环绿字精确定位回调（track_task 的 green_picker）。

    正常读取定位失败（PICK_FAIL：链接行被整段/半段漏检、只剩尾部碎片）
    时，用任务块 2x 放大重识别再定位一次（2026-12-10 面板压纹理背景
    实测：链接行只剩「7,160)李冰」，正常路径无链接标记可点；2x 重识别
    读全后精确定位到与生产最终点击一致的下划线点）。两轮都无安全目标
    仍返回 PICK_FAIL，绝不做行级兜底点击（语义见下）。
    """
    pt = _wuhuan_link_picker_items(items, img_np)
    if pt is not None:
        return pt
    zitems = _wuhuan_zoom_items(img_np)
    if zitems:
        pt = _wuhuan_link_picker_items(zitems, img_np)
        if pt is not None:
            return pt
    return task_tracker.PICK_FAIL


def _wuhuan_link_picker_items(items, img_np):
    """五环绿字精确定位（items 版）：返回点击坐标或 None（无安全目标）。

    链接行「去找大雁塔二层(13，47)情缘」较长，区域 OCR 每次读取的拆分
    方式不同（实测拆成「去找大雁塔二」+「情缘」、坐标读成 1347 混入文案
    或整段漏检），行级选择在碎片间漂移——点中描述文字 (108,264) 或
    子目标行/剩余时间行 (63~69,285)（2026-10-31）。本回调把锚点下方
    面板行按同行合并，选最靠上且含链接标记（去找/去我/前往或地图坐标）
    的合并行点击：下划线检测在合并框内命中行尾链接下划线。
    无链接标记行时返回 None（外层转 PICK_FAIL）：track_task 等待重试，
    绝不做行级兜底点击——子目标行同为亮绿带下划线、剩余时间行因 OCR
    框重叠沾绿（实测 3.2%），颜色与下划线都无法区分。

    面板左列约束（2026-11-19 实测）：任务变化瞬间游戏在同一帧弹出同文案
    的绿色浮字提示（距面板左列 ≥200px，落在追踪 OCR 区域「区域左缘
    +300」宽度内）。旧实现行采集只按 panel_row_xmax（≥400）过滤行首，
    浮字行混入链接行的同行合并框；链接行渲染过渡帧下划线未检出时，
    green_text_center 回退取「最右绿块」点到浮字 (258,262)——浮字不可点，
    人物原地不动 93s，等进度键抖动才重新点链接恢复（2026-11-19 五环
    日志实测；与 2026-11-08 玄枢轶闻点中浮字 (260,260) 同因，见
    task_tracker.ANCHOR_MAX_X 注释）。锚点与行采集限「面板左列」
    （区域左缘 -10 ~ +ANCHOR_MAX_X）；区域未知（标题条模板未命中）时
    以锚点标题行左缘为基准——面板行恒从区域左缘 +11~54 起，标题行同为
    面板行。行采集不得再套「与锚点横向交叠」（track_task 内容采集的
    过滤）：长链接行的尾部碎片（如「情缘」x≈182）恒在窄标题锚点右缘
    +40 之外，套用会把链接行拆散、下划线定位退回碎片文字中点
    （2026-10-31 教训），左列界才是合并行正确的几何约束。左列外行
    （浮字/对话框行）从像素帧抹黑：浮字框与链接行框可横向重叠（浮字
    x≈200 起、链接框右缘≈216），残留绿像素会污染 green_text_center 的
    下划线/绿块定位（同 track_task 丢弃行处理，2026-11-08 教训）
    """
    region = task_tracker.track_content_region(img_np)
    base = region[0] if region is not None else None
    # 锚点行首界：区域已知时限面板左列（排除浮字小标题）；区域未知
    # 回退宽松绝对界 PANEL_MAX_X（同 panel_row_xmax 的 fallback 语义）
    anchor_hi = base + task_tracker.ANCHOR_MAX_X if base is not None \
        else task_tracker.PANEL_MAX_X
    anchor = None
    for txt, rect, score in items:
        if not (task_tracker._is_title_line(txt) and WUHUAN_TITLE in txt
                and score >= 0.55 and rect[0] < anchor_hi):
            continue
        anchor = rect
        break
    if anchor is None:
        return None
    if base is None:
        base = anchor[0]
    col_lo = base - 10
    col_hi = base + task_tracker.ANCHOR_MAX_X
    rows = []
    dropped = []  # 左列外行（浮字提示/对话框行）：像素帧抹黑防污染
    for txt, rect, score in items:
        if score < 0.55:
            continue
        if not (col_lo <= rect[0] < col_hi):
            dropped.append(rect)
            continue
        if rect[1] - anchor[3] > 150:
            continue  # 锚点下方内容范围外（同 track_task 内容采集纵向限制）
        rows.append((list(rect), txt))
    if not rows:
        return None
    if dropped:
        img_np = img_np.copy()
        h, w = img_np.shape[:2]
        for l0, t0, r0, b0 in dropped:
            l0, t0 = max(0, l0), max(0, t0)
            r0, b0 = min(w, r0), min(h, b0)
            if r0 > l0 and b0 > t0:
                img_np[t0:b0, l0:r0] = 0
    for mrect, members in task_tracker.merge_same_line(rows):
        if any(_LINK_MARK_RE.search(txt)
               or task_tracker.MAP_COORD_RE.search(txt)
               for _rect, txt in members):
            return task_tracker.green_text_center(img_np, mrect)
    return None


def _wuhuan_text_key(items, img_np):
    """五环文本签名键（带回退）：正常读取无链接行时用任务块 2x 重识别。

    2026-12-10 实机：链接行压在明亮纹理背景上被区域快引擎大段漏检
    时（只剩「7,160)李冰」碎片），签名恒空——follow 视作内容不可读，
    不点击也不作变化信号，领取后空等 45~160s 直到侥幸读全一帧。
    2x 重识别（见 _wuhuan_zoom_items）读全后按正常规则出签名。
    两轮都读不出链接行仍返回空串（过渡帧语义不变）。
    """
    key = _wuhuan_text_key_items(items, img_np)
    if key:
        return key
    zitems = _wuhuan_zoom_items(img_np)
    if zitems:
        return _wuhuan_text_key_items(zitems, img_np)
    return ""


def _wuhuan_text_key_items(items, img_np):
    """五环文本签名键：标题 + 链接行归一化拼接（行序无关、噪声行过滤）。

    链接行「去找大雁塔二层(13，47)情缘」较长，区域 OCR 每次读取的拆分
    方式与坐标格式都不同（2026-10-31 实测交替出现「去找大雁塔二|47情缘」、
    「去找大雁塔二层1347情缘」、「层(13,47)情缘」等变体，签名随之翻转、
    每 2s 重复点击 22 轮）；同行碎片先按 x 合并再剥离坐标/计数后拼接，
    各变体归一后相似度 ≥0.8，不再触发误变化。
    非链接行不参与签名：替身子目标行（「24载的替身[1/5]」，OCR 误读
    多变、同为亮绿不可靠）、倒计时行（逐秒变化）、计数/纯数字碎片行，
    以及随人物走动出现/消失的场景玩家名（实测混入日行千里/老谭酸菜面
    等 11 行导致签名污染）——子目标推进由进度键（_wuhuan_progress_key）
    检测。链接行未检出时返回空串：follow_task 视作内容不可读，不点击
    也不作变化信号，等待下一轮复读。
    """
    task = task_tracker.find_task(
        task_tracker.group_tasks(items, task_tracker.panel_row_xmax(img_np)),
        WUHUAN_TITLE)
    if task is None:
        return ""
    rows = []
    for txt, rect, _score in task["lines"]:
        stripped = norm_text(txt)
        if not stripped:
            continue
        if _DIGITS_ONLY_RE.match(stripped):
            continue  # 计数碎片行/纯数字行（1/51→151、005916）
        if "剩余" in stripped:
            continue  # 倒计时行（含 OCR 变体「剩余时问」等），逐秒变化
        # 链接行标记用原文判定（norm_text 会吃掉坐标括号）；「去找」
        # 前缀与坐标括号互为兜底——前缀被误读时坐标行仍可入签名
        if not (_LINK_MARK_RE.search(txt)
                or task_tracker.MAP_COORD_RE.search(txt)):
            continue  # 替身行/场景玩家名等非链接行不参与签名
        rows.append((list(rect), stripped))
    if not rows:
        return ""
    parts = []
    for _mrect, mparts in task_tracker.merge_same_line(rows):
        mparts.sort(key=lambda p: p[0][0])
        line = _LINK_STRIP_RE.sub("", "".join(t for _rect, t in mparts))
        if line:
            parts.append(line)
    if not parts:
        return ""
    return "|".join([norm_text(task["title"])] + sorted(set(parts)))


# ---- 连续战斗失败 → 洛阳城巫医（用户 2026-12-15 规则）----
# 五环战败：任务追踪与战斗前一致（不依赖战败台词），需要重点任务链接
# 进入战斗；多次战败（召唤兽忠诚度不够等）后连续两次战斗失败时，前往
# 洛阳城 (325,104) 巫医处医治召唤兽（对话与「全部医治和修复」选项由
# 战斗线程处理，流程同修罗/五倍巫医）。
WUYI_MAP = "洛阳城"
WUYI_SPOT = (325, 104)               # 洛阳城巫医坐标（用户 2026-12-15 实测）
WUYI_NEAR_TOLERANCE = 5              # 到达判定容差（对齐修理 ±5）
WUYI_ARRIVE_TIMEOUT = 90             # 跨图寻路到达超时（秒，途中战斗顺延）
WUYI_NPC_TIMEOUT = 3                 # 到达后识别巫医 NPC 的窗口（秒）
WUYI_HANDLE_TIMEOUT = 12             # 点击 NPC 后等待医治对话框超时（秒）
WUYI_NPC_ICONS = ("xiuluo_lingshoucunwuyi.png",
                  "wubei_baoxiangguowuyi.png")  # 既有巫医名牌模板（名牌图样各图相近）
WUYI_NPC_THRESHOLD = 0.8
WUYI_NAME_TEXT = "巫医"              # OCR 名牌兜底文案（洛阳城无专属模板）


def _wuyi_near(pos):
    return game_map.is_at_position(pos, WUYI_MAP, WUYI_SPOT[0], WUYI_SPOT[1],
                                   WUYI_NEAR_TOLERANCE)


def _find_wuyi_nameplate(img):
    """世界区 OCR 找「巫医」名牌（2x 放大快引擎），返回中心坐标或 None。"""
    w, h = img.size
    top, bottom = 120, min(h, 780)
    arr = np.asarray(img.crop((0, top, w, bottom)))
    big = cv2.resize(arr, (arr.shape[1] * 2, arr.shape[0] * 2),
                     interpolation=cv2.INTER_LANCZOS4)
    try:
        items, _ = game_map.ocr_zoom(big)
    except Exception:
        return None
    for txt, rect, score in items:
        if score < 0.55:
            continue
        if WUYI_NAME_TEXT not in norm_text(txt or ""):
            continue
        cx = (rect[0] + rect[2]) // 4
        cy = top + (rect[1] + rect[3]) // 4
        # 追踪面板区域（面板在左上）的同词文案不算；其余一律是名牌
        if cx < task_tracker.PANEL_MAX_X and cy < 520:
            continue
        return cx, cy
    return None


def _find_wuyi_npc(win):
    """到达后识别洛阳城巫医 NPC：先试既有巫医名牌模板，未命中走 OCR 名牌。"""
    deadline = time.time() + WUYI_NPC_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if is_in_battle_frame(img):
            t0 = time.time()
            time.sleep(2.0)
            deadline += time.time() - t0
            continue
        for icon in WUYI_NPC_ICONS:
            pt = game_map.find_template_in(img, icon,
                                           threshold=WUYI_NPC_THRESHOLD)
            if pt is not None:
                return pt, f"名牌模板 {icon}"
        pt = _find_wuyi_nameplate(img)
        if pt is not None:
            return pt, "OCR 名牌「巫医」"
        time.sleep(0.5)
    return None, ""


def _wuyi_wait_arrive(win):
    """等走到洛阳城巫医坐标附近（位置 ±容差 / 已见洛阳城且位置连续缺失）。"""
    deadline = time.time() + WUYI_ARRIVE_TIMEOUT
    seen_luoyang = False
    unread = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if is_in_battle_frame(img):
            t0 = time.time()
            time.sleep(2.0)
            deadline += time.time() - t0
            continue
        pos = game_map.read_map_position(win, img=img)
        if _wuyi_near(pos):
            log(f"[五环][巫医] 已到达洛阳城巫医附近"
                f"（{pos[0]} {pos[1]},{pos[2]}）", "SYS")
            return True
        if pos is not None:
            unread = 0
            if pos[0].strip() == WUYI_MAP:
                seen_luoyang = True
            time.sleep(1.5)
            continue
        # 位置显示缺失：已见洛阳城且连续 2 轮（走到 NPC 旁位置显示会消失）
        if seen_luoyang:
            unread += 1
            if unread >= 2:
                log("[五环][巫医] 已到达洛阳城巫医附近（位置显示消失）", "SYS")
                return True
        time.sleep(1.5)
    return False


def _wuyi_heal(win):
    """前往洛阳城 (325,104) 巫医处医治召唤兽。返回 (是否成功, 描述)。"""
    if is_in_battle(win):
        return False, "战斗中，跳过巫医"
    pos = game_map.read_map_position(win)
    if not _wuyi_near(pos):
        ok, info, _pt = map_nav.start_navigation(
            win, WUYI_MAP, WUYI_SPOT[0], WUYI_SPOT[1],
            log_fn=lambda m: log(f"[五环][巫医][坐标] {m}", "INFO"),
            trusted=True)
        if not ok:
            return False, f"坐标寻路失败: {info}"
        log(f"[五环][巫医] 已按坐标 {WUYI_SPOT} 点击洛阳城地图点，自动寻路中",
            "SYS")
        time.sleep(1.0)
        game_map.close_maps(win)
        if not _wuyi_wait_arrive(win):
            return False, f"走到洛阳城巫医附近超时（{WUYI_ARRIVE_TIMEOUT}s）"
    pt, how = _find_wuyi_npc(win)
    if pt is None:
        return False, f"到达后 {WUYI_NPC_TIMEOUT}s 内未识别到巫医 NPC"
    human_click(win, pt[0], pt[1])
    click_ts = time.time()
    # 通知战斗线程：医治对话框即将出现，切入 2s 高频检查
    battle.wuyi_expected_at = click_ts
    log(f"[五环][巫医] 已点击巫医 NPC ({pt[0]},{pt[1]})（{how}），"
        f"等待医治对话框处理", "SYS")
    deadline = click_ts + WUYI_HANDLE_TIMEOUT
    while time.time() < deadline:
        if battle.last_wuyi_option_at >= click_ts:
            time.sleep(1.0)
            return True, f"巫医医治完成（{how}）"
        time.sleep(0.5)
    # 超时兜底：战斗线程未点上——自行 OCR 对话框点「全部医治和修复」
    matched = None
    items = img_np = None
    for _ in range(2):
        img = win.capture(force_activate=False)
        if img is not None:
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            matched = next((t for t in battle.WUYI_DIALOG_TEXTS
                            if _dialog_text_present(items, t)), None)
            if matched is not None:
                break
        time.sleep(1.0)
    if matched is None:
        return False, "点击巫医后未出现医治对话框"
    pt_opt = battle._wuyi_cached_pt(img_np, matched)
    if pt_opt is None and items:
        pt_opt = battle.find_wuyi_option(items, img_np)
    if pt_opt is None:
        return True, "医治对话框已出现（战斗线程将继续处理）"
    human_click(win, pt_opt[0], pt_opt[1])
    battle.record_wuyi_option_pos(pt_opt, matched)
    move_away(win)
    log(f"[五环][巫医] 等待超时，自行点击「全部医治和修复」"
        f"@ ({pt_opt[0]},{pt_opt[1]})", "WARN")
    time.sleep(1.0)
    return True, "医治对话框超时未关闭，已自行点击选项"


def _handle_combat_fail(win):
    """五环连续战斗失败处理（follow battle_fail_handler 回调）。

    用户 2026-12-15 规则：五环战败后任务追踪与战斗前一致，需重点任务
    链接再进战斗；连续两次战斗失败（多次战败召唤兽忠诚度不够）时到
    洛阳城 (325,104) 巫医处医治召唤兽。医治后由 follow 继续补点任务
    链接恢复战斗。返回是否完成巫医（失败不阻塞本轮跟踪）。
    """
    log("[五环] 连续 2 次战斗失败，前往洛阳城 (325,104) 巫医医治召唤兽",
        "WARN")
    t0 = time.time()
    try:
        ok, info = _wuyi_heal(win)
    except Exception as e:  # noqa: BLE001
        ok, info = False, f"异常: {e}"
    log(f"[五环][巫医] {info}（用时 {time.time() - t0:.0f}s）",
        "SYS" if ok else "WARN")
    return ok


def _follow_wuhuan(win):
    """五环 follow_task 统一参数调用（领取/跟踪主链路，见参数注释）。

    signature_key：链接行归一签名（碎片行翻转不再引起重复点击）
    ignore_empty_key：到达 NPC 链接变暗的过渡帧不作变化信号
    green_picker：碎片合并后按链接标记精确定位（替身行/剩余时间行
    不可点）；require_coord：标题/内容漏检时的关键词兜底也须含坐标
    battle_resume_reclick：战斗（遭遇战/战败）打断寻路后任务签名不变时，
    战斗结束且人物站定即补点任务链接恢复寻路（重新进入战斗）——
    2026-11-14 用户规则：正常胜利推进由签名变化点新链接；战败/遭遇战
    打断后签名不变，需补点链接重新寻路（见 follow 参数说明）
    battle_fail_handler：连续 2 次战斗失败（战斗结束任务未推进）时到
    洛阳城 (325,104) 巫医医治召唤兽（用户 2026-12-15 规则，不依赖
    战败台词）
    stall_recheck：寻路停滞看门狗全轮次启用（stall_recheck_target=None，
    不限「徐卿卿」腿）——2026-11-19 五环实测点击落到任务变化浮字上、
    人物原地 93s 不动，靠进度键抖动才恢复；看门狗在静止 ≥15s 且无
    对话框/战斗时补点任务链接，把此类失效点击的恢复时间压到 ~15s
    """
    return follow_task(win, WUHUAN_TITLE, prefix="五环",
                       timeout=WUHUAN_FOLLOW_TIMEOUT,
                       extra_dialog_handler=_handle_submit_dialog,
                       fallback_keywords=WUHUAN_SUB_KEYWORDS,
                       progress_key=_wuhuan_progress_key,
                       signature_key=_wuhuan_text_key,
                       green_picker=_wuhuan_link_picker,
                       ignore_empty_key=True,
                       skip_texts={},
                       require_coord=True,
                       signature_ratio=WUHUAN_SIG_RATIO,
                       battle_resume_reclick=True,
                       battle_fail_handler=_handle_combat_fail,
                       stall_recheck=True,
                       stall_recheck_target=None,
                       story_dialog_dismiss=False,
                       # 行走期跳过周期面板 OCR（追踪面板倒计时行逐秒刷新，
                       # 像素门被击穿 → 面板 OCR 退化成 2s 空转，2026-12-04）
                       walk_track_skip=True)


def _reconcile_daily_done(win, done, max_rounds=0):
    """每日完成对话框：按游戏口径回补本地漏计（不超过配置次数）。

    每日完成恭喜对话框（「恭喜你完成了今天五环任务」）与领取每日上限
    对话框都是「今天已完成两次」的确定性证据——前一次完成可能因弹窗
    渲染竞态漏检：2026-12-07 实机第二环给与收尾被剧情点屏同帧关掉，
    2026-12-09 实机跟踪期补查命中每日完成但本地只计了本轮 1 次（游戏
    实际已完成 2 次）。
    回补上限 = min(游戏每日上限, 配置次数)：用户 2026-12-09 规则——设置
    只执行一次五环时不会回去重新领取，完成一次就统计 1 次（即使游戏因
    之前的完成回了每日完成对话框，也不补到 2）；配置 0=不限按游戏上限。
    done 落后于上限时补齐、持久化并按差额补记统计页；已对齐时只幂等
    重写持久化（重复写同值，零副作用）。返回回补后的 done；调用方无需
    再自行持久化。
    """
    target = WUHUAN_DAILY_MAX
    if max_rounds > 0:
        target = min(WUHUAN_DAILY_MAX, max_rounds)
    missing = max(0, target - done)
    if missing:
        done = target
        debug_overlay.record_rounds(missing)
        log(f"[五环] 每日完成确认今日已完成 {target} 次，"
            f"补回漏计 {missing} 次（已完成 {done} 次）", "SYS")
    app_utils.task_progress_add(win, WUHUAN_TITLE, done)
    return done


def run_loop(win, cycle_interval=3.0):
    """五环主循环：领取任务 → 跟踪到完成 → 回云游大师领取下一次。

    任务追踪中已有五环任务（续跑场景）时跳过购买装备与领取，直接跟踪。
    结束条件（满足其一即返回结束原因，任务随之停止）：
    1. 完成任务次数达到设置的次数上限（通用设置-任务次数）
    2. 领取时出现活力值不足对话框（开关关闭点「那可不行，我一会再来。」
       后结束；开启点「不差那点小钱，快给我任务吧。」花钱领取继续任务）
    3. 领取时出现「互助友爱，铭记在心即可…请明天再来」对话框（今日两次已满）
    4. 跟踪期间出现「恭喜你完成了今天五环任务」对话框（今日五环全部完成）
    5. 领取冷却未结束：返回 COOLDOWN_INFO 由调度先执行其他任务（本函数
       被调度再次执行时——五环为最后一项——先在云游大师处等待到点再领）；
       剩余超过 COOLDOWN_MAX_WAIT 时返回 COOLDOWN_SKIP_INFO 结束本次运行
    返回结束原因描述。
    """
    # _congrats_seen_this_follow 为模块级全局（_handle_submit_dialog 置位、
    # 本函数复位与读取）：无 global 声明时本函数内的赋值会遮蔽为局部变量，
    # 「检测到恭喜对话框 → 照常计入」快速路径永不生效（2026-11-03 实测
    # 计数退化为仅靠 8s 补查窗口、对话框关闭后漏计数——本轮完成未计入）
    global _congrats_seen_this_follow
    max_rounds = load_task_counts().get(WUHUAN_TITLE, 0)
    log(f"[五环] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}", "SYS")

    # 当天进度上限检查必须在准备阶段之前：已完成达上限时直接返回，
    # 不得先去布店买装备/走位（2026-11-03 实测 2/2 已达上限仍跑去
    # 前往布店，被误认为「又去做五环」）
    done = app_utils.task_progress_done(win, WUHUAN_TITLE)  # 当天已完成（跨重启持久）
    if done:
        log(f"[五环] 恢复当天进度: 已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[五环] 当天进度已达上限 {done}/{max_rounds}，无需再执行", "SYS")
        return f"已完成 {done} 次五环任务，达到次数上限 {max_rounds}"

    # 领取冷却（跨重启持久）：本函数被调用说明 wuhuan 已排到队首——
    # 有其他任务时 main 调度先前会跳过五环（见 main._run_selected_tasks），
    # 走到这里只剩「冷却已结束」或「五环是最后一项任务」两种情况：
    # 剩余超过单次等待上限则本轮跳过（记录保留，稍后重跑直接跳过），
    # 否则交给 _claim_task 在云游大师处等待到点再领取
    tracked = task_tracker.has_task(win, WUHUAN_TITLE)
    if not tracked:
        remaining = cooldown_remaining(win)
        if remaining > COOLDOWN_MAX_WAIT:
            log(f"[五环] 距下次可领取五环任务还差 {format_duration(remaining)}，"
                f"超过单次等待上限 {format_duration(COOLDOWN_MAX_WAIT)}，"
                f"跳过本次五环（冷却记录保留，稍后重跑即可继续）", "WARN")
            return COOLDOWN_SKIP_INFO
        if remaining > 0:
            log(f"[五环] 距下次可领取还差 {format_duration(remaining)}，"
                f"先准备装备，随后在云游大师处等待到点领取", "SYS")
    # 续跑场景：任务已在追踪中则跳过购买装备（首次领取时再走完整流程）
    if not tracked:
        # 准备件数 = 还需完成的次数（用户 2026-12-02：做几次就备几件
        # 可交装备）；次数设 0=不限时按每日上限算
        target = max_rounds if max_rounds > 0 else WUHUAN_DAILY_MAX
        need = max(0, target - done)
        debug_overlay.set_phase("准备阶段")  # 看板阶段
        ok, info = _prepare(win, need)
        if not ok:
            return f"准备阶段失败：{info}"
        log(f"[五环] {info}", "SYS")
    # 上一轮「任务消失但未见完成对话框」的待确认标记：返回领取时复查
    # 确认任务仍不在 → 补计 1 次（2026-12-09 用户规则，见消失分支说明）
    pending_gone = False
    round_no = 0
    while True:
        round_no += 1
        if is_in_battle(win):
            # 战斗中任务面板不可读：静默等待战斗结束再判定（避免每 3s
            # 刷「跳过本轮领取」与面板 OCR，实测一场战斗 2.5 分钟刷 38 轮）
            time.sleep(3.0)
            continue
        log(f"[五环] ==== 第 {round_no} 轮 ====", "SYS")
        # 每日完成对话框检查（每轮开头）：见 _daily_complete_open——
        # 命中即今日两次五环均已完成，直接结束任务。对话框开着说明
        # 上一轮真实完成（对话框与任务消失的竞态漏计场景），含本轮
        # 计入并持久化（2026-10-22 实测漏计数修复）
        if _daily_complete_open(win):
            # 点屏幕中间关闭今日全部完成对话框（防遮挡后续队列任务，
            # 用户 2026-11-03），计入并结束；每日完成=今日两次的确定性
            # 证据，按游戏口径回补漏计（_reconcile_daily_done）。
            # 该对话框即上一轮完成的证据，pending 不再单独补计。
            pending_gone = False
            _click_screen_center(win, times=1, prefix="五环")
            done = _reconcile_daily_done(win, done + 1, max_rounds)
            log(f"[五环] {COMPLETE_INFO}（含本轮共 {done} 次），结束任务", "SYS")
            return f"{COMPLETE_INFO}，结束五环任务（已完成 {done} 次）"
        # 任务追踪中已有「五环[五环]」任务：直接跟踪，跳过领取
        if task_tracker.has_task(win, WUHUAN_TITLE):
            if pending_gone:
                # 返回时任务仍在：上一轮消失是面板瞬时不可读（2026-10-13
                # 教训），不补计，继续跟踪原任务
                pending_gone = False
                log("[五环] 返回领取时任务仍在追踪面板，上一轮消失为面板"
                    "瞬时不可读，不计完成", "WARN")
            log("[五环] 任务追踪中已有五环任务，直接跟踪", "SYS")
        else:
            if pending_gone:
                # 上一轮任务消失后已过补查窗口 + 轮次间隔，返回领取时
                # 复查仍无任务：完成已确定（用户 2026-12-09 规则：任务
                # 消失且回去领取时即可判定一次完成），补计上一轮。
                # 2026-10-13 的瞬时空面板仅 2~3s，本复查距首次消失
                # ≥8s（补查窗口）+ 轮次间隔，不会误计。
                pending_gone = False
                done += 1
                app_utils.task_progress_add(win, WUHUAN_TITLE, done)
                total = max_rounds if max_rounds > 0 else "∞"
                debug_overlay.set_progress(f"{done}/{total}")
                debug_overlay.record_round()
                log(f"[五环] 返回领取复查确认上一轮任务已完成（未见完成"
                    f"对话框），补计 1 次（{done}/{total}）", "SYS")
                if 0 < max_rounds <= done:
                    return f"已完成 {done} 次五环任务，达到次数上限 {max_rounds}"
            debug_overlay.set_phase("领取任务")  # 看板阶段
            ok, info = _claim_task(win, wait_cooldown=cooldown_remaining(win) > 0)
            if not ok:
                if info == VITALITY_LIMIT_INFO:
                    log(f"[五环] {info}（已完成 {done} 次），结束任务", "SYS")
                    return f"活力值不足，结束五环任务（已完成 {done} 次）"
                if info == DAILY_LIMIT_INFO:
                    # 每日上限对话框是「今天已完成两次」的确定性证据：本轮
                    # 完成恭喜对话框可能因弹窗渲染竞态漏检（2026-12-07 实机：
                    # 第二环给与收尾，完成弹窗被剧情点屏同帧竞态关掉，补查
                    # 8s 未命中 → 统计停在 1，游戏下一轮领取却回复已两次），
                    # 按游戏口径回补本地计数与统计页，不再少计。
                    done = _reconcile_daily_done(win, done, max_rounds)
                    log(f"[五环] {info}（已完成 {done} 次），结束任务", "SYS")
                    return f"{DAILY_LIMIT_INFO}，结束五环任务（已完成 {done} 次）"
                if info == COOLDOWN_INFO:
                    # 冷却已持久化：交给 main 调度（先做其他任务；五环为
                    # 唯一剩余任务时再次进入本循环，在云游大师处等待到点）
                    remaining = cooldown_remaining(win) or (COOLDOWN_DEFAULT_SECONDS
                                                            + COOLDOWN_SAFETY_MARGIN)
                    log(f"[五环] 距下次可领取五环任务还差 "
                        f"{format_duration(remaining)}，先结束本次五环"
                        f"（有任务未完成则先做其他任务，否则稍后在云游大师处等待领取）", "SYS")
                    return f"{COOLDOWN_INFO}（距可领取还差 {format_duration(remaining)}）"
                log(f"[五环] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            log(f"[五环] {info}", "SYS")
        # 提交装备步骤：由 follow_task 的附加对话处理回调接管（参数见
        # _follow_wuhuan）；剧情对话点屏走 _handle_submit_dialog 内实例
        # （带给与窗口抑制）
        _congrats_seen_this_follow = False  # 每轮跟踪前复位完成信号
        try:
            ok, info = _follow_wuhuan(win)
        except MissingEquipment as e:
            log(f"[五环] {MISSING_EQUIPMENT_INFO}（{e}），结束任务", "SYS")
            return f"{MISSING_EQUIPMENT_INFO}，结束五环任务（已完成 {done} 次）"
        except DailyComplete:
            # 恭喜对话框出现在本轮完成时：点屏幕中间关闭（防遮挡后续
            # 队列任务，用户 2026-11-03），计入本轮并持久化（对话框
            # 即完成证据；2026-10-22 前未持久化导致进度漏记）；
            # 每日完成同时按游戏口径回补前一次漏计
            _click_screen_center(win, times=1, prefix="五环")
            done = _reconcile_daily_done(win, done + 1, max_rounds)
            debug_overlay.record_round()  # 统计页：本轮完成计入（对话框即证据）
            log(f"[五环] {COMPLETE_INFO}（含本轮共 {done} 次），结束任务", "SYS")
            return f"{COMPLETE_INFO}，结束五环任务（已完成 {done} 次）"
        except SingleComplete:
            # 单次完成恭喜对话框出现：点屏幕中间一次关闭（防遮挡后续
            # 领取，用户 2026-11-03），本轮完成直接计入——跳过补查
            # （对话框可能已关闭，补查会落空漏计数；2026-11-03 教训）
            ok = True
            info = "检测到单次完成恭喜对话框，本轮完成"
            _click_screen_center(win, times=1, prefix="五环")
        completion_kind = None  # 补查到的完成对话框类型（daily/single/None）
        if not ok:
            if _congrats_seen_this_follow:
                # 完成恭喜对话框已出现：本轮真实完成，follow 收尾失败
                # 不影响计数（完成信号以对话框文案为准，用户确认）
                log(f"[五环] {info}（已出现完成恭喜对话框，照常计入）", "WARN")
            else:
                log(f"[五环] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
        elif not _congrats_seen_this_follow:
            # 任务从追踪中消失但跟踪期间未见完成恭喜对话框：任务消失
            # 与对话框渲染存在竞态（实测 2026-10-22 两轮完成均漏计数），
            # 补查对话框窗口期再决定——命中即计入；仍未命中才按面板
            # 瞬时不可读处理（下轮 has_task 重检，任务仍在则直接续跑）
            completion_kind = _wait_completion_dialog(win)
            if completion_kind is None:
                # 先不计数：任务消失可能只是面板瞬时不可读。标记待确认，
                # 回到领取点时复查面板仍无任务才补计（2026-12-09 用户
                # 规则：任务消失 + 回去领取 = 一次完成；2026-12-09 实机
                # 第一次完成即因此被丢弃，统计少 1）
                pending_gone = True
                log(f"[五环] {info} 但未出现完成恭喜对话框，"
                    f"待返回领取时复查确认", "WARN")
                time.sleep(cycle_interval)
                continue
            log(f"[五环] 补查检测到完成恭喜对话框（{'今日全部完成' if completion_kind == 'daily' else '单次完成'}），本轮计入", "SYS")
            if completion_kind == "single":
                # 单次恭喜对话框仍开着：点屏幕中间关闭，防遮挡下一轮领取
                _click_screen_center(win, times=1, prefix="五环")
        done += 1
        if completion_kind == "daily":
            # 补查命中每日完成=今日两次已满：前一次漏计按游戏口径回补
            # （2026-12-09 实机：本轮计入后仍为 1/2，游戏已两次）
            done = _reconcile_daily_done(win, done, max_rounds)
        else:
            app_utils.task_progress_add(win, WUHUAN_TITLE, done)
        total = max_rounds if max_rounds > 0 else "∞"
        debug_overlay.set_progress(f"{done}/{total}")
        debug_overlay.record_round()  # 统计页：完成轮次计数
        log(f"[五环] {info}（{done}/{total}）", "SYS")
        if completion_kind == "daily":
            # 补查发现今日五环全部完成：点屏幕中间关闭对话框（防遮挡
            # 后续队列任务），直接结束不再领取下一轮
            _click_screen_center(win, times=1, prefix="五环")
            return f"{COMPLETE_INFO}，结束五环任务（已完成 {done} 次）"
        if 0 < max_rounds <= done:
            return f"已完成 {done} 次五环任务，达到次数上限 {max_rounds}"
        time.sleep(cycle_interval)  # 轮次间隔，避免空转
