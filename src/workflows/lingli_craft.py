# -*- coding: utf-8 -*-
"""老君丹房 周易「灵力打造」物品流程（300环给与环缺物时的兜底打造）。

与庭院打造（courtyard_craft：管家 → 庭院聚灵台，耗灵气、金色光圈标
候选物品）区分：本流程是老君丹房的**灵力打造**（耗灵力、面板无光圈、
按录入的物品清单选物）。

用户 2026-12-19 规则 + 实机标定（可乐可口 36096466）：
1. 进入老君丹房（map_nav 特殊地图入口：长安 385,9 门派使者对话）后，
   在丹房 41,32 ± 10 格内找「周易」NPC（名字模板 lingli_zhouyi.png
   0.999 或 OCR 黄色文字「周易」）；点 NPC 本体（名字标签中心上方
   ~66px）打开对话框；
2. 点绿色选项「使用灵力打造任务物品」→ 打开「灵力打造」自绘面板
   （打造按钮模板 lingli_craft_btn.png 实测 1.00，非面板帧 ≤0.42）；
3. 面板无光圈：6 列 × 4 行物品格、共 2 页（1/2、2/2）27 件，
   LINGLI_CRAFT_ITEMS 为逐格悬停读 tooltip 标题 + 点击读「单价」
   录入的清单（单价 = 所需灵力值）；点击物品后单价/数量/总额显示，
   单价 ≤ 当前灵力时游戏默认数量 1，否则数量 0（用户 2026-12-19
   确认）；左右箭头翻页；右下「灵力」字段 = 当前灵力值；
4. 点「打造」直接扣除灵力完成（用户 2026-12-19 确认，无二次确认框）。
   游戏只允许打造**当前 300环任务所需物品**：选中其它物品点「打造」
   会浮字「不是当前任务所需物品，无法打造！」（实测约 1.5s 后消失，
   _click_craft 识别该浮字快速失败）；当前角色灵力 2,441 不够本环
   「灵宝天威印」14,745（最便宜的内丹精华 1,920 又因非当前任务物品被
   拒），扣灵力成功分支按用户口径实现、待灵力充足时实机复核。

300环接入（用户 2026-12-19 规则「庭院优先，灵力兜底」）：庭院可打造
先走聚灵台；庭院不可打造或庭院失败、且周易清单内有该物品并当前灵力
足够时，才走本流程（见 sanbaihuan._courtyard_craft_guard）。
"""
import re
import time
from typing import NamedTuple

from ..core import app_utils
from ..core.app_utils import human_click, log, norm_text
from ..device import dialog_common
from ..device import items as item_catalog
from ..device import map as game_map
from ..device import map_nav
from ..device import silent_click
from ..device import task_info
from ..device import task_panel
from ..device import task_tracker
from ..device import world_target
from . import follow

TAG = "[灵力打造] "


class LingliItem(NamedTuple):
    """周易灵力打造面板的一项物品（2026-12-19 实机录入）。"""

    name: str
    cost: int      # 所需灵力值（面板「单价」；点击物品后显示）
    page: int      # 页码（1/2）
    row: int       # 行 1..4
    col: int       # 列 1..6
    note: str = ""  # tooltip 描述要点 / 任务文案匹配别名说明


# 2026-12-19 实机逐格悬停读 tooltip 标题（面板位置 6 列 × 4 行、2 页共
# 27 件；其余格为空）+ 点击读「单价」。任务 tooltip 均为「使用灵力(阴阳
# 解卦)凝结的<物品>，可以在江湖历练任务中交给需要的NPC」。
# 注意：面板「单价」会小幅波动（同一物品数分钟内实测变化：天外飞石
# 14,625→14,640、属性13灵犀角 53,111→53,167），下表 cost 只是 2026-12-19
# 录入快照；实际打造以点击物品后实读的「单价」为准（_select_item 实读
# 单价用于灵力足够判断与扣减核对，与快照不一致仅告警不阻断）。
LINGLI_CRAFT_ITEMS = (
    # ---- 第 1 页（6×4）----
    LingliItem("9-12级炼妖石", 2304, 1, 1, 1,
               "tooltip：属性9炼妖石（9-12属性炼妖石任务可用）"),
    LingliItem("不可培养配饰3", 2304, 1, 1, 2,
               "tooltip：三级不可培养配饰"),
    LingliItem("珍兽丹", 7690, 1, 1, 3),
    LingliItem("琼浆玉液", 13824, 1, 1, 4),
    LingliItem("千年寒铁", 6516, 1, 1, 5),
    LingliItem("属性13炼妖石", 28382, 1, 1, 6),
    LingliItem("天书残卷一", 6904, 1, 2, 1),
    LingliItem("天书残卷五", 6804, 1, 2, 2),
    LingliItem("天书残卷三", 6904, 1, 2, 3),
    LingliItem("天书残卷四", 6904, 1, 2, 4),
    LingliItem("内丹精华", 1920, 1, 2, 5),
    LingliItem("猕猴桃", 11953, 1, 2, 6),
    LingliItem("星梦石", 5381, 1, 3, 1),
    LingliItem("神之石", 4368, 1, 3, 2),
    LingliItem("一级孩子装备", 9216, 1, 3, 3),
    LingliItem("灵宝天威印", 14745, 1, 3, 4),
    LingliItem("天外飞石", 14625, 1, 3, 5),
    LingliItem("属性13忆梦符", 49584, 1, 3, 6),
    LingliItem("属性13云罗帐", 46819, 1, 4, 1),
    LingliItem("属性13灵犀角", 53111, 1, 4, 2),
    LingliItem("属性13武帝袍", 53224, 1, 4, 3),
    LingliItem("灵心要诀", 27643, 1, 4, 4),
    LingliItem("灵宝诸天印", 44144, 1, 4, 5),
    LingliItem("11级装备", 42968, 1, 4, 6),
    # ---- 第 2 页（3 件）----
    LingliItem("千年魂石", 57809, 2, 1, 1),
    LingliItem("金丹", 67930, 2, 1, 2),
    LingliItem("超级变身卡", 11959, 2, 1, 3),
)
LINGLI_ITEM_BY_NAME = {it.name: it for it in LINGLI_CRAFT_ITEMS}
LINGLI_PAGE_COUNT = 2

# ---- 周易 NPC（老君丹房）----
ZHOUI_MAP = "老君丹房"
ZHOUI_POS = (41, 32)            # 周易站位（用户 2026-12-19）
ZHOUI_NEAR_TOL = 10             # 丹房 41,32 ±10 格内找周易（用户规则）
ZHOUI_STAND_POS = (47, 32)      # 首选站位：周易东侧 6 格，自身不遮挡
ZHOUI_STAND_POINTS = ((47, 32), (50, 29), (44, 36), (44, 27))
# 多站位视角（均在 41,32 ±10 格内、中央丹炉台障碍 x53~79/y25~41 之外）：
# 周易常被其他玩家/称谓挡住（实测 [47,31] 模板 0.64 且 OCR 无周易），
# 换站位改变镜头后重找模板/OCR。
ZHOUI_STAND_DIST = 4.0          # 站位离周易过近（遮挡周易）时也重走站位
ZHOUI_VIEW_POLL = 2.5           # 近处当前站位先短查一次（遮挡再换站位）
ZHOUI_ICON = "lingli_zhouyi.png"   # 42×34 名字标签（实测 1.00，无周易帧 ≤0.47）
ZHOUI_THRESHOLD = 0.7              # 半遮挡帧实测 0.73 仍可命中
ZHOUI_CLICK_DY = -66               # 点角色本体：名字标签中心上方 66px
ZHOUI_FIND_TIMEOUT = 8.0
ZHOUI_OCR_BAND = (150, 120, 1250, 780)   # OCR 兜底找黄色「周易」
DIALOG_OPTION = "使用灵力打造任务物品"
DIALOG_LEAVE_OPTION = "待我去搜集万物之灵"   # 周易菜单离开选项（清理用）

# ---- 灵力打造面板（相对「打造」按钮中心 (689,616) 的实机偏移）----
PANEL_BTN_ICON = "lingli_craft_btn.png"   # 78×35「打造」按钮
PANEL_BTN_THRESHOLD = 0.9
PANEL_WAIT_TIMEOUT = 8.0
PANEL_POLL_INTERVAL = 0.4
SLOT_COL_DX = (-129, -78, -26, 26, 78, 129)   # 6 列格中心
SLOT_ROW_DY = (-323, -271, -219, -167)        # 4 行格中心
PAGE_ARROW_LEFT = (-31, -134)   # 左箭头（上一页）
PAGE_ARROW_RIGHT = (33, -134)   # 右箭头（下一页）
PAGE_BOX = (-49, -151, 51, -111)     # 页码「1/2」
COST_BOX = (-164, -111, -9, -76)     # 「单价」值（= 所需灵力）
TOTAL_BOX = (6, -111, 171, -76)      # 「总额」
QTY_BOX = (-141, -60, -64, -24)      # 「数量」值（1x OCR 读不出 0，走 2x）
LINGLI_BOX = (6, -61, 111, -24)      # 「灵力」当前灵力值
PLUS_OFFSET = (-59, -42)             # 数量「+」按钮
CLOSE_OFFSET = (156, -364)           # 右上角 X（Esc 关不掉本面板，实测）
SELECT_WAIT = 0.5
PAGE_WAIT = 0.5
HOVER_WAIT = 0.85
DIALOG_WAIT = 2.5
CRAFT_RESULT_TIMEOUT = 15.0
CRAFT_RESULT_POLL = 0.5
MAX_ZHOUYI_CLICKS = 3
# 灵力不足判定前的多帧复核：单帧 1x/2x/3x 交叉读数挡不住整帧同错
# （截帧瞬时抖动整帧数字同被截断成同一前缀——2027-01-01 实机报
# 「当前灵力 854，需要 46325」疑为 854xxx 掉尾截断）。再取新帧多档
# 放大重读并按前缀规则跨帧合并；数量=1（游戏判可打造）与 OCR 读数
# 矛盾时再加读一轮。该复核只在「初判灵力不足」时执行（罕见、且随后
# 大概率结束任务），多花 1~2s 值得。
LINGLI_RECHECK_ROUNDS = 2
LINGLI_RECHECK_WAIT = 0.3
_alt4_cleared = False   # 本模块是否已按过 Alt+4 清屏（切换态，收尾恢复）
# 点「打造」但选中物品不是当前 300环任务所需时游戏浮字（实测 ~1.5s 后
# 消失，2026-12-19 实机框 [539,432,774,451]）——游戏只允许打造当前任务
# 所需物品。检测到即快速失败，不等 15s 超时。
CRAFT_MSG_BOX = (-260, -230, 215, -140)   # 相对面板锚点（打造按钮中心）
NOT_TASK_ITEM_NEEDLE = "不是当前任务所需物品"

_NUM_RE = re.compile(r"\d[\d,]*")
_PAGE_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
_LEVEL_RANGE_RE = re.compile(
    r"(\d+)\s*级?\s*(?:[-~～至到—–或和及、,，]\s*(\d+)\s*级)?")


# ---- 任务文案/物品名 → 周易清单条目（纯函数，供 300环 复用）---- #

def _panel_name_norm(name):
    return norm_text(name or "").replace("的", "")


def _match_panel_name(text):
    """按面板物品名做子串匹配（去掉「的」；最长名优先）。"""
    norm = _panel_name_norm(text)
    if not norm:
        return None
    hits = []
    for it in LINGLI_CRAFT_ITEMS:
        name = _panel_name_norm(it.name)
        if name and name in norm:
            hits.append((len(name), it))
    if hits:
        return max(hits, key=lambda h: h[0])[1]
    return None


def find_item(text):
    """300环任务文案 / 物品名 → 周易灵力打造条目 LingliItem 或 None。

    覆盖实机文案形态：面板名（「灵宝天威印」）、带「的」的属性名
    （「属性13的忆梦符」→ 属性13忆梦符）、区间炼妖石（「9-12属性的
    炼妖石」→ 9-12级炼妖石）、天书卷号（「天书残卷一或二」→ 天书残
    卷一；面板无卷二）、三级不可培养配饰（→ 不可培养配饰3）、等级
    类别（「1级或2级宝宝装备」→ 一级孩子装备；「11~14级装备」→
    11级装备）、OCR 别名「天外石」→ 天外飞石、装备 OCR 抖动归一
    （「1-2级宝宝支备」→「1-2级宝宝装备」）。调用方即使传入未归一
    文本，等级类别也必须能映射到周易条目（否则庭院灵气不足时没有
    灵力兜底路线，2026-12-31 实机）。
    """
    raw = item_catalog.normalize_equip_ocr(
        item_catalog.normalize_accessory_ocr((text or "").strip()))
    if not raw:
        return None
    norm = _panel_name_norm(raw)
    best = _match_panel_name(raw)
    if best is None and "炼妖石" in norm:
        m = re.search(r"(\d+)\s*[-~～至到—–]\s*(\d+)", raw)
        if m and int(m.group(1)) <= 9 <= int(m.group(2)):
            best = LINGLI_ITEM_BY_NAME["9-12级炼妖石"]
    if best is None and ("不可培养配饰" in norm or "佩饰盒子" in norm):
        best = LINGLI_ITEM_BY_NAME["不可培养配饰3"]
    if best is None and "天书残卷" in norm:
        start = norm.find("天书残卷") + 4
        for ch in norm[start:]:
            it = LINGLI_ITEM_BY_NAME.get(f"天书残卷{ch}")
            if it is not None:
                best = it
                break
    if best is None and ("宝宝装备" in norm or "孩子装备" in norm):
        m = _LEVEL_RANGE_RE.search(raw)
        if m:
            lo = int(m.group(1))
            hi = int(m.group(2)) if m.group(2) else lo
            if lo <= 1 <= hi:
                best = LINGLI_ITEM_BY_NAME["一级孩子装备"]
    if best is None and "装备" in norm:
        m = _LEVEL_RANGE_RE.search(raw)
        if m:
            lo = int(m.group(1))
            hi = int(m.group(2)) if m.group(2) else lo
            if lo <= 11 <= hi:
                best = LINGLI_ITEM_BY_NAME["11级装备"]
    if best is None and "天外石" in norm:
        best = LINGLI_ITEM_BY_NAME["天外飞石"]
    return best


# ---- 面板读取辅助 ---- #

def _box_at(anchor, rel):
    """相对面板锚点（打造按钮中心）的偏移矩形 → 绝对 OCR 区域。"""
    return (int(anchor[0] + rel[0]), int(anchor[1] + rel[1]),
            int(anchor[0] + rel[2]), int(anchor[1] + rel[3]))


def _ocr_text(img, box, min_score=0.5):
    items, _ = game_map.ocr_regions(img, (box,))
    return "".join(t.strip() for t, _r, s in items if s >= min_score)


def _parse_int(text):
    m = _NUM_RE.search(text or "")
    if not m:
        return None
    try:
        return int(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _ocr_zoom_text(img, box, scale):
    """裁剪数值框放大 scale 倍后 OCR（小字数字 1x 偶发漏读/掉尾截断兜底）。"""
    try:
        l, t, r, b = box
        crop = img.crop((max(0, l), max(0, t),
                         min(img.size[0], r), min(img.size[1], b)))
        if crop.size[0] <= 0 or crop.size[1] <= 0:
            return ""
        big = crop.resize((crop.size[0] * scale, crop.size[1] * scale))
        return _ocr_text(big, (0, 0, big.size[0], big.size[1]))
    except Exception:  # noqa: BLE001 —— 放大识别失败按未读到处理
        return ""


def _pick_int(vals):
    """多档 OCR 整数读数合并：剔除掉尾截断（短读数是长读数前缀）后取众数。

    2026-12-30 实机（462352610）：灵力 964276 被 1x 读成「964」、单价
    14340 读成「14」——掉尾截断的短读数恰是真实值的前缀，连续误判「灵力
    不足」空转 28 分钟。短值是长值前缀时丢弃短值，其余取众数（并列取
    先出现者，1x 优先）。
    """
    ints = [v for v in vals if v is not None]
    if not ints:
        return None
    full = [v for v in ints
            if not any(len(str(o)) > len(str(v))
                       and str(o).startswith(str(v)) for o in ints)]
    pool = full or ints
    best, best_n = pool[0], 0
    for v in pool:
        n = pool.count(v)
        if n > best_n:
            best, best_n = v, n
    return best


def _read_int_box(img, box, cross_check=False):
    """读数值框 → (int | None, OCR 原文)。

    1x 读不到 → 3x 放大兜底（2026-12-23 实机）；cross_check=True 时另做
    2x/3x 放大交叉读数并按 _pick_int 合并（防 1x 掉尾截断）。
    """
    raw = _ocr_text(img, box)
    val = _parse_int(raw)
    if val is not None and not cross_check:
        return val, raw
    raws, vals = [raw], [val]
    for scale in ((3,) if val is None else (2, 3)):
        zr = _ocr_zoom_text(img, box, scale)
        zv = _parse_int(zr)
        if not cross_check and zv is not None:
            return zv, zr
        raws.append(zr)
        vals.append(zv)
    return _pick_int(vals), " | ".join(r for r in raws if r)


def _read_qty(img, anchor):
    """读「数量」值：1x OCR 读不出 0（实测），固定 2x 裁剪放大识别。"""
    return _parse_int(_ocr_zoom_text(img, _box_at(anchor, QTY_BOX), 2))


def _find_panel_anchor(img):
    """在帧上找灵力打造面板（打造按钮模板），返回 (score, (x, y))。"""
    if img is None:
        return 0.0, None
    score, pt = game_map.best_match_np(game_map.bgr_frame(img),
                                       PANEL_BTN_ICON)
    return score, (pt if score >= PANEL_BTN_THRESHOLD else None)


def _read_lingli(img, anchor, cross_check=False):
    """读「灵力」当前值 → (值 | None, OCR 原文)；见 _read_int_box。

    2026-12-23 实机：1x 小字数字偶发漏读 → 3x 放大兜底。2026-12-30
    实机：1x 读出「964」（实为 964276 掉尾）导致误判灵力不足 → 关键
    判定前传 cross_check=True 多档交叉读数。
    """
    return _read_int_box(img, _box_at(anchor, LINGLI_BOX), cross_check)


def read_panel_state(win, img=None, anchor=None, cross_check=False):
    """读面板状态：{anchor, page, pages, lingli, cost, qty, total}。

    面板不在场/按钮模板不命中返回 None。cost/total/qty 未选物品时
    为 None（或 0）。lingli_raw 为灵力字段 OCR 原文（诊断用）。
    cross_check=True 时「灵力」「单价」多档放大交叉读数（见 _read_int_box）。
    """
    if img is None:
        img = win.capture(force_activate=False)
    if img is None:
        return None
    if anchor is None:
        _score, anchor = _find_panel_anchor(img)
        if anchor is None:
            return None
    page_txt = _ocr_text(img, _box_at(anchor, PAGE_BOX))
    m = _PAGE_RE.search(page_txt.replace(" ", ""))
    page = int(m.group(1)) if m else None
    pages = int(m.group(2)) if m else None
    lingli, lingli_raw = _read_lingli(img, anchor, cross_check=cross_check)
    cost, _cost_raw = _read_int_box(
        img, _box_at(anchor, COST_BOX), cross_check=cross_check)
    total = _parse_int(_ocr_text(img, _box_at(anchor, TOTAL_BOX)))
    qty = _read_qty(img, anchor)
    return {"anchor": anchor, "page": page, "pages": pages,
            "lingli": lingli, "lingli_raw": lingli_raw,
            "cost": cost, "qty": qty, "total": total}


# ---- 周易定位与对话 ---- #

def _pos_in_zhouyi_near(pos):
    if pos is None:
        return False
    if str(pos[0]).strip() != ZHOUI_MAP:
        return False
    return (abs(pos[1] - ZHOUI_POS[0]) <= ZHOUI_NEAR_TOL
            and abs(pos[2] - ZHOUI_POS[1]) <= ZHOUI_NEAR_TOL)


def find_zhouyi(win, img=None):
    """在帧上找「周易」NPC，返回 (点击点, 说明) 或 (None, 说明)。

    优先名字模板（命中即返回；模板中心 = 名字标签中心，点角色本体在
    标签中心上方 ZHOUI_CLICK_DY 像素）；未命中再 OCR 世界区黄色文字
    「周易」兜底（同 world_target.yellow 判据）。
    """
    if img is None:
        img = win.capture(force_activate=False)
    if img is None:
        return None, "截帧失败"
    bgr = game_map.bgr_frame(img)
    score, pt = game_map.best_match_np(bgr, ZHOUI_ICON)
    if score >= ZHOUI_THRESHOLD:
        return ((int(pt[0]), int(pt[1]) + ZHOUI_CLICK_DY),
                f"模板 {score:.2f} @{pt}")
    items, _ = game_map.ocr_regions(img, (ZHOUI_OCR_BAND,))
    for txt, rect, s in sorted(items, key=lambda it: -it[2]):
        if s < 0.55 or "周易" not in (txt or "").replace(" ", ""):
            continue
        if not world_target.is_yellow_text(bgr, rect):
            continue
        cx = (rect[0] + rect[2]) // 2
        cy = (rect[1] + rect[3]) // 2
        return ((cx, cy + ZHOUI_CLICK_DY),
                f"OCR {s:.2f} @({cx},{cy})")
    return None, f"未找到周易（模板最高 {score:.2f}）"


def _wait_dialog_option(win, text, timeout=DIALOG_WAIT):
    """等周易对话框出现指定绿色选项。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        if img is not None:
            items, img_np = game_map.ocr_region(
                img, task_tracker.DIALOG_REGION)
            for txt, rect, s in items:
                if s >= 0.55 and text in (txt or "") \
                        and task_tracker.is_green_text(img_np, rect):
                    return True
        time.sleep(0.35)
    return False


def _wait_panel(win, timeout=PANEL_WAIT_TIMEOUT):
    """等灵力打造面板出现，返回锚点（打造按钮中心）或 None。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        score, anchor = _find_panel_anchor(img)
        if anchor is not None:
            log(f"{TAG}灵力打造面板已打开（打造按钮 {score:.2f} @{anchor}）",
                "SYS")
            return anchor
        time.sleep(PANEL_POLL_INTERVAL)
    return None


def _wait_stand(win, timeout=4.0):
    """世界点击前站定确认（地图坐标连续两次读数相同）。"""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        pos = game_map.read_map_position(win)
        if pos is not None and pos == last:
            return True
        last = pos
        time.sleep(0.4)
    return False


def _clear_names_alt4(win, tag):
    """Alt+4 完全清屏（隐藏玩家昵称/称谓，防遮挡周易模板/OCR）。

    用户 2026-12-19 规则：周易被其他玩家挡住时按 Alt+4 后重新查。
    Alt+4 是切换态——本模块只按一次，craft_item 收尾自动切回。
    """
    global _alt4_cleared
    if _alt4_cleared:
        return False
    _alt4_cleared = True
    log(f"{tag}周易被遮挡，按 Alt+4 清屏后重查", "SYS")
    app_utils.press_alt4_clear(win, prefix=tag)
    return True


def _restore_alt4(win, tag):
    """craft_item 收尾把 Alt+4 清屏切回原样（仅当本模块按过）。"""
    global _alt4_cleared
    if not _alt4_cleared:
        return
    _alt4_cleared = False
    try:
        log(f"{tag}恢复 Alt+4 清屏状态", "INFO")
        app_utils.press_alt4_clear(win, prefix=tag)
    except Exception:  # noqa: BLE001 —— 恢复失败不掩盖原始结果
        pass


def _poll_zhouyi(win, timeout):
    """在 timeout 内轮询找周易；返回 (点击点, 说明) 或 (None, 最后说明)。"""
    deadline = time.time() + timeout
    last = "未查找"
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        img = win.capture(force_activate=False)
        pt, desc = find_zhouyi(win, img=img)
        last = desc
        if pt is not None:
            return pt, desc
        time.sleep(0.5)
    return None, last


def _goto_zhouyi_view(win, tag):
    """到老君丹房 41,32 ±10 格内找周易；被玩家遮挡时 Alt+4 清屏/换站位。

    当前已在丹房且离周易 ≤10 格、站距 ≥4 格时先短查当前视角；找不到
    先按 Alt+4 清屏重查（隐藏玩家昵称/称谓，用户 2026-12-19 规则），
    仍找不到再经 map_nav.navigate_to_map_coordinate 换站位（首选
    (47,32)，均在 ±10 格内、中央丹炉台障碍之外）。返回 (点击点, 说明)
    或 (None, 原因)。
    """
    pos = game_map.read_map_position(win)
    near = _pos_in_zhouyi_near(pos)
    if near and pos is not None:
        dx = pos[1] - ZHOUI_POS[0]
        dy = pos[2] - ZHOUI_POS[1]
        if (dx * dx + dy * dy) ** 0.5 < ZHOUI_STAND_DIST:
            near = False  # 站太近会挡住周易
    if near:
        pt, desc = _poll_zhouyi(win, ZHOUI_VIEW_POLL)
        if pt is not None:
            return pt, desc
        if _clear_names_alt4(win, tag):
            pt, desc = _poll_zhouyi(win, ZHOUI_VIEW_POLL)
            if pt is not None:
                return pt, desc
        log(f"{tag}当前站位未找到周易（{desc}），换站位视角重试", "WARN")
    last = "未查找"
    for sx, sy in ZHOUI_STAND_POINTS:
        log(f"{tag}前往{ZHOUI_MAP}周易旁 ({sx},{sy})", "SYS")
        ok, info = map_nav.navigate_to_map_coordinate(
            win, ZHOUI_MAP, sx, sy,
            log_fn=lambda m: log(f"{tag}[地图] {m}", "INFO"))
        if not ok:
            last = f"导航到周易旁 ({sx},{sy}) 失败：{info}"
            log(f"{tag}{last}", "WARN")
            continue
        pt, desc = _poll_zhouyi(win, ZHOUI_FIND_TIMEOUT)
        if pt is not None:
            return pt, desc
        if _clear_names_alt4(win, tag):
            pt, desc = _poll_zhouyi(win, ZHOUI_FIND_TIMEOUT)
            if pt is not None:
                return pt, desc
        last = desc
        log(f"{tag}站位 ({sx},{sy}) 未找到周易（{desc}），换站位重试",
            "WARN")
    return None, f"未找到周易（{last}）"


def _open_panel(win, tag):
    """找周易 → 点击 → 对话框选「使用灵力打造任务物品」→ 等面板。

    返回 (锚点(打造按钮中心), 说明)；失败 (None, 原因)。先做在场预检：
    面板已开直接复用；周易对话框已开（面板/对话框会挡住周易模板）直接
    点选项。点击 NPC 可能被其他玩家/遮挡吞掉，未出现对话框选项时重试
    点击（最多 3 次）。
    """
    img = win.capture(force_activate=False)
    if img is not None:
        _score, anchor = _find_panel_anchor(img)
        if anchor is not None:
            log(f"{tag}灵力打造面板已在场，直接使用", "SYS")
            return anchor, "面板已在场"
    if _wait_dialog_option(win, DIALOG_OPTION, timeout=0.3):
        ok_c, info_c = dialog_common.click_dialog_green_option(
            win, DIALOG_OPTION, timeout=2.0, prefix=tag)
        if ok_c:
            anchor = _wait_panel(win)
            if anchor is not None:
                return anchor, "灵力打造面板已打开"
            return None, "已选「使用灵力打造任务物品」但面板未出现"
        return None, f"选项点击失败：{info_c}"
    last = ""
    for attempt in range(1, MAX_ZHOUYI_CLICKS + 1):
        pt, desc = _goto_zhouyi_view(win, tag)
        if pt is None:
            return None, desc
        if not _wait_stand(win):
            log(f"{tag}人物尚未站定，稍后重试点击周易", "WARN")
            time.sleep(0.5)
            continue
        human_click(win, pt[0], pt[1])
        log(f"{tag}已点击周易 @{pt}（{desc}，第 {attempt} 次）", "SYS")
        if _wait_dialog_option(win, DIALOG_OPTION):
            ok_c, info_c = dialog_common.click_dialog_green_option(
                win, DIALOG_OPTION, timeout=2.0, prefix=tag)
            if ok_c:
                anchor = _wait_panel(win)
                if anchor is not None:
                    return anchor, "灵力打造面板已打开"
                return None, "已选「使用灵力打造任务物品」但面板未出现"
            last = f"选项点击失败：{info_c}"
        else:
            last = "点击周易后未出现对话框选项"
        log(f"{tag}{last}，重试", "WARN")
        time.sleep(0.6)
    return None, last or "周易对话框未打开"


def _switch_page(win, anchor, target_page, tag):
    """翻页到 target_page（1-based）；返回 (ok, info)。"""
    state = read_panel_state(win, anchor=anchor)
    if state is None:
        return False, "面板状态读取失败"
    page = state.get("page")
    for _ in range(LINGLI_PAGE_COUNT + 1):
        if page == target_page:
            return True, f"已在第 {page} 页"
        if page is None:
            return False, "页码 OCR 读取失败"
        dx, dy = (PAGE_ARROW_RIGHT if target_page > page
                  else PAGE_ARROW_LEFT)
        human_click(win, anchor[0] + dx, anchor[1] + dy)
        time.sleep(PAGE_WAIT)
        state = read_panel_state(win, anchor=anchor)
        new_page = state.get("page") if state else None
        if new_page == page:
            time.sleep(PAGE_WAIT)
            state = read_panel_state(win, anchor=anchor)
            new_page = state.get("page") if state else None
        if new_page == page:
            return False, f"翻页失败（仍为第 {page} 页）"
        log(f"{tag}翻页：第 {page} 页 → 第 {new_page} 页", "SYS")
        page = new_page
    return (page == target_page), f"翻页后页码 {page}"


def _slot_point(anchor, entry):
    """条目在面板上的格子中心点（锚点 + 列/行偏移）。"""
    return (int(anchor[0] + SLOT_COL_DX[entry.col - 1]),
            int(anchor[1] + SLOT_ROW_DY[entry.row - 1]))


def _slot_tooltip_lines(win, slot_pt, row):
    """悬停物品格读 tooltip 文本行（用于条目名称复核）。

    OCR 框须覆盖完整 tooltip（标题 + 多行描述）：2026-12-24 实机天书
    残卷标题行 OCR 吞掉卷号「一」，卷号在第二行描述「残卷第一卷，…」
    里，旧框底边只到 y+45 把第二行裁掉，名称复核连续 6 次失败。
    """
    silent_click.send_silent_move(win, slot_pt[0], slot_pt[1])
    time.sleep(HOVER_WAIT)
    img = win.capture(force_activate=False)
    if img is None:
        return []
    x, y = slot_pt
    if row >= 4:
        # 面板底部行（y≈449）的 tooltip 向上翻转（实测标题 y≈306~333）：
        # 覆盖标题与下方全部描述行（底边约 y-60）
        box = (max(0, x - 220), max(0, y - 170),
               max(0, x - 5), max(0, y - 15))
    else:
        # 向下展开：标题 y+8 起、描述逐行向下（3 行描述底边约 y+80）
        box = (max(0, x - 220), max(0, y - 10),
               max(0, x - 5), min(img.size[1], y + 110))
    items, _ = game_map.ocr_regions(img, (box,))
    return [t.strip() for t, _r, s in items if s >= 0.5]


def _lines_match_name(lines, name):
    """悬停 tooltip 行是否含条目名：逐行命中，或整框拼接后命中。

    逐行先判（工具行/描述行各看各的，防跨行拼出无关词）；整框拼接兜底
    标题掉首字 + 描述拆行：2026-12-30 实机灵力打造「一级孩子装备」，
    OCR 把标题行读成「级孩子装备」（丢首字「一」），描述行又拆成
    「使用灵力(阴阳解卦)凝结的一级」/「孩子装备，可以在江湖历练任务」
    两行，逐行永远匹配不上（26/300 环卡 3.5 小时、连续失败 67 次）；
    拼接后「一级孩子装备」完整出现。
    """
    want = _panel_name_norm(name)
    if not want:
        return False
    parts = [_panel_name_norm(ln) for ln in lines or ()]
    if any(want in p for p in parts):
        return True
    return want in "".join(parts)


def _lines_match_entry(lines, name):
    """悬停 tooltip 行是否匹配清单条目名（含天书残卷卷号整框复核）。

    天书残卷标题行 OCR 偶发丢卷号（实测期望「天书残卷一」只读出
    「天书残卷」），同框描述行「残卷第一卷，可以…」仍带卷号
    （2026-12-23 实机；2026-12-24 实机再遇，同时把 OCR 框放大到
    覆盖完整多行描述，见 _slot_tooltip_lines）——按整框行 volume_any
    复核，逐行与拼接文本都查（描述行被 OCR 拆行时拼接仍可命中）。
    """
    if _lines_match_name(lines, name):
        return True
    req = task_info.volume_of(name)
    if req is None or not (name or "").startswith("天书残卷"):
        return False
    texts = [t for t in (lines or ()) if t]
    if any(task_info.volume_any(t) == req for t in texts):
        return True
    return task_info.volume_any("".join(texts)) == req


def _cost_plausible(cost, ref):
    """单价读数是否落在录入快照的合理波动区间（防 OCR 掉尾截断误读）。

    面板单价小幅波动（实测天外飞石 14625→14340~14640、天书残卷五
    6804→5840，约 ±15%）；按 0.5~2.0 倍宽容区间判：掉尾截断
    （14340→14）远低于下限，命中后走多档放大交叉重读。
    """
    if cost is None or not ref or ref <= 0:
        return True
    return ref * 0.5 <= cost <= ref * 2.0


def _recheck_lingli_insufficient(win, anchor, state, lingli, cost, tag=""):
    """「灵力不足」结论前的多帧复核：返回 (state, lingli, cost, qty, raws)。

    单帧内 1x/2x/3x 交叉读数（_read_int_box）防得住单档漏读/掉尾，但
    整帧同错（截帧瞬时抖动/重绘中数字全被截断成同一前缀）时 _pick_int
    无从纠错：短读数就是真实值前缀，pool 里没有更长值。这里再取新帧
    cross_check 重读多轮，全部读数合并按前缀规则取最长一致值（任一
    轮读出完整长值即纠正掉尾短值）。

    「数量」是游戏侧独立佐证（单价 > 灵力时游戏默认数量 0，否则 1，
    用户 2026-12-19 确认）：读到 1 而与 OCR 灵力不足矛盾时再加读一轮；
    仍矛盾只记 WARN 并把全部 OCR 原文交给调用方写入失败信息留痕。
    返回最新面板状态、合并后的灵力/单价、数量与全部 OCR 原文列表。
    """
    vals = [lingli]
    raws = [state.get("lingli_raw", "") if state else ""]
    qty = state.get("qty") if state else None

    def _take(st):
        nonlocal state, lingli, cost, qty
        if st is None:
            return
        state = st
        l2 = st.get("lingli")
        if l2 is not None:
            vals.append(l2)
            raws.append(st.get("lingli_raw", ""))
            merged = _pick_int(vals)
            if merged is not None:
                lingli = merged
        c2 = st.get("cost")
        if c2 is not None:
            cost = c2
        q2 = st.get("qty")
        if q2 is not None:
            qty = q2

    def _read_once():
        time.sleep(LINGLI_RECHECK_WAIT)
        _take(read_panel_state(win, anchor=anchor, cross_check=True))

    for _ in range(LINGLI_RECHECK_ROUNDS):
        _read_once()
        if lingli >= cost:
            break
    if lingli < cost and qty == 1:
        # 数量=1 是游戏侧「灵力够」信号：与 OCR 读数矛盾，再加读一轮
        _read_once()
    if lingli < cost and qty == 1:
        log(f"{tag}灵力不足判定与数量矛盾（灵力读数 {lingli} < 单价 "
            f"{cost}，但数量=1 表示游戏判可打造）；OCR 原文 "
            f"{' | '.join(dict.fromkeys(r for r in raws if r))}", "WARN")
    return state, lingli, cost, qty, raws


def _select_item(win, anchor, entry, tag):
    """翻页并点选目标物品 → 校验单价/悬停名/灵力/数量。

    返回 (state, info)：成功 state 含 live 单价/灵力/数量；失败 state None。
    """
    ok, info = _switch_page(win, anchor, entry.page, tag)
    if not ok:
        return None, info
    slot = _slot_point(anchor, entry)
    human_click(win, slot[0], slot[1])
    log(f"{tag}点击第 {entry.page} 页第 {entry.row} 行第 {entry.col} 列 "
        f"物品「{entry.name}」@{slot}", "SYS")
    time.sleep(SELECT_WAIT)
    state = read_panel_state(win, anchor=anchor)
    cost = state.get("cost") if state else None
    if cost is None:
        time.sleep(0.4)
        state = read_panel_state(win, anchor=anchor)
        cost = state.get("cost") if state else None
    if state is None or cost is None:
        return None, "未读到「单价」（物品未选中？）"
    if not _cost_plausible(cost, entry.cost):
        # 单价与录入快照差出数量级（如 14340 被读成 14）：1x 掉尾截断 →
        # 多档放大交叉重读（2026-12-30 实机）
        st_x = read_panel_state(win, anchor=anchor, cross_check=True)
        if st_x is not None:
            state = st_x
            cost = st_x.get("cost") or cost
    # 名称复核（悬停 tooltip）：防面板清单变动选错物品
    matched = False
    lines = []
    for _ in range(2):
        lines = _slot_tooltip_lines(win, slot, entry.row)
        if _lines_match_entry(lines, entry.name):
            matched = True
            break
        silent_click.send_silent_move(win, 8, 8)
        time.sleep(0.3)
    silent_click.send_silent_move(win, 8, 8)
    if not matched:
        return None, (f"选中物品名称复核失败（期望「{entry.name}」，"
                      f"tooltip {lines[:4]}）")
    time.sleep(0.2)
    state = read_panel_state(win, anchor=anchor, cross_check=True) or state
    cost = state.get("cost") or cost
    if cost != entry.cost:
        log(f"{tag}单价与录入清单不一致（实读 {cost}，录入 {entry.cost}），"
            f"按实读单价继续", "WARN")
    lingli = state.get("lingli")
    if lingli is None:
        # 新帧重读两次（面板刚渲染/截帧抖动），仍读不到返回 OCR 原文
        for _ in range(2):
            time.sleep(0.4)
            st2 = read_panel_state(win, anchor=anchor, cross_check=True)
            if st2 is not None:
                state = st2
                lingli = state.get("lingli")
                if lingli is not None:
                    break
    if lingli is None:
        return None, (f"未读到当前灵力值"
                      f"（OCR 原文 {state.get('lingli_raw', '')!r}）")
    if lingli < cost:
        # 灵力不足前复核：读数可能掉尾截断（2026-12-30 实机 964276 被
        # 读成 964 → 空转 28 分钟；2027-01-01 实机 854 疑同款）→ 新帧
        # 多档放大重读多轮 + 跨帧前缀合并 + 数量佐证（见函数说明）
        state, lingli, cost, _qty_r, raws = _recheck_lingli_insufficient(
            win, anchor, state, lingli, cost, tag)
        if lingli < cost:
            return None, (f"灵力不足：当前灵力 {lingli}，需要 {cost}"
                          f"（{entry.name}；OCR 原文 "
                          f"{' | '.join(dict.fromkeys(r for r in raws if r))}；"
                          f"数量 {state.get('qty')}）")
    qty = state.get("qty")
    if qty is None:
        time.sleep(0.3)
        state = read_panel_state(win, anchor=anchor) or state
        qty = state.get("qty")
    if qty != 1:
        # 单价 ≤ 灵力时游戏默认数量 1（用户 2026-12-19）；未自动置 1 时
        # 点一次「+」补到 1（不点「最大」，防一次消耗多份灵力）。
        human_click(win, anchor[0] + PLUS_OFFSET[0],
                    anchor[1] + PLUS_OFFSET[1])
        time.sleep(SELECT_WAIT)
        state = read_panel_state(win, anchor=anchor)
        if state is None:
            return None, "点「+」后面板状态读取失败"
        qty = state.get("qty")
        if qty != 1:
            return None, f"数量未设为 1（读到 {qty}）"
    return state, (f"已选中「{entry.name}」：单价 {cost}，数量 1，"
                   f"当前灵力 {lingli}")


def _click_craft(win, anchor, before_lingli, cost, tag):
    """点「打造」→ 直接扣灵力完成（用户 2026-12-19 确认无确认框）。

    轮询面板「灵力」值下降（≤ 打造前 - 单价）为成功信号；面板连续 3 次
    不在场（可能打造后自动关闭）按完成处理并告警留痕。若游戏浮字
    「不是当前任务所需物品，无法打造！」（只允许打造当前 300环任务
    所需物品，2026-12-19 实机）→ 立即失败返回，不等超时。
    """
    human_click(win, anchor[0], anchor[1])
    log(f"{tag}已点击「打造」（当前灵力 {before_lingli}，需 {cost}）", "SYS")
    deadline = time.time() + CRAFT_RESULT_TIMEOUT
    missing = 0
    while time.time() < deadline:
        app_utils.raise_if_aborted()
        time.sleep(CRAFT_RESULT_POLL)
        img = win.capture(force_activate=False)
        if img is not None:
            msg = _ocr_text(img, _box_at(anchor, CRAFT_MSG_BOX), 0.5)
            if NOT_TASK_ITEM_NEEDLE in msg:
                return False, ("游戏提示「不是当前任务所需物品，无法打造！」"
                               "（选中的物品不是本环任务所需）")
        state = read_panel_state(win, img=img, anchor=anchor)
        if state is None:
            missing += 1
            if missing >= 3:
                return True, (f"点击「打造」后面板关闭（按已完成处理，"
                              f"打造前灵力 {before_lingli}）")
            continue
        missing = 0
        now_lingli = state.get("lingli")
        if now_lingli is not None and now_lingli <= before_lingli - cost:
            spent = before_lingli - now_lingli
            if spent != cost and img is not None:
                # 扣减量与单价不一致：读数可能掉尾截断（如 949936 读成
                # 964，2026-12-30 实机）→ 多档放大交叉复核后再记日志
                fixed, _raw = _read_lingli(img, anchor, cross_check=True)
                if fixed is not None and fixed <= before_lingli:
                    now_lingli = fixed
                    spent = before_lingli - now_lingli
            return True, (f"灵力打造完成：灵力 {before_lingli} → "
                          f"{now_lingli}（消耗 {spent}）")
    return False, (f"点击「打造」后 {CRAFT_RESULT_TIMEOUT:.0f}s 内未检测到"
                   f"灵力扣除（打造前 {before_lingli}，需 {cost}）")


def close_panel(win, tag=TAG):
    """关闭灵力打造面板（点右上角 X；Esc 关不掉本面板，实测 2026-12-19）。"""
    for _ in range(2):
        img = win.capture(force_activate=False)
        _score, anchor = _find_panel_anchor(img)
        if anchor is None:
            return True
        human_click(win, anchor[0] + CLOSE_OFFSET[0],
                    anchor[1] + CLOSE_OFFSET[1])
        time.sleep(0.5)
    img = win.capture(force_activate=False)
    closed = _find_panel_anchor(img)[1] is None
    if closed:
        log(f"{tag}已关闭灵力打造面板", "INFO")
    return closed


def _close_residual_ui(win, tag=TAG):
    """失败收尾：关面板 + 周易对话框离开选项（防残留挡住后续点击）。"""
    closed = False
    img = win.capture(force_activate=False)
    if img is not None and _find_panel_anchor(img)[1] is not None:
        close_panel(win, tag)
        closed = True
    img = win.capture(force_activate=False)
    if img is not None:
        items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        for txt, rect, s in items:
            if s >= 0.55 and DIALOG_LEAVE_OPTION in (txt or "") \
                    and task_tracker.is_green_text(img_np, rect):
                ok, _info = dialog_common.click_dialog_green_option(
                    win, DIALOG_LEAVE_OPTION, timeout=1.5, prefix=tag)
                if ok:
                    closed = True
                break
    if closed:
        log(f"{tag}已关闭残留面板/对话框", "INFO")
    return closed


def craft_item(win, item_name="", item_text="", prefix=TAG):
    """完整灵力打造流程：老君丹房周易 → 灵力打造面板 → 选物 → 打造。

    item_name/item_text 用 find_item 解析为周易清单条目；不在清单返回
    (False, 原因) 且不动作。返回 (ok, info)。失败/异常收尾关闭残留面板
    与对话框（防挡住 300环 追踪链接点击）。全程暂停 follow 单轮耗时
    看门狗（与庭院打造同款，2026-12-06 用户规则）。
    """
    tag = prefix or TAG
    entry = find_item(item_name) or find_item(item_text)
    if entry is None:
        return False, f"「{item_name or item_text}」不在周易灵力打造清单"
    log(f"{tag}开始灵力打造「{entry.name}」（需灵力 {entry.cost}，"
        f"第 {entry.page} 页第 {entry.row} 行第 {entry.col} 列）", "SYS")
    success = False
    follow.pause_round_timer()
    try:
        # 残留任务栏（Alt+Q）会盖住屏幕中央：导航的门派牌匾模板、周易/
        # 选项/打造面板全部落空（2027-01-01 实机：300环环数刷新与对话
        # 撞车后任务栏未关，打造失败误判「无法提交物品」结束任务）
        task_panel.close_residual_panel(win, tag)
        anchor, info = _open_panel(win, tag)
        if anchor is None:
            return False, info
        state, sinfo = _select_item(win, anchor, entry, tag)
        if state is None:
            return False, sinfo
        log(f"{tag}{sinfo}", "SYS")
        live_cost = state.get("cost") or entry.cost
        before = state.get("lingli")
        ok, info = _click_craft(win, anchor, before, live_cost, tag)
        if not ok:
            return False, info
        success = True
        log(f"{tag}{info}", "SYS")
        return True, info
    finally:
        try:
            if success:
                close_panel(win, tag)
            else:
                _close_residual_ui(win, tag)
        except Exception:  # noqa: BLE001 —— 收尾不得掩盖原始失败
            pass
        _restore_alt4(win, tag)
        follow.resume_round_timer()

