# -*- coding: utf-8 -*-
"""背包物品采集入库：遍历游戏背包 → 悬停读提示框名称 + 48x48 图标 →
写入 src/device/item_bag.py 与 res/img/item_bag_*.png。

用法（仓库根，项目 venv 的 python）：

    python .claude/skills/bag-item-register/scripts/collect_bag_items.py \
        [--window 角色名] [--slot all|current|1|1-2|1,3] [--overwrite]
        [--include-equip] [--dry-run]

默认采集 1-5 全部储物格、不重复采集（已登记名称/图标跳过）；--overwrite
只覆盖自动录入条目（item_bag.py 的 bag_* key）的图标，手写条目不覆盖。
--include-equip 打开人物装备录入（默认跳过；用户 2026-12-02 要求）。
所有窗口操作走项目静默通道（不移动物理鼠标、不抢前台）；脚本有界、
不写 while True。
"""
import argparse
import ctypes
import hashlib
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _find_repo_root() -> Path:
    for p in Path(__file__).resolve().parents:
        if (p / "src" / "device" / "map.py").exists():
            return p
    raise SystemExit("未找到仓库根（向上找不到 src/device/map.py）")


REPO = _find_repo_root()
sys.path.insert(0, str(REPO))

from ascript.windows.system import R  # noqa: E402

# R 的资源根默认按 sys.argv[0] 目录解析（= skill 脚本目录）——必须改回仓库根
R._BASE_DIR = REPO

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from src.core import app_utils  # noqa: E402
from src.device import bag, game, item_bag, silent_click  # noqa: E402
from src.device import items as item_catalog  # noqa: E402
from src.device import map as game_map  # noqa: E402

app_utils.set_silent_mode(True)

# ---- 背包面板几何（2026-11-29 长相思实机 1378x831 标定）----
# 物品格/页签坐标一律相对 bag_box 模板中心换算（面板可拖动）。格子 51px
# 间距、图标裁 48x48（保留数量/角标，用户 2026-11-29 要求）；页签 35-36px
# 一档，共 5 个储物格（壹～伍）。物品格与空格底色几何运行时共用
# src/device/bag.py 的同一组常量（BAG_GRID_*，避免两处标定漂移）。
CELL_DX = bag.BAG_GRID_DX               # 6 列物品格中心相对 bag_box
CELL_DY = bag.BAG_GRID_DY               # 4 行物品格中心相对 bag_box
TAB_DX = 359                               # 页签列相对 bag_box
TAB_DY0 = 165                              # 第 1 个页签（壹）
TAB_PITCH = 35                             # 页签 35px 一档（同 bag.SLOT_OFFSETS）
GRID_COLS = len(CELL_DX)
GRID_ROWS = len(CELL_DY)
ICON_HALF = 24                             # 48x48 图标裁片
# 空格判定：格子底色与双选一面板同款 (32,28,0)；只跳确定是底色的格子
CELL_BG = bag.BAG_CELL_BG
CELL_HALF = bag.BAG_CELL_HALF
CELL_BG_DEV = bag.BAG_CELL_BG_DEV
CELL_OCCUPIED_RATIO = bag.BAG_CELL_OCCUPIED_RATIO
# 已登记图标跳过阈值（宁可多 hover，不误跳过目标）
CATALOG_SKIP_THRESHOLD = 0.9
CATALOG_CELL_TOLERANCE = 12
# 悬停/提示框节奏（实机标定：提示框 0.13s 内消失、0.85s 内渲染完成）
PARK_WAIT = 0.45
TOOLTIP_WAIT = 0.85
TOOLTIP_DIFF = 60
TOOLTIP_MIN_COMPONENT = 30
TOOLTIP_LINE_COV = 0.35        # 提示框行必须落在帧差像素上（防追踪文字混入）
TOOLTIP_LINE_COV_FALLBACK = 0.15
# 提示框是深色底：行框内像素亮度和的 25 分位必须低于此值。拥挤场景（主城
# 摆摊/玩家名字/浮动广告）帧差会把世界文字带进来，亮底（雪地/地面）文字
# 一律排除；深色底的静态面板文字再由帧差覆盖率排除（2026-11-29 实机）。
TOOLTIP_LINE_BG_MAX = 150
# 提示框相对悬停格的搜索范围：提示框在格子右侧（左侧翻转），宽度约 310，
# 纵向最多向上 ~330、向下 ~30（长提示框底部会低于光标）。
TOOLTIP_DX = 330
TOOLTIP_UP = 330
TOOLTIP_DOWN = 45
# 装备判定（用户 2026-11-29：背包第五格都是装备，采集没有意义）
# 人物装备提示框带【装备部位】/【品质】等字段；召唤兽（孩子）装备没有这些
# 字段，识别标志是描述行的「宝宝的…」/「宝宝读的书…」或「性别要求：男/
# 女/无」+「等级：N级」（2026-11-29 可乐可口实机：帽子/鞋子/扇子有性别
# 要求，乐器类「宝螺筝」没有性别要求、只有「宝宝的乐器…」；2026-12-31
# 用户指出「孟子」：书类宝宝装备描述是「宝宝读的书，四书之一，…等级：
# 1级」——没有「宝宝的」字样也没有性别要求，漏判成普通物品）。宝宝装备
# **要录入**（300环「找到N级宝宝装备」等级给与环需要），但要登记为
# items.py 手写条目 category="宝宝装备"、attr_value=等级——本工具不自动
# 写 items.py，只提示（裁片存预览目录供登记取用）。
CHAR_EQUIP_MARKS = ("装备部位", "品质】", "装备角色", "特技】")
BABY_EQUIP_MARKS = ("宝宝的", "宝宝读的书", "性别要求")
BABY_EQUIP_LEVEL_RE = re.compile(r"等级\s*[：:]\s*(\d+)\s*级")

AUTO_KEY_PREFIX = "bag_"
# 天书残卷各卷共用同一张书卷图标，卷号只体现在悬停提示名里（2026-12-04
# 用户决定）：不逐卷存模板——给与流程本来就走「通用天书模板定位候选格 +
# 悬停读卷号」；逐卷背包格模板会因数量角标差异（0.77-0.99）和图标近乎
# 相同而互相误命中，把别的卷当已登记跳过。采集时直接跳过。
TIANSHU_VOLUME_RE = re.compile(
    r"^天书残卷(?:第)?[一二三四五六七八九十0-9]+(?:卷)?$")
PREVIEW_DIR = Path(tempfile.gettempdir()) / "bag-item-register" / "preview"


def _img_bgr(img):
    return cv2.cvtColor(np.asarray(img)[:, :, :3], cv2.COLOR_RGB2BGR)


def _capture(win):
    return win.capture(force_activate=False)


def _park(win, park):
    silent_click.send_silent_move(win, park[0], park[1])
    time.sleep(PARK_WAIT)


def _click(win, x, y):
    silent_click.send_silent_move(win, x, y)
    time.sleep(0.15)
    silent_click.send_silent_click(win, x, y)


def _role_name(title):
    """窗口标题 → 角色名（… - 「角色」（ID：xxx））。"""
    import re
    m = re.search(r"「([^」]+)」", title or "")
    return m.group(1) if m else (title or "")[:12]


def _win_state(win):
    u = ctypes.windll.user32
    hwnd = int(getattr(win, "hwnd", 0) or 0)
    return {"minimized": bool(u.IsIconic(hwnd)),
            "visible": bool(u.IsWindowVisible(hwnd))}


def _select_window(name_part):
    wins = game.list_main_windows()
    if not wins:
        raise SystemExit("找不到游戏主窗口（未启动/未登录？）")
    if name_part:
        hits = [w for w in wins if name_part in (w.title or "")]
        if len(hits) == 1:
            return hits[0]
        titles = "\n  ".join(w.title for w in wins)
        if not hits:
            raise SystemExit(f"没有标题包含「{name_part}」的窗口。现有窗口：\n  {titles}")
        raise SystemExit(f"标题包含「{name_part}」的窗口不止一个，请写更精确的角色名：\n"
                         + "\n  ".join(w.title for w in hits))
    win = game.find_main_window()
    if win is None:
        raise SystemExit("项目未绑定窗口，请用 --window 指定角色名")
    return win


def _parse_slots(arg):
    """--slot → [1..5] 或 ["current"]。

    all=1-5（默认）；current=当前显示的储物格（不翻页）；first=第 1 格；
    first2=前两格；数字/区间/逗号组合（1、1-2、1,3）。
    """
    arg = (arg or "all").strip().lower()
    if arg == "all":
        return [1, 2, 3, 4, 5]
    if arg == "current":
        return ["current"]
    alias = {"first": "1", "first2": "1-2", "first-2": "1-2",
             "firsttwo": "1-2", "all5": "all"}
    arg = alias.get(arg, arg)
    if arg == "all":
        return [1, 2, 3, 4, 5]
    pages = set()
    for part in arg.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                a, b = int(a), int(b)
                if not (1 <= a <= b <= 5):
                    raise ValueError
                pages.update(range(a, b + 1))
            else:
                p = int(part)
                if not (1 <= p <= 5):
                    raise ValueError
                pages.add(p)
        except ValueError:
            raise SystemExit(f"--slot 参数无法识别：{arg!r}（支持 all/current/1/1-2/1,3，仅 1-5）")
    if not pages:
        raise SystemExit(f"--slot 参数为空：{arg!r}")
    return sorted(pages)


def _ensure_bag_open(win):
    if bag.is_bag_open(win):
        return True, "背包已打开"
    img = _capture(win)
    if img is not None and game_map.match_frame_np(
            _img_bgr(img), bag.GIVE_TITLE_ICON) is not None:
        return False, "给与面板在场，请先关闭给与面板再采集"
    for attempt in (1, 2):
        ok, info = bag.find_and_click_bag(win)
        if not ok:
            return False, f"未找到背包按钮：{info}"
        deadline = time.time() + 6.0
        while time.time() < deadline:
            if bag.is_bag_open(win):
                return True, f"第 {attempt} 次点击背包按钮后打开"
            time.sleep(0.4)
    return False, "自动打开背包失败，请先手动打开背包再运行"


def _anchor(win):
    pt = bag.find_bag_box(win)
    if pt is None:
        raise SystemExit("未找到背包面板锚点 bag_box（面板被遮挡/拖动出界？），"
                         "请把背包面板拖到空白处再运行")
    return pt


def _cells(anchor):
    ax, ay = anchor
    return [((ax + CELL_DX[c], ay + CELL_DY[r]), (r, c))
            for r in range(GRID_ROWS) for c in range(GRID_COLS)]


def _tab_point(anchor, page):
    ax, ay = anchor
    return (ax + TAB_DX, ay + TAB_DY0 + TAB_PITCH * (page - 1))


def _park_point(anchor, size):
    """停车点：面板右上方世界空白区（相对锚点，面板拖动后仍在面板外）。"""
    ax, ay = anchor
    w, h = size
    return (min(w - 12, max(20, ax + 520)),
            min(h - 12, max(40, ay - 300)))


def _occupied(anchor, frame):
    arr = np.asarray(frame)[:, :, :3].astype(np.int16)
    bg = np.array(CELL_BG, dtype=np.int16)
    out = []
    for pt, (r, c) in _cells(anchor):
        cx, cy = pt
        cell = arr[cy - CELL_HALF:cy + CELL_HALF, cx - CELL_HALF:cx + CELL_HALF]
        if cell.size == 0:
            continue
        dev = np.abs(cell - bg).sum(axis=2) > CELL_BG_DEV
        if float(dev.mean()) >= CELL_OCCUPIED_RATIO:
            out.append((pt, (r, c)))
    return out


def _grid_region(anchor, size):
    ax, ay = anchor
    w, h = size
    return (max(0, ax + CELL_DX[0] - 34), max(0, ay + CELL_DY[0] - 34),
            min(w, ax + CELL_DX[-1] + 34), min(h, ay + CELL_DY[-1] + 34))


def _cover_cells(anchor, frame, include_auto):
    """物品目录图标命中格（已采集跳过）：返回 {(r,c)}。

    include_auto=False 时只用**手写条目**做跳过（覆盖采集模式：自动条目
    需要重新悬停刷新，不能被自己的旧模板跳过）。
    """
    bgr = _img_bgr(frame)
    region = _grid_region(anchor, frame.size)
    hits = []
    for entry in item_catalog.ITEMS.values():
        if not include_auto and entry.key.startswith(AUTO_KEY_PREFIX):
            continue
        # 宝宝装备图标同族高度相似（木筝 vs 宝螺筝 0.933，2026-11-29 实机
        # 漏采教训）：模板命中不能当作「已登记」跳过证据，否则同族的新宝宝
        # 装备会被误当成已登记格跳过、永远不会被悬停采集。宁可多 hover 几格。
        if entry.category == "宝宝装备":
            continue
        for _s, x, y in game_map.match_frame_all(
                bgr, entry.icon, threshold=CATALOG_SKIP_THRESHOLD,
                region=region,
                crop=item_catalog.icon_match_crop(entry.icon)):
            hits.append((int(x), int(y)))
    out = set()
    for pt, rc in _cells(anchor):
        if any(abs(pt[0] - x) <= CATALOG_CELL_TOLERANCE
               and abs(pt[1] - y) <= CATALOG_CELL_TOLERANCE for x, y in hits):
            out.add(rc)
    return out


def _tooltip_name(base, hov, cx, cy):
    """悬停帧差 → 提示框名称 + 提示框全部行文本。

    名称 = 同时满足「落在帧差像素上（覆盖率达标）」+「底色是提示框深色底」+
    「非竖排分类标签」的最上方行。深色底过滤用于拥挤场景：摆摊/玩家名字/
    浮动广告的帧差文字在亮底上，一律排除（2026-11-29 实机）。
    返回 (name, texts, box)；无提示框返回 (None, [], None)。
    """
    b = np.asarray(base)[:, :, :3].astype(np.int16)
    h = np.asarray(hov)[:, :, :3].astype(np.int16)
    w_img, h_img = hov.size
    bounds = (max(0, cx - TOOLTIP_DX), max(0, cy - TOOLTIP_UP),
              min(w_img, cx + TOOLTIP_DX), min(h_img, cy + TOOLTIP_DOWN))
    diff = np.abs(h - b).sum(axis=2)
    dmask = (diff > TOOLTIP_DIFF).astype(np.uint8)
    x0b, y0b, x1b, y1b = bounds
    mask = np.zeros_like(dmask)
    mask[y0b:y1b, x0b:x1b] = dmask[y0b:y1b, x0b:x1b]
    n, _labels, stats, _c = cv2.connectedComponentsWithStats(mask, 8)
    boxes = []
    for k in range(1, n):
        x, y, w, hh, area = (int(v) for v in stats[k])
        if area < TOOLTIP_MIN_COMPONENT:
            continue
        # 悬停格自身高亮（边框/底色变化）不算提示框
        if x >= cx - 34 and y >= cy - 34 and x + w <= cx + 34 and y + hh <= cy + 34:
            continue
        boxes.append((x, y, w, hh))
    if not boxes:
        return None, [], None
    l = min(b0[0] for b0 in boxes)
    t = min(b0[1] for b0 in boxes)
    r = max(b0[0] + b0[2] for b0 in boxes)
    bb = max(b0[1] + b0[3] for b0 in boxes)
    m = 3
    box = (max(0, l - m), max(0, t - m),
           min(w_img, r + m), min(h_img, bb + m))
    items, _ = game_map.ocr_region(hov, box)
    texts = [t2 for t2, _rr, s in items if s >= 0.5 and t2]
    strong, weak = [], []
    for t2, rr, s in items:
        if s < 0.5 or not t2:
            continue
        x0, y0, x1, y1 = (int(v) for v in rr)
        w, hh = x1 - x0, y1 - y0
        if hh > w * 1.3 and w < 40:
            continue  # 竖排分类标签（道具/药品/护身符…）
        if y0 > cy + 10:
            continue  # 提示框底边以下
        roi = dmask[max(0, y0 - 1):y1 + 1, max(0, x0 - 1):x1 + 1]
        cov = float(roi.mean()) if roi.size else 0.0
        pix = h[max(0, y0 - 1):y1 + 1, max(0, x0 - 1):x1 + 1].reshape(-1, 3)
        bg = float(np.percentile(pix.sum(axis=1), 25)) if pix.size else 999.0
        if bg >= TOOLTIP_LINE_BG_MAX:
            continue  # 亮底行：世界文字/摆摊广告
        rec = (y0, x0, t2)
        if cov >= TOOLTIP_LINE_COV:
            strong.append(rec)
        elif cov >= TOOLTIP_LINE_COV_FALLBACK:
            weak.append(rec)
    pool = strong or weak
    if not pool:
        return None, texts, box
    top = min(pool, key=lambda rec: (rec[0], rec[1]))
    return top[2].strip(" 　，,。；;：:！!、"), texts, box


def _crop_icon(frame, pt):
    cx, cy = pt
    return frame.crop((cx - ICON_HALF, cy - ICON_HALF,
                       cx + ICON_HALF, cy + ICON_HALF))


def _related_registered(name):
    """名称相近的已登记条目（只提示，不自动合并）。

    先按 find_by_name 做子串命中（天外石→天外飞石这类），再补等长 1 字差
    的 OCR 变体（摄/慑、配/佩）。只提示：真正的重复由「图标命中跳过」拦截，
    1 字差也可能是不同物品，不能自动合并。
    """
    hit = item_catalog.find_by_name(name)
    if hit is not None:
        return hit
    if len(name) >= 3:
        for entry in item_catalog.ITEMS.values():
            names = [entry.name] + [a for a in entry.aliases if a]
            for n in names:
                if len(n) == len(name) and \
                        sum(a != b for a, b in zip(n, name)) <= 1:
                    return entry
    return None


def _bag_category(texts):
    """提示框文本 → 自动可判定的物品类别（目前只有「炼妖石」），无则空串。

    炼妖石类物品（五溪散/百里香/雪蟾蜍等药草与忆梦符等石类）的提示框
    描述行是「…是用来炼妖的神奇物品」+「抗X +N.0%」——它们是 300环
    「属性N的炼妖石」类别型给与的候选，必须带 category 登记，否则
    候选池没有它们的模板、模板排除还会把它们的格子当非目标跳过悬停
    （2026-12-05 实机：五溪散 +13 未被背包预检发现，白跑庭院）。
    OCR 可能把「炼妖」拆到相邻两行（「，是用来炼」+「妖的神奇物品。」），
    按拼接文本判定。
    """
    joined = "".join(t or "" for t in texts or ())
    return "炼妖石" if "炼妖" in joined else ""


def _baby_equip_level(texts):
    """提示框文本 → 宝宝装备等级；非宝宝装备 None，宝宝装备但等级未读 0。

    带人物装备字段（【装备部位】等）的一律按人物装备处理（可能存在
    性别要求行）；宝宝装备认「宝宝的…」描述或「性别要求」+「等级：N级」。
    """
    texts = texts or []
    if any(m in t for t in texts for m in CHAR_EQUIP_MARKS):
        return None
    if not any(m in t for t in texts for m in BABY_EQUIP_MARKS):
        return None
    for t in texts:
        m = BABY_EQUIP_LEVEL_RE.search(t)
        if m:
            return int(m.group(1))
    return 0


def _register(records, role, overwrite, dry_run, include_equip=False):
    """records → 合并/写盘。返回统计 dict。

    include_equip：人物装备也录入（用户 2026-12-02）。默认按 2026-11-29
    规则跳过人物装备；开启后按普通物品登记（自动条目），并在 note 标注
    「人物装备」，提示框裁片存预览目录供人工核对规范名。
    """
    existing = {}
    for _entry in item_bag.BAG_ITEMS:
        _key, _name, _icon, _note = _entry[:4]
        existing[_name] = (_key, _icon, _note,
                           _entry[4] if len(_entry) > 4 else "")
    hand_names = set()
    for key, entry in item_catalog.ITEMS.items():
        if key.startswith(AUTO_KEY_PREFIX):
            continue
        hand_names.add(entry.name)
        hand_names.update(a for a in entry.aliases if a)

    if dry_run:
        PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        for p in PREVIEW_DIR.glob("*.png"):
            p.unlink()

    merged = dict(existing)
    stats = {"new": 0, "overwrite": 0, "skip": 0, "equip": 0,
             "baby": 0, "tianshu": 0, "dup": 0, "fail": 0,
             "overwrite_skip": 0}
    seen = set()
    self_checks = []
    date = time.strftime("%Y-%m-%d")
    for rec in records:
        name = rec.get("name")
        if not name:
            stats["fail"] += 1
            print(f"[FAIL] {rec['page']} 第{rec['cell'][0] + 1}行"
                  f"第{rec['cell'][1] + 1}列 未读到名称（{rec.get('box')}）")
            continue
        if name in seen:
            stats["dup"] += 1
            print(f"[SKIP-DUP] {name}（本次重复，保留首件）")
            continue
        seen.add(name)
        if TIANSHU_VOLUME_RE.match(name):
            stats["tianshu"] += 1
            print(f"[SKIP] {name}（天书各卷共用图标，走通用模板+悬停读名，"
                  f"不逐卷登记）")
            continue
        texts = rec.get("texts", [])
        char_equip = any(mark in t for t in texts
                         for mark in CHAR_EQUIP_MARKS)
        # 人物装备登记 category='人物装备'（2026-12-31）：300环「11~14级
        # 装备」背包扫描靠类别判定哪些已登记模板仍可能是目标（人物装备
        # 保留悬停复核等级，其它已登记物品模板直接排除跳过）。
        bag_category = "人物装备" if char_equip else _bag_category(texts)
        if char_equip:
            stats["equip"] += 1
            if not include_equip:
                print(f"[SKIP-EQUIP] {name}（{rec['page']} 第{rec['cell'][0] + 1}行"
                      f"第{rec['cell'][1] + 1}列，人物装备不采集）")
                continue
            print(f"[EQUIP] {name}（{rec['page']} 第{rec['cell'][0] + 1}行"
                  f"第{rec['cell'][1] + 1}列，人物装备录入）")
            # 提示框裁片供人工核对规范名（OCR 可能读错同形字）
            if rec.get("box") and rec.get("hover_img") is not None:
                PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
                rec["hover_img"].crop(rec["box"]).save(
                    PREVIEW_DIR / f"equip_tip_{name}_{rec['page']}.png")
        note_extra = "，人物装备" if char_equip else ""
        baby_level = _baby_equip_level(texts)
        if baby_level is not None:
            if name in hand_names:
                stats["skip"] += 1
                print(f"[SKIP] {name}（已登记的宝宝装备）")
                continue
            stats["baby"] += 1
            PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
            target = PREVIEW_DIR / f"baby_{name}_{rec['page']}.png"
            rec["icon_img"].save(target)
            lvl = f"{baby_level}级" if baby_level else "等级未读到"
            print(f"[BABY-EQUIP] {name}（{rec['page']} 第{rec['cell'][0] + 1}行"
                  f"第{rec['cell'][1] + 1}列，{lvl}）→ 宝宝装备需手工登记 "
                  f"items.py：category=\"宝宝装备\", attr_value="
                  f"{baby_level or '?'}；裁片 {target}")
            continue
        if name in existing:
            if not overwrite:
                stats["skip"] += 1
                print(f"[SKIP] {name}（已采集）")
                continue
            key, icon, _old_note, old_category = existing[name]
            note = (f"{role}背包 {rec['page']} 第{rec['cell'][0] + 1}行"
                    f"第{rec['cell'][1] + 1}列（{date} 覆盖采集{note_extra}）")
            target = PREVIEW_DIR / f"overwrite_{name}_{rec['page']}.png" \
                if dry_run else REPO / "res" / "img" / icon
            if dry_run:
                PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
            rec["icon_img"].save(target)
            # 本次提示框没读到描述行时保留旧类别，不因一次 OCR 缺行丢类别
            merged[name] = (key, icon, note, bag_category or old_category)
            stats["overwrite"] += 1
            print(f"[OVERWRITE] {name} → {icon}"
                  + (f"（{bag_category}）" if bag_category else ""))
            self_checks.append((target, rec))
            continue
        if name in hand_names:
            stats["overwrite_skip"] += 1
            print(f"[SKIP] {name}（手写条目，不覆盖）")
            continue
        related = _related_registered(name)
        h = hashlib.md5(name.encode("utf-8")).hexdigest()[:8]
        key = AUTO_KEY_PREFIX + h
        icon = f"item_bag_{h}.png"
        note = (f"{role}背包 {rec['page']} 第{rec['cell'][0] + 1}行"
                f"第{rec['cell'][1] + 1}列（{date} 采集{note_extra}）")
        target = PREVIEW_DIR / f"new_{name}_{rec['page']}.png" \
            if dry_run else REPO / "res" / "img" / icon
        if dry_run:
            PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        rec["icon_img"].save(target)
        merged[name] = (key, icon, note, bag_category)
        stats["new"] += 1
        print(f"[NEW] {name} → {icon}"
              + (f"（{bag_category}）" if bag_category else ""))
        if related is not None:
            print(f"      注意：与已登记「{related.name}」名称相近，"
                  f"如为同一物品请手工合并")
        self_checks.append((target, rec))

    if not dry_run and (stats["new"] or stats["overwrite"]):
        entries = sorted(merged.items(), key=lambda kv: kv[0])
        _write_item_bag(entries)
        print(f"\n[文件] 已更新 src/device/item_bag.py（{len(entries)} 条）")
    if dry_run:
        print(f"\n[预演] 裁片目录：{PREVIEW_DIR}（不写仓库）")

    # 落盘后自检：新/覆盖模板在采集帧对应格上自匹配必须 ≥0.9
    if self_checks and not dry_run:
        bad = []
        for path, rec in self_checks:
            score = _match_icon_on_frame(str(path), rec["frame_bgr"],
                                         rec["center"])
            if score < 0.9:
                bad.append((rec.get("name"), round(score, 3)))
        if bad:
            print(f"[自检] {len(bad)} 个模板自匹配 <0.9：{bad}")
        else:
            print(f"[自检] {len(self_checks)} 个新/覆盖模板自匹配全部 ≥0.9")
    return stats


def _match_icon_on_frame(icon_path, frame_bgr, center):
    """模板文件 vs 采集帧格子区域的自匹配分数（绕过模板缓存）。"""
    tpl = cv2.imread(icon_path, cv2.IMREAD_COLOR)
    if tpl is None:
        return 0.0
    cx, cy = center
    half = ICON_HALF + 4
    h, w = frame_bgr.shape[:2]
    region = frame_bgr[max(0, cy - half):min(h, cy + half),
                       max(0, cx - half):min(w, cx + half)]
    if region.shape[0] < tpl.shape[0] or region.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
    return float(res.max())


def _write_item_bag(entries):
    header = '''# -*- coding: utf-8 -*-
"""背包物品自动录入表（bag-item-register skill 生成，按物品名排序）。

给与面板全格悬停前，先用这些已登记图标做模板排除：格子里的物品已经
能认出且明确不是本次要交的物品时，不再逐格悬停读提示名（用户 2026-11-29
提出，逐格 hover 慢且易误读）。模板为 48x48 物品格截图，按用户要求保留
数量角标与属性角标；人物装备默认不录入（提示框含【装备部位】等），
--include-equip 可按需录入（用户 2026-12-02）。
格式：(key, name, icon, note[, category])；items.py 启动时合并进 ITEMS。
'炼妖石' 类别按提示框描述行「…是用来炼妖的神奇物品」自动判定——类别型
给与（「属性N的炼妖石」）靠它进入候选池，漏登记会漏读达标物品。
"""'''
    lines = [header, "", "BAG_ITEMS = ("]
    for name, (key, icon, note, category) in entries:
        tail = f", {category!r}" if category else ""
        lines.append(f"    ({key!r}, {name!r}, {icon!r}, {note!r}{tail}),")
    lines.append(")")
    (REPO / "src" / "device" / "item_bag.py").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")


def main(argv):
    ap = argparse.ArgumentParser(
        description="采集游戏背包物品（名称 + 48x48 图标）录入物品目录")
    ap.add_argument("--window", default="",
                    help="目标窗口标题片段（如角色名）；默认用项目绑定窗口")
    ap.add_argument("--slot", default="all",
                    help="all/current/1/1-2/1,3（默认 all）")
    ap.add_argument("--overwrite", action="store_true",
                    help="覆盖采集已登记的自动条目（刷新数量角标）")
    ap.add_argument("--include-equip", action="store_true",
                    help="人物装备也录入（默认跳过；用户 2026-12-02）")
    ap.add_argument("--dry-run", action="store_true",
                    help="只采集出清单，不写仓库")
    ap.add_argument("--anywhere", action="store_true",
                    help="跳过庭院校验（默认要求人在庭院，避免世界文字干扰）")
    args = ap.parse_args(argv[1:])

    slots = _parse_slots(args.slot)
    win = _select_window(args.window.strip())
    st = _win_state(win)
    if st["minimized"]:
        raise SystemExit("游戏窗口已最小化，请先恢复窗口（本工具不用桌面级操作）")
    print(f"[采集] 窗口：{win.title}")
    role = _role_name(win.title)
    print(f"[采集] 角色：{role}  储物格：{args.slot}"
          f"{'（覆盖采集）' if args.overwrite else ''}")

    # 庭院校验（用户 2026-11-29）：庭院是私有场景、没有其他玩家/摆摊文字，
    # 提示框 OCR 不会被世界文字干扰。默认要求 HUD 地名含「庭院」；
    # --anywhere 可跳过（拥挤场景靠深色底过滤兜底，但稳定性差一些）。
    frame0 = _capture(win)
    if frame0 is None:
        raise SystemExit("截图失败（窗口被遮挡/未渲染？）")
    pos = game_map.read_map_position(win, img=frame0)
    if pos is None:
        if not args.anywhere:
            raise SystemExit(
                "无法读取当前地图位置，无法确认人在庭院。请回到庭院后重试"
                "（长安管家 →「送我回自己的庭院」），或加 --anywhere 跳过校验")
        print("[采集] 地图位置读取失败，--anywhere 放行")
    else:
        print(f"[采集] 当前位置：{pos[0]} [{pos[1]},{pos[2]}]")
        if not args.anywhere and "庭院" not in pos[0]:
            raise SystemExit(
                f"当前地图「{pos[0]}」不是庭院：背包采集默认要求回到庭院"
                "（长安管家 →「送我回自己的庭院」），庭院没有其他玩家/摆摊文字，"
                "提示框 OCR 更稳。确需在当前场景采集请加 --anywhere")

    ok, info = _ensure_bag_open(win)
    if not ok:
        raise SystemExit(info)
    print(f"[采集] {info}")

    anchor = _anchor(win)
    size = frame0.size
    park = _park_point(anchor, size)
    # 面板/格子必须在窗口内，否则放弃（面板拖出界时坐标不可用）
    need_x = anchor[0] + CELL_DX[-1] + ICON_HALF
    need_y = anchor[1] + CELL_DY[-1] + ICON_HALF
    if need_x >= size[0] or need_y >= size[1]:
        raise SystemExit(f"背包面板超出窗口范围（锚点 {anchor} / 窗口 {size}），"
                         "请把面板拖回窗口内再运行")
    print(f"[采集] 面板锚点 {anchor}，停车点 {park}")

    records = []
    per_page = {}
    for slot in slots:
        if slot == "current":
            label = "当前格"
        else:
            label = f"p{slot}"
            _park(win, park)
            _click(win, *_tab_point(anchor, slot))
            time.sleep(0.55)
        _park(win, park)
        base = _capture(win)
        if base is None:
            print(f"[采集] {label}: 截图失败，跳过")
            continue
        # 面板位置校验：页签切换/拖动后锚点必须仍在原处
        bgr = _img_bgr(base)
        score, pt = game_map.best_match_np(bgr, bag.BAG_BOX_ICON)
        if score < 0.8 or abs(pt[0] - anchor[0]) > 8 or abs(pt[1] - anchor[1]) > 8:
            raise SystemExit(f"{label}: 背包面板锚点丢失/移动（score={score:.2f} "
                             f"at {pt}），请把面板拖回稳定位置再运行")
        occupied = _occupied(anchor, base)
        # 不覆盖：目录全部图标都可跳过；覆盖：只跳手写条目（自动条目要重采）
        covered = _cover_cells(anchor, base, include_auto=not args.overwrite)
        scans = [(pt, rc) for pt, rc in occupied if rc not in covered]
        print(f"[采集] {label}: {len(occupied)} 格有物品，"
              f"跳过 {len(covered)} 格已登记，悬停 {len(scans)} 格")
        per_page[label] = {"occupied": len(occupied),
                           "covered": len(covered), "scanned": len(scans)}
        for pt, (r, c) in scans:
            _park(win, park)
            cell_base = _capture(win)
            if cell_base is None:
                continue
            silent_click.send_silent_move(win, pt[0], pt[1])
            time.sleep(TOOLTIP_WAIT)
            hov = _capture(win)
            if hov is None:
                continue
            name, texts, box = _tooltip_name(cell_base, hov, pt[0], pt[1])
            icon_img = _crop_icon(cell_base, pt)
            records.append({"page": label, "cell": (r, c), "center": pt,
                            "name": name, "texts": texts, "box": box,
                            "icon_img": icon_img, "frame_bgr": bgr,
                            "hover_img": hov})
        print(f"[采集] {label}: 读取 {len(scans)} 格完成")
    _park(win, park)

    print(f"\n[结果] 共读取 {len(records)} 格")
    stats = _register(records, role, args.overwrite, args.dry_run,
                      include_equip=args.include_equip)
    print(f"[结果] 新增 {stats['new']}，覆盖 {stats['overwrite']}，"
          f"跳过已登记 {stats['skip']}，手写条目不覆盖 {stats['overwrite_skip']}，"
          f"人物装备 {stats['equip']}，宝宝装备待登记 {stats['baby']}，"
          f"天书卷跳过 {stats['tianshu']}，"
          f"重复 {stats['dup']}，读名失败 {stats['fail']}")
    if stats["new"] or stats["overwrite"]:
        print("[下一步] python -m pytest tests/test_items.py -q")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
