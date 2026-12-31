"""给与面板物品选择：模板定位候选格 → 悬停 OCR 物品名 → 按需求选物 → 给与。

300环给与类环（用户 2026-11-26 实机）：追踪「快去找到…并将其交给XXX」
→ 到达后对话框选「这是你被抢走的东西」→ 打开**给与面板**。面板里同名
道具图标几乎一样（实机天书残卷第三卷/第七卷），不能靠图标模板区分；
做法是：物品图标模板只用来定位候选格，逐个悬停读游戏自带物品名提示
（「天书残卷 第三卷」），按任务要求的卷号选真正需要的那一件，再点
「给与」。提示名 OCR 实测 1.00（2026-11-26 三帧）。

本模块不做任务编排，只提供：
- give_panel_open(bgr)：给与面板在场（bag.GIVE_TITLE_ICON）；
- find_candidates(win, icon)：当前储物格内图标模板的全部命中；
- find_candidates_multi(win, icons)：一帧批量定位多个候选模板；
- iter_slot_candidates(win, icons)：逐储物格产出候选（给与面板一次只
  显示一个储物格，属性不达标必须继续扫后续格）；
- hover_item_name(win, pt, keyword)：悬停候选格并 OCR 物品名提示；
- read_tooltip_checked(win, pt, keyword, accept)：悬停读名逐行复核 +
  异常更新帧重新识别（移开光标重悬停、重截新帧重读、带区 2x 补识）；
- read_tooltip(win, pt, keyword)：悬停并读（名称行, 属性值）；
- read_tooltip_level(win, pt, keyword)：悬停并读（名称行, 装备等级）；
- pick_and_give(win, icon, accept, keyword, prefix)：选物 + 点给与；
- pick_and_give_any_of(win, candidates, prefix)：多候选任一提交——每
  储物格一帧匹配全部候选图标，按候选顺序悬停读名复核，命中即给与
  （五环三种可交装备：水晶珠链/夜魔斗篷/神行靴，用户 2026-12-02）；
- pick_and_give_attr(win, candidates, low, high, prefix)：类别/属性给与
  （名称之外再用提示框属性行复核区间，防同类不同属性物品递错）；
- pick_and_give_level(win, candidates, low, high, prefix)：等级类别给与
  （宝宝装备，提示框「等级：N级」行复核区间）；
- give_choice_panel_open(img_np)：双选一给与面板在场（面板说明行模板）；
- pick_choice_and_give(win, candidates, prefix)：双选一面板点选物品 →
  待给予框复核 → 点确定（2026-11-27 实机「千年魂石或天书残卷一或二」）；
  点确定后面板不关闭（物品加锁）换下一候选；
- choice_occupied_cells(img)：双选一面板物品格枚举（空格/有物品像素判定）；
- read_choice_cell(win, pt)：悬停物品格 → 帧差定位提示框 → (名称, 等级)；
- pick_choice_by_grid(win, matchers, prefix)：逐占用格悬停按 matcher 选物 →
  确定（等级类别装备「11~14级装备」无法逐件登记模板，2026-11-28）；
  点确定后面板不关闭（物品加锁「请先解锁」）换下一件候选，已读格用完
  续扫剩余格；
- close_choice_panel(win, prefix)：点右上角 X 关闭双选一面板（Esc 无效）。
"""
import re
import time

import cv2
import numpy as np

from ..core import app_utils
from ..core.app_utils import human_click, log
from ..device import bag
from ..device import items as item_catalog
from ..device import map as game_map
from ..device import silent_click

# 给与面板底部 NPC 行区域（与客栈 kezhan.GIVE_PANEL_NPC_REGION 同布局：
# 实机「NPC：苏巧儿」位于 (543,579)-(647,598)，右缘放宽到 740 兼容长名）。
GIVE_NPC_REGION = (520, 565, 740, 615)
_NPC_RE = re.compile(r"NPC[：:]\s*(.+)")


def npc_names_match(target, npc):
    """给与目标名（追踪文案）与面板「NPC：」名是否一致（容 1 字 OCR 误读）。

    追踪面板小字 OCR 会误读/截断 NPC 名（2026-11-27 实机「彩翼仙子」读成
    「彩算仙子」；2026-11-30 实机「山妖头领」行尾截断且「头」读成「之」，
    只读到「山妖之」），严格子串比对会把可给与判成不匹配、每 5s 拦截一次
    永不交付。互含视为一致；≥3 字时按较短名长度比对，容 1 字差异（同时
    覆盖末字误读与前缀截断）；短名（<3 字）保持严格防给错。任一方缺失
    视为无可比对（返回 True，调用方跳过拦截）。
    """
    target = (target or "").strip()
    npc = (npc or "").strip()
    if not target or not npc:
        return True
    if target in npc or npc in target:
        return True
    short, long = ((target, npc) if len(target) <= len(npc)
                   else (npc, target))
    if len(short) < 3:
        return False
    return sum(a != b for a, b in zip(short, long)) <= 1


def read_give_npc(win, img=None, region=None):
    """OCR 给与面板 NPC 行，返回对象名（识别失败返回空串/原文）。

    300环给与环（用户 2026-11-26）：任务文案「并将其交给黑熊精」给目标，
    给与面板底部显示「NPC：黑熊精」——点给与前核对两者一致，防止给错
    对象。OCR 只读面板底部小区域（~50ms，给与尝试 5s 节流）。region=None
    用旧给与面板的固定带；双选一面板的 NPC 行更低（实机「NPC：梅花仙」
    (518,614)-(626,638)），调用方传 GIVE_CHOICE_NPC_REGION。
    """
    if img is None:
        img = win.capture(force_activate=False)
    if img is None:
        return ""
    items, _ = game_map.ocr_region(img, region or GIVE_NPC_REGION)
    txt = "".join(t for t, _r, s in items if s >= 0.55)
    m = _NPC_RE.search(txt)
    name = m.group(1) if m else txt
    return name.strip(" 　，,。；;:：")


# 给与面板物品格搜索区（实机 2026-11-26：面板物品区约 (530,300)-(820,500)）
GIVE_PANEL_BAND = (500, 285, 875, 515)
# 悬停物品名提示 OCR 带：以候选格为中心的动态窗口。提示框在物品左侧/
# 上方，靠近屏幕边缘时会向右/向下翻转；固定带只覆盖实机底部行的位置，
# 物品在其他行（尤其顶部行）提示框上移会漏读（2026-11-27 用户提问）。
TOOLTIP_DX0, TOOLTIP_DX1 = -430, 270
TOOLTIP_DY0, TOOLTIP_DY1 = -270, 130
# 候选物品图标模板阈值（同图标多卷共用；名称由提示 OCR 区分）
CANDIDATE_THRESHOLD = 0.85
TOOLTIP_WAIT = 0.75      # 悬停后等提示框渲染
CANDIDATE_GAP = 0.55     # 逐候选悬停间隔
GIVE_BUTTON_TIMEOUT = 2.0
# ---- 悬停读名异常：更新帧重新识别（2026-12-30 五环 水晶珠链 实机）----
# 图标命中悬停候选格后，提示框名称行 OCR 读到噪声/漏读（实机「水晶珠链」
# 被读成更短的「转水晶」），候选名称复核不过 → 面板保留每 5s 重试、读到
# 同一异常结果永不恢复。异常（读不到通过复核的名称行）时不能只用这一帧
# 的结论：移开光标清掉提示框 → 重新悬停 → 重截新帧重新识别（不复用旧
# 帧），再做一次提示框带区 2x 放大补识；仍异常才按未命中处理。
TOOLTIP_NAME_RETRIES = 1   # 异常后更新帧重读次数
TOOLTIP_ZOOM = 2.0         # 异常补识：提示框带区放大倍数


def _bgr(img_np):
    """RGB numpy 帧 → BGR（模板匹配用；OCR 路径保持 PIL/RGB）。"""
    if img_np is None:
        return None
    return cv2.cvtColor(np.asarray(img_np)[:, :, :3], cv2.COLOR_RGB2BGR)


def give_panel_open(img_np):
    """给与面板是否打开（img_np 为 follow 传入的 RGB 帧）。"""
    bgr = _bgr(img_np)
    if bgr is None:
        return False
    return game_map.match_frame_np(bgr, bag.GIVE_TITLE_ICON) is not None


def _hover(win, x, y):
    """窗口相对坐标悬停（静默模式走消息，物理模式移动鼠标）。"""
    if app_utils.silent_mode_on():
        return silent_click.send_silent_move(win, x, y) is not None
    try:
        rect = getattr(win, "rect", None)
        left = int(getattr(rect, "left", 0) or 0)
        top = int(getattr(rect, "top", 0) or 0)
        app_utils.human_move(left + int(x), top + int(y))
        return True
    except Exception:  # noqa: BLE001 —— 悬停失败按未命中处理
        return False


def _icon_threshold(icon, default):
    """模板匹配阈值：物品目录登记的专用阈值优先（未登记用调用方默认）。

    未裁剪、带数量角标的模板（珍兽丹/摄妖香 0.69）数量字每次渲染可能
    不同，用给与默认 0.85 会漏检；误命中由悬停物品名 OCR 复核兜底。
    """
    catalog_threshold = item_catalog.threshold_for_icon(icon)
    return catalog_threshold if catalog_threshold > 0 else default


def _match_icons(bgr, icons, threshold=CANDIDATE_THRESHOLD):
    """一帧 BGR 上匹配多个候选图标模板（限定给与面板物品区）。

    item_bag_* 整格截图模板（48x48 含数量/属性角标）按中心图标区
    （BAG_CELL_CROP）匹配：给与面板里原图匹配实测仅 0.54、一个都命不中，
    裁中心区后 0.994（2026-11-30 真帧；与 _catalog_cover_points 同口径）。
    五环提交夜魔斗篷/神行靴等自动录入装备（用户 2026-12-02）依赖该裁剪。
    """
    out = {}
    for icon in icons:
        crop = item_catalog.icon_match_crop(icon)
        hits = game_map.match_frame_all(
            bgr, icon, threshold=_icon_threshold(icon, threshold),
            region=GIVE_PANEL_BAND, crop=crop)
        pts = [(int(x), int(y)) for _s, x, y in hits]
        pts.sort(key=lambda p: (p[1], p[0]))
        if pts:
            out[icon] = pts
    return out


def find_candidates(win, icon, threshold=CANDIDATE_THRESHOLD):
    """当前储物格内物品图标模板的全部命中中心（按 y,x 排序）。"""
    img = win.capture(force_activate=False)
    if img is None:
        return []
    return _match_icons(game_map.bgr_frame(img), [icon], threshold).get(icon, [])


def _find_candidates_frame(win, icons, threshold, skip=None):
    """截一帧 → 候选图标命中；skip(bgr) 给出的排除点附近命中剔除。

    返回 (hits, dropped)。候选图标路径（等级/属性类别给与）的图标模板
    会弱命中无关物品（2026-11-30 实机：白羽扇模板 0.80 命中海蓝石格、
    逐格悬停读名白耗），同一帧用物品目录高置信认出非候选族物品后跳过。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return {}, 0
    bgr = game_map.bgr_frame(img)
    hits = _match_icons(bgr, icons, threshold)
    if skip is None or not hits:
        # 无候选命中不付目录排除成本（实测 ~280ms/格）
        return hits, 0
    skip_pts = skip(bgr)
    if not skip_pts:
        return hits, 0
    out, dropped = {}, 0
    for icon, pts in hits.items():
        keep = [pt for pt in pts if not _near_grid_point(pt, skip_pts)]
        dropped += len(pts) - len(keep)
        if keep:
            out[icon] = keep
    return out, dropped


def find_candidates_multi(win, icons, threshold=CANDIDATE_THRESHOLD, skip=None):
    """当前储物格内一帧批量定位多个候选图标模板。

    返回 {icon: [(x, y), ...]}，只含命中的图标，点按 (y,x) 排序。
    必须共用一帧：逐候选重新截帧会在上一个候选的提示框仍显示时截到
    被提示框遮挡的面板，后续模板漏检（2026-11-27 给与面板实测提示框
    盖住相邻候选格）。skip 为同帧悬停排除回调（见
    _find_candidates_frame）。
    """
    return _find_candidates_frame(win, icons, threshold, skip)[0]


# 扫描前把光标停到面板外（清掉上一次悬停残留的提示框遮挡）。给与面板
# 物品区右缘 ~875，取右侧世界空白处；背包预检复用同一点（bag.park_cursor）。
SCAN_PARK_POINT = bag.SCAN_PARK_POINT
# 切换储物格后的界面刷新等待（与 bag.find_item_with_slots 同节奏 0.1s，
# 留 50ms 余量）
SLOT_SWITCH_WAIT = 0.15
# 光标移开后等提示框消失（提示框可盖住面板左缘 give_title，导致切格
# 前台复检误判「面板丢失」）
TOOLTIP_HIDE_WAIT = 0.25
# 给与面板储物格最多 5 个（壹～伍，35px 步长；角色解锁数量不同，部分
# 只有 4 个，第 5 格点击落在面板空白处不改变状态）。不能沿用
# bag.SLOT_OFFSETS 的 4 格——武帝袍在最右侧第 5 格时永远找不到。
GIVE_SLOT_OFFSETS = (0, 35, 70, 105, 140)


def park_cursor(win):
    """把光标停到面板外空白处并等提示框消失（防提示框遮挡后续匹配/锚点）。

    悬停读提示框后必须调用：提示框会盖住邻近物品格与面板锚点模板
    （2026-11-27 给与面板实测；背包预检的属性行复核同样需要）。
    """
    _hover(win, *SCAN_PARK_POINT)
    time.sleep(TOOLTIP_HIDE_WAIT)


def iter_slot_candidates(win, icons, threshold=CANDIDATE_THRESHOLD,
                         prefix="", skip=None):
    """逐储物格产出 (格子标签, {icon: [pt,...]})；面板丢失即停。

    给与面板一次只显示一个储物格：从第 1 格按钮开始按顺序逐格点击再
    扫描，每格恰好扫一次。**不再单独扫描「当前显示的格」**——面板记住
    上次用过的储物格，打开时显示的不一定是第 1 格；旧流程先扫当前格
    再点第 1 格，若打开时正好显示第 1 格（或后续点回该格），同一格会
    被悬停两遍（2026-11-30 用户实机：储物格 1 的天书残卷一/二/三悬停
    两次后才切格）。固定顺序扫描不存在任何重复格。
    **不能在第一个图标命中的格子停下**——同款不同属性（+8/+9）
    模板会互相命中，属性复核失败后必须继续扫后续格子（2026-11-27 实机：
    第 3 格云罗帐+8 图标命中但属性 8 不达标，提前返回会漏掉后面格子里的
    +9 武帝袍）。未命中的格子也产出空 hits，调用方可据此统计扫描格数。
    每次切格前把光标移出面板、等提示框消失，再用当前帧复检面板在场
    （提示框盖住 give_title 会误判面板丢失）；面板丢失立即中止，绝不
    盲点（2026-11-26 摄妖香切格点击落到地图的教训）。
    skip：同帧悬停排除回调 (bgr) → [(x, y)]（见 _find_candidates_frame，
    等级/属性类别给与用）。
    """
    def _scan():
        hits, dropped = _find_candidates_frame(win, icons, threshold, skip)
        if dropped:
            log(f"{prefix}候选图标命中 {dropped} 处已登记非目标物品，"
                f"跳过悬停", "INFO")
        return hits

    park_cursor(win)  # 清掉上一次悬停残留的提示框
    # 储物格按钮坐标必须在任何悬停之前从干净帧取：悬停提示框可能覆盖
    # 右侧储物格列（物品靠右时提示框向右翻转），切到一半再取会取不到
    base = bag.find_box_one_close(win)
    if base is None:
        # 定位不到储物格按钮：只扫当前显示的格子（不点击，不盲点）
        yield "当前储物格", _scan()
        return
    for i, offset in enumerate(GIVE_SLOT_OFFSETS):
        park_cursor(win)
        if not bag.is_slot_panel_open(win):
            log(f"{prefix}给与面板不在前台，中止储物格切换", "WARN")
            return
        human_click(win, base.x, base.y + offset)
        time.sleep(SLOT_SWITCH_WAIT)
        yield f"储物格 {i + 1}/{len(GIVE_SLOT_OFFSETS)}", _scan()


def tooltip_band(pt, size):
    """候选格 pt 对应的提示框 OCR 动态带（含左右/上下翻转余量）。"""
    x, y = int(pt[0]), int(pt[1])
    w, h = size
    return (max(0, x + TOOLTIP_DX0), max(0, y + TOOLTIP_DY0),
            min(w, x + TOOLTIP_DX1), min(h, y + TOOLTIP_DY1))


# 提示框属性行：「抗水 +9.0%」「抗封印 +9.0%」「抗昏睡+13.0%」。炼妖石
# 属性固定是「抗X +整数(.0)%」：属性值是整数、不会出现带小数的百分比
# （「物理吸收率 +11.3%」是人物装备属性，用户 2026-12-30 确认炼妖石不会
# 有 +11.3%——实机 462339810 背包全格悬停兜底把它当 9-12 炼妖石判
# 「已有」，跳过打造且 done=True 锁死给与兜底，卡死 3h45m）。只认「抗」
# 开头的抗性行且小数为空/全 0；OCR 偶发丢百分号时用无 % 形态兜底
# （炼妖石描述行不含「抗」，只有属性行有）。
_ATTR_PCT_RE = re.compile(
    r"抗[^+＋%％\n]{0,5}?[+＋]\s*(\d+)(?:\.(\d+))?\s*[%％]")
_ATTR_KW_RE = re.compile(
    r"抗[^+＋%％\n]{0,5}?[+＋]\s*(\d+)(?:\.(\d+))?")


def parse_attr_from_text(text):
    """提示框/文本行 → 属性值（「抗水 +9.0%」→ 9），未命中 None。

    只认「抗X +N%」抗性行且数值必须为整数（小数为空或全 0）：带非零
    小数的百分比（「物理吸收率 +11.3%」等人物装备属性）不是炼妖石
    属性，不认（2026-12-30 实机 462339810 误判教训）。
    """
    for pat in (_ATTR_PCT_RE, _ATTR_KW_RE):
        m = pat.search(text or "")
        if m is None:
            continue
        frac = m.group(2)
        if frac and int(frac) != 0:
            continue
        return int(m.group(1))
    return None


def _tooltip_attr(items):
    """提示框 OCR 行 → 属性值（「抗水 +9.0%」→ 9），未读到 None。"""
    for txt, _r, score in items or []:
        if score < 0.55:
            continue
        attr = parse_attr_from_text(txt)
        if attr is not None:
            return attr
    return None


# 提示框名称里的属性任务道具前缀（「属性13的云罗帐」「属性13云罗帐」
# 「封装好的属性9的沧海珠」）。聚灵台打造的属性类任务道具显示名自带
# 前缀、提示框没有独立抗性行，只能按名称数值判定。周易灵力打造款
# （用户 2026-12-24 确认）面板名是「属性13炼妖石」（无「的」），名称
# 也可能直接是「9-12级炼妖石」——两种打造款写法一并识别。
_ATTR_IN_NAME_RE = re.compile(r"属性\s*(\d+)\s*的?")
_ATTR_RANGE_IN_NAME_RE = re.compile(
    r"(\d+)\s*[-~～至到—–]\s*(\d+)\s*(?:级|属性)?\s*的?\s*炼妖石")


def attr_in_name(name, low, high=None):
    """提示框名称行是否自带属性数值且满足要求。

    支持三种形态：
    - 「属性N的<石名>」/「属性N<石名>」打造款（聚灵台/周易灵力打造任务
      道具；2026-11-27/28 实机、2026-12-24 用户确认灵力打造面板名无「的」）；
    - 区间打造款「9-12级炼妖石」（周易灵力打造「9-12级炼妖石」）。
    普通同名炼妖石名称不含前缀、提示框有抗性行，由调用方属性行判定。
    high 为 None 时按定值 low 判定；给定 high 时按区间 [low, high]。
    区间打造款与要求区间有交集即满足（炼妖石区间任务）。
    """
    text = name or ""
    m_range = _ATTR_RANGE_IN_NAME_RE.search(text)
    if m_range is not None:
        lo2, hi2 = int(m_range.group(1)), int(m_range.group(2))
        if lo2 > hi2:
            lo2, hi2 = hi2, lo2
        if high is None:
            return lo2 <= int(low) <= hi2
        return lo2 <= int(high) and hi2 >= int(low)
    m = _ATTR_IN_NAME_RE.search(text)
    if m is None:
        return False
    value = int(m.group(1))
    if high is None:
        return value == int(low)
    return int(low) <= value <= int(high)


def tooltip_attr_from_lines(lines):
    """提示框文本行（无坐标/置信度）→ 属性值；未读到 None。

    双选一面板逐格悬停只回传文本行（read_choice_cell），属性匹配器用
    本函数从全部行里找「抗X +N%」属性行（与 _tooltip_attr 同规则）。
    """
    return _tooltip_attr([(t, None, 1.0) for t in lines or () if t])


# 提示框等级行：「等级：1级」（2026-11-27 实机宝宝装备悬停 1.000）。
# 全角/半角冒号都兼容；只认「等级」前缀，描述行里的「N级」不参与。
_TOOLTIP_LEVEL_RE = re.compile(r"等级\s*[：:]\s*(\d+)\s*级")


def _tooltip_level(items):
    """提示框 OCR 行 → 装备等级（「等级：1级」→ 1），未读到 None。"""
    for txt, _r, score in items or []:
        if score < 0.55:
            continue
        m = _TOOLTIP_LEVEL_RE.search(txt or "")
        if m:
            return int(m.group(1))
    return None


# 提示框 OCR 文字行的最小右缘（像素）。给与/背包面板物品格最左列 x≈500，
# 提示框画在光标左侧约 28px，正常提示框每行右缘 ≥ ~470；而任务追踪面板
# 文字在 x<400。带区左缘 -430 会把追踪面板文字整段扫进来（2026-11-30
# 实机：追踪行「天书残卷一或」比提示框标题「天书残卷 第七卷」短，被
# 选成物品名，卷号 accept 在追踪文案上判定通过 → 给了第七卷被 NPC 拒收
# 「给我东西干嘛。」，连续 4 轮重试都错）。右缘小于本阈值的行不可能属于
# 提示框，一律丢弃；过滤后读不到名字按未命中处理（跳过候选/下轮重试），
# 绝不误给。对象是提示框左侧的静态 UI（追踪面板），面板拖动时同样成立。
TOOLTIP_LINE_MIN_RIGHT = 400


def _tooltip_lines(items, min_right=TOOLTIP_LINE_MIN_RIGHT):
    """提示框带 OCR 行 → 只保留提示框文字行（丢弃左侧追踪面板等静态 UI）。

    见 TOOLTIP_LINE_MIN_RIGHT 注释。低置信/空文本行一并丢弃（名称行与
    属性/等级行原先各自判 0.55，这里统一前置）。
    """
    out = []
    for txt, rect, score in items or ():
        if score < 0.55 or not txt:
            continue
        if rect and rect[2] < min_right:
            continue
        out.append((txt, rect, score))
    return out


def _line_matches(text, keyword):
    """提示框行是否含关键词；keyword 可为 str 或已编译正则。

    类名别名（「超级变身卡」→ 提示框描述行「稀有五行属性卡！」，用户
    2026-11-29 口径）需要正则匹配：物品标题行「五叶属性卡」不含「稀有」，
    单靠子串永远读不到名称（实机全格悬停 53s 报「读到 无」）。
    """
    if keyword is None:
        return False
    text = text or ""
    if hasattr(keyword, "search"):
        return keyword.search(text) is not None
    return keyword in text


def read_tooltip_all(win, pt, keyword, band=None,
                     min_right=TOOLTIP_LINE_MIN_RIGHT, max_dy=None):
    """悬停候选格 → OCR 提示框 → (名称行, 全部文本行, 属性值, 等级)。

    一次悬停一次 OCR；read_tooltip_full / 按整框行复核卷号的给与路径共用
    （2026-12-23：天书残卷标题行 OCR 偶发丢卷号，需用描述行「残卷第X卷」
    复核，见 task_info.volume_any）。语义同 read_tooltip_full。
    """
    if not _hover(win, pt[0], pt[1]):
        return None, [], None, None
    time.sleep(TOOLTIP_WAIT)
    img = win.capture(force_activate=False)
    if img is None:
        return None, [], None, None
    if band is None:
        band = tooltip_band(pt, img.size)
    items, _ = game_map.ocr_region(img, band)
    items = _tooltip_lines(items, min_right=min_right)
    cands = [(t, r) for t, r, s in items if _line_matches(t, keyword)]
    if max_dy is not None:
        cands = [(t, r) for t, r in cands
                 if r and abs((r[1] + r[3]) / 2 - pt[1]) <= max_dy]
    name = min((t for t, _r in cands), key=len) if cands else None
    lines = [t for t, _r, _s in items]
    return name, lines, _tooltip_attr(items), _tooltip_level(items)


def read_tooltip_full(win, pt, keyword, band=None,
                      min_right=TOOLTIP_LINE_MIN_RIGHT, max_dy=None):
    """悬停候选格 → OCR 提示框 → (名称行, 属性值或 None, 等级或 None)。

    名称行取匹配 keyword 的最短行（标题行最短，描述行很长）；keyword 可为
    字符串或已编译正则（任务类名别名，见 _line_matches）。属性值与等级
    参考行分别供炼妖石属性给与/宝宝装备等级给与复核。band=None 时按候选
    格动态取带（提示框随物品位置移动/翻转）。带区会扫进左侧任务追踪
    文字，OCR 行先经 _tooltip_lines 按右缘过滤，追踪文案不会被当成
    物品名（见 TOOLTIP_LINE_MIN_RIGHT）。min_right：右缘过滤阈值——给与
    面板提示框在屏幕右侧（默认 400）；背包预检的提示框可画在面板左缘
    （标题右缘可低至 ~300），调用方传更小的值（见 courtyard_craft）。
    max_dy：名称行须落在悬停点纵向 ±max_dy 内——背包预检用距离排除
    追踪面板文字（提示框标题实测在悬停点上方 ~140px，追踪文字与物品格
    相距 ≥260px），None 不限制（给与面板仍按右缘过滤）。
    """
    name, _lines, attr, level = read_tooltip_all(
        win, pt, keyword, band, min_right=min_right, max_dy=max_dy)
    return name, attr, level


def read_tooltip(win, pt, keyword, band=None,
                 min_right=TOOLTIP_LINE_MIN_RIGHT, max_dy=None):
    """悬停候选格 → (名称行, 属性值或 None)（炼妖石类别给与用）。"""
    name, attr, _level = read_tooltip_full(win, pt, keyword, band,
                                           min_right=min_right, max_dy=max_dy)
    return name, attr


def read_tooltip_level(win, pt, keyword, band=None,
                       min_right=TOOLTIP_LINE_MIN_RIGHT, max_dy=None):
    """悬停候选格 → (名称行, 装备等级或 None)（宝宝装备等级给与用）。"""
    name, _attr, level = read_tooltip_full(win, pt, keyword, band,
                                           min_right=min_right, max_dy=max_dy)
    return name, level


def hover_item_name(win, pt, keyword, band=None,
                    min_right=TOOLTIP_LINE_MIN_RIGHT, max_dy=None):
    """悬停 pt 并 OCR 物品名提示，返回包含 keyword 的行（无则 None）。"""
    return read_tooltip(win, pt, keyword, band, min_right=min_right,
                        max_dy=max_dy)[0]


def read_tooltip_lines(win, pt, band=None, min_right=TOOLTIP_LINE_MIN_RIGHT,
                       max_dy=None):
    """悬停候选格 → 提示框全部文字行（无提示框返回 []）。

    类名别名（「超级变身卡」→ 实际物品提示「稀有xx变身卡」/「稀有xx
    属性卡」）没有固定物品名，需要看提示框任意行是否命中正则（与
    _alias_matcher 同规则）。band/min_right/max_dy 语义同 read_tooltip_full。
    """
    if not _hover(win, pt[0], pt[1]):
        return []
    time.sleep(TOOLTIP_WAIT)
    img = win.capture(force_activate=False)
    if img is None:
        return []
    if band is None:
        band = tooltip_band(pt, img.size)
    items, _ = game_map.ocr_region(img, band)
    lines = _tooltip_lines(items, min_right=min_right)
    if max_dy is not None:
        lines = [(t, r, s) for t, r, s in lines
                 if r and abs((r[1] + r[3]) / 2 - pt[1]) <= max_dy]
    return [t for t, _r, _s in lines]


def _tooltip_read_zoom(win, pt, keyword, band=None,
                       min_right=TOOLTIP_LINE_MIN_RIGHT):
    """悬停 → 新帧 → 提示框带区 2x 放大重识（悬停读名异常补识兜底）。

    仅 read_tooltip_checked 异常分支调用（罕见路径，不进热循环）：1x
    区域 OCR 没读到通过复核的名称行时，重新悬停并截取新帧，把提示框
    带区放大 TOOLTIP_ZOOM 倍用快引擎（map.ocr_zoom）重读，映射回原帧
    坐标后按同规则过滤。返回 (name, lines, seen)：name 为含 keyword 的
    最短行（无则 None），lines 为全部提示框文字行，seen 为含 keyword 的
    全部行。
    """
    if not _hover(win, pt[0], pt[1]):
        return None, [], []
    time.sleep(TOOLTIP_WAIT)
    img = win.capture(force_activate=False)
    if img is None:
        return None, [], []
    if band is None:
        band = tooltip_band(pt, img.size)
    arr = np.asarray(img)
    if arr.ndim < 3 or arr.shape[0] < 1 or arr.shape[1] < 1:
        return None, [], []
    arr = arr[:, :, :3]
    h, w = arr.shape[:2]
    l, t = max(0, min(int(band[0]), w)), max(0, min(int(band[1]), h))
    r, b = max(0, min(int(band[2]), w)), max(0, min(int(band[3]), h))
    if r - l < 8 or b - t < 8:
        return None, [], []
    crop = arr[t:b, l:r]
    crop_z = cv2.resize(
        crop, (int(round((r - l) * TOOLTIP_ZOOM)),
               int(round((b - t) * TOOLTIP_ZOOM))),
        interpolation=cv2.INTER_LANCZOS4)
    try:
        zitems, _ = game_map.ocr_zoom(crop_z)
    except Exception:  # noqa: BLE001 —— 放大补识不可用按未读出处理
        return None, [], []
    items = []
    for txt, rect, score in zitems or ():
        if score < 0.55 or not txt:
            continue
        items.append((txt,
                      [l + int(round(rect[0] / TOOLTIP_ZOOM)),
                       t + int(round(rect[1] / TOOLTIP_ZOOM)),
                       l + int(round(rect[2] / TOOLTIP_ZOOM)),
                       t + int(round(rect[3] / TOOLTIP_ZOOM))],
                      score))
    items = _tooltip_lines(items, min_right=min_right)
    seen = [txt for txt, _r, _s in items if _line_matches(txt, keyword)]
    name = min(seen, key=len) if seen else None
    lines = [txt for txt, _r, _s in items]
    return name, lines, seen


def read_tooltip_checked(win, pt, keyword, accept=None, accept_lines=None,
                         band=None, min_right=TOOLTIP_LINE_MIN_RIGHT,
                         retries=TOOLTIP_NAME_RETRIES):
    """悬停读提示框并逐行复核 accept/accept_lines；异常时更新帧重新识别。

    与 read_tooltip_all 的差别：
    - 名称行不再只取最短行：带区内含 keyword 的全部行逐行判 accept
      （2026-12-30 五环 水晶珠链 实机：更短的噪声行「转水晶」盖过真
      标题「水晶珠链」，候选名称复核不过、面板每 5s 重试永不恢复）；
    - 读不到通过复核的名称行（名称行未读到或均不匹配）时：park_cursor
      移开光标清掉提示框 → 重新悬停 → 重截新帧重新识别（更新帧，不复
      用旧帧），重试 retries 次仍异常再做一次带区 2x 放大补识。

    返回 (name, lines, seen)：name 为通过复核的名称行（多条取最短；
    accept 未通过但 accept_lines(lines) 通过时取最短 keyword 行；全不
    通过为 None），lines 为最后一次识别的提示框文字行，seen 为识别到
    的 keyword 行（去重保序，日志用）。
    """
    def _match(lines, name):
        seen = [txt for txt in lines if _line_matches(txt, keyword)]
        if name and name not in seen:
            seen.append(name)  # 兼容替身：name 不在 lines 列表里的返回
        hit = None
        for cand in sorted(seen, key=len):
            if accept is not None and accept(cand):
                hit = cand
                break
        if (hit is None and accept_lines is not None and seen
                and accept_lines(lines)):
            hit = min(seen, key=len)
        return hit, seen

    def _read_once():
        name, lines, _attr, _level = read_tooltip_all(
            win, pt, keyword, band, min_right=min_right)
        hit, seen = _match(lines, name)
        return hit, seen, lines

    all_seen = []

    def _collect(seen):
        for txt in seen:
            if txt not in all_seen:
                all_seen.append(txt)

    hit, seen, lines = _read_once()
    _collect(seen)
    if hit is not None:
        return hit, lines, all_seen
    log(f"[给与] 悬停读名未通过复核（读到 {all_seen or '无'}），"
        f"更新帧重新识别", "INFO")
    for _ in range(max(0, int(retries or 0))):
        park_cursor(win)  # 移开光标清提示框 → 重悬停截新帧
        hit, seen, lines = _read_once()
        _collect(seen)
        if hit is not None:
            return hit, lines, all_seen
    # 2x 放大补识兜底：重新悬停截新帧
    zname, zlines, zseen = _tooltip_read_zoom(
        win, pt, keyword, band=band, min_right=min_right)
    _collect(zseen)
    if zseen:
        hit, _ = _match(zlines, zname)
        if hit is not None:
            return hit, zlines, all_seen
    return None, lines, all_seen


# 给与面板「给与」按钮模板（与五环/客栈共用同一美术，res/img/give_btn.png）
GIVE_BTN_ICON = "give_btn.png"


def _give_button(win):
    """给与按钮（GIVE_BTN_ICON）定位，返回中心点或 None。"""
    deadline = time.time() + GIVE_BUTTON_TIMEOUT
    while time.time() < deadline:
        pt = game_map.find_template(win, GIVE_BTN_ICON)
        if pt is not None:
            return pt
        time.sleep(0.3)
    return None


# 未登记物品的全格悬停兜底：给与面板 6x4 物品格中心。2026-11-30 按给与
# 面板真帧重新标定：格距 51px（格线 x=529/582/633/684/735/786/836、
# y=301/353/403/455/504，与双选一面板的 51px 一致）。旧值 45px 步长到
# 第 6 列偏 28px——最右探测点 (783,*) 落在第 6 格（中心 811）外面，
# 第 6 列永远悬停不到、第 5 列被探两次，目标恰在第 6 列时全格兜底必然
# 找不到（"偶现找不到"来源之一）。
GIVE_GRID_X = (556, 607, 658, 709, 760, 811)
GIVE_GRID_Y = (327, 378, 429, 480)


def _grid_points():
    return [(x, y) for y in GIVE_GRID_Y for x in GIVE_GRID_X]


# ---- 全格悬停前的模板排除（2026-11-29 用户要求）----
# 未登记物品给与时逐格悬停读提示名很慢（实机 24 格约 53s），提示框搜索带
# 还会把左侧任务追踪文字扫进来造成误读（2026-11-29 实机把追踪文案当成
# 物品名点了空给与）。物品目录（含 item_bag 自动录入的背包物品）先对当前
# 储物格做一次批量图标匹配，命中分数明确（≥0.9）的格子直接跳过：未知目标
# 物品场景下，这些格子里的物品已经认出且明确不是目标（用户口径「需要 A
# 就不要去看 B」）。
# 任务类名别名（keyword 为正则，「超级变身卡」）按**名称必要条件**排除：
# 已登记物品的名称不含「变身卡/属性卡」时（「海蓝石」）明确不可能是稀有
# 变身卡/属性卡，跳过悬停（用户 2026-11-30 修正）；名称仍可能的已登记
# 同类卡（「五叶属性卡」）照常悬停读提示框复核，不漏交。判定函数由
# 任务侧传入（items.alias_catalog_possible），本模块只负责按点跳过。
CATALOG_EXCLUDE_THRESHOLD = 0.9
# 目录登记了专用阈值（数量角标模板：摄妖香/珍兽丹 0.69，实测渲染 0.79
# 起步、同屏噪声 ≤0.52）时，在背包格排除里用的下限：0.9 永远排除不掉
# 这些格子（实测摄妖香 0.816）→ 每轮逐格悬停（2026-12-31 用户：11~14
# 级装备仍悬停摄妖香）；取 0.75 比查找阈值严一档（宁可多悬停）又能覆盖
# 0.79 起的真实渲染。
BAG_COVER_REGISTERED_THRESHOLD_FLOOR = 0.75
CATALOG_CELL_TOLERANCE = 12   # 图标命中中心与格中心的最大偏差（像素）
# 空格子跳过：只跳确定是纯底色的格子（给与面板格底色与背包/双选一面板
# 同款 (32,28,0)，采样 ±16px 不碰 45px 格距的格子边框）。颜色不符时
# 不会有格子被判成空，等于不跳，安全兜底。
GIVE_CELL_BG = (32, 28, 0)
GIVE_CELL_HALF = 16
GIVE_CELL_BG_DEV = 25
GIVE_CELL_EMPTY_RATIO = 0.97


# 「属性N的」是任务道具显示前缀（「属性13的武帝袍」），不是物品名本身的
# 一部分：与登记名比较前先剥掉，否则掉字关键词「属性13的武袍」对登记名
# 「武帝袍」永远判不相关（2026-11-30 实机）。
_ATTR_NAME_PREFIX_RE = re.compile(r"属性\s*\d+\s*的\s*")


def names_related(a, b):
    """两个物品名是否同族/相似（互含、共享 ≥2 字片段或差 1 字）。

    给与目标名与已登记物品名相似时（「玄铁令」vs「玄铁晶石」、OCR 变体、
    掉/错 1 字「武袍」vs「武帝袍」），不能仅凭图标把它当成「明确不是
    目标」跳过——宁可多悬停一格。1 字容差只在**不排除**的保守方向使用；
    给与候选的近似恢复见 items.find_similar_name（更严，只认掉字）。
    """
    a = _ATTR_NAME_PREFIX_RE.sub("", a or "").strip()
    b = _ATTR_NAME_PREFIX_RE.sub("", b or "").strip()
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    if any(a[i:i + 2] in b for i in range(len(a) - 1)):
        return True
    return item_catalog.one_edit_apart(a, b)


def _catalog_cover_points(bgr, keyword=None, possible=None,
                          region=GIVE_PANEL_BAND,
                          threshold=CATALOG_EXCLUDE_THRESHOLD):
    """物品目录全部图标在当前帧的命中点（给与面板全格悬停排除用）。

    keyword（任务文案里的目标物品名）提供时，名称与之相似（见
    names_related）的已登记条目不参与排除——同名族物品可能正是目标。
    possible（类名别名的名称级可能判定，name → bool）提供时优先用它：
    返回 True 的已登记物品仍可能可交，不参与排除（「五叶属性卡」对
    「超级变身卡」）；返回 False 的（「海蓝石」）才跳过悬停（用户
    2026-11-30）。region/threshold 为模板搜索带与排除阈值（旧给与
    面板 0.9 / 双选一面板按该面板图标尺寸用 0.8）。
    """
    pts = []
    for entry in item_catalog.ITEMS.values():
        if possible is not None:
            if possible(entry.name):
                continue
        elif keyword and names_related(keyword, entry.name):
            continue
        # 宝宝装备同族图标高度相似（木筝 vs 宝螺筝 0.933，2026-11-29 实机）：
        # 模板命中不能当作「明确不是目标」的跳过证据——未知物品路径下同族
        # 的另一件宝宝装备可能正是目标；等级给与走 pick_and_give_level 的
        # 候选图标链路，不依赖这里排除。宁可多悬停几格。
        if entry.category == "宝宝装备":
            continue
        # 整格截图模板（full_cell，如自动录入的 item_bag_*.png，48x48
        # 含数量/属性角标）：给与面板里原图匹配实测仅 0.54（不裁时 ≥0.8
        # 一帧都命不中），裁中心图标区后 0.994——不裁神行符等已登记物品
        # 永远排除不掉，逐格悬停 ~2s/格白耗（2026-11-30 给与面板真帧）。
        # 裁剪参数统一走 items.icon_match_crop，与 bag_cover_points 同口径。
        icon_threshold, crop = threshold, item_catalog.icon_match_crop(
            entry.icon)
        if crop is not None:
            icon_threshold = max(threshold, BAG_CELL_COVER_THRESHOLD)
        for _s, x, y in game_map.match_frame_all(
                bgr, entry.icon, threshold=icon_threshold, region=region,
                crop=crop):
            pts.append((int(x), int(y)))
    return pts


def _nonfamily_cover_points(bgr, family, names=(), region=GIVE_PANEL_BAND):
    """已登记且不属于候选类别的物品命中点（候选图标路径悬停排除）。

    类别型给与（等级宝宝装备/炼妖石等）的候选图标模板会弱命中无关
    物品，悬停读名白耗（2026-11-30 实机：白羽扇 0.80 命中海蓝石格、
    蓝田玉裁角标模板 0.933/0.918 命中夜叉石/修罗玉格）。先用物品目录
    全部图标高置信（≥0.9）认出格子里的已登记物品，类别不同于候选族
    的直接跳过悬停。
    names：候选物品名集合——同名条目不能作排除证据（「忆梦符」既有
    炼妖石款也有聚灵台打造的属性13款，图标同图，按类别排除会把真正
    可交的炼妖石格跳过）。宝宝装备图标互相高度相似（木筝 vs 宝螺筝
    0.933），同样一律不作排除证据。
    """
    names = set(names or ())
    pts = []
    for entry in item_catalog.ITEMS.values():
        # family 为空表示无候选族：不能拿空串去比对未分类条目
        # （category=""，自动录入物品），否则会整批误排除（同 bag_cover_points）。
        if (family and entry.category == family) \
                or entry.category == "宝宝装备":
            continue
        if names and ({entry.name} | set(entry.aliases or ())) & names:
            continue
        # 整格截图模板（full_cell）与 _catalog_cover_points/bag_cover_points
        # 同口径：用中心图标区匹配，原图在给与面板里 <0.6 永远排除不掉。
        crop = item_catalog.icon_match_crop(entry.icon)
        threshold = CATALOG_EXCLUDE_THRESHOLD
        if crop is not None:
            threshold = max(threshold, BAG_CELL_COVER_THRESHOLD)
        for _s, x, y in game_map.match_frame_all(
                bgr, entry.icon, threshold=threshold, region=region,
                crop=crop):
            pts.append((int(x), int(y)))
    return pts


# ---- 背包物品格：整格截图模板去角标中心区排除（2026-11-30）----
# 背包自动录入模板（res/img/item_bag_*.png，48x48 整格截图）保留左上
# 数量角标与右下属性角标，角标数字每次渲染都可能不同（同一物品 0.77-
# 0.99）——0.9 的整图排除阈值卡不住：2026-11-30 实机背包预检，蓝田玉
# 裁角标模板 0.933/0.918 弱命中的修罗玉/夜叉石格仍会被逐格悬停读名，
# 40s 空耗且日志刷屏。改匹配中心图标区（去四个角标）：同物品任意角标
# ≥0.99，真候选格实测不命中（真蓝田玉/辟邪珠格 <0.8；给与面板 +10
# 炼妖石真帧 tests/fixtures/give_panel_lianyaoshi_plus10.png 亦无命中）。
# 阈值 0.95 且分数须高于被复核的类别命中分数才跳过（双模板比分数，
# CLAUDE.md 相似模板规则；宁可多悬停，绝不凭单模板弱分误跳候选格）。
# 成本实测（2026-11-30 真机帧）：~200ms/页，且只在该页有类别命中的
# 时候才计算——远低于每次误命中悬停读名的 ~2s。
# 裁剪参数单一来源在物品目录（items.BAG_CELL_CROP / icon_match_crop），
# 这里只保留门面引用供既有调用方/测试使用。
BAG_CELL_CROP = item_catalog.BAG_CELL_CROP
BAG_CELL_COVER_THRESHOLD = 0.95


def bag_cover_points(bgr, family, names=(), region=None, baby_cover=False):
    """背包物品格：同帧高置信认出非候选类别已登记物品的命中点。

    返回 [(score, x, y), ...]（分数降序）。region 为背包物品格搜索带。
    family：候选类别（如「炼妖石」）——同类别条目是候选，不作排除证据；
    宝宝装备同族图标高度相似，同样不参与（同 _nonfamily_cover_points）。
    baby_cover=True：允许宝宝装备模板也作排除证据——仅用于目标类别
    明确不是宝宝装备的扫描（如 300环「11~14级装备」找人物装备，宝宝
    装备等级 1-2 必不达标，2026-12-31 用户：已录入模板不该再逐格悬停）。
    整格截图模板（item_bag_*.png）用中心图标区 + 0.95 阈值；其余已登记
    图标本身已是裁好的物品图标，沿用 0.9（与给与面板排除一致）。
    """
    names = set(names or ())
    pts = []
    for entry in item_catalog.ITEMS.values():
        # family 为空表示无候选族（具名/全格悬停扫描）：不能拿空串去比对
        # 未分类条目（category=""），否则自动录入的全部已登记物品都被
        # 当候选族排除出 cover，逐格悬停白耗（2026-12-30 诊断宝宝装备）。
        if (family and entry.category == family) \
                or (entry.category == "宝宝装备" and not baby_cover):
            continue
        if names and ({entry.name} | set(entry.aliases or ())) & names:
            continue
        crop = item_catalog.icon_match_crop(entry.icon)
        if crop is not None:
            threshold = BAG_CELL_COVER_THRESHOLD
        elif entry.threshold > 0:
            # 数量角标模板（摄妖香/珍兽丹）：用目录登记阈值（设 0.75 下限）
            threshold = max(float(entry.threshold),
                            BAG_COVER_REGISTERED_THRESHOLD_FLOOR)
        else:
            threshold = CATALOG_EXCLUDE_THRESHOLD
        for score, x, y in game_map.match_frame_all(
                bgr, entry.icon, threshold=threshold, region=region,
                crop=crop):
            pts.append((float(score), int(x), int(y)))
    pts.sort(key=lambda p: p[0], reverse=True)
    return pts


def _empty_grid_points(img):
    """给与面板 6x4 格里确定为空格子的格中心（快速跳过悬停）。

    只把「偏离格子底色像素 ≤3%」的格子判为空；底色不一致（换皮/遮挡）
    时不会有格子被判空，调用方照常悬停，安全。
    """
    arr = np.asarray(img)[:, :, :3].astype(np.int16)
    h, w = arr.shape[:2]
    bg = np.array(GIVE_CELL_BG, dtype=np.int16)
    out = []
    for pt in _grid_points():
        l, t = max(0, pt[0] - GIVE_CELL_HALF), max(0, pt[1] - GIVE_CELL_HALF)
        r, b = min(w, pt[0] + GIVE_CELL_HALF), min(h, pt[1] + GIVE_CELL_HALF)
        cell = arr[t:b, l:r]
        if cell.size == 0:
            continue
        dev = np.abs(cell - bg).sum(axis=2) > GIVE_CELL_BG_DEV
        if float(dev.mean()) <= 1.0 - GIVE_CELL_EMPTY_RATIO:
            out.append(pt)
    return out


def _near_grid_point(pt, pts, tol=CATALOG_CELL_TOLERANCE):
    """格中心 pt 是否落在任一已识别图标命中点附近（模板尺寸余量内）。"""
    return any(abs(pt[0] - x) <= tol and abs(pt[1] - y) <= tol for x, y in pts)


def _click_and_give(win, pt, name, prefix=""):
    """选中候选格并点给与按钮，返回 (ok, 描述)。"""
    human_click(win, pt[0], pt[1])
    time.sleep(0.5)  # 选中渲染
    btn = _give_button(win)
    if btn is None:
        return False, f"已选「{name}」但未找到给与按钮"
    human_click(win, btn[0], btn[1])
    log(f"{prefix}已选择「{name}」并点击给与 @({pt[0]},{pt[1]})", "SYS")
    return True, f"已给与「{name}」"


def _scan_grid_hover(win, accept, keyword, tried, prefix="",
                     skip_pts=(), empty_pts=(), accept_lines=None):
    """扫当前储物格的 6x4 物品格：逐个悬停读名，命中即选中并给与。

    skip_pts：已登记物品的图标命中点，附近格子跳过悬停（明确不是目标）；
    empty_pts：确定空格的格中心，直接跳过。返回 (_click_and_give 的结果,
    描述)；未命中返回 (None, "")。
    accept_lines(lines) → 命中行/None：给全框文本行做判定的路径（宝宝装备
    等级兜底需要看「宝宝的…」「性别要求」「装备部位」等整框行，单行
    keyword 区分不了人物装备【等级】行）。
    """
    skipped = 0
    for pt in _grid_points():
        if pt in empty_pts or (skip_pts and _near_grid_point(pt, skip_pts)):
            skipped += 1
            continue
        if accept_lines is not None:
            lines = read_tooltip_lines(win, pt)
            time.sleep(CANDIDATE_GAP)
            hit = accept_lines(lines)
            if not hit:
                continue
            tried.append(hit)
            return _click_and_give(win, pt, hit, prefix)
        name = hover_item_name(win, pt, keyword)
        time.sleep(CANDIDATE_GAP)
        if not name:
            continue
        tried.append(name)
        if accept(name):
            return _click_and_give(win, pt, name, prefix)
    if skipped:
        log(f"{prefix}全格悬停跳过 {skipped} 格（空格/已登记非目标物品）", "INFO")
    return None, ""


def _grid_skip_state(win, keyword=None, possible=None):
    """截一帧（光标已归位）→ (储物格按钮坐标, 目录命中点, 空格点)。

    keyword 为字符串目标名（未登记物品）或 None；possible 为类名别名的
    名称级可能判定。两者都给时按 possible 排除（别名路径）。
    """
    img = win.capture(force_activate=False)
    bgr = game_map.bgr_frame(img) if img is not None else None
    if bgr is None:
        return None, [], ()
    base = game_map.match_frame_np(bgr, bag.BOX_ONE_CLOSE_ICON)
    cover = (_catalog_cover_points(bgr, keyword, possible)
             if keyword or possible else [])
    empty = tuple(_empty_grid_points(img))
    return base, cover, empty


def pick_and_give_any(win, accept, keyword, prefix="", catalog_possible=None,
                      accept_lines=None):
    """未知图标物品：逐格悬停读名称，命中条件后选物+给与（慢路径）。

    keyword 可为字符串或已编译正则（任务类名别名「超级变身卡」→ 悬停
    提示「稀有xx变身卡」/「稀有xx属性卡」，2026-11-29 用户口径）。
    给与面板一次只显示一个储物格：与 iter_slot_candidates 相同，从第 1
    格按钮开始固定逐格点击扫描，每格恰好扫一次（不单独扫「当前格」，
    2026-11-30 用户实机同一格被悬停两遍的问题）；切格前光标归位清提示
    框、切格前面板前台复检，绝不盲点。所有格都扫完仍无命中才报失败
    （未登记物品可能放在任意储物格）。
    每格先做模板排除：空格子、以及命中物品目录图标（≥0.9）的格子跳过
    悬停。keyword 为字符串时排除与目标名不相关的已登记物品；正则别名
    场景由 catalog_possible 按名称判定（「海蓝石」明确不是稀有变身卡/
    属性卡，跳过；「五叶属性卡」仍可能，照常悬停，用户 2026-11-30）。
    accept_lines(lines) → 命中行/None：提供时按提示框全框行判定（接受
    条件在 accept_lines，accept/keyword 不使用），见 _scan_grid_hover。
    """
    tried = []
    scanned = 0
    name_keyword = (None if hasattr(keyword, "search") or keyword is None
                    else keyword)

    def _scan_current():
        """扫当前显示的储物格（仅定位不到按钮/前台复检失败时兜底）。"""
        _base, cover, empty = _grid_skip_state(
            win, name_keyword, catalog_possible)
        return _scan_grid_hover(win, accept, keyword, tried, prefix,
                                skip_pts=cover, empty_pts=empty,
                                accept_lines=accept_lines)

    park_cursor(win)  # 清掉上一次悬停残留的提示框
    # 储物格按钮坐标必须在任何悬停之前从干净帧取
    base = bag.find_box_one_close(win)
    if base is None:
        # 定位不到储物格按钮：只扫当前显示的格子（不点击，不盲点）
        res, info = _scan_current()
        if res is not None:
            return res, info
        return False, (f"全格悬停未找到匹配物品（扫 1 个储物格，"
                       f"读到 {tried or '无'}）")
    for i, offset in enumerate(GIVE_SLOT_OFFSETS):
        park_cursor(win)
        if not bag.is_slot_panel_open(win):
            log(f"{prefix}给与面板不在前台，中止储物格切换", "WARN")
            if i == 0:
                # 还没切过格：退化为扫描当前显示的格子（不点击，不盲点）
                res, info = _scan_current()
                if res is not None:
                    return res, info
                scanned += 1
            break
        human_click(win, base.x, base.y + offset)
        time.sleep(SLOT_SWITCH_WAIT)
        scanned += 1
        res, info = _scan_current()
        if res is not None:
            return res, info
    return False, (f"全格悬停未找到匹配物品（扫 {scanned} 个储物格，"
                   f"读到 {tried or '无'}）")


def pick_and_give_status(win, icon, accept, keyword, prefix="",
                         accept_lines=None):
    """同 pick_and_give，返回 (status, 描述)，供调用方区分缺物与瞬态失败。

    status：
    - "given"：已选中物品并点击给与；
    - "absent"：逐储物格扫描后一个候选图标都没命中——可据此判定面板里
      没有该物品（五环缺装备终止用）；
    - "transient"：图标命中但提示名未读到/名称不匹配，或已选中但给与
      按钮未定位——面板仍在，调用方可下一轮重试，不能当缺物处理。
    accept_lines(lines) → bool：按提示框整框文本行复核（天书残卷标题行
    OCR 偶发丢卷号时用描述行「残卷第X卷」兜底，见 task_info.volume_any）。
    悬停读名走 read_tooltip_checked（多行逐行 accept + 异常更新帧重读）。
    """
    tried, hit_pts = [], 0
    scanned = 0
    for _slot, hits in iter_slot_candidates(win, [icon], prefix=prefix):
        scanned += 1
        for pt in hits.get(icon, []):
            hit_pts += 1
            name, _lines, seen = read_tooltip_checked(
                win, pt, keyword, accept=accept, accept_lines=accept_lines)
            time.sleep(CANDIDATE_GAP)
            if not name:
                tried.extend(t for t in seen if t not in tried)
                continue
            ok, info = _click_and_give(win, pt, name, prefix)
            return ("given" if ok else "transient"), info
    if not tried:
        if hit_pts:
            # 图标已命中但提示名一行都没读到：通常是 keyword 与游戏提示名
            # 不一致（2026-11-28 实机：规范名「配饰盒子」漏一字读不到，
            # 与「图标没找到」是两种故障，分开报便于直接定位）
            return "transient", (f"候选图标命中 {hit_pts} 处但悬停未读到名称"
                                 f"（名称关键词「{keyword}」，扫 {scanned} 个储物格）")
        return "absent", (f"给与面板未找到候选物品图标 {icon}"
                          f"（扫 {scanned} 个储物格）")
    return "transient", f"候选物品均不匹配（读到 {tried or '无'}）"


def pick_and_give(win, icon, accept, keyword, prefix="", accept_lines=None):
    """在给与面板里选目标物品并点给与。返回 (ok, 描述)。

    accept(name) → bool：名称行（含 keyword）是否命中任务要求；
    accept_lines(lines) → bool：整框提示框行复核（可选）；
    icon：候选物品图标模板（只用于定位候选格，名称由提示 OCR 决定）。
    """
    status, info = pick_and_give_status(win, icon, accept, keyword, prefix,
                                        accept_lines=accept_lines)
    return status == "given", info


def pick_and_give_any_of(win, candidates, prefix=""):
    """多个候选物品任选其一提交：每储物格一帧匹配全部候选图标。

    五环提交装备（水晶珠链/夜魔斗篷/神行靴任意一件，用户 2026-12-02）
    用：逐储物格一帧批量匹配三种图标 → 命中格按候选顺序悬停读名 →
    第一个名称复核通过的即选中并点给与。避免逐候选各扫一遍全部储物格
    （缺失的候选每轮空扫 ~6s，且缺项日志看起来像失败）。

    candidates：[ (icon, keyword, accept), ... ]，按优先级排序；keyword
    用于定位提示框名称行（可为稳定前缀），accept(name) → bool 复核完整
    名称。返回 (status, 描述)，语义同 pick_and_give_status：
    - "given"：已选中并点击给与；
    - "absent"：逐储物格扫描后所有候选图标一个都没命中（可判缺物）；
    - "transient"：图标命中但名称未读到/不匹配，或给与按钮未定位。
    悬停读名走 read_tooltip_checked：带区内全部含关键词行逐行判 accept
    （更短的噪声行不再盖过真标题），读不到通过行时更新帧重新识别（移开
    光标重悬停 + 重截新帧重读 + 带区 2x 补识），避免读到同一异常帧、
    面板每 5s 重试永不恢复（2026-12-30 实机 水晶珠链 被读成 转水晶）。
    """
    icons = [icon for icon, _kw, _acc in candidates]
    tried, hit_pts = [], 0
    scanned = 0
    for _slot, hits in iter_slot_candidates(win, icons, prefix=prefix):
        scanned += 1
        for icon, keyword, accept in candidates:
            for pt in hits.get(icon, []):
                hit_pts += 1
                name, _lines, seen = read_tooltip_checked(
                    win, pt, keyword, accept=accept)
                time.sleep(CANDIDATE_GAP)
                if not name:
                    tried.extend(t for t in seen if t not in tried)
                    continue
                ok, info = _click_and_give(win, pt, name, prefix)
                return ("given" if ok else "transient"), info
    if not tried:
        if hit_pts:
            return "transient", (f"候选图标命中 {hit_pts} 处但悬停未读到名称"
                                 f"（{len(candidates)} 个候选，扫 {scanned} 个储物格）")
        return "absent", (f"给与面板未找到候选物品图标"
                          f"（{len(candidates)} 个候选，扫 {scanned} 个储物格）")
    return "transient", f"候选物品均不匹配（读到 {tried or '无'}）"


# 打造款/未登记装备与炼妖石的悬停兜底关键词：图标模板找不到时按提示框
# 文字行扫描（聚灵台/周易灵力打造款名「9-12级炼妖石」「一级孩子装备」
# 「属性13炼妖石」，以及未登记的正常款如「木剑」+「等级：1级」）。
_ATTR_HOVER_KW = re.compile(
    r"(?:抗\S{0,4}\s*[+＋]\s*\d+"
    r"|属性\s*\d+"
    r"|(?:\d+\s*[-~～至到—–]\s*\d+)\s*(?:级|属性)?\s*的?\s*炼妖石)")
_LEVEL_HOVER_KW = re.compile(
    r"(?:等级[】\]]?\s*[：:]?\s*[零〇一二两三四五六七八九十百\d]+\s*级"
    r"|(?:[一二两三四五六七八九十]+|\d+)\s*级\s*(?:孩子|宝宝)?装备)")


def _attr_line_accept(low, high):
    """悬停读到的单行文本 → 属性是否达标（属性行或打造款名称前缀/区间）。"""
    def accept(line):
        attr = parse_attr_from_text(line)
        if attr is not None:
            return low <= attr <= high
        return attr_in_name(line, low, high)
    return accept


def _level_line_accept(low, high):
    """悬停读到的单行文本 → 等级是否达标（等级行或打造款名称自带等级）。"""
    def accept(line):
        level = parse_tooltip_level(line)
        if level is None:
            level = parse_level_from_name(line)
        return level is not None and low <= level <= high
    return accept


def pick_and_give_attr(win, candidates, low, high, prefix="",
                       named_attr_item=False, family="",
                       allow_unknown=False):
    """类别型给与（属性定值/区间）：批次定位 → 悬停读名+属性 → 达标才给与。

    candidates 为 [(icon, name), ...]（device.items.ItemDef 的 icon/name）。
    名称命中只说明图标像；属性以提示框属性行为准——同类不同属性的物品
    图标模板会互相命中（2026-11-27 实机：+8 沧海珠命中 +9 模板 0.925、
    +8 蓝田玉命中 0.98），只按名称会把不达标物品递出去（任务「9-12
    属性的炼妖石」，背包内同款 +8/+9 并存）。炼妖石模板 2026-11-30 起
    裁掉数量/属性角标（items.py 阈值 0.9）：同图标任意 +N 款 1.000；
    未裁时霄汉鼎 +10 款整图仅 0.616、低于 0.8 阈值从未被悬停（实机
    「候选物品属性均不满足 9-12」漏交教训）。
    family：类别候选的类别名（如「炼妖石」）——同帧用物品目录认出
    类别之外的已登记物品时跳过其格子悬停（2026-11-30 实机：蓝田玉
    裁角标模板 0.933/0.918 弱命中夜叉石/修罗玉格，逐格悬停白耗）。
    具名候选（named_attr_item，按物品名而非类别）不传：候选族是同一
    物品名，目录排除会误伤模板互命中的同族目标。
    named_attr_item：任务文案是「属性N的<具体物品名>」（如「属性13的
    云罗帐」，2026-11-28 实机）时置 True，接受两种形态：
    - 庭院打造的任务道具「属性13的云罗帐」（图标无角标、名称自带前缀、
      提示框无抗性行，实机给与面板读到「属性13的云罗帐」）；
    - 同名普通炼妖石的抗性行等于要求值（+13 符合属性13 的要求，用户
      2026-11-28 确认可提交）。
    类别型（named_attr_item=False，如「属性13的炼妖石」）同样接受两种
    形态：普通款的抗性行落在要求区间，或庭院打造任务道具「属性13的
    <石名>」的名称前缀数值落在区间（用户 2026-11-30：属性13的炼妖石，
    所有类别为炼妖石的都是候选，包括属性13的xxx 这样打造出来的）。
    返回 (ok, 描述)。
    """
    icons = [icon for icon, _name in candidates]
    names = {name for _icon, name in candidates}
    skip = ((lambda bgr: _nonfamily_cover_points(bgr, family, names))
            if family else None)
    # 类别型给与的名称行匹配要接受「通用打造款」：聚灵台为类别任务打造的
    # 道具直接叫「属性13的炼妖石」（不含任何具体石名），只按候选石名读名
    # 会读不到名称行、悬停后被跳过（2026-12-05 实机可乐可口给与面板：
    # 悬停看到「属性13的炼妖石」却不提交，用户报告）。与背包预检
    # courtyard_craft._attr_verify 同一口径：读名关键词并入类别名。
    keywords = {name: (re.compile(
                    f"(?:{re.escape(name)}|{re.escape(family)})")
                if family and family not in name else name)
                for _icon, name in candidates}
    tried, hit_pts = [], 0
    scanned = 0
    for _slot, hits in iter_slot_candidates(win, icons, prefix=prefix,
                                            skip=skip):
        scanned += 1
        for icon, name in candidates:
            for pt in hits.get(icon, []):
                hit_pts += 1
                seen, attr = read_tooltip(win, pt, keywords[name])
                time.sleep(CANDIDATE_GAP)
                if not seen:
                    continue
                tried.append(f"{seen}+{attr}" if attr is not None
                             else f"{seen}(属性未识别)")
                if named_attr_item:
                    # 任务道具名称自带「属性N的」前缀（无抗性行）；或普通
                    # 同名炼妖石抗性行等于要求值（属性不符的 +8/+9 不递）
                    ok_attr = (attr == low
                               or (attr is None
                                   and attr_in_name(seen, low)))
                else:
                    # 类别型：普通款读抗性行落在要求区间；聚灵台打造的
                    # 任务道具名称自带「属性N的」前缀、无抗性行（用户
                    # 2026-11-30：属性13的炼妖石，所有类别为炼妖石的都
                    # 是候选，包括属性13的xxx 这样打造出来的）
                    ok_attr = (attr is not None and low <= attr <= high) \
                        or (attr is None and attr_in_name(seen, low, high))
                if not ok_attr:
                    continue
                return _click_and_give(win, pt, seen, prefix)
    if allow_unknown:
        ok, info = pick_and_give_any(
            win, accept=_attr_line_accept(low, high), keyword=_ATTR_HOVER_KW,
            prefix=prefix)
        if ok:
            return True, info
    req = f"{low}" if low == high else f"{low}-{high}"
    if not tried:
        if hit_pts:
            return False, (f"候选图标命中 {hit_pts} 处但悬停未读到名称"
                           f"（扫 {scanned} 个储物格）")
        return False, (f"给与面板未找到候选物品图标"
                       f"（{len(icons)} 个模板，扫 {scanned} 个储物格）")
    if named_attr_item:
        return False, (f"未找到任务道具「属性{req}的…」或属性{req} 的同名"
                       f"炼妖石（扫 {scanned} 个储物格，读到 "
                       f"{tried or '无'}）")
    return False, (f"候选物品属性均不满足 {req}"
                   f"（扫 {scanned} 个储物格，读到 {tried or '无'}）")


def pick_and_give_level(win, candidates, low, high, prefix="", family="",
                        allow_unknown=False):
    """等级类别型给与（宝宝装备 1级或2级）：名称之外复核提示框等级行。

    candidates 为 [(icon, name), ...]。与 pick_and_give_attr 同链路，数值
    改读提示框「等级：N级」行——同类装备不同等级可能共用图标，只凭
    图标/名称会把不达标等级的装备递出去（2026-11-27 实机提示框
    「等级：1级」1.000）。未读到等级一律不递（宁可下轮重试）。
    family 为候选类别（如「宝宝装备」）：同帧用物品目录认出类别之外的
    已登记物品时跳过其格子悬停（2026-11-30 实机：白羽扇模板 0.80 命中
    海蓝石格白耗悬停）。allow_unknown：候选图标全部扫完仍无命中时，
    按提示框文字行全格悬停兜底（周易灵力打造款「一级孩子装备」「11级
    装备」名称自带等级、普通款如「木剑」未登记模板；用户 2026-12-24）。
    返回 (ok, 描述)。
    """
    icons = [icon for icon, _name in candidates]
    names = {name for _icon, name in candidates}
    skip = ((lambda bgr: _nonfamily_cover_points(bgr, family, names))
            if family else None)
    tried, hit_pts = [], 0
    scanned = 0
    for _slot, hits in iter_slot_candidates(win, icons, prefix=prefix,
                                            skip=skip):
        scanned += 1
        for icon, name in candidates:
            for pt in hits.get(icon, []):
                hit_pts += 1
                seen, level = read_tooltip_level(win, pt, name)
                time.sleep(CANDIDATE_GAP)
                if not seen:
                    continue
                eff_level = level if level is not None \
                    else parse_level_from_name(seen)
                tried.append(f"{seen} {eff_level}级" if eff_level is not None
                             else f"{seen}(等级未识别)")
                if eff_level is None or not (low <= eff_level <= high):
                    continue
                return _click_and_give(win, pt, seen, prefix)
    if allow_unknown:
        if family == "宝宝装备":
            # 宝宝装备全格兜底按提示框整框判别：人物装备的【等级】二级
            # （带【装备部位】等字段）不是宝宝装备（2026-12-30 实机胸甲）
            ok, info = pick_and_give_any(
                win, accept=None, keyword=_LEVEL_HOVER_KW, prefix=prefix,
                accept_lines=lambda lines: baby_equip_level_hit(
                    lines, low, high))
        else:
            ok, info = pick_and_give_any(
                win, accept=_level_line_accept(low, high),
                keyword=_LEVEL_HOVER_KW, prefix=prefix)
        if ok:
            return True, info
    req = f"{low}" if low == high else f"{low}-{high}"
    if not tried:
        if hit_pts:
            return False, (f"候选图标命中 {hit_pts} 处但悬停未读到名称"
                           f"（扫 {scanned} 个储物格）")
        return False, (f"给与面板未找到候选物品图标"
                       f"（{len(icons)} 个模板，扫 {scanned} 个储物格）")
    return False, (f"候选物品等级均不满足 {req} 级"
                   f"（扫 {scanned} 个储物格，读到 {tried or '无'}）")


# ---- 双选一给与面板（2026-11-27 可乐可口实机）----
# 面板：「请从两种物品任选一种给予（雅誉不同）」+ 上半部两种需求物品与
# 雅誉（如「物品 天书残卷一或二 / 雅誉 3」「物品 千年魂石 / 雅誉 40」）+
# 中间「待给予物品」框 + 确定按钮 + 下方物品格（6 列 × 2 行，只列出本次
# 可交的物品，实机 2026-11-28 实测无翻页需要）+ 底部 NPC 行（与旧给与
# 面板相同）。
# 交互（2026-11-27 实机逐步验证）：点物品格里的图标 → 该格红框选中、
# 「待给予物品」框显示该物品 → 点「确定」才真正给与；不点确定不会给出去，
# 点已选中的物品不会取消选择（重试安全）。
# 与旧给与面板（储物格列 + 给与按钮 + 悬停读名）完全不同，不能复用旧
# 选物链路；物品格是游戏按任务过滤后的可交列表，图标模板只用于在格子里
# 认出目标物品（千年魂石 47x47 同帧 1.00；旧天书模板在格内 0.832，取
# 0.8 阈值兼容；两模板交叉匹配实测 ≤0.46，无互命中风险）。
GIVE_CHOICE_TITLE_ICON = "give_choice_title.png"      # 顶部说明行（固定文案）
GIVE_CHOICE_TITLE_BAND = (470, 235, 905, 320)
GIVE_CHOICE_CONFIRM_ICON = "give_choice_confirm.png"  # 「确定」按钮
GIVE_CHOICE_CONFIRM_BAND = (620, 440, 780, 510)
# 物品格（6 列 × 2 行，实机网格 539..844 × 490..592；下缘须覆盖第二行
# 图标底部——旧带 578 会裁掉第二行图标下 1/4，模板分数掉到阈值以下）
GIVE_CHOICE_GRID_BAND = (528, 486, 862, 596)
GIVE_CHOICE_PENDING_BAND = (655, 300, 735, 370)       # 待给予物品框
# 双选一面板的 NPC 行比旧面板低（实机「NPC：梅花仙」(518,614)-(626,638)，
# 旧带 (520,565,740,615) 只擦到上缘读不到）
GIVE_CHOICE_NPC_REGION = (500, 600, 780, 652)
GIVE_CHOICE_THRESHOLD = 0.80
# 双选一面板已登记图标排除阈值：面板物品格图标比物品格截图模板小 1px
# （同款天书模板格内实测 0.832，2026-11-27），沿用本面板选物阈值 0.80；
# 宝宝装备同族图标不参与排除（见 _catalog_cover_points）。
CHOICE_CATALOG_EXCLUDE_THRESHOLD = 0.80
GIVE_CHOICE_SELECT_WAIT = 0.5       # 点物品后等选中渲染
GIVE_CHOICE_CONFIRM_TIMEOUT = 3.0   # 点确定后等面板关闭
GIVE_CHOICE_CONFIRM_POLL = 0.3
# 点确定后面板不关闭 = 物品加了锁（实机提示「xxx加了锁，请先解锁」）等
# 未给出（用户 2026-12-04 规则）：换下一件候选继续提交。换件前等一拍，
# 让加锁提示浮字渲染/消散，再复核面板在场才点下一格。
GIVE_CHOICE_LOCK_RETRY = 0.5


def give_choice_panel_open(img_np):
    """双选一给与面板是否在场（顶部说明行模板；须传完整帧）。

    注意：follow 传给 extra_dialog_handler 的 img_np 是 OCR 掩码帧
    （只保留追踪区 + 对话区像素，其余全黑），而说明行顶部在对话区上缘
    之外会被切掉（2026-11-27 实机：完整帧 1.000 / 掩码帧 0.267），
    面板在场也检测不到。任务侧轮询判定请用 give_choice_panel_in_items
    （对话区 OCR 文本），本函数仅用于完整帧（如 pick_choice_and_give
    内部的自截帧轮询）。
    """
    bgr = _bgr(img_np)
    if bgr is None:
        return False
    return game_map.match_frame_np(
        bgr, GIVE_CHOICE_TITLE_ICON,
        region=GIVE_CHOICE_TITLE_BAND) is not None


def give_choice_panel_in_items(items):
    """双选一给与面板是否在场（对话区 OCR 文本判定，掩码帧可用）。

    面板说明行「请从两种物品任选一种给予（雅誉不同）」在对话区 OCR 里
    仍可读出（2026-11-27 实机 0.93，说明行顶部略出对话区上缘但文字
    基线在内）；OCR 漏读说明行时用面板独有的两行「雅誉」需求行兜底。
    rect[0] >= 400 只认居中面板/对话框区，排除左侧任务追踪文本。
    """
    n_yayu = 0
    for txt, rect, score in items or []:
        if score < 0.55 or rect[0] < 400:
            continue
        text = txt or ""
        if "任选一种" in text:
            return True
        if "雅誉" in text:
            n_yayu += 1
    return n_yayu >= 2


def choice_panel_options(items):
    """双选一面板两列「物品 <名称>」「雅誉 <N>」→ [(名称, 雅誉|None), ...]。

    面板上半部同时列出本次的两种可选物品及各自雅誉（左/右两列）。追踪
    文案折行时续行行首是「)」，OCR 偶发整行漏读（2026-12-09 实机
    「金丹(40点雅誉)或天书残卷四或六(3点雅誉)」只剩金丹），任务文案解析
    少一种候选后，名称级排除会把真正的可交物品格（天书残卷）全跳过，
    给与空转到超时。面板两列是当前面板的权威候选：按同行「物品」标签
    配对名称行、按同列下方「雅誉」行读雅誉值（数字太小读不到时置 None）。
    只在对话区（x≥400）找，左侧追踪文本不参与。
    """
    rows = [((txt or "").strip(), rect) for txt, rect, score in (items or [])
            if score >= 0.55 and rect[0] >= 400]
    options, seen = [], set()
    for txt, rect in rows:
        if not txt.startswith("物品"):
            continue
        rest = txt[len("物品"):].lstrip("：: ")
        if rest:  # OCR 把「物品」标签和名称并成一行
            pair = (rest, rect)
        else:
            cy = (rect[1] + rect[3]) / 2.0
            pair = None
            for txt2, rect2 in rows:
                if not txt2 or txt2.startswith("物品") \
                        or "雅誉" in txt2 or txt2.startswith("待给予") \
                        or "任选" in txt2 or "确定" in txt2 \
                        or txt2.startswith("NPC"):
                    continue
                if abs((rect2[1] + rect2[3]) / 2.0 - cy) > 12:
                    continue
                if not 15 <= rect2[0] - rect[0] <= 90:
                    continue  # 名称在标签右侧同列（雅誉左侧「3」不算）
                if pair is None or rect2[0] < pair[1][0]:
                    pair = (txt2, rect2)
        if pair is None or not pair[0]:
            continue
        key = re.sub(r"\s+", "", pair[0])
        if key in seen:
            continue
        seen.add(key)
        options.append((pair[0], _choice_option_honor(rows, pair[1])))
    return options


def _choice_option_honor(rows, name_rect):
    """名称列下方的雅誉值：同行「雅誉N」或右侧纯数字行；读不到 None。"""
    for txt, rect in rows:
        if "雅誉" not in txt:
            continue
        cy = (rect[1] + rect[3]) / 2.0
        if not (name_rect[3] - 6 <= cy <= name_rect[3] + 40):
            continue
        if not (name_rect[0] - 60 <= rect[0] <= name_rect[0] + 30):
            continue
        m = re.search(r"\d+", txt)
        if m:
            return int(m.group(0))
        for txt2, rect2 in rows:
            if not re.fullmatch(r"\d+", txt2):
                continue
            if abs((rect2[1] + rect2[3]) / 2.0 - cy) > 12:
                continue
            if not (rect[2] - 10 <= rect2[0] <= rect[2] + 120):
                continue
            return int(txt2)
        return None
    return None


def _choice_panel_still_open(win):
    """换件重试前复核面板仍在场（防确定延迟关面板后点击落到世界）。

    返回 True 面板在场 / False 已关闭 / None 截帧失败（状态未知）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return None
    return give_choice_panel_open(img)


def _attempt_choice_give(win, pt, name, verify):
    """点选物品格 → verify 复核 → 点确定 → 等面板关闭。

    verify(img) → (ok, 描述)：点击选中后的复核（图标路径复核「待给予
    物品」框图标、逐格悬停路径复核格子选中红框），不通过不点确定。
    返回 (status, 描述)：
    - "given"：面板已关闭（给与成功）；
    - "failed"：确定后面板超时仍未关闭——物品可能加了锁（实机提示
      「xxx加了锁，请先解锁」，用户 2026-12-04 规则），调用方换下一件
      候选继续提交即可；
    - "error"：点击/复核/确定按钮定位失败（未点确定或状态不确定）。
    """
    human_click(win, pt[0], pt[1])
    time.sleep(GIVE_CHOICE_SELECT_WAIT)
    img = win.capture(force_activate=False)
    if img is None:
        return "error", f"已点「{name}」但复核帧截取失败（未点确定）"
    ok, why = verify(img)
    if not ok:
        return "error", why or f"已点「{name}」但未通过选中复核（未点确定）"
    btn = game_map.match_frame_np(
        game_map.bgr_frame(img), GIVE_CHOICE_CONFIRM_ICON,
        region=GIVE_CHOICE_CONFIRM_BAND, fallback=False)
    if btn is None:
        return "error", f"已选「{name}」但未找到确定按钮（未点确定）"
    human_click(win, btn[0], btn[1])
    deadline = time.time() + GIVE_CHOICE_CONFIRM_TIMEOUT
    while time.time() < deadline:
        img2 = win.capture(force_activate=False)
        if img2 is None:
            time.sleep(GIVE_CHOICE_CONFIRM_POLL)
            continue
        if not give_choice_panel_open(img2):
            return "given", f"已给与「{name}」"
        time.sleep(GIVE_CHOICE_CONFIRM_POLL)
    return "failed", (f"已点确定但面板未关闭（「{name}」可能加了锁/未给出）")


def pick_choice_and_give(win, candidates, prefix=""):
    """双选一面板：按候选顺序点选物品 → 复核待给予框 → 点确定。

    candidates 为 [(icon, name), ...]（按优先顺序；图标模板在物品格里
    定位）。只点确定前复核「待给予物品」框已显示同一图标，否则不点确定。
    某件点确定后面板未关闭（物品加锁「请先解锁」，2026-12-04 用户规则）
    时换下一个候选继续提交；全部候选都未给出才返回失败。换件前复核面板
    仍在场——确定延迟关面板时按已给与处理，绝不在面板关闭后点击（会点
    进世界让人物起步）。返回 (ok, 描述)。
    """
    if not candidates:
        return False, "没有候选物品"
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截帧失败（双选一给与面板物品格）"
    bgr = game_map.bgr_frame(img)
    # 按有效阈值分组批量匹配：match_frame_multi 一次只吃一个阈值，
    # 带数量角标的模板（珍兽丹 0.69）与默认 0.8 的模板分组各调一次，
    # 每组共用同一帧（灰度转换按组各做一次，阈值种类极少）。
    groups = {}
    for icon, _name in candidates:
        groups.setdefault(_icon_threshold(icon, GIVE_CHOICE_THRESHOLD),
                          []).append(icon)
    hits = {}
    for th, icons in groups.items():
        hits.update(game_map.match_frame_multi(
            bgr, icons, threshold=th,
            regions=[GIVE_CHOICE_GRID_BAND] * len(icons)))
    tried, locked = [], []
    for icon, name in candidates:
        pt = hits.get(icon)
        if pt is None:
            tried.append(name)
            continue

        def _verify_pending(img2, icon=icon, name=name):
            pending = game_map.match_frame_np(
                game_map.bgr_frame(img2), icon,
                threshold=_icon_threshold(icon, GIVE_CHOICE_THRESHOLD),
                region=GIVE_CHOICE_PENDING_BAND, fallback=False)
            if pending is None:
                return False, f"已点「{name}」但待给予框未显示该物品（未点确定）"
            return True, ""

        status, info = _attempt_choice_give(win, pt, name, _verify_pending)
        if status == "given":
            log(f"{prefix}已选择「{name}」并点击确定，面板已关闭", "SYS")
            return True, f"已给与「{name}」"
        if status == "error":
            return False, info
        # failed：确定后面板仍未关闭（物品加锁「请先解锁」等）→ 换下一件
        locked.append(name)
        log(f"{prefix}「{name}」点确定后面板未关闭（可能加了锁），"
            f"换下一件提交", "WARN")
        time.sleep(GIVE_CHOICE_LOCK_RETRY)
        still = _choice_panel_still_open(win)
        if still is None:
            return False, f"已点确定但复核帧截取失败（「{name}」可能未给出）"
        if not still:
            log(f"{prefix}面板在等待后关闭（关闭延迟），按已给与「{name}」处理",
                "SYS")
            return True, f"已给与「{name}」（关闭延迟）"
    if locked:
        return False, (f"候选物品均未给出（可能加了锁，请先解锁）："
                       f"{'、'.join(locked)}")
    return False, (f"物品格未找到候选物品图标"
                   f"（{len(candidates)} 个模板，未命中 {tried}）")


# ---- 双选一面板：逐格悬停读提示框（等级类别给与，用户 2026-11-28）----
# 实机「找到一个11~14级装备(30点雅誉)或猕猴桃(4点雅誉)，并将其交给空慈
# 方丈」：11~14 级装备是**类别**，无法把全部装备登记成图标模板。给与面板
# 物品格只列本次可交物品（用户规则：可交的一定在格子里，不需要翻背包），
# 改用逐格悬停读游戏提示框：装备提示框带「【等级】十一级」行（中文数字，
# 2026-11-28 实机 OCR 0.994），按区间判定；所有格都为空 = 没有可交物品
# → 任务侧先点 X 关面板、再去庭院打造（用户 2026-11-28 规则）。
# 物品格实机标定（2026-11-28 可乐可口帧）：6 列 × 2 行，格宽/行高 51px，
# 首格中心 (563,515)，网格左缘 539 / 上缘 491。空格是纯暗橄榄底色
# RGB(32,28,0)（采样区偏离像素 0.000），有物品的格图标占 0.366（阈值
# 0.05，余量 >7 倍）。分页箭头存在但面板只列单页可交物品，未做翻页。
GIVE_CHOICE_GRID_COLS = (563, 614, 665, 716, 767, 818)
GIVE_CHOICE_GRID_ROWS = (515, 566)
GIVE_CHOICE_CELL_HALF = 22          # 占用判定采样半宽（覆盖图标区）
GIVE_CHOICE_CELL_BG = (32, 28, 0)   # 空格底色（RGB，实机 2026-11-28）
GIVE_CHOICE_CELL_PIXEL_DEV = 25     # 单像素与底色的偏差阈值（三通道和）
GIVE_CHOICE_CELL_OCCUPIED = 0.05    # 偏离像素占比 ≥ 此值判为有物品

# 提示框定位：停光标后截基线帧 → 悬停目标格截帧 → 帧差取最大变化暗色
# 区域（提示框是深色遮罩：面板米色 566→82、世界 300→60）。面板/任务追踪
# 自身文字两帧完全一致（不变暗）；世界静止（实测相邻 1s 帧差均值 0.20、
# 无 >2000px 连通块），帧差只留下提示框与格高亮，提示框面积 ~3.4 万 px
# 远大于格高亮 ~2.5 千。只 OCR 提示框区域，避免把面板「物品/雅誉/NPC」
# 文字与左侧任务追踪文案混进提示框行。
CHOICE_TOOLTIP_DIFF = 60            # 帧差阈值（三通道和）
CHOICE_TOOLTIP_MIN_AREA = 2000      # 提示框遮罩最小面积（实机 ~34000）
CHOICE_TOOLTIP_MAX_RATIO = 0.6      # 超过带区面积该比例视为画面异常，丢弃
CHOICE_TOOLTIP_DARK_SUM = 150       # 提示框底色亮度上界（三通道和，实机 60-90）
# 双选一面板悬停后等提示框完全渲染。2026-12-09 实机：0.75s（TOOLTIP_WAIT）
# 截到半渲染提示框，标题读成「天」「卷一」碎片、整行读成左侧透出的竖排
# 「道具」标签；本面板读格本来就是 ~2s 级慢路径，多等 0.45s 换准确更值。
CHOICE_TOOLTIP_WAIT = 1.2
CHOICE_EMPTY_RECHECK_WAIT = 0.5     # 全空复核（防面板刚开、物品未渲染）
# 选中复核：点击后格子出现 2px 红框（实机选中 402 红像素、未选中 0），
# 只数格子外圈防红色物品图标误判。
GIVE_CHOICE_SELECT_RED = 80
# 面板关闭按钮（右上角 X）：与队伍面板同款游戏关闭按钮 zudui_close
# （实机双选一面板 0.991 命中 (866,251)；Esc 对该面板无效——实测按 Esc
# 后标题模板仍 1.00）。
GIVE_CHOICE_CLOSE_ICON = "zudui_close.png"
GIVE_CHOICE_CLOSE_BAND = (835, 228, 900, 275)
GIVE_CHOICE_CLOSE_THRESHOLD = 0.9
GIVE_CHOICE_CLOSE_TIMEOUT = 3.0
GIVE_CHOICE_CLOSE_POLL = 0.3


def choice_cell_points():
    """双选一面板物品格中心 [(x, y)]（行优先，每行从左到右）。"""
    return [(x, y) for y in GIVE_CHOICE_GRID_ROWS
            for x in GIVE_CHOICE_GRID_COLS]


def _rgb_arr(img):
    """PIL/RGB 帧 → RGB numpy（int16，供像素判定）。"""
    return np.asarray(img)[:, :, :3].astype(np.int16)


def choice_occupied_cells(img):
    """双选一面板物品格里放了物品的格子中心（img 为 PIL 帧）。

    悬停会改变格子渲染（高亮/提示框遮挡），判定前须先把光标停到面板外
    （见 pick_choice_by_grid）。全空 = 本次没有可交物品。
    """
    if img is None:
        return []
    arr = _rgb_arr(img)
    h, w = arr.shape[:2]
    bg = np.array(GIVE_CHOICE_CELL_BG, dtype=np.int16)
    half = GIVE_CHOICE_CELL_HALF
    out = []
    for x, y in choice_cell_points():
        l, t = max(0, x - half), max(0, y - half)
        r, b = min(w, x + half), min(h, y + half)
        if r - l < 8 or b - t < 8:
            continue
        cell = arr[t:b, l:r]
        dev = np.abs(cell - bg).sum(axis=2) > GIVE_CHOICE_CELL_PIXEL_DEV
        if float(dev.mean()) >= GIVE_CHOICE_CELL_OCCUPIED:
            out.append((x, y))
    return out


def _tooltip_box(base_img, hover_img, band):
    """帧差定位提示框：两帧最大变化暗色区域的 bbox；无提示框返回 None。

    提示框是深色遮罩（面板米色 566→82），悬停格高亮也在帧差里但面积小
    一个数量级；底部亮度上界校验防把亮色世界动画当提示框。
    """
    l, t, r, b = [int(v) for v in band]
    l, t = max(0, l), max(0, t)
    w, h = base_img.size
    r, b = min(w, r), min(h, b)
    if r - l < 20 or b - t < 20:
        return None
    base = np.asarray(base_img)[t:b, l:r, :3].astype(np.int16)
    hover = np.asarray(hover_img)[t:b, l:r, :3].astype(np.int16)
    diff = np.abs(hover - base).sum(axis=2)
    mask = (diff > CHOICE_TOOLTIP_DIFF).astype(np.uint8)
    n, _labels, stats, _cent = cv2.connectedComponentsWithStats(mask, 8)
    best = None
    for i in range(1, n):
        x, y, bw, bh, area = (int(v) for v in stats[i])
        if area < CHOICE_TOOLTIP_MIN_AREA:
            continue
        if best is None or area > best[4]:
            best = (x, y, bw, bh, area)
    if best is None:
        return None
    x, y, bw, bh, _area = best
    if bw * bh > (r - l) * (b - t) * CHOICE_TOOLTIP_MAX_RATIO:
        return None  # 变化区域过大：画面异常（非提示框）
    roi = hover[y:y + bh, x:x + bw]
    if float(roi.reshape(-1, roi.shape[-1]).mean()) > CHOICE_TOOLTIP_DARK_SUM:
        return None  # 亮色区域：世界动画/面板高亮，不是提示框
    m = 2
    return (l + x - m, t + y - m, l + x + bw + m, t + y + bh + m)


# 装备等级提示行：高级装备「【等级】十一级」（中文数字，2026-11-28 实机）；
# 宝宝装备「等级：1级」（阿拉伯数字，2026-11-27 实机）。「等级需求 100级
# 或3转」不匹配：中文式要求等级后直接是数字+级（需求/阿拉伯数字均不中），
# 阿拉伯式要求带冒号。
_CN_NUM_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3,
                  "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_NUM_UNITS = {"十": 10, "百": 100}
_TOOLTIP_LEVEL_CN_RE = re.compile(
    r"等级[】\]]?\s*[：:]?\s*([零〇一二两三四五六七八九十百]+)\s*级")
_TOOLTIP_LEVEL_AR_RE = re.compile(r"等级\s*[：:]\s*(\d+)\s*级")


def cn_number(text):
    """中文数字 → int（「十一」11、「二十」20、「一百六十」160）；失败 None。"""
    text = (text or "").strip()
    if not text:
        return None
    total = num = 0
    for ch in text:
        if ch in _CN_NUM_DIGITS:
            num = _CN_NUM_DIGITS[ch]
        elif ch in _CN_NUM_UNITS:
            total += (num or 1) * _CN_NUM_UNITS[ch]
            num = 0
        else:
            return None
    return total + num


def parse_tooltip_level(text):
    """提示框 OCR 行 → 装备等级：中文「【等级】十一级」优先，阿拉伯兜底。"""
    m = _TOOLTIP_LEVEL_CN_RE.search(text or "")
    if m:
        return cn_number(m.group(1))
    m = _TOOLTIP_LEVEL_AR_RE.search(text or "")
    if m:
        return int(m.group(1))
    return None


# ---- 人物装备 / 宝宝装备提示框判别（2026-12-30 实机）----
# 人物装备（含装备栏对比「当前装备」）提示框带【装备部位】【装备角色】
# 【品质】【特技】字段，等级行是「【等级】二级」（中文数字+方括号）；
# 宝宝装备没有这些字段，识别标志是描述行「宝宝的…」或「性别要求：
# 男/女/无」+「等级：1级」（冒号+数字），与 bag-item-register 采集脚本
# 同口径。2026-12-30 实机：300环诊断 1级或2级宝宝装备 把人物装备
# 「胸甲」（【等级】二级）当宝宝装备报已有——全格悬停兜底只看等级行。
CHAR_EQUIP_MARKS = ("装备部位", "品质】", "装备角色", "特技】")
BABY_EQUIP_MARKS = ("宝宝的", "性别要求")


def is_char_equip_lines(lines):
    """提示框文本行是否含人物装备字段（装备部位/品质/装备角色/特技）。"""
    return any(m in (t or "") for t in lines or () for m in CHAR_EQUIP_MARKS)


def baby_equip_level_hit(lines, low, high):
    """提示框全部行 → 宝宝装备等级达标行；非宝宝装备/等级不符 None。

    接受两种宝宝装备形态：
    - 普通/未登记款：无人物装备字段 + 带「宝宝的…」或「性别要求」行，
      等级行「等级：N级」落在 [low, high]；
    - 周易灵力打造款：名称行自带等级（「一级孩子装备」）。
    人物装备（带【装备部位】等字段）一律不认，即使【等级】N级落在区间。
    """
    texts = [t or "" for t in lines or () if t]
    if is_char_equip_lines(texts):
        return None
    for text in texts:
        lv = parse_level_from_name(text)
        if lv is not None:
            return text if low <= lv <= high else None
    if not any(m in t for t in texts for m in BABY_EQUIP_MARKS):
        return None
    for text in texts:
        lv = parse_tooltip_level(text)
        if lv is not None:
            return text if low <= lv <= high else None
    return None


# 周易灵力打造款装备的名称本身带等级（「一级孩子装备」「11级装备」），
# 没有普通装备的「等级：N级」提示行（用户 2026-12-24：1/2级孩子装备
# 打造出来是「一级孩子装备」，普通款才是木剑等「等级：1级」）。
_LEVEL_NAME_RE = re.compile(
    r"^(?:[一二两三四五六七八九十]+|\d+)\s*级\s*(?:孩子|宝宝)?装备$")


def parse_level_from_name(name):
    """物品名 → 等级（「一级孩子装备」→1、「11级装备」→11）；无则 None。"""
    text = re.sub(r"\s+", "", name or "")
    if not _LEVEL_NAME_RE.match(text):
        return None
    m = re.match(r"([一二两三四五六七八九十]+|\d+)", text)
    num = m.group(1)
    if num.isdigit():
        return int(num)
    return cn_number(num)


def _merge_tooltip_rows(lines):
    """提示框 OCR 行 → 按视觉行合并文本行（同行拆框拼接 + 竖排标签过滤）。

    2026-12-09 实机（双选一面板悬停天书残卷/灵心要诀）：提示框标题被
    OCR 拆成多个同行框（「天书残卷」+「第二卷」，名称行只剩「天」「卷一」
    碎片），且提示框深色半透明底会透出左侧竖排分类标签「道具」——旧
    「前 3 行取最短」启发式把碎片/标签当物品名，卷号 matcher 全不命中。
    先丢弃窄高竖排标签，再把同一视觉行（y 中心差 ≤10px）的框按 x 序
    拼回整行；行序按 y。返回合并后的文本行列表。
    """
    rows = []
    for t, r, _s in lines or ():
        w = (r[2] - r[0]) if r else 0
        h = (r[3] - r[1]) if r else 0
        if w and h > w * 1.3 and w < 40:
            continue  # 竖排分类标签（道具/药品…），不是物品名/描述
        cy = (r[1] + r[3]) / 2 if r else 0.0
        x0 = r[0] if r else 0
        for row in rows:
            if abs(row["cy"] - cy) <= 10:
                row["cells"].append((x0, t))
                break
        else:
            rows.append({"cy": cy, "cells": [(x0, t)]})
    merged = []
    for row in sorted(rows, key=lambda rr: rr["cy"]):
        cells = sorted(row["cells"], key=lambda c: c[0])
        merged.append("".join(t for _x, t in cells))
    return merged


def read_choice_cell(win, pt, prefix=""):
    """悬停双选一面板物品格 → (物品名, 等级, 提示框文本行)。

    停光标清残留提示框 → 截基线帧 → 悬停目标格 → 等提示框渲染 → 截帧 →
    帧差定位提示框只 OCR 提示框区域。OCR 行先经 _merge_tooltip_rows 合并
    同行拆框、过滤竖排分类标签，再取最上方几行里最短的一行作名称（标题
    行，描述行更长）；等级按 parse_tooltip_level 读。空格悬停不出现
    提示框 → (None, None, [])。
    """
    park_cursor(win)
    base = win.capture(force_activate=False)
    if base is None:
        return None, None, []
    if not _hover(win, pt[0], pt[1]):
        return None, None, []
    time.sleep(CHOICE_TOOLTIP_WAIT)
    hover = win.capture(force_activate=False)
    if hover is None:
        return None, None, []
    box = _tooltip_box(base, hover, tooltip_band(pt, hover.size))
    if box is None:
        return None, None, []
    try:
        items, _ = game_map.ocr_region(hover, box)
    except Exception:  # noqa: BLE001 —— OCR 异常按未读到提示框处理
        return None, None, []
    merged = _merge_tooltip_rows(
        [(t, r, s) for t, r, s in items or [] if s >= 0.55 and t])
    if not merged:
        return None, None, []
    name = min(merged[:3], key=len)
    level = None
    for t in merged:
        level = parse_tooltip_level(t)
        if level is not None:
            break
    return name, level, merged


def _matcher_hit(accept, name, level, lines):
    """调用选物匹配器：新契约 accept(name, level, lines)，兼容两参旧写法。

    类名别名（「超级变身卡」）需要提示框全部行——标题行「五叶属性卡」
    不含「稀有」，只给名称行永远匹配不到（2026-11-29 用户口径）。
    """
    try:
        return bool(accept(name, level, lines))
    except TypeError:
        return bool(accept(name, level))


def cell_selected(img, pt):
    """点击后物品格是否出现选中红框（只数格子外圈，防红色图标误判）。"""
    if img is None:
        return False
    arr = _rgb_arr(img)
    h, w = arr.shape[:2]
    l, t = max(0, pt[0] - 26), max(0, pt[1] - 26)
    r, b = min(w, pt[0] + 26), min(h, pt[1] + 26)
    roi = arr[t:b, l:r]
    if roi.shape[0] < 8 or roi.shape[1] < 8:
        return False
    red = ((roi[:, :, 0] > 120) & (roi[:, :, 1] < 90)
           & (roi[:, :, 2] < 90))
    ring = np.zeros(red.shape, dtype=bool)
    ring[:3, :] = True
    ring[-3:, :] = True
    ring[:, :3] = True
    ring[:, -3:] = True
    return int((red & ring).sum()) >= GIVE_CHOICE_SELECT_RED


def pick_choice_by_grid(win, matchers, prefix="", catalog_possible=None):
    """双选一面板：逐占用格悬停读提示框 → 按 matcher 顺序选物 → 点确定。

    matchers 为 [(label, accept(name, level, lines)), ...]，调用方按雅誉
    偏好排序；lines 为提示框全部 OCR 行（类名别名需要，如「超级变身卡」
    的提示框描述行「稀有五行属性卡！」），两参旧写法仍兼容。accept 返回
    True 表示该格物品满足该候选。**最高优先候选（matchers[0]）一旦命中
    立即选物，不再悬停剩余格**——更优候选不可能再出现，提前选物把常见
    情形从「逐格扫满 ~2s/格」降到 1-2 格（2026-12-04 实机：12 级装备
    已命中仍扫满 6 格，用户以为脚本不提交而手动停止）。**某件点确定后
    面板不关闭（物品加锁「xxx加了锁，请先解锁」，2026-12-04 用户规则）
    时标记该格失败、换下一件候选继续提交**（已读格按雅誉偏好续找，不够
    再续扫未读格）；换件前复核面板仍在场，确定延迟关面板按已给与处理，
    绝不在面板关闭后点击。catalog_possible（name → bool，可选）为类名
    别名的名称级可能判定：已登记图标命中且名称明确不可能（「海蓝石」对
    「超级变身卡」）的格子跳过悬停（用户 2026-11-30），名称仍可能的
    （「五叶属性卡」）照常悬停复核。返回 (status, 描述)：
    - "given"：已选物并点确定、面板已关闭；
    - "empty"：物品格全部为空（两帧复核）——没有可交物品；
    - "no_match"：格子有物品但都不满足候选（读到名称/等级供排查）；
    - "read_failed"：格子有物品但悬停一次提示框都没读到（OCR/帧差异常，
      不代表没有可交物品，调用方不得据此去庭院打造）；
    - "locked"：有候选但每次点确定后面板都未关闭（物品加锁等，已逐件
      换格重试）——面板仍在，但有可交物品均加锁 = 无可提交候选（面板
      列出的物品一定是本次可交物品）；调用方定处理策略（300环 侧按
      缺物转打造兜底，2026-12-31 用户规则）；
    - "no_panel"/"error"：面板不在场/点击或复核失败（未给出物品）。
    不点确定前任何一步失败都不会给出物品（点已选中的物品不取消选择，
    重试安全）。
    """
    park_cursor(win)  # 清残留提示框（会把提示框/高亮算成物品）
    img = win.capture(force_activate=False)
    if img is None:
        return "error", "截帧失败（双选一给与面板）"
    if not give_choice_panel_open(img):
        return "no_panel", "双选一给与面板不在场"
    occupied = choice_occupied_cells(img)
    if not occupied:
        # 面板刚弹出、物品还没渲染的过渡帧同样是全空：隔一拍复核
        time.sleep(CHOICE_EMPTY_RECHECK_WAIT)
        img = win.capture(force_activate=False)
        occupied = choice_occupied_cells(img)
    if not occupied:
        return "empty", "物品格全部为空（两帧复核，没有可交物品）"
    skip_pts = ()
    if catalog_possible is not None:
        # 同一帧批量匹配已登记图标（面板图标略小，用本面板 0.80 阈值）
        skip_pts = tuple(_catalog_cover_points(
            game_map.bgr_frame(img), possible=catalog_possible,
            region=GIVE_CHOICE_GRID_BAND,
            threshold=CHOICE_CATALOG_EXCLUDE_THRESHOLD))
    # 逐格扫描与选物合并：最高优先候选一旦读出即尝试提交；确定后面板
    # 未关闭（物品加锁「xxx加了锁，请先解锁」，2026-12-04 用户规则）则
    # 标记该格失败换下一件——已读格里按雅誉偏好继续找，找不到再续扫。
    pending = []
    skipped = 0
    for pt in occupied:
        if skip_pts and _near_grid_point(pt, skip_pts):
            skipped += 1
            continue
        pending.append(pt)
    if skipped:
        log(f"{prefix}双选一面板跳过 {skipped} 格已登记非目标物品（不悬停）",
            "INFO")
    reads = []
    failed = set()       # 确定后面板未关闭的格（加锁等），不再尝试
    locked = []          # 因加锁/未给出而换掉的物品名（失败描述用）
    top = matchers[0] if matchers else None
    idx = 0

    def _choose():
        """未失败格里按 matcher 偏好选下一个候选；没有 → None。"""
        for label, accept in matchers or []:
            for pt, name, level, lines in reads:
                if pt in failed:
                    continue
                try:
                    hit = _matcher_hit(accept, name, level, lines)
                except Exception:  # noqa: BLE001 —— matcher 异常不中断选物
                    hit = False
                if hit:
                    return (pt, name, label)
        return None

    chosen = None
    while True:
        # 读格直到有候选可试或全部读完。最高优先候选（matchers 按雅誉
        # 偏好排序，首位即最优）一旦读出即停——剩余格不可能给出更好的
        # 选择（2026-12-04 实机：12 级装备已命中仍逐格扫满 6 格 ~12s，
        # 用户以为脚本不提交手动停止）；该件加锁未给出时继续续扫。
        while idx < len(pending) and chosen is None:
            pt = pending[idx]
            idx += 1
            name, level, lines = read_choice_cell(win, pt, prefix=prefix)
            if name is None and level is None:
                # 有物品的格必然有提示框：读不到按瞬时失败重试一次
                name, level, lines = read_choice_cell(win, pt, prefix=prefix)
            reads.append((pt, name, level, lines))
            lv = f"【等级】{level}级" if level is not None else ""
            log(f"{prefix}给与面板格 {pt}：{name or '(未读到提示框)'}{lv}",
                "INFO")
            if top is not None:
                try:
                    early = _matcher_hit(top[1], name, level, lines)
                except Exception:  # noqa: BLE001 —— matcher 异常按未命中
                    early = False
                if early:
                    chosen = (pt, name, top[0])
                    log(f"{prefix}第 {len(reads)} 格已命中最高优先候选"
                        f"「{top[0]}」，提前选物", "INFO")
                    break
            time.sleep(CANDIDATE_GAP)
        if chosen is None:
            chosen = _choose()
        if chosen is None and pending:
            # 用户规则（2026-12-09 复述，2026-11-28 既定）：双选一面板里
            # 列出来的物品都是本次可交的——提示框名称/等级读不出来（如实机
            # 标题被 OCR 拆成「天」「卷一」碎片，卷号 matcher 全不命中）时
            # 按格子顺序任选提交，不得空转到超时；雅誉偏好只在能识别时
            # 生效（matchers 已按偏好排序，高优先在前）。已按登记图标
            # 排除的格（pending 之外）不参与，防止类名别名环误提非目标。
            free = [pt for pt in pending if pt not in failed]
            if free:
                pt = free[0]
                name = next((n for p, n, _lv, _ls in reads if p == pt),
                            None)
                chosen = (pt, name or "面板可交物品", "面板可交物品兜底")
                log(f"{prefix}双选一给与：候选名称未识别，按面板列出的"
                    f"可交物品提交第 {len(reads)} 格", "SYS")
        if chosen is None:
            break  # 没有可试候选：所有候选格都试过且面板仍未关闭
        pt, name, label = chosen
        chosen = None
        park_cursor(win)  # 提示框可能盖住确定按钮
        status, info = _attempt_choice_give(
            win, pt, name,
            lambda img, pt=pt, name=name: (
                (True, "") if cell_selected(img, pt) else
                (False, f"已点「{name}」但格子未出现选中红框（未点确定）")))
        if status == "given":
            log(f"{prefix}已选择「{name}」（{label}）并点击确定，面板已关闭",
                "SYS")
            return "given", f"已给与「{name}」（{label}）"
        if status == "error":
            return "error", info
        # failed：确定后面板仍未关闭（物品加锁「请先解锁」等）→ 换一件
        failed.add(pt)
        locked.append(name)
        log(f"{prefix}「{name}」点确定后面板未关闭（可能加了锁），"
            f"换一件提交", "WARN")
        time.sleep(GIVE_CHOICE_LOCK_RETRY)
        still = _choice_panel_still_open(win)
        if still is None:
            return "error", f"已点确定但复核帧截取失败（「{name}」可能未给出）"
        if not still:
            log(f"{prefix}面板在等待后关闭（关闭延迟），按已给与「{name}」"
                f"处理", "SYS")
            return "given", f"已给与「{name}」（{label}，关闭延迟）"
    if locked:
        return "locked", (f"候选物品均已尝试但确定后面板未关闭（可能加了"
                          f"锁，请先解锁）：{'、'.join(locked)}")
    if not reads:
        # 占用格全部按已登记图标排除：没有可交物品（模板已认出名称）
        return "no_match", (f"物品格没有可交物品"
                            f"（{skipped} 格已按登记图标排除）")
    if not any(n is not None or lv is not None
               for _p, n, lv, _lines in reads):
        return "read_failed", "物品格有物品但悬停未读到提示框"
    got = "、".join(
        f"{n or '?'}" + (f"({lv}级)" if lv is not None else "")
        for _p, n, lv, _lines in reads)
    return "no_match", f"物品格没有可交物品（读到 {got or '无'}）"


def close_choice_panel(win, prefix=""):
    """关闭双选一给与面板：点面板右上角 X（Esc 对该面板无效，实机实测）。

    去庭院打造前必须先关面板（用户 2026-11-28），残留面板会挡住后续
    世界/导航点击。返回是否已关闭。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if not give_choice_panel_open(img):
        return True
    score, pt = game_map.best_match_np(
        game_map.bgr_frame(img), GIVE_CHOICE_CLOSE_ICON,
        region=GIVE_CHOICE_CLOSE_BAND)
    if pt is None or score < GIVE_CHOICE_CLOSE_THRESHOLD:
        log(f"{prefix}未找到给与面板关闭按钮（最佳匹配 {score:.2f}）", "WARN")
        return False
    human_click(win, pt[0], pt[1])
    deadline = time.time() + GIVE_CHOICE_CLOSE_TIMEOUT
    while time.time() < deadline:
        time.sleep(GIVE_CHOICE_CLOSE_POLL)
        img = win.capture(force_activate=False)
        if img is not None and not give_choice_panel_open(img):
            log(f"{prefix}已关闭给与面板", "SYS")
            return True
    return False


# 旧给与面板（储物格列 + 给与按钮）关闭按钮：与双选一/队伍面板同款 X
# （zudui_close.png）。旧面板无可交物品时要先关面板再去打造（用户
# 2026-11-28 规则，2026-12-23 实机该路径无打造兜底卡在给与面板 7min）。
# 搜索带放宽到面板右上角区域（面板可拖动但整体位置基本固定）。
GIVE_PANEL_CLOSE_ICON = "zudui_close.png"
GIVE_PANEL_CLOSE_BAND = (800, 210, 930, 305)
GIVE_PANEL_CLOSE_THRESHOLD = 0.9
GIVE_PANEL_CLOSE_TIMEOUT = 3.0
GIVE_PANEL_CLOSE_POLL = 0.3


def close_give_panel(win, prefix=""):
    """关闭旧给与面板（储物格列 + 给与按钮）：点面板右上角 X。

    面板不在场视为已关闭；未找到 X 模板返回 False（不盲点未知窗口）。
    先 park 光标清悬停提示框：提示框会盖住面板左缘 give_title 导致
    在场判定误判「已关闭」而跳过关闭。
    """
    park_cursor(win)
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if not give_panel_open(np.asarray(img)):
        return True
    score, pt = game_map.best_match_np(
        game_map.bgr_frame(img), GIVE_PANEL_CLOSE_ICON,
        region=GIVE_PANEL_CLOSE_BAND)
    if pt is None or score < GIVE_PANEL_CLOSE_THRESHOLD:
        log(f"{prefix}未找到给与面板关闭按钮（最佳匹配 {score:.2f}）", "WARN")
        return False
    human_click(win, pt[0], pt[1])
    deadline = time.time() + GIVE_PANEL_CLOSE_TIMEOUT
    while time.time() < deadline:
        time.sleep(GIVE_PANEL_CLOSE_POLL)
        img = win.capture(force_activate=False)
        if img is not None and not give_panel_open(np.asarray(img)):
            log(f"{prefix}已关闭给与面板", "SYS")
            return True
    return False
