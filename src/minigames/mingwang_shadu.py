"""名望·沙都修罗（蟠桃园固定路点找 NPC → 点名字上方 / 无响应走近再点）。"""
import time

import numpy as np

from ..core import app_utils
from ..core.app_utils import log, human_click, norm_text
from ..device import map as game_map
from ..device import map_nav
from ..device.map import bgr_frame as _bgr_frame
from ..device import task_tracker
from ..device.battle import is_in_battle_frame
from ..device.battle import watch_in_battle as battle_watch_in_battle
from ..device.dialog_common import (_fuzzy_contains,
                                     close_scene_panels,
                                     dialog_frame_score,
                                     DIALOG_FRAME_THRESHOLD)
from .mingwang_common import _seal_sig

# ---- 沙都修罗（高级）：追踪文案触发 → 蟠桃园固定路点找 NPC → 点名字上方 ----
# 用户 2026-11-10 流程：跟踪面板内容包含「根据三张蟠桃园残像所示位置」时：
# 1. 不在蟠桃园 → 坐标寻路自动经世界地图进入（2026-11-30 起唯一路径）；
# 2. 依次寻路固定搜索点（SHADU_WAYPOINTS，用户按实机失败累计标定），
#    每点 **先查 NPC 本体模板 mingwang_shaduxiuluo（阈值 0.75，命中
#    直接点模板中心）**，未命中再 OCR「沙都修罗」；
# 3. OCR 找到后点击「沙都修罗」文案**上方 40px**（游戏 NPC 名字渲染在
#    角色下方，名字上方即角色本体，用户标定）。
# 4. 固定搜索点本轮全部扫完仍未找到 → 清空已扫记录、下一轮继续从离
#    当前位置最近的路点循环搜索直到触发词消失（2026-12-31 用户：全图
#    巡查意义不大，去掉网格巡查；固定路点循环搜索不卡死）。
# **OCR 必须排除任务追踪面板里的同名文案**（用户明确）：面板文案按
# **动态面板矩形**排除（task_tracker.track_content_region，标题条模板
# 定位；未命中回退静态 TRACK_REGION）——2026-11-19 实机教训：旧实现
# 按 x<400 整列排除，而 NPC 名可出现在窗口左缘（实测文案框
# (331,622,400,646) 正好被旧条带 x≥400 完全切掉，路点 3 已站在 NPC
# 旁仍「均未找到」，见 _shadu_npc_point）。
# 点击后 **必须确认战斗/对话接管**（见 _shadu_click_and_verify），确认
# 接管后才进入冷却，防同一次寻路重复点击 NPC。2026-12-31 实机：站在
# 巡查点发现屏幕下方 ≈280px 的「沙都修罗」，点文案上方 40px 连续 3 轮
# 无任何反应（人物不起步、无战斗/对话）——距离过远直接点 NPC 无效
# （同星魂归位实测：屏幕 >~200px 直接点目标不寻路不响应）。现点击后
# 短时无响应即右键点 NPC 侧向 90px 走近（右键=走位，同客栈阿旺），等
# 走位结束重扫重定位（镜头随人物移动，旧屏幕坐标过期）再点；点击若
# 让人物自己起步（HUD 位置变化）也等站定后重定位再点。
# 路点遍历按当前位置由近到远（_shadu_waypoint_order）——2026-12-05
# 死循环教训：站在第 5 路点、点击未接管后的重搜若固定从第 1 路点
# 重走，角色会离怪物越来越远。点击前还要求站定（_shadu_wait_still）：
# 寻路未完全停下时点击可能被游戏当作继续移动吞掉。
SHADU_KEYWORD = "根据三张蟠桃园残像所示位置"
SHADU_KEYWORD_SHORT = "蟠桃园残像"      # OCR 漏读前缀/尾字时的兜底触发词
SHADU_MAP = "蟠桃园"  # 世界地图标签统一由 map.WORLD_MAP_LABELS 维护
# 模板校准（2026-11-10 实机世界地图帧，logs/_world_map_probe.png）：目标帧
# 0.9999 @(430,239)；天宫/主城帧 ≤0.28——0.8 阈值（map.find_template 默认）
# 干净分开。
SHADU_NPC_TEXT = "沙都修罗"
# NPC 名 OCR 别名（游戏字体下「罗/羅」偶发繁体输出；用户文案为简体原文）
SHADU_NPC_TEXTS = ("沙都修罗", "沙都修羅")
# NPC 本体模板（用户 图2，62×30）：**先模板后 OCR**——扫描时模板命中
# 直接点击匹配中心；未命中才 OCR「沙都修罗」文案并按文案上方 40px 点击
# （用户 2026-11-10 规则，阈值 0.79 用户指定）。非目标帧交叉验证：现有
# 实机探针帧最高 0.52，0.79 阈值有约 0.27 余量；真实 NPC 帧待实机确认。
SHADU_NPC_ICON = "mingwang_shaduxiuluo.png"
SHADU_NPC_THRESHOLD = 0.75
SHADU_NPC_CLICK_OFFSET = 40            # 点击点 = 文案框中心正上方 40px
# 世界区域搜索带（模板匹配用；全宽——NPC 名可出现在窗口左缘，2026-11-19
# 实机「沙都修罗」文案框 (331,622,400,646) 被旧条带 x≥400 完全切掉）
SHADU_WORLD_BAND = (0, 100, 1400, 760)
# OCR 条带按 736 宽切两段（区域引擎 Det limit 'max'/736：宽 ≤736 的
# 裁剪不缩放，14px 高 NPC 名按原尺寸检出；实测 1200 宽整条被压到
# 736（0.61x）后小字 NPC 名直接漏检，736 宽分段 1.00 检出）。
# **两段横向重叠 76px（第二段从 660 起）**：名字正好压在 736 边界时
# 第一段只截到前半截——2026-11-29 蟠桃园[33,171] 实机连续 4 次把
# 「沙都修罗」读成「沙都」+「修罗」两个碎框、站在 NPC 旁仍判「均未
# 找到」（精确/模糊匹配都拼不上）；离线实测真实游戏名字标签中心
# x=720~760 时旧条带拆出「玉泽」+「光辉」等碎框、重叠条带第二段
# 完整检出。同客栈 AWANG_NAME_BANDS / world_target.NAME_BANDS 的边界
# 修复（星魂归位 2026-11-19 左缘裁字教训）。重叠段重复识别由
# _shadu_npc_point 的精确优先吸收（碎框不匹配完整名）。
SHADU_NPC_BANDS = ((0, 100, 736, 760), (660, 100, 1378, 760))
SHADU_OCR_MIN_SCORE = 0.55             # OCR 行置信度下限（同各任务模块）
SHADU_WAYPOINTS = (                    # 目标地图坐标（2026-11-30 起唯一寻路路径）
    (41,24),
    (126, 32),
    (66, 87),
    (27, 112),
    (16,196),
    (33, 171),
    (111, 130),                        # 2026-11-12 用户新增第五路点
    (138, 111),                        # 2026-11-18 用户新增第六路点
    (124,77)
)
SHADU_POS_TOLERANCE = 10               # 到达搜索点容差（附近即可）
SHADU_ARRIVE_TIMEOUT = 30              # 单个搜索点寻路超时（秒）
SHADU_STUCK_POLLS = 8                  # 位置连续不变轮询数 → 寻路停滞（约 12s）
SHADU_STANDSTILL_TIMEOUT = 2.5         # 到达后等站定上限（秒，走动中点击会被吞）
SHADU_NPC_SCAN_TIMEOUT = 5.0           # 到达后等待 NPC 文案出现的时限（秒）
SHADU_NPC_SCAN_INTERVAL = 0.4          # NPC 扫描间隔（秒）
SHADU_RETRY_AFTER = 5.0                # 全部路点失败后的重试间隔（秒）
SHADU_SEARCH_CALL_BUDGET = 30.0        # 单次 extras 调用固定路点搜索时间预算
                                       # （秒）：超预算即返回让 follow 主循环
                                       # 有机会检查跟踪超时/战斗/对话，已扫路点
                                       # 跨调用保留（2026-12-22 教训：连续
                                       # 跑完一圈路点阻塞 135s，follow 300s
                                       # 超时点被推迟到怪物开战那一秒）
SHADU_CLICK_COOLDOWN = 20.0            # 点击 NPC 并确认接管后冷却（防重复点）
# 点击后接管确认（2026-12-05 实机教训）：旧实现点击即算成功、20s 冷却后
# 从第 1 路点重新寻路——角色走到怪旁但没进战斗，冷却结束反而走远，任务
# 死循环。现以「点击 → 战斗/对话出现」为成功判据。
# 远距点击无效应走近（2026-12-31 实机）：巡查点发现屏幕下方 ≈280px 的
# 「沙都修罗」，点文案上方 40px 连续 3 轮无响应——人物未起步、无战斗
# 无对话（同星魂归位实测：屏幕 >~200px 直接点目标无效，不寻路不响应）。
# 点击后短时无响应（未进入战斗/对话且人物未起步）→ 右键点 NPC 侧向
# 90px 走近（右键=走位，2026-11-30 用户规则；同客栈阿旺两段点击）→
# 等走位结束 → 重新扫描定位（镜头随人物移动，旧屏幕坐标过期）→ 再点；
# 点击若让人物自己起步（HUD 位置变化）同样等站定后重新定位再点。
SHADU_CLICK_RESPONSE_WAIT = 1.6        # 点击后判定「人物未起步/无接管」等待（秒）
SHADU_ENGAGE_POLL = 0.6                # 接管检测轮询间隔（秒）
SHADU_APPROACH_OFFSET = 90             # 走近点：NPC 点击点侧向偏移（px，同客栈阿旺）
SHADU_APPROACH_MAX = 2                 # 单次点击流程最多走近次数（左右侧各一）
SHADU_APPROACH_WALK_TIMEOUT = 20       # 走近走位等待上限（秒）
SHADU_APPROACH_POLL = 1.0              # 走近走位位置轮询间隔（秒）
SHADU_APPROACH_STABLE_POLLS = 2        # 位置连续相同读数次数 → 走位结束（同阿旺）
SHADU_RESETTLE_MAX = 2                 # 点击让人物起步后等站定重定位次数上限
SHADU_ABSENT_RESET = 5                 # 触发词连续缺失轮询数 → 状态复位
SHADU_WAYPOINT_MISS_MAX = 3            # 同一固定路点连续「点中未接管」轮数
                                       # 上限：超限即标记已扫转下一个，防面板
                                       # 同名文案漏排除时永远卡在一处
_shadu_next_try_at = 0.0               # 下次允许执行搜索链的时间（全链失败限频）
_shadu_click_until = 0.0               # 点击 NPC 后的冷却截止时间
_shadu_absent = 0                      # 触发词连续缺失轮询数
_shadu_waypoint_seen = set()           # 本轮固定路点搜索已扫过的路点索引
_shadu_waypoint_miss_idx = None        # 当前连续「点中未接管」的路点索引
_shadu_waypoint_miss = 0               # 该路点连续「点中未接管」轮数


# ---- 沙都修罗执行（追踪文案触发 → 蟠桃园固定路点找 NPC → 点名字上方）----
def _reset_shadu_state():
    """沙都修罗搜索状态复位（触发词消失/新任务防残留）。"""
    global _shadu_next_try_at, _shadu_click_until, _shadu_absent
    global _shadu_waypoint_seen, _shadu_waypoint_miss_idx
    global _shadu_waypoint_miss
    _shadu_next_try_at = 0.0
    _shadu_click_until = 0.0
    _shadu_absent = 0
    _shadu_waypoint_seen = set()
    _shadu_waypoint_miss_idx = None
    _shadu_waypoint_miss = 0


def _shadu_trigger(sig):
    """追踪面板文案是否触发沙都修罗搜索（精确 + 短词模糊兜底）。

    短词「蟠桃园残像」模糊阈值 0.8：5 字中 1 字 OCR 误读（如
    「残像」→「残相」）即 4/5=0.8，须能触发；无关追踪文案不含
    「蟠桃园残…」形态，误触发风险低。
    """
    if SHADU_KEYWORD in sig or SHADU_KEYWORD_SHORT in sig:
        return True
    return _fuzzy_contains(sig, SHADU_KEYWORD_SHORT, threshold=0.8)


def _rects_intersect(a, b):
    """两矩形 (l,t,r,b) 是否相交（碰边算相交）。"""
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def _shadu_panel_rect(img):
    """追踪面板内容区矩形（排除面板同名文案用），定位失败回退静态区域。

    面板位置由标题条模板动态推导（task_tracker.track_content_region）；
    标题条未命中（面板关闭/模板失配）回退 TRACK_REGION 静态兜底。
    img 为调用方已截 PIL 帧（np.asarray 得 RGB）。
    """
    rect = task_tracker.track_content_region(np.asarray(img))
    if rect is not None:
        return rect
    return task_tracker.TRACK_REGION


def _shadu_npc_match(items, panel_rect=None):
    """从世界区 OCR 行匹配「沙都修罗」，返回 (rect, 原文, 分数) 或 None。

    排除追踪面板同名文案——用户 2026-11-10 明确「注意不是任务追踪中的
    文案」：与面板矩形相交的行一律跳过（panel_rect 为动态面板内容区，
    缺省回退静态 TRACK_REGION）。**不得改回按 x<400 整列排除**：
    2026-11-19 实机 NPC 文案框 (331,622,400,646) 在窗口左缘，旧整列
    排除把世界区目标连带切掉，路点 3 站在原地认不出 NPC。

    **精确优先、模糊兜底**：两段 OCR 条带重叠 76px 后，压边界的名字
    会同时出现碎框（如「沙都」/「修罗」）和完整框——碎框的 3 字模糊
    命中（「沙都修」vs 4 字名 0.857 达 0.85 阈值）不得抢先，先扫一遍
    精确包含，全部未命中才用第一个模糊命中。
    返回原始行框/文字/分数供命中日志（点击点另由 _shadu_npc_point 换算）。
    """
    if panel_rect is None:
        panel_rect = task_tracker.TRACK_REGION
    exact = None
    fuzzy = None
    for txt, rect, score in items:
        if score < SHADU_OCR_MIN_SCORE:
            continue
        if _rects_intersect(rect, panel_rect):
            continue
        if int(rect[1]) - SHADU_NPC_CLICK_OFFSET <= 0:
            continue
        text = norm_text(txt)
        if any(name in text for name in SHADU_NPC_TEXTS):
            exact = (rect, txt, score)
            break
        if fuzzy is None and _fuzzy_contains(text, SHADU_NPC_TEXT,
                                             threshold=0.85):
            fuzzy = (rect, txt, score)
    return exact if exact is not None else fuzzy


def _shadu_npc_point(items, panel_rect=None):
    """从世界区 OCR 行定位「沙都修罗」，返回文案上方点击点或 None。

    点击点取文案框中心正上方 SHADU_NPC_CLICK_OFFSET 像素（游戏 NPC
    名字渲染在角色下方，名字上方即角色本体，用户标定）。匹配规则见
    _shadu_npc_match（面板同名文案排除、精确优先/模糊兜底）。
    """
    match = _shadu_npc_match(items, panel_rect)
    if match is None:
        return None
    rect = match[0]
    x = (rect[0] + rect[2]) // 2
    y = rect[1] - SHADU_NPC_CLICK_OFFSET
    return int(x), int(y)


def _shadu_near(pos, target):
    """当前位置是否已在搜索点容差内（跳过重复寻路与到达判定共用）。"""
    return (pos is not None and pos[0].strip() == SHADU_MAP
            and abs(pos[1] - target[0]) <= SHADU_POS_TOLERANCE
            and abs(pos[2] - target[1]) <= SHADU_POS_TOLERANCE)


def _shadu_wait_arrive(win, target, timeout=SHADU_ARRIVE_TIMEOUT):
    """等待寻路到达搜索点（坐标进入容差）。每轮只截一帧并复用战斗判定。"""
    deadline = time.time() + timeout
    last = None
    unchanged = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        if is_in_battle_frame(_bgr_frame(img)):
            return False, "战斗中，暂停搜索"
        pos = game_map.read_map_position(win, img=img)
        if _shadu_near(pos, target):
            return True, f"已到达{SHADU_MAP}[{target[0]},{target[1]}]附近"
        if pos is not None:
            if pos == last:
                unchanged += 1
            else:
                unchanged = 0
            last = pos
            if unchanged >= SHADU_STUCK_POLLS:
                return False, (f"位置无变化（{pos[0]}[{pos[1]},{pos[2]}]），"
                               f"寻路停滞")
        time.sleep(1.5)
    return False, f"等待到达超时（{timeout}s）"


def _shadu_template_match(img):
    """模板匹配「沙都修罗」NPC 本体；返回 (点击点或 None, 匹配分)。

    玩家名字不会挡住 NPC 本体模板（只挡文字名字），模板路径无需 Alt+4。
    """
    score, tpt = game_map.best_match_np(_bgr_frame(img), SHADU_NPC_ICON,
                                        region=SHADU_WORLD_BAND)
    if score >= SHADU_NPC_THRESHOLD:
        return (int(tpt[0]), int(tpt[1])), score
    return None, score


def _shadu_locate_frame(img):
    """单帧定位「沙都修罗」：模板优先，未命中查两段 OCR 文案。

    模板匹配吃 BGR、OCR 吃 PIL 帧、面板定位复用同一帧；返回
    (点击点或 None, 描述, items, panel_rect)，items/panel_rect 供
    失败诊断与调用方复用（追点循环同一帧只定位一次）。
    """
    tpt, score = _shadu_template_match(img)
    if tpt is not None:
        return tpt, f"模板命中「{SHADU_NPC_TEXT}」（匹配 {score:.3f}）", \
            [], None
    panel_rect = _shadu_panel_rect(img)
    items, _ = game_map.ocr_regions(img, SHADU_NPC_BANDS)
    match = _shadu_npc_match(items, panel_rect)
    if match is not None:
        rect, raw, mscore = match
        x = (rect[0] + rect[2]) // 2
        y = rect[1] - SHADU_NPC_CLICK_OFFSET
        # 命中日志带原始行框/分数：同名文本但点不中时可回查是哪一条
        return (int(x), int(y)), \
            (f"文案找到「{SHADU_NPC_TEXT}」@({rect[0]},{rect[1]},"
             f"{rect[2]},{rect[3]}) 分数{mscore:.2f} 原文「{raw}」"), \
            items, panel_rect
    return None, (f"模板/文案均未找到「{SHADU_NPC_TEXT}」"
                  f"（模板最佳 {score:.3f}）"), items, panel_rect


def _shadu_scan_npc(win, timeout=SHADU_NPC_SCAN_TIMEOUT):
    """到达搜索点后限时扫描「沙都修罗」NPC，返回 (点击点或 None, 描述)。

    用户 2026-11-10 规则：**先查 NPC 本体模板** mingwang_shaduxiuluo
    （阈值 0.75），命中直接点匹配中心；模板未命中才 OCR「沙都修罗」
    文案（按动态面板矩形排除追踪面板同名文案）并点文案上方 40px。
    每轮询只截一帧并复用给模板/OCR/面板定位（见 _shadu_locate_frame）。
    OCR 走 SHADU_NPC_BANDS 两段（均为原尺寸检出，见常量注释），扫描
    为限频链路（全链失败 5s 后重试），双段成本可接受。
    模板未命中、将走 OCR 文案前才按 Alt+4 隐藏玩家昵称（用户 2026-12-20：
    名字只挡文字名字不挡模板，模板命中不白付 0.3s；站定期间只按一次，
    走动后自动恢复）。
    """
    deadline = time.time() + timeout
    lines = []
    info = f"模板/文案均未找到「{SHADU_NPC_TEXT}」"
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(SHADU_NPC_SCAN_INTERVAL)
            continue
        tpt, score = _shadu_template_match(img)
        if tpt is not None:
            return tpt, f"模板命中「{SHADU_NPC_TEXT}」（匹配 {score:.3f}）"
        pressed, _alt4_info = app_utils.ensure_alt4_clear(
            win, prefix="[名望]")
        if pressed:
            img = win.capture(force_activate=False)
            if img is None:
                time.sleep(SHADU_NPC_SCAN_INTERVAL)
                continue
        pt, info, items, panel_rect = _shadu_locate_frame(img)
        if pt is not None:
            return pt, info
        if items:
            lines = [norm_text(t) for t, r, s in items
                     if s >= SHADU_OCR_MIN_SCORE
                     and not _rects_intersect(r, panel_rect)]
        time.sleep(SHADU_NPC_SCAN_INTERVAL)
    return None, f"{info}（OCR 行 {lines[:8] or '(无)'}）"


def _shadu_wait_still(win, target, timeout=SHADU_STANDSTILL_TIMEOUT):
    """到达后等站定（位置两次读数相同），超时返回 False。

    2026-12-05 沙都实测：寻路未完全停下就点击，角色走到怪物旁但未
    进战斗（点击被当作继续移动）；站定后同样的点一次即进战斗。
    复用 map.near_and_still 的两次读数语义（附近且未走出容差）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        still, _pos = game_map.near_and_still(
            win, SHADU_MAP, target[0], target[1], SHADU_POS_TOLERANCE)
        if still:
            return True
        time.sleep(0.3)
    return False


def _shadu_pos_moved(before, after):
    """HUD 位置是否变化（任一不可读按未变化；地名不比较）。"""
    if before is None or after is None:
        return False
    return (before[1], before[2]) != (after[1], after[2])


def _shadu_approach_point(win, pt, attempt=1):
    """右键走近点（右键=走位，2026-11-30 用户规则）：NPC 点击点侧向
    SHADU_APPROACH_OFFSET px。

    站位同客栈阿旺（2026-11-11 用户规则：朝屏幕中间一侧走，不站在
    NPC 本体上——点 NPC 身上角色会站到 NPC 上挡住）：第 1 次朝屏幕
    中间一侧，第 2 次换另一侧（防一侧被障碍挡住）。窗口宽度读不到时
    按窗口中心兜底。
    """
    try:
        cx = int(win.rect.width) // 2
    except Exception:  # noqa: BLE001 —— 非标准窗口对象按窗口中心兜底
        cx = 689
    move_right = pt[0] < cx          # NPC 在左半屏 → 走到其右侧（朝中间）
    if attempt % 2 == 0:
        move_right = not move_right
    dx = SHADU_APPROACH_OFFSET if move_right else -SHADU_APPROACH_OFFSET
    return int(pt[0] + dx), int(pt[1])


def _shadu_wait_walk(win, timeout=SHADU_APPROACH_WALK_TIMEOUT):
    """右键走近后等走位结束；途中战斗/对话框出现立即返回接管。

    走位结束 = HUD 位置连续 SHADU_APPROACH_STABLE_POLLS 次读数相同
    （1s 间隔，同 _wait_awang_arrival）；走近点不可达人物原地不动时
    同样按连续读数相同提前结束，不空等超时；连续 4 次位置不可读按
    结束处理。每轮只截一帧，战斗/对话/位置同帧复用。
    返回 (状态, 描述)：状态 "engaged" / "settled" / "timeout"。
    """
    deadline = time.time() + timeout
    last = None
    unchanged = 0
    fails = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is not None:
            bgr = _bgr_frame(img)
            if is_in_battle_frame(bgr):
                return "engaged", "走近途中已进入战斗"
            if dialog_frame_score(bgr) >= DIALOG_FRAME_THRESHOLD:
                return "engaged", "走近途中对话框出现"
            pos = game_map.read_map_position(win, img=img)
        else:
            pos = None
        if pos is None:
            fails += 1
            if fails >= 4:
                return "settled", "位置连续不可读，按走位结束处理"
        else:
            fails = 0
            if pos == last:
                unchanged += 1
                if unchanged >= SHADU_APPROACH_STABLE_POLLS:
                    return "settled", "走位结束"
            else:
                unchanged = 0
            last = pos
        time.sleep(SHADU_APPROACH_POLL)
    return "timeout", f"走位等待超时（{timeout:.0f}s）"


def _shadu_click_once(win, pt):
    """点击 NPC 文案上方并短时判定结果，返回 (结果, 描述)。

    结果：
    - "engaged"：战斗/对话框已接管；
    - "moved"：点击让人物起步（HUD 位置变化）——被自动带向目标，交
      调用方等站定后重新定位再点（走动中不追点，防打断寻路）；
    - "none"：SHADU_CLICK_RESPONSE_WAIT 内人物未起步、无战斗/对话
      （距离过远/点空，2026-12-31 实机远距点击无任何响应）。
    每轮只截一帧，战斗/对话/位置判定同帧复用。
    """
    pos0 = game_map.read_map_position(win)
    human_click(win, pt[0], pt[1])
    log(f"[名望] 沙都修罗：已点击文案上方 @({pt[0]},{pt[1]})，"
        f"等待战斗/对话接管", "SYS")
    click_at = time.time()
    while True:
        img = win.capture(force_activate=False)
        if img is not None:
            bgr = _bgr_frame(img)
            if is_in_battle_frame(bgr):
                return "engaged", "点击后已进入战斗"
            if dialog_frame_score(bgr) >= DIALOG_FRAME_THRESHOLD:
                return "engaged", "点击后对话框出现"
            if _shadu_pos_moved(pos0,
                                game_map.read_map_position(win, img=img)):
                return "moved", "点击后人物起步（自动走近中）"
        if time.time() - click_at >= SHADU_CLICK_RESPONSE_WAIT:
            break
        time.sleep(SHADU_ENGAGE_POLL)
    return "none", (f"点击后 {SHADU_CLICK_RESPONSE_WAIT:.1f}s 内未进入"
                    f"战斗/对话、人物未起步")


def _shadu_click_and_verify(win, pt):
    """点击 NPC 文案上方并确认战斗/对话接管；无响应则右键走近再点。

    2026-12-05 实机教训：点击即判成功、20s 冷却后从第 1 路点重走的
    旧逻辑，会在「角色走到怪旁但没进战斗」时把角色带离怪物，任务
    死循环。现以「战斗/对话框出现」为唯一成功判据。
    2026-12-31 实机：站巡查点发现屏幕下方「沙都修罗」（离人物
    ≈280px），点文案上方 40px 连续 3 轮无响应——人物未起步、无战斗/
    对话；旧逻辑把它算作「点中未接管」后换点走远。现：
    - 点击后短时无响应（"none"）→ 右键点 NPC 侧向 90px 走近
      （右键=走位，同客栈阿旺）→ 等走位结束 → 重新扫描定位（镜头随
      人物移动，旧屏幕坐标已过期）→ 再点，最多 SHADU_APPROACH_MAX 次
      （左右侧各一）；
    - 点击让人物自己起步（"moved"，自动走近中）→ 等走位结束 → 重扫
      定位再点，最多 SHADU_RESETTLE_MAX 次；
    - 走近/走位后战斗、对话框出现（含晚到接管）即成功。
    返回 (是否接管, 描述)。
    """
    approaches = 0
    resettles = 0
    while True:
        # 晚到接管兜底：上一轮点击/走近的对话框或战斗可能刚出现，此刻
        # 不能再点世界（点击点可能落到对话框选项上）
        img = win.capture(force_activate=False)
        if img is not None:
            bgr = _bgr_frame(img)
            if is_in_battle_frame(bgr):
                return True, "已进入战斗"
            if dialog_frame_score(bgr) >= DIALOG_FRAME_THRESHOLD:
                return True, "对话框已出现"
        outcome, info = _shadu_click_once(win, pt)
        if outcome == "engaged":
            return True, info
        if outcome == "moved":
            if resettles >= SHADU_RESETTLE_MAX:
                return False, (f"{info}；重定位 {resettles} 次后仍未进入"
                               f"战斗/对话")
            resettles += 1
            log("[名望] 沙都修罗：点击后人物起步（自动走近中），等走位"
                "结束后重新定位再点", "SYS")
            _st, sinfo = _shadu_wait_walk(win)
        else:  # outcome == "none"：点击无响应（距离过远/点空）→ 走近
            if approaches >= SHADU_APPROACH_MAX:
                return False, (f"点击 {1 + resettles + approaches} 次、走近 "
                               f"{approaches} 次后仍未进入战斗/对话（{info}）")
            approaches += 1
            ap = _shadu_approach_point(win, pt, approaches)
            human_click(win, ap[0], ap[1], button="secondary")
            log(f"[名望] 沙都修罗：点击无响应（距离过远或点空），右键走近 "
                f"@({ap[0]},{ap[1]})（第 {approaches}/{SHADU_APPROACH_MAX} 次）",
                "WARN")
            _st, sinfo = _shadu_wait_walk(win)
        if _st == "engaged":
            return True, sinfo
        # 走动后 Alt+4 暂时屏蔽自动恢复（用户 2026-12-20 规则），重扫
        # 前重置标记让 _shadu_scan_npc 按需重新按
        app_utils.reset_alt4_clear()
        img = win.capture(force_activate=False)
        if img is not None:
            bgr = _bgr_frame(img)
            if is_in_battle_frame(bgr):
                return True, "走位途中已进入战斗"
            if dialog_frame_score(bgr) >= DIALOG_FRAME_THRESHOLD:
                return True, "走位途中对话框出现"
        pt2, ninfo = _shadu_scan_npc(win)
        if pt2 is None:
            return False, (f"走位结束（{sinfo}）后未能重新定位"
                           f"「{SHADU_NPC_TEXT}」（{ninfo}）")
        log(f"[名望] 沙都修罗：走位结束后重新定位「{SHADU_NPC_TEXT}」"
            f"@({pt2[0]},{pt2[1]})，再次点击", "SYS")
        pt = pt2


def _shadu_waypoint_order(pos):
    """路点按当前位置由近到远排序，返回 [(原序号, 坐标), ...]。

    2026-12-05 死循环教训：固定从第 1 路点重走会让站在第 5 路点、
    刚点过怪物的角色离开怪物；改为就近优先，重试留在当前区域。
    同距离保持原顺序（稳定排序）；位置不在蟠桃园时保持原顺序。
    """
    indexed = list(enumerate(SHADU_WAYPOINTS, 1))
    if pos is None or pos[0].strip() != SHADU_MAP:
        return indexed
    px, py = pos[1], pos[2]
    return sorted(indexed, key=lambda it: ((it[1][0] - px) ** 2
                                           + (it[1][1] - py) ** 2, it[0]))


def _shadu_waypoint_click_miss(idx):
    """固定路点「点中未接管」计数；达到上限返回 True（该点应放弃）。

    只对同一路点连续计数，处理有进展（扫完/前往失败/换点）即清零。
    上限用于防面板同名文案漏排除等误命中把搜索永远卡在一个路点——
    2026-12-13 用户规则：不允许卡死。
    """
    global _shadu_waypoint_miss_idx, _shadu_waypoint_miss
    if _shadu_waypoint_miss_idx != idx:
        _shadu_waypoint_miss_idx = idx
        _shadu_waypoint_miss = 0
    _shadu_waypoint_miss += 1
    return _shadu_waypoint_miss >= SHADU_WAYPOINT_MISS_MAX


def _shadu_waypoint_miss_reset():
    """路点处理有进展后清零连续「点中未接管」计数。"""
    global _shadu_waypoint_miss_idx, _shadu_waypoint_miss
    _shadu_waypoint_miss_idx = None
    _shadu_waypoint_miss = 0


def _shadu_search_npc(win):
    """就近遍历固定路点找沙都修罗；本轮扫完未找到则下一轮重新开始。

    返回 (是否已确认接管, 描述)：只有点击后出现战斗/对话框才算成功；
    点中但未接管返回 False（由限频重试在本区域再试），**不得继续
    往远路点走**——否则会重现 2026-12-05 的「走到怪旁没点中→走远」
    死循环；同一路点连续 SHADU_WAYPOINT_MISS_MAX 轮未接管才放弃
    （防误命中卡死）。固定路点按当前位置由近到远
    （_shadu_waypoint_order）。
    固定路点本轮全部扫完仍未找到 → 清空 _shadu_waypoint_seen，下一轮
    继续从当前位置最近的路点循环搜索直到触发词消失（2026-12-31 用户：
    全图巡查意义不大，去掉网格巡查；固定路点循环搜索不卡死）。
    路点进度按 _shadu_waypoint_seen 跨调用累计：follow 单次跟踪超时
    （300s）会重入本函数，已扫点跳过、不重复走同一点。
    """
    global _shadu_waypoint_seen
    close_scene_panels(win, "名望")
    pos = game_map.read_map_position(win)
    if pos is None or pos[0].strip() != SHADU_MAP:
        # 坐标化寻路（2026-11-21 起统一路径，2026-11-30 固化）：跨图由
        # start_navigation 自动经世界地图进入，这里不预开地图。
        loc = "识别失败" if pos is None else f"{pos[0]}[{pos[1]},{pos[2]}]"
        log(f"[名望] 沙都修罗：不在{SHADU_MAP}（{loc}），"
            f"坐标寻路将自动前往", "SYS")
    call_deadline = time.time() + SHADU_SEARCH_CALL_BUDGET
    tried = False
    for idx, target in _shadu_waypoint_order(pos):
        if idx in _shadu_waypoint_seen:
            continue  # 本轮已扫过（跨 follow 调用累计）
        if tried and time.time() >= call_deadline:
            # 单次调用限时（见 SHADU_SEARCH_CALL_BUDGET）：已扫路点跨调用
            # 保留，交回 follow 主循环后再由限频重试继续剩余路点
            return False, (f"路点搜索继续中（已扫 "
                           f"{len(_shadu_waypoint_seen)}/"
                           f"{len(SHADU_WAYPOINTS)} 个）")
        tried = True
        # 已在当前搜索点容差内且站定：跳过开图+标定点击，直接扫描 NPC
        still, _pos = game_map.near_and_still(
            win, SHADU_MAP, target[0], target[1], SHADU_POS_TOLERANCE)
        if still:
            log(f"[名望] 沙都修罗：已在第 {idx}/{len(SHADU_WAYPOINTS)} 个"
                f"搜索点 {target} 附近，跳过寻路", "INFO")
        else:
            # 坐标化寻路：按路点目标坐标开图标定点击
            ok, info, _pt = map_nav.start_navigation(
                win, SHADU_MAP, target[0], target[1],
                log_fn=lambda m: log(f"[名望][坐标] {m}", "INFO"))
            if not ok:
                # 单点前往失败不再终止整次搜索（2026-12-13 实机：小地图
                # 打开失败时旧逻辑在同一个点上无限重试，其余路点从未
                # 被访问）；继续下一个路点。
                _shadu_waypoint_seen.add(idx)
                _shadu_waypoint_miss_reset()
                log(f"[名望] 沙都修罗：第 {idx} 个搜索点 {target} 前往"
                    f"失败：{info}，继续下一个", "WARN")
                continue
            log(f"[名望] 沙都修罗：按坐标 {target} 点击第 "
                f"{idx}/{len(SHADU_WAYPOINTS)} 个搜索点，"
                f"前往{SHADU_MAP}[{target[0]},{target[1]}]", "SYS")
            app_utils.reset_alt4_clear()  # 寻路走动后 Alt+4 暂时屏蔽自动恢复
        time.sleep(1.0)  # 等自动寻路启动
        close_scene_panels(win, "名望")
        arrived, ainfo = _shadu_wait_arrive(win, target)
        if "战斗中" in ainfo:
            return False, ainfo
        if arrived and not _shadu_wait_still(win, target):
            log(f"[名望] 沙都修罗：第 {idx} 个搜索点到达后未确认站定"
                f"（{SHADU_STANDSTILL_TIMEOUT:.1f}s），照常扫描", "INFO")
        pt, ninfo = _shadu_scan_npc(win)
        if pt is None:
            _shadu_waypoint_seen.add(idx)
            _shadu_waypoint_miss_reset()
            log(f"[名望] 沙都修罗：第 {idx} 个搜索点{ainfo}，{ninfo}，"
                f"继续下一个", "INFO" if arrived else "WARN")
            continue
        engaged, einfo = _shadu_click_and_verify(win, pt)
        if not engaged:
            if _shadu_waypoint_click_miss(idx):
                # 连续多轮点中却未接管：按误命中处理（防卡死）
                _shadu_waypoint_seen.add(idx)
                _shadu_waypoint_miss_reset()
                log(f"[名望] 沙都修罗：第 {idx} 个搜索点连续 "
                    f"{SHADU_WAYPOINT_MISS_MAX} 轮点击{SHADU_NPC_TEXT}"
                    f"未接管（{einfo}），转下一个搜索点", "WARN")
                continue
            # 找到并点过但未接管：留在本区域由限频重试再点，不得走远；
            # 该点不标记已扫，重试时按就近优先仍回到同一区域
            return False, (f"已点击{SHADU_NPC_TEXT}文案上方但未接管"
                           f"（第 {idx} 个搜索点，{ainfo}，{ninfo}；"
                           f"{einfo}）")
        _shadu_waypoint_miss_reset()
        return True, (f"已点击{SHADU_NPC_TEXT}上方 @({pt[0]},{pt[1]})"
                      f"（第 {idx} 个搜索点，{ainfo}，{ninfo}；{einfo}）")
    # 固定路点本轮全部扫完仍未找到：清空已扫记录，下一轮从离当前
    # 位置最近的路点重新开始（2026-12-31 用户：全图巡查意义不大，
    # 去掉网格巡查；固定路点循环搜索直到触发词消失，不卡死）
    _shadu_waypoint_seen = set()
    _shadu_waypoint_miss_reset()
    log(f"[名望] 沙都修罗：{len(SHADU_WAYPOINTS)} 个固定搜索点本轮均未"
        f"找到「{SHADU_NPC_TEXT}」，重新开始下一轮固定路点搜索", "WARN")
    return False, (f"{len(SHADU_WAYPOINTS)} 个固定搜索点本轮均未找到"
                   f"「{SHADU_NPC_TEXT}」，下一轮重新搜索")


def _handle_shadu_xiuluo(win, items, img_np):
    """沙都修罗搜索状态机（follow extras 通道，每轮询一次）。

    追踪面板文案含「根据三张蟠桃园残像所示位置」（或短词「蟠桃园残像」）
    时执行搜索链：不在蟠桃园先经世界地图进入 → 固定搜索点依次寻路 +
    世界区域 OCR 找 NPC（排除追踪面板同名文案）→ 找到点名字上方 40px
    （点击无响应则右键走近再点，见 _shadu_click_and_verify）；固定路点
    本轮全部扫完未找到则清空已扫记录、下一轮继续循环搜索直到触发词
    消失（2026-12-31 用户：全图巡查意义不大，去掉网格巡查）。
    全链失败限频重试；点击成功后冷却让对话/战斗接管，防重复点 NPC；
    对话框在场时暂停搜索（先由对话表/剧情兜底推进，防误点 NPC）。
    触发词连续缺失 SHADU_ABSENT_RESET 轮询复位状态。
    返回是否已处理（点击了 NPC）。
    """
    global _shadu_next_try_at, _shadu_click_until, _shadu_absent
    sig = _seal_sig(items)
    if not _shadu_trigger(sig):
        if battle_watch_in_battle():
            # 战斗中任务追踪面板不可读（follow 战斗帧只 OCR 对话区），
            # 触发词「缺席」不是任务完成信号——不得累计缺失/复位状态
            # （否则战后已扫路点进度被清、重走一轮）。
            return False
        _shadu_absent += 1
        if _shadu_absent >= SHADU_ABSENT_RESET:
            _reset_shadu_state()
        return False
    _shadu_absent = 0
    now = time.time()
    if now < _shadu_next_try_at or now < _shadu_click_until:
        return False
    # 对话框在场先让对话处理（选项表/剧情兜底推进后再搜索，防对话期间
    # 走到 NPC 处误点）。此检查仅在冷却结束后的搜索尝试时执行（≤1 次/5s），
    # 不在每轮询热路径上。
    img = win.capture(force_activate=False)
    if img is not None and dialog_frame_score(_bgr_frame(img)) \
            >= DIALOG_FRAME_THRESHOLD:
        return False
    ok, info = _shadu_search_npc(win)
    if ok:
        _shadu_click_until = time.time() + SHADU_CLICK_COOLDOWN
        log(f"[名望] 沙都修罗：{info}", "SYS")
        return True
    _shadu_next_try_at = time.time() + SHADU_RETRY_AFTER
    log(f"[名望] 沙都修罗：{info}，{SHADU_RETRY_AFTER:.0f}s 后重试", "WARN")
    return False
