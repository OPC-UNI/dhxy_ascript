"""人物/召唤兽血蓝条状态检测。

颜色检测基于窗口截图（win.capture / PrintWindow），坐标使用窗口相对坐标，
不受窗口位置移动与屏幕遮挡影响。

检测原理（实测确立）：血蓝条的填充色是随填充比例拉伸的渐变，
精确色值在不同状态下必然不同；而填充与空槽的边界有稳定的颜色跳变
（红/蓝 → 灰）。因此沿条中线扫描"填充色系"像素的右边缘即可得到
填充比例，不依赖精确色值。
"""
import numpy as np

from ..core.app_utils import log, human_click
from ..core.settings import load_thresholds, DEFAULT_THRESHOLD

# 各条区域（窗口相对坐标，用户提供）
CHAR_HP_RECT = [1264, 82, 1365, 96]    # 人物红条（HP）
CHAR_MP_RECT = [1264, 99, 1365, 113]   # 人物蓝条（MP）
BEAST_HP_RECT = [1115, 80, 1186, 92]   # 召唤兽红条（HP）
BEAST_MP_RECT = [1115, 95, 1186, 106]  # 召唤兽蓝条（MP）

BARS = [
    ("人物红条", CHAR_HP_RECT, "red", "char_hp"),
    ("人物蓝条", CHAR_MP_RECT, "blue", "char_mp"),
    ("召唤兽红条", BEAST_HP_RECT, "red", "beast_hp"),
    ("召唤兽蓝条", BEAST_MP_RECT, "blue", "beast_mp"),
]

# 填充色宽松判定参数
_FILL_MIN_BRIGHT = 80   # 主通道最低亮度
_FILL_DOMINANCE = 30    # 主通道须高出其他通道的差值（蓝条对 G 通道放宽到 10）

# 最近一次 check_all_bars 的紧凑摘要（供调试悬浮层显示），
# 格式如 "人 98/66 兽 99/99"（未检测到填充记 -）
_last_bars = ""

# 血蓝条矩形按 1378x831 窗口标定；截帧尺寸不符（窗口被缩放/最小化恢复
# 过渡帧等）时坐标全部失效：跳过检测，既防越界打死任务线程，也防右键
# 点到错误位置（2026-12-30 实机 462339810：13:48 窗口重开瞬间截帧
# 1036 宽，_scan_fill_edge 越界 IndexError 打死任务线程）
_CALIBRATED_FRAME_SIZE = (1378, 831)
_last_size_warn = None  # 上次告警的尺寸（同尺寸只告警一次，恢复即复位）


def last_summary():
    """最近一次血蓝检测的紧凑摘要（调试悬浮层用），未检测过返回空串。"""
    return _last_bars


def _frame_size_ok(img_np):
    """截帧尺寸是否与血蓝条标定窗口一致（不符时拒绝扫描/点击）。"""
    global _last_size_warn
    h, w = img_np.shape[:2]
    if (w, h) == _CALIBRATED_FRAME_SIZE:
        _last_size_warn = None
        return True
    if _last_size_warn != (w, h):
        _last_size_warn = (w, h)
        log(f"[血蓝] 截帧尺寸 {w}x{h} 与标定窗口 "
            f"{_CALIBRATED_FRAME_SIZE[0]}x{_CALIBRATED_FRAME_SIZE[1]} 不符"
            f"（窗口被缩放/过渡帧？），跳过血蓝检测", "WARN")
    return False


def beast_below_threshold(win):
    """召唤兽红条/蓝条是否低于阈值（自动巫医的前置条件）。

    只读检查（不触发右键回满）；空条（召唤兽未出战）返回 False——
    无召唤兽可医。阈值取通用设置的血蓝阈值（与 check_all_bars 一致）。
    """
    thresholds = load_thresholds()
    img = win.capture(force_activate=False)
    if img is None:
        return False
    img_np = np.asarray(img)
    if not _frame_size_ok(img_np):
        return False
    for label, rect, mode, key in BARS:
        if key not in ("beast_hp", "beast_mp"):
            continue
        threshold = thresholds.get(key, DEFAULT_THRESHOLD)
        pct, low = _scan_bar(img_np, rect, mode, threshold)
        if pct is not None and low:
            return True
    return False


def _is_fill_pixel(c, color_mode):
    """判断像素是否属于填充色系（红/蓝）。"""
    red, green, blue = int(c[0]), int(c[1]), int(c[2])
    if color_mode == "blue":
        return (blue > _FILL_MIN_BRIGHT and blue > red + _FILL_DOMINANCE
                and blue > green + 10)
    return (red > _FILL_MIN_BRIGHT and red > green + _FILL_DOMINANCE
            and red > blue + _FILL_DOMINANCE)


def _scan_fill_edge(img_np, rect, color_mode):
    """沿条中线扫描填充右边缘（填充色 → 空槽跳变点）。

    连续 3 个非填充像素视为填充结束（抗锯齿容错）。
    返回填充边缘 x 或 None（无填充=空条/不可见；矩形越出帧范围也按
    不可见处理，防截帧尺寸不符时 IndexError）。
    """
    l, t, r, b = rect
    h, w = img_np.shape[:2]
    if l < 0 or t < 0 or r > w or b > h or r <= l or b <= t:
        return None
    y = (t + b) // 2
    edge = None
    gray_run = 0
    for x in range(l, r):
        if _is_fill_pixel(img_np[y, x], color_mode):
            edge = x
            gray_run = 0
        else:
            gray_run += 1
            if gray_run >= 3 and edge is not None:
                break
    return edge


def _scan_bar(img_np, rect, color_mode, threshold):
    """帧内检测单条血蓝条，返回 (百分比或 None, 是否低于阈值)。

    无填充（空条/未召唤）时百分比为 None。
    """
    edge = _scan_fill_edge(img_np, rect, color_mode)
    if edge is None:
        return None, True
    left, _t, right, _b = rect
    pct = (edge - left) / (right - left)
    return pct, pct < threshold / 100


def check_all_bars(win):
    """检测全部血蓝条：低于阈值时右键对应条回满。

    单帧检测：4 条共用一次截图（原先每条各自截窗 4 次，且默认
    带激活抢前台焦点）；像素扫描逻辑与阈值不变。
    日志合并：正常时一行摘要（原先每场战斗 4 行 INFO），
    仅未检测到填充/低于阈值/回满动作单独输出。
    """
    global _last_bars
    thresholds = load_thresholds()
    img = win.capture(force_activate=False)
    if img is None:
        log("[血蓝] 窗口截图失败，跳过检测", "WARN")
        return
    img_np = np.asarray(img)
    if not _frame_size_ok(img_np):
        return
    parts = []
    problems = []  # (label, rect, pct 或 None, threshold)
    pct_map = {}
    for label, rect, mode, key in BARS:
        threshold = thresholds.get(key, DEFAULT_THRESHOLD)
        pct, low = _scan_bar(img_np, rect, mode, threshold)
        pct_map[key] = pct
        if pct is None:
            parts.append(f"{label}空")
            problems.append((label, rect, None, threshold))
            continue
        parts.append(f"{label}{pct * 100:.0f}%")
        if low:
            problems.append((label, rect, pct, threshold))
    log(f"[血蓝] {' '.join(parts)}", "INFO")
    # 悬浮层紧凑摘要：人 98/66 兽 99/99（未检测到填充记 -）
    def _p(key):
        v = pct_map.get(key)
        return "-" if v is None else f"{v * 100:.0f}"
    _last_bars = f"人 {_p('char_hp')}/{_p('char_mp')} 兽 {_p('beast_hp')}/{_p('beast_mp')}"
    for label, rect, pct, threshold in problems:
        if pct is None:
            log(f"[血蓝] {label}: 未检测到填充（空条或召唤兽未出战）", "WARN")
            continue
        # 低于阈值是自动回满的正常触发条件，不是异常：用 INFO 记录
        log(f"[血蓝] {label}: {pct * 100:.0f}%（低于{threshold}%）", "INFO")
        # 低于阈值：移动到条中心右键回满
        cx = (rect[0] + rect[2]) // 2
        cy = (rect[1] + rect[3]) // 2
        human_click(win, cx, cy, button="secondary")
        log(f"[血蓝] {label} 已右键回满（{pct * 100:.0f}% → 待恢复）", "SYS")
