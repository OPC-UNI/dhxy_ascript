"""名望·传音石（魔王重聚引导委托 minigames/mowangchongju）。"""
from ...device import items as item_catalog
from ...minigames import mowangchongju as _mowang_minigame
from .common import _seal_frame, _use_task_item

# ---- 传音石（魔王重聚）：任务储物格道具 ----
# 使用传音石后的寻人引导（读中央提示 → 跨图/按方向收敛 → 近身触发
# 「魔王护卫」战斗）全部在 minigames/mowangchongju.py，本模块只提供
# 道具使用能力与战后交付对话配置。实机流程与标定见该小游戏模块。
CHUANYIN_ITEM_ICON = item_catalog.icon("chuanyinshi")  # 传音石（用户素材，47×47）
CHUANYIN_ITEM_LABEL = "传音石"
CHUANYIN_ITEM_THRESHOLD = 0.8            # 物品图标匹配阈值（静态图标）
CHUANYIN_ITEM_FIND_TIMEOUT = 10.0        # 任务储物格中查找传音石的时限（秒）


def _use_chuanyinshi(win):
    """传音石：任务储物格右键使用传音石（见 _use_task_item）。"""
    return _use_task_item(win, CHUANYIN_ITEM_ICON, CHUANYIN_ITEM_LABEL,
                          CHUANYIN_ITEM_THRESHOLD,
                          CHUANYIN_ITEM_FIND_TIMEOUT)


def _handle_chuanyinshi(win, items, img_np):
    """传音石引导（魔王重聚）：委托 minigames/mowangchongju.handle。

    任务侧只注入共享帧（_seal_frame，复用同轮询截帧）与道具使用实现
    （_use_chuanyinshi，任务储物格右键使用 + 对话框门/背包锁）。战后
    交付阶段（「请将传音石交给魔王三大王」）不命中引导触发词，由
    follow 引擎绿字点击 + 本模块 DIALOG_OPTION_MAP 处理。
    """
    return _mowang_minigame.handle(win, items, img_np,
                                   frame_fn=_seal_frame,
                                   use_item=_use_chuanyinshi,
                                   prefix="[名望] ")
