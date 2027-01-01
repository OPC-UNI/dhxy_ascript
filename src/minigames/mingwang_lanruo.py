"""名望·兰若灯火（初级）：兰若寺大师姐 → 「清理灯笼」记忆霉污小游戏。

流程（2027-01-01 实机全流程标定，山水云烟-飘过小虎鱼）：
- 山河名望看板接取「兰若灯火」（初级，卡片描述「兰若寺的灯火中，多少魂灵
  的前世今生就此燃尽。」）→ 谛听台词「请少侠前去协助兰若寺大师姐。」
  （无选项，正文内嵌绿字链接，点屏推进，DIALOG_SKIP_TEXTS）→ 追踪
  「听从谛听的安排，前去协助兰若寺大师姐。」点绿字「兰若寺大师姐」自动
  寻路（长安 → 兰若寺(84,54)）到 NPC 处自动弹三选项对话「库存的灯笼都
  发霉了，得找人帮忙清理一下。」（为什么兰若寺的弟子都用灯笼呢？/谛听
  大人派我过来帮忙。/我只是路过，不关我事。）选「谛听大人派我过来帮忙。」
  （DIALOG_OPTION_MAP；第一项为纯剧情问答——选后只回一段「这些灯笼都是
  仿业火灯而制…」即关闭，需重新点链接再对话）→ 无选项台词「一批库存的
  灯笼无人看管，最近清点出来时都被湿气侵蚀了…劳烦少侠助我清理一下上面的
  霉污。」点屏推进（DIALOG_SKIP_TEXTS）→ 无选项台词「当少侠准备好时，
  就可以找我开始清理灯笼了。」点屏推进 → 追踪变为「协助兰若寺大师姐清理
  灯笼，至少需要清理3个灯笼哦。」
- 清理阶段：点追踪绿字「兰若寺大师姐」→ 两选项对话「少侠可以开始清理
  灯笼了吗。」（我已经准备好了。/我还得再准备一会儿。）选「我已经准备好
  了」（DIALOG_OPTION_MAP；点击后 arm 小游戏面板检测）→ 弹出卷轴小游戏
  面板（顶部「第 1 处霉污 剩余 15 秒」+「游戏即将开始！」+「游戏规则」
  覆盖层 +「开始」按钮）。
- 小游戏（复用 minigames/memory_dots 记忆点引擎，LANRUO profile 接入
  自定义霉污检测器）：
  - 点「开始」后灯笼上随机出现 3 处霉污（浅色花团贴图，约 34×34px），
    记忆阶段约 3 秒（底部提示「请记下霉污出现的顺序以及所在位置，3秒后
    霉污将深入灯笼消失无踪」），随后消失（淡出 ~0.2s）；
  - 点击阶段 15 秒倒计时（顶部「第 N 处霉污 剩余 X 秒」，底部提示「请
    找到被霉污的地方，点击一次让霉污浮现，再点击一次净化霉污！」）：
    每个点位点两下——第一下让霉污浮现（同位置重新检出花团），第二下
    净化（花团淡出消失；淡出约 0.35~0.7s）；
  - 本批 3 处全部净化后立即进入下一批（「第 2 处霉污」，新的 3 处霉污
    立即出现供记忆，新点位与上一批可能重合）；清完至少 3 个灯笼的霉污
    即任务完成；任一批 15 秒内未清完 = 失败：面板关闭，兰若寺大师姐
    无选项台词「呃，好像清理的不是很干净。」（点屏关闭）→ 追踪文案不变，
    点绿字「兰若寺大师姐」重新对话 → 选「我已经准备好了」重开一局。
- 霉污检测（非深色，复用 memory_dots 的深色黑点检测不可行；2027-01-01
  实机又验证暖色掩码不可行——花团贴图颜色随动画/光照漂移且贴近灯笼
  边缘时与卷轴米色纸边连成一片，第三处漏检导致整批清不完超时失败）：
  卷轴+灯笼 UI 跨会话逐像素静态（不同会话干净帧互差 max ≤26），以入库
  的干净灯笼裁片 mingwang_lanruo_lantern.png（检测区 (400,310)-(990,562)
  590×252，RGB PNG）为参考帧做像素差分：通道差最大值 >40 的连通域
  （3×3 开运算去噪 + 7×7 闭运算合并双花团），面积 300~8000、包围盒
  15~80px、长宽比 0.35~2.8、填充率 ≥0.2。2027-01-01 多帧实测：记忆/浮现/
  渐隐帧 3/3 点位命中（完整花团 900~1700px、bbox 40~55px；渐显首帧
  387~500px），干净/规则/失败对话/世界帧 0 误检。
  `sanbaihuan_chenai_topbar.png` 卷轴顶栏模板在本面板 0.998（世界帧
  ≤0.783）、`mingwang_chenjiuditu_kaishi.png` 开始按钮规则面板 1.000
  （游戏帧 ~0.29），与 300环擦拭古籍同款模板直接复用。
  净化点击后花团淡出需 ~0.35~0.7s（2027-01-01 实测 c_0_1 +0.35s 仍大块
  可见、+0.7s 消失），下一批新霉污在最后一下净化后 ~0.3s 内立即出现
  （memory_dots 换批种子逻辑接管）。

import 期零副作用；不 import tasks/*。
"""
import time
from pathlib import Path

import cv2
import numpy as np

from ..core.app_utils import log
from ..device.battle import is_in_battle
from ..device.map import bgr_frame as _bgr_frame
from . import memory_dots as _mem_minigame

# ---- 小游戏面板配置（memory_dots 引擎 profile）----
# 卷轴顶栏锚点/「开始」按钮模板与 300环擦拭古籍同款美术，实测分数见模块
# docstring；检测区/OCR 区为 2027-01-01 兰若灯火实机帧标定：
# - 顶部「第 N 处霉污 剩余 X 秒」OCR 框 (606,281)-(803,306)；
# - 底部两段提示 OCR 框 (501,592)-(901,614) / (501,594)-(890,612)；
# - 霉污检测区 (400,310,990,562)：灯笼椭圆内部。
LR_DETECT_REGION = (400, 310, 990, 562)
LR_REF_ICON = "mingwang_lanruo_lantern.png"      # 干净灯笼参考裁片（590x252）
LR_TOP_REGION = (560, 272, 840, 312)
LR_BOTTOM_REGION = (430, 585, 990, 625)
LR_PANEL_ICON = "sanbaihuan_chenai_topbar.png"   # 卷轴顶栏左段（184x54）
LR_PANEL_BAND = (340, 250, 640, 330)
LR_PANEL_THRESHOLD = 0.9                         # 面板 0.998 / 世界帧 ≤0.783
LR_START_ICON = "mingwang_chenjiuditu_kaishi.png"  # 「开始」按钮（115x25）
LR_START_BAND = (620, 450, 800, 530)
LR_START_THRESHOLD = 0.9                         # 规则面板 1.000 / 游戏帧 0.29

# ---- 霉污检测参数（相对参考帧像素差，2027-01-01 实机多帧标定）----
MOLD_DIFF_THRESHOLD = 40  # 通道差最大值阈值（干净帧/参考帧实测 max ≤26）
MOLD_MIN_AREA = 300       # 连通域面积下限（渐显首帧 387~500，完整 900~1700）
MOLD_MAX_AREA = 8000      # 面积上限（防整块画面变化误检）
MOLD_MIN_SIDE = 15        # 包围盒短边下限（实测花团 40~55px）
MOLD_MAX_SIDE = 80        # 包围盒长边上限
MOLD_ASPECT = (0.35, 2.8)  # 长宽比范围（双花团合并后略扁/略方）
MOLD_MIN_FILL = 0.2       # 连通域填充率下限（实测 0.47~0.73）
MOLD_VERIFY_HALF = 28     # 残留复检 ROI 半宽（同 memory_dots.VERIFY_HALF）
MOLD_VERIFY_MATCH_PX = 16  # 残留花团质心与目标点最大偏差（同 VERIFY_MATCH_PX）
_OPEN_KERNEL = np.ones((3, 3), np.uint8)
_CLOSE_KERNEL = np.ones((7, 7), np.uint8)
_mold_ref = None          # 参考帧 BGR 数组缓存（按模板文件 mtime 失效）
_mold_ref_mtime = None

# 入口对话/选项（DIALOG_OPTION_MAP 键值，2027-01-01 实机 OCR 原文）
LR_ARM_DIALOG = "少侠可以开始清理灯笼了吗"   # 清理阶段追踪绿字 → 该对话
LR_ARM_OPTION = "我已经准备好了"             # 选项（点击后 arm 小游戏检测）
LR_ARM_TIMEOUT = 60.0     # 点击选项后等待卷轴面板出现的时限（秒）
LR_CHECK_INTERVAL = 0.5   # extras 链窗口检测限频（秒）

_lr_armed_at = 0.0        # 入口选项点击时间；>0 且未超时=面板检测开启
_lr_last_check = 0.0      # 上次面板检测时间（限频）


def _reset_lanruo_state():
    """兰若灯火状态复位（新任务领取成功/跨任务防残留）。"""
    global _lr_armed_at, _lr_last_check
    _lr_armed_at = 0.0
    _lr_last_check = 0.0


def _arm_lanruo_check():
    """「我已经准备好了」选项被点击 → 开启卷轴小游戏面板检测（armed 门控）。"""
    global _lr_armed_at
    _lr_armed_at = time.time()
    log(f"[名望] 已点击兰若灯火「{LR_ARM_OPTION}」，开启清理灯笼小游戏"
        f"面板检测（{LR_ARM_TIMEOUT:.0f}s 内有效）", "SYS")


def _load_ref():
    """干净灯笼参考帧（BGR，与 bgr_frame 同序）；缺失/解码失败返回 None。"""
    global _mold_ref, _mold_ref_mtime
    from ascript.windows.system import R
    path = Path(R.img(LR_REF_ICON))
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    if _mold_ref is not None and _mold_ref_mtime == mtime:
        return _mold_ref
    ref = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8),
                       cv2.IMREAD_COLOR)
    if ref is None:
        return None
    _mold_ref_mtime = mtime
    _mold_ref = ref
    return ref


def _diff_blobs(sub_bgr, sub_ref):
    """检测区裁片相对参考帧的差异斑块，返回 [(cx, cy, area), ...] 裁片坐标。"""
    diff = np.abs(sub_bgr.astype(np.int16)
                  - sub_ref.astype(np.int16)).max(axis=2)
    mask = (diff > MOLD_DIFF_THRESHOLD).astype(np.uint8)
    if not mask.any():
        return []
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _OPEN_KERNEL)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, _CLOSE_KERNEL)
    n, _labels, stats, cents = cv2.connectedComponentsWithStats(
        mask, connectivity=8)
    out = []
    for i in range(1, n):
        w, h = int(stats[i, 2]), int(stats[i, 3])
        area = int(stats[i, 4])
        if area < MOLD_MIN_AREA or area > MOLD_MAX_AREA:
            continue
        if w < MOLD_MIN_SIDE or h < MOLD_MIN_SIDE \
                or w > MOLD_MAX_SIDE or h > MOLD_MAX_SIDE:
            continue
        if not MOLD_ASPECT[0] <= w / float(h) <= MOLD_ASPECT[1]:
            continue
        if area / float(w * h) < MOLD_MIN_FILL:
            continue
        out.append((float(cents[i][0]), float(cents[i][1]), float(area)))
    out.sort(key=lambda c: -c[2])
    return out


def find_molds(bgr, region=None):
    """霉污检测：返回 [(x, y, area), ...] 窗口相对坐标（无则 []）。"""
    ref = _load_ref()
    if ref is None:
        return []
    l, t, r, b = region or LR_DETECT_REGION
    h_img, w_img = bgr.shape[:2]
    l, t = max(0, int(l)), max(0, int(t))
    r, b = min(w_img, int(r)), min(h_img, int(b))
    if r - l < 8 or b - t < 8:
        return []
    rx, ry = l - LR_DETECT_REGION[0], t - LR_DETECT_REGION[1]
    rh, rw = ref.shape[:2]
    if rx < 0 or ry < 0 or rx + (r - l) > rw or ry + (b - t) > rh:
        return []
    sub_ref = ref[ry:ry + (b - t), rx:rx + (r - l)]
    blobs = _diff_blobs(bgr[t:b, l:r], sub_ref)
    return [(int(round(cx)) + l, int(round(cy)) + t, int(area))
            for cx, cy, area in blobs]


def mold_present(bgr, x, y):
    """目标点邻域是否仍有霉污（浮现态残留复检）。"""
    ref = _load_ref()
    if ref is None:
        return False
    h_img, w_img = bgr.shape[:2]
    l = max(0, int(x) - MOLD_VERIFY_HALF)
    r = min(w_img, int(x) + MOLD_VERIFY_HALF)
    t = max(0, int(y) - MOLD_VERIFY_HALF)
    b = min(h_img, int(y) + MOLD_VERIFY_HALF)
    if r - l < 8 or b - t < 8:
        return False
    rx, ry = l - LR_DETECT_REGION[0], t - LR_DETECT_REGION[1]
    rh, rw = ref.shape[:2]
    if rx < 0 or ry < 0 or rx + (r - l) > rw or ry + (b - t) > rh:
        return False
    sub_ref = ref[ry:ry + (b - t), rx:rx + (r - l)]
    for cx, cy, _area in _diff_blobs(bgr[t:b, l:r], sub_ref):
        if (cx + l - x) ** 2 + (cy + t - y) ** 2 \
                <= MOLD_VERIFY_MATCH_PX ** 2:
            return True
    return False


LR_PROFILE = _mem_minigame.MemoryDotsProfile(
    key="lanruo",
    phase_name="清理灯笼霉污",
    region=LR_DETECT_REGION,
    top_region=LR_TOP_REGION,
    bottom_region=LR_BOTTOM_REGION,
    panel_icon=LR_PANEL_ICON,
    panel_band=LR_PANEL_BAND,
    panel_threshold=LR_PANEL_THRESHOLD,
    start_icon=LR_START_ICON,
    start_band=LR_START_BAND,
    start_threshold=LR_START_THRESHOLD,
    top_keywords=("处", "霉污", "剩余"),
    dot_finder=find_molds,
    dot_probe=mold_present,
    # 倒计时归零后面板自行关闭并弹失败对话：禁用「剩余 0 秒」提前退出
    # （改由面板锚点连续未命中收尾），不走 Esc 兜底（防面板刚关时 Esc
    # 落到世界打开系统菜单）
    zero_polls=10 ** 9,
)


def _lanruo_window_check(win):
    """检测并执行兰若灯火「清理灯笼」小游戏（armed 门控 + 限频）。

    「我已经准备好了」选项点击后（_arm_lanruo_check）才做面板锚点模板
    匹配（is_ready）；面板出现即阻塞执行共享记忆点闭环 play()（规则面板
    「开始」→ 记忆霉污 → 逐点两下净化 → 下一批/结束；失败批次由 follow
    的追踪链接重点 + 对话表重开）。未 armed/限频未到/未命中返回 False
    （热路径零成本）。
    """
    global _lr_armed_at, _lr_last_check
    if _lr_armed_at <= 0:
        return False
    if time.time() - _lr_armed_at > LR_ARM_TIMEOUT:
        return False
    if is_in_battle(win):
        return False
    now = time.time()
    if now - _lr_last_check < LR_CHECK_INTERVAL:
        return False
    _lr_last_check = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    bgr = _bgr_frame(img)
    if not _mem_minigame.is_ready(bgr, LR_PROFILE) \
            and not _mem_minigame.is_rule_panel(bgr, LR_PROFILE):
        return False
    _lr_armed_at = 0.0  # 已进入一局：结束/失败后须重新点选项 arm
    log("[名望] 检测到兰若灯火清理灯笼面板，开始记忆霉污小游戏", "SYS")
    ok, info = _mem_minigame.play(win, first_img=img, prefix="名望",
                                  profile=LR_PROFILE)
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    return True
