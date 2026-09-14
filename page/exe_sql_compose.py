"""exeSQLCompose 组件：单块 SQL 面板（编辑器 + 执行 + 结果 + 读写开关 + 说明）。"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Optional

import flet as ft

import flet_code_editor as fce

from core.duck_manager import QueryResult, get_manager
from core.i18n import t as _t
from core.meta_store import get_meta_store

#: 结果分页大小，避免一次性渲染过多行导致界面卡顿。
PAGE_SIZE = 200

#: 判定为“只读”的语句起始关键字。
_READ_KEYWORDS = {
    "select", "with", "show", "describe", "desc", "explain", "pragma",
    "values", "table", "summarize", "from", "union", "intersect", "except",
}

#: SQL 编辑器自动补全的常用关键字/函数（大小写不敏感匹配，插入大写）。
_SQL_KEYWORDS = (
    "SELECT", "FROM", "WHERE", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER",
    "FULL", "CROSS", "ON", "USING", "GROUP", "BY", "HAVING", "ORDER",
    "ASC", "DESC", "LIMIT", "OFFSET", "AS", "AND", "OR", "NOT", "NULL",
    "IS", "IN", "LIKE", "ILIKE", "BETWEEN", "EXISTS", "DISTINCT", "ALL",
    "UNION", "INTERSECT", "EXCEPT", "CASE", "WHEN", "THEN", "ELSE", "END",
    "WITH", "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE",
    "CREATE", "TABLE", "VIEW", "DROP", "ALTER", "ADD", "COLUMN", "INDEX",
    "PRIMARY", "KEY", "FOREIGN", "REFERENCES", "DEFAULT", "UNIQUE",
    "COUNT", "SUM", "AVG", "MIN", "MAX", "ROUND", "COALESCE", "CAST",
    "CONCAT", "SUBSTR", "UPPER", "LOWER", "LENGTH", "TRIM", "ABS",
    "DATE", "DATETIME", "TIMESTAMP", "CURRENT_DATE", "CURRENT_TIMESTAMP",
    "EXTRACT", "STRFTIME", "LIST", "UNNEST", "QUALIFY", "WINDOW", "OVER",
    "PARTITION", "ROWS", "RANGE", "PRAGMA", "SHOW", "DESCRIBE", "EXPLAIN",
    "ATTACH", "DETACH", "INSTALL", "LOAD",
)


def _code_theme(page: ft.Page) -> fce.CodeTheme:
    """按当前主题模式（手动切换优先，其次系统亮暗）返回代码主题。"""
    try:
        mode = getattr(page, "theme_mode", None)
        if mode == ft.ThemeMode.DARK:
            dark = True
        elif mode == ft.ThemeMode.LIGHT:
            dark = False
        else:
            dark = page.platform_brightness == ft.Brightness.DARK
    except Exception:  # noqa: BLE001 - 拿不到主题时退回浅色
        dark = False
    return fce.CodeTheme.DRACULA if dark else fce.CodeTheme.ATOM_ONE_LIGHT


def _autocomplete_words(manager) -> list[str]:
    """SQL 关键字 + 当前数据源中的库名/表名/列名。

    组件的补全匹配是大小写敏感的，因此关键字提供小写形式（与 SQL
    习惯一致）；标识符同时提供原始大小写与小写两种形式，保证小写
    输入也能命中。语言自身的 SQL 关键字（大写）由编辑器内置支持。
    """
    words = [w.lower() for w in _SQL_KEYWORDS]
    for w in manager.autocomplete_words():
        words.append(w)
        if w.lower() != w:
            words.append(w.lower())
    return list(dict.fromkeys(words))


@ft.observable
@dataclass
class ComposeItem:
    """一个 exeSQLCompose 面板的状态。"""

    id: int
    title: str = ""
    note: str = ""
    sql: str = ""
    writable: bool = False
    show_note: bool = False
    expanded: bool = False
    selected: bool = False
    # 运行期状态
    result: Optional[QueryResult] = None
    status: str = field(default_factory=lambda: _t("sq.ready"))
    running: bool = False
    page_idx: int = 0


def _strip_sql_comments(sql: str) -> str:
    """去掉 -- 行注释与 /* */ 块注释（简单启发式）。"""
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return sql


def is_write_statement(sql: str) -> bool:
    """判断一段 SQL 是否为写操作（启发式：看第一条有效语句的关键字）。"""
    cleaned = _strip_sql_comments(sql).strip()
    for line in cleaned.splitlines():
        line = line.strip()
        if not line:
            continue
        line = line.lstrip("(").strip()
        first = re.match(r"([A-Za-z_]+)", line)
        if not first:
            continue
        return first.group(1).lower() not in _READ_KEYWORDS
    return False


def _describe(result: QueryResult, page_idx: int) -> str:
    if result.error:
        return _t("sq.run_error")
    if result.is_select:
        pages = max(1, -(-result.total_rows // PAGE_SIZE))
        if result.truncated:
            text = _t(
                "sq.query_done_truncated",
                total=result.total_rows,
                shown=PAGE_SIZE * pages,
                page=page_idx + 1,
                pages=pages,
            )
        else:
            text = _t(
                "sq.query_done",
                total=result.total_rows,
                page=page_idx + 1,
                pages=pages,
            )
        return (
            f"{text} · {_t('sq.elapsed_label')} "
            f"{result.elapsed_ms:.1f} ms"
        )
    return (
        f"{_t('sq.success_affected', n=result.affected)} · "
        f"{_t('sq.elapsed_label')} {result.elapsed_ms:.1f} ms"
    )


async def run_compose(item: ComposeItem, manager=None) -> None:
    """执行 ComposeItem 的 SQL 并回写结果/状态（含只读拦截）。"""
    manager = manager or get_manager()
    sql_text = item.sql.strip()
    if not sql_text:
        item.status = _t("sq.enter_sql")
        return
    if not item.writable and is_write_statement(sql_text):
        item.status = _t("sq.readonly_blocked")
        return
    item.running = True
    item.status = _t("sq.running")
    item.result = None
    item.page_idx = 0
    try:
        result = await asyncio.to_thread(manager.execute, sql_text)
    except Exception as exc:  # noqa: BLE001 - 错误回显
        result = QueryResult(error=f"{type(exc).__name__}: {exc}")
    item.result = result
    item.running = False
    item.status = _describe(result, 0)


def _title_text(item: ComposeItem, index: int) -> str:
    """标题文案：折叠时把说明（或 SQL 摘要）内联到同一行，单行缩略。"""
    base = item.title or _t("sq.sql_title", n=index + 1)
    if item.expanded:
        return base
    note = item.note.strip()
    if note:
        return f"{base}：{note}"
    sql = item.sql.strip()
    return f"{base}：{sql}" if sql else base


@ft.component
def exeSQLCompose(
        item: ComposeItem,
        on_remove,
        index: int = 0,
        select_mode: bool = False,
        on_select_change=None,
):
    """一块 SQL 面板：标题栏 + 说明 + 编辑器 + 执行 + 结果。"""
    item, _ = ft.use_state(item)
    page = ft.context.page
    manager = get_manager()
    meta = get_meta_store()

    # ------------------------------------------------------------------
    # 事件处理
    # ------------------------------------------------------------------

    async def run_sql(_e=None):
        await run_compose(item, manager)

    def clear_sql(_e):
        item.sql = ""
        item.result = None
        item.status = _t("sq.cleared")
        meta.update_compose(item.id, sql="")

    def on_sql_change(e):
        item.sql = (
            e.data if isinstance(e.data, str) else getattr(e.control, "value", "")
        )
        meta.update_compose(item.id, sql=item.sql)

    def on_writable_change(e):
        item.writable = bool(e.control.value)
        meta.update_compose(item.id, writable=item.writable)
        item.status = (
            _t("sq.writes_on") if item.writable else _t("sq.readonly_on")
        )

    def toggle_note(_e):
        item.show_note = not item.show_note

    def on_note_change(e):
        item.note = e.control.value
        meta.update_compose(item.id, note=item.note)

    def toggle_expand(_e):
        item.expanded = not item.expanded

    def on_selected_change(e):
        item.selected = bool(e.control.value)
        if on_select_change:
            on_select_change()

    # ---- 编辑器失焦时收起自动补全提示框 ----
    # 不能在事件里直接改编辑器控件属性（flet 冻结控件），改用状态驱动。
    autocomplete_on, set_autocomplete_on = ft.use_state(True)

    async def on_editor_blur(_e):
        """编辑器失去焦点后关闭补全弹层，避免提示框残留悬浮在页面上。"""
        try:
            set_autocomplete_on(False)
            # 稍作等待后恢复开关，保证弹层已被销毁且不影响后续输入。
            await asyncio.sleep(0.05)
            set_autocomplete_on(True)
        except Exception:  # noqa: BLE001 - 控件已销毁时忽略
            pass

    # ---- 分页 ----
    def _go_page(target: int):
        if item.result is None or not item.result.is_select:
            return
        total_pages = max(1, -(-item.result.total_rows // PAGE_SIZE))
        item.page_idx = max(0, min(target, total_pages - 1))
        item.status = _describe(item.result, item.page_idx)

    def first_page(_e):
        _go_page(0)

    def prev_page(_e):
        _go_page(item.page_idx - 1)

    def next_page(_e):
        _go_page(item.page_idx + 1)

    def last_page(_e):
        _go_page(10 ** 9)

    def jump_page(_e):
        try:
            n = int(_e.control.value)
        except (ValueError, AttributeError):
            return
        _go_page(n - 1)

    # ------------------------------------------------------------------
    # 结果区
    # ------------------------------------------------------------------

    result = item.result
    if result is None:
        result_view = ft.Container(
            expand=True,
            alignment=ft.Alignment.CENTER,
            content=ft.Text(
                _t("sq.result_placeholder"),
                color=ft.Colors.GREY,
                size=12,
            ),
        )
    elif not result.ok:
        result_view = ft.Container(
            expand=True,
            padding=12,
            alignment=ft.Alignment.TOP_LEFT,
            content=ft.Column(
                [
                    ft.Text(
                        _t("sq.run_error"),
                        color=ft.Colors.RED,
                        weight=ft.FontWeight.BOLD,
                    ),
                    ft.Text(
                        result.error or "",
                        selectable=True,
                        color=ft.Colors.RED,
                        size=12,
                    ),
                ]
            ),
        )
    elif not result.columns:
        result_view = ft.Container(
            expand=True,
            alignment=ft.Alignment.CENTER,
            content=ft.Text(
                _t("sq.success_affected", n=result.affected),
                color=ft.Colors.GREEN,
                size=12,
            ),
        )
    else:
        start = item.page_idx * PAGE_SIZE
        page_rows = result.rows[start: start + PAGE_SIZE]
        total_pages = max(1, -(-result.total_rows // PAGE_SIZE))
        data_table = ft.DataTable(
            columns=[
                ft.DataColumn(
                    ft.Text(c, weight=ft.FontWeight.W_600, size=12)
                )
                for c in result.columns
            ],
            rows=[
                ft.DataRow(
                    cells=[ft.DataCell(ft.Text(v, size=11)) for v in row]
                )
                for row in page_rows
            ],
            heading_row_height=34,
            data_row_min_height=28,
            data_row_max_height=28,
            horizontal_margin=6,
            column_spacing=20,
        )
        result_view = ft.Column(
            [
                ft.Row(
                    [
                        # 预备导出操作符位置 todo！

                        ft.Container(expand=True),
                        ft.IconButton(
                            icon=ft.Icons.FIRST_PAGE,
                            disabled=item.page_idx == 0,
                            on_click=first_page,
                            tooltip=_t("sq.first_page"),
                            icon_size=16,
                        ),
                        ft.IconButton(
                            icon=ft.Icons.CHEVRON_LEFT,
                            disabled=item.page_idx == 0,
                            on_click=prev_page,
                            tooltip=_t("sq.prev_page"),
                            icon_size=16,
                        ),
                        ft.TextField(
                            value=str(item.page_idx + 1),
                            width=48,
                            height=32,
                            dense=True,
                            text_align=ft.TextAlign.CENTER,
                            on_submit=jump_page,
                            on_change=jump_page,
                            tooltip=_t("sq.jump_tip"),
                        ),
                        ft.Text(f"/ {total_pages}", size=11),
                        ft.IconButton(
                            icon=ft.Icons.CHEVRON_RIGHT,
                            disabled=item.page_idx + 1 >= total_pages,
                            on_click=next_page,
                            tooltip=_t("sq.next_page"),
                            icon_size=16,
                        ),
                        ft.IconButton(
                            icon=ft.Icons.LAST_PAGE,
                            disabled=item.page_idx + 1 >= total_pages,
                            on_click=last_page,
                            tooltip=_t("sq.last_page"),
                            icon_size=16,
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Container(
                    height=200,
                    padding=8,
                    border=ft.Border.all(
                        width=1, color=ft.Colors.OUTLINE_VARIANT
                    ),
                    border_radius=8,
                    clip_behavior=ft.ClipBehavior.HARD_EDGE,
                    content=ft.Column(
                        [
                            ft.Row(
                                [data_table],
                                scroll=ft.ScrollMode.AUTO,
                                vertical_alignment=ft.CrossAxisAlignment.START,
                            ),
                        ],
                        scroll=ft.ScrollMode.AUTO,
                        expand=True,
                    ),
                ),
            ],
            expand=True,
            spacing=4,
        )

    # ------------------------------------------------------------------
    # SQL 编辑器尺寸：行号宽度与编辑器高度随内容自适应
    # ------------------------------------------------------------------
    line_count = max(1, item.sql.count("\n") + 1)
    # 估算高度：内容行高 + 上下内边距，限制在 100~320 之间。
    editor_height = min(30 + 18 * line_count, 320)
    # gutter 实际给行号列的空间 = width - 32（隐藏的错误/折叠列）- margin。
    gutter_width = 48 + len(str(line_count)) * 9

    # ------------------------------------------------------------------
    # 面板
    # ------------------------------------------------------------------

    return ft.Card(
        content=ft.Container(
            padding=12,
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Checkbox(
                                value=item.selected,
                                visible=select_mode,
                                on_change=on_selected_change,
                            ),
                            ft.Text(
                                _title_text(item, index),
                                size=15,
                                weight=ft.FontWeight.BOLD,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Container(
                                expand=True,
                                         on_click=toggle_expand,
                                         ),
                            ft.Text(
                                _t("sq.allow_writes"),
                                size=11,
                                color=ft.Colors.GREY,
                            ),
                            ft.Switch(
                                value=item.writable,
                                on_change=on_writable_change,
                                tooltip=_t("sq.writable_tip"),
                            ),
                            ft.IconButton(
                                icon=(
                                    ft.Icons.EXPAND_LESS
                                    if item.expanded
                                    else ft.Icons.EXPAND_MORE
                                ),
                                tooltip=_t("sq.expand_collapse"),
                                icon_size=18,
                                on_click=toggle_expand,
                            ),

                            ft.IconButton(
                                icon=ft.Icons.DELETE_OUTLINE,
                                tooltip=_t("sq.delete_panel"),
                                icon_size=18,
                                on_click=lambda _e: on_remove(item.id),
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        tight=True,
                    ),

                    ft.Container(
                        visible=item.expanded,
                        content=ft.Column(
                            [
                                ft.Row(
                                    [
                                        ft.OutlinedButton(
                                            _t("sq.clear"),
                                            icon=ft.Icons.CLEAR_ALL,
                                            on_click=clear_sql,
                                        ),
                                        ft.FilledButton(
                                            _t("sq.run"),
                                            icon=ft.Icons.PLAY_ARROW,
                                            on_click=run_sql,
                                            disabled=item.running,
                                        ),
                                        ft.IconButton(
                                            icon=ft.Icons.NOTES,
                                            tooltip=_t("sq.note_label"),
                                            icon_size=18,
                                            on_click=toggle_note,
                                        ),
                                        ft.Container(
                                            visible=item.show_note,
                                            content=ft.TextField(
                                                value=item.note,
                                                label=_t("sq.note_label"),
                                                multiline=True,
                                                min_lines=1,
                                                max_lines=3,
                                                dense=True,
                                                on_change=on_note_change,
                                            ),
                                        ),

                                        ft.ProgressRing(
                                            width=14,
                                            height=14,
                                            stroke_width=2,
                                            visible=item.running,
                                        ),
                                        ft.Text(
                                            item.status,
                                            color=ft.Colors.GREY,
                                            size=11,
                                            expand=True,
                                        ),

                                    ],
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                ),
                                ft.Container(
                                    height=editor_height,
                                    border=ft.Border.all(
                                        width=1,
                                        color=ft.Colors.OUTLINE_VARIANT,
                                    ),
                                    border_radius=8,
                                    clip_behavior=ft.ClipBehavior.HARD_EDGE,
                                    content=fce.CodeEditor(
                                        language=fce.CodeLanguage.SQL,
                                        code_theme=_code_theme(page),
                                        value=item.sql,
                                        text_style=ft.TextStyle(
                                            font_family="Consolas", size=13
                                        ),
                                        gutter_style=fce.GutterStyle(
                                            text_style=ft.TextStyle(
                                                font_family="Consolas", size=11
                                            ),
                                            show_line_numbers=True,
                                            show_folding_handles=False,
                                            show_errors=False,
                                            margin=8,
                                            width=gutter_width,
                                        ),
                                        padding=8,
                                        autocomplete=autocomplete_on,
                                        autocomplete_words=_autocomplete_words(
                                            manager
                                        ),
                                        on_change=on_sql_change,
                                        on_blur=on_editor_blur,
                                    ),
                                ),

                                result_view,
                            ],
                            spacing=8,
                            expand=True,
                        ),
                    ),
                ],
                spacing=8,
            ),
        )
    )
