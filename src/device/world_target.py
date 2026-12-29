"""世界区 NPC 名字 OCR 定位（手动寻路到达后找不到任务标记时的兜底）。

手动寻路到达目标坐标后先找 NPC 头顶的「任务」小牌模板；目标点位于地图
边缘时游戏不渲染该小牌（用户 2026-11-24 确认是任务设计），Alt+A 隐藏
界面后仍找不到时，改为 OCR 世界区的 NPC 名字并点击名字上方：
- 五倍：任务栏已知完整目标名（例：智慧魔尊 / 白龙马 / 愤怒的黄袍怪 /
  奎星，经 demon_task 识别结果传入）；
- 修罗：领取对话框只给坐标，没有完整名字，但目标名必为「xx修罗」。

OCR 条带与用法对齐名望沙都修罗 / 客栈阿旺的既有实测：区域快引擎按 736
宽分段（宽 ≤736 的裁剪按原尺寸检测，小字名字原尺寸检出；1200+ 宽整条
会被压到 736 导致小字漏检），两段横向重叠 76px 防名字正好压在分段
边界被裁掉（星魂归位左缘裁字教训，2026-11-19）。游戏 NPC 名字渲染在
角色下方，名字框中心正上方 40px 即角色本体（用户标定，名望/客栈共用）。

任务追踪面板里的同名文案必须排除：面板可见时按标题条模板动态矩形排除
（track_content_region）；标题条未命中时**不做静态左列兜底**——本兜底
通常在 Alt+A 隐藏界面后调用，面板本就不在，静态 (0,200,400,600) 会误杀
窗口左缘的 NPC（名望沙都修罗 2026-11-19 教训）。

匹配分两轮：先精确包含（行内含目标名 / 行以「修罗」结尾），精确全未命中
才启用模糊（4 字以上名字允许 1 字 OCR 误读：2026-11-24 截图实测世界名
「智慧魔尊」被 OCR 读成「岩慧魔尊」，0.85 阈值会漏——精确未命中场景
没有更可靠的线索，模糊兜底优于直接判失败）。行内命中名字子串时按字符
位置收窄点击点（玩家名与 NPC 名同排被 OCR 合并成一行时，整行中心会点
到玩家；同星魂归位 2026-11-24 教训）。

2026-12-05（龙窟七层截图实证，修罗/五倍名字兜底共用）：
- 怪名标签是**黄色**字，玩家名/称谓/聊天行不是黄色 → yellow_only 黄字
  过滤，避免把玩家名/称谓当目标点掉（实测怪名框黄像占比 0.08~0.12，
  玩家名/绿字/聊天 <0.05）；
- OCR 条带底边 760→812：地图最下边目标的怪名会落到屏幕最下方（实测
  名框 y≈782~799），旧条带整行漏识别；
- 目标在地图最上/最下边时相机被钳制、人物贴在屏幕对应边 → 用角色自身
  名字标签的屏幕 y 判上/下边（player_map_edge），**只在该半边选择**
  （order_edge_points：下边只保留屏幕中线以下、最下面优先；上边反向；
  过滤为空返回空列表，不跨中线回退——2026-12-10 用户约定）。
"""
import numpy as np
from PIL import Image

from ..core.app_utils import norm_text
from . import map as game_map
from . import task_tracker
from .dialog_common import _fuzzy_contains

# 世界区 OCR 条带（y 100~812：顶部 HUD 与底部快捷栏上沿；2026-12-05 底边
# 760→812——地图下边目标的怪名实测可到 y≈799，旧 760 会整行漏识别；
# 多出的聊天条/快捷栏文字由 yellow_only 黄字过滤排除。736 宽分段 +
# 76px 横向重叠，同客栈阿旺 AWANG_NAME_BANDS 实测）
NAME_BANDS = ((0, 100, 736, 812), (660, 100, 1378, 812))
NAME_MIN_SCORE = 0.55        # OCR 行置信度下限（同各任务模块）
NAME_CLICK_OFFSET = 40       # 点击点 = 名字框（子串框）中心正上方像素
NAME_DEDUPE_PX = 24          # 同一 NPC 多行命中去重间距（像素）
# 精确未命中时的模糊兜底阈值：4 字名 1 字误读 = 0.75（截图实测）；3 字名
# 1 字误读 = 0.67 不达阈值，短名不做模糊（误点相似名怪风险高于收益）
NAME_FUZZY_MIN = 0.75
NAME_FUZZY_MIN_LEN = 4
# 修罗名字长度上限（「xx修罗」=4 字；玩家名/NPC 名合并行留余量；超过
# 上限的行多半是面板文案/整句，不点）
NAME_SUFFIX_MAX_LEN = 16
NAME_SUFFIX_TAKE = 4         # 后缀命中取行尾字数（「xx修罗」=修饰 2 + 后缀 2）

# ---- 怪名黄字判定（用户 2026-12-05）----
# 世界区怪物名标签是黄色字；玩家名（紫/白等）、玩家称谓、聊天行不是
# 黄色。实测：龙窟七层怪名饱和黄 (201,201,9)/(210,210,18)，瑶池怪名
# 浅黄 (240,240,121)——蓝色通道上限须放宽到 180（旧 110 会把浅黄怪名
# 全部过滤，2026-12-05 瑶池实机教训）；玩家白/米色 (255,246,220) 的
# R-B 仅 35，仍被 R-B/G-B 下限排除。怪名框黄像占比 0.07~0.12，玩家名/
# 绿字/聊天 <0.05。yellow_only 过滤用于名字兜底，避免点到玩家名/称谓。
YELLOW_MIN_R = 170
YELLOW_MIN_G = 150
YELLOW_MAX_B = 180
YELLOW_MIN_RB = 90           # R-B 下限（黄色 R/G 高、B 低）
YELLOW_MIN_GB = 70           # G-B 下限
YELLOW_MIN_RATIO = 0.05      # 文字框内黄像占比下限

# ---- 黄色文字段兜底（2026-12-05 瑶池实机）----
# 怪名与玩家名/称谓同排叠绘时，整行 OCR 会把怪名读丢（实测「惊涛修罗」
# 所在行被读成「红潮花惊佐峰羿仙」）。把行内黄色文字段裁出，按宽松黄
# 掩码做成白字黑底、放大再 OCR，可稳定读出「惊涛修罗」(1.00)；玩家
# 淡紫/米白/绿字不入掩码。只对黄字段 OCR，正常帧段数 4~8、成本 ~0.5-1s。
# 2026-12-10 凤巢五层实测（「怒雷修罗」漏检，目标在屏幕上边、黄名被玩家
# 称谓叠绘）：上方怪名行与玩家称谓行在严格黄掩码下只隔 10px，8px 字距
# 会把名字拆成两段（544-554 / 565-602），残缺主段 3x OCR 读成「=」；
# 且怪名行常在屏幕另一侧与金色等级徽记合并成 h=34 的行带，旧 h 上限
# 24 整段丢弃。放宽为 16px 字距 + h≤40 + 4x 放大 + 暗淡黄掩码（faded）
# 后，同帧可读回「怒雲修罗」(0.81，后缀命中即可) 与「虚无修罗」(1.00)；
# 后缀匹配 + 严格黄像复核（is_yellow_text）继续兜底误检，快捷栏 h=132
# 仍被排除。
YELLOW_SEG_MIN_H = 10         # 段高下限（像素；名字约 14~20）
YELLOW_SEG_MAX_H = 40         # 段高上限（含与金色徽记合并的行带；快捷栏
                              # h≈132 仍排除，2026-12-10 实测）
YELLOW_SEG_MIN_W = 20
YELLOW_SEG_MAX_W = 200
YELLOW_SEG_MIN_PX = 40        # 段内黄像像素数下限（滤噪声）
YELLOW_SEG_MAX = 16           # 单帧最多 OCR 段数（防 UI 异常刷爆）
YELLOW_SEG_GAP_X = 16         # 同段字符间距（8→16：残缺黄名分片合并，
                              # 2026-12-10 实测）
YELLOW_SEG_GAP_Y = 2          # 段行高合并间距
YELLOW_SEG_MARGIN = 3         # 裁剪余量
YELLOW_SEG_ZOOM = 4           # 放大倍数（3→4：整名读出所需，2026-12-10）
# 宽松黄掩码（隔离怪名用；紫色/米白/绿字不入——与严格掩码同一色相方向，
# 只是放宽亮度/饱和度，保证叠绘下被半透明盖住的笔画仍有足够像素）
YELLOW_LOOSE_MIN_R = 140
YELLOW_LOOSE_MIN_G = 120
YELLOW_LOOSE_MAX_B = 210
YELLOW_LOOSE_MIN_RB = 45
YELLOW_LOOSE_MIN_GB = 35
# 暗淡黄掩码（叠字残缺怪名隔离；2026-12-10 凤巢五层「怒雷修罗」实测）：
# 怪名被玩家称谓叠绘后大量笔画只剩 R/G≈100~160 的暗淡黄，宽松掩码
# (R≥140) 只剩碎片、OCR 读成「=」。faded 放宽亮度到 R≥90/G≥80，同时
# 收紧蓝色上限（≤170）并限定 |R-G|≤70（黄字 R≈G）：橙色特效（R≫G）、
# 蓝白/青色称谓（B 高）、玩家米白 (255,246,220)（R-B 仅 35）都不入掩码。
YELLOW_FADED_MIN_R = 90
YELLOW_FADED_MIN_G = 80
YELLOW_FADED_MAX_B = 170
YELLOW_FADED_MIN_RB = 50
YELLOW_FADED_MIN_GB = 40
YELLOW_FADED_MAX_RG = 70


def yellow_mask(region, loose=False, faded=False):
    """RGB 区域的黄色像素掩码（loose/faded 用于叠绘隔离，见常量注释）。"""
    rr = region[:, :, 0].astype(int)
    gg = region[:, :, 1].astype(int)
    bb = region[:, :, 2].astype(int)
    if faded:
        return ((rr >= YELLOW_FADED_MIN_R) & (gg >= YELLOW_FADED_MIN_G)
                & (bb <= YELLOW_FADED_MAX_B)
                & ((rr - bb) >= YELLOW_FADED_MIN_RB)
                & ((gg - bb) >= YELLOW_FADED_MIN_GB)
                & (np.abs(rr - gg) <= YELLOW_FADED_MAX_RG))
    if loose:
        return ((rr >= YELLOW_LOOSE_MIN_R) & (gg >= YELLOW_LOOSE_MIN_G)
                & (bb <= YELLOW_LOOSE_MAX_B)
                & ((rr - bb) >= YELLOW_LOOSE_MIN_RB)
                & ((gg - bb) >= YELLOW_LOOSE_MIN_GB))
    return ((rr >= YELLOW_MIN_R) & (gg >= YELLOW_MIN_G)
            & (bb <= YELLOW_MAX_B)
            & ((rr - bb) >= YELLOW_MIN_RB)
            & ((gg - bb) >= YELLOW_MIN_GB))


def yellow_ratio(img_np, rect):
    """文字区域内黄色像素占比（img_np 为 RGB；怪名标签判定）。"""
    l, t, r, b = [int(v) for v in rect]
    region = img_np[t:b, l:r]
    if region.size == 0:
        return 0.0
    return float(yellow_mask(region).mean())


def is_yellow_text(img_np, rect):
    """区域内黄色像素占比达标（怪名标签；见模块说明 2026-12-05）。"""
    return yellow_ratio(img_np, rect) >= YELLOW_MIN_RATIO


def _yellow_segments(arr, bands):
    """黄色文字段列表 [(l, t, r, b, 像素数)]（全帧坐标，已滤尺寸/噪声）。"""
    mask = np.zeros(arr.shape[:2], dtype=bool)
    for l, t, r, b in (bands or NAME_BANDS):
        mask[t:b, l:r] = True
    mask &= yellow_mask(arr)
    panel = task_tracker.track_content_region(arr)
    if panel is not None:
        mask[panel[1]:panel[3], panel[0]:panel[2]] = False
    rows = np.where(mask.any(axis=1))[0]
    if not rows.size:
        return []
    row_bands = []
    start = prev = int(rows[0])
    for y in rows[1:]:
        y = int(y)
        if y > prev + YELLOW_SEG_GAP_Y:
            row_bands.append((start, prev))
            start = y
        prev = y
    row_bands.append((start, prev))
    segs = []
    for t, b in row_bands:
        cols = np.where(mask[t:b + 1].any(axis=0))[0]
        if not cols.size:
            continue
        start = prev = int(cols[0])
        runs = []
        for x in cols[1:]:
            x = int(x)
            if x > prev + YELLOW_SEG_GAP_X:
                runs.append((start, prev))
                start = x
            prev = x
        runs.append((start, prev))
        for l, r in runs:
            h, w = b - t + 1, r - l + 1
            px = int(mask[t:b + 1, l:r + 1].sum())
            if (YELLOW_SEG_MIN_H <= h <= YELLOW_SEG_MAX_H
                    and YELLOW_SEG_MIN_W <= w <= YELLOW_SEG_MAX_W
                    and px >= YELLOW_SEG_MIN_PX):
                segs.append((l, t, r + 1, b + 1, px))
    segs.sort(key=lambda s: -s[4])
    return segs[:YELLOW_SEG_MAX]


def yellow_text_lines(img, bands=None):
    """按黄色文字段裁剪放大 OCR，返回 [(txt, rect, score)]。

    叠绘/合并行把怪名读丢时的兜底：段内按暗淡黄掩码（faded，见常量注释
    2026-12-10）做白字黑底、放大再 OCR；文字框映射回全帧并做严格黄像
    占比复核（杂色文字段丢弃）。rect 为全帧坐标，供 find_named_points /
    find_suffix_targets 直接匹配。
    """
    arr = np.asarray(img)
    out = []
    seen = []               # [(norm_txt, rect)]：同文案且框相交才算重复
    for l, t, r, b, _px in _yellow_segments(arr, bands):
        box = (max(0, l - YELLOW_SEG_MARGIN), max(0, t - YELLOW_SEG_MARGIN),
               min(arr.shape[1], r + YELLOW_SEG_MARGIN),
               min(arr.shape[0], b + YELLOW_SEG_MARGIN))
        region = np.asarray(img.crop(box))
        faded = yellow_mask(region, faded=True)
        if not faded.any():
            continue
        iso = np.zeros_like(region)
        iso[faded] = 255
        zoom = Image.fromarray(iso)
        zoom = zoom.resize((zoom.width * YELLOW_SEG_ZOOM,
                            zoom.height * YELLOW_SEG_ZOOM), Image.LANCZOS)
        try:
            items, _ = game_map.ocr_zoom(zoom)
        except Exception:  # noqa: BLE001 —— 单段 OCR 失败不影响其余段
            continue
        for txt, rect, score in items or []:
            if score < NAME_MIN_SCORE or not txt:
                continue
            wl = box[0] + int(rect[0]) // YELLOW_SEG_ZOOM
            wt = box[1] + int(rect[1]) // YELLOW_SEG_ZOOM
            wr = box[0] + int(rect[2]) // YELLOW_SEG_ZOOM
            wb = box[1] + int(rect[3]) // YELLOW_SEG_ZOOM
            rect_full = (wl, wt, wr, wb)
            # OCR 框越出本段范围 → 不是该段文字（防把邻行读入）
            if wt < t - YELLOW_SEG_MARGIN - 2 or wb > b + YELLOW_SEG_MARGIN + 2:
                continue
            if not is_yellow_text(arr, rect_full):
                continue
            # 同文案重复框才去重；不同文案的框即使相交也要保留——两条
            # 黄色标签上下叠绘时 OCR 框会重叠（2026-12-29 星魂归位 房/箕
            # 两星魂同点叠绘：y 512~533 与 528~548），按相交去重会把第二
            # 条整条丢掉
            ntxt = norm_text(txt)
            if any(ntxt == qtxt and _rects_intersect(rect_full, q)
                   for qtxt, q in seen):
                continue
            seen.append((ntxt, rect_full))
            out.append((txt, rect_full, float(score)))
    out.sort(key=lambda x: (x[1][1], x[1][0]))
    return out


# ---- 地图上/下边判定与候选优先级（用户 2026-12-05）----
# 目标在地图最上/最下边时游戏不渲染任务小牌；此时相机被地图边钳制，
# 人物贴在屏幕对应边（角色自身名字标签的屏幕 y：正常≈581、地图下边
# ≈766 实测于龙窟七层；上边阈值待实机标定）。名字兜底按该信号过滤
# 屏幕另一半并优先点击边沿候选。
SCREEN_MID_Y = 415           # 屏幕中线（窗口坐标，过滤分界）
EDGE_ANCHOR_BOTTOM_Y = 700   # 名字标签 y ≥ 该值 → 判定地图下边
EDGE_ANCHOR_TOP_Y = 450      # 名字标签 y ≤ 该值 → 判定地图上边（待标定）


def player_anchor(win, img=None):
    """角色自身名字标签的屏幕位置 (x, y)；读不到返回 None。

    实现在 map_nav.player_screen_anchor（窗口标题取角色名，2x 放大 OCR）。
    """
    from . import map_nav  # 延迟导入：map_nav 依赖较多，避免模块级耦合
    return map_nav.player_screen_anchor(win, img=img)


def player_map_edge(anchor_y):
    """角色名字标签 y → 地图边：'bottom'/'top'/None。"""
    if anchor_y is None:
        return None
    if anchor_y >= EDGE_ANCHOR_BOTTOM_Y:
        return "bottom"
    if anchor_y <= EDGE_ANCHOR_TOP_Y:
        return "top"
    return None


def order_edge_points(points, edge, point_idx=1, mid_y=SCREEN_MID_Y):
    """按地图边过滤并排序点击候选（(…, (x, y), …) 序列）。

    edge='bottom'：只保留屏幕中线以下的候选，按 y 降序（最下面优先）；
    edge='top'：只保留中线以上，按 y 升序（最上面优先）；
    edge=None：原样返回。
    用户约定（2026-12-10）：判定在边缘后**只在该半边做选择**，过滤后
    为空返回空列表——不再回退完整列表。旧「防误杀」回退会在边缘目标
    名字漏检时点到屏幕另一侧的怪（2026-12-10 凤巢五层实机：上边目标
    「怒雷修罗」被叠字行漏检 → 回退后点了下半屏的「烈焰修罗」）。
    """
    items = list(points)
    if edge == "bottom":
        kept = [p for p in items if p[point_idx][1] >= mid_y]
        return sorted(kept, key=lambda p: -p[point_idx][1])
    if edge == "top":
        kept = [p for p in items if p[point_idx][1] <= mid_y]
        return sorted(kept, key=lambda p: p[point_idx][1])
    return items


def _rects_intersect(a, b):
    """两矩形 [l,t,r,b] 是否相交（碰边算相交，同名望 _rects_intersect）。"""
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def _sub_rect(rect, text, idx, length):
    """OCR 行矩形内按字符位置换算子串矩形（近似；同星魂归位 _sub_rect）。

    OCR 只给整行并集框。玩家名与 NPC 名同排时整行中心会落到玩家身上
    （点名字只会选中玩家/空走），按子串在行内的字符位置收窄。
    """
    if not text or length <= 0 or len(text) <= length:
        return tuple(rect)
    l, t, r, b = rect
    w = r - l
    x0 = l + int(round(w * idx / float(len(text))))
    x1 = l + int(round(w * (idx + length) / float(len(text))))
    return (x0, t, x1, b)


def _panel_rect(img):
    """任务追踪面板内容区（动态标题条矩形）；未命中返回 None（不排除）。"""
    return task_tracker.track_content_region(np.asarray(img))


def _name_lines(img):
    """世界区 OCR 得到名字候选行 [(txt, rect, score)]（排除追踪面板同名文案）。"""
    items, _ = game_map.ocr_regions(img, NAME_BANDS)
    panel = _panel_rect(img)
    lines = []
    for txt, rect, score in items or []:
        if score < NAME_MIN_SCORE or not txt:
            continue
        if panel is not None and _rects_intersect(rect, panel):
            continue
        lines.append((txt, tuple(rect), float(score)))
    return lines


def scan_name_lines(img):
    """诊断用：世界区 OCR 原始名字行 [(txt, rect, score)]（只读）。

    与 find_named_points / find_suffix_points 共用条带、置信度与追踪
    面板排除逻辑，供诊断按钮打印当前画面能识别到的名字，人工核对
    「模板缺失时名字 OCR 是否可用」。
    """
    return _name_lines(img)


def _point(rect):
    """名字（子串）框 → 点击点：中心正上方 NAME_CLICK_OFFSET（角色本体）。"""
    x = (rect[0] + rect[2]) // 2
    y = int(rect[1]) - NAME_CLICK_OFFSET
    return (int(x), max(0, y))


def _dedupe(points):
    """同一点附近的重复命中（两段条带重叠区名字被 OCR 两次）去重。

    points 元素形如 (txt, 点击点) 或 (txt, 点击点, 名字框)，点击点取
    下标 1；返回原元素（保持调用方元组形状）。
    """
    out = []
    for p in points:
        pt = p[1]
        if all((pt[0] - q[1][0]) ** 2 + (pt[1] - q[1][1]) ** 2
               >= NAME_DEDUPE_PX ** 2 for q in out):
            out.append(p)
    return out


def _exact_named(txt, rect, wanted):
    """精确包含匹配：返回 (子矩形, 命中名) 或 None。"""
    norm = norm_text(txt)
    if not norm:
        return None
    for name in wanted:
        needle = norm_text(name)
        if not needle or needle not in norm:
            continue
        idx = txt.find(name)
        sub = _sub_rect(rect, txt, idx, len(name)) if idx >= 0 else rect
        return sub, name
    return None


def _fuzzy_named(txt, rect, wanted):
    """模糊匹配（仅 4 字以上名字，允许 1 字 OCR 误读）：(rect, 命中名)。"""
    norm = norm_text(txt)
    if not norm:
        return None
    for name in wanted:
        needle = norm_text(name)
        if len(needle) < NAME_FUZZY_MIN_LEN:
            continue
        if _fuzzy_contains(norm, needle, NAME_FUZZY_MIN):
            return rect, name
    return None


def find_named_points(img, names, lines=None, yellow_only=False):
    """按完整目标名找世界区名字，返回名字上方点击点 [(txt, (x, y))]。

    names 为可接受的名字列表（变体由调用方展开，如黄袍怪三种写法）。
    先精确包含；全部未命中才用模糊兜底（见模块说明）。按点击点从上到
    下、从左到右排序。lines 可传入 scan_name_lines 的已扫结果复用
    （诊断一次截图只 OCR 一遍），缺省现场 OCR。
    yellow_only=True 时只接受命中名字子框为黄字的行（怪名标签；玩家名/
    称谓/聊天不是黄色，见模块说明 2026-12-05）。
    """
    wanted = [n for n in (names or []) if n]
    if not wanted:
        return []
    lines = lines if lines is not None else _name_lines(img)
    if yellow_only:
        lines = list(lines) + yellow_text_lines(img)
    img_np = np.asarray(img) if yellow_only else None
    out = []
    for txt, rect, _score in lines:
        hit = _exact_named(txt, rect, wanted)
        if hit is not None and (not yellow_only
                                or is_yellow_text(img_np, hit[0])):
            out.append((txt, _point(hit[0])))
    if not out:
        for txt, rect, _score in lines:
            hit = _fuzzy_named(txt, rect, wanted)
            if hit is not None and (not yellow_only
                                    or is_yellow_text(img_np, hit[0])):
                out.append((txt, _point(hit[0])))
    out.sort(key=lambda p: (p[1][1], p[1][0]))
    return _dedupe(out)


def find_suffix_targets(img, suffixes, lines=None, yellow_only=False):
    """按名字后缀找世界区名字（修罗「xx修罗」），返回点击点与名字框。

    行必须以后缀结尾（规范化后，别名如 修罗/修羅）。点击点取行尾
    NAME_SUFFIX_TAKE 字换算的子串框上方——玩家名与 NPC 名合并成一行时
    点击点仍落在 NPC 一侧（2026-11-24 星魂归位合并行教训）。同时返回
    参与换算的子框 (l, t, r, b)，供正式日志/诊断帧对照点击点与实际本体。
    lines 可传入 scan_name_lines 的已扫结果复用（诊断），缺省现场 OCR。
    yellow_only=True 时只接受子框为黄字的行（怪名标签；玩家名/称谓/
    聊天不是黄色，见模块说明 2026-12-05）。
    返回 [(txt, (x, y), (l, t, r, b))]。
    """
    sufs = [norm_text(s) for s in (suffixes or []) if s]
    if not sufs:
        return []
    max_suf = max(len(s) for s in sufs)
    img_np = np.asarray(img) if yellow_only else None
    line_list = list(lines if lines is not None else _name_lines(img))
    if yellow_only:
        line_list += yellow_text_lines(img)
    out = []
    for txt, rect, _score in line_list:
        norm = norm_text(txt)
        if len(norm) < max_suf or len(norm) > NAME_SUFFIX_MAX_LEN:
            continue
        if not any(norm.endswith(s) for s in sufs):
            continue
        take = min(len(txt), NAME_SUFFIX_TAKE)
        sub = _sub_rect(rect, txt, len(txt) - take, take)
        if yellow_only and not is_yellow_text(img_np, sub):
            continue
        out.append((txt, _point(sub), tuple(sub)))
    out.sort(key=lambda p: (p[1][1], p[1][0]))
    return _dedupe(out)


def find_suffix_points(img, suffixes, lines=None, yellow_only=False):
    """按名字后缀找世界区名字，返回名字上方点击点 [(txt, (x, y))]。

    find_suffix_targets 的二元组兼容用法（诊断/既有调用方）。
    """
    return [(txt, pt) for txt, pt, _rect in
            find_suffix_targets(img, suffixes, lines, yellow_only=yellow_only)]
