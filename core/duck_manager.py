"""基于 DuckDB 的跨数据库 SQL 执行后端。

通过 DuckDB 的 ATTACH 语法把多个数据库（DuckDB / SQLite）挂载到同一个
内存连接上，然后用 ``库名.表名`` 的形式编写跨库 SQL。连接上维护一把锁，
保证后续如果迁移到后台线程执行也不会并发踩坏同一个连接。
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime
from decimal import Decimal
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Optional

import duckdb

#: 单次查询最多返回给界面展示的行数，超出部分只提示不渲染。
DISPLAY_LIMIT = 1000

#: DuckDB 内置的连接目录（不属于用户附加的数据库）。
_SYSTEM_DATABASES = ("system", "temp", "memory")

#: 支持的远程数据库类型。
REMOTE_TYPES = ("mysql", "postgres")

#: 远程数据库默认端口。
_DEFAULT_PORTS = {"mysql": "3306", "postgres": "5432"}

#: 各远程类型连接串中“数据库名”对应的键名。
_DBNAME_KEY = {"mysql": "database", "postgres": "dbname"}

#: 支持的数据文件类型。
FILE_KINDS = ("csv", "xlsx", "xls", "json")

#: CSV 可选编码（DuckDB CSV 读取器支持的常用编码名）。
CSV_ENCODINGS = ("auto", "utf-8", "gb18030", "big5", "utf-16")

#: xlsx（zip）、xls（OLE2）文件魔数。
_ZIP_MAGIC = b"PK\x03\x04"
_OLE2_MAGIC = b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1"


def _fmt(value: Any) -> str:
    """把 DuckDB 返回的 Python 值转成适合表格展示的字符串。"""
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, (datetime, date, dtime)):
        return value.isoformat(sep=" ")
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _quote_ident(name: str) -> str:
    """给数据库/表名加双引号，避免特殊字符破坏 SQL。"""
    return '"' + name.replace('"', '""') + '"'


def _escape_single(text: str) -> str:
    return text.replace("'", "''")


#: 供界面层使用的公开别名（内部实现见 :func:`_quote_ident`）。
quote_ident = _quote_ident


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    """按顶层分隔符切分字符串，忽略括号/引号内的分隔符。

    例如 ``"a INTEGER, b STRUCT(x INT, y INT)"`` 会被切成两段，
    而不是被 STRUCT 内部的逗号误切。
    """
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: Optional[str] = None
    for ch in text:
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == sep and depth == 0:
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _match_outer(text: str, open_ch: str = "(", close_ch: str = ")") -> Optional[str]:
    """返回第一对配对括号内的内容；没有配对括号时返回 None。"""
    start = text.find(open_ch)
    if start < 0:
        return None
    depth = 0
    quote: Optional[str] = None
    for i in range(start, len(text)):
        ch = text[i]
        if quote is not None:
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start + 1 : i]
    return None


def _split_name_type(field: str) -> tuple[str, str]:
    """把 ``"name TYPE"`` 拆成 (name, type)；没有名字时返回 ("", type)。

    以第一个「括号外」的空白为界，避免 ``DECIMAL(1, 2)`` 这类
    带空格的类型被误拆。
    """
    depth = 0
    quote: Optional[str] = None
    for i, ch in enumerate(field):
        if quote is not None:
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch.isspace() and depth == 0:
            return field[:i].strip().strip('"'), field[i:].strip()
    return "", field.strip()


def is_compound_type(type_str: str) -> bool:
    """判断类型是否为复合/嵌套类型（STRUCT/MAP/UNION/ARRAY/JSON 等）。"""
    t = (type_str or "").strip().upper()
    return (
        t.startswith(("STRUCT", "MAP", "UNION", "ROW", "ARRAY", "JSON"))
        or t.endswith("]")
    )


def _parse_node(field_type: str) -> dict:
    """递归解析单个类型，返回 {name, type, children} 节点。"""
    t = field_type.strip()
    u = t.upper()
    children: Optional[list[dict]] = None

    if u.startswith(("STRUCT", "ROW", "UNION")):
        inner = _match_outer(t)
        if inner is not None:
            fields: list[dict] = []
            for f in _split_top_level(inner):
                name, ftype = _split_name_type(f)
                fields.append({**_parse_node(ftype), "name": name})
            children = fields
    elif u.startswith("MAP"):
        inner = _match_outer(t)
        if inner is not None:
            kv = _split_top_level(inner)
            if len(kv) == 2:
                children = [
                    {**_parse_node(kv[0]), "name": "key"},
                    {**_parse_node(kv[1]), "name": "value"},
                ]
    elif u.startswith("ARRAY") or t.endswith("[]"):
        inner = t[:-2].strip() if t.endswith("[]") else _match_outer(t)
        if inner:
            children = [{**_parse_node(inner), "name": "element"}]

    return {"name": "", "type": t, "children": children}


@lru_cache(maxsize=512)
def parse_nested_type(type_str: str) -> Optional[tuple[dict, ...]]:
    """解析 DuckDB 复合类型字符串，返回顶层子字段节点元组。

    - ``STRUCT(a INT, b STRUCT(c VARCHAR))`` → 两个字段，b 内嵌子字段；
    - ``MAP(K, V)`` → key / value 两个伪字段；
    - ``ARRAY(T)`` / ``T[]`` → element 伪字段；
    - ``UNION(...)`` → 各分支字段。
    非复合类型或解析失败返回 None。结果为缓存对象，调用方不要修改。
    """
    if not is_compound_type(type_str):
        return None
    nodes = _parse_node(type_str.strip()).get("children") or []
    return tuple(nodes) or None


def flatten_json_structure(
    structure: Any, prefix: str = ""
) -> list[dict]:
    """把 ``json_structure()`` 返回的嵌套 dict 拍平成字段节点树。

    ``{"a": "VARCHAR", "b": {"c": "BIGINT"}}`` →
    ``[{name: a, type: VARCHAR}, {name: b, type: JSON, children: [...]}]``。
    """
    out: list[dict] = []
    if isinstance(structure, dict):
        for key, value in structure.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if isinstance(value, dict):
                out.append({
                    "name": path,
                    "type": "JSON",
                    "children": flatten_json_structure(value, path),
                })
            else:
                out.append({"name": path, "type": str(value), "children": None})
    return out


def _sniff_kind(path: str) -> str:
    """按文件头识别真实格式：xlsx / xls / html / text。"""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return "text"
    if head.startswith(_ZIP_MAGIC):
        return "xlsx"
    if head.startswith(_OLE2_MAGIC):
        return "xls"
    text = head.lstrip(b"\xef\xbb\xbf\xff\xfe\xfe\xff")
    stripped = text.lstrip()
    if stripped[:1] in (b"{", b"["):
        return "json"
    if stripped[:1] == b"<":
        return "html"
    return "text"


def infer_db_type(path: str) -> str:
    """根据文件头判断数据库类型：SQLite 有固定魔数，其余按 DuckDB 处理。"""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
        if head.startswith(b"SQLite format 3\x00"):
            return "sqlite"
    except OSError:
        pass
    return "duckdb"


class _TableExtractor(HTMLParser):
    """从 HTML 中提取表格，用于兜底解析“假的 .xls”（实为 HTML）。"""

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._table: Optional[list[list[str]]] = None
        self._row: Optional[list[str]] = None
        self._cell: Optional[list[str]] = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
            self._table.append(self._row)
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr":
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None


def _read_html_tables(path: str) -> list[list[list[str]]]:
    parser = _TableExtractor()
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        parser.feed(f.read())
    return parser.tables


def _openpyxl_safe_path(path: str | os.PathLike) -> tuple[Path, bool]:
    """openpyxl 按扩展名校验文件；非 .xlsx/.xlsm 扩展名时复制到临时文件。

    返回 (实际读取路径, 是否为临时文件)。调用方负责清理临时文件。
    """
    path_obj = Path(path)
    suffix = path_obj.suffix.lower()

    if suffix in (".xlsx", ".xlsm"):
        return path_obj.resolve(), False

    # 创建临时文件
    fd, tmp_path = tempfile.mkstemp(suffix=".xlsx")
    os.close(fd)
    try:
        shutil.copyfile(str(path_obj), tmp_path)
    except Exception:
        os.unlink(tmp_path)
        raise

    return Path(tmp_path), True


@dataclass
class QueryResult:
    """一次 SQL 执行的结果，字段均为可展示的普通值。"""

    columns: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    total_rows: int = 0
    affected: int = 0
    elapsed_ms: float = 0.0
    is_select: bool = False
    truncated: bool = False
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None


class CrossDbManager:
    """维护一个 DuckDB 内存连接，负责数据库附加、卸载与 SQL 执行。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._con = duckdb.connect()
        self._loaded_extensions: set[str] = set()
        self._file_views: dict[str, dict] = {}
        self._odbc_views: dict[str, dict] = {}
        #: 编辑器补全词表缓存，数据源变更时置空重建。
        self._words_cache: Optional[list[str]] = None

    def _ensure_extension(self, name: str) -> None:
        """按需加载 DuckDB 扩展；未内置时尝试联网安装一次。"""
        if name in self._loaded_extensions:
            return
        try:
            self._con.execute(f"LOAD {name}")
        except Exception:
            self._con.execute(f"INSTALL {name}")
            self._con.execute(f"LOAD {name}")
        self._loaded_extensions.add(name)

    def _alias_taken(self, alias: str) -> bool:
        return any(
            d["name"] == alias for d in self.list_databases_unlocked()
        ) or alias in self._file_views

    # ------------------------------------------------------------------
    # 数据库管理
    # ------------------------------------------------------------------

    def attach(
        self,
        path: str,
        alias: Optional[str] = None,
        db_type: Optional[str] = None,
        *,
        read_only: bool = False,
    ) -> str:
        """附加一个数据库文件到连接，返回实际使用的别名。

        db_type 可为 "duckdb" / "sqlite" / "auto"（按文件头识别）。
        read_only=True 时以只读方式附加（用于随应用分发的演示数据，
        避免在只读安装目录产生 WAL 文件）。
        """
        raw = os.path.expanduser(path.strip())
        path = os.path.abspath(raw)
        if not os.path.exists(path):
            raise FileNotFoundError(f"数据库文件不存在: {path}")
        if not alias or not alias.strip():
            alias = Path(path).stem
        alias = alias.strip()

        resolved_type = (
            infer_db_type(path)
            if db_type in (None, "", "auto")
            else db_type.lower()
        )

        with self._lock:
            if self._alias_taken(alias):
                raise ValueError(f"别名已存在: {alias}")
            if resolved_type == "sqlite":
                self._ensure_extension("sqlite")
            sql = f"ATTACH '{_escape_single(path)}' AS {_quote_ident(alias)}"
            options = []
            if resolved_type:
                options.append(f"TYPE {resolved_type}")
            if read_only:
                options.append("READ_ONLY")
            if options:
                sql += f" ({', '.join(options)})"
            self._con.execute(sql)
            self._words_cache = None
        return alias

    def attach_remote(
        self,
        db_type: str,
        alias: str,
        *,
        host: str,
        port: Optional[str] = None,
        user: str,
        password: str = "",
        database: str,
        extra: str = "",
    ) -> str:
        """附加一个远程 MySQL / PostgreSQL 数据库。

        连接串为 ``key=value`` 空格分隔格式（DuckDB 扩展的 DSN 限制），
        因此任何字段值都不得包含空格。
        """
        db_type = (db_type or "").strip().lower()
        if db_type not in REMOTE_TYPES:
            raise ValueError(f"不支持的远程数据库类型: {db_type}")
        host = (host or "").strip()
        user = (user or "").strip()
        database = (database or "").strip()
        if not host or not user or not database:
            raise ValueError("主机、用户名、数据库名均为必填")
        if not alias or not alias.strip():
            raise ValueError("远程数据库需要指定别名")
        alias = alias.strip()
        port = str(port or _DEFAULT_PORTS[db_type]).strip()

        fields = {
            "主机": host,
            "端口": port,
            "用户名": user,
            "密码": password,
            "数据库": database,
        }
        for label, value in fields.items():
            if any(ch.isspace() for ch in value):
                raise ValueError(
                    f"{label}不能包含空格（DuckDB 连接串为 key=value 格式，不支持转义）"
                )

        parts = [
            f"host={host}",
            f"port={port}",
            f"user={user}",
            f"password={password}",
            f"{_DBNAME_KEY[db_type]}={database}",
        ]
        extra = (extra or "").strip()
        if extra:
            parts.append(extra)
        conn_str = " ".join(parts)

        with self._lock:
            if self._alias_taken(alias):
                raise ValueError(f"别名已存在: {alias}")
            self._ensure_extension(db_type)
            sql = (
                f"ATTACH '{_escape_single(conn_str)}' "
                f"AS {_quote_ident(alias)} (TYPE {db_type})"
            )
            self._con.execute(sql)
            self._words_cache = None
        return alias

    def attach_odbc(
        self,
        alias: str,
        *,
        conn_str: str,
        query: str,
        extra: str = "",
    ) -> str:
        """通过 ODBC 连接远程数据源，并把指定远程表/查询注册为视图。

        依赖 DuckDB 官方 odbc_scanner 扩展（odbc_connect/odbc_query）。
        query 是远程表名（如 [Sheet1$] / dbo.users）或一段远程 SQL。
        """
        alias = (alias or "").strip()
        conn_str = (conn_str or "").strip()
        query = (query or "").strip()
        if not alias:
            raise ValueError("ODBC 数据源需要指定别名")
        if not conn_str:
            raise ValueError("请填写 ODBC 连接串")
        if not query:
            raise ValueError("请填写远程表名或查询语句")
        remote_sql = query
        if not query.lower().startswith(
            ("select", "with", "values", "table", "exec", "call")
        ):
            remote_sql = f"SELECT * FROM {query}"
        if extra and extra.strip():
            conn_str = conn_str + (";" if not conn_str.endswith(";") else "") + extra.strip()

        var_name = "__odbc_" + "".join(
            c if c.isalnum() or c == "_" else "_" for c in alias
        )
        with self._lock:
            if self._alias_taken(alias):
                raise ValueError(f"别名已存在: {alias}")
            self._ensure_extension("odbc")
            self._con.execute(
                f"SET VARIABLE {var_name} = odbc_connect(?)", [conn_str]
            )
            try:
                self._con.execute(
                    f"CREATE OR REPLACE VIEW \"memory\".{_quote_ident(alias)} "
                    "AS SELECT * FROM odbc_query("
                    f"getvariable('{var_name}'), "
                    f"'{_escape_single(remote_sql)}')"
                )
            except Exception:
                self._con.execute(
                    f"SELECT odbc_close(getvariable('{var_name}'))"
                )
                raise
            self._odbc_views[alias] = {
                "conn": conn_str,
                "query": query,
                "remote_sql": remote_sql,
                "var": var_name,
            }
            self._words_cache = None
        return alias

    #: 各类后端通用的"列出表"元数据 SQL，按顺序降级尝试。
    _ODBC_TABLE_QUERIES = (
        # SQL Server / MySQL / PostgreSQL / Snowflake 等均支持
        # INFORMATION_SCHEMA.TABLES。
        "SELECT table_schema, table_name FROM "
        "information_schema.tables WHERE table_type IN "
        "('BASE TABLE', 'VIEW', 'TABLE')",
        # Oracle：无 INFORMATION_SCHEMA，用数据字典视图。
        "SELECT owner AS table_schema, table_name FROM all_tables",
        # SQLite / Access 等轻量后端兜底。
        "SELECT '' AS table_schema, name AS table_name FROM "
        "sqlite_master WHERE type = 'table'",
    )

    #: 列表展示时跳过的系统 schema（大小写不敏感）。
    _ODBC_SYSTEM_SCHEMAS = frozenset(
        {
            "information_schema",
            "performance_schema",
            "sys",
            "pg_catalog",
            "pg_toast",
            "mysql",
        }
    )

    def odbc_list_tables(
        self, conn_str: str, extra: str = ""
    ) -> list[dict]:
        """连接 ODBC 数据源，尽量列出可导入的远程表。

        DuckDB odbc 扩展没有 odbc_tables()/odbc_columns() 元数据函数，
        这里通过 ``odbc_query`` 执行各后端通用的元数据 SQL 降级尝试。
        返回 ``[{"schema": ..., "name": ..., "qualified": ...}]``，
        qualified 为可直接用于 ``SELECT * FROM ...`` 的限定名。
        驱动不支持任何已知元数据 SQL 时抛出异常（提示手动填写表名）。
        """
        conn_str = (conn_str or "").strip()
        if not conn_str:
            raise ValueError("请先填写 DSN 或连接串")
        extra = (extra or "").strip()
        if extra:
            conn_str = conn_str + (
                ";" if not conn_str.endswith(";") else ""
            ) + extra
        self._ensure_extension("odbc")
        var = "__odbc_probe_tables"
        results: list[dict] = []
        last_error: Optional[Exception] = None
        with self._lock:
            try:
                self._con.execute(
                    f"SET VARIABLE {var} = odbc_connect(?)", [conn_str]
                )
            except Exception as exc:  # noqa: BLE001 - 连接失败统一包装
                raise ValueError(
                    "ODBC 连接失败，请检查 DSN/连接串与驱动配置"
                    f"（{type(exc).__name__}: {exc}）"
                ) from exc
            try:
                for meta_sql in self._ODBC_TABLE_QUERIES:
                    try:
                        rows = self._con.execute(
                            "SELECT table_schema, table_name FROM "
                            f"odbc_query(getvariable('{var}'), "
                            f"'{_escape_single(meta_sql)}')"
                        ).fetchall()
                    except Exception as exc:  # noqa: BLE001 - 换下一种写法
                        last_error = exc
                        continue
                    for schema, name in rows:
                        schema = (schema or "").strip()
                        name = (name or "").strip()
                        if not name:
                            continue
                        if schema.lower() in self._ODBC_SYSTEM_SCHEMAS:
                            continue
                        qualified = (
                            f"{schema}.{name}" if schema else name
                        )
                        results.append(
                            {
                                "schema": schema,
                                "name": name,
                                "qualified": qualified,
                            }
                        )
                    if results:
                        break
            finally:
                try:
                    self._con.execute(
                        f"SELECT odbc_close(getvariable('{var}'))"
                    )
                except Exception:  # noqa: BLE001 - 探测连接关闭失败忽略
                    pass
        if not results and last_error is not None:
            raise ValueError(
                "无法通过该 ODBC 驱动列出远程表，请手动填写表名或查询语句"
                f"（{type(last_error).__name__}: {last_error}）"
            )
        # 去重并排序，便于界面勾选。
        seen: set[str] = set()
        unique: list[dict] = []
        for item in sorted(results, key=lambda r: r["qualified"].lower()):
            if item["qualified"] not in seen:
                seen.add(item["qualified"])
                unique.append(item)
        return unique

    # ------------------------------------------------------------------
    # 数据文件（CSV / Excel）
    # ------------------------------------------------------------------

    def attach_file(
        self,
        path: str,
        alias: Optional[str] = None,
        kind: str = "auto",
        sheet: Optional[str] = None,
        encoding: Optional[str] = None,
    ) -> str:
        """把 CSV / xlsx / xls 文件注册为可查询的视图。

        kind 接受 "auto" / "csv" / "xlsx" / "xls" / "excel"（excel 表示
        按文件内容自动区分 xlsx 与 xls）。真实格式按文件头识别，因此
        扩展名与实际格式不一致（如把 xlsx 改名成 .xls）也能正确处理。
        """
        path = os.path.abspath(os.path.expanduser(path.strip()))
        if not os.path.exists(path):
            raise FileNotFoundError(f"文件不存在: {path}")
        kind = self._resolve_kind(path, kind)
        if not alias or not alias.strip():
            alias = Path(path).stem
        alias = alias.strip()

        with self._lock:
            if self._alias_taken(alias):
                raise ValueError(f"别名已存在: {alias}")
            info = {
                "path": path,
                "kind": kind,
                "sheet": sheet or "",
                "encoding": "",
                "registered": False,
            }
            if kind == "csv":
                info["encoding"] = encoding or ""
                self._create_csv_view(alias, path, info["encoding"])
            elif kind == "json":
                self._create_json_view(alias, path)
            elif kind == "xlsx":
                info["registered"] = self._attach_xlsx(alias, path, sheet)
            elif kind == "xls":
                self._register_xls(alias, path, sheet)
                info["registered"] = True
            else:  # html
                self._register_html(alias, path)
                info["registered"] = True
            self._file_views[alias] = info
            self._words_cache = None
        return alias

    def _resolve_kind(self, path: str, kind: str) -> str:
        """结合用户选择与文件头识别，返回实际处理类型。"""
        sniff = _sniff_kind(path)
        kind = (kind or "auto").lower()
        if kind == "csv":
            if sniff == "text":
                return "csv"
            raise ValueError(f"文件不是 CSV 文本（识别为 {sniff}）")
        if kind == "excel":
            if sniff in ("xlsx", "xls"):
                return sniff
            if sniff == "html":
                return "html"
            if sniff == "text":
                return "csv"  # 常见的“假 .xls”，实为文本/CSV
            raise ValueError(f"无法识别 Excel 文件（识别为 {sniff}）")
        if kind in ("xlsx", "xls"):
            if sniff == kind:
                return kind
            raise ValueError(f"文件识别为 {sniff}，与所选类型 {kind} 不一致")
        if kind == "json":
            if sniff in ("json", "text"):
                return "json"
            raise ValueError(f"文件识别为 {sniff}，与所选类型 json 不一致")
        # auto
        if sniff in ("xlsx", "xls"):
            return sniff
        if sniff == "json":
            return "json"
        if sniff == "html":
            return "html"
        if sniff == "text":
            return "csv"
        raise ValueError(f"无法识别文件类型（识别为 {sniff}）")

    def _create_csv_view(self, alias: str, path: str, encoding: str) -> None:
        read = f"read_csv_auto('{_escape_single(path)}'"
        if encoding:
            read += f", encoding='{_escape_single(encoding)}'"
        read += ")"
        self._con.execute(
            f"CREATE OR REPLACE VIEW \"memory\".{_quote_ident(alias)} "
            f"AS SELECT * FROM {read}"
        )

    def _create_json_view(self, alias: str, path: str) -> None:
        """把 JSON/JSONL 文件注册为视图（DuckDB read_json_auto）。"""
        self._con.execute(
            f"CREATE OR REPLACE VIEW \"memory\".{_quote_ident(alias)} "
            "AS SELECT * FROM "
            f"read_json_auto('{_escape_single(path)}')"
        )

    def _create_xlsx_view(
        self, alias: str, path: str, sheet: Optional[str]
    ) -> None:
        read = f"read_xlsx('{_escape_single(path)}'"
        if sheet and sheet.strip():
            read += f", sheet='{_escape_single(sheet.strip())}'"
        read += ")"
        self._con.execute(
            f"CREATE OR REPLACE VIEW \"memory\".{_quote_ident(alias)} "
            f"AS SELECT * FROM {read}"
        )

    def _attach_xlsx(
        self, alias: str, path: str, sheet: Optional[str]
    ) -> bool:
        """xlsx 优先用 DuckDB excel 扩展，失败则回退 polars 读取。

        返回 True 表示注册为临时替换扫描（卸载时用 unregister），
        False 表示创建了真实视图（卸载时用 DROP VIEW）。
        """
        sheet = (sheet or "").strip() or None
        if sheet is None:
            sheet = self._first_nonempty_sheet(path)
        try:
            self._ensure_extension("excel")
            self._create_xlsx_view(alias, path, sheet)
        except Exception:
            self._con.register(alias, self._read_excel_polars(path, sheet))
            return True
        return False

    def _first_nonempty_sheet(self, path: str) -> Optional[str]:
        """返回第一个有数据的 Sheet 名；全部为空时返回 None。"""
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("读取 xlsx 需要 openpyxl，请先安装") from exc
        safe_path, is_temp = _openpyxl_safe_path(path)
        wb = load_workbook(safe_path, read_only=True, data_only=True)
        try:
            for ws in wb.worksheets:
                for row in ws.iter_rows(min_row=1, max_row=2):
                    if any(cell.value is not None for cell in row):
                        return ws.title
        finally:
            wb.close()
            if is_temp:
                os.unlink(safe_path)
        return None

    def _read_excel_polars(self, path: str, sheet: Optional[str]) -> Any:
        """用 polars + openpyxl 读取 xlsx 并返回 DataFrame。"""
        try:
            import polars as pl
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("读取 xlsx 需要 polars，请先安装") from exc
        safe_path, is_temp = _openpyxl_safe_path(path)
        try:
            df = pl.read_excel(
                safe_path,
                sheet_name=sheet if sheet else 0,
                engine="openpyxl",
            )
        finally:
            if is_temp:
                os.unlink(safe_path)
        if df.is_empty() or df.width == 0:
            raise ValueError("Excel 文件中没有可读取的数据")
        return df

    def _register_html(self, alias: str, path: str) -> None:
        """把 HTML 表格（常见于“假 .xls”）解析后注册为视图。"""
        try:
            import polars as pl
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("解析 HTML 表格需要 polars，请先安装") from exc
        tables = _read_html_tables(path)
        table = next(
            (t for t in tables if len(t) > 1),
            None,
        )
        if table is None:
            raise ValueError("HTML 文件中没有找到可用的表格数据")
        header = table[0]
        seen: dict[str, int] = {}
        clean_header = []
        for i, h in enumerate(header):
            name = str(h).strip() or f"col_{i + 1}"
            if name in seen:
                seen[name] += 1
                name = f"{name}_{seen[name]}"
            else:
                seen[name] = 1
            clean_header.append(name)
        df = pl.DataFrame(
            table[1:],
            schema=clean_header,
            orient="row",
            schema_overrides={name: pl.Utf8 for name in clean_header},
        )
        self._con.register(alias, df)

    def _register_xls(
        self, alias: str, path: str, sheet: Optional[str]
    ) -> None:
        try:
            import xlrd
            import polars as pl
        except ImportError as exc:  # pragma: no cover - 依赖缺失提示
            raise RuntimeError(
                "读取 .xls 需要 xlrd 与 polars，请先安装（uv pip install xlrd）"
            ) from exc

        book = xlrd.open_workbook(path)
        if sheet and sheet.strip():
            try:
                sh = book.sheet_by_name(sheet.strip())
            except xlrd.biffh.XLRDError as exc:
                raise ValueError(f"找不到工作表: {sheet}") from exc
        else:
            sh = next(
                (book.sheet_by_index(i) for i in range(book.nsheets)
                 if book.sheet_by_index(i).nrows > 0),
                book.sheet_by_index(0),
            )
        if sh.nrows == 0:
            raise ValueError("Excel 文件为空")

        rows = []
        for r in range(sh.nrows):
            row = []
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    row.append(xlrd.xldate_as_datetime(cell.value, book.datemode))
                elif cell.ctype == xlrd.XL_CELL_EMPTY or cell.value == "":
                    row.append(None)
                else:
                    row.append(cell.value)
            rows.append(row)

        header = rows[0]
        seen: dict[str, int] = {}
        clean_header = []
        for i, h in enumerate(header):
            name = str(h).strip() or f"col_{i + 1}"
            if name in seen:
                seen[name] += 1
                name = f"{name}_{seen[name]}"
            else:
                seen[name] = 1
            clean_header.append(name)
        try:
            df = pl.DataFrame(
                rows[1:],
                schema=clean_header,
                orient="row",
            )
        except Exception:  # noqa: BLE001 - 混合类型列退化为文本
            df = pl.DataFrame(
                rows[1:],
                schema=clean_header,
                orient="row",
                schema_overrides={name: pl.Utf8 for name in clean_header},
            )
        if df.is_empty() or df.width == 0:
            raise ValueError("Excel 文件中没有可读取的数据")
        self._con.register(alias, df)

    def list_files(self) -> list[dict]:
        with self._lock:
            files = [
                {"alias": alias, **info}
                for alias, info in sorted(self._file_views.items())
            ]
            odbc = [
                {
                    "alias": alias,
                    "kind": "odbc",
                    "path": info["conn"],
                    "query": info["query"],
                    "registered": False,
                    "sheet": "",
                    "encoding": "",
                }
                for alias, info in sorted(self._odbc_views.items())
            ]
            return files + odbc

    def detach_file(self, alias: str) -> None:
        with self._lock:
            info = self._file_views.get(alias)
            is_odbc = False
            if info is None and alias in self._odbc_views:
                info = self._odbc_views[alias]
                is_odbc = True
            if info is None:
                raise ValueError(f"未注册的数据文件: {alias}")
            if info.get("registered"):
                try:
                    self._con.unregister(alias)
                except Exception:  # noqa: BLE001 - 继续清理注册表
                    pass
            elif is_odbc:
                self._con.execute(
                    f'DROP VIEW IF EXISTS "memory".{_quote_ident(alias)}'
                )
                try:
                    self._con.execute(
                        "SELECT odbc_close("
                        f"getvariable('{info['var']}'))"
                    )
                except Exception:  # noqa: BLE001
                    pass
            else:
                self._con.execute(
                    f'DROP VIEW IF EXISTS "memory".{_quote_ident(alias)}'
                )
            self._file_views.pop(alias, None)
            self._odbc_views.pop(alias, None)
            self._words_cache = None

    def detach(self, alias: str) -> None:
        """卸载一个已附加的数据库。"""
        with self._lock:
            self._con.execute(f"DETACH {_quote_ident(alias)}")
            self._words_cache = None

    def list_databases(self) -> list[dict]:
        with self._lock:
            return self.list_databases_unlocked()

    def list_databases_unlocked(self) -> list[dict]:
        rows = self._con.execute(
            "SELECT database_name, path, type FROM duckdb_databases() "
            "WHERE database_name NOT IN ('system', 'temp', 'memory') "
            "ORDER BY database_name"
        ).fetchall()
        return [{"name": r[0], "path": r[1], "type": r[2]} for r in rows]

    def list_tables(self, database: str) -> list[dict]:
        """列出指定库下的表（含 schema 信息）。"""
        with self._lock:
            rows = self._con.execute(
                "SELECT schema_name, table_name "
                "FROM duckdb_tables() WHERE database_name = ? AND internal = false "
                "ORDER BY schema_name, table_name",
                [database],
            ).fetchall()
        return [{"schema": r[0], "name": r[1]} for r in rows]

    def list_views(self, database: str) -> list[dict]:
        """列出指定库下的视图（含 schema 信息）。"""
        with self._lock:
            rows = self._con.execute(
                "SELECT schema_name, view_name "
                "FROM duckdb_views() WHERE database_name = ? AND internal = false "
                "ORDER BY schema_name, view_name",
                [database],
            ).fetchall()
        return [{"schema": r[0], "name": r[1]} for r in rows]

    def list_columns(
        self, database: str, schema: str, table: str
    ) -> list[dict]:
        """列出指定表的列信息（名称/类型/可空/默认值）。"""
        with self._lock:
            try:
                rows = self._con.execute(
                    "SELECT column_name, data_type, is_nullable, column_default "
                    "FROM duckdb_columns() "
                    "WHERE database_name = ? AND schema_name = ? "
                    "AND table_name = ? ORDER BY column_index",
                    [database, schema, table],
                ).fetchall()
            except Exception:  # noqa: BLE001 - 兜底 DESCRIBE
                rows = []
            if not rows:
                ref = (
                    f"{_quote_ident(database)}.{_quote_ident(schema)}."
                    f"{_quote_ident(table)}"
                )
                rows = [
                    (r[0], r[1], "?", "")
                    for r in self._con.execute(
                        f"DESCRIBE SELECT * FROM {ref}"
                    ).fetchall()
                ]
        return [
            {
                "name": r[0],
                "type": r[1],
                "nullable": r[2],
                "default": r[3],
            }
            for r in rows
        ]

    def list_view_columns(self, alias: str) -> list[dict]:
        """列出文件视图（CSV/Excel 注册对象）的列信息。"""
        with self._lock:
            rows = self._con.execute(
                f"DESCRIBE {_quote_ident(alias)}"
            ).fetchall()
        return [{"name": r[0], "type": r[1]} for r in rows]

    def json_column_structure(
        self, ref_sql: str, col_name: str
    ) -> Optional[list[dict]]:
        """采样 JSON 列的第一条非空值，返回其结构化的字段树。

        使用 DuckDB 的 ``json_structure()`` 函数；表为空或全部为 NULL、
        函数不可用时返回 None。
        """
        col = _quote_ident(col_name)
        with self._lock:
            try:
                row = self._con.execute(
                    f"SELECT json_structure({col}) FROM {ref_sql} "
                    f"WHERE {col} IS NOT NULL LIMIT 1"
                ).fetchone()
            except Exception:  # noqa: BLE001 - 采样失败按无子字段处理
                return None
        if not row or not row[0]:
            return None
        try:
            return flatten_json_structure(json.loads(row[0]))
        except (ValueError, TypeError):
            return None

    def column_subfields(
        self, ref_sql: str, col_name: str, col_type: str
    ) -> list[dict]:
        """返回复合类型列的子字段节点列表（可能多层嵌套）。

        - JSON 列：采样第一条数据用 ``json_structure()`` 推断结构；
        - STRUCT/MAP/UNION/ARRAY：纯 Python 解析类型字符串，无查询开销。
        非复合类型或解析失败返回空列表。
        """
        if (col_type or "").strip().upper().startswith("JSON"):
            nodes = self.json_column_structure(ref_sql, col_name)
            if nodes is not None:
                return nodes
        parsed = parse_nested_type(col_type) or ()
        return [dict(node) for node in parsed]

    def database_path(self, name: str) -> str:
        for db in self.list_databases():
            if db["name"] == name:
                return db["path"] or ""
        return ""

    def autocomplete_words(self) -> list[str]:
        """返回用于 SQL 编辑器自动补全的标识符词表。

        词表来自当前已附加/注册的数据源：库名、表名（含 库.表 与
        库.schema.表）、列名、文件视图别名。数据源变更时缓存自动失效。
        """
        with self._lock:
            if self._words_cache is not None:
                return list(self._words_cache)
            words: set[str] = set()
            for db in self.list_databases_unlocked():
                db_name = db["name"]
                words.add(db_name)
                for t in self.list_tables(db_name):
                    words.add(t["name"])
                    words.add(f'{db_name}.{t["name"]}')
                    words.add(f'{db_name}.{t["schema"]}.{t["name"]}')
                    for c in self.list_columns(db_name, t["schema"], t["name"]):
                        words.add(c["name"])
                for v in self.list_views(db_name):
                    words.add(v["name"])
                    words.add(f'{db_name}.{v["name"]}')
                    words.add(f'{db_name}.{v["schema"]}.{v["name"]}')
                    for c in self.list_columns(db_name, v["schema"], v["name"]):
                        words.add(c["name"])
            for f in self.list_files():
                alias = f["alias"]
                words.add(alias)
                words.add(f"memory.{alias}")
                for c in self.list_view_columns(alias):
                    words.add(c["name"])
            self._words_cache = sorted(words)
            return list(self._words_cache)

    # ------------------------------------------------------------------
    # SQL 执行
    # ------------------------------------------------------------------

    def execute(self, sql: str, display_limit: int = DISPLAY_LIMIT) -> QueryResult:
        """执行一段 SQL，返回结构化结果或错误信息。"""
        start = time.perf_counter()
        with self._lock:
            try:
                cursor = self._con.execute(sql)
            except Exception as exc:  # noqa: BLE001 - 错误要回传给界面
                elapsed_ms = (time.perf_counter() - start) * 1000
                return QueryResult(
                    elapsed_ms=elapsed_ms,
                    error=f"{type(exc).__name__}: {exc}",
                )
            elapsed_ms = (time.perf_counter() - start) * 1000

            if cursor.description:
                rows = cursor.fetchall()
                total = len(rows)
                truncated = total > display_limit
                shown = rows[:display_limit]
                return QueryResult(
                    columns=[col[0] for col in cursor.description],
                    rows=[[_fmt(v) for v in row] for row in shown],
                    total_rows=total,
                    affected=len(rows) if not truncated else -1,
                    elapsed_ms=elapsed_ms,
                    is_select=True,
                    truncated=truncated,
                )
            affected = cursor.rowcount if cursor.rowcount is not None else 0
            return QueryResult(
                affected=affected if affected > 0 else 0,
                elapsed_ms=elapsed_ms,
            )

    def close(self) -> None:
        with self._lock:
            try:
                self._con.close()
            except Exception:  # noqa: BLE001 - 关闭失败无需上报
                pass


_MANAGER: Optional[CrossDbManager] = None


def get_manager() -> CrossDbManager:
    """返回进程级单例管理器（桌面应用只有一个连接）。"""
    global _MANAGER
    if _MANAGER is None:
        _MANAGER = CrossDbManager()
    return _MANAGER
