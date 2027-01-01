# -*- coding: utf-8 -*-
"""物品模板与储物位置统一登记（物品目录）。

项目里的物品图标模板很多，来源分两类：普通背包各储物格（bag）与
背包-任务储物格（task_box）。本模块是物品模板/名称/储物位置的单一
来源：新增物品先在这里登记，任务模块通过 `item(key)` 取用，不再各自
维护散落的 icon 常量。既有常量按迁移进度逐步改为引用本表；新代码
必须走本表（用户 2026-11-26 统一维护要求）。

约定：
- 模板统一放 res/img。新物品图标命名 `item_<key>.png`；历史模板保留
  原文件名，在条目里登记实际文件名，不做物理迁移（迁移收益低于风险）。
- storage：BAG=普通背包储物格；TASK_BOX=背包-任务储物格；
  ANY=两处都可能（调用方按任务状态决定）。查找能力仍由 bag.py 提供
  （find_item_with_slots / open_task_box + find_item_in_bag）。
- name：游戏内名称，用于日志、OCR 匹配与悬停物品名校验。
- category / attr_value：类别型给与（「找到属性13的炼妖石」/「找到
  9-12属性的炼妖石」，任务文案只写类别与属性时按类别批量取候选，任一
  候选可交）。attr_value 是登记样本图标角标「+N」的数值——同图标任意
  角标的物品模板都会互相命中（裁角标后实机 1.000），**不能用来缩小
  给与候选**（同一物品实例可能是 +8/+9/+10/+13；用户 2026-11-30：所有
  类别为炼妖石的都是候选，包括聚灵台打造的「属性13的xxx」）。给与
  调用方按类别取全部条目，属性最终以悬停提示框的属性行为准（或打造款
  名称「属性N的」前缀，见 give_flow.pick_and_give_attr）。
  等级类别型给与（「找到1级或2级宝宝装备」，用户 2026-11-27）复用同一
  机制：category=「宝宝装备」、attr_value=装备等级；给与前同样以悬停
  提示框的「等级：N级」行复核（give_flow.pick_and_give_level）。
- threshold：模板专用匹配阈值（0=用调用方默认阈值）。模板未裁剪、带
  左上角数量角标的物品（摄妖香/珍兽丹）数量字每次渲染都可能不同，分数
  会掉到默认阈值以下，按用户要求用同款宽松阈值 0.69；误命中由悬停
  物品名 OCR 复核兜底。
- full_cell / icon_match_crop：炼妖石与自动录入条目统一用 48x48 整格
  截图模板（含数量/属性角标与格子底色），匹配时必须按中心图标区裁剪
  （统一入口 icon_match_crop → BAG_CELL_CROP，任何匹配路径不得按文件
  名猜裁剪）。整图匹配在背包格上 <0.6、给与面板仅 0.54（2026-12-05
  五溪散 / 2026-11-30 神行符实机），裁中心区同帧自匹配 1.000、异品
  交叉实测最高 0.767（2026-12-05 庭院 9 种炼妖石逐格复核），阈值 0.9
  分离（整图时 +10 款仅 0.616 被 0.8 阈值漏检——霄汉鼎实机教训）。
  按图标文件名取用见 threshold_for_icon（背包 find_item_in_bag 与给与
  面板匹配自动采用）。
"""
import re
from dataclasses import dataclass, replace

from . import task_info
from .item_bag import BAG_ITEMS

BAG = "bag"              # 普通背包（各储物格，bag.find_item_with_slots）
TASK_BOX = "task_box"    # 背包-任务储物格（bag.open_task_box + find）
ANY = "any"              # 两处都可能
STORAGES = (BAG, TASK_BOX, ANY)


@dataclass(frozen=True)
class ItemDef:
    """一件游戏物品的登记信息。"""

    key: str
    name: str
    icon: str
    storage: str = BAG
    note: str = ""
    category: str = ""      # 游戏内类别（如「炼妖石」「宝宝装备」「人物装备」），类别型给与/等级装备扫描用
    attr_value: int = 0     # 类别型给与的数值属性：炼妖石=图标角标「+N」，
                            # 宝宝装备=装备等级；0=未登记
    aliases: tuple = ()     # 任务文案 OCR 变体（如「天外石」= 天外飞石）
    threshold: float = 0.0  # 模板专用匹配阈值（0=调用方默认；数量角标模板放宽）
    full_cell: bool = False  # 模板是 48x48 整格截图（含数量/属性角标与格子
                             # 底色）：匹配时必须按 BAG_CELL_CROP 裁中心
                             # 图标区（见 icon_match_crop）。手写图标模板
                             # 登记时已裁好，False
    craftable: bool = False  # 可在庭院聚灵台用灵气打造（300环给与环缺物时
                             # 先查背包、没有才去打造；枚举见 craftable_items）
    craft_cost: int = 0      # 庭院聚灵台打造所需灵气（2026-12-30 实机面板
                             # 「所需灵气」读数；craftable=True 时登记）


ITEMS = {
    # ---- 普通背包 ----
    "mihoutao": ItemDef(
        "mihoutao", "猕猴桃", "item_mihoutao.png", BAG,
        "用户 2026-11-26 提供（46x38；2026-12-15 用户：可庭院打造；"
        "2026-12-30 面板实机：1800 灵气）",
        craftable=True, craft_cost=1800),
    "yimengfu": ItemDef(
        "yimengfu", "忆梦符", "item_yimengfu.png", BAG,
        "300环给与-炼妖石（忆梦符：属性13 定值 / 9-12 区间 / 具名任务"
        "通用，同图案任意 +N 角标款一次登记；2026-11-27 用户提供，"
        "2026-12-05 重采为 48x48 整格模板（full_cell，匹配裁中心区））。"
        "2026-12-05 合并原 yimengfu9 重复条目（同名同图，历史素材差异"
        "在裁中心区匹配后消失）。2026-12-30 面板实机：属性13的忆梦符"
        "3000 灵气",
        category="炼妖石", attr_value=9, craftable=True, craft_cost=3000,
        threshold=0.9, full_cell=True),
    "sheyaoxiang": ItemDef(
        "sheyaoxiang", "摄妖香", "sheyaoxiang.png", BAG,
        "自动使用摄妖香（bag.use_sheyaoxiang）；模板带数量角标",
        threshold=0.69),
    # 五环可交装备（2026-12-02 实机悬停复核）：提示框首行是「水晶珠链」
    # （描述行「水晶串起的项链」、装备部位=项链），「项链」只是通用
    # 别名（沿用任务/日志口径）。图标为服装店商品模板，背包与给与面板
    # 实测均 1.00。
    "xianglian": ItemDef(
        "xianglian", "水晶珠链", "fuzhuangdian_xianglian.png", BAG,
        "五环购买/给与（服装店 2 级装备；背包/给与面板模板 1.00）",
        aliases=("项链",), category="人物装备"),
    "jiuzhuanhuanhuntang": ItemDef(
        "jiuzhuanhuanhuntang", "九转还魂汤",
        "kezhan__jiuzhuanhuanhuntang.png", BAG, "客栈给与-苏巧儿"),
    "dinghuntang": ItemDef(
        "dinghuntang", "定魂汤", "bag_dinghuntang.png", BAG,
        "客栈给与-王大力（历史文件名 bag_dinghuntang）"),
    "gaodengshicai": ItemDef(
        "gaodengshicai", "高等食材", "kezhan_gaodengshicai.png", BAG,
        "客栈给与-婉儿姑娘/兜底"),
    "taozhi": ItemDef(
        "taozhi", "桃枝", "kezhan_taozhi.png", BAG, "客栈给与-蟠桃园"),
    "yihelipin": ItemDef(
        "yihelipin", "一盒礼品", "kezhan_yihelipin.png", BAG,
        "客栈给与-掌柜/女儿国"),
    "jiguancailiao": ItemDef(
        "jiguancailiao", "机关材料", "kezhan_jiguancailiao.png", BAG,
        "客栈给与-木匠"),
    "mixin": ItemDef(
        "mixin", "密信", "kezhan_mixin.png", BAG,
        "客栈给与-太上老君/玉面狐狸"),
    "qingtie": ItemDef(
        "qingtie", "请帖", "kezhan_qingtie.png", BAG,
        "客栈给与-李有田/宋有志/夏哈普多"),
    "hualidejinhe": ItemDef(
        "hualidejinhe", "华丽的锦盒", "kezhan_hualidejinhe.png", BAG,
        "客栈给与-玉皇大帝"),
    "xugugao": ItemDef(
        "xugugao", "续骨膏", "kezhan_xugugao.png", BAG, "客栈给与-桃小淘"),
    # 2026-12-04 用户决定：各卷图标完全相同（卷号只在悬停提示名里），
    # 不逐卷存模板——给与流程用本通用模板定位候选格 + 悬停读卷号；
    # 背包采集遇到「天书残卷第X卷」也不逐卷登记（见 bag-item-register skill）。
    "tianshu": ItemDef(
        "tianshu", "天书残卷", "sanbaihuan_give_tianshu.png", BAG,
        "300环给与（按卷号选物，图标只定位候选格，卷号靠悬停提示名 OCR）；"
        "2026-12-30 庭院面板实机：可打造卷一/三/四/五（各 1000 灵气，"
        "无卷二，见 TIANSHU_CRAFT_VOLUMES）",
        craftable=True, craft_cost=1000),
    # 300环双选一给与（2026-11-27 可乐可口实机「千年魂石(40点雅誉)或
    # 天书残卷一或二(3点雅誉)」）：该环打开「请从两种物品任选一种给予」
    # 面板，物品格只列可交物品，点图标选中 → 确定。模板取自面板物品格
    # 原生 47x47（无数量角标；用户提供的背包截图 39x39 带「9」角标，
    # 实测同帧仅 0.59，不能直接用）。
    "qiannianhuns": ItemDef(
        "qiannianhuns", "千年魂石", "item_qiannianhuns.png", BAG,
        "300环双选一给与（2026-11-27 实机采集 47x47）；2026-12-30 庭院"
        "面板实机：4200 灵气",
        craftable=True, craft_cost=4200),
    # 300环普通给与（用户 2026-11-27 提供模板）。天外飞石的任务文案
    # OCR 偶尔漏「飞」读成「天外石」，登记别名让 find_by_name 仍命中，
    # 否则会落进未登记物品的全格悬停兜底（实机读到「无」/选不中给与）。
    "tianwaifeishi": ItemDef(
        "tianwaifeishi", "天外飞石", "item_tianwaifeishi.png", BAG,
        "300环给与（用户 2026-11-27 提供 47x46）；2026-12-30 庭院面板"
        "实机：2400 灵气",
        aliases=("天外石",), craftable=True, craft_cost=2400),
    "neidan_jinghua": ItemDef(
        "neidan_jinghua", "内丹精华", "item_neidan_jinghua.png", BAG,
        "300环给与（用户 2026-11-27 提供 42x43；模板去数量角标 28x34）；"
        "2026-12-30 庭院面板实机：300 灵气",
        craftable=True, craft_cost=300),
    "qiannianhantie": ItemDef(
        "qiannianhantie", "千年寒铁", "item_qiannianhantie.png", BAG,
        "300环给与（用户 2026-11-27 提供 47x47）；2026-12-30 庭院面板"
        "实机：600 灵气",
        craftable=True, craft_cost=600),
    "lingbaotianweiyin": ItemDef(
        "lingbaotianweiyin", "灵宝天威印", "item_lingbaotianweiyin.png", BAG,
        "300环给与（用户 2026-11-27 提供 48x48 整格截图：橙金印鉴款；"
        "2026-12-09 改 full_cell 裁中心区匹配——整图带数量角标时仅 0.68 "
        "未命中，裁中心区同格 0.968）；2026-12-30 庭院面板实机：2400 灵气",
        aliases=("灵宝天成印",), craftable=True, craft_cost=2400,
        full_cell=True),
    # 灵宝天威印第二款图标（用户 2026-12-09 实机指出：暗红印鉴款）。
    # 同一物品两种渲染，背包预检/给与必须两款都认；同名多条目由
    # find_all_by_name 统一取回（见 courtyard_craft.bag_has_item、
    # sanbaihuan._give_plan）。2026-12-09 长相思背包实采，48x48 整格
    # 截图（裁中心区同格 1.000）。
    "lingbaotianweiyin_b": ItemDef(
        "lingbaotianweiyin_b", "灵宝天威印",
        "item_lingbaotianweiyin_b.png", BAG,
        "300环给与-灵宝天威印第二款图标（2026-12-09 长相思背包采集）",
        full_cell=True),
    "lingbaozhutianyin": ItemDef(
        "lingbaozhutianyin", "灵宝诸天印", "item_lingbaozhutianyin.png", BAG,
        "300环给与（用户 2026-11-28 提供 47x47）；2026-12-30 庭院面板"
        "实机：3400 灵气",
        craftable=True, craft_cost=3400),
    # 300环给与（用户 2026-11-27 提供 47x48）：按用户要求不裁剪，模板
    # 保留左上角数量角标「5」；数量每次可能不同，阈值参考摄妖香 0.69
    # （误命中由悬停物品名 OCR 复核兜底）。2026-12-30 庭院面板实机：
    # 1000 灵气。
    "zhenshoudan": ItemDef(
        "zhenshoudan", "珍兽丹", "item_zhenshoudan.png", BAG,
        "300环给与（用户 2026-11-27 提供 47x48，含数量角标；阈值 0.69）；"
        "2026-12-30 庭院面板实机：1000 灵气",
        threshold=0.69, craftable=True, craft_cost=1000),
    # 300环「找到一个三级不可培养配饰（或三级佩饰盒子）」（用户 2026-11-28
    # 提供 47x46 图标，模板去掉左上数量角标裁 33x30，与同款数量无关）。
    # 「三级不可培养配饰」与「三级不可培养盒子/佩饰盒子」指同一件物品，
    # 任务文案的两种叫法走别名；给与面板悬停提示名是「三级佩饰盒子」
    # （2026-11-28 实机提示框 OCR 1.00 复核；用户初述「配饰盒子」实为
    # 「佩饰盒子」——规范名必须是提示名原文，给与命中与悬停关键词都用它，
    # 用错一字悬停读名即为空、报「未找到候选物品图标」）。
    # 2026-12-30 庭院面板实机：面板名「三级不可培养配饰」，400 灵气。
    "sanjipeishihezi": ItemDef(
        "sanjipeishihezi", "三级佩饰盒子", "item_sanjipeishihezi.png", BAG,
        "300环给与（用户 2026-11-28 提供 47x46，模板去数量角标 33x30）；"
        "2026-12-30 庭院面板实机：400 灵气",
        aliases=("三级不可培养配饰", "三级不可培养佩饰",
                 "三级不可培养盒子", "三级配饰盒子", "三级不可培养配子"),
        craftable=True, craft_cost=400),
    # 300环「找到属性13的炼妖石」类别型给与（用户 2026-11-27 提供模板）：
    # 炼妖石是类别，背包里任意一件属性13的炼妖石都可交。图标模板只用于
    # 定位候选格，属性由悬停提示框属性行复核。
    # 2026-12-05 用户要求统一模板形态：全部炼妖石重采为 48x48 整格截图
    # （full_cell=True，庭院背包当前格逐格悬停读名复核后裁片），匹配时
    # 由 items.icon_match_crop 统一裁中心图标区——整图匹配在背包格上
    # <0.6、给与面板 0.54，裁中心区同帧自匹配 1.000、异品交叉最高
    # 0.767（阈值 0.9 分离）。模板文件含角标与格子底色，供系统与人工
    # 核对；同图案的 +N 款共用同一模板条目（忆梦符原 +9/+13 两条已合并）。
    # 炼妖石还有第二种形态（用户 2026-11-28 实机截图）：庭院聚灵台打造
    # 的任务道具「属性13的<石名>」——图标是无角标原图、名称自带「属性13
    # 的」前缀、提示框「任务道具」无独立抗性行；与普通款（名称仅石名、
    # 提示框有抗性行）是两件不同物品，但两种都可交——普通款属性行达标
    # （+13 符合属性13 的要求，用户当日确认），+8/+9 不符不能递。
    # 2026-12-30 庭院打造面板实机（高级庭院 聚灵台 6×5 逐格悬停+点选，
    # 清单见 COURTYARD_CRAFT_ITEMS）：面板上的炼妖石只有 4 个具体石名槽
    # 「属性13的武帝袍/云罗帐/灵犀角/忆梦符」（各 3000 灵气）+ 两个泛用
    # 槽「属性9的炼妖石」（400）/「属性13的炼妖石」（2200）。此前按口头
    # 约定把其余具体石名（辟邪珠/烈焰砂/沧海珠/蓝田玉/霄汉鼎）也标了
    # craftable，面板并无对应槽位（任务只会按泛用槽出「属性N的炼妖石」，
    # 见 COURTYARD_CRAFT_ATTR_SLOTS），统一改为仅面板列出的条目可打造。
    # 2026-11-30 霄汉鼎实机教训：未裁角标的模板带数量「2」+属性「+9」，
    # 面板里 +10 款（无数量角标）整图匹配仅 0.616 < 0.8，从未被悬停读取，
    # 合法属性 9-12 的物品被漏交（日志「候选物品属性均不满足 9-12」）。
    "pixiezhu": ItemDef(
        "pixiezhu", "辟邪珠", "item_pixiezhu.png", BAG,
        "300环给与-炼妖石（属性13，用户 2026-11-27 提供 48x46；"
        "2026-12-05 重采为 48x48 整格模板（full_cell，匹配裁中心区））",
        category="炼妖石", attr_value=13, threshold=0.9,
        full_cell=True),
    "lieyansha": ItemDef(
        "lieyansha", "烈焰砂", "item_lieyansha.png", BAG,
        "300环给与-炼妖石（属性13，用户 2026-11-27 提供 47x47，模板去"
        "数量/属性角标 27x31）",
        category="炼妖石", attr_value=13, threshold=0.9,
        full_cell=True),
    # 300环「找到9-12属性的炼妖石」区间型给与（用户 2026-11-27 提供模板，
    # 实机悬停逐一核对均为炼妖石 +9.0%）。区间 9-12 内任一件都可交；
    # 模板裁中心区后只认图标，属性值以悬停提示框属性行为准（同款 +8/+10
    # 图标全部命中同一模板，只靠模板/名称会递错属性）。
    "canghaizhu": ItemDef(
        "canghaizhu", "沧海珠", "item_canghaizhu.png", BAG,
        "300环给与-炼妖石（属性9，用户 2026-11-27 提供 48x47，抗水+9.0%；"
        "2026-12-05 重采为 48x48 整格模板（full_cell，匹配裁中心区））",
        category="炼妖石", attr_value=9, threshold=0.9,
        full_cell=True),
    "lantianyu": ItemDef(
        "lantianyu", "蓝田玉", "item_lantianyu.png", BAG,
        "300环给与-炼妖石（属性9，用户 2026-11-27 提供 48x48，抗雷+9.0%；"
        "2026-12-05 重采为 48x48 整格模板（full_cell，匹配裁中心区））",
        category="炼妖石", attr_value=9, threshold=0.9,
        full_cell=True),
    "lingxijiao": ItemDef(
        "lingxijiao", "灵犀角", "item_lingxijiao.png", BAG,
        "300环给与-炼妖石（属性9，用户 2026-11-27 提供 47x47，抗混乱+9.0%；"
        "2026-12-05 重采为 48x48 整格模板（full_cell，匹配裁中心区））；"
        "2026-12-30 庭院面板实机：属性13的灵犀角 3000 灵气",
        category="炼妖石", attr_value=9, craftable=True, craft_cost=3000,
        threshold=0.9, full_cell=True),
    "xiaohanding": ItemDef(
        "xiaohanding", "霄汉鼎", "item_xiaohanding.png", BAG,
        "300环给与-炼妖石（属性9，用户 2026-11-27 提供 47x46，抗风+9.0%；"
        "2026-12-05 重采为 48x48 整格模板（full_cell，匹配裁中心区；"
        "2026-11-30 面板 +10 款整图仅 0.616、漏读的教训仍是裁中心区"
        "匹配的依据））",
        category="炼妖石", attr_value=9, threshold=0.9,
        full_cell=True),
    "yunluozhang": ItemDef(
        "yunluozhang", "云罗帐", "item_yunluozhang.png", BAG,
        "300环给与-炼妖石（属性9，用户 2026-11-27 提供 48x48，抗封印+9.0%；"
        "2026-12-05 重采为 48x48 整格模板（full_cell，匹配裁中心区））；"
        "属性13 款是聚灵台打造的无角标原图（同忆梦符款），裁中心区后与原图"
        "交叉 1.000（整格图未裁时约 0.88），阈值 0.9，误命中由悬停属性行/"
        "名称前缀复核兜底；2026-12-30 庭院面板实机：属性13的云罗帐 3000 灵气",
        category="炼妖石", attr_value=9, craftable=True, craft_cost=3000,
        threshold=0.9, full_cell=True),
    "wudipao": ItemDef(
        "wudipao", "武帝袍", "item_wudipao.png", BAG,
        "300环给与-炼妖石（属性9，用户 2026-11-27 提供；实机 可乐可口 "
        "背包帧取 48x48 模板，角标+9；2026-12-05 重采为 48x48 整格模板（full_cell，匹配裁中心区））；"
        "2026-12-30 庭院面板实机：属性13的武帝袍 3000 灵气",
        category="炼妖石", attr_value=9, craftable=True, craft_cost=3000,
        threshold=0.9, full_cell=True),
    # 300环「找到1级或2级宝宝装备」等级类别型给与（用户 2026-11-27 提供
    # 庄子/粗布衣/木筝三个模板；实机 23:45 悬停提示框复核三件均
    # 「等级：1级」，任务要求 1 级或 2 级，任一候选可交）。attr_value
    # 存装备等级供 find_by_category_range 区间过滤；给与前由
    # give_flow.pick_and_give_level 读提示框「等级：N级」行复核——同类
    # 不同等级可能共用图标，只凭图标/名称会把不达标等级递出去。
    "zhuangzi": ItemDef(
        "zhuangzi", "庄子", "item_zhuangzi.png", BAG,
        "300环给与-宝宝装备（1级，用户 2026-11-27 提供 46x47）",
        category="宝宝装备", attr_value=1),
    # 2026-12-31 长相思背包采集：提示框「宝宝读的书，四书之一，…等级：
    # 1级」——书类宝宝装备没有「性别要求」，描述是「宝宝读的书」不是
    # 「宝宝的…」，采集脚本旧判据漏判成普通物品（用户指出）。48x48 格子
    # 截图（含底色），阈值同其它背包采集宝宝装备 0.8。
    "mengzi": ItemDef(
        "mengzi", "孟子", "item_mengzi.png", BAG,
        "300环给与-宝宝装备（1级，2026-12-31 长相思背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    "cubuyi": ItemDef(
        "cubuyi", "粗布衣", "item_cubuyi.png", BAG,
        "300环给与-宝宝装备（1级，用户 2026-11-27 提供 47x47）",
        category="宝宝装备", attr_value=1),
    "muzheng": ItemDef(
        "muzheng", "木筝", "item_muzheng.png", BAG,
        "300环给与-宝宝装备（1级，用户 2026-11-27 提供 48x47）",
        category="宝宝装备", attr_value=1),
    # 2026-11-29 可乐可口「当前格」实机采集的 1 级召唤兽（孩子）装备追加
    # 候选：用户口径「这几个都是宝宝装备，也就是孩子装备，理论上需要录入，
    # 找到1级或2级宝宝装备的任务中需要」。悬停提示框实读均
    # 「性别要求：男/女/无」「等级：1级」；模板为 48x48 背包格截图（含格子
    # 底色，给与面板同款底色），给与默认阈值 0.85 余量偏小 → 阈值 0.8，
    # 误命中由悬停名称 + 「等级：N级」行复核兜底（同 pick_and_give_level）。
    "bumao": ItemDef(
        "bumao", "布帽", "item_bumao.png", BAG,
        "300环给与-宝宝装备（1级，2026-11-29 可乐可口背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    "fangjin": ItemDef(
        "fangjin", "方巾", "item_fangjin.png", BAG,
        "300环给与-宝宝装备（1级，2026-11-29 可乐可口背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    "yinzan": ItemDef(
        "yinzan", "银簪", "item_yinzan.png", BAG,
        "300环给与-宝宝装备（1级，2026-11-29 可乐可口背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    "caoxie": ItemDef(
        "caoxie", "草鞋", "item_caoxie.png", BAG,
        "300环给与-宝宝装备（1级，2026-11-29 可乐可口背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    "lingmaoshan": ItemDef(
        "lingmaoshan", "翎毛扇", "item_lingmaoshan.png", BAG,
        "300环给与-宝宝装备（1级，2026-11-29 可乐可口背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    "baiyushan": ItemDef(
        "baiyushan", "白羽扇", "item_baiyushan.png", BAG,
        "300环给与-宝宝装备（1级，2026-11-29 可乐可口背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    # 乐器类宝宝装备提示框没有「性别要求」行（只有「宝宝的乐器…」+
    # 「等级：1级」）；与木筝图标高度相似（实测 0.933），曾把本格误判为
    # 已登记木筝跳过采集（2026-11-29 用户发现漏采）。采集工具的跳过证据
    # 已排除 category="宝宝装备" 条目，见 skill 脚本 _cover_cells。
    "baoluozheng": ItemDef(
        "baoluozheng", "宝螺筝", "item_baoluozheng.png", BAG,
        "300环给与-宝宝装备（1级，2026-11-29 可乐可口背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    # 2026-12-04 长相思「当前格」实机采集的 1 级召唤兽（孩子）装备追加
    # 候选：粗布裙/麻衣（悬停提示框实读「等级：1级」，模板为 48x48
    # 背包格截图含格子底色，阈值同 0.8，给与前由 pick_and_give_level
    # 复核「等级：N级」行）。
    "cubuqun": ItemDef(
        "cubuqun", "粗布裙", "item_cubuqun.png", BAG,
        "300环给与-宝宝装备（1级，2026-12-04 长相思背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    "mayi": ItemDef(
        "mayi", "麻衣", "item_mayi.png", BAG,
        "300环给与-宝宝装备（1级，2026-12-04 长相思背包采集）",
        category="宝宝装备", attr_value=1, threshold=0.8),
    "zhuweiling": ItemDef(
        "zhuweiling", "助威令", "zhongzu_zhuweiling.png", BAG,
        "种族比武返程长安"),
    "xingmengshi": ItemDef(
        "xingmengshi", "星梦石", "item_xingmengshi.png", BAG,
        "用户 2026-11-27 提供（45x43）；2026-12-30 庭院面板实机：900 灵气",
        craftable=True, craft_cost=900),
    "shenzhishi": ItemDef(
        "shenzhishi", "神之石", "item_shenzhishi.png", BAG,
        "用户 2026-11-28 提供（47x47，无数量角标）；2026-12-30 庭院面板"
        "实机：800 灵气",
        craftable=True, craft_cost=800),
    # ---- 背包-任务储物格 ----
    "huanfengfu": ItemDef(
        "huanfengfu", "唤风符", "mingwang_huanfengfu.png", TASK_BOX,
        "名望五庄封印"),
    "lingligao": ItemDef(
        "lingligao", "灵力镐", "mingwang_lingligao.png", TASK_BOX,
        "名望蛟魔探秘/使用灵力镐"),
    "chuanyinshi": ItemDef(
        "chuanyinshi", "传音石", "mingwang_chuanyinshi.png", TASK_BOX,
        "名望魔王重聚"),
    "toudanhulu": ItemDef(
        "toudanhulu", "偷丹葫芦", "mingwang_toudanhulu.png", TASK_BOX,
        "名望天宫奇遇"),
    "zhuizongfu": ItemDef(
        "zhuizongfu", "追踪符", "mingwang_zhuizongfu.png", TASK_BOX,
        "名望正邪可判（使用追踪符找到偷袭者位置）"),
    # 地狱永镇（鬼族，2026-12-30 实机采集 一生所爱-子曰·某某人）：任务
    # 储物格竖条黄牌图标，只裁图标核心区 16x37（RGB）。灰度匹配真图
    # 1.000 / 消耗后空储物格 0.417 / 世界帧 0.376 → 阈值 0.8 余量充足。
    "yushouling": ItemDef(
        "yushouling", "狱守令", "mingwang_yushouling.png", TASK_BOX,
        "名望地狱永镇（地狱迷宫一层封印点右键使用）"),
    # 织云布雾（仙族任务储物格两件道具，2026-12-30 实机采集 佳期良年-
    # 道影）：格子被选中/高亮时底色会变，模板只裁图标核心区（织云小舟
    # 32x32 / 天庭彩云 36x36，RGB），灰度匹配真图 ≥0.984、异品最高
    # 0.852 → 阈值见分项注释（任务模块显式传入）。
    "zhiyunxiaozhou": ItemDef(
        "zhiyunxiaozhou", "织云小舟", "item_zhiyunxiaozhou.png", TASK_BOX,
        "名望织云布雾（2026-12-30 实机采集 32x32 去格底裁片）；已在船上"
        "重复右键无副作用"),
    "tiantingcaiyun": ItemDef(
        "tiantingcaiyun", "天庭彩云", "item_tiantingcaiyun.png", TASK_BOX,
        "名望织云布雾（2026-12-30 实机采集 36x36 裁片）；右键布云"),
    "xianxingjing": ItemDef(
        "xianxingjing", "显形镜", "wubei_xianxingjing.png", TASK_BOX,
        "五倍宝象迷情（手动寻路右键使用）"),
    "wabaochutou": ItemDef(
        "wabaochutou", "挖宝锄头", "item_wabaochutou.png", TASK_BOX,
        "300环挖宝类（到达藏宝处后任务储物格右键使用）"),
    # 天下无贼战斗型（用户口径「大型鞭炮」，游戏内日志「大型爆竹」）：
    # 开战赠送 10 个，放普通背包；道具栏右键后左键点怪（2026-11-27 实机）。
    # 图标模板只裁鞭炮主体（不含左上角数量），数量变化不影响匹配。
    "daxingbaozhu": ItemDef(
        "daxingbaozhu", "大型爆竹", "item_daxingbianpao.png", BAG,
        "天下无贼战斗型（右键使用后左键点怪；2026-11-27 实机）"),
    # 名望·紊乱兽元（魔族中级，2027-01-01 实机）：净化战斗开场赠送 6 颗
    # （普通背包，本角色在「貳」储物格 r2c3），提示框「化兽珠 / 奇妙的
    # 珠子，可以化解紊乱兽元」；道具栏右键后左键点紊乱兽元（十字净化，
    # 同天下无贼爆竹）。模板用户 2027-01-01 提供（42x45，RGB），阈值 0.9
    # （同格实测 0.999/0.977、异格最高 0.814）。
    "huashouzhu": ItemDef(
        "huashouzhu", "化兽珠", "item_huashouzhu.png", BAG,
        "名望紊乱兽元净化战斗（右键后左键点怪；2027-01-01 实机）",
        threshold=0.9),
    # 名望·清藤苏生（初级，2027-01-01 实机）：任务储物格右键使用接取灵泉
    # （用户 2027-01-01 提供模板 47x46 RGB，存 item_kongyuping.png）。
    # 实测正常 1.000、开包瞬间高亮白框 0.762、同包最相似其它物品 0.648
    # → 阈值 0.72 分离（物品用掉后空储物格最高 ~0.65 不会误命中）。
    "kongyuping": ItemDef(
        "kongyuping", "空玉瓶", "item_kongyuping.png", TASK_BOX,
        "名望清藤苏生（灵泉之下右键接取灵泉；2027-01-01 实机）",
        threshold=0.72),
}


# 背包物品自动录入（2026-11-29 用户要求，长相思背包 1-4 页遍历，装备不录）：
# 与手写条目同一张表——find_by_name / 给与图标路径 / 全格悬停前的模板排除
# 直接可用（用户：未登记物品给与不要逐格 hover，已录入且明确不是目标的
# 模板直接排除）。模板保留数量/角标（48x48 格截图），数量变化时同款实测
# 分数 0.77-0.99，给与候选路径有悬停读名复核兜底，阈值放宽到 0.72
# （同摄妖香/珍兽丹的思路，防数量变化后图标漏检）。
# 条目可选第 5 字段 category（目前只有「炼妖石」，采集时从提示框描述行
# 「…是用来炼妖的神奇物品」判定）。类别型给与（「属性13的炼妖石」）靠
# 它进入候选池——漏登记会让达标物品既不在候选模板里、又被模板排除
# 当成非目标跳过悬停（2026-12-05 实机五溪散 +13 教训）。
for _bag in BAG_ITEMS:
    _bag_key, _bag_name, _bag_icon, _bag_note = _bag[:4]
    _bag_category = _bag[4] if len(_bag) > 4 else ""
    ITEMS[_bag_key] = ItemDef(_bag_key, _bag_name, _bag_icon, BAG, _bag_note,
                              category=_bag_category, threshold=0.72,
                              full_cell=True)

# 庭院聚灵台面板物品里的自动录入条目（2026-12-30 实机清单）：BAG_ITEMS
# 条目在 ITEMS 字面量之后生成，按名称回填 craftable/craft_cost
#（金丹 4200 / 灵心要诀 3000 灵气）。
_COURTYARD_BAG_CRAFT_COSTS = {"金丹": 4200, "灵心要诀": 3000}
for _ck, _ce in list(ITEMS.items()):
    if _ce.name in _COURTYARD_BAG_CRAFT_COSTS:
        ITEMS[_ck] = replace(
            _ce, craftable=True,
            craft_cost=_COURTYARD_BAG_CRAFT_COSTS[_ce.name])


def item(key):
    """按 key 取物品登记；未知 key 抛 KeyError（调用方尽早暴露笔误）。"""
    try:
        return ITEMS[key]
    except KeyError:
        raise KeyError(f"未登记的物品 key: {key!r}（请在 device/items.py 登记）")


def icon(key):
    """物品图标模板文件名。"""
    return item(key).icon


# 图标模板文件名 -> 专用匹配阈值（只登记非零项；模板带数量角标/渲染
# 分数偏低的物品）。匹配热路径按图标名查表，不做线性遍历。
_ICON_THRESHOLDS = {e.icon: e.threshold for e in ITEMS.values()
                    if e.threshold > 0}
# 图标模板文件名 -> 登记条目（icon_match_crop 用；同名图标条目字段一致）
_ICON_ENTRIES = {e.icon: e for e in ITEMS.values()}

# 48x48 整格截图模板（full_cell 条目，如自动录入 item_bag_*.png）→
# 中心图标区裁剪（去左上数量角标与右下属性角标）。整图匹配在实际格子
# 上 <0.6（2026-12-05 实机五溪散：格子底色/角标渲染随格子变化），裁
# 中心区 0.996；给与面板整图实测仅 0.54。裁剪在模板加载时内存完成并
# 按 (图标, 裁剪) 缓存（map._load_template）。
BAG_CELL_CROP = (14, 10, 44, 38)


def icon_match_crop(icon_name):
    """物品模板匹配的裁剪参数（统一入口，匹配路径不得再按文件名猜）。

    整格截图模板（ItemDef.full_cell=True）返回 BAG_CELL_CROP；其余
    已登记模板（手写炼妖石等，登记时已裁掉角标）返回 None。未登记
    的模板（诊断/临时模板）不裁剪。新匹配路径必须调用本函数，否则
    整格模板整图匹配命中不了（2026-12-05 背包类别预检漏传 crop 的
    五溪散教训）。
    """
    entry = _ICON_ENTRIES.get(icon_name)
    if entry is not None and entry.full_cell:
        return BAG_CELL_CROP
    return None


def threshold_for_icon(icon_name):
    """按图标模板文件名取物品专用匹配阈值（未登记/未设置返回 0.0）。

    供只拿得到模板文件名的匹配链路使用（bag.find_item_in_bag、
    give_flow 给与面板匹配）：返回 >0 时调用方用它替代默认阈值。
    """
    return _ICON_THRESHOLDS.get(icon_name, 0.0)


def name(key):
    """物品游戏内名称。"""
    return item(key).name


def storage(key):
    """物品所在储物位置（BAG/TASK_BOX/ANY）。"""
    return item(key).storage


def _match_entries(entries, text):
    """在 entries 中按名称/别名子串匹配文本，返回命中最长名称的条目。

    多个命中取命中的名称/别名最长的（更具体），等长取登记顺序在前者。
    """
    text = text or ""
    hits = []
    for entry in entries:
        names = [entry.name] + [a for a in entry.aliases if a]
        matched = [n for n in names if n and n in text]
        if matched:
            hits.append((max(len(n) for n in matched), entry))
    if not hits:
        return None
    return max(hits, key=lambda h: h[0])[1]


def find_by_name(text):
    """在文本中查找已登记物品名称/别名，返回 ItemDef 或 None。

    用于任务文案「快去找到…并将其交给…」的物品名解析：按登记名称做
    子串匹配（名称尽量取完整词，如「猕猴桃」「天书残卷」），多个命中
    时取命中的名称/别名最长的（更具体）。aliases 覆盖 OCR 变体
    （如「天外飞石」被识别成「天外石」，2026-11-27 实机）。
    """
    return _match_entries(ITEMS.values(), text)


# ---- 任务文案类名别名 → 游戏悬停提示匹配规则 ----
# 任务文案里的物品名不总是具体物品：2026-11-29 实机给与环文案
# 「快去找到一个超级变身卡(5点雅誉)，并将其交给殷夫人」，背包里没有叫
# 「超级变身卡」的物品；用户口径「超级变身卡 hover 提醒是 稀有xx变身卡、
# 稀有xx属性卡，都可以」（实机提示框标题「五叶属性卡」+ 描述行「稀有
# 五行属性卡！」）。这类名字是**类名**：没有固定名称与图标模板，给与时
# 按提示框任意一行命中任一 pattern 即接受，只能走给与面板全格悬停
# （pick_and_give_any）或逐格悬停（pick_choice_by_grid）。
# 三级不可培养配饰/三级佩饰盒子：普通款提示名「三级佩饰盒子」/任务文案
# 「三级不可培养配饰」，周易灵力打造款叫「不可培养配饰3」（图标模板不同，
# 用户 2026-12-24）。300环只有三级（不会有一级/二级，用户 2026-12-24），
# 正则只认三级与打造款，不认一二级 OCR 误读。
_ACCESSORY_ALIAS_PAT = re.compile(
    r"(?:三级(?:不可培养)?(?:配饰|佩饰)(?:盒子)?|三级配饰盒子|不可培养配饰3)")
_ACCESSORY_ALIAS_KEYS = ("三级不可培养配饰", "三级佩饰盒子", "三级不可培养佩饰",
                        "三级不可培养盒子", "三级配饰盒子", "三级不可培养配子")
# 300环 佩饰盒子名称 OCR 归一：任务只有三级（不会有一/二级，用户
# 2026-12-24），但 1x/2x OCR 仍可能读成「二级佩饰盒子」「二级不可培养
# 佩饰」（2026-12-15/16 实机）或把配饰写成佩饰、掉「饰/盒」尾字。
# 给与/打造/预检前统一归一为规范别名「三级不可培养配饰」，避免未登记
# 关键词全格悬停白跑或灵力打造映射（find_item 只认「不可培养配饰」/
# 「佩饰盒子」子串）漏认导致卡住。
_ACCESSORY_OCR_RE = re.compile(
    r"(?:[一二两三四五六七八九十]+|\d+)\s*级\s*"
    r"(?:不可培养(?:\s*(?:配饰|佩饰|配子|配|盒子|盒)(?:盒子|盒)?)?"
    r"|(?:配饰|佩饰|配子|配|盒子|盒)(?:盒子|盒)?)")
_ACCESSORY_CANON = "三级不可培养配饰"


def normalize_accessory_ocr(text):
    """300环 佩饰盒子/不可培养配饰 名称 OCR 归一（级别一律三级）。"""
    return _ACCESSORY_OCR_RE.sub(_ACCESSORY_CANON, text or "")


# 300环 装备/宝宝装备 名称 OCR 抖动归一：2026-12-31 实机追踪把「1级或2级
# 宝宝装备」的「装」读成「支」（「1-2级宝宝支备」）。脏名称让 lingli
# find_item（只认「宝宝装备/孩子装备/装备」子串）映射不到周易「一级孩子
# 装备」，庭院灵气不足时没有灵力兜底路线，直接把任务判成无法提交物品。
# 「装」之后的错字（装各/装倍/装背/装被/装支）与「宝宝/孩子/数字级」后
# 的残缺形态（宝宝支备/宝宝备/宝宝装/1级支备）一律确定性命名为「装备」。
_EQUIP_OCR_RE = re.compile(r"装[各倍背被支]")
_EQUIP_TAIL_OCR_RE = re.compile(
    r"(宝宝|孩子|(?:\d+\s*-\s*)?\d+\s*级)\s*"
    r"(?:装备|装(?!备)|[各倍背被支]?备)")


def normalize_equip_ocr(text):
    """300环 装备/宝宝装备 名称 OCR 归一（错字/缺字 → 「装备」）。"""
    t = _EQUIP_OCR_RE.sub("装备", text or "")
    return _EQUIP_TAIL_OCR_RE.sub(r"\1装备", t)


TASK_ALIAS_PATTERNS = {
    "超级变身卡": (re.compile(r"稀有.{0,10}?(?:变身卡|属性卡)"),
                re.compile(r"超级变身卡")),
}
for _key in _ACCESSORY_ALIAS_KEYS:
    TASK_ALIAS_PATTERNS[_key] = (_ACCESSORY_ALIAS_PAT,)

# 类名别名的**名称必要条件**：已登记物品的名称须含任一标记，才可能是
# 这类物品（真品提示框标题是「五叶属性卡」，名称必带「属性卡」/「变身卡」；
# 描述行「稀有xx属性卡」才含「稀有」）。给与面板逐格悬停前用它排除已
# 登记的名明确不是目标的物品（「海蓝石」不可能是稀有变身卡，用户
# 2026-11-30 规则），名称仍可能的（「五叶属性卡」）照常悬停读提示框
# 复核。别名无对应条目时不排除（宁可多悬停）。
TASK_ALIAS_NAME_MARKERS = {
    "超级变身卡": ("变身卡", "属性卡"),
    # 三级不可培养配饰/佩饰盒子：只有配饰/佩饰类名称可能是目标
    "三级不可培养配饰": ("配饰", "佩饰"),
    "三级佩饰盒子": ("配饰", "佩饰"),
    "三级不可培养佩饰": ("配饰", "佩饰"),
    "三级不可培养盒子": ("配饰", "佩饰"),
    "三级配饰盒子": ("配饰", "佩饰"),
    "三级不可培养配子": ("配饰", "佩饰"),
}


def alias_catalog_possible(task_name, item_name):
    """已登记物品名是否仍可能满足任务类名别名（给与悬停排除判定）。

    返回 False 表示该已登记物品的名称本身已排除（如「海蓝石」不可能是
    稀有变身卡/属性卡），给与面板可直接跳过悬停；True 表示仍可能
    （如「五叶属性卡」），必须悬停读提示框用 TASK_ALIAS_PATTERNS 复核。
    未配置名称标记的别名一律 True（不排除，安全兜底）。
    """
    if not task_name or not item_name:
        return True
    for alias, markers in TASK_ALIAS_NAME_MARKERS.items():
        if alias in task_name:
            return any(m in item_name for m in markers)
    return True


def alias_patterns(name):
    """任务文案名 → 悬停提示匹配正则元组（类名别名；无则 None）。

    name 含别名键即命中（任务文案可能带「一个」等前后缀）。
    """
    text = name or ""
    for alias, patterns in TASK_ALIAS_PATTERNS.items():
        if alias and alias in text:
            return patterns
    return None


def alias_hover_pattern(name):
    """任务文案名 → 单条悬停提示匹配正则（供悬停关键词与 accept 共用）。

    多个 pattern 合并为一条正则；无别名返回 None。匹配时按 re.search
    逐行使用（提示框名称行/描述行分开 OCR）。
    """
    patterns = alias_patterns(name)
    if patterns is None:
        return None
    if len(patterns) == 1:
        return patterns[0]
    return re.compile("|".join(f"(?:{p.pattern})" for p in patterns))


def find_all_by_name(name):
    """按游戏内名称取全部登记条目（名称或别名与 name 完全相等的条目）。

    属性类给与「属性13的云罗帐」中「属性N的」后面其实是具体物品名：
    同名物品可能有多个属性款（图标角标 +8/+9/+13，模板互相弱命中），
    给与候选取全部同名条目的图标定位，属性由悬停提示框属性行复核。
    """
    name = (name or "").strip()
    if not name:
        return []
    return [entry for entry in ITEMS.values()
            if entry.name == name or name in (entry.aliases or ())]


def entry_names(entry):
    """条目可接受的提示名集合：规范名 + 别名（去空、保序）。"""
    if entry is None:
        return ()
    out = []
    for name in (entry.name,) + tuple(entry.aliases or ()):
        if name and name not in out:
            out.append(name)
    return tuple(out)


def one_edit_apart(a, b):
    """两字符串编辑距离是否 ≤1（插入/删除/替换 1 个字符；相等也算）。

    给与相关的名称宽松判定用（「武袍」vs「武帝袍」）。用在**保守方向**
    （names_related：相似就不排除悬停，宁多悬停一格）；给与候选的近似
    恢复用更严的 find_similar_name（只认掉/多一个字，不认错字）。
    """
    a, b = a or "", b or ""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = j = 0
    skipped = False
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        if skipped:
            return False
        skipped = True
        if len(a) == len(b):
            i += 1
            j += 1
        else:
            j += 1
    return True


def _is_subsequence(short, long):
    """short 是否为 long 的子序列（按序包含，允许中间跳字）。"""
    it = iter(long)
    return all(ch in it for ch in short)


def find_similar_name(name):
    """按近似名取**唯一**登记条目（属性给与物品名的 OCR 掉字恢复）。

    300环「属性13的武帝袍」被追踪 OCR 读成「属性13的武袍」（2026-11-30
    实机）时，类别/精确名都查不到，给与会掉进未登记物品全格悬停，关键词
    「属性13的武袍」永远匹配不上提示框「属性13的武帝袍」，真道具给不出
    去。这里按「掉/多一个字」（长度差 1 且短串是长串子序列）在登记名/
    别名中找回：「武袍」→「武帝袍」唯一命中（单字截断实测 338 唯一、
    8 歧义、0 无法恢复）。歧义（灵宝天威印/灵宝诸天印、缘念之书钞本/
    珍本）返回 None——调用方保持原严格路径，绝不瞎猜给错物品。
    **不认错字（等长替换）**：那是"可能给错"的方向，宁可走原兜底。
    """
    name = (name or "").strip()
    if len(name) < 2:
        return None
    hits = {}
    for entry in ITEMS.values():
        for cand in [entry.name] + [a for a in entry.aliases if a]:
            if not cand or abs(len(cand) - len(name)) != 1:
                continue
            short, long = ((name, cand) if len(name) < len(cand)
                           else (cand, name))
            if _is_subsequence(short, long):
                hits.setdefault(entry.name, entry)
                break
    if len(hits) == 1:
        return next(iter(hits.values()))
    return None


def _stone_entries():
    """炼妖石条目（category=炼妖石，含同名无 category 的条目如忆梦符）。"""
    names = {entry.name for entry in ITEMS.values()
             if entry.category == "炼妖石"}
    return [entry for entry in ITEMS.values()
            if entry.category == "炼妖石" or entry.name in names]


def find_stone_name(name, max_extra=3):
    """按子序列在炼妖石名录找回混入浮字的石名（用户规则，2026-12-05）。

    追踪面板半透明，世界浮名会并进任务文案：实机物品名读成「灵犀楚曲
    角」（真实道具「灵犀角」，世界 NPC 浮名「楚曲晚」插入名称中间）。
    用户口径「这种一定是炼妖石」——只在炼妖石名录里找回（别的类别不
    猜）：登记名须是读取名的子序列、读取名多出的字 ≤ max_extra 且
    唯一命中；不唯一/超长返回 None（保持原严格路径，绝不瞎猜给错物品）。
    """
    name = (name or "").strip()
    if len(name) < 2:
        return None
    hits = {}
    for entry in _stone_entries():
        cand = entry.name
        if not cand or len(cand) > len(name):
            continue
        if len(name) - len(cand) > max_extra:
            continue
        if _is_subsequence(cand, name):
            hits.setdefault(entry.name, entry)
    if len(hits) == 1:
        return next(iter(hits.values()))
    return None


def find_by_category(category, attr_value=None):
    """按类别取候选物品（attr_value 非 None 时要求登记样本属性值一致）。

    300环类别型给与（用户 2026-11-27 实机「找到属性13的炼妖石」）：
    任务文案只写类别，玩家背包里任意一件属性达标的该类物品都可交；
    调用方按返回顺序逐个用图标模板在给与面板里找，命中任一即可。
    给与调用方应传 attr_value=None 取全部类别成员——attr_value 只是
    登记样本的属性，同一物品实例可能是 +8/+9/+10/+13，聚灵台打造的
    「属性13的xxx」无角标；按样本属性过滤会漏掉真正可交的物品（用户
    2026-11-30 实机：属性13的炼妖石只扫了辟邪珠/烈焰砂两个模板）。
    属性由悬停提示框复核（give_flow.pick_and_give_attr）。
    """
    if not category:
        return []
    hits = [entry for entry in ITEMS.values() if entry.category == category]
    if attr_value is not None:
        hits = [e for e in hits if e.attr_value == int(attr_value)]
    return hits


def find_by_category_range(category, low, high):
    """按类别取属性值落在 [low, high] 区间的候选物品。

    300环区间型给与（用户 2026-11-27 实机「找到9-12属性的炼妖石」）：
    区间内任意一件同类物品都可交，候选模板按登记顺序逐个尝试。
    等级类别型给与（「找到1级或2级宝宝装备」）同样走本函数：宝宝装备的
    attr_value 存装备等级，区间即等级范围。
    """
    if not category:
        return []
    low, high = int(low), int(high)
    return [entry for entry in ITEMS.values()
            if entry.category == category and low <= entry.attr_value <= high]


# ---- 庭院聚灵台可打造物品（300环给与环缺物时打造） ----
# 用户 2026-11-27 实机：给与环需要可在聚灵台打造的物品时先去庭院打造。
# 2026-11-28 用户补充：背包里已有该物品就不需要打造，接到这类任务先查
# 背包，没有才打造。可打造物品的单一来源是物品目录的 craftable 标记——
# craftable_items() 是全部可打造物品的枚举（key 稳定，后续按物品做
# 自动打造开关时以 key 作为开关键、在 sanbaihuan._is_courtyard_craftable
# 处叠加开关判定即可）。灵宝类装备都在聚灵台打造，未登记物品按
# CRAFT_NAME_PREFIX 前缀兜底（无图标模板，只能直接打造、无法背包预检）。
# 2026-12-15 用户规则：琼浆玉液、猕猴桃也可庭院打造。猕猴桃已登记图标
# 模板（ITEMS.mihoutao craftable=True）；琼浆玉液暂无图标模板，单列
# _CRAFT_EXTRA_ENTRIES（不入 ITEMS——ITEMS 会被给与/背包图标排除路径
# 遍历并默认有模板）：背包预检按无模板跳过直接去打造（游戏侧「已经打造
# 过需要的任务品了」兜底），给与时仍按未登记物品全格悬停读名兜底。
# 后续补到琼浆玉液图标模板时移入 ITEMS 即可。
#
# 2026-12-30 实机完整面板清单（替代此前逐项口头约定）：高级庭院聚灵台
# 「我要打造物品」打造面板固定 6×5 格（前 27 格有物品，第 5 行后 3 格
# 为空），逐格悬停读提示框标题 + 点选读「所需灵气」。下方 COURTYARD_
# CRAFT_ITEMS 是面板原文清单（名称/灵气/行列位置）；具名物品的
# craftable/craft_cost 登记在 ITEMS 条目上，类别/等级/卷号类走
# courtyard_attr_craftable / courtyard_level_craftable / TIANSHU_
# CRAFT_VOLUMES 规则——物品目录 + 本表共同构成「庭院可打造」的单一来源。
# 面板上没有的（如辟邪珠等其余炼妖石的具体石名）不视为可庭院打造。
@dataclass(frozen=True)
class CourtyardCraftDef:
    """庭院聚灵台「打造」面板的一项物品（2026-12-30 实机逐格录入）。"""

    name: str        # 面板提示框标题原文（悬停读到）
    cost: int        # 所需灵气（点击物品格后「所需灵气」行读数）
    row: int         # 面板 6×5 网格行 1..5
    col: int         # 面板网格列 1..6
    aliases: tuple = ()   # 任务文案/物品目录叫法（灵气查询用）
    note: str = ""


COURTYARD_CRAFT_ITEMS = (
    # ---- 第 1 行 ----
    CourtyardCraftDef("11级装备", 3800, 1, 1,
                      ("11-14级装备", "11~14级装备"),
                      "等级装备槽（任务「11~14级装备」）"),
    CourtyardCraftDef("三级不可培养配饰", 400, 1, 2,
                      ("三级佩饰盒子",),
                      "物品目录 sanjipeishihezi（别名同条）"),
    CourtyardCraftDef("千年寒铁", 600, 1, 3),
    CourtyardCraftDef("天外飞石", 2400, 1, 4, ("天外石",)),
    CourtyardCraftDef("天书残卷第一卷", 1000, 1, 5, ("天书残卷一",),
                      "天书残卷卷号 1"),
    CourtyardCraftDef("天书残卷第三卷", 1000, 1, 6, ("天书残卷三",),
                      "天书残卷卷号 3"),
    # ---- 第 2 行 ----
    CourtyardCraftDef("天书残卷第四卷", 1000, 2, 1, ("天书残卷四",),
                      "天书残卷卷号 4"),
    CourtyardCraftDef("天书残卷第五卷", 1000, 2, 2, ("天书残卷五",),
                      "天书残卷卷号 5"),
    CourtyardCraftDef("属性9的炼妖石", 400, 2, 3,
                      ("9-12属性的炼妖石", "属性9-12的炼妖石",
                       "9-12级炼妖石"),
                      "类别炼妖石泛用槽（9-12 属性区间任务）"),
    CourtyardCraftDef("属性13的武帝袍", 3000, 2, 4, ("武帝袍",),
                      "物品目录 wudipao"),
    CourtyardCraftDef("属性13的云罗帐", 3000, 2, 5, ("云罗帐",),
                      "物品目录 yunluozhang"),
    CourtyardCraftDef("属性13的灵犀角", 3000, 2, 6, ("灵犀角",),
                      "物品目录 lingxijiao"),
    # ---- 第 3 行 ----
    CourtyardCraftDef("1级宝宝装备", 1000, 3, 1,
                      ("1-2级宝宝装备", "1级或2级宝宝装备", "一级孩子装备"),
                      "宝宝装备等级槽（任务「1级或2级宝宝装备」）"),
    CourtyardCraftDef("琼浆玉液", 1400, 3, 2, (), "暂无图标模板（附加条目）"),
    CourtyardCraftDef("金丹", 4200, 3, 3, (), "BAG_ITEMS 自动录入条目"),
    CourtyardCraftDef("猕猴桃", 1800, 3, 4),
    CourtyardCraftDef("属性13的忆梦符", 3000, 3, 5, ("忆梦符",),
                      "物品目录 yimengfu"),
    CourtyardCraftDef("内丹精华", 300, 3, 6),
    # ---- 第 4 行 ----
    CourtyardCraftDef("超级变身卡", 2250, 4, 1, (),
                      "类名别名（稀有xx变身卡/属性卡）"),
    CourtyardCraftDef("灵宝天威印", 2400, 4, 2),
    CourtyardCraftDef("灵宝诸天印", 3400, 4, 3),
    CourtyardCraftDef("灵心要诀", 3000, 4, 4, (), "BAG_ITEMS 自动录入条目"),
    CourtyardCraftDef("星梦石", 900, 4, 5),
    CourtyardCraftDef("神之石", 800, 4, 6),
    # ---- 第 5 行（后 3 格为空）----
    CourtyardCraftDef("珍兽丹", 1000, 5, 1),
    CourtyardCraftDef("千年魂石", 4200, 5, 2),
    CourtyardCraftDef("属性13的炼妖石", 2200, 5, 3, ("属性13炼妖石",),
                      "类别炼妖石泛用槽（属性13 任务）"),
)

# 天书残卷：面板只有第一卷/第三卷/第四卷/第五卷（2026-12-30 实机清单，
# 无第二卷）。任务卷号集合与面板卷号无交集（如「天书残卷二或六」）时
# 聚灵台打造不出可交卷号，不算可打造（见 find_craftable）。
TIANSHU_CRAFT_VOLUMES = (1, 3, 4, 5)

# 等级类槽位（2026-12-30 面板）：装备→11级装备、宝宝装备→1级宝宝装备。
COURTYARD_CRAFT_LEVELS = {"装备": 11, "宝宝装备": 1}

# 类别型属性泛用槽（2026-12-30 面板）：炼妖石类别面板槽位属性值 9 / 13
# （「属性9的炼妖石」400 灵气、「属性13的炼妖石」2200 灵气）。
COURTYARD_CRAFT_ATTR_SLOTS = {"炼妖石": (9, 13)}

CRAFT_NAME_PREFIX = "灵宝"
_CRAFT_EXTRA_ENTRIES = (
    ItemDef("qiongjiangyuye", "琼浆玉液", "", BAG,
            "用户 2026-12-15：可庭院打造（暂无图标模板）；2026-12-30 "
            "面板实机：1400 灵气",
            craftable=True, craft_cost=1400),
    # 2026-12-30 面板实机：超级变身卡 2250 灵气。无单一图标模板（背包里
    # 是「稀有xx变身卡/属性卡」，给与仍走 TASK_ALIAS_PATTERNS 类名别名），
    # 不入 ITEMS 防给与/背包图标路径误当有模板条目。
    ItemDef("chaobianshenka", "超级变身卡", "", BAG,
            "2026-12-30 庭院面板实机：2250 灵气（给与走类名别名）",
            craftable=True, craft_cost=2250),
)


def courtyard_level_craftable(category, low, high):
    """等级类任务（「11~14级装备」「1级或2级宝宝装备」）可庭院打造否。

    面板只有「11级装备」「1级宝宝装备」两个等级槽位：任务要求区间须
    包含该档位（11~14→11、1级或2级→1）才打造得出可交物品；区间不含
    槽位（12~14级装备 / 2级宝宝装备）或其它等级类别面板无槽位。
    """
    slot = COURTYARD_CRAFT_LEVELS.get(category or "")
    return slot is not None and int(low) <= slot <= int(high)


def courtyard_attr_craftable(category, low, high):
    """类别型属性任务（「属性13的炼妖石」「9-12属性的炼妖石」）可打造否。

    面板内该类别的属性槽位（炼妖石 9 / 13）落在需求区间 [low, high]
    内才可打造。
    """
    attrs = COURTYARD_CRAFT_ATTR_SLOTS.get(category or "", ())
    return any(int(low) <= a <= int(high) for a in attrs)


def courtyard_craft_cost(text):
    """物品名/任务文案 → 庭院聚灵台所需灵气（未登记/不可打造返回 0）。

    具名可打造条目取 ItemDef.craft_cost（含「属性N的」前缀与天书卷号
    文案）；类别/等级泛用槽按面板清单 COURTYARD_CRAFT_ITEMS 的名称/
    别名子串查表（2026-12-30 实机面板读数）。
    """
    t = text or ""
    if not t:
        return 0
    entry = find_craftable(t)
    if entry is not None and entry.craft_cost:
        return entry.craft_cost
    for cdef in COURTYARD_CRAFT_ITEMS:
        if cdef.name in t or any(a and a in t for a in cdef.aliases):
            return cdef.cost
    return 0


def craftable_items():
    """枚举可在庭院聚灵台打造的物品（ItemDef 列表，登记顺序）。

    含无图标模板的具名可打造条目（_CRAFT_EXTRA_ENTRIES，icon 为空）：
    调用方做图标检索前须判断 icon 是否登记（背包预检跳过）。
    """
    return ([entry for entry in ITEMS.values() if entry.craftable]
            + list(_CRAFT_EXTRA_ENTRIES))


def find_craftable(text):
    """在文本中查找可打造物品（名称/别名），无则 None。

    只匹配 craftable 条目，避免同名不同款的非可打造物品抢命中。
    「属性13的忆梦符」等带属性前缀的文案按子串匹配仍能命中「忆梦符」。
    含无图标模板的具名可打造条目（_CRAFT_EXTRA_ENTRIES，如琼浆玉液）。
    天书残卷按卷号收窄：面板只有卷一/三/四/五（TIANSHU_CRAFT_VOLUMES），
    任务卷号与面板无交集（如「天书残卷二或六」）不算可打造。
    """
    entry = _match_entries(
        [e for e in ITEMS.values() if e.craftable]
        + list(_CRAFT_EXTRA_ENTRIES), text)
    if entry is not None and entry.key == "tianshu":
        vols = task_info.parse_volumes(text or "")
        if vols and not (vols & set(TIANSHU_CRAFT_VOLUMES)):
            return None
    return entry


def is_craftable(name):
    """物品名是否可在庭院聚灵台打造：目录枚举优先，灵宝前缀兜底。"""
    return find_craftable(name) is not None \
        or (name or "").startswith(CRAFT_NAME_PREFIX)
