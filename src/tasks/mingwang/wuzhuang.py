"""名望·五庄封印（追踪双链接 → 坐标稳定到达 → 任务储物格用唤风符）。"""
import re
import time

from ...core.app_utils import log, human_click
from ...device import items as item_catalog
from .common import (_bag_box_on_frame, _close_bag_quiet,
                     _seal_dialog_blocking, _seal_link_color,
                     _seal_link_point, _seal_pos, _seal_sig,
                     _use_task_item, reset_dialog_advance_state)

# ---- 五庄封印（仙族）执行：追踪双链接 → 到达 → 任务储物格用唤风符 ----
# 用户 2026-11-10 流程：追踪面板出现两个「X藏之位」绿字链接（五行任选
# 两个，2026-11-17 用户确认：金/木/水/火/土 都可能，实机已见
# 金藏+土藏、水藏+火藏）→ 点第一个 → 寻路到达 → 打开背包任务储物格
# （与修罗回城符同一格）→ 右键使用唤风符（mingwang_huanfengfu）。用符后
# 当前链接**由亮绿变红**（可能立刻、也可能战斗结束后变红）或坐标离开
# 五庄观 = 该点完成，改点另一个未完成的；两个点都完成后只等任务整体消失
# （follow 判定）。到达判定复用五倍显形镜的「位置连续稳定」逻辑
# （XIANXINGJING_ARRIVE_POLLS=3）。
# **封印点从追踪文案动态解析**（2026-11-17 实机教训：旧版写死火藏/木藏，
# 实机轮到「金藏之位+土藏之位」时颜色判定全落空——状态机认不出已完成，
# 日志还一直报火藏，空转到超时）：目标元素 = 追踪签名里所有「X藏」
# 的规范字，按文本顺序；当前目标 = 第一个未变红的，完成顺序两种都支持。
SEAL_TASK_KEYWORD = "五庄"              # 追踪面板任务名关键词（五庄封印）
SEAL_MAP = "五庄观"                     # 任务地图（离开即视为本点完成）
SEAL_ELEM_ALIASES = {                   # 「X藏」OCR 形近字 → 五行规范字
    "金": "金", "全": "金",
    "木": "木", "未": "木", "本": "木",
    "水": "水",
    "火": "火", "灭": "火",
    "土": "土", "士": "土",
}
SEAL_LINK_NAME_SUFFIX = "藏之位"         # 日志/展示用全名（X + 后缀）
SEAL_ARRIVE_POLLS = 3                   # 位置连续稳定轮询数判定到达（同显形镜）
SEAL_POS_TOLERANCE = 3                  # 坐标稳定容差（像素，同显形镜）
SEAL_MOVE_DELTA = 5                     # 判定寻路已启动的位移阈值（同显形镜）
SEAL_MOVE_STUCK_MAX = 4                 # 点链接后位置连续不变轮询数 → 重点链接
# 封印链接出现后必须先见位移（寻路启动）才允许用符：清风对话点在五庄观，
# 领取/对话后站在原地同样「位置稳定」，旧逻辑会把它当到达封印点直接
# 右键唤风符（2026-11-20 实机：封印点文案出现 7 秒内原地用符，白耗一张，
# 15s 后重试才到真封印点生效）——同灵力镐「领取点防打空」教训。连续
# SEAL_STUCK_CYCLES_USE 个重点周期仍无位移视为已在封印点（断点续跑时人物
# 就站在封印点、点链接也不走动），放行到达判定。
SEAL_STUCK_CYCLES_USE = 3               # 连续重点周期仍无位移 → 放行用符
SEAL_USE_GRACE = 3.0                    # 用符后等待链接变红/传送的宽限（秒）
SEAL_USE_RETRY_AFTER = 15.0             # 链接仍未变红时的用符重试间隔（秒）
SEAL_USE_RETRY_MAX = 2                  # 每个封印点最多重试用符次数


# 用符后残留背包清理：对话框遮挡 bag_box 时 close_bag 会误报「背包未
# 打开」而实际仍开着（用户 2026-11-10 实测）；等对话框消失后按帧检测
# bag_box 再关，限频重试。
SEAL_BAG_CLOSE_INTERVAL = 2.0           # 残留背包检测/关闭最小间隔（秒）
SEAL_ITEM_ICON = item_catalog.icon("huanfengfu")  # 唤风符（用户素材 图31，46×47）
SEAL_ITEM_LABEL = "唤风符"
SEAL_ITEM_THRESHOLD = 0.8               # 物品图标匹配阈值（静态图标）
SEAL_ITEM_FIND_TIMEOUT = 10.0           # 任务储物格中查找唤风符的时限（秒）
# 状态机（对齐五倍显形镜）：0=等到达；1=已用符等结果。
# 不做战斗判定——战斗由 follow_task/battle 线程托管；战斗结束后任务
# 若已从追踪面板消失，follow 直接判定完成（用户 2026-11-10 规则）。
_seal_phase = 0
_seal_elems = []            # 封印点元素（规范字，按追踪文案顺序；动态解析）
_seal_link_idx = 0          # 当前目标在 _seal_elems 中的下标
_seal_stable = 0            # 位置连续稳定轮询数
_seal_last_pos = None       # 上次位置
_seal_need_move = True      # 封印链接出现后须先见位移才允许用符（防原地打空）
_seal_walk_from = None      # 点链接时的位置（移动验证起点）
_seal_move_stuck = 0        # 点链接后位置连续不变轮询数
_seal_stuck_cycles = 0      # 连续重点周期数（无位移 → 视为已在封印点）
_seal_use_at = 0.0          # 上次用符时间（宽限窗口起点）
_seal_use_retries = 0       # 当前封印点用符重试次数
_seal_missing = 0           # 追踪文案不含五庄的连续轮询数（≥5 复位）
_seal_both_warned = False   # 两处完成/任务消失仅告警一次


_seal_bag_close_at = 0.0    # 上次残留背包检测时间（限频）


# ---- 五庄封印执行（追踪双链接 → 坐标稳定到达 → 任务储物格用唤风符）----
def _reset_seal_state():
    """五庄封印状态机复位（新任务领取成功/跨任务防残留）。"""
    global _seal_phase, _seal_elems, _seal_link_idx, _seal_stable, \
        _seal_last_pos, _seal_need_move, _seal_walk_from, _seal_move_stuck, \
        _seal_stuck_cycles, _seal_use_at, _seal_use_retries, _seal_missing, \
        _seal_both_warned, _seal_bag_close_at
    _seal_phase = 0
    _seal_elems = []
    _seal_link_idx = 0
    _seal_stable = 0
    _seal_last_pos = None
    _seal_need_move = True
    _seal_walk_from = None
    _seal_move_stuck = 0
    _seal_stuck_cycles = 0
    _seal_use_at = 0.0
    _seal_use_retries = 0
    _seal_missing = 0
    _seal_both_warned = False
    _seal_bag_close_at = 0.0
    reset_dialog_advance_state()  # 共享对话框推进/寻路保护状态（common）


def _seal_parse_links(sig):
    """从追踪签名解析封印点元素（规范字，按文本顺序）。

    追踪文案如「在五庄观找到金藏之位和土藏之位的风暴封印处」——五行
    任选两个（金木水火土，实机已见 金+土、水+火），链接名「X藏之位」。
    OCR 形近字经 SEAL_ELEM_ALIASES 归一；去重保序。追踪文案拆行不影响
    （签名是各 OCR 行规范化后拼接，无换行）。
    """
    elems = []
    for m in re.finditer(r"[金全木未本水火灭土士]藏", sig):
        el = SEAL_ELEM_ALIASES[m.group(0)[0]]
        if el not in elems:
            elems.append(el)
    return elems


def _seal_link_keywords(link_idx, elems=None):
    """目标元素的可匹配关键词（含 OCR 形近字别名），如 ('金藏',)。"""
    elems = _seal_elems if elems is None else elems
    if not elems:
        return ()
    el = elems[min(link_idx, len(elems) - 1)]
    return tuple(f"{a}藏" for a, canon in SEAL_ELEM_ALIASES.items()
                 if canon == el)


def _seal_link_name(link_idx):
    """目标元素全名（日志/展示用），如「金藏之位」。"""
    if not _seal_elems:
        return "封印点"
    el = _seal_elems[min(link_idx, len(_seal_elems) - 1)]
    return el + SEAL_LINK_NAME_SUFFIX


def _seal_pick_next(items, img_np, exclude=None):
    """除 exclude 外第一个未变红的封印点下标；无可选返回 None。

    完成顺序不固定（游戏可能让玩家先做任一封印点，2026-11-17 实机：
    文案「金藏+土藏」先走到金藏）——按颜色选下一个，而非固定 0→1。
    颜色读不出（None）按未完成处理（宁可多点一次）。
    exclude 用于「坐标离开五庄观视为本点完成」：链接可能仍是绿的，
    必须排除当前点再选另一个，否则会误判「两个都已完成」空转。
    """
    for i in range(len(_seal_elems)):
        if i == exclude:
            continue
        if _seal_link_color(items, img_np, _seal_link_keywords(i)) != "red":
            return i
    return None


def _seal_green_picker(items, img_np):
    """track_task green_picker：五庄封印按当前目标链接（动态元素）定位。

    `_seal_elems` 尚未由状态机解析时（引擎先于点绿字）就地按当前追踪
    文案解析，避免退回行级默认点击误点「唤风符」绿字链接。
    当前目标关键词未读出时退回任一封印链接。非五庄任务/无封印链接
    返回 None，保持 track_task 原有行级选择行为。
    """
    elems = _seal_elems or _seal_parse_links(_seal_sig(items))
    if not elems:
        return None
    idx = min(_seal_link_idx, len(elems) - 1)
    pt = _seal_link_point(items, img_np, _seal_link_keywords(idx, elems))
    if pt is not None:
        return pt
    for i in range(len(elems)):
        pt = _seal_link_point(items, img_np, _seal_link_keywords(i, elems))
        if pt is not None:
            return pt
    return None


def _click_seal_link(win, items, img_np, link_idx=None):
    """点击指定（默认当前）封印链接；未识别到返回 False（下轮询重试）。"""
    elems = _seal_elems or _seal_parse_links(_seal_sig(items))
    if not elems:
        return False
    idx = min(_seal_link_idx if link_idx is None else link_idx,
              len(elems) - 1)
    pt = _seal_link_point(items, img_np, _seal_link_keywords(idx, elems))
    if pt is None:
        for i in range(len(elems)):  # 目标未读出：退回任一封印链接
            pt = _seal_link_point(items, img_np, _seal_link_keywords(i, elems))
            if pt is not None:
                break
    if pt is None:
        return False
    human_click(win, pt[0], pt[1])
    log(f"[名望] 五庄封印：已点击"
        f"「{elems[idx] + SEAL_LINK_NAME_SUFFIX}」追踪链接 "
        f"@({pt[0]},{pt[1]})", "SYS")
    return True


def _use_huanfengfu(win):
    """五庄封印：任务储物格右键使用唤风符（见 _use_task_item）。"""
    return _use_task_item(win, SEAL_ITEM_ICON, SEAL_ITEM_LABEL)


def _seal_close_bag_if_open(win, items):
    """用符后残留背包清理：共享帧命中 bag_box 即关闭（限频重试）。

    对话框消失后按帧检测到再关（跟随轮询，限频 2s）。
    """
    global _seal_bag_close_at
    now = time.time()
    if now - _seal_bag_close_at < SEAL_BAG_CLOSE_INTERVAL:
        return
    if not _bag_box_on_frame(win, items):
        return
    _seal_bag_close_at = now
    log("[名望] 五庄封印：检测到残留背包，尝试关闭", "INFO")
    _close_bag_quiet(win)


def _seal_advance_if_done(win, items, img_np):
    """当前链接已变红（上一点完成/启动续跑）→ 自动前进并点下一个链接。

    下一个目标按颜色选（第一个未变红的），不依赖固定顺序；全部变红
    时只等任务整体消失。对话框在场时先让对话处理（点链接会被吞掉）。
    返回是否已处理（点击了下一个链接）。
    """
    global _seal_phase, _seal_link_idx, _seal_stable, _seal_last_pos, \
        _seal_need_move, _seal_walk_from, _seal_move_stuck, _seal_use_retries
    if not _seal_elems:
        return False
    if _seal_link_color(items, img_np,
                        _seal_link_keywords(_seal_link_idx)) != "red":
        return False
    next_idx = _seal_pick_next(items, img_np, exclude=_seal_link_idx)
    if next_idx is None:
        return False  # 两个点都已完成（或颜色未读出）：等任务消失
    pos = _seal_pos(win, items)
    if pos is None:
        return False
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    if not _click_seal_link(win, items, img_np, link_idx=next_idx):
        return False
    prev = _seal_link_name(_seal_link_idx)
    _seal_link_idx = next_idx
    _seal_phase = 0
    _seal_stable = 0
    _seal_last_pos = None
    _seal_need_move = True
    _seal_walk_from = pos
    _seal_move_stuck = 0
    _seal_use_retries = 0
    log(f"[名望] 五庄封印：{prev}已变红（此点已完成），改点"
        f"「{_seal_link_name(next_idx)}」", "SYS")
    return True


def _seal_wait_arrival(win, items, img_np, now):
    """phase 0：等寻路到达（位置连续稳定）→ 用唤风符。

    到达判定同五倍显形镜：连续 SEAL_ARRIVE_POLLS 次坐标差 ≤3 即到达；
    **封印链接出现后须位置先变化（寻路启动）才允许用符**（同灵力镐
    领取点防打空：清风对话点与封印点同在五庄观，站在对话点同样
    「位置稳定」，旧逻辑链接一出现原地就用符白耗一张——2026-11-20
    实机）。无位移达 SEAL_MOVE_STUCK_MAX 轮询 → 重点当前封印链接；
    连续 SEAL_STUCK_CYCLES_USE 个周期仍无位移（断点续跑时人物就站在
    封印点）→ 视为已到达放行。到达（且在五庄观）后打开任务储物格
    用符。启动续跑/上一点已完成时当前链接已是红色 → 先自动前进。
    """
    global _seal_stable, _seal_last_pos, _seal_need_move, _seal_walk_from, \
        _seal_move_stuck, _seal_stuck_cycles, _seal_phase, _seal_use_at
    if _seal_advance_if_done(win, items, img_np):
        return True
    pos = _seal_pos(win, items)
    if pos is None:
        return False
    if _seal_last_pos is not None \
            and abs(pos[1] - _seal_last_pos[1]) <= SEAL_POS_TOLERANCE \
            and abs(pos[2] - _seal_last_pos[2]) <= SEAL_POS_TOLERANCE:
        _seal_stable += 1
    else:
        _seal_stable = 1
    _seal_last_pos = pos
    if _seal_need_move:
        if _seal_walk_from is None:
            _seal_walk_from = pos
        if abs(pos[1] - _seal_walk_from[1]) > SEAL_MOVE_DELTA \
                or abs(pos[2] - _seal_walk_from[2]) > SEAL_MOVE_DELTA:
            _seal_need_move = False
            _seal_stable = 0
            _seal_move_stuck = 0
            _seal_stuck_cycles = 0
        else:
            _seal_move_stuck += 1
            if _seal_move_stuck >= SEAL_MOVE_STUCK_MAX:
                _seal_move_stuck = 0
                # 对话框在场先让对话处理（点击链接会被对话框吞掉）
                blocking, no_option = _seal_dialog_blocking(win, items, img_np)
                if blocking:
                    return no_option
                _seal_stuck_cycles += 1
                if _seal_stuck_cycles >= SEAL_STUCK_CYCLES_USE:
                    _seal_need_move = False
                    _seal_stable = 0
                    log("[名望] 五庄封印：多次点击链接仍无位移，"
                        "视为已在封印点", "WARN")
                elif _click_seal_link(win, items, img_np):
                    log("[名望] 五庄封印：寻路未启动，已重新点击当前链接",
                        "WARN")
                    _seal_walk_from = pos
            return False
    if _seal_stable < SEAL_ARRIVE_POLLS:
        return False
    if pos[0].strip() != SEAL_MAP:
        return False  # 跨图寻路中，尚未回到五庄观
    # 对话框在场时不操作背包；无绿字选项的对话由本状态机点屏推进
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    if not _seal_elems:
        # 封印链接还没解析出来（「看看五庄观的清风」阶段，人物在对话点）：
        # 不得用符；链接出现时由状态机重新武装位移门
        return False
    ok, info = _use_huanfengfu(win)
    if not ok:
        _seal_stable = 0
        log(f"[名望] 五庄封印：{info}，稍后重试", "WARN")
        return False
    _seal_phase = 1
    _seal_use_at = time.time()
    log(f"[名望] 五庄封印：已在{_seal_link_name(_seal_link_idx)}附近使用"
        f"唤风符，等待任务完成", "SYS")
    return True


def _seal_check_outcome(win, items, img_np, now):
    """phase 1：用符后等当前封印点完成（链接变红）→ 点下一个链接。

    用户 2026-11-10 规则：用符后当前链接由亮绿变红（可能立刻、也可能
    战斗结束后变红）代表该点完成，必须改点另一个未完成的；
    坐标离开五庄观同样视为本点完成（用符传送/失败），一并切换。
    只在任务整体从追踪面板消失后由 follow 判定完成——本函数在最后
    一个链接变红后仅等待，不做完成判定、不做战斗判定。战斗期间追踪
    面板不可见（seal_present=False），本函数不会运行。
    """
    global _seal_phase, _seal_link_idx, _seal_stable, _seal_last_pos, \
        _seal_need_move, _seal_walk_from, _seal_move_stuck, \
        _seal_use_retries, _seal_both_warned, _seal_use_at
    if now - _seal_use_at < SEAL_USE_GRACE:
        return False
    # 用符后对话可能常驻（战后任务台词等）：无绿字选项的对话必须由本
    # 状态机推进，否则会卡死——重试用符被「对话框在场」拒绝、链接
    # 永不变红、follow 空转到超时（2026-11-17 实机：战后对话 +
    # story 兜底误判寻路中，空转 3 分钟直到超时重开）。有绿字选项的
    # 对话不受影响（返回 False 交选项表）。
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    link = _seal_link_name(_seal_link_idx)
    state = _seal_link_color(items, img_np,
                             _seal_link_keywords(_seal_link_idx))
    pos = _seal_pos(win, items)
    if pos is None:
        return False  # 位置不可读（加载/过渡）：等下一轮询
    reason = ""
    if state == "red":
        reason = "链接已变红"
    elif pos[0].strip() != SEAL_MAP:
        reason = f"坐标离开{SEAL_MAP}（{pos[0]}）"
    if not reason:
        # 本点仍未完成（链接仍绿/未识别且仍在五庄观）：限次重试用符
        if now - _seal_use_at >= SEAL_USE_RETRY_AFTER \
                and _seal_use_retries < SEAL_USE_RETRY_MAX:
            _seal_use_retries += 1
            ok, info = _use_huanfengfu(win)
            log(f"[名望] 五庄封印：{link}未变红，重试用符"
                f"（{info}，{_seal_use_retries}/{SEAL_USE_RETRY_MAX}）",
                "WARN")
            if ok:
                _seal_use_at = now
            return ok
        return False
    next_idx = _seal_pick_next(items, img_np, exclude=_seal_link_idx)
    if next_idx is None:
        if not _seal_both_warned:
            _seal_both_warned = True
            log(f"[名望] 五庄封印：{link}{reason}，两个封印点均已完成，"
                f"等待任务从追踪面板消失", "SYS")
        return False
    # 本点已完成：对话框在场时先让对话处理（点链接会被对话框吞掉；
    # 无绿字选项的对话由状态机点屏推进）
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    if not _click_seal_link(win, items, img_np, link_idx=next_idx):
        return False
    _seal_link_idx = next_idx
    _seal_phase = 0
    _seal_stable = 0
    _seal_last_pos = None
    _seal_need_move = True
    _seal_walk_from = pos
    _seal_move_stuck = 0
    _seal_use_retries = 0
    log(f"[名望] 五庄封印：{link}{reason}，改点"
        f"「{_seal_link_name(_seal_link_idx)}」", "SYS")
    return True


def _handle_wuzhuang_seal(win, items, img_np):
    """五庄封印执行状态机（follow extras 通道，每轮询一次）。

    返回是否已处理（点击链接/使用唤风符）。非五庄任务/等待阶段返回
    False，不影响既有对话处理。状态机同五倍显形镜：0=等到达（坐标
    稳定）→ 用符；1=已用符等结果。不做战斗判定：战斗由 follow_task
    跳过、battle 线程托管；战斗结束任务消失即完成（用户 2026-11-10）。
    """
    global _seal_missing, _seal_phase, _seal_elems, _seal_link_idx, \
        _seal_stable, _seal_last_pos, _seal_need_move, _seal_walk_from, \
        _seal_move_stuck, _seal_stuck_cycles
    if _seal_phase == 1:
        # 用符后对话框可能遮挡背包导致关闭失败：残留背包限频补关
        # （放在 tracker 文案判定之前——背包遮挡追踪面板时也要能关）
        _seal_close_bag_if_open(win, items)
    sig = _seal_sig(items)
    seal_present = SEAL_TASK_KEYWORD in sig
    if seal_present:
        _seal_missing = 0
        # 封印点动态解析（2026-11-17：五行任选两个，实机已见 金+土、
        # 水+火；旧版写死火/木导致颜色判定落空）。解析结果变化时按
        # 当前元素在新列表中的位置跟随，不打断进行中的点。
        elems = _seal_parse_links(sig)
        # 只接受「不少于已知数量」的解析结果：OCR 偶发漏一个元素时不
        # 覆盖（否则当前目标会被重置、可能重复点已完成链接）
        if elems and (not _seal_elems or len(elems) >= len(_seal_elems)) \
                and elems != _seal_elems:
            first_seen = not _seal_elems
            old = _seal_elems[_seal_link_idx] \
                if 0 <= _seal_link_idx < len(_seal_elems) else None
            _seal_elems = elems
            _seal_link_idx = elems.index(old) if old in elems else 0
            if first_seen:
                # 清风对话结束、封印链接刚出现：到达判定重新武装——此前
                # 的稳定/位移记账属于「走到清风」阶段，五庄观内站立不动
                # 会被误当到达封印点（2026-11-20 实机：链接出现 7 秒内
                # 原地用符，白耗一张）
                _seal_stable = 0
                _seal_last_pos = None
                _seal_need_move = True
                _seal_walk_from = None
                _seal_move_stuck = 0
                _seal_stuck_cycles = 0
            log(f"[名望] 五庄封印：封印点 "
                f"{'、'.join(_seal_link_name(i) for i in range(len(elems)))}",
                "SYS")
    elif _seal_phase == 0:
        # 非五庄任务（或任务已完成）：连续多轮无五庄任务才清残留状态
        _seal_missing += 1
        if _seal_missing >= 5:
            _reset_seal_state()
        return False
    if not seal_present:
        # 战斗中/加载过渡期追踪面板不可见：本帧不推进（等任务文本回来）
        return False
    now = time.time()
    if _seal_phase == 1:
        return _seal_check_outcome(win, items, img_np, now)
    return _seal_wait_arrival(win, items, img_np, now)
