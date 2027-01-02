"""名望·魔窟练兵（魔族·中级）：牛魔王 → 「魔王军点兵」记忆动作小游戏。

流程（2027-01-02 实机全流程操作通关并标定，山水云烟-飘过小虎鱼，中级卡片）：
- 山河名望看板接取「魔窟练兵」（中级，卡片描述「兵刃久了不用会生锈，
  长久蛰伏的魔兵亦是如此。」）→ 逆天魔台词「去看看魔王寨的牛魔王 有啥
  需要帮忙的。」+「本日已经完成0个名望日常任务，还可完成5个。」（无选项，
  点屏推进，DIALOG_SKIP_TEXTS）→ 追踪「看看魔王寨的牛魔王有什么需要帮忙
  的。」点绿字「牛魔王」自动寻路到 魔王寨(75,42) → 牛魔王三屏对话
  （DIALOG_OPTION_MAP）：
  ① 「咱们魔族的风格就是：有肉一块吃，有酒一块喝，至于有怪，还是你自己
     杀吧。」（<山河名望>/请教技能/久仰久仰）选「<山河名望>」（与凿石造像
     同屏同选项，表已收录）；
  ② 「一群懒得要死的家伙…都给俺爬起来好好操练去！」（为何要操练？/是逆天
     魔遣我过来帮忙的。/我路过，溜达溜达。）选「是逆天魔遣我过来帮忙的。」；
  ③ 「那正好，俺来出招，少侠就帮忙盯着这群家伙跟着俺操演，好好锻炼一番！」
     （看我的吧！/还是先做一下心理准备吧！）选「看我的吧！」→ 人物传送到
     大唐边境(447,156)，左侧弹出「魔王军点兵」小游戏面板。
- 「魔王军点兵」面板（左缘固定，标题模板 mingwang_moku_biaoti.png 180x37：
  面板帧 1.000 / 非面板帧 ≤0.13，阈值 0.8）：
  - 初始：说明「请按照牛魔王的演练顺序，依次点击对应动作图标，完成点兵。」
    + 状态行「请点击开始」+ 三个动作图标 攻击/防御/施法 + 底部「开始」按钮。
    面板内位置按标题匹配中心（实测 (156,299)）相对偏移换算：开始/重新开始
    按钮 (153,543)=(-3,+244)（两种文案同位置）；图标 攻击(93,447)=(-63,+148)
    / 防御(154,447)=(-2,+148) / 施法(217,447)=(+61,+148)。
  - 点「开始」→ 演示阶段（约 16~17s）：牛魔王每 ~3.1s 喊出一个招式，世界气泡
    （固定区 (640,270)-(840,460)，牛魔王头顶）实时出现：**新气泡出现在底部
    槽位（y≈355-400），旧气泡上移，稳态同屏 2 个（上槽 y≈303-348 = 上一招、
    下槽 = 最新一招）**。台词与动作对应（2027-01-02 用户确认）：
      勇猛直前，无所畏惧 = 攻击（atk）
      无敌牛皮、坚韧不破 = 防御（def）
      紊乱兽元之法，尽在掌握 = 施法（cast）
    每轮招数从气泡 OCR 实时读取（不写死序列/招数）。4 招后出现提示气泡
    「请少侠按照俺演示招式顺序依次演练一遍。」= 演示结束（用户确认）。
  - 提示气泡出现 ~1.6-2s 后进入作答：状态行变「剩余5秒」倒计时（6s 窗口）。
    **按演示顺序逐个点击动作图标**（不是连点一串：实测连点在 2s 受理动画期内
    的后续点击会被吞掉）：
      * 点对：图标亮绿圈、士兵喊「喝/哈」约 2s（状态行空白），提示区记录
        「您点击了一次"X"」；~2.05s 后状态行重新出现「剩余5秒」等下一招；
      * 点错 / 超时：状态行立刻变「失败」+ 牛魔王「别走神！俺们能操练的
        时间不多，专注！！」→ 点「重新开始」重来（重新演示新一局）；
      * 全部按序点完：状态行立刻变「成功」+ 牛魔王「哼，不错，好好操练一番
        …」→ 面板稍后**自动关闭**，追踪「[日常]魔窟练兵[山河名望]」消失 =
        任务完成。
  - 成功后面板自动关闭（实测无需任何点击，约十余秒内关闭）；**任务追踪中
    任务消失后不再继续操作窗口**（用户 2027-01-02 规则）——收尾只截帧被动
    等待标题模板消失，零点击；触发词不在追踪签名内时本模块直接不动作。

import 期零副作用；不 import tasks/*。
"""
import time

from ..core.app_utils import log, human_click
from ..device import map as game_map
from ..device.map import bgr_frame as _bgr_frame
from .mingwang_common import _seal_frame, _seal_sig

# ---- 面板锚点与版式（2027-01-02 实机帧标定）----
MK_TITLE_ICON = "mingwang_moku_biaoti.png"   # 面板标题「魔王军点兵」180x37
MK_TITLE_REGION = (40, 260, 290, 345)        # 标题搜索条带（面板左缘固定）
MK_TITLE_THRESHOLD = 0.8                     # 面板帧 1.000 / 非面板帧 ≤0.13
MK_OCR_SCORE = 0.55                          # 区域 OCR 置信度下限（项目统一）
MK_TASK_KEYWORDS = ("魔窟练兵", "牛魔王")      # 追踪签名触发词（标题/面板说明）
MK_CHECK_INTERVAL = 0.5                      # extras 链面板检测限频（秒）
MK_STATUS_OFF = (-61, 86, 64, 126)           # 状态行 OCR 区 → (95,385,220,425)
MK_BTN_OFF = (-3, 244)                       # 开始/重新开始按钮中心 → (153,543)
# 动作图标：点击中心偏移（相对标题匹配中心）+ 台词特征字（分类用）
MK_ACTIONS = {
    "atk": {"label": "攻击", "offset": (-63, 148), "chars": "勇猛直前畏惧"},
    "def": {"label": "防御", "offset": (-2, 148), "chars": "牛皮坚韧敌破"},
    "cast": {"label": "施法", "offset": (61, 148),
             "chars": "紊乱兽元掌握之法"},
}
MK_ACTION_MIN_HITS = 2     # 特征字命中数下限（抗 OCR 形近误读：勇狂直前/
                           # 素乱兽元/无散牛皮 等仍可分类，瞬态乱码判 None）

# ---- 演示气泡录制（牛魔王头顶固定区，2027-01-02 实机标定）----
MK_BUBBLE_REGION = (640, 270, 840, 460)
MK_TOP_FILTER = (296, 353)     # 上槽行：行顶 ≥296 且行底 ≤353（上一招）
MK_BOT_FILTER = (353, 410)     # 下槽行：行顶 ≥353 且行底 ≤410（最新一招；
                               # 行底上限排除 y446+ 的玩家名「斧头帮小虾米」）
MK_PAIR_CONFIRM = 2            # 同一 (上槽, 下槽) 动作对连续轮询数（稳态确认）
MK_PROMPT_KEYWORDS = ("请少侠", "演示", "演练", "招式", "顺序")
MK_POLL = 0.05                 # 气泡轮询间隔（秒）
MK_DEMO_TIMEOUT = 30.0         # 演示录制超时（秒；实测点开始→提示 ~17s）
MK_STATUS_CHECK_INTERVAL = 1.0  # 演示录制中状态行抽查间隔（秒，早退用）

# ---- 作答阶段 / 整局重试 ----（2027-01-02 实机时序：点击受理 <0.1s、
# 士兵动作 ~2.05s 后重新出现「剩余5秒」、点错/超时立刻「失败」）
MK_STATUS_POLL = 0.08
MK_COUNTDOWN_TIMEOUT = 12.0    # 等作答倒计时「剩余」出现（实测 ~2s）
MK_ACK_TIMEOUT = 1.5           # 点击后等受理（「剩余」消失 / 成功 / 失败）
MK_SUCCESS_TIMEOUT = 4.0       # 最后一招后等「成功」结算
MK_PLAY_ATTEMPTS = 4           # 整局重试上限（失败→重新开始）
MK_TOTAL_TIMEOUT = 180.0       # 小游戏总时限（秒）
MK_CLOSE_TIMEOUT = 45.0        # 成功后等面板自动关闭（被动等待，零点击）
MK_SETTLE = 0.4
MK_RETRY_GAP = 5.0             # play 整体失败后的重进退避（秒）
MK_PLAY_FAIL_MAX = 3           # 连续 play 失败次数上限（防异常状态下无限空转）

_mk_last_check = 0.0           # extras 链面板检测限频时间戳
_mk_next_try = 0.0             # 重进退避截止时间戳
_mk_fail_streak = 0            # 连续 play 整体失败次数（成功/新领取复位）


def _reset_moku_state():
    """魔窟练兵状态复位（新任务领取成功/跨任务防残留）。"""
    global _mk_last_check, _mk_next_try, _mk_fail_streak
    _mk_last_check = 0.0
    _mk_next_try = 0.0
    _mk_fail_streak = 0


def _mk_trigger(sig):
    """追踪面板文案是否触发魔窟练兵流程（标题/面板说明含触发词）。"""
    return any(kw in sig for kw in MK_TASK_KEYWORDS)


def _classify_bubble(text):
    """气泡文本 → 动作键（atk/def/cast）或 None（特征字命中数判定）。"""
    t = (text or "").replace(" ", "")
    if not t:
        return None
    best, best_hits = None, 0
    for key, cfg in MK_ACTIONS.items():
        hits = sum(1 for ch in cfg["chars"] if ch in t)
        if hits > best_hits:
            best, best_hits = key, hits
    return best if best_hits >= MK_ACTION_MIN_HITS else None


def _is_prompt(text):
    """是否提示气泡「请少侠按照俺演示招式顺序依次演练一遍。」。"""
    return any(kw in text for kw in MK_PROMPT_KEYWORDS)


def _status_region(pt):
    """状态行 OCR 区（标题匹配中心相对偏移）。"""
    dx0, dy0, dx1, dy1 = MK_STATUS_OFF
    return (pt[0] + dx0, pt[1] + dy0, pt[0] + dx1, pt[1] + dy1)


def _read_status(img, pt):
    """状态行 OCR 文本：请点击开始 / 剩余N秒 / 失败 / 成功 / 空（动画中）。"""
    items, _ = game_map.ocr_regions(img, [_status_region(pt)])
    return "".join(t for t, r, s in items if s >= MK_OCR_SCORE)


def _status_kind(st):
    """状态行分类：ready/fail/countdown/success/idle。"""
    if "成功" in st:
        return "success"
    if "失败" in st:
        return "fail"
    if "剩余" in st:
        return "countdown"
    if "开始" in st:
        return "ready"
    return "idle"


def _wait_status(win, pt, pred, timeout, confirm=1):
    """轮询状态行直到 pred(text) 连续 confirm 次成立。

    返回 (是否命中, 最后一次状态文本, 命中帧或 None)。confirm=2 用于
    「剩余消失」这类需要过滤单帧 OCR 漏读的判断（防误判已受理）。
    """
    deadline = time.time() + timeout
    last = ""
    streak = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(MK_STATUS_POLL)
            continue
        st = _read_status(img, pt)
        last = st
        if pred(st):
            streak += 1
            if streak >= confirm:
                return True, st, img
        else:
            streak = 0
        time.sleep(MK_STATUS_POLL)
    return False, last, None


def _record_demo(win, pt, prefix=""):
    """录制牛魔王演示顺序，提示气泡出现即返回 (seq 或 None, 描述)。

    稳态槽位对确认：同一 (上槽, 下槽) 动作对连续 MK_PAIR_CONFIRM 次轮询
    一致才确认新招式；要求 上槽 == 上一招（连续同招式 (X,X) 也可确认），
    瞬态滑动/半遮挡帧产生的其他组合一律拒绝。演示中途抽查状态行：
    出现「失败/剩余/成功」（外因中断/漏录提示气泡）提前返回 None。
    """
    seq = []
    cur_bottom = None
    last_pair = None
    pending_pair = None
    pending_cnt = 0
    deadline = time.time() + MK_DEMO_TIMEOUT
    next_status_check = time.time() + MK_STATUS_CHECK_INTERVAL
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(MK_POLL)
            continue
        items, _ = game_map.ocr_regions(img, [MK_BUBBLE_REGION])
        items = [(t, r, s) for t, r, s in items if s >= MK_OCR_SCORE]
        full = "".join(t for t, r, s in items)
        if _is_prompt(full):
            labels = "→".join(MK_ACTIONS[k]["label"] for k in seq)
            if not seq:
                return None, f"识别到提示气泡但未录到任何招式（OCR {full}）"
            if prefix:
                log(f"[{prefix}] 魔窟练兵演示录制完成：{len(seq)} 招 {labels}",
                    "SYS")
            return seq, f"演示 {len(seq)} 招 {labels}"
        top = "".join(t for t, r, s in items
                      if MK_TOP_FILTER[0] <= r[1] and r[3] <= MK_TOP_FILTER[1])
        bot = "".join(t for t, r, s in items
                      if MK_BOT_FILTER[0] <= r[1] and r[3] <= MK_BOT_FILTER[1])
        pair = (_classify_bubble(top), _classify_bubble(bot))
        if pair == pending_pair:
            pending_cnt += 1
        else:
            pending_pair = pair
            pending_cnt = 1
        cb = pair[1]
        if pending_cnt >= MK_PAIR_CONFIRM and cb is not None \
                and pair != last_pair:
            ok = ((cur_bottom is None and pair[0] is None)
                  or (cur_bottom is not None and pair[0] == cur_bottom))
            if ok:
                seq.append(cb)
                cur_bottom = cb
                last_pair = pair
                if prefix:
                    log(f"[{prefix}] 魔窟练兵演示第 {len(seq)} 招："
                        f"{MK_ACTIONS[cb]['label']}（{full}）", "INFO")
        now = time.time()
        if now >= next_status_check:
            next_status_check = now + MK_STATUS_CHECK_INTERVAL
            st = _read_status(img, pt)
            if "失败" in st or "成功" in st:
                return None, f"演示中途状态异常（{st}）"
            if "剩余" in st:
                return None, "演示结束但未录到提示气泡（已进入倒计时）"
        time.sleep(MK_POLL)
    return None, (f"演示录制超时（已录 {len(seq)} 招 "
                  f"{'→'.join(MK_ACTIONS[k]['label'] for k in seq) or '无'}）")


def _play_input(win, pt, seq, prefix=""):
    """作答阶段：按演示顺序逐个点击图标，返回 (是否成功, 描述)。

    每个动作前等状态行出现「剩余」（倒计时窗口）；点击后确认「剩余」消失
    （受理 → 约 2s 士兵动作动画，随后重新出现「剩余」）；点击未被受理时
    补点一次（动画期重复点击会被游戏忽略，无害）；出现「失败」立即返回
    失败（点错即判负）。最后一招后等「成功」结算。
    """
    total = len(seq)
    if total == 0:
        return False, "作答序列为空"
    for i, key in enumerate(seq):
        label = MK_ACTIONS[key]["label"]
        last = i == total - 1
        ok, st, _img = _wait_status(
            win, pt, lambda s: ("剩余" in s) or ("失败" in s),
            MK_COUNTDOWN_TIMEOUT)
        if not ok:
            return False, f"第{i + 1}招「{label}」前等待作答倒计时超时（{st!r}）"
        if "失败" in st:
            return False, f"第{i + 1}招「{label}」前本局已判失败"
        ax, ay = MK_ACTIONS[key]["offset"]
        x, y = pt[0] + ax, pt[1] + ay
        human_click(win, x, y)
        if prefix:
            log(f"[{prefix}] 魔窟练兵作答：第{i + 1}/{total}招点击「{label}」"
                f"@({x},{y})", "SYS")
        ack, st2, _img2 = _wait_status(
            win, pt, lambda s: "剩余" not in s, MK_ACK_TIMEOUT, confirm=2)
        if not ack:
            # 点击可能被吞（瞬态）：补点一次同图标（受理后的动画期重复点击
            # 被游戏忽略，无害）
            human_click(win, x, y)
            ack, st2, _img2 = _wait_status(
                win, pt, lambda s: "剩余" not in s, MK_ACK_TIMEOUT, confirm=2)
        if not ack:
            return False, f"第{i + 1}招「{label}」点击未被受理（{st2!r}）"
        if "失败" in st2:
            return False, f"第{i + 1}招「{label}」点击后判失败（次序/时机错误）"
        if last:
            ok3, st3, _img3 = _wait_status(
                win, pt, lambda s: ("成功" in s) or ("失败" in s),
                MK_SUCCESS_TIMEOUT)
            if not ok3:
                return False, f"最后一招「{label}」后未见成功结算（{st3!r}）"
            if "失败" in st3:
                return False, f"最后一招「{label}」后判失败"
            labels = "→".join(MK_ACTIONS[k]["label"] for k in seq)
            return True, f"魔窟练兵作答成功（{total} 招 {labels}）"
    return False, "作答未完成（序列提前结束）"


def _wait_success_close(win, pt, info=""):
    """成功结算后被动等待面板自动关闭（零点击），返回 (True, 描述)。

    用户规则（2027-01-02）：任务追踪中任务消失后不再继续操作窗口。成功
    后面板由游戏自行关闭（实测无需点击，约十余秒内关闭）；这里只截帧
    复查标题模板是否消失，不点任何面板/追踪控件。
    """
    deadline = time.time() + MK_CLOSE_TIMEOUT
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is not None:
            score, _pt = game_map.best_match_np(
                _bgr_frame(img), MK_TITLE_ICON, region=MK_TITLE_REGION)
            if score < MK_TITLE_THRESHOLD:
                return True, f"{info}；面板已自动关闭，任务完成"
        time.sleep(0.5)
    return True, f"{info}；面板自动关闭等待超时（不追加操作）"


def play_moku(win, title_pt, prefix="名望"):
    """执行「魔王军点兵」小游戏（阻塞至成功面板关闭或重试上限），返回
    (ok, 描述)。

    每局：读状态行 → 「请点击开始」/「失败」时点「开始」/「重新开始」→
    录制演示 → 按序作答；作答成功即进入被动收尾等待（_wait_success_close）。
    作答失败（点错/超时）或状态「失败」→ 下一轮点「重新开始」再录一局，
    最多 MK_PLAY_ATTEMPTS 局。进入时若局已在进行中（倒计时/演示，序列
    未知）→ 等本局失败后再重新开始。面板不在场立即返回失败。
    """
    deadline = time.time() + MK_TOTAL_TIMEOUT
    last_info = "未开始"
    attempts = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.2)
            continue
        score, pt = game_map.best_match_np(
            _bgr_frame(img), MK_TITLE_ICON, region=MK_TITLE_REGION)
        if score < MK_TITLE_THRESHOLD:
            return False, f"魔王军点兵面板不在场（{last_info}）"
        st = _read_status(img, pt)
        kind = _status_kind(st)
        if kind == "success":
            return _wait_success_close(win, pt, last_info)
        if kind == "idle":
            # 过渡帧或演示进行中：稍后复读（演示结束会进入倒计时/失败）
            time.sleep(MK_SETTLE)
            continue
        if kind == "countdown":
            # 局已在进行（非本函数发起的局，序列未知）：等本局判负后再重开
            last_info = "检测到已在进行的作答（序列未知），等本局结束"
            log(f"[{prefix}] 魔窟练兵：{last_info}", "WARN")
            _wait_status(win, pt,
                         lambda s: ("失败" in s) or ("成功" in s)
                         or ("开始" in s), MK_DEMO_TIMEOUT)
            continue
        # kind in ("ready", "fail")：点 开始 / 重新开始
        if attempts >= MK_PLAY_ATTEMPTS:
            return False, (f"魔窟练兵未通过（重试上限 {MK_PLAY_ATTEMPTS} 局，"
                           f"{last_info}）")
        attempts += 1
        bx, by = pt[0] + MK_BTN_OFF[0], pt[1] + MK_BTN_OFF[1]
        label = "开始" if kind == "ready" else "重新开始"
        clicked_ok = False
        for _try in range(3):
            human_click(win, bx, by)
            # 确认点击已生效：状态行离开「请点击开始/失败」进入演示空状态
            # （点击被吞时补点，不重复计局数）
            ok, _st2, _img2 = _wait_status(
                win, pt, lambda s: _status_kind(s) not in ("ready", "fail"),
                MK_ACK_TIMEOUT)
            if ok:
                clicked_ok = True
                break
        if not clicked_ok:
            last_info = f"第{attempts}局：点「{label}」未生效"
            log(f"[{prefix}] 魔窟练兵：{last_info}", "WARN")
            time.sleep(MK_SETTLE)
            continue
        log(f"[{prefix}] 魔窟练兵：第 {attempts}/{MK_PLAY_ATTEMPTS} 局点"
            f"「{label}」@({bx},{by})，开始录制牛魔王演示", "SYS")
        seq, dinfo = _record_demo(win, pt, prefix=prefix)
        if seq is None:
            last_info = f"第{attempts}局：{dinfo}"
            log(f"[{prefix}] 魔窟练兵：{last_info}", "WARN")
            time.sleep(MK_SETTLE)
            continue
        ok, iinfo = _play_input(win, pt, seq, prefix=prefix)
        if ok:
            return _wait_success_close(win, pt, iinfo)
        last_info = f"第{attempts}局：{iinfo}"
        log(f"[{prefix}] 魔窟练兵：{last_info}", "WARN")
        time.sleep(MK_SETTLE)
    return False, f"魔窟练兵未通过（超时，{last_info}）"


def _handle_moku(win, items, img_np):
    """魔窟练兵「魔王军点兵」小游戏入口（follow extras 通道，每轮询一次）。

    触发：追踪面板签名含「魔窟练兵/牛魔王」→ 限频 MK_CHECK_INTERVAL 在
    共享帧上匹配面板标题模板 mingwang_moku_biaoti.png（条带
    MK_TITLE_REGION）；命中即阻塞执行 play_moku 直到成功面板自动关闭/
    重试上限。触发词不在（任务追踪中任务消失=任务完成）或面板未命中返回
    False——任务消失后不再对窗口做任何操作（用户 2027-01-02 规则）。
    play 整体失败后退避 MK_RETRY_GAP 秒并累计失败次数，达 MK_PLAY_FAIL_MAX
    次后停止自动进入并告警一次（新任务领取/成功后复位）。
    返回是否已处理。
    """
    global _mk_last_check, _mk_next_try, _mk_fail_streak
    if not _mk_trigger(_seal_sig(items)):
        return False
    if _mk_fail_streak >= MK_PLAY_FAIL_MAX:
        return False
    now = time.time()
    if now < _mk_next_try or now - _mk_last_check < MK_CHECK_INTERVAL:
        return False
    _mk_last_check = now
    _rgb, bgr = _seal_frame(win, items)
    if bgr is None:
        return False
    score, pt = game_map.best_match_np(bgr, MK_TITLE_ICON,
                                       region=MK_TITLE_REGION)
    if score < MK_TITLE_THRESHOLD:
        return False
    log(f"[名望] 检测到魔王军点兵面板 @({pt[0]},{pt[1]})（匹配 {score:.3f}），"
        f"进入魔窟练兵小游戏", "SYS")
    ok, info = play_moku(win, pt, prefix="名望")
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    if ok:
        _mk_fail_streak = 0
    else:
        _mk_fail_streak += 1
        _mk_next_try = time.time() + MK_RETRY_GAP
        if _mk_fail_streak >= MK_PLAY_FAIL_MAX:
            log(f"[名望] 魔窟练兵连续失败 {MK_PLAY_FAIL_MAX} 次，停止自动进入"
                f"小游戏（检查小游戏流程/窗口状态）", "ERROR")
    return True
