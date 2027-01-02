"""跨任务任务跟踪引擎（从 xuanshu.follow_task 抽出，2026-11-13）。

任务模块只负责领取/返程与任务专属对话/小游戏；本模块负责：
- 点击任务追踪绿字推进 → 等待内容变化 → 任务追踪消失即完成；
- 战斗帧跳过识别（战斗时间不计入跟踪超时）；
- 追踪面板差分门 + 帧全等复用的轮询热路径；
- 任务消失确认（面板缺席 + 遮挡负条件 + 战斗线程确认门）；
- 内置对话框处理链（任务对话表 / 跳过表 / 已知绿字 / 剧情兜底）。

任务专属的小游戏与「点击选项后的 armed 动作」通过 wait_handler /
option_click_handler 注入，避免引擎反向依赖任务模块。

默认对话表（DEFAULT_DIALOG_OPTION_MAP / DEFAULT_DIALOG_SKIP_TEXTS /
DEFAULT_KNOWN_GREEN_OPTIONS）是从玄枢轶闻迁移的共享默认值：为保持
其他任务现有行为，调用方未显式传表时沿用；后续按任务实机验证后逐
步改为各任务自传（见 docs/conventions.md P1）。
"""
import difflib
import threading
import time

import numpy as np

from ..core import app_utils
from ..core import debug_overlay
from ..device import map as game_map
from ..device import tab_group
from ..device import task_tracker
from ..core.app_utils import log
from ..device.battle import is_in_battle, is_in_battle_frame
from ..device.battle import watch_in_battle as battle_watch_in_battle
from ..device.dialog_common import (DIALOG_FRAME_THRESHOLD, DIALOG_LOSE_TEXTS,
                             MoveWatch, PositionStillness, StoryDialogDismisser,
                             _click_dialog_option_by_index,
                             _click_screen_center, _dialog_text_present,
                             abort_if_kicked, click_first_green_option,
                             click_green_option_safe, close_scene_panels,
                             dialog_box_has_text, dialog_box_zoom_items,
                             dialog_frame_score, dialog_ocr_skip)

# ---- 共享默认对话表（自玄枢轶闻迁移；保持既有调用方行为）----
# 任务过程中出现的对话框绿色选项（跟踪期间检测到则点击，按顺序）
DEFAULT_KNOWN_GREEN_OPTIONS = ["注入玄蕴试试看"]

# 需要点击屏幕中间跳过的对话框文案 → 点击次数（出现则连点屏幕中间推进
# 对话，同 kezhan.DIALOG_SKIP_TEXTS）；不同文案要推进的屏数不同，次数
# 按文案单独设置，默认先统一 4 次（DIALOG_SKIP_CLICKS），实测后逐条校准
DEFAULT_DIALOG_SKIP_TEXTS = {
    "你是做嘛的？莫来惹老子！": 2,
    "多帮助新人，神仙都会感谢你的！": 4,
    "受害者所闻那水鬼之声出自善口技者之音，你幼时曾学过口技，又时常与人": 1,
    "第二起案子中，被打捞的尸体手脚被渔人结牢牢捆住，那渔人结并非常人所": 1,
    "少侠运气不错": 4,
    "翠花说的难道是这块石头？但是.": 4,
    "刚刚是你再说话？": 4,
    "准备好接受地理方面的考验了么": 4,
    "少侠准备好接受考验了么": 4,
    "少侠准备好接受常识类学问的考验了么": 4,
    "少侠可是来替小乔试装的？": 4,
    "看少侠的表情，旺小乔不满意？": 4,
    "少侠的脸色有点难看": 4,
    # "留香阁的凤姑娘探听到了一些有关玄石的消息": 4,  # 领取后 NPC 追问（无选项，须屏幕中间推进）
    "看来要破解的便是此地的封印了。":1,
    "换一处再试试": 5,
}
# 特定对话框出现时点击的绿色选项（对话框文案 → 绿字选项）
# 三题（口技/绳结/伤口）选项行序随机（实测同屏乱序），只能按文本
# 定位、严禁加进 DIALOG_OPTION_INDEX_MAP 按序号点击；选项 OCR 常
# 漏字误读（「指明伤口一事」→「指明伤口一」），依赖
# _click_green_option_once 的行模糊匹配兜底
DEFAULT_DIALOG_OPTION_MAP = {
    "什么江中劫货？休要血口喷人，你有证据吗？": "指明口技之事",
    "哼，这天底下会口技的人多了去了，你怎么就能断定犯事的是我？": "指明绳结之事",
    "那、那又怎么样，这码头上做活的人那么多，你凭什么说一定是我？": "指明伤口一事",
    # 用完整选项文案：短文本「玄枢轶闻」会子串命中本选项并按字符
    # 比例点偏（实测点击 (537,425) 且写入 option_玄枢轶闻 缓存键——
    # 与领取对话框的「玄枢轶闻」选项 (490,427) 共用一键、互相覆写，
    # 领取缓存点击必现点偏 2026-10-25）
    "少侠有什么事吗？": "玄闻辨真（玄枢轶闻）",
    "你知道我在等你么":"玄枢轶闻",
    "太阳的别称是什么":"金乌",
    "浑天仪":"观测星星的位置",
    "大唐的都城":"长安",
    "大唐的丝绸":"丝绸之路",
    "大唐人最喜欢喝什么":"茶",
    "大唐人见面行礼":"拱手",
    "有人要偷我们的宝贝，拿下他！":"什么情况",
    "我倒数三个数后大家一起出拳":"出石头",
    "看打！":"看我怎么收拾你",
    "不知道这里有没有那条锦鲤鱼": "先钓一下再说！",
    "这就要少侠自己尝试了":"试试",
    "少侠习惯就好":"试试",
    "少侠想换什么款式":"试试",
    "略略略略略":"都别吵啦",
    "要么要钱，要么要命，你自己选吧":"看打",
    "少侠救我":"看我的",
    "嘿，又来一个上当的，今日又能提前完成修行了！":"竟是一只石妖，看打！",
    "杜必赢使劲晃动杯中的三颗骰子":"轻轻摇晃",
    "凤姑娘":"玄枢轶闻",
}
# 选项无法被 OCR 识别（如单字选项「茶」）时，按序号点击：
# 选项为问题文案下方的纵向绿色文字列表，第 idx 项（对话框文案 → 序号）。
# 点击位置由 dialog_common 按问题行下方条带的绿色像素行定位（不再用
# 固定偏移——「太阳的别称」选项行 x=439 起、问题行左缘 +1 点落在
# x=438 点空，2026-11-07 实测连点 47 次不推进）
DEFAULT_DIALOG_OPTION_INDEX_MAP = {
    "大唐人最喜欢喝什么": 3,  # 茶（咖啡、果汁之后的第 3 项）
    "太阳的别称是什么": 2,    # 金乌（铜乌/金乌/银乌三选项中的第 2 项；
                              # 实测区域 OCR 漏读「金乌」行致文案点击失败，
                              # 按序号兜底点击——2026-10-15）
}
# 序号点击的坐标参数（相对问题行 rect）：首项纵偏移、行间距、横向偏移
# （实测三选项文字中心：咖啡 +12、果汁 +30、茶 +48，间距 18px）

# ---- 跟踪轮询 / 任务消失确认参数（实测校准资产）----
# 循环跟踪任务参数
FOLLOW_TIMEOUT = 300                # 跟踪任务总超时（秒）
FOLLOW_POLL_INTERVAL = 0.5          # 任务信息变化轮询间隔（秒）；配合帧复用，
                                    # 静止帧轮询几乎零成本，动画帧周期由 OCR 主导
CONFIRM_POLL_INTERVAL = 0.2         # 变化确认轮询间隔（秒）；OCR 本身约 1.2s，
                                    # 确认轮询只需极短间隔留出渲染稳定余量
# 战斗结束后的面板 OCR 强刷窗口（秒）：战斗结束瞬间任务追踪文案更新常
# 晚于首个非战斗帧（胜利过渡），默认 2s 节奏上限会把「旧签名→新签名」
# 检出拖到 4~5s（2026-12-26 抓鬼实测战斗结束→点击追踪 5s）。短窗口内
# 每轮询强制刷新一次，检出变化即结束；窗口外恢复常规门控。
POST_BATTLE_OCR_BURST = 3.5
# 外循环单轮耗时看门狗（2026-12-05 五环 87s 日志空洞诊断）：外循环每轮
# 从开头记时到「点击任务绿字 / 本轮结束」，总耗时 ≥ SLOW_ROUND_SECONDS
# 记一条 WARN 并附最耗时阶段（截屏/OCR/对话/点击）——同步窗口调用
# （PrintWindow 截屏、静默点击 SendMessageTimeout 投递）在游戏窗口线程
# 短暂不处理消息时会停住任务线程（五环实测 87s，屏幕可读可点、非识别
# 逻辑等待），此告警让下次一眼定位卡在哪一步。阶段计时只覆盖点击前的
# 判定段，不含后续等待任务变化的分钟级等待；持续卡顿时按间隔限频。
# 已知合法长流程（庭院打造 60~90s 等进度标志）经 pause_round_timer /
# resume_round_timer 暂停计时，不计入单轮耗时（2026-12-06 用户规则）。
SLOW_ROUND_SECONDS = 5.0            # 单轮耗时告警阈值（秒）
SLOW_ROUND_LOG_INTERVAL = 10.0      # 告警限频（秒）
# 寻路停滞看门狗（2026-11-13 玄枢轶闻实测首版；2026-12-15 统一为
# follow_task 函数级默认开启，覆盖外层/内层全部等待分支、所有任务）：
# 人物原地不动、无对话框、任务签名不变或不可读时，旧实现只能空等到
# 跟踪超时（300环/五环 1800s，实测站定 >3 分钟无日志：外层空签名分支
# 没有看门狗）。位置文字区逐轮像素比对（复用 STORY_MOVE_DIFF_THRESHOLD，
# ~0.1ms/次），静止 ≥6s 才做对话框模板检查（~9ms/次，只在疑似停滞时付）：
# 对话框在场按「站定正常」重新计时；无对话框且静止 ≥15s 时补点一次任务
# 链接（track_task 自带增强/下划线定位兜底），补点 STALL_RECHECK_MAX 次
# 仍站定则提前结束本轮跟踪交回任务主循环恢复（不再静默等超时）。
STALL_RECHECK_TARGET = "徐卿卿"     # 旧版按腿白名单默认值（2026-11-13 只发现徐卿卿腿卡）；
                                    # follow_task 默认已改 None=全轮次（2026-12-15 统一），
                                    # 仅保留兼容：str/集合按签名子串命中（勿在新代码使用）
STALL_RECHECK_SECONDS = 15.0        # 允许补点的连续静止时长（秒）
STALL_DIALOG_CHECK_SECONDS = 6.0    # 静止超过该时长才查对话框模板（省热路径开销）
STALL_RECHECK_MAX = 3               # 每轮跟踪最多补点次数（耗尽仍站定→提前结束本轮）
# 静止像素判定的坐标复核（2026-12-15 实机，与 WalkGuard 同款兜底）：
# 位置文字区是半透明标签条，背景动画（水面/雾气/粒子）会让像素差分
# 持续超阈值，人物站着不动时 PositionStillness 恒返回 0——寻路停滞
# 看门狗/战后补点永不触发（玄枢无对话框站定 2~2.5 分钟、五环龙宫
# 站定 10 分钟无动作）。像素连续判移动 ≥STALL_VERIFY_AFTER 后用地图
# 坐标 OCR 复核：两次读数一致 = 背景动画误判，按站定计时；读数变化
# = 真在走路，降频复核（省 OCR）。
STALL_VERIFY_AFTER = 15.0           # 像素判移动持续该秒数后开始坐标复核
STALL_VERIFY_INTERVAL = 1.2         # 连续两次坐标读数最小间隔（秒，坐标刷新周期）
STALL_VERIFY_BACKOFF = 5.0          # 已确认移动/已确认站定后的复核间隔（秒）
# 像素「静止」采信门槛：背景动画场景下 PositionStillness 会偶发 1~2 帧
# 像素相同（返回 0.5~1s 的仍>0 值），旧 _StillProbe 任一帧 still>0 就清
# _moving_since → 坐标复核永远等不到连续 verify_after 秒的「移动」，看门狗
# 延迟 1~2 分钟才触发（2026-12-18 客栈 蓬莱·瀛洲：13:07:57 站定到 13:09:51
# 才报「寻路停滞 16s」，3 次补点额度只用了 1 次就耗到 300s 超时）。短于该
# 门槛的像素静止不采信、不清移动计时；真正静止场景仍在 3s 后按静止时长
# 正常累计（6s 查对话框、15s 补点，时点不变）。
STALL_PIXEL_STATIC_MIN = 3.0
BATTLE_RECLICK_VERIFY_AFTER = 3.0   # 战后补点站定复核窗口（秒，宽限 8s 内出结论）
# 战斗结束后的寻路恢复补点（battle_resume_reclick，五环 2026-11-14 用户
# 规则）：点任务链接发起的自动寻路会被战斗打断——正常情况战斗胜利后
# 子目标推进、链接行变化，follow 点新链接重新寻路；异常情况（战败
# 「你输了」/遭遇战打断后寻路未恢复）战斗结束但任务签名不变，follow
# 只认签名变化，会空等到跟踪超时。签名不变而人物站定即判寻路已断：
# 战斗线程确认结束后宽限 BATTLE_RECLICK_GRACE 秒等面板更新（胜利推进
# 实测 ≤2s 检出，留足渲染余量），仍未变化且连续站定
# BATTLE_RECLICK_STILL 秒、本帧无对话动作时补点一次任务链接恢复寻路
# （重新进入战斗）。每次战斗结束最多补点 BATTLE_RECLICK_MAX 次，仍未
# 推进则交回轮询/超时，防紧循环。
BATTLE_RECLICK_GRACE = 8.0          # 战斗结束后等待任务变化的宽限（秒）
BATTLE_RECLICK_STILL = 3.0          # 补点前要求人物连续站定的时长（秒）
BATTLE_RECLICK_MAX = 3              # 每次战斗结束后最多补点次数
# 连续战斗失败（战斗结束 + 对话收尾后任务仍未推进；不依赖战败台词——
# 用户 2026-12-15：五环失败任务追踪与战斗前一致，需重点任务链接再战）：
# 连续达到该次数时调用 battle_fail_handler（五环 → 洛阳城 325,104 巫医
# 医治召唤兽，多次战败召唤兽忠诚度不够会导致连败）；任何任务推进
# 确认清零计数。
BATTLE_FAIL_STREAK_LIMIT = 2
# 任务消失确认（过滤 OCR 偶发漏读/战斗遮挡导致的误判完成——五环实测
# 误判「任务消失」导致完成次数虚增、任务提前结束）：任务从追踪面板
# 消失后连续若干轮询未见、且期间无战斗遮挡面板，才判定任务完成。
# 战斗中不计入确认窗口（战斗画面遮挡追踪面板，OCR 必然读不到任务）。
TASK_GONE_CONFIRM_TIMEOUT = 6.0    # 确认窗口总时长（秒）
TASK_GONE_CONFIRM_POLLS = 2        # 连续未见的轮询次数（面板区域 OCR 约 0.9s）
TASK_GONE_POLL_INTERVAL = 0.5      # 确认轮询间隔（秒）；两轮证据采样点相距
                                   # ~1.4s（0.5 间隔 + 0.9 OCR），面板渲染/遮挡
                                   # 的误判余量仍足（返程交接提速，2026-10-24）
TASK_GONE_GATE_POLL_INTERVAL = 0.2 # 证据已足时等战斗线程确认门的短轮询间隔（秒）：
                                   # 不再 OCR，门开即返回（返程交接省 ~1.7s/轮）
# 遮挡负条件命中时主动关闭遮挡面板（小地图/世界地图/背包）的每轮上限：
# 2026-12-21 玄枢轶闻锄遗聚宝——小地图模板误检触发 Alt+1 反把真小地图
# 打开，小游戏结束后任务实际已完成，消失确认却被「其它面板在场（被遮挡）」
# 反复推迟，本分支原先只等外部关闭（follow 等待链无人关图）→ 空转 70s
# 直到用户手动关图。现在遮挡帧主动清障（关图走结构校验，误检不切换），
# 有限次后仍遮挡按原逻辑不判定消失（交外层下轮重试）。
TASK_GONE_OCCLUDER_CLOSE_MAX = 2
# 跟踪轮询的 OCR 区域见 task_tracker（TRACK_REGION/DIALOG_REGION 静态兜底，
# 运行时由 task_tracker.ocr_follow 按标题条模板动态定位）
# 任务消失确认用面板条带（返程链路热路径，2026-11-06 实测标定）：
# 面板全区 (0,200,400,600) OCR 约 0.9s/轮 ×2 轮是返程延迟大头。
# 实测面板布局：标题行 y230-254、内容链接行 y250-291（多轮日志点击
# y258-291 一致）；确认只需标题行（find_task）与各任务的兜底链接行
# （五倍消灭黄袍怪/消灭魔尊/形镜/锁妖网/奎木狼、修罗消灭修罗、五环
# 子目标替身/武痴等，均为前几行内容行）——条带取 (0,210,400,470)，
# 标题+约 9 行内容行，最深实测链接 291 下留约 180px 余量，OCR 降至
# ~0.6s。兜底行落到条带外的偶发漏判由主循环 has_task 全区域复查兜住
# （判错任务消失 → 复查发现仍在 → 跳过返程继续跟踪，~2s 自愈）。
# 静态值为标定基准；运行时由 _task_gone_region 按内容区位置动态推导
# （内容区顶=标题条底≈227：条带 top=内容区顶-18≈210、bottom=+242≈470，
# 与标定值一致，面板漂移时跟随）。标题条未命中时 _task_gone_region
# 返回 None，_confirm_task_gone 回退本静态条带采集证据——游戏在无
# 追踪任务时自动收起面板（任务追踪消失=任务结束，用户 2026-11-12），
# 并查遮挡负条件防「其它面板盖住追踪面板」误判。
TASK_GONE_REGION = (0, 210, 400, 470)


def _task_gone_region(img_np):
    """任务消失确认条带（动态）：内容区上下扩边。

    相对标定 TASK_GONE_REGION=(0,210,400,470) 与内容区顶（标题条底）
    的偏移：top=内容区顶-18、bottom=内容区顶+242；横向取内容区左右缘
    （标题/链接行均在区内，右侧收窄同时减少 OCR 面积）。标题条模板
    未命中返回 None——追踪面板不在场（游戏无任务自动收起/手动关闭/
    遮挡），调用方回退静态条带并查遮挡负条件。
    """
    region = task_tracker.track_content_region(img_np)
    if region is None:
        return None
    l, t, r, _b = region
    return (l, max(0, t - 18), r, min(img_np.shape[0], t + 242))


# 面板差分门见 task_tracker.TrackGate（共享组件，领取校验循环同用；
# 门区域/兜底时限为实测校准资产，见 task_tracker.TRACK_GATE_*）
# 战斗中 extras 对话框 OCR 限频（秒）：战斗动画帧帧不同、差分门失效，
# 限频替代门控（同 WUYI_CHECK_INTERVAL 模式）。战斗中任务对话
# （如五环提交装备）仍被处理，仅至多延迟该间隔。
BATTLE_EXTRAS_INTERVAL = 2.0


def _signatures_similar(a, b, ratio=0.8):
    """任务签名相似判定：OCR 抖动的细微差异视为同一任务状态。

    任务未真实变化时 OCR 可能产生 1~2 字符的抖动（如标点、单字误读），
    相似度达到 ratio 即视为相同，避免据此重复点击绿字。
    """
    if a == b:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= ratio


def _stall_target_hit(target, sig):
    """停滞看门狗目标匹配：None=全轮次；str=签名子串；集合=任一子串命中。"""
    if target is None:
        return True
    if isinstance(target, str):
        return target in sig
    return any(t in sig for t in target)


def _frames_equal(a, b):
    """两帧像素完全一致（全分辨率逐像素比较，约 2-4ms）。

    仅全等才复用上一帧 OCR 结论；降采样比较会把微小变化抹平，
    导致缓慢浮现的对话框延迟检出，故不用。
    """
    if a is None or b is None or a.size != b.size:
        return False
    return bool((np.asarray(a) == np.asarray(b)).all())


def _merge_task_block_items(items, zitems, region):
    """用 2x 重识别行替换原 OCR 中任务块区域内的行（保留对话区等其余行）。

    region 为 task_tracker.task_block_region 结果 (l,t,r,b)；None 时
    原样返回 items（无法安全过滤时不替换，签名仍由 zoom 行直接计算）。
    替换后按纵坐标排序，与 ocr_follow 的 items 契约一致。
    """
    if not region:
        return items
    l, t, r, b = region
    kept = [it for it in items
            if not (it[1][2] > l and it[1][0] < r
                    and it[1][3] > t and it[1][1] < b)]
    merged = kept + list(zitems)
    merged.sort(key=lambda it: it[1][1])
    return merged


class _StillProbe:
    """位置静止计时：像素为主，长时像素「移动」时坐标 OCR 复核。

    寻路停滞看门狗 / 战后补点共用。PositionStillness 以地图位置文字区
    像素差分判静止；该区域是半透明标签条，背景动画（水面/雾气/粒子）
    会让像素差分持续超阈值，人物实际站定时也恒返回 0——看门狗永不
    触发（2026-12-15 实机：玄枢/五环在水面背景地图无对话框原地站定
    2~10 分钟无动作）。与 WalkGuard 同款兜底：像素连续判移动
    ≥verify_after 后用地图坐标 OCR 复核，连续两次读到相同坐标 =
    背景动画误判，按站定计时（起点回溯到本轮移动计时起点）。
    坐标变化 = 人物真的在走，降频复核（约每 5s 一次局部 OCR）。

    调用方传 win 且受控时钟可用时按 now 计时；无 win 时只信像素。
    """

    def __init__(self, verify_after=STALL_VERIFY_AFTER):
        self._verify_after = verify_after
        self._still = PositionStillness()
        self._moving_since = None      # 本轮像素移动计时起点
        self._standing_since = None    # 坐标复核确认的站定起点
        self._walked = False           # 本轮移动是否已被坐标读数证实（真走路）
        self._verify_pos = None        # 上一次坐标读数（两次一致确认站定）
        self._last_verify_at = 0.0     # 上一次坐标读数时刻
        self._confirmed_pos = None     # 已确认站定的坐标（复核真移动用）
        self._next_verify_at = 0.0

    @staticmethod
    def _read_pos(win, img):
        try:
            return game_map.read_map_position(win, img=img)
        except Exception:  # noqa: BLE001 复核失败按读不到处理，不影响轮询
            return None

    def reset(self):
        self._still.reset()
        self._moving_since = None
        self._standing_since = None
        self._walked = False
        self._verify_pos = None
        self._last_verify_at = 0.0
        self._confirmed_pos = None
        self._next_verify_at = 0.0

    def seconds(self, img, win=None, now=None):
        """返回连续静止秒数（像素静止优先；长时像素移动时坐标复核）。"""
        now = time.time() if now is None else now
        still = self._still.seconds(img)
        if 0 < still < STALL_PIXEL_STATIC_MIN:
            # 背景动画闪烁的短暂像素静止（见 STALL_PIXEL_STATIC_MIN）：
            # 不采信、不清移动计时，按「移动」路径继续等待坐标复核
            still = 0.0
        if still > 0:
            self._moving_since = None
            self._standing_since = None
            self._walked = False
            self._verify_pos = None
            self._confirmed_pos = None
            self._next_verify_at = 0.0
            return still
        if self._standing_since is not None:
            # 已确认站定（动画持续误判）：定期复核坐标，真移动立即作废
            if now >= self._next_verify_at:
                pos = self._read_pos(win, img) \
                    if win is not None else None
                self._next_verify_at = now + STALL_VERIFY_BACKOFF
                if pos is not None and pos != self._confirmed_pos:
                    self._standing_since = None
                    self._confirmed_pos = None
                    self._walked = True
                    self._verify_pos = pos
                    self._last_verify_at = now
                    self._moving_since = now
                    return 0.0
                if pos is not None:
                    self._confirmed_pos = pos
            return now - self._standing_since
        if self._moving_since is None:
            self._moving_since = now
            self._walked = False
            self._verify_pos = None
            self._next_verify_at = now + self._verify_after
        if win is None or now < self._next_verify_at:
            return 0.0
        pos = self._read_pos(win, img)
        if pos is None:
            self._next_verify_at = now + STALL_VERIFY_INTERVAL
            return 0.0
        if self._verify_pos is not None and pos == self._verify_pos:
            # 两次读数一致：人物实际站定（此前若已证实走动，只从上次
            # 读数起算站定；否则是背景动画误判，回溯到移动计时起点）
            self._standing_since = self._last_verify_at \
                if self._walked else self._moving_since
            self._confirmed_pos = pos
            self._verify_pos = None
            self._last_verify_at = now
            self._next_verify_at = now + STALL_VERIFY_BACKOFF
            return now - self._standing_since
        if self._verify_pos is not None:
            # 坐标变化：证实是真在走路，站定计时从现在重新起算并降频复核
            self._walked = True
            self._moving_since = now
            self._next_verify_at = now + STALL_VERIFY_BACKOFF
        else:
            # 首次读数：短间隔复读一次确认
            self._next_verify_at = now + STALL_VERIFY_INTERVAL
        self._verify_pos = pos
        self._last_verify_at = now
        return 0.0



def _task_gone_occluded(img, bgr=None):
    """面板缺席判完成前的遮挡负条件：其它面板在场 → 本帧不判任务消失。

    追踪面板标题条未命中不止「游戏收起面板/用户手动关闭」一种原因——
    背包、世界/小地图、队伍/申请加入面板打开时会盖住面板，单看「面板
    缺席+条带无任务」会把「被盖住」误判成完成。命中任一已知遮挡即推迟
    本轮判定（_confirm_task_gone 随后会主动关闭遮挡面板，见
    _close_gone_occluders；小地图遮挡要求结构校验，误检不算遮挡）。
    只在面板缺席、证据已足的判定帧调用（每轮任务完成一次），实测成本：
    单人模式 ~0.1s（背包/地图模板各 ~30ms）；组号模式 ~0.55s（另加队伍
    面板判定 ~0.44s：标志模板 0.436~0.683 随成员数退化，须 OCR 兜底，
    2026-11-12 实测）——只影响完成判定帧，不在轮询热路径。

    标准对话框不在遮挡名单（用户 2026-11-12 确认）：对话框不会盖住任务
    追踪面板（15:03 实测对话框在场时面板仍可读），面板缺席+对话框在场
    即任务完成——把对话框当遮挡会让已完成的任务卡在确认循环里空转。

    模板检查与 task_tracker.panel_occluded 共用；队伍面板只在组号模式
    检查（单人模式跟随期间队伍面板不会残留前台，跳过含 OCR 兜底的
    ~0.44s 检查；组号模式战斗线程切 Tab 做队伍操作时残留面板会盖住
    追踪面板，2026-11-11 实测）。
    """
    return task_tracker.panel_occluded(
        img, bgr=bgr, include_team=tab_group.active())


def _close_gone_occluders(win, tag=""):
    """主动关闭遮挡追踪面板的已知面板（小地图/世界地图/背包）。

    2026-12-21 玄枢轶闻锄遗聚宝实机：小地图关闭按钮模板误检触发 Alt+1
    反把真小地图打开，小游戏结束后任务已完成、面板缺席，消失确认反复
    被遮挡负条件推迟，本分支原先只等外部流程关面板（follow 等待链无人
    关图）→ 空转到用户手动关图（70s）。遮挡帧上主动清障：小地图关闭带
    结构校验（误检不切换），真开着的图/背包关掉后下一轮即可确认完成。
    异常抑制——辅助清障失败不得阻断确认流程，由下一轮重试/超时收口。
    """
    try:
        close_scene_panels(win, tag, quiet=True)
        return True
    except Exception as e:  # noqa: BLE001 —— 辅助清障不得阻断确认流程
        log(f"[任务追踪] 遮挡面板主动关闭异常: {e}", "WARN")
        return False


def _confirm_task_gone(win, title, fallback_texts=(), first_img=None,
                       polls=TASK_GONE_CONFIRM_POLLS, check_occluders=True,
                       low_contrast_recheck=False, first_items=None):
    """确认任务确实从追踪面板消失（连续轮询未见且无战斗遮挡）。

    OCR 偶发漏读（标题误读、面板瞬时遮挡）会误判任务消失——五环实测
    误判「任务消失」导致完成次数虚增、任务提前结束；战斗画面遮挡追踪
    面板时 OCR 必然读不到任务，战斗中不计入确认窗口（延长窗口等战斗
    结束后再观察）。返回 True=确认消失（任务完成）。

    面板缺席（标题条模板未命中）：按任务结束判定——游戏在无追踪任务
    时把面板自动收起（用户 2026-11-12 规则：任务追踪消失=任务结束）。
    修罗/五倍的任务完成由战斗驱动（战斗结束返程），不走此判定；
    战斗线程仍在战斗时的缺席帧不计证据（战斗 UI 会盖住面板）。

    遮挡负条件：面板缺席、证据已足的判定帧先查背包/地图/队伍等大面板
    （见 _task_gone_occluded），在场则推迟本轮判定——否则「被面板盖住」
    会被当成任务完成。遮挡多为小地图/背包：推迟时主动关闭遮挡面板
    （_close_gone_occluders，最多 TASK_GONE_OCCLUDER_CLOSE_MAX 次/轮，
    关闭耗时顺延本轮窗口），不再只干等外部流程（2026-12-21 小地图误开
    后卡死 70s 教训）。标准对话框不在遮挡名单（用户 2026-11-12 确认：
    对话框不会盖住追踪面板；完成瞬间的收尾剧情对话不阻塞完成判定）。
    check_occluders=False 跳过该检查（战斗结束返程快路径：此时不可能
    有背包/地图面板，对话由 _task_gone_dialog_guard 兜底，省 ~0.1s，
    组号模式 ~0.55s）。

    first_img：调用方本轮已截取的帧（PIL）——战斗结束转换帧上的首个
    确认轮询跳过截图直接 OCR（返程链路上省一次截窗 ~0.3s）。

    first_items：调用方已对本帧追踪面板做过的 OCR 行（PIL 帧同 first_img
    或本函数自行截取的帧）；首轮确认直接复用该证据、跳过重复区域 OCR
    （2026-12-26 抓鬼战后首帧面板 OCR 复用：正常轮询已读面板，任务消失
    确认首轮不再重读 ~0.4s）。

    fallback_texts：标题漏检防误判兜底——修罗实测标题行整个被区域
    OCR 漏检（彩色徽标前缀），领取后首次检查即误判「任务消失」，
    3s 假完成一轮、下一轮卡等 20s 领取按钮（任务激活时按钮不出现）。
    内容链接行「前往…消灭修罗」检测稳定，面板左区内出现任一兜底
    串即判定任务仍在（立刻中止确认）。

    low_contrast_recheck：寻路期低对比度复核（2026-11-19 修罗误判完成
    教训，用户指定只在寻路过程中开启）。追踪面板半透明，走路时面板
    背后的地形/建筑/玩家名会让条带 OCR 整行漏检（与 2026-11-08 白字
    压明亮背景同类）——修罗 1 轮确认下同一帧重读一次即判完成，返程前
    has_task 复查又落在同一干扰窗口（实测 4 次误判，全在灵兽村→北俱
    芦洲路上、无战斗）。开启后：面板在场（标题条命中）且条带已无任务
    的判定帧，对同一帧再做一次 3x 对比度增强 OCR（ocr_track_enhanced，
    ~155ms，仅判定帧付一次）——标题或兜底链接行检出即视为任务仍在，
    返回 False 继续跟踪。战斗结束路径不开启（完成由战斗驱动，返程
    快路径保持原样，2026-11-19 用户设计）。

    战斗结束后的延迟优化（实测战斗画面已清 → 返程启动等 3~4s）：
    战斗线程的 2s 结束确认（防回合间隙误判）与任务消失确认原本串行，
    合计 4~6s。现在战斗画面已清但战斗线程确认未完成时先行收集证据
    （面板可读就 OCR；任务还在则立即中止，不影响正确性），最终判定
    仍以战斗线程确认为门——回合间隙的画面空档期间计数会被「战斗画面
    再出现」分支清零，不会累积成误判。
    """
    def _low_contrast_found(frame):
        """判定帧低对比度复核：3x 对比度增强后能检出任务 → 任务仍在。

        只在面板在场却条带无任务的判定帧调用（见 low_contrast_recheck
        说明），同一帧重识别、不重新截帧。标题行或兜底链接行检出即
        「仍在」；异常按未检出处理（不阻塞完成判定）。
        """
        if frame is None:
            return False
        try:
            img_np = np.asarray(frame)
            enh_items = task_tracker.ocr_track_enhanced(img_np)
            if enh_items and task_tracker.has_task_in(
                    enh_items, img_np, title, fallback_texts):
                log("[任务追踪] 低对比复核：任务仍在面板（普通 OCR 漏检，"
                    "对比度增强后检出），不判定任务消失", "INFO")
                return True
        except Exception as e:
            log(f"[任务追踪] 低对比复核异常: {e}", "WARN")
        return False

    deadline = time.time() + TASK_GONE_CONFIRM_TIMEOUT
    # 延长总上限：战斗/截窗失败不断延长窗口的硬顶（约为基本窗口 4 倍）。
    # 超过上限仍未决 → 返回 False 让调用方继续跟踪（由外层战斗检查
    # 等战斗结束后重新确认），避免长时间遮挡下误判完成
    hard_deadline = time.time() + TASK_GONE_CONFIRM_TIMEOUT * 4
    gone_polls = 0
    panel_seen = False       # 确认窗口内是否采集到消失证据（条带 OCR）
    panel_missing_logged = False
    occluded_logged = False  # 遮挡负条件命中日志（限一次）
    occluded_closes = 0      # 本轮已主动关闭遮挡面板次数（上限见常量）
    occluded_by_panel = False  # 最近一次判定因遮挡被推迟（窗口耗尽时不得视为完成）
    last_absent = False      # 最近一帧是否走面板缺席回退条带（窗口耗尽兜底用）
    img = None               # 最近一帧（窗口耗尽路径的低对比复核用）
    while time.time() < deadline and time.time() < hard_deadline:
        # 屏幕已不是队长 Tab（用户手动切走 / pass 中途开始）：队员屏本来
        # 就没有任务追踪，面板缺席不构成完成证据——放弃本次确认，交回
        # 外层轮询（follow 的队长屏护栏会暂停识别，切回后重新确认）。
        if not tab_group.on_leader_screen(win):
            log("[任务追踪] 屏幕已不是队长 Tab，本次不判定任务消失", "INFO")
            return False
        img = first_img if first_img is not None else win.capture(force_activate=False)
        first_img = None
        if img is None:
            # 截窗失败不计入确认窗口（与战斗帧同待遇，防瞬时失败误判）
            deadline = time.time() + TASK_GONE_CONFIRM_TIMEOUT
            time.sleep(TASK_GONE_POLL_INTERVAL)
            continue
        if is_in_battle_frame(img):
            # 战斗画面又出现（回合间隙结束/战斗未真结束）：此前计数作废，
            # 延长确认窗口。单帧匹配在战斗动画间隙会漏判（实测 2.5 分钟
            # 战斗中被误判任务消失完成），因此最终判定还须战斗线程确认
            gone_polls = 0
            deadline = time.time() + TASK_GONE_CONFIRM_TIMEOUT
            time.sleep(2.0)
            continue
        gone_absent = False  # 本帧证据是否来自面板缺席回退条带（判完成前查遮挡）
        gone_region = _task_gone_region(np.asarray(img))
        if gone_region is None:
            # 战斗线程仍在战斗（动画间隙帧）：战斗 UI 会遮住追踪面板，
            # 面板缺席不能作为消失证据（任务仍在战斗途中）。战斗结束
            # 路径以战斗线程确认结束为前提，此检查对它是空操作
            if battle_watch_in_battle():
                gone_polls = 0
                time.sleep(TASK_GONE_POLL_INTERVAL)
                continue
            # 面板缺席按任务结束判定（用户 2026-11-12 规则：游戏在无
            # 追踪任务时自动收起面板，任务追踪消失=任务结束）。回退
            # 静态条带采集证据（条带读不到任务即确认完成，主循环下轮
            # has_task 会复查兜住非收尾战斗的误判）
            gone_region = TASK_GONE_REGION
            gone_absent = True
            if not panel_missing_logged:
                panel_missing_logged = True
                log("[任务追踪] 追踪面板不在场，按任务消失判定", "INFO")
        panel_seen = True
        last_absent = gone_absent
        if first_items is not None:
            items = first_items  # 复用同帧面板 OCR 证据（首轮免重复 OCR）
            first_items = None
            img_np = np.asarray(img)
        else:
            items, img_np = game_map.ocr_regions(img, (gone_region,))
        if task_tracker.find_task(
                task_tracker.group_tasks(
                    items, task_tracker.panel_row_xmax(np.asarray(img))),
                title) is not None:
            return False  # 任务重新出现：此前为漏读，继续跟踪
        if fallback_texts:
            # 标题行被区域 OCR 漏检时 find_task 找不到任务：用内容链接行
            # 兜底串判定任务仍在（修罗「前往…消灭修罗」检测稳定，
            # 面板左区+只在任务存在时出现），立刻中止确认防假完成
            for txt, rect, score in items:
                if score >= 0.55 and rect[0] < task_tracker.PANEL_MAX_X \
                        and any(ft in txt for ft in fallback_texts):
                    return False
        gone_polls += 1
        if battle_watch_in_battle():
            # 画面已清但战斗线程的 2s 结束确认未完成：证据已收集
            # （任务还在则上面已 return False），不最终判定。
            # 证据已足（≥2 连续轮询未见）时不再 OCR 重复验证，短间隔
            # 轮询门状态、门开即返回——原逻辑门开后还要再睡 1.0s +
            # OCR 0.9s 才出结论，实测每轮返程交接白白多等 ~1.7s
            # （2026-10-24 战斗结束→开背包恒为 2~3s）。门等待 ≤2s，
            # 最后一次 OCR 时效性与原逻辑（门后一轮 ~1.9s）无实质差异
            deadline = time.time() + TASK_GONE_CONFIRM_TIMEOUT
            if gone_polls >= polls:
                while time.time() < deadline and battle_watch_in_battle():
                    time.sleep(TASK_GONE_GATE_POLL_INTERVAL)
                if not battle_watch_in_battle():
                    return True  # 门已开且证据已足：直接判定任务消失
                continue
            time.sleep(TASK_GONE_POLL_INTERVAL)
            continue
        if gone_polls >= polls:
            if gone_absent and check_occluders and _task_gone_occluded(img):
                # 面板缺席但其它大面板在场（背包/地图/队伍/对话框盖住
                # 追踪面板）：标题条同样未命中，任务其实可能还在——
                # 放弃本轮证据。遮挡多为小地图/背包：有限次主动关闭
                # 遮挡面板（关图走结构校验，误检不切换），关闭动作耗时
                # 顺延本轮窗口让干净帧攒够确认证据；有限次后仍遮挡按
                # 原逻辑不判定消失（硬上限仍有效），交外层下轮重试。
                gone_polls = 0
                occluded_by_panel = True
                if occluded_closes < TASK_GONE_OCCLUDER_CLOSE_MAX:
                    occluded_closes += 1
                    log(f"[任务追踪] 追踪面板不在场但其它面板在场（被遮挡），"
                        f"主动关闭遮挡面板（第 {occluded_closes}/"
                        f"{TASK_GONE_OCCLUDER_CLOSE_MAX} 次）", "INFO")
                    _close_gone_occluders(win, title)
                    deadline = time.time() + TASK_GONE_CONFIRM_TIMEOUT
                elif not occluded_logged:
                    occluded_logged = True
                    log("[任务追踪] 追踪面板不在场但其它面板在场"
                        "（被遮挡），不判定任务消失", "INFO")
                time.sleep(TASK_GONE_POLL_INTERVAL)
                continue
            if not gone_absent and low_contrast_recheck \
                    and _low_contrast_found(img):
                # 面板在场但条带无任务：可能是半透明面板压在明亮/复杂背景
                # 上的整行漏检（走路期高发）。增强 OCR 检出任务即视为仍在，
                # 回去继续跟踪（2026-11-19 修罗走路误判完成教训）
                return False
            return True
        time.sleep(TASK_GONE_POLL_INTERVAL)
    if time.time() >= hard_deadline:
        return False  # 延长耗尽仍无法确认：继续跟踪，稍后重新确认
    if battle_watch_in_battle():
        # 战斗尚未结束：窗口耗尽也不得判定任务消失（2026-11-06 实测：
        # 回合间隙操作条+横幅同时漏匹配 → follow 假转换进入确认 →
        # 证据 1 轮后等门，门在战斗中永不开，6s 窗口耗尽走「视为完成」
        # 兜底在战斗中误判任务消失 → 返程前置战斗检查被迫等 35s、
        # has_task 在战斗中误判无任务——任务完成判定必须以战斗线程
        # 确认为门，战斗未结束一律返回 False 继续跟踪，由外层战斗
        # 检查等战斗结束后重新确认）
        log("[任务追踪] 任务消失确认：窗口耗尽但战斗未结束，不判定消失", "WARN")
        return False
    if not panel_seen or occluded_by_panel:
        # 整窗未采集到消失证据（面板一直缺席且人物移动/被遮挡），或
        # 最近一次判定被遮挡推迟：按未完成处理，交回外层正常轮询
        # （本函数会被周期性重入）
        log("[任务追踪] 任务消失确认：追踪面板未在场或其它面板在场，"
            "本次不判定任务消失", "INFO")
        return False
    if low_contrast_recheck and not last_absent and _low_contrast_found(img):
        return False  # 面板在场且增强 OCR 检出任务：按仍在处理
    return True  # 确认窗口内始终未见任务：视为完成


def _confirm_guard_dialog(win, img, extra_dialog_handler, tpl_gate=True,
                          extra_gate=None):
    """确认轮询跳出前的对话框复核（负面条件检查）。

    确认轮询只 OCR 追踪面板（快速路径），但跳出后要点击任务绿字——
    确认窗口期可能弹出对话（如五环到达 NPC 的开场白，实测 2026-10-13
    跳出点击「去找长安」绿字时对话正打开）。补 OCR 对话框区域交给
    extras 处理：命中（对话被处理）返回 True，调用方回退正常轮询；
    无 extras 或未命中返回 False 放行。
    本守卫只作辅助检查：extras 抛出的业务异常（MissingEquipment/
    DailyComplete 等）一律吞掉放行——正常轮询路径仍会按设计处理，
    守卫里提前触发会把「给与面板关闭动画残留」误判成任务终止。
    """
    if extra_dialog_handler is None:
        return False
    if not tab_group.on_leader_screen(win):
        return False  # 屏幕已不是队长 Tab（pass/用户手动切走）：不处理对话框
    if tpl_gate and dialog_ocr_skip(img, win) \
            and not (extra_gate is not None and extra_gate(img)):
        return False  # 高性能+标准模板未命中且无补充门：无对话框，跳过 OCR 与 extras
    try:
        items_d, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if abort_if_kicked(items_d):
            # 顶号：置中止标志，本帧不放行后续结论，下一轮循环头退出
            return True
        return bool(extra_dialog_handler(win, items_d, np.asarray(img)))
    except Exception:
        return False


def _task_gone_dialog_guard(win, extra_dialog_handler, tpl_gate=True,
                            extra_gate=None):
    """任务消失确认后的对话框复核（任务消失时奇遇弹窗可能仍在）。

    任务从追踪面板消失后，奇遇弹窗可能还开着（如客栈开箱奇遇的结局
    幕，任务完成与弹窗出现同帧附近，2026-10-31 实测弹窗未处理遗留
    到下一轮、遮挡掌柜模板致任务终止）——确认结论前重新截一帧 OCR
    对话框区域交给 extras：命中（弹窗仍在且被处理）返回 True，调用方
    推迟任务消失结论、回正常轮询下一轮再确认；无 extras/战斗帧/
    未命中返回 False 放行。extras 业务异常吞掉放行（与
    _confirm_guard_dialog 同约定）。
    """
    if extra_dialog_handler is None:
        return False
    if not tab_group.on_leader_screen(win):
        return False  # 屏幕已不是队长 Tab（pass/用户手动切走）：不处理对话框
    try:
        img = win.capture(force_activate=False)
        if img is None or is_in_battle_frame(img):
            return False
        if tpl_gate and dialog_ocr_skip(img, win) \
                and not (extra_gate is not None and extra_gate(img)):
            return False  # 高性能+标准模板未命中且无补充门：无对话框，
                          # 跳过 OCR 与 extras（返程链路省截窗后的
                          # OCR ~0.4~2s，2026-11-06 开打 2x 放大重识别
                          # 白耗教训）
        items_d, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if abort_if_kicked(items_d):
            # 顶号：置中止标志，本帧不放行后续结论，下一轮循环头退出
            return True
        return bool(extra_dialog_handler(win, items_d, np.asarray(img)))
    except Exception:
        return False


def _maybe_sheyaoxiang(win):
    """点击任务追踪后（寻路期）的摄妖香续用（到期才执行）。

    任务领取/巫医等对话弹框阶段背包交互被弹框挡住（储物格切换
    点击无效，用户 2026-11-04），寻路期无弹框、窗口空闲，是安全
    使用窗口——替代原任意时机的定时续用线程。每轮寻路都过此门，
    仅使用成功/异常时记日志（跳过态不刷屏）。
    """
    from ..device import bag  # 函数内导入防循环：bag→battle→… 环
    try:
        ran, info = bag.use_sheyaoxiang_if_due(win)
        if ran:
            log(f"[摄妖香] 寻路期续用: {info}", "SYS")
    except Exception as e:
        log(f"[摄妖香] 寻路期续用异常: {e}", "WARN")


def maybe_sheyaoxiang(win):
    """寻路期摄妖香续用公开入口（任务手动寻路等行走期安全窗口调用）。

    与 follow 点任务追踪后的续用同语义：位移已启动、地图已关闭、
    窗口空闲，是背包交互的安全窗口（2026-11-26：手动寻路此前没有
    这条续用通道，空闲兜底线程在开图期间抢开背包致误点地图）。
    """
    _maybe_sheyaoxiang(win)


def manual_walk_start(win, prefix=""):
    """手动寻路位移启动后的行走期插队：摄妖香续用 → 组号队员血蓝 pass。

    修罗/五倍/鬼王手动寻路共用的 on_walk_start 回调（用户 2026-12-26：
    鬼王/抓鬼/天庭手动寻路也要给组号补血蓝）。顺序与 follow 点任务追踪
    后一致（「点击寻路 → 摄妖香 → 切 Tab 血蓝」，用户 2026-11-04）；
    只在位移已启动、地图已关闭的行走期调用（背包交互安全窗口，
    2026-11-26 实机误点地图教训）。组号血蓝 pass 内部自带组号激活门控
    + 60s 节流 + pass 互斥；异常只记日志，不影响导航。prefix：任务日志
    前缀（如 "[修罗]"）。
    """
    maybe_sheyaoxiang(win)
    try:
        if tab_group.active():
            tab_group.member_bars_pass(win)
    except Exception as e:  # noqa: BLE001 —— 回调异常不影响导航
        tag = f"{prefix} " if prefix else ""
        log(f"{tag}组号队员血蓝 pass 异常: {e}", "WARN")


def _handle_dialogs(win, items, img_np, img, title="", prefix="",
                    story_gate=None, green_order=None, green_picker=None,
                    fallback_keywords=None, require_coord=False,
                    skip_texts=None, dialog_option_map=None,
                    dialog_option_index_map=None, known_green_options=None,
                    option_click_handler=None, first_option_fallback=False):
    """follow 轮询的内置对话框处理链，返回是否已处理。

    顺序：特定对话框指定绿字 → 点屏幕中间跳过 → 已知绿字选项 →
    未配置选项默认点第一个（first_option_fallback）→ 无选项剧情对话
    点屏兜底。任务面板在场时的正常轮询调用（面板缺席即任务结束，走
    消失确认，不做对话框处理——对话框不挡追踪面板，用户 2026-11-12
    确认）。

    dialog_option_map / dialog_option_index_map / known_green_options：
    任务对话表；缺省用共享默认表（调用方可经 follow_task 显式覆盖）。
    option_click_handler：选项点击成功后的任务专属回调 (opt)（如玄枢
    钓鱼入口点击后开启窗口检测）。
    first_option_fallback：对话框出现但选项不在任何配置表里时默认点
    第一个整行绿字选项（用户 2026-11-28 规则，300环启用）。见
    dialog_common.click_first_green_option；标准对话框模板在场才兜底，
    已知选项文案在场（本次点到但未成功）时不抢点、交下一轮重试。
    """
    option_map = DEFAULT_DIALOG_OPTION_MAP if dialog_option_map is None \
        else dialog_option_map
    option_index_map = DEFAULT_DIALOG_OPTION_INDEX_MAP \
        if dialog_option_index_map is None else dialog_option_index_map
    known_options = DEFAULT_KNOWN_GREEN_OPTIONS \
        if known_green_options is None else known_green_options
    handled = False
    for dtxt, opt in option_map.items():
        if _dialog_text_present(items, dtxt):
            if click_green_option_safe(win, items, img_np, opt, prefix=prefix):
                handled = True
                if option_click_handler is not None:
                    option_click_handler(opt)  # 任务专属 armed 动作
                break
            # 选项未被 OCR 识别（如单字选项）：按序号点击兜底
            idx = option_index_map.get(dtxt)
            if idx and _click_dialog_option_by_index(win, items, img_np,
                                                     dtxt, idx, prefix):
                handled = True
                if option_click_handler is not None:
                    option_click_handler(opt)  # 同上（序号兜底路径）
                break
    if not handled and any(_dialog_text_present(items, t)
                           for t in DIALOG_LOSE_TEXTS):
        # 战斗失败/平局对话框：继续点击任务追踪的绿色文案推进任务
        # （复用本轮 OCR 结果，省一次截图+OCR）
        ok3, info3 = task_tracker.track_task(win, title, green_order=green_order,
                                             green_picker=green_picker,
                                             fallback_keywords=fallback_keywords,
                                             pre_items=(items, img_np),
                                             require_coord=require_coord)
        if ok3:
            log(f"[{prefix}] 检测到「你输了/平局」对话，继续点击任务绿字推进", "SYS")
            handled = True
        else:
            log(f"[{prefix}] 「你输了/平局」对话中任务绿字点击失败: {info3}", "WARN")
    if not handled:
        for dtxt, clicks in (DEFAULT_DIALOG_SKIP_TEXTS.items()
                             if skip_texts is None
                             else skip_texts.items()):
            if _dialog_text_present(items, dtxt):
                # 命中即按文案对应次数连点推进（多屏对话无需枚举
                # 后续文案，漏推进由下一轮询 OCR 自愈）；命中文案
                # 打日志便于排查
                log(f"[{prefix}] 跳过对话命中文案「{dtxt}」，连点 {clicks} 次", "SYS")
                _click_screen_center(win, times=clicks, prefix=prefix)
                handled = True
                break
    if not handled:
        for opt in known_options:
            if click_green_option_safe(win, items, img_np, opt, prefix=prefix):
                debug_overlay.set_phase("任务对话")  # 看板阶段
                handled = True
                break
    if not handled and first_option_fallback:
        # 未配置选项的对话框默认点第一个选项（用户 2026-11-28 规则，
        # 见 dialog_common.click_first_green_option）：标准对话框模板
        # 在场才兜底（无边框面板/世界画面不点）；本帧已命中指定对话或
        # 已知选项文案（点过但未成功，多为 OCR 抖动）时不抢点，交下一
        # 轮重试——配置的选项优先于兜底。只看对话区行（x≥PANEL_MAX_X）：
        # 追踪面板文案可能含相同短语，不能把兜底永久拦死
        dlg_items = [it for it in items
                     if it[1][0] >= task_tracker.PANEL_MAX_X]
        frame = img if img is not None else img_np
        if dlg_items \
                and dialog_frame_score(frame) >= DIALOG_FRAME_THRESHOLD \
                and not any(_dialog_text_present(dlg_items, t)
                            for t in option_map) \
                and not any(_dialog_text_present(dlg_items, o)
                            for o in known_options):
            ok_first, _opt_txt = click_first_green_option(win, items, img_np,
                                                          prefix=prefix)
            if ok_first:
                debug_overlay.set_phase("任务对话")  # 看板阶段
                handled = True
    # 无选项剧情对话兜底：点屏幕中间推进/关闭（不处理会常驻屏幕，
    # 对话门每轮命中、对话区 OCR 每 0.5s 空烧，2026-11-10 实测）
    # img 为本轮已截帧（复用 OCR 结果时为 None，寻路判定内部补截）：
    # 寻路中点屏会取消自动寻路，人物停下不走（2026-11-11 用户实机）
    # 返回值透传 try_dismiss：剧情对话点屏也算本帧已处理，看门狗/战后
    # 补点的 dlg_handled 复位才能感知（2026-12-22 补）。
    if not handled and story_gate is not None:
        handled = story_gate.try_dismiss(win, items, img_np, prefix=prefix,
                                         img=img)
    return handled


class _RoundTimer:
    """follow 外循环单轮耗时看门狗（诊断用；见 SLOW_ROUND_SECONDS）。

    用法：外循环每轮开头 start()；在关键调用返回后 lap(阶段名)（记录
    距上一 lap 的耗时，标注该阶段）；本轮离开「点击任务绿字前」判定段
    （点击成功进入等待 / continue 回循环头 / 失败返回）时 finish()。
    finish() 幂等；总耗时达到阈值时 WARN 输出总耗时与最耗时阶段（按
    耗时降序取前 3，忽略 <0.1s 的碎片），并按 SLOW_ROUND_LOG_INTERVAL
    限频——持续卡顿时不刷屏，但每次卡顿的首条告警必到。

    pause()/resume()（可嵌套，供 pause_round_timer 使用）：已知合法
    长流程（庭院打造等）期间停止累计，不计入单轮耗时——否则 60~90s
    的打造会被误报成「同步窗口调用阻塞，疑似游戏窗口无响应」。

    计时用 perf_counter（墙钟跳变不影响），每轮只有几次 lap，热路径
    开销可忽略。根因背景：游戏窗口线程短暂不处理消息时，截屏
    （PrintWindow）与静默点击（SendMessageTimeout 投递）都是同步等待，
    任务线程会整段停住且无日志（2026-12-05 五环领取后点追踪 87s）。
    """

    def __init__(self, prefix, limit=SLOW_ROUND_SECONDS):
        self._prefix = prefix
        self._limit = limit
        self._t0 = None
        self._last = 0.0
        self._parts = []
        self._last_warn = 0.0
        self._paused_at = None
        self._pause_depth = 0

    def start(self):
        self._t0 = self._last = time.perf_counter()
        self._parts = []
        self._paused_at = None
        self._pause_depth = 0

    def lap(self, label):
        """记录距上一 lap 的耗时并标注阶段名。未在计时时忽略。"""
        if self._t0 is None:
            return
        now = time.perf_counter()
        self._parts.append((label, now - self._last))
        self._last = now

    def pause(self):
        """暂停累计（可嵌套；与 resume 配平后继续计时）。"""
        if self._t0 is None:
            return
        if self._paused_at is None:
            self._paused_at = time.perf_counter()
        self._pause_depth += 1

    def resume(self):
        """恢复累计；暂停段不计入总耗时与各阶段。未暂停时为空操作。"""
        if self._pause_depth <= 0:
            return
        self._pause_depth -= 1
        if self._pause_depth or self._paused_at is None:
            return
        paused = time.perf_counter() - self._paused_at
        self._t0 += paused
        self._last += paused
        self._paused_at = None

    def finish(self):
        """结束本轮计时；超阈值且未被限频时记 WARN。幂等。"""
        if self._t0 is None:
            return
        # 暂停中结束（长流程正常会用 finally resume，这里兜底）：总耗时
        # 截至暂停点，暂停段不计入
        now = (self._paused_at if self._paused_at is not None
               else time.perf_counter())
        total = now - self._t0
        parts = self._parts + [("其余", now - self._last)]
        self._t0 = None
        self._paused_at = None
        self._pause_depth = 0
        self._parts = []
        if total < self._limit \
                or now - self._last_warn < SLOW_ROUND_LOG_INTERVAL:
            return
        self._last_warn = now
        top = sorted(parts, key=lambda p: -p[1])[:3]
        detail = "、".join(f"{name} {dt:.1f}s" for name, dt in top
                          if dt >= 0.1)
        # 同步窗口调用阶段卡顿 = 疑似窗口无响应；长耗时在对话处理阶段
        # 可能是多页剧情快速翻页（正常），提示文案区分开避免误判
        sync_long = any(name in ("战斗判定", "截屏", "跟踪点击", "点击前判定")
                        and dt >= self._limit for name, dt in parts)
        hint = ("同步窗口调用阻塞，疑似游戏窗口无响应"
                if sync_long else "非同步窗口调用阶段耗时偏长（如多页剧情推进）")
        log(f"[{self._prefix}] 单轮耗时 {total:.1f}s"
            f"（{detail or '阶段未细分'}）——{hint}", "WARN")


# 当前线程 follow 外循环看门狗（多窗口并行时各任务线程独立）。
_ROUND_TIMER_LOCAL = threading.local()


def pause_round_timer():
    """暂停本线程 follow 外循环的单轮耗时累计（已知合法长流程用）。

    庭院打造等长流程在 follow 回调内同步执行（pre_click_handler 的
    「点击前判定」阶段、给与面板对话处理等），耗时 60~90s，会被单轮
    耗时看门狗误报成「同步窗口调用阻塞，疑似游戏窗口无响应」。长流程
    用 try/finally 包住 pause_round_timer() / resume_round_timer()，
    可嵌套，配平后恢复计时（2026-12-06 用户规则：打造不计入单轮耗时）。
    不在 follow_task 调用栈的线程内为空操作。
    """
    timer = getattr(_ROUND_TIMER_LOCAL, "timer", None)
    if timer is not None:
        timer.pause()


def resume_round_timer():
    """恢复 pause_round_timer 暂停的计时；未暂停时为空操作。"""
    timer = getattr(_ROUND_TIMER_LOCAL, "timer", None)
    if timer is not None:
        timer.resume()


def follow_task(win, title, timeout=FOLLOW_TIMEOUT, prefix="",
                extra_dialog_handler=None, green_order=None, progress_key=None,
                green_picker=None, fallback_keywords=None, first_items=None,
                signature_key=None, ignore_empty_key=False, skip_texts=None,
                pre_click_handler=None, require_coord=False,
                post_track_handler=None, signature_ratio=0.8,
                task_gone_polls=None,
                dialog_tpl_gate=True, dialog_extra_gate=None,
                battle_extras_tpl_gate=False,
                story_dialog_dismiss=True, story_known_texts=None,
                stall_recheck=True, stall_recheck_target=None,
                stall_veto_handler=None,
                battle_resume_reclick=False,
                dialog_option_map=None, dialog_option_index_map=None,
                known_green_options=None, wait_handler=None,
                option_click_handler=None, battle_end_handler=None,
                first_option_fallback=False, panel_absent_gone=True,
                walk_track_skip=False,
                battle_fail_handler=None,
                battle_fail_limit=BATTLE_FAIL_STREAK_LIMIT):
    """循环跟踪任务直到完成（prefix 供其他任务复用，如五环）。

    每轮：点击任务当前第一个绿色文案 → 等待任务信息变化（内容更新）
    → 进入下一轮；任务从追踪面板消失即完成。
    等待期间处理对话框（dialog_option_map 指定绿字、skip_texts
    点屏幕中间跳过（None 用默认 DEFAULT_DIALOG_SKIP_TEXTS，{} 禁用——
    五环等自有对话处理的调用方禁用，防误触；文案→点击次数字典，
    不同文案按屏数配置不同连点次数）、known_green_options 已知绿字、
    战斗失败「你输了」点击任务绿字推进）。任务专属小游戏由调用方通过
    wait_handler 注入，引擎本身不内置。
    战斗中跳过识别（任务追踪与坐标不可用），等待战斗结束。

    extra_dialog_handler：附加对话框处理回调 (win, items, img_np) → 是否已处理，
    供其他任务注入专属对话流程（如五环的提交装备）；回调中抛出的异常向上传播，
    供调用方做任务级终止。
    pre_click_handler：点击任务绿字前的检查回调 (win, items, img_np)，可抛异常
    终止跟踪（如五倍锁妖网任务在寻路开始前拦截，人物不起步直接替换领取）。
    回调内若同步执行已知长流程（如 300环的庭院打造），用
    pause_round_timer() / resume_round_timer() 包住，避免被单轮耗时
    看门狗误报成窗口无响应。
    post_track_handler：点击任务绿字成功后的回调 (win)——点完即进入寻路期，
    供组号模式检查队员血蓝（回调自行节流与消化异常，不阻塞跟踪推进）。
    signature_ratio：签名变化判定的相似阈值（默认 0.8）。同图链接变化
    （如五环「去找长安城东李冰冰的替身」→「去找长安城东食婴鬼手下的
    手下」，地图同为长安城东）归一签名相似度实测 0.846，默认阈值将其
    过滤为 OCR 噪声而不点击、任务卡住须人工点链接恢复（2026-11-01
    两轮实测各卡 2.5/7.4 分钟）；五环传 0.9 可检出（单字误读相似度
    ≥0.923 仍被过滤，两字以上误读由确认轮询收敛、误点击只是重复点
    同一链接无害）。
    green_order：多个可点击绿字须按序点击时的顺序关键词列表
    （如 青龙→白虎→朱雀→玄武），传给 track_task；None 时点第一个绿字。
    progress_key：进度判定回调 (items, img_np) → str。任务推进可能只改变
    绿字颜色而文字不变（如四象封印完成关键词变红），文字签名检测不到；
    该回调计算进度键，键变化即视为任务推进（点下一个绿字）。
    None 时仅按文字签名判定。基线在点击前捕获（点击后可能立刻完成，
    首个轮询才建基线会漏检）。
    green_picker：精确点击回调 (items, img_np) → (x, y) 或 None，
    透传给 track_task（同一行内多个绿字须按序点击时使用）。
    fallback_keywords：锚点内容采集失败时的兜底关键词列表（如五环子目标
    「替身/武痴/盗号贼/食婴鬼」），透传给 track_task 在追踪面板区域内
    直接按关键词匹配绿字行点击。
    first_items：调用方刚 OCR 的 (items, img_np)（如领取校验刚确认任务
    出现），首轮跳过截图+OCR，省约 1.2s。
    signature_key：任务文本签名回调 (items, img_np) → str，替代默认的
    标题+首行签名参与相似度比较（五环链接行被 OCR 拆成链接/计数两个
    碎片行且输出顺序抖动，默认签名反复翻转导致重复点击；五环改用
    行序无关的排序拼接签名）。回调返回空串表示「标题在但链接行内容
    不可读」：本轮不点击、不作变化信号，等待下一轮复读（五环过渡帧，
    2026-10-31）。
    ignore_empty_key：进度键为空时不作为变化信号（五环到达 NPC 时
    链接变暗、亮绿关键词集合为空再回弹，属过渡帧抖动；客栈的「」
    是合法终态，默认不启用）。
    require_coord：透传 track_task——点击目标行须含地图坐标，坐标行
    未检出时重试而非行级兜底点击（五环子目标行/剩余时间行不可点，
    2026-10-31）。
    task_gone_polls：任务消失确认的连续未见轮询数（传 _confirm_task_gone）。
    默认 None = TASK_GONE_CONFIRM_POLLS(2)。可传可调用对象，确认时实时
    求值——五倍非黄袍怪轮次传 1（该轮次战斗均为任务最终战斗，任务消失
    即完成；误判由主循环 has_task 复查兜住自愈），黄袍怪多杀轮次保持 2
    （两场战斗之间面板瞬时为空，1 轮会误判完成触发 4s 复查窗口）。
    面板缺席判定（2026-11-12 用户规则，见 _confirm_task_gone）：游戏
    在无追踪任务时会把面板自动收起（只剩左缘小箭头）——追踪面板消失
    即任务结束。修罗/五倍的任务完成由战斗驱动（目标战斗结束后返程），
    不走面板缺席判定；「看打！」进入战斗后战斗结束 → 返程领任务。
    panel_absent_gone：追踪面板缺席是否按任务消失判定（默认 True，保持
    既有任务行为）。传 False 用于「剧情任务会隐藏追踪面板而任务仍在
    进行」的场景（300环 200环剧情环 2026-11-28 用户实机：剧情演出时
    面板消失，任务栏显示目前环数 200/300；旧逻辑按面板缺席判完成 → 主
    循环复核「running」后误走萧举人领取，空等 150s）——调用方须先用
    任务栏复核确认任务仍在，再以本参数重入；等待期内面板缺席不作为
    完成证据，照常处理剧情对话/小游戏，直到面板回归（task_seen 置位
    后恢复常规完成判定）或本次跟踪超时交回调用方复核。
    walk_track_skip：行走期跳过周期追踪面板 OCR（默认关，其他任务零
    影响；wuhuan/xuanshu/kezhan 2026-12-04 开启）。行走中任务文案只在
    到达/交互（站定）后变化，五环追踪面板的倒计时行却逐秒刷新——像素
    门被它每秒击穿，面板 OCR 实际退化成 2s 一次空转（单次 224ms wall/
    594 CPU ms）。开启后行走中复用缓存（保留 TRACK_GATE_MAX_SKIP 安全
    帧），行走→站定首帧强制刷新（到达后的推进立即检出）；假行走（背景
    动画噪声）最坏把变化检测拖到 5s 安全帧，与现有 MAX_SKIP 最坏情况
    一致。行走信号复用内层轮询已算的 walk_watch（~0.1ms，零额外截图）。
    dialog_tpl_gate：高性能模式下用对话框模板门控对话区 OCR（未命中
    模板即跳过，实测匹配 ~9ms vs OCR 470~930ms）。标准对话框
    （巫医/修罗/客栈/五倍领取与开打等）均命中；无标准边框的例外
    面板（客栈奇遇、给予面板、队伍面板、申请加入面板）依赖 OCR 的
    调用方须传 False 或提供 dialog_extra_gate（如客栈用奇遇横幅模板
    补门）——给予/队伍面板本身走模板检测不受影响。
    普通模式（高性能关）门控不生效，行为与旧版一致。
    dialog_extra_gate：补充对话框在场判定回调 (img) → bool。标准模板
    未命中时再调用，命中则仍做对话区 OCR（两者任一在场即放行，如客栈
    奇遇无标准边框但有自己的标题横幅模板）。
    wait_handler：任务专属小游戏/附加等待处理回调
    (win, items, img_np, img) → 是否已处理。在 extras 处理之后、任务面板
    查找之前调用；命中则本帧跳过识别、下一轮询继续（如玄枢的钓鱼/机关/
    锄遗聚宝）。引擎本身不感知任何任务专属小游戏。
    option_click_handler：对话框选项点击成功后的回调 (opt)，用于任务专属
    的 armed 动作（如点击「先钓一下再说！」后开启钓鱼窗口检测）。
    first_option_fallback：对话框出现但选项不在任何配置表里时默认点
    第一个整行绿字选项（用户 2026-11-28 规则，300环启用）。默认关，
    其他任务零影响。
    dialog_option_map / dialog_option_index_map / known_green_options：
    任务对话表；缺省用共享默认表（保持既有任务行为）。
    battle_extras_tpl_gate：战斗中 extras 通道（每 BATTLE_EXTRAS_INTERVAL
    一次对话框区域 OCR）加模板预检——战斗 UI 无标准对话框边框时跳过
    OCR（战斗帧模板分实测 0.52~0.63 < 0.79，2026-11-07），但保留
    空 items 心跳调用：依赖战斗期调用维持状态的处理器（五倍黄袍怪
    _hpg_was_in_battle）语义不变，空 items 也免去战斗 UI 文本误触发；
    默认 False 保持原行为。真对话框在场时模板命中、OCR 照跑，行为
    不变。仅当调用方确认其战斗中对话为标准边框时传 True（战斗中
    可能出现无边框面板对话的调用方勿开）。
    story_dialog_dismiss：内层轮询兜底——无绿字选项且不在任何已知
    对话表里的标准对话框（NPC 剧情台词）点屏幕中间推进/关闭。不处理
    时它常驻屏幕，对话门每轮命中、对话区每 0.5s 全量 OCR 空烧
    （2026-11-10 实测，见 dialog_common.StoryDialogDismisser）。
    自行实现了等价兜底（含任务专属抑制窗口，如五环给与面板预期）
    的调用方传 False。
    story_known_texts：剧情对话兜底的「已知对话表」（默认共享
    DEFAULT_DIALOG_OPTION_MAP）。复用本引擎的任务（名望）传自己的选项表
    ——否则本任务的带选项对话不在已知表内、选项未渲染时会被误判为
    无选项剧情对话点屏关闭（2026-11-10）。
    stall_recheck：寻路停滞看门狗（2026-12-15 起默认开启，全任务统一）。
    人物原地不动、无对话框、任务签名不变/不可读时，follow 旧逻辑只能
    空等到跟踪超时（300环/五环 1800s，实测站定 >3 分钟无任何日志——
    外层空签名/签名未变等待分支没有看门狗）。现在函数级看门狗覆盖
    外层与内层全部等待分支：位置文字区逐轮像素比对（长时「移动」由
    _StillProbe 坐标 OCR 复核，防背景动画误判），非战斗、本帧无对话
    动作、无标准对话框且静止 ≥STALL_RECHECK_SECONDS 时补点一次任务
    追踪链接（每轮至多 STALL_RECHECK_MAX 次，补点后重新计时）；补点
    次数耗尽仍站定则提前结束本轮跟踪交回任务主循环恢复，不再静默
    空等到超时。stall_recheck_target 仅保留兼容：None=全轮次（默认），
    str/集合按签名子串命中（旧白名单用法，新代码勿再使用——按腿白名单
    不可持续，见 2026-12-10 玄枢石精/小妖精腿教训）。传 False 可整项
    关闭（已知合法长站定任务）。stall_veto_handler：可选回调
    (win, items, img_np, img) → bool，返回 True 表示「本帧站定属任务
    状态机正常等待」——重置站定计时且不补点（如名望子任务状态机在
    等到达/结果期间 extras 返回 False 但不该被通用补点干预）。
    battle_resume_reclick：战斗结束后的寻路恢复补点（默认关，五环
    2026-11-14 用户规则）。点任务链接发起的自动寻路被战斗打断后，正常
    情况胜利推进使签名变化、follow 点新链接；异常情况（战败/遭遇战打断
    后未恢复）签名不变，follow 会空等到超时。开启后战斗线程确认结束起
    宽限 BATTLE_RECLICK_GRACE 秒等面板更新，仍未变化且人物连续站定
    BATTLE_RECLICK_STILL 秒、本帧无对话动作时补点一次任务链接恢复寻路
    （重新进入战斗），每次战斗结束至多 BATTLE_RECLICK_MAX 次。
    battle_end_handler：战斗结束回调 (win, img) → 是否已判定失败（默认
    None 零开销）。在战斗线程确认结束后的首个非战斗帧调用——内层轮询
    与外层等待两条战斗结束路径都会覆盖；调用点先于任务消失确认：死亡
    落轮回司时任务追踪面板可能被游戏收起，「面板消失=任务结束」会误判
    完成为胜利（2026-11-11 修罗日志实测）。返回 True 表示调用方判定本
    轮战斗失败并接管，follow 立即返回 (False, "战斗结束判定为战斗失败")
    交回调用方处理（如取消任务后重新领取/归队）；返回 False 继续正常
    跟踪。回调异常只记日志、不中断跟踪。
    battle_fail_handler：连续战斗失败处理回调 (win) → 任意（默认 None
    关闭）。一轮战斗结束 + 对话收尾后任务仍未推进（battle_resume_reclick
    判据）即计一次「战斗失败」（不依赖战败台词）；连续
    battle_fail_limit 次时同步调用，供调用方执行任务专属恢复（如五环
    连续两次战败 → 洛阳城巫医医治召唤兽）。回调返回后 follow 继续按
    原路径补点任务链接恢复战斗；异常只记日志。任何任务推进确认清零计数。
    返回 (是否完成, 描述)。
    """
    deadline = time.time() + timeout
    # 无选项剧情对话点屏推进兜底（2026-11-10，见 dialog_common.
    # StoryDialogDismisser）。已知对话表用任务选项表：其对话的绿字选项
    # 未渲染时只等待，不当剧情对话点屏（防误关/误推进）
    option_map = DEFAULT_DIALOG_OPTION_MAP if dialog_option_map is None \
        else dialog_option_map
    option_index_map = DEFAULT_DIALOG_OPTION_INDEX_MAP \
        if dialog_option_index_map is None else dialog_option_index_map
    known_options = DEFAULT_KNOWN_GREEN_OPTIONS \
        if known_green_options is None else known_green_options
    # 已知对话表默认用任务选项表：其对话的绿字选项未渲染时只等待，
    # 不当剧情对话点屏（防误关/误推进）
    known_texts = option_map if story_known_texts is None \
        else story_known_texts
    story_gate = StoryDialogDismisser(known_texts=known_texts) \
        if story_dialog_dismiss else None
    battle_since = None  # 战斗中等待起点：战斗时间不计入跟踪超时（2026-11-06
                         # 实测黄袍怪多杀单轮任务内含 4~5 场战斗约 4 分钟，吃满
                         # 300s 超时后 follow 死于战斗中途，主循环丢失任务完成
                         # 信号——战后不走返程反而误入领取流程走回宝象国；
                         # 战斗是任务推进的外部等待，不应消耗「任务卡死」预算）
    post_battle_burst_until = 0.0  # 战斗结束后追踪面板 OCR 强刷截止时刻
                                   # （见 POST_BATTLE_OCR_BURST）
    battle_just_ended = False  # 外层刚刚等待完一场战斗（首个非战斗轮）：
                               # 供 battle_end_handler 判定战斗失败
    rounds = 0
    task_seen = False  # 本轮跟踪中任务是否曾被识别到：完成须满足
                       # 「无→有→无」——从未出现即确认消失是假完成
                       # （实测客栈 3s 一轮 0 次点击假完成，任务与对话框
                       # 都没执行；此时领取大概率失败，应报错回主循环重试）
    last_clicked_sig = None
    progressed = False
    battle_fail_streak = 0      # 连续战斗失败（战斗结束任务未推进）次数
    battle_fail_pending = False # 刚结束一场战斗，等待任务推进判定胜负
    last_items = None
    empty_sig_streak = 0  # 连续空签名次数（外循环退避节奏用）
    round_timer = _RoundTimer(prefix)  # 单轮耗时看门狗（见 SLOW_ROUND_SECONDS）
    # 线程本地登记：回调里的已知长流程（庭院打造等）经 pause_round_timer
    # 暂停计时；follow 结束后残留引用无副作用（计时已停，pause 为空操作）
    _ROUND_TIMER_LOCAL.timer = round_timer

    # ---- 任务块 2x 重识别兜底（2026-12-15 统一，所有任务共用）----
    # 追踪正文压在明亮/纹理背景上时区域快引擎可能只读出标题、正文整段
    # 漏检（300环千古一题 2026-12-15 实机；五环 2026-12-10 实机）：默认
    # 签名退化为标题，任务私有 signature_key 返回 ""（空签名分支不点击
    # 也不作变化信号），人物原地站定。这里统一兜底：任务正文读不出或
    # 签名为空时，同一帧用 task_tracker.ocr_task_block_zoom 重读一次
    # （按任务块像素缓存，~0.17s），成功则以重识别行替换原任务块行——
    # 签名、进度键、pre_click 解析与点击定位共用完整正文。任务模块不再
    # 需要各自实现 zoom 回退。
    def _zoom_items(img_np):
        """同帧/同面板像素 2x 重识别（懒执行、按任务块像素缓存）。

        共享缓存按「帧对象 + 任务块裁剪像素」复用：TrackGate 复用面板
        OCR 结论窗口内多个新帧（面板像素未变）只做一次 2x OCR；日志
        统一在共享缓存内 10s 节流打一条。
        """
        if img_np is None:
            return []
        return task_tracker.ocr_task_block_zoom_cached(
            img_np, log_prefix=f"[{prefix}] ")

    def _raw_sig(items, img_np, task):
        """当前帧的任务文本签名（signature_key 优先，默认标题+首行）。"""
        if signature_key is not None:
            return signature_key(items, img_np)
        return task_tracker.task_signature(task)

    def _read_task(items, img_np, task):
        """任务识别 + 正文不可读兜底，返回 (task, items, sig)。

        正文行缺失（task["lines"] 空）或签名为空时，同一帧任务块 2x
        重识别兜底：成功则以重识别行替换任务块 OCR 行（其余行保留）；
        失败保持原结果（过渡帧语义不变）。
        """
        sig = _raw_sig(items, img_np, task)
        if sig and task["lines"]:
            return task, items, sig
        zitems = _zoom_items(img_np)
        if not zitems:
            return task, items, sig
        ztask = task_tracker.find_task(
            task_tracker.group_tasks(
                zitems, task_tracker.panel_row_xmax(img_np)),
            title)
        if ztask is None:
            return task, items, sig
        zsig = _raw_sig(zitems, img_np, ztask)
        if not zsig and not (ztask["lines"] and not task["lines"]):
            return task, items, sig
        region = task_tracker.task_block_region(np.asarray(img_np))
        merged = _merge_task_block_items(items, zitems, region)
        return ztask, merged, (zsig or sig)

    def _key_of(items, img_np):
        """进度键（progress_key 首次读取为空时用 2x 重识别行重试）。"""
        if progress_key is None:
            return None
        key = progress_key(items, img_np)
        if key:
            return key
        zitems = _zoom_items(img_np)
        if zitems:
            zkey = progress_key(zitems, img_np)
            if zkey:
                return zkey
        return key

    def _gone_polls():
        """任务消失确认轮数（可调用对象实时求值，见 task_gone_polls 说明）。"""
        if callable(task_gone_polls):
            return task_gone_polls()
        return TASK_GONE_CONFIRM_POLLS if task_gone_polls is None \
            else task_gone_polls

    absent_veto_logged = [False]
    walk_skip_logged = False  # 行走降频日志：每次跟踪只打一次（便于观察生效）

    def _absent_tolerated(img):
        """剧情过渡容忍（panel_absent_gone=False）：面板缺席且任务本轮
        尚未被识别到 → 不当作完成证据（见 panel_absent_gone 说明）。

        限定 task_seen 未置位：面板回归、任务被识别后立即恢复常规完成
        判定——剧情环在后续轮次再隐藏面板时，由调用方（任务栏复核）
        再次以本模式重入，避免每次剧情过渡都空等到超时。
        """
        if panel_absent_gone or task_seen:
            return False
        absent = not task_tracker.panel_visible(img=img, win=win)
        if absent and not absent_veto_logged[0]:
            absent_veto_logged[0] = True
            log(f"[{prefix}] 追踪面板缺席但任务仍在（剧情过渡），"
                f"不做任务消失判定，继续处理对话等待面板回归", "INFO")
        return absent

    def _dialogs(items, img_np, img):
        """内置对话框处理链（参数集固定，见 _handle_dialogs）。"""
        return _handle_dialogs(
            win, items, img_np, img, title=title, prefix=prefix,
            story_gate=story_gate, green_order=green_order,
            green_picker=green_picker, fallback_keywords=fallback_keywords,
            require_coord=require_coord, skip_texts=skip_texts,
            dialog_option_map=option_map,
            dialog_option_index_map=option_index_map,
            known_green_options=known_options,
            option_click_handler=option_click_handler,
            first_option_fallback=first_option_fallback)

    # ---- 寻路停滞看门狗（函数级统一状态，覆盖外层/内层全部等待分支）----
    # 2026-12-15 统一：原先每轮点击后在内层循环新建、且仅 stall_recheck
    # 开启时生效；外层空签名/签名未变更等待分支没有看门狗，面板 OCR
    # 不可读或链接未点出时人物原地站定直到 follow 超时（300环/五环
    # 1800s）。现提升到函数级、默认全任务开启、内外循环共用同一状态与
    # 补点额度（每次成功点击任务链接重置额度）。
    stall_watch = _StillProbe() if stall_recheck else None
    stall_reclicks = 0

    def _stall_reset():
        if stall_watch is not None:
            stall_watch.reset()

    def _stall_guard(img, dlg_handled, sig="", items=None, img_np=None):
        """寻路停滞看门狗：站定且无对话动作时补点任务追踪链接。

        返回 None=未触发或已补点；返回 str=补点次数耗尽仍站定，调用方
        应结束本轮跟踪交回任务主循环恢复（不再静默空等到跟踪超时）。
        """
        nonlocal stall_reclicks
        if stall_watch is None or img is None:
            return None
        if not _stall_target_hit(stall_recheck_target, sig or ""):
            return None
        if stall_veto_handler is not None:
            try:
                if stall_veto_handler(win, items or [], img_np, img):
                    stall_watch.reset()  # 任务状态机正常等待：不计站定
                    return None
            except Exception as e:
                log(f"[{prefix}] stall_veto_handler 异常: {e}", "WARN")
        if dlg_handled:
            stall_watch.reset()  # 本帧有对话动作：静止计时重新开始
            return None
        still = stall_watch.seconds(img, win)
        if still < STALL_DIALOG_CHECK_SECONDS:
            return None
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            stall_watch.reset()  # 对话框在场：站定属正常
            return None
        if still < STALL_RECHECK_SECONDS:
            return None
        if stall_reclicks >= STALL_RECHECK_MAX:
            stall_watch.reset()
            return (f"寻路停滞 {still:.0f}s（已补点任务链接 "
                    f"{stall_reclicks} 次仍未恢复）")
        ok_s, info_s = task_tracker.track_task(
            win, title, green_order=green_order,
            green_picker=green_picker,
            fallback_keywords=fallback_keywords,
            require_coord=require_coord)
        stall_reclicks += 1
        stall_watch.reset()
        if ok_s:
            app_utils.mark_track_walk()
            log(f"[{prefix}] 寻路停滞 {still:.0f}s"
                f"（无对话框/战斗），已补点任务链接恢复寻路", "WARN")
        else:
            log(f"[{prefix}] 寻路停滞 {still:.0f}s，"
                f"补点任务链接失败: {info_s}", "WARN")
        return None

    # 战斗等待不消耗跟踪超时：battle_since 置位期间（战斗进行中）即使
    # deadline 已过也不退出，战斗结束后才把等待时长顺延进 deadline。
    # 原条件只看 deadline：战斗跨过超时点时循环直接退出判超时（违背
    # 「战斗等待时间不计入超时」设计；2026-12-22 名望沙都修罗 follow
    # 超时恰逢开战导致完成未计数教训）
    while time.time() < deadline or battle_since is not None:
        # 上一轮以 continue 结束：补一次单轮耗时判定（点击成功路径在进入
        # 等待循环前已 finish，这里幂等空转）
        round_timer.finish()
        round_timer.start()
        # 会话级中止（顶号等）：检测线程只置标志，主任务线程在此抛出，
        # 穿透任务循环由 task_start 干净收口（2026-11-22 方案 A）
        app_utils.raise_if_aborted()
        # 组号 pass 进行中（战斗线程在切队员 Tab）：屏幕不是队长，
        # 跳过本轮识别防误点队员账号
        if tab_group.pass_active:
            _stall_reset()
            time.sleep(FOLLOW_POLL_INTERVAL)
            continue
        # 组号护栏：pass 切回失败残留时 ensure 自动切回队长 Tab 再点寻路
        # （点任务追踪/对话框绝不能落在队员 Tab 上）；用户手动切走只暂停
        # 等待（不抢切回），暂停时长不计入跟踪超时
        if tab_group.active() and not tab_group.ensure_leader_tab(win):
            deadline += FOLLOW_POLL_INTERVAL
            _stall_reset()
            time.sleep(FOLLOW_POLL_INTERVAL)
            continue
        # 战斗中：任务追踪不可用（可能误判任务消失），等待战斗结束。
        # 战斗等待时间不计入超时（deadline 顺延，见 battle_since 说明）。
        # 战斗线程确认状态优先（廉价读）：单帧模板判定在战斗动画间隙
        # 会漏匹配，漏掉的帧会走进任务消失确认空烧 6s（2026-11-11 实测）
        if battle_watch_in_battle() or is_in_battle(win):
            _stall_reset()
            if battle_since is None:
                battle_since = time.time()
            time.sleep(FOLLOW_POLL_INTERVAL)
            continue
        if battle_since is not None:
            deadline += time.time() - battle_since
            battle_since = None
            battle_just_ended = True  # 本帧为战斗结束后首个非战斗轮
            battle_fail_pending = True  # 战斗结束：等任务推进确认胜负
            post_battle_burst_until = time.time() + POST_BATTLE_OCR_BURST
        round_timer.lap("战斗判定")  # 含 is_in_battle 的截屏+模板判定
        # 复用最近一次 OCR 结果（内层轮询确认推进时或领取校验命中时），
        # 省一次截图+OCR；该帧同样透传给 track_task 与进度键基线，
        # 点击路径上一共省掉约 3.5s 的重复 OCR
        img = None  # 本轮新截帧（复用 OCR 结果时无帧：不得把旧帧传给
                    # 任务消失确认，防陈旧帧误导确认结论）
        if last_items is not None:
            items, img_np = last_items
            last_items = None
        elif first_items is not None:
            items, img_np = first_items
            first_items = None
        else:
            img = win.capture(force_activate=False)
            round_timer.lap("截屏")
            if img is None:
                time.sleep(FOLLOW_POLL_INTERVAL)
                continue
            items, img_np = task_tracker.ocr_follow(img)
            round_timer.lap("OCR")
            # 顶号检测：双区域 OCR 已含对话区，命中即中止（零额外成本）。
            # 内层等待循环也有同款检查（外层每轮会重新 OCR 双区域）
            if abort_if_kicked(items, where=f"[{prefix}]" if prefix else ""):
                app_utils.raise_if_aborted()
        just_ended = battle_just_ended  # 本拍是否为战斗结束后首拍（先取后清）
        if battle_just_ended:
            # 战斗结束回调（默认 None 零开销）：须先于任务消失判定——
            # 死亡落轮回司时追踪面板可能被收起，直接走消失确认会误判
            # 完成为胜利（2026-11-11 修罗日志实测）
            battle_just_ended = False
            if battle_end_handler is not None:
                try:
                    if battle_end_handler(win, img):
                        return False, "战斗结束判定为战斗失败"
                except Exception as e:
                    log(f"[{prefix}] battle_end_handler 异常: {e}", "WARN")
        task = task_tracker.find_task(
            task_tracker.group_tasks(items, task_tracker.panel_row_xmax(img_np)),
            title)
        if task is None:
            if _absent_tolerated(img):
                # 剧情过渡（panel_absent_gone=False）：面板缺席不是完成
                # 证据，本帧照常处理对话/小游戏，等面板回归（本分支是
                # 等待期主循环，与内层 poll 同一条处理链）
                handled = False
                if extra_dialog_handler is not None:
                    handled = extra_dialog_handler(win, items, img_np)
                if not handled and wait_handler is not None:
                    handled = wait_handler(win, items, img_np, img)
                if not handled:
                    _dialogs(items, img_np, img)
                _stall_reset()  # 面板缺席：静止属正常，不补点
                round_timer.lap("对话处理")
                time.sleep(FOLLOW_POLL_INTERVAL)
                continue
            # 战斗刚结束的首个非战斗轮：面板缺席按任务消失处理（用户
            # 2026-11-11 确认）——否则要空等 6s 后不判定（战斗结束
            # 返程慢 10s）
            if _confirm_task_gone(win, title, fallback_keywords,
                first_img=img, polls=_gone_polls(),
                low_contrast_recheck=not just_ended):
                if _task_gone_dialog_guard(win, extra_dialog_handler,
                    tpl_gate=dialog_tpl_gate,
                    extra_gate=dialog_extra_gate):
                    _stall_reset()
                    continue  # 弹窗仍在：先处理，下一轮再确认任务消失
                if not task_seen:
                    # 诊断：转储追踪面板 OCR 行——宽松匹配（领取校验
                    # has_task）命中而分组匹配（find_task）漏任务时，
                    # 标题行形态即根因（五环实测死循环 2026-10-15）
                    try:
                        img2 = win.capture(force_activate=False)
                        if img2 is not None:
                            items2, _ = task_tracker.ocr_track(img2)
                            dump = " | ".join(f"「{t[0]}」" for t in items2
                                              if t[2] >= 0.55)
                            log(f"[{prefix}] 追踪面板 OCR: {dump or '(无)'}", "WARN")
                    except Exception:
                        pass
                    return False, f"任务从未出现在追踪面板（跟踪 {rounds} 次点击，领取可能失败）"
                return True, f"任务已从任务追踪中消失（本轮跟踪 {rounds} 次点击）"
            _stall_reset()
            continue  # 瞬时漏读：任务仍在，继续跟踪
        task_seen = True
        task, items, sig = _read_task(items, img_np, task)
        round_timer.lap("任务识别")
        if not sig:
            # 标题在但链接行未检出（signature_key 返回空串，如五环链接行
            # 被区域 OCR 漏读/拆碎的过渡帧；zoom 重识别也仍未读出）：
            # 不点击也不作变化信号；对话处理照常（等待期间可能弹出任务
            # 对话，不处理会卡到超时）。内置对话链也须跑，不能只跑 extras：
            # 无选项剧情对话只有内置链（剧情点屏兜底）会推进（同内层
            # 轮询空签名分支）。看门狗同链补跑：签名不可读时分不清
            # 「任务已推进/寻路已断」，人物站定且无对话时按同一规则补点。
            # 连续空签名逐步退避至 1.5s：外循环每轮全区域 OCR（约 1.2s），
            # 不退避会以 2Hz 空烧 CPU
            empty_sig_streak += 1
            handled = False
            if extra_dialog_handler is not None:
                handled = extra_dialog_handler(win, items, img_np)
            if not handled and wait_handler is not None:
                handled = wait_handler(win, items, img_np, img)
            if not handled:
                handled = _dialogs(items, img_np, img)
            round_timer.lap("对话处理")
            give_up = _stall_guard(img, handled, "", items, img_np)
            if give_up:
                round_timer.finish()
                return False, give_up
            time.sleep(min(1.5, FOLLOW_POLL_INTERVAL * empty_sig_streak))
            continue
        empty_sig_streak = 0
        if last_clicked_sig is not None and _signatures_similar(sig, last_clicked_sig,
                                                                ratio=signature_ratio) \
                and not progressed:
            # 任务信息未真实变化（OCR 噪声抖动）→ 不重复点击，继续等待
            # progressed=True 时（进度键已变化）允许继续点击下一个绿字。
            # 阻塞期仍须处理任务对话（如五环提交装备）：对话框出现时
            # 任务签名不变，不处理会一直卡到跟踪超时
            handled = False
            if extra_dialog_handler is not None:
                handled = extra_dialog_handler(win, items, img_np)
            if not handled and wait_handler is not None:
                handled = wait_handler(win, items, img_np, img)
            round_timer.lap("对话处理")
            give_up = _stall_guard(img, handled, sig, items, img_np)
            if give_up:
                round_timer.finish()
                return False, give_up
            time.sleep(FOLLOW_POLL_INTERVAL)
            continue
        # 点击前检查（可选回调，可抛异常终止跟踪）：在点任务绿字之前
        # 调用——需要替换的任务（如锁妖网）在寻路开始前拦截，人物
        # 不起步、原地进入替换领取（原流程先点链接开始寻路，内层轮询
        # 才检测到，白走一段再折返）
        if pre_click_handler is not None:
            pre_click_handler(win, items, img_np)
        # 进度键基线：直接用当前帧（点击前捕获；点击后目标可能立刻完成
        # 变色，首个轮询才建基线会漏检该变化导致卡住）
        pre_key = _key_of(items, img_np)
        round_timer.lap("点击前判定")
        ok, info = task_tracker.track_task(win, title, green_order=green_order,
                                           green_picker=green_picker,
                                           fallback_keywords=fallback_keywords,
                                           pre_items=(items, img_np),
                                           require_coord=require_coord)
        round_timer.lap("跟踪点击")  # 含 track_task 内的绿字定位与静默点击
        if not ok:
            # 任务可能恰在本次点击尝试前完成：面板过渡帧标题/内容仍在但
            # 绿字链接已消失，track_task 找不到可点击绿字返回失败。变化
            # 确认落在完成瞬间时必然走到这里（2026-11-13 客栈第 20 次
            # 完成记漏：进度键确认前对话框/extras 持续复位 changed_once，
            # 确认后才补这次多余点击，点不到绿字 → 整轮 fail 少记 1 次）。
            # 先做任务消失确认：确认消失即按完成返回（用户规则：任务追踪
            # 消失=任务结束），任务仍在才保持原失败。
            if _absent_tolerated(img):
                # 剧情过渡：面板缺席不判完成，回外层继续等待面板回归
                continue
            if _confirm_task_gone(win, title, fallback_keywords,
                                  polls=_gone_polls(),
                                  low_contrast_recheck=True):
                if _task_gone_dialog_guard(win, extra_dialog_handler,
                    tpl_gate=dialog_tpl_gate,
                    extra_gate=dialog_extra_gate):
                    continue  # 弹窗仍在：先处理，下一轮再确认
                if not task_seen:
                    round_timer.finish()
                    return False, info
                return True, f"任务已从任务追踪中消失（本轮跟踪 {rounds} 次点击）"
            round_timer.finish()
            return False, info
        last_clicked_sig = sig
        rounds += 1
        progressed = False
        # 新点击发起寻路：站定计时重建（旧行为每轮新建 _StillProbe）、
        # 补点额度清零
        if stall_recheck:
            stall_watch = _StillProbe()
        stall_reclicks = 0
        debug_overlay.set_phase("寻路中")  # 看板阶段（点击任务绿字后自动寻路）
        log(f"[{prefix}] 第 {rounds} 轮跟踪完成，等待任务信息变化", "SYS")
        round_timer.finish()  # 点击前的判定段结束：超阈值记耗时告警
        # 寻路期安全窗口：先续用摄妖香（到期才执行）再跑回调——组号
        # 模式回调 = 队员血蓝 pass，顺序「点击寻路 → 摄妖香 → 切 Tab
        # 血蓝」（用户 2026-11-04；弹框阶段背包交互无效）
        app_utils.mark_track_walk()  # 寻路信号：空闲期摄妖香兜底的时钟
        _maybe_sheyaoxiang(win)
        if post_track_handler is not None:
            try:
                post_track_handler(win)
            except Exception as e:
                log(f"[{prefix}] post_track_handler 异常: {e}", "WARN")

        # 等待任务信息变化或任务消失；期间处理对话框选项
        changed_once = False
        changed_kind = None    # 首次变化来自哪个信号："text"/"key"——
                               # 确认轮询须验证同一信号（旧逻辑文本/进度键
                               # 各自单次抖动可组合骗过确认，导致重复点击）
        changed_sig = None     # 首次变化时的文本签名：确认轮询的新签名
                               # 须与其相似（过滤 A→B→A 的 OCR 抖动）
        changed_key = None     # 首次变化时的进度键：确认轮询的键须与其
                               # 相等（过滤单轮询键抖动）
        baseline_key = pre_key
        first_poll = pre_key is None
        last_poll_img = None
        last_poll_items = None
        track_gate = task_tracker.TrackGate(
            walk_skip=walk_track_skip)  # 面板差分门（共享组件，见 task_tracker）
        last_battle_extras_at = 0.0 # 战斗中 extras 上次对话框 OCR 时间（限频）
        was_battle = False      # 本轮询前处于战斗（战斗结束转换帧直接做任务消失确认）；
                                # 战斗帧与战斗线程确认状态都会置位，动画间隙不消费
        # 寻路停滞看门狗状态已提升到函数级（见 _stall_guard；跨轮/跨
        # 内外循环共用，点击成功后重置计时与补点额度）
        # 战斗结束补点恢复状态（battle_resume_reclick，见常量说明）：
        # battle_reclick_at 为战斗线程确认结束时刻（None=不在战后窗口），
        # battle_reclicks 为本次战斗结束以来的补点次数；站定计时用
        # _StillProbe（位置文字区像素比对 + 背景动画时坐标 OCR 复核）
        battle_reclick_at = None
        battle_reclicks = 0
        reclick_watch = _StillProbe(
            verify_after=BATTLE_RECLICK_VERIFY_AFTER) \
            if battle_resume_reclick else None
        # 行走判定（位置文字区像素差分，零 OCR ~0.1ms/次）：行走中整帧
        # 全等比必不命中（世界像素持续变化），据此跳过每轮整帧比较
        # （2026-12-03 py-spy 实测 tobytes/np.asarray 为热路径成本之一）
        walk_watch = MoveWatch()

        # 战斗等待不消耗跟踪超时（同外层）：战斗跨过超时点仍继续等待，
        # 战后顺延 deadline 再判进展
        while time.time() < deadline or battle_since is not None:
            # 会话级中止（顶号）：检测线程只置标志（战斗帧/守卫内 OCR
            # 命中），内层等待循环可能长时间不回外层，必须每轮检查
            app_utils.raise_if_aborted()
            poll_interval = CONFIRM_POLL_INTERVAL if changed_once else FOLLOW_POLL_INTERVAL
            time.sleep(poll_interval)
            # 组号 pass 进行中：屏幕是队员 Tab，跳过本轮识别（同外层护栏）
            if tab_group.pass_active:
                if stall_watch is not None:
                    stall_watch.reset()  # 屏幕是队员 Tab，位置区不可比
                continue
            # 用户手动切到队员 Tab（2026-11-13 用户实机）：队员屏没有本
            # 任务的任务追踪，继续识别会把「面板不在场」判成任务消失；
            # 队员的对话框也会被当队长对话框处理。暂停识别与点击，切回
            # 队长 Tab 后继续（暂停期逐轮顺延 deadline，不计入跟踪超时）。
            if not tab_group.on_leader_screen(win):
                deadline += poll_interval
                if tab_group.stray_off_leader():
                    # pass 切回队长失败残留（2026-12-31 修罗实机）：程序
                    # 自己切走的——尝试切回队长 Tab；用户手动切走仍只等待
                    tab_group.ensure_leader_tab(win)
                tab_group.note_off_leader(f"[{prefix}] ")
                if stall_watch is not None:
                    stall_watch.reset()
                continue
            img = win.capture(force_activate=False)
            if img is None:
                continue
            # 战斗帧判定前置（性能 2026-10-27）：战斗 UI 遮挡追踪面板，
            # 面板差分门与帧复用均失效（战斗动画帧帧不同），先判战斗、
            # 命中即跳过面板/对话框全量 OCR——原先 OCR 在战斗判定之前，
            # 战斗期每轮空烧双区域 OCR（实测 1.4-2.2 CPU 秒/次）。
            # 战斗线程确认状态一并采信（2026-11-11）：操作条/回合横幅
            # 单帧漏匹配的动画间隙帧必须仍按战斗处理——旧实现把间隙帧
            # 当战后首帧，消费 was_battle 并进任务消失确认空烧 6s，真
            # 战斗结束反而退回严格路径再烧 6s（13:49/13:52 实测返程慢
            # 10~30s）
            # 战斗线程确认状态优先（廉价读，2026-12-03 py-spy 实测：确认
            # 战斗期间 follow 每轮仍重复模板判定，~0.05 核/窗口白烧）；
            # 单帧模板判定留作兜底（进场 1s 确认窗口/战斗线程未运行），
            # OR 语义与原实现一致
            if battle_watch_in_battle() or is_in_battle_frame(img):
                was_battle = True
                if stall_watch is not None:
                    stall_watch.reset()  # 战斗中位置不可比，战后重新计时
                # 新一轮战斗：战后补点窗口作废，战斗结束处重新计时
                battle_reclick_at = None
                battle_reclicks = 0
                if reclick_watch is not None:
                    reclick_watch.reset()
                # 战斗等待时间不计入超时（与外层 is_in_battle 门同一预算；
                # 首个非战斗帧处一次性顺延 deadline）
                if battle_since is None:
                    battle_since = time.time()
                # 确认轮询期战斗帧：保持原 2s 退避（确认轮询间隔仅 0.2s，
                # 不退避会以 5Hz 截窗+匹配空烧）
                if changed_once:
                    time.sleep(2.0)
                    continue
                # 战斗中也可能出现任务对话（如五环提交装备）：保留对话框
                # 区域 OCR 供 extras 处理；限频替代差分门（动画帧门控失效）。
                # battle_extras_tpl_gate=True 的调用方（修罗/五倍）：战斗 UI
                # 无标准对话框边框，模板未命中即跳过对话框区 OCR（实测
                # ~1.2s/2s 白烧）；但保留空 items 心跳调用——五倍黄袍怪
                # 状态机靠战斗期调用维护 _hpg_was_in_battle（多杀重链的
                # 战斗结束沿），空 items 也天然免去战斗 UI 文本误触发
                # （锁妖网关键词/开打 2x 兜底）。真对话框在场时模板命中、
                # OCR 照跑，行为不变
                now = time.time()
                if extra_dialog_handler is not None \
                        and now - last_battle_extras_at >= BATTLE_EXTRAS_INTERVAL:
                    last_battle_extras_at = now
                    if battle_extras_tpl_gate and dialog_ocr_skip(img, win) \
                            and not (dialog_extra_gate is not None
                                     and dialog_extra_gate(img)):
                        extra_dialog_handler(win, [],
                                             np.zeros_like(np.asarray(img)))
                        continue
                    items_d, img_np_d = game_map.ocr_region(
                        img, task_tracker.DIALOG_REGION)
                    # 顶号检测复用本帧对话区 OCR：命中即置中止标志，下一轮
                    # 循环头 raise_if_aborted 抛出（战斗线程不在此抛）
                    abort_if_kicked(items_d,
                                    where=f"[{prefix}]" if prefix else "")
                    extra_dialog_handler(win, items_d, img_np_d)
                continue
            if battle_since is not None:
                # 首个非战斗帧：战斗等待时长一次性顺延 deadline（战斗不消耗
                # 「任务卡死」超时预算，见 battle_since 说明）
                deadline += time.time() - battle_since
                battle_since = None
                battle_fail_pending = True  # 战斗结束：等任务推进确认胜负
                post_battle_burst_until = time.time() + POST_BATTLE_OCR_BURST
                if reclick_watch is not None:
                    # 战斗线程确认结束：战后补点宽限期起点；战斗帧位置
                    # 不可比，站定计时从本帧重建
                    battle_reclick_at = time.time()
                    reclick_watch.reset()
            if changed_once:
                # 确认轮询：只复查追踪面板区域的任务签名/进度键（区域更小
                # OCR 更快），跳过对话框处理，最快确认变化。战斗帧已在
                # 循环头部拦截。验证首次变化时的同一信号且新值稳定：文本
                # 变化须新签名与首次变化时相似；进度键变化须与首次变化时
                # 相等。单一信号的单次 OCR 抖动被过滤，两个信号各抖一次
                # 也无法组合骗过
                items = track_gate.ocr(
                    img, skip_when_absent=not panel_absent_gone)
                img_np = np.zeros_like(np.asarray(img))
                track_gate.paste_track(img, img_np)
                task2 = task_tracker.find_task(
                    task_tracker.group_tasks(
                        items, task_tracker.panel_row_xmax(img_np)),
                    title)
                if task2 is None:
                    if _absent_tolerated(img):
                        # 剧情过渡：面板缺席不判完成，处理对话后回正常轮询
                        _stall_reset()
                        _dialogs(items, img_np, img)
                        changed_once = False
                        continue
                    if _confirm_task_gone(win, title, fallback_keywords,
                        first_img=img, polls=_gone_polls(),
                        low_contrast_recheck=not was_battle):
                        if _task_gone_dialog_guard(win, extra_dialog_handler,
                            tpl_gate=dialog_tpl_gate,
                            extra_gate=dialog_extra_gate):
                            _stall_reset()
                            changed_once = False
                            continue
                        if not task_seen:
                            return False, f"任务从未出现在追踪面板（跟踪 {rounds} 次点击，领取可能失败）"
                        return True, f"任务已从任务追踪中消失（本轮跟踪 {rounds} 次点击）"
                    _stall_reset()
                    changed_once = False  # 面板瞬时不可读：回退正常轮询
                    continue
                task2, items, sig2 = _read_task(items, img_np, task2)
                if not sig2:
                    changed_once = False  # 链接行未检出：不作变化信号，回正常轮询
                    continue
                text_changed = not _signatures_similar(sig2, sig, ratio=signature_ratio)
                key = _key_of(items, img_np)
                # baseline_key 为 None（阶段外基线）时不得参与比较：None 是
                # 「不归我管」信号而非可比较值，与阶段内值（"0"/"1"）比较
                # 会把阶段刚出现误判为任务推进（实测「None」→「0」误确认，
                # 2026-10-26）
                key_changed = key is not None and baseline_key is not None \
                    and not first_poll and key != baseline_key
                if ignore_empty_key and (not key or not baseline_key):
                    key_changed = False  # 空键为过渡帧，不作信号
                if changed_kind == "text":
                    if text_changed and _signatures_similar(sig2, changed_sig,
                                                           ratio=signature_ratio):
                        # 跳出前复核对话框：确认轮询只 OCR 追踪面板（快速
                        # 路径），而确认窗口期可能弹出对话（如五环到达 NPC
                        # 的开场白，实测 2026-10-13）——补 OCR 对话框区域
                        # 交给 extras 处理，命中则回退正常轮询，避免对着
                        # 打开中的对话框点任务绿字
                        if _confirm_guard_dialog(win, img, extra_dialog_handler,
                            tpl_gate=dialog_tpl_gate,
                            extra_gate=dialog_extra_gate):
                            changed_once = False
                            continue
                        log(f"[{prefix}] 变化确认: 任务签名「{sig}」→「{sig2}」", "INFO")
                        progressed = True
                        battle_fail_streak = 0
                        battle_fail_pending = False
                        last_items = (items, img_np)
                        break
                    changed_once = False
                    continue
                if key_changed and key == changed_key:
                    if _confirm_guard_dialog(win, img, extra_dialog_handler,
                        tpl_gate=dialog_tpl_gate,
                        extra_gate=dialog_extra_gate):
                        changed_once = False
                        continue
                    log(f"[{prefix}] 变化确认: 进度键「{baseline_key}」→「{key}」", "INFO")
                    progressed = True
                    battle_fail_streak = 0
                    battle_fail_pending = False
                    last_items = (items, img_np)
                    break
                changed_once = False  # 变化未持续（OCR 抖动），回退正常轮询
                continue
            # 战斗结束转换帧：不再在此提前做任务消失确认——直接落到下方
            # 正常轮询。多杀任务（抓鬼 7 杀等）战后任务仍在追踪，同一帧
            # 即可检出签名变化，省掉一次消失确认 OCR + 0.5s 空转
            # （2026-12-26 抓鬼战斗结束→点击追踪 5s 优化）；任务消失仍由
            # 下方 task2 is None 分支走快速消失确认（首轮证据复用本帧
            # 面板 OCR、战后快路径标志同原逻辑）。战斗帧已由循环头部
            # 拦截，走到此处即「战斗线程确认结束后的首个非战斗帧」。
            just_ended = False  # 本帧是否战斗结束后的首个非战斗帧
            if was_battle:
                was_battle = False
                last_poll_items = None
                last_poll_img = None
                changed_once = False  # 战前残留的变化确认状态作废
                just_ended = True
                # 战斗结束回调（默认 None 零开销）：须先于任务消失确认
                # ——死亡落轮回司时追踪面板可能被游戏收起，直接走消失
                # 确认会误判本轮完成为胜利（2026-11-11 修罗日志实测）
                if battle_end_handler is not None:
                    try:
                        if battle_end_handler(win, img):
                            return False, "战斗结束判定为战斗失败"
                    except Exception as e:
                        log(f"[{prefix}] battle_end_handler 异常: {e}", "WARN")
            # 帧全等复用：与上一轮询帧完全相同时复用其 OCR 结果（RapidOCR
            # 同输入输出确定，逐字等价；静止帧省一次双区域 OCR ~1.2s）。
            # 行走中整帧全等比必不命中（世界像素持续变化），用位置文字区
            # 像素差分（MoveWatch，~0.1ms）判行走，行走时不付整帧比较；
            # 面板差分门照常拦 OCR（面板核心静止，实测行走 11/11 命中）。
            # 本帧只做一次 np.asarray，后续 OCR/差分门/粘贴共用（2026-12-03）
            img_np_poll = np.asarray(img)
            walking = walk_watch.walking(img=img_np_poll)
            if walk_track_skip and walking is True and not walk_skip_logged:
                walk_skip_logged = True
                log(f"[{prefix}] 行走中：追踪面板 OCR 降频"
                    f"（站定立即恢复，安全帧"
                    f" {task_tracker.TRACK_GATE_MAX_SKIP:.0f}s）", "INFO")
            if last_poll_items is not None and not walking \
                    and _frames_equal(img_np_poll, last_poll_img):
                items, img_np = last_poll_items
                first_track_items = None
            else:
                # 面板差分门（见 task_tracker.TrackGate）：移动场景整帧
                # 比对不适用（上一步行走判定已跳过），面板核心静止即复用
                # 面板 OCR 结论；对话框区域逐轮 OCR（对话随时可能出现，
                # 移动世界像素持续变化、差分门不适用）
                now_poll = time.time()
                force_refresh = now_poll < post_battle_burst_until
                if not force_refresh and post_battle_burst_until:
                    post_battle_burst_until = 0.0
                track_items = track_gate.ocr(
                    img_np_poll, skip_when_absent=not panel_absent_gone,
                    walking=walking, force=force_refresh)
                first_track_items = (track_items
                                     if getattr(track_gate, "region", None)
                                     is not None else None)
                if dialog_tpl_gate and dialog_ocr_skip(img, win) \
                        and not (dialog_extra_gate is not None
                                 and dialog_extra_gate(img)):
                    # 高性能+模板未命中：跳过对话区 OCR（无对话框空烧
                    # 实测 470~930ms/轮询；模板匹配仅 ~9ms）。对话框
                    # 出现时模板必命中，开打/选项处理不受影响
                    dialog_items = []
                    img_np = np.zeros_like(img_np_poll)
                    dialog_tpl_missed = True
                else:
                    dialog_items, img_np = game_map.ocr_region(
                        img_np_poll, task_tracker.DIALOG_REGION)
                    dialog_tpl_missed = False
                track_gate.paste_track(img_np_poll, img_np)
                # 对话框盲帧框内放大补识（2026-12-22 客栈灵兔封印教训）：
                # 对话框模板在场但区域 OCR 框内 0 行可读（只读到框外角色名
                # 浮字等）时，对 DIALOG_BOX_REGION 做 2x 放大补识并入 items
                # ——问题行/选项行可被后续 extras/内置对话链正常匹配，不再
                # 被当无选项剧情对话点屏幕中间。仅盲帧付一次（模板门未
                # 判过的路径才需再匹配模板 ~9ms）。
                if not dialog_tpl_missed and not dialog_box_has_text(dialog_items) \
                        and dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
                    zitems = dialog_box_zoom_items(img_np_poll)
                    if zitems:
                        dialog_items = sorted(dialog_items + zitems,
                                              key=lambda x: x[1][1])
                # 每轮询合并出新列表：extras 链共享帧缓存以 id(items) 作
                # 「本轮询」键（wubei 显形镜/kezhan/mingwang/sanbaihuan 等，
                # 见性能规则 1）——TrackGate 复用窗口内 track_items 是
                # 同一对象，若直接透传会让缓存跨轮询误判为同一次轮询、
                # 复用陈旧帧与位置（2026-12-18 显形镜行走中被判站定反复
                # 点寻路链接/半路用镜教训）。仅帧全等复用的 last_poll_items
                # 分支沿用旧对象（像素全等，缓存复用正确）。2x 兜底缓存
                # 已按任务块像素复用，不依赖 items 对象身份。
                items = sorted(track_items + dialog_items, key=lambda x: x[1][1])
                last_poll_items = (items, img_np)
                last_poll_img = img_np_poll
            # 顶号检测：直接复用本帧对话区 OCR 结果（零额外截图/OCR），
            # 命中即中止任务——顶号后客户端已不可操作，继续跟踪只会空耗
            # 到 300s 超时并在登录界面反复失败（2026-11-22 用户方案 A）
            if abort_if_kicked(items, where=f"[{prefix}]" if prefix else ""):
                app_utils.raise_if_aborted()
            # 附加对话框处理优先（战斗中的任务对话已由循环头部战斗帧
            # 分支限频处理，此处处理非战斗帧的对话）
            extras_handled = False
            if extra_dialog_handler is not None:
                extras_handled = extra_dialog_handler(win, items, img_np)
            if extras_handled:
                # extras 已处理（关闭对话框/点选项/点链接）：本帧是处理
                # 前的陈旧帧，签名变化与对话框判定均不可信，推迟到下一
                # 轮询（实测 2026-10-13 五环：开场白对话与面板变化同帧，
                # 若继续用陈旧帧跳出点击任务绿字会误点打开中的对话框）
                if stall_watch is not None:
                    stall_watch.reset()  # 本帧有处理动作：静止计时重新开始
                changed_once = False
                continue
            # 任务专属小游戏/附加等待处理（由调用方注入，见 wait_handler
            # 说明）：命中即视为本帧已处理，下一轮询继续
            if wait_handler is not None \
                    and wait_handler(win, items, img_np, img):
                if stall_watch is not None:
                    stall_watch.reset()  # 小游戏处理中：静止属正常
                continue
            task2 = task_tracker.find_task(
                task_tracker.group_tasks(items,
                                         task_tracker.panel_row_xmax(img_np)),
                title)
            if task2 is None:
                if _absent_tolerated(img):
                    # 剧情过渡：面板缺席不是完成证据——照常走对话框处理链
                    # （剧情点屏推进/已知选项/首选项兜底），等面板回归
                    _stall_reset()  # 面板缺席：静止属正常，不补点
                    _dialogs(items, img_np, img)
                    changed_once = False
                    continue
                if _confirm_task_gone(win, title, fallback_keywords,
                    first_img=img, polls=_gone_polls(),
                    low_contrast_recheck=not just_ended,
                    check_occluders=not just_ended,
                    first_items=first_track_items):
                    if _task_gone_dialog_guard(win, extra_dialog_handler,
                        tpl_gate=dialog_tpl_gate,
                        extra_gate=dialog_extra_gate):
                        _stall_reset()
                        changed_once = False
                        continue
                    if not task_seen:
                        return False, f"任务从未出现在追踪面板（跟踪 {rounds} 次点击，领取可能失败）"
                    return True, f"任务已从任务追踪中消失（本轮跟踪 {rounds} 次点击）"
                _stall_reset()  # 面板瞬时漏读：暂停站定计时
                changed_once = False  # 瞬时漏读：任务仍在，继续等待
                continue
            task_seen = True
            task2, items, sig2 = _read_task(items, img_np, task2)
            if not sig2:
                changed_once = False  # 链接行未检出：不作变化信号（过渡帧）
                # 对话处理不随签名一起停摆：面板 OCR 持续不可读时
                # （半透明面板压在明亮背景上，2026-12-04 300环千古一题
                # 实机：两行绿字被检测框合并误读、签名恒空），旧实现
                # 在此直接 continue，连内置对话链也跳过——NPC 开场白
                # 点屏推进永不触发，人物站定 15s+ 不动直到跟踪超时。
                # extras 已在前面处理过本帧（返回 True 时不会走到这里）。
                # 看门狗同链补跑：签名不可读时分不清「任务已推进/寻路
                # 已断」，人物站定且无对话时按同一规则补点链接。
                dlg_handled = _dialogs(items, img_np, img)
                give_up = _stall_guard(img, dlg_handled, sig, items, img_np)
                if give_up:
                    round_timer.finish()
                    return False, give_up
                continue
            text_changed = not _signatures_similar(sig2, sig, ratio=signature_ratio)
            key = None
            key_changed = False
            if progress_key is not None:
                # 进度键：点击后首轮建立基线，之后与基线比较（文字不变
                # 仅颜色变化的任务推进，如封印完成绿字变红）
                key = _key_of(items, img_np)
                if first_poll:
                    baseline_key = key
                    first_poll = False
                else:
                    # 同确认轮询：None（阶段外/识别未决）不作为可比较键值，
                    # 防「None→0」与「0→None」误判推进（2026-10-26 实测）
                    key_changed = key is not None and baseline_key is not None \
                        and key != baseline_key
                    if ignore_empty_key and (not key or not baseline_key):
                        key_changed = False  # 空键为过渡帧，不作信号
            if text_changed or key_changed:
                # 连续两次轮询确认同一信号确实变化（单次可能是 OCR 抖动，
                # 避免任务无变化时重复点击任务绿字）
                if changed_once:
                    progressed = True
                    battle_fail_streak = 0
                    battle_fail_pending = False
                    last_items = (items, img_np)
                    break
                changed_once = True
                # 进度键为精确匹配，双信号同时变化时优先信任
                changed_kind = "key" if key_changed else "text"
                changed_sig = sig2
                changed_key = key
                continue
            changed_once = False
            # 对话框处理：特定对话框指定绿字 → 点屏幕中间跳过 → 已知绿字选项
            # 文案匹配为模糊匹配（逐行与全文拼接，抗 OCR 个别字误读与换行拆分）。
            # extras 已处理过本帧（如点过开打选项/追踪链接）时跳过——
            # 防止回调点击后的陈旧帧继续命中内置表造成同帧双点（审计契约问题 1）
            if extras_handled:
                continue
            dlg_handled = _dialogs(items, img_np, img)
            # 战斗结束补点恢复（battle_resume_reclick，见常量说明）：战斗
            # 打断点击链接发起的自动寻路后，签名不变而人物站定即判寻路
            # 已断——宽限期（等胜利推进的面板更新）后补点任务链接恢复
            # 寻路（重新进入战斗）。本帧有对话动作（如战败「你输了」已由
            # 内置链点链接/推进对话）时只重置站定计时，不做补点
            if reclick_watch is not None:
                if dlg_handled:
                    reclick_watch.reset()
                elif battle_reclick_at is not None:
                    still_r = reclick_watch.seconds(img, win)
                    if battle_reclicks < BATTLE_RECLICK_MAX \
                            and time.time() - battle_reclick_at \
                            >= BATTLE_RECLICK_GRACE \
                            and still_r >= BATTLE_RECLICK_STILL:
                        # 战斗结束 + 对话收尾后任务仍未推进 = 本场战斗未胜
                        # （五环：失败任务追踪与战斗前一致；不依赖战败台词）
                        fail_handled = False
                        if battle_reclicks == 0 and battle_fail_pending:
                            battle_fail_pending = False
                            battle_fail_streak += 1
                            log(f"[{prefix}] 战斗结束任务未推进"
                                f"（连续第 {battle_fail_streak} 次战斗失败）",
                                "SYS")
                            if battle_fail_handler is not None \
                                    and battle_fail_streak >= battle_fail_limit:
                                log(f"[{prefix}] 连续 {battle_fail_streak} 次"
                                    f"战斗失败，执行战败处理", "WARN")
                                try:
                                    _t0 = time.time()
                                    battle_fail_handler(win)
                                    deadline += time.time() - _t0
                                except Exception as e:
                                    log(f"[{prefix}] 战败处理异常: {e}", "WARN")
                                fail_handled = True
                                battle_fail_streak = 0
                                stall_reclicks = 0
                                battle_reclick_at = time.time()
                                reclick_watch.reset()
                        battle_reclick_at = time.time()
                        battle_reclicks += 1
                        ok_r, info_r = task_tracker.track_task(
                            win, title, green_order=green_order,
                            green_picker=green_picker,
                            fallback_keywords=fallback_keywords,
                            # 战败处理（巫医）跑完后旧帧已过期（换图/对话框），
                            # 重新截帧 OCR 再点任务链接
                            pre_items=None if fail_handled else (items, img_np),
                            require_coord=require_coord)
                        reclick_watch.reset()
                        if ok_r:
                            app_utils.mark_track_walk()
                            log(f"[{prefix}] 战斗结束后任务未变化"
                                f"（站定 {still_r:.0f}s），已补点任务链接恢复寻路"
                                f"（第 {battle_reclicks}/{BATTLE_RECLICK_MAX} 次）",
                                "SYS")
                        else:
                            log(f"[{prefix}] 战斗结束后任务未变化"
                                f"（站定 {still_r:.0f}s），补点任务链接失败: "
                                f"{info_r}（第 {battle_reclicks}/"
                                f"{BATTLE_RECLICK_MAX} 次）", "WARN")
                        if stall_watch is not None:
                            stall_watch.reset()
                        continue
            # 寻路停滞看门狗（见 STALL_RECHECK_*）：位置区逐轮像素比对
            # （~0.1ms）；静止 ≥STALL_DIALOG_CHECK_SECONDS 才查对话框模板
            # （~9ms/次，只在疑似停滞时付），对话框在场按「站定正常」重新
            # 计时；无对话框且静止 ≥STALL_RECHECK_SECONDS 补点一次任务
            # 追踪链接恢复寻路（2026-11-13 徐卿卿腿空等 300s 实测）。
            # 空签名帧同链补跑（见上方分支），不因面板文字不可读而失去兜底。
            give_up = _stall_guard(img, dlg_handled, sig, items, img_np)
            if give_up:
                round_timer.finish()
                return False, give_up
        else:
            return False, f"第 {rounds} 轮跟踪后任务信息无变化（超时）"
    return False, f"跟踪任务超时（{timeout}s）"
