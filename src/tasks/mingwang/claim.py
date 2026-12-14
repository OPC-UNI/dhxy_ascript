"""名望·领取入口链 / 山河名望面板 / 任务栏刷新 / 领取后对话框。

从原 tasks/mingwang.py 拆出（2026-12-13）：常量、时序与轮询顺序逐字
沿用，仅按子任务边界搬迁。
"""
import re
import time

import numpy as np

from ...core.app_utils import log, human_click, norm_text
from ...core import app_utils
from ...core import debug_overlay
from ...device import map as game_map
from ...device.map import bgr_frame as _bgr_frame
from ...device import task_tracker
from ...device.battle import is_in_battle, is_in_battle_frame
from ...device.dialog_common import (_click_green_option_once,
                                     _dialog_text_present,
                                     _fuzzy_contains,
                                     clear_blocking_dialog,
                                     dialog_frame_score,
                                     close_scene_panels,
                                     green_option_row_present,
                                     StoryDialogDismisser,
                                     DIALOG_FRAME_THRESHOLD)
from .common import TASK_TITLE
from .dialogs import _click_known_dialog_option

# ---- 领取点（种族 → 地图 / 黄色任务 NPC 名配置） ----
# 名望唯一领取路线（用户 2026-11-16 规则：移除小地图快捷开关，一律走
# 小地图快捷领取；旧「坐标寻路 + NPC 模板点击」路线已删除——模板会被
# 玩家/对话框/摊位遮挡，是用户反馈的明显缺陷）：打开种族地图小地图
# （已在该地图直接开，否则经世界地图 → 点击种族地图标签）→ 勾选底部
# 「任务」筛选 → 点击地图上**固定位置**的黄色任务 NPC 名（魔族 逆天魔 /
# 仙族 武尊神 / 鬼族 谛听）→ 游戏自动寻路/传送，到达后自动打开 NPC
# 对话框 → 直接点绿色选项「开启山河名望志」（鬼族谛听无对话框，到达
# 即直接弹出领取面板）。
# 通用能力（开小地图/任务筛选/点击固定点）下沉到 device/map.py 的
# minimap_quick_navigate，供其他任务复用；本模块只保留种族场景的
# **绝对坐标**标定（CLAIM_POINTS 的 map_filter_pos / map_label_pos——
# 小地图窗口位置固定，即使被拖走下次打开也恢复默认位置，不做窗口锚点
# 相对换算，用户 2026-11-16 规则）。
CLAIM_POINTS = {
    "魔族": {
        "map": "大唐边境",  # 世界地图标签统一由 map.WORLD_MAP_LABELS 维护
        "npc_name": "逆天魔",
        # 小地图「任务」勾选框 / 黄字「逆天魔」点击点（绝对坐标，
        # 2026-11-16 16:38/16:39 实机日志实测值；窗口位置固定）
        "map_filter_pos": (501, 665),
        "map_label_pos": (989, 380),
    },
    "仙族": {
        "map": "天宫",
        "npc_name": "武尊神",
        # 小地图「任务」勾选框 / 黄字「武尊神」点击点（绝对坐标：
        # 勾选框按天宫锚点 (991,217) 标定换算，黄字为 17:06 实机日志
        # 实测值；窗口位置固定）
        "map_filter_pos": (599, 668),
        "map_label_pos": (821, 368),
    },
    "鬼族": {
        "map": "地府",
        "npc_name": "谛听",
        # 2026-12-07 实机标定（世界地图点「地府」标签打开场景地图）：
        # 底部筛选行 5 框按 x 排序为 全部/传送/普通/任务/商业，「任务」
        # 勾选框中心 (563,667)（模板定位实测；同帧勾选态白像素复检）；
        # 黄字「谛听」OCR 框 [507,517,537,536] → 点击中心 (522,527)。
        # 小地图窗口位置固定（被拖走重开也回默认位置），直接存绝对坐标。
        "map_filter_pos": (563, 667),
        "map_label_pos": (522, 527),
    },
}
# 种族 → 领取点描述（日志/诊断文案）
CLAIM_LOCATIONS = {
    race: f"{c['map']} {c['npc_name']}"
    for race, c in CLAIM_POINTS.items()
}
CLAIM_DIALOG_OPTION = "开启山河名望志"    # 领取对话框绿色选项（2026-11-10 实机日志 OCR 原文）
CLAIM_SHANHE_ICON = "mingwang_shanhemingwang.png"  # 山河名望入口（21.png，43x154）
CLAIM_SHANHE_THRESHOLD = 0.8           # 入口竖牌匹配阈值（静态 UI）
OPTION_CLICK_RETRY_INTERVAL = 3.0      # 同一选项点击后的最短重试间隔（防连点）
# 点击黄色任务 NPC 名后**只点一次**，随后等游戏自动寻路走过去（用户
# 2026-11-16 指正：不要点邻近点重试——第一次点击已开始寻路，重复点击
# 会重新选点/打断寻路；寻路耗时按 120s 超时）。地图窗口不要求立即关闭。
MAP_CLAIM_ARRIVE_TIMEOUT = 120     # 黄字点击后等待自动寻路到达+对话的时限（秒）

# ---- 山河名望任务栏（2026-11-10 实机标定，大唐边境面板打开时截图标定） ----
# 任务栏锚点 = 面板顶部「接取」图标（今日已完成行左侧，用户素材 22.png）
PANEL_MAODIAN_ICON = "mingwang_shanhemingwang_maodian.png"  # 33x35，实机匹配 1.0
PANEL_MAODIAN_THRESHOLD = 0.8
PANEL_JIEQU_ICON = "mingwang_shanhemingwang_jiequ.png"      # 「接取」按钮（60x20，实机 1.0）
PANEL_JIEQU_THRESHOLD = 0.8
# 卡片网格（用户标定卡片 190x154；实机：接取按钮中心 x=487/688/889、
# y=423/584 → 列间距 201、行间距 161，与 190x154 的间隙吻合）。
# 用户口述「3 行 3 列」，实机为 3 列 × 2 行 = 6 格（按实机校正）。
PANEL_CARD_W = 190
PANEL_CARD_H = 154
PANEL_COL_PITCH = 201
PANEL_ROW_PITCH = 161
PANEL_CARD_TOP_GAP = 3      # 第一行卡片顶 = 锚点底 +3（实机：锚点底 287、卡片顶 290）
PANEL_COLS = 3
PANEL_ROWS = 2
PANEL_OPEN_TIMEOUT = 8.0    # 打开面板/等待锚点出现的时限（秒）
CLAIM_VERIFY_TIMEOUT = 6.0  # 点击接取后等待领取确认信号的时限（秒）
CLAIM_DIALOG_TIMEOUT = 8.0  # 领取后等待对话框出现的时限（秒）
TRACK_TASK_TIMEOUT = 12.0   # 领取后等待追踪面板出现「山河名望」的时限（秒）

# ---- 今日任务全部完成（2026-11-15 用户规则）----
# 点击接取后出现「今日还请多加歇息，明日再来吧」= 今日山河名望任务已
# 全部完成：关闭山河名望面板，结束本次任务循环——不计完成次数、不再
# 重试领取（接取按钮仍在，重试只会反复弹同一句提示）。
# 该提示与玄枢轶闻「少侠已经完成5次任务，请明天再来吧」同为**非标准
# 对话框**提示（无标准边框，对话模板门不命中）：须直接 OCR 对话区
# （同 xuanshu 领取校验的 DAILY_LIMIT_TEXT 检测方式），不得加模板门控
# （2026-11-15 用户指正）。匹配走 _dialog_text_present 模糊匹配（抗
# OCR 单字误读/拆行），锚词按游戏原文维护（识别用有辨识度的整句片段，
# 不要用「明日」这类泛词）。
DAILY_FULL_TEXTS = ("今日还请多加歇息", "明日再来吧")

# ---- 任务栏刷新（用户 2026-11-21 规则）----
# 任务栏没有已实现任务时不再直接结束，先刷新卡片任务：每张**未解锁**
# 卡片右上角有刷新按钮（实机 2026-11-21 标定：按钮中心 = 卡片右缘 -17px
# / 顶缘 +24px；模板 mingwang_shanhemingwang_shuaxin 在 5 张可领卡上均
# 命中 1.000、未解锁卡 0.371、噪声帧 0.155，阈值 0.9 余量充足）。点击
# **只重掷该卡**（用户确认），随后重新识别全部卡片，出现已实现任务即
# 返回领取。刷新次数每角色每天最多 3 次，面板顶部「任务已刷新：X/3」
# 是权威计数（实机 OCR 置信度 1.000/置信度 0.999 两次读取均稳定）。
# 次数用尽仍无已实现任务：写入当天「无支持任务」状态，**下次任务启动
# 直接跳过名望领取**（用户规则：即使未完成配置的 5 次也不再空跑）；
# 若刷新后出现过已实现任务并完成，则下一轮照常重新领取/识别——完成
# 后的卡槽会换成新任务，可能又是已实现的（用户明确的歧义解释）。
REFRESH_STATE_KEY = "mingwang_refresh"   # 角色维度当天状态 {"date","used","no_support"}
REFRESH_LIMIT = 3                         # 每角色每天最多刷新次数（游戏规则）
REFRESH_ICON = "mingwang_shanhemingwang_shuaxin.png"  # 卡片右上角刷新按钮（28x28）
REFRESH_THRESHOLD = 0.9                   # 刷新按钮匹配阈值（实机 1.000 / 未解锁 0.371 / 噪声 0.155）
REFRESH_HEADER_WIDTH = 310                # 顶部计数条带宽度（锚点左缘向右，覆盖「任务已刷新：X/3」）
REFRESH_APPLY_TIMEOUT = 4.0               # 点击刷新后等待计数/卡片变化的时限（秒）
REFRESH_APPLY_INTERVAL = 0.6              # 刷新生效轮询间隔（秒）
REFRESH_RESCAN_TIMEOUT = 3.0              # 刷新后重新扫描任务栏的时限（秒）
REFRESH_COUNT_RE = re.compile(            # 顶部计数解析（OCR 原文「任务已刷新：0/3」）
    r"已刷新\s*[：:]?\s*(\d+)\s*[/／]\s*(\d+)")
# 期望领取优先级（高→低）：后续实现各任务执行流程后按该顺序选卡
LEVEL_PRIORITY = ("高级", "中级", "初级")
LEVEL_OCR_ALIASES = str.maketrans({"級": "级"})  # OCR 常把「级」读成繁体「級」
# 已实现识别/领取+执行流程的任务（标题/级别）。任务栏领取时按级别
# 优先级（高级>中级>初级）再按卡片顺序选第一个可用的已实现任务。
# 级别为 None = 不限定级别（按标题匹配任意级别卡片）。
# 仙族「五庄封印」为高级卡片（2026-11-10 用户实机确认）；执行逻辑见
# 五庄封印状态机（追踪双链接 / 坐标稳定到达 / 任务储物格用唤风符）。
# 沙都修罗（高级，2026-11-10 用户流程）：追踪文案含「根据三张蟠桃园
# 残像所示位置」时按五个路点在蟠桃园搜索 NPC 并点击（见下方沙都修罗
# 执行状态机常量）；其余阶段由通用跟踪 + 战斗线程托管。
CLAIM_TASKS = (
    # 魔族
    {"title": "蛟魔复仇", "level": "高级"},
    {"title": "沙海迷踪", "level": "高级"},
    {"title": "蛟魔探秘", "level": "高级"},
    {"title": "天宫奇遇", "level": "高级"},
    {"title": "凿石造像", "level": "中级"},
    {"title": "魔王重聚", "level": "高级"},
    # 仙族
    {"title": "净化水晶", "level": "高级"},
    {"title": "五庄封印", "level": "高级"},
    {"title": "沙都修罗", "level": "高级"},
    # 星魂归位（仙族，2026-11-17 实机全流程）：高级卡片（用户确认）；
    # 执行实现在 minigames/xinghun.py
    {"title": "星魂归位", "level": "高级"},
    # 鬼族
)


# ---- 领取导航前的残留对话框前置门（2026-12-14 用户实机）----
# 上一轮任务完成留下的无选项剧情对话（如五庄封印「正在优哉游哉地使用
# 唤风符……将你吹到了方丈室。」）到下一轮领取开始时仍在场：对话框在场
# 时地图点（自动寻路指令）会被吞掉——黄色任务 NPC 名点击不触发自动
# 寻路，人物原地不动，领取入口链空等满 120s 超时（同一机制实证：五庄
# 封印点封印链接前必须等对话框处理完，「点击链接会被对话框吞掉」）。
# 历史同款：2026-12-12 09:48、2026-12-13 15:30、2026-12-14 08:21 三次，
# 均为「战斗结束 → 任务追踪消失 → 立即接下一轮」的轮次。领取导航前先
# 把无选项剧情对话按文字行推进（复用 StoryDialogDismisser 的站定/绿字
# 选项/文字行守卫）；带绿字选项的对话不自动选择，直接跳过本轮领取
# （fail-fast，避免 120s 空等）。
CLAIM_DIALOG_GATE_TIMEOUT = 8.0    # 残留对话框清理时限（秒，多页剧情含在内）
CLAIM_DIALOG_GATE_POLL = 0.4       # 对话框复检轮询间隔（秒）


def _claim_dialog_gate(win, timeout=CLAIM_DIALOG_GATE_TIMEOUT):
    """领取导航前的对话框前置门：清掉会吞掉自动寻路指令的残留对话。

    无对话框（绝大多数轮次）只付一帧截图 + 模板匹配（~10ms），不打
    日志；有对话框则逐页点文字行推进，关闭后返回可继续领取。
    返回 (是否可继续领取, 描述)。
    """
    dismisser = StoryDialogDismisser()
    deadline = time.time() + timeout
    clicks = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(CLAIM_DIALOG_GATE_POLL)
            continue
        if is_in_battle_frame(img):  # 清场期间开战：交战斗线程，跳过本轮
            return False, "战斗中，跳过本轮小地图快捷领取"
        if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
            if clicks:
                log(f"[名望] 领取前残留剧情对话已推进 {clicks} 屏，"
                    f"继续领取", "SYS")
            return True, "对话框已清理"
        items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        dl, dt = task_tracker.DIALOG_REGION[0], task_tracker.DIALOG_REGION[1]
        region_items = [it for it in items
                        if it[2] >= 0.55 and it[1][0] >= dl and it[1][1] >= dt]
        if green_option_row_present(img_np, region_items):
            return False, ("领取前存在带绿字选项的对话框（不自动选择），"
                           "跳过本轮领取")
        if dismisser.try_dismiss(win, items, img_np, prefix="名望", img=img):
            clicks += 1
            continue
        time.sleep(CLAIM_DIALOG_GATE_POLL)
    return False, (f"领取前残留对话框 {timeout:.0f}s 内未能清理，"
                   f"跳过本轮领取")


def navigate_to_claim_by_map_label(win, claim):
    """小地图快捷领取（名望唯一领取路线）：打开种族地图小地图 → 任务
    筛选 → 点黄色任务 NPC 名 → 取消任务筛选 → 关闭小地图。

    调用 map.minimap_quick_navigate（通用能力已下沉）——已在目标地图时
    直接开小地图，否则经世界地图点种族地图标签；勾选底部「任务」筛选后
    点击固定位置的黄色任务 NPC 名（魔族 逆天魔 / 仙族 武尊神 / 鬼族
    谛听，**绝对坐标**，只点一次），游戏自动寻路/传送并在到达后自动
    打开对话框（鬼族谛听直达领取面板，无对话框）；后续由
    _claim_and_open_panel 等待对话框/面板。旧「坐标寻路 + Alt+4 清屏 +
    NPC 模板点击」路线已移除（用户 2026-11-16 规则：名望一律走小地图
    快捷领取）。
    点击黄字后立即取消「任务」筛选并关闭小地图（2026-11-30 用户规则，
    同 300环领取逻辑，见下方说明）。
    领取导航前先清场残留剧情对话（_claim_dialog_gate）：对话框在场时
    地图点（自动寻路指令）会被吞掉——上一轮任务完成留对话时黄字点击
    不触发寻路、入口链空等 120s（2026-12-12/13/14 三次实机）；带绿字
    选项的对话不自动选择，跳过本轮领取。
    返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本轮小地图快捷领取"
    # 场景前置：清理残留地图/物品栏
    close_scene_panels(win, "名望")
    # 前置门：残留剧情对话会吞掉黄字点击（自动寻路指令），先点文字行
    # 推进关闭再开图（2026-12-14 实机，见上方 CLAIM_DIALOG_GATE_*）
    ok_d, dinfo = _claim_dialog_gate(win)
    if not ok_d:
        return False, dinfo
    ok, info = game_map.minimap_quick_navigate(
        win, claim["map"], claim["map_filter_pos"], claim["map_label_pos"])
    if not ok:
        close_scene_panels(win, "名望", quiet=True)
        return False, info
    # 点击黄字后取消「任务」筛选并关闭小地图（2026-11-30 用户规则，同
    # 300环领取逻辑）：筛选勾选状态会跨开图残留——黄色任务名/任务点会
    # 吃掉后续其它任务开图的普通点位点击，五倍/修罗领取还会因「筛选
    # 勾选/未知」改变自动对话框判定（2026-11-30 日志：首轮勾选后次轮
    # ensure 直接命中已勾选、整段残留）。此时人物已开始自动寻路，取消
    # 勾选/关图不影响寻路；任何失败只告警，不中断领取链。
    ok_u, uinfo = game_map.uncheck_minimap_task_filter(win)
    if not ok_u and "筛选行未识别" in uinfo:
        # 点黄字后游戏可能已自动关图（筛选状态仍残留）：重开一次取消
        ok_m, minfo = game_map.open_mini_map(win)
        if ok_m:
            ok_u, uinfo = game_map.uncheck_minimap_task_filter(win)
        else:
            log(f"[名望] 重开小地图取消「任务」筛选失败：{minfo}", "WARN")
    log(f"[名望] 取消小地图「任务」筛选：{uinfo}",
        "INFO" if ok_u else "WARN")
    ok_c, cinfo = game_map.close_mini_map(win, quiet=True)
    if not ok_c and "关闭失败" in cinfo:
        log(f"[名望] 关闭小地图失败（忽略）：{cinfo}", "WARN")
    log(f"[名望] 小地图快捷领取：{info}，黄色「{claim['npc_name']}」"
        f"已触发自动寻路（超时 {MAP_CLAIM_ARRIVE_TIMEOUT}s）", "SYS")
    return True, info


def _click_claim_option(win, items, img_np):
    """单帧点击领取对话框绿色选项（不使用对话框模板门控）。

    用户 2026-11-10 明确：该对话框不使用对话框门控——本链直接对
    对话区做区域 OCR + 绿字判定，不经过 dialog_ocr_skip/模板门。
    """
    return _click_green_option_once(win, items, img_np,
                                    CLAIM_DIALOG_OPTION, prefix="名望")


def _claim_and_open_panel(win, claim, timeout=None):
    """领取入口链：等自动对话框/面板 → 绿色选项 → 开山河名望面板。

    小地图黄字点击后游戏自动寻路（名望唯一领取路线）：等待期间不点
    NPC、不点屏幕中间（世界点击会取消自动寻路）。每轮询只截一帧
    （战斗判定/面板锚点/入口匹配/对话区 OCR 同帧）；对话框区域直接
    OCR，不使用对话框模板门控（用户要求）。
    面板打开判定每轮都做：魔族/仙族点「开启山河名望志」后面板可能
    直接弹出；**鬼族点击谛听后到达即直接弹出面板（无对话框）**——
    面板锚点出现即成功（2026-12-07 用户规则），不依赖选项点击。
    timeout：整条入口链时限（黄字点击后只需等自动对话框/面板）。
    返回 (是否成功, 描述)。
    """
    if timeout is None:
        timeout = MAP_CLAIM_ARRIVE_TIMEOUT  # 运行时读取，测试可 patch 模块常量
    deadline = time.time() + timeout
    option_click_at = 0.0
    npc_name = claim["npc_name"]
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        bgr = _bgr_frame(img)
        if is_in_battle_frame(bgr):
            time.sleep(2.0)
            continue
        now = time.time()

        # ① 领取面板已打开 → 成功。面板可能在任意时刻直接弹出：
        #    鬼族谛听到达即弹（无对话框），魔族/仙族点选项后也可能
        #    直接弹出（2026-11-16 实机：左缘入口竖牌变成面板标题牌）。
        #    锚点模板在非面板帧实测最高 0.381（阈值 0.8 余量充足）。
        if _find_panel_anchor(bgr) is not None:
            return True, "山河名望任务领取面板已打开"

        # ② 山河名望入口出现（点选项后才会出现）→ 点击打开领取面板。
        #    全帧匹配仅在此阶段（短窗口）执行，不属于常态轮询热路径。
        if option_click_at > 0.0:
            score, pt = game_map.best_match_np(bgr, CLAIM_SHANHE_ICON)
            if score >= CLAIM_SHANHE_THRESHOLD:
                human_click(win, pt[0], pt[1])
                log(f"[名望] 已点击山河名望入口 @({pt[0]},{pt[1]})"
                    f"（匹配 {score:.3f}），任务领取面板已打开", "SYS")
                return True, "已打开山河名望任务领取面板"

        # ③ 领取对话框绿色选项（不使用对话框门控）
        items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if (now - option_click_at >= OPTION_CLICK_RETRY_INTERVAL
                and _click_claim_option(win, items, img_np)):
            option_click_at = now
            log(f"[名望] 已点击「{CLAIM_DIALOG_OPTION}」，等待山河名望入口出现",
                "SYS")
            time.sleep(1.0)  # 等入口渲染（漏渲染时下一轮重试）
            continue
        time.sleep(0.4)
    return False, (f"领取入口链超时（{timeout}s，未等到{npc_name}"
                   f"自动对话框/绿色选项）")


def _find_panel_anchor(bgr):
    """定位山河名望任务栏锚点（面板顶部图标），返回匹配框或 None。"""
    size = game_map.template_size(PANEL_MAODIAN_ICON)
    if size is None:
        return None
    pt = game_map.match_frame_np(bgr, PANEL_MAODIAN_ICON,
                                 threshold=PANEL_MAODIAN_THRESHOLD)
    if pt is None:
        return None
    w, h = size
    l, t = int(pt[0]) - w // 2, int(pt[1]) - h // 2
    return l, t, l + w, t + h


def _card_rects(anchor_rect):
    """按锚点左下角推导 6 个任务卡片矩形（3 列 × 2 行）。

    第一列 left = 锚点 left、第一行 top = 锚点 bottom + PANEL_CARD_TOP_GAP
    （用户规则 + 2026-11-10 实机标定）。返回 [(row, col, (l, t, r, b)), ...]。
    """
    left0, _t, _r, bottom = anchor_rect
    top0 = bottom + PANEL_CARD_TOP_GAP
    cards = []
    for row in range(PANEL_ROWS):
        for col in range(PANEL_COLS):
            l = left0 + col * PANEL_COL_PITCH
            t = top0 + row * PANEL_ROW_PITCH
            cards.append((row, col, (l, t, l + PANEL_CARD_W,
                                     t + PANEL_CARD_H)))
    return cards


def _inside(rect, region):
    """OCR 行矩形是否完全落在区域内。"""
    return (rect[0] >= region[0] and rect[1] >= region[1]
            and rect[2] <= region[2] and rect[3] <= region[3])


def _card_level(items, card_rect):
    """卡片级别：仅认左上角级别标签区（高级/中级/初级，兼容 OCR 读「級」）。

    不能全卡搜索——解锁卡描述「完成本族高级进阶任务」含「高级」，
    会被误判为高级卡（实机卡片 2,2 实测）。
    """
    l, t, _r, _b = card_rect
    tag = (l, t + 2, l + 50, t + 60)
    for txt, rect, score in items:
        if score < 0.55 or not _inside(rect, tag):
            continue
        text = norm_text(txt).translate(LEVEL_OCR_ALIASES)
        for lv in LEVEL_PRIORITY:
            if lv in text:
                return lv
    return None


def _card_title(items, card_rect):
    """卡片标题：级别标签右侧的头部文本行（描述/接取按钮排除）。"""
    l, t, r, _b = card_rect
    head = (l + 40, t + 5, r - 5, t + 58)
    cands = []
    for txt, rect, score in items:
        if score < 0.55 or not _inside(rect, head):
            continue
        if "接取" in txt:
            continue
        if rect[2] - rect[0] < 10:
            continue  # 零宽 OCR 碎片（实机「心」单字碎片 641..641）
        cands.append((rect[1], rect[0], txt))
    cands.sort()
    return "".join(c[2] for c in cands) if cands else ""


def _scan_panel_cards(win, timeout=PANEL_OPEN_TIMEOUT):
    """等待面板锚点并扫描 6 张任务卡片。

    返回 (cards, anchor_rect, img)；超时未找到锚点返回 (None, None, None)。
    cards 每项：{"row", "col", "rect", "level", "title"}。每张卡一次区域
    OCR（6 次约 1s，仅在领取步骤执行，非轮询热路径）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        bgr = _bgr_frame(img)
        anchor = _find_panel_anchor(bgr)
        if anchor is None:
            time.sleep(0.5)
            continue
        cards = []
        for row, col, rect in _card_rects(anchor):
            items, _ = game_map.ocr_region(img, rect)
            cards.append({"row": row, "col": col, "rect": rect,
                          "level": _card_level(items, rect),
                          "title": _card_title(items, rect)})
        return cards, anchor, img
    return None, None, None


def _card_summary(cards):
    """卡片列表日志文案（级别·标题）。"""
    parts = []
    for c in cards:
        if not c["title"] and c["level"] is None:
            continue
        parts.append(f"{c['level'] or '?'}·{c['title'] or '(未识别)'}")
    return "、".join(parts)


# ---- 任务栏刷新（用户 2026-11-21 规则）----

def _refresh_header_strip(anchor_rect, img_size):
    """顶部计数条带：锚点左缘向右 REFRESH_HEADER_WIDTH、锚点上下区域内。

    实机 2026-11-21：锚点 (392,252,425,287)，计数行 OCR 框
    (393,261,661,282)，条带 (392,256,702,287) 完整覆盖「今日已完成：
    3/5 任务已刷新：0/3」，区域 OCR 约 0.1-0.4s（领取步骤一次性调用，
    不在轮询热路径）。
    """
    l, t, _r, b = anchor_rect
    w, h = img_size
    return (max(0, l), max(0, t + 4),
            min(w, l + REFRESH_HEADER_WIDTH), min(h, b))


def _parse_refresh_used(items):
    """从顶部计数行 OCR 结果解析「任务已刷新：X/3」的 X；失败返回 None。

    items 可能被 OCR 拆成多段（「今日已完成：3/5」+「任务已刷新：0/3」），
    按行序拼接后正则匹配；低置信度行不参与，避免噪声拼出假计数。
    """
    texts = [txt for txt, _rect, score in
             sorted(items, key=lambda x: (x[1][1], x[1][0]))
             if score >= 0.5]
    m = REFRESH_COUNT_RE.search("".join(texts))
    if m is None:
        return None
    try:
        return int(m.group(1))
    except (TypeError, ValueError):
        return None


def _read_refresh_used(img, anchor_rect):
    """读取面板顶部「任务已刷新：X/3」的已用次数；未读到返回 None。"""
    strip = _refresh_header_strip(anchor_rect, img.size)
    items, _ = game_map.ocr_region(img, strip)
    return _parse_refresh_used(items)


def _load_refresh_state(win):
    """读取当天刷新状态（角色维度持久化）：{"date","used","no_support"}。

    面板计数是游戏权威值；本状态用于跨启动记忆「次数用尽且无已实现
    任务」（下次任务启动直接跳过领取，用户 2026-11-21 规则）与 OCR
    读取失败时的兜底。跨天自动重置（每天 3 次）。
    """
    today = time.strftime("%Y-%m-%d")
    state = {"date": today, "used": 0, "no_support": False}
    entry = app_utils.char_state_get(REFRESH_STATE_KEY, win)
    if not isinstance(entry, dict) or entry.get("date") != today:
        return state
    try:
        state["used"] = max(0, min(REFRESH_LIMIT,
                                   int(entry.get("used") or 0)))
    except (TypeError, ValueError):
        pass
    state["no_support"] = entry.get("no_support") is True
    return state


def _save_refresh_state(win, used=None, no_support=None):
    """合并写入当天刷新状态（只更新传入字段；跨天从当天新状态起算）。"""
    state = _load_refresh_state(win)
    if used is not None:
        state["used"] = max(0, min(REFRESH_LIMIT, int(used)))
    if no_support is not None:
        state["no_support"] = bool(no_support)
    state["date"] = time.strftime("%Y-%m-%d")
    app_utils.char_state_set(REFRESH_STATE_KEY, win, state)


def _refresh_skip_reason(win):
    """任务启动门槛：当天刷新次数用尽且无已实现任务 → 不再领取。

    用户 2026-11-21 规则：3 次刷新用完仍没有已实现任务时，下次任务再
    启动即使未完成配置次数也不应再领取名望任务（卡片不会自己变化，
    再走一遍领取链路只会空跑）。刷新后出现过已实现任务时 no_support
    会被清除，下一轮仍正常领取。
    """
    state = _load_refresh_state(win)
    if state["used"] >= REFRESH_LIMIT and state["no_support"]:
        return (f"今日任务已刷新 {state['used']}/{REFRESH_LIMIT} 次"
                f"且无可领取的已实现任务，今日不再领取名望任务")
    return None


def _note_supported_found(win):
    """观察到已实现任务时清除「无支持任务」标记（跨启动跳过门槛失效）。"""
    if _load_refresh_state(win)["no_support"]:
        _save_refresh_state(win, no_support=False)


def _card_refresh_point(bgr, card_rect):
    """卡片右上角刷新按钮中心；未命中返回 (None, 分数)。

    实机 2026-11-21 标定：按钮中心 = (卡片右缘 -17, 卡片顶缘 +24)，
    模板 28x28 在 5 张可领卡上均 1.000；未解锁卡无按钮（0.371）。
    搜索条带只取卡片右上角 44x46，未命中不回退全帧（面板其余位置
    不会出现该按钮）。
    """
    _l, t, r, _b = card_rect
    region = (r - 45, t + 2, r - 1, t + 48)
    score, pt = game_map.best_match_np(bgr, REFRESH_ICON, region=region)
    if score < REFRESH_THRESHOLD:
        return None, score
    return pt, score


def _wait_refresh_applied(win, anchor_rect, card, used_before):
    """等待刷新点击生效，返回 (是否生效, 已用次数, 描述)。

    生效信号（实测二选一）：顶部计数 X 增加（权威）或该卡标题变化
    （计数 OCR 偶发失败时兜底）。超时未生效**不得重复点击**——点击
    可能已扣次数只是界面未刷新，重试会白耗当天次数；调用方直接结束
    刷新链，下一轮任务启动重新判定。
    """
    deadline = time.time() + REFRESH_APPLY_TIMEOUT
    while time.time() < deadline:
        time.sleep(REFRESH_APPLY_INTERVAL)
        img = win.capture(force_activate=False)
        if img is None:
            continue
        used = _read_refresh_used(img, anchor_rect)
        if used is not None and used > used_before:
            return True, used, f"刷新计数 {used_before}→{used}/{REFRESH_LIMIT}"
        items, _ = game_map.ocr_region(img, card["rect"])
        title = _card_title(items, card["rect"])
        if title and title != card["title"]:
            return True, used_before + 1, (
                f"卡片 r{card['row']}c{card['col']} 已刷新为「{title}」")
    return False, used_before, "刷新点击未确认（计数与卡片均未变化）"


def _refresh_until_supported(win, anchor_rect, cards, img):
    """任务栏无已实现任务时逐卡刷新，直到出现已实现任务或次数用尽。

    用户 2026-11-21 规则：刷新按钮在每个卡片右上角、每次只重掷该卡；
    刷新后重新识别面板全部卡片。优先刷新尚未刷过的可领卡（5 张卡 ×
    每天 3 次足够覆盖），出现已实现任务立即返回。次数用尽仍无已实现
    任务 → 写入当天 no_support 状态（下次启动跳过领取）。
    返回 (cards, anchor, img, 描述)；cards=None 表示仍未找到。
    """
    state = _load_refresh_state(win)
    used = state["used"]
    used_ocr = _read_refresh_used(img, anchor_rect)
    if used_ocr is not None:
        used = max(used, used_ocr)  # 面板权威值；OCR 低读时以本地记录兜底
    if used >= REFRESH_LIMIT:
        _save_refresh_state(win, used=REFRESH_LIMIT, no_support=True)
        return None, None, None, (
            f"今日任务已刷新 {used}/{REFRESH_LIMIT} 次，仍无已实现任务"
            f"——今日不再领取名望任务")
    log(f"[名望] 任务栏无已实现任务，开始刷新卡片"
        f"（今日已刷新 {used}/{REFRESH_LIMIT}）", "SYS")
    tried = set()
    notes = []
    while used < REFRESH_LIMIT:
        bgr = _bgr_frame(img)  # 复用最近一次扫描帧（调用方已截，不重复截窗）
        target = None
        # 标题未读出的卡最后再刷（可能恰是 OCR 漏读的已实现任务，
        # 先刷可读的其它卡，仍未找到再动它）
        ordered = sorted(cards, key=lambda c: (0 if c["title"] else 1,
                                               c["row"], c["col"]))
        for c in ordered:
            key = (c["row"], c["col"])
            if key in tried:
                continue
            pt, score = _card_refresh_point(bgr, c["rect"])
            if pt is None:
                continue
            target = (c, pt, score)
            break
        if target is None:
            notes.append("未找到可点击的刷新按钮")
            break
        card, pt, score = target
        tried.add((card["row"], card["col"]))
        human_click(win, pt[0], pt[1])
        log(f"[名望] 已点击卡片 r{card['row']}c{card['col']} 刷新按钮 "
            f"@({pt[0]},{pt[1]})（匹配 {score:.3f}，"
            f"今日第 {used + 1} 次）", "SYS")
        applied, used, desc = _wait_refresh_applied(win, anchor_rect, card,
                                                    used)
        notes.append(desc)
        if not applied:
            break  # 结果未知：不重复点击，防白耗当天次数
        _save_refresh_state(win, used=used)
        time.sleep(0.5)  # 刷新动画落定（计数可能先于卡片重绘更新）
        cards2, anchor2, img2 = _scan_panel_cards(
            win, timeout=REFRESH_RESCAN_TIMEOUT)
        if cards2 is None:
            notes.append("刷新后面板扫描失败")
            break
        cards, anchor_rect, img = cards2, anchor2, img2
        _target, task = _pick_card(cards)
        if task is None:
            # OCR 瞬态复扫（同领取首扫）：刷新后卡片重绘可能让首扫读不出
            # 标题；已实现任务必须扫到才能停止消耗当天刷新次数
            time.sleep(0.8)
            cards3, anchor3, img3 = _scan_panel_cards(
                win, timeout=REFRESH_RESCAN_TIMEOUT)
            if cards3 is not None:
                cards, anchor_rect, img = cards3, anchor3, img3
                _target, task = _pick_card(cards)
        log(f"[名望] 刷新后任务栏识别: {_card_summary(cards) or '(无)'}",
            "SYS")
        if task is not None:
            _save_refresh_state(win, used=used, no_support=False)
            notes.append(f"刷新后出现已实现任务「{task['title']}」")
            return cards, anchor_rect, img, "；".join(notes)
    if used >= REFRESH_LIMIT:
        _save_refresh_state(win, used=used, no_support=True)
        notes.append(f"今日刷新次数已用尽（{used}/{REFRESH_LIMIT}），"
                     f"今日不再领取名望任务")
    return None, None, None, "；".join(notes)


def _verify_claim(win, title, card_rect):
    """点击接取后的确认：接取按钮消失 或 任务进入追踪面板。

    返回 (状态, 描述)；状态：
    - "claimed"：接取按钮已消失 / 任务已进入追踪面板；
    - "daily_done"：出现「今日还请多加歇息，明日再来吧」——今日任务
      已全部完成（用户 2026-11-15 规则）；
    - "unconfirmed"：超时未确认（调用方按已点击处理，避免重复点击接取）。

    今日全部完成提示与玄枢轶闻「少侠已经完成5次任务，请明天再来吧」
    同为**非标准对话框提示**（无标准边框，对话模板门不命中）——不能
    用对话框模板门控，须像玄枢领取校验那样每轮直接区域 OCR 对话区
    （2026-11-15 用户指正）。提示**先于**接取按钮判定：命中即认定
    今日全部完成，无需等满确认窗口（面板仍在场时提示叠加在卡片区上，
    「接取按钮消失=已领取」的信号会被干扰）。
    """
    deadline = time.time() + CLAIM_VERIFY_TIMEOUT
    next_track = 0.0
    region = (card_rect[0] - 4, card_rect[1] - 4,
              card_rect[2] + 4, card_rect[3] + 4)
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        bgr = _bgr_frame(img)
        # 今日全部完成提示：非标准对话框，直接区域 OCR（同玄枢
        # DAILY_LIMIT_TEXT 检测，见函数说明）
        items, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if _daily_full_dialog_present(items):
            return "daily_done", (f"点击「{title}」接取后出现"
                                  f"「{DAILY_FULL_TEXTS[0]}，"
                                  f"{DAILY_FULL_TEXTS[1]}」")
        pt = game_map.match_frame_np(bgr, PANEL_JIEQU_ICON,
                                     threshold=PANEL_JIEQU_THRESHOLD,
                                     region=region, fallback=False)
        if pt is None:
            return "claimed", "接取按钮已消失"
        now = time.time()
        if now >= next_track:
            next_track = now + 1.5
            # 先以追踪面板标题条模板在场为门：山河名望面板左缘竖牌
            # 文字同为「山河名望」，面板未关且追踪行未渲染时会误判
            if task_tracker.track_content_region(np.asarray(img)) is not None:
                items, img_np = task_tracker.ocr_track(img)
                if task_tracker.has_task_in(items, img_np, title):
                    return "claimed", "任务已进入追踪面板"
        time.sleep(0.5)
    return "unconfirmed", "接取按钮仍在且追踪面板未出现任务"


def _daily_full_dialog_present(items):
    """对话框文案是否为「今日还请多加歇息，明日再来吧」（今日全部完成）。

    items：对话框区域 OCR 行；匹配走 _dialog_text_present（逐行 + 全文
    拼接的模糊匹配，抗 OCR 单字误读/拆行）。
    """
    return any(_dialog_text_present(items, txt) for txt in DAILY_FULL_TEXTS)


def _close_shanhe_panel_safely(win, reason, clear_dialog=True):
    """结束前关闭山河名望面板（可选清标准对话框 + 右键标题牌，最多 3 次）。

    两种结束路径共用（用户规则）：今日任务全部完成（2026-11-15）、
    任务栏无已实现任务（2026-11-17）——残留面板会遮挡后续任务的追踪
    面板与对话框区，且任务已结束不会再有领取动作处理它。面板未打开时
    _close_shanhe_panel 直接按成功返回（结束路径的防御性检查）。
    今日全部完成提示是非标准对话框（无标准边框，同玄枢「请明天再来」
    提示）——daily_done 路径先按模板门控清一次标准对话框（若恰有其它
    标准对话在场），再右键面板标题牌关闭面板；关闭失败最多重试 2 次
    （漂浮提示文字可能短暂遮挡/吞点击，_close_shanhe_panel 每次都先
    复核面板仍在才右键，重试幂等）。
    clear_dialog=False：无已实现任务路径**不得**清对话框——领取面板
    在场时点屏幕中间 (689,415) 恰落在中间列「接取」按钮附近
    (688,423)，一旦对话框模板对面板误命中就会误领未实现任务；该路径
    只右键标题牌关闭。reason：日志前缀（结束原因）。返回关闭结果描述。
    """
    if clear_dialog:
        had, _clicked = clear_blocking_dialog(win, "名望")
        if had:
            log(f"[名望] {reason}：已关闭在场的标准对话框", "SYS")
    desc = "山河名望面板未打开"
    for attempt in (1, 2, 3):
        ok, desc = _close_shanhe_panel(win)
        if ok:
            break
        log(f"[名望] {reason}：{desc}，第 {attempt} 次重试关闭面板", "WARN")
        if clear_dialog:
            clear_blocking_dialog(win, "名望")
        time.sleep(0.5)
    return desc


def _pick_card(cards):
    """从卡片列表选定第一个可用的**已实现任务**卡（含其任务定义）。

    优先级：级别（高级>中级>初级）→ 卡片行序 → 列序。级别未知（任务定义
    或卡片 OCR 为 None）时按卡片实际级别参与排序，都不详排最后，不阻断
    标题匹配。标题模糊匹配。返回 (card, task) 或 (None, None)。
    """
    best = None  # (sort_key, card, task)
    for c in cards:
        if not c["title"]:
            continue
        for task in CLAIM_TASKS:
            # 任务定义级别为 None = 不限定级别；两端都有级别时必须一致
            if (task["level"] is not None and c["level"] is not None
                    and c["level"] != task["level"]):
                continue
            if not _fuzzy_contains(norm_text(c["title"]),
                                   norm_text(task["title"]), threshold=0.8):
                continue
            lv = c["level"] or task["level"]
            rank = LEVEL_PRIORITY.index(lv) if lv in LEVEL_PRIORITY \
                else len(LEVEL_PRIORITY)
            key = (rank, c["row"], c["col"])
            if best is None or key < best[0]:
                best = (key, c, task)
            break  # 同一张卡只匹配一个已实现任务
    if best is None:
        return None, None
    return best[1], best[2]


def _task_list_desc():
    """已实现任务列表文案（日志/失败提示用）。"""
    return "、".join(f"{t['level'] or '任意'}「{t['title']}」"
                     for t in CLAIM_TASKS)


def claim_panel_task(win):
    """在山河名望任务栏中识别并领取第一个可用的已实现任务。

    已实现：高级「蛟魔复仇」「沙海迷踪」「蛟魔探秘」「五庄封印」
    「沙都修罗」（CLAIM_TASKS）。流程：扫描
    6 卡（级别+标题）→ 按 高级>中级>初级 + 卡片顺序选定目标（未找到
    时 1s 后复扫一次，防 OCR 瞬态）→ 在该卡内匹配接取按钮并点击 →
    确认（按钮消失/任务进追踪面板）。
    返回 (状态, 描述)；状态：claimed 已点击领取 / daily_done 今日任务
    已全部完成（点击接取后出现「今日还请多加歇息，明日再来吧」，已
    关闭山河名望面板，用户 2026-11-15 规则）/ not_found 无已实现任务 /
    fail 面板或接取按钮未找到。
    """
    cards, anchor, img = _scan_panel_cards(win)
    if cards is None:
        return "fail", f"未找到山河名望任务栏（锚点 {PANEL_MAODIAN_ICON} 未命中）"
    summary = _card_summary(cards)
    log(f"[名望] 任务栏识别: {summary or '(无)'}", "SYS")

    target, task = _pick_card(cards)
    if target is None:
        # 一次复扫：卡片渲染/OCR 瞬态可能漏读标题，复扫仍无才判不存在
        log(f"[名望] 首次扫描未找到已实现任务（{_task_list_desc()}），"
            f"1s 后复扫", "WARN")
        time.sleep(0.8)
        cards2, anchor2, img2 = _scan_panel_cards(win, timeout=3.0)
        if cards2 is not None:
            cards, anchor, img = cards2, anchor2, img2
            summary = _card_summary(cards)
            log(f"[名望] 任务栏复扫识别: {summary or '(无)'}", "SYS")
            target, task = _pick_card(cards)
    refresh_info = ""
    if target is None:
        # 无已实现任务：先刷新卡片（每角色每天 3 次，用户 2026-11-21 规则）
        rcards, ranchor, rimg, refresh_info = _refresh_until_supported(
            win, anchor, cards, img)
        if rcards is not None:
            cards, anchor, img = rcards, ranchor, rimg
            summary = _card_summary(cards)
            target, task = _pick_card(cards)
    if target is not None:
        _note_supported_found(win)
    if target is None:
        return "not_found", (f"任务栏未找到已实现任务"
                             f"（{_task_list_desc()}），"
                             f"当前卡片: {summary or '(无)'}"
                             + (f"；{refresh_info}" if refresh_info else ""))

    title, level = task["title"], task["level"]
    level_desc = level or "不限级别"
    card = target["rect"]
    bgr = _bgr_frame(img)
    region = (card[0] - 4, card[1] - 4, card[2] + 4, card[3] + 4)
    score, pt = game_map.best_match_np(bgr, PANEL_JIEQU_ICON, region=region)
    if score < PANEL_JIEQU_THRESHOLD:
        return "fail", (f"「{title}」卡片内未找到接取按钮"
                        f"（最佳匹配 {score:.3f}，阈值 {PANEL_JIEQU_THRESHOLD}）")
    human_click(win, pt[0], pt[1])
    log(f"[名望] 已点击{level_desc}任务「{title}」的接取按钮 @({pt[0]},{pt[1]})"
        f"（匹配 {score:.3f}）", "SYS")
    vstate, vinfo = _verify_claim(win, title, card)
    if vstate == "daily_done":
        # 今日任务已全部完成（用户 2026-11-15 规则）：关闭山河名望
        # 面板，结束本次任务——不计数、不再重试领取
        cdesc = _close_shanhe_panel_safely(win, "今日全部完成")
        log(f"[名望] {vinfo}——今日山河名望任务已全部完成，{cdesc}", "SYS")
        return "daily_done", f"{vinfo}——今日任务已全部完成（{cdesc}）"
    if vstate == "claimed":
        return "claimed", f"已领取{level_desc}任务「{title}」（{vinfo}）"
    return "claimed", (f"已点击{level_desc}任务「{title}」的接取按钮，未检测到"
                       f"确认信号（{vinfo}）——按已领取处理，不重复点击")


def _dismiss_claim_dialog(win, timeout=CLAIM_DIALOG_TIMEOUT):
    """领取后对话框：先点已知选项，无选项才点屏幕中间关闭（可多屏）。

    用户 2026-11-10 规则：接取后出现的对话框用对话框门控判定；带
    绿字选项的对话（如五庄封印「这该怎么办呢，好担心」→「是武尊神
    遣我过来帮忙的。」）必须点选项——点屏幕中间不会关闭选项对话。
    无选项台词复用 dialog_common.clear_blocking_dialog（模板命中才点，
    点后复检模板消失，最多 3 屏）。
    返回 (是否检测并处理, 描述)。
    """
    deadline = time.time() + timeout
    handled = False
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items, img_np = game_map.ocr_region(img,
                                                task_tracker.DIALOG_REGION)
            if _click_known_dialog_option(win, items, img_np):
                handled = True
                time.sleep(0.5)  # 让下一屏渲染后再判定
                continue
            had, _clicked = clear_blocking_dialog(win, "名望")
            if had:
                return True, "领取对话框已通过对话框门控点屏幕中间关闭"
        elif handled:
            return True, "领取后对话选项已处理，对话框已关闭"
        time.sleep(0.5)
    if handled:
        return True, "领取后对话选项已处理（对话框可能仍有多屏）"
    return False, "未检测到领取对话框（可能已自动关闭）"


def _task_in_tracker(win, img=None):
    """追踪面板是否出现「山河名望」任务。

    先要求追踪面板标题条模板命中（track_content_region 非空）：面板
    未出现时 ocr_track 回退静态区域 (0,200,400,600)，而山河名望面板
    左缘竖牌文字同为「山河名望」，会被误判为任务存在（2026-11-10）。
    """
    if img is None:
        img = win.capture(force_activate=False)
    if img is None:
        return False
    if task_tracker.track_content_region(np.asarray(img)) is None:
        return False
    items, img_np = task_tracker.ocr_track(img)
    return task_tracker.has_task_in(items, img_np, TASK_TITLE)


def _close_shanhe_panel(win):
    """山河名望面板若仍打开则关闭（右键左侧竖排标题牌）。

    领取后面板通常随对话框关闭；未自动关闭时面板覆盖对话区/任务追踪，
    会干扰后续跟踪与对话 OCR。复用「右键面板标题牌关闭」方式（人物
    属性面板同法实测有效）；关闭失败只告警不阻断。
    返回 (是否已关闭, 描述)。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截图失败"
    score, pt = game_map.best_match_np(_bgr_frame(img), CLAIM_SHANHE_ICON)
    if score < CLAIM_SHANHE_THRESHOLD:
        return True, "山河名望面板未打开"
    log(f"[名望] 山河名望面板仍打开，右键标题牌关闭 @({pt[0]},{pt[1]})",
        "INFO")
    human_click(win, pt[0], pt[1], button="secondary")
    deadline = time.time() + 2.0
    while time.time() < deadline:
        time.sleep(0.4)
        img = win.capture(force_activate=False)
        if img is None:
            continue
        s2, _pt2 = game_map.best_match_np(_bgr_frame(img), CLAIM_SHANHE_ICON)
        if s2 < CLAIM_SHANHE_THRESHOLD:
            return True, "山河名望面板已关闭"
    return False, "山河名望面板关闭失败（右键标题牌未生效）"


def _open_claim_panel(win, race):
    """前往领取点并打开山河名望任务面板（第一阶段入口链）。

    面板已打开时直接返回（重试/诊断时不重复走领取链）。
    名望唯一领取路线（用户 2026-11-16 规则：移除小地图快捷开关，一律
    走小地图快捷领取）：打开种族地图小地图（已在目标地图则直接开小地图，
    否则经世界地图）→ 勾选任务筛选 → 点固定位置黄色任务 NPC 名 →
    取消任务筛选并关闭小地图（2026-11-30 用户规则，见
    navigate_to_claim_by_map_label）→ 等游戏自动寻路到达并自动打开
    对话框 → 点绿色选项「开启山河名望志」；鬼族谛听到达即直接打开
    领取面板（无对话框，2026-12-07 用户规则）。
    race：已判定的种族（决定领取点配置）。
    返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本轮（等待战斗结束）"
    claim = CLAIM_POINTS.get(race)
    if claim is None:
        return False, f"{race}领取流程待补充（当前仅实现 {'、'.join(CLAIM_POINTS)}）"
    img = win.capture(force_activate=False)
    if img is not None and _find_panel_anchor(_bgr_frame(img)) is not None:
        return True, "山河名望面板已打开"
    debug_overlay.set_phase("前往领取点")
    ok, info = navigate_to_claim_by_map_label(win, claim)
    if not ok:
        return False, info
    debug_overlay.set_phase("领取任务")
    # 黄字点击后游戏自动寻路/传送，到达后自动打开对话框：只等对话框并
    # 点选项（不做 Alt+4/坐标到达判定/NPC 模板/点屏——世界点击会取消
    # 自动寻路）
    return _claim_and_open_panel(win, claim,
                                 timeout=MAP_CLAIM_ARRIVE_TIMEOUT)
