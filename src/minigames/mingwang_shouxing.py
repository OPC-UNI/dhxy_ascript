"""名望·受刑星官（仙族·中级）：昴日星君 → 天牢逐位检查六位星官（找对者进战斗）。

流程（2026-12-31 实机全流程标定，一生所爱-子曰·某某人，看板中级卡片）：
- 山河名望看板接取「受刑星官」→ 武尊神台词「昴日星君为保护天牢白虎七宿
  日夜操劳，你去看看能帮他什么忙吧。」（无选项，点屏关闭）→ 追踪「看看
  天庭的昴日星君遇到什么麻烦了。」点绿字「昴日星君」自动寻路（地府→
  轮回司→天宫[167,16]）到昴日星君处自动弹三选项对话「这么多年，那几位
  星官虽日夜雷电镣铐束缚，倒也是甘愿受罚，安分护卫天牢，但近日怎么频有
  仙兵禀告，星官神色异常，且雷电镣铐不见踪影，还突然暴起险些伤了守卫
  仙兵，莫不是这千年的刑罚，伤了大家神智？」选「武尊神遣我过来帮忙
  一下。」（DIALOG_OPTION_MAP）→ 无选项台词「大家都是守护白虎天牢的
  星君，看他们日夜受雷电镣铐折磨，在下心中备受煎熬，麻烦少侠，代为检查
  六位星官是否有异常之举。」（DIALOG_SKIP_TEXTS 点屏推进）。
- 追踪变为「在天牢里找到娄金狗、胃土雉、昴日鸡、毕月乌、觜火猴、参水猿，
  查看他们是否有异常之举。」：六个星官名都是亮绿下划线链接（实测 6 段
  下划线各 44px：y270 x114..158/174..218、y287 x39..83/99..143/159..203、
  y304 x24..68，按行序即 娄金狗→胃土雉→昴日鸡→毕月乌→觜火猴→参水猿）。
- 用户 2026-12-31 规则：逐个点星官名链接（自动寻路到天牢对应星官处）——
  **进入战斗 = 找对了**（失去理智的星官：2×堕魔仙 + 失去理智的星官，
  battle 线程托管自动战斗）；**只弹对话框没进战斗 = 普通星官**（无绿字
  选项纯台词对话框，点屏关闭后换下一个星官链接）；战斗结束后任务追踪
  消失即任务完成（无回访/交任务）。
- 状态机（follow extras 通道，每轮询一次）：
  - 触发词：追踪文案含「在天牢里找到」「查看他们是否有异常」「异常之举」
    （第一阶段「看看天庭的昴日星君…」不含，由引擎默认绿字点击「昴日
    星君」，本状态机不介入）。
  - 昴日星君交办台词（「代为检查六位星官」「白虎天牢的星君」「雷电镣铐
    折磨」或说话人昴日星君短行）不当作星官检查结果——交引擎跳过表点屏
    推进（追踪文案在交办对话期间已切换为六链接文案，follow 会先点一次
    链接，可能被对话吞掉，由位移门重试兜底）。
  - 普通星官无选项对话框：交给共享 `_seal_dialog_blocking`（连续 4 轮
    无绿字选项点文字行推进），标记当前星官已检查；对话框关闭后延迟一拍
    （防多屏翻页间隙）点下一个未试过的亮绿下划线星官链接。
  - 位移门（同织云布雾/地狱永镇/祸世妖姬）：点链接后须先见位移（寻路
    启动）才允许判定到达；无位移达 SX_MOVE_STUCK_MAX 轮询 → 重试当前
    星官链接；已在「天牢」且连续 SX_STUCK_CYCLES_ARRIVE 个周期仍无位移
    （断点续跑时已站在星官处）→ 视为已到达放行。
  - 已试过的星官链接按亮绿下划线段坐标记录（容差匹配，兼容链接变红/消失
    与保持亮绿两种表现）；全部试过仍未进战斗（异常星官战败等）→ 清空
    记录重试；到达后站定 SX_RESULT_TIMEOUT 秒无对话/无战斗 → 重试当前
    星官链接。

import 期零副作用；不 import tasks/*。
"""
import time

from ..core.app_utils import log, human_click, norm_text
from ..device import task_tracker
from .mingwang_common import (_seal_dialog_blocking, _seal_pos, _seal_sig)

# 追踪触发词：逐位检查星官阶段文案。领取后第一阶段「看看天庭的昴日星君遇到
# 什么麻烦了」不含这些词——该阶段由引擎默认绿字点击「昴日星君」。多短词 OR
# 兜底 OCR 拆行/漏字。
SX_TASK_KEYWORDS = ("在天牢里找到", "查看他们是否有异常", "异常之举")
# 昴日星君交办台词特征（无选项）：命中不当作星官检查结果，交引擎跳过表
# 点屏推进。关键词取有辨识度的整句片段；说话人行是昴日星君（短行，排除
# 正文提及，兼容 OCR 形近字「昂日星君」）。
SX_BRIEFING_KEYWORDS = ("代为检查六位星官", "白虎天牢的星君", "雷电镣铐折磨")
SX_BRIEFING_SPEAKERS = ("昴日星君", "昂日星君")
SX_MAP = "天牢"                # 六位星官所在子地图（位置地名实测）
SX_ABSENT_RESET = 5            # 触发词连续缺失轮询数 → 复位（空 OCR 帧不计）
SX_POS_CHECK_INTERVAL = 1.0    # 位置地名 OCR 最小间隔（秒；轮询热路径限频）
# 星官名链接下划线：2026-12-31 实机 6 段各 44px（y270 x114..158/174..218、
# y287 x39..83/99..143/159..203、y304 x24..68）；文字笔画连排 ≤13px →
# 20px 阈值可区分（同 task_tracker 统一下划线规则）。
SX_UNDERLINE_MIN_LEN = 20
# 点击 y = 下划线段所在行 y - 8：实测下划线 y270 / 文字行 y254~267（中心
# 262），实机按 (135,263) 点「娄金狗」链接成功触发自动寻路并进入战斗。
SX_UNDERLINE_Y_OFFSET = 8
SX_MOVE_DELTA = 5              # 判定寻路已启动的位移阈值（同织云布雾）
SX_MOVE_STUCK_MAX = 4          # 点链接后位置连续不变轮询数 → 重试当前链接
SX_STUCK_CYCLES_ARRIVE = 3     # 已在天牢且连续重试周期仍无位移 → 视为已到达
SX_POS_TOLERANCE = 3           # 坐标稳定容差（像素，同显形镜）
SX_STABLE_MIN = 3              # 站定判定：位置连续稳定轮询数
SX_RESULT_TIMEOUT = 10.0       # 到达后站定仍无对话/无战斗的超时（秒）→ 重试

# 状态机（全部由 _sx_need_move 驱动）：
# - 初始/点链接后：_sx_need_move=True，等位移启动（未见位移重试当前链接）；
# - 见位移后：_sx_need_move=False，等星官对话（共享推进）或战斗（battle
#   线程接管）；普通星官对话关闭后点下一个未试过的星官链接。
_sx_done = []                 # 已试过的星官链接（下划线段，容差匹配）
_sx_last_run = None           # 当前正在检查的星官链接（下划线段）
_sx_dialog_seen = False       # 本星官检查已出现对话（未进战斗=普通星官）
_sx_ready_next = False        # 对话已关闭，下一拍点下一个星官链接
_sx_need_move = True          # 点链接后须先见位移（防对话吞点击原地误判）
_sx_walk_from = None          # 位移验证起点位置
_sx_move_stuck = 0            # 点链接后位置连续不变轮询数
_sx_stuck_cycles = 0          # 已在目标地图时连续重试周期数
_sx_stable = 0                # 位置连续稳定轮询数（结果等待超时判定）
_sx_last_pos = None           # 上次位置
_sx_pos_changed_at = 0.0      # 上次位置变化时间（站定超时起点）
_sx_pos_at = 0.0              # 上次位置/结果检查时间（限频）
_sx_missing = 0               # 触发词连续缺失轮询数（≥5 复位）


def _reset_shouxing_state():
    """受刑星官状态机复位（新任务领取成功/触发词连续缺失）。"""
    global _sx_last_run, _sx_dialog_seen, _sx_ready_next, _sx_need_move, \
        _sx_walk_from, _sx_move_stuck, _sx_stuck_cycles, _sx_stable, \
        _sx_last_pos, _sx_pos_changed_at, _sx_pos_at, _sx_missing
    del _sx_done[:]
    _sx_last_run = None
    _sx_dialog_seen = False
    _sx_ready_next = False
    _sx_need_move = True
    _sx_walk_from = None
    _sx_move_stuck = 0
    _sx_stuck_cycles = 0
    _sx_stable = 0
    _sx_last_pos = None
    _sx_pos_changed_at = 0.0
    _sx_pos_at = 0.0
    _sx_missing = 0


def _sx_trigger(sig):
    """追踪面板文案是否触发受刑星官逐位检查阶段。"""
    return any(kw in sig for kw in SX_TASK_KEYWORDS)


def _sx_stall_veto(sig):
    """站定看门狗豁免：逐位检查阶段状态机自管点击与等待。"""
    return _sx_trigger(sig)


def _sx_briefing_dialog(items):
    """是否为昴日星君的交办台词（无选项，不是星官检查结果）。

    关键词命中或说话人行是昴日星君（短行，排除正文提及）→ True；
    普通星官对话/无对话框 → False。
    """
    for txt, rect, score in items:
        if score < 0.55 or rect[0] < task_tracker.PANEL_MAX_X:
            continue
        t = norm_text(txt)
        if any(kw in t for kw in SX_BRIEFING_KEYWORDS):
            return True
        if len(t) <= 5 and any(sp in t for sp in SX_BRIEFING_SPEAKERS):
            return True
    return False


def _sx_pending_runs(img_np):
    """追踪面板区星官名链接的亮绿下划线段 [(row_y, start_x, end_x), ...]。

    返回按行序/同行从左到右（underline_runs 顺序）；已变红/消失的链接
    自动排除。面板被遮挡/标题条模板未命中返回 []。img_np 为 RGB 整帧。
    """
    region = task_tracker.track_content_region(img_np)
    if region is None:
        return []
    l, t, r, b = region
    return task_tracker.underline_runs(img_np, l, t, r, b,
                                       min_len=SX_UNDERLINE_MIN_LEN,
                                       all_runs=True)


def _sx_run_point(run):
    """下划线段 → 可点击点：段中点 x、下划线行上方 SX_UNDERLINE_Y_OFFSET。"""
    row_y, start, end = run
    return int((start + end) // 2), int(row_y - SX_UNDERLINE_Y_OFFSET)


def _sx_same_run(a, b):
    """两段下划线是否同一链接（容差 2px / 6px，抗亚像素抖动）。"""
    if a is None or b is None:
        return False
    return (abs(a[0] - b[0]) <= 2 and abs(a[1] - b[1]) <= 6
            and abs(a[2] - b[2]) <= 6)


def _sx_run_done(run):
    return any(_sx_same_run(run, d) for d in _sx_done)


def _sx_add_done(run):
    if not _sx_run_done(run):
        _sx_done.append(run)


def _sx_same_pos(a, b):
    """位置是否视为同一（地名相同、坐标差 ≤ SX_POS_TOLERANCE）。"""
    return (a is not None and b is not None
            and a[0].strip() == b[0].strip()
            and abs(a[1] - b[1]) <= SX_POS_TOLERANCE
            and abs(a[2] - b[2]) <= SX_POS_TOLERANCE)


def _sx_click_run(win, run, why):
    """点击一个星官链接并打日志。"""
    pt = _sx_run_point(run)
    human_click(win, pt[0], pt[1])
    log(f"[名望] 受刑星官：{why} @({pt[0]},{pt[1]})", "SYS")
    return pt


def _sx_mark_checked(img_np):
    """标记当前星官链接已检查（引擎首点未记录时按首个亮绿下划线补记）。"""
    global _sx_last_run
    if _sx_last_run is not None:
        _sx_add_done(_sx_last_run)
        return
    runs = _sx_pending_runs(img_np)
    if runs:
        _sx_last_run = runs[0]
        _sx_add_done(_sx_last_run)


def _sx_reclick(win, img_np, pos, why):
    """重试当前星官链接；引擎首点未记录时按首个亮绿下划线补记。"""
    global _sx_last_run, _sx_walk_from
    if _sx_last_run is None:
        runs = _sx_pending_runs(img_np)
        if not runs:
            return False
        _sx_last_run = runs[0]
        _sx_add_done(_sx_last_run)
    _sx_click_run(win, _sx_last_run, why)
    _sx_walk_from = pos
    return True


def _sx_click_next(win, items, img_np, now):
    """点下一个未试过的亮绿下划线星官链接；全部试过清空记录重来。

    普通星官对话关闭后调用。已试过的星官链接按亮绿下划线段坐标记录：
    链接保持亮绿时按记录跳过，变红/消失时自动不在 runs 里——两种表现
    都兼容。全部试过仍未进战斗（异常星官战败等）→ 清空记录从头重试。
    """
    global _sx_last_run, _sx_need_move, _sx_walk_from, _sx_move_stuck, \
        _sx_stuck_cycles, _sx_dialog_seen, _sx_ready_next, _sx_stable, \
        _sx_last_pos, _sx_pos_changed_at
    runs = _sx_pending_runs(img_np)
    if not runs:
        return False
    todo = [r for r in runs if not _sx_run_done(r)]
    if not todo:
        del _sx_done[:]
        log("[名望] 受刑星官：星官链接已全部检查仍未进入战斗，清空记录重试",
            "WARN")
        todo = runs
    run = todo[0]
    _sx_add_done(run)
    _sx_last_run = run
    pos = _seal_pos(win, items)
    _sx_click_run(win, run, "已点击下一个星官链接")
    _sx_need_move = True
    _sx_walk_from = pos
    _sx_move_stuck = 0
    _sx_stuck_cycles = 0
    _sx_dialog_seen = False
    _sx_ready_next = False
    _sx_stable = 0
    _sx_last_pos = None
    _sx_pos_changed_at = now
    return True


def _sx_step_wait(win, items, img_np, now):
    """位移门 + 到达后结果等待（1s 限频读位置）。

    点星官链接后须先见位移（防交办对话吞点击原地误判）：无位移达
    SX_MOVE_STUCK_MAX 轮询 → 重试当前星官链接；已在「天牢」且连续
    SX_STUCK_CYCLES_ARRIVE 个周期仍无位移（断点续跑已站在星官处）→
    视为已到达放行。已到达后站定 SX_RESULT_TIMEOUT 秒仍无对话/无战斗
    （战败回城/点击失效）→ 重试当前星官链接。
    返回是否已处理（重试点击）。
    """
    global _sx_need_move, _sx_walk_from, _sx_move_stuck, _sx_stuck_cycles, \
        _sx_stable, _sx_last_pos, _sx_pos_changed_at
    pos = _seal_pos(win, items)
    if pos is None:
        return False  # 位置不可读（加载/传送过渡帧）：下轮再查
    if _sx_need_move:
        if _sx_walk_from is None:
            _sx_walk_from = pos
        if (pos[0].strip() != _sx_walk_from[0].strip()
                or abs(pos[1] - _sx_walk_from[1]) > SX_MOVE_DELTA
                or abs(pos[2] - _sx_walk_from[2]) > SX_MOVE_DELTA):
            _sx_need_move = False
            _sx_move_stuck = 0
            _sx_stuck_cycles = 0
            _sx_stable = 0
            _sx_last_pos = pos
            _sx_pos_changed_at = now
            log("[名望] 受刑星官：寻路已启动，前往星官处", "INFO")
            return False
        _sx_move_stuck += 1
        if _sx_move_stuck >= SX_MOVE_STUCK_MAX:
            _sx_move_stuck = 0
            if pos[0].strip() == SX_MAP:
                _sx_stuck_cycles += 1
            else:
                _sx_stuck_cycles = 0
            if _sx_stuck_cycles >= SX_STUCK_CYCLES_ARRIVE:
                _sx_need_move = False
                _sx_stable = 0
                _sx_last_pos = pos
                _sx_pos_changed_at = now
                log("[名望] 受刑星官：多次点击链接仍无位移，"
                    "视为已到达星官处", "WARN")
            else:
                _sx_reclick(win, img_np, pos,
                            "寻路未启动，已重新点击当前星官链接")
        return False
    # 已见位移：等到达后自动弹出的星官对话（上面已处理）或战斗（battle
    # 线程托管，本函数不操作战斗）
    if _sx_same_pos(pos, _sx_last_pos):
        _sx_stable += 1
    else:
        _sx_last_pos = pos
        _sx_stable = 1
        _sx_pos_changed_at = now
    if _sx_stable >= SX_STABLE_MIN \
            and now - _sx_pos_changed_at >= SX_RESULT_TIMEOUT:
        _sx_stable = 0
        _sx_pos_changed_at = now
        if _sx_reclick(win, img_np, pos, "到达后无对话/战斗，重试当前星官链接"):
            _sx_need_move = True
            _sx_move_stuck = 0
            _sx_stuck_cycles = 0
            return True
    return False


def _handle_shouxing(win, items, img_np):
    """受刑星官执行状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「在天牢里找到」「查看他们是否有异常」「异常
    之举」等逐位检查阶段文案（第一阶段「看看天庭的昴日星君…」由引擎默认
    绿字点击「昴日星君」，本状态机不介入）。流程：逐个点击亮绿下划线
    星官链接 → 自动寻路到天牢对应星官处——进入战斗 = 找对（battle 线程
    托管，战后追踪消失即完成）；只弹无选项对话框 = 普通星官，共享推进
    关闭对话后点下一个未试过的星官链接。触发词连续 SX_ABSENT_RESET 轮
    缺失复位（空 OCR 帧为战斗心跳/加载过渡，不计缺失）。
    返回是否已处理（点了星官链接/推进对话/重试）。
    """
    global _sx_missing, _sx_dialog_seen, _sx_ready_next, _sx_pos_at
    sig = _seal_sig(items)
    if not _sx_trigger(sig):
        if sig:  # 空 OCR 帧不计缺失（战斗中面板不可见）
            _sx_missing += 1
            if _sx_missing >= SX_ABSENT_RESET:
                _reset_shouxing_state()
        return False
    _sx_missing = 0
    if _sx_briefing_dialog(items):
        return False  # 昴日星君交办台词：交引擎跳过表点屏推进（非检查结果）
    now = time.time()
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        if not no_option:
            return False  # 有绿字选项（本任务预期不出现）：交选项表/引擎
        if not _sx_dialog_seen:
            _sx_dialog_seen = True
            _sx_mark_checked(img_np)
            log("[名望] 受刑星官：星官对话（未进战斗=普通星官），"
                "推进对话后改点下一个星官链接", "SYS")
        return True  # 共享无选项推进（点文字行），follow 不重复处理
    if _sx_dialog_seen:
        _sx_dialog_seen = False
        _sx_ready_next = True
        return False  # 延迟一拍确认对话框未翻页/重开，再点下一个
    if _sx_ready_next:
        _sx_ready_next = False
        return _sx_click_next(win, items, img_np, now)
    if now - _sx_pos_at < SX_POS_CHECK_INTERVAL:
        return False
    _sx_pos_at = now
    return _sx_step_wait(win, items, img_np, now)
