"""五倍任务自动化。

流程（与修罗基本一致）：
0. 任务追踪中已有五倍任务（续跑）→ 跳过领取，直接跟踪
1. 领任务（已实现）：宝象国领取点
   1.0 非队长 → 核心流程不执行，任务保持运行仅战斗线程自动操作
   1.1 队长先走到领取点附近（队伍是否满都先走位）：
       已在领取点 86,86 附近（±15）→ 跳过寻路；
       不在宝象国 → 世界地图点击宝象国图标 → 小地图点击 (514,483) 寻路；
       在宝象国但不在领取点附近 → 直接打开小地图点击 (514,483) 寻路
       寻路等待到达 86,86（±5，更严格：走动中识图点击容易点不到）
   1.2 到达后持续监控队伍人数（通用设置-五倍设置，仅队长生效）：
       满足最少人数才领取；不满足 10 秒后重查，人留在领取点；
       队长被转移则转 1.0 非队长模式
   1.3 识图 wubei_lingqu.png（领取任务按钮）/ wubei_xiangmoshiwei.png
       （降魔侍卫 NPC）点击 → 对话框点绿色选项「除魔卫国，义不容辞」
       → 校验任务出现在追踪面板。入口点击按坐标门控三规则：走位到达
       只在落点 (94,84)±2 点按钮、站着到达 (86,86)±15 内可见即点、
       降魔侍卫 (86,78)±6 内可见也可点（仅站着到达生效，走位途中
       经过侍卫旁不点——见 _wait_claim_entry）
   1.4 自动巫医（通用设置开关，默认开、每 5 轮一次，与修罗一致）：
       每 N 轮领取后无条件前往宝象国巫医 NPC (93,122) 医治——小地图
       点击 (517,418) 寻路 → 点击 wubei_baoxiangguowuyi.png 打开医治
       对话框（战斗线程处理，8s 超时自行点击选项兜底，见 _run_wuyi_chain）
2. 寻路：点击任务追踪绿字自动寻路（复用 workflows.follow.follow_task）
3. 对话开打：寻路到达后出现对话面板 → 点击绿色选项进入战斗
   （选项文案随场景变化，FIGHT_DIALOG_OPTIONS 逐一匹配；点击成功
   标记本轮战斗由对话开打进入）
4. 战斗：战斗由 battle.watch_loop 线程自动操作；follow_task 战斗中自动跳过识别
   战斗失败（用户 2026-11-14）：战斗结束任务仍在追踪、或战死落轮回司
   → 队长走世界地图/小地图寻路回宝象国领取点（**五倍回城符只有任务
   完成才能使用**，战斗失败/死亡时不可用——用户 2026-11-26 确认，
   恢复链路不得再尝试回城符）后**直接重新领取替换**（五倍无需取消
   任务，游戏允许重领替换；黄袍怪多杀两场之间任务仍在属正常，只按
   落轮回司判定）；非队长不重领，
   转保持模式并自动归队；重新领取前强制队伍检查（暂离/组号归队/补人）。
   顺序（用户 2026-11-26）：**队长先回宝象国、再替组号队员归队**——
   轮回司归队会把队员传送到轮回司，队长随后回城，队员白跑还要二次
   归队；恢复期队伍检查只读身份/人数（away_handling=False），归队
   推迟到走位到领取点后（_rejoin_deferred）。换领意图保持到领取成功：
   领取被队伍不足打断时下一轮仍走替换分支，不得按「已有任务」续跑
   打过期的失败任务（2026-11-26 实机：人补齐后没重领、到场无法开打）
5. 返程（已实现，逻辑与修罗一致）：战斗结束后用五倍回城符回宝象国
   （仅对话开打进入的战斗才返程，其他方式进入的战斗不自动返程）：
   打开背包 → 打开任务储物格（box_task/box_task_selected 双模板比分数
   判定）→ 右键五倍回城符 → 关闭世界地图/小地图/背包（回城符模板
   wubei_huichengfu.png 缺失时返程失败走世界地图寻路兜底）
6. 循环往复；达到次数上限时结束任务进程

战斗由 battle.watch_loop 线程自动处理——任务启动即运行、任何模式下生效。

对话框选项实测（2026-10-08）：选项与故事文本、拒绝选项同框渲染，
「除魔卫国，义不容辞」单行完整文案首轮命中（0.89，绿色像素判定把
非绿色故事文本排除）；匹配仍按 完整文案 → 尾部「义不容辞」→「不容辞」
兜底 三级尝试以防换行渲染。对话框点屏幕中间也会关闭（2026-11-09 用户
确认；旧注释「点中间不关闭」结论有误）；验证模式用拒绝选项「事态严重，
我等退散」关闭且不领取（实测绿色，不依赖点击位置）。
追踪面板标题实测为「xxxx[除魔任务]」（OCR 常读作「降魔任务」，
见 TASK_TITLE 注释：用两种读法的公共尾部「魔任务」匹配）。
"""
import random
import re
import time
import traceback

import cv2
import numpy as np

from ..core.app_utils import human_click, human_move, log, move_away, norm_text
from ..core import app_utils  # 高性能模式共享设施（固定位置缓存点击）
from ..device import task_tracker  # 任务追踪面板操作
from ..device import task_panel  # 任务栏（Alt+Q）：无追踪时读降魔任务目标
from ..device import demon_task  # 降魔任务类型/目标识别（击杀/显形镜/暗雷）
from ..device import map as game_map  # 地图操作（世界地图/小地图/位置识别）
from ..device import map_nav  # 坐标化寻路（2026-11-30 起为唯一寻路路径）
from ..device import world_target  # 世界区名字 OCR（手动寻路到达后的目标兜底）
from ..device import team  # 组队检查（领取前队伍人数检查，仅队长生效）
from ..device import status_bars  # 血蓝检测（巫医验证模式血蓝报告）
from ..core import debug_overlay  # 调试信息悬浮层（任务进度更新）
from ..device.battle import (is_in_battle, is_in_battle_frame,
                     watch_in_battle as battle_watch_in_battle)  # 战斗状态判定（统一在 battle.py 中实现）
from ..device.battle import WUYI_DIALOG_TEXTS  # 巫医对话框文案（自动巫医等待判定）
from ..device.battle import find_wuyi_option  # 「全部医治和修复」选项定位（超时兜底自行点击）
from ..device import battle  # 巫医预期时间戳（点 NPC 后通知战斗线程切入 2s 高频检查）
from ..device import repair  # 自动修理装备（洛阳城，共享工具模块）
from ..core.settings import (load_task_counts,  # 任务次数上限
                             load_wubei_check_team,  # 五倍设置：检查队伍开关
                             load_wubei_auto_create_team,  # 五倍设置：自动创建队伍开关
                             load_wubei_auto_rejoin,  # 五倍设置：自动归队开关
                             load_wubei_auto_kick_away,  # 五倍设置：暂离超时自动请离开关
                             load_wubei_kick_away_minutes,  # 五倍设置：暂离超时（分钟）
                             load_wubei_shout_switch,  # 五倍设置：缺人自动喊话开关
                             load_wubei_shout_text,  # 五倍设置：缺人喊话内容
                             load_wubei_auto_wuyi,  # 五倍设置：自动巫医开关
                             load_wubei_wuyi_interval,  # 五倍设置：自动巫医间隔（轮）
                             load_wubei_auto_repair,  # 五倍设置：自动修理装备开关
                             load_wubei_repair_interval,  # 五倍设置：自动修理间隔（场战斗）
                             load_wubei_kuimulang_switch,  # 五倍设置：领取奎木狼任务开关
                             load_wubei_manual_nav,  # 五倍设置：兼容无快捷寻路
                             load_wubei_force_manual,  # 五倍设置：强制手动寻路
                             load_wubei_tab_group)  # 五倍设置：组号专用开关
from ..device.dialog_common import (SCREEN_CENTER_POS, green_option_center,
                            green_option_row_present,
                            _dialog_text_present,
                            _click_green_option_once,
                            dialog_frame_score, DIALOG_FRAME_THRESHOLD,
                            _click_screen_center,
                            WalkGuard,
                            last_center_click_at as dc_last_center_click_at,
                            )  # 对话框共享组件（屏幕中间点击/选项中心/文案检测）
from ..workflows.team_flow import TeamFlow  # 组队流程编排（检查/建队/补人/喊话/归队）
from ..workflows import follow  # 寻路期摄妖香续用（手动寻路行走期窗口）
from ..workflows import return_flow  # 返程流程编排（开箱/回程道具/清屏/归位）
from ..workflows import claim_flow  # 领取共享流程（选项/地图门控/校验探针）
from ..device import tab_group  # 组号模式（一窗口多 Tab）：初始化/队员 pass/抑制标志

# 任务模式与追踪面板标题（用户 2026-10-08 提供：追踪面板标题为
# 「xxxx[除魔任务]」——前缀是彩色徽标（如「降魔」），OCR 时有时无
# （修罗实测徽标丢失读成「任务【常规玩法］」），用徽标之外的稳定
# 公共子串作匹配串，领取校验与跟踪锚点通用。
# 实测 OCR 读到的分类文案为「降魔任务」（截图 4/6 均读「降」，
# 与早期校准的「除魔任务」不一致——OCR 对该字稳定误读或游戏原文
# 变化），匹配串取两种读法的公共尾部「魔任务」兼容两者
TASK_MODE = "五倍"
TASK_TITLE = "魔任务"
# 任务消失判定兜底串：标题行「xxxx[除魔任务]」的彩色徽标前缀会让区域
# OCR 整行漏检（修罗实测同款结构），has_task/消失确认/返程前复查误报
# 「任务已消失」→ 假完成一轮 + 计数虚增。兜底串取任务内容步骤行关键词
# （仅在任务存在时出现于面板左区，任务消失即随之消失——只会把「假消失」
# 纠正回「还在」，不会把「真消失」误判成「还在」）。「形镜」取「显形镜」
# 后两字：OCR 对「显」稳定误读成「豆」。新任务文案出现时在此追加。
TASK_FALLBACK_TEXTS = ("消灭黄袍怪", "消灭魔尊", "形镜", "锁妖网", "奎木狼")
# 锁妖网捕捉任务：追踪文案出现即无法自动推进（须点任务栏物品捕捉），
# 重新领取任务替换（用户 2026-10-11 确认游戏允许重领替换）
SUOYAOWANG_TRACK_TEXT = "使用任务栏的锁妖网捕捉"
# 奎木狼任务：追踪步骤行关键词（「消灭奎木狼」等）。领取奎木狼开关
# 关闭时检测到即重新领取替换——逻辑同锁妖网（2026-10-29 用户要求）
KUIMULANG_TRACK_TEXT = "奎木狼"
# 连续重新领取间隔（秒，用户 2026-10-29）：首次替换立即执行（与当前
# 逻辑无差异）；替换领取后新任务仍为锁妖网/奎木狼（或显形镜替换）时，
# 距上次替换领取满 8s 才再次替换——防连续快速重领；普通领取成功
# 即重置间隔（下一次替换重新视为首次）
REPLACE_INTERVAL = 8

# ---- 战斗失败重新领取（用户 2026-11-14）：与修罗不同，五倍无需取消
#      任务（游戏允许重领替换）——回宝象国后直接走领取/替换分支 ----
_BAOXIANG_RETRY_COUNT = 3       # 战斗失败后回宝象国的重试次数（世界地图/
                                # 小地图寻路偶发失败，与修罗同款）


class ReplaceTaskError(Exception):
    """任务无法自动推进，需重新领取替换（如锁妖网捕捉任务）。

    follow_task 约定：附加处理回调抛出的异常向上传播，供调用方做
    任务级终止——_handle_follow_extras 检测到替换文案时抛出。
    """

# ---- 领取任务（宝象国，用户实测） ----
BAOXIANGGUO = "宝象国"                              # 位置识别地名（精确匹配；世界地图标签同名）
LINGQU_ICON = "wubei_lingqu.png"                   # 五倍领取任务按钮（用户素材 18.png）
XIANGMOSHIWEI_ICON = "wubei_xiangmoshiwei.png"     # 降魔侍卫 NPC（用户素材 19.png，
                                                   # 待机动画致分数波动，轮询重试覆盖）
CLAIM_SPOT = (86, 86)                              # 领取点地图坐标（用户实测 86,86 附近）
CLAIM_NEAR_TOLERANCE = 15                          # 已在领取点附近判定容差（用户步 1.1）
CLAIM_NEAR_BTN_GRACE = 3.0                         # 位置近但按钮不可见时的渲染短窗口（秒）：
                                                   # 窗口内按钮出现即免寻路，仍无走小地图重走
# 领取入口点击的坐标门控三规则（用户 2026-10-29 定稿，替代静止确认）：
# 1. 小地图走位到达：lingqu 只在落点 (94,84)±WALK_ARRIVE_TOLERANCE 内点
#    ——快到目的地，微位移也能点中；±2 收紧后走位途中提前读入盒内的
#    提前量 <1 单位，点击仍落在按钮上
# 2. 站着到达：lingqu 在 (86,86)±CLAIM_NEAR_TOLERANCE 内可见即可点
# 3. 补充坐标（仅站着到达生效）：降魔侍卫在 (86,78)±XIANGMOSHIWEI_TOLERANCE
#    内可见也可点——走位到达不点 NPC（寻路途中经过侍卫旁会误点，
#    实测日志 21:21），走到落点点 lingqu
# 4. 走位到达补一条**驻足**规则（2026-11-16 实机 18:32；2026-11-25 修正）：
#    寻路终点不一定落在落点 (94,84)±5 —— 点击点与黄字「降魔侍卫」
#    重叠时会走到 NPC 旁（≈86,86），市场人流挡路时也会中途停在
#    (86,82)（2026-11-25 20:40 验证领取实测停留 12s+，入口模板已命中
#    但规则 1 永不命中，空等 7.5s 超时→重走→再超时）。驻足（位置连续
#    两轮相同，或 NPC 可见且位置显示消失连续两轮）后按规则 2/3 放行
#    ——走位途中位置每轮都在变，不会提前点击。原「任务筛选勾选/未知」
#    条件已移除：2026-11-21 起领取点统一取消勾选筛选，旧条件被永久禁用。
# 规则独立判定、互不否定（交叉区内任一入口可见都可领取）；拒收模板
# 远处可见/跨图误命中（按钮模板与修罗领取按钮同图 0.947、NPC 远距离
# 也会命中）。实现见 _wait_claim_entry。
XIANGMOSHIWEI_SPOT = (86, 78)
XIANGMOSHIWEI_TOLERANCE = 6
WALK_ARRIVE_TOLERANCE = 5                          # 寻路到达判定容差（用户步 1.2，更严格：
                                                   # 走动中识图点击容易点不到）
WALK_TARGET_SPOT = (94, 84)                        # 走位落点盒（用户 2026-10 用旧固定像素点击实测的
                                                   # 停点；2026-11-25 起坐标化领取点坐标
                                                   # BAOXIANG_CLAIM_COORD 也取 (94,84)）。规则 1
                                                   # 仍只认此盒——市场人流挡路时人物会中途停留，
                                                   # 由规则 4（驻足后按站着规则）兜底（2026-11-25）
BAOXIANG_MAP_POS = (517, 488)                      # 宝象国小地图上领取点位置的点击点（绝对坐标，
                                                   # 用户实测。2026-11-16 用户规则：小地图窗口
                                                   # 位置固定——即使被拖走，下次打开也会恢复到
                                                   # 默认位置，固定绝对坐标即可，锚点相对偏移
                                                   # 反而会因关闭按钮所在面板宽度变化点偏）
BAOXIANG_CLAIM_COORD = (94, 84)                    # 领取点坐标化寻路坐标（用户 2026-11-25 指定）：
                                                   # 默认面板几何下点击像素 (512,491)，人物走到
                                                   # (94,84)——即旧固定像素点击的实测停点
                                                   # （WALK_TARGET_SPOT）；2026-11-28 实机复验
                                                   # （可乐可口窗口：悬停读回 (94,84)、点击落点
                                                   # (94,84)）。小地图面板可拖动/缩放，几何漂移
                                                   # 由 map_nav trusted 单次悬停校验兜底（偏差
                                                   # 超限自动重采样）。市场人流挡路时中途会
                                                   # 暂停（实测 86,82），故入口点击另有驻足放行
                                                   # 兜底。此前为 (91,84)（像素 507,491，偏西
                                                   # 3 格）。坐标直点失败时回退用 BAOXIANG_MAP_POS
CLAIM_DIALOG_OPTION = "除魔卫国，义不容辞"           # 领取对话框绿色选项（游戏内原文，实测用字）
FULL_TEAM_DIALOG_TEXT = "前途凶险，还是请阁下组满5人队伍再来吧！"  # 领取被拒：队伍人数不足
                                                                   # （游戏要求组满 5 人）
CLAIM_OPTION_TAIL = "义不容辞"                      # 选项换行渲染时的尾部匹配串
CLAIM_OPTION_NEEDLES = (norm_text(CLAIM_DIALOG_OPTION),
                        norm_text(CLAIM_OPTION_TAIL),
                        norm_text("不容辞"))  # 完整→尾部→兜底（供 claim_flow）
DECLINE_DIALOG_OPTION = "事态严重，我等退散"          # 领取对话框拒绝选项（实测绿色）：
                                                   # 对话框点屏幕中间也会关闭（2026-11-09
                                                   # 用户确认）；验证模式用拒绝选项关闭
                                                   # （不领取），不依赖点击位置
CLAIM_ARRIVE_TIMEOUT = 90                          # 寻路到领取点的超时
CLAIM_ARRIVE_DIALOG_WAIT = 3.0                     # 到达领取点后等待「自动弹出
                                                   # 领取对话框」的短窗口（秒，仅
                                                   # 小地图黄字走位模式）：走位到达
                                                   # 信号可能早于角色真正走到 NPC，
                                                   # 窗口内未弹出按「没点中黄字」
                                                   # 处理，走正常队伍监控（用户
                                                   # 2026-11-16 原则）
CLAIM_BUTTON_TIMEOUT = 20                          # 到达后等待领取入口出现的超时
ENTRY_FIRST_WAIT = 7.5                             # 入口首轮等待：位置近判定可能误判
                                                   # （回城符落点距领取点约 12.5 单位，
                                                   # 超出可点击范围，入口不会出现）；
                                                   # 5 次 1.5s 轮询，覆盖 NPC 待机动画
                                                   # 相位波动 + 走位到达走到落点 (94,84)
                                                   # ±2 的余量（按钮 ~12 单位外可见，
                                                   # 走到落点盒约 3-4s；原 4.5s 会在走到
                                                   # 前超时触发重定位，每轮多走一次）；
                                                   # 未出现即小地图重走领取点——重走
                                                   # 寻路最多 ~2s，宁可早点重走（实测
                                                   # 2026-10-11 16:16 空等 20s 无入口，
                                                   # 手动走位才恢复）
CLAIM_DIALOG_TIMEOUT = 15                          # 领取对话框处理超时
CLAIM_DIALOG_APPEAR_TIMEOUT = 4                    # 点击领取入口后等待对话框出现的短窗口
                                                   # （正常 ~1.5s 即出）：超时未见选项判定
                                                   # 坐标不对，走小地图重定位兜底
CLAIM_VERIFY_WAIT = 5                              # 领取后任务进入追踪的正常轮询时长（秒）：
                                                   # 超时未检索到 → 小地图重走领取点后仅再检索一次，
                                                   # 仍无即判定失败（用户确认：多次重试无效）
CLAIM_VERIFY_WAIT_STALE = 20                       # 领取前有旧任务遗留面板时的轮询时长：
                                                   # 旧任务未完成走回重领（显形镜 AB 未中）时，
                                                   # 面板刷新延迟实测约 5-9s（2026-11-04），须等
                                                   # 新任务签名变化才确认，正常 5s 窗口不够

# ---- 对话开打（寻路到达后出现对话面板）----
# 绿色选项文案随场景变化（用户实测五倍不是「看打！」，可能是
# 「证明实力」「消灭它」）；全部枚举逐一匹配，命中即点
FIGHT_DIALOG_OPTIONS = ["看打！", "证明实力", "消灭它","奎星归位"]

# ---- 显形镜查探（宝象迷情[降魔任务]；追踪链接「前往火云壁、火云
#      戈壁处使用显形镜查探」换行渲染，A=火云壁 B=火云戈壁） ----
XIANXINGJING_DIALOG_TEXT = "一阵光芒闪过，白龙马出现在眼前，竟开口说起话来。"
# 短关键词兜底（2026-11-10）：长句 24 字在区域 OCR 截断/拆行/个别字
# 误读时过不了 0.85 模糊阈值——实测 22:18、22:38 两轮 B 处对话框明明
# 已出现（模板分 0.989），处理器却未命中文案，被剧情对话兜底点掉后
# 误判「本处未触发」→ A/B 配额耗尽 → 替换任务。命中任一短关键词即
# 视为白龙马对话框在场（关键词取句中稳定短语）。
XIANXINGJING_DIALOG_KEYWORDS = ("白龙马出现在眼前", "一阵光芒闪过")
# 无本买卖对话框（用户 2026-11-12 规则）：使用显形镜前后都可能出现
# （误点路边 NPC 等），带绿字选项「偶然路过」——出现即由
# _handle_xj_wuben 优先点选项关闭（剧情兜底对带绿字的对话不点屏）。
XJ_WUBEN_DIALOG_TEXT = "无本的买卖最好做"
XJ_WUBEN_OPTION = "偶然路过"
# follow 剧情兜底的「已知对话表」：白龙马对话框由显形镜处理器点一次关闭
# （用户 2026-11-11 确认一次即消失）。兜底若同时点击，第二次点击落到世界
# 会让人物走动、任务按钮模板窗口空耗（当日 5/26 次模板未命中，14:11 实机
# 白龙马已出但模板未识别）。长句 + 短关键词都给，OCR 截断时同样拦得住。
# 无本买卖对话框同表：由 _handle_xj_wuben 点「偶然路过」关闭，兜底不得
# 当无选项剧情对话点屏（有绿字时剧情兜底本就不点，此为双保险）。
WUBEI_STORY_KNOWN_TEXTS = (XIANXINGJING_DIALOG_TEXT,) \
    + XIANXINGJING_DIALOG_KEYWORDS + (XJ_WUBEN_DIALOG_TEXT,)
XIANXINGJING_TASK_ICON = "wubei_bailongma_task.png"  # 白龙马任务按钮（用户提供素材）
# 流程（用户实测）：白龙马对话框出现 → 先找任务按钮模板（用户
# 2026-12-14：命中对话框文案先找模板，与修罗手动寻路找目标逻辑
# 一致）——按钮在文字上方可见即直接点击开始对话；被文字遮挡才点屏幕
# 中间关闭文字（用户 2026-11-11 确认一次点击即关闭；处理器点后文案
# 仍在才按 3s 冷却再点，兜底与处理器不得各点一次）→ 再识别点击模板。
# 用户 2026-12-14 确认：用镜后的白龙马对话不会出现「证明实力」，必须
# 点击任务按钮模板才打开——本任务本质就是手动找模板 + OCR「白龙马」
# 文案；开打选项（证明实力/消灭它）由 FIGHT_DIALOG_OPTIONS 处理
XIANXINGJING_TEMPLATE_WINDOW = 6.0  # 关闭对话框后找模板的窗口（秒）
XIANXINGJING_LINK_KEYWORD = "镜"  # 追踪链接关键词（识别显形镜任务阶段）。
XIANXINGJING_USE_TEXT = "显形镜查探"  # 用镜文案精确匹配（「用显形镜查探。」/
                                  # 「显形镜查探。」变体共用子串；单字「镜」
                                  # 匹配宽泛可能命中其他含镜行——2026-10-24）
# 用单字「镜」而非「显形镜」：OCR 对「显」稳定误读（实测读成「豆形镜」），
# 三字全匹配会漏检导致状态机全程不启动；「镜」在五倍其他任务的追踪
# 文案中不出现（消灭魔尊/奎木狼/营救三藏等），误报风险可忽略
XIANXINGJING_GRACE = 6.0              # 用镜后等白龙马对话框的宽限（秒）
XIANXINGJING_ARRIVE_POLLS = 3         # 到达判定：锚点位置持续不变的轮询数（实测
                                      # follow 轮询 ~1.0-1.4s/次，2026-11-11；旧实现
                                      # 注释的 ~1.7s/次已过时）
XIANXINGJING_STABLE_TOL = 1           # 站定容差（每轴，相对窗口锚点的累计位移）：
                                      # 只容忍坐标 OCR 抖动 1；步行每轮询移动 2-3，
                                      # 累计必超——旧实现比相邻两帧（≤3/轴）会把
                                      # 行走判成静止（2026-11-11 半路用镜根因）
XIANXINGJING_MAP_MATCH_RATIO = 0.5    # 地图名与追踪链接文案滑动窗口的字符重合率下限
                                      # （「火云戈壁」vs OCR「火云洞」实测 2/4）
XIANXINGJING_MAP_VETO_CLICK = 3.0     # 地图门否决后重点寻路链接的最小间隔（秒）
XIANXINGJING_FLIP_MAX = 3             # 寻路未启动翻侧重试上限（每次导航）：对话框/
                                      # 遮挡吞点击时旧逻辑 A/B 无限乒乓（2026-11-11
                                      # 13:09 连续 11 次/50s），超限按失败替换任务
XIANXINGJING_USE_MAX = 2              # 最多用镜次数（A、B 两处）
XIANXINGJING_MOVE_STUCK_MAX = 4       # 点寻路链接后位置连续不变轮询数 → 换另一侧链接再点
                                      # （点回当前所在处链接时寻路不启动；偶现只识别到
                                      # 第二个链接致两侧点击可能同点，翻侧自愈）
XIANXINGJING_LINK_PITCH = 66          # A/B 两链接横向中心间距（实测 x 60-108 与 126-174）
XIANXINGJING_LINK_SPLIT_X = 110       # A/B 链接簇分界 x（簇中心 <110 为 A，≥110 为 B）
XIANXINGJING_QUOTA_STUCK_TIMEOUT = 6   # A、B 两处均失败后的卡死超时（秒）：
                                      # 等待无法完成任务（用户 2026-10-30：
                                      # 30s 没必要），6s 后抛 ReplaceTaskError
                                      # 重新领取替换任务——与「命中对话框后
                                      # 找不到模板 6s 替换」同档语义；对话框
                                      # 出现会取消计时（见 _handle_xianxingjing）
# A→B 回退状态机（A 失败后追踪签名不变，follow 不会重点链接——
# 本状态机按到达/用镜/宽限推进；关键词连续消失或新领取时重置。
# 注意：不能按签名文本变化复位——OCR 噪声（「前」读成「剪」、「显」
# 读成「豆」）让签名每轮询抖动，复位会把位置稳定计数清零，
# 到达判定永远凑不满 3 次）
_xj_phase = 0           # 0=等到达 1=已用镜等对话框
_xj_stable = 0          # 锚点位置持续不变的轮询数
_xj_anchor = None       # 到达判定锚点（稳定窗口起始位置，含地图名）
_xj_last_pos = None     # 上次位置
_xj_use_count = 0       # 已用镜次数
_xj_grace_start = 0.0   # 宽限窗口起点
_xj_warned = False      # 两处均失败仅告警一次
_xj_quota_exhausted_at = 0.0  # 配额耗尽起点（卡死超时后抛替换，见常量注释）
_xj_missing = 0         # 关键词连续消失轮询数（≥2 视为阶段结束）
_xj_need_move = False   # 点寻路链接后须位置先变化才允许再次用镜
_xj_walk_from = None    # 寻路链接点击时的位置（验证移动起点）
_xj_move_stuck = 0      # 点寻路链接后位置连续不变轮询数（翻侧重试判据）
_xj_walk_side = None    # 上次寻路点击的链接侧 "a"/"b"（None=尚未点过；下次点另一侧）
_xj_flip_count = 0      # 本次导航的翻侧点击次数（上限 XIANXINGJING_FLIP_MAX）
_xj_veto_click_at = 0.0 # 地图门否决后重点寻路链接时间（冷却）
_xj_dialog_clicked_at = 0.0  # 白龙马对话框屏幕中间连点时间（冷却防连点）
_xj_diag_at = 0.0            # 宽限内「对话框在场但文案不匹配」诊断日志时间
                             # （每次宽限最多一条，2026-11-10 临时诊断）
_xj_wrong_dialog_polls = 0   # 用镜后宽限内「标准对话框在场但非白龙马文案」
                             # 连续轮询数（达确认轮数即判本处失败）
_xj_spot_failed = False      # 本处已证伪（错误对话框已点屏关闭）：对话框
                             # 消失后立即转另一侧，不等宽限到期（2026-11-28）
_xj_wrong_dialog_clicked_at = 0.0  # 错误对话框点屏关闭时间（关闭动画等待用）
_xj_spot_pos = None          # 用镜时的站定位置（错误对话框点屏前的站定基准，
                             # 规则 13：行走中点屏会取消寻路）
_xj_wrong_dialog_pos = None  # 错误对话框帧的上次位置读取（连续两帧位置不变
                             # = 站定；比对照 WalkGuard 的坐标复核口径）
_xj_dismissed_at = 0.0       # 对话框关闭时间（此后窗口内找模板点击）
_xj_tpl_best = (0.0, (0, 0)) # 找模板窗口内的最高匹配分与位置（失败日志诊断）
XIANXINGJING_XJ_CLICK_GUARD = 2.5  # 白龙马对话框点击前检查「屏幕中间最近一次
                                   # 点击」的间隔：剧情兜底刚点过（文案尚未
                                   # OCR 出的过渡帧命中）时不再补点——对话框
                                   # 一次即关，第二次点击落到世界让人物走动
                                   # （2026-11-11 14:11 实测）
XIANXINGJING_RESIDUAL_CLICK = 2.0  # 模板未现但对话框仍在场时继续点屏推进的
                                   # 间隔（秒）：点屏可能落在开场动画上被吞，
                                   # 对话框仍在场、按钮被文字遮挡无法匹配；
                                   # 一次点击即关闭（用户 2026-11-11 确认），
                                   # 关掉后本分支自然不再触发
XIANXINGJING_WRONG_DIALOG_POLLS = 2  # 用镜后「标准对话框在场但非白龙马文案」
                                     # 的连续帧确认数：单帧 OCR 截断/过渡帧
                                     # 可能把真白龙马页误判成剧情页（同手动
                                     # 寻路腿 2026-11-24 的 2 帧确认）
# ---- 白龙马任务按钮点击失败 → 替换任务（用户 2026-10-17 决策）：
# 关闭遮挡文字的点地点击会让人物走动，走远后点任务按钮无效（模板
# 可见但点击不生效）；或模板始终被遮挡不出现。原「点寻路链接走回
# 本处重点模板」恢复链已删除——使用显形镜后命中文案（白龙马对话框
# 出现）但模板未命中/点击未生效，一律按失败处理：置替换标记并抛
# ReplaceTaskError（run_loop 走领取分支重新领取替换任务）。
# 对话框已出现（命中文案）后同样不再走 A→B 回退：本处找不到任务
# 按钮即任务无法继续，直接替换（用户 2026-10-21 决策）。 ----
XIANXINGJING_BTN_WAIT = 5.0        # 点模板后等对话出现的判定窗（秒）
XIANXINGJING_BTN_MISS_MAX = 6      # 对话框关闭后连续无模板轮询数（约 6s）→ 失败替换
XIANXINGJING_BTN_THRESHOLD = 0.8   # 白龙马任务按钮模板匹配阈值（与原默认一致）
# 白龙马任务按钮误点对话框（用户 2026-10-30）：候选点错会弹出阻塞
# 对话框，须关闭后才能点下一候选——否则点击落在对话框上、模板点击
# 永不生效（全部候选"失败"误替换）。文案均为游戏内原文。
XJ_GZC_DIALOG_TEXT = "少侠耳聪目慧，何不去孤竹城听听佛法"
XJ_GZC_OPTION = "我是路过"
XJ_YIXIANG_DIALOG_TEXT = "不知何时矗立于此，其内异象迭生，诡谲难测"
XJ_YIXIANG_OPTION = "离开"
# 误点对话框表：(对话框文案, 关闭选项, 日志标签)——选项为 None 时
# 对话框无选项、点屏幕中间关闭；有选项的须点选项关闭（用户 2026-10-30
# 追加：冰刃/喜忧/红孩儿无选项点屏幕中间，无本买卖点「偶然路过」）
XJ_BLOCK_DIALOGS = (
    (XJ_GZC_DIALOG_TEXT, XJ_GZC_OPTION, "孤竹城佛法"),
    (XJ_YIXIANG_DIALOG_TEXT, XJ_YIXIANG_OPTION, "异象迭生"),
    ("妄想拆散我与我浑家之人，且问过我手中冰刃再说", None, "冰刃"),
    ("这是喜还是忧，我也说不准了", None, "喜忧"),
    ("我是红孩儿，不是哪吒", None, "红孩儿"),
    ("我爹是平天大圣牛魔王，我不坑爹", None, "红孩儿"),
    ("唐僧肉唐僧肉", None, "金角大王"),
    (XJ_WUBEN_DIALOG_TEXT, XJ_WUBEN_OPTION, "无本买卖"),
)
XJ_BLOCK_CLOSE_WAIT = 1.5   # 误点对话框选项点击后的关闭等待（秒）：关闭动画期
                            # 不点下一候选（点击会被对话框吞掉）
_xj_btn_clicked_at = 0.0    # 模板点击时间（判定窗起点）
_xj_btn_missing = 0         # 对话框关闭后连续无模板轮询数
_xj_btn_candidates = []     # 当前对话框的模板候选（同屏多处相似图案，逐一尝试）
_xj_btn_idx = 0             # 当前已点击的候选序号
_xj_btn_from_dialog = False  # 候选来自「对话框在场先找模板」（用户 2026-12-14）：
                             # 对话框文字可能遮挡真按钮致只命中假按钮——全部
                             # 点完仍未触发对话时回模板窗口按当前帧重扫一次
_xj_need_replace = False    # 按钮失败：请求重新领取替换任务（run_loop 轮次开始消费）
_xj_block_clicked_at = 0.0  # 误点对话框选项点击时间（关闭等待/防连点）
# ---- extras 链帧复用（性能审计 A：违反规则 1「每轮询只截一帧」）----
# follow 每轮询调 extras 链一次，链内各处理器原各自截窗（显形镜模板窗
# ~170ms、phase0 位置 OCR ~150-200ms，均 2Hz）——同轮询共享一帧。
# 键为 items 对象 id：同轮询链内 items 为同一对象；帧全等复用
# （_frames_equal）时 items 对象也复用，缓存帧即上一轮询帧（像素相同，
# 复用正确）。位置读取结果同样按帧缓存（None 也缓存）。
_xjf_key = None        # 缓存键：id(items)
_xjf_rgb = None        # RGB np 帧（位置 OCR 用，规则 2：OCR 保持 RGB）
_xjf_bgr = None        # BGR np 帧（模板匹配用）
_POS_UNSET = ("", -1, -1)  # 位置缓存未读哨兵（形状与真实位置一致，类型检查友好）
_xjf_pos = _POS_UNSET  # 位置读取缓存（_POS_UNSET = 本帧未读）


def _xj_frame(win, items):
    """获取当前轮询的共享帧（extras 链内同帧复用），返回 (rgb, bgr)。

    截图失败返回 (None, None)。键不匹配（新一轮询）时重新截帧。
    """
    global _xjf_key, _xjf_rgb, _xjf_bgr
    key = id(items)
    if _xjf_key != key:
        img = win.capture(force_activate=False)
        if img is None:
            _xjf_key = key
            _xjf_rgb = None
            _xjf_bgr = None
            return None, None
        rgb = np.asarray(img)[:, :, :3]
        _xjf_key = key
        _xjf_rgb = rgb
        _xjf_bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    return _xjf_rgb, _xjf_bgr


def _xj_pos(win, items):
    """当前轮询共享帧上的位置读取（结果按帧缓存，防重复截窗 OCR）。"""
    global _xjf_pos
    if _xjf_key == id(items) and _xjf_pos is not _POS_UNSET:
        return _xjf_pos
    rgb, _ = _xj_frame(win, items)  # 确保本帧已截（键刷新）
    if rgb is None:
        _xjf_pos = None
    else:
        _xjf_pos = game_map.read_map_position(win, img=rgb)
    return _xjf_pos


def _xj_same_pos(a, b):
    """两个位置是否同一地图且坐标差在站定容差内（None/跨图 = 不同）。"""
    if a is None or b is None:
        return False
    return a[0] == b[0] \
        and abs(a[1] - b[1]) <= XIANXINGJING_STABLE_TOL \
        and abs(a[2] - b[2]) <= XIANXINGJING_STABLE_TOL


def _reset_xianxingjing_state(keep_progress=False):
    """显形镜状态机复位。

    keep_progress=True（阶段关键词瞬时消失的安全复位）：只清瞬时状态，
    保留 A/B 配额、侧别、寻路起点与配额卡死计时。follow 轮次重启（任务
    瞬时消失确认）期间关键词可能连续两轮读不到，旧实现全量复位会把
    状态机退回「第 1/2 处」重新用 A 侧——2026-11-11 13:21:26 实测在
    已验证错误的位置又用了一次镜。新任务领取仍走全量复位（调用方
    不传参）。
    """
    global _xj_phase, _xj_stable, _xj_anchor, _xj_last_pos, _xj_use_count, \
        _xj_grace_start, _xj_warned, _xj_missing, _xj_need_move, _xj_walk_from, \
        _xj_move_stuck, _xj_walk_side, _xj_flip_count, _xj_veto_click_at, \
        _xj_dialog_clicked_at, _xj_dismissed_at, _xj_tpl_best, \
        _xj_quota_exhausted_at, _xj_diag_at, _xj_wrong_dialog_polls, \
        _xj_spot_failed, _xj_wrong_dialog_clicked_at, _xj_spot_pos, \
        _xj_wrong_dialog_pos
    global _xj_btn_clicked_at, _xj_btn_missing, _xj_btn_candidates, _xj_btn_idx, \
        _xj_btn_from_dialog, _xj_need_replace, _xj_block_clicked_at
    _xj_phase = 0
    _xj_stable = 0
    _xj_anchor = None
    _xj_last_pos = None
    _xj_grace_start = 0.0
    _xj_missing = 0
    _xj_move_stuck = 0
    _xj_dialog_clicked_at = 0.0
    _xj_dismissed_at = 0.0
    _xj_tpl_best = (0.0, (0, 0))
    _xj_diag_at = 0.0
    _xj_wrong_dialog_polls = 0
    _xj_spot_failed = False
    _xj_wrong_dialog_clicked_at = 0.0
    _xj_spot_pos = None
    _xj_wrong_dialog_pos = None
    _xj_btn_clicked_at = 0.0
    _xj_btn_missing = 0
    _xj_btn_candidates = []
    _xj_btn_idx = 0
    _xj_btn_from_dialog = False
    _xj_need_replace = False
    _xj_block_clicked_at = 0.0
    _xj_veto_click_at = 0.0
    if not keep_progress:
        _xj_use_count = 0
        _xj_walk_side = None
        _xj_need_move = False
        _xj_walk_from = None
        _xj_flip_count = 0
        _xj_warned = False
        _xj_quota_exhausted_at = 0.0

# ---- 领取前队伍检查（检查队伍开关开启时；队伍固定 5 人） ----
TEAM_CHECK_RETRY_INTERVAL = 10  # 缺人且无申请人可补时的重查间隔（秒）
TEAM_RECOG_RETRY_INTERVAL = 3   # 成员识别失败（OCR 噪声）时的重试间隔（秒）：
                                # 识别失败≠人数不足，等满 10s 纯属空转
SHOUT_MIN_INTERVAL = 30         # 缺人自动喊话最短间隔（秒，防刷屏）
# 喊话内容来自五倍设置（默认「百次五倍来人，效率队」，可在面板修改
# 保存，见 core.settings.load_wubei_shout_text；游戏聊天拦截连续加号，
# 内容不得带 +）
_shout_text = ""                # 本轮喊话内容（开关开启时=设置内容；关=空不喊话）
_team_flow = TeamFlow(
    prefix="[五倍]", min_members=5,
    auto_rejoin=load_wubei_auto_rejoin, shout_text=lambda: _shout_text,
    check_retry_interval=TEAM_CHECK_RETRY_INTERVAL,
    recog_retry_interval=TEAM_RECOG_RETRY_INTERVAL,
    shout_min_interval=SHOUT_MIN_INTERVAL,
    # 暂离超时自动请离（五倍设置开关 + 分钟数，默认开/5 分钟，与修罗同款）：
    # 队伍检查时传入 team.check_team_min；关闭时只停请离，组号暂离
    # 队员归队 pass 仍照常执行
    kick_overdue=load_wubei_auto_kick_away,
    kick_timeout=lambda: load_wubei_kick_away_minutes() * 60)

# ---- 返程（任务储物格 → 五倍回城符右键 → 回宝象国；共享实现在
#      workflows/return_flow.py，仅道具模板/目标地图不同） ----
WUBEI_RETURN_ICON = "wubei_huichengfu.png"        # 五倍回城符模板
_return_flow = return_flow.ReturnFlow(
    prefix="[五倍]", item_icon=WUBEI_RETURN_ICON,
    item_label="五倍回城符", target_label="宝象国",
    success_info="已返回宝象国",
    open_box=lambda win: _open_task_box(win),
    open_box_retries=3, read_position=True, pos_poll_interval=1.0,
    close_optimized=False, close_failure_detail=True,
    bag_closed_label="回城符")

# ---- 自动巫医（用户流程：领取后每 N 轮一次，无条件医治——血蓝正常
#      也照常巫医，与修罗一致；对话框处理复用战斗线程逻辑） ----
WUYI_NPC_ICON = "wubei_baoxiangguowuyi.png"  # 巫医 NPC（点击打开医治对话框，用户提供素材）
WUYI_SPOT = (93, 122)                        # 巫医 NPC 位置（用户实测）
WUYI_MAP_POS = (517, 418)                    # 小地图上巫医位置的点击点（窗口相对坐标，用户实测）
WUYI_NEAR_TOLERANCE = 3                     # 巫医附近的判定容差（对齐修罗：小距离移动，
                                             # 宽松容差会漏判偏移）
WUYI_ARRIVE_TIMEOUT = 12                     # 走到巫医坐标附近的超时（领取点 86,86 距巫医
                                             # 93,122 约 37 单位——修罗 18 单位走位 2~3s
                                             # 配 8s，五倍路程约翻倍放宽到 12s；单次尝试，
                                             # 超时即本次取消、下次轮到再试，不阻塞主流程）
WUYI_NPC_TIMEOUT = 3                         # 到达后识别巫医 NPC 模板的窗口：3s 内未识别到
                                             # 即本次取消（对齐修罗）
WUYI_HANDLE_TIMEOUT = 12                     # 点击 NPC 后等待战斗线程处理对话框的超时
                                             # （对齐修罗 2026-11-04 放宽：相位最差轮次整链
                                             # 恰好顶满 8s 零余量；超时后自行点击选项兜底，
                                             # 见 _run_wuyi_chain）

_claim_task_filter_on = None    # 开小地图时读到的「任务」筛选勾选状态：
                                # True=勾选（到达可能自动弹领取对话框）、
                                # False=未勾选（跳过自动对话框检查）、
                                # None=未识别（仍做门控检查，成本极低）
_claim_map_kept_open = False    # 小地图走位后领取对话框已自动弹出（模态）：
                                # 关地图点击会被对话框拦住，故保留地图直接
                                # 处理对话框；选项点掉后由 _claim_task 补关
_claim_arrive_dialog_frame = None  # 到达检查（_arrival_claim_dialog_up）已确认
                                # 的自动对话框帧 (items, img_np)：run_loop
                                # 检查后交给 _claim_task 复用点领取选项
                                # （免重截+重 OCR ~0.3-0.6s），用后即弃
_arrive_by_walk = False         # 本轮到达领取点是否经小地图走位（_walk_to_claim_spot
                                # 走位路径返回时置位）：入口点击按坐标门控三规则
                                # 分流——走位到达只在落点 (94,84)±2 点 lingqu
                                # （规则 1）；站着到达（决策帧/宽限窗路径）
                                # (86,86)±15 内可见即可点（规则 2）
_kuimulang_on = True            # 领取奎木狼任务开关（run_loop 启动时读取；跟随期
                                # 替换检查用，免每轮询读 KeyValue——关闭时追踪
                                # 文案含奎木狼即重新领取替换）
_last_replace_at = 0.0          # 上次替换领取成功时刻（0=无连续替换链）：连续多次
                                # 重领须距上次替换满 REPLACE_INTERVAL 秒（首次替换
                                # 立即执行；普通领取成功重置）
_fight_via_kanda = False        # 本轮战斗是否由「看打！」进入（决定战后是否返程）
_battle_failed_reason = None    # 战斗失败原因（None=未失败；"task"=战后任务仍在
                                # 追踪；"dead"=战后落轮回司）：follow 的
                                # battle_end_handler 置位、主循环消费（用户
                                # 2026-11-14：五倍不取消任务，直接重新领取替换）
_battle_failed_reclaim = False  # 战斗失败待重领：强制走领取/替换分支（旧任务
                                # 仍在追踪，不能按续跑继续跟踪）。**保持到
                                # 真正领取成功**才清除（2026-11-26 实机：
                                # 回城后首次领取被「队伍人数不足」打断，标记
                                # 被消费 → 下一轮按「已有任务」续跑把过期失败
                                # 任务又打了一轮，人补齐后也不重领）
_rejoin_deferred = False        # 队员归队推迟：战斗失败恢复后队长尚未到宝象国
                                # 前，队伍检查不替暂离队员归队（2026-11-26
                                # 用户实机：在轮回司归队会把队员传到轮回司，
                                # 队长再回宝象国，队员还得二次归队）。走位到
                                # 领取点（已在宝象国）后清除
_manual_reclaim_pending = False  # 手动寻路无法推进（暗雷/锁妖网或回合失败）：
                                # 下一轮强制走领取/替换分支，防每轮手动回合空转
_battle_recovery_pending = False  # 战斗失败恢复未完成（回宝象国失败）：下一轮
                                # 先重试恢复，不得回到任务跟踪（旧任务仍在
                                # 追踪，继续跟踪会反复打同一任务）
_team_checked = False           # 队伍检查已通过（首次领取成功后置位）：
                                # 任务中不再主动开面板检查队伍，直到领取
                                # 被拒（前途凶险）才重入监控补人循环
_task_gone_last_round = False   # 上一轮任务消失已确认（follow_task 完成判据）：
                                # 下一轮开始必然无任务，跳过 has_task 检查
                                # （区域 OCR ~0.9s）；仅进程首轮/上轮跟踪失败
                                # 未确认时才检查（续跑场景）
_returned_last_round = False    # 上一轮返程成功（回城符已使用、落点必在宝象国）：
                                # 下轮走位可信任按钮直达信号免位置 OCR（对齐修罗）
_replace_fail_streak = 0        # 替换任务连续失败次数：领取失败或领取后任务
                                # 签名未变化（替换未生效）计数，≥3 终止任务
                                # （防旧任务在面板致校验假成功 → 无限替换循环）
REPLACE_FAIL_LIMIT = 3          # 替换任务连续失败上限

# ---- 战斗（战斗操作由 battle.watch_loop 线程负责） ----
def _wait_battle_end(win, timeout=60):
    """等待战斗结束（共享实现在 workflows/return_flow.py）。"""
    return return_flow.wait_battle_end(win, timeout)


def _near_claim_spot(pos, tolerance):
    """领取点附近判定（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.near_claim_spot(pos, BAOXIANGGUO, CLAIM_SPOT, tolerance)


def _in_claim_map(pos):
    """领取地图门控（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.in_claim_map(pos, BAOXIANGGUO)


def _near_walk_target_spot(pos):
    """小地图坐标化寻路 (94,84) 的实际落点盒判定（用户实测）。

    仅判「坐标在读落点盒内」——盒内≠已停：走位途中必然穿过盒子
    （坐标文本提前读入盒内值），点击前须由调用方叠加位置稳定判定
    （连续两轮询坐标不变），见 _wait_claim_entry 走位完成判定。
    位置读不到不判到达。
    """
    return game_map.is_at_position(pos, BAOXIANGGUO,
                                   WALK_TARGET_SPOT[0], WALK_TARGET_SPOT[1],
                                   WALK_ARRIVE_TOLERANCE)


def _near_wuyi_spot(pos):
    """判断位置是否在宝象国巫医 NPC (93,122) 附近（严格容差，对齐修罗）。

    小距离移动场景：附近定义必须严格，宽松容差会漏判偏移。
    """
    return game_map.is_at_position(pos, BAOXIANGGUO,
                                   WUYI_SPOT[0], WUYI_SPOT[1],
                                   WUYI_NEAR_TOLERANCE)


def _run_wuyi_chain(win, hover_before_click=False, report_condition=False,
                    click_option_self=False):
    """自动巫医主链路（自动流程与验证共用）：前往宝象国巫医 NPC 医治。

    1. 巫医条件（与修罗一致）：自动巫医按间隔设置无条件执行，血蓝
       正常也照常巫医——不以血蓝为门槛；
       report_condition=True（验证模式）时检查召唤兽红条/蓝条并仅
       报告（不影响执行，只读检查不触发右键回满）
    2. 位置检查：是否在宝象国 (93,122) 附近（严格容差 ±11）
    3. 不在 → 打开小地图点击 (517,418) 寻路 → 等待走到坐标附近
       （位置 ±11 / NPC 模板可见 / 位置由可读变缺失均算到达，超时
       12s 即取消）→ 到达后 3s 窗口识别 NPC 模板（未识别到即本次
       取消，下次轮到再试）
    4. 点击巫医 NPC（wubei_baoxiangguowuyi.png）打开医治对话框。
       对话框处理复用战斗线程：battle.watch_loop 的巫医判定与任务
       模式无关（文案/选项通用），五倍任务进程同样生效；点击后设置
       battle.wuyi_expected_at 通知战斗线程切入 2s 高频检查（10s
       空闲节奏相位不巧会错过 8s 等待上限，被迫兜底自点——修罗
       2026-10-29 日志教训）。真实流程轮询 battle.last_wuyi_option_at
       检测战斗线程已点击（battle.py 已有完整逻辑——选项位置固定走
       绿字校验缓存直点），点击后随机 1~1.2s 即返回继续寻路，**不等待
       对话框关闭**（医治动画 ~2s 不阻塞寻路，用户 2026-11-04 确认；
       旧 OCR 轮询在弹窗短命时整轮漏检——13:14 实测点击后立即关闭、
       轮询相位错过全部 8s 窗口）；
       click_option_self=True（验证模式）：主进程没有战斗线程，验证
       自行点击医治选项（复用 battle.find_wuyi_option，与战斗线程
       行为等效——不宜把常驻 battle 线程拉进主进程，避免与后续任务
       的战斗线程抢点击）；
       hover_before_click=True 时 NPC 点击前先移动鼠标定位（无延时，验证时序与真实流程一致）

    到达/点击的最终真信号是对话框出现：坐标 OCR 不可靠（修罗实测
    走完站在 NPC 旁位置显示缺失，坐标判定卡死到达循环），NPC 模板
    远距离也会命中。单次尝试：找不到 NPC/对话框未出现即本次取消，
    下次轮到再试——失败不阻塞五倍主流程。返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过自动巫医"
    # 血蓝报告（仅验证模式）：只读检查，不影响执行
    if report_condition:
        low = status_bars.beast_below_threshold(win)
        log(f"[五倍][巫医] 召唤兽血蓝{'低于阈值' if low else '正常'}（仅报告，不影响执行）", "SYS")
    # 位置检查（严格容差：小距离移动宽松容差会漏判偏移；坐标
    # 读不到按不在处理——走去巫医无害）
    pos = game_map.read_map_position(win)
    if pos is None:
        pos = game_map.read_position_with_recovery(win)
    need_walk = not _near_wuyi_spot(pos)
    # 走位（需要时）：小地图点击巫医位置，等待走到坐标附近
    # （位置 ±11 或 NPC 模板可见均算到达——坐标 OCR 不可靠时
    # 模板兜底，修罗原实现教训）
    if need_walk:
        walked = False
        # 坐标化寻路（2026-11-21 起统一路径，2026-11-30 固化：原开关
        # 回滚分支已移除）。trusted（2026-11-25 用户指定）：巫医是固定
        # NPC 坐标、到达判据宽松（坐标 ±11 或 NPC 模板可见），有标定免
        # 采样瞄准直接点（点击前单次悬停校验防面板几何漂移，封顶 ~1.05s）；
        # 无标定/越界/采样失败回退下方固定像素点击（悬停不可用时不跳过巫医）
        ok, info, _pt = map_nav.start_navigation(
            win, BAOXIANGGUO, WUYI_SPOT[0], WUYI_SPOT[1],
            log_fn=lambda m: log(f"[五倍][巫医][坐标] {m}", "INFO"),
            trusted=True)
        if ok:
            log(f"[五倍][巫医] 已按坐标 {WUYI_SPOT} 点击宝象国地图点，"
                f"自动寻路中", "SYS")
            time.sleep(1.0)
            game_map.close_maps(win)
            walked = True
        else:
            log(f"[五倍][巫医] 坐标直点失败（{info}），回退固定像素点击",
                "WARN")
        if not walked:
            ok, info = game_map.open_mini_map(win)
            if not ok:
                return False, info
            # 任务筛选取消勾选（用户 2026-11-21）：仅名望需要勾选任务
            # 筛选；巫医点是普通地形点，避免黄色任务名与点击点重叠误触。
            game_map.uncheck_minimap_task_filter(win)
            human_click(win, WUYI_MAP_POS[0], WUYI_MAP_POS[1])
            log(f"[五倍][巫医] 已点击小地图巫医位置 {WUYI_MAP_POS}，自动寻路中",
                "SYS")
            time.sleep(1.0)
            game_map.close_maps(win)
        deadline = time.time() + WUYI_ARRIVE_TIMEOUT
        arrived = False
        pos_seen = False
        while time.time() < deadline:
            if is_in_battle(win):
                time.sleep(2.0)
                continue
            if game_map.find_template(win, WUYI_NPC_ICON) is not None:
                arrived = True
                break
            pos2 = game_map.read_map_position(win)
            if _near_wuyi_spot(pos2):
                arrived = True
                break
            if pos2 is not None:
                pos_seen = True  # 位置可读说明仍在路上
            elif pos_seen:
                # 位置由可读变为缺失：走到巫医旁位置显示会消失
                # （修罗实测站在 NPC 旁坐标判定卡死到达循环的根因），
                # 视为已到达，转入 3s 识别窗口——识别不到快速失败
                arrived = True
                break
            time.sleep(2.0)
        if not arrived:
            return False, "走到巫医坐标附近超时（本次取消）"
    # 到达后 3s 窗口识别 NPC 模板（0.5s 轮询覆盖待机动画波动相位）；
    # 未识别到即本次取消（对齐修罗：3s 含识别，最长 3s）
    pt = None
    deadline = time.time() + WUYI_NPC_TIMEOUT
    while time.time() < deadline:
        if is_in_battle(win):
            time.sleep(2.0)
            continue
        pt = game_map.find_template(win, WUYI_NPC_ICON)
        if pt is not None:
            break
        time.sleep(0.5)
    if pt is None:
        return False, f"到达后 {WUYI_NPC_TIMEOUT}s 内未识别到巫医 NPC（本次取消）"
    if hover_before_click:
        human_move(win.rect.left + pt[0], win.rect.top + pt[1])
        log(f"[五倍][验证] 已移动鼠标到巫医 NPC ({pt[0]}, {pt[1]})，"
            f"已定位到（验证时序与真实流程一致）", "SYS")
    human_click(win, pt[0], pt[1])
    # 通知战斗线程：巫医对话框即将出现，切入 2s 高频检查（10s 空闲
    # 节奏相位不巧时会错过 8s 等待上限，被迫兜底自点——修罗 2026-10-29
    # 日志教训）
    npc_click_ts = time.time()
    battle.wuyi_expected_at = npc_click_ts
    log(f"[五倍][巫医] 已点击巫医 NPC ({pt[0]}, {pt[1]})，等待医治对话框处理", "SYS")
    deadline = time.time() + WUYI_HANDLE_TIMEOUT
    if click_option_self:
        # 验证模式：主进程无战斗线程——OCR 检测对话框并自行点击，
        # 等待对话框关闭确认整链（与真实环境行为等效）
        appeared = False
        option_clicked = False
        last_items = None   # 对话框打开期间的最近 OCR（超时自行点击兜底用）
        last_img_np = None
        last_text = None    # 命中文案（分键缓存用，见 battle.record_wuyi_option_pos）
        while time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.5)
                continue
            items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
            # 与 battle.py 的巫医判定同款调用（内部模糊匹配，无需预规范化）
            matched_text = next((t for t in WUYI_DIALOG_TEXTS
                                 if _dialog_text_present(items, t)), None)
            if matched_text is not None:
                appeared = True
                last_items, last_img_np, last_text = items, img_np, matched_text
                if not option_clicked:
                    pt_opt = find_wuyi_option(items, img_np)
                    if pt_opt is not None:
                        human_click(win, pt_opt[0], pt_opt[1])
                        log(f"[五倍][验证] 已点击「全部医治和修复」"
                            f"@ ({pt_opt[0]}, {pt_opt[1]})", "SYS")
                        battle.record_wuyi_option_pos(pt_opt, matched_text)  # 组号队员 pass 直点复用
                        move_away(win)  # 悬停会让选项变色，干扰绿字判定
                        option_clicked = True
                time.sleep(1.0)
                continue
            if appeared:
                log("[五倍][巫医] 医治对话框已处理完毕", "SYS")
                return True, "自动巫医完成"
            time.sleep(0.5)
        if appeared and not option_clicked and last_items is not None:
            pt_opt = find_wuyi_option(last_items, last_img_np)
            if pt_opt is not None:
                human_click(win, pt_opt[0], pt_opt[1])
                log(f"[五倍][验证] 等待超时，自行点击「全部医治和修复」"
                    f"@ ({pt_opt[0]}, {pt_opt[1]})", "WARN")
                battle.record_wuyi_option_pos(pt_opt, last_text)  # 组号队员 pass 直点复用
                move_away(win)  # 悬停会让选项变色，干扰绿字判定
                time.sleep(1.0)  # 等待点击生效
                return True, "医治对话框超时未关闭，已自行点击选项"
        return (True, "医治对话框已出现（继续处理）") if appeared \
            else (False, "点击巫医后未出现医治对话框（本次取消）")
    # 真实流程：战斗线程在预期窗口内 2s 高频检查并点击选项。轮询点击
    # 时间戳（内存读，零截图零 OCR）——战斗线程点击后随机 1~1.2s 让
    # 点击生效即返回，不等待对话框关闭（医治动画 ~2s 不阻塞寻路，
    # 用户 2026-11-04 确认「点击全部医治后立即寻路」）
    while time.time() < deadline:
        if battle.last_wuyi_option_at >= npc_click_ts:
            time.sleep(random.uniform(1.0, 1.2))
            return True, "自动巫医完成"
        time.sleep(0.5)
    # 超时：战斗线程未点击——OCR 判定对话框是否出现（最多 2 次，1s 间隔）
    items = None
    matched_text = None
    for _ in range(2):
        img = win.capture(force_activate=False)
        if img is not None:
            items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
            matched_text = next((t for t in WUYI_DIALOG_TEXTS
                                 if _dialog_text_present(items, t)), None)
            if matched_text is not None:
                break
        time.sleep(1.0)
    if matched_text is None:
        # 对话框未出现（距离不够）：本次取消，下次轮到再试
        return False, "点击巫医后未出现医治对话框（本次取消）"
    # 对话框在场但战斗线程没点上：兜底自行点击——优先绿字校验过的
    # 本弹窗分键缓存直点（不同弹窗选项位置不同，见 battle._wuyi_cached_pt）
    pt_opt = battle._wuyi_cached_pt(img_np, matched_text)
    if pt_opt is None and items:
        pt_opt = find_wuyi_option(items, img_np)
    if pt_opt is None:
        return True, "医治对话框已出现（战斗线程将继续处理）"
    human_click(win, pt_opt[0], pt_opt[1])
    log(f"[五倍][巫医] 等待超时，自行点击「全部医治和修复」"
        f"@ ({pt_opt[0]}, {pt_opt[1]})", "WARN")
    battle.record_wuyi_option_pos(pt_opt, matched_text)  # 组号队员 pass 直点复用 + 分键缓存
    move_away(win)  # 悬停会让选项变色，干扰绿字判定
    time.sleep(random.uniform(1.0, 1.2))
    return True, "医治对话框超时未关闭，已自行点击选项"


def _auto_wuyi(win):
    """自动巫医（用户流程，通用设置开关+间隔门控）：每 N 轮领取后
    无条件前往巫医医治（血蓝正常也照常，与修罗一致，见 _run_wuyi_chain）。

    组号模式：队长医治成功后遍历队员 Tab 点击其自动弹出的巫医
    对话框（队员不点 NPC、不检查血蓝、不重点任务追踪）。
    """
    ok, info = _run_wuyi_chain(win)
    if ok and tab_group.active():
        tab_group.member_wuyi_pass(win)
    return ok, info


def verify_wuyi_flow(win):
    """验证自动巫医流程（高级设置-验证按钮，主进程调用）。

    与 _auto_wuyi 同一链路，区别：血蓝状态检查并仅报告（不影响执行），
    NPC 点击前先移动鼠标定位（无延时），并自行点击医治选项
    （主进程没有战斗线程——真实环境中该点击由任务进程的战斗线程
    完成，二者行为等效）。返回 (是否成功, 描述)。
    """
    return _run_wuyi_chain(win, hover_before_click=True, report_condition=True,
                           click_option_self=True)


def verify_repair_flow(win):
    """验证自动修理流程（诊断-验证修理，主进程调用，不改变任务状态）。"""
    return repair.verify_repair_flow(win, prefix="五倍")


def verify_tab_repair_flow(win):
    """验证组号修理（诊断-验证组号修理，主进程调用，不改变任务状态）。"""
    return repair.verify_tab_repair_flow(win, TASK_MODE, prefix="五倍")


def verify_xj_flow(win):
    """高级设置-测试白龙马模板按钮：按任务流程实际点击候选模板。

    与任务流程同算法同阈值找全部候选 → 逐一真实点击（判定窗检测
    开打对话=正确候选即停止；误点阻塞对话框按 XJ_BLOCK_DIALOGS
    点选项/屏幕中间关闭后继续下一候选）。真实点击、会打开/关闭
    游戏对话框；开打对话出现后停留不点击开打选项（点击即进入
    战斗），由用户确认后手动关闭。返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，请退出战斗后再测试"
    img = win.capture(force_activate=False)
    if img is None:
        log("[五倍][验证] 测试白龙马模板: 截图失败", "WARN")
        return False, "截图失败"
    frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    pts = game_map.match_frame_all(frame, XIANXINGJING_TASK_ICON,
                                   threshold=XIANXINGJING_BTN_THRESHOLD)
    if not pts:
        score, (bx, by) = game_map.best_match_np(frame, XIANXINGJING_TASK_ICON)
        log(f"[五倍][验证] 测试白龙马模板: 无命中（最高分 {score:.2f} "
            f"@({bx},{by})，阈值 {XIANXINGJING_BTN_THRESHOLD}）", "WARN")
        return True, (f"0 处候选命中（最高分 {score:.2f} < 阈值 "
                      f"{XIANXINGJING_BTN_THRESHOLD}）")
    log(f"[五倍][验证] 测试白龙马模板: 共 {len(pts)} 处候选，按任务顺序实际点击验证", "SYS")
    for i, (score, x, y) in enumerate(pts, 1):
        log(f"[五倍][验证] 候选{i}: 匹配度 {score:.2f} @({x},{y})", "SYS")
    for i, (score, x, y) in enumerate(pts, 1):
        human_click(win, x, y)
        move_away(win)
        log(f"[五倍][验证] 已点击候选 {i}/{len(pts)} @({x},{y})，等待对话判定", "SYS")
        # 判定窗（与任务流程同款常量）：开打对话=正确候选即停止；
        # 误点阻塞对话框=关闭后直接下一候选
        deadline = time.time() + XIANXINGJING_BTN_WAIT
        block_clicked_at = 0.0
        while time.time() < deadline:
            img2 = win.capture(force_activate=False)
            if img2 is None:
                time.sleep(0.5)
                continue
            items, img_np = game_map.ocr_regions(
                img2, (task_tracker.DIALOG_REGION,))
            if _xj_fight_dialog_open(items):
                log(f"[五倍][验证] 候选 {i} 正确：开打对话已打开"
                    f"（停留不点击开打选项，请手动关闭对话框）", "SYS")
                return True, f"候选 {i}/{len(pts)} 正确，开打对话已打开（请手动关闭对话框）"
            block = None
            for text, opt, label in XJ_BLOCK_DIALOGS:
                if _dialog_text_present(items, text):
                    block = (opt, label)
                    break
            if block is not None:
                opt, label = block
                if time.time() - block_clicked_at >= 1.0:  # 防连点冷却
                    if opt is None:
                        _click_screen_center(win, times=1, prefix="五倍")
                        log(f"[五倍][验证] 候选点中「{label}」对话框（无选项），"
                            f"已点屏幕中间关闭", "WARN")
                        block_clicked_at = time.time()
                    else:
                        pt2, _ = _find_xj_block_option(items, img_np, opt)
                        if pt2 is not None:
                            human_click(win, pt2[0], pt2[1])
                            log(f"[五倍][验证] 候选点中「{label}」对话框，"
                                f"已点击选项「{opt}」关闭", "WARN")
                            block_clicked_at = time.time()
                deadline = time.time() + XIANXINGJING_BTN_WAIT  # 顺延：处理阻塞对话框不超时
                time.sleep(0.5)
                continue
            if block_clicked_at:
                if time.time() - block_clicked_at < XJ_BLOCK_CLOSE_WAIT:
                    time.sleep(0.5)
                    continue  # 关闭动画期：等对话框消失
                break  # 已关闭：该候选已证伪，直接下一候选
            time.sleep(0.5)
        log(f"[五倍][验证] 候选 {i} 未触发开打对话，继续下一候选", "WARN")
    return False, f"{len(pts)} 处候选全部点击后未出现开打对话"


def _track_has_suoyaowang(items):
    """任务追踪文案是否要求使用任务栏的锁妖网捕捉。

    只认追踪面板区域行（x<PANEL_MAX_X）：对话框/故事文本提及锁妖网
    不触发（如 NPC 对话引导用网）；面板各行拼接后模糊匹配，
    抗跨行拆分与 OCR 个别字误读。
    """
    panel = [(norm_text(t), r, s) for t, r, s in items
             if r[0] < task_tracker.PANEL_MAX_X]
    return _dialog_text_present(panel, norm_text(SUOYAOWANG_TRACK_TEXT))


def _track_has_kuimulang(items):
    """任务追踪文案是否包含奎木狼关键词（只认追踪面板区域行，同锁妖网）。"""
    panel = [(norm_text(t), r, s) for t, r, s in items
             if r[0] < task_tracker.PANEL_MAX_X]
    return _dialog_text_present(panel, norm_text(KUIMULANG_TRACK_TEXT))


def _track_state(win):
    """一次截帧判定：任务是否存在 + 是否锁妖网/奎木狼任务。

    续跑路径原为两次 TRACK OCR（has_task ~0.9s + 锁妖网检查 ~0.9s），
    合并省一半（性能审计 B）。区域由标题条模板动态定位（读标题场景，
    最小宽度 430 校准），has_task_in 内部按 x<400 过滤，判定语义不变。
    面板不在场（标题条模板未命中）时按无任务返回——ocr_track_read 会
    回退静态区域，世界浮字/对话框可能误命中任务文案（2026-11-11 修罗
    侧实测）；面板门控**只作用于任务存在判定，不阻断领取**：面板缺席
    时按无任务走领取分支（用户 2026-11-11：领取被拒→补人→人数够了
    必须继续领取，不能被面板缺席阻塞流程）。截图失败同按无任务处理。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False, False, False
    if not task_tracker.panel_visible(img=img):
        return False, False, False
    items, img_np = task_tracker.ocr_track_read(img)
    exists = task_tracker.has_task_in(items, img_np, TASK_TITLE, TASK_FALLBACK_TEXTS)
    return (exists,
            _track_has_suoyaowang(items) if exists else False,
            _track_has_kuimulang(items) if exists else False)


def _claimed_task_replace_kind(win):
    """新领取任务是否为需替换类型（自动修理前的顺序门，用户 2026-11-23）。

    领取成功后、自动巫医之后、自动修理之前调用：新任务为锁妖网捕捉
    （或领取奎木狼开关关闭时的奎木狼任务）时应先回领取点重新领取替换，
    再执行修理——否则会先白跑洛阳城修理，跟随期才发现暗雷需要替换，
    再回宝象国重领，来回浪费一轮跨图行程。
    返回「锁妖网」/「奎木狼」/None。追踪面板读不到任务（过渡帧/面板
    关闭）按 None 处理，不阻塞修理；跟随期 pre_click/extras 仍会兜底
    检测并替换。
    """
    exists, suoyaowang, kuimulang = _track_state(win)
    if not exists:
        return None
    if suoyaowang:
        return "锁妖网"
    if kuimulang and not _kuimulang_on:
        return "奎木狼"
    return None


def _near_xiangmoshiwei_spot(pos):
    """降魔侍卫点击门控（规则 3）：宝象国 (86,78) ±容差内可见即可点。

    与按钮门独立判定、互不否定——交叉区内任一入口可见都可领取。
    位置读不到按通过处理（站在 NPC 旁位置显示会消失）。
    """
    return pos is None or game_map.is_at_position(pos, BAOXIANGGUO,
                                                  XIANGMOSHIWEI_SPOT[0],
                                                  XIANGMOSHIWEI_SPOT[1],
                                                  XIANGMOSHIWEI_TOLERANCE)


def _wait_claim_entry(win, timeout, arrive_by_walk=False,
                      allow_auto_dialog=False):
    """等待领取入口出现（按钮或降魔侍卫），返回 (pt, 来源, 位置) 或 (None, None, None)。

    点击按坐标门控三规则（用户 2026-10-29 定稿，替代静止确认——静止
    确认带来 ~2.5-4s 等待，坐标盒收紧后直接按盒点击）：
    1. 小地图走位到达（arrive_by_walk=True）：lingqu 只在走到落点
       (94,84)±WALK_ARRIVE_TOLERANCE 内点击——快到目的地，微位移也能
       点中；走位途中位置会提前读入盒内，收紧后提前量小，点击仍落
       在按钮上
    2. 站着到达（arrive_by_walk=False）：lingqu 在 (86,86)±15 内
       可见即可点；位置读不到按在领取点处理（站在 NPC 旁位置显示
       会消失，拒收会空等超时）
    3. 补充坐标（仅站着到达生效）：降魔侍卫 NPC 在 (86,78)±6 内
       可见也可点。走位到达不点 NPC——寻路途中会经过侍卫旁（实测
       日志 21:21 在 (82,84) 走位中误点侍卫），走到落点点 lingqu
       （用户 2026-10-29）
    4. 走位到达补一条驻足规则（2026-11-16 实机 18:32；2026-11-25
       修正：不再用任务筛选状态门控——2026-11-21 起领取点统一取消
       勾选）：寻路终点不一定是落点 (94,84)±5——点击点与黄字「降魔
       侍卫」重叠会走到 NPC 旁（≈86,86），市场人流挡路也会中途停在
       (86,82)（2026-11-25 20:40 验证领取实测停留 12s+，规则 1 永不
       命中）。驻足后（位置连续两轮相同，或 NPC 可见且位置显示消失
       连续两轮）按规则 2/3 放行——走位途中位置每轮都在变，不会提前
       点击。

    allow_auto_dialog：轮询内检测「走位到达自动弹出」的领取对话框
    （任务筛选勾选/未知时），对话框一出现即返回 (None, "自动对话框",
    None)，调用方补查该帧直接点领取选项——入口被模态对话框遮挡/
    坐标门控不通过时不再空等整个入口窗口（2026-11-16 实机 18:32
    空等 8s 教训）。门控模板 ~10ms，无对话框不付 OCR 成本。

    战斗中跳过等待；每轮询只截一帧，双模板批量匹配+位置 OCR 共用
    一帧（模板命中才读位置）。降魔侍卫模板受待机动画影响分数波动
    （实测 0.91~0.95 与低相位交替），1.5s 轮询重复采样覆盖波动相位。
    """
    deadline = time.time() + timeout
    polls = 0
    prev_pos = None      # 上一轮读到且模板命中的位置（驻足判定）
    pos_seen = False     # 本段等待中位置曾可读（NPC 旁位置显示会消失）
    unread_polls = 0     # 连续位置不可读轮数（模板命中轮）
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.5)
            continue
        if is_in_battle_frame(img):
            time.sleep(2.0)
            continue
        # 轮询内检测自动弹出的领取对话框（模态；任务筛选勾选/未知）：
        # 一出现即返回，调用方补查该帧直接点领取选项（用户 2026-11-16）
        if allow_auto_dialog and _claim_task_filter_on is not False \
                and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items_d, img_np_d = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            if _find_claim_option(items_d, img_np_d) is not None:
                return None, "自动对话框", None
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        found = game_map.match_frame_multi(frame, (LINGQU_ICON, XIANGMOSHIWEI_ICON))
        pos = None
        npc_hit = found[XIANGMOSHIWEI_ICON] is not None
        if found[LINGQU_ICON] is not None or npc_hit:
            # 模板命中才读位置（同帧复用，规则 1 决策点单帧三件套）
            pos = game_map.read_map_position(win, img=img)
            if pos is not None:
                pos_seen = True
                unread_polls = 0
            else:
                unread_polls += 1
            # 驻足判定：坐标连续两轮相同，或 NPC 可见且位置显示消失
            # 连续两轮（走到 NPC 旁位置显示会消失，巫医同款现象）
            stopped = (pos is not None and pos == prev_pos) \
                or (pos is None and npc_hit and unread_polls >= 2 and pos_seen)
            if pos is not None:
                prev_pos = pos
            # 规则 4：走位终点可能不在落点盒内（点击点压 NPC 名 → 走到
            # 侍卫旁 ≈86,86；市场人流挡路 → 中途停在 (86,82)），驻足后
            # 按站着规则放行。2026-11-25 修正：不再用任务筛选状态门控
            # ——2026-11-21 起领取点统一取消勾选，旧条件被永久禁用
            # （实机 20:40 验证领取卡在 (86,82)/(85,85)：入口模板命中但
            # 规则 1 的 (94,84)±5 永不命中）。驻足（位置连续两轮相同/
            # NPC 可见且位置消失两轮）才是真正的安全门：走位途中位置
            # 每轮都变，不会提前点击（2026-10-29 规则）
            walk_relaxed = arrive_by_walk
            if found[LINGQU_ICON] is not None:
                # 规则 1/2：走位到达只在落点 (94,84)±5 点；站着到达
                # (86,86)±15 内可见即可点
                allowed = _near_walk_target_spot(pos) if arrive_by_walk \
                    else (pos is None or _near_claim_spot(pos, CLAIM_NEAR_TOLERANCE))
                if not allowed and walk_relaxed and stopped:
                    allowed = pos is None or _near_claim_spot(
                        pos, CLAIM_NEAR_TOLERANCE)
                if allowed:
                    return found[LINGQU_ICON], "领取任务按钮", pos
            if npc_hit and _near_xiangmoshiwei_spot(pos) \
                    and (not arrive_by_walk or (walk_relaxed and stopped)):
                # 规则 3（站着到达；或规则 4：走位+任务筛选勾选且已驻足）：
                # 降魔侍卫补充坐标 (86,78)±6。普通走位到达不点 NPC——
                # 寻路途中会经过侍卫旁（实测日志 21:21 在 (82,84)
                # 走位中误点侍卫），走到落点点 lingqu（用户 2026-10-29）
                return found[XIANGMOSHIWEI_ICON], "降魔侍卫", pos
            if polls % 7 == 0:  # 约 10s 输出一次：命中但门控未通过
                log(f"[五倍] 入口模板命中但坐标门控未通过（位置: {pos or '不可读'}），继续等待", "INFO")
        polls += 1
        if polls % 7 == 0 and found[LINGQU_ICON] is None \
                and found[XIANGMOSHIWEI_ICON] is None:  # 约 10s 输出一次，避免等待期日志完全静默
            log("[五倍] 等待领取入口出现中...", "INFO")
        time.sleep(1.5)
    return None, None, None


def _find_claim_option(items, img_np):
    """查找领取绿色选项（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.find_claim_option(items, img_np, CLAIM_OPTION_NEEDLES)


def _click_claim_option(win, items, img_np, learn=True):
    """点击领取绿色选项（共享实现在 workflows/claim_flow.py）。

    learn=False：选项已点过/对话框过渡帧的识别补点只点不学（防止把
    相邻选项的坐标写进领取缓存；同修罗 2026-11-22 实机教训）。
    """
    return claim_flow.click_claim_option(
        win, items, img_np, needles=CLAIM_OPTION_NEEDLES,
        prefix="[五倍]", cache_key=f"option_{CLAIM_DIALOG_OPTION}",
        learn=learn)


def _find_decline_option(items, img_np):
    """在 OCR 结果中查找领取对话框的拒绝选项「事态严重，我等退散」。

    对话框点屏幕中间也会关闭（2026-11-09 用户确认，旧结论有误）；
    验证模式仍用拒绝选项关闭且不领取，不依赖点击位置。
    返回 (cx, cy, txt) 或 None。
    """
    needles = (re.sub(r"[^\w]", "", DECLINE_DIALOG_OPTION),  # 完整文案（单行渲染时）
               norm_text("退散"))                            # 尾部兜底
    for needle in needles:
        for txt, rect, score in items:
            if score >= 0.55 and needle in re.sub(r"[^\w]", "", txt) \
                    and rect[0] >= task_tracker.PANEL_MAX_X \
                    and task_tracker.is_green_text(img_np, rect):
                cx, cy = task_tracker.green_text_center(img_np, rect,
                                                        prefer_underline=False)
                return cx, cy, txt
    return None


def _close_dialog_without_claim(win, items, img_np):
    """验证模式关闭领取对话框且不领取：优先点拒绝选项「事态严重，我等
    退散」（点屏幕中间也可关闭，用户 2026-11-09 确认；点选项不依赖
    点击位置），拒绝选项未识别时兜底点屏幕中间。
    """
    found = _find_decline_option(items, img_np)
    if found is not None:
        cx, cy, txt = found
        human_click(win, cx, cy)
        log(f"[五倍][验证] 已点击拒绝选项「{txt}」关闭对话框（未领取）", "SYS")
        return
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    log("[五倍][验证] 已点击屏幕中间关闭对话框（未领取）", "SYS")


# 本次领取确认帧的对话框模板分（_claim_task 写入、run_loop 消费）：
# ≥ DIALOG_FRAME_THRESHOLD 说明收尾对话框已在确认帧内，可直接同帧取消；
# 每次 _claim_task 入口复位，避免失败轮次沿用上一轮分数。
_claim_confirm_dlg_score = None
# 本次替换领取经「收尾对话框」确认已受理、但任务签名未变化（游戏再次
# 发放同文案任务，如锁妖网）。run_loop 据此跳过「替换未生效」失败计数
# （2026-11-22 实机：同文案任务连续 3 轮被误判替换失败，终止五倍）。
_claim_same_task_ack = False
# 收尾对话框点屏取消的复检参数（2026-11-22）：单次盲点可能落在对话框
# 过渡帧上被吞掉，对话框滞留后续操作全部错位——每次点击后 0.5s 复检
# 模板，仍在场再点，至多 3 次（实测正常一次即消失，复检只在异常时
# 多付 ~0.5s，领取非热路径）。
CLAIM_DIALOG_DISMISS_RECHECK = 0.5
CLAIM_DIALOG_DISMISS_CLICKS = 3
# 高性能缓存点选项前的对话框锚点等待窗口（秒，2026-11-22）：领取入口
# 点击后对话框正常 0.5s 内渲染，留 1s 上限；窗口内未见对话框即回退
# 识别路径重新识别（绝不盲点缓存坐标——滞留对话框会吃掉入口点击）。
HIGH_PERF_DIALOG_ANCHOR_WAIT = 1.0


def _dismiss_dialog_click_until_gone(win, max_clicks=CLAIM_DIALOG_DISMISS_CLICKS):
    """点屏幕中间取消对话框并复检消失，返回 (点击次数, 是否已消失)。

    点击后 CLAIM_DIALOG_DISMISS_RECHECK 秒截帧复检模板：对话框仍在场
    说明本次点击未生效（过渡渲染吞点击等），继续点；消失即停（不多点，
    防点击落到世界画面取消寻路）。无帧按未消失处理、继续点到上限。
    """
    for i in range(max_clicks):
        human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
        move_away(win)
        time.sleep(CLAIM_DIALOG_DISMISS_RECHECK)
        img = win.capture(force_activate=False)
        if img is not None and dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
            return i + 1, True
    return max_clicks, False


def _dismiss_claim_dialog_after_claim(win, score=None, timeout=2.0):
    """领取成功后清理领取 NPC 的收尾对话框（五倍）。

    五倍领取成功后常有对话框滞留屏幕中央（2026-11-08 日志：领取后
    0-1s 内对话框模板即命中），期间 follow 轮询每 0.5s 对话区 OCR、
    战斗线程巫医检查（战后 15s 窗口 2s 节奏）再 OCR 一遍、看打兜底
    每 5s 一次 2x 放大 OCR（故事行门控误触发）——与修罗领取后 10s
    CPU 峰值同款（2026-11-09 py-spy 实测修罗）。点屏幕中间即可关闭
    （2026-11-09 用户确认；旧注释「点中间不关闭」结论有误）。

    2026-11-22 实机：单次盲点可能落在对话框过渡帧上被吞掉——领取
    锁妖网任务后收尾对话框滞留，下一轮点领取入口被对话框吃掉、缓存
    坐标点选项落空，连续 3 轮误判替换失败终止任务（用户实报）。改为
    每次点击后复检模板，仍在场再点（_dismiss_dialog_click_until_gone），
    关闭成功即停、不多点。

    队伍不足提示（FULL_TEAM_DIALOG_TEXT）的正常处理在 _claim_task
    校验循环内（点中间 + 按开关补人/返回失败）；本函数只在领取成功
    返回后执行，不会抢在它前面。极端晚弹时同样点中间关闭并告警，
    任务已领取故不再进入补人循环。

    score：领取校验确认帧的对话框模板分（全帧）。≥ 阈值说明收尾
    对话框已在确认帧内（队伍不足提示被校验循环先行排除，不会带着
    它走到这里）——直接复用它取消，免一次截图+模板门+对话区 OCR
    （0.8~1.2s，与修罗同款）；未达标回落窗口轮询。返回是否点击过。
    """
    # 观测（[领取计时]，2026-11-10 临时埋点）：取消耗时与轮询数，
    # 数据收集完成后删除
    t0 = time.time()
    if score is not None and score >= DIALOG_FRAME_THRESHOLD:
        clicks, gone = _dismiss_dialog_click_until_gone(win)
        if gone:
            log("[五倍] 已点击屏幕中间取消领取后收尾对话框", "SYS")
        else:
            log(f"[五倍] 收尾对话框点击 {clicks} 次仍未关闭"
                "（下一轮领取前会先清障）", "WARN")
        log(f"[五倍][领取计时] 收尾对话框取消 @+{time.time() - t0:.2f}s"
            f"（确认帧复用，点击 {clicks} 次）", "INFO")
        return True
    polls = 0
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        polls += 1
        if is_in_battle_frame(img):
            time.sleep(0.5)
            continue
        if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
            time.sleep(0.5)
            continue
        items, _ = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        clicks, gone = _dismiss_dialog_click_until_gone(win)
        if _dialog_text_present(items, FULL_TEAM_DIALOG_TEXT):
            log("[五倍] 领取成功后出现队伍人数不足提示（异常时序），"
                "已点击屏幕中间关闭（任务已领取，不补人）", "WARN")
        elif gone:
            log("[五倍] 已点击屏幕中间取消领取后收尾对话框", "SYS")
        else:
            log(f"[五倍] 收尾对话框点击 {clicks} 次仍未关闭"
                "（下一轮领取前会先清障）", "WARN")
        log(f"[五倍][领取计时] 收尾对话框取消 @+{time.time() - t0:.2f}s"
            f"（轮询 {polls}，点击 {clicks} 次）", "INFO")
        return True
    log(f"[五倍][领取计时] {timeout:.1f}s 窗口内未见收尾对话框（轮询 {polls}）",
        "INFO")
    return False


def _set_claim_task_filter(state):
    """小地图「任务」筛选状态回写（claim_flow.open_claim_map 回调）。"""
    global _claim_task_filter_on
    _claim_task_filter_on = state


def _open_claim_map(win, pos=None):
    """地图感知导航到宝象国领取点（共享实现在 workflows/claim_flow.py）。

    位置读为宝象国 → 直接打开小地图；其他地图（如修罗返程落点的
    灵兽村）或位置不可读 → 世界地图点击宝象国图标，再点小地图领取点
    坐标。同时读取并记录小地图「任务」筛选状态（决定到达时是否检查
    自动弹出的领取对话框）。返回 (是否成功, 描述)。

    pos：调用方刚读到的位置（同帧复用，免重截+重 OCR——_walk_to_claim_spot
    决策帧已读过）；None 时自行截帧读取。
    """
    return claim_flow.open_claim_map(
        win, pos, map_name=BAOXIANGGUO,
        map_pos=BAOXIANG_MAP_POS, prefix="[五倍]",
        on_filter_state=_set_claim_task_filter,
        map_coord=BAOXIANG_CLAIM_COORD)


def _close_claim_map_before_arrival(win):
    """点完小地图目标点后关地图；小地图关不掉且领取对话框已自动弹出
    （模态）时保留地图并返回 True（调用方按到达处理）。

    单次关闭尝试（0.5s 复检）：模态领取对话框会拦住关闭点击，
    game_map.close_maps 的 3 次重试只会刷 WARN、白耗 ~4s（2026-11-16
    实机日志 18:23）。非对话框原因关不掉时回退标准 close_maps。
    返回是否因自动领取对话框保留地图。
    """
    global _claim_map_kept_open
    img = win.capture(force_activate=False)
    if img is not None:
        bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        pt = game_map.match_frame_np(
            bgr, game_map.MINI_MAP_OPEN_ICON,
            region=game_map.MINI_MAP_REGION, fallback=False)
        if pt is not None:
            human_click(win, pt[0], pt[1])
            time.sleep(0.5)
            if game_map.is_mini_map_open(win):
                if _claim_task_filter_on is not False:
                    auto = claim_flow.wait_auto_claim_dialog(
                        win, CLAIM_OPTION_NEEDLES, timeout=0.0)
                    if auto is not None:
                        _claim_map_kept_open = True
                        log("[五倍] 领取对话框已自动弹出（模态），保留地图",
                            "SYS")
                        return True
                game_map.close_maps(win)  # 非对话框原因：标准重试
                return False
    game_map.close_world_map(win, quiet=True)
    return False


def _walk_to_claim_spot(win, just_returned=False):
    """寻路到宝象国领取点附近（与队伍人数无关，队长身份下执行）。

    用户流程：已在领取点 86,86 附近（±15）→ 跳过寻路；
    不在宝象国 → 世界地图点击宝象国图标 → 小地图按坐标 (94,84) 寻路；
    在宝象国但不在领取点附近 → 直接打开小地图按坐标 (94,84) 寻路。
    等待到达小地图落点 (94,84)（±5 严格容差，用户实测落点）。
    走位路径返回的到达置位 _arrive_by_walk：入口点击按走位规则
    （只在落点 (94,84)±2 点 lingqu）；站着到达（决策帧/宽限窗路径）
    不置位、(86,86)±15 内可见即可点。

    到达判定优先用直接信号（领取任务按钮可见 = 已到领取点）——
    位置 OCR 坐标不可靠时按钮判据兜底（修罗实测教训：区域快引擎
    把 111,90 误读为 11,90，玩家站在领取点却被判定未到达）。
    降魔侍卫在 (86,78)±4 内可见同样算到达（坐标补充，用户 2026-10-29：
    入口为 NPC 时按钮不出现，只认按钮会走位离开 NPC）。
    按钮信号仅 just_returned=True（上一轮返程成功，落点必在宝象国）
    时无条件信任；否则须地图名门控——按钮模板与修罗灵兽村领取按钮
    同图（跨模板匹配 0.947），跨图误命中实测 2026-10-23。
    位置读取失败也按不在附近处理，直接走地图寻路（用户 2026-10-09
    确认）：加载/渲染等待由 open_mini_map_by_name 的轮询吸收，原 8s
    等待 + Alt+C 恢复实测整段空转（且 Alt+C 是位置显示开关，
    加载期误按会关掉显示——此处不再按）。
    返回 (是否成功, 描述)。
    """
    # 入口单帧决策（性能审计 C：原 is_in_battle/找模板/位置 OCR 三次
    # 各自截窗）：截一帧 → 战斗判定 + 按钮匹配 + 位置 OCR 共用。
    # is_in_battle_frame 接受 PIL 帧，与 is_in_battle 同判定（battle.py）
    global _arrive_by_walk, _claim_task_filter_on, _claim_map_kept_open
    _arrive_by_walk = False  # 本轮到达路径默认站着到达；走位路径返回前置位
    _claim_task_filter_on = None  # 本轮筛选状态由 _open_claim_map 读取
    _claim_map_kept_open = False  # 本轮是否因模态对话框保留小地图
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截图失败"
    if is_in_battle_frame(img):
        return False, "战斗中，跳过本轮寻路"
    frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    btn_visible = game_map.match_frame_np(frame, LINGQU_ICON) is not None
    if just_returned and btn_visible:
        # 返程落点必在宝象国（回城符落点地图固定）：按钮直达信号无条件
        # 信任，免位置 OCR（每轮领取热路径）。该快路径只认按钮——NPC
        # 到达判据须坐标门控（模板受动画影响有相位波动，且远距离也会
        # 命中，不能无门控信任，修罗使者教训），见下方 NPC 分支
        return True, "已在领取点附近（领取按钮可见）"
    # 位置读取（同帧复用）。非返程轮次（任务切换/中途失败后位置未知）
    # 按钮信号须地图名门控：领取按钮模板与修罗灵兽村领取按钮同图
    # （跨模板匹配 0.947），跨图误命中实测 2026-10-23：修罗返程落点
    # 灵兽村，五倍误判「已在领取点」点开修罗对话框、小地图兜底跨图
    # 乱走；长安等地图的五环「任务」领取横幅同样命中（2026-11-11
    # 用户实机）。坐标误读场景（修罗实测 111,90→11,90）地图名仍对，
    # 按钮信号继续兜底；地图名读不出时不采信按钮（无法确认在宝象国）
    pos = game_map.read_map_position(win, img=img)
    if btn_visible and _in_claim_map(pos):
        return True, "已在领取点附近（领取按钮可见）"
    if _near_xiangmoshiwei_spot(pos) \
            and game_map.match_frame_np(frame, XIANGMOSHIWEI_ICON) is not None:
        # 降魔侍卫坐标补充（用户 2026-10-29）：NPC 可见且在 (86,78)±4
        # 内即算到达——入口为 NPC 时按钮不出现，只认按钮会走位离开
        # NPC（该坐标在 (86,86)±15 内会触发重走），NPC 入口永远点不到
        return True, "已在领取点附近（降魔侍卫可见）"
    if _near_claim_spot(pos, CLAIM_NEAR_TOLERANCE):
        # 位置近但按钮不可见：可能是位置误读，或超出可点击范围
        # （实测回城符落点距领取点 12.5 单位处按钮不出现——旧逻辑
        # 直接判「已在附近」跳过寻路，入口永远等不到、每轮空转
        # 1-2 分钟）。给按钮 3s 渲染短窗口（返程加载后按钮可能延迟
        # 出现，窗口内出现即免寻路；NPC 在 (86,78)±4 内可见同样
        # 免寻路），仍无则走小地图重走兜底。
        deadline = time.time() + CLAIM_NEAR_BTN_GRACE
        while time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.5)
                continue
            frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
            if game_map.match_frame_np(frame, LINGQU_ICON) is not None:
                return True, "已在领取点附近（领取按钮可见）"
            if game_map.match_frame_np(frame, XIANGMOSHIWEI_ICON) is not None \
                    and _near_xiangmoshiwei_spot(
                        game_map.read_map_position(win, img=img)):
                return True, "已在领取点附近（降魔侍卫可见）"
            time.sleep(0.5)
        log("[五倍] 位置近但领取按钮未出现，改走小地图重走领取点", "WARN")
    ok, info = _open_claim_map(win, pos)  # 决策帧已读位置，同帧复用
    if not ok:
        return False, info
    log("[五倍] 已点击宝象国小地图领取点位置，自动寻路中", "SYS")
    time.sleep(1.0)  # 等待自动寻路启动
    _arrive_by_walk = True  # 此后走位循环的到达均经小地图走位：入口点击按走位规则（落点 ±2）
    # 小地图任务点走位可能自动弹出领取对话框（模态）：对话框会拦住
    # 关地图的点击。单次关闭尝试 + 失败时查对话框（见 helper），命中
    # 则保留地图直接按到达处理，进入领取流程后直接点领取选项（人数
    # 不足由领取流程自带的确认/补人逻辑处理，用户 2026-11-16），
    # 选项点掉后由 _claim_task 补关地图。
    if _close_claim_map_before_arrival(win):
        return True, "已到达领取点附近（领取对话框已自动弹出）"
    # 等待到达：按钮可见优先（直接信号，落点 12 单位外已可见——
    # 提前返回后入口等待按走位规则只在落点 (94,84)±2 点），小地图
    # 落点 (94,84)±2 作为坐标判据（用户实测落点；旧判据用 86,86 与
    # 真实落点差 8 单位永不命中），降魔侍卫 (86,78)±6 内可见也算
    # 到达（坐标补充）。每轮询只截一帧：战斗判定、双模板匹配与位置
    # OCR 共用一帧；位置每轮读——按钮判据已改为地图名门控（见
    # _in_claim_map），须与按钮判定同帧的读数
    deadline = time.time() + CLAIM_ARRIVE_TIMEOUT
    polls = 0
    _walk_pos = None
    pos_seen = False
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(2.0)
            continue
        if is_in_battle_frame(img):
            time.sleep(2.0)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        npc_hit = game_map.match_frame_np(frame, XIANGMOSHIWEI_ICON) is not None
        btn_hit = game_map.match_frame_np(frame, LINGQU_ICON,
                                          fallback=False) is not None
        polls += 1
        # 位置每轮读（同帧复用）：按钮判据须地图名门控——按钮模板
        # 与其他领取点同图，跨图误命中会误判到达（2026-11-11 用户
        # 实机修罗侧：长安步行途中被误判、点开错误对话框）
        _walk_pos = game_map.read_map_position(win, img=img)
        if _walk_pos is not None:
            pos_seen = True
        if btn_hit and _in_claim_map(_walk_pos):
            log("[五倍] 已到达领取点附近（领取按钮可见）", "SYS")
            return True, "已到达领取点附近"
        if _near_walk_target_spot(_walk_pos):
            log("[五倍] 已到达领取点附近（小地图落点）", "SYS")
            return True, "已到达领取点附近"
        # 降魔侍卫坐标补充（用户 2026-10-29）：NPC 可见且在 (86,78)±4
        # 内即算到达（入口为 NPC 时按钮不出现）；位置读不到仅当本段
        # 走位中位置曾可读（走到 NPC 旁位置显示会消失，巫医同款现象）
        # 才视为到达，防远距离 NPC 假命中停走（修罗使者教训）
        if npc_hit and _near_xiangmoshiwei_spot(_walk_pos) \
                and (_walk_pos is not None or pos_seen):
            log("[五倍] 已到达领取点附近（降魔侍卫可见）", "SYS")
            return True, "已到达领取点附近"
        # 到达自动弹出领取对话框（小地图走位 + 任务筛选勾选/未知，
        # 用户 2026-11-16）：对话框在场且含领取选项即按到达处理，
        # 进入领取流程直接点领取选项（人数不足走领取流程自带的
        # 确认/补人逻辑）。门控模板 ~10ms，无对话框不付 OCR 成本。
        if _claim_task_filter_on is not False \
                and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items_d, img_np_d = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            if _find_claim_option(items_d, img_np_d) is not None:
                log("[五倍] 已到达领取点附近（领取对话框已自动弹出）", "SYS")
                return True, "已到达领取点附近（领取对话框已自动弹出）"
        if polls % 5 == 0:
            log(f"[五倍] 前往领取点中... 当前位置: {_walk_pos or '识别失败'}", "INFO")
        time.sleep(2.0)
    return False, f"寻路到领取点超时（未到达宝象国小地图落点 {WALK_TARGET_SPOT[0]},{WALK_TARGET_SPOT[1]} 附近）"


def _relocate_arrival(win, img, frame, pos):
    """重走领取点的到达判据（任务专属信号，供 claim_flow 轮询注入）。

    每轮询只截一帧：img 为 PIL 帧（自动对话框判定）、frame 为 BGR 帧
    （按钮/侍卫模板匹配）、pos 为同帧地图位置。返回描述或 None。
    """
    # 按钮判据同 _walk_to_claim_spot：须地图名门控（跨图误命中）
    if _in_claim_map(pos) \
            and game_map.match_frame_np(frame, LINGQU_ICON) is not None:
        return "已重走到领取点附近（领取按钮可见）"
    npc_hit = game_map.match_frame_np(frame, XIANGMOSHIWEI_ICON) is not None
    if _near_walk_target_spot(pos):
        return "已重走到领取点附近"
    if npc_hit and _near_xiangmoshiwei_spot(pos):
        return "已重走到领取点附近（降魔侍卫可见）"
    # 同 _walk_to_claim_spot：到达自动弹出领取对话框即按到达处理
    if _claim_task_filter_on is not False \
            and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        items_d, img_np_d = game_map.ocr_region(
            img, task_tracker.DIALOG_REGION)
        if _find_claim_option(items_d, img_np_d) is not None:
            return "已重走到领取点附近（领取对话框已自动弹出）"
    return None


def _relocate_to_claim_spot(win):
    """小地图点击领取点坐标重新寻路（领取校验兜底，修罗同款）。

    领取已点但任务追踪未出现时调用：重走一次领取点坐标可能触发任务
    渲染。循环骨架与关地图/轮询共享在 claim_flow，到达判据由
    _relocate_arrival 注入。返回 (是否成功, 描述)。
    """
    return claim_flow.relocate_to_claim_spot(
        win, prefix="[五倍]", map_name=BAOXIANGGUO,
        open_map_fn=_open_claim_map,
        close_map_fn=_close_claim_map_before_arrival,
        arrival_fn=_relocate_arrival, timeout=CLAIM_ARRIVE_TIMEOUT)


def _click_entry_ensuring_dialog(win, log_tag="[五倍]", hover_before_click=False,
                                 allow_auto_dialog=False):
    """点击领取入口（按钮或降魔侍卫）并确保对话框出现；未出现判定坐标不对：
    打开小地图点击领取点坐标重定位后重试一次（修罗同款兜底路径）。

    入口本身未出现（首轮等待超时）也走小地图重走领取点兜底：位置近
    判定可能误判（回城符落点距领取点约 12.5 单位，超出可点击范围，
    入口不会出现），重走后仍在领取点即再等一轮入口（实测 2026-10-11
    16:16 空等 20s 无入口，手动走位才恢复）。

    hover_before_click：点击前先移动鼠标定位入口（无延时，验证时序与真实流程一致）。
    allow_auto_dialog：允许在入口等待期间/等待前后检测「小地图走位
    到达自动弹出」的任务对话框，命中则直接返回该帧处理**领取选项**
    （人数不足走领取流程自带的确认/补人逻辑，用户 2026-11-16；仅
    小地图走位到达置 True，站着/返程到达保持 False，原流程零变化）。
    等待轮询内同样检测（_wait_claim_entry）——模态对话框会遮挡入口、
    任务勾选时黄字走位终点不在落点盒内门控不通过，不检测会空等整个
    入口窗口（2026-11-16 实机 18:32）。第 2 次尝试必经小地图重定位
    走位，无论本参数都允许检测。
    返回 (是否成功, 描述, 来源, 坐标, 对话框帧)；成功时对话框已打开
    （选项可见），对话框帧 (items, img_np) 供领取流程同帧点选项——
    免重截+重 OCR。
    """
    dialog_seen = False
    appear_timeout = CLAIM_DIALOG_APPEAR_TIMEOUT
    src2 = pt2 = None
    seen_frame = None
    for attempt in (1, 2):
        # 入口等待前先查自动弹出的任务对话框（允许时）：命中则直接返回
        # 该帧处理领取选项（人数不足走领取流程自带的确认/补人逻辑；
        # 第 2 次尝试必经小地图重走，自动对话框可能在重走到达时弹出）
        if allow_auto_dialog or attempt == 2:
            auto = claim_flow.wait_auto_claim_dialog(
                win, CLAIM_OPTION_NEEDLES, timeout=0.0)
            if auto is not None:
                log(f"{log_tag} 任务对话框已自动弹出，跳过入口等待"
                    f"直接处理选项", "SYS")
                return True, "任务对话框已自动弹出", "自动对话框", None, auto
        # 入口坐标直接用等待循环最近一帧的匹配结果点击：等待刚命中后
        # 再补一次识别（旧双检）会因 NPC 动画/镜头未稳出现「出现后又
        # 消失」假失败（修罗实测到达秒级报错未点击）；点不中由对话框
        # 出现判定兜底（小地图重定位重试）
        wait_timeout = ENTRY_FIRST_WAIT if attempt == 1 else CLAIM_BUTTON_TIMEOUT
        # 坐标门控规则按到达路径分流：首轮按 _walk_to_claim_spot 的
        # 到达路径（走位→落点 ±5 规则，任务筛选勾选时补驻足规则 4；
        # 站着→±15 规则）；次轮必经 _relocate_to_claim_spot 小地图
        # 重走，一律按走位规则
        arrive_by_walk = _arrive_by_walk if attempt == 1 else True
        # 等待期间同样检测自动弹出的任务对话框（模态会遮挡入口，且
        # 任务筛选勾选时黄字走位终点不在落点盒内、坐标门控不通过——
        # 2026-11-16 实机 18:32 空等 8s）：一出现即返回补查取帧
        pt2, src2, pos2 = _wait_claim_entry(
            win, wait_timeout, arrive_by_walk=arrive_by_walk,
            allow_auto_dialog=allow_auto_dialog or attempt == 2)
        if pt2 is None:
            # 自动弹出的任务对话框会遮挡/替代领取入口：先查对话框，
            # 命中直接返回该帧处理领取选项，不再重走领取点。站着/
            # 返程到达不查，原重走兜底流程不变。
            if allow_auto_dialog or attempt == 2:
                auto = claim_flow.wait_auto_claim_dialog(
                    win, CLAIM_OPTION_NEEDLES, timeout=0.0)
                if auto is not None:
                    log(f"{log_tag} 等待入口期间任务对话框已自动弹出，"
                        f"直接处理选项", "SYS")
                    return True, "任务对话框已自动弹出", "自动对话框", None, auto
            if attempt == 1:
                # 入口未出现：小地图重走领取点（原地或短途，几秒即回）
                # 后重试一次，不再空等整轮（见函数 docstring 实测教训）
                log(f"{log_tag} 等待入口 {wait_timeout}s 未出现，小地图重走领取点后重试", "WARN")
                ok, info = _relocate_to_claim_spot(win)
                if not ok:
                    log(f"{log_tag} {info}", "WARN")
                    return False, "到达后未出现领取任务按钮/降魔侍卫", None, None, None
                continue
            return False, "到达后未出现领取任务按钮/降魔侍卫（重走领取点后仍无）", None, None, None
        # 点击入口前再查一次自动弹出的任务对话框（到达后延迟弹出；
        # 仅小地图走位到达/重定位后的第 2 次尝试启用）：命中则不点
        # 入口，直接返回该帧处理领取选项
        if allow_auto_dialog or attempt == 2:
            auto = claim_flow.wait_auto_claim_dialog(
                win, CLAIM_OPTION_NEEDLES, timeout=0.0)
            if auto is not None:
                log(f"{log_tag} 任务对话框已自动弹出，跳过入口点击"
                    f"直接处理选项", "SYS")
                return True, "任务对话框已自动弹出", "自动对话框", None, auto
        if hover_before_click:
            human_move(win.rect.left + pt2[0], win.rect.top + pt2[1])
            log(f"{log_tag} 已移动鼠标到{src2} ({pt2[0]}, {pt2[1]})，"
                f"已定位到（验证时序与真实流程一致）", "SYS")
        human_click(win, pt2[0], pt2[1])
        pos_text = f"（位置: {pos2[0]}[{pos2[1]},{pos2[2]}]）" if pos2 is not None \
            else "（位置: 不可读）"
        log(f"{log_tag} 已点击{src2}（领取）{pos_text}", "SYS")
        # 高性能：领取选项坐标已缓存 → 跳过对话框 OCR 轮询，等对话框
        # 模板出现后由 _claim_task 直接按坐标点选项（无 seen 帧返回）。
        # 模板锚点门控（2026-11-22 实机）：留存的收尾对话框会吃掉入口
        # 点击，盲目按缓存坐标点选项必然落空、空耗 20s 校验——窗口内
        # 未见对话框则不点，回退下方识别路径（缓存保留，下次正常直点）。
        if app_utils.high_perf_on() \
                and app_utils.fixed_pos_get(f"option_{CLAIM_DIALOG_OPTION}", win) is not None:
            deadline = time.time() + HIGH_PERF_DIALOG_ANCHOR_WAIT
            while time.time() < deadline:
                img = win.capture(force_activate=False)
                if img is not None \
                        and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
                    dialog_seen = True
                    break
                time.sleep(0.15)
            if dialog_seen:
                break
            log(f"{log_tag} 高性能缓存点击前未见领取对话框"
                f"（入口点击可能被滞留对话框吃掉），改识别路径等待", "WARN")
        # 等待对话框出现：轮询选项（正常 ~1.5s 即出）；首次尝试短窗口，
        # 重定位后的第二次尝试用完整窗口
        deadline = time.time() + appear_timeout
        while time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.3)
                continue
            items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
            if _find_claim_option(items, img_np) is not None:
                dialog_seen = True
                seen_frame = (items, img_np)
                break
            time.sleep(0.3)
        if dialog_seen:
            break
        if attempt == 1:
            # 对话框未出现：坐标不对 → 地图感知重定位（在宝象国直接小地图；
            # 不在则先经世界地图——按钮模板跨图误命中时人可能在别的图）
            log(f"{log_tag} 点击后未出现对话框（坐标不对），打开小地图重定位", "WARN")
            ok, info = _open_claim_map(win)
            if not ok:
                return False, info, None, None, None
            log(f"{log_tag} 已点击宝象国小地图领取点位置，重新寻路中", "SYS")
            time.sleep(1.0)
            game_map.close_maps(win)
            # 等待重定位到达（只认领取按钮——按钮才代表进入可点击范围，
            # NPC 模板动画波动且远距离也可能命中，不能作到达判据）。
            # 按钮/NPC 判据须地图名门控（跨图误命中，同 _walk_to_claim_spot）。
            # 每轮询只截一帧（性能审计 C）
            deadline = time.time() + CLAIM_ARRIVE_TIMEOUT
            while time.time() < deadline:
                img = win.capture(force_activate=False)
                if img is None:
                    time.sleep(2.0)
                    continue
                if is_in_battle_frame(img):
                    time.sleep(2.0)
                    continue
                frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
                pos = game_map.read_map_position(win, img=img)
                if _in_claim_map(pos) and game_map.match_frame_np(
                        frame, LINGQU_ICON) is not None:
                    break
                if game_map.match_frame_np(frame, XIANGMOSHIWEI_ICON) is not None \
                        and _in_claim_map(pos) \
                        and _near_xiangmoshiwei_spot(pos):
                    break
                time.sleep(2.0)
            appear_timeout = CLAIM_DIALOG_TIMEOUT
    if not dialog_seen:
        return False, "点击领取入口后对话框始终未出现（小地图重定位后仍无）", src2, pt2, None
    return True, f"已点击{src2}", src2, pt2, seen_frame


def _probe_task_block(win):
    """任务块探针（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.probe_task_block(
        win, TASK_TITLE, TASK_FALLBACK_TEXTS,
        lambda img_np: task_tracker.task_block_region(
            img_np, fallback=(0, 225, 400, 310)))


def _claim_verify_wait(win, pre_sig, t_opt, polls):
    """领取校验等待（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.claim_verify_wait(
        win, pre_sig, t_opt, polls, prefix="[五倍]",
        interval=claim_flow.CLAIM_VERIFY_POLL_INTERVAL,
        probe_fn=_probe_task_block)


def _close_kept_claim_map(win):
    """补关「自动对话框路径」保留的小地图（选项点掉/对话框关闭后）。"""
    global _claim_map_kept_open
    if _claim_map_kept_open:
        game_map.close_maps(win, quiet=True)
        _claim_map_kept_open = False


def _auto_dialog_claim_mode():
    """本轮是否为「小地图走位到达 + 任务筛选勾选/未知」的自动对话框模式。

    该模式下点击领取点坐标会命中黄字「降魔侍卫」，走到 NPC 旁并自动
    弹出领取对话框（用户 2026-11-16）：领取流程直接点选项里的「领取」
    完成领取，人数不足走拒绝→监控补人；首次领取前的队伍监控循环相应
    让位给领取流程（run_loop，实机 18:42：先监控会让自动对话框在场
    无人处理 10s+）。
    """
    return _arrive_by_walk and _claim_task_filter_on is not False


def _arrival_claim_dialog_up(win, timeout=CLAIM_ARRIVE_DIALOG_WAIT):
    """到达领取点后检查「自动弹出」的领取对话框是否真的在场。

    仅小地图黄字走位模式（_auto_dialog_claim_mode）才检查：点中黄字任务
    NPC 名 → 走到 NPC 旁自动弹领取对话框；没点中（点在地面）→ 不会弹。
    用户 2026-11-16 原则：**只有对话框真的出现**才跳过首次领取前的队伍
    监控直接领取（人数不足走拒绝→补人）；没弹对话框必须走正常队伍监控，
    人满再领取。timeout 为等待窗口（走位到达信号可能早于真正走到 NPC）。
    """
    global _claim_arrive_dialog_frame
    _claim_arrive_dialog_frame = None
    if not _auto_dialog_claim_mode():
        return False
    frame = claim_flow.wait_auto_claim_dialog(
        win, CLAIM_OPTION_NEEDLES, timeout=timeout)
    if frame is None:
        return False
    # 暂存该帧：run_loop 判定「直接领取」后由 _claim_task 复用点选项，
    # 免去再次截帧+对话区 OCR（2026-11-16 19:20 实测对话框在场到点
    # 领取约 3s，其中一次重复 OCR 占 ~0.3-0.6s）
    _claim_arrive_dialog_frame = frame
    return True


def _claim_start_dialog_guard(win, img):
    """领取开始前的对话框清障（2026-11-22 五倍实机 18:38 教训）。

    上一轮领取的收尾对话框若滞留（点屏取消点击落在对话过渡帧上被
    吞掉），本轮点领取入口会被对话框吃掉，随后按缓存坐标点选项落空
    ——20s 校验超时、误重走领取点、连续 3 次误判「替换未生效」终止
    任务（用户实报）。领取前用调用方已截帧做模板门控（~9ms，无对话
    框零 OCR 零点击）：
      - 含领取绿色选项（上一轮遗留的领取对话框）→ 返回该帧，调用方
        直接点领取选项（不再点入口）；
      - 无选项的收尾/提示/剧情对话框 → 点屏幕中间关闭并复检
        （_dismiss_dialog_click_until_gone，至多 3 次），之后按正常
        入口流程继续；位置可读且不在领取点附近时不点屏（人物可能
        仍在寻路，点屏会取消寻路——同点屏站定规则）；
      - 含未知绿字选项的对话框不点屏（防误选未知选项，同修罗到达
        等待规则）。
    返回 (对话框帧 (items, img_np) 或 None, 是否检测到对话框)。
    """
    if img is None:
        return None, False
    if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
        return None, False
    arr = np.asarray(img)
    dl, dt = task_tracker.DIALOG_REGION[0], task_tracker.DIALOG_REGION[1]
    if arr.shape[0] <= dt or arr.shape[1] <= dl:
        return None, False  # 帧尺寸不含对话框区（异常窗口）：跳过清障
    items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
    if _find_claim_option(items, img_np) is not None:
        return (items, img_np), True
    region_items = [it for it in items if it[2] >= 0.55]
    if region_items and green_option_row_present(img_np, region_items):
        log("[五倍] 领取前检测到含未知绿字选项的对话框，不点屏"
            "（交给入口流程自愈）", "WARN")
        return None, True
    pos = game_map.read_map_position(win, img=img)
    if pos is not None and not _near_claim_spot(pos, CLAIM_NEAR_TOLERANCE):
        # 位置可读且不在领取点：人物可能仍在寻路，点屏会取消寻路
        log(f"[五倍] 领取前检测到对话框但人物不在领取点"
            f"（{pos}），不点屏", "WARN")
        return None, True
    log("[五倍] 领取前检测到滞留对话框，点击屏幕中间关闭", "SYS")
    clicks, gone = _dismiss_dialog_click_until_gone(win)
    if gone:
        log(f"[五倍] 滞留对话框已关闭（点击 {clicks} 次）", "SYS")
    else:
        log(f"[五倍] 滞留对话框点击 {clicks} 次仍未关闭，继续尝试领取", "WARN")
    return None, True


def _claim_task(win, allow_fill=False, allow_existing=False,
                create_team_if_missing=False, manual_nav=False):
    """在领取点附近领取五倍任务（前提：已走到领取点附近）。

    识图 wubei_lingqu.png / wubei_xiangmoshiwei.png 点击（入口点击按
    坐标门控三规则：走位落点 (94,84)±2 / 站着 (86,86)±15 / 降魔侍卫
    (86,78)±6（仅站着生效），见 _wait_claim_entry）
    → 对话框点绿色选项「除魔卫国，义不容辞」→ 校验任务出现在追踪面板。

    返回 (是否成功, 描述, 校验帧)：校验帧为任务进追踪的确认帧
    （items, img_np），供 follow_task 首轮复用免重复截图+OCR；
    小地图重走兜底路径无帧返回 None。

    领取时序优化（与修罗同款，实测一轮入口点击→选项点击 4s、选项点击
    →已领取判定 4s、判定→追踪点击 2s）：
    1. 选项点击直接复用「对话框已出现」的同一帧（免重截+重 OCR）
    2. 校验循环内确认新任务渲染即返回（领取前有旧任务遗留面板时须
       签名变化才确认，不再重复一次 has_task 全量检查）

    2026-11-22（用户实报）：领取前先清障——遗留领取对话框直接点选项，
    滞留收尾/提示对话框点屏关闭并复检（_claim_start_dialog_guard）；
    替换领取时若游戏再次发放同文案任务（锁妖网等），收尾对话框在场 +
    领取选项消失即按「已受理」确认（_claim_same_task_ack），不按替换
    失败累计终止。

    allow_existing：允许在追踪面板已有五倍任务时继续领取（替换任务
    场景，need_replace=True——游戏允许重领替换）。默认 False：面板仍
    有五倍任务说明「任务消失」是误判/任务又出现，跳过领取返回让主
    循环续跑跟踪（2026-11-11 修罗同款，避免空等领取入口一整轮）。

    create_team_if_missing：领取被拒（队伍人数不足）进入监控补人时
    允许首次检查内自动创建队伍（自动对话框模式跳过首次领取前队伍
    监控的路径专用——run_loop 传 pending_create；2026-11-16 实机
    18:54：队伍未建时监控开不了组队菜单）。

    manual_nav=True（五倍设置「兼容无快捷寻路」）：无任务追踪时，领取
    选项已消失 + 收尾对话框在场即按领取已受理确认（不等任务进追踪），
    主循环随后打开任务栏读取降魔任务并手动寻路（用户 2026-11-23）。
    """
    global _claim_confirm_dlg_score, _claim_map_kept_open, \
        _claim_arrive_dialog_frame, _claim_same_task_ack
    _claim_confirm_dlg_score = None  # 本轮确认帧模板分复位（run_loop 消费）
    _claim_same_task_ack = False     # 本轮「同文案任务已受理」标志复位
    # 决策点单帧化：先截一帧，战斗判定与领取前面板签名共用（原
    # is_in_battle 内截一帧 + 面板签名再截一帧）。组号 pass 期间与
    # is_in_battle 同语义按「战斗中等待」处理（屏幕可能是队员 Tab）
    img0 = win.capture(force_activate=False)
    if tab_group.pass_active:
        return False, "战斗中，跳过本轮领取", None
    if img0 is None:
        if is_in_battle(win):
            return False, "战斗中，跳过本轮领取", None
    elif is_in_battle_frame(img0):
        return False, "战斗中，跳过本轮领取", None
    # 领取前面板签名：旧任务未完成遗留面板时（如显形镜 AB 两点未
    # 命中走回重新领取），领取后面板刷新有延迟——校验须等新任务
    # 渲染（签名变化）才确认，防首轮点击追踪点到旧任务绿字、组号
    # pass 期间面板刷新被误判为任务进展（2026-11-04 20:32 日志实测）
    pre_sig = None
    # 面板门控与 _track_state 一致（2026-11-23 实机 40s 空转教训）：
    # 追踪面板不在场（标题条模板未命中）时，静态区域 OCR 会回退读取，
    # 可能命中任务变化浮字/对话框残留的锁妖网文案，据此判「任务仍在」
    # 会让主循环反复「跳过领取（续跑跟踪）」——锁妖网任务连续 18 轮
    # 不领取也不替换。面板缺席按主循环语义走领取/替换，不在这里拦截。
    if img0 is not None and task_tracker.panel_visible(img=img0):
        items0, _ = task_tracker.ocr_track(img0)
        pre_sig = task_tracker.task_signature_in(items0, TASK_TITLE)
    if pre_sig is not None and not allow_existing:
        # 追踪面板仍有五倍任务（误判消失走了领取、任务又出现）：跳过
        # 领取返回，主循环下一轮 _track_state 续跑跟踪——不空等领取
        # 入口（2026-11-11 修罗同款）；替换任务场景由 allow_existing
        # 放行（游戏允许重领替换）
        return False, "任务追踪中仍有五倍任务，跳过领取（续跑跟踪）", None
    # 领取前清障（2026-11-22 实机 18:38，用户实报）：上一轮领取的收尾
    # 对话框滞留时，点领取入口会被对话框吃掉、缓存坐标点选项落空——
    # 20s 校验超时 + 误重走领取点 + 连续 3 次误判替换失败终止任务。
    # 用已截帧 img0 门控（~9ms，无对话框零开销）：遗留领取对话框直接
    # 复用该帧点选项；收尾/提示对话框点屏关闭并复检。
    seen, guard_dialog = _claim_start_dialog_guard(win, img0)
    if seen is not None:
        log("[五倍] 领取前检测到遗留领取对话框，直接点领取选项"
            "（跳过入口点击）", "WARN")
    if guard_dialog:
        # 到达检查暂存帧（若有）早于本次清障：已用本帧或已关闭对话框，
        # 丢弃防陈旧帧被下方自动对话框路径复用
        _claim_arrive_dialog_frame = None
    # 到达领取点后任务对话框可能已自动弹出（**仅小地图点击走位到达 +
    # 小地图「任务」勾选时**，用户 2026-11-16）：命中则直接复用该帧点
    # **领取选项**（不走入口点击）；人数不足时领取流程自带的队伍确认/
    # 自动补人逻辑照常生效。站着/返程到达不检查，原流程完全不受影响。
    # 筛选状态在开小地图时读取（_open_claim_map）：False=未勾选跳过检查；
    # 未知（None）仍做门控检查（模板门控 ~10ms，成本极低）。
    auto_dialog_ok = _auto_dialog_claim_mode()
    if seen is None and auto_dialog_ok:
        # 优先复用到达检查已确认的对话框帧（免重截+重 OCR ~0.3-0.6s，
        # 2026-11-16 19:20 实机：对话框在场到点领取约 3s）：img0 是刚
        # 截的帧，对话框模板门控（~10ms）复核对话框仍在场，帧才够新鲜；
        # 不在场则回退短窗轮询（对话框可能刚被关掉/换了页面）。
        if _claim_arrive_dialog_frame is not None and img0 is not None \
                and dialog_frame_score(img0) >= DIALOG_FRAME_THRESHOLD:
            seen = _claim_arrive_dialog_frame
            log("[五倍] 小地图走位到达后任务对话框已自动弹出，"
                "跳过入口点击直接处理选项（复用到达检查帧）", "SYS")
        else:
            seen = claim_flow.wait_auto_claim_dialog(win, CLAIM_OPTION_NEEDLES)
            if seen is not None:
                log("[五倍] 小地图走位到达后任务对话框已自动弹出，"
                    "跳过入口点击直接处理选项", "SYS")
        _claim_arrive_dialog_frame = None  # 用后即弃（防跨轮复用陈旧帧）
    if seen is None:
        # 识图领取入口（按钮或降魔侍卫）并点击；点击后对话框未出现
        # （短窗口内选项不可见）判定坐标不对：打开小地图点击领取点坐标
        # 重定位后重试一次（修罗同款兜底路径）。走位到达且任务筛选
        # 勾选/未知时，允许入口等待期间检测自动弹出的任务对话框。
        ok, info, _src2, _pt2, seen = _click_entry_ensuring_dialog(
            win, allow_auto_dialog=auto_dialog_ok)
        if not ok:
            return False, info, None
    # 对话框：点绿色选项「除魔卫国，义不容辞」完成领取——直接用
    # 「对话框已出现」的同一帧点击（帧上已确认选项可见，点同一帧
    # 与 0.3s 后重截重 OCR 再点等价）；未点中再走短窗轮询兜底。
    # 完整文案与「不容辞」兜底在同一帧先后尝试（OCR 把选项拆成
    # 两行时完整串永远匹配不上——修罗实测教训）
    # 观测（[领取计时]，2026-11-10 临时埋点）：选项点击时刻，用于度量任务
    # 渲染延迟与确认帧是否已含收尾对话框；数据收集完成后移除
    t_opt = None
    used_cached = False
    if seen is None:
        # 高性能：入口点击后未 OCR（缓存直点路径）→ 按缓存坐标点
        # 选项，生效与否由下方「任务进追踪」校验循环判定并补点兜底
        t_opt = time.time()
        used_cached = app_utils.high_perf_click(win, f"option_{CLAIM_DIALOG_OPTION}",
                                                "领取选项", prefix="[五倍] ")
        claimed = used_cached
    else:
        items, img_np = seen
        claimed = _click_claim_option(win, items, img_np)
        if claimed:
            t_opt = time.time()
    deadline = time.time() + CLAIM_DIALOG_TIMEOUT
    while not claimed and time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.3)
            continue
        items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        # 领取被拒：队伍人数不足（游戏要求组满 5 人）。点屏幕中间关闭
        # 提示框；检查队伍开关开启时进入监控补人循环（查人数 → 补人 →
        # 重查，人满返回后下轮重试领取）。自动弹出的领取对话框点领取
        # 选项后人数不够同样走这里（用户 2026-11-16 确认）。
        if _dialog_text_present(items, FULL_TEAM_DIALOG_TEXT):
            human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
            time.sleep(0.3)  # 等待提示框关闭
            # 自动对话框路径保留的小地图先补关：补人/重试需要干净界面
            _close_kept_claim_map(win)
            if allow_fill:
                log("[五倍] 领取被拒：队伍人数不足，进入监控补人循环", "WARN")
                # 人满才返回；非队长不返回（保持模式）。未组队时允许
                # 监控首次检查内自动创建（自动对话框模式跳过预监控）。
                _monitor_team_and_fill(
                    win, create_if_missing=create_team_if_missing)
                return False, "队伍已补齐（监控循环判定），下轮重试领取", None
            log("[五倍] 领取被拒：队伍人数不足（检查队伍开关关闭，不补人）", "WARN")
            return False, "队伍人数不足，领取被拒（未开启检查队伍开关）", None
        claimed = _click_claim_option(win, items, img_np)
        if claimed:
            t_opt = time.time()
        time.sleep(0.3)
    if not claimed:
        return False, "领取对话框处理失败", None
    # 自动对话框路径保留了小地图：选项点掉后补关，防地图遮挡任务追踪
    _close_kept_claim_map(win)
    # 校验任务出现在追踪面板：正常轮询 CLAIM_VERIFY_WAIT 秒；新任务
    # 渲染即确认（旧任务遗留面板时须签名变化，窗口延长到
    # CLAIM_VERIFY_WAIT_STALE——不再重复一次 has_task 全量检查）；
    # 缓存点击未生效时选项仍在，识别补点（并刷新缓存）。未出现则
    # 按一次 Alt+C（飞行/刷新界面状态）后仅再检索一次——修罗实测
    # 多次重试无效
    deadline = time.time() + (CLAIM_VERIFY_WAIT_STALE if pre_sig is not None
                              else CLAIM_VERIFY_WAIT)
    found_frame = None
    if t_opt is None:
        t_opt = time.time()  # 未点中选项的兜底路径：以校验起点计时
    t_confirm = None            # 观测：确认帧截帧时刻（任务渲染延迟度量）
    confirm_polls = 0
    confirm_dlg_score = None    # 观测：确认帧对话框模板分（同帧取消可行性）
    claim_option_still = False  # 观测：确认帧里领取选项是否仍在（模板分来源判别）
    polls = 0
    img = None  # 末帧（校验失败后的「已在领取点」判定复用，免再截帧）
    track_gate = task_tracker.TrackGate(min_interval=0.0)  # 面板差分门（领取校验短窗口
        # 关键检测，不限频——同修罗 _claim_task，防「未出现」结论被
        # 复用 2s 拖慢领取（2026-10-28）
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        polls += 1
        t_cap = time.time()  # 观测：本帧截取时刻
        # 面板差分门 + 对话框逐轮 OCR：任务进追踪必然改变面板核心像素
        # （门必开），队伍满员提示与缓存补点在对话框区域不受门影响。
        # skip_when_absent（2026-11-25）：无追踪面板（快捷寻路次数用尽/
        # 兼容无快捷寻路账号）时标题条模板必然缺席——跳过面板区域 OCR
        # （~0.9s/轮）；手动模式的确认只依赖对话框/选项消失，面板恢复
        # 后下一帧模板命中即恢复正常 OCR
        track_items = track_gate.ocr(img, skip_when_absent=True)
        dialog_items, img_np = game_map.ocr_region(
            img, task_tracker.DIALOG_REGION)
        track_gate.paste_track(img, img_np)
        items = sorted(track_items + dialog_items, key=lambda x: x[1][1])
        # 领取被拒：队伍人数不足（游戏要求组满 5 人）。点屏幕中间关闭
        # 提示框。检查队伍开关开启时重入监控补人循环（查人数 → 补人
        # → 重查，人满返回后下轮重试领取）；开关关闭不补人（可能不是
        # 队长），仅重试领取
        if _dialog_text_present(items, FULL_TEAM_DIALOG_TEXT):
            human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
            time.sleep(0.3)  # 等待提示框关闭
            # 自动对话框路径保留的小地图先补关：补人/重试需要干净界面
            _close_kept_claim_map(win)
            if allow_fill:
                log("[五倍] 领取被拒：队伍人数不足，进入监控补人循环", "WARN")
                # 人满才返回；非队长不返回（保持模式）。未组队时允许
                # 监控首次检查内自动创建（自动对话框模式跳过预监控）。
                _monitor_team_and_fill(
                    win, create_if_missing=create_team_if_missing)
                return False, "队伍已补齐（监控循环判定），下轮重试领取", None
            log("[五倍] 领取被拒：队伍人数不足（检查队伍开关关闭，不补人）", "WARN")
            return False, "队伍人数不足，领取被拒（未开启检查队伍开关）", None
        new_task = task_tracker.has_new_task_in(
            items, img_np, TASK_TITLE, TASK_FALLBACK_TEXTS, pre_sig)
        same_task_ack = False
        if not new_task and allow_existing and pre_sig is not None \
                and task_tracker.has_task_in(items, img_np, TASK_TITLE,
                                             TASK_FALLBACK_TEXTS):
            # 替换/重领场景：领取已受理但游戏再次发放同文案任务（锁妖网/
            # 奎木狼等任务文案固定，签名不变 → has_new_task_in 永不确认；
            # 旧逻辑空耗 CLAIM_VERIFY_WAIT_STALE 后误判领取失败——2026-11-22
            # 实机连续 3 轮误判替换失败、终止五倍，用户实报）。直接信号：
            # 领取选项已消失（点击被受理，对话框转入收尾页）+ 收尾对话框
            # 在场（受理后必弹）。缓存点击未点中时选项仍在，不走本分支
            # （由下方识别补点兜底）。
            dlg_score_ack = dialog_frame_score(img)
            if _find_claim_option(items, img_np) is None \
                    and dlg_score_ack >= DIALOG_FRAME_THRESHOLD:
                new_task = True
                same_task_ack = True
                confirm_dlg_score = dlg_score_ack
        if not new_task and manual_nav and polls >= 2 \
                and _find_claim_option(items, img_np) is None \
                and not task_tracker.has_task_in(
                    items, img_np, TASK_TITLE, TASK_FALLBACK_TEXTS) \
                and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD \
                and not _dialog_text_present(items, FULL_TEAM_DIALOG_TEXT):
            # 兼容无快捷寻路（用户 2026-11-23）：无任务追踪 + 领取选项
            # 已消失 + 收尾对话框在场 = 领取已受理。任务不会进追踪，
            # 主循环随后打开任务栏读取降魔任务并手动寻路。
            new_task = True
            log("[五倍] 无任务追踪：领取选项已消失、收尾对话框在场，"
                "按领取成功处理（走任务栏手动寻路）", "SYS")
        if new_task:
            found_frame = (items, img_np)
            t_confirm = t_cap
            confirm_polls = polls
            if same_task_ack:
                # 领取已受理、任务文案未变：按成功返回，run_loop 跳过
                # 「替换未生效」失败计数（_claim_same_task_ack），下轮
                # 距本次领取满 REPLACE_INTERVAL 秒再替换（2026-10-29 规则）
                _claim_same_task_ack = True
                _claim_confirm_dlg_score = confirm_dlg_score  # 同帧取消收尾框
                log("[五倍] 替换领取已受理（领取选项已消失、收尾对话框在场），"
                    "任务文案未变化——游戏再次发放同类任务，"
                    f"下轮按 {REPLACE_INTERVAL}s 间隔继续替换", "WARN")
            else:
                # 全帧模板分：确认帧里是否已有收尾对话框（同帧取消可行性）。
                # 领取选项文案仍在说明领取对话框尚未关闭（模板分来自它）——
                # 不启用同帧取消，交窗口轮询等收尾对话框出现
                confirm_dlg_score = dialog_frame_score(img)
                claim_option_still = _dialog_text_present(items, CLAIM_DIALOG_OPTION)
                _claim_confirm_dlg_score = None if claim_option_still \
                    else confirm_dlg_score  # 供 run_loop 同帧取消
            break
        if used_cached and _find_claim_option(items, img_np) is not None:
            # 缓存坐标没点中（选项还在）：清缓存回退识别路径，下一轮
            # 重新学习；同帧识别补点只点不学——此帧可能处于选项按下/
            # 对话框过渡渲染态，重新计算的中心会落到相邻选项行
            # （同修罗 2026-11-22 实机教训）
            app_utils.fixed_pos_clear(f"option_{CLAIM_DIALOG_OPTION}")
            log("[五倍] 缓存坐标未点中领取选项（选项仍在），"
                "清除缓存改识别补点", "WARN")
            _click_claim_option(win, items, img_np, learn=False)
        _claim_verify_wait(win, pre_sig, t_opt, polls)
    if found_frame is not None:
        # 观测（[领取计时]，临时埋点）：确认帧截帧延迟 = 任务渲染延迟上界；
        # 模板分≥阈值说明收尾对话框已在确认帧内（同帧取消可省重截+OCR）。
        # 数据收集完成后删除
        if t_confirm is not None:
            log(f"[五倍][领取计时] 确认帧 @选项点击后 {t_confirm - t_opt:.2f}s"
                f"（轮询 {confirm_polls}，确认总耗时 {time.time() - t_opt:.2f}s，"
                f"确认帧对话框模板分={confirm_dlg_score:.3f}，"
                f"确认帧含领取选项={'是' if claim_option_still else '否'}）",
                "INFO")
        return True, "五倍任务已领取", found_frame
    # 校验窗口内任务未进追踪：缓存坐标点击没有换来任务（可能点到相邻
    # 选项/对话框未开）→ 清除缓存，下一轮走识别路径重新学习；重走发放
    # 的补判成功也不保留未经确认的缓存坐标（同修罗 2026-11-22 实机）
    if used_cached:
        app_utils.fixed_pos_clear(f"option_{CLAIM_DIALOG_OPTION}")
        log("[五倍] 缓存坐标点击后任务未进追踪，已清除领取选项缓存"
            "（下一轮识别重学）", "WARN")
    # 未检索到：小地图重走领取点坐标后再次检索（修罗同款，用户
    # 2026-10-09 确认：重走可能触发任务渲染，不直接判失败）。
    # 原 Alt+C 飞行重查已移除——多余逻辑。
    # 已在领取点坐标（小地图寻路目标 ±WALK_ARRIVE_TOLERANCE）时跳过
    # 重走：点击同一点不会产生位移，只会白付开图/关图/寻路 ~4s
    # （2026-11-22 实机 18:39：角色 90,84 就在目标 91,84，仍先开小地图
    # 移动一轮——用户实报「实际已经在坐标了」）。
    pos_last = game_map.read_map_position(win, img=img) if img is not None else None
    moved = False
    if game_map.is_at_position(pos_last, BAOXIANGGUO,
                               BAOXIANG_CLAIM_COORD[0],
                               BAOXIANG_CLAIM_COORD[1],
                               WALK_ARRIVE_TOLERANCE):
        log(f"[五倍] 已在领取点坐标（{pos_last}），跳过重走领取点", "INFO")
    else:
        ok2, info2 = _relocate_to_claim_spot(win)
        if not ok2:
            log(f"[五倍] {info2}", "WARN")
        else:
            moved = True
    if moved and task_tracker.has_new_task(win, TASK_TITLE,
                                           TASK_FALLBACK_TEXTS, pre_sig):
        log("[五倍] 重走领取点后新任务已出现在追踪面板", "SYS")
        return True, "五倍任务已领取", None
    # 重走后仍无：不再重试，直接失败（下一轮 has_task 检查兜底，
    # 任务若随后渲染出现会以续跑方式被拾起）
    try:
        titles = [t["title"] for t in task_tracker.read_tasks(win)]
        log(f"[五倍] 验证失败，追踪面板当前标题: "
            f"{' / '.join(titles) if titles else '(无标题行)'}", "WARN")
    except Exception:
        pass
    return False, "已点击领取选项，但任务追踪中未检测到任务（重走领取点后仍无）", None


# ---- 兼容无快捷寻路：无任务追踪时打开任务栏手动寻路（用户 2026-11-23）----
MANUAL_TASK_MAX_ROUNDS = 10      # 单次领取最多手动战斗轮次（黄袍最多 5 轮）
MANUAL_TEMPLATE_WAIT = 3.0       # 到达后找任务模板的首个窗口（秒）。用户
                                 # 2026-11-24 规则：导航返回时人物已停稳，
                                 # 模板要么已在场要么永不出现（目标点在地图
                                 # 边缘时游戏不渲染），长窗（原 12s）只是
                                 # 白等；窗口内没有即转 Alt+A 复查 + 名字
                                 # OCR 兜底（对话框在场时主循环会延长处理）
MANUAL_TEMPLATE_REUSE_WAIT = 5.0  # 击杀未完成时复用上次命中模板的直接尝试窗口
MANUAL_TEMPLATE_POLL = 0.5
MANUAL_BATTLE_START_TIMEOUT = 6.0
MANUAL_BATTLE_TIMEOUT = 300.0    # 手动回合等战斗结束（战斗线程自动操作）
MANUAL_XJ_USE_WAIT = 2.0         # 右键显形镜后等对话框/模板的起始等待
MANUAL_CAND_WAIT = 1.5           # 点候选后等对话/战斗窗口（秒，对齐修罗
                                 # MARKER_DIALOG_WAIT）：首轮扫模板用短窗
MANUAL_CAND_WAIT_ALT = 3.5       # Alt+A/走开重扫/名字兜底的候选窗口（秒，
                                 # 对齐修罗 MARKER_DIALOG_WAIT+2）
MANUAL_NAME_MAX_CLICKS = 4       # 名字兜底总点击次数上限（重扫后累计；与
                                 # 修罗统一，用户 2026-12-14 定）
MANUAL_NAME_BUDGET = 30.0        # 名字兜底总耗时上限（秒；走动等待累计，
                                 # 与修罗统一，用户 2026-12-14 定）
MANUAL_ALT_KEY = "a"             # Alt+A 隐藏界面（同修罗手动寻路兜底）
MANUAL_ALT_RECHECK_WAIT = 2.0    # Alt+A 后复查任务模板的短窗（秒）
_manual_xj_spot_confirmed = False  # 显形镜本处已确认目标（白龙马对话框文案
                                   # 命中或任务按钮已找到）：失败后不再换另
                                   # 一处重复用镜（修罗「看打对话框=目标已
                                   # 确认」规则同款，用户 2026-12-14）
# ---- 到达后模板/名字都找不到：走开拉开视角再重扫（用户 2026-12-03
#      修罗规则；2026-12-14 五倍手动寻路对齐）----
# 手动寻路点击的地图点就是任务坐标本身，客户端会走到坐标格上（导航的
# 到达判定只是我们的检查，不会提前停）。地图边缘的目标不渲染任务小牌
# （用户 2026-11-24 确认的任务设计）——没有模板 = 目标在地图顶部/底部；
# 人物本体+坐骑特效也可能压在目标上，模板与名字都找不到。
# 走开优先按地图坐标轻推目标旁 6 格（2026-12-04 修罗实机：贴边时屏幕大
# 步点被相机钳制放大数倍——260px 实走 16+ 格；开图/标定/悬停校验/点击
# 复用 map_nav.start_navigation，距离精确），方向按修罗原顺序
# （右/左/+y/-y）。特殊地图/开图失败才退回 ±90px 水平屏幕步点。
STEP_ASIDE_NUDGE_CELLS = 6    # 轻推距离（格；沿目标所在行/列偏移）
STEP_ASIDE_NUDGE_DIRS = ((STEP_ASIDE_NUDGE_CELLS, 0),
                         (-STEP_ASIDE_NUDGE_CELLS, 0),
                         (0, STEP_ASIDE_NUDGE_CELLS),
                         (0, -STEP_ASIDE_NUDGE_CELLS))  # 右/左/+y/-y（同修罗）
STEP_ASIDE_STEPS = ((90, 0), (-90, 0))  # 屏幕兜底步点（只小幅水平：上下
                                        # 方向在贴边钳制下会被放大数倍）
STEP_ASIDE_BOUNDS = (460, 120, 1260, 720)  # 步点允许范围（避开追踪面板/标题/底栏）
STEP_ASIDE_NEAR = 12          # 触发距离（格；到达容差 10 + 2 余量）
STEP_ASIDE_DRIFT_MAX = STEP_ASIDE_NEAR + STEP_ASIDE_NUDGE_CELLS  # 走开后
                              # 离目标超过该距离 = 已走过头（目标多半出屏），
                              # 不重扫、换下一个方向
STEP_ASIDE_MAX = 4            # 每次回合最多走开次数（四个方向各一次）
STEP_ASIDE_SETTLE = 4.0       # 等人物走完的上限（秒）
STEP_ASIDE_POLL = 0.3         # 走位轮询间隔（秒，位置 OCR ≈0.1-0.2s/次）
_STEP_ASIDE_BATTLE = "走开重扫途中进入战斗"  # 哨兵：调用方等战斗结束按原流程
                                           # 收尾（白龙马任务无暗雷，用户
                                           # 2026-12-14：出现战斗即任务战斗）


def _manual_phase(msg):
    log(f"[五倍][手动] {msg}", "SYS")


def _manual_close_task_panel(win):
    """关闭任务栏（手动寻路读取后收尾；失败仅记日志，不阻断寻路）。"""
    ok, info = task_panel.close_task_panel(win)
    if not ok:
        log(f"[五倍][手动] 关闭任务栏失败: {info}", "WARN")
    return ok


def _manual_navigate(win, map_name, coord):
    """手动寻路到目标地图坐标；组号队员血蓝 pass 在位移启动后插队。"""
    _manual_phase(f"寻路 → {map_name} {tuple(coord)}")
    debug_overlay.set_phase("手动寻路")
    ok, info = map_nav.navigate_to_map_coordinate(
        win, map_name, coord[0], coord[1],
        log_fn=lambda m: log(f"[五倍][手动] {m}", "INFO"),
        on_walk_start=lambda: _manual_walk_start(win))
    if not ok:
        return False, f"手动寻路失败: {info}"
    _manual_phase(f"寻路到达 {map_name} {tuple(coord)}")
    return True, info


def _manual_wait_battle_end(win):
    """手动回合等战斗结束（战斗线程自动操作）；轮回司判失败。"""
    ok, info = _wait_battle_end(win, timeout=MANUAL_BATTLE_TIMEOUT)
    if not ok:
        return False, info
    pos = None
    for _ in range(3):
        pos = game_map.read_map_position(win)
        if pos is not None:
            break
        time.sleep(0.5)
    if pos is not None and team.is_in_lunhuisi(pos):
        return False, f"战斗后落在轮回司（{pos[0]}[{pos[1]},{pos[2]}]），判定失败"
    return True, "战斗已结束（手动寻路回合）"


def _manual_wait_battle_start(win):
    """点开打选项后等战斗场景出现。"""
    deadline = time.time() + MANUAL_BATTLE_START_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is not None and is_in_battle_frame(img):
            return True
        time.sleep(0.5)
    return False


def _manual_close_block_dialog(win, items, img_np):
    """候选误点阻塞对话框：有选项点选项、无选项点屏关闭；返回是否已处理。"""
    for text, opt, label in XJ_BLOCK_DIALOGS:
        if not _dialog_text_present(items, text):
            continue
        if opt is None:
            if time.time() - dc_last_center_click_at() >= XIANXINGJING_XJ_CLICK_GUARD:
                _click_screen_center(win, times=1, prefix="五倍")
                _manual_phase(f"候选点中「{label}」对话框（无选项），"
                              f"已点屏幕中间关闭")
            return True
        pt, _ = _find_xj_block_option(items, img_np, opt)
        if pt is not None:
            human_click(win, pt[0], pt[1])
            _manual_phase(f"候选点中「{label}」对话框，"
                          f"已点击选项「{opt}」关闭")
            return True
    return False


def _manual_target_names(rec):
    """手动回合的目标名列表（OCR 名字兜底用；五倍任务栏已知完整目标）。

    用户 2026-11-24：五倍任务面板知道目标完整名字（智慧魔尊 / 白龙马 /
    黄袍怪三种写法 / 奎木狼（奎星归位））。黄袍怪三种写法（黄袍怪/变态的黄袍怪/
    愤怒的黄袍怪）是同一只怪：黄袍多轮任务一律额外接受短名「黄袍怪」
    （目标解析缺失时也保留该兜底），防任务文案与世界名字前缀不一致。
    """
    rec = rec or {}
    target = (rec.get("target") or "").strip()
    names = [target] if target else []
    if rec.get("kind") == demon_task.KIND_HUANGPAO and "黄袍怪" not in names:
        names.append("黄袍怪")
    return names


def _manual_retry_fight_from_dialog(win, attempts=2):
    """开打对话框已出现（目标已确认）：就当前对话框重试开打直到进战斗。

    用户 2026-12-03 修罗规则同款（2026-12-14 五倍手动寻路对齐）：点任务
    模板/名字出现开打对话框（看打/证明实力/消灭它），目标就一定是对的，
    不得再尝试其他模板/名字候选。点击偶发未生效（对话框仍在）时在同一
    对话框上重试，最多 attempts 次；仍不进战斗按本轮失败返回。
    返回 (ok, info)：ok=True 为战斗已结束。
    """
    global _fight_via_kanda
    for _ in range(attempts):
        img = win.capture(force_activate=False)
        if img is not None and is_in_battle_frame(img):
            _fight_via_kanda = True
            return _manual_wait_battle_end(win)
        if img is not None \
                and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items, img_np = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            if _handle_fight_dialog(win, items, img_np):
                _fight_via_kanda = True
            else:
                time.sleep(0.5)
                continue
        if _manual_wait_battle_start(win):
            return _manual_wait_battle_end(win)
    return False, "开打对话框已确认目标，但点击后未进入战斗"


def _manual_try_task_points(win, pts, preferred_pt=None, source="任务模板",
                            window=None, budget=None):
    """逐个点击任务点候选，直到触发战斗/开打对话。返回 (ok, info, 命中点)。

    pts: [(score, cx, cy)]；source 仅用于日志文案（任务模板 / 名字）。
    行为与原 _manual_template_fight 内联候选循环一致（2026-11-23）：
    续杀时上一杀命中的点最近的候选排最前；误点阻塞对话框按
    XJ_BLOCK_DIALOGS 关闭后换下一候选；每候选窗口默认 MANUAL_CAND_WAIT
    （与修罗 MARKER_DIALOG_WAIT 对齐；window 传入时按指定窗口——Alt+A/
    走开重扫/名字兜底用 MANUAL_CAND_WAIT_ALT=3.5s）。budget 为整批候选
    的总截止时间（名字兜底 4 次/30s 用）。开打对话框出现即目标已确认
    （修罗同款）：选项点击失败/未进战斗时只在该对话框重试，不再换下一
    候选。命中点供续杀复用。
    """
    global _fight_via_kanda, _manual_xj_spot_confirmed
    if not pts:
        return False, f"{source}候选为空", None
    cand_wait = window if window is not None else MANUAL_CAND_WAIT
    if preferred_pt is not None:
        # 续杀复用：上一杀命中的点最近的候选排最前，错误候选后置
        # （仍保留兜底尝试）
        px, py = preferred_pt
        pts = sorted(pts, key=lambda q: (q[1] - px) ** 2 + (q[2] - py) ** 2)
    _manual_phase(f"识别到{source} {len(pts)} 处候选"
                  + ("（优先复用上次命中点）" if preferred_pt else ""))
    for i, (_score, cx, cy) in enumerate(pts, 1):
        if budget is not None and time.time() >= budget:
            _manual_phase(f"{source}候选点击达到时间上限，停止")
            break
        human_click(win, cx, cy)
        move_away(win)
        _manual_phase(f"已点击{source}候选 {i}/{len(pts)} @({cx},{cy})")
        cand_deadline = time.time() + cand_wait
        block_clicked_at = 0.0
        while time.time() < cand_deadline:
            img2 = win.capture(force_activate=False)
            if img2 is None:
                time.sleep(0.5)
                continue
            if is_in_battle_frame(img2):
                _fight_via_kanda = True
                ok, info = _manual_wait_battle_end(win)
                return ok, info, (cx, cy)
            items2, img_np2 = game_map.ocr_region(
                img2, task_tracker.DIALOG_REGION)
            if _xj_fight_dialog_open(items2):
                # 开打对话框=目标已确认（修罗同款；显形镜腿据此失败后
                # 不再换另一处重复用镜，其他腿不消费该标志）
                _manual_xj_spot_confirmed = True
                if _handle_fight_dialog(win, items2, img_np2):
                    _fight_via_kanda = True
                    if _manual_wait_battle_start(win):
                        ok, info = _manual_wait_battle_end(win)
                        return ok, info, (cx, cy)
                # 目标已确认：就当前对话框重试开打，不再换下一候选
                ok, info = _manual_retry_fight_from_dialog(win)
                return ok, info, ((cx, cy) if ok else None)
            if _manual_close_block_dialog(win, items2, img_np2):
                block_clicked_at = time.time()
                cand_deadline = time.time() + cand_wait
                time.sleep(0.5)
                continue
            if block_clicked_at:
                if time.time() - block_clicked_at < XJ_BLOCK_CLOSE_WAIT:
                    time.sleep(0.5)
                    continue
                break  # 阻塞对话框已关闭：换下一候选
            time.sleep(0.5)
        _manual_phase(f"候选 {i}/{len(pts)} 未触发战斗，继续下一候选")
    return False, f"{source}候选全部点击后未触发战斗", None


def _manual_wait_step_movement(win, start_pos):
    """等走位结束：位置先出现变化、再连续两次相同即站定。

    返回 (状态, 最新位置)，状态 "settled"/"moved"/"stuck"/"battle"。
    start_pos 为点击前的地图位置；None 时按两帧位置相同判站定（无法
    判定是否移动，宁可多等一帧）。战斗线程确认战斗中立即返回 "battle"
    ——白龙马任务无暗雷（用户 2026-12-14），出现战斗即任务战斗，由
    调用方等战斗结束收尾（修罗同款等待，处置见 _manual_step_aside_rescan）。
    """
    deadline = time.time() + STEP_ASIDE_SETTLE
    last = start_pos
    moved = start_pos is None
    while time.time() < deadline:
        time.sleep(STEP_ASIDE_POLL)
        if battle_watch_in_battle():
            return "battle", last
        pos = game_map.read_map_position(win)
        if pos is None:
            continue
        if start_pos is not None \
                and (pos[1], pos[2]) != (start_pos[1], start_pos[2]):
            moved = True
        if moved and pos == last:
            return "settled", pos
        last = pos
    return ("moved" if moved else "stuck"), last


def _manual_nudge_aside_via_map(win, dest, cur, attempt):
    """按地图坐标在目标旁 6 格处点地图点轻推（修罗 2026-12-04 实机修正）。

    贴边时相机被钳制、人物不在屏幕中心，屏幕偏移换算的世界距离会被放大
    （实测 260px 步点实走 16+ 格，目标移出画面）。这里直接点地图坐标
    「目标旁 6 格」：开图/标定/悬停校验/点击全部复用 map_nav.start_navigation。
    方向按修罗原顺序（右/左/+y/-y）。
    返回 (状态, 位置, 描述)：状态 "settled"/"moved"/"stuck"/"battle"；
    不可用返回 (None, None, "")——特殊地图（洞内无小地图）或开图/点击
    失败，调用方回退屏幕步点。
    """
    map_name, tx, ty = dest
    if map_nav.special_map_entry(map_name) is not None:
        return None, None, ""
    dx, dy = STEP_ASIDE_NUDGE_DIRS[attempt % len(STEP_ASIDE_NUDGE_DIRS)]
    nx, ny = tx + dx, ty + dy
    ok, info, _pt = map_nav.start_navigation(
        win, map_name, nx, ny,
        log_fn=lambda m: _manual_phase(m),
        # trusted 直点：轻推点容差大（差 1-2 格无所谓），只做一次悬停
        # 校验、浮层不出也直接点；标定刚由本轮寻路验证/缓存过
        trusted=True)
    if not ok:
        _manual_phase(f"按 ({nx},{ny}) 点地图轻推失败（{info}），回退屏幕步点")
        return None, None, ""
    # 轻推后地图保持打开（start_navigation 只点图不等到达）：走完必须
    # 关闭，残留地图会盖住后续模板/名字识别；异常同样收尾
    try:
        state, pos = _manual_wait_step_movement(win, cur)
    finally:
        game_map.close_maps(win, quiet=True)
    return state, pos, f"地图点 ({nx},{ny})"


def _manual_screen_step_aside(win, cur, attempt):
    """屏幕步点走开（兜底）：小幅水平右键（左右 ±90px）。

    仅在地图坐标轻推不可用时使用（特殊地图/开图失败）。贴边钳制下
    屏幕偏移的世界距离可能被放大数倍，故只用 ±90px 水平小幅，不用大
    偏移和上下方向（2026-12-04 修罗龙窟七层教训）。
    """
    dx, dy = STEP_ASIDE_STEPS[attempt % len(STEP_ASIDE_STEPS)]
    sx, sy = SCREEN_CENTER_POS[0] + dx, SCREEN_CENTER_POS[1] + dy
    left, top, right, bottom = STEP_ASIDE_BOUNDS
    if not (left <= sx <= right and top <= sy <= bottom):
        return "stuck", None, ""
    human_click(win, sx, sy, button="secondary")
    move_away(win)
    state, pos = _manual_wait_step_movement(win, cur)
    return state, pos, f"步点 ({sx},{sy})"


def _manual_name_ocr_fight(win, names, preferred_pt=None,
                           log_prefix="任务模板未命中，OCR 名字兜底",
                           edge_hint=None):
    """OCR 世界区目标名 → 逐候选点击开打（Alt+A/走开重扫共用）。

    黄字过滤：只点怪名标签（玩家名/称谓不是黄色），再按角色名标签屏幕
    位置判地图上/下边，只在该半边选择（过滤为空不点击、不跨中线回退，
    2026-12-10 约定；用户 2026-12-14：例如目标在地图下边就过滤掉上半
    屏）。edge_hint：走开后角色回中、锚点判不出边时沿用走开前判定的
    地图边，半屏过滤不因走开失效。战斗/对话框在场时跳过（点击会点到
    对话文字）。返回 (ok, info, hit)；未找到候选时 ok=False、info 说明
    原因。
    """
    names = [n for n in (names or ()) if n]
    if not names:
        return False, "无目标名", None
    img = win.capture(force_activate=False)
    pts = []
    edge = None
    if img is not None and not is_in_battle_frame(img) \
            and dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
        pts = world_target.find_named_points(img, names, yellow_only=True)
        if pts:
            anchor = world_target.player_anchor(win, img=img)
            edge = world_target.player_map_edge(
                anchor[1] if anchor else None)
            if edge is None:
                edge = edge_hint
            if edge is not None:
                pts = world_target.order_edge_points(pts, edge)
    edge_tag = ""
    if edge is not None:
        edge_tag = f"（地图{'下边' if edge == 'bottom' else '上边'}优先）"
    _manual_phase(f"{log_prefix} {names} → "
                  f"{len(pts)} 处候选{edge_tag}"
                  f"{'：' + '、'.join(t for t, _ in pts) if pts else ''}"
                  + (f"（最多点击 {MANUAL_NAME_MAX_CLICKS} 个）"
                     if len(pts) > MANUAL_NAME_MAX_CLICKS else ""))
    if not pts:
        return False, "名字 OCR 兜底亦未找到目标", None
    # 名字兜底与修罗统一：最多点击 4 次、总耗时 30s（用户 2026-12-14 定）
    pts = pts[:MANUAL_NAME_MAX_CLICKS]
    return _manual_try_task_points(
        win, [(0.0, pt[0], pt[1]) for _txt, pt in pts],
        preferred_pt, source="名字", window=MANUAL_CAND_WAIT_ALT,
        budget=time.time() + MANUAL_NAME_BUDGET)


def _manual_step_aside_rescan(win, dest, names):
    """到达后模板/名字都未命中：按地图边走开拉开视角，重扫模板 → OCR 名字。

    用户 2026-12-03 修罗规则、2026-12-14 五倍手动寻路对齐：没有任务
    模板说明目标一定在地图顶部或底部（边缘目标不渲染任务小牌），且手动
    寻路会走到任务坐标格上，人物本体/坐骑特效压住目标（白龙马 NPC/
    任务按钮/击杀目标）时模板与名字都找不到。先读 HUD 确认人物确实停在
    目标坐标附近（±STEP_ASIDE_NEAR 格，容差外不浪费走位），再按地图坐标
    轻推 6 格（方向按修罗原顺序 右/左/+y/-y；特殊地图/开图失败退回屏幕
    ±90px 水平右键），等走完重扫任务模板、找不到再 OCR 目标名（显形镜腿
    即「白龙马」；同样按地图边只取半屏候选），命中即按原开打流程处理。
    走过头（离目标 > NEAR+6 格）不重扫，换方向。走开途中入战斗：返回
    _STEP_ASIDE_BATTLE 哨兵，调用方等战斗结束按原流程收尾（白龙马任务无
    暗雷，用户 2026-12-14：战斗即任务战斗）。
    返回 (ok, info, hit)；未走开返回 (False, "", None)。
    """
    if dest is None:
        return False, "", None
    map_name, tx, ty = dest
    pos = None
    for _ in range(2):
        pos = game_map.read_map_position(win)
        if pos is not None:
            break
        time.sleep(0.3)
    if pos is None:
        return False, "", None
    _base, layer = map_nav.parse_navigate_target(map_name)
    same_map = (str(pos[0]).strip() == layer) if layer is not None \
        else map_nav.names_match(pos[0], map_name)
    if not same_map:
        return False, "", None
    if max(abs(pos[1] - tx), abs(pos[2] - ty)) > STEP_ASIDE_NEAR:
        return False, "", None
    # 地图边（角色名标签屏幕位置）：供 OCR 半屏过滤（走开后锚点判不出边
    # 时沿用这里判定的边；用户 2026-12-14：底部目标过滤掉上半屏）
    frame0 = win.capture(force_activate=False)
    anchor = world_target.player_anchor(win, img=frame0) \
        if frame0 is not None else None
    anchor_y = anchor[1] if anchor else None
    edge = world_target.player_map_edge(anchor_y)
    if edge is not None:
        _manual_phase(f"目标在地图{'下边' if edge == 'bottom' else '上边'}"
                      f"（角色名标签 y={anchor_y}），名字候选只取该半屏")
    cur = pos
    attempts = 0
    for attempt in range(STEP_ASIDE_MAX):
        img = win.capture(force_activate=False)
        if img is None:
            return False, "", None
        if is_in_battle_frame(img):
            return False, _STEP_ASIDE_BATTLE, None
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            return False, "", None
        attempts += 1
        state, moved_pos, how = _manual_nudge_aside_via_map(win, dest, cur,
                                                            attempt)
        if state is None:
            # 地图轻推不可用（特殊地图/开图失败）：小幅屏幕步点兜底
            state, moved_pos, how = _manual_screen_step_aside(win, cur, attempt)
        if state == "battle":
            # 白龙马任务无暗雷（用户 2026-12-14）：出现战斗即任务战斗，
            # 交调用方等战斗结束收尾（不能按未命中继续 Alt+A/点名字）
            return False, _STEP_ASIDE_BATTLE, None
        cur = moved_pos or cur
        if state == "stuck":
            _manual_phase(f"{how or '步点'} 未走动，换下一个方向")
            continue
        drift = max(abs(cur[1] - tx), abs(cur[2] - ty))
        if drift > STEP_ASIDE_DRIFT_MAX:
            # 走过头（贴边钳制/绕路）：目标多半已出屏，重扫只会点到
            # 满屏其他目标，换方向回到目标旁再重扫（2026-12-04 教训）
            _manual_phase(f"走开后离目标 {drift} 格"
                          f"（>{STEP_ASIDE_DRIFT_MAX}），目标可能已出屏，"
                          f"换下一个方向", "WARN")
            continue
        _manual_phase(f"模板未识别（目标在顶部/底部边缘或被人物遮挡），"
                      f"已走开（{how}，当前位置 {cur}），重扫目标")
        img2 = win.capture(force_activate=False)
        if img2 is not None and not is_in_battle_frame(img2) \
                and dialog_frame_score(img2) < DIALOG_FRAME_THRESHOLD:
            bgr = cv2.cvtColor(np.asarray(img2), cv2.COLOR_RGB2BGR)
            pts = game_map.match_frame_all(
                bgr, XIANXINGJING_TASK_ICON,
                threshold=XIANXINGJING_BTN_THRESHOLD)
            if pts:
                _manual_phase(f"走开后重扫到任务模板 {len(pts)} 处候选")
                ok, info, hit = _manual_try_task_points(
                    win, pts, window=MANUAL_CAND_WAIT_ALT)
                if ok:
                    return ok, info, hit
        # 走开后位置已变：不传续杀命中点（旧点作序已无意义）；
        # 半屏过滤沿用走开前判定的地图边（走开后角色回中，锚点可能
        # 判不出边——用户 2026-12-14：底部目标过滤掉上半屏）
        ok, info, hit = _manual_name_ocr_fight(
            win, names, log_prefix="走开后重扫 OCR 名字兜底",
            edge_hint=edge)
        if ok:
            return ok, info, hit
        _manual_phase(f"走开后重扫未命中（{info}）")
    return False, f"走开 {attempts} 次后仍未找到可点击的任务目标", None


def _manual_coord_screen_fight(win, map_name, coord, preferred_pt=None):
    """特殊地图按任务坐标反查屏幕点点击开打（模板/名字都被遮挡时兜底）。

    用户 2026-11-24：目标名字可能被其他名字叠绘挡住（OCR 读不出）、任务
    小牌在地图边缘也不渲染，按任务栏给的目标坐标反查当前画面屏幕点直接
    点击。仅有描边锚点模型的特殊地图（莲花洞/波月洞/火云洞/金兜洞）可用；
    点击点在坐标点基础上已上移 25px 落到角色本体。必须在 Alt+A 之前调用
    （隐藏界面后 HUD 坐标读不到）。
    返回 (ok, info, 命中点或 None)。
    """
    if not map_name or not coord:
        return False, "无任务坐标", None
    if map_nav.special_map_entry(map_name) is None:
        # 普通地图没有描边锚点模型：属预期（走 Alt+A/名字兜底），不刷日志
        return False, "非特殊地图", None
    pt = map_nav.special_coord_screen_point(
        win, map_name, coord[0], coord[1],
        emit=lambda m: _manual_phase(m))
    if pt is None:
        return False, "坐标反查不可用（非特殊地图/无锚点模型/位置不可读）", None
    _manual_phase(f"按任务坐标 {tuple(coord)} 反查屏幕点 {pt} 点击")
    return _manual_try_task_points(
        win, [(0.0, pt[0], pt[1])], preferred_pt, source="坐标点",
        window=MANUAL_CAND_WAIT_ALT)


_MANUAL_WALK_GUARD = WalkGuard()  # 手动寻路收尾点屏的站定判定（CLAUDE.md 规则 13）


def _manual_release_alt(win):
    """右键点击屏幕中间释放 Alt+A（先确认人物站定，同修罗 _click_screen_center_safe）。

    用户 2026-12-03：Alt+A 隐藏界面后的释放操作是右键点平面中间
    （左键点屏不会恢复隐藏界面）。隐藏界面状态下位置文字区可能不可读：
    WalkGuard 返回 None（无法判断）按未寻路放行；超时同样放行——失败
    收尾的点击即便打断寻路也不影响后续重新寻路，但不主动在行走中
    取消寻路（规则 13）。
    """
    deadline = time.time() + 4.0
    frame = win.capture(force_activate=False)
    while True:
        state = _MANUAL_WALK_GUARD.walking(win, frame) \
            if frame is not None else None
        frame = None
        if state is not True or time.time() >= deadline:
            break
        time.sleep(0.3)
        frame = win.capture(force_activate=False)
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1],
                button="secondary")
    move_away(win)
    _manual_phase("已右键点击屏幕中间释放 Alt+A")


def _manual_template_fight(win, preferred_pt=None, wait=None,
                           expect_bailongma=False, target_names=None,
                           target_map=None, target_coord=None):
    """到达后按白龙马任务模板开打（多候选逐一尝试，同显形镜逻辑）。

    已在战斗 → 等结束；白龙马/普通对话框 → 点屏推进关闭；找白龙马任务
    模板全部候选 → 逐一点击 → 开打对话（点开打选项）或直接进战斗 →
    等战斗结束。误点阻塞对话框按 XJ_BLOCK_DIALOGS 关闭后换下一候选。

    模板窗口内始终未出现模板/战斗 → 特殊地图按任务坐标反查屏幕点点击
    （target_map/target_coord，用户 2026-11-24：名字被其他名字叠绘挡住
    时 OCR 读不出、任务小牌在地图边缘也不渲染；反查要读 HUD 坐标，必须
    在 Alt+A 之前做）→ 没中先走开拉开视角重扫（_manual_step_aside_
    rescan，用户 2026-12-03 修罗规则、2026-12-14 五倍对齐：人物压住目标
    时模板/名字都找不到——按地图坐标轻推 6 格（方向同修罗）、特殊地图
    退回 ±90px 水平步点，重扫任务模板后 OCR 目标名）→ 仍无再 Alt+A
    隐藏界面后短窗复查
    模板 → 仍无 → OCR 世界区目标名兜底（target_names，点击名字上方
    40px——名字渲染在角色下方），逐候选点击。全部失败才判失败，且已按过
    Alt+A 时右键点击屏幕中间释放（用户 2026-12-03；同修罗手动寻路失败
    路径）。

    target_map/target_coord 同时用于特殊地图坐标反查与走开重扫的目标
    坐标（用户 2026-12-14：五倍各任务都有特殊地图，显形镜腿也要反查；
    镜点就是人物站位，反查点击落在人物附近，失败由重扫兜底）。

    expect_bailongma：显形镜用镜后的腿。命中白龙马对话框文案后先找模板
    （用户 2026-12-14 规则，与修罗手动寻路找目标逻辑一致）：任务按钮在
    对话框文字上方可见时直接点击开始对话，找不到（被文字遮挡/尚未渲染）
    才点屏幕中间关闭遮挡文字。标准对话框在场但未命中白龙马文案 = 本处
    是剧情幌子点（无怪，用户 2026-11-24 13:39 金兜洞实机「有高僧自东土
    大唐而来…」）——不再点屏推进、不空等模板窗，连续 2 帧确认（防单帧
    OCR 截断把真白龙马误判成剧情页）后点屏关闭对话框（保证后续寻路点击
    不被吞）并判本处失败，调用方立即换下一处。
    命中白龙马文案或找到任务按钮 = 本处目标已确认（_manual_xj_spot_
    confirmed，修罗看打确认规则同款）：不再换另一处重复用镜。

    preferred_pt：上一次命中战斗的模板点（元组坐标）。多候选同屏时
    只有一个能正确触发战斗；续杀时把离该点最近的候选排到最前，直接
    复用正确模板，不再先点错误候选（用户 2026-11-23）。仍保留全量
    兜底：最近候选失败会继续尝试其余候选。

    target_names：任务栏已知的完整目标名（OCR 名字兜底用）；显形镜腿
    传「白龙马」。缺省不做名字兜底（保持旧行为）。
    返回 (ok, info, 命中点或 None)；命中点供续杀复用。
    """
    global _fight_via_kanda, _manual_xj_spot_confirmed
    deadline = time.time() + (wait or MANUAL_TEMPLATE_WAIT)
    block_clicked_at = 0.0
    xj_dialog_miss = 0  # 用镜后非白龙马对话框帧数（expect_bailongma 腿）
    tpl_first_tried = False  # 对话框在场先找模板只试一次（失败即回退点屏）
    names = [n for n in (target_names or ()) if n]
    step_aside_done = False
    alt_pressed = False
    alt_phase_done = False
    while True:
        while time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(MANUAL_TEMPLATE_POLL)
                continue
            if is_in_battle_frame(img):
                _fight_via_kanda = True
                _manual_phase("到达后已在战斗中，等待战斗结束")
                ok, info = _manual_wait_battle_end(win)
                return ok, info, preferred_pt
            if block_clicked_at:
                if time.time() - block_clicked_at < XJ_BLOCK_CLOSE_WAIT:
                    time.sleep(0.5)
                    continue  # 阻塞对话框关闭动画期：等消失再处理
                block_clicked_at = 0.0
            if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
                items, img_np = game_map.ocr_region(
                    img, task_tracker.DIALOG_REGION)
                if _handle_xj_wuben(win, items, img_np):
                    time.sleep(MANUAL_TEMPLATE_POLL)
                    continue
                if _xj_fight_dialog_open(items):
                    # 开打对话框=目标已确认（修罗同款；显形镜腿据此失败
                    # 后不再换另一处重复用镜）
                    _manual_xj_spot_confirmed = True
                    if _handle_fight_dialog(win, items, img_np):
                        _fight_via_kanda = True
                        if _manual_wait_battle_start(win):
                            ok, info = _manual_wait_battle_end(win)
                            return ok, info, preferred_pt
                    # 只在该对话框重试开打，不换候选/名字兜底
                    ok, info = _manual_retry_fight_from_dialog(win)
                    return ok, info, (preferred_pt if ok else None)
                if _manual_close_block_dialog(win, items, img_np):
                    block_clicked_at = time.time()
                    time.sleep(MANUAL_TEMPLATE_POLL)
                    continue
                bailongma = expect_bailongma and _xj_dialog_present(items)
                if bailongma and not tpl_first_tried:
                    # 用户 2026-12-14：白龙马用镜后命中对话框文案，先找
                    # 模板——任务按钮在对话框文字上方可见（未被遮挡）即
                    # 直接点击开始对话；找不到才回退点屏关闭文字。命中
                    # 按钮 = 本处目标已确认，失败后不再换另一处。候选窗
                    # 用首轮短窗（MANUAL_CAND_WAIT，与修罗对齐）。
                    tpl_first_tried = True
                    bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
                    pts = game_map.match_frame_all(
                        bgr, XIANXINGJING_TASK_ICON,
                        threshold=XIANXINGJING_BTN_THRESHOLD)
                    if pts:
                        _manual_xj_spot_confirmed = True
                        _manual_phase(f"白龙马对话框在场，先找到任务模板 "
                                      f"{len(pts)} 处候选，优先点击")
                        ok, info, hit = _manual_try_task_points(
                            win, pts, preferred_pt)
                        if ok:
                            return ok, info, hit
                        _manual_phase(f"对话框在场时点击模板未触发战斗"
                                      f"（{info}），改点屏幕中间关闭遮挡文字")
                        time.sleep(MANUAL_TEMPLATE_POLL)
                        continue
                if expect_bailongma and not bailongma:
                    # 用镜后出现标准对话框但不是白龙马台词：本处是剧情
                    # 幌子点（无怪）。连续 2 帧确认后点屏关闭对话框（防
                    # 后续寻路点击被吞），立即判本处失败换下一处——不
                    # 空等模板窗（用户 2026-11-24：明显没命中白龙马
                    # 文案，直接换下一处即可）
                    xj_dialog_miss += 1
                    if xj_dialog_miss < 2:
                        time.sleep(MANUAL_TEMPLATE_POLL)
                        continue
                    if time.time() - dc_last_center_click_at() \
                            >= XIANXINGJING_XJ_CLICK_GUARD:
                        _click_screen_center(win, times=1, prefix="五倍")
                        _manual_phase("用镜后为剧情对话框（非白龙马），"
                                      "已点屏关闭，换下一处")
                    return False, "用镜后对话框未命中白龙马文案（本处无怪）", None
                if bailongma:
                    # 命中白龙马文案 = 本处目标已确认（修罗看打确认规则
                    # 同款）：模板/按钮失败不再换另一处重复用镜
                    _manual_xj_spot_confirmed = True
                xj_dialog_miss = 0
                # 白龙马对话框文字/普通剧情页：点屏推进（3s 冷却防连点）
                if time.time() - dc_last_center_click_at() >= XIANXINGJING_XJ_CLICK_GUARD:
                    _click_screen_center(win, times=1, prefix="五倍")
                    _manual_phase("白龙马/剧情对话框在场，已点屏幕中间推进")
                time.sleep(MANUAL_TEMPLATE_POLL)
                continue
            bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
            pts = game_map.match_frame_all(
                bgr, XIANXINGJING_TASK_ICON,
                threshold=XIANXINGJING_BTN_THRESHOLD)
            if not pts:
                time.sleep(MANUAL_TEMPLATE_POLL)
                continue
            return _manual_try_task_points(
                win, pts, preferred_pt,
                # Alt+A 复查阶段（修罗 Alt+A 标记扫描同档）用长窗 3.5s；
                # 到达后首轮扫描用默认短窗 1.5s
                window=MANUAL_CAND_WAIT_ALT if alt_phase_done else None)
        if alt_phase_done:
            break
        alt_phase_done = True
        img = win.capture(force_activate=False)
        if img is not None and is_in_battle_frame(img):
            _fight_via_kanda = True
            _manual_phase("到达后已在战斗中，等待战斗结束")
            ok, info = _manual_wait_battle_end(win)
            return ok, info, preferred_pt
        if img is None:
            break  # 无帧：不动画面，也跳过名字兜底
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            # 对话框仍在处理：不按 Alt+A、不做名字 OCR（会点到对话文字），
            # 顺延一个窗口让主循环把对话点完（多页对话/点屏冷却可能越过
            # 首个窗口；只顺延一次，之后按失败转名字兜底）
            deadline = time.time() + (wait or MANUAL_TEMPLATE_WAIT)
            continue
        # 特殊地图：模板找不到时先按任务坐标反查屏幕点（用户 2026-11-24）。
        # 必须在 Alt+A 之前做——隐藏界面后 HUD 坐标读不到，反查需要它。
        if target_map and target_coord:
            ok, info, hit = _manual_coord_screen_fight(
                win, target_map, target_coord, preferred_pt)
            if ok:
                return ok, info, hit
            if info != "非特殊地图":
                _manual_phase(f"坐标反查未命中（{info}），"
                              f"继续走开重扫/Alt+A")
        if not step_aside_done:
            # 目标可能被人物自身/坐骑特效压住（手动寻路走到任务坐标格
            # 上）：走开拉开视角重扫模板/名字（用户 2026-12-03 修罗
            # 规则，2026-12-14 五倍对齐；显形镜腿即走开后再 OCR 白龙马）
            step_aside_done = True
            dest = ((target_map, target_coord[0], target_coord[1])
                    if target_map and target_coord else None)
            ok, info, hit = _manual_step_aside_rescan(win, dest, names)
            if ok:
                return ok, info, hit
            if info == _STEP_ASIDE_BATTLE:
                # 白龙马任务无暗雷（用户 2026-12-14 确认）：走开途中入战斗
                # 即任务战斗，等战斗结束按原流程收尾（死亡落轮回司/超时
                # 判失败）
                _fight_via_kanda = True
                _manual_phase("走开重扫途中进入战斗，等待战斗结束")
                ok, info = _manual_wait_battle_end(win)
                return ok, info, preferred_pt
            if info:
                _manual_phase(f"走开重扫未命中（{info}），"
                              f"继续 Alt+A/名字兜底")
            img = win.capture(force_activate=False)
            if img is not None and is_in_battle_frame(img):
                _fight_via_kanda = True
                _manual_phase("走开重扫期间进入战斗，等待战斗结束")
                ok, info = _manual_wait_battle_end(win)
                return ok, info, preferred_pt
            if img is not None \
                    and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
                # 重扫点击打开了对话框（显形镜腿点白龙马名字回到对话页）：
                # 回主循环处理（命中白龙马文案会先找模板），不按 Alt+A
                deadline = time.time() + (wait or MANUAL_TEMPLATE_WAIT)
                continue
        sent, sinfo = app_utils.press_alt_hotkey(
            win, MANUAL_ALT_KEY, "隐藏界面看任务模板", prefix="[五倍][手动]")
        alt_pressed = bool(sent)
        _manual_phase(f"未出现任务模板，Alt+A 隐藏界面复查（{sinfo}）")
        time.sleep(0.6)
        deadline = time.time() + MANUAL_ALT_RECHECK_WAIT
    # 模板两阶段均未命中：OCR 世界区名字兜底（用户 2026-11-24：
    # 目标点在地图边缘时游戏不渲染任务小牌）
    fail_info = "到达后未出现白龙马任务模板/开打对话"
    if names:
        ok, info, hit = _manual_name_ocr_fight(win, names, preferred_pt)
        if ok:
            return ok, info, hit
        if info == "名字 OCR 兜底亦未找到目标":
            fail_info = ("到达后未出现白龙马任务模板/开打对话"
                         "（名字 OCR 兜底亦未找到目标）")
        else:
            fail_info = ("到达后未出现白龙马任务模板/开打对话"
                         f"（名字 OCR 未触发战斗：{info}）")
    if alt_pressed:
        # 右键点击屏幕中间释放 Alt+A（用户 2026-12-03；左键点屏不会恢复
        # 隐藏界面）；点前用 WalkGuard 确认站定
        _manual_release_alt(win)
    return False, fail_info, None


def _manual_use_xianxingjing(win):
    """打开背包-任务储物格 → 右键显形镜 → 关闭背包。"""
    _manual_phase("使用显形镜（背包-任务储物格）")
    ok, info = _open_task_box(win)
    if not ok:
        return False, f"打开任务储物格失败: {info}"
    pt, finfo = return_flow.find_return_item(
        win, demon_task.XIANXING_ICON, "显形镜")
    if pt is None:
        _close_return_panels(win)
        return False, finfo
    human_click(win, pt[0], pt[1], button="secondary")
    log(f"[五倍][手动] 已右键使用显形镜 ({pt[0]},{pt[1]})", "SYS")
    time.sleep(1.0)
    _close_return_panels(win)
    return True, "已使用显形镜"


def _manual_task_read_once(win):
    """读一次任务栏：返回 (present/gone/unknown, result)。

    区分「任务真的消失」与「任务栏读取失败」：面板在位且明确没有降魔
    分组/子任务才算 gone；打开面板失败/未定位/详情为空均 unknown，
    调用方不得按完成处理（防误计数）。
    """
    result, info = task_panel.read_first_group_task(win)
    if result is not None:
        return "present", result
    if "未找到「降魔」分组" in info or "分组下未找到子任务" in info:
        return "gone", None
    return "unknown", None


def _manual_read_task_after_battle(win):
    """战斗后重读任务栏：返回 (status, result)。

    status=present 任务仍在（黄袍多轮/目标可能换位置）；gone 两次都
    明确没有降魔分组/子任务；unknown 读取失败（面板不在场/OCR/关闭
    失败），调用方必须按失败处理，不能当任务完成。
    """
    time.sleep(1.5)
    statuses = []
    for _ in range(2):
        status, result = _manual_task_read_once(win)
        if status == "present":
            return "present", result
        statuses.append(status)
        _manual_close_task_panel(win)
        time.sleep(1.0)
    return ("gone", None) if all(s == "gone" for s in statuses) \
        else ("unknown", None)


def _manual_kill_round(win, rec):
    """击杀/黄袍手动回合：按日志实测次数连续战斗。

    2026-11-23 可乐可口日志：三藏逢魔类每轮 1 场战斗；智斗黄袍一轮
    连续 5 场战斗（第 13~17 场）后本轮完成。次数取识别结果 max_rounds
    （黄袍解析「最多N轮」，普通击杀=1）。
    第一杀寻路到识别坐标并按模板全部候选开打；次数未杀完时不再重新
    寻路/遍历候选——直接复用上次命中的模板点（preferred_pt），只有
    复用点未触发战斗（人物/镜头移动）才重新寻路并全量搜索。
    两场战斗之间（结算界面恢复后）补调一次组号队员血蓝 pass——多杀
    任务间隙没有领取/跟踪环节，否则队员整轮得不到回血回蓝检查
    （用户 2026-11-24）。
    打满次数即直接返程，不再读任务栏确认：黄袍打满 N 轮（用户
    2026-11-23）、普通击杀固定 1 场（用户 2026-11-24）；多场战斗的
    其他类型（目前无）打完仍读任务栏确认任务消失。
    返回 (ok, info)。
    """
    map_name = rec.get("map")
    coord = tuple(rec.get("coord_a") or ())
    if not map_name or not coord:
        return False, f"识别结果缺少地图/坐标: {demon_task.describe(rec)}"
    default = (demon_task.HUANGPAO_DEFAULT_ROUNDS
               if rec.get("kind") == demon_task.KIND_HUANGPAO else 1)
    battles = max(1, int(rec.get("max_rounds") or default))
    correct_pt = None
    for i in range(battles):
        _manual_phase(f"手动战斗 {i + 1}/{battles}")
        if i == 0 or correct_pt is None:
            ok, info = _manual_navigate(win, map_name, coord)
            if not ok:
                return False, info
        else:
            # 同地点续杀：等战斗结算界面恢复后直接复用上次命中模板
            time.sleep(1.5)
            # 组号队员回血回蓝（用户 2026-11-24）：多杀任务两场战斗之间
            # 没有领取/跟踪环节，唯一间隙就在这里——复用 follow 模式重点
            # 追踪链接后的 pass（同一条 tab_group.member_bars_pass：60s
            # 节流 + pass 互斥，pass 期间战斗线程跳过处理、屏幕不会停在
            # 队员 Tab；队员在战斗中/结算画面自动跳过血蓝检查）。
            _maybe_tab_bars_pass(win)
        ok, info, hit = _manual_template_fight(
            win, preferred_pt=correct_pt,
            wait=MANUAL_TEMPLATE_REUSE_WAIT if correct_pt else None,
            target_names=_manual_target_names(rec),
            target_map=map_name, target_coord=coord)
        if not ok and correct_pt is not None:
            # 复用点未触发：任务可能已提前完成（未到预计次数）——先读
            # 任务栏。gone=提前完成；present=任务仍在，用最新识别坐标
            # 重新寻路（目标可能换位置）；unknown=读取失败按失败处理
            status, result = _manual_read_task_after_battle(win)
            if status == "gone":
                # 当前第 i+1 次尝试未打成，实际已完成 i 次战斗
                return True, (f"已完成 {i} 次战斗，任务已消失"
                              f"（未到预计 {battles} 次），提前完成")
            if status == "unknown":
                return False, ("复用模板未触发战斗，且任务栏读取失败，"
                               "无法确认任务状态")
            _manual_close_task_panel(win)
            rec2 = (result or {}).get("recognition") or {}
            if rec2.get("kind") in (demon_task.KIND_KILL,
                                    demon_task.KIND_HUANGPAO) \
                    and rec2.get("map") and rec2.get("coord_a"):
                map_name = rec2["map"]
                coord = tuple(rec2["coord_a"])
                _manual_phase(f"任务仍在，按最新识别坐标重新寻路: "
                              f"{map_name} {coord}")
            else:
                return False, (f"任务仍在但无法继续（识别: "
                               f"{demon_task.describe(rec2)}）")
            # 复用点失效（人物/镜头移动/目标换位置）：重新寻路并全量搜索
            _manual_phase("复用模板未触发战斗，重新寻路并全量搜索")
            ok_nav, info_nav = _manual_navigate(win, map_name, coord)
            if not ok_nav:
                return False, info_nav
            ok, info, hit = _manual_template_fight(
                win, target_names=_manual_target_names(rec2),
                target_map=map_name, target_coord=coord)
        if not ok:
            return False, f"第 {i + 1}/{battles} 次战斗失败: {info}"
        correct_pt = hit or correct_pt
        _manual_phase(f"第 {i + 1}/{battles} 次战斗完成")
    if rec.get("kind") == demon_task.KIND_HUANGPAO or battles == 1:
        # 黄袍怪最多 N 轮（日志实测 5 轮）：次数打满即完成，直接返程，
        # 不再读任务栏确认（用户 2026-11-23）。
        # 普通击杀固定 1 场战斗：战斗结束即完成，同样直接返程——打完
        # 再读两轮任务栏白白多耗 ~8s（用户 2026-11-24，实测日志
        # 2026-11-24 13:33:07 战斗完成 → 13:33:16 才返程）
        return True, f"已完成 {battles} 次战斗，直接返程"
    status, result = _manual_read_task_after_battle(win)
    if status == "gone":
        return True, f"已完成 {battles} 次战斗，任务消失"
    if status == "present":
        _manual_close_task_panel(win)
        rec2 = (result or {}).get("recognition") or {}
        return False, (f"已战斗 {battles} 次但任务仍在: "
                       f"{demon_task.describe(rec2)}")
    return False, (f"已战斗 {battles} 次，但任务栏读取失败，"
                   f"无法确认任务状态")


def _manual_is_kuimulang(rec):
    """手动回合识别结果是否为奎木狼任务（领取奎木狼开关门控）。

    任务栏子任务名可能为「奎星归位」，任务目的/目标含「奎木狼」（与
    跟随期追踪文案判定 KUIMULANG_TRACK_TEXT 同语义）；任务名按「奎星」
    子串判断，容忍尾部 OCR 误读。
    """
    rec = rec or {}
    if KUIMULANG_TRACK_TEXT in (rec.get("target") or ""):
        return True
    if KUIMULANG_TRACK_TEXT in (rec.get("objective_text") or ""):
        return True
    return "奎星" in (rec.get("task") or "")


def _manual_nav_round(win, pre_result=None):
    """五倍手动寻路回合（兼容无快捷寻路；强制手动寻路时同样走本链路）。

    打开任务栏（Alt+Q）读取当前降魔任务并按识别结果手动寻路：
    - kill/huangpao：交给 _manual_kill_round 按日志实测次数连续战斗
      （普通击杀 1 次、黄袍最多 N 轮默认 5 次）；首杀寻路并全量搜索
      模板，续杀直接复用上次命中的模板点，打满次数直接返程（不再读
      任务栏确认，见 _manual_kill_round）；奎星归位（奎木狼）按任务名
      识别为单场击杀（任务目的无击杀动词，用户 2026-11-25）；
    - xianxing：依次 A、B 两处：寻路 → 背包-任务储物格右键显形镜 →
      白龙马对话框/模板候选开打；用镜后对话框未命中白龙马文案即本处
      无怪，立即换下一处（用户 2026-11-24）；两处共用首次读取的
      地图/坐标走完，中途不重读任务栏（用镜后任务文案会更新成剩余
      单坐标、可能不带地图名，重读会误判失败重领——2026-12-07 实机）；
      任一处战斗结束即任务完成，直接返程（不再读任务栏确认，同单场击杀）；
    - reclaim（暗雷/锁妖网）：不开打，返回失败交主循环重新领取替换。
    - 「领取奎木狼任务」开关关闭时的奎木狼任务（含奎星归位）：不开打，
      与跟随期替换同语义，置重领标志返回失败。
    pre_result：run_loop 领取后预读的任务栏结果（避免重复读一次）。
    预走路（用户 2026-11-24）：任务栏确认任务需执行后首次 `_manual_navigate`
    进入 map_nav 导航时自动预走（宝象国 75,135，PREWALK_POINTS/模式识别
    在 map_nav 内；本轮自动巫医时由 run_loop 整轮抑制，巫医后再出发不预走）。
    返回 (ok, info)；ok=True 表示任务已完成且 _fight_via_kanda 已置位，
    主循环继续走返程；ok=False 由主循环做失败恢复/重新领取。
    """
    global _fight_via_kanda, _manual_reclaim_pending, _manual_xj_spot_confirmed
    _fight_via_kanda = False
    xj_leg = 0
    result = pre_result
    for round_i in range(MANUAL_TASK_MAX_ROUNDS):
        if result is None:
            if round_i == 0:
                result, rinfo = task_panel.read_first_group_task(win)
                if result is None:
                    _manual_close_task_panel(win)
                    return False, f"打开任务栏识别失败: {rinfo}"
            else:
                status, result = _manual_read_task_after_battle(win)
                if status == "gone":
                    return True, "任务已消失，手动寻路回合完成"
                if status == "unknown":
                    return False, "任务栏读取失败，无法确认任务状态（手动回合）"
        rec = result.get("recognition") or {}
        result = None
        kind = rec.get("kind")
        # 识别摘要已由 task_panel.read_first_group_task 打「任务识别」行
        # （用户 2026-11-24：日志只保留一行识别结果，不重复刷屏）
        if not _manual_close_task_panel(win):
            return False, "关闭任务栏失败，无法开始手动寻路"
        if kind == demon_task.KIND_RECLAIM:
            # 暗雷/锁妖网无法手动推进：置位下一轮强制重新领取替换，
            # 防强制手动寻路时任务一直在追踪、每轮手动回合空转
            _manual_reclaim_pending = True
            return False, f"任务需重新领取替换: {rec.get('reclaim_reason')}"
        if not _kuimulang_on and _manual_is_kuimulang(rec):
            # 领取奎木狼开关关闭（用户设置）：与跟随期 ReplaceTaskError
            # 同语义，不寻路、置重领标志交主循环重新领取替换
            _manual_reclaim_pending = True
            return False, ("任务为奎木狼任务（领取奎木狼开关关闭），"
                           "重新领取替换")
        map_name = rec.get("map")
        if not map_name:
            return False, f"识别结果缺少地图: {demon_task.describe(rec)}"
        if kind == demon_task.KIND_XIANXING:
            coords = [tuple(c) for c in (rec.get("coord_a"),
                                         rec.get("coord_b")) if c]
            if not coords:
                return False, f"显形镜任务缺少坐标: {demon_task.describe(rec)}"
            _manual_xj_spot_confirmed = False
            # A/B 两处在同一地图，用首次读取的识别结果走完两处，中途
            # 不重读任务栏：用镜后任务目的会更新成剩余单坐标文案（可能
            # 不再带地图名），重读会被识别成「缺地图/单坐标」误判失败
            # 去重领（2026-12-07 12:46 实机：平顶山 A 用镜后重读
            # 地图=? A=(19,158)，返程重新领取替换了可继续 B 点的任务）
            while xj_leg < len(coords):
                coord = coords[xj_leg]
                ok, info = _manual_navigate(win, map_name, coord)
                if not ok:
                    return False, info
                ok, info = _manual_use_xianxingjing(win)
                if not ok:
                    return False, info
                time.sleep(MANUAL_XJ_USE_WAIT)
                ok, info, _hit = _manual_template_fight(
                    win, expect_bailongma=True, target_names=("白龙马",),
                    target_map=map_name, target_coord=coord)
                if ok:
                    # 显形镜战斗结束即任务完成，直接返程（用户 2026-11-24
                    # 规则同单场击杀）：实测 follow 13:20/13:24 与手动
                    # 13:29/13:39 战斗后任务即消失——不再读任务栏双轮
                    # 确认（省 ~8s）
                    return True, f"显形镜 {coord} 战斗完成，直接返程"
                if _manual_xj_spot_confirmed:
                    # 本处已确认目标（命中白龙马文案/找到任务按钮）：白龙马
                    # 只在这一处出现，另一处用镜不可能再触发——不再换点
                    # 重复用镜（修罗看打确认规则同款，用户 2026-12-14），
                    # 按本轮失败重领替换
                    _manual_phase(f"本处已确认白龙马目标但未完成（{info}），"
                                  f"不再前往另一处重复用镜")
                    return False, (f"显形镜 {coord} 已确认白龙马目标但未完成："
                                   f"{info}")
                xj_leg += 1
                if xj_leg < len(coords):
                    _manual_phase(f"本处未完成（{info}），"
                                  f"前往下一处 {coords[xj_leg]}")
            return False, f"显形镜 A/B 均失败: {info}"
        if kind in (demon_task.KIND_KILL, demon_task.KIND_HUANGPAO):
            return _manual_kill_round(win, rec)
        return False, f"未知任务类型: {demon_task.describe(rec)}"
    return False, f"手动寻路轮次超过上限 {MANUAL_TASK_MAX_ROUNDS}"


def _click_xianxingjing_use(win, items, img_np):
    """点击任务追踪面板中的显形镜使用文案（用户确认的用镜方式）。

    按文案精确匹配「显形镜查探」（兼容「用显形镜查探。」变体，不用
    单字「镜」宽泛匹配）；点击点取「显形镜」三字中心——用户实测三字
    任何位置点击均有效（2026-10-24），整行矩形中心偏右落在「查」字
    上、离三字区右缘过近，实测点击落空未触发对话框。面板坐标固定，
    无显形镜文案返回 False。
    """
    for txt, rect, score in items:
        if score < 0.55 or rect[0] >= task_tracker.PANEL_MAX_X:
            continue
        if XIANXINGJING_USE_TEXT not in norm_text(txt):
            continue
        # 「显形镜」为行内前三个字：三字区中心 ≈ 行首起 1/4 字宽处
        cx = rect[0] + (rect[2] - rect[0]) // 4
        cy = (rect[1] + rect[3]) // 2
        human_click(win, cx, cy)
        log(f"[五倍] 显形镜：已点击追踪文案「{txt}」用镜 @({cx},{cy})", "SYS")
        move_away(win)
        return True
    return False


def _green_cluster_centers(img_np, rect):
    """行内绿色文字簇中心列表（按 x 左→右排序；无簇为空列表）。

    寻路行「前往[A]、[B]处使用」含 A/B 两个绿色链接（实测 x 60-108
    与 126-174），A/B 文案相同、点击后去的坐标不同——按簇位置区分。
    """
    region = img_np[rect[1]:rect[3], rect[0]:rect[2]].astype(int)
    if region.size == 0:
        return []
    mask = task_tracker.green_mask(region, 120)
    n, _, stats, _ = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if w >= 4 and area >= 10:
            out.append((rect[0] + x + w // 2, rect[1] + y + h // 2))
    return sorted(out)


def _xj_walk_point(img_np, rect, side):
    """寻路链接点击点：side="a" 取 A（最左簇）、"b" 取 B（最右簇）。

    OCR 偶现拆行只识别到第二个链接（B）——半行矩形内只有 B 簇且
    无「前往」；此时点 A 按链接间距（XIANXINGJING_LINK_PITCH）左移
    补点、点 B 直接点簇。反之行内只有 A 簇时点 B 右移补点。
    """
    centers = _green_cluster_centers(img_np, rect)
    rcx, rcy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    if not centers:
        return rcx, rcy
    if side == "b":
        cx, cy = centers[-1]
        return (cx + XIANXINGJING_LINK_PITCH, cy) \
            if cx < XIANXINGJING_LINK_SPLIT_X else (cx, cy)
    cx, cy = centers[0]
    return (cx - XIANXINGJING_LINK_PITCH, cy) \
        if cx >= XIANXINGJING_LINK_SPLIT_X else (cx, cy)


def _click_xianxingjing_walk(win, items, img_np, side="b"):
    """点击任务追踪面板中的寻路链接（前往…处使用显形镜查探）。

    side="a" 点 A 链接（左）、"b" 点 B 链接（右）。不再要求行内含
    「前往」：OCR 偶现拆行只识别到第二个链接（B），半行矩形无「前往」
    旧逻辑无候选点不了 A（实测 2026-10-21 任务卡死）——有绿字行即
    可点，A/B 由 _xj_walk_point 按簇位置与间距补点区分。
    """
    cands = [(t, r) for t, r, s in items
             if s >= 0.55 and r[0] < task_tracker.PANEL_MAX_X
             and task_tracker.is_green_text(img_np, r)]
    # 「用显形镜查探」用镜行同为亮绿可点文案：链接行缺失时不能把它当
    # 寻路链接点（点它=提前用镜，2026-11-11 审计）。含「前往」的合行保留
    cands = [c for c in cands
             if "前往" in c[0] or XIANXINGJING_USE_TEXT not in norm_text(c[0])]
    if not cands:
        return False
    # 优先含「前往」的全行（A/B 簇都在矩形内），否则取任意绿字行
    txt, rect = next((c for c in cands if "前往" in c[0]), cands[0])
    cx, cy = _xj_walk_point(img_np, rect, side=side)
    human_click(win, cx, cy)
    log(f"[五倍] 显形镜：已点击寻路链接「{txt}」"
        f"{'A' if side == 'a' else 'B'} 侧 @({cx},{cy})", "SYS")
    move_away(win)
    return True


# ---- 黄袍怪多杀任务（追踪「前往xxx消灭黄袍怪」；用户确认每杀之间
#      追踪签名不变，仅最后一次杀完后任务消失——follow 不会重点链接，
#      须在战斗结束后主动重点链接走下一处；组号模式首次重点链接后
#      触发队员回血回蓝 pass——多杀任务没有领取环节，这是每场战斗
#      之间唯一的补血补蓝时机） ----
HUANGPAOGUAI_LINK_KEYWORD = "黄袍"  # 追踪链接关键词（单字「袍」前半，抗 OCR 误读）
# 重点链接时机：结束沿（watch 标志翻转，滞后真实战斗结束约 2s）后
# 等最短 1s 跳过画面残留，链接在 OCR 中可见（面板已渲染）即点——
# 固定 5s 等待是旧设计的预估常量且从未线上生效（旧 bug 致处理器
# 从不触发），结算过渡由「链接可见才点」自然吸收；首点若被结算
# 弹窗吞掉（面板在弹窗下层可见时会点空），按冷却重试自愈。
HUANGPAOGUAI_RECLICK_MIN = 1.0      # 结束沿后的最短等待（秒）
HUANGPAOGUAI_RECLICK_COOLDOWN = 3.0  # 点击重试冷却（秒）
HUANGPAOGUAI_RECLICK_MAX_TRIES = 3   # 每次结束沿最多点击尝试次数
HUANGPAOGUAI_RECLICK_TIMEOUT = 15.0  # 结束沿后重点链接总超时（面板持续无链接
                                     # 即任务已消失，放弃；下一场战斗重新武装）
_hpg_was_in_battle = False   # 上一轮询是否在战斗（检测战斗结束沿）
_hpg_need_click = False      # 战斗结束后待重点链接
_hpg_battle_end_at = 0.0     # 战斗结束时间（结束沿起点）
_hpg_clicked_at = 0.0        # 最近一次链接点击时间（冷却用）
_hpg_click_tries = 0         # 本次结束沿的点击尝试次数
_hpg_missing = 0             # 关键词连续消失轮询数（≥2 视为任务结束）
_hpg_task_seen = False       # 本轮跟踪中面板出现过「黄袍」关键词（多杀任务）：
                             # 返程前复查据此选择 4s 窗口（防瞬时为空误判）还是
                             # 单次检查（其他任务，对齐修罗，每轮省 ~4s）


def _reset_huangpaoguai_state():
    """黄袍怪状态机复位（任务领取成功后调用，防跨任务残留）。"""
    global _hpg_was_in_battle, _hpg_need_click, _hpg_battle_end_at, _hpg_missing
    global _hpg_clicked_at, _hpg_click_tries, _hpg_task_seen
    _hpg_was_in_battle = False
    _hpg_need_click = False
    _hpg_battle_end_at = 0.0
    _hpg_clicked_at = 0.0
    _hpg_click_tries = 0
    _hpg_missing = 0
    _hpg_task_seen = False


def _click_track_link(win, items, img_np, keyword):
    """点击任务追踪面板中含关键词的绿字行（下划线/绿字定位，同 track_task）。

    旧实现点 OCR 文本矩形中心：矩形含整行「前往平顶山消灭黄袍怪」，
    中心落在可点击链接「平顶山」右缘之外（实测同帧对比：矩形中心
    (99,261) vs green_text_center (76,268)，偏 23px 点到非链接文字，
    偶现点击无反应）。链接下划线是唯一可点击标记，点下划线中心。
    """
    for txt, rect, score in items:
        if score < 0.55 or rect[0] >= task_tracker.PANEL_MAX_X:
            continue
        if keyword not in txt or not task_tracker.is_green_text(img_np, rect):
            continue
        cx, cy = task_tracker.green_text_center(img_np, rect)
        human_click(win, cx, cy)
        log(f"[五倍] 已点击追踪链接「{txt}」@({cx},{cy})", "SYS")
        move_away(win)
        return True
    return False


def _handle_huangpaoguai(win, items, img_np):
    """黄袍怪多杀任务：每场战斗结束后追踪签名不变，follow 不会重点
    链接——战斗结束（共享标志沿）且追踪仍有黄袍怪链接时，等结算
    过渡后重点链接走下一处。任务消失（最后一次杀完）由 follow 的
    消失确认收尾。返回是否已处理（点击了链接）。

    **非黄袍怪任务整机跳过**（2026-11-14 用户要求）：本状态机只服务
    「前往xxx消灭黄袍怪」多杀任务，普通任务（魔尊/修罗等）本轮追踪里
    根本不会出现「黄袍」关键词。旧实现照样在每场战斗后武装 15s 等待，
    任务因战败/异常没结束时打出一条「黄袍怪：重点链接超时」WARN——
    与实际任务无关且误导（实机：莲花洞魔尊战败后误报）。识别方式：
    本轮追踪（领取后到当前）出现过「黄袍」关键词才启用；黄袍怪多杀
    的链接在两次击杀之间持续可见，开打前必然先被识别到。

    战斗沿判定必须先于关键词判定：战斗期间任务追踪面板被战斗画面
    遮挡，关键词必然消失——先判关键词会提前返回，_hpg_was_in_battle
    永远置不上 True，战斗结束沿永远检不到（2026-10-11 实测多杀任务
    卡死、任务恒在追踪的根因）。关键词消失计数只在非战斗时累计；
    点击等待中放宽到 6 次（结算过渡期面板可能暂不可读，勿误复位）。
    """
    global _hpg_was_in_battle, _hpg_need_click, _hpg_battle_end_at, _hpg_missing
    global _hpg_clicked_at, _hpg_click_tries, _hpg_task_seen
    in_battle = battle_watch_in_battle()  # 注意：watch_in_battle 是函数，须调用取实时值
    if in_battle:
        # 战斗中：面板隐藏不判关键词，只记战斗状态供结束沿判定
        _hpg_was_in_battle = True
        return False
    sig = "".join(norm_text(t) for t, r, s in items
                  if s >= 0.55 and r[0] < task_tracker.PANEL_MAX_X)
    if not _hpg_task_seen:
        # 本轮还没见过「黄袍」关键词：普通任务整机跳过——不武装重点
        # 链接、不计消失轮询、不打误导性超时 WARN（见 docstring）
        if HUANGPAOGUAI_LINK_KEYWORD not in sig:
            return False
        _hpg_task_seen = True  # 本帧起识别为黄袍怪多杀任务
    if _hpg_was_in_battle:
        # 战斗刚结束：重新武装重点链接（点击时机见常量注释）
        _hpg_was_in_battle = False
        _hpg_need_click = True
        _hpg_battle_end_at = time.time()
        _hpg_clicked_at = 0.0  # 冷却清零：结束沿后的首点不受上次冷却限制
        _hpg_click_tries = 0
    if HUANGPAOGUAI_LINK_KEYWORD not in sig:
        _hpg_missing += 1
        if not _hpg_need_click:
            if _hpg_missing >= 2:
                _reset_huangpaoguai_state()  # 任务阶段结束：状态复位
            return False
        # 待点击期间关键词缺失：结算画面遮挡面板或任务已消失（正常
        # 由 follow 消失确认收尾）；超时放弃等待，防状态残留
        if time.time() - _hpg_battle_end_at > HUANGPAOGUAI_RECLICK_TIMEOUT:
            log("[五倍] 黄袍怪：重点链接超时（面板持续无链接，任务可能已消失），放弃等待", "WARN")
            _reset_huangpaoguai_state()
        return False
    _hpg_missing = 0
    _hpg_task_seen = True  # 本轮跟踪见过黄袍关键词：返程前复查用 4s 窗口
    if not _hpg_need_click:
        return False
    elapsed = time.time() - _hpg_battle_end_at
    if elapsed < HUANGPAOGUAI_RECLICK_MIN:
        return False
    if elapsed > HUANGPAOGUAI_RECLICK_TIMEOUT:
        if _hpg_click_tries == 0:
            # 一次都没点成（面板持续无链接）：任务已消失，放弃等待。
            # 点成过则只是走路较久，静默停止重试，下一场战斗重新武装
            log("[五倍] 黄袍怪：重点链接超时（面板持续无链接，任务可能已消失），放弃等待", "WARN")
            _reset_huangpaoguai_state()
        else:
            _hpg_need_click = False  # 复位待点标记，防状态残留（审计 B7/W3）
        return False
    now = time.time()
    if _hpg_clicked_at and now - _hpg_clicked_at < HUANGPAOGUAI_RECLICK_COOLDOWN:
        return False  # 点过才计冷却；首点不受限
    if _hpg_click_tries >= HUANGPAOGUAI_RECLICK_MAX_TRIES:
        # 尝试次数用尽：复位待点标记（状态干净，下一场战斗结束沿重新
        # 武装；原逻辑残留 need_click 且无战斗时永不重新武装，卡到
        # follow 300s 超时才自愈——审计 B7/W3）
        _hpg_need_click = False
        return False
    if _click_track_link(win, items, img_np, HUANGPAOGUAI_LINK_KEYWORD):
        _hpg_clicked_at = now
        _hpg_click_tries += 1
        if _hpg_click_tries == 1:
            log("[五倍] 黄袍怪：战斗结束后已重点追踪链接，前往下一处", "SYS")
            # 组号模式：多杀任务每场战斗之间没有领取环节，队员回血回蓝
            # 的唯一时机就是重点链接后的寻路期——复用寻路后 pass（与
            # 领取后的 post_track 回调同路径：tab_group 内 60s 节流 +
            # pass 互斥；队员在战斗中/战斗画面自动跳过血蓝检查）。
            # 同步执行：pass 置位期间战斗线程跳过处理，屏幕在队员 Tab
            # 上不会被误点；结束后 _for_each_member 已切回队长，后续
            # 轮询的 FIGHT_DIALOG_OPTIONS 开打由 _handle_fight_dialog
            # 正常接手。
            _maybe_tab_bars_pass(win)
        else:
            log(f"[五倍] 黄袍怪：重新点击追踪链接（第 {_hpg_click_tries} 次，"
                f"前次可能被结算画面吞掉）", "INFO")
        return True
    log("[五倍] 黄袍怪：追踪面板未找到黄袍怪链接，下轮询重试", "WARN")
    return False


def _xj_fight_dialog_open(items):
    """点模板后对话是否已打开：对话框区域出现开打选项文案
    （FIGHT_DIALOG_OPTIONS）即视为点击生效。NPC 名字标签等短行
    不满足，避免误判（模板点击成功信号必须可靠）。"""
    for opt in FIGHT_DIALOG_OPTIONS:
        needle = norm_text(opt)
        for txt, rect, score in items:
            if score >= 0.55 and rect[0] >= task_tracker.PANEL_MAX_X \
                    and needle in norm_text(txt):
                return True
    return False


def _fail_xj_replace(reason):
    """显形镜按钮流程失败：置替换标记并抛 ReplaceTaskError
    （run_loop 捕获后走领取分支重新领取替换任务）。"""
    global _xj_need_replace
    _xj_need_replace = True
    raise ReplaceTaskError(f"显形镜任务异常（{reason}）")


def _find_xj_block_option(items, img_np, option):
    """误点对话框选项定位：去标点精确子串 + 绿字行 + 对话框区域
    （与 _find_fight_option 同款判定），返回 (点击坐标, 文案) 或 (None, None)。"""
    needle = norm_text(option)
    for txt, rect, score in items:
        if score >= 0.55 and needle in norm_text(txt) \
                and rect[0] >= task_tracker.PANEL_MAX_X \
                and task_tracker.is_green_text(img_np, rect):
            return green_option_center(img_np, rect, len(needle),
                                       len(norm_text(txt))), txt
    return None, None


def _xj_dialog_present(items):
    """白龙马对话框文案判定：长句模糊匹配 + 短关键词兜底。

    长句 24 字对区域 OCR 截断/拆行/个别字误读很脆（2026-11-10 实测
    22:18、22:38 两轮 B 处对话框处理器未命中），短关键词命中同样视为
    对话框在场。
    """
    if _dialog_text_present(items, XIANXINGJING_DIALOG_TEXT):
        return True
    return any(_dialog_text_present(items, kw)
               for kw in XIANXINGJING_DIALOG_KEYWORDS)


def _xj_map_matches(pos, items):
    """当前地图名是否出现在追踪链接文案（任务标出的两处地点）里。

    用镜必须站在任务地点：到达判据（站定）没有目标坐标，人物停在领取
    城/半路（寻路点击被对话框吞、被打断）时也会「站定」——宝象国原地
    用镜实测 2026-11-11 13:17。链接行形如「前往火云洞、火云洞处使用」，
    地名 OCR 常与位置文案各有 1 字误读（「火云戈壁」读成「火云洞」），
    按滑动窗口字符重合率 ≥XIANXINGJING_MAP_MATCH_RATIO 视为命中。
    只看含「前往」/「处使用」的面板行（链接行及其拆行碎片）：任务标题
    「宝象迷情降魔任务」与领取城「宝象国」共享两字，纳入匹配会放过
    错误场景。
    """
    if pos is None:
        return False
    name = norm_text(pos[0])
    if len(name) < 2:
        return False
    lines = []
    for txt, rect, score in items:
        if score < 0.55 or rect[0] >= task_tracker.PANEL_MAX_X:
            continue
        line = norm_text(txt)
        if "前往" in line or "处使用" in line:
            lines.append(line)
            if name in line:
                return True
    if not lines:
        return False  # 链接行读不出：不采信（下一轮询复读，超时由 follow 兜底）
    need = set(name)
    for line in lines:
        for w in (len(name) - 1, len(name), len(name) + 1):
            if w < 2 or w > len(line):
                continue
            for i in range(len(line) - w + 1):
                overlap = len(need & set(line[i:i + w]))
                if overlap >= 2 \
                        and overlap / float(len(need)) >= XIANXINGJING_MAP_MATCH_RATIO:
                    return True
    return False


def _xj_quota_stuck():
    """显形镜 A/B 配额耗尽：告警一次并计时，超时抛 ReplaceTaskError。

    调用方须先确认没有进度流程在进行（白龙马对话框/找按钮窗口/模板
    判定窗/开打对话），否则替换可能在任务推进中误触发。
    """
    global _xj_warned, _xj_quota_exhausted_at, _xj_need_replace
    if not _xj_warned:
        _xj_warned = True
        _xj_quota_exhausted_at = time.time()
        log("[五倍] 显形镜：A、B 两处均未触发白龙马对话框，等待卡死超时后替换任务", "WARN")
    # 配额耗尽后无收敛路径（任务无法推进）：卡死超时后重新领取替换
    # 任务，与按钮失败恢复路径对齐（原逻辑静默空转，每 5 分钟白走
    # 一轮永不完成）
    if time.time() - _xj_quota_exhausted_at > XIANXINGJING_QUOTA_STUCK_TIMEOUT:
        _xj_need_replace = True
        raise ReplaceTaskError("显形镜 A、B 两处用镜均未触发白龙马对话框")


def _handle_xj_wuben(win, items, img_np):
    """「无本的买卖最好做」对话框 → 点「偶然路过」关闭（用户 2026-11-12 规则）。

    该弹窗在使用显形镜前后都可能出现（用户实机确认）：此前只有判定窗
    内「点任务按钮候选误触」的 XJ_BLOCK_DIALOGS 路径能处理，用镜前
    （寻路/到达）与用镜后宽限窗口内出现时无人处理——带绿字选项的对话
    剧情兜底不点屏（有绿字不点），对话框常驻会卡死整个流程。出现即
    接管（返回 True，本帧其余处理推后到下一轮询），选项点击走共享
    _click_green_option_once（精确子串 + 模糊/同行拆行兜底，限定对话框
    区绿字行）；选项未识别到时不盲点，下一轮询重试。
    _xj_block_clicked_at 兼作防连点冷却，与判定窗路径共用：点击后 1s
    内不重复点；对话框关闭后判定窗按 XJ_BLOCK_CLOSE_WAIT 等关闭动画
    再点下一候选（语义一致）。
    """
    global _xj_block_clicked_at
    if not _dialog_text_present(items, XJ_WUBEN_DIALOG_TEXT):
        return False
    now = time.time()
    if now - _xj_block_clicked_at >= 1.0:
        if _click_green_option_once(win, items, img_np, XJ_WUBEN_OPTION,
                                    prefix="五倍"):
            _xj_block_clicked_at = now
            log("[五倍] 显形镜：无本买卖对话框，已点击选项「偶然路过」关闭",
                "SYS")
    return True


def _handle_xianxingjing(win, items, img_np):
    """显形镜查探：无本买卖对话框优先点「偶然路过」关闭；白龙马对话框
    出现时先找任务模板（用户 2026-12-14：用镜后命中对话框文案，先找
    模板，与修罗手动寻路找目标逻辑一致）——模板在对话框文字上方可见
    即直接点击开始对话，找不到才点屏幕中间关闭遮挡文字；点击被文字
    吞掉时对话框关闭后判定窗重新点击首个候选。用户 2026-12-14 确认：
    用镜后的白龙马对话不会出现「证明实力」，必须点击任务按钮模板才
    打开（本任务即手动找模板 + OCR「白龙马」文案），开打选项（证明
    实力/消灭它）由 _handle_fight_dialog 处理。对话框持续存在时按
    3 秒冷却重试。

    无本买卖对话框（用户 2026-11-12 规则，见 _handle_xj_wuben）：用镜
    前后都可能出现，出现即接管并冻结宽限窗口（phase 1）——对话框处理
    期间不得按宽限过期误转另一处。
    模板同屏可能多处相似图案（实测 2026-10-21）：取全部候选逐一
    点击，以开打对话出现判定生效；候选全部点完仍无对话才失败。
    候选误点阻塞对话框（用户 2026-10-30，表见 XJ_BLOCK_DIALOGS）：
    有选项的点对应选项（我是路过/离开/偶然路过）、无选项的点屏幕
    中间（冰刃/喜忧/红孩儿）关闭后继续点下一候选——关闭前不点候选
    （点击会被对话框吞掉）。

    失败处理（用户 2026-10-17 决策）：使用显形镜后命中文案但模板
    未命中（模板被遮挡不出现/点地点击走远后点击无效）不再走回重试，
    一律抛 ReplaceTaskError 重新领取替换任务。返回是否已处理。
    """
    global _xj_dialog_clicked_at, _xj_dismissed_at, _xj_tpl_best
    global _xj_btn_clicked_at, _xj_btn_missing, _xj_btn_candidates, _xj_btn_idx, \
        _xj_btn_from_dialog, _xj_block_clicked_at
    global _xj_warned, _xj_quota_exhausted_at, _xj_grace_start
    now = time.time()
    if battle_watch_in_battle():
        _xj_btn_clicked_at = 0.0  # 战斗中：判定窗冻结，战斗流程接管
        return False
    if _handle_xj_wuben(win, items, img_np):
        if _xj_phase == 1:
            _xj_grace_start = now  # 对话框处理期间冻结宽限窗口
        return True
    if _xj_dialog_present(items):
        if _xj_fight_dialog_open(items):
            # 开打对话已出现：交开打处理，不点屏推进。用镜对话本身不含
            # 「证明实力」（用户 2026-12-14：必须点任务按钮模板才打开），
            # 这里只拦模板点击后的过渡帧
            return False
        # 白龙马对话框：先找任务模板（用户 2026-12-14 规则——用镜后
        # 命中对话框文案，先找模板，与修罗手动寻路找目标逻辑一致）：
        # 任务按钮在对话框文字上方可见即直接点击开始对话；找不到才点
        # 屏幕中间关闭遮挡文字（3s 冷却防连点；点地点击可能让人物
        # 走动——走远后模板点击无效，由失败替换路径兜底）。对话框
        # 出现即任务在推进：取消卡死超时计时（实测 2026-10-30 12:42
        # 对话框晚于配额告警 29s 出现、30s 卡死超时在按钮点击后 1s
        # 误替换任务）
        _xj_quota_exhausted_at = 0.0
        _xj_warned = False
        if not _xj_btn_clicked_at and not _xj_block_clicked_at:
            _, bgr = _xj_frame(win, items)
            if bgr is not None:
                pts = game_map.match_frame_all(
                    bgr, XIANXINGJING_TASK_ICON,
                    threshold=XIANXINGJING_BTN_THRESHOLD)
                if pts:
                    # 先点首个候选开始对话；若点击被对话框文字吞掉，
                    # 下轮询照常点屏关闭文字，对话框消失后判定窗
                    # （_xj_btn_idx=-1）重新点击首个候选
                    _xj_btn_candidates = pts
                    _xj_btn_idx = -1
                    _xj_btn_from_dialog = True
                    _, cx, cy = pts[0]
                    human_click(win, cx, cy)
                    log(f"[五倍] 显形镜：白龙马对话框在场，先找到任务按钮 "
                        f"@ ({cx},{cy})"
                        + (f"（共 {len(pts)} 处候选）" if len(pts) > 1 else ""),
                        "SYS")
                    move_away(win)
                    _xj_btn_clicked_at = now
                    _xj_dismissed_at = 0.0
                    _xj_btn_missing = 0
                    return True
        if now - _xj_dialog_clicked_at >= 3.0:
            _xj_dialog_clicked_at = now
            if now - dc_last_center_click_at() >= XIANXINGJING_XJ_CLICK_GUARD:
                _click_screen_center(win, times=1, prefix="五倍")
                log("[五倍] 显形镜：白龙马对话框已出现，已点屏幕中间关闭遮挡文字", "SYS")
            else:
                # 剧情兜底刚点过屏（白龙马文案尚未 OCR 出的过渡帧被兜底
                # 当普通剧情对话点了）：一次点击对话框即关闭，此处补点
                # 会落到世界画面让人物走动（用户 2026-11-11 确认）
                log("[五倍] 显形镜：白龙马对话框文字可见但刚点过屏，不重复点击", "SYS")
            _xj_dismissed_at = now  # 关闭后开始窗口内找模板
            _xj_tpl_best = (0.0, (0, 0))
        return True
    # 判定窗：刚点过模板，等对话打开（开打选项出现即点击生效）
    if _xj_btn_clicked_at:
        if _xj_fight_dialog_open(items):
            # 规则 1：开打对话已打开（证明实力等）——正确点击，按钮流程结束
            _xj_btn_clicked_at = 0.0  # 对话已打开：按钮流程结束
            _xj_btn_missing = 0
            _xj_btn_candidates = []
            _xj_btn_idx = 0
            _xj_btn_from_dialog = False
            _xj_block_clicked_at = 0.0  # 误点对话框状态一并复位
            return False
        # 误点阻塞对话框（规则 2/3，用户 2026-10-30）：候选点错弹出
        # 阻塞对话框——有选项的点选项关闭、无选项的点屏幕中间关闭，
        # 关闭后才能点下一候选，否则点击落在对话框上、模板点击永不
        # 生效（全部候选"失败"误替换）。判定窗顺延：处理阻塞对话框
        # 期间不超时。
        block = None
        for text, opt, label in XJ_BLOCK_DIALOGS:
            if _dialog_text_present(items, text):
                block = (opt, label)
                break
        if block is not None:
            opt, label = block
            if now - _xj_block_clicked_at >= 1.0:  # 防连点冷却
                if opt is None:
                    # 无选项对话框：点屏幕中间关闭（用户 2026-10-30）
                    _click_screen_center(win, times=1, prefix="五倍")
                    _xj_block_clicked_at = now
                    log(f"[五倍] 显形镜：候选点中「{label}」对话框（无选项），"
                        f"已点屏幕中间关闭", "WARN")
                else:
                    pt, _ = _find_xj_block_option(items, img_np, opt)
                    if pt is not None:
                        human_click(win, pt[0], pt[1])
                        _xj_block_clicked_at = now
                        log(f"[五倍] 显形镜：候选点中「{label}」对话框，"
                            f"已点击选项「{opt}」关闭", "WARN")
            _xj_btn_clicked_at = now  # 判定窗顺延：对话框处理期间不超时
            return True
        if _xj_block_clicked_at:
            # 选项已点：等对话框关闭动画结束再点下一候选
            # （关闭前点击会被对话框吞掉）
            if now - _xj_block_clicked_at < XJ_BLOCK_CLOSE_WAIT:
                _xj_btn_clicked_at = now  # 判定窗顺延
                return False
            _xj_block_clicked_at = 0.0  # 关闭确认：该候选已证伪，直接进下一候选
        elif now - _xj_btn_clicked_at < XIANXINGJING_BTN_WAIT:
            return False  # 窗内静默等待
        # 判定窗超时或误点对话框已关闭：还有候选模板则点下一个
        # （同屏多处相似图案，点错不出现对话），候选全部点完仍无
        # 对话才失败替换。不消费 btn_clicked_at：确认轮询守卫会吞
        # extras 异常（既有契约），状态保留则下一轮询重抛，最终在
        # 正常轮询路径传播
        if _xj_btn_candidates and _xj_btn_idx + 1 < len(_xj_btn_candidates):
            _xj_btn_idx += 1
            _, cx, cy = _xj_btn_candidates[_xj_btn_idx]
            human_click(win, cx, cy)
            log(f"[五倍] 显形镜：已点击白龙马任务按钮候选 "
                f"{_xj_btn_idx + 1}/{len(_xj_btn_candidates)} @ ({cx},{cy})"
                f"（前一候选未触发对话）", "WARN")
            move_away(win)
            _xj_btn_clicked_at = now
            return True
        if _xj_btn_from_dialog and _xj_dismissed_at > 0 \
                and now - _xj_dismissed_at < XIANXINGJING_TEMPLATE_WINDOW:
            # 对话框在场先找模板时匹配到的可能只有假按钮（真按钮被对话框
            # 文字遮挡未渲染）：全部点完仍未触发对话且模板窗口未过期——
            # 清掉判定窗回模板窗口按当前帧重扫（真按钮可能已露出），
            # 只兜底一次（标志复位，重扫后再失败即替换任务）
            _xj_btn_from_dialog = False
            _xj_btn_clicked_at = 0.0
            _xj_btn_candidates = []
            _xj_btn_idx = 0
            _xj_btn_missing = 0
            log("[五倍] 显形镜：对话框在场先点的任务按钮候选均未触发对话，"
                "回到找模板窗口重扫", "WARN")
            return False
        _fail_xj_replace("点击任务按钮未触发对话")
    sig_panel = "".join(norm_text(t) for t, r, s in items
                        if s >= 0.55 and r[0] < task_tracker.PANEL_MAX_X)
    if XIANXINGJING_LINK_KEYWORD not in sig_panel:
        # 非显形镜阶段：不计数不判失败（防其他任务误触发）
        _xj_btn_missing = 0
        return False
    # 开打对话已打开（如证明实力）：不找模板不计数，交由开打处理
    if _xj_fight_dialog_open(items):
        _xj_btn_missing = 0
        return False
    # 对话框已关闭：窗口内找模板点击；窗口过期后仍继续计数
    # （连续缺失达上限即失败替换）。共享帧上模板匹配（性能审计 A：
    # 原 find_template 自行截窗 ~170ms/轮询，改同帧 match_frame_np）。
    # 仅当白龙马对话框出现过并已关闭（_xj_dismissed_at 置位）才计数：
    # 用镜后对话框从未出现是 A→B 回退路径（跟踪处理器负责走下一处），
    # 不存在任务按钮，判失败会与回退打架（实测 2026-10-12 15:39:19
    # 用镜未出对话框却误触第 2 次走回）
    if _xj_dismissed_at <= 0:
        return False
    pts = None
    if now - _xj_dismissed_at < XIANXINGJING_TEMPLATE_WINDOW:
        _, bgr = _xj_frame(win, items)
        if bgr is not None:
            # 先取全局最高分：未达阈值时顺带得到诊断分（失败日志用），
            # 达标再取全部候选（命中罕见，两次匹配代价可忽略）
            score, where = game_map.best_match_np(bgr, XIANXINGJING_TASK_ICON)
            if score > _xj_tpl_best[0]:
                _xj_tpl_best = (score, where)
            if score >= XIANXINGJING_BTN_THRESHOLD:
                pts = game_map.match_frame_all(
                    bgr, XIANXINGJING_TASK_ICON,
                    threshold=XIANXINGJING_BTN_THRESHOLD)
    if not pts and dialog_frame_score(img_np) >= DIALOG_FRAME_THRESHOLD \
            and now - _xj_dialog_clicked_at >= XIANXINGJING_RESIDUAL_CLICK:
        # 模板未现但标准对话框仍在场：白龙马文本页没点完（两次点屏中
        # 有一次被开场动画吞掉，剩余页文案不含关键词、上游不再点），
        # 按钮被文字遮住无法匹配——继续点屏幕中间推进，露出的按钮
        # 下一轮询再匹配（2026-11-11 14:11 用户实机：白龙马已出但模板
        # 未识别，手动点击后才进入；当日 5/26 次模板未命中）
        _xj_dialog_clicked_at = now
        _click_screen_center(win, times=1, prefix="五倍")
        log("[五倍] 显形镜：模板未现且对话框仍在场，继续点屏幕中间推进", "WARN")
        return True  # 本帧已处理：防同帧剧情兜底再点一次（双点会把有效
                     # 点击点到世界画面）
    if pts:
        _xj_btn_candidates = pts
        _xj_btn_idx = 0
        _, cx, cy = pts[0]
        human_click(win, cx, cy)
        log(f"[五倍] 显形镜：已点击白龙马任务按钮 @ ({cx},{cy})，开始对话"
            + (f"（共 {len(pts)} 处候选）" if len(pts) > 1 else ""), "SYS")
        move_away(win)
        _xj_dismissed_at = 0.0  # 已点击：关闭找模板窗口
        _xj_btn_clicked_at = now  # 开始判定窗
        _xj_btn_missing = 0
        return True
    _xj_btn_missing += 1
    if _xj_btn_missing >= XIANXINGJING_BTN_MISS_MAX:
        # 不消费计数：确认轮询守卫吞 extras 异常时下一轮询重抛，
        # 最终在正常轮询路径传播（替换成功后状态复位清零）
        log(f"[五倍] 显形镜：白龙马任务按钮未出现（模板最高分 "
            f"{_xj_tpl_best[0]:.2f} @{_xj_tpl_best[1]}，阈值 "
            f"{XIANXINGJING_BTN_THRESHOLD}）", "WARN")
        _fail_xj_replace("白龙马任务按钮未出现")
    return False


def _handle_xianxingjing_track(win, items, img_np):
    """显形镜查探 A→B 回退（用户实测 A 处用镜失败后追踪签名不变）：
    到达（位置连续稳定）→ 点链接用镜 → 宽限窗口等白龙马对话框 →
    未出现则点链接去下一处（B）再用镜；两处均失败告警一次。
    对话框出现时由 _handle_xianxingjing（调用链上游）处理。
    返回是否已处理（点击了链接）。
    """
    global _xj_phase, _xj_stable, _xj_anchor, _xj_last_pos, _xj_use_count, \
        _xj_grace_start, _xj_warned, _xj_missing, _xj_need_move, _xj_walk_from, \
        _xj_move_stuck, _xj_walk_side, _xj_flip_count, _xj_veto_click_at, \
        _xj_quota_exhausted_at, _xj_need_replace, _xj_diag_at, \
        _xj_wrong_dialog_polls, _xj_spot_failed, _xj_wrong_dialog_clicked_at, \
        _xj_spot_pos, _xj_wrong_dialog_pos
    if battle_watch_in_battle():
        return False  # 战斗中：面板隐藏不可点链接（防宽限过期后战斗期空点）
    sig = "".join(norm_text(t) for t, r, s in items
                  if s >= 0.55 and r[0] < task_tracker.PANEL_MAX_X)
    if XIANXINGJING_LINK_KEYWORD not in sig:
        # 非显形镜任务阶段：连续 2 轮询消失才复位瞬时状态（单轮询 OCR
        # 漏读不误复位）。保留配额/侧别：follow 轮次重启期间关键词会
        # 短暂读不到，全量复位会让状态机退回「第 1/2 处」重复用 A 侧
        # （2026-11-11 13:21:26 实测）；新任务领取走全量复位。
        _xj_missing += 1
        if _xj_missing >= 2:
            _reset_xianxingjing_state(keep_progress=True)
        return False
    _xj_missing = 0
    now = time.time()
    # phase 1：已用镜，等白龙马对话框（出现时上游处理器负责，本机
    # 冻结宽限窗口；模板未匹配时对话框持续存在，不能误点链接）。
    # 开打对话（点模板后出现）同样冻结——点模板已生效时不能按
    # 宽限过期误走去 B。对话框已出现又关闭（_xj_dismissed_at 置位、
    # 等待模板/替换路径）与模板判定窗（_xj_btn_clicked_at，候选
    # 模板逐一尝试）同样冻结：命中文案后找不到任务按钮即任务无法
    # 继续，不再走 A→B 回退（用户 2026-10-21 决策）。
    # 位置无关，常规路径跳过位置读取（区域 OCR ~150ms/轮询）；仅错误
    # 对话框点屏关闭前读位置做站定复核（见下方快速路径）
    if _xj_phase == 1:
        if _xj_dialog_present(items) \
                or _xj_fight_dialog_open(items) \
                or _xj_dismissed_at > 0 \
                or _xj_btn_clicked_at > 0:
            _xj_grace_start = now
            return False
        # 用镜后标准对话框在场但非白龙马文案 = 本处是剧情幌子点（无怪；
        # 2026-11-28 用户实机：A 处出「十三年前，八月十五…」剧情页，
        # 59 出对话框、05 才点 B 链接）。连续 2 帧确认（防单帧 OCR 截断
        # 把真白龙马页误判成剧情页）后点屏关闭对话框，判本处失败、
        # 对话框消失后立即转另一侧——不再交给剧情兜底（动态背景让站定
        # 判定持续「寻路中」，白等 3-4s），也不空等宽限到期。
        region_items = [it for it in items
                        if it[2] >= 0.55
                        and it[1][0] >= task_tracker.DIALOG_REGION[0]
                        and it[1][1] >= task_tracker.DIALOG_REGION[1]]
        if region_items \
                and dialog_frame_score(img_np) >= DIALOG_FRAME_THRESHOLD \
                and not green_option_row_present(img_np, region_items):
            _xj_wrong_dialog_polls += 1
            # 点屏前确认人物站定（规则 13：行走中点屏会取消寻路）：
            # 位置与用镜站定点或上一帧读取一致即站定（坐标直接信号；
            # 像素差分在动态背景会持续误判「寻路中」白等 3-4s）
            pos_now = _xj_pos(win, items)
            standing = _xj_same_pos(pos_now, _xj_spot_pos) \
                or _xj_same_pos(pos_now, _xj_wrong_dialog_pos)
            _xj_wrong_dialog_pos = pos_now
            # 关闭点击按共享防连点冷却重试（点击被淡入/动画吞掉时每
            # 2.5s 补一次；已点过则只重试不再刷日志）
            if _xj_wrong_dialog_polls >= XIANXINGJING_WRONG_DIALOG_POLLS \
                    and standing \
                    and now - dc_last_center_click_at() \
                    >= XIANXINGJING_XJ_CLICK_GUARD:
                _click_screen_center(win, times=1, prefix="五倍")
                _xj_wrong_dialog_clicked_at = now
                if not _xj_spot_failed:
                    _xj_spot_failed = True
                    log(f"[五倍] 显形镜：本处对话框未命中白龙马文案"
                        f"（{region_items[0][0][:20]}），已点屏关闭，"
                        f"对话框消失后立即转另一侧", "WARN")
            # 本帧接管：防剧情兜底同帧另点一次。宽限过期/关闭点击
            # 久未生效（人物在走或点击被吞）时交回原宽限路径点链接
            if now - _xj_grace_start < XIANXINGJING_GRACE \
                    or (_xj_spot_failed
                        and now - _xj_wrong_dialog_clicked_at
                        < XIANXINGJING_GRACE):
                return True
        else:
            _xj_wrong_dialog_polls = 0
        # 诊断（2026-11-10 临时）：宽限内出现标准对话框但白龙马文案不
        # 匹配——记录对话区 OCR 行与当前位置，供定性（OCR 漏读 vs 走位
        # 不对）。每个宽限窗口最多一条（复用 GRACE 做限频）。快速路径
        # 已在上面接管剧情页；走到这里的只剩带绿字选项页等未接管场景
        if region_items and now - _xj_diag_at >= XIANXINGJING_GRACE \
                and dialog_frame_score(img_np) >= DIALOG_FRAME_THRESHOLD:
            _xj_diag_at = now
            pos_diag = _xj_pos(win, items)
            dump = " | ".join(t for t, r, s in items
                              if s >= 0.55
                              and r[0] >= task_tracker.PANEL_MAX_X)
            log(f"[五倍] 显形镜：宽限内对话框在场但未匹配白龙马文案"
                f"（当前位置 {pos_diag}，对话区 OCR: {dump or '(无)'}）",
                "WARN")
        if _xj_spot_failed:
            # 本处已证伪：错误对话框关闭动画期内先等消失再点寻路链接
            # （动画未结束时点击会被对话框吞掉），最多等关闭窗口
            if dialog_frame_score(img_np) >= DIALOG_FRAME_THRESHOLD \
                    and now - _xj_wrong_dialog_clicked_at < XJ_BLOCK_CLOSE_WAIT:
                return False
        elif now - _xj_grace_start < XIANXINGJING_GRACE:
            return False
        # 配额已满（A、B 各用过一次仍失败）：再走位已无意义——到达后
        # phase 0 也只会进入替换路径，白走 ~20s 还拖后替换（2026-11-10
        # 22:38 实测）→ 直接进入卡死替换计时，不点寻路链接
        if _xj_use_count >= XIANXINGJING_USE_MAX:
            _xj_quota_stuck()
            return False
        # 宽限已过未出对话框：本处失败 → 点寻路链接去另一处（A/B 同
        # 文案不同坐标；偶现只识别到第二个链接时由 _xj_walk_point 按
        # 间距补点）。点链接时读一次位置作移动验证起点（仅此一次，
        # 共享帧免截窗）
        pos = _xj_pos(win, items)
        if _xj_walk_side is not None:
            # 已点过寻路链接：点与上次相反的一侧
            side = "b" if _xj_walk_side == "a" else "a"
        else:
            # 尚未点过寻路链接：所处侧按用镜次序推导——首次寻路来自
            # 任务追踪绿字点击、游戏默认去 A（用户 2026-10-26 确认），
            # 第 1 处失败应去 B；第 2 处（用镜计数已达 2）在 B，
            # 失败应回 A。旧逻辑 None 视为 a、翻侧后仍点 A 侧——
            # 实测本处失败又点回 A 卡死
            side = "b" if _xj_use_count <= 1 else "a"
        if _click_xianxingjing_walk(win, items, img_np, side=side):
            _xj_walk_side = side
            log(f"[五倍] 显形镜："
                f"{'本处为剧情对话框（非白龙马）' if _xj_spot_failed else '本处未触发对话框'}，"
                f"已点寻路链接前往{'A' if side == 'a' else 'B'} 侧", "WARN")
            _xj_phase = 0
            _xj_stable = 0
            _xj_anchor = None
            _xj_need_move = True    # 须位置变化（寻路启动）后才允许再次用镜
            _xj_move_stuck = 0
            _xj_flip_count = 0      # 新导航段：翻侧重试预算重置
            _xj_walk_from = pos if pos is not None else _xj_last_pos
            return True
        log("[五倍] 显形镜：追踪面板未找到寻路链接，下轮询重试", "WARN")
        return False
    # phase 0：等到达（需要位置，共享帧免截窗）
    pos = _xj_pos(win, items)
    if pos is None:
        return False
    # 到达判定：相对稳定窗口锚点的累计位移，不是相邻轮询差。旧实现
    # 只比较相邻两帧（每轴 ≤3），步行每轮询移动 2-3 单位时可被连判
    # 「稳定」3 次误判到达，半路就点用镜（2026-11-11 实测：用镜坐标
    # 沿同一路带散布 47/162/170/186/198，13:17 甚至在宝象国原地用镜）。
    # 锚点含地图名：跨图坐标巧合不会续算。
    if _xj_anchor is not None and pos[0] == _xj_anchor[0] \
            and abs(pos[1] - _xj_anchor[1]) <= XIANXINGJING_STABLE_TOL \
            and abs(pos[2] - _xj_anchor[2]) <= XIANXINGJING_STABLE_TOL:
        _xj_stable += 1
    else:
        _xj_anchor = pos
        _xj_stable = 1
    _xj_last_pos = pos
    # 点寻路链接后须位置先变化（寻路启动）才允许再次用镜：链接
    # 点击未生效时位置不动，直接再次用镜会白耗 A/B 配额。位置连续
    # 不变达上限 → 换另一侧链接再点（点回当前所在处/补点偏移失准时
    # 翻侧自愈，实测 2026-10-21 只识别到第二个链接致两侧同点卡死）
    if _xj_need_move:
        if _xj_walk_from is not None and (
                abs(pos[1] - _xj_walk_from[1]) > 5
                or abs(pos[2] - _xj_walk_from[2]) > 5):
            _xj_need_move = False
            _xj_anchor = None  # 移动开始：重新累计到达稳定
            _xj_stable = 0
            _xj_move_stuck = 0
            _xj_flip_count = 0
        else:
            _xj_move_stuck += 1
            if _xj_move_stuck >= XIANXINGJING_MOVE_STUCK_MAX:
                _xj_move_stuck = 0  # 已翻侧或未翻：计数清零避免刷点
                if _xj_flip_count >= XIANXINGJING_FLIP_MAX:
                    # 翻侧预算用尽仍未起步：对话框/遮挡吞点击时旧逻辑
                    # A/B 无限乒乓（2026-11-11 13:09 连续 11 次/50s），
                    # 按失败替换任务（与其他按钮失败路径同语义）
                    _fail_xj_replace("寻路未启动（翻侧重试用尽）")
                _xj_flip_count += 1
                flip = "b" if _xj_walk_side == "a" else "a"
                if _click_xianxingjing_walk(win, items, img_np, side=flip):
                    _xj_walk_side = flip
                    log(f"[五倍] 显形镜：寻路未启动（位置不变），改点"
                        f"{'A' if flip == 'a' else 'B'} 侧链接重试"
                        f"（{_xj_flip_count}/{XIANXINGJING_FLIP_MAX}）", "WARN")
                    pos = _xj_pos(win, items)  # 共享帧缓存，免截窗
                    _xj_walk_from = pos if pos is not None else _xj_last_pos
            return False
    if _xj_stable < XIANXINGJING_ARRIVE_POLLS:
        return False  # 还在寻路
    if _xj_use_count >= XIANXINGJING_USE_MAX:
        # 白龙马对话框已出现即任务在推进（含晚到对话框/手动用镜）：
        # 找按钮窗口、模板判定窗、开打对话期间冻结替换计时。否则对话框
        # 关闭后的下一轮询会因 use_count 已满重新告警并重启 6s 卡死计时，
        # 按钮/开打流程一旦超过 6s 就在推进中误替换任务（2026-11-10
        # 22:19 实测：对话框出现后下一轮询立即重抛「A、B 均未触发」，
        # 该轮开打 1s 内完成才未触发替换）
        if _xj_fight_dialog_open(items) or _xj_dismissed_at > 0 \
                or _xj_btn_clicked_at > 0:
            return False
        _xj_quota_stuck()
        return False
    # 用镜地图门（2026-11-11）：站定不等于到达目的地——寻路点击被
    # 对话框吞/被打断时人物停在领取城或半路，站定判据无从分辨。当前
    # 地图必须是追踪链接文案标出的两处地点之一；不匹配就不用镜，限频
    # 重点同一侧寻路链接把人物重新送出去（点击被吞时即自愈）。
    if not _xj_map_matches(pos, items):
        if now - _xj_veto_click_at >= XIANXINGJING_MAP_VETO_CLICK:
            _xj_veto_click_at = now
            veto_side = _xj_walk_side or "a"
            if _click_xianxingjing_walk(win, items, img_np, side=veto_side):
                log(f"[五倍] 显形镜：站定但不在任务地点（当前位置 {pos}），"
                    f"已重点寻路链接{'A' if veto_side == 'a' else 'B'} 侧"
                    f"重新寻路", "WARN")
                _xj_need_move = True
                _xj_move_stuck = 0
                _xj_walk_from = pos
                return True
        return False
    # 已到达（锚点稳定 + 地图匹配）：点追踪面板「显形镜」文案用镜
    cur_side = _xj_walk_side or "a"  # 默认落点 A（追踪绿字寻路）
    log(f"[五倍] 显形镜：已到达（位置稳定），点击追踪文案用镜"
        f"（第 {_xj_use_count + 1}/{XIANXINGJING_USE_MAX} 处，"
        f"{'A' if cur_side == 'a' else 'B'} 侧）", "SYS")
    if _click_xianxingjing_use(win, items, img_np):
        _xj_use_count += 1
        _xj_flip_count = 0  # 每次用镜独立翻侧预算
        _xj_phase = 1
        _xj_grace_start = now
        _xj_stable = 0
        _xj_anchor = None
        _xj_wrong_dialog_polls = 0  # 本处用镜后的错误对话框判定从头计
        _xj_spot_failed = False
        _xj_wrong_dialog_clicked_at = 0.0
        _xj_spot_pos = _xj_last_pos     # 站定基准（点屏关闭错误对话框前复核）
        _xj_wrong_dialog_pos = None
        return True
    log("[五倍] 显形镜：追踪面板未找到显形镜文案，下轮询重试", "WARN")
    return False


_fight_fb_last_at = 0.0  # 2x 放大重识别冷却（防无选项对话框每轮询白耗 OCR）


def _find_fight_option(items, img_np):
    """在 OCR 行中查找开打选项（FIGHT_DIALOG_OPTIONS 逐一匹配），
    返回 (点击坐标, 文案) 或 (None, None)。

    去标点后子串匹配；限定对话框区域（x≥PANEL_MAX_X）且为绿字行，
    避免误点追踪面板的绿字链接；合并行按比例取选项自身中心。
    """
    for option in FIGHT_DIALOG_OPTIONS:
        needle = norm_text(option)
        for txt, rect, score in items:
            if score >= 0.55 and needle in norm_text(txt) \
                    and rect[0] >= task_tracker.PANEL_MAX_X \
                    and task_tracker.is_green_text(img_np, rect):
                # 合并行按比例取选项自身中心（见 dialog_common.green_option_center）
                return green_option_center(img_np, rect, len(needle),
                                           len(norm_text(txt))), txt
    return None, None


def _handle_fight_dialog(win, items, img_np):
    """对话开打：跟踪期间出现对话 → 点击绿色选项进入战斗。

    选项文案随场景变化（FIGHT_DIALOG_OPTIONS 逐一匹配，实测五倍
    可能是「证明实力」「消灭它」而非修罗的「看打！」）。点击成功
    即标记本轮战斗由对话开打进入（战后据此决定是否返程）。
    OCR 对标点误读常见，去标点后按子串匹配；限定对话框区域
    （x≥PANEL_MAX_X），避免误点追踪面板的绿字链接。
    选项字小（实测波月洞「消灭它」字高仅 14px，区域 OCR 原尺寸
    漏检致对话卡住不点，2026-10-19）时兜底：对话框区有故事行
    （≥120px 宽非绿文本）才尝试，复用本轮询帧 2 倍放大重识别一次
    （同修罗/巫医处理，实测放大后选项 1.00 命中），5s 冷却防无
    选项对话框每轮询白耗 OCR。
    返回是否已处理。
    """
    global _fight_via_kanda, _fight_fb_last_at
    pt, txt = _find_fight_option(items, img_np)
    via_retry = False
    if pt is None:
        has_story = any(s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X
                        and r[2] - r[0] >= 120
                        and not task_tracker.is_green_text(img_np, r)
                        for t, r, s in items)
        now = time.time()
        if has_story and now - _fight_fb_last_at >= 5.0:
            _fight_fb_last_at = now
            l, t, r, b = task_tracker.DIALOG_REGION
            crop = cv2.resize(img_np[t:b, l:r], ((r - l) * 2, (b - t) * 2),
                              interpolation=cv2.INTER_LANCZOS4)
            items2, _ = game_map.ocr_zoom(crop)  # 快引擎：max/1600 检出分辨率同档、CPU 更低
            mapped = [(txt2, [l + rect[0] // 2, t + rect[1] // 2,
                              l + rect[2] // 2, t + rect[3] // 2], score)
                      for txt2, rect, score in items2]
            pt, txt = _find_fight_option(mapped, img_np)
            via_retry = pt is not None
    if pt is None:
        return False
    human_click(win, pt[0], pt[1])
    log(f"[五倍] 已点击开打选项「{txt}」进入战斗"
        + ("（2x 放大重识别）" if via_retry else ""), "SYS")
    _fight_via_kanda = True
    return True


def _handle_follow_extras(win, items, img_np):
    """跟随期间的附加对话处理：无本买卖对话框（点「偶然路过」）与
    白龙马对话框（点任务按钮）优先，其次显形镜 A→B 回退（用镜/换点），
    再次对话开打选项（证明实力/消灭它），最后黄袍怪多杀重点链接。

    追踪文案出现「使用任务栏的锁妖网捕捉」时抛 ReplaceTaskError
    （follow_task 约定：回调抛异常向上传播，供调用方做任务级终止）——
    该任务须点任务栏物品捕捉，无法自动推进，由主循环重新领取替换；
    领取奎木狼开关关闭且追踪文案含奎木狼时同样抛替换（逻辑同锁妖网）。
    """
    if _track_has_suoyaowang(items):
        raise ReplaceTaskError(SUOYAOWANG_TRACK_TEXT)
    if not _kuimulang_on and _track_has_kuimulang(items):
        raise ReplaceTaskError(f"奎木狼任务（{KUIMULANG_TRACK_TEXT}）")
    if _handle_xianxingjing(win, items, img_np):
        return True
    if _handle_xianxingjing_track(win, items, img_np):
        return True
    if _handle_fight_dialog(win, items, img_np):
        return True
    return _handle_huangpaoguai(win, items, img_np)


def _hpg_gone_polls():
    """任务消失确认轮数（实时求值）：黄袍怪多杀轮次保持 2 轮——两场战斗
    之间面板瞬时为空，1 轮确认会误判完成、触发返程前 4s 复查窗口拖慢整轮；
    非黄袍怪轮次的战斗都是任务最终战斗，任务消失即完成，1 轮确认足矣
    （误判由主循环 has_task 复查兜住自愈），返程链路省 ~0.9s（2026-11-06）。"""
    return 2 if _hpg_task_seen else 1


def _on_battle_end(win, img=None):
    """战斗结束回调（follow_task 注入）：判定任务战斗是否失败。

    用户 2026-11-14 定义（与修罗一致）：
    1. 战斗结束后任务仍在追踪面板；
    2. 战斗结束后落在轮回司（死亡复活点）。
    条件 1 仅限本轮确由对话开打进入战斗（_fight_via_kanda），且排除
    黄袍怪多杀任务（_hpg_task_seen：两杀之间任务本来就在追踪面板，
    不能当失败）；条件 2 不限任务。

    调用点先于任务消失确认：死亡落轮回司时追踪面板可能被游戏收起，
    「面板消失=任务结束」会把战败误判成完成（2026-11-11 修罗日志实测，
    五倍同款）。返回 True 表示已判定失败（_battle_failed_reason 记录
    原因），follow 立即退出跟踪，由主循环回宝象国重新领取替换。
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
        log(f"[五倍] 战斗结束落点在轮回司 "
            f"（{pos[0]}[{pos[1]},{pos[2]}]），判定战斗失败", "WARN")
        return True
    if not _fight_via_kanda or _hpg_task_seen or img is None:
        return False
    absent, items = task_tracker.task_absent_in_frame(
        img, TASK_TITLE, TASK_FALLBACK_TEXTS)
    if items is not None and not absent:
        # 战斗结束首帧任务行可能仍在退出动画中：短窗复核一次，仍在才
        # 判失败（防把即将消失的完成态误判成战败）
        time.sleep(0.5)
        img2 = win.capture(force_activate=False)
        absent2, items2 = task_tracker.task_absent_in_frame(
            img2, TASK_TITLE, TASK_FALLBACK_TEXTS) \
            if img2 is not None else (absent, items)
        if items2 is not None and not absent2:
            _battle_failed_reason = "task"
            log("[五倍] 战斗结束但任务仍在追踪面板，判定战斗失败", "WARN")
            return True
    return False


def _recover_battle_failure(win, check_team):
    """任务战斗失败恢复（用户 2026-11-14）。

    五倍与修罗的差异：**不需要取消任务**——游戏允许重领替换，回宝象国
    领取点后直接重新领取即可（旧任务仍在追踪，下一轮走替换领取分支）。

    1. 身份检查（检查队伍开启时）：非队长转保持模式并自动归队。
       **只读身份/人数，不做暂离处理**（away_handling=False，2026-11-26
       用户实机）：在轮回司替组号队员归队会把队员传送到轮回司，队长
       随后回宝象国，队员还得切 Tab 二次归队——归队一律推迟到队长
       到达宝象国后（见 _rejoin_deferred）。
    2. 回宝象国：**五倍回城符只有任务完成才能使用**（战斗失败/死亡时
       不可用——用户 2026-11-26 确认；旧逻辑落轮回司走回城符会「使用
       成功」但并未传送，白等一轮），不论人在哪一律走世界地图/小地图
       寻路（2026-11-26 日志：轮回司内世界地图可用，成功经宝象国地图
       点寻路回城）。
    3. 置位 _battle_failed_reclaim 强制下一轮走领取/替换分支（保持到
       领取成功），并复位队伍检查标记（重新领取前走检查暂离/组号队员
       归队/补人流程）；置位 _rejoin_deferred 把队员归队推迟到队长
       走位到宝象国领取点之后。
    返回 ("reclaim"|"failed", 描述)。
    """
    global _battle_failed_reclaim, _battle_recovery_pending, \
        _team_checked, _returned_last_round, _rejoin_deferred
    # 1. 身份：非队长走归队保持模式（队员不能领取/替换队伍任务）
    if check_team:
        status, info = _check_team_with_retry(win, away_handling=False)
        if status == "not_leader":
            if team.is_definitive_not_leader(info):
                log(f"[五倍] 战斗失败，非队长：转保持模式并自动归队（{info}）",
                    "WARN")
                _keep_alive(win, info)  # 保持模式无限循环，用户手动停止
                return "failed", f"保持模式异常退出（{info}）"
            _battle_recovery_pending = True
            return "failed", f"战斗失败后队伍身份无法判定（{info}）"
    # 2. 回宝象国（回城符不可用，一律走地图寻路）
    img = win.capture(force_activate=False)
    pos = game_map.read_map_position(win, img=img) if img is not None else None
    at_baoxiang = pos is not None and pos[0].strip() == BAOXIANGGUO
    last_info = ""
    if not at_baoxiang:
        for attempt in range(_BAOXIANG_RETRY_COUNT):
            ok, last_info = _walk_to_claim_spot(win, just_returned=False)
            if ok:
                break
            log(f"[五倍] 战斗失败后回宝象国失败（第 {attempt + 1}/"
                f"{_BAOXIANG_RETRY_COUNT} 次）：{last_info}", "WARN")
            time.sleep(3.0)
        else:
            _battle_recovery_pending = True
            return "failed", f"战斗失败后回宝象国失败: {last_info}"
        # 走位成功 = 已到宝象国领取点（非返程轮次的按钮/落点判据均过
        # 地图名门控）：再读一次位置确认，确认后才允许下一轮走位信任
        # 按钮直达信号（just_returned 不做地图名门控，跨图按钮模板会
        # 误命中）；未确认时下一轮照常按地图名门控走位
        img = win.capture(force_activate=False)
        pos_after = game_map.read_map_position(win, img=img) \
            if img is not None else None
        _returned_last_round = (pos_after is not None
                                and pos_after[0].strip() == BAOXIANGGUO)
    # 3. 不取消任务：强制重新领取替换（旧任务仍在追踪）；标记保持到
    #    领取成功（领取被队伍不足打断时下一轮仍走替换分支）
    _battle_recovery_pending = False
    _battle_failed_reclaim = True
    _team_checked = False  # 重新领取前强制队伍检查（暂离/组号归队/补人）
    # 队员归队推迟到队长回到宝象国领取点之后（见 _rejoin_deferred）：
    # 轮回司归队会把队员传送到轮回司，白跑一趟还要二次归队
    _rejoin_deferred = True
    return "reclaim", "战斗失败，已回宝象国，下一轮直接重新领取替换任务"


def _follow_to_done(win, first_items=None):
    """跟踪任务直到完成（共享实现在 workflows/claim_flow.py）。

    battle_end_handler=_on_battle_end：战斗失败判定（用户 2026-11-14）。
    _fight_via_kanda 在跟踪起点复位，只反映本轮对话开打进入的战斗。
    """
    global _fight_via_kanda, _battle_failed_reason
    _fight_via_kanda = False
    _battle_failed_reason = None
    return claim_flow.follow_to_done(
        win, first_items, title=TASK_TITLE, prefix="五倍",
        extra_dialog_handler=_handle_follow_extras,
        fallback_keywords=TASK_FALLBACK_TEXTS,
        skip_texts={}, story_known_texts=WUBEI_STORY_KNOWN_TEXTS,
        pre_click_handler=_handle_pre_click,
        post_track_handler=_maybe_tab_bars_pass,
        task_gone_polls=_hpg_gone_polls, battle_extras_tpl_gate=True,
        battle_end_handler=_on_battle_end,
        # 行走期跳过周期面板 OCR（黄袍怪多杀的战斗结束沿由 extras
        # 状态机维护，行走期签名不变；5s 安全帧 + 站定强制刷新）
        walk_track_skip=True)


def _maybe_tab_bars_pass(win):
    """组号模式队员血蓝 pass（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.maybe_tab_bars_pass(win)


def _manual_walk_start(win):
    """手动寻路位移启动后的行走期插队：摄妖香续用 → 组号队员血蓝 pass。

    顺序与 follow 点任务追踪后一致（用户 2026-11-04）：位移已启动、
    地图已关闭的行走期才是背包交互安全窗口；没有这条通道时空闲兜底
    线程可能在开图期间抢开背包误点地图（2026-11-26 修罗实机教训）。
    """
    follow.maybe_sheyaoxiang(win)
    _maybe_tab_bars_pass(win)


def _handle_pre_click(win, items, img_np):
    """点击追踪绿字前的替换检查：锁妖网任务在寻路开始前拦截，人物
    不起步直接进入替换领取（原流程先点链接开始寻路、内层轮询才
    检测到——实测 2026-10-12 15:50 白走一段再折返）；领取奎木狼开关
    关闭且追踪文案含奎木狼时同样拦截（逻辑同锁妖网）。"""
    if _track_has_suoyaowang(items):
        raise ReplaceTaskError(SUOYAOWANG_TRACK_TEXT)
    if not _kuimulang_on and _track_has_kuimulang(items):
        raise ReplaceTaskError(f"奎木狼任务（{KUIMULANG_TRACK_TEXT}）")


def _open_task_box(win):
    """打开背包并确保任务储物格已打开（共享实现在 workflows/return_flow.py）。"""
    return return_flow.open_task_box(win, "[五倍]")


def _find_return_talisman(win):
    """查找五倍回城符（共享实现在 workflows/return_flow.py）。"""
    return return_flow.find_return_item(
        win, WUBEI_RETURN_ICON, "五倍回城符")


def _use_return_talisman(win):
    """右键使用五倍回城符（共享实现在 workflows/return_flow.py）。"""
    return return_flow.use_return_item(
        win, WUBEI_RETURN_ICON, "五倍回城符", "宝象国", "[五倍]",
        bag_closed_label="回城符")


def _close_return_panels(win):
    """返程收尾关闭面板（共享实现在 workflows/return_flow.py）。"""
    return return_flow.close_return_panels(
        win, "[五倍]", optimized=False,
        failure_detail=True)


def _return_to_npc(win):
    """返程流程（共享实现在 workflows/return_flow.py）。"""
    return _return_flow.run(win)


def verify_return_flow(win):
    """验证五倍回程流程（高级设置-验证按钮，主进程调用）。

    与实际返程 _return_to_npc 完全一致，唯一区别是不右键使用回城符：
    仅将鼠标移动到回城符上（不点击，无延时——时序与真实返程一致），
    然后关闭世界地图/小地图/背包。返回 (是否成功, 描述)。
    """
    # 前置：确保战斗已结束（与实际返程一致）
    if is_in_battle(win):
        ok, info = _wait_battle_end(win, timeout=60)
        if not ok:
            return False, info
    # 1. 打开背包并确保任务储物格已打开（与实际返程一致）
    ok, info = _open_task_box(win)
    if not ok:
        return False, info
    # 2. 识别五倍回城符：仅移动鼠标定位，不点击
    pt, info = _find_return_talisman(win)
    if pt is None:
        _close_return_panels(win)
        return False, info
    human_move(win.rect.left + pt[0], win.rect.top + pt[1])
    log(f"[五倍][验证] 已移动鼠标到五倍回城符 ({pt[0]}, {pt[1]})，"
        f"已定位到（不点击，验证时序与真实流程一致）", "SYS")
    # 3. 关闭世界地图、小地图、背包
    _close_return_panels(win)
    return True, f"验证通过：回城符位于 ({pt[0]}, {pt[1]})"


def _check_team_ready(win, create_if_missing=False):
    """领取前队伍检查（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.check_team_ready(win, create_if_missing)


def _check_team_with_retry(win, tries=3, create_if_missing=False,
                           away_handling=True):
    """队伍检查带瞬态失败重试（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.check_team_with_retry(
        win, tries, create_if_missing, away_handling=away_handling)


def _keep_alive(win, info):
    """非队长保持 + 自动归队（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.keep_alive(win, info)


def _shout_recruit(win):
    """缺人自动喊话（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.shout_recruit(win)


def _monitor_team_and_fill(win, create_if_missing=False):
    """队长缺人监控循环（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.monitor_team_and_fill(win, create_if_missing)


def verify_claim_flow(win):
    """验证五倍领取流程（高级设置-验证按钮，主进程调用）。

    与领取流程一致，但在「点击绿色选项完成领取」前停止：走位 → 领取
    入口识别 → 点击入口打开对话框（领取发生在点选项之后，开对话框
    不改变任务状态）→ 识别绿色选项（完整/尾部/兜底）→ 仅移动鼠标定位
    （不点击）→ 点拒绝选项关闭对话框。
    返回 (是否成功, 描述)。
    """
    # 前置：确保战斗已结束（与实际领取一致）
    if is_in_battle(win):
        ok, info = _wait_battle_end(win, timeout=60)
        if not ok:
            return False, info
    # 任务已在追踪时游戏不给重领（领取按钮不出现，修罗实测 20s 空等）→ 明确失败
    if task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS):
        return False, "任务追踪中已有五倍任务，无法验证领取（请先完成当前任务）"
    # 1. 走位到领取点（与实际领取一致）
    ok, info = _walk_to_claim_spot(win)
    if not ok:
        return False, info
    # 2. 领取入口：鼠标定位 → 点击打开对话框；点击后对话框未出现则
    #    小地图重定位后重试（与领取流程共用同一兜底助手）
    ok, info, src2, pt2, _frame = _click_entry_ensuring_dialog(
        win, log_tag="[五倍][验证]", hover_before_click=True,
        allow_auto_dialog=_arrive_by_walk)
    if not ok:
        return False, info
    # 3. 识别绿色选项：仅移动鼠标悬停，不点击（点击即领取）
    deadline = time.time() + CLAIM_DIALOG_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.3)
            continue
        items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        found = _find_claim_option(items, img_np)
        if found is not None:
            cx, cy, txt, _fallback, _cacheable = found
            human_move(win.rect.left + cx, win.rect.top + cy)
            log(f"[五倍][验证] 已移动鼠标到绿色选项「{txt}」({cx}, {cy})，"
                f"已定位到（不点击，验证时序与真实流程一致）", "SYS")
            # 4. 关闭对话框（不领取）：点拒绝选项「事态严重，我等退散」
            #    关闭（点屏幕中间也可关闭，用户 2026-11-09 确认；拒绝
            #    未识别时兜底点屏幕中间）
            _close_dialog_without_claim(win, items, img_np)
            _close_kept_claim_map(win)
            pos_desc = (f"{src2} ({pt2[0]}, {pt2[1]})"
                        if pt2 is not None else src2)
            return True, f"验证通过：{pos_desc}，选项「{txt}」({cx}, {cy})"
        time.sleep(0.3)
    # 对话框未出现或选项未识别：点屏幕中间清理后失败
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    _close_kept_claim_map(win)
    return False, "对话框选项未识别（未领取，已尝试关闭对话框）"


def _auto_create_team_once(win):
    """自动创建队伍一次（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.auto_create_team_once(win)


def run_loop(win, cycle_interval=1.0):
    """五倍主循环：领任务 → 寻路 → 对话开打 → 战斗 → 返程 → 循环领取。

    领取逻辑（用户确认，队伍固定 5 人）：
    1. 检查队伍开关开启时：不在领取点先预检队伍（身份+人数，一次
       面板开合）——人数满足走位后直接领取（不重复开面板），缺人
       走位后等 10s 进入监控循环正常轮询，瞬态失败原地重查不走位
       （非队长不白走寻路）；队长走到领取点后进入监控循环——查
       人数，缺人则从申请加入面板允许一名申请人并立即重查，人满才领取
    2. 首次领取成功后不再主动检查队伍（_team_checked），直到领取
       被拒弹「前途凶险…」才重入监控补人循环（同上）；开关关闭时
       被拒不补人（可能不是队长），仅重试领取
    3. 任务追踪中已有五倍任务（续跑）→ 跳过领取，直接跟踪

    结束条件：完成任务次数达到设置的次数上限（通用设置-任务次数）。
    返回结束原因描述。
    """
    global _fight_via_kanda, _battle_failed_reason, _battle_failed_reclaim, \
        _rejoin_deferred, _battle_recovery_pending, _team_checked, \
        _task_gone_last_round, _xj_need_replace, _manual_reclaim_pending, \
        _replace_fail_streak, _hpg_task_seen, _shout_text, _returned_last_round, \
        _kuimulang_on, _last_replace_at
    max_rounds = load_task_counts().get(TASK_MODE, 0)
    log(f"[五倍] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}", "SYS")
    log(f"[五倍] 领取点宝象国 {CLAIM_SPOT[0]},{CLAIM_SPOT[1]}，队伍固定 5 人", "SYS")
    # 检查队伍开关（任务设置-五倍设置，默认开启）：开启时领取前判定
    # 队长身份并监控人数（缺人自动补），非队长仅保持战斗线程；
    # 关闭时跳过全部队伍检查直接领取（可能不是队长，被拒也不补人）
    check_team = load_wubei_check_team()
    log(f"[五倍] 检查队伍: {'开（领取前监控补人）' if check_team else '关（跳过队伍检查）'}", "SYS")
    auto_kick = load_wubei_auto_kick_away()
    auto_kick_txt = (f"开（{load_wubei_kick_away_minutes()} 分钟未归队请离）"
                     if auto_kick else "关（不自动请离，组号队员归队照常）")
    log(f"[五倍] 暂离超时自动请离: {auto_kick_txt}", "SYS")
    # 自动巫医（通用设置开关，默认开、每 5 轮一次，与修罗一致）：每 N 轮
    # 领取后无条件前往宝象国巫医 NPC 医治，血蓝正常也照常
    # （对话框处理复用战斗线程逻辑）
    auto_wuyi = load_wubei_auto_wuyi()
    wuyi_interval = max(1, load_wubei_wuyi_interval())
    log(f"[五倍] 自动巫医: {'开' if auto_wuyi else '关'}"
        + (f"（每 {wuyi_interval} 轮）" if auto_wuyi else ""), "SYS")
    # 自动修理装备（通用设置开关，默认开、每 30 场战斗一次）：每轮领取后
    # 按今日累计战斗场次判断，满足即前往洛阳城修理（repair.py）
    auto_repair = load_wubei_auto_repair()
    repair_interval = max(1, load_wubei_repair_interval())
    log(f"[五倍] 自动修理装备: {'开' if auto_repair else '关'}"
        + (f"（每 {repair_interval} 场战斗）" if auto_repair else ""), "SYS")
    # 兼容无快捷寻路（五倍设置，默认开启，用户 2026-11-23）：领取成功后
    # 任务追踪面板没有降魔任务时，打开任务栏（Alt+Q）识别任务目标并
    # 手动寻路；有追踪时完全走原 follow 流程，不受影响
    manual_nav = load_wubei_manual_nav()
    # 强制手动寻路（五倍设置，默认关闭，测试用；与修罗同款）：即使有
    # 任务追踪（快捷寻路可用）也走手动寻路；开启时视同打开兼容无快捷寻路
    force_manual = load_wubei_force_manual()
    manual_enabled = manual_nav or force_manual
    if force_manual and not manual_nav:
        log("[五倍] 强制手动寻路已开启（兼容无快捷寻路开关关闭，"
            "按开启处理）", "SYS")
    log(f"[五倍] 兼容无快捷寻路: "
        f"{'开（无任务追踪时打开任务栏手动寻路）' if manual_enabled else '关'}"
        + ("；强制手动寻路: 开（忽略任务追踪）" if force_manual else ""), "SYS")
    # 领取奎木狼任务开关（五倍设置，默认开）：关闭时追踪文案含奎木狼
    # 即重新领取替换（逻辑同锁妖网——跟随期检查共用此全局，免每轮询
    # 读 KeyValue）
    _kuimulang_on = load_wubei_kuimulang_switch()
    log(f"[五倍] 领取奎木狼任务: {'开' if _kuimulang_on else '关（奎木狼任务重新领取替换）'}", "SYS")
    _shout_text = load_wubei_shout_text() if load_wubei_shout_switch() else ""
    if _shout_text:
        log(f"[五倍] 缺人自动喊话: 开（{_shout_text}，最短间隔 {SHOUT_MIN_INTERVAL}s）", "SYS")
    # 自动创建队伍（五倍设置开关，默认开启）：任务开始时若无队伍自动
    # 创建（组队按钮 → 菜单「创建队伍」），创建成功后走正常队伍检查与
    # 补人流程；已有队伍时本开关无其他逻辑。战斗中不操作（组队菜单会
    # 遮挡战斗操作），顺延到战斗结束后的首次检查。
    # 合并执行（2026-11-11 组号逻辑优化）：开启「检查队伍」时不再单独
    # 开一次菜单查「是否已组队」——自动创建并入首次队伍面板打开（组号
    # 走 startup_check，单号走首次领取前队伍检查），同一次菜单打开完成
    # 「有无队伍 / 开面板 / 缺队伍则创建」，省重复点击组队按钮；仅
    # 「检查队伍」关闭（没有可合并的检查）时才单独执行。
    auto_create = load_wubei_auto_create_team()
    log(f"[五倍] 自动创建队伍: {'开（无队伍时任务开始自动创建）' if auto_create else '关'}", "SYS")
    # 申请待处理态清场（2026-11-07 用户结论，日志 22:03 教训）：启动时
    # 组队按钮为 zudui_item2（有人申请）即确定性队长，但申请态下组队
    # 菜单打不开、自动创建与组号启动检查都必失败；先点按钮开面板 →
    # 清空申请列表 → 关面板，再走正常队伍查询（缺人由监控循环喊话等
    # 新申请）。战斗中按钮不可点：顺延到主循环首个非战斗轮次（一次即消费）
    pending_apply_clear = True
    if not is_in_battle(win):
        pending_apply_clear = False
        hit, apply_clear_info = team.clear_pending_apply(win)
        if hit:
            log(f"[五倍] 启动清场: {apply_clear_info}", "SYS")
    else:
        log("[五倍] 战斗中，申请待处理态清场顺延至战斗结束", "INFO")
    pending_create = auto_create
    if pending_create and not check_team:
        # 检查队伍关闭：没有可合并的队伍检查，自动创建单独执行（原链路）
        if not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        else:
            log("[五倍] 战斗中，自动创建队伍顺延至战斗结束", "INFO")

    done = app_utils.task_progress_done(win, TASK_MODE)  # 当天已完成（跨重启持久）
    if done:
        log(f"[五倍] 恢复当天进度: 已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[五倍] 当天进度已达上限 {done}/{max_rounds}，无需再执行", "SYS")
        return f"已完成 {done} 次五倍任务，达到次数上限 {max_rounds}"
    # 组号专用（高级设置开关，默认开启）：一窗口多 Tab 多账号时激活，
    # 队长带队、队员按账号配置挂战斗/巫医/补血蓝。激活时要求「检查
    # 队伍」开关必须开启（队员身份靠队伍面板匹配，用户 2026-11-07
    # 指定）；队长判定后检查队员组号战斗动作设置，缺失即停止任务
    # 提示先设置。已登录 Tab <2（单号）不激活，行为与旧版完全一致。
    tab_group.init_task(win, TASK_MODE, load_wubei_tab_group())
    group_leader_confirmed = False  # 组号启动检查已确认队长：首次领取前不再
                                    # 为身份判定开面板（2026-11-11）
    group_team_count = None  # 组号启动检查面板昵称人数下限（None=未读到）：
                             # 达到 5 人时首次领取前免队伍检查（2026-11-11）
    if tab_group.active():
        if not check_team:
            log("[五倍] 组号模式要求开启「检查队伍」开关（五倍设置），停止任务，请开启后重新启动", "ERROR")
            return "组号模式：请先在五倍设置开启「检查队伍」开关后重新启动"
        # 启动检查一次开面板：队长判定 + 成员昵称读取（旧链路开 3 次）；
        # 自动创建队伍并入同一次菜单打开（未组队时直接点创建）
        ok_leader, leader_info, panel_names = tab_group.startup_check(
            win, create_if_missing=pending_create)
        pending_create = False  # 自动创建已在启动检查内消费（成败均不再单独创建）
        if not ok_leader:
            if "未组队" in leader_info:
                # 确定性未组队（启动前解散队伍等）：组号降级关闭（隐藏
                # 组号入口），按普通非队长模式继续运行——任务循环
                # check_team_min → 保持模式（2026-11-07 用户反馈：
                # 未组队不应停止任务）
                tab_group.deactivate_group(reason=leader_info)
                log(f"[五倍] {leader_info}，组号降级为普通非队长模式继续运行", "WARN")
            else:
                log(f"[五倍] {leader_info}，停止任务（组号模式要求队长带队，请在队长 Tab 下启动）", "ERROR")
                return f"组号模式：{leader_info}，请在队长 Tab 下启动任务"
        else:
            missing, member_info = tab_group.startup_member_check(win, panel_names)
            if missing:
                names = "、".join(f"{m['name']}({m['id']})" for m in missing)
                log(f"[五倍] 组号队员 {names} 未设置战斗动作，停止任务"
                    f"（请在「组号」设置面板设置后重新启动）", "ERROR")
                return f"组号模式：请在「组号」设置面板为 {names} 设置战斗动作后重新启动"
            log(f"[五倍] 组号启动检查: {member_info}", "SYS")
            # 启动检查已确认队长：首次领取前的队伍检查用本快照替代，
            # 抢盒子的队长规则依赖此记录（跳过检查时无 check_team_min）
            team.record_leader_status(True)
            group_leader_confirmed = True
            group_team_count = tab_group.startup_team_count(panel_names)
            if group_team_count is not None:
                log(f"[五倍] 组号启动检查：队伍面板可读成员 {group_team_count} 人"
                    f"（人数下限，满 5 人免首次领取前队伍检查）", "INFO")
            acts = tab_group.leader_battle_actions()
            log(f"[五倍] 组号队长战斗动作: 人物 {acts['char']}，召唤兽 {acts['beast']}"
                + ("（本账号组号设置）" if tab_group.load_group_actions().get(tab_group.leader_id())
                   else "（通用战斗设置）"), "SYS")
    round_no = 0
    while True:
        try:
            # 组号护栏：pass 切回失败残留时先回队长 Tab 再走本轮流程
            if tab_group.active() and not tab_group.ensure_leader_tab(win):
                time.sleep(cycle_interval)
                continue
            # 战斗等待放在轮次日志与计数之前：等待战斗结束的空转不应
            # 刷「第 N 轮」日志或推高 round_no（2026-11-11 实测空转一次
            # 战斗刷 50+ 轮，且影响 auto_wuyi 的轮次相位）。战斗线程
            # 确认状态优先（廉价读），单帧模板漏匹配不会漏判。
            if battle_watch_in_battle() or is_in_battle(win):
                time.sleep(cycle_interval)
                continue
            round_no += 1
            log(f"[五倍] ==== 第 {round_no} 轮 ====", "SYS")
            # 申请待处理态清场顺延（启动时战斗中）：战斗结束后的首个
            # 非战斗轮次执行，一次即消费；先清场后创建——清场后按钮
            # 恢复普通态，创建流程的菜单才能打开
            if pending_apply_clear:
                pending_apply_clear = False
                hit, apply_clear_info = team.clear_pending_apply(win)
                if hit:
                    log(f"[五倍] 启动清场: {apply_clear_info}", "SYS")
            # 自动创建队伍顺延（启动时战斗中、检查队伍关闭）：战斗结束
            # 后的首个非战斗轮次单独执行，一次即消费；开启检查队伍时
            # 由首次队伍检查合并执行（见领取前队伍检查），这里不开菜单
            if pending_create and not check_team:
                pending_create = False
                _auto_create_team_once(win)
            # 0. 上一轮战斗失败恢复未完成（回宝象国失败）：本轮先重试
            #    恢复，不得回到任务跟踪——旧任务仍在追踪，直接继续跟踪
            #    会反复打同一任务（用户 2026-11-14 疑问的缺口）
            if _battle_recovery_pending:
                debug_overlay.set_phase("战斗失败恢复")  # 看板阶段
                status, rinfo = _recover_battle_failure(win, check_team)
                if status == "reclaim":
                    _battle_recovery_pending = False
                    log(f"[五倍] {rinfo}", "SYS")
                    # 已回宝象国：继续本轮（_battle_failed_reclaim 置位，
                    # 下面走领取/替换分支，直到领取成功才清除）
                else:
                    log(f"[五倍] {rinfo}", "WARN")
                    time.sleep(cycle_interval)
                    continue
            # 1. 领任务：任务追踪中已有五倍任务（续跑）→ 跳过领取，直接跟踪。
            #    上一轮已确认任务完成（follow_task 以任务消失为完成判据）时，
            #    本轮开始必然无任务——has_task（区域 OCR ~0.9s）只在可能
            #    续跑时检查（进程首轮或上轮跟踪失败未确认完成）
            claim_items = None  # 领取校验帧（续跑路径无，跟踪首轮自行截图+OCR）
            repair_round = False  # 本轮是否执行了自动修理（续跑路径不修理）
            manual_round = False  # 本轮是否走手动寻路（兼容无快捷寻路/强制手动寻路）
            manual_result = None  # 领取后预读的任务栏识别结果
            # 锁妖网捕捉/奎木狼开关关闭/显形镜按钮恢复失败：即使追踪中
            # 已有任务也走领取分支重新领取替换（用户 2026-10-11 确认
            # 游戏允许重领替换）
            if _task_gone_last_round:
                task_exists = False
                suoyaowang = False
                kuimulang = False
            else:
                # 一次截帧判定任务存在 + 锁妖网/奎木狼文案（性能审计 B；
                # 面板门控只作用于任务存在判定，见 _track_state——面板
                # 缺席按无任务走领取，不阻塞领取流程，用户 2026-11-11）
                task_exists, suoyaowang, kuimulang = _track_state(win)
            xj_replace = _xj_need_replace
            _xj_need_replace = False  # 消费替换请求（本轮走领取分支）
            battle_replace = _battle_failed_reclaim
            # 战斗失败待重领**不在这里消费**：保持到领取成功（2026-11-26
            # 实机——回城后领取被「队伍人数不足」打断，标记被消费后下一轮
            # 按「已有任务」续跑打过期的失败任务，人补齐也不重领）
            manual_reclaim = _manual_reclaim_pending
            _manual_reclaim_pending = False  # 消费手动寻路重领请求
            kuimulang_replace = kuimulang and not _kuimulang_on
            need_replace = (task_exists and (suoyaowang or kuimulang_replace
                                             or xj_replace or battle_replace)) \
                or manual_reclaim
            if task_exists and not need_replace:
                # 续跑：非对话开打进入（契约：仅对话开打战斗结束才返程，
                # 否则黄袍怪多杀第 2/3 杀遭遇战后会误返程——审计问题 4）
                _fight_via_kanda = False
                if force_manual:
                    # 强制手动寻路：有追踪也忽略快捷寻路，手动回合开头
                    # 自行读任务栏（pre_result=None）；手动链路无法推进
                    # 的暗雷/锁妖网由 _manual_nav_round 置重领标志
                    manual_round = True
                    log("[五倍][手动] 强制手动寻路：忽略任务追踪，"
                        "直接走任务栏手动寻路", "SYS")
                else:
                    log("[五倍] 任务追踪中已有五倍任务，直接跟踪", "SYS")
            else:
                if need_replace:
                    # 连续重领间隔（用户 2026-10-29）：距上次替换领取不足
                    # REPLACE_INTERVAL 秒先补足等待——首次替换
                    # （_last_replace_at=0）直接执行；替换后新任务仍是
                    # 锁妖网/奎木狼时每轮间隔 6s，防连续快速重领
                    if _last_replace_at:
                        wait = _last_replace_at + REPLACE_INTERVAL - time.time()
                        if wait > 0:
                            log(f"[五倍] 距上次替换领取不足 {REPLACE_INTERVAL}s，"
                                f"等待 {wait:.1f}s 后重新领取替换", "INFO")
                            time.sleep(wait)
                    if suoyaowang:
                        log(f"[五倍] 任务为「{SUOYAOWANG_TRACK_TEXT}」，重新领取替换任务", "WARN")
                    elif kuimulang_replace:
                        log(f"[五倍] 任务为奎木狼任务（{KUIMULANG_TRACK_TEXT}，"
                            f"领取奎木狼开关关闭），重新领取替换任务", "WARN")
                    elif battle_replace:
                        log("[五倍] 战斗失败，重新领取替换任务", "WARN")
                    elif manual_reclaim:
                        log("[五倍][手动] 手动寻路无法推进（暗雷/锁妖网"
                            "或回合失败），重新领取替换任务", "WARN")
                    else:
                        log("[五倍] 显形镜任务按钮点击失败，重新领取替换任务", "WARN")
                if _task_gone_last_round:
                    _task_gone_last_round = False
                    log("[五倍] 上一轮已确认任务完成，跳过任务检查，直接领取", "INFO")
                # 首次领取前队长判定（检查队伍开关 + _team_checked 双门控；
                # 关闭开关时完全跳过，对齐修罗）：已在领取点附近时跳过
                # 非队长判定（返程落点就在领取点，监控循环马上会检查——
                # 先查再走位会让面板连续开合两次，一次开合实测 5~7s）；
                # 不在领取点则先判定身份，非队长不白走寻路
                pre_status = None  # 预检结果（ready/wait）：走位后按结果
                                   # 分支，避免监控循环重复开面板检查
                if check_team and not _team_checked:
                    if group_leader_confirmed:
                        # 组号启动检查刚在同一面板打开内确认过队长与
                        # 成员（2026-11-11 优化）：不再为首次领取重开
                        # 面板。人数取面板昵称下限——达标直接领取
                        # （ready），不足/未读到则走位后由监控循环补人
                        if group_team_count is not None and group_team_count >= 5:
                            pre_status = "ready"
                            log(f"[五倍] 组号启动检查已确认队伍 {group_team_count}/5 人，"
                                f"跳过首次领取前队伍检查", "SYS")
                        elif group_team_count is not None:
                            log(f"[五倍] 组号启动检查读到 {group_team_count}/5 人，"
                                f"走位后进入监控循环补人", "SYS")
                        else:
                            log("[五倍] 组号启动检查已确认队长（人数未读到），"
                                "走位后进入监控循环检查", "SYS")
                    else:
                        img0 = win.capture(force_activate=False)
                        pos0 = game_map.read_map_position(win, img=img0) \
                            if img0 is not None else None
                        frame0 = cv2.cvtColor(np.asarray(img0), cv2.COLOR_RGB2BGR) \
                            if img0 is not None else None
                        # 按钮直达信号只在地图名读不出或为宝象国时可信
                        # （按钮模板与修罗领取按钮跨图误命中，见 _walk_to_claim_spot）
                        at_spot = _near_claim_spot(pos0, CLAIM_NEAR_TOLERANCE) \
                            or (frame0 is not None
                                and (pos0 is None or pos0[0].strip() == BAOXIANGGUO)
                                and game_map.match_frame_np(frame0, LINGQU_ICON) is not None)
                        if not at_spot:
                            # 瞬态失败（遮挡/按钮未命中/截图失败）原地按间隔
                            # 重查、不走位——瞬态下身份未定，走位会让非队长
                            # 白走寻路（用户 2026-10-27）；真实队长瞬态恢复后
                            # 原地通过检查再走位，无进度损失。确定性非队长
                            # 由 _keep_alive 处理。
                            # 自动创建队伍并入本次检查（同一次菜单打开）
                            # 战斗失败恢复后队长尚未回到宝象国：本次只读
                            # 身份/人数，不为暂离队员归队（见 _rejoin_deferred）
                            while True:
                                status, info = _check_team_with_retry(
                                    win, create_if_missing=pending_create,
                                    away_handling=not _rejoin_deferred)
                                pending_create = False  # 自动创建一次即消费
                                if status == "not_leader" \
                                        and team.is_definitive_not_leader(info):
                                    _keep_alive(win, info)
                                if status != "not_leader":
                                    pre_status = status
                                    break
                                interval = (TEAM_RECOG_RETRY_INTERVAL
                                            if "识别失败" in info
                                            else TEAM_CHECK_RETRY_INTERVAL)
                                log(f"[五倍] {info}（瞬态失败，{interval}s 后原地重查）", "WARN")
                                time.sleep(interval)
                elif pending_create and not is_in_battle(win):
                    # 首次领取前队伍检查已被「续跑任务」置位跳过
                    # （_team_checked）：自动创建无检查可合并，单独兜底一次；
                    # 战斗中不操作，顺延到下一轮
                    pending_create = False
                    _auto_create_team_once(win)
                # 队伍是否满都先走到领取点附近（缺人由监控循环补）。
                # 上一轮返程成功：落点必在宝象国，走位可信任按钮直达
                # 信号免位置 OCR；消费后复位，失败轮次保持位置门控
                just_returned = _returned_last_round
                _returned_last_round = False
                debug_overlay.set_phase("前往领取点")  # 看板阶段
                ok, info = _walk_to_claim_spot(win, just_returned=just_returned)
                if not ok:
                    log(f"[五倍] {info}", "WARN")
                    time.sleep(cycle_interval)
                    continue
                # 走位成功 = 队长已到宝象国领取点：解除队员归队推迟，
                # 后续监控/领取被拒补人链路可放心替暂离队员归队
                _rejoin_deferred = False
                if not check_team:
                    # 关闭队伍检查：不开面板判定身份，任务自行寻路即视为
                    # 队长（抢盒子的队长规则依赖此记录，见 battle._handle_hezi）
                    team.record_leader_status(True)
                if check_team and not _team_checked:
                    # 首次领取：监控循环（查人数 → 缺人补一名申请人 →
                    # 立即重查；人满才继续领取；非队长转保持模式不返回）。
                    # 预检已确认人数满足（ready）→ 直接领取不再开面板；
                    # 预检已知缺人（wait）→ 走位后等 10s 再进监控正常
                    # 轮询（面板刚开合过，立即重查是冗余的连续开合）；
                    # 预检未执行（已在领取点）→ 照常立即监控
                    if pre_status == "ready":
                        log("[五倍] 走位前队伍检查已通过（人数满足），直接领取", "SYS")
                    elif _arrival_claim_dialog_up(win):
                        # 到达领取点后领取对话框**确实已弹出**（小地图黄字
                        # 走位命中任务 NPC 名）：直接进领取流程点「领取」
                        # 选项，人数不足由领取流程自带的拒绝→监控补人处理
                        # （用户 2026-11-16 原则：只有对话框真的出现才跳过
                        # 队伍监控——没点中黄字时到达不会弹对话框，必须走
                        # 正常队伍监控，人满再领取；且模态对话框会拦住组队
                        # 菜单，监控在对话框在场时必然失败）。未组队时由
                        # 领取被拒后的监控首次检查自动创建（见 _claim_task
                        # create_team_if_missing）。
                        log("[五倍] 到达后领取对话框已自动弹出：跳过首次领取前"
                            "队伍监控，直接领取（人数不足走补人逻辑）", "SYS")
                    else:
                        if pre_status == "wait":
                            time.sleep(TEAM_CHECK_RETRY_INTERVAL)
                        if _arrival_claim_dialog_up(win, timeout=0.0):
                            # 预检等待期间角色才走到 NPC、对话框此时才弹出：
                            # 同样改走直接领取（对话框在场时监控开不了组队菜单）
                            log("[五倍] 领取对话框已自动弹出：跳过队伍监控，直接领取"
                                "（人数不足走补人逻辑）", "SYS")
                        else:
                            debug_overlay.set_phase("检查队伍")  # 看板阶段
                            log("[五倍] 首次领取前进入队伍监控循环（缺人自动补）", "SYS")
                            # 预检被跳过（已在领取点/组号人数不足）时，自动
                            # 创建并入监控的首次检查
                            _monitor_team_and_fill(win, create_if_missing=pending_create)
                            pending_create = False
                            log("[五倍] 队伍已满 5 人，开始领取", "SYS")
                # 替换校验（审计问题 3/5）：替换分支领取时旧任务仍在
                # 追踪面板，领取校验 has_task 恒真——领取后比对任务内容
                # 签名，签名未变化即替换未生效。连续失败达上限终止任务，
                # 防无限替换循环（每轮 ~25s 空转）
                prev_sig = None
                if need_replace:
                    t = task_tracker.get_task(win, TASK_TITLE)
                    prev_sig = task_tracker.task_signature(t) if t is not None else None
                # 领取任务（校验帧随返回值带出，跟踪首轮复用免重复 OCR）；
                # 队伍不足被拒时按开关决定是否重入监控补人循环
                debug_overlay.set_phase("领取任务")  # 看板阶段
                ok, info, claim_items = _claim_task(
                    win, allow_fill=check_team, allow_existing=need_replace,
                    create_team_if_missing=pending_create,
                    manual_nav=manual_enabled)
                if not ok:
                    # 战斗失败重领的领取失败不累计替换失败上限（同普通
                    # 领取失败：下轮重试，不因连续失败终止整个任务）
                    if need_replace and not battle_replace:
                        _replace_fail_streak += 1
                        if _replace_fail_streak >= REPLACE_FAIL_LIMIT:
                            return f"替换任务连续失败 {_replace_fail_streak} 次，终止任务（最后信息: {info}）"
                    log(f"[五倍] {info}", "WARN")
                    time.sleep(cycle_interval)
                    continue
                # 连续重领间隔起点（用户 2026-10-29）：替换领取成功记时刻，
                # 下轮仍须替换时距此满 6s 才再次重领；普通领取重置
                # （下一次替换重新视为首次、免等待）
                _last_replace_at = time.time() if need_replace else 0.0
                # 战斗失败待重领到此完成（领取已确认/已受理）：清除标记，
                # 下一轮按新任务正常续跑；领取失败时标记保持，下轮继续重领
                _battle_failed_reclaim = False
                # 战斗失败重领不做签名变化校验（用户 2026-11-14）：游戏
                # 可能给出同地点同文案的新任务，签名相同属正常；若领取
                # 实际未生效，下一轮继续打原任务即可自然重试，不按替换
                # 失败累计终止。锁妖网/奎木狼/显形镜替换仍严格校验。
                # 例外（2026-11-22 实机）：_claim_task 已用收尾对话框确认
                # 「领取已受理、游戏再次发放同文案任务」时不按替换失败
                # 计数——否则同文案任务连续 3 轮即终止整个五倍任务
                # （用户实报）；下轮按 REPLACE_INTERVAL 间隔继续替换。
                if _claim_same_task_ack:
                    log("[五倍] 替换校验：任务文案未变化但领取已受理"
                        "（同文案任务重新发放），不累计替换失败", "WARN")
                elif need_replace and prev_sig is not None and not battle_replace:
                    t2 = task_tracker.get_task(win, TASK_TITLE)
                    if t2 is not None and task_tracker.task_signature(t2) == prev_sig:
                        log("[五倍] 替换校验：任务签名未变化，替换未生效", "WARN")
                        _replace_fail_streak += 1
                        if _replace_fail_streak >= REPLACE_FAIL_LIMIT:
                            return f"替换任务连续失败 {_replace_fail_streak} 次，终止任务"
                        time.sleep(cycle_interval)
                        continue
                _replace_fail_streak = 0  # 领取/替换成功：失败计数清零
                log(f"[五倍] {info}", "SYS")
                team.record_leader_status(True)  # 领取成功必为队长（抢盒子队长规则靠此记录）
                _team_checked = True  # 首次领取成功：任务中不再主动检查队伍
                _reset_xianxingjing_state()  # 新任务：显形镜状态机复位
                _reset_huangpaoguai_state()  # 新任务：黄袍怪状态机复位
                _fight_via_kanda = False  # 新一轮开始：重置「看打！」进入战斗标记
                # 领取成功后清理 NPC 收尾对话框（否则滞留屏幕 10s+，
                # follow 对话区 OCR + 战斗线程巫医检查 + 看打 2x 兜底
                # 三重空烧，与修罗同款；2026-11-09 py-spy 实测）。
                # 确认帧模板分达标时同帧直接取消（与修罗同款优化）
                _dismiss_claim_dialog_after_claim(
                    win, score=_claim_confirm_dlg_score)
                # 兼容无快捷寻路（用户 2026-11-23）/强制手动寻路：领取
                # 成功但（无追踪或强制开启）→ 先打开任务栏读取任务目标。
                # 暗雷/锁妖网任务直接下一轮重领（不做无谓的巫医/修理
                # 行程，与 2026-11-23 修理顺序修正一致）；有效任务记下
                # 识别结果，巫医/修理之后走手动寻路。
                manual_round = False
                manual_result = None
                wuyi_round = auto_wuyi and round_no % wuyi_interval == 0
                # 预走路整轮抑制（用户 2026-11-24）：本轮有自动巫医时，
                # 巫医、修理行程与随后手动寻路都不预走（巫医后再出发）；
                # 每轮结束的 finally 统一复位，这里只在本轮为巫医轮次时置位
                map_nav.set_prewalk_suppressed(wuyi_round)
                if wuyi_round and manual_enabled:
                    log("[五倍][手动] 本轮有自动巫医，整轮不预走路"
                        "（巫医后再出发）", "SYS")
                if manual_enabled:
                    # 强制模式忽略追踪面板（免一次追踪 OCR，直接读任务栏）
                    tracker_has = (not force_manual
                                   and task_tracker.has_task(
                                       win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                                       fast_absent=True))
                    if force_manual or not tracker_has:
                        manual_result, minfo = \
                            task_panel.read_first_group_task(win)
                        if manual_result is None:
                            log(f"[五倍][手动] 任务栏读取失败: {minfo}", "WARN")
                            task_panel.close_task_panel(win)
                            time.sleep(cycle_interval)
                            continue
                        mrec = manual_result.get("recognition") or {}
                        # 识别摘要已由 read_first_group_task 打「任务识别」
                        # 行（用户 2026-11-24：日志只保留一行，不重复）
                        task_panel.close_task_panel(win)
                        if mrec.get("kind") == demon_task.KIND_RECLAIM:
                            _manual_reclaim_pending = True
                            log(f"[五倍][手动] 任务需重新领取替换"
                                f"（{mrec.get('reclaim_reason')}），"
                                f"本轮不做巫医/修理，下一轮重领",
                                "WARN")
                            time.sleep(cycle_interval)
                            continue
                        if not _kuimulang_on and _manual_is_kuimulang(mrec):
                            # 领取奎木狼开关关闭（手动无追踪路径）：与跟随期
                            # 替换同语义，本轮不做巫医/修理，下一轮重领替换
                            # （同暗雷/锁妖网的顺序修正）
                            _manual_reclaim_pending = True
                            log("[五倍][手动] 新领取任务为奎木狼任务"
                                "（领取奎木狼开关关闭），本轮不做巫医/修理，"
                                "下一轮重领替换", "WARN")
                            time.sleep(cycle_interval)
                            continue
                        manual_round = True
                        if force_manual:
                            log("[五倍][手动] 领取后强制手动寻路"
                                "（忽略任务追踪），改走任务栏手动寻路", "SYS")
                        else:
                            log("[五倍] 领取后任务追踪无降魔任务，"
                                "改走任务栏手动寻路", "SYS")
                # 自动巫医：每 N 轮领取后无条件前往宝象国巫医 NPC 医治，
                # 血蓝正常也照常（失败仅记日志，不阻断后续寻路）
                if wuyi_round:
                    debug_overlay.set_phase("自动巫医")  # 看板阶段
                    ok2, info2 = _auto_wuyi(win)
                    log(f"[五倍][巫医] {info2}", "SYS" if ok2 else "WARN")
                # 自动修理装备（用户流程，默认开、每 30 场战斗一次）：
                # 今日累计场次达到间隔 → 前往洛阳城修理（巫医之后：同图
                # 巫医先做，修理跨图后直接恢复寻路）；失败仅记日志，
                # 不阻断后续寻路。
                # 顺序修正（用户 2026-11-23）：新领取任务为锁妖网/奎木狼
                # （需重新领取替换）时不先修理——否则白跑洛阳城后被
                # 跟随期替换检测打回宝象国。修理顺延到替换成功后的领取轮。
                # 只在修理到期时做这次追踪检查（每 N 场一次，成本可忽略）
                repair_due = auto_repair and repair.is_due(
                    win, TASK_MODE, repair_interval)
                if repair_due:
                    replace_kind = _claimed_task_replace_kind(win)
                    if replace_kind:
                        log(f"[五倍] 新领取任务为{replace_kind}任务，需先重新"
                            f"领取替换；自动修理顺延到替换成功后", "WARN")
                        time.sleep(cycle_interval)
                        continue
                if repair_due:
                    repair_round = True
                    debug_overlay.set_phase("自动修理")  # 看板阶段
                    ok3, info3 = repair.auto_repair(win, TASK_MODE, prefix="五倍")
                    log(f"[五倍][修理] {info3}", "SYS" if ok3 else "WARN")
            # 2~4. 寻路 / 对话开打 / 战斗：由任务跟踪统一驱动
            #     （寻路点击绿字自动进行，对话开打走附加对话处理，
            #      战斗由战斗监控线程自动操作、跟踪中自动跳过）；
            #     领取校验帧传入后首轮跳过截图+OCR 立即点击绿字
            #     （修理行程后旧帧已过期——重新截帧识别）
            if manual_round:
                # 无任务追踪（兼容无快捷寻路）：任务栏识别结果已预读，
                # 手动寻路 → 白龙马模板候选开打 → 等战斗结束
                ok, info = _manual_nav_round(
                    win, pre_result=manual_result)
            else:
                try:
                    ok, info = _follow_to_done(
                        win, first_items=None if repair_round else claim_items)
                except ReplaceTaskError as e:
                    log(f"[五倍] 检测到「{e}」，中断跟踪，下一轮重新领取替换",
                        "WARN")
                    time.sleep(cycle_interval)
                    continue
            if not ok:
                failed_by_battle = _battle_failed_reason is not None
                if not failed_by_battle:
                    # 兜底（用户 2026-11-14 疑问）：非战斗失败返回（如跟踪
                    # 300s 超时）时若人在轮回司，说明战败但战斗结束信号未
                    # 采到/判定漏检——同样按战斗失败恢复，避免下一轮对着
                    # 同一任务从轮回司继续跟踪、反复打同一任务
                    img = win.capture(force_activate=False)
                    pos = game_map.read_map_position(win, img=img) \
                        if img is not None else None
                    if team.is_in_lunhuisi(pos):
                        _battle_failed_reason = "dead"
                        log("[五倍] 跟踪失败且人在轮回司，按战斗失败处理", "WARN")
                        failed_by_battle = True
                if failed_by_battle:
                    # 任务战斗失败（用户 2026-11-14）：五倍不取消任务，
                    # 回宝象国后下一轮直接重新领取替换；非队长转保持
                    # 模式并自动归队
                    _battle_failed_reason = None
                    debug_overlay.set_phase("战斗失败恢复")  # 看板阶段
                    status, rinfo = _recover_battle_failure(win, check_team)
                    log(f"[五倍] {rinfo}",
                        "SYS" if status == "reclaim" else "WARN")
                    time.sleep(cycle_interval)
                    continue
                if manual_round:
                    # 手动回合失败（寻路/模板未出现等）：下一轮强制走
                    # 领取/替换分支重新领取，防对着同一任务无限重试手动
                    # 链路（五倍不取消任务，重领即替换；与无追踪模式
                    # 「失败下一轮重新领取」同语义）
                    _manual_reclaim_pending = True
                log(f"[五倍] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            # 5. 返程：战斗结束且任务追踪中确实没有任务才返程（用户确认：
            #    黄袍怪任务要杀多次，两场战斗之间追踪可能瞬时为空，follow
            #    的消失确认会误判完成——黄袍怪轮次返程前 4s 窗口内连续复查，
            #    任一帧任务仍在即不返程并恢复跟踪。其他任务单次检查
            #    （对齐修罗；无条件 4s 窗口实测拖慢每轮返程 ~4s，
            #    2026-10-12 按 _hpg_task_seen 门控）。复查用 fast_absent：
            #    标题条模板未命中且无遮挡面板时跳过区域 OCR（面板缺席
            #    场景实测 ~0.22s → ~0.12s；命中照常 OCR）——仅确认消失
            #    方向可用，领取校验类 has_task 不得开启
            if manual_round:
                # 手动寻路回合的任务状态已由任务栏读取确认（多杀在回合
                # 内自行复核）——任务追踪可能是残留渲染（强制手动寻路
                # 时任务一直在追踪），不再复查，直接进入返程判断
                still_tracked = False
            elif _hpg_task_seen:
                recheck_deadline = time.time() + 4.0
                still_tracked = False
                while time.time() < recheck_deadline:
                    if task_tracker.has_task(win, TASK_TITLE,
                                             TASK_FALLBACK_TEXTS,
                                             fast_absent=True):
                        still_tracked = True
                        break
                    time.sleep(1.0)
            else:
                still_tracked = task_tracker.has_task(win, TASK_TITLE,
                                                      TASK_FALLBACK_TEXTS,
                                                      fast_absent=True)
            if still_tracked:
                _task_gone_last_round = False  # 恢复跟踪：下一轮 has_task 续跑
                log("[五倍] 返程前复查任务仍在追踪（多杀任务），跳过返程继续跟踪", "WARN")
                time.sleep(cycle_interval)
                continue
            _task_gone_last_round = True  # 任务消失已确认：下一轮跳过 has_task 检查
            # 仅「看打！」/对话开打进入的战斗结束后才返程（背包任务
            # 储物格右键五倍回城符回宝象国），其他方式进入的战斗不返程
            if _fight_via_kanda:
                debug_overlay.set_phase("返程")  # 看板阶段
                ok, info = _return_to_npc(win)
                if not ok:
                    log(f"[五倍] {info}", "WARN")
                    time.sleep(cycle_interval)
                    continue
                _returned_last_round = True  # 落点必在宝象国：下轮走位免位置门控
            done += 1
            app_utils.task_progress_add(win, TASK_MODE, done)
            total = max_rounds if max_rounds > 0 else "∞"
            debug_overlay.set_progress(f"{done}/{total}")
            debug_overlay.record_round()  # 统计页：完成轮次计数
            log(f"[五倍] 本轮五倍任务完成（{done}/{total}）", "SYS")
            if 0 < max_rounds <= done:
                return f"已完成 {done} 次五倍任务，达到次数上限 {max_rounds}"
            # 成功路径不加轮次间隔：返程流程结尾已有 5s 位置识别等待，
            # 游戏状态已稳定，下一轮直接读位置领取即可（间隔仅保留在
            # 失败重试路径，防快速失败模式紧循环空转）
        except Exception as e:
            log(f"[五倍] 主循环异常: {e}", "WARN")
            log(traceback.format_exc(), "WARN")  # 完整堆栈定位异常行
            time.sleep(cycle_interval)
        finally:
            # 每轮结束复位预走路抑制（巫医轮次整轮抑制）：continue/异常/
            # 任务返回都先走本行，防置位状态遗留到下一轮或其他任务
            map_nav.set_prewalk_suppressed(False)
