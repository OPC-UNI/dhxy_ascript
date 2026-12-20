"""名望·蛟魔复仇（暗雷战斗）：到达文案地图 → 降落 → 走位催发暗雷。"""
import re
import time

from ..core.app_utils import log, human_click
from ..device import zuoqi
from ..device.dialog_common import (WalkGuard, dialog_frame_score,
                                     DIALOG_FRAME_THRESHOLD)
from .mingwang_common import _seal_frame, _seal_pos, _seal_sig

# ---- 蛟魔复仇（暗雷战斗）：追踪「请在<地图>仔细搜查（暗雷战斗）」→
#      寻路 → 到达目标地图 → 降落 → 点地面走位催发暗雷遭遇 ----
# 用户 2026-11-11 规则：追踪面板任务文案括号内含「暗雷战斗」时，点击
# 追踪绿字即自动寻路到文案中的地图（实机原文：「仙族兵士逃窜而去，
# 请在女儿村仔细搜查，可不能让让他就这么走了。（暗雷战斗）」→ 女儿村）；
# 脚本持续识别左上角地图位置地名，到达目标地图后执行降落（飞行驭器
# 已有能力 zuoqi.ensure_landed：面板识别飞行状态，飞行中点「降落」，
# 降落后关面板防遮挡），随后等待暗雷遭遇战斗——战斗由 follow_task/
# battle 线程托管，本状态机不做特殊处理。已降落标志保持到目标地图
# 变化（蛟魔复仇多段搜查换图重新降落）或触发词连续缺失复位；新任务
# 领取时一并复位。
# 2026-11-15 用户规则调整（先寻路后降落）：追踪文案出现时人物可能已站
# 在目标地图，旧逻辑会立即确认降落——但引擎点击追踪绿字开始寻路可能
# 再次起飞，白降落一次。改为先等「位移启动」（寻路已开始），再在目标
# 地图内位置连续稳定才判到达，到达后才降落。未见位移 JIAMO_MOVE_WAIT
# 秒（目的地就在脚下/点击未生效）也按到达放行，避免死等。
# 随机遇敌兜底（2026-11-15 用户规则 + 2026-11-17 修正）：到达稳定后仍
# 长时间未触发战斗且任务仍在（暗雷战斗文案仍可见）时**点击世界地面模拟
# 玩家行走**催发暗雷遭遇战（静默模式下 Alt+D 热键实测不会让人物随机
# 走动——2026-11-17 用户反馈连续多次静默投递零位移零战斗；点击是静默
# 通道已验证生效的世界交互，且走动本身就触发暗雷；走位点击一律**右键**
# ——左键是选择/交互，右键点地面才是走到该点，2026-11-24 用户实机纠正）。
# 走位点四点轮换防反复撞同一障碍/NPC；点击前须先确认站定（点屏/世界
# 点击规则，性能规则 13，防打断任务链路自动寻路）。
# 2026-11-25 用户实机效率反馈重做节奏：暗雷按走动步数触发、站定不遇敌，
# 旧参数「走位间隔 10s + 站定后再等 5s」使人物每次只走 ~2s、原地站
# ~9s（09:23:54 降落 → 09:24:38 才开战，44s / 4 次走位）。改为站定
# 直接信号（WalkGuard：位置文字区像素比对 + 长时「移动」坐标 OCR 复核）
# 确认站定即点下一个走位点，人物几乎持续走动；对话框在场不点（暗雷
# 遭遇开场白交给对话处理链）；走动中一律不点。战斗开始后由 follow/
# battle 线程接管。
JIAMO_ANLEI_KEYWORD = "暗雷战斗"     # 追踪触发词（任务描述括号内）
# 目标地图解析：「请在<地图>仔细搜查」——地图名 2~8 字非贪婪，锚定在
# 「仔细/搜查」之前（OCR 形近变体一并收录；_seal_sig 已去标点，直接在
# 拼接后的追踪面板文案上匹配）。解析失败时用 _JIAMO_AFTER_RE 的「请在」
# 后 10 字窗口做「当前地名出现在其中」兜底（见 _jiamo_arrived）。
JIAMO_MAP_RE = re.compile(
    r"请在([一-鿿]{2,8}?)(?:仔细|仔佃|仟细|行细|息细|搜查|搜査|搜察)")
_JIAMO_AFTER_RE = re.compile(r"请在([一-鿿]{2,10})")
JIAMO_MAP_SUFFIX_RE = re.compile(r"(?:附近|一带|之内|以内|内|中|的)+$")
# 锚词本身被捕获的退化形态（如「请在仔细搜查」缺地图名）：不作目标
_JIAMO_ANCHOR_WORDS = ("仔细", "仔佃", "仟细", "行细", "息细",
                       "搜查", "搜査", "搜察")
JIAMO_POS_CHECK_INTERVAL = 1.0   # 位置地名 OCR 最小间隔（秒；轮询热路径限频）
JIAMO_LAND_RETRY_AFTER = 5.0     # 降落失败（战斗中/面板未开）后的重试间隔（秒）
JIAMO_ABSENT_RESET = 5           # 触发词连续缺失轮询数 → 状态复位（空 OCR 帧不计）
# 先寻路后降落：位移启动 → 到达稳定 → 降落（2026-11-15 用户规则）
JIAMO_MOVE_DELTA = 5             # 判定寻路已启动的位移阈值（像素，同封印/镐）
JIAMO_MOVE_WAIT = 12.0           # 等待寻路启动时限（秒）——超时未见位移视为已在
                                 # 目的地；放行当轮直接视为稳定（12s 静止即证据，
                                 # 2026-11-24 优化：不再白等 ARRIVE_POLLS 轮）
JIAMO_ARRIVE_POLLS = 3           # 到达判定：位置连续稳定轮询数（同封印/镐；
                                 # 仅「见位移」路径需要，超时放行路径已隐含稳定）
JIAMO_POS_TOLERANCE = 3          # 到达判定：坐标稳定容差（像素）
# 随机遇敌兜底（点地面模拟行走）：站定即续走（2026-11-25 效率重做）
JIAMO_WALK_CHECK_INTERVAL = 0.5  # 站定判定/走位检查最小间隔（秒；像素比对
                                 # ~0.1ms，成本仅一次截窗；跟轮询 0.5s 同步）
JIAMO_WALK_MIN_INTERVAL = 2.0    # 两次走位点击最小间隔（秒）——点击后人物
                                 # 起步有延迟，防起步前连点同一轮走位
# 走位点（窗口坐标，四点轮换）：取安全世界区四角、相邻两点对角穿越屏幕
# ——单次走位距离最大（~340px，旧中心四点仅 ~210-260px，走动占比更高）。
# 避开所有 UI 面板（左上任务追踪 x<400/y200-355、左下自动战斗
# y≥690/x<330、右侧血蓝与技能栏 x>1020、顶部状态栏 y<200、底部技能栏
# y>735）；对角轮换防止连续撞同一障碍物或误点到同一 NPC。
JIAMO_WALK_POINTS = ((430, 660), (950, 230), (950, 660), (430, 230))
# 状态机：0=等寻路启动/到达/降落；1=已到达并降落，等战斗（点地面走位
# 兜底；保持到目标地图变化/复位）。
_jiamo_phase = 0
_jiamo_target = None          # 解析出的目标地图名
_jiamo_missing = 0            # 触发词连续缺失轮询数（≥JIAMO_ABSENT_RESET 复位）
_jiamo_pos_at = 0.0           # 上次位置地名检测时间（限频）
_jiamo_land_at = 0.0          # 上次降落尝试时间（重试间隔）
_jiamo_warned = False         # 目标地图解析失败已告警（每状态实例一次）
_jiamo_walk_from = None       # 等待寻路启动的起点位置
_jiamo_move_seen = False      # 已见位移（寻路已启动）或超时放行
_jiamo_walk_at = 0.0          # 首见文案时间（未见位移超时起点）
_jiamo_stable = 0             # 位置连续稳定轮询数（到达判定）
_jiamo_last_pos = None        # 上次位置
_jiamo_walk_click_at = 0.0    # 上次走位点击时间（连点保护间隔）
_jiamo_walk_idx = 0           # 走位点轮换下标
# 等战斗阶段的站定判定（WalkGuard：位置文字区像素直接信号 + 长时「移动」
# 坐标 OCR 复核，零 OCR 常规路径）：走动中不点世界（规则 13），站定即续走
_jiamo_walk_guard = WalkGuard()


def _jiamo_walk_click(win):
    """点击世界地面模拟玩家行走（蛟魔复仇：到达稳定仍未开战的催战兜底）。

    2026-11-17 用户修正：静默模式下 Alt+D 热键不会让人物随机走动
    （连续多次投递零位移零战斗），点击世界地面模拟玩家行走才是有效
    催战方式——走动本身触发暗雷遭遇。走位点按 JIAMO_WALK_POINTS 轮换；
    2026-11-25 起调用方在每个走位点点击前用 _jiamo_walk_guard
    （WalkGuard）确认人物站定 + 无对话框（世界点击须先确认站定，防
    打断自动寻路，性能规则 13），点击走 human_click 全局锁/静默通道。
    2026-11-24 用户实机纠正：必须**右键**点地面——左键是选择/交互
    （NPC/地面），右键才是走到该屏幕点（同洞内步行 map_nav 右键小步）。
    返回描述文案。
    """
    global _jiamo_walk_idx
    x, y = JIAMO_WALK_POINTS[_jiamo_walk_idx % len(JIAMO_WALK_POINTS)]
    _jiamo_walk_idx += 1
    human_click(win, x, y, button="secondary")
    return f"已点击世界地面 ({x},{y}) 模拟行走，等待暗雷遇敌"


# ---- 蛟魔复仇（暗雷战斗）：到达文案地图后降落，等待遭遇战斗 ----
def _reset_jiamo_state():
    """蛟魔复仇暗雷战斗状态机复位（新任务领取/触发词连续缺失）。"""
    global _jiamo_phase, _jiamo_target, _jiamo_missing, _jiamo_pos_at, \
        _jiamo_land_at, _jiamo_warned, _jiamo_walk_from, _jiamo_move_seen, \
        _jiamo_walk_at, _jiamo_stable, _jiamo_last_pos, \
        _jiamo_walk_click_at, _jiamo_walk_idx
    _jiamo_phase = 0
    _jiamo_target = None
    _jiamo_missing = 0
    _jiamo_pos_at = 0.0
    _jiamo_land_at = 0.0
    _jiamo_warned = False
    _jiamo_walk_from = None
    _jiamo_move_seen = False
    _jiamo_walk_at = 0.0
    _jiamo_stable = 0
    _jiamo_last_pos = None
    _jiamo_walk_click_at = 0.0
    _jiamo_walk_idx = 0
    _jiamo_walk_guard.reset()


def _reset_jiamo_arrival():
    """到达/寻路判定状态清零（目标地图变化时重新等待寻路）。

    降落重试时钟（_jiamo_land_at）不复位——文案 OCR 抖动来回解析成两个
    地图时不会把重试间隔打穿、每轮询都开面板。
    """
    global _jiamo_phase, _jiamo_walk_from, _jiamo_move_seen, \
        _jiamo_walk_at, _jiamo_stable, _jiamo_last_pos, \
        _jiamo_walk_click_at
    _jiamo_phase = 0
    _jiamo_walk_from = None
    _jiamo_move_seen = False
    _jiamo_walk_at = 0.0
    _jiamo_stable = 0
    _jiamo_last_pos = None
    _jiamo_walk_click_at = 0.0
    _jiamo_walk_guard.reset()


def _jiamo_target_map(sig):
    """从追踪文案解析目标地图名（「请在<地图>仔细搜查」）；失败返回 None。"""
    m = JIAMO_MAP_RE.search(sig)
    if m is None:
        return None
    name = JIAMO_MAP_SUFFIX_RE.sub("", m.group(1))
    if len(name) < 2 or name in _JIAMO_ANCHOR_WORDS:
        return None  # 缺地图名的退化文案（捕获到锚词本身）
    return name


def _jiamo_map_match(current, target):
    """当前位置地名与目标地图是否一致（等长 ≥3 字容 1 字 OCR 误读）。

    不做包含匹配：长安城/长安城东 这类前缀地图会把途经/邻近地图误判
    为到达（虽只多降落一次，仍以精确判定为准）。地图位置识别是标定
    资产、可信度高，容错只针对任务文案一侧的单字误读（如 女儿村→女儿材）。
    """
    if not current or not target:
        return False
    if current == target:
        return True
    if len(current) == len(target) >= 3:
        return sum(a != b for a, b in zip(current, target)) <= 1
    return False


def _jiamo_arrived(sig, current, target):
    """到达判定：地名与目标地图匹配；目标未解析时「请在」后窗口兜底。

    兜底只认「请在」后 10 字窗口内出现当前地名（如 OCR 把「仔细搜查」
    读花导致正则失败，但地名仍可读），避免把追踪面板其它任务的文案
    误当到达证据。
    """
    if _jiamo_map_match(current, target):
        return True
    if target is not None:
        return False
    m = _JIAMO_AFTER_RE.search(sig)
    return bool(m) and bool(current) and current in m.group(1)


def _jiamo_step_arrival(win, items, now):
    """phase 0：先等寻路启动，再判到达稳定，到达后降落。

    返回是否已处理（执行了降落）。未见位移 JIAMO_MOVE_WAIT 秒放行
    （目的地就在脚下/链接点击未生效），避免死等——放行时人物已连续
    12s 站定（每轮位置与起点差 ≤JIAMO_MOVE_DELTA），这份静止证据强于
    到达判定的 JIAMO_ARRIVE_POLLS 轮稳定确认，故放行当轮直接视为稳定：
    目标地图匹配即降落（2026-11-24 实机：超时判定 37s 已到达、41s 才
    降落，白等 3 轮稳定）；地图不匹配时仍清零重新累计（换图必然伴随
    移动/传送，旧行为保留）。见位移的正常路径仍须地图 + 位置连续稳定
    JIAMO_ARRIVE_POLLS 轮（容差 3px）。
    """
    global _jiamo_walk_from, _jiamo_move_seen, _jiamo_walk_at, \
        _jiamo_stable, _jiamo_last_pos, _jiamo_land_at, _jiamo_phase, \
        _jiamo_target
    if not _jiamo_move_seen:
        pos = _seal_pos(win, items)
        if pos is None:
            return False  # 位置不可读（加载/飞行过渡帧）：下轮再查
        if _jiamo_walk_from is None:
            _jiamo_walk_from = pos
            _jiamo_walk_at = now
        moved = (pos[0] != _jiamo_walk_from[0]
                 or abs(pos[1] - _jiamo_walk_from[1]) > JIAMO_MOVE_DELTA
                 or abs(pos[2] - _jiamo_walk_from[2]) > JIAMO_MOVE_DELTA)
        if moved:
            _jiamo_move_seen = True
            log("[名望] 蛟魔复仇：寻路已启动，等待到达目标地图后降落",
                "INFO")
        elif now - _jiamo_walk_at >= JIAMO_MOVE_WAIT:
            _jiamo_move_seen = True
            # 12s 无位移 = 已连续站定（每轮与起点差 ≤JIAMO_MOVE_DELTA），
            # 直接视为稳定：目标地图匹配当轮即降落，不再重复 3 轮稳定
            # 确认（2026-11-24 实机 37s 已到达、41s 才降落）。地图不匹配
            # 时下方到达分支会清零重计（换图必然伴随移动/传送）。
            _jiamo_last_pos = pos
            _jiamo_stable = JIAMO_ARRIVE_POLLS
            log("[名望] 蛟魔复仇：未见位移（可能已在目的地），按到达处理",
                "INFO")
        else:
            return False
    pos = _seal_pos(win, items)
    if pos is None:
        return False  # 位置不可读（加载/飞行过渡帧）：下轮再查
    if not _jiamo_arrived(_seal_sig(items), pos[0], _jiamo_target):
        # 仍在其它地图寻路中：稳定计数清零，继续等
        _jiamo_stable = 0
        _jiamo_last_pos = pos
        return False
    last = _jiamo_last_pos
    if (last is not None and pos[0] == last[0]
            and abs(pos[1] - last[1]) <= JIAMO_POS_TOLERANCE
            and abs(pos[2] - last[2]) <= JIAMO_POS_TOLERANCE):
        _jiamo_stable += 1
    else:
        _jiamo_stable = 0
    _jiamo_last_pos = pos
    if _jiamo_stable < JIAMO_ARRIVE_POLLS:
        return False  # 到达但仍在移动：等停下
    if _jiamo_target is None:
        _jiamo_target = pos[0]  # 「请在」窗口兜底命中：以当前地名落定目标
        log(f"[名望] 蛟魔复仇：位置兜底确认目标地图{_jiamo_target}", "INFO")
    if now - _jiamo_land_at < JIAMO_LAND_RETRY_AFTER:
        return False  # 降落失败后的重试间隔未到
    _jiamo_land_at = now
    log(f"[名望] 蛟魔复仇：已到达{_jiamo_target}并稳定，执行降落", "SYS")
    ok, info = zuoqi.ensure_landed(win)
    _closed, cinfo = zuoqi.close_feixingyuqi_panel(win)  # 降落后面板保持打开
    log(f"[名望] 蛟魔复仇：降落{'成功' if ok else '失败'}：{info}；{cinfo}",
        "SYS" if ok else "WARN")
    if not ok:
        return False  # 战斗中/面板瞬态失败：按间隔重试
    _jiamo_phase = 1
    _jiamo_walk_guard.reset()  # 进入等战斗阶段：站定判定从零建基线
    return True


def _jiamo_step_wait_battle(win, items, now):
    """phase 1：已到达并降落，等暗雷遭遇战斗；站定即续走（催发暗雷）。

    战斗由 follow_task/battle 线程托管，本步骤不做战斗操作。暗雷按走动
    步数触发、站定不遇敌（2026-11-25 用户实机：旧节奏走 2s 站 9s，降落
    → 开战 44s），故确认人物站定后**立即**点下一个走位点，人物几乎
    持续走动：
    - 站定用 WalkGuard 直接信号（位置文字区像素比对 + 长时「移动」
      坐标 OCR 复核，常规路径零 OCR，~0.1ms/次）；
    - 走动中一律不点世界（规则 13：世界点击会打断任务链路自动寻路
      ——阶段推进后 follow 点链接发起的寻路）；
    - 标准对话框在场不点（暗雷遭遇开场白交给对话处理链，防抢点）；
    - 两次点击间隔 JIAMO_WALK_MIN_INTERVAL 防起步前连点。
    返回是否已处理（点了世界地面）。
    """
    global _jiamo_walk_click_at
    rgb, bgr = _seal_frame(win, items)
    if rgb is None:
        return False  # 无帧（加载/截窗失败）：下轮再查
    if _jiamo_walk_guard.walking(win, img=rgb) is not False:
        return False  # 走动中/无法判断：不点世界（防打断自动寻路）
    if bgr is not None and dialog_frame_score(bgr) >= DIALOG_FRAME_THRESHOLD:
        return False  # 标准对话框在场：交给对话处理链，不抢点世界
    if now - _jiamo_walk_click_at < JIAMO_WALK_MIN_INTERVAL:
        return False  # 连点保护（点击生效起步有延迟）
    _jiamo_walk_click_at = now
    _jiamo_walk_guard.reset()  # 点击后按新基线重新判定走动/站定
    desc = _jiamo_walk_click(win)
    log(f"[名望] 蛟魔复仇：站定仍未触发战斗，{desc}", "SYS")
    return True


def _handle_jiamo_anlei(win, items, img_np):
    """蛟魔复仇暗雷战斗状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「暗雷战斗」——点击追踪绿字由 follow 引擎完成
    （本处理器不点链接，不干涉寻路）。phase 0 按 JIAMO_POS_CHECK_INTERVAL
    限频识别当前位置、phase 1 按 JIAMO_WALK_CHECK_INTERVAL 限频做站定
    判定与走位：
    1. **先寻路后降落**（2026-11-15 用户规则）：追踪文案出现时人物可能
       已站在目标地图（旧逻辑立即降落），但引擎点链接开始寻路可能再次
       起飞——先等位移启动（未见位移 JIAMO_MOVE_WAIT 超时放行），再在
       目标地图内位置连续稳定（JIAMO_ARRIVE_POLLS）判到达，到达后才
       调用飞行驭器降落（zuoqi.ensure_landed，降落后关面板防遮挡）。
    2. 到达降落、等暗雷遭遇战斗（battle 线程托管）；**任务仍在但未开战、
       确认站定后立即点击世界地面模拟玩家行走**催发（静默 Alt+D 不会让
       人物走动，2026-11-17 用户实测修正；2026-11-25 效率重做：站定即
       续走、不再等 5s/10s 固定时限——暗雷按走动步数触发）。
    目标地图变化（多段搜查换图）时重新执行寻路/到达/降落判定；
    触发词连续 JIAMO_ABSENT_RESET 轮缺失即复位（空 OCR 帧为战斗心跳/
    加载过渡，不计缺失，防战斗中清掉已降落状态导致战后重复降落）。
    返回是否已处理（执行了降落/点地面走位）。
    """
    global _jiamo_phase, _jiamo_target, _jiamo_missing, _jiamo_pos_at,         _jiamo_land_at, _jiamo_warned
    sig = _seal_sig(items)
    if JIAMO_ANLEI_KEYWORD not in sig:
        if sig:  # 空 OCR 帧不计缺失（战斗中面板不可见，见 docstring）
            _jiamo_missing += 1
            if _jiamo_missing >= JIAMO_ABSENT_RESET:
                _reset_jiamo_state()
        return False
    _jiamo_missing = 0
    target = _jiamo_target_map(sig)
    if target is not None and not _jiamo_map_match(_jiamo_target or "", target):
        first = _jiamo_target is None
        _jiamo_target = target
        if not first:
            # 目标地图变化：重新执行寻路/到达/降落判定（寻路/稳定状态
            # 清零；降落重试时钟不复位——见 _reset_jiamo_arrival）
            _reset_jiamo_arrival()
            log(f"[名望] 蛟魔复仇：目标地图变为{target}，重新等待寻路到达后降落",
                "SYS")
        else:
            log(f"[名望] 蛟魔复仇：目标地图{target}（暗雷战斗），"
                f"寻路到达并稳定后执行降落", "SYS")
    elif target is None and not _jiamo_warned:
        _jiamo_warned = True
        log("[名望] 蛟魔复仇：追踪文案未解析出目标地图（暗雷战斗），"
            "按「请在」后地名出现判定到达", "WARN")
    now = time.time()
    if _jiamo_phase == 1:
        if now - _jiamo_pos_at < JIAMO_WALK_CHECK_INTERVAL:
            return False  # 站定判定限频（像素比对 ~0.1ms，成本仅截窗）
        _jiamo_pos_at = now
        return _jiamo_step_wait_battle(win, items, now)
    if now - _jiamo_pos_at < JIAMO_POS_CHECK_INTERVAL:
        return False  # 位置 OCR 限频（轮询热路径，规则同 OCR 三原则）
    _jiamo_pos_at = now
    return _jiamo_step_arrival(win, items, now)
