"""任务追踪面板相关操作。

任务追踪面板位于窗口左上区域，包含多个任务：标题行与其下的内容描述行。
描述可能换行成多行；绿色带下划线的文案是可点击的跟踪链接。

功能：
- read_tasks：读取任务列表（标题 + 内容行，内容拼接为 text 供跨换行查找）
- task_count / has_task / find_task / get_task：任务数量、存在性、查找与当前信息
- track_task：跟踪任务（点击任务内容的绿色文案；默认第一个，可指定序号或文案）
- task_signature：任务信息签名（检测任务信息是否变化）
- is_green_text：绿色文案判定（供对话框等场景复用）
"""
import difflib
import re
import time

import cv2
import numpy as np
from PIL import Image, ImageEnhance

from ..core.app_utils import log, human_click, norm_text
from . import map as game_map  # OCR 能力复用

# 绿色文案判定参数：G 通道显著高于 R/B 即视为绿色文字
GREEN_MIN_G = 90
# 链接亮绿判定下限：链接文字/下划线为亮绿（五环实测 G≈186、玄枢轶闻 G=255），
# 而任务描述文字可能是暗绿（五环实测 G≈130），须区分
GREEN_BRIGHT_MIN = 150
GREEN_DOMINANCE = 30
# 区域中绿色像素占比下限（OCR 合并长描述行时绿字占比可低至 ~2.6%，实测取 1%）
GREEN_MIN_RATIO = 0.01
# 追踪面板左区边界（x），用于区分面板标题与居中对话框的绿色选项
PANEL_MAX_X = 400
# 锚点（任务标题行）与内容行（含折行续行）共用的左列宽度：相对动态
# 内容区左缘（track_content_region 的 l），面板漂移时左列跟随——
# 面板行恒从区域左缘 x≈+11~54 起（实测标题框 +11~+130、内容行
# +11~+54）。放宽到 400 会让居中对话框的故事行劫持锚点（2026-11-06
# 玄枢轶闻点错教训）；距左列 ≥200px 的任务变化浮字提示行同文案、同为
# 绿色，会挤进内容采集被点击（2026-11-08 玄枢轶闻点中浮字 (260,260)
# 而非链接 (91,268)，任务卡死 4 分钟教训）——锚点、内容采集、关键词
# 兜底三处全部限本列。绝对坐标使用（x<180）在面板被拖动右移后会把
# 真实标题行拒之门外（2026-11-08 修罗死循环教训），一律以
# col_lo/col_hi（区域左缘相对界）判定
ANCHOR_MAX_X = 180
# 地图坐标模式（链接行专属）：链接行恒含「(x, y)」（如「去找大唐边境
# (358, 21)惯骗[」），描述行与计数碎片行不含；绿字行选择时坐标行优先，
# 避免点击目标在描述行/计数碎片行间漂移。兼容实测 OCR 变体：全角括号
# 「（140,39)」、右括号丢失「(178,111」、句点分隔「(178. 111)」
MAP_COORD_RE = re.compile(r"[\(（]\s*\d+\s*[.,，]\s*\d+\s*[\)）]?")
# 精确定位回调的「拒绝行级兜底」信号：调用方阶段内无法解析链接位置时
# 返回（如玄枢轶闻封印按序开启——行级兜底按最长实线段点击会点错机关、
# 顺序破坏任务卡死，2026-10-26 实测点南落到西）。track_task 收到后
# 等待重试并最终失败，不做行级选择点击。坐标为负、非任何真实屏幕坐标。
PICK_FAIL = (-1, -1)
# 跟踪轮询与点击的 OCR 区域（窗口相对坐标）：任务追踪面板 + 居中对话框区。
# 区域外（顶部 HUD、右侧图标列、底部栏）无需识别；全窗 OCR 实测 2.2s，
# 两个区域合计约 1.2s，轮询与点击提速近一半。
# 面板区右边界实测取 400（面板内容在 x<260，260~400 为空白背景）：
# 宽 260 的裁剪会确定性误读标题（实测「玄枢轶闻」读成「玄枢轶铁闻」
# 导致任务被误判消失），宽 300 及以上读对，留 400 余量。
TRACK_REGION = (0, 200, 400, 600)      # 任务追踪面板（静态兜底；运行时由 track_content_region 动态定位）
DIALOG_REGION = (400, 270, 980, 600)   # 居中对话框区
OCR_REGIONS = (TRACK_REGION, DIALOG_REGION)
# 任务面板读取（read_tasks/get_task）的静态兜底 OCR 区域：仅标题条模板
# 未命中的帧使用（模板命中时区域由 track_content_region 按模板宽度生成，
# 2026-12-05 用户规则）；group_tasks 仍按 x<PANEL_MAX_X 过滤，区域外行不参与
TRACK_OCR_REGION = (0, 200, 430, 600)
# ---- 「任务追踪」面板动态定位（2026-11-08 用户提供标题条模板） ----
# 面板区域不再写死：先模板定位「任务追踪」标题条（res/img/renwuzhuizong.png，
# 227x22；实测目标帧 0.981 唯一命中、面板抹除帧 ≤0.575、对话框区 ≤0.513），
# 内容区由模板矩形推导（用户公式）：left=模板left、right=模板right+5
# （防抖动）、top=模板bottom、bottom=模板bottom+330px——面板位置漂移时
# 区域跟随，不再依赖固定坐标。
# 宽度即模板宽度（用户 2026-12-05 规则）：标题条就是面板表头，模板宽
# 227 = 面板宽；不要再按最小宽度放宽。旧实现 right=max(模板right+5,
# 模板left+300) 把面板右侧的世界浮名扫进追踪 OCR——实机「任务追踪」
# 模板 rect (7,205,234,227) 时区域右缘到 307，世界 NPC 浮名「车夫/
# 楚曲晚」（x275-326）被并进任务文案，物品名读成「属性13的灵犀楚曲角」
# （真道具灵犀角）。实测裁到模板宽（232-250）标题/内容读取正常，宽 210
# 才开始裁字（内容行右缘 223）。
# 搜索先走左上条带 ROI（面板恒在窗口左上区，实测标题条 x7-233/y205-227，
# 留 ≥50px 余量）；带区未命中才全帧兜底且限频（面板漂移保险，同
# battle.FULL_CHECK_INTERVAL 限频思路）。
TRACK_HEADER_ICON = "renwuzhuizong.png"
TRACK_HEADER_ROI = (0, 140, 500, 320)
TRACK_HEADER_FULL_INTERVAL = 3.0   # 全帧兜底最小间隔（秒）
TRACK_CONTENT_BOTTOM_PAD = 330     # 内容区高度：模板底边向下 330px（用户公式）
TRACK_CONTENT_RIGHT_PAD = 5        # 右缘防抖余量（用户公式）
# 低对比度补偿（2026-11-08 玄枢轶闻实测）：追踪面板半透明，文字压在
# 明亮背景（金色建筑等）上时白字对比度不足，区域 OCR 的 det 段整行
# 漏检——任务「玄闻辨真[玄枢轶闻]」第二行（绿色链接「高老先生」所在
# 行，压在金色拱门上）整行缺失，内容采集只剩首行「根据李玄启提供的
# 线索，去大」且绿字占比 0.7% < 1%，连续 14 轮「任务内容中未找到
# 绿色文案」。同一帧面板区 3x 对比度增强后该行以 0.98 置信度整行检出
# （标题/首行识别不变，实测 2x 放大/灰度自动对比度/白字阈值均不如
# 3x 对比度稳定），补偿 OCR 约 155ms。仅在正常 OCR 无绿字时调用
# （失败补偿，不进轮询热路径）。
# 2026-11-09 补充：3x 增强会扭曲标题字形（「玄枢轶闻」确定性误读成
# 「玄枢铁闻」），锚点判定 title in txt 失败、增强结果被整体丢弃，
# 任务每轮空转——ocr_track_enhanced 增加 title_rect 参数，标题条贴回
# 原帧像素（正常 OCR 已读对标题，贴回后增强帧标题同样读对，实测
# 0.94），内容区仍增强（标题条与内容行 OCR 框纵向重叠约 8px，实测
# 不影响内容行检出且「线素」误读一并消除）。
TRACK_ENHANCE_CONTRAST = 3.0
# 追踪面板差分门（性能 2026-10-27 引入；2026-10-28 增加节奏上限）：
# 2026-10-27 实测门区域 11/11 帧行走中严格稳定（不透明面板）；2026-10-28
# 实测面板渲染状态可变——半透明/浮字渲染下门区域背景随世界移动
# （逐行实测 83% 像素每轮变化、面板内容 bbox 仅 y204-272），严格相等
# 判定被击穿、面板 OCR 每轮空烧。故增加 TRACK_GATE_MIN_INTERVAL 节奏
# 上限：距上次 OCR 不足 2s 时一律复用结论（世界像素变化不再击穿门），
# 任务变化检测时延 ≤2s，精度由确认轮询（0.2s，同复用语义）保证。
# 只复用 items——像素级判定（绿字/进度键）的 img_np 一律由调用方贴
# 当前帧裁剪（TrackGate.paste_track），颜色判定不随复用而陈旧。
# 门区域随内容区左上角移动（原静态 TRACK_GATE_REGION=(0,200,200,400)
# 的 200x200 语义不变），面板漂移时门跟随。
TRACK_GATE_W = 200
TRACK_GATE_H = 200
TRACK_GATE_MIN_INTERVAL = 2.0   # 面板 OCR 最小间隔（节奏上限，防世界像素击穿门）
TRACK_GATE_MAX_SKIP = 5.0       # 门持续命中时的强制全量 OCR 兜底（面板下部/门
                                # 区域外的变化不漏检，限频模式同 battle.FULL_CHECK_INTERVAL）

_last_full_header_search = 0.0  # 标题条全帧兜底限频时钟
_last_header_rect = None        # 上轮命中矩形（漂移后优先在其邻域搜索）


def _match_header(img_np, region):
    """在 region 内匹配标题条，返回中心坐标或 None（region 为 None 时全帧）。"""
    l, t, r, b = (0, 0, img_np.shape[1], img_np.shape[0]) if region is None else region
    l, t = max(0, l), max(0, t)
    r, b = min(img_np.shape[1], r), min(img_np.shape[0], b)
    crop = img_np[t:b, l:r]
    if not crop.size:
        return None
    pt = game_map.match_frame_np(crop[:, :, ::-1], TRACK_HEADER_ICON,
                                 region=None, fallback=False)
    if pt is None:
        return None
    return int(pt[0]) + l, int(pt[1]) + t


def _find_track_header(img_np):
    """模板定位「任务追踪」标题条矩形 (l,t,r,b)；未命中返回 None。

    img_np 为 RGB 帧（PIL np.asarray 结果）；模板匹配走 BGR，仅对搜索
    裁剪做通道转换（全帧转换只在限频兜底时发生）。搜索顺序：
    1. 上轮命中矩形邻域（±60px，面板漂移后连续跟随，不依赖条带）；
    2. 左上条带（TRACK_HEADER_ROI，面板常规位置）；
    3. 全帧兜底（限频 TRACK_HEADER_FULL_INTERVAL，大漂移保险）。
    """
    global _last_full_header_search, _last_header_rect
    pt = None
    if _last_header_rect is not None:
        pl, pt0, pr, pb = _last_header_rect
        pt = _match_header(img_np, (pl - 60, pt0 - 60, pr + 60, pb + 60))
    if pt is None:
        pt = _match_header(img_np, TRACK_HEADER_ROI)
    if pt is None:
        now = time.time()
        if now - _last_full_header_search >= TRACK_HEADER_FULL_INTERVAL:
            _last_full_header_search = now
            pt = _match_header(img_np, None)
    if pt is None:
        return None
    tpl = game_map._load_template(TRACK_HEADER_ICON)
    if tpl is None:
        return None
    h, w = tpl.shape
    cx, cy = pt
    rect = (cx - w // 2, cy - h // 2, cx - w // 2 + w, cy - h // 2 + h)
    _last_header_rect = rect
    return rect


def track_content_region(img_np):
    """由标题条模板位置推算任务追踪内容区 (l,t,r,b)（用户公式）。

    left=模板left、right=模板right+5（防抖动）、top=模板bottom、
    bottom=模板bottom+330px；宽度按模板宽度限制（用户 2026-12-05 规则，
    见上方宽度注释）——不按最小宽度放宽，否则面板右侧的世界浮名会被
    扫进追踪文本。模板未命中（含 img_np 为 None）返回 None，调用方
    回退静态 TRACK_REGION。
    """
    if img_np is None:
        return None
    rect = _find_track_header(img_np)
    if rect is None:
        return None
    l, t, r, b = rect
    right = r + TRACK_CONTENT_RIGHT_PAD
    bottom = min(img_np.shape[0], b + TRACK_CONTENT_BOTTOM_PAD)
    return (l, b, right, bottom)


def panel_visible(img=None, win=None):
    """任务追踪面板是否在场（标题条模板 renwuzhuizong.png 命中）。

    面板被手动关闭/折叠时标题条消失、面板内任务列表整体不可见——
    此时 OCR 读不到任务不能当作「任务不存在/已完成」（2026-11-11
    用户实机：寻路中手动关闭追踪面板，2s 内被误判任务完成、返程
    重新领取必然失败）。调用方据此把「无任务 → 去领取」的判定
    加上「面板在场」前提。
    img 为调用方已截 PIL 帧（优先，免重截）；否则用 win 截一帧，
    截图失败按不可见处理。
    """
    if img is None:
        if win is None:
            return False
        img = win.capture(force_activate=False)
        if img is None:
            return False
    return track_content_region(np.asarray(img)) is not None


def panel_occluded(img, bgr=None, include_team=False):
    """任务追踪面板缺席时是否被其它大面板遮挡（背包/世界地图/小地图）。

    标题条模板未命中不止「游戏收起面板/用户手动关闭」一种原因——
    背包、世界/小地图面板打开时会盖住面板。标准对话框不在遮挡名单
    （用户 2026-11-12 确认：对话框不挡追踪面板，面板缺席+对话框在场
    即任务完成）。

    小地图遮挡要求独立结构校验（game_map.minimap_open_verified：底部
    筛选行五个勾选框齐全）——关闭按钮模板（43x29）在世界画面有误检
    （2026-12-21 锄遗聚宝期间持续误检，被当成遮挡面板导致任务消失
    确认空转 70s），不能让误检的「遮挡」无限推迟完成判定。

    include_team：组号模式追加队伍/申请加入面板检查（含 OCR 兜底
    ~0.44s，只在组号模式调用；单人模式跟随期间队伍面板不会残留
    前台）。实测成本：单人 ~0.1s（三个模板各 ~28ms）。供 has_task
    的 fast_absent 早退与 follow 的任务消失确认共用。
    """
    if bgr is None:
        bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    from . import bag  # 函数内导入防循环：bag→battle→… 环
    for icon in (bag.BAG_BOX_ICON, game_map.WORLD_MAP_OPEN_ICON,
                 game_map.MINI_MAP_OPEN_ICON):
        if game_map.match_frame_np(bgr, icon, threshold=0.8,
                                   fallback=False) is not None:
            if icon == game_map.MINI_MAP_OPEN_ICON \
                    and not game_map.minimap_open_verified(img):
                continue  # 关闭按钮模板误检（世界画面）：无窗口结构证据
            return True
    if include_team:
        from . import team  # 函数内导入防循环
        return team.panel_visible_in(img)
    return False


def task_block_region(img_np, fallback=None):
    """任务块裁剪区域（动态）：内容区顶-2、高 85，横向取内容区左右缘。

    与修罗静态 TASK_BLOCK_REGION=(0,225,400,310) 同标定（内容区顶≈227），
    面板漂移时跟随；标题条模板未命中返回 fallback（调用方回退静态区域）。
    任务块 = 标题行 + 内容链接行，供领取校验小区域探针/2x 重识别用。
    """
    region = track_content_region(img_np)
    if region is None:
        return fallback
    l, t, r, _b = region
    return (l, max(0, t - 2), r, min(img_np.shape[0], t + 83))


def panel_row_xmax(img_np):
    """面板行行首 x 上限：max(绝对 PANEL_MAX_X, 动态区域左缘+160)。

    面板行（标题/内容/折行续行）恒从区域左缘 +11~54 起（+160 留
    100px 余量）；居中对话框行行首恒 ≥400（DIALOG_REGION 起点 400），
    绝对 400 是其天然分界。面板被拖动右移后（2026-11-08 实测左缘
    256、标题行 x=270），取大者保证面板行仍被纳入——面板左缘 <~345
    时对话框行始终被排除（行首 ≥400 > 左缘+160）。img_np 为 None 时
    回退 PANEL_MAX_X（无帧可定位）。
    """
    if img_np is None:
        return PANEL_MAX_X
    base = (track_content_region(img_np) or TRACK_REGION)[0]
    return max(PANEL_MAX_X, base + 160)


def ocr_track(img):
    """OCR 任务追踪内容区（动态定位；模板未命中回退静态 TRACK_REGION）。

    返回 (items, img_np)——img_np 为整帧 RGB 数组（绿字判定同源，与
    map.ocr_regions 契约一致）。
    """
    img_np = np.asarray(img)
    region = track_content_region(img_np) or TRACK_REGION
    items, _ = game_map.ocr_region(img, region)
    return items, img_np


def ocr_track_read(img):
    """OCR 任务追踪面板（read_tasks/get_task 读标题场景）。

    区域同样按标题条模板宽度（用户 2026-12-05 规则，与 follow 轮询
    一致）；标题条模板未命中的帧才回退静态 TRACK_OCR_REGION。
    """
    img_np = np.asarray(img)
    region = track_content_region(img_np) or TRACK_OCR_REGION
    items, _ = game_map.ocr_region(img, region)
    return items, img_np


def ocr_follow(img):
    """follow 轮询双区域 OCR：动态内容区 + 居中对话框区。返回 (items, img_np)。"""
    img_np = np.asarray(img)
    region = track_content_region(img_np) or TRACK_REGION
    items, _ = game_map.ocr_regions(img, (region, DIALOG_REGION))
    return items, img_np


def ocr_track_enhanced(img_np, title_rect=None):
    """低对比度补偿 OCR：面板区对比度增强后重识别，返回全帧坐标 items。

    背景与动机见 TRACK_ENHANCE_CONTRAST。img_np 为整帧 RGB 数组
    （ocr_follow 同源帧，或 TrackGate.paste_track 掩码帧——面板区
    像素已贴当前帧）。区域引擎参数不变（'max'/736、无角度分类），
    只对裁剪做对比度增强；rect 映射回全帧坐标，下游绿字判定仍用
    原始 img_np 像素（增强帧只影响 OCR 检出，不参与颜色判定）。
    仅由 track_task 按需调用、每次跟踪至多一次：正常 OCR 无绿字时
    做失败补偿；绿字存在但链接证据（下划线/坐标行）缺失时做二次
    识别，用完整行集重走锚点/内容/绿字选择（2026-12-04 实证同帧
    区域快引擎漏读的链接行，增强帧可读全）。

    title_rect：正常 OCR 读出的锚点标题矩形（同帧全帧坐标）。3x
    对比度增强会扭曲标题字形——实测「玄枢轶闻」被确定性误读成
    「玄枢铁闻」，锚点判定 title in txt 失败、增强结果整体被丢弃
    （2026-11-09 玄枢轶闻第 8/9 轮空转）。标题条像素改贴原帧裁剪
    （正常 OCR 已读出该标题，原像素重识别必然读对；内容区仍增强），
    None 时整体增强（旧行为）。
    """
    region = track_content_region(img_np) or TRACK_REGION
    h, w = img_np.shape[:2]
    l, t = max(0, region[0]), max(0, region[1])
    r, b = min(w, region[2]), min(h, region[3])
    crop = img_np[t:b, l:r]
    if crop.size == 0:
        return []
    enhanced = ImageEnhance.Contrast(Image.fromarray(crop)).enhance(
        TRACK_ENHANCE_CONTRAST)
    if title_rect is not None:
        tl, tt, tr, tb = title_rect
        cl = max(0, tl - l)
        ct = max(0, tt - t)
        cr = min(crop.shape[1], tr - l)
        cb = min(crop.shape[0], tb - t)
        if cl < cr and ct < cb:
            enh_np = np.array(enhanced)
            enh_np[ct:cb, cl:cr] = crop[ct:cb, cl:cr]
            enhanced = Image.fromarray(enh_np)
    items, _ = game_map.ocr_region(enhanced, (0, 0, crop.shape[1], crop.shape[0]))
    return [(txt, [l + rect[0], t + rect[1], l + rect[2], t + rect[3]], score)
            for txt, rect, score in items]


def _task_block_crop(img_np, fallback=None):
    """任务块裁剪区域与像素：(region, crop)；无区域/空区域返回 (None, None)。

    region 为 task_block_region 结果按帧边界裁剪后的 (l,t,r,b)，crop 为
    对应像素视图（不复制）；task_block_region 动态定位、模板未命中回退
    fallback。
    """
    region = task_block_region(img_np) if fallback is None \
        else task_block_region(img_np, fallback)
    if region is None:
        return None, None
    l, t, r, b = region
    h, w = img_np.shape[:2]
    l, t = max(0, l), max(0, t)
    r, b = min(w, r), min(h, b)
    if r <= l or b <= t:
        return None, None
    return (l, t, r, b), img_np[t:b, l:r]


def ocr_task_block_zoom(img_np, fallback=None):
    """任务块 2x 放大重识别（面板低对比/纹理背景漏检兜底），返回全帧坐标 items。

    区域快引擎在追踪面板文字压明亮/纹理背景时会把长链接行整段漏检
    （五环 2026-12-10 实机：领取后人物站在长安水边树影前，链接行
    「去找大唐边境(187,160)李冰」只读出尾部碎片「7,160)李冰」，子目标
    行「冰的替身[1/5]」整行丢失——签名恒空，follow 不点链接，领取后
    空等 45~160s 等侥幸读全一帧）。任务块 2x 放大后交 ocr_zoom
    （max/1600 快引擎）稳定读全：同帧实测链接/子目标/倒计时 4 行
    置信度 1.0、热态 ~0.17s。不用全帧引擎 'min'/736（同帧约 1.6s）：
    该额外放大用于小字级文本（修罗任务块徽标），本场景文字 2x 后已
    足够检出（性能规则 12 的适用边界，2026-12-10 实测）。

    区域取 task_block_region（标题行 + 内容链接行，含折行续行）；
    标题条模板未命中时用 fallback，仍无区域/异常返回 []。
    仅作按需兜底（正常帧走 ocr_follow）：调用方每帧最多重识别一次。
    """
    img_np = np.asarray(img_np)
    region, crop = _task_block_crop(img_np, fallback)
    if crop is None:
        return []
    l, t, r, b = region
    zoom_in = Image.fromarray(crop).resize(
        ((r - l) * 2, (b - t) * 2), Image.LANCZOS)
    items, _ = game_map.ocr_zoom(zoom_in)
    return [(txt, [l + rect[0] // 2, t + rect[1] // 2,
                   l + rect[2] // 2, t + rect[3] // 2], score)
            for txt, rect, score in items]


_ZOOM_CACHE_REF = None      # 上次 2x 重识别的帧对象（同帧多处调用命中）
_ZOOM_CACHE_ITEMS = []
_ZOOM_CACHE_REGION = None   # 上次 2x 识别的任务块区域 (l,t,r,b)
_ZOOM_CACHE_CROP = None     # 上次 2x 识别的面板裁剪像素副本（跨轮询判据）
_ZOOM_LOG_AT = 0.0          # 统一日志 10s 节流（仅实际执行 OCR 时打）


def ocr_task_block_zoom_cached(img_np, log_prefix=""):
    """任务块 2x 重识别的同帧/跨轮询缓存（跨模块/跨回调共用一次 OCR）。

    2026-12-15 统一：follow 引擎的正文不可读兜底与 wuhuan/sanbaihuan 的
    任务级签名键兜底可能对同一帧先后调用；按帧对象身份缓存后只付一次
    ~0.17s 的 2x OCR。异常按无结果处理。

    2026-12-18 跨轮询复用：TrackGate 在 min_interval/像素相等窗口内复用
    面板 OCR 结论，follow 每轮询新建 img_np（paste_track 新帧），旧缓存
    只按帧身份命中——漏检持续时每轮询（0.2s/0.5s）都重跑一次 2x OCR。
    改为按「任务块区域 + 裁剪像素」复用：面板内容未变（区域与像素和
    上次 2x 识别完全相同，OCR 确定性同结果）直接复用，面板像素变化
    （任务推进/面板漂移/背景动画穿帮）才重新识别。不能用 items 对象
    身份作跨轮询键：follow 每轮询合并新列表（extras 链共享帧缓存以
    id(items) 作轮询键，保持对象身份跨轮询复用会让 wubei/kezhan 等
    共享帧缓存误判同轮询而读到陈旧帧与位置，2026-12-18 显形镜行走中
    误判站定反复点寻路链接教训）。日志统一在此 10s 节流打一条（仅实际
    执行 OCR 时），各调用方不再各自打重复日志。
    """
    global _ZOOM_CACHE_REF, _ZOOM_CACHE_ITEMS, _ZOOM_CACHE_REGION, \
        _ZOOM_CACHE_CROP, _ZOOM_LOG_AT
    if img_np is None:
        return []
    if img_np is _ZOOM_CACHE_REF:
        return _ZOOM_CACHE_ITEMS
    img_np = np.asarray(img_np)
    region, crop = _task_block_crop(img_np)
    if crop is None:
        _ZOOM_CACHE_REF = img_np
        _ZOOM_CACHE_ITEMS = []
        _ZOOM_CACHE_REGION = None
        _ZOOM_CACHE_CROP = None
        return _ZOOM_CACHE_ITEMS
    if _ZOOM_CACHE_CROP is not None and _ZOOM_CACHE_REGION == region \
            and _ZOOM_CACHE_CROP.shape == crop.shape \
            and np.array_equal(_ZOOM_CACHE_CROP, crop):
        # 面板任务块像素与上次 2x 识别完全相同 → OCR 结果必然相同
        _ZOOM_CACHE_REF = img_np  # 同帧后续调用走对象身份快路径
        return _ZOOM_CACHE_ITEMS
    try:
        _ZOOM_CACHE_ITEMS = ocr_task_block_zoom(img_np)
    except Exception:
        _ZOOM_CACHE_ITEMS = []
    _ZOOM_CACHE_REF = img_np
    _ZOOM_CACHE_REGION = region
    _ZOOM_CACHE_CROP = crop.copy()
    if _ZOOM_CACHE_ITEMS and time.time() - _ZOOM_LOG_AT >= 10.0:
        _ZOOM_LOG_AT = time.time()
        log(f"{log_prefix}追踪面板 OCR 漏检，任务块 2x 重识别恢复读取"
            f"（{len(_ZOOM_CACHE_ITEMS)} 行）", "INFO")
    return _ZOOM_CACHE_ITEMS


class TrackGate:
    """追踪面板差分门（follow 轮询与各任务领取校验循环共用）。

    一个任务阶段一个实例（如 follow_task 每轮新建）。战斗帧不要喂给
    ocr()——战斗 UI 覆盖面板会污染门缓存（调用方须先做战斗判定）。

    min_interval：面板 OCR 节奏上限（秒）。follow 轮询用默认值
    （TRACK_GATE_MIN_INTERVAL=2.0，行走期封顶面板 OCR 频率）；领取
    校验循环传 0（短窗口关键检测，任务渲染后须下一轮即检出——限频
    会让 poll 1 的「未出现」结论复用 2s，任务 ~1s 渲染后被 2x 重识别
    兜底捡走，每次领取多 3-4s，实测 2026-10-28）。

    walk_skip：行走期跳过周期面板 OCR（仅 wuhuan/xuanshu/kezhan 的
    follow 轮询开启，其余调用方默认关闭零影响）。行走中任务文案只在
    到达/交互（站定）后变化，五环追踪面板的倒计时行却逐秒刷新——
    像素门被它每秒击穿，面板 OCR 实际退化成 2s 一次空转（墙钟
    ~11%/CPU ~30%，单次 224ms/594ms，见 docs/performance.md）；
    2026-12-04 用户方案：行走中不做周期面板 OCR。安全帧沿用
    TRACK_GATE_MAX_SKIP（5s，复用校准值不新增），行走→站定首帧
    强制刷新（到达后的任务推进立即检出，不吃 2s 节奏上限）。
    """

    def __init__(self, min_interval=TRACK_GATE_MIN_INTERVAL,
                 walk_skip=False):
        self.crop = None        # 上轮门区域像素
        self.items = None       # 上轮面板 OCR 结论
        self.ocr_at = 0.0       # 上轮面板 OCR 时间（兜底限频）
        self.min_interval = min_interval
        self.region = None      # 上轮内容区（paste_track 贴同一区域）
        self.walk_skip = walk_skip  # 行走期跳过周期 OCR（见类文档）
        self._walk_gated = False    # 上轮按「行走中」复用（站定首帧强制刷新）

    def ocr(self, img, skip_when_absent=False, walking=None, force=False):
        """面板 OCR 三态门：节奏上限 → 像素相等 → 全量 OCR。

        1. 距上次 OCR 不足 min_interval：一律复用（世界像素变化/面板
           动画不击穿门，任务变化检测时延 ≤ 该间隔；min_interval=0
           时此门禁用）
        2. 门区域像素与上次 OCR 帧相等且未超 MAX_SKIP：复用（OCR 确定性，
           逐字等价）
        3. 其余：全量面板 OCR（含 MAX_SKIP 兜底强制刷新）
        面板内容区每帧由标题条模板动态定位（面板漂移时区域与门跟随）；
        模板未命中回退静态 TRACK_REGION（原行为）。

        skip_when_absent：标题条模板未命中时直接返回空列表，跳过区域
        OCR。只给「空结论不触发重试/重领」的调用用（领取校验：无追踪
        面板的账号/快捷寻路次数用尽后面板缺席，逐轮白付 ~0.9s；
        面板恢复的下一帧模板命中即恢复正常 OCR）。默认 False 保持
        原语义（面板被遮挡/瞬态漏检时仍回退静态区域 OCR）。

        walking：调用方已算的行走信号（True 行走 / False 站定 /
        None 无法判断）。仅 walk_skip=True 时生效：行走中不做周期
        OCR（复用缓存，保留 MAX_SKIP 安全帧），站定首帧强制刷新。
        默认 None 不启用（领取校验等调用方与旧行为一致）。

        force：跳过节奏上限/像素相等门强制全量 OCR——仅给战斗结束
        后的任务切换短窗口用（战斗结束瞬间追踪文案更新常晚于首帧，
        默认 2s 节奏上限把新签名检出拖到 4~5s，2026-12-26 抓鬼实测；
        调用方限定短窗口，窗口外恢复常规门控）。
        """
        img_np = np.asarray(img)
        region = track_content_region(img_np)
        self.region = region  # 与本次 OCR 同区域（未命中为 None → paste 回退静态）
        if region is None and skip_when_absent:
            # 面板缺席：没有任何任务行可读。清门缓存——面板恢复后
            # 必须按新帧重新 OCR，不能复用空结论
            self.crop = None
            self.items = []
            self.ocr_at = 0.0
            self._walk_gated = False
            return self.items
        l, t, r, b = region or TRACK_REGION
        gl, gt = l, t
        gr = min(img_np.shape[1], gl + TRACK_GATE_W)
        gb = min(img_np.shape[0], gt + TRACK_GATE_H)
        crop = img_np[gt:gb, gl:gr]
        now = time.time()
        if self.walk_skip and self.crop is not None:
            if walking is True:
                # 行走中：不做周期面板 OCR（倒计时行逐秒刷新会击穿像素
                # 门，行走中任务文案不会变）；保留 MAX_SKIP 安全帧。
                if self._walk_gated and not force \
                        and now - self.ocr_at < TRACK_GATE_MAX_SKIP:
                    return self.items
                self._walk_gated = True
            elif self._walk_gated:
                # 行走→站定：强制刷新一次，到达后的任务推进立即检出
                # （跳过 min_interval/像素相等门）
                self._walk_gated = False
                force = True
        if not force:
            if self.crop is not None and now - self.ocr_at < self.min_interval:
                return self.items
            # 门区域随标题条动态定位，面板拖动/贴屏幕底部时裁剪高度会变
            # （实测 (200,200,3) → (136,200,3)）；形状不同直接视为变化做
            # 全量 OCR——不先比形状会触发 numpy 广播异常（2026-11-08 修罗）
            if (self.crop is not None and crop.shape == self.crop.shape
                    and (crop == self.crop).all()
                    and now - self.ocr_at < TRACK_GATE_MAX_SKIP):
                return self.items
        items, _ = game_map.ocr_region(img, (l, t, r, b))
        self.crop, self.items, self.ocr_at = crop, items, now
        return items

    def paste_track(self, img, img_np):
        """把当前帧面板内容区裁剪贴入掩码帧（像素判定用，不复用陈旧像素）。

        顶部上探 40px 覆盖标题条：掩码帧随后会交给 track_task 做
        左列界定位（track_content_region），标题条像素不在帧内则模板
        定位失败、左列界退回绝对坐标（面板漂移后锚点误拒）——
        2026-11-08 修罗确认轮询链路教训。上探行不影响 OCR 行判定
        （items 均在内容区 t 之下）。
        """
        l, t, r, b = self.region or TRACK_REGION
        t = max(0, t - 40)
        img_np[t:b, l:r] = np.asarray(img)[t:b, l:r]


def green_mask(region, min_g):
    """绿色像素掩码（G 通道亮度与色相判定）。"""
    g = region[:, :, 1].astype(int)
    r = region[:, :, 0].astype(int)
    b = region[:, :, 2].astype(int)
    return (g > min_g) & (g > r + GREEN_DOMINANCE) & (g > b + GREEN_DOMINANCE)


def green_ratio(img_np, rect, min_g=GREEN_MIN_G):
    """文字区域内绿色像素占比。"""
    region = img_np[rect[1]:rect[3], rect[0]:rect[2]]
    if region.size == 0:
        return 0.0
    return float(green_mask(region, min_g).mean())


def bright_green_ratio(img_np, rect):
    """文字区域内亮绿像素（链接文字/下划线）占比。"""
    return green_ratio(img_np, rect, min_g=GREEN_BRIGHT_MIN)


def is_green_text(img_np, rect):
    """判断文字区域内是否存在绿色像素（覆盖文字与下划线）。"""
    return green_ratio(img_np, rect) > GREEN_MIN_RATIO


def _col_runs(cols):
    """列号序列拆为连续段，返回 [(start, end), ...]（升序）。"""
    runs = []
    if not len(cols):
        return runs
    start = prev = cols[0]
    for c in cols[1:]:
        if c != prev + 1:
            runs.append((int(start), int(prev)))
            start = c
        prev = c
    runs.append((int(start), int(prev)))
    return runs


def underline_runs(img_np, x0, y0, x1, y1, min_len=20, all_runs=False):
    """区域内亮绿实线下划线（逐行取最长段或全部达标段），全帧坐标。

    统一「下划线 = 链接专属标记」的像素规则（亮绿 GREEN_BRIGHT_MIN、
    色相占优、连续 ≥min_len：文字笔画连排实测 ≤13px、下划线 ≥30px，
    20px 可区分）。下划线可能只覆盖行尾可点击部分、也可能落在 OCR
    框外——has_underline / green_text_center / content_underline_point /
    给与链接下一行定位 / 客栈阵法关键词定位共用本函数，规则单点维护。

    返回 [(row_y, start_x, end_x), ...]（自上而下）；无命中返回 []。
    默认每行只返回最长段（单选链接定位）；all_runs=True 返回该行全部
    达标段（同行多个链接按 x 配对时使用，如客栈阵法/印关键词）。
    按 x 在同行多段中选最近段（min_len 更小、gap 合并）走
    underline_point（规则不同，不共用）。
    """
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1 = min(img_np.shape[1], int(x1))
    y1 = min(img_np.shape[0], int(y1))
    if x1 - x0 < min_len or y1 - y0 < 1:
        return []
    mask = green_mask(img_np[y0:y1, x0:x1], GREEN_BRIGHT_MIN)
    runs = []
    for row_i in range(mask.shape[0]):
        cols = np.where(mask[row_i])[0]
        if cols.size < min_len:
            continue
        row_runs = [run for run in _col_runs(cols)
                    if run[1] - run[0] + 1 >= min_len]
        if not row_runs:
            continue
        if not all_runs:
            row_runs = [max(row_runs, key=lambda run: run[1] - run[0])]
        for start, end in row_runs:
            runs.append((y0 + row_i, x0 + int(start), x0 + int(end)))
    return runs


def green_text_center(img_np, rect, prefer_underline=True):
    """定位文字区域内绿色像素的点击中心。

    OCR 可能把描述文字与绿色链接合并成一行（绿字只占行的一部分，
    甚至整行描述都与链接同色），此时按整行绿色像素中心点击会点错。

    prefer_underline=True（任务追踪链接）：优先点击链接下划线——在 OCR 框
    底边 ±3px 内找实线亮绿行（≥20px 连续列段），点击该行上方 2px
    （下划线是链接专属，不点到文字下方；下划线可能只覆盖行尾的可点击
    部分，如「去找大唐边境(193,144)惯骗」仅「惯骗」可点击）。
    prefer_underline=False（对话框选项）：不检测下划线——按亮绿/绿色像素
    的纵向中心与最长连续列段定位，落在选项文字本体上（OCR 框的余白或
    邻行文字不干扰）。
    依次退回亮绿像素、任意绿色像素，再退回区域中心。
    """
    region = img_np[rect[1]:rect[3], rect[0]:rect[2]]
    if region.size == 0:
        return (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    if prefer_underline:
        # 下划线检测：下划线是文字下方的一行实线亮绿。下划线可能只覆盖
        # 行尾的可点击部分——如「去找大唐边境(193,144)惯骗」仅「惯骗」
        # 带下划线、其余绿字不可点击，必须点在下划线段上。
        # OCR 框底常贴文字底，下划线落在框底下方 0~6px（五环折行链接
        # 实测续行下划线在框底 4px 外、旧 ±3px 窗口漏检——2026-10-14）。
        # 窗口上探到 -10：OCR 框底可能比文字底低出数 px（下划线落在
        # 框内框底上方，实测链接行框底 291、下划线 287 被旧 -3 窗口
        # 漏检——2026-10-23 玄枢轶闻）。实线连排阈值保证上方邻行文字
        # 顶部不会误判。规则：框底 -10~+8px 内找含 ≥20px 连续亮绿列段
        # 的行（文字行笔画连排实测 ≤13px，下划线实测 ≥30px），自上而下
        # 取首个命中行，点击列段中心上方 2px。
        y0 = max(0, rect[3] - 10)
        y1 = min(img_np.shape[0], rect[3] + 9)
        # 窗口右探 +60：链接行被 OCR 拆碎时坐标碎片框（如「(13，47)」）
        # 不含行尾下划线（下划线在「情缘」文字下，框右 0~30px 外，实测
        # 2026-10-31 五环链接），框内检不到即退化为点碎片文字中点、
        # 点不中链接；纵向仍限框底 -10~+8px 带（邻行下划线不在此带），
        # 右探不会误抓邻行下划线
        for row_y, start, end in underline_runs(
                img_np, rect[0] - 2, y0, rect[2] + 60, y1):
            # 下划线上方 2px，容 ±2px 点击抖动；中心取段起点 + 段长//2
            return (int(start + (end - start + 1) // 2), int(row_y - 2))
    # 亮绿/绿色像素回退：链接是行尾部分（描述+链接同行，如「去找大唐
    # 边境(193,144)惯骗」仅「惯骗」可点击）——下划线未检测到时取最右侧
    # 文字块中心（≥8px 段优先），落在行尾链接上而非描述行中间
    # （五环折行链接 2026-10-14 实测点中描述文字 (101,253)）。
    # 纵向取绿色行块底部上方 2px（与下划线点击规则同款）：链接可点区
    # 在文字行下半部，行块纵向中心/顶部点击会落空——实测玄枢轶闻领取后
    # 首点击 (121,273) 点在链接顶端无反应，全部成功点击均贴近行底
    # （2026-10-23）。对话框选项（prefer_underline=False）保持纵向中心。
    for min_g in (GREEN_BRIGHT_MIN, GREEN_MIN_G):
        mask = green_mask(region, min_g)
        cols = np.where(mask.any(axis=0))[0]
        rows = np.where(mask.any(axis=1))[0]
        if cols.size:
            runs = _col_runs(cols)
            tail = [r for r in runs if r[1] - r[0] + 1 >= 8] or runs
            cx = int(rect[0] + (tail[-1][0] + tail[-1][1]) // 2)
            if prefer_underline:
                # 底部只取行尾文字块列范围内最底绿色行：整框最底绿色行
                # 可能属于下方邻行——OCR 框偏高吞入邻行顶部笔画时会把
                # 点击推落至文字下方空处（客栈擂台链接 2026-10-28 实测：
                # 链接行框底 274、天 字底 267，「竺武士」顶笔画 271-274
                # 漏入框内，旧公式点击 (211,272) 落在天 字下方 5px 空处
                # 失败、任务空转 ~2 分钟）。行尾块列范围内含本行下划线时
                # （框底 ≥ 下划线行），点击点恰在下划线上方 2px，与
                # 下划线路径同款
                t0, t1 = tail[-1]
                tail_rows = np.where(mask[:, t0:t1 + 1].any(axis=1))[0]
                cy = max(rect[1], int(rect[1] + tail_rows.max() - 2))
            else:
                cy = int(rect[1] + (rows.min() + rows.max()) // 2)
            return cx, cy
    return (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2


def has_underline(img_np, rect):
    """文字框底边 -10~+8px 内是否存在实线亮绿下划线（≥20px 连续列段）。
    描述行与链接行同为绿字时用它区分（客栈答题任务描述行「洛阳城正
    举办幸运五十二答题」与链接行「大会，去找答题大赛主办人」均绿，
    按首个绿行点击点错——实测 2026-10-13）。检测规则与
    green_text_center 的下划线定位一致（窗口一致、均自上而下扫描）：
    文字行笔画连排实测 ≤13px、下划线实测 ≥30px，20px 阈值可区分；
    下划线可落在框底 0~6px 外（折行续行实测 4px 外——2026-10-14），
    故窗口下探到 +8；窗口上探到 -10（OCR 框底可能比文字底低出数 px，
    下划线在框内被旧 -3 窗口漏检——2026-10-23 玄枢轶闻实测框底 291、
    下划线 287）；邻行文字顶部（行距仅 ~18px）会落进检测窗口但
    连排长度不达标，不构成误判。右探与 green_text_center 同款 +60
    （坐标碎片框不含行尾下划线，2026-10-31 五环实测）。
    """
    return bool(underline_runs(img_np, rect[0] - 2, rect[3] - 10,
                               rect[2] + 60, rect[3] + 9))


def underline_point(img_np, rect, x):
    """在一行多个绿字链接中按近似 x 定位目标链接的下划线点击点。

    追踪面板一行内可能有多个绿色链接（如星魂归位「应带到箕之星宿石、
    房之星宿」两个星宿石链接、五庄封印「水藏之位和火藏之位」），
    整行绿字中心会点错。下划线段是链接专属标记：按文本内字符位置
    按比例映射到框内 x，再取距该 x 最近的亮绿下划线段中心（行框底
    -10~+8px、亮绿 ≥8px 连续段、点击下划线上方 2px）。规则同
    green_text_center 的下划线路径，但以 x 提示选择目标段而非最长段。
    （2026-11-10 五庄封印实机；2026-11-17 下沉到本模块供星魂归位复用。）
    未检测到下划线返回 None（调用方自行退回文字块坐标）。
    """
    l, t, r, b = rect
    y0 = max(0, b - 10)
    y1 = min(img_np.shape[0], b + 9)
    x0 = max(0, l - 2)
    x1 = min(img_np.shape[1], r + 60)
    if y1 <= y0 or x1 <= x0:
        return None
    mask = green_mask(img_np[y0:y1, x0:x1], GREEN_BRIGHT_MIN)
    best = None
    for yy in range(mask.shape[0]):
        cols = np.where(mask[yy])[0]
        if cols.size < 8:
            continue
        runs = []
        start = prev = int(cols[0])
        for c in cols[1:]:
            c = int(c)
            if c - prev <= 2:
                prev = c
            else:
                runs.append((start, prev))
                start = prev = c
        runs.append((start, prev))
        for a, bb in runs:
            if bb - a + 1 < 8:
                continue
            cx = x0 + (a + bb) // 2
            dist = abs(cx - x)
            if best is None or dist < best[0]:
                best = (dist, (cx, y0 + yy - 2))
    return None if best is None else best[1]


def content_underline_point(img_np, arect, content):
    """内容区亮绿下划线定位：链接行被区域 OCR 漏读时的兜底点击点。

    2026-12-04 300环「贵人相助」实测：区域快引擎把「到五指山抓回出逃的
    召唤兽宝宝（猴宝宝…）」的链接行整行漏读，只读到括号内的绿字召唤兽
    名（「宝（猴宝宝、」+「宝宝）并将其带回给主人」，且合并框把链接行
    下划线吞进自己顶部）；行级选择点中非链接绿字，人物不起步，寻路
    停滞看门狗每 15s 重复补点同一位置。下划线是链接专属标记：在锚点
    下方、内容行纵向范围内（与内容采集同窗口）扫亮绿实线，命中即按
    green_text_center 下划线约定点击（段中心、下划线上方 2px）。
    横向范围取锚点与内容行的并集，不扫面板外的世界像素。

    返回 (x, y)；内容区内无 ≥20px 连续亮绿实线段返回 None。
    """
    y0 = max(0, int(arect[3]) - 2)
    y1 = min(img_np.shape[0],
             max(int(it[1][3]) for it in content) + 8)
    x0 = max(0, min([int(arect[0])] + [int(it[1][0]) for it in content]))
    x1 = min(img_np.shape[1],
             max([int(arect[2])] + [int(it[1][2]) for it in content]))
    runs = underline_runs(img_np, x0, y0, x1, y1)
    if not runs:
        return None
    row_y, start, end = runs[0]
    return (int((start + end) // 2), int(row_y - 2))


def merge_same_line(rows, overlap=0.6):
    """同一视觉行的 OCR 碎片合并（链接行定位用，2026-11-28 下沉自五环）。

    rows：[(rect, payload), ...]。纵向重叠 ≥overlap 视为同一行（行距约
    18px 的相邻行达不到），合并后返回按行序排列的
    [(merged_rect, [(rect, payload), ...]), ...]；members 按横向（x）
    排序——同一行被 OCR 拆碎的碎片可按阅读顺序拼接文本。
    """
    merged = []  # [ [merged_rect(list), [(rect, payload), ...]], ... ]
    for rect, payload in rows:
        for mrect, members in merged:
            if min(rect[3], mrect[3]) - max(rect[1], mrect[1]) \
                    >= overlap * min(rect[3] - rect[1], mrect[3] - mrect[1]):
                mrect[0] = min(mrect[0], rect[0])
                mrect[1] = min(mrect[1], rect[1])
                mrect[2] = max(mrect[2], rect[2])
                mrect[3] = max(mrect[3], rect[3])
                members.append((rect, payload))
                break
        else:
            merged.append([list(rect), [(rect, payload)]])
    out = []
    for mrect, members in merged:
        members.sort(key=lambda m: (m[0][0], m[0][1]))
        out.append((mrect, members))
    out.sort(key=lambda it: (it[0][1], it[0][0]))
    return out


def _is_title_line(txt):
    """标题行判定：短行且含方括号，且括号段内不含数字。

    任务标题如 洛川乱渊[水啸神踪]；内容行的回合计数如 [1/5]、
    [1/（OCR 截断）括号段内含数字，须视为内容行。
    标题左括号可能被 OCR 丢失（如 五环[五环] 读成 五环五环]），
    短行只含右括号且无数字时也按标题处理。
    追踪链接行（如 去找大唐境内(223, 21)武痴[1/5]）括号段内含数字；
    OCR 截断只剩未闭合左括号时（…武痴[）也不按标题处理，否则
    内容采集在链接行处中断（实测五环内容 0 行即由此引起）。
    标题行也会被 OCR 截断闭括号（实测「寻童归家[客栈任务」读不到
    闭括号——find_task 漏任务而 has_task 命中，客栈每轮「任务从未
    出现」假失败的根因）：标题截断与链接截断的区分信号是省略号
    （游戏对长链接行做 … 截断，标题短行无省略号）与地图坐标。
    """
    # 计数碎片行（如「1/51]」，链接行计数段被 OCR 拆出且左括号丢失）：
    # 判为内容行，否则误判为标题行会切断任务块内容采集（五环边界）
    if re.match(r"^\d+/\d+\]?$", txt.strip()):
        return False
    if len(txt) > 20:
        return False
    if not re.search(r"[\[［【\]］】]", txt):
        return False
    # 括号段内含数字（如 [1/5]）→ 内容行
    if re.search(r"[\[［【][^\]］】]*\d", txt):
        return False
    # 左括号无右括号闭合：带省略号（游戏对长链接的截断，如「…武痴[」）
    # 或含地图坐标的 → 链接截断，判内容行；否则（短行无坐标，如
    # 「寻童归家[客栈任务」）→ 标题闭括号被 OCR 截断，判标题行
    if re.search(r"[\[［【][^\]］】]*$", txt) \
            and (txt.strip().startswith("…") or MAP_COORD_RE.search(txt)):
        return False
    return True


def group_tasks(items, xmax=None):
    """把 OCR 行按标题行分组为任务列表。

    xmax：内容行行首 x 上限，默认 PANEL_MAX_X（绝对 400，居中对话框
    行行首恒 ≥400 被排除）。调用方有帧时传 panel_row_xmax(img_np)——
    面板被拖动右移后内容行仍被纳入（面板左缘 <~345 时对话框行仍被
    排除，2026-11-08 面板漂移教训）。
    """
    if xmax is None:
        xmax = PANEL_MAX_X
    tasks = []
    cur = None
    for txt, rect, score in items:
        if _is_title_line(txt):
            if cur is not None:
                tasks.append(cur)
            cur = {"title": txt, "lines": [], "text": ""}
        elif cur is not None and rect[0] < xmax:
            cur["lines"].append((txt, rect, score))
    if cur is not None:
        tasks.append(cur)
    for t in tasks:
        # 内容行按视觉自上而下排序：OCR 输出顺序不稳定（同高度碎片行
        # 会随机互换，实测五环链接行「…惯骗[」与计数行「4/5]」交替
        # 翻转，任务签名随之抖动导致重复点击）；纵向坐标排序后签名与
        # 点击目标均稳定
        t["lines"].sort(key=lambda ln: ln[1][1])
        # 中文换行拼接不加空格，跨换行文案才能直接匹配
        t["text"] = "".join(ln[0] for ln in t["lines"])
    return tasks


def read_tasks(win):
    """读取任务追踪面板中的任务列表。

    每个任务为 {'title': 标题文案, 'lines': [(txt, rect, score), ...],
    'text': 内容行拼接全文（描述换行时用此字段查找）}。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return []
    items, _ = ocr_track_read(img)
    return group_tasks(items, panel_row_xmax(np.asarray(img)))


def task_count(win):
    """任务追踪中的任务数量。"""
    return len(read_tasks(win))


# ---- 任务标题匹配的 OCR 形近字归一（2026-11-10 玄枢轶闻实测） ----
# 区域引擎缩放后小号彩色字形会把「轶」读成「铁」：任务标题
# 「玄闻辨真[玄枢轶闻]」被确定性读成「玄闻辨真[玄枢铁闻]」，has_task_in
# / find_task 全部失配——领取成功后校验判「未检测到任务」、主循环
# has_task 判无任务，反复重新领取并误点对话框选项（实测 3 分钟 10 轮）。
# 误读随裁剪几何变化（同一帧宽 430×高 330 读对、宽 300 或高 200 读错，
# 与文字颜色无关），靠固定裁剪切区无法根治（既有 260/300px 宽度校准
# 只覆盖了当时那组几何），故在标题匹配处统一归一。
# 匹配串与 OCR 文本双侧归一后再比较：真实含「铁」的文案（如铁扇公主）
# 直接搜同样可命中，不改写日志/展示文本，不影响绿字/选项等其它匹配。
_TITLE_OCR_CONFUSIONS = str.maketrans({"铁": "轶"})


def title_key(text):
    """标题匹配键：形近字归一（见 _TITLE_OCR_CONFUSIONS）。"""
    return text.translate(_TITLE_OCR_CONFUSIONS)


# 标题匹配排除前缀：其他任务追踪项也会含任务名字样，如新手任务标题
# 「完成抓鬼任务[新手任务]」/内容行「完成抓鬼任务」（用户 2026-12-26
# 实机截图）——不是抓鬼任务本身进入追踪。
_TITLE_DONE_PREFIX = "完成"


def title_hit(text, title):
    """任务标题命中：形近字归一后子串匹配，排除「完成<标题>」。

    标题前紧邻「完成」（容忍空白/标点）的命中不算；真正的任务标题行
    以任务名开头或带徽标前缀，不会以「完成」收尾。
    """
    tkey = title_key(title)
    if not tkey:
        return False
    key = title_key(text)
    start = key.find(tkey)
    while start != -1:
        prefix = key[:start].rstrip(" \t　:：，,。.·")
        if not prefix.endswith(_TITLE_DONE_PREFIX):
            return True
        start = key.find(tkey, start + 1)
    return False


def has_task_in(items, img_np, title, fallback_texts=()):
    """在 OCR 结果中判断追踪面板是否存在指定任务（判定规则见 has_task）。

    fallback_texts：标题 OCR 不可靠时的兜底匹配串（修罗实测：标题
    「修罗任务[常规玩法]」的彩色徽标前缀导致区域 OCR 整行漏检，
    has_task 误报失败——用内容链接行「前往…消灭修罗」兜底，该行
    区域 OCR 检测稳定且仅在任务存在时出现；允许绿色（链接行本身
    是绿色，标题判定才排除绿色）。

    标题/兜底串比较走 title_key 形近字归一（轶↔铁，见上）。
    """
    xmax = panel_row_xmax(img_np)
    for txt, rect, score in items:
        if title_hit(txt, title) and score >= 0.55 and rect[0] < xmax:
            if not is_green_text(img_np, rect):
                return True
    for ft in fallback_texts:
        fkey = title_key(ft)
        for txt, rect, score in items:
            if fkey in title_key(txt) and score >= 0.55 and rect[0] < xmax:
                return True
    return False


def has_task(win, title, fallback_texts=(), fast_absent=False):
    """判断任务追踪中是否存在指定任务。

    判定为追踪面板标题：位于窗口左区（x<PANEL_MAX_X）且非绿色链接文案，
    避免把居中对话框里的绿色选项误判为任务。
    fallback_texts：标题 OCR 漏检时的兜底匹配串（见 has_task_in）。
    fast_absent：标题条模板未命中且无已知遮挡面板时直接返回 False，
    跳过区域 OCR（面板缺席场景实测 ~0.22s → ~0.12s，裸进程；任务
    进程内 OCR 争用下差距更大）。默认 False 保持原语义（未命中回退
    静态区域 OCR）：领取校验等「False 会触发重试/重领」的调用不得
    开启；只给确认任务消失方向用（返程前复查、五环等待任务出现）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False
    img_np = np.asarray(img)
    region = track_content_region(img_np)
    if region is None:
        if fast_absent and not panel_occluded(img):
            return False
        region = TRACK_REGION
    items, _ = game_map.ocr_region(img, region)
    return has_task_in(items, img_np, title, fallback_texts)


def has_task_frame(win, title, fallback_texts=()):
    """截一帧并双区域 OCR 判定任务是否在追踪面板；返回 (在追踪, items, img_np)。

    items/img_np 来自 ocr_follow（追踪内容区 + 对话框区域，与 follow 轮询
    同源格式）：命中时可作为 follow_task 的 first_items 首轮复用，免去
    follow 首轮重复截图 + 双区域 OCR。未截到帧返回 (False, None, None)。
    面板缺席不做 fast_absent 早退——领取确认方向「False 触发重试」，保持
    与 has_task 默认一致的保守判定（见 has_task 说明）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False, None, None
    items, img_np = ocr_follow(img)
    return has_task_in(items, img_np, title, fallback_texts), items, img_np


def task_absent_in_frame(img, title, fallback_texts=()):
    """单帧判定追踪面板已无指定任务（任务消失确认方向，fast_absent 语义）。

    标题条模板未命中且无背包/地图遮挡面板 → 视为任务已消失（与
    has_task(fast_absent=True) 同一早退规则）；模板命中则只 OCR 内容区。
    只用于「确认任务消失」，不得用于「False 触发重试/重领」方向的判定。
    供战斗失败判定复用调用方已截帧（修罗/五倍，2026-11-14）。
    返回 (是否无任务, OCR 行)；被遮挡面板覆盖、无法确认时返回 (False, None)。
    """
    img_np = np.asarray(img)
    region = track_content_region(img_np)
    if region is None:
        if panel_occluded(img):
            return False, None
        return True, None
    items, _ = game_map.ocr_region(img, region)
    return (not has_task_in(items, img_np, title, fallback_texts)), items


def find_task(tasks, title):
    """在任务列表中查找指定任务（标题优先，其次拼接后的内容）。

    比较走 title_key 形近字归一（轶↔铁）：标题行被区域引擎读成
    「玄枢铁闻」时仍能命中（2026-11-10 玄枢轶闻实测）。
    """
    for t in tasks:
        if title_hit(t["title"], title):
            return t
    for t in tasks:
        if title_hit(t["text"], title):
            return t
    return None


def get_task(win, title):
    """读取任务追踪中指定任务的当前信息；不存在返回 None。

    返回 {'title', 'lines', 'text'} 或 None。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return None
    items, _ = ocr_track_read(img)
    return find_task(group_tasks(items, panel_row_xmax(np.asarray(img))), title)


def task_signature(task):
    """任务信息签名（标题 + 首行内容），用于检测任务信息是否变化。

    只取首行内容：任务目标文案恒在首行，尾部行（剩余时间倒计时、
    偶发合并的下一任务行等 OCR 边界噪声）不参与比较，避免任务
    未变化时因尾部行抖动导致重复点击。
    比较前剔除标点与空白（如「…玄石」与「…玄石。」视为相同）。
    """
    first = task["lines"][0][0] if task["lines"] else ""
    return norm_text(f"{task['title']}|{first}")


def task_signature_in(items, title):
    """OCR 结果中指定任务的文本签名（标题 + 首行）；无该任务或标题
    未读出返回 None。"""
    tasks = group_tasks(items)
    task = find_task(tasks, title)
    return task_signature(task) if task else None


def has_new_task_in(items, img_np, title, fallback_texts, pre_sig,
                    ratio=0.8):
    """领取校验：面板存在任务且与领取前签名不同（新任务已渲染）。

    领取前有未完成旧任务遗留面板时（如显形镜 AB 两点未命中走回
    重新领取），领取后面板刷新有延迟——裸 has_task 会立即命中旧
    任务，首轮点击追踪点到旧任务绿字、组号 pass 期间面板刷新又被
    误判为任务进展（2026-11-04 五倍日志实测）。须签名变化才确认
    新任务已渲染。pre_sig 为 None（领取前无任务）时出现即确认，
    兼容旧语义。签名相似（ratio）过滤 OCR 单字抖动，与 follow_task
    的签名相似判定同口径；标题未读出（签名为 None）不确认、等
    下一帧。
    """
    if not has_task_in(items, img_np, title, fallback_texts):
        return False
    if pre_sig is None:
        return True
    sig = task_signature_in(items, title)
    if sig is None or sig == pre_sig:
        return False
    return difflib.SequenceMatcher(None, sig, pre_sig).ratio() < ratio


def has_new_task(win, title, fallback_texts, pre_sig):
    """has_new_task_in 的窗口版（内部截图 + 面板区域 OCR）。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False
    items, img_np = ocr_track(img)
    return has_new_task_in(items, img_np, title, fallback_texts, pre_sig)


def _keyword_fallback(items, img_np, keywords, arect, require_coord=False):
    """在追踪面板区域内按关键词兜底查找绿字行（锚点内容采集失败时）。

    搜索范围：面板左列（相对动态内容区左缘的 x 界，排除居中对话框与
    任务变化浮字提示——浮字同文案同为绿色，限 PANEL_MAX_X 仍会
    被兜底点中，2026-11-08 玄枢轶闻教训；面板漂移时左列跟随）、锚点行
    下方（容 OCR 纵向抖动；arect 为 None 时不限纵向——标题行被区域 OCR
    整行漏检、锚点定位失败时用）；不过滤标题行判定（子目标行可能被
    误判为标题行）。返回 (txt, rect) 或 None。
    require_coord：候选行须含地图坐标——五环子目标行「24载的替身
    [1/5]」与链接行同含子目标关键词、同为亮绿带下划线（实测
    2026-10-31），兜底点击必须靠坐标区分，否则点中子目标行。
    """
    # 左列界相对动态内容区左缘；img_np 为掩码帧时 paste_track 已上探
    # 覆盖标题条、模板定位仍可用。定位失败回退绝对左列界（原行为）
    region = track_content_region(img_np)
    base = (region or TRACK_REGION)[0]
    lo, hi = base - 10, base + ANCHOR_MAX_X
    cands = []
    for txt, rect, score in items:
        if score < 0.55 or not (lo <= rect[0] < hi):
            continue
        if arect is not None and rect[1] < arect[3] - 30:  # 锚点行下方（容抖动）
            continue
        if not any(kw in txt for kw in keywords):
            continue
        if require_coord and not MAP_COORD_RE.search(txt):
            continue
        if not is_green_text(img_np, rect):
            continue
        cands.append((txt, rect))
    if not cands:
        return None
    # 优先含亮绿（链接文字/下划线）的行，取最靠上者
    bright = [c for c in cands if bright_green_ratio(img_np, c[1]) > 0] or cands
    return min(bright, key=lambda c: c[1][1])


def track_task(win, title, text=None, green_index=0, retries=4, retry_interval=1.5,
               green_order=None, green_picker=None, fallback_keywords=None,
               pre_items=None, require_coord=False):
    """跟踪任务：点击任务内容的绿色带下划线文案。

    默认点击第一个绿色文案（green_index=0）；指定 text 时先在内容
    （含跨换行拼接）中查找该文案再点击所在行。
    green_order：顺序关键词列表（如 青龙→白虎→朱雀→玄武）。任务同时出现
    多个可点击绿字且须按序点击时使用：选中最早出现在列表中的关键词所在
    绿字行（跳过跨行合并逻辑，关键词行即目标）；关键词均未命中时退回
    第一个绿字。
    green_picker：精确点击回调 (items, img_np) → (x, y) 或 None。行级
    选择无法区分同一行内的多个绿字时使用（如绿字掩码 OCR 定位关键词）；
    返回坐标则直接点击，返回 None 时回退行级选择。
    fallback_keywords：内容采集兜底关键词列表（如五环子目标
    「替身/武痴/盗号贼/食婴鬼」）。锚点下方内容行采集为空或其中无绿字时，
    直接在追踪面板区域内按关键词匹配绿字行点击，规避内容采集的几何
    过滤与标题行误判。
    pre_items：调用方刚完成 OCR 的 (items, img_np)（如 follow_task 复用
    内层轮询的最近一帧），首次尝试跳过截图+OCR，省约 1.2s。
    任务刚领取时内容行可能尚未渲染（标题已出现、内容为空），
    内容为空时自动重试等待渲染。
    require_coord：点击目标行须含地图坐标（链接行专属标记）。五环
    链接行被区域 OCR 漏读/拆碎时，行级兜底会点中子目标行（替身行
    同为亮绿带下划线）或沾绿的剩余时间行（OCR 框重叠，实测
    2026-10-31）；启用后坐标行未检出即等待重试、最终失败，绝不
    做行级兜底点击。关键词兜底同样按坐标过滤。
    链接证据缺失（绿字存在但既无下划线行、也无坐标行）时，按需做
    一次增强重识别并用完整行集重走选择（见绿字选择分支注释）。
    返回 (是否成功, 描述)。
    """
    last_img_np = None
    last_anchor_txt = ""
    last_content = []
    last_items = []
    last_arect = None
    # 低对比度补偿状态：pending_enhanced 为同一帧的增强重识别结果
    # （(items, img_np)），下一轮直接解析不再截图；enhanced_tried 保证
    # 每次跟踪只补偿一次（增强帧仍无绿字则回到正常重试/失败）。
    pending_enhanced = None
    enhanced_tried = False
    for attempt in range(retries + 1):
        is_enhanced = pending_enhanced is not None
        if is_enhanced:
            items, img_np = pending_enhanced
            pending_enhanced = None
        elif attempt == 0 and pre_items is not None:
            items, img_np = pre_items
        else:
            img = win.capture(force_activate=False)
            if img is None:
                return False, "窗口截图失败"
            items, img_np = ocr_follow(img)

        # 面板左列 x 界：相对动态内容区左缘（面板漂移时左列跟随）。
        # 2026-11-08 实测：面板被拖动到 x≈256 后，绝对 ANCHOR_MAX_X=180
        # 把真实标题行（rect[0]=270）拒之门外 → 锚点/兜底全空、修罗
        # 每轮「任务追踪中未找到」死循环。左界 region_l-10 容忍 OCR
        # 框抖动并排除固定在窗口左侧的浮字提示（面板右移后浮字在
        # 区域左缘之外）；右界 region_l+ANCHOR_MAX_X 保持浮字/对话框
        # 劫持防护（浮字提示距面板左列 ≥200px，2026-11-08 教训）。
        # img_np 为掩码帧（确认轮询 paste_track 产物）时同样可定位
        # 标题条——paste_track 已上探覆盖标题条（见 TrackGate）
        region = track_content_region(img_np) or TRACK_REGION
        col_lo = region[0] - 10
        col_hi = region[0] + ANCHOR_MAX_X

        # 任务锚点行：优先取标题格式行（含方括号短行，_is_title_line），
        # 无标题格式行再回退短行标题文案（兼容无方括号标题）。
        # 修罗实测：「狂风修罗」（无方括号的干扰行）抢先成为锚点后，
        # 内容采集在真实标题「修罗任务[常规玩法]」处中断，内容恒 0 行
        # → 4 次渲染重试空转 ~8s 后放弃整轮。锚点必须落在追踪面板
        # 标题列（左列 x 界内）：2026-11-06 玄枢轶闻实测，对话框
        # 仍在场时标题行 OCR 抖动未过严格判定，宽松兜底命中对话框里
        # 含「玄枢轶闻」的故事行（x≈250），内容采集随之落入对话框、
        # 把 NPC 收尾台词当面板绿字点击 (261,260)（正确 (91,268)），
        # 点击无效任务卡死至人工重启——居中对话框文案不得抢锚点
        anchor_idx = None
        for i, (txt, rect, score) in enumerate(items):
            if _is_title_line(txt) and title_hit(txt, title) and score >= 0.55 \
                    and col_lo <= rect[0] < col_hi:
                anchor_idx = i
                break
        if anchor_idx is None:
            for i, (txt, rect, score) in enumerate(items):
                if title_hit(txt, title) and score >= 0.55 and col_lo <= rect[0] < col_hi \
                        and len(txt.strip()) <= 20:
                    anchor_idx = i
                    break
        if anchor_idx is None:
            # 末兜底仅认标题格式（方括号短行）——裸文案任意位置
            # 匹配是对话框故事行劫持锚点的通道，已移除；标题行整行
            # 漏检时由 fallback_keywords 面板区关键词兜底点击。
            # 与严格/宽松两轮同限左列 x：任务变化浮字提示的小标题
            # （如「【玄枢轶闻】」，x≥200）同为标题形态，不限列即
            # 劫持锚点（2026-11-08 玄枢轶闻点错教训的锚点侧通道）
            for i, (txt, rect, score) in enumerate(items):
                if _is_title_line(txt) and title_hit(txt, title) and score >= 0.55 \
                        and col_lo <= rect[0] < col_hi:
                    anchor_idx = i
                    break
        if anchor_idx is None:
            # 增强帧标题误读/漏检：补偿帧不判失败，回到正常重试（正常
            # 帧此分支直接返回，不能因一次增强重识别丢掉后续重试机会）
            if is_enhanced:
                # 补偿帧与正常帧同源（同一次截图）：标题文案读不出时按
                # 正常帧锚点矩形在同一视觉行找锚点行，继续内容采集。
                # 2026-12-10 玄枢轶闻实测：贴回标题条后增强帧只读出截断
                # 标题「玄闻辨真[玄」（整帧 3x 对比度下 det 把标题行截断），
                # title_key 匹配失败 → 补偿结果整份丢弃，track_task 连续
                # 失败 8 分钟——而白字内容行只有增强帧读得出（正常帧内容
                # 0 行）。行位一致是可靠几何证据，标题文案读不全不阻塞。
                if last_arect is not None:
                    for i, (txt, rect, score) in enumerate(items):
                        if score < 0.55 or not (col_lo <= rect[0] < col_hi):
                            continue
                        ov = min(rect[3], last_arect[3]) \
                            - max(rect[1], last_arect[1])
                        if ov >= 0.6 * min(rect[3] - rect[1],
                                           last_arect[3] - last_arect[1]):
                            anchor_idx = i
                            break
                if anchor_idx is not None:
                    log(f"[任务追踪] 「{title}」增强帧标题未读出，"
                        f"按同帧锚点行位继续内容采集", "INFO")
                else:
                    log(f"[任务追踪] 「{title}」增强重识别未读到标题，回退正常重试", "INFO")
                    time.sleep(retry_interval)
                    continue
            else:
                # 标题行被区域 OCR 漏检（修罗实测：彩色徽标前缀致整行缺失）
                # 时，用关键词兜底直接点面板左区的绿字链接行（内容行即
                # 跟踪目标，无锚点纵向约束）——否则跟踪失败整轮重试
                if fallback_keywords:
                    fb = _keyword_fallback(items, img_np, fallback_keywords, None,
                                           require_coord=require_coord)
                    if fb is not None:
                        txt, rect = fb
                        cx, cy = green_text_center(img_np, rect)
                        human_click(win, cx, cy)
                        log(f"[任务追踪] 已点击「{title}」绿色文案（标题漏检兜底）: "
                            f"{txt} @ ({cx},{cy})", "SYS")
                        return True, f"已跟踪「{title}」（标题漏检兜底: {txt}）"
                return False, f"任务追踪中未找到「{title}」"
        arect = items[anchor_idx][1]
        last_img_np = img_np
        last_anchor_txt = items[anchor_idx][0]
        last_items = items
        last_arect = arect

        # 内容行：锚点下方、横向交叠、至下一个标题行或纵向超过 150px 为止（描述换行）。
        # 行首须在面板左列（col_lo ≤ rect[0] < col_hi，相对动态区域左缘——
        # 面板漂移时左列跟随）：任务变化瞬间游戏弹同文案的绿色浮字提示
        # （距面板左列 ≥200px），横向交叠过滤（标题 rect 右缘 +40）拦不住
        # 紧邻的浮字行；过渡帧面板链接下划线/绿字判定失败时浮字行按 y
        # 排序抢先成为点击目标——2026-11-08 玄枢轶闻点中浮字 (260,260)
        # 而非链接 (91,268)，任务卡死 4 分钟。真实面板内容行（含折行
        # 续行）恒从区域左缘 x≈+11~54 起。左列外的「标题形态」行（浮字
        # 小标题/对话框括号行）不再截断内容采集：旧逻辑在此 break 会把
        # 其后的真实链接行一并丢掉
        content = []
        dropped = []  # 左列外行（浮字/提示/对话框行）：记录并从像素帧抹除
        for txt, rect, score in items[anchor_idx + 1:]:
            if rect[1] - arect[3] > 150:
                break
            if col_lo <= rect[0] < col_hi and _is_title_line(txt):
                break
            if rect[0] < arect[2] + 40 and rect[2] > arect[0] - 40:
                if col_lo <= rect[0] < col_hi:
                    content.append((txt, rect, score))
                else:
                    dropped.append((txt, rect))
        if dropped:
            log(f"[任务追踪] 「{title}」忽略左列外内容行: "
                + " | ".join(f"「{t}」" for t, _r in dropped), "INFO")
            # 把左列外行的矩形区域从像素帧抹黑（拷贝防污染调用方帧）：
            # 浮字与链接行框可横向重叠（浮字 x≈200 起、链接框右缘≈216），
            # 重叠区内的浮字绿色像素会污染 is_green_text/has_underline/
            # green_text_center——过渡帧链接下划线未检出时，浮字像素的
            # ≥8px 连续列段会抢走点击目标（点浮字无效，2026-11-08 教训
            # 的残留通道）。抹黑后判定只看面板行自身像素：自身绿字弱
            # 即走「内容可见但无绿字」重试，绝不借浮字像素点击
            img_np = img_np.copy()
            for _txt, _rect in dropped:
                l0, t0, r0, b0 = _rect
                img_np[t0:b0, l0:r0] = 0
            last_img_np = img_np  # 失败诊断的绿字占比与判定同口径（抹黑后）
        # 内容行按视觉自上而下排序（OCR 行序不稳定，五环链接行与计数行
        # 实测随机互换，点击目标随之摆动）；排序后首个绿字恒为链接行
        content.sort(key=lambda it: it[1][1])
        last_content = content

        if text is not None:
            # 指定文案：单行命中优先；跨换行时在拼接全文（无空格）确认存在后点击第一个绿色文案
            hit = [it for it in content if text in it[0]]
            if hit:
                content = hit
            elif text not in "".join(t[0] for t in content):
                if attempt < retries and not content:
                    log(f"[任务追踪] 「{title}」内容尚未渲染（第 {attempt + 1} 次），等待后重试", "INFO")
                    time.sleep(retry_interval)
                    continue
                return False, f"「{title}」内容中未找到文案「{text}」"
            else:
                log(f"[任务追踪] 文案「{text}」跨换行，点击第一个绿色文案", "WARN")

        green = [it for it in content if is_green_text(img_np, it[1])]
        if green:
            # 精确点击回调优先：调用方可用绿字掩码 OCR 等方式精确定位并返回
            # 点击坐标（如同一行内多个绿字须按序点击，行级选择无法区分）
            if green_picker is not None:
                pt = green_picker(items, img_np)
                if pt == PICK_FAIL:
                    # 调用方判定当前帧无法安全定位（如玄枢轶闻封印阶段
                    # 链接下划线不齐）：等待重试而不是行级兜底点击——
                    # 兜底点错会把任务卡死，比晚几秒点更糟
                    if attempt < retries:
                        log(f"[任务追踪] 「{title}」精确定位暂不可用"
                            f"（第 {attempt + 1} 次），等待后重试", "INFO")
                        time.sleep(retry_interval)
                        continue
                    return False, f"「{title}」精确定位不可用，已拒绝行级兜底点击"
                if pt is not None:
                    human_click(win, pt[0], pt[1])
                    log(f"[任务追踪] 已点击「{title}」绿色文案（精确定位）@ ({pt[0]},{pt[1]})", "SYS")
                    return True, f"已跟踪「{title}」（精确定位 @({pt[0]},{pt[1]})）"
            # 优先选择含亮绿（链接文字/下划线）的行：
            # 暗绿可能是整行描述文字染色，其亮绿部分才是真正的链接
            pool = [it for it in green if bright_green_ratio(img_np, it[1]) > 0] or green
            # 坐标行优先（仅无 green_order 的任务）：链接行恒含地图坐标
            # (x, y)（如「去找大唐边境(358, 21)惯骗[」），描述行与计数
            # 碎片行不含——五环实测点击目标在描述行 (54,285) 与链接
            # 下划线 (197,268) 间漂移。按顺序点击的任务（客栈四象封印）
            # 保持关键词选择，不受坐标约束
            coord_pool = None
            if green_order is None:
                # 下划线优先：下划线是链接专属标记，带下划线的行才是点击
                # 目标——描述行同为绿字时按坐标行/首个绿行点击会点错
                # （客栈答题描述行 2026-10-13、五环折行链接 2026-10-14
                # 实测）。折行链接（「…(166,222)食婴」+「鬼手下的手下」）
                # 坐标行的 OCR 框可能裁掉行尾链接、下划线落框外检测不到，
                # 而续行下划线完整——先按下划线选行，再在其中按坐标收紧
                underline_pool = [it for it in pool
                                  if has_underline(img_np, it[1])]
                if underline_pool:
                    pool = underline_pool
                elif text is None and green_index == 0 and not require_coord:
                    # 所有绿字行的框底都检不到下划线：链接行可能被区域
                    # OCR 整行漏读（2026-12-04 300环贵人相助：「到五指山…」
                    # 整行缺失，只剩括号内绿字召唤兽名，行级兜底点中
                    # 非链接绿字，人物不寻路）。下划线是链接专属标记——
                    # 内容区像素扫描命中即点，避免点到描述/名称绿字。
                    # 指定文案/序号或要求坐标的多链接场景不做像素兜底，
                    # 仍按原行级选择。
                    pt = content_underline_point(img_np, arect, content)
                    if pt is not None:
                        human_click(win, pt[0], pt[1])
                        log(f"[任务追踪] 已点击「{title}」绿色文案"
                            f"（下划线定位）@ ({pt[0]},{pt[1]})", "SYS")
                        return True, (f"已跟踪「{title}」"
                                      f"（下划线定位 @({pt[0]},{pt[1]})）")
                coord_pool = [it for it in pool if MAP_COORD_RE.search(it[0])]
                if coord_pool:
                    pool = coord_pool
                elif require_coord or (
                        not underline_pool and text is None
                        and green_index == 0):
                    # 链接证据缺失（下划线/坐标行都没有）：链接行可能被
                    # 区域快引擎整行漏读。增强重识别一次（每次跟踪至多
                    # 一次），用完整行集重走锚点/内容/绿字选择——不仅修
                    # 点击目标，也让坐标行等文本判定恢复。默认单选路径
                    # 已先做过像素下划线兜底（无命中才到这里）；名称/
                    # 描述绿字无链接的帧会多付一次区域增强 OCR（~0.2s，
                    # 按需限次），换来漏读帧的正确目标。
                    if not enhanced_tried and attempt < retries:
                        enhanced_tried = True
                        enh = ocr_track_enhanced(img_np, title_rect=arect)
                        if enh:
                            log(f"[任务追踪] 「{title}」链接证据缺失"
                                f"（无下划线/坐标行），增强重识别 "
                                f"{len(enh)} 行后重试", "INFO")
                            pending_enhanced = (enh, img_np)
                            continue
                    if require_coord:
                        # 坐标行未检出：链接行被区域 OCR 漏读/拆碎，行级
                        # 兜底会点错——五环实测点中子目标行（同为亮绿带
                        # 下划线）与沾绿的剩余时间行（2026-10-31）。等待
                        # 重试而非兜底
                        if attempt < retries:
                            log(f"[任务追踪] 「{title}」链接行坐标未检出"
                                f"（第 {attempt + 1} 次），等待后重试", "INFO")
                            time.sleep(retry_interval)
                            continue
                        return False, f"「{title}」链接行坐标未检出，已拒绝行级兜底点击"
            tgt = pool[min(green_index, len(pool) - 1)]
            wrap_note = ""
            if green_order:
                # 按顺序关键词选择：最早命中的关键词所在绿字行（多绿字须按序点击）
                chosen = None
                for kw in green_order:
                    for it in pool:
                        if kw in it[0]:
                            chosen = it
                            break
                    if chosen is not None:
                        break
                if chosen is not None:
                    tgt = chosen
            else:
                # 跨行绿字：相邻绿行构成一个链接（如「那块」+「奇怪的石头」），
                # 选择亮绿像素最多的行点击（链接主体所在行，避开描述行的绿字噪声）
                cluster = [tgt]
                for other in green:
                    # 相邻判定取 other.top <= tgt.bottom + 6：换行链接的
                    # OCR 框可能相互重叠（实测描述行框底 276、链接行框顶
                    # 267，重叠 9px），abs() 会把重叠行误判为不相邻、
                    # 链接行不参与选择——2026-10-23 玄枢轶闻点击失败根因
                    if other is not tgt and other[1][1] <= tgt[1][3] + 6 \
                            and abs(other[1][0] - tgt[1][0]) < 80:
                        cluster.append(other)
                if len(cluster) > 1:
                    # 坐标行优先时只与坐标行聚簇：描述行/计数碎片行的
                    # 亮绿更多时会抢走点击目标（点击漂移根因）
                    if coord_pool:
                        cluster = [it for it in cluster if MAP_COORD_RE.search(it[0])]
                    if len(cluster) > 1:
                        # 跨行绿字簇内：下划线行优先（链接专属标记，折行
                        # 链接的下划线常只落在续行上），再比亮绿占比
                        tgt = max(cluster, key=lambda it: (
                            has_underline(img_np, it[1]),
                            bright_green_ratio(img_np, it[1])
                            or green_ratio(img_np, it[1])))
                        wrap_note = " + ".join(f"「{t[0]}」" for t in cluster if t is not tgt)
                        wrap_note += "(跨行绿字)"
            cx, cy = green_text_center(img_np, tgt[1])
            human_click(win, cx, cy)
            log(f"[任务追踪] 已点击「{title}」绿色文案: {tgt[0]}"
                + (f" + {wrap_note}" if wrap_note else "")
                + f" @ ({cx},{cy})", "SYS")
            return True, f"已跟踪「{title}」（绿色文案: {tgt[0]}{' + ' + wrap_note if wrap_note else ''}）"

        # 兜底：锚点内容行采集为空或其中无绿字时，直接在追踪面板区域内
        # 按关键词匹配绿字行点击（子目标行可能被判定为标题行、与锚点
        # 几何关系不符或超出纵向范围，导致内容采集失败）
        if not green and fallback_keywords:
            fb = _keyword_fallback(items, img_np, fallback_keywords, arect,
                                   require_coord=require_coord)
            if fb is not None:
                txt, rect = fb
                cx, cy = green_text_center(img_np, rect)
                human_click(win, cx, cy)
                log(f"[任务追踪] 已点击「{title}」绿色文案（关键词兜底）: {txt} @ ({cx},{cy})", "SYS")
                return True, f"已跟踪「{title}」（关键词兜底: {txt}）"

        # 无绿字重试：内容为空（刚领取尚未渲染）或过渡帧（实测任务变化
        # 瞬间面板重渲染，内容行置信度骤降且绿字判定失败——玄枢轶闻
        # 变化确认跳出复用确认帧，0.8%/0.0% 置信度致整轮白失败）。
        # 过渡帧重试限 2 次：真无绿字状态快速失败，由外层轮次重试兜底
        if attempt < retries and not content:
            log(f"[任务追踪] 「{title}」内容尚未渲染（第 {attempt + 1} 次），等待后重试", "INFO")
            if not enhanced_tried:
                # 低对比度补偿：白字漏检时内容可能整块缺失（见
                # TRACK_ENHANCE_CONTRAST），同一帧增强重识别一次。
                # title_rect 传锚点矩形：增强会扭曲标题字形致锚点
                # 判定失败，标题条须贴回原帧（2026-11-09 轶→铁教训）
                enhanced_tried = True
                enh = ocr_track_enhanced(img_np, title_rect=arect)
                if enh:
                    log(f"[任务追踪] 「{title}」低对比度补偿：增强重识别 "
                        f"{len(enh)} 行，重试内容采集", "INFO")
                    pending_enhanced = (enh, img_np)
                    continue
            time.sleep(retry_interval)
            continue
        if content and attempt < 2:
            log(f"[任务追踪] 「{title}」内容可见但无绿字（第 {attempt + 1} 次），"
                f"可能为过渡帧，等待后重试", "INFO")
            if not enhanced_tried and attempt < retries:
                # 低对比度补偿：内容行压在明亮背景上整行漏检时，绿字
                # 链接行不在 items 中（2026-11-08 玄枢轶闻），增强补读。
                # attempt<retries：补偿帧由下一轮消费，须留重试槽位。
                # title_rect 传锚点矩形（增强扭曲标题字形，2026-11-09）
                enhanced_tried = True
                enh = ocr_track_enhanced(img_np, title_rect=arect)
                if enh:
                    log(f"[任务追踪] 「{title}」低对比度补偿：增强重识别 "
                        f"{len(enh)} 行，重试绿字判定", "INFO")
                    pending_enhanced = (enh, img_np)
                    continue
            time.sleep(retry_interval)
            continue
        break

    # 失败诊断：输出识别到的任务信息与各行绿色像素占比，便于排查绿字漏检；
    # 另输出锚点下方面板区域内的其他 OCR 行（内容采集未收纳的行，
    # 如被误判为标题行的子目标行），便于排查关键词兜底为何未命中
    detail = " / ".join(f"「{t[0]}」{green_ratio(last_img_np, t[1]):.1%}"
                        for t in last_content) or "(无内容行)"
    if last_arect is not None:
        content_rects = [t[1] for t in last_content]
        near = [(t[0], t[1]) for t in last_items
                if t[1][0] < PANEL_MAX_X
                and t[1][1] >= last_arect[3] - 40
                and t[1][1] <= last_arect[3] + 200
                and t[1] not in content_rects]
        if near:
            detail += " / 锚点下方面板行: " + " | ".join(
                f"「{t[0]}」y={t[1][1]} 绿={green_ratio(last_img_np, t[1]):.1%}"
                for t in near)
    log(f"[任务追踪] 识别到「{title}」任务: 标题「{last_anchor_txt}」，"
        f"内容 {len(last_content)} 行: {detail}", "WARN")
    return False, f"「{title}」任务内容中未找到绿色文案"
