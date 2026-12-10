# -*- coding: utf-8 -*-
"""边缘目标标注：用项目真实识别链路在游戏帧上标注名字兜底的候选/漏检。

真实链路（不目测、不另设阈值）：
- 世界区名字行：``world_target.scan_name_lines``（NAME_BANDS 两条带 + 面板排除）
- 黄字段兜底：``world_target.yellow_text_lines``
- 候选：``find_suffix_targets(yellow_only=True)``（修罗「xx修罗」）/ 与
  ``find_named_points`` 同序同判据的完整名匹配（五倍等，附名字框供绘制）
- 边沿：``map_nav._name_label_anchor`` → ``player_map_edge`` →
  ``order_edge_points``（角色名标签 y 判地图上/下边，top=只保留点击点
  y≤SCREEN_MID_Y 升序、bottom=只保留 y≥SCREEN_MID_Y 降序；2026-12-10
  用户约定：过滤为空不点击、不跨中线回退）
- 漏检黄字块：NAME_BANDS 内名字尺度黄像岛（紧行分组 + 16px 字距合并），
  按黄字段 OCR（16px 合并、宽松掩码、3x）读名，并给出相交行/行带高度证据

只读诊断工具：不改游戏、不点击。产出标注 PNG + 同 stem 的 JSON 摘要。
控制台只打印 ASCII（Windows 控制台 CJK 可能乱码），中文细节读 JSON。

用法：
  .venv/Scripts/python.exe .claude/skills/edge-target-annotator/scripts/annotate_edge_targets.py \
      logs/diag_xiuluo_name_1210-124229.png [--name 可乐可口]
      [--suffixes 修罗,修羅 | --names 智慧魔尊,白龙马] [--out ...] [--title ...]
  # 不给 frame 时加 --latest 取 logs/diag_*.png 最新一帧
"""
import argparse
import glob
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
if not (REPO / "src").is_dir():
    REPO = Path.cwd()
# res 模板/OCR 模型按工程根定位（SDK 非冻结分支默认用脚本所在目录，会找不到 res）
os.environ["ASCRIPT_PROJECT_ROOT"] = str(REPO)
sys.path.insert(0, str(REPO))

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from src.core.app_utils import norm_text
from src.device import world_target as wt
from src.device import map as game_map
from src.device import map_nav
from src.device import task_tracker

FONT_PATHS = ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf")
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
ISLAND_ROW_GAP = 1           # 岛检测行分组：1px 间隙（区分相邻名字行）
ISLAND_COL_GAP = 16          # 岛检测字距合并：16px（比主链路 8px 宽，残缺黄名更易成段）
ISLAND_MIN_H, ISLAND_MAX_H = 10, 26
ISLAND_MIN_W, ISLAND_MAX_W = 20, 200
ISLAND_MAX_N = 10            # 最多检测岛数（按黄像像素降序截断）
ISLAND_ZOOM = 3


# ---------------- 参数与输入 ----------------

def parse_args(argv):
    p = argparse.ArgumentParser(
        description="Annotate map-edge target candidates with real project logic.")
    p.add_argument("frame", nargs="?", help="frame PNG path")
    p.add_argument("--latest", action="store_true",
                   help="use newest logs/diag_*.png instead of frame")
    p.add_argument("--name", help="player character name (default: OCR title bar)")
    p.add_argument("--suffixes", default="修罗,修羅",
                   help="comma separated name suffixes (default: 修罗,修羅)")
    p.add_argument("--names",
                   help="comma separated full target names (overrides --suffixes)")
    p.add_argument("--out", help="output PNG path")
    p.add_argument("--title", help="annotation title")
    p.add_argument("--max-callouts", type=int, default=3,
                   help="max evidence callout cards (default 3)")
    return p.parse_args(argv)


def pick_frame(args):
    if args.frame:
        p = Path(args.frame)
        if not p.is_absolute():
            cand = Path.cwd() / p
            p = cand if cand.exists() else REPO / p
        if not p.exists():
            raise SystemExit("frame not found: %s" % p)
        return p.resolve()
    if args.latest:
        files = sorted(glob.glob(str(REPO / "logs" / "diag_*.png")),
                       key=os.path.getmtime)
        if not files:
            raise SystemExit("no logs/diag_*.png found")
        return Path(files[-1])
    raise SystemExit("frame argument required (or use --latest)")


def ocr_title_name(img):
    """帧顶部标题栏 OCR 解析「角色名」（窗口帧含标题栏时可用）。"""
    try:
        items, _ = game_map.ocr_region(img, (0, 0, img.width, 36))
    except Exception:  # noqa: BLE001 —— 标题栏 OCR 失败按无角色名处理
        return None
    for txt, _rect, _score in items or []:
        m = re.search(r"「([^」]+)」（ID[：:]", txt or "")
        if m:
            return m.group(1)
    for txt, _rect, _score in items or []:
        m = re.search(r"「([^」]+)」", txt or "")
        if m:
            return m.group(1)
    return None


# ---------------- 真实识别链路 ----------------

def named_targets_with_rects(img, names, lines, yellow_lines):
    """完整目标名候选（判据/顺序与 world_target.find_named_points 一致）。

    find_named_points 只返回 (txt, pt)，本函数额外返回名字子框供绘制：
    先精确包含、全未命中才模糊兜底，yellow_only 恒开（怪名黄字）。
    """
    img_np = np.asarray(img)
    line_list = list(lines) + list(yellow_lines)

    def _ok(hit):
        return hit is not None and wt.is_yellow_text(img_np, hit[0])

    out = []
    for txt, rect, _score in line_list:
        hit = wt._exact_named(txt, rect, names)
        if _ok(hit):
            out.append((txt, wt._point(hit[0]), tuple(hit[0])))
    if not out:
        for txt, rect, _score in line_list:
            hit = wt._fuzzy_named(txt, rect, names)
            if _ok(hit):
                out.append((txt, wt._point(hit[0]), tuple(hit[0])))
    out.sort(key=lambda p: (p[1][1], p[1][0]))
    return wt._dedupe(out)


def anchor_info(img, name):
    """角色名标签锚点 (score, x, y) + 名字框（框仅用于绘制，缺省 None）。"""
    try:
        best = map_nav._name_label_anchor(img, name, box=map_nav.PLAYER_ANCHOR_BOX)
    except Exception:  # noqa: BLE001 —— 锚点 OCR 失败按无锚点处理
        best = None
    if not best:
        return None
    info = {"score": round(float(best[0]), 3),
            "x": int(best[1]), "y": int(best[2]), "rect": None}
    try:
        l, t, r, b = [int(v) for v in map_nav.PLAYER_ANCHOR_BOX]
        crop = img.crop((l, t, r, b))
        crop = crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS)
        items, _ = game_map.ocr_zoom(crop)
        best2 = None
        for text, rect, score in items or []:
            if score < map_nav.SPECIAL_NAME_MIN_SCORE \
                    or not map_nav._name_hit(text, name):
                continue
            wl = l + rect[0] // 2
            wt_ = t + rect[1] // 2
            wr = l + rect[2] // 2
            wb = t + rect[3] // 2
            cand = (score, (wl, wt_, wr, wb))
            if best2 is None or cand[0] > best2[0]:
                best2 = cand
        if best2:
            info["rect"] = list(best2[1])
    except Exception:  # noqa: BLE001 —— 绘制用名字框拿不到不影响锚点
        pass
    return info


def edge_chain(candidates, edge):
    """复刻 order_edge_points 的半屏过滤计数（2026-12-10 起严格半边选择）。"""
    kept = list(candidates)
    if edge == "bottom":
        kept = [p for p in candidates if p[1][1] >= wt.SCREEN_MID_Y]
    elif edge == "top":
        kept = [p for p in candidates if p[1][1] <= wt.SCREEN_MID_Y]
    filtered_all = bool(edge and candidates and not kept)
    ordered = wt.order_edge_points(candidates, edge) if edge else list(candidates)
    return ordered, len(kept), filtered_all


# ---------------- 黄字块（疑似漏检） ----------------

def _band_mask(arr):
    h, w = arr.shape[:2]
    mask = np.zeros((h, w), dtype=bool)
    for l, t, r, b in wt.NAME_BANDS:
        mask[max(0, t):min(h, b), max(0, l):min(w, r)] = True
    mask &= wt.yellow_mask(arr)
    try:
        panel = task_tracker.track_content_region(arr)
    except Exception:  # noqa: BLE001 —— 标题条模板缺失按不排除面板
        panel = None
    if panel is not None:
        mask[panel[1]:panel[3], panel[0]:panel[2]] = False
    return mask


def _rects_intersect(a, b):
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


def detect_islands(arr, candidates):
    """NAME_BANDS 内名字尺度黄像岛（排除候选名框与任务面板）。"""
    mask = _band_mask(arr)
    rows = np.where(mask.any(axis=1))[0]
    if not rows.size:
        return []
    groups = []
    start = prev = int(rows[0])
    for y in rows[1:]:
        y = int(y)
        if y > prev + ISLAND_ROW_GAP:
            groups.append((start, prev))
            start = y
        prev = y
    groups.append((start, prev))
    cand_rects = [tuple(int(v) for v in c[2]) for c in candidates if c[2]]
    islands = []
    for t, b in groups:
        cols = np.where(mask[t:b + 1].any(axis=0))[0]
        if not cols.size:
            continue
        start = prev = int(cols[0])
        runs = []
        for x in cols[1:]:
            x = int(x)
            if x > prev + ISLAND_COL_GAP:
                runs.append((start, prev))
                start = x
            prev = x
        runs.append((start, prev))
        for l, r in runs:
            h, w = b - t + 1, r - l + 1
            if not (ISLAND_MIN_H <= h <= ISLAND_MAX_H
                    and ISLAND_MIN_W <= w <= ISLAND_MAX_W):
                continue
            px = int(mask[t:b + 1, l:r + 1].sum())
            if px < wt.YELLOW_SEG_MIN_PX:
                continue
            rect = (l, t, r + 1, b + 1)
            if any(_rects_intersect(rect, (c[0] - 4, c[1] - 4,
                                           c[2] + 4, c[3] + 4))
                   for c in cand_rects):
                continue
            islands.append({"rect": rect, "px": px})
    islands.sort(key=lambda d: -d["px"])
    return islands[:ISLAND_MAX_N]


def island_ocr(img, rect):
    """单独裁取黄字块（宽松黄掩码、白字黑底、3x）OCR。"""
    l, t, r, b = rect
    m = wt.YELLOW_SEG_MARGIN
    crop = img.crop((max(0, l - m), max(0, t - m),
                     min(img.width, r + m), min(img.height, b + m)))
    reg = np.asarray(crop)
    loose = wt.yellow_mask(reg, loose=True)
    if not loose.any():
        return None, 0.0
    iso = np.zeros_like(reg)
    iso[loose] = 255
    zoom = Image.fromarray(iso)
    zoom = zoom.resize((zoom.width * ISLAND_ZOOM, zoom.height * ISLAND_ZOOM),
                       Image.LANCZOS)
    try:
        items, _ = game_map.ocr_zoom(zoom)
    except Exception:  # noqa: BLE001 —— 单块 OCR 失败按读不出处理
        return None, 0.0
    best = None
    for txt, _rc, score in items or []:
        if not (txt or "").strip():
            continue
        if best is None or score > best[1]:
            best = (txt, float(score))
    return best if best else (None, 0.0)


def _row_band_of(arr, y):
    """包含 y 的主链路行分组 (t, b)（2px 间隙，与 _yellow_segments 一致）。"""
    mask = _band_mask(arr)
    rows = np.where(mask.any(axis=1))[0]
    if not rows.size:
        return None
    groups = []
    start = prev = int(rows[0])
    for yy in rows[1:]:
        yy = int(yy)
        if yy > prev + wt.YELLOW_SEG_GAP_Y:
            groups.append((start, prev))
            start = yy
        prev = yy
    groups.append((start, prev))
    for t, b in groups:
        if t <= y <= b:
            return t, b
    return None


def row_band_height(arr, rect):
    band = _row_band_of(arr, rect[1])
    return band[1] - band[0] + 1 if band else None


def seg_runs_overlapping(arr, rect):
    """该黄字块在主链路 8px 字距分组下横跨的段数（>1 = 被拆段，内联 OCR 易读失）。"""
    band = _row_band_of(arr, rect[1])
    if band is None:
        return None
    t, b = band
    mask = _band_mask(arr)
    cols = np.where(mask[t:b + 1].any(axis=0))[0]
    if not cols.size:
        return None
    runs = []
    start = prev = int(cols[0])
    for x in cols[1:]:
        x = int(x)
        if x > prev + wt.YELLOW_SEG_GAP_X:
            runs.append((start, prev))
            start = x
        prev = x
    runs.append((start, prev))
    return sum(1 for l, r in runs if _rects_intersect((l, t, r + 1, b + 1), rect))


def island_evidence(img, arr, island, raw_lines, needles_norm):
    rect = island["rect"]
    ocr_txt, ocr_score = island_ocr(img, rect)
    inter = []
    for txt, lrect, score in raw_lines:
        if not _rects_intersect(rect, lrect):
            continue
        n = norm_text(txt)
        inter.append({
            "text": txt,
            "rect": [int(v) for v in lrect],
            "score": round(float(score), 3),
            "yellow_ratio": round(wt.yellow_ratio(arr, lrect), 3),
            "ends_target": any(n.endswith(k) for k in needles_norm if k),
            "contains_target": any(k and k in n for k in needles_norm),
        })
    # 证据排序：先看是否含目标名/以后缀结尾，再看黄像占比，最后看置信度
    inter.sort(key=lambda d: (-int(d["contains_target"]),
                              -int(d["ends_target"]),
                              -d["yellow_ratio"], -d["score"]))
    n_ocr = norm_text(ocr_txt or "")
    tier = 0
    if n_ocr and any(k and (n_ocr.endswith(k) or k in n_ocr)
                     for k in needles_norm):
        tier = 2
    elif any(k and k in norm_text(d["text"])
             for k in needles_norm for d in inter):
        tier = 1
    elif inter and ISLAND_MIN_W + 20 <= (rect[2] - rect[0]) \
            and 12 <= (rect[3] - rect[1]) <= 18:
        # 叠字行含目标名字符（残缺黄名读不出时的主要线索），仅提示
        joined = norm_text("".join(d["text"] for d in inter))
        if any(ch in joined for k in needles_norm for ch in k):
            tier = 1
    return {
        "rect": list(rect),
        "px": island["px"],
        "island_ocr": ocr_txt,
        "island_ocr_score": round(ocr_score, 3),
        "row_band_height": row_band_height(arr, rect),
        "seg_runs": seg_runs_overlapping(arr, rect),
        "intersecting_lines": inter[:3],
        "tier": tier,
        "would_click": [(rect[0] + rect[2]) // 2,
                        max(0, rect[1] - wt.NAME_CLICK_OFFSET)],
    }


# ---------------- 绘制 ----------------

def load_font(size):
    for p in FONT_PATHS:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def wrap_text(draw, text, font, max_w):
    out, cur = [], ""
    for ch in text:
        if ch == "\n":
            out.append(cur)
            cur = ""
            continue
        if draw.textlength(cur + ch, font=font) <= max_w:
            cur += ch
        else:
            out.append(cur)
            cur = ch
    if cur:
        out.append(cur)
    return out


def dashed_rect(d, rect, color, dash=6, width=2):
    x0, y0, x1, y1 = [int(v) for v in rect]
    for x in range(x0, x1, dash * 2):
        d.line([x, y0, min(x + dash, x1), y0], fill=color, width=width)
        d.line([x, y1, min(x + dash, x1), y1], fill=color, width=width)
    for y in range(y0, y1, dash * 2):
        d.line([x0, y, x0, min(y + dash, y1)], fill=color, width=width)
        d.line([x1, y, x1, min(y + dash, y1)], fill=color, width=width)


def cross(d, x, y, color, r=9, w=3):
    d.line([x - r, y, x + r, y], fill=color, width=w)
    d.line([x, y - r, x, y + r], fill=color, width=w)


def arrow(d, pts, color, w=2):
    import math
    d.line(pts, fill=color, width=w)
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    ang = math.atan2(y1 - y0, x1 - x0)
    for da in (math.radians(155), math.radians(-155)):
        d.line([x1, y1,
                x1 + 10 * math.cos(ang + da),
                y1 + 10 * math.sin(ang + da)], fill=color, width=w)


def short(text, n=18):
    return text if len(text) <= n else text[:n] + "…"


def draw_annotation(img, frame_path, name, anchor, edge, ordered, kept_n,
                    filtered_all, islands, mode, raw_lines, max_callouts,
                    title):
    W, H = img.size
    f_title = load_font(19)
    f_body = load_font(15)
    f_small = load_font(13)
    scratch = ImageDraw.Draw(img)

    # ---- 布局（先测量后画背景） ----
    legend_lines = [title or ("边缘目标标注 · " + frame_path.name)]
    legend_lines.append("帧 %dx%d；模式：%s" % (
        W, H, "完整名匹配" if mode == "names" else "后缀名字兜底"))
    if anchor:
        legend_lines.append("角色名「%s」锚点 y=%d → edge=%s" % (
            name, anchor["y"], edge))
    else:
        legend_lines.append("角色名未识别（--name / 标题栏）→ 不做边沿过滤")
    if not ordered:
        if filtered_all:
            legend_lines.append(
                "过滤前有候选但全在屏幕另一半 → 严格半边过滤后不点击")
        else:
            legend_lines.append("候选 0 个（名字兜底未命中，见橙框黄字块）")
    elif edge:
        legend_lines.append("候选 %d 个；%s过滤保留 %d 个（只在半边选择）" % (
            len(ordered), "上边" if edge == "top" else "下边", kept_n))
    else:
        legend_lines.append("候选 %d 个" % len(ordered))
    legend_lines.append("红框+绿十字=代码候选/点击点；橙虚线+橙十字=黄字块")
    legend_lines.append("灰细框=OCR 原始行；青=角色名锚点；蓝细框=OCR 条带")

    x0, y0, cw = 8, 84, 500
    pad = 8
    line_h = 19
    lh = 24 + len(legend_lines) * line_h + pad
    cards = []
    ev = [e for e in islands if e["tier"] > 0][:max_callouts]
    for idx, e in enumerate(ev):
        label = "漏检?" if e["tier"] >= 2 else "可疑"
        body = []
        body.append("%s 黄字块名框%s 单独OCR「%s」%.2f" % (
            label, tuple(e["rect"]), e["island_ocr"] or "未读出",
            e["island_ocr_score"]))
        body.append("若按名字兜底将点击 (%d,%d)" % tuple(e["would_click"]))
        if e["intersecting_lines"]:
            d0 = e["intersecting_lines"][0]
            body.append("相交行「%s」%.2f 黄像 %.1f%% 行尾目标=%s" % (
                short(d0["text"]), d0["score"], d0["yellow_ratio"] * 100,
                "是" if d0["ends_target"] else "否"))
        rb = e["row_band_height"]
        if rb is not None:
            body.append("黄字段行带 h=%d（尺寸门 %d~%d）%s" % (
                rb, wt.YELLOW_SEG_MIN_H, wt.YELLOW_SEG_MAX_H,
                ">上限被丢弃" if rb > wt.YELLOW_SEG_MAX_H else "通过"))
        runs = e.get("seg_runs")
        if rb is not None and rb <= wt.YELLOW_SEG_MAX_H and runs and runs >= 2:
            body.append("黄字段被 %dpx 字距拆成 %d 段（段内 OCR 易读失）"
                        % (wt.YELLOW_SEG_GAP_X, runs))
        cards.append({"e": e, "lines": body})

    y = y0 + lh + 12
    for c in cards:
        wrapped = []
        for ln in c["lines"]:
            wrapped += wrap_text(scratch, ln, f_small, cw - 2 * pad)
        c["h"] = 12 + len(wrapped) * 17 + pad
        c["y"] = y
        c["wrapped"] = wrapped
        y += c["h"] + 10
    stack_bottom = y

    cand_panel = None
    if ordered:
        body = ["%s「%s」名框%s → 点击(%d,%d)" % (
                    CIRCLED[i] if i < len(CIRCLED) else "(%d)" % (i + 1),
                    txt, tuple(rect) if rect else "?",
                    pt[0], pt[1])
                for i, (txt, pt, rect) in enumerate(ordered)]
        wrapped = []
        for ln in body:
            wrapped += wrap_text(scratch, ln, f_body, 440)
        ph = 12 + len(wrapped) * 20 + pad
        px = 520 if stack_bottom < H - ph - 20 else 30
        py = H - ph - 18
        cand_panel = {"x": px, "y": py, "w": 460, "h": ph, "wrapped": wrapped}

    # ---- 背景层 ----
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for l, t, r, b in wt.NAME_BANDS:
        od.rectangle([l, t, r - 1, b - 1], outline=(70, 150, 255, 160), width=1)

    def bg(x, y_, w, h):
        od.rectangle([x, y_, x + w, y_ + h], fill=(8, 12, 18, 205),
                     outline=(90, 90, 100, 220), width=1)

    bg(x0, y0, cw, lh)
    for c in cards:
        bg(x0, c["y"], cw, c["h"])
    if cand_panel:
        bg(cand_panel["x"], cand_panel["y"], cand_panel["w"], cand_panel["h"])

    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)

    def text(x, y_, s, font=f_small, fill=(235, 235, 235)):
        d.text((x, y_), s, font=font, fill=fill,
               stroke_width=2, stroke_fill=(0, 0, 0))

    # ---- 世界层 ----
    # OCR 原始行（灰细框）
    for _txt, rect, _score in raw_lines:
        l, t, r, b = [int(v) for v in rect]
        d.rectangle([l, t, r, b], outline=(135, 135, 135), width=1)
    # 与黄字块相交的原始行加蓝框
    for e in islands:
        for d0 in e["intersecting_lines"]:
            l, t, r, b = [int(v) for v in d0["rect"]]
            d.rectangle([l, t, r, b], outline=(70, 150, 255), width=2)

    # 角色名锚点（青）
    if anchor:
        ax, ay = anchor["x"], anchor["y"]
        d.polygon([(ax - 7, ay - 7), (ax + 7, ay - 7), (ax, ay)],
                  fill=(0, 230, 230))
        if anchor["rect"]:
            l, t, r, b = [int(v) for v in anchor["rect"]]
            d.rectangle([l, t, r, b], outline=(0, 230, 230), width=2)
        text(ax + 10, ay + 6, "角色名「%s」y=%d → edge=%s" % (
            name, ay, edge), f_small, (0, 230, 230))

    # 黄字块（橙虚线；tier>0 另画“若识别→点击”十字）
    for e in islands:
        rect = e["rect"]
        dashed_rect(d, (rect[0] - 2, rect[1] - 2, rect[2] + 2, rect[3] + 2),
                    (255, 160, 30), width=2)
        if e["tier"] > 0:
            cx, cy = e["would_click"]
            cross(d, cx, cy, (255, 160, 30), r=9, w=3)

    # 候选（红框 + 绿十字 + 顺序）
    for i, (txt, pt, rect) in enumerate(ordered):
        if rect:
            l, t, r, b = [int(v) for v in rect]
            d.rectangle([l, t, r, b], outline=(255, 0, 0), width=3)
        cross(d, int(pt[0]), int(pt[1]), (0, 255, 0), r=10, w=3)
        mark = CIRCLED[i] if i < len(CIRCLED) else "(%d)" % (i + 1)
        text(int(pt[0]) + 14, int(pt[1]) - 8,
             "%s 点击(%d,%d)" % (mark, pt[0], pt[1]), f_small, (0, 255, 0))

    # 黄字块 OCR 小标签（tier=0 的 UI 黄块只画虚线框，不加字不加十字）
    for e in islands:
        if e["tier"] <= 0:
            continue
        cx, cy = e["would_click"]
        label = "OCR「%s」" % short(e["island_ocr"] or "未读出", 10)
        if e["tier"] >= 2:
            label = "漏检? " + label
        text(cx + 12, cy - 18, label, f_small, (255, 160, 30))

    # ---- 文字面板 ----
    text(x0 + pad, y0 + 6, legend_lines[0], f_title, (255, 255, 255))
    for i, ln in enumerate(legend_lines[1:]):
        text(x0 + pad, y0 + 30 + i * line_h, ln, f_small)
    for c in cards:
        e = c["e"]
        color = (255, 190, 80) if e["tier"] >= 2 else (240, 200, 140)
        text(x0 + pad, c["y"] + 6, c["wrapped"][0], f_small, color)
        for i, ln in enumerate(c["wrapped"][1:]):
            text(x0 + pad, c["y"] + 6 + (i + 1) * 17, ln, f_small)
        cx = (e["rect"][0] + e["rect"][2]) // 2
        cy = (e["rect"][1] + e["rect"][3]) // 2
        arrow(d, [(x0 + cw + 2, c["y"] + c["h"] // 2),
                  (cx - 30, cy - 10), (cx, cy)], (255, 160, 30))
    if cand_panel:
        text(cand_panel["x"] + pad, cand_panel["y"] + 5,
             "代码实际候选（按点击顺序）", f_body, (255, 120, 120))
        for i, ln in enumerate(cand_panel["wrapped"]):
            text(cand_panel["x"] + pad,
                 cand_panel["y"] + 27 + i * 20, ln, f_body)

    # 条带标签
    text(6, H - 21, "NAME_BANDS A (0,100,736,812)", f_small, (90, 170, 255))
    text(996, H - 21, "NAME_BANDS B (660,100,1378,812)", f_small, (90, 170, 255))
    return img


# ---------------- 主流程 ----------------

def main():
    args = parse_args(sys.argv[1:])
    frame_path = pick_frame(args)
    out_png = (Path(args.out).resolve() if args.out
               else REPO / "logs" / ("annotated_" + frame_path.stem + ".png"))
    out_json = out_png.with_suffix(".json")
    out_png.parent.mkdir(parents=True, exist_ok=True)

    img = Image.open(frame_path).convert("RGB")
    W, H = img.size
    arr = np.asarray(img)
    w_mismatch = (W, H) != (1378, 831)

    suffixes = [s.strip() for s in (args.suffixes or "").split(",") if s.strip()]
    names = [s.strip() for s in (args.names or "").split(",") if s.strip()]
    mode = "names" if names else "suffix"
    needles_norm = [norm_text(s) for s in (names if names else suffixes) if s]

    name = args.name or ocr_title_name(img)

    lines = wt.scan_name_lines(img)
    if mode == "suffix":
        candidates = wt.find_suffix_targets(
            img, suffixes, lines=lines, yellow_only=True)
    else:
        yellow_lines = wt.yellow_text_lines(img)
        candidates = named_targets_with_rects(img, names, lines, yellow_lines)

    anchor = anchor_info(img, name) if name else None
    edge = wt.player_map_edge(anchor["y"]) if anchor else None
    ordered, kept_n, filtered_all = edge_chain(candidates, edge)

    raw_islands = detect_islands(arr, candidates)
    islands = [island_evidence(img, arr, it, lines, needles_norm)
               for it in raw_islands]
    islands.sort(key=lambda e: (-e["tier"], -e["px"]))

    img_out = draw_annotation(
        img, frame_path, name, anchor, edge, ordered, kept_n, filtered_all,
        islands, mode, lines, args.max_callouts, args.title)
    img_out.save(out_png)

    summary = {
        "frame": str(frame_path),
        "size": [W, H],
        "size_mismatch_1378x831": w_mismatch,
        "mode": mode,
        "suffixes": suffixes if mode == "suffix" else None,
        "names": names if mode == "names" else None,
        "player_name": name,
        "anchor": anchor,
        "edge": edge,
        "half_filter_kept": kept_n,
        "half_filtered_out_all": filtered_all,
        "candidates": [{"text": t, "click": [int(pt[0]), int(pt[1])],
                        "rect": [int(v) for v in rect] if rect else None}
                       for t, pt, rect in ordered],
        "islands": islands,
        "output_png": str(out_png),
    }
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                        encoding="utf-8")

    print("ANNOTATED:", out_png)
    print("JSON:", out_json)
    print("candidates=%d islands=%d edge=%s filtered_all=%s size_mismatch=%s"
          % (len(ordered), len(islands), edge, filtered_all, w_mismatch))


if __name__ == "__main__":
    main()
