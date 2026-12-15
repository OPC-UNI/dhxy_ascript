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


def test_group_tasks_and_find():
    items = [_item("五环[五环]"), _item("去找大唐境内(358, 21)惯骗[1/5]", y=280)]
    tasks = task_tracker.group_tasks(items)
    task = task_tracker.find_task(tasks, "五环")
    assert task is not None
    assert task["title"] == "五环[五环]"
    assert task["text"] == "去找大唐境内(358, 21)惯骗[1/5]"
    assert task_tracker.find_task(tasks, "不存在的任务") is None


def test_group_tasks_ignores_dialog_region_lines():
    """x≥PANEL_MAX_X 的行（对话框区）不参与任务内容采集。"""
    items = [_item("客栈[客栈任务]"), _item("对话选项", x=500)]
    tasks = task_tracker.group_tasks(items)
    assert tasks[0]["lines"] == []


def test_group_tasks_count_fragment_not_title():
    """计数碎片行「1/51]」不得误判为标题行（五环边界教训）。"""
    items = [_item("1/51]"), _item("去找大唐境内(223, 21)武痴[1/5]", y=280)]
    tasks = task_tracker.group_tasks(items)
    assert len(tasks) == 0 or tasks[0]["title"] != "1/51]"


# ---- 标题形近字归一（轶↔铁，2026-11-10 玄枢轶闻领取校验实测） ----

def test_title_ocr_confusion_matches_xuanshu_task():
    """标题行被区域引擎读成「玄枢铁闻」时任务仍判定存在。

    2026-11-10 实测：「玄闻辨真[玄枢轶闻]」随裁剪几何被确定性读成
    「玄闻辨真[玄枢铁闻]」，has_task_in/find_task 全部失配——领取
    成功后校验判「未检测到任务」、主循环反复重新领取。
    """
    img = np.zeros((400, 400, 3), dtype=np.uint8)  # 全零帧：非绿字
    items = [_item("·玄闻辨真[玄枢铁闻]", x=14),
             _item("根据李玄启提供的线索，去长", x=16, y=250)]
    assert task_tracker.has_task_in(items, img, "玄枢轶闻")
    tasks = task_tracker.group_tasks(items)
    assert task_tracker.find_task(tasks, "玄枢轶闻") is tasks[0]


def test_title_ocr_confusion_no_false_positive():
    """归一不放大匹配：其它任务/无关文案仍不命中。"""
    img = np.zeros((400, 400, 3), dtype=np.uint8)
    items = [_item("五环[五环]"), _item("去找大唐境内(358, 21)惯骗[1/5]", y=280)]
    assert not task_tracker.has_task_in(items, img, "玄枢轶闻")
    tasks = task_tracker.group_tasks(items)
    assert task_tracker.find_task(tasks, "玄枢轶闻") is None


def test_task_signature_stable_and_ordered():
    task = {"title": "五环[五环]",
            "lines": [("去找大唐境内(358, 21)惯骗[1/5]", None, None)],
            "text": ""}
    sig = task_tracker.task_signature(task)
    assert sig == task_tracker.norm_text("五环[五环]|去找大唐境内(358, 21)惯骗[1/5]")
    assert task_tracker.task_signature(task) == sig  # 稳定


# ---- 绿字判定 ----

def test_is_green_text():
    img = np.zeros((60, 200, 3), dtype=np.uint8)
    img[10:40, 20:180] = (0, 186, 0)  # 绿字块（G 通道显著）
    rect = [20, 10, 180, 40]
    assert task_tracker.is_green_text(img, rect)
    img[10:40, 20:180] = (186, 30, 30)  # 红块
    assert not task_tracker.is_green_text(img, rect)


# ---- 绿字点击定位（green_text_center） ----

def test_green_text_center_tail_bottom_not_leaked_row():
    """框底漏入邻行绿字时点击不得被推落：行尾块列范围内取底部。

    客栈擂台 2026-10-28 实测失败帧：链接行框底 274、行尾「天」字底
    267，下方邻行「竺武士」顶笔画（y271-274, x26-35）漏入偏高的
    OCR 框，旧公式取整框最底绿色行得 (211,272)，落在「天」下方
    5px 空处点击失败（任务空转 ~2 分钟）。修正后取行尾块（天 +
    其 15px 下划线）列范围内底部上方 2px 得 (211,268)——与各成功
    点击（下划线路径 270-2）同高。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 204:219] = (0, 255, 0)    # 行尾「天」字（亮绿）
    img[270, 204:219] = (0, 255, 0)        # 天 字下划线（15px，短于 20px 检测阈值）
    img[271:275, 26:36] = (0, 255, 0)      # 邻行顶笔画漏入框内
    rect = [25, 250, 220, 275]
    cx, cy = task_tracker.green_text_center(img, rect)
    assert (cx, cy) == (211, 268)


def test_green_text_center_no_leak_stays_on_glyph():
    """无邻行漏入时（框底贴字底）点击落在行尾字本体上。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 204:219] = (0, 255, 0)    # 行尾「天」字（亮绿）
    rect = [25, 250, 220, 268]
    cx, cy = task_tracker.green_text_center(img, rect)
    assert (cx, cy) == (211, 265)


def test_green_text_center_underline_beyond_fragment_rect():
    """坐标碎片框不含行尾下划线时，右探 +60 仍点在下划线上。

    2026-10-31 五环实测：链接行被 OCR 拆碎，「(13，47)」碎片框
    x150-184，下划线在「情缘」文字下 x189-219、框右 5px 外——旧窗口
    （+4px）检不到即退化点碎片文字中点，点不中链接。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 155:180:4] = (0, 255, 0)  # 「(13，47)」文字（散碎笔画）
    img[270, 189:220] = (0, 255, 0)        # 行尾下划线（31px 实线）
    rect = [150, 249, 184, 276]
    cx, cy = task_tracker.green_text_center(img, rect)
    assert (cx, cy) == (204, 268)
    assert task_tracker.has_underline(img, rect)


def test_track_task_dialog_line_must_not_hijack_anchor(monkeypatch):
    """对话框故事行含任务名不得成为锚点：2026-11-06 玄枢轶闻实测——
    对话推进后对话框仍在场、面板标题行 OCR 抖动未检出，裸文案兜底
    命中对话框故事行（含「玄枢轶闻」，x≈250），内容采集落入对话框，
    NPC 收尾台词被当面板绿字点击 (261,260)（正确 (91,268)），点击
    无效任务卡死至人工重启。锚点必须落在标题列（x<ANCHOR_MAX_X），
    找不到标题即失败等重试，绝不点对话框文案。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 250:560:8] = (0, 255, 0)   # 对话框故事/收尾行（绿字笔画）
    items = [("少侠可愿接受玄枢轶闻的考验？", [250, 240, 580, 267], 0.95),
             ("再去找徐卿卿接受他的考验。", [250, 260, 580, 287], 0.95)]
    clicks = []

    class FakeWin:
        def capture(self, force_activate=False):
            from PIL import Image
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(task_tracker.game_map, "ocr_regions",
                        lambda im, regions: (items, img))
    ok, info = task_tracker.track_task(FakeWin(), "玄枢轶闻", retries=0,
                                       pre_items=(items, img))
    assert not ok and clicks == []  # 标题列无锚点：失败等待重试，不点对话框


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


def test_track_task_require_coord_clicks_coord_line_underline(monkeypatch):
    """require_coord：坐标行检出时正常点击其下划线。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    # 文字用散碎笔画像（实线整块会被下划线检测误抓——真实文字笔画
    # 连排 ≤13px，下划线检测按 ≥20px 实线区分）
    img[255:268, 25:145:8] = (0, 255, 0)   # 替身行文字（亮绿笔画）
    img[287, 24:115] = (0, 255, 0)         # 替身行下划线
    img[255:268, 60:215:8] = (0, 255, 0)   # 链接行文字（亮绿笔画）
    img[270, 189:220] = (0, 255, 0)        # 链接行下划线
    items = [("五环[五环]", [14, 233, 100, 253], 0.99),
             ("去找大雁塔二层(13，47)情缘", [20, 249, 224, 276], 0.96),
             ("24载的替身[1/5]", [19, 262, 139, 293], 0.90)]
    clicks = []

    class FakeWin:
        def capture(self, force_activate=False):
            from PIL import Image
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    ok, info = task_tracker.track_task(FakeWin(), "五环", retries=0,
                                       fallback_keywords=["替身", "武痴"],
                                       pre_items=(items, img),
                                       require_coord=True)
    assert ok and clicks == [(204, 268)]  # 链接下划线上方 2px


def test_track_task_link_line_missed_by_ocr_uses_underline(monkeypatch):
    """链接行被区域 OCR 整行漏读时按像素下划线定位（2026-12-04 实机）。

    300环「贵人相助」实测：快引擎只读到括号内的绿字召唤兽名（合并框
    「宝（猴宝宝、」+「宝宝）并将其带回给主人」，链接行下划线被吞进
    首框顶部），带下划线的「到五指山…」整行缺失——旧行级选择点中
    「宝（猴宝宝、」非链接绿字 @ (73,275)，人物不起步，寻路停滞看门狗
    每 15s 重复补点同一点。修复后内容区像素扫描命中 45px 下划线，
    按 green_text_center 约定点击段中心、下划线上方 2px。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[263, 46:91] = (0, 255, 0)          # 漏读链接行下划线（45px 实线）
    img[262:280, 31:110:8] = (0, 255, 0)   # 括号内绿字（散碎笔画 ≤13px）
    img[275:301, 54:227:8] = (0, 255, 0)
    items = [("相助[江湖历练任务]", [55, 223, 198, 247], 0.99),
             ("宝（猴宝宝、", [31, 262, 110, 280], 0.94),
             ("宝宝）并将其带回给主人", [54, 275, 227, 301], 0.97)]
    clicks = []

    class FakeWin:
        def capture(self, force_activate=False):
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    ok, info = task_tracker.track_task(FakeWin(), "江湖历练任务", retries=0,
                                       pre_items=(items, img))
    assert ok and clicks == [(68, 261)]


def test_track_task_missing_link_evidence_enhanced_recover(monkeypatch):
    """绿字存在但无链接证据时，增强二次识别找回被漏读的链接行。

    2026-12-04 实证：同帧区域快引擎漏读带下划线的链接行，3x 对比度
    增强后可读全。行级兜底在「有绿字但没有下划线/坐标证据」时触发
    增强重识别一次，用完整行集重走锚点/内容/绿字选择。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[252:270, 31:110:8] = (0, 255, 0)   # 正文绿字（散碎笔画）
    img[268:290, 54:227:8] = (0, 255, 0)
    # 被漏读的链接行在正文下方：文字 + 45px 下划线（正文框底 +8px
    # 的像素下划线扫描窗口够不到，只有增强行集才带出该行）
    img[294:311, 28:229:8] = (0, 255, 0)
    img[314, 46:91] = (0, 255, 0)
    normal = [("相助[江湖历练任务]", [55, 223, 198, 247], 0.99),
              ("宝（猴宝宝、", [31, 252, 110, 270], 0.94),
              ("宝宝）并将其带回给主人", [54, 268, 227, 290], 0.97)]
    enhanced = normal + [("到五指山抓回出逃的召唤兽宝",
                          [28, 294, 229, 312], 0.99)]
    clicks, calls = [], []

    class FakeWin:
        def capture(self, force_activate=False):
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(task_tracker, "ocr_track_enhanced",
                        lambda img_np, title_rect=None:
                        calls.append(title_rect) or enhanced)
    ok, info = task_tracker.track_task(FakeWin(), "江湖历练任务", retries=2,
                                       pre_items=(normal, img))
    assert ok
    assert calls == [[55, 223, 198, 247]]  # 增强一次，标题条透传贴回原帧
    assert clicks == [(68, 312)]           # 链接行下划线上方 2px


def test_track_task_missing_link_evidence_no_gain_falls_back(monkeypatch):
    """增强重识别没有新行：只增强一次，仍退回原行级点击（不空转）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[252:270, 31:110:8] = (0, 255, 0)
    img[268:290, 54:227:8] = (0, 255, 0)
    items = [("相助[江湖历练任务]", [55, 223, 198, 247], 0.99),
             ("宝（猴宝宝、", [31, 252, 110, 270], 0.94),
             ("宝宝）并将其带回给主人", [54, 268, 227, 290], 0.97)]
    clicks, calls = [], []

    class FakeWin:
        def capture(self, force_activate=False):
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(task_tracker, "ocr_track_enhanced",
                        lambda img_np, title_rect=None:
                        calls.append(title_rect) or items)
    ok, info = task_tracker.track_task(FakeWin(), "江湖历练任务", retries=2,
                                       pre_items=(items, img))
    assert ok and len(calls) == 1  # 每次跟踪至多增强一次
    assert len(clicks) == 1        # 退回原行级选择（正文绿字行之一）
    x, y = clicks[0]
    assert (31 <= x <= 110 and 252 <= y <= 270) \
        or (54 <= x <= 227 and 268 <= y <= 290)


def test_track_task_require_coord_enhanced_recovers_link(monkeypatch):
    """require_coord 坐标行漏读时，增强二次识别找回链接行后正常点击。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 25:145:8] = (0, 255, 0)   # 替身行文字
    img[287, 24:115] = (0, 255, 0)         # 替身行下划线
    img[255:268, 60:215:8] = (0, 255, 0)   # 链接行文字
    img[270, 189:220] = (0, 255, 0)        # 链接行下划线
    normal = [("五环[五环]", [14, 233, 100, 253], 0.99),
              ("24载的替身[1/5]", [19, 262, 139, 293], 0.90)]
    enhanced = normal + [("去找大雁塔二层(13，47)情缘",
                          [20, 249, 224, 276], 0.96)]
    clicks, calls = [], []

    class FakeWin:
        def capture(self, force_activate=False):
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(task_tracker, "ocr_track_enhanced",
                        lambda img_np, title_rect=None:
                        calls.append(title_rect) or enhanced)
    ok, info = task_tracker.track_task(FakeWin(), "五环", retries=2,
                                       pre_items=(normal, img),
                                       require_coord=True)
    assert ok and len(calls) == 1
    assert clicks == [(204, 268)]  # 链接下划线上方 2px（同正常坐标路径）


def test_track_task_link_evidence_present_skips_enhanced(monkeypatch):
    """正常帧已有下划线链接证据：不触发增强二次识别（零额外开销）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 60:215:8] = (0, 255, 0)
    img[270, 189:220] = (0, 255, 0)
    items = [("五环[五环]", [14, 233, 100, 253], 0.99),
             ("去找大雁塔二层(13，47)情缘", [20, 249, 224, 276], 0.96)]
    clicks = []

    class FakeWin:
        def capture(self, force_activate=False):
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))

    def no_enh(*a, **k):
        raise AssertionError("有下划线证据时不应增强重识别")

    monkeypatch.setattr(task_tracker, "ocr_track_enhanced", no_enh)
    ok, info = task_tracker.track_task(FakeWin(), "五环", retries=0,
                                       pre_items=(items, img))
    assert ok and clicks == [(204, 268)]


def test_track_task_low_contrast_enhanced_fallback(monkeypatch):
    """正常 OCR 漏行无绿字时，增强重识别补偿把绿字链接行找回。

    2026-11-08 玄枢轶闻实测：面板第二行（绿色链接「高老先生」）压在
    明亮背景上整行漏检，内容采集只剩首行且绿字 0.7% < 1%，连续 14 轮
    「任务内容中未找到绿色文案」；同一帧 3x 对比度增强后整行检出
    （绿字 4.24%、下划线命中）。补偿帧必须走同一套锚点/内容/绿字
    判定，点击绿字链接下划线上方 2px。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    # 第二行绿字（散碎笔画）与下划线：仅增强帧 OCR 检出该行。
    # 绿字顶须低于首行 OCR 框底（实测首行框底 275、绿字顶 278），
    # 否则首行框沾绿会被误判为绿字行抢走点击
    img[276:286, 60:215:4] = (0, 255, 0)
    img[290, 60:210] = (0, 255, 0)
    normal = [("玄闻辨真[玄枢轶闻]", [14, 230, 160, 255], 0.99),
              ("根据李玄启提供的线索，去大", [18, 249, 223, 275], 0.99)]
    enhanced = normal + [("唐边境找高老先生了解玄石之", [14, 265, 224, 296], 0.98)]
    clicks = []

    class FakeWin:
        def capture(self, force_activate=False):
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(task_tracker, "ocr_follow",
                        lambda im: (normal, np.asarray(im)))
    passed = {}

    def fake_enhanced(img_np, title_rect=None):
        # 2026-11-09：增强会扭曲标题字形（轶→铁），锚点矩形必须透传
        # 供 ocr_track_enhanced 贴回标题条原帧像素
        passed["title_rect"] = title_rect
        return enhanced

    monkeypatch.setattr(task_tracker, "ocr_track_enhanced", fake_enhanced)
    ok, info = task_tracker.track_task(FakeWin(), "玄枢轶闻", retries=4,
                                       pre_items=(normal, img))
    assert ok and clicks == [(135, 288)]  # 链接下划线上方 2px
    assert passed.get("title_rect") == [14, 230, 160, 255]


def test_track_task_enhanced_title_truncated_uses_anchor_row(monkeypatch):
    """增强帧标题被截断（title_key 不匹配）时按同帧锚点行位继续采集。

    2026-12-10 玄枢轶闻实测：贴回标题条后增强帧只读出截断标题
    「玄闻辨真[玄」，锚点文案匹配失败 → 补偿结果整份丢弃，track_task
    连续失败 8 分钟（白字内容行只有增强帧读得出，正常帧内容 0 行）。
    补偿帧与正常帧同源，按锚点矩形同行即可找到锚点行继续采集。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[276:286, 60:215:4] = (0, 255, 0)   # 内容行绿字（仅增强帧检出）
    img[290, 60:210] = (0, 255, 0)         # 内容行下划线
    normal = [("玄闻辨真[玄枢轶闻]", [14, 230, 160, 255], 0.99)]
    enhanced = [("玄闻辨真[玄", [15, 231, 112, 252], 0.99),
                ("根据李玄启提供的线索，去大", [18, 249, 223, 275], 0.99),
                ("唐边境找高老先生了解玄石之", [14, 265, 224, 296], 0.98)]
    clicks = []

    class FakeWin:
        def capture(self, force_activate=False):
            return Image.fromarray(img)

    monkeypatch.setattr(task_tracker, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(task_tracker, "ocr_follow",
                        lambda im: (normal, np.asarray(im)))
    monkeypatch.setattr(task_tracker, "ocr_track_enhanced",
                        lambda img_np, title_rect=None: enhanced)
    ok, info = task_tracker.track_task(FakeWin(), "玄枢轶闻", retries=2,
                                       pre_items=(normal, img))
    assert ok, info
    assert clicks == [(135, 288)]  # 同正常补偿路径的点击点


def test_ocr_track_enhanced_maps_full_frame_rects(monkeypatch):
    """补偿 OCR 只增强面板裁剪，rect 映射回全帧坐标（绿字判定同源）。"""
    img_np = np.zeros((831, 1378, 3), dtype=np.uint8)
    seen = {}

    def fake_ocr_region(im, region):
        seen["size"] = im.size
        seen["region"] = region
        return [("行", [0, 0, 10, 10], 0.9)], None

    monkeypatch.setattr(game_map, "ocr_region", fake_ocr_region)
    monkeypatch.setattr(task_tracker, "track_content_region",
                        lambda *a, **k: (100, 200, 400, 500))
    items = task_tracker.ocr_track_enhanced(img_np)
    assert seen["size"] == (300, 300) and seen["region"] == (0, 0, 300, 300)
    assert items == [("行", [100, 200, 110, 210], 0.9)]


def test_ocr_track_enhanced_title_strip_paste_back(monkeypatch):
    """title_rect 给定：标题条贴回原帧像素，其余区域仍为增强像素。

    2026-11-09 玄枢轶闻：3x 增强把「玄枢轶闻」确定性误读成「玄枢铁闻」，
    锚点判定失败、增强结果被整体丢弃；标题条须保持原帧像素。
    """
    img_np = np.zeros((831, 1378, 3), dtype=np.uint8)
    img_np[:, :, 0] = 40  # 均匀低对比度底色，增强后必然变色
    seen = {}

    def fake_ocr_region(im, region):
        arr = np.asarray(im)
        crop = img_np[200:500, 100:400]
        seen["title_strip_original"] = bool(
            (arr[31:56, 10:66] == crop[31:56, 10:66]).all())
        seen["content_enhanced"] = bool((arr[100:150, 10:66]
                                         != crop[100:150, 10:66]).any())
        return [("行", [0, 0, 10, 10], 0.9)], None

    monkeypatch.setattr(game_map, "ocr_region", fake_ocr_region)
    monkeypatch.setattr(task_tracker, "track_content_region",
                        lambda *a, **k: (100, 200, 400, 500))
    # 标题锚点矩形（全帧坐标），映射到裁剪 (10,31)-(70,56)
    task_tracker.ocr_track_enhanced(img_np, title_rect=[110, 231, 170, 256])
    assert seen["title_strip_original"]
    assert seen["content_enhanced"]
    # 不传 title_rect：整体增强（旧行为）
    seen.clear()
    task_tracker.ocr_track_enhanced(img_np)
    assert not seen.get("title_strip_original")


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


def test_keyword_fallback_require_coord_filters_subgoal_line():
    """关键词兜底 + require_coord：子目标行（含关键词但无坐标）不候选。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 25:145:4] = (0, 255, 0)   # 替身行文字（亮绿，框内）
    img[305:318, 60:215:4] = (0, 255, 0)   # 武痴链接行文字（亮绿，框内）
    items = [("24载的替身[1/5]", [19, 262, 139, 293], 0.90),
             ("去找大唐境内(223,21)武痴[1/5]", [20, 300, 260, 327], 0.95)]
    fb = task_tracker._keyword_fallback(items, img, ["替身", "武痴"], None,
                                        require_coord=True)
    assert fb is not None and "武痴" in fb[0]  # 只中链接行
    fb = task_tracker._keyword_fallback(items, img, ["替身", "武痴"], None)
    assert fb is not None and "替身" in fb[0]  # 不要求坐标时仍按首行命中


# ---- 面板差分门（共享组件；语义契约，六处调用点共用） ----

FAKE = [("任务标题", [10, 220, 120, 250], 0.99)]


def _make_frame(seed):
    arr = np.zeros((831, 1378, 3), dtype=np.uint8)
    arr[200:400, 0:200] = seed
    return Image.fromarray(arr)


def test_gate_ocr_and_reuse(monkeypatch):
    calls = {"n": 0}

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    gate = task_tracker.TrackGate()
    items = gate.ocr(_make_frame(10))
    assert calls["n"] == 1 and items == FAKE
    items2 = gate.ocr(_make_frame(10))
    assert calls["n"] == 1 and items2 is items  # 复用同一对象（extras 帧缓存键 id(items) 契约）


def test_gate_reopens_on_change_after_interval(monkeypatch):
    calls = {"n": 0}
    fake_now = [time.time()]

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    monkeypatch.setattr(time, "time", lambda: fake_now[0])
    gate = task_tracker.TrackGate()
    gate.ocr(_make_frame(10))
    gate.ocr(_make_frame(10))
    assert calls["n"] == 1
    fake_now[0] += task_tracker.TRACK_GATE_MIN_INTERVAL + 0.5  # 越过节奏上限
    gate.ocr(_make_frame(20))  # 门区域变化 + 距上次 OCR 超 2s → 重新 OCR
    assert calls["n"] == 2


def test_gate_rate_cap_reuses_despite_change(monkeypatch):
    """节奏上限：2s 内像素变化也复用（世界像素/面板动画不击穿门）。"""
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


def test_gate_uncapped_claim_mode(monkeypatch):
    """领取校验用门（min_interval=0）：像素变化立即重开，检测不延迟。"""
    calls = {"n": 0}
    fake_now = [time.time()]

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    monkeypatch.setattr(time, "time", lambda: fake_now[0])
    gate = task_tracker.TrackGate(min_interval=0.0)
    gate.ocr(_make_frame(10))
    fake_now[0] += 0.5
    gate.ocr(_make_frame(20))  # 不限频：像素变化 → 立即新 OCR
    assert calls["n"] == 2


def test_gate_5s_fallback(monkeypatch):
    calls = {"n": 0}
    fake_now = [time.time() + 6.0]

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    monkeypatch.setattr(time, "time", lambda: fake_now[0])
    try:
        gate = task_tracker.TrackGate()
        gate.ocr(_make_frame(10))   # 假时钟 t=+6：首调 OCR
        fake_now[0] += 6.0           # 假时钟前进 6s（越过节奏上限）
        gate.ocr(_make_frame(10))    # 门相同但距上次 OCR 6s > 5s → 强制 OCR
        assert calls["n"] == 2
    finally:
        monkeypatch.setattr(time, "time", time.time)


def test_gate_skip_when_absent_saves_ocr(monkeypatch):
    """skip_when_absent：标题条模板缺席直接返回空，不 OCR（省 ~0.9s）。

    2026-11-25 修罗手动寻路：快捷寻路次数用尽后追踪面板缺席，领取
    校验每轮两次面板 OCR 白付。面板恢复（模板下一帧命中）必须恢复
    正常 OCR——空结论不得被门缓存复用。
    """
    calls = {"n": 0}

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    monkeypatch.setattr(task_tracker, "track_content_region",
                        lambda img_np: None)
    gate = task_tracker.TrackGate(min_interval=0.0)
    assert gate.ocr(_make_frame(10), skip_when_absent=True) == []
    assert calls["n"] == 0
    # 面板恢复：下一帧模板命中 → 正常 OCR（空结论不被复用）
    monkeypatch.setattr(task_tracker, "track_content_region",
                        lambda img_np: (0, 200, 400, 300))
    assert gate.ocr(_make_frame(10), skip_when_absent=True) == FAKE
    assert calls["n"] == 1


def test_gate_default_absent_still_ocrs(monkeypatch):
    """默认语义不变：模板缺席回退静态区域 OCR（follow 等调用方依赖）。"""
    calls = {"n": 0}

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    monkeypatch.setattr(task_tracker, "track_content_region",
                        lambda img_np: None)
    gate = task_tracker.TrackGate(min_interval=0.0)
    assert gate.ocr(_make_frame(10)) == FAKE
    assert calls["n"] == 1


def test_gate_region_shape_change_no_crash(monkeypatch):
    """门区域随面板拖动变化（贴屏幕底部裁剪变矮）时不得崩溃。

    实测 2026-11-08 修罗：面板拖到底部后门区 (200,200,3) → (136,200,3)，
    未比形状直接逐像素比较触发 numpy 广播异常，任务线程崩溃。
    """
    calls = {"n": 0}

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    regions = [None, (214, 695, 514, 831)]  # 第二帧：模板命中在屏幕底部

    def fake_region(img_np, **kwargs):
        return regions.pop(0) if regions else (214, 695, 514, 831)

    monkeypatch.setattr(task_tracker, "track_content_region", fake_region)
    gate = task_tracker.TrackGate(min_interval=0.0)
    gate.ocr(_make_frame(10))   # 首帧模板未命中 → 静态兜底，门区 200x200
    gate.ocr(_make_frame(10))   # 次帧门区形状 136x200：视为变化，全量 OCR
    assert calls["n"] == 2


def test_gate_paste_track_fresh_pixels():
    gate = task_tracker.TrackGate()
    f = _make_frame(30)
    img_np = np.zeros_like(np.asarray(f))
    gate.paste_track(f, img_np)
    l, t, r, b = task_tracker.TRACK_REGION
    assert (img_np[t:b, l:r] == np.asarray(f)[t:b, l:r]).all()
    assert (img_np[b:, :] == 0).all() and (img_np[:t, :] == 0).all()


def _walk_gate_ocrs(monkeypatch):
    """walk_skip 门的 OCR 计数与假时钟（行走门测试共用）。"""
    calls = {"n": 0}
    fake_now = [time.time()]

    def fake(img, region=None):
        calls["n"] += 1
        return list(FAKE), np.zeros_like(np.asarray(img))

    monkeypatch.setattr(game_map, "ocr_region", fake)
    monkeypatch.setattr(time, "time", lambda: fake_now[0])
    return calls, fake_now


def test_gate_walk_skip_no_periodic_ocr(monkeypatch):
    """行走中不做周期面板 OCR：像素变（倒计时逐秒刷新）也不重开。

    2026-12-04 用户方案：五环追踪面板倒计时行逐秒变化击穿像素门，
    行走期实际退化成 2s 一次面板 OCR 空转（224ms/次）。
    """
    calls, now = _walk_gate_ocrs(monkeypatch)
    gate = task_tracker.TrackGate(walk_skip=True)
    gate.ocr(_make_frame(10), walking=True)   # 首调 OCR
    assert calls["n"] == 1
    now[0] += 0.5
    items = gate.ocr(_make_frame(20), walking=True)  # 行走中：复用
    assert calls["n"] == 1 and items == FAKE
    now[0] += 3.5                             # 仍未到 5s 安全帧
    gate.ocr(_make_frame(30), walking=True)
    assert calls["n"] == 1


def test_gate_walk_skip_safety_refresh(monkeypatch):
    """行走中保留 MAX_SKIP 安全帧：超 5s 强制刷新一次（兜底不丢）。"""
    calls, now = _walk_gate_ocrs(monkeypatch)
    gate = task_tracker.TrackGate(walk_skip=True)
    gate.ocr(_make_frame(10), walking=True)
    now[0] += 0.5
    gate.ocr(_make_frame(20), walking=True)   # 进入行走门
    assert calls["n"] == 1
    now[0] += task_tracker.TRACK_GATE_MAX_SKIP + 0.5
    gate.ocr(_make_frame(30), walking=True)   # 越过安全帧 → 全量 OCR
    assert calls["n"] == 2


def test_gate_walk_to_stand_forces_refresh(monkeypatch):
    """行走→站定首帧强制刷新（不吃 min_interval，到达推进立即检出）。"""
    calls, now = _walk_gate_ocrs(monkeypatch)
    gate = task_tracker.TrackGate(walk_skip=True)
    gate.ocr(_make_frame(10), walking=True)
    now[0] += 0.5
    gate.ocr(_make_frame(20), walking=True)   # 进入行走门（复用）
    assert calls["n"] == 1
    now[0] += 0.5                             # 距上次 OCR 仅 1s < 2s 节奏上限
    gate.ocr(_make_frame(20), walking=False)  # 站定 → 强制刷新
    assert calls["n"] == 2


def test_gate_walk_skip_off_by_default(monkeypatch):
    """默认门不感知 walking：未开启 walk_skip 的调用方行为不变。"""
    calls, now = _walk_gate_ocrs(monkeypatch)
    gate = task_tracker.TrackGate()
    gate.ocr(_make_frame(10), walking=True)
    now[0] += 0.5
    gate.ocr(_make_frame(20), walking=True)   # 节奏上限内复用
    assert calls["n"] == 1
    now[0] += task_tracker.TRACK_GATE_MIN_INTERVAL + 0.5
    gate.ocr(_make_frame(20), walking=True)   # 越过节奏上限 + 像素变化 → OCR
    assert calls["n"] == 2


# ---- 领取校验：新任务渲染判定（旧任务遗留面板时防误确认） ----

def _track_img_np():
    """面板区域假帧（黑底非绿，is_green_text 判定 False）。"""
    return np.zeros((800, 1400, 3), dtype=np.uint8)


def _old_task_items(first="前往火云戈壁使用显形镜查探"):
    return [_item("宝象迷情[除魔任务]"), _item(first, y=280)]


OLD_SIG = task_tracker.task_signature(
    task_tracker.group_tasks(_old_task_items())[0])


def test_task_signature_in():
    sig = task_tracker.task_signature_in(_old_task_items(), "除魔任务")
    assert sig == OLD_SIG
    assert task_tracker.task_signature_in([_item("对话选项")], "除魔任务") is None


def test_has_new_task_in_no_task():
    assert not task_tracker.has_new_task_in([_item("对话选项")], _track_img_np(),
                                            "除魔任务", (), OLD_SIG)


def test_has_new_task_in_pre_sig_none_confirms_on_appear():
    # 领取前无任务（常规路径）：出现即确认，兼容旧语义
    assert task_tracker.has_new_task_in(_old_task_items(), _track_img_np(),
                                        "除魔任务", (), None)


def test_has_new_task_in_stale_same_sig_waits():
    # 旧任务遗留面板：签名未变（仍是旧任务）→ 不确认，等新任务渲染
    assert not task_tracker.has_new_task_in(_old_task_items(), _track_img_np(),
                                            "除魔任务", (), OLD_SIG)


def test_has_new_task_in_new_sig_confirms():
    # 新任务渲染：标题与首行都变 → 确认
    items = [_item("三藏逢魔[除魔任务]"),
             _item("义士速赶至莲花洞处消灭魔尊", y=280)]
    assert task_tracker.has_new_task_in(items, _track_img_np(),
                                        "除魔任务", (), OLD_SIG)


def test_has_new_task_in_similar_sig_filtered():
    # 单字 OCR 抖动（相似度 ≥0.8）不确认——与 follow_task 同口径
    items = _old_task_items(first="前往火云戈壁使用显形镜探查")
    assert not task_tracker.has_new_task_in(items, _track_img_np(),
                                            "除魔任务", (), OLD_SIG)


# ---- 追踪面板在场判定（renwuzhuizong.png 标题条模板） ----
class _PanelWin:
    def __init__(self, img=None):
        self.img = img

    def capture(self, force_activate=False):
        return self.img


def test_panel_visible_false_when_header_missing(monkeypatch):
    """标题条未命中（面板关闭/折叠）→ False；截图失败同样按不可见。"""
    monkeypatch.setattr(task_tracker, "track_content_region",
                        lambda img_np, **k: None)
    img = Image.new("RGB", (100, 100))
    assert task_tracker.panel_visible(img=img) is False
    assert task_tracker.panel_visible(win=_PanelWin(img)) is False
    assert task_tracker.panel_visible(win=_PanelWin(None)) is False


def test_panel_visible_true_when_header_found(monkeypatch):
    monkeypatch.setattr(task_tracker, "track_content_region",
                        lambda img_np, **k: (0, 227, 300, 557))
    assert task_tracker.panel_visible(
        img=Image.new("RGB", (100, 100))) is True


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

def test_panel_occluded_none(monkeypatch):
    """三个遮挡模板都未命中 → 不遮挡。"""
    calls = []
    monkeypatch.setattr(task_tracker.game_map, "match_frame_np",
                        lambda img, icon, **k: calls.append(icon) or None)
    assert task_tracker.panel_occluded(
        Image.new("RGB", (100, 100))) is False
    assert len(calls) == 3  # 仅背包/世界地图/小地图


def test_panel_occluded_bag(monkeypatch):
    """背包标志模板命中 → 判遮挡。"""
    monkeypatch.setattr(task_tracker.game_map, "match_frame_np",
                        lambda img, icon, **k: (1, 1) if "bag_box" in icon
                        else None)
    assert task_tracker.panel_occluded(
        Image.new("RGB", (100, 100))) is True


def test_panel_occluded_team_only_when_requested(monkeypatch):
    """队伍面板检查只在 include_team=True（组号模式）时执行。"""
    import src.device.team as team_mod
    calls = []
    monkeypatch.setattr(task_tracker.game_map, "match_frame_np",
                        lambda img, icon, **k: None)
    monkeypatch.setattr(team_mod, "panel_visible_in",
                        lambda img: calls.append(1) or True)
    img = Image.new("RGB", (100, 100))
    assert task_tracker.panel_occluded(img) is False
    assert calls == []
    assert task_tracker.panel_occluded(img, include_team=True) is True
    assert calls == [1]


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


def test_has_task_fast_absent_occluded_falls_back_to_ocr(monkeypatch):
    """标题条未命中但存在遮挡 → 回退静态区域 OCR（不判无任务）。"""
    ocr_calls = _fake_has_task_env(monkeypatch, None, occluded=True,
                                   found=True)
    win = _PanelWin(Image.new("RGB", (100, 100)))
    assert task_tracker.has_task(win, "除魔任务",
                                 fast_absent=True) is True
    assert ocr_calls == [task_tracker.TRACK_REGION]


def test_has_task_default_keeps_ocr_when_panel_missing(monkeypatch):
    """默认 fast_absent=False：面板缺席仍走 OCR（原语义不变）。"""
    ocr_calls = _fake_has_task_env(monkeypatch, None, occluded=False,
                                   found=False)
    win = _PanelWin(Image.new("RGB", (100, 100)))
    assert task_tracker.has_task(win, "除魔任务") is False
    assert ocr_calls == [task_tracker.TRACK_REGION]


def test_has_task_panel_present_uses_dynamic_region(monkeypatch):
    """模板命中：照常 OCR 动态内容区，fast_absent 不改变在场路径。"""
    ocr_calls = _fake_has_task_env(monkeypatch, (0, 227, 300, 557),
                                   occluded=False, found=True)
    monkeypatch.setattr(task_tracker, "panel_occluded",
                        lambda img, **k: pytest.fail("模板命中不应查遮挡"))
    win = _PanelWin(Image.new("RGB", (100, 100)))
    assert task_tracker.has_task(win, "除魔任务",
                                 fast_absent=True) is True
    assert ocr_calls == [(0, 227, 300, 557)]


# ---- has_task_frame（领取确认帧复用，2026-12-15） ----

def test_has_task_frame_returns_ocr_follow_frame(monkeypatch):
    """命中时返回 ocr_follow 同源帧 (items, img_np) 供 follow 首轮复用；
    截图失败返回 (False, None, None) 且不触发 OCR。"""
    items = [_item("除魔任务[除魔任务]")]
    img_np = object()
    calls = []
    monkeypatch.setattr(
        task_tracker, "ocr_follow",
        lambda img: (calls.append(img), (items, img_np))[1])
    monkeypatch.setattr(task_tracker, "has_task_in",
                        lambda it, np_, title, fallback=(): it is items)
    img = Image.new("RGB", (100, 100))
    assert task_tracker.has_task_frame(_PanelWin(img), "除魔任务") == \
        (True, items, img_np)
    assert calls == [img]
    calls.clear()
    assert task_tracker.has_task_frame(_PanelWin(None), "除魔任务") == \
        (False, None, None)
    assert calls == []
