"""名望·三尸为乱（鬼族）「鬼手寻踪」小游戏（诡异墓碑抓诡异尸虫）。

流程（2026-12-28 实机探针标定，同日实机通关并进入战斗）：
- 平顶山(10,127) 诡异墓碑对话选「给他拽出来！」后出现「鬼手寻踪」窗口
  （标题模板 mingwang_guishouxunzong.png，窗口位置固定）。初始只有
  「观看」按钮；点击后墓碑上 4 个绿色尸虫按顺序依次显现（每个约
  0.6~1.0s，首次显现后累计保持，全部显现后同时消失，演示约 2.5~3s），
  倒计时 100s 起，按钮变为「↻（重播）+ 确认」。
- 演示结束后**直接**点击墓碑上的 4 个尸虫位置（无需先点确认；点击即
  显现该位置尸虫，累计保持），按演示顺序点完 4 个后点击「确认」提交。
  成功：弹「少侠按照诡异尸虫行动的轨迹，抓出了诡异尸虫！」并关闭窗口
  进入战斗（2 只诡尸虫，战斗由 follow_task/battle 线程托管）；失败：
  弹「请少侠按照正确的顺序，追击诡异尸虫的行动，这样才能抓出诡异
  尸虫！」并重置回「观看」状态。
- 四个尸虫位置固定（2026-12-28 两次演示实测位置一致；出现顺序同款
  同魔取仙丹按帧记录、不写死）：左(506,388) / 上(565,357) /
  右(628,391) / 下(506,458)。
- 绿色虫体判定：RGB 满足 G≥120 且 G-R≥40 且 G-B≥20 的像素数。
  实机逐帧标定：4 个 ROI 亮起 255/264/259/259 px，空墓碑帧 0~1 px，
  阈值 110 双侧留大余量（同 魔取仙丹 光翼掩码标定法）。
- 按钮区 OCR 三态：观看 / 观看中 / 确认；重播按钮 ↻ 在确认左侧
  （实机 f_045 帧量得中心 (747,532)）。

本模块只依赖 core/device（不 import tasks/*），import 期零副作用；
触发 armed/限频由 mingwang 任务侧控制（对齐 魔取仙丹/moqushendan）。
"""
import time

import numpy as np

from ..core.app_utils import human_click, log, norm_text
from ..device import map as game_map
from ..device.map import bgr_frame as _bgr_frame

# 窗口标题模板（res/img/mingwang_guishouxunzong.png，132x47，2026-12-28
# 实机帧裁取）。窗口位置固定，标题匹配限定标题条带：正样本帧 1.000、
# 战斗/对话/世界帧最高 0.324（阈值 0.8 余量充足）。
GUISHOU_TITLE_ICON = "mingwang_guishouxunzong.png"
GUISHOU_TITLE_THRESHOLD = 0.8
GUISHOU_TITLE_REGION = (650, 280, 990, 380)  # 标题条带（窗口内固定）
# 窗口检测 armed 参数（mingwang 任务侧使用：点「给他拽出来！」后开启）
GUISHOU_GAME_ARM_TIMEOUT = 20.0
GUISHOU_CHECK_INTERVAL = 1.0
# 窗口按钮：观看/确认同位置；重播按钮 ↻ 在其左侧（演示结束后出现）
GUISHOU_BTN_POS = (818, 533)
GUISHOU_REPLAY_POS = (747, 532)
GUISHOU_BTN_REGION = (740, 505, 900, 585)   # 按钮+倒计时 OCR 区
# 四个尸虫位置：名称、绿色掩码 ROI、点击点（2026-12-28 实机标定；
# 点击点=虫体主块中心，已验证点击后对应尸虫显现）
GUISHOU_WORMS = (
    {"name": "左", "roi": (480, 358, 536, 426), "click": (506, 388)},
    {"name": "上", "roi": (542, 326, 600, 400), "click": (565, 357)},
    {"name": "右", "roi": (605, 360, 662, 432), "click": (628, 391)},
    {"name": "下", "roi": (483, 430, 536, 497), "click": (506, 458)},
)
# 绿色虫体掩码（见模块 docstring 标定值）；亮起判定阈值
GUISHOU_GREEN_MIN = 110
_GREEN_G, _GREEN_GR, _GREEN_GB = 120, 40, 20
GUISHOU_DEMO_TIMEOUT = 15.0         # 演示录制超时（秒；实测演示 ~2.5-3s）
GUISHOU_POLL = 0.08                # 演示录制截帧间隔（秒）
GUISHOU_OFF_CONFIRM = 2            # 「全部消失」连续轮数（防渲染瞬态误判结束）
GUISHOU_BTN_TIMEOUT = 6.0          # 等待按钮文案可读的时限（秒）
GUISHOU_DEMO_WAIT = 12.0           # 进入时演示已在进行的等待上限（秒）
GUISHOU_INPUT_GAP = 0.3            # 按序点击尸虫的间隔（秒；响应窗口 0.3~0.5s）
GUISHOU_SUBMIT_WAIT = 0.5          # 提交「确认」后等待结算（秒）
GUISHOU_SUCCESS_TIMEOUT = 4.0      # 提交后等待窗口关闭的时限（秒）
GUISHOU_CLOSE_POLLS = 2            # 标题连续未命中轮数 → 窗口已关闭
GUISHOU_PLAY_ATTEMPTS = 3          # 录制/输入失败重试次数
GUISHOU_OCR_SCORE = 0.55           # 区域 OCR 置信度下限（项目统一）
GUISHOU_SETTLE = 0.4               # 通用短等待（秒）
# 按钮三态（「观看中」须先于「观看」判定——前者是后者子串）
_ACTION_LABELS = ("观看中", "确认", "观看")
# 墓碑对话文案（DIALOG_OPTION_MAP 键，「给他拽出来！」选项点击后 arm）
GUISHOU_DIALOG_TEXT = "陈旧的墓碑"
# 窗口检测 armed 状态（mingwang 任务侧：点「给他拽出来！」后开启、
# 限频检测，命中即阻塞游玩）
_guishou_armed_at = 0.0
_guishou_last_check = 0.0


def _arm_guishou_check():
    """arm 「鬼手寻踪」窗口检测窗口（点「给他拽出来！」成功后调用）。"""
    global _guishou_armed_at, _guishou_last_check
    _guishou_armed_at = time.time()
    _guishou_last_check = 0.0
    log(f"[名望] 已点击「给他拽出来！」，开启鬼手寻踪窗口检测"
        f"（{GUISHOU_GAME_ARM_TIMEOUT}s 内有效）", "SYS")


def _reset_guishou_state():
    """复位鬼手寻踪 armed 状态（新任务领取成功/跨任务防残留）。"""
    global _guishou_armed_at, _guishou_last_check
    _guishou_armed_at = 0.0
    _guishou_last_check = 0.0


def _maybe_play_guishou(win):
    """armed 窗口内检测鬼手寻踪窗口并阻塞游玩，返回是否已处理。

    点「给他拽出来！」后 arm（_arm_guishou_check）；armed 窗口内按
    GUISHOU_CHECK_INTERVAL 限频匹配窗口标题 mingwang_guishouxunzong.png，
    窗口出现即阻塞执行 play_guishou（观看/重播演示→记录顺序→按序点击
    四个尸虫→确认提交），窗口关闭即成功（随后进入战斗，follow/battle
    线程托管）。未 armed/限频未到/未命中返回 False（热路径零成本）。
    """
    global _guishou_armed_at, _guishou_last_check
    if _guishou_armed_at <= 0:
        return False
    if time.time() - _guishou_armed_at > GUISHOU_GAME_ARM_TIMEOUT:
        _guishou_armed_at = 0.0
        log("[名望] 鬼手寻踪窗口未出现，检测窗口超时", "WARN")
        return False
    now = time.time()
    if now - _guishou_last_check < GUISHOU_CHECK_INTERVAL:
        return False
    _guishou_last_check = now
    img = win.capture(force_activate=False)
    if img is None:
        return False
    if not guishou_present(_bgr_frame(img)):
        return False
    _guishou_armed_at = 0.0
    ok, info = play_guishou(win, prefix="名望")
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    return True


def guishou_present(img_bgr):
    """「鬼手寻踪」窗口是否在场（标题条带模板匹配，不做全帧兜底）。"""
    score, _pt = game_map.best_match_np(
        img_bgr, GUISHOU_TITLE_ICON,
        region=GUISHOU_TITLE_REGION)
    return score >= GUISHOU_TITLE_THRESHOLD


def _green_count(rgb, roi):
    """ROI 内绿色虫体像素数（RGB uint8 帧）。"""
    l, t, r, b = roi
    reg = rgb[t:b, l:r]
    if reg.size == 0:
        return 0
    r_ch = reg[:, :, 0].astype(np.int16)
    g_ch = reg[:, :, 1].astype(np.int16)
    b_ch = reg[:, :, 2].astype(np.int16)
    mask = ((g_ch >= _GREEN_G) & (g_ch - r_ch >= _GREEN_GR)
            & (g_ch - b_ch >= _GREEN_GB))
    return int(mask.sum())


def worm_lit_map(rgb):
    """四个尸虫位置当前显现状态 {名称: bool}（RGB uint8 帧）。"""
    return {w["name"]: _green_count(rgb, w["roi"]) >= GUISHOU_GREEN_MIN
            for w in GUISHOU_WORMS}


def _worm(name):
    """按名称取尸虫配置（录制顺序回放用）。"""
    for w in GUISHOU_WORMS:
        if w["name"] == name:
            return w
    raise KeyError(name)


def _button_label(img):
    """OCR 按钮区，返回 (按钮文案或空串, 全部文案)。

    文案只认「观看中/确认/观看」（按该顺序匹配，防「观看中」被
    「观看」子串抢先）；倒计时行一并返回供日志校准。
    """
    items, _ = game_map.ocr_region(img, GUISHOU_BTN_REGION)
    texts = [norm_text(t) for t, _r, s in items if s >= GUISHOU_OCR_SCORE]
    joined = "".join(texts)
    for label in _ACTION_LABELS:
        if label in joined:
            return label, joined
    return "", joined


def _wait_button_label(win, timeout=GUISHOU_BTN_TIMEOUT):
    """等待按钮文案可读，返回 (文案, 截图帧, 全部文案)。"""
    deadline = time.time() + timeout
    texts = ""
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.2)
            continue
        label, texts = _button_label(img)
        if label:
            return label, img, texts
        time.sleep(0.25)
    return "", None, texts


def _wait_demo_over(win):
    """演示已在进行的等待：返回可操作的按钮文案（观看/确认）或空串。"""
    deadline = time.time() + GUISHOU_DEMO_WAIT
    while time.time() < deadline:
        label, _img, _texts = _wait_button_label(win, timeout=1.0)
        if label in ("确认", "观看"):
            return label
        time.sleep(0.4)
    return ""


def _record_demo(win, prefix=""):
    """观看并记录演示顺序，返回 (顺序列表或 None, 描述)。

    显现状态累计保持到演示结束（实机确认：每个尸虫首次显现后不再消失，
    全部显现后同时消失），因此按「首次显现」的先后记录顺序；收尾条件
    = 四个都显现过且当前全部消失。轮询 0.08s << 实机显现间隔 0.6~1.0s。
    """
    seq, seen = [], set()
    states = {}
    off_polls = 0
    deadline = time.time() + GUISHOU_DEMO_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(GUISHOU_POLL)
            continue
        rgb = np.asarray(img)[:, :, :3]
        states = worm_lit_map(rgb)
        for w in GUISHOU_WORMS:
            name = w["name"]
            if states[name] and name not in seen:
                seen.add(name)
                seq.append(name)
                if prefix:
                    log(f"[{prefix}] 鬼手寻踪演示：尸虫「{name}」显现"
                        f"（{len(seq)}/4）", "INFO")
        if len(seq) == len(GUISHOU_WORMS) and not any(states.values()):
            off_polls += 1
            if off_polls >= GUISHOU_OFF_CONFIRM:
                return seq, f"演示顺序 {'→'.join(seq)}"
        else:
            off_polls = 0
        time.sleep(GUISHOU_POLL)
    return None, (f"演示录制超时（识别 {len(seq)}/4 个，"
                  f"最后状态 {states or '(无)'}）")


def _click_sequence(win, seq, prefix=""):
    """按演示顺序点击四个尸虫位置（点击间隔 INPUT_GAP）。"""
    for name in seq:
        pt = _worm(name)["click"]
        human_click(win, pt[0], pt[1])
        if prefix:
            log(f"[{prefix}] 鬼手寻踪：点击尸虫「{name}」@({pt[0]},{pt[1]})",
                "SYS")
        time.sleep(GUISHOU_INPUT_GAP)


def _window_closed(win):
    """等待窗口关闭（标题模板连续 CLOSE_POLLS 轮未命中）。"""
    deadline = time.time() + GUISHOU_SUCCESS_TIMEOUT
    misses = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is not None:
            if guishou_present(_bgr_frame(img)):
                misses = 0
            else:
                misses += 1
                if misses >= GUISHOU_CLOSE_POLLS:
                    return True, img
        time.sleep(0.4)
    return False, None


def play_guishou(win, prefix="名望"):
    """执行一局「鬼手寻踪」（阻塞至窗口关闭或尝试用尽），返回 (ok, 描述)。

    每轮：读按钮三态 → 观看/重播演示并记录顺序 → 按演示顺序点击四个
    尸虫位置（点击即显现，累计保持）→ 点「确认」提交 → 检查窗口关闭
    （成功标志：关闭后进入战斗）。失败（点击未被接收/顺序错误导致重置）
    重新观看，最多 PLAY_ATTEMPTS 次。
    """
    last_info = "未开始"
    for attempt in range(1, GUISHOU_PLAY_ATTEMPTS + 1):
        label, _img, texts = _wait_button_label(win)
        if label == "观看中":
            # 演示已在跑（窗口刚弹出/上一轮残留）：等结束后重播录制
            label = _wait_demo_over(win)
        clicked_watch = False
        if label == "确认":
            human_click(win, GUISHOU_REPLAY_POS[0], GUISHOU_REPLAY_POS[1])
            log(f"[{prefix}] 鬼手寻踪：演示已结束未录制，点击重播重新观察",
                "INFO")
        elif label == "观看":
            human_click(win, GUISHOU_BTN_POS[0], GUISHOU_BTN_POS[1])
            clicked_watch = True
            log(f"[{prefix}] 鬼手寻踪：点击「观看」，记录尸虫显现顺序", "SYS")
        else:
            last_info = (f"第{attempt}次：按钮文案不可读"
                         f"（OCR {texts or '(空)'}）")
            log(f"[{prefix}] 鬼手寻踪：{last_info}", "WARN")
            time.sleep(GUISHOU_SETTLE)
            continue
        seq, sinfo = _record_demo(win, prefix=prefix)
        if seq is None:
            if not clicked_watch:
                # 重播未生效（演示未启动）：点确认重置回「观看」状态，
                # 下一轮走「观看」重新录制（2026-12-28 实测无输入点确认
                # 会重置回观看按钮）
                human_click(win, GUISHOU_BTN_POS[0], GUISHOU_BTN_POS[1])
                time.sleep(GUISHOU_SETTLE)
            last_info = f"第{attempt}次：{sinfo}"
            log(f"[{prefix}] 鬼手寻踪：{last_info}", "WARN")
            continue
        # 按演示顺序直接点击墓碑上的尸虫（实机确认：演示后无需先点确认，
        # 点击即显现并保持）
        time.sleep(GUISHOU_SETTLE)
        _click_sequence(win, seq, prefix=prefix)
        time.sleep(GUISHOU_SETTLE)
        img = win.capture(force_activate=False)
        lit = (worm_lit_map(np.asarray(img)[:, :, :3]) if img is not None
               else {})
        if not lit or not all(lit.values()):
            last_info = (f"第{attempt}次：按序点击后尸虫未全部显现"
                         f"（{lit or '截图失败'}）")
            log(f"[{prefix}] 鬼手寻踪：{last_info}", "WARN")
            continue
        human_click(win, GUISHOU_BTN_POS[0], GUISHOU_BTN_POS[1])
        time.sleep(GUISHOU_SUBMIT_WAIT)
        closed, _cimg = _window_closed(win)
        if closed:
            return True, (f"鬼手寻踪通过（第{attempt}次，演示顺序 "
                          f"{'→'.join(seq)}）")
        last_info = f"第{attempt}次：提交后窗口未关闭（顺序可能错误）"
        log(f"[{prefix}] 鬼手寻踪：{last_info}，重新观看演示", "WARN")
    return False, f"鬼手寻踪小游戏未通过（{last_info}）"
