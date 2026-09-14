"""主工作区：数据库管理 + SQL 编辑器 + 结果表格。"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import flet as ft

from page.exe_sql_compose import (
    ComposeItem,
    exeSQLCompose,
    run_compose,
)
from core.duck_manager import (
    CrossDbManager,
    get_manager,
    is_compound_type,
    quote_ident,
)
from core.app_paths import data_dir
from core.i18n import set_language, t as _t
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

#: 演示数据：随应用分发的 data/ 目录，启动时只读附加。
DEMO_DBS = [
    (str(data_dir() / "sales.duckdb"), "sales"),
    (str(data_dir() / "customers.duckdb"), "customers"),
]

#: 启动时自动注册的演示文件（存在才注册）。
DEMO_FILES = [
    (str(data_dir() / "demo_sales.csv"), "demo_sales", "csv"),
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
    # 复合类型列（STRUCT/MAP/UNION/ARRAY/JSON）的展开状态与子字段缓存。
    # key = (owner_key, 字段路径)；owner_key 为 (db, schema, table) 或
    # ("view", alias)。子字段只在首次展开时解析/采样一次。
    expanded_columns: dict[tuple, bool] = field(default_factory=dict)
    column_subfields_cache: dict[tuple, list] = field(default_factory=dict)
    composes: list[ComposeItem] = field(default_factory=list)
    status: str = field(default_factory=lambda: _t("sq.ready"))
    select_mode: bool = False
    theme_mode: str = "system"
    lang: str = "zh"
    view: str = "main"  # main | settings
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
    # ODBC 连接方式二选一：dsn（系统数据源）| conn（手写连接串）
    odbc_mode: str = "dsn"
    # 左侧数据源面板宽度（可通过拖动分隔条调整）
    sidebar_width: float = 300.0


_DB_TYPE_LABELS = {
    "duckdb": "src.dbtype_duckdb",
    "sqlite": "src.dbtype_sqlite",
    "mysql": "src.dbtype_mysql",
    "postgres": "src.dbtype_postgres",
    "odbc": "src.dbtype_odbc",
}

_FILE_KIND_LABELS = {
    "csv": "src.kind_csv",
    "xlsx": "src.kind_excel",
    "xls": "src.kind_excel",
    "json": "src.kind_json",
    "odbc": "src.kind_odbc",
}

_FILE_PATH_LABELS = {
    "duckdb": "src.path_duckdb",
    "sqlite": "src.path_sqlite",
    "csv": "src.path_csv",
    "excel": "src.path_excel",
    "json": "src.path_json",
}

#: 侧栏宽度可拖动范围与分隔条外观。
_SIDEBAR_MIN_WIDTH = 200.0
_SIDEBAR_MAX_WIDTH = 600.0
_DIVIDER_WIDTH = 8.0


def _db_type_label(db_type: str) -> str:
    return _t(_DB_TYPE_LABELS.get(db_type, "src.dbtype_other"))


#: 复合类型在行内展示的短徽标（{} = struct、=> = map、[] = list、# = json）。
_TYPE_BADGES = {
    "STRUCT": "{}",
    "ROW": "{}",
    "MAP": "=>",
    "UNION": "∪",
    "ARRAY": "[]",
    "LIST": "[]",
    "JSON": "#",
}


def _short_type(col_type: str) -> str:
    """把复杂类型压成适合侧栏行内展示的短摘要。

    ``STRUCT(a INT, b STRUCT(...))`` → ``STRUCT(…)``,
    ``MAP(VARCHAR, JSON)`` → ``MAP(…)``, ``INTEGER[]`` → ``[]``。
    """
    t = (col_type or "").strip()
    u = t.upper()
    if u.startswith(("STRUCT", "ROW")):
        return "STRUCT(…)"
    if u.startswith("MAP"):
        return "MAP(…)"
    if u.startswith("UNION"):
        return "UNION(…)"
    if u.startswith("JSON"):
        return "JSON"
    if u.startswith("ARRAY"):
        return "ARRAY(…)"
    if t.endswith("[]"):
        return "[]"
    return t


def _type_badge(col_type: str) -> Optional[ft.Container]:
    """复合类型的行内小徽标；普通类型返回 None。"""
    t = (col_type or "").strip().upper()
    badge = next(
        (
            mark
            for prefix, mark in _TYPE_BADGES.items()
            if t.startswith(prefix)
        ),
        "[]" if t.endswith("]") else None,
    )
    if badge is None:
        return None
    return ft.Container(
        width=26,
        height=16,
        border_radius=4,
        bgcolor=ft.Colors.with_opacity(0.15, ft.Colors.PRIMARY),
        alignment=ft.Alignment.CENTER,
        content=ft.Text(
            badge,
            size=9,
            weight=ft.FontWeight.BOLD,
            color=ft.Colors.PRIMARY,
            font_family="Consolas",
            text_align=ft.TextAlign.CENTER,
        ),
    )


def _table_ref(db: str, schema: str, name: str) -> str:
    """生成跨库表引用，如 "sales"."main"."orders"。"""
    return f'"{db}"."{schema}"."{name}"'


def _seed_demo_sources(meta: MetaStore) -> None:
    """首次运行（元数据为空）时写入演示数据源。"""
    if meta.list_sources():
        return
    for path, alias in DEMO_DBS:
        meta.add_source(type="duckdb", alias=alias, path=path)
    for path, alias, kind in DEMO_FILES:
        meta.add_source(type=kind, alias=alias, path=path)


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
        return manager.attach(
            row["path"],
            row["alias"],
            src_type,
            read_only=_is_bundled_demo(row["path"]),
        )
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
    raise ValueError(_t("src.unknown_type", type=src_type))


def _is_bundled_demo(path: str) -> bool:
    """路径是否位于随应用分发的演示数据目录（需要只读附加）。"""
    try:
        return Path(path).resolve().is_relative_to(data_dir().resolve())
    except (ValueError, OSError):
        return False


def _validate_form(state: "WorkspaceState") -> None:
    """提交前的基础校验：各类型必填项检查，尽早给出明确提示。"""
    if state.source in ("duckdb", "sqlite", "csv", "excel", "json"):
        if not state.db_path.strip():
            raise ValueError(_t("src.path_required"))
    elif state.source in ("mysql", "postgres"):
        if not state.host.strip() or not state.user.strip() \
                or not state.dbname.strip():
            raise ValueError(_t("src.remote_required"))
    elif state.source == "odbc":
        if not state.dsn.strip() and not state.conn_str.strip():
            raise ValueError(_t("src.need_odbc"))


def _probe_source(manager: "CrossDbManager", alias: str, src_type: str) -> None:
    """对刚附加的数据源做一次 ``SELECT * FROM <alias> LIMIT 5`` 探针查询。

    能附加不代表能读：例如 Excel 里是标题行之外的合并单元格、图片、
    纯说明文字等非表格内容，往往到预览时才报错。这里在新增时立即
    试读几行，把问题提前暴露给用户。
    """
    if src_type in ("duckdb", "sqlite", "mysql", "postgres"):
        # 附加的数据库本身可能还没有表，空库不算失败。
        return
    result = manager.execute(
        f"SELECT * FROM {quote_ident(alias)} LIMIT 5"
    )
    if not result.ok:
        raise ValueError(result.error)


def _source_form_fields(
        state: WorkspaceState,
        file_picker: ft.FilePicker,
        on_attach,
        on_validate,
        on_browse_odbc,
        on_source_change,
        pick_db_file,
) -> tuple[ft.Column, Callable[[], None], Callable[..., None]]:
    """构建添加数据源弹窗表单。

    返回 ``(表单控件, refresh 回调, show_msg 回调)``：切换连接类型时不再整体替换
    弹窗内容，而是原地更新各分区的可见性/文案后调用 ``refresh()``，
    避免内容替换不生效或弹窗闪烁。
    """
    is_file_type = state.source in (
        "duckdb", "sqlite", "csv", "excel", "json"
    )
    is_remote = state.source in ("mysql", "postgres")
    is_odbc = state.source == "odbc"

    # ---- 文件类型分区（duckdb/sqlite/csv/excel/json）----
    path_field = ft.TextField(
        label=_t(
            _FILE_PATH_LABELS.get(state.source, "src.path_default")
        ),
        value=state.db_path,
        on_change=lambda e: setattr(state, "db_path", e.control.value),
        read_only=True,
        suffix_icon=ft.IconButton(
            icon=ft.Icons.FOLDER_OPEN,
            tooltip=_t("src.browse"),
            on_click=pick_db_file,
        ),
    )
    encoding_dropdown = ft.Dropdown(
        visible=state.source == "csv",
        value=state.csv_encoding,
        label=_t("src.encoding"),
        options=[
            ft.DropdownOption(key="auto", text=_t("src.encoding_auto")),
            ft.DropdownOption(key="utf-8", text="UTF-8"),
            ft.DropdownOption(key="gb18030", text="GBK / GB18030"),
            ft.DropdownOption(key="big5", text="Big5"),
            ft.DropdownOption(key="utf-16", text="UTF-16"),
        ],
        on_select=lambda e: setattr(state, "csv_encoding", e.control.value),
    )
    sheet_field = ft.TextField(
        visible=state.source == "excel",
        label=_t("src.sheet_label"),
        value=state.sheet,
        on_change=lambda e: setattr(state, "sheet", e.control.value),
    )
    file_section = ft.Container(
        visible=is_file_type,
        content=ft.Column(
            [path_field, encoding_dropdown, sheet_field],
            spacing=10,
        ),
    )

    # ---- 远程数据库分区（mysql/postgres）----
    host_field = ft.TextField(
        label=_t("src.host"),
        value=state.host,
        on_change=lambda e: setattr(state, "host", e.control.value),
    )
    port_field = ft.TextField(
        label=_t("src.port"),
        value=state.port,
        width=110,
        on_change=lambda e: setattr(state, "port", e.control.value),
    )
    user_field = ft.TextField(
        label=_t("src.username"),
        value=state.user,
        expand=True,
        on_change=lambda e: setattr(state, "user", e.control.value),
    )
    password_field = ft.TextField(
        label=_t("src.password"),
        value=state.password,
        password=True,
        can_reveal_password=True,
        on_change=lambda e: setattr(state, "password", e.control.value),
    )
    dbname_field = ft.TextField(
        label=_t("src.database"),
        value=state.dbname,
        on_change=lambda e: setattr(state, "dbname", e.control.value),
    )
    extra_field = ft.TextField(
        label=_t("src.extra_label"),
        value=state.extra,
        hint_text=_t("src.extra_hint"),
        on_change=lambda e: setattr(state, "extra", e.control.value),
    )
    remote_section = ft.Container(
        visible=is_remote,
        content=ft.Column(
            [
                host_field,
                ft.Row([port_field, user_field], spacing=8),
                password_field,
                dbname_field,
                extra_field,
            ],
            spacing=10,
        ),
    )

    # ---- ODBC 分区 ----
    dsn_field = ft.TextField(
        label=_t("src.dsn_label"),
        value=state.dsn,
        hint_text=_t("src.dsn_hint"),
        disabled=state.odbc_mode != "dsn",
        on_change=lambda e: setattr(state, "dsn", e.control.value),
    )
    conn_str_field = ft.TextField(
        label=_t("src.conn_str_label"),
        value=state.conn_str,
        multiline=True,
        min_lines=3,
        max_lines=6,
        hint_text=("Driver={SQL Server};Server=...;Database=..."),
        disabled=state.odbc_mode != "conn",
        on_change=lambda e: setattr(state, "conn_str", e.control.value),
    )
    # DSN / 连接串 二选一：单选切换，未选中的一侧置灰，
    # 避免两处都填时不知道实际生效的是哪个。
    odbc_mode_group = ft.RadioGroup(
        value=state.odbc_mode,
        content=ft.Row(
            [
                ft.Radio(value="dsn", label=_t("src.mode_dsn")),
                ft.Radio(value="conn", label=_t("src.mode_conn_str")),
            ],
            spacing=16,
        ),
    )

    def _on_odbc_mode_change(e):
        """切换 DSN / 连接串 后立即刷新两个输入框的置灰状态。"""
        state.odbc_mode = e.control.value
        dsn_field.disabled = state.odbc_mode != "dsn"
        conn_str_field.disabled = state.odbc_mode != "conn"
        try:
            dsn_field.update()
            conn_str_field.update()
        except RuntimeError:
            pass

    odbc_mode_group.on_change = _on_odbc_mode_change
    odbc_query_field = ft.TextField(
        label=_t("src.remote_query_label"),
        value=state.dbname,
        hint_text=_t("src.remote_query_hint"),
        on_change=lambda e: setattr(state, "dbname", e.control.value),
    )
    odbc_extra_field = ft.TextField(
        label=_t("src.extra_odbc_label"),
        value=state.extra,
        hint_text=_t("src.extra_odbc_hint"),
        on_change=lambda e: setattr(state, "extra", e.control.value),
    )
    odbc_section = ft.Container(
        visible=is_odbc,
        content=ft.Column(
            [
                odbc_mode_group,
                dsn_field,
                conn_str_field,
                ft.Row(
                    [
                        odbc_query_field,
                        ft.IconButton(
                            icon=ft.Icons.TABLE_CHART,
                            tooltip=_t("src.browse_tables"),
                            on_click=on_browse_odbc,
                        ),
                    ],
                    spacing=4,
                ),
                odbc_extra_field,
            ],
            spacing=10,
        ),
    )

    # 表单内反馈条：验证/附加的结果直接显示在弹窗里，
    # 避免只写底部状态栏导致用户以为"点了没反应"。
    msg_text = ft.Text(visible=False, selectable=True, size=12)

    def show_msg(text: str, *, error: bool = True):
        msg_text.value = text
        msg_text.color = ft.Colors.ERROR if error else ft.Colors.PRIMARY
        msg_text.visible = True
        try:
            msg_text.update()
        except RuntimeError:
            # 事件分发期间控件被冻结时无法就地更新；
            # 属性已写入，等下一次重渲染自然生效。
            pass

    def refresh():
        """按当前 state.source 原地刷新各分区的可见性与文案。"""
        file_visible = state.source in (
            "duckdb", "sqlite", "csv", "excel", "json"
        )
        file_section.visible = file_visible
        remote_section.visible = state.source in ("mysql", "postgres")
        odbc_section.visible = state.source == "odbc"
        path_field.label = _t(
            _FILE_PATH_LABELS.get(state.source, "src.path_default")
        )
        path_field.value = state.db_path
        encoding_dropdown.visible = state.source == "csv"
        sheet_field.visible = state.source == "excel"
        port_field.value = state.port
        dsn_field.disabled = state.odbc_mode != "dsn"
        conn_str_field.disabled = state.odbc_mode != "conn"
        for ctl in (
                file_section,
                remote_section,
                odbc_section,
                path_field,
                encoding_dropdown,
                sheet_field,
                port_field,
                dsn_field,
                conn_str_field,
        ):
            try:
                ctl.update()
            except RuntimeError:
                pass

    fields = ft.Column(
        [
            ft.Dropdown(
                value=state.source,
                label=_t("src.conn_type"),
                options=[
                    ft.DropdownOption(
                        key="duckdb", text=_t("src.type_duckdb")
                    ),
                    ft.DropdownOption(
                        key="sqlite", text=_t("src.type_sqlite")
                    ),
                    ft.DropdownOption(key="csv", text=_t("src.type_csv")),
                    ft.DropdownOption(
                        key="excel", text=_t("src.type_excel")
                    ),
                    ft.DropdownOption(key="json", text=_t("src.type_json")),
                    ft.DropdownOption(key="mysql", text="MySQL"),
                    ft.DropdownOption(key="postgres", text="PostgreSQL"),
                    ft.DropdownOption(key="odbc", text="ODBC"),
                ],
                on_select=on_source_change,
            ),
            ft.TextField(
                label=_t("src.alias_label"),
                value=state.alias,
                on_change=lambda e: setattr(state, "alias", e.control.value),
            ),
            file_section,
            remote_section,
            odbc_section,
            msg_text,
        ],
        spacing=10,
        width=540,
        scroll=ft.ScrollMode.AUTO,
    )
    return fields, refresh, show_msg


@ft.component
def SQLWorkspace():
    page = ft.context.page
    manager = get_manager()
    meta = get_meta_store()

    # ------------------------------------------------------------------
    # 启动优化：先渲染轻量首屏（启动动画），再异步附加数据源与加载元数据，
    # 避免在 initial_state 中阻塞 UI 线程，同时呈现过渡动画。
    # ------------------------------------------------------------------
    loading, set_loading = ft.use_state(True)

    def initial_state() -> WorkspaceState:
        """轻量级初始状态：仅读取主题/语言与加载提示，耗时的数据库
        附加/元数据加载推迟到异步副作用中完成。"""
        state = WorkspaceState()
        state.theme_mode = meta.get_setting("theme_mode", "system") or "system"
        state.lang = meta.get_setting("lang", "zh") or "zh"
        set_language(state.lang)
        state.status = _t("ws.loading")
        try:
            state.sidebar_width = max(
                _SIDEBAR_MIN_WIDTH,
                min(_SIDEBAR_MAX_WIDTH, float(meta.get_setting("sidebar_width", "300"))),
            )
        except (TypeError, ValueError):
            state.sidebar_width = 300.0
        return state

    async def _load_workspace():
        """异步加载：附加保存的数据源、加载数据库/文件视图元信息与 SQL 面板。

        所有耗时的数据库操作放到线程池执行，主线程（UI）保持流畅；
        每个数据源的附加都带超时保护，避免单个远程库连接挂起导致
        永远停在启动动画上。
        """
        loop = asyncio.get_running_loop()
        try:
            # 首次运行时写入演示数据源/面板（快速本地写入）。
            await loop.run_in_executor(None, _seed_demo_sources, meta)
            await asyncio.sleep(0)
            await loop.run_in_executor(None, _seed_demo_composes, meta)
            await asyncio.sleep(0)

            rows = await loop.run_in_executor(None, meta.list_sources)
            total = len(rows)
            failed: list[str] = []
            for i, row in enumerate(rows):
                try:
                    await asyncio.wait_for(
                        loop.run_in_executor(None, _attach_from_row, manager, row),
                        timeout=15,
                    )
                except asyncio.TimeoutError:
                    failed.append(f"{row['alias']}（{_t('ws.load_timeout')}）")
                except Exception as exc:  # noqa: BLE001 - 单个失败不影响启动
                    failed.append(f"{row['alias']}（{exc}）")
                state.status = _t("ws.loading_source", n=i + 1, total=total)
                await asyncio.sleep(0)

            async def _introspect():
                """读取所有已附加库的表/列结构。"""
                dbs = await loop.run_in_executor(None, manager.list_databases)
                tables: dict[str, list[dict]] = {}
                for db in dbs:
                    tables[db["name"]] = await loop.run_in_executor(
                        None, manager.list_tables, db["name"]
                    )
                    await asyncio.sleep(0)
                columns: dict[tuple, list[dict]] = {}
                for db in dbs:
                    for t in tables[db["name"]]:
                        key = (db["name"], t["schema"], t["name"])
                        columns[key] = await loop.run_in_executor(
                            None, manager.list_columns, *key
                        )
                        await asyncio.sleep(0)
                return dbs, tables, columns

            state.status = _t("ws.loading_introspect")
            await asyncio.sleep(0)
            try:
                (
                    state.dbs,
                    state.tables,
                    state.columns,
                ) = await asyncio.wait_for(_introspect(), timeout=60)
            except asyncio.TimeoutError:
                failed.append(_t("ws.load_timeout"))

            state.files = await loop.run_in_executor(None, manager.list_files)
            await asyncio.sleep(0)

            view_columns: dict[str, list[dict]] = {}
            for f in state.files:
                alias = f["alias"]
                try:
                    view_columns[alias] = await asyncio.wait_for(
                        loop.run_in_executor(
                            None, manager.list_view_columns, alias
                        ),
                        timeout=30,
                    )
                except asyncio.TimeoutError:
                    view_columns[alias] = []
                    failed.append(f"{alias}（{_t('ws.load_timeout')}）")
                state.status = _t(
                    "ws.loading_views", n=len(view_columns), total=len(state.files)
                )
                await asyncio.sleep(0)
            state.view_columns = view_columns
            await asyncio.sleep(0)

            state.composes = [
                ComposeItem(
                    id=c["id"],
                    expanded=False,
                    title=c["title"],
                    note=c["note"],
                    sql=c["sql"],
                    writable=c["writable"],
                )
                for c in await loop.run_in_executor(None, meta.list_composes)
            ]

            if failed:
                state.status = _t("ws.status_failed", detail="；".join(failed))
            else:
                state.status = _t(
                    "ws.status_loaded",
                    sources=total,
                    panels=len(state.composes),
                )
        except Exception as exc:  # noqa: BLE001 - 兜底：避免卡死在加载页
            state.status = _t(
                "ws.status_failed", detail=f"{type(exc).__name__}: {exc}"
            )
        finally:
            set_loading(False)

    state, _ = ft.use_state(initial_state)
    ft.use_effect(_load_workspace, [])
    file_picker, _ = ft.use_state(ft.FilePicker)
    clipboard, _ = ft.use_state(ft.Clipboard)
    add_dialog, set_add_dialog = ft.use_state(lambda: None)

    def _apply_theme():
        page.theme_mode = ft.ThemeMode[state.theme_mode.upper()]

    ft.use_effect(_apply_theme, [state.theme_mode])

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
        state.status = _t(
            "ws.status_sources", n=len(state.dbs) + len(state.files)
        )

    def _attach_from_state() -> str:
        """按表单状态执行附加，返回别名；失败抛异常。"""
        if state.source in ("duckdb", "sqlite"):
            path = state.db_path.strip()
            if not path:
                raise ValueError(_t("src.need_db_file"))
            return manager.attach(path, state.alias, state.source)
        if state.source in ("csv", "excel", "json"):
            path = state.db_path.strip()
            if not path:
                raise ValueError(_t("src.need_data_file"))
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
                raise ValueError(_t("src.need_odbc"))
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
        if state.odbc_mode == "conn":
            # 明确选择"手写连接串"时不再回退到 DSN。
            if conn:
                return conn
            raise ValueError(_t("src.need_odbc"))
        if dsn:
            return f"DSN={dsn}"
        if conn:
            return conn
        raise ValueError(_t("src.need_odbc"))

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

    # 当前弹窗表单的 refresh 回调；open_add_source_dialog 时赋值。
    form_refresh: list = []
    form_show_msg: list = []

    def _show_form_msg(text: str, *, error: bool = True):
        if form_show_msg:
            form_show_msg[0](text, error=error)

    def _rollback(alias: str):
        """按类型回滚一次附加（探针失败/持久化失败时清理现场）。"""
        try:
            if state.source in ("csv", "excel", "json", "odbc"):
                manager.detach_file(alias)
            else:
                manager.detach(alias)
        except Exception:  # noqa: BLE001 - 回滚失败不再叠加报错
            pass

    def _build_add_dialog() -> ft.AlertDialog:
        fields, refresh, show_msg = _source_form_fields(
            state,
            file_picker,
            do_attach,
            do_validate,
            browse_odbc_tables,
            on_source_change,
            pick_db_file,
        )
        form_refresh.clear()
        form_refresh.append(refresh)
        form_show_msg.clear()
        form_show_msg.append(show_msg)
        return ft.AlertDialog(
            modal=False,
            title=ft.Text(_t("dl.add_source")),
            content=fields,
            actions=[
                ft.TextButton(
                    _t("dl.cancel"), on_click=lambda _e: page.pop_dialog()
                ),
                ft.OutlinedButton(
                    _t("src.validate"),
                    icon=ft.Icons.FACT_CHECK,
                    on_click=do_validate,
                ),
                ft.FilledButton(
                    _t("src.attach"),
                    icon=ft.Icons.ADD_LINK,
                    on_click=do_attach,
                ),
            ],
        )

    def on_source_change(e):
        state.source = e.control.value
        if state.source == "mysql" and not state.port:
            state.port = "3306"
        elif state.source == "postgres" and not state.port:
            state.port = "5432"
        # 原地刷新各分区可见性，避免整体替换弹窗内容导致不生效/闪烁。
        if form_refresh:
            form_refresh[0]()

    async def pick_db_file(_e):
        exts = {
            "duckdb": ["duckdb", "db"],
            "sqlite": ["db", "sqlite", "sqlite3"],
            "csv": ["csv"],
            "excel": ["xlsx", "xls"],
            "json": ["json", "jsonl", "ndjson"],
        }.get(state.source, [])
        picked = await file_picker.pick_files(
            dialog_title=_t("src.pick_file"),
            file_type=ft.FilePickerFileType.CUSTOM,
            allowed_extensions=exts,
        )
        if picked and picked[0].path:
            state.db_path = picked[0].path
            # 文件选择后回显到只读路径框（该控件不在事件链上，需手动刷新）。
            if form_refresh:
                form_refresh[0]()

    def open_add_source_dialog(_e=None):
        dialog = _build_add_dialog()
        set_add_dialog(dialog)
        page.show_dialog(dialog)

    # ------------------------------------------------------------------
    # ODBC 远程表浏览与批量导入
    # ------------------------------------------------------------------

    def _unique_alias(base: str) -> str:
        """把远程表名转成合法且未被占用的别名。"""
        cleaned = "".join(
            ch if ch.isalnum() or ch == "_" else "_" for ch in base
        ).strip("_") or "odbc_table"
        if cleaned[0].isdigit():
            cleaned = "t_" + cleaned
        taken = (
                {d["name"] for d in manager.list_databases()}
                | {f["alias"] for f in manager.list_files()}
        )
        alias, i = cleaned, 1
        while alias in taken:
            i += 1
            alias = f"{cleaned}_{i}"
        return alias

    async def browse_odbc_tables(_e=None):
        """列出远程表并弹出勾选框，确认后一次导入多张表视图。"""
        try:
            conn_str = _odbc_conn_str()
        except ValueError as exc:
            _show_form_msg(str(exc))
            return
        state.status = _t("ws.loading")
        loop = asyncio.get_running_loop()
        try:
            tables = await asyncio.wait_for(
                loop.run_in_executor(
                    None,
                    manager.odbc_list_tables,
                    conn_str,
                    state.extra.strip(),
                ),
                timeout=60,
            )
        except Exception as exc:  # noqa: BLE001 - 失败直接反馈在弹窗里
            _show_form_msg(_t("ws.odbc_tables_failed", detail=exc))
            return
        if not tables:
            _show_form_msg(_t("ws.odbc_tables_failed", detail="未发现任何表"))
            return
        _show_odbc_pick_dialog(conn_str, tables)

    def _show_odbc_pick_dialog(conn_str: str, tables: list[dict]):
        checkboxes: dict[str, ft.Checkbox] = {}

        def set_all(value: bool):
            for cb in checkboxes.values():
                cb.value = value
            try:
                picks_column.update()
            except RuntimeError:
                pass

        for item in tables:
            q = item["qualified"]
            checkboxes[q] = ft.Checkbox(label=q, value=False)
        picks_column = ft.Column(
            list(checkboxes.values()),
            spacing=4,
            scroll=ft.ScrollMode.AUTO,
        )

        def do_import(_ev):
            selected = [q for q, cb in checkboxes.items() if cb.value]
            if not selected:
                _show_form_msg(_t("ws.odbc_none_selected"))
                return
            imported: list[str] = []
            failed: list[str] = []
            for q in selected:
                alias = _unique_alias(q.split(".")[-1])
                try:
                    manager.attach_odbc(alias, conn_str=conn_str, query=q)
                    meta.add_source(
                        type="odbc",
                        alias=alias,
                        dsn=conn_str,
                        table_name=q,
                    )
                    imported.append(alias)
                except Exception as exc:  # noqa: BLE001 - 单表失败继续导入
                    failed.append(f"{alias}: {exc}")
            refresh_dbs()
            page.pop_dialog()
            if imported:
                _reset_form()
                state.status = _t(
                    "ws.odbc_imported",
                    n=len(imported),
                    failed=(
                        _t(
                            "ws.odbc_import_failed_part",
                            n=len(failed),
                            detail="；".join(failed[:3]),
                        )
                        if failed
                        else ""
                    ),
                )
            elif failed:
                state.status = _t(
                    "ws.odbc_tables_failed", detail="；".join(failed[:3])
                )

        page.show_dialog(
            ft.AlertDialog(
                modal=False,
                title=ft.Text(_t("src.pick_tables_title")),
                content=ft.Container(
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.TextButton(
                                        _t("src.select_all"),
                                        on_click=lambda _e: set_all(True),
                                    ),
                                    ft.TextButton(
                                        _t("src.clear_all"),
                                        on_click=lambda _e: set_all(False),
                                    ),
                                ],
                                spacing=8,
                            ),
                            ft.Container(
                                content=picks_column,
                                width=420,
                                height=360,
                            ),
                        ],
                        spacing=8,
                        tight=True,
                    )
                ),
                actions=[
                    ft.TextButton(
                        _t("dl.cancel"), on_click=lambda _e: page.pop_dialog()
                    ),
                    ft.FilledButton(
                        _t("src.import_tables"),
                        icon=ft.Icons.DOWNLOAD,
                        on_click=do_import,
                    ),
                ],
            )
        )

    def _attach_once():
        """校验必填项并执行附加，返回别名；失败抛异常。"""
        _validate_form(state)
        return _attach_from_state()

    def do_validate(_ev=None):
        """只验证不保存：临时附加 → 探针查询 → 回滚，结果弹窗内反馈。"""
        alias = None
        try:
            alias = _attach_once()
            _probe_source(manager, alias, state.source)
        except Exception as exc:  # noqa: BLE001 - 结果要直接展示给用户
            if alias is not None:
                _rollback(alias)
            _show_form_msg(_t("ws.validate_failed", alias=alias or "?", detail=exc))
            return
        _show_form_msg(_t("ws.validate_ok", alias=alias), error=False)

    def do_attach(_ev):
        try:
            alias = _attach_once()
        except Exception as exc:  # noqa: BLE001 - 异常要展示给用户
            _show_form_msg(_t("ws.attach_failed", detail=exc))
            return
        try:
            _save_source_to_meta(alias)
        except Exception as exc:  # noqa: BLE001
            _rollback(alias)
            _show_form_msg(_t("ws.attach_saved_failed", detail=exc))
            return
        _reset_form()
        refresh_dbs()
        state.status = _t("ws.attached", alias=alias)
        page.pop_dialog()

    def confirm_detach_file(alias: str):
        try:
            manager.detach_file(alias)
            meta.remove_source(alias)
        except Exception as exc:  # noqa: BLE001
            state.status = _t("ws.detach_file_failed", detail=exc)
        else:
            refresh_dbs()
            state.status = _t("ws.file_removed", alias=alias)
        page.pop_dialog()

    def do_detach_file(alias: str):
        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(_t("dl.detach_file")),
                content=ft.Text(_t("dl.detach_file_confirm", alias=alias)),
                actions=[
                    ft.TextButton(
                        _t("dl.cancel"), on_click=lambda _e: page.pop_dialog()
                    ),
                    ft.FilledButton(
                        _t("dl.remove"),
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
            state.status = _t("ws.detach_failed", detail=exc)
        else:
            refresh_dbs()
            state.status = _t("ws.detached", name=name)
        page.pop_dialog()

    def do_detach(name: str):
        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(_t("dl.detach_db")),
                content=ft.Text(_t("dl.detach_db_confirm", name=name)),
                actions=[
                    ft.TextButton(
                        _t("dl.cancel"), on_click=lambda _e: page.pop_dialog()
                    ),
                    ft.FilledButton(
                        _t("dl.detach"),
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
        state.status = _t("ws.preview_added", title=title)
        await run_compose(item, manager)

    async def preview_file(alias: str):
        await _add_preview_compose(
            f"{_t('ws.preview_prefix')}{alias}",
            f'SELECT * FROM "{alias}" LIMIT 100;',
        )

    async def preview_table(db: str, schema: str, name: str):
        await _add_preview_compose(
            f"{_t('ws.preview_prefix')}{name}",
            f"SELECT * FROM {_table_ref(db, schema, name)} LIMIT 100;",
        )

    def add_compose(_e=None):
        panel_no = len(state.composes) + 1
        title = _t("sq.sql_title", n=panel_no)
        compose_id = meta.add_compose(
            title=title,
            sql="",
            writable=False,
        )
        state.composes.append(
            ComposeItem(
                id=compose_id,
                title=title,
                sql="",
                writable=False,
            )
        )
        state.status = _t("ws.panel_added", title=title)

    def confirm_remove_compose(compose_id: int):
        try:
            meta.remove_compose(compose_id)
        except Exception as exc:  # noqa: BLE001
            state.status = _t("ws.delete_failed", detail=exc)
        else:
            state.composes = [
                c for c in state.composes if c.id != compose_id
            ]
            state.status = _t("ws.panel_deleted")
        page.pop_dialog()

    def remove_compose(compose_id: int):
        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(_t("dl.delete_panel")),
                content=ft.Text(_t("dl.delete_panel_confirm")),
                actions=[
                    ft.TextButton(
                        _t("dl.cancel"), on_click=lambda _e: page.pop_dialog()
                    ),
                    ft.FilledButton(
                        _t("dl.delete"),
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
            state.status = _t("ws.batch_delete_failed", detail=exc)
        else:
            ids = {c.id for c in selected}
            state.composes = [c for c in state.composes if c.id not in ids]
            state.status = _t("ws.batch_deleted", n=len(selected))
        state.select_mode = False
        page.pop_dialog()

    def delete_selected(_e=None):
        count = sum(1 for c in state.composes if c.selected)
        if count == 0:
            state.status = _t("ws.select_first")
            return
        page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(_t("dl.batch_delete")),
                content=ft.Text(_t("dl.batch_delete_confirm", n=count)),
                actions=[
                    ft.TextButton(
                        _t("dl.cancel"), on_click=lambda _e: page.pop_dialog()
                    ),
                    ft.FilledButton(
                        _t("dl.delete"),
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
        update_delete_count()

    def show_conn_info(db_name: str):
        """在库的右键菜单里展示该数据源的连接信息。"""
        info = next(
            (d for d in state.dbs if d["name"] == db_name), None
        )
        type_label = (
            _db_type_label(info["type"]) if info else _t("src.dbtype_other")
        )
        path = (info or {}).get("path", "") or "-"

        def info_row(label: str, value: str):
            return ft.Row(
                [
                    ft.Text(label, size=12, color=ft.Colors.GREY, width=90),
                    ft.Text(
                        value,
                        size=13,
                        selectable=True,
                        expand=True,
                        overflow=ft.TextOverflow.CLIP,
                    ),
                ],
                spacing=8,
            )

        page.show_dialog(
            ft.AlertDialog(
                modal=False,
                title=ft.Text(_t("ws.conn_info_title", name=db_name)),
                content=ft.Container(
                    width=460,
                    content=ft.Column(
                        [
                            info_row(_t("ws.conn_info_alias"), db_name),
                            info_row(_t("ws.conn_info_type"), type_label),
                            info_row(_t("ws.conn_info_path"), str(path)),
                        ],
                        spacing=10,
                        tight=True,
                    ),
                ),
                actions=[
                    ft.FilledButton(
                        _t("dl.close"),
                        on_click=lambda _e: page.pop_dialog(),
                    ),
                ],
            )
        )

    def toggle_all_expand(_e=None):
        if not state.composes:
            return
        any_expanded = any(c.expanded for c in state.composes)
        for c in state.composes:
            c.expanded = not any_expanded
        state.status = (
            _t("ws.collapsed_all") if any_expanded else _t("ws.expanded_all")
        )

    def reset_layout(_e=None):
        """重置主页面布局到默认状态。

        - 侧栏宽度恢复默认 300 并持久化；
        - 所有 SQL 面板折叠、关闭说明、结果回到第一页；
        - 数据源树（库/表/文件/复合列）全部收起。
        """
        state.sidebar_width = 300.0
        meta.set_setting("sidebar_width", "300")
        for c in state.composes:
            c.expanded = False
            c.show_note = False
            c.page_idx = 0
        state.expanded_dbs = {}
        state.expanded_tables = {}
        state.expanded_files = {}
        state.expanded_columns = {}
        state.status = _t("ws.layout_reset")

    async def copy_table_ref(
            db: str, schema: str, name: str, mode: str
    ):
        full = f'"{db}"."{schema}"."{name}"'
        text = full if mode == "full" else name
        await clipboard.set(text)
        state.status = (
            _t("ws.copied_ref", text=text)
            if mode == "full"
            else _t("ws.copied_name", text=text)
        )

    async def copy_file_ref(alias: str):
        text = f'"{alias}"'
        await clipboard.set(text)
        state.status = _t("ws.copied_ref", text=text)

    # ------------------------------------------------------------------
    # 主题 / 语言 / 关于
    # ------------------------------------------------------------------

    def on_theme_change(e):
        value = e.control.value
        state.theme_mode = value
        page.theme_mode = ft.ThemeMode[value.upper()]
        meta.set_setting("theme_mode", value)

    def on_lang_change(e):
        value = e.control.value
        set_language(value)
        meta.set_setting("lang", value)
        state.lang = value

    def go_settings(_e=None):
        state.view = "settings"

    def go_main(_e=None):
        state.view = "main"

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

    def toggle_column(
            owner_key: tuple,
            path: str,
            col_name: str,
            col_type: str,
            ref_sql: str,
    ):
        """展开/收起复合类型列；首次展开时解析子字段并缓存。"""
        key = (owner_key, path)
        opening = not state.expanded_columns.get(key, False)
        state.expanded_columns = {**state.expanded_columns, key: opening}
        if opening and key not in state.column_subfields_cache:
            try:
                children = manager.column_subfields(
                    ref_sql, col_name, col_type
                )
            except Exception:  # noqa: BLE001 - 解析失败按无子字段展示
                children = []
            state.column_subfields_cache = {
                **state.column_subfields_cache,
                key: children,
            }

    def _column_row(
            node: dict,
            depth: int,
            owner_key: tuple,
            ref_sql: str,
    ) -> ft.Control:
        """渲染一个列（或子字段）行：名称 + 类型徽标/摘要 + Tooltip。

        复合类型行可点击展开，递归渲染子字段树。
        """
        name = node.get("name", "")
        col_type = node.get("type", "") or ""
        path = name or col_type
        key = (owner_key, path)
        embedded = node.get("children")
        compound = bool(embedded) or is_compound_type(col_type)
        expanded = state.expanded_columns.get(key, False)

        def make_toggle_handler():
            def handler(_e):
                toggle_column(owner_key, path, name, col_type, ref_sql)

            return handler

        leading: ft.Control
        if compound:
            leading = ft.IconButton(
                icon=(
                    ft.Icons.EXPAND_MORE
                    if expanded
                    else ft.Icons.CHEVRON_RIGHT
                ),
                icon_size=14,
                visual_density=ft.VisualDensity.COMPACT,
                on_click=make_toggle_handler(),
            )
        else:
            leading = ft.Container(width=32)

        type_text = _short_type(col_type) if compound else col_type
        controls: list[ft.Control] = [
            ft.Container(
                padding=ft.Padding(left=depth * 14, top=0, bottom=0, right=0),
                content=ft.Row(
                    [
                        leading,
                        ft.Text(
                            name,
                            size=12,
                            font_family="Consolas",
                            expand=True,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                            tooltip=col_type,
                        ),
                        _type_badge(col_type) or ft.Container(width=0),
                        ft.Text(
                            type_text,
                            size=11,
                            color=ft.Colors.GREY,
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                    spacing=4,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                tooltip=f"{path}: {col_type}",
            )
        ]

        if compound and expanded:
            if embedded is not None:
                children: list[dict] = list(embedded)
            else:
                children = list(
                    state.column_subfields_cache.get(key, [])
                )
            for child in children:
                controls.append(_column_row(child, depth + 1, owner_key, ref_sql))
            if not children:
                controls.append(
                    ft.Container(
                        padding=ft.Padding(
                            left=(depth + 1) * 14 + 32, top=0, bottom=0, right=0
                        ),
                        content=ft.Text(
                            "…",
                            size=11,
                            color=ft.Colors.GREY,
                        ),
                    )
                )
        return ft.Column(controls, spacing=0)

    # ------------------------------------------------------------------
    # 构建界面
    # ------------------------------------------------------------------
    def _splash_view() -> ft.Control:
        """启动动画：异步加载数据源时显示可动画的启动页。

        在耗时的数据库附加/元数据加载完成前，呈现一个带加载动画与占位
        波纹的轻量首屏；加载完成后由 AnimatedSwitcher 过渡到主界面。
        """
        return ft.Container(
            key="splash",
            expand=True,
            alignment=ft.Alignment.CENTER,
            content=ft.Column(
                [
                    ft.CupertinoActivityIndicator(
                        radius=18,
                        color=ft.Colors.PRIMARY,
                    ),
                    ft.Container(height=28),
                    ft.Text(
                        _t("app.title"),
                        size=24,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Container(height=10),
                    ft.Text(
                        state.status,
                        size=13,
                        color=ft.Colors.GREY,
                    ),
                    ft.Container(height=26),
                    ft.Container(
                        width=220,
                        height=10,
                        content=ft.Shimmer(
                            content=ft.Container(
                                height=10,
                                border_radius=5,
                                bgcolor=ft.Colors.GREY_300,
                            ),
                            base_color=ft.Colors.GREY_200,
                            highlight_color=ft.Colors.GREY_100,
                            period=800,
                        ),
                    ),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=0,
            ),
        )

    # 加载期间只渲染启动动画并立即返回，跳过左侧数据源树 / SQL 面板等
    # 重量级控件的构建，保证窗口出现后首屏无延迟。
    if loading:
        return ft.AnimatedSwitcher(
            content=_splash_view(),
            duration=600,
            reverse_duration=400,
            switch_in_curve=ft.AnimationCurve.EASE_OUT,
            switch_out_curve=ft.AnimationCurve.EASE_IN,
            transition=ft.AnimatedSwitcherTransition.FADE,
            expand=True,
        )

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
                           _column_row(
                               c,
                               0,
                               key,
                               _table_ref(db_name, t["schema"], t["name"]),
                           )
                           for c in cols
                       ] or [ft.Text(_t("ws.no_columns"), size=12, color=ft.Colors.GREY)]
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
                                    _t("ws.columns_count", n=len(cols)),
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
                            content=_t("ws.preview"),
                            icon=ft.Icons.PLAY_ARROW,
                            on_click=make_preview_handler(),
                        ),
                        ft.PopupMenuItem(
                            content=_t("ws.menu_copy_full"),
                            icon=ft.Icons.COPY,
                            on_click=make_copy_handler("full"),
                        ),
                        ft.PopupMenuItem(
                            content=_t("ws.menu_copy_name"),
                            icon=ft.Icons.COPY_ALL,
                            on_click=make_copy_handler("name"),
                        ),
                    ],
                )
            )
        # 右键菜单只包在库标题行上；若包住整个库节点（含展开的表格列表），
        # 右键表格时库菜单和表菜单会同时触发、重叠弹出。
        db_header = ft.Container(
            on_click=lambda _e, n=db_name: toggle_db(n),
            padding=ft.Padding(left=4, top=4, bottom=4, right=8),
            content=ft.Row(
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
                            f" · {_t('ws.tables_count', n=len(tables))}"
                        ),
                        size=12,
                        color=ft.Colors.GREY,
                    ),
                ],
                spacing=4,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )
        db_tile = ft.Column(
            [
                ft.ContextMenu(
                    content=db_header,
                    secondary_items=[
                        ft.PopupMenuItem(
                            content=_t("ws.conn_info"),
                            icon=ft.Icons.INFO_OUTLINE,
                            on_click=lambda _e, n=db_name: show_conn_info(n),
                        ),
                        ft.PopupMenuItem(
                            content=_t("ws.remove"),
                            icon=ft.Icons.DELETE_OUTLINE,
                            on_click=lambda _e, n=db_name: do_detach(n),
                        ),
                    ],
                ),
                ft.Container(
                    visible=db_expanded,
                    padding=ft.Padding(
                        left=16, top=0, bottom=0, right=0
                    ),
                    content=ft.Column(
                        [
                            *table_items,
                        ],
                        spacing=2,
                    ),
                ),
            ],
            spacing=0,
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
                            ft.Text(
                                alias,
                                size=14,
                                weight=ft.FontWeight.W_600,
                                expand=True,
                            ),
                            ft.Text(
                                _t(
                                    _FILE_KIND_LABELS.get(
                                        f['kind'], f['kind']
                                    )
                                ),
                                size=11,
                                color=ft.Colors.GREY,
                            ),
                        ],
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Text(
                        f['path'],
                        size=11,
                        color=ft.Colors.GREY,
                        text_align=ft.TextAlign.RIGHT,
                    ),
                    ft.Container(
                        visible=file_expanded,
                        padding=ft.Padding(
                            left=20, top=0, bottom=0, right=0
                        ),
                        content=ft.Column(
                            [
                                *[
                                    _column_row(
                                        c,
                                        0,
                                        ("view", alias),
                                        quote_ident(alias),
                                    )
                                    for c in state.view_columns.get(alias, [])
                                ],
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
                        content=_t("ws.preview"),
                        icon=ft.Icons.PLAY_ARROW,
                        on_click=make_file_preview_handler(),
                    ),
                    ft.PopupMenuItem(
                        content=_t("ws.menu_copy_ref"),
                        icon=ft.Icons.COPY,
                        on_click=make_file_copy_handler(),
                    ),
                    ft.PopupMenuItem(
                        content=_t("ws.remove"),
                        icon=ft.Icons.DELETE_OUTLINE,
                        on_click=lambda _e, a=alias: do_detach_file(a),
                    ),
                ],
            )
        )

    left_panel = ft.Container(
        width=state.sidebar_width,
        padding=12,
        content=ft.Column(
            [
                ft.Row([
                    # ft.Text("数据源", size=18, weight=ft.FontWeight.BOLD),
                    ft.OutlinedButton(
                        _t("set.title"),
                        icon=ft.Icons.SETTINGS,
                        on_click=go_settings,
                    ),
                    ft.FilledButton(
                        _t("ws.add_source"),
                        icon=ft.Icons.ADD_LINK,
                        on_click=open_add_source_dialog,
                    ),
                    ft.IconButton(
                        icon=ft.Icons.RESTORE,
                        tooltip=_t("ws.reset_layout"),
                        on_click=reset_layout,
                    ),
                ],

                ),

                ft.Divider(),
                ft.Row(
                    [
                        ft.Text(
                            _t("ws.sources_list"),
                            weight=ft.FontWeight.BOLD,
                        ),
                        ft.Text(
                            (
                                f"{len(state.dbs) + len(state.files)}"
                                f"{_t('ws.count_suffix')}"
                            ),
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
    )

    def on_divider_pan_update(e: ft.DragUpdateEvent):
        """拖动中:更新侧栏宽度，由 observable 状态自动驱动界面刷新。

        注意不能直接改 left_panel 等已构建控件（flet 冻结控件，
        会抛 Frozen controls cannot be updated），只能改状态。
        这里加 2px 阈值过滤微小抖动，减少重建频率保证跟手。
        """
        new_width = max(
            _SIDEBAR_MIN_WIDTH,
            min(_SIDEBAR_MAX_WIDTH, state.sidebar_width + e.global_delta.x),
        )
        if abs(new_width - state.sidebar_width) < 2:
            return
        state.sidebar_width = new_width

    def on_divider_pan_end(_e):
        """拖动结束后持久化侧栏宽度，下次启动恢复。"""
        meta.set_setting("sidebar_width", str(int(state.sidebar_width)))

    divider = ft.GestureDetector(
        mouse_cursor=ft.MouseCursor.RESIZE_LEFT_RIGHT,
        on_pan_update=on_divider_pan_update,
        on_pan_end=on_divider_pan_end,
        content=ft.Container(
            width=_DIVIDER_WIDTH,
            expand=True,
            alignment=ft.Alignment.CENTER,
            content=ft.Container(
                width=2,
                height=32,
                bgcolor=ft.Colors.OUTLINE,
                border_radius=2,
            ),
        ),
    )

    # ---- 右侧：exeSQLCompose 列表 ----
    def _selected_count() -> int:
        return sum(1 for c in state.composes if c.selected)

    # 选中数走 use_state：事件分发期间控件树被冻结，
    # 不能直接改控件属性，只能通过状态更新触发重渲染。
    sel_count, set_sel_count = ft.use_state(0)

    def update_delete_count(_e=None):
        """勾选变化时实时刷新「删除选中」按钮上的条目数。"""
        set_sel_count(_selected_count())

    compose_cards = [
        exeSQLCompose(
            item,
            on_remove=remove_compose,
            index=i,
            select_mode=state.select_mode,
            on_select_change=update_delete_count,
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
                            _t("ws.sql_panels"),
                            size=20,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ft.Container(expand=True),
                        ft.FilledButton(
                            _t("ws.new_panel"),
                            icon=ft.Icons.ADD,
                            tooltip=_t("ws.new_panel"),
                            on_click=add_compose,
                        ),
                        ft.Text(
                            state.status,
                            color=ft.Colors.GREY,
                            size=12,
                        ),
                        ft.OutlinedButton(
                            (
                                _t("ws.cancel_selection")
                                if state.select_mode
                                else _t("ws.select_multiple")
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
                                _t("ws.collapse_all")
                                if any(c.expanded for c in state.composes)
                                else _t("ws.expand_all")
                            ),
                            icon=(
                                ft.Icons.UNFOLD_LESS
                                if any(c.expanded for c in state.composes)
                                else ft.Icons.UNFOLD_MORE
                            ),
                            on_click=toggle_all_expand,
                        ),
                        ft.FilledButton(
                            content=ft.Row(
                                [
                                    ft.Icon(
                                        ft.Icons.DELETE_SWEEP, size=18
                                    ),
                                    ft.Text(
                                        _t("ws.delete_selected", n=sel_count)
                                    ),
                                ],
                                spacing=6,
                                tight=True,
                            ),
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
                                _t("ws.no_panels"),
                                color=ft.Colors.GREY,
                            ),
                        )
                    ],
                    spacing=6,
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
            tooltip=_t("ws.new_panel"),
            on_click=add_compose,
        )
        # 直接改 page 属性不会自动提交，必须手动 update 才会渲染出来；
        # 依赖 state.view：切到设置页隐藏悬浮球，回主界面恢复。
        page.floating_action_button.location = (
            ft.FloatingActionButtonLocation.END_FLOAT
        )
        page.floating_action_button.visible = state.view == "main"
        page.update()

    ft.use_effect(_init_fab, [state.view])

    # ------------------------------------------------------------------
    # 设置二级页面：主题 / 语言 / 功能说明 / 依赖致谢
    # ------------------------------------------------------------------
    settings_view = ft.Container(
        key="settings",
        expand=True,
        padding=ft.Padding(left=16, top=8, right=16, bottom=16),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.IconButton(
                            icon=ft.Icons.ARROW_BACK,
                            tooltip=_t("set.back"),
                            on_click=go_main,
                        ),
                        ft.Text(
                            _t("set.title"),
                            size=20,
                            weight=ft.FontWeight.BOLD,
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Divider(),
                ft.Text(_t("ws.theme"), weight=ft.FontWeight.W_600),
                ft.Dropdown(
                    value=state.theme_mode,
                    width=220,
                    options=[
                        ft.DropdownOption(
                            key="system",
                            text=_t("ws.theme_system"),
                        ),
                        ft.DropdownOption(
                            key="light",
                            text=_t("ws.theme_light"),
                        ),
                        ft.DropdownOption(
                            key="dark",
                            text=_t("ws.theme_dark"),
                        ),
                    ],
                    on_select=on_theme_change,
                ),
                ft.Text(_t("ws.language"), weight=ft.FontWeight.W_600),
                ft.Dropdown(
                    value=state.lang,
                    width=220,
                    options=[
                        ft.DropdownOption(key="zh", text="简体中文"),
                        ft.DropdownOption(key="en", text="English"),
                    ],
                    on_select=on_lang_change,
                ),
                ft.Divider(),
                ft.Text(
                    _t("about.features_title"),
                    weight=ft.FontWeight.W_600,
                ),
                ft.Text(_t("about.features"), size=12),
                ft.Divider(),
                ft.Text(
                    _t("about.thanks_title"),
                    weight=ft.FontWeight.W_600,
                ),
                ft.Text(_t("about.thanks"), size=12),
            ],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        ),
    )

    if state.view == "settings":
        active = settings_view
    else:
        active = ft.Row(
            [left_panel, divider, right_panel],
            key="main",
            expand=True,
            spacing=0,
        )

    # 用 AnimatedSwitcher 承载视图切换，呈现淡入淡出过渡动画：
    # 主界面 <-> 设置页。
    return ft.AnimatedSwitcher(
        content=active,
        duration=600,
        reverse_duration=400,
        switch_in_curve=ft.AnimationCurve.EASE_OUT,
        switch_out_curve=ft.AnimationCurve.EASE_IN,
        transition=ft.AnimatedSwitcherTransition.FADE,
        expand=True,
    )
