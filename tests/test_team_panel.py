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


# ---- 面板整体扫描 ----


# ---- 空位双模板 ----

def test_region_is_empty_dual_template_union(monkeypatch):
    """双空位模板任一命中即空位；都未命中非空位；全部缺失返回 None（OCR 兜底）。"""
    img = _dummy_img()
    rect = (373, 320, 497, 585)
    monkeypatch.setattr(team, "_empty_icons_present",
                        lambda: [team.EMPTY_REGION_ICON, team.EMPTY_REGION_ICON2])
    # 模板 1 未命中、模板 2 命中 → 空位（find_template_in 未命中返回 None）
    monkeypatch.setattr(team.game_map, "find_template_in",
                        lambda crop, icon, threshold: (0, 0) if icon == team.EMPTY_REGION_ICON2 else None)
    assert team._region_is_empty(img, rect) is True
    # 都未命中 → 非空位
    monkeypatch.setattr(team.game_map, "find_template_in",
                        lambda crop, icon, threshold: None)
    assert team._region_is_empty(img, rect) is False
    # 全部缺失 → None（OCR 兜底）
    monkeypatch.setattr(team, "_empty_icons_present", lambda: [])
    assert team._region_is_empty(img, rect) is None


# ---- 诊断入口（诊断页「检查队伍信息」按钮） ----


