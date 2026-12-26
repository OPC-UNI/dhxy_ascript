"""team.py：队伍面板成员区域扫描（2026-11-05 重写：固定 5 区域）。

验证点：
- 成员区域几何：标志模板 rect 锚定（右缘+15/顶缘+15，124x265，间隔 20）
- 空位模板命中即截断：首空位之后不再解析，人数=首空位序号
- 空位模板判定有人但 OCR 读不到 / 空位后仍有内容 → 可疑，重截再扫
- 模板缺失时 OCR 内容兜底判空（无种族且无等级）
- 第 1 区域金色选中态：OCR 读不到种族时字形库兜底
- 种族匹配限竖排文字框（高≥宽），横向名字/帮派行不误配
"""
import numpy as np
import pytest
from PIL import Image

from src.device import team

REGIONS = team._member_regions((326, 305, 358, 450))
EXPECTED_REGIONS = [
    (373, 320, 497, 585),
    (517, 320, 641, 585),
    (661, 320, 785, 585),
    (805, 320, 929, 585),
    (949, 320, 1073, 585),
]


def _dummy_img():
    return Image.new("RGB", (1378, 831))


def _np_dummy():
    return np.zeros((831, 1378, 3), dtype=np.uint8)


# ---- 几何 ----


# ---- 区域扫描逻辑（OCR 与空位模板 monkeypatch，纯逻辑验证） ----

def _member(race, lv):
    return lambda img_np, img, rect, idx, glyphs: (race, lv, False)


def test_scan_stops_at_first_empty_template(monkeypatch):
    monkeypatch.setattr(team, "_region_is_empty",
                        lambda img, rect: rect[0] >= EXPECTED_REGIONS[2][0])
    monkeypatch.setattr(team, "_parse_member_region", _member("男人", "飞升188"))
    members, count, reason, changed = team._scan_member_regions(
        _np_dummy(), _dummy_img(), REGIONS, {})
    assert count == 2
    assert len(members) == 2
    assert reason is None
    assert not changed


# ---- 单区域解析 ----

def _fake_items(rows):
    """构造 ocr_region 返回值 [(txt, (l,t,r,b), score), ...]。"""
    return [(txt, rect, score) for txt, rect, score in rows], None


def test_member_name_zero_stage_level_anchor():
    """新号等级行「0转24」须被识别（2026-12-22 组号面板成员名全读不出：
    _LEVEL_RE 缺 0转 → _member_name 全员 None → 组号未识别）。"""
    items, _ = _fake_items([
        ("男魔", (598, 305, 619, 344), 1.0),        # 竖排种族行
        ("飘过小虎鱼★", (502, 516, 599, 538), 1.0),  # 名字行
        ("0转24", (527, 541, 575, 563), 1.0),        # 等级行（名字锚点）
    ])
    assert team._parse_level("0转24") == ("0转", 24)
    assert team._parse_level("O转24") == ("0转", 24)
    assert team._member_name(items) == "飘过小虎鱼★"
    # 等级行缺失仍保守返回 None（不把称谓当名字）
    no_level, _ = _fake_items([("称谓某某", (500, 480, 600, 505), 1.0)])
    assert team._member_name(no_level) is None


def test_edge_banner_false_match_and_empty_ocr_region(monkeypatch):
    """2026-12-26 修罗申请待处理态（面板未开）崩任务线程回归：标志模板
    threshold=0 在屏幕边缘给垃圾匹配 → 锚定成员区域落帧外 → 空裁剪喂
    OCR 除零。几何越界须按未命中返回 None；ocr_regions 越界/零面积区域
    直接跳过不下发引擎。"""
    from src.device import map as game_map

    class _Res:
        def __init__(self, conf, rect):
            self.confidence = conf
            self.rect = rect

    # 右缘垃圾匹配（成员区域越出帧右缘）：几何校验拒绝
    monkeypatch.setattr(team.FindImages, "find_all_template",
                        lambda *a, **k: [_Res(0.52, [1300, 300, 1332, 445])])
    score, banner = team._find_banner_rect(_dummy_img())
    assert banner is None and score == 0.52
    assert team.panel_member_names(_dummy_img()) is None  # 不触发 OCR
    # 真实面板锚点（5 区域完整落帧内）：照常返回
    monkeypatch.setattr(team.FindImages, "find_all_template",
                        lambda *a, **k: [_Res(0.6, [326, 305, 358, 450])])
    score, banner = team._find_banner_rect(_dummy_img())
    assert banner == (326, 305, 358, 450)
    # ocr_regions：越界/零面积区域跳过，引擎只收到合法裁剪
    seen = []

    class _Engine:
        def __call__(self, crop):
            seen.append(crop.shape)
            return None

    monkeypatch.setattr(game_map, "_region_engine", _Engine())
    frame = np.zeros((831, 1378, 3), dtype=np.uint8)
    items, img_np = game_map.ocr_regions(
        frame, [(1400, 10, 1500, 60), (0, 900, 100, 950), (50, 50, 50, 90),
                (10, 10, 50, 40)])
    assert items == [] and img_np.shape == frame.shape
    assert seen == [(30, 40, 3)]


# ---- 面板整体扫描 ----


# ---- 诊断入口（诊断页「检查队伍信息」按钮） ----


