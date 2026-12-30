"""名望·不灭明灯（鬼族·高级）：兰若寺大师姐 → 地下鬼岛轮换鬼水汲取。

流程（2026-12-30 实机全流程标定，一生所爱-子曰·某某人，鬼族高级卡片）：
- 领取后追踪「兰若寺大师姐正在请求少侠帮助，请少侠前往助之。」点绿字
  「兰若寺大师姐」自动寻路（地府 → 兰若寺(144,80)）到兰若寺大师姐处
  自动弹三选项对话：「业火灯近日燃烧的越来越猛烈了，这大师姐不好当啊。」
  （业火灯为何燃烧的如此凶猛？/谛听大人派我前来帮忙。/我只是路过，
  不关我事。）选「谛听大人派我前来帮忙。」（DIALOG_OPTION_MAP）→ 无
  选项台词「我兰若寺湖水能缓和业火之力，寻常水脉不可替代，唯有地下
  鬼岛的鬼水能暂时起到代替作用，就劳烦少侠走一趟了。」（DIALOG_SKIP_
  TEXTS 点屏推进）。
- 追踪变为「前往地下鬼岛处，汲取东方鬼水和南方鬼水。\n当前状态：
  东方鬼水0/2份，南方鬼水0/1份。」点绿字「地下鬼岛」自动寻路（跨图
  到 地下鬼岛(1,137)）并重放对话「请少侠前往地下鬼岛处，汲取2份东方
  鬼水和1份南方鬼水，等你找到鬼水，这方寸水壶便有用了。」（正文内嵌
  绿色链接：地下鬼岛处/2份东方鬼水/1份南方鬼水，本模块只点不含链接的
  白字行「这方寸水壶便有用了。」关闭，不点最宽行避免命中绿色链接）。
- 到达 地下鬼岛(1,137)：中央提示框「鬼水将轮换流淌过此处，每次将停留
  15秒，请在对应鬼水经过时，点击鬼水汲取之！注意！现在X方鬼水过来了！」
  （鬼水按 东方→南方→西方→北方 轮换，每次停留 15s，离开后约 10s
  下一方到达；只有追踪状态里未集满的 东方鬼水/南方鬼水 才需要汲取）。
- 鬼水经过时 NPC 浮名「X方鬼水」（黄字，窗口左缘 y≈425~448，压在角色
  名上方）出现：点名字标签 → 对话「X方鬼水已经凝聚而成，携带着大量
  鬼岛的冰寒之气，请将其吸入方寸水壶之中！」两选项（汲取X方鬼水。/
  哇好冷的水，我害怕！）→ 点「汲取X方鬼水。」→ 中央提示「已成功汲取
  1份X方鬼水了！」，追踪状态计数 +1。**必须在 15s 停留窗口内完成点击**
  （超时提示「距离太远了，你们无法对话。」）。一次经过只能汲取 1 份
  （成功提示替换到达提示，等下一轮经过）。
- 需要的全部集满（东方 2 份、南方 1 份）→ 奖励飘字（15 点积分、3 点
  名望）+ 无选项对话「方寸水壶似乎终于装满了，咻的一声破空而去。」
  （不需要特殊处理）→ 任务完成从追踪面板消失（follow 判定完成）。

实现要点：
- 追踪签名（标题 + 首行「前往地下鬼岛处，汲取东方鬼」）在收集期不变
  （计数在第 3/4 行）→ follow 内层等待循环不会因计数变化跳出重触
  track_task；状态机在 extras 通道全程接管收集。
- 高性能模式下对话区 OCR 被标准对话框模板门控（无对话框跳过），中央
  提示框不是标准对话框 → 本模块自行从共享帧 OCR 提示框条带
  MD_TOAST_REGION（像素差分预过滤 + 限频，复用 _seal_frame 共享帧）。
- 汲取成功/到达提示都在提示框区域；NPC 浮名标签在左缘（追踪区 OCR
  也覆盖，但 TrackGate 限频/像素门可能滞后，点击前自行 OCR 定位，
  失败回退实测标定固定点 (55,436)）。
- 触发词「地下鬼岛」「东方鬼水」「南方鬼水」：领取后第一阶段「兰若寺
  大师姐正在请求少侠帮助」不触发（由引擎默认绿字点击 + 对话表处理）。

import 期零副作用；不 import tasks/*。
"""
import re
import time

import numpy as np

from ..core.app_utils import log, human_click
from ..device import map as game_map
from ..device import task_tracker
from ..device.dialog_common import (_click_dialog_text,
                                     _click_green_option_once,
                                     _dialog_box_items,
                                     _dialog_text_present)
from .mingwang_common import (_seal_dialog_blocking, _seal_frame, _seal_pos,
                              _seal_sig)

# 追踪触发词：地下鬼岛汲取鬼水阶段文案。领取后第一阶段「兰若寺大师姐正在
# 请求少侠帮助」不含这些词（由引擎默认绿字点击 + DIALOG_OPTION_MAP /
# DIALOG_SKIP_TEXTS 处理）；多短词 OR 兜底 OCR 拆行/漏字。
MD_TASK_KEYWORDS = ("地下鬼岛", "东方鬼水", "南方鬼水")
MD_TARGET_MAP = "地下鬼岛"
# 任务固定需求（追踪状态行「当前状态：东方鬼水0/2份，南方鬼水0/1份。」；
# 状态行 OCR 失败时按此兜底判定是否还需要汲取该方鬼水，西方/北方不需要）。
MD_DEFAULT_TARGETS = {"东方": 2, "南方": 1}
MD_ABSENT_RESET = 5           # 触发词连续缺失轮询数 → 复位（同织云/永镇）
# 中央提示框（实测 2026-12-30：到达提示三行 (537,411)-(840,466) 含
# 「现在X方鬼水过来了！」；成功提示 (537,431)-(722,453)；离开提示同为
# 两行框；四周留 ≥10px 余量）。
MD_TOAST_REGION = (525, 400, 860, 480)
MD_TOAST_DIFF = 2.0           # 提示框条带像素差分预过滤阈值（均值，0-255；
                              # 背景海草/水波微动画低于该值，提示框出现=整框变暗）
MD_TOAST_MAX_SKIP = 2.0       # 条带像素未变时强制重识别间隔（秒；<15s 窗口）
# NPC 浮名「X方鬼水」条带：实测黄字 y≈425~448（x 0~108），角色名在
# y446~472（不裁入）；区域 OCR 定位失败回退实测标定固定点。
MD_LABEL_REGION = (0, 415, 140, 455)
MD_LABEL_FALLBACK = (55, 436)  # 2026-12-30 实机点此打开「东方鬼水」对话
MD_LABEL_CLICK_INTERVAL = 1.5  # 点名字标签防抖（秒；点击被吞时重试）
MD_OPTION_CLICK_INTERVAL = 1.5  # 点汲取选项防抖（秒）
MD_OPTION_MAX_CLICKS = 3       # 同一鬼水对话最多点击次数（水离开后提示距离太远）
MD_REPLAY_CLICK_INTERVAL = 1.0  # 重放对话白字行推进防抖（秒）
MD_ARRIVE_RE = re.compile(r"现在\s*(东方|南方|西方|北方)\s*鬼水过来了")
MD_SUCCESS_RE = re.compile(
    r"已成功汲取\s*\d*\s*份?\s*(东方|南方|西方|北方)鬼水")
MD_STATUS_RE = re.compile(
    r"(东方|南方|西方|北方)鬼水\s*(\d+)\s*[/／]\s*(\d+)")
MD_WATER_RE = re.compile(r"(东方|南方|西方|北方)鬼水")
MD_WATER_DIALOG_MARKER = "已经凝聚而成"
# 重放对话（点追踪绿字「地下鬼岛」后弹出）：正文含绿色链接，只点不含
# 链接的白字行「这方寸水壶便有用了。」（实测 OCR (436,399)-(579,419)）。
MD_REPLAY_MARKER = "请少侠前往地下鬼岛"
MD_REPLAY_CLICK_TEXT = "方寸水壶"

# 状态机：0=等寻路进入地下鬼岛（绿字链接由 green_picker 精确点击）；
# 1=已到地下鬼岛，等鬼水轮换经过并汲取（按追踪状态计数判断是否需要）；
# 2=所需鬼水已全部集满（不再点击，等 follow 判定任务从追踪面板消失）。
_md_phase = 0
_md_missing = 0               # 触发词连续缺失轮询数
_md_status = None             # 最近一次解析的追踪状态 {方位: (已有, 需要)}
_md_label_click_at = 0.0      # 上次点 NPC 名字标签时间（防抖）
_md_option_click_at = 0.0     # 上次点汲取/拒绝选项时间（防抖）
_md_option_clicks = 0         # 当前鬼水对话累计点击次数
_md_replay_click_at = 0.0     # 上次点重放对话白字行时间（防抖）
_md_last_toast = ""           # 上次提示框文案（变更日志去重）
_md_toast_crop = None         # 提示框条带像素缓存（差分预过滤）
_md_toast_cache = []          # 提示框条带 OCR 结果缓存
_md_toast_at = 0.0            # 上次提示框条带 OCR 时间


def _reset_mingdeng_state():
    """不灭明灯状态机复位（新任务领取成功/跨任务防残留）。"""
    global _md_phase, _md_missing, _md_status, _md_label_click_at, \
        _md_option_click_at, _md_option_clicks, _md_replay_click_at, \
        _md_last_toast, _md_toast_crop, _md_toast_cache, _md_toast_at
    _md_phase = 0
    _md_missing = 0
    _md_status = None
    _md_label_click_at = 0.0
    _md_option_click_at = 0.0
    _md_option_clicks = 0
    _md_replay_click_at = 0.0
    _md_last_toast = ""
    _md_toast_crop = None
    _md_toast_cache = []
    _md_toast_at = 0.0


def _md_trigger(sig):
    """追踪面板文案是否触发不灭明灯汲取鬼水流程。"""
    return any(kw in sig for kw in MD_TASK_KEYWORDS)


def _md_stall_veto(sig):
    """站定看门狗豁免：已到地下鬼岛收集期，站定等鬼水经过属正常等待。"""
    return _md_phase >= 1 and _md_trigger(sig)


def _md_parse_status(items):
    """从追踪面板 OCR 行解析状态计数 {方位: (已有, 需要)}；无则 None。

    只取追踪面板区（x<PANEL_MAX_X）y 220~345 的内容行（实测状态两行
    y285~322；不含 NPC 浮名标签 y≈425 与对话框行）。
    """
    txt = "".join(t for t, r, s in items
                  if s >= 0.5 and r[0] < task_tracker.PANEL_MAX_X
                  and 220 <= r[1] <= 345)
    st = {}
    for m in MD_STATUS_RE.finditer(txt):
        st[m.group(1)] = (int(m.group(2)), int(m.group(3)))
    return st or None


def _md_need_left(status, water):
    """该方鬼水是否还需要汲取（需要份数 - 已汲份数 > 0）。

    状态解析失败/缺该方位条目时按任务固定需求兜底（东方 2 / 南方 1；
    西方/北方 0 = 不点）。
    """
    if status and water in status:
        got, total = status[water]
        return max(0, total - got)
    return MD_DEFAULT_TARGETS.get(water, 0)


def _md_all_done(status):
    """追踪状态是否显示所需鬼水已全部集满（默认需求方位均在且达标）。"""
    if not status:
        return False
    for got, total in status.values():
        if total - got > 0:
            return False
    return all(k in status for k in MD_DEFAULT_TARGETS)


def _md_link_point(items):
    """追踪面板绿字「地下鬼岛」链接的点击点；未检出返回 None。

    OCR 文本内按字符比例定位（中文等宽，误差 <1 字宽）：实测行
    「前往地下鬼岛处，汲取东方鬼」框 (23,252,220,271)（13 字），4 字
    链接中心 x≈83（实测绿像素段 x54~113 中心 83.5；实机点 (84,262)
    成功触发自动寻路）。
    """
    for txt, rect, score in items:
        if score < 0.55 or rect[0] >= task_tracker.PANEL_MAX_X:
            continue
        if rect[1] < 220 or rect[1] > 350 or "地下鬼岛" not in txt:
            continue
        idx = txt.find("地下鬼岛")
        n = max(1, len(txt))
        frac = (idx + 2.0) / n
        x = rect[0] + (rect[2] - rect[0]) * frac
        return int(x), (rect[1] + rect[3]) // 2
    return None


def _mingdeng_green_picker(items, img_np):
    """track_task green_picker：不灭明灯只点「地下鬼岛」绿字链接。

    触发词在但链接定位失败 → PICK_FAIL 等待重试（行级兜底可能点到
    「东方鬼水」「南方鬼水」等不可点击的绿字说明）；全部集满（phase 2）
    同样拒绝。非本任务阶段返回 None 回退引擎行级选择（「兰若寺大师姐」
    链接由引擎默认处理）。
    """
    if not _md_trigger(_seal_sig(items)):
        return None
    if _md_phase == 2:
        return task_tracker.PICK_FAIL
    pt = _md_link_point(items)
    if pt is None:
        return task_tracker.PICK_FAIL
    return pt


def _md_toast_items(win, items):
    """提示框条带 OCR（共享帧 + 像素差分预过滤 + 限频，返回 items 列表）。

    高性能模式下 follow 的对话区 OCR 被标准对话框模板门控，中央提示框
    （非标准对话框，模板分 ~0.64）读不到 → 本模块自行识别。条带像素与
    上次一致（提示框静止/无提示）直接复用上次结果；否则区域 OCR
    （实测有字 ~180ms、空 ~20ms）并刷新缓存，最长 MD_TOAST_MAX_SKIP
    秒强制重识别一次（<15s 停留窗口）。
    """
    global _md_toast_crop, _md_toast_cache, _md_toast_at
    rgb, _bgr = _seal_frame(win, items)
    if rgb is None:
        return []
    l, t, r, b = MD_TOAST_REGION
    crop = rgb[t:b, l:r]
    now = time.time()
    if _md_toast_crop is not None and _md_toast_crop.shape == crop.shape \
            and now - _md_toast_at < MD_TOAST_MAX_SKIP:
        diff = np.abs(crop.astype(np.int16)
                      - _md_toast_crop.astype(np.int16)).mean()
        if diff <= MD_TOAST_DIFF:
            return _md_toast_cache
    got, _ = game_map.ocr_region(rgb, MD_TOAST_REGION)
    _md_toast_crop = crop.copy()
    _md_toast_cache = got
    _md_toast_at = now
    return got


def _md_label_point(win, items):
    """NPC 浮名「X方鬼水」的点击点（区域 OCR 定位，失败回退标定固定点）。"""
    rgb, _bgr = _seal_frame(win, items)
    if rgb is not None:
        got, _ = game_map.ocr_region(rgb, MD_LABEL_REGION)
        for txt, rect, score in got:
            if score >= 0.5 and "鬼水" in txt:
                return (int((rect[0] + rect[2]) // 2),
                        int((rect[1] + rect[3]) // 2))
    return MD_LABEL_FALLBACK


def _handle_md_replay_dialog(win, items, img_np, now):
    """重放对话「请少侠前往地下鬼岛处…」：只点白字行「方寸水壶」推进。

    该对话正文内嵌绿色链接（实测绿字「地下鬼岛处」「2份东方鬼水」
    「1份南方鬼水」），最宽行中心可能命中绿色链接（diyu 2026-12-30
    同类教训）；白字行「这方寸水壶便有用了。」无链接（OCR 框
    (436,399)-(579,419)），点其中「方寸水壶」子串中心即可关闭对话。
    返回是否已处理（点击或等待）；非该对话返回 False。
    """
    global _md_replay_click_at
    box = _dialog_box_items(items)
    if not box or not _dialog_text_present(box, MD_REPLAY_MARKER):
        return False
    if now - _md_replay_click_at < MD_REPLAY_CLICK_INTERVAL:
        return True
    cands = [it for it in box if MD_REPLAY_CLICK_TEXT in it[0]]
    if not cands:
        return True  # 白字行未读出：等下一轮（不点最宽行防命中绿色链接）
    txt, rect, _score = min(cands, key=lambda it: len(it[0]))
    idx = txt.find(MD_REPLAY_CLICK_TEXT)
    n = max(1, len(txt))
    x = rect[0] + int((rect[2] - rect[0])
                      * (idx + len(MD_REPLAY_CLICK_TEXT) / 2.0) / n)
    y = (rect[1] + rect[3]) // 2
    _md_replay_click_at = now
    _click_dialog_text(win, (x, y), prefix="名望")
    log(f"[名望] 不灭明灯：已点击回放对话白字行「{txt}」 @({x},{y})", "SYS")
    return True


def _handle_md_water_dialog(win, items, img_np, now):
    """鬼水对话「X方鬼水已经凝聚而成…」：需要则汲取，不需要则拒绝关闭。

    选项「汲取X方鬼水。」/「哇好冷的水，我害怕！」都是整行绿字，
    用共享 _click_green_option_once 点击（需要对话框区域实像素）。
    方位从未需要的鬼水（西方/北方或已集满）点「哇好冷的水」关闭；
    对话在场但方位未读出时只等待下一轮（不盲点）。返回是否已处理。
    """
    global _md_option_click_at, _md_option_clicks
    box = _dialog_box_items(items)
    if not box:
        _md_option_clicks = 0
        return False
    txt = "".join(t for t, r, s in box)
    if MD_WATER_DIALOG_MARKER not in txt \
            and not _dialog_text_present(box, MD_WATER_DIALOG_MARKER) \
            and not ("汲取" in txt and "鬼水" in txt and "我害怕" in txt):
        _md_option_clicks = 0
        return False
    if now - _md_option_click_at < MD_OPTION_CLICK_INTERVAL \
            or _md_option_clicks >= MD_OPTION_MAX_CLICKS:
        return True
    m = MD_WATER_RE.search(txt)
    water = m.group(1) if m else None
    if water is None:
        return True  # 对话在场但方位未读出：等下一轮
    if _md_need_left(_md_status, water) > 0:
        if _click_green_option_once(win, items, img_np,
                                    f"汲取{water}鬼水", prefix="名望"):
            _md_option_click_at = now
            _md_option_clicks += 1
            log(f"[名望] 不灭明灯：已点击「汲取{water}鬼水」", "SYS")
        return True
    if _click_green_option_once(win, items, img_np, "哇好冷的水",
                                prefix="名望"):
        _md_option_click_at = now
        _md_option_clicks += 1
        log(f"[名望] 不灭明灯：{water}鬼水非所需，已点「哇好冷的水，我害怕！」",
            "INFO")
    return True


def _handle_mingdeng(win, items, img_np):
    """不灭明灯执行状态机（follow extras 通道，每轮询一次）。

    触发：追踪面板文案含「地下鬼岛」「东方鬼水」「南方鬼水」（领取后
    「兰若寺大师姐正在请求少侠帮助」阶段不触发，由引擎默认绿字点击 +
    DIALOG_OPTION_MAP / DIALOG_SKIP_TEXTS 处理）。流程：点绿字「地下
    鬼岛」自动寻路 → 到达地下鬼岛（地图位置门）进入收集期 → 提示框
    播报「现在X方鬼水过来了」且追踪状态显示该方位未集满 → 点 NPC 浮名
    标签 → 对话点「汲取X方鬼水。」→ 计数 +1；轮换到全部集满（或任务
    从追踪面板消失由 follow 判定完成）。不做战斗判定。
    返回是否已处理（点击链接外：点鬼水标签/对话选项/推进对话/回放对话）。
    """
    global _md_missing, _md_phase, _md_status, _md_label_click_at, \
        _md_last_toast
    if not _md_trigger(_seal_sig(items)):
        _md_missing += 1
        if _md_missing >= MD_ABSENT_RESET:
            _reset_mingdeng_state()
        return False
    _md_missing = 0
    now = time.time()
    st = _md_parse_status(items)
    if st is not None:
        _md_status = st
        if _md_phase == 1 and _md_all_done(st):
            _md_phase = 2
            log("[名望] 不灭明灯：所需鬼水已全部集满，等待任务完成", "SYS")
    if _handle_md_water_dialog(win, items, img_np, now):
        return True
    if _handle_md_replay_dialog(win, items, img_np, now):
        return True
    blocking, no_option = _seal_dialog_blocking(win, items, img_np)
    if blocking:
        return no_option
    if _md_phase == 0:
        pos = _seal_pos(win, items)
        if pos is None or pos[0].strip() != MD_TARGET_MAP:
            return False
        _md_phase = 1
        log("[名望] 不灭明灯：已到达地下鬼岛，等待鬼水轮换经过", "SYS")
    if _md_phase == 2:
        return False
    toast = "".join(t for t, r, s in _md_toast_items(win, items)
                    if s >= 0.5)
    if toast != _md_last_toast:
        _md_last_toast = toast
        ms = MD_SUCCESS_RE.search(toast)
        if ms:
            log(f"[名望] 不灭明灯：已成功汲取{ms.group(1)}鬼水", "SYS")
    m = MD_ARRIVE_RE.search(toast)
    if not m:
        return False
    water = m.group(1)
    if _md_need_left(_md_status, water) <= 0:
        return False
    if now - _md_label_click_at < MD_LABEL_CLICK_INTERVAL:
        return False
    pt = _md_label_point(win, items)
    _md_label_click_at = now
    human_click(win, pt[0], pt[1])
    log(f"[名望] 不灭明灯：{water}鬼水经过，已点击鬼水 @{pt} 准备汲取", "SYS")
    return True
