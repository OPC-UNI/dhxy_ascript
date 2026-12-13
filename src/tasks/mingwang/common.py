"""名望任务共享能力（2026-12-13 从 tasks/mingwang.py 拆出）。

只承担多个名望子任务共用的底层能力：追踪签名/共享帧/位置读取、绿字
链接定位与颜色判定、无选项对话框推进、任务储物格物品使用。函数体
逐字节沿用原实现（重构纪律：不改时序/阈值/轮询顺序）。
"""
import time

import cv2
import numpy as np

from ...core.app_utils import log, human_click, norm_text
from ...core import app_utils
from ...device import map as game_map
from ...device.map import bgr_frame as _bgr_frame
from ...device import task_tracker
from ...device import bag
from ...device.dialog_common import (_click_dialog_text,
                                     _click_screen_center,
                                     _dialog_text_click_point,
                                     dialog_frame_score,
                                     green_option_row_present,
                                     WalkGuard,
                                     DIALOG_FRAME_THRESHOLD)

# 任务储物格物品查找/使用默认参数（原 SEAL_ITEM_THRESHOLD/FIND_TIMEOUT；
# 唤风符/灵力镐/传音石/偷丹葫芦各调用方均显式传值，默认只作兜底）。
TASK_ITEM_THRESHOLD = 0.8
TASK_ITEM_FIND_TIMEOUT = 10.0
# 任务模式名（控制面板任务次数配置键 / 当天进度持久化键）
TASK_MODE = "名望"
# 任务追踪标题（后续跟踪流程用；本阶段不读取追踪面板）
TASK_TITLE = "山河名望"


# 到达后对话框自动推进（用户 2026-11-10 实测：到达封印点后屏幕中间出现
# 无绿字选项的对话框，story 兜底因「已知对话表」抑制不点、用符等待被
# 阻塞 65s，须人工点屏才继续）：到达/切换链接遇对话框时，若对话区连续
# SEAL_DIALOG_ADVANCE_POLLS 次无绿字选项，主动点屏幕中间推进（≈2s，
# 留足选项渲染时间；有绿字选项时由选项表处理，不点屏）。点屏前须确认
# 人物站定（MoveWatch 位置文字区像素比对，同剧情点屏的寻路保护）——
# 寻路中点屏幕中间会取消自动寻路，人物停在半路（2026-11-17 实机）。
SEAL_DIALOG_ADVANCE_POLLS = 4           # 无绿字选项连续轮询数（约 2s）
SEAL_DIALOG_ADVANCE_INTERVAL = 1.0      # 点屏推进最小间隔（秒）
SEAL_MOVE_LOG_INTERVAL = 5.0            # 寻路中点屏抑制日志限频（秒）


_seal_dlg_streak = 0        # 到达后无绿字选项对话框连续轮询数
_seal_dlg_click_at = 0.0    # 上次点屏推进时间（冷却）


_seal_walk_guard = WalkGuard()  # 点屏推进的寻路保护（像素 + 坐标 OCR 复核）
_seal_move_log_at = 0.0     # 寻路中点屏抑制日志限频时间


# extras 链共享帧缓存（同五倍显形镜的 extras 帧复用做法）：follow 每轮询调一次
# extras，本处理器按 id(items) 共享一帧，位置 OCR/对话框模板检测免重复截窗
_SEAL_POS_UNSET = object()
_seal_frame_key = None
_seal_frame_rgb = None
_seal_frame_bgr = None
_seal_frame_pos = _SEAL_POS_UNSET


def _seal_frame(win, items):
    """extras 链共享帧（按 id(items) 缓存），返回 (RGB, BGR) numpy 帧。

    同五倍显形镜的 extras 帧复用：follow 每轮询调一次 extras，本处理器需要整帧
    读取地图坐标/对话框模板（OCR 掩码帧无位置区），按 items 对象 id
    缓存避免同轮询重复截窗（性能规则 1：每轮询只截一帧）。
    """
    global _seal_frame_key, _seal_frame_rgb, _seal_frame_bgr, _seal_frame_pos
    key = id(items)
    if _seal_frame_key != key:
        img = win.capture(force_activate=False)
        _seal_frame_key = key
        _seal_frame_pos = _SEAL_POS_UNSET
        if img is None:
            _seal_frame_rgb = _seal_frame_bgr = None
        else:
            _seal_frame_rgb = np.asarray(img)[:, :, :3]
            _seal_frame_bgr = cv2.cvtColor(_seal_frame_rgb,
                                           cv2.COLOR_RGB2BGR)
    return _seal_frame_rgb, _seal_frame_bgr


def _seal_pos(win, items):
    """当前轮询共享帧上的位置读取（结果按帧缓存，None 也缓存）。"""
    global _seal_frame_pos
    rgb, _ = _seal_frame(win, items)
    if _seal_frame_pos is not _SEAL_POS_UNSET:
        return _seal_frame_pos
    _seal_frame_pos = (None if rgb is None
                       else game_map.read_map_position(win, img=rgb))
    return _seal_frame_pos


def _seal_sig(items):
    """追踪面板文案签名（只取面板左列，排除对话框/浮字；抗 OCR 拆行）。"""
    return "".join(norm_text(t) for t, r, s in items
                   if s >= 0.55 and r[0] < task_tracker.PANEL_MAX_X)


def _seal_underline_point(img_np, rect, x):
    """在 OCR 行框底附近找距近似 x 最近的亮绿下划线段，返回点击点。

    通用能力已下沉 task_tracker.underline_point（2026-11-17 星魂归位
    复用同一「一行多个绿字链接按 x 定位」需求）；本函数保留为任务侧
    调用名，行为不变。
    """
    return task_tracker.underline_point(img_np, rect, x)


def _seal_link_point(items, img_np, keyword):
    """定位追踪面板含 keyword 的绿字链接，返回点击点或 None。

    keyword 可为字符串或关键词元组（OCR 形近字别名，如 木藏/水藏）；
    文本内字符位置按比例映射（中文等宽渲染，误差 <1 字宽），再由
    _seal_underline_point 在下划线带内吸附到实际链接段。关键词可
    ＜链接全名（如「木藏」——「木藏之位」常被 OCR 拆到两行）。
    """
    keywords = (keyword,) if isinstance(keyword, str) else tuple(keyword)
    for txt, rect, score in items:
        if score < 0.55:
            continue
        kw = next((k for k in keywords if k in txt), None)
        if kw is None:
            continue
        n = max(1, len(txt))
        idx = txt.find(kw)
        frac = (idx + len(kw) / 2.0) / n
        x = rect[0] + (rect[2] - rect[0]) * frac
        pt = _seal_underline_point(img_np, rect, x)
        if pt is not None:
            return pt
        return int(x), rect[3] - 2
    return None


def _seal_link_color(items, img_np, keyword):
    """判定追踪面板链接当前颜色：'red'（已完成）/ 'green' / None。

    用户 2026-11-10 实测：封印点用符后链接由亮绿变红（可能立刻、也
    可能战斗结束后变红），红=该点完成，须去点下一个链接；任务整体
    消失才是完成。游戏链接颜色为纯色（亮绿 (0,255,0) / 红 (255,0,0)），
    按文本内字符位置比例定位关键词区域，统计红/绿像素主导色。
    keyword 支持字符串或关键词元组（木藏/水藏 等 OCR 形近字）。
    """
    keywords = (keyword,) if isinstance(keyword, str) else tuple(keyword)
    for txt, rect, score in items:
        if score < 0.55:
            continue
        kw = next((k for k in keywords if k in txt), None)
        if kw is None:
            continue
        n = max(1, len(txt))
        idx = txt.find(kw)
        w = rect[2] - rect[0]
        pad = w / n * 0.5  # 半字宽余量（覆盖字形边缘，不侵入相邻链接）
        x0 = rect[0] + w * idx / n - pad
        x1 = rect[0] + w * (idx + len(kw)) / n + pad
        y0 = max(0, rect[1])
        y1 = min(img_np.shape[0], rect[3] + 8)  # 含下划线带
        l, r = max(0, int(x0)), min(img_np.shape[1], int(x1))
        if r <= l or y1 <= y0:
            continue
        region = img_np[y0:y1, l:r].astype(int)
        if region.size == 0:
            continue
        red = int(((region[:, :, 0] >= 150)
                   & (region[:, :, 0] - region[:, :, 1] >= 40)
                   & (region[:, :, 0] - region[:, :, 2] >= 40)).sum())
        green = int(((region[:, :, 1] >= 150)
                     & (region[:, :, 1] - region[:, :, 0] >= 40)
                     & (region[:, :, 1] - region[:, :, 2] >= 40)).sum())
        if red >= 8 and red > green:
            return "red"
        if green >= 8 and green > red:
            return "green"
        return None
    return None


def _find_task_item(win, icon, label, threshold=TASK_ITEM_THRESHOLD,
                    timeout=TASK_ITEM_FIND_TIMEOUT):
    """在已打开的任务储物格中查找指定物品，返回 (pt 或 None, 描述)。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.4)
            continue
        pt = game_map.match_frame_np(_bgr_frame(img), icon,
                                     threshold=threshold)
        if pt is not None:
            return pt, f"已在任务储物格中找到{label}"
        time.sleep(0.4)
    return None, f"任务储物格中未找到{label}"


def _close_bag_quiet(win):
    """尽力关闭背包（失败仅日志，不阻断流程）。"""
    try:
        ok, info = bag.close_bag(win)
        if ok:
            log(f"[名望] {info}", "INFO")
        else:
            log(f"[名望] 背包关闭失败: {info}", "WARN")
    except Exception as e:  # 关闭异常不影响用符结果判定
        log(f"[名望] 背包关闭异常: {e}", "WARN")


def _use_task_item(win, icon, label, threshold=TASK_ITEM_THRESHOLD,
                   find_timeout=TASK_ITEM_FIND_TIMEOUT):
    """打开任务储物格并右键使用指定物品，返回 (是否成功, 描述)。

    用户 2026-11-10 流程：打开背包 → 任务储物格（与修罗回城符同格，
    通用能力在 bag.open_task_box，不引用其他任务模块）→ 识别物品
    图标 → 右键使用。整段持背包锁（与其他背包流程互斥，防点击交错）。
    使用前若标准对话框在场则跳过（对话框遮住背包/右键落到对话上）。
    唤风符（五庄封印）与灵力镐（使用灵力镐）共用本实现。
    """
    img = win.capture(force_activate=False)
    if img is not None and dialog_frame_score(_bgr_frame(img)) \
            >= DIALOG_FRAME_THRESHOLD:
        return False, f"对话框在场，暂不使用{label}"
    with app_utils._BAG_LOCK:
        ok, info = bag.open_task_box(win, prefix="名望")
        if not ok:
            return False, info
        pt, finfo = _find_task_item(win, icon, label, threshold, find_timeout)
        if pt is None:
            _close_bag_quiet(win)
            return False, finfo
        if not bag.is_bag_open(win):
            return False, f"右键{label}前背包已被关闭，未使用"
        human_click(win, pt[0], pt[1], button="secondary")
        log(f"[名望] 已右键使用{label} @({pt[0]},{pt[1]})", "SYS")
        time.sleep(1.0)  # 等待使用生效（传送/战斗/任务完成）
        _close_bag_quiet(win)
    return True, f"已使用{label}"


def _seal_maybe_advance_dialog(win, items, img_np):
    """到达/切换链接时对话框无绿字选项 → 限次点对话框文字行推进。

    背景（2026-11-10 实机）：到达封印点后屏幕中间出现无选项对话，
    story 兜底因「已知对话表」抑制不点、用符等待被阻塞 65s，须人工
    点屏才继续。有绿字选项时不动（交给选项表）；连续 4 轮询（~2s）
    无绿字才点一次，多屏对话逐页推进（点击后计数清零）。
    点屏目标为对话框最宽文字行中心（_dialog_text_click_point）：
    2026-12-04 实机验证行走中左键点剧情对话文字行，对话推进且自动
    寻路继续（对话框消费点击）；固定屏幕中间可能落在文字行间/框外，
    穿透点击会取消寻路（2026-11-17 实机）。**行走中**：有文字行目标
    即照常推进；目标无法确认（单行碎片）时保持旧行为，站定后再点。
    返回 (是否无绿字选项剧情对话, 是否本帧点屏推进)。
    """
    global _seal_dlg_streak, _seal_dlg_click_at, _seal_move_log_at
    dl, dt = task_tracker.DIALOG_REGION[0], task_tracker.DIALOG_REGION[1]
    region_items = [it for it in items
                    if it[2] >= 0.55 and it[1][0] >= dl and it[1][1] >= dt]
    if not region_items:
        _seal_dlg_streak = 0
        return False, False
    if green_option_row_present(img_np, region_items):
        _seal_dlg_streak = 0  # 有绿字选项：交给选项表处理，不点屏
        return False, False
    _seal_dlg_streak += 1
    now = time.time()
    if _seal_dlg_streak < SEAL_DIALOG_ADVANCE_POLLS \
            or now - _seal_dlg_click_at < SEAL_DIALOG_ADVANCE_INTERVAL:
        return True, False
    click_pt = _dialog_text_click_point(region_items)
    if click_pt is None:
        # 无法确认文字行位置：旧保护——寻路中不点（穿透点击取消寻路）
        rgb, _bgr = _seal_frame(win, items)
        if rgb is not None and _seal_walk_guard.walking(win, img=rgb) is True:
            if now - _seal_move_log_at >= SEAL_MOVE_LOG_INTERVAL:
                _seal_move_log_at = now
                log("[名望] 五庄封印：人物寻路中且无对话框文字区可点，"
                    "暂不推进剧情对话", "INFO")
            return True, False
    _seal_dlg_streak = 0
    _seal_dlg_click_at = now
    if click_pt is not None:
        log("[名望] 五庄封印：对话无绿字选项，点击对话框推进", "SYS")
        _click_dialog_text(win, click_pt, prefix="名望")
    else:
        log("[名望] 五庄封印：对话无绿字选项，点击屏幕中间推进", "SYS")
        _click_screen_center(win, times=1, prefix="名望")
    return True, True


def _seal_dialog_blocking(win, items, img_np):
    """对话框在场判定（共享帧模板门）；无选项剧情对话由五庄封印独占推进。

    返回 (是否在场, 是否无绿字选项剧情对话)。无选项对话时调用方返回
    True 让引擎跳过剧情兜底——五庄封印的点屏推进与引擎 StoryDialog
    Dismisser 同帧命中同一对话会连点两下，第二下在对话关闭/渐隐帧落到
    世界把人带走，离开封印点后用符失败（2026-11-17 实机：最后一个
    对话被点两次）。有绿字选项的对话返回 (True, False)，交给选项表。
    """
    _rgb, bgr = _seal_frame(win, items)
    if bgr is None or dialog_frame_score(bgr) < DIALOG_FRAME_THRESHOLD:
        return False, False
    no_option, _clicked = _seal_maybe_advance_dialog(win, items, img_np)
    return True, no_option


def _bag_box_on_frame(win, items):
    """共享帧上检测背包是否打开（bag.bag_open_on_frame 双锚点）。

    对话框/任务追踪遮挡 bag_box 时 close_bag 会误报「背包未打开」而
    实际仍开着（用户 2026-11-10 / 2026-11-17 实测）；按帧检测再关是
    唯一可靠方式。bag_box 被追踪面板盖住时由背包右缘储物格按钮兜底
    （bag.bag_open_on_frame，通用能力在 bag.py）。
    """
    _rgb, bgr = _seal_frame(win, items)
    if bgr is None:
        return False
    return bag.bag_open_on_frame(bgr)


def reset_dialog_advance_state():
    """复位无选项对话框推进/寻路保护状态。

    原 `_reset_seal_state` 一并复位这些共享状态；拆包后由各子任务
    状态机复位时调用（行为不变）。
    """
    global _seal_dlg_streak, _seal_dlg_click_at, _seal_move_log_at
    _seal_dlg_streak = 0
    _seal_dlg_click_at = 0.0
    _seal_move_log_at = 0.0
    _seal_walk_guard.reset()
