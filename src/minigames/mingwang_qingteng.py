"""名望·清藤苏生（初级）：蓬莱掌门 → 空玉瓶接灵泉 → 浇灌枯藤。

流程（2027-01-01 实机全流程标定，山水云烟-飘过小虎鱼，初级卡片）：
- 山河名望看板接取「清藤苏生」（初级，卡片描述「龙首木托起的不止是元石
  岛，更是龙族的生命之源。」）→ 沧浪君台词「蓬莱掌门似乎遇上了麻烦，快去
  看看吧。」（无选项标准对话；文案与追踪行相同——**不得进 DIALOG_SKIP_
  TEXTS**：skip 表按 OCR 全文匹配，行走中追踪行同样命中会点屏取消寻路，
  交剧情兜底推进）→ 追踪「蓬莱掌门似乎遇上了麻烦，快去看看吧。」点绿字
  「蓬莱掌门」自动寻路（长安驿站传送到 蓬莱·瀛洲(85,64)，扣 400 两路费）
  到蓬莱掌门处自动弹三选项对话「甘霖滋养万物、苏枯还荣，承载着蓬莱所有
  生灵的希冀」选「<山河名望>」（DIALOG_OPTION_MAP）→ 第二屏「龙首木的
  藤蔓竟然开始有枯萎之状，若是放任下去，蓬莱岛恐怕……」三选项（给我讲讲
  龙首木的故事吧。/发生何事？/我只是路过。）选「发生何事？」→ 五屏无选项
  台词（少侠，大事不好！… / 如果藤蔓全部枯萎了会怎么样？ / 昔年龙首木将
  蓬莱岛抬起… / 这么严重？！那我也来帮忙。 / 多谢少侠！万幸藤蔓枯萎的
  速度颇为缓慢…以龙首木的天生元气为藤蔓恢复生机。）点屏推进
  （DIALOG_SKIP_TEXTS）→ 追踪变为「前往灵泉之下，使用背包中的空玉瓶接取
  灵泉吧。」
- 灵泉阶段（本模块状态机）：追踪行「灵泉之下」是亮绿下划线导航链接
  （实测下划线 y=270 x54..83）；「空玉瓶」是亮绿纯文字**无下划线**的物品
  说明链接、严禁点击——green_picker 只点「灵泉之下」（下划线吸附），读不到
  返回 PICK_FAIL 拒绝行级兜底。点「灵泉之下」自动寻路（同图 蓬莱·瀛洲
  (85,64)→(145,48)）→ 到达（位置连续稳定且在 瀛洲；点链接后先见位移门，
  同五庄封印/织云布雾/地狱永镇）→ 打开背包任务储物格右键「空玉瓶」
  （item_kongyuping.png，用户提供 47x46 RGB 模板，阈值 0.72：实测正常
  1.000、开包瞬间高亮 0.762、同包最相似其它物品 0.648）接取灵泉 → 用后
  关闭背包（_use_task_item 已含）→ 追踪变为「既已接取灵泉，即刻便去浇灌
  龙首木枯藤吧。」（触发词消失 → 本状态机复位不介入；用瓶后追踪未切换
  按间隔限次重试空玉瓶）。
- 浇灌阶段（引擎通用）：追踪绿字「枯藤」（「龙首木」为白字、枯藤亮绿带
  下划线）自动寻路到 蓬莱·瀛洲(29,19) 枯藤处 → 自动弹两选项对话「一根
  枯黄的藤蔓，看上去毫无生机。」选「将灵泉倾倒其上」（DIALOG_OPTION_
  MAP）→ 中央提示「恭喜少侠成功令龙首清藤恢复生机。」+ 奖励飘字（蟠桃王
  / 经验 / 获得10点积分 / 获得5点名望）→ 追踪面板任务消失 = 任务完成
  （follow 判定完成）。

import 期零副作用；不 import tasks/*。
"""
import time

from ..core.app_utils import log, human_click
from ..device import items as item_catalog
from ..device import task_tracker
from .mingwang_common import (_seal_dialog_blocking, _seal_link_point,
                              _seal_pos, _seal_sig, _use_task_item)

# 追踪触发词：灵泉阶段文案。领取后第一阶段「蓬莱掌门似乎遇上了麻烦…」与
# 用瓶后的浇灌阶段「既已接取灵泉，即刻便去浇灌龙首木枯藤吧。」不含这些
# 词——前段由引擎默认绿字点击「蓬莱掌门」，后段默认绿字点击「枯藤」+ 对话
# 表处理。（「清藤苏生」任务标题两阶段都在，不能作触发词。）
QT_TASK_KEYWORDS = ("空玉瓶", "灵泉之下")
QT_LINK_KEYWORD = "灵泉之下"   # 导航绿字（空玉瓶是物品说明链接严禁点击）
QT_MAP = "瀛洲"               # HUD 位置地名（read_map_position 归一化结果，
                              # 窗口标题关卡名为「蓬莱·瀛洲」）
QT_ARRIVE_POLLS = 3           # 位置连续稳定轮询数判定到达（同五庄封印/显形镜）
QT_POS_TOLERANCE = 3          # 坐标稳定容差（像素，同显形镜）
QT_MOVE_DELTA = 5             # 判定寻路已启动的位移阈值（同显形镜）
QT_MOVE_STUCK_MAX = 4         # 点链接后位置连续不变轮询数 → 重点链接
QT_STUCK_CYCLES_USE = 3       # 连续重点周期仍无位移 → 视为已在灵泉之下放行
QT_USE_GRACE = 3.0            # 用瓶后等待追踪切换文案的宽限（秒）
QT_USE_RETRY_AFTER = 8.0      # 用瓶后追踪未切换的重试间隔（秒）
QT_USE_MAX_ATTEMPTS = 3       # 同一灵泉点用瓶尝试上限（防吞点击空转）
QT_ABSENT_RESET = 5           # 触发词连续缺失轮询数 → 复位
# 任务储物格道具「空玉瓶」（用户 2027-01-01 提供模板 47x46 RGB）：实测
# 正常 1.000、开包瞬间高亮白框 0.762、同包最相似其它物品 0.648 → 阈值
# 0.72 分离（物品用掉后空格处最高 ~0.65 不会误命中）。
QT_ITEM_ICON = item_catalog.icon("kongyuping")
QT_ITEM_LABEL = "空玉瓶"
QT_ITEM_THRESHOLD = 0.72
QT_ITEM_FIND_TIMEOUT = 10.0

# 状态机：0=等寻路到达（稳定且在 瀛洲）→ 用空玉瓶；
# 1=已用空玉瓶，等追踪切到浇灌阶段（触发词消失即复位；未切换限次重试）
_qt_phase = 0
_qt_stable = 0                # 位置连续稳定轮询数
_qt_last_pos = None           # 上次位置
_qt_need_move = True          # 点链接后须先见位移才允许用瓶（防原地误用）
_qt_walk_from = None          # 点链接时的位置（移动验证起点）
_qt_move_stuck = 0            # 点链接后位置连续不变轮询数
_qt_stuck_cycles = 0          # 连续重点周期数（无位移 → 视为已在灵泉之下）
_qt_use_at = 0.0              # 上次用瓶时间（宽限/重试间隔起点）
_qt_use_attempts = 0          # 用瓶尝试次数（含被吞）
_qt_missing = 0               # 触发词连续缺失轮询数（≥QT_ABSENT_RESET 复位）


def _reset_qingteng_state():
    """清藤苏生状态机复位（新任务领取成功/跨任务防残留/进入浇灌阶段）。"""
    global _qt_phase, _qt_stable, _qt_last_pos, _qt_need_move, \
        _qt_walk_from, _qt_move_stuck, _qt_stuck_cycles, _qt_use_at, \
        _qt_use_attempts, _qt_missing
    _qt_phase = 0
    _qt_stable = 0
    _qt_last_pos = None
    _qt_need_move = True
    _qt_walk_from = None
    _qt_move_stuck = 0
    _qt_stuck_cycles = 0
    _qt_use_at = 0.0
    _qt_use_attempts = 0
    _qt_missing = 0


def _qt_trigger(sig):
    """追踪面板文案是否触发起清藤苏生灵泉阶段流程。"""
    return any(kw in sig for kw in QT_TASK_KEYWORDS)


def _qt_map_match(current, target=QT_MAP):
    """当前位置地名与目标地图是否一致（含「蓬莱·瀛洲」整名容错）。"""
    if not current or not target:
        return False
    c = current.strip()
    if c == target or target in c:
        return True
    if len(c) == len(target) >= 3:
        return sum(a != b for a, b in zip(c, target)) <= 1
    return False


def _qt_link_point(items, img_np):
    """定位「灵泉之下」导航绿字（下划线吸附），返回点击点或 None。

    限定追踪面板列（panel_row_xmax，排除居中对话框文案）。「空玉瓶」是
    纯绿文字物品说明链接（无下划线），严禁点击；只按「灵泉之下」定位。
    未读出返回 None，由调用方等待重试（禁止行级兜底）。
    """
    xmax = task_tracker.panel_row_xmax(img_np)
    panel = [it for it in items if it[2] >= 0.55 and it[1][0] < xmax]
    return _seal_link_point(panel, img_np, QT_LINK_KEYWORD)


def _qt_green_picker(items, img_np):
    """track_task green_picker：清藤苏生只点「灵泉之下」导航绿字。

    触发词在但链接未读出 → PICK_FAIL 等待重试：行级兜底可能点到
    「空玉瓶」物品说明绿字（点开物品说明）。非本任务阶段返回 None 回退
    引擎行级选择（「蓬莱掌门」「枯藤」链接由引擎默认处理）。
    """
    if not _qt_trigger(_seal_sig(items)):
        return None
    pt = _qt_link_point(items, img_np)
    if pt is None:
        return task_tracker.PICK_FAIL
    return pt


def _click_qt_link(win, items, img_np):
    """点击「灵泉之下」链接；未定位返回 False。"""
    pt = _qt_link_point(items, img_np)
    if pt is None:
        return False
    human_click(win, pt[0], pt[1])
    log(f"[名望] 清藤苏生：已点击追踪「{QT_LINK_KEYWORD}」链接 "
        f"@({pt[0]},{pt[1]})", "SYS")
    return True


def _qt_same_pos(a, b):
    """位置是否视为同一（地名相同、坐标差 ≤ QT_POS_TOLERANCE）。"""
    return (a is not None and b is not None
            and a[0].strip() == b[0].strip()
            and abs(a[1] - b[1]) <= QT_POS_TOLERANCE
            and abs(a[2] - b[2]) <= QT_POS_TOLERANCE)


def _qt_wait_arrival(win, items, img_np, now):
    """phase 0：等寻路到达（稳定且在 瀛洲）→ 任务储物格右键空玉瓶。

    到达判定同五庄封印/织云布雾：连续 QT_ARRIVE_POLLS 次坐标差
    ≤ QT_POS_TOLERANCE 即到达；**点链接后须先见位移（寻路启动）才允许
    用瓶**（防原地误用：蓬莱掌门对话点同样「位置稳定」）。无位移达
    QT_MOVE_STUCK_MAX 轮询 → 对话框在场先让对话推进（点击会被吞），
    否则重点「灵泉之下」链接；连续 QT_STUCK_CYCLES_USE 个周期仍无位移
    （断点续跑时人物已站在灵泉之下）→ 视为已到达放行。到达后右键空玉瓶
    接取灵泉（_use_task_item 用后关背包），进入 phase 1 等追踪切换。
    """
    global _qt_stable, _qt_last_pos, _qt_need_move, _qt_walk_from, \
        _qt_move_stuck, _qt_stuck_cycles, _qt_phase, _qt_use_at, \
        _qt_use_attempts
    pos = _seal_pos(win, items)
    if pos is None:
        return False  # 位置不可读（加载/传送过渡帧）：下轮再查
    if _qt_same_pos(pos, _qt_last_pos):
        _qt_stable += 1
    else:
        _qt_stable = 1
    _qt_last_pos = pos
    if _qt_need_move:
        if _qt_walk_from is None:
            _qt_walk_from = pos
        if (pos[0].strip() != _qt_walk_from[0].strip()
                or abs(pos[1] - _qt_walk_from[1]) > QT_MOVE_DELTA
                or abs(pos[2] - _qt_walk_from[2]) > QT_MOVE_DELTA):
            _qt_need_move = False
            _qt_stable = 0
            _qt_move_stuck = 0
            _qt_stuck_cycles = 0
            log("[名望] 清藤苏生：寻路已启动，前往灵泉之下", "INFO")
        else:
            _qt_move_stuck += 1
            if _qt_move_stuck >= QT_MOVE_STUCK_MAX:
                _qt_move_stuck = 0
                blocking, no_option = _seal_dialog_blocking(win, items,
                                                            img_np)
                if blocking:
                    return no_option
                _qt_stuck_cycles += 1
                if _qt_stuck_cycles >= QT_STUCK_CYCLES_USE:
                    _qt_need_move = False
                    _qt_stable = 0
                    log("[名望] 清藤苏生：多次点击链接仍无位移，"
                        "视为已在灵泉之下", "WARN")
                elif _click_qt_link(win, items, img_np):
                    log("[名望] 清藤苏生：寻路未启动，已重新点击"
                        "「灵泉之下」链接", "WARN")
                    _qt_walk_from = pos
            return False
    if _qt_stable < QT_ARRIVE_POLLS:
        return False
    if not _qt_map_match(pos[0]):
        return False  # 跨图寻路途中，尚未到达 瀛洲
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    ok, info = _use_task_item(win, QT_ITEM_ICON, QT_ITEM_LABEL,
                              QT_ITEM_THRESHOLD, QT_ITEM_FIND_TIMEOUT)
    if not ok:
        _qt_stable = 0
        log(f"[名望] 清藤苏生：{info}，稍后重试", "WARN")
        return False
    _qt_phase = 1
    _qt_use_at = time.time()
    _qt_use_attempts = 1
    log(f"[名望] 清藤苏生：已到达灵泉之下{pos}，已使用空玉瓶接取灵泉",
        "SYS")
    return True


def _qt_after_use(win, items, img_np, now):
    """phase 1：已用空玉瓶；追踪未切到浇灌阶段（被吞/未生效）时限次重试。

    宽限 QT_USE_GRACE 后（追踪文案应切为「既已接取灵泉，即刻便去浇灌
    龙首木枯藤吧。」→ 触发词消失由 _handle_qingteng 复位本状态机）；
    仍停留灵泉阶段则按 QT_USE_RETRY_AFTER 间隔重试空玉瓶（上限
    QT_USE_MAX_ATTEMPTS；空玉瓶已用掉时查找失败只告警不空等）。
    """
    global _qt_use_at, _qt_use_attempts
    if now - _qt_use_at < QT_USE_GRACE:
        return False
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    if now - _qt_use_at < QT_USE_RETRY_AFTER:
        return False
    if _qt_use_attempts >= QT_USE_MAX_ATTEMPTS:
        return False
    ok, info = _use_task_item(win, QT_ITEM_ICON, QT_ITEM_LABEL,
                              QT_ITEM_THRESHOLD, QT_ITEM_FIND_TIMEOUT)
    _qt_use_at = now
    _qt_use_attempts += 1
    log(f"[名望] 清藤苏生：追踪未推进，重试使用空玉瓶（{info}，"
        f"{_qt_use_attempts}/{QT_USE_MAX_ATTEMPTS}）", "WARN")
    return ok


def _handle_qingteng(win, items, img_np):
    """清藤苏生执行状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「空玉瓶」「灵泉之下」（领取后第一阶段「蓬莱掌门
    似乎遇上了麻烦…」与用瓶后的浇灌阶段「既已接取灵泉，即刻便去浇灌
    龙首木枯藤吧。」不含这些词——前段由引擎默认绿字点击「蓬莱掌门」，后段
    默认绿字点击「枯藤」+ 对话表处理）。流程：点「灵泉之下」链接自动寻路
    → 到达（位置连续稳定且在 瀛洲；先见位移门）→ 任务储物格右键空玉瓶
    接取灵泉（用后关背包）→ 追踪切到浇灌阶段（触发词消失 → 复位）。
    用瓶后追踪未切换 → 宽限后限次重试。返回是否已处理。
    """
    global _qt_missing, _qt_phase
    if not _qt_trigger(_seal_sig(items)):
        _qt_missing += 1
        if _qt_missing >= QT_ABSENT_RESET:
            _reset_qingteng_state()
        return False
    _qt_missing = 0
    now = time.time()
    if _qt_phase == 1:
        return _qt_after_use(win, items, img_np, now)
    return _qt_wait_arrival(win, items, img_np, now)
