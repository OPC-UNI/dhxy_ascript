"""对话框处理共享组件：跨任务模式（玄枢轶闻/五环/客栈/修罗）共用的
对话框检测、选项点击与文案常量。

从 xuanshu.py 抽出以便各任务模块解耦（kezhan 等不再依赖 xuanshu 的
流程级代码）；日志带 prefix 参数（各模块传自己的任务名）。

注意：不要在本模块 import xuanshu 或任何任务模块——battle.py 等
会在运行时反向导入本模块的函数（懒导入），循环依赖只允许在运行时。
"""
import time
from collections import Counter
from functools import lru_cache
import difflib

from ..core.app_utils import log, human_click, move_away, norm_text
from ..core import app_utils  # 高性能模式共享设施（选项坐标缓存记录）
from . import task_tracker  # 面板左区边界与绿色文字判定
from . import bag  # 物品栏开关（close_scene_panels 用）
from . import map as game_map  # 地图开关（close_scene_panels 用）


# ---- 共享对话框常量 ----
# 每日次数已满文案（玄枢轶闻/客栈同款）
DAILY_LIMIT_TEXT = "少侠已经完成5次任务，请明天再来吧"
DAILY_LIMIT_INFO = "今日任务次数已满（请明天再来）"
# 战斗失败/平局对话框文案（出现任一则重新点击任务追踪绿字推进）
DIALOG_LOSE_TEXTS = ["你输了", "平局"]
# 跳过对话的点击次数与屏幕中间位置
DIALOG_SKIP_CLICKS = 4               # 跳过对话的点击次数上限
SCREEN_CENTER_POS = (689, 415)       # 屏幕中间（游戏窗口中心，点击推进对话）
# 序号点击同文案防抖间隔（秒）：点击落空（对话框未推进）时下一轮询
# 会再次命中同一问题文案，防抖避免每秒一次的连点刷屏（玄枢轶闻
# 「太阳的别称」2026-11-07 实测连点 47 次不推进）；点击生效时问题
# 文案随之消失/变化，防抖不影响正常推进，同题重问（下一轮任务）
# 间隔远超该窗口不受影响
INDEX_CLICK_DEBOUNCE = 3.0
_INDEX_LAST_CLICK = {}    # (prefix, dtxt, idx) -> 上次点击时间戳
_INDEX_LAST_WARN = {}     # (prefix, dtxt, idx) -> 上次未检出告警时间戳（限频用）

# ---- 对话框选项点击后的 UI 避让窗口（2026-12-23 300环实机）----
# 点完选项可能 1~3s 后才进战斗/小游戏/切场景（300环「我来助你平静。」
# 点完 2s 后环数刷新投递 Alt+Q 恰逢进战斗——热键落在进战斗过渡帧很危险）。
# 窗口内禁止后台链（300环环数刷新）投递 Alt+Q 打开任务栏；开战类选项
# 给更长窗口，覆盖战斗线程确认开战前的过渡期。
OPTION_CLICK_UI_GRACE = 6.0
BATTLE_OPTION_CLICK_UI_GRACE = 20.0
BATTLE_OPTION_CLICK_NEEDLES = ("我来助你平静", "助你平静")
_LAST_OPTION_CLICK = {"at": 0.0, "text": "", "grace": OPTION_CLICK_UI_GRACE}


def mark_option_clicked(text):
    """记录一次对话框选项点击（供任务栏/热键类操作避让过渡期）。"""
    t = (text or "").strip()
    grace = (BATTLE_OPTION_CLICK_UI_GRACE
             if any(n in t for n in BATTLE_OPTION_CLICK_NEEDLES)
             else OPTION_CLICK_UI_GRACE)
    _LAST_OPTION_CLICK.update(at=time.time(), text=t, grace=grace)


def option_click_grace_left(now=None):
    """对话框选项点击后的 UI 避让窗口剩余秒数（>0 = 仍在过渡期）。"""
    d = _LAST_OPTION_CLICK
    if not d["at"]:
        return 0.0
    left = d["at"] + d["grace"] - (time.time() if now is None else now)
    return left if left > 0 else 0.0


def last_option_click_text():
    """最近一次点击的对话框选项文案（诊断/日志用）。"""
    return _LAST_OPTION_CLICK["text"]


def green_option_center(img_np, rect, opt_len, line_len, target_center=None):
    """选项点击中心：全行绿字中心；OCR 行合并了相邻文字时（line_len
    明显长于选项长度）按字符比例取选项自身中心。

    实测「玄枢轶闻我想领取通用玄宝」合并成一行，全行绿字中心 520
    偏离选项自身中心 470 点不中，且毒化高性能缓存（客栈/五环/修罗/
    玄枢轶闻共用的统一修正）。opt_len/line_len 建议传规范化后长度。

    target_center：目标选项在合并行文本中的中心偏移（字符数）；None
    按目标为首个选项处理（与旧行为一致）。目标不是首个选项时（如
    「了解任务详情接取客栈任务」中取后者），旧实现仍取行左段会点到
    相邻选项——按 target_center 在行内的比例取段才是目标本身。
    纵向合并（两选项堆叠成高框）：<30 字选项绝不换行（用户规则
    2026-10-27），高框必为多选项堆叠，目标行 = 其在合并文本中的序位；
    ≥30 字长选项可能折行，维持取上部选项中心的旧行为。
    """
    cx, cy = task_tracker.green_text_center(img_np, rect, prefer_underline=False)
    # opt_len 为 0（无目标文案）时不得走比例换算：pos_frac=0 会把点击点
    # 算到 OCR 框左缘 rect[0]（高框还落到顶缘），必须保留绿字中心
    if opt_len > 0 and line_len > opt_len + 2:
        center = opt_len / 2 if target_center is None else target_center
        pos_frac = min(center / line_len, 1.0)
        cx = rect[0] + int((rect[2] - rect[0]) * pos_frac)
        if rect[3] - rect[1] > 30:
            if opt_len < 30:
                cy = rect[1] + int((rect[3] - rect[1]) * pos_frac)
            else:
                cy = rect[1] + int((rect[3] - rect[1])
                                   * min(opt_len / line_len, 1.0) / 2)
    return cx, cy


def _option_target_center(txt, text):
    """目标选项在 OCR 行文本中的中心偏移（字符数），供 green_option_center
    按比例取段：精确命中用子串位置；模糊命中（漏字/误读）用最长公共
    块定位。"""
    idx = txt.find(text)
    if idx >= 0:
        return idx + len(text) / 2
    m = difflib.SequenceMatcher(None, txt, text).find_longest_match(
        0, len(txt), 0, len(text))
    return m.a + m.size / 2


def _click_green_option_once(win, items, img_np, text, prefix=""):
    """单帧检测并点击指定文案的绿色选项；点击成功返回 True。

    限定对话框区域（x≥PANEL_MAX_X）：任务追踪面板的绿字链接可能包含
    相同文案（如链接「去找小胖丫帮旺小乔试试服装」含「试试」），
    面板行 y 序在前会被先遍历到，不限区域会误点面板链接。
    prefix：日志前缀（如「客栈」「玄枢轶闻」）。
    """
    tag = f"[{prefix}] " if prefix else ""
    exact = []
    fuzzy = []
    for txt, rect, score in items:
        if score < 0.55 or rect[0] < task_tracker.PANEL_MAX_X \
                or not task_tracker.is_green_text(img_np, rect):
            continue
        if text in txt:
            exact.append((txt, rect, _option_target_center(txt, text)))
        elif _fuzzy_contains(txt, text, threshold=0.8):
            # 行模糊匹配兜底：选项 OCR 常漏字/误读（实测「指明伤口一事」
            # 读成「指明伤口一」、「指明绳结之事」读成「指明沉船」，精确
            # 匹配全漏；同屏选项行序随机，只能按文本定位）。阈值 0.8
            # 容忍 6 字选项漏 1~2 字，与相邻选项互串比 ≤0.5 不会误配
            fuzzy.append((txt, rect, _option_target_center(txt, text)))
    tgt = (exact or fuzzy)
    if not tgt:
        # 长选项被区域 OCR 拆成同行多框的兜底（实测 2026-10-27「玄闻辨真
        # （玄枢轶闻）」拆成「玄闻辨真」+「(玄枢轶闻)」两框，单框精确/
        # 模糊均不命中，对话框永久不推进）：同行绿框（y 中心差 ≤10px、
        # 相邻水平间隙 ≤30px）按 x 序拼接后匹配；命中按字符比例定位
        # 选项中心（复用 green_option_center 的合并行定位逻辑）。
        # <30 字选项不换行（用户规则），同 y 行拼接不会跨选项误拼。
        rows_by_y = {}
        for txt, rect, score in items:
            if score < 0.55 or rect[0] < task_tracker.PANEL_MAX_X \
                    or not task_tracker.is_green_text(img_np, rect):
                continue
            cy = (rect[1] + rect[3]) / 2
            key = next((k for k in rows_by_y if abs(k - cy) <= 10), None)
            if key is None:
                key = cy
                rows_by_y[key] = []
            rows_by_y[key].append((txt, rect))
        for rows in rows_by_y.values():
            if len(rows) < 2:
                continue
            rows.sort(key=lambda r: r[1][0])
            merged = []
            for txt, rect in rows:
                if merged and rect[0] - merged[-1][1][2] > 30:
                    break  # 间隙过大：后续框属另一选项，不再拼接
                merged.append((txt, rect))
            if len(merged) < 2:
                continue
            joined = "".join(t for t, _ in merged)
            if text not in joined and not _fuzzy_contains(joined, text, threshold=0.8):
                continue
            l = min(r[0] for _, r in merged)
            t = min(r[1] for _, r in merged)
            r = max(r[2] for _, r in merged)
            b = max(r[3] for _, r in merged)
            rect = [l, t, r, b]
            center = _option_target_center(joined, text)
            cx, cy = green_option_center(img_np, rect, len(text), len(joined), center)
            human_click(win, cx, cy)
            mark_option_clicked(joined)
            app_utils.fixed_pos_set(f"option_{text}", win, cx, cy)
            log(f"{tag}已点击对话框绿色选项「{joined}」@({cx},{cy})（同行拆框拼接）", "SYS")
            move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
            return True
        return False
    txt, rect, center = tgt[0]
    cx, cy = green_option_center(img_np, rect, len(text), len(txt), center)
    human_click(win, cx, cy)
    mark_option_clicked(txt)
    # 高性能：记录选项固定位置（按文案做键，各任务模块共用；
    # 位置漂移时由本路径自然刷新）。键为选项文案，互为子串的
    # 不同选项会共用一键互相覆写（实测「玄枢轶闻」与「玄闻辨真
    # （玄枢轶闻）」2026-10-25 领取必现点偏）——新增选项文案须
    # 避免与其他选项构成子串关系，或用完整文案
    app_utils.fixed_pos_set(f"option_{text}", win, cx, cy)
    log(f"{tag}已点击对话框绿色选项「{txt}」@({cx},{cy})", "SYS")
    move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
    return True


# 领取/交付链路绝不点击的选项行：「放弃本次玄枢轶闻任务」与「领取玄枢
# 轶闻」「玄枢轶闻」互为子串——搜「领取玄枢轶闻」时 0.8 模糊匹配会命中
# 「玄枢轶闻」（ratio 恰 0.8）和含「玄枢轶闻」的放弃行；搜「玄枢轶闻」
# 时子串直配也会命中放弃行（2026-11-10 日志实测 3 次误点放弃选项）。
# 放弃选项被打中可能丢掉已领取任务（哪怕还要二次确认），从候选行
# 直接剔除、任何路径都不点；代价仅是目标为放弃选项时本轮不推进。
# 「只是一个梦」：天下无贼入口对话的诱饵选项「天下无贼，只是一个梦。」
# 与入口选项「天下无贼」（2026-12-09 渔村村长实机）互为子串——子串
# 直配会同时命中诱饵行，误点只走一段剧情、不进任务，白跑一轮。
DIALOG_OPTION_EXCLUDE = ("放弃", "只是一个梦")


def click_green_option_safe(win, items, img_np, text, prefix=""):
    """过滤危险兄弟选项后点击指定绿字（共享安全实现）。

    见 DIALOG_OPTION_EXCLUDE：放弃类选项不参与任何候选。
    """
    items = [it for it in items
             if not any(x in it[0] for x in DIALOG_OPTION_EXCLUDE)]
    return _click_green_option_once(win, items, img_np, text, prefix)


def _option_present(items, text):
    """选项行是否可见（以 text 开头的行，限定对话框区域）。"""
    return any(t.startswith(text) and s >= 0.55
               and r[0] >= task_tracker.PANEL_MAX_X
               for t, r, s in items)


def _dialog_option_visible_now(win, text):
    """单帧复检：对话框边框模板在场且选项行可见。

    缓存坐标点击的最后一道门：只有真的开着对话框，缓存坐标才是选项；
    没有对话框时同一点击落在游戏世界。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
        return False
    items, _ = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
    return _option_present(items, text)


def _wait_option_visible(win, text, abort_text, timeout=4.0):
    """等对话框渲染出选项行（以 text 开头）；期间出现 abort_text 返回 False。

    同帧必须命中对话框边框模板（dialog_frame_score）：世界画面里的同文案
    文字（NPC 头顶浮标、任务变化浮字）在对话框区 OCR 里同样以该文案开头，
    只看文字会把「对话框没开」判成「选项已出现」，随后的缓存坐标点击就
    落到游戏世界（2026-11-13 实机：人物被带走 26 格、领取失败）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
            time.sleep(0.5)  # 无标准对话框：画面文字不算选项，继续等
            continue
        items, _ = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        if abort_text and _dialog_text_present(items, abort_text):
            return False
        if _option_present(items, text):
            return True
        time.sleep(0.5)
    return False


def _option_gone(win, text, timeout=3.0):
    """点击后选项行是否消失（对话框已推进）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        items, _ = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        if not _option_present(items, text):
            return True
        time.sleep(0.5)
    return False


def click_dialog_green_option(win, text, timeout=10.0, abort_text=None,
                              prefix=""):
    """等待对话框出现，点击其中指定文案的绿色选项。

    等待期间若出现 abort_text 文案（如每日次数已满）则提前中止。
    高性能：选项坐标已缓存 → 先等选项渲染出现（点前确认）→ 按缓存
    坐标点击 → 点后确认选项消失（推进）；任一步不满足则清缓存回退
    OCR 识别路径（缓存中心被合并行毒化的实测教训；点后单端校验会把
    「点击已生效、对话框快速推进」误判为未生效）。返回 (是否成功, 描述)。
    """
    tag = f"[{prefix}] " if prefix else ""
    if app_utils.high_perf_on():
        pos = app_utils.fixed_pos_get(f"option_{text}", win)
        if pos is not None:
            if _wait_option_visible(win, text, abort_text):
                time.sleep(0.3)  # 渲染稳定
                # 点击前复检（同帧对话框模板 + 选项行）：渲染等待期间对话框
                # 关闭时，缓存坐标会落到游戏世界把人物带走（2026-11-13 实机）
                if not _dialog_option_visible_now(win, text):
                    app_utils.fixed_pos_clear(f"option_{text}")
                    log(f"{tag}[高性能] 点击前复检对话框/选项已消失"
                        f"（对话框关闭或状态已变），清缓存回退识别", "WARN")
                else:
                    human_click(win, pos[0], pos[1])
                    mark_option_clicked(text)
                    log(f"{tag}[高性能] 已按缓存坐标点击「{text}」 ({pos[0]}, {pos[1]})", "SYS")
                    if _option_gone(win, text):
                        return True, f"已按缓存坐标点击对话框绿色选项「{text}」"
                    app_utils.fixed_pos_clear(f"option_{text}")
                    log(f"{tag}[高性能] 缓存坐标点击「{text}」未生效，清缓存回退识别", "WARN")
            else:
                app_utils.fixed_pos_clear(f"option_{text}")
                log(f"{tag}[高性能] 点击前选项「{text}」未出现"
                    f"（对话框未开或状态已变），清缓存回退识别", "WARN")
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(1.0)
            continue
        items, img_np = game_map.ocr_regions(img, (task_tracker.DIALOG_REGION,))
        if abort_text and _dialog_text_present(items, abort_text):
            return False, f"检测到「{abort_text}」"
        if click_green_option_safe(win, items, img_np, text, prefix):
            return True, f"已点击对话框绿色选项「{text}」"
        time.sleep(0.5)
    return False, f"未找到对话框绿色选项「{text}」"


def _green_option_rows(img_np, qrect, y_max_offset=100, max_row_height=22):
    """定位问题行下方的绿色选项行，返回每行 (cx, cy) 列表（像素级）。

    扫描条带取问题行 x 范围（±10px）与问题行下方 y_max_offset：
    选项为绿色文字+下划线，逐行聚合绿色像素列，间隔 ≤3px 的连续
    行合并为一行；过滤过矮（噪点/下划线，<8px）与过高（相邻选项
    行合并，>max_row_height）的行、绿色像素过少（<10 个）的行。
    行 x 中心取该行绿色像素列的中位数（抗条带边缘杂散绿点）。
    条带异常或行数不足时由调用方不点击，等下一轮询重试。
    """
    import numpy as np
    if img_np is None:
        return None
    l = max(0, qrect[0] - 10)
    r = min(img_np.shape[1], qrect[2] + 10)
    t = qrect[3]
    b = min(img_np.shape[0], t + y_max_offset)
    if r <= l or b <= t:
        return None
    region = img_np[t:b, l:r].astype(int)
    mask = task_tracker.green_mask(region, task_tracker.GREEN_BRIGHT_MIN)
    runs = []  # (y0, y1, 行内绿色像素列序号列表)
    for yy in range(mask.shape[0]):
        cols = np.where(mask[yy])[0]
        if cols.size == 0:
            continue
        if runs and yy - runs[-1][1] <= 3:
            runs[-1] = (runs[-1][0], yy, runs[-1][2] + cols.tolist())
        else:
            runs.append((yy, yy, cols.tolist()))
    rows = []
    for y0, y1, xs in runs:
        h = y1 - y0 + 1
        if h < 8 or h > max_row_height or len(xs) < 10:
            continue
        rows.append((l + int(np.median(xs)), t + (y0 + y1) // 2))
    return rows


def _click_dialog_option_by_index(win, items, img_np, dtxt, idx, prefix=""):
    """按序号点击问题下方的绿色选项行（选项无法 OCR 识别时使用）。

    定位问题文案所在行，在问题行下方条带内按绿色像素定位选项行，
    点击第 idx 行的绿色像素中心。旧实现按问题行左缘固定偏移点击：
    选项文字与问题行左缘的缩进不一致时会点空——「太阳的别称」
    选项行 x=439 起、固定偏移点落在 x=438，2026-11-07 实测连点
    47 次不推进（11-02 同日复现 6 连点，10-31 单点侥幸命中）。
    检测不到足够的选项行时不点击（避免盲点）。
    同文案点击防抖 INDEX_CLICK_DEBOUNCE 秒：点击生效问题文案随即
    变化，防抖只拦落空后的连点；OCR 路径（文案点击）不受防抖影响，
    落空等待期内 OCR 仍有机会读到选项推进对话。
    """
    tag = f"[{prefix}] " if prefix else ""
    qrect = None
    for txt, rect, _ in items:
        if _fuzzy_contains(txt, dtxt):
            qrect = rect
            break
    if qrect is None:
        return False
    key = (prefix, dtxt, idx)
    now = time.time()
    if now - _INDEX_LAST_CLICK.get(key, 0.0) < INDEX_CLICK_DEBOUNCE:
        return False  # 上一击未推进（问题文案仍在）：不连点，等 OCR 路径
    rows = _green_option_rows(img_np, qrect)
    if not rows or len(rows) < idx:
        if now - _INDEX_LAST_WARN.get(key, 0.0) >= 10.0:
            _INDEX_LAST_WARN[key] = now
            log(f"{tag}问题「{dtxt}」下方仅检测到 {len(rows or [])} 行绿色选项"
                f"（需第 {idx} 行），不点击", "WARN")
        return False
    cx, cy = rows[idx - 1]
    _INDEX_LAST_CLICK[key] = now
    human_click(win, cx, cy)
    mark_option_clicked("")
    log(f"{tag}已按序号点击第 {idx} 项选项 @({cx},{cy})", "SYS")
    move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
    return True


_last_center_click_at = 0.0  # 最近一次点屏幕中间的时间（跨组件防双点）


def last_center_click_at():
    """最近一次「点屏幕中间」的时间戳。

    供其他组件（如五倍显形镜处理器）判断剧情兜底是否刚点过屏：同一次
    对话由两个组件各自点一次会把第二次点击打到世界画面（2026-11-11
    14:11 白龙马对话框一次即关，第二次点击让人物走动、任务按钮模板
    窗口空耗——当日 5/26 次模板未命中）。
    """
    return _last_center_click_at


def _click_screen_center(win, times=DIALOG_SKIP_CLICKS, prefix="", settle=0.3):
    """点击屏幕中间若干次（推进 NPC 对话）。

    固定次数点击——多屏对话无需枚举后续文案，命中首屏文案即连点推进
    （漏推进由下一轮询 OCR 自愈；逐次校验文案会卡住多屏对话，实测废弃）。
    连点 >1 次时首次点击前确认标准对话框在场，之后每次点击前复检模板，
    对话框已消失即停——对话页数少于连点次数时，多余点击落到游戏世界会
    取消自动寻路、人物停下不走（2026-11-11 用户实机，同 StoryDialogDismisser
    的寻路保护）。非标准对话框（模板不在场）保持旧的固定连点行为，
    单次点击不做复检（无多余点击，零开销）。
    settle：点击后的固定等待（秒）。快速翻页传 0——换页由 0.12s 轮询
    直接检测（性能规则：固定 sleep 等状态切换 → 轮询目标状态），
    每页省 0.3s。
    """
    global _last_center_click_at
    tag = f"[{prefix}] " if prefix else ""
    cx, cy = SCREEN_CENTER_POS
    tracked = False
    _last_center_click_at = time.time()
    if times > 1:
        img = win.capture(force_activate=False)
        tracked = img is not None \
            and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD
    clicked = 0
    for _ in range(times):
        human_click(win, cx, cy)
        clicked += 1
        if settle:
            time.sleep(settle)  # 对话推进间隔（漏推进由下一轮询 OCR 自愈）
        if tracked and clicked < times:
            img = win.capture(force_activate=False)
            if img is None or dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
                break  # 对话已关闭：剩余点击会落到世界画面
    move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
    log(f"{tag}已点击屏幕中间 {clicked} 次（推进对话）", "SYS")


@lru_cache(maxsize=None)
def _char_counts(s):
    """字符串字符多重集（needle 静态、同一行跨轮询重复，缓存供上界预过滤）。"""
    return Counter(s)


def _fuzzy_contains(text, needle, threshold=0.85):
    """模糊子串匹配：text 中是否存在与 needle 相似度达标的窗口。

    对话框文案的 OCR 结果可能有个别字误读，精确匹配会漏掉；
    以长度 ±3 的滑动窗口做相似度比对（抗误读与多/少字）。
    预过滤均为 difflib 保证的上界（多重集重合度 / real_quick_ratio /
    quick_ratio），低于阈值才跳过，不改命中语义（实测 15 万随机对
    与旧实现 0 不一致）。
    """
    n = len(needle)
    if n == 0:
        return True
    # 多重集上界：窗口 ratio = 2*M/(size+n) ≤ 2*O/(min_size+n)，
    # M 为匹配字符数、O 为整行与 needle 的字符重合度；上界低于阈值整行跳过
    min_size = max(1, n - 3) if n <= len(text) else len(text)
    overlap = sum((_char_counts(text) & _char_counts(needle)).values())
    if 2 * overlap / (n + min_size) < threshold:
        return False
    if n > len(text):
        sm = difflib.SequenceMatcher(None, text, needle)
        return sm.real_quick_ratio() >= threshold and sm.ratio() >= threshold
    for size in (n - 3, n - 2, n - 1, n, n + 1, n + 2, n + 3):
        if size <= 0 or size > len(text):
            continue
        for i in range(0, len(text) - size + 1, max(1, size // 2)):
            window = text[i:i + size]
            sm = difflib.SequenceMatcher(None, window, needle)
            if sm.real_quick_ratio() < threshold or sm.quick_ratio() < threshold:
                continue
            if sm.ratio() >= threshold:
                return True
    return False


def _dialog_text_present(items, dtxt):
    """对话框文案是否出现：逐行与全文拼接（无空格）做模糊匹配。"""
    joined = "".join(t[0] for t in items)
    return any(_fuzzy_contains(line, dtxt)
               for line in [t[0] for t in items] + [joined])


def _norm_dialog_present(items, dtxt):
    """规范化（去标点）后的对话框文案模糊匹配（见 norm_text）。"""
    norm_items = [(norm_text(t), r, s) for t, r, s in items]
    return _dialog_text_present(norm_items, norm_text(dtxt))


# ---- 顶号提示（账号在别处登录，2026-11-22 用户方案 A） ----
# 账号被顶号时游戏弹出标准对话框「其它玩家已经用这个账号登录，请立即
# 退出游戏」，客户端标题仍保留角色（ID），任务进程无法继续操作该窗口。
# 检测点复用 follow/战斗线程**已有的对话区 OCR 结果**（零额外截图/OCR），
# 命中只置进程级会话中止标志并记一条 ERROR（app_utils.abort_session），
# 主任务线程在下一轮询 raise_if_aborted 抛出 SessionAbort 干净退出。
# 文案取短片段，容忍 OCR 漏字/「账/帐」「录/陆」误读；置信度门槛 0.55
# 与对话区 OCR 各调用方一致。
KICKED_DIALOG_MARKERS = ("账号登录", "帐号登录", "账号登陆", "帐号登陆",
                         "立即退出")
KICKED_DIALOG_OCR_MIN_SCORE = 0.55
KICKED_DIALOG_REASON = ("检测到「其它玩家已经用这个账号登录，请立即退出游戏」"
                        "对话框（账号被顶号）")


def kicked_dialog_in_items(items):
    """OCR 行中是否含顶号提示文案（norm_text 后按关键标记匹配）。"""
    for txt, _rect, score in items:
        if score < KICKED_DIALOG_OCR_MIN_SCORE:
            continue
        norm = norm_text(txt)
        if any(marker in norm for marker in KICKED_DIALOG_MARKERS):
            return True
    return False


def abort_if_kicked(items, where=""):
    """顶号提示命中则记录会话中止（ERROR 仅一次）；返回是否命中。

    where：调用方标识（如 "[修罗]"），拼进错误日志便于多任务定位。
    只置标志不抛异常——战斗监控等非主线程抛异常只会死一条 daemon
    线程，主任务线程由 app_utils.raise_if_aborted() 统一收口。
    """
    if not kicked_dialog_in_items(items):
        return False
    reason = f"{where} {KICKED_DIALOG_REASON}".strip() if where \
        else KICKED_DIALOG_REASON
    app_utils.abort_session(reason)
    return True


def close_scene_panels(win, prefix="", quiet=False):
    """关闭场景中可能打开的界面：小地图、世界地图、物品栏。

    prefix：日志前缀（如「客栈」「玄枢轶闻」）。
    quiet：周期性兜底检查用——地图「未打开不点击」路径不再打日志。
    """
    tag = f"[{prefix}] " if prefix else ""
    game_map.close_maps(win, quiet=quiet)
    if bag.is_bag_open(win):
        ok, info = bag.close_bag(win)
        log(f"{tag}物品栏{info}", "SYS" if ok else "WARN")


# ---- 对话框模板检测（性能方案，2026-11-06 验证中） ----
# 用对话框特征块模板判断对话框是否在场：未命中即跳过对话区 OCR
# （follow 内层轮询每轮对话区 OCR ~0.4s，无对话场景空烧）。模板由
# 用户截取（res/img/dialog_frame.png，83x56）；预期覆盖巫医/修罗/
# 客栈/五倍领取与开打等标准对话面板；不覆盖：客栈奇遇、客栈/五环
# 给予面板、队伍面板、申请加入面板（无标准对话框边框，仍走原
# OCR 路径）。诊断页「测试对话框识别」按钮可对照有/无对话框场景
# 的分数与耗时。阈值校准：巫医 NPC 对话框实测 0.795（2026-11-07
# 用户真图，原 0.8 门静默挡掉战斗线程巫医检查→任务侧 12s 超时兜底
# 自点，当天 2/2 巫医回合超时）→ 降到 0.79；无对话框场景 ≤0.59
# 余量仍充足（用户自行真机验证）。
DIALOG_FRAME_ICON = "dialog_frame.png"
DIALOG_FRAME_BAND = (350, 200, 1030, 650)  # 居中对话框搜索条带（DIALOG_REGION 外扩）
DIALOG_FRAME_THRESHOLD = 0.79              # 命中阈值（2026-11-07 巫医真图 0.795 校准）
# 门控模板2：半透明 NPC 对话盒右下角暗区（2026-11-18 用户提供素材 333x58；
# 用户要求不改原识别逻辑，只加一个门控模板）。原模板是深色底纹块，亮背景
# 场景下被半透明对话盒削弱——采桃仙女对话实测仅 0.766 < 0.79，对话区 OCR
# 被跳过、DIALOG_OPTION_MAP 永不命中（任务卡死）。模板2 与模板1 同一阈值
# 取高分（OR 门）：目标帧 0.997；模板2 非目标帧交叉验证（世界地图/驿站
# 金边提示盒/手册截图/测试夹具）≤0.439，双模板合计非目标帧 ≤0.662。
DIALOG_FRAME_ICON2 = "dialog_frame2.png"

# ---- 剧情对话点屏推进的寻路保护（2026-11-11 用户实机） ----
# 剧情对话不挡路时人物照常自动寻路，此时点屏幕中间会取消寻路（人物
# 停下不再走）。用左上角地图位置文字的**像素比对**判断人物是否移动：
# 站定时该区域像素逐帧全等，行走/换图时坐标数字变化（45 对真实帧实测：
# 站立帧差 ≤0.26、行走 ≥0.50，走 1 格约 2~6），单次比对 ~0.1ms、零
# OCR——不用每轮 OCR 坐标。阈值取 0.3（误判移动只是推迟 1s，误判站定
# 会打断寻路，故向"移动"倾斜）。
STORY_MOVE_STATIC_POLLS = 2     # 连续像素不变轮询数（站定确认，≈1s）
STORY_MOVE_DIFF_THRESHOLD = 0.3 # 位置区平均像素差阈值
STORY_MOVE_BACKOFF = 1.0        # 检测到移动后的复查间隔（秒）
STORY_MOVE_TRACK_GRACE = 2.0    # 追踪寻路点击后的静默期（秒）
STORY_MOVE_LOG_INTERVAL = 5.0   # 寻路抑制日志限频（秒）
# 像素判「移动中」持续该秒数后，用地图坐标 OCR 复核（背景动画误判兜底，
# 2026-11-17 五庄观实机：位置标签条背后动画使像素差分持续超阈值，
# 对话在场连续 3 分钟判寻路中）；两次复核最小间隔 = 坐标刷新周期
STORY_MOVE_VERIFY_AFTER = 3.0
STORY_MOVE_VERIFY_INTERVAL = 1.2

# ---- 剧情对话快速翻页（2026-11-27 用户：「使用任务追踪到达后一般都会有
# 对话框推进任务，现在点击很慢」）----
# 旧实现每页点屏需 2 轮询确认 + 1s 点击间隔 + 每轮对话区 OCR，实测
# ~2-3s/页——多页 NPC 开场白要 10s+。首次点屏后由 _fast_advance 接管：
# 对话框文字区像素变化（新一页渲染）即点下一页，只有「出现绿字选项行」
# 「对话框消失」「页面不再变化」才停；选项行用纯像素判据（与
# green_option_row_present 同口径，零 OCR）。实测同页帧差 0.0、换页
# 帧差 10~82（42 对真实帧），阈值 1.5 离两端余量充足。
# 对话框面板文字/选项区（框位置锚定，dialog_frame 匹配中心恒 (894,475)）。
# 2026-12-05 双窗口实机 + 5 帧截图实测：半透明面板恒为 (422,369)-(955,513)；
# 旧值 top=330 把面板上方约 40px 世界画面圈进文字区——行走时背景逐帧变化，
# 像素换页判据（page_changed / 快速翻页）恒真、多页对话每轮都多点一次；
# 面板上方的世界浮字（玩家/NPC 名字 y≈346-372、「获得 xx 经验」飘字）也会
# 被对话区 OCR 读到，旧实现按「最宽行」可能选中它点击——落点在框外，
# 穿透到世界取消自动寻路（玩家原地停下）。文字区收紧到面板内侧（四周
# 留 4~6px），框外浮字不参与点击目标与换页判定。
DIALOG_BOX_REGION = (426, 375, 951, 509)
STORY_FAST_INTERVAL = 0.12      # 快速翻页轮询间隔（秒）
STORY_FAST_CHANGE_EPS = 1.5     # 文字区平均像素差「换页」阈值
STORY_FAST_PAGE_TIMEOUT = 1.2   # 点击后页面不变的放弃时限（交回正常链）
STORY_FAST_MAX_PAGES = 30       # 单次连续翻页上限（防失控）
STORY_FAST_MAX_SECONDS = 15.0   # 快速翻页总时限（秒）
# 换页后判「寻路中」的最长等待（秒）。2026-11-28 实测（白晶晶多页对话，
# 300环日志 21:40:52→21:40:59 每页 ~7s）：换页后的像素差分「移动」多为
# 背景动画误判（位置标签条半透明，背后世界动画持续变化），旧实现直接
# break 回正常轮询链，链上要再等 3s 坐标复核 + 2 轮确认 + 1s 间隔——
# 每页 6~7s。现在快速翻页内自行等待并每轮做坐标复核（quick_verify），
# 误判 ~1.2s 即放行继续翻页；真寻路则等满本时限后交回正常链（与旧行为
# 一致，只是等待发生在快速翻页内，仍不点屏）。
STORY_FAST_WALK_WAIT = 3.5
# 快速翻页逐页站定复查：本会话已确认站定坐标后，每页只需一次坐标 OCR
# 命中该坐标即放行（WalkGuard.walking_page）——旧实现每页重走两次读数、
# 间隔 1.2s，是背景动画场景下每页最大单项成本（2026-12-03 300环实测
# 每页 2~3s：验证命中后 1.2s 内不开新读数 + 又一次 1.2s 间隔，页均
# 烧在复核上）。读数失败的重试间隔（秒）：0.1s 级 OCR 不得每 0.12s
# 轮询连着打。
STORY_FAST_WALK_READ_INTERVAL = 0.5
# 盲帧中心点击宽限（2026-12-22 客栈灵兔封印教训）：站定但对话区 OCR
# 框内一行都读不到（只读到框外世界浮字，如角色名）时，旧实现立刻点
# 屏幕中间——若这一帧是选项对话框（正文/选项尚未渲染完或区域 OCR 漏
# 读），点正文不被对话框消费、穿透世界把选项对话框关掉（12-18/12-19/
# 12-21/12-22 同款：灵兔封印选项「消耗灵气，破除封印」被点掉、任务
# 停在原地等看门狗补点链接）。现在站定盲帧不立刻点：先重截新帧复核
# （含框内 2x 放大补识），读出绿字选项=选项对话框交回选项链、读出正文
# 行按文字行推进；仍盲则等宽限（转场/渲染过渡通常 1 拍内恢复），宽限
# 到期才回退旧行为点屏幕中间（名望残留对话等 OCR 盲剧情页照常推进）。
STORY_BLIND_CENTER_DELAY = 1.2  # 盲帧等待宽限（秒）；宽限内每拍新帧复核
STORY_BLIND_ZOOM = 2.0          # 盲帧框内放大补识倍数


def dialog_box_zoom_items(img_np, zoom=STORY_BLIND_ZOOM):
    """对话框盲帧框内放大补识：裁 DIALOG_BOX_REGION 放大后快引擎 OCR。

    2026-12-22 客栈灵兔封印教训：对话框模板在场但区域 OCR 框内一行都
    读不出（只读到框外角色名浮字）时，对框内做一次放大重识别。返回
    全帧坐标 [(txt, rect, score)]（仅 score>=0.55，按 y 排序）；帧不可
    用/异常返回 []。只在盲帧分支调用（罕见路径），不进热路径。
    """
    import numpy as np
    try:
        import cv2
    except Exception:  # noqa: BLE001 —— 放大补识不可用按未读出处理
        return []
    if img_np is None:
        return []
    arr = np.asarray(img_np)
    l, t, r, b = DIALOG_BOX_REGION
    if arr.ndim < 3 or arr.shape[0] < b or arr.shape[1] < r:
        return []
    crop = arr[t:b, l:r, :3]
    crop_z = cv2.resize(crop,
                        (int(round((r - l) * zoom)),
                         int(round((b - t) * zoom))),
                        interpolation=cv2.INTER_LANCZOS4)
    try:
        zitems, _ = game_map.ocr_zoom(crop_z)
    except Exception:  # noqa: BLE001 —— OCR 异常按未读出处理
        return []
    out = []
    for txt, rect, score in zitems:
        if score < 0.55:
            continue
        out.append((txt,
                    [l + int(round(rect[0] / zoom)),
                     t + int(round(rect[1] / zoom)),
                     l + int(round(rect[2] / zoom)),
                     t + int(round(rect[3] / zoom))],
                    score))
    out.sort(key=lambda x: x[1][1])
    return out


def dialog_box_has_text(items):
    """对话区 OCR 行中是否存在框内可读文字行（盲帧判定：框内 0 行）。
    框外浮字（角色名/飘字）不算。"""
    return bool(_dialog_box_items(list(items or [])))


def _position_crop(img):
    """地图位置文字区域裁剪（寻路判定的像素信号）。失败返回 None。"""
    import numpy as np
    if img is None:
        return None
    arr = np.asarray(img)
    l, t, r, b = game_map.MAP_POS_REGION
    if arr.ndim < 2 or arr.shape[0] < b or arr.shape[1] < r:
        return None
    return arr[t:b, l:r].astype(np.int16)


class MoveWatch:
    """人物移动/站定检测（地图位置文字区像素差分，零 OCR，直接信号）。

    标定与用法见上方 STORY_MOVE_* 常量（2026-11-11 45 对真实帧）。
    walking(win=None, img=None) → True 移动 / False 站定 / None 无法判断
    （无帧或位置区裁切失败）。无法判断时的默认方向由调用方决定：
    剧情点屏按站定放行（旧行为），任务消失确认按移动处理（偏安全）。
    一个判定场景一个实例（状态随实例重置，不跨场景泄漏）。
    """

    def __init__(self):
        self._last_crop = None      # 上次位置区像素（寻路判定基线）
        self._static_polls = 0      # 连续像素不变轮询数
        self._move_retry_at = 0.0   # 移动中复查退避截止时间

    def reset(self):
        """重置判定状态（场景切换/对话关闭时调用）。"""
        self._last_crop = None
        self._static_polls = 0
        self._move_retry_at = 0.0

    def walking(self, win=None, img=None):
        """人物是否仍在移动。

        刚点过任务追踪的 STORY_MOVE_TRACK_GRACE 秒内一律按移动处理
        （坐标显示有刷新间隔，起步瞬间读不到变化）；检测到移动后退避
        STORY_MOVE_BACKOFF 秒复查，长距离寻路不逐帧比对。
        img 为调用方已截帧（优先，免重截）。
        """
        import numpy as np
        now = time.time()
        if app_utils.track_walk_idle_seconds() < STORY_MOVE_TRACK_GRACE:
            return True  # 刚点过追踪寻路：位置文字可能尚未刷新
        if now < self._move_retry_at:
            return True  # 移动中退避：不重复截帧/比对
        if img is None and win is not None:
            img = win.capture(force_activate=False)
        crop = _position_crop(img)
        if crop is None:
            self.reset()
            return None
        if self._last_crop is not None and self._last_crop.shape == crop.shape:
            if float(np.abs(crop - self._last_crop).mean()) \
                    >= STORY_MOVE_DIFF_THRESHOLD:
                self._last_crop = crop
                self._static_polls = 0
                self._move_retry_at = now + STORY_MOVE_BACKOFF
                return True
        self._last_crop = crop
        self._static_polls += 1
        return self._static_polls < STORY_MOVE_STATIC_POLLS


class WalkGuard:
    """寻路点屏保护：MoveWatch 像素直接信号 + 长时「移动」坐标 OCR 复核。

    2026-11-17 五庄观实机：位置文字区是半透明标签条，背后世界动画
    （雾气/粒子）让像素差分持续超过阈值——对话在场时连续 3 分钟判
    「寻路中」、点屏兜底永不触发，任务空转到 follow 超时。像素判定
    连续「移动」≥STORY_MOVE_VERIFY_AFTER 秒后用地图坐标 OCR 复核：
    两次间隔 ≥STORY_MOVE_VERIFY_INTERVAL 读到相同坐标即人物站定，
    放行点屏；坐标变化/读不到仍按移动处理。复核只在长时「移动」+
    对话在场的稀有路径付 ~0.1s/次。
    剧情点屏（StoryDialogDismisser）与任务状态机点屏（五庄封印）共用。
    """

    def __init__(self):
        self._move = MoveWatch()
        self._moving_since = None
        self._verify_at = 0.0
        self._verify_pos = None
        # 本会话已确认站定的地图坐标（两次读数一致获得）：
        # 快速翻页逐页复查的单次读数基准（见 walking_page）
        self._standing_pos = None

    def reset(self):
        """重置判定状态（对话关闭/守卫失败/场景切换时调用）。"""
        self._move.reset()
        self._moving_since = None
        self._verify_at = 0.0
        self._verify_pos = None
        self._standing_pos = None

    def walking(self, win=None, img=None, quick_verify=False):
        """人物是否仍在寻路。True=禁止点屏 / False=站定 / None=无法判断。

        无帧可查（截窗失败/调用方无窗口）返回 None，默认方向由调用方
        决定：剧情点屏按未寻路放行（保持旧行为）。

        quick_verify：跳过「移动 ≥3s 才复核」的等待，首次判移动即读坐标，
        两次读数间隔仍保持 STORY_MOVE_VERIFY_INTERVAL（坐标刷新周期）。
        仅供快速翻页热路径（换页后的误判每秒都在烧时间）；正常点屏链
        不受影响。像素判移动仍照常比对，真寻路（坐标变化）不会误放行。
        """
        walking = self._move.walking(win, img)
        if walking is None:
            return None
        if not walking:
            self._moving_since = None
            self._verify_pos = None
            return False
        if self._standing_pos is not None:
            # 已确认站定坐标（两次坐标读数一致）：位置标签条背景动画让
            # 像素差分持续判「移动」时保持站定，按 STORY_FAST_WALK_READ_INTERVAL
            # 单次坐标读数复核——坐标变化/读不到才作废站定基准回到移动
            # 判定。旧实现确认站定后 reset 像素基线，下一拍像素差分又判
            # 移动 → 每 ~4.2s 才站定一拍，把盲帧宽限计时反复清零，无选项
            # 对话在动画背景地图永远推不动（2026-12-23 双窗口实机卡死）。
            now = time.time()
            if now - self._verify_at < STORY_FAST_WALK_READ_INTERVAL:
                return False
            self._verify_at = now
            pos = game_map.read_map_position(win, img=img)
            if pos is not None and pos == self._standing_pos:
                self._move.reset()
                self._moving_since = None
                self._verify_pos = None
                return False
            self._standing_pos = None
            if pos is not None:
                self._verify_pos = pos
            self._moving_since = now
            return True
        return self._verify_position(win, img, quick_verify)

    def _verify_position(self, win, img, quick_verify):
        """像素判「移动」后的坐标复核（walking / walking_page 共用）。

        只做一次 MoveWatch 判定与一次坐标读数：反复调用不得额外推进
        MoveWatch 的静态计数（单帧两连调会被当成「连续 2 轮不变」误判
        站定）。两次读数一致 = 像素差分来自背景动画，人物实际站定。
        """
        now = time.time()
        if self._moving_since is None:
            self._moving_since = now
        if not quick_verify \
                and now - self._moving_since < STORY_MOVE_VERIFY_AFTER:
            return True
        if now - self._verify_at < STORY_MOVE_VERIFY_INTERVAL:
            return True
        self._verify_at = now
        pos = game_map.read_map_position(win, img=img)
        if pos is None:
            return True
        if self._verify_pos is not None and pos == self._verify_pos:
            # 坐标两次一致：像素差分来自背景动画，人物实际站定
            self._move.reset()
            self._moving_since = None
            self._verify_pos = None
            self._standing_pos = pos  # 本会话站定坐标：快速翻页单次读数基准
            return False
        if self._verify_pos is not None:
            # 两次读数变化：人物确实在移动，作废已确认的站定坐标
            self._standing_pos = None
        self._verify_pos = pos
        return True

    def walking_page(self, win=None, img=None):
        """快速翻页的逐页站定复查（2026-12-03 300环实测）。

        前提与 walking(quick_verify=True) 相同：像素判「移动」才复核、
        坐标读不到/变化一律按移动处理。区别只在「本会话已确认站定
        坐标」时单次读数命中即放行——快速翻页的点击都落在对话框上，
        人物不会因这些点击起步；位置标签条背后的背景动画让像素差分
        每页都误判「移动」，若每页都重走两次读数 + 1.2s 间隔，页均
        2~3s 全烧在复核上（15:45 实测 15:45:36→38→41 三页 6s）。
        坐标一旦不同立即作废站定基准并回到严格两读复核（真寻路不
        误放行）；读数失败按 STORY_FAST_WALK_READ_INTERVAL 重试，
        避免 0.12s 轮询连着打 0.1s 级 OCR。
        """
        walking = self._move.walking(win, img)
        if walking is None:
            return None
        if not walking:
            self._moving_since = None
            self._verify_pos = None
            return False
        now = time.time()
        if self._standing_pos is not None \
                and now - self._verify_at >= STORY_FAST_WALK_READ_INTERVAL:
            self._verify_at = now
            pos = game_map.read_map_position(win, img=img)
            if pos is not None and pos == self._standing_pos:
                # 与本会话已确认的站定坐标一致：人物站定，放行点屏
                self._move.reset()
                self._moving_since = None
                self._verify_pos = None
                return False
            if pos is not None:
                self._standing_pos = None  # 坐标变化：作废，回严格复核
            return True
        return self._verify_position(win, img, quick_verify=True)


class PositionStillness:
    """位置文字区连续静止计时（逐轮像素比对，零 OCR，~0.1ms/次）。

    与 MoveWatch（点屏抑制，带去避与站定计数）不同：每轮都对比上一轮
    帧、返回「连续静止秒数」，供寻路停滞看门狗使用——点追踪链接后寻路
    偶发起步即卡住（人物原地不动、无对话框、任务签名不变），follow
    只能空等到 300s 超时（2026-11-08/11-13 玄枢轶闻同一腿实测；超时
    重试后 23s 即到达，属偶发卡点）。差值阈值复用 STORY_MOVE_DIFF_THRESHOLD
    （45 对真实帧标定）。无帧/裁切失败时归零并清基线。
    """

    def __init__(self):
        self._last_crop = None
        self._still_since = None

    def reset(self):
        self._last_crop = None
        self._still_since = None

    def seconds(self, img, now=None):
        """用本帧更新并返回连续静止秒数（刚建基线/检测到移动返回 0）。"""
        import numpy as np
        crop = _position_crop(img)
        if crop is None:
            self.reset()
            return 0.0
        now = time.time() if now is None else now
        if self._last_crop is None or self._last_crop.shape != crop.shape \
                or float(np.abs(crop - self._last_crop).mean()) \
                >= STORY_MOVE_DIFF_THRESHOLD:
            self._still_since = now
        self._last_crop = crop
        return now - self._still_since


def dialog_frame_score(frame):
    """对话框模板全局最高分（接受 PIL 或 BGR 帧，条带内匹配）。

    模板1（标准对话框）逻辑不变；模板2（半透明 NPC 对话盒右下角）作为
    补充门控与模板1 取高分（同一阈值判定）。两块模板同帧匹配、灰度
    转换只做一次（~+9ms/次，对话场景随后本就要付 470~930ms 对话区 OCR）。
    """
    import cv2
    import numpy as np
    if not isinstance(frame, np.ndarray):
        frame = cv2.cvtColor(np.asarray(frame), cv2.COLOR_RGB2BGR)
    scores = game_map.best_match_multi_np(
        frame, (DIALOG_FRAME_ICON, DIALOG_FRAME_ICON2),
        region=DIALOG_FRAME_BAND)
    return max(scores[DIALOG_FRAME_ICON][0], scores[DIALOG_FRAME_ICON2][0])


_dlg_hit_state = False    # 上一轮询模板命中状态（上升沿日志用）
_dlg_hit_log_at = 0.0    # 上次命中日志时间（多调用方交错时的去重下限）


def dialog_ocr_skip(frame, win=None):
    """对话区 OCR 跳过判定：高性能模式下模板未命中即跳过。

    方案门控（用户 2026-11-06）：高性能模式才识别模板——普通模式
    行为与旧版完全一致（模板匹配零开销）；高性能下模板未命中
    （无标准对话框）即跳过对话区 OCR（实测匹配 ~9ms vs OCR
    470~930ms）。标准对话框（领取/看打/客栈等）模板分数实测
    ≥0.98，无对话框场景 ≤0.59；巫医 NPC 对话框实测 0.795
    （2026-11-07 真图，0.8 门曾挡掉战斗线程巫医检查），阈值校准
    为 0.79。

    屏幕归属门控（2026-11-13）：传入 win 且当前画面不是队长 Tab
    （组号 pass 进行中/用户手动切到队员 Tab）时一律按「无对话框」
    跳过——队员屏的对话框不是本任务的（巫医/修理/剧情等），门控
    放行会让队长侧处理器 OCR 并点击队员的对话框。省略 win 时不做
    归属检查（非组号调用/单测兼容）。

    模板命中（上升沿）打一次 INFO 日志便于观察方案生效；多调用方
    （follow/战斗线程/守卫）交错时的重复命中由 2s 下限去重。
    """
    global _dlg_hit_state, _dlg_hit_log_at
    if win is not None:
        try:
            from . import tab_group  # 函数内导入：tab_group 顶层依赖本模块
            if not tab_group.on_leader_screen(win):
                return True  # 屏幕不是队长 Tab：按无对话框处理（不 OCR/不点击）
        except Exception:
            pass
    if not app_utils.high_perf_on():
        return False
    score = dialog_frame_score(frame)
    hit = score >= DIALOG_FRAME_THRESHOLD
    now = time.time()
    if hit and not _dlg_hit_state and now - _dlg_hit_log_at >= 2.0:
        _dlg_hit_log_at = now
        log(f"[对话框] 模板命中（分数 {score:.3f}），检测到对话框，对话区 OCR 放行", "INFO")
    _dlg_hit_state = hit
    return not hit


def clear_blocking_dialog(win, prefix="", max_clicks=3):
    """对话框遮挡清理：模板命中（对话框在场）时点屏幕中间推进关闭。

    目标模板（掌柜/领取按钮等）找不到时不一定是站位问题——对话框
    会挡住画面（客栈奇遇弹窗、NPC 欢迎语等，2026-11-07 用户反馈）。
    点一次后复查模板，仍在则继续点（多屏对话），至多 max_clicks 次。
    返回 (是否检测到对话框, 是否已点击)——检测不到对话框时不动画面
    （世界点击可能误开新对话）。
    """
    tag = f"[{prefix}] " if prefix else ""
    img = win.capture(force_activate=False)
    if img is None or dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
        return False, False
    log(f"{tag}检测到对话框（模板命中），点击屏幕中间关闭", "SYS")
    for _ in range(max_clicks):
        human_click(win, SCREEN_CENTER_POS[0], SCREEN_CENTER_POS[1])
        time.sleep(1.0)
        img = win.capture(force_activate=False)
        if img is not None and dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
            break
    move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
    return True, True


# ---- 绿字选项行判定（2026-11-15 实机校准）----
# 剧情对话里的**行内绿色高亮**（物品名/关键人名链接）与白色正文同处
# 一个 OCR 行：魔王重聚牛魔王交付台词「来，就是这块传音石，少侠拿好，
# 用它能找到魔王护卫的位置……」整行含「传音石」「魔王护卫」两个绿字
# 链接。旧的「任一行有绿字即视为选项对话」把该剧情对话判成选项对话：
# 点屏兜底永不触发，mowangchongju 又因「对话框在场」拒绝使用传音石 →
# 2026-11-15 实机任务卡死（follow 空转 2 核 CPU、日志完全静默）。
# 真正的选项行是**整行绿字**（+下划线），行内白色正文像素接近 0；
# 行内高亮行白色正文像素远多于绿色像素。实测该帧：高亮行 正文字像素
# 1368 / 绿 400（比值 3.42），纯白叙述行 正文字 1263 / 绿 23，选项行
# 预期正文≈0。判据 = 正文字像素 ≤ OPTION_ROW_BODY_MAX 且 ≤ 绿 ×
# OPTION_ROW_BODY_GREEN_MAX。
OPTION_ROW_BODY_MAX = 200        # 选项行允许的正文（非绿亮字）像素上限
OPTION_ROW_BODY_GREEN_MAX = 1.0  # 选项行正文/绿色像素比上限（选项行≈0）
# 绿字列覆盖下限（2026-11-17 实机，名望五庄封印「吹到了暖玉轩。」）：
# 剧情行内的绿色链接只覆盖行内部分列（该行实测 0.49——3 个白字
# 「吹到了」+ 3 个绿字「暖玉轩」），真选项行整行绿字、覆盖≈1.0。
# 旧判据只看白/绿像素比：该行白字 body=146、绿字 green=173、比值
# 0.84 ≤ 1.0 被误判成选项行 → 剧情点屏兜底永不触发、follow 空转
# 5 分钟超时（用户 2026-11-17 实报「任务没有继续推进」）。覆盖按
# 「含文字列中带绿字列的占比」计算，抗 OCR 框边距与字距；与 body
# 判据并联（2026-11-15 行内高亮行由 body 判据拦下，本行由覆盖拦下）。
OPTION_ROW_GREEN_COVER = 0.8


def green_option_row_present(img_np, region_items):
    """对话区是否存在独立的绿字选项行（整行绿字，非行内绿字高亮）。

    region_items：对话框区域的 OCR 行 [(txt, rect, score)]（含置信度
    过滤，调用方已完成）。行内绿色高亮（物品名/人名/地图链接混在白色
    正文中）不算选项，返回 False——无选项剧情对话的点屏兜底须放行；
    整行绿字（白色正文像素极少、绿字列覆盖≈整行）返回 True，禁止点屏
    （防选项对话被点屏关闭而丢选项）。标定见上方 OPTION_ROW_* 常量注释。
    """
    import numpy as np
    for _txt, rect, _score in region_items:
        if not task_tracker.is_green_text(img_np, rect):
            continue
        sub = np.asarray(img_np)[rect[1]:rect[3], rect[0]:rect[2]]
        if sub.size == 0:
            continue
        r = sub[:, :, 0].astype(int)
        g = sub[:, :, 1].astype(int)
        b = sub[:, :, 2].astype(int)
        green = ((g > task_tracker.GREEN_MIN_G)
                 & (g > r + task_tracker.GREEN_DOMINANCE)
                 & (g > b + task_tracker.GREEN_DOMINANCE))
        green_px = int(green.sum())
        if green_px <= 0:
            continue
        # 正文像素：任一通道亮于阈值且非绿色（白/浅黄/浅灰正文）
        text = (r > 120) | (g > 120) | (b > 120)
        body_px = int((text & ~green).sum())
        if body_px > OPTION_ROW_BODY_MAX \
                or body_px > green_px * OPTION_ROW_BODY_GREEN_MAX:
            continue
        # 绿字列覆盖：选项行整行绿字（≈1.0）；行内绿色链接只覆盖部分
        # 列（名望「吹到了暖玉轩。」实测 0.49），不得当选项行（防点屏
        # 兜底被拦死、follow 空转，2026-11-17 实机教训）
        cols_text = text.any(axis=0)
        n_text = int(cols_text.sum())
        if n_text <= 0:
            continue
        cover = float(green.any(axis=0)[cols_text].mean())
        if cover >= OPTION_ROW_GREEN_COVER:
            return True
    return False


def green_option_row_present_px(img_np, region=None):
    """纯像素版绿字选项行检测（零 OCR，快速翻页热路径用）。

    与 green_option_row_present 同判据（整行绿字：绿像素够多、白色正文
    像素极少或不多于绿像素、绿字列覆盖 >= OPTION_ROW_GREEN_COVER），
    区别是行带由「绿/亮像素行游程」切分而不是 OCR 框——快速翻页里
    每页只做像素比对，不付对话区 OCR（2026-11-27）。

    行带切分：连续「该行有绿或亮像素」的游程为一带，遇全空行断开。
    一行白字正文 + 一行绿字选项之间必有空行（实机选项行上下各 >=3px
    空白），不会误并；行内绿字链接（物品名/人名混白正文）body 像素多、
    绿字列覆盖低，按同口径拒绝（名望「吹到了暖玉轩。」类误判已由
    覆盖判据兜住，2026-11-17）。

    region 缺省 DIALOG_BOX_REGION（对话框文字区）。
    """
    import numpy as np
    if img_np is None:
        return False
    arr = np.asarray(img_np)
    l, t, r, b = DIALOG_BOX_REGION if region is None else region
    if arr.ndim < 3 or arr.shape[0] < b or arr.shape[1] < r:
        return False
    sub = arr[t:b, l:r, :3].astype(int)
    red, green_ch, blue = sub[:, :, 0], sub[:, :, 1], sub[:, :, 2]
    green = (green_ch > task_tracker.GREEN_MIN_G) \
        & (green_ch > red + task_tracker.GREEN_DOMINANCE) \
        & (green_ch > blue + task_tracker.GREEN_DOMINANCE)
    bright = (red > 120) | (green_ch > 120) | (blue > 120)
    row_has = (green | bright).any(axis=1)
    bands = []
    start = None
    for i, has in enumerate(row_has):
        if has and start is None:
            start = i
        elif not has and start is not None:
            bands.append((start, i))
            start = None
    if start is not None:
        bands.append((start, len(row_has)))
    for s, e in bands:
        if e - s < 6:
            continue
        gband = green[s:e]
        body = bright[s:e] & ~gband
        green_px = int(gband.sum())
        body_px = int(body.sum())
        if green_px < 40:
            continue  # 零星绿点（世界粒子/图标）不算选项行
        cols_text = bright[s:e].any(axis=0)
        n_text = int(cols_text.sum())
        if n_text <= 0:
            continue
        cover = float(gband.any(axis=0)[cols_text].mean())
        if (body_px <= OPTION_ROW_BODY_MAX
                or body_px <= green_px * OPTION_ROW_BODY_GREEN_MAX) \
                and cover >= OPTION_ROW_GREEN_COVER:
            return True
    return False


def click_first_green_option(win, items, img_np, prefix="", region=None):
    """点击对话框最上方的整行绿字选项（未配置选项的对话兜底）。

    2026-11-28 用户规则（300环）：任务过程中出现对话框、但对话选项
    不在配置表里时默认点第一个选项——如「千古一题」的常识/榜单题
    （问题行过长不进诗句库，四个玩家名选项均未配置），旧链路
    StoryDialogDismisser 因有整行绿字选项拒绝点屏，任务卡到超时。

    候选行须同时满足：
    - 位于对话框文字/选项区（默认 DIALOG_BOX_REGION，选项都在框内；
      框外世界浮名不参与）；
    - 整行绿字（green_option_row_present：行内绿色链接/名字不算选项，
      与剧情点屏兜底共用判据）；
    - 非危险选项（DIALOG_OPTION_EXCLUDE，放弃类绝不点击）。
    按 (y, x) 取最上方一行为「第一个选项」，点击其绿字像素中心。

    返回 (是否已点击, 选项文案)；无候选返回 (False, "")。
    """
    import numpy as np
    if img_np is None:
        return False, ""
    arr = np.asarray(img_np)
    l, t, r, b = DIALOG_BOX_REGION if region is None else region
    tag = f"[{prefix}] " if prefix else ""
    rows = []
    for txt, rect, score in items or []:
        if score < 0.55 or rect[0] < task_tracker.PANEL_MAX_X:
            continue
        if rect[0] < l or rect[1] < t or rect[2] > r or rect[3] > b:
            continue
        if any(x in txt for x in DIALOG_OPTION_EXCLUDE):
            continue
        if not green_option_row_present(arr, [(txt, rect, score)]):
            continue
        rows.append((txt, rect))
    if not rows:
        return False, ""
    rows.sort(key=lambda it: (it[1][1], it[1][0]))
    txt, rect = rows[0]
    cx, cy = green_option_center(arr, rect, len(txt), len(txt))
    human_click(win, cx, cy)
    mark_option_clicked(txt)
    log(f"{tag}对话框选项未配置，默认点击第一个选项「{txt}」@({cx},{cy})", "SYS")
    move_away(win)  # 鼠标停留选项上会使其悬停变色，干扰后续绿字判定
    return True, txt


def _dialog_box_crop(img):
    """对话框文字区裁剪（快速翻页的页面变化信号）。失败返回 None。"""
    import numpy as np
    if img is None:
        return None
    arr = np.asarray(img)
    l, t, r, b = DIALOG_BOX_REGION
    if arr.ndim < 2 or arr.shape[0] < b or arr.shape[1] < r:
        return None
    return arr[t:b, l:r].astype(np.int16)


def _is_transient_float_line(txt):
    """瞬时飘字（经验/贡献奖励提示等，自动消失）判定。

    这类文本出现在世界层（半透明对话框面板下也能透出）、随后自动
    消失；既不能作为点屏目标，也不应参与换页/文字区判定。按内容排除
    是几何过滤（中心须在 DIALOG_BOX_REGION 内）之外的兜底——面板
    半透明浮字偶尔会透进文字区边缘。实测变体：
      「您获得了xx经验」/「你得到xx点经验」/
      「恭喜你，你的召唤兽xx得到了xxx点经验」（用户 2026-12-05 实报）
      「您的师门贡献增加了232222点」（用户 2026-12-14 实报；日志
      自 12-08 起累计 52 次被当剧情对话点击，金额每轮不同，按词排除
      不按数值）
    经验飘字特征：含「经验」且含「点经验」/「获得」/「得到」/「恭喜」
    （「恭喜」兜 OCR 漏读「得到」的召唤兽经验飘字）。OCR 把「点经验」
    拆到第二行时首行只剩「恭喜你！你的召唤兽xx得到了24246」，按
    「恭喜」+「召唤兽」/「得到」/「获得」排除（2026-12-09 日志实测
    14 次误点）。贡献飘字特征：含「贡献」且含「增加」/「获得」/
    「得到」。只用于点屏目标排除——合法剧情行极少同时含这些词，
    被排除也只是换下一行点击。
    """
    t = norm_text(txt)
    if "贡献" in t and ("增加" in t or "获得" in t or "得到" in t):
        return True
    if "恭喜" in t and ("召唤兽" in t or "得到" in t or "获得" in t):
        return True
    if "经验" not in t:
        return False
    return ("点经验" in t or "获得" in t or "得到" in t or "恭喜" in t)


def _dialog_box_items(region_items):
    """对话区 OCR 行中中心落在对话框文字区（DIALOG_BOX_REGION）的行。

    面板上方的 NPC 名字标签（如「凤姑娘」）与世界浮字不算对话内容：
    已知对话表匹配、点屏目标都只看框内文字（2026-12-05 实机：千古一题
    凤姑娘的名字标签命中共用选项表的「凤姑娘」，已知文案守卫把整段
    剧情对话当成「选项未渲染的已知对话」拒点，对话框检测到却 1 分钟
    不推进；见 StoryDialogDismisser.try_dismiss）。
    """
    l, t, r, b = DIALOG_BOX_REGION
    out = []
    for txt, rect, score in region_items:
        if score < 0.55:
            continue
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        if l <= cx <= r and t <= cy <= b:
            out.append((txt, rect, score))
    return out


def _dialog_text_click_target(region_items):
    """无选项剧情对话的点屏目标：(坐标, 行文本)；无安全目标返回 (None, "")。

    2026-12-04 实机验证（名望净化水晶，龙宫）：行走中左键点**剧情对话
    文字行**——对话推进/关闭，自动寻路继续（对话框消费了这次点击）；
    同一时刻点**选项对话框的正文**（未被消费）会穿透到世界、寻路停止。
    固定屏幕中间可能落在文字行间或对话框外，2026-11-11 的取消寻路
    教训即此类穿透点击。最宽行（正文）中心保证点在渲染文字上。

    2026-12-05 收紧（双窗口行走中误点实机）：候选行中心必须落在
    对话框面板文字区（DIALOG_BOX_REGION）——对话区 OCR 会把面板上方
    的世界浮字（玩家/NPC 名字、「获得 xx 经验」飘字）一并读进来，旧
    实现按「最宽行」可能选中框外浮字点击，落点穿透世界、取消自动
    寻路；瞬时飘字再按内容排除。
    框内至少 1 行即可点：真实剧情对话存在单行正文（2026-12-23 实机
    「我那锦鲤呢？」「这么大的戈壁，你居然还能找到我？」），旧版框内
    <2 行拒点把这类合法单行剧情对话当成碎片→退回行走/盲帧分支，
    在背景动画地图被寻路误判卡死。说话人名（面板上方）/世界浮字仍被
    DIALOG_BOX_REGION 挡在框外，瞬时飘字仍被内容过滤排除。
    """
    box_items = _dialog_box_items(region_items)
    if not box_items:
        return None, ""
    cands = [it for it in box_items
             if not _is_transient_float_line(it[0])]
    if not cands:
        return None, ""
    txt, rect, _score = max(cands, key=lambda it: it[1][2] - it[1][0])
    return ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2), txt


def _dialog_text_click_point(region_items):
    """最宽文字行中心（兼容旧调用方，见 _dialog_text_click_target）。"""
    return _dialog_text_click_target(region_items)[0]


def _click_dialog_text(win, pt, prefix=""):
    """左键点对话框文字行推进剧情（行走中点击会被对话框消费）。

    更新「最近一次点屏」时间戳（五倍显形镜等组件据此判断剧情兜底
    是否刚点过屏，防同一次对话重复点）。
    """
    global _last_center_click_at
    _last_center_click_at = time.time()
    human_click(win, int(pt[0]), int(pt[1]))
    move_away(win)


class StoryDialogDismisser:
    """无绿字选项的标准对话框（NPC 剧情台词）点屏推进/关闭。

    背景（2026-11-10 实测）：剧情台词框是标准对话框（模板分 0.9886），
    无绿字选项、不在任何跳过/选项表里 → 无人处理、常驻屏幕，follow
    轮询对话区模板门每轮命中、每 0.5s 全量区域 OCR（~100-170ms/次，
    占任务线程 20-35% wall）；与修罗 NPC 收尾对话同因（2026-11-09
    修）。点屏推进后对话关闭、模板门未命中，OCR 归零。

    守卫（顺序，任一不满足即不动画面）：
    ① allow_dismiss 回调（可选）整体抑制——如「给与面板预期窗口内
       不推进 NPC 对话」的任务专属规则；
    ② 对话区有可读文本（items 来自对话区 OCR；渲染过渡帧无文字不点）；
    ③ 已知对话文案（known_texts）命中即跳过——有待点选项/待推进文案
       的对话交调用方处理，选项未渲染时只等待，不当剧情对话点屏；
    ④ 对话框模板在场（img_np 为区域 OCR 掩码帧，特征块在 DIALOG_REGION
       内时掩码帧与整帧同分，实测 0.9886）——战斗 UI/背包/商店等无标准
       边框（商店面板实测 0.653 < 0.79）不误点世界；
    ⑤ 对话区无独立绿字选项行（带选项的对话不点）；行内绿色高亮
       （物品名/人名链接与白色正文同一行，如魔王重聚传音石台词）
       不算选项，照常推进（2026-11-15 实机卡死教训，见
       green_option_row_present）。OCR 行判据之外叠加纯像素判据
       green_option_row_present_px：OCR 漏读选项行（只读到说话人名）
       时仍能识别选项对话框，防误点屏把选项对话框关掉（2026-12-18
       客栈灵龟封印选项对话框实机教训）；
    ⑥ 连续 2 轮询命中（单帧可能是渲染过渡），点击间隔 ≥1s（多屏对话
       逐页推进，防连点）；**换页放行**：上一页点屏快照与当前帧对话
       文字区不同 = 新一页已渲染、上次点击已被对话框消费，跳过 2 轮
       确认直接点（2026-11-28，正常链兜底时每页省 ~1 轮）；
    ⑦ 点屏目标落在对话框文字行上（**框内**最宽行中心，见
       _dialog_text_click_target）——2026-12-04 实机验证：行走中左键点
       剧情对话文字行，对话被推进/关闭且自动寻路继续；点选项对话框
       正文（未被对话框消费）会穿透到世界、寻路停止。固定屏幕中间
       可能落在文字行间/对话框外（2026-11-11 取消寻路的教训即穿透
       点击）。候选行中心必须落在 DIALOG_BOX_REGION（面板文字区）内
       ——面板上方的世界浮字（玩家/NPC 名字、「获得 xx 经验」飘字）
       会被对话区 OCR 读到，但绝不作为点击目标（2026-12-05 双窗口
       行走中误点实机）。**行走中**：有文字行目标 → 照常推进（不再
       等待站定）；目标无法确认（单行碎片/未读到正文）→ 不点屏，
       交站定后处理。行走中不跑快速翻页（翻页复用首页坐标，页行数
       变化后点可能落空）。
       ⑧ 站定但框内无可确认文字行（OCR 盲帧）：不立刻点屏幕中间——
       先重截新帧复核（含框内 2x 放大补识）：读出绿字选项=选项对话框
       不点屏，读出正文行按文字行推进（**行走中也做放大补识**：2026-12-25
       名望领取前残留对话框反复超时——背景动画误判寻路时旧顺序先走
       walking 分支，放大补识永远进不去；放大读出的文字行点击行走中
       同样安全）；仍盲则等 STORY_BLIND_CENTER_DELAY 宽限，到期才回退
       点屏幕中间（2026-12-22 客栈灵兔封印选项对话框被误点关闭教训）。
       中心点击兜底不启动快速翻页。
       刚点过任务追踪的 STORY_MOVE_TRACK_GRACE 秒内、背景动画误判
       「寻路中」等情况只影响无目标时的等待（有目标照常推进）；无目标
       时的站定判定由 WalkGuard 坐标复核兜底（2026-11-17 五庄观实机）。
    一个任务阶段一个实例（状态随实例重置，不跨任务泄漏）。

    img：调用方已截帧（PIL，可选）——寻路判定复用同一帧省一次截窗；
    None 时内部截帧（force_activate=False，不抢焦点）。
    """

    def __init__(self, known_texts=(), allow_dismiss=None):
        self.known_texts = tuple(known_texts)
        self.allow_dismiss = allow_dismiss
        self.streak = 0
        self.last_click_at = 0.0
        self._walk = WalkGuard()    # 寻路判定（像素直接信号 + 坐标 OCR 复核）
        self._move_log_at = 0.0     # 寻路抑制日志限频时间戳
        # 上次点屏时的对话文字区像素：下一轮询比对出「已换页」即跳过
        # 2 轮确认（换页证明上次点击已被对话框消费，见 try_dismiss）。
        self._click_crop = None
        # 站定盲帧（框内无可读文字行）首次观测时刻：中心点击宽限计时起点
        self._blind_since = None

    def _reset_walk(self):
        """重置寻路判定状态（对话关闭/守卫失败时调用）。"""
        self._walk.reset()

    def _reset_dialog(self):
        """对话关闭/不可推进：清确认计数、寻路判定与换页快照。"""
        self.streak = 0
        self._reset_walk()
        self._click_crop = None
        self._blind_since = None

    def _fresh_blind_check(self, win):
        """盲帧新帧复核：重截一帧重跑对话区 OCR，框内无行再做 2x 放大补识。

        仅在「站定且框内无可确认文字行」的盲帧分支调用（罕见路径）。
        返回 (过滤后的对话区行, 同帧掩码图 img_np) 或 None（无窗口/截帧
        失败）；放大补识只在普通区域 OCR 框内 0 行时报一次。
        """
        if win is None:
            return None
        fresh = win.capture(force_activate=False)
        if fresh is None:
            return None
        dl, dt = task_tracker.DIALOG_REGION[0], task_tracker.DIALOG_REGION[1]
        items, img_np = game_map.ocr_regions(fresh,
                                             (task_tracker.DIALOG_REGION,))
        region_items = [it for it in items
                        if it[2] >= 0.55 and it[1][0] >= dl
                        and it[1][1] >= dt]
        if _dialog_box_items(region_items):
            return region_items, img_np
        zoomed = dialog_box_zoom_items(img_np)
        if zoomed:
            region_items = sorted(region_items + zoomed,
                                  key=lambda x: x[1][1])
        return region_items, img_np

    def _walking(self, win, img=None, quick_verify=False, page=False):
        """人物是否仍在寻路。True = 禁止点屏（判定见 WalkGuard）。

        2026-11-11 用户实机：寻路中点屏幕中间会取消自动寻路，人物停下
        不再走。无帧可查（截窗失败/调用方无窗口）按未寻路放行：保持
        旧行为，防无坐标场景的剧情对话永不推进（模板/绿字守卫仍在）。
        背景动画导致像素差分误判「寻路中」时由 WalkGuard 的坐标 OCR
        复核兜底（2026-11-17 五庄观实机）。quick_verify 仅快速翻页用；
        page 为快速翻页逐页复查（已确认站定坐标单次读数放行，见
        WalkGuard.walking_page）。
        """
        if page:
            return self._walk.walking_page(win, img)
        return self._walk.walking(win, img, quick_verify=quick_verify)

    def try_dismiss(self, win, items, img_np, prefix="", img=None,
                    dialog_known=False):
        """满足全部守卫时点对话框文字行一次，返回是否已点击。

        dialog_known=True：调用方已确认标准对话框模板在场（如名望领取前
        门/任务自清理）——允许 region OCR 整区为空（连框外角色名都没读到）
        时直接进入盲帧 2x 放大补识，并省去重复模板匹配；默认 False 保持
        旧快速早退，避免 follow 无对话框轮询多付模板分。
        """
        import numpy as np
        if self.allow_dismiss is not None and not self.allow_dismiss():
            self._reset_dialog()
            return False
        dl, dt = task_tracker.DIALOG_REGION[0], task_tracker.DIALOG_REGION[1]
        region_items = [it for it in items
                        if it[2] >= 0.55 and it[1][0] >= dl and it[1][1] >= dt]
        if not region_items and not dialog_known:
            self._reset_dialog()
            return False
        # 已知对话文案只查对话框文字区（框内）：面板上方的 NPC 名字标签
        # 不算对话内容——千古一题凤姑娘的名字标签命中共用选项表的
        # 「凤姑娘」（玄枢轶闻），旧实现把剧情对话当成「选项未渲染的
        # 已知对话」永久拒点（2026-12-05 实机可乐可口 17:01:53 起 1 分钟
        # 无任何动作）。带选项对话的守卫仍由绿字选项行检测承担。
        if any(_dialog_text_present(_dialog_box_items(region_items), t)
               for t in self.known_texts):
            self._reset_dialog()
            return False
        if img_np is None:
            self._reset_dialog()
            return False
        if not dialog_known \
                and dialog_frame_score(img_np) < DIALOG_FRAME_THRESHOLD:
            self._reset_dialog()
            return False
        if green_option_row_present(img_np, region_items) \
                or green_option_row_present_px(np.asarray(img_np)):
            # 有绿字选项：不是无选项剧情对话。OCR 行判定之外补纯像素判定
            # （2026-12-18 客栈 13:07:55 实机：灵龟封印选项对话框「消耗灵气，
            # 破除封印」OCR 只读出说话人「长相思」一行，选项行漏检 → 被
            # 当成无选项剧情对话点屏幕中间（点选项对话框正文不被消费，
            # 穿透世界取消寻路、选项对话框被关掉）；任务卡在「根据逍遥散仙
            # 所示前去破除封印」空等 300s 才重走。像素判据零 OCR 依赖，
            # 选项行只要渲染出来就能拦住点屏）
            self._reset_dialog()
            return False
        # 换页快速放行（2026-11-28）：上次点屏时的文字区快照与本帧不同
        # = 新一页已渲染，上次点击已被对话框消费——不必再等 2 轮确认
        # （正常轮询链兜底时每页省 ~1 个轮询）。2 轮确认保留给「同一页
        # 未变化」的首帧（渲染过渡/点击未生效）与全新对话首屏。
        crop = _dialog_box_crop(img) if img is not None else None
        page_changed = False
        if crop is not None and self._click_crop is not None \
                and crop.shape == self._click_crop.shape:
            page_changed = float(np.abs(crop - self._click_crop).mean()) \
                >= STORY_FAST_CHANGE_EPS
        self.streak += 1
        if self.streak < 2 and not page_changed:
            return False
        now = time.time()
        if now - self.last_click_at \
                < (STORY_FAST_INTERVAL if page_changed else 1.0):
            return False
        click_pt, click_txt = _dialog_text_click_target(region_items)
        if click_pt is None:
            # 盲帧（框内无可确认文字行，含 OCR 只读到框外角色名/整区为空）：
            # 先重截新帧复核 + 框内 2x 放大补识：读出绿字选项=选项对话框，
            # 交回选项链不点屏；读出正文行=剧情页，按文字行推进；仍盲再
            # 交给下方站定/宽限判定。
            # 2026-12-25 名望领取前残留对话框反复超时教训：这一步不受
            # walking 门控——位置条背景动画令像素差分恒判「移动」（实测
            # 站定帧差 0.68~0.86 > 0.3），WalkGuard 坐标复核要 3s+1.2s，
            # 而 _claim_dialog_gate 每轮新建 dismisser 只给 8s，旧顺序
            # （walking 分支在前）让「呃……」这类区域 OCR 漏检、2x 补识
            # 才读出的短句页永远进不到放大补识，每轮空转到超时。放大
            # 识别出的文字行点击与正常 OCR 命中行一样由对话框消费，行走
            # 中同样安全（2026-12-04 实机）；仅「点屏幕中间」兜底仍须站定。
            fresh = self._fresh_blind_check(win)
            if fresh is not None:
                fitems, fimg_np = fresh
                if green_option_row_present(fimg_np, fitems) \
                        or green_option_row_present_px(np.asarray(fimg_np)):
                    self._reset_dialog()
                    return False  # 选项对话框：不点屏，交回选项处理链
                fpt, ftxt = _dialog_text_click_target(fitems)
                if fpt is not None:
                    click_pt, click_txt = fpt, ftxt
                    region_items = fitems
        walking = self._walking(win, img)
        if walking is True and click_pt is None:
            # 行走中且放大补识后仍无法确认正文位置：不点屏——中心点击
            # 穿透会取消自动寻路（2026-11-11 教训）；站定后进入下方
            # 盲帧宽限流程
            self._blind_since = None  # 站定后重新起算宽限
            if now - self._move_log_at >= STORY_MOVE_LOG_INTERVAL:
                self._move_log_at = now
                log(f"[{prefix}] 人物寻路中且无对话框文字区可点，"
                    f"暂不推进剧情对话", "INFO")
            return False
        if click_pt is None:
            # 站定仍盲：进宽限等待（转场/渲染过渡通常 1 拍内恢复），宽限
            # 到期才回退点屏幕中间（2026-12-22 客栈灵兔封印教训）。
            if self._blind_since is None:
                self._blind_since = now
            if now - self._blind_since < STORY_BLIND_CENTER_DELAY:
                return False
        else:
            self._blind_since = None
        self.last_click_at = now
        self.streak = 0
        self._blind_since = None
        if crop is None:
            crop = _dialog_box_crop(img)
        self._click_crop = crop
        # 日志打实际点击行（框内最宽行）；居中兜底时打最上方对话行
        txt = (click_txt or (region_items[0][0] if region_items else ""))[:20]
        if click_pt is not None:
            # 点对话框文字行：行走中也被对话框消费，不取消自动寻路
            # （2026-12-04 实机：剧情页点击后人物继续走）；目标限定在
            # 对话框面板内（框外浮字不点，2026-12-05 教训）
            log(f"[{prefix}] 检测到无选项剧情对话「{txt}」，点击对话框推进", "SYS")
            _click_dialog_text(win, click_pt, prefix=prefix)
        else:
            log(f"[{prefix}] 检测到无选项剧情对话「{txt}」，点击屏幕中间推进", "SYS")
            _click_screen_center(win, times=1, prefix=prefix)
        # 快速翻页（2026-11-27）：首次点屏后接管多页剧情——换页即点，
        # 出现绿字选项/对话框关闭/页面不再变化即停（像素判据零 OCR）。
        # 行走中不跑：翻页复用首页点坐标，各页文字行数不同，点可能落到
        # 行间/框外（穿透点屏取消寻路）；交回正常轮询链逐页 OCR 后按
        # 各自文字行中心点。站定路径保持原快速翻页。
        # 仅确认点中文字行时启动：中心点击兜底（OCR 盲帧，可能是选项
        # 对话框/过渡帧）不跑——否则会把过渡/关闭帧当换页再补点多次
        # （2026-12-22 客栈灵兔封印：连点 3 次、选项对话框被关掉）。
        try:
            if walking is False and click_pt is not None:
                self._fast_advance(win, prefix=prefix, img=img)
        except Exception as e:  # 快速翻页异常不影响正常轮询路径
            log(f"[{prefix}] 剧情对话快速翻页异常: {e}", "WARN")
        return True

    def _wait_stable_page(self, win, max_seconds=2.0, prev_crop=None):
        """等对话框文字区稳定（连续两帧近似相等）后返回该帧。

        换页过程有淡出/淡入过渡帧，直接比对会把过渡帧当成新页提前点屏；
        稳定后才做选项行判定与点屏。超时返回最后一帧（交调用方判定）。
        prev_crop：调用方已裁的换页首帧文字区（复用为稳定比对基线，
        省一次截图 + 0.12s 轮询）。
        """
        import numpy as np
        prev = prev_crop
        frame = None
        deadline = time.time() + max_seconds
        while time.time() < deadline:
            time.sleep(STORY_FAST_INTERVAL)
            frame = win.capture(force_activate=False)
            if frame is None:
                continue
            crop = _dialog_box_crop(frame)
            if crop is None:
                return frame
            if prev is not None and prev.shape == crop.shape \
                    and float(np.abs(crop - prev).mean()) < STORY_FAST_CHANGE_EPS:
                return frame
            prev = crop
        return frame

    def _fast_advance(self, win, prefix="", img=None):
        """首次点屏后的连续翻页（像素换页判据 + 逐页站定复查）。返回翻过的页数。

        每轮：截帧 → 对话框模板在场？→ 文字区相对上次点击时的快照是否
        变化（新一页渲染）→ 等页面稳定 → 无绿字选项行则点屏并更新快照。
        稳定帧回到快照（差异是瞬时浮层——「获得 xx 经验」飘字等自动
        消失的提示，2026-12-05 用户实报）不算换页、不点屏，继续等真
        换页；文字区只取面板内侧（DIALOG_BOX_REGION），行走画面变化
        不再击穿换页判据。对话框关闭/绿字选项页/页面不再变化（末页或
        点击未生效）即停，交回正常轮询链（其 2 轮确认与 1s 间隔兜底）。
        人物寻路中点屏会取消寻路（2026-11-11 用户实机），每页点击前
        复用 WalkGuard 复查。背景动画场景的像素「移动」误判由逐页复查
        （walking_page）兜底：已确认站定坐标按单次坐标读数放行，不等
        两次读数 1.2s 间隔（2026-12-03 300环实测每页 2~3s 的主要成本）；
        真寻路仍等满 STORY_FAST_WALK_WAIT 后交回正常链。
        点击后不等固定时延：换页由本循环 0.12s 轮询直接检测（settle=0）。
        """
        import numpy as np
        if img is None:
            img = win.capture(force_activate=False)
        snapshot = _dialog_box_crop(img)
        if snapshot is None:
            return 0
        started = time.time()
        pages = 0
        deadline = started + STORY_FAST_MAX_SECONDS
        last_click = started
        walk_since = None   # 换页后连续判「移动」的起点（None=本页未判移动）
        awaited = False     # 当前新页已做过稳定性等待（寻路等待期不重复付）
        while time.time() < deadline and pages < STORY_FAST_MAX_PAGES:
            app_utils.raise_if_aborted()
            time.sleep(STORY_FAST_INTERVAL)
            frame = win.capture(force_activate=False)
            if frame is None:
                continue
            if dialog_frame_score(frame) < DIALOG_FRAME_THRESHOLD:
                self._click_crop = None  # 对话框已关闭（末页点击生效）
                break
            crop = _dialog_box_crop(frame)
            if crop is None:
                break
            if float(np.abs(crop - snapshot).mean()) < STORY_FAST_CHANGE_EPS:
                if walk_since is not None:
                    # 换页后又判移动且页面未再变：等坐标复核或时限
                    if time.time() - walk_since >= STORY_FAST_WALK_WAIT:
                        break
                elif time.time() - last_click > STORY_FAST_PAGE_TIMEOUT:
                    break  # 点击后页面不再变化：交回正常轮询链
                continue
            if not awaited:
                # 页面变化：等稳定帧（跳过淡出/淡入过渡）再判定与点屏
                # （换页首帧文字区复用为稳定基线，省一次截图+轮询）
                frame = self._wait_stable_page(win, prev_crop=crop)
                awaited = True
                if frame is None:
                    break
                if dialog_frame_score(frame) < DIALOG_FRAME_THRESHOLD:
                    self._click_crop = None
                    break
                if green_option_row_present_px(np.asarray(frame)):
                    break  # 绿字选项页：交回正常对话链点击选项
                stable = _dialog_box_crop(frame)
                if stable is not None and snapshot is not None \
                        and stable.shape == snapshot.shape \
                        and float(np.abs(stable - snapshot).mean()) \
                        < STORY_FAST_CHANGE_EPS:
                    # 稳定后回到原页：之前的差异是瞬时浮层（「获得 xx
                    # 经验」飘字等自动消失的提示），不是换页——不点，
                    # 继续等真换页（2026-12-05 用户实报：会被当成换页
                    # 多点一次）
                    awaited = False
                    continue
            if self._walking(win, frame, page=True):
                # 点屏会取消寻路：等待（多为背景动画误判，坐标复核放行）
                if walk_since is None:
                    walk_since = time.time()
                elif time.time() - walk_since >= STORY_FAST_WALK_WAIT:
                    break
                continue
            walk_since = None
            self.last_click_at = time.time()
            _click_screen_center(win, times=1, prefix=prefix, settle=0)
            new_snapshot = _dialog_box_crop(frame)
            if new_snapshot is not None:
                snapshot = new_snapshot
                self._click_crop = new_snapshot
            awaited = False
            pages += 1
            last_click = time.time()
        if pages >= 2:
            elapsed = time.time() - started
            log(f"[{prefix}] 剧情对话快速翻页：连续推进 {pages} 页"
                f"（{elapsed:.1f}s，页均 {elapsed / pages:.1f}s）", "SYS")
        return pages


def verify_dialog_detect(win, extra_score=None, extra_threshold=0.8,
                         extra_label=""):
    """诊断-测试对话框识别：单帧模板判定对话框在场 + 对话区 OCR 计时。

    只读不点击（任务运行中也可用）；有/无对话框场景各点一次，
    对照日志中的模板分数/耗时与 OCR 耗时。返回 (是否成功, 描述)。

    extra_score：可选的附加模板评分回调 (BGR 帧) → float，用于诊断
    标准对话框之外的补充门（如客栈奇遇横幅）。由调用方注入而不是本
    模块反向导入任务模块（任务隔离规则：通用模块不得依赖任务）。
    extra_threshold / extra_label：附加模板的判定阈值与日志标签。
    """
    import cv2
    import numpy as np
    img = win.capture(force_activate=False)
    if img is None:
        return False, "窗口截图失败"
    frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    t0 = time.time()
    score, pt = game_map.best_match_np(frame, DIALOG_FRAME_ICON,
                                       region=DIALOG_FRAME_BAND)
    t_match = time.time() - t0
    hit = score >= DIALOG_FRAME_THRESHOLD
    # 附加模板（标准对话框之外的补充门，供真机标定；评分失败不影响
    # 本诊断）。分数由调用方注入的 extra_score 计算。
    extra_value = None
    t_extra = 0.0
    if extra_score is not None:
        try:
            t0 = time.time()
            extra_value = extra_score(frame)
            t_extra = time.time() - t0
        except Exception:
            pass
    t0 = time.time()
    items, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
    t_ocr = time.time() - t0
    lines = [t for t, _, s in items if s >= 0.55][:5]
    log(f"[诊断] 对话框模板: 分数 {score:.3f}（阈值 {DIALOG_FRAME_THRESHOLD}）"
        f"{' 命中' if hit else ' 未命中'} @ ({pt[0]},{pt[1]})，"
        f"匹配耗时 {t_match * 1000:.0f}ms", "SYS")
    if extra_value is not None:
        extra_hit = extra_value >= extra_threshold
        label = extra_label or "附加"
        log(f"[诊断] {label}模板: 分数 {extra_value:.3f}"
            f"（阈值 {extra_threshold}）"
            f"{' 命中' if extra_hit else ' 未命中'}，"
            f"匹配耗时 {t_extra * 1000:.0f}ms", "SYS")
    log(f"[诊断] 对话区 OCR: 耗时 {t_ocr * 1000:.0f}ms，"
        f"文案 {lines or '(无)'}", "SYS")
    desc = (f"模板分数 {score:.3f}（{'命中' if hit else '未命中'}），"
            f"匹配 {t_match * 1000:.0f}ms / OCR {t_ocr * 1000:.0f}ms")
    if extra_value is not None:
        desc += f"；{(extra_label or '附加')}模板 {extra_value:.3f}"
    return True, desc


# ---- 任务结束自清理（2026-11-28 用户需求） ----
# 任务次数达到上限后 run_loop 直接返回，可能把本任务的对话框/奇遇弹窗/
# 打开的面板留在屏幕上（用户实报：10 次客栈做完接 100 次修罗，残留
# 对话框/奇遇挡住灵兽村领取按钮模板 → 领取失败）。任务正常结束后由
# app.task_registry 调用本函数做「自清理」：先跑任务专属残留处理器
# （extra_cleaners，如客栈奇遇横幅），再推平标准对话框，最后关地图/
# 物品栏。任务异常/会话中止路径不调用（用户接管或顶号后不得再点游戏）。
#
# 边界：带绿字选项的对话框**不自动选择**——错选「取消任务」等选项会
# 把下一任务的前置状态搞坏；只记 WARN 交给下一任务或人工。战斗中不
# 点击（战斗 UI 的模板匹配与点屏会干扰战斗线程）。标准对话框复用
# StoryDialogDismisser 的全套守卫（人物站定、绿字选项行、已知文案），
# 满足 CLAUDE.md 规则 13「点屏推进必须先确认人物站定」。
CLEAN_MAX_SECONDS = 20.0        # 总时限（多屏剧情快速翻页可能占数秒）
CLEAN_POLL_INTERVAL = 0.5       # 无残留时的复查间隔
CLEAN_ACTION_INTERVAL = 0.3     # 处理动作后的复查间隔
# 连续干净帧确认数（约 1.5s 观察窗）：奇遇/完成弹窗可能在任务结束帧
# 之后才渲染（用户实报的客栈残留即任务追踪消失后才出现），单帧干净
# 不足以宣告清理完成。
CLEAN_QUIET_STREAK = 3
CLEAN_OPTION_STUCK_LIMIT = 2    # 选项对话框连续命中上限（不自动选择，早退）
CLEAN_EXTRA_STUCK_LIMIT = 4     # 同一任务钩子连续报告残留上限（防反复 OCR/点击刷屏）


def _clean_panel_open(frame_bgr):
    """当前帧上待清理的场景面板名（小地图/世界地图/物品栏），无则空串。

    与 close_scene_panels 的关闭范围一致；给予/队伍面板没有安全的通用
    关闭通道，不在通用自清理内（由任务侧钩子处理）。
    """
    if bag.bag_open_on_frame(frame_bgr):
        return "物品栏"
    if game_map.match_frame_np(frame_bgr, game_map.MINI_MAP_OPEN_ICON,
                               region=game_map.MINI_MAP_REGION) is not None:
        return "小地图"
    if game_map.match_frame_np(frame_bgr, game_map.WORLD_MAP_OPEN_ICON) is not None:
        return "世界地图"
    return ""


def clean_task_leftovers(win, prefix="", extra_cleaners=()):
    """任务结束自清理：清掉本任务可能遗留的对话框/弹窗/场景面板。

    由 app.task_registry.run_task_mode 在本任务主循环正常返回后调用。
    extra_cleaners：任务专属残留处理器 [(标签, callable(win) -> bool)]，
    返回 True = 本帧检测到并已尝试处理（下一轮复查；如客栈奇遇弹窗、
    名望面板）。返回 (是否已清理干净, 描述)。

    每轮单帧判定（PIL 帧供模板/OCR，BGR 同帧判面板）：任务专属残留 →
    标准对话框 → 场景面板；连续 CLEAN_QUIET_STREAK 帧无任何残留才算
    干净（面板/弹窗可能在任务结束帧后才渲染）。选项对话框连续命中
    CLEAN_OPTION_STUCK_LIMIT 轮即早退，不自动选择（见上方边界说明）。
    """
    import cv2
    import numpy as np
    from . import battle, tab_group  # 函数内导入：battle 顶层依赖本模块（循环）

    tag = f"[{prefix}] " if prefix else ""
    where = f"[{prefix}]" if prefix else ""
    dismisser = StoryDialogDismisser()
    deadline = time.time() + CLEAN_MAX_SECONDS
    cleaned = []
    quiet = 0
    option_stuck = 0
    extra_stuck = {}
    last_note = ""
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(CLEAN_POLL_INTERVAL)
            continue
        if battle.is_in_battle_frame(img):
            return False, "战斗中，跳过自清理"
        if app_utils.session_abort_reason():
            return False, "会话已中止，自清理停止"
        # 组号模式：屏幕不是队长 Tab（pass 中/用户手动切走）时不点击——
        # 队员屏的对话框/面板不是本任务的，误点会操作到队员（2026-11-13
        # 同款归属门控，见 tab_group.on_leader_screen）。
        if not tab_group.on_leader_screen(win):
            return False, "当前不是队长 Tab（组号 pass/手动切换），跳过自清理"
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        busy = False
        # 1) 任务专属残留（无标准边框/无通用关闭通道，模板由任务侧提供）
        for label, cleaner in extra_cleaners:
            try:
                handled = cleaner(win)
            except Exception as e:  # noqa: BLE001 —— 单个处理器失败不阻断清理
                log(f"{tag}自清理[{label}]异常: {e}", "WARN")
                continue
            if not handled:
                extra_stuck[label] = 0
                continue
            busy = True
            cleaned.append(label)
            last_note = f"{label}已处理"
            extra_stuck[label] = extra_stuck.get(label, 0) + 1
            if extra_stuck[label] >= CLEAN_EXTRA_STUCK_LIMIT:
                # 钩子反复报告同一残留（如奇遇选项无法定位）：停止重试，
                # 避免反复 OCR/点击刷屏；交下一任务或人工处理。
                return False, f"{label}持续残留（已尝试 {extra_stuck[label]} 轮）"
        # 2) 标准对话框（模板命中才 OCR；无选项剧情对话点屏推进）
        if not busy and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            busy = True
            items, img_np = game_map.ocr_regions(
                img, (task_tracker.DIALOG_REGION,))
            if abort_if_kicked(items, where):
                return False, "会话中止（顶号），自清理停止"
            dl, dt = task_tracker.DIALOG_REGION[0], task_tracker.DIALOG_REGION[1]
            region_items = [it for it in items
                            if it[2] >= 0.55 and it[1][0] >= dl
                            and it[1][1] >= dt]
            if green_option_row_present(img_np, region_items) \
                    or green_option_row_present_px(np.asarray(img_np)):
                option_stuck += 1
                txt = "/".join(str(it[0])[:16] for it in region_items[:3])
                last_note = f"残留选项对话框（{txt}），不自动选择"
                log(f"{tag}自清理：{last_note}，交下一任务/人工处理", "WARN")
                if option_stuck >= CLEAN_OPTION_STUCK_LIMIT:
                    return False, last_note
            else:
                option_stuck = 0
                if dismisser.try_dismiss(win, items, img_np,
                                         prefix=prefix, img=img,
                                         dialog_known=True):
                    cleaned.append("对话框")
                    last_note = "对话框已推进"
                else:
                    last_note = "对话框在场，等待站定后推进"
        # 3) 场景面板（地图/物品栏）：无对话框时才动（模态会挡热键）
        if not busy:
            panel = _clean_panel_open(frame)
            if panel:
                busy = True
                close_scene_panels(win, prefix, quiet=True)
                cleaned.append(panel)
                last_note = f"{panel}已关闭"
        if busy:
            quiet = 0
            time.sleep(CLEAN_ACTION_INTERVAL)
            continue
        quiet += 1
        if quiet >= CLEAN_QUIET_STREAK:
            if cleaned:
                return True, "已清理：" + "、".join(dict.fromkeys(cleaned))
            return True, "无残留界面"
        time.sleep(CLEAN_POLL_INTERVAL)
    return False, f"自清理超时（{last_note or '界面持续变化'}）"
