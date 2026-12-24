"""背包相关操作：打开背包、物品检测与点击。"""
import time

import cv2
import numpy as np
from ascript.windows.hardware.keyboard import Keyboard
from ascript.windows.system import R
from ascript.windows.screen.find_images import FindImages
from ..core.app_utils import log, human_click
from ..core import app_utils  # 高性能模式共享设施（high_perf 开关等）
from . import map as game_map  # 找图能力复用（TRAY_BTN_REGION 按钮条带等）
from . import items as item_catalog  # 物品目录（统一物品模板/名称/储物位置）

# 背包按钮模板（res/img/bag.png，34x34，实测匹配度 0.999）
BAG_ICON = "bag.png"
# 背包面板标志模板（res/img/bag_box.png，34x170，实测匹配度 1.0）。
# 背包面板可拖动：模板必须只含面板自身稳定内容（左缘边框+内部上段），
# 不得混入屏幕背景——旧版 34x265 下段含面板外背景，面板从屏幕左缘
# 拖到中部后匹配分 0.946→0.698，is_bag_open 误判导致开包流程失败。
# 新模板已交叉验证：左缘/中部两位置 + 储物格开/关两状态均 ≥0.9。
BAG_BOX_ICON = "bag_box.png"
# 给与面板标志模板（res/img/give_title.png，32x114 横幅「给与」静态标题区）。
# 给与面板复用与背包完全相同的储物格列（壹貳叁肆，35px 间距），切格
# 前台复检必须同时认它——给与面板不是背包（2026-11-26 用户截图实测：
# bag_box 仅 0.382、box_task 0.705/0.707 均不命中，give_title 1.000）。
GIVE_TITLE_ICON = "give_title.png"
# 摄妖香物品图标模板（res/img/sheyaoxiang.png，49x48，实测匹配度 1.0）
SHEYAOXIANG_ICON = item_catalog.icon("sheyaoxiang")
# 摄妖香匹配阈值：0.8 实测漏检（真实图标渲染分数 0.79 起步，见
# 2026-10-11 10:27 日志），按用户要求降到 0.69（模板带数量角标，
# 数字变化让分数偏低；其他物品保持各自默认阈值——给与/购买物品误
# 匹配代价高）。阈值统一登记在物品目录（items.ItemDef.threshold），
# 此处取目录值，避免两处维护同一个校准数字。
SHEYAOXIANG_THRESHOLD = item_catalog.item("sheyaoxiang").threshold
# 背包储物格切换按钮模板（res/img/box_one_close.png，26x27）
BOX_ONE_CLOSE_ICON = "box_one_close.png"
# 储物格切换的纵向偏移：以 box_one_close 为基准向下 35px 递增。
# 最多 5 个储物格（壹～伍，与给与面板同一列）；部分角色只解锁 4 个——
# 此时第 5 个位置（+140）是任务储物格按钮，不是伍格（box_task 模板在
# 该位置 1.00 命中，2026-11-30 实机标定）。切格前用 storage_slot_offsets
# 按任务格按钮位置判定实际格数，绝不把任务格按钮当伍格盲点点击。
# 4 格偏移的旧行为会漏掉伍格（2026-11-30：属性13炼妖石/五倍武帝袍
# 都可能在伍格）。
SLOT_OFFSETS = [0, 35, 70, 105, 140]
# 任务储物格按钮相对 box_one_close 的纵向搜索带（4 格角色在 +140，
# 5 格角色在 +175；条带同时覆盖两者，按命中位置区分格数）
TASK_BOX_SLOT_BAND = (100, 210)
TASK_BOX_SLOT_SPLIT = 150     # 任务格按钮命中位置 > 此偏移 → 5 个储物格
# ---- 背包 6×4 物品格几何（2026-11-29 长相思实机标定，bag-item-register
# skill 同一标定）----
# 物品格中心相对 bag_box 面板标志中心换算（面板可拖动，内部布局固定）：
# 6 列 × 4 行、51px 格距；模板按用户要求裁 48x48 保留数量/属性角标。
BAG_GRID_DX = (55, 105, 156, 207, 258, 309)   # 6 列物品格中心
BAG_GRID_DY = (174, 225, 276, 327)            # 4 行物品格中心
# 空格判定：格子底色与双选一面板同款 (32,28,0)；只把确定是底色的格子
# 判空，底色不一致（换皮/遮挡）时不会误跳（方向安全）。
BAG_CELL_BG = (32, 28, 0)
BAG_CELL_HALF = 16
BAG_CELL_BG_DEV = 25
BAG_CELL_OCCUPIED_RATIO = 0.03
# 悬停读提示框后把光标停到面板外（清提示框）。give_flow.park_cursor
# 复用同一点（背包/给与面板搜索区右缘外）。
SCAN_PARK_POINT = (1050, 620)
TOOLTIP_HIDE_WAIT = 0.25

# ---- 任务储物格（任务道具专用格，与普通储物格切换不同）----
# 各任务模块共用：打开背包 → 打开任务储物格 → 在格内找任务道具。
# 修罗回城符、五倍回城符、名望唤风符均在此格（用户 2026-11-10 确认）。
BOX_TASK_ICON = "box_task.png"                    # 任务储物格按钮（未选中态，点击打开）
BOX_TASK_SELECTED_ICON = "box_task_selected.png"  # 已打开（选中态，无需再点击）
TASK_BOX_THRESHOLD = 0.8         # 按钮双模板判定阈值
TASK_BOX_TIMEOUT = 10            # 等待任务储物格打开的超时（秒）
TASK_BOX_POLL_INTERVAL = 0.5     # 轮询间隔（打开动画约 0.4s）
# 按钮相对 bag_box 面板标志中心的偏移与搜索条带（面板可拖动但内部
# 布局固定，修罗两位置实测 +349/+305、+353/+305，取均值；条带留 55px）
TASK_BOX_OFFSET = (351, 305)
TASK_BOX_BAND_MARGIN = 55


class _RegionMatch:
    """区域匹配结果的轻量包装（字段与 MatchResult 对齐：x/y/center/
    rect/confidence；调用方只用到 x/y/confidence）。"""

    def __init__(self, x, y, rect, confidence):
        self.x, self.y = x, y
        self.center = (x, y)
        self.rect = rect
        self.confidence = confidence


def _match_template(win, icon, threshold=0.8, region=None):
    """截一帧（不激活窗口）并在帧上匹配模板，返回首个匹配结果或 None。

    FindImages 的 im_source=Window 路径内部调用 win.capture() 且默认
    force_activate=True——每次匹配都先激活游戏窗口抢前台焦点（激活是
    耗时操作，且会干扰用户当前正在使用的窗口）。统一改为先截帧再在
    帧上匹配，与性能规则「轮询截图一律 force_activate=False」一致。
    region=(l,t,r,b)：限定搜索条带（裁剪后匹配、坐标仍为全图坐标），
    条带内未命中返回 None 不做全帧兜底——固定位置按钮（背包等）用
    map.TRAY_BTN_REGION（2026-11-07 用户标定右下角托盘区）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return None
    if region is None:
        results = FindImages.find_all_template(R.img(icon), im_source=img,
                                               threshold=threshold)
        return results[0] if results else None
    l, t, r, b = region
    l, t = max(0, int(l)), max(0, int(t))
    r, b = min(img.size[0], int(r)), min(img.size[1], int(b))
    crop = img.crop((l, t, r, b))
    results = FindImages.find_all_template(R.img(icon), im_source=crop,
                                           threshold=threshold)
    if not results:
        return None
    res = results[0]
    return _RegionMatch(res.x + l, res.y + t,
                        [res.rect[0] + l, res.rect[1] + t,
                         res.rect[2] + l, res.rect[3] + t],
                        res.confidence)


def _match_all_template(win, icon, threshold=0.8):
    """截一帧（不激活窗口）并匹配模板的全部结果，返回列表（同 _match_template 约束）。

    整格截图模板（items.icon_match_crop 返回裁剪区，full_cell 条目如
    炼妖石/自动录入物品）改用 cv2 按中心图标区匹配：FindImages 没有
    模板裁剪能力，48x48 整格图整图匹配在背包格上 <0.6（2026-12-05
    实机实测，裁中心区 1.000）。返回对象字段与 FindImages 结果对齐
    （x/y/center/rect/confidence，调用方只用 x/y/confidence）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return []
    crop = item_catalog.icon_match_crop(icon)
    if crop is None:
        return FindImages.find_all_template(R.img(icon), im_source=img,
                                            threshold=threshold)
    w = int(crop[2]) - int(crop[0])
    h = int(crop[3]) - int(crop[1])
    out = []
    for score, x, y in game_map.match_frame_all(
            game_map.bgr_frame(img), icon, threshold=threshold, crop=crop):
        x, y = int(x), int(y)  # cv2 返回 numpy.int64，点击链路要原生 int
        out.append(_RegionMatch(x, y, (x - w // 2, y - h // 2,
                                      x + w // 2, y + h // 2), float(score)))
    return out


def find_and_click_bag(win):
    """在游戏窗口中找到背包按钮并点击打开。

    返回 (是否成功, 描述)。
    """
    r = _match_template(win, BAG_ICON, region=game_map.TRAY_BTN_REGION)
    if r is None:
        return False, "未找到背包按钮"
    human_click(win, r.x, r.y)
    return True, f"匹配度 {r.confidence:.2f}"


def _find_bag_box(win):
    """查找背包面板标志（bag_box），返回首个匹配结果或 None。"""
    return _match_template(win, BAG_BOX_ICON)


def find_bag_box(win):
    """查找背包面板标志（bag_box）的中心坐标，未找到返回 None。

    供调用方以面板标志为锚点定位面板内元素（面板可拖动，内部元素
    相对偏移恒定，见修罗回程的搜索条带）。
    """
    r = _find_bag_box(win)
    return (r.x, r.y) if r else None


def bag_open_on_frame(img_bgr):
    """BGR 帧上判定背包面板是否在场（bag_box 优先，遮挡时储物格按钮兜底）。

    2026-11-17 名望五庄封印实机：任务追踪窗口会盖住 bag_box（「物品栏」
    竖标签在面板左缘），追踪面板刷新到前台后备标签被遮挡——is_bag_open
    误报「背包未打开」而面板明显还开着，close_bag 不关闭、下一次
    open_task_box 又按 Alt+E 把已开面板关掉，来回空转。任务储物格选择
    按钮（box_task/box_task_selected）位于面板右侧储物格列，远离左缘
    不被追踪面板遮挡，作为补充在场锚点（同帧双模板比分数、任一达标
    即在场；两模板是同一按钮的未选中/选中态，与 open_task_box 规则
    一致）。bag_box 命中即返回，常规路径零额外成本；仅遮挡时多跑两张
    小模板。实测（live 帧）：开包 selected=0.969、关闭世界帧 0.542/0.651、
    另一世界帧 0.477/0.577，阈值 0.8 分离良好。
    """
    if game_map.match_frame_np(img_bgr, BAG_BOX_ICON, threshold=0.8,
                               fallback=False) is not None:
        return True
    scores = game_map.best_match_multi_np(img_bgr, (BOX_TASK_SELECTED_ICON,
                                                    BOX_TASK_ICON))
    return max(s for s, _ in scores.values()) >= TASK_BOX_THRESHOLD


# 开/关背包的轮询参数：点击后轮询面板标志出现/消失（替代固定 1.5s
# 等待——面板动画约 0.4s 完成，成功路径平均省 ~1s；1.5s 为超时上限）
_BAG_TOGGLE_POLL = 0.4
_BAG_TOGGLE_TIMEOUT = 4.0   # 单次点击后的等待窗口：加宽覆盖战斗结束后
                            # 结算/掉落类弹窗的瞬态遮挡（实测 ~6s 内吞掉
                            # 点击），同时消除慢开超时后重点把刚打开的
                            # 背包关掉的自伤；正常打开 <1s 即检测到返回，
                            # 正常路径零耗时增加


def is_bag_open(win):
    """检测背包是否已打开（bag_box；被追踪面板等遮挡时储物格按钮兜底）。

    见 bag_open_on_frame：单帧同时判两个锚点，避免面板左缘标签被任务
    追踪窗口盖住时误判「未打开」（2026-11-17 名望五庄封印实机）。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False
    return bag_open_on_frame(cv2.cvtColor(np.asarray(img),
                                          cv2.COLOR_RGB2BGR))


def slot_panel_on_frame(img_bgr):
    """判定「带储物格切换列的面板」是否在场（背包面板或给与面板）。

    find_item_with_slots 切格点按前的前台复检用：储物格列（壹貳叁肆，
    35px 间距、box_one_close 同一模板两面板实测 0.99+）在背包与给与
    面板中完全一致，但给与面板不是背包——bag_box 在给与面板上仅 0.382
    不命中，只按背包判定会把在场给与面板误判成被遮挡而中止切格
    （2026-11-26 客栈给与九转还魂汤：三轮「背包面板不在前台」空转，
    物品就在后续储物格里）。给与面板以横幅标题区为锚点（同帧 1.000，
    kezhan/wuhuan 给与流程共用该模板）。背包路径 bag_box 先命中即
    返回，给与路径零额外成本仅当背包未命中时多跑一张小模板。
    """
    if bag_open_on_frame(img_bgr):
        return True
    return game_map.match_frame_np(img_bgr, GIVE_TITLE_ICON) is not None


def is_slot_panel_open(win):
    """截一帧（不激活窗口）判定带储物格列的面板在场（见 slot_panel_on_frame）。"""
    img = win.capture(force_activate=False)
    if img is None:
        return False
    return slot_panel_on_frame(cv2.cvtColor(np.asarray(img),
                                            cv2.COLOR_RGB2BGR))


def find_item_in_bag(win, icon_name, threshold=0.8):
    """在游戏窗口中查找指定物品图标（背包打开状态下）。

    threshold：匹配阈值（默认 0.8）。物品目录登记了专用阈值时以目录
    为准（threshold_for_icon；摄妖香/珍兽丹等模板带数量角标，数量字
    每次渲染可能不同，分数低于默认阈值，实机 0.79 起步 → 0.69）。
    返回匹配结果列表，未找到返回空列表。
    """
    catalog_threshold = item_catalog.threshold_for_icon(icon_name)
    if catalog_threshold > 0:
        threshold = catalog_threshold
    return _match_all_template(win, icon_name, threshold=threshold)


def find_box_one_close(win):
    """查找背包储物格切换按钮 box_one_close，返回首个匹配或 None。"""
    return _match_template(win, BOX_ONE_CLOSE_ICON)


def bag_grid_points(anchor):
    """bag_box 锚点中心 → 6×4 物品格中心列表（行优先）。

    背包面板可拖动，内部布局固定：格中心一律按锚点中心加固定偏移
    换算（见 BAG_GRID_DX/DY）。供全格悬停类流程（未登记物品/类名别名
    诊断）枚举格子；图标定位仍优先走物品目录模板批量匹配。
    """
    ax, ay = anchor
    return [(ax + dx, ay + dy) for dy in BAG_GRID_DY for dx in BAG_GRID_DX]


def bag_empty_cells(img, anchor):
    """帧内确定为空的物品格中心（全格悬停前快速跳过，方向安全）。

    img 为 PIL 帧。只把偏离格子底色（BAG_CELL_BG）像素占比低于
    BAG_CELL_OCCUPIED_RATIO 的格子判空；底色不一致（换皮/遮挡）时不会
    有格子被判空，调用方照常悬停，不会漏掉物品。
    """
    arr = np.asarray(img)[:, :, :3].astype(np.int16)
    h, w = arr.shape[:2]
    bg = np.array(BAG_CELL_BG, dtype=np.int16)
    out = []
    for pt in bag_grid_points(anchor):
        l, t = max(0, pt[0] - BAG_CELL_HALF), max(0, pt[1] - BAG_CELL_HALF)
        r, b = min(w, pt[0] + BAG_CELL_HALF), min(h, pt[1] + BAG_CELL_HALF)
        cell = arr[t:b, l:r]
        if cell.size == 0:
            continue
        dev = np.abs(cell - bg).sum(axis=2) > BAG_CELL_BG_DEV
        if float(dev.mean()) < BAG_CELL_OCCUPIED_RATIO:
            out.append(pt)
    return out


def park_cursor(win):
    """把光标停到面板外空白处并等提示框消失。

    悬停读提示框（find_item_with_slots 的 accept 复核等）后必须调用：
    提示框会盖住储物格切换列——box_one_close 匹配分从 0.825 掉到
    0.65（2026-11-30 实机，提示框盖住壹～肆），定位直接失败、切格
    放弃。静默模式投递消息，非静默模式移动物理鼠标；失败静默忽略
    （清提示框不是关键动作，不得阻断主流程）。
    """
    try:
        if app_utils.silent_mode_on():
            from . import silent_click
            silent_click.send_silent_move(win, *SCAN_PARK_POINT)
        else:
            rect = getattr(win, "rect", None)
            left = int(getattr(rect, "left", 0) or 0)
            top = int(getattr(rect, "top", 0) or 0)
            app_utils.human_move(left + SCAN_PARK_POINT[0],
                                 top + SCAN_PARK_POINT[1])
    except Exception:  # noqa: BLE001 —— 清提示框失败不阻断主流程
        pass
    time.sleep(TOOLTIP_HIDE_WAIT)


def storage_slot_offsets(win, base=None):
    """当前角色可用的储物格切换偏移（4 格或 5 格，见 SLOT_OFFSETS）。

    判据是任务储物格按钮的位置：5 格角色它在伍格下方（相对
    box_one_close 约 +175），4 格角色它占第 5 位（约 +140）——命中
    位置超过 TASK_BOX_SLOT_SPLIT 即 5 格。base 为 box_one_close 匹配
    结果；模板未命中/截帧失败按 4 格保守处理（旧行为，绝不把任务格
    按钮当伍格盲点点击）。调用前必须清掉悬停提示框（提示框盖住储物
    格列会让任务格模板匹配不到，退化成 4 格）。
    """
    if base is None:
        return list(SLOT_OFFSETS[:4])
    img = win.capture(force_activate=False)
    if img is None:
        return list(SLOT_OFFSETS[:4])
    bgr = game_map.bgr_frame(img)
    y0, y1 = TASK_BOX_SLOT_BAND
    region = (base.x - 45, base.y + y0, base.x + 45, base.y + y1)
    for icon in (BOX_TASK_ICON, BOX_TASK_SELECTED_ICON):
        size = game_map.template_size(icon)
        if size is None or size[0] > region[2] - region[0] \
                or size[1] > region[3] - region[1]:
            continue
        score, pt = game_map.best_match_np(bgr, icon, region=region)
        if score >= TASK_BOX_THRESHOLD:
            return (list(SLOT_OFFSETS) if pt[1] - base.y > TASK_BOX_SLOT_SPLIT
                    else list(SLOT_OFFSETS[:4]))
    return list(SLOT_OFFSETS[:4])


def open_task_box(win, prefix=""):
    """打开背包并确保任务储物格已打开。返回 (是否成功, 描述)。

    通用能力（各任务模块共用，避免任务模块互引）：打开背包 → 检查
    box_task_selected（选中态）：存在说明任务储物格已打开，无需点击；
    否则点击 box_task 打开。两模板是同一按钮的两种状态、互相弱匹配，
    双模板比分数判定（各自达标且更高者胜，防误判/误关）。每轮询只截
    一帧，双模板共用一帧；以 bag_box 为锚点限定搜索条带（面板可拖动，
    内部偏移恒定；带区全未命中才全帧兜底）。
    prefix：日志前缀（如「名望」；空则用「背包」）。
    """
    tag = f"[{prefix}] " if prefix else "[背包] "
    if not is_bag_open(win):
        ok, info = open_bag(win)
        if not ok:
            return False, f"打开背包失败: {info}"
    else:
        log(f"{tag}背包已打开，跳过开包", "INFO")
    region = None
    anchor = find_bag_box(win)
    if anchor is not None:
        bx, by = anchor
        region = (bx + TASK_BOX_OFFSET[0] - TASK_BOX_BAND_MARGIN,
                  by + TASK_BOX_OFFSET[1] - TASK_BOX_BAND_MARGIN,
                  bx + TASK_BOX_OFFSET[0] + TASK_BOX_BAND_MARGIN,
                  by + TASK_BOX_OFFSET[1] + TASK_BOX_BAND_MARGIN)
    deadline = time.time() + TASK_BOX_TIMEOUT
    clicked = False
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(TASK_BOX_POLL_INTERVAL)
            continue
        frame = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
        sel_score, _ = game_map.best_match_np(frame, BOX_TASK_SELECTED_ICON,
                                              region=region)
        task_score, task_pt = game_map.best_match_np(frame, BOX_TASK_ICON,
                                                     region=region)
        if sel_score < TASK_BOX_THRESHOLD \
                and task_score < TASK_BOX_THRESHOLD and region is not None:
            # 带区全未命中：全帧兜底（限频——仅带区未命中时触发）
            sel_score, _ = game_map.best_match_np(frame,
                                                  BOX_TASK_SELECTED_ICON)
            task_score, task_pt = game_map.best_match_np(frame,
                                                         BOX_TASK_ICON)
        if sel_score >= TASK_BOX_THRESHOLD and sel_score > task_score:
            return True, "任务储物格已在背包中打开"
        if task_score >= TASK_BOX_THRESHOLD:
            if not clicked:
                human_click(win, task_pt[0], task_pt[1])
                log(f"{tag}已点击任务储物格按钮，等待打开...", "SYS")
                clicked = True
            time.sleep(TASK_BOX_POLL_INTERVAL)
            continue
        time.sleep(TASK_BOX_POLL_INTERVAL)
    if clicked:
        return False, "已点击任务储物格按钮，但未检测到选中态（打开失败）"
    return False, "背包中未找到任务储物格按钮"


def find_item_with_slots(win, icon_name, label, threshold=0.8, accept=None):
    """在背包/给与面板中按储物格顺序查找物品，每格只扫描一次。

    面板会记住上次用过的储物格，打开时显示的不一定是第 1 格：与
    give_flow.iter_slot_candidates 同一策略，固定从第 1 格起按
    storage_slot_offsets 逐格点击后再扫描，**不单独预扫当前显示的格**
    ——旧流程「直接扫当前格 → 未命中切回第 1 格 → 再点回当前格」会把
    同一格重复悬停复核（2026-12-24 300环天书残卷预检实机：当前格读了
    三次——直接检测 + 0.5s 复检 + 切回该格重扫，8 件候选各悬停一遍
    白耗 ~25s）。定位不到储物格按钮时只扫当前显示的格子（不点击）。

    threshold：匹配阈值（默认 0.8；物品目录登记了专用阈值的模板由
    find_item_in_bag 自动采用，如摄妖香/珍兽丹 0.69）。
    accept：图标命中后的附加复核回调 (MatchResult) → bool（如悬停提示框
    卷号/属性行复核）；不通过视为未命中，继续同一格其余命中与后续储物格
    找——同类不同属性（+8/+9/+13）图标模板会互相命中（2026-11-27 实机），
    只凭图标会把属性不符的物品当成已有。平台通用的能力，None 保持原行为。
    首格未检测到任何图标时低阈值诊断并等待 0.5s 复检一次——背包刚打开
    物品图标可能尚未渲染完（实测摄妖香在储物格 4 上首检漏检）；已检测
    到图标但复核未通过不复检（复检只会把同样的悬停复核再跑一遍）。
    每次切格前等待 100ms 并复检带储物格列的面板（背包或给与面板，见
    slot_panel_on_frame）仍在前台，面板丢失立即中止、绝不盲点。
    返回 (MatchResult 或 None, 过程描述)。
    """
    def _pick(items):
        """返回首个通过附加复核的命中（accept=None 即首个命中）。"""
        for r in items or ():
            if accept is None or accept(r):
                return r
        return None

    def _recheck_render_lag():
        """无图标命中的渲染延迟兜底：低阈值诊断 + 0.5s 后复检一次。"""
        near = _match_all_template(win, icon_name, threshold=0.6)
        best_r = max(near, key=lambda r: r.confidence) if near else None
        best = best_r.confidence if best_r is not None else 0.0
        loc = f" @({best_r.x},{best_r.y})" if best_r is not None else ""
        log(f"[背包] {label}未检测到（低阈值最优匹配度 {best:.2f}{loc}），"
            f"等待 0.5s 复检", "INFO")
        time.sleep(0.5)
        return find_item_in_bag(win, icon_name, threshold=threshold)

    if accept is not None:
        # 上一次悬停留下的提示框会盖住储物格切换列/面板锚点，
        # 定位 box_one_close 前先清掉（见 park_cursor）
        park_cursor(win)
    base = find_box_one_close(win)
    if base is None:
        # 定位不到储物格按钮：只扫当前显示的格子（不点击，不盲点）
        items = find_item_in_bag(win, icon_name, threshold=threshold)
        if not items:
            items = _recheck_render_lag()
        hit = _pick(items)
        if hit is not None:
            return hit, "当前储物格检测到"
        return None, "未找到 box_one_close 储物格按钮"
    offsets = storage_slot_offsets(win, base)

    first = True
    for i, offset in enumerate(offsets):
        time.sleep(0.1)  # 每次操作前等待（识别物品的耗时不计入等待）
        # 点击前复检带储物格列的面板仍在前台（背包或给与面板）：切格
        # 期间可能有别的窗口（地图/面板）被另一线程打开并盖住面板，此
        # 时点击会落到那个窗口上——2026-11-26 实机：手动寻路开图期间
        # 空闲摄妖香线程切格，点击落到地图上把人物寻路去了 (176,7)。
        # 面板不在前台立即中止，绝不向未知窗口盲点
        if not is_slot_panel_open(win):
            return None, (f"背包/给与面板不在前台（第 {i + 1} 格前检测"
                          f"丢失，可能被地图/面板遮挡），中止储物格切换")
        y = base.y + offset
        log(f"[背包] {label}逐格查找，点击储物格 {i + 1}: ({base.x}, {y})"
            f"（box_one_close 下方 {offset}px）", "INFO")
        human_click(win, base.x, y)
        time.sleep(0.1)  # 等待储物格界面切换
        items = find_item_in_bag(win, icon_name, threshold=threshold)
        if first and not items:
            items = _recheck_render_lag()
        first = False
        hit = _pick(items)
        if hit is not None:
            return hit, f"储物格 {i + 1} 检测到"
    return None, f"切换 {len(offsets)} 个储物格后仍未检测到{label}"


def find_sheyaoxiang_with_slots(win):
    """在背包中查找摄妖香（含储物格切换搜索），返回 (MatchResult 或 None, 描述)。

    阈值 0.69：摄妖香图标实测渲染分数 0.79 起步（2026-10-11 10:27
    日志），0.8 会漏检（见 SHEYAOXIANG_THRESHOLD）。
    """
    return find_item_with_slots(win, SHEYAOXIANG_ICON, "摄妖香",
                                threshold=SHEYAOXIANG_THRESHOLD)


def _press_bag_hotkey(win):
    """高性能开包：按 Alt+E 快捷键（替代缓存坐标点击，位置漂移免疫）。

    热键经前台窗口送达（Keyboard.key_hot 即 pyautogui）：按键前校验
    游戏窗口在前台，非前台先激活再校验（同 clear_screen 路径）——
    任务执行期间游戏保持前台，正常零额外开销。返回 (是否已发送, 描述)。
    静默操作：Alt+E 走消息投递（游戏窗口无需前台，2026-11-03 实测有效）。
    """
    if app_utils.silent_mode_on():
        from . import silent_click  # 延迟导入：避免模块级循环
        info = silent_click.send_silent_hotkey(win, ("alt",), "e")
        if info is None:
            return False, "静默 Alt+E 投递失败（窗口不存在）"
        return True, "已静默投递 Alt+E 快捷键"
    try:
        import win32gui
        if win32gui.GetForegroundWindow() != win.hwnd:
            win.activate()
            time.sleep(0.3)
            if win32gui.GetForegroundWindow() != win.hwnd:
                return False, "游戏窗口未在前台，Alt+E 未发送"
        Keyboard.key_hot("alt", "e")
        return True, "已按 Alt+E 快捷键"
    except Exception as e:
        return False, f"Alt+E 发送异常: {e}"


def open_bag(win):
    """打开背包并验证打开。

    操作后轮询 bag_box 模板出现：出现=打开成功；未出现=重试（最多
    3 次、单次等待 4s——覆盖战斗结束后结算/掉落类弹窗的瞬态遮挡，
    实测 2026-10-12 弹窗 ~6s 内吞掉两次点击、地图 1s 后正常打开）。
    注意背包是开关切换：若此前已是打开状态，第一次操作会关闭，
    检测失败后重试即可恢复打开，流程自愈；等待窗口加宽也消除
    「慢开超时后重点把刚打开的背包关掉」的自伤。
    高性能：首轮按 Alt+E 快捷键开包（热键与按钮坐标漂移无关，2026-10-22
    缓存坐标点击失效后按用户要求调整），未打开回退识别点击流程。
    返回 (是否成功, 描述)。
    """
    for attempt in (1, 2, 3):
        r = None
        via_hotkey = False
        if attempt == 1 and app_utils.high_perf_on():
            sent, desc = _press_bag_hotkey(win)
            if sent:
                via_hotkey = True
                log(f"[背包][高性能] {desc}，等待背包打开...", "SYS")
            else:
                log(f"[背包][高性能] {desc}，回退识别点击", "WARN")
        if not via_hotkey:
            r = _match_template(win, BAG_ICON, region=game_map.TRAY_BTN_REGION)
            if r is None:
                return False, "未找到背包按钮"
            human_click(win, r.x, r.y)
        deadline = time.time() + _BAG_TOGGLE_TIMEOUT
        while time.time() < deadline:
            if is_bag_open(win):
                desc = "Alt+E 快捷键" if via_hotkey else f"匹配度 {r.confidence:.2f}"
                return True, f"第{attempt}次操作成功（{desc}）"
            time.sleep(_BAG_TOGGLE_POLL)
        log(f"[背包] 第{attempt}次{'按键' if via_hotkey else '点击'}后未检测到背包面板，重试一次...", "WARN")
    # 诊断：OCR 屏幕中央区域，记录遮挡物文案（弹窗类型排查用）
    try:
        from . import map as _gm
        img = win.capture(force_activate=False)
        if img is not None:
            items, _ = _gm.ocr_regions(img, ((400, 200, 980, 500),))
            txts = [t for t, _, s in items if s >= 0.55][:4]
            log(f"[背包] 开包失败诊断，屏幕中央文案: {txts or '(无)'}", "WARN")
    except Exception:
        pass
    return False, "三次尝试后仍未检测到背包面板"


def close_bag(win):
    """右键点击背包面板关闭背包（标志被遮挡时改用 Alt+E 开关）。

    识别到 bag_box 后记录坐标，关闭时移动到该位置右键点击（游戏面板
    支持右键关闭）。点击后轮询面板消失：消失=关闭成功；未消失=重试
    一次（等待窗口同 open_bag，正常关闭 <1s 即返回）。

    bag_box 被任务追踪等窗口遮挡时（2026-11-17 名望五庄封印实机：
    面板右缘储物格按钮仍在、左缘标签被盖住），右键锚点不存在——改用
    Alt+E 快捷键开关关闭（与位置/遮挡无关，open_bag 同款通道），以
    bag_open_on_frame 的双锚点判定收敛。面板确实不在场时不按热键
    （防把已关面板重新打开）。
    返回 (是否成功, 描述)。
    """
    for attempt in (1, 2):
        box = _find_bag_box(win)
        if box is not None:
            human_click(win, box.x, box.y, button="secondary")
            deadline = time.time() + _BAG_TOGGLE_TIMEOUT
            while time.time() < deadline:
                if not is_bag_open(win):
                    return True, (f"第{attempt}次右键成功关闭"
                                  f"（匹配度 {box.confidence:.2f}）")
                time.sleep(_BAG_TOGGLE_POLL)
            log(f"[背包] 第{attempt}次右键后背包仍打开，重试一次...", "WARN")
            continue
        if not is_bag_open(win):
            return True, "背包未打开"
        # 面板在场但 bag_box 被遮挡：Alt+E 开关关闭（无锚点可右键）
        sent, desc = _press_bag_hotkey(win)
        if not sent:
            return False, f"未找到背包面板且{desc}"
        log(f"[背包] 面板标志被遮挡（{desc}），改用快捷键关闭", "INFO")
        deadline = time.time() + _BAG_TOGGLE_TIMEOUT
        while time.time() < deadline:
            if not is_bag_open(win):
                return True, f"第{attempt}次 Alt+E 成功关闭（标志被遮挡）"
            time.sleep(_BAG_TOGGLE_POLL)
        log(f"[背包] 第{attempt}次 Alt+E 后背包仍打开，重试一次...", "WARN")
    return False, "两次尝试后背包仍未关闭"


def use_sheyaoxiang(win):
    """完整执行一次使用摄妖香流程（面向对象视角：背包使用摄妖香）。

    打开背包 → 查找摄妖香（未找到时切换储物格）→ 右键使用 → 关闭背包。
    注意：已右键使用但关闭背包失败时仍视为成功——重试会造成重复使用。
    整段持背包流程锁（_BAG_LOCK）：与其他背包流程互斥，防止交错
    破坏对方状态（见 app_utils._BAG_LOCK 注释的实测事故）。
    返回 (是否成功, 描述)。
    """
    with app_utils._BAG_LOCK:
        return _use_sheyaoxiang_inner(win)


def use_sheyaoxiang_if_due(win):
    """寻路期摄妖香续用入口：到期才执行完整使用流程。

    替代原任意时机的定时续用线程（每分钟查一次，撞上任务领取/
    巫医等对话弹框时弹框挡住背包交互——储物格切换点击无效，
    用户 2026-11-04 实测）：调用方在点击任务追踪成功（进入寻路期、
    无弹框、窗口空闲）后调用本函数。组号模式下调用方须在队员
    血蓝 pass 之前调用（顺序：点击寻路 → 摄妖香 → 切 Tab 血蓝）。
    战斗中跳过（下轮寻路再查）。返回 (是否执行了使用, 描述)。
    """
    from . import battle  # 函数内导入：bag→battle→team→dialog_common→bag 环
    from ..core import settings  # 开关读取（任务子进程同 KeyValue）
    if not settings.load_use_sheyaoxiang():
        return False, "开关关闭，跳过"
    if not app_utils.sheyaoxiang_due(win):
        return False, "距上次使用不足 1 小时，跳过"
    if app_utils.sheyaoxiang_skip_nonleader():  # 缺省取当前任务模式
        return False, "非队长无需使用，跳过"
    if battle.watch_in_battle() or battle.is_in_battle(win):
        return False, "战斗中跳过，下轮寻路再查"
    ok, info = use_sheyaoxiang(win)
    if ok:
        app_utils.sheyaoxiang_mark_used(win)
    return ok, info


def _in_battle_any(win):
    """战斗状态判定（摄妖香使用流程内）：watch 确认状态免费，覆盖
    战斗 UI 被背包面板遮挡致单帧模板漏检；单帧模板检查覆盖刚开局、
    watch 确认窗口尚未翻转的间隙（实测 2026-10-19 第 15 场战斗内
    整段流程执行完——战斗中右键摄妖香不生效，却按成功标记重启
    1 小时计时，形成空挡遇敌）。"""
    from . import battle  # 函数内导入：bag→battle→team→dialog_common→bag 环
    return battle.watch_in_battle() or battle.is_in_battle(win)


def _use_sheyaoxiang_inner(win):
    # 0. 使用前战斗检查：调用方入口检查与本检查之间可能进入战斗
    #    （战斗开场动画期单帧判定会漏）
    if _in_battle_any(win):
        return False, "战斗中跳过（使用前检查），下轮询重试"
    # 1. 打开背包
    ok, info = open_bag(win)
    if not ok:
        return False, f"打开背包失败: {info}"
    log(f"[背包] 已打开（{info}）", "SYS")
    # 1.5 开包后战斗检查：开包期间可能进入战斗（战斗 UI 的物品按钮
    #     同样能开背包，实测开包成功于战斗进行中）；关包放弃，下轮询重试
    if _in_battle_any(win):
        ok2, info2 = close_bag(win)
        if not ok2:
            log(f"[背包] 战斗中跳过，关闭背包失败: {info2}", "WARN")
        return False, "战斗中跳过（背包打开后检测到战斗），下轮询重试"

    # 2. 查找摄妖香（含储物格切换搜索）
    item, desc = find_sheyaoxiang_with_slots(win)
    if item is None:
        log(f"[摄妖香] {desc}", "WARN")
        ok2, info2 = close_bag(win)  # 未找到也关闭背包，保持界面干净
        if not ok2:
            log(f"[背包] {info2}", "WARN")
        return False, desc
    # 2.5 使用前最后检查：查找可能耗时数秒（储物格切换搜索），期间
    #     可能进入战斗；右键前再确认一次，防战斗中误用
    if _in_battle_any(win):
        ok2, info2 = close_bag(win)
        if not ok2:
            log(f"[背包] 战斗中跳过，关闭背包失败: {info2}", "WARN")
        return False, "战斗中跳过（右键使用前检测到战斗），下轮询重试"

    # 3. 右键使用
    log(f"[摄妖香] 背包中存在（{desc}，匹配度 {item.confidence:.2f}）", "SYS")
    human_click(win, item.x, item.y, button="secondary")
    log(f"[摄妖香] 已右键点击 ({item.x}, {item.y})", "SYS")
    time.sleep(0.2)  # 物品使用后短暂等待

    # 4. 关闭背包
    ok2, info2 = close_bag(win)
    if ok2:
        log(f"[背包] 已关闭（{info2}）", "SYS")
        return True, "使用完成"
    log(f"[背包] 关闭失败: {info2}", "WARN")
    return True, "已使用，但关闭背包失败（不再重试，避免重复使用）"
