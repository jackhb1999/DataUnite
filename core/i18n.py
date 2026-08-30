"""轻量 i18n：内置 zh / en 两种语言，配合元数据持久化切换。"""

from __future__ import annotations

SUPPORTED_LANGS = ("zh", "en")
_LANG = "zh"

_STRINGS: dict[str, dict[str, str]] = {
    # ---- 应用标题 ----
    "app.title": {
        "zh": "DataUnite - 跨库 SQL 查询",
        "en": "DataUnite - Cross-Database SQL Query",
    },
    # ---- 工作区 ----
    "ws.sql_panels": {"zh": "SQL 面板", "en": "SQL Panels"},
    "ws.add_source": {"zh": "添加数据源", "en": "Add Data Source"},
    "ws.sources_list": {"zh": "数据源列表", "en": "Data Sources"},
    "ws.count_suffix": {"zh": " 个", "en": ""},
    "ws.theme": {"zh": "主题", "en": "Theme"},
    "ws.theme_system": {"zh": "跟随系统", "en": "System"},
    "ws.theme_light": {"zh": "浅色", "en": "Light"},
    "ws.theme_dark": {"zh": "深色", "en": "Dark"},
    "ws.language": {"zh": "语言", "en": "Language"},
    "ws.select_multiple": {"zh": "批量选择", "en": "Select Multiple"},
    "ws.cancel_selection": {"zh": "取消选择", "en": "Cancel"},
    "ws.collapse_all": {"zh": "全部折叠", "en": "Collapse All"},
    "ws.expand_all": {"zh": "全部展开", "en": "Expand All"},
    "ws.delete_selected": {"zh": "删除选中 ({n})", "en": "Delete ({n})"},
    "ws.new_panel": {"zh": "新增 SQL 面板", "en": "New SQL Panel"},
    "ws.no_panels": {
        "zh": "暂无 SQL 面板，点击右下角 + 新增",
        "en": "No SQL panels yet. Click + to add one",
    },
    "ws.about": {"zh": "关于", "en": "About"},
    "set.title": {"zh": "设置", "en": "Settings"},
    "set.back": {"zh": "返回", "en": "Back"},
        "ws.loading": {"zh": "加载中…", "en": "Loading…"},
    "ws.loading_source": {
        "zh": "加载数据源 {n}/{total}…",
        "en": "Loading data source {n}/{total}…",
    },
    "ws.loading_introspect": {
        "zh": "读取数据库结构…",
        "en": "Reading database schema…",
    },
    "ws.loading_views": {
        "zh": "加载文件视图 {n}/{total}…",
        "en": "Loading file views {n}/{total}…",
    },
    "ws.load_timeout": {"zh": "加载超时", "en": "Timed out"},
    "ws.status_loaded": {
        "zh": "已从元数据加载 {sources} 个数据源、{panels} 个 SQL 面板",
        "en": "Loaded {sources} data source(s), {panels} SQL panel(s)",
    },
    "ws.status_failed": {
        "zh": "部分数据源附加失败：{detail}",
        "en": "Some data sources failed to attach: {detail}",
    },
    "ws.status_sources": {"zh": "数据源：{n} 个", "en": "Data sources: {n}"},
    "ws.attach_failed": {"zh": "附加失败：{detail}", "en": "Failed to attach: {detail}"},
    "ws.attach_saved_failed": {
        "zh": "已附加但持久化失败：{detail}",
        "en": "Attached but failed to persist: {detail}",
    },
    "ws.attached": {"zh": "已附加数据源：{alias}", "en": "Attached: {alias}"},
    "ws.validate_failed": {
        "zh": "新增校验失败，已回滚数据源 {alias}：{detail}",
        "en": "Validation failed, rolled back source {alias}: {detail}",
    },
    "ws.detach_file_failed": {"zh": "移除失败：{detail}", "en": "Failed to remove: {detail}"},
    "ws.file_removed": {"zh": "已移除数据文件：{alias}", "en": "Removed data file: {alias}"},
    "ws.detach_failed": {"zh": "卸载失败：{detail}", "en": "Failed to detach: {detail}"},
    "ws.detached": {"zh": "已卸载数据库：{name}", "en": "Detached database: {name}"},
    "ws.preview_added": {
        "zh": "已新增预览面板：{title}",
        "en": "Added preview panel: {title}",
    },
    "ws.preview_prefix": {"zh": "预览 ", "en": "Preview "},
    "ws.panel_added": {"zh": "已新增 SQL 面板：{title}", "en": "Added SQL panel: {title}"},
    "ws.delete_failed": {"zh": "删除失败：{detail}", "en": "Failed to delete: {detail}"},
    "ws.panel_deleted": {"zh": "已删除 SQL 面板", "en": "SQL panel deleted"},
    "ws.reset_layout": {"zh": "重置布局", "en": "Reset layout"},
    "ws.layout_reset": {
        "zh": "布局已恢复默认",
        "en": "Layout restored to default",
    },
    "ws.batch_delete_failed": {
        "zh": "批量删除失败：{detail}",
        "en": "Batch delete failed: {detail}",
    },
    "ws.batch_deleted": {"zh": "已删除 {n} 个 SQL 面板", "en": "Deleted {n} SQL panel(s)"},
    "ws.select_first": {
        "zh": "请先勾选要删除的 SQL 面板",
        "en": "Select SQL panels to delete first",
    },
    "ws.collapsed_all": {"zh": "已全部折叠", "en": "All collapsed"},
    "ws.expanded_all": {"zh": "已全部展开", "en": "All expanded"},
    "ws.copied_ref": {"zh": "已复制引用：{text}", "en": "Copied reference: {text}"},
    "ws.copied_name": {"zh": "已复制表名：{text}", "en": "Copied table name: {text}"},
    "ws.menu_copy_full": {
        "zh": "复制完整引用（数据源.库.表）",
        "en": "Copy full reference (db.schema.table)",
    },
    "ws.menu_copy_name": {"zh": "复制表名", "en": "Copy table name"},
    "ws.menu_copy_ref": {"zh": "复制引用", "en": "Copy reference"},
    "ws.conn_info": {"zh": "查看连接信息", "en": "Connection info"},
    "ws.conn_info_title": {
        "zh": "连接信息：{name}",
        "en": "Connection info: {name}",
    },
    "ws.conn_info_alias": {"zh": "别名", "en": "Alias"},
    "ws.conn_info_type": {"zh": "类型", "en": "Type"},
    "ws.conn_info_path": {"zh": "路径 / 连接串", "en": "Path / Conn string"},
    "ws.tables_count": {"zh": "{n} 张表", "en": "{n} table(s)"},
    "ws.columns_count": {"zh": "{n} 列", "en": "{n} col(s)"},
    "ws.no_columns": {"zh": "无列信息", "en": "No column info"},
    "ws.preview": {"zh": "预览", "en": "Preview"},
    "ws.detach": {"zh": "卸载", "en": "Detach"},
    "ws.remove": {"zh": "移除", "en": "Remove"},
    # ---- 新增数据源 ----
    "src.conn_type": {"zh": "连接类型", "en": "Connection Type"},
    "src.type_duckdb": {"zh": "DuckDB 文件", "en": "DuckDB file"},
    "src.type_sqlite": {"zh": "SQLite 文件", "en": "SQLite file"},
    "src.type_csv": {"zh": "CSV 文件", "en": "CSV file"},
    "src.type_excel": {
        "zh": "Excel 文件（xlsx / xls）",
        "en": "Excel file (xlsx / xls)",
    },
    "src.type_json": {"zh": "JSON 文件", "en": "JSON file"},
    "src.alias_label": {
        "zh": "别名（文件类型留空自动取文件名）",
        "en": "Alias (leave empty to use the file name)",
    },
    "src.browse": {"zh": "浏览文件", "en": "Browse"},
    "src.encoding": {"zh": "编码", "en": "Encoding"},
    "src.encoding_auto": {"zh": "自动检测", "en": "Auto-detect"},
    "src.sheet_label": {
        "zh": "工作表（留空取第一个非空表）",
        "en": "Sheet (empty = first non-empty)",
    },
    "src.path_required": {
        "zh": "请先选择文件",
        "en": "Please pick a file first",
    },
    "src.remote_required": {
        "zh": "主机、用户名、数据库名均为必填",
        "en": "Host, username and database are required",
    },
    "src.validate": {"zh": "验证", "en": "Validate"},
    "src.mode_dsn": {"zh": "使用 DSN 数据源", "en": "Use DSN"},
    "src.mode_conn_str": {"zh": "手写连接串", "en": "Connection string"},
    "src.browse_tables": {"zh": "浏览远程表", "en": "Browse tables"},
    "src.pick_tables_title": {
        "zh": "选择要导入的远程表",
        "en": "Select remote tables to import",
    },
    "src.import_tables": {"zh": "导入", "en": "Import"},
    "src.select_all": {"zh": "全选", "en": "Select all"},
    "src.clear_all": {"zh": "清空", "en": "Clear"},
    "ws.odbc_tables_failed": {
        "zh": "获取远程表失败：{detail}",
        "en": "Failed to list remote tables: {detail}",
    },
    "ws.odbc_imported": {
        "zh": "已导入 {n} 张远程表{failed}",
        "en": "Imported {n} remote table(s){failed}",
    },
    "ws.odbc_import_failed_part": {
        "zh": "（{n} 张失败：{detail}）",
        "en": " ({n} failed: {detail})",
    },
    "ws.odbc_none_selected": {
        "zh": "请先勾选要导入的表",
        "en": "Select tables to import first",
    },
    "ws.validate_ok": {
        "zh": "验证通过：{alias} 可正常读取",
        "en": "Validation passed: {alias} is readable",
    },
    "src.host": {"zh": "主机", "en": "Host"},
    "src.port": {"zh": "端口", "en": "Port"},
    "src.username": {"zh": "用户名", "en": "Username"},
    "src.password": {"zh": "密码", "en": "Password"},
    "src.database": {"zh": "数据库名", "en": "Database"},
    "src.extra_label": {"zh": "附加参数（可选）", "en": "Extra params (optional)"},
    "src.extra_hint": {"zh": "如 sslmode=require", "en": "e.g. sslmode=require"},
    "src.dsn_label": {"zh": "DSN 名称（可选）", "en": "DSN name (optional)"},
    "src.dsn_hint": {
        "zh": "系统已配置的 ODBC 数据源，如 MySQL_DSN",
        "en": "A configured ODBC data source, e.g. MySQL_DSN",
    },
    "src.conn_str_label": {
        "zh": "连接串（可选，与 DSN 二选一）",
        "en": "Connection string (optional; either this or DSN)",
    },
    "src.remote_query_label": {"zh": "远程表名或查询", "en": "Remote table or query"},
    "src.remote_query_hint": {
        "zh": "如 dbo.users / public.orders / SELECT ...",
        "en": "e.g. dbo.users / public.orders / SELECT ...",
    },
    "src.extra_odbc_label": {
        "zh": "附加参数（可选，追加到连接串）",
        "en": "Extra params (optional; appended to connection string)",
    },
    "src.extra_odbc_hint": {"zh": "如 UID=sa;PWD=***", "en": "e.g. UID=sa;PWD=***"},
    "src.attach": {"zh": "附加", "en": "Attach"},
    "src.pick_file": {"zh": "选择数据文件", "en": "Choose data file"},
    "src.need_db_file": {
        "zh": "请先选择数据库文件",
        "en": "Please choose a database file first",
    },
    "src.need_data_file": {
        "zh": "请先选择数据文件",
        "en": "Please choose a data file first",
    },
    "src.need_odbc": {
        "zh": "请填写 DSN 名称或 ODBC 连接串",
        "en": "Enter a DSN name or ODBC connection string",
    },
    "src.unknown_type": {
        "zh": "未知数据源类型：{type}",
        "en": "Unknown data source type: {type}",
    },
    "src.dbtype_duckdb": {"zh": "DuckDB", "en": "DuckDB"},
    "src.dbtype_sqlite": {"zh": "SQLite", "en": "SQLite"},
    "src.dbtype_mysql": {"zh": "MySQL", "en": "MySQL"},
    "src.dbtype_postgres": {"zh": "PostgreSQL", "en": "PostgreSQL"},
    "src.dbtype_odbc": {"zh": "ODBC", "en": "ODBC"},
    "src.dbtype_other": {"zh": "其他", "en": "Other"},
    "src.kind_csv": {"zh": "CSV", "en": "CSV"},
    "src.kind_excel": {"zh": "Excel", "en": "Excel"},
    "src.kind_json": {"zh": "JSON", "en": "JSON"},
    "src.kind_odbc": {"zh": "ODBC", "en": "ODBC"},
    "src.path_duckdb": {"zh": "DuckDB 文件路径", "en": "DuckDB file path"},
    "src.path_sqlite": {"zh": "SQLite 文件路径", "en": "SQLite file path"},
    "src.path_csv": {"zh": "CSV 文件路径", "en": "CSV file path"},
    "src.path_excel": {
        "zh": "Excel 文件路径（xlsx / xls）",
        "en": "Excel file path (xlsx / xls)",
    },
    "src.path_json": {"zh": "JSON 文件路径", "en": "JSON file path"},
    "src.path_default": {"zh": "文件路径", "en": "File path"},
    # ---- SQL 面板 ----
    "sq.sql_title": {"zh": "SQL {n}", "en": "SQL {n}"},
    "sq.allow_writes": {"zh": "允许写入", "en": "Allow Writes"},
    "sq.writable_tip": {
        "zh": "关闭时只能执行只读查询",
        "en": "When off, only read-only queries are allowed",
    },
    "sq.note_label": {"zh": "说明", "en": "Note"},
    "sq.run": {"zh": "执行", "en": "Run"},
    "sq.clear": {"zh": "清空", "en": "Clear"},
    "sq.expand_collapse": {"zh": "展开/折叠", "en": "Expand/Collapse"},
    "sq.delete_panel": {"zh": "删除面板", "en": "Delete Panel"},
    "sq.enter_sql": {"zh": "请输入 SQL", "en": "Please enter SQL"},
    "sq.readonly_blocked": {
        "zh": "只读模式：该语句包含写操作，请打开「允许写入」开关后再执行",
        "en": "Read-only mode: this statement writes data. "
        "Enable “Allow Writes” to run it.",
    },
    "sq.running": {"zh": "执行中…", "en": "Running…"},
    "sq.cleared": {"zh": "已清空", "en": "Cleared"},
    "sq.writes_on": {"zh": "已开启写入模式", "en": "Writes enabled"},
    "sq.readonly_on": {"zh": "已切换为只读模式", "en": "Switched to read-only"},
    "sq.ready": {"zh": "就绪", "en": "Ready"},
    "sq.result_placeholder": {
        "zh": "执行 SQL 后，结果将显示在这里",
        "en": "Results will appear here after running SQL",
    },
    "sq.run_error": {"zh": "SQL 执行出错", "en": "SQL execution failed"},
    "sq.success_affected": {
        "zh": "语句执行成功，影响 {n} 行",
        "en": "Success, {n} row(s) affected",
    },
    "sq.query_done": {
        "zh": "查询完成：{total} 行（第 {page}/{pages} 页）",
        "en": "Query completed: {total} row(s) (page {page}/{pages})",
    },
    "sq.query_done_truncated": {
        "zh": "查询完成：共 {total} 行，仅展示前 {shown} 行（第 {page}/{pages} 页）",
        "en": "Query completed: {total} row(s), showing first {shown} "
        "(page {page}/{pages})",
    },
    "sq.elapsed_label": {"zh": "耗时", "en": "elapsed"},
    "sq.first_page": {"zh": "首页", "en": "First"},
    "sq.prev_page": {"zh": "上一页", "en": "Prev"},
    "sq.next_page": {"zh": "下一页", "en": "Next"},
    "sq.last_page": {"zh": "末页", "en": "Last"},
    "sq.jump_tip": {"zh": "输入页码跳转", "en": "Jump to page"},
    # ---- 对话框 ----
    "dl.add_source": {"zh": "添加数据源", "en": "Add Data Source"},
    "dl.delete_panel": {"zh": "删除 SQL 面板", "en": "Delete SQL Panel"},
    "dl.delete_panel_confirm": {
        "zh": "确定要删除该 SQL 面板吗？其中的 SQL 与说明将被删除。",
        "en": "Delete this SQL panel? Its SQL and note will be removed.",
    },
    "dl.batch_delete": {"zh": "批量删除 SQL 面板", "en": "Delete SQL Panels"},
    "dl.batch_delete_confirm": {
        "zh": "确定要删除选中的 {n} 个 SQL 面板吗？",
        "en": "Delete the {n} selected SQL panel(s)?",
    },
    "dl.detach_file": {"zh": "移除数据文件", "en": "Remove Data File"},
    "dl.detach_file_confirm": {
        "zh": "确定要移除「{alias}」吗？",
        "en": "Remove “{alias}”?",
    },
    "dl.detach_db": {"zh": "卸载数据库", "en": "Detach Database"},
    "dl.detach_db_confirm": {
        "zh": "确定要卸载「{name}」吗？",
        "en": "Detach “{name}”?",
    },
    "dl.cancel": {"zh": "取消", "en": "Cancel"},
    "dl.close": {"zh": "关闭", "en": "Close"},
    "dl.delete": {"zh": "删除", "en": "Delete"},
    "dl.remove": {"zh": "移除", "en": "Remove"},
    "dl.detach": {"zh": "卸载", "en": "Detach"},
    # ---- 关于 ----
    "about.title": {"zh": "关于 DataUnite", "en": "About DataUnite"},
    "about.features_title": {"zh": "功能说明", "en": "Features"},
    "about.features": {
        "zh": (
            "· 多数据库附加（DuckDB / SQLite / MySQL / PostgreSQL / ODBC），"
            "一条 SQL 跨库联查\n"
            "· CSV / Excel / JSON 文件注册为可查询视图\n"
            "· 多 SQL 面板：独立编辑、执行、分页结果、只读拦截\n"
            "· SQL 编辑器：语法高亮 + 关键字/表名/列名自动补全\n"
            "· 面板折叠、批量选择删除、表引用一键复制\n"
            "· SQL、说明、数据源连接信息自动持久化，重启恢复\n"
            "· 主题跟随系统或手动切换（浅色/深色）\n"
            "· 简体中文 / English 界面切换"
        ),
        "en": (
            "· Attach multiple databases (DuckDB / SQLite / MySQL / "
            "PostgreSQL / ODBC) and query across them with one SQL\n"
            "· Register CSV / Excel / JSON files as queryable views\n"
            "· Multiple SQL panels: edit, run, paged results, "
            "read-only guard\n"
            "· SQL editor with syntax highlighting and autocomplete "
            "(keywords, tables, columns)\n"
            "· Collapsible panels, batch delete, one-click table "
            "reference copy\n"
            "· SQL, notes and data source settings persist across "
            "restarts\n"
            "· Theme follows the system or switches manually "
            "(light / dark)\n"
            "· Simplified Chinese / English UI"
        ),
    },
    "about.thanks_title": {"zh": "依赖致谢", "en": "Acknowledgments"},
    "about.thanks": {
        "zh": (
            "DataUnite 基于以下开源项目构建，谨此致谢：\n"
            "- DuckDB（MIT）——嵌入式 SQL 分析引擎\n"
            "- Flet（Apache-2.0）——Python 跨平台 UI 框架\n"
            "- flet-code-editor（Apache-2.0）——代码编辑器控件\n"
            "- flet-datatable2（Apache-2.0）——数据表格控件\n"
            "- Polars（MIT）——DataFrame 处理库\n"
            "- openpyxl（MIT）——xlsx 读取\n"
            "- xlrd（BSD-3-Clause）——xls 读取"
        ),
        "en": (
            "DataUnite is built on the following open-source projects:"
            "\n"
            "- DuckDB (MIT) - embedded SQL analytical engine\n"
            "- Flet (Apache-2.0) - Python cross-platform UI framework\n"
            "- flet-code-editor (Apache-2.0) - code editor control\n"
            "- flet-datatable2 (Apache-2.0) - data table control\n"
            "- Polars (MIT) - DataFrame library\n"
            "- openpyxl (MIT) - xlsx reading\n"
            "- xlrd (BSD-3-Clause) - xls reading"
        ),
    },
    "about.ok": {"zh": "确定", "en": "OK"},
}


def get_language() -> str:
    """当前界面语言（zh / en）。"""
    return _LANG


def set_language(lang: str) -> None:
    """切换界面语言；不支持的取值回退到简体中文。"""
    global _LANG
    _LANG = lang if lang in SUPPORTED_LANGS else "zh"


def t(key: str, **kwargs) -> str:
    """取当前语言的文案，支持 ``{}`` 占位符格式化。"""
    table = _STRINGS.get(key)
    if table is None:
        return key
    text = table.get(_LANG) or table.get("zh") or key
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, ValueError):
            return text
    return text
