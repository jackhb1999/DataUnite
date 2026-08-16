"""应用路径约定：随应用分发的演示数据（只读）与用户可写数据分离。

- ``data/``：随应用一起分发的演示数据库/文件，打包后位于应用目录内，
  只读附加，避免在安装目录产生写入（WAL 等）。
- 用户数据目录：``metadata.duckdb`` 等运行期数据写入系统用户数据目录，
  与程序文件分离，升级/卸载不影响用户数据。
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

#: 应用名，用于用户数据目录名。
APP_NAME = "DataUnite"


def app_root() -> Path:
    """应用根目录（源码运行时为项目根，打包后为解包后的应用目录）。"""
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """随应用分发的只读演示数据目录。"""
    return app_root() / "data"


def user_data_dir() -> Path:
    """用户可写数据目录（不存在则创建）。"""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(
            Path.home() / ".local" / "share"
        )
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def metadata_path() -> Path:
    """元数据数据库路径；首次运行时若存在旧位置（源码 data/）则迁移。"""
    target = user_data_dir() / "metadata.duckdb"
    legacy = data_dir() / "metadata.duckdb"
    if not target.exists() and legacy.exists():
        try:
            shutil.copy2(legacy, target)
        except OSError:
            # 只读目录等原因迁移失败时，直接使用全新的用户数据文件。
            pass
    return target
