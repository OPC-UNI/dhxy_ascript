"""暗雷任务共享流程：到达目的地 → 降落 → 右键点地面走动遇敌。

用户 2026-12-25 规则（天庭降妖、抓鬼共用）：任务追踪中有「暗雷」时，
到达目的地后需要先落下（飞行驭器降落，zuoqi.ensure_landed），再自己
走动遇敌（暗雷按走动步数触发、站定不遇敌）。调用方传各自日志前缀
tag（如 "[天庭降妖]" / "[抓鬼]"）。

流程与名望「蛟魔复仇」暗雷链路 / 300环捕捉环同款：
1. 追踪面板文本含「暗雷」触发；目标地图从追踪文案中扫描已知地图名
   （WORLD_MAP_LABELS + 别名 + 层级/特殊地图，最长匹配）解析，解析不到
   时退化为「寻路启动后位置稳定即到达」（告警一次）。
2. 先寻路后降落：点追踪绿字自动寻路由 follow 引擎完成（本模块不点链接）；
   等位移启动（12s 未见位移视为已在目的地），目标地图内位置连续稳定
   ANLEI_ARRIVE_POLLS 轮才判到达 → 降落 → 关飞行驭器面板。
3. 降落后站定即右键点世界地面走动催发暗雷：降落完成第一次立即走（降落
   本身不会遇敌，不白等坐标复核）；后续走位用地图坐标站定判定（连续
   ANLEI_STAND_POLLS 次读数相同；坐标不可读时回退 WalkGuard 像素判定），
   走动中不点世界（防打断自动寻路，性能规则 13），标准对话框在场不点
   （交给对话处理链），两次点击最小间隔 ANLEI_WALK_MIN_INTERVAL 秒。
4. 战斗由 follow/battle 线程托管；触发词连续缺失 ANLEI_ABSENT_RESET 轮
   非空帧才复位（空 OCR 帧可能是战斗/加载过渡，不计数）。
5. 跨任务状态隔离：状态记录归属 tag，换任务 tag 自动复位（防上一任务
   残留的走位阶段被下一任务复用）；同任务新一轮由调用方 reset。
"""
import re
import time

from ..core.app_utils import log, norm_text
from ..core import app_utils
from ..device import battle as battle_lib
from ..device import map as game_map
from ..device import task_tracker
from ..device import zuoqi
from ..device.dialog_common import (DIALOG_FRAME_THRESHOLD, WalkGuard,
                                    dialog_frame_score)

TAG = "[暗雷]"
ANLEI_KEYWORD = "暗雷"
ANLEI_ABSENT_RESET = 5          # 触发词连续缺失非空轮询数 → 复位
ANLEI_MOVE_DELTA = 5            # 寻路启动位移判定（像素，同暗雷链路）
ANLEI_MOVE_WAIT = 12.0          # 未见位移视为已在目的地的超时（秒）
ANLEI_ARRIVE_POLLS = 3          # 到达判定：位置连续稳定轮询数
ANLEI_POS_TOLERANCE = 3         # 到达判定：坐标稳定容差（像素）
ANLEI_POS_CHECK_INTERVAL = 1.0  # 位置读取/到达判定限频（秒）
ANLEI_LAND_RETRY_AFTER = 5.0    # 降落失败重试间隔（秒）
ANLEI_WALK_CHECK_INTERVAL = 0.5  # 走位检查最小间隔（秒）
ANLEI_WALK_MIN_INTERVAL = 2.0    # 两次走位点击最小间隔（秒）
ANLEI_STAND_POLLS = 2           # 坐标站定：连续相同读数次数（≈1s）
# 走位点四点轮换（窗口坐标，安全世界区四角，避追踪面板/底栏/右侧血蓝；
# 与名望暗雷/捕捉环同标定）：对角轮换，单次走位距离最大
ANLEI_WALK_POINTS = ((430, 660), (950, 230), (950, 660), (430, 230))
ANLEI_MAP_SUFFIX_RE = re.compile(r"(?:附近|一带|之内|以内|内|中|的)+$")

_STATE = {"armed": False, "phase": 0, "target": None, "missing": 0,
          "pos_at": 0.0, "land_at": 0.0, "walk_from": None,
          "move_seen": False, "walk_at": 0.0, "stable": 0,
          "last_pos": None, "walk_click_at": 0.0, "walk_idx": 0,
          "stand_pos": None, "stand_hits": 0, "first_walk": False,
          "warned": False, "tag": None}
_FRAME = {"items": None, "img": None, "pos": None}
_UNSET = object()
_WALK_GUARD = WalkGuard()
_KNOWN_MAPS = None


def _reset_state():
    """暗雷状态机复位（触发词连续缺失 / 新任务开始 / 测试）。"""
    _STATE.update(armed=False, phase=0, target=None, missing=0,
                  pos_at=0.0, land_at=0.0, walk_from=None, move_seen=False,
                  walk_at=0.0, stable=0, last_pos=None, walk_click_at=0.0,
                  walk_idx=0, stand_pos=None, stand_hits=0, first_walk=False,
                  warned=False, tag=None)
    _FRAME.update(items=None, img=None, pos=_UNSET)
    _WALK_GUARD.reset()


reset_anlei_state = _reset_state


def _reset_arrival():
    """目标地图变化：重新等寻路/到达/降落（降落重试时钟不复位）。"""
    _STATE.update(phase=0, walk_from=None, move_seen=False, walk_at=0.0,
                  stable=0, last_pos=None, walk_click_at=0.0, stand_pos=None,
                  stand_hits=0, first_walk=False)
    _WALK_GUARD.reset()


def _task_text_from_items(items):
    """追踪面板（x<PANEL_MAX_X）OCR 文本拼接（同行重叠框去边界重复字）。"""
    rows = [(t, r) for t, r, s in (items or [])
            if s >= 0.55 and r[0] < task_tracker.PANEL_MAX_X]
    rows.sort(key=lambda it: (it[1][1], it[1][0]))
    text = ""
    prev = None
    for t, r in rows:
        if text and prev is not None \
                and max(r[0], prev[0]) < min(r[2], prev[2]) \
                and abs((r[1] + r[3]) - (prev[1] + prev[3])) <= 10:
            dup = 0
            for n in range(1, min(len(text), len(t), 4) + 1):
                if text[-n:] == t[:n]:
                    dup = n
            if dup:
                t = t[dup:]
        text += t
        prev = r
    return text


def _known_maps():
    """已知地图名表（规范化名 → 规范地图名），长名在前供最长匹配。"""
    global _KNOWN_MAPS
    if _KNOWN_MAPS is None:
        from ..device import map_nav
        entries = [(norm_text(name), name)
                   for name in map_nav.all_navigate_maps()]
        aliases = getattr(game_map, "WORLD_MAP_NAME_ALIASES", {}) or {}
        for alias, canon in aliases.items():
            entries.append((norm_text(alias), canon))
        entries.sort(key=lambda e: -len(e[0]))
        _KNOWN_MAPS = [(n, m) for n, m in entries if n]
    return _KNOWN_MAPS


def parse_anlei_map(text):
    """追踪文案 → 目标地图名（扫描已知地图名，最长匹配）；无则 None。"""
    plain = norm_text(text or "")
    if not plain:
        return None
    for norm_name, name in _known_maps():
        if norm_name in plain:
            return ANLEI_MAP_SUFFIX_RE.sub("", name)
    return None


def _map_match(current, target):
    """当前位置地名与目标地图是否一致（等长 ≥3 字容 1 字 OCR 误读）。"""
    if not current or not target:
        return False
    aliases = getattr(game_map, "WORLD_MAP_NAME_ALIASES", {}) or {}
    cur = aliases.get(current, current)
    tgt = aliases.get(target, target)
    if cur == tgt:
        return True
    if len(cur) == len(tgt) >= 3:
        return sum(a != b for a, b in zip(cur, tgt)) <= 1
    return False


def _shared_img(win, items):
    """extras 链共享帧（同一 items 对象每轮询只截一帧；持引用防 id 复用）。"""
    if _FRAME["items"] is not items:
        _FRAME.update(items=items, img=win.capture(force_activate=False),
                      pos=_UNSET)
    return _FRAME["img"]


def _shared_pos(win, items):
    """共享帧上的地图位置读取（结果按帧缓存，None 也缓存）。"""
    img = _shared_img(win, items)
    if _FRAME["pos"] is _UNSET:
        _FRAME["pos"] = (None if img is None
                         else game_map.read_map_position(win, img=img))
    return _FRAME["pos"]


def _step_arrival(win, items, now, tag):
    """phase 0：等寻路启动 → 目标地图内位置稳定 → 降落（同暗雷链路）。"""
    st = _STATE
    pos = _shared_pos(win, items)
    if pos is None:
        return False  # 位置不可读（加载/飞行过渡帧）：下轮再查
    if not st["move_seen"]:
        if st["walk_from"] is None:
            st["walk_from"] = pos
            st["walk_at"] = now
        moved = (pos[0] != st["walk_from"][0]
                 or abs(pos[1] - st["walk_from"][1]) > ANLEI_MOVE_DELTA
                 or abs(pos[2] - st["walk_from"][2]) > ANLEI_MOVE_DELTA)
        if moved:
            st["move_seen"] = True
            log(f"{tag}暗雷：寻路已启动，等待到达"
                f"{st['target'] or '目的地'}后降落", "INFO")
        elif now - st["walk_at"] >= ANLEI_MOVE_WAIT:
            st["move_seen"] = True
            st["last_pos"] = pos
            st["stable"] = ANLEI_ARRIVE_POLLS
            log(f"{tag}暗雷：未见位移（可能已在目的地），按到达处理",
                "INFO")
        else:
            return False
    pos = _shared_pos(win, items)
    if pos is None:
        return False
    if st["target"] is not None and not _map_match(pos[0], st["target"]):
        st["stable"] = 0  # 仍在其它地图寻路中：稳定计数清零
        st["last_pos"] = pos
        return False
    last = st["last_pos"]
    if (last is not None and pos[0] == last[0]
            and abs(pos[1] - last[1]) <= ANLEI_POS_TOLERANCE
            and abs(pos[2] - last[2]) <= ANLEI_POS_TOLERANCE):
        st["stable"] += 1
    else:
        st["stable"] = 0
    st["last_pos"] = pos
    if st["stable"] < ANLEI_ARRIVE_POLLS:
        return False  # 到达但仍在移动：等停下
    if now - st["land_at"] < ANLEI_LAND_RETRY_AFTER:
        return False  # 降落失败后的重试间隔未到
    st["land_at"] = now
    log(f"{tag}暗雷：已到达{st['target'] or pos[0]}，执行降落", "SYS")
    ok, info = zuoqi.ensure_landed(win)
    _closed, cinfo = zuoqi.close_feixingyuqi_panel(win)  # 降落后面板保持打开
    log(f"{tag}暗雷：降落{'成功' if ok else '失败'}：{info}；{cinfo}",
        "SYS" if ok else "WARN")
    if not ok:
        return False  # 战斗中/面板瞬态失败：按间隔重试
    st["phase"] = 1
    # 降落完成即站定且降落不会遇敌：第一次走位不必等坐标复核（同捕捉环）
    st["first_walk"] = True
    st["walk_click_at"] = 0.0
    st["stand_pos"] = None
    st["stand_hits"] = 0
    _WALK_GUARD.reset()
    return True


def _stand_update(pos):
    """坐标站定判定：连续 ANLEI_STAND_POLLS 次读数相同 → True。

    返回 True=站定 / False=移动中 / None=坐标不可读（回退像素判定）。
    """
    st = _STATE
    if pos is None:
        return None
    if st["stand_pos"] is not None and pos == st["stand_pos"]:
        st["stand_hits"] += 1
    else:
        st["stand_pos"] = pos
        st["stand_hits"] = 0
    return st["stand_hits"] >= ANLEI_STAND_POLLS


def _step_walk(win, items, now, tag):
    """phase 1：已到达并降落，站定即右键点地面走动催发暗雷遭遇。"""
    img = _shared_img(win, items)
    if img is None:
        return False
    if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
        return False  # 标准对话框在场：交给对话处理链
    first_walk = _STATE.get("first_walk", False)
    _STATE["first_walk"] = False
    if first_walk:
        stand = True  # 降落完成：人物已站立，直接点第一个走位点
    else:
        stand = _stand_update(_shared_pos(win, items))
        if stand is None:
            if _WALK_GUARD.walking(win, img=img) is not False:
                return False  # 坐标不可读且像素判定走动中：不点世界
        elif not stand:
            return False  # 坐标仍在变化：走动中，不点世界
    if now - _STATE["walk_click_at"] < ANLEI_WALK_MIN_INTERVAL:
        return False
    _STATE["walk_click_at"] = now
    _STATE.update(stand_pos=None, stand_hits=0)
    _WALK_GUARD.reset()
    x, y = ANLEI_WALK_POINTS[_STATE["walk_idx"] % len(ANLEI_WALK_POINTS)]
    _STATE["walk_idx"] += 1
    app_utils.human_click(win, x, y, button="secondary")
    log(f"{tag}暗雷：{'降落完成，' if first_walk else '站定未遇敌，'}"
        f"已右键点地面 ({x},{y}) 走动遇敌", "SYS")
    return True


def handle_anlei(win, items, tag=TAG):
    """暗雷任务状态机（follow extras 通道，每轮询一次）。

    tag：调用任务日志前缀（如 "[天庭降妖]" / "[抓鬼]"）；同时作为状态
    归属标记——换任务 tag 时自动复位上一任务的残留状态。
    返回是否已处理（执行了降落/走位动作）——仅动作帧返回 True（follow
    跳过本帧识别），等待帧返回 False 交回正常链路。
    """
    if battle_lib.watch_in_battle():
        return False  # 战斗中：保持状态（战斗线程托管）
    text = _task_text_from_items(items)
    if _STATE["armed"] and _STATE.get("tag") not in (None, tag):
        _reset_state()  # 换任务（如天庭降妖→抓鬼）：不复用上一任务状态
    if ANLEI_KEYWORD not in norm_text(text):
        if not _STATE["armed"]:
            return False
        if not text:
            return False  # 空 OCR 帧（加载/战斗过渡）：不计缺失
        _STATE["missing"] += 1
        if _STATE["missing"] < ANLEI_ABSENT_RESET:
            return False
        log(f"{tag}暗雷：追踪文案已不含「{ANLEI_KEYWORD}」，状态复位",
            "INFO")
        _reset_state()
        return False
    _STATE["missing"] = 0
    target = parse_anlei_map(text)
    if target is not None and target != _STATE["target"]:
        if _STATE["armed"]:
            _reset_arrival()
            log(f"{tag}暗雷：目标地图变为{target}，重新等待寻路到达后降落",
                "SYS")
        _STATE["target"] = target
    if not _STATE["armed"]:
        _reset_state()
        _STATE["armed"] = True
        _STATE["tag"] = tag
        _STATE["target"] = target
        if target:
            log(f"{tag}暗雷：目标地图{target}，寻路到达后降落并走动遇敌",
                "SYS")
        else:
            _STATE["warned"] = True
            log(f"{tag}暗雷：追踪文案未解析出目标地图（{text[:40]}），"
                f"按位置稳定判定到达后降落并走动遇敌", "WARN")
    now = time.time()
    if _STATE["phase"] == 1:
        if now - _STATE["pos_at"] < ANLEI_WALK_CHECK_INTERVAL:
            return False
        _STATE["pos_at"] = now
        return _step_walk(win, items, now, tag)
    if now - _STATE["pos_at"] < ANLEI_POS_CHECK_INTERVAL:
        return False  # 位置 OCR 限频（轮询热路径）
    _STATE["pos_at"] = now
    return _step_arrival(win, items, now, tag)
