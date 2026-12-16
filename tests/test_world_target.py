"""world_target：手动寻路到达后世界区名字 OCR 定位（2026-11-24）。

验证点：
- 完整目标名精确匹配 → 点击名字框中心正上方 40px（角色本体）
- 玩家名与 NPC 名同排合并成一行 → 按子串字符位置收窄点击点
- 精确全未命中才启用模糊兜底（4 字名 1 字误读 = 0.75，截图实测）
- 修罗「xx修罗」后缀匹配：行尾 4 字换算子串框（合并行不点玩家）
- 任务追踪面板同名文案按动态标题条矩形排除；标题条未命中不静态排除
"""
import numpy as np
from PIL import Image, ImageDraw

from src.device import world_target


def _img():
    return Image.new("RGB", (1378, 831))


def _env(monkeypatch, items, panel=None):
    monkeypatch.setattr(world_target.game_map, "ocr_regions",
                        lambda img, bands: (list(items), None))
    monkeypatch.setattr(world_target.game_map, "ocr_zoom",
                        lambda img: ([], None))
    monkeypatch.setattr(world_target.task_tracker, "track_content_region",
                        lambda img_np: panel)


def test_find_named_points_merged_line_narrows_subrect(monkeypatch):
    """合并行「玩家名+NPC名」：整行中心会点到玩家，须按子串位置收窄。"""
    _env(monkeypatch, [("20可乐可口愤怒的黄袍怪", (100, 500, 400, 520), 0.9)])
    pts = world_target.find_named_points(_img(), ("愤怒的黄袍怪",))
    # 子串从第 6 字起（12 字行）→ 子框 (250,500,400,520) → 中心 325
    assert pts == [("20可乐可口愤怒的黄袍怪", (325, 460))]


def test_find_named_points_exact_beats_fuzzy(monkeypatch):
    """同屏有精确命中时不做模糊（防相似名怪误点）。"""
    items = [("「可岩慧魔尊", (1240, 581, 1338, 605), 0.902),
             ("智慧魔尊", (510, 441, 578, 464), 0.995)]
    _env(monkeypatch, items)
    pts = world_target.find_named_points(_img(), ("智慧魔尊",))
    assert pts == [("智慧魔尊", (544, 401))]


def _img_with(rects, color=(255, 200, 40)):
    """黑底帧 + 指定矩形填色（黄字/非黄字过滤测试用）。"""
    img = Image.new("RGB", (1378, 831))
    draw = ImageDraw.Draw(img)
    for rect in rects:
        draw.rectangle([rect[0], rect[1], rect[2], rect[3]], fill=color)
    return img


def test_yellow_text_detects_monster_name_only():
    """怪名黄字判定：饱和黄/浅黄达标；紫字、米白（玩家名/称谓）不达标。"""
    yellow = (600, 500, 680, 520)
    assert world_target.is_yellow_text(
        np.asarray(_img_with([yellow])), yellow)
    pale = (600, 560, 680, 580)          # 瑶池怪名浅黄 (240,240,121)
    assert world_target.is_yellow_text(
        np.asarray(_img_with([pale], (240, 240, 121))), pale)
    purple = (900, 300, 980, 320)
    assert not world_target.is_yellow_text(
        np.asarray(_img_with([purple], (160, 60, 200))), purple)
    cream = (900, 360, 980, 380)         # 玩家米白名 (255,246,220)
    assert not world_target.is_yellow_text(
        np.asarray(_img_with([cream], (255, 246, 220))), cream)


def test_find_named_points_yellow_only_skips_player_lines(monkeypatch):
    """黄字过滤对完整目标名匹配同样生效（五倍名字兜底）。"""
    yellow = (600, 500, 680, 520)
    gray = (900, 300, 980, 320)
    _env(monkeypatch, [("智慧魔尊", yellow, 0.9), ("岩慧魔尊", gray, 0.9)])
    pts = world_target.find_named_points(
        _img_with([yellow]), ("智慧魔尊", "岩慧魔尊"), yellow_only=True)
    assert [t for t, _pt in pts] == ["智慧魔尊"]


def test_player_map_edge_and_order_edge_points():
    """上下边判定与候选过滤/排序；边缘半边过滤为空不回退（用户约定）。"""
    assert world_target.player_map_edge(766) == "bottom"
    assert world_target.player_map_edge(400) == "top"
    assert world_target.player_map_edge(581) is None
    assert world_target.player_map_edge(None) is None
    pts = [("A", (100, 200)), ("B", (100, 600)), ("C", (100, 500))]
    assert [t for t, _pt in
            world_target.order_edge_points(pts, "bottom")] == ["B", "C"]
    assert [t for t, _pt in
            world_target.order_edge_points(pts, "top")] == ["A"]
    assert [t for t, _pt in
            world_target.order_edge_points(pts, None)] == ["A", "B", "C"]
    # 顶部时下半屏候选不得回退使用（2026-12-10 凤巢五层教训）
    assert world_target.order_edge_points([("A", (100, 100))], "bottom") == []
    assert world_target.order_edge_points([("A", (100, 600))], "top") == []


