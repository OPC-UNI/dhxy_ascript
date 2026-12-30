"""名望·织云布雾（仙族·初级）：点坐标链接 → 蟠桃园布云（织云小舟+天庭彩云）。

流程（2026-12-30 实机标定，佳期良年-道影，仙族初级卡片）：
- 领取后武尊神台词「那你便去看看天庭的织云女仙遇到什么麻烦了。」
  （无选项标准对话框，点屏关闭）→ 追踪「看看天庭的织云女仙遇到什么
  麻烦了。」点绿字「织云女仙」自动寻路（长安→大唐境内→天宫）到天宫
  织云女仙处自动弹三选项对话，选「武尊神遣我过来帮忙一下。」
  （DIALOG_OPTION_MAP）→ 无选项台词「请乘上织云小舟在蟠桃园的
  （112,70）、（39,34）、（143,143）处布下云雾。」点屏关闭。
- 追踪变为「进入蟠桃园后，使用背包中的织云小舟，再使用天庭彩云在
  （112,70）、（39,34）、（143,143）处布下云雾。（若有事情暂离，重回
  蟠桃园后乘上织云小舟可继续布云）」：三处坐标是亮绿带下划线的导航
  链接（「织云小舟」「天庭彩云」是纯绿字物品说明链接、无下划线，
  **严禁点击**——点开物品说明；green_picker 只点坐标链接下划线，
  无待布链接时返回 PICK_FAIL 拒绝行级兜底）。
- 点一处未完成（亮绿）坐标链接 → 游戏自动寻路（跨图经驿站/瑶池进
  蟠桃园，到达该坐标）→ 打开任务储物格依次右键使用：
  1) 织云小舟（乘坐小舟；已在船上再右键无副作用——2026-12-30 实机
     在船上重复右键验证角色仍乘船、随后布云成功，故每次到达都按
     「织云小舟 → 天庭彩云」使用，无需判断船上状态）；
  2) 天庭彩云 → 中央提示「已成功布下一片云雾」，该坐标链接由亮绿
     变红（完成，同五庄封印链接变红规则）。
- 三处全部变红后第三朵云落下即任务完成：提示「已布好全部云雾了~」+
  奖励飘字 + 织云女仙台词「有劳少侠，云雾已全部布好了~」（无选项），
  追踪面板消失 → follow 判定完成。
- 坐标文案按任务实例动态给出（实测「（112,70）、（39,34）、
  （143,143）」），第三个坐标常跨行折成「（143,」+「143）」（区域 OCR
  漏读折行段，不可依赖 OCR 解析坐标）——因此**不解析坐标文本**：
  - 待布点 = 追踪面板区亮绿实线下划线（task_tracker.underline_runs，
    下划线是链接专属标记：实测 3 处链接 4 段、长 34~65px，红=已完成）；
    扫描结果自上而下最靠前一段即下一个待布坐标链接（折行链接两段
    都可点，点中任一段即触发寻路）；
  - 到达判定同五庄封印/显形镜：位置连续 ZY_ARRIVE_POLLS=3 轮稳定
    （容差 3px）且在蟠桃园；点链接后须先见位移（寻路启动）才允许
    布云，无位移按 ZY_MOVE_STUCK_MAX 轮询重点链接、连续
    ZY_STUCK_CYCLES_USE 个周期仍无位移（断点续跑时已站在待布点）
    → 视为已到达放行。
- 布云生效 = 亮绿下划线段数少于布云时（该链接已变红）：ZY_USE_GRACE
  宽限后仍未变红按 ZY_USE_RETRY_AFTER 间隔重试天庭彩云（上限
  ZY_USE_RETRY_MAX 次），同五庄封印用符重试。

import 期零副作用；不 import tasks/*。
"""
import time

from ..core.app_utils import log, human_click
from ..device import items as item_catalog
from ..device import task_tracker
from .mingwang_common import (_bag_box_on_frame, _close_bag_quiet,
                              _seal_dialog_blocking, _seal_pos, _seal_sig,
                              _use_task_item)

# 追踪触发词：进入蟠桃园布云阶段文案。领取后第一阶段的「看看天庭的织云
# 女仙遇到什么麻烦了」不含这些词——该阶段由引擎默认绿字点击「织云女仙」，
# 本状态机不介入（「织云布雾」任务标题两阶段都在，不能作触发词）。
# 多短词 OR 兜底 OCR 漏字拆行（实测「进入蟠桃园后」「天庭彩云」稳定读出）。
ZY_TASK_KEYWORDS = ("进入蟠桃园后", "天庭彩云", "处布下云雾")
ZY_MAP = "蟠桃园"
ZY_ARRIVE_POLLS = 3            # 位置连续稳定轮询数判定到达（同五庄封印/显形镜）
ZY_POS_TOLERANCE = 3          # 坐标稳定容差（像素，同显形镜）
ZY_MOVE_DELTA = 5             # 判定寻路已启动的位移阈值（同显形镜）
ZY_MOVE_STUCK_MAX = 4         # 点链接后位置连续不变轮询数 → 重点链接
ZY_STUCK_CYCLES_USE = 3       # 连续重点周期仍无位移 → 视为已在待布点放行
# 坐标链接下划线：实测 2026-12-30 四段长 65/57/41/34px（同一处折行
# 链接拆两段），文字笔画连排 ≤13px → 20px 阈值可区分（同 task_tracker
# underline_runs 统一下划线规则）。
ZY_UNDERLINE_MIN_LEN = 20
# 点击 y = 下划线段所在行 y - 8：实测文字行 y289~302 / 下划线 y304
# （中心 295），折行续行文字 y308~318 / 下划线 y321（中心 313）；
# 实机按 (197,295) 点击成功触发自动寻路。
ZY_UNDERLINE_Y_OFFSET = 8
ZY_USE_GRACE = 3.0            # 布云后等待链接变红的宽限（秒）
ZY_USE_RETRY_AFTER = 15.0     # 链接仍未变红时重试布云间隔（秒）
ZY_USE_RETRY_MAX = 2          # 每处最多重试布云次数
ZY_ABSENT_RESET = 5           # phase 0 触发词连续缺失轮询数 → 复位
ZY_BAG_CLOSE_INTERVAL = 2.0   # 残留背包检测/关闭最小间隔（秒）
# 任务储物格两件道具（2026-12-30 实机采集：去格底裁片，格被选中/高亮时
# 底色会变，故只裁图标核心区）。实测匹配（项目灰度匹配）：真图 ≥0.996
# （天庭彩云，含高亮格）/ ≥0.984（织云小舟，含高亮格）；异品最高 0.852
# （同在任务储物格的其它物品）/ 世界帧 ≤0.82 → 阈值 0.9 / 0.85 分离。
ZY_BOAT_ICON = item_catalog.icon("zhiyunxiaozhou")
ZY_BOAT_LABEL = "织云小舟"
ZY_BOAT_THRESHOLD = 0.85
ZY_CLOUD_ICON = item_catalog.icon("tiantingcaiyun")
ZY_CLOUD_LABEL = "天庭彩云"
ZY_CLOUD_THRESHOLD = 0.9
ZY_ITEM_FIND_TIMEOUT = 10.0

# 状态机：0=等寻路到达（稳定且在蟠桃园）→ 用织云小舟+天庭彩云；
# 1=已布云等当前坐标链接变红（完成）→ 点下一处/等任务完成；
# 2=三处全部变红（不再操作，等 follow 判定任务从追踪面板消失）。
_zy_phase = 0
_zy_stable = 0              # 位置连续稳定轮询数
_zy_last_pos = None         # 上次位置
_zy_need_move = True        # 点链接后须先见位移才允许布云（防原地误布）
_zy_walk_from = None        # 点链接时的位置（移动验证起点）
_zy_move_stuck = 0          # 点链接后位置连续不变轮询数
_zy_stuck_cycles = 0        # 连续重点周期数（无位移 → 视为已在待布点）
_zy_use_at = 0.0            # 上次布云时间（宽限窗口起点）
_zy_use_retries = 0         # 当前待布点重试布云次数
_zy_pending_at_click = 0    # 布云时亮绿下划线段数（变少=链接变红）
_zy_missing = 0             # phase 0 触发词连续缺失轮询数（≥5 复位）
_zy_bag_close_at = 0.0      # 上次残留背包检测时间（限频）


def _reset_zhiyun_state():
    """织云布雾状态机复位（新任务领取成功/跨任务防残留）。"""
    global _zy_phase, _zy_stable, _zy_last_pos, _zy_need_move, \
        _zy_walk_from, _zy_move_stuck, _zy_stuck_cycles, _zy_use_at, \
        _zy_use_retries, _zy_pending_at_click, _zy_missing, \
        _zy_bag_close_at
    _zy_phase = 0
    _zy_stable = 0
    _zy_last_pos = None
    _zy_need_move = True
    _zy_walk_from = None
    _zy_move_stuck = 0
    _zy_stuck_cycles = 0
    _zy_use_at = 0.0
    _zy_use_retries = 0
    _zy_pending_at_click = 0
    _zy_missing = 0
    _zy_bag_close_at = 0.0


def _zy_trigger(sig):
    """追踪面板文案是否触发织云布雾流程（进入蟠桃园布云阶段）。"""
    return any(kw in sig for kw in ZY_TASK_KEYWORDS)


def _zy_pending_runs(img_np):
    """追踪面板区待布点的亮绿下划线段 [(row_y, start_x, end_x), ...]。

    已布点的坐标链接变红（红下划线不是亮绿 → 自动排除）；返回顺序
    自上而下、同行自左向右（underline_runs 行序），首段即下一个待布
    坐标链接（跨行折行链接两段都可点，点中任一段即触发寻路）。面板
    被遮挡/标题条模板未命中返回 []。img_np 为 RGB 整帧。
    """
    region = task_tracker.track_content_region(img_np)
    if region is None:
        return []
    l, t, r, b = region
    return task_tracker.underline_runs(img_np, l, t, r, b,
                                       min_len=ZY_UNDERLINE_MIN_LEN,
                                       all_runs=True)


def _zy_run_point(run):
    """下划线段 → 可点击点：段中点 x、下划线行上方 ZY_UNDERLINE_Y_OFFSET。"""
    row_y, start, end = run
    return int((start + end) // 2), int(row_y - ZY_UNDERLINE_Y_OFFSET)


def _zy_link_point(img_np):
    """下一个待布坐标链接的点击点（最靠前的亮绿下划线段）；无则 None。"""
    runs = _zy_pending_runs(img_np)
    if not runs:
        return None
    return _zy_run_point(runs[0])


def _zhiyun_green_picker(items, img_np):
    """track_task green_picker：织云布雾只点坐标链接下划线，绝不点物品链接。

    触发词在但无亮绿下划线（三处全红/过渡帧）→ PICK_FAIL 等待重试：
    行级兜底可能点到「织云小舟」「天庭彩云」物品说明绿字（点开物品
    说明）。非织云布雾任务返回 None 回退引擎行级选择。
    """
    if not _zy_trigger(_seal_sig(items)):
        return None
    pt = _zy_link_point(img_np)
    if pt is None:
        return task_tracker.PICK_FAIL
    return pt


def _click_zy_link(win, img_np):
    """点击下一个待布坐标链接（最靠前亮绿下划线段）；无则返回 False。"""
    runs = _zy_pending_runs(img_np)
    if not runs:
        return False
    pt = _zy_run_point(runs[0])
    human_click(win, pt[0], pt[1])
    log(f"[名望] 织云布雾：已点击待布坐标链接 @({pt[0]},{pt[1]})", "SYS")
    return True


def _zy_same_pos(a, b):
    """位置是否视为同一（地名相同、坐标差 ≤ ZY_POS_TOLERANCE）。"""
    return (a is not None and b is not None
            and a[0].strip() == b[0].strip()
            and abs(a[1] - b[1]) <= ZY_POS_TOLERANCE
            and abs(a[2] - b[2]) <= ZY_POS_TOLERANCE)


def _zy_wait_arrival(win, items, img_np, now):
    """phase 0：等寻路到达（位置连续稳定且在蟠桃园）→ 用织云小舟+天庭彩云。

    到达判定同五庄封印/显形镜：连续 ZY_ARRIVE_POLLS 次坐标差 ≤
    ZY_POS_TOLERANCE 即到达；**点坐标链接后须先见位移（寻路启动）才
    允许布云**（防原地误布：对话点/上一处布点位置同样「位置稳定」）。
    无位移达 ZY_MOVE_STUCK_MAX 轮询 → 重点待布坐标链接；连续
    ZY_STUCK_CYCLES_USE 个周期仍无位移（断点续跑时人物已站在待布点）
    → 视为已到达放行。到达后先右键织云小舟（已在船上重复右键无副
    作用，实机验证）再右键天庭彩云（布下一片云雾）。三处全部变红后
    无亮绿下划线 → 返回 False 只等任务从追踪面板消失（follow 判定）。
    """
    global _zy_stable, _zy_last_pos, _zy_need_move, _zy_walk_from, \
        _zy_move_stuck, _zy_stuck_cycles, _zy_phase, _zy_use_at, \
        _zy_pending_at_click, _zy_use_retries
    runs = _zy_pending_runs(img_np)
    if not runs:
        return False  # 三处均已布好（全部变红）：等任务从追踪面板消失
    pos = _seal_pos(win, items)
    if pos is None:
        return False
    if _zy_same_pos(pos, _zy_last_pos):
        _zy_stable += 1
    else:
        _zy_stable = 1
    _zy_last_pos = pos
    if _zy_need_move:
        if _zy_walk_from is None:
            _zy_walk_from = pos
        if (pos[0].strip() != _zy_walk_from[0].strip()
                or abs(pos[1] - _zy_walk_from[1]) > ZY_MOVE_DELTA
                or abs(pos[2] - _zy_walk_from[2]) > ZY_MOVE_DELTA):
            _zy_need_move = False
            _zy_stable = 0
            _zy_move_stuck = 0
            _zy_stuck_cycles = 0
        else:
            _zy_move_stuck += 1
            if _zy_move_stuck >= ZY_MOVE_STUCK_MAX:
                _zy_move_stuck = 0
                # 对话框在场先让对话处理（点击链接会被对话框吞掉）
                blocking, no_option = _seal_dialog_blocking(win, items, img_np)
                if blocking:
                    return no_option
                _zy_stuck_cycles += 1
                if _zy_stuck_cycles >= ZY_STUCK_CYCLES_USE:
                    _zy_need_move = False
                    _zy_stable = 0
                    log("[名望] 织云布雾：多次点击链接仍无位移，"
                        "视为已在待布点", "WARN")
                elif _click_zy_link(win, img_np):
                    log("[名望] 织云布雾：寻路未启动，已重新点击待布坐标链接",
                        "WARN")
                    _zy_walk_from = pos
            return False
    if _zy_stable < ZY_ARRIVE_POLLS:
        return False
    if pos[0].strip() != ZY_MAP:
        return False  # 跨图寻路途中，尚未进入蟠桃园
    # 对话框在场时不操作背包；无绿字选项的对话由共享推进处理
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    ok, info = _use_task_item(win, ZY_BOAT_ICON, ZY_BOAT_LABEL,
                              ZY_BOAT_THRESHOLD, ZY_ITEM_FIND_TIMEOUT)
    if not ok:
        _zy_stable = 0
        log(f"[名望] 织云布雾：{info}，稍后重试", "WARN")
        return False
    ok, info = _use_task_item(win, ZY_CLOUD_ICON, ZY_CLOUD_LABEL,
                              ZY_CLOUD_THRESHOLD, ZY_ITEM_FIND_TIMEOUT)
    if not ok:
        _zy_stable = 0
        log(f"[名望] 织云布雾：{info}，稍后重试", "WARN")
        return False
    _zy_phase = 1
    _zy_use_at = time.time()
    _zy_use_retries = 0
    _zy_pending_at_click = len(runs)
    log(f"[名望] 织云布雾：已在{ZY_MAP}使用织云小舟与天庭彩云，"
        f"等待布云生效（坐标链接变红）", "SYS")
    return True


def _zy_check_outcome(win, items, img_np, now):
    """phase 1：布云后等当前坐标链接变红（完成）→ 点下一处/等任务完成。

    布云生效 = 追踪面板亮绿下划线段数少于布云时（该坐标链接已变红，
    同五庄封印链接变红规则；跨行折行链接两段同时变红）。变红后仍有
    剩余亮绿下划线 → 点下一处待布坐标链接（phase 0 重新武装位移门）；
    三处全部变红 → phase 2 只等任务从追踪面板消失（follow 判定完成）。
    宽限过后仍未变红 → 按间隔限次重试天庭彩云（用云被对话框/遮挡吞掉
    时兜底）。不做战斗判定。
    """
    global _zy_phase, _zy_stable, _zy_last_pos, _zy_need_move, \
        _zy_walk_from, _zy_move_stuck, _zy_stuck_cycles, _zy_use_at, \
        _zy_use_retries, _zy_pending_at_click
    if now - _zy_use_at < ZY_USE_GRACE:
        return False
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    pending = _zy_pending_runs(img_np)
    if len(pending) >= _zy_pending_at_click:
        # 当前链接仍未变红：限次重试布云
        if now - _zy_use_at >= ZY_USE_RETRY_AFTER \
                and _zy_use_retries < ZY_USE_RETRY_MAX:
            _zy_use_retries += 1
            ok, info = _use_task_item(win, ZY_CLOUD_ICON, ZY_CLOUD_LABEL,
                                      ZY_CLOUD_THRESHOLD,
                                      ZY_ITEM_FIND_TIMEOUT)
            log(f"[名望] 织云布雾：坐标链接未变红，重试使用天庭彩云"
                f"（{info}，{_zy_use_retries}/{ZY_USE_RETRY_MAX}）", "WARN")
            if ok:
                _zy_use_at = now
            return ok
        return False
    _zy_use_retries = 0
    if not pending:
        _zy_phase = 2
        log("[名望] 织云布雾：三处坐标均已布好（链接全部变红），"
            "等待任务从追踪面板消失", "SYS")
        return False
    pos = _seal_pos(win, items)
    if not _click_zy_link(win, img_np):
        return False
    _zy_phase = 0
    _zy_stable = 0
    _zy_last_pos = None
    _zy_need_move = True
    _zy_walk_from = pos
    _zy_move_stuck = 0
    _zy_stuck_cycles = 0
    _zy_pending_at_click = len(pending)
    log(f"[名望] 织云布雾：已布下一片云雾（坐标链接变红），改点下一处"
        f"（剩余亮绿下划线 {len(pending)} 段）", "SYS")
    return True


def _handle_zhiyun(win, items, img_np):
    """织云布雾执行状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「进入蟠桃园后」「天庭彩云」「处布下云雾」
    等布云阶段文案（领取后「看看天庭的织云女仙…」阶段不触发，由引擎
    默认绿字点击「织云女仙」）。流程：点待布坐标链接（亮绿下划线）→
    到达蟠桃园待布点（位置连续稳定）→ 任务储物格依次用织云小舟、
    天庭彩云 → 坐标链接变红 → 下一处；三处全部布好后等任务从追踪
    面板消失（follow 判定）。不做战斗判定。
    返回是否已处理（点击链接/使用道具）。
    """
    global _zy_missing, _zy_phase, _zy_bag_close_at
    if _zy_phase in (1, 2):
        # 用道具后残留背包限频补关（对话框可能遮挡导致关闭失败）
        now = time.time()
        if now - _zy_bag_close_at >= ZY_BAG_CLOSE_INTERVAL \
                and _bag_box_on_frame(win, items):
            _zy_bag_close_at = now
            log("[名望] 织云布雾：检测到残留背包，尝试关闭", "INFO")
            _close_bag_quiet(win)
    if not _zy_trigger(_seal_sig(items)):
        if _zy_phase == 0:
            _zy_missing += 1
            if _zy_missing >= ZY_ABSENT_RESET:
                _reset_zhiyun_state()
        return False
    _zy_missing = 0
    now = time.time()
    if _zy_phase == 2:
        return False  # 三处全部布好：等任务从追踪面板消失（follow 判定）
    if _zy_phase == 1:
        return _zy_check_outcome(win, items, img_np, now)
    return _zy_wait_arrival(win, items, img_np, now)
