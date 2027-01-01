"""名望·药园虫患（初级）：菖小蒲 → 「拍毒虫」小游戏（复用客栈药圃除害引擎）。

流程（2027-01-01 实机全流程标定，山水云烟-飘过小虎鱼，初级卡片）：
- 山河名望看板接取「药园虫患」（初级，卡片描述「药园毒患横生，且助兽小蒲
  杀灭毒虫。」）→ 瑶姬之魂台词「女儿村的菖小蒲似乎遇到了些麻烦，去看看有
  什么可以帮忙的吧。」（无选项，点屏推进，DIALOG_SKIP_TEXTS）→ 追踪
  「看看女儿村菖小蒲有什么需要帮忙的」点绿字「菖小蒲」自动寻路（长安驿站
  传送到 女儿村(238,51)）到菖小蒲处自动弹三选项对话「药园的毒草真是越长
  越多了，引来了好多毒虫，这些讨厌的毒虫将药草都快啃噬干净了，这可怎么办
  呀！」（女儿村的草药都有剧毒吗/是瑶姬大人遣我过来帮忙的。/我路过，溜达
  溜达。）选「是瑶姬大人遣我过来帮忙的。」（DIALOG_OPTION_MAP）→ 无选项
  台词「少侠来的正好，药园里的毒虫马上要出来进食了，你仔细盯着，待毒虫
  冒头便用这大锤将它打入葫芦里，不过一定要注意，七星虫和银翼虫是药草的
  好朋友，千万不要打错了哦！」点屏推进（DIALOG_SKIP_TEXTS）→ 追踪变为
  「帮菖小蒲消灭毒虫」（绿字「菖小蒲」）。
- 点追踪绿字「菖小蒲」→ 两选项对话「请少侠帮忙消灭毒虫吧！」（开始吧！/
  请容我再做一下心理准备。）选「开始吧！」（DIALOG_OPTION_MAP）→ 弹出
  「拍毒虫」小游戏面板（提示「请在游戏开始后拍打毒虫，不要误伤蜻蜓和七星
  虫哦」+「开始」按钮，实测与客栈药圃除害同款美术：bug_start.png 本面板
  1.000、(679,550) 在 BUG_BUTTON_REGION 内）。
- 小游戏：与客栈药圃除害完全相同，直接复用 minigames/duchong.play(win,
  TASK_TITLE="山河名望", prefix="名望")：点「开始」→ 30 秒倒计时内只拍三种
  毒虫（幼年/成年/彩翼毒虫，DUCHONG_ICONS 15 模板）；「银翼蜻蜓」「七星虫」
  是益虫不点；一局达标后游戏直接弹任务完成对话「多谢少侠帮忙，这下药园的
  药草都能健康成长了！」（无选项；duchong 的对话模板完成信号命中即返回）
  → 点屏关闭 → 追踪面板药园虫患消失 = 任务完成（2027-01-01 实机：1 局
  拍中 16 只即完成）。
- 任务侧只做面板入口检测（本模块 _handle_yaoyuan）：追踪文案含「消灭毒虫/
  菖小蒲」且面板按钮模板命中（开始/重新开始）→ 阻塞执行 duchong.play
  到结束；未命中/退避期返回 False（热路径零成本）。面板按钮触发而非面板
  文案触发（同客栈：面板不是标准对话框，dialog_tpl_gate 会跳过对话区 OCR）。

import 期零副作用；不 import tasks/*。
"""
import time

from ..core.app_utils import log
from . import duchong as _duchong_minigame
from .mingwang_common import TASK_TITLE, _seal_frame, _seal_sig

# 追踪触发词：全流程两阶段都含「菖小蒲」；第二阶段「帮菖小蒲消灭毒虫」。
# 多短词 OR 兜底 OCR 拆行/漏字。
YY_TASK_KEYWORDS = ("消灭毒虫", "菖小蒲")
YY_CHECK_INTERVAL = 0.5   # extras 链面板按钮检测限频（秒，条带匹配 ~10ms）

_yy_last_check = 0.0      # 上次面板按钮检测时间（限频）


def _reset_yaoyuan_state():
    """药园虫患状态复位（新任务领取成功/跨任务防残留）。"""
    global _yy_last_check
    _yy_last_check = 0.0


def _yy_trigger(sig):
    """追踪面板文案是否触发药园虫患流程（两阶段都含「菖小蒲」）。"""
    return any(kw in sig for kw in YY_TASK_KEYWORDS)


def _handle_yaoyuan(win, items, img_np):
    """药园虫患拍毒虫小游戏入口（follow extras 通道，每轮询一次）。

    触发词在且面板按钮模板命中（duchong._bug_button_pt：开始/重新开始，
    条带 BUG_BUTTON_REGION）→ 阻塞执行 duchong.play 直到小游戏结束（多局
    重开/完成对话/任务签名变化）；失败按 duchong.backoff 退避防连点。
    检测限频 YY_CHECK_INTERVAL；未触发/未命中/退避/截帧失败返回 False。
    返回是否已处理。
    """
    global _yy_last_check
    if not _yy_trigger(_seal_sig(items)):
        return False
    if not _duchong_minigame.can_enter():
        return False
    now = time.time()
    if now - _yy_last_check < YY_CHECK_INTERVAL:
        return False
    _yy_last_check = now
    _rgb, bgr = _seal_frame(win, items)
    if bgr is None:
        return False
    if _duchong_minigame._bug_button_pt(bgr) is None:
        return False
    log("[名望] 药园虫患：检测到拍毒虫面板（开始按钮），进入拍毒虫小游戏",
        "SYS")
    ok, info = _duchong_minigame.play(win, TASK_TITLE, prefix="名望")
    log(f"[名望] {info}", "SYS" if ok else "WARN")
    if not ok:
        _duchong_minigame.backoff()
    return True
