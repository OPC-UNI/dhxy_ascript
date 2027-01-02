"""名望任务自动化（山河名望）——第一阶段：人族/魔族/仙族/鬼族领取入口 + 面板领取。

流程（用户 2026-11-10 需求，先实现领取入口，后续流程再补充）：
1. 种族判定（按角色**每天**缓存一次：同一天内跨轮次/跨启动复用，
   不重复打开属性面板；角色可转种族，跨天自动重判）：点击窗口坐标
   (1230,95) 打开人物属性面板（用户标定）→
   匹配竖排标题牌 renwushuxing.png → OCR 标题牌右侧 120px 内的种族
   名称区：出现「男人角色/女人角色」列表文案或人族角色名（男人
   猛壮士/逍遥生/剑侠客/飞剑侠/纯阳子/神秀生，女人 俏千金/英女侠/
   飞燕女/燕山雪/红拂女/玲珑女；不收录单字「人」——魔族「狐美人」
   含「人」）→ 人族；出现「男魔角色/女魔角色」
   列表文案或魔族角色名（男魔
   夺命妖/虎头怪/巨魔王/逆天魔/混天魔/绝影魔，女魔 骨精灵/狐美人/
   小蛮妖/媚灵狐/九尾狐/霜月灵；部分角色名不含「魔」）→ 魔族；
   出现「男仙角色/女仙角色」列表文案或仙族角色名（男仙 智圣仙/神天兵/
   龙战将/武尊神/紫微神/青阳使，女仙 玄剑娥/精灵仙/舞天姬/玄天姬/
   霓裳仙/云中君；部分角色名不含「仙」）→ 仙族；条带文案含「鬼」或
   鬼族角色名（墨衣行/幽梦影/夜溪灵/镜花影/无涯子/祭剑魂/猎魂引/
   南冠客）→ 鬼族（2026-12-07 实机「猎魂引鬼」）。其他种族（龙/神巫）
   暂不识别（后续 TODO）。识别后关闭面板（右键标题牌 → 再点按钮 →
   Esc 三级兜底）。
2. 领取点（种族配置化，见 CLAIM_POINTS）——**小地图快捷领取是唯一
   路线**（用户 2026-11-16 规则：移除开关与旧路线，名望一律走小地图
   快捷领取）：
   - 人族：长安 NPC 瑶姬之魂；魔族：大唐边境 NPC 逆天魔；
     仙族：天宫 NPC 武尊神；鬼族：地府 NPC 谛听（2026-12-07 用户
     规则：打开地府地图点击谛听即可打开领取面板，无「开启山河名望志」
     对话框）。人族与魔族/仙族一致：到达后自动对话框点绿色选项
     「开启山河名望志」打开领取面板（2026-12-30 实机验证）。
   - 打开种族地图小地图（**已在目标地图则直接点位置区域开小地图**，
     否则经世界地图 → 点击种族地图标签）→ 勾选底部「任务」筛选 →
     点击地图上**固定位置**的黄色任务 NPC 名——游戏自动寻路/传送并在
     到达后自动打开对话框，直接点绿色选项「开启山河名望志」；不按坐标
     到达判定、不按 Alt+4 清屏、不做 NPC 模板匹配（模板会被玩家/摊位/
     对话框遮挡）。通用能力（开小地图/任务筛选/点击固定点）已下沉到
     `device/map.py` 的 `minimap_quick_navigate`；本模块只保留种族场景
     的**绝对坐标**标定（CLAIM_POINTS 的 map_filter_pos / map_label_pos
     ——小地图窗口位置固定，2026-11-16 用户规则，不做锚点相对换算）。
     黄字只点一次（重复点击会打断自动寻路），等待上限 120s。
3. 点击黄字后游戏自动打开对话框——【不使用对话框模板门控，直接区域
   OCR】点击绿色选项「开启山河名望志」→ 等待并点击山河名望入口
   （mingwang_shanhemingwang.png）打开任务领取面板。鬼族例外：点击
   谛听后游戏自动寻路，到达即**直接弹出**领取面板（无对话框/选项），
   等待循环同时检测面板锚点，面板出现即成功（2026-12-07 用户规则）。
4. 面板领取（2026-11-10 实机标定）：任务栏锚点
   mingwang_shanhemingwang_maodian.png（面板顶部图标）→ 锚点左下角
   推导 6 张任务卡（3 列 × 2 行、190×154、列距 201/行距 161）→ 逐卡
   OCR 级别（高级/中级/初级）与标题 → 按优先级 高级 > 中级 > 初级
   + 卡片顺序领取已实现任务（魔族：蛟魔复仇/沙海迷踪/蛟魔探秘；仙族：
   五庄封印；两族通用：沙都修罗）：在命中卡内匹配接取按钮
   mingwang_shanhemingwang_jiequ.png 点击领取，确认信号=接取按钮消失
   或任务进入追踪面板。
   沙都修罗（高级，2026-11-10 用户流程）：跟踪面板文案包含「根据三张
   蟠桃园残像所示位置」时触发搜索链——不在蟠桃园则由坐标寻路自动经
   世界地图进入 → 依次寻路固定搜索点（SHADU_WAYPOINTS），每点到达
   后先查 NPC 本体模板 mingwang_shaduxiuluo（阈值 0.75，命中直接点
   模板中心），未命中再 OCR 世界区域找「沙都修罗」文案（按动态面板
   矩形排除追踪面板同名文案，世界区全宽两段 OCR）→ 找到点击文案上方
   40px；点击短时无响应（人物未起步、无战斗/对话，距离过远直接点
   NPC 无效）则右键点 NPC 侧向 90px 走近后重新定位再点（2026-12-31
   实机）；固定点本轮全部扫完未找到则清空已扫记录、下一轮继续循环
   搜索（2026-12-31 用户：全图巡查意义不大，去掉网格巡查），见
   mingwang_shadu._shadu_click_and_verify / _shadu_search_npc。
   五庄封印（仙族，2026-11-10 用户规则 + 2026-11-17 动态元素）：
   追踪面板出现两个「X藏之位」绿字链接（五行任选两个：金/木/水/火/土，
   实机已见 金+土、水+火、火+木），点第一个；到达目的地（位置连续
   稳定，复用五倍显形镜的坐标稳定判定）后打开背包任务储物格（与
   修罗回城符同格）右键使用唤风符（mingwang_huanfengfu）。用符后
   当前链接由亮绿变红（可能立刻、也可能战斗结束后变红）或坐标
   离开五庄观即该点完成，改点另一个未完成的（按颜色选，完成顺序
   不固定）；两个点都完成后只等任务整体从追踪面板消失（follow 判定
   完成；不做战斗判定，战斗由 battle 线程托管）。封印点元素从追踪
   文案动态解析（旧版写死火/木，实机轮到金/土时颜色判定落空、空转
   到超时——2026-11-17 教训）。
   灵力镐（魔族，2026-11-10 用户规则）：任务追踪出现「前往大唐边境，
   使用灵力镐」→ 点击任务追踪绿色文案**蕴灵石头**（不可点「灵力镐」，
   那是物品说明）自动寻路（须先见位移才允许后续步骤，防在领取点
   原地用镐打空）→ 到达目的
   地（位置连续稳定且在目标地图）后打开背包任务储物格（与唤风符同
   格）右键使用灵力镐（mingwang_lingligao）→ 用镐后出现「开采石头」
   小游戏窗口（kaicaishitou 模板）→ 复用破除封印/钓鱼同款闭环
   pochufengyin.play_pochufengyin（**长按运输 + 点按维持**：长按推过
   带上缘 → 松手回落 → 回 C 后点按保持在 [L,R]）；小游戏结束后的
   任务推进由 follow 继续跟踪，触发词消失即状态复位。
   传音石（魔王重聚，2026-11-11 初始规则 + 2026-11-15 实机全流程）：
   任务追踪出现「使用传音石找到魔王和魔王护卫的位置，并在他附近使用
   传音石」→ 任务储物格右键使用传音石 → 寻人引导（读中央提示找图/
   按方向收敛、近身触发魔王护卫战斗）由小游戏模块
   minigames/mowangchongju.py 实现，任务侧只注入道具使用与共享帧；
   战后追踪变为「请将传音石交给魔王三大王」→ 任务追踪引擎通用绿字
   点击寻路 → 对话选项「这是牛魔王遣我送来的传音石。」（DIALOG_OPTION
   _MAP）→ 收尾台词 → 任务完成。
   天宫奇遇（2026-11-14 用户规则）：任务追踪出现「前往老君丹房门口，
   使用偷丹葫芦。」→ 点击追踪绿字**老君丹房门口**自动寻路（「偷丹
   葫芦」是物品说明链接，不得点击）→ 到达天宫 (13,99)（用户指定
   1px 容差）→ 打开背包任务储物格右键使用偷丹葫芦
   （mingwang_toudanhulu）→ 出现「魔取仙丹」小游戏窗口：点「观看」
   记录 4 个封印小葫芦的亮起顺序 → 点「确认」进入输入阶段 → 按序
   点击 4 个葫芦 → 再点「确认」提交解封；成功后进入战斗（战斗由
   follow_task/battle 线程托管，任务追踪消失即完成）。小游戏闭环见
   minigames/moqushendan.py（2026-11-14 实机探针标定并验证通过）。
   蛟魔复仇暗雷战斗（2026-11-11 用户规则）：任务追踪文案含「暗雷战斗」
   （如「仙族兵士逃窜而去，请在女儿村仔细搜查……（暗雷战斗）」）时，
   点击追踪绿字自动寻路到文案中的地图（「请在<地图>仔细搜查」解析）；
   脚本按 1s 限频识别左上角位置地名，到达目标地图后调用飞行驭器降落
   （zuoqi.ensure_landed，降落后关面板防遮挡）→ 等待暗雷遭遇战斗
   （战斗由 follow_task/battle 线程托管，不做特殊处理）。已降落状态
   保持到目标地图变化（多段搜查换图重新降落）或触发词连续缺失复位。
   星魂归位（仙族，2026-11-17 实机全流程）：追踪「看看天庭的星官X遇到
   什么麻烦了。」→ 引擎点「星官X」链接寻路 → 对话选「是武尊神遣我过来
   帮忙的。」（DIALOG_OPTION_MAP）→ 传送四象禁地 → 找场景中「X之星魂」
   石柱（位置随机）点标签寻路、点石柱、选「催动法力，让星魂跟随自己
   移动。」→ 点追踪「X之星宿石」链接寻路 → 选「星魂归位！」→ 点
   「四象禁地」回中心，重复六个（顺序无要求）；六个归位后任务自动完成。
   执行闭环见 minigames/xinghun.py（任务侧只注入共享帧与复位）。
   三尸为乱（鬼族，2026-12-28 实机全流程）：领取后阴律司判官开场
   「居然又有人在凡间肆意使用三尸法术」→ 选「谛听大人派我过来帮忙。」
   → 无选项台词「少侠来的正好…」点屏推进 → 追踪「请前往诡异墓碑，
   消灭其中的诡异尸虫。」点绿字自动寻路（阎王殿→火云戈壁→平顶山，
   到平顶山(10,127)）→ 墓碑对话「陈旧的墓碑」→ 选「给他拽出来！」
   →「鬼手寻踪」小游戏（观看演示记 4 个尸虫显现顺序→按序点击墓碑上
   4 个位置→确认；实现见 minigames/mingwang_guishou.py）→ 弹「少侠
   按照诡异尸虫行动的轨迹，抓出了诡异尸虫！」进入战斗（2 只诡尸虫，
   battle 线程托管）→ 战斗胜利任务完成（今日已完成 +1，卡槽换新任务）。
   正邪可判（鬼族，2026-12-28 实机全流程）：领取后追踪「<NPC>正在
   请求少侠的帮助」点绿字寻路到 NPC（长寿村外等处）→ 对话「竟然有人
   偷袭我…」选「谛听大人派我来帮您。」→ 无选项台词「咳咳，虽然我是
   被偷袭…」点屏推进 → 追踪「使用追踪符找到偷袭者的位置，并在他附近
   使用追踪符。」（任务储物格右键追踪符；提示「追踪符有所感应…
   而在<地图>地图」跨图 / 方向+距离四档小地图移动，引擎复用
    mowangchongju.handle(profiles=...) 与 mingwang_zhengxie.ZX_PROFILE）
   → 近身后追踪变「恭喜少侠成功找到偷袭者，击败他…」点绿字「偷袭者」
   → 战斗（诡秘修罗/莫州修罗/修罗侍从，battle 线程托管）→ 战斗胜利
   弹出剧情台词后任务完成（今日已完成 +1）。
   织云布雾（仙族，2026-12-30 实机全流程）：领取后武尊神「那你便去看看
   天庭的织云女仙遇到什么麻烦了。」→ 追踪点绿字「织云女仙」自动寻路到
   天宫 → 对话选「武尊神遣我过来帮忙一下。」→ 追踪「进入蟠桃园后，使用
   背包中的织云小舟，再使用天庭彩云在（…）处布下云雾」→ 逐个点待布
   坐标链接（亮绿下划线；已布点变红）寻路到蟠桃园坐标 → 任务储物格
   依次右键织云小舟 + 天庭彩云 → 三处布完「已布好全部云雾了~」任务
   完成。状态机见 minigames/mingwang_zhiyun.py。
   地狱永镇（鬼族，2026-12-30 实机全流程）：领取后追踪「马面遇到一些
   麻烦了，少侠可否助上一臂之力？」点绿字「马面」自动寻路（地府 →
   地狱迷宫四层(6,19)）→ 马面对话选「谛听大人派我来帮您。」→ 拿狱守令
   → 台词「麻烦少侠拿上这枚狱守令，加固地狱迷宫一层（22，5）、地狱
   迷宫一层（19，7）的封印。」（正文内嵌绿色链接，只点白色正文行推进）
   → 追踪「前往地狱迷宫一层(22,5)、地狱迷宫一层(19,7)，使用狱守令，
   修补地狱的封印。」点坐标链接下划线寻路到地狱迷宫一层 → 任务储物格
   右键狱守令（第 1 次触发暗雷战斗 → 战后剧情对话 → 再右键一次加固
   生效）→ 封印加固成功对话/奖励 → 任务完成。状态机与特殊对话处理见
   minigames/mingwang_diyu.py。
   取人参果（仙族，2026-12-30 实机全流程）：领取后追踪「看看五庄观的
   清风遇到什么麻烦了。」点绿字「清风」自动寻路到五庄观 → 对话选
   「武尊神遣我过来帮忙一下。」→ 追踪「点击人参果树，催动法力将奇怪
   的人参果摇下来。」点绿字「人参果树」自动寻路到人参果园 → 人参果树
   对话选「开始打坐催动法力。」→ 「摇落人参果」长按小游戏（长按保持
   游标在目标区间 10 秒，失败自动关面板重走，见
   minigames/mingwang_renshenguo.py）→ 摇落成功任务完成。
   不灭明灯（鬼族，2026-12-30 实机全流程）：领取后追踪「兰若寺大师姐
   正在请求少侠帮助，请少侠前往助之。」点绿字「兰若寺大师姐」自动寻路
   到兰若寺 → 对话选「谛听大人派我前来帮忙。」→ 无选项台词点屏推进 →
   追踪「前往地下鬼岛处，汲取东方鬼水和南方鬼水。」点绿字「地下鬼岛」
   自动寻路（重放对话只点白字行「这方寸水壶便有用了。」关闭）→ 到达
   地下鬼岛后中央提示「现在X方鬼水过来了！」（按 东方→南方→西方→
   北方 轮换，每次停留 15s）→ 仅对追踪状态未集满的方位（实测默认
   东方 2 份、南方 1 份）点 NPC 浮名「X方鬼水」→ 对话点「汲取X方鬼水。」
   → 计数 +1；全部集满即任务完成（奖励飘字 + 无选项台词，追踪面板消失）。
   状态机见 minigames/mingwang_mingdeng.py。
   钓者丹心（人族，2026-12-30 实机全流程）：看板接取后瑶姬之魂台词
   「少侠可前去女儿村，看看翠花遇到什么麻烦了。」→ 追踪点绿字「翠花」
   自动寻路（长安经驿站传送到女儿村）→ 翠花对话选「是瑶姬大人遣我过来
   帮忙的。」→ 无选项台词（内嵌绿字 姜小丫/莲星草）点文字行推进 →
   追踪「找到姜小丫，讨要几株莲星草。」点绿字「姜小丫」（「莲星草」是
   物品说明链接严禁点击）自动寻路到姜小丫 → 对话选「看我的吧！」→
   「钓鱼」长按小游戏（复用玄枢钓鱼/客栈愿者上钩同款窗口与
   pochufengyin hold_catch 闭环，失败重走，见
   minigames/mingwang_diaozhe.py）→ 钓鱼成功即任务完成。
   祸世妖姬（人族，2026-12-31 实机全流程）：看板接取后瑶姬之魂台词
   「方寸山的菩提祖师预知到了一些事情，去看看有什么能帮忙的吧。」
   → 追踪点绿字「菩提祖师」自动寻路到方寸大殿 → 菩提祖师两屏三选项
   对话依次选「过来瞧瞧菩提祖师有什么需要帮忙的？」（DIALOG_OPTION_MAP）
   与「是瑶姬大人遣我过来帮忙的」→ 无选项台词「那便请少侠去四处巡逻
   一番，捉拿1只小罗刹鬼姬吧！」点屏推进 → 追踪「到长寿村外(39，13)
   猎杀1只小罗刹鬼姬。」点坐标链接自动寻路到目标坐标 → 飞行驭器降落
   → 点地面走位催发暗雷（2×小罗刹鬼姬 + 逃逸的妖魔，battle 线程托管）
   → 战后角色自白「这下可以向菩提祖师复命了！」→ 追踪面板消失 = 任务
   完成。状态机见 minigames/mingwang_huoshi.py。
   受刑星官（仙族，2026-12-31 实机全流程）：看板接取后武尊神台词
   「昴日星君为保护天牢白虎七宿日夜操劳，你去看看能帮他什么忙吧。」
   → 追踪点绿字「昴日星君」自动寻路到天宫 → 昴日星君三选项对话选
   「武尊神遣我过来帮忙一下。」→ 无选项台词「大家都是守护白虎天牢的
   星君…代为检查六位星官是否有异常之举。」点屏推进 → 追踪「在天牢里
   找到娄金狗、胃土雉、昴日鸡、毕月乌、觜火猴、参水猿，查看他们是否有
   异常之举。」（六个星官名都是亮绿下划线链接）→ 逐个点星官链接自动
   寻路到天牢对应星官：进入战斗 = 找对（失去理智的星官：2×堕魔仙 +
   失去理智的星官，battle 线程托管）；只弹对话框未进战斗 = 普通星官
   （无绿字选项纯台词，点屏关闭后换下一个星官链接）→ 战斗结束后任务
   追踪消失即完成。状态机见 minigames/mingwang_shouxing.py。
   紊乱兽元（魔族，2026-12-31/2027-01-01 实机）：看板接取后逆天魔台词
   「少侠可前往盘丝洞，看看盘丝娘娘有啥需要帮忙的。」→ 追踪点绿字
   「盘丝娘娘」自动寻路到盘丝洞 → 盘丝娘娘两屏三选项对话选「<山河
   名望>」与「是逆天魔遣我过来帮忙的。」→ 无选项台词「少侠的本事，
   我自然是信的过的…」点屏推进 → 追踪「请少侠前往狮驼岭(100,38)处，
   进入战斗后使用化兽珠驱除紊乱兽元。」（坐标是亮绿下划线链接，
   「化兽珠」是纯绿字物品说明禁止点击）→ 点坐标链接自动寻路到
   狮驼岭[100,38] → 到达时紊乱兽元被人物挡住看不到：状态机 OCR 世界
   区找黄字「紊乱兽元」标签点击（看不到则右击地面走开一步再找）→
   对话「和我一起，获取无穷的力量吧」选「接受净化吧！」→ 净化战斗
   （battle 线程按注入计划 run_wenluan_battle 接管：道具→右键化兽珠→
   点紊乱兽元十字净化→召唤兽防御；一/二/三紊乱兽元需 1/2/3 次命中，
   倒地不消失不用再管，第 10 回合必败，最少回合计 3 回合清完）→
   胜后任务完成；战败点屏后回到找紊乱兽元再战。状态机与战斗计划见
   minigames/mingwang_wenluan.py。
   兰若灯火（初级，2027-01-01 实机全流程）：看板接取后谛听台词「请少侠
   前去协助兰若寺大师姐。」点屏推进 → 追踪点绿字「兰若寺大师姐」自动
   寻路到兰若寺(84,54) → 三选项对话「库存的灯笼都发霉了…」选「谛听大人
   派我过来帮忙。」→ 两屏无选项台词点屏推进 → 追踪「协助兰若寺大师姐
   清理灯笼，至少需要清理3个灯笼哦。」点绿字 → 两选项对话「少侠可以
   开始清理灯笼了吗。」选「我已经准备好了」（点击后 arm 小游戏面板检测）
   → 「清理灯笼」记忆霉污小游戏（minigames/mingwang_lanruo.py 以
   memory_dots 记忆点引擎 + 干净灯笼参考帧差分检测霉污：3 处霉污记忆
   3 秒 → 15 秒内逐点点两下「浮现→净化」→ 下一批，清完 3 批即成功
   「这批库存的灯笼都清理成功了，多谢少侠了。」任务完成；任一批超时
   失败弹「呃，好像清理的不是很干净。」点屏关闭后点追踪绿字重开一局）。
   清藤苏生（初级，2027-01-01 实机全流程）：看板接取后沧浪君台词
   「蓬莱掌门似乎遇上了麻烦，快去看看吧。」点屏推进（与追踪文案同文，
   不得进 skip 表）→ 追踪点绿字「蓬莱掌门」自动寻路（驿站传送到 蓬莱·
   瀛洲(85,64)，扣 400 两路费）→ 蓬莱掌门两屏三选项对话依次选「<山河
   名望>」与「发生何事？」→ 五屏无选项台词点屏推进 → 追踪「前往灵泉
   之下，使用背包中的空玉瓶接取灵泉吧。」（「灵泉之下」亮绿下划线链接，
   「空玉瓶」纯绿字物品链接严禁点击，green_picker 只点「灵泉之下」）→
   点「灵泉之下」自动寻路到 瀛洲(145,48) → 任务储物格右键空玉瓶接取
   灵泉（用后关背包）→ 追踪「既已接取灵泉，即刻便去浇灌龙首木枯藤吧。」
   点绿字「枯藤」自动寻路到 (29,19) 枯藤处 → 两选项对话「一根枯黄的
   藤蔓，看上去毫无生机。」选「将灵泉倾倒其上」→ 提示「恭喜少侠成功令
   龙首清藤恢复生机。」+ 奖励飘字，追踪消失任务完成。状态机见
   minigames/mingwang_qingteng.py。
   药园虫患（初级，2027-01-01 实机全流程）：看板接取后瑶姬之魂台词
   「女儿村的菖小蒲似乎遇到了些麻烦，去看看有什么可以帮忙的吧。」点屏
   推进 → 追踪点绿字「菖小蒲」自动寻路到 女儿村(238,51) → 三选项对话
   选「是瑶姬大人遣我过来帮忙的。」→ 无选项交代玩法台词点屏推进 →
   追踪「帮菖小蒲消灭毒虫」点绿字「菖小蒲」→ 两选项对话「请少侠帮忙
   消灭毒虫吧！」选「开始吧！」→ 「拍毒虫」小游戏（与客栈药圃除害同款，
   直接复用 minigames/duchong.play：只拍幼年/成年/彩翼毒虫，银翼蜻蜓和
   七星虫不拍；一局达标直接弹完成对话「多谢少侠帮忙，这下药园的药草
   都能健康成长了！」）→ 任务完成。入口见 minigames/mingwang_yaoyuan.py。
   魔窟练兵（魔族·中级，2027-01-02 实机全流程操作通关并标定）：看板接取后
   逆天魔台词「去看看魔王寨的牛魔王有啥需要帮忙的。」点屏推进 → 追踪点绿字
   「牛魔王」自动寻路到 魔王寨(75,42) → 牛魔王三屏对话依次选「<山河名望>」
   「是逆天魔遣我过来帮忙的。」「看我的吧！」→ 传送到 大唐边境(447,156) 弹出
   「魔王军点兵」面板：点「开始」→ 听牛魔王每 ~3.1s 喊一招（气泡实时 OCR：
   勇猛直前，无所畏惧=攻击 / 无敌牛皮、坚韧不破=防御 / 紊乱兽元之法，尽在
   掌握=施法）→ 提示气泡「请少侠按照俺演示招式顺序依次演练一遍。」后按顺序
   逐个点击动作图标（每步 6s 倒计时「剩余N秒」，点错/超时立刻「失败」，点
   「重新开始」重来）→ 全部点对状态行变「成功」→ 面板自动关闭、追踪消失 =
   任务完成；**任务追踪中任务消失后不再继续操作窗口**。状态机与面板/气泡
   标定见 minigames/mingwang_moku.py。
5. 领取后（用户 2026-11-10 规则）：接取后出现对话框——对话框模板
   门控命中则点屏幕中间关闭；任务追踪出现「山河名望」→ 复用
   workflows.follow.follow_task 跟踪到任务完成（每轮点击追踪绿字推进）。
   任务执行对话按 DIALOG_OPTION_MAP 处理（对话框文案 → 绿色选项，
   可配置多个候选选项按顺序尝试），如「黑水河深，不如蛟魔之心。」→
   「逆天魔大将派我前来」/「<山河名望>」；无绿字选项的多屏剧情台词
   按 DIALOG_SKIP_TEXTS 处理（文案 → 连点屏幕中间次数，同玄枢轶闻
   skip_texts；未收录的由剧情兜底 1 次/秒推进）。
   沙海迷踪：入口对话「少侠准备好清理地图了吗？」→「我已经准备好了」
   后，armed 窗口内识别「开始」按钮 mingwang_chenjiuditu_kaishi 点击
   进入「记住混沌」小游戏（2026-11-11 补全）：地图卷轴出现深黑墨团时
   跨轮询记录坐标，底部提示切换为含「显形」的点击阶段后，逐个坐标
   点两下净化（第一下显形 → 间隔 0.2s 第二下净化；两下被吞时补点），
   循环到弹窗关闭/倒计时耗尽/结算文字；详细流程见 play_shahai_miyong。
   净化水晶丛林：入口对话「糟糕，水晶丛林竟真被混沌缠上了，得赶快
   净化这些混沌！」→「马上净化水晶丛林上的混沌。」后，armed 窗口内
   识别「开始」按钮 mingwang_qingxishuijing_kaishi 点击进入战斗，
   战斗结束即任务完成（入口「开始」按钮模子同沙海迷踪）。
   蛟魔探秘：入口对话「老头子我最喜欢的，就是在这里钓鱼了~」→
   「请将鱼竿借我一用！」后，armed 窗口内识别窗口标题
   mingwang_diaochushuizhongguaiwu 并复用共享闭环
   pochufengyin.play_pochufengyin（点击冲刺连点模式：单次点击推进小，
   须高频率连点才能到达目标带；填充条停手会自动回退，进带后持续
   补点维持到窗口结束），标题消失即小游戏结束。**失败重试**（用户
   2026-11-17 规则）：小游戏循环检测到「游戏失败」提前返回失败，失败
   结果面板（标题仍在、不自动关闭）由 _maybe_retry_diaoyu_fail 看门狗
   点右上角 X 关闭 → 点任务追踪绿色链接重走一遍（与 follow 引擎同款
   track_task），入口对话/选项重新触发钓鱼；连续失败
   DIAOYU_FAIL_RETRY_MAX 次后停止自动重试并告警。
6. 主循环（同玄枢轶闻）：完成一轮后回去领取下一轮，直到次数上限/
   每日次数已满/任务栏无当前已实现任务/**今日任务全部完成**（点击
   接取后出现「今日还请多加歇息，明日再来吧」→ 关闭山河名望面板后
   结束，2026-11-15 用户规则）；启动时追踪已有任务则跳过领取直接
   续跑。返程由领取寻路（世界地图/小地图）兜底。
   **任务刷新（用户 2026-11-21 规则）**：任务栏没有已实现任务时不再
   直接结束——逐卡点击卡片右上角刷新按钮（每次只重掷该卡）并重新
   识别，出现已实现任务即领取；每角色每天最多刷新 3 次（面板顶部
   「任务已刷新：X/3」权威计数）。刷新用尽仍无已实现任务 → 当天
   记「无支持任务」，下次任务启动直接跳过名望领取（即使未完成配置
   次数）；若刷新后出现过已实现任务并完成，下一轮照常领取（完成后
   卡槽换新任务，可能仍是已实现的）。
"""

import difflib
import re
import time

import numpy as np

from ascript.windows.hardware.keyboard import Keyboard

from ..core.app_utils import log, human_click, norm_text
from ..core import app_utils
from ..core import debug_overlay
from ..core.settings import load_task_counts
from ..device import map as game_map
from ..device.map import bgr_frame as _bgr_frame
from ..device import task_tracker
from ..device.battle import (is_in_battle, is_in_battle_frame,
                             watch_in_battle as battle_watch_in_battle)
from ..device.dialog_common import (_click_green_option_once,
                                    _dialog_text_present,
                                    clear_blocking_dialog,
                                    dialog_frame_score,
                                    close_scene_panels,
                                    green_option_row_present,
                                    StoryDialogDismisser,
                                    DIALOG_FRAME_THRESHOLD)
# 名望具体子任务的状态机/小游戏闭环在 minigames/mingwang_*.py（2026-12-20）：
# 模板名、时序常量、内部状态归小游戏模块，本任务文件只负责编排与触发。
from ..minigames import (mingwang_diaoyu as diaoyu,
                         mingwang_diaozhe as diaozhe,
                         mingwang_diyu as diyu,
                         mingwang_guishou as guishou,
                         mingwang_huoshi as huoshi,
                         mingwang_jiamo as jiamo,
                         mingwang_lanruo as lanruo,
                         mingwang_lingligao as lingligao,
                         mingwang_moku as moku,
                         mingwang_qingteng as qingteng,
                         mingwang_mingdeng as mingdeng,
                         mingwang_renshenguo as renshenguo,
                         mingwang_shadu as shadu,
                         mingwang_shahai as shahai,
                         mingwang_shouxing as shouxing,
                         mingwang_tiangong as tiangong,
                         mingwang_wenluan as wenluan,
                         mingwang_wuzhuang as wuzhuang,
                         mingwang_yaoyuan as yaoyuan,
                         mingwang_zhengxie as zhengxie,
                         mingwang_zhiyun as zhiyun)
from ..minigames.mingwang_common import (TASK_MODE, TASK_TITLE, _seal_frame,
                                         _seal_sig)
from ..minigames.mingwang_diaoyu import _arm_mingwang_diaoyu_check
from ..minigames.mingwang_diaozhe import _arm_diaozhe_check
from ..minigames.mingwang_renshenguo import _arm_renshenguo_check
from ..minigames.mingwang_shahai import (_arm_qingxi_start,
                                         _arm_shahai_start,
                                         QINGXI_DIALOG_TEXT,
                                         SHAHAI_DIALOG_TEXT)
from ..minigames import mowangchongju as _mowang_minigame
from ..minigames import xinghun as _xinghun_minigame
from ..workflows.follow import follow_task


# ============================== 种族判定 ==============================

# ---- 种族判定（人物属性面板） ----
ATTR_PANEL_BTN_POS = (1230, 95)        # 打开人物属性面板的按钮（用户标定）
RENWUSHUXING_ICON = "renwushuxing.png"  # 人物属性竖排标题牌（用户素材 16.png，32x178）
ATTR_TEMPLATE_THRESHOLD = 0.8          # 标题牌匹配阈值（静态面板，实测待校准）
ATTR_BTN_EXCLUDE_PX = 80               # 打开按钮区域排除半径（标题牌与按钮同图形的误匹配防护）
ATTR_OPEN_TIMEOUT = 5.0                # 点击按钮后等待面板打开的时限（秒）
ATTR_CLOSE_TIMEOUT = 2.0               # 每种关闭方式后等待面板消失的时限（秒）
RACE_STRIP_WIDTH = 120                 # 标题牌右侧种族名称区宽度（用户规则）
RACE_STRIP_Y_PAD = 20                  # 条带上下扩边（角色列表可能高于标题牌）
RACE_OCR_MIN_SCORE = 0.55              # 区域 OCR 行置信度下限（同各任务模块）
RACE_MAX_ATTEMPTS = 2                  # 种族判定失败（面板/OCR 瞬态）重试次数
# 种族关键词（文案内出现任一词即计一票）：魔族角色列表含「男魔角色/女魔
# 角色/逆天魔/混天魔/绝影魔」等；仙族列表含「女仙角色/精灵仙/霓裳仙」等。
# 条带内同时出现两族字样（OCR 噪声/界面混排）视为无法判定。
# 2026-11-10 实机：条带 OCR 实际读到的是角色自身信息（如「逆天魔魔」+
# 等级/气血），角色名即图3/图4 列表中的一项。人、魔、仙、鬼四族完整
# 角色名单均收录（用户 2026-12-07 提供）：男人 猛壮士/逍遥生/剑侠客/
# 飞剑侠/纯阳子/神秀生，女人 俏千金/英女侠/飞燕女/燕山雪/红拂女/玲珑女
# ——人族**不收录单字「人」**（魔族角色「狐美人」含「人」，会误计人族
# 票造成平票）；男魔 夺命妖/虎头怪/巨魔王/逆天魔/
# 混天魔/绝影魔，女魔 骨精灵/狐美人/小蛮妖/媚灵狐/九尾狐/霜月灵——部分
# 角色名不含「魔」。仙族部分角色名不含「仙」
# （神天兵/龙战将/紫微神/青阳使/武尊神/舞天姬/玄天姬/云中君），**必须
# 按角色名单补关键词**，否则仙族账号读不出种族（2026-11-10 用户新增
# 仙族时确认；2026-12-07 用户提供完整列表）：男仙 智圣仙/神天兵/龙战将/
# 武尊神/紫微神/青阳使，女仙 玄剑娥/精灵仙/舞天姬/玄天姬/霓裳仙/云中君。
# 2026-12-07 实机（鬼族账号「猎魂引鬼」）：条带 OCR 文案
# ['猎魂引鬼','等级飞升200级','气血6511636']——角色名「猎魂引」后带
# 种族字「鬼」（与「逆天魔魔」「紫微神仙」同构），故鬼族以「鬼」判定；
# 角色名本身也全部收录（用户 2026-12-07 提供鬼族角色列表：女鬼
# 墨衣行/幽梦影/夜溪灵/镜花影，男鬼 无涯子/祭剑魂/猎魂引/南冠客），
# 防止某帧种族字未被读出。
RACE_KEYWORDS = {
    # 人族无单字兜底（「狐美人」等魔族角色含「人」，见上方说明）
    "人族": ("人族", "猛壮士", "逍遥生", "剑侠客", "飞剑侠", "纯阳子",
             "神秀生", "俏千金", "英女侠", "飞燕女", "燕山雪", "红拂女",
             "玲珑女"),
    "魔族": ("魔", "夺命妖", "虎头怪", "巨魔王", "逆天魔", "混天魔",
             "绝影魔", "骨精灵", "狐美人", "小蛮妖", "媚灵狐", "九尾狐",
             "霜月灵"),
    "仙族": ("仙", "智圣仙", "神天兵", "龙战将", "武尊神", "紫微神",
             "青阳使", "玄剑娥", "精灵仙", "舞天姬", "玄天姬", "霓裳仙",
             "云中君"),
    "鬼族": ("鬼", "墨衣行", "幽梦影", "夜溪灵", "镜花影",
             "无涯子", "祭剑魂", "猎魂引", "南冠客"),
}
# 种族判定缓存（角色维度持久化，**每天一次**）：同一天内跨轮次/跨启动
# 复用、不再重复打开人物属性面板（2026-11-10 用户反馈：完成一轮后返回
# 领取前又重判种族）；角色可能转种族，跨天自动重判（用户 2026-11-10
# 规则）。诊断页重判成功会覆盖当天缓存，可作手动刷新。
RACE_CACHE_KEY = "mingwang_race"



def _find_attr_rect(bgr):
    """定位人物属性标题牌，返回匹配框 (l, t, r, b)；未命中返回 None。

    标题牌与右上打开按钮可能是同图形：优先取按钮区域（
    ATTR_PANEL_BTN_POS ± ATTR_BTN_EXCLUDE_PX）之外的候选，避免面板
    未打开时把按钮当标题牌（接着按「右侧 120px」会读到窗口边缘）；
    全部候选都在按钮区域时才退回最高分候选。
    """
    size = game_map.template_size(RENWUSHUXING_ICON)
    if size is None:
        return None
    w, h = size
    matches = game_map.match_frame_all(bgr, RENWUSHUXING_ICON,
                                       threshold=ATTR_TEMPLATE_THRESHOLD)
    if not matches:
        return None
    chosen = None
    for _score, cx, cy in matches:  # 按分数降序
        if (abs(cx - ATTR_PANEL_BTN_POS[0]) <= ATTR_BTN_EXCLUDE_PX
                and abs(cy - ATTR_PANEL_BTN_POS[1]) <= ATTR_BTN_EXCLUDE_PX):
            continue
        chosen = (cx, cy)
        break
    if chosen is None:
        chosen = (matches[0][1], matches[0][2])
    cx, cy = int(chosen[0]), int(chosen[1])
    l, t = cx - w // 2, cy - h // 2
    return l, t, l + w, t + h


def _attr_panel_rect(win):
    """当前帧匹配人物属性标题牌，返回匹配框或 None（同时返回帧/BGR）。"""
    img = win.capture(force_activate=False)
    if img is None:
        return None, None, None
    bgr = _bgr_frame(img)
    return _find_attr_rect(bgr), img, bgr


def _wait_attr_panel(win, timeout=ATTR_OPEN_TIMEOUT):
    """确保人物属性面板打开，返回标题牌匹配框；失败返回 None。

    面板可能已打开（上轮残留）——先查一帧，未命中才点击按钮（避免
    切换式按钮把已打开的面板关掉）。
    """
    rect, _img, _bgr = _attr_panel_rect(win)
    if rect is not None:
        log("[名望] 人物属性面板已打开，跳过按钮点击", "INFO")
        return rect
    human_click(win, ATTR_PANEL_BTN_POS[0], ATTR_PANEL_BTN_POS[1])
    log(f"[名望] 已点击 {ATTR_PANEL_BTN_POS} 打开人物属性面板", "SYS")
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.5)
        rect, _img, _bgr = _attr_panel_rect(win)
        if rect is not None:
            return rect
    return None


def _press_esc(win):
    """Esc 关闭面板兜底：静默模式走消息投递，物理模式仅前台可发键。"""
    if app_utils.silent_mode_on():
        from ...device import silent_click  # 延迟导入（避免模块级循环）
        return silent_click.send_silent_hotkey(win, (), "esc") is not None
    if app_utils.keyboard_ok(win):
        Keyboard.key("esc")
        return True
    return False


def _close_attr_panel(win, rect=None):
    """关闭人物属性面板（三级兜底）：右键标题牌 → 再点按钮 → Esc。

    rect 省略时先定位面板；面板不存在视为已关闭。每次动作前重截一帧
    复核（防面板已自动关闭时右键落到游戏世界），每级动作后轮询标题牌
    消失。返回 (是否关闭, 描述)。关闭方式为首次实现的三级兜底
    （用户未指定），真机跑通后按实际生效的一级收敛。
    """
    fresh, _img, _bgr = _attr_panel_rect(win)
    if fresh is not None:
        rect = fresh
    elif rect is not None:
        return True, "人物属性面板已关闭"
    else:
        return True, "人物属性面板未打开"
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    log(f"[名望] 关闭人物属性面板：右键标题牌 @({cx},{cy})", "INFO")
    human_click(win, cx, cy, button="secondary")
    for attempt in range(3):
        if attempt == 1:
            log(f"[名望] 面板仍在，再次点击 {ATTR_PANEL_BTN_POS} 关闭", "WARN")
            human_click(win, ATTR_PANEL_BTN_POS[0], ATTR_PANEL_BTN_POS[1])
        elif attempt == 2:
            log("[名望] 面板仍在，Esc 兜底关闭", "WARN")
            if not _press_esc(win):
                break
        deadline = time.time() + ATTR_CLOSE_TIMEOUT
        while time.time() < deadline:
            rect, _img, _bgr = _attr_panel_rect(win)
            if rect is None:
                return True, "人物属性面板已关闭"
            time.sleep(0.4)
    return False, "人物属性面板关闭失败（右键/按钮/Esc 均未生效）"


def _race_strip_rect(rect, img_size):
    """种族名称 OCR 条带：标题牌右侧 120px、上下各扩 RACE_STRIP_Y_PAD。"""
    l, t, r, b = rect
    w, h = img_size
    return (max(0, r), max(0, t - RACE_STRIP_Y_PAD),
            min(w, r + RACE_STRIP_WIDTH), min(h, b + RACE_STRIP_Y_PAD))


def _race_from_items(items, min_score=RACE_OCR_MIN_SCORE):
    """按 OCR 文案判定种族，返回 (种族或 None, 票数字典, 有效文案行)。

    每行文案命中该族任一关键词即计一票（仙族含角色名 武尊神/云中君/
    玄剑娥——这些名字不含「仙」字）；取票多者。两边同票（含 0 票）
    视为无法判定。其他种族（龙族/神巫）不在此表内（后续 TODO）。
    """
    counts = {race: 0 for race in RACE_KEYWORDS}
    lines = []
    for txt, _rect, score in items:
        if score < min_score:
            continue
        text = norm_text(txt)
        if not text:
            continue
        lines.append(text)
        for race, keywords in RACE_KEYWORDS.items():
            if any(kw in text for kw in keywords):
                counts[race] += 1
    best = max(counts, key=counts.get)
    top = counts[best]
    if top <= 0:
        return None, counts, lines
    if sum(1 for c in counts.values() if c == top) > 1:
        return None, counts, lines  # 两族同票：界面混排/噪声，不判定
    return best, counts, lines


def _ocr_race_strip(img, strip):
    """OCR 种族条带，返回 (种族或 None, 票数, 文案行, 描述)。

    先区域快引擎（原尺寸检测）；未判定出种族时 2x 放大走全帧引擎兜底
    （小块 2x 裁剪依赖 'min'/736 的放大检出小字，同修罗任务块规则；
    本路径只取文案、不映射坐标）。两路都未判定时文案取并集（去重）
    供调用方日志校准。识别结果不足不再重试，由调用方决定是否重开面板。
    """
    items, _ = game_map.ocr_region(img, strip)
    race, counts, lines = _race_from_items(items)
    if race is not None:
        return race, counts, lines, "区域 OCR"
    try:
        from PIL import Image
        crop = img.crop(strip)
        big = crop.resize((crop.width * 2, crop.height * 2), Image.LANCZOS)
        items2, _ = game_map.ocr_image(big)
        race2, counts2, lines2 = _race_from_items(items2)
        if race2 is not None:
            return race2, counts2, lines2, "2x 放大 OCR"
        merged = list(dict.fromkeys(lines + lines2))
        best = counts2 if sum(counts2.values()) > sum(counts.values()) else counts
        return None, best, merged, "区域 OCR + 2x 放大 OCR"
    except Exception as e:  # 放大兜底失败不影响主路径
        return None, counts, lines, f"2x 放大 OCR 失败: {e}"


def detect_race(win):
    """种族判定（打开人物属性面板 → OCR 标题牌右侧条带 → 关闭面板）。

    返回 (种族字符串 或 None, 描述)。判定不出时描述带 OCR 文案（最多
    8 行）供真机校准；面板打开/关闭失败同样返回 None。
    """
    if is_in_battle(win):
        return None, "战斗中，无法打开人物属性面板判定种族"
    # 场景前置：清理残留地图/物品栏（可能遮挡右上按钮或后续寻路）
    close_scene_panels(win, "名望", quiet=True)
    rect = _wait_attr_panel(win)
    if rect is None:
        return None, f"人物属性面板未打开（未找到 {RENWUSHUXING_ICON}）"

    race, counts, lines = None, {r: 0 for r in RACE_KEYWORDS}, []
    try:
        # 面板打开动画/列表渲染可能未完成：最多两轮 OCR（第二轮重截帧）
        for attempt in (1, 2):
            img = win.capture(force_activate=False)
            if img is None:
                continue
            bgr = _bgr_frame(img)
            rect2 = _find_attr_rect(bgr)
            if rect2 is not None:
                rect = rect2
            strip = _race_strip_rect(rect, img.size)
            race, counts, lines, via = _ocr_race_strip(img, strip)
            log(f"[名望] 种族判定第 {attempt} 轮（{via}）条带 {strip}，"
                f"文案 {lines[:8] or '(无)'}", "INFO")
            if race is not None:
                break
            if attempt == 1:
                time.sleep(0.6)  # 等列表渲染完成再重读一帧
    finally:
        closed, cinfo = _close_attr_panel(win, rect)
        if not closed:
            log(f"[名望] {cinfo}", "WARN")
        elif race is not None:
            log(f"[名望] {cinfo}", "INFO")

    votes = " / ".join(f"{r} {counts[r]} 票" for r in RACE_KEYWORDS)
    if race is None:
        return None, (f"种族未识别（{votes}，文案 {lines[:8] or '(无)'}）")
    desc = f"种族 {race}（{votes}）"
    return race, desc


def _load_cached_race(win):
    """读取当天角色种族缓存；无缓存/跨天/脏值返回 None（跨天重判）。"""
    entry = app_utils.char_state_get(RACE_CACHE_KEY, win)
    if not isinstance(entry, dict):
        return None
    if entry.get("date") != time.strftime("%Y-%m-%d"):
        return None
    race = entry.get("race")
    return race if race in RACE_KEYWORDS else None


def _save_cached_race(win, race):
    """写入当天角色种族缓存（合并写；角色可转种族，跨天重判）。"""
    app_utils.char_state_set(
        RACE_CACHE_KEY, win,
        {"date": time.strftime("%Y-%m-%d"), "race": race})


def _detect_race_with_retries(win):
    """种族判定（面板/OCR 瞬态重试）。返回 (种族或 None, 描述)。"""
    info = ""
    for attempt in range(1, RACE_MAX_ATTEMPTS + 1):
        race, info = detect_race(win)
        if race is not None:
            return race, info
        log(f"[名望] 种族判定第 {attempt}/{RACE_MAX_ATTEMPTS} 次失败：{info}",
            "WARN")
        if attempt < RACE_MAX_ATTEMPTS:
            time.sleep(2.0)  # 面板/OCR 瞬态，稍候重判
    return None, info


# ======================== 领取入口 / 面板 / 刷新 ========================

# ---- 领取点（种族 → 地图 / 黄色任务 NPC 名配置） ----
# 名望唯一领取路线（用户 2026-11-16 规则：移除小地图快捷开关，一律走
# 小地图快捷领取；旧「坐标寻路 + NPC 模板点击」路线已删除——模板会被
# 玩家/对话框/摊位遮挡，是用户反馈的明显缺陷）：打开种族地图小地图
# （已在该地图直接开，否则经世界地图 → 点击种族地图标签）→ 勾选底部
# 「任务」筛选 → 点击地图上**固定位置**的黄色任务 NPC 名（人族 瑶姬之魂 /
# 魔族 逆天魔 / 仙族 武尊神 / 鬼族 谛听）→ 游戏自动寻路/传送，到达后
# 自动打开 NPC 对话框 → 直接点绿色选项「开启山河名望志」（鬼族谛听无
# 对话框，到达即直接弹出领取面板）。
# 通用能力（开小地图/任务筛选/点击固定点）下沉到 device/map.py 的
# minimap_quick_navigate，供其他任务复用；本模块只保留种族场景的
# **绝对坐标**标定（CLAIM_POINTS 的 map_filter_pos / map_label_pos——
# 小地图窗口位置固定，即使被拖走下次打开也恢复默认位置，不做窗口锚点
# 相对换算，用户 2026-11-16 规则）。
CLAIM_POINTS = {
    "人族": {
        "map": "长安",  # HUD 位置地名（世界地图标签别名 长安→长安城）
        "npc_name": "瑶姬之魂",
        # 2026-12-30 实机标定（长安小地图，任务筛选已勾选）：底部筛选行
        # 五框按 x 排序为 全部(289)/传送(357)/普通(425)/任务(493)/商业
        # (561)，y=667；黄字「瑶姬之魂」OCR 框 [299,281,355,298]。
        # 点击点取黄字左侧「瑶」字中心 (307,291)，**不点黄字中心**
        # (326,291)：领取点上放有玩家飞行旗时，旗杆（x≈328，竖贯
        # y264~295）正好落在黄字中心，点中心会命中旗杆——实机无寻路
        # 无对话框（2026-12-30 实机复现）；点左侧「瑶」字避开旗杆约
        # 20px，实机点击后自动寻路到瑶姬之魂(40,217)并自动弹出对话框
        # （同客栈「掌柜」黄字避开飞行旗旗杆，见 kezhan.LUOYANG_SHOUXIANG_PIXEL）。
        # 小地图窗口位置固定，直接存绝对坐标。
        "map_filter_pos": (493, 667),
        "map_label_pos": (307, 291),
    },
    "魔族": {
        "map": "大唐边境",  # 世界地图标签统一由 map.WORLD_MAP_LABELS 维护
        "npc_name": "逆天魔",
        # 小地图「任务」勾选框 / 黄字「逆天魔」点击点（绝对坐标，
        # 2026-11-16 16:38/16:39 实机日志实测值；窗口位置固定）
        "map_filter_pos": (501, 665),
        "map_label_pos": (989, 380),
    },
    "仙族": {
        "map": "天宫",
        "npc_name": "武尊神",
        # 小地图「任务」勾选框 / 黄字「武尊神」点击点（绝对坐标：
        # 勾选框按天宫锚点 (991,217) 标定换算，黄字为 17:06 实机日志
        # 实测值；窗口位置固定）
        "map_filter_pos": (599, 668),
        "map_label_pos": (821, 368),
    },
    "鬼族": {
        "map": "地府",
        "npc_name": "谛听",
        # 2026-12-07 实机标定（世界地图点「地府」标签打开场景地图）：
        # 底部筛选行 5 框按 x 排序为 全部/传送/普通/任务/商业，「任务」
        # 勾选框中心 (563,667)（模板定位实测；同帧勾选态白像素复检）；
        # 黄字「谛听」OCR 框 [507,517,537,536] → 点击中心 (522,527)。
        # 小地图窗口位置固定（被拖走重开也回默认位置），直接存绝对坐标。
        "map_filter_pos": (563, 667),
        "map_label_pos": (522, 527),
    },
}
# 种族 → 领取点描述（日志/诊断文案）
CLAIM_LOCATIONS = {
    race: f"{c['map']} {c['npc_name']}"
    for race, c in CLAIM_POINTS.items()
}
CLAIM_DIALOG_OPTION = "开启山河名望志"    # 领取对话框绿色选项（2026-11-10 实机日志 OCR 原文）
CLAIM_SHANHE_ICON = "mingwang_shanhemingwang.png"  # 山河名望入口（21.png，43x154）
CLAIM_SHANHE_THRESHOLD = 0.8           # 入口竖牌匹配阈值（静态 UI）
OPTION_CLICK_RETRY_INTERVAL = 3.0      # 同一选项点击后的最短重试间隔（防连点）
# 点击黄色任务 NPC 名后**只点一次**，随后等游戏自动寻路走过去（用户
# 2026-11-16 指正：不要点邻近点重试——第一次点击已开始寻路，重复点击
# 会重新选点/打断寻路；寻路耗时按 120s 超时）。地图窗口不要求立即关闭。
MAP_CLAIM_ARRIVE_TIMEOUT = 120     # 黄字点击后等待自动寻路到达+对话的时限（秒）

# ---- 山河名望任务栏（2026-11-10 实机标定，大唐边境面板打开时截图标定） ----
# 任务栏锚点 = 面板顶部「接取」图标（今日已完成行左侧，用户素材 22.png）
PANEL_MAODIAN_ICON = "mingwang_shanhemingwang_maodian.png"  # 33x35，实机匹配 1.0
PANEL_MAODIAN_THRESHOLD = 0.8
PANEL_JIEQU_ICON = "mingwang_shanhemingwang_jiequ.png"      # 「接取」按钮（60x20，实机 1.0）
PANEL_JIEQU_THRESHOLD = 0.8
# 卡片网格（用户标定卡片 190x154；实机：接取按钮中心 x=487/688/889、
# y=423/584 → 列间距 201、行间距 161，与 190x154 的间隙吻合）。
# 用户口述「3 行 3 列」，实机为 3 列 × 2 行 = 6 格（按实机校正）。
PANEL_CARD_W = 190
PANEL_CARD_H = 154
PANEL_COL_PITCH = 201
PANEL_ROW_PITCH = 161
PANEL_CARD_TOP_GAP = 3      # 第一行卡片顶 = 锚点底 +3（实机：锚点底 287、卡片顶 290）
PANEL_COLS = 3
PANEL_ROWS = 2
PANEL_OPEN_TIMEOUT = 8.0    # 打开面板/等待锚点出现的时限（秒）
CLAIM_VERIFY_TIMEOUT = 6.0  # 点击接取后等待领取确认信号的时限（秒）
CLAIM_DIALOG_TIMEOUT = 8.0  # 领取后等待对话框出现的时限（秒）
TRACK_TASK_TIMEOUT = 12.0   # 领取后等待追踪面板出现「山河名望」的时限（秒）

# ---- 今日任务全部完成（2026-11-15 用户规则）----
# 点击接取后出现「今日还请多加歇息，明日再来吧」= 今日山河名望任务已
# 全部完成：关闭山河名望面板，结束本次任务循环——不计完成次数、不再
# 重试领取（接取按钮仍在，重试只会反复弹同一句提示）。
# 该提示与玄枢轶闻「少侠已经完成5次任务，请明天再来吧」同为**非标准
# 对话框**提示（无标准边框，对话模板门不命中）：须直接 OCR 对话区
# （同 xuanshu 领取校验的 DAILY_LIMIT_TEXT 检测方式），不得加模板门控
# （2026-11-15 用户指正）。匹配走 _dialog_text_present 模糊匹配（抗
# OCR 单字误读/拆行），锚词按游戏原文维护（识别用有辨识度的整句片段，
# 不要用「明日」这类泛词）。
DAILY_FULL_TEXTS = ("今日还请多加歇息", "明日再来吧")

# ---- 任务栏刷新（用户 2026-11-21 规则）----
# 任务栏没有已实现任务时不再直接结束，先刷新卡片任务：每张**未解锁**
# 卡片右上角有刷新按钮（实机 2026-11-21 标定：按钮中心 = 卡片右缘 -17px
# / 顶缘 +24px；模板 mingwang_shanhemingwang_shuaxin 在 5 张可领卡上均
# 命中 1.000、未解锁卡 0.371、噪声帧 0.155，阈值 0.9 余量充足）。点击
# **只重掷该卡**（用户确认），随后重新识别全部卡片，出现已实现任务即
# 返回领取。刷新次数每角色每天最多 3 次，面板顶部「任务已刷新：X/3」
# 是权威计数（实机 OCR 置信度 1.000/置信度 0.999 两次读取均稳定）。
# 次数用尽仍无已实现任务：写入当天「无支持任务」状态，**下次任务启动
# 直接跳过名望领取**（用户规则：即使未完成配置的 5 次也不再空跑）；
# 若刷新后出现过已实现任务并完成，则下一轮照常重新领取/识别——完成
# 后的卡槽会换成新任务，可能又是已实现的（用户明确的歧义解释）。
REFRESH_STATE_KEY = "mingwang_refresh"   # 角色维度当天状态 {"date","used","no_support"}
REFRESH_LIMIT = 3                         # 每角色每天最多刷新次数（游戏规则）
REFRESH_ICON = "mingwang_shanhemingwang_shuaxin.png"  # 卡片右上角刷新按钮（28x28）
REFRESH_THRESHOLD = 0.9                   # 刷新按钮匹配阈值（实机 1.000 / 未解锁 0.371 / 噪声 0.155）
REFRESH_HEADER_WIDTH = 310                # 顶部计数条带宽度（锚点左缘向右，覆盖「任务已刷新：X/3」）
REFRESH_APPLY_TIMEOUT = 4.0               # 点击刷新后等待计数/卡片变化的时限（秒）
REFRESH_APPLY_INTERVAL = 0.6              # 刷新生效轮询间隔（秒）
REFRESH_RESCAN_TIMEOUT = 3.0              # 刷新后重新扫描任务栏的时限（秒）
REFRESH_COUNT_RE = re.compile(            # 顶部计数解析（OCR 原文「任务已刷新：0/3」）
    r"已刷新\s*[：:]?\s*(\d+)\s*[/／]\s*(\d+)")
# 期望领取优先级（高→低）：后续实现各任务执行流程后按该顺序选卡
LEVEL_PRIORITY = ("高级", "中级", "初级")
LEVEL_OCR_ALIASES = str.maketrans({"級": "级"})  # OCR 常把「级」读成繁体「級」
# 已实现识别/领取+执行流程的任务（标题/级别）。任务栏领取时按级别
# 优先级（高级>中级>初级）再按卡片顺序选第一个可用的已实现任务。
# 级别为 None = 不限定级别（按标题匹配任意级别卡片）。
# 仙族「五庄封印」为高级卡片（2026-11-10 用户实机确认）；执行逻辑见
# 五庄封印状态机（追踪双链接 / 坐标稳定到达 / 任务储物格用唤风符）。
# 沙都修罗（高级，2026-11-10 用户流程）：追踪文案含「根据三张蟠桃园
# 残像所示位置」时按五个路点在蟠桃园搜索 NPC 并点击（见下方沙都修罗
# 执行状态机常量）；其余阶段由通用跟踪 + 战斗线程托管。
CLAIM_TASKS = (
    # 魔族
    {"title": "蛟魔复仇", "level": "高级"},
    {"title": "沙海迷踪", "level": "高级"},
    {"title": "蛟魔探秘", "level": "高级"},
    {"title": "天宫奇遇", "level": "高级"},
    {"title": "凿石造像", "level": "中级"},
    {"title": "魔王重聚", "level": "高级"},
    # 仙族
    {"title": "净化水晶", "level": "高级"},
    {"title": "五庄封印", "level": "高级"},
    {"title": "沙都修罗", "level": "高级"},
    # 星魂归位（仙族，2026-11-17 实机全流程）：高级卡片（用户确认）；
    # 执行实现在 minigames/xinghun.py
    {"title": "星魂归位", "level": "高级"},
    # 鬼族
    # 三尸为乱（2026-12-28 实机全流程）：高级卡片；阴律司判官开场选
    # 「谛听大人派我过来帮忙。」→ 追踪「请前往诡异墓碑，消灭其中的
    # 诡异尸虫。」点追踪绿字自动寻路到平顶山(10,127) → 墓碑对话选
    # 「给他拽出来！」→「鬼手寻踪」小游戏（minigames/mingwang_guishou.py：
    # 观看演示记 4 个尸虫显现顺序→按序点击→确认）→ 战斗（2 只诡尸虫，
    # battle 线程托管）→ 战斗胜利任务完成（今日已完成计数 +1）。
    {"title": "三尸为乱", "level": "高级"},
    # 正邪可判（鬼族，2026-12-28 实机全流程）：高级卡片；领取后追踪
    # 「<NPC>正在请求少侠的帮助」点绿字寻路到 NPC → 对话选「谛听大人派
    # 我来帮您。」→ 追踪「使用追踪符找到偷袭者的位置，并在他附近使用
    # 追踪符。」（用任务储物格追踪符，按提示跨图/方向收敛，引擎复用
    # mowangchongju.handle(profiles=...) + mingwang_zhengxie.ZX_PROFILE）
    # → 追踪「恭喜少侠成功找到偷袭者…」点绿字「偷袭者」→ 战斗（诡秘
    # 修罗/莫州修罗/修罗侍从）→ 战斗胜利任务完成（今日已完成 +1）。
    {"title": "正邪可判", "level": "高级"},
    # 追凶寻恶（2026-12-29 新增）：高级卡片；先登记领取以便实机观察
    # 任务追踪与完成流程，执行流程待实机标定后补充。
    # {"title": "追凶寻恶", "level": "高级"},
    # 织云布雾（仙族，2026-12-30 实机全流程标定，佳期良年-道影）：初级
    # 卡片；武尊神「那你便去看看天庭的织云女仙遇到什么麻烦了。」→ 追踪
    # 点绿字「织云女仙」自动寻路到天宫 → 对话选「武尊神遣我过来帮忙
    # 一下。」→ 追踪「进入蟠桃园后，使用背包中的织云小舟，再使用天庭
    # 彩云在（…）处布下云雾」→ 逐个点亮绿坐标链接寻路到蟠桃园待布点 →
    # 任务储物格右键织云小舟 + 天庭彩云（链接亮绿变红）→ 三处布完
    # 「已布好全部云雾了~」任务完成。状态机见 minigames/mingwang_zhiyun.py。
    {"title": "织云布雾", "level": "初级"},
    # 取人参果（仙族，2026-12-30 实机全流程标定，佳期良年-道影）：初级
    # 卡片；追踪点绿字「清风」自动寻路到五庄观 → 对话选「武尊神遣我过来
    # 帮忙一下。」→ 追踪点绿字「人参果树」自动寻路到人参果园 → 对话选
    # 「开始打坐催动法力。」→ 「摇落人参果」长按小游戏（长按运输+短段
    # 长按维持，复用 pochufengyin hold_catch；失败关面板重走）→ 摇落成功
    # 一次即任务完成。小游戏接入见 minigames/mingwang_renshenguo.py。
    {"title": "取人参果", "level": "初级"},
    # 地狱永镇（鬼族，2026-12-30 实机全流程标定，一生所爱-子曰·某某人）：
    # 高级卡片；追踪点绿字「马面」自动寻路到地狱迷宫四层(6,19) → 马面
    # 对话选「谛听大人派我来帮您。」→ 拿狱守令 → 追踪「前往地狱迷宫一层
    # (22,5)、地狱迷宫一层(19,7)，使用狱守令，修补地狱的封印。」点坐标
    # 链接寻路到一层 → 任务储物格右键狱守令（第 1 次触发暗雷战斗 → 战后
    # 对话 → 再右键一次加固生效）→ 任务完成。状态机与特殊对话处理见
    # minigames/mingwang_diyu.py。
    {"title": "地狱永镇", "level": "高级"},
    # 不灭明灯（鬼族，2026-12-30 实机全流程标定，一生所爱-子曰·某某人）：
    # 高级卡片；追踪点绿字「兰若寺大师姐」自动寻路到兰若寺 → 对话选
    # 「谛听大人派我前来帮忙。」→ 追踪「前往地下鬼岛处，汲取东方鬼水和
    # 南方鬼水。」点绿字「地下鬼岛」自动寻路到 地下鬼岛(1,137) → 中央
    # 提示「现在X方鬼水过来了！」（东方→南方→西方→北方轮换，每次停留
    # 15s）→ 仅对追踪状态未集满的方位点 NPC 浮名「X方鬼水」→ 对话选
    # 「汲取X方鬼水。」→ 计数 +1；全部集满即任务完成。状态机见
    # minigames/mingwang_mingdeng.py。
    {"title": "不灭明灯", "level": "高级"},
    # 钓者丹心（人族，2026-12-30 实机全流程标定，佳期良年-道影）：中级
    # 卡片；看板接取后瑶姬之魂台词「少侠可前去女儿村…」→ 追踪点绿字
    # 「翠花」自动寻路（经驿站到女儿村）→ 翠花对话选「是瑶姬大人遣我过来
    # 帮忙的。」→ 台词点屏推进 → 追踪「找到姜小丫，讨要几株莲星草。」点
    # 绿字「姜小丫」（「莲星草」物品说明链接严禁点击）自动寻路到姜小丫
    # → 对话选「看我的吧！」→ 「钓鱼」长按小游戏（复用 pochufengyin
    # hold_catch，失败重走；与玄枢钓鱼/客栈愿者上钩同款窗口）→ 成功即
    # 任务完成。小游戏接入见 minigames/mingwang_diaozhe.py。
    {"title": "钓者丹心", "level": "中级"},
    # 祸世妖姬（人族，2026-12-31 实机全流程标定，一生所爱-子曰·某某人）：
    # 中级卡片；瑶姬之魂台词推进 → 追踪点绿字「菩提祖师」自动寻路到
    # 方寸大殿 → 菩提祖师两屏三选项对话选「过来瞧瞧菩提祖师有什么需要
    # 帮忙的？」/「是瑶姬大人遣我过来帮忙的」→ 无选项台词点屏推进 →
    # 追踪「到长寿村外(39，13)猎杀1只小罗刹鬼姬。」点坐标链接自动寻路
    # 到目标坐标 → 飞行驭器降落 → 点地面走位催发暗雷（2×小罗刹鬼姬 +
    # 逃逸的妖魔，battle 线程托管）→ 战后自白台词 → 追踪消失即任务完成。
    # 状态机见 minigames/mingwang_huoshi.py。
    {"title": "祸世妖姬", "level": "中级"},
    # 受刑星官（仙族，2026-12-31 实机全流程标定，一生所爱-子曰·某某人）：
    # 中级卡片；武尊神台词推进 → 追踪点绿字「昴日星君」自动寻路到天宫 →
    # 昴日星君三选项对话选「武尊神遣我过来帮忙一下。」→ 无选项台词点屏
    # 推进 → 追踪「在天牢里找到娄金狗、胃土雉、昴日鸡、毕月乌、觜火猴、
    # 参水猿，查看他们是否有异常之举。」逐个点亮绿下划线星官链接：进战斗
    # = 找对（失去理智的星官，battle 线程托管）；只弹无选项对话框 = 普通
    # 星官，点屏关闭后换下一个 → 战斗结束追踪消失即完成。状态机见
    # minigames/mingwang_shouxing.py。
    {"title": "受刑星官", "level": "中级"},
    # 紊乱兽元（魔族，2026-12-31/2027-01-01 实机标定，山水云烟-飘过小虎鱼）：
    # 中级卡片；逆天魔台词推进 → 追踪点绿字「盘丝娘娘」自动寻路到盘丝洞
    # → 盘丝娘娘两屏三选项对话选「<山河名望>」/「是逆天魔遣我过来帮忙
    # 的。」→ 无选项台词点屏推进 → 追踪「请少侠前往狮驼岭(100,38)处，
    # 进入战斗后使用化兽珠驱除紊乱兽元。」点坐标链接自动寻路到狮驼岭
    # [100,38] → 到达时紊乱兽元被人物挡住：OCR 找黄字「紊乱兽元」标签
    # 点击（看不到则右击地面走开一步再找）→ 对话选「接受净化吧！」→
    # 净化战斗（battle 线程按注入计划 run_wenluan_battle：道具→右键化兽
    # 珠→点紊乱兽元十字净化→召唤兽防御；一/二/三紊乱兽元需 1/2/3 次
    # 命中，倒地不消失不再点，第 10 回合必败）。状态机与战斗计划见
    # minigames/mingwang_wenluan.py。
    {"title": "紊乱兽元", "level": "中级"},
    # 兰若灯火（2027-01-01 实机全流程标定，山水云烟-飘过小虎鱼）：初级
    # 卡片；谛听台词推进 → 追踪点绿字「兰若寺大师姐」自动寻路到兰若寺
    # → 三选项对话选「谛听大人派我过来帮忙。」→ 两屏无选项台词点屏推进
    # → 追踪「协助兰若寺大师姐清理灯笼，至少需要清理3个灯笼哦。」点绿字
    # → 两选项对话「少侠可以开始清理灯笼了吗。」选「我已经准备好了」
    # → 「清理灯笼」记忆霉污小游戏（memory_dots 引擎 LANRUO profile：
    # 记忆 3 处霉污位置 → 逐点两下「浮现→净化」→ 下一批，清完 3 个即
    # 完成；任一批 15s 超时失败弹「呃，好像清理的不是很干净。」）→ 小
    # 游戏成功任务完成。状态与霉污检测见 minigames/mingwang_lanruo.py。
    {"title": "兰若灯火", "level": "初级"},
    # 清藤苏生（2027-01-01 实机全流程标定，山水云烟-飘过小虎鱼）：初级
    # 卡片；沧浪君台词推进 → 追踪点绿字「蓬莱掌门」自动寻路（驿站 → 蓬莱·
    # 瀛洲）→ 蓬莱掌门两屏三选项对话选「<山河名望>」/「发生何事？」→ 五屏
    # 无选项台词 → 追踪「前往灵泉之下，使用背包中的空玉瓶接取灵泉吧。」
    # 点绿字「灵泉之下」（空玉瓶是物品链接严禁点击）自动寻路到 (145,48)
    # → 任务储物格右键空玉瓶（item_kongyuping.png）接取灵泉 → 追踪「既已
    # 接取灵泉，即刻便去浇灌龙首木枯藤吧。」点绿字「枯藤」自动寻路 →
    # 两选项对话「一根枯黄的藤蔓…」选「将灵泉倾倒其上」→ 龙首清藤恢复
    # 生机，任务完成。状态机见 minigames/mingwang_qingteng.py。
    {"title": "清藤苏生", "level": "初级"},
    # 药园虫患（2027-01-01 实机全流程标定，山水云烟-飘过小虎鱼）：初级
    # 卡片；瑶姬之魂台词推进 → 追踪点绿字「菖小蒲」自动寻路到 女儿村
    # (238,51) → 三选项对话选「是瑶姬大人遣我过来帮忙的。」→ 无选项交代
    # 台词点屏推进 → 追踪「帮菖小蒲消灭毒虫」点绿字「菖小蒲」→ 两选项对话
    # 「请少侠帮忙消灭毒虫吧！」选「开始吧！」→ 「拍毒虫」小游戏（与客栈
    # 药圃除害同款，直接复用 minigames/duchong.play：30 秒只拍毒虫不拍
    # 银翼蜻蜓/七星虫；一局达标直接弹完成对话「多谢少侠帮忙，这下药园的
    # 药草都能健康成长了！」）→ 任务完成。入口见 minigames/mingwang_yaoyuan.py。
    {"title": "药园虫患", "level": "初级"},
    # 魔窟练兵（魔族，2027-01-02 实机全流程操作通关并标定，山水云烟-飘过
    # 小虎鱼）：中级卡片（卡片描述「兵刃久了不用会生锈，长久蛰伏的魔兵亦是
    # 如此。」）；逆天魔台词推进 → 追踪点绿字「牛魔王」自动寻路到 魔王寨
    # (75,42) → 牛魔王三屏对话选「<山河名望>」/「是逆天魔遣我过来帮忙的。」
    # /「看我的吧！」→ 传送到大唐边境弹出「魔王军点兵」小游戏面板：听牛魔王
    # 每 ~3.1s 喊一招（气泡实时 OCR：勇猛直前=攻击/无敌牛皮=防御/紊乱兽元=施法）
    # → 提示「请少侠按照俺演示招式顺序依次演练一遍。」后按序逐个点动作图标
    # （每步 6s 倒计时，点错/超时即失败可重新开始）→ 全对变「成功」→ 面板
    # 自动关闭、追踪消失 = 任务完成；任务追踪消失后不再操作窗口。
    # 状态机与面板/气泡标定见 minigames/mingwang_moku.py。
    {"title": "魔窟练兵", "level": "中级"},
)


# ---- 领取导航前的残留对话框前置门（2026-12-14 用户实机）----
# 上一轮任务完成留下的无选项剧情对话（如五庄封印「正在优哉游哉地使用
# 唤风符……将你吹到了方丈室。」）到下一轮领取开始时仍在场：对话框在场
# 时地图点（自动寻路指令）会被吞掉——黄色任务 NPC 名点击不触发自动
# 寻路，人物原地不动，领取入口链空等满 120s 超时（同一机制实证：五庄
# 封印点封印链接前必须等对话框处理完，「点击链接会被对话框吞掉」）。
# 历史同款：2026-12-12 09:48、2026-12-13 15:30、2026-12-14 08:21 三次，
# 均为「战斗结束 → 任务追踪消失 → 立即接下一轮」的轮次。领取导航前先
# 把无选项剧情对话按文字行推进（复用 StoryDialogDismisser 的站定/绿字
# 选项/文字行守卫）；带绿字选项的对话不自动选择，直接跳过本轮领取
# （fail-fast，避免 120s 空等）。
CLAIM_DIALOG_GATE_TIMEOUT = 12.0   # 残留对话框清理时限（秒，多页剧情含在内；
                                   # 2026-12-25 由 8s 放宽：长安位置条背景动画
                                   # 误判寻路时 WalkGuard 核实需 3s+1.2s、
                                   # 盲帧 2x 补识/多页推进也需要余量）
CLAIM_DIALOG_GATE_POLL = 0.4       # 对话框复检轮询间隔（秒）


def _claim_dialog_gate(win, timeout=CLAIM_DIALOG_GATE_TIMEOUT):
    """领取导航前的对话框前置门：清掉会吞掉自动寻路指令的残留对话。

    无对话框（绝大多数轮次）只付一帧截图 + 模板匹配（~10ms），不打
    日志；有对话框则逐页点文字行推进，关闭后返回可继续领取。
    返回 (是否可继续领取, 描述)。
    """
    dismisser = StoryDialogDismisser()
    deadline = time.time() + timeout
    clicks = 0
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(CLAIM_DIALOG_GATE_POLL)
            continue
        if is_in_battle_frame(img):  # 清场期间开战：交战斗线程，跳过本轮
            return False, "战斗中，跳过本轮小地图快捷领取"
        if dialog_frame_score(img) < DIALOG_FRAME_THRESHOLD:
            if clicks:
                log(f"[名望] 领取前残留剧情对话已推进 {clicks} 屏，"
                    f"继续领取", "SYS")
            return True, "对话框已清理"
        items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        dl, dt = task_tracker.DIALOG_REGION[0], task_tracker.DIALOG_REGION[1]
        region_items = [it for it in items
                        if it[2] >= 0.55 and it[1][0] >= dl and it[1][1] >= dt]
        if green_option_row_present(img_np, region_items):
            return False, ("领取前存在带绿字选项的对话框（不自动选择），"
                           "跳过本轮领取")
        if dismisser.try_dismiss(win, items, img_np, prefix="名望", img=img,
                                 dialog_known=True):
            clicks += 1
            continue
        time.sleep(CLAIM_DIALOG_GATE_POLL)
    return False, (f"领取前残留对话框 {timeout:.0f}s 内未能清理，"
                   f"跳过本轮领取")


def navigate_to_claim_by_map_label(win, claim):
    """小地图快捷领取（名望唯一领取路线）：打开种族地图小地图 → 任务
    筛选 → 点黄色任务 NPC 名 → 取消任务筛选 → 关闭小地图。

    调用 map.minimap_quick_navigate（通用能力已下沉）——已在目标地图时
    直接开小地图，否则经世界地图点种族地图标签；勾选底部「任务」筛选后
    点击固定位置的黄色任务 NPC 名（人族 瑶姬之魂 / 魔族 逆天魔 / 仙族
    武尊神 / 鬼族 谛听，**绝对坐标**，只点一次），游戏自动寻路/传送并在
    到达后自动打开对话框（鬼族谛听直达领取面板，无对话框）；后续由
    _claim_and_open_panel 等待对话框/面板。旧「坐标寻路 + Alt+4 清屏 +
    NPC 模板点击」路线已移除（用户 2026-11-16 规则：名望一律走小地图
    快捷领取）。
    点击黄字后立即取消「任务」筛选并关闭小地图；跨图路线还须关闭残留的
    世界地图（点地图标签不会自动关闭世界地图，2026-12-21 用户实机确认）
    （2026-11-30 用户规则，同 300环领取逻辑，见下方说明）。
    领取导航前先清场残留剧情对话（_claim_dialog_gate）：对话框在场时
    地图点（自动寻路指令）会被吞掉——上一轮任务完成留对话时黄字点击
    不触发寻路、入口链空等 120s（2026-12-12/13/14 三次实机）；带绿字
    选项的对话不自动选择，跳过本轮领取。
    返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本轮小地图快捷领取"
    # 场景前置：清理残留地图/物品栏
    close_scene_panels(win, "名望")
    # 前置门：残留剧情对话会吞掉黄字点击（自动寻路指令），先点文字行
    # 推进关闭再开图（2026-12-14 实机，见上方 CLAIM_DIALOG_GATE_*）
    ok_d, dinfo = _claim_dialog_gate(win)
    if not ok_d:
        return False, dinfo
    ok, info = game_map.minimap_quick_navigate(
        win, claim["map"], claim["map_filter_pos"], claim["map_label_pos"])
    if not ok:
        close_scene_panels(win, "名望", quiet=True)
        return False, info
    # 点击黄字后取消「任务」筛选并关闭小地图（2026-11-30 用户规则，同
    # 300环领取逻辑）：筛选勾选状态会跨开图残留——黄色任务名/任务点会
    # 吃掉后续其它任务开图的普通点位点击，五倍/修罗领取还会因「筛选
    # 勾选/未知」改变自动对话框判定（2026-11-30 日志：首轮勾选后次轮
    # ensure 直接命中已勾选、整段残留）。此时人物已开始自动寻路，取消
    # 勾选/关图不影响寻路；任何失败只告警，不中断领取链。
    ok_u, uinfo = game_map.uncheck_minimap_task_filter(win)
    if not ok_u and "筛选行未识别" in uinfo:
        # 点黄字后游戏可能已自动关图（筛选状态仍残留）：重开一次取消
        ok_m, minfo = game_map.open_mini_map(win)
        if ok_m:
            ok_u, uinfo = game_map.uncheck_minimap_task_filter(win)
        else:
            log(f"[名望] 重开小地图取消「任务」筛选失败：{minfo}", "WARN")
    log(f"[名望] 取消小地图「任务」筛选：{uinfo}",
        "INFO" if ok_u else "WARN")
    ok_c, cinfo = game_map.close_mini_map(win, quiet=True)
    if not ok_c and "关闭失败" in cinfo:
        log(f"[名望] 关闭小地图失败（忽略）：{cinfo}", "WARN")
    # 跨图路线经世界地图点标签开的场景小地图：点标签不会关闭世界地图
    # （2026-12-21 用户实机确认），小地图关掉后世界地图仍留在屏上——须
    # 一并关闭，否则在人物传送到位前遮挡画面/后续识别（小地图在上层
    # 先关，世界地图后关）。同图路线未开过世界地图：quiet 下无日志。
    ok_w, winfo = game_map.close_world_map(win, quiet=True)
    if not ok_w and "关闭失败" in winfo:
        log(f"[名望] 关闭世界地图失败（忽略）：{winfo}", "WARN")
    log(f"[名望] 小地图快捷领取：{info}，黄色「{claim['npc_name']}」"
        f"已触发自动寻路（超时 {MAP_CLAIM_ARRIVE_TIMEOUT}s）", "SYS")
    return True, info


def _click_claim_option(win, items, img_np):
    """单帧点击领取对话框绿色选项（不使用对话框模板门控）。

    用户 2026-11-10 明确：该对话框不使用对话框门控——本链直接对
    对话区做区域 OCR + 绿字判定，不经过 dialog_ocr_skip/模板门。
    """
    return _click_green_option_once(win, items, img_np,
                                    CLAIM_DIALOG_OPTION, prefix="名望")


def _claim_and_open_panel(win, claim, timeout=None):
    """领取入口链：等自动对话框/面板 → 绿色选项 → 开山河名望面板。

    小地图黄字点击后游戏自动寻路（名望唯一领取路线）：等待期间不点
    NPC、不点屏幕中间（世界点击会取消自动寻路）。每轮询只截一帧
    （战斗判定/面板锚点/入口匹配/对话区 OCR 同帧）；对话框区域直接
    OCR，不使用对话框模板门控（用户要求）。
    面板打开判定每轮都做：人族/魔族/仙族点「开启山河名望志」后面板
    可能直接弹出；**鬼族点击谛听后到达即直接弹出面板（无对话框）**——
    面板锚点出现即成功（2026-12-07 用户规则），不依赖选项点击。
    timeout：整条入口链时限（黄字点击后只需等自动对话框/面板）。
    返回 (是否成功, 描述)。
    """
    if timeout is None:
        timeout = MAP_CLAIM_ARRIVE_TIMEOUT  # 运行时读取，测试可 patch 模块常量
    deadline = time.time() + timeout
    option_click_at = 0.0
    npc_name = claim["npc_name"]
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        bgr = _bgr_frame(img)
        if is_in_battle_frame(bgr):
            time.sleep(2.0)
            continue
        now = time.time()

        # ① 领取面板已打开 → 成功。面板可能在任意时刻直接弹出：
        #    鬼族谛听到达即弹（无对话框），魔族/仙族点选项后也可能
        #    直接弹出（2026-11-16 实机：左缘入口竖牌变成面板标题牌）。
        #    锚点模板在非面板帧实测最高 0.381（阈值 0.8 余量充足）。
        if _find_panel_anchor(bgr) is not None:
            return True, "山河名望任务领取面板已打开"

        # ② 山河名望入口出现（点选项后才会出现）→ 点击打开领取面板。
        #    全帧匹配仅在此阶段（短窗口）执行，不属于常态轮询热路径。
        if option_click_at > 0.0:
            score, pt = game_map.best_match_np(bgr, CLAIM_SHANHE_ICON)
            if score >= CLAIM_SHANHE_THRESHOLD:
                human_click(win, pt[0], pt[1])
                log(f"[名望] 已点击山河名望入口 @({pt[0]},{pt[1]})"
                    f"（匹配 {score:.3f}），任务领取面板已打开", "SYS")
                return True, "已打开山河名望任务领取面板"

        # ③ 领取对话框绿色选项（不使用对话框门控）
        items, img_np = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if (now - option_click_at >= OPTION_CLICK_RETRY_INTERVAL
                and _click_claim_option(win, items, img_np)):
            option_click_at = now
            log(f"[名望] 已点击「{CLAIM_DIALOG_OPTION}」，等待山河名望入口出现",
                "SYS")
            time.sleep(1.0)  # 等入口渲染（漏渲染时下一轮重试）
            continue
        time.sleep(0.4)
    return False, (f"领取入口链超时（{timeout}s，未等到{npc_name}"
                   f"自动对话框/绿色选项）")


def _find_panel_anchor(bgr):
    """定位山河名望任务栏锚点（面板顶部图标），返回匹配框或 None。"""
    size = game_map.template_size(PANEL_MAODIAN_ICON)
    if size is None:
        return None
    pt = game_map.match_frame_np(bgr, PANEL_MAODIAN_ICON,
                                 threshold=PANEL_MAODIAN_THRESHOLD)
    if pt is None:
        return None
    w, h = size
    l, t = int(pt[0]) - w // 2, int(pt[1]) - h // 2
    return l, t, l + w, t + h


def _card_rects(anchor_rect):
    """按锚点左下角推导 6 个任务卡片矩形（3 列 × 2 行）。

    第一列 left = 锚点 left、第一行 top = 锚点 bottom + PANEL_CARD_TOP_GAP
    （用户规则 + 2026-11-10 实机标定）。返回 [(row, col, (l, t, r, b)), ...]。
    """
    left0, _t, _r, bottom = anchor_rect
    top0 = bottom + PANEL_CARD_TOP_GAP
    cards = []
    for row in range(PANEL_ROWS):
        for col in range(PANEL_COLS):
            l = left0 + col * PANEL_COL_PITCH
            t = top0 + row * PANEL_ROW_PITCH
            cards.append((row, col, (l, t, l + PANEL_CARD_W,
                                     t + PANEL_CARD_H)))
    return cards


def _inside(rect, region):
    """OCR 行矩形是否完全落在区域内。"""
    return (rect[0] >= region[0] and rect[1] >= region[1]
            and rect[2] <= region[2] and rect[3] <= region[3])


def _card_level(items, card_rect):
    """卡片级别：仅认左上角级别标签区（高级/中级/初级，兼容 OCR 读「級」）。

    不能全卡搜索——解锁卡描述「完成本族高级进阶任务」含「高级」，
    会被误判为高级卡（实机卡片 2,2 实测）。
    """
    l, t, _r, _b = card_rect
    tag = (l, t + 2, l + 50, t + 60)
    for txt, rect, score in items:
        if score < 0.55 or not _inside(rect, tag):
            continue
        text = norm_text(txt).translate(LEVEL_OCR_ALIASES)
        for lv in LEVEL_PRIORITY:
            if lv in text:
                return lv
    return None


def _card_title(items, card_rect):
    """卡片标题：级别标签右侧的头部文本行（描述/接取按钮排除）。"""
    l, t, r, _b = card_rect
    head = (l + 40, t + 5, r - 5, t + 58)
    cands = []
    for txt, rect, score in items:
        if score < 0.55 or not _inside(rect, head):
            continue
        if "接取" in txt:
            continue
        if rect[2] - rect[0] < 10:
            continue  # 零宽 OCR 碎片（实机「心」单字碎片 641..641）
        cands.append((rect[1], rect[0], txt))
    cands.sort()
    return "".join(c[2] for c in cands) if cands else ""


def _scan_panel_cards(win, timeout=PANEL_OPEN_TIMEOUT):
    """等待面板锚点并扫描 6 张任务卡片。

    返回 (cards, anchor_rect, img)；超时未找到锚点返回 (None, None, None)。
    cards 每项：{"row", "col", "rect", "level", "title"}。每张卡一次区域
    OCR（6 次约 1s，仅在领取步骤执行，非轮询热路径）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        bgr = _bgr_frame(img)
        anchor = _find_panel_anchor(bgr)
        if anchor is None:
            time.sleep(0.5)
            continue
        cards = []
        for row, col, rect in _card_rects(anchor):
            items, _ = game_map.ocr_region(img, rect)
            cards.append({"row": row, "col": col, "rect": rect,
                          "level": _card_level(items, rect),
                          "title": _card_title(items, rect)})
        return cards, anchor, img
    return None, None, None


def _card_summary(cards):
    """卡片列表日志文案（级别·标题；模糊命中已实现任务时标注规范名）。

    原始 OCR 标题保留、「→规范名」标注（如「不天明灯→不灭明灯」），
    既能看出实际识别到了哪张卡，又保留 OCR 误读的诊断信息。
    """
    parts = []
    for c in cards:
        if not c["title"] and c["level"] is None:
            continue
        title = c["title"] or "(未识别)"
        if c["title"]:
            _score, task = _match_card_task(c)
            if (task is not None
                    and norm_text(task["title"]) != norm_text(c["title"])):
                title = f"{title}→{task['title']}"
        parts.append(f"{c['level'] or '?'}·{title}")
    return "、".join(parts)


# ---- 任务栏刷新（用户 2026-11-21 规则）----

def _refresh_header_strip(anchor_rect, img_size):
    """顶部计数条带：锚点左缘向右 REFRESH_HEADER_WIDTH、锚点上下区域内。

    实机 2026-11-21：锚点 (392,252,425,287)，计数行 OCR 框
    (393,261,661,282)，条带 (392,256,702,287) 完整覆盖「今日已完成：
    3/5 任务已刷新：0/3」，区域 OCR 约 0.1-0.4s（领取步骤一次性调用，
    不在轮询热路径）。
    """
    l, t, _r, b = anchor_rect
    w, h = img_size
    return (max(0, l), max(0, t + 4),
            min(w, l + REFRESH_HEADER_WIDTH), min(h, b))


def _parse_refresh_used(items):
    """从顶部计数行 OCR 结果解析「任务已刷新：X/3」的 X；失败返回 None。

    items 可能被 OCR 拆成多段（「今日已完成：3/5」+「任务已刷新：0/3」），
    按行序拼接后正则匹配；低置信度行不参与，避免噪声拼出假计数。
    """
    texts = [txt for txt, _rect, score in
             sorted(items, key=lambda x: (x[1][1], x[1][0]))
             if score >= 0.5]
    m = REFRESH_COUNT_RE.search("".join(texts))
    if m is None:
        return None
    try:
        return int(m.group(1))
    except (TypeError, ValueError):
        return None


def _read_refresh_used(img, anchor_rect):
    """读取面板顶部「任务已刷新：X/3」的已用次数；未读到返回 None。"""
    strip = _refresh_header_strip(anchor_rect, img.size)
    items, _ = game_map.ocr_region(img, strip)
    return _parse_refresh_used(items)


def _load_refresh_state(win):
    """读取当天刷新状态（角色维度持久化）：{"date","used","no_support"}。

    面板计数是游戏权威值；本状态用于跨启动记忆「次数用尽且无已实现
    任务」（下次任务启动直接跳过领取，用户 2026-11-21 规则）与 OCR
    读取失败时的兜底。跨天自动重置（每天 3 次）。
    """
    today = time.strftime("%Y-%m-%d")
    state = {"date": today, "used": 0, "no_support": False}
    entry = app_utils.char_state_get(REFRESH_STATE_KEY, win)
    if not isinstance(entry, dict) or entry.get("date") != today:
        return state
    try:
        state["used"] = max(0, min(REFRESH_LIMIT,
                                   int(entry.get("used") or 0)))
    except (TypeError, ValueError):
        pass
    state["no_support"] = entry.get("no_support") is True
    return state


def _save_refresh_state(win, used=None, no_support=None):
    """合并写入当天刷新状态（只更新传入字段；跨天从当天新状态起算）。"""
    state = _load_refresh_state(win)
    if used is not None:
        state["used"] = max(0, min(REFRESH_LIMIT, int(used)))
    if no_support is not None:
        state["no_support"] = bool(no_support)
    state["date"] = time.strftime("%Y-%m-%d")
    app_utils.char_state_set(REFRESH_STATE_KEY, win, state)


def _refresh_skip_reason(win):
    """任务启动门槛：当天刷新次数用尽且无已实现任务 → 不再领取。

    用户 2026-11-21 规则：3 次刷新用完仍没有已实现任务时，下次任务再
    启动即使未完成配置次数也不应再领取名望任务（卡片不会自己变化，
    再走一遍领取链路只会空跑）。刷新后出现过已实现任务时 no_support
    会被清除，下一轮仍正常领取。
    """
    state = _load_refresh_state(win)
    if state["used"] >= REFRESH_LIMIT and state["no_support"]:
        return (f"今日任务已刷新 {state['used']}/{REFRESH_LIMIT} 次"
                f"且无可领取的已实现任务，今日不再领取名望任务")
    return None


def _note_supported_found(win):
    """观察到已实现任务时清除「无支持任务」标记（跨启动跳过门槛失效）。"""
    if _load_refresh_state(win)["no_support"]:
        _save_refresh_state(win, no_support=False)


def _card_refresh_point(bgr, card_rect):
    """卡片右上角刷新按钮中心；未命中返回 (None, 分数)。

    实机 2026-11-21 标定：按钮中心 = (卡片右缘 -17, 卡片顶缘 +24)，
    模板 28x28 在 5 张可领卡上均 1.000；未解锁卡无按钮（0.371）。
    搜索条带只取卡片右上角 44x46，未命中不回退全帧（面板其余位置
    不会出现该按钮）。
    """
    _l, t, r, _b = card_rect
    region = (r - 45, t + 2, r - 1, t + 48)
    score, pt = game_map.best_match_np(bgr, REFRESH_ICON, region=region)
    if score < REFRESH_THRESHOLD:
        return None, score
    return pt, score


def _wait_refresh_applied(win, anchor_rect, card, used_before):
    """等待刷新点击生效，返回 (是否生效, 已用次数, 描述)。

    生效信号（实测二选一）：顶部计数 X 增加（权威）或该卡标题变化
    （计数 OCR 偶发失败时兜底）。超时未生效**不得重复点击**——点击
    可能已扣次数只是界面未刷新，重试会白耗当天次数；调用方直接结束
    刷新链，下一轮任务启动重新判定。
    """
    deadline = time.time() + REFRESH_APPLY_TIMEOUT
    while time.time() < deadline:
        time.sleep(REFRESH_APPLY_INTERVAL)
        img = win.capture(force_activate=False)
        if img is None:
            continue
        used = _read_refresh_used(img, anchor_rect)
        if used is not None and used > used_before:
            return True, used, f"刷新计数 {used_before}→{used}/{REFRESH_LIMIT}"
        items, _ = game_map.ocr_region(img, card["rect"])
        title = _card_title(items, card["rect"])
        if title and title != card["title"]:
            return True, used_before + 1, (
                f"卡片 r{card['row']}c{card['col']} 已刷新为「{title}」")
    return False, used_before, "刷新点击未确认（计数与卡片均未变化）"


def _refresh_until_supported(win, anchor_rect, cards, img):
    """任务栏无已实现任务时逐卡刷新，直到出现已实现任务或次数用尽。

    用户 2026-11-21 规则：刷新按钮在每个卡片右上角、每次只重掷该卡；
    刷新后重新识别面板全部卡片。优先刷新尚未刷过的可领卡（5 张卡 ×
    每天 3 次足够覆盖），出现已实现任务立即返回。次数用尽仍无已实现
    任务 → 写入当天 no_support 状态（下次启动跳过领取）。
    返回 (cards, anchor, img, 描述)；cards=None 表示仍未找到。
    """
    state = _load_refresh_state(win)
    used = state["used"]
    used_ocr = _read_refresh_used(img, anchor_rect)
    if used_ocr is not None:
        used = max(used, used_ocr)  # 面板权威值；OCR 低读时以本地记录兜底
    if used >= REFRESH_LIMIT:
        _save_refresh_state(win, used=REFRESH_LIMIT, no_support=True)
        return None, None, None, (
            f"今日任务已刷新 {used}/{REFRESH_LIMIT} 次，仍无已实现任务"
            f"——今日不再领取名望任务")
    log(f"[名望] 任务栏无已实现任务，开始刷新卡片"
        f"（今日已刷新 {used}/{REFRESH_LIMIT}）", "SYS")
    tried = set()
    notes = []
    while used < REFRESH_LIMIT:
        bgr = _bgr_frame(img)  # 复用最近一次扫描帧（调用方已截，不重复截窗）
        target = None
        # 标题未读出的卡最后再刷（可能恰是 OCR 漏读的已实现任务，
        # 先刷可读的其它卡，仍未找到再动它）
        ordered = sorted(cards, key=lambda c: (0 if c["title"] else 1,
                                               c["row"], c["col"]))
        for c in ordered:
            key = (c["row"], c["col"])
            if key in tried:
                continue
            pt, score = _card_refresh_point(bgr, c["rect"])
            if pt is None:
                continue
            target = (c, pt, score)
            break
        if target is None:
            notes.append("未找到可点击的刷新按钮")
            break
        card, pt, score = target
        tried.add((card["row"], card["col"]))
        human_click(win, pt[0], pt[1])
        log(f"[名望] 已点击卡片 r{card['row']}c{card['col']} 刷新按钮 "
            f"@({pt[0]},{pt[1]})（匹配 {score:.3f}，"
            f"今日第 {used + 1} 次）", "SYS")
        applied, used, desc = _wait_refresh_applied(win, anchor_rect, card,
                                                    used)
        notes.append(desc)
        if not applied:
            break  # 结果未知：不重复点击，防白耗当天次数
        _save_refresh_state(win, used=used)
        time.sleep(0.5)  # 刷新动画落定（计数可能先于卡片重绘更新）
        cards2, anchor2, img2 = _scan_panel_cards(
            win, timeout=REFRESH_RESCAN_TIMEOUT)
        if cards2 is None:
            notes.append("刷新后面板扫描失败")
            break
        cards, anchor_rect, img = cards2, anchor2, img2
        _target, task = _pick_card(cards)
        if task is None:
            # OCR 瞬态复扫（同领取首扫）：刷新后卡片重绘可能让首扫读不出
            # 标题；已实现任务必须扫到才能停止消耗当天刷新次数
            time.sleep(0.8)
            cards3, anchor3, img3 = _scan_panel_cards(
                win, timeout=REFRESH_RESCAN_TIMEOUT)
            if cards3 is not None:
                cards, anchor_rect, img = cards3, anchor3, img3
                _target, task = _pick_card(cards)
        log(f"[名望] 刷新后任务栏识别: {_card_summary(cards) or '(无)'}",
            "SYS")
        if task is not None:
            _save_refresh_state(win, used=used, no_support=False)
            notes.append(f"刷新后出现已实现任务「{task['title']}」")
            return cards, anchor_rect, img, "；".join(notes)
    if used >= REFRESH_LIMIT:
        _save_refresh_state(win, used=used, no_support=True)
        notes.append(f"今日刷新次数已用尽（{used}/{REFRESH_LIMIT}），"
                     f"今日不再领取名望任务")
    return None, None, None, "；".join(notes)


def _verify_claim(win, title, card_rect):
    """点击接取后的确认：接取按钮消失 或 任务进入追踪面板。

    返回 (状态, 描述)；状态：
    - "claimed"：接取按钮已消失 / 任务已进入追踪面板；
    - "daily_done"：出现「今日还请多加歇息，明日再来吧」——今日任务
      已全部完成（用户 2026-11-15 规则）；
    - "unconfirmed"：超时未确认（调用方按已点击处理，避免重复点击接取）。

    今日全部完成提示与玄枢轶闻「少侠已经完成5次任务，请明天再来吧」
    同为**非标准对话框提示**（无标准边框，对话模板门不命中）——不能
    用对话框模板门控，须像玄枢领取校验那样每轮直接区域 OCR 对话区
    （2026-11-15 用户指正）。提示**先于**接取按钮判定：命中即认定
    今日全部完成，无需等满确认窗口（面板仍在场时提示叠加在卡片区上，
    「接取按钮消失=已领取」的信号会被干扰）。
    """
    deadline = time.time() + CLAIM_VERIFY_TIMEOUT
    next_track = 0.0
    region = (card_rect[0] - 4, card_rect[1] - 4,
              card_rect[2] + 4, card_rect[3] + 4)
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        bgr = _bgr_frame(img)
        # 今日全部完成提示：非标准对话框，直接区域 OCR（同玄枢
        # DAILY_LIMIT_TEXT 检测，见函数说明）
        items, _ = game_map.ocr_region(img, task_tracker.DIALOG_REGION)
        if _daily_full_dialog_present(items):
            return "daily_done", (f"点击「{title}」接取后出现"
                                  f"「{DAILY_FULL_TEXTS[0]}，"
                                  f"{DAILY_FULL_TEXTS[1]}」")
        pt = game_map.match_frame_np(bgr, PANEL_JIEQU_ICON,
                                     threshold=PANEL_JIEQU_THRESHOLD,
                                     region=region, fallback=False)
        if pt is None:
            return "claimed", "接取按钮已消失"
        now = time.time()
        if now >= next_track:
            next_track = now + 1.5
            # 先以追踪面板标题条模板在场为门：山河名望面板左缘竖牌
            # 文字同为「山河名望」，面板未关且追踪行未渲染时会误判
            if task_tracker.track_content_region(np.asarray(img)) is not None:
                items, img_np = task_tracker.ocr_track(img)
                if task_tracker.has_task_in(items, img_np, title):
                    return "claimed", "任务已进入追踪面板"
        time.sleep(0.5)
    return "unconfirmed", "接取按钮仍在且追踪面板未出现任务"


def _daily_full_dialog_present(items):
    """对话框文案是否为「今日还请多加歇息，明日再来吧」（今日全部完成）。

    items：对话框区域 OCR 行；匹配走 _dialog_text_present（逐行 + 全文
    拼接的模糊匹配，抗 OCR 单字误读/拆行）。
    """
    return any(_dialog_text_present(items, txt) for txt in DAILY_FULL_TEXTS)


def _close_shanhe_panel_safely(win, reason, clear_dialog=True):
    """结束前关闭山河名望面板（可选清标准对话框 + 右键标题牌，最多 3 次）。

    两种结束路径共用（用户规则）：今日任务全部完成（2026-11-15）、
    任务栏无已实现任务（2026-11-17）——残留面板会遮挡后续任务的追踪
    面板与对话框区，且任务已结束不会再有领取动作处理它。面板未打开时
    _close_shanhe_panel 直接按成功返回（结束路径的防御性检查）。
    今日全部完成提示是非标准对话框（无标准边框，同玄枢「请明天再来」
    提示）——daily_done 路径先按模板门控清一次标准对话框（若恰有其它
    标准对话在场），再右键面板标题牌关闭面板；关闭失败最多重试 2 次
    （漂浮提示文字可能短暂遮挡/吞点击，_close_shanhe_panel 每次都先
    复核面板仍在才右键，重试幂等）。
    clear_dialog=False：无已实现任务路径**不得**清对话框——领取面板
    在场时点屏幕中间 (689,415) 恰落在中间列「接取」按钮附近
    (688,423)，一旦对话框模板对面板误命中就会误领未实现任务；该路径
    只右键标题牌关闭。reason：日志前缀（结束原因）。返回关闭结果描述。
    """
    if clear_dialog:
        had, _clicked = clear_blocking_dialog(win, "名望")
        if had:
            log(f"[名望] {reason}：已关闭在场的标准对话框", "SYS")
    desc = "山河名望面板未打开"
    for attempt in (1, 2, 3):
        ok, desc = _close_shanhe_panel(win)
        if ok:
            break
        log(f"[名望] {reason}：{desc}，第 {attempt} 次重试关闭面板", "WARN")
        if clear_dialog:
            clear_blocking_dialog(win, "名望")
        time.sleep(0.5)
    return desc


# 卡片标题模糊匹配阈值：已实现标题全为 4 字，OCR 单字替换误读的相似度
# 恰为 0.75——2027-01-02 实机「不灭明灯」被稳定读成「不天明灯」5 次
# （2026-12-31 四次、2027-01-02 一次），旧 0.8 阈值下高级卡漏配被跳过。
# 交叉验证：24 个已实现标题两两相似度 <0.7；日志全部 50 种真实卡片标题
# 在 0.75 下只新增这一组命中（其余未实现标题最高 0.4），不会误领。
CARD_TITLE_MATCH_THRESHOLD = 0.75


def _title_match_score(text, title):
    """标题模糊相似度（0~1）：窗口长度 ±3 字的最高 difflib 比例。

    与 dialog_common._fuzzy_contains 同窗口语义（抗 OCR 误读/多/少字），
    但步长 1 且返回分数：精确窗口必须拿满分，多标题命中时高分者胜
    （同 repair._dialog_score 教训：不能首个命中即返回）。
    """
    n = len(title)
    if n == 0 or not text:
        return 0.0
    if n > len(text):
        return difflib.SequenceMatcher(None, text, title).ratio()
    best = 0.0
    for size in range(max(1, n - 3), n + 4):
        if size > len(text):
            continue
        for i in range(0, len(text) - size + 1):
            window = text[i:i + size]
            sm = difflib.SequenceMatcher(None, window, title)
            if sm.real_quick_ratio() < best or sm.quick_ratio() < best:
                continue
            r = sm.ratio()
            if r > best:
                best = r
    return best


def _match_card_task(card):
    """卡片 → 相似度最高的已实现任务定义，返回 (score, task) 或 (0.0, None)。

    级别门沿用领取规则：任务定义级别为 None = 不限定级别；两端都有
    级别时必须一致。同分按 CLAIM_TASKS 表序先到先得。
    """
    ntitle = norm_text(card.get("title") or "")
    if not ntitle:
        return 0.0, None
    best_score, best_task = 0.0, None
    for task in CLAIM_TASKS:
        if (task["level"] is not None and card.get("level") is not None
                and card["level"] != task["level"]):
            continue
        score = _title_match_score(ntitle, norm_text(task["title"]))
        if score >= CARD_TITLE_MATCH_THRESHOLD and (
                best_task is None or score > best_score):
            best_score, best_task = score, task
    return best_score, best_task


def _pick_card(cards):
    """从卡片列表选定第一个可用的**已实现任务**卡（含其任务定义）。

    优先级：级别（高级>中级>初级）→ 卡片行序 → 列序。级别未知（任务定义
    或卡片 OCR 为 None）时按卡片实际级别参与排序，都不详排最后，不阻断
    标题匹配。标题模糊匹配 CARD_TITLE_MATCH_THRESHOLD，同一张卡命中
    多个已实现标题时相似度最高者胜。返回 (card, task) 或 (None, None)。
    """
    best = None  # (sort_key, card, task)
    for c in cards:
        if not c["title"]:
            continue
        _score, task = _match_card_task(c)
        if task is None:
            continue
        lv = c["level"] or task["level"]
        rank = LEVEL_PRIORITY.index(lv) if lv in LEVEL_PRIORITY \
            else len(LEVEL_PRIORITY)
        key = (rank, c["row"], c["col"])
        if best is None or key < best[0]:
            best = (key, c, task)
    if best is None:
        return None, None
    return best[1], best[2]


def _task_list_desc():
    """已实现任务列表文案（日志/失败提示用）。"""
    return "、".join(f"{t['level'] or '任意'}「{t['title']}」"
                     for t in CLAIM_TASKS)


def claim_panel_task(win):
    """在山河名望任务栏中识别并领取第一个可用的已实现任务。

    已实现：高级「蛟魔复仇」「沙海迷踪」「蛟魔探秘」「五庄封印」
    「沙都修罗」（CLAIM_TASKS）。流程：扫描
    6 卡（级别+标题）→ 按 高级>中级>初级 + 卡片顺序选定目标（未找到
    时 1s 后复扫一次，防 OCR 瞬态）→ 在该卡内匹配接取按钮并点击 →
    确认（按钮消失/任务进追踪面板）。
    返回 (状态, 描述)；状态：claimed 已点击领取 / daily_done 今日任务
    已全部完成（点击接取后出现「今日还请多加歇息，明日再来吧」，已
    关闭山河名望面板，用户 2026-11-15 规则）/ not_found 无已实现任务 /
    fail 面板或接取按钮未找到。
    """
    cards, anchor, img = _scan_panel_cards(win)
    if cards is None:
        return "fail", f"未找到山河名望任务栏（锚点 {PANEL_MAODIAN_ICON} 未命中）"
    summary = _card_summary(cards)
    log(f"[名望] 任务栏识别: {summary or '(无)'}", "SYS")

    target, task = _pick_card(cards)
    if target is None:
        # 一次复扫：卡片渲染/OCR 瞬态可能漏读标题，复扫仍无才判不存在
        log(f"[名望] 首次扫描未找到已实现任务（{_task_list_desc()}），"
            f"1s 后复扫", "WARN")
        time.sleep(0.8)
        cards2, anchor2, img2 = _scan_panel_cards(win, timeout=3.0)
        if cards2 is not None:
            cards, anchor, img = cards2, anchor2, img2
            summary = _card_summary(cards)
            log(f"[名望] 任务栏复扫识别: {summary or '(无)'}", "SYS")
            target, task = _pick_card(cards)
    refresh_info = ""
    if target is None:
        # 无已实现任务：先刷新卡片（每角色每天 3 次，用户 2026-11-21 规则）
        rcards, ranchor, rimg, refresh_info = _refresh_until_supported(
            win, anchor, cards, img)
        if rcards is not None:
            cards, anchor, img = rcards, ranchor, rimg
            summary = _card_summary(cards)
            target, task = _pick_card(cards)
    if target is not None:
        _note_supported_found(win)
    if target is None:
        return "not_found", (f"任务栏未找到已实现任务"
                             f"（{_task_list_desc()}），"
                             f"当前卡片: {summary or '(无)'}"
                             + (f"；{refresh_info}" if refresh_info else ""))

    title, level = task["title"], task["level"]
    level_desc = level or "不限级别"
    card = target["rect"]
    bgr = _bgr_frame(img)
    region = (card[0] - 4, card[1] - 4, card[2] + 4, card[3] + 4)
    score, pt = game_map.best_match_np(bgr, PANEL_JIEQU_ICON, region=region)
    if score < PANEL_JIEQU_THRESHOLD:
        return "fail", (f"「{title}」卡片内未找到接取按钮"
                        f"（最佳匹配 {score:.3f}，阈值 {PANEL_JIEQU_THRESHOLD}）")
    human_click(win, pt[0], pt[1])
    log(f"[名望] 已点击{level_desc}任务「{title}」的接取按钮 @({pt[0]},{pt[1]})"
        f"（匹配 {score:.3f}）", "SYS")
    vstate, vinfo = _verify_claim(win, title, card)
    if vstate == "daily_done":
        # 今日任务已全部完成（用户 2026-11-15 规则）：关闭山河名望
        # 面板，结束本次任务——不计数、不再重试领取
        cdesc = _close_shanhe_panel_safely(win, "今日全部完成")
        log(f"[名望] {vinfo}——今日山河名望任务已全部完成，{cdesc}", "SYS")
        return "daily_done", f"{vinfo}——今日任务已全部完成（{cdesc}）"
    if vstate == "claimed":
        return "claimed", f"已领取{level_desc}任务「{title}」（{vinfo}）"
    return "claimed", (f"已点击{level_desc}任务「{title}」的接取按钮，未检测到"
                       f"确认信号（{vinfo}）——按已领取处理，不重复点击")


def _dismiss_claim_dialog(win, timeout=CLAIM_DIALOG_TIMEOUT):
    """领取后对话框：先点已知选项，无选项才点屏幕中间关闭（可多屏）。

    用户 2026-11-10 规则：接取后出现的对话框用对话框门控判定；带
    绿字选项的对话（如五庄封印「这该怎么办呢，好担心」→「是武尊神
    遣我过来帮忙的。」）必须点选项——点屏幕中间不会关闭选项对话。
    无选项台词复用 dialog_common.clear_blocking_dialog（模板命中才点，
    点后复检模板消失，最多 3 屏）。
    返回 (是否检测并处理, 描述)。
    """
    deadline = time.time() + timeout
    handled = False
    while time.time() < deadline:
        img = win.capture(force_activate=False)
        if img is None:
            time.sleep(0.5)
            continue
        if dialog_frame_score(img) >= DIALOG_FRAME_THRESHOLD:
            items, img_np = game_map.ocr_region(img,
                                                task_tracker.DIALOG_REGION)
            if _click_known_dialog_option(win, items, img_np):
                handled = True
                time.sleep(0.5)  # 让下一屏渲染后再判定
                continue
            had, _clicked = clear_blocking_dialog(win, "名望")
            if had:
                return True, "领取对话框已通过对话框门控点屏幕中间关闭"
        elif handled:
            return True, "领取后对话选项已处理，对话框已关闭"
        time.sleep(0.5)
    if handled:
        return True, "领取后对话选项已处理（对话框可能仍有多屏）"
    return False, "未检测到领取对话框（可能已自动关闭）"


def _task_in_tracker(win, img=None):
    """追踪面板是否出现「山河名望」任务。

    先要求追踪面板标题条模板命中（track_content_region 非空）：面板
    未出现时 ocr_track 回退静态区域 (0,200,400,600)，而山河名望面板
    左缘竖牌文字同为「山河名望」，会被误判为任务存在（2026-11-10）。
    """
    if img is None:
        img = win.capture(force_activate=False)
    if img is None:
        return False
    if task_tracker.track_content_region(np.asarray(img)) is None:
        return False
    items, img_np = task_tracker.ocr_track(img)
    return task_tracker.has_task_in(items, img_np, TASK_TITLE)


def _close_shanhe_panel(win):
    """山河名望面板若仍打开则关闭（右键左侧竖排标题牌）。

    领取后面板通常随对话框关闭；未自动关闭时面板覆盖对话区/任务追踪，
    会干扰后续跟踪与对话 OCR。复用「右键面板标题牌关闭」方式（人物
    属性面板同法实测有效）；关闭失败只告警不阻断。
    返回 (是否已关闭, 描述)。
    """
    img = win.capture(force_activate=False)
    if img is None:
        return False, "截图失败"
    score, pt = game_map.best_match_np(_bgr_frame(img), CLAIM_SHANHE_ICON)
    if score < CLAIM_SHANHE_THRESHOLD:
        return True, "山河名望面板未打开"
    log(f"[名望] 山河名望面板仍打开，右键标题牌关闭 @({pt[0]},{pt[1]})",
        "INFO")
    human_click(win, pt[0], pt[1], button="secondary")
    deadline = time.time() + 2.0
    while time.time() < deadline:
        time.sleep(0.4)
        img = win.capture(force_activate=False)
        if img is None:
            continue
        s2, _pt2 = game_map.best_match_np(_bgr_frame(img), CLAIM_SHANHE_ICON)
        if s2 < CLAIM_SHANHE_THRESHOLD:
            return True, "山河名望面板已关闭"
    return False, "山河名望面板关闭失败（右键标题牌未生效）"


def _open_claim_panel(win, race):
    """前往领取点并打开山河名望任务面板（第一阶段入口链）。

    面板已打开时直接返回（重试/诊断时不重复走领取链）。
    名望唯一领取路线（用户 2026-11-16 规则：移除小地图快捷开关，一律
    走小地图快捷领取）：打开种族地图小地图（已在目标地图则直接开小地图，
    否则经世界地图）→ 勾选任务筛选 → 点固定位置黄色任务 NPC 名 →
    取消任务筛选并关闭小地图（2026-11-30 用户规则，见
    navigate_to_claim_by_map_label）→ 等游戏自动寻路到达并自动打开
    对话框 → 点绿色选项「开启山河名望志」；鬼族谛听到达即直接打开
    领取面板（无对话框，2026-12-07 用户规则）。人族同魔族/仙族：
    长安瑶姬之魂自动对话框 → 点「开启山河名望志」（2026-12-30 实机）。
    race：已判定的种族（决定领取点配置）。
    返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本轮（等待战斗结束）"
    claim = CLAIM_POINTS.get(race)
    if claim is None:
        return False, f"{race}领取流程待补充（当前仅实现 {'、'.join(CLAIM_POINTS)}）"
    img = win.capture(force_activate=False)
    if img is not None and _find_panel_anchor(_bgr_frame(img)) is not None:
        return True, "山河名望面板已打开"
    debug_overlay.set_phase("前往领取点")
    ok, info = navigate_to_claim_by_map_label(win, claim)
    if not ok:
        return False, info
    debug_overlay.set_phase("领取任务")
    # 黄字点击后游戏自动寻路/传送，到达后自动打开对话框：只等对话框并
    # 点选项（不做 Alt+4/坐标到达判定/NPC 模板/点屏——世界点击会取消
    # 自动寻路）
    return _claim_and_open_panel(win, claim,
                                 timeout=MAP_CLAIM_ARRIVE_TIMEOUT)


# ============================== 任务对话表 ==============================

# ---- 任务执行对话（类似 xuanshu.DIALOG_OPTION_MAP：对话框文案 → 绿色选项）----
# 逐条按游戏原文维护（用户 2026-11-10 提供）；文案匹配走 _dialog_text_present
# 模糊匹配（逐行 + 全文拼接），选项匹配走 _click_green_option_once。
# 值可以是字符串，也可以是**候选选项元组**：同一句对话可能出现不同选项
# （按顺序逐个尝试，点到哪个算哪个）——如蛟魔复仇的
# 「逆天魔大将派我前来」与「<山河名望>」。
DIALOG_OPTION_MAP = {
    "黑水河深，不如蛟魔之心。": ("逆天魔大将派我前来", "<山河名望>"),
    "血海深仇，永世不忘，不报此仇，誓不为蛟。":"是逆天魔遣我过来帮忙的。",
    "代天巡守，来者何人？":"这里不是你们该来的地方！",
    "少侠准备好清理地图了吗？":"我已经准备好了",
    "嗯？你是何人？":"请问你是，沙蛇一族的吗？",
    "也许世人早已经忘记了我们，这可是一件好事。":"逆天魔派我过来帮忙。",
    "幽幽的缝隙，混杂着混沌气息的黑水从里面缓缓溢出。":"尝试清理",
    "老头子我最喜欢的，就是在这里钓鱼了~":"请将鱼竿借我一用！",
    # 星魂归位（2026-11-17 实机）：星官角木蛟开场选「是武尊神遣我过来帮忙的。」
    # 后传送到四象禁地；到达星宿石的归位确认对话（状态机也点，表作兜底——
    # 任务在场时表让位给状态机，防抢先点击跳过 _done/phase，2026-12-09）
    "卦象显示，东方七宿": "是武尊神遣我过来帮忙的。",
    "感觉差不多到对应的星位": "星魂归位！",
    "这该怎么办呢，好担心":"是武尊神遣我过来帮忙的。",
    "大事不妙！蟠桃园内大量的蟠桃树遭":"是武尊神遣我过来帮忙的。",
    "那个又唠叨又烦人的破龙王，天庭将这么重要的东海元石托付给他，居":"是武尊神遣我过来帮忙的。",
    "糟糕，水晶丛林竟真被混沌缠上了，得赶快净化这些混沌！":"马上净化水晶丛林上的混沌。",
    "咱们魔族的风格就是：有肉一块吃，有酒一块喝，至于有怪，还是你自己杀":"<山河名望>",
    "这群手下真是越来越难管了，我让他们凿点石头给俺，这叫凿石头吗？":"是逆天魔遣我过来帮忙的。",
    "总有人和我说火云戈壁里有什么城啥的，俺寻思这也不可能啊，他们一族不":"逆天魔大人派我过来帮忙",
    "有肉咱们一块吃，有酒咱们一块喝。":"牛魔王大人，逆天广大将派我前来见您。",
    # 魔王重聚（2026-11-15 实机）：魔王护卫战后把传音石交给魔王
    # （大大王/盘丝娘等开场「那老牛派你过来…」；魔王二大王 2026-12-18
    # 实机开场为「老牛派过来的？稀客啊！」，同一交付选项，须单独收录）
    "那老牛派你过来":"这是牛魔王遣我送来的传音石。",
    "老牛派过来的":"这是牛魔王遣我送来的传音石。",
    "多么怀念当年俺们七个，还有小白，唉，都是往事了啊，但俺答应过的，俺":"是逆天魔遣我过来帮忙的。",
    "这天上来的消息应该还挺准的吧，俺也没那么指望吃上，可他们也别想吃上":"是逆天魔遣我过来帮忙的。",
    # 三尸为乱（鬼族，2026-12-28 实机）：阴律司判官开场三选项
    # （为何不能随意使用三尸法术/谛听大人派我过来帮忙/我只是路过）选
    # 谛听大人派我过来帮忙；平顶山诡异墓碑对话（陈旧的墓碑，裂缝中
    # 似乎有些东西在蠕动）选「给他拽出来！」触发鬼手寻踪小游戏
    "居然又有人在凡间肆意使用三尸法术":"谛听大人派我过来帮忙。",
    "陈旧的墓碑":"给他拽出来！",
    # 正邪可判（鬼族，2026-12-28 实机）：被偷袭 NPC（影长叹/阴三川，
    # 文案一致）开场三选项（究竟发生了什么/谛听大人派我来帮您/我只是
    # 路过）选「谛听大人派我来帮您。」（注意与三尸为乱「帮忙」用字不同）
    "竟然有人偷袭我，明明不该有人知道我来了这里。":"谛听大人派我来帮您。",
    # 织云布雾（仙族，2026-12-30 实机）：天宫织云女仙三选项（天界云雾
    # 竟是人工布下的？/武尊神遣我过来帮忙一下。/我路过，溜达溜达。）
    # 选第二个 → 无选项台词「请乘上织云小舟在蟠桃园的（…）处布下云雾。」
    "近日沾染上浊气的彩云越来越多":"武尊神遣我过来帮忙一下。",
    # 地狱永镇（鬼族，2026-12-30 实机）：地狱迷宫四层(6,19)马面开场三
    # 选项（地狱封印是什么？/谛听大人派我来帮您。/我只是路过，不关我事）
    # 选第二个拿狱守令去地狱迷宫一层修补封印
    "少侠来得及时，请少侠助我加固地狱之封印。":"谛听大人派我来帮您。",
    # 取人参果（仙族，2026-12-30 实机）：五庄观清风三选项（人参果和西方
    # 魔窟有什么关系？/武尊神遣我过来帮忙一下。/我路过，溜达溜达。）选
    # 第二个；人参果树对话「请在人参果树下打坐，催动法力将奇怪的人参果
    # 摇下来。」两选项选「开始打坐催动法力。」（点击后 arm 小游戏窗口）
    "人参果三千年一开花":"武尊神遣我过来帮忙一下。",
    "请在人参果树下打坐":"开始打坐催动法力。",
    # 不灭明灯（鬼族，2026-12-30 实机）：兰若寺(144,80)兰若寺大师姐开场
    # 三选项（业火灯为何燃烧的如此凶猛？/谛听大人派我前来帮忙。/我只是
    # 路过，不关我事。）选第二个 → 无选项台词「我兰若寺湖水能缓和业火
    # 之力…」（DIALOG_SKIP_TEXTS 点屏推进）
    "业火灯近日燃烧的越来越猛烈了":"谛听大人派我前来帮忙。",
    # 钓者丹心（人族，2026-12-30 实机）：女儿村翠花三选项（女儿村的草药
    # 都有剧毒吗？/是瑶姬大人遣我过来帮忙的。/我路过，溜达溜达。）选第二
    # 个 → 无选项台词「原来是少侠…找到姜小丫那丫头，取几株莲星草回来吧。」
    # （正文内嵌绿字 姜小丫/莲星草，剧情兜底点文字行推进）；姜小丫三选项
    # （钓鱼跟大英雄有什么关系？/看我的吧！/还是先做一下心理准备吧！）
    # 选「看我的吧！」→ 弹出钓鱼小游戏窗口（点击后 arm 窗口检测）
    "药园里那些平时没有毒性的药草":"是瑶姬大人遣我过来帮忙的。",
    "小鱼儿呀小鱼儿":"看我的吧！",
    # 祸世妖姬（人族，2026-12-31 实机）：方寸大殿菩提祖师开局三选项
    # （过来瞧瞧菩提祖师有什么需要帮忙的？<山河名望>/剧情任务/久仰久仰）
    # 选第一项；第二屏三选项（什么是一梦百日/是瑶姬大人遣我过来帮忙的/
    # 我路过，溜达溜达）选第二项（与钓者丹心翠花同选项文案，游戏原文
    # 无句号，按子串匹配）
    "要善于从最简单的事情中":"过来瞧瞧菩提祖师有什么需要帮忙的？",
    "少侠为我人族立下诸多功劳":"是瑶姬大人遣我过来帮忙的",
    # 受刑星官（仙族，2026-12-31 实机）：天宫昴日星君开场三选项（星官为何
    # 受罚？/武尊神遣我过来帮忙一下。/我路过，溜达溜达。）选第二个 →
    # 无选项台词「大家都是守护白虎天牢的星君…代为检查六位星官是否有
    # 异常之举。」（DIALOG_SKIP_TEXTS 点屏推进）
    "这么多年，那几位星官":"武尊神遣我过来帮忙一下。",
    # 紊乱兽元（魔族，2027-01-01 实机）：盘丝娘娘第一屏三选项（<山河名望>/
    # 请教技能/久仰久仰）选第一项；第二屏三选项（原来修炼兽元不可操之过
    # 急？/是逆天魔遣我过来帮忙的。/我路过，溜达溜达。）选第二项 →
    # 无选项台词点屏推进；到达狮驼岭点击紊乱兽元后的对话（和我一起，
    # 获取无穷的力量吧；两选项 接受净化吧！/取消）选「接受净化吧！」
    # 触发净化战斗。
    "先天迷人的身段只是一方面":"<山河名望>",
    "真是气煞我也，让他们修炼兽元的时候收着点":"是逆天魔遣我过来帮忙的。",
    "和我一起，获取无穷的力量吧":"接受净化吧！",
    # 兰若灯火（初级，2027-01-01 实机）：兰若寺(84,54) 兰若寺大师姐开场三
    # 选项（为什么兰若寺的弟子都用灯笼呢？/谛听大人派我过来帮忙。/我只是
    # 路过，不关我事。）选第二个；清理阶段点追踪绿字后两选项对话「少侠
    # 可以开始清理灯笼了吗。」选「我已经准备好了」（点击后 arm 清理灯笼
    # 小游戏面板检测，见 minigames/mingwang_lanruo.py）
    "库存的灯笼都发霉了": "谛听大人派我过来帮忙。",
    "少侠可以开始清理灯笼了吗": lanruo.LR_ARM_OPTION,
    # 清藤苏生（初级，2027-01-01 实机）：蓬莱·瀛洲(85,64) 蓬莱掌门两屏三
    # 选项对话依次选「<山河名望>」（另两项 师门事务/取消）与「发生何事？」
    # （另两项 给我讲讲龙首木的故事吧。/我只是路过。）；到达枯藤 (>18, 20)
    # 处两选项对话「一根枯黄的藤蔓，看上去毫无生机。」选「将灵泉倾倒其上」
    # （另 取消）→ 任务完成
    "甘霖滋养万物": "<山河名望>",
    "龙首木的藤蔓竟然开始有枯萎之状": "发生何事？",
    "一根枯黄的藤蔓": "将灵泉倾倒其上",
    # 药园虫患（初级，2027-01-01 实机）：女儿村(238,51) 菖小蒲开场三选项
    # （女儿村的草药都有剧毒吗/是瑶姬大人遣我过来帮忙的。/我路过，溜达
    # 溜达。）选第二个；随后点追踪绿字「菖小蒲」→ 两选项「请少侠帮忙消灭
    # 毒虫吧！」选「开始吧！」（点击后弹出拍毒虫面板，见 mingwang_yaoyuan）
    "药园的毒草真是越长越多了": "是瑶姬大人遣我过来帮忙的。",
    "请少侠帮忙消灭毒虫吧": "开始吧！",
    # 魔窟练兵（魔族·中级，2027-01-02 实机）：魔王寨(75,42) 牛魔王第一屏与
    # 凿石造像同文同选项（选「<山河名望>」，表已收录上方）；第二屏「一群懒得
    # 要死的家伙…」三选项（为何要操练？/是逆天魔遣我过来帮忙的。/我路过，
    # 溜达溜达。）选「是逆天魔遣我过来帮忙的。」；第三屏「那正好，俺来出招…」
    # 两选项（看我的吧！/还是先做一下心理准备吧！）选「看我的吧！」→ 传送到
    # 大唐边境弹出「魔王军点兵」小游戏面板（见 minigames/mingwang_moku.py）。
    "一群懒得要死的家伙": "是逆天魔遣我过来帮忙的。",
    "那正好，俺来出招": "看我的吧！",
}

# ---- 点击屏幕中间推进的对话（同玄枢轶闻/客栈的跳过对话表机制）----
# 键 = 对话框文案（_dialog_text_present 模糊匹配：逐行 + 全文拼接，抗
# OCR 误读/换行拆分；用有辨识度的短句即可），值 = 命中后一次连点屏幕
# 中间的次数（多屏剧情台词无需枚举后续屏文案，漏推进由下一轮询 OCR
# 自愈）。仅用于**无绿字选项**的 NPC 剧情台词：带选项对话必须先命中
# DIALOG_OPTION_MAP（follow 内层顺序：选项表 → 跳过表 → 通用选项 →
# 剧情兜底），本表不会抢点选项对话。未收录的未知剧情对话仍由
# StoryDialogDismisser 兜底（1 次/秒慢速推进），本表用于加速已知多屏
# 对话（2026-11-10 用户要求与玄枢轶闻对齐）。
# 2026-11-10 实机（仙族五庄封印·五庄观 NPC 明月）：风暴封印线索。
DIALOG_SKIP_TEXTS = {
    "我倒是担心风暴的封印": 1,
    # 星魂归位（2026-11-17 实机）：选「是武尊神遣我过来帮忙的。」后的
    # 无选项说明台词，点一次推进后自动传送四象禁地
    "少侠不愧是武尊神看重之人": 1,
    # 魔王重聚（2026-11-15 实机）：魔王护卫战后台词 + 魔王三大王收尾台词
    "本事不错，俺家主人愿意见你一面": 1,
    "哼，不知道老牛吸取了之前失败的教训": 1,
    "来来来，俺有件要紧事托付给你":3,
    # 三尸为乱（2026-12-28 实机）：阴律司判官交代台词（无选项，内含
    # 「诡异墓碑」绿字链接，点屏推进即可，寻路走追踪面板链接）
    "少侠来的正好，以您的本事": 1,
    # 正邪可判（2026-12-28 实机）：被偷袭 NPC 交代台词（无选项，点屏
    # 推进后追踪切换到「使用追踪符…」阶段）
    "咳咳，虽然我是被偷袭": 1,
    # 织云布雾（2026-12-30 实机）：织云女仙交代布云坐标台词与三处布完
    # 收尾台词（均无选项，点屏 1 次推进；布云阶段主要由状态机共享
    # _seal_dialog_blocking 推进，本表作通用对话链兜底）
    "请乘上织云小舟在蟠桃园的": 1,
    "有劳少侠，云雾已全部布好": 1,
    # 取人参果（2026-12-30 实机）：清风交代台词、摇落失败的复挑对话
    # （「这次没有成功摇落人参果，请少侠再接再厉，不屈不挠，再次挑战！」
    # ——点屏关闭后失败面板标题重新可见，看门狗才关面板重走）、摇落
    # 成功收尾台词（均无选项，点屏 1 次推进）
    "三界上下，人参果树便只有这一棵": 1,
    "这次没有成功摇落人参果": 1,
    "少侠已成功将奇怪的人参果摇落": 1,
    # 不灭明灯（鬼族，2026-12-30 实机）：选「谛听大人派我前来帮忙。」后
    # 兰若寺大师姐的无选项交代台词（实测全白字，屏幕中心 (689,415) 落在
    # 第二行正文上点屏即关；鬼水/回放对话由状态机 mingwang_mingdeng 处理）
    "我兰若寺湖水能缓和业火之力": 1,
    # 祸世妖姬（人族，2026-12-31 实机）：菩提祖师交代猎杀任务的无选项
    # 台词（点屏推进后追踪切换为猎杀文案）；战斗胜利后的角色自白台词
    # 「这下可以向菩提祖师复命了！」（无选项，点屏关闭后任务完成）
    "那便请少侠去四处巡逻一番": 1,
    "这下可以向菩提祖师复命了": 1,
    # 受刑星官（仙族，2026-12-31 实机）：昴日星君交办台词（无选项）
    "大家都是守护白虎天牢的星君": 1,
    # 紊乱兽元（魔族，2027-01-01 实机）：领取后逆天魔台词、盘丝娘娘第三屏
    # 无选项台词（选「是逆天魔遣我过来帮忙的。」后）与战败台词「快滚，
    # 看老子给这具身体，带来他想都不敢想的力量！？」（均无选项点屏推进）
    "少侠可前往盘丝洞": 1,
    "少侠的本事，我自然是信的过的": 1,
    "快滚，看老子给这具身体": 1,
    # 兰若灯火（2027-01-01 实机）：领取后谛听台词、兰若寺大师姐两屏无选项
    # 交代台词、清理失败台词（均无选项，点屏 1 次推进；清理阶段流程由
    # 对话表 + 小游戏闭环接续）
    "请少侠前去协助兰若寺大师姐": 1,
    "一批库存的灯笼无人看管": 1,
    "当少侠准备好时": 1,
    "好像清理的不是很干净": 1,
    # 兰若灯火清理成功收尾台词（无选项，点屏关闭；追踪面板随后消失）
    "这批库存的灯笼都清理成功了": 1,
    # 清藤苏生（2027-01-01 实机）：蓬莱掌门两屏三选项对话后的五屏无选项
    # 台词（均点屏 1 次推进）。注意领取后沧浪君台词「蓬莱掌门似乎遇上了
    # 麻烦，快去看看吧。」与追踪文案同文——**不得收录**：skip 表按 OCR
    # 全文匹配，行走中追踪行同样命中会点屏取消自动寻路（由剧情兜底推进）
    "少侠，大事不好": 1,
    "如果藤蔓全部枯萎了会怎么样": 1,
    "昔年龙首木将蓬莱岛抬起": 1,
    "这么严重": 1,
    "万幸藤蔓枯萎的速度": 1,
    # 药园虫患（2027-01-01 实机）：领取后瑶姬之魂台词、菖小蒲交代玩法台词
    # （无选项，点屏 1 次推进）；拍毒虫完成对话「多谢少侠帮忙，这下药园的
    # 药草都能健康成长了！」（无选项，点屏关闭后追踪面板消失）
    "女儿村的菖小蒲似乎遇到了些麻烦": 1,
    "药园里的毒虫马上要出来进食": 1,
    "这下药园的药草都能健康成长": 1,
    "多谢少侠帮忙，这下药园的药草都能健康成长了！":1,
    # 魔窟练兵（魔族·中级，2027-01-02 实机）：领取后逆天魔台词「去看看魔王寨
    # 的牛魔王 有啥需要帮忙的。」（无选项，点屏推进并自动寻路）。注意与追踪
    # 文案「看看魔王寨的牛魔王有什么需要帮忙的。」区分（无「去」字），行走中
    # 追踪行不会误命中 skip 表。
    "去看看魔王寨的牛魔王": 1,
}


def _click_known_dialog_option(win, items, img_np):
    """DIALOG_OPTION_MAP 命中 → 点对应绿字（含沙海/净化/钓鱼 arm 副作用）。

    供 follow 的 extras 通道与领取后对话框处理共用（领取后「这该
    怎么办呢，好担心」→「是武尊神遣我过来帮忙的。」须点选项，点屏幕
    中间不会关闭选项对话）。表值支持候选选项元组：按顺序逐个尝试。
    返回是否已处理。
    """
    for dtxt, opts in DIALOG_OPTION_MAP.items():
        if dtxt == _xinghun_minigame.XH_ARRIVE_DIALOG_TEXT \
                and _xinghun_minigame.task_active(items):
            # 星魂归位「到达星宿石」确认对话只由状态机处理：表抢先点
            # 「星魂归位！」会跳过状态机的 _done/phase 推进，之后重复点
            # 同一星宿石链接卡死（2026-12-09 实机「心」归位）。本帧状态
            # 机未处理（选项未渲染等）时留待下一轮询，不抢点。
            continue
        if not _dialog_text_present(items, dtxt):
            continue
        if isinstance(opts, str):
            opts = (opts,)
        for opt in opts:
            if _click_green_option_once(win, items, img_np, opt, prefix="名望"):
                log(f"[名望] 对话「{dtxt}」→ 已点击「{opt}」", "SYS")
                if dtxt == SHAHAI_DIALOG_TEXT:
                    _arm_shahai_start()
                if dtxt == QINGXI_DIALOG_TEXT:
                    _arm_qingxi_start()
                if dtxt == guishou.GUISHOU_DIALOG_TEXT:
                    guishou._arm_guishou_check()
                _arm_mingwang_diaoyu_check(opt)
                _arm_renshenguo_check(opt)
                _arm_diaozhe_check(opt)
                if dtxt == lanruo.LR_ARM_DIALOG:
                    lanruo._arm_lanruo_check()
                return True
    return False


# ========================= 主循环 / 编排 / 诊断 =========================

FOLLOW_TIMEOUT = 300        # 跟踪任务总超时（秒；战斗等待时间不计入，同 xuanshu）


def _mingwang_green_picker(items, img_np):
    """名望追踪链接精确点击：五庄封印 → 蕴灵石头 → 老君丹房门口 → 星魂归位。

    星魂归位（minigames/xinghun.green_picker）：四象禁地阶段引擎若补点
    追踪绿字，只允许点「四象禁地」回中心，绝不点星宿石链接。
    织云布雾（minigames/mingwang_zhiyun._zhiyun_green_picker）：只点坐标
    链接下划线（「织云小舟」「天庭彩云」物品说明链接严禁点击）。
    地狱永镇（minigames/mingwang_diyu._diyu_green_picker）：只点坐标链接
    下划线（「狱守令」物品说明链接严禁点击）。
    不灭明灯（minigames/mingwang_mingdeng._mingdeng_green_picker）：只点
    「地下鬼岛」绿字链接（「东方鬼水」「南方鬼水」绿字说明严禁点击）。
    钓者丹心（minigames/mingwang_diaozhe._dz_green_picker）：只点「姜小丫」
    导航绿字（「莲星草」物品说明链接严禁点击）。
    紊乱兽元（minigames/mingwang_wenluan._wl_green_picker）：只点坐标链接
    下划线（「化兽珠」物品说明链接严禁点击）。
    清藤苏生（minigames/mingwang_qingteng._qt_green_picker）：只点「灵泉
    之下」导航绿字（「空玉瓶」物品说明链接严禁点击）。
    """
    for picker in (wuzhuang._seal_green_picker,
                   lingligao._pick_green_picker,
                   tiangong._tgqy_green_picker,
                   _xinghun_minigame.green_picker,
                   zhiyun._zhiyun_green_picker,
                   diyu._diyu_green_picker,
                   mingdeng._mingdeng_green_picker,
                   diaozhe._dz_green_picker,
                   wenluan._wl_green_picker,
                   qingteng._qt_green_picker):
        pt = picker(items, img_np)
        if pt is not None:
            return pt
    return None


def _handle_dialog_options(win, items, img_np):
    """名望任务对话表（extra_dialog_handler）：文案命中 → 点对应绿字。

    类似 xuanshu 内层轮询的 DIALOG_OPTION_MAP 处理，交由共享 follow_task
    的 extras 通道调用（优先级高于引擎内置表与剧情对话兜底）。
    沙海迷踪/净化水晶丛林入口选项点击成功后 arm 各自「开始」按钮检测
    窗口；蛟魔探秘钓鱼入口选项点击成功后 arm 小游戏窗口检测（与玄枢
    钓鱼同款闭环），失败结果面板看门狗（_maybe_retry_diaoyu_fail）
    在最前面处理——面板在场时须先关闭+重走，防其他处理器点击被拦截。
    沙海迷踪「开始」点击成功后 arm 小游戏弹窗检测
    （_maybe_play_shahai）：弹窗出现即阻塞执行「记住混沌」闭环到结束。
    表值支持候选选项元组：按顺序逐个尝试，点到哪个算哪个。
    五庄封印执行状态机（追踪双链接/坐标稳定到达/任务储物格用唤风符）、
    灵力镐状态机（追踪「前往大唐边境，使用灵力镐」→ 点链接 → 到达 →
    任务储物格用镐；用镐后出现「开采石头」小游戏窗口 → 钓鱼同款
    长按模式闭环）、传音石引导（魔王重聚：读中央提示跨图/按方向寻路
    收敛 → 魔王护卫战斗，实现见 minigames/mowangchongju）、天宫
    奇遇状态机（追踪「前往老君丹房门口」→ 到达天宫(13,99) → 任务储物格
    用偷丹葫芦 → 「魔取仙丹」顺序解封小游戏）、蛟魔复仇暗雷战斗状态机
    （追踪「请在<地图>仔细搜查（暗雷战斗）」→ 到达目标地图后降落）、
    祸世妖姬状态机（追踪「到<地图>(X,Y)猎杀1只小罗刹鬼姬」→ 到达目标
    坐标降落 → 走位催发暗雷战斗，minigames/mingwang_huoshi）、
    受刑星官状态机（追踪「在天牢里找到…查看他们是否有异常之举」→ 逐个
    点星官链接：进战斗=找对，只弹对话框=普通星官关闭后换下一个，
    minigames/mingwang_shouxing）、
    沙都修罗搜索状态机（追踪文案触发 → 蟠桃园固定路点找 NPC）与星魂归位
    四象禁地闭环（minigames/xinghun.handle：找星魂→星宿石→归位，
    追踪含「星宿石」时触发）在最前面处理；不灭明灯状态机
    （minigames/mingwang_mingdeng._handle_mingdeng：地下鬼岛轮换鬼水
    到达提示 → 需要方位点浮名标签 → 对话汲取；回放对话只点白字行）
    同样在前；其余任务无对应追踪文案时零操作。
    开采石头窗口检测排在灵力镐状态机之前：窗口在场时须先阻塞执行
    小游戏，防状态机同时重试用镐（打开背包干扰小游戏）；魔取仙丹
    窗口检测同理排在天宫奇遇状态机之前。沙海迷踪小游戏弹窗为模态
    窗口，检测放在最前（在场时其它处理器零操作）。
    返回是否已处理。
    """
    if shahai._maybe_play_shahai(win):
        return True
    if moku._handle_moku(win, items, img_np):
        return True
    if diyu._handle_diyu_dialog(win, items, img_np):
        return True
    if guishou._maybe_play_guishou(win):
        return True
    if diaoyu._maybe_retry_diaoyu_fail(win, items):
        return True
    if renshenguo._maybe_retry_renshenguo_fail(win, items):
        return True
    if diaozhe._maybe_retry_diaozhe_fail(win, items):
        return True
    if wuzhuang._handle_wuzhuang_seal(win, items, img_np):
        return True
    if lingligao._pick_mining_window_check(win):
        return True
    if lingligao._handle_lingligao(win, items, img_np):
        return True
    if _mowang_minigame.handle(
            win, items, img_np, frame_fn=_seal_frame, prefix="[名望] ",
            profiles=(_mowang_minigame.MOWANG_PROFILE, zhengxie.ZX_PROFILE)):
        return True
    if tiangong._maybe_play_tgqy(win):
        return True
    if _xinghun_minigame.handle(win, items, img_np,
                                frame_fn=_seal_frame,
                                prefix="[名望] "):
        return True
    if tiangong._handle_tiangong_qiyu(win, items, img_np):
        return True
    if jiamo._handle_jiamo_anlei(win, items, img_np):
        return True
    if huoshi._handle_huoshi(win, items, img_np):
        return True
    if shouxing._handle_shouxing(win, items, img_np):
        return True
    if wenluan._handle_wenluan(win, items, img_np):
        return True
    if qingteng._handle_qingteng(win, items, img_np):
        return True
    if yaoyuan._handle_yaoyuan(win, items, img_np):
        return True
    if shadu._handle_shadu_xiuluo(win, items, img_np):
        return True
    if zhiyun._handle_zhiyun(win, items, img_np):
        return True
    if diyu._handle_diyu_yongzhen(win, items, img_np):
        return True
    if mingdeng._handle_mingdeng(win, items, img_np):
        return True
    if shahai._maybe_click_shahai_start(win):
        return True
    if shahai._maybe_click_qingxi_start(win):
        return True
    if diaoyu._mingwang_diaoyu_window_check(win):
        return True
    if renshenguo._renshenguo_window_check(win):
        return True
    if diaozhe._diaozhe_window_check(win):
        return True
    if lanruo._lanruo_window_check(win):
        return True
    return _click_known_dialog_option(win, items, img_np)


def _stall_veto_handler(win, items, img_np, img=None):
    """统一站定看门狗豁免：名望子任务状态机自管寻路/等待的阶段。

    follow 默认开启的寻路停滞看门狗在人物站定 15s 时补点追踪链接。
    下列子状态机在等待到达/结果/引导期间 extras 处理器返回 False
    （本帧不动作），人物站定属正常等待，且状态机自带重点链接/重试
    逻辑；不豁免会让通用补点与状态机打架（重复点追踪链接、把人物
    引离搜索点/引导路线）。其余名望任务（普通交还、蛟魔暗雷等）
    照常启用看门狗（蛟魔 phase 0 跨图寻路断点正是需要补点的场景）。
    """
    sig = _seal_sig(items or [])
    if wuzhuang.SEAL_TASK_KEYWORD in sig or wuzhuang._seal_phase == 1:
        return True
    if lingligao._pick_trigger(sig):
        return True
    if tiangong._tgqy_trigger(sig):
        return True
    if shadu._shadu_trigger(sig):
        return True
    if _mowang_minigame._trigger(sig) or zhengxie._trigger(sig):
        return True
    if zhiyun._zy_trigger(sig):
        return True
    if diyu._diyu_trigger(sig):
        return True
    if mingdeng._md_stall_veto(sig):
        return True
    if huoshi._hs_stall_veto(sig):
        return True
    if shouxing._sx_stall_veto(sig):
        return True
    if wenluan._wl_stall_veto(sig):
        return True
    if qingteng._qt_trigger(sig):
        return True
    return False


def _follow_task(win, timeout=FOLLOW_TIMEOUT):
    """跟踪「山河名望」任务直到完成（复用 workflows.follow 引擎）。

    extra_dialog_handler 处理本模块任务对话表；skip_texts 传本模块
    DIALOG_SKIP_TEXTS（无选项多屏剧情台词命中即连点屏幕中间推进，
    同玄枢轶闻；不再是空表禁用）；引擎不内置任何玄枢专属小游戏检测；
    story_known_texts 传本模块对话表——
    否则本任务的带选项对话不在已知表内，选项未渲染时会被剧情兜底
    误点屏幕中间关闭；green_picker 让五庄封印按当前目标链接
    （按解析出的封印点元素）、灵力镐按「蕴灵石头」链接精确点击，
    其他任务无对应链接时自动退回引擎默认行级选择。
    返回 (是否完成, 描述)。
    """
    if wuzhuang._seal_phase == 1 \
            and time.time() - wuzhuang._seal_use_at > 60.0:
        # 上次跟踪超时后任务仍在：状态机可能卡在等结果，重新开始封印
        # 流程（新任务领取已在 _post_claim_flow 复位；战斗时长不在此
        # 判定——follow 每次调用独立，超时重入时已过战斗）
        log("[名望] 五庄封印：上次跟踪中断后任务仍在，重新开始封印流程",
            "WARN")
        wuzhuang._reset_seal_state()
    return follow_task(win, TASK_TITLE, prefix="名望", timeout=timeout,
                       extra_dialog_handler=_handle_dialog_options,
                       green_picker=_mingwang_green_picker,
                       stall_veto_handler=_stall_veto_handler,
                       skip_texts=DIALOG_SKIP_TEXTS,
                       story_known_texts=DIALOG_OPTION_MAP)


def _start_track(win, timeout=TRACK_TASK_TIMEOUT):
    """等待追踪面板出现「山河名望」后启动跟踪（follow_task 至任务完成）。

    返回 (是否完成, 描述, 是否见到任务进入追踪面板)：第三项供调用方
    区分「任务在追踪但 follow 未确认完成（超时/战斗交界）」与「任务
    从未出现在追踪面板（领取可能未生效）」——前者下一轮可按任务追踪
    消失补计完成（2026-12-22 沙都修罗第 5 次完成漏计教训）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _task_in_tracker(win):
            ok, info = _follow_task(win)
            return ok, info, True
        time.sleep(0.5)
    return False, f"任务追踪中未出现「{TASK_TITLE}」", False



def cleanup_leftovers(win):
    """任务结束自清理钩子（app.task_registry.TaskSpec.cleanup）：关名望面板。

    用户 2026-11-17 规则：名望结束须关闭山河名望面板——残留面板遮挡
    后续任务的追踪面板/对话框区，后续任务模块不会处理它。次数达到上限
    直接返回时面板可能仍在（领取链路异常中断等），这里补关一次；面板
    本就未打开时零动作，不点屏（领取面板在场时点屏幕中心可能误点
    「接取」，故 clear_dialog 一律关闭）。标准对话框由通用自清理处理。
    返回是否检测到并处理了残留面板。
    """
    # 任务结束：复位紊乱兽元状态并撤掉其注入的战斗计划（防残留到下一个
    # 任务模式劫持普通战斗）；未注入时零副作用、不打日志。
    wenluan._reset_wenluan_state()
    img = win.capture(force_activate=False)
    if img is None:
        return False
    score, _pt = game_map.best_match_np(_bgr_frame(img), CLAIM_SHANHE_ICON)
    if score < CLAIM_SHANHE_THRESHOLD:
        return False  # 面板未打开：无残留可报
    ok, desc = _close_shanhe_panel(win)
    log(f"[名望] 自清理：{desc}", "SYS" if ok else "WARN")
    return True  # 检测到面板即算本轮已处理（下一轮复查仍在则重试关闭）


def _resume_tracking(win):
    """已有追踪任务时直接跟踪至完成（续跑，不重新领取）。

    对齐玄枢轶闻 run_cycle 的「追踪已有任务 → 直接跟踪」分支。
    跟进前先确保山河名望面板已关闭（残留面板覆盖任务追踪/对话区）。
    返回 (是否完成, 描述, 是否见到任务在追踪面板)。
    """
    closed, cinfo = _close_shanhe_panel(win)
    if not closed:
        log(f"[名望] {cinfo}", "WARN")
    debug_overlay.set_phase("跟踪山河名望")
    return _start_track(win)


def _post_claim_flow(win):
    """领取后链路：关闭领取对话框 → 关残留面板 → 跟踪至任务完成。

    任务已点击领取，跟踪失败返回 False 由主循环下一轮走续跑分支处理
    （不重走领取链重复接取）。新任务领取成功即复位五庄封印/灵力镐/
    传音石/天宫奇遇/蛟魔复仇暗雷战斗状态机，防上一轮状态残留。
    返回 (是否完成, 描述, 是否见到任务进入追踪面板)。
    """
    wuzhuang._reset_seal_state()
    lingligao._reset_pick_state()
    _mowang_minigame.reset()  # 寻人引导引擎状态（传音石/追踪符共用）
    _xinghun_minigame.reset()  # 星魂归位状态（新任务防上一轮残留）
    tiangong._reset_tgqy_state()
    jiamo._reset_jiamo_state()
    shadu._reset_shadu_state()  # 新任务领取：已扫路点/冷却复位
    diaoyu._reset_diaoyu_fail_state()  # 新任务领取：钓鱼失败重试计数清零
    guishou._reset_guishou_state()  # 三尸为乱：鬼手寻踪 armed 复位
    zhiyun._reset_zhiyun_state()  # 织云布雾：新任务防上一轮状态残留
    renshenguo._reset_renshenguo_state()  # 取人参果：小游戏 armed/失败计数复位
    diyu._reset_diyu_state()  # 地狱永镇：新任务防上一轮状态残留
    mingdeng._reset_mingdeng_state()  # 不灭明灯：新任务防上一轮状态残留
    diaozhe._reset_diaozhe_state()  # 钓者丹心：钓鱼 armed/失败计数复位
    huoshi._reset_huoshi_state()  # 祸世妖姬：新任务防上一轮状态残留
    shouxing._reset_shouxing_state()  # 受刑星官：新任务防上一轮状态残留
    wenluan._reset_wenluan_state()  # 紊乱兽元：新任务防残留（含撤战斗计划）
    lanruo._reset_lanruo_state()  # 兰若灯火：新任务防残留（armed 复位）
    qingteng._reset_qingteng_state()  # 清藤苏生：新任务防残留
    yaoyuan._reset_yaoyuan_state()  # 药园虫患：新任务防残留
    moku._reset_moku_state()  # 魔窟练兵：新任务防残留（限频/失败计数复位）
    dismissed, dinfo = _dismiss_claim_dialog(win)
    log(f"[名望] {dinfo}", "SYS" if dismissed else "INFO")
    ok, info, seen = _resume_tracking(win)
    return ok, f"{dinfo}；{info}", seen


def run_cycle(win, race=None):
    """执行一轮名望：已有任务则续跑跟踪至完成；否则领取后跟踪至完成。

    种族判定在 run_loop 中需要领取时才执行（种族不随轮次变化）。
    race：已判定种族；任务已从追踪面板消失但种族未判定时本轮跳过
    领取（下一轮 run_loop 会重判，不猜测领取点）。
    返回 (状态, 描述)；状态：done 任务完成 / pending 任务已领取并在
    追踪面板但 follow 未确认完成（超时/战斗交界等，任务可能仍在追踪
    面板或战后即已完成，由主循环下一轮判定）/ daily_done 今日任务已
    全部完成（提示对话框 + 面板已关闭）/ not_found 无目标任务 / fail
    本轮失败。
    """
    # 已有追踪任务：跳过领取直接跟踪到完成（对齐玄枢轶闻 run_cycle）
    if _task_in_tracker(win):
        log("[名望] 追踪面板已有「山河名望」任务，跳过领取直接续跑跟踪", "SYS")
        ok, info, seen = _resume_tracking(win)
        if ok:
            return "done", info
        return ("pending" if seen else "fail"), info
    if race is None:
        return "fail", "种族未判定，跳过本轮领取（下一轮重判）"
    ok, info = _open_claim_panel(win, race)
    if not ok:
        return "fail", info
    debug_overlay.set_phase("领取名望任务")
    status, info = claim_panel_task(win)
    if status == "daily_done":
        # 今日任务已全部完成（用户 2026-11-15 规则）：面板已关闭，
        # 直接结束本次任务（不进入跟踪、不计数）
        return "daily_done", info
    if status != "claimed":
        return status, info
    # 领取已点击成功：跟踪未确认完成时，任务见到进入过追踪面板 →
    # pending（下一轮按任务追踪消失/仍在判定，不重走领取链重复接取）；
    # 任务从未出现 → fail（下一轮重新走领取）
    ok, pinfo, seen = _post_claim_flow(win)
    if ok:
        return "done", f"{info}；{pinfo}"
    return ("pending" if seen else "fail"), f"{info}；{pinfo}"


def verify_claim_flow(win):
    """诊断页-名望领取验证：走完整第一阶段链路（与任务流程一致，
    无额外延时）——种族判定 → 前往该种族领取点（人族长安/魔族
    大唐边境/仙族天宫/鬼族地府）→ 点击 NPC（鬼族谛听到达即直接弹出
    面板）→ 点绿色选项「开启山河名望志」→ 打开任务领取面板。

    不领取面板内任务（面板领取见 verify_claim_task_flow）；其他种族
    （龙族/神巫等）在判定后返回待补充。返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本次验证"
    race, info = detect_race(win)
    if race is None:
        return False, info
    _save_cached_race(win, race)  # 诊断结果同步写入角色种族缓存
    log(f"[名望] 验证种族判定: {info}", "SYS")
    if race not in CLAIM_POINTS:
        return False, (f"{race}领取流程待补充"
                       f"（当前仅实现 {'、'.join(CLAIM_POINTS)}）")
    return _open_claim_panel(win, race)


def verify_map_claim_flow(win, race):
    """诊断页-名望-种族领取验证：**仅走小地图快捷领取方式**。

    不做种族判定、不走旧「坐标寻路 + NPC 模板」路线（也不受小地图快捷
    领取开关影响，诊断始终用新方式）：打开该种族地图小地图（已在目标
    地图直接开，否则经世界地图）→ 勾选底部「任务」筛选 → 点击固定位置
    黄色任务 NPC 名（人族 瑶姬之魂 / 魔族 逆天魔 / 仙族 武尊神 / 鬼族
    谛听，只点一次）→ 等待游戏自动寻路/传送并在到达后自动打开对话框 →
    点绿色选项「开启山河名望志」→ 打开山河名望面板后停止（不领取面板
    内任务）；鬼族谛听到达即直接弹出面板（无对话框）。
    race：已指定的种族（"人族"/"魔族"/"仙族"/"鬼族"）。
    返回 (是否成功, 描述)。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本次验证"
    claim = CLAIM_POINTS.get(race)
    if claim is None:
        return False, f"{race}领取点未配置（当前仅实现 {'、'.join(CLAIM_POINTS)}）"
    img = win.capture(force_activate=False)
    if img is None:
        return False, "窗口截图失败（游戏窗口可能已最小化）"
    if _find_panel_anchor(_bgr_frame(img)) is not None:
        return True, "山河名望面板已打开"
    ok, info = navigate_to_claim_by_map_label(win, claim)
    if not ok:
        return False, info
    log(f"[名望] 验证{race}小地图快捷领取：{info}", "SYS")
    return _claim_and_open_panel(win, claim,
                                 timeout=MAP_CLAIM_ARRIVE_TIMEOUT)


def verify_claim_task_flow(win):
    """诊断页-测试领取名望任务：面板已开则直接识别领取；未开则先走
    第一阶段链路（种族判定 → 领取点 → 打开面板）再识别领取。

    领取后继续：关闭领取对话框（对话框门控 + 点屏幕中间）→ 校验任务
    追踪「山河名望」→ follow_task 跟踪至任务完成（含任务对话表）。
    领取目标：按 CLAIM_TASKS 当前种族可用的已实现任务（高级优先，
    魔族「蛟魔复仇」/仙族「五庄封印」/两族「沙都修罗」等）。
    返回 (是否成功, 描述)；成功=follow_task 跟踪至任务完成。
    """
    if is_in_battle(win):
        return False, "战斗中，跳过本次验证"
    img = win.capture(force_activate=False)
    if img is None:
        return False, "窗口截图失败（游戏窗口可能已最小化）"
    if _find_panel_anchor(_bgr_frame(img)) is None:
        race, info = detect_race(win)
        if race is None:
            return False, info
        _save_cached_race(win, race)  # 诊断结果同步写入角色种族缓存
        log(f"[名望] 验证种族判定: {info}", "SYS")
        if race not in CLAIM_POINTS:
            return False, (f"{race}领取流程待补充"
                           f"（当前仅实现 {'、'.join(CLAIM_POINTS)}）")
        ok, info = _open_claim_panel(win, race)
        if not ok:
            return False, info
    status, info = claim_panel_task(win)
    if status != "claimed":
        return False, info
    ok, pinfo, _seen = _post_claim_flow(win)
    return ok, f"{info}；{pinfo}"


def run_loop(win, cycle_interval=3.0):
    """名望任务主循环：跟踪完成的任务 → 回去继续领取 → 往复执行。

    结束条件（满足其一即返回结束原因，同玄枢轶闻）：
    1. 完成任务次数达到设置的次数上限（通用设置-任务次数）
    2. 任务栏不存在当前已实现的任务且当天刷新次数已用尽（刷新流程见
       _refresh_until_supported；用尽后当天再次启动直接跳过领取，用户
       2026-11-21 规则）
    3. 种族不在已实现领取点内（当前实现人族/魔族/仙族/鬼族）
    4. 今日任务全部完成：点击接取后出现「今日还请多加歇息，明日再来吧」
       （2026-11-15 用户规则，面板已由领取链路关闭）

    启动时追踪面板已有「山河名望」→ 跳过种族判定与领取，直接续跑跟踪
    （对齐玄枢轶闻 run_cycle 的已有任务分支）。种族判定按角色持久缓存：
    判过一次后跨轮次/跨启动直接复用，不再重复打开人物属性面板（2026-11-10
    用户反馈：完成一轮返回领取前又重判种族）；仅无缓存且需要领取时判一次。

    返回结束原因描述。
    """
    max_rounds = load_task_counts().get(TASK_MODE, 0)
    done = app_utils.task_progress_done(win, TASK_MODE)  # 当天已完成（跨重启持久）
    log(f"[名望] 任务次数上限: {max_rounds if max_rounds > 0 else '不限'}"
        f"，当天已完成 {done} 次", "SYS")
    if 0 < max_rounds <= done:
        log(f"[名望] 当天进度已达上限 {done}/{max_rounds}，无需再执行", "SYS")
        return f"已完成 {done} 次名望任务，达到次数上限 {max_rounds}"

    race = _load_cached_race(win)  # 当天角色缓存（每天判一次，跨天重判）
    if race is not None:
        log(f"[名望] 使用当天已缓存的种族判定: {race}"
            f"（每日判一次，不重开人物属性面板）", "SYS")
    round_no = 0
    pending_task = False  # 上一轮任务已领取并在追踪面板但 follow 未确认完成
                          # （超时/战斗交界等，如 2026-12-22 沙都修罗）
    while True:
        round_no += 1
        log(f"[名望] ==== 第 {round_no} 轮 ====", "SYS")
        if pending_task and (battle_watch_in_battle() or is_in_battle(win)):
            # 战斗中追踪面板不可读：先等战斗结束（不得把面板缺席当任务完成）
            log("[名望] 战斗中，跳过本轮（等待战斗结束）", "WARN")
            time.sleep(cycle_interval)
            continue
        in_tracker = _task_in_tracker(win)
        if pending_task:
            pending_task = False
            if in_tracker:
                log("[名望] 上一轮跟踪未确认完成的任务仍在追踪面板，"
                    "继续跟踪", "SYS")
            else:
                # 任务追踪消失=任务结束（2026-11-12 用户规则）：上一轮任务
                # 已在后续战斗/收尾中完成，补计 1 次。2026-12-22 名望第 5 次
                # 沙都修罗漏计：follow 300s 超时恰逢点击怪物开战，战后直接
                # 走领取链路命中「今日还请多加歇息」，上一轮完成从未计数。
                done += 1
                app_utils.task_progress_add(win, TASK_MODE, done)
                total = max_rounds if max_rounds > 0 else "∞"
                debug_overlay.set_progress(f"{done}/{total}")
                debug_overlay.record_round()  # 统计页：完成轮次计数
                log(f"[名望] 上一轮任务已从追踪面板消失（任务完成），"
                    f"补计 1 次（{done}/{total}）", "SYS")
                if 0 < max_rounds <= done:
                    return f"已完成 {done} 次名望任务，达到次数上限 {max_rounds}"
        if not in_tracker:
            # 当天刷新次数已用尽且无已实现任务：不再领取（用户 2026-11-21
            # 规则——卡片不会自己变化，再走领取链路只会空跑）
            skip_reason = _refresh_skip_reason(win)
            if skip_reason:
                log(f"[名望] {skip_reason}", "SYS")
                return skip_reason
            if race is None:
                debug_overlay.set_phase("种族判定")
                race, info = _detect_race_with_retries(win)
                if race is None:
                    return f"名望领取失败：{info}"
                _save_cached_race(win, race)
                log(f"[名望] {info}", "SYS")
            if race not in CLAIM_POINTS:
                msg = (f"{race}领取流程待补充（当前仅实现："
                       f"{'、'.join(f'{r} {d}' for r, d in CLAIM_LOCATIONS.items())}）")
                log(f"[名望] {msg}", "WARN")
                return msg
        status, info = run_cycle(win, race)
        if status == "done":
            pending_task = False
            done += 1
            app_utils.task_progress_add(win, TASK_MODE, done)
            total = max_rounds if max_rounds > 0 else "∞"
            debug_overlay.set_progress(f"{done}/{total}")
            debug_overlay.record_round()  # 统计页：完成轮次计数
            log(f"[名望] {info}（{done}/{total}）", "SYS")
            if 0 < max_rounds <= done:
                return f"已完成 {done} 次名望任务，达到次数上限 {max_rounds}"
        elif status == "pending":
            pending_task = True
            log(f"[名望] {info}", "WARN")
        elif status == "daily_done":
            # 今日任务全部完成（用户 2026-11-15 规则）：不再重试领取
            log(f"[名望] {info}", "SYS")
            return f"名望今日任务已全部完成：{info}"
        elif status == "not_found":
            # 卡片列表本轮内不会变化（每日刷新），重试无意义；结束前
            # 关闭山河名望面板（用户 2026-11-17 规则：名望结束须关闭
            # 面板——残留面板遮挡后续任务的追踪面板/对话框区，后续
            # 任务模块不会处理它）
            cdesc = _close_shanhe_panel_safely(win, "无已实现任务",
                                               clear_dialog=False)
            log(f"[名望] {info}；{cdesc}", "WARN")
            return f"名望领取失败：{info}（{cdesc}）"
        else:
            log(f"[名望] {info}", "WARN")
        time.sleep(cycle_interval)
