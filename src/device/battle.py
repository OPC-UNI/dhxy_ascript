"""战斗自动化：按场次调度战斗操作与自动战斗，处理巫医对话框。

战斗状态检测（模板匹配多信号判定，不用 OCR，防止非战斗画面误报）：
- 操作条按钮（法术/防御/自动）：战斗专属 UI，误报率最低（非战斗实测 ≤0.39，
  真实按钮 1.0，阈值 0.85）
- round_banner.png：回合横幅「回合」文字区（第X回合任意回合均匹配，
  非战斗实测 ≤0.45，真实横幅 0.99，阈值 0.8），覆盖操作条隐藏的回合间隙
- battle_first.png 即「第1回合」横幅，与 battle_other.png（「第2回合」横幅）
  双模板比分数判断是否第 1 回合（两横幅仅数字不同，会互相弱匹配）

战斗状态判定统一在本模块实现，其他模块（玄枢轶闻等）复用 is_in_battle。

场次调度（不在战斗 → 进入战斗 → 战斗结束算一场战斗，回合变化不算；
进入与结束均连续两次轮询确认，防战斗开场抖动与回合间隙误判）：
1. 第 1 场战斗：进场若已处于自动战斗先取消自动（双模板比分数判定），
   按配置执行人物/召唤兽操作（第 1 回合），操作完成后立即点击自动
   （一轮就结束的战斗也挂上自动）；战斗结束时仍未挂上的，下一场
   进场补点一次自动
2. 其余场次：进场探测自动面板——「取消」/「自动」两个绿字链接任一
   在场 = 自动战斗中，两个都没命中 = 未在自动战斗（面板可被拖动到
   任意位置，全帧定位带形状校验）。未在自动战斗时按战斗设置重新
   执行人物/召唤兽操作并点自动（与第 1 场同流程；点击自动会把自动
   战斗剩余回合数刷新回上限——游戏自动约 25 回合，耗尽后自动结束
   转手动，2026-11-29 实机 12→24）。已在自动战斗时不重做操作，交由
   游戏自动方案执行（方案由第 1 场手动操作写入，面板「首回合/后续
   回合」可见）；每 5 场例行（第 6/11/16… 场）点一次自动刷新剩余
   回合——与本场「未自动」判定重叠时只走重做路径，不叠加例行点击
   （2026-11-30 用户规则）
3. 组号队员：每 5 场同步一次（队员 pass 需逐个切 Tab，频率不提高；
   队长侧先行例行点自动，再切队员）
4. 每场战斗结束后检查血蓝条回满（战斗中不检查）
5. 巫医对话框：文案含 WUYI_DIALOG_TEXTS 中任一（修罗「我是超级巫医…」、
   五倍「召唤兽和坐骑都是上天赐给我们的好朋友…」）时点击绿色选项
   「全部医治和修复」；战后立即检查，非战斗时周期性检查

人物/召唤兽操作（第 1 回合）：
- 攻击：直接点击攻击按钮位置
- 防御：识别 fangyu 模板并点击
- 技能C-R：识别 fashu 模板点击打开技能选择面板 → 点击对应技能
  → 鼠标移动到攻击按钮位置再点击一次
- 无 / 捕捉 / 逃跑：不操作（捕捉与逃跑暂无按钮模板，仅日志提示），
  等待倒计时自动结束本阶段

技能网格规律（用户实测 5 个锚点）：面板 3 列 × 5 行，
「技能C-R」= 第 C 列、第 R 行：
    x = 512 + 150 * (C - 1)   （锚点 512 / 662 / 815）
    y = 300 + 30 * (R - 1)    （锚点 300 / 420）
召唤兽技能坐标已按首尾锚点标定（见 BEAST_SKILL_POS，用户实测）。
"""
import re
import time

import cv2
import numpy as np
from PIL import Image
from ascript.windows.window.Window import WindowCaptureFormat

from ..core.app_utils import (log, human_click, human_move, move_away,
                        current_task_mode, UserAbort, session_abort_reason,
                        fixed_pos_get, fixed_pos_set, fixed_pos_clear)
from . import map as game_map
from . import status_bars  # 血蓝条检测回满（每场战斗结束后调用）
from . import task_tracker  # 对话框区域与绿色选项定位（巫医对话框）
from ..core import debug_overlay  # 调试信息悬浮层（战斗场次更新）
from . import team  # 队伍身份（抢盒子的队长规则）
from ..core.settings import (BATTLE_ONLY_MODE, load_xiuluo_hezi, load_wubei_hezi,
                             load_battle_only_hezi, load_battle_only_fuben_agree,
                             load_auto_famen, load_auto_refill)
from . import tab_group  # 组号模式（一窗口多 Tab）：pass 抑制标志与队员自动 pass
from . import dialog_common  # 对话框模板门控（高性能下未命中跳过对话区 OCR）

# ---- 战斗 UI 坐标与模板（窗口相对坐标，用户实测） ----
ATTACK_POS = (366, 415)        # 攻击按钮位置；技能选择后也在此位置再点一次
SKILL_GRID_ORIGIN = (512, 300)  # 人物技能网格原点（技能1-1 位置）
SKILL_GRID_STEP = (150, 30)     # 列/行间隔（3 列 × 5 行）
FASHU_ICON = "fashu.png"       # 法术按钮模板（用户提供 15.png）
FANGYU_ICON = "fangyu.png"     # 防御按钮模板（用户提供 16.png）
AUTO_ICON = "auto.png"         # 自动按钮模板（用户提供 17.png）
AUTO2_ICON = "auto2.png"       # 自动按钮变体模板（用户 2026-11-01 提供：
                               # 自动态有另一种渲染形态，任一命中即视为「自动」）
AUTO_CANCEL_ICON = "auto_cancel.png"    # 取消自动按钮模板（用户提供 18.png）
AUTO_RESUME_ICON = "auto_resume.png"    # 恢复自动按钮模板（用户提供 19.png）
BATTLE_FIRST_ICON = "battle_first.png"  # 「第1回合」横幅模板（第 1 回合判定，见 is_round_1）
BATTLE_OTHER_ICON = "battle_other.png"  # 「第2回合」横幅模板（与第1回合双模板比分数）
ROUND_BANNER_ICON = "round_banner.png"  # 回合横幅「回合」文字区（任意回合均匹配）
ROUND_BANNER_THRESHOLD = 0.8   # 横幅文字匹配阈值（非战斗画面实测最高 0.45，真实横幅 0.99）
BAR_BUTTON_THRESHOLD = 0.85    # 操作条按钮匹配阈值（非战斗画面实测最高 0.39，真实按钮 1.0）

# ---- 右侧动作栏阶段（8 按钮=人物 / 4 按钮=召唤兽，用户 2026-11-27 规则，
# 通用战斗同样适用 2026-11-28）：人物动作提交后只等 4 按钮栏出现再做
# 召唤兽操作，仍是人物阶段时不误点召唤兽按钮 ----
BATTLE_BAR_CHAR_ICON = "battle_bar_char.png"    # 8 按钮 = 人物操作阶段
BATTLE_BAR_BEAST_ICON = "battle_bar_beast.png"  # 4 按钮 = 召唤兽操作阶段
BATTLE_BAR_REGION = (1250, 300, 1378, 580)      # 右侧竖栏（随布局上下漂移）
BATTLE_BAR_THRESHOLD = 0.9

# ---- 任务专属战斗计划（捕捉类环，用户 2026-11-27 实机） ----
# 300环「贵人相助」捕捉环的遭遇战不能按常规战斗动作打（攻击会打死要
# 捕捉的宝宝）：任务侧在环开始时 set_battle_plan(kind="capture")，战斗
# 线程进场确认后改走本计划——第 1 回合人物点「捕捉」并点选宝宝、召唤兽
# 「防御」；第 2 回合人物「逃跑」+ 召唤兽「防御」（用户 2026-11-27 规则：
# 逃跑选完仍须给召唤兽选防御，否则空等 30s 倒计时）；计划在环结束
# （任务追踪文案变化）时清除。
ZHUOBO_ICON = "battle_zhuobo.png"  # 「捕捉」按钮模板（右列操作条，实机帧裁剪 57x21）
TAOPAO_ICON = "battle_taopao.png"  # 「逃跑」按钮模板（右列操作条，实机帧裁剪 57x21）
CAPTURE_TARGET_NAMES = ("猴宝宝", "蟾宫兔宝宝", "赭炎宝宝")  # 可捕捉宝宝（任意一只）
CAPTURE_TARGET_BAND = (120, 200, 760, 720)  # 战斗左半场怪物名字标签 OCR 区
CAPTURE_TARGET_DY = 35         # 名字标签中心 → 怪物身体中心纵向偏移（像素；
                               # 实机帧标定：猴宝宝标签中心 y≈462、身体中心 y≈420）
CAPTURE_TARGET_DELAY = 0.3     # 点「捕捉」后等目标选择态渲染（秒）
CAPTURE_MAX_ROUNDS = 4         # 计划战斗最多处理回合数（防失控）
_battle_plan = None  # 任务注入的专属战斗计划（见 set_battle_plan）

# 召唤兽技能坐标（用户实测标定）：技能1~技能6 在技能面板中的
# 窗口相对坐标——首尾实测 技能1 (588,300)、技能5 (588,410)，前 5 个
# 平均分布（4 段，步进 27.5px）；技能6 按同一步进外推（437.5→438），
# 保留最多 6 个技能的选项位
BEAST_SKILL_POS = {
    f"技能{i + 1}": (588, int(300 + 27.5 * i + 0.5)) for i in range(6)
}

# ---- 自动使用法门（开关见通用设置；坐标用户标定） ----
FAMEN_CLICK_POS = (1319, 711)  # 法门点击坐标（窗口相对坐标，用户标定）
_famen_missing_logged = False  # 坐标未标定时仅记录一次（防御性保留，避免刷日志）

# ---- 时序参数（秒） ----
WATCH_POLL_INTERVAL = 0.5   # 战斗监控轮询间隔（单帧判定 + 快速匹配后 0.5s 无压力，
                            # 进场确认 2 次轮询 ≈ 0.5~1s，比原先 1~2s 更快）
BAR_POLL_INTERVAL = 0.5     # 操作条出现/消失轮询间隔
ROUND_BAR_TIMEOUT = 60      # 等待新回合操作条出现（含回合动画时间）
MEMBER_BAR_TIMEOUT = 40     # 组号队员 Tab 等操作条（取消自动后当前回合
                            # 手动条随即出现，最坏跨一个回合间隙；比队长
                            # 60s 短——队员 pass 有时长预算，超时放弃由
                            # 下场例行 pass 兜底）
PHASE_SWITCH_DELAY = 2.0    # 点击操作后操作条关闭、召唤兽条出现
BEAST_BAR_TIMEOUT = 10      # 等待召唤兽操作条出现
IDLE_COUNTDOWN_WAIT = 40    # 无操作时等待游戏倒计时结束（游戏约 30 秒）
BAR_GONE_TIMEOUT = 10       # 操作后等待操作条关闭
SKILL_PANEL_DELAY = 1.0     # 点击法术后等待技能选择面板打开
SKILL_CONFIRM_DELAY = 0.5   # 点击技能后等待面板收起
AUTO_CANCEL_SETTLE = 1.5    # 点击取消自动后等待自动按钮出现的超时上限（快恢复即继续）

# ---- 场次调度（进入战斗 = 一场战斗开始，回合变化不算） ----
AUTO_REASSERT_EVERY = 5      # 每 5 场例行节奏（2026-11-30 用户规则）：队长第
                             # 6/11/16… 场点一次自动刷新剩余回合（本场探测到
                             # 未自动时优先重做操作、不叠加例行点击）；组号队员
                             # 同步也按此节奏（队员 pass 要逐个切 Tab，频率不宜
                             # 过高）。见 _subsequent_battle_entry
AUTO_STATE_PROBE_TIMEOUT = 3.0     # 进场自动面板探测窗口（秒，最多 3 轮未命中）
AUTO_STATE_PROBE_MISS_POLLS = 3    # 连续多少轮两个绿字链接都没命中 → 未在自动战斗
                                   # （面板短暂闪烁不误判；未自动时手动操作条会等
                                   # 30s 倒计时，1.5s 内确认仍能赶上第 1 回合）
AUTO_ASSERT_TIMEOUT = 35     # 自动状态未判定时兜底点自动，等待自动按钮出现的超时（覆盖一整回合操作条）
BATTLE_CONFIRM_POLLS = 2     # 战斗进入的连续轮询确认次数（防开场抖动）
BATTLE_END_CONFIRM_POLLS = 4  # 战斗结束的连续轮询确认次数（0.5s×4=2s 窗口，
                              # 与原先 1s×2 相同，防回合间隙误判结束）
BATTLE_END_POS_POLLS = 2     # 坐标快速结束确认次数（0.5s×2，见 _end_poll_advance）：
                             # 战斗实际结束后场景（地图坐标）先于战斗 UI 模板恢复，
                             # 坐标可读即战斗实质结束（2026-11-06 实测坐标恢复后
                             # 模板路径仍要 4 轮询约 2~3s 才确认结束）；连续 2 轮询
                             # 可读防战斗画面 OCR 噪声
BATTLE_END_POS_AFTER = 10.0  # 进场多久后才启用坐标快速结束信号（秒）：战斗开场
                             # 过渡帧可能「战斗 UI 已现、场景坐标仍可读」，提前启用
                             # 会把开场误判成结束；实测战斗均 ≥30s，秒杀级短战斗
                             # 走原模板路径
BATTLE_END_ABSENT_CAP = 8.0  # 模板路径「无战斗 UI」硬上限（秒，2026-12-30 新增）：
                             # 模板凑满确认轮数后还要过坐标否决——地图坐标不可读
                             # （战斗场景仍在=未结束）时，无 UI 须持续满该上限才允许
                             # 确认结束。2026-12-30 15:56 五指山捕捉环实机：点选宝宝
                             # 后人物阶段→召唤兽阶段切换出现约 4s「战斗 UI 全隐藏」
                             # 过渡帧（回合横幅/右侧动作栏/自动按钮全不在，战斗场景
                             # 仍在），旧模板确认 2s 窗口判了战斗结束——捕捉计划提前
                             # 退出（未给召唤兽点防御）、第 3 场整场捕捉失败。上限
                             # 8s 覆盖该过渡并兜底坐标 OCR 失效（场景恢复后坐标可读
                             # 即按原窗口确认，不增加真实结束的时延）

# ---- 自动按钮高性能缓存（位置固定：操作条在窗口底部，按钮布局不变） ----
AUTO_POS_CACHE_KEY = "battle_auto"  # 固定位置缓存键（识别成功后 fixed_pos_set）
AUTO_CACHE_ROI_MARGIN = (80, 50)    # 缓存位置附近小 ROI（按钮 + ≥50px 余量）
AUTO_CACHE_MISS_CLEAR = 6           # 缓存路径连续未命中 N 次（×0.5s）做一次全带复查
AUTO_STATE_THRESHOLD = 0.8          # 按钮态判定阈值（与 match_frame_np 默认一致）
AUTO_ON_THRESHOLD = 0.9             # 自动中判定阈值（2026-11-23 用户实机规则）：
                                    # 取消自动/自动按钮两个模板任一达到 0.9
                                    # 即视为自动中——新客户端自动面板与操作条
                                    # 自动按钮同时在场（取消自动 0.883、自动
                                    # 1.000），旧「取消分数须高于自动分数」
                                    # 比较恒不成立，队员配置动作因此从未执行

# ---- 自动面板「取消」绿字链接（掩码匹配，2026-11-28 实机） ----
# 面板为半透明深底，后景随战斗场景变化：灰模板匹配分数实测 0.687/
# 0.845/0.883 漂移，0.85 点击门时中时不中——捕捉环 21:04:56 取消自动
# 0.845 差 0.005 未点击，自动战斗抢走捕捉操作。改按绿字掩码覆盖率
# 判定（map.match_green_link_np：只看亮绿文字形状，背景不参与）：
# 实机帧「取消」链接覆盖率 1.000，异体「自动」链接交叉 ≤0.61。
AUTO_LINK_THRESHOLD = 0.8   # 取消链接覆盖率判定阈值（1.000 vs ≤0.61 余量充分）
AUTO_LINK_SUSPICIOUS = 0.7  # 弱匹配告警下限（未达判定但疑似面板在场时提示）
AUTO_PANEL_BAND = (0, 660, 360, 831)  # 自动面板首选搜索条带（1378x831 布局：
                                      # 取消 @ (76,780)、自动 @ (153,777)，
                                      # 上下/右侧均留 ≥50px 余量）。面板可被
                                      # 拖动到任意位置（2026-11-29 用户提示）：
                                      # 本带只作首选，_cancel_auto_frame 依次
                                      # 兜底底部操作条带与全帧。
                                      # 2026-12-03 天下无贼（采药丛林图）实机：
                                      # 条带 y660-831 同时覆盖世界场景，亮绿
                                      # 植被在纯覆盖率下同样给 1.000，反复点
                                      # 击战场 (192,670)/(200,670)——条带/全帧
                                      # 定位一律须走形状校验版匹配，纯覆盖率
                                      # 只在确定面板在场的帧上可用

# ---- 战斗 UI 搜索条带（快速匹配用，窗口相对坐标，实测 1378x831 布局） ----
BANNER_BAND = (0, 40, 400, 240)  # 回合横幅带（第1/第2回合横幅实测 x34-121 y88-116）
BAR_BAND_HEIGHT = 190            # 操作条按钮带高度（按钮实测 y≈677，取底部 190px）
FULL_CHECK_INTERVAL = 3.0        # 带区全未命中时全帧兜底复查的最小间隔（秒）——
                                 # 非战斗画面带区每轮询都全未命中，全帧兜底若不限频，
                                 # 空闲轮询反而比旧实现更慢；限频后布局漂移 3 秒内
                                 # 仍能被兜底发现

# ---- 巫医对话框（召唤兽医治） ----
# 对话框文案（游戏内原文，任一出现则处理；不同任务场景文案不同，选项相同）
WUYI_DIALOG_TEXTS = (
    "我是超级巫医，可以帮你医治召唤兽",
    "召唤兽和坐骑都是上天赐给我们的好朋友，要好好对待它们，会保佑你的。",
)
WUYI_OPTION_TEXT = "全部医治和修复"                    # 对话框绿色选项（游戏内原文，精确子串匹配）
# 最近一次巫医选项点击位置与时间（组号模式队员 pass 高性能直点复用：
# 同一客户端同一对话框布局，队员选项位置与队长一致——新鲜期内
# 切到队员直接点同一坐标，省截图+OCR；见 tab_group._wuyi_click_direct。
# 同时是任务侧轮询的点击信号（xiuluo/wubei 以 last_wuyi_option_at
# 是否晚于 NPC 点击判定战斗线程已处理），任意弹窗点击都更新。
last_wuyi_option_pos = None
last_wuyi_option_at = 0.0
# 按弹窗分键的选项位置缓存（2026-11-05 五倍复用修罗坐标教训）：
# 键 = (任务模式, 命中文案)。不同任务/不同弹窗的巫医对话框选项位置
# 不同——修罗 NPC 面板 (534,408)、召唤兽受伤弹窗 (650,420)、五倍
# 弹窗又不同；单全局缓存会把上一任务的坐标复用到下一任务
# （14:01:35 五倍直点修罗缓存 (534,410) 实测），分键后各自独立学习。
# 绿字条带校验仍保留：同键弹窗布局漂移/误命中会被校验拦截
_wuyi_pos_by_key = {}   # (mode, text) -> (x, y)


def _wuyi_cache_key(text):
    """巫医选项缓存键：任务模式 + 命中文案（验证模式无任务模式）。"""
    try:
        mode = current_task_mode()
    except Exception:
        mode = None
    return (mode, text)


def _wuyi_cached_pt(img_np, text=None):
    """缓存选项位置的绿字校验：通过返回缓存点，否则 None（走识别流程）。

    text：当前对话框命中的文案（缓存键组成，见 _wuyi_cache_key）；
    缓存点周围 ±40x±10 条带内须存在亮绿文字（选项绿字/下划线，
    G≥150）才直点——不通过时走完整识别（识别成功后
    record_wuyi_option_pos 刷新本弹窗的缓存）。
    """
    key = _wuyi_cache_key(text)
    pos = _wuyi_pos_by_key.get(key)
    if pos is None or img_np is None:
        return None
    x, y = pos
    if not (0 <= x < img_np.shape[1] and 0 <= y < img_np.shape[0]):
        return None
    l, t = max(0, x - 40), max(0, y - 10)
    r, b = min(img_np.shape[1], x + 40), min(img_np.shape[0], y + 10)
    if task_tracker.green_ratio(img_np, (l, t, r, b),
                                min_g=task_tracker.GREEN_BRIGHT_MIN) \
            >= WUYI_CACHE_GREEN_RATIO:
        return (x, y)
    return None
WUYI_CHECK_INTERVAL = 2.0    # 战斗结束后高发窗口内的巫医对话框检查间隔（秒）。
                             # 实测 5s 节奏弹窗最多等 5s 才被点击，人物寻路走远后
                             # 对话框关闭、点击失效；2s 下最坏延迟 ~2s——该节奏
                             # 仅在高发窗口内保持（性能 2026-10-27：行走中差分门
                             # 因世界移动失效，2s 恒检 OCR 白烧 ~0.3 核）
WUYI_POST_BATTLE_WINDOW = 15.0   # 战斗结束后巫医弹窗高发窗口（召唤兽受伤弹窗在
                                 # 战斗结束时弹出；窗口内保持 2s 节奏）
WUYI_EXPECT_WINDOW = 15.0        # 主流程点击巫医 NPC 后的高频检查窗口（秒）：
                                 # 覆盖流程 8s 等待上限 + 对话框处理余量；窗口内
                                 # 战斗线程用 2s 节奏（10s 空闲节奏会错过 8s 等待，
                                 # 2026-10-29 日志 10:58 兜底触发+重复点击教训）
WUYI_IDLE_CHECK_INTERVAL = 10.0  # 高发窗口/预期窗口之外的安全兜底节奏：仅剩
                                 # 巫医 NPC 对话未被预期窗口覆盖的兜底（人物静止、
                                 # 对话框不随移动关闭，10s 内处理）
# 非队长保持模式（五倍/修罗 _keep_alive 置位）：队伍共享的巫医对话框
# 由队长点 NPC 触发，本进程不设 wuyi_expected_at——10s 空闲节奏会
# 在队长走远关闭对话框后才赶到、点击失效（2026-10-30 实测）；置位后
# 空闲节奏提升到 2s。非队长人物静止，对话框区域差分门有效（行走中
# 差分门失效烧 OCR 的 10s 校准不适用于站立场景），成本可控。
wuyi_fast_idle = False
WUYI_RETRY_COOLDOWN = 15.0   # 点击选项后的冷却期（对话框未关闭时防重复点击）
WUYI_DIFF_THRESHOLD = 2.0    # 对话框区域平均像素差阈值：低于则跳过 OCR（区域无变化）
WUYI_CACHE_GREEN_RATIO = 0.02  # 缓存直点的绿字校验：条带内亮绿像素占比下限
                               # （选项文字占条带 6~25%，阈值留量；场景植被
                               # 亮绿在无对话框时不参与——校验仅在文案命中后）

# ---- 修理装备对话框（洛阳城；文案/选项规格由 repair 模块提供） ----
# 修理弹窗由任务侧点击修理 NPC 触发（队伍共享：队长触发后各窗口各自点
# 选项）。任务侧点击 NPC 前置 repair_expected_at，战斗线程在预期窗口内
# 2s 节奏检查并点选项；点击成功记录 last_repair_option_at 供任务侧轮询
# （内存读，零截图零 OCR——与巫医同一套信号机制）。
# 仅战斗等无任务流程的窗口不设预期窗口（用户 2026-12-01 规则）：靠下
# 方洛阳城兜底——位置缓存（归队轮询顺带写入，零额外 OCR）确认在洛阳城
# 时按 2s 节奏检查修理弹窗，抢在队长离开前点掉选项。
repair_expected_at = 0.0     # 主流程点击修理 NPC 的时刻（任务侧设置、战斗线程读取）
last_repair_option_pos = None  # 最近一次修理选项点击位置（组号队员 pass 直点复用）
last_repair_option_at = 0.0    # 最近一次修理选项点击时间（任务侧轮询信号）
last_repair_option_label = None  # 最近一次点击的选项文案（两套弹窗选项唯一：
                                 # 「确认修理」/「算了，还是看看」；队员各账号装备
                                 # 状态不同，弹窗可能不同——变体不同则按本弹窗
                                 # 映射识别，不直点队长坐标）
# 按（任务模式, 选项文案）分键的选项位置缓存：两套修理弹窗选项位置不同；
# 同一弹窗拆多个文案片段时仍共享同一份位置缓存。绿字条带校验同巫医缓存。
_repair_pos_by_key = {}
REPAIR_EXPECT_WINDOW = 15.0   # 点击修理 NPC 后的高频检查窗口（秒）：
                              # 覆盖任务侧 12s 等待上限 + 对话框渲染余量
REPAIR_CHECK_INTERVAL = 2.0   # 预期窗口内的检查节奏（秒）
REPAIR_CLICK_COOLDOWN = 5.0   # 点击选项后的冷却期（对话框未关闭时防重复点击）
_repair_option_missing_warned = False  # 选项未识别告警去重（对话框消失后复位）

# ---- 洛阳城修理弹窗兜底（2026-12-01 用户规则：修理装备只可能发生在洛阳城） ----
# 位置缓存由非战斗归队轮询（team.maybe_rejoin 每 3s 读一次坐标）顺带
# 写入，零额外截图（与条带识别复用同帧）；城市内不刷战斗，缓存超龄
# 按「未知」处理。仅战斗窗口关闭自动归队时无人读位置，兜底不生效
# （预期窗口路径不受影响）。
LUOYANG_MAP = "洛阳城"      # 与 repair.LUOYANG 保持一致（tests 交叉校验）
MAP_POS_FRESH = 8.0         # 位置缓存保鲜期（归队轮询 3s 的约 2.5 倍）
_last_map_name = None       # 最近一次读到的地图名（note_map_position 写入）
_last_map_at = 0.0


def note_map_position(pos):
    """记录最近一次读到的地图位置（read_map_position 结果，None 忽略）。"""
    global _last_map_name, _last_map_at
    if pos:
        _last_map_name = str(pos[0])
        _last_map_at = time.time()


def in_luoyang_recent(max_age=MAP_POS_FRESH):
    """最近读取的地图位置是否在洛阳城（缓存超龄/未读过按否处理）。"""
    return (_last_map_name == LUOYANG_MAP
            and time.time() - _last_map_at <= max_age)

# ---- 巫医空闲 OCR 自适应降级（2026-11-04 实测） ----
# 差分门校准假设被实测推翻：非队长站立场景 2s 间隔噪声差分 2.5~66
# 全部超过 WUYI_DIFF_THRESHOLD（其他玩家走动/飘字/场景动画），门恒
# 击穿；区域 OCR 实测均值 553ms/次（1053ms 极端）——2s 节奏下空闲
# OCR 是任务进程非战斗 CPU 的第一大头。差分幅值与绿字像素占比均无法
# 区分噪声与对话框（植被亮绿 0.25%+ 与选项文字同量级），可靠手段只有
# 限频降级（最坏弹窗延迟 4s+OCR ≈ 4.6s < 队长流程 8s 弹窗窗口；
# 5s 教训：弹窗等久人物走远即关闭，不得再放宽）。
# 进入降级两条路（用户 2026-11-04 确认）：
# 1. 点击「全部医治和修复」成功 → 立即降级——刚治疗完，下次巫医弹窗
#    只可能来自下一场战斗结束（战后窗口 2s 不受降级影响）或数轮后的
#    队长巫医轮次（降级态兜底节奏覆盖）；点击后 15s 冷却内本就不检查，
#    旧「恢复快节奏→4 次空检再降级」的快速期被冷却完全覆盖、纯属浪费
# 2. 启动后从未点过巫医的空转期 → 空闲检查连续 N 次 OCR 未命中文案
#    → 降级（覆盖第一次弹窗到来前的长空闲）
# 窗口期检查（战后高发/主流程预期窗口）与已知对话框重试不受降级影响。
WUYI_DEGRADE_STREAK = 4      # 空闲 OCR 连续无文案次数门槛 → 进入降级
WUYI_DEGRADE_RECHECK = 4.0   # 降级态 OCR 兜底重查间隔（秒）

# ---- 修罗/五倍盒子（福源广泽盒：出现时点「我需要」） ----
XIULUO_HEZI_ICON = "xiuluohezi.png"                 # 盒子面板（用户提供 5.png 素材）
XIULUO_HEZI_WOXUYAO_ICON = "xiuluohezi_woxuyao.png"  # 「我需要」按钮（用户提供 6.png 素材）
XIULUO_HEZI_WOXUYAO_THRESHOLD = 0.92  # 按钮匹配阈值（用户要求 ≥0.92，小按钮防误点）
XIULUO_HEZI_CHECK_INTERVAL = 5.0   # 非战斗时检查节奏（与巫医检查同档）
XIULUO_HEZI_RETRY_COOLDOWN = 15.0  # 点击后的冷却期（盒子未消失防重复点击）

# ---- 副本准备对话框（仅战斗「副本自动同意」开关：准备窗出现点「同意」） ----
# 2026-12-31 用户提供 1378x831 实机截图标定：对话框居中，左侧竖排
# 「准备」标题牌（锚点）+ 底部「同意」「拒绝」按钮（倒计时约 20 秒）。
# 标题牌模板只裁牌面内部（27x101，x292-318 y270-370），不含面板外场景
# 像素（换任意背景仍 1.0）；参考帧 1.0 / 同图其余区域最高 0.40；按钮
# 模板取可点击态（绿框，孤竹城截图）真帧 1.0 / 非目标帧最高 0.25，与
# 已确认置灰态（灰框，雁塔截图）灰度互匹配仍 0.999；同意/拒绝互匹配
# 0.784（双模板防误判）。点击前再校验按钮绿框色（可点击态）——已确认后
# 弹窗停留时按钮置灰，不重复点击（G-R>10 绿像占比：可点 0.29 / 置灰 0）。
FUBEN_READY_TITLE_ICON = "fuben_ready_title.png"    # 竖排「准备」标题牌内部
FUBEN_READY_AGREE_ICON = "fuben_ready_agree.png"    # 「同意」按钮（可点绿框态）
FUBEN_READY_REFUSE_ICON = "fuben_ready_refuse.png"  # 「拒绝」按钮（可点绿框态）
FUBEN_READY_TITLE_BAND = (230, 150, 395, 500)  # 标题牌条带（两张实机
                                               # 截图牌面中心 y320 / y302——
                                               # 对话框高度随说明文字行数变化、
                                               # 垂直居中，上下留 ≥100px 余量）
FUBEN_READY_TITLE_THRESHOLD = 0.8       # 真帧 1.0 / 非目标区域最高 0.40
FUBEN_READY_BUTTON_BAND = (430, 420, 950, 760)  # 底部按钮行条带（实测双
                                                # 按钮 x549-819；中心 y596 /
                                                # y614 随对话框高度上下浮动）
FUBEN_READY_BUTTON_THRESHOLD = 0.85    # 真按钮 1.0 / 互匹配 0.784
FUBEN_READY_BUTTON_GAP = 187           # 同意中心 → 拒绝中心水平间距（实测
                                       # 同意 (590,596)、拒绝 (777,596)）
FUBEN_READY_BUTTON_HALF = (43, 16)     # 按钮绿框校验区半宽高（83x28 模板外包 2px）
FUBEN_READY_ENABLED_GREEN_RATIO = 0.08  # 可点击态绿框占比下限（实测可点
                                        # 0.286~0.338 / 置灰 0.0；悬停变黄时
                                        # 另一按钮仍绿，双按钮取或）
FUBEN_READY_CHECK_INTERVAL = 1.0       # 非战斗检查节奏（倒计时内 1~1.5s 响应）
FUBEN_READY_CLICK_COOLDOWN = 3.0       # 点击后冷却（等按钮置灰刷新；新弹窗
                                       # 在冷却内出现也仅顺延至冷却结束）
_fuben_ready_warned = False            # 「标题命中但按钮未识别」告警去重
_fuben_ready_disabled_logged = False   # 「按钮置灰跳过」日志去重

_SKILL_RE = re.compile(r"^技能(\d)-(\d)$")

# 战斗监控线程的确认状态（watch_loop 维护、任务线程读取）。
# is_in_battle 是模板匹配的单帧判定，战斗动画间隙（操作条/回合横幅
# 不显示）会返回 False；watch_loop 的进入/结束各有连续轮询确认窗口，
# 全程未误判（实测 2.5 分钟战斗 19:45:06-19:47:35 无误报），任务侧
# 判定「任务消失」等边界时复用此状态，免重复截图判定
_watch_in_battle = False
# 主流程点击巫医 NPC 的时刻（xiuluo 任务进程设置、战斗线程读取）：
# 此后 WUYI_EXPECT_WINDOW 内战斗线程用 2s 高频检查，8s 等待窗口内
# 必能捡到对话框；只读共享、时间戳自然过期，无需复位
wuyi_expected_at = 0.0

# ---- 巫医空闲 OCR 降级状态（见 WUYI_DEGRADE_* 常量说明） ----
_wuyi_noise_streak = 0   # 空闲 OCR 连续未命中文案的次数
_wuyi_degraded = False   # 降级态：空闲检查按 4s 兜底节奏 OCR
_wuyi_last_ocr = 0.0     # 上次实际执行 OCR 的时间（兜底节奏基准）


def _wuyi_ocr_gate(now, idle):
    """巫医 OCR 执行门：降级态下空闲检查按 WUYI_DEGRADE_RECHECK 限频。

    idle=False（战后高发窗口/主流程预期窗口/队长普通空闲节奏）与
    未降级时一律放行；降级态空闲检查距上次 OCR 不足兜底间隔则跳过。
    命中文案由调用方复位降级状态。纯函数便于单测。
    """
    if not _wuyi_degraded or not idle:
        return True
    return now - _wuyi_last_ocr >= WUYI_DEGRADE_RECHECK


def watch_in_battle():
    """战斗监控线程当前确认的战斗状态（线程间共享，读取几乎零成本）。"""
    return _watch_in_battle

# 暂未支持的操作（无按钮模板/坐标），仅日志提示
_UNSUPPORTED_ACTIONS = ("捕捉", "逃跑")


def _bar_band(img):
    """操作条按钮搜索条带（相对帧尺寸：底部 190px 全宽，按钮实测 y≈677）。"""
    h, w = img.shape[:2]
    return (0, max(0, h - BAR_BAND_HEIGHT), w, h)


def is_in_battle(win):
    """判断是否处于战斗中（多信号判定，防止非战斗画面误报）。

    操作条按钮（法术/防御/自动）是战斗专属 UI，出现即战斗操作阶段，
    误报率最低；回合横幅「回合」文字覆盖操作条隐藏的回合间隙。
    用 BGR 帧 + 条带限定匹配（单帧判定，模板/阈值/短路顺序不变）。
    组号 pass 期间返回 True：屏幕上可能是队员 Tab，队员画面的战斗
    判定不可代表队长——统一按「战斗中等待」处理，让全库所有
    「战斗中跳过」护栏在 pass 期间同样生效（走位/等待循环不会在
    队员屏幕点小地图）；pass 内部判定用 is_in_battle_frame（帧级），
    不受此影响。pass 只会在组号激活时发生，单号恒 False 直通。
    """
    if tab_group.pass_active:
        return True
    img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
    if img is None:
        return False
    return is_in_battle_frame(img)


# 全帧兜底复查的最近时间（限频，见 FULL_CHECK_INTERVAL）
_last_full_check = 0.0


def is_in_battle_frame(img):
    """在已捕获帧上判断是否战斗中（模板与阈值同 is_in_battle）。

    供轮询循环复用本帧已抓的截图（如 follow_task 内层），避免重复截窗。
    接受 BGR numpy（战斗内部路径）或 PIL 帧（其他模块复用）。
    回合横幅优先短路（2026-12-03 用户确认：战斗中横幅可稳定匹配，命中
    即确定战斗中）：只付一次小条带匹配，PIL 输入先在 PIL 上裁横幅条带
    再转换——命中时完全跳过全帧 BGR 转换与操作条 3 模板匹配（全帧
    RGB2BGR 实测 ~12 CPU ms/次，follow 与战斗监控两个线程每轮各一份）。
    横幅未命中（非战斗/回合间隙）再走操作条条带；带区全部未命中时
    全帧兜底复查——限频（非战斗画面带区每轮询都全未命中，全帧兜底若
    每轮询都跑反而比旧实现更慢），布局漂移 3 秒内仍能被发现。
    """
    global _last_full_check
    if isinstance(img, Image.Image):
        # 先在 PIL 上裁横幅条带（400x200，约为全帧 7%），命中即免全帧转换
        bl, bt, br, bb = BANNER_BAND
        banner_pil = img.crop((max(0, bl), max(0, bt),
                               min(img.width, br), min(img.height, bb)))
        banner_bgr = cv2.cvtColor(np.asarray(banner_pil), cv2.COLOR_RGB2BGR)
        if game_map.match_frame_np(banner_bgr, ROUND_BANNER_ICON,
                                   threshold=ROUND_BANNER_THRESHOLD,
                                   fallback=False) is not None:
            return True
        img = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    elif game_map.match_frame_np(img, ROUND_BANNER_ICON,
                                 threshold=ROUND_BANNER_THRESHOLD,
                                 region=BANNER_BAND, fallback=False) is not None:
        return True
    band = _bar_band(img)
    found = game_map.match_frame_multi(img, (FASHU_ICON, FANGYU_ICON, AUTO_ICON),
                                       threshold=BAR_BUTTON_THRESHOLD,
                                       regions=(band, band, band))
    for icon in (FASHU_ICON, FANGYU_ICON, AUTO_ICON):
        if found[icon] is not None:
            return True
    now = time.time()
    if now - _last_full_check < FULL_CHECK_INTERVAL:
        return False
    _last_full_check = now
    # 布局漂移兜底：带区全部未命中时全帧重跑一遍原顺序（限频）
    found2 = game_map.match_frame_multi(img, (FASHU_ICON, FANGYU_ICON, AUTO_ICON),
                                        threshold=BAR_BUTTON_THRESHOLD)
    for icon in (FASHU_ICON, FANGYU_ICON, AUTO_ICON):
        if found2[icon] is not None:
            return True
    return game_map.match_frame_np(img, ROUND_BANNER_ICON,
                                   threshold=ROUND_BANNER_THRESHOLD) is not None


def is_round_1(win):
    """判断当前是否第 1 回合（第1/第2回合横幅双模板比分数）。

    两个横幅仅回合数字不同，模板互相弱匹配（实测对方横幅 0.893 ≥
    0.8 阈值，单模板判定会误判）；比分数取高者：第1回合模板分数
    达标且更高才算第 1 回合。第 3 回合及以后两模板分数均不高于
    第1模板，不会误判。
    """
    img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
    if img is None:
        return False
    return _is_round_1_frame(img)


def _is_round_1_frame(img):
    """帧内第 1 回合判定（横幅带区比分数，带区双未命中时全帧兜底）。"""
    first_score, _ = game_map.best_match_np(img, BATTLE_FIRST_ICON, region=BANNER_BAND)
    other_score, _ = game_map.best_match_np(img, BATTLE_OTHER_ICON, region=BANNER_BAND)
    if first_score < ROUND_BANNER_THRESHOLD and other_score < ROUND_BANNER_THRESHOLD:
        first_score, _ = game_map.best_match_np(img, BATTLE_FIRST_ICON)
        other_score, _ = game_map.best_match_np(img, BATTLE_OTHER_ICON)
    return first_score >= ROUND_BANNER_THRESHOLD and first_score > other_score


def bar_phase(img):
    """右侧动作栏阶段：'char'（8 按钮=人物）/ 'beast'（4 按钮=召唤兽）/ None。

    8 按钮模板包含下面 4 个按钮，4 按钮模板在人物栏上也能命中；必须先判
    8 按钮再判 4 按钮（用户 2026-11-27 规则）。img 接受 BGR 帧或 PIL 帧
    （轮询帧复用）；条带外/模板不可用返回 None。
    """
    if isinstance(img, Image.Image):
        img = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    char_score, _ = game_map.best_match_np(img, BATTLE_BAR_CHAR_ICON,
                                           region=BATTLE_BAR_REGION)
    if char_score >= BATTLE_BAR_THRESHOLD:
        return "char"
    beast_score, _ = game_map.best_match_np(img, BATTLE_BAR_BEAST_ICON,
                                            region=BATTLE_BAR_REGION)
    if beast_score >= BATTLE_BAR_THRESHOLD:
        return "beast"
    return None


def char_skill_pos(action):
    """解析「技能C-R」为人物技能网格坐标；不合法返回 None。"""
    m = _SKILL_RE.match(action)
    if not m:
        return None
    col, row = int(m.group(1)), int(m.group(2))
    if not (1 <= col <= 3 and 1 <= row <= 5):
        return None
    return (SKILL_GRID_ORIGIN[0] + SKILL_GRID_STEP[0] * (col - 1),
            SKILL_GRID_ORIGIN[1] + SKILL_GRID_STEP[1] * (row - 1))


def _park_mouse(win):
    """将鼠标移回窗口中间，避免悬停在操作条上遮挡召唤兽操作/高亮按钮。"""
    human_move(win.rect.left + win.rect.width // 2,
               win.rect.top + win.rect.height // 2)


def _norm_text(s):
    """去标点/空白（保留中文与字母数字），选项文案精确子串匹配前规范化。

    OCR 对标点误读常见（「，」读成「；」、句号变逗号等），去标点后
    再做子串匹配可大幅降低漏配。
    """
    return re.sub(r"[^\w]", "", s)


def _frame_coords_readable(win, img):
    """帧上地图坐标是否可读（场景恢复=战斗结束的独立证据）。

    img 可为 BGR numpy（内部轮询帧）或 PIL 帧；OCR 异常按不可读处理。
    只在疑似战斗结束的帧上调用（非轮询热路径）。
    """
    try:
        if not isinstance(img, Image.Image):
            img = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        return game_map.read_map_position(win, img=img) is not None
    except Exception:
        return False


def _battle_end_veto(win, img, absent_for):
    """模板「无战斗 UI」凑满确认轮数后的坐标否决：True=否决结束结论。

    战斗场景下地图坐标不可读，场景恢复（战斗真结束）后坐标可读——
    模板路径确认前用本帧补读一次坐标：不可读即仍在战斗画面（如提交
    动作后的无 UI 过渡帧，见 BATTLE_END_ABSENT_CAP 说明），否决；
    无 UI 持续满 BATTLE_END_ABSENT_CAP 后兜底放行（防坐标 OCR 失效
    时永远判不了结束）。
    """
    if absent_for >= BATTLE_END_ABSENT_CAP:
        return False
    return not _frame_coords_readable(win, img)


def _wait_icon(win, icon, timeout, want_found=True):
    """轮询模板出现（want_found=True）或消失（False），战斗结束提前返回 False。

    单帧判定：每轮询只截一帧（BGR），战斗状态与图标匹配共用（原先
    每轮询截 2 次窗且 find_template 带激活抢前台焦点）。
    战斗结束判定连续两次轮询不在战斗（防回合间隙误判，回合变化不算战斗），
    且需过坐标否决（_battle_end_veto：战斗场景仍在时继续等，不提前放弃）。
    """
    deadline = time.time() + timeout
    out_polls = 0
    absent_since = 0.0
    while time.time() < deadline:
        img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
        if img is None:
            time.sleep(BAR_POLL_INTERVAL)
            continue
        if is_in_battle_frame(img):
            out_polls = 0
            absent_since = 0.0
        else:
            now = time.time()
            if not absent_since:
                absent_since = now
            out_polls += 1
            if out_polls >= BATTLE_CONFIRM_POLLS:
                if _battle_end_veto(win, img, now - absent_since):
                    out_polls = 0  # 仍在战斗画面（无 UI 过渡帧）：继续等
                else:
                    return False
        pt = _find_in_frame(win, img, icon)
        if (pt is not None) == want_found:
            return True
        time.sleep(BAR_POLL_INTERVAL)
    return False


def _bar_present(img):
    """底部操作条（法术按钮）是否在场：条带内匹配，不回退全帧。"""
    return game_map.match_frame_np(img, FASHU_ICON, region=_bar_band(img),
                                   fallback=False) is not None


def _read_bar_phase(win, frame=None):
    """截帧（或复用 frame）读右侧动作栏阶段，返回 (phase, frame)。

    frame 传入时直接复用（省一次截图）；截帧失败返回 (None, None)。
    """
    if frame is None:
        frame = win.capture(force_activate=False,
                            format=WindowCaptureFormat.OPENCV)
    if frame is None:
        return None, None
    return bar_phase(frame), frame


def _wait_bar_phase(win, want, timeout):
    """等右侧动作栏进入 want 阶段（'char'/'beast'），单帧轮询。

    返回 (result, img, last_phase, bar_present)：
      result='ok'       命中（img 为该帧，供随后的动作定位复用）
      result='ended'    战斗结束（连续 BATTLE_CONFIRM_POLLS 轮询不在战斗，
                        且过坐标否决——无 UI 过渡帧不算结束）
      result='timeout'  超时（last_phase/bar_present 为最后一帧状态）
    bar_present = 底部操作条法术按钮在场——阶段模板未命中时区分「条还在
    但模板不认识」（旧行为兜底）与「条已关」（无该阶段/战斗将结束）。
    """
    deadline = time.time() + timeout
    out_polls = 0
    absent_since = 0.0
    last_phase = None
    last_img = None
    last_present = False
    while time.time() < deadline:
        img = win.capture(force_activate=False,
                          format=WindowCaptureFormat.OPENCV)
        if img is None:
            time.sleep(BAR_POLL_INTERVAL)
            continue
        phase = bar_phase(img)
        last_phase, last_img = phase, img
        if phase == want:
            return "ok", img, phase, True
        # 阶段模板本身是战斗 UI：先判阶段再判结束，防 4 按钮栏在
        # is_in_battle_frame 条带覆盖不到时被误判为战斗结束
        if is_in_battle_frame(img):
            out_polls = 0
            absent_since = 0.0
        else:
            now = time.time()
            if not absent_since:
                absent_since = now
            out_polls += 1
            if out_polls >= BATTLE_CONFIRM_POLLS:
                if _battle_end_veto(win, img, now - absent_since):
                    out_polls = 0  # 仍在战斗画面（无 UI 过渡帧）：继续等
                else:
                    return "ended", None, phase, False
        last_present = _bar_present(img)
        time.sleep(BAR_POLL_INTERVAL)
    return "timeout", last_img, last_phase, last_present


def _battle_ended(win):
    """战斗结束判定：连续两次轮询不在战斗（防回合间隙误判，回合变化不算）。

    模板确认后过坐标否决（_battle_end_veto）：无 UI 过渡帧（战斗场景仍在、
    坐标不可读）不算结束——2026-12-30 捕捉环 4s 过渡帧误判结束教训。
    """
    if tab_group.pass_active:
        return False
    img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
    if img is None or is_in_battle_frame(img):
        return False
    t0 = time.time()
    time.sleep(BAR_POLL_INTERVAL)
    img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
    if img is None or is_in_battle_frame(img):
        return False
    return not _battle_end_veto(win, img, time.time() - t0)


def battle_ended(win):
    """公开的战斗结束判定（专属战斗计划处理器复用同一确认窗口）。"""
    return _battle_ended(win)


def _find_in_frame(win, frame, icon):
    """帧内查找图标中心（操作条图标走条带+兜底）；frame 为 None 时自行截帧。"""
    if frame is None:
        frame = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
        if frame is None:
            return None
    region = _bar_band(frame) if icon in (FASHU_ICON, FANGYU_ICON,
                                          AUTO_ICON, AUTO2_ICON,
                                          AUTO_CANCEL_ICON,
                                          ZHUOBO_ICON, TAOPAO_ICON) else None
    return game_map.match_frame_np(frame, icon, region=region, fallback=True)


def _click_template(win, icon):
    """查找模板并点击其位置，返回是否成功（单帧匹配，不抢焦点）。"""
    pt = _find_in_frame(win, None, icon)
    if pt is None:
        return False
    human_click(win, pt[0], pt[1])
    return True


def _click_auto_button(win, frame=None):
    """点击自动按钮（自动态有两个渲染变体 auto/auto2，任一命中即点）。

    frame：调用方已截帧（阶段判定同帧复用，省一次截图）；None 自行截帧。
    """
    for icon in (AUTO_ICON, AUTO2_ICON):
        pt = _find_in_frame(win, frame, icon)
        if pt is not None:
            human_click(win, pt[0], pt[1])
            return True
    return False


def _match_auto_band(img):
    """操作条带内匹配自动按钮（两个变体任一命中），返回中心或 None。"""
    band = _bar_band(img)
    for icon in (AUTO_ICON, AUTO2_ICON):
        pt = game_map.match_frame_np(img, icon, region=band, fallback=True)
        if pt is not None:
            return pt
    return None


def _wait_auto_button(win, timeout):
    """等待自动按钮出现（两个变体任一），返回是否出现。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
        if img is not None and _match_auto_band(img) is not None:
            return True
        time.sleep(BAR_POLL_INTERVAL)
    return False


def _actions_noop(actions):
    """配置战斗动作是否为空操作（人物与召唤兽均为「无」）。

    空操作时不取消自动战斗（用户 2026-12-26 规则：战斗动作设置为无
    就不要取消自动战斗）；与 tab_group._is_noop_actions 同口径。
    """
    if not isinstance(actions, dict):
        return False
    return actions.get("char") == "无" and actions.get("beast") == "无"


def _cancel_auto(win):
    """进入第 1 回合时若已处于自动战斗，先点击取消自动恢复手动。

    不取消的话手动操作来不及执行就被自动抢先。自动中判定按用户实机
    规则（2026-11-23）：取消自动/自动按钮两模板任一达到 0.9 即为自动
    中，且取消自动模板须达到可点击阈值才实际点击（弱匹配坐标不盲点）。
    旧「取消分数须高于自动分数」在新客户端恒不成立——自动面板「取消」
    与操作条「自动」按钮同时在场（0.883/1.000），队员配置动作因此
    从未执行（09:21:23 实机教训）。返回是否点击了取消。
    """
    img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
    if img is None:
        return False
    return _cancel_auto_frame(win, img)


def cancel_auto(win):
    """公开的取消自动（截一帧判定，返回是否点击了取消）。

    任务注入的专属战斗计划在接管前调用：上一场常规战斗挂上的自动战斗
    会跨场持续，抢在手动操作前提交人物行动——天下无贼战斗型投爆竹
    （2026-11-27 21:56 实机：21:54:59 常规战斗已点自动，21:56:39 爆竹
    战斗自动接管，右键爆竹始终不生效）。开场操作条未出现时无法判定，
    由调用方在人物操作栏出现后重试。
    """
    return _cancel_auto(win)


def cancel_auto_frame(win, img):
    """公开的帧内取消自动（复用调用方已截帧），返回是否点击了取消。"""
    return _cancel_auto_frame(win, img)


def _cancel_auto_frame(win, img):
    """帧内取消自动（见 _cancel_auto）。返回是否点击了取消。

    判定分两路（2026-11-28 重构）：
    1) 绿字掩码匹配自动面板「取消」链接（主路径）：面板半透明，后景
       随战斗场景变化，灰模板匹配分数实测 0.687~0.883 漂移，固定
       0.85 点击门时中时不中——2026-11-28 捕捉环 21:04:56 取消自动
       =0.845 差 0.005 未点击，自动战斗抢走捕捉操作。绿字掩码只看
       文字形状（背景不参与），实机帧覆盖率 1.000，异体链接
       （「自动」）交叉 ≤0.61。面板条带优先、底部条带/全帧兜底
       （面板可被拖动到任意位置，2026-11-29 用户提示）；三个区域
       一律用形状校验版匹配——不加校验时世界场景的成片亮绿（植被）
       同样给 1.000，会反复点击战场（2026-12-03 天下无贼实机）。
    2) 灰模板旧路径（异体客户端/非绿字渲染兜底）：取消自动/自动按钮
       两模板任一 ≥0.9 视为自动中，取消模板 ≥0.85 才点击（弱匹配
       坐标不盲点：手动场景操作条「自动」按钮同样在场，只凭它的
       分数给不出取消位置）。
    取消后轮询自动按钮出现代替固定等待（快恢复时立即继续，1.5s 超时
    上限与旧固定等待相同）。自动态分数取两变体（auto/auto2）较高者。
    """
    band = _bar_band(img)
    link_score, link_pt = game_map.match_green_link_shaped_np(
        img, AUTO_CANCEL_ICON, region=AUTO_PANEL_BAND)
    for region in (band, None):
        # 面板可被拖动到任意位置（2026-11-29 用户提示）：条带未命中先
        # 搜底部操作条带，再全帧兜底，固定条带不作为唯一来源。
        # 条带/全帧定位一律用形状校验版匹配——纯覆盖率对实心/成片绿色
        # 同样给 1.0：全帧曾误命中右上血条（0.992，2026-11-29），面板
        # 首选条带也覆盖世界场景，亮绿植被曾误命中 1.000 并反复点击
        # 战场（天下无贼采药丛林图 2026-12-03 @(192,670)/(200,670)）。
        # 实机真链接 outside 校验 0.000、植被/血条 0.099~0.9 可区分。
        # 掩码匹配实测条带 ~1.7ms、全帧 ~25ms；本函数按回合/场次调用
        # （非轮询热路径），形状校验额外成本可忽略
        if link_score >= AUTO_LINK_THRESHOLD:
            break
        sub_score, sub_pt = game_map.match_green_link_shaped_np(
            img, AUTO_CANCEL_ICON, region=region)
        if sub_score > link_score:
            link_score, link_pt = sub_score, sub_pt
    if link_score >= AUTO_LINK_THRESHOLD:
        # 点击点取帧内绿字质心：模板框 106x24、绿字只占 x47..70，非完美
        # 匹配（覆盖率 0.943 级）时框中心可能偏出可点击文字区。真面板点
        # 「取消」必消失（用户确认任何时刻），2026-11-29 天下无贼实机
        # 0.943 连点 55 次未消失 → 点击没落到链接上，故须按实际字形取点
        px, py = game_map.green_link_click_point_np(
            img, AUTO_CANCEL_ICON, link_pt)
        human_click(win, px, py)
        _park_mouse(win)  # 鼠标移开，避免遮挡操作条
        log(f"[战斗] 检测到自动战斗（取消链接覆盖率={link_score:.3f} "
            f"@({px},{py})），已点击取消自动恢复手动", "SYS")
        # 等待操作条恢复手动（自动按钮出现即恢复；两变体任一出现）
        _wait_auto_button(win, AUTO_CANCEL_SETTLE)
        return True
    cancel_score, cancel_pt = game_map.best_match_np(img, AUTO_CANCEL_ICON, region=band)
    auto_score, _ = game_map.best_match_np(img, AUTO_ICON, region=band)
    auto2_score, _ = game_map.best_match_np(img, AUTO2_ICON, region=band)
    auto_score = max(auto_score, auto2_score)
    # 自动中判定（2026-11-23 用户实机规则）：取消自动/自动按钮两模板
    # 任一 ≥0.9 即视为自动中；实际取消另需取消模板达到可点击阈值，
    # 未定位到取消按钮时不盲点弱匹配坐标。
    if max(cancel_score, auto_score) >= AUTO_ON_THRESHOLD \
            and cancel_score >= BAR_BUTTON_THRESHOLD:
        human_click(win, cancel_pt[0], cancel_pt[1])
        _park_mouse(win)  # 鼠标移开，避免遮挡操作条
        log("[战斗] 检测到自动战斗，已点击取消自动恢复手动", "SYS")
        # 等待操作条恢复手动（自动按钮出现即恢复；两变体任一出现）
        _wait_auto_button(win, AUTO_CANCEL_SETTLE)
        return True
    # 可疑但未达点击阈值才输出（便于排查模板/面板漂移；手动战斗面板
    # 不在场时覆盖率低，不刷日志）。旧日志「非自动状态」措辞误导：
    # 操作条「自动」按钮在自动/手动两态都在场，其分数不构成非自动证据。
    if link_score >= AUTO_LINK_SUSPICIOUS or cancel_score >= 0.5:
        log(f"[战斗] 未确认自动状态（取消链接覆盖率={link_score:.3f} "
            f"取消自动={cancel_score:.3f} 自动={auto_score:.3f}），本次未点击",
            "INFO")
    return False


def _do_action(win, action, label, frame=None, round_no=None):
    """执行一条战斗操作，返回是否发出了操作指令。

    frame：调用方已捕获的 BGR 帧（第 1 回合人物操作与取消自动/回合
    判定共用一帧，省重复截图）；None 时自行截帧。
    round_no：回合号（操作日志前缀用，替代原先独立的「第 N 回合：
    X 操作」头行，日志合并为一行）。
    未发出指令（无/暂不支持/识别失败）时操作条会停留到倒计时结束，
    调用方需等待该阶段自行结束。
    """
    prefix = f"第 {round_no} 回合 " if round_no else ""
    if action == "无":
        return False
    if action in _UNSUPPORTED_ACTIONS:
        log(f"[战斗] {prefix}{label}：{action}暂不支持（无按钮模板），本阶段不操作", "WARN")
        return False

    # 攻击：直接点击攻击按钮
    if action == "攻击":
        human_click(win, ATTACK_POS[0], ATTACK_POS[1])
        _park_mouse(win)  # 鼠标移开，避免遮挡召唤兽操作条
        log(f"[战斗] {prefix}{label}：攻击", "INFO")
        return True

    # 防御：识别防御按钮点击
    if action == "防御":
        pt = _find_in_frame(win, frame, FANGYU_ICON)
        if pt is None:
            log(f"[战斗] {prefix}{label}：未识别到防御按钮，本阶段不操作", "WARN")
            return False
        human_click(win, pt[0], pt[1])
        _park_mouse(win)  # 鼠标移开，避免遮挡召唤兽操作条
        log(f"[战斗] {prefix}{label}：防御", "INFO")
        return True

    # 技能：识别法术按钮 → 打开技能面板 → 点击技能 → 攻击按钮位置再点一次
    if label == "人物":
        pos = char_skill_pos(action)
    else:
        pos = BEAST_SKILL_POS.get(action)
        if pos is None:
            log(f"[战斗] {prefix}{label}：{action} 坐标未配置，本阶段不操作", "WARN")
            return False
    if pos is None:
        log(f"[战斗] {prefix}{label}：无法解析 {action}，本阶段不操作", "WARN")
        return False
    pt = _find_in_frame(win, frame, FASHU_ICON)
    if pt is None:
        log(f"[战斗] {prefix}{label}：未识别到法术按钮，本阶段不操作", "WARN")
        return False
    human_click(win, pt[0], pt[1])
    time.sleep(SKILL_PANEL_DELAY)  # 等待技能选择面板打开
    human_click(win, pos[0], pos[1])
    time.sleep(SKILL_CONFIRM_DELAY)  # 等待面板收起
    human_click(win, ATTACK_POS[0], ATTACK_POS[1])
    _park_mouse(win)  # 鼠标移开，避免遮挡召唤兽操作条
    log(f"[战斗] {prefix}{label}：施放 {action}", "INFO")
    return True


def _run_beast_stage(win, action, round_no=None):
    """等召唤兽操作阶段并执行动作，返回是否发出了操作指令。

    8/4 按钮判阶段（用户 2026-11-27 规则）：右侧动作栏切到 4 按钮
    （召唤兽）后才执行；仍是 8 按钮人物阶段时不误点，继续等它切换
    （人物动作未提交时倒计时约 30s，最多 IDLE_COUNTDOWN_WAIT）。
    阶段模板不可用（操作条在场但两模板均未命中，旧布局/渲染差异）时
    按旧行为直接尝试召唤兽动作；操作条已关闭（无召唤兽/战斗结束）时
    不操作。返回是否发出了操作指令（未发出时调用方按其倒计时等待）。
    """
    prefix = f"第 {round_no} 回合 " if round_no else ""
    res, img, last, present = _wait_bar_phase(win, "beast", BEAST_BAR_TIMEOUT)
    if res == "ok":
        return _do_action(win, action, "召唤兽", frame=img, round_no=round_no)
    if res == "ended":
        return False
    if last == "char" and present:
        # 人物阶段还没结束：不能按召唤兽操作，继续等它切换
        res2, img2, last2, _present2 = _wait_bar_phase(
            win, "beast", IDLE_COUNTDOWN_WAIT)
        if res2 == "ok":
            return _do_action(win, action, "召唤兽", frame=img2,
                              round_no=round_no)
        if res2 != "ended" and last2 == "char":
            log(f"[战斗] {prefix}等待召唤兽阶段超时，操作条仍为人物阶段，"
                f"跳过召唤兽操作", "WARN")
        return False
    if present:
        # 阶段模板未命中但操作条在场：保持旧行为（按召唤兽阶段尝试）
        return _do_action(win, action, "召唤兽", round_no=round_no)
    # 操作条已关闭：无召唤兽阶段（无召唤兽/战斗即将结束）
    return False


def _click_famen(win, bar_ready=False):
    """自动使用法门：每场战斗第 1 回合点一次法门坐标（开关开启时）。

    bar_ready=False 时先等操作条出现（fashu 可见）；首场战斗操作条
    已确认出现时传 True 免重复等待。坐标 FAMEN_CLICK_POS 未标定
    （None）时跳过并仅记录一次。每场战斗调用一次（首场在
    handle_battle 内、后续场次在 watch_loop 进场时）。
    仅人物动作为法术（技能X-Y）时生效：法门只对法术生效（用户确认），
    攻击/防御/捕捉等动作点了无效。
    """
    if not load_auto_famen():
        return
    if not tab_group.leader_battle_actions()["char"].startswith("技能"):
        return
    global _famen_missing_logged
    if FAMEN_CLICK_POS is None:
        if not _famen_missing_logged:
            _famen_missing_logged = True
            log("[战斗] 法门：开关已开启但坐标未标定（FAMEN_CLICK_POS=None），"
                "本场不点法门", "WARN")
        return
    if not bar_ready and not _wait_icon(win, FASHU_ICON, ROUND_BAR_TIMEOUT,
                                        want_found=True):
        log("[战斗] 法门：未等到第 1 回合操作条，本场不点法门", "WARN")
        return
    human_click(win, FAMEN_CLICK_POS[0], FAMEN_CLICK_POS[1])
    log(f"[战斗] 法门：已点击法门 @ ({FAMEN_CLICK_POS[0]},{FAMEN_CLICK_POS[1]})", "SYS")


def set_battle_plan(plan):
    """任务侧注入专属战斗计划：进场确认后由计划处理器接管本场战斗。

    两种形态：
    - {"kind": "capture", "target_names": (...)}：300环「贵人相助」捕捉
      环（用户 2026-11-27 实机流程），由 battle 内部处理；
    - {"kind": <名字>, "handler": callable}：任务/小游戏模块自带整场
      处理器（如天下无贼战斗型的大型爆竹计划），battle 只负责进场转发。
    计划设置在任务期间保持（可能连打多场），任务追踪文案变化/任务结束
    时由任务侧 clear_battle_plan 清除；无计划时战斗按常规配置执行。
    """
    global _battle_plan
    _battle_plan = dict(plan) if plan else None


def clear_battle_plan():
    """清除专属战斗计划（恢复常规战斗调度）。"""
    global _battle_plan
    _battle_plan = None


def battle_plan():
    """当前专属战斗计划（None=无）。"""
    return _battle_plan


def _find_capture_target(win, names):
    """OCR 战斗左半场怪物名字标签，返回目标宝宝的点击点；未找到返回 None。

    实机（2026-11-27 五指山捕捉环）：怪物名字标签绘制在精灵脚下（猴宝宝/
    赭炎宝宝帧实测），点击点取标签中心上方 CAPTURE_TARGET_DY 像素（怪物
    身体）。标签含目标名或任意「XX宝宝」短标签即命中（三只宝宝任选其一，
    OCR 对「蟾宫兔宝宝」等长名可能误读，短标签按「宝宝」兜底）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return None
    items, _ = game_map.ocr_region(img, CAPTURE_TARGET_BAND)
    for txt, rect, score in items:
        if score < 0.55:
            continue
        t = _norm_text(txt or "")
        if not t:
            continue
        if not (any(n in t for n in names)
                or ("宝宝" in t and len(t) <= 6)):
            continue
        cx = (rect[0] + rect[2]) // 2
        cy = (rect[1] + rect[3]) // 2 - CAPTURE_TARGET_DY
        return (cx, max(0, cy))
    return None


def _run_battle_plan(win, plan):
    """执行专属战斗计划（捕捉类 / 任务注入的 handler，见常量区说明）。

    阻塞到本场处理完成或战斗结束；战斗结束确认仍由 watch_loop 统一负责。
    捕捉计划：第 1 回合点「捕捉」→ 点宝宝 → 召唤兽「防御」；其后每回合
    点「逃跑」，找不到宝宝/点不到捕捉时直接逃跑，由任务侧走位重新遇敌。
    handler 计划（如 300环 天下无贼战斗型的大型爆竹）：任务侧注入
    {"kind": ..., "handler": callable}，由处理器自行完成整场操作；
    未知 kind 且无 handler 时仅记录日志、本场不操作。
    """
    kind = (plan or {}).get("kind")
    if kind == "capture":
        _run_capture_plan(win, plan)
        return
    handler = (plan or {}).get("handler")
    if callable(handler):
        try:
            handler(win)
        except Exception as e:
            log(f"[战斗] 专属战斗计划「{kind}」异常: {e}", "WARN")
        return
    log(f"[战斗] 未知战斗计划 {kind!r}，本场不操作", "WARN")


def _capture_flee(win, round_no):
    """捕捉计划逃跑阶段：人物「逃跑」→ 召唤兽「防御」。

    用户 2026-11-27 实机规则：第 2 回合人物逃跑、召唤兽防御——人物逃跑
    选完游戏仍要求召唤兽出手，不点防御会空等到 30s 倒计时（实机
    19:17:19 点逃跑、19:18:00 才进下一回合；旧实现只等人物操作条消失，
    而召唤兽条同样带 FASHU 图标，永远等不到消失）。逃跑立即结束战斗时
    等不到召唤兽条，等待助手由战斗结束提前返回。
    召唤兽阶段用 _run_beast_stage（等 4 按钮栏出现再点）：人物动作
    提交后的阶段切换可能有无 UI 过渡帧，且 8 按钮人物栏上也有「防御」
    同款按钮——必须先确认切到 4 按钮栏再点，防误改人物动作。
    """
    if _click_template(win, TAOPAO_ICON):
        log(f"[战斗] 捕捉：第 {round_no} 回合已点「逃跑」", "SYS")
    else:
        log(f"[战斗] 捕捉：第 {round_no} 回合未识别到「逃跑」按钮", "WARN")
    time.sleep(PHASE_SWITCH_DELAY)  # 人物操作条关闭，召唤兽条出现
    if _run_beast_stage(win, "防御", round_no=round_no):
        time.sleep(PHASE_SWITCH_DELAY)
    _wait_icon(win, FASHU_ICON, BAR_GONE_TIMEOUT, want_found=False)


def _run_capture_plan(win, plan):
    """捕捉类专属计划（贵人相助）：捕捉 → 召唤兽防御 → 逃跑。"""
    names = tuple((plan or {}).get("target_names") or CAPTURE_TARGET_NAMES)
    log(f"[战斗] 捕捉战斗开始：目标 {'/'.join(names)}"
        f"（捕捉 → 召唤兽防御 → 逃跑）", "SYS")
    _cancel_auto(win)  # 若处于自动战斗先取消（自动会抢先出手打死宝宝）
    rounds = 0
    captured = False
    while not _battle_ended(win) and rounds < CAPTURE_MAX_ROUNDS:
        if not _wait_icon(win, FASHU_ICON, ROUND_BAR_TIMEOUT, want_found=True):
            break
        img = win.capture(force_activate=False,
                          format=WindowCaptureFormat.OPENCV)
        if img is not None:
            _cancel_auto_frame(win, img)
        time.sleep(0.5)  # 操作条刚出现，稍作稳定再操作（同 handle_battle）
        rounds += 1
        if rounds == 1 and not captured:
            target = _find_capture_target(win, names)
            if target is None:
                log("[战斗] 捕捉：未找到目标宝宝，直接逃跑", "WARN")
            elif _click_template(win, ZHUOBO_ICON):
                time.sleep(CAPTURE_TARGET_DELAY)
                human_click(win, target[0], target[1])
                captured = True
                log(f"[战斗] 捕捉：已点「捕捉」并点选宝宝 "
                    f"@ ({target[0]},{target[1]})", "SYS")
            else:
                log("[战斗] 捕捉：未识别到「捕捉」按钮，直接逃跑", "WARN")
            if not captured:
                _capture_flee(win, rounds)
                continue
            # 召唤兽阶段：有召唤兽才出现 4 按钮动作栏，统一选「防御」保宝宝。
            # 用 _run_beast_stage 等 4 按钮栏出现再点：点选捕捉目标后人物→
            # 召唤兽阶段切换可能有无 UI 过渡帧（2026-12-30 15:56 实机约 4s），
            # 旧实现 _wait_icon(法术) 会在未切换的人物栏上抢先命中、一次性
            # _do_action 在过渡帧里报「未识别到防御按钮」并放弃本场（随后
            # 战斗线程 2s 模板窗口误判第 3 场战斗结束）。
            if _run_beast_stage(win, "防御", round_no=rounds):
                time.sleep(PHASE_SWITCH_DELAY)
            _wait_icon(win, FASHU_ICON, BAR_GONE_TIMEOUT, want_found=False)
            continue
        # 第 2 回合起（捕捉已成功）：人物「逃跑」+ 召唤兽「防御」，见
        # _capture_flee（用户 2026-11-27 规则）
        _capture_flee(win, rounds)
    log("[战斗] 捕捉战斗：本场处理完成" if captured
        else "[战斗] 捕捉战斗：本场未完成捕捉", "SYS" if captured else "WARN")


def handle_battle(win):
    """处理首场战斗：第 1 回合按配置操作，操作完成后点击自动。

    阶段判定：右侧动作栏 8 按钮=人物阶段、4 按钮=召唤兽阶段（bar_phase，
    用户 2026-11-27 规则，通用战斗同样适用）。人物动作提交后只等 4 按钮
    栏出现再做召唤兽操作，操作条仍是人物阶段时不误点召唤兽按钮；8/4 模板
    不可用（旧布局/渲染差异）时保持原「按流程顺序」行为。
    返回 "auto_ok"（本场已挂上自动）或 "no_auto"（战斗结束时仍未挂上，
    供 watch_loop 在下一场战斗进场时补点一次自动）。
    后续场次由 watch_loop 按场次调度（进场探测自动面板，未在自动战斗
    时重做同样流程，见 _subsequent_battle_entry），不再进入本函数；
    战斗结束的确认、血蓝条检查与巫医对话框处理也统一在 watch_loop 中完成。
    """
    actions = tab_group.leader_battle_actions()  # 队长解析：账号组号设置优先，
                                                 # 无则通用战斗设置（单号模式恒通用）
    noop_actions = _actions_noop(actions)
    auto_engaged = False
    rounds = 0
    round_1 = True
    round1_frame = None  # 第 1 回合操作条帧（取消自动/回合判定/人物操作共用）
    phase_unknown_logged = False  # 本场 8/4 阶段模板不可用只提示一次
    while not _battle_ended(win):
        # 等待操作条出现（新回合）
        if not _wait_icon(win, FASHU_ICON, ROUND_BAR_TIMEOUT, want_found=True):
            break
        time.sleep(0.5)  # 操作条刚出现，稍作稳定再操作
        rounds += 1
        if rounds == 1:
            # 首次操作条：截一帧完成「取消自动 + 第 1 回合判定」，
            # 该帧同时供阶段判定与人物操作的防御/法术按钮定位复用
            round1_frame = win.capture(force_activate=False,
                                       format=WindowCaptureFormat.OPENCV)
            if round1_frame is None:
                if not noop_actions:
                    _cancel_auto(win)
                round_1 = is_round_1(win)
            else:
                if noop_actions:
                    canceled = False
                    # 战斗动作均为「无」：不取消自动战斗；已在自动中直接
                    # 保持自动结束本场处理（用户 2026-12-26 规则）
                    if _auto_panel_visible(round1_frame):
                        log("[战斗] 战斗动作均为无，保持自动战斗（不取消自动）",
                            "SYS")
                        return "auto_ok"
                else:
                    canceled = _cancel_auto_frame(win, round1_frame)
                round_1 = _is_round_1_frame(round1_frame)
                if canceled:
                    round1_frame = None  # 取消自动后操作条已变化，帧失效
            log(f"[战斗] 当前为第 1 回合" if round_1 else "[战斗] 当前非第 1 回合", "INFO")
        # 当前操作阶段（8 按钮=人物 / 4 按钮=召唤兽）：首回合复用刚截帧，
        # 取消自动后帧失效则重截
        phase, phase_frame = _read_bar_phase(
            win, round1_frame if rounds == 1 else None)
        if phase is None and not phase_unknown_logged:
            phase_unknown_logged = True
            log("[战斗] 未识别到 8/4 按钮操作栏阶段，按原流程"
                "（人物→召唤兽）执行", "INFO")
        # 自动使用法门：第 1 回合先点一次法门坐标（每场一次，仅人物
        # 阶段）；法门点击后阶段帧可能失效，人物动作重新截帧
        if phase != "beast" and rounds == 1 and round_1:
            _click_famen(win, bar_ready=True)
            phase_frame = None
        # 非第 1 回合：点击自动按钮，剩余回合交由游戏自动战斗
        if not (rounds == 1 and round_1):
            if _click_auto_button(win, frame=phase_frame):
                _park_mouse(win)  # 鼠标移开，避免遮挡操作条
                auto_engaged = True
                log("[战斗] 已点击自动，剩余回合由游戏自动战斗", "SYS")
                break
            log("[战斗] 未识别到自动按钮，本回合按配置手动操作", "WARN")
        if phase == "beast":
            # 当前已是召唤兽阶段（人物行动已提交/进场即过人物阶段）：
            # 只做召唤兽动作，不点人物按钮
            acted = _do_action(win, actions["beast"], "召唤兽",
                               frame=phase_frame, round_no=rounds)
            if rounds == 1 and round_1 and acted:
                time.sleep(SKILL_CONFIRM_DELAY)
                if _click_auto_button(win):
                    _park_mouse(win)
                    auto_engaged = True
                    log("[战斗] 操作完成，已点击自动", "SYS")
                    break
                log("[战斗] 操作条已关闭未点到自动，待下一操作条补点", "INFO")
            _wait_icon(win, FASHU_ICON,
                       BAR_GONE_TIMEOUT if acted else IDLE_COUNTDOWN_WAIT,
                       want_found=False)
            continue
        # ---- 第 1 回合（或自动不可用）：按配置执行人物/召唤兽操作 ----
        # （操作日志自带回合前缀，不再单独输出「第 N 回合：X 操作」头行）
        acted = _do_action(win, actions["char"], "人物",
                           frame=phase_frame, round_no=rounds)
        if acted:
            time.sleep(PHASE_SWITCH_DELAY)  # 操作条关闭，召唤兽条出现
        else:
            _wait_icon(win, FASHU_ICON, IDLE_COUNTDOWN_WAIT, want_found=False)
        if _battle_ended(win):
            break
        # ---- 召唤兽操作阶段：等右侧动作栏切到 4 按钮（召唤兽）再执行 ----
        beast_acted = _run_beast_stage(win, actions["beast"], round_no=rounds)
        if rounds == 1 and round_1 and beast_acted:
            # 操作完成立即点自动（赶在操作条关闭前）：一轮就结束的战斗也要
            # 挂上自动，否则下场战斗进场不在自动状态；点不到时由下一操作条
            # （本场第 2 回合）或 watch_loop 下场进场补点
            time.sleep(SKILL_CONFIRM_DELAY)
            if _click_auto_button(win):
                _park_mouse(win)  # 鼠标移开，避免遮挡操作条
                auto_engaged = True
                log("[战斗] 操作完成，已点击自动", "SYS")
                break
            log("[战斗] 操作条已关闭未点到自动，待下一操作条补点", "INFO")
        _wait_icon(win, FASHU_ICON,
                   BAR_GONE_TIMEOUT if beast_acted else IDLE_COUNTDOWN_WAIT,
                   want_found=False)
    return "auto_ok" if auto_engaged else "no_auto"


def perform_member_actions(win, actions):
    """组号队员 Tab 执行配置战斗动作（一次，与 handle_battle 对称）。

    流程与队长 handle_battle 同序：先等操作条出现 → 操作条在场才取消
    自动 → 人物动作 → 召唤兽动作 → 点自动。顺序不得颠倒（2026-11-24
    实机教训）：队员 pass 到达队员 Tab 时当前回合操作条多半已被自动
    提交关闭，先取消再等只能等下一回合；单回合战斗等不到下一回合，
    队员整场未执行动作且自动被取消（10:19:04 取消 → 10:19:30 战斗
    结束，动作从未执行）。操作条未出现（战斗已结束/即将结束）时不点
    取消、保持自动状态不动，本场动作跳过——与队长一致（队长同样是
    操作条出现后才取消自动）。
    阶段间帧级战斗结束检查，战斗结束随时中断；只执行一次，后续场次
    自动跨场持续（与队长一致）。返回状态描述字符串（tab_group 记日志）。
    """
    if not _wait_icon(win, FASHU_ICON, MEMBER_BAR_TIMEOUT, want_found=True):
        # 等不到操作条（战斗结束提前返回/超时）：未点取消，自动状态
        # 不变、无需点回；本场动作跳过（下场例行 pass 兜底）
        return "等不到操作条（未改动自动状态）"
    img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
    if img is None:
        return "截图失败"
    cancelled = _cancel_auto_frame(win, img)  # 操作条在场：已自动则取消恢复手动
    time.sleep(0.5)  # 操作条刚出现，稍作稳定再操作（同 handle_battle）
    # 当前操作阶段（4 按钮=召唤兽）：已是召唤兽阶段则跳过人物动作——
    # 人物阶段已过，在召唤兽栏上点人物按钮会误操作
    phase, phase_frame = _read_bar_phase(win)
    if phase != "beast":
        # ---- 人物动作阶段 ----
        if actions["char"] == "无":
            _wait_icon(win, FASHU_ICON, BAR_GONE_TIMEOUT, want_found=False)
        elif _do_action(win, actions["char"], "人物", frame=phase_frame):
            time.sleep(PHASE_SWITCH_DELAY)  # 操作条关闭，召唤兽条出现
        else:
            _wait_icon(win, FASHU_ICON, IDLE_COUNTDOWN_WAIT, want_found=False)
        if not _member_battle_alive(win):
            return _member_action_end(win, cancelled, "战斗已结束")
    # ---- 召唤兽动作阶段 ----
    if actions["beast"] == "无":
        _wait_icon(win, FASHU_ICON, BAR_GONE_TIMEOUT, want_found=False)
    elif phase == "beast":
        # 当前已在召唤兽阶段：先复核战斗仍在（「攻击」是固定坐标点击，
        # 战斗刚结束的残帧不得点到世界），再执行
        if not _member_battle_alive(win):
            return _member_action_end(win, cancelled, "战斗已结束")
        if _do_action(win, actions["beast"], "召唤兽", frame=phase_frame):
            time.sleep(SKILL_CONFIRM_DELAY)  # 等待面板收起
        else:
            _wait_icon(win, FASHU_ICON, IDLE_COUNTDOWN_WAIT, want_found=False)
    elif _run_beast_stage(win, actions["beast"]):
        time.sleep(SKILL_CONFIRM_DELAY)  # 等待面板收起
    else:
        _wait_icon(win, FASHU_ICON, IDLE_COUNTDOWN_WAIT, want_found=False)
    # ---- 点自动（操作完成；点不到由每 5 场例行/下场补点兜底） ----
    if _click_auto_button(win):
        _park_mouse(win)  # 鼠标移开，避免遮挡操作条
        return "已执行配置动作并点自动"
    _park_mouse(win)
    if cancelled:
        return "已执行配置动作（已取消自动但未点回，下场例行补点）"
    return "已执行配置动作（自动未点中，下场例行补点）"


def _member_action_end(win, cancelled, message):
    """队员动作中途战斗结束的收尾：已取消自动时尽量点回自动。

    战斗结束帧操作条通常已消失、点不到自动，此时状态串带提示，
    由下一场每 5 场例行 pass 的 _auto_one 再点一次补回。
    """
    if cancelled and _click_auto_button(win):
        _park_mouse(win)
        return message + "（已点回自动）"
    _park_mouse(win)
    if cancelled:
        return message + "（已取消自动，未能点回，下场例行补点）"
    return message


def _member_battle_alive(win):
    """队员 Tab 战斗是否仍在进行（阶段间检查；截图失败按仍在处理，
    后续阶段自行超时放弃）。"""
    img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
    return img is None or is_in_battle_frame(img)


def _click_auto_once(win, tag=None):
    """点击一次自动按钮（自动状态未判定时的进场兜底 / 每 5 场例行）。

    游戏自动战斗按回合数计上限（自动面板「自动还剩余 N 回合」，约
    25 回合），耗尽后自动结束、战斗转手动；点击自动按钮会把剩余
    回合数刷回上限（2026-11-29 实机 12→24），因此重做战斗操作后
    点一次自动即可恢复整场自动战斗；每 5 场例行同样靠这次点击刷新
    剩余回合。
    已处于自动战斗时操作条显示「取消自动」而非「自动」，自动按钮
    不会出现，轮询超时即跳过、不打扰。操作条可能正处回合间隙，最多
    等待一整回合的操作条周期；战斗结束（连续两轮确认）提前返回。单帧判定。
    高性能模式：按钮位置固定（识别成功后记缓存），每轮询只在缓存
    位置小 ROI 双模板比分数判定按钮态——「取消自动」直接视为确认完成
    （原逻辑此情形空等 35s 超时），「自动」点击缓存坐标；
    连续未命中时每 6 次做一次全带复查（缓存漂移自愈：带区命中则
    清缓存重学并点击）。返回是否已确认/点击自动（组号模式据此触发
    队员自动 pass——已挂自动同样返回 True，队员 pass 顺势复确认）。

    tag：日志上下文（如「每 5 场例行」）。给出时点击记「已点击自动
    按钮（刷新自动战斗剩余回合…）」、确认跳过记「已处于自动战斗，
    无需点击」；None 保持既有兜底文案（兜底恢复自动战斗）。
    """
    def _note_clicked(detail):
        if tag:
            log(f"[战斗] {tag}：已点击自动按钮"
                f"（刷新自动战斗剩余回合{detail}）", "SYS")
        else:
            log(f"[战斗] 已点击自动按钮（兜底恢复自动战斗{detail}）", "SYS")

    def _note_already(detail):
        if tag:
            log(f"[战斗] {tag}：已处于自动战斗，无需点击{detail}", "INFO")
        else:
            log("[战斗] 已处于自动战斗（取消自动按钮可见），"
                f"无需点击{detail}", "INFO")

    deadline = time.time() + AUTO_ASSERT_TIMEOUT
    out_polls = 0
    cache_misses = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
        if img is None:
            time.sleep(BAR_POLL_INTERVAL)
            continue
        if is_in_battle_frame(img):
            out_polls = 0
        else:
            out_polls += 1
            if out_polls >= BATTLE_CONFIRM_POLLS:
                return False
        pos = fixed_pos_get(AUTO_POS_CACHE_KEY, win)
        if pos is not None:
            state = _auto_state_at(img, pos)
            if state == "cancel":
                _note_already("（高性能缓存）")
                return True
            if state == "auto":
                human_click(win, pos[0], pos[1])
                _park_mouse(win)  # 鼠标移开，避免遮挡操作条
                _note_clicked(f"，高性能缓存 @ ({pos[0]},{pos[1]})")
                return True
            cache_misses += 1
            if cache_misses >= AUTO_CACHE_MISS_CLEAR:
                # 缓存漂移自愈：全带复查一次——带区命中说明位置漂移
                # （缓存 ROI 内不可见但按钮在别处），清缓存重学并点击；
                # 未命中是回合间隙，保留缓存继续等下一轮询
                cache_misses = 0
                pt = _match_auto_band(img)
                if pt is not None:
                    fixed_pos_clear(AUTO_POS_CACHE_KEY)
                    human_click(win, pt[0], pt[1])
                    _park_mouse(win)  # 鼠标移开，避免遮挡操作条
                    fixed_pos_set(AUTO_POS_CACHE_KEY, win, pt[0], pt[1])
                    _note_clicked("，缓存漂移已自愈")
                    return True
        else:
            pt = _match_auto_band(img)
            if pt is not None:
                human_click(win, pt[0], pt[1])
                _park_mouse(win)  # 鼠标移开，避免遮挡操作条
                fixed_pos_set(AUTO_POS_CACHE_KEY, win, pt[0], pt[1])  # 识别成功记缓存
                _note_clicked("")
                return True
        time.sleep(BAR_POLL_INTERVAL)
    if tag:
        log(f"[战斗] {tag}：未确认到自动按钮（可能已处于自动战斗），"
            f"本场不点击", "INFO")
    else:
        log("[战斗] 未识别到自动按钮（可能已处于自动战斗），本场不点击", "INFO")
    return False


# 巫医对话框选项未识别告警去重标记（对话框消失后复位，防轮询刷屏）
_wuyi_option_missing_warned = False
# 对话框区域上一帧（像素差分预过滤：区域无变化跳过 OCR）
_wuyi_prev_roi = None


def _handle_wuyi_dialog(win, img=None, idle=False):
    """巫医对话框：文案含「我是超级巫医…」时点击绿色选项「全部医治和修复」。

    文案用模糊匹配（抗 OCR 误读）；选项去标点后精确子串匹配（游戏内原文，
    记忆规则：选项匹配不"纠正"用字）；限定对话框区域（x≥PANEL_MAX_X）
    且为绿字行，避免误点追踪面板的绿字链接。返回是否已点击。

    性能（2026-11-04 实测校准）：
    - img 传入时复用轮询帧（watch_loop 单帧复用），不再二次截窗；
    - 像素差分预过滤——区域与上一帧几乎相同时跳过 OCR；站立场景
      差分门被动画/玩家活动恒击穿（实测噪声 2.5~66 均 > 2.0 门限），
      故叠加限频降级：点击选项成功即进入降级态（见 WUYI_DEGRADE_*
      常量说明），未点过巫医的空转期由连续空检降级兜底；降级态空闲
      检查按 WUYI_DEGRADE_RECHECK 兜底节奏 OCR（见 _wuyi_ocr_gate）。
      窗口期检查与已知对话框重试（告警中）不受降级影响。
    """
    global _wuyi_option_missing_warned, _wuyi_prev_roi
    global _wuyi_noise_streak, _wuyi_degraded, _wuyi_last_ocr
    if img is None:
        img = win.capture(force_activate=False)
    if img is None:
        return False
    if dialog_common.dialog_ocr_skip(img, win):
        return False  # 高性能+模板未命中：无对话框，跳过巫医 OCR
                      # （巫医对话框标准边框模板必命中；差分门/降级
                      # 状态机不依赖被跳过的空检轮询，语义不受影响）
    l, t, r, b = task_tracker.DIALOG_REGION
    roi = np.asarray(img)[t:b, l:r]
    # 尺寸防护：窗口瞬时切换（最小化/缩放/遮挡裁切）会返回异常尺寸帧，
    # 与上一帧形状不符时直接差分会广播异常，且 _wuyi_prev_roi 永不更新
    # → 每轮询永久抛异常刷屏（实测 (330,412,3) vs (330,580,3)）。形状
    # 不符时跳过差分、以新帧为基线自愈
    if _wuyi_prev_roi is not None and not _wuyi_option_missing_warned \
            and _wuyi_prev_roi.shape == roi.shape:
        diff = float(np.abs(roi.astype(np.int16)
                            - _wuyi_prev_roi.astype(np.int16)).mean())
        if diff < WUYI_DIFF_THRESHOLD:
            _wuyi_prev_roi = roi
            return False
        if not _wuyi_ocr_gate(time.time(), idle):
            _wuyi_prev_roi = roi
            return False
    _wuyi_prev_roi = roi
    _wuyi_last_ocr = time.time()
    items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
    if dialog_common.abort_if_kicked(items):
        return False  # 顶号：本帧 OCR 即证据，置中止标志后由主任务线程退出
    # 命中文案用于分键缓存（不同弹窗=不同文案=不同选项位置，
    # 2026-11-05 五倍复用修罗坐标教训）与点击日志标识
    # _dialog_text_present 定义在 dialog_common（battle 已顶层依赖该模块，
    # 不再从任务模块 xuanshu 反向导入——任务隔离规则）
    matched_text = next((t for t in WUYI_DIALOG_TEXTS
                         if dialog_common._dialog_text_present(items, t)), None)
    if matched_text is None:
        _wuyi_option_missing_warned = False
        # 空检计数：仅空闲检查累计（窗口期检查不受降级约束，
        # 也不应被窗口期空检喂满降级）
        if idle:
            _wuyi_noise_streak += 1
            if _wuyi_noise_streak >= WUYI_DEGRADE_STREAK:
                _wuyi_degraded = True
        else:
            _wuyi_noise_streak = 0
        return False
    # 命中文案（对话框在场）：恢复快节奏高频重试——选项未识别时告警
    # 重试路径本就绕过降级门；若点击成功，下方点击路径立即再降级
    _wuyi_noise_streak = 0
    _wuyi_degraded = False
    # 高性能直点（用户 2026-11-04 确认：弹窗在窗口上位置不变）：本弹窗
    # 分键缓存位置经绿字条带校验后直接点击，省绿字定位与 2x 放大 OCR
    # （选项小字原尺寸常漏检，放大识别慢且偶发「未识别到选项」告警）。
    # 不同弹窗选项位置不同（修罗 NPC 面板 (534,408) / 受伤弹窗
    # (650,420) / 五倍弹窗各异）——缓存按 (任务模式, 文案) 分键，
    # 另带绿字校验，校验不过走完整识别流程（识别成功后刷新本键缓存）
    pt = _wuyi_cached_pt(img_np, matched_text)
    if pt is None:
        pt = find_wuyi_option(items, img_np)
    if pt is None:
        # 选项文字可能很小（实测五倍对话框「全部医治和修复」字高仅 13px，
        # 区域 OCR 原尺寸漏检），对对话框区 2 倍放大重识别一次
        l, t, r, b = task_tracker.DIALOG_REGION
        crop = img.crop((l, t, r, b)).resize(((r - l) * 2, (b - t) * 2),
                                             Image.LANCZOS)
        items2, _ = game_map.ocr_zoom(crop)  # 快引擎：max/1600 检出分辨率同档、CPU 更低
        mapped = [(txt, [l + rect[0] // 2, t + rect[1] // 2,
                         l + rect[2] // 2, t + rect[3] // 2], score)
                  for txt, rect, score in items2]
        pt = find_wuyi_option(mapped, img_np)
    if pt is None:
        if not _wuyi_option_missing_warned:
            log("[战斗] 巫医对话框出现，但未识别到「全部医治和修复」选项", "WARN")
            _wuyi_option_missing_warned = True
        return False
    human_click(win, pt[0], pt[1])
    log(f"[战斗] 巫医对话框：已点击「全部医治和修复」 @ ({pt[0]},{pt[1]})"
        f"（弹窗: {matched_text[:6]}…）", "SYS")
    record_wuyi_option_pos(pt, matched_text)  # 组号队员 pass 直点复用 + 分键缓存
    move_away(win)  # 移走鼠标：悬停会让选项变色（切队员 Tab 后干扰绿字判定）
    _wuyi_option_missing_warned = False
    # 点击成功即降级：刚治疗完，下次巫医弹窗只可能来自下一场战斗结束
    # （战后窗口 2s 不受降级影响）或数轮后的队长巫医轮次（降级态 4s
    # 兜底覆盖，最坏 4.6s 与原稳态一致）；点击后 15s 冷却内本就不检查，
    # 无需「恢复快节奏→再空检 4 次」的快速期（每轮省 4 次 OCR）
    _wuyi_noise_streak = WUYI_DEGRADE_STREAK
    _wuyi_degraded = True
    return True


def find_wuyi_option(items, img_np):
    """在 OCR 行中查找「全部医治和修复」绿字选项，返回点击坐标或 None。

    去标点精确子串匹配（游戏内原文）；限定对话框区域（x≥PANEL_MAX_X）
    且为绿字行，避免误点追踪面板的绿字链接。
    """
    needle = _norm_text(WUYI_OPTION_TEXT)
    for txt, rect, score in items:
        if score >= 0.55 and needle in _norm_text(txt) \
                and rect[0] >= task_tracker.PANEL_MAX_X \
                and task_tracker.is_green_text(img_np, rect):
            return task_tracker.green_text_center(img_np, rect,
                                                  prefer_underline=False)
    return None


def _auto_state_at(img, pos):
    """在缓存位置小 ROI 判定操作条自动按钮态（比分数防互误匹配）。

    自动/取消自动按钮样式相近会弱互匹配（同队伍解散/离开教训），
    各自分数达标且更高者胜；自动态分数取两变体（auto/auto2）较高者。
    返回 "auto"（按钮为「自动」，可点）、"cancel"（已挂自动，例行
    确认完成）或 None（按钮不可见：回合间隙或缓存漂移）。
    img 为 BGR numpy 帧。
    """
    l, t = pos[0] - AUTO_CACHE_ROI_MARGIN[0], pos[1] - AUTO_CACHE_ROI_MARGIN[1]
    region = (l, t, pos[0] + AUTO_CACHE_ROI_MARGIN[0],
              pos[1] + AUTO_CACHE_ROI_MARGIN[1])
    auto_score, _ = game_map.best_match_np(img, AUTO_ICON, region=region)
    auto2_score, _ = game_map.best_match_np(img, AUTO2_ICON, region=region)
    auto_score = max(auto_score, auto2_score)
    cancel_score, _ = game_map.best_match_np(img, AUTO_CANCEL_ICON, region=region)
    if cancel_score >= AUTO_STATE_THRESHOLD and cancel_score > auto_score:
        return "cancel"
    if auto_score >= AUTO_STATE_THRESHOLD and auto_score > cancel_score:
        return "auto"
    return None


def record_wuyi_option_pos(pt, text=None):
    """记录巫医选项点击位置与时间（组号模式队员 pass 高性能直点复用）。

    队长侧每次点击「全部医治和修复」（战斗线程/验证/超时兜底）后
    调用：同一客户端同一对话框布局，队员 Tab 的选项位置与队长一致，
    新鲜期内（tab_group.WUYI_POS_FRESH）队员 pass 直接点同一坐标。

    text：对话框命中文案——同时写入按弹窗分键的缓存
    （_wuyi_pos_by_key，见 _wuyi_cache_key）；无文案上下文（旧调用方）
    只更新全局最新坐标，不污染分键缓存。
    """
    global last_wuyi_option_pos, last_wuyi_option_at
    last_wuyi_option_pos = (int(pt[0]), int(pt[1]))
    last_wuyi_option_at = time.time()
    if text:
        _wuyi_pos_by_key[_wuyi_cache_key(text)] = (int(pt[0]), int(pt[1]))


def _repair_cache_key(option):
    """修理选项缓存键：任务模式 + 选项文案（两套弹窗各自独立学习）。"""
    try:
        mode = current_task_mode()
    except Exception:
        mode = None
    return (mode, option)


def _repair_cached_pt(img_np, option=None):
    """修理选项缓存位置的绿字校验：通过返回缓存点，否则 None（走识别）。

    与 _wuyi_cached_pt 同款：缓存点周围 ±40x±10 条带内须存在亮绿文字
    才直点（弹窗布局漂移/误命中会被校验拦截，识别成功后刷新缓存）。
    """
    key = _repair_cache_key(option)
    pos = _repair_pos_by_key.get(key)
    if pos is None or img_np is None:
        return None
    x, y = pos
    if not (0 <= x < img_np.shape[1] and 0 <= y < img_np.shape[0]):
        return None
    l, t = max(0, x - 40), max(0, y - 10)
    r, b = min(img_np.shape[1], x + 40), min(img_np.shape[0], y + 10)
    if task_tracker.green_ratio(img_np, (l, t, r, b),
                                min_g=task_tracker.GREEN_BRIGHT_MIN) \
            >= WUYI_CACHE_GREEN_RATIO:
        return (x, y)
    return None


def record_repair_option_pos(pt, option=None):
    """记录修理选项点击位置与时间（组号队员 pass 直点复用 + 任务侧信号）。

    队长侧每次点击修理选项（战斗线程/验证/超时兜底）后调用：同一客户端
    同一对话框布局，队员 Tab 的选项位置与队长一致，新鲜期内
    （tab_group.WUYI_POS_FRESH）队员 pass 直接点同一坐标。option 为
    选项文案（两套弹窗唯一，同时用于变体比对与位置缓存分键）。
    """
    global last_repair_option_pos, last_repair_option_at, last_repair_option_label
    last_repair_option_pos = (int(pt[0]), int(pt[1]))
    last_repair_option_at = time.time()
    if option:
        last_repair_option_label = option
        _repair_pos_by_key[_repair_cache_key(option)] = (int(pt[0]), int(pt[1]))


def _find_green_option(items, img_np, option_text):
    """在 OCR 行中查找指定绿字选项，返回点击坐标或 None。

    去标点精确子串匹配（游戏内原文）；限定对话框区域（x≥PANEL_MAX_X）
    且为绿字行，避免误点追踪面板的绿字链接（与 find_wuyi_option 同款）。
    """
    needle = _norm_text(option_text)
    if not needle:
        return None
    for txt, rect, score in items:
        if score >= 0.55 and needle in _norm_text(txt) \
                and rect[0] >= task_tracker.PANEL_MAX_X \
                and task_tracker.is_green_text(img_np, rect):
            return task_tracker.green_text_center(img_np, rect,
                                                  prefer_underline=False)
    return None


def _find_repair_option(items, img_np, option_text, img=None):
    """修理选项定位：绿字匹配 → 未命中且传入 PIL 帧时对话框区 2x 放大重识别。"""
    pt = _find_green_option(items, img_np, option_text)
    if pt is not None or img is None:
        return pt
    l, t, r, b = task_tracker.DIALOG_REGION
    crop = img.crop((l, t, r, b)).resize(((r - l) * 2, (b - t) * 2),
                                         Image.LANCZOS)
    items2, _ = game_map.ocr_zoom(crop)  # 快引擎：max/1600 检出分辨率同档
    mapped = [(txt, [l + rect[0] // 2, t + rect[1] // 2,
                     l + rect[2] // 2, t + rect[3] // 2], score)
              for txt, rect, score in items2]
    return _find_green_option(mapped, img_np, option_text)


def _handle_repair_dialog(win, img=None):
    """修理对话框：文案命中 repair.REPAIR_DIALOGS 时点击对应绿色选项。

    两套弹窗（有装备/无装备）互斥，按映射表匹配文案 → 对应选项；选项
    定位走分键位置缓存（绿字校验）→ 绿字识别 → 2x 放大兜底。返回是否
    已点击。仅在预期窗口内被 watch_loop 调用（不做空闲轮询）。

    与巫医一致走 dialog_ocr_skip 模板门：高性能模式下对话框模板未命中
    即跳过对话区 OCR（标准对话框边框必命中）；模板门漏检由任务侧 12s
    超时兜底自点覆盖（兜底路径直接 OCR，不再过模板门）。
    """
    global _repair_option_missing_warned
    from . import repair  # 函数内导入：repair 顶层导入本模块（避免循环依赖）
    if img is None:
        img = win.capture(force_activate=False)
    if img is None:
        return False
    if dialog_common.dialog_ocr_skip(img, win):
        return False  # 高性能+模板未命中：无对话框，跳过修理 OCR
    items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
    if dialog_common.abort_if_kicked(items):
        return False  # 顶号：置中止标志后由主任务线程退出
    spec = repair.match_dialog(items)
    if spec is None:
        _repair_option_missing_warned = False
        return False
    text, option = spec
    pt = _repair_cached_pt(img_np, option)
    if pt is None:
        pt = _find_repair_option(items, img_np, option, img=img)
    if pt is None:
        if not _repair_option_missing_warned:
            log(f"[战斗] 修理对话框出现，但未识别到「{option}」选项", "WARN")
            _repair_option_missing_warned = True
        return False
    human_click(win, pt[0], pt[1])
    log(f"[战斗] 修理对话框：已点击「{option}」 @ ({pt[0]},{pt[1]})"
        f"（弹窗: {text[:6]}…）", "SYS")
    record_repair_option_pos(pt, option)  # 组号队员 pass 直点复用 + 任务侧信号
    move_away(win)  # 悬停会让选项变色（切队员 Tab 后干扰绿字判定）
    _repair_option_missing_warned = False
    return True


def _wuyi_check_interval(now, last_battle_end_at, expected_at):
    """巫医检查节奏：战后高发窗口或主流程 NPC 预期窗口内 2s，否则 10s 兜底。

    预期窗口（wuyi_expected_at 之后 WUYI_EXPECT_WINDOW 秒）：主流程点击
    NPC 后对话框即将出现，10s 空闲节奏的相位不巧时会错过流程 8s 等待
    上限、被迫兜底自点（2026-10-29 日志 10:58 教训）。
    非队长保持模式（wuyi_fast_idle=True）：空闲节奏提升到 2s——队伍
    共享巫医对话框随队长走远关闭，10s 节奏点击失效（2026-10-30 实测）。
    纯函数便于单测。
    """
    if now - last_battle_end_at < WUYI_POST_BATTLE_WINDOW \
            or now - expected_at < WUYI_EXPECT_WINDOW:
        return WUYI_CHECK_INTERVAL
    if wuyi_fast_idle:
        return WUYI_CHECK_INTERVAL
    return WUYI_IDLE_CHECK_INTERVAL


def _handle_hezi(win, bgr=None):
    """修罗/五倍/仅战斗盒子：不在战斗时若出现福源广泽盒，点击「我需要」。

    开关规则：仅修罗/五倍/仅战斗模式执行；抢盒子开关只在**非队长**时
    生效，是队长则**一定抢**（队长规则优先）。身份以最近一次队伍检查
    结果为准（team.known_leader：开队伍检查时 check_team_min 更新；关闭
    检查队伍时任务寻路/领取成功即记队长）。仅战斗模式不做身份判定
    （known_leader 恒为未知），完全由「仅战斗-自动抢盒子」开关决定，
    默认关闭（跟队时不抢，队长侧操作不受干扰）。
    性能（见 CLAUDE.md 性能规则）：5 秒节奏单帧检查；两段匹配——先
    盒子后按钮，按钮只有盒子命中才匹配；点击后冷却防重复。
    bgr 传入时复用轮询帧（watch_loop 单帧复用），不再二次截窗。
    盒子出现位置暂未标定条带（素材为裁剪图无绝对坐标），全帧匹配
    单模板 ~27ms/次（5 秒节奏占空比 <1%）；后续拿到窗口内位置后
    可收紧为条带匹配。
    """
    mode = current_task_mode()  # 当前任务模式（多任务顺序执行时由主循环切换）
    if mode == "修罗":
        enabled = load_xiuluo_hezi()
    elif mode == "五倍":
        enabled = load_wubei_hezi()
    elif mode == BATTLE_ONLY_MODE:
        enabled = load_battle_only_hezi()
    else:
        return False
    if not (team.known_leader() is True or enabled):
        return False  # 非队长/身份未知且开关关闭：不抢
    if bgr is None:
        bgr = win.capture(force_activate=False, format=WindowCaptureFormat.OPENCV)
    if bgr is None:
        return False
    box_pt = game_map.match_frame_np(bgr, XIULUO_HEZI_ICON, fallback=False)
    if box_pt is None:
        return False
    # 按钮小（82x26），用户要求 0.92 以上才点，防误点
    btn_pt = game_map.match_frame_np(bgr, XIULUO_HEZI_WOXUYAO_ICON,
                                     threshold=XIULUO_HEZI_WOXUYAO_THRESHOLD,
                                     fallback=False)
    if btn_pt is None:
        log("[战斗] 修罗盒子出现，但未识别到「我需要」按钮", "WARN")
        return False
    human_click(win, btn_pt[0], btn_pt[1])
    log(f"[战斗] 修罗盒子：已点击「我需要」 @ ({btn_pt[0]},{btn_pt[1]})", "SYS")
    return True


def _fuben_ready_enabled(bgr, pt):
    """按钮是否处于可点击态（绿框）：ROI 内 G-R>10 像素占比达阈值。

    实机两态：等待确认中按钮为绿框（可点击，绿像占比 0.286~0.338）；
    全部已确认后按钮置灰（不可点击，占比 0.0）。人悬停可能使单按钮
    变色，调用方对同意/拒绝两处取或。
    """
    h, w = bgr.shape[:2]
    x, y = int(pt[0]), int(pt[1])
    hw, hh = FUBEN_READY_BUTTON_HALF
    l, r = max(0, x - hw), min(w, x + hw)
    t, b = max(0, y - hh), min(h, y + hh)
    if r - l < 8 or b - t < 8:
        return False
    roi = bgr[t:b, l:r]
    g = roi[:, :, 1].astype(np.int16)
    rr = roi[:, :, 2].astype(np.int16)
    green = ((g - rr) > 10) & (g > 80)
    return float(green.mean()) >= FUBEN_READY_ENABLED_GREEN_RATIO


def _handle_fuben_ready(win, bgr=None, allow_full=True):
    """仅战斗「副本自动同意」：副本准备对话框出现时点击「同意」。

    开关：仅战斗模式 + 「副本自动同意」开关（仅战斗设置，默认关闭）。
    判定：竖排「准备」标题牌模板命中（首选条带 ~2.6ms；带区未命中且
    allow_full 时全帧兜底 ~82ms，调用方按 FULL_CHECK_INTERVAL 限频）→
    底部按钮条带双模板取分：「同意」命中即点其中心；「同意」因悬停
    高亮变色失配而「拒绝」仍命中时，按实测同排固定间距（同意在拒绝
    左侧 187px）推算同意位置；两者都未命中只告警不点击（防误点）。
    点击前校验按钮绿框可点击态：点击后还需等所有队友同意，面板可能
    继续停留几十秒，但本角色确认后按钮即置灰（实测可点绿框/已确认
    灰框，绿像占比 0.29 vs 0.0），置灰即跳过、不依赖观察面板消失复位；
    面板关闭后新弹窗若很快（甚至 1s 内）出现，按钮恢复绿框，下一轮
    检查直接点击（不受上次点击残留状态影响）。同意/拒绝两处取或，防
    悬停导致单按钮变色误判。
    bgr 传入时复用 watch_loop 轮询帧（不二次截窗），返回是否已点击。
    """
    global _fuben_ready_warned, _fuben_ready_disabled_logged
    if current_task_mode() != BATTLE_ONLY_MODE \
            or not load_battle_only_fuben_agree():
        return False
    if bgr is None:
        bgr = win.capture(force_activate=False,
                          format=WindowCaptureFormat.OPENCV)
    if bgr is None:
        return False
    title_pt = game_map.match_frame_np(
        bgr, FUBEN_READY_TITLE_ICON, threshold=FUBEN_READY_TITLE_THRESHOLD,
        region=FUBEN_READY_TITLE_BAND, fallback=False)
    if title_pt is None and allow_full:
        title_pt = game_map.match_frame_np(
            bgr, FUBEN_READY_TITLE_ICON,
            threshold=FUBEN_READY_TITLE_THRESHOLD, region=None, fallback=False)
    if title_pt is None:
        _fuben_ready_warned = False
        _fuben_ready_disabled_logged = False
        return False
    res = game_map.best_match_multi_np(
        bgr, [FUBEN_READY_AGREE_ICON, FUBEN_READY_REFUSE_ICON],
        region=FUBEN_READY_BUTTON_BAND)
    agree_score, agree_pt = res[FUBEN_READY_AGREE_ICON]
    refuse_score, refuse_pt = res[FUBEN_READY_REFUSE_ICON]
    pt = None
    if agree_score >= FUBEN_READY_BUTTON_THRESHOLD:
        # 双模板同场确认：拒绝按钮也须在场且「同意」须位于其左侧（相似
        # 按钮互匹配 0.784，双模板 + 左右关系防把拒绝误当同意点击）
        if refuse_score < FUBEN_READY_BUTTON_THRESHOLD \
                or agree_pt[0] < refuse_pt[0]:
            pt = agree_pt
    elif refuse_score >= FUBEN_READY_BUTTON_THRESHOLD:
        # 「同意」悬停高亮变色（模拟黄字 0.64）致模板失配：「拒绝」仍可
        # 定位，按同排固定间距左移推算同意中心
        pt = (refuse_pt[0] - FUBEN_READY_BUTTON_GAP, refuse_pt[1])
    if pt is None:
        if not _fuben_ready_warned:
            log("[战斗] 副本准备对话框出现，但未识别到「同意」按钮"
                f"（同意 {agree_score:.2f} / 拒绝 {refuse_score:.2f}），"
                "本次不点击", "WARN")
            _fuben_ready_warned = True
        return False
    if not (_fuben_ready_enabled(bgr, pt)
            or _fuben_ready_enabled(
                bgr, (pt[0] + FUBEN_READY_BUTTON_GAP, pt[1]))):
        if not _fuben_ready_disabled_logged:
            log("[战斗] 副本准备对话框：同意按钮置灰（已确认/暂不可点），"
                "跳过", "INFO")
            _fuben_ready_disabled_logged = True
        return False
    human_click(win, pt[0], pt[1])
    log(f"[战斗] 副本准备对话框：已点击「同意」 @ ({pt[0]},{pt[1]})", "SYS")
    _fuben_ready_warned = False
    _fuben_ready_disabled_logged = False
    return True


def _member_auto_pass_hook(win, wait_auto, act_configured=False):
    """组号模式：队长点完自动后遍历队员 Tab（仅激活时执行）。

    队员与队长同场战斗，但 pass 要逐个切 Tab，只能按节奏触发：首场
    wait_auto=5s 等操作条；每 5 场例行 wait_auto=1s 多半已挂自动跳过
    （队员同步保持每 5 场一次，不随队长侧提高）。
    act_configured=True（首场/重做操作成功的场次）：确认在队伍中的队员
    按账号配置执行战斗动作（仅此一场）；每 5 场例行不执行（动作设置
    一次后由游戏自动方案重复执行）。任何异常只记日志，不影响战斗
    监控主循环。
    """
    try:
        if tab_group.active():
            tab_group.member_auto_pass(win, wait_auto,
                                       act_configured=act_configured)
    except Exception as e:
        log(f"[战斗] 组号队员自动 pass 异常: {e}", "WARN")


def _auto_panel_visible(img):
    """单帧判定自动面板是否在场（「取消」/「自动」两个绿字链接任一命中）。

    面板可被拖动到任意位置（2026-11-29 用户提示）：先搜面板首选条带，
    未命中再全帧；全帧用形状校验版匹配——纯覆盖率会把右上绿色血条
    当成「取消」（实机覆盖率 0.992），形状校验后拒掉（真链接 0.000、
    血条 0.099）。img 为 BGR 帧。
    """
    for icon in (AUTO_CANCEL_ICON, AUTO_RESUME_ICON):
        score, _pt = game_map.match_green_link_shaped_np(
            img, icon, region=AUTO_PANEL_BAND)
        if score >= AUTO_LINK_THRESHOLD:
            return True
        score, _pt = game_map.match_green_link_shaped_np(img, icon)
        if score >= AUTO_LINK_THRESHOLD:
            return True
    return False


def _probe_auto_active(win):
    """进场探测是否处于自动战斗（看自动面板两个绿字链接，位置无关）。

    返回 True（任一链接在场 = 自动中）/ False（连续
    AUTO_STATE_PROBE_MISS_POLLS 轮询都没命中 = 未在自动战斗）/ None
    （战斗结束/截图失败未判定，走旧兜底）。
    面板短暂闪烁（战斗过渡帧实测覆盖率会落到 0.2）由连续未命中计数
    过滤，不会把自动中误判成未自动。
    """
    deadline = time.time() + AUTO_STATE_PROBE_TIMEOUT
    misses = 0
    out_polls = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False,
                          format=WindowCaptureFormat.OPENCV)
        if img is None:
            time.sleep(BAR_POLL_INTERVAL)
            continue
        if is_in_battle_frame(img):
            out_polls = 0
        else:
            out_polls += 1
            if out_polls >= BATTLE_CONFIRM_POLLS:
                return None
        if _auto_panel_visible(img):
            return True
        misses += 1
        if misses >= AUTO_STATE_PROBE_MISS_POLLS:
            return False
        time.sleep(BAR_POLL_INTERVAL)
    return None


def _subsequent_battle_entry(win, battle_no, pending_auto):
    """后续场次（非第 1 场、无专属计划）进场调度，返回新的 pending_auto。

    进场先探测自动面板（「取消」/「自动」两个绿字链接任一在场 = 自动中，
    两个都没命中 = 未在自动战斗；面板可拖动，位置无关）：
    - 已在自动战斗：不重做操作（2026-11-29 用户规则：自动方案由第 1 场
      手动操作写入，按回合重复执行）。每 5 场例行（第 6/11/16… 场，
      battle_no % AUTO_REASSERT_EVERY == 1）点一次自动刷新剩余回合，
      随后同步组号队员；首场未挂上自动的顺带补一次队员配置动作。
    - 未在自动战斗：按战斗设置重新执行人物/召唤兽操作并点自动（与第
      1 场同流程；handle_battle 内点自动会把剩余回合数刷新回上限——
      游戏自动约 25 回合，耗尽后自动结束转手动）。成功后组号队员补
      执行一次配置动作（与队长对称）。本场即使命中每 5 场例行也只走
      重做路径、不叠加例行点击（2026-11-30 用户规则：重做路径内部
      已点自动）。
    - 未判定（战斗结束/截图失败）：走旧兜底——每 5 场/首场补挂时点
      一次自动，不重做操作。
    """
    state = _probe_auto_active(win)
    if state is False:
        log("[战斗] 未处于自动战斗，按战斗设置重新执行人物/召唤兽操作", "SYS")
        result = handle_battle(win)
        if result == "auto_ok":
            _member_auto_pass_hook(win, wait_auto=True, act_configured=True)
            return False
        log("[战斗] 重新操作后仍未挂上自动，下一场继续检测", "WARN")
        return True
    _click_famen(win)  # 法门：每场第 1 回合点一次（未自动时由 handle_battle 内处理）
    if state is True:
        if battle_no % AUTO_REASSERT_EVERY == 1:
            # 每 5 场例行：点一次自动刷新剩余回合（未自动已在上面优先
            # 重做，绝不与本例行叠加）；随后切队员同步（2026-11-30）
            _click_auto_once(win, tag="每 5 场例行")
            _member_auto_pass_hook(win, wait_auto=False)
        elif pending_auto:
            # 首场队员配置动作被跳过（队长自动未点成）：本场自动已确认，
            # 补执行一次队员配置动作
            _member_auto_pass_hook(win, wait_auto=True, act_configured=True)
        return False
    # 状态未判定：旧兜底（每 5 场例行/首场补挂时点一次自动）
    if battle_no % AUTO_REASSERT_EVERY == 1:
        if _click_auto_once(win):
            _member_auto_pass_hook(win, wait_auto=False)
    elif pending_auto:
        if _click_auto_once(win):
            _member_auto_pass_hook(win, wait_auto=True, act_configured=True)
    return False


def _end_poll_advance(in_battle, battle_frame, pos_readable, battle_elapsed,
                      out_polls, coords_veto=False, absent_for=0.0):
    """单轮询战斗结束证据推进（纯函数，watch_loop 调用，便于单测）。

    返回 (out_polls, ended)：
    - 未在战斗：清零（战斗外/开场帧不得累积结束证据）
    - 坐标可读且进场满 BATTLE_END_POS_AFTER（任一帧型）：累积坐标证据，
      连续 BATTLE_END_POS_POLLS 轮询确认结束——坐标可读即战斗实质结束。
      实测模板与坐标几乎同时恢复（2026-11-06：坐标恢复后模板路径仍要
      4 轮询约 2.5~3s 才确认），坐标证据把确认缩短到 2 轮询约 1s；
      同时覆盖「胜利画面残留横幅仍匹配战斗模板」的设备形态（战斗帧
      坐标可读同样累积）
    - 其余（坐标不可读）：战斗帧清零，非战斗帧累积模板证据，连续
      BATTLE_END_CONFIRM_POLLS 轮询确认结束（防回合间隙误判——回合
      变化时场景不恢复，坐标信号天然免疫）。凑满确认轮数后还须过坐标
      否决 coords_veto：本帧坐标不可读（战斗场景仍在）且无战斗 UI 持续
      absent_for 未满 BATTLE_END_ABSENT_CAP 时不确认结束——2026-12-30
      捕捉环提交动作后约 4s 无 UI 过渡帧误判结束教训
    """
    if not in_battle:
        return 0, False
    if pos_readable and battle_elapsed >= BATTLE_END_POS_AFTER:
        out_polls += 1
        return out_polls, out_polls >= BATTLE_END_POS_POLLS
    if battle_frame:
        return 0, False
    out_polls += 1
    if out_polls < BATTLE_END_CONFIRM_POLLS:
        return out_polls, False
    if coords_veto and absent_for < BATTLE_END_ABSENT_CAP:
        return out_polls, False  # 坐标否决：战斗场景仍在，不判结束
    return out_polls, True


def watch_loop(win):
    """战斗监控线程入口：轮询战斗状态，按场次调度战斗操作。

    场次规则（不在战斗 → 进入战斗 → 战斗结束算一场战斗，回合变化不算；
    进入与结束均连续两次轮询确认，防战斗开场抖动与回合间隙误判）：
    - 第 1 场：handle_battle 按配置操作，操作完成后点击自动
    - 其余场次：进场探测自动面板，未在自动战斗时按战斗设置重做操作
      并点自动（见 _subsequent_battle_entry）
    每场战斗结束后检查血蓝条回满，并立即检查巫医对话框；
    非战斗时周期性检查巫医对话框（召唤兽受伤弹出的医治对话框）、
    修理对话框、抢盒子与仅战斗「副本自动同意」（副本准备对话框点「同意」）。
    组号模式：队长点完自动后遍历队员 Tab 点自动（_member_auto_pass_hook）；
    任务线程发起 pass 期间（tab_group.pass_active）跳过本轮全部处理——
    屏幕上可能是队员 Tab，误处理会点错账号。
    """
    global _watch_in_battle
    log("[战斗] 战斗监控已启动", "SYS")
    battle_no = 0          # 本场次计数（第 1 场按配置操作）
    in_battle = False      # 已确认的战斗状态
    in_polls = 0           # 连续在战斗的轮询数（进入确认）
    out_polls = 0          # 连续不在战斗的轮询数（结束确认）
    pending_auto = False   # 首场结束仍未挂上自动 → 下一场进场补点一次
    last_wuyi_check = 0.0  # 上次巫医对话框检查时间
    wuyi_click_at = 0.0    # 上次点击巫医选项时间（冷却）
    last_battle_end_at = 0.0  # 上次战斗结束时间（巫医弹窗高发窗口起点）
    last_hezi_check = 0.0  # 上次修罗盒子检查时间
    hezi_click_at = 0.0    # 上次点击「我需要」时间（冷却）
    last_repair_check = 0.0  # 上次修理对话框检查时间（仅预期窗口内）
    repair_click_at = 0.0    # 上次点击修理选项时间（冷却）
    last_fuben_check = 0.0   # 上次副本准备对话框检查时间
    fuben_click_at = 0.0     # 上次点击「同意」时间（冷却）
    last_fuben_full_check = 0.0  # 上次标题牌全帧兜底时间（限频）
    battle_enter_at = 0.0  # 本场战斗进场时刻（坐标快速结束信号的启用门）
    battle_absent_since = 0.0  # 连续无战斗 UI 帧起点（坐标否决硬上限计时）
    pos_hold = False       # 坐标路径结束确认后置位：先见一帧非战斗画面才允许
                           # 重新进入判定（胜利画面残留回合横幅可能仍匹配战斗
                           # 模板，防把残留横幅误判成新战斗开场）
    bars_pending = False   # 坐标路径结束时血蓝检查延后到首个场景帧执行
    while True:
        try:
            # 会话级中止（顶号等）：检测点已置标志，战斗线程自行退出，
            # 主任务线程下一轮询 raise_if_aborted 抛 SessionAbort
            if session_abort_reason():
                log("[战斗] 会话已中止（顶号），战斗监控退出", "WARN")
                break
            if tab_group.pass_active:
                # 任务线程的 pass 进行中：跳过本轮处理（屏幕是队员 Tab）
                time.sleep(WATCH_POLL_INTERVAL)
                continue
            if not tab_group.on_leader_screen(win):
                # 用户手动切到队员 Tab（2026-11-13 用户实机）：队员屏的
                # 战斗/对话框判定都不是本任务的（可能误判战斗结束、把
                # 队员的巫医/修理对话框当队长的处理），跳过本轮，切回
                # 队长 Tab 后自动继续。pass 切回队长失败残留（2026-12-31
                # 修罗实机）是程序自己切走的，主动尝试切回（含静默点击
                # 兜底通道）；用户手动切走仍只等待，不抢操作。
                if tab_group.stray_off_leader():
                    tab_group.ensure_leader_tab(win)
                tab_group.note_off_leader("[战斗] ")
                time.sleep(WATCH_POLL_INTERVAL)
                continue
            # 每轮询只截一帧（性能规则 1）：PIL 帧供巫医 OCR/差分（绿字
            # 判定必须 RGB），转 BGR 供模板匹配——与 OPENCV 格式截帧
            # 同像素同转换（docs/performance.md 实测），截帧失败本轮
            # 全部检查跳过（最坏推迟 0.5s，无正确性影响）
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(WATCH_POLL_INTERVAL)
                continue
            bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
            battle_frame = is_in_battle_frame(bgr)
            # 坐标快速结束信号（2026-11-06 实测）：战斗实际结束后场景
            # （地图坐标）与战斗 UI 模板几乎同时恢复，坐标可读即战斗
            # 实质结束。战斗中每轮询复用本帧 OCR 地图位置区域（区域
            # OCR 约 0.1s；进场 10s 内跳过，防过渡帧把开场误判成结束）
            now_poll = time.time()
            elapsed = now_poll - battle_enter_at
            pos_readable = False
            if in_battle and elapsed >= BATTLE_END_POS_AFTER:
                pos_readable = game_map.read_map_position(win, img=img) is not None
            if not in_battle or battle_frame:
                battle_absent_since = 0.0
            elif not battle_absent_since:
                battle_absent_since = now_poll
            absent_for = (now_poll - battle_absent_since
                          if battle_absent_since else 0.0)
            # 模板路径凑满确认轮数时补坐标否决（2026-12-30 捕捉环 4s 无 UI
            # 过渡帧误判结束教训）：战斗场景坐标不可读→不判结束。进场满 10s
            # 时本帧坐标已读（pos_readable=False 即不可读），不重复 OCR
            coords_veto = False
            if in_battle and not battle_frame and not pos_readable \
                    and out_polls + 1 >= BATTLE_END_CONFIRM_POLLS:
                coords_veto = (True if elapsed >= BATTLE_END_POS_AFTER
                               else not _frame_coords_readable(win, img))
            out_polls, ended = _end_poll_advance(
                in_battle, battle_frame, pos_readable, elapsed, out_polls,
                coords_veto=coords_veto, absent_for=absent_for)
            if battle_frame:
                if not in_battle and not pos_hold:
                    in_polls += 1
                    if in_polls >= BATTLE_CONFIRM_POLLS:  # 连续两轮确认进入
                        in_battle = True
                        _watch_in_battle = True  # 任务侧共享状态
                        battle_no += 1
                        battle_enter_at = time.time()  # 坐标快速结束信号启用门起点
                        from . import repair  # 函数内导入：避免顶层循环依赖
                        repair.record_battle(win)  # 今日修理计数（按任务模式、自然日）
                        debug_overlay.set_battle(battle_no)  # 调试悬浮层场次
                        debug_overlay.set_phase(f"战斗中 · 第 {battle_no} 场")  # 看板阶段
                        log(f"[战斗] 第 {battle_no} 场战斗开始", "SYS")
                        plan = _battle_plan
                        if plan is not None:
                            # 任务专属战斗计划（捕捉类环，见 set_battle_plan）：
                            # 计划接管本场，不点自动/法门（计划自带逐回合动作）。
                            # 计划里取消了自动战斗（防自动抢先打死宝宝），
                            # 置 pending_auto 让下一场常规战斗补挂自动。
                            _run_battle_plan(win, plan)
                            pending_auto = True
                        elif battle_no == 1:
                            result = handle_battle(win)  # 首场：按配置操作后点击自动
                            pending_auto = (result != "auto_ok")
                            if pending_auto:
                                log("[战斗] 首场结束未挂上自动，下一场进场补点一次", "WARN")
                            else:
                                # 首场：队员按账号配置执行战斗动作后点自动
                                # （与队长对称，仅此一场）
                                _member_auto_pass_hook(win, wait_auto=True,
                                                       act_configured=True)
                        else:
                            # 后续场次：探测自动面板，未在自动战斗时
                            # 按战斗设置重做人物/召唤兽操作并点自动
                            pending_auto = _subsequent_battle_entry(
                                win, battle_no, pending_auto)
            else:
                in_polls = 0
                pos_hold = False  # 坐标路径结束后首帧非战斗画面：允许重新进入判定
            if ended:
                in_battle = False
                _watch_in_battle = False  # 任务侧共享状态
                pos_hold = True  # 见声明注释：胜利画面残留横幅防误判新战斗
                debug_overlay.set_phase("")  # 出战斗清阶段：看板回退「执行中」，待任务模块写下一阶段（防战后陈旧显示「战斗中」）
                # 结束信号来源标注：坐标路径确认的轮询坐标必可读，模板
                # 路径确认的轮询坐标不可读（可读时坐标分支先到先确认）——
                # 后缀用于验证坐标快速信号是否生效
                log(f"[战斗] 第 {battle_no} 场战斗结束"
                    + ("（坐标信号）" if pos_readable else ""), "SYS")
                # 战后补血蓝受通用设置开关门控（默认开）：关闭时
                # 不检测血蓝条、不自动右键回满。模板路径结束帧即场景帧
                # 直接查；坐标路径结束帧是胜利画面（血蓝条不渲染），
                # 延后到首个非战斗帧（bars_pending）
                if battle_frame:
                    bars_pending = True
                elif load_auto_refill():
                    status_bars.check_all_bars(win)
                    debug_overlay.set_bars(status_bars.last_summary())  # 悬浮层血蓝摘要
                # 战后立即检查：先补血蓝（上一步），再巫医对话框/修罗盒子
                last_wuyi_check = 0.0
                last_battle_end_at = time.time()  # 巫医弹窗高发窗口起点
                last_hezi_check = 0.0
            if not battle_frame or ended:
                # 坐标路径延后的血蓝检查：首个场景帧执行（血蓝条只在
                # 场景渲染，胜利画面读会误报「未检测到填充」）
                if bars_pending and not battle_frame:
                    bars_pending = False
                    if load_auto_refill():
                        status_bars.check_all_bars(win)
                        debug_overlay.set_bars(status_bars.last_summary())
                now = time.time()
                # 洛阳城修理弹窗兜底（2026-12-01 用户规则：修理只可能发生
                # 在洛阳城）：城市内不刷战斗、无巫医弹窗，仅战斗等无任务
                # 流程的窗口没有 repair_expected_at，靠归队轮询写入的位置
                # 缓存识别洛阳城后按 2s 节奏检查修理弹窗，抢在队长离开
                # （队员跟走即关框）前点掉选项。
                luoyang = in_luoyang_recent()
                if luoyang \
                        and now - last_repair_check >= REPAIR_CHECK_INTERVAL:
                    last_repair_check = now
                    if now - repair_click_at >= REPAIR_CLICK_COOLDOWN \
                            and _handle_repair_dialog(win, img=img):
                        repair_click_at = now
                # 巫医检查节奏：战斗结束后高发窗口内 2s（5s 教训：弹窗等
                # 久人物走远即关闭），主流程点 NPC 后预期窗口内同样 2s，
                # 窗口外 10s 兜底（弹窗仅在战斗结束/巫医 NPC 对话出现，
                # NPC 场景人物静止无走远关闭问题）
                wuyi_interval = _wuyi_check_interval(now, last_battle_end_at,
                                                     wuyi_expected_at)
                # 窗口期标志：战后高发/主流程预期窗口内检查不受 OCR
                # 降级影响（非队长空闲节奏的 2s 检查才是降级对象）
                wuyi_in_window = (now - last_battle_end_at < WUYI_POST_BATTLE_WINDOW
                                  or now - wuyi_expected_at < WUYI_EXPECT_WINDOW)
                if now - last_wuyi_check >= wuyi_interval:
                    last_wuyi_check = now
                    if now - wuyi_click_at >= WUYI_RETRY_COOLDOWN \
                            and _handle_wuyi_dialog(win, img=img,
                                                    idle=wuyi_fast_idle
                                                    and not wuyi_in_window):
                        wuyi_click_at = now
                if now - last_hezi_check >= XIULUO_HEZI_CHECK_INTERVAL:
                    last_hezi_check = now
                    if now - hezi_click_at >= XIULUO_HEZI_RETRY_COOLDOWN \
                            and _handle_hezi(win, bgr=bgr):
                        hezi_click_at = now
                # 副本准备对话框（仅战斗「副本自动同意」）：1s 节奏条带匹配，
                # 带区未命中按 FULL_CHECK_INTERVAL 限频全帧兜底（规则 3）
                if now - last_fuben_check >= FUBEN_READY_CHECK_INTERVAL:
                    last_fuben_check = now
                    if now - fuben_click_at >= FUBEN_READY_CLICK_COOLDOWN:
                        allow_full = (
                            now - last_fuben_full_check >= FULL_CHECK_INTERVAL)
                        if allow_full:
                            last_fuben_full_check = now
                        if _handle_fuben_ready(win, bgr=bgr,
                                               allow_full=allow_full):
                            fuben_click_at = now
                # 修理对话框：任务侧点击修理 NPC 后的预期窗口内检查（洛阳
                # 城分支已按 2s 节奏覆盖时跳过，避免同帧重复 OCR；位置缓存
                # 过期/非洛阳场景仍走本兜底窗口）
                if not luoyang \
                        and now - repair_expected_at < REPAIR_EXPECT_WINDOW \
                        and now - last_repair_check >= REPAIR_CHECK_INTERVAL:
                    last_repair_check = now
                    if now - repair_click_at >= REPAIR_CLICK_COOLDOWN \
                            and _handle_repair_dialog(win, img=img):
                        repair_click_at = now
        except UserAbort as e:
            log(f"[战斗] {e}，战斗监控退出", "WARN")
            break
        except Exception as e:
            log(f"[战斗] 监控异常: {e}", "WARN")
        time.sleep(WATCH_POLL_INTERVAL)
