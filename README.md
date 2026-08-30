# DataUnite - DuckDB 跨库 SQL 查询工具

基于 [DuckDB](https://duckdb.org/) 与 [Flet](https://flet.dev/) 的桌面应用：
把多个数据库（DuckDB / SQLite）附加到同一个 DuckDB 连接上，用一条 SQL
跨库联查，并在图形界面中展示结果。

## 功能

- 附加/卸载多个数据库文件（DuckDB、SQLite，类型可自动识别）
- 支持远程附加 MySQL / PostgreSQL 数据库（DuckDB 内置扩展）
- 支持 ODBC 数据源（DuckDB odbc_scanner 扩展，远程表注册为视图）
- 支持注册 CSV / Excel（xlsx / xls）/ JSON 文件为可查询视图
- 跨库 SQL：`库名.表名` 直接引用任意已附加库中的表
- 多个 SQL 面板（exeSQLCompose），右下角 + 新增，每个面板独立编辑/执行/分页
- 面板可折叠（折叠时显示说明，无说明则显示 SQL 摘要）、可批量勾选删除
- 每个面板带「允许写入」开关：默认只读，写操作会被拦截并提示
- SQL 语句与说明自动持久化到元数据数据库，重启后恢复
- 结果表格分页展示（首页/上一页/页码跳转/下一页/末页），支持双向滚动
- 点击左侧「预览」自动新增一个 SQL 面板并执行 `SELECT * FROM ... LIMIT 100`
- 数据源树形列表右键菜单：复制完整引用（数据源.库.表）或复制表名
- 数据源连接信息持久化在 `data/metadata.duckdb`，启动时自动恢复
- 错误信息、执行耗时、影响行数实时回显
- 内置演示数据，启动时自动附加，可直接运行跨库 JOIN 示例

## 快速开始

```powershell
uv run flet run        # 或 uv run python main.py
```

首次启动会自动附加 `data/sales.duckdb` 与 `data/customers.duckdb`，
SQL 编辑器里已预置一条跨库 JOIN 示例，点「执行」即可看到效果。

重新生成演示数据：

```powershell
uv run python scripts/seed_demo.py
```

## 跨库 SQL 写法

附加数据库时会给每个库取一个别名（默认取文件名），之后用 `别名.表名`
即可引用：

```sql
-- 客户库 × 订单库 跨库 JOIN
SELECT
    c.name              AS 客户,
    c.city              AS 城市,
    COUNT(o.id)         AS 订单数,
    ROUND(SUM(o.amount), 2) AS 总金额
FROM customers.customers AS c
LEFT JOIN sales.orders AS o ON o.customer_id = c.id
GROUP BY c.name, c.city
ORDER BY 总金额 DESC;
```

也支持同时附加 SQLite 库参与联查（文件头为 SQLite 格式时自动识别；
也可在类型下拉框里手动指定）。

## 连接 MySQL / PostgreSQL

左侧「连接类型」选择 MySQL 或 PostgreSQL，填写主机、端口（默认
3306 / 5432）、用户名、密码、数据库名即可附加。附加成功后同样用
`别名.表名` 参与跨库查询，例如：

```sql
SELECT c.name, o.amount
FROM pg.customers AS c
JOIN mysql.orders AS o ON o.customer_id = c.id;
```

> 注意：DuckDB 的连接串是 `key=value` 空格分隔格式，不支持转义，
> 因此主机、端口、用户名、密码、数据库名均不能包含空格（界面会校验并提示）。
> 需要额外连接参数（如 `sslmode=require`）时填入「附加参数」。

## 使用 CSV / Excel / JSON 文件

左侧「连接类型」选择 CSV 文件、Excel 文件或 JSON 文件，浏览选择文件、填别名即可
注册。注册后直接用别名查询，例如：

```sql
SELECT * FROM demo_sales WHERE 销量 > 80;
SELECT * FROM "区域销售视图" LIMIT 10;
SELECT * FROM sales_json WHERE 销售额 > 100000;
```

细节：

- CSV 支持编码选择（UTF-8 / GBK/GB18030 / Big5 / UTF-16），默认自动检测；
  中文 GBK 编码的 CSV 请选「GBK / GB18030」。
- xlsx 由 DuckDB 的 excel 扩展读取，可指定工作表（留空自动取第一个
  非空表）；首次使用若未安装该扩展会自动联网安装。若原生读取失败，
  自动回退用 polars + openpyxl 读取。
- JSON / JSONL 文件使用 DuckDB 的 `read_json_auto` 注册为视图，支持
  `.json`、`.jsonl`、`.ndjson`，文件内容会自动推断列与类型。
- `.xls` 老格式 DuckDB 不支持，程序会用 xlrd 读取后注册（首行作为表头，
  重复列名自动加序号）。文件实际格式按文件头识别：把 xlsx 改名为 .xls、
  HTML 表格另存为 .xls 等常见“假 .xls”也能正确处理。
- 文件视图可与数据库表直接跨库 JOIN。

## SQL 面板（exeSQLCompose）

右侧是 SQL 面板列表，每个面板包含：SQL 编辑器、执行/清空、结果分页表格、
「允许写入」开关和说明。右下角 `+` 新增面板，右上角垃圾桶删除。

- 点击面板标题栏的展开/折叠箭头可以折叠；折叠后自动展示说明（没有说明
  则展示 SQL 摘要）。
- 顶部「批量选择」可进入多选模式，勾选多个面板后「删除选中」批量删除。
- 顶部「全部折叠 / 全部展开」一键折叠或展开所有 SQL 面板。
- 默认「只读」：`SELECT / WITH / SHOW / DESCRIBE / EXPLAIN / PRAGMA` 等
  查询可以直接执行；`INSERT / UPDATE / DELETE / CREATE / DROP / ALTER` 等
  写操作会被拦截并提示，打开「允许写入」开关后才能执行。
- 每个面板的 SQL 与说明保存在 `data/metadata.duckdb` 的 `sql_composes`
  表中，修改即时同步，重启后恢复。

左侧数据源树中，右键点击表名可复制 `数据源.库.表` 的完整 SQL 引用或
仅复制表名，方便快速拼写跨库查询。

## ODBC 数据源

连接类型选择 ODBC，可连接任意提供 ODBC 驱动的数据库（SQL Server、
Oracle、DB2、MySQL、PostgreSQL 等）。两种连接方式任选其一：

- DSN 名称：填写系统/用户已配置的 ODBC 数据源名，如 `MySQL_DSN`；
- 连接串：直接填写，如
  `Driver={SQL Server};Server=127.0.0.1;Database=test;Trusted_Connection=yes`
  或 `Driver={Oracle};DBQ=//127.0.0.1:1521/XE`。

再填写远程表名/查询（如 `dbo.users`、`public.orders`，或一段 `SELECT ...`），
即可把远程表注册为视图参与跨库查询。需要系统已安装对应数据库的 ODBC
驱动；首次使用会自动安装 DuckDB 的 odbc 扩展。

## 目录结构

```text
main.py                 应用入口
core/duck_manager.py    DuckDB 跨库后端（附加/卸载/列表/执行）
core/meta_store.py      元数据持久化（数据源 + SQL 面板）
page/exe_sql_compose.py SQL 面板组件（编辑器/结果/读写开关/说明）
page/workspace.py       主界面（数据库面板 + SQL 编辑器 + 结果表格）
page/router.py          路由
data/                   演示数据库（由 scripts/seed_demo.py 生成）
data/metadata.duckdb    元数据（数据源连接信息 + SQL 面板，自动生成）
scripts/seed_demo.py    演示数据生成脚本
```

演示数据包含 `sales.duckdb`、`customers.duckdb`、`demo_sales.csv`
（启动时自动附加），以及 `demo_regions.xlsx`、`demo_legacy.xls`
（可手动在界面中注册体验）。

## 已知限制

- 多条语句一次执行时，只展示最后一条语句的结果。
- 查询在后台线程执行，界面不会卡死；极重的查询仍受 DuckDB 单连接限制。
- 结果超过 1000 行时只展示前 1000 行（分页浏览）。
- excel 扩展首次使用需联网安装一次；`.xls` 依赖 xlrd（已加入项目依赖）。
- 启动时显示过渡动画并异步加载数据源，首屏不阻塞；极重的单次 ATTACH / 列
  裁剪仍在后台线程执行，UI 线程始终流畅。

## 启动动画

应用启动时先显示一个轻量的过渡动画（旋转加载指示 + 波纹占位），在异步
附加数据源、加载数据库结构与 SQL 面板期间保持界面流畅；加载完成后以淡出
动画过渡到主界面（主界面 ↔ 设置页之间也有过渡动画）。
