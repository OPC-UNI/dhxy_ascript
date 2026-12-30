"""名望·地狱永镇（鬼族·高级）：马面 → 狱守令 → 地狱迷宫一层修补封印。

流程（2026-12-30 实机全流程标定，一生所爱-子曰·某某人，鬼族高级卡片）：
- 领取后追踪「马面遇到一些麻烦了，少侠可否助上一臂之力？」点绿字
  「马面」自动寻路（地府 → 地狱迷宫一层→二层→三层→四层(6,19)）到
  马面处自动弹对话：「近来周边似乎有人鬼鬼祟祟，似乎在窥探地狱封印。」
  （无选项，点屏推进）→「少侠来得及时，请少侠助我加固地狱之封印。」
  三选项（地狱封印是什么？/谛听大人派我来帮您。/我只是路过，不关我事）
  选「谛听大人派我来帮您。」（DIALOG_OPTION_MAP）→ 无选项台词「少侠的
  事迹，在下早有耳闻…」→「麻烦少侠拿上这枚狱守令，加固地狱迷宫一层
  （22，5）、地狱迷宫一层（19，7）的封印。」（正文内嵌绿色链接：
  狱守令/两个坐标；本模块 `_handle_diyu_dialog` 只点白色正文行
  「的封印。」关闭对话——最宽行中心落在坐标链接上，点了只触发自动
  寻路、对话框不关闭，实机 2026-12-30 点 (687,391) 命中坐标链接）。
- 追踪变为「前往地狱迷宫一层(22,5)、地狱迷宫一层(19,7)，使用狱守令，
  修补地狱的封印。」：坐标是亮绿带下划线的导航链接（「狱守令」是纯绿
  字物品说明链接、无下划线，**严禁点击**——green_picker 只点坐标链接
  下划线，无待办链接返回 PICK_FAIL 拒绝行级兜底）。坐标不解析文本
  （OCR 会把坐标读成全角/拆行）：待办点 = 追踪面板区亮绿实线下划线
  （task_tracker.underline_runs，实测两段 y=270 x56..202 / y=287
  x24..170；红=已完成），首段即下一个坐标链接。
- 点一处坐标链接 → 自动寻路（跨图：四层→三层→二层→一层(22,5)）→ 到达
  （位置连续稳定且在 地狱迷宫一层）→ 任务储物格右键狱守令：
  第一次使用触发暗雷战斗（修罗侍从/变异修罗，battle 线程托管）→ 战后
  无选项对话「没抓住他们😅，但是他到底想干嘛？地狱都有人想来吗😅？还是
  先把这里的封印修补好吧。」→ 对话清掉后**再次**右键狱守令 → 封印加固
  成功：奖励飘字（获得15点积分、获得3点名望、经验）+ 无选项对话「封印
  加固好了，但这些破损似乎有些人为的痕迹？」→ 点屏关闭 → 追踪面板任务
  消失（任务完成，狱守令消耗）。本次实机在一处修补后即任务完成（未见
  第二处链接变红前任务已消失）；若任务需两处修补：当前链接变红（亮绿
  下划线减少）后按剩余亮绿下划线改点下一处，全部完成后等任务从追踪
  面板消失（follow 判定）。
- 第一次用令后须等战斗/对话安静再补第二次（DIYU_USE_RETRY_AFTER
  间隔，战斗期间 extras 只拿到对话区 OCR、触发词不在不动作）；
  用令次数上限 DIYU_USE_MAX_ATTEMPTS 防吞点击空转。

import 期零副作用；不 import tasks/*。
"""
import time

from ..core.app_utils import log, human_click
from ..device import items as item_catalog
from ..device import task_tracker
from ..device.dialog_common import (_click_dialog_text, _dialog_box_items,
                                     _dialog_text_present)
from .mingwang_common import (_bag_box_on_frame, _close_bag_quiet,
                              _seal_dialog_blocking, _seal_pos, _seal_sig,
                              _use_task_item)

# 追踪触发词：拿到狱守令后的修补封印阶段文案。领取后第一阶段「马面遇到
# 一些麻烦了，少侠可否助上一臂之力？」不含这些词——该阶段由引擎默认
# 绿字点击「马面」自动寻路，本状态机不介入（「地狱永镇」/「山河名望」
# 任务标题两阶段都在，不能作触发词）。
DIYU_TASK_KEYWORDS = ("狱守令", "修补地狱的封印")
DIYU_MAP = "地狱迷宫一层"
DIYU_ARRIVE_POLLS = 3          # 位置连续稳定轮询数判定到达（同五庄封印/显形镜）
DIYU_POS_TOLERANCE = 3         # 坐标稳定容差（像素，同显形镜）
DIYU_MOVE_DELTA = 5            # 判定寻路已启动的位移阈值（同显形镜）
DIYU_MOVE_STUCK_MAX = 4        # 点链接后位置连续不变轮询数 → 重点链接
DIYU_STUCK_CYCLES_USE = 3      # 连续重点周期仍无位移 → 视为已在封印点放行
# 坐标链接下划线：2026-12-30 实机两段 y=270 x56..202（地狱迷宫一层(22,5)）
# / y=287 x24..170（地狱迷宫一层(19,7)），长 ≥140px；「狱守令」物品链接
# 纯绿字无下划线（不出现在 runs 里）。20px 阈值同 task_tracker 统一下划线
# 规则（文字笔画连排 ≤13px）。
DIYU_UNDERLINE_MIN_LEN = 20
# 点击 y = 下划线段所在行 y - 8：实测文字行 y249~273 / 下划线 y270（中心
# 262），y269~288 / 下划线 y287（中心 279）；实机按 (38,263) 点「马面」
# 链接触发自动寻路（同 offset）。
DIYU_UNDERLINE_Y_OFFSET = 8
DIYU_USE_GRACE = 3.0           # 用令后等待战斗/对话出现的宽限（秒）
# 首次用令触发暗雷战斗（~35s）+ 战后对话；对话处理完（无对话框）且距
# 上次用令 ≥ 该间隔才补用第二次——既覆盖第一次被吞/未触发战斗的场景，
# 又保证战后立刻补用（实测战斗+对话已远超该间隔）。
DIYU_USE_RETRY_AFTER = 10.0
DIYU_USE_MAX_ATTEMPTS = 4      # 同一封印点最多用令尝试次数（防吞点击空转）
DIYU_USE_RETRY_MAX = 2         # 修补后链接未变红的限次重试用令次数
DIYU_ABSENT_RESET = 5          # phase 0 触发词连续缺失轮询数 → 复位
DIYU_BAG_CLOSE_INTERVAL = 2.0  # 残留背包检测/关闭最小间隔（秒）
# 任务储物格道具「狱守令」（2026-12-30 实机采集：只裁图标核心区 16x37，
# RGB）。实测灰度匹配：真图 1.000 / 消耗后空储物格 0.417 / 世界帧 0.376
# → 阈值 0.8 余量充足。
DIYU_ITEM_ICON = item_catalog.icon("yushouling")
DIYU_ITEM_LABEL = "狱守令"
DIYU_ITEM_THRESHOLD = 0.8
DIYU_ITEM_FIND_TIMEOUT = 10.0
# 对话框「麻烦少侠拿上这枚狱守令…」识别摘录与点击防抖：正文内嵌绿色
# 链接（狱守令 + 两个坐标），最宽行中心落在链接上（实测点 (687,391)
# 命中坐标链接只寻路不关框）；须点不含链接的白色正文行「的封印。」
# （实测 OCR 框 (435,397,503,421)，中心 (469,409) 点后对话框关闭）。
DIYU_DIALOG_MARKER = "拿上这枚狱守令"
DIYU_DIALOG_CLICK_INTERVAL = 1.0
_diyu_dialog_click_at = 0.0

# 状态机：0=等寻路到达（稳定且在 地狱迷宫一层）→ 用令（第 1 次）；
# 1=首次用令后（暗雷战斗/战后对话）→ 安静后补用第二次（修补）；
# 2=已修补等结果（坐标链接变红 → 下一处 / 等任务完成）；
# 3=全部链接已变红（只等任务从追踪面板消失，follow 判定）。
_diyu_phase = 0
_diyu_stable = 0              # 位置连续稳定轮询数
_diyu_last_pos = None         # 上次位置
_diyu_need_move = True        # 点链接后须先见位移才允许用令（防原地误用）
_diyu_walk_from = None        # 点链接时的位置（移动验证起点）
_diyu_move_stuck = 0          # 点链接后位置连续不变轮询数
_diyu_stuck_cycles = 0        # 连续重点周期数（无位移 → 视为已在封印点）
_diyu_use_at = 0.0            # 上次用令时间（宽限/补用间隔起点）
_diyu_use_attempts = 0        # 当前封印点用令尝试次数（含失败）
_diyu_use_retries = 0         # 修补后链接未变红的重试用令次数
_diyu_pending_at_click = 0    # 用令时亮绿下划线段数（变少=链接变红）
_diyu_missing = 0             # phase 0 触发词连续缺失轮询数（≥5 复位）
_diyu_bag_close_at = 0.0      # 上次残留背包检测时间（限频）


def _reset_diyu_state():
    """地狱永镇状态机复位（新任务领取成功/跨任务防残留）。"""
    global _diyu_dialog_click_at, _diyu_phase, _diyu_stable, \
        _diyu_last_pos, _diyu_need_move, _diyu_walk_from, _diyu_move_stuck, \
        _diyu_stuck_cycles, _diyu_use_at, _diyu_use_attempts, \
        _diyu_use_retries, _diyu_pending_at_click, _diyu_missing, \
        _diyu_bag_close_at
    _diyu_dialog_click_at = 0.0
    _diyu_phase = 0
    _diyu_stable = 0
    _diyu_last_pos = None
    _diyu_need_move = True
    _diyu_walk_from = None
    _diyu_move_stuck = 0
    _diyu_stuck_cycles = 0
    _diyu_use_at = 0.0
    _diyu_use_attempts = 0
    _diyu_use_retries = 0
    _diyu_pending_at_click = 0
    _diyu_missing = 0
    _diyu_bag_close_at = 0.0


def _diyu_trigger(sig):
    """追踪面板文案是否触发地狱永镇修补封印流程。"""
    return any(kw in sig for kw in DIYU_TASK_KEYWORDS)


def _diyu_pending_runs(img_np):
    """追踪面板区待修补封印的坐标链接亮绿下划线段 [(row_y, x0, x1)...]。

    已修补的坐标链接变红（红下划线不是亮绿 → 自动排除）；返回顺序
    自上而下、同行自左向右，首段即下一个坐标链接（「狱守令」物品链接
    纯绿字无下划线，不会误入）。面板被遮挡/标题条模板未命中返回 []。
    img_np 为 RGB 整帧。
    """
    region = task_tracker.track_content_region(img_np)
    if region is None:
        return []
    l, t, r, b = region
    return task_tracker.underline_runs(img_np, l, t, r, b,
                                       min_len=DIYU_UNDERLINE_MIN_LEN,
                                       all_runs=True)


def _diyu_run_point(run):
    """下划线段 → 可点击点：段中点 x、下划线行上方 DIYU_UNDERLINE_Y_OFFSET。"""
    row_y, start, end = run
    return int((start + end) // 2), int(row_y - DIYU_UNDERLINE_Y_OFFSET)


def _diyu_link_point(img_np):
    """下一个待修补坐标链接的点击点（最靠前的亮绿下划线段）；无则 None。"""
    runs = _diyu_pending_runs(img_np)
    if not runs:
        return None
    return _diyu_run_point(runs[0])


def _diyu_green_picker(items, img_np):
    """track_task green_picker：地狱永镇只点坐标链接下划线，绝不点狱守令。

    触发词在但无亮绿下划线（过渡帧/全部变红）→ PICK_FAIL 等待重试：
    行级兜底可能点到「狱守令」物品说明绿字（点开物品说明）。非本任务
    阶段返回 None 回退引擎行级选择（马面阶段默认点「马面」链接）。
    """
    if not _diyu_trigger(_seal_sig(items)):
        return None
    pt = _diyu_link_point(img_np)
    if pt is None:
        return task_tracker.PICK_FAIL
    return pt


def _click_diyu_link(win, img_np):
    """点击下一个待修补坐标链接（最靠前亮绿下划线段）；无则返回 False。"""
    runs = _diyu_pending_runs(img_np)
    if not runs:
        return False
    pt = _diyu_run_point(runs[0])
    human_click(win, pt[0], pt[1])
    log(f"[名望] 地狱永镇：已点击坐标链接 @({pt[0]},{pt[1]})", "SYS")
    return True


def _diyu_same_pos(a, b):
    """位置是否视为同一（地名相同、坐标差 ≤ DIYU_POS_TOLERANCE）。"""
    return (a is not None and b is not None
            and a[0].strip() == b[0].strip()
            and abs(a[1] - b[1]) <= DIYU_POS_TOLERANCE
            and abs(a[2] - b[2]) <= DIYU_POS_TOLERANCE)


def _handle_diyu_dialog(win, items, img_np):
    """地狱永镇「麻烦少侠拿上这枚狱守令…」对话框：点白色正文行推进。

    该对话正文内嵌绿色链接（狱守令 + 两个坐标），最宽行中心点击会命中
    绿色导航链接——只触发自动寻路、对话框不关闭（2026-12-30 实机点
    (687,391) 命中坐标链接）。改点不含链接的白色正文行「的封印。」
    （实测 OCR 框 (435,397,503,421)，中心 (469,409)，点后对话框关闭）。
    框内整行被 OCR 合并时按「封印」子串位置取白字部分点击。
    返回是否已处理（已点击或本帧等待）；非该对话返回 False。
    """
    global _diyu_dialog_click_at
    box = _dialog_box_items(items)
    if not box or not _dialog_text_present(box, DIYU_DIALOG_MARKER):
        return False
    now = time.time()
    if now - _diyu_dialog_click_at < DIYU_DIALOG_CLICK_INTERVAL:
        return True
    cands = [it for it in box
             if "封印" in it[0] and "迷宫" not in it[0]
             and "狱守令" not in it[0]]
    if cands:
        txt, rect, _score = max(cands, key=lambda it: it[1][2] - it[1][0])
        pt = ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
        _diyu_dialog_click_at = now
        _click_dialog_text(win, pt, prefix="名望")
        log(f"[名望] 地狱永镇：已点击对话正文「{txt}」推进 @{pt}", "SYS")
        return True
    for txt, rect, _score in box:
        if "封印" not in txt:
            continue
        idx = txt.find("封印")
        n = max(1, len(txt))
        x = rect[0] + int((rect[2] - rect[0]) * (idx + 0.5) / n)
        y = (rect[1] + rect[3]) // 2
        _diyu_dialog_click_at = now
        _click_dialog_text(win, (x, y), prefix="名望")
        log(f"[名望] 地狱永镇：已点击对话正文「封印」处 @({x},{y})", "SYS")
        return True
    return True  # 识别到本对话但正文行暂未读出：等待下一轮询重试


def _diyu_wait_arrival(win, items, img_np, now):
    """phase 0：等寻路到达（稳定且在 地狱迷宫一层）→ 任务储物格用令。

    到达判定同五庄封印/织云布雾：连续 DIYU_ARRIVE_POLLS 次坐标差 ≤
    DIYU_POS_TOLERANCE 即到达；**点坐标链接后须先见位移（寻路启动）才
    允许用令**（防原地误用：马面对话点/上一处封印点同样「位置稳定」）。
    无位移达 DIYU_MOVE_STUCK_MAX 轮询 → 重点坐标链接；连续
    DIYU_STUCK_CYCLES_USE 个周期仍无位移（断点续跑时人物已站在封印点）
    → 视为已到达放行。到达后右键狱守令（第 1 次，触发暗雷战斗）。
    两处链接均已变红（无亮绿下划线）→ 返回 False 只等任务消失。
    """
    global _diyu_stable, _diyu_last_pos, _diyu_need_move, _diyu_walk_from, \
        _diyu_move_stuck, _diyu_stuck_cycles, _diyu_phase, _diyu_use_at, \
        _diyu_use_attempts, _diyu_pending_at_click
    runs = _diyu_pending_runs(img_np)
    if not runs:
        return False  # 坐标链接全部变红：等任务从追踪面板消失
    pos = _seal_pos(win, items)
    if pos is None:
        return False
    if _diyu_same_pos(pos, _diyu_last_pos):
        _diyu_stable += 1
    else:
        _diyu_stable = 1
    _diyu_last_pos = pos
    if _diyu_need_move:
        if _diyu_walk_from is None:
            _diyu_walk_from = pos
        if (pos[0].strip() != _diyu_walk_from[0].strip()
                or abs(pos[1] - _diyu_walk_from[1]) > DIYU_MOVE_DELTA
                or abs(pos[2] - _diyu_walk_from[2]) > DIYU_MOVE_DELTA):
            _diyu_need_move = False
            _diyu_stable = 0
            _diyu_move_stuck = 0
            _diyu_stuck_cycles = 0
        else:
            _diyu_move_stuck += 1
            if _diyu_move_stuck >= DIYU_MOVE_STUCK_MAX:
                _diyu_move_stuck = 0
                # 对话框在场先让对话处理（点击链接会被对话框吞掉）
                blocking, no_option = _seal_dialog_blocking(win, items,
                                                            img_np)
                if blocking:
                    return no_option
                _diyu_stuck_cycles += 1
                if _diyu_stuck_cycles >= DIYU_STUCK_CYCLES_USE:
                    _diyu_need_move = False
                    _diyu_stable = 0
                    log("[名望] 地狱永镇：多次点击链接仍无位移，"
                        "视为已在封印点", "WARN")
                elif _click_diyu_link(win, img_np):
                    log("[名望] 地狱永镇：寻路未启动，已重新点击坐标链接",
                        "WARN")
                    _diyu_walk_from = pos
            return False
    if _diyu_stable < DIYU_ARRIVE_POLLS:
        return False
    if pos[0].strip() != DIYU_MAP:
        return False  # 跨图寻路途中，尚未进入 地狱迷宫一层
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option  # 对话框在场时不操作背包
    ok, info = _use_task_item(win, DIYU_ITEM_ICON, DIYU_ITEM_LABEL,
                              DIYU_ITEM_THRESHOLD, DIYU_ITEM_FIND_TIMEOUT)
    if not ok:
        _diyu_stable = 0
        log(f"[名望] 地狱永镇：{info}，稍后重试", "WARN")
        return False
    _diyu_phase = 1
    _diyu_use_at = time.time()
    _diyu_use_attempts = 1
    _diyu_use_retries = 0
    _diyu_pending_at_click = len(runs)
    log(f"[名望] 地狱永镇：已在{DIYU_MAP}使用狱守令（第 1 次），"
        f"等待战斗/对话后补用", "SYS")
    return True


def _diyu_after_first_use(win, items, img_np, now):
    """phase 1：首次用令（触发暗雷战斗/战后剧情）安静后补用第二次。

    实机 2026-12-30：第 1 次右键狱守令触发暗雷战斗（修罗侍从/变异修罗）
    → 战后无选项对话「没抓住他们…先把这里的封印修补好吧。」→ 对话关闭
    后再次右键狱守令才「封印加固好了」。战斗期间 extras 只拿对话区
    OCR（追踪签名不在 → 本函数之前已返回 False）；对话在场先让对话
    推进（_seal_dialog_blocking）；距首次用令 ≥ DIYU_USE_RETRY_AFTER
    且无对话框时补用第二次，成功后进入 phase 2 等结果。
    """
    global _diyu_use_at, _diyu_use_attempts, _diyu_phase
    if now - _diyu_use_at < DIYU_USE_GRACE:
        return False
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    if now - _diyu_use_at < DIYU_USE_RETRY_AFTER:
        return False
    if _diyu_use_attempts >= DIYU_USE_MAX_ATTEMPTS:
        _diyu_phase = 2
        return False
    ok, info = _use_task_item(win, DIYU_ITEM_ICON, DIYU_ITEM_LABEL,
                              DIYU_ITEM_THRESHOLD, DIYU_ITEM_FIND_TIMEOUT)
    _diyu_use_at = now
    _diyu_use_attempts += 1
    if ok:
        _diyu_phase = 2
        log(f"[名望] 地狱永镇：已再次使用狱守令（第 {_diyu_use_attempts} 次），"
            f"等待封印加固结果", "SYS")
    else:
        log(f"[名望] 地狱永镇：再次使用狱守令失败（{info}），稍后重试",
            "WARN")
    return ok


def _diyu_check_outcome(win, items, img_np, now):
    """phase 2：修补后等坐标链接变红（完成）→ 点下一处/等任务完成。

    修补生效 = 追踪面板亮绿下划线段数少于用令时（该坐标链接变红）。
    变红后仍有剩余亮绿下划线 → 点下一处坐标链接（phase 0 重新武装位移
    门）；全部变红 → phase 3 只等任务从追踪面板消失（follow 判定完成）。
    宽限过后仍未变红 → 按间隔限次重试用令（用令被对话框/遮挡吞掉时
    兜底）。不做战斗判定。
    """
    global _diyu_phase, _diyu_stable, _diyu_last_pos, _diyu_need_move, \
        _diyu_walk_from, _diyu_move_stuck, _diyu_stuck_cycles, _diyu_use_at, \
        _diyu_use_attempts, _diyu_use_retries, _diyu_pending_at_click
    if now - _diyu_use_at < DIYU_USE_GRACE:
        return False
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    runs = _diyu_pending_runs(img_np)
    if len(runs) >= _diyu_pending_at_click:
        # 当前坐标链接仍未变红：限次重试用令
        if now - _diyu_use_at >= DIYU_USE_RETRY_AFTER \
                and _diyu_use_retries < DIYU_USE_RETRY_MAX \
                and _diyu_use_attempts < DIYU_USE_MAX_ATTEMPTS:
            _diyu_use_retries += 1
            ok, info = _use_task_item(win, DIYU_ITEM_ICON, DIYU_ITEM_LABEL,
                                      DIYU_ITEM_THRESHOLD,
                                      DIYU_ITEM_FIND_TIMEOUT)
            _diyu_use_at = now
            _diyu_use_attempts += 1
            log(f"[名望] 地狱永镇：坐标链接未变红，重试使用狱守令"
                f"（{info}，{_diyu_use_retries}/{DIYU_USE_RETRY_MAX}）",
                "WARN")
            return ok
        return False
    _diyu_use_retries = 0
    if not runs:
        _diyu_phase = 3
        log("[名望] 地狱永镇：封印已加固（坐标链接全部变红），"
            "等待任务从追踪面板消失", "SYS")
        return False
    pos = _seal_pos(win, items)
    if not _click_diyu_link(win, img_np):
        return False
    _diyu_phase = 0
    _diyu_stable = 0
    _diyu_last_pos = None
    _diyu_need_move = True
    _diyu_walk_from = pos
    _diyu_move_stuck = 0
    _diyu_stuck_cycles = 0
    _diyu_pending_at_click = len(runs)
    log(f"[名望] 地狱永镇：本处封印已加固（坐标链接变红），改点下一处"
        f"（剩余亮绿下划线 {len(runs)} 段）", "SYS")
    return True


def _handle_diyu_yongzhen(win, items, img_np):
    """地狱永镇执行状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「狱守令」「修补地狱的封印」（领取后「马面遇到
    一些麻烦了…」阶段不触发，由引擎默认绿字点击「马面」）。流程：点坐标
    链接（亮绿下划线）→ 到达 地狱迷宫一层 封印点（位置连续稳定）→ 任务
    储物格右键狱守令（第 1 次触发暗雷战斗）→ 战后剧情对话 → 再右键
    狱守令（第 2 次修补生效）→ 坐标链接变红 → 下一处；全部完成后等
    任务从追踪面板消失（follow 判定）。不做战斗判定。
    返回是否已处理（点击链接/使用狱守令）。
    """
    global _diyu_missing, _diyu_phase, _diyu_bag_close_at
    if _diyu_phase in (1, 2):
        # 用令后残留背包限频补关（对话框可能遮挡导致关闭失败）
        now = time.time()
        if now - _diyu_bag_close_at >= DIYU_BAG_CLOSE_INTERVAL \
                and _bag_box_on_frame(win, items):
            _diyu_bag_close_at = now
            log("[名望] 地狱永镇：检测到残留背包，尝试关闭", "INFO")
            _close_bag_quiet(win)
    if not _diyu_trigger(_seal_sig(items)):
        if _diyu_phase == 0:
            _diyu_missing += 1
            if _diyu_missing >= DIYU_ABSENT_RESET:
                _reset_diyu_state()
        return False
    _diyu_missing = 0
    now = time.time()
    if _diyu_phase == 3:
        return False  # 全部加固完成：等任务从追踪面板消失（follow 判定）
    if _diyu_phase == 2:
        return _diyu_check_outcome(win, items, img_np, now)
    if _diyu_phase == 1:
        return _diyu_after_first_use(win, items, img_np, now)
    return _diyu_wait_arrival(win, items, img_np, now)
