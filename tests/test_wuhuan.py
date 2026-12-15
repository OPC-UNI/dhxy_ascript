"""wuhuan.py：五环文本签名键（_wuhuan_text_key）归一稳定性与链接行
精确定位（_wuhuan_link_picker）。"""
from difflib import SequenceMatcher

import numpy as np

from src.device import items as item_catalog
from src.device import task_tracker
from src.tasks import wuhuan


def _make(rows):
    """合成 OCR items：[(txt, [x0, y0, x1, y1], score), ...]。"""
    return [(t, [x0, y0, x1, y1], 0.95) for t, x0, y0, x1, y1 in rows]


# 2026-10-31 实测日志中的链接行 OCR 变体（同一视觉行「去找大雁塔二层
# (13，47)情缘」被区域 OCR 以不同方式拆分/合并，签名随之翻转、每 2s
# 重复点击 22 轮）
_A = _make([  # 拆分成「去找大雁塔二」+「情缘」
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大雁塔二", 20, 249, 150, 276),
    ("情缘", 180, 249, 224, 276),
    ("24载的替身[1/5]", 19, 262, 139, 293),
    ("剩余时间：00:59:41", 22, 286, 164, 306),
])
_B = _make([  # 拆分成「47情缘」+「去找大雁塔二」（括号丢失变体）
    ("五环[五环]", 14, 233, 100, 253),
    ("47情缘", 150, 249, 224, 276),
    ("去找大雁塔二", 20, 249, 150, 276),
    ("24载的替身[1/5]", 19, 262, 139, 293),
])
_C = _make([  # 整行合并且坐标读成 1347 混入文案
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大雁塔二层1347情缘", 20, 249, 224, 276),
    ("24载的替身[1/5]", 19, 262, 139, 293),
])
_D = _make([  # 拆分成「去找大雁塔二」+「(13，47)情缘」
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大雁塔二", 20, 249, 150, 276),
    ("(13，47)情缘", 150, 249, 224, 276),
])
_E = _make([  # 场景玩家名随走动混入面板区域（签名污染实测形态）
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大雁塔二", 20, 249, 150, 276),
    ("(13，47)情缘", 150, 249, 224, 276),
    ("日行千里", 30, 340, 140, 360),
    ("老谭酸菜面", 30, 365, 160, 385),
    ("醉饮江天", 30, 390, 160, 410),
])
_F = _make([  # 链接行整个漏检（仅标题+替身行）
    ("五环[五环]", 14, 233, 100, 253),
    ("24载的替身[1/5]", 19, 262, 139, 293),
])
_G = _make([  # 真实推进：换到下一个子目标
    ("五环[五环]", 14, 233, 100, 253),
    ("去找大唐边境(193,144)惯骗[3/5]", 20, 249, 260, 276),
])


def _sig(items):
    return wuhuan._wuhuan_text_key(items, None)


def test_link_fragment_variants_signature_similar():
    """链接行各拆分/合并变体归一后签名相似（≥0.8，不再触发误变化）。"""
    base = _sig(_A)
    assert base
    for items in (_B, _C, _D, _E):
        sig = _sig(items)
        assert sig, f"变体签名不应为空: {sig}"
        r = SequenceMatcher(None, base, sig).ratio()
        assert r >= 0.8, f"变体签名与基线相似度 {r:.2f} < 0.8: {sig!r} vs {base!r}"


def test_real_progress_signature_differs():
    """真实推进（换子目标）签名与基线差异显著（<0.8，变化可检出）。"""
    r = SequenceMatcher(None, _sig(_A), _sig(_G)).ratio()
    assert r < 0.8, f"真实推进未被签名区分: {r:.2f}"


def test_link_line_missing_returns_empty():
    """链接行未检出返回空串（调用方视作内容不可读，不点击不作信号）。"""
    assert _sig(_F) == ""


# ---- 面板 OCR 漏检的任务块 2x 重识别兜底（2026-12-10 实测）----

_DEGRADED = _make([  # 面板压明亮纹理：区域引擎只剩链接行尾部碎片
    ("五环[五环]", 14, 233, 100, 253),
    ("7,160)李冰", 141, 249, 219, 273),
    ("剩余时间：00:57:58", 19, 284, 168, 307),
])
_RECOVERED = _make([  # 同帧任务块 2x 重识别结果（全帧坐标）
    ("五环[五环]", 22, 232, 100, 251),
    ("去找大唐边境(187,160)李冰", 22, 251, 222, 271),
    ("冰的替身[1/5]", 23, 268, 123, 287),
    ("剩余时间：00:57:58", 22, 285, 165, 305),
])


def test_text_key_zoom_fallback_recovers_signature(monkeypatch):
    """正常读取无链接行（只剩尾部碎片）时，2x 重识别兜底出签名。

    2026-12-10 实机：签名恒空导致领取后 45~160s 不点追踪链接。
    """
    monkeypatch.setattr(wuhuan, "_wuhuan_zoom_items",
                        lambda _img: _RECOVERED)
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    sig = wuhuan._wuhuan_text_key(_DEGRADED, img)
    assert sig and "去找" in sig


def test_text_key_zoom_fallback_empty_keeps_empty(monkeypatch):
    """2x 重识别也无结果：签名仍为空（过渡帧语义不变）。"""
    monkeypatch.setattr(wuhuan, "_wuhuan_zoom_items", lambda _img: [])
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    assert wuhuan._wuhuan_text_key(_DEGRADED, img) == ""


def test_progress_key_zoom_fallback_recovers_keyword(monkeypatch):
    """子目标行漏检时进度键用 2x 重识别兜底（退化帧推进信号不失效）。"""
    monkeypatch.setattr(wuhuan, "_wuhuan_zoom_items",
                        lambda _img: _RECOVERED)
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[270:286, 30:120] = (0, 255, 0)  # 子目标行亮绿像素（像素判定用原帧）
    assert wuhuan._wuhuan_progress_key(_DEGRADED, img) == "替身"


def test_progress_key_ignores_neighbor_row_bright_bleed():
    """邻行 OCR 框重叠的亮绿串色不得把暗绿「替身」行算进进度键。

    2026-12-15 五环盗号贼环节实机：链接行亮绿框底 271 与下一行
    「24载的替身[1/5]」框顶 262 重叠 9px，旧 bright_green_ratio>0
    把邻行亮绿算进暗绿条目 → 键在「盗号贼」↔「替身|盗号贼」翻转，
    每次翻转都被当任务推进点击旧链接重进战斗（连败 25 分钟）。
    """
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[249:271, 20:175:4] = (0, 255, 0)    # 亮绿链接行「去找龙宫盗号贼」
    # 替身行自身文字是暗绿（G≈130，< 亮绿阈值 150），只有顶部与链接行
    # 重叠处沾到亮绿像素
    img[272:288, 24:130:4] = (0, 130, 0)
    items = _make([
        ("五环[五环]", 14, 233, 100, 253),
        ("去找龙宫盗号贼", 20, 249, 175, 271),
        ("24载的替身[1/5]", 19, 262, 139, 293),
    ])
    assert wuhuan._wuhuan_progress_key_items(items, img) == "盗号贼"


def test_progress_key_real_bright_rows_both_counted():
    """两行都真亮绿（如过渡帧）时仍按集合输出（修复不误删真实双键）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[249:271, 20:175:4] = (0, 255, 0)    # 链接行亮绿
    img[275:290, 24:130:4] = (0, 255, 0)    # 替身行中间文字带亮绿
    items = _make([
        ("五环[五环]", 14, 233, 100, 253),
        ("去找龙宫盗号贼", 20, 249, 175, 271),
        ("24载的替身[1/5]", 19, 262, 139, 293),
    ])
    assert wuhuan._wuhuan_progress_key_items(items, img) == "替身|盗号贼"


def test_zoom_items_cached_per_frame(monkeypatch):
    """同一帧对象的 2x 重识别只执行一次（签名+进度键共用，省 OCR）。"""
    calls = []

    def fake_zoom(_img):
        calls.append(1)
        return []

    monkeypatch.setattr(task_tracker, "ocr_task_block_zoom", fake_zoom)
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    wuhuan._wuhuan_zoom_items(img)
    wuhuan._wuhuan_zoom_items(img)
    assert len(calls) == 1


# ---- 链接行精确定位（_wuhuan_link_picker）----

def _frame_with_link_fragments():
    """2026-10-31 实测面板形态：链接行拆成「去找大雁塔二」+「情缘」两
    碎片、替身行亮绿带下划线、剩余时间行沾绿（框重叠 3.2%）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 25:145:4] = (0, 255, 0)   # 替身行文字（亮绿笔画）
    img[287, 24:115] = (0, 255, 0)         # 替身行下划线
    img[255:268, 21:120:4] = (0, 255, 0)   # 「去找大雁塔二」碎片（亮绿）
    img[255:268, 182:222:4] = (0, 255, 0)  # 「情缘」碎片（亮绿）
    img[270, 189:220] = (0, 255, 0)        # 链接行尾下划线（31px 实线）
    return img


def _panel_items():
    return _make([
        ("五环[五环]", 14, 233, 100, 253),
        ("去找大雁塔二", 21, 251, 120, 271),
        ("情缘", 182, 252, 222, 272),
        ("24载的替身[1/5]", 19, 262, 139, 293),
        ("剩余时间：00:59:41", 22, 283, 162, 304),
    ])


def test_link_picker_clicks_merged_line_underline():
    """碎片合并后按链接标记选中合并行，点中行尾下划线（204,268）。

    旧行级选择点中「去找大雁塔二」碎片文字中点 (108,264)——点不中
    链接，人物原地不动（2026-10-31 实测 2 分钟空转）。
    """
    img = _frame_with_link_fragments()
    pt = wuhuan._wuhuan_link_picker(_panel_items(), img)
    assert pt == (204, 268)


def test_link_picker_refuses_when_link_line_missing():
    """链接行整段漏检（只剩替身行/剩余时间行）→ PICK_FAIL，不点任何行。

    旧路径点中替身行下划线 (69,285)（同为亮绿带下划线，颜色无法区分，
    2026-10-31 点错教训）。
    """
    img = _frame_with_link_fragments()
    items = [it for it in _panel_items() if "去找" not in it[0]
             and it[0] != "情缘"]
    assert wuhuan._wuhuan_link_picker(items, img) == task_tracker.PICK_FAIL


def test_link_picker_zoom_fallback_recovers_click(monkeypatch):
    """正常 items 无链接标记（只剩尾部碎片）时，2x 重识别兜底定位
    下划线点击点（2026-12-10 退化帧实测形态）。"""
    img = _frame_with_link_fragments()
    degraded = [it for it in _panel_items() if "去找" not in it[0]
                and it[0] != "情缘"]

    monkeypatch.setattr(wuhuan, "_wuhuan_zoom_items",
                        lambda _img: _panel_items())
    assert wuhuan._wuhuan_link_picker(degraded, img) == (204, 268)


def test_link_picker_refuses_when_zoom_unavailable(monkeypatch):
    """2x 重识别也无安全目标：仍返回 PICK_FAIL，绝不回退行级兜底。"""
    img = _frame_with_link_fragments()
    degraded = [it for it in _panel_items() if "去找" not in it[0]
                and it[0] != "情缘"]

    monkeypatch.setattr(wuhuan, "_wuhuan_zoom_items", lambda _img: [])
    assert wuhuan._wuhuan_link_picker(degraded, img) == task_tracker.PICK_FAIL


def test_link_picker_tail_only_read_clicks_underline():
    """只剩「(13，47)情缘」尾部碎片时（坐标行兜底入候选），同样点中
    下划线。"""
    img = _frame_with_link_fragments()
    items = _make([
        ("五环[五环]", 14, 233, 100, 253),
        ("(13，47)情缘", 150, 249, 224, 276),
        ("24载的替身[1/5]", 19, 262, 139, 293),
    ])
    pt = wuhuan._wuhuan_link_picker(items, img)
    assert pt == (204, 268)


def _frame_with_link_fragments_no_underline():
    """链接行渲染过渡帧：碎片亮绿、行尾下划线尚未渲染（2026-11-19
    浮字劫持实测帧型——下划线检出时 green_text_center 直接点下划线，
    不会回退到「最右绿块」，浮字也就抢不走点击）。"""
    img = np.zeros((831, 1378, 3), dtype=np.uint8)
    img[255:268, 25:145:4] = (0, 255, 0)   # 替身行文字（亮绿笔画）
    img[287, 24:115] = (0, 255, 0)         # 替身行下划线
    img[255:268, 21:120:4] = (0, 255, 0)   # 「去找大雁塔二」碎片（亮绿）
    img[255:268, 182:222:4] = (0, 255, 0)  # 「情缘」碎片（亮绿）
    return img


def test_link_picker_ignores_change_float_row():
    """任务变化绿色浮字提示（同帧、x≈200 起、与链接行纵向重叠）不得
    参与同行合并或成为点击目标。

    2026-11-19 五环实测：进度键变化确认的同一帧弹浮字，旧行采集只按
    panel_row_xmax(≥400) 过滤行首，浮字行并入链接行合并框；链接行
    过渡帧下划线未检出 → green_text_center 回退取最右绿块点到浮字
    (258,262)，浮字不可点、人物原地 93s 不动（等进度键抖动重新点链接
    才恢复）。修复后左列外浮字行被排除并从像素帧抹黑。
    """
    img = _frame_with_link_fragments_no_underline()
    img[252:269, 202:330] = (0, 255, 0)    # 浮字绿色文字块（连续实心）
    items = _make([
        ("五环[五环]", 14, 233, 100, 253),
        ("去找大雁塔二", 21, 251, 120, 271),
        ("情缘", 182, 252, 222, 272),
        ("24载的替身[1/5]", 19, 262, 139, 293),
        # 浮字（同文案，落在追踪 OCR 区域「区域左缘+300」内）
        ("去找大雁塔二层(13，47)情缘", 202, 250, 330, 274),
    ])
    pt = wuhuan._wuhuan_link_picker(items, img)
    # 修复前 ≈(265,262)（浮字中心）；修复后落在面板链接行碎片上
    assert pt[0] < 202, f"点到浮字区: {pt}"
    assert 250 <= pt[1] <= 275, f"点击行不在链接行: {pt}"


def test_link_picker_region_column_excludes_float_anchor(monkeypatch):
    """标题条模板定位到面板区域时：左列界 = 区域左缘 -10 ~ +ANCHOR_MAX_X。

    浮字小标题（标题形态如「【五环】」、x≥左列界）不得劫持锚点；
    行采集同样限左列，浮字行不参与合并。
    """
    monkeypatch.setattr(wuhuan.task_tracker, "track_content_region",
                        lambda img_np, min_width=None: (7, 227, 307, 557))
    img = _frame_with_link_fragments()  # 带行尾下划线（正常帧）
    items = _make([
        # 浮字小标题排在最前且纵坐标更高——旧锚点循环会先命中它
        ("【五环】", 210, 236, 290, 254),
        ("五环[五环]", 14, 233, 100, 253),
        ("去找大雁塔二", 21, 251, 120, 271),
        ("情缘", 182, 252, 222, 272),
        ("24载的替身[1/5]", 19, 262, 139, 293),
        ("剩余时间：00:59:41", 22, 283, 162, 304),
    ])
    pt = wuhuan._wuhuan_link_picker(items, img)
    assert pt == (204, 268)


# ---- 进服装店前降落检查（2026-11-07：飞行中无法点击进店，到达布店
#      门口先 ensure_landed 再点入口；检查失败不阻断，超时兜底） ----

def _buy_env(monkeypatch, land_ok=True):
    """搭 _buy_equipments 桩环境（地图/寻路/店内交互全 mock），
    返回 (事件列表, 点击列表)。商店面板在点「我想买点东西」前不渲染
    （find_template 返回 None），模拟真实时序——面板未开时进店点击必须
    照常发生（_enter_cloth_shop 的「面板已开直接成功」短路不得提前触发）。"""
    events = []
    clicks = []
    state = {"shop_open": False}
    monkeypatch.setattr(
        wuhuan.game_map, "near_and_still",
        lambda win, name, x, y, tol=5: (False, ("长安", x, y)))
    monkeypatch.setattr(wuhuan.map_nav, "start_navigation",
                        lambda *a, **k: (True, "已点击", (0, 0)))
    monkeypatch.setattr(wuhuan, "close_scene_panels",
                        lambda win, prefix: events.append("panels"))
    monkeypatch.setattr(wuhuan, "_wait_near",
                        lambda win, target, timeout, desc, interval:
                        events.append("arrived") or (True, "已到达"))
    monkeypatch.setattr(wuhuan.zuoqi, "ensure_landed",
                        lambda win: events.append("landed")
                        or (land_ok, "已降落" if land_ok else "面板内未定位到降落按钮"))
    monkeypatch.setattr(wuhuan.zuoqi, "close_feixingyuqi_panel",
                        lambda win: events.append("closed")
                        or (True, "飞行驭器面板已关闭"))
    monkeypatch.setattr(wuhuan, "human_click",
                        lambda win, x, y: clicks.append((x, y)))

    def _click_option(win, option, timeout=4, prefix=""):
        state["shop_open"] = True  # 点击选项后商店面板开始渲染
        return True, "已点击"

    monkeypatch.setattr(wuhuan, "_click_dialog_green_option", _click_option)
    finds = {wuhuan.FUZHUANGDIAN_XIANGLIAN_ICON: (100, 100),
             wuhuan.GOUMAI_ICON: (200, 200)}
    monkeypatch.setattr(wuhuan.game_map, "find_template",
                        lambda win, icon, threshold=None:
                        finds.get(icon) if state["shop_open"] else None)
    monkeypatch.setattr(wuhuan, "precise_click", lambda *a, **k: None)
    monkeypatch.setattr(wuhuan, "log", lambda msg, level="INFO": None)
    monkeypatch.setattr(wuhuan.time, "sleep", lambda s: None)
    return events, clicks


def test_buy_equipments_lands_before_enter(monkeypatch):
    """到达布店门口后：先清理面板，再做降落检查（ensure_landed → 关面板），
    再点进店入口——顺序不可颠倒（飞行中进店点击无效）。"""
    events, clicks = _buy_env(monkeypatch, land_ok=True)
    ok, desc = wuhuan._buy_equipments(None, 2)
    assert ok
    assert events == ["arrived", "panels", "landed", "closed"]
    assert wuhuan.CLOTH_SHOP_ENTER_POS in clicks


def test_buy_equipments_enter_proceeds_when_land_check_fails(monkeypatch):
    """降落检查失败不阻断：照常关面板并尝试进店（真飞行中进店失败由
    SHOP_ENTER_TIMEOUT 兜底后整轮重试，瞬态检查失败不影响正常进店）。"""
    events, clicks = _buy_env(monkeypatch, land_ok=False)
    ok, desc = wuhuan._buy_equipments(None, 2)
    assert ok
    assert events == ["arrived", "panels", "landed", "closed"]
    assert wuhuan.CLOTH_SHOP_ENTER_POS in clicks


def test_yunyou_walk_closes_panels_only_after_arrival(monkeypatch):
    """坐标寻路开始后不得立即清理面板：多余点击会终止自动寻路。

    2026-11-20 用户实机（wuhuan 必现）：跨地图到长安 → 点小地图云游
    大师位置 → 关闭小地图左键点击 @(1098,217) 落到世界，人物停下不再
    走。清理必须等寻路结束（到达站定）之后再做。
    """
    events = []
    clicks = []
    monkeypatch.setattr(
        wuhuan.game_map, "near_and_still",
        lambda win, name, x, y, tol=5: (False, ("长安", x, y)))

    def _start(win, map_name, x, y, log_fn=None, on_map_open=None):
        events.append("nav")
        return True, "已点击", (0, 0)
    monkeypatch.setattr(wuhuan.map_nav, "start_navigation", _start)
    monkeypatch.setattr(wuhuan, "human_click",
                        lambda win, x, y: clicks.append((x, y)))
    monkeypatch.setattr(wuhuan, "close_scene_panels",
                        lambda win, prefix: events.append("panels"))

    def _wait_near(win, target, timeout, desc, interval):
        events.append("arrived")
        return True, "已到达"
    monkeypatch.setattr(wuhuan, "_wait_near", _wait_near)
    seen = {}

    def _wait_template(win, icon, timeout, **kw):
        seen.update(kw)
        return True
    monkeypatch.setattr(wuhuan, "_wait_template", _wait_template)
    monkeypatch.setattr(wuhuan.game_map, "find_template",
                        lambda win, icon, threshold=None: (300, 300))
    monkeypatch.setattr(wuhuan, "log", lambda msg, level="INFO": None)

    ok, _info = wuhuan._walk_to_yunyou_claim_btn(None)
    assert ok
    # 寻路开始之后到到达之前不得有任何额外点击/清理（多余点击会终止寻路）
    assert clicks[0] == (300, 300)  # 到达后点领取按钮
    assert events == ["nav", "arrived", "panels"]  # 先到达，再清理面板
    # 领取按钮等待必须启用对话框遮挡守卫（2026-11-23 实机教训）
    assert seen == {"dismiss_dialog": "五环"}


class _FakeWalk:
    """WalkGuard 桩：固定站定/寻路中状态。"""

    def __init__(self, walking):
        self._walking = walking
        self.calls = 0

    def walking(self, win, img=None):
        self.calls += 1
        return self._walking


def _wait_template_env(monkeypatch, walking=False, frames=("dialog", "button")):
    """搭 _wait_template 对话框守卫桩环境，返回 (dismissed, walk, win)。"""
    clock = {"t": 0.0}
    monkeypatch.setattr(wuhuan.time, "time", lambda: clock["t"])

    def _sleep(sec):
        clock["t"] += sec
    monkeypatch.setattr(wuhuan.time, "sleep", _sleep)
    seq = iter(frames)

    class _Win:
        def capture(self, force_activate=False):
            return next(seq, frames[-1])

    monkeypatch.setattr(
        wuhuan.game_map, "find_template_in",
        lambda img, icon, threshold=0.8, region=None:
        (300, 300) if img == "button" else None)
    monkeypatch.setattr(wuhuan, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wuhuan, "dialog_frame_score", lambda img: 0.99)
    dismissed = []

    def _clear(win, prefix=""):
        dismissed.append(prefix)
        return True, True
    monkeypatch.setattr(wuhuan, "clear_blocking_dialog", _clear)
    walk = _FakeWalk(walking)
    monkeypatch.setattr(wuhuan, "WalkGuard", lambda: walk)
    monkeypatch.setattr(wuhuan, "log", lambda msg, level="INFO": None)
    return dismissed, walk, _Win()


def test_wait_template_dismisses_blocking_dialog(monkeypatch):
    """2026-11-23 五环实机：云游大师处对话框遮挡领取按钮。

    等待按钮时同帧命中对话框模板且人物站定 → 点屏幕中间关闭后继续等，
    按钮出现即返回；不得干等 20s 超时。
    """
    dismissed, walk, win = _wait_template_env(monkeypatch, walking=False)
    ok = wuhuan._wait_template(win, wuhuan.TASK_LINGQU_CHANGAN_ICON, 10,
                               dismiss_dialog="五环")
    assert ok is True
    assert dismissed == ["五环"]
    assert walk.calls >= 1


def test_wait_template_does_not_click_while_walking(monkeypatch):
    """寻路中点屏幕中间会取消自动寻路：未站定不得关闭对话框。"""
    dismissed, walk, win = _wait_template_env(
        monkeypatch, walking=True, frames=("dialog",))
    ok = wuhuan._wait_template(win, wuhuan.TASK_LINGQU_CHANGAN_ICON, 3,
                               dismiss_dialog="五环")
    assert ok is False
    assert dismissed == []
    assert walk.calls >= 1


def test_wait_template_no_dialog_guard_by_default(monkeypatch):
    """未启用守卫（给与面板等待）时对话框在场也不点屏（防误关提交对话）。"""
    dismissed, _walk, win = _wait_template_env(
        monkeypatch, walking=False, frames=("dialog",))
    ok = wuhuan._wait_template(win, wuhuan.GIVE_ICON, 3)
    assert ok is False
    assert dismissed == []


def test_buy_equipments_waits_shop_panel_render(monkeypatch):
    """点「我想买点东西」后面板渲染有延迟：轮询等项链图标出现才判定，
    不得单次匹配即判「商店中未找到服装店项链」（2026-11-10 时序竞态
    实测：点后 0.3s 单次匹配未命中使整个准备阶段失败，随后同一状态
    项链模板匹配 0.9999）。"""
    events, clicks = _buy_env(monkeypatch, land_ok=True)
    base_find = wuhuan.game_map.find_template
    calls = {"n": 0}

    def _slow_render(win, icon, threshold=None):
        if icon == wuhuan.FUZHUANGDIAN_XIANGLIAN_ICON:
            calls["n"] += 1
            if calls["n"] <= 3:
                return None  # 前几次轮询面板尚未渲染完成
        return base_find(win, icon, threshold)

    monkeypatch.setattr(wuhuan.game_map, "find_template", _slow_render)
    ok, desc = wuhuan._buy_equipments(None, 2)
    assert ok
    assert calls["n"] > 3  # 确实轮询等待了面板渲染
    assert wuhuan.SHOP_OWNER_POS in clicks


# ---- 五环可交装备与按次数准备（用户 2026-12-02：项链/夜魔斗篷/神行靴
#      任意一件可交；准备件数 = 还需完成次数，不足差额才购买） ----

def test_prepare_buys_only_shortfall(monkeypatch):
    """准备件数=还需完成次数：已有达需求跳过购买，不足只买差额。"""
    calls = []
    monkeypatch.setattr(wuhuan, "_equipment_entries", lambda: [])
    monkeypatch.setattr(wuhuan, "_count_equipments",
                        lambda win, entries: {"项链": 1, "夜魔斗篷": 0,
                                              "神行靴": 0})
    monkeypatch.setattr(wuhuan.bag, "close_bag", lambda win: (True, ""))
    monkeypatch.setattr(wuhuan, "_buy_equipments",
                        lambda win, count: calls.append(count)
                        or (True, f"已购买 {count} 件"))
    monkeypatch.setattr(wuhuan, "log", lambda msg, level="INFO": None)

    assert wuhuan._prepare(None, 2)[0] is True
    assert calls == [1]  # 已有 1 件，还需 1 件
    assert wuhuan._prepare(None, 1)[0] is True
    assert calls == [1]  # 已有 1 件 ≥ 需要 1 件，不再购买
    assert wuhuan._prepare(None, 0)[0] is True
    assert calls == [1]  # 无需准备

    # 一件都没有 → 按需求全量购买；统计失败 → 无法确认已有，也按需求买
    monkeypatch.setattr(wuhuan, "_count_equipments",
                        lambda win, entries: {"项链": 0, "夜魔斗篷": 0,
                                              "神行靴": 0})
    assert wuhuan._prepare(None, 2)[0] is True
    assert calls == [1, 2]
    monkeypatch.setattr(wuhuan, "_count_equipments",
                        lambda win, entries: None)
    assert wuhuan._prepare(None, 2)[0] is True
    assert calls == [1, 2, 2]


def test_count_equipments_dedupes_cell_across_icons_per_slot(monkeypatch):
    """统计：同格多模板命中只计一件；不同储物格同坐标分别计件。"""
    class _Base:
        x, y = 100, 200

    frames = iter([object(), object()])

    class _Win:
        def capture(self, force_activate=False):
            return next(frames)

    entries = [item_catalog.find_all_by_name(n)[0]
               for n in ("水晶珠链", "夜魔斗篷", "神行靴")]
    icons = {e.name: e.icon for e in entries}
    hits = {icons["水晶珠链"]: [(1.0, 600, 400), (1.0, 700, 400)],
            icons["夜魔斗篷"]: [(1.0, 600, 400)],  # 与水晶珠链同格 → 去重
            icons["神行靴"]: []}
    monkeypatch.setattr(wuhuan.bag, "is_bag_open", lambda win: True)
    monkeypatch.setattr(wuhuan.bag, "find_bag_box", lambda win: None)
    monkeypatch.setattr(wuhuan.bag, "find_box_one_close", lambda win: _Base())
    monkeypatch.setattr(wuhuan.bag, "storage_slot_offsets",
                        lambda win, base: [0, 35])
    monkeypatch.setattr(wuhuan.bag, "is_slot_panel_open", lambda win: True)
    monkeypatch.setattr(wuhuan, "human_click", lambda win, x, y: None)
    monkeypatch.setattr(wuhuan.time, "sleep", lambda s: None)
    monkeypatch.setattr(wuhuan.game_map, "bgr_frame", lambda img: "bgr")
    monkeypatch.setattr(
        wuhuan.game_map, "match_frame_all",
        lambda bgr, icon, threshold=0.8, region=None: hits[icon])
    counts = wuhuan._count_equipments(_Win(), entries)
    # 每格 2 件（第二件是另一格；同格的斗篷命中不重复计）×2 个储物格
    assert counts == {"水晶珠链": 4, "夜魔斗篷": 0, "神行靴": 0}


def test_do_give_tries_three_candidates_in_order(monkeypatch):
    """三种装备都可以提交：候选按 水晶珠链→夜魔斗篷→神行靴 传给同一条
    批量扫描链路（每格一帧匹配全部图标），命中任一即完成并复位给与窗口。"""
    wuhuan._last_give_try = 0.0
    wuhuan._give_expected_until = 123.0
    seen = {}

    def _pick(win, candidates, prefix=""):
        seen["keywords"] = [keyword for _i, keyword, _a in candidates]
        accept = {keyword: fn for _i, keyword, fn in candidates}
        assert accept["水晶"]("水晶珠链")
        assert not accept["水晶"]("夜魔斗篷")
        assert accept["夜魔"]("夜魔斗逢")  # 实机 OCR 漏竹字头变体
        assert not accept["夜魔"]("神行符")  # 名称相近的其它物品不得误给
        assert accept["神行"]("神行靴")
        return "given", "已给与「夜魔斗篷」"

    monkeypatch.setattr(wuhuan.give_flow, "pick_and_give_any_of", _pick)
    monkeypatch.setattr(wuhuan, "log", lambda msg, level="INFO": None)
    assert wuhuan._do_give(None) is True
    assert seen["keywords"] == ["水晶", "夜魔", "神行"]
    assert wuhuan._give_expected_until == 0.0
    assert wuhuan._last_give_try == 0.0


def test_do_give_absent_raises_transient_retries(monkeypatch):
    """三类图标全未命中=缺装备（终止任务）；瞬态失败保留面板下轮重试。"""
    monkeypatch.setattr(wuhuan, "log", lambda msg, level="INFO": None)
    wuhuan._last_give_try = 0.0
    monkeypatch.setattr(wuhuan.give_flow, "pick_and_give_any_of",
                        lambda *a, **k: ("absent", "没有图标"))
    raised = False
    try:
        wuhuan._do_give(None)
    except wuhuan.MissingEquipment:
        raised = True
    assert raised, "三类装备都缺物时必须抛 MissingEquipment 终止任务"

    wuhuan._last_give_try = 0.0  # 解除上一轮限频
    monkeypatch.setattr(wuhuan.give_flow, "pick_and_give_any_of",
                        lambda *a, **k: ("transient", "悬停未读到名称"))
    assert wuhuan._do_give(None) is True


# ---- 无选项剧情对话点屏推进（2026-11-10：NPC 剧情台词常驻屏幕命中
#      对话框模板门（实测 0.9886），对话区每 0.5s 全量 OCR 成为 CPU
#      大头，与修罗 NPC 收尾对话 2026-11-09 同款） ----

_STORY_ITEMS = _make([
    ("我被人骗了", 435, 395, 510, 416),
    ("有人骗走了我的20万两银子", 556, 395, 878, 415),
    ("哥哥以后你一定要小心这种人啊", 436, 412, 644, 433),
])
_BLANK_FRAME = np.zeros((831, 1378, 3), np.uint8)


def _story_env(monkeypatch, score=0.99, green=False):
    """搭 _dismiss_story_dialog 桩环境，返回点屏次数列表。

    共享实现 StoryDialogDismisser 在 dialog_common 中取模板分与点屏，
    桩打在 dialog_common 上；实例状态（streak/last_click/寻路判定）逐
    用例重置。寻路时间戳桩返回从未寻路；无帧可查（win=None）按未寻路
    放行，与旧行为一致。
    """
    from src.device import dialog_common
    clicks = []
    monkeypatch.setattr(dialog_common, "dialog_frame_score", lambda img: score)
    monkeypatch.setattr(wuhuan.task_tracker, "is_green_text",
                        lambda img, rect: green)
    monkeypatch.setattr(dialog_common, "_click_dialog_text",
                        lambda win, pt, prefix="":
                        clicks.append(("text", tuple(pt))))
    monkeypatch.setattr(dialog_common, "_click_screen_center",
                        lambda win, times=1, prefix="": clicks.append(("center", times)))
    monkeypatch.setattr(dialog_common, "log", lambda msg, level="INFO": None)
    monkeypatch.setattr(dialog_common.app_utils, "track_walk_idle_seconds",
                        lambda: 1e9)
    dismisser = wuhuan._story_dismisser
    dismisser.streak = 0
    dismisser.last_click_at = 0.0
    dismisser._reset_walk()
    wuhuan._give_expected_until = 0.0
    return clicks


def test_story_dialog_dismiss_after_two_polls(monkeypatch):
    """连续 2 轮询命中才点屏（单帧可能是渲染过渡；无帧可查时不做
    寻路判定，与旧行为一致）。"""
    clicks = _story_env(monkeypatch)
    assert wuhuan._dismiss_story_dialog(None, _STORY_ITEMS, _BLANK_FRAME) is False
    assert wuhuan._dismiss_story_dialog(None, _STORY_ITEMS, _BLANK_FRAME) is True
    assert clicks == [("text", (717, 405))]


def test_story_dialog_no_click_without_dialog_frame(monkeypatch):
    """无标准对话框边框（如商店面板实测 0.653 < 0.79）不点屏——
    世界点击会误触走位。"""
    clicks = _story_env(monkeypatch, score=0.65)
    for _ in range(3):
        assert wuhuan._dismiss_story_dialog(
            None, _STORY_ITEMS, _BLANK_FRAME) is False
    assert clicks == []


def test_story_dialog_no_click_with_green_option(monkeypatch):
    """对话区有整行绿字选项（提交装备/巫医等）不是剧情对话，不点屏。

    2026-11-15 起选项判定区分「整行绿字」与「行内绿字高亮」：选项行
    为纯绿字（正文像素≈0），须用真实像素构造（见
    dialog_common.green_option_row_present）。
    """
    from src.device import task_tracker
    clicks = _story_env(monkeypatch, green=task_tracker.is_green_text)
    frame = _BLANK_FRAME.copy()
    l, t, r, b = _STORY_ITEMS[0][1]
    w = r - l
    for i in range(600):  # 纯绿字选项行（无白色正文）
        frame[t + i // w, l + i % w] = (60, 220, 60)
    for _ in range(3):
        assert wuhuan._dismiss_story_dialog(
            None, _STORY_ITEMS, frame) is False
    assert clicks == []


def test_story_dialog_no_click_during_give_window(monkeypatch):
    """给与面板预期窗口内不点屏（选项已点、等给与面板时推进 NPC
    对话有打断给与流程的风险）。"""
    import time as _time
    clicks = _story_env(monkeypatch)
    wuhuan._give_expected_until = _time.time() + 10
    for _ in range(3):
        assert wuhuan._dismiss_story_dialog(
            None, _STORY_ITEMS, _BLANK_FRAME) is False
    assert clicks == []


def test_story_dialog_panel_items_ignored(monkeypatch):
    """追踪面板文字（x < DIALOG_REGION 左界）不参与判定：面板有绿字
    链接，注入后仍应正常点屏。"""
    clicks = _story_env(monkeypatch)
    items = _make([("五环[五环]", 14, 233, 100, 253),
                   ("去找大唐边境(193,144)惯骗[3/5]", 20, 249, 260, 276)]) \
        + _STORY_ITEMS
    assert wuhuan._dismiss_story_dialog(None, items, _BLANK_FRAME) is False
    assert wuhuan._dismiss_story_dialog(None, items, _BLANK_FRAME) is True
    assert clicks == [("text", (717, 405))]


def test_submit_dialog_falls_back_to_story_dismiss(monkeypatch):
    """提交对话文案未命中且无绿字 → 走剧情对话推进（此前直接 return
    False，剧情台词永远无人处理）。"""
    _story_env(monkeypatch)
    monkeypatch.setattr(wuhuan.game_map, "find_template",
                        lambda win, icon, threshold=None: None)
    assert wuhuan._handle_submit_dialog(None, _STORY_ITEMS, _BLANK_FRAME) is False
    assert wuhuan._handle_submit_dialog(None, _STORY_ITEMS, _BLANK_FRAME) is True


def test_submit_dialog_option_not_rendered_no_story_dismiss(monkeypatch):
    """提交对话文案命中但绿字选项尚未渲染：等下一轮，不得误判为剧情
    对话点屏关闭（会打断提交装备流程）。"""
    clicks = _story_env(monkeypatch)  # green=False → 选项点击必失败
    monkeypatch.setattr(wuhuan.game_map, "find_template",
                        lambda win, icon, threshold=None: None)
    items = _make([("我在这里练级，打了好久都打不过夜叉和猪怪。",
                    435, 395, 878, 433)]) + _STORY_ITEMS
    for _ in range(3):
        assert wuhuan._handle_submit_dialog(None, items, _BLANK_FRAME) is False
    assert clicks == []


# ---- 任务消失判定：面板缺席处理已统一到 workflows.follow._confirm_task_gone
#      （2026-11-12 用户规则），五环不再传 per-task 参数 ----
def test_follow_wuhuan_uses_shared_confirm(monkeypatch):
    """五环 follow_task 走共享引擎（prefix/标题正确，无 per-task 面板参数）。"""
    seen = {}

    def _fake_follow(win, title, **kwargs):
        seen["title"] = title
        seen.update(kwargs)
        return True, "任务已从任务追踪中消失"

    monkeypatch.setattr(wuhuan, "follow_task", _fake_follow)
    ok, _info = wuhuan._follow_wuhuan(object())
    assert ok is True
    assert seen["title"] == wuhuan.WUHUAN_TITLE
    assert seen["prefix"] == "五环"
    assert "task_gone_require_panel" not in seen
    # 战斗结束补点恢复开启（用户 2026-11-14：战败/遭遇战打断寻路后
    # 签名不变，也须补点任务链接重新寻路重新进入战斗）
    assert seen["battle_resume_reclick"] is True
    # 连续两次战斗失败 → 洛阳城巫医（用户 2026-12-15 规则）
    assert seen["battle_fail_handler"] is wuhuan._handle_combat_fail
    # 寻路停滞看门狗全轮次启用（2026-11-19 点击落到任务变化浮点字上、
    # 人物原地 93s 不动的实测教训）
    assert seen["stall_recheck"] is True
    assert seen["stall_recheck_target"] is None


def test_combat_fail_wuyi_navigates_and_clicks_npc(monkeypatch):
    """连续战败处理：坐标寻路到洛阳城 (325,104)、点击巫医 NPC、
    等战斗线程点「全部医治和修复」（用户 2026-12-15 规则）。"""
    from src.device import battle as battle_mod
    from src.device import map_nav

    class _Clock:
        t = 1000.0

        def time(self):
            return self.t

        def sleep(self, s):
            self.t += s

    clock = _Clock()
    monkeypatch.setattr(wuhuan, "time", clock)
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda w: False)
    monkeypatch.setattr(wuhuan, "is_in_battle_frame", lambda img: False)
    monkeypatch.setattr(wuhuan.game_map, "read_map_position",
                        lambda w, img=None: ("长安", 1, 1))
    monkeypatch.setattr(wuhuan, "_wuyi_wait_arrive", lambda w: True)
    monkeypatch.setattr(wuhuan.game_map, "close_maps",
                        lambda w, quiet=False: None)
    monkeypatch.setattr(wuhuan, "_find_wuyi_npc",
                        lambda w: ((600, 300), "名牌模板 测试"))
    nav = []
    monkeypatch.setattr(
        map_nav, "start_navigation",
        lambda w, name, x, y, log_fn=None, trusted=False:
        nav.append((name, x, y, trusted)) or (True, "ok", (1, 1)))
    clicks = []

    def _click(w, x, y, **k):
        clicks.append((x, y))
        battle_mod.last_wuyi_option_at = clock.t

    monkeypatch.setattr(wuhuan, "human_click", _click)
    monkeypatch.setattr(wuhuan, "move_away", lambda w: None)
    monkeypatch.setattr(battle_mod, "last_wuyi_option_at", 0.0)
    monkeypatch.setattr(battle_mod, "wuyi_expected_at", 0.0)
    ok, info = wuhuan._wuyi_heal(object())
    assert ok is True, info
    assert nav == [("洛阳城", 325, 104, True)]
    assert clicks == [(600, 300)]
    assert battle_mod.wuyi_expected_at == clock.t - 1.0  # 点击 NPC 后通知战斗线程


def test_combat_fail_handler_failure_does_not_raise(monkeypatch):
    """巫医链路失败（找不到 NPC）只返回失败并记日志，不打断五环跟踪。"""
    logs = []
    monkeypatch.setattr(wuhuan, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    monkeypatch.setattr(wuhuan, "_wuyi_heal",
                        lambda w: (False, "到达后 3s 内未识别到巫医 NPC"))
    ok = wuhuan._handle_combat_fail(object())
    assert ok is False
    assert any("未识别到巫医" in m for m, _lv in logs)
    assert any(lv == "WARN" for _m, lv in logs)


def test_enter_cloth_shop_coord_nav(monkeypatch):
    """进布店走位走 map_nav 坐标点击（长安 130,128；2026-11-30 起唯一路径）。"""
    from src.device import map_nav
    started = []

    def _start(w, name, x, y, log_fn=None, on_map_open=None):
        started.append((name, x, y))
        return True, "已点击", (475, 443)

    monkeypatch.setattr(map_nav, "start_navigation", _start)
    monkeypatch.setattr(wuhuan.game_map, "read_map_position",
                        lambda w: ("长安", 1, 1))  # 不在布店门口
    monkeypatch.setattr(wuhuan, "_wait_near",
                        lambda *a, **k: (False, "自定义到达失败"))
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    ok, info = wuhuan._enter_cloth_shop(object(), tag="[五环]")
    assert ok is False and "自定义到达失败" in info
    assert started == [(wuhuan.CHANGAN_CITY,
                        *wuhuan.CLOTH_SHOP_TARGET_POS)]


def test_enter_cloth_shop_skips_nav_when_already_near(
        monkeypatch):
    """已在布店门口（±5）时不再开图/标定点击（省 ~2s，避免重复寻路）。"""
    from src.device import map_nav
    started = []
    monkeypatch.setattr(
        map_nav, "start_navigation",
        lambda *a, **k: started.append(1) or (True, "", None))
    monkeypatch.setattr(
        wuhuan.game_map, "read_map_position",
        lambda w: ("长安", *wuhuan.CLOTH_SHOP_TARGET_POS))
    monkeypatch.setattr(wuhuan.time, "sleep", lambda s: None)  # 站定复读等待
    monkeypatch.setattr(wuhuan, "_wait_near",
                        lambda *a, **k: (False, "自定义到达失败"))
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    ok, info = wuhuan._enter_cloth_shop(object(), tag="[五环]")
    assert ok is False and "自定义到达失败" in info
    assert started == []  # 未走坐标导航


# ---- 领取冷却（昨天与今天的领取时间间隔提示，2026-11-23 用户需求） ----
# 实测提示对话框：「你距离下次领取5环任务还差5分钟，等等再来吧！」
# （用户截图 2026-11-23，出现在点「我可以帮助这些人」之后；点活力值
# 「不差那点小钱…」后同样可能弹出）。
_COOLDOWN_ITEMS = _make([
    ("你距离下次领取5环任务还差5分钟，等等再来吧！", 435, 390, 930, 430),
])


def test_cooldown_parse_minutes():
    assert wuhuan._parse_cooldown_seconds(_COOLDOWN_ITEMS) == 300


def test_cooldown_parse_split_lines():
    """对话框被 OCR 拆成两行（「…还差」+「30分钟…」）仍能解析。"""
    items = _make([
        ("你距离下次领取5环任务还差", 435, 380, 700, 405),
        ("30分钟，等等再来吧！", 700, 380, 930, 405),
    ])
    assert wuhuan._parse_cooldown_seconds(items) == 1800


def test_cooldown_parse_unparseable_returns_none():
    items = _make([
        ("你距离下次领取5环任务还差一会儿，等等再来吧！", 435, 390, 930, 430),
    ])
    assert wuhuan._parse_cooldown_seconds(items) is None


def test_cooldown_dialog_present_marker_fallback():
    """主判定文案被大面积误读时，组合标记（还差/领取/再来）兜底命中。"""
    from src.device.dialog_common import _dialog_text_present
    items = _make([
        ("你和上次领取隔得还差一会儿，等等再来吧", 435, 390, 930, 430),
    ])
    assert _dialog_text_present(items, wuhuan.COOLDOWN_DIALOG_TEXT) is False
    assert wuhuan._cooldown_dialog_present(items) is True


def test_cooldown_dialog_absent_on_normal_dialog():
    items = _make([("我在这里练级，打了好久都打不过夜叉和猪怪。",
                    435, 395, 878, 433)])
    assert wuhuan._cooldown_dialog_present(items) is False
    assert wuhuan._parse_cooldown_seconds(items) is None


def test_consume_cooldown_dialog_persists_and_closes(monkeypatch):
    noted, clicks, logs = [], [], []

    def _note(win, seconds):
        noted.append(seconds)
        return wuhuan.time.time() + seconds

    monkeypatch.setattr(wuhuan, "_note_cooldown", _note)
    monkeypatch.setattr(wuhuan, "_click_screen_center",
                        lambda win, times=1, prefix="": clicks.append(times))
    monkeypatch.setattr(wuhuan, "log",
                        lambda msg, level="INFO": logs.append((msg, level)))
    assert wuhuan._consume_cooldown_dialog(None, _COOLDOWN_ITEMS) == 300
    assert noted == [300]
    assert clicks == [1]  # 关闭提示对话框，防遮挡后续队列任务
    assert any("还差 5分0秒" in msg for msg, _ in logs)


def test_consume_cooldown_dialog_unparseable_uses_default(monkeypatch):
    noted = []
    monkeypatch.setattr(wuhuan, "_note_cooldown",
                        lambda win, seconds: noted.append(seconds) or 0.0)
    monkeypatch.setattr(wuhuan, "_click_screen_center",
                        lambda win, times=1, prefix="": None)
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    items = _make([
        ("你距离下次领取5环任务还差一会儿，等等再来吧！", 435, 390, 930, 430),
    ])
    assert wuhuan._consume_cooldown_dialog(None, items) \
        == wuhuan.COOLDOWN_DEFAULT_SECONDS
    assert noted == [wuhuan.COOLDOWN_DEFAULT_SECONDS]


def test_consume_cooldown_dialog_red_reparse_recovers(monkeypatch):
    """首帧红色数字漏读（2026-11-30 实测「还差分钟」：对话框淡入帧红色
    低对比被整颗漏掉）→ 红色提亮重读命中真实时长，不按默认值兜底。"""
    noted = []
    monkeypatch.setattr(wuhuan, "_note_cooldown",
                        lambda win, seconds: noted.append(seconds) or 0.0)
    monkeypatch.setattr(wuhuan, "_click_screen_center", lambda *a, **k: None)
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    monkeypatch.setattr(wuhuan, "_reparse_cooldown_red", lambda win: 300)
    items = _make([
        ("你距离下次领取5环任务还差分钟，等等再来吧！", 435, 390, 930, 430),
    ])
    assert wuhuan._consume_cooldown_dialog(object(), items) == 300
    assert noted == [300]


def test_consume_cooldown_dialog_absent_no_side_effects(monkeypatch):
    called = []
    monkeypatch.setattr(wuhuan, "_note_cooldown",
                        lambda *a, **k: called.append(1) or 0.0)
    monkeypatch.setattr(wuhuan, "_click_screen_center",
                        lambda *a, **k: called.append(2))
    assert wuhuan._consume_cooldown_dialog(
        None, _make([("普通的对话", 435, 390, 930, 430)])) is None
    assert called == []


def test_claim_blocker_cooldown_handled_skips_recheck(monkeypatch):
    called = []
    monkeypatch.setattr(wuhuan, "_consume_cooldown_dialog",
                        lambda win, items, close=True: called.append(1) or 300)
    ended, info, continued = wuhuan._handle_claim_blockers(
        None, [], None, cooldown_handled=True)
    assert (ended, info, continued) == (False, None, False)
    assert called == []


def test_cooldown_persist_roundtrip(monkeypatch):
    """截止时间持久化（state.json 按角色）：含安全余量、可读取、可清除。"""
    win = object()
    wuhuan._clear_cooldown(win)
    wuhuan._note_cooldown(win, 300)
    remaining = wuhuan.cooldown_remaining(win)
    assert 300 < remaining <= 300 + wuhuan.COOLDOWN_SAFETY_MARGIN + 2
    wuhuan._clear_cooldown(win)
    assert wuhuan.cooldown_remaining(win) == 0


def test_cooldown_renotify_keeps_earlier_deadline(monkeypatch):
    """同一段冷却被重复识别（遗留对话框）不把截止时间越推越迟。"""
    win = object()
    wuhuan._clear_cooldown(win)
    wuhuan._note_cooldown(win, 300)
    first = wuhuan._cooldown_until(win)
    wuhuan._note_cooldown(win, 300)
    assert wuhuan._cooldown_until(win) == first
    wuhuan._clear_cooldown(win)


def test_wait_cooldown_returns_after_expiry(monkeypatch):
    seq = iter([5.0, 0.0])
    monkeypatch.setattr(wuhuan, "cooldown_remaining", lambda win: next(seq))
    monkeypatch.setattr(wuhuan.time, "sleep", lambda s: None)
    monkeypatch.setattr(wuhuan.app_utils, "raise_if_aborted", lambda: None)
    monkeypatch.setattr(wuhuan.debug_overlay, "set_phase", lambda text: None)
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    ok, info = wuhuan._wait_cooldown(None)
    assert ok is True and "冷却已结束" in info


class _FakeClaimWin:
    """领取流程最小窗口桩（capture 返回非空帧即可）。"""

    def capture(self, force_activate=False):
        return object()


def test_claim_task_cooldown_returns_without_waiting(monkeypatch):
    """非最后一项任务时（wait_cooldown=False）检测到冷却提示立即返回
    COOLDOWN_INFO，不寻路不等待——由 main 调度先执行其他任务。"""
    walked = []
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wuhuan.game_map, "ocr_regions",
                        lambda img, regions: ([], None))
    monkeypatch.setattr(wuhuan, "_consume_cooldown_dialog",
                        lambda win, items, close=True: 300)
    monkeypatch.setattr(wuhuan, "_walk_near_yunyou",
                        lambda *a, **k: walked.append(1) or (True, "ok"))
    monkeypatch.setattr(wuhuan, "_wait_cooldown",
                        lambda win: walked.append(2) or (True, "ok"))
    ok, info = wuhuan._claim_task(_FakeClaimWin(), wait_cooldown=False)
    assert (ok, info) == (False, wuhuan.COOLDOWN_INFO)
    assert walked == []


def test_claim_task_cooldown_waits_when_last_task(monkeypatch):
    """五环为最后一项任务时（wait_cooldown=True）：先走到云游大师并等待
    冷却结束，再走常规领取链路。"""
    walked = []
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wuhuan.game_map, "ocr_regions",
                        lambda img, regions: ([], None))
    monkeypatch.setattr(wuhuan, "_consume_cooldown_dialog",
                        lambda win, items, close=True: 300)
    monkeypatch.setattr(wuhuan, "_handle_claim_blockers",
                        lambda *a, **k: (False, None, False))
    monkeypatch.setattr(wuhuan, "cooldown_remaining", lambda win: 10.0)
    monkeypatch.setattr(wuhuan, "_walk_near_yunyou",
                        lambda *a, **k: walked.append("near") or (True, "ok"))
    monkeypatch.setattr(wuhuan, "_wait_cooldown",
                        lambda win: walked.append("wait") or (True, "ok"))
    monkeypatch.setattr(wuhuan, "_walk_to_yunyou_claim_btn",
                        lambda *a, **k: walked.append("claim")
                        or (False, "到达后未出现领取任务按钮"))
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    ok, info = wuhuan._claim_task(_FakeClaimWin(), wait_cooldown=True)
    assert (ok, info) == (False, "到达后未出现领取任务按钮")
    assert walked == ["near", "wait", "claim"]


def test_run_loop_skips_when_cooldown_beyond_wait_cap(monkeypatch):
    """冷却剩余超过单次等待上限：本轮跳过（不准备不领取），返回哨兵
    COOLDOWN_SKIP_INFO（main 不会据此重新排队）。"""
    prepared = []
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 2})
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 0)
    monkeypatch.setattr(wuhuan.task_tracker, "has_task",
                        lambda win, title: False)
    monkeypatch.setattr(wuhuan, "cooldown_remaining",
                        lambda win: wuhuan.COOLDOWN_MAX_WAIT + 60)
    monkeypatch.setattr(wuhuan, "_prepare",
                        lambda win: prepared.append(1) or (True, "ok"))
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    assert wuhuan.run_loop(object()) == wuhuan.COOLDOWN_SKIP_INFO
    assert prepared == []


def test_run_loop_daily_limit_reconciles_missed_completion(monkeypatch):
    """每日上限证明今日已完成两次：本地计数落后时回补进度与统计页。

    2026-12-07 实机（可乐可口）：第二环以给与收尾，完成恭喜对话框与
    剧情点屏同帧竞态被关，8s 补查未命中 → 计数停在 1；下一轮领取立即
    命中每日上限「今天你已经完成过此任务两次」。按游戏口径补回漏计，
    任务进度（task_progress）与统计页（record_rounds）与实际一致。
    """
    added, rounds = [], []
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 2})
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 1)
    monkeypatch.setattr(wuhuan.task_tracker, "has_task",
                        lambda win, title: False)
    monkeypatch.setattr(wuhuan, "cooldown_remaining", lambda win: 0.0)
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wuhuan, "_prepare",
                        lambda win, need: (True, "准备完成"))
    monkeypatch.setattr(wuhuan, "_daily_complete_open", lambda win: False)
    monkeypatch.setattr(wuhuan, "_claim_task",
                        lambda win, wait_cooldown=False:
                        (False, wuhuan.DAILY_LIMIT_INFO))
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_add",
                        lambda win, mode, done: added.append((mode, done)))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_rounds",
                        lambda count=1: rounds.append(count))
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    info = wuhuan.run_loop(object())
    assert "已完成 2 次" in info
    assert added == [("五环", 2)]
    assert rounds == [1]          # 漏计 1 次补进统计页
    # 计数已对齐（done=2）时不补统计；进度只幂等重写同值
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 2)
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 0})
    added.clear()
    rounds.clear()
    info = wuhuan.run_loop(object())
    assert "已完成 2 次" in info
    assert added == [("五环", 2)] and rounds == []


def _pending_gone_env(monkeypatch, has_task_seq, follow_seq, dialog_seq):
    """待确认完成的环境桩：has_task/follow/补查按序返回，收集计数。"""
    added, rounds, stat_rounds, logs = [], [], [], []
    has_iter = iter(has_task_seq)
    follow_iter = iter(follow_seq)
    dialog_iter = iter(dialog_seq)
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 2})
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 0)
    monkeypatch.setattr(wuhuan.task_tracker, "has_task",
                        lambda win, title: next(has_iter))
    monkeypatch.setattr(wuhuan, "cooldown_remaining", lambda win: 0.0)
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wuhuan, "_prepare",
                        lambda win, need: (True, "准备完成"))
    monkeypatch.setattr(wuhuan, "_daily_complete_open", lambda win: False)
    monkeypatch.setattr(wuhuan, "_claim_task",
                        lambda win, wait_cooldown=False:
                        (True, "五环任务已领取"))
    monkeypatch.setattr(wuhuan, "_follow_wuhuan",
                        lambda win: next(follow_iter))
    monkeypatch.setattr(wuhuan, "_wait_completion_dialog",
                        lambda win: next(dialog_iter))
    monkeypatch.setattr(wuhuan, "_click_screen_center",
                        lambda *a, **k: None)
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_add",
                        lambda win, mode, done: added.append((mode, done)))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_rounds",
                        lambda count=1: rounds.append(count))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_round",
                        lambda: stat_rounds.append(1))
    monkeypatch.setattr(wuhuan.debug_overlay, "set_progress", lambda t: None)
    monkeypatch.setattr(wuhuan.time, "sleep", lambda s: None)
    monkeypatch.setattr(wuhuan, "log",
                        lambda msg, *a, **k: logs.append(msg))
    return added, rounds, stat_rounds, logs


def test_run_loop_pending_gone_counted_when_returning_to_claim(monkeypatch):
    """任务消失但未见完成对话框：返回领取时复查仍无任务 → 补计完成。

    2026-12-09 实机（可乐可口）：第一次完成 07:53 任务消失后 8s 补查
    未命中对话框，旧逻辑直接丢弃（0 次），第二次完成走每日完成只到 1。
    用户规则：任务消失且回去领取时即可判定一次完成——返回领取复查
    （已过补查窗口+轮次间隔）仍无任务即补计，不依赖完成对话框。
    """
    gone = (True, "任务已从任务追踪中消失（本轮跟踪 9 次点击）")
    # has_task：准备阶段的 tracked 预检 + 两轮开头各一次
    added, rounds, stat_rounds, _logs = _pending_gone_env(
        monkeypatch, has_task_seq=[False, False, False],
        follow_seq=[gone, gone], dialog_seq=[None, "daily"])
    info = wuhuan.run_loop(object())
    assert "已完成 2 次" in info
    assert added == [("五环", 1), ("五环", 2)]
    assert rounds == []             # 每日完成已对齐，无需回补统计
    assert stat_rounds == [1, 1]    # 补计轮 + 本轮各记一次统计


def test_run_loop_pending_gone_discarded_when_task_reappears(monkeypatch):
    """返回领取时任务仍在追踪面板：上一轮消失是瞬时不可读，不补计。

    2026-10-13 教训：面板空 2~3s 会被误判完成；待确认机制在返回领取
    时复查，任务仍在则丢弃标记，不产生虚假完成次数。
    """
    gone = (True, "任务已从任务追踪中消失（本轮跟踪 9 次点击）")
    # has_task：准备阶段的 tracked 预检 + 两轮开头各一次
    added, _rounds, stat_rounds, logs = _pending_gone_env(
        monkeypatch, has_task_seq=[False, False, True],
        follow_seq=[gone, gone], dialog_seq=[None, "single"])
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 1})
    info = wuhuan.run_loop(object())
    assert "达到次数上限" in info
    assert added == [("五环", 1)]      # 只计本轮真实完成，未补计消失轮
    assert stat_rounds == [1]
    assert any("任务仍在追踪面板" in m for m in logs)
    assert not any("补计 1 次" in m for m in logs)


def test_run_loop_daily_congrats_respects_single_round_config(monkeypatch):
    """配置只做 1 次五环：完成一次统计 1，不补到游戏每日上限 2。

    用户 2026-12-09 规则：设置只执行一次五环时不会回去重新领取，
    完成一次统计 1 次即可——即使游戏因之前的完成回了每日完成对话框，
    回补上限也按配置次数截断。
    """
    added, rounds, stat_rounds = [], [], []
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 1})
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 0)
    monkeypatch.setattr(wuhuan.task_tracker, "has_task",
                        lambda win, title: False)
    monkeypatch.setattr(wuhuan, "cooldown_remaining", lambda win: 0.0)
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wuhuan, "_prepare",
                        lambda win, need: (True, "准备完成"))
    monkeypatch.setattr(wuhuan, "_daily_complete_open", lambda win: False)
    monkeypatch.setattr(wuhuan, "_claim_task",
                        lambda win, wait_cooldown=False:
                        (True, "五环任务已领取"))
    monkeypatch.setattr(wuhuan, "_follow_wuhuan",
                        lambda win: (True, "任务已从任务追踪中消失"))
    monkeypatch.setattr(wuhuan, "_wait_completion_dialog",
                        lambda win: "daily")
    monkeypatch.setattr(wuhuan, "_click_screen_center",
                        lambda *a, **k: None)
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_add",
                        lambda win, mode, done: added.append((mode, done)))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_rounds",
                        lambda count=1: rounds.append(count))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_round",
                        lambda: stat_rounds.append(1))
    monkeypatch.setattr(wuhuan.debug_overlay, "set_progress", lambda t: None)
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    info = wuhuan.run_loop(object())
    assert "已完成 1 次" in info
    assert added == [("五环", 1)]   # 回补上限按配置次数截断，不补到 2
    assert rounds == []             # 无漏计可补
    assert stat_rounds == [1]       # 本轮统计 1 次


def test_run_loop_daily_congrats_during_track_reconciles(monkeypatch):
    """跟踪期补查命中每日完成：本地只计本轮 1 次时按游戏口径回补到 2。

    2026-12-09 实机（可乐可口）：今天游戏已完成两次，但本地当天进度为 0
    （前一次完成未计数）；本轮完成后补查命中「恭喜你完成了今天五环任务」，
    原逻辑只计本轮 1 次（1/2）并结束，任务进度与统计页少计 1。
    """
    added, rounds, stat_rounds = [], [], []
    monkeypatch.setattr(wuhuan, "load_task_counts", lambda: {"五环": 2})
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_done",
                        lambda win, mode: 0)
    monkeypatch.setattr(wuhuan.task_tracker, "has_task",
                        lambda win, title: False)
    monkeypatch.setattr(wuhuan, "cooldown_remaining", lambda win: 0.0)
    monkeypatch.setattr(wuhuan, "is_in_battle", lambda win: False)
    monkeypatch.setattr(wuhuan, "_prepare",
                        lambda win, need: (True, "准备完成"))
    monkeypatch.setattr(wuhuan, "_daily_complete_open", lambda win: False)
    monkeypatch.setattr(wuhuan, "_claim_task",
                        lambda win, wait_cooldown=False:
                        (True, "五环任务已领取"))
    monkeypatch.setattr(wuhuan, "_follow_wuhuan",
                        lambda win: (True, "任务已从任务追踪中消失"))
    monkeypatch.setattr(wuhuan, "_wait_completion_dialog",
                        lambda win: "daily")
    monkeypatch.setattr(wuhuan, "_click_screen_center",
                        lambda *a, **k: None)
    monkeypatch.setattr(wuhuan.app_utils, "task_progress_add",
                        lambda win, mode, done: added.append((mode, done)))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_rounds",
                        lambda count=1: rounds.append(count))
    monkeypatch.setattr(wuhuan.debug_overlay, "record_round",
                        lambda: stat_rounds.append(1))
    monkeypatch.setattr(wuhuan.debug_overlay, "set_progress", lambda t: None)
    monkeypatch.setattr(wuhuan, "log", lambda *a, **k: None)
    info = wuhuan.run_loop(object())
    assert "已完成 2 次" in info
    assert added == [("五环", 2)]  # 一次写 2（本轮 + 回补漏计）
    assert rounds == [1]           # 漏计 1 次补进统计页
    assert stat_rounds == [1]      # 本轮正常计入统计页
