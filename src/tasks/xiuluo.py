"""修罗任务自动化。

流程（与五环基本一致）：
0. 任务追踪中已有修罗任务（续跑）→ 跳过领取，直接跟踪
1. 领任务（已实现）：灵兽村领取点
   1.0 非队长 → 核心流程不执行，任务保持运行仅战斗线程自动操作
   1.1 队长先走到领取点附近（队伍是否满都先走位）：
       已在领取点 110,90 附近（±15）→ 跳过寻路；
       不在灵兽村 → 世界地图点击灵兽村图标 → 小地图点击 (603,392) 寻路；
       在灵兽村但不在领取点附近 → 直接打开小地图点击 (603,392) 寻路
       寻路等待到达 110,90（±5，更严格：走动中识图点击容易点不到）
   1.2 到达后进入队伍监控循环（通用设置-修罗设置，仅队长生效）：
       查人数（最少人数按设置）→ 缺人从申请加入面板允许申请人
       （每允许一人立即重查；无申请人 10 秒后重查）→ 人满才领取；
       队长被转移则转 1.0 非队长模式
   1.3 识图 liuluo_lingqu.png 点击 → 对话框点绿色选项「闲来无事，要我帮忙吗」
       → 校验任务出现在追踪面板；若出现「修罗的战斗力异常强大…」提示
       （队伍数量小于 3）→ 点击屏幕中间一次关闭对话框；检查队伍开启
       时重入 1.2 监控补人循环（人满下轮重试领取），关闭时本轮领取失败
       （被拒→补人→重领全链路时序详见 docs/xiuluo-team-fill-flow.md）
   1.4 领取后对话框「今日已完成次数：N」解析已完成次数（辅助完成次数记录）
2. 寻路：点击任务追踪绿字自动寻路（复用 workflows.follow.follow_task）
3. 对话开打：寻路到达后出现对话面板 → 点击绿色选项「看打！」进入战斗
   （点击成功标记本轮战斗由「看打！」进入）
4. 战斗：战斗由 battle.watch_loop 线程自动操作；follow_task 战斗中自动跳过识别
   战斗失败（用户 2026-11-14）：战斗结束任务仍在追踪、或战死落轮回司
   → 队长走世界地图/小地图寻路回灵兽村（**修罗回城符只有任务完成才能
   使用**，战斗失败/死亡时不可用——用户 2026-11-26 确认，恢复链路不得
   再尝试回城符）→ 点「我想
   取消任务」→ 二次确认弹窗「你真的要取消任务？」点「是」（用户
   2026-11-15）→ 从「是」点击起 6s 后重新领取（重新领取前强制队伍检查：
   暂离/组号队员归队/超时请离/补人）；身上已无任务时游戏提示「你身上
   都没有任务，不要来烦我。」→ 点屏幕中间关闭并按任务不存在处理，
   直接回正常领取（用户 2026-11-21，不判失败）；非队长不取消/重领，
   转保持模式并自动归队
5. 返程：战斗结束后用修罗回城符回灵兽村（仅「看打！」进入的战斗才返程，
   其他方式进入的战斗不自动返程）：返程前 has_task 复查任务确已消失
   （单轮消失确认的兜底）→ 打开背包 → 打开任务储物格
   （box_task/box_task_selected 双模板比分数判定）→ 右键修罗回城符
   → 关闭世界地图/小地图/背包
6. 循环往复；达到次数上限时结束任务进程

追踪面板标题实测（2026-10-08）：真实标题为「修罗任务[常规玩法]」，但
「修罗」前缀是彩色徽标渲染，OCR 时有时无（实测读成「任务【常规玩法］」），
匹配串用两种渲染的公共子串「常规玩法」；面板中「狂风修罗」等无方括号
干扰行不含该子串，不会抢锚点。
"""
import re
import random
import time

import cv2
import numpy as np
from PIL import Image  # 对话框区域 2x 放大重识别（看打选项 OCR 漏检兜底）

from ..core.app_utils import human_click, human_move, precise_click, log, move_away, norm_text
from ..core import app_utils  # 高性能模式共享设施（固定位置缓存点击）
from ..device import task_tracker  # 任务追踪面板操作
from ..device import map as game_map  # 地图操作（世界地图/小地图/位置识别）
from ..device import map_nav  # 手动寻路引擎（兼容无快捷寻路，用户 2026-11-20）
from ..device import world_target  # 世界区名字 OCR（手动寻路到达后的目标兜底）
from ..device import team  # 组队检查（领取前队伍人数检查，仅队长生效）
from ..core import debug_overlay  # 调试信息悬浮层（任务进度更新）
from ..device import status_bars  # 血蓝检测（自动巫医前置条件）
from ..device.battle import is_in_battle, is_in_battle_frame  # 战斗状态判定（统一在 battle.py 中实现）
from ..device.battle import WUYI_DIALOG_TEXTS  # 巫医对话框文案（自动巫医等待判定）
from ..device.battle import find_wuyi_option  # 「全部医治和修复」选项定位（验证模式自行点击）
from ..device import battle  # 巫医预期时间戳（点 NPC 后通知战斗线程切入 2s 高频检查）
from ..device import repair  # 自动修理装备（洛阳城，共享工具模块）
from ..core.settings import (load_task_counts, load_xiuluo_settings,
                             load_xiuluo_shout_switch,
                             load_xiuluo_shout_text,
                             load_xiuluo_check_team,
                             load_xiuluo_auto_create_team,
                             load_xiuluo_auto_rejoin,
                             load_xiuluo_auto_kick_away,
                             load_xiuluo_kick_away_minutes,
                             load_xiuluo_auto_wuyi,
                             load_xiuluo_wuyi_interval,
                             load_xiuluo_auto_repair,
                             load_xiuluo_repair_interval,
                             load_xiuluo_tab_group,
                             load_xiuluo_manual_nav,
                             load_xiuluo_force_manual)  # 任务次数上限/修罗设置/自动巫医/自动修理/自动归队/暂离请离/组号开关/手动寻路
from ..workflows.team_flow import TeamFlow  # 组队流程编排（检查/建队/补人/喊话/归队）
from ..workflows import follow  # 寻路期摄妖香续用（手动寻路行走期窗口）
from ..workflows import return_flow  # 返程流程编排（开箱/回程道具/清屏/归位）
from ..workflows import claim_flow  # 领取共享流程（选项/地图门控/校验探针）
from ..device import tab_group  # 组号模式（一窗口多 Tab）：初始化/队员 pass/抑制标志
from ..device.dialog_common import (_dialog_text_present, _norm_dialog_present,
                            _click_green_option_once, _fuzzy_contains,
                            SCREEN_CENTER_POS,
                            dialog_frame_score,
                            green_option_row_present,
                            PositionStillness,
                            DIALOG_FRAME_THRESHOLD,
                            WalkGuard)  # 对话框共享组件

# 任务模式与追踪面板标题（2026-10-08 日志+截图实测确认）
TASK_MODE = "修罗"           # 控制面板任务模式名（任务次数配置键）
TASK_TITLE = "常规玩法"       # 追踪面板标题匹配串：标题「修罗任务[常规玩法]」的
                              # 「修罗」前缀是彩色徽标，OCR 时有时无（实测读成
                              # 「任务【常规玩法］」→ has_task("修罗任务") 匹配
                              # 失败，领取验证误报 19s/9s 失败）——用两种渲染的
                              # 公共子串。「狂风修罗」等无方括号干扰行不含它，
                              # 锚点选取安全（不再抢锚点）
TASK_FALLBACK_TEXTS = ("消灭修罗",)  # has_task 兜底匹配串：标题整行被区域 OCR
                              # 漏检时（实测标题行完全缺失），用内容链接行
                              # 「前往…消灭修罗」判定任务存在——链接行检测稳定
                              # （0.82~0.88）且仅在任务存在时出现

# ---- 领取任务（灵兽村，用户实测） ----
LINGSHOUCUN = "灵兽村"                        # 位置识别地名（精确匹配；世界地图标签同名）
LINGQU_ICON = "xiuluo_lingqu.png"             # 修罗领取任务按钮（15.png 实测素材）
LINGSHOUCUN_SHIZHE_ICON = "xiuluo_lingshoucunshizhe.png"  # 灵兽村使者 NPC（识别到也可点击领取）
CLAIM_SPOT = (111, 90)                        # 领取点地图坐标（用户实测 111,90 附近）
SHIZHE_SPOT_BOX = (94, 78, 131, 112)         # 灵兽村使者领取点坐标框（用户 2026-10-21）：
                                             # 使者站位 (101,82)，框 x∈[94,131]、y∈[78,112]。
                                             # 按钮模板可见必可领取；仅识别到使者时须在
                                             # 框内才能领取（使者远距离也可见）。严格上下界
                                             # 判定——超出 +30px 可能落在其他可领取坐标
                                             # 范围（仍能领取），宽容差会把其他点误判为本点
CLAIM_NEAR_TOLERANCE = 15                     # 已在领取点附近判定容差（用户步 1.1）
CLAIM_NEAR_BTN_GRACE = 3.0                    # 位置近但按钮不可见时的渲染短窗口（秒）：
                                              # 窗口内按钮出现即免寻路，仍无走小地图重走
                                              # （实测返程落点 101,83 距领取点 12.2 单位，
                                              # 按钮不出现，旧逻辑入口空等 20s 需人工走位）
WALK_ARRIVE_TOLERANCE = 5                     # 寻路到达判定容差（用户步 1.2，更严格：
                                              # 走动中识图点击容易点不到）
LINGSHOU_MAP_POS = (627, 396)                 # 灵兽村小地图上领取点位置的点击点（绝对坐标，
                                              # 用户实测。2026-11-16 用户规则：小地图窗口位置
                                              # 固定——即使被拖走，下次打开也会恢复默认位置，
                                              # 固定绝对坐标即可）
CLAIM_COORD = (120, 88)                       # 领取点坐标化寻路坐标（旧固定像素 627,396 的
                                              # 标定反算值——点同一黄字任务点；坐标
                                              # 直点失败时回退用 LINGSHOU_MAP_POS）
CLAIM_DIALOG_OPTION = "闲来无事，要我帮忙吗"    # 领取对话框绿色选项（游戏内原文，实测用字）
CLAIM_OPTION_TAIL = "要我帮忙吗"               # 选项换行渲染时的尾部匹配串（实测完整文案
                                              # 永不单行命中，两次全靠尾部/兜底）
CLAIM_OPTION_NEEDLES = (norm_text(CLAIM_DIALOG_OPTION),
                        norm_text(CLAIM_OPTION_TAIL),
                        norm_text("帮忙"))  # 完整→尾部→兜底（供 claim_flow）
CLAIM_COUNT_TEXT = "今日已完成次数"            # 领取后对话框中的完成次数文案（辅助记录完成次数）
TEAM_WARNING_TEXT = "修罗的战斗力异常强大，千万要找齐伙伴再一同消灭。"  # 队伍数量小于 3 的提示（实测文案）
TEAM_CONFIRM_TEXT = "修罗的战斗力异常强大，你当前队伍的人数不足5人，确定要领取任务吗？"  # 领取确认弹窗（实测文案）
TEAM_CONFIRM_ACCEPT = "确定"           # 确认弹窗选项：接受领取
TEAM_CONFIRM_DECLINE = "我再想想"       # 确认弹窗选项：拒绝（等待补人）
CLAIM_ARRIVE_TIMEOUT = 90                     # 寻路到领取点的超时
CLAIM_ARRIVE_DIALOG_WAIT = 3.0                # 到达领取点后等待「自动弹出领取
                                              # 对话框」的短窗口（秒，仅小地图
                                              # 黄字走位模式）：窗口内未弹出按
                                              # 「没点中黄字」处理，走正常队伍
                                              # 监控（用户 2026-11-16 原则）
CLAIM_BUTTON_TIMEOUT = 20                     # 到达后等待领取任务按钮出现的超时
ENTRY_FIRST_WAIT = 4.5                         # 入口首轮等待：位置近判定可能误判（超出
                                               # 可点击范围入口不会出现），首轮只等 4.5s
                                               # （3 次 1.5s 轮询覆盖模板相位），未出现即
                                               # 小地图重走领取点再等一轮（五倍同款，
                                               # 实测 2026-10-12 修罗第 70 轮空等 20s
                                               # 需人工走位才恢复）
CLAIM_DIALOG_TIMEOUT = 15                     # 领取对话框处理超时
CLAIM_DIALOG_APPEAR_TIMEOUT = 4               # 点击领取入口后等待对话框出现的短窗口
                                              # （正常 ~1.5s 即出）：超时未见选项判定
                                              # 坐标不对，走小地图重定位兜底
CLAIM_DIALOG_FIXED_WAIT = (0.8, 1.2)          # 高性能缓存点击路径：入口点击后的固定渲染
                                              # 等待区间（秒，均匀随机取——用户 2026-10-26
                                              # 指定 0.8~1.2 随机，验证后反馈正确率）。
                                              # 固定等待较轮询信号更合理——轮询信号偶现
                                              # 异常致缓存点击点偏
TASK_BLOCK_REGION = (0, 225, 400, 310)        # 任务块裁剪区域（面板顶部：标题行 y~230-255
                                              # + 内容链接行 y~260-295，留余量）；2x 放大
                                              # 重识别用（修罗标题徽标漏检 + 插入滑动动画
                                              # 期间 det 失败——放大帧检出能力更强）。
                                              # 静态兜底；运行时由标题条模板动态推导
                                              # （见 _task_block_region：内容区顶-2、高 85）
CLAIM_FOLLOW_RECOVER_WINDOW = 30              # 领取后首次跟踪失败的补偿窗口（秒）：
                                              # 首次点击及其重试实测 9s、慢 OCR 下 ~20s；
                                              # 窗口外的同类失败视为跟踪中期，不补偿

# ---- 取消任务（用户 2026-11-14 指定：流程与领取一致——先点领取入口
#      模板打开对话框，取消时改点绿色选项「我想取消任务」） ----
CANCEL_DIALOG_OPTION = "我想取消任务"          # 取消任务对话框绿色选项（用户给出原文）
CANCEL_OPTION_TAIL = "取消任务"                # 选项换行渲染时的尾部匹配串（同领取：
                                              # 完整文案被 OCR 拆行时尾部可命中）
CANCEL_OPTION_NEEDLES = (norm_text(CANCEL_DIALOG_OPTION),
                         norm_text(CANCEL_OPTION_TAIL))  # 完整→尾部。杜绝裸「取消」
                                              # 兜底：取消确认弹窗的「取消」是放弃取消，
                                              # 裸关键词会把确认点反
CANCEL_VERIFY_WAIT = 10                       # 取消后等待任务从追踪面板消失的轮询时长
CANCEL_VERIFY_POLL_INTERVAL = 0.8             # 消失确认轮询间隔（同领取校验 0.8s）
CANCEL_VERIFY_GONE_POLLS = 2                  # 连续「无任务」确认轮数（防面板重绘
                                              # 瞬时漏检；与 follow 任务消失确认同思路）

# ---- 取消任务二次确认（用户 2026-11-15 实机补充）：点「我想取消任务」后
#      游戏弹出确认「你真的要取消任务？」，选项「是」/「不是」——必须点
#      「是」才真正取消；6s 重领间隔从点击「是」开始计时 ----
CANCEL_CONFIRM_TEXT = "你真的要取消任务？"     # 二次确认弹窗文案（用户给出原文；
                                             # 规范化去标点后模糊匹配）
CANCEL_CONFIRM_OPTION = "是"                 # 确认选项：整行等值匹配——「是」是
                                             # 「不是」的子串，子串/模糊匹配会把
                                             # 确认点成「不是」，取消不生效。
                                             # 1~2 字短选项区域引擎确定性漏检
                                             # （2026-11-15 用户真图），需 2x 放大
                                             # 兜底（见 _click_cancel_confirm_zoom）
CANCEL_CONFIRM_TIMEOUT = 10                   # 等待确认弹窗并点「是」的时长：弹窗
                                             # 随取消选项点击即时出现，10s 覆盖
                                             # OCR 偶发漏检后的下一轮询
CANCEL_CONFIRM_POLL_INTERVAL = 0.3            # 确认弹窗轮询间隔（同对话框选项轮询）

# ---- 无任务提示（用户 2026-11-21 实机）：点「我想取消任务」时若身上
#      没有修罗任务，游戏不弹「你真的要取消任务？」确认弹窗，而是提示
#      「你身上都没有任务，不要来烦我。」——点屏幕中间关闭提示对话框，
#      按任务已不存在处理并回到正常领取流程；不得判取消失败反复重走
#      取消，把战斗失败/手动寻路失败恢复链路卡死 ----
CANCEL_NO_TASK_TEXT = "你身上都没有任务"      # 游戏原文「你身上都没有任务，
                                             # 不要来烦我。」的核心句（句首
                                             # 已足够唯一：OCR 漏读尾部仍可
                                             # 命中，完整句个别误读也可模糊
                                             # 匹配）

# ---- 战斗失败恢复（用户 2026-11-14 指定）：作为队长，任务战斗失败 →
#      回灵兽村取消任务 → 6s 后重新领取；人数不足走既有检查暂离/补人流程 ----
CANCEL_RE_CLAIM_DELAY = 6                     # 取消任务后重新领取的等待（秒，用户指定；
                                              # 从确认弹窗点「是」开始计——取消校验
                                              # 轮询消耗的时间计入该间隔）
_lunhuisi_retry_count = 3                     # 战斗失败后回灵兽村的重试次数（世界地图/
                                              # 小地图寻路偶发失败，2026-11-11 日志
                                              # 死亡后首次打开失败、稍后成功）

# ---- 自动巫医（用户流程：领取后每 N 轮一次，无条件医治——血蓝正常
#      也照常巫医，2026-10-09 用户确认；对话框处理复用战斗线程逻辑） ----
WUYI_NPC_ICON = "xiuluo_lingshoucunwuyi.png"  # 巫医 NPC（点击打开医治对话框）
WUYI_SPOT = (111, 72)                         # 巫医 NPC 位置（用户实测；2026-11-21
                                              # 按坐标化实测微调，原 115,72）
WUYI_MAP_POS = (610, 442)                     # 小地图上巫医位置的点击点（窗口相对坐标，用户实测）
WUYI_NEAR_TOLERANCE = 7                       # 巫医附近的判定容差（严格：小距离移动，
                                              # 宽松容差会漏判偏移——用户确认）
WUYI_ARRIVE_TIMEOUT = 8                       # 走到巫医坐标附近的超时（领取点距巫医很近，
                                              # 实测走位 2~3s；位置 ±5/NPC 模板可见/位置由
                                              # 可读变缺失均算到达——单次尝试，用户 2026-10-09
                                              # 确认：走到附近超时 24s 不合理，压缩上限）
WUYI_NPC_TIMEOUT = 3                          # 到达后识别巫医 NPC 模板的窗口：3s 内未识别到
                                              # 即本次取消，下次轮到再试（用户 2026-10-09 确认）
WUYI_HANDLE_TIMEOUT = 12                      # 点击 NPC 后等待战斗线程处理对话框的超时
                                              # （用户 2026-10-28 指定 8s；2026-11-04 实测
                                              # 整链 = 对话框动画 ~2s + 2s 节奏相位空检 ~2s +
                                              # 医治动画 ~2s + 检测 ~1s，相位最差轮次恰好顶满
                                              # 8s 零余量——放宽到 12s 覆盖连续两次相位空检；
                                              # 超时后自行点击选项兜底，见 _run_wuyi_chain）
WUYI_BLOCK_DIALOG_TEXT = "阻止它为非作歹"     # 领取任务后弹出的遮挡对话框文案：面板遮挡巫医
                                              # NPC 模板（2026-10-31 用户反馈），点击屏幕中间
                                              # 取消后模板即恢复可见——仅巫医回合处理（领取后
                                              # 检查见 run_loop，到达窗口兜底见 _find_wuyi_npc）
WUYI_BLOCK_TIMEOUT = 3                       # 领取完成后等待该对话框出现的窗口：窗口内出现即
                                              # 取消；未出现直接去巫医（对话框可能走近巫医时
                                              # 才弹出，由 _find_wuyi_npc 到达窗口兜底）
CLAIM_VERIFY_WAIT = 5                         # 领取后任务进入追踪的正常轮询时长（秒）：
                                              # 超时未检索到 → 小地图重走领取点后仅再检索一次，
                                              # 仍无即判定失败（用户确认：多次重试无效）
CLAIM_VERIFY_WAIT_STALE = 20                  # 领取前有旧任务遗留面板时的轮询时长：
                                              # 旧任务未完成走回重领时面板刷新延迟实测约
                                              # 5-9s（2026-11-04 五倍日志），须等新任务签名
                                              # 变化才确认，正常 5s 窗口不够

# ---- 领取前队伍检查 ----
TEAM_CHECK_RETRY_INTERVAL = 10  # 缺人且无申请人可补时的重查间隔（秒）
TEAM_RECOG_RETRY_INTERVAL = 3   # 成员识别失败（OCR 噪声）时的重试间隔（秒）：
                                # 识别失败≠人数不足，等满 10s 纯属空转
SHOUT_MIN_INTERVAL = 30         # 缺人自动喊话最短间隔（秒，防刷屏）
_shout_text = ""                # 本轮喊话内容（设置内容，{种族}已替换；空=不喊话）
_team_flow = TeamFlow(
    prefix="[修罗]",
    min_members=lambda: load_xiuluo_settings()["min_members"],
    auto_rejoin=load_xiuluo_auto_rejoin, shout_text=lambda: _shout_text,
    check_retry_interval=TEAM_CHECK_RETRY_INTERVAL,
    recog_retry_interval=TEAM_RECOG_RETRY_INTERVAL,
    shout_min_interval=SHOUT_MIN_INTERVAL,
    # 暂离超时自动请离（修罗设置开关 + 分钟数，默认开/5 分钟）：
    # 队伍检查时传入 team.check_team_min；关闭时只停请离，组号暂离
    # 队员归队 pass 仍照常执行
    kick_overdue=load_xiuluo_auto_kick_away,
    kick_timeout=lambda: load_xiuluo_kick_away_minutes() * 60)

# ---- 对话开打（寻路到达后出现对话面板） ----
FIGHT_DIALOG_OPTION = "看打！"  # 对话面板绿色选项（点击进入战斗，游戏内原文）
_fight_via_kanda = False        # 本轮战斗是否由「看打！」进入（决定战后是否返程）
_fight_confirmed = False        # 本轮手动寻路是否已出现看打对话框（目标已确认：
                                # 用户 2026-12-03 规则——点标记或名字出现看打
                                # 就一定是对的，不再尝试其他标记/名字候选）
_battle_failed_reason = None    # 战斗失败原因（None=未失败；"task"=战后任务仍在
                                # 追踪；"dead"=战后落轮回司）：follow 的
                                # battle_end_handler 置位、主循环消费后走
                                # 队长取消重领 / 非队长归队恢复（用户 2026-11-14）
_manual_recovery_pending = False  # 手动寻路失败恢复未完成（回灵兽村/取消
                                # 任务失败）：下一轮开头先重试恢复，不得
                                # 直接进入领取（任务可能仍存在，入口只剩
                                # 取消选项，会每轮空转 15s）
_battle_recovery_pending = False  # 战斗失败恢复未完成（回灵兽村/取消任务失败）：
                                # 下一轮开始先重试恢复，不得回到任务跟踪——
                                # 旧任务仍在追踪，直接继续跟踪会反复打同一
                                # 任务（用户 2026-11-14 疑问的缺口）
_rejoin_deferred = False        # 队员归队推迟：战斗失败恢复后队长尚未到灵兽村
                                # 前，队伍检查不替暂离队员归队（2026-11-26
                                # 用户实机：轮回司归队会把队员传到轮回司，
                                # 队长再回城，队员还得二次归队）。走位到
                                # 领取点（已在灵兽村）后清除
_cancel_confirmed_at = None     # 最近一次点击取消确认弹窗「是」的时间戳：6s 重领
                                # 间隔的计时起点（用户 2026-11-15 指定从「是」
                                # 点击完成开始算；None=本次流程尚未点过确认）
_team_checked = False           # 队伍检查已通过（首次领取成功后置位）：
                                # 后续轮次跳过检查——用户确认每轮回程后开面板
                                # 检查耗时 5~7s，只需第一次领取前检查一次
_task_gone_last_round = False   # 上一轮任务消失已确认（follow_task 完成判据）：
                                # 下一轮开始必然无任务，跳过 has_task 检查
                                # （区域 OCR ~0.9s）；仅进程首轮/上轮跟踪失败
                                # 未确认时才检查（续跑场景）
_returned_last_round = False    # 上一轮返程成功（回城符已使用、落点必在
                                # 灵兽村）：下一轮领取时位置识别失败改为
                                # 轮询等待加载完成，不误走世界地图寻路
                                # （实测 12:30 传送加载超 8s 白走地图 ~11s）；
                                # 进入领取流程时消耗复位，仅对紧邻轮次生效
_claim_arrived_by_walk = False  # 本轮到达领取点是否经小地图点击走位：
                                # 仅这种到达方式 + 小地图「任务」勾选时，
                                # 游戏可能在到达时自动弹出领取对话框
                                # （用户 2026-11-16）——只在走位到达的领取
                                # 流程里检查自动对话框，站着/返程到达的
                                # 正常「找领取模板点击」流程不受影响
_claim_task_filter_on = None    # 开小地图时读到的「任务」筛选勾选状态：
                                # True=勾选（到达可能自动弹领取对话框）、
                                # False=未勾选（跳过自动对话框检查）、
                                # None=未识别（仍做门控检查，成本极低）
_claim_map_kept_open = False    # 小地图走位后领取对话框已自动弹出（模态）：
                                # 关地图点击会被对话框拦住，故保留地图直接
                                # 处理对话框；选项点掉后由 _claim_task 补关
_claim_arrive_dialog_frame = None  # 到达检查（_arrival_claim_dialog_up）已确认
                                # 的自动对话框帧 (items, img_np)：run_loop
                                # 检查后交给 _claim_task 复用点选项
                                # （免重截+重 OCR），用后即弃
_arrival_still = PositionStillness()  # 到达等待的点屏站定判定（位置文字区
                                # 像素对比，用户 2026-11-11 规则：寻路中
                                # 点屏会取消自动寻路）；每次到达等待开始时重置

# ---- 高性能模式（通用设置开关，共享设施见 app_utils：领取选项/看打
#      选项固定位置缓存点击 + 效果校验 + 识别回退；背包按钮缓存已下沉
#      到 bag.open_bag，各任务模块共用） ----
_fight_cached_used = False       # 当前这次看打对话框出现已试过缓存点击

# ---- 兼容无快捷寻路（手动寻路，用户 2026-11-20 接入）----
# 开关：修罗设置「兼容无快捷寻路」默认开。领取后追踪面板有修罗任务 →
# 原 follow 流程不受影响；没有（快捷寻路按次数被消耗）→ 从领取对话框
# 解析目的地 → map_nav 手动寻路 → 到达后点任务标记（xiuluo_renwu_marker
# 模板，用户 2026-11-21 提供的「任务」小牌）→ 看打；被面板挡住时
# Alt+A 隐藏界面再找标记，
# 点击直接进战斗同样算「看打进入」；战后回城符返程；失败回灵兽村
# 取消任务重新领取。目标点在地图边缘时游戏不渲染任务小牌（用户
# 2026-11-24 确认是任务设计），Alt+A 后仍无标记 → OCR 世界区名字
# 「xx修罗」兜底（领取对话框只给坐标没有完整名字，但目标名必为
# 「xx修罗」），点击名字上方 40px（名字渲染在角色下方）开打。
_claim_manual_dialog = False     # 本次领取是否以「对话框证据」确认（无任务
                                 # 追踪）：True → 主循环改走手动寻路分支
MANUAL_DEST_COORD_RE = re.compile(
    r"[（(]\s*(\d{1,4})\s*[,，]\s*(\d{1,4})\s*[)）]")
XIULUO_MARKER_ICON = "xiuluo_renwu_marker.png"  # 任务标记模板（用户
                                  # 2026-11-21 实测素材：NPC 头顶「任务」
                                  # 小牌，41x19 RGB）
MARKER_THRESHOLD = 0.8            # 标记匹配阈值（同 find_template 默认）
MARKER_MIN_GAP = 24               # 多命中重叠去重的最小中心间距（像素）
MARKER_DIALOG_WAIT = 1.5          # 点标记后等对话框/战斗的窗口（秒）
MARKER_BATTLE_START_TIMEOUT = 10.0  # 点「看打！」后等战斗场景出现超时
MANUAL_BATTLE_TIMEOUT = 300.0     # 手动寻路回合等战斗结束超时（战斗线程自动操作）
MANUAL_ALT_KEY = "a"              # Alt+A 隐藏界面（用户指定：释放面板遮挡看标记）
# 名字 OCR 兜底（用户 2026-11-24）：目标点在地图边缘时游戏不渲染任务
# 小牌；Alt+A 后仍无标记 → 世界区 OCR 名字。领取对话框只有坐标没有
# 完整名字，但目标名必为「xx修罗」（如 狂风修罗），按后缀匹配。
MANUAL_NAME_SUFFIXES = ("修罗", "修羅")  # 名字后缀别名（游戏字体偶发繁体输出）
# 2026-12-05 实机（万寿山 (109,5)「烈焰修罗」连点 3 轮无反应，Alt+A 后
# 才进战斗）：候选点击点只按扫描帧算一次；点到别的修罗会让人物自动走近
# （左键点地面不会走位，位置变化=点到 NPC），镜头随人物移动，后续候选
# 的屏幕坐标全部过期。现在每次点击后读 HUD 位置：人物位置变了 → 等站定/
# 接管（战斗/对话框）后重截帧重扫；位置没变 → 点击没落到本体，继续用
# 原帧下一个候选。全候选失败保存诊断帧（名字框+点击点，限频）核对 offset。
# 2026-12-05 龙窟七层（截图实证）：怪名标签是黄字，玩家名/称谓/聊天不是
# 黄字——名字兜底只接受黄字行（world_target yellow_only），排除点到
# 玩家；地图下边目标的怪名在屏幕最下方（名框实测 y782-799），旧 OCR
# 条带底边 760 会漏，已延到 812；角色名标签屏幕位置判地图上/下边
# （正常≈581、下边≈766），下边过滤屏幕中线以上、最下面优先点击
# （上边反向，阈值待实机标定）。规则同样适用于五倍名字兜底。
MANUAL_NAME_MAX_CLICKS = 4        # 名字兜底总点击次数上限（重扫后累计，
                                  # 防走动重扫死循环；用户 2026-12-14 定）
MANUAL_NAME_BUDGET = 30.0         # 名字兜底总耗时上限（秒；走动等待+重扫累计，
                                  # 用户 2026-12-14 定）
NAME_SETTLE_MAX = 8.0             # 点击后人物被带走时等站定/接管的时长上限
                                  # （秒；目标在领取坐标附近，1-2s 即到，
                                  # 8s 覆盖点到远处修罗的走近）
NAME_SETTLE_POLL = 0.4            # 走动等待轮询间隔（秒）
# ---- 到达后目标被人物/叠绘遮挡：走开拉开视角再重扫（用户 2026-12-03 确认）----
# 手动寻路点击的地图点就是任务坐标本身，客户端会走到坐标格上（map_nav 的
# ±10 到达判定只是我们的检查，不会让客户端提前停）。人物本体+坐骑特效压
# 在修罗身上时任务标记/名字都找不到，名字上方 40px 的点击点也会落在人物
# 自己身上（2026-12-03 11:29 洛阳城实机：目标 (172,65)、人物站位 (171,66)，
# 标记 0、Alt+A 0、名字 OCR 读到「惧速修罗」但点击无反应，最终回城取消
# 重领）。
# 2026-12-04 实机修正（龙窟七层 (45,4)）：到达后没有任务标记的目标一般
# 在地图最上边/最下边（边缘不渲染小牌，用户确认）。此时相机被地图边缘
# 钳制、人物不在屏幕中心，按屏幕中心偏移的步点换算出的世界距离不可控：
# (0,250) 点击贴边「未走动」，(260,0) 实走 16+ 格把目标移出画面（11:10:05
# 日志），随后名字 OCR 只能点到满屏其他「××修罗」。走开改为**按地图坐标
# 轻推**：在小地图上点目标旁 N 格（开图/标定/悬停校验/点击复用
# map_nav.start_navigation，与领取点/巫医同一条生产路径），距离精确且与
# 相机位置无关；特殊地图/无坐标时退回小幅水平屏幕步点。
STEP_ASIDE_NUDGE_CELLS = 6    # 轻推距离（格；沿目标所在行/列偏移）
STEP_ASIDE_NUDGE_DIRS = ((STEP_ASIDE_NUDGE_CELLS, 0),
                         (-STEP_ASIDE_NUDGE_CELLS, 0),
                         (0, STEP_ASIDE_NUDGE_CELLS),
                         (0, -STEP_ASIDE_NUDGE_CELLS))  # 右/左/上/下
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

# ---- 返程（任务储物格 → 修罗回城符右键 → 回灵兽村；共享实现在
#      workflows/return_flow.py） ----
XIULUO_RETURN_ICON = "xiuluo_huichengfu.png"      # 修罗回城符模板（用户实测素材）
_return_flow = return_flow.ReturnFlow(
    prefix="[修罗]", item_icon=XIULUO_RETURN_ICON,
    item_label="修罗回城符", target_label="灵兽村",
    success_info="已返回灵兽村",
    open_box=lambda win: _open_task_box(win),
    open_box_retries=1, read_position=True, pos_poll_interval=0.5,
    close_optimized=True, close_failure_detail=True,
    bag_closed_label="回城符")

# 领取后对话框「今日已完成次数：N」的完成次数解析（OCR 可能把冒号误读，兼容）
_CLAIM_COUNT_RE = re.compile(re.escape(CLAIM_COUNT_TEXT) + r"\s*[:：]?\s*(\d+)")


def _near_wuyi_spot(pos):
    """判断位置是否在巫医 NPC（WUYI_SPOT_REAL）附近（容差 ±WUYI_NEAR_TOLERANCE）。

    小距离移动场景：附近定义必须严格，宽松容差会漏判偏移（用户确认）。
    """
    return game_map.is_at_position(pos, LINGSHOUCUN,
                                  WUYI_SPOT[0], WUYI_SPOT[1],
                                  WUYI_NEAR_TOLERANCE)


def _dismiss_block_dialog_on_items(win, items, tag="[修罗][巫医]"):
    """已 OCR 行上命中「阻止它为非作歹」即点击屏幕中间取消（免重截+重 OCR）。

    领取校验的确认帧已含该对话框（2026-11-10 实测 3/3 轮）：直接复用其
    OCR 结果取消，省一次截图+模板门+对话区 OCR（实测 0.8~1.2s）。命中
    即点击一次并返回 True；未命中返回 False。重复点击防重由调用方控制
    （连续点屏幕中间会误点游戏世界引起走位）。
    """
    if not _dialog_text_present(items, WUYI_BLOCK_DIALOG_TEXT):
        return False
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    move_away(win)
    log(f"{tag} 检测到「阻止它为非作歹」对话框，已点击屏幕中间取消", "SYS")
    return True


def _dismiss_block_dialog_on_frame(win, img, tag="[修罗][巫医]"):
    """单帧检测「阻止它为非作歹」对话框并点击屏幕中间取消。

    巫医回合（遮挡 NPC）与领取后正常回合（收尾对话常驻屏幕）共用。
    命中即点击一次并返回 True；未命中/战斗帧返回 False。重复点击防重
    由调用方控制（连续点屏幕中间会误点游戏世界引起走位）。
    """
    if is_in_battle_frame(img):
        return False
    items, _ = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
    return _dismiss_block_dialog_on_items(win, items, tag=tag)


def _dismiss_wuyi_block_dialog(win, items=None):
    """领取任务完成后取消「阻止它为非作歹」对话框（期望流程 2026-10-31）。

    领取完成 → 取消对话框 → 去巫医 → 识别模板 → 点击 → 全部医治。
    窗口内出现即取消一次；未出现直接去巫医（对话框可能走近巫医时
    才弹出，由 _find_wuyi_npc 到达窗口兜底）。返回是否已取消。
    items：领取校验确认帧的 OCR 行——已含该对话框（实测 3/3 轮）时
    直接取消（免一次截图+OCR）；未命中回落窗口轮询。
    """
    if items is not None and _dismiss_block_dialog_on_items(win, items):
        return True
    deadline = time.time() + WUYI_BLOCK_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if _dismiss_block_dialog_on_frame(win, img):
            return True
        time.sleep(0.5)
    return False


def _dismiss_block_dialog_after_claim(win, items=None, timeout=2.0):
    """领取成功后取消 NPC 收尾对话「…阻止它为非作歹」（正常回合）。

    正常回合原先不取消该对话框：领取确认后它持续挂在屏幕中央（实测
    12s+ 仍在，人物走远才自动关闭），期间 follow 轮询每 0.5s 对它做
    对话区 OCR、战斗线程巫医检查（战后 15s 窗口 2s 节奏）再 OCR 一遍、
    看打兜底每 5s 一次 2x 放大 OCR（故事行门控触发、静默失败）——
    领取完成后约 10s 的 CPU 峰值主要来自这里（2026-11-09 py-spy 实测）。
    巫医回合由 _dismiss_wuyi_block_dialog 处理，本函数只覆盖正常回合。

    items：领取校验确认帧的 OCR 行——实测 3/3 轮已含该对话框
    （2026-11-10），直接复用取消（免一次截图+模板门+对话区 OCR
    0.8~1.2s）；未命中回落窗口轮询。窗口 2s（对话在领取确认后 ~1s 内
    出现），每轮先对话框模板门（~9ms）：模板未命中即无对话，跳过 OCR。
    文案命中才点屏幕中间（防点空误触世界走位）。返回是否已取消。
    """
    # 观测（[领取计时]，2026-11-10 临时埋点）：取消耗时与轮询数，
    # 验证同帧取消效果后连同 _claim_task 内埋点一起删除
    t0 = time.time()
    if items is not None and _dismiss_block_dialog_on_items(win, items,
                                                            tag="[修罗]"):
        log(f"[修罗][领取计时] 阻止对话取消 @+{time.time() - t0:.2f}s"
            f"（确认帧复用）", "INFO")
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
        if _dismiss_block_dialog_on_frame(win, img, tag="[修罗]"):
            log(f"[修罗][领取计时] 阻止对话取消 @+{time.time() - t0:.2f}s"
                f"（轮询 {polls}）", "INFO")
            return True
        time.sleep(0.5)
    log(f"[修罗][领取计时] {timeout:.1f}s 窗口内未见阻止对话（轮询 {polls}）",
        "INFO")
    return False


def _find_wuyi_npc(win):
    """到达后识别巫医 NPC 模板（3s 窗口，0.5s 轮询，每轮询只截一帧）。

    未识别到即本次取消（用户 2026-10-09 确认：3s 含识别，最长 3s）。
    遮挡对话框兜底（仅巫医回合，正常回合不涉及）：「阻止它为非作歹」
    对话框可能在走近巫医时才弹出（2026-10-31 用户反馈，领取后检查
    可能扑空），遮挡 NPC 模板时点击屏幕中间取消、窗口顺延 2s——
    识别到点一次（防重复点击误点世界走位）。
    返回 (pt 或 None, 失败描述)。
    """
    pt = None
    deadline = time.time() + WUYI_NPC_TIMEOUT
    dismissed = False
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if is_in_battle_frame(img):
            time.sleep(2.0)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        pt = game_map.match_frame_np(frame, WUYI_NPC_ICON)
        if pt is not None:
            break
        if not dismissed and _dismiss_block_dialog_on_frame(win, img):
            dismissed = True
            deadline += 2.0
        time.sleep(0.5)
    if pt is None:
        return None, f"到达后 {WUYI_NPC_TIMEOUT}s 内未识别到巫医 NPC（本次取消）"
    return pt, ""


def _run_wuyi_chain(win, hover_before_click=False, report_condition=False,
                    click_option_self=False, silent=False):
    """自动巫医主链路（自动流程与验证共用）：前往巫医 NPC 医治。

    1. 巫医条件（2026-10-09 用户确认）：自动巫医按间隔设置无条件
       执行，血蓝正常也照常巫医——不再以血蓝为门槛；
       report_condition=True（验证模式）时检查召唤兽红条/蓝条并仅
       报告（不影响执行，只读检查不触发右键回满）
    2. 位置检查：是否在灵兽村巫医附近（WUYI_SPOT_REAL，容差
       ±WUYI_NEAR_TOLERANCE）
    3. 不在 → 坐标化寻路按巫医坐标 WUYI_SPOT 开图标定点击（坐标
       直点失败回退小地图点击 (610,442)）→ 等待走到坐标附近
       （位置 ±11 / NPC 模板可见 / 位置由可读变缺失均算到达，超时 8s
       即取消）→ 到达后 3s 窗口识别 NPC 模板（未识别到即本次取消，
       下次轮到再试——用户 2026-10-09 确认）
    4. 点击巫医 NPC（xiuluo_lingshoucunwuyi.png）打开医治对话框。
       真实流程：轮询 battle.last_wuyi_option_at 检测战斗线程已点击
       「全部医治和修复」（battle.py 已有完整逻辑——选项位置固定走
       缓存直点），点击后随机 1~1.2s 即返回继续寻路，**不等待对话框
       关闭**（医治动画 ~2s 不阻塞寻路，用户 2026-11-04 确认）；
       点击 NPC 后设置 battle.wuyi_expected_at 通知战斗线程切入 2s
       高频检查（10s 空闲节奏会错过等待上限，被迫兜底自点，
       2026-10-29 日志教训）；
       click_option_self=True（验证模式）：主进程没有战斗线程，验证
       自行点击医治选项（复用 battle.find_wuyi_option，与战斗线程
       行为等效——不宜把常驻 battle 线程拉进主进程，避免与后续任务
       的战斗线程抢点击）；
       hover_before_click=True 时 NPC 点击前先移动鼠标定位（无延时，验证时序与真实流程一致）

    到达/点击的最终真信号是对话框出现：坐标 OCR 不可靠（实测走完
    站在 NPC 旁位置显示缺失，坐标判定卡死到达循环），NPC 模板远距离
    也会命中（使者教训）。单次尝试（用户 2026-10-09 确认）：找不到
    NPC/对话框未出现即本次取消，下次轮到再试——失败不阻塞修罗主流程。
    silent=True（静默巫医验证）：调用方已开 app_utils.silent_clicks()
    ——全部点击走消息通道；位置读取失败跳过 Alt+C 恢复（键盘事件
    只进前台窗口，静默模式游戏可能不在前台）。返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过自动巫医"
    # 1. 血蓝报告（仅验证模式）：只读检查，不影响执行
    if report_condition:
        low = status_bars.beast_below_threshold(win)
        log(f"[修罗][巫医] 召唤兽血蓝{'低于阈值' if low else '正常'}（仅报告，不影响执行）", "SYS")
    # 2. 位置检查（严格容差：小距离移动宽松容差会漏判偏移；坐标
    #    读不到按不在处理——走去巫医无害）
    pos = game_map.read_map_position(win)
    if pos is None and not silent:
        pos = game_map.read_position_with_recovery(win)
    need_walk = not _near_wuyi_spot(pos)
    # 3. 走位（需要时）：小地图点击巫医位置，等待走到坐标附近
    #    （位置 ±5 或 NPC 模板可见均算到达——坐标 OCR 不可靠时
    #    模板兜底，原实现教训）
    if need_walk:
        walked = False
        # 坐标化寻路（2026-11-21 起统一路径，2026-11-30 固化：原开关
        # 回滚分支已移除）。trusted（2026-11-25 用户指定）：巫医是固定
        # NPC 坐标、到达判据宽松（坐标 ±5 或 NPC 模板可见），有标定免
        # 采样瞄准直接点（点击前单次悬停校验防面板几何漂移，封顶 ~1.05s）；
        # 无标定/越界/采样失败回退下方固定像素点击（悬停不可用时不跳过巫医）
        ok, info, _pt = map_nav.start_navigation(
            win, LINGSHOUCUN, WUYI_SPOT[0], WUYI_SPOT[1],
            log_fn=lambda m: log(f"[修罗][巫医][坐标] {m}", "INFO"),
            trusted=True)
        if ok:
            log(f"[修罗][巫医] 已按坐标 {WUYI_SPOT} 点击灵兽村地图点，"
                f"自动寻路中", "SYS")
            time.sleep(1.0)
            game_map.close_maps(win)
            walked = True
        else:
            log(f"[修罗][巫医] 坐标直点失败（{info}），回退固定像素点击",
                "WARN")
        if not walked:
            ok, info = game_map.open_mini_map(win)
            if not ok:
                return False, info
            # 任务筛选取消勾选（用户 2026-11-21）：仅名望需要勾选任务
            # 筛选；巫医点是普通地形点，避免黄色任务名与点击点重叠误触。
            game_map.uncheck_minimap_task_filter(win)
            human_click(win, WUYI_MAP_POS[0], WUYI_MAP_POS[1])
            log(f"[修罗][巫医] 已点击小地图巫医位置 {WUYI_MAP_POS}，自动寻路中",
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
                # 位置由可读变为缺失：实测走到巫医旁位置显示会消失
                # （站在 NPC 旁坐标判定卡死到达循环的根因），视为已到达，
                # 转入 3s 识别窗口——识别不到快速失败
                arrived = True
                break
            time.sleep(2.0)
        if not arrived:
            return False, "走到巫医坐标附近超时（本次取消）"
    # 4. 到达后 3s 窗口识别 NPC 模板（0.5s 轮询覆盖待机动画波动相位）；
    #    未识别到即本次取消（用户 2026-10-09 确认：3s 含识别，最长 3s）。
    #    遮挡对话框处理见 _find_wuyi_npc（仅巫医回合）
    pt, npc_info = _find_wuyi_npc(win)
    if pt is None:
        return False, npc_info
    if hover_before_click:
        human_move(win.rect.left + pt[0], win.rect.top + pt[1])
        log(f"[修罗][验证] 已移动鼠标到巫医 NPC ({pt[0]}, {pt[1]})，"
            f"已定位到（验证时序与真实流程一致）", "SYS")
    human_click(win, pt[0], pt[1])
    # 通知战斗线程：巫医对话框即将出现，切入 2s 高频检查（10s 空闲节奏
    # 相位不巧时会错过 8s 等待上限，被迫兜底自点，2026-10-29 日志教训）
    npc_click_ts = time.time()
    battle.wuyi_expected_at = npc_click_ts
    log(f"[修罗][巫医] 已点击巫医 NPC ({pt[0]}, {pt[1]})，等待医治对话框处理", "SYS")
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
                        log(f"[修罗][验证] 已点击「全部医治和修复」"
                            f"@ ({pt_opt[0]}, {pt_opt[1]})", "SYS")
                        battle.record_wuyi_option_pos(pt_opt, matched_text)  # 组号队员 pass 直点复用
                        move_away(win)  # 悬停会让选项变色，干扰绿字判定
                        option_clicked = True
                time.sleep(1.0)
                continue
            if appeared:
                log("[修罗][巫医] 医治对话框已处理完毕", "SYS")
                return True, "自动巫医完成"
            time.sleep(0.5)
        if appeared and not option_clicked and last_items is not None:
            pt_opt = find_wuyi_option(last_items, last_img_np)
            if pt_opt is not None:
                human_click(win, pt_opt[0], pt_opt[1])
                log(f"[修罗][验证] 等待超时，自行点击「全部医治和修复」"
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
    log(f"[修罗][巫医] 等待超时，自行点击「全部医治和修复」"
        f"@ ({pt_opt[0]}, {pt_opt[1]})", "WARN")
    battle.record_wuyi_option_pos(pt_opt, matched_text)  # 组号队员 pass 直点复用 + 分键缓存
    move_away(win)  # 悬停会让选项变色，干扰绿字判定
    time.sleep(random.uniform(1.0, 1.2))
    return True, "医治对话框超时未关闭，已自行点击选项"


def _auto_wuyi(win):
    """自动巫医（用户流程，通用设置开关+间隔门控）：每 N 轮领取后
    无条件前往巫医医治（血蓝正常也照常，见 _run_wuyi_chain）。

    组号模式：队长医治成功后遍历队员 Tab 点击其自动弹出的巫医
    对话框（队员不点 NPC、不检查血蓝、不重点任务追踪）。
    """
    ok, info = _run_wuyi_chain(win)
    if ok and tab_group.active():
        tab_group.member_wuyi_pass(win)
    return ok, info


def verify_wuyi_flow(win, silent=False):
    """验证自动巫医流程（高级设置-验证按钮，主进程调用）。

    与 _auto_wuyi 同一链路，区别：血蓝状态检查并仅报告（不影响执行），
    NPC 点击前先移动鼠标定位（无延时），并自行点击医治选项
    （主进程没有战斗线程——真实环境中该点击由任务进程的战斗线程
    完成，二者行为等效）。silent=True（静默修罗巫医按钮）：调用方
    已开 app_utils.silent_clicks()——全程消息点击、不移动鼠标、
    不激活窗口，悬停定位步骤跳过（无物理鼠标可定位）。
    返回 (是否成功, 描述)。
    """
    return _run_wuyi_chain(win, hover_before_click=not silent, report_condition=True,
                           click_option_self=True, silent=silent)


def verify_tab_wuyi_flow(win):
    """验证组号巫医（高级设置-验证按钮，主进程调用，不改变任务状态）。

    与 verify_wuyi_flow 同一队长链路（自行点击医治选项，主进程无
    战斗线程），队长医治完成后追加组号队员 pass：逐个切换队员 Tab
    点击其自动弹出的医治对话框，最后切回队长。前置：窗口内 ≥2 个
    已登录 Tab（开关状态不校验——验证不受开关影响，仅统计 Tab 数）。
    返回 (是否成功, 描述)。
    """
    ok, info = _run_wuyi_chain(win, hover_before_click=True, report_condition=True,
                               click_option_self=True)
    if not ok:
        return False, info
    # 强制枚举 Tab（主进程无任务模式，active() 不可用；验证用
    # ready() + member_wuyi_pass(force=True) 绕过模式校验）
    tab_group.init_task(win, TASK_MODE, True)
    if not tab_group.ready():
        return False, f"{info}；组号模式未激活（需窗口内 ≥2 个已登录 Tab），队员 pass 未执行"
    tab_group.member_wuyi_pass(win, force=True)
    return True, f"{info}；队员巫医 pass 已执行"


def verify_repair_flow(win):
    """验证自动修理流程（诊断-验证修理，主进程调用，不改变任务状态）。"""
    return repair.verify_repair_flow(win, prefix="修罗")


def verify_tab_repair_flow(win):
    """验证组号修理（诊断-验证组号修理，主进程调用，不改变任务状态）。"""
    return repair.verify_tab_repair_flow(win, TASK_MODE, prefix="修罗")


def _near_claim_spot(pos, tolerance):
    """领取点附近判定（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.near_claim_spot(pos, LINGSHOUCUN, CLAIM_SPOT, tolerance)


def _in_claim_map(pos):
    """领取地图门控（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.in_claim_map(pos, LINGSHOUCUN)


def _near_shizhe_spot(pos):
    """是否在灵兽村使者领取点坐标框内（严格 x/y 上下界，非容差圆）。"""
    if pos is None or pos[0] != LINGSHOUCUN:
        return False
    xmin, ymin, xmax, ymax = SHIZHE_SPOT_BOX
    return xmin <= pos[1] <= xmax and ymin <= pos[2] <= ymax


def _wait_claim_entry(win, timeout, allow_auto_dialog=False,
                      auto_dialog_needles=CLAIM_OPTION_NEEDLES):
    """等待领取入口出现（按钮或使者），返回 (pt, 来源) 或 (None, None)。

    战斗中跳过等待；每轮询只截一帧，双模板批量匹配共用一帧。
    走动中镜头随人物移动，点击须瞬时落点（调用方用 precise_click
    move_duration=0 取消拟人化移动，实测 2026-10-21 拟人化移动期间
    点击位置已过期偶现无效）。

    allow_auto_dialog：轮询内检测「小地图走位到达自动弹出」的任务
    对话框（任务筛选勾选/未知时），命中返回 (None, "自动对话框")，
    调用方补查该帧直接处理选项——入口被模态对话框遮挡时不再空等
    整个入口窗口（2026-11-16 五倍同款修正：实机 18:32 空等 8s）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.5)
            continue
        if is_in_battle_frame(img):
            time.sleep(2.0)
            continue
        # 轮询内检测自动弹出的任务对话框（模态；任务筛选勾选/未知）：
        # 一出现即返回，调用方补查该帧直接处理选项
        if allow_auto_dialog and _claim_task_filter_on is not False \
                and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items_d, img_np_d = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            if _find_claim_option(items_d, img_np_d,
                                  auto_dialog_needles) is not None:
                return None, "自动对话框"
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        found = game_map.match_frame_multi(frame, (LINGQU_ICON, LINGSHOUCUN_SHIZHE_ICON))
        for icon, label in ((LINGQU_ICON, "领取任务按钮"),
                            (LINGSHOUCUN_SHIZHE_ICON, "灵兽村使者")):
            if found[icon] is not None:
                return found[icon], label
        time.sleep(1.5)
    return None, None


def _find_claim_option(items, img_np, needles=CLAIM_OPTION_NEEDLES):
    """查找领取/取消绿色选项（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.find_claim_option(items, img_np, needles)


def _task_block_region(img_np):
    """任务块裁剪区域（动态）：内容区顶-2、高 85，横向取内容区左右缘。

    与静态 TASK_BLOCK_REGION=(0,225,400,310) 同标定（内容区顶≈227），
    面板漂移时跟随；标题条模板未命中返回 None（调用方回退静态）。
    实现下沉到 task_tracker.task_block_region（五倍领取探针共用）。
    """
    return task_tracker.task_block_region(img_np)


def _task_in_tracker_zoom(img):
    """任务块裁剪 2x 放大重识别（面板 OCR 漏检兜底，看打选项同款）。

    修罗标题行带彩色徽标被区域 OCR 确定性漏检、内容链接行在面板
    插入滑动动画期间 det 偶发失败——裁剪任务块（标题+链接行区域）
    2x 放大后全帧引擎重识别，检出能力更强。返回是否检出任务。
    """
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
    """任务块探针（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.probe_task_block(
        win, TASK_TITLE, TASK_FALLBACK_TEXTS,
        lambda img_np: _task_block_region(img_np) or TASK_BLOCK_REGION)


def _claim_verify_wait(win, pre_sig, t_opt, polls):
    """领取校验等待（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.claim_verify_wait(
        win, pre_sig, t_opt, polls, prefix="[修罗]",
        interval=claim_flow.CLAIM_VERIFY_POLL_INTERVAL,
        probe_fn=_probe_task_block)


def _team_dialog_zoom(win, img):
    """队伍确认弹窗的对话框区域 2x 放大兜底识别（弹窗文案 OCR 偶发
    漏检——实测 2026-10-26 人数不足弹窗 3 轮未检出、空转 ~9s）。

    检出后按设置点「确定」/「我再想想」（看打选项同款放大重识别
    点击路径）。返回 "declined" / "accepted" / None（非本弹窗）。
    """
    try:
        l, t, r, b = task_tracker.DIALOG_REGION
        crop = img.crop((l, t, r, b)).resize(((r - l) * 2, (b - t) * 2),
                                             Image.LANCZOS)
        items2, _ = game_map.ocr_image(crop)
        joined = "".join(tx for tx, _, s in items2 if s >= 0.55)
        if not _fuzzy_contains(joined, norm_text(TEAM_CONFIRM_TEXT),
                               threshold=0.8):
            return None
        min_members = load_xiuluo_settings()["min_members"]
        needle = norm_text(TEAM_CONFIRM_DECLINE if min_members >= 5
                           else TEAM_CONFIRM_ACCEPT)
        for txt, rect, score in items2:
            if score < 0.55 or needle not in norm_text(txt):
                continue
            rect2 = [l + rect[0] // 2, t + rect[1] // 2,
                     l + rect[2] // 2, t + rect[3] // 2]
            if rect2[0] < task_tracker.PANEL_MAX_X:
                continue
            frame = np.asarray(img)[:, :, :3]
            if not task_tracker.is_green_text(frame, rect2):
                continue
            cx, cy = task_tracker.green_text_center(frame, rect2,
                                                    prefer_underline=False)
            human_click(win, cx, cy)
            if min_members >= 5:
                log("[修罗] 队伍不足 5 人，按设置（最少 5 人）点「我再想想」"
                    "（2x 补识），等待补人", "WARN")
                return "declined"
            log(f"[修罗] 队伍不足 5 人，按设置（最少 {min_members} 人）"
                f"点「确定」接受领取（2x 补识）", "SYS")
            return "accepted"
    except Exception:
        pass
    return None


def _click_claim_option(win, items, img_np, learn=True):
    """点击领取绿色选项（共享实现在 workflows/claim_flow.py）。

    learn=False：选项已点过/对话框过渡帧的识别补点只点不学（防把
    相邻选项「我想取消任务」的坐标写进缓存，2026-11-22 实机）。
    """
    return claim_flow.click_claim_option(
        win, items, img_np, needles=CLAIM_OPTION_NEEDLES,
        prefix="[修罗]", cache_key="claim_option", learn=learn)


def _click_cancel_option(win, items, img_np):
    """点击取消任务绿色选项「我想取消任务」（同领取选项流程）。

    高性能缓存键独立（cancel_option）：取消选项与领取选项在对话框
    中的位置不同，共键会把领取位置当取消位置点。
    """
    return claim_flow.click_claim_option(
        win, items, img_np, needles=CANCEL_OPTION_NEEDLES,
        prefix="[修罗]", cache_key="cancel_option")


def _click_cancel_confirm(win, items, img_np):
    """点击取消任务二次确认弹窗的「是」（用户 2026-11-15 指定）。

    点「我想取消任务」后游戏弹出「你真的要取消任务？」，选项
    「是」/「不是」——点「是」才真正取消。选项匹配必须**整行等值**
    （仅容忍数字序号前缀，如「1 是」）：「是」是「不是」的子串，
    子串/模糊匹配（如 dialog_common 的选项点击）会把确认点成
    「不是」，任务取消不掉。其余约束与其他绿色选项一致：先按弹窗
    文案确认确属本弹窗，再要求绿字 + 对话框区（x≥PANEL_MAX_X），
    防世界浮字误点。
    返回是否已点击。
    """
    if not _norm_dialog_present(items, CANCEL_CONFIRM_TEXT):
        return False
    needle = norm_text(CANCEL_CONFIRM_OPTION)
    for txt, rect, score in items:
        ntxt = norm_text(txt)
        # 整行等值（容忍可能的序号前缀，如「1 是」）：任何子串/模糊匹配
        # 都会让「不是」同时命中——确认点成放弃
        if score < 0.55:
            continue
        if ntxt != needle and not (
                ntxt.endswith(needle)
                and ntxt[:-len(needle)].isdigit()):
            continue
        if rect[0] < task_tracker.PANEL_MAX_X:
            continue
        if not task_tracker.is_green_text(img_np, rect):
            continue
        cx, cy = task_tracker.green_text_center(
            img_np, rect, prefer_underline=False)
        human_click(win, cx, cy)
        move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
        log("[修罗] 已点击取消确认弹窗「是」", "SYS")
        return True
    return False


def _click_cancel_confirm_zoom(win, img, img_np):
    """取消确认弹窗的 2x 放大兜底识别并点击「是」。

    实测（2026-11-15 用户真图）：区域快引擎对「是」/「不是」这种
    1~2 字绿色短选项确定性漏检（白字问题行正常检出 score 1.00），
    对话区 2x 裁剪后走 ocr_zoom（max/1600 快引擎）两行选项均 1.00
    检出。rect 映射回窗口坐标后复用 _click_cancel_confirm 的
    等值/绿字/对话框区约束（img_np 用全帧数组做绿字判定）。
    返回是否已点击。
    """
    l, t, r, b = task_tracker.DIALOG_REGION
    crop = img.crop((l, t, r, b)).resize(
        ((r - l) * 2, (b - t) * 2), Image.LANCZOS)
    items2, _ = game_map.ocr_zoom(crop)
    items = [(txt, [l + rc[0] // 2, t + rc[1] // 2,
                    l + rc[2] // 2, t + rc[3] // 2], score)
             for txt, rc, score in items2]
    if not _click_cancel_confirm(win, items, img_np):
        return False
    log("[修罗] 取消确认选项区域引擎漏检，2x 放大识别补点", "INFO")
    return True


def _handle_team_warning(win, items, img_np):
    """对话框出现「修罗的战斗力异常强大…」：队伍数量小于 3，
    点击屏幕中间一次关闭对话框。返回是否已处理。
    """
    if not _norm_dialog_present(items, TEAM_WARNING_TEXT):
        return False
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    log("[修罗] 队伍数量小于 3，已点击屏幕中间关闭提示对话框", "WARN")
    return True


def _handle_team_confirm(win, items, img_np):
    """领取确认弹窗（队伍不足 5 人时游戏询问是否仍要领取）。

    按修罗设置的最少人数决定（用户 2026-10-15 指定）：
    <5 人配置（3/4）→ 点「确定」接受领取；
    =5 → 点「我再想想」拒绝（等待补满 5 人再领）。
    返回 "accepted" / "declined" / None（非此弹窗）。
    """
    if not _norm_dialog_present(items, TEAM_CONFIRM_TEXT):
        return None
    min_members = load_xiuluo_settings()["min_members"]
    if min_members >= 5:
        _click_green_option_once(win, items, img_np, TEAM_CONFIRM_DECLINE,
                                 prefix="修罗")
        log("[修罗] 队伍不足 5 人，按设置（最少 5 人）点「我再想想」，等待补人", "WARN")
        return "declined"
    _click_green_option_once(win, items, img_np, TEAM_CONFIRM_ACCEPT,
                             prefix="修罗")
    log(f"[修罗] 队伍不足 5 人，按设置（最少 {min_members} 人）点「确定」接受领取", "SYS")
    return "accepted"


def _set_claim_task_filter(state):
    """小地图「任务」筛选状态回写（claim_flow.open_claim_map 回调）。"""
    global _claim_task_filter_on
    _claim_task_filter_on = state


def _open_claim_map(win, pos=None):
    """地图感知导航到灵兽村领取点（共享实现在 workflows/claim_flow.py）。

    位置读为灵兽村 → 直接打开小地图；其他地图（如五倍返程落点的
    宝象国）或位置不可读 → 世界地图点击灵兽村图标，再点小地图领取点
    坐标。同时读取并记录小地图「任务」筛选状态（决定到达时是否检查
    自动弹出的领取对话框）。返回 (是否成功, 描述)。

    pos：调用方刚读到的位置（同帧复用，免重截+重 OCR——_walk_to_claim_spot
    决策帧已读过）；None 时自行截帧读取。
    """
    return claim_flow.open_claim_map(
        win, pos, map_name=LINGSHOUCUN,
        map_pos=LINGSHOU_MAP_POS, prefix="[修罗]",
        on_filter_state=_set_claim_task_filter,
        map_coord=CLAIM_COORD)


def _close_claim_map_before_arrival(win):
    """点完小地图目标点后关地图；小地图关不掉且任务对话框已自动弹出
    （模态）时保留地图并返回 True（调用方按到达处理）。

    单次关闭尝试（0.5s 复检）：模态对话框会拦住关闭点击，
    game_map.close_maps 的 3 次重试只会刷 WARN、白耗 ~4s（2026-11-16
    五倍实机日志同款）。非对话框原因关不掉时回退标准 close_maps。
    返回是否因自动任务对话框保留地图。

    2026-12-15 关图防误点（战败从轮回司回灵兽村停在长寿村教训）：
    - 高性能模式：小地图/世界地图分别走 Alt+1/Alt+2 切换关闭（用户确认
      切快捷键开/关均为切换式），不点击模板位置，绝不会点到游戏世界；
    - 非高性能模式（点击关闭）+ 跨地图寻路：关闭前同帧读 HUD 位置守卫——
      位置读不出（加载/传送中）或已不是起始地图 → 地图正被传送自动关闭，
      此时点击会落到游戏世界（右键=走到该点并取消自动寻路），跳过等自关
      （世界地图关闭的守卫在 close_world_map 的 guard_map 内）。
    """
    global _claim_map_kept_open
    img = win.capture(force_activate=False)
    if img is None:
        return False
    from_map = claim_flow.claim_open_from_map()
    hp = app_utils.high_perf_on()
    cross = bool(from_map and from_map != LINGSHOUCUN)
    if not hp and cross:
        pos = game_map.read_map_position(win, img=img)
        if pos is None or pos[0].strip() != from_map:
            log("[修罗] 关图前位置已变/读取失败（传送开始？），"
                "不点击等地图自关", "INFO")
            return False
    bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    pt = game_map.match_frame_np(
        bgr, game_map.MINI_MAP_OPEN_ICON,
        region=game_map.MINI_MAP_REGION, fallback=False)
    if pt is not None:
        if hp:
            sent, _ = app_utils.press_alt_hotkey(
                win, "1", "关闭小地图", prefix="[地图] ")
            if not sent:
                human_click(win, pt[0], pt[1])
        else:
            human_click(win, pt[0], pt[1])
        time.sleep(0.5)
        if game_map.is_mini_map_open(win):
            if _claim_task_filter_on is not False:
                auto = claim_flow.wait_auto_claim_dialog(
                    win, CLAIM_OPTION_NEEDLES, timeout=0.0)
                if auto is not None:
                    _claim_map_kept_open = True
                    log("[修罗] 任务对话框已自动弹出（模态），保留地图",
                        "SYS")
                    return True
            game_map.close_maps(win)  # 非对话框原因：标准重试
            return False
    world_kwargs = {"quiet": True}
    if not hp and cross:
        world_kwargs["guard_map"] = from_map
    game_map.close_world_map(win, **world_kwargs)
    return False


def _arrival_dialog_signal(win, img, pos, *, still=None, tag="[修罗]"):
    """到达等待期间的对话框处理（模板门控 ~9ms，命中才 OCR 对话区）。

    返回 (到达描述 或 None, 提前结束描述 或 None)：
      - 领取对话框（含领取绿色选项）→ 按到达处理（自动弹出/上一轮遗留
        的领取对话框都算，不再受小地图「任务」筛选状态门控）；
      - 队伍确认/不足提示弹窗 → 按设置点选项/关闭，提前结束本次到达
        等待（下轮重试领取；人数不足由领取流程的确认弹窗处理补人）；
      - 其余无选项对话框（上一轮领取遗留的收尾「阻止它为非作歹」、
        「你身上都没有任务」提示、剧情对话）→ 已到领取点附近且人物
        站定时点屏幕中间关闭，避免对话框挡住领取入口让到达等待空耗
        整个窗口（2026-11-22 12:17 实机：第 7 轮领取的确认弹窗滞留，
        后续两轮到达等待各空耗 90s）。
    未到领取点附近或人物仍在移动时不点屏（走动中点屏会取消寻路，
    用户 2026-11-11 规则）；有绿字选项但不认识的对话框也不点屏
    （防误选未知选项）。
    still：PositionStillness 实例（每轮询调用，人物站定判定）。
    """
    if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
        return None, None
    at_spot = _near_claim_spot(pos, CLAIM_NEAR_TOLERANCE) \
        or _near_shizhe_spot(pos) or _in_claim_map(pos)
    items_d, img_np_d = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
    if _find_claim_option(items_d, img_np_d) is not None:
        return "到达领取点附近（领取对话框已自动弹出）", None
    if not at_spot:
        return None, None
    if _handle_team_confirm(win, items_d, img_np_d) is not None:
        return None, "到达时领取确认弹窗在场，已按设置处理（下轮重试领取）"
    if _handle_team_warning(win, items_d, img_np_d):
        return None, "到达时队伍不足提示弹窗在场，已关闭（下轮重试领取）"
    if (still or _arrival_still).seconds(img) < 2.0:
        return None, None  # 人物可能仍在寻路：不点屏
    if _dismiss_block_dialog_on_items(win, items_d, tag=tag):
        return None, None  # 收尾对话框已关闭，继续等待领取入口出现
    region_items = [it for it in items_d if it[2] >= 0.55]
    if region_items and not green_option_row_present(img_np_d, region_items):
        human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
        time.sleep(0.5)
        log(f"{tag} 到达等待检测到无选项对话框，点击屏幕中间关闭", "SYS")
    return None, None


def _walk_to_claim_spot(win, just_returned=False):
    """寻路到灵兽村领取点附近（与队伍人数无关，队长身份下执行）。

    用户流程：已在领取点 110,90 附近（±15）→ 跳过寻路；
    不在灵兽村 → 世界地图点击灵兽村图标 → 小地图点击 (603,392) 寻路；
    在灵兽村但不在领取点附近 → 直接打开小地图点击 (603,392) 寻路。
    等待到达 110,90（±5 严格容差：走动中识图点击容易点不到）。
    另有使者领取点坐标框（用户 2026-10-21）：框内且使者模板可见
    也算到达，直接点使者领取（按钮模板可见必可领取，仅使者可见
    时须在框内——使者远距离也可见，点远处使者不出对话框）。

    到达判定优先用直接信号（领取任务按钮可见 = 已到领取点）——
    位置 OCR 坐标实测不可靠：区域快引擎把 111,90 误读为
    11,90/102,79/18,14，玩家站在领取点却被判定未到达、空等 30s+
    并误走小地图导航。按钮信号仅 just_returned=True（上一轮返程
    成功，落点必在灵兽村）时无条件信任；否则须地图名门控——按钮
    模板与五倍宝象国领取按钮同图（跨模板匹配 0.947），跨图误命中
    会把五倍领取按钮当成修罗入口（实测 2026-10-23）。位置读取失败
    也按不在附近处理，直接走地图寻路（用户 2026-10-09 确认）：
    加载/渲染等待由 open_mini_map_by_name 的轮询吸收，原 8s 等待 +
    Alt+C 恢复实测整段空转（且 Alt+C 是位置显示开关，加载期误按
    会关掉显示——此处不再按）。
    just_returned=True（上一轮返程成功，落点必在灵兽村）时例外：
    位置识别失败极可能是传送加载未完成（实测 12:30 加载超 8s，
    按钮也未渲染），改为轮询等待按钮/位置出现（RETURN_LOAD_TIMEOUT
    上限），超时才走世界地图寻路兜底——不再白走地图。
    返回 (是否成功, 描述)。
    """
    global _claim_arrived_by_walk, _claim_task_filter_on, _claim_map_kept_open
    _claim_arrived_by_walk = False  # 默认非走位到达；小地图走位路径下置位
    _claim_task_filter_on = None    # 本轮筛选状态由 _open_claim_map 读取
    _claim_map_kept_open = False    # 本轮是否因模态对话框保留小地图
    if is_in_battle(win):
        return False, "战斗中，跳过本轮寻路"
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截图失败"
    frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    btn_visible = game_map.match_frame_np(frame, LINGQU_ICON) is not None
    if just_returned and btn_visible:
        # 返程落点必在灵兽村（回城符落点地图固定）：按钮直达信号无条件
        # 信任，免位置 OCR（每轮领取热路径）。到达判据只认按钮——使者
        # 模板远距离也会命中（实测距离过远点击不出现对话框），按钮
        # 只在可点击范围内出现
        return True, "已在领取点附近（领取按钮可见）"
    # 位置读取（同帧复用）。非返程轮次（任务切换/中途失败后位置未知）
    # 按钮信号须地图名门控：领取按钮模板与五倍宝象国领取按钮同图
    # （跨模板匹配 0.947），跨图误命中会把五倍领取按钮当成修罗入口
    # （2026-10-23 五倍反向实测）；长安等地图的五环「任务」领取横幅
    # 同样命中（2026-11-11 用户实机）。坐标误读场景（111,90→11,90/
    # 102,79/18,14）地图名仍对，按钮信号继续兜底；地图名读不出时不
    # 采信按钮（无法确认在灵兽村）
    pos = game_map.read_map_position(win, img=img)
    if btn_visible and _in_claim_map(pos):
        return True, "已在领取点附近（领取按钮可见）"
    # 坐标未识别时不使用使者模板兜底——使者远距离也可见，远处命中会
    # 误判已在领取点、点击无效（用户 2026-10-11 确认）：到达判定只认
    # 领取按钮（仅在可点击范围内出现）
    near_old = _near_claim_spot(pos, CLAIM_NEAR_TOLERANCE)
    near_shizhe = _near_shizhe_spot(pos)
    if near_old or near_shizhe:
        # 位置近但入口不可见：可能是位置误读，或超出可点击范围
        # （实测返程落点 101,83 距领取点 12.2 单位处按钮不出现——
        # 旧逻辑直接判「已在附近」跳过寻路，入口等待 20s 空转、
        # 2026-10-12 第 70 轮手动走位才恢复）。给入口 3s 渲染短窗口
        # （返程加载后可能延迟出现），窗口内出现即免寻路，仍无则走
        # 小地图重走兜底（五倍同款）。按钮可见必可领取；仅使者可见
        # 时须在坐标框内才可领取（用户 2026-10-21）。
        deadline = time.time() + CLAIM_NEAR_BTN_GRACE
        while time.time() < deadline:
            if game_map.find_template(win, LINGQU_ICON) is not None:
                return True, "已在领取点附近（领取按钮可见）"
            if near_shizhe \
                    and game_map.find_template(win, LINGSHOUCUN_SHIZHE_ICON) is not None:
                return True, "已在领取点附近（使者可见，坐标框内可领取）"
            time.sleep(0.5)
        log("[修罗] 位置近但领取入口未出现，改走小地图重走领取点", "WARN")
    if pos is None and just_returned:
        # 刚返程：位置识别失败大概率是传送加载未完成（回城符落点
        # 必在灵兽村，不会在别处）。只识别一次（同帧做按钮匹配 +
        # 位置 OCR，不轮询）：加载未完成则落入下方世界地图寻路
        # 兜底——该路径实测加载期可用（12:30），寻路走完加载也
        # 完成，慢加载的等待由兜底路径自然吸收。返程后原地不动
        # 不会进战斗，无需战斗判定（用户 2026-10-11 确认）
        img = win.capture(force_activate=False)
        if img is not None:
            if game_map.find_template_in(img, LINGQU_ICON) is not None:
                return True, "已在领取点附近（领取按钮可见，等待传送加载完成）"
            pos2 = game_map.read_map_position(win, img=img)
            if _near_claim_spot(pos2, CLAIM_NEAR_TOLERANCE) \
                    or _near_shizhe_spot(pos2):
                return True, "已在领取点附近（等待传送加载完成）"
    ok, info = _open_claim_map(win, pos)  # 决策帧已读位置，同帧复用
    if not ok:
        return False, info
    log("[修罗] 已点击灵兽村小地图领取点位置，自动寻路中", "SYS")
    time.sleep(1.0)  # 等待自动寻路启动
    # 此后到达均经小地图点击走位：领取时可检查到达自动弹出的对话框
    # （仅此路径 + 小地图「任务」勾选时出现，用户 2026-11-16）
    _claim_arrived_by_walk = True
    # 小地图任务点走位可能自动弹出领取对话框（模态）：对话框会拦住
    # 关地图的点击。单次关闭尝试 + 失败时查对话框（见 helper），命中
    # 则保留地图直接按到达处理，选项点掉后由 _claim_task 补关。
    if _close_claim_map_before_arrival(win):
        return True, "已到达领取点附近（任务对话框已自动弹出）"
    # 等待到达：按钮可见优先（直接信号），坐标 ±5 作为次级判据
    # （坐标误读时按钮判据兜底，实测站在领取点空等 30s+ 的根因）。
    # 按钮判据须地图名门控（_in_claim_map）：按钮模板在其他地图同样
    # 命中，跨图误判到达会点开错误对话框（2026-11-11 用户实机长安
    # 步行途中）。每轮询只截一帧：战斗判定/双模板匹配/位置 OCR 同帧复用
    deadline = time.time() + CLAIM_ARRIVE_TIMEOUT
    polls = 0
    _arrival_still.reset()  # 点屏站定判定基线（本轮到达等待重新采样）
    stuck = claim_flow.ArrivalStuckWatch()
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(2.0)
            continue
        if is_in_battle_frame(img):
            stuck.reset()
            time.sleep(2.0)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        pos = game_map.read_map_position(win, img=img)  # 同帧复用
        if _in_claim_map(pos) \
                and game_map.match_frame_np(frame, LINGQU_ICON) is not None:
            log("[修罗] 已到达领取点附近（领取按钮可见）", "SYS")
            return True, "已到达领取点附近"
        if _near_shizhe_spot(pos) \
                and game_map.match_frame_np(frame, LINGSHOUCUN_SHIZHE_ICON) is not None:
            # 使者领取点：仅使者可见时须坐标框内才算到达（使者远距离
            # 也可见，不能单独作到达判据——用户 2026-10-21）
            log("[修罗] 已到达领取点附近（使者可见，坐标框内可领取）", "SYS")
            return True, "已到达领取点附近"
        if _near_claim_spot(pos, WALK_ARRIVE_TOLERANCE):
            log("[修罗] 已到达领取点附近", "SYS")
            return True, "已到达领取点附近"
        # 到达等待期间的对话框：领取对话框按到达处理；队伍确认/不足
        # 提示按设置处理；上一轮领取遗留的收尾/提示对话框站定时点屏
        # 关闭（对话框挡住领取入口时只等按钮会空耗整个到达窗口，
        # 2026-11-22 12:17 实机；模板门控 ~9ms，无对话框零 OCR）。
        arrived, stop = _arrival_dialog_signal(win, img, pos)
        if arrived:
            log(f"[修罗] 已{arrived}", "SYS")
            return True, arrived
        if stop:
            log(f"[修罗] {stop}", "WARN")
            return False, stop
        # 寻路被取消恢复（2026-12-15 实机：战败从轮回司回灵兽村，跨图自动
        # 寻路中途被取消停在长寿村(16,38)不动，旧实现只轮询等到 90s 超时）：
        # 位置读数连续 ARRIVE_STUCK_SECONDS 秒不变且无对话框 → 判定寻路被
        # 取消，从当前位置重新开图寻路（最多 ARRIVE_STUCK_RETRIES 次）
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            stuck.reset()
        elif stuck.feed(pos, time.time()):
            log(f"[修罗] 寻路异常：位置停在 {pos[0]}[{pos[1]},{pos[2]}]"
                f" 未动（第 {stuck.retries}/{stuck.max_retries} 次），"
                f"判定寻路被取消，重新寻路", "WARN")
            ok2, info2 = _open_claim_map(win, pos)
            if ok2:
                log("[修罗] 已点击灵兽村小地图领取点位置，重新寻路中", "SYS")
                time.sleep(1.0)
                if _close_claim_map_before_arrival(win):
                    return True, "已到达领取点附近（任务对话框已自动弹出）"
            else:
                log(f"[修罗] 重新寻路失败: {info2}", "WARN")
        polls += 1
        if polls % 5 == 0:
            log(f"[修罗] 前往领取点中... 当前位置: {pos or '识别失败'}", "INFO")
        time.sleep(2.0)
    return False, f"寻路到领取点超时（未到达灵兽村 {CLAIM_SPOT[0]},{CLAIM_SPOT[1]} 附近）"


def _relocate_arrival(win, img, frame, pos):
    """重走领取点的到达判据（任务专属信号，供 claim_flow 轮询注入）。

    每轮询只截一帧：img 为 PIL 帧（自动对话框判定）、frame 为 BGR 帧
    （领取按钮模板匹配）、pos 为同帧地图位置。返回描述或 None。
    """
    # 按钮判据同 _walk_to_claim_spot：须地图名门控（跨图误命中）
    if _in_claim_map(pos) \
            and game_map.match_frame_np(frame, LINGQU_ICON) is not None:
        return "已重走到领取点附近（领取按钮可见）"
    if _near_claim_spot(pos, WALK_ARRIVE_TOLERANCE):
        return "已重走到领取点附近"
    # 同 _walk_to_claim_spot：到达对话框统一处理——领取对话框算到达；
    # 滞留的队伍确认/收尾/提示对话框按设置处理或站定点屏关闭（重走
    # 路径没有提前结束通道，弹窗处理后继续等按钮，下一轮询即可到达）
    arrived, _stop = _arrival_dialog_signal(win, img, pos)
    if arrived:
        return f"已重走到领取点附近（领取对话框已自动弹出）"
    return None


def _relocate_to_claim_spot(win):
    """小地图点击领取点坐标重新寻路（领取校验兜底，用户 2026-10-09）。

    领取已点但任务追踪未出现时调用：重走一次领取点坐标可能触发任务
    渲染。循环骨架与关地图/轮询共享在 claim_flow，到达判据由
    _relocate_arrival 注入。返回 (是否成功, 描述)。
    """
    _arrival_still.reset()  # 点屏站定判定基线（重走等待重新采样）
    return claim_flow.relocate_to_claim_spot(
        win, prefix="[修罗]", map_name=LINGSHOUCUN,
        open_map_fn=_open_claim_map,
        close_map_fn=_close_claim_map_before_arrival,
        arrival_fn=_relocate_arrival, timeout=CLAIM_ARRIVE_TIMEOUT)


def _click_entry_ensuring_dialog(win, log_tag="[修罗]", hover_before_click=False,
                                 option_needles=CLAIM_OPTION_NEEDLES,
                                 option_cache_key="claim_option",
                                 action="领取", allow_auto_dialog=False):
    """点击领取入口（按钮或使者）并确保对话框出现；未出现判定坐标不对：
    打开小地图点击领取点坐标重定位后重试一次（用户确认的兜底路径）。

    hover_before_click：点击前先移动鼠标定位入口（无延时，验证时序与真实流程一致）。
    option_needles / option_cache_key / action：对话框选项匹配串、高性能
    缓存键与动作名（领取默认；取消任务传 CANCEL_OPTION_NEEDLES /
    "cancel_option" / "取消任务"，对话框出现判定按取消选项）。
    allow_auto_dialog：允许在入口等待期间/等待前后检测「小地图走位
    到达自动弹出」的任务对话框（仅小地图走位到达置 True；站着/返程
    到达保持 False，原流程零变化）。等待轮询内同样检测（模态对话框
    会遮挡入口，不检测会空等整个入口窗口——2026-11-16 五倍实机
    18:32）。第 2 次尝试必经小地图重定位走位，无论本参数都允许检测
    （用户 2026-11-16）。
    返回 (是否成功, 描述, 来源, 坐标, 对话框帧)；成功时对话框已打开
    （选项可见），对话框帧 (items, img_np) 供领取流程同帧点选项——
    免重截+重 OCR（每轮省 ~0.5s）。
    """
    dialog_seen = False
    appear_timeout = CLAIM_DIALOG_APPEAR_TIMEOUT
    src2 = pt2 = None
    seen_frame = None
    for attempt in (1, 2):
        # 入口等待前先查自动弹出的任务对话框（允许时）：命中则直接返回
        # 该帧处理选项（第 2 次尝试必经小地图重走，自动对话框可能在
        # 重走到达时弹出，不能先空等 20s 入口——用户 2026-11-16）
        if allow_auto_dialog or attempt == 2:
            auto = claim_flow.wait_auto_claim_dialog(
                win, option_needles, timeout=0.0)
            if auto is not None:
                log(f"{log_tag} 任务对话框已自动弹出，跳过入口等待"
                    f"直接处理选项", "SYS")
                return True, "任务对话框已自动弹出", "自动对话框", None, auto
        # 入口坐标直接用等待循环最近一帧的匹配结果点击：等待刚命中后
        # 再补一次识别（旧双检）会因标记动画/镜头未稳出现「出现后又
        # 消失」假失败（实测到达秒级报错未点击）；点不中由对话框出现
        # 判定兜底（小地图重定位重试）
        wait_timeout = ENTRY_FIRST_WAIT if attempt == 1 else CLAIM_BUTTON_TIMEOUT
        # 等待期间同样检测自动弹出的任务对话框（模态会遮挡入口，
        # 2026-11-16 五倍实机 18:32 空等 8s 教训）：一出现即返回补查
        pt2, src2 = _wait_claim_entry(
            win, wait_timeout,
            allow_auto_dialog=allow_auto_dialog or attempt == 2,
            auto_dialog_needles=option_needles)
        if pt2 is None:
            # 自动弹出的任务对话框会遮挡/替代领取入口：先查对话框，
            # 命中直接返回该帧（仅小地图走位到达启用；用户 2026-11-16：
            # 小地图任务点走位到达可能自动弹出领取对话框），不再重走
            # 领取点。站着/返程到达不查，原重走兜底流程不变。
            if allow_auto_dialog or attempt == 2:
                auto = claim_flow.wait_auto_claim_dialog(
                    win, option_needles, timeout=0.0)
                if auto is not None:
                    log(f"{log_tag} 等待入口期间任务对话框已自动弹出，"
                        f"直接处理选项", "SYS")
                    return True, "任务对话框已自动弹出", "自动对话框", None, auto
            if attempt == 1:
                # 入口未出现：小地图重走领取点（原地或短途，几秒即回）
                # 后重试一次，不再空等整轮（2026-10-12 实测第 70 轮
                # 空等 20s 失败、需人工走位才恢复——五倍同款自愈）
                log(f"{log_tag} 等待入口 {wait_timeout}s 未出现，小地图重走领取点后重试", "WARN")
                ok, info = _relocate_to_claim_spot(win)
                if not ok:
                    log(f"{log_tag} {info}", "WARN")
                    return False, "到达后未出现领取任务按钮/灵兽村使者", None, None, None
                continue
            return False, "到达后未出现领取任务按钮/灵兽村使者（重走领取点后仍无）", None, None, None
        # 点击入口前再查一次自动弹出的任务对话框（到达后延迟弹出；
        # 仅小地图走位到达/重定位后的第 2 次尝试启用）：命中则不点
        # 入口，直接返回该帧处理选项
        if allow_auto_dialog or attempt == 2:
            auto = claim_flow.wait_auto_claim_dialog(
                win, option_needles, timeout=0.0)
            if auto is not None:
                log(f"{log_tag} 任务对话框已自动弹出，跳过入口点击"
                    f"直接处理选项", "SYS")
                return True, "任务对话框已自动弹出", "自动对话框", None, auto
        if hover_before_click:
            human_move(win.rect.left + pt2[0], win.rect.top + pt2[1])
            log(f"{log_tag} 已移动鼠标到{src2} ({pt2[0]}, {pt2[1]})，"
                f"已定位到（验证时序与真实流程一致）", "SYS")
        # 瞬时点击（取消拟人化移动）：走动中镜头随人物移动，拟人化
        # 移动期间点击位置已过期（实测 2026-10-21 偶现点击无效）
        precise_click(win, pt2[0], pt2[1], move_duration=0)
        log(f"{log_tag} 已点击{src2}（{action}）", "SYS")
        # 高性能：选项坐标已缓存 → 固定等待渲染后由调用方
        # 直接按缓存坐标点选项（点不中由后续校验循环识别补点兜底，
        # 无 seen 帧返回）
        if app_utils.high_perf_on() \
                and app_utils.fixed_pos_get(option_cache_key, win) is not None:
            time.sleep(random.uniform(*CLAIM_DIALOG_FIXED_WAIT))
            dialog_seen = True
            break
        # 等待对话框出现：轮询选项（正常 ~1.5s 即出）；首次尝试短窗口，
        # 重定位后的第二次尝试用完整窗口
        deadline = time.time() + appear_timeout
        while time.time() < deadline:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(0.3)
                continue
            items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
            if _handle_team_warning(win, items, img_np):
                return False, "队伍数量小于 3，无法领取（已关闭提示对话框）", None, None, None
            if _find_claim_option(items, img_np, option_needles) is not None:
                dialog_seen = True
                seen_frame = (items, img_np)
                break
            time.sleep(0.3)
        if dialog_seen:
            break
        if attempt == 1:
            # 对话框未出现：坐标不对 → 地图感知重定位（在灵兽村直接小地图；
            # 不在则先经世界地图——按钮模板跨图误命中时人可能在别的图）
            log(f"{log_tag} 点击后未出现对话框（坐标不对），打开小地图重定位", "WARN")
            ok, info = _open_claim_map(win)
            if not ok:
                return False, info, None, None, None
            log(f"{log_tag} 已点击灵兽村小地图领取点位置，重新寻路中", "SYS")
            time.sleep(1.0)
            game_map.close_maps(win)
            # 等待重定位到达（只认领取按钮——按钮才代表进入可点击范围，
            # 使者模板远距离也会命中，不能作到达判据）。按钮判据须
            # 地图名门控（跨图误命中，同 _walk_to_claim_spot）
            deadline = time.time() + CLAIM_ARRIVE_TIMEOUT
            while time.time() < deadline:
                img = win.capture(force_activate=False)
                if img is None:
                    time.sleep(2.0)
                    continue
                if is_in_battle_frame(img):
                    time.sleep(2.0)
                    continue
                pos = game_map.read_map_position(win, img=img)
                if _in_claim_map(pos) and game_map.match_frame_np(
                        cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR),
                        LINGQU_ICON) is not None:
                    break
                time.sleep(2.0)
            appear_timeout = CLAIM_DIALOG_TIMEOUT
    if not dialog_seen:
        return False, "点击领取入口后对话框始终未出现（小地图重定位后仍无）", src2, pt2, None
    return True, f"已点击{src2}", src2, pt2, seen_frame


def _close_kept_claim_map(win):
    """补关「自动对话框路径」保留的小地图（选项点掉/对话框关闭后）。"""
    global _claim_map_kept_open
    if _claim_map_kept_open:
        game_map.close_maps(win, quiet=True)
        _claim_map_kept_open = False


def _auto_dialog_claim_mode():
    """本轮是否为「小地图走位到达 + 任务筛选勾选/未知」的自动对话框模式。

    该模式下点击领取点坐标可能命中黄字任务目标，走到附近自动弹出
    领取对话框（用户 2026-11-16）：领取流程直接处理对话框里的选项；
    首次领取前的队伍监控循环相应让位给领取流程（run_loop：先监控会
    让自动弹出的对话框在场无人处理，五倍实机 18:42 同款教训）。
    """
    return _claim_arrived_by_walk and _claim_task_filter_on is not False


def _arrival_claim_dialog_up(win, timeout=CLAIM_ARRIVE_DIALOG_WAIT):
    """到达领取点后检查「自动弹出」的领取对话框是否真的在场。

    仅小地图黄字走位模式（_auto_dialog_claim_mode）才检查：点中黄字任务
    目标 → 走到附近自动弹领取对话框；没点中 → 不会弹。用户 2026-11-16
    原则：**只有对话框真的出现**才跳过首次领取前的队伍监控直接领取
    （人数不足走拒绝→补人）；没弹对话框必须走正常队伍监控，人满再领取。
    timeout 为等待窗口（走位到达信号可能早于真正走到目标旁）。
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
    # 免去再次截帧+对话区 OCR（五倍 2026-11-16 19:20 实测同款）
    _claim_arrive_dialog_frame = frame
    return True


def _claim_task(win, allow_fill=False, create_team_if_missing=False,
                manual_nav=False):
    """在领取点附近领取修罗任务（前提：已走到领取点附近）。

    识图 liuluo_lingqu.png 点击 → 对话框点绿色选项「闲来无事，要我帮忙吗」
    → 校验任务出现在追踪面板；若出现「修罗的战斗力异常强大…」提示
    （队伍数量小于 3）→ 点击屏幕中间一次关闭对话框，本轮领取失败。
    领取后对话框「今日已完成次数：N」解析已完成次数（辅助完成次数记录）。

    返回 (是否成功, 描述, 校验帧)：校验帧为任务进追踪的确认帧
    （items, img_np），供 follow_task 首轮复用免重复截图+OCR
    （省 ~1.2s，点击任务追踪绿字立即进行）；小地图重走兜底路径无帧返回 None。

    领取时序优化（实测 09:05 一轮：入口点击→选项点击 4s、选项点击→
    已领取判定 4s、判定→追踪点击 2s）：
    1. 选项点击直接复用「对话框已出现」的同一帧（免重截+重 OCR）
    2. 完成次数解析并入校验循环的同一批双区域 OCR 帧（原独立 1.2s
       窗口从未命中，每轮空转）
    3. 校验循环内确认新任务渲染即返回（领取前有旧任务遗留面板时须
       签名变化才确认），不再重复一次 has_task 全量检查

    manual_nav=True（兼容无快捷寻路开关开启）：等待任务进追踪的同时
    逐轮 OCR 对话区；超 2 轮（~2s）仍无追踪但「阻止它为非作歹」
    对话框已出现（且无队伍确认/警告）→ 按领取成功处理并置
    _claim_manual_dialog，主循环改走手动寻路（用户 2026-11-20）。
    """
    global _claim_map_kept_open, _claim_arrive_dialog_frame
    global _claim_manual_dialog
    _claim_manual_dialog = False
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
    # 领取前面板签名：旧任务未完成遗留面板时，领取后面板刷新有延迟
    # ——校验须等新任务渲染（签名变化）才确认，防首轮点击追踪点到旧
    # 任务绿字、组号 pass 期间面板刷新被误判为任务进展（2026-11-04
    # 五倍日志实测，修罗同款机制）
    pre_sig = None
    if img0 is not None:
        items0, _ = task_tracker.ocr_track(img0)
        pre_sig = task_tracker.task_signature_in(items0, TASK_TITLE)
    if pre_sig is not None:
        # 追踪面板仍有修罗任务（误判消失走了领取、任务又出现，或旧任务
        # 遗留未清）：游戏不会给重复领取（领取入口不出现），继续走领取
        # 只会空等入口/重走领取点一整轮——直接返回让主循环下一轮
        # _task_state 续跑跟踪（2026-11-11 用户确认场景：任务又出现时
        # 应继续寻路，不要空耗领取流程）
        return False, "任务追踪中仍有修罗任务，跳过领取（续跑跟踪）", None
    # 到达领取点后任务对话框可能已自动弹出（**仅小地图点击走位到达 +
    # 小地图「任务」勾选时**，用户 2026-11-16）：命中则跳过领取入口
    # 点击（入口可能已被对话框遮挡），直接复用该帧点选项。站着到达/
    # 返程到达不检查，正常「找领取模板点击」流程完全不受影响。
    # 筛选状态在开小地图时读取（_open_claim_map）：False=未勾选跳过检查；
    # 未知（None）仍做门控检查（模板门控 ~10ms，成本极低）。
    auto_dialog_ok = _auto_dialog_claim_mode()
    seen = None
    if auto_dialog_ok:
        # 优先复用到达检查已确认的对话框帧（免重截+重 OCR ~0.3-0.6s，
        # 五倍 2026-11-16 19:20 实机同款）：img0 是刚截的帧，对话框模板
        # 门控（~10ms）复核对话框仍在场，帧才够新鲜；不在场则回退短窗
        # 轮询（对话框可能刚被关掉/换了页面）。
        if _claim_arrive_dialog_frame is not None and img0 is not None \
                and dialog_frame_score(img0) >= DIALOG_FRAME_THRESHOLD:
            seen = _claim_arrive_dialog_frame
            log("[修罗] 小地图走位到达后任务对话框已自动弹出，"
                "跳过入口点击直接处理选项（复用到达检查帧）", "SYS")
        else:
            seen = claim_flow.wait_auto_claim_dialog(win, CLAIM_OPTION_NEEDLES)
            if seen is not None:
                log("[修罗] 小地图走位到达后任务对话框已自动弹出，"
                    "跳过入口点击直接处理选项", "SYS")
        _claim_arrive_dialog_frame = None  # 用后即弃（防跨轮复用陈旧帧）
    if seen is None:
        # 识图领取入口（按钮或灵兽村使者）并点击；点击后对话框未出现
        # （短窗口内选项不可见）判定坐标不对：打开小地图点击领取点坐标
        # 重定位后重试一次（用户确认的兜底路径）。走位到达且任务筛选
        # 勾选/未知时，允许入口等待期间检测自动弹出的任务对话框
        # （其余路径保持原流程）。
        ok, info, _src2, _pt2, seen = _click_entry_ensuring_dialog(
            win, allow_auto_dialog=auto_dialog_ok)
        if not ok:
            return False, info, None
    # 对话框：点绿色选项「闲来无事，要我帮忙吗」完成领取——直接用
    # 「对话框已出现」的同一帧点击（帧上已确认选项可见，点同一帧
    # 与 0.3s 后重截重 OCR 再点等价）；未点中（罕见：选项渲染中）
    # 再走短窗轮询兜底。完整文案与「帮忙」兜底在同一帧先后尝试——
    # OCR 把选项拆成两行时完整串永远匹配不上（实测主循环空转 15s
    # 后才进兜底点中），合并后首帧可读即点中。has_task（追踪区 OCR
    # ~0.9s）限频到每 4 轮——对话框出现前任务不可能已进追踪
    # 观测（[领取计时]，2026-11-10 临时埋点）：选项点击时刻，用于度量任务
    # 渲染延迟与确认帧是否已含「阻止它为非作歹」；数据收集完成后移除
    t_opt = None
    # 高性能：入口点击后未 OCR（seen 为 None）→ 按缓存坐标直点，
    # 生效与否由「任务进追踪」校验循环判定并识别补点兜底
    used_cached = False
    if seen is None:
        t_opt = time.time()
        used_cached = app_utils.high_perf_click(win, "claim_option",
                                                "领取选项", prefix="[修罗] ")
    if not used_cached:
        claimed = False
        if seen is not None:
            items, img_np = seen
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
            items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
            # 领取确认弹窗（不足 5 人询问是否仍要领取）：按设置决定
            confirm = _handle_team_confirm(win, items, img_np)
            if confirm == "declined":
                if allow_fill:
                    log("[修罗] 领取被拒：队伍人数不足，进入监控补人循环", "WARN")
                    _monitor_team_and_fill(win, create_if_missing=create_team_if_missing)  # 人满才返回；非队长不返回（保持模式）
                    return False, "队伍已补齐（监控循环判定），下轮重试领取", None
                return False, "队伍人数不足，已点「我再想想」（检查队伍开关关闭，不补人）", None
            # accepted：已点「确定」接受领取，任务将进追踪（has_task 兜底置 claimed）
            if _handle_team_warning(win, items, img_np):
                if allow_fill:
                    log("[修罗] 领取被拒：队伍人数不足，进入监控补人循环", "WARN")
                    _monitor_team_and_fill(win, create_if_missing=create_team_if_missing)  # 人满才返回；非队长不返回（保持模式）
                    return False, "队伍已补齐（监控循环判定），下轮重试领取", None
                return False, "队伍数量小于 3，无法领取（已关闭提示对话框）", None
            claimed = _click_claim_option(win, items, img_np)
            if claimed:
                t_opt = time.time()  # 观测：识别路径点击生效时刻
            polls += 1
            if not claimed and polls % 4 == 0 \
                    and task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS):
                claimed = True
            time.sleep(0.3)
        if not claimed:
            return False, "领取对话框处理失败", None
    # 自动对话框路径保留了小地图：选项点掉后补关，防地图遮挡任务追踪
    _close_kept_claim_map(win)
    # 校验任务出现在追踪面板（正常轮询 CLAIM_VERIFY_WAIT 秒；旧任务
    # 遗留面板时须签名变化、窗口延长到 CLAIM_VERIFY_WAIT_STALE）与
    # 「今日已完成次数：N」解析共用同一批双区域 OCR 帧：新任务渲染
    # 即确认（不再重复一次 has_task 全量检查）；期间处理队伍不足提示
    # 对话框（点击选项后队伍掉到 3 人以下时出现）
    deadline = time.time() + (CLAIM_VERIFY_WAIT_STALE if pre_sig is not None
                              else CLAIM_VERIFY_WAIT)
    count = None
    found_frame = None
    polls = 0
    reclick_poll = 0  # 识别补点发生的轮询序（补点后队伍对话框需再覆盖一轮）
    option_seen = False  # 校验期是否曾见领取选项（区分未渲染与点击已生效）
    if t_opt is None:
        t_opt = time.time()  # 未点中选项的兜底路径（has_task 判定）：以校验起点计时
    t_confirm = None       # 观测：确认帧截帧时刻（相对 t_opt 度量渲染延迟）
    confirm_polls = 0
    confirm_dialog_ocr = False  # 观测：确认帧是否做了对话区 OCR
    confirm_block = False       # 观测：确认帧是否已读到「阻止它为非作歹」
    block_first_at = None       # 观测：校验期首次读到该对话框的时刻
    track_gate = task_tracker.TrackGate(min_interval=0.0)  # 面板差分门（领取校验为
        # 短窗口关键检测，不限频：任务渲染后须下一轮即检出，限频会把
        # 「未出现」结论复用 2s、被 2x 重识别兜底捡走（实测每次领取
        # 多 3-4s，2026-10-28）
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        polls += 1
        t_cap = time.time()  # 观测：本帧截取时刻（任务渲染延迟度量）
        # 面板单区域 OCR（0.9s）为主节奏：任务进追踪是确认主信号。
        # 对话框区域检查（队伍确认/警告、完成次数、缓存点击识别补点）
        # 仅在必要轮询执行：前 2 轮（队伍对话框出现在选项点击后
        # ~0.5-1s）+ used_cached 待补点期间 + 补点后一轮（补点点击
        # 同样可能弹队伍对话框）+ 完成次数未解析（限前 4 轮）——
        # 其余轮询只 OCR 面板区（1.2s→0.9s），配合 sleep 0.2 节奏
        # 约 1.1s/轮。found_frame 复用面板单区域帧即可：follow 首轮
        # 绿字点击只用面板区，对话框区域缺席不产生误动作（extras
        # 无对话框行即不介入）
        need_dialog = polls <= 2 or used_cached or (count is None and polls <= 4) \
            or 0 < reclick_poll < polls <= reclick_poll + 1 \
            or (manual_nav and polls <= 5)
        if not need_dialog and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            # 对话框仍在场：队伍确认/警告可能在选项点击后延迟出现（实测
            # 2026-11-22 12:15 第 7 轮——补点后确认弹窗晚于第 2 轮出现，
            # 旧逻辑此后不再 OCR 对话区，弹窗滞留屏幕挡住领取入口，后续
            # 两轮到达等待各空耗 90s）。模板门控 ~9ms，命中才付对话区 OCR
            # （正常成功轮次任务在第 1~2 轮已确认，不进这里）。
            need_dialog = True
        # 面板差分门：任务进追踪必然改变面板核心像素（门必开）；
        # 对话框区域（队伍确认/警告、完成次数、缓存补点）逐轮新鲜 OCR。
        # skip_when_absent（2026-11-25）：无追踪面板（快捷寻路次数用尽/
        # 兼容无快捷寻路账号）时标题条模板必然缺席——直接跳过面板区域
        # OCR（实测每轮 ~0.9s、两轮校验白付 ~1.8s）；面板若随后出现，
        # 下一帧模板命中即恢复正常 OCR，且 try 后的 has_task 复查兜底
        # 走 follow 分支。
        track_items = track_gate.ocr(img, skip_when_absent=True)
        if need_dialog:
            dialog_items, img_np = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            track_gate.paste_track(img, img_np)
            items = sorted(track_items + dialog_items, key=lambda x: x[1][1])
        else:
            items = track_items
            img_np = np.zeros_like(np.asarray(img))
            track_gate.paste_track(img, img_np)
        # 观测：「阻止它为非作歹」首次出现时刻（仅对话区有 OCR 的轮询可查）
        if need_dialog and block_first_at is None \
                and _dialog_text_present(items, WUYI_BLOCK_DIALOG_TEXT):
            block_first_at = time.time()
        if manual_nav and polls >= 2 \
                and _dialog_text_present(items, WUYI_BLOCK_DIALOG_TEXT) \
                and not task_tracker.has_task_in(
                    items, img_np, TASK_TITLE, TASK_FALLBACK_TEXTS) \
                and not _dialog_text_present(items, TEAM_WARNING_TEXT) \
                and not _dialog_text_present(items, TEAM_CONFIRM_TEXT):
            # 无任务追踪（本帧面板无任务）+ 领取对话框（阻止它为非作歹）
            # 本帧在场 → 领取成功。必须同帧判定：有追踪的正常领取要让
            # has_new_task_in 正常确认（2026-11-20 审查：旧条件只看
            # block_first_at，会让有追踪的领取也先命中这里）
            _claim_manual_dialog = True
            found_frame = (items, img_np)
            t_confirm = t_cap
            confirm_polls = polls
            confirm_dialog_ocr = True
            confirm_block = True
            log("[修罗] 无任务追踪：领取对话框已出现，按领取成功处理"
                "（走手动寻路）", "SYS")
            break
        if task_tracker.has_new_task_in(items, img_np, TASK_TITLE,
                                        TASK_FALLBACK_TEXTS, pre_sig):
            found_frame = (items, img_np)
            t_confirm = t_cap
            confirm_polls = polls
            confirm_dialog_ocr = need_dialog
            confirm_block = need_dialog and block_first_at is not None
            break
        if not need_dialog:
            _claim_verify_wait(win, pre_sig, t_opt, polls)
            continue
        # 完成次数对话框（限对话框区域行）同帧解析，零额外截图
        if count is None:
            raw = re.sub(r"\s", "", "".join(
                t for t, r, s in items
                if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X))
            m = _CLAIM_COUNT_RE.search(raw)
            if m:
                count = int(m.group(1))
                log(f"[修罗] {CLAIM_COUNT_TEXT}：{count}", "SYS")
        # 领取确认弹窗（不足 5 人询问是否仍要领取）：按设置决定。
        # 弹窗文案 OCR 偶发漏检（实测 2026-10-26 3 轮未检出空转
        # ~9s）：第 2 轮一次性对话框区域 2x 放大补识别——弹窗在
        # 点击后 ~1s 出现、第 2 轮截帧必然已含弹窗；补识仅此一次，
        # 不增加常规路径的持续 OCR 负担
        confirm = _handle_team_confirm(win, items, img_np)
        if confirm is None and polls == 2 \
                and any(s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X
                        for _, r, s in items):
            # 对话框区域确有文字才放大补识：正常满队领取时对话框已
            # 关闭、区域为空则跳过（零额外 OCR，不影响常规流程）；
            # 人数不足弹窗挂在对话框区，此门控必放行
            confirm = _team_dialog_zoom(win, img)
        if confirm == "declined":
            if allow_fill:
                log("[修罗] 领取被拒：队伍人数不足，进入监控补人循环", "WARN")
                _monitor_team_and_fill(win, create_if_missing=create_team_if_missing)  # 人满才返回；非队长不返回（保持模式）
                return False, "队伍已补齐（监控循环判定），下轮重试领取", None
            return False, "队伍人数不足，已点「我再想想」（检查队伍开关关闭，不补人）", None
        # accepted：已点「确定」接受领取，校验循环继续等任务进追踪
        if _handle_team_warning(win, items, img_np):
            if allow_fill:
                log("[修罗] 领取被拒：队伍人数不足，进入监控补人循环", "WARN")
                _monitor_team_and_fill(win, create_if_missing=create_team_if_missing)  # 人满才返回；非队长不返回（保持模式）
                return False, "队伍已补齐（监控循环判定），下轮重试领取", None
            return False, "队伍数量小于 3，无法领取（已关闭提示对话框）", None
        # 高性能缓存点击兜底：任务未进追踪且选项仍可见 → 缓存坐标没
        # 点中（选项还在）：清缓存回退识别路径，下一轮重新学习；同帧
        # 识别补点只点不学——此帧很可能处于选项按下/对话框过渡渲染
        # 态，重新计算的中心会落到相邻选项行（2026-11-22 实机：补点
        # 把「我想取消任务」行上的点写进领取缓存，此后每轮领取都点成
        # 取消）。只补一次。「曾见选项后消失」判为缓存点击已生效、
        # 释放对话框区检查——选项从未出现则保持等待（慢渲染时补点须
        # 等到选项渲染出来）
        if used_cached:
            if _find_claim_option(items, img_np) is not None:
                option_seen = True
                app_utils.fixed_pos_clear("claim_option")
                log("[修罗] 缓存坐标未点中领取选项（选项仍在），"
                    "清除缓存改识别补点", "WARN")
                _click_claim_option(win, items, img_np, learn=False)
                reclick_poll = polls
                used_cached = False
            elif option_seen:
                used_cached = False
        # 面板 OCR 漏检：任务块裁剪 2x 放大重识别（首轮截帧必然早于
        # 渲染完成——任务实测 ~1s 后才出现——跳过免白耗）。置于弹窗
        # 处理之后：弹窗阻塞期任务不可能进面板，放大 OCR 白耗会拖慢
        # 弹窗响应。
        # 门控（2026-11-09）：面板区已读到任务文案（标题或链接兜底行）
        # 时不放大——能走到这里说明 has_new_task_in 未确认，即旧任务
        # 签名未变化（残留面板）或标题漏检；前者 2x 只会把旧任务再读
        # 一遍、甚至绕过签名变化保护误确认，后者由跟随流程自愈，均无
        # 收益。只有面板 OCR 完全漏检（标题与链接行都没读到）才需要
        # 2x 补读——该路径依赖全帧引擎 'min'/736 放大，单次成本高
        if polls >= 2 \
                and not task_tracker.has_task_in(
                    items, img_np, TASK_TITLE, TASK_FALLBACK_TEXTS) \
                and task_tracker.panel_visible(img=img) \
                and _task_in_tracker_zoom(img):
            # 面板标题条模板缺席时任务不可能渲染（无快捷寻路次数的账号），
            # 2x 全帧引擎放大（单次成本高）纯白付——模板命中（面板在场）
            # 才做漏检补读，与 has_task(fast_absent) 同一面板在场判据
            log("[修罗] 任务块 2x 重识别检出任务", "SYS")
            # 重截一帧补全双区域 OCR：found_frame 需完整帧供 follow
            # 首轮复用（面板绿字点击与对话框处理依赖）
            img2 = win.capture(force_activate=False)
            if img2 is not None:
                t_cap2 = time.time()  # 观测：2x 路径确认帧截取时刻
                items, img_np = task_tracker.ocr_follow(img2)
                found_frame = (items, img_np)
                if block_first_at is None \
                        and _dialog_text_present(items, WUYI_BLOCK_DIALOG_TEXT):
                    block_first_at = time.time()
                t_confirm = t_cap2
                confirm_polls = polls
                confirm_dialog_ocr = True  # ocr_follow 为双区域 OCR
                confirm_block = block_first_at is not None
                break
        _claim_verify_wait(win, pre_sig, t_opt, polls)
    if found_frame is not None:
        # 观测（[领取计时]，临时埋点）：确认帧截帧延迟 = 任务渲染延迟上界；
        # 「确认帧含阻止对话」= 同帧取消优化可行；首见时刻用于判断能否在
        # 校验期提前取消。数据收集完成后删除
        if t_confirm is not None:
            block_txt = "未查" if not confirm_dialog_ocr \
                else ("是" if confirm_block else "否")
            first_txt = f"{block_first_at - t_opt:+.2f}s" \
                if block_first_at is not None else "未见解"
            log(f"[修罗][领取计时] 确认帧 @选项点击后 {t_confirm - t_opt:.2f}s"
                f"（轮询 {confirm_polls}，确认总耗时 {time.time() - t_opt:.2f}s，"
                f"确认帧含阻止对话={block_txt}，阻止对话首见={first_txt}）",
                "INFO")
        tail = f"（{CLAIM_COUNT_TEXT}：{count}）" if count is not None else ""
        return True, f"修罗任务已领取{tail}", found_frame
    # 校验窗口内任务未进追踪：缓存坐标点击没有换来任务（可能点到相邻
    # 选项/对话框未开）→ 清除缓存，下一轮走识别路径重新学习；重走发放
    # 的补判成功也不保留未经确认的缓存坐标（2026-11-22 实机：缓存被
    # 写成「我想取消任务」行上的点后跨轮持久，需人工清理）
    if used_cached:
        app_utils.fixed_pos_clear("claim_option")
        log("[修罗] 缓存坐标点击后任务未进追踪，已清除领取选项缓存"
            "（下一轮识别重学）", "WARN")
    # 未检索到：小地图重走领取点坐标后再次检索（用户 2026-10-09
    # 确认：重走可能触发任务渲染，不直接判失败）。原 Alt+C 飞行重查
    # 已移除——多余逻辑
    ok2, info2 = _relocate_to_claim_spot(win)
    if not ok2:
        log(f"[修罗] {info2}", "WARN")
    elif task_tracker.has_new_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS, pre_sig):
        log("[修罗] 重走领取点后新任务已出现在追踪面板", "SYS")
        tail = f"（{CLAIM_COUNT_TEXT}：{count}）" if count is not None else ""
        return True, f"修罗任务已领取{tail}", None
    # 手动寻路（用户 2026-11-20）：领取选项已点、追踪面板始终无任务，
    # 但领取对话框（阻止它为非作歹）在场 = 任务其实已发放——按对话框
    # 证据补判成功。否则后续每轮领取都会因「入口只剩取消选项」空转。
    if manual_nav:
        img = win.capture(force_activate=False)
        if img is not None and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
            if _dialog_text_present(items, WUYI_BLOCK_DIALOG_TEXT) \
                    and not _dialog_text_present(items, TEAM_WARNING_TEXT):
                _claim_manual_dialog = True
                log("[修罗] 领取选项已点、追踪面板无任务，领取对话框在场，"
                    "按领取成功处理（走手动寻路）", "SYS")
                return (True, "修罗任务已领取（无任务追踪，手动寻路）",
                        (items, img_np))
    # 重走后仍无：不再重试，直接失败（下一轮 has_task 检查兜底，
    # 任务若随后渲染出现会以续跑方式被拾起）
    try:
        titles = [t["title"] for t in task_tracker.read_tasks(win)]
        log(f"[修罗] 验证失败，追踪面板当前标题: "
            f"{' / '.join(titles) if titles else '(无标题行)'}", "WARN")
    except Exception:
        pass
    return False, "已点击领取选项，但任务追踪中未检测到任务（重走领取点后仍无）", None


def _task_absent_in_frame(img):
    """单帧判定追踪面板已无修罗任务（共享实现在 task_tracker）。"""
    return task_tracker.task_absent_in_frame(
        img, TASK_TITLE, TASK_FALLBACK_TEXTS)


def _cancel_task(win, assume_task=False):
    """取消当前修罗任务（战斗失败恢复/手动寻路失败恢复调用）。

    用户指定（2026-11-14）：与领取流程一致——先走到灵兽村领取点、
    点击领取入口模板（领取任务按钮/灵兽村使者）打开对话框，区别是
    取消时点绿色选项「我想取消任务」，最后校验任务从追踪面板消失。
    用户 2026-11-15 补充：点「我想取消任务」后还有二次确认弹窗
    「你真的要取消任务？」，必须点「是」（点「不是」不取消）。
    用户 2026-11-21 补充：身上实际没有任务时，点「我想取消任务」后
    游戏提示「你身上都没有任务，不要来烦我。」——点屏幕中间关闭该
    提示，按任务已不存在返回（不判失败），调用方继续正常领取。

    前置：任务追踪中已有修罗任务（无任务时领取入口不出现，无取消
    对象，且防止把其他对话框选项当取消选项点掉）；战斗中跳过。
    assume_task=True：兼容无快捷寻路（无任务追踪）——跳过追踪前置，
    由对话框里是否出现「我想取消任务」选项判定任务是否存在（用户
    2026-11-20 手动寻路失败恢复用）。
    返回 (是否成功, 描述)；「无需取消」表示任务已不存在。
    """
    global _cancel_confirmed_at
    if is_in_battle(win):
        return False, "战斗中，跳过取消任务"
    if not assume_task and not task_tracker.has_task(
            win, TASK_TITLE, TASK_FALLBACK_TEXTS):
        return False, "任务追踪中无修罗任务，无需取消"
    # 1. 走位到领取点（与领取流程一致）
    ok, info = _walk_to_claim_spot(win)
    if not ok:
        return False, info
    # 2. 点击领取入口模板打开对话框：对话框出现判定改用取消选项
    #    （有任务时领取选项不出现，入口通常是灵兽村使者 NPC 模板）
    ok, info, _src, _pt, seen = _click_entry_ensuring_dialog(
        win, option_needles=CANCEL_OPTION_NEEDLES,
        option_cache_key="cancel_option", action="取消任务",
        allow_auto_dialog=_claim_arrived_by_walk)
    if not ok:
        return False, info
    # 3. 点「我想取消任务」：优先复用对话框出现帧；高性能缓存路径
    #    （seen=None）按缓存坐标直点；未点中走短窗轮询兜底
    clicked = False
    if seen is None:
        clicked = app_utils.high_perf_click(win, "cancel_option",
                                            "取消任务选项", prefix="[修罗] ")
    if not clicked and seen is not None:
        clicked = _click_cancel_option(win, seen[0], seen[1])
    deadline = time.time() + CLAIM_DIALOG_TIMEOUT
    while not clicked and time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.3)
            continue
        items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        clicked = _click_cancel_option(win, items, img_np)
        if not clicked:
            time.sleep(0.3)
    if not clicked:
        return False, f"取消对话框未识别到绿色选项「{CANCEL_DIALOG_OPTION}」"
    # 4. 二次确认（用户 2026-11-15）：点「我想取消任务」后游戏弹出
    #    「你真的要取消任务？」，必须点「是」才真正取消；6s 重领间隔
    #    从这一点击开始计（_cancel_confirmed_at）。漏点/点成「不是」时
    #    任务继续存在，由下面的消失校验兜底判失败（下一轮恢复重试）。
    #    身上没有任务时游戏改为提示「你身上都没有任务，不要来烦我。」
    #    （用户 2026-11-21）：点屏幕中间关闭提示，按任务已不存在返回，
    #    调用方回到正常领取流程——不得判失败，否则恢复链路每轮重走取消
    #    永远卡在这条提示上。
    deadline = time.time() + CANCEL_CONFIRM_TIMEOUT
    confirmed = False
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.3)
            continue
        items, img_np = game_map.ocr_regions(
            img, (task_tracker.DIALOG_REGION,))
        if _norm_dialog_present(items, CANCEL_NO_TASK_TEXT):
            _click_screen_center_safe(win, img=img)
            log("[修罗] 游戏提示「你身上都没有任务，不要来烦我。」，"
                "已点击屏幕中间关闭（按任务不存在处理，继续正常领取）",
                "WARN")
            _close_kept_claim_map(win)
            return True, ("无需取消：游戏提示「你身上都没有任务，"
                          "不要来烦我」（已关闭提示）")
        clicked_confirm = _click_cancel_confirm(win, items, img_np)
        if not clicked_confirm and _norm_dialog_present(
                items, CANCEL_CONFIRM_TEXT):
            # 区域引擎对 1~2 字短选项确定性漏检（2026-11-15 用户真图）：
            # 问题行在场即确认弹窗已开，改走 2x 放大识别兜底
            clicked_confirm = _click_cancel_confirm_zoom(win, img, img_np)
        if clicked_confirm:
            confirmed = True
            _cancel_confirmed_at = time.time()
            break
        time.sleep(CANCEL_CONFIRM_POLL_INTERVAL)
    if not confirmed:
        return False, (f"取消确认弹窗未识别到「{CANCEL_CONFIRM_OPTION}」"
                       f"（任务未取消）")
    # 自动对话框路径保留的小地图：二次确认点掉后补关，防遮挡消失校验
    _close_kept_claim_map(win)
    # 5. 校验任务从追踪面板消失：连续 CANCEL_VERIFY_GONE_POLLS 轮确认
    #    （单轮漏检可能是面板重绘/滑动动画；战斗帧不构成消失证据）。
    #    成功后任务已不存在——调用方下一轮按其常规「无任务」路径处理
    deadline = time.time() + CANCEL_VERIFY_WAIT
    gone_polls = 0
    last_lines = ""
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.3)
            continue
        if is_in_battle_frame(img):
            gone_polls = 0
            time.sleep(0.5)
            continue
        absent, items = _task_absent_in_frame(img)
        if items:
            last_lines = " / ".join(tx for tx, _, s in items[:6] if s >= 0.55)
        gone_polls = gone_polls + 1 if absent else 0
        if gone_polls >= CANCEL_VERIFY_GONE_POLLS:
            log("[修罗] 已取消修罗任务（追踪面板已无任务）", "SYS")
            return True, "已取消修罗任务"
        time.sleep(CANCEL_VERIFY_POLL_INTERVAL)
    # 失败排查：读一次对话区文案（残留对话框/确认弹窗未被点掉），只记录不点击
    try:
        img = win.capture(force_activate=False)
        if img is not None:
            ditem, _ = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
            lines = [tx for tx, _, s in ditem if s >= 0.55]
            if lines:
                log(f"[修罗] 取消后对话区文案: {' / '.join(lines[:8])}", "WARN")
    except Exception:
        pass
    detail = f"（面板残留: {last_lines}）" if last_lines else ""
    return False, (f"已点击「{CANCEL_DIALOG_OPTION}」及确认弹窗"
                   f"「{CANCEL_CONFIRM_OPTION}」，但任务仍在追踪面板{detail}")


def _check_team_ready(win, create_if_missing=False):
    """领取前队伍检查（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.check_team_ready(win, create_if_missing)


def _check_team_with_retry(win, tries=3, create_if_missing=False,
                           away_handling=True):
    """队伍检查带瞬态失败重试（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.check_team_with_retry(
        win, tries, create_if_missing, away_handling=away_handling)


_fight_fb_last_at = 0.0  # 兜底 2x OCR 冷却（防无选项对话框每轮询白耗）


def _click_fight_option_fallback(win, items, img_np):
    """「看打！」选项偶发未被区域 OCR 检出时的兜底（实测 90 轮 2 次：
    区域快引擎漏检选项行，全帧引擎可读——选项行与故事行紧贴时 det
    偶发吞掉）。对对话框区域 2x 放大重识别一次（巫医同款：选项字小
    时放大后 det 可检出）；只有真正识别到绿色「看打」文字才点击——
    不猜像素（像素兜底实测误点场景绿块 3 次，2026-10-12 废弃）。
    对话框区域有故事行（≥120px 宽非绿文本）才尝试；5s 冷却防无选项
    对话框（如队伍警告）每轮询白耗 2x OCR。返回是否已点击。
    """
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
    items2, _ = game_map.ocr_zoom(crop)  # 快引擎：max/1600 检出分辨率同档、CPU 更低
    needle = norm_text(FIGHT_DIALOG_OPTION)
    for txt, rect, score in items2:
        if score < 0.55 or needle not in norm_text(txt):
            continue
        # 映射回窗口坐标；限定对话框区域 + 绿字判定
        rect2 = [l + rect[0] // 2, t + rect[1] // 2,
                 l + rect[2] // 2, t + rect[3] // 2]
        if rect2[0] < task_tracker.PANEL_MAX_X:
            continue
        frame = np.asarray(img)[:, :, :3]
        if not task_tracker.is_green_text(frame, rect2):
            continue
        cx, cy = task_tracker.green_text_center(frame, rect2,
                                                prefer_underline=False)
        human_click(win, cx, cy)
        # 常规回落路径（区域 OCR 漏检 → 2x 放大重识别后成功点击），
        # 非异常，按 INFO 记录（2026-11-16 用户要求降级 WARN）
        log(f"[修罗] 「看打！」选项区域 OCR 漏检，2x 放大重识别后已点击 "
            f"@({cx},{cy})", "INFO")
        app_utils.fixed_pos_set("fight_option", win, cx, cy)
        move_away(win)
        return True
    return False


def _handle_fight_dialog(win, items, img_np):
    """对话开打：跟踪期间出现对话 → 点击绿色选项「看打！」进入战斗。

    点击成功即标记本轮战斗由「看打！」进入（战后据此决定是否返程）。
    OCR 对标点误读常见，去标点后按子串匹配；限定对话框区域
    （x≥PANEL_MAX_X），避免误点追踪面板的绿字链接。
    高性能：检测到看打对话后按缓存坐标直点（首次由识别路径点击成功
    后记录）；同一对话框出现只试一次缓存，未生效（对话框仍在）下次
    轮询回退识别路径并刷新缓存——对话框位置可能随修罗名换行漂移，
    缓存点不中由本路径自愈。
    返回是否已处理。
    """
    global _fight_via_kanda, _fight_cached_used
    needle = norm_text(FIGHT_DIALOG_OPTION)
    present = any(score >= 0.55 and needle in norm_text(txt)
                  and rect[0] >= task_tracker.PANEL_MAX_X
                  and task_tracker.is_green_text(img_np, rect)
                  for txt, rect, score in items)
    if not present:
        _fight_cached_used = False  # 对话框消失：重置，下次出现再用缓存
        # 选项行偶发被区域 OCR 漏检（实测 90 轮 2 次，凤巢七层无名
        # 小妖「想要阻止我…」对话框）：有故事行时按像素兜底点绿字块
        if _click_fight_option_fallback(win, items, img_np):
            _fight_via_kanda = True
            return True
        return False
    if not _fight_cached_used and app_utils.high_perf_click(
            win, "fight_option", "「看打！」", prefix="[修罗] "):
        _fight_cached_used = True
        _fight_via_kanda = True
        return True
    for txt, rect, score in items:
        if score >= 0.55 and needle in norm_text(txt) \
                and rect[0] >= task_tracker.PANEL_MAX_X \
                and task_tracker.is_green_text(img_np, rect):
            cx, cy = task_tracker.green_text_center(img_np, rect, prefer_underline=False)
            human_click(win, cx, cy)
            log(f"[修罗] 已点击「看打！」进入战斗", "SYS")
            app_utils.fixed_pos_set("fight_option", win, cx, cy)
            _fight_via_kanda = True
            return True
    return False


def _on_battle_end(win, img=None):
    """战斗结束回调（follow_task 注入）：判定任务战斗是否失败。

    用户 2026-11-14 定义的两种失败（任一）：
    1. 战斗结束后任务仍在追踪面板；
    2. 战斗结束后落在轮回司（死亡复活点）。
    条件 2 不限进入战斗的来源（随机遭遇战死亡同样需要恢复）；条件 1
    仅在确由「看打！」进入战斗（_fight_via_kanda）时判定——随机遭遇
    战结束后任务当然还在，不能当失败。

    调用点先于任务消失确认：死亡落轮回司时追踪面板可能被游戏收起，
    「面板消失=任务结束」会把战败误判成完成（2026-11-11 日志实测）。
    位置在战斗结束首帧可能尚未渲染，短窗补读 2 次（约 1s）。
    返回 True 表示已判定失败（_battle_failed_reason 记录原因），follow
    立即退出跟踪，由主循环走取消任务/归队恢复流程。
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
        log(f"[修罗] 战斗结束落点在轮回司 "
            f"（{pos[0]}[{pos[1]},{pos[2]}]），判定战斗失败", "WARN")
        return True
    if not _fight_via_kanda or img is None:
        return False
    absent, items = _task_absent_in_frame(img)
    if items is not None and not absent:
        # 战斗结束首帧任务行可能仍在退出动画中：短窗复核一次，仍在才
        # 判失败（防把即将消失的完成态误判成战败）
        time.sleep(0.5)
        img2 = win.capture(force_activate=False)
        absent2, items2 = _task_absent_in_frame(img2) \
            if img2 is not None else (absent, items)
        if items2 is not None and not absent2:
            _battle_failed_reason = "task"
            log("[修罗] 战斗结束但任务仍在追踪面板，判定战斗失败", "WARN")
            return True
    return False


def _parse_claim_destination(win, items=None):
    """从领取对话框 OCR 行解析目的地，返回 (地图名, x, y) 或 None。

    用户 2026-11-20：领取成功后的对话框与「阻止它为非作歹」是同一个，
    实测原文（用户提供）：「请速去大雁塔四层(108, 37)处消灭修罗，
    阻止它为非作歹。」——地图名紧跟半角括号坐标（逗号后可能带空格），
    层名同样适用。OCR 全文先写日志（文案随版本可能调整，便于对照）。
    地图名取「坐标前最近的已知地名」（含 龙窟/凤巢/大雁塔 层名与别名）。
    """
    if items is None:
        img = win.capture(force_activate=False)
        if img is None:
            return None
        # 对话区 OCR 前先对话框模板门控（~9ms）：对话框尚未渲染时跳过
        # 区域 OCR（性能规则：轮询类 OCR 必须先做像素/模板预过滤）
        if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
            return None
        items, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
    lines = [t for t, r, s in (items or [])
             if s >= 0.55 and r[0] >= task_tracker.PANEL_MAX_X]
    raw = " ".join(t for t in lines if t).strip()
    if not raw:
        log("[修罗][手动] 领取对话框无文字，无法解析目的地", "WARN")
        return None
    log(f"[修罗][手动] 领取对话框文案: {raw}", "SYS")
    plain = re.sub(r"\s", "", raw)
    m = MANUAL_DEST_COORD_RE.search(plain)
    if m is None:
        log("[修罗][手动] 对话框未找到「（x,y）」坐标", "WARN")
        return None
    x, y = int(m.group(1)), int(m.group(2))
    names = set(map_nav.all_navigate_maps())
    aliases = getattr(game_map, "WORLD_MAP_NAME_ALIASES", None) or {}
    names |= set(aliases.keys())

    def _nearest_before(limit):
        """坐标（x,y）之前最近的已知地名（同位置取更长者）。

        按「紧邻坐标」定位而不是全文最长命中：对话框里出现「灵兽村使者」
        这类更长的无关地名时，全文最长会把目的地图选错（2026-11-20
        审查：天宫/瑶池等 2 字地名会被更长地名抢走）。
        """
        best = None
        for n in names:
            if not n:
                continue
            pos = plain.rfind(n, 0, limit)
            if pos < 0:
                continue
            key = (pos, len(n))
            if best is None or key > best[0]:
                best = (key, n)
        return best[1] if best else None

    name = _nearest_before(m.start())
    if name is None:
        # 兜底：坐标在前、地名在后的罕见文案——全文最长命中
        name = next((n for n in sorted(names, key=len, reverse=True)
                     if n and n in plain), None)
    if name is None:
        log("[修罗][手动] 对话框未匹配到已知地图名", "WARN")
        return None
    return name, x, y


def _parse_claim_destination_wait(win, items=None, timeout=3.0):
    """强制手动寻路：等领取对话框渲染并解析目的地。

    追踪正常时领取校验可能在对话框渲染前就确认成功（不必等 2 轮），
    校验帧里可能还没有目的地文案——先复用校验帧，未解析到则短窗
    轮询现场 OCR 对话框区域（对话框实测领取后 ~1s 出现）。
    """
    dest = _parse_claim_destination(win, items)
    if dest is not None:
        return dest
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.5)
        dest = _parse_claim_destination(win)
        if dest is not None:
            return dest
    return None


def _task_markers(win, img=None):
    """当前帧上的任务标记点（多命中去重，按从上到下、从左到右排序）。"""
    if img is None:
        img = win.capture(force_activate=False)
    if img is None:
        return []
    pts = game_map.find_all_template_in(img, XIULUO_MARKER_ICON,
                                        threshold=MARKER_THRESHOLD)
    uniq = []
    for p in sorted(pts, key=lambda q: (q[1], q[0])):
        if all((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 >= MARKER_MIN_GAP ** 2
               for q in uniq):
            uniq.append(p)
    return uniq


def _wait_battle_start(win, timeout):
    """等战斗场景出现（点标记/看打后）；出现即标记本轮经看打进入。"""
    global _fight_via_kanda
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_in_battle(win):
            _fight_via_kanda = True  # 用户规则：点标记直接进战斗也算看打进入
            return True
        time.sleep(0.5)
    return False


def _wait_fight_dialog(win, timeout):
    """点标记后等待结果：直接进战斗 / 看打对话 / 其他对话框 / 无反应。

    返回 "fight"（已进战斗）、"dialog"（已点看打）、"other"（有对话框
    但没有看打选项，调用方需关闭换下一个标记）或 None（无反应）。
    "fight"/"dialog" 都置 _fight_via_kanda：点标记直接进战斗同样算
    「看打」进入（用户 2026-11-20 规则），战后据此返程。
    """
    global _fight_via_kanda
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.3)
            continue
        if is_in_battle_frame(img):
            _fight_via_kanda = True  # 直接进战斗也算看打进入（战后返程）
            return "fight"
        if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
            time.sleep(0.3)
            continue
        items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if _handle_fight_dialog(win, items, img_np):
            return "dialog"
        return "other"
    return None


_WALK_GUARD = WalkGuard()  # 手动回合点屏保护（CLAUDE.md 规则 13）


def _click_screen_center_safe(win, img=None, timeout=4.0, button="primary"):
    """点屏幕中间前确认人物站定（寻路中点屏会取消自动寻路）。

    到达判据 ±10 格，返回时可能仍在走最后一段；WalkGuard 用地图位置
    文字区像素差分判定移动，连续「移动」最多等 timeout 秒，超时或无
    帧可查按未寻路放行（与 dialog_common 共享组件的约定一致）。
    button：'primary' 左键（关闭对话框）；'secondary' 右键——Alt+A
    隐藏界面的释放操作（用户 2026-12-03：右键点平面中间才释放）。
    返回是否执行了点击。
    """
    deadline = time.time() + timeout
    frame = img
    while True:
        if frame is None:
            frame = win.capture(force_activate=False)
        state = _WALK_GUARD.walking(win, frame)
        frame = None
        if state is not True or time.time() >= deadline:
            break
        time.sleep(0.3)
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1],
                button=button)
    move_away(win)
    return True


def _dismiss_current_dialog(win):
    """关闭当前普通对话框（仅在对话框模板在场时点屏幕中间一次）。"""
    img = win.capture(force_activate=False)
    if img is None or dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
        return False
    _click_screen_center_safe(win, img=img)
    time.sleep(0.4)
    return True


def _wait_manual_battle_end(win):
    """等本轮战斗结束并判定成败（战斗操作由 battle.watch_loop 线程完成）。

    判定对齐 follow 的 _on_battle_end：
    - 战斗结束首帧位置可能尚未渲染：位置补读最多 3 次（0.5s 间隔）再判；
    - 落点轮回司 = 战斗失败；
    - 战斗结束后任务仍在追踪面板（仅强制手动/有追踪时可见）= 战斗失败
      ——否则会把「随机遭遇/没打中的战斗」当成本轮完成，下一轮跳过任务
      检查直接领取，导致任务卡死。
    返回 (ok, info)。失败由主循环走取消任务重领。
    """
    ok, info = _wait_battle_end(win, timeout=MANUAL_BATTLE_TIMEOUT)
    if not ok:
        return False, info
    app_utils.reset_alt4_clear()  # 战斗走位后 Alt+4 暂时屏蔽自动恢复
    pos = None
    for _ in range(3):
        pos = game_map.read_map_position(win)
        if pos is not None:
            break
        time.sleep(0.5)
    if pos is not None and team.is_in_lunhuisi(pos):
        return False, f"战斗后落在轮回司（{pos[0]}[{pos[1]},{pos[2]}]），判定战斗失败"
    img = win.capture(force_activate=False)
    if img is not None:
        absent, items = _task_absent_in_frame(img)
        if items is not None and not absent:
            # 首帧任务行可能仍在退出动画中：短窗复核一次（同 _on_battle_end）
            time.sleep(0.5)
            img2 = win.capture(force_activate=False)
            absent2, items2 = _task_absent_in_frame(img2) \
                if img2 is not None else (absent, items)
            if items2 is not None and not absent2:
                return False, "战斗结束后任务仍在追踪面板，判定战斗失败"
    return True, "战斗已结束（手动寻路回合）"


def _pos_changed(before, after):
    """人物 HUD 位置是否变化（任一不可读按未变化；地名不比较）。"""
    if before is None or after is None:
        return False
    return (before[1], before[2]) != (after[1], after[2])


def _scan_name_targets(win, img):
    """扫描世界区「xx修罗」怪名候选（黄字），日志带点击点与名字框。

    2026-12-05：怪名标签是黄字，玩家名/称谓不是——yellow_only 过滤
    避免点到玩家；再按角色名标签屏幕位置判地图上/下边，**只在该半边
    选择**（下边只留屏幕中线以下、最下面优先；上边反向；过滤为空不
    点击、不跨中线回退——2026-12-10 用户约定，见 world_target）。
    """
    targets = world_target.find_suffix_targets(
        img, MANUAL_NAME_SUFFIXES, yellow_only=True)
    found_n = len(targets)
    anchor = world_target.player_anchor(win, img=img) if targets else None
    edge = world_target.player_map_edge(anchor[1] if anchor else None)
    if edge is not None:
        targets = world_target.order_edge_points(targets, edge)
    edge_tag = ""
    if edge is not None and anchor is not None:
        edge_tag = (f"（地图{'下边' if edge == 'bottom' else '上边'}优先，"
                    f"角色名标签 y={anchor[1]}，边沿过滤后 {len(targets)} 个）")
    detail = "；".join(
        f"「{txt}」点击({pt[0]},{pt[1]}) 名字框{tuple(rect)}"
        for txt, pt, rect in targets)
    log(f"[修罗][手动] OCR 名字兜底识别到名字候选 {found_n} 个"
        f"{edge_tag}" + (f": {detail}" if detail else ""), "SYS")
    return targets


def _pick_untried(targets, tried):
    """按顺序取未点过的名字候选（同名重复按已点次数跳过）。"""
    skip = dict(tried)
    for txt, pt, rect in targets:
        if skip.get(txt, 0) > 0:
            skip[txt] -= 1
            continue
        return txt, pt, rect
    return None


def _wait_settle_or_dialog(win, timeout, last_pos):
    """点击后人物被带走：等站定并检测战斗/对话框接管。

    名字点到修罗本体后客户端会自动走近目标（左键点地面不会走位，
    HUD 位置变化只可能来自点到别的 NPC），看打对话框要到走近才出现——
    固定 3.5s 窗口会在走动途中误判「无反应」。这里最多再等 timeout 秒：
    检测到战斗/对话框立即返回；位置连续两轮相同（站定）仍无接管返回
    None。返回 (结果, 最新位置)，结果语义同 _wait_fight_dialog。
    """
    global _fight_via_kanda
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(NAME_SETTLE_POLL)
        img = win.capture(force_activate=False)
        if img is not None:
            if is_in_battle_frame(img):
                _fight_via_kanda = True
                return "fight", last_pos
            if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
                items, img_np = game_map.ocr_region(
                    img, task_tracker.DIALOG_REGION)
                if _handle_fight_dialog(win, items, img_np):
                    return "dialog", last_pos
                return "other", last_pos
            pos = game_map.read_map_position(win, img=img)
        else:
            pos = game_map.read_map_position(win)
        if pos is None:
            continue
        if last_pos is not None \
                and (pos[1], pos[2]) == (last_pos[1], last_pos[2]):
            return None, pos
        last_pos = pos
    return None, last_pos


def _ocr_name_candidates_and_fight(win):
    """OCR 世界区「xx修罗」名字兜底：逐个候选点击开打并等战斗结束。

    用户 2026-11-24：目标点在地图边缘时游戏不渲染「任务」小牌（任务
    设计），模板与 Alt+A 兜底都找不到标记时，按名字找目标——领取
    对话框只给坐标没有完整名字，但目标名必为「xx修罗」（如 狂风修罗），
    世界区 OCR 按后缀匹配，点击名字框中心正上方 40px（游戏 NPC 名字
    渲染在角色下方，名望/客栈同款标定）。
    单个候选的处理对齐 Alt+A 标记路径：看打对话或直接进战斗都算命中，
    无反应/其他对话框则关闭换下一个。本兜底在 Alt+A 隐藏界面状态下
    执行（世界区更干净），调用方负责失败后右键点击屏幕中间释放 Alt+A。
    2026-12-05：点击后读 HUD 位置，人物被带到别处（点到别的修罗自动
    走近）就等站定/接管后重截帧重扫，其余候选的旧帧坐标不再使用。
    返回 (ok, info)。
    """
    global _fight_via_kanda
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截图失败，无法 OCR 名字兜底"
    if is_in_battle_frame(img):
        _fight_via_kanda = True
        return _wait_manual_battle_end(win)
    if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        return False, "对话框在场，跳过名字 OCR 兜底"
    # OCR 目标名字前 Alt+4 隐藏玩家昵称（用户 2026-12-20：减少名字叠绘
    # 对「xx修罗」黄字 OCR 的干扰）；站定期间只按一次，走动后自动恢复
    pressed, _alt4_info = app_utils.ensure_alt4_clear(
        win, prefix="[修罗][手动]")
    if pressed:
        img = win.capture(force_activate=False)
        if img is None:
            return False, "截图失败，无法 OCR 名字兜底"
    targets = _scan_name_targets(win, img)
    if not targets:
        return False, "OCR 名字兜底未找到可点击的「xx修罗」"
    tried = {}       # 名字 → 已失败点击次数（重扫后跳过已点过的同名候选）
    clicks = 0
    pos = game_map.read_map_position(win, img=img)
    deadline = time.time() + MANUAL_NAME_BUDGET
    while clicks < MANUAL_NAME_MAX_CLICKS and time.time() < deadline:
        cand = _pick_untried(targets, tried)
        if cand is None:
            break
        txt, pt, rect = cand
        tried[txt] = tried.get(txt, 0) + 1
        clicks += 1
        log(f"[修罗][手动] 名字候选「{txt}」点击 ({pt[0]},{pt[1]})"
            f"，名字框 {tuple(rect)}（第 {clicks} 次）", "INFO")
        human_click(win, pt[0], pt[1])
        move_away(win)
        res = _wait_fight_dialog(win, MARKER_DIALOG_WAIT + 2.0)
        moved = False
        pos2 = None
        if res in (None, "other"):
            pos2 = game_map.read_map_position(win)
            moved = _pos_changed(pos, pos2)
            if res is None and moved:
                # 点击把人物带走了（点到别的修罗自动走近）：等站定/接管，
                # 别在走动途中用旧帧坐标点下一个候选
                res, pos2 = _wait_settle_or_dialog(
                    win, NAME_SETTLE_MAX, pos2)
        if res == "fight" or (res == "dialog" and _wait_battle_start(
                win, MARKER_BATTLE_START_TIMEOUT)):
            log(f"[修罗][手动] 名字候选「{txt}」已进战斗"
                f"（第 {clicks} 次点击）", "SYS")
            return _wait_manual_battle_end(win)
        if res == "dialog":
            # 看打对话框已出现 = 目标已确认（用户 2026-12-03）：不再试
            # 其他名字候选，就当前对话框重试看打点击
            log(f"[修罗][手动] 名字候选「{txt}」看打对话框已确认目标"
                f"但未进战斗，重试点击看打", "WARN")
            return _retry_fight_from_dialog(win)
        if res == "other":
            _dismiss_current_dialog(win)
        else:
            log(f"[修罗][手动] 名字候选「{txt}」无反应"
                f"（第 {clicks} 次点击）", "INFO")
        pos = pos2 if pos2 is not None else pos
        if moved:
            # 人物走动过：同帧算好的其余候选点击点已随镜头过期，重截帧
            # 重扫（怪物本身不动，过期来自人物/镜头位移）。走动后
            # Alt+4 暂时屏蔽自动恢复，重扫前需重新按一次（2026-12-20）
            app_utils.reset_alt4_clear()
            app_utils.ensure_alt4_clear(win, prefix="[修罗][手动]")
            img2 = win.capture(force_activate=False)
            if img2 is None:
                break
            if is_in_battle_frame(img2):
                _fight_via_kanda = True
                return _wait_manual_battle_end(win)
            if dialog_frame_score(img2) >= DIALOG_FRAME_THRESHOLD:
                break  # 对话框仍在前台，不在对话框上扫名字
            targets = _scan_name_targets(win, img2)
            pos = game_map.read_map_position(win, img=img2)
            if not targets:
                break
    if clicks:
        return False, f"OCR 名字候选均未触发战斗（点击 {clicks} 次）"
    return False, "OCR 名字兜底未找到可点击的「xx修罗」"


def _coord_screen_fight(win, dest):
    """特殊地图按任务坐标反查屏幕点点击开打（模板/名字都被遮挡时兜底）。

    用户 2026-11-24：目标名字可能被其他名字叠绘挡住（OCR 读不出）、任务
    小牌在地图边缘也不渲染，按领取对话框给的目标坐标反查当前画面屏幕点
    直接点击。仅有描边锚点模型的特殊地图（莲花洞/波月洞/火云洞/金兜洞）
    可用；点击点在坐标点基础上已上移 25px 落到角色本体。
    返回 (ok, info)。
    """
    map_name, gx, gy = dest
    pt = map_nav.special_coord_screen_point(
        win, map_name, gx, gy,
        emit=lambda m: log(f"[修罗][手动] {m}", "INFO"))
    if pt is None:
        return False, "坐标反查不可用（非特殊地图/无锚点模型/位置不可读）"
    log(f"[修罗][手动] 按任务坐标 ({gx},{gy}) 反查屏幕点 {pt} 点击", "SYS")
    human_click(win, pt[0], pt[1])
    move_away(win)
    res = _wait_fight_dialog(win, MARKER_DIALOG_WAIT + 2.0)
    if res == "fight" or (res == "dialog" and _wait_battle_start(
            win, MARKER_BATTLE_START_TIMEOUT)):
        return _wait_manual_battle_end(win)
    if res == "other":
        _dismiss_current_dialog(win)
    return False, "坐标反查点击后未触发战斗"


def _retry_fight_from_dialog(win, attempts=2):
    """看打对话框已出现（目标已确认）：就当前对话框重试看打直到进战斗。

    用户 2026-12-03 规则：点任务标记或名字「xx修罗」出现看打对话框，
    目标就一定是对的，不得再尝试其他标记/名字候选。点击偶发未生效
    （对话框仍在）时在同一对话框上重试，最多 attempts 次；仍不进战斗
    按本轮失败返回（调用方回灵兽村取消重领）。
    返回 (ok, info)：ok=True 为战斗已结束。
    """
    global _fight_via_kanda, _fight_confirmed
    _fight_confirmed = True  # 目标已确认：后续不再换标记/名字候选
    for _ in range(attempts):
        img = win.capture(force_activate=False)
        if img is not None and is_in_battle_frame(img):
            _fight_via_kanda = True
            return _wait_manual_battle_end(win)
        if img is not None \
                and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
            if not _handle_fight_dialog(win, items, img_np):
                time.sleep(0.5)
                continue
        if _wait_battle_start(win, MARKER_BATTLE_START_TIMEOUT):
            return _wait_manual_battle_end(win)
    return False, "看打对话框已确认目标，但点击后未进入战斗"


def _click_markers_and_wait(win, markers, dialog_wait, phase=""):
    """逐个点击任务标记并等待看打/战斗（首次扫描 / Alt+A / 走开重扫共用）。

    返回命中后的战斗结果 (ok, info)；全部未命中返回 None。
    看打对话框已出现即目标确认（用户 2026-12-03）：不再换其他标记，
    就当前对话框重试点击看打（_retry_fight_from_dialog）。
    phase：日志前缀（如 "Alt+A "、"重扫 "），空串表示到达后首次扫描。
    """
    for i, pt in enumerate(markers, 1):
        human_click(win, pt[0], pt[1])
        move_away(win)
        res = _wait_fight_dialog(win, dialog_wait)
        if res in ("fight", "dialog"):
            log(f"[修罗][手动] {phase}标记 {i}/{len(markers)} 命中"
                f"{'直接进战斗' if res == 'fight' else '看打对话'}", "SYS")
            if res == "fight" or _wait_battle_start(
                    win, MARKER_BATTLE_START_TIMEOUT):
                return _wait_manual_battle_end(win)
            log(f"[修罗][手动] {phase}标记 {i}/{len(markers)} 看打对话框"
                f"已确认目标但未进战斗，重试点击看打", "WARN")
            return _retry_fight_from_dialog(win)
        if res == "other":
            log(f"[修罗][手动] {phase}标记 {i}/{len(markers)} 对话框无看打"
                f"选项，关闭换下一个", "INFO")
            _dismiss_current_dialog(win)
        else:
            log(f"[修罗][手动] {phase}标记 {i}/{len(markers)} 无反应", "INFO")
    return None


def _wait_step_movement(win, start_pos):
    """等走位结束：位置先出现变化、再连续两次相同即站定。

    返回 (状态, 最新位置)，状态 "settled"/"moved"/"stuck"/"battle"。
    start_pos 为点击前的地图位置；None 时按「两帧位置相同」判站定
    （无法判定是否移动，宁可多等一帧）。战斗线程确认战斗中立即返回
    "battle"：修罗没有暗雷（用户 2026-12-03），这里只是防御性中止，
    由调用方按原战斗流程收尾。
    """
    deadline = time.time() + STEP_ASIDE_SETTLE
    last = start_pos
    moved = start_pos is None
    while time.time() < deadline:
        time.sleep(STEP_ASIDE_POLL)
        if battle.watch_in_battle():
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


def _rescan_target_visible(win):
    """走开后重扫目标（可见界面）：任务标记 → 世界区名字 OCR。

    修罗没有特殊地图（用户 2026-12-03：特殊地图只有五倍有），不做
    坐标反查；战斗/对话框在场时跳过重扫，交调用方按原流程处理。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截图失败"
    if is_in_battle_frame(img):
        return False, "战斗中，跳过重扫"
    if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        return False, "对话框在场，跳过重扫"
    markers = _task_markers(win, img=img)
    log(f"[修罗][手动] 走开后重扫识别到任务标记 {len(markers)} 个", "SYS")
    hit = _click_markers_and_wait(win, markers, MARKER_DIALOG_WAIT + 2.0,
                                  phase="重扫 ")
    if hit is not None:
        return hit
    return _ocr_name_candidates_and_fight(win)


def _nudge_aside_via_map(win, dest, cur, attempt):
    """按地图坐标在目标旁 N 格处点地图点轻推（2026-12-04 实机修正）。

    目标在地图最上/最下边时相机被边缘钳制、人物不在屏幕中心，屏幕中心
    偏移换算出的世界距离会被放大（实测 260px 步点实走 16+ 格，目标移出
    画面）。这里直接点地图坐标「目标旁 6 格」：开图/标定/悬停校验/点击
    全部复用 map_nav.start_navigation（领取点/巫医同一条生产路径），走位
    距离精确且与相机位置无关。方向按右/左/上/下轮换（上下用于贴边时
    往里走）。返回 (状态, 位置, 描述)：状态 "settled"/"moved"/"stuck"/
    "battle"；不可用返回 (None, None, "") —— 特殊地图（洞内无小地图）
    或开图/点击失败，调用方回退屏幕步点。
    """
    map_name, tx, ty = dest
    if map_nav.special_map_entry(map_name) is not None:
        return None, None, ""
    dx, dy = STEP_ASIDE_NUDGE_DIRS[attempt % len(STEP_ASIDE_NUDGE_DIRS)]
    nx, ny = tx + dx, ty + dy
    ok, info, _pt = map_nav.start_navigation(
        win, map_name, nx, ny,
        log_fn=lambda m: log(f"[修罗][手动] {m}", "INFO"),
        # trusted 直点：轻推点容差大（差 1-2 格无所谓），只做一次悬停
        # 校验、浮层不出也直接点。完整瞄准在贴边点被图标/NPC 名盖住时
        # 要邻域试探（2026-12-04 12:18 实机多花 7.8s）；标定刚由本轮
        # 初始导航验证/缓存过，几何漂移风险低。无标定则回退屏幕步点。
        trusted=True)
    if not ok:
        log(f"[修罗][手动] 按 ({nx},{ny}) 点地图轻推失败（{info}），"
            f"回退屏幕步点", "INFO")
        return None, None, ""
    # 轻推后地图保持打开（start_navigation 只点图不等到达）：走完必须关闭，
    # 残留地图会盖住后续标记/名字识别；异常（含用户中断）同样收尾
    try:
        state, pos = _wait_step_movement(win, cur)
    finally:
        game_map.close_maps(win, quiet=True)
    return state, pos, f"地图点 ({nx},{ny})"


def _screen_step_aside(win, cur, attempt):
    """屏幕步点走开（兜底）：小幅水平右键，返回 (状态, 位置, 描述)。

    仅在地图坐标轻推不可用时使用（特殊地图/开图失败）。贴边钳制下
    屏幕偏移的世界距离可能被放大数倍，故只用 ±90px 水平小幅，不再使用
    大偏移和上下方向（2026-12-04 龙窟七层 260px 步点实走 16+ 格教训）。
    """
    dx, dy = STEP_ASIDE_STEPS[attempt % len(STEP_ASIDE_STEPS)]
    sx, sy = SCREEN_CENTER_POS[0] + dx, SCREEN_CENTER_POS[1] + dy
    left, top, right, bottom = STEP_ASIDE_BOUNDS
    if not (left <= sx <= right and top <= sy <= bottom):
        return "stuck", None, ""
    human_click(win, sx, sy, button="secondary")
    move_away(win)
    state, pos = _wait_step_movement(win, cur)
    return state, pos, f"步点 ({sx},{sy})"


def _step_aside_rescan(win, dest):
    """目标可能被人物自身/坐骑特效压住：走开拉开视角并重扫（用户 2026-12-03）。

    手动寻路会把人物走到任务坐标格上（到达判定只是检查，客户端不会提前
    停），目标因此被压在人物/特效下面。只在到达后初始标记扫描没命中时
    调用：先读 HUD 位置确认人物确实停在目标坐标附近（±STEP_ASIDE_NEAR
    格，容差外不浪费走位），再走开（用户 2026-11-30：走位用右键），等
    走完重扫标记/名字；走不动/没命中换下一个方向，最多 STEP_ASIDE_MAX 次。
    走开优先按地图坐标轻推（_nudge_aside_via_map，2026-12-04：贴边时
    屏幕步点会走过头）；轻推后离目标超过 STEP_ASIDE_DRIFT_MAX 格视为
    走过头、目标多半出屏，不重扫直接换方向（重扫只会点到满屏其他修罗）。
    修罗没有暗雷（用户 2026-12-03），走开途中若检测到战斗直接中止，交调用
    方按原战斗流程收尾。返回 (ok, info)；info 为空串表示未走开（条件不
    满足/对话框在场等），调用方按原兜底链继续。
    """
    if dest is None:
        return False, ""
    map_name, tx, ty = dest
    pos = None
    for _ in range(2):
        pos = game_map.read_map_position(win)
        if pos is not None:
            break
        time.sleep(0.3)
    if pos is None:
        return False, ""
    _base, layer = map_nav.parse_navigate_target(map_name)
    same_map = (str(pos[0]).strip() == layer) if layer is not None \
        else map_nav.names_match(pos[0], map_name)
    if not same_map:
        return False, ""
    if max(abs(pos[1] - tx), abs(pos[2] - ty)) > STEP_ASIDE_NEAR:
        return False, ""
    cur = pos
    attempts = 0
    for attempt in range(STEP_ASIDE_MAX):
        img = win.capture(force_activate=False)
        if img is None:
            return False, ""
        if is_in_battle_frame(img):
            return False, "走开前已在战斗中"
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            return False, ""
        attempts += 1
        state, moved_pos, how = _nudge_aside_via_map(win, dest, cur, attempt)
        if state is None:
            # 地图轻推不可用（特殊地图/开图失败）：小幅屏幕步点兜底
            state, moved_pos, how = _screen_step_aside(win, cur, attempt)
        if state == "battle":
            # 修罗没有暗雷（用户 2026-12-03）：防御性中止，交调用方
            # 按原战斗流程收尾（不得当本回合完成）
            return False, "走开途中进入战斗"
        if state != "stuck":
            app_utils.reset_alt4_clear()  # 走动后 Alt+4 暂时屏蔽自动恢复
        cur = moved_pos or cur
        if state == "stuck":
            log(f"[修罗][手动] {how or '步点'} 未走动，换下一个方向", "INFO")
            continue
        drift = max(abs(cur[1] - tx), abs(cur[2] - ty))
        if drift > STEP_ASIDE_DRIFT_MAX:
            # 走过头（贴边钳制/绕路）：目标多半已出屏，重扫只会点到满屏
            # 其他「××修罗」，换方向回到目标旁再重扫（2026-12-04 教训）
            log(f"[修罗][手动] 走开后离目标 {drift} 格"
                f"（>{STEP_ASIDE_DRIFT_MAX}），目标可能已出屏，换下一个方向",
                "WARN")
            continue
        log(f"[修罗][手动] 目标未识别（人物遮挡/贴地图边缘），已小幅走开"
            f"（{how}，当前位置 {cur}），重扫目标", "SYS")
        ok, info = _rescan_target_visible(win)
        if ok:
            return ok, info
        if _fight_confirmed:
            # 重扫中已出现看打对话框（目标已确认，用户 2026-12-03）：
            # 不再换方向找其他标记，按本轮失败返回
            return False, info
        log(f"[修罗][手动] 走开后重扫未命中（{info}）", "INFO")
    return False, f"走开 {attempts} 次后仍未找到可点击的任务目标"


def _click_markers_and_fight(win, dest=None):
    """到达目的地后：点任务标记 → 看打 → 等战斗结束。

    用户 2026-11-20 规则：可能有多个标记，逐个点；点了要看到对话框且
    含「看打！」才有效，没有就换下一个。标记找不到（可能被任务追踪/
    其他面板挡住）时：特殊地图先按任务坐标反查屏幕点点击（用户
    2026-11-24，反查需要 HUD 坐标，必须在 Alt+A 之前做）→ 仍没中则
    Alt+A 隐藏界面再识别；还有标记就直接点（直接进入战斗，同样算看打
    进入）。Alt+A 后也没有 → OCR 世界区名字「xx修罗」兜底（用户
    2026-11-24：地图边缘目标不渲染任务小牌），仍未命中则右键点击
    屏幕中间释放 Alt+A，判失败（主循环回灵兽村取消重领）。
    初始标记扫描没命中时，先走开拉开视角重扫一次（_step_aside_rescan，
    用户 2026-12-03：手动寻路会走到任务坐标格上，人物压住修罗导致
    找不到/点不中）。
    dest：_parse_claim_destination 的 (地图名, x, y)，None 跳过坐标反查。
    返回 (ok, info)。
    """
    global _fight_via_kanda, _fight_confirmed
    _fight_confirmed = False  # 新一轮：看打对话框确认标记复位
    # 用户 2026-11-20：进入战斗就不再用 Alt+A 找标记——等这场战斗结束，
    # 按原流程收尾（战斗结束返程）；Alt+A 只用于非战斗时标记被面板遮挡
    if is_in_battle(win):
        _fight_via_kanda = True  # 本回合的战斗已发生：战后走返程收尾
        log("[修罗][手动] 到达时已在战斗中，等战斗结束后按原流程收尾", "WARN")
        return _wait_manual_battle_end(win)
    markers = _task_markers(win)
    log(f"[修罗][手动] 到达后识别到任务标记 {len(markers)} 个", "SYS")
    hit = _click_markers_and_wait(win, markers, MARKER_DIALOG_WAIT)
    if hit is not None:
        return hit
    # 用户 2026-11-20：扫描期间进入战斗同样不再用 Alt+A——等战斗
    # 结束按原流程收尾
    if is_in_battle(win):
        _fight_via_kanda = True
        log("[修罗][手动] 标记扫描期间进入战斗，等战斗结束后按原流程收尾",
            "WARN")
        return _wait_manual_battle_end(win)
    # 特殊地图：标记找不到时先按任务坐标反查屏幕点（用户 2026-11-24）。
    # 必须在 Alt+A 之前做——隐藏界面后 HUD 坐标读不到，反查需要它。
    if dest is not None:
        ok, info = _coord_screen_fight(win, dest)
        if ok:
            return ok, info
    # 目标可能正被人物自身/坐骑特效压住（手动寻路走到任务坐标格上）：
    # 初始标记与坐标反查都没命中时，先走开拉开视角重扫（用户 2026-12-03）。
    ok, step_info = _step_aside_rescan(win, dest)
    if ok:
        return ok, step_info
    if is_in_battle(win):
        _fight_via_kanda = True
        log("[修罗][手动] 走开重扫期间进入战斗，等战斗结束后按原流程收尾",
            "WARN")
        return _wait_manual_battle_end(win)
    # 标记可能被任务追踪等面板挡住：Alt+A 隐藏界面后再识别（用户第 6 条）
    sent, sinfo = app_utils.press_alt_hotkey(
        win, MANUAL_ALT_KEY, "隐藏界面看任务标记", prefix="[修罗][手动]")
    time.sleep(0.6)
    markers2 = _task_markers(win)
    log(f"[修罗][手动] Alt+A 后识别到任务标记 {len(markers2)} 个"
        f"（{sinfo}）", "SYS")
    hit = _click_markers_and_wait(win, markers2, MARKER_DIALOG_WAIT + 2.0,
                                  phase="Alt+A ")
    if hit is not None:
        return hit
    # 地图边缘目标不渲染任务小牌：OCR 世界区名字「xx修罗」兜底
    # （用户 2026-11-24；Alt+A 已隐藏界面，世界区更干净）
    ok, info = _ocr_name_candidates_and_fight(win)
    if ok:
        return ok, info
    # Alt+A 后也没有更多标记：右键点击屏幕中间释放 Alt+A，判失败
    # （用户 2026-12-03：右键点平面中间才是释放操作，左键点屏不会恢复）
    _click_screen_center_safe(win, button="secondary")
    log("[修罗][手动] 已右键点击屏幕中间释放 Alt+A", "SYS")
    step_note = f"；走开重扫未命中（{step_info}）" if step_info else ""
    return False, (f"Alt+A 与 OCR 名字兜底后仍未找到可点击的任务目标"
                   f"（{info}{step_note}；已右键点击屏幕中间释放 Alt+A），"
                   f"按失败处理")


def _manual_nav_round(win, dest, pos_hint=None):
    """无任务追踪的手动寻路回合：寻路 → 点标记开打 → 等战斗结束。

    dest：_parse_claim_destination 的 (地图名, x, y)；None 表示解析失败。
    pos_hint：已知当前位置（领取点附近/巫医后仍在灵兽村时传入），
    免导航开头一次截帧+位置 OCR（只认地名，见 map_nav.pos_hint）。
    组号队员血蓝 pass 走 map_nav 的 on_walk_start 回调：位移启动后、
    到达等待前插入（与 follow 点任务绿字后的寻路期 pass 同语义——
    行走期不占主流程时间；60s 节流与 pass 互斥在 tab_group 内部）。
    返回 (ok, info)。ok=True 表示战斗已结束（_fight_via_kanda 已置位，
    主循环继续返程）；ok=False 需回灵兽村取消任务重领（用户第 7 条）。
    """
    global _fight_via_kanda
    _fight_via_kanda = False
    if dest is None:
        return False, "领取对话框未解析出目的地（对话框全文见日志）"
    map_name, gx, gy = dest
    log(f"[修罗][手动] 目的地: {map_name} ({gx},{gy})，开始手动寻路", "SYS")
    debug_overlay.set_phase("手动寻路")
    app_utils.reset_alt4_clear()  # 寻路走动后 Alt+4 暂时屏蔽自动恢复
    ok, info = map_nav.navigate_to_map_coordinate(
        win, map_name, gx, gy,
        log_fn=lambda m: log(f"[修罗][手动] {m}", "INFO"),
        pos_hint=pos_hint,
        on_walk_start=lambda: _manual_walk_start(win))
    if not ok:
        return False, f"手动寻路失败: {info}"
    return _click_markers_and_fight(win, dest)


def _manual_recover(win, check_team):
    """手动寻路失败恢复（用户第 7 条）：回灵兽村 → 取消任务 → 重新领取。

    与战斗失败恢复的区别：无任务追踪，_cancel_task 不能靠 has_task
    前置判断（会误判「无需取消」把失败当完成）——用 assume_task=True，
    由对话框里是否出现「我想取消任务」选项决定成败。
    战斗中顺延（队伍面板/取消对话框都会干扰战斗，2026-11-20 审查）。
    返回 (是否已取消并进入重领等待, 描述)。
    """
    global _team_checked, _task_gone_last_round, _returned_last_round, \
        _cancel_confirmed_at, _rejoin_deferred
    if is_in_battle(win):
        return False, "战斗中，手动寻路失败恢复顺延到战斗结束后重试"
    if check_team:
        # 只读身份/人数：队长回灵兽村前不替暂离队员归队（同战斗失败恢复）
        status, info = _check_team_with_retry(win, away_handling=False)
        if status == "not_leader":
            if team.is_definitive_not_leader(info):
                log(f"[修罗][手动] 非队长：转保持模式并自动归队（{info}）",
                    "WARN")
                _keep_alive(win, info)
                return False, f"保持模式异常退出（{info}）"
            return False, f"手动寻路失败后队伍身份无法判定（{info}）"
    img = win.capture(force_activate=False)
    pos = game_map.read_map_position(win, img=img) if img is not None else None
    if not (pos is not None and pos[0].strip() == LINGSHOUCUN):
        # 回城符只有任务完成才能用（战斗失败/死亡不可用），走地图寻路
        ok, info = _walk_to_claim_spot(win, just_returned=False)
        if not ok:
            return False, f"回灵兽村失败: {info}"
        _returned_last_round = True
    # 队员归队推迟到队长走位到灵兽村领取点后（同战斗失败恢复）
    _rejoin_deferred = True
    ok, info = _cancel_task(win, assume_task=True)
    if not ok:
        return False, f"取消任务失败: {info}"
    _team_checked = False  # 重新领取前强制队伍检查（与战斗失败恢复一致）
    if "无需取消" in info:
        # 游戏提示「你身上都没有任务，不要来烦我」（用户 2026-11-21）：
        # 任务本就不存在，没有取消动作也就没有重领冷却——直接按无任务
        # 处理，实机下一轮走正常领取（不得卡在取消恢复链路）
        _cancel_confirmed_at = None
        _task_gone_last_round = True
        return True, f"手动寻路失败：任务已不存在（{info}），直接重新领取"
    elapsed = (time.time() - _cancel_confirmed_at
               if _cancel_confirmed_at is not None else 0.0)
    wait = max(0.0, CANCEL_RE_CLAIM_DELAY - elapsed)
    if wait > 0:
        time.sleep(wait)
    _cancel_confirmed_at = None
    _task_gone_last_round = True
    return True, (f"手动寻路失败：已取消任务（{info}），"
                  f"{CANCEL_RE_CLAIM_DELAY}s 后重新领取")


def _follow_to_done(win, first_items=None):
    """跟踪任务直到完成（共享实现在 workflows/claim_flow.py）。

    task_gone_polls=1：修罗每轮均为单杀任务（任务消失即完成），消失
    确认从默认 2 轮降到 1 轮（对齐五倍非黄袍怪轮次，返程交接省 ~0.5s
    ——多一轮 = 0.5s 轮询间隔 + 条带 OCR）。单轮证据可能被 OCR 偶发
    漏读/面板瞬时遮挡污染，由主循环返程前 has_task 全区域复查兜底
    （_task_still_tracked_before_return），两者不得同时放宽。

    battle_end_handler=_on_battle_end：战斗失败判定（用户 2026-11-14）。
    _fight_via_kanda 在跟踪起点复位，只反映本轮「看打！」进入的战斗，
    防上一轮残留值把随机遭遇战当成任务战斗（误取消任务）。
    """
    global _fight_via_kanda, _battle_failed_reason
    _fight_via_kanda = False
    _battle_failed_reason = None
    return claim_flow.follow_to_done(
        win, first_items, title=TASK_TITLE, prefix="修罗",
        extra_dialog_handler=_handle_fight_dialog,
        fallback_keywords=TASK_FALLBACK_TEXTS,
        post_track_handler=_maybe_tab_bars_pass,
        task_gone_polls=1,
        battle_extras_tpl_gate=True, recovery=_walk_to_claim_spot,
        recovery_window=CLAIM_FOLLOW_RECOVER_WINDOW,
        battle_end_handler=_on_battle_end,
        # 行走期跳过周期面板 OCR（追踪面板无倒计时行，任务文案只在
        # 战斗结束/到达后变化；5s 安全帧 + 站定强制刷新）
        walk_track_skip=True)


def _task_still_tracked_before_return(win):
    """返程前复查任务追踪是否仍在（兜住 follow 单轮消失确认的误判）。

    follow 本轮只做 1 轮消失确认（见 _follow_to_done）：单轮证据可能
    被 OCR 偶发漏读/面板瞬时遮挡污染，误判完成会提前返程丢任务。
    返程前用全区域 has_task 复查一次（fast_absent：标题条模板未命中
    且无遮挡面板时跳过区域 OCR，面板缺席场景实测 ~0.22s → ~0.12s
    （裸进程）；模板命中时照常 OCR，暖机 ~0.18s，任务进程内 OCR 线程
    争用按 2~3 倍估算），任务仍在 → 跳过返程、恢复跟踪。修罗每轮均为
    单杀任务，无双杀瞬时为空场景，不需要五倍黄袍怪式的 4s 窗口。
    """
    return task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS,
                                 fast_absent=True)


def _recover_battle_failure(win, check_team):
    """任务战斗失败恢复（用户 2026-11-14 指定流程）。

    1. 身份检查（检查队伍开启时）：非队长不取消/重领——转保持模式 +
       自动归队（死亡落轮回司点「归队」回队长身边）。**只读身份/人数，
       不做暂离处理**（away_handling=False，2026-11-26 用户实机）：
       在轮回司替组号队员归队会把队员传送到轮回司，队长随后回灵兽村，
       队员还得切 Tab 二次归队——归队推迟到队长到达灵兽村后（见
       _rejoin_deferred）。
    2. 回灵兽村：**修罗回城符只有任务完成才能使用**（战斗失败/死亡时
       不可用——用户 2026-11-26 确认；旧逻辑落轮回司走回城符会「使用
       成功」但并未传送），不论人在哪一律走世界地图/小地图寻路。
    3. 取消任务：追踪中仍有任务则点「我想取消任务」→ 确认弹窗点「是」；
       任务已消失（战斗胜利后死亡等）按本轮完成处理。
    4. 取消成功 → 从确认弹窗点「是」起等满 CANCEL_RE_CLAIM_DELAY(6s)
       （取消校验轮询已消耗的时间计入间隔），下一轮重新领取；队伍检查
       标记复位，重新领取前走检查暂离/组号队员归队/补人流程。
    返回 ("canceled"|"completed"|"failed", 描述)。
    """
    global _team_checked, _task_gone_last_round, _returned_last_round, \
        _battle_recovery_pending, _cancel_confirmed_at, _rejoin_deferred
    # 1. 身份：非队长走归队保持模式（队员不能取消/领取队伍任务）。
    #    只读身份/人数，不为暂离队员归队（队长尚未回灵兽村，见文档）
    if check_team:
        status, info = _check_team_with_retry(win, away_handling=False)
        if status == "not_leader":
            if team.is_definitive_not_leader(info):
                log(f"[修罗] 战斗失败，非队长：转保持模式并自动归队（{info}）",
                    "WARN")
                _keep_alive(win, info)  # 保持模式无限循环，用户手动停止
                return "failed", f"保持模式异常退出（{info}）"
            _battle_recovery_pending = True
            return "failed", f"战斗失败后队伍身份无法判定（{info}）"
    # 2. 回灵兽村（回城符只有任务完成才能用——战斗失败/死亡时不可用，
    #    用户 2026-11-26 确认；一律走世界地图/小地图寻路）
    img = win.capture(force_activate=False)
    pos = game_map.read_map_position(win, img=img) if img is not None else None
    at_lingshou = pos is not None and pos[0].strip() == LINGSHOUCUN
    last_info = ""
    if not at_lingshou:
        for attempt in range(_lunhuisi_retry_count):
            ok, last_info = _walk_to_claim_spot(win, just_returned=False)
            if ok:
                break
            log(f"[修罗] 战斗失败后回灵兽村失败（第 {attempt + 1}/"
                f"{_lunhuisi_retry_count} 次）：{last_info}", "WARN")
            time.sleep(3.0)
        else:
            _battle_recovery_pending = True
            return "failed", f"战斗失败后回灵兽村失败: {last_info}"
        _returned_last_round = True
    # 队员归队推迟到队长回到灵兽村领取点之后（见 _rejoin_deferred）：
    # 轮回司归队会把队员传送到轮回司，白跑一趟还要二次归队
    _rejoin_deferred = True
    # 3. 取消任务（任务已消失 = 本轮其实已完成）
    ok, info = _cancel_task(win)
    if "无需取消" in info:
        # 追踪中无任务，或游戏提示「你身上都没有任务，不要来烦我」
        # （用户 2026-11-21）：任务已不存在，按本轮完成处理——无任务
        # 提示不得判取消失败，否则恢复链路每轮重走取消永远卡住
        _battle_recovery_pending = False
        _task_gone_last_round = True
        return "completed", f"战斗失败但任务已不在追踪（{info}），按本轮完成处理"
    if ok:
        _battle_recovery_pending = False
        _team_checked = False  # 重新领取前强制队伍检查（暂离/组号归队/补人）
        # 6s 重领间隔从点击确认弹窗「是」开始计（用户 2026-11-15 指定）：
        # 取消校验轮询已消耗其中一部分，这里只补足剩余的秒数；时间戳
        # 缺失（理论上不会）按完整间隔等待——宁多等不提前领取被拒。
        elapsed = (time.time() - _cancel_confirmed_at
                   if _cancel_confirmed_at is not None else 0.0)
        wait = max(0.0, CANCEL_RE_CLAIM_DELAY - elapsed)
        if wait > 0:
            time.sleep(wait)
        _cancel_confirmed_at = None
        _task_gone_last_round = True
        return "canceled", (f"战斗失败：{info}，"
                            f"{CANCEL_RE_CLAIM_DELAY}s 后重新领取")
    _battle_recovery_pending = True
    return "failed", f"战斗失败后取消任务失败: {info}"


def _maybe_tab_bars_pass(win):
    """组号模式队员血蓝 pass（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.maybe_tab_bars_pass(win)


def _manual_walk_start(win):
    """手动寻路位移启动后的行走期插队：摄妖香续用 → 组号队员血蓝 pass。

    顺序与 follow 点任务追踪后一致（「点击寻路 → 摄妖香 → 切 Tab
    血蓝」，用户 2026-11-04）：手动寻路此前没有摄妖香续用通道，空闲
    兜底线程会在开图期间抢开背包（2026-11-26 实机误点地图走了
    (176,7)）；位移已启动、地图已关闭的行走期才是背包交互安全窗口。
    """
    follow.maybe_sheyaoxiang(win)
    _maybe_tab_bars_pass(win)


def _wait_battle_end(win, timeout=60):
    """等待战斗结束（共享实现在 workflows/return_flow.py）。"""
    return return_flow.wait_battle_end(win, timeout)


def _open_task_box(win):
    """打开背包并确保任务储物格已打开（共享实现在 workflows/return_flow.py）。"""
    return return_flow.open_task_box(win, "[修罗]")


def _find_return_talisman(win):
    """查找修罗回城符（共享实现在 workflows/return_flow.py）。"""
    return return_flow.find_return_item(
        win, XIULUO_RETURN_ICON, "修罗回城符")


def _use_return_talisman(win):
    """右键使用修罗回城符（共享实现在 workflows/return_flow.py）。"""
    return return_flow.use_return_item(
        win, XIULUO_RETURN_ICON, "修罗回城符", "灵兽村", "[修罗]",
        bag_closed_label="回城符")


def _close_return_panels(win):
    """返程收尾关闭面板（共享实现在 workflows/return_flow.py）。"""
    return return_flow.close_return_panels(
        win, "[修罗]", optimized=True,
        failure_detail=True)


def _return_to_npc(win):
    """返程流程（共享实现在 workflows/return_flow.py）。"""
    return _return_flow.run(win)


def verify_return_flow(win, silent=False):
    """验证修罗回程流程（高级设置-验证按钮，主进程调用）。

    与实际返程 _return_to_npc 完全一致，唯一区别是不右键使用回城符：
    仅将鼠标移动到回城符上（不点击，无延时——时序与真实返程一致），
    然后关闭世界地图/小地图/背包。
    silent=True（静默修罗回程按钮）：调用方已开 app_utils.silent_clicks()
    ——全程消息点击、不移动鼠标、不激活窗口，「仅移动鼠标定位」步骤
    改为仅日志定位（无物理鼠标可定位）。返回 (是否成功, 描述)。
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
    # 2. 识别修罗回城符：仅移动鼠标定位，不点击
    pt, info = _find_return_talisman(win)
    if pt is None:
        _close_return_panels(win)
        return False, info
    if silent:
        log(f"[修罗][验证] 已识别修罗回城符 ({pt[0]}, {pt[1]})"
            f"（静默模式，不移动鼠标）", "SYS")
    else:
        human_move(win.rect.left + pt[0], win.rect.top + pt[1])
        log(f"[修罗][验证] 已移动鼠标到修罗回城符 ({pt[0]}, {pt[1]})，"
            f"已定位到（不点击，验证时序与真实流程一致）", "SYS")
    # 3. 关闭世界地图、小地图、背包
    _close_return_panels(win)
    return True, f"验证通过：回城符位于 ({pt[0]}, {pt[1]})"


def verify_claim_flow(win, silent=False):
    """验证修罗领取流程（高级设置-验证按钮，主进程调用）。

    与领取流程一致，但在「点击绿色选项完成领取」前停止：走位 → 领取
    按钮识别 → 点击按钮打开对话框（领取发生在点选项之后，开对话框
    不改变任务状态）→ 识别绿色选项（完整/尾部/帮忙）→ 仅移动鼠标定位（不点击）
    仅定位不点击 → 点击屏幕中间关闭对话框。
    silent=True（静默修罗领取按钮）：调用方已开 app_utils.silent_clicks()
    ——全程消息点击、不移动鼠标、不激活窗口，「仅移动鼠标定位」步骤
    改为仅日志定位（无物理鼠标可定位）。返回 (是否成功, 描述)。
    """
    # 前置：确保战斗已结束（与实际领取一致）
    if is_in_battle(win):
        ok, info = _wait_battle_end(win, timeout=60)
        if not ok:
            return False, info
    # 任务已在追踪时游戏不给重领（领取按钮不出现，实测 20s 空等）→ 明确失败
    if task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS):
        return False, "任务追踪中已有修罗任务，无法验证领取（请先完成当前任务）"
    # 1. 走位到领取点（与实际领取一致）
    ok, info = _walk_to_claim_spot(win)
    if not ok:
        return False, info
    # 2. 领取入口：鼠标定位 → 点击打开对话框；点击后对话框未出现则
    #    小地图重定位后重试（与领取流程共用同一兜底助手）
    ok, info, src2, pt2, _frame = _click_entry_ensuring_dialog(
        win, log_tag="[修罗][验证]", hover_before_click=not silent,
        allow_auto_dialog=_claim_arrived_by_walk)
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
        if _handle_team_warning(win, items, img_np):
            return False, "队伍数量小于 3，无法领取（已关闭提示对话框）"
        found = _find_claim_option(items, img_np)
        if found is not None:
            cx, cy, txt, _fallback, _cacheable = found
            if silent:
                log(f"[修罗][验证] 已识别绿色选项「{txt}」({cx}, {cy})"
                    f"（静默模式，不移动鼠标）", "SYS")
            else:
                human_move(win.rect.left + cx, win.rect.top + cy)
                log(f"[修罗][验证] 已移动鼠标到绿色选项「{txt}」({cx}, {cy})，"
                    f"已定位到（不点击，验证时序与真实流程一致）", "SYS")
            # 4. 点击屏幕中间关闭对话框（不领取）
            human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
            log("[修罗][验证] 已点击屏幕中间关闭对话框（未领取）", "SYS")
            _close_kept_claim_map(win)
            pos_desc = (f"{src2} ({pt2[0]}, {pt2[1]})"
                        if pt2 is not None else src2)
            return True, f"验证通过：{pos_desc}，选项「{txt}」({cx}, {cy})"
        time.sleep(0.3)
    # 对话框未出现或选项未识别：点击屏幕中间清理后失败
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    _close_kept_claim_map(win)
    return False, "对话框选项未识别（未领取，已尝试关闭对话框）"


def verify_cancel_flow(win, silent=False):
    """验证取消任务流程（底层验证函数，暂未接入高级设置按钮）。

    与取消流程一致，但在点「我想取消任务」前停止：走位 → 点击领取
    入口模板打开对话框（点入口不改变任务状态）→ 识别取消绿色选项
    「我想取消任务」→ 仅移动鼠标定位（不点击）→ 点击屏幕中间关闭
    对话框。真正的取消由 _cancel_task 执行。
    前置：任务追踪中已有修罗任务（取消选项仅在有任务时出现）。
    silent=True：调用方已开 app_utils.silent_clicks()（不移动鼠标）。
    返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        ok, info = _wait_battle_end(win, timeout=60)
        if not ok:
            return False, info
    if not task_tracker.has_task(win, TASK_TITLE, TASK_FALLBACK_TEXTS):
        return False, "任务追踪中无修罗任务，无法验证取消"
    # 1. 走位到领取点（与实际取消一致）
    ok, info = _walk_to_claim_spot(win)
    if not ok:
        return False, info
    # 2. 领取入口：点击打开对话框（对话框出现判定按取消选项）
    ok, info, src2, pt2, frame = _click_entry_ensuring_dialog(
        win, log_tag="[修罗][验证]", hover_before_click=not silent,
        option_needles=CANCEL_OPTION_NEEDLES,
        option_cache_key="cancel_option", action="取消任务",
        allow_auto_dialog=_claim_arrived_by_walk)
    if not ok:
        return False, info
    # 3. 识别取消绿色选项：仅移动鼠标悬停，不点击（点击即取消任务）
    found = _find_claim_option(frame[0], frame[1], CANCEL_OPTION_NEEDLES) \
        if frame is not None else None
    deadline = time.time() + CLAIM_DIALOG_TIMEOUT
    while found is None and time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.3)
            continue
        items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        found = _find_claim_option(items, img_np, CANCEL_OPTION_NEEDLES)
        if found is None:
            time.sleep(0.3)
    if found is not None:
        cx, cy, txt, _fallback, _cacheable = found
        if silent:
            log(f"[修罗][验证] 已识别取消选项「{txt}」({cx}, {cy})"
                f"（静默模式，不移动鼠标）", "SYS")
        else:
            human_move(win.rect.left + cx, win.rect.top + cy)
            log(f"[修罗][验证] 已移动鼠标到取消选项「{txt}」({cx}, {cy})，"
                f"已定位到（不点击，验证时序与真实流程一致）", "SYS")
        # 4. 点击屏幕中间关闭对话框（不取消任务）
        human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
        log("[修罗][验证] 已点击屏幕中间关闭对话框（未取消任务）", "SYS")
        _close_kept_claim_map(win)
        pos_desc = (f"{src2} ({pt2[0]}, {pt2[1]})"
                    if pt2 is not None else src2)
        return True, f"验证通过：{pos_desc}，选项「{txt}」({cx}, {cy})"
    # 选项未识别：点击屏幕中间清理后失败
    human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
    _close_kept_claim_map(win)
    return False, "取消对话框选项未识别（任务未取消，已尝试关闭对话框）"


def _build_shout_text(template=None):
    """缺人喊话内容：读取修罗设置里的喊话内容（默认
    「百次修罗来人，效率队，来{种族}」），把 {种族} 占位符替换为
    必须种族（顿号连接；无必须种族时替换为「随意来人」）。

    模板例：必须种族 男人+男鬼 → 「百次修罗来人，效率队，来男人、男鬼」；
    无必须种族 → 「百次修罗来人，效率队，来随意来人」。
    注意：不得带连续「+」号——游戏聊天拦截连续加号（实测消息不出
    现在公屏，喊话测试按钮二分定位确认）。
    """
    if template is None:
        template = load_xiuluo_shout_text()
    races = load_xiuluo_settings()["races"]
    filled = "、".join(races) if races else "随意来人"
    # 兼容中文输入法打出的全角大括号「｛种族｝」
    return (template.replace("{种族}", filled)
            .replace("｛种族｝", filled))


def _shout_recruit(win):
    """缺人自动喊话（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.shout_recruit(win)


def _monitor_team_and_fill(win, create_if_missing=False):
    """队长缺人监控循环（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.monitor_team_and_fill(win, create_if_missing)


def _keep_alive(win, info):
    """非队长保持 + 自动归队（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.keep_alive(win, info)


def _auto_create_team_once(win):
    """自动创建队伍一次（共享实现在 workflows/team_flow.py）。"""
    return _team_flow.auto_create_team_once(win)


def _task_state(win):
    """续跑状态判定（共享实现在 workflows/claim_flow.py）。"""
    return claim_flow.task_state(win, TASK_TITLE, TASK_FALLBACK_TEXTS)


def run_loop(win, cycle_interval=1.0):
    """修罗主循环：领任务 → 寻路 → 对话开打 → 战斗 → 返程 → 循环领取。

    领取逻辑（用户确认）：
    1. 非队长 → 核心流程不执行，任务保持运行仅战斗线程自动操作
    2. 不在领取点时先预检队伍（身份+人数，一次面板开合）：人数满足
       → 走位后直接领取（不重复开面板）；缺人 → 走位后等 10s 进入
       监控循环正常轮询；瞬态失败原地重查不走位（非队长不白走寻路）
    3. 首次领取前到达后持续监控队伍人数：满足最少人数才领取，
    不满足 10 秒重查（人留在领取点，只开队伍面板检查）
    4. 队伍检查仅首次领取前执行一次（_team_checked）：首次领取成功后
    后续轮次直接走位领取，不再开面板（每轮省 5~7s）；领取失败时
    补查一次队伍状态——非队长转保持模式，人数不足恢复领取前
    监控（等人数满足再领取），检查通过则下轮直接重试领取

    结束条件：完成任务次数达到设置的次数上限（通用设置-任务次数）
    即返回结束原因、任务随之停止（无其他结束条件）。
    返回结束原因描述。
    """
    global _fight_via_kanda, _battle_failed_reason, _battle_recovery_pending, \
        _manual_recovery_pending, _team_checked, _task_gone_last_round, \
        _returned_last_round, _shout_text, _rejoin_deferred
    max_rounds = load_task_counts().get(TASK_MODE, 0)
    log(f"[修罗] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}", "SYS")
    # 高性能模式开关由 main.task_start 按通用设置置位（共享设施）
    # 检查队伍开关（通用设置-修罗设置，默认开启）：关闭时领取前跳过
    # 全部队伍检查（非队长判定/人数监控），直接走位领取
    check_team = load_xiuluo_check_team()
    # 兼容无快捷寻路（修罗设置开关，默认开启，用户 2026-11-20）：领取后
    # 追踪面板没有修罗任务（快捷寻路被消耗）时，从领取对话框解析目的地
    # 走手动寻路；有追踪时完全走原 follow 流程，不受影响
    manual_nav = load_xiuluo_manual_nav()
    # 强制手动寻路（修罗设置，默认关闭，测试用）：即使有任务追踪
    # （快捷寻路可用）也走手动寻路；开启时视同打开兼容无快捷寻路
    force_manual = load_xiuluo_force_manual()
    manual_enabled = manual_nav or force_manual
    if force_manual and not manual_nav:
        log("[修罗] 强制手动寻路已开启（兼容无快捷寻路开关关闭，"
            "按开启处理）", "SYS")
    log(f"[修罗] 兼容无快捷寻路: "
        f"{'开（无追踪时手动寻路）' if manual_enabled else '关'}"
        + ("；强制手动寻路: 开（忽略任务追踪）" if force_manual else ""), "SYS")
    # 自动巫医（通用设置开关，默认开、每 5 轮一次）：每 N 轮领取后
    # 无条件前往巫医 NPC 医治，血蓝正常也照常（对话框处理复用战斗线程逻辑）
    auto_wuyi = load_xiuluo_auto_wuyi()
    wuyi_interval = max(1, load_xiuluo_wuyi_interval())
    log(f"[修罗] 自动巫医: {'开' if auto_wuyi else '关'}"
        + (f"（每 {wuyi_interval} 轮）" if auto_wuyi else ""), "SYS")
    # 自动修理装备（通用设置开关，默认开、每 30 场战斗一次）：每轮领取后
    # 按今日累计战斗场次判断，满足即前往洛阳城修理（repair.py）
    auto_repair = load_xiuluo_auto_repair()
    repair_interval = max(1, load_xiuluo_repair_interval())
    log(f"[修罗] 自动修理装备: {'开' if auto_repair else '关'}"
        + (f"（每 {repair_interval} 场战斗）" if auto_repair else ""), "SYS")
    log(f"[修罗] 检查队伍: {'开（领取前检查队伍）' if check_team else '关（跳过队伍检查，直接领取）'}", "SYS")
    auto_kick = load_xiuluo_auto_kick_away()
    auto_kick_txt = (f"开（{load_xiuluo_kick_away_minutes()} 分钟未归队请离）"
                     if auto_kick else "关（不自动请离，组号队员归队照常）")
    log(f"[修罗] 暂离超时自动请离: {auto_kick_txt}", "SYS")
    _shout_text = _build_shout_text() if load_xiuluo_shout_switch() else ""
    if _shout_text:
        log(f"[修罗] 缺人自动喊话: 开（{_shout_text}，最短间隔 {SHOUT_MIN_INTERVAL}s）", "SYS")
    # 自动创建队伍（修罗设置开关，默认开启）：任务开始时若无队伍自动
    # 创建（组队按钮 → 菜单「创建队伍」），创建成功后走正常队伍检查与
    # 补人流程；已有队伍时本开关无其他逻辑。战斗中不操作（组队菜单会
    # 遮挡战斗操作），顺延到战斗结束后的首次检查。
    # 合并执行（2026-11-11 组号逻辑优化）：开启「检查队伍」时不再单独
    # 开一次菜单查「是否已组队」——自动创建并入首次队伍面板打开（组号
    # 走 startup_check，单号走首次领取前队伍检查），同一次菜单打开完成
    # 「有无队伍 / 开面板 / 缺队伍则创建」，省重复点击组队按钮；仅
    # 「检查队伍」关闭（没有可合并的检查）时才单独执行。
    auto_create = load_xiuluo_auto_create_team()
    log(f"[修罗] 自动创建队伍: {'开（无队伍时任务开始自动创建）' if auto_create else '关'}", "SYS")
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
            log(f"[修罗] 启动清场: {apply_clear_info}", "SYS")
    else:
        log("[修罗] 战斗中，申请待处理态清场顺延至战斗结束", "INFO")
    pending_create = auto_create
    create_defer_logged = False
    if pending_create and not check_team:
        # 检查队伍关闭：没有可合并的队伍检查，自动创建单独执行（原链路）
        if not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        else:
            create_defer_logged = True
            log("[修罗] 战斗中，自动创建队伍顺延至战斗结束", "INFO")

    done = app_utils.task_progress_done(win, TASK_MODE)  # 当天已完成（跨重启持久）
    if done:
        log(f"[修罗] 恢复当天进度: 已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[修罗] 当天进度已达上限 {done}/{max_rounds}，无需再执行", "SYS")
        return f"已完成 {done} 次修罗任务，达到次数上限 {max_rounds}"
    # 组号专用（高级设置开关，默认开启）：一窗口多 Tab 多账号时激活，
    # 队长带队、队员按账号配置挂战斗/巫医/补血蓝。激活时要求「检查
    # 队伍」开关必须开启（队员身份靠队伍面板匹配，用户 2026-11-07
    # 指定）；队长判定后检查队员组号战斗动作设置，缺失即停止任务
    # 提示先设置。已登录 Tab <2（单号）不激活，行为与旧版完全一致。
    tab_group.init_task(win, TASK_MODE, load_xiuluo_tab_group())
    group_leader_confirmed = False  # 组号启动检查已确认队长：首次领取前不再
                                    # 为身份判定开面板（2026-11-11）
    group_team_count = None  # 组号启动检查面板昵称人数下限（None=未读到）：
                             # 达到修罗设置人数时首次领取前免队伍检查
                             # （2026-11-11 组号逻辑优化）
    group_min_members = None
    if tab_group.active():
        if not check_team:
            log("[修罗] 组号模式要求开启「检查队伍」开关（修罗设置），停止任务，请开启后重新启动", "ERROR")
            return "组号模式：请先在修罗设置开启「检查队伍」开关后重新启动"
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
                log(f"[修罗] {leader_info}，组号降级为普通非队长模式继续运行", "WARN")
            else:
                log(f"[修罗] {leader_info}，停止任务（组号模式要求队长带队，请在队长 Tab 下启动）", "ERROR")
                return f"组号模式：{leader_info}，请在队长 Tab 下启动任务"
        else:
            missing, member_info = tab_group.startup_member_check(win, panel_names)
            if missing:
                names = "、".join(f"{m['name']}({m['id']})" for m in missing)
                log(f"[修罗] 组号队员 {names} 未设置战斗动作，停止任务"
                    f"（请在「组号」设置面板设置后重新启动）", "ERROR")
                return f"组号模式：请在「组号」设置面板为 {names} 设置战斗动作后重新启动"
            log(f"[修罗] 组号启动检查: {member_info}", "SYS")
            # 启动检查已确认队长：首次领取前的队伍检查用本快照替代，
            # 抢盒子的队长规则依赖此记录（跳过检查时无 check_team_min）
            team.record_leader_status(True)
            group_leader_confirmed = True
            group_team_count = tab_group.startup_team_count(panel_names)
            group_min_members = load_xiuluo_settings()["min_members"]
            if group_team_count is not None:
                log(f"[修罗] 组号启动检查：队伍面板可读成员 {group_team_count} 人"
                    f"（人数下限，满 {group_min_members} 人免首次领取前队伍检查）",
                    "INFO")
            acts = tab_group.leader_battle_actions()
            log(f"[修罗] 组号队长战斗动作: 人物 {acts['char']}，召唤兽 {acts['beast']}"
                + ("（本账号组号设置）" if tab_group.load_group_actions().get(tab_group.leader_id())
                   else "（通用战斗设置）"), "SYS")
    round_no = 0
    while True:
        round_no += 1
        log(f"[修罗] ==== 第 {round_no} 轮 ====", "SYS")
        # 组号护栏：pass 切回失败残留时先回队长 Tab 再走本轮流程
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            time.sleep(cycle_interval)
            continue
        # 申请待处理态清场顺延（启动时战斗中）：战斗结束后的首个非战斗
        # 轮次执行，一次即消费；先清场后创建——清场后按钮恢复普通态，
        # 创建流程的菜单才能打开
        if pending_apply_clear and not is_in_battle(win):
            pending_apply_clear = False
            hit, apply_clear_info = team.clear_pending_apply(win)
            if hit:
                log(f"[修罗] 启动清场: {apply_clear_info}", "SYS")
        # 自动创建队伍顺延（启动时战斗中、检查队伍关闭）：战斗结束后的
        # 首个非战斗轮次单独执行，一次即消费；开启检查队伍时由首次队伍
        # 检查合并执行（见领取前队伍检查），这里不开菜单
        if pending_create and not check_team and not is_in_battle(win):
            pending_create = False
            _auto_create_team_once(win)
        elif pending_create and not check_team and not create_defer_logged:
            create_defer_logged = True
            log("[修罗] 战斗中，自动创建队伍顺延至战斗结束", "INFO")
        # 0. 上一轮战斗失败恢复未完成（回灵兽村/取消任务失败）：本轮先
        #    重试恢复，不得回到任务跟踪——旧任务仍在追踪，直接继续跟踪
        #    会反复打同一任务（用户 2026-11-14 疑问的缺口）。战斗中不
        #    操作（队伍面板/取消对话框都会干扰战斗），顺延到战斗结束
        if _battle_recovery_pending and not is_in_battle(win):
            debug_overlay.set_phase("战斗失败恢复")  # 看板阶段
            status, rinfo = _recover_battle_failure(win, check_team)
            if status == "canceled":
                _battle_recovery_pending = False
                log(f"[修罗] {rinfo}", "SYS")
                time.sleep(cycle_interval)
                continue
            if status == "completed":
                _battle_recovery_pending = False
                log(f"[修罗] {rinfo}", "SYS")
                # 任务已消失：继续本轮领取流程（_task_gone_last_round 已置位）
            else:
                log(f"[修罗] {rinfo}", "WARN")
                time.sleep(cycle_interval)
                continue
        # 0b. 上一轮手动寻路失败恢复未完成（回灵兽村/取消任务失败）：
        #     任务可能仍存在且无追踪，直接进领取只会空转——先重试恢复
        #     （2026-11-20 审查：此前失败后没有重试入口）
        if _manual_recovery_pending and not is_in_battle(win):
            debug_overlay.set_phase("手动寻路失败恢复")  # 看板阶段
            rok, rinfo = _manual_recover(win, check_team)
            if rok:
                _manual_recovery_pending = False
                log(f"[修罗][手动] {rinfo}", "SYS")
            else:
                log(f"[修罗][手动] {rinfo}", "WARN")
            time.sleep(cycle_interval)
            continue
        # 1. 领任务：任务追踪中已有修罗任务（续跑）→ 跳过领取，直接跟踪。
        #    上一轮已确认任务完成（follow_task 以任务消失为完成判据）时，
        #    本轮开始必然无任务——has_task（区域 OCR ~0.9s）只在可能
        #    续跑时检查（进程首轮或上轮跟踪失败未确认完成）
        claim_items = None  # 领取校验帧（续跑路径无，跟踪首轮自行截图+OCR）
        repair_round = False  # 本轮是否执行了自动修理（续跑路径不修理）
        manual_round = False  # 本轮是否走无追踪手动寻路（兼容无快捷寻路）
        manual_dest = None    # 手动寻路目的地 (地图名, x, y)，来自领取对话框
        # 续跑检查（一次截帧）：追踪面板是否有修罗任务。面板门控只用于
        # 「任务存在」判定（防静态区域浮字误命中），面板缺席/战斗帧按
        # 无任务放行进入领取分支——用户 2026-11-11：领取被拒→补人→
        # 人数够了必须继续领取，不能被面板缺席阻塞流程
        if _task_gone_last_round:
            task_present = False
        else:
            task_present = _task_state(win)
        if task_present:
            log("[修罗] 任务追踪中已有修罗任务，直接跟踪", "SYS")
            # 已有任务必为队长（用户 2026-10-25 确认）：置位队长记录与
            # 队伍检查标记，下一轮领取免「队长判定 + 监控补人」双检查、
            # 直接走领取；领取被拒人数不足时仍由 _claim_task 的监控补人
            # 流程兜底
            team.record_leader_status(True)
            _team_checked = True
        else:
            if _task_gone_last_round:
                _task_gone_last_round = False
                log("[修罗] 上一轮已确认任务完成，跳过任务检查，直接领取", "INFO")
            # 刚返程标记：进入领取流程即消耗复位（仅紧邻轮次生效；
            # 位置识别失败时等待传送加载完成，见 _walk_to_claim_spot）
            just_returned = _returned_last_round
            _returned_last_round = False
            # 队伍检查受「检查队伍」开关门控（默认开启；关闭=完全跳过），且仅在
            # 首次领取前执行（_team_checked 置位后跳过）：每轮回程后开面板
            # 检查耗时 5~7s，首次领取成功后不再重复
            pre_status = None  # 1.0 预检结果（ready/wait）：走位后按结果
                               # 分支，避免监控循环重复开面板检查
            if check_team and not _team_checked:
                if group_leader_confirmed:
                    # 组号启动检查刚在同一面板打开内确认过队长与成员
                    # （2026-11-11 优化）：不再为首次领取重开面板。人数
                    # 取面板昵称下限——达标直接领取（ready），不足/未读
                    # 到则走位后由监控循环补人
                    if group_team_count is not None \
                            and group_team_count >= group_min_members:
                        pre_status = "ready"
                        log(f"[修罗] 组号启动检查已确认队伍 {group_team_count}/"
                            f"{group_min_members} 人，跳过首次领取前队伍检查", "SYS")
                    elif group_team_count is not None:
                        log(f"[修罗] 组号启动检查读到 {group_team_count}/"
                            f"{group_min_members} 人，走位后进入监控循环补人", "SYS")
                    else:
                        log("[修罗] 组号启动检查已确认队长（人数未读到），"
                            "走位后进入监控循环检查", "SYS")
                else:
                    # 1.0 非队长判定：已在领取点附近时跳过（返程落点就在
                    #    领取点，1.2 监控循环马上会检查——先查再走位会让面板
                    #    连续开合两次，一次开合实测 5~7s）；不在领取点则先
                    #    判定身份，非队长不白走寻路
                    img0 = win.capture(force_activate=False)
                    pos0 = game_map.read_map_position(win, img=img0) \
                        if img0 is not None else None
                    frame0 = cv2.cvtColor(np.asarray(img0), cv2.COLOR_RGB2BGR) \
                        if img0 is not None else None
                    # 按钮直达信号只在地图名读不出或为灵兽村时可信
                    # （按钮模板与五倍领取按钮跨图误命中，见 _walk_to_claim_spot）
                    at_spot = _near_claim_spot(pos0, CLAIM_NEAR_TOLERANCE) \
                        or (frame0 is not None
                            and (pos0 is None or pos0[0].strip() == LINGSHOUCUN)
                            and game_map.match_frame_np(frame0, LINGQU_ICON) is not None)
                    if not at_spot:
                        # 瞬态失败（遮挡/按钮未命中/截图失败）原地按间隔重查、
                        # 不走位——瞬态下身份未定，走位会让非队长白走寻路
                        # （用户 2026-10-27）；真实队长瞬态恢复后原地通过检查
                        # 再走位，无进度损失。确定性非队长由 _keep_alive 处理。
                        # 自动创建队伍并入本次检查（同一次菜单打开）
                        # 战斗失败恢复后队长尚未回到灵兽村：本次只读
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
                            log(f"[修罗] {info}（瞬态失败，{interval}s 后原地重查）", "WARN")
                            time.sleep(interval)
            elif pending_create and not is_in_battle(win):
                # 首次领取前队伍检查已被「续跑任务」置位跳过
                # （_team_checked）：自动创建无检查可合并，单独兜底一次；
                # 战斗中不操作，顺延到下一轮
                pending_create = False
                _auto_create_team_once(win)
            # 1.1 队长：队伍是否满都先走到领取点附近
            debug_overlay.set_phase("前往领取点")  # 看板阶段
            ok, info = _walk_to_claim_spot(win, just_returned=just_returned)
            if not ok:
                log(f"[修罗] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            # 走位成功 = 队长已到灵兽村领取点：解除队员归队推迟，
            # 后续监控/领取被拒补人链路可放心替暂离队员归队
            _rejoin_deferred = False
            if not check_team:
                # 关闭队伍检查：不开面板判定身份，任务自行寻路即视为
                # 队长（抢盒子的队长规则依赖此记录，见 battle._handle_hezi）
                team.record_leader_status(True)
            if check_team and not _team_checked:
                # 1.2 首次领取：监控循环（查人数 → 缺人补一名申请人 →
                #     立即重查；人满才继续领取；非队长转保持模式不返回）。
                #     1.0 已确认人数满足（ready）→ 直接领取不再开面板；
                #     1.0 已知缺人（wait）→ 走位后等 10s 再进监控正常轮询
                #     （面板刚开合过，立即重查是冗余的连续开合）；
                #     1.0 未检查（已在领取点）→ 照常立即监控
                if pre_status == "ready":
                    log("[修罗] 走位前队伍检查已通过（人数满足），直接领取", "SYS")
                elif _arrival_claim_dialog_up(win):
                    # 到达领取点后领取对话框**确实已弹出**（小地图黄字
                    # 走位命中任务目标）：直接进领取流程点选项，人数不足
                    # 由领取流程自带的拒绝→监控补人处理（用户 2026-11-16
                    # 原则：只有对话框真的出现才跳过队伍监控——没点中黄字
                    # 时不会弹，必须走正常队伍监控人满再领取；模态对话框
                    # 会拦住组队菜单，监控在对话框在场时必然失败）。未组队
                    # 时由领取被拒后的监控首次检查自动创建（_claim_task
                    # create_team_if_missing）。
                    log("[修罗] 到达后领取对话框已自动弹出：跳过首次领取前"
                        "队伍监控，直接领取（人数不足走补人逻辑）", "SYS")
                else:
                    if pre_status == "wait":
                        # 面板开合间隔等待期间独立快查申请：有申请立即
                        # 进监控处理（不必等满 10s）
                        _team_flow.wait_apply_pending(
                            win, TEAM_CHECK_RETRY_INTERVAL)
                    if _arrival_claim_dialog_up(win, timeout=0.0):
                        # 预检等待期间角色才走到目标旁、对话框此时才弹出：
                        # 同样改走直接领取（对话框在场时监控开不了组队菜单）
                        log("[修罗] 领取对话框已自动弹出：跳过队伍监控，直接领取"
                            "（人数不足走补人逻辑）", "SYS")
                    else:
                        debug_overlay.set_phase("检查队伍")  # 看板阶段
                        log("[修罗] 首次领取前进入队伍监控循环（缺人自动补）", "SYS")
                        # 预检被跳过（已在领取点/组号人数不足）时，自动
                        # 创建并入监控的首次检查
                        _monitor_team_and_fill(win, create_if_missing=pending_create)
                        pending_create = False
                        log("[修罗] 队伍人数满足要求，开始领取", "SYS")
            # 1.3 领取任务（校验帧随返回值带出，跟踪首轮复用免重复 OCR）；
            #     队伍不足被拒（战斗力异常强大提示）在 _claim_task 内已
            #     按开关重入监控补人循环，其余失败直接下轮重试
            debug_overlay.set_phase("领取任务")  # 看板阶段
            ok, info, claim_items = _claim_task(
                win, allow_fill=check_team,
                create_team_if_missing=pending_create,
                manual_nav=manual_enabled)
            if not ok:
                log(f"[修罗] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
            log(f"[修罗] {info}", "SYS")
            team.record_leader_status(True)  # 领取成功必为队长（关闭检查队伍时抢盒子队长规则靠此记录）
            _team_checked = True  # 首次领取成功：后续轮次跳过队伍检查
            _fight_via_kanda = False  # 新一轮开始：重置「看打！」进入战斗标记
            # 自动巫医：每 N 轮领取后无条件前往巫医 NPC 医治，
            # 血蓝正常也照常（失败仅记日志，不阻断后续寻路）。
            # 期望流程（2026-10-31）：领取完成 → 取消「阻止它为非作歹」
            # 对话框（若有）→ 去巫医 → 识别模板 → 点击 → 全部医治；
            # 对话框可能在走近巫医时才弹出，到达窗口另有兜底
            wuyi_round = auto_wuyi and round_no % wuyi_interval == 0
            repair_round = auto_repair and repair.is_due(win, TASK_MODE,
                                                         repair_interval)
            # 领取校验确认帧的 OCR 行（取帧失败路径为 None）：实测已含该
            # 对话框（2026-11-10 3/3 轮），直接复用取消免一次截图+OCR
            claim_dialog_items = claim_items[0] if claim_items else None
            # 兼容无快捷寻路（用户 2026-11-20）：领取以「对话框证据」确认
            # 时再看追踪面板——有任务走原 follow，没有则本轮回合改走
            # 手动寻路（目的地先于对话框关闭解析，动作在下方 follow 处分叉）
            if manual_enabled and (force_manual or _claim_manual_dialog):
                # fast_absent（2026-11-25）：面板标题条模板缺席且无遮挡
                # 面板时直接判无任务（~0.12s vs 区域 OCR ~0.5s）。本调用
                # False 只走手动寻路、不触发重试/重领（校验循环已按
                # 对话框证据确认领取成功），符合 fast_absent 的使用边界；
                # 面板在场时照常 OCR，不影响有追踪账号走 follow。
                tracker_has = task_tracker.has_task(
                    win, TASK_TITLE, TASK_FALLBACK_TEXTS, fast_absent=True)
                if tracker_has and not force_manual:
                    log("[修罗] 兼容无快捷寻路：追踪面板已有任务，"
                        "走原跟踪流程", "SYS")
                else:
                    manual_round = True
                    if force_manual:
                        # 强制模式：领取刚结束，校验帧可能早于对话框渲染，
                        # 短窗等对话框出现再解析目的地
                        manual_dest = _parse_claim_destination_wait(
                            win, claim_dialog_items)
                        log("[修罗][手动] 强制手动寻路：忽略任务追踪，"
                            "改走手动寻路"
                            + (f"（目的地 {manual_dest[0]} "
                               f"({manual_dest[1]},{manual_dest[2]})）"
                               if manual_dest else "（目的地解析失败）"), "SYS")
                    else:
                        manual_dest = _parse_claim_destination(
                            win, claim_dialog_items)
                        log("[修罗][手动] 本轮无任务追踪，改走手动寻路"
                            + (f"（目的地 {manual_dest[0]} "
                               f"({manual_dest[1]},{manual_dest[2]})）"
                               if manual_dest else "（目的地解析失败）"), "SYS")
            if wuyi_round:
                debug_overlay.set_phase("自动巫医")  # 看板阶段
                _dismiss_wuyi_block_dialog(win, items=claim_dialog_items)
                ok2, info2 = _auto_wuyi(win)
                log(f"[修罗][巫医] {info2}", "SYS" if ok2 else "WARN")
            else:
                # 正常回合同样取消该对话框：否则它挂在屏幕中央 10s+，
                # follow 对话区 OCR + 战斗线程巫医检查 + 看打 2x 兜底
                # 三重空烧（2026-11-09 py-spy 实测领取后 CPU 峰值来源）
                _dismiss_block_dialog_after_claim(win, items=claim_dialog_items)
            # 自动修理装备（用户流程，默认开、每 30 场战斗一次）：今日累计
            # 场次达到间隔 → 前往洛阳城修理（巫医之后：同图巫医先做，修理
            # 跨图后直接恢复寻路）。失败仅记日志，不阻断后续寻路。
            if repair_round:
                debug_overlay.set_phase("自动修理")  # 看板阶段
                ok3, info3 = repair.auto_repair(win, TASK_MODE, prefix="修罗")
                log(f"[修罗][修理] {info3}", "SYS" if ok3 else "WARN")
        # 2~4. 寻路 / 对话开打 / 战斗：由任务跟踪统一驱动
        #     （寻路点击绿字自动进行，对话开打走附加对话处理，
        #      战斗由战斗监控线程自动操作、跟踪中自动跳过）；
        #     领取校验帧传入后首轮跳过截图+OCR 立即点击绿字
        #     （修理行程后旧帧已过期——重新截帧识别）
        if manual_round:
            # 无任务追踪：手动寻路 → 点任务标记 → 看打/直接进战斗 → 等战斗结束。
            # 位置 hint：领取后人物必在灵兽村领取点（巫医也在灵兽村）；自动修理
            # 轮次可能把人物带到洛阳城，不给 hint（导航自行读位置，路线才正确）
            ok, info = _manual_nav_round(
                win, manual_dest,
                pos_hint=(LINGSHOUCUN, CLAIM_COORD[0], CLAIM_COORD[1])
                if not repair_round else None)
        else:
            ok, info = _follow_to_done(
                win, first_items=None if repair_round else claim_items)
        completed_via_failure = False
        if not ok and manual_round:
            # 手动寻路失败（解析/寻路/找不到标记）：回灵兽村取消任务重领
            # （用户 2026-11-20 第 7 条；无追踪不能用战斗失败恢复的
            # has_task 前置，_manual_recover 内用 assume_task 取消）。
            # 恢复失败置 pending，下一轮开头先重试（防每轮 15s 领取空转）
            debug_overlay.set_phase("手动寻路失败恢复")
            rok, rinfo = _manual_recover(win, check_team)
            _manual_recovery_pending = not rok
            log(f"[修罗][手动] {rinfo}", "SYS" if rok else "WARN")
            time.sleep(cycle_interval)
            continue
        if not ok:
            failed_by_battle = _battle_failed_reason is not None
            if not failed_by_battle:
                # 兜底（用户 2026-11-14 疑问）：非战斗失败返回（如跟踪
                # 300s 超时）时若人在轮回司，说明战败但战斗结束信号未采到
                # /判定漏检——同样按战斗失败恢复，避免下一轮对着同一任务
                # 从轮回司继续跟踪、反复打同一任务
                img = win.capture(force_activate=False)
                pos = game_map.read_map_position(win, img=img) \
                    if img is not None else None
                if team.is_in_lunhuisi(pos):
                    _battle_failed_reason = "dead"
                    log("[修罗] 跟踪失败且人在轮回司，按战斗失败处理", "WARN")
                    failed_by_battle = True
            if failed_by_battle:
                # 任务战斗失败（用户 2026-11-14）：队长回灵兽村取消任务
                # （确认弹窗点「是」，2026-11-15）→ 从「是」起 6s 重新
                # 领取（人数不足走检查暂离/补人流程）；非队长转保持
                # 模式并自动归队（队员不能取消/领取任务）
                _battle_failed_reason = None
                debug_overlay.set_phase("战斗失败恢复")  # 看板阶段
                status, rinfo = _recover_battle_failure(win, check_team)
                if status == "completed":
                    # 任务已消失（战斗胜利后死亡等）：返程已在恢复流程内
                    # 完成，直接按本轮完成收尾
                    log(f"[修罗] {rinfo}", "SYS")
                    completed_via_failure = True
                elif status == "canceled":
                    # 恢复流程内已从确认弹窗「是」起等满
                    # CANCEL_RE_CLAIM_DELAY(6s)，这里不再追加间隔，
                    # 下一轮直接领任务
                    log(f"[修罗] {rinfo}", "SYS")
                    continue
                else:
                    log(f"[修罗] {rinfo}", "WARN")
                    time.sleep(cycle_interval)
                    continue
            else:
                log(f"[修罗] {info}", "WARN")
                time.sleep(cycle_interval)
                continue
        if not completed_via_failure:
            # 5a. 返程前复查：follow 消失确认只做 1 轮（见 _follow_to_done），
            #    全区域 has_task 兜住单轮误判——任务仍在则跳过返程继续跟踪
            #    （下一轮续跑自愈），不得与单轮确认同时放宽
            if _task_still_tracked_before_return(win):
                _task_gone_last_round = False  # 恢复跟踪：下一轮 has_task 续跑
                log("[修罗] 返程前复查任务仍在追踪，跳过返程继续跟踪", "WARN")
                time.sleep(cycle_interval)
                continue
            _task_gone_last_round = True  # 任务消失已确认：下一轮跳过 has_task 检查
            # 5. 返程：仅「看打！」进入的战斗结束后才返程（背包任务储物格
            #    右键修罗回城符回灵兽村），其他方式进入的战斗不自动返程
            if _fight_via_kanda:
                debug_overlay.set_phase("返程")  # 看板阶段
                ok, info = _return_to_npc(win)
                if not ok:
                    log(f"[修罗] {info}", "WARN")
                    time.sleep(cycle_interval)
                    continue
                _returned_last_round = True  # 下一轮领取：位置失败等加载（见 _walk_to_claim_spot）
        done += 1
        app_utils.task_progress_add(win, TASK_MODE, done)
        total = max_rounds if max_rounds > 0 else "∞"
        debug_overlay.set_progress(f"{done}/{total}")
        debug_overlay.record_round()  # 统计页：完成轮次计数
        log(f"[修罗] 本轮修罗任务完成（{done}/{total}）", "SYS")
        if 0 < max_rounds <= done:
            return f"已完成 {done} 次修罗任务，达到次数上限 {max_rounds}"
        # 自动关机优雅停止：定时到点且本轮战斗/返程走完后正常退出
        # （主进程等待上限 10 分钟，超时仍强杀；见 docs/adr/0002）
        if app_utils.graceful_stop_requested():
            log("[修罗] 收到自动关机请求，本轮返程完成后停止任务", "SYS")
            return "收到自动关机请求，本轮返程完成后停止任务"
        # 成功路径不加轮次间隔：返程流程结尾已有 5s 位置识别等待，
        # 游戏状态已稳定，下一轮直接读位置领取即可（间隔仅保留在
        # 失败重试路径，防快速失败模式紧循环空转）
