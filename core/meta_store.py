"""元数据持久化：数据源连接信息与 SQL 片段保存在本地 metadata.duckdb。"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Optional

import duckdb

#: 元数据文件位置（项目 data 目录下）。
METADATA_PATH = Path(__file__).resolve().parent.parent / "data" / "metadata.duckdb"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS data_sources (
    id         INTEGER PRIMARY KEY,
    type       VARCHAR NOT NULL,
    alias      VARCHAR NOT NULL UNIQUE,
    path       VARCHAR DEFAULT '',
    host       VARCHAR DEFAULT '',
    port       VARCHAR DEFAULT '',
    user       VARCHAR DEFAULT '',
    password   VARCHAR DEFAULT '',
    database   VARCHAR DEFAULT '',
    sheet      VARCHAR DEFAULT '',
    encoding   VARCHAR DEFAULT '',
    extra      VARCHAR DEFAULT '',
    created_at TIMESTAMP DEFAULT current_timestamp
);
CREATE TABLE IF NOT EXISTS sql_composes (
    id         INTEGER PRIMARY KEY,
    title      VARCHAR DEFAULT '',
    note       VARCHAR DEFAULT '',
    sql        VARCHAR DEFAULT '',
    writable   BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT current_timestamp,
    updated_at TIMESTAMP DEFAULT current_timestamp
);
"""


class MetaStore:
    """基于单个 DuckDB 文件的元数据仓库。"""

    def __init__(self, path: Optional[Path | str] = None) -> None:
        self._lock = threading.RLock()
        self._path = str(path or METADATA_PATH)
        self._con = duckdb.connect(self._path)
        with self._lock:
            self._con.execute(_SCHEMA)
            # 兼容旧元数据文件：补齐新增列
            for col, ddl in (
                ("dsn", "ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS "
                        "dsn VARCHAR DEFAULT ''"),
                ("table_name", "ALTER TABLE data_sources ADD COLUMN IF NOT EXISTS "
                               "table_name VARCHAR DEFAULT ''"),
            ):
                try:
                    self._con.execute(ddl)
                except Exception:  # noqa: BLE001 - 已存在则忽略
                    pass

    # ------------------------------------------------------------------
    # 数据源
    # ------------------------------------------------------------------

    def list_sources(self) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT id, type, alias, path, host, port, user, password, "
                "database, sheet, encoding, extra, dsn, table_name "
                "FROM data_sources "
                "ORDER BY id"
            ).fetchall()
        cols = [
            "id", "type", "alias", "path", "host", "port", "user",
            "password", "database", "sheet", "encoding", "extra",
            "dsn", "table_name",
        ]
        return [dict(zip(cols, row)) for row in rows]

    def _next_id(self, table: str) -> int:
        row = self._con.execute(
            f"SELECT COALESCE(MAX(id), 0) + 1 FROM {table}"
        ).fetchone()
        return int(row[0])

    def add_source(
        self,
        *,
        type: str,
        alias: str,
        path: str = "",
        host: str = "",
        port: str = "",
        user: str = "",
        password: str = "",
        database: str = "",
        sheet: str = "",
        encoding: str = "",
        extra: str = "",
        dsn: str = "",
        table_name: str = "",
    ) -> int:
        with self._lock:
            new_id = self._next_id("data_sources")
            self._con.execute(
                "INSERT INTO data_sources (id, type, alias, path, host, port, "
                "user, password, database, sheet, encoding, extra, dsn, "
                "table_name) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [new_id, type, alias, path, host, port, user, password,
                 database, sheet, encoding, extra, dsn, table_name],
            )
            return new_id

    def get_source_by_alias(self, alias: str) -> Optional[dict]:
        for row in self.list_sources():
            if row["alias"] == alias:
                return row
        return None

    def remove_source(self, alias: str) -> None:
        with self._lock:
            self._con.execute(
                "DELETE FROM data_sources WHERE alias = ?", [alias]
            )

    # ------------------------------------------------------------------
    # SQL 片段
    # ------------------------------------------------------------------

    def list_composes(self) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT id, title, note, sql, writable FROM sql_composes "
                "ORDER BY id"
            ).fetchall()
        return [
            {
                "id": r[0],
                "title": r[1],
                "note": r[2],
                "sql": r[3],
                "writable": bool(r[4]),
            }
            for r in rows
        ]

    def add_compose(
        self,
        *,
        title: str = "",
        note: str = "",
        sql: str = "",
        writable: bool = False,
    ) -> int:
        with self._lock:
            new_id = self._next_id("sql_composes")
            self._con.execute(
                "INSERT INTO sql_composes (id, title, note, sql, writable) "
                "VALUES (?, ?, ?, ?, ?)",
                [new_id, title, note, sql, bool(writable)],
            )
            return new_id

    def update_compose(
        self,
        compose_id: int,
        *,
        title: Optional[str] = None,
        note: Optional[str] = None,
        sql: Optional[str] = None,
        writable: Optional[bool] = None,
    ) -> None:
        sets, params = [], []
        if title is not None:
            sets.append("title = ?")
            params.append(title)
        if note is not None:
            sets.append("note = ?")
            params.append(note)
        if sql is not None:
            sets.append("sql = ?")
            params.append(sql)
        if writable is not None:
            sets.append("writable = ?")
            params.append(bool(writable))
        if not sets:
            return
        sets.append("updated_at = current_timestamp")
        params.append(compose_id)
        with self._lock:
            self._con.execute(
                f"UPDATE sql_composes SET {', '.join(sets)} WHERE id = ?",
                params,
            )

    def remove_compose(self, compose_id: int) -> None:
        with self._lock:
            self._con.execute(
                "DELETE FROM sql_composes WHERE id = ?", [compose_id]
            )

    def close(self) -> None:
        with self._lock:
            try:
                self._con.close()
            except Exception:  # noqa: BLE001
                pass


_META: Optional[MetaStore] = None


def get_meta_store() -> MetaStore:
    global _META
    if _META is None:
        _META = MetaStore()
    return _META
