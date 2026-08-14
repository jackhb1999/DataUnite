"""exeSQLCompose 组件：单块 SQL 面板（编辑器 + 执行 + 结果 + 读写开关 + 说明）。"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from typing import Optional

import flet as ft

from core.duck_manager import QueryResult, get_manager
from core.meta_store import get_meta_store

#: 结果分页大小，避免一次性渲染过多行导致界面卡顿。
PAGE_SIZE = 200

#: 判定为“只读”的语句起始关键字。
_READ_KEYWORDS = {
    "select", "with", "show", "describe", "desc", "explain", "pragma",
    "values", "table", "summarize", "from", "union", "intersect", "except",
}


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
    expanded: bool = True
    selected: bool = False
    # 运行期状态
    result: Optional[QueryResult] = None
    status: str = "就绪"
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
        return "执行出错"
    if result.is_select:
        pages = max(1, -(-result.total_rows // PAGE_SIZE))
        if result.truncated:
            text = (
                f"查询完成：共 {result.total_rows} 行，"
                f"仅展示前 {PAGE_SIZE * pages} 行（第 {page_idx + 1}/{pages} 页）"
            )
        else:
            text = f"查询完成：{result.total_rows} 行（第 {page_idx + 1}/{pages} 页）"
        return f"{text} · 耗时 {result.elapsed_ms:.1f} ms"
    return f"语句执行成功 · 影响 {result.affected} 行 · 耗时 {result.elapsed_ms:.1f} ms"


async def run_compose(item: ComposeItem, manager=None) -> None:
    """执行 ComposeItem 的 SQL 并回写结果/状态（含只读拦截）。"""
    manager = manager or get_manager()
    sql_text = item.sql.strip()
    if not sql_text:
        item.status = "请输入 SQL"
        return
    if not item.writable and is_write_statement(sql_text):
        item.status = (
            "只读模式：该语句包含写操作，请打开「允许写入」开关后再执行"
        )
        return
    item.running = True
    item.status = "执行中…"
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
    base = item.title or f"SQL {index + 1}"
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
):
    """一块 SQL 面板：标题栏 + 说明 + 编辑器 + 执行 + 结果。"""
    item, _ = ft.use_state(item)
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
        item.status = "已清空"
        meta.update_compose(item.id, sql="")

    def on_sql_change(e):
        item.sql = e.control.value
        meta.update_compose(item.id, sql=item.sql)

    def on_writable_change(e):
        item.writable = bool(e.control.value)
        meta.update_compose(item.id, writable=item.writable)
        item.status = (
            "已开启写入模式" if item.writable else "已切换为只读模式"
        )

    def toggle_note(_e):
        item.show_note = not item.show_note

    def on_note_change(e):
        item.note = e.control.value
        meta.update_compose(item.id, note=item.note)

    def toggle_expand(_e):
        item.expanded = not item.expanded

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
        _go_page(10**9)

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
                "执行 SQL 后，结果将显示在这里",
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
                        "SQL 执行出错",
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
                f"语句执行成功，影响 {result.affected} 行",
                color=ft.Colors.GREEN,
                size=12,
            ),
        )
    else:
        start = item.page_idx * PAGE_SIZE
        page_rows = result.rows[start : start + PAGE_SIZE]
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
                        ft.Text(
                            _describe(result, item.page_idx),
                            color=ft.Colors.GREY,
                            size=11,
                        ),
                        ft.Container(expand=True),
                        ft.IconButton(
                            icon=ft.Icons.FIRST_PAGE,
                            disabled=item.page_idx == 0,
                            on_click=first_page,
                            tooltip="首页",
                            icon_size=16,
                        ),
                        ft.IconButton(
                            icon=ft.Icons.CHEVRON_LEFT,
                            disabled=item.page_idx == 0,
                            on_click=prev_page,
                            tooltip="上一页",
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
                            tooltip="输入页码跳转",
                        ),
                        ft.Text(f"/ {total_pages}", size=11),
                        ft.IconButton(
                            icon=ft.Icons.CHEVRON_RIGHT,
                            disabled=item.page_idx + 1 >= total_pages,
                            on_click=next_page,
                            tooltip="下一页",
                            icon_size=16,
                        ),
                        ft.IconButton(
                            icon=ft.Icons.LAST_PAGE,
                            disabled=item.page_idx + 1 >= total_pages,
                            on_click=last_page,
                            tooltip="末页",
                            icon_size=16,
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Container(
                    height=240,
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
                                on_change=lambda e: setattr(
                                    item, "selected", bool(e.control.value)
                                ),
                            ),
                            ft.IconButton(
                                icon=(
                                    ft.Icons.EXPAND_LESS
                                    if item.expanded
                                    else ft.Icons.EXPAND_MORE
                                ),
                                tooltip="展开/折叠",
                                icon_size=18,
                                on_click=toggle_expand,
                            ),
                            ft.Text(
                                _title_text(item, index),
                                size=15,
                                weight=ft.FontWeight.BOLD,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Container(expand=True),
                            ft.Text(
                                "允许写入",
                                size=11,
                                color=ft.Colors.GREY,
                            ),
                            ft.Switch(
                                value=item.writable,
                                on_change=on_writable_change,
                                tooltip="关闭时只能执行只读查询",
                            ),
                            ft.IconButton(
                                icon=ft.Icons.NOTES,
                                tooltip="说明",
                                icon_size=18,
                                on_click=toggle_note,
                            ),
                            ft.IconButton(
                                icon=ft.Icons.DELETE_OUTLINE,
                                tooltip="删除面板",
                                icon_size=18,
                                on_click=lambda _e: on_remove(item.id),
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Container(
                        visible=item.show_note,
                        content=ft.TextField(
                            value=item.note,
                            label="说明",
                            multiline=True,
                            min_lines=1,
                            max_lines=3,
                            dense=True,
                            on_change=on_note_change,
                        ),
                    ),
                    ft.Container(
                        visible=item.expanded,
                        content=ft.Column(
                            [
                                ft.Container(
                                    # height=200,
                                    content=ft.TextField(
                                        value=item.sql,
                                        label="SQL（支持跨库查询：库名.表名）",
                                        multiline=True,
                                        expand=True,
                                        text_size=13,
                                        text_style=ft.TextStyle(
                                            font_family="Consolas"
                                        ),
                                        border_radius=8,
                                        content_padding=10,
                                        on_change=on_sql_change,
                                    ),
                                ),
                                ft.Row(
                                    [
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
                                        ft.OutlinedButton(
                                            "清空",
                                            icon=ft.Icons.CLEAR_ALL,
                                            on_click=clear_sql,
                                        ),
                                        ft.FilledButton(
                                            "执行",
                                            icon=ft.Icons.PLAY_ARROW,
                                            on_click=run_sql,
                                            disabled=item.running,
                                        ),
                                    ],
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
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
