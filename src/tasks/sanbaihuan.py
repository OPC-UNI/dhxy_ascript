# -*- coding: utf-8 -*-
"""300环（江湖历练）任务：任务栏判定 → 洛阳萧举人领取/续跑 → 跟踪到消失。

用户 2026-11-26 实机规则：
1. 三态判定（用户 2026-11-26 实机截图）：
   - 运行中：任务追踪面板有「当前环名[江湖历练任务]」（实机
     「见多识广[江湖历练任务]」，内容绿字可点）→ 直接跟踪；
   - 暂停：追踪面板无任务；任务栏「日常活动」列表与无任务相同
     （分组 [1] + 仅「历练征程」），但详情有「目前环数：1/300」/
     「本周免费暂停次数」→ 去萧举人点续跑；
   - 无任务：列表同暂停，但详情没有环数/暂停 → 去萧举人点领取。
   任务追踪面板的「江湖历练任务」标题消失 ≠ 本轮结束——暂停态追踪也
   没有任务，剧情环（2026-11-28 实机 200环）剧情演出时追踪面板同样
   消失而任务仍在进行。标题消失后必须用任务栏复核：running → 不去萧
   举人，以 panel_absent_gone=False 重入 follow 等待面板回归（见
   TRACK_WAIT_TIMEOUT）；paused → 萧举人续跑；none → 本轮跑完。
2. 洛阳小地图：勾选底部「普通」筛选（显示 NPC 绿字）→ 点击萧举人
   （洛阳 434,142 附近）→ 点击后立即取消「普通」筛选（勾选时 NPC 名
   会吃掉其它点击，用户要求不能残留）→ 到达后自动弹出对话框。
3. 领取点「踏上周游之路，寻找百兽契约录失佚篇章」；续跑点
   「吃饱喝足，我要继续周游江湖，修复灵缘！」。
4. 关闭地图，等待任务出现在追踪面板后交给 follow_task 跟踪。
5. 每周限制（用户 2026-11-29 游戏规则）：每周只能领取一次，自然周
   按周一到周日切分，领取周记录按角色持久化（state.json）；暂停后
   继续每周最多 15 次，直接读任务栏详情「本周免费暂停次数 X/15」，
   达到上限即结束本次 300环，下周自然重置。本周已领取且链已跑完时
   不再去萧举人空领，直接结束任务。领取时以游戏回复为准（2026-12-06
   用户实机截图）：萧举人回复标准对话框「大侠本周已经完成江湖历练了，
   下周再来吧」= 本周已完成——本地周记录可能缺失（旧版本完成/状态
   重置），命中即补记周记录并结束本次 300环；检测点覆盖领取等待
   （立绘未命中时按标准对话框模板限频补查）、选项等待与领取校验。

2026-11-26 实机探针（洛阳 434,135 到达帧）：
- 萧举人对话框没有标准对话框边框（dialog_frame 模板 0.59 不命中），
  用 NPC 立绘脸部模板判定在场（开 1.000 / 关 ≤0.571，阈值 0.8）；
- 对话框选项全部为同一亮绿色（0,208,17），选项可用性不能用颜色区分，
  领取/续跑必须由任务栏状态决定；
- 选项行 OCR 高度 24~28px（相邻选项框有重叠），共享
  claim_flow.find_claim_option 的绿字中心定位可用；
- 点击萧举人小地图点后地图保持打开，对话框叠加在地图窗口上；点完
  选项后再关闭地图。

小游戏类环（任务侧只做接入，实现见 minigames/）：
- 拼图（灵心巧手，4×4，2026-11-26）：sanbaihuan_jigsaw；
- 画符（灵心巧手，蝴蝶妹妹「制符」窗口，2026-11-27 实机验证）：
  minigames/huafu —— 左纸模板符文骨架提取 + 粗端起笔方向运笔，
  完成不响应则关窗重走追踪换符文（空闲帧才重走，2026-11-28）；
- 天下无贼（2026-11-27 实机）：minigames/tianxiawuzei —— 两种类型共用
  追踪文案，入口对话选项文案提前区分（2026-11-28 用户规则）：竞技场型
  选项带「(130分以上即可通关)」后缀 → 48s 敲怪（背景差分 + 颜色直方图
  分类）；战斗型为裸「毛贼！休想逃！」→ 选项出现时注入大型爆竹战斗
  计划，战斗线程执行（右键爆竹/点怪/召唤兽防御，十字爆炸），失败后
  本模块重走追踪链接再挑战；
- 挖宝（2026-11-26）：到达藏宝处并站定后，背包-任务储物格右键挖宝锄头
  （降落不是必须的，用户 2026-11-27）；
- 答题（千古一题，2026-11-27）：诗句库（core/poem_bank.py）自动选句；
- 四锁四色钥匙开锁（妙趣横生变体，2026-11-27 实机）：minigames/
  sanbaihuan_jiesuo —— 阿合奇阿洪对话框「解开这奇锁！」→ 开锁面板
  （剩余 10 次）Mastermind 求解；次数不足点 X 关窗重开一次；
- 擦拭古籍（妙趣横生变体，2026-11-28 实机）：minigames/memory_dots ——
  「认真擦拭古籍」→ 规则面板「开始」→ 记住飘过的灰尘黑点（约 3 秒），
  消失后每个坐标点两下（第一下浮现、第二下擦净），多批循环到倒计时
  结束；面板在场即接管（模板锚点判定），见 `_wait_handler`。
- 卜卦盘三才归位（妙趣横生变体，2026-11-29 实机）：minigames/
  sanbaihuan_bugua —— 凌紫萱对话框「拿来让我试试。」→ 卜卦盘面板，
  开局字形随机、目标唯一（天上/人左下/地右下/太极居中）；点齿轮=
  周围 4 格顺时针转一位，反向 BFS 全局策略表求最短点击序列；面板
  关闭即完成（实机推进下一环「安抚灵兽」）。
"""
import difflib
import re
import time
from datetime import datetime

import numpy as np
from PIL import Image

from ..core import app_utils
from ..core import debug_overlay
from ..core import poem_bank
from ..core import settings
from ..core import user_data
from ..core.app_utils import log, norm_text
from ..device import bag
from ..device import items as item_catalog
from ..device import map as game_map
from ..device import map_nav
from ..device import task_info
from ..device import task_panel
from ..device import task_tracker
from ..device import battle as battle_lib
from ..device import zuoqi
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device.dialog_common import (_click_green_option_once,
                                    _dialog_text_present,
                                    _fuzzy_contains,
                                    _norm_dialog_present,
                                    click_green_option_safe,
                                    DIALOG_FRAME_THRESHOLD,
                                    dialog_frame_score,
                                    option_click_grace_left,
                                    PositionStillness,
                                    WalkGuard)
from ..minigames import huafu as huafu_mini
from ..minigames import memory_dots as chenai_mini
from ..minigames import sanbaihuan_bugua as bugua_mini
from ..minigames import sanbaihuan_huowu as huowu_mini
from ..minigames import sanbaihuan_jiesuo as jiesuo_mini
from ..minigames import sanbaihuan_jigsaw as jigsaw
from ..minigames import tianxiawuzei as txwz
from ..workflows import claim_flow
from ..workflows import courtyard_craft
from ..workflows import lingli_craft
from ..workflows import give_flow
from ..workflows import item_use
from ..workflows.follow import (DEFAULT_KNOWN_GREEN_OPTIONS, follow_task,
                                pause_round_timer, resume_round_timer)

MODE_NAME = "300环"
TAG = "[300环] "
# 小游戏模块内部统一把 prefix 包成「[prefix] 」（play 默认 prefix="300环"），
# 传入裸任务名；传 TAG 会变成「[[300环] ]」双层中括号（2026-12-04 日志）。
# 拼图 play 直接拼 prefix（默认「[300环拼图] 」），仍传 TAG。

# 任务追踪标题（用户 2026-11-26 实机截图）：追踪面板显示当前环的任务名
# + 方括号玩法名，如「见多识广[江湖历练任务]」；任务名每环变化，方括号
# 内的「江湖历练任务」恒定，因此用恒定段做标题匹配。
TASK_TITLE = "江湖历练任务"
# 日常活动页分组/子任务行关键字（任务栏活动树）
TASK_GROUP_KEYWORD = "江湖历练任务"
TASK_CHILD_KEYWORD = "历练征程"
# 分组行计数（如「江湖历练任务[1]」→ 1）：无任务时只有「历练征程」
# 一个子行（[1]）；已有任务时多出当前环任务子行（实机「江湖历练任务[2]」
# + 历练征程 + 见多识广），计数为 2。
_GROUP_COUNT_RE = re.compile(r"[\[［【]\s*(\d+)\s*[\]］】]")

# 洛阳萧举人（用户 2026-11-26 提供：洛阳 434,142；实机点击小地图点位
# 到达 434,135 后自动弹对话框）
CLAIM_MAP = "洛阳城"
CLAIM_NPC_POS = (434, 142)
# 萧举人对话框选项原文（用户 2026-11-26 提供，精确子串；claim_flow
# 匹配前做 norm_text 去标点）
CLAIM_OPTION_TEXT = "踏上周游之路，寻找百兽契约录失佚篇章"
CONTINUE_OPTION_TEXT = "吃饱喝足，我要继续周游江湖，修复灵缘！"
CLAIM_OPTION_NEEDLES = (norm_text(CLAIM_OPTION_TEXT),)
CONTINUE_OPTION_NEEDLES = (norm_text(CONTINUE_OPTION_TEXT),)

# 本周已完成提示（用户 2026-12-06 实机截图）：本周这条 300环链已跑完，
# 游戏不再发放任务——领取时萧举人回复标准对话框「大侠本周已经完成江湖
# 历练了，下周再来吧」（无选项）。本地领取周记录可能缺失（旧版本完成/
# state 重置/他处完成），不能只靠 weekly_limit_reason 拦截；以游戏回复
# 为准：命中即补记本周并结束本次 300环，下周自然重置。
# 实机截图验证（2026-12-06）：dialog_frame 模板分 0.989（阈值 0.79），
# 提示文案区域 OCR 1.000 @ (437,382,724,400)（DIALOG_REGION 内）。
WEEK_DONE_DIALOG_TEXT = "大侠本周已经完成江湖历练了，下周再来吧"
WEEK_DONE_INFO = ("本周300环已完成（游戏提示「大侠本周已经完成江湖历练了，"
                  "下周再来吧」），下周再来")
# 无立绘时按标准对话框模板补查本周提示的间隔（秒）：提示对话框是标准
# 对话框、可能挡住立绘；限制 OCR 频率——寻路期间若有其它标准对话框残留，
# 每 0.8s 轮询都付对话区 OCR 不值得（提示本身不会中途消失）。
WEEK_DONE_CHECK_INTERVAL = 2.0

# 萧举人立绘脸部模板（60x70；2026-11-26 实机到达帧采集，开 1.00 /
# 关与其它场景 ≤0.571，取 0.8 分离）。对话框无标准边框，用立绘判定
# 在场后再 OCR 对话区。
NPC_FACE_ICON = "sanbaihuan_xiao_juren_face.png"
NPC_FACE_REGION = (430, 130, 720, 350)
NPC_FACE_THRESHOLD = 0.8
# 到达等待：从任意地图走到洛阳萧举人，跨地图 + 城内步行实测约 30~90s
DIALOG_WAIT_TIMEOUT = 150.0
DIALOG_POLL_INTERVAL = 0.8
# 选项点击后等待任务进入追踪面板（任务渲染实测 < 15s）
TRACK_VERIFY_TIMEOUT = 20.0
TRACK_VERIFY_POLL = 0.8
# 领取入口点击等待（到达后对话框弹出可能滞后于立绘渲染）
CLAIM_CLICK_TIMEOUT = 8.0
CLAIM_CLICK_POLL = 0.6

# 跟踪超时：单段 300环可能跨多张地图，与五环同量级（1800s）
FOLLOW_TIMEOUT = 1800
# 剧情过渡等待上限（秒，2026-11-28 用户实机 200环剧情）：剧情任务会让
# 任务追踪面板消失而任务仍在进行（任务栏「目前环数 200/300」）。此时
# 以 panel_absent_gone=False 重入 follow——面板缺席不判完成，照常处理
# 剧情对话/小游戏，等面板回归后立即恢复常规跟踪；本超时不是失败，只是
# 回主循环用任务栏复核一次（running → 继续等、none/paused → 领取/续跑）。
# 剧情隐藏实测约 3 分钟，取 120s：剧情期内最多复核 1~2 次，同时把
# 「任务真的结束了」的发现延迟限制在 2 分钟内。
TRACK_WAIT_TIMEOUT = 120.0


def _panel_rows(win, prefix=TAG):
    """打开任务栏 → 日常活动页 → 扫描「江湖历练任务」分组行。

    返回 (group_row, child_rows, 描述)。任务栏保持打开，由调用方关闭。
    group_row 为 None 表示列表里没有该分组（活动不可用或读取失败）。
    """
    row, info = task_panel.scan_list_for(
        win, TASK_GROUP_KEYWORD,
        tab=task_panel.TASK_PANEL_TAB_DAILY,
        anchors=task_panel.TASK_PANEL_DAILY_ANCHORS,
        prefix=prefix)
    if row is None:
        return None, [], info
    rows, _info = task_panel.read_list_rows(win)
    if rows is None:
        return row, [], info
    group = task_panel.find_row(rows, TASK_GROUP_KEYWORD,
                                require_group=True) or row
    children = task_panel.child_rows(rows, group)
    if not children:
        # 任务多时分组行可能贴列表底边、子行被截在可视区外读不到
        # （2026-12-31 实机 江湖历练任务[2] 贴底判成「子行 无」）：
        # 分组已展开且贴底时向下滚动露出子行
        rows2, group2, children2, dinfo = task_panel.reveal_group_children(
            win, TASK_GROUP_KEYWORD, prefix=prefix)
        if group2 is not None:
            group, children = group2, children2
            if children:
                info = f"{info}；{dinfo}"
    return group, children, f"已读取日常活动列表：{info}"


# 暂停状态判据（用户 2026-11-26 实机暂停截图）：列表与无任务时相同
# （分组 [1] + 仅「历练征程」），但右侧任务详情有「任务状态：目前环数
# 1/300、本周免费暂停次数 1/15」，任务目的里也写着「现在处于暂停状态，
# 快去找萧举人继续任务吧！」。无任务帧没有这些行。
PAUSED_DETAIL_NEEDLES = ("目前环数", "暂停")

# ---- 每周限制（用户 2026-11-29 游戏规则） ----
# 300环每周只能领取一次；暂停后继续（任务详情「本周免费暂停次数 X/15」）
# 每周最多 15 次；自然周 = 周一到周日（ISO 周）。领取记录按角色持久化
# （state.json），续跑次数直接用任务栏详情读数，达到上限即停，下周重置。
WEEKLY_PAUSE_LIMIT = 15
_CLAIM_WEEK_KEY = "sanbaihuan_claim_week"  # {"week": "2026-W48", "at": ts}
_PAUSE_COUNT_RE = re.compile(
    r"本周免费暂停次数\s*[：:]?\s*(\d+)\s*/\s*(\d+)")


def week_key(now=None):
    """自然周键（周一~周日，ISO 周），如 "2026-W48"。"""
    ts = time.time() if now is None else float(now)
    iso = datetime.fromtimestamp(ts).isocalendar()
    return "{:04d}-W{:02d}".format(iso[0], iso[1])


def parse_pause_count(text):
    """任务详情 → (本周已用免费暂停次数, 上限)；无该行返回 None。"""
    m = _PAUSE_COUNT_RE.search(text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _role_of(win):
    """当前角色数据目录名（与 task_progress 同一角色维度）。"""
    return user_data.role_id_from_char_key(app_utils.char_key(win))


def claimed_this_week(win, week=None):
    """本自然周是否已领取过 300环（按角色持久化，跨重启）。"""
    try:
        entry = user_data.get_state(_CLAIM_WEEK_KEY, _role_of(win), None)
    except Exception:
        return False
    return isinstance(entry, dict) and entry.get("week") == (week or week_key())


def mark_claimed_this_week(win, week=None):
    """领取成功后记录本自然周（同一周多次写入幂等）。"""
    week = week or week_key()
    try:
        user_data.set_state(_CLAIM_WEEK_KEY,
                            {"week": week, "at": time.time()},
                            _role_of(win))
    except Exception as e:
        log(f"{TAG}领取周记录持久化失败：{e}", "WARN")


def weekly_limit_reason(win, state):
    """每周限制门：返回阻断原因，None=放行。

    - 领取（state=none）：本自然周已领取过 → 下周再领取；
    - 续跑（state=paused）：任务栏「本周免费暂停次数 X/15」已达上限
      → 本周不再续跑（超出免费额度可能收费/被拒）。
    暂停计数带周号校验：跨周后旧读数不再生效，等任务栏重新读取。
    """
    if state == "none" and claimed_this_week(win):
        return "本周已领取过300环（每周限领一次），下周再执行"
    if state == "paused":
        used = _RING_STATE.get("pause_used")
        limit = _RING_STATE.get("pause_limit") or WEEKLY_PAUSE_LIMIT
        if (_RING_STATE.get("pause_week") == week_key()
                and isinstance(used, int) and used >= limit):
            return (f"本周免费暂停次数已用完（{used}/{limit}），"
                    f"300环下周再继续")
    return None

# ---- 当前环数（用户 2026-11-28 指定路径） ----
# 任务栏 → 日常活动 → 江湖历练任务 → 历练征程 → 任务详情
# 「任务状态：目前环数：168/300」。2026-11-28 实机验证：300环运行中
# （安抚灵兽环）也能读到；运行中分组行详情只有当前环目标（赤焰妖正在
# 长安城中喷火），必须选中「历练征程」子行。任务栏打开期间自动寻路
# 不会中断（实机面板开 3s 位置仍在变化），但行走期可能撞暗雷战斗，
# 刷新前加站定门（WalkGuard：像素差分 + 坐标 OCR 复核，见 _RING_WALK）。
RING_CHILD_KEYWORD = "历练征程"
TOTAL_RINGS = 300
_RING_PROGRESS_RE = re.compile(r"目前环数\s*[：:]\s*(\d+)\s*/\s*(\d+)")
RING_DETAIL_TIMEOUT = 4.0
RING_DETAIL_POLL = 0.4
# 运行中刷新环数间隔（秒）：任务栏开关一次约 3~6s，仅用于进度展示，
# 5 分钟一次足够；开始/领取后必定校准，环数最多滞后一个周期。
RING_REFRESH_INTERVAL = 300.0
# 点过追踪链接/寻路起步后的刷新避让窗口（秒）：起步几秒内位置文字可能
# 未刷新、室内换场景过渡帧坐标静止，站定门会误判可刷新——Alt+Q 任务栏
# 开合会把刚起步的寻路打断（2026-12-30 18:55 实机：庭院打造完成 18:55:15
# 点链接 → 18:55:22 到期环数刷新 → 人物站定空等 15s 寻路停滞看门狗才
# 补点）。刷新只用于进度展示，延后到起步窗口外真正停稳的间隙。
RING_REFRESH_START_GRACE = 10.0
# 刷新前要求人物真正站定：
# 行走中开任务栏会让刷新与暗雷战斗撞车——实机 19:07 面板读到一半进
# 战斗，close 的 X 模板失配/Alt+Q 被战斗锁，任务栏残留在战斗画面中央
# （2026-11-28）。寻路中一律不刷新（不再有「超过两个刷新周期允许行走
# 期刷新」的兜底——那是同一次事故的路径），刷新延到真正停下的间隙；
# 刚点过追踪链接的 STORY_MOVE_TRACK_GRACE 秒内按移动处理（位置文字
# 刷新滞后，起步瞬间像素看似静止）。
# 站定判定用 WalkGuard 而非纯像素 PositionStillness/MoveWatch：位置
# 标签条半透明，背后世界动画会让像素差分持续超阈值（2026-12-23 实机
# 长安/洛阳等图 2.5h 只触发 2 次环数刷新，看板一直 1/300）；WalkGuard
# 像素判移动时用地图坐标 OCR 两次一致复核站定。环数刷新 5 分钟
# 最多一次，坐标复核成本可忽略。
# 刷新链路等待轮次的战斗放弃信号（2026-11-28 用户要求）：读到一半进
# 战斗时立刻停——战斗刚起 UI 未锁，X/Alt+Q 关闭成功率最高；读到面板
# 消失才关就只剩战斗中的失败回退。
RING_ABORT_BATTLE = "检测到战斗，放弃刷新"
_RING_STATE = {"no": None, "total": TOTAL_RINGS, "read_at": 0.0,
               "active": False,  # active：run_loop 运行中才允许定期刷新
               "panel_left": False, "panel_retry_at": 0.0,
               # 暂停计数（本周免费暂停次数 X/15，probe_chain 读任务详情）
               "pause_used": None, "pause_limit": WEEKLY_PAUSE_LIMIT,
               "pause_week": None,
               # 成就统计基线：已计入轮次的环数（见 _ring_stats_note）
               # role：基线持久化归属的角色（run_300huan 启动时写入）
               "stat_ring": None, "role": None}
_RING_WALK = WalkGuard()  # 站定判定：像素差分 + 坐标 OCR 复核（动画背景免疫）


def parse_ring_progress(detail_text):
    """任务详情文本 → (当前环数, 总环数)；未读到「目前环数」返回 None。"""
    m = _RING_PROGRESS_RE.search(detail_text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def chain_end_outcome(state):
    """follow 成功（追踪面板任务消失）后，任务栏复核 → 结束处理方式。

    "paused"=暂停（有环数），继续续跑、不计完成；"running"=任务仍在
    任务栏（追踪消失是过渡帧），继续跟踪；"complete"=任务栏确认无任务
    （none），计一条完整链；None=任务栏复核失败（打不开/读取失败）——
    不计完成：2026-12-30 实机 462349065 天下无贼战后血蓝全空、Alt+Q
    两次打不开任务栏，旧规则「读取失败也按完成处理」（用户 2026-11-28
    暂定）把 123/300 环的半途链记成完成并写入当天进度，后续重启全部
    被「当天进度已达上限」跳过。改为复核退避重试，仍失败不计完成、
    回主循环等待恢复（死亡/掉线恢复后任务栏可读即继续跟踪）。
    """
    if state in ("paused", "running"):
        return state
    return "complete" if state == "none" else None


def _panel_detail_text(items):
    """任务详情 OCR 行 → 拼接文本（低置信度行剔除）。"""
    return "".join(t for t, _r, s in (items or [])
                   if s >= task_panel.TASK_PANEL_MIN_OCR_SCORE)


# 300环详情内容特征词：用于确认右侧详情已刷新为 300环（区别于切页/
# 选中行瞬间残留的其它任务详情或空帧）。暂停/无任务两种详情都来自
# 同一任务说明（百年前萧家先祖…300环…萧举人）与任务状态段。
RING_DETAIL_CONTEXT = ("萧家", "萧举人", "300环", "江湖历练", "历练征程",
                       "契约录", "百兽", "灵兽真言", "目前环数", "暂停")


def _read_detail_settled(win, deadline_s=None):
    """选中分组行后轮询任务详情，直到读到暂停判据或稳定的 300环 详情。

    2026-12-31 16:16 实机：选中行后只读一次详情，切页/选中瞬间右侧
    仍为空白或上一任务详情 → 无「目前环数/暂停」被误判 none → 误走
    「本周已领取过300环」直接结束（实际暂停 191/300）。改为轮询重读
    （最长 RING_DETAIL_TIMEOUT），1x 始终无结论时 2x 放大复核一次。
    返回 (detail_text, settled)：settled=False 表示始终没读到有效
    300环 详情，调用方不得按 none 处理。
    """
    deadline = time.time() + (RING_DETAIL_TIMEOUT if deadline_s is None
                              else deadline_s)
    last = ""
    while True:
        items, _info = task_panel.read_detail_lines(win)
        text = _panel_detail_text(items)
        if any(n in text for n in PAUSED_DETAIL_NEEDLES):
            return text, True
        if text:
            same = text == last
            last = text
            # 有 300环特征且连续两次读数一致（详情刷新完成，确为无任务）
            if same and any(n in text for n in RING_DETAIL_CONTEXT):
                return text, True
        if time.time() >= deadline:
            break
        time.sleep(RING_DETAIL_POLL)
    try:
        zitems, _zinfo = task_panel.read_detail_lines_zoom(win)
    except Exception:  # noqa: BLE001 —— 放大识别失败按无结论处理
        zitems = None
    ztext = _panel_detail_text(zitems)
    if any(n in ztext for n in PAUSED_DETAIL_NEEDLES):
        return ztext, True
    if any(n in ztext for n in RING_DETAIL_CONTEXT):
        return ztext, True
    return (ztext or last), False


def _read_ring_from_child(win, prefix=TAG, abort_check=None):
    """任务栏已打开：确保分组展开 → 选中「历练征程」→ 读目前环数。

    返回 ((ring, total) | None, 描述)。调用方负责开关任务栏。运行中
    与暂停态均适用（2026-11-28 实机：运行中安抚灵兽环读到 168/300）。
    abort_check：每个等待轮次调用，True=立即放弃（战斗中刷新止损，
    见 RING_ABORT_BATTLE）；调用方负责关闭已打开的任务栏。
    """
    ok, info, _group = task_panel.ensure_group_expanded(
        win, TASK_GROUP_KEYWORD, prefix=prefix, abort_check=abort_check,
        child_keyword=RING_CHILD_KEYWORD)
    if not ok:
        return None, f"展开「{TASK_GROUP_KEYWORD}」失败：{info}"
    last = "未读到任务详情"
    for _attempt in (1, 2):
        if abort_check is not None and abort_check():
            return None, RING_ABORT_BATTLE
        rows, rinfo = task_panel.read_list_rows(win)
        if rows is None:
            last = f"读取任务列表失败：{rinfo}"
            continue
        group = task_panel.find_group_row(rows, TASK_GROUP_KEYWORD)
        child = (task_panel.first_child_row(
            rows, group, RING_CHILD_KEYWORD) if group else None)
        if child is None:
            # 缺目标子行时不轮询详情：否则「任务详情无『目前环数』」会把
            # 真实原因覆盖掉（2026-12-30 675 实机 41 次失败全被掩盖）
            last = f"未找到「{RING_CHILD_KEYWORD}」子行"
            continue
        task_panel.select_row(win, child, prefix)
        detail_last = "未读到任务详情"
        deadline = time.time() + RING_DETAIL_TIMEOUT
        while time.time() < deadline:
            if abort_check is not None and abort_check():
                return None, RING_ABORT_BATTLE
            items, dinfo = task_panel.read_detail_lines(win)
            if items is None:
                detail_last = f"读取任务详情失败：{dinfo}"
                time.sleep(RING_DETAIL_POLL)  # 面板瞬态未定位：下轮重读
                continue
            ring = parse_ring_progress(_panel_detail_text(items))
            if ring is not None:
                # 小字数字 1x OCR 偶发掉位（2026-12-23 实机 11/300 读成
                # 1/300，看板一直 1/300）：2x 放大复核一次，两份读数取
                # 较大环数（掉位只会偏小；放大读数不可用则沿用 1x）
                zitems, _zinfo = task_panel.read_detail_lines_zoom(win)
                zring = (parse_ring_progress(_panel_detail_text(zitems))
                         if zitems else None)
                if zring is not None and zring[1] == ring[1] \
                        and zring[0] > ring[0]:
                    ring = zring
                return ring, "已读到目前环数"
            detail_last = "任务详情无「目前环数」"
            time.sleep(RING_DETAIL_POLL)
        last = detail_last
    return None, last


def read_chain_progress(win, prefix=TAG):
    """任务栏 → 日常活动 → 江湖历练任务 → 历练征程，读当前环数。

    返回 ((ring, total) | None, 描述)。打开并关闭任务栏；运行中自动
    寻路不会中断（2026-11-28 实机），用于任务运行中的限频刷新。
    面板瞬态（列表未渲染/详情栏未定位）重试一次，避免一次抖动就
    错过 5 分钟刷新窗口。

    战斗止损（2026-11-28 用户要求）：每个等待轮次检查战斗线程共享
    状态，战斗中立刻放弃并关面板——战斗刚起 UI 未锁，X/Alt+Q 关闭
    成功率最高；等读到最后再关只剩战斗中的失败回退（X 模板失配、
    Alt+Q 被锁，面板残留战斗画面）。
    """
    abort = battle_lib.watch_in_battle
    last = "未读到任务栏"
    aborted = False
    for _attempt in (1, 2):
        try:
            if abort():
                last = RING_ABORT_BATTLE
                aborted = True
                break
            ok, info = task_panel.open_task_panel(
                win, prefix, abort_check=abort)
            if not ok:
                last = info
                continue
            if abort():  # 打开期间进战斗：不读列表，直接走 finally 关闭
                last = RING_ABORT_BATTLE
                aborted = True
                break
            row, info = task_panel.scan_list_for(
                win, TASK_GROUP_KEYWORD, tab=task_panel.TASK_PANEL_TAB_DAILY,
                anchors=task_panel.TASK_PANEL_DAILY_ANCHORS, prefix=prefix,
                abort_check=abort)
            if row is None:
                last = info
                if abort():  # 扫描中途进战斗：立即放弃，finally 关面板
                    last = RING_ABORT_BATTLE
                    aborted = True
                    break
            elif abort():
                last = RING_ABORT_BATTLE
                aborted = True
                break
            else:
                ring, rinfo = _read_ring_from_child(win, prefix,
                                                    abort_check=abort)
                if ring:
                    return ring, rinfo
                last = rinfo
        finally:
            # 无论 open_task_panel 返回什么都要兜底关闭：它两次 Alt+Q
            # 的投递/超时交错时可能返回 False 而面板实际已打开（投递后
            # 才进战斗同理会随后渲染出来）。残留面板会盖住屏幕中央的
            # 模板（2027-01-01 实机：门派入口的「门派」牌匾被残留
            # 任务栏挡住 → 灵力打造失败 → 误判无法提交物品结束 300环）。
            okc, cinfo = task_panel.close_task_panel(win, prefix)
            # 面板残留会遮挡后续点击/识别：标记后由 _wait_handler 限频
            # 补关（战斗中 X 模板可能失配、Alt+Q 也可能被战斗锁）
            _RING_STATE["panel_left"] = not okc
            if not okc:
                log(f"{prefix}关闭任务栏失败：{cinfo}", "WARN")
        time.sleep(RING_DETAIL_POLL)
    return None, last if aborted else f"两次读取失败：{last}"


def chain_state_in_rows(group_text, child_texts, detail_text=""):
    """任务栏行/详情文案 → "running" / "paused" / "none"。

    用户 2026-11-26 实机三态：
    - running（任务正在跑）：分组计数 [2] 且多出当前环任务子行
      （如「见多识广」），任务追踪面板显示「见多识广[江湖历练任务]」；
    - paused（任务暂停）：分组 [1] 且只有「历练征程」子行，但详情有
      「目前环数」/「暂停」；追踪面板无任务；
    - none（无任务）：分组 [1] 且只有「历练征程」子行，详情无环数/暂停。
    """
    if any(TASK_CHILD_KEYWORD not in (t or "") for t in child_texts):
        return "running"
    m = _GROUP_COUNT_RE.search(group_text or "")
    if m and int(m.group(1)) >= 2:
        return "running"
    if any(n in (detail_text or "") for n in PAUSED_DETAIL_NEEDLES):
        return "paused"
    return "none"


def probe_chain(win, prefix=TAG):
    """读取任务栏（列表 + 分组详情 + 历练征程详情）：三态 + 当前环数。

    返回 (state, ring, total, 描述)：state None = 读取失败；无任务时
    ring=0（total=300）；暂停/运行且读到环数时 ring/total 为详情值。
    """
    ok, info = task_panel.open_task_panel(win, prefix)
    if not ok:
        # open_task_panel 返回 False 不代表面板一定关着（两次 Alt+Q 的
        # 投递/超时交错可能把面板打开后返回失败）：同样兜底关一次并
        # 登记残留，避免残留面板一路挡到后续打造/门派牌匾模板。
        okc, cinfo = task_panel.close_task_panel(win, prefix)
        _RING_STATE["panel_left"] = not okc
        if not okc:
            log(f"{prefix}关闭任务栏失败：{cinfo}", "WARN")
        return None, None, None, f"打开任务栏失败：{info}"
    try:
        group, children, info = _panel_rows(win, prefix)
        if group is None:
            return None, None, None, (
                f"日常活动页未找到「{TASK_GROUP_KEYWORD}」：{info}")
        child_texts = [r["text"] for r in children]
        # running 由「子行多出当前环任务 / 分组计数 ≥2」直接判定，不点分组
        # 行：分组行点击是展开/折叠开关，已展开时这次「选中」会把分组折叠，
        # ensure_group_expanded 随后只能看到 collapsed 再点图标重开——
        # 每轮探测多一次折叠/展开，日志也误导成「本来折叠」
        # （2026-11-28 实机 22:05:52 选中 → 22:05:54 判折叠 → 点图标展开）。
        # running 不看详情；只有 paused/none 需要分组详情里的
        # 「目前环数」「暂停」区分（用户 2026-11-26 实机暂停截图）。
        detail_text = ""
        detail_read = False
        state = chain_state_in_rows(group["text"], child_texts)
        if state != "running":
            # 选中分组行，确保右侧详情显示的是 300环（面板可能记住别的
            # 选中行）；已展开时这次点击会把分组折叠，paused 分支随后由
            # _read_ring_from_child 重新展开，不做额外处理。
            task_panel.select_row(win, group, prefix)
            detail_text, settled = _read_detail_settled(win)
            detail_read = True
            state = chain_state_in_rows(group["text"], child_texts,
                                        detail_text)
            if state == "none" and not settled:
                # 详情未刷新/读不到有效内容：不能按「无任务」处理（每周
                # 限制会据此误判本周已领取直接结束），交上层稍后重试
                log(f"{prefix}任务详情未读到有效内容（可能仍在刷新），"
                    "状态不确定，稍后重试", "WARN")
                return None, None, None, "任务栏详情读取失败"
        # 暂停计数（本周免费暂停次数 X/15）：与状态判定同一份分组详情，
        # 读到即刷新；周号随读数记录，跨周后旧值不参与续跑限制判定。
        pause = parse_pause_count(detail_text)
        if pause is not None:
            _RING_STATE.update(pause_used=pause[0], pause_limit=pause[1],
                               pause_week=week_key())
        ring = total = None
        if state == "none":
            ring, total = 0, TOTAL_RINGS
        elif state in ("paused", "running"):
            ring_info, rinfo = _read_ring_from_child(win, prefix)
            if ring_info:
                ring, total = ring_info
            else:
                log(f"{prefix}当前环数读取失败：{rinfo}", "WARN")
        if not detail_read:
            detail_desc = "未读（子行/计数已判 running）"
            pause_desc = "未读（running 不读详情）"
        else:
            detail_desc = ("含环数/暂停"
                           if any(n in detail_text
                                  for n in PAUSED_DETAIL_NEEDLES)
                           else "无环数/暂停")
            pause_desc = (f"{pause[0]}/{pause[1]}" if pause else "未读到")
        log(f"{prefix}任务栏判定：分组「{group['text']}」"
            f"子行 {child_texts or '无'}，详情{detail_desc} → {state}；"
            f"当前环数 "
            f"{f'{ring}/{total}' if ring is not None else '未知'}；"
            f"免费暂停次数 {pause_desc}", "SYS")
        return state, ring, total, "任务栏状态读取完成"
    finally:
        okc, cinfo = task_panel.close_task_panel(win, prefix)
        _RING_STATE["panel_left"] = not okc
        if not okc:  # 面板残留：_wait_handler 限频补关
            log(f"{prefix}关闭任务栏失败：{cinfo}", "WARN")


def probe_chain_state(win, prefix=TAG):
    """兼容旧调用：只返回 (三态, 描述)（详见 probe_chain）。"""
    state, _ring, _total, info = probe_chain(win, prefix)
    return state, info


def _publish_ring(win, ring, total=None, chains_done=None):
    """更新当前环数：内存 + 持久化（看板进度）+ 悬浮层进度行。

    返回是否采纳该读数。环数回退（新读数 < 当前显示环数）按 OCR 掉位
    抖动忽略，不覆盖展示与进度（2026-12-23 实机 1x 小字把 11/300 读成
    1/300）；新链重开由 run_loop 领取后清空 no 显式放行。
    """
    if ring is not None:
        cur = _RING_STATE.get("no")
        if cur is not None and int(ring) < int(cur):
            log(f"{TAG}环数读数回退（{cur} → {ring}，疑似 OCR 掉位），忽略",
                "WARN")
            return False
        _RING_STATE["no"] = int(ring)
    if total:
        _RING_STATE["total"] = int(total)
    no, tot = _RING_STATE["no"], _RING_STATE["total"] or TOTAL_RINGS
    debug_overlay.set_progress(f"{no if no is not None else '--'}/{tot}")
    if ring is not None:
        _RING_STATE["read_at"] = time.time()
        app_utils.ring_progress_set(win, MODE_NAME, no, tot,
                                    chains_done=chains_done)
    return True


# ---- 成就统计：300环轮次按环数计（用户 2026-12-04） ----
# 任务栏「目前环数」每前进一环计一次轮次（效率口径 = 环/h）。读数来自
# 固定周期的任务栏检查（领取校准 / 运行中 RING_REFRESH_INTERVAL 刷新 /
# 跟踪间隙复核），不新增截图。首次读数只建基线不计（中途接管不把
# 接手前的环数算给本次运行）；新链领取由 _ring_stats_reset 显式重建
# 基线；环数回退一律视为读数抖动（OCR 掉位）不计也不改基线——否则
# 一次误读会把后续环数变化放大成成百上千环。
#
# 基线跨进程持久化（2026-12-09 用户实机）：任务进程被停止/重启时内存
# 基线随进程丢失，重启后首次读数被当成新基线，重启前未刷新的环数全部
# 白丢——当天 1→133 环连续推进只记到 60 次（其中一段 28→64 环的运行
# 在 5 分钟刷新前被停掉，整段 36 环丢失）。基线按角色写 state.json，
# 重启后继续累计；已标记 done 的基线遇到更小读数（外部/手动领取的新链）
# 重建基线，防整条新链被当成回退抖动一条不记。回退仍不重建基线。

_RING_STATS_KEY = "sanbaihuan_stat_ring"  # {"ring": N, "done": bool}


def _ring_stats_saved(role):
    """持久化基线 → {"ring", "done"}；无记录/损坏/无角色返回 None。"""
    if not role:
        return None  # 单测/未初始化：不读写持久化
    try:
        entry = user_data.get_state(_RING_STATS_KEY, role, None)
    except Exception:
        return None
    if not isinstance(entry, dict):
        return None
    try:
        ring = int(entry.get("ring") or 0)
    except (TypeError, ValueError):
        return None
    return {"ring": ring, "done": bool(entry.get("done"))} if ring > 0 else None


def _ring_stats_save(role, ring, done=False):
    """写持久化基线（按角色 state.json，跨任务进程重启续计）。"""
    if not role:
        return
    try:
        user_data.set_state(_RING_STATS_KEY,
                            {"ring": int(ring), "done": bool(done)}, role)
    except Exception as e:
        log(f"{TAG}成就基线持久化失败：{e}", "WARN")


def _ring_stats_clear(role):
    """清除持久化基线（新链领取时调用）。"""
    if not role:
        return
    try:
        user_data.set_state(_RING_STATS_KEY, None, role)
    except Exception as e:
        log(f"{TAG}成就基线清理失败：{e}", "WARN")


def _ring_stats_note(ring):
    """读到当前环数：较上次前进 N 环 → 记 N 次轮次（n≤0 不参与）。"""
    try:
        ring = int(ring or 0)
    except (TypeError, ValueError):
        return
    if ring <= 0:  # 0/None = 无任务读数：链完成由 _ring_stats_complete 结算
        return
    role = _RING_STATE.get("role")
    prev = _RING_STATE.get("stat_ring")
    if prev is None:
        saved = _ring_stats_saved(role)
        if saved and saved["done"] and ring < saved["ring"]:
            # 上一条链已结算（done）而当前读数更小：外部/手动领取了新链，
            # 重建基线（否则新链整条被当成回退抖动，一条不记）。
            _RING_STATE["stat_ring"] = ring
            _ring_stats_save(role, ring)
            return
        prev = saved["ring"] if saved else None
        if prev is not None:
            _RING_STATE["stat_ring"] = prev  # 跨重启续计：从上次基线累计
    if prev is None:
        _RING_STATE["stat_ring"] = ring  # 首次/新链基线，不计
        _ring_stats_save(role, ring)
        return
    if ring <= prev:
        return  # 同环重复读；回退=读数抖动（新链走 _ring_stats_reset）
    _RING_STATE["stat_ring"] = ring
    _ring_stats_save(role, ring)
    debug_overlay.record_rounds(ring - prev)


def _ring_stats_reset():
    """新链领取（环数从 1/300 重开）：成就基线随新链重建，清空当前环数
    （允许新链读数 1/300 小于上一条链的末环数，不被回退守卫拦下）。"""
    _RING_STATE["stat_ring"] = None
    _RING_STATE["no"] = None
    _ring_stats_clear(_RING_STATE.get("role"))


def _ring_stats_complete():
    """链已跑完：补计上次读数到第 300 环的剩余环数（含结束的当前环）。

    例：最后读到 168/300 → 链跑完补计 300-168+1=133 环；最后读到
    300/300（末环进行中）→ 补计 1 环。置信完成（任务栏 none）才调用。
    基线持久化后，本进程未读到环数（启动探测失败但跟踪跑完）时用持久化
    基线结算；已 done 的基线（同一链跨重启的重复完成路径）不重复补计。
    """
    role = _RING_STATE.get("role")
    saved = _ring_stats_saved(role)
    if saved and saved["done"]:
        return  # 已结算过的链（跨重启重复完成路径）：不重复补计
    prev = _RING_STATE.get("stat_ring")
    if prev is None:
        prev = saved["ring"] if saved else None
    if not prev:
        return  # 本次会话从未读到环数：无从计算，不补计
    _RING_STATE["stat_ring"] = TOTAL_RINGS
    _ring_stats_save(role, TOTAL_RINGS, done=True)
    debug_overlay.record_rounds(TOTAL_RINGS - int(prev) + 1)


def _reclick_track_after_refresh(win):
    """环数刷新（Alt+Q 任务栏开合）后立即补点追踪链接恢复寻路。

    刷新恰在点完追踪链接后触发时（2026-12-30 18:55 实机：庭院打造完成
    18:55:15 点链接 → 18:55:22 环数刷新 → 站定空等 15s 寻路停滞看门狗
    才补点），任务栏开合后人物站定没有自动续走；刷新读完关面板后立即
    补点一次追踪链接，起步寻路不空等 15s（与打造完成补点
    _reclick_track_after_craft 同一手法）。无追踪任务（剧情过渡
    waiting_tracker）/战斗中不点，失败只记 INFO 交看门狗兜底。
    返回是否已点击。
    """
    if win is None or battle_lib.watch_in_battle():
        return False
    try:
        ok, info = task_tracker.track_task(
            win, TASK_TITLE, green_picker=_give_link_picker)
    except Exception as e:  # noqa: BLE001 —— 补点失败交看门狗兜底
        log(f"{TAG}环数刷新后补点追踪链接异常: {e}", "WARN")
        return False
    if ok:
        app_utils.mark_track_walk()
        log(f"{TAG}环数刷新后已补点追踪链接恢复寻路", "SYS")
    else:
        log(f"{TAG}环数刷新后补点追踪链接未执行：{info}", "INFO")
    return ok


def _ring_refresh_tick(win, items, img):
    """运行中限频从任务栏刷新当前环数（用户 2026-11-28 指定路径）。

    只在安全帧执行：非战斗、无标准对话框、无居中对话框文本（300环 NPC
    对话常无标准边框，靠 OCR 行判断）、对话框选项点击后的 UI 避让窗口
    已结束（点选项可能触发进战斗/切场景，300环「我来助你平静。」点完
    2s 后投递 Alt+Q 恰逢进战斗，2026-12-23 实机）、人物真正站定
    （WalkGuard 像素差分 + 坐标 OCR 复核，防暗雷战斗撞车且免疫背景动画
    误判）；小游戏/给与面板已在 _wait_handler 前序分支处理，不会走到这里。
    刷新完成关面板后立即补点追踪链接（_reclick_track_after_refresh），
    不空等 15s 寻路停滞看门狗。
    返回 True = 本帧执行了刷新（follow 跳过本帧识别）。
    """
    if not _RING_STATE.get("active"):
        return False
    now = time.time()
    if now - _RING_STATE["read_at"] < RING_REFRESH_INTERVAL:
        return False
    # 对话框选项刚点过：选项可能触发进战斗/切场景（开战选项给更长窗口），
    # 过渡期内不投递 Alt+Q 打开任务栏；窗口结束且战斗未起再正常刷新。
    if option_click_grace_left(now) > 0:
        return False
    # 刚点过追踪链接/手动寻路起步：起步窗口内不刷新（见
    # RING_REFRESH_START_GRACE），避免 Alt+Q 打断刚起步的寻路。
    if app_utils.track_walk_idle_seconds() < RING_REFRESH_START_GRACE:
        return False
    if battle_lib.watch_in_battle() or is_in_battle_frame(img):
        return False
    if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        return False
    # 300环 NPC 对话框常无标准边框：用居中区的长文本行（≥8 字）判在场；
    # 世界 NPC 名/飘字多为短词，不拦（否则几乎永远刷不到环数）。
    if any(score >= 0.8 and rect[0] >= task_tracker.PANEL_MAX_X
           and len((txt or "").strip()) >= 8
           for txt, rect, score in (items or [])):
        return False  # 居中对话框/面板文本在场：本帧不抢任务栏
    # 站定门（2026-11-28 实机事故：行走中开任务栏，读到一半进暗雷战斗，
    # close 的 X 模板失配/Alt+Q 被战斗锁，任务栏残留在战斗画面中央）：
    # WalkGuard 判定站定（像素静止，或像素被背景动画干扰时坐标 OCR 两次
    # 一致复核）；刚点过追踪链接的 STORY_MOVE_TRACK_GRACE 秒内按移动处理。
    # 寻路中一律不刷新，兜底延到真正停下的间隙。
    # quick_verify=True：环数刷新 5 分钟才触发一次，首帧即坐标复核（两次
    # 读数一致 ≥1.2s 即站定），不必再等 3s 移动计时——300环 站定无对话
    # 间隙很短，等满会被对话帧挤掉。
    if _RING_WALK.walking(win, img=img, quick_verify=True) is not False:
        return False
    _RING_STATE["read_at"] = now  # 无论成败都等下一个周期
    ring, info = read_chain_progress(win, prefix=TAG)
    if ring:
        # 读数回退（疑似 OCR 掉位）已在 _publish_ring 记 WARN 并忽略
        if _publish_ring(win, ring[0], ring[1]) is not False:
            _ring_stats_note(ring[0])  # 成就：环数前进计入轮次（效率 = 环/h）
            log(f"{TAG}环数刷新：{ring[0]}/{ring[1]}", "SYS")
    else:
        log(f"{TAG}环数刷新失败：{info}", "WARN")
    # 面板开关后重建站定基线（close 点击也会造成位置区外的画面变化）
    _RING_WALK.reset()
    _reclick_track_after_refresh(win)
    return True


def _ring_panel_cleanup_tick(win):
    """补关残留任务栏（限频 10s；正常零开销）。

    刷新/复核在战斗边缘关面板可能失败（X 模板失配、Alt+Q 被战斗锁），
    面板会盖住画面中央。战斗中 _wait_handler 不会被调用，战斗结束的
    首个内层轮询在这里补关。返回 True = 本帧执行了补关（帧已过期）。
    """
    if not _RING_STATE.get("panel_left"):
        return False
    now = time.time()
    if now - _RING_STATE.get("panel_retry_at", 0.0) < 10.0:
        return False
    _RING_STATE["panel_retry_at"] = now
    ok, info = task_panel.close_task_panel(win, TAG)
    if ok:
        _RING_STATE["panel_left"] = False
        log(f"{TAG}残留任务栏已补关", "SYS")
    else:
        log(f"{TAG}残留任务栏补关失败：{info}", "WARN")
    return True


def track_state(win, prefix=TAG):
    """单帧判定追踪面板：任务是否存在 + 是否有可点绿字行。

    返回 (has_task, has_green_link)；截图失败返回 None。用户 2026-11-26
    实机「已领取」帧：标题「见多识广[江湖历练任务]」非绿、任务内容
    「老贾见多识广，前往拜访一下…」为绿色可点行；有绿字 = 任务可直接
    跟踪；无绿字（暂停/待续跑）才需要回萧举人点续跑。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return None
    items, img_np = task_tracker.ocr_track(img)
    if not task_tracker.has_task_in(items, img_np, TASK_TITLE):
        return (False, False)
    xmax = task_tracker.panel_row_xmax(img_np)
    for _txt, rect, score in items:
        if score >= 0.55 and rect[0] < xmax \
                and task_tracker.is_green_text(img_np, rect):
            return (True, True)
    return (True, False)


def _walk_to_xiao(win, prefix=TAG):
    """洛阳小地图 → 勾普通 → 点萧举人 → 取消普通。返回 (ok, 描述)。

    用户 2026-11-26 规则：勾选「普通」显示萧举人绿字后点击，点击完立即
    取消勾选（勾选状态会吃其它点击，不能残留）。坐标点击走
    map_nav 标定（悬停校验，等同点击小地图 NPC 点位）；keep_putong
    跳过开图后的统一取消，交给本函数在点击后取消。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过萧举人领取"

    def _on_map_open():
        ok, info = map_nav.set_minimap_putong_filter(
            win, True, log_fn=lambda m: log(f"{prefix}{m}", "INFO"))
        if not ok:
            log(f"{prefix}勾选「普通」筛选失败：{info}", "WARN")

    ok, info, _pt = map_nav.start_navigation(
        win, CLAIM_MAP, CLAIM_NPC_POS[0], CLAIM_NPC_POS[1],
        log_fn=lambda m: log(f"{prefix}[地图] {m}", "INFO"),
        on_map_open=_on_map_open, keep_putong=True)
    if not ok:
        return False, f"导航到{CLAIM_MAP}萧举人失败：{info}"
    # 点击萧举人后立即取消「普通」筛选（用户规则）：此时人物已开始
    # 自动寻路，地图保持打开，取消勾选不影响寻路
    ok2, info2 = map_nav.set_minimap_putong_filter(
        win, False, log_fn=lambda m: log(f"{prefix}{m}", "INFO"))
    if not ok2:
        log(f"{prefix}取消「普通」筛选失败：{info2}", "WARN")
    log(f"{prefix}已点击洛阳萧举人 {CLAIM_NPC_POS}，自动寻路中", "SYS")
    return True, f"已点击{CLAIM_MAP}萧举人 {CLAIM_NPC_POS}"


def week_done_in_items(items):
    """对话区 OCR 行是否出现「本周已经完成江湖历练」提示。

    整句 norm_text（去标点）后模糊匹配（OCR 偶有漏字）；萧举人正常
    领取/续跑选项文案不含该句，不会误命中。
    """
    return _norm_dialog_present(items, WEEK_DONE_DIALOG_TEXT)


def _log_week_done(prefix=TAG):
    """本周已完成提示的统一日志（各检测点共用）。"""
    log(f"{prefix}检测到「{WEEK_DONE_DIALOG_TEXT}」："
        f"本周300环已完成，不再领取", "SYS")


def _wait_npc_dialog(win, prefix=TAG, timeout=DIALOG_WAIT_TIMEOUT):
    """等待萧举人对话框自动弹出：立绘模板命中后 OCR 对话区。

    返回 (items, img_np)；命中本周已完成提示返回 WEEK_DONE_INFO；
    超时返回 None。对话框无标准边框（见模块注释），立绘模板是稳定
    在场信号；OCR 只在立绘命中后执行（行走期零 OCR）。立绘未命中但
    标准对话框模板命中时按 WEEK_DONE_CHECK_INTERVAL 限频 OCR 补查——
    本周提示是无选项标准对话框（实机模板分 0.989），立绘可能被其
    遮挡；正常寻路期无标准对话框，不付 OCR 成本。
    """
    deadline = time.time() + timeout
    last_std_check = 0.0
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(DIALOG_POLL_INTERVAL)
            continue
        bgr = game_map.bgr_frame(img)
        score, _pt = game_map.best_match_np(
            bgr, NPC_FACE_ICON, region=NPC_FACE_REGION)
        face = score >= NPC_FACE_THRESHOLD
        if not face:
            now = time.time()
            if now - last_std_check < WEEK_DONE_CHECK_INTERVAL:
                time.sleep(DIALOG_POLL_INTERVAL)
                continue
            last_std_check = now
            if dialog_frame_score(bgr) < DIALOG_FRAME_THRESHOLD:
                time.sleep(DIALOG_POLL_INTERVAL)
                continue
        items, img_np = game_map.ocr_region(
            img, task_tracker.DIALOG_REGION)
        if week_done_in_items(items):
            _log_week_done(prefix)
            return WEEK_DONE_INFO
        if face:
            log(f"{prefix}萧举人对话框已出现（立绘匹配 {score:.2f}）", "SYS")
            return items, img_np
        time.sleep(DIALOG_POLL_INTERVAL)
    return None


def _wait_option_clickable(win, needles, prefix=TAG,
                           timeout=CLAIM_CLICK_TIMEOUT):
    """短轮询：对话框内目标绿色选项可点击（OCR 命中）即返回帧。

    命中本周已完成提示返回 WEEK_DONE_INFO（见 week_done_in_items）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(CLAIM_CLICK_POLL)
            continue
        items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if week_done_in_items(items):
            _log_week_done(prefix)
            return WEEK_DONE_INFO
        if claim_flow.find_claim_option(items, img_np, needles) is not None:
            return items, img_np
        time.sleep(CLAIM_CLICK_POLL)
    return None


def _click_dialog_option(win, needles, cache_key, prefix=TAG):
    """等待并点击对话框目标选项；成功后关闭地图。返回 (ok, 描述)。

    游戏回复本周已完成提示时返回 (False, WEEK_DONE_INFO)——本周不再
    领取/续跑，由调用方补记周记录并结束本次 300环。
    """
    frame = _wait_npc_dialog(win, prefix)
    if frame == WEEK_DONE_INFO:
        return False, WEEK_DONE_INFO
    if frame is None:
        return False, f"{DIALOG_WAIT_TIMEOUT:.0f}s 内未出现萧举人对话框"
    items, img_np = frame
    if claim_flow.find_claim_option(items, img_np, needles) is None:
        frame = _wait_option_clickable(win, needles, prefix)
        if frame == WEEK_DONE_INFO:
            return False, WEEK_DONE_INFO
        if frame is None:
            return False, "萧举人对话中未找到目标选项"
        items, img_np = frame
    ok = claim_flow.click_claim_option(
        win, items, img_np, needles=needles, prefix=prefix,
        cache_key=cache_key)
    if not ok:
        return False, "点击萧举人对话选项失败"
    # 选项已点、任务开始：关闭残留地图（点击小地图点位后地图保持打开）。
    # 跨图路线经世界地图点标签开的场景小地图：点标签不会关闭世界地图
    # （2026-12-21 用户实机确认），小地图关掉后世界地图仍留在屏上——
    # 须一并关闭（小地图在上层先关，世界地图后关）；同图路线未开过
    # 世界地图，quiet 下无日志。
    close_ok, close_info = game_map.close_mini_map(win, quiet=True)
    if not close_ok and "关闭失败" in close_info:
        log(f"{prefix}关闭洛阳小地图失败（忽略）：{close_info}", "WARN")
    close_ok_w, close_info_w = game_map.close_world_map(win, quiet=True)
    if not close_ok_w and "关闭失败" in close_info_w:
        log(f"{prefix}关闭世界地图失败（忽略）：{close_info_w}", "WARN")
    return True, "已点击萧举人对话选项"


def _wait_tracked(win, prefix=TAG, timeout=TRACK_VERIFY_TIMEOUT):
    """等待 300环任务出现在任务追踪面板。返回 (ok, 描述)。

    每轮只截一帧：追踪面板与对话框区共用。领取选项已点但游戏回复
    本周已完成提示（标准对话框，本地周记录可能缺失）时，返回
    (False, WEEK_DONE_INFO)，不空等满超时。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is not None:
            items, img_np = task_tracker.ocr_track(img)
            if task_tracker.has_task_in(items, img_np, TASK_TITLE):
                return True, "任务已进入追踪面板"
            if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
                ditems, _ = game_map.ocr_region(
                    img, task_tracker.DIALOG_REGION)
                if week_done_in_items(ditems):
                    _log_week_done(prefix)
                    return False, WEEK_DONE_INFO
        time.sleep(TRACK_VERIFY_POLL)
    return False, f"{timeout:.0f}s 内任务未出现在追踪面板"


# 千古一题追踪行前缀标记（2026-11-28 用户反馈，见 _track_sig_key）：
# 追踪行「<NPC名>正到处找饱学之士回答他的千古谜题，前往一试吧！」，
# 行首 NPC 名是本环唯一可变部分（灵儿/马面…）。
QUIZ_TRACK_MARKER = "正到处找"
# 灵心巧手追踪行前缀标记（2026-12-04 用户实机，见 _track_sig_key）：
# 追踪行「<NPC名>收藏了神秘宝贝，过去打听一下吧！。」——环名不在正文，
# 行首 NPC 名是本环唯一可变部分（飞龙神兵→灵兽大仙→顶天柱…）。默认
# 标题+首行签名相似度 0.818 被当 OCR 抖动过滤，任务推进后不点新链接，
# 人物站定不动（2026-12-04 21:38 实机：灵兽大仙腿空等 ~2 分钟）。
LINGXIN_TRACK_MARKER = "收藏了神秘宝贝"
# 天下无贼追踪行标记（2026-12-10 用户实机，见 _track_sig_key）：
# 追踪行「<受害者名>频频遭贼骚扰，过去查探一下。」——连环两个天下无贼
# 环只换行首受害者名（云紫仙→凤姑娘），默认标题+首行签名相似度 0.88
# ≥ 0.8 被当 OCR 抖动过滤：战斗结束后任务已变到凤姑娘，follow 不点
# 新链接，人物站定约 2 分钟（17:02:56 战斗结束 → 17:05:01 才恢复）。
TXWZ_TRACK_MARKER = "遭贼骚扰"

# ---- 给与目标「同环记忆」（2026-12-06 实机 18:34 签名翻转教训）----
# 追踪面板半透明渲染 + 行走背景/对话框压暗时，「…并将其交给长」/下一行
# 「寿老人」的 OCR 拆行/合行逐帧变化：逐行解析有时拿到目标首字（长），
# 有时子句在「交给」处截断、名字整段落到下一行 → 解析为空。旧逻辑在
# 解析为空时退回默认签名（标题+首行），与「环名|目标」相似度仅 ~0.29，
# follow 误判任务变化重按链接；每次点链接前都跑背包预检，18:34:13/16/
# 23/25 连查四次，第四次恰逢 NPC 对话框弹出、悬停读不到物品名，被当成
# 「背包没有」误去庭院打造。
# 现改为同环记忆：目标读出时记录（物品文案, 目标）；未读出时物品文案
# 相近就沿用记忆目标，只有物品文案明显不同（新环）才退回默认签名。
# 目标读法长短翻转（长↔长寿老人）按同一目标处理（保留首次读法）。
# 每轮 _follow_300huan 起点清空（_reset_give_target_mem），防跨轮污染。
_GIVE_TARGET_MEM = {"item": "", "target": ""}
_GIVE_ITEM_SIMILAR_RATIO = 0.8   # 物品文案相似阈值（同 follow 签名口径）
_GIVE_ITEM_PREFIX_MIN = 6        # 共同前缀字符数（截断/尾部拼接仍判同一件）


def _reset_give_target_mem():
    """清空给与目标记忆（每轮 follow 起点调用，防跨轮/跨链污染）。"""
    _GIVE_TARGET_MEM.update(item="", target="")


def _give_item_similar(a, b):
    """物品文案是否同一件（目标记忆门控）：前缀关系或相似度 ≥0.8。

    截断/换行时物品名只是少尾巴（「属性13的炼妖」/「属性13的炼妖石」），
    或尾部被世界浮名拼接（「属性13的炼妖寿老人…」）——前缀关系都放过；
    尾部拼接导致两串不是完整前缀关系时，共同前缀 ≥6 字同样判同一件
    （不同物品的前缀差异落在「属性13的」之后，共同前缀只有 5 字）。
    不同物品（忆梦符 vs 炼妖石）相似度低，判为换环，不沿用上一环目标。
    一方为空（物品行未读出）按无法判定处理（沿用记忆）。
    """
    a = norm_text(a or "")
    b = norm_text(b or "")
    if not a or not b:
        return True
    if a.startswith(b) or b.startswith(a):
        return True
    if min(len(a), len(b)) >= _GIVE_ITEM_PREFIX_MIN \
            and a[:_GIVE_ITEM_PREFIX_MIN] == b[:_GIVE_ITEM_PREFIX_MIN]:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() \
        >= _GIVE_ITEM_SIMILAR_RATIO


def _give_target_related(a, b):
    """两个目标读法是否同一目标（一方是另一方前缀：长/长寿老人）。"""
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


def _stable_give_target(items, text):
    """给与目标稳定读取（同环记忆，见 _GIVE_TARGET_MEM 说明）。

    目标读出：与记忆目标前缀兼容且物品文案相近 → 同一目标的部分读法，
    保留记忆值（长↔长寿老人不翻转）；否则更新记忆（换目标/换环）。
    目标未读出：物品文案相近或本帧物品缺失 → 用记忆目标；物品文案
    明显不同（新环）→ 清空记忆目标，返回空串（调用方退回默认签名，
    让 follow 照常点新链接）。
    """
    target = parse_give_target_from_items(items)
    item = parse_required_item(text)
    mem = _GIVE_TARGET_MEM
    if target:
        if mem["target"] and _give_item_similar(item, mem["item"]) \
                and _give_target_related(target, mem["target"]):
            return mem["target"]
        mem.update(item=item, target=target)
        return target
    if mem["target"] and _give_item_similar(item, mem["item"]):
        return mem["target"]
    if item and not _give_item_similar(item, mem["item"]):
        mem.update(item=item, target="")
    return ""


# 任务块 2x 放大重识别（面板 OCR 漏检兜底）：共享缓存在
# task_tracker.ocr_task_block_zoom_cached（按帧对象 + 任务块裁剪像素
# 复用，日志统一在缓存内按 10s 节流打一条，此处不重复打）。


def _task_block_zoom_items(img_np):
    """任务块 2x 放大重识别（面板 OCR 漏检兜底），返回全帧坐标 items。

    2026-12-15 实机（千古一题）：追踪正文压在明亮柳树上，区域快引擎
    只读出标题行「千古一题[江湖历练任务]」，正文三行整段漏检——
    track_state 报「绿字未渲染」，签名恒空（「千古一题|目标名」取不到
    目标），follow 外层空签名分支静默等待不点链接，人物原地站定
    >3 分钟（follow 超时 1800s 才结束）。任务块 2x 放大 + ocr_zoom
    同帧读全 4 行（置信度 0.98~1.0，见 task_tracker.ocr_task_block_zoom）。
    共享缓存按任务块裁剪像素复用：面板像素未变的多个新帧只做一次
    2x OCR（~0.17s）。
    不可用/异常返回 []（调用方按原语义退化为「内容不可读」）。
    """
    if img_np is None:
        return []
    try:
        return task_tracker.ocr_task_block_zoom_cached(
            img_np, log_prefix=TAG)
    except Exception as e:
        log(f"{TAG}任务块放大重识别异常: {e}", "WARN")
        return []


def _track_sig_key(items, img_np):
    """300环文本签名（带回退）：正常读取为空时用任务块 2x 重识别。

    2026-12-15 实机（千古一题）：追踪正文压在明亮柳树上被区域快引擎
    整段漏检（只剩标题行），签名恒空——follow 外层 `if not sig:` 分支
    不点击、不作变化信号，静默空等到 1800s 超时，人物站定 >3 分钟。
    2x 重识别（见 _task_block_zoom_items）读全后按正常规则出签名；
    两轮都读不出仍返回空串（过渡帧语义不变，见 _track_sig_key_items）。
    """
    key = _track_sig_key_items(items, img_np)
    if key:
        return key
    zitems = _task_block_zoom_items(img_np)
    if zitems:
        return _track_sig_key_items(zitems, img_np)
    return ""


def _track_sig_key_items(items, img_np):
    """300环文本签名：拜访/答题类环取「环名 + 环名前的目标名」。

    2026-11-27 实机（见多识广环）：任务推进只改追踪首行行首的 NPC 名
    （女儿国国王→灵儿→仙女），「见多识广，前往拜访一下，增加江湖见闻」
    恒定——默认「标题+首行」签名 22 字里只差 2~5 字，相似度
    0.818（女儿国国王→灵儿）/0.909（灵儿→仙女）≥ follow 默认 0.8 阈值，
    被当 OCR 抖动过滤、不点新链接：20:42:41 任务已变「灵儿」，20:43:11
    才由 15s 寻路停滞看门狗补点，下一腿「仙女」再等 15s（用户实机
    反馈「任务追踪变化后没有立刻寻路」）。只比较目标名后：目标切换
    相似度 0.667 ≤ 阈值检出，单字误读 0.833 ≥ 阈值仍过滤（不重复点击）。

    2026-11-28 用户反馈（千古一题）：追踪行「X正到处找饱学之士回答他
    的千古谜题，前往一试吧！」连环两个同型环只差行首 NPC 名（灵儿/
    马面…），默认签名相似度 0.82~0.89 ≥ 0.8 同样被过滤、等 15s 看门狗；
    且半行过渡帧（如实机「…江湖历练任务孤」）与全行签名互相翻转会把
    同一条链接连点两次（20:46:19/21 实机）。签名只取目标名：目标切换
    立即检出；行首名未读出（过渡帧）返回空串——不作变化信号也不点击，
    等下一轮复读。

    2026-12-04 用户实机（灵心巧手）：追踪行「X收藏了神秘宝贝，过去
    打听一下吧！。」环名不在正文，行首 NPC 名频繁变化（飞龙神兵→
    灵兽大仙→顶天柱…），默认签名相似度 0.818 同样被当抖动过滤——
    任务已变灵兽大仙、追踪链接可点，人物却站定不动约 2 分钟。按
    标记词取行首 NPC 名后：名称切换立即检出，标点/单字抖动仍过滤；
    行首名未读出返回空串，等下一轮复读。

    2026-12-05 用户实机（给与环「没有寻路」）：给完「天书残卷一或二
    →阎罗王」后，下一环同样要天书残卷一或二、只换目标（张小虎）；
    默认签名（标题+首行）止于物品名，两环签名完全相同 → follow 不点
    新链接，人物站定约 2.5 分钟。给与环签名改为「环名|给与目标」——
    目标名常在「并将其交给」后换行，只读到首 1~2 字也足以检出切换。

    2026-12-10 用户实机（天下无贼连环）：追踪行「<受害者名>频频遭贼
    骚扰，过去查探一下。」，连环两个天下无贼环只换行首受害者名
    （云紫仙→凤姑娘），默认标题+首行签名相似度 0.88 ≥ 0.8 被当 OCR
    抖动过滤：第一场战斗结束（17:02:56）任务已推进到凤姑娘，follow
    不点新链接，人物站定到 17:05:01 才因对话框出现恢复。签名按
    「天下无贼|受害者名」后切换立即检出；频字数/行尾截断抖动仍过滤；
    行首名未读出返回空串，等下一轮复读。

    其余未列标记词的环（挖宝等）沿用默认标题+首行签名，行为不变。
    """
    task = task_tracker.find_task(
        task_tracker.group_tasks(items, task_tracker.panel_row_xmax(img_np)),
        TASK_TITLE)
    if task is None:
        return ""
    title = norm_text(task["title"])
    ring = title.replace(norm_text(TASK_TITLE), "")
    body = norm_text(task["lines"][0][0]) if task["lines"] else ""
    if ring and ring != title and ring in body:
        target = body.split(ring, 1)[0]
        if target:
            return norm_text(f"{ring}|{target}")
    if "千古" in ring:  # 千古一题：正文不含环名，按标记词取行首 NPC 名
        target = body.split(QUIZ_TRACK_MARKER, 1)[0]
        if target and target != body:
            return norm_text(f"千古一题|{target}")
        return ""
    if "灵心巧手" in ring:  # 灵心巧手：正文不含环名，行首 NPC 名是变量
        target = body.split(LINGXIN_TRACK_MARKER, 1)[0]
        if target and target != body:
            return norm_text(f"灵心巧手|{target}")
        return ""
    if "天下无贼" in ring:  # 天下无贼：行首受害者名是变量（云紫仙→凤姑娘）
        # 「频频」的频字数逐帧抖动（频频/频），取标记词前段后去掉尾部
        # 「频」再作签名，避免同一环的频字数抖动误判成换人。
        target = body.split(TXWZ_TRACK_MARKER, 1)[0].rstrip("频")
        if target and target != body:
            return norm_text(f"天下无贼|{target}")
        return ""
    # 给与环（急人所急等）：目标名在「并将其交给」之后，包裹不下时只有
    # 1~2 字留在子句行、其余换到下一行；默认签名（标题+首行）止于物品名
    # ——同物品、换 NPC 的下一环签名完全不变，follow 不点新链接（2026-
    # 12-05 实机：天书残卷一或二 阎罗王→张小虎，签名恒「…天书残卷一」，
    # 人物站定约 2.5 分钟，直到 OCR 抖动碰巧改了签名才恢复寻路）。按
    # 「环名|给与目标」作签名（同见多识广/千古一题/灵心巧手只取可变目标
    # 名）：2 字目标切换相似度 0.667 立即检出，目标名单字抖动（1~2 字
    # 读法翻转）相似度 ≥0.833 仍按未变化过滤。
    # 目标名读法逐帧翻转（首字/整名/未读出）由同环记忆稳定：未读出时
    # 沿用本环上次目标、不退回默认签名（「环名|目标」与默认签名相似度
    # 仅 ~0.29，会把同一任务当成变化反复点链接/重查背包，见
    # _GIVE_TARGET_MEM 说明）。
    text = task["text"]
    if "急人所急" in ring or _give_ring_text(text):
        target = _stable_give_target(items, text)
        if target and ring:
            return norm_text(f"{ring}|{target}")
        return task_tracker.task_signature(task)
    target = parse_give_target_from_items(items)
    if target and ring:
        return norm_text(f"{ring}|{target}")
    return task_tracker.task_signature(task)


# ---- 对话区 OCR 补充门控（2026-12-04 性能方案，用户确认 1+2）----
# 300环 NPC 选项对话没有标准对话框边框（2026-11-26 实机：萧举人与
# 「一切就交给我吧」同款），此前为保险直接关闭 follow 的对话模板门控
# （dialog_tpl_gate=False），代价是无对话框的寻路帧也每 0.5s 全量 OCR
# 对话区——py-spy 实测占任务线程忙时 56.5%，单项 ~0.6 CPU 核。
# 现改为「补充门控 + 重开模板门控」，标准模板未命中时按以下条件放行：
#   1. 当前环型依赖对话区 OCR：给与环（给与/双选一面板只能用对话区
#      OCR 文本判定，2026-11-27 实机：模板在掩码帧上只有 0.267）、
#      千古一题（无边框暗色问答对话框靠绿字选项行兜底）、灵心巧手
#      （「一切就交给我吧」无边框）、天下无贼（入口选项/规则面板靠
#      对话区文本判定）。**站定才逐轮放行**：这些环的选项/面板都
#      在人物站定后出现，行走途中交给条件 2/3（2026-12-04 实跑：
#      给与环行走段逐轮 OCR 仍烧 ~1.15 核）；给与环另加给与面板
#      条带模板，站定判定被背景动画干扰时也能及时接管面板；
#   2. 对话区存在「暗底亮绿文字行」——无边框选项对话的通用廉价判据，
#      误报只多付一次 OCR，不产生动作；
#   3. 距上次放行满 DIALOG_GATE_FALLBACK 秒——兜底周期，任何漏检的
#      对话/面板最多延迟 5s 被读到（300环选项对话都在人物站定时出现、
#      不会像巫医弹窗那样等久自动消失）。
# 追踪文案不可读时不启用条件 1（退出到条件 3 的 5s 兜底），避免猜测。
DIALOG_GATE_FALLBACK = 5.0        # 无信号时的兜底 OCR 周期（秒）
DIALOG_GATE_STILL_SECONDS = 1.0    # 位置文字区连续静止该秒数才按站定逐轮放行
DIALOG_GATE_OPTION_MIN_PX = 30     # 绿字行最少亮绿像素数
DIALOG_GATE_OPTION_SPAN = 120      # 绿字行最少横向跨度（像素）
DIALOG_GATE_OPTION_RUNS = 12       # 绿字行最少文字笔画段数（排除大块植被）
DIALOG_GATE_OPTION_AVG_RUN = 10.0  # 笔画段平均长度上限（文字笔画短而碎）
DIALOG_GATE_OPTION_BG = 95         # 行内非绿像素亮度中位数上限（暗色对话框底）
# 给与面板标题（give_title 32x114 横幅）搜索条带：2026-12-04 实机帧
# 标定，标题中心 (503,346)，面板范围 x510-865/y260-630，四周留 ≥50px；
# 面板可拖动，条带外漏检由条件 3 的 5s 兜底自愈（只用于「提前放行」，
# 不用于「判定不在场」）
GIVE_PANEL_BAND = (440, 240, 900, 660)

# 最近一次可读的追踪面板文本（_extra_dialog_handler 每轮更新；
# 空/不可读时不覆盖，环型放行判据见 _dialog_ring_needs_ocr）
_DIALOG_GATE_TEXT = ""
# 上次放行对话区 OCR 的时间（兜底周期计时）
_DIALOG_GATE_LAST_FORCE = 0.0
# 位置文字区像素静止计时（站定判定，零 OCR ~0.1ms/次）
_DIALOG_GATE_STILL = PositionStillness()


def _reset_dialog_gate():
    """复位门控状态（每次 follow 轮次开始前调用，防跨轮残留）。"""
    global _DIALOG_GATE_TEXT, _DIALOG_GATE_LAST_FORCE
    _DIALOG_GATE_TEXT = ""
    _DIALOG_GATE_LAST_FORCE = 0.0
    _DIALOG_GATE_STILL.reset()


def _dialog_ring_needs_ocr(text):
    """当前环型是否依赖对话区 OCR（给与/答题/画符/无贼，见门控说明）。"""
    text = text or ""
    if not text:
        return False  # 文案不可读：不猜环型，靠 5s 兜底
    if "千古" in text or _fuzzy_contains(text, "千古谜题", threshold=0.75):
        return True
    if "灵心巧手" in text or "收藏了神秘宝贝" in text:
        return True
    if "无贼" in text or "遭贼骚扰" in text:
        return True
    if _give_ring_text(text):
        return True
    return False


def _give_ring_text(text):
    """追踪文本是否给与环（面板只能用对话区 OCR 文本判定）。"""
    text = text or ""
    return "急人所急" in text or "雅誉" in text \
        or any(k in text for k in ("交给", "给予", "给与"))


def _give_panel_band_present(img):
    """给与面板标题条带命中（站定判定被动画干扰时的及时放行信号）。"""
    try:
        bgr = game_map.bgr_frame(img)
        return game_map.match_frame_np(
            bgr, bag.GIVE_TITLE_ICON, region=GIVE_PANEL_BAND) is not None
    except Exception:  # noqa: BLE001 —— 判定失败按未命中（走兜底周期）
        return False


def _green_option_row_present(img):
    """对话区是否存在「暗底亮绿文字行」（无边框选项对话的廉价判据）。

    亮绿（链接/选项同色，GREEN_BRIGHT_MIN）像素按行统计：选项文字是
    短笔画碎段、横向跨度长（≥120px），且压在暗色对话框底上（非绿像素
    亮度中位数 ≤95）；植被/亮背景的亮绿是连续大块或高亮背景，不满足
    笔画段数与暗底条件。判据只用于「放不放行 OCR」：误报仅多付一次
    对话区 OCR，不会触发任何点击。
    """
    try:
        arr = np.asarray(img)
        l, t, r, b = task_tracker.DIALOG_REGION
        roi = arr[t:b, l:r, :3].astype(np.int16)
        mask = task_tracker.green_mask(roi, task_tracker.GREEN_BRIGHT_MIN)
        row_px = mask.sum(axis=1)
        for y in np.nonzero(row_px >= DIALOG_GATE_OPTION_MIN_PX)[0]:
            row = mask[y]
            cols = np.nonzero(row)[0]
            if cols.size < DIALOG_GATE_OPTION_RUNS:
                continue
            span = int(cols[-1] - cols[0] + 1)
            if span < DIALOG_GATE_OPTION_SPAN:
                continue
            n_runs = int(np.count_nonzero(np.diff(cols) > 1)) + 1
            if n_runs < DIALOG_GATE_OPTION_RUNS \
                    or cols.size / n_runs > DIALOG_GATE_OPTION_AVG_RUN:
                continue
            gray = roi[y].mean(axis=1)
            bg = gray[~row]
            if bg.size and float(np.median(bg)) <= DIALOG_GATE_OPTION_BG:
                return True
        return False
    except Exception:  # noqa: BLE001 —— 判定异常按放行处理（安全优先）
        return True


def _dialog_extra_gate(img):
    """follow dialog_extra_gate 回调：补充放行对话区 OCR（见上方说明）。"""
    global _DIALOG_GATE_LAST_FORCE
    now = time.time()
    text = _DIALOG_GATE_TEXT
    if _dialog_ring_needs_ocr(text):
        # 站定才逐轮放行：选项/面板都出现在人物站定后；行走途中交给
        # 绿字判据与 5s 兜底（2026-12-04 实跑：给与环行走段逐轮 OCR
        # 仍烧 ~1.15 核）。位置区像素判定被背景动画干扰时最坏退化为
        # 5s 兜底，不误点、不卡死。
        if _DIALOG_GATE_STILL.seconds(img) >= DIALOG_GATE_STILL_SECONDS:
            _DIALOG_GATE_LAST_FORCE = now
            return True
        if _give_ring_text(text) and (
                _give_panel_band_present(img)
                or give_flow.give_choice_panel_open(img)):
            _DIALOG_GATE_LAST_FORCE = now
            return True
    if _green_option_row_present(img):
        _DIALOG_GATE_LAST_FORCE = now
        return True
    if now - _DIALOG_GATE_LAST_FORCE >= DIALOG_GATE_FALLBACK:
        _DIALOG_GATE_LAST_FORCE = now
        return True
    return False


def _claim_or_continue(win, state, prefix=TAG):
    """去萧举人领取或续跑 300环，并校验任务出现在追踪面板。

    state="running"/"paused" 点续跑选项；"none" 点领取选项；None
    （任务栏读取失败）时按领取处理并告警——领取选项在两种状态都渲染，
    游戏会按实际状态给出提示，失败由调用方重试。
    """
    if state in ("running", "paused"):
        needles = CONTINUE_OPTION_NEEDLES
        cache_key = f"option_{CONTINUE_OPTION_TEXT}"
    else:
        if state is None:
            log(f"{prefix}任务栏状态不确定，按领取处理", "WARN")
        needles = CLAIM_OPTION_NEEDLES
        cache_key = f"option_{CLAIM_OPTION_TEXT}"
    ok, info = _walk_to_xiao(win, prefix)
    if not ok:
        return False, info
    ok, info = _click_dialog_option(win, needles, cache_key, prefix)
    if not ok:
        # 失败也尝试关地图/清理，避免残留地图挡住后续识别
        game_map.close_maps(win, quiet=True)
        return False, info
    return _wait_tracked(win, prefix)


END_VERIFY_ATTEMPTS = 3       # 追踪消失后任务栏复核失败的重试次数
END_VERIFY_RETRY_WAIT = 2.0   # 复核重试间隔（s）


def run_loop(win, cycle_interval=3.0):
    """300环主循环：判定 → 领取/续跑 → 跟踪到任务消失。

    次数口径（用户 2026-11-28）：「次数」= 完整 300 环链数，设置 1 即
    把当前这条链跑完。完成 = 追踪面板没有 300环任务，并用任务栏复核：
    暂停（paused）不计完成、继续续跑；running 是追踪过渡帧、继续跟踪。
    当前环数从任务栏 → 日常活动 → 江湖历练任务 → 历练征程 读取，
    运行中按 RING_REFRESH_INTERVAL 限频刷新（看板/悬浮层进度）。
    """
    max_rounds = settings.load_task_counts().get(MODE_NAME, 0)
    log(f"{TAG}任务次数上限: {max_rounds if max_rounds > 0 else '不限'}"
        "（1 = 完整跑完一条 300环链）", "SYS")
    # 可打造物品清单（2026-12-30 实机庭院打造面板，名称+所需灵气）：
    # 给与环接到这些物品时先查背包、缺物才去庭院打造；未登记的灵宝物品
    # 按前缀兜底
    craftables = "、".join(
        f"{c.name}({c.cost})"
        for c in item_catalog.COURTYARD_CRAFT_ITEMS)
    log(f"{TAG}庭院可打造物品（面板清单 "
        f"{len(item_catalog.COURTYARD_CRAFT_ITEMS)} 项）：{craftables}",
        "SYS")
    log(f"{TAG}未登记灵宝物品按「{item_catalog.CRAFT_NAME_PREFIX}」前缀兜底",
        "SYS")
    done = app_utils.ring_progress_done(win, MODE_NAME)
    if done:
        log(f"{TAG}恢复当天进度: 已完成 {done} 条完整链", "SYS")
    if 0 < max_rounds <= done:
        log(f"{TAG}当天进度已达上限 {done}/{max_rounds} 条，无需再执行", "SYS")
        return f"已完成 {done} 条300环，达到次数上限 {max_rounds}"

    _DIG_STATE.update(key=None, used=False, used_at=0.0,
                      last_pos_at=0.0, last_try=0.0, last_pos=None,
                      stable=0, tries=0, escalated=False)  # 复位挖宝状态
    _TXWZ_STATE.update(ended_at=0.0, retry_at=0.0, retries=0,
                       battle_seen=False, entry_kind=None,
                       seen_at=0.0)  # 复位天下无贼重试
    _RING_STATE.update(no=None, total=TOTAL_RINGS, read_at=0.0, active=True,
                       panel_left=False, panel_retry_at=0.0,
                       pause_used=None, pause_limit=WEEKLY_PAUSE_LIMIT,
                       pause_week=None, stat_ring=None,
                       role=_role_of(win))
    _RING_WALK.reset()
    # 开始先读任务栏：无任务=0；暂停/运行读「目前环数」（用户 2026-11-28）
    init_state, ring, total, info = probe_chain(win)
    log(f"{TAG}{info}", "SYS" if init_state else "WARN")
    if ring is not None:
        _publish_ring(win, ring, total, chains_done=done)
        _ring_stats_note(ring)  # 首次读数只建基线，不把接手前环数计入
    # 每周限制（用户 2026-11-29）：本周已领取 / 免费暂停次数已用完时
    # 直接结束本次 300环（游戏侧本周无法再推进），不白走萧举人。
    block = weekly_limit_reason(win, init_state)
    if block:
        _RING_STATE["active"] = False
        log(f"{TAG}{block}", "SYS")
        return block
    pending_state = init_state
    fail_streak = 0  # 连续领取/续跑失败次数（用户规则：3 次升级一条 ERROR）
    chain_verify_fail = 0  # 任务栏复核连续失败次数（升级告警）
    while True:
        if is_in_battle(win):
            time.sleep(cycle_interval)
            continue
        waiting_tracker = False  # 剧情过渡等待（见下）：本次跟踪不去萧举人
        tracked = track_state(win)
        if tracked is not None and tracked[0]:
            # 用户 2026-11-26：有300环正在跑时任务追踪面板有任务；暂停态
            # 追踪面板无任务（列表三态见 chain_state_in_rows）
            log(f"{TAG}任务追踪中已有300环任务"
                f"（绿字{'可点' if tracked[1] else '未渲染'}），直接跟踪", "SYS")
            pending_state = None  # 追踪已有任务：启动时的三态结论已不适用
        else:
            # 启动探测的 none/paused 可复用（免重复开任务栏）；running
            # 与追踪「无任务」矛盾（可能刚完成/暂停），必须重新探测。
            if pending_state in ("none", "paused"):
                claim_state = pending_state
                info = f"沿用启动时任务栏判定（{claim_state}）"
            else:
                claim_state, ring, total, info = probe_chain(win)
                if ring is not None:
                    _publish_ring(win, ring, total, chains_done=done)
                    _ring_stats_note(ring)
            pending_state = None
            log(f"{TAG}{info}", "SYS" if claim_state else "WARN")
            if claim_state == "running":
                # 用户 2026-11-28 实机（200环剧情）：剧情任务会让任务追踪
                # 面板消失而任务仍在进行（任务栏「目前环数 200/300」）。
                # 不能按「追踪消失」去萧举人领取/续跑——实机剧情期走到了
                # 洛阳萧举人并空等立绘 150s（剧情本在自己推进）。以
                # panel_absent_gone=False 重入 follow：面板缺席不判完成，
                # 照常处理剧情对话/小游戏，面板回归即恢复常规跟踪；
                # 等待超时回主循环重新复核任务栏。
                log(f"{TAG}{info}；任务仍在进行（剧情过渡：追踪面板暂缺），"
                    f"继续处理剧情等待追踪面板回归，不去萧举人", "SYS")
                waiting_tracker = True
            else:
                block = weekly_limit_reason(win, claim_state)
                if block:
                    # 本周已领取过 / 暂停续跑额度用完：结束本次 300环，
                    # 交给任务队列的下一项（下周自然重置）。
                    _RING_STATE["active"] = False
                    battle_lib.clear_battle_plan()
                    log(f"{TAG}{info}；{block}", "SYS")
                    return block
                ok, info = _claim_or_continue(win, claim_state)
                if not ok:
                    if info == WEEK_DONE_INFO:
                        # 游戏明确回复本周已完成（2026-12-06 用户实机）：
                        # 本地领取周记录可能缺失（旧版本完成/状态重置），
                        # 以游戏为准补记本周并结束本次 300环——不重试
                        # 空领，下周自然重置。
                        mark_claimed_this_week(win)
                        _RING_STATE["active"] = False
                        battle_lib.clear_battle_plan()
                        log(f"{TAG}{info}", "SYS")
                        return info
                    fail_streak += 1
                    if fail_streak >= 3:
                        log(f"{TAG}领取/续跑连续失败 {fail_streak} 次：{info}",
                            "ERROR")
                    else:
                        log(f"{TAG}{info}", "WARN")
                    time.sleep(cycle_interval)
                    continue
                fail_streak = 0
                log(f"{TAG}{info}", "SYS")
                if claim_state not in ("running", "paused"):
                    # 领取成功（None=任务栏读取失败时按领取处理的路径，
                    # 能进追踪面板说明领取已生效）：记录本自然周已领取。
                    mark_claimed_this_week(win)
                    _ring_stats_reset()  # 新链 1/300：成就基线随新链重建
                # 领取/续跑成功后校准环数（新链从 1/300 起，暂停续跑回原环）
                ring_info, rinfo = read_chain_progress(win, TAG)
                if ring_info:
                    _publish_ring(win, ring_info[0], ring_info[1],
                                  chains_done=done)
                    _ring_stats_note(ring_info[0])
                    log(f"{TAG}当前环数：{ring_info[0]}/{ring_info[1]}", "SYS")
                else:
                    log(f"{TAG}领取后环数读取失败：{rinfo}", "WARN")
        # 跟踪前确认任务栏已关（用户 2026-11-28）：检查进度/领取续跑后任务栏
        # 残留时，点追踪链接会在面板上再弹模态对话框；残留面板还会挡住
        # 寻路点击。close_task_panel 本身带连续两帧确认，这里再兜底一次；
        # 无法确认关闭时交给 _wait_handler 限频补关。
        okc, cinfo = task_panel.ensure_task_panel_closed(win, prefix=TAG)
        if not okc:
            _RING_STATE["panel_left"] = True
            log(f"{TAG}跟踪前任务栏未确认关闭：{cinfo}", "WARN")
        elif "未打开" not in cinfo:
            _RING_STATE["panel_left"] = False
            log(f"{TAG}跟踪前补关任务栏：{cinfo}", "SYS")
        debug_overlay.set_phase("跟踪任务")  # 看板阶段
        # 捕捉环战斗计划不跨 follow 轮次残留：本轮若仍是捕捉环，extras 首帧
        # 会重新注入（防上一轮超时/异常后计划残留到其它环的战斗）
        battle_lib.clear_battle_plan()
        _capture_reset()
        _reset_dialog_gate()
        _reset_give_target_mem()  # 给与目标记忆不跨 follow 轮次
        try:
            ok, info = follow_task(
                win, TASK_TITLE,
                timeout=(TRACK_WAIT_TIMEOUT if waiting_tracker
                         else FOLLOW_TIMEOUT),
                prefix=MODE_NAME,
                task_gone_polls=2,
                # 剧情过渡（200环剧情环，2026-11-28）：任务栏复核确认任务仍在
                # 时，追踪面板缺席不判完成——照常处理剧情对话，等面板回归
                panel_absent_gone=not waiting_tracker,
                # 300环 NPC 选项对话没有标准对话框边框（2026-11-26 实机）：
                # 重开模板门控省掉无对话框寻路帧的每轮全量 OCR，无边框对话
                # 由 _dialog_extra_gate 补充放行（见该函数说明）
                dialog_tpl_gate=True,
                dialog_extra_gate=_dialog_extra_gate,
                # 行走期跳过周期追踪面板 OCR（与修罗/五环/客栈/玄枢/五倍
                # 同款）：任务文案只在到达/交互后变化，5s 安全帧 + 站定首帧
                # 强制刷新兜底
                walk_track_skip=True,
                known_green_options=tuple(DEFAULT_KNOWN_GREEN_OPTIONS)
                + TASK_ACCEPT_OPTIONS,
                extra_dialog_handler=_extra_dialog_handler,
                wait_handler=_wait_handler,
                # 给与环（急人所急等）追踪文案含物品名+目标名两个绿字链接：
                # 物品名（无下划线）点了不寻路，必须点「交给」后的目标名
                # （2026-11-28 实机，见 _give_link_picker）
                green_picker=_give_link_picker,
                # 灵宝给与环（急人所急等）在点追踪链接前先查背包、缺物去打造
                # （用户 2026-11-27 规则；2026-12-19 庭院优先、灵力兜底：
                # 庭院可打造走庭院聚灵台，否则/失败且周易清单有则走老君丹房
                # 灵力打造；pre_click 保证人物不会先被自动寻路到给与 NPC，
                # 而是先打造再前往）
                pre_click_handler=_courtyard_craft_guard,
                # 未配置选项的对话框默认点第一个选项（用户 2026-11-28 规则）：
                # 300环对话表逐环实机补录，未收录的对话（如千古一题的常识/
                # 榜单题——问题行过长不进诗句库、四个玩家名选项均未配置）
                # 旧链路无人点击选项、剧情点屏兜底又被整行绿字拦下，任务会
                # 空转到超时。选项表命中仍优先，兜底不抢点。
                first_option_fallback=True,
                # 签名只比「目标名」（见 _track_sig_key）：见多识广环推进只改
                # 行首 NPC 名，默认签名相似度 0.818~0.909 被当 OCR 抖动过滤，
                # 变化后不点新链接（2026-11-27 实机）；给与环同物品换 NPC 的
                # 下一环同理（2026-12-05 实机「没有寻路」约 2.5 分钟）
                signature_key=_track_sig_key,
                # 寻路停滞看门狗全轮次启用（stall_recheck_target=None）：2026-11-27
                # 实机见多识广环（狮驼岭→嬷嬷），自动寻路被剧情点屏打断后人物
                # 原地站立 [9,8]、追踪面板仍是绿色可点链接，follow 空等到 1800s
                # 超时；人工补点追踪链接（NPC 名下划线）数秒即到达并使任务推进。
                # 看门狗静止 ≥15s 且无对话框/战斗时自动补点，把恢复时间压到 ~15s
                # （五环 2026-11-19 同款教训）。
                stall_recheck=True,
                stall_recheck_target=None)
        except GiveItemUnavailable as e:
            # 无法提交物品（背包没有且庭院打造/灵力打造均失败）且开关
            # 「无法提交物品时结束任务」打开（默认打开，用户 2026-12-31
            # 规则）：结束本次 300环，不再原地无限重试，交回队列执行下一
            # 任务
            _RING_STATE["active"] = False
            battle_lib.clear_battle_plan()
            _reset_give_craft_states()
            log(f"{TAG}{e}，结束任务", "ERROR")
            return f"{e}，结束300环任务"
        if not ok:
            # 超时/卡住：任务可能仍在追踪中，回主循环继续跟踪；
            # 只有追踪面板消失（follow 成功）才进入完成复核。
            # 剧情过渡等待的超时是预期节奏（回主循环复核任务栏），不告警。
            log(f"{TAG}跟踪未完成：{info}",
                "INFO" if waiting_tracker else "WARN")
            continue
        # 追踪面板消失 ≠ 链跑完：暂停态追踪也没有任务。用任务栏复核——
        # paused 继续续跑、running 是过渡帧，只有 none 才计一条完整链。
        # 复核失败（任务栏打不开/读取失败，如战后死亡、掉线等 UI 不可用；
        # 2026-12-30 实机 462349065 天下无贼战后血蓝全空、Alt+Q 两次打不开
        # 任务栏，旧逻辑按追踪消失计完成：123/300 环链误记完成并写入当天
        # 进度，后续重启全被「当天进度已达上限」跳过）→ 短退避重试复核，
        # 仍失败不计完成、不写进度，回主循环等待恢复/继续复核。
        end_state, ring, total, pinfo = probe_chain(win)
        retries = 0
        while end_state is None and retries < END_VERIFY_ATTEMPTS:
            retries += 1
            log(f"{TAG}{pinfo}；任务栏复核失败，{END_VERIFY_RETRY_WAIT:.0f}s "
                f"后重试复核（{retries}/{END_VERIFY_ATTEMPTS}）", "WARN")
            time.sleep(END_VERIFY_RETRY_WAIT)
            end_state, ring, total, pinfo = probe_chain(win)
        if ring is not None:
            _publish_ring(win, ring, total, chains_done=done)
            _ring_stats_note(ring)
        outcome = chain_end_outcome(end_state)
        if outcome == "paused":
            log(f"{TAG}{pinfo}；任务为暂停（目前环数"
                f"{f'{ring}/{total}' if ring is not None else '未读到'}），"
                f"不计完成，继续续跑", "SYS")
            continue
        if outcome == "running":
            log(f"{TAG}{pinfo}；任务仍在任务栏，追踪消失为过渡帧，"
                f"继续跟踪", "WARN")
            continue
        if outcome is None:
            chain_verify_fail += 1
            level = "ERROR" if chain_verify_fail >= 3 else "WARN"
            log(f"{TAG}{pinfo}；任务栏复核仍失败，无法确认链完成，不计完成"
                f"（连续 {chain_verify_fail} 次），回主循环等待恢复", level)
            time.sleep(cycle_interval)
            continue
        chain_verify_fail = 0
        # 任务栏确认无任务（outcome == "complete"）：链跑完，补计末段
        # 环数到 300；已观测到的环数照计。
        _ring_stats_complete()
        done += 1
        _publish_ring(win, TOTAL_RINGS, TOTAL_RINGS, chains_done=done)
        log(f"{TAG}本轮完成（300环链已跑完），累计 {done} 条", "SYS")
        if 0 < max_rounds <= done:
            _RING_STATE["active"] = False
            # 任务结束：爆竹计划不得跨任务残留（链末为天下无贼环时追踪
            # 直接消失，_txwz_tick 看不到「已切环」证据）
            battle_lib.clear_battle_plan()
            return f"已完成 {done} 条300环，达到次数上限 {max_rounds}"
        if claimed_this_week(win):
            # 每周限领一次（用户 2026-11-29）：本周这条链已跑完，不能再领，
            # 结束本次 300环，下周自然周重置后再来。
            _RING_STATE["active"] = False
            battle_lib.clear_battle_plan()
            log(f"{TAG}本周已领取过300环（每周限领一次），下周再执行", "SYS")
            return "本周已领取过300环（每周限领一次），下周再执行"
        log(f"{TAG}继续下一条300环（重新判定领取/续跑）", "SYS")


# ---- 给与类环（用户 2026-11-26）：天书残卷按卷号选物 ----
# 追踪文案「快去找到一个天书残卷三或十…并将其交给高小姐」：结尾是给与
# 目标，前面的天书残卷三/十是可选物品；给与面板里各卷图标几乎一样，
# 用图标模板只定位候选格，卷号靠悬停读物品名提示（「天书残卷 第三卷」）
# 区分（实机提示名 OCR 1.00）。
GIVE_ITEM_ICON = item_catalog.icon("tianshu")
GIVE_ITEM_KEYWORD = "天书残卷"
# 面板打开期间每 5s 最多尝试一次（失败/面板未关时不空烧悬停 OCR）
GIVE_RETRY_INTERVAL = 5.0
_LAST_GIVE_TRY = 0.0

def parse_required_volumes(text):
    """从任务文案解析要求的天书卷号集合（如「天书残卷三或十」→ {3,10}）。

    卷号正则已下沉 device/task_info（结构化解析共用同一份）。
    """
    return task_info.parse_volumes(text)


def volume_of(name):
    """物品名 → 卷号（「天书残卷第三卷」→ 3；无卷号 None）。"""
    return task_info.volume_of(name)


# 跨行换行时「交给」会落在行首（实机「…并将其」/「交给 彩翼仙子」，
# 2026-11-27 急人所急），逐行解析也要能取到行首「交给」后的名字
_GIVE_TARGET_RE = re.compile(
    r"(?:将其交给|给予|^\s*交给)\s*([^\s，,。；;：:]+)")


def parse_give_target(text):
    """从任务文案解析给与目标 NPC。

    实机文案：旧「…并将其交给黑熊精」、新「…并给予梅花仙」（2026-11-27
    炼妖石环）、换行断成行首的「交给 彩翼仙子」→「黑熊精」/「梅花仙」/
    「彩翼仙子」。
    """
    m = _GIVE_TARGET_RE.search(text or "")
    return m.group(1).strip(" 　。！!；;，,") if m else ""


def parse_give_target_from_items(items):
    """追踪面板逐行解析给与目标；行尾截断时返回空串。

    不能把整块 OCR 文本拼接后再解析：追踪区下方会混入世界玩家名浮标
    （实机「魔吒」「得过日过」），拼接后「并将其交给」会把浮名当成
    目标，误触发给与面板 NPC 不匹配拦截（2026-11-27 急人所急实机：
    追踪第三行被截断为「…并将其交给」，真实目标是「乌鸡国御林军」，
    拼接解析却得到「魔吒得过日过」）。逐行解析时截断行行尾没有名字
    → 空串 → 跳过交叉核对，以给与面板「NPC：」行为准（面板由任务
    对话打开，本身可信）。
    """
    for txt, rect, score in items or []:
        if score < 0.55 or rect[0] >= task_tracker.PANEL_MAX_X:
            continue
        target = parse_give_target(txt)
        if target:
            return target
    return ""


# ---- 给与环追踪链接定位（2026-11-28 用户实机）----
# 追踪文案「快去找到一个属性13的炼妖石(5点雅誉)，并将其交给灵儿」：
# 物品名与目标 NPC 名都是亮绿文字，但只有目标名带下划线、是自动寻路
# 链接（物品名无下划线，点了不寻路）。换行把「灵儿」拆成行尾「灵」+
# 下一行「儿」，单字下划线段仅 15px，低于 has_underline 的 20px 实线
# 阈值：行级选择按亮绿占比选中物品行（实测 9.97% vs 8.67%），点击落在
# 物品链接上人物不起步，寻路停滞看门狗每 15s 补点同一位置，原地站了
# 2 分钟（2026-11-28 00:27:54~00:28:45 日志，用户反馈「没有开始寻路」）。
# green_picker 按「给与子句」定位目标链接：交给/给予之后的文字才是导航
# 链接，点子句所在行最右侧绿块（名字跨行只剩首字时点首字同样可导航，
# 用户确认「可以点灵 也可以点儿」）；子句行以关键词结尾（名字整段换行
# 到下一行）时点下一行。非给与环、找不到子句、目标行无亮绿时返回 None，
# 走原行级选择（其余环行为不变）。
_GIVE_LINK_CLAUSE_RE = re.compile(r"(?:将其交给|给予|给与|交给)")
_GIVE_LINK_MAX_DY = 150  # 追踪内容纵向范围（同 track_task 内容采集）
# 目标名行补读（2026-11-30 实机「山贼之灵」）：给与子句（交给）在行尾、
# 目标名整段换到下一行时，区域 OCR 在整块追踪区上偶发漏检该短行——行级
# 兜底只能点到同为绿字的物品名行（(187,276)），点击不触发寻路、人物
# 原地不动。补读条带从子句行**行顶**开始（检测模型对从文字中部截断的
# 小条带敏感：实机条带只含目标行/截半子句行时检出为空，带上完整子句行
# 后目标行 1.000 检出），右侧留 +60 余量同下划线定位。目标行框顶可略
# 高于子句行框底（OCR 框含下划线/descender，实机子句框底 297、目标框顶
# 294），按纵向紧邻窗口收行：
GIVE_TARGET_ROW_DY_MIN = -12   # 目标行框顶相对子句行框底的下限
GIVE_TARGET_ROW_DY_MAX = 26    # 上限（名字紧随下一行，行距 ~16-18px）
GIVE_TARGET_STRIP_DY = 30      # 条带 OCR 覆盖子句行底下方的距离
# 子句行下方找下一行链接下划线的距离（行距 ~18px；再下一任务块的内容
# 行在窗口外）。仅 after 只剩 1-2 字（目标名首字被区域 OCR 并进子句行、
# 主名换到下一行）时使用，见 _underline_link_below。
GIVE_UNDERLINE_BELOW_DY = 34


def _give_target_line_below(img_np, clause_rect, col_lo, col_hi, clause_text):
    """子句行及其下方条带 OCR → 目标名行 rect（全帧坐标）或 None。

    仅在「交给」子句后的目标名行未从主 OCR 结果中定位时调用（见
    _give_link_picker）。条带 = 子句行行顶到子句行底下方 30px（~0.1s），
    按纵向紧邻窗口收行——目标名紧随子句下一行，下一任务块/世界浮字
    落在窗口外不参与。跳过文本属于子句行自身的碎片（条带含子句行时
    会被重识别，纵向窗口通常已排除；文本相同再兜一层）与标题行；
    亮绿行优先、带下划线的行优先（链接专属标记，单字短下划线 <20px 时
    按亮绿行兜底）。
    """
    h, w = img_np.shape[:2]
    l = max(0, int(col_lo))
    r = min(w, max(int(col_hi), int(clause_rect[2]) + 60))
    t = max(0, int(clause_rect[1]) - 2)
    b = min(h, int(clause_rect[3]) + GIVE_TARGET_STRIP_DY)
    if r - l < 20 or b - t < 12:
        return None
    crop = img_np[t:b, l:r].copy()  # 切片为视图，copy 成连续内存供 PIL
    try:
        rows, _ = game_map.ocr_region(Image.fromarray(crop),
                                      (0, 0, r - l, b - t))
    except Exception:  # noqa: BLE001 —— 补读失败按未定位处理
        return None
    lo_top = int(clause_rect[3]) + GIVE_TARGET_ROW_DY_MIN
    hi_top = int(clause_rect[3]) + GIVE_TARGET_ROW_DY_MAX
    cands = []
    for txt, rect, score in rows or []:
        if score < 0.55 or not (txt or "").strip():
            continue
        txt = txt.strip()
        if task_tracker._is_title_line(txt) or txt in (clause_text or ""):
            continue
        full = [l + int(rect[0]), t + int(rect[1]),
                l + int(rect[2]), t + int(rect[3])]
        if not (lo_top <= full[1] <= hi_top):
            continue
        if not task_tracker.is_green_text(img_np, full):
            continue
        cands.append((txt, full))
    if not cands:
        return None
    cands.sort(key=lambda c: (not task_tracker.has_underline(img_np, c[1]),
                              c[1][1]))
    return cands[0][1]


def _underline_link_below(img_np, clause_rect, x0, x1):
    """子句行下方紧邻行的链接下划线点击点（无 OCR）；没有则 None。

    目标名跨行时区域 OCR 会把首字并进子句行（2026-12-04 实机
    「…并将其交给村」+ 下一行「长夫人」）：after 只剩首字，子句行上的
    短下划线 <20px 进不了 green_text_center 的下划线路径，绿块回退点
    (218,278) 落在字底与下划线之间的空档，点击不触发寻路。向下紧邻行
    扫亮绿实线（规则统一在 task_tracker.underline_runs），点段中心上方
    2px；窗口只到子句行底 +34px，不会误点后续任务块的链接。
    """
    y0 = max(0, int(clause_rect[3]))
    y1 = int(clause_rect[3]) + GIVE_UNDERLINE_BELOW_DY
    runs = task_tracker.underline_runs(img_np, x0, y0, x1, y1)
    if not runs:
        return None
    row_y, start, end = runs[0]
    return (int((start + end) // 2), int(row_y - 2))


def _give_link_picker(items, img_np):
    """给与环追踪链接精确定位（follow_task 的 green_picker）。

    几何约束同 track_task 内容采集：面板左列、锚点下方 _GIVE_LINK_MAX_DY
    内、至下一标题行为止；左列外行（任务变化浮字/对话框行）不参与并
    抹黑像素（防绿色残留污染定位，2026-11-08 玄枢轶闻 / 2026-11-19
    五环同款教训）。下划线优先：目标名在子句行时由 green_text_center
    定位（下划线 ≥20px 优先、单字短下划线退回绿块底部）；目标名整段在
    下一行时先像素扫下一行链接下划线（_underline_link_below，无 OCR），
    找不到才用下一行 OCR 框/条带补读——OCR 只负责确认子句语义。
    """
    region = task_tracker.track_content_region(img_np)
    base = region[0] if region is not None else None
    anchor_hi = (base + task_tracker.ANCHOR_MAX_X
                 if base is not None else task_tracker.PANEL_MAX_X)
    anchor = None
    for txt, rect, score in items or []:
        if score >= 0.55 and rect[0] < anchor_hi \
                and task_tracker._is_title_line(txt) and TASK_TITLE in txt:
            anchor = rect
            break
    if anchor is None:
        return None
    if base is None:
        base = anchor[0]
    col_lo, col_hi = base - 10, base + task_tracker.ANCHOR_MAX_X
    rows = []
    dropped = []  # 左列外行（浮字提示/对话框行）：像素帧抹黑防绿色污染
    # 按纵向顺序采集：遇到下一个任务标题行即结束（增强 OCR 结果不保证
    # 有序，此处显式排序）
    for txt, rect, score in sorted(items or [], key=lambda it: it[1][1]):
        if score < 0.55:
            continue
        if not (col_lo <= rect[0] < col_hi):
            dropped.append(rect)
            continue
        if rect[1] < anchor[3] - 4:
            continue  # 锚点行及其上方（面板表头等）
        if rect[1] - anchor[3] > _GIVE_LINK_MAX_DY:
            continue
        if task_tracker._is_title_line(txt):
            break  # 下一个任务块开始：内容采集结束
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
    # 同一视觉行的碎片按 x 合并，文本按阅读顺序拼接后定位给与子句
    lines = task_tracker.merge_same_line(rows)
    full = "".join(t for _mrect, members in lines for _r, t in members)
    m = _GIVE_LINK_CLAUSE_RE.search(full)
    if m is None:
        return None
    pos = m.end()
    line_i = None
    after = ""
    line_start = 0
    for i, (_mrect, members) in enumerate(lines):
        line_text = "".join(t for _r, t in members)
        if pos <= line_start + len(line_text):
            line_i = i
            after = full[pos:line_start + len(line_text)]
            break
        line_start += len(line_text)
    if line_i is None:
        return None
    clause_rect = lines[line_i][0]
    after_clean = after.strip(" 　，,。；;：:！!、")
    if after_clean:
        target_rect = clause_rect
        # after 只剩 1-2 字：目标名多半跨行、主名换到下一行（首字被区域
        # OCR 并进子句行，2026-12-04 实机「村长夫人」）。优先点下一行
        # 链接下划线——子句行上只剩首字，短下划线检测不到，绿块回退点
        # 会落在字底与下划线之间的空档。
        if len(after_clean) <= 2:
            alt = _underline_link_below(img_np, clause_rect, col_lo, col_hi)
            if alt is not None:
                return alt
    else:
        # 目标名整段在下一行：下划线优先——链接行即使被区域快引擎整行
        # 漏读，下划线像素仍可定位（2026-12-04 同帧实证：增强/全帧 OCR
        # 可读、区域快引擎漏读）；OCR 只用于确认子句语义。找不到下划线
        # 才退回下一行 OCR 框/条带补读。
        alt = _underline_link_below(img_np, clause_rect, col_lo, col_hi)
        if alt is not None:
            return alt
        target_rect = (lines[line_i + 1][0]
                       if line_i + 1 < len(lines) else None)
        if target_rect is None \
                or task_tracker.bright_green_ratio(img_np, target_rect) <= 0:
            # 目标名行被区域 OCR 漏检/漏读（2026-11-30 实机「山贼之灵」）：
            # 子句行下方条带单独 OCR 补读，找不到才放弃交给行级兜底
            clause_text = "".join(t for _r, t in lines[line_i][1])
            alt = _give_target_line_below(img_np, clause_rect, col_lo,
                                          col_hi, clause_text)
            if alt is not None:
                target_rect = alt
    if target_rect is None \
            or task_tracker.bright_green_ratio(img_np, target_rect) <= 0:
        return None
    return task_tracker.green_text_center(img_np, target_rect)


# 追踪文案「快去找到一个XXXX（N点雅），并将其交给YY」：XXXX 是物品名
# （可带「一个」前缀与品质括号；天书残卷后接卷号），YY 是给与目标。
_GIVE_ITEM_RE = re.compile(r"找到\s*(?:一个)?\s*([^，,（(]+)")


# ---- 追踪文案 OCR 抖动归一（漏字/漏符号/符号误读）----
# 2026-12-30 用户要求：物品识别错误不能只靠 2x 重识别偶发救回（2x 仍
# 读错就原地卡死）。结构词类错误在文本层直接确定性修复：数字区间漏
# 分隔符/分隔符读错（「1114级装备」→「11-14级装备」、「912属性」→
# 「9-12属性」）、漏「级」（「11-14装备」→「11-14级装备」）、「装备」
# 读成「装各/装倍/装背/装被/支备」等（item_catalog.normalize_equip_ocr，
# 2026-12-31 实机「1级或2级宝宝支备」→「1-2级宝宝装备」）、宝宝装备
# 只可能 1-2 级（「12级宝宝装备」→「1-2级宝宝装备」）。物品专名另走
# _resolve_item_name_ocr 唯一近似恢复。
_OCR_FULLWIDTH_DIGITS = str.maketrans(
    "０１２３４５６７８９級裝備巻", "0123456789级装备卷")
_OCR_RANGE_SEP = r"[~～〜—–－−﹣至到或和及、,，.。·…/／|｜一\-]"
_OCR_RANGE_RUN = rf"(?:{_OCR_RANGE_SEP}\s*)+"
_OCR_ATTR_WORD_RE = re.compile(r"属[姓性往]")
_OCR_RANGE_JI_RE = re.compile(
    rf"(\d+\s*{_OCR_RANGE_RUN}\d+)\s*[及极](?!\s*级)")
_OCR_RANGE_BETWEEN_RE = re.compile(
    rf"(\d+)\s*级?\s*{_OCR_RANGE_RUN}级?\s*(\d+)\s*级")
_OCR_RANGE_LEVEL_MISSING_RE = re.compile(
    rf"(\d+)\s*级?\s*{_OCR_RANGE_RUN}(\d+)\s*(?=(?:宝宝|孩子)?装)")
_OCR_LEVEL_EQ_RE = re.compile(r"(\d+)\s*级\s*(\d+)\s*级")
_OCR_ATTR_RANGE_RE = re.compile(
    rf"(\d+)\s*{_OCR_RANGE_RUN}(\d+)(?=\s*属性)")
_OCR_ATTR_AFTER_RE = re.compile(
    rf"(属性\s*)(\d+)\s*{_OCR_RANGE_RUN}(\d+)")
_OCR_SPACE_LEVEL_RE = re.compile(r"(\d+)\s+(\d+)\s*(?=级)")
_OCR_SPACE_LEVEL_EQ_RE = re.compile(
    r"(\d+)\s+(\d+)\s*(?=(?:宝宝|孩子)?装)")
_OCR_SPACE_ATTR_RE = re.compile(r"(\d+)\s+(\d+)\s*(?=属性)")
_OCR_ATTR_SPACE_AFTER_RE = re.compile(r"(属性\s*)(\d+)\s+(\d+)")
_OCR_LEVEL_MISSING_RE = re.compile(
    r"(\d+\s*-\s*\d+)\s*(?=(?:宝宝|孩子)?装)")
_OCR_SINGLE_JI_RE = re.compile(
    r"(\d+)\s*[及极]\s*(?=(?:宝宝|孩子)?装)")
_OCR_LEVEL_CONCAT_RE = re.compile(
    r"(?<!\d)(\d{3,4})\s*级?\s*(?=(?:宝宝|孩子)?装)")
_OCR_LEVEL_CAT_RE = re.compile(
    r"(\d+(?:\s*-\s*\d+)?\s*级)\s*装(?!备|各|倍|背|被)")
_OCR_BABY_DROP_RE = re.compile(
    r"(?<!\d)(\d+)(?:\s*-\s*(\d+))?\s*级\s*装备")
_OCR_BABY_CONCAT_RE = re.compile(
    r"(?<!\d)(\d{2})\s*级?\s*(?=(?:宝宝|孩子)装)")
_OCR_ATTR_CONCAT_RE = re.compile(r"(?<![\d-])(\d{3,4})(?=\s*属性)")
_OCR_ATTR_AFTER_CONCAT_RE = re.compile(r"(属性\s*)(\d{3,4})(?!\d)")


def _ocr_split_concat(digits, max_val=99):
    """连写数字拆成升序两段（两段都 ≤ max_val 且 ≤ 2 位）→ (lo, hi)。

    「1114」→(11,14)、「912」→(9,12)；多解/无解返回 None（不瞎拆）。
    """
    if not (3 <= len(digits) <= 4):
        return None
    cands = []
    for i in range(1, len(digits)):
        a, b = digits[:i], digits[i:]
        if len(a) > 2 or len(b) > 2:
            continue
        lo, hi = int(a), int(b)
        if 0 < lo < hi <= max_val:
            cands.append((lo, hi))
    return cands[0] if len(cands) == 1 else None


def _ocr_pair(m):
    a, b = int(m.group(1)), int(m.group(2))
    if a > b:
        a, b = b, a
    return f"{a}-{b}"


def _ocr_pair_level(m):
    return _ocr_pair(m) + "级"


def _ocr_pair_with_prefix(m):
    """带前缀组（属性）的区间 m：group1 前缀、group2/3 数字。"""
    a, b = int(m.group(2)), int(m.group(3))
    if a > b:
        a, b = b, a
    return f"{m.group(1)}{a}-{b}"


def normalize_task_ocr(text):
    """300环任务文案 OCR 抖动归一（漏符号/漏字/符号误读，确定性修复）。"""
    t = (text or "").translate(_OCR_FULLWIDTH_DIGITS)
    t = item_catalog.normalize_accessory_ocr(t)
    if not t:
        return t
    t = item_catalog.normalize_equip_ocr(t)
    t = _OCR_ATTR_WORD_RE.sub("属性", t)
    t = _OCR_RANGE_JI_RE.sub(r"\1级", t)
    t = _OCR_RANGE_BETWEEN_RE.sub(_ocr_pair_level, t)
    t = _OCR_RANGE_LEVEL_MISSING_RE.sub(_ocr_pair_level, t)
    t = _OCR_LEVEL_EQ_RE.sub(_ocr_pair_level, t)
    t = _OCR_ATTR_RANGE_RE.sub(_ocr_pair, t)
    t = _OCR_ATTR_AFTER_RE.sub(_ocr_pair_with_prefix, t)
    t = _OCR_SPACE_LEVEL_RE.sub(_ocr_pair, t)
    t = _OCR_SPACE_ATTR_RE.sub(_ocr_pair, t)
    t = _OCR_ATTR_SPACE_AFTER_RE.sub(_ocr_pair_with_prefix, t)
    t = _OCR_LEVEL_MISSING_RE.sub(r"\1级", t)
    t = _OCR_SINGLE_JI_RE.sub(r"\1级", t)

    def _space_level_eq(m):
        return _ocr_pair(m) + "级"

    t = _OCR_SPACE_LEVEL_EQ_RE.sub(_space_level_eq, t)

    def _level_concat(m):
        digits = m.group(1)
        if int(digits) <= GIVE_LEVEL_MAX:
            return m.group(0)
        pair = _ocr_split_concat(digits)
        return f"{pair[0]}-{pair[1]}级" if pair else m.group(0)

    t = _OCR_LEVEL_CONCAT_RE.sub(_level_concat, t)

    def _baby_concat(m):
        digits = m.group(1)
        if int(digits[0]) < int(digits[1]) and int(digits[1]) <= 2:
            return f"{digits[0]}-{digits[1]}级"
        return m.group(0)

    t = _OCR_BABY_CONCAT_RE.sub(_baby_concat, t)
    t = _OCR_LEVEL_CAT_RE.sub(r"\1装备", t)

    def _baby_drop(m):
        lo = int(m.group(1))
        hi = int(m.group(2) or lo)
        if 1 <= lo <= hi <= 2:
            return m.group(0)[:-2] + "宝宝装备"
        return m.group(0)

    t = _OCR_BABY_DROP_RE.sub(_baby_drop, t)

    def _attr_concat(m):
        digits = m.group(1)
        if int(digits) <= 30:
            return m.group(0)
        pair = _ocr_split_concat(digits)
        return f"{pair[0]}-{pair[1]}" if pair else m.group(0)

    t = _OCR_ATTR_CONCAT_RE.sub(_attr_concat, t)

    def _attr_after_concat(m):
        digits = m.group(2)
        if int(digits) <= 30:
            return m.group(0)
        pair = _ocr_split_concat(digits)
        if pair is None:
            return m.group(0)
        return f"{m.group(1)}{pair[0]}-{pair[1]}"

    t = _OCR_ATTR_AFTER_CONCAT_RE.sub(_attr_after_concat, t)
    return t


def _resolve_item_name_ocr(name):
    """给与物品名 OCR 近似恢复（配饰归一 + 掉/多 1 字唯一恢复）。

    2x 重识别之后仍读错的兜底：名称未命中登记名/别名/类名别名时，按
    item_catalog.find_similar_name 唯一恢复掉/多一个字（「千年寒」→
    「千年寒铁」）；属性/等级类别结构名不参与近似恢复；歧义不猜。
    """
    name = normalize_task_ocr(name or "").strip()
    if not name:
        return name
    if item_catalog.find_by_name(name) is not None \
            or item_catalog.find_all_by_name(name) \
            or item_catalog.alias_patterns(name):
        return name
    if parse_required_attr_range(name) \
            or parse_required_attr_item(name)[0] is not None \
            or parse_required_level_item(name) is not None:
        return name
    sim = item_catalog.find_similar_name(name)
    return sim.name if sim is not None else name


def parse_required_item(text):
    """从任务文案解析给与物品名（去「一个」前缀/品质括号/标点）。

    例：「快去找到一个猕猴桃(4点雅)，并将其交给黑熊精」→「猕猴桃」；
        「…天书残卷三或十（3点雅誉）…」→「天书残卷三或十」。
    收尾括号一并去掉：OCR 常把「（4点雅誉）」的「（」读成「）」，
    品名会带出「）」，关键词匹配不上提示行（2026-12-04 实机一级/
    二级佩饰盒子悬停「读到 无」）。雅誉括号的**开头连同数字**被整段
    丢掉时（「灵宝天威印(21点雅誉)」读成「灵宝天威印点雅誉」），尾部
    粘着「N点雅誉」片段也要剥掉——物品名不会以「雅誉」结尾（2026-12-09
    实机：庭院打造名称、给与关键词都带出「点雅誉」）。
    """
    m = _GIVE_ITEM_RE.search(normalize_task_ocr(text or ""))
    if not m:
        return ""
    name = m.group(1).strip("。！!；;: 、\"'“”）)】」』")
    name = re.sub(r"\s*(?:获得|获取)?\s*\d*\s*点?雅[誉]?\s*$", "", name)
    return _resolve_item_name_ocr(name)


def _task_text_from_items(items):
    """追踪面板（x<PANEL_MAX_X）的 OCR 文本拼接（任务名+目标行）。

    同一视觉行被 OCR 拆成左右重叠的两个框时（半透明面板/链接下划线，
    2026-11-30 实机：「快去找到一个1」+「1级或2级宝宝」两框重叠 9px），
    直接拼接会重复边界字——「1级或2级」变「11级或2级」，等级区间被
    解析成 2-11、候选清空后掉进未登记物品全格悬停。对同一行内重叠框
    去掉边界重复字后再拼接（最多 4 字；非重叠框/换行不受影响）。
    """
    rows = [(t, r) for t, r, s in (items or [])
            if s >= 0.55 and r[0] < task_tracker.PANEL_MAX_X]
    rows.sort(key=lambda it: (it[1][1], it[1][0]))
    text = ""
    prev = None
    for t, r in rows:
        if text and prev is not None \
                and max(r[0], prev[0]) < min(r[2], prev[2]) \
                and abs((r[1] + r[3]) - (prev[1] + prev[3])) <= 10:
            dup = 0
            for n in range(1, min(len(text), len(t), 4) + 1):
                if text[-n:] == t[:n]:
                    dup = n
            if dup:
                t = t[dup:]
        text += t
        prev = r
    return normalize_task_ocr(text)


# ---- 庭院打造类给与（用户 2026-11-27）：可打造物品先去聚灵台 ----
# 实机三种文案：
# - 「急人所急…找到一个灵宝天威印(7点雅誉)，并将其交给莽汉」；
# - 「急人所急…找到一个属性13的忆梦符(9点雅誉)，并将其交给饲马小仙」
#   （2026-11-27 实机，物品目录 yimengfu 已标 craftable）；
# - 「急人所急…找到一个属性13的云罗帐(9点雅誉)，并将其交给太白金星」
#   （2026-11-28 实机，物品目录 yunluozhang 已标 craftable——用户规则：
#   属性13的云罗帐默认也配置庭院打造）。
# 2026-12-30 实机庭院打造面板（6×5 共 27 项，清单与所需灵气见
# device/items.py COURTYARD_CRAFT_ITEMS）：此前可打造物品是逐次口头
# 约定（忆梦符/云罗帐/灵宝/炼妖石…），现以面板清单为单一来源——面板
# 上的 27 项全部登记可打造（具名条目 craftable+craft_cost、天书残卷按
# 卷号 1/3/4/5、等级类 11级装备/1级宝宝装备、炼妖石类别属性槽 9/13）。
# 用户 2026-11-28 实机说明：庭院打造款是任务道具「属性13的<石名>」
# （图标无角标、名称自带前缀、提示框无抗性行），与普通同名炼妖石
# （名称仅石名、提示框有抗性行）是两件不同物品，但两种都可交——普通款
# 属性行达标（+13 符合属性13 的要求，用户当日确认）；+8/+9 不符不能递。
# 用户 2026-11-30：类别型文案（「找到属性13的炼妖石」/「9-12属性的
# 炼妖石」）同样先查背包、缺物去打造——类别下所有物品都是候选，包括
# 聚灵台打造的「属性13的xxx」；类别槽位可打造见
# item_catalog.courtyard_attr_craftable。
# 触发：物品目录登记了 craftable（device/items.py 的 ItemDef，枚举见
# item_catalog.craftable_items）或物品名以「灵宝」开头（灵宝类装备都在
# 聚灵台打造，未登记物品也兜底）；等级类按 courtyard_level_craftable；
# 类别型按 _craftable_attr_category；天书残卷按卷号（find_craftable）。
# 出发给与 NPC 前先查背包：已有任务物品则跳过打造（用户 2026-11-28，
# 不白跑庭院、不白耗灵气）；没有才走庭院打造流程（长安管家 → 庭院聚灵台
# → 点光圈物品 → 打造 → 确认 → 进度标志消失），完成后 follow 再点追踪
# 链接去给与。触发放在 follow 的 pre_click_handler（点任务绿字之前）：
# 同环中途任务文案变化时也能先处理，而不是先把人物自动寻路到给与 NPC
# （2026-11-27 实机日志：追踪「灵宝天威印」后连续 7 轮只点链接空跑）。
COURTYARD_CRAFT_ATTEMPTS = 2      # 单次触发内的重试次数
COURTYARD_CRAFT_RETRY_GAP = 3.0   # 两次尝试之间等待（秒）
# 同一物品+给与目标只处理一次（背包已有或打造完成）；任务文案切走时
# 复位（下一环同名物品会重新处理——上一件已交给 NPC，游戏同样要求
# 再打造）。
_CRAFT_TASK_STATE = {"key": None, "done": False, "fails": 0}


class GiveItemUnavailable(Exception):
    """无法提交任务物品（背包没有且庭院/灵力打造均失败）。

    用户 2026-12-31 规则「无法提交物品时结束任务」开关（默认打开）：
    给与环背包没有任务物品且庭院打造/灵力打造均失败时抛本异常，由
    run_loop 捕获后结束本次 300环（不再原地无限重试空转）；开关关闭时
    保持旧行为（继续跟踪重试）。与五环 MissingEquipment 同款约定：
    follow 回调抛出的业务异常向上传播，供调用方做任务级终止。
    """


def _maybe_end_unable_to_give(info):
    """「无法提交物品时结束任务」开关打开时抛 GiveItemUnavailable。

    开关打开（默认）且背包没有任务物品、庭院打造与灵力打造均失败时
    自动结束任务；关闭时不动作（旧行为：继续跟踪重试）。
    """
    if settings.load_sanbaihuan_craft_fail_end():
        raise GiveItemUnavailable(info)


def _resolve_attr_item_name(name):
    """属性给与解析名 → 物品目录规范名（OCR 掉字/浮字混入时近似恢复）。

    解析名先按类别、再按精确物品名核对；都不命中时按「掉/多一个字」做
    唯一近似恢复（「武袍」→「武帝袍」，2026-11-30 实机追踪文案掉「帝」，
    给与因此掉进未登记物品全格悬停、真道具永远匹配不上）。仍不命中时
    按炼妖石子序列恢复（「灵犀楚曲角」→「灵犀角」，2026-12-05 实机：
    世界 NPC 浮名「楚曲晚」并进追踪文案——用户口径「这种一定是炼妖
    石」）。歧义（灵宝天威印/灵宝诸天印、多个石名同时像）不恢复，
    保持原严格路径，绝不瞎猜给错物品。
    """
    name = (name or "").strip()
    if not name:
        return name
    if item_catalog.find_by_category(name) \
            or item_catalog.find_all_by_name(name):
        return name
    similar = item_catalog.find_similar_name(name)
    if similar is not None:
        return similar.name
    stone = item_catalog.find_stone_name(name)
    return stone.name if stone is not None else name


def _courtyard_craft_item_name(item, text):
    """给与物品名 → 打造判定用名（剥离「属性N的」前缀，掉字恢复规范名）。

    「属性13的忆梦符」→ 属性解析的类别「忆梦符」；其它写法按物品目录的
    可打造登记名归一（追踪 OCR 把名称读脏成「灵宝天威印点雅誉」时，
    背包预检/状态键/打造日志必须按规范名「灵宝天威印」走，2026-12-09
    实机）；未登记的可打造物品（灵宝前缀兜底）原样返回。追踪文案掉字
    （「属性13的武袍」）时同样恢复为登记名「武帝袍」，否则背包预检/
    庭院打造触发都认不出这件可打造物品。
    """
    _attr, cat = parse_required_attr_item(text)
    if cat and cat in (item or ""):
        return _resolve_attr_item_name(cat)
    ent = item_catalog.find_craftable(item or "")
    return ent.name if ent is not None else item


def _courtyard_craft_attr(item, text):
    """给与文案要求的属性值（「属性13的云罗帐」→ 13）；非属性类 → None。

    属性类给与接受两种形态（用户 2026-11-28 实机确认）：庭院打造任务道具
    「属性13的<石名>」（名称自带前缀）或普通同名炼妖石抗性行 +13。同名
    炼妖石图标模板互相弱命中，背包预检（courtyard_craft.bag_has_item 的
    attr_value）必须悬停复核名称前缀/属性行——属性不符（+8/+9）不算已有，
    否则会跳过打造又把属性不符的物品递出去（2026-11-28 实机两次给与未推进）。
    """
    attr, cat = parse_required_attr_item(text)
    if attr is None or not cat or cat not in (item or ""):
        return None
    return attr


def _is_courtyard_craftable(item, text):
    """物品是否可在聚灵台打造：物品目录 craftable 枚举 + 灵宝前缀兜底。

    可打造物品的单一来源是物品目录（item_catalog.craftable_items，
    2026-12-30 实机庭院面板清单 COURTYARD_CRAFT_ITEMS 为准）；后续做
    「按物品开关自动打造」时在此叠加开关判定。
    """
    return item_catalog.is_craftable(_courtyard_craft_item_name(item, text))


def _courtyard_craft_key(items, text=None):
    """追踪文本 → (任务键, 原始物品名, 给与目标)；非可打造给与返回 None。

    text 由调用方传入时用补全后的文案（守卫 2x 重识别，见 _craft_text_best）。
    给与目标读不出（目标名换行/截断，941 实机）不阻断打造：目标只用于
    状态键去重，空串即可；非给与环（无「急人所急/雅誉/交给」特征）仍
    须有目标，防误触。
    """
    if text is None:
        text = _task_text_from_items(items)
    item = parse_required_item(text)
    # 逐行解析 + 同环记忆（见 _GIVE_TARGET_MEM）：整段拼接解析会把子句
    # 行截断后混进的世界浮名拼成目标（实机「寿老人★闻炼妖」「梦境主宰
    # 有灰飞烟灭」），缓存键逐帧变化导致重复背包扫描；目标未读出时沿用
    # 本环记忆目标，真正给与仍走逐行解析/NPC 面板核对。
    target = _stable_give_target(items, text)
    if not target and not _give_ring_text(text):
        return None, "", ""
    if _is_courtyard_craftable(item, text):
        # 键用剥离属性前缀的名称：OCR 偶尔读到/漏读「属性N的」时不会重复
        # 打造
        key = (norm_text(_courtyard_craft_item_name(item, text)),
               norm_text(target))
        return key, item, target
    # 类别型属性给与（「属性13的炼妖石」/「9-12属性的炼妖石」）：类别下
    # 任意一件达标物品都可交，背包缺物时同样先去庭院打造（用户
    # 2026-11-30）。键带属性区间，防不同属性要求的环误复用「已处理」态。
    spec = _craftable_attr_category(text)
    if spec is not None:
        cat, low, high = spec
        return (norm_text(cat), low, high, norm_text(target)), item, target
    # 等级类别装备（「1级或2级宝宝装备」「11~14级装备」）：面板只有
    # 11级装备 / 1级宝宝装备 两个槽位，任务区间须包含槽位档位才可打造
    # （item_catalog.courtyard_level_craftable；2026-12-30 实机 13:39
    # 二次确认「用1000点灵气打造1级宝宝装备」，60s 完成入包），庭院优先、
    # 灵力兜底（_choice_craft_key 同规则）。
    lvl = parse_required_level_item(text)
    if lvl is not None and item_catalog.courtyard_level_craftable(
            lvl[2], lvl[0], lvl[1]):
        return (("level", lvl[0], lvl[1], norm_text(target)), item, target)
    return None, "", ""


def _courtyard_craft_guard(win, items, img_np):
    """follow.pre_click_handler 入口：预检+打造全程暂停单轮耗时计时。

    预检+打造是已知合法长流程（实机 90s+：背包预检、跑庭院、等打造
    进度标志）；2026-12-06 用户规则：打造不计入单轮耗时，避免被
    「单轮耗时」看门狗误报成同步窗口调用阻塞/窗口无响应。
    """
    pause_round_timer()
    try:
        return _courtyard_craft_guard_impl(win, items, img_np)
    finally:
        resume_round_timer()


def _is_multi_offer_text(text):
    """给与文案是否多选一（「A(40雅誉)或B(3雅誉)」多个可选物品）。

    多选一给与环走 _multi_offer_craft_guard（pre_click 预检 + 按雅誉
    顺序逐个候选尝试打造，贵的无法打造换便宜的，2026-12-31 用户规则）
    与给与面板/双选一链路（_choice_craft_fallback）。天书同物品多卷
    （「天书残卷一或二」）不算多选一。
    """
    offers = task_info.parse_give_offers(text)
    families = set()
    for o in offers:
        n = getattr(o, "name", "") or ""
        families.add("天书残卷" if "天书残卷" in n else n)
    if len(families) > 1:
        return True
    return len(re.findall(r"\d+\s*点雅", text or "")) >= 2


def _lingli_craft_key(items, text=None):
    """追踪文本 → (任务键, 物品名, 给与目标, 周易条目) 或全空。

    给与物品在周易灵力打造清单内（lingli_craft.find_item 映射面板
    别名/属性/天书卷号/等级类别）才返回。给与目标读不出（941 实机）
    不阻断（目标只用于状态键去重，空串即可）；非给与环仍要求目标。
    """
    if text is None:
        text = _task_text_from_items(items)
    item = parse_required_item(text)
    target = _stable_give_target(items, text)
    if not item or (not target and not _give_ring_text(text)):
        return None, "", "", None
    entry = lingli_craft.find_item(item) or lingli_craft.find_item(text)
    if entry is None:
        # 等级类别兜底：庭院路线经 parse_required_level_item 归一类别
        # （含「宝宝」即宝宝装备），与 find_item 的裸子串匹配不对称——
        # 2026-12-31 实机「1-2级宝宝支备」庭院路线成立、灵力路线却缺失，
        # 灵气不足时无从兜底。用户规则：300环不会出现庭院/灵力都无法打造
        # 的物品，故等级解析成立时按归一类别补找周易条目。
        lvl = parse_required_level_item(text)
        if lvl is not None:
            entry = lingli_craft.find_item(f"{lvl[0]}-{lvl[1]}级{lvl[2]}")
    if entry is None:
        return None, "", "", None
    key = ("lingli", norm_text(entry.name), norm_text(target))
    return key, item, target, entry


def _lingli_bag_precheck(win, item, text, entry):
    """灵力打造前置背包预检（有则跳过打造）：返回 (found, info)。

    能用登记图标/类别规则复查的走 courtyard_craft 既有检索（只识别
    不打造）；未登记模板（金丹/灵心要诀/11级装备）返回 (None, 说明)
    按需要打造继续。天书残卷按通用图标模板扫背包 + 提示框卷号复核
    （含描述行「残卷第X卷」，2026-12-23）：背包已有任一可交卷号就
    跳过打造（此前恒跳过预检→每次都给已有的天书去老君丹房白跑/
    白耗灵力，且灵力打造失败后给与面板无物可交卡死）。
    """
    item = normalize_task_ocr(item or "")
    text = normalize_task_ocr(text or "")
    if "天书残卷" in (item or "") or "天书残卷" in (text or ""):
        vols = parse_required_volumes(text) or parse_required_volumes(item)
        if vols:
            return courtyard_craft.bag_has_volumes(win, vols, prefix=TAG)
        return None, "天书残卷卷号未解析，跳过背包预检"
    if "超级变身卡" in (item or "") or "超级变身卡" in (text or ""):
        return courtyard_craft.bag_has_alias(win, "超级变身卡", prefix=TAG)
    if "不可培养配饰" in (item or "") or "佩饰盒子" in (item or "") \
            or "不可培养配饰" in (text or "") or "佩饰盒子" in (text or ""):
        # 普通款「三级佩饰盒子」与周易灵力打造款「不可培养配饰3」都有
        # 图标模板：先按模板批量定位（悬停读名复核），未命中才类名全格
        # 悬停兜底（bag_has_accessory，2026-12-30 用户：有模板不该再逐格
        # 检查其它物品）
        return courtyard_craft.bag_has_accessory(win, prefix=TAG)
    if "装备" in (item or "") or "装备" in (text or ""):
        lvl = parse_required_level_item(text or item or "")
        if lvl is not None:
            if lvl[2] == "装备":
                # 「11~14级装备」等未登记类别/周易灵力打造款「11级装备」
                return courtyard_craft.bag_has_level(
                    win, lvl[0], lvl[1], prefix=TAG)
            return courtyard_craft.bag_has_category_level(
                win, lvl[2], lvl[0], lvl[1], prefix=TAG)
    ent = item_catalog.find_by_name(entry.name if entry else item) \
        or item_catalog.find_by_name(item)
    if ent is not None and ent.icon:
        return courtyard_craft.bag_has_registered(win, ent.name, prefix=TAG)
    return None, f"「{item}」未登记背包图标模板，跳过背包检查"


def _target_note(target):
    """日志用给与目标注记（目标未读出时省略，941/810 实机）。"""
    return f"（交给{target}）" if target else ""


def _give_tianshu_inexact(text):
    """天书残卷文案是否丢了/读坏卷号（「天书残卷第一卷」→「天书残卷」/
    「天书残卷第—卷」）。

    卷号解析为空须 2x 重识别补全：否则打造预检因卷号未解析跳过、直接
    去庭院打造（2026-12-30 18:41 实机换环过渡帧 1x 只读出「天书残卷」，
    背包预检被跳过白耗 1000 灵气），可为空时也无法按卷号复核背包。
    """
    text = text or ""
    return "天书残卷" in text and not parse_required_volumes(text)


def _craft_text_best(win, text):
    """打造预检文案：给与环 1x 文本不可用时 2x 重识别补全。

    810 实机：守卫帧 1x 读成「912属性的炼」（丢连字符+截断），区间/
    类别解析全失败、守卫静默退出。给与面板的 _give_text_best 不能直接
    复用——其采用 alt 要求文案完整（含给与目标），而目标换行读不出。
    守卫只在 follow 外层点链接前调用（每环 1~2 次）：给与环且 1x 可疑/
    名称不精确/解析不出可打造候选/天书残卷卷号丢失时截一帧 2x 重识别，
    只要可疑值消除、卷号补回或补全后能解析出可打造/灵力打造物品就采用
    （不要求目标可读）。正常环/非给与环零开销。
    """
    raw = text or ""
    suspect = _give_spec_suspect(raw)   # 归一修复前的原始 1x 可疑信号
    text = normalize_task_ocr(raw)
    if win is None or not text or not _give_ring_text(text):
        return text
    inexact = _give_level_inexact(text) or _give_attr_name_inexact(text)
    tianshu_inexact = _give_tianshu_inexact(text)

    def _known(t):
        it = parse_required_item(t)
        return bool(_is_courtyard_craftable(it, t)
                    or _craftable_attr_category(t) is not None
                    or lingli_craft.find_item(it))

    incomplete = not _give_text_complete(text)
    if not (suspect or inexact or tianshu_inexact
            or (incomplete and not _known(text))):
        return text
    alt = normalize_task_ocr(_give_text_zoom(win) or "")
    if not alt or alt == text:
        return text
    if (suspect and not _give_spec_suspect(alt)) \
            or (inexact and not (_give_level_inexact(alt)
                                 or _give_attr_name_inexact(alt))) \
            or (tianshu_inexact and not _give_tianshu_inexact(alt)) \
            or (not _known(text) and _known(alt)):
        log(f"{TAG}打造预检文案 2x 重识别补全：{alt[:60]}", "INFO")
        return alt
    return text


def _courtyard_craft_guard_impl(win, items, img_np):
    """follow.pre_click_handler：可打造给与环先查背包，缺物再去打造。

    用户 2026-12-19 规则「庭院优先，灵力兜底」：
    - 庭院聚灵台可打造（物品目录 craftable / 灵宝前缀 / 属性炼妖石
      类别 / 等级类别装备含宝宝装备）→ 先走庭院打造（耗灵气）；
    - 庭院不可打造或庭院失败 → 若物品在周易灵力打造清单内（
      lingli_craft.find_item）→ 去老君丹房找周易走灵力打造（耗灵力）；
    - 两者都不是非可打造环，直接复位状态返回（零开销）。
    两个开关 settings.load_sanbaihuan_courtyard_craft /
    load_sanbaihuan_lingli_craft（默认均开）分别关闭对应路线：庭院关→
    直接按灵力打造清单判定（重叠物品走灵力打造）；灵力关→只走庭院；
    都关→跳过打造（提示一次）。
    多选一给与（「A(40雅誉)或B(3雅誉)」两件可选，2026-12-31 用户规则）：
    也要背包预检（任一候选已有 → 跳过打造）；都不在背包时按雅誉顺序
    逐个候选尝试打造，贵的无法打造（无路线/灵气不足/灵力不足/失败）
    就换便宜的（见 _multi_offer_craft_guard）。
    同一任务键处理成功后不再重复；背包里已有任务物品则跳过打造
    （用户 2026-11-28）。背包检查无法判定时按需要打造继续。打造失败
    重试 COURTYARD_CRAFT_ATTEMPTS 次（庭院灵气不足/灵力不足不重试），
    连续 3 次失败升级 ERROR（用户规则）。
    无法提交物品时结束任务（用户 2026-12-31 规则，默认打开）：背包预检
    明确没有且全部打造路线失败时抛 GiveItemUnavailable 结束本次任务。
    """
    text = _craft_text_best(win, _task_text_from_items(items))
    if _is_multi_offer_text(text):
        _multi_offer_craft_guard(win, items, text)
        return
    cy_key, cy_item, cy_target = _courtyard_craft_key(items, text)
    ll_key, ll_item, ll_target, ll_entry = _lingli_craft_key(items, text)
    if cy_key is None and ll_key is None:
        _CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
        return
    # 300环打造开关（2026-12-19 用户规则，默认均开）：庭院打造/灵力打造
    cy_on = settings.load_sanbaihuan_courtyard_craft()
    ll_on = settings.load_sanbaihuan_lingli_craft()
    if not cy_on and not ll_on:
        disp_name = cy_item or ll_item
        disp_target = cy_target or ll_target
        note_key = ("off", norm_text(disp_name), norm_text(disp_target))
        if _CRAFT_TASK_STATE.get("note_key") != note_key:
            _CRAFT_TASK_STATE.update(key=None, done=False, fails=0,
                                     note_key=note_key)
            log(f"{TAG}庭院打造/灵力打造开关均已关闭，跳过打造"
                f"「{disp_name}」{_target_note(disp_target)}", "INFO")
        return
    if not cy_on:
        cy_key, cy_item, cy_target = None, "", ""
    if not ll_on:
        ll_key, ll_item, ll_target, ll_entry = None, "", "", None
    if cy_key is None and ll_key is None:
        # 开关关闭后剩余路线也不适用：不打造（等 follow 走原流程）
        _CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
        return
    if cy_key is not None:
        key, item, target = cy_key, cy_item, cy_target
    else:
        key, item, target = ll_key, ll_item, ll_target
    if _CRAFT_TASK_STATE["key"] == key and _CRAFT_TASK_STATE["done"]:
        return
    spec = _craftable_attr_category(text)
    lvl = parse_required_level_item(text or item or "")
    name = item  # 规范名兜底：预检异常时日志/打造仍用解析名
    try:
        if cy_key is not None:
            if spec is not None:
                # 类别型属性给与（「属性13的炼妖石」/「9-12属性的炼妖
                # 石」）：背包里任意一件属性达标的同类物品都算已有（含
                # 聚灵台打造的「属性N的<石名>」任务道具，用户 2026-11-30）
                cat, low, high = spec
                found, binfo = courtyard_craft.bag_has_category_item(
                    win, cat, low, high, prefix=TAG)
            elif lvl is not None and item_catalog.courtyard_level_craftable(
                    lvl[2], lvl[0], lvl[1]):
                # 等级类别装备（「1-2级宝宝装备」/「11~14级装备」）：
                # 预检口径同灵力链路（按提示框等级行判区间）
                if lvl[2] == "装备":
                    found, binfo = courtyard_craft.bag_has_level(
                        win, lvl[0], lvl[1], prefix=TAG)
                else:
                    found, binfo = courtyard_craft.bag_has_category_level(
                        win, lvl[2], lvl[0], lvl[1], prefix=TAG)
            else:
                name = _courtyard_craft_item_name(item, text)
                attr = _courtyard_craft_attr(item, text)
                if attr is not None:
                    found, binfo = courtyard_craft.bag_has_item(
                        win, name, prefix=TAG, attr_value=attr)
                elif len(item_catalog.find_all_by_name(name)) > 1:
                    # 同名多款图标（灵宝天威印两款印鉴）：bag_has_item 逐款
                    # 批量定位 + 悬停复核（bag_has_registered 只取首款图标）
                    found, binfo = courtyard_craft.bag_has_item(
                        win, name, prefix=TAG)
                else:
                    # 其余具名物品走灵力打造同一套预检：天书残卷按卷号
                    # （bag_has_volumes）、超级变身卡/三级不可培养配饰类名
                    # 全格悬停（bag_has_alias）、已登记条目图标+悬停读名
                    # 复核（bag_has_registered）——2026-12-30 面板清单
                    # 把这些物品的路线从灵力改成庭院优先后，这些专门复核
                    # 不能随路线切换丢失（卷号/类名/属性不符都要拦住）。
                    found, binfo = _lingli_bag_precheck(win, item, text, None)
        else:
            name = ll_entry.name if ll_entry is not None else item
            found, binfo = _lingli_bag_precheck(win, item, text, ll_entry)
    except Exception as e:  # noqa: BLE001 —— 背检异常按无法判定处理，不中断跟踪
        found, binfo = None, f"背包预检异常: {e}"
    if found:
        _CRAFT_TASK_STATE.update(key=key, done=True, fails=0)
        log(f"{TAG}任务物品「{name}」{_target_note(target)}{binfo}，跳过打造",
            "SYS")
        return
    if found is None:
        log(f"{TAG}背包预检未完成：{binfo}，按需要打造继续", "WARN")
    else:
        # 未命中也要留痕：预检报「只扫当前储物格」「面板不在前台」等
        # 过程信息是排查漏检（伍格未扫/提示框遮挡）的关键证据
        log(f"{TAG}背包预检：{binfo}", "INFO")
    routes = []
    if cy_key is not None:
        skip_note = ""
        if ll_entry is not None:
            # 2026-12-31 用户：上次聚灵台读数外推明确灵气不够本次所需，
            # 直接走灵力打造，不再每环白跑一趟庭院才发现「灵气不足」
            skip_note = courtyard_craft.spirit_insufficient_note(
                item_catalog.courtyard_craft_cost(name))
        if skip_note:
            log(f"{TAG}{skip_note}，跳过庭院打造直接走灵力打造", "SYS")
        else:
            routes.append(("courtyard", name))
        if ll_entry is not None:
            routes.append(("lingli", ll_entry.name))
    else:
        routes.append(("lingli", ll_entry.name))
    ok, info, last_label = False, "", ""
    for route, craft_name in routes:
        label = "庭院打造" if route == "courtyard" else "灵力打造"
        last_label = label
        if route == "courtyard":
            log(f"{TAG}任务需要可打造物品「{name}」{_target_note(target)}，"
                f"先到庭院聚灵台打造", "SYS")
            for attempt in range(1, COURTYARD_CRAFT_ATTEMPTS + 1):
                ok, info = courtyard_craft.craft_item(win, craft_name,
                                                      prefix=TAG)
                if ok:
                    break
                if "灵气不足" in (info or ""):
                    break  # 储量够不上需求，重试结论相同（直接转灵力打造）
                if attempt < COURTYARD_CRAFT_ATTEMPTS:
                    log(f"{TAG}庭院打造第 {attempt} 次失败：{info}，"
                        f"{COURTYARD_CRAFT_RETRY_GAP:.0f}s 后重试", "WARN")
                    time.sleep(COURTYARD_CRAFT_RETRY_GAP)
        else:
            tip = ("庭院打造失败，改走"
                   if any(r[0] == "courtyard" for r in routes) else "")
            log(f"{TAG}任务需要可打造物品「{name}」{_target_note(target)}，"
                f"{tip}老君丹房灵力打造「{craft_name}」", "SYS")
            for attempt in range(1, COURTYARD_CRAFT_ATTEMPTS + 1):
                ok, info = lingli_craft.craft_item(win, craft_name, prefix=TAG)
                if ok or "灵力不足" in (info or "") \
                        or "不是当前任务所需物品" in (info or ""):
                    break  # 灵力不足/非任务所需物品不重试（重试结论相同）
                if attempt < COURTYARD_CRAFT_ATTEMPTS:
                    log(f"{TAG}灵力打造第 {attempt} 次失败：{info}，"
                        f"{COURTYARD_CRAFT_RETRY_GAP:.0f}s 后重试", "WARN")
                    time.sleep(COURTYARD_CRAFT_RETRY_GAP)
        if ok:
            _CRAFT_TASK_STATE.update(key=key, done=True, fails=0)
            _sync_choice_crafted_state(text, target)
            log(f"{TAG}{label}完成：{info}", "SYS")
            return
        log(f"{TAG}{label}失败：{info}", "WARN")
    _CRAFT_TASK_STATE.update(key=key, done=False)
    _CRAFT_TASK_STATE["fails"] += 1
    level = "ERROR" if _CRAFT_TASK_STATE["fails"] >= 3 else "WARN"
    log(f"{TAG}{last_label}失败（连续 {_CRAFT_TASK_STATE['fails']} 次）："
        f"{info}", level)
    if found is False:
        # 背包预检明确没有任务物品且全部打造路线失败（灵气不足/灵力不足
        # 等）：开关「无法提交物品时结束任务」打开时直接结束本次 300环，
        # 不再跟踪/给与/重试空转（用户 2026-12-31 规则，默认打开）
        route_note = ("庭院打造与灵力打造均失败" if len(routes) > 1
                      else ("庭院打造失败" if routes[0][0] == "courtyard"
                            else "灵力打造失败"))
        _maybe_end_unable_to_give(
            f"无法提交物品「{name}」{_target_note(target)}："
            f"背包没有且{route_note}（{info}）")


def _offer_bag_precheck(win, name):
    """多选一候选的背包预检 → (found | None, 说明)。

    口径与单候选守卫一致：属性类别（炼妖石定值/区间）→ 类别逐格悬停
    （bag_has_category_item）；等级类别 → bag_has_category_level /
    bag_has_level；具名属性物品（属性13的云罗帐）→ bag_has_item 带
    属性值复核；其余（天书卷号/类名别名/等级/已登记图标）走
    _lingli_bag_precheck。异常按无法判定（None）处理，调用方继续打造。
    """
    oname = _resolve_item_name_ocr(name or "")
    try:
        spec = _craftable_attr_category(oname)
        if spec is not None:
            cat, low, high = spec
            return courtyard_craft.bag_has_category_item(
                win, cat, low, high, prefix=TAG)
        lvl = parse_required_level_item(oname)
        if lvl is not None and lvl[2].endswith("装备"):
            if lvl[2] == "装备":
                return courtyard_craft.bag_has_level(
                    win, lvl[0], lvl[1], prefix=TAG)
            return courtyard_craft.bag_has_category_level(
                win, lvl[2], lvl[0], lvl[1], prefix=TAG)
        attr, cat = parse_required_attr_item(oname)
        if attr is not None and cat:
            return courtyard_craft.bag_has_item(
                win, _resolve_attr_item_name(cat), prefix=TAG,
                attr_value=attr)
        return _lingli_bag_precheck(win, oname, oname, None)
    except Exception as e:  # noqa: BLE001 —— 背检异常按无法判定处理
        return None, f"背包预检异常: {e}"


def _multi_offer_bag_precheck(win, ordered):
    """多选一候选逐个背包预检 → (命中候选名 | None, 说明列表)。

    天书残卷各卷合并卷号一次扫描（bag_has_volumes，避免逐卷重复开包）；
    其余候选逐个 _offer_bag_precheck。任一候选 found=True 即跳过打造。
    """
    infos = []
    tian_vols, tian_name = set(), ""
    for offer in ordered:
        oname = _resolve_item_name_ocr(offer.name)
        if "天书残卷" in oname:
            vols = set(offer.volumes or ()) | parse_required_volumes(oname)
            if vols:
                tian_vols |= vols
                tian_name = tian_name or oname
                continue
        found, binfo = _offer_bag_precheck(win, oname)
        infos.append((oname, found, binfo))
        if found:
            return oname, infos  # 任一候选已有：立即停（省后续开包）
    if tian_vols:
        try:
            found, binfo = courtyard_craft.bag_has_volumes(
                win, sorted(tian_vols), prefix=TAG)
        except Exception as e:  # noqa: BLE001 —— 背检异常按无法判定处理
            found, binfo = None, f"背包预检异常: {e}"
        infos.append((tian_name, found, binfo))
        if found:
            return tian_name, infos
    return None, infos


def _multi_offer_craft_guard(win, items, text):
    """多选一给与环 pre_click：背包预检 → 缺物按雅誉顺序逐项打造。

    用户 2026-12-31 规则「二选一也需要预检，如果贵的无法打造，就打造
    便宜的」：
    1. 任一候选已在背包（_multi_offer_bag_precheck）→ 标记已处理跳过
       打造，照常去给与；
    2. 都不在背包 → 按雅誉顺序（高雅誉优先=贵的在前）走可打造候选清单
       （_choice_craft_candidates），逐个尝试；贵的无打造路线或打造
       失败（灵气不足/灵力不足等）立即换下一个便宜的候选；
    3. 全部失败：记失败次数（连续 3 次 ERROR），交回给与面板侧
       （_choice_craft_fallback）按冷却重试。
    两个打造开关均关闭 / 没有任何可打造候选时同单候选路径复位返回。
    """
    offers = list(task_info.parse_give_offers(text) or ())
    ordered = task_info.order_give_offers(
        offers, high_first=settings.load_give_honor_high_first())
    target = _stable_give_target(items, text)
    candidates = _choice_craft_candidates(ordered, target)
    if not candidates:
        _CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
        return
    key = ("multi", tuple(norm_text(o.name) for o in ordered),
           norm_text(target))
    if _CRAFT_TASK_STATE["key"] == key and _CRAFT_TASK_STATE["done"]:
        return
    hit, infos = _multi_offer_bag_precheck(win, ordered)
    for name, found, binfo in infos:
        if found:
            log(f"{TAG}任务物品「{name}」{_target_note(target)}{binfo}，"
                f"跳过打造", "SYS")
        elif found is None:
            log(f"{TAG}背包预检未完成：{binfo}，按需要打造继续", "WARN")
        else:
            log(f"{TAG}背包预检：{binfo}", "INFO")
    if hit is not None:
        _CRAFT_TASK_STATE.update(key=key, done=True, fails=0)
        return
    ok, info, label = _try_craft_candidates(win, candidates, target)
    if ok:
        _CRAFT_TASK_STATE.update(key=key, done=True, fails=0)
        # 面板侧去重：守卫已打造成功，给与面板若仍逐格扫不出成品不得
        # 再重复打造（与 _choice_craft_fallback 共用同一候选键）
        _sync_choice_crafted_state(text, target)
        log(f"{TAG}{label}完成：{info}", "SYS")
        return
    _CRAFT_TASK_STATE.update(key=key, done=False)
    _CRAFT_TASK_STATE["fails"] += 1
    level = "ERROR" if _CRAFT_TASK_STATE["fails"] >= 3 else "WARN"
    log(f"{TAG}打造失败（连续 {_CRAFT_TASK_STATE['fails']} 次）：{info}",
        level)
    if infos and all(found is False for _n, found, _b in infos):
        # 全部候选背包预检均明确没有且打造都失败 → 无法提交物品
        names = "、".join(dict.fromkeys(c[1] for c in candidates))
        _maybe_end_unable_to_give(
            f"无法提交物品（{names}）：背包没有且庭院打造/灵力打造均失败"
            f"（{info}）")


# ---- 类别型给与：属性炼妖石（用户 2026-11-27）----
# 实机两种任务目的：
# - 定值「找到属性13的炼妖石(获得5点雅誉)，并给予梅花仙」；
# - 区间「快去找到一个9-12属性的炼妖石(2点雅誉)，并将其交给乌鸡国御林军」
#   （2026-11-27 可乐可口实机）。
# 文案只写类别，背包里任意一件属性达标（定值相等 / 落在区间内）的该类
# 物品都可交（用户说明「可以在很多个候选里选任意一个」）。候选取物品
# 目录里该类别下的**全部**登记物品（用户 2026-11-30：属性13的炼妖石，
# 所有类别为炼妖石的都是候选，包括聚灵台打造的「属性13的xxx」）——
# 登记 attr_value 只是采集样本的属性，同一物品实例可能是 +8/+9/+10/+13；
# 炼妖石模板已裁掉数量/属性角标（同图任意 +N 款均命中），最终属性由
# 给与面板悬停提示框复核（give_flow.pick_and_give_attr：抗性行，或打造
# 款名称「属性N的」前缀）。
_ATTR_ITEM_RE = re.compile(r"属性\s*(\d+)\s*的\s*([^\s，,（(；;。]+)")
# 区间语序两种都支持：数字区间在「属性」前（9-12属性的炼妖石，实机）与
# 在「属性」后（属性9-12的炼妖石）
_ATTR_RANGE_RE = re.compile(
    r"(?:(\d+)\s*[-~～至到—–]\s*(\d+)\s*属性"
    r"|属性\s*(\d+)\s*[-~～至到—–]\s*(\d+))"
    r"\s*的?\s*([^\s，,（(；;。]+)")


def _normalize_attr_category(cat):
    """属性类给与的类别名归一：OCR 变体并到「炼妖石」。

    - 短变体：「炼女」「炼妖右」（≤3 字）；
    - 世界浮字混入：「9-12属性的炼公主的货郎妖石」——追踪区 OCR 会把
      面板右缘外的世界浮字（如「公主的货郎」）拼进类别（2026-11-28
      23:05 实机），以「炼」开头且含「妖石」一律归一。具体物品名
      （如炼狱战斧）不含「妖石」，不会被误并。
    """
    cat = (cat or "").strip()
    if not cat.startswith("炼"):
        return cat
    if len(cat) <= 3 or "妖石" in cat:
        return "炼妖石"
    return cat


def parse_required_attr_item(text):
    """「找到属性13的炼妖石」→ (13, "炼妖石")；非属性类文案 → (None, "")。"""
    m = _ATTR_ITEM_RE.search(text or "")
    if not m:
        return None, ""
    return int(m.group(1)), _normalize_attr_category(m.group(2))


def parse_required_attr_range(text):
    """「找到一个9-12属性的炼妖石」→ (9, 12, "炼妖石")；非区间文案 → None。"""
    m = _ATTR_RANGE_RE.search(text or "")
    if not m:
        return None
    lo = m.group(1) or m.group(3)
    hi = m.group(2) or m.group(4)
    return int(lo), int(hi), _normalize_attr_category(m.group(5))


def _attr_category_spec(text):
    """类别型属性给与 → (类别, 属性下界, 上界)；非类别/未登记类别 → None。

    定值「找到属性13的炼妖石」与区间「找到一个9-12属性的炼妖石」都按
    物品目录里该类别下的**全部**登记物品取候选（用户 2026-11-30：属性13
    的炼妖石，所有类别为炼妖石的都是候选，包括聚灵台打造出来的「属性13
    的xxx」——登记表 attr_value 只是采集样本的属性，同一物品实例可能是
    +8/+9/+10/+13，不能用来缩小候选）。属性后是具体物品名（「属性13的
    云罗帐」）时目录没有该类别 → None，走同名条目/可打造物品路径。
    """
    fixed = parse_required_attr_item(text)
    if fixed[0] is not None and fixed[1]:
        cat, low, high = fixed[1], fixed[0], fixed[0]
    else:
        rng = parse_required_attr_range(text)
        if rng is None:
            return None
        low, high, cat = rng
    return (cat, low, high) if item_catalog.find_by_category(cat) else None


def _craftable_attr_category(text):
    """类别型属性给与且类别可庭院打造 → (类别, low, high)；否则 None。

    单件可打造物品（「属性13的云罗帐」）走物品目录 craftable 路径；
    类别型（「属性13的炼妖石」）按庭院面板的属性泛用槽判定
    （item_catalog.courtyard_attr_craftable：炼妖石槽位属性 9 / 13，
    2026-12-30 实机面板清单），缺物同样先去庭院打造（用户 2026-11-30）。
    """
    spec = _attr_category_spec(text)
    if spec is None:
        return None
    cat, low, high = spec
    return spec if item_catalog.courtyard_attr_craftable(cat, low, high) \
        else None


# ---- 等级类别型给与：宝宝装备（用户 2026-11-27）----
# 追踪实机「·急人所急[江湖历练任务] 快去找到一个1级或2级宝宝装备
# (4点雅誉)，并将其交给村长」：文案只写类别与等级范围，背包里任意一件
# 等级达标的宝宝装备都可交（用户提供庄子/粗布衣/木筝三个模板，实机
# 悬停提示框均「等级：1级」）。等级由 give_flow.pick_and_give_level 读
# 提示框「等级：N级」行复核；候选来自 items.py 登记 category="宝宝装备"、
# attr_value=等级的物品。
_LEVEL_ITEM_RE = re.compile(
    r"(\d+)\s*"
    r"(?:级\s*(?:[-~～至到—–、,，或和及]\s*(\d+)\s*级)?"
    r"|[-~～至到—–]\s*(\d+)\s*级)"
    r"\s*的?\s*([^\s，,（(；;。]+)")


def _normalize_level_category(cat):
    """等级类给与的类别名归一（OCR「宝宝装各」「宝宝备」→ 宝宝装备）。

    2026-12-09 实机：追踪「找到1级或2级宝宝装备」被读成「…宝宝备」
    （丢「装」字），旧归一只认含「宝宝装」的变体，「宝宝备」原样进入
    find_by_category_range → 空候选 → 掉进未登记物品全格悬停（关键词
    「1级或2级宝宝备」对不上任何提示行），即使面板里有 1 级宝宝装备
    也永远给不出去。等级类文案没有其它含「宝宝」的类别，[宝宝] 一并
    归一到「宝宝装备」。
    """
    cat = (cat or "").strip()
    if "宝宝" in cat or "孩子" in cat:
        return "宝宝装备"
    return cat


def parse_required_level_item(text):
    """「找到一个1级或2级宝宝装备」→ (1, 2, "宝宝装备")；非等级类 → None。

    支持「1级或2级」「1-2级」「1级、2级」「1级」等写法；单级文案区间
    退化为 (N, N)。类别只作区间候选过滤，未登记类别自然无候选。
    """
    m = _LEVEL_ITEM_RE.search(text or "")
    if not m:
        return None
    lo = int(m.group(1))
    hi = int(m.group(2) or m.group(3) or lo)
    if lo > hi:
        lo, hi = hi, lo
    return lo, hi, _normalize_level_category(m.group(4))


# ---- 答题类环：千古一题（2026-11-27 用户实机）----
# 流程：追踪「千古一题[江湖历练任务]」→ 点追踪链接走到赵大 → 开场白
# 「…回答我的千古三题」+ 三个绿字选项（首项「这人到底靠谱不……也罢
# 横竖一试」开始答题）→ 三题诗句问答：一条白色诗句行（给出上一句）+
# 四个绿色诗句选项（下一句候选）→ 按诗句库（core/poem_bank.py，跨任务
# 复用）点正确的下一句；三题后赵大长对话（无选项）由剧情兜底点屏推进，
# 任务推进到下一环（挖宝）。题库未收录的题（含 OCR 严重误读、非诗句
# 题如好友好感度问答）兜底点**第一个**绿色选项（用户 2026-11-30 规则；
# 旧实现随机点，且问题行识别失败时一次都不点）。
QUIZ_INTRO_TEXT = "回答我的千古三题"
QUIZ_START_OPTION = "这人到底靠谱不"
# 答题文本紧裁剪区（2026-11-27 实机标定）：生产 DIALOG_REGION 大裁剪
# 对 4 行选项的行检测会合并/漏检（同帧实测只检出 2 行），紧裁剪
# (420,360,760,500) 同帧 4 行全检出（含正确答案 0.997）——答题链路是
# 低频路径，多一次区域 OCR（~0.1-0.2s）换正确率。
QUIZ_OCR_REGION = (420, 360, 760, 500)
# 备用裁剪：主裁剪行检测偶发把相邻选项合并/漏检时换一档再试一次
# （2026-11-27 离线实测同一帧两档裁剪检出的行集合互补；仅在主裁剪
# 已见绿字选项迹象时启用，无选项的剧情长对话不付第二次 OCR）
QUIZ_OCR_FALLBACK = (425, 375, 640, 490)
# 问题/选项行左缘带上界：标准对话框文案列左缘实测 x=433~448；右侧
# 世界玩家名字浮标实测 x≥544，用带上界排除（防随机兜底点到玩家名）
QUIZ_TEXT_X_MAX = 520
QUIZ_OPTION_DX = 40          # 选项与问题行左缘的水平容差
QUIZ_OPTION_MAX_DY = 200     # 选项须在问题行下方该距离内
QUIZ_QUESTION_MIN_LEN = 3    # 诗句问题行长度范围（norm_text 后）
QUIZ_QUESTION_MAX_LEN = 12
# 问答会话结束后的追踪补点（2026-11-28 用户反馈）：连环两个同型环且
# 行首 NPC 名相同时追踪文案完全相同（签名不变），follow 的「签名未变
# 不点新链接」门会一直等到 15s 寻路停滞看门狗才补点——用户实机反馈
# 「如果连环两个任务一样，很高概率是等 15s 兜底重新寻路」。问答对话
# （开场白/诗句题/收尾剧情）关闭即代表本环已推进（或答题中断），此时
# 若追踪文案仍是会话开始时那个千古一题，补点一次追踪链接立即重新
# 寻路。对话关闭后留 QUIZ_RECLICK_GRACE 秒等追踪面板更新——下一环是
# 别的类型/别的 NPC 时文案会变化，交 follow 正常链点新链接，不抢点
# （防同一链接双点，2026-11-28 实机 20:46:19/21 双点教训）。
QUIZ_RECLICK_GRACE = 2.0
_QUIZ_SESSION = {"seen": False, "sig": "", "reclicked": False,
                 "gone_at": 0.0}


def _quiz_ring(items):
    """是否处于千古一题环（追踪文案判定）。

    正常含「千古」；半透明面板压在明亮背景上时 OCR 会把「千」误读成
    「干/F」（2026-11-30 实机：标题读成「题[江湖历练任务]」「F古」、
    描述读成「他的干古谜题」），旧判定整环失效、答题对话无人点击。
    此时按描述锚点「千古谜题」做单字容错模糊匹配（干古/千占等同长
    误读 ratio 0.75 命中）；其他环的追踪文案不含相近短语。
    """
    text = _task_text_from_items(items)
    if "千古" in text:
        return True
    return _fuzzy_contains(text, "千古谜题", threshold=0.75)


def _quiz_dialog_open(items, img_np):
    """问答对话是否在场：标准对话框模板命中，或暗色无边框框的绿字选项行。

    好友好感度这类非诗句题使用无边框暗色对话框（2026-11-30 实机：标准
    对话框模板分仅 0.704 < 0.79），模板门会把它当成「无对话」。检测不到
    模板时改用对话区绿字选项行（本帧 OCR 已有，零额外成本）作为直接
    信号；行走/空场景没有绿字选项行，不会误开。
    """
    if img_np is None:
        return False
    if dialog_frame_score(img_np) >= DIALOG_FRAME_THRESHOLD:
        return True
    return _quiz_option_band(items, img_np)


def _quiz_session_tick(win, items, img_np):
    """千古一题问答会话跟踪：对话关闭而追踪文案未变 → 补点追踪链接。

    返回 True 仅在本帧真正补点了追踪链接（帧已过期）时。
    会话签名取对话开始时的追踪签名，对话期间不跟随刷新：环推进后
    追踪可能先于对话关闭更新，跟着刷会把「文案已变」误判成「未变」，
    导致 follow 与本函数各点一次新链接。签名未读出时不做判断，等下一轮。
    """
    if not _quiz_ring(items):
        _QUIZ_SESSION.update(seen=False, sig="", reclicked=False, gone_at=0.0)
        return False
    st = _QUIZ_SESSION
    now = time.time()
    dialog_open = _quiz_dialog_open(items, img_np)
    if dialog_open:
        if not st["seen"] or not st["sig"]:
            st["sig"] = _track_sig_key(items, img_np) or st["sig"]
        st.update(seen=True, reclicked=False, gone_at=0.0)
        return False
    if not st["seen"] or st["reclicked"]:
        return False
    sig = _track_sig_key(items, img_np)
    if not sig or not st["sig"]:
        return False  # 追踪行未读出：等下一轮复读，不作判断
    if sig != st["sig"]:
        # 追踪文案已变（下一环换了类型/目标）：交 follow 正常链点新链接
        st.update(seen=False, sig="", reclicked=False, gone_at=0.0)
        return False
    if not st["gone_at"]:
        st["gone_at"] = now
        return False
    if now - st["gone_at"] < QUIZ_RECLICK_GRACE:
        return False
    st["reclicked"] = True
    ok, info = task_tracker.track_task(win, TASK_TITLE,
                                       pre_items=(items, img_np))
    if ok:
        app_utils.mark_track_walk()
        log(f"{TAG}千古一题：问答对话结束且追踪文案未变，已补点追踪链接重新寻路",
            "SYS")
    else:
        log(f"{TAG}千古一题：问答对话结束补点追踪链接失败: {info}", "WARN")
    return True


def _quiz_question_row(qitems, img_np):
    """答题帧里定位诗句问题行（白字、绿字选项上方最近的短行）。"""
    green_tops = [r[1] for _t, r, _s in qitems
                  if task_tracker.is_green_text(img_np, r)]
    if not green_tops:
        return None
    top = min(green_tops)
    best = None
    for txt, rect, score in qitems:
        if score < 0.55 or task_tracker.is_green_text(img_np, rect):
            continue
        if not (task_tracker.PANEL_MAX_X <= rect[0] <= QUIZ_TEXT_X_MAX):
            continue
        n = norm_text(txt)
        if not (QUIZ_QUESTION_MIN_LEN <= len(n) <= QUIZ_QUESTION_MAX_LEN):
            continue
        # 须紧邻最上方绿字选项：覆盖 OCR 框重叠（实测问题框底 400、
        # 首选项框顶 400），同时排除对话框上方的 NPC 名/世界浮名
        if rect[3] > top + 8 or top - rect[3] > 40:
            continue
        if best is None or rect[3] > best[1][3]:
            best = (txt, rect)
    return best


def _quiz_option_rows(qitems, img_np, qrect):
    """问题行下方的绿字选项行（左缘对齐、限定在对话框文案列）。"""
    rows = []
    for txt, rect, score in qitems:
        if score < 0.55 or not task_tracker.is_green_text(img_np, rect):
            continue
        if not (task_tracker.PANEL_MAX_X <= rect[0] <= QUIZ_TEXT_X_MAX):
            continue
        if abs(rect[0] - qrect[0]) > QUIZ_OPTION_DX:
            continue
        if rect[1] < qrect[1] or rect[1] - qrect[3] > QUIZ_OPTION_MAX_DY:
            continue
        rows.append((txt, rect, score))
    return rows


def _quiz_option_band(qitems, img_np):
    """帧内是否有对话框文案列的绿字行（判断要不要换裁剪重试）。"""
    return any(it[2] >= 0.55 and task_tracker.is_green_text(img_np, it[1])
               and task_tracker.PANEL_MAX_X <= it[1][0] <= QUIZ_TEXT_X_MAX
               for it in qitems)


def _quiz_green_rows(qitems, img_np):
    """对话文案列的绿字行（按 y 排序）；问题行识别不出时的选项兜底。

    非诗句题（好友好感度问答）的问题行远超诗句行长度上限，问题行判定
    返回 None，但选项仍是左对齐的绿字纵向列表。只收与最上方绿字行左缘
    相近（QUIZ_OPTION_DX 内）的成组行：剧情长对话里的行内绿色链接位置
    参差，不满足对齐时不做兜底点击。少于 2 行返回空（无选项可点）。
    """
    rows = []
    for txt, rect, score in qitems:
        if score < 0.55 or not task_tracker.is_green_text(img_np, rect):
            continue
        if not (task_tracker.PANEL_MAX_X <= rect[0] <= QUIZ_TEXT_X_MAX):
            continue
        rows.append((txt, rect, score))
    rows.sort(key=lambda it: (it[1][1], it[1][0]))
    if len(rows) < 2:
        return []
    anchor = rows[0][1][0]
    aligned = [it for it in rows if abs(it[1][0] - anchor) <= QUIZ_OPTION_DX]
    return aligned if len(aligned) >= 2 else []


# 兜底点第一个选项的同文案防抖（秒）：点错/未推进时避免每轮询连点
# （2026-11-29 连点教训；下一题选项文案不同则不受影响）
QUIZ_FALLBACK_DEBOUNCE = 3.0
_QUIZ_FALLBACK = {"text": "", "at": 0.0}


def _quiz_tick(win, items, img_np):
    """千古一题处理：开场点开始选项；诗句题点下一句；未收录点第一个。"""
    # 环判定见 _quiz_ring：「千古」宽松匹配 + 「千古谜题」单字容错兜底
    # （半透明面板上「千」被误读成「干/F」，2026-11-30 实机）
    if not _quiz_ring(items):
        return False
    dlg = [it for it in (items or [])
           if it[2] >= 0.55 and it[1][0] >= task_tracker.PANEL_MAX_X]
    if not dlg:
        return False
    # 开场白 → 点「这人到底靠谱不……也罢横竖一试」开始答题
    if _dialog_text_present(dlg, QUIZ_INTRO_TEXT):
        ok = click_green_option_safe(win, items, img_np, QUIZ_START_OPTION,
                                     prefix=TAG)
        if ok:
            log(f"{TAG}答题（千古一题）：已点击开始答题选项", "SYS")
        return ok
    # 诗句题：对话在场才做紧裁剪 OCR（行走/空场景零额外开销）。无边框
    # 暗色对话框（好友好感度题）模板分只有 ~0.70，用绿字选项行兜底判定
    # 在场（见 _quiz_dialog_open）
    if not _quiz_dialog_open(items, img_np):
        return False
    qitems, _ = game_map.ocr_region(img_np, QUIZ_OCR_REGION)
    qrow = _quiz_question_row(qitems, img_np)
    opts = _quiz_option_rows(qitems, img_np, qrow[1]) if qrow else []
    if len(opts) < 2 and (qrow is not None or _quiz_option_band(qitems, img_np)):
        # 主裁剪行检测偶发合并/漏检：有所见（问题行或绿字选项）才换一档
        # 裁剪再试；无选项的剧情长对话（三题后的赵大长对话）不做第二次 OCR
        alt, _ = game_map.ocr_region(img_np, QUIZ_OCR_FALLBACK)
        alt_row = _quiz_question_row(alt, img_np)
        alt_opts = _quiz_option_rows(alt, img_np, alt_row[1]) if alt_row else []
        if len(alt_opts) > len(opts):
            qitems, qrow, opts = alt, alt_row, alt_opts
    if qrow is not None:
        qtxt = qrow[0]
        ans = poem_bank.answer_for(qtxt)
        if ans is not None:
            # 选项行检测不全时退到绿字行集合找答案，别把已解题当未收录
            cand = opts if len(opts) >= 2 \
                else _quiz_green_rows(qitems, img_np)
            if cand:
                ok = click_green_option_safe(win, cand, img_np, ans,
                                             prefix=TAG)
                if ok:
                    log(f"{TAG}答题（千古一题）：{qtxt} → {ans}", "SYS")
                return ok
    # 兜底（用户 2026-11-30）：题库未收录、或问题行没识别出来（好友好感度
    # 这类非诗句题超出诗句问题行判定）→ 直接点最上面的第一个绿字选项
    rows = opts if len(opts) >= 2 else _quiz_green_rows(qitems, img_np)
    if len(rows) < 2:
        return False
    rows.sort(key=lambda it: (it[1][1], it[1][0]))
    txt = rows[0][0]
    now = time.time()
    if txt == _QUIZ_FALLBACK["text"] \
            and now - _QUIZ_FALLBACK["at"] < QUIZ_FALLBACK_DEBOUNCE:
        return True  # 同文案刚点过：本轮不再连点
    ok = _click_green_option_once(win, rows, img_np, txt, prefix=TAG)
    if ok:
        _QUIZ_FALLBACK.update(text=txt, at=now)
        qdesc = (f"诗句「{qrow[0]}」" if qrow is not None
                 else "问题行未识别")
        log(f"{TAG}答题（千古一题）：{qdesc}，题目不在题库，兜底点第一个"
            f"选项「{txt}」", "WARN")
    return ok


# ---- 捕捉类环：贵人相助（用户 2026-11-27 实机）----
# 追踪「到五指山抓回出逃的召唤兽宝宝（猴宝宝、蟾宫兔宝宝或者赭炎宝宝）
# 并将其带回给主人」：点绿色链接自动寻路到目标地图（实机五指山 292,91
# 附近）→ 到达后降落 → 右键点地面走动直到暗雷遭遇 → 战斗由注入的捕捉
# 计划执行（battle.set_battle_plan：第 1 回合「捕捉」点选宝宝、召唤兽
# 「防御」，第 2 回合人物「逃跑」+ 召唤兽「防御」；捕捉一次必定成功）→
# 退出战斗后追踪变为「找到<NPC>交还召唤兽宝宝。」（实机女力士/张小虎），
# 交还由 follow 正常链路完成。
# 到达/降落/走位流程与名望「蛟魔复仇」暗雷链路同款（等寻路启动→目标
# 地图内位置稳定→降落；站定才点世界、右键点地面、走动中不点），按任务
# 模块隔离规则在本模块独立实现，不跨任务引用。
#
# 触发词只取追踪行行首稳定段（2026-11-27 实机教训）：追踪面板半透明，
# 行尾文字叠在移动/明亮背景上 OCR 会整段丢失——「到五指山抓回出逃的
# 召唤兽宝」实测被读成「到五指山抓回出逃的召唤」（19:12:03 补点链接
# 日志），旧触发词含行尾「兽」字，连续 3 轮缺失即误判环结束：战斗计划
# 被清、状态机复位且不再重新武装，人物到达五指山后既不降落也不走位
# （19:11:50 实机，就是用户报告的「没有下飞机」帧）。行首「抓回出逃」
# 在暗色面板左侧，稳定可读；目标地图仍由 CAPTURE_MAP_RE 独立解析。
CAPTURE_RING_KEYWORD = "抓回出逃"
CAPTURE_MAP_RE = re.compile(r"到([一-鿿]{2,8}?)抓回")
CAPTURE_BABY_NAMES = ("猴宝宝", "蟾宫兔宝宝", "赭炎宝宝")
# 触发词连续缺失轮询数 → 清除战斗计划（防战斗帧误清；同暗雷链路 5 轮。
# 空 OCR 帧不计缺失，见 _capture_tick；2.5s 窗口足以盖过加载/遮挡过渡帧）
CAPTURE_ABSENT_RESET = 5
CAPTURE_MOVE_DELTA = 5          # 寻路启动位移判定（像素）
CAPTURE_MOVE_WAIT = 12.0        # 未见位移视为已在目的地的超时（秒）
CAPTURE_ARRIVE_POLLS = 3        # 到达判定：位置连续稳定轮询数
CAPTURE_POS_TOLERANCE = 3       # 到达判定：坐标稳定容差（像素）
CAPTURE_POS_CHECK_INTERVAL = 1.0  # 位置读取限频（秒）
CAPTURE_LAND_RETRY_AFTER = 5.0  # 降落失败重试间隔（秒）
CAPTURE_WALK_CHECK_INTERVAL = 0.5  # 走位检查最小间隔（秒）
CAPTURE_WALK_MIN_INTERVAL = 2.0    # 两次走位点击最小间隔（秒）
# 站定判定（坐标直接信号，2026-11-27 用户实机反馈「走到目标点站住、
# 等了一下才点下一点」）：五指山位置标签背后是动态场景，WalkGuard 像素
# 差分易持续判「移动」，只能走 3s+1.2s 的坐标复核长路径（五庄观同款
# 教训）——每次走位后白站 ~3s（19:23:35/41/47 实测每 6s 一次走位）。
# 走位阶段改用地图坐标：走动时数字持续变化、站定时读数相同。轮询
# 0.5s，连续 CAPTURE_STAND_POLLS 次相同（3 次采样跨度 ≈1s，对齐
# WalkGuard 两次复核 1.2s 的标定）即判站定；坐标不可读时回退像素判定。
CAPTURE_STAND_POLLS = 2
# 走位点四点轮换（窗口坐标，同暗雷链路的安全世界区四角，避开追踪面板/
# 底部快捷栏/右侧血蓝）：对角穿越屏幕，单次走位距离最大
CAPTURE_WALK_POINTS = ((430, 660), (950, 230), (950, 660), (430, 230))

_CAP_STATE = {"armed": False, "phase": 0, "target": None, "missing": 0,
              "pos_at": 0.0, "land_at": 0.0, "walk_from": None,
              "move_seen": False, "walk_at": 0.0, "stable": 0,
              "last_pos": None, "walk_click_at": 0.0, "walk_idx": 0,
              "stand_pos": None, "stand_hits": 0, "first_walk": False}
_CAP_FRAME = {"key": None, "img": None, "pos": None}
_UNSET = object()
_CAP_WALK_GUARD = WalkGuard()


def parse_capture_map(text):
    """捕捉环文案 → 目标地图（「到五指山抓回出逃的召唤兽宝宝」→ 五指山）。"""
    m = CAPTURE_MAP_RE.search(text or "")
    return m.group(1) if m else ""


def capture_map_match(current, target):
    """当前位置地名与捕捉目标地图是否一致（等长 ≥3 字容 1 字 OCR 误读）。"""
    if not current or not target:
        return False
    if current == target:
        return True
    if len(current) == len(target) >= 3:
        return sum(a != b for a, b in zip(current, target)) <= 1
    return False


def _cap_shared_img(win, items):
    """extras 链共享帧（按 id(items) 缓存，每轮询只截一帧）。"""
    key = id(items)
    if _CAP_FRAME["key"] != key:
        _CAP_FRAME.update(key=key, img=win.capture(force_activate=False),
                          pos=_UNSET)
    return _CAP_FRAME["img"]


def _cap_pos(win, items):
    """共享帧上的地图位置读取（结果按帧缓存，None 也缓存）。"""
    img = _cap_shared_img(win, items)
    if _CAP_FRAME["pos"] is _UNSET:
        _CAP_FRAME["pos"] = (None if img is None
                             else game_map.read_map_position(win, img=img))
    return _CAP_FRAME["pos"]


def _capture_reset():
    """捕捉环状态复位（环结束/新环开始时调用；战斗计划由调用方清除）。"""
    _CAP_STATE.update(armed=False, phase=0, target=None, missing=0,
                      pos_at=0.0, land_at=0.0, walk_from=None,
                      move_seen=False, walk_at=0.0, stable=0,
                      last_pos=None, walk_click_at=0.0, walk_idx=0,
                      stand_pos=None, stand_hits=0, first_walk=False)
    _CAP_FRAME.update(key=None, img=None, pos=_UNSET)
    _CAP_WALK_GUARD.reset()


def _capture_step_arrival(win, items, now):
    """phase 0：等寻路启动 → 目标地图内位置稳定 → 降落（同暗雷链路）。"""
    st = _CAP_STATE
    pos = _cap_pos(win, items)
    if pos is None:
        return False  # 位置不可读（加载/飞行过渡帧）：下轮再查
    if not st["move_seen"]:
        if st["walk_from"] is None:
            st["walk_from"] = pos
            st["walk_at"] = now
        moved = (pos[0] != st["walk_from"][0]
                 or abs(pos[1] - st["walk_from"][1]) > CAPTURE_MOVE_DELTA
                 or abs(pos[2] - st["walk_from"][2]) > CAPTURE_MOVE_DELTA)
        if moved:
            st["move_seen"] = True
            log(f"{TAG}捕捉环：寻路已启动，等待到达{st['target']}后降落", "INFO")
        elif now - st["walk_at"] >= CAPTURE_MOVE_WAIT:
            st["move_seen"] = True
            # 12s 无位移 = 已连续站定：直接视为到达稳定（同暗雷链路）
            st["last_pos"] = pos
            st["stable"] = CAPTURE_ARRIVE_POLLS
            log(f"{TAG}捕捉环：未见位移（可能已在{st['target']}），按到达处理",
                "INFO")
        else:
            return False
    pos = _cap_pos(win, items)
    if pos is None:
        return False
    if not capture_map_match(pos[0], st["target"]):
        st["stable"] = 0  # 仍在其它地图寻路中：稳定计数清零
        st["last_pos"] = pos
        return False
    last = st["last_pos"]
    if (last is not None and pos[0] == last[0]
            and abs(pos[1] - last[1]) <= CAPTURE_POS_TOLERANCE
            and abs(pos[2] - last[2]) <= CAPTURE_POS_TOLERANCE):
        st["stable"] += 1
    else:
        st["stable"] = 0
    st["last_pos"] = pos
    if st["stable"] < CAPTURE_ARRIVE_POLLS:
        return False  # 到达但仍在移动：等停下
    if now - st["land_at"] < CAPTURE_LAND_RETRY_AFTER:
        return False  # 降落失败后的重试间隔未到
    st["land_at"] = now
    log(f"{TAG}捕捉环：已到达{st['target']}，执行降落", "SYS")
    ok, info = zuoqi.ensure_landed(win)
    _closed, cinfo = zuoqi.close_feixingyuqi_panel(win)  # 降落后面板保持打开
    log(f"{TAG}捕捉环：降落{'成功' if ok else '失败'}：{info}；{cinfo}",
        "SYS" if ok else "WARN")
    if not ok:
        return False  # 战斗中/面板瞬态失败：按间隔重试
    st["phase"] = 1
    # 降落完成即站定（用户 2026-11-27）：降落不会遇敌，第一次走位不需要
    # 等坐标复核（实测降落成功 21:40:01 → 首次右键 21:40:05 白等 4s）；
    # 后续走位仍按坐标站定判定，防走动中点击取消寻路。
    st["first_walk"] = True
    st["walk_click_at"] = 0.0
    st["stand_pos"] = None
    st["stand_hits"] = 0
    _CAP_WALK_GUARD.reset()  # 进入走位阶段：像素兜底基线同步清零
    return True


def _capture_stand_update(pos):
    """坐标站定判定（纯状态更新）：连续 CAPTURE_STAND_POLLS 次读数相同。

    返回 True=站定 / False=移动中 / None=坐标不可读（调用方回退像素判定）。
    走动时地图坐标数字持续变化，站定时两次读数完全相同——比位置标签像素
    差分更直接（半透明标签背后是动态场景，像素差分易持续超阈值）。
    """
    st = _CAP_STATE
    if pos is None:
        return None
    if st["stand_pos"] is not None and pos == st["stand_pos"]:
        st["stand_hits"] += 1
    else:
        st["stand_pos"] = pos
        st["stand_hits"] = 0
    return st["stand_hits"] >= CAPTURE_STAND_POLLS


def _capture_step_walk(win, items, now):
    """phase 1：已到达并降落，站定即右键点地面走动催发遭遇（同暗雷链路）。

    站定用地图坐标直接信号（见 CAPTURE_STAND_POLLS；坐标不可读时回退
    WalkGuard 像素判定），站定即点下一个走位点，人物接近持续走动。
    降落完成后的第一次走位不等站定（first_walk，用户 2026-11-27：降落
    不会遇敌，直接走）；后续走位仍须站定，走动中一律不点世界（规则 13：
    世界点击会打断自动寻路）；标准对话框在场不点（交给对话处理链）；
    两次点击间隔防起步前连点。
    """
    img = _cap_shared_img(win, items)
    if img is None:
        return False
    if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        return False  # 标准对话框在场：交给对话处理链
    first_walk = _CAP_STATE.get("first_walk", False)
    _CAP_STATE["first_walk"] = False
    if first_walk:
        # 降落完成：人物已站立，且降落本身不会遇敌——不付坐标复核等待，
        # 直接点第一个走位点（用户 2026-11-27）
        stand = True
    else:
        stand = _capture_stand_update(_cap_pos(win, items))
        if stand is None:
            if _CAP_WALK_GUARD.walking(win, img=img) is not False:
                return False  # 坐标不可读：像素判定走动中/无法判断，不点世界
        elif not stand:
            return False  # 坐标仍在变化：走动中，不点世界
    if now - _CAP_STATE["walk_click_at"] < CAPTURE_WALK_MIN_INTERVAL:
        return False
    _CAP_STATE["walk_click_at"] = now
    _CAP_STATE.update(stand_pos=None, stand_hits=0)  # 点击后重新累计站定
    _CAP_WALK_GUARD.reset()  # 像素兜底基线同步重置
    x, y = CAPTURE_WALK_POINTS[_CAP_STATE["walk_idx"] % len(CAPTURE_WALK_POINTS)]
    _CAP_STATE["walk_idx"] += 1
    app_utils.human_click(win, x, y, button="secondary")
    log(f"{TAG}捕捉环：{'降落完成，' if first_walk else '站定未遇敌，'}"
        f"已右键点地面 ({x},{y}) 走动", "SYS")
    return True


def _capture_tick(win, items):
    """捕捉类环状态机（follow extras 通道）：到达→降落→走位遇敌 + 战斗计划注入。

    返回是否已处理（执行了降落/走位动作）——仅动作帧返回 True（follow
    跳过本帧识别），等待帧返回 False 交回正常链路（任务签名变化/对话）。
    战斗中跳过（战斗线程按注入的捕捉计划执行回合动作）；触发词连续
    CAPTURE_ABSENT_RESET 轮缺失（追踪文案变为交还阶段）才清除战斗计划，
    防战斗帧追踪面板不可见时误清。
    """
    if battle_lib.watch_in_battle():
        return False  # 战斗中：保持计划与状态（战斗线程执行捕捉流程）
    text = _task_text_from_items(items)
    if CAPTURE_RING_KEYWORD not in text:
        if not _CAP_STATE["armed"]:
            return False
        if not text:
            return False  # 空 OCR 帧（加载/过渡）：不计缺失
        _CAP_STATE["missing"] += 1
        if _CAP_STATE["missing"] < CAPTURE_ABSENT_RESET:
            return False
        battle_lib.clear_battle_plan()
        _capture_reset()
        log(f"{TAG}捕捉环结束（追踪文案已变化：{text[:24]}），"
            f"已清除捕捉战斗计划", "SYS")
        return False
    _CAP_STATE["missing"] = 0
    if not _CAP_STATE["armed"]:
        target = parse_capture_map(text)
        if not target:
            log(f"{TAG}捕捉环：未解析出目标地图（{text[:40]}）", "WARN")
            return False
        _capture_reset()
        _CAP_STATE["armed"] = True
        _CAP_STATE["target"] = target
        battle_lib.set_battle_plan({"kind": "capture",
                                    "target_names": CAPTURE_BABY_NAMES})
        log(f"{TAG}捕捉环：目标地图{target}，宝宝 "
            f"{'/'.join(CAPTURE_BABY_NAMES)} 任选其一；到达后降落并走位遇敌"
            f"（已注入捕捉战斗计划：捕捉→召唤兽防御→逃跑）", "SYS")
    now = time.time()
    if _CAP_STATE["phase"] == 1:
        if now - _CAP_STATE["pos_at"] < CAPTURE_WALK_CHECK_INTERVAL:
            return False
        _CAP_STATE["pos_at"] = now
        return _capture_step_walk(win, items, now)
    if now - _CAP_STATE["pos_at"] < CAPTURE_POS_CHECK_INTERVAL:
        return False  # 位置 OCR 限频（轮询热路径）
    _CAP_STATE["pos_at"] = now
    return _capture_step_arrival(win, items, now)


def _registered_entries_in_text(text):
    """任务文案中出现的已登记物品（按出现位置排序，同 key 去重）。

    名称与 aliases 都参与匹配（OCR 变体，如「天外石」= 天外飞石）。
    """
    text = text or ""
    hits, seen = [], set()
    for entry in item_catalog.ITEMS.values():
        names = [entry.name] + [a for a in entry.aliases if a]
        positions = [text.find(n) for n in names if n and n in text]
        if not positions or entry.key in seen:
            continue
        seen.add(entry.key)
        hits.append((min(positions), entry))
    hits.sort(key=lambda h: h[0])
    return [entry for _pos, entry in hits]


def _entry_tooltip_matcher(ent, pattern=None):
    """已登记条目 → 提示框匹配 accept(name, level, lines)。

    接受规范名/别名 + 可选别名正则（如三级不可培养配饰的灵力打造款
    「不可培养配饰3」，图标模板不同、名称也不同，用户 2026-12-24）。
    """
    names = item_catalog.entry_names(ent)
    def accept(name, _level=None, lines=None):
        texts = [t for t in ([name] + list(lines or ())) if t]
        if pattern is not None and any(pattern.search(t) for t in texts):
            return True
        return any(nm in t for nm in names for t in texts)
    return accept


def _entry_hover_keyword(ent, pattern=None):
    """已登记条目 → 悬停提示框读名关键词（规范名/别名/别名正则）。"""
    parts = [re.escape(nm) for nm in item_catalog.entry_names(ent)]
    if pattern is not None:
        parts.append(f"(?:{pattern.pattern})")
    return re.compile("|".join(parts)) if parts else ent.name


def _give_plan(text, phrase, entry, allow_alt=False):
    """给与候选计划：结构化 offers 按雅誉偏好排序；无结构化信息退回旧顺序。

    多选一文案（2026-11-27 实机）「找到一个千年魂石(40点雅誉)或天书残卷
    一或二(3点雅誉)」：任务接受任一件，按设置排序——高雅誉值优先先试
    千年魂石(40)，低雅誉值优先先试天书残卷(3)。返回 (attempts,
    tianshu_vols)：attempts=[(kind, name, entry)]，kind="registered"/
    "alias"/"unknown"（alias=任务文案类名别名/同名异款，如「超级变身卡」→
    悬停提示「稀有xx变身卡」/「稀有xx属性卡」/灵力打造款「超级变身卡」，
    「三级佩饰盒子」→ 灵力打造款「不可培养配饰3」，按 item_catalog.
    TASK_ALIAS_PATTERNS 的提示框正则全格悬停匹配；unknown=未登记物品，
    name 作全格悬停 keyword）；tianshu_vols 为文案里全部天书卷号。
    allow_alt=True（打造已成功/背包已确认有物）时，已登记条目额外挂一条
    alias 悬停兜底，用于图标模板不同的灵力打造成品；关闭时保持旧快路径
    （缺物直接判缺，不白扫全格悬停）。
    """
    text = normalize_task_ocr(text or "")
    offers = task_info.parse_give_offers(text)
    if offers:
        ordered = task_info.order_give_offers(
            offers, high_first=settings.load_give_honor_high_first())
        attempts, seen, vols = [], set(), set()
        for offer in ordered:
            oname = _resolve_item_name_ocr(offer.name)
            # 同名多条目（灵宝天威印两款印鉴图标，2026-12-09 实机）全部
            # 作为候选逐个尝试；find_all_by_name 只认完全相等的名称/别名，
            # 天书残卷第X卷这类子串匹配仍走 find_by_name 兜底
            ents = item_catalog.find_all_by_name(oname)
            if not ents:
                ent = item_catalog.find_by_name(oname)
                ents = [ent] if ent is not None else []
            if not ents:
                kind = ("alias" if item_catalog.alias_patterns(oname)
                        else "unknown")
                attempts.append((kind, oname, None))
                continue
            for ent in ents:
                if ent.key == "tianshu":
                    vols |= set(offer.volumes)
                if ent.key in seen:
                    continue
                seen.add(ent.key)
                attempts.append(("registered", ent.name, ent))
            # 同名异款若已登记独立图标模板（如以后录入的「不可培养配饰3」
            # 自动条目）：名称命中任务别名正则的条目一并作为图标候选。
            pat = item_catalog.alias_hover_pattern(oname)
            if pat is not None:
                for ent in item_catalog.ITEMS.values():
                    if ent.key in seen:
                        continue
                    names = item_catalog.entry_names(ent)
                    if any(pat.search(nm) for nm in names):
                        seen.add(ent.key)
                        attempts.append(("registered", ent.name, ent))
            if allow_alt and pat is not None:
                attempts.append(("alias", oname, None))
        return attempts, vols
    attempts = []
    if phrase:
        # 已登记物品用目录规范名做给与面板关键词（任务文案可能是 OCR
        # 变体/别名，如「天外石」→ 天外飞石；用原文会匹配不上悬停名）
        name = entry.name if entry is not None else phrase
        if entry is not None:
            kind = "registered"
        elif item_catalog.alias_patterns(name):
            kind = "alias"
        else:
            kind = "unknown"
        attempts.append((kind, name, entry))
        if allow_alt and entry is not None \
                and item_catalog.alias_patterns(name):
            attempts.append(("alias", name, None))
    for reg in _registered_entries_in_text(text):
        if entry is not None and reg.key == entry.key:
            continue
        if any(a[2] is not None and a[2].key == reg.key for a in attempts):
            continue
        attempts.append(("registered", reg.name, reg))
    return attempts, set()


def _choice_give_candidates(text, offers=None):
    """双选一面板候选：按雅誉偏好排序的已登记物品 [(icon, name)]。

    offers 为调用方合并后的候选（面板补齐追踪丢行）；None 时从文本解析。
    """
    if offers is None:
        offers = task_info.parse_give_offers(text)
    if not offers:
        return [(e.icon, e.name) for e in _registered_entries_in_text(text)]
    ordered = task_info.order_give_offers(
        offers, high_first=settings.load_give_honor_high_first())
    out, seen = [], set()
    for offer in ordered:
        oname = _resolve_item_name_ocr(offer.name)
        # 同名多条目（灵宝天威印两款印鉴图标）两款图标都参与面板定位
        ents = item_catalog.find_all_by_name(oname)
        if not ents:
            ent = item_catalog.find_by_name(oname)
            ents = [ent] if ent is not None else []
        for ent in ents:
            if ent.key in seen:
                continue
            seen.add(ent.key)
            out.append((ent.icon, ent.name))
    return out


_LAST_GIVE_STRUCT = {"sig": None}

# 追踪区 2x 放大重识别区域（给与文案漏检兜底）：实机追踪面板标题+内容
# 位于 y204~306，上下留余量；高度只取 150 比整段 TRACK_REGION 便宜。
# 左右缘按标题条模板内容区（2026-12-05 用户规则：追踪读取宽度按模板
# 宽度限制）——静态 (0,195,400,345) 的 400 宽会把面板右侧世界浮名一起
# 2x 读进物品名。上缘=内容区顶-32、下缘=上缘+150（与静态区域同高：
# 内容区顶 227 → 195/345）；模板未命中回退静态。
# 小块 2x 放大必须走全帧引擎（同修罗任务块重识别；CLAUDE.md 规则：
# 小块 2x 不得替换成 ocr_zoom 快引擎）。
GIVE_TEXT_ZOOM_REGION = (0, 195, 400, 345)
GIVE_TEXT_ZOOM_TOP_PAD = 32
GIVE_TEXT_ZOOM_HEIGHT = 150


def _give_text_zoom_region(img):
    """追踪区 2x 重识别区域：模板内容区左右缘 + 固定高度（失败用静态）。"""
    img_np = np.asarray(img)
    region = task_tracker.track_content_region(img_np)
    if region is None:
        return GIVE_TEXT_ZOOM_REGION
    l, top, r, _b = region
    t = max(0, top - GIVE_TEXT_ZOOM_TOP_PAD)
    b = min(img_np.shape[0], t + GIVE_TEXT_ZOOM_HEIGHT)
    return (max(0, l), t, min(img_np.shape[1], r), b)


def _give_zoom_items(win):
    """截帧 → 追踪区 2x 放大重识别 → 映射回原坐标的 OCR 行（失败 []）。"""
    try:
        img = win.capture(force_activate=False)
    except Exception:
        return []
    if img is None:
        return []
    l, t, r, b = _give_text_zoom_region(img)
    crop = img.crop((l, t, r, b)).resize(((r - l) * 2, (b - t) * 2),
                                         Image.LANCZOS)
    try:
        items, _ = game_map.ocr_image(crop)
    except Exception:
        return []
    return sorted(
        ((txt, (rect[0] // 2 + l, rect[1] // 2 + t,
                rect[2] // 2 + l, rect[3] // 2 + t), s)
         for txt, rect, s in items),
        key=lambda x: (x[1][1], x[1][0]))


def _give_text_zoom(win):
    """截帧 → 追踪区 2x 放大重识别 → 拼接文本（失败返回空串）。

    2026-11-27 实机：行首绿字「、八或九」被区域 OCR 漏检，「天书残卷
    五、七、八或九」只读出「天书残卷五、七」，四卷里两卷白丢（用户
    报告「天书八 天书九怎么没了」）。2x 放大后重识别补读。
    """
    return _task_text_from_items(_give_zoom_items(win))


def _give_target_zoom(win):
    """追踪区 2x 重识别 → 逐行解析给与目标（NPC 核对不匹配时复核）。

    追踪面板小字行尾截断/末字误读（2026-11-30 实机「山妖头领」读成
    「山妖之」）时，1x 区域 OCR 已读坏；2x 放大重识别通常能读回完整名
    （用户 2026-11-30 建议）。逐行解析沿用 parse_give_target_from_items
    的防世界浮名规则（不拼接整段）。失败返回空串。
    """
    return parse_give_target_from_items(_give_zoom_items(win))


def _give_npc_guard(win, target, npc):
    """给与面板 NPC 名核对：仅打印日志，不再拦截给与（用户 2026-12-30 规则）。

    300环 去掉 NPC 强制比对：短名/异体字 OCR 误读（2026-12-24 实机追踪
    「嬤娘/嬤嬤」vs 面板「嬷嬷」，2 字短名严格比对原地卡 70s 不给与）
    会直接卡死任务；给与面板本身只列当前任务可交物品，NPC 名只作信息
    记录。追踪区 2x 重识别仍保留：读回与面板一致时采用复核后的名字
    （日志/缓存键口径不变），不一致只打日志不阻断。返回复核后的 target。
    """
    target = (target or "").strip()
    npc = (npc or "").strip()
    if not target or not npc or target in npc or npc in target:
        return target  # 无可比对/已互含：无需复核
    zoomed = _give_target_zoom(win)
    if zoomed and give_flow.npc_names_match(zoomed, npc):
        log(f"{TAG}给与目标 2x 重识别复核：任务目标「{target}」→"
            f"「{zoomed}」（面板「{npc}」）", "INFO")
        return zoomed
    if give_flow.npc_names_match(target, npc):
        log(f"{TAG}给与目标 2x 复读「{zoomed or '无'}」，与面板不一致；"
            f"按 1 字容错视为一致（「{target}」≈「{npc}」）", "INFO")
        return target  # 2x 读取不一致：1 字容错兜底（截断+末字误读）
    log(f"{TAG}给与面板 NPC 不匹配（仅记录，不拦截）：任务目标「{target}」"
        f"（2x 复读「{zoomed}」）/ 面板「{npc}」", "WARN")
    return target


def _give_text_complete(text):
    """给与文案是否含完整要素（物品雅誉括号 + 给与目标）。"""
    return bool(text) and "点雅" in text and bool(parse_give_target(text))


# 等级类候选的等级上限：游戏装备/宝宝装备等级远低于此。超过 200 说明
# OCR 把「11~14」读成了「1114」这类丢分隔符形态（2026-11-28 实机：标题
# 「11~14级装备」区域 OCR 读成「1114级装备」，等级区间解析成 1114 →
# 悬停读到天魔爪 11 级也判不达标，给与空转）。
GIVE_LEVEL_MAX = 200
# 属性区间丢分隔符：「9-12属性」被读成「912属性」（2026-11-28 实机
# 23:05「急人所急…找到一个912属性的炼…」）。属性值最大两位数，3 位以上
# 数字直接跟「属性」必然是丢了「-」的区间；不拦截会整段掉进未登记物品
# 全格悬停兜底（24 格 × 悬停 OCR，白跑 30s 仍给不出去）。
_CONCAT_ATTR_RE = re.compile(r"\d{3,}\s*属性")


def _give_spec_suspect(text):
    """给与文案的等级/属性数值是否读到不可能的值（OCR 丢分隔符）。

    - 等级类别 >GIVE_LEVEL_MAX（「11~14级」→「1114级」）；
    - 属性区间连写（「9-12属性」→「912属性」）。
    读到可疑值时须 2x 重识别修正；仍未修正的文本不得用于给与/打造。
    """
    text = text or ""
    if _CONCAT_ATTR_RE.search(text):
        return True
    for offer in task_info.parse_give_offers(text):
        level = parse_required_level_item(offer.name)
        if level is not None and (level[0] > GIVE_LEVEL_MAX
                                  or level[1] > GIVE_LEVEL_MAX):
            return True
    return False


def _give_attr_name_inexact(text):
    """属性物品名是否查不到精确登记（类别/物品名都未命中）。

    只作 2x 重识别触发条件：追踪 OCR 掉字（「属性13的武帝袍」→「属性13
    的武袍」，2026-11-30 实机）时文案看着完整（有点雅誉、有给与目标），
    原「完整就不重读」逻辑不会发现，掉字一路带到给与关键词/accept，真
    道具永远匹配不上。名称不精确命中说明可能掉字，先 2x 重识别校正文案
    （与天书卷号同法），校正不了再由 _resolve_attr_item_name 近似恢复。
    """
    text = text or ""
    # 类别前缀截断（「9-12属性的炼」「属性13的炼」）：归一成炼妖石后看着
    # 可用，但说明 1x 读残了，先 2x 补全（2026-12-24 实机风格的截断）。
    m_item = _ATTR_ITEM_RE.search(text)
    if m_item:
        raw_cat = (m_item.group(2) or "").strip()
        if raw_cat and raw_cat != "炼妖石" \
                and "炼妖石".startswith(raw_cat):
            return True
    m_rng = _ATTR_RANGE_RE.search(text)
    if m_rng:
        raw_cat = (m_rng.group(5) or "").strip()
        if raw_cat and raw_cat != "炼妖石" \
                and "炼妖石".startswith(raw_cat):
            return True
    attr, cat = parse_required_attr_item(text)
    if attr is not None and cat:
        return not (item_catalog.find_by_category(cat)
                    or item_catalog.find_all_by_name(cat))
    if m_rng:
        raw_cat = (m_rng.group(5) or "").strip()
        return not (item_catalog.find_by_category(
                        _normalize_attr_category(raw_cat))
                    or item_catalog.find_all_by_name(raw_cat))
    return False


def _give_level_inexact(text):
    """等级类别给与的类别是否有 OCR 抖动（→ 2x 重识别校正）。

    与 _give_attr_name_inexact 同法：宝宝装备被读成「宝宝备」时由
    _normalize_level_category 归一，但更隐蔽的变体（丢「宝宝」等）仍会
    让 find_by_category_range 空候选、掉进未登记物品全格悬停（关键词
    对不上任何提示行，永远给不出去，2026-12-09 实机）。类别查不到登记
    先 2x 校正文案。裸「装备」（「11~14级装备」）是合法的未登记类别
    （候选按提示框等级行区间判定，不依赖目录），不触发重识别。

    2026-12-31 实机「1级或2级宝宝支备」：_normalize_level_category 把
    任何含「宝宝」的类别都归一到已登记的「宝宝装备」，旧检查只看归一
    后的类别 → 误判「精确」不触发 2x，脏名称一路带到灵力打造映射失败。
    原始类别本身也须是登记类别（或「孩子装备」别名）才算精确，被归一
    兜底抹平的脏类别同样触发 2x 复核。
    """
    text = text or ""
    offers = task_info.parse_give_offers(text) or [None]
    for offer in offers:
        src = offer.name if offer is not None else text
        level = parse_required_level_item(src)
        if level is None or level[2] == "装备":
            continue
        m = _LEVEL_ITEM_RE.search(src)
        raw_cat = (m.group(4) or "").strip() if m else ""
        if raw_cat not in ("宝宝装备", "孩子装备") \
                and not item_catalog.find_by_category(raw_cat):
            return True
    return False


def _give_name_inexact(text):
    """给与物品名是否查不到任何登记（OCR 错字 → 2x 重识别）。

    2026-12-16 实机：急人所急「三级不可培养配饰（或三级佩饰盒子）」被
    1x 区域 OCR 读成「二级佩饰盒子」（2026-12-15 同样一次），文案要素
    齐全（点雅誉+目标名）不触发旧重读条件，直接按未登记物品走全格悬停
    白跑 90s，下一轮碰巧重读出三级才给出去。名字精确登记名/别名/类名
    别名都查不到时先 2x 校正文案（2x 读出已登记名称才采用）；属性区间/
    等级类别有专门解析与 2x 触发条件，不算未登记。
    """
    for offer in task_info.parse_give_offers(text):
        name = offer.name
        if item_catalog.find_all_by_name(name):
            continue
        if item_catalog.find_by_name(name) is not None:
            continue
        if item_catalog.alias_patterns(name):
            continue
        if parse_required_attr_range(name) \
                or parse_required_attr_item(name)[0] is not None \
                or parse_required_level_item(name) is not None:
            continue
        return True
    return False


def _give_text_best(win, text):
    """给与文案取更完整者：原帧文本 vs 追踪区 2x 重识别。

    只在文案缺要素、含天书残卷（卷号列表易丢字）、等级/属性数值读到
    不可能的值（「11~14」读成「1114」、「9-12属性」读成「912属性」）、
    属性物品名查不到精确登记（「武帝袍」读成「武袍」）、等级类别查不到
    登记（「宝宝装备」掉字）或物品名查不到任何登记（「三级佩饰盒子」
    读成「二级佩饰盒子」，2026-12-16）时重识别，其余环零开销；两份
    都可用时取卷号更多/数值可信/名称可解析者（2x 实测能读回分隔符，
    2026-11-28 实机）。

    卷号比较用集合差而不是个数（2026-12-03 实机）：动态跟踪区域的 1x
    读取把「天书残卷三或十」的最后「十」误读成「一」（{1,3}），追踪区
    2x 重识别读回「三或十」（{3,10}）；两份卷号个数相同，旧「个数更多」
    判定不改用 2x，给与面板按 {1,3} 递出「天书残卷第一卷」被 NPC 退回
    （用户报告「识别出错，需要给与的是3或10」）。2x 读出 1x 没有的卷号
    即说明 1x 丢/误读了该卷，采用 2x 整段（其卷号来自固定区域 2x 放大
    重识别，本帧实测读取正确）。
    """
    raw = text or ""
    suspect = _give_spec_suspect(raw)   # 归一修复前的原始 1x 可疑信号
    text = normalize_task_ocr(raw)
    inexact = _give_attr_name_inexact(text)
    lv_inexact = _give_level_inexact(text)
    name_inexact = _give_name_inexact(text)
    if _give_text_complete(text) and "天书残卷" not in text \
            and not suspect and not inexact and not lv_inexact \
            and not name_inexact:
        return text
    alt = normalize_task_ocr(_give_text_zoom(win) or "")
    if not alt or alt == text:
        return text
    vols_text = parse_required_volumes(text)
    vols_alt = parse_required_volumes(alt)
    vols_fixed = vols_alt - vols_text
    if vols_fixed \
            or (not _give_text_complete(text)
                and _give_text_complete(alt)) \
            or (suspect and _give_text_complete(alt)
                and not _give_spec_suspect(alt)) \
            or (inexact and _give_text_complete(alt)
                and not _give_attr_name_inexact(alt)) \
            or (lv_inexact and _give_text_complete(alt)
                and not _give_level_inexact(alt)) \
            or (name_inexact and _give_text_complete(alt)
                and not _give_name_inexact(alt)):
        fixed = (f"（卷号 {sorted(vols_text)}→{sorted(vols_alt)}）"
                 if vols_fixed else "")
        log(f"{TAG}给与文案 2x 重识别补全{fixed}：{alt[:60]}", "INFO")
        return alt
    return text


def _log_give_structure(items, text, offers=None):
    """把追踪内容结构化后写一条日志（同一任务文案只写一次）。

    例：任务结构：名称「急人所急」所需物品 [千年魂石(40雅誉)、天书残卷
    一(3雅誉)、天书残卷二(3雅誉)]（高雅誉值优先）。物品列表用传入的
    text 解析（可能是 2x 重识别补全后的文案，items 里的原始行可能丢字）；
    offers 为调用方已合并好的候选（双选一面板补齐追踪丢行），None 时
    从文本解析。
    """
    if not text or text == _LAST_GIVE_STRUCT["sig"]:
        return
    info = task_info.parse_track_task(items, category=TASK_TITLE)
    if info is None:
        return
    if offers is None:
        offers = tuple(task_info.parse_give_offers(text)) or info.offers
    offers = tuple(offers or ())
    if not offers:
        return
    _LAST_GIVE_STRUCT["sig"] = text
    mode = ("高雅誉值优先" if settings.load_give_honor_high_first()
            else "低雅誉值优先")
    log(f"{TAG}任务结构：名称「{info.name}」所需物品 "
        f"[{'、'.join(o.label() for o in offers)}]（{mode}）", "SYS")


# ---- 双选一面板：等级类别给与 + 缺物庭院打造（用户 2026-11-28）----
# 实机「找到一个11~14级装备(30点雅誉)或猕猴桃(4点雅誉)，并将其交给空慈
# 方丈」：11~14 级装备是类别，无法把全部装备登记成图标模板。给与面板
# 物品格只列本次可交物品（用户规则：可交的一定在格子里，不必翻背包），
# 处理改为逐占用格悬停读提示框：装备按「【等级】十一级」行判区间，已登
# 记物品按提示名，天书按卷号。等级不符/全空时先点 X 关面板再去庭院打造
# （用户 2026-11-28：「没有物品提交 就去庭院打造」）。仅对可在聚灵台
# 打造的候选（等级类别装备 / 目录 craftable 物品）触发，其余缺物环保持
# 原有重试（打造也造不出来）。
# 同一环（等级区间/物品 + 给与目标）打造成功一次后不再重复（游戏侧
# 「已经打造过需要的任务品了」兜底，但重复跑庭院白耗时间）；打造失败按
# CHOICE_CRAFT_RETRY_INTERVAL 冷却重试，连续 3 次升级 ERROR（用户规则）。
CHOICE_CRAFT_RETRY_INTERVAL = 60.0
CHOICE_GIVE_ALERT = 3             # 双选一给与连续失败升级 ERROR 的次数
_CHOICE_CRAFT_STATE = {"key": None, "done": False, "fails": 0,
                       "last_try": 0.0, "done_miss": 0, "alerted": False}
_CHOICE_GIVE_STATE = {"key": None, "fails": 0, "alerted": False}


def _choice_give_log(key, ok, msg, detail=""):
    """双选一给与结果日志：连续失败 3 次升级一条 ERROR，恢复后重新武装。"""
    st = _CHOICE_GIVE_STATE
    if st["key"] != key:
        st.update(key=key, fails=0, alerted=False)
    text = f"{msg}{detail}"
    if ok:
        if st["fails"] >= CHOICE_GIVE_ALERT:
            log(f"{TAG}双选一给与恢复正常", "SYS")
        st.update(fails=0, alerted=False)
        log(f"{TAG}{text}", "SYS")
        return
    st["fails"] += 1
    if st["fails"] >= CHOICE_GIVE_ALERT:
        if not st["alerted"]:
            st["alerted"] = True
            log(f"{TAG}{text}（连续 {st['fails']} 次失败）", "ERROR")
    else:
        log(f"{TAG}{text}", "WARN")


# 旧给与面板（储物格列 + 给与按钮）结果日志：缺物/找不到时该环每 ~5s 重试
# 一次，逐轮 WARN 会刷屏（2026-12-09 实机「千年寒铁」缺物重试 227 条）——
# 按用户规则连续失败 3 次升级一条 ERROR（红字+自动展开），恢复后重新武装。
_GIVE_PANEL_STATE = {"key": None, "fails": 0, "alerted": False}


def _give_panel_log(key, ok, msg):
    """旧给与面板结果日志：连续失败 3 次升级一条 ERROR，恢复后重新武装。"""
    st = _GIVE_PANEL_STATE
    if st["key"] != key:
        st.update(key=key, fails=0, alerted=False)
    if ok:
        if st["fails"] >= CHOICE_GIVE_ALERT:
            log(f"{TAG}给与面板恢复正常", "SYS")
        st.update(fails=0, alerted=False)
        log(f"{TAG}{msg}", "SYS")
        return
    st["fails"] += 1
    if st["fails"] >= CHOICE_GIVE_ALERT:
        if not st["alerted"]:
            st["alerted"] = True
            log(f"{TAG}{msg}（连续 {st['fails']} 次失败）", "ERROR")
    else:
        log(f"{TAG}{msg}", "WARN")


# 旧给与面板失败描述的缺物判定标记（见 _give_panel_absent）
_GIVE_PANEL_ABSENT_MARKERS = (
    "给与面板未找到候选物品图标",   # 图标一个没命中
    "候选物品属性均不满足",         # 图标命中但属性全不达标（810 实机）
    "候选物品等级均不满足",         # 图标命中但等级全不达标
    "未找到任务道具",               # 具名属性款无达标道具
)


def _give_panel_absent(info):
    """旧给与面板失败描述 → 是否「面板里确实没有可交物品」。

    属性/等级类别给与（炼妖石、宝宝装备）走 pick_and_give_attr /
    pick_and_give_level：空面板（未找到候选物品图标）、图标命中但
    属性/等级全不达标才是真缺物 → 关面板去打造；「候选图标命中 N 处
    但悬停未读到名称」属瞬态读失败，不据此去打造（941 实机首轮消息）。
    """
    msg = info or ""
    return any(m in msg for m in _GIVE_PANEL_ABSENT_MARKERS)


def _reset_give_craft_states():
    """给与成功：清打造去重状态。

    给与目标读不出时打造状态键的目标段为空串（941/810 实机），连续
    两环同物品会复用 done=True 跳过下一环预检/打造；给与成功即清空，
    下一环重新预检。
    """
    _CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
    _CHOICE_CRAFT_STATE.update(key=None, done=False, fails=0, last_try=0.0,
                               done_miss=0, alerted=False)


def _level_matcher(low, high, category=""):
    """等级类别候选：提示框等级落在 [low, high] 即可交。

    兼容周易灵力打造款名称自带等级（「一级孩子装备」「11级装备」，
    没有普通装备的「等级：N级」提示行，用户 2026-12-24）。
    category="宝宝装备" 时只认宝宝装备提示框（「宝宝的…」/「性别要求」
    +「等级：N级」或打造款名称自带等级）——人物装备【等级】二级不是
    宝宝装备（2026-12-30 实机胸甲误报）。
    """
    if category == "宝宝装备":
        def accept_baby(name, _level, lines=None):
            texts = [t for t in (lines or ()) if t]
            if name and name not in texts:
                texts = [name] + texts
            return give_flow.baby_equip_level_hit(texts, low, high) is not None
        return accept_baby

    def accept(name, level, lines=None):
        if level is not None and low <= level <= high:
            return True
        for text in [name] + list(lines or ()):
            if not text:
                continue
            lv = give_flow.parse_tooltip_level(text)
            if lv is None:
                lv = give_flow.parse_level_from_name(text)
            if lv is not None and low <= lv <= high:
                return True
        return False
    return accept


def _attr_matcher(low, high):
    """类别型属性候选（炼妖石）：提示框属性行或打造款名称前缀落在区间。

    普通炼妖石读提示框抗性行（「抗水 +9.0%」）；聚灵台打造的任务道具
    「属性13的<石名>」没有独立抗性行，按名称前缀数值判定（用户
    2026-11-30：所有类别为炼妖石的都是候选，包括打造款）。
    """
    def accept(name, _level, lines=None):
        attr = give_flow.tooltip_attr_from_lines(lines)
        if attr is not None:
            return low <= attr <= high
        return give_flow.attr_in_name(name, low, high)
    return accept


def _name_matcher(keyword):
    """按提示框物品名匹配（已登记规范名 / 未登记文案名互含兜底在外面）。

    名称行之外也扫提示框全部行：标题被 OCR 拆框后名称行可能只剩碎片
    （2026-12-09 实机「灵心要诀」被最短行启发式挤掉），整行文本里仍有
    完整名字时按行命中。
    """
    def accept(name, _level, lines=None):
        if name and keyword in name:
            return True
        return any(keyword in t for t in (lines or ()) if t)
    return accept


def _volume_matcher(volumes):
    """天书残卷按卷号（提示名「天书残卷 第三卷」）匹配。

    名称行读到碎片（「天」「卷一」）时同样按提示框整行文本找卷号
    （2026-12-09 实机：双选一面板标题被拆框，名称行碎片卷号解析不出）。
    用 volume_any 兼容描述行「残卷 第X卷」（无「天书」前缀；标题行
    OCR 偶发丢卷号，2026-12-23 实机）。
    """
    def accept(name, _level, lines=None):
        if task_info.volume_any(name) in volumes:
            return True
        return any(task_info.volume_any(t) in volumes
                   for t in (lines or ()) if t)
    return accept


def _alias_matcher(pattern):
    """任务文案类名别名（「超级变身卡」）：提示框任意一行命中正则即可交。

    实际物品是「稀有xx变身卡」/「稀有xx属性卡」（2026-11-29 用户口径）；
    提示框标题行是「五叶属性卡」、描述行才是「稀有五行属性卡！」，只给
    名称行匹配不到「稀有」，必须看全部提示框行（lines），无行时退回名称行。
    """
    def accept(name, _level, lines=None):
        texts = [t for t in (lines or ()) if t]
        if not texts and name:
            texts = [name]
        return any(pattern.search(t) for t in texts)
    return accept


def _choice_panel_offers(items):
    """从双选一面板两列读回候选 → GiveOffer（追踪文案丢行时的权威兜底）。"""
    offers = []
    for name, honor in give_flow.choice_panel_options(items):
        name = _resolve_item_name_ocr(name)
        offers.extend(task_info.offer_from_name(name, honor))
    return offers


def _offer_related(a, b):
    """同一天书卷号或名称同族 → 视为同一候选（合并去重用）。"""
    return bool(set(a.volumes) & set(b.volumes)) \
        or give_flow.names_related(a.name, b.name)


def _merge_choice_offers(track_offers, panel_offers):
    """面板候选并入追踪解析：面板补丢行，雅誉值优先沿用追踪读数。

    2026-12-09 实机「急人所急…金丹(40点雅誉)或天书残卷四或六(3点雅誉)」：
    追踪文案折行续行（行首「)」）被 OCR 漏读，解析只剩金丹(40雅誉)；
    面板明明列着天书残卷四或六(3雅誉)，名称级排除却把两个天书格当
    「已登记非目标物品」跳过，双选一给与空转到超时。以面板两列为准补齐
    丢失的候选（追踪侧多出的候选也保留，面板物品格只列可交物品，多一个
    候选不会给错，只会多悬停）。面板雅誉数字常读不到，同一候选沿用追踪
    侧的雅誉值，排序/日志保持原口径。
    """
    track_offers = list(track_offers or ())
    if not panel_offers:
        return track_offers
    merged = []
    for po in panel_offers:
        honor = po.honor
        if honor is None:
            for to in track_offers:
                if _offer_related(to, po):
                    honor = to.honor
                    break
        merged.append(task_info.GiveOffer(
            name=po.name, honor=honor, volumes=po.volumes))
    for to in track_offers:
        if not any(_offer_related(to, po) for po in panel_offers):
            merged.append(to)
    return merged


def _choice_matchers(offers):
    """双选一面板候选匹配器（雅誉偏好排序）→ (matchers, all_registered)。

    matchers = [(label, accept(name, level, lines)), ...]：
    - 等级类别文案（「11~14级装备」）：按提示框【等级】行区间判定——装备
      类别无法逐件登记图标/名称模板（用户 2026-11-28）；
    - 属性类别文案（「属性13的炼妖石」/「9-12属性的炼妖石」）：提示框
      抗性行或打造款名称前缀落在要求区间（用户 2026-11-30）；
    - 天书残卷：按提示名卷号（与图标路径同规则）；
    - 任务类名别名（「超级变身卡」）：提示框任意行命中正则（「稀有xx
      变身卡」/「稀有xx属性卡」，2026-11-29 用户口径）；
    - 已登记物品：提示名包含规范名；未登记物品：提示名与文案名互含兜底。
    all_registered=True 表示全部候选都有图标模板，调用方优先走图标快
    路径（一帧批量定位，免逐格悬停）。
    """
    ordered = task_info.order_give_offers(
        offers, high_first=settings.load_give_honor_high_first())
    matchers = []
    all_registered = bool(ordered)
    for offer in ordered:
        oname = _resolve_item_name_ocr(offer.name)
        level = parse_required_level_item(oname)
        if level is not None:
            matchers.append((offer.label(), _level_matcher(
                level[0], level[1], level[2])))
            all_registered = False
            continue
        spec = _attr_category_spec(oname)
        if spec is not None:
            _cat, low, high = spec
            matchers.append((offer.label(), _attr_matcher(low, high)))
            all_registered = False
            continue
        ent = item_catalog.find_by_name(oname)
        if ent is None:
            alias = item_catalog.alias_hover_pattern(oname)
            if alias is not None:
                matchers.append((offer.label(), _alias_matcher(alias)))
            else:
                matchers.append((offer.label(), _name_matcher(oname)))
            all_registered = False
            continue
        if ent.key == "tianshu":
            volumes = set(offer.volumes) or parse_required_volumes(oname)
            matchers.append((offer.label(), _volume_matcher(volumes)))
            continue
        pat = item_catalog.alias_hover_pattern(oname) \
            or item_catalog.alias_hover_pattern(ent.name)
        matchers.append((offer.label(), _entry_tooltip_matcher(ent, pat)))
    return matchers, all_registered


def _choice_catalog_possible(offers):
    """双选一面板逐格悬停前的名称级排除判定（用户 2026-11-30）。

    返回 possible(name) -> bool 或 None（不做排除）：
    - 已登记物品名仍可能满足任一候选时 True（必须悬停读提示框确认），
      明确不可能时 False（跳过悬停，如「海蓝石」不可能是稀有变身卡）；
    - 等级类别候选（「11~14级装备」）任何装备都可能达标 → None 不排除；
    - 属性类别候选（「属性13的炼妖石」）任何同类物品都可能达标 → None
      不排除（否则会把真正可交的炼妖石格按名称排除掉）；
    - 类名别名候选按 items.alias_catalog_possible（名称须含「变身卡/
      属性卡」等标记）；具体物品名候选要求名称同族（names_related）。
    """
    alias_names, alias_pats, name_needs = [], [], []
    for offer in offers or ():
        oname = _resolve_item_name_ocr(offer.name)
        if parse_required_level_item(oname) is not None:
            return None
        if _attr_category_spec(oname) is not None:
            return None
        pat = item_catalog.alias_hover_pattern(oname)
        ent = item_catalog.find_by_name(oname)
        if ent is None:
            if pat is not None:
                alias_names.append(oname)
            else:
                name_needs.append(oname)
        else:
            name_needs.append(ent.name)
            if pat is not None:
                alias_pats.append(pat)
    if not alias_names and not alias_pats and not name_needs:
        return None

    def possible(name):
        if any(item_catalog.alias_catalog_possible(a, name)
               for a in alias_names):
            return True
        if any(pat.search(name or "") for pat in alias_pats):
            return True
        return any(give_flow.names_related(n, name) for n in name_needs)
    return possible


def _choice_craft_candidates(offers, target):
    """给与候选 → 可打造清单 [(状态键, 打造名, 路线)]（保持候选顺序）。

    用户 2026-12-19「庭院优先，灵力兜底」：先列庭院可打造（等级类别
    装备/目录 craftable 物品/属性炼妖石类别），再列周易灵力打造清单
    （天书残卷/千年魂石/金丹等）；同一路线内保持 offers 的雅誉顺序
    （高雅誉=贵的在前）。贵的无法打造/打造失败时调用方换下一个候选
    （2026-12-31 用户规则：贵的无法打造就打造便宜的）。
    路线 "courtyard"（庭院打造）/ "lingli"（灵力打造）。两个打造开关
    （默认均开）关闭时跳过对应路线。键用稳定结构化要素（等级区间/
    物品 key/周易条目名 + 给与目标），不受任务文案 OCR 抖动影响。
    宝宝装备等级类别同样庭院优先：2026-12-30 实机聚灵台二次确认即
    「用1000点灵气打造1级宝宝装备」（60s 入包），此前排除庭院走灵力
    打造「一级孩子装备」因悬停名复核卡死 3.5 小时；庭院失败仍灵力兜底。
    """
    offers = list(offers or ())
    tkey = norm_text(target)
    out, seen = [], set()
    if settings.load_sanbaihuan_courtyard_craft():
        for offer in offers:
            oname = _resolve_item_name_ocr(offer.name)
            cand = None
            level = parse_required_level_item(oname)
            if level is not None and item_catalog.courtyard_level_craftable(
                    level[2], level[0], level[1]):
                cand = (("level", level[0], level[1], tkey),
                        oname, "courtyard")
            else:
                ent = item_catalog.find_craftable(oname)
                if ent is not None:
                    cand = (("item", ent.key, tkey), oname, "courtyard")
                else:
                    # 类别型属性候选（「属性13的炼妖石」）：类别下条目
                    # 可打造，缺物时同样去庭院打造（用户 2026-11-30）
                    spec = _craftable_attr_category(oname)
                    if spec is not None:
                        cat, low, high = spec
                        cand = (("attr", cat, low, high, tkey), oname,
                                "courtyard")
            if cand is not None and cand[0] not in seen:
                seen.add(cand[0])
                out.append(cand)
    if settings.load_sanbaihuan_lingli_craft():
        for offer in offers:
            entry = lingli_craft.find_item(
                _resolve_item_name_ocr(offer.name))
            if entry is None:
                continue
            cand = (("lingli", entry.name, tkey), entry.name, "lingli")
            if cand[0] not in seen:
                seen.add(cand[0])
                out.append(cand)
    return out


def _choice_craft_key(offers, target):
    """缺物时可打造的首个候选 → (状态键, 打造名, 路线)；无 → 空三元组。

    全量候选清单见 _choice_craft_candidates（多选一按顺序尝试用）。
    """
    cands = _choice_craft_candidates(offers, target)
    return cands[0] if cands else (None, "", "")


def _choice_craft_ring_key(candidates):
    """同环打造状态键：本环全部可打造候选（OCR 抖动换候选不错位）。"""
    return ("multi",) + tuple(c[0] for c in candidates)


def _sync_choice_crafted_state(text, target):
    """守卫打造成功 → 同步面板兜底状态（同一候选环键置 done）。

    两本「已打造」账互通（2026-12-31 P0-4）：单/多选一守卫打造成功后，
    面板重开若仍逐格扫不出成品，_choice_craft_fallback 认出 done 不再
    重复打造，改为关面板告警；同时 _extra_dialog_handler 的 alt_ok
    也认这本，放宽悬停去认打造款成品。
    """
    offers = list(task_info.parse_give_offers(text or "") or ())
    if not offers:
        phrase = parse_required_item(text or "")
        if not phrase:
            return
        vols = tuple(sorted(parse_required_volumes(text)
                            or parse_required_volumes(phrase)))
        offers = [task_info.GiveOffer(name=phrase, volumes=vols)]
    ordered = task_info.order_give_offers(
        offers, high_first=settings.load_give_honor_high_first())
    cands = _choice_craft_candidates(ordered, target)
    if not cands:
        return
    _CHOICE_CRAFT_STATE.update(key=_choice_craft_ring_key(cands),
                               done=True, fails=0, done_miss=0,
                               alerted=False)


def _try_craft_candidates(win, candidates, target):
    """按顺序逐个尝试打造候选 → (ok, 说明, 成功/最后的路线标签)。

    每个候选按单候选同款重试规则（COURTYARD_CRAFT_ATTEMPTS；灵气不足/
    灵力不足/非任务物品不重试）；失败立即换下一个候选——2026-12-31
    用户规则：贵的无法打造就打造便宜的。
    """
    last_info, last_label = "", ""
    has_lingli = any(c[2] == "lingli" for c in candidates)
    for _ck, craft_name, route in candidates:
        label = "灵力打造" if route == "lingli" else "庭院打造"
        if route == "courtyard" and has_lingli:
            # 2026-12-31 用户：已知庭院灵气估算不够本次所需 → 跳过该
            # 庭院候选直接尝试后续灵力打造候选（不再每环白跑聚灵台）
            note = courtyard_craft.spirit_insufficient_note(
                item_catalog.courtyard_craft_cost(craft_name))
            if note:
                log(f"{TAG}{note}，跳过庭院打造「{craft_name}」，"
                    f"改走灵力打造", "SYS")
                continue
        last_label = label
        if route == "courtyard":
            log(f"{TAG}任务需要可打造物品「{craft_name}」"
                f"{_target_note(target)}，先到庭院聚灵台打造", "SYS")
            for attempt in range(1, COURTYARD_CRAFT_ATTEMPTS + 1):
                ok, info = courtyard_craft.craft_item(
                    win, craft_name, prefix=TAG)
                if ok:
                    return True, info, label
                if "灵气不足" in (info or ""):
                    break
                if attempt < COURTYARD_CRAFT_ATTEMPTS:
                    log(f"{TAG}庭院打造第 {attempt} 次失败：{info}，"
                        f"{COURTYARD_CRAFT_RETRY_GAP:.0f}s 后重试", "WARN")
                    time.sleep(COURTYARD_CRAFT_RETRY_GAP)
            last_info = info or ""
        else:
            log(f"{TAG}前往老君丹房灵力打造「{craft_name}」", "SYS")
            for attempt in range(1, COURTYARD_CRAFT_ATTEMPTS + 1):
                ok, info = lingli_craft.craft_item(
                    win, craft_name, prefix=TAG)
                if ok:
                    return True, info, label
                if "灵力不足" in (info or "") \
                        or "不是当前任务所需物品" in (info or ""):
                    break
                if attempt < COURTYARD_CRAFT_ATTEMPTS:
                    log(f"{TAG}灵力打造第 {attempt} 次失败：{info}，"
                        f"{COURTYARD_CRAFT_RETRY_GAP:.0f}s 后重试", "WARN")
                    time.sleep(COURTYARD_CRAFT_RETRY_GAP)
            last_info = info or ""
        log(f"{TAG}{label}「{craft_name}」未成功：{last_info}", "WARN")
    return False, last_info, last_label


def _reclick_track_after_craft(win):
    """面板兜底打造成功 → 立即补点追踪链接返回给与 NPC。

    给与面板缺物兜底（_choice_craft_fallback）在 follow 等待循环内同步
    打造 60~90s；完成后无人补点只能干等 15s 寻路停滞看门狗——若期间
    环数刷新到期（打造站立期必然到期），还会先 Alt+Q 查任务栏（~6s，
    reset 站定计时）再等 16s+ 看门狗（2026-12-30 17:17 实机：打造完成
    到重新寻路 28s）。打造完人物站定、面板已关，立即点追踪链接恢复
    寻路（同千古一题会话补点）；点不到（追踪未渲染等）交 follow 看门狗
    兜底。返回是否已点。
    """
    if battle_lib.watch_in_battle():
        return False
    try:
        ok, info = task_tracker.track_task(
            win, TASK_TITLE, green_picker=_give_link_picker)
    except Exception as e:  # noqa: BLE001 —— 补点失败交看门狗兜底
        log(f"{TAG}打造完成补点追踪链接异常: {e}", "WARN")
        return False
    if ok:
        app_utils.mark_track_walk()
        log(f"{TAG}打造完成，已补点追踪链接返回给与 NPC", "SYS")
    else:
        log(f"{TAG}打造完成补点追踪链接失败: {info}", "WARN")
    return ok


def _choice_craft_fallback(win, offers, target, close_fn=None):
    """给与面板无可交物品 → 关面板 → 打造（庭院优先，灵力兜底）。

    默认关双选一面板（close_choice_panel）；旧给与面板传 close_give_panel
    （2026-12-23 实机：旧面板路径无打造兜底，缺物时卡在给与面板空转）。
    多选一（2026-12-31 用户规则）：按候选顺序逐个尝试打造，贵的无法
    打造（无路线/灵气或灵力不足/打造失败）就换下一个便宜的（见
    _choice_craft_candidates / _try_craft_candidates）。不可打造的候选
    不触发（返回 False）。返回是否发起了打造流程。
    """
    ordered = task_info.order_give_offers(
        offers, high_first=settings.load_give_honor_high_first()) \
        if offers else []
    candidates = _choice_craft_candidates(ordered, target)
    if not candidates:
        return False
    ring_key = _choice_craft_ring_key(candidates)
    st = _CHOICE_CRAFT_STATE
    if st["key"] != ring_key:
        st.update(key=ring_key, done=False, fails=0, last_try=0.0,
                  done_miss=0, alerted=False)
    close_panel = close_fn or give_flow.close_choice_panel
    if st["done"]:
        # 本环已打造过仍无一物可交（成品认不出/面板异常，2026-12-31
        # P0-4）：不能静默留着给与面板空转（5s 一轮，follow 停滞看门狗
        # 因已处理失效，卡到 1800s 超时重入仍在）——先关面板交回常态
        # 轮询（15s 后看门狗补点链接重开面板重扫）；连续仍无升级告警。
        miss = st.get("done_miss", 0) + 1
        st["done_miss"] = miss
        msg = (f"{TAG}本环已打造过仍无可交物品（{candidates[0][1]}），"
               f"已关闭给与面板等待任务变化")
        if miss >= CHOICE_GIVE_ALERT:
            if not st.get("alerted"):
                st["alerted"] = True
                log(f"{msg}（连续 {miss} 次）", "ERROR")
        else:
            log(msg, "WARN")
        if not close_panel(win, prefix=TAG):
            log(f"{TAG}关闭已打造过的给与面板失败", "WARN")
        return True
    now = time.time()
    if st["fails"] and now - st["last_try"] < CHOICE_CRAFT_RETRY_INTERVAL:
        return True
    st["last_try"] = now
    names = "、".join(dict.fromkeys(c[1] for c in candidates))
    log(f"{TAG}给与面板没有可交物品，先关面板去打造（候选：{names}）",
        "SYS")
    if not close_panel(win, prefix=TAG):
        st["fails"] += 1
        log(f"{TAG}关闭给与面板失败，暂不去打造", "WARN")
        return True
    ok, info, label = _try_craft_candidates(win, candidates, target)
    if ok:
        st.update(done=True, fails=0, done_miss=0, alerted=False)
        log(f"{TAG}{label}完成：{info}", "SYS")
        _reclick_track_after_craft(win)
        return True
    st["fails"] += 1
    level = "ERROR" if st["fails"] >= CHOICE_GIVE_ALERT else "WARN"
    log(f"{TAG}打造失败（连续 {st['fails']} 次）：{info}", level)
    # 给与面板无可交物品（背包没有）且全部打造路线失败：开关打开时
    # 直接结束本次 300环，不再关/开面板反复空转（用户 2026-12-31 规则）
    _maybe_end_unable_to_give(
        f"无法提交物品（{names}）：给与面板无可交物品且庭院打造/灵力打造"
        f"均失败（{info}）")
    return True


def _old_give_craft_fallback(win, text, target):
    """旧给与面板（储物格列 + 给与按钮）无可交物品 → 关面板再去打造。

    与双选一面板同规则（用户 2026-11-28「没有物品提交 就去庭院打造」；
    2026-12-19「庭院优先，灵力兜底」）：候选从追踪文案解析（天书按卷
    展开），文案缺雅誉括号用物品名 + 卷号兜底。不可打造返回 False
    （保持原重试）。
    """
    offers = list(task_info.parse_give_offers(text) or ())
    if not offers:
        phrase = parse_required_item(text)
        if not phrase:
            return False
        vols = tuple(sorted(parse_required_volumes(text)
                            or parse_required_volumes(phrase)))
        offers = [task_info.GiveOffer(name=phrase, volumes=vols)]
    return _choice_craft_fallback(win, offers, target,
                                  close_fn=give_flow.close_give_panel)


def _choice_give_tick(win, items, img_np):
    """双选一给与面板（「请从两种物品任选一种给予」）：选物 + 确定。

    面板物品格只列本次可交物品，按「雅誉优先」设置排序点选（高雅誉值
    优先 = 千年魂石 40 先；低雅誉值优先 = 天书残卷 3 先，见
    settings.load_give_honor_high_first），选中后「待给予物品」框复核，
    再点确定。未点确定不会给出去，点已选中的物品不会取消选择
    （2026-11-27 实机验证），重试安全。

    候选来源 = 追踪文案解析 ∪ 面板两列「物品/雅誉」（2026-12-09：追踪
    文案折行续行被 OCR 漏读时面板补齐，防名称级排除把可交物品格跳过）。
    全部候选已登记图标模板时走图标快路径（一帧批量定位）；含未登记/
    等级类别候选（「11~14级装备」）时逐占用格悬停读提示框——图标路径
    无法定位未登记物品，也无法按雅誉偏好比较它们。逐格判定还能识别
    「格子里没有可交物品」，转庭院打造（见 _choice_craft_fallback）。
    物品被加锁（点确定后面板不关闭/提示「xxx加了锁，请先解锁」，用户
    2026-12-04 规则）时两条路径都会自动换下一件候选提交；面板列出的
    可交物品全部加锁返回 locked——面板列的物品一定是本次可交物品，
    全锁即本环无其它可交物，等同缺物关面板走打造兜底（候选按雅誉
    顺序，贵的打造不了换便宜的；无可打造候选时内部直接返回、保持
    原失败重试等人工解锁，2026-12-31 用户规则）。
    """
    global _LAST_GIVE_TRY
    now = time.time()
    if now - _LAST_GIVE_TRY < GIVE_RETRY_INTERVAL:
        return True
    _LAST_GIVE_TRY = now
    text = _give_text_best(win, _task_text_from_items(items))
    # 面板两列出当前可交物品：追踪文案折行续行被 OCR 漏读时补齐候选
    # （2026-12-09 实机金丹/天书二选一只读到金丹，天书格被名称排除）
    track_offers = task_info.parse_give_offers(text)
    offers = _merge_choice_offers(track_offers, _choice_panel_offers(items))
    _log_give_structure(items, text, offers=offers)
    target = parse_give_target_from_items(items)
    npc = give_flow.read_give_npc(
        win, region=give_flow.GIVE_CHOICE_NPC_REGION)
    target = _give_npc_guard(win, target, npc)
    key = norm_text(target) or "choice"
    if _give_spec_suspect(text):
        # 等级/属性区间读到不可能的值（「11~14」→「1114」、「9-12属性」→
        # 「912属性」）：按错区间给与会递错，也不要去庭院打造（下一轮
        # 重识别可能读回分隔符）
        _choice_give_log(key, False, "双选一给与：任务等级/属性区间读取异常",
                         f"（{text[:40]}），本轮不给与")
        return True
    matchers, all_registered = _choice_matchers(offers)
    if all_registered or not offers:
        candidates = _choice_give_candidates(text, offers=offers)
        if not candidates:
            _choice_give_log(key, False, "双选一给与面板未解析到可交物品",
                             f"（任务文案：{text[:40]}）")
            return True
        ok, info = give_flow.pick_choice_and_give(
            win, candidates, prefix=TAG)
        if ok:
            _choice_give_log(
                key, True,
                f"双选一给与：{'/'.join(name for _icon, name in candidates)}"
                f" → {info}")
            _reset_give_craft_states()
            return True
        if not offers:
            _choice_give_log(key, False, "双选一给与", f" → {info}")
            return True
        log(f"{TAG}双选一给与图标路径未命中：{info}，改逐格悬停复核", "INFO")
    status, info = give_flow.pick_choice_by_grid(
        win, matchers, prefix=TAG,
        catalog_possible=_choice_catalog_possible(offers))
    if status == "given":
        _choice_give_log(key, True, "双选一给与（逐格悬停）", f" → {info}")
        _reset_give_craft_states()
        return True
    if status not in ("empty", "no_match"):
        _choice_give_log(key, False, "双选一给与（逐格悬停）", f" → {info}")
        if status == "locked":
            # 面板列出的可交物品全部加锁（确定后面板不关闭）：面板里列出的
            # 一定是本次可交物品，全锁 = 无其它可交物 → 等同缺物，关面板
            # 走打造兜底（2026-12-31 用户规则：贵的打造不了换便宜的；无
            # 任何可打造候选时 _choice_craft_fallback 直接返回 False，
            # 保持原失败重试等人工解锁）
            _choice_craft_fallback(win, offers, target)
        return True
    _choice_give_log(key, False, f"双选一给与：{info}")
    _choice_craft_fallback(win, offers, target)
    return True


def _extra_dialog_handler(win, items, img_np):
    """follow 注入：捕捉环到达/降落/走位 + 给与面板选物 + 答题环问答。

    捕捉类环（贵人相助）先走 _capture_tick（到达→降落→走位，战斗计划
    注入 battle 线程）。给与面板两种形态：旧面板（储物格列 + 给与按钮）
    走图标定位 → 悬停读名 → 给与，多选一文案按出现顺序逐件尝试；新
    「双选一」面板（「请从两种物品任选一种给予」，2026-11-27 实机）走
    _choice_give_tick 点选物品 → 确定；其中的等级类别候选（「11~14级
    装备」，无法逐件登记模板）逐占用格悬停读提示框【等级】行判定区间，
    物品格全空/等级都不符时先关面板再去庭院打造（用户 2026-11-28）。
    类别型文案（「找到属性13的炼妖
    石」/「找到一个9-12属性的炼妖石」）按目录登记的同类候选逐储物格
    批量定位，属性以提示框属性行复核后给与；「属性13的云罗帐」这类
    属性+具体物品名的文案取全部同名条目——接受庭院打造任务道具（名称
    自带「属性N的」前缀）或抗性行达标的普通同名炼妖石（+13 符合属性13
    的要求，用户 2026-11-28）；等级类别型（「找到1级或2级宝宝装备」）
    同链路复核提示框「等级：N级」行。未登记物品走全格
    悬停兜底（慢路径，不常见）。给与面板不在场时先跟踪千古一题问答
    会话（对话关闭而追踪文案未变时补点追踪链接，见 _quiz_session_tick），
    再交给答题处理（非对应环零开销）。
    """
    global _LAST_GIVE_TRY, _DIALOG_GATE_TEXT
    text = _task_text_from_items(items)
    if TASK_TITLE in text:
        # 环型放行判据的输入：只在读到追踪标题行时更新，战斗 UI/过渡帧的
        # 文本不覆盖（防把战斗文本当环型猜错）
        _DIALOG_GATE_TEXT = text
    if _capture_tick(win, items):
        return True
    # 双选一面板用对话区 OCR 文本判定：follow 传入的 img_np 是 OCR 掩码帧
    # （只保留追踪区 + 对话区像素），面板说明行顶部在对话区上缘之外被切掉，
    # 模板检测在掩码帧上只有 0.267（2026-11-27 实机：面板在场空转 18s）
    if give_flow.give_choice_panel_in_items(items):
        return _choice_give_tick(win, items, img_np)
    if not give_flow.give_panel_open(img_np):
        # 千古一题会话跟踪先于答题处理：只记录/补点，不吞答题帧
        if _quiz_session_tick(win, items, img_np):
            return True
        return _quiz_tick(win, items, img_np)
    now = time.time()
    if now - _LAST_GIVE_TRY < GIVE_RETRY_INTERVAL:
        return True  # 面板已占用：节流窗口内不再重复 OCR/悬停
    _LAST_GIVE_TRY = now
    text = _give_text_best(win, _task_text_from_items(items))
    _log_give_structure(items, text)
    phrase = parse_required_item(text)
    # 打造已成功/背包预检确认有物（_CRAFT_TASK_STATE.done）时允许同名异款
    # 悬停兜底（周易灵力打造款模板与普通款不同，用户 2026-12-24）；
    # 面板兜底打造成功（_CHOICE_CRAFT_STATE.done）同样算已打造——两本
    # 账互通（2026-12-31 P0-4），否则打造款成品认不出就空转。
    # 缺物阶段保持旧快路径，避免全格悬停拖慢去打造。
    alt_ok = bool(_CRAFT_TASK_STATE.get("done")
                  or _CHOICE_CRAFT_STATE.get("done"))
    target = parse_give_target_from_items(items)
    npc = give_flow.read_give_npc(win)
    target = _give_npc_guard(win, target, npc)
    if _give_spec_suspect(text):
        # 等级/属性区间丢分隔符（「9-12属性」→「912属性」）：按错区间会
        # 给错/永远选不中，且会掉进未登记物品全格悬停白跑；本轮重试
        log(f"{TAG}给与文案数值读取异常（{text[:40]}），本轮不给与", "WARN")
        return True
    if target and npc and give_flow.npc_names_match(target, npc):
        log(f"{TAG}给与面板 NPC 核对：任务「{target}」= 面板「{npc}」", "INFO")
    entry = item_catalog.find_by_name(phrase or text)
    attr_value, attr_category = parse_required_attr_item(text)
    attr_range = parse_required_attr_range(text)
    level_range = parse_required_level_item(text)
    level_category = ""
    named_attr_item = False
    if attr_range:
        attr_lo, attr_hi, attr_category = attr_range
        # 类别下全部已登记物品都是候选：登记表 attr_value 只是采集样本
        # 的属性，同一物品实例可能是 +8/+9/+10/+13；属性由悬停提示框
        # 复核（用户 2026-11-30：所有类别为炼妖石的都是候选）
        candidates = item_catalog.find_by_category(attr_category)
    elif attr_category:
        attr_lo = attr_hi = attr_value
        # 同上：不按登记样本属性过滤候选（「属性13的炼妖石」下任意
        # 炼妖石都可能达标，含聚灵台打造的「属性13的xxx」）
        candidates = item_catalog.find_by_category(attr_category)
        if not candidates:
            # 「属性13的云罗帐」：属性后的词不是类别而是具体物品名。任务
            # 接受两种形态（用户 2026-11-28 实机确认）：庭院聚灵台打造的
            # 任务道具（名称自带「属性13的」前缀、图标无角标、提示框无
            # 抗性行）或普通同名炼妖石抗性行达标（+13 符合属性13 的要求）。
            # 候选取全部同名条目，给与时按悬停名称/属性行复核
            # （named_attr_item）。追踪 OCR 掉字（「武袍」→「武帝袍」）
            # 时按目录近似恢复，否则候选为空、掉进全格悬停真道具给不出
            # （2026-11-30 实机）。
            resolved = _resolve_attr_item_name(attr_category)
            if resolved != attr_category:
                log(f"{TAG}任务物品名「{attr_category}」按物品目录近似匹配"
                    f"「{resolved}」", "INFO")
                attr_category = resolved
            candidates = item_catalog.find_all_by_name(attr_category)
            named_attr_item = bool(candidates)
    elif level_range:
        attr_lo, attr_hi, level_category = level_range
        candidates = item_catalog.find_by_category_range(
            level_category, attr_lo, attr_hi)
    else:
        attr_lo = attr_hi = None
        candidates = []
    if level_range and not candidates:
        # 未登记等级类别（「11~14级装备」等）：图标模板为空，alt_ok 时
        # 直接走提示框文字行悬停兜底（普通装备等级行 / 灵力打造款
        # 「11级装备」名称自带等级）；未打造缺物则关面板去打造。
        ok, info = give_flow.pick_and_give_level(
            win, [], attr_lo, attr_hi, prefix=TAG,
            family=level_category or "", allow_unknown=alt_ok)
        if ok:
            _give_panel_log(
                norm_text(target) or "give", True,
                f"给与面板：等级类别「{level_category}」"
                f"{attr_lo}-{attr_hi}级 → {info}")
            return True
        _give_panel_log(
            norm_text(target) or "give", False,
            f"给与面板：等级类别「{level_category}」"
            f"{attr_lo}-{attr_hi}级 → {info}")
        if _give_panel_absent(info):
            if alt_ok:
                # 矛盾解锁（同候选分支，2026-12-31 P0-4）：预检误判
                # 「已有」时以给与面板为准清预检态；若是刚打造成功
                # （_CHOICE_CRAFT_STATE.done）则兜底只关面板告警、
                # 不重复打造。
                _CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
            _old_give_craft_fallback(win, text, target)
        return True
    if candidates:
        # 类别型给与（「属性13的炼妖石」定值 / 「9-12属性的炼妖石」区间，
        # 用户 2026-11-27 实机）：类别下已登记的候选任选其一；图标只定位
        # 候选格，属性以悬停提示框属性行复核（同款 +8/+9 图标互命中）。
        # 等级类别型（「1级或2级宝宝装备」）同链路，复核提示框等级行。
        req = f"{attr_lo}" if attr_lo == attr_hi else f"{attr_lo}-{attr_hi}"
        pairs = [(c.icon, c.name) for c in candidates]
        names = "、".join(c.name for c in candidates)
        if level_range:
            # family=宝宝装备：同帧认出类别之外的已登记物品（海蓝石等）
            # 直接跳过悬停（2026-11-30 实机，候选模板弱命中白耗悬停）
            ok, info = give_flow.pick_and_give_level(
                win, pairs, attr_lo, attr_hi, prefix=TAG,
                family=level_category, allow_unknown=alt_ok)
            _give_panel_log(
                norm_text(target) or "give", ok,
                f"给与面板：等级类别「{level_category}」{req}级 候选 "
                f"{names} → {info}")
        else:
            # 属性+具体物品名（「属性13的云罗帐」）接受两种形态：庭院打造
            # 任务道具（名称自带「属性N的」前缀、无抗性行）或普通同名
            # 炼妖石抗性行达标（+13 符合属性13 的要求，用户 2026-11-28）
            # family=类别（炼妖石）：同帧认出类别之外的已登记物品
            # （修罗玉/夜叉石/海蓝石等）直接跳过悬停（2026-11-30 实机：
            # 蓝田玉裁角标模板弱命中夜叉石/修罗玉格白耗）；具名候选
            # （属性13的云罗帐）候选族是名称而非类别，不做目录排除
            ok, info = give_flow.pick_and_give_attr(
                win, pairs, attr_lo, attr_hi, prefix=TAG,
                named_attr_item=named_attr_item,
                family="" if named_attr_item else attr_category,
                allow_unknown=alt_ok)
            kind = "物品" if named_attr_item else "类别"
            _give_panel_log(
                norm_text(target) or "give", ok,
                f"给与面板：{kind}「{attr_category}」属性{req} 候选 "
                f"{names} → {info}")
        if ok:
            _reset_give_craft_states()
        elif _give_panel_absent(info):
            if alt_ok:
                # 矛盾解锁（2026-12-30 实机 462339810）：守卫预检说「已有」
                # 置了 done=True，但给与面板逐格复核明确没有可交物品（属性
                # 全不达标，如预检把人物装备「物理吸收率 +11.3%」误当
                # 炼妖石属性）→ alt_ok 把打造兜底锁死，不给与也不打造空转
                # 3h45m。矛盾时以给与面板为准：清预检已处理态，照常关面板
                # 去打造（同环 _CHOICE_CRAFT_STATE done 去重，不会反复打造）。
                _CRAFT_TASK_STATE.update(key=None, done=False, fails=0)
            # 面板里确实没有可交物品（空面板/属性或等级全不达标）→ 关
            # 面板去打造（庭院优先，灵力兜底），与双选一面板/通用缺物
            # 分支同规则（941/810 实机）；瞬态「悬停未读到名称」不触发。
            _old_give_craft_fallback(win, text, target)
        return True
    if not phrase and entry is None:
        log(f"{TAG}给与面板已打开但未解析到物品名"
            f"（任务文案：{text[:40]}）", "WARN")
        return True  # 面板已占用：本帧不点追踪链接，下一轮重试
    # 多选一给与（2026-11-27 可乐可口实机）：「找到一个千年魂石(40点雅誉)
    # 或天书残卷一或二(3点雅誉)，并将其交给梅花仙」——任务接受任一件，
    # 按「雅誉优先」设置排序逐件尝试（高雅誉优先：千年魂石 40 → 天书 3；
    # 低雅誉优先反过来），失败再试下一件；未登记物品用全格悬停兜底。
    attempts, tianshu_vols = _give_plan(text, phrase, entry,
                                        allow_alt=alt_ok)
    missing = False
    for kind, name, ent in attempts:
        status = None
        if kind == "registered" and ent.key == "tianshu":
            required = (tianshu_vols or parse_required_volumes(phrase)
                        or parse_required_volumes(text))
            if not required:
                log(f"{TAG}给与面板：天书文案未解析到卷号"
                    f"（{phrase!r}），跳过", "WARN")
                continue
            accept = lambda n, req=required: volume_of(n) in req
            # 标题行 OCR 偶发丢卷号（「天书残卷 第一卷」只剩「天书残卷」，
            # 2026-12-23 实机空转 7min）：描述行「残卷第X卷」整框复核
            accept_lines = lambda lines, req=required: any(
                task_info.volume_any(t) in req
                for t in (lines or ()) if t)
            detail = f"天书卷号 {sorted(required)}"
            status, info = give_flow.pick_and_give_status(
                win, ent.icon, accept=accept, keyword=ent.name, prefix=TAG,
                accept_lines=accept_lines)
            ok = status == "given"
        elif kind == "registered":
            pat = item_catalog.alias_hover_pattern(name) \
                or item_catalog.alias_hover_pattern(ent.name)
            accept = _entry_tooltip_matcher(ent, pat)
            kw = _entry_hover_keyword(ent, pat)
            detail = f"目录物品「{name}」（{ent.icon}）"
            status, info = give_flow.pick_and_give_status(
                win, ent.icon, accept=accept, keyword=kw, prefix=TAG)
            ok = status == "given"
        elif kind == "unknown":
            accept = lambda n, kw=name: kw in (n or "") or (n or "") in kw
            detail = f"未登记物品「{name}」（全格悬停兜底）"
            ok, info = give_flow.pick_and_give_any(
                win, accept=accept, keyword=name, prefix=TAG)
            if not ok and "全格悬停未找到匹配物品" in (info or ""):
                missing = True
        else:  # alias：任务文案类名别名（「超级变身卡」），按提示框正则
            pattern = item_catalog.alias_hover_pattern(name)
            accept = lambda n, p=pattern: p.search(n or "") is not None
            # 已登记物品名明确不是同类卡（「海蓝石」）跳过悬停；
            # 「五叶属性卡」等名称仍可能的照常悬停（用户 2026-11-30）
            possible = lambda n, nm=name: \
                item_catalog.alias_catalog_possible(nm, n)
            detail = (f"任务类名「{name}」（悬停提示匹配 "
                      f"{pattern.pattern}，全格悬停兜底）")
            ok, info = give_flow.pick_and_give_any(
                win, accept=accept, keyword=pattern, prefix=TAG,
                catalog_possible=possible)
            if not ok and "全格悬停未找到匹配物品" in (info or ""):
                missing = True
        if status == "absent" or (status == "transient" and (info or "")
                                  .startswith("候选物品均不匹配")):
            missing = True
        _give_panel_log(norm_text(target) or "give", ok,
                        f"给与面板：{detail} → {info}")
        if ok:
            _reset_give_craft_states()
            return True
    if missing:
        # 旧给与面板无可交物品 → 关面板去打造（庭院优先，灵力兜底），
        # 与双选一面板同规则（用户 2026-11-28 / 2026-12-19）
        _old_give_craft_fallback(win, text, target)
    return True


# 300环 各环 NPC 对话框的接受/交付选项（实机逐个补）：
# - 灵心巧手（拼图）：宝石小贩修画 →「一切就交给我吧！」（OCR 常漏首字
#   「一」，补短 needle「交给我吧」）；
# - 给与类（用户 2026-11-26）：追踪「快去找到…并将其交给XXX」→ 到达
#   自动弹「少侠有什么事吗？」，选「这是你被抢走的东西」打开给与面板；
#   面板选物/给与由 _extra_dialog_handler 处理。
# - 战斗类（用户 2026-11-26）：追踪「赤焰妖正在长安城中喷火」→ 到达弹
#   「啊啊啊，头好疼，想喷火烧掉长安城，我们快忍不住了！」，选
#   「我来助你平静。」后进入战斗（战斗由战斗线程托管）。
TASK_ACCEPT_OPTIONS = ("一切就交给我吧", "交给我吧",
                       "这是你被抢走的东西",
                       "我来助你平静", "助你平静",
                       # 四锁四色钥匙开锁环（2026-11-27 实机）：阿合奇阿洪
                       # 对话框选项「解开这奇锁！」，点后弹开锁面板
                       "解开这奇锁",
                       # 天下无贼（2026-11-27 实机）：乌鸡国王后对话三选项
                       # 「毛贼！休想逃！(130分以上即可通关)」「找你有其他
                       # 事情」「天下无贼，只是一个梦。」，点第一个进小游戏；
                       # 卜卦盘环（妙趣横生，2026-11-29 实机）凌紫萱对话
                       # 选项「拿来让我试试。」同款文案，共用本条目
                       "拿来让我试试",
                       "认真擦拭古籍",
                       # 整理货物（妙趣横生变体，2026-12-03 实机全流程
                       # 验证）：入口选项「帮忙整理货物(达到5000即可)」→
                       # 货物成山面板（见 minigames/sanbaihuan_huowu.py）
                       "帮忙整理货物",
                       # 天下无贼两种入口：乌鸡国王后「毛贼！休想逃！」；
                       # 渔村村长裸「天下无贼」标准选项（2026-12-09 用户
                       # 实机；同屏科举考试等其它活动选项不能点）。顺序
                       # 保持毛贼在前——乌鸡王后屏另有诱饵「天下无贼，
                       # 只是一个梦。」（已在 dialog_common 选项排除表）
                       txwz.ENTRY_OPTION_TEXT,
                       txwz.ENTRY_OPTION_TEXT_ALT)


# ---- 挖宝类环（用户 2026-11-26）----
# 追踪：「到白骨山（237，26）藏宝处」（地图/坐标可变）。点击追踪自动
# 寻路到藏宝处，到达后在背包-任务储物格右键「挖宝锄头」触发挖掘。
# 2026-11-27 实机教训（用户报告「到达藏宝处但一直兜底恢复寻路」）：
# - 「藏宝」是行尾独立绿字链接片段（与坐标之间留有空档），RapidOCR 常
#   只读出「到北俱芦洲（112,35）」而丢掉「藏宝」，旧正则要求「）藏宝处」
#   紧邻 → 永远匹配不到，挖宝环出现后一次都不挖、follow 反复补点链接。
#   判定改为标记词 + 坐标正则：「藏宝/挖宝」仅挖宝环出现（给与阶段文案
#   是「将挖出来的宝藏送给X」，宝藏≠藏宝，不含这两个词）。
# - 右键锄头必须在人物站定后（用户 2026-11-27：到达后降落不是必须的，
#   飞行状态照常可挖）：22:09 寻路途中穿过藏宝点瞬间右键，服务器回
#   「坐标点不对」——按位置显示计人物在点旁，但 4s 后服务器处理时人已
#   走开。位置连续 DIG_STABLE_POLLS 次读取一致才允许使用；见「坐标点
#   不对」解除已用抑制，站定后按 DIG_RETRY_INTERVAL 重试。
DIG_HOE_ICON = item_catalog.icon("wabaochutou")
DIG_ARRIVE_TOLERANCE = 8        # 藏宝处到达容差（寻路停在点旁，±8）
DIG_POS_POLL = 1.0              # 位置 OCR 节流（轮询 0.5s，位置读 ~0.1s）
DIG_STABLE_POLLS = 2            # 站定确认：连续 N 次位置读取一致才右键
DIG_RETRY_INTERVAL = 5.0        # 用锄头失败重试间隔
DIG_USED_RETRY = 15.0           # 用过锄头后任务仍无变化的重新尝试间隔
DIG_FAIL_TEXT = "坐标点不对"     # 服务器拒绝挖宝的对话框文案
DIG_FAIL_ALERT = 3              # 连续 N 次未推进升级一条 ERROR（用户规则）
_DIG_STATE = {"key": None, "used": False, "used_at": 0.0,
              "last_pos_at": 0.0, "last_try": 0.0, "last_pos": None,
              "stable": 0, "tries": 0, "escalated": False}

_DIG_TARGET_RE = re.compile(
    r"到\s*([^（(]+?)\s*[（(]\s*(\d+)\s*[，,]\s*(\d+)\s*[）)]")
_DIG_MARKERS = ("藏宝", "挖宝")


def parse_dig_target(text):
    """解析挖宝任务目标：「到白骨山（237，26）藏宝处」→ (地图, x, y)。

    不要求坐标后紧跟「藏宝处」：该处是独立绿字片段，OCR 常丢字
    （2026-11-27 实机，见上方注释）。
    """
    m = _DIG_TARGET_RE.search(text or "")
    if not m:
        return None
    return m.group(1).strip(), int(m.group(2)), int(m.group(3))


def _is_dig_text(text):
    """追踪文本是否挖宝环（标记词见上方实机教训）。"""
    return any(m in text for m in _DIG_MARKERS)


def _dig_tick(win, items, img):
    """挖宝监控：追踪为挖宝环且到达目标坐标 → 站定 → 右键锄头。

    返回 True 仅在本帧真正执行了动作（右键锄头，帧已过期）时；
    其余帧一律返回 False，交回 follow 正常链路——前往藏宝处的导航
    由 follow 点任务追踪绿字驱动（用户 2026-11-26：藏宝处可以点击
    任务追踪到达目的地）。旧实现非到达帧恒返回 True，wait_handler
    占住内层轮询，follow 永远看不到任务签名变化、不点追踪链接，
    挖宝环出现后人物原地不动（2026-11-27 实机日志）。
    """
    text = _task_text_from_items(items)
    if not _is_dig_text(text):
        if _DIG_STATE.get("key") is not None:
            _DIG_STATE.update(key=None, used=False, last_pos=None,
                              stable=0, tries=0, escalated=False)
        return False
    target = parse_dig_target(text)
    if target is None:
        return False
    tmap, tx, ty = target
    key = (tmap, tx, ty)
    now = time.time()
    if _DIG_STATE.get("key") != key:
        _DIG_STATE.update(key=key, used=False, used_at=0.0,
                          last_pos_at=0.0, last_try=0.0, last_pos=None,
                          stable=0, tries=0, escalated=False)
        log(f"{TAG}挖宝任务：{tmap} ({tx},{ty}) 藏宝处", "SYS")
    # 服务器拒绝（人物未站定/不在藏宝点）：解除已用抑制，站定后重试
    if any(DIG_FAIL_TEXT in t for t, _r, _s in (items or [])):
        if _DIG_STATE.get("used"):
            _DIG_STATE.update(used=False, used_at=0.0)
        _DIG_STATE.update(last_pos=None, stable=0)
        return False
    if _DIG_STATE.get("used"):
        # 已用过锄头：等任务推进（挖到物品/换环）由 follow 正常检测。
        # 长时间无变化（右键可能落在动画/遮挡帧没生效）允许重试一次
        if now - _DIG_STATE.get("used_at", 0.0) < DIG_USED_RETRY:
            return False
        _DIG_STATE.update(used=False, last_try=now)
    if now - _DIG_STATE["last_pos_at"] < DIG_POS_POLL:
        return False
    _DIG_STATE["last_pos_at"] = now
    if img is None:
        return False
    pos = game_map.read_map_position(win, img=img)
    if pos is None or not map_nav.names_match(pos[0], tmap) \
            or abs(pos[1] - tx) > DIG_ARRIVE_TOLERANCE \
            or abs(pos[2] - ty) > DIG_ARRIVE_TOLERANCE:
        _DIG_STATE.update(last_pos=None, stable=0)
        return False
    # 站定确认：连续 DIG_STABLE_POLLS 次位置一致才右键——寻路穿过藏宝
    # 点瞬间右键会被服务器判「坐标点不对」（2026-11-27 实机）
    if _DIG_STATE.get("last_pos") == pos:
        _DIG_STATE["stable"] = _DIG_STATE.get("stable", 0) + 1
    else:
        _DIG_STATE["stable"] = 1
    _DIG_STATE["last_pos"] = pos
    if _DIG_STATE["stable"] < DIG_STABLE_POLLS:
        return False
    if now - _DIG_STATE["last_try"] < DIG_RETRY_INTERVAL:
        return False
    _DIG_STATE["last_try"] = now
    ok, info = item_use.use_task_box_item(
        win, DIG_HOE_ICON, "挖宝锄头", prefix="300环")
    log(f"{TAG}挖宝：{info}", "SYS" if ok else "WARN")
    if ok:
        tries = _DIG_STATE.get("tries", 0) + 1
        _DIG_STATE.update(used=True, used_at=time.time(), tries=tries)
        if tries >= DIG_FAIL_ALERT and not _DIG_STATE.get("escalated"):
            _DIG_STATE["escalated"] = True
            log(f"{TAG}挖宝连续 {tries} 次未推进任务（{tmap} {tx},{ty} "
                f"藏宝处），请人工确认人物是否站在藏宝点上", "ERROR")
    return True


# ---- 天下无贼类环（2026-11-27 实机，用户）：敲怪小游戏 + 失败重试 ----
# 流程：追踪「天下无贼[江湖历练任务]」（内容「乌鸡国王后频频遭贼骚扰，过去
# 查探一下。」）→ 点追踪绿字走到乌鸡国王后 → 对话框（无边框但标准框命中，
# 剧情页由点屏兜底推进）→ 选项「毛贼！休想逃！」（已加入
# TASK_ACCEPT_OPTIONS）→ 规则面板 9~10s → 浮空岛竞技场 48s（见
# minigames/tianxiawuzei.py）→ 达标推进下一环 / 未达标失败对话后任务
# 追踪不变 → 重走追踪链接再次挑战（本模块驱动重试）。
# 重试条件（全部满足）：追踪文本仍含「无贼/遭贼骚扰」+ 上次对局已结束且
# 间隔 >= TXWZ_RETRY_GAP + 无标准对话框（失败对话已关闭）+ 不在战斗。
# 连续重试 3 次仍不推进升级一条 ERROR（用户规则：周期失败别每轮 WARN）。
# 两种类型按入口对话选项文案提前区分（用户 2026-11-28 规则）：
# - 竞技场型选项带「(130分以上即可通关)」后缀 → 不注入爆竹计划；
# - 战斗型为裸「毛贼！休想逃！」→ 选项出现时给战斗线程注入大型爆竹计划
#   （txwz.run_firecracker_battle，必须在作战前注入）。
# 入口选项是独立证据，不依赖追踪面板文本（面板在 NPC 剧情对话期间可能
# 瞬断，2026-11-28 23:24 实机无计划开战、战斗线程点自动的教训）。
# 战斗中本函数让位，战斗结束（watch_in_battle 翻转）后按上述同一重试
# 链路重走追踪链接。
TXWZ_RETRY_GAP = 2.0        # 对局结束 → 允许重走的最小间隔（秒，等对话框渲染）
TXWZ_RETRY_INTERVAL = 4.0   # 重走追踪链接的重试退避（点击未生成对话时）
# 追踪面板持续不可见多久后才清爆竹计划（秒）。2026-11-28 实机：入口选项
# 点击后追踪面板可能瞬断（NPC 剧情/战斗过渡），旧逻辑单帧「追踪文本不含
# 无贼」即清计划，把已注入的计划在开战前清掉，战斗退回常规调度（点自动）。
# 只有面板持续不可见超过该时长才视为残留清理（防计划跨任务泄漏）。
TXWZ_PLAN_STALE = 20.0
# 追踪文本明确显示别的环后需持续多久才判本环结束（秒）：单帧 OCR 可能
# 只读到标题框「[江湖历练任务]」而丢了「无贼/遭贼骚扰」内容行，瞬断即清
# 同样会误清开战前的计划。正切环时延迟该时长清计划无副作用。
TXWZ_RING_GONE_GRACE = 5.0
_TXWZ_STATE = {"ended_at": 0.0, "retry_at": 0.0, "retries": 0,
               "battle_seen": False, "entry_kind": None, "seen_at": 0.0}

# 画符关窗重开（用户 2026-11-27 规则）：同一制符窗口画 1 次不通过 →
# minigames/huafu.play 点窗口右上角 X 关闭（第三项返回待重走）→ 本模块
# 重走任务追踪链接重新开始，符文随机换一个。关窗后 NPC 还会弹「这个
# 骗子，竟敢溜！」对话（由 follow 对话链推进），对话链走完到空闲帧后
# 才点链接重走（静默门见 _track_restart_idle），直到新的制符窗口出现
# （is_ready 分支清 pending）。连续重走 3 次仍换不到可画符文升级一条
# ERROR（用户规则：周期失败别每轮 WARN）。
HUAFU_RESTART_INTERVAL = 10.0   # 重走追踪链接的重试退避（秒）
HUAFU_RESTART_TIMEOUT = 120.0   # 重开等待上限（秒）：超时仍未见到新制符窗口
                                # 即放弃重开（防 pending 跨环残留反复点链接）
_HUAFU_STATE = {"pending": False, "next_at": 0.0, "restarts": 0, "since": 0.0}

# 重走点击静默门（用户 2026-11-28 实机死循环教训）：关窗后的 NPC 台词与
# 重开对话由 follow 对话链推进，追踪链接点击若落在对话/寻路中途，游戏会
# 把整段任务对话从头重放（人物重新寻路到 NPC）——10s 间隔的重走永远打断
# 在对话中途，对话走不到选项、制符窗口再也回不来（2026-11-28 00:34~00:37
# 日志：重走第 1~19 次，对话框反复回到「雷鸟」第一页）。只在「无标准
# 对话框 + 人物站定」的空闲帧才允许重走点击。
_RESTART_WALK = WalkGuard()


def _track_restart_idle(win, img):
    """重走任务追踪链接前的静默门：对话框在场或人物移动中返回 False。

    对话框在场：NPC 台词/选项正由 follow 对话链推进，点追踪链接会把整段
    任务对话从头重放（2026-11-28 画符死循环教训）。人物移动中：上一次
    重走/任务对话的自动寻路还没走完，再点只会重复起步（同「点屏推进须
    站定」规则，2026-11-11）。无帧可查按未寻路放行（WalkGuard 返回
    None），保持旧行为防位置区不可读时重走饿死。
    """
    if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        _RESTART_WALK.reset()  # 对话期间的像素不作寻路判定基线
        return False
    return _RESTART_WALK.walking(win, img) is not True


def _huafu_restart(win, img):
    """画符单次运笔不通过已关窗：重走任务追踪链接重新开始（换符文）。

    用户 2026-11-27 规则。关窗后 NPC 对话可能仍在场，任务链接点击可能
    被挡住/未生效——按 HUAFU_RESTART_INTERVAL 退避反复重走，直到新的
    制符窗口出现（_wait_handler 的 is_ready 分支清 pending）。

    2026-11-28 实机：重走点击必须先过 _track_restart_idle 静默门——对话
    推进中点链接会让整段任务对话从头重放，形成「对话框重头开始」死循环。
    """
    if not _track_restart_idle(win, img):
        return  # 对话/寻路进行中：本帧不点，交 follow 链推进后下轮再试
    _HUAFU_STATE["next_at"] = time.time() + HUAFU_RESTART_INTERVAL
    ok, info = task_tracker.track_task(win, TASK_TITLE)
    if ok:
        app_utils.mark_track_walk()
        _HUAFU_STATE["restarts"] += 1
        log(f"{TAG}画符：已重走任务链接重新开始"
            f"（第 {_HUAFU_STATE['restarts']} 次）",
            "ERROR" if _HUAFU_STATE["restarts"] >= 3 else "SYS")
    else:
        log(f"{TAG}画符：重走任务链接失败: {info}", "WARN")


# ---- 四锁四色钥匙开锁环（妙趣横生变体，2026-11-27 实机）----
# 入口：追踪「妙趣横生[江湖历练任务]」→ 点绿字到阿合奇阿洪 → 对话框选项
# 「解开这奇锁！」（已加入 TASK_ACCEPT_OPTIONS）→ 开锁面板（剩余次数
# 10，四色钥匙 Mastermind，实现见 minigames/sanbaihuan_jiesuo.py）。
# 次数保护（用户 2026-11-27 规则）：剩余次数不足时小游戏点面板右上角 X
# 关窗并返回 reopen（仅限一次），本模块按 HUAFU 同款机制重走任务追踪
# 链接重开面板（关窗后 NPC 对话/寻路可能仍在，follow 正常链路配合推进，
# 本分支周期重试直到面板重新出现）。
# 同一标题「妙趣横生」还会随机出别的玩法（转盘等），识环一律以面板
# 模板命中为准，不看标题。
JIESUO_RESTART_INTERVAL = 10.0   # 关窗后重走追踪链接的重试退避（秒）
JIESUO_RESTART_TIMEOUT = 120.0   # 重开等待上限（秒）：超时放弃重开
JIESUO_RESET_SECONDS = 300.0     # 面板消失超过此时长 → 允许下一实例再重开一次
                                 # （同一标题会随机换玩法，标题可能仍是妙趣横生）
_JIESUO_STATE = {"pending": False, "next_at": 0.0, "restarts": 0,
                 "since": 0.0, "reopened": False, "last_panel_at": 0.0}


def _jiesuo_tick(win, bgr, items, img):
    """开锁小游戏：面板在场阻塞求解；点 X 关窗后周期重走追踪链接重开。

    返回 True 仅在本帧真正执行了动作（面板求解或重走点击）时，其余帧
    False 交回 follow 正常链路——关窗重开后的 NPC 对话/寻路推进不能
    被本分支占帧（同 _dig_tick/_huafu_restart 教训）。

    重走点击与画符同款静默门（_track_restart_idle，2026-11-28 死循环
    教训）：对话推进/寻路中途点追踪链接会把整段任务对话从头重放。
    """
    if jiesuo_mini.is_ready(bgr):
        _JIESUO_STATE["pending"] = False  # 面板已（重新）打开
        _JIESUO_STATE["last_panel_at"] = time.time()
        status, info = jiesuo_mini.play(
            win, prefix=TAG,
            allow_reopen=not _JIESUO_STATE["reopened"])
        log(f"{TAG}开锁小游戏：{info}",
            "ERROR" if status == jiesuo_mini.STATUS_FAIL else "SYS")
        if status == jiesuo_mini.STATUS_REOPEN:
            _JIESUO_STATE.update(pending=True, next_at=0.0,
                                 since=time.time(), restarts=0,
                                 reopened=True)
            _RESTART_WALK.reset()
        return True
    if _JIESUO_STATE["pending"]:
        now = time.time()
        if now - _JIESUO_STATE["since"] >= JIESUO_RESTART_TIMEOUT:
            _JIESUO_STATE.update(pending=False, reopened=False,
                                 last_panel_at=0.0)
            log(f"{TAG}开锁：重开等待超时（{JIESUO_RESTART_TIMEOUT:.0f}s "
                f"未见开锁面板），放弃重开交回正常跟踪", "WARN")
            return False
        if now >= _JIESUO_STATE["next_at"]:
            if not _track_restart_idle(win, img):
                return False  # 对话/寻路进行中：下轮再试
            _JIESUO_STATE["next_at"] = now + JIESUO_RESTART_INTERVAL
            ok, info = task_tracker.track_task(win, TASK_TITLE)
            if ok:
                app_utils.mark_track_walk()
                _JIESUO_STATE["restarts"] += 1
                log(f"{TAG}开锁：已重走任务链接重开面板"
                    f"（第 {_JIESUO_STATE['restarts']} 次）",
                    "ERROR" if _JIESUO_STATE["restarts"] >= 3 else "SYS")
            else:
                log(f"{TAG}开锁：重走任务链接失败: {info}", "WARN")
        return False
    # 环已切走（追踪标题不再是「妙趣横生」）或面板已消失足够久：复位重开
    # 计数，下一实例可再重开一次（同标题会随机换玩法，标题也可能不变）
    stale = (_JIESUO_STATE["last_panel_at"]
             and time.time() - _JIESUO_STATE["last_panel_at"]
             >= JIESUO_RESET_SECONDS)
    if stale or "妙趣横生" not in _task_text_from_items(items):
        _JIESUO_STATE.update(pending=False, restarts=0, reopened=False,
                             last_panel_at=0.0)
    return False


def _txwz_ring(text):
    """追踪文本是否为天下无贼环（标题「天下无贼」或内容「遭贼骚扰」）。"""
    return "无贼" in (text or "") or "遭贼骚扰" in (text or "")


def _txwz_tick(win, items, img_np, img):
    """天下无贼处理：入口按选项文案分型；战斗型注入爆竹计划；竞技场型阻塞对局。

    入口对话即可提前区分（用户 2026-11-28）：选项带「(130分以上即可
    通关)」后缀=竞技场型（打盗贼，不注入）；裸「毛贼！休想逃！」=战斗型
    （放爆竹，选项出现时注入大型爆竹战斗计划，战斗线程进场即接管）。
    战斗中让位给战斗线程；战斗结束后任务未推进则按原链路重走追踪链接。

    2026-11-28 实机教训：入口判定不得依赖追踪面板文本。NPC 剧情对话
    期间追踪面板可能暂时不在场/OCR 读废（23:24:31 日志：面板文本残缺，
    旧逻辑整段跳过分型与注入，裸选项被 follow 对话链直接点掉，战斗以
    无计划开打、常规调度随即点自动按钮）。入口选项「毛贼！休想逃！」
    仅本环出现，命中即可独立证明本环（txwz.entry_option_present）。
    同理，追踪面板瞬断不得清掉已注入的爆竹计划（计划注入后紧跟开战），
    只有面板明确渲染出别的环、或持续不可见超过 TXWZ_PLAN_STALE 才清。

    返回 True 仅在本帧真正执行了动作（对局或重走点击）时，其余帧一律
    False 交回 follow 正常链路——前往 NPC 的导航由 follow 点追踪绿字驱动，
    对话页与入口选项由 follow 对话链（点屏兜底 / known_green_options）处理。
    """
    text = _task_text_from_items(items)
    dlg_text = "".join(t for t, _r, s in (items or []) if s >= 0.55)
    # 入口选项判定只看对话框区行（x≥PANEL_MAX_X）：第二形态入口是裸
    # 「天下无贼」选项（2026-12-09 渔村村长实机），追踪面板标题
    # 「天下无贼[江湖历练任务]」含同一子串，混进来会每帧误判入口并
    # 提前按战斗型注入爆竹计划
    option_text = "".join(t for t, r, s in (items or [])
                          if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X)
    ring_active = _txwz_ring(text)
    entry_visible = txwz.entry_option_present(option_text)
    # 战斗型：战斗线程已确认在战斗 → 爆竹计划接管，本模块不做竞技场/重试
    if battle_lib.watch_in_battle():
        _TXWZ_STATE["battle_seen"] = True
        _TXWZ_STATE["seen_at"] = time.time()
        return False
    if _TXWZ_STATE.get("battle_seen"):
        # 战斗刚结束（胜负未知）：任务追踪未推进 → 走失败重试链路；若任务
        # 已推进，下面非本环分支会复位状态并清除计划。
        _TXWZ_STATE["battle_seen"] = False
        if ring_active:
            _TXWZ_STATE["ended_at"] = time.time()
            log(f"{TAG}天下无贼战斗结束，任务未推进，准备重走追踪链接", "SYS")
    if not ring_active and not entry_visible:
        # 非本环。清计划/复位措辞分三档：
        # - 面板明确渲染出别的环（文本仍含批次标题「江湖历练任务」）且
        #   已持续 TXWZ_RING_GONE_GRACE 秒（防单帧 OCR 只读到标题框、
        #   丢「无贼/遭贼骚扰」内容行的瞬断误判）→ 本环结束，清计划+复位；
        # - 面板持续不可见超过 TXWZ_PLAN_STALE 秒 → 兜底清计划，防残留；
        # - 其余（NPC 剧情/战斗过渡的瞬断）不动——计划注入后紧跟开战，
        #   瞬断即清会让战斗退回常规调度（2026-11-28 23:24 实机教训）。
        since = time.time() - _TXWZ_STATE.get("seen_at", 0.0)
        if TASK_TITLE in text and since >= TXWZ_RING_GONE_GRACE:
            plan = battle_lib.battle_plan()
            if plan and plan.get("kind") == "firecracker":
                battle_lib.clear_battle_plan()
                log(f"{TAG}天下无贼环结束，已清除大型爆竹战斗计划", "SYS")
            _TXWZ_STATE.update(ended_at=0.0, retry_at=0.0, retries=0,
                               battle_seen=False, entry_kind=None, seen_at=0.0)
        elif since >= TXWZ_PLAN_STALE:
            plan = battle_lib.battle_plan()
            if plan and plan.get("kind") == "firecracker":
                battle_lib.clear_battle_plan()
                log(f"{TAG}天下无贼环追踪持续不可见，已清除大型爆竹战斗计划",
                    "WARN")
            _TXWZ_STATE["seen_at"] = time.time()
        return False
    _TXWZ_STATE["seen_at"] = time.time()
    # 入口对话提前区分类型（用户 2026-11-28 规则）：竞技场型选项带
    # 「(130分以上即可通关)」后缀，战斗型是裸「毛贼！休想逃！」。
    # - 战斗型：必须在作战前注入爆竹计划——战斗线程进场确认后立即读
    #   计划，进战斗再注入会晚一步；
    # - 竞技场型：不注入，并清掉上一轮可能残留的爆竹计划。
    if entry_visible:
        kind = txwz.classify_entry(dlg_text)
        if kind != _TXWZ_STATE.get("entry_kind"):
            _TXWZ_STATE["entry_kind"] = kind
            log(f"{TAG}天下无贼：入口对话判定为"
                f"{'竞技场型（打盗贼，选项带130分后缀）' if kind == 'arena' else '战斗型（放爆竹，裸选项）'}",
                "SYS")
        if kind == "battle":
            plan = battle_lib.battle_plan()
            if not plan or plan.get("kind") != "firecracker":
                battle_lib.set_battle_plan(
                    {"kind": "firecracker",
                     "handler": txwz.run_firecracker_battle})
                log(f"{TAG}天下无贼：已注入大型爆竹战斗计划（战斗型入口）",
                    "SYS")
        else:
            plan = battle_lib.battle_plan()
            if plan and plan.get("kind") == "firecracker":
                battle_lib.clear_battle_plan()
                log(f"{TAG}天下无贼：竞技场型入口，已清除残留爆竹计划",
                    "SYS")
    if not ring_active:
        # 面板缺席/瞬断：仅凭入口选项注入计划，本轮不做规则面板/重试判定
        return False
    # 规则面板（拿起大锤…）或竞技场（分数/倒计时）：开始小游戏。
    # 「拿起大锤」是天下无贼独有文案；竞技场判据要求本环 + 顶部计分条。
    if "拿起大锤" in dlg_text \
            or ("倒计时" in dlg_text and "分数" in dlg_text):
        ok, info = txwz.play(win, prefix=MODE_NAME)
        log(f"{TAG}天下无贼：{info}", "SYS" if ok else "WARN")
        if ok:
            _TXWZ_STATE["ended_at"] = time.time()
        return True
    # 失败重试：一局结束后任务未推进（追踪文本不变）→ 重走追踪链接再挑战
    now = time.time()
    if not _TXWZ_STATE["ended_at"] \
            or now - _TXWZ_STATE["ended_at"] < TXWZ_RETRY_GAP \
            or now < _TXWZ_STATE["retry_at"]:
        return False
    if img is None or dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        return False  # 失败对话还没关：交给剧情兜底推进，关闭后再重走
    _TXWZ_STATE["retry_at"] = now + TXWZ_RETRY_INTERVAL
    ok, info = task_tracker.track_task(win, TASK_TITLE, pre_items=(items, img_np))
    if ok:
        app_utils.mark_track_walk()
        _TXWZ_STATE["retries"] += 1
        _TXWZ_STATE["ended_at"] = 0.0  # 待下一次对局结束再重置
        log(f"{TAG}天下无贼未通关，已重走任务链接再次挑战"
            f"（第 {_TXWZ_STATE['retries']} 次重试）",
            "ERROR" if _TXWZ_STATE["retries"] >= 3 else "SYS")
    else:
        log(f"{TAG}天下无贼重走任务链接失败: {info}", "WARN")
    return True


def _wait_handler(win, items, img_np, img):
    """follow 注入：小游戏/挖宝/环数刷新；残留任务栏补关。"""
    if img is None:
        return False
    if _ring_panel_cleanup_tick(win):
        return True  # 残留面板已处理：本帧 OCR 已过期
    if _txwz_tick(win, items, img_np, img):
        return True
    bgr = game_map.bgr_frame(img)
    # 四锁四色钥匙开锁（妙趣横生变体，2026-11-27 实机）：面板在场即接管
    if _jiesuo_tick(win, bgr, items, img):
        return True
    # 卜卦盘三才归位（妙趣横生变体，2026-11-29 实机）：面板在场即接管——
    # 读盘面字形位置 → BFS 最短齿轮序列 → 逐击转动；面板关闭即完成，
    # 求解入口/节奏全部收敛在小游戏模块（minigames/sanbaihuan_bugua.py）
    if bugua_mini.is_ready(bgr):
        log(f"{TAG}检测到「卜卦盘」小游戏面板，开始三才归位求解", "SYS")
        ok, info = bugua_mini.play(win, first_img=img, prefix=MODE_NAME)
        log(f"{TAG}卜卦盘：{info}", "SYS" if ok else "WARN")
        return True
    # 整理货物（妙趣横生变体，2026-12-03 实机全流程验证）：面板在场即
    # 接管——8×8 同色连通消除，得分 5×n²，前瞻搜索优先合并大组；无解
    # 时点特殊棋子换车；累计 5000 分面板自动关闭（书脊模板消失=结束）。
    if huowu_mini.is_ready(bgr):
        log(f"{TAG}检测到「整理货物」小游戏面板（货物成山），开始自动消除",
            "SYS")
        ok, info = huowu_mini.play(win, first_img=img, prefix=MODE_NAME)
        log(f"{TAG}整理货物：{info}", "SYS" if ok else "WARN")
        return True
    # 擦拭古籍（妙趣横生变体，2026-11-28 实机）：面板在场即接管——
    # 规则面板「开始」点击、黑点记忆、逐点两下擦净都在小游戏模块闭环。
    # 锚点未命中时以「开始」按钮兜底入口（规则面板换皮/漂移的保险，
    # 2026-11-28 锚点含背景行导致入口漏检的教训）。
    if chenai_mini.is_ready(bgr) or chenai_mini.is_rule_panel(bgr):
        log(f"{TAG}检测到「擦拭古籍」小游戏面板，开始记忆/擦净灰尘", "SYS")
        ok, info = chenai_mini.play(win, first_img=img, prefix=MODE_NAME)
        log(f"{TAG}擦拭古籍：{info}", "SYS" if ok else "WARN")
        return True
    # 画符（灵心巧手：蝴蝶妹妹「制符」窗口，2026-11-27 实机）
    if huafu_mini.is_ready(bgr):
        _HUAFU_STATE["pending"] = False  # 窗口已（重新）打开，重开达成
        log(f"{TAG}检测到画符小游戏（制符窗口），开始照描符文", "SYS")
        ok, info, restart = huafu_mini.play(win, prefix=MODE_NAME)
        log(f"{TAG}画符处理：{info}", "SYS" if ok else "WARN")
        if restart:
            _HUAFU_STATE["pending"] = True
            _HUAFU_STATE["next_at"] = 0.0  # 空闲帧立即重走任务追踪
            _HUAFU_STATE["since"] = time.time()
            _RESTART_WALK.reset()
        return True
    # 关窗重开等待期：周期重走任务追踪链接，直到制符窗口重新出现
    # （用户 2026-11-27 规则：画 1 次不通过关窗重开换符文）。**本分支
    # 不得 return True**：重开后要由 follow 内置对话链推进 NPC 对话、
    # 点「交给我吧」选项，wait_handler 占住本帧会让对话永不推进、
    # 制符窗口不再出现而卡到超时（同 _dig_tick 占帧教训）。
    if _HUAFU_STATE["pending"]:
        now = time.time()
        if now - _HUAFU_STATE["since"] >= HUAFU_RESTART_TIMEOUT:
            _HUAFU_STATE["pending"] = False
            log(f"{TAG}画符：重开等待超时（{HUAFU_RESTART_TIMEOUT:.0f}s 未见"
                f"制符窗口），放弃重开交回正常跟踪", "WARN")
            return False
        if now >= _HUAFU_STATE["next_at"]:
            _huafu_restart(win, img)
        return False
    if jigsaw.is_ready(bgr):
        log(f"{TAG}检测到拼图小游戏（准备好了），开始自动求解", "SYS")
        ok, info = jigsaw.play(win, prefix=TAG)
        log(f"{TAG}拼图处理：{info}", "SYS" if ok else "WARN")
        return True
    if _dig_tick(win, items, img):
        return True
    # 运行中限频刷新当前环数（用户 2026-11-28 指定任务栏路径）：
    # 放在挖宝动作之后，挖宝右键帧优先，不抢动作。
    return _ring_refresh_tick(win, items, img)


def verify_claim_flow(win):
    """诊断：只走到萧举人并读取对话框选项（不点选项、不领取）。"""
    ok, info = _walk_to_xiao(win, TAG)
    if not ok:
        return False, info
    frame = _wait_npc_dialog(win, TAG)
    if frame == WEEK_DONE_INFO:
        # 本周已完成提示（标准对话框、无选项）：识别本身正常
        return True, WEEK_DONE_INFO
    if frame is None:
        return False, "未出现萧举人对话框"
    items, _img_np = frame
    texts = [t for t, _r, _s in items]
    return True, f"萧举人对话框正常，文本行 {len(texts)} 条"
