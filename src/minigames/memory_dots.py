# -*- coding: utf-8 -*-
"""记忆黑点类小游戏通用闭环：记住深色斑点位置 → 消失后逐点「点两下」。

同类玩法在大话里反复出现（名望-沙海迷踪「记住混沌」、300环-妙趣横生
「擦拭古籍」……），本模块把「面板判据 / 黑点检测 / 阶段识别 / 两点
点击 / 多批轮次」做成可配置闭环，新任务只登记一个 MemoryDotsProfile，
不重复实现。名望沙海迷踪的既有实现（minigames/shahai.py，含中部横条
反馈确认）保持原样，后续可平移到本引擎。

首个接入：300环「妙趣横生」→ 对话框选项「认真擦拭古籍」→ 规则面板
（游戏规则 + 「开始」按钮）→ 卷轴灰尘小游戏（2026-11-28 实机采集，
可乐可口 36096466，窗口 1378×831 窗口相对坐标）：
- 顶部「第 N 次灰尘 剩余 X 秒」；每批黑点出现约 3 秒供记忆（底部
  「请记下灰尘出现的位置，3秒后灰尘将消失无踪」），随后消失；
- 点击阶段（底部「请找到被灰尘侵蚀脏污的地方，点击一次让灰尘浮现，
  再点击一次擦拭灰尘！」）对每个记忆坐标点两下：第一下让灰尘浮现
  （同一位置仍检出黑点），第二下擦净（同位置零检出）；点完等待下一
  批黑点，循环到倒计时结束/面板关闭（需至少擦拭 7 次，未达标也结束）。

实机标定（2026-11-28 截帧）：
- 面板锚点 sanbaihuan_chenai_topbar.png（184×54，卷轴顶栏左段，y≥276）：
  规则面板/游戏帧/点击帧实测 1.000，修罗古城异图实机帧 0.994，527 张
  真实帧非目标最高 0.817（300环开锁面板），阈值 0.9。**裁片不得含卷轴
  上方的世界背景行**：旧 218×33 裁片顶部 2 行（y272/273）是背景，同图
  标定 1.000、异图掉到 0.835<0.9 → is_ready 恒 False，规则面板从未接管、
  「开始」未点击，任务只能反复补点追踪链接卡到 22:57 用户停脚本
  （2026-11-28 22:53 实机教训）。卷轴首行稳定像素为 y=274，裁片起点
  留 2px 余量；x≤556 避开会变化的「第 N 次灰尘」文字；
- 「开始」按钮沿用 mingwang_chenjiuditu_kaishi.png（115×25）：规则
  面板条带 (620,450,800,530) 实测 0.998，点开始后 0.318，阈值 0.9；
  527 张真实帧条带内非目标最高 0.554，可作规则面板入口兜底判据
  （`is_rule_panel`）；
- 灰尘黑点：BGR 最大通道 <60、连通域 13~16px、面积 143~177；检测区
  (380,300,1005,575) 实测记忆帧 5/5 命中、点击阶段无黑点帧 0 误检；
  点一下浮现后同位置检出 1 块（面积 138），点两下后 0；
- 顶部/底部 OCR：顶部「第 1 次灰尘 剩余 36 秒」置信度 0.90~0.93，
  底部两段提示 0.99~1.00（区域见下方常量）；
- 两下点击间隔按用户机制 0.2s；不同坐标间隔 0.25s。2026-11-30 用户
  反馈「点得太慢」提速：两击走 rapid_click_burst（每击 ~50ms，含间隔
  一对 ~0.3s，替代逐击 human_click 一对 ~0.52s），每点只截一帧（下一
  对点击前的锚点复核帧顺带回查上一对的残留），整批点完 ≥1s 统一复检，
  确认残留才单点补擦（最多 2 次，防两下中有一下被吞）。估算 ~1.2s/点
  → ~0.6s/点（原实现点后 0.35s 等待 + 二次截帧是主要开销）。
- 换批时机（2026-12-15 实机教训）：游戏在最后一点擦净后立即切下一批
  （新一批 5 个黑点在旧批点击结束后 0.3~1.3s 内出现，底部提示回到
  「请记下…」，顶部「第 N 次灰尘」递增；点击阶段不会自动换批）。点
  位固定取 5×3 网格，新批 5 点与旧批点位重合概率 >50%。旧实现在收尾
  复检/补擦时只看点位邻域深色斑块，把新一批黑点误判为残留并连点补擦
  （~3s），耗光 3s 记忆窗口且整批漏记，游戏停在点击阶段到倒计时耗尽
  （17:43 实测 43.8s 只完成 1 批）。收尾复检/补擦现在先判定是否换批
  （底部记忆提示优先，底部无文字才看顶部轮次），换批则把未复检点记
  已擦净、以当帧检出作为新一批记忆种子直接接管记忆记录（不再补擦、
  不走 1s 静默门）。

import 期零副作用；面板内交互全部阻塞在 play() 内，任务侧只做「面板
在场即调用」（见 tasks/sanbaihuan.py `_wait_handler`）。
"""
import re
import time
from dataclasses import dataclass

import cv2
import numpy as np
from ascript.windows.hardware.keyboard import Keyboard

from ..core import app_utils
from ..core import debug_overlay
from ..core.app_utils import human_click, log, rapid_click_burst
from ..device import map as game_map
from ..device.map import bgr_frame as _bgr_frame


@dataclass(frozen=True)
class MemoryDotsProfile:
    """一类「记住黑点→逐点点两下」小游戏的界面配置。"""
    key: str                      # 日志/状态键
    phase_name: str               # 悬浮层阶段名（debug_overlay）/日志
    region: tuple                 # 黑点检测区（窗口相对坐标）
    top_region: tuple             # 顶部「第N次…剩余X秒」OCR 区
    bottom_region: tuple          # 底部阶段提示 OCR 区
    panel_icon: str               # 面板锚点模板（在场判据）
    panel_band: tuple             # 锚点搜索条带
    panel_threshold: float
    start_icon: str = None        # 规则面板「开始」按钮（None=无）
    start_band: tuple = None
    start_threshold: float = 0.9
    memory_keywords: tuple = ("请记下", "记下", "消失无踪")
    click_keywords: tuple = ("浮现", "擦拭", "请找到")
    top_keywords: tuple = ("次", "剩余")
    end_keywords: tuple = ("通关", "失败", "结算")
    # 可选自定义点位检测/残留判定（默认 None=深色黑点，300环擦拭古籍）：
    # dot_finder(bgr, region) -> [(x, y, area), ...] 窗口相对坐标；
    # dot_probe(bgr, x, y) -> bool 目标点邻域是否仍有残留斑块。
    # 名望·兰若灯火（霉污浅色花团，非深色）用参考帧差分检测器接入。
    dot_finder: object = None
    dot_probe: object = None
    # 顶部剩余秒数读到 0 连续 N 轮 → 倒计时耗尽结束（默认 ZERO_POLLS=2）。
    # 名望·兰若灯火倒计时归零后面板自行关闭并弹失败对话，调大禁用该
    # 提前退出（改由面板锚点连续未命中收尾），避免「倒计时耗尽」分支
    # 的 Esc 兜底在面板刚关闭时落到世界打开系统菜单（2027-01-01 实机：
    # 倒计时 0 → 约 1s 后面板关闭，抢跑窗口 ~0.2s）。
    zero_polls: int = 2


# 300环「妙趣横生·擦拭古籍」灰尘小游戏（2026-11-28 实机标定）
CHENAI = MemoryDotsProfile(
    key="chenai",
    phase_name="擦拭灰尘",
    region=(380, 300, 1005, 575),
    top_region=(560, 272, 840, 312),
    bottom_region=(430, 585, 990, 625),
    panel_icon="sanbaihuan_chenai_topbar.png",
    panel_band=(340, 250, 640, 330),
    panel_threshold=0.9,
    start_icon="mingwang_chenjiuditu_kaishi.png",
    start_band=(620, 450, 800, 530),
    start_threshold=0.9,
)

# ---- 黑点检测（阈值沿用沙海迷踪实机校准，2026-11-28 本面板复测一致）----
DOT_MAX_CH = 60          # BGR 最大通道 <60（灰尘墨团；云纹灰面不达标）
DOT_MIN_AREA = 60        # 连通域面积下限（实测 143~177）
DOT_MAX_AREA = 3000      # 面积上限（防整块暗色 UI）
DOT_MIN_SIDE = 6         # 包围盒短边下限（像素）
DOT_MAX_SIDE = 80        # 包围盒长边上限
DOT_MIN_FILL = 0.25      # 连通域填充率下限（面积/包围盒）
DOT_EDGE_MARGIN = 4      # 距检测区边缘 <该值忽略（卷轴装饰边）
DOT_MERGE_PX = 12        # 同一斑块被拆成多块时的合并距离
DOT_TRACK_PX = 18        # 跨轮询同一黑点匹配距离
DOT_CONFIRM_HITS = 2     # 记忆阶段同一坐标至少命中轮数（防单帧噪声）
DOT_MAX_COUNT = 6        # 单批最多记录黑点数（实测 5，留 1 个余量）

# ---- 节奏（秒）----
POLL_INTERVAL = 0.25          # 主循环节拍
TOP_OCR_INTERVAL = 0.8        # 顶部轮次/倒计时 OCR 间隔
BOTTOM_OCR_INTERVAL = 0.5     # 底部阶段提示 OCR 间隔（差分门命中只比像素）
BOTTOM_OCR_FORCE = 2.0        # 底部 OCR 差分门强制重检间隔
MEMORY_MIN_SEC = 0.6          # 记忆阶段最短观察时间（防切换瞬间沿用旧提示）
NEW_ROUND_QUIET = 1.0         # 上轮擦净后静默期（防残留浮现态记为新黑点）
NEW_ROUND_GRACE = 2.5         # 上轮后点击提示未消退时的新轮等待上限
DOTS_GONE_POLLS = 3           # 记忆阶段黑点连续消失轮数 → 点击（OCR 不清兜底）
ZERO_POLLS = 2                # 剩余秒数 0 连续轮数 → 结束
PANEL_MISS_POLLS = 3          # 面板锚点连续未命中 → 面板已关闭
GAME_TIMEOUT = 120.0          # 总超时（防卡死；一局倒计时实测 36s）
START_RETRY = 3               # 「开始」按钮最多点击次数
START_RETRY_GAP = 1.0         # 「开始」重试间隔
PAIR_GAP = 0.20               # 同一坐标两下点击间隔（用户机制）
PAIR_PRESS = 0.02             # 成对点击每击按压时长（游戏 10ms 即注册，20ms 保守折中）
DOT_GAP = 0.25                # 不同坐标之间点击间隔
PURIFY_WAIT = 0.35            # 最后一对后等待并复检残留（实测 0.4s 已清）
RETRY_CONFIRM = 0.15          # 补擦前二次复检间隔（防消散动画残影误补点）
RETRY_WAIT = 0.20             # 补擦前等待
RETRY_MAX = 2                 # 浮现态残留的最多补擦次数
VERIFY_HALF = 28              # 残留复检 ROI 半宽（像素）
VERIFY_MATCH_PX = 16          # 残留黑块质心与目标点最大偏差
VERIFY_MIN_AREA = 50          # 残留黑块面积下限（实测浮现态 138）
OCR_SCORE = 0.55              # 区域 OCR 置信度下限（项目统一）

_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_ROUND_RE = re.compile(
    r"第\s*([0-9]{1,2}|[一二三四五六七八九十两]{1,3})\s*[次处]")
_REMAIN_RE = re.compile(r"剩\s*余?\s*([0-9]{1,3})\s*秒")
_WS_RE = re.compile(r"\s+")
_OPEN_KERNEL = np.ones((3, 3), np.uint8)


def _press_esc(win):
    """Esc 关闭面板兜底（静默热键优先，与其它小游戏同实现）。"""
    if app_utils.silent_mode_on():
        from ..device import silent_click  # 延迟导入（避免模块级循环）
        return silent_click.send_silent_hotkey(win, (), "esc") is not None
    if app_utils.keyboard_ok(win):
        Keyboard.key("esc")
        return True
    return False


def _norm(text):
    """去空白（OCR 偶发在汉字/数字间插空格，如「第 1 次」「剩 余」）。"""
    return _WS_RE.sub("", text) if text else text


def _cn_number(text):
    """中文/阿拉伯数字串 → int；无法解析返回 None。"""
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_DIGITS.get(text)


def parse_top(text):
    """顶部文字 → (轮次, 剩余秒数)；未识别项为 None。

    实测文案「第 1 次灰尘 剩余 36 秒」（2026-11-28 截帧）。
    """
    if not text:
        return None, None
    round_no = remain = None
    m = _ROUND_RE.search(text)
    if m:
        round_no = _cn_number(m.group(1))
    m = _REMAIN_RE.search(text)
    if m:
        remain = int(m.group(1))
    return round_no, remain


def top_present(text, profile=CHENAI):
    """顶部横条在场判定（面板关闭检测）：含本轮关键词或「剩余」。"""
    if not text:
        return False
    t = _norm(text)
    return "剩余" in t or any(k in t for k in profile.top_keywords)


def stage_hint(text, profile=CHENAI):
    """底部提示 → "memory" / "click" / None。

    点击阶段文案「……点击一次让灰尘浮现，再点击一次擦拭灰尘！」含
    「浮现/擦拭」；记忆阶段「请记下灰尘出现的位置，3秒后灰尘将消失
    无踪」含「请记下/消失无踪」。两段无重叠关键词。
    """
    if not text:
        return None
    t = _norm(text)
    if any(k in t for k in profile.click_keywords):
        return "click"
    if any(k in t for k in profile.memory_keywords):
        return "memory"
    return None


def find_dots(bgr, region=None):
    """深色灰尘黑点检测，返回 [(x, y, area), ...] 窗口相对坐标。

    判定链：最大通道阈值 → 3x3 开运算去细线 → 连通域面积/包围盒/
    长宽比/填充率过滤 → 边缘余量排除卷轴装饰边 → 近邻合并（同一斑块
    被淡边切成多块）。优先保证无黑点帧零检出，其次不漏检。
    """
    l, t, r, b = region or CHENAI.region
    h_img, w_img = bgr.shape[:2]
    l, t = max(0, l), max(0, t)
    r, b = min(w_img, r), min(h_img, b)
    if r - l < 2 * DOT_EDGE_MARGIN or b - t < 2 * DOT_EDGE_MARGIN:
        return []
    sub = bgr[t:b, l:r]
    mask = (sub.max(axis=2) < DOT_MAX_CH).astype(np.uint8)
    if not mask.any():
        return []
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _OPEN_KERNEL)
    n, _, stats, cents = cv2.connectedComponentsWithStats(
        mask, connectivity=8)
    rh, rw = sub.shape[:2]
    cand = []
    edge = DOT_EDGE_MARGIN
    for i in range(1, n):
        x, y = int(stats[i, 0]), int(stats[i, 1])
        bw, bh = int(stats[i, 2]), int(stats[i, 3])
        area = int(stats[i, 4])
        if area < DOT_MIN_AREA or area > DOT_MAX_AREA:
            continue
        if bw < DOT_MIN_SIDE or bh < DOT_MIN_SIDE \
                or bw > DOT_MAX_SIDE or bh > DOT_MAX_SIDE:
            continue
        if not 0.5 <= bw / float(bh) <= 2.0:
            continue
        if area / float(bw * bh) < DOT_MIN_FILL:
            continue
        if x <= edge or y <= edge or x + bw >= rw - edge \
                or y + bh >= rh - edge:
            continue  # 卷轴装饰边/贴边噪点
        cand.append([float(cents[i][0]), float(cents[i][1]), float(area)])
    # 同一斑块可能被淡边/高光切成多块：近邻按面积加权合并
    merged = []
    for cx, cy, area in sorted(cand, key=lambda c: -c[2]):
        for mg in merged:
            if (cx - mg[0]) ** 2 + (cy - mg[1]) ** 2 \
                    <= DOT_MERGE_PX ** 2:
                total = mg[2] + area
                mg[0] = (mg[0] * mg[2] + cx * area) / total
                mg[1] = (mg[1] * mg[2] + cy * area) / total
                mg[2] = total
                break
        else:
            merged.append([cx, cy, area])
    merged.sort(key=lambda c: -c[2])
    return [(int(round(cx)) + l, int(round(cy)) + t, int(area))
            for cx, cy, area in merged]


def track_dots(entries, dets, now):
    """本帧黑点并入跨轮询记录（近邻匹配累加命中次数）。"""
    for x, y, area in dets:
        best = None
        best_d2 = DOT_TRACK_PX ** 2
        for e in entries:
            d2 = (e["x"] - x) ** 2 + (e["y"] - y) ** 2
            if d2 <= best_d2:
                best_d2 = d2
                best = e
        if best is None:
            entries.append({"x": x, "y": y, "area": area,
                            "hits": 1, "last": now})
        else:
            best["x"], best["y"] = x, y
            best["area"] = max(best["area"], area)
            best["hits"] += 1
            best["last"] = now


def pick_dots(entries):
    """从跨轮询记录取确认黑点（按命中次数/面积降序，限 DOT_MAX_COUNT）。"""
    confirmed = [e for e in entries
                 if e["hits"] >= DOT_CONFIRM_HITS]
    if not confirmed:
        confirmed = list(entries)  # 记忆阶段极短/仅一帧命中：按单帧兜底
    confirmed.sort(key=lambda e: (-e["hits"], -e["area"]))
    return [(e["x"], e["y"]) for e in confirmed[:DOT_MAX_COUNT]]


def _ocr(img, region):
    """区域 OCR 文本（拼接高置信度行）；无文字返回 None。"""
    items, _ = game_map.ocr_regions(img, (region,))
    text = "".join(t for t, _r, s in items if s >= OCR_SCORE)
    return text or None


def _text_gated(img, region, cache, force=False):
    """区域 OCR 差分门：区域像素无变化（且非强制）直接复用缓存文本。"""
    crop = np.asarray(img.crop(region))
    if not force and cache.get("crop") is not None \
            and np.array_equal(cache["crop"], crop):
        return cache.get("text")
    cache["crop"] = crop.copy()
    cache["ocr_at"] = time.time()
    cache["text"] = _ocr(img, region)
    return cache["text"]


def _round_advanced(img, profile, round_no):
    """批次收尾帧是否已进入下一批记忆阶段。

    返回 (新轮次或 None, 剩余秒数)；未换批返回 None。判据以底部提示为
    主：「请记下…」= 新一批记忆阶段（置信度 0.99），「请找到…浮现…擦
    拭」= 本批点击阶段未结束（此时即使顶部 OCR 抖动也判未换批）；底部
    无文字才看顶部轮次是否与当前批不同。新轮次仅在能确认与当前批不同
    时给出，否则 None（轮次交给主循环顶部 OCR 更新）。

    换批意味着本批黑点已全部擦净（游戏擦完最后一点立即切下一批，点击
    阶段不会自动换批），调用方据此把未复检点记已擦净并接管新一批黑点
    （2026-12-15 教训：新批黑点被误判残留连点补擦，整批漏记卡到超时）。
    """
    stage = stage_hint(_ocr(img, profile.bottom_region), profile)
    if stage == "click":
        return None
    rnd, sec = parse_top(_ocr(img, profile.top_region))
    new_round = rnd if (round_no is not None and rnd is not None
                        and rnd != round_no) else None
    if stage == "memory":
        return new_round, sec
    # 底部无文字时退回顶部轮次：只认恰好 +1（防 OCR 误读成别的数字）
    if new_round is not None and new_round == round_no + 1:
        return new_round, sec
    return None


def _profile_dots(bgr, profile):
    """按 profile 检测当前帧点位（默认深色黑点；可注入自定义检测器）。"""
    if profile.dot_finder is not None:
        return profile.dot_finder(bgr, profile.region)
    return find_dots(bgr, profile.region)


def _profile_dot_present(bgr, x, y, profile):
    """按 profile 判定目标点邻域残留（默认深色斑块；可注入自定义判定）。"""
    if profile.dot_probe is not None:
        return profile.dot_probe(bgr, x, y)
    return _dot_present(bgr, x, y)


def _seed_from_frame(bgr, profile, adv):
    """换批首帧 → 下一批记忆种子（轮次/剩余/黑点检出/首见时间）。"""
    rnd, sec = adv
    return {"round": rnd, "remain": sec,
            "dets": _profile_dots(bgr, profile),
            "seen_at": time.time()}


def _match(bgr, icon, band):
    """条带模板匹配 → (分数, 中心坐标)；异常/缺模板按 0 分。"""
    try:
        return game_map.best_match_np(bgr, icon, region=band)
    except Exception:
        return 0.0, (0, 0)


def is_ready(frame_bgr, profile=CHENAI):
    """单帧判定小游戏面板是否在场（wait_handler 每轮询触发）。"""
    if frame_bgr is None:
        return False
    score, _pt = _match(frame_bgr, profile.panel_icon, profile.panel_band)
    return score >= profile.panel_threshold


def _start_center(frame_bgr, profile):
    """规则面板「开始」按钮中心；未配置/未命中返回 None。"""
    if not profile.start_icon or not profile.start_band:
        return None
    score, pt = _match(frame_bgr, profile.start_icon, profile.start_band)
    return pt if score >= profile.start_threshold else None


def is_rule_panel(frame_bgr, profile=CHENAI):
    """规则面板在场判定（「开始」按钮模板）：入口兜底。

    面板锚点依赖卷轴顶栏图案；规则面板若换皮/漂移而锚点未命中，只要
    「开始」按钮还在（527 帧实测非目标最高 0.554，区分度远高于锚点），
    仍可进入 play()——play() 首轮即点击「开始」，随后由锚点接管在场
    判定。
    """
    if frame_bgr is None:
        return False
    return _start_center(frame_bgr, profile) is not None


def _dot_present(bgr, x, y):
    """点击后残留复检：目标点邻域是否仍有深色斑块（浮现态）。"""
    h_img, w_img = bgr.shape[:2]
    l, r = max(0, x - VERIFY_HALF), min(w_img, x + VERIFY_HALF)
    t, b = max(0, y - VERIFY_HALF), min(h_img, y + VERIFY_HALF)
    if r - l < 8 or b - t < 8:
        return False
    sub = bgr[t:b, l:r]
    mask = (sub.max(axis=2) < DOT_MAX_CH).astype(np.uint8)
    if not mask.any():
        return False
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _OPEN_KERNEL)
    n, _, stats, cents = cv2.connectedComponentsWithStats(
        mask, connectivity=8)
    for i in range(1, n):
        if int(stats[i, 4]) < VERIFY_MIN_AREA:
            continue
        cx, cy = cents[i]
        if (cx + l - x) ** 2 + (cy + t - y) ** 2 <= VERIFY_MATCH_PX ** 2:
            return True
    return False


def _ts(t):
    """时间戳日志格式（时:分:秒.毫秒）；0 表示未发生（点击投递失败等）。"""
    if not t:
        return "—"
    return time.strftime("%H:%M:%S", time.localtime(t)) \
        + f".{int((t % 1.0) * 1000):03d}"


def _capture_bgr(win):
    """截一帧并转 BGR（点击前锚点复核/残留复检用）；失败返回 None。"""
    img = win.capture(force_activate=False)
    return None if img is None else _bgr_frame(img)


def _click_dot(win, x, y, times, prefix, profile):
    """同一点投递点击：times=2 为浮现+擦净两击（间隔 PAIR_GAP），
    times=1 为残留补擦。

    单击走 rapid_click_burst（~25ms：一次定位 + 20ms 按压，静默通道无
    human_click 的 3×50ms 消息填充——原实现逐击实测 ~160ms）。两击
    分两次调用并在间隔处停在 PAIR_GAP：rapid_click_burst 的 interval
    在最后一击后也会睡眠，成对使用会白等一个间隔（~200ms/点）。
    投递失败（静默通道窗口解析失败）记 WARN 并返回 False。
    """
    ok = True
    for i in range(max(1, int(times))):
        if i:
            time.sleep(PAIR_GAP)
        if rapid_click_burst(win, x, y, times=1,
                             press=PAIR_PRESS) is None:
            ok = False
            break
    if not ok:
        log(f"[{prefix}] {profile.phase_name}：静默点击投递失败 "
            f"@({x},{y})", "WARN")
    return ok


def _retry_dot(win, rec, profile, prefix, round_no=None):
    """已确认残留（灰尘停在浮现态）单点补擦，最多 RETRY_MAX 次。

    残留 = 两击中有一击被吞，此时再点一下即擦净。补擦前 RETRY_CONFIRM
    后二次复检（同沙海迷踪教训）：消散动画残影误判残留时，再点一下
    反而把已擦净的灰尘重新点出来。每次复检都先判定是否已换批（见
    _round_advanced）：换批说明本批已擦净，场上深色点是新一批黑点，
    立即停手并返回新一批记忆种子。每次补擦后 PURIFY_WAIT 复检；面板
    关闭/截帧失败立即停手。返回 (rec, seed)。
    """
    x, y = rec["x"], rec["y"]
    tries = 0
    while tries < RETRY_MAX:
        time.sleep(RETRY_CONFIRM)
        img = win.capture(force_activate=False)
        if img is None:
            return rec, None
        bgr = _bgr_frame(img)
        if not is_ready(bgr, profile):
            return rec, None
        adv = _round_advanced(img, profile, round_no)
        if adv is not None:
            rec["cleared"] = True
            return rec, _seed_from_frame(bgr, profile, adv)
        if not _profile_dot_present(bgr, x, y, profile):
            rec["cleared"] = True
            return rec, None
        time.sleep(RETRY_WAIT)
        if not _click_dot(win, x, y, 1, prefix, profile):
            return rec, None
        rec["retry"] = time.time()
        tries += 1
        log(f"[{prefix}] {profile.phase_name}：@({x},{y}) 补擦一次"
            f"（第 {tries}/{RETRY_MAX} 次）", "SYS")
        time.sleep(PURIFY_WAIT)
        img = win.capture(force_activate=False)
        if img is None:
            return rec, None
        bgr = _bgr_frame(img)
        if not is_ready(bgr, profile):
            return rec, None
        adv = _round_advanced(img, profile, round_no)
        if adv is not None:
            rec["cleared"] = True
            return rec, _seed_from_frame(bgr, profile, adv)
        rec["cleared"] = not _profile_dot_present(bgr, x, y, profile)
        if rec["cleared"]:
            return rec, None
    return rec, None


def _purify_dots(win, dots, profile, prefix, round_no=None):
    """逐点净化本轮黑点：每点同一坐标两击，整批点完统一复检/补擦。

    提速设计（2026-11-30 用户反馈「点得太慢」，原实现 ~1.2s/点）：
    - 每点只截一帧：下一对点击前的面板锚点复核帧顺带回查上一对的残留
      （距其擦净点击 ≥DOT_GAP，已过消散动画主要时段）；疑似残留只
      记账，不打断点击节奏。
    - 整批点完再统一复检（距各点擦净 ≥1s，动画残影已排除）确认残留
      才单点补擦（见 _retry_dot），复检比原「0.35s + 0.15s」更充分。
    - 两击走 rapid_click_burst（一对含间隔 ~0.3s），替代逐击 human_click
      （一对 ~0.52s）。
    点击前面板锚点必须用新鲜帧判定；未命中/截帧失败立即停手，绝不在
    面板可能已关闭时继续点击（防坐标落到世界导致人物走动）。

    收尾复检先判定是否已换批（见 _round_advanced）：最后一点擦净后游
    戏立即切下一批记忆阶段，复检帧上的深色点多半是新一批黑点；换批则
    本批全部记已擦净，并把当帧黑点检出作为新一批记忆种子返回（见
    play 的种子接管），绝不补擦。返回 (recs, seed)。
    """
    recs = []
    unverified = []          # 已两击、尚未确认擦净的点（下一帧/终局复检）
    next_seed = None
    for idx, (x, y) in enumerate(dots, 1):
        time.sleep(DOT_GAP)
        bgr = _capture_bgr(win)
        if bgr is None:
            log(f"[{prefix}] {profile.phase_name}：截帧失败，停止擦拭"
                f"（已处理 {len(recs)}/{len(dots)}）", "WARN")
            break
        if not is_ready(bgr, profile):
            log(f"[{prefix}] {profile.phase_name}：面板已关闭，停止擦拭"
                f"（已处理 {len(recs)}/{len(dots)}）", "WARN")
            break
        still = []
        for rec in unverified:      # 上一对残留回查（同帧复用）
            if _profile_dot_present(bgr, rec["x"], rec["y"], profile):
                still.append(rec)
            else:
                rec["cleared"] = True
        unverified = still
        log(f"[{prefix}] {profile.phase_name}：擦拭第 {idx}/{len(dots)} "
            f"个位置 @({x},{y})", "INFO")
        rec = {"x": x, "y": y, "t1": time.time(), "t2": 0.0, "retry": 0.0,
               "cleared": None}
        if not _click_dot(win, x, y, 2, prefix, profile):
            recs.append(rec)
            break
        rec["t2"] = time.time()
        recs.append(rec)
        unverified.append(rec)
    # ---- 终局复检 + 补擦（整批点完 ≥1s，动画残影已排除）----
    if unverified:
        time.sleep(PURIFY_WAIT)
        img = win.capture(force_activate=False)
        bgr = None if img is None else _bgr_frame(img)
        if bgr is not None and is_ready(bgr, profile):
            adv = _round_advanced(img, profile, round_no)
            if adv is not None:
                # 已换批：本批全部擦净，复检帧上的深色点是新一批记忆点
                for rec in unverified:
                    rec["cleared"] = True
                next_seed = _seed_from_frame(bgr, profile, adv)
            else:
                for rec in unverified:
                    rec["cleared"] = not _profile_dot_present(
                        bgr, rec["x"], rec["y"], profile)
                for rec in unverified:
                    if rec["cleared"] is not False:
                        continue
                    rec, seed = _retry_dot(win, rec, profile, prefix,
                                           round_no)
                    if seed is not None:
                        next_seed = seed
                        break
                if next_seed is not None:
                    # 补擦途中换批：本批已擦净，残留判定全部改正
                    for rec in unverified:
                        rec["cleared"] = True
        # 帧不可用/面板已关闭：保持未复检，不再点击
    for rec in recs:
        state = "已擦净" if rec["cleared"] else \
            ("仍有残留" if rec["cleared"] is False else "未复检")
        retry = f"，补擦 {_ts(rec['retry'])}" if rec["retry"] else ""
        log(f"[{prefix}] {profile.phase_name}：@({rec['x']},{rec['y']}) "
            f"两击 {_ts(rec['t1'])}~{_ts(rec['t2'])}{retry}，{state}", "SYS")
    return recs, next_seed


def play(win, first_img=None, prefix="300环", profile=CHENAI):
    """记忆黑点小游戏闭环（阻塞到面板关闭/倒计时耗尽/超时）。

    流程：规则面板出现「开始」即点击 → 等待黑点出现（记忆阶段，跨轮询
    记录坐标，命中 ≥2 次确认）→ 底部提示切换为点击阶段（或黑点连续
    消失 3 轮兜底）→ 对记录坐标逐点两下（浮现→擦净，残留补点）→
    等待下一批黑点（顶部「第 N 次…」递增），循环到倒计时耗尽/面板
    关闭。面板以锚点模板在场判定，连续 3 轮未命中即结束。

    返回 (是否至少完成一批, 描述)。
    """
    t_start = time.time()
    deadline = t_start + GAME_TIMEOUT
    log(f"[{prefix}] {profile.phase_name}小游戏开始 "
        f"{time.strftime('%H:%M:%S')}，黑点检测区 {profile.region}", "SYS")
    debug_overlay.set_phase(profile.phase_name)
    results = []              # 已完成批次记录
    entries = []              # 当前记忆阶段跨轮询黑点记录
    phase = "wait"            # wait=等黑点 / memory=记忆阶段
    cur = None                # 当前批次记录
    round_no = None
    remain = None
    stage = None              # 底部提示阶段（memory/click/None）
    stage_at = 0.0            # 阶段提示最近一次变化时间（防旧提示误切换）
    memory_started = 0.0
    round_done_at = 0.0
    top_miss = 0
    panel_miss = 0
    dots_gone = 0
    zero_polls = 0
    last_top_ocr = 0.0
    last_bottom_ocr = 0.0
    bottom_cache = {"crop": None, "text": None, "ocr_at": 0.0}
    start_attempts = 0
    last_start_at = 0.0
    img = first_img
    reason = "超时"
    while time.time() < deadline:
        tick = time.time()
        if img is None:
            img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.1)
            continue
        bgr = _bgr_frame(img)
        now = time.time()

        # ---- 面板锚点在场判定（模板，条带匹配 ~10ms）----
        if is_ready(bgr, profile):
            panel_miss = 0
        else:
            panel_miss += 1
            if panel_miss >= PANEL_MISS_POLLS:
                reason = "面板已关闭"
                break

        # ---- 规则面板「开始」按钮（点击后消失，限次防连点）----
        if start_attempts < START_RETRY \
                and now - last_start_at >= START_RETRY_GAP:
            pt = _start_center(bgr, profile)
            if pt is not None:
                last_start_at = now
                start_attempts += 1
                human_click(win, pt[0], pt[1])
                log(f"[{prefix}] {profile.phase_name}：已点击规则面板"
                    f"「开始」@({pt[0]},{pt[1]})", "SYS")
                img = None
                continue

        # ---- 顶部：轮次 / 剩余倒计时 / 结算文字（限频 OCR）----
        if now - last_top_ocr >= TOP_OCR_INTERVAL:
            last_top_ocr = now
            top = _ocr(img, profile.top_region)
            rnd, sec = parse_top(top)
            if top_present(top, profile):
                top_miss = 0
                if rnd is not None:
                    if round_no is not None and rnd != round_no:
                        log(f"[{prefix}] {profile.phase_name}：进入第 {rnd} "
                            f"次（上一批第 {round_no} 次）", "SYS")
                    round_no = rnd
                if sec is not None:
                    remain = sec
                    zero_polls = 0 if sec > 0 else zero_polls + 1
            else:
                top_miss += 1
            if top and any(k in _norm(top)
                           for k in profile.end_keywords):
                reason = f"结算文字「{top}」"
                break
            if zero_polls >= profile.zero_polls and phase == "wait":
                reason = f"倒计时耗尽（第 {round_no} 次）"
                break
        if top_miss >= PANEL_MISS_POLLS:
            reason = "面板已关闭（顶部文字连续缺失）"
            break

        # ---- 底部阶段提示（差分门 + 限频）----
        if now - last_bottom_ocr >= BOTTOM_OCR_INTERVAL:
            last_bottom_ocr = now
            force = now - bottom_cache.get("ocr_at", 0.0) \
                >= BOTTOM_OCR_FORCE
            new_stage = stage_hint(
                _text_gated(img, profile.bottom_region, bottom_cache,
                            force=force), profile)
            if new_stage is not None and new_stage != stage:
                stage = new_stage
                stage_at = now

        # ---- 黑点检测（每轮询一帧，同帧复用）----
        dets = _profile_dots(bgr, profile)

        if phase == "wait":
            # 上轮擦净后的浮现态可能仍暗于阈值：完成后至少静默 1s；
            # 底部仍是点击提示时不开始新记忆记录（宽限结束仍允许，
            # 防提示 OCR 卡住导致新批次永远不记录）
            since_done = now - round_done_at
            allow_new = since_done >= NEW_ROUND_QUIET and (
                stage != "click" or since_done >= NEW_ROUND_GRACE)
            if dets and allow_new:
                entries = []
                track_dots(entries, dets, now)
                cur = {"round": round_no, "remain": remain,
                       "dots": pick_dots(entries),
                       "seen_at": now, "clicks": []}
                phase = "memory"
                memory_started = now
                dots_gone = 0
                log(f"[{prefix}] {profile.phase_name}：记忆阶段检测到黑点 "
                    f"{len(dets)} 个（第 {round_no} 次，剩余 {remain}s），"
                    f"坐标 {cur['dots']}，观察中", "SYS")
        elif phase == "memory":
            if dets:
                track_dots(entries, dets, now)
                new_dots = pick_dots(entries)
                if new_dots and new_dots != cur["dots"]:
                    # 黑点数量/位置与记录不符：以当前帧视觉结果为准
                    cur["dots"] = new_dots
                dots_gone = 0
            else:
                dots_gone += 1
            # 只认「记忆阶段开始后新出现」的点击提示（规则面板自带
            # 点击提示，旧提示不能触发切换）
            stage_click = stage == "click" \
                and stage_at >= memory_started + MEMORY_MIN_SEC
            switched = stage_click or dots_gone >= DOTS_GONE_POLLS
            if switched:
                cur["dots"] = pick_dots(entries)
                cur["remain"] = remain
                cur["round"] = round_no
                if not cur["dots"]:
                    log(f"[{prefix}] {profile.phase_name}：记忆阶段切换时"
                        f"未记录到黑点坐标，等待下一批", "WARN")
                    phase = "wait"
                    cur = None
                else:
                    why = "底部提示切换" if stage_click else "黑点消失兜底"
                    log(f"[{prefix}] {profile.phase_name}：阶段切换（{why}），"
                        f"进入点击擦拭，坐标 {cur['dots']}", "SYS")
                    cur["clicks"], seed = _purify_dots(
                        win, cur["dots"], profile, prefix,
                        round_no=cur.get("round"))
                    results.append(cur)
                    ok_n = sum(1 for c in cur["clicks"]
                               if c.get("cleared"))
                    log(f"[{prefix}] {profile.phase_name}：第 {cur['round']} "
                        f"批擦拭完成，确认擦净 {ok_n}/"
                        f"{len(cur['clicks'])} 个位置，等待下一批黑点",
                        "SYS")
                    cur = None
                    entries = []
                    dots_gone = 0
                    if seed is not None:
                        # 收尾帧已进入下一批记忆阶段（新一批黑点已在场）：
                        # 直接接管记忆记录，绕过 NEW_ROUND_QUIET/GRACE
                        # 静默门（静默门只用于判不准是否换批的等待路径）
                        sr = seed.get("round")
                        if sr is not None and round_no is not None \
                                and sr != round_no:
                            log(f"[{prefix}] {profile.phase_name}：进入第 "
                                f"{sr} 次（上一批第 {round_no} 次）", "SYS")
                        if sr is not None:
                            round_no = sr
                        if seed.get("remain") is not None:
                            remain = seed["remain"]
                        zero_polls = 0
                        dets = seed.get("dets") or []
                        if dets:
                            track_dots(entries, dets, seed["seen_at"])
                            cur = {"round": round_no, "remain": remain,
                                   "dots": pick_dots(entries),
                                   "seen_at": seed["seen_at"],
                                   "clicks": []}
                            phase = "memory"
                            memory_started = seed["seen_at"]
                            log(f"[{prefix}] {profile.phase_name}：记忆阶段"
                                f"检测到黑点 {len(dets)} 个（第 {round_no} "
                                f"次，剩余 {remain}s），坐标 {cur['dots']}，"
                                f"观察中", "SYS")
                        else:
                            # 已确认换批但本帧黑点未渲染：跳过静默门，
                            # 下一帧见黑点即开始记录
                            phase = "wait"
                            round_done_at = 0.0
                    else:
                        phase = "wait"
                        round_done_at = time.time()
                    # 保留 stage（无种子路径通常仍为 click）：新批次等待
                    # 期间靠它拦住残留浮现误检，下一批记忆提示 OCR 会覆盖
                    img = None  # 点击后画面已变：下轮重新截帧
                    continue

        img = None
        rem = POLL_INTERVAL - (time.time() - tick)
        if rem > 0:
            time.sleep(rem)

    # 非正常关闭（超时/结算）且面板仍在：Esc 兜底关闭，防模态面板
    # 残留挡住后续任务跟踪（先复核面板在场，防 Esc 落到游戏世界开菜单）
    if reason != "面板已关闭" and not reason.startswith("面板已关闭"):
        check = win.capture(force_activate=False)
        if check is not None and is_ready(_bgr_frame(check), profile):
            log(f"[{prefix}] {profile.phase_name}：{reason}，面板仍在，"
                f"Esc 兜底关闭", "WARN")
            _press_esc(win)

    # ---- 最终输出（每批坐标/两次点击时间/净化结果）----
    for r in results:
        clicks_desc = "；".join(
            f"({c['x']},{c['y']}) 浮现 {_ts(c['t1'])} / 擦净 "
            f"{_ts(c['t2'])}"
            f"{'（已擦净）' if c.get('cleared') else ''}"
            f"{'（残留）' if c.get('cleared') is False else ''}"
            f"{'（未复检）' if c.get('cleared') is None else ''}"
            for c in r.get("clicks") or [])
        log(f"[{prefix}] {profile.phase_name} 第 {r.get('round')} 批"
            f"（剩余 {r.get('remain')}s）：黑点 "
            f"{[tuple(d) for d in r.get('dots') or []]}；"
            f"{clicks_desc or '(无点击记录)'}", "SYS")
    total = sum(len(r.get("clicks") or []) for r in results)
    ok_n = sum(1 for r in results for c in r.get("clicks") or []
               if c.get("cleared"))
    cost = time.time() - t_start
    log(f"[{prefix}] {profile.phase_name}结束（{reason}）：共 "
        f"{len(results)} 批 / {total} 个位置，确认擦净 {ok_n} 个，"
        f"用时 {cost:.1f}s", "SYS")
    return bool(results), (f"{profile.phase_name}小游戏结束（{reason}，"
                           f"{len(results)} 批，确认擦净 {ok_n}/{total}）")
