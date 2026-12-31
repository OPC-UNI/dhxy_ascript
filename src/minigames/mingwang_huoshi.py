"""名望·祸世妖姬（人族·中级）：菩提祖师 → 到目标坐标猎杀小罗刹鬼姬（暗雷战斗）。

流程（2026-12-31 实机全流程标定，一生所爱-子曰·某某人，看板中级卡片）：
- 山河名望看板接取「祸世妖姬」→ 瑶姬之魂台词「方寸山的菩提祖师预知到了
  一些事情，去看看有什么能帮忙的吧。」（无选项，点屏关闭）→ 追踪
  「看看方寸山菩提祖师有什么需要帮忙的。」点绿字「菩提祖师」自动寻路
  （地府→会传送道士→方寸山→方寸大殿）到菩提祖师处自动弹三选项对话
  「要善于从最简单的事情中学得最深奥的道理和最厉害的法术，比如睡觉。」
  选「过来瞧瞧菩提祖师有什么需要帮忙的？」（DIALOG_OPTION_MAP）→ 三选项
  对话「少侠为我人族立下诸多功劳，早已是声名远播啊，吾一梦百日，看到
  大雁塔内又逃出诸多小妖，而其中以罗刹鬼姬魅惑世人，祸患最大，还请
  少侠去捉拿逃逸妖魔，护卫一方安宁。」选「是瑶姬大人遣我过来帮忙的」
  （DIALOG_OPTION_MAP）→ 无选项台词「那便请少侠去四处巡逻一番，捉拿1只
  小罗刹鬼姬吧！」（DIALOG_SKIP_TEXTS 点屏推进）。
- 追踪变为「到长寿村外(39，13)猎杀1只小罗刹鬼姬。」：地图+坐标随实例
  动态给出，其中「长寿村外(39，13)」是亮绿下划线导航链接（唯一带下划线
  链接，引擎默认绿字点击即可）；「小罗刹鬼姬」是纯绿字任务名（无下划线，
  track_task 下划线/坐标行优选不会点到它）。点链接自动寻路（跨图经会
  传送道士 → 长寿村外落地 → 走到目标坐标）。
- 到达目标地图并稳定（目标地图从追踪文案动态解析）+ 已见位移（寻路启动）
  → 飞行驭器降落（zuoqi.ensure_landed，降落后关面板防遮挡）→ 点世界
  地面模拟行走催发暗雷遭遇战（同蛟魔复仇暗雷战斗：暗雷按走动步数触发、
  站定不遇敌；2026-12-31 实机：到达长寿村外[39,13] 站定 2 分钟未遇敌，
  右键点地面起步后 ~3s 即开战）。遭遇战为 2×小罗刹鬼姬 + 逃逸的妖魔
  （战斗由 follow_task/battle 线程托管自动战斗）。
- 战斗胜利 → 角色自白台词「这下可以向菩提祖师复命了！」（无选项，
  DIALOG_SKIP_TEXTS 点屏推进）→ 追踪面板消失 = 任务完成（无需回菩提
  祖师复命；今日已完成 +1，卡槽换新任务）。

状态机（follow extras 通道，每轮询一次）：
- phase 0（_hs_step_arrival）：点链接后须先见位移（寻路启动）才允许降落
  （防对话/遮挡吞点击后原地误判到达：追踪文案在菩提祖师第三屏对话期间
  就切换为猎杀文案，follow 外层会先点一次链接——该次点击可能被对话
  吞掉）。无位移达 HS_MOVE_STUCK_MAX 轮询 → 先让对话处理（对话框在场
  时点击链接会被吞掉，交共享推进/选项表），无对话框则重点追踪坐标链接；
  已在目标地图且连续 HS_STUCK_CYCLES_ARRIVE 个周期仍无位移（断点续跑时
  已站在目的地）→ 视为已到达放行。
- 到达判定：位置连续 HS_ARRIVE_POLLS 轮稳定（容差 HS_POS_TOLERANCE）且
  当前位置地名与解析出的目标地图一致 → 降落 → phase 1。
- phase 1（_hs_step_wait_battle）：已降落，等暗雷遭遇战斗；确认站定
  （WalkGuard 位置文字区像素比对）且无标准对话框即右键点击下一个走位点
  催发暗雷（四点对角轮换、两次点击最小间隔 HS_WALK_MIN_INTERVAL），
  走动中一律不点（世界点击规则）。

import 期零副作用；不 import tasks/*。
"""
import re
import time

from ..core.app_utils import log, human_click
from ..device import map as game_map
from ..device import task_tracker, zuoqi
from ..device.dialog_common import (WalkGuard, dialog_frame_score,
                                     DIALOG_FRAME_THRESHOLD)
from .mingwang_common import (_seal_dialog_blocking, _seal_frame, _seal_pos,
                              _seal_sig)

# 追踪触发词：猎杀阶段文案「到<地图>(X,Y)猎杀1只小罗刹鬼姬。」领取后第一
# 阶段「看看方寸山菩提祖师有什么需要帮忙的」不含这些词——该阶段由引擎
# 默认绿字点击「菩提祖师」，本状态机不介入（任务标题「祸世妖姬」两阶段
# 都在，不能作触发词）。多短词 OR 兜底 OCR 拆行/漏字。
HS_TASK_KEYWORDS = ("小罗刹鬼姬", "猎杀1只")
# 目标地图解析：「到<地图>(X,Y)猎杀」——_seal_sig 去标点后坐标数字紧贴
# 地图名（「到长寿村外3913猎杀1只…」），先删数字再匹配；匹配失败时在
# 「到」后窗口内找已知世界地图名兜底（WORLD_MAP_LABELS 键，含长寿村外）。
HS_MAP_RE = re.compile(r"到([一-鿿]{2,8}?)(?:猎杀|狩猎|猎殺)")
HS_MAP_SUFFIX_RE = re.compile(r"(?:附近|一带|之内|以内|内|中|的)+$")
_HS_ANCHOR_WORDS = ("猎杀", "狩猎", "猎殺")
HS_ABSENT_RESET = 5            # 触发词连续缺失轮询数 → 复位（空 OCR 帧不计）
HS_POS_CHECK_INTERVAL = 1.0   # 位置地名 OCR 最小间隔（秒；轮询热路径限频）
HS_ARRIVE_POLLS = 3           # 到达判定：位置连续稳定轮询数（同五庄封印/显形镜）
HS_POS_TOLERANCE = 3          # 坐标稳定容差（像素，同显形镜）
HS_MOVE_DELTA = 5             # 判定寻路已启动的位移阈值（同显形镜）
HS_MOVE_STUCK_MAX = 4         # 点链接后位置连续不变轮询数 → 重点链接
HS_STUCK_CYCLES_ARRIVE = 3    # 已在目标地图且连续重点周期仍无位移 → 视为已到达
HS_LAND_RETRY_AFTER = 5.0     # 降落失败（战斗中/面板未开）后的重试间隔（秒）
# 坐标链接下划线：2026-12-31 实机下划线 y=270 x40..162（长 123px），文字
# 笔画连排 ≤13px → 20px 阈值可区分（同 task_tracker 统一下划线规则）；
# 「小罗刹鬼姬」是纯绿字无下划线，不会进 runs。
HS_UNDERLINE_MIN_LEN = 20
# 点击 y = 下划线段所在行 y - 8：实测文字行 y254~267 / 下划线 y270（中心
# 262），实机按 (101,262) 点「长寿村外(39，13)」链接成功触发自动寻路。
HS_UNDERLINE_Y_OFFSET = 8
# 等战斗阶段的站定判定与走位（同蛟魔复仇暗雷战斗 2026-11-25 校准节奏）：
# 暗雷按走动步数触发、站定不遇敌，确认站定后立即点下一个走位点。
HS_WALK_CHECK_INTERVAL = 0.5  # 站定判定/走位检查最小间隔（秒；像素比对 ~0.1ms）
HS_WALK_MIN_INTERVAL = 2.0    # 两次走位点击最小间隔（秒，防起步前连点）
# 走位点（窗口坐标，四点轮换）：安全世界区四角、相邻两点对角穿越屏幕；
# 避开左上任务追踪/左下自动战斗/右侧血蓝与技能栏/顶部状态栏/底部技能栏；
# 右键点地面才是走到该点（左键=选择/交互，2026-11-24 用户实机纠正）。
HS_WALK_POINTS = ((430, 660), (950, 230), (950, 660), (430, 230))

# 状态机：0=等寻路启动/到达/降落；1=已到达并降落，等战斗（点地面走位
# 催发暗雷；保持到触发词连续缺失复位/新任务领取复位）。
_hs_phase = 0
_hs_target = None             # 解析出的目标地图名
_hs_missing = 0               # 触发词连续缺失轮询数（≥HS_ABSENT_RESET 复位）
_hs_pos_at = 0.0              # 上次位置/站定检测时间（限频）
_hs_land_at = 0.0             # 上次降落尝试时间（重试间隔）
_hs_warned = False            # 目标地图解析失败已告警（每状态实例一次）
_hs_need_move = True          # 点链接后须先见位移才允许降落（防原地误判）
_hs_walk_from = None          # 位移验证起点位置
_hs_move_stuck = 0            # 点链接后位置连续不变轮询数
_hs_stuck_cycles = 0          # 已在目标地图时连续重点周期数
_hs_stable = 0                # 位置连续稳定轮询数（到达判定）
_hs_last_pos = None           # 上次位置
_hs_walk_click_at = 0.0       # 上次走位点击时间（连点保护间隔）
_hs_walk_idx = 0              # 走位点轮换下标
# 等战斗阶段的站定判定（WalkGuard：位置文字区像素直接信号 + 长时「移动」
# 坐标 OCR 复核，零 OCR 常规路径）：走动中不点世界（规则 13），站定即续走
_hs_walk_guard = WalkGuard()


def _reset_huoshi_state():
    """祸世妖姬状态机复位（新任务领取成功/触发词连续缺失）。"""
    global _hs_phase, _hs_target, _hs_missing, _hs_pos_at, _hs_land_at, \
        _hs_warned, _hs_need_move, _hs_walk_from, _hs_move_stuck, \
        _hs_stuck_cycles, _hs_stable, _hs_last_pos, _hs_walk_click_at, \
        _hs_walk_idx
    _hs_phase = 0
    _hs_target = None
    _hs_missing = 0
    _hs_pos_at = 0.0
    _hs_land_at = 0.0
    _hs_warned = False
    _hs_need_move = True
    _hs_walk_from = None
    _hs_move_stuck = 0
    _hs_stuck_cycles = 0
    _hs_stable = 0
    _hs_last_pos = None
    _hs_walk_click_at = 0.0
    _hs_walk_idx = 0
    _hs_walk_guard.reset()


def _hs_trigger(sig):
    """追踪面板文案是否触发祸世妖姬猎杀阶段（小罗刹鬼姬）。"""
    return any(kw in sig for kw in HS_TASK_KEYWORDS)


def _hs_stall_veto(sig):
    """站定看门狗豁免：猎杀阶段状态机自管寻路到达与走位催战。"""
    return _hs_trigger(sig)


def _hs_target_map(sig):
    """从追踪文案解析目标地图名（「到<地图>(X,Y)猎杀」）；失败返回 None。

    _seal_sig 去标点后坐标数字紧贴地图名（「到长寿村外3913猎杀」），
    先删数字再正则；正则失败时在「到」后 12 字窗口内找已知世界地图名
    兜底（OCR 把「猎杀」读花时仍能解析）。
    """
    s = re.sub(r"\d+", "", sig or "")
    m = HS_MAP_RE.search(s)
    if m is not None:
        name = HS_MAP_SUFFIX_RE.sub("", m.group(1))
        if len(name) >= 2 and name not in _HS_ANCHOR_WORDS:
            return name
    i = s.find("到")
    if i >= 0:
        window = s[i + 1:i + 13]
        for key in sorted(getattr(game_map, "WORLD_MAP_LABELS", {}),
                          key=len, reverse=True):
            if len(key) >= 3 and key in window:
                return key
    return None


def _hs_map_match(current, target):
    """当前位置地名与目标地图是否一致（等长 ≥3 字容 1 字 OCR 误读）。

    不做包含匹配：长寿村/长寿村外这类前缀地图会把途经地图误判为到达。
    """
    if not current or not target:
        return False
    if current.strip() == target.strip():
        return True
    current = current.strip()
    target = target.strip()
    if len(current) == len(target) >= 3:
        return sum(a != b for a, b in zip(current, target)) <= 1
    return False


def _hs_same_pos(a, b):
    """位置是否视为同一（地名相同、坐标差 ≤ HS_POS_TOLERANCE）。"""
    return (a is not None and b is not None
            and a[0].strip() == b[0].strip()
            and abs(a[1] - b[1]) <= HS_POS_TOLERANCE
            and abs(a[2] - b[2]) <= HS_POS_TOLERANCE)


def _hs_pending_runs(img_np):
    """追踪面板区坐标链接的亮绿下划线段 [(row_y, start_x, end_x), ...]。

    「小罗刹鬼姬」纯绿字无下划线不会进 runs；面板被遮挡/标题条模板
    未命中返回 []。img_np 为 RGB 整帧。
    """
    region = task_tracker.track_content_region(img_np)
    if region is None:
        return []
    l, t, r, b = region
    return task_tracker.underline_runs(img_np, l, t, r, b,
                                       min_len=HS_UNDERLINE_MIN_LEN,
                                       all_runs=True)


def _click_hs_link(win, img_np):
    """点击追踪坐标链接（最靠前的亮绿下划线段）；无则返回 False。"""
    runs = _hs_pending_runs(img_np)
    if not runs:
        return False
    row_y, start, end = runs[0]
    pt = (int((start + end) // 2), int(row_y - HS_UNDERLINE_Y_OFFSET))
    human_click(win, pt[0], pt[1])
    log(f"[名望] 祸世妖姬：已点击追踪坐标链接 @({pt[0]},{pt[1]})", "SYS")
    return True


def _hs_walk_click(win):
    """右键点击世界地面模拟玩家行走（催发暗雷遇敌）；返回描述文案。"""
    global _hs_walk_idx
    x, y = HS_WALK_POINTS[_hs_walk_idx % len(HS_WALK_POINTS)]
    _hs_walk_idx += 1
    human_click(win, x, y, button="secondary")
    return f"已点击世界地面 ({x},{y}) 模拟行走，等待暗雷遇敌"


def _hs_step_arrival(win, items, img_np, now):
    """phase 0：等寻路启动 → 到达目标地图稳定 → 飞行驭器降落 → phase 1。

    点链接后须先见位移（寻路启动）才允许降落：追踪文案在菩提祖师第三屏
    对话期间就切换为猎杀文案，follow 外层先点一次链接可能被对话框吞掉，
    原地「位置稳定」不得误判到达。无位移达 HS_MOVE_STUCK_MAX 轮询 →
    对话框在场交共享推进（点击链接会被对话框吞掉），无对话框则重点
    追踪坐标链接；已在目标地图且连续 HS_STUCK_CYCLES_ARRIVE 个周期仍无
    位移（断点续跑时人物已站在目的地）→ 视为已到达放行。到达后执行
    zuoqi.ensure_landed 降落并关面板，随后进入走位催战阶段。
    返回是否已处理（执行了降落/重试点击）。
    """
    global _hs_phase, _hs_land_at, _hs_stable, _hs_last_pos, _hs_need_move, \
        _hs_walk_from, _hs_move_stuck, _hs_stuck_cycles, _hs_target
    pos = _seal_pos(win, items)
    if pos is None:
        return False  # 位置不可读（加载/飞行过渡帧）：下轮再查
    if _hs_same_pos(pos, _hs_last_pos):
        _hs_stable += 1
    else:
        _hs_stable = 1
    _hs_last_pos = pos
    if _hs_need_move:
        if _hs_walk_from is None:
            _hs_walk_from = pos
        if (pos[0].strip() != _hs_walk_from[0].strip()
                or abs(pos[1] - _hs_walk_from[1]) > HS_MOVE_DELTA
                or abs(pos[2] - _hs_walk_from[2]) > HS_MOVE_DELTA):
            _hs_need_move = False
            _hs_stable = 0
            _hs_move_stuck = 0
            _hs_stuck_cycles = 0
            log("[名望] 祸世妖姬：寻路已启动，前往目标坐标", "INFO")
        else:
            _hs_move_stuck += 1
            if _hs_move_stuck >= HS_MOVE_STUCK_MAX:
                _hs_move_stuck = 0
                # 对话框在场先让对话处理（点击链接会被对话框吞掉）
                blocking, no_option = _seal_dialog_blocking(win, items,
                                                            img_np)
                if blocking:
                    return no_option
                if _hs_target is not None \
                        and _hs_map_match(pos[0], _hs_target):
                    _hs_stuck_cycles += 1
                else:
                    _hs_stuck_cycles = 0
                if _hs_stuck_cycles >= HS_STUCK_CYCLES_ARRIVE:
                    _hs_need_move = False
                    _hs_stable = 0
                    log("[名望] 祸世妖姬：多次点击链接仍无位移，"
                        "视为已到达", "WARN")
                elif _click_hs_link(win, img_np):
                    log("[名望] 祸世妖姬：寻路未启动，已重新点击追踪坐标链接",
                        "WARN")
                    _hs_walk_from = pos
            return False
    if _hs_stable < HS_ARRIVE_POLLS:
        return False
    if _hs_target is None or not _hs_map_match(pos[0], _hs_target):
        return False  # 跨图寻路途中（或目标地图未解析）：尚未到达
    if now - _hs_land_at < HS_LAND_RETRY_AFTER:
        return False  # 降落失败后的重试间隔未到
    _hs_land_at = now
    log(f"[名望] 祸世妖姬：已到达{_hs_target}并稳定，执行降落", "SYS")
    ok, info = zuoqi.ensure_landed(win)
    _closed, cinfo = zuoqi.close_feixingyuqi_panel(win)  # 降落后面板保持打开
    log(f"[名望] 祸世妖姬：降落{'成功' if ok else '失败'}：{info}；{cinfo}",
        "SYS" if ok else "WARN")
    if not ok:
        return False  # 战斗中/面板瞬态失败：按间隔重试
    _hs_phase = 1
    _hs_walk_guard.reset()  # 进入等战斗阶段：站定判定从零建基线
    return True


def _hs_step_wait_battle(win, items, now):
    """phase 1：已到达并降落，等暗雷遭遇战斗；站定即续走（催发暗雷）。

    战斗由 follow_task/battle 线程托管，本步骤不做战斗操作。暗雷按走动
    步数触发、站定不遇敌（同蛟魔复仇 2026-11-25 实机）；确认站定后立即
    点下一个走位点，人物几乎持续走动：
    - 站定用 WalkGuard 直接信号（位置文字区像素比对 + 长时「移动」坐标
      OCR 复核，常规路径零 OCR，~0.1ms/次）；
    - 走动中一律不点世界（规则 13：世界点击会打断自动寻路）；
    - 标准对话框在场不点（交给对话处理链，防抢点）；
    - 两次点击间隔 HS_WALK_MIN_INTERVAL 防起步前连点。
    返回是否已处理（点了世界地面）。
    """
    global _hs_walk_click_at
    rgb, bgr = _seal_frame(win, items)
    if rgb is None:
        return False  # 无帧（加载/截窗失败）：下轮再查
    if _hs_walk_guard.walking(win, img=rgb) is not False:
        return False  # 走动中/无法判断：不点世界（防打断寻路）
    if bgr is not None and dialog_frame_score(bgr) >= DIALOG_FRAME_THRESHOLD:
        return False  # 标准对话框在场：交给对话处理链，不抢点世界
    if now - _hs_walk_click_at < HS_WALK_MIN_INTERVAL:
        return False  # 连点保护（点击生效起步有延迟）
    _hs_walk_click_at = now
    _hs_walk_guard.reset()  # 点击后按新基线重新判定走动/站定
    desc = _hs_walk_click(win)
    log(f"[名望] 祸世妖姬：站定仍未触发战斗，{desc}", "SYS")
    return True


def _handle_huoshi(win, items, img_np):
    """祸世妖姬执行状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「小罗刹鬼姬」「猎杀1只」等猎杀阶段文案（领取后
    「看看方寸山菩提祖师…」阶段不触发，由引擎默认绿字点击「菩提祖师」；
    菩提祖师两屏三选项对话由 DIALOG_OPTION_MAP 处理、第三屏无选项台词
    由 DIALOG_SKIP_TEXTS 推进）。流程：追踪坐标链接由引擎默认绿字点击
    自动寻路（跨图到达目标坐标）；phase 0 等位移启动 + 到达稳定（地图
    与追踪文案解析一致）→ 飞行驭器降落；phase 1 走位催发暗雷战斗（战斗
    由 follow_task/battle 线程托管）；战斗胜利追踪消失即任务完成。
    触发词连续 HS_ABSENT_RESET 轮缺失即复位（空 OCR 帧为战斗心跳/加载
    过渡，不计缺失，防战斗中清掉已降落状态导致战后重复降落）。
    返回是否已处理（执行了降落/点地面走位/重点链接）。
    """
    global _hs_missing, _hs_target, _hs_warned, _hs_pos_at
    sig = _seal_sig(items)
    if not _hs_trigger(sig):
        if sig:  # 空 OCR 帧不计缺失（战斗中面板不可见）
            _hs_missing += 1
            if _hs_missing >= HS_ABSENT_RESET:
                _reset_huoshi_state()
        return False
    _hs_missing = 0
    target = _hs_target_map(sig)
    if target is not None and _hs_target is None:
        _hs_target = target
        log(f"[名望] 祸世妖姬：目标地图{target}，点击追踪坐标链接后"
            f"到达并降落，走位催发暗雷战斗", "SYS")
    elif target is None and _hs_target is None and not _hs_warned:
        _hs_warned = True
        log("[名望] 祸世妖姬：追踪文案未解析出目标地图", "WARN")
    now = time.time()
    if _hs_phase == 1:
        if now - _hs_pos_at < HS_WALK_CHECK_INTERVAL:
            return False
        _hs_pos_at = now
        return _hs_step_wait_battle(win, items, now)
    if now - _hs_pos_at < HS_POS_CHECK_INTERVAL:
        return False
    _hs_pos_at = now
    return _hs_step_arrival(win, items, img_np, now)
