# Stargazer 盘后数据一键更新 · 交付报告（v1 · 2026-11-18）

## 一句话现状
统一目录 `D:\stargazer\market_data` 已建成并完成通达信全量迁移（12,422 文件，三市最新交易日 20261117，读端实测通过）；「更新盘后数据」按钮、后台一键更新编排器、通达信/同花顺两条供应链路全部实现并通过演练。12 个关注板块行情 12/12（日 K + 5 分钟 40 会话窗口），概念目录批量更新见 §6。正式版的读端切换（data/tdx_root.txt 改指）按要求**未执行**，留发布复核。

## 1. 代码差异（本次新增/修改，其余工作区脏文件与本次无关）
新增（stargazer_desktop/）：
- `market_data_config_v1.py` — 统一目录配置与布局（env > data/market_data_root.txt > D:/stargazer/market_data）
- `market_data_migrate_v1.py` — 迁移 + 校验清单（幂等，可重复执行）
- `tdx_supply_v1.py` — 通达信供应（日线 zip + 5 分钟 eltdx，暂存-校验-发布）
- `ths_board_kline_v1.py` — 同花顺板块行情供应（日 K + 原生 5m，主备路由）
- `postclose_data_update_v1.py` — 一键更新编排器（缺口检查/锁/幂等/状态）
- `test_market_data_update_v1.py` — 离线回归 11 项（无网络）
- `vendor/eltdx` + `vendor/eltdx-3.3.5.dist-info` — eltdx 3.3.5 内置（cp310-abi3，生产 3.15 可用）

修改：
- `server.py` +45 行：仅新增 `/api/market_data/state`、`/api/market_data/update` 两个路由，不触碰既有路由/推送/监控链路
- `.gitignore` +1 行：`/market_data/`
- `ui_next/frontend/src/api/client.ts`、`pages/Overview.tsx` — 「盘后数据」面板（按钮 + 实际路径 + 各源最新交易日/缺口/失败原因/等待数据源更新）
- 前端产物：`ui_next/artifacts/r20261118_mdupdate/`（未覆盖任何冻结产物；上线时替换 web/ 并保留旧包回滚）

## 2. 目录配置
- 读取路径解析顺序：`STARGAZER_MARKET_DATA` 环境变量 > `stargazer_desktop/data/market_data_root.txt` > `D:/stargazer/market_data`
- 布局：`vipdoc/{sh,sz,bj}/{lday,fzline}`（TDX 原生格式，读端零改动）+ `T0002/hq_cache`（base.dbf/gbbq/三个 tnf）+ `ths/{kline_daily,kline_5m,constituents,catalog}` + `state/`（更新状态、迁移清单、暂存 zip）
- 界面「盘后数据」面板显示实际解析到的 vipdoc/ths 路径

## 3. 迁移清单
- `market_data/state/migration_manifest.json`：计数 sh 2880/2880、sz 2973/2974、bj 355/355（lday/fzline）；五个配套文件 sha256 全量记录；各品种最新交易日 20261117
- 读端冒烟（从新目录，env 切换）：`tdx_daily_source_v2.read_day(300118)` 尾部 20261113/16/17；`readonly_kline(SSE,5m)` READY
- 旧目录（微信接收目录）未动，回滚来源保留

## 4. 供应链路演练结果（20261117 对账）
通达信日线：官方 zip（data.tdx.com.cn，553MB/12250 成员）。发布规则"仅当新区间 > 本地"：12248 跳过、0 覆盖、2 个尺寸异常成员记录不发布（sz131804/7）。与参照库逐值对账沿用探针结论：5297 全等 + 831 仅成交量末位取整差（相对 1e-7，OHLC/额全同），无历史日期差异。
通达信 5 分钟：eltdx(TDX 7709)。截断重放演练：删尾 → 重拉 → 重发布 → 与参照逐 bar 一致（个股/北交 0 差，指数 f32 表达差）。盘中守卫：11-18 午盘 24 bar 触发 GRID_MISMATCH，**不发布**。
同花顺 12 关注板块：日 K 全年文件 + 5m 40 会话（48 格校验、边界日截断/盘中日容忍、中间日缺格拒绝）。身份走官方目录实时解析 + 任务指定覆盖（房地产=881153、影视院线=881274）。**回归**：板块名含括号（共封装光学(CPO)）曾触发 JSONP 贪婪正则 bug，已修并有测试。
幂等/并发：重复运行 12248 全跳过；跨进程持锁时第二进程返回 ALREADY_RUNNING（进程内重复点击由 running 标志挡住）。失败保底：THS 侧 .part 后原子替换；TDX 侧 .bak 回滚；供应方未发布目标日 → 状态标 waiting_sources（界面显示"等待数据源更新"）。

## 5. 成分缺口（如实报告）
同花顺成分：单页板块可直接抓（油气开采及服务 19 只 ✓）。**多页板块（房地产 2 页、概念板块最多 92 页）被 401 拒绝——分页 ajax 需要 hexin-v 令牌，属"已有免费链路"之外**。这与生产现状一致（生产里影视院线同样 CONSTITUENTS_PENDING，房地产此前走申万 801180）。房地产行情已切 881153（日 K/5m 齐备），成分标 PENDING 并注明原因。是否需要引入 hexin-v 生成（pywasm/node 执行 wapa.min.js）请在发布复核阶段决策。

## 6. 概念目录批量
以同花顺**官网当前目录**为准（概念+行业共枚举 451 个；旧归档 978 条里大量板块已无板块指数，不采用）。网页编号→指数代码经详情页标题解析（名称相符才采信，按日缓存）。20261117 全量跑批结果：

- 总数 451，成功 **447**（日 K 全年 + 5m 40 会话窗口），无板块指数跳过 4，失败 **0**
- 结果文件 `market_data/state/catalog_update_20261117.json`；产物 `market_data/ths/kline_daily|kline_5m` 各 447 个板块文件
- 跑批限速 2.5s/板块，连续失败 5 个自动冷却 90s（本次未触发）

## 7. 测试命令
```
cd stargazer_desktop
python test_market_data_update_v1.py                      # 11 项离线回归
python market_data_migrate_v1.py verify                   # 迁移校验（只读）
python postclose_data_update_v1.py gaps [day]             # 缺口报告（只读）
python postclose_data_update_v1.py run [day]              # 一键更新（等价按钮）
python postclose_data_update_v1.py catalog [day]          # 概念目录批量
```
UI 验收：总览页「盘后数据」面板 → 更新盘后数据；状态接口 `/api/market_data/state`。

## 8. 增量更新与全链路（发布复核阶段执行）
- 切换读端（唯一动作）：把 `stargazer_desktop/data/tdx_root.txt` 内容改为 `D:/stargazer/market_data/vipdoc`（旧内容即回滚）。所有读端（tdx_daily_source_v2/index_minutes_v1/黄金地图/选股）经 env>文件 解析链自动指向新目录。
- 新交易日收盘后：按钮一键更新（日线 zip 会在供应方再生成后自动识别 Last-Modified 变化并全量比对发布；分钟只对"日线已到、分钟缺"的代码拉取）。
- 全链路演练命令（隔离 env 下）：`STARGAZER_TDX_ROOT=D:/stargazer/market_data/vipdoc` 起进程，跑 更新数据 → 盘后选股 → 强势池准备 → 风险准备 → 盘中模拟监控，核对 §4 各口径与推送去重。
- 回滚：恢复 data/tdx_root.txt；已发布数据有 .bak；冻结 zip 缓存可整体重放。

## 9. 复核要点对照
程序实际读新目录：读端零改动、env/单文件切换，冒烟已过；拉取失败旧数据可用：原子发布 + .bak + 守卫拒绝半成品；房地产切 881153：行情已切、成分缺口如实标注；盘中推送零牵连：server.py 仅新增路由、监控/推送代码未动。
