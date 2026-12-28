"""名望·正邪可判（鬼族）「追踪符」寻人引导入口。

流程（2026-12-28 实机标定，影长叹/阴三川两实例对话文案一致）：
- 领取后追踪「<NPC>正在请求少侠的帮助，请少侠速速前去。」→ follow 引擎
  点追踪绿字自动寻路到 NPC（长寿村外等地图）；NPC 开场对话「竟然有人
  偷袭我，明明不该有人知道我来了这里。」（三选项）选「谛听大人派我来
  帮您。」（DIALOG_OPTION_MAP）→ 无选项台词「咳咳，虽然我是被偷袭，
  但我亦在那偷袭之人身上留下了记号…」点屏推进（DIALOG_SKIP_TEXTS）。
- 追踪「使用追踪符找到偷袭者的位置，并在他附近使用追踪符。」→ 任务
  储物格右键使用追踪符（物品目录 key=zhuizongfu，模板
  mingwang_zhuizongfu.png，用户 2026-12-28 提供）→ 中央提示框：
  - 不在目标地图：「追踪符有所感应，偷袭者应该不在附近，而在<地图>
    地图。」→ 经世界地图前往（open_mini_map_by_name + 详情图落点）；
  - 目标地图内方向+距离四档逐级收敛（实机「追踪符微微颤抖，偷袭者
    应该在西北很远的地方。」→「追踪符振动的越发激烈，偷袭者应该就在
    西北方向不远处。」）→ 小地图按方向步长移动；
  - 近身后再用追踪符：追踪变为「恭喜少侠成功找到偷袭者，击败他，
    获知他为何能知道判官的位置。点击NPC将进入战斗，请少侠小心。」
    （追踪符不再在任务储物格中，已收走）。
- 追踪「恭喜…找到偷袭者…」中「偷袭者」为绿字链接：follow 引擎点绿字
  自动寻路到 NPC → 进入战斗（诡秘修罗/莫州修罗/修罗侍从；战斗由
  follow_task/battle 线程托管）→ 战斗胜利弹出「炼妖炉中的幽冥鬼手
  吸取了…」「还不速速招来，你们是怎么知道前辈的行踪的」等剧情台词
  → 任务完成（今日已完成 +1，卡槽换新任务）。

引导引擎（提示解析/跨图/方向步长/行走状态）复用 mowangchongju 的
`handle(profiles=...)`（ZX_PROFILE 注入：提示关键字「追踪」/道具
「追踪符」/目标称呼「偷袭者」）。本模块只保留触发词/道具使用/profile。
import 期零副作用；不 import tasks/*。
"""
from ..device import items as item_catalog
from .mingwang_common import _use_task_item

# 追踪触发词：引导阶段文案「使用追踪符找到偷袭者的位置，并在他附近
# 使用追踪符。」——引导结束后追踪变成「恭喜少侠成功找到偷袭者…」，
# 不再命中（不带「使用追踪符」），由 follow 引擎绿字点击推进。
ZX_TASK_KEYWORDS = ("使用追踪符", "找到偷袭者")
# 追踪符（任务储物格道具，2026-12-28 实机采集；模板用户提供）
ZX_ITEM_ICON = item_catalog.icon("zhuizongfu")
ZX_ITEM_LABEL = "追踪符"
ZX_ITEM_THRESHOLD = 0.8
ZX_ITEM_FIND_TIMEOUT = 10.0


def use_zhuizongfu(win):
    """任务储物格右键使用追踪符（对话框门 + 背包锁，见 _use_task_item）。"""
    return _use_task_item(win, ZX_ITEM_ICON, ZX_ITEM_LABEL,
                          ZX_ITEM_THRESHOLD, ZX_ITEM_FIND_TIMEOUT)


def _trigger(sig):
    """追踪面板文案是否触发追踪符引导（使用追踪符找到偷袭者...）。"""
    return any(kw in sig for kw in ZX_TASK_KEYWORDS)


# 寻人引导引擎 profile（mowangchongju.handle(profiles=...) 使用）
ZX_PROFILE = {
    "keywords": ZX_TASK_KEYWORDS, "use_item": use_zhuizongfu,
    "hint_keyword": "追踪", "item_name": "追踪符", "target_name": "偷袭者",
}
