# -*- coding: utf-8 -*-
"""物品目录（device/items.py）核心完整性：模板真实存在、RGB、登记合法，
庭院聚灵台可打造面板清单（2026-12-30 实机 27 项）与灵气登记一致。"""
from pathlib import Path

from PIL import Image

from src.device import items


def test_item_catalog_entries_and_courtyard_craftable_registry():
    root = Path(__file__).resolve().parent.parent / "res" / "img"
    assert "mihoutao" in items.ITEMS          # 用户 2026-11-26 新增
    assert "yimengfu" in items.ITEMS          # 用户 2026-11-27 新增（属性13）
    assert "pixiezhu" in items.ITEMS          # 用户 2026-11-27 新增（炼妖石·属性13）
    assert "lieyansha" in items.ITEMS
    # 用户 2026-11-27 新增（炼妖石·属性9，300环「9-12属性」区间给与）
    for key in ("canghaizhu", "lantianyu", "lingxijiao",
                "xiaohanding", "yunluozhang", "wudipao"):
        assert key in items.ITEMS
    # 用户 2026-11-27 新增（300环普通给与：天外飞石/内丹精华/千年寒铁/灵宝天威印）
    for key in ("tianwaifeishi", "neidan_jinghua", "qiannianhantie",
                "lingbaotianweiyin"):
        assert key in items.ITEMS
    assert "lingbaozhutianyin" in items.ITEMS  # 用户 2026-11-28 新增（灵宝诸天印）
    assert "sanjipeishihezi" in items.ITEMS    # 用户 2026-11-28 新增（三级配饰盒子）
    assert "shenzhishi" in items.ITEMS         # 用户 2026-11-28 新增（神之石）
    assert "zhenshoudan" in items.ITEMS        # 用户 2026-11-27 新增（含数量角标）
    # 用户 2026-11-27 新增（300环等级类别给与：1级或2级宝宝装备）
    for key in ("zhuangzi", "cubuyi", "muzheng"):
        assert key in items.ITEMS
    for key, entry in items.ITEMS.items():
        assert entry.key == key
        assert entry.name and entry.icon
        assert entry.storage in items.STORAGES
        path = root / entry.icon
        assert path.is_file(), f"{key} 模板缺失: {entry.icon}"
        assert Image.open(path).mode == "RGB", f"{key} 模板必须 RGB"
    # ---- 庭院聚灵台打造面板清单（2026-12-30 实机 27 项，替代口头约定）----
    panel = {c.name: c.cost for c in items.COURTYARD_CRAFT_ITEMS}
    assert len(items.COURTYARD_CRAFT_ITEMS) == 27
    assert len(panel) == 27
    for name in ("11级装备", "三级不可培养配饰", "千年寒铁", "天外飞石",
                 "天书残卷第一卷", "天书残卷第三卷", "天书残卷第四卷",
                 "天书残卷第五卷", "属性9的炼妖石", "属性13的武帝袍",
                 "属性13的云罗帐", "属性13的灵犀角", "1级宝宝装备",
                 "琼浆玉液", "金丹", "猕猴桃", "属性13的忆梦符", "内丹精华",
                 "超级变身卡", "灵宝天威印", "灵宝诸天印", "灵心要诀",
                 "星梦石", "神之石", "珍兽丹", "千年魂石", "属性13的炼妖石"):
        assert panel.get(name, 0) > 0, name
    # 具名面板物品：find_craftable 命中且 craft_cost 与面板一致
    named = {
        "三级不可培养配饰": ("sanjipeishihezi", 400),
        "千年寒铁": ("qiannianhantie", 600),
        "天外飞石": ("tianwaifeishi", 2400),
        "灵宝天威印": ("lingbaotianweiyin", 2400),
        "灵宝诸天印": ("lingbaozhutianyin", 3400),
        "星梦石": ("xingmengshi", 900),
        "神之石": ("shenzhishi", 800),
        "珍兽丹": ("zhenshoudan", 1000),
        "千年魂石": ("qiannianhuns", 4200),
        "内丹精华": ("neidan_jinghua", 300),
        "猕猴桃": ("mihoutao", 1800),
        "属性13的云罗帐": ("yunluozhang", 3000),
        "属性13的武帝袍": ("wudipao", 3000),
        "属性13的灵犀角": ("lingxijiao", 3000),
        "属性13的忆梦符": ("yimengfu", 3000),
        "天书残卷五、七、八或九": ("tianshu", 1000),
        "琼浆玉液": ("qiongjiangyuye", 1400),
        "超级变身卡": ("chaobianshenka", 2250),
        "金丹": (None, 4200),       # BAG_ITEMS 自动录入 key 不固定
        "灵心要诀": (None, 3000),
    }
    for text, (key, cost) in named.items():
        ent = items.find_craftable(text)
        assert ent is not None and ent.craft_cost == cost, text
        if key is not None:
            assert ent.key == key, text
        assert items.courtyard_craft_cost(text) == cost, text
    # 类别/等级/卷号槽位规则
    assert items.courtyard_attr_craftable("炼妖石", 13, 13)
    assert items.courtyard_attr_craftable("炼妖石", 9, 12)
    assert not items.courtyard_attr_craftable("炼妖石", 10, 10)
    assert items.courtyard_level_craftable("装备", 11, 14)
    assert not items.courtyard_level_craftable("装备", 12, 14)
    assert items.courtyard_level_craftable("宝宝装备", 1, 2)
    assert not items.courtyard_level_craftable("宝宝装备", 2, 2)
    assert items.find_craftable("天书残卷一或二").key == "tianshu"
    # 面板无卷二：只要求卷二/六时庭院打造不出可交卷号
    assert items.find_craftable("天书残卷二或六") is None
    # 面板外的具体石名（口头约定遗留）不再视为庭院可打造
    for stone in ("辟邪珠", "烈焰砂", "沧海珠", "蓝田玉", "霄汉鼎"):
        assert items.find_craftable(stone) is None, stone
    # 灵气查询覆盖任务文案形态
    assert items.courtyard_craft_cost("属性13的炼妖石") == 2200
    assert items.courtyard_craft_cost("9-12属性的炼妖石") == 400
    assert items.courtyard_craft_cost("11-14级装备") == 3800
    assert items.courtyard_craft_cost("1-2级宝宝装备") == 1000
    assert items.courtyard_craft_cost("不存在的物品") == 0


def test_find_by_name_accepts_ocr_alias():
    """天外飞石的任务文案偶尔被 OCR 读成「天外石」，别名要能命中。"""
    assert items.find_by_name("快去找到一个天外飞石（7点雅誉）").key \
        == "tianwaifeishi"
    assert items.find_by_name("快去找到一个天外石（7点雅誉）").key \
        == "tianwaifeishi"
    assert items.find_by_name("内丹精华").key == "neidan_jinghua"
    assert items.find_by_name("千年寒铁").key == "qiannianhantie"
    # 灵宝天威印的任务文案被 OCR 实读成「灵宝天成印」，别名要能命中
    assert items.find_by_name("找到一个灵宝天威印").key == "lingbaotianweiyin"
    assert items.find_by_name("找到一个灵宝天成印").key == "lingbaotianweiyin"
    # 三级配饰盒子：任务文案写「三级不可培养配饰/佩饰盒子」，给与面板
    # 悬停提示名是「三级配饰盒子」，三种叫法都要命中同一条登记
    for alias in ("三级不可培养配饰", "三级不可培养佩饰",
                  "三级不可培养盒子", "三级佩饰盒子", "三级配饰盒子"):
        assert items.find_by_name(alias).key == "sanjipeishihezi"
    assert items.find_by_name("完全不存在的物品") is None
    # 灵力打造款「不可培养配饰3」与普通「三级佩饰盒子」图标模板不同
    # （用户 2026-12-24）：给与/悬停匹配正则两种名称都认；300环只有三级，
    # 一级/二级不认（留给 2x 重识别纠正 OCR 误读）。
    acc = items.alias_hover_pattern("三级不可培养配饰")
    assert acc.search("三级佩饰盒子") and acc.search("不可培养配饰3")
    assert not acc.search("二级佩饰盒子")
    assert items.alias_hover_pattern("超级变身卡").search("超级变身卡")
    assert items.alias_hover_pattern("超级变身卡").search("稀有五行属性卡！")
    assert items.alias_catalog_possible("三级不可培养配饰", "不可培养配饰3")
    assert not items.alias_catalog_possible("三级不可培养配饰", "海蓝石")
    # 300环 佩饰盒子 OCR 级别/配佩误读统一归一为三级规范名（用户 2026-12-30）
    for raw in ("二级不可培养佩饰", "二级佩饰盒子", "一级佩饰盒子",
                "三级不可培养佩饰", "三级佩饰盒子", "三级不可培养配子"):
        assert items.normalize_accessory_ocr(raw) == "三级不可培养配饰"
    assert items.normalize_accessory_ocr(
        "三级不可培养配饰（或三级佩饰盒子）") \
        == "三级不可培养配饰（或三级不可培养配饰）"
    assert items.normalize_accessory_ocr("三级装备") == "三级装备"


def test_find_stone_name_recovers_world_float_merge():
    """世界浮名并进物品名（「灵犀楚曲角」）→ 按炼妖石子序列恢复灵犀角。

    2026-12-05 实机：追踪面板半透明 + OCR 区域过宽，世界 NPC 浮名
    「楚曲晚」被并进任务文案，物品名读成「属性13的灵犀楚曲角」。用户
    口径「这种一定是炼妖石」——只在炼妖石名录里找；超长混入/非石名
    一律不猜（宁可走原严格路径，绝不瞎猜给错物品）。
    """
    assert items.find_stone_name("灵犀楚曲角").name == "灵犀角"
    assert items.find_stone_name("灵犀角").name == "灵犀角"
    assert items.find_stone_name("灵犀一二三四角") is None  # 混入 > max_extra
    assert items.find_stone_name("灵犀楚曲") is None        # 读到的不是石名
    assert items.find_stone_name("猕猴桃") is None          # 非炼妖石不猜
    assert items.find_stone_name("") is None
