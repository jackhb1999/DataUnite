"""主工作区：数据库管理 + SQL 编辑器 + 结果表格。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import flet as ft

from page.exe_sql_compose import (
    ComposeItem,
    exeSQLCompose,
    run_compose,
)
from core.duck_manager import (
    CrossDbManager,
    get_manager,
)
from core.meta_store import MetaStore, get_meta_store

DEFAULT_SQL = """-- 跨库 JOIN 示例：customers 库的客户 × sales 库的订单
SELECT
    c.name              AS 客户,
    c.city              AS 城市,
    COUNT(o.id)         AS 订单数,
    ROUND(SUM(o.amount), 2) AS 总金额
FROM customers.customers AS c
LEFT JOIN sales.orders AS o ON o.customer_id = c.id
GROUP BY c.name, c.city
ORDER BY 总金额 DESC;
"""

#: 演示数据：相对项目根目录的路径与附加别名。
DEMO_DBS = [
    ("data/sales.duckdb", "sales"),
    ("data/customers.duckdb", "customers"),
]

#: 启动时自动注册的演示文件（存在才注册）。
DEMO_FILES = [
    ("data/demo_sales.csv", "demo_sales", "csv"),
]


@ft.observable
@dataclass
class WorkspaceState:
    """整个工作区的可变状态。"""

    dbs: list[dict] = field(default_factory=list)
    tables: dict[str, list[dict]] = field(default_factory=dict)
    columns: dict[tuple, list[dict]] = field(default_factory=dict)
    files: list[dict] = field(default_factory=list)
    view_columns: dict[str, list[dict]] = field(default_factory=dict)
    expanded_dbs: dict[str, bool] = field(default_factory=dict)
    expanded_tables: dict[tuple, bool] = field(default_factory=dict)
    expanded_files: dict[str, bool] = field(default_factory=dict)
    composes: list[ComposeItem] = field(default_factory=list)
    status: str = "就绪"
    select_mode: bool = False
    # 附加数据库表单
    source: str = "duckdb"  # duckdb | sqlite | csv | excel | mysql | postgres
    alias: str = ""
    db_path: str = ""
    db_type: str = "auto"
    host: str = "localhost"
    port: str = ""
    user: str = ""
    password: str = ""
    dbname: str = ""
    extra: str = ""
    dsn: str = ""
    conn_str: str = ""
    sheet: str = ""
    csv_encoding: str = "auto"


_DB_TYPE_LABELS = {
    "duckdb": "DuckDB",
    "sqlite": "SQLite",
    "mysql": "MySQL",
    "postgres": "PostgreSQL",
    "odbc": "ODBC",
}

_FILE_KIND_LABELS = {
    "csv": "CSV",
    "xlsx": "Excel",
    "xls": "Excel",
    "json": "JSON",
    "odbc": "ODBC",
}

_FILE_PATH_LABELS = {
    "duckdb": "DuckDB 文件路径",
    "sqlite": "SQLite 文件路径",
    "csv": "CSV 文件路径",
    "excel": "Excel 文件路径",
    "json": "JSON 文件路径",
}


def _db_type_label(db_type: str) -> str:
    return _DB_TYPE_LABELS.get(db_type, "其他")


def _table_ref(db: str, schema: str, name: str) -> str:
    """生成跨库表引用，如 "sales"."main"."orders"。"""
    return f'"{db}"."{schema}"."{name}"'


def _seed_demo_sources(meta: MetaStore) -> None:
    """首次运行（元数据为空）时写入演示数据源。"""
    if meta.list_sources():
        return
    root = Path(__file__).resolve().parent.parent
    demo = [
        ("duckdb", "sales", str(root / "data" / "sales.duckdb"), {}, {}),
        (
            "duckdb",
            "customers",
            str(root / "data" / "customers.duckdb"),
            {},
            {},
        ),
        ("csv", "demo_sales", str(root / "data" / "demo_sales.csv"), {}, {}),
    ]
    for src_type, alias, path, _kv, _extra in demo:
        meta.add_source(type=src_type, alias=alias, path=path)


def _seed_demo_composes(meta: MetaStore) -> None:
    """首次运行（无 SQL 面板）时写入示例面板。"""
    if meta.list_composes():
        return
    meta.add_compose(
        title="示例",
        note="跨库 JOIN 示例：customers 库 × sales 库",
        sql=DEFAULT_SQL,
        writable=False,
    )


def _attach_from_row(manager: CrossDbManager, row: dict) -> str:
    """按元数据行执行附加，返回别名；失败抛异常。"""
    src_type = row["type"]
    if src_type in ("duckdb", "sqlite"):
        return manager.attach(row["path"], row["alias"], src_type)
    if src_type in ("csv", "excel", "json"):
        return manager.attach_file(
            row["path"],
            row["alias"],
            kind=src_type,
            sheet=row.get("sheet") or None,
            encoding=(
                row.get("encoding")
                if src_type == "csv" and row.get("encoding")
                else None
            ),
        )
    if src_type in ("mysql", "postgres"):
        return manager.attach_remote(
            src_type,
            row["alias"],
            host=row.get("host", ""),
            port=row.get("port", ""),
            user=row.get("user", ""),
            password=row.get("password", ""),
            database=row.get("database", ""),
            extra=row.get("extra", ""),
        )
    if src_type == "odbc":
        return manager.attach_odbc(
            row["alias"],
            conn_str=row.get("dsn", ""),
            query=row.get("table_name", ""),
        )
    raise ValueError(f"未知数据源类型: {src_type}")


def _source_form_fields(
    state: WorkspaceState,
    file_picker: ft.FilePicker,
    on_attach,
    on_source_change,
    pick_db_file,
) -> ft.Column:
    """构建添加数据源弹窗表单（普通控件，按当前类型即时生成）。"""
    is_file_type = state.source in (
        "duckdb", "sqlite", "csv", "excel", "json"
    )
    is_remote = state.source in ("mysql", "postgres")
    is_odbc = state.source == "odbc"

    return ft.Column(
        [
            ft.Dropdown(
                value=state.source,
                label="连接类型",
                options=[
                    ft.DropdownOption(key="duckdb", text="DuckDB 文件"),
                    ft.DropdownOption(key="sqlite", text="SQLite 文件"),
                    ft.DropdownOption(key="csv", text="CSV 文件"),
                    ft.DropdownOption(
                        key="excel", text="Excel 文件（xlsx / xls）"
                    ),
                    ft.DropdownOption(key="json", text="JSON 文件"),
                    ft.DropdownOption(key="mysql", text="MySQL"),
                    ft.DropdownOption(key="postgres", text="PostgreSQL"),
                    ft.DropdownOption(key="odbc", text="ODBC"),
                ],
                on_select=on_source_change,
            ),
            ft.TextField(
                label="别名（文件类型留空自动取文件名）",
                value=state.alias,
                on_change=lambda e: setattr(state, "alias", e.control.value),
            ),
            ft.Container(
                visible=is_file_type,
                content=ft.Column(
                    [
                        ft.TextField(
                            label=_FILE_PATH_LABELS.get(
                                state.source, "文件路径"
                            ),
                            value=state.db_path,
                            on_change=lambda e: setattr(
                                state, "db_path", e.control.value
                            ),
                            read_only=True,
                            suffix_icon=ft.IconButton(
                                icon=ft.Icons.FOLDER_OPEN,
                                tooltip="浏览文件",
                                on_click=pick_db_file,
                            ),
                        ),
                        ft.Dropdown(
                            visible=state.source == "csv",
                            value=state.csv_encoding,
                            label="编码",
                            options=[
                                ft.DropdownOption(key="auto", text="自动检测"),
                                ft.DropdownOption(key="utf-8", text="UTF-8"),
                                ft.DropdownOption(
                                    key="gb18030", text="GBK / GB18030"
                                ),
                                ft.DropdownOption(key="big5", text="Big5"),
                                ft.DropdownOption(key="utf-16", text="UTF-16"),
                            ],
                            on_select=lambda e: setattr(
                                state, "csv_encoding", e.control.value
                            ),
                        ),
                        ft.TextField(
                            visible=state.source == "excel",
                            label="工作表（留空取第一个非空表）",
                            value=state.sheet,
                            on_change=lambda e: setattr(
                                state, "sheet", e.control.value
                            ),
                        ),
                    ],
                    spacing=10,
                ),
            ),
            ft.Container(
                visible=is_remote,
                content=ft.Column(
                    [
                        ft.TextField(
                            label="主机",
                            value=state.host,
                            on_change=lambda e: setattr(
                                state, "host", e.control.value
                            ),
                        ),
                        ft.Row(
                            [
                                ft.TextField(
                                    label="端口",
                                    value=state.port,
                                    width=110,
                                    on_change=lambda e: setattr(
                                        state, "port", e.control.value
                                    ),
                                ),
                                ft.TextField(
                                    label="用户名",
                                    value=state.user,
                                    expand=True,
                                    on_change=lambda e: setattr(
                                        state, "user", e.control.value
                                    ),
                                ),
                            ],
                            spacing=8,
                        ),
                        ft.TextField(
                            label="密码",
                            value=state.password,
                            password=True,
                            can_reveal_password=True,
                            on_change=lambda e: setattr(
                                state, "password", e.control.value
                            ),
                        ),
                        ft.TextField(
                            label="数据库名",
                            value=state.dbname,
                            on_change=lambda e: setattr(
                                state, "dbname", e.control.value
                            ),
                        ),
                        ft.TextField(
                            label="附加参数（可选）",
                            value=state.extra,
                            hint_text="如 sslmode=require",
                            on_change=lambda e: setattr(
                                state, "extra", e.control.value
                            ),
                        ),
                    ],
                    spacing=10,
                ),
            ),
            ft.Container(
                visible=is_odbc,
                content=ft.Column(
                    [
                        ft.TextField(
                            label="DSN 名称（可选）",
                            value=state.dsn,
                            hint_text="系统已配置的 ODBC 数据源，如 MySQL_DSN",
                            on_change=lambda e: setattr(
                                state, "dsn", e.control.value
                            ),
                        ),
                        ft.TextField(
                            label="连接串（可选，与 DSN 二选一）",
                            value=state.conn_str,
                            multiline=True,
                            min_lines=2,
                            max_lines=4,
                            hint_text=(
                                "Driver={SQL Server};Server=...;Database=..."
                            ),
                            on_change=lambda e: setattr(
                                state, "conn_str", e.control.value
                            ),
                        ),
                        ft.TextField(
                            label="远程表名或查询",
                            value=state.dbname,
                            hint_text="如 dbo.users / public.orders / SELECT ...",
                            on_change=lambda e: setattr(
                                state, "dbname", e.control.value
                            ),
                        ),
                        ft.TextField(
                            label="附加参数（可选，追加到连接串）",
                            value=state.extra,
                            hint_text="如 UID=sa;PWD=***",
                            on_change=lambda e: setattr(
                                state, "extra", e.control.value
                            ),
                        ),
                    ],
                    spacing=10,
                ),
            ),
            ft.Row(
                [
                    ft.Container(expand=True),
                    ft.FilledButton(
                        "附加",
                        icon=ft.Icons.ADD_LINK,
                        on_click=on_attach,
                    ),
                ],
                alignment=ft.MainAxisAlignment.END,
            ),
        ],
        spacing=10,
        width=440,
        scroll=ft.ScrollMode.AUTO,
    )


@ft.component
def SQLWorkspace():
    page = ft.context.page
    manager = get_manager()
    meta = get_meta_store()

    def initial_state() -> WorkspaceState:
        state = WorkspaceState()
        _seed_demo_sources(meta)
        _seed_demo_composes(meta)
        rows = meta.list_sources()
        failed = []
        for row in rows:
            try:
                _attach_from_row(manager, row)
            except Exception as exc:  # noqa: BLE001 - 单个失败不影响启动
                failed.append(f"{row['alias']}（{exc}）")
        state.dbs = manager.list_databases()
        state.tables = {
            db["name"]: manager.list_tables(db["name"]) for db in state.dbs
        }
        for db in state.dbs:
            for t in state.tables[db["name"]]:
                key = (db["name"], t["schema"], t["name"])
                state.columns[key] = manager.list_columns(*key)
        state.files = manager.list_files()
        for f in state.files:
            state.view_columns[f["alias"]] = manager.list_view_columns(f["alias"])
        state.composes = [
            ComposeItem(
                id=c["id"],
                title=c["title"],
                note=c["note"],
                sql=c["sql"],
                writable=c["writable"],
            )
            for c in meta.list_composes()
        ]
        if failed:
            state.status = f"部分数据源附加失败：{'；'.join(failed)}"
        else:
            state.status = (
                f"已从元数据加载 {len(rows)} 个数据源、"
                f"{len(state.composes)} 个 SQL 面板"
            )
        return state

    state, _ = ft.use_state(initial_state)
    file_picker, _ = ft.use_state(ft.FilePicker)
    clipboard, _ = ft.use_state(ft.Clipboard)

    # ------------------------------------------------------------------
    # 数据库管理
    # ------------------------------------------------------------------

    def refresh_dbs():
        state.dbs = manager.list_databases()
        state.tables = {
            db["name"]: manager.list_tables(db["name"]) for db in state.dbs
        }
        state.columns = {}
        for db in state.dbs:
            for t in state.tables[db["name"]]:
                key = (db["name"], t["schema"], t["name"])
                state.columns[key] = manager.list_columns(*key)
        state.files = manager.list_files()
        state.view_columns = {
            f["alias"]: manager.list_view_columns(f["alias"])
            for f in state.files
        }
        state.status = f"数据源：{len(state.dbs) + len(state.files)} 个"

    def _attach_from_state() -> str:
        """按表单状态执行附加，返回别名；失败抛异常。"""
        if state.source in ("duckdb", "sqlite"):
            path = state.db_path.strip()
            if not path:
                raise ValueError("请先选择数据库文件")
            return manager.attach(path, state.alias, state.source)
        if state.source in ("csv", "excel", "json"):
            path = state.db_path.strip()
            if not path:
                raise ValueError("请先选择数据文件")
            return manager.attach_file(
                path,
                state.alias,
                kind=state.source,
                sheet=state.sheet if state.source == "excel" else None,
                encoding=(
                    state.csv_encoding
                    if state.source == "csv" and state.csv_encoding != "auto"
                    else None
                ),
            )
        if state.source == "odbc":
            dsn = state.dsn.strip()
            conn = state.conn_str.strip()
            if not dsn and not conn:
                raise ValueError("请填写 DSN 名称或 ODBC 连接串")
            return manager.attach_odbc(
                state.alias,
                conn_str=f"DSN={dsn}" if dsn else conn,
                query=state.dbname,
                extra=state.extra,
            )
        return manager.attach_remote(
            state.source,
            state.alias,
            host=state.host,
            port=state.port,
            user=state.user,
            password=state.password,
            database=state.dbname,
            extra=state.extra,
        )

    def _reset_form():
        state.alias = ""
        state.db_path = ""
        state.password = ""
        state.sheet = ""
        state.dsn = ""
        state.conn_str = ""

    def _odbc_conn_str() -> str:
        dsn = state.dsn.strip()
        conn = state.conn_str.strip()
        if dsn:
            return f"DSN={dsn}"
        if conn:
            return conn
        raise ValueError("请填写 DSN 名称或 ODBC 连接串")

    def _save_source_to_meta(alias: str):
        meta.add_source(
            type=state.source,
            alias=alias,
            path=state.db_path.strip(),
            host=state.host.strip(),
            port=state.port.strip(),
            user=state.user.strip(),
            password=state.password,
            database=state.dbname.strip(),
            sheet=state.sheet.strip(),
            encoding=(
                state.csv_encoding
                if state.source == "csv" and state.csv_encoding != "auto"
                else ""
            ),
            extra=state.extra.strip(),
            dsn=_odbc_conn_str() if state.source == "odbc" else "",
            table_name=state.dbname.strip() if state.source == "odbc" else "",
        )

    def _build_add_dialog() -> ft.AlertDialog:
        return ft.AlertDialog(
            modal=False,
            title=ft.Text("添加数据源"),
            content=_source_form_fields(
                state,
                file_picker,
                do_attach,
                on_source_change,
                pick_db_file,
            ),
            actions=[
                ft.TextButton("取消", on_click=lambda _e: page.pop_dialog()),
            ],
        )

    def _reopen_add_dialog():
        page.pop_dialog()
        page.show_dialog(_build_add_dialog())

    def on_source_change(e):
        state.source = e.control.value
        if state.source == "mysql" and not state.port:
            state.port = "3306"
        elif state.source == "postgres" and not state.port:
            state.port = "5432"
        _reopen_add_dialog()

    async def pick_db_file(_e):
        exts = {
            "duckdb": ["duckdb", "db"],
            "sqlite": ["db", "sqlite", "sqlite3"],
            "csv": ["csv"],
            "excel": ["xlsx", "xls"],
            "json": ["json", "jsonl", "ndjson"],
        }.get(state.source, [])
        picked = await file_picker.pick_files(
            dialog_title="选择数据文件",
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=exts,
        )
        if picked and picked[0].path:
            state.db_path = picked[0].path

    def open_add_source_dialog(_e=None):
        page.show_dialog(_build_add_dialog())

    def do_attach(_ev):
        try:
            alias = _attach_from_state()
        except Exception as exc:  # noqa: BLE001 - 异常要展示给用户
            state.status = f"附加失败：{exc}"
            return
        try:
            _save_source_to_meta(alias)
        except Exception as exc:  # noqa: BLE001
            state.status = f"已附加但持久化失败：{exc}"
            return
        _reset_form()
        refresh_dbs()
        state.status = f"已附加数据源：{alias}"
        page.pop_dialog()

    def confirm_detach_file(alias: str):
        try:
            manager.detach_file(alias)
            meta.remove_source(alias)
        except Exception as exc:  # noqa: BLE001
            state.status = f"移除失败：{exc}"
        else:
            refresh_dbs()
            state.status = f"已移除数据文件：{alias}"
        page.pop_dialog()

    def do_detach_file(alias: str):
        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("移除数据文件"),
                content=ft.Text(f"确定要移除文件视图 “{alias}” 吗？"),
                actions=[
                    ft.TextButton("取消", on_click=lambda _e: page.pop_dialog()),
                    ft.FilledButton(
                        "移除",
                        on_click=lambda _e: confirm_detach_file(alias),
                    ),
                ],
            )
        )

    def confirm_detach(name: str):
        try:
            manager.detach(name)
            meta.remove_source(name)
        except Exception as exc:  # noqa: BLE001
            state.status = f"卸载失败：{exc}"
        else:
            refresh_dbs()
            state.status = f"已卸载数据库：{name}"
        page.pop_dialog()

    def do_detach(name: str):
        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("卸载数据库"),
                content=ft.Text(f"确定要卸载数据库 “{name}” 吗？"),
                actions=[
                    ft.TextButton("取消", on_click=lambda _e: page.pop_dialog()),
                    ft.FilledButton(
                        "卸载",
                        on_click=lambda _e: confirm_detach(name),
                    ),
                ],
            )
        )

    # ------------------------------------------------------------------
    # SQL 面板（exeSQLCompose）
    # ------------------------------------------------------------------

    async def _add_preview_compose(title: str, sql: str):
        compose_id = meta.add_compose(title=title, sql=sql, writable=False)
        item = ComposeItem(id=compose_id, title=title, sql=sql, writable=False)
        state.composes.append(item)
        state.status = f"已新增预览面板：{title}"
        await run_compose(item, manager)

    async def preview_file(alias: str):
        await _add_preview_compose(
            f"预览 {alias}", f'SELECT * FROM "{alias}" LIMIT 100;'
        )

    async def preview_table(db: str, schema: str, name: str):
        await _add_preview_compose(
            f"预览 {name}",
            f"SELECT * FROM {_table_ref(db, schema, name)} LIMIT 100;",
        )

    def add_compose(_e=None):
        compose_id = meta.add_compose(
            title=f"SQL {len(state.composes) + 1}",
            sql="",
            writable=False,
        )
        state.composes.append(
            ComposeItem(
                id=compose_id,
                title=f"SQL {len(state.composes) + 1}",
                sql="",
                writable=False,
            )
        )
        state.status = f"已新增 SQL 面板：SQL {len(state.composes)}"

    def confirm_remove_compose(compose_id: int):
        try:
            meta.remove_compose(compose_id)
        except Exception as exc:  # noqa: BLE001
            state.status = f"删除失败：{exc}"
        else:
            state.composes = [
                c for c in state.composes if c.id != compose_id
            ]
            state.status = "已删除 SQL 面板"
        page.pop_dialog()

    def remove_compose(compose_id: int):
        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("删除 SQL 面板"),
                content=ft.Text("确定要删除该 SQL 面板吗？其中的 SQL 与说明将被删除。"),
                actions=[
                    ft.TextButton("取消", on_click=lambda _e: page.pop_dialog()),
                    ft.FilledButton(
                        "删除",
                        on_click=lambda _e: confirm_remove_compose(compose_id),
                    ),
                ],
            )
        )

    def confirm_delete_selected():
        selected = [c for c in state.composes if c.selected]
        if not selected:
            page.pop_dialog()
            return
        try:
            for c in selected:
                meta.remove_compose(c.id)
        except Exception as exc:  # noqa: BLE001
            state.status = f"批量删除失败：{exc}"
        else:
            ids = {c.id for c in selected}
            state.composes = [c for c in state.composes if c.id not in ids]
            state.status = f"已删除 {len(selected)} 个 SQL 面板"
        state.select_mode = False
        page.pop_dialog()

    def delete_selected(_e=None):
        count = sum(1 for c in state.composes if c.selected)
        if count == 0:
            state.status = "请先勾选要删除的 SQL 面板"
            return
        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("批量删除 SQL 面板"),
                content=ft.Text(f"确定要删除选中的 {count} 个 SQL 面板吗？"),
                actions=[
                    ft.TextButton("取消", on_click=lambda _e: page.pop_dialog()),
                    ft.FilledButton(
                        "删除",
                        on_click=lambda _e: confirm_delete_selected(),
                    ),
                ],
            )
        )

    def toggle_select_mode(_e=None):
        state.select_mode = not state.select_mode
        if not state.select_mode:
            for c in state.composes:
                c.selected = False

    def toggle_all_expand(_e=None):
        if not state.composes:
            return
        any_expanded = any(c.expanded for c in state.composes)
        for c in state.composes:
            c.expanded = not any_expanded
        state.status = "已全部折叠" if any_expanded else "已全部展开"

    async def copy_table_ref(
        db: str, schema: str, name: str, mode: str
    ):
        full = f'"{db}"."{schema}"."{name}"'
        text = full if mode == "full" else name
        await clipboard.set(text)
        state.status = (
            f"已复制{'完整引用' if mode == 'full' else '表名'}：{text}"
        )

    async def copy_file_ref(alias: str):
        text = f'"{alias}"'
        await clipboard.set(text)
        state.status = f"已复制引用：{text}"

    def toggle_db(name: str):
        state.expanded_dbs = {
            **state.expanded_dbs,
            name: not state.expanded_dbs.get(name, False),
        }

    def toggle_table(db: str, schema: str, name: str):
        key = (db, schema, name)
        state.expanded_tables = {
            **state.expanded_tables,
            key: not state.expanded_tables.get(key, False),
        }

    def toggle_file(alias: str):
        state.expanded_files = {
            **state.expanded_files,
            alias: not state.expanded_files.get(alias, False),
        }

    # ------------------------------------------------------------------
    # 构建界面
    # ------------------------------------------------------------------

    db_items = []
    for db in state.dbs:
        db_name = db["name"]
        tables = state.tables.get(db_name, [])
        db_expanded = state.expanded_dbs.get(db_name, False)
        table_items = []
        for t in tables:
            key = (db_name, t["schema"], t["name"])
            cols = state.columns.get(key, [])
            table_expanded = state.expanded_tables.get(key, False)

            def make_toggle_table_handler(k=key):
                def handler(_e):
                    toggle_table(*k)

                return handler

            def make_copy_handler(mode, d=db_name, s=t["schema"], n=t["name"]):
                async def handler(_e):
                    await copy_table_ref(d, s, n, mode)

                return handler

            def make_preview_handler(d=db_name, s=t["schema"], n=t["name"]):
                async def handler(_e):
                    await preview_table(d, s, n)

                return handler

            col_rows = [
                ft.Row(
                    [
                        ft.Text(
                            c["name"],
                            size=12,
                            font_family="Consolas",
                            expand=True,
                        ),
                        ft.Text(
                            c["type"],
                            size=11,
                            color=ft.Colors.GREY,
                        ),
                    ],
                    spacing=8,
                )
                for c in cols
            ] or [ft.Text("无列信息", size=12, color=ft.Colors.GREY)]
            table_tile = ft.Container(
                on_click=make_toggle_table_handler(),
                padding=ft.Padding(left=8, top=4, bottom=4, right=8),
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Icon(
                                    (
                                        ft.Icons.EXPAND_MORE
                                        if table_expanded
                                        else ft.Icons.CHEVRON_RIGHT
                                    ),
                                    size=16,
                                    color=ft.Colors.GREY,
                                ),
                                ft.Text(
                                    f"{t['schema']}.{t['name']}",
                                    size=13,
                                    expand=True,
                                ),
                                ft.Text(
                                    f"{len(cols)} 列",
                                    size=11,
                                    color=ft.Colors.GREY,
                                ),
                            ],
                            spacing=4,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        ft.Container(
                            visible=table_expanded,
                            padding=ft.Padding(
                                left=20, top=0, bottom=0, right=0
                            ),
                            content=ft.Column(
                                [
                                    *col_rows,
                                    ft.TextButton(
                                        "预览",
                                        icon=ft.Icons.PLAY_ARROW,
                                        on_click=make_preview_handler(),
                                    ),
                                ],
                                spacing=2,
                            ),
                        ),
                    ],
                    spacing=0,
                ),
            )
            table_items.append(
                ft.ContextMenu(
                    content=table_tile,
                    secondary_items=[
                        ft.PopupMenuItem(
                            content="复制完整引用（数据源.库.表）",
                            icon=ft.Icons.COPY,
                            on_click=make_copy_handler("full"),
                        ),
                        ft.PopupMenuItem(
                            content="复制表名",
                            icon=ft.Icons.COPY_ALL,
                            on_click=make_copy_handler("name"),
                        ),
                    ],
                )
            )
        db_tile = ft.Container(
            on_click=lambda _e, n=db_name: toggle_db(n),
            padding=ft.Padding(left=4, top=4, bottom=4, right=8),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(
                                (
                                    ft.Icons.EXPAND_MORE
                                    if db_expanded
                                    else ft.Icons.CHEVRON_RIGHT
                                ),
                                size=18,
                                color=ft.Colors.GREY,
                            ),
                            ft.Text(
                                db_name,
                                weight=ft.FontWeight.W_600,
                                expand=True,
                            ),
                            ft.Text(
                                (
                                    f"{_db_type_label(db['type'])}"
                                    f" · {len(tables)} 张表"
                                ),
                                size=12,
                                color=ft.Colors.GREY,
                            ),
                        ],
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Container(
                        visible=db_expanded,
                        padding=ft.Padding(
                            left=16, top=0, bottom=0, right=0
                        ),
                        content=ft.Column(
                            [
                                *table_items,
                                ft.Divider(height=8),
                                ft.OutlinedButton(
                                    "卸载",
                                    icon=ft.Icons.DELETE_OUTLINE,
                                    on_click=lambda _e, n=db_name: do_detach(n),
                                ),
                            ],
                            spacing=2,
                        ),
                    ),
                ],
                spacing=0,
            ),
        )
        db_items.append(db_tile)

    file_items = []
    for f in state.files:
        alias = f["alias"]
        file_expanded = state.expanded_files.get(alias, False)

        def make_toggle_file_handler(a=alias):
            def handler(_e):
                toggle_file(a)

            return handler

        def make_file_copy_handler(a=f["alias"]):
            async def handler(_e):
                await copy_file_ref(a)

            return handler

        def make_file_preview_handler(a=f["alias"]):
            async def handler(_e):
                await preview_file(a)

            return handler

        file_tile = ft.Container(
            on_click=make_toggle_file_handler(),
            padding=ft.Padding(left=8, top=4, bottom=4, right=8),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(
                                (
                                    ft.Icons.EXPAND_MORE
                                    if file_expanded
                                    else ft.Icons.CHEVRON_RIGHT
                                ),
                                size=16,
                                color=ft.Colors.GREY,
                            ),
                            ft.Text(alias, size=13, expand=True),
                            ft.Text(
                                (
                                    f"{_FILE_KIND_LABELS.get(f['kind'], f['kind'])}"
                                    f" · {f['path']}"
                                ),
                                size=11,
                                color=ft.Colors.GREY,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Container(
                        visible=file_expanded,
                        padding=ft.Padding(
                            left=20, top=0, bottom=0, right=0
                        ),
                        content=ft.Column(
                            [
                                *[
                                    ft.Row(
                                        [
                                            ft.Text(
                                                c["name"],
                                                size=12,
                                                font_family="Consolas",
                                                expand=True,
                                            ),
                                            ft.Text(
                                                c["type"],
                                                size=11,
                                                color=ft.Colors.GREY,
                                            ),
                                        ],
                                        spacing=8,
                                    )
                                    for c in state.view_columns.get(alias, [])
                                ],
                                ft.TextButton(
                                    "预览",
                                    icon=ft.Icons.PLAY_ARROW,
                                    on_click=make_file_preview_handler(),
                                ),
                                ft.Divider(height=8),
                                ft.OutlinedButton(
                                    "移除",
                                    icon=ft.Icons.DELETE_OUTLINE,
                                    on_click=lambda _e, a=alias: (
                                        do_detach_file(a)
                                    ),
                                ),
                            ],
                            spacing=2,
                        ),
                    ),
                ],
                spacing=0,
            ),
        )
        file_items.append(
            ft.ContextMenu(
                content=file_tile,
                secondary_items=[
                    ft.PopupMenuItem(
                        content="复制引用",
                        icon=ft.Icons.COPY,
                        on_click=make_file_copy_handler(),
                    ),
                ],
            )
        )

    left_panel = ft.Container(
        width=300,
        padding=12,
        content=ft.Column(
            [
                  ft.Row([
                # ft.Text("数据源", size=18, weight=ft.FontWeight.BOLD),
                ft.FilledButton(
                    "添加数据源",
                    icon=ft.Icons.ADD_LINK,
                    on_click=open_add_source_dialog,
                ),]

                  ),

                ft.Divider(),
                ft.Row(
                    [
                        ft.Text("数据源列表", weight=ft.FontWeight.BOLD),
                        ft.Text(
                            f"{len(state.dbs) + len(state.files)} 个",
                            color=ft.Colors.GREY,
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                *db_items,
                *file_items,
            ],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        ),
        border=ft.Border(
            right=ft.BorderSide(width=1, color=ft.Colors.OUTLINE_VARIANT)
        ),
    )

    # ---- 右侧：exeSQLCompose 列表 ----
    compose_cards = [
        exeSQLCompose(
            item,
            on_remove=remove_compose,
            index=i,
            select_mode=state.select_mode,
            key=str(item.id),
        )
        for i, item in enumerate(state.composes)
    ]

    right_panel = ft.Container(
        expand=True,
        padding=12,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(
                            "SQL 面板",
                            size=20,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ft.Container(expand=True),
                        ft.Text(
                            state.status,
                            color=ft.Colors.GREY,
                            size=12,
                        ),
                        ft.OutlinedButton(
                            (
                                "取消选择"
                                if state.select_mode
                                else "批量选择"
                            ),
                            icon=(
                                ft.Icons.CLOSE
                                if state.select_mode
                                else ft.Icons.CHECKLIST
                            ),
                            on_click=toggle_select_mode,
                        ),
                        ft.OutlinedButton(
                            (
                                "全部折叠"
                                if any(c.expanded for c in state.composes)
                                else "全部展开"
                            ),
                            icon=(
                                ft.Icons.UNFOLD_LESS
                                if any(c.expanded for c in state.composes)
                                else ft.Icons.UNFOLD_MORE
                            ),
                            on_click=toggle_all_expand,
                        ),
                        ft.FilledButton(
                            "删除选中 "
                            f"({sum(1 for c in state.composes if c.selected)})",
                            icon=ft.Icons.DELETE_SWEEP,
                            visible=state.select_mode,
                            on_click=delete_selected,
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Divider(height=1),
                ft.Column(
                    compose_cards
                    or [
                        ft.Container(
                            alignment=ft.Alignment.CENTER,
                            padding=40,
                            content=ft.Text(
                                "暂无 SQL 面板，点击右下角 + 新增",
                                color=ft.Colors.GREY,
                            ),
                        )
                    ],
                    spacing=12,
                    scroll=ft.ScrollMode.AUTO,
                    expand=True,
                ),

            ],
            expand=True,
            spacing=8,
        ),
    )

    def _init_fab():
        page.floating_action_button = ft.FloatingActionButton(
            icon=ft.Icons.ADD,
            tooltip="新增 SQL 面板",
            on_click=add_compose,
        )

    ft.use_effect(_init_fab, [])

    return ft.Row(
        [left_panel, right_panel],
        expand=True,
        spacing=0,
    )
