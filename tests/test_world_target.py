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


def test_find_named_points_exact_click_offset(monkeypatch):
    """精确命中：点击点 = 名字框中心正上方 40px（用户标定）。"""
    _env(monkeypatch, [("智慧魔尊", (510, 441, 578, 464), 0.995)])
    pts = world_target.find_named_points(_img(), ("智慧魔尊",))
    assert pts == [("智慧魔尊", (544, 401))]


def test_find_named_points_merged_line_narrows_subrect(monkeypatch):
    """合并行「玩家名+NPC名」：整行中心会点到玩家，须按子串位置收窄。"""
    _env(monkeypatch, [("20可乐可口愤怒的黄袍怪", (100, 500, 400, 520), 0.9)])
    pts = world_target.find_named_points(_img(), ("愤怒的黄袍怪",))
    # 子串从第 6 字起（12 字行）→ 子框 (250,500,400,520) → 中心 325
    assert pts == [("20可乐可口愤怒的黄袍怪", (325, 460))]


def test_find_named_points_fuzzy_only_after_exact_miss(monkeypatch):
    """精确未命中 → 模糊兜底（2026-11-24 截图：智慧魔尊读成岩慧魔尊）。"""
    items = [("「可岩慧魔尊", (1240, 581, 1338, 605), 0.902)]
    _env(monkeypatch, items)
    assert world_target.find_named_points(_img(), ("神通魔尊",)) == []
    pts = world_target.find_named_points(_img(), ("智慧魔尊",))
    assert pts == [("「可岩慧魔尊", (1289, 541))]


def test_find_named_points_exact_beats_fuzzy(monkeypatch):
    """同屏有精确命中时不做模糊（防相似名怪误点）。"""
    items = [("「可岩慧魔尊", (1240, 581, 1338, 605), 0.902),
             ("智慧魔尊", (510, 441, 578, 464), 0.995)]
    _env(monkeypatch, items)
    pts = world_target.find_named_points(_img(), ("智慧魔尊",))
    assert pts == [("智慧魔尊", (544, 401))]


def test_find_named_points_skips_panel_and_low_score(monkeypatch):
    """追踪面板同名文案/低置信度行不参与（面板行 x=40 在面板矩形内）。"""
    items = [("狂风修罗", (40, 260, 120, 280), 0.95),
             ("白龙马", (600, 500, 680, 520), 0.90),
             ("白龙马", (600, 560, 680, 580), 0.30)]
    _env(monkeypatch, items, panel=(0, 200, 400, 600))
    pts = world_target.find_named_points(_img(), ("白龙马",))
    assert pts == [("白龙马", (640, 460))]


def test_find_named_points_no_static_panel_fallback(monkeypatch):
    """标题条未命中（Alt+A 隐藏界面后）不做静态左列排除——左缘 NPC 可点。"""
    items = [("智慧魔尊", (30, 600, 110, 620), 0.95)]
    _env(monkeypatch, items, panel=None)
    pts = world_target.find_named_points(_img(), ("智慧魔尊",))
    assert pts == [("智慧魔尊", (70, 560))]


def test_find_suffix_points_takes_last_four_chars(monkeypatch):
    """修罗「xx修罗」：合并行按行尾 4 字收窄（NPC 名在行尾）。"""
    _env(monkeypatch, [("20可乐可口狂风修罗", (100, 500, 400, 520), 0.9)])
    pts = world_target.find_suffix_points(_img(), ("修罗", "修羅"))
    # 10 字行取行尾 4 字（第 6 字起）→ 子框 (280,500,400,520) → 中心 340
    assert pts == [("20可乐可口狂风修罗", (340, 460))]


def test_find_suffix_targets_returns_click_point_and_box(monkeypatch):
    """三元组带参与换算的名字子框（正式日志/诊断帧对照本体用）。"""
    _env(monkeypatch, [("20可乐可口狂风修罗", (100, 500, 400, 520), 0.9)])
    assert world_target.find_suffix_targets(_img(), ("修罗", "修羅")) == [
        ("20可乐可口狂风修罗", (340, 460), (280, 500, 400, 520))]


def test_find_suffix_points_requires_suffix_and_dedupes(monkeypatch):
    """非后缀行不点；两段条带重叠区的重复命中按点击点去重。"""
    items = [("消灭修罗阻止它为非作歹", (100, 500, 400, 520), 0.9),
             ("狂风修罗", (600, 500, 680, 520), 0.9),
             ("狂风修罗", (602, 501, 682, 521), 0.88)]
    _env(monkeypatch, items)
    pts = world_target.find_suffix_points(_img(), ("修罗",))
    assert pts == [("狂风修罗", (640, 460))]


def test_find_suffix_points_empty_suffixes(monkeypatch):
    _env(monkeypatch, [])
    assert world_target.find_suffix_points(_img(), ()) == []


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


def test_find_suffix_targets_yellow_only_skips_player_lines(monkeypatch):
    """黄字过滤：怪名黄字保留，玩家名/称谓行（非黄字）跳过。"""
    yellow = (600, 500, 680, 520)
    gray = (900, 300, 980, 320)
    _env(monkeypatch, [("狂风修罗", yellow, 0.9), ("虚无修罗", gray, 0.9)])
    pts = world_target.find_suffix_targets(
        _img_with([yellow]), ("修罗",), yellow_only=True)
    assert [t for t, _pt, _rect in pts] == ["狂风修罗"]


def test_yellow_text_lines_recovers_overlapped_name(monkeypatch):
    """叠绘合并行读丢的怪名：黄色段隔离放大 OCR 能补回并成为候选。"""
    rect = (600, 500, 680, 520)
    img = _img_with([rect], (240, 240, 121))
    _env(monkeypatch, [])
    # 4x 放大帧内的框映射回裁剪区（裁剪余量 3px）→ 全帧 (600,500,677,516)
    monkeypatch.setattr(world_target.game_map, "ocr_zoom",
                        lambda im: ([("惊涛修罗", [12, 12, 320, 76], 0.99)],
                                    None))
    lines = world_target.yellow_text_lines(img)
    assert [t for t, _rect, _score in lines] == ["惊涛修罗"]
    pts = world_target.find_suffix_targets(
        img, ("修罗",), yellow_only=True)
    assert [(t, pt) for t, pt, _r in pts] == [("惊涛修罗", (638, 460))]


def test_yellow_text_lines_merges_near_fragments(monkeypatch):
    """叠字残缺黄名：两段黄字仅隔 10px 须合并成一段再 OCR（2026-12-10）。"""
    rects = [(600, 500, 611, 514), (621, 500, 660, 514)]
    img = _img_with(rects)
    _env(monkeypatch, [])
    calls = []

    def _zoom(im):
        calls.append(im.size)
        return [("怒雲修罗", [12, 12, 240, 76], 0.90)], None

    monkeypatch.setattr(world_target.game_map, "ocr_zoom", _zoom)
    lines = world_target.yellow_text_lines(img)
    # 两段合并成一段：宽 61 + 两侧余量 6 → 67，4x 放大后 268x84（只 OCR 一次）
    assert calls == [(268, 84)]
    assert [t for t, _rect, _score in lines] == ["怒雲修罗"]


def test_faded_mask_accepts_dim_yellow_only():
    """暗淡黄掩码（叠字怪名）：收暗黄，排玩家米白/蓝色称谓（2026-12-10）。"""
    region = np.zeros((3, 3, 3), dtype=np.uint8)
    region[0, 0] = (120, 120, 15)       # 被叠绘后的暗淡黄笔画
    region[0, 1] = (255, 246, 220)      # 玩家米白名
    region[0, 2] = (109, 161, 212)      # 叠绘蓝白称谓
    region[1, 0] = (230, 120, 20)       # 橙色特效（R≫G）
    mask = world_target.yellow_mask(region, faded=True)
    assert mask[0, 0]
    assert not mask[0, 1] and not mask[0, 2] and not mask[1, 0]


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


def test_scan_name_lines_returns_scored_triples(monkeypatch):
    """诊断用原始扫描：带置信度三元组，低分/面板行同样过滤。"""
    items = [("智慧魔尊", (510, 441, 578, 464), 0.995),
             ("噪声", (400, 260, 460, 280), 0.30),
             ("面板文案", (40, 260, 120, 280), 0.95)]
    _env(monkeypatch, items, panel=(0, 200, 400, 600))
    assert world_target.scan_name_lines(_img()) == [
        ("智慧魔尊", (510, 441, 578, 464), 0.995)]


def test_matchers_reuse_scanned_lines_without_ocr(monkeypatch):
    """诊断一次扫描复用：传 lines 时不再触发 OCR。"""
    calls = []

    def _ocr(img, bands):
        calls.append(1)
        return [], None

    monkeypatch.setattr(world_target.game_map, "ocr_regions", _ocr)
    lines = [("20可乐可口智慧魔尊", (100, 500, 400, 520), 0.9)]
    assert world_target.find_named_points(
        _img(), ("智慧魔尊",), lines=lines) == [
            ("20可乐可口智慧魔尊", (340, 460))]
    assert world_target.find_suffix_points(
        _img(), ("修罗",), lines=lines) == []
    assert calls == []
