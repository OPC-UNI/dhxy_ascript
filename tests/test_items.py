# -*- coding: utf-8 -*-
"""物品目录（device/items.py）核心完整性：模板真实存在、RGB、登记合法。"""
from pathlib import Path

from PIL import Image

from src.device import items


def test_item_catalog_entries_valid_and_templates_exist():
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


def test_item_threshold_resolves_by_icon():
    """数量角标模板（摄妖香/珍兽丹）登记专用阈值 0.69，按图标文件名可取。"""
    assert items.item("zhenshoudan").threshold == 0.69
    assert items.item("sheyaoxiang").threshold == 0.69
    assert items.threshold_for_icon("item_zhenshoudan.png") == 0.69
    # 未设置专用阈值的模板返回 0（调用方用默认 0.8/0.85）
    assert items.threshold_for_icon("item_tianwaifeishi.png") == 0.0
    assert items.threshold_for_icon("不存在的模板.png") == 0.0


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


def test_task_alias_super_transform_card_matches_rare_cards():
    """「超级变身卡」是类名：悬停提示「稀有xx变身卡/属性卡」都可交。

    2026-11-29 用户口径：任务文案没有叫「超级变身卡」的具体物品，提示框
    标题是「五叶属性卡」、描述行是「稀有五行属性卡！」。正则须匹配描述行，
    标题行本身（不含「稀有」）不匹配；别名走类名正则而不是 find_by_name。
    """
    assert items.find_by_name("超级变身卡") is None
    pattern = items.alias_hover_pattern("超级变身卡")
    assert pattern is not None
    assert pattern.search("稀有五行属性卡！")
    assert pattern.search("稀有·变身卡")
    assert not pattern.search("五叶属性卡")      # 标题行没有「稀有」
    assert not pattern.search("超级变身卡")       # 任务原文不是悬停提示
    assert items.alias_patterns("找一个超级变身卡") is not None
    assert items.alias_patterns("猕猴桃") is None
    assert items.alias_hover_pattern("猕猴桃") is None


def test_alias_catalog_possible_uses_name_markers():
    """已登记物品名是否仍可能满足类名别名（给与悬停排除，用户 2026-11-30）。

    「海蓝石」名称无「变身卡/属性卡」标记 → 明确不是稀有卡，可跳过悬停；
    「五叶属性卡」仍可能 → 必须悬停读提示框复核。未配置标记的别名不排除。
    """
    assert items.alias_catalog_possible("超级变身卡", "海蓝石") is False
    assert items.alias_catalog_possible("超级变身卡", "五叶属性卡") is True
    assert items.alias_catalog_possible("超级变身卡", "稀有·变身卡") is True
    # 任务文案带前后缀仍按别名键判定
    assert items.alias_catalog_possible("找一个超级变身卡", "海蓝石") is False
    # 非别名/空值：不排除（安全兜底）
    assert items.alias_catalog_possible("猕猴桃", "海蓝石") is True
    assert items.alias_catalog_possible("", "海蓝石") is True


def test_find_all_by_name_returns_every_same_name_entry():
    """按同名取全部条目（给与候选参与定位）。

    忆梦符原 +13/+9 两条同名同图，2026-12-05 统一整格模板后合并为一条
    （编中心区匹配下两份历史素材完全相同）。
    """
    assert [e.key for e in items.find_all_by_name("云罗帐")] == ["yunluozhang"]
    assert {e.key for e in items.find_all_by_name("忆梦符")} == {"yimengfu"}
    assert items.find_all_by_name("炼妖石") == []   # 类别名不是物品名
    assert items.find_all_by_name("") == []


def test_find_similar_name_recovers_one_dropped_char_only():
    """属性给与物品名掉 1 字 → 唯一登记条目；歧义不猜、类别名不命中。

    2026-11-30 实机：追踪 OCR 把「属性13的武帝袍」读成「属性13的武袍」，
    精确查名落空 → 给与掉进全格悬停，真道具给不出去。「武袍」→
    「武帝袍」唯一恢复；「灵宝天印」同时像威/诸天印 → None（不瞎猜）。
    """
    assert items.find_similar_name("武袍").name == "武帝袍"
    assert items.find_similar_name("灵宝天印") is None
    assert items.find_similar_name("炼妖石") is None   # 类别名不是物品名
    assert items.find_similar_name("武") is None       # 太短不猜
    assert items.find_similar_name("武帝袍") is None   # 已精确的名字不参与
    # 错字（等长替换）不走近似恢复：宁可走原兜底，不给错物品
    assert items.find_similar_name("武帝跑") is None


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


def test_bag_auto_entries_can_carry_category():
    """自动录入条目可带类别：五溪散=炼妖石（2026-12-05 实机）。

    类别型给与「属性13的炼妖石」的候选池来自 find_by_category——药草类
    炼妖石（五溪散等）在自动录入表里漏登记 category 时既不在候选模板
    里、又会被模板排除当「非目标」跳过悬停，+13 达标物品永远读不到
    （实机五溪散 +13 未被背包预检发现，白跑一趟庭院）。attr_value 仍
    是采集样本角标值，不参与类别候选过滤。
    """
    entry = items.item("bag_11a3039f")
    assert entry.name == "五溪散"
    assert entry.category == "炼妖石"
    assert entry in items.find_by_category("炼妖石")
    # 样本属性未登记角标值：按属性值过滤的查询不依赖自动条目
    assert entry not in items.find_by_category("炼妖石", 13)


def test_icon_match_crop_is_single_source():
    """模板裁剪参数统一入口：整格条目裁中心区，预裁模板不裁。

    匹配路径禁止再按文件名前缀猜裁剪（2026-12-05 五溪散漏传 crop 教训）。
    2026-12-05 起炼妖石模板也统一为 48x48 整格截图（full_cell）。
    """
    assert items.icon_match_crop("item_bag_11a3039f.png") == \
        items.BAG_CELL_CROP
    assert items.icon_match_crop("item_pixiezhu.png") == items.BAG_CELL_CROP
    assert items.icon_match_crop("item_zhuangzi.png") is None
    assert items.icon_match_crop("不存在的模板.png") is None
    assert items.item("bag_11a3039f").full_cell is True
    assert items.item("pixiezhu").full_cell is True
    assert items.item("zhuangzi").full_cell is False


def test_same_name_icon_variants_listed():
    """同名多图标条目（灵宝天威印橙金/暗红两款印鉴）由 find_all_by_name 取回。

    2026-12-09 实机：两款图标渲染差异大（整图带数量角标 0.68 未命中），
    背包预检/给与按同名条目逐个尝试图标模板；两款都是整格截图，匹配
    统一裁中心图标区（数量角标不影响）。
    """
    entries = items.find_all_by_name("灵宝天威印")
    assert {e.icon for e in entries} == {
        "item_lingbaotianweiyin.png", "item_lingbaotianweiyin_b.png"}
    # 可打造解析仍取主条目（第二款只作图标变体，不进打造枚举）
    assert items.find_craftable("灵宝天威印").key == "lingbaotianweiyin"
    assert "lingbaotianweiyin_b" not in [e.key for e in
                                         items.craftable_items()]
    for e in entries:
        assert items.icon_match_crop(e.icon) == items.BAG_CELL_CROP


def test_find_by_category_gathers_any_candidates():
    """「属性13的炼妖石」类别型给与：按类别+属性值收集候选，任一可交。"""
    hits = items.find_by_category("炼妖石", 13)
    assert {e.key for e in hits} == {"pixiezhu", "lieyansha"}
    assert items.find_by_category("炼妖石", 15) == []
    assert items.find_by_category("", 13) == []


def test_find_by_category_range_includes_bounds():
    """「9-12属性的炼妖石」区间型给与：区间内候选，13 与区间外不参与。"""
    keys = {e.key for e in items.find_by_category_range("炼妖石", 9, 12)}
    assert keys == {"canghaizhu", "lantianyu", "lingxijiao",
                    "xiaohanding", "yimengfu", "yunluozhang", "wudipao"}
    assert {e.key for e in items.find_by_category_range("炼妖石", 13, 13)} == {
        "pixiezhu", "lieyansha"}
    assert items.find_by_category_range("炼妖石", 10, 12) == []
    assert items.find_by_category_range("", 9, 12) == []


def test_craftable_items_enumerated():
    """庭院可打造物品枚举：与 craftable 标记一致，供后续按物品开关控制。

    用户 2026-11-28：给与环接到可打造物品先查背包、缺物才打造；可打造
    物品必须有稳定的 key（后续自动打造开关按 key 存取）。2026-12-15
    用户规则：猕猴桃、琼浆玉液也可庭院打造（琼浆玉液暂无图标模板，
    不入 ITEMS，单列无图标可打造条目）。
    """
    keys = [e.key for e in items.craftable_items()]
    assert keys == ["mihoutao", "yimengfu", "lingbaotianweiyin",
                    "lingbaozhutianyin", "pixiezhu", "lieyansha",
                    "canghaizhu", "lantianyu", "lingxijiao", "xiaohanding",
                    "yunluozhang", "wudipao", "qiongjiangyuye"]
    assert all(e.icon for e in items.craftable_items()
               if e.key != "qiongjiangyuye")
    # 名称/别名命中可打造条目；非可打造物品与灵宝前缀分别处理
    assert items.find_craftable("找到一个灵宝天威印").key == "lingbaotianweiyin"
    assert items.find_craftable("属性13的忆梦符").key == "yimengfu"
    # 用户 2026-11-28：属性13的云罗帐默认也配置庭院打造；其余炼妖石同理
    assert items.find_craftable("属性13的云罗帐").key == "yunluozhang"
    assert items.find_craftable("属性13的武帝袍").key == "wudipao"
    assert items.find_craftable("属性13的辟邪珠").key == "pixiezhu"
    # 2026-12-15 用户：猕猴桃、琼浆玉液可庭院打造
    assert items.find_craftable("找到一个猕猴桃").key == "mihoutao"
    qt = items.find_craftable("找到一个琼浆玉液(6点雅誉)")
    assert qt.key == "qiongjiangyuye" and qt.name == "琼浆玉液"
    assert qt.icon == "" and "qiongjiangyuye" not in items.ITEMS
    assert items.find_craftable("天外飞石") is None
    assert items.is_craftable("灵宝天威印")
    assert items.is_craftable("灵宝某某印")        # 未登记灵宝物品按前缀兜底
    assert items.is_craftable("属性13的云罗帐")
    assert items.is_craftable("属性13的沧海珠")
    assert items.is_craftable("猕猴桃")
    assert items.is_craftable("琼浆玉液")
    assert not items.is_craftable("炼妖石")        # 类别名不是具体物品
    assert not items.is_craftable("天外飞石")


def test_baby_equipment_level_category_candidates():
    """「1级或2级宝宝装备」：登记模板等级均为 1（实机悬停复核）。

    2026-11-29 追加可乐可口背包采集的 6 件召唤兽（孩子）装备（布帽/方巾/
    银簪/草鞋/翎毛扇/白羽扇），用户口径「找到1级或2级宝宝装备的任务中需要」；
    2026-12-04 追加长相思背包采集的粗布裙/麻衣。
    """
    hits = items.find_by_category_range("宝宝装备", 1, 2)
    assert [e.key for e in hits] == [
        "zhuangzi", "cubuyi", "muzheng",
        "bumao", "fangjin", "yinzan", "caoxie", "lingmaoshan",
        "baiyushan", "baoluozheng", "cubuqun", "mayi"]
    assert all(e.attr_value == 1 for e in hits)
    assert items.find_by_category_range("宝宝装备", 3, 4) == []
