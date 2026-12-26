"""task_tracker.py：任务分组/查找/签名、绿字判定、面板差分门（TrackGate）。"""
import time

import numpy as np
import pytest
from PIL import Image

from src.device import task_tracker
from src.device import map as game_map

# ---- 任务分组与查找（合成 OCR items） ----

def _item(txt, x=10, y=240, score=0.95):
    return (txt, [x, y, x + 100, y + 30], score)


def test_title_match_excludes_done_prefix_from_other_tasks():
    """追踪面板里的「完成抓鬼任务[新手任务]」（新手任务）不是抓鬼任务
    （2026-12-26 实机截图）：has_task_in/find_task 标题匹配排除
    「完成<标题>」，真抓鬼标题「抓鬼任务[日常任务]」仍命中。"""
    img_np = np.zeros((800, 1400, 3), dtype=np.uint8)
    newbie = [_item("完成抓鬼任务[新手任务]"),
              _item("完成7次捉鬼，便可以找钟馗领取奖励啦", y=270)]
    assert not task_tracker.has_task_in(newbie, img_np, "抓鬼任务")
    assert task_tracker.find_task(
        task_tracker.group_tasks(newbie), "抓鬼任务") is None
    # 其他任务内容行含「完成抓鬼任务」同样不算
    other_items = [_item("帮派任务[帮派任务]"), _item("完成抓鬼任务", y=270)]
    assert not task_tracker.has_task_in(other_items, img_np, "抓鬼任务")
    assert task_tracker.find_task(
        task_tracker.group_tasks(other_items), "抓鬼任务") is None
    # 真任务标题（带方括号徽标后缀）正常命中，不被排除规则误伤
    real = [_item("抓鬼任务[日常任务]"),
            _item("请前往大唐境内，捉拿恶鬼", y=270)]
    assert task_tracker.has_task_in(real, img_np, "抓鬼任务")
    assert task_tracker.find_task(
        task_tracker.group_tasks(real), "抓鬼任务") is not None


# ---- 标题形近字归一（轶↔铁，2026-11-10 玄枢轶闻领取校验实测） ----


# ---- 绿字判定 ----


# ---- 绿字点击定位（green_text_center） ----


def test_track_task_require_coord_refuses_subgoal_and_time_rows(monkeypatch):
    """require_coord：坐标行未检出时拒绝行级兜底点击（替身行/剩余时间
    行同为绿字也不点），直接失败等外层复读（2026-10-31 点错教训）。

    像素形态按 2026-10-31 实测截图：替身行亮绿+下划线、剩余时间行因
    OCR 框重叠沾到替身下划线绿色（3.2%）。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 25:145] = (0, 255, 0)     # 替身行文字（亮绿）
    img[287, 24:115] = (0, 255, 0)         # 替身行下划线
    items = [("五环[五环]", [14, 233, 100, 253], 0.99),
             ("24载的替身[1/5]", [19, 262, 139, 293], 0.90),
             ("剩余时间：00:58:03", [22, 286, 164, 306], 0.90)]
    clicks = []

    class FakeWin:
        def capture(self, force_activate=False):
            from PIL import Image
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(task_tracker.game_map, "ocr_regions",
                        lambda im, regions: (items, img))
    ok, info = task_tracker.track_task(FakeWin(), "五环", retries=0,
                                       fallback_keywords=["替身", "武痴"],
                                       pre_items=(items, img),
                                       require_coord=True)
    assert not ok and clicks == []  # 未点任何行
    # 对比：不要求坐标时旧路径会点子目标行（回归对照，锁定行为差异）
    clicks.clear()
    ok, info = task_tracker.track_task(FakeWin(), "五环", retries=0,
                                       fallback_keywords=["替身", "武痴"],
                                       pre_items=(items, img))
    assert ok and clicks  # 旧路径仍可兜底点击（其他任务不受影响）


def test_ocr_task_block_zoom_recovers_degraded_panel_text():
    """2026-12-10 实机退化帧（面板文字压明亮纹理）：区域引擎只读出
    链接行尾部碎片「7,160)李冰」、子目标行整行丢失；任务块 2x 放大
    重识别读全链接行与折行子目标行（OCR 真图回归，fixture 为实机
    任务块裁剪）。"""
    from pathlib import Path
    path = Path(__file__).resolve().parent / "fixtures" \
        / "wuhuan_tracker_degraded.png"
    img = Image.open(path).convert("RGB")
    img_np = np.asarray(img)
    h, w = img_np.shape[:2]
    items = task_tracker.ocr_task_block_zoom(img_np, fallback=(0, 0, w, h))
    joined = "".join(txt for txt, _r, _s in items)
    assert "去找" in joined   # 链接行主体（正常区域 OCR 只剩尾部碎片）
    assert "替身" in joined   # 折行子目标行（正常区域 OCR 整行丢失）
    rect = next(r for txt, r, _s in items if "去找" in txt)
    assert 0 <= rect[0] < rect[2] <= w and 0 <= rect[1] < rect[3] <= h


# ---- 面板差分门（共享组件；语义契约，六处调用点共用） ----

FAKE = [("任务标题", [10, 220, 120, 250], 0.99)]


def _make_frame(seed):
    arr = np.zeros((831, 1378, 3), dtype=np.uint8)
    arr[200:400, 0:200] = seed
    return Image.fromarray(arr)


def test_zoom_cache_reuses_by_panel_pixels_across_frames(monkeypatch):
    """面板任务块像素未变（TrackGate 复用面板 OCR 结论窗口内的新帧对象）
    复用同一次 2x OCR；面板像素变了才重新识别；日志统一只打一条
    （2026-12-18：漏检时每轮询重复 2x OCR 与双日志源重复打日志）。
    按像素而非 items 身份缓存——follow 每轮询合并新 items 列表。"""
    monkeypatch.setattr(task_tracker, "_ZOOM_CACHE_REF", None)
    monkeypatch.setattr(task_tracker, "_ZOOM_CACHE_ITEMS", [])
    monkeypatch.setattr(task_tracker, "_ZOOM_CACHE_REGION", None)
    monkeypatch.setattr(task_tracker, "_ZOOM_CACHE_CROP", None)
    monkeypatch.setattr(task_tracker, "_ZOOM_LOG_AT", 0.0)
    calls = []
    zitems = [("去找长安城东李冰", [20, 250, 200, 270], 1.0)]

    def fake_zoom(img_np):
        calls.append(1)
        return list(zitems)

    monkeypatch.setattr(task_tracker, "ocr_task_block_zoom", fake_zoom)
    monkeypatch.setattr(task_tracker, "task_block_region",
                        lambda img_np, fallback=None: (0, 0, 4, 4))
    logs = []
    monkeypatch.setattr(task_tracker, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    img1 = np.zeros((10, 10, 3), np.uint8)
    img2 = img1.copy()          # 新帧对象、面板像素相同 → 复用
    img3 = img1.copy()
    img3[1, 1] = 200            # 面板像素变化 → 重新 2x 识别
    assert task_tracker.ocr_task_block_zoom_cached(
        img1, log_prefix="[测试] ") == zitems
    assert task_tracker.ocr_task_block_zoom_cached(
        img2, log_prefix="[测试] ") == zitems
    assert calls == [1]
    # 同一帧对象重复调用走对象身份快路径，不重跑
    assert task_tracker.ocr_task_block_zoom_cached(
        img2, log_prefix="[测试] ") == zitems
    assert calls == [1]
    assert task_tracker.ocr_task_block_zoom_cached(
        img3, log_prefix="[测试] ") == zitems
    assert calls == [1, 1]
    # 日志在共享缓存内统一 10s 节流：两次真实 OCR 同秒只打一条
    assert len(logs) == 1 and "[测试] 追踪面板 OCR 漏检" in logs[0][0]


def test_gate_rate_cap_and_uncapped_claim_mode(monkeypatch):
    """节奏上限：2s 内像素变化也复用（世界像素/面板动画不击穿门）；
    领取校验用门（min_interval=0）：像素变化立即重开，检测不延迟；
    force=True（战斗结束强刷窗口）跳过节奏/像素门强制重 OCR；
    walk_skip：行走中不做周期 OCR，像素变也不重开（2026-12-04）。"""
    calls = {"n": 0}
    fake_now = [time.time()]

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    monkeypatch.setattr(time, "time", lambda: fake_now[0])
    gate = task_tracker.TrackGate()
    gate.ocr(_make_frame(10))
    fake_now[0] += 0.5  # 门区域变化（10→20），但距上次 OCR 仅 0.5s
    items2 = gate.ocr(_make_frame(20))
    assert calls["n"] == 1 and items2 == FAKE  # 节奏上限复用
    fake_now[0] += task_tracker.TRACK_GATE_MIN_INTERVAL + 0.5
    gate.ocr(_make_frame(20))  # 越过节奏上限且像素仍与上次 OCR 不同 → 新 OCR
    assert calls["n"] == 2
    gate2 = task_tracker.TrackGate(min_interval=0.0)
    gate2.ocr(_make_frame(10))
    fake_now[0] += 0.5
    gate2.ocr(_make_frame(20))  # 不限频：像素变化 → 立即新 OCR
    assert calls["n"] == 4
    gate3 = task_tracker.TrackGate()
    gate3.ocr(_make_frame(10))
    fake_now[0] += 0.5
    gate3.ocr(_make_frame(10), force=True)  # 强刷：同像素也在节奏内重读
    assert calls["n"] == 6
    gate4 = task_tracker.TrackGate(walk_skip=True)
    gate4.ocr(_make_frame(10), walking=True)
    assert calls["n"] == 7
    fake_now[0] += 0.5
    assert gate4.ocr(_make_frame(20), walking=True) == FAKE  # 行走中复用
    assert calls["n"] == 7
    fake_now[0] += 3.5  # 仍未到 5s 安全帧
    gate4.ocr(_make_frame(30), walking=True)
    assert calls["n"] == 7


# ---- 领取校验：新任务渲染判定（旧任务遗留面板时防误确认） ----

def _track_img_np():
    """面板区域假帧（黑底非绿，is_green_text 判定 False）。"""
    return np.zeros((800, 1400, 3), dtype=np.uint8)


def _old_task_items(first="前往火云戈壁使用显形镜查探"):
    return [_item("宝象迷情[除魔任务]"), _item(first, y=280)]


OLD_SIG = task_tracker.task_signature(
    task_tracker.group_tasks(_old_task_items())[0])


# ---- 追踪面板在场判定（renwuzhuizong.png 标题条模板） ----
class _PanelWin:
    def __init__(self, img=None):
        self.img = img

    def capture(self, force_activate=False):
        return self.img


def test_track_content_region_width_follows_template(monkeypatch):
    """内容区右缘=模板右缘+5，不按最小宽度放宽（用户 2026-12-05 规则）。

    实机标题条模板 rect (7,205,234,227)（227x22，模板宽即面板宽）时，
    旧实现 right=max(234+5, 7+300)=307 会把面板右侧的世界浮名「车夫/
    楚曲晚」（x275-326）扫进追踪 OCR，任务物品名读成「属性13的灵犀
    楚曲角」。宽度按模板限制后右缘 239，世界浮名在区域外。
    """
    monkeypatch.setattr(task_tracker, "_find_track_header",
                        lambda img_np: (7, 205, 234, 227))
    img_np = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert task_tracker.track_content_region(img_np) == (7, 227, 239, 557)


# ---- 面板缺席是否被其它大面板遮挡（背包/世界图/小地图） ----


# ---- has_task 面板缺席早退（fast_absent，2026-11-14） ----

def _fake_has_task_env(monkeypatch, region, occluded, found):
    """装配 has_task 的外部依赖，返回 OCR 调用记录。"""
    ocr_calls = []
    monkeypatch.setattr(task_tracker, "track_content_region",
                        lambda img_np, **k: region)
    monkeypatch.setattr(task_tracker, "panel_occluded",
                        lambda img, **k: occluded)
    monkeypatch.setattr(
        task_tracker.game_map, "ocr_region",
        lambda img, region=None: (ocr_calls.append(region),
                                  ([], None))[1])
    monkeypatch.setattr(task_tracker, "has_task_in",
                        lambda items, img_np, title, fallback=(): found)
    return ocr_calls


def test_has_task_fast_absent_skips_ocr_when_panel_missing(monkeypatch):
    """标题条未命中且无遮挡 → 直接 False，不触发区域 OCR。"""
    ocr_calls = _fake_has_task_env(monkeypatch, None, occluded=False,
                                   found=True)
    win = _PanelWin(Image.new("RGB", (100, 100)))
    assert task_tracker.has_task(win, "除魔任务",
                                 fast_absent=True) is False
    assert ocr_calls == []


# ---- has_task_frame（领取确认帧复用，2026-12-15） ----

