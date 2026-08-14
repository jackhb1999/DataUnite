"""生成演示用的两个 DuckDB 数据库，用于演示跨库 SQL 查询。

用法：uv run python scripts/seed_demo.py
"""

from __future__ import annotations

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


def seed_sales(path: Path) -> None:
    con = duckdb.connect(str(path))
    con.execute("DROP TABLE IF EXISTS orders")
    con.execute(
        """
        CREATE TABLE orders (
            id          INTEGER PRIMARY KEY,
            customer_id INTEGER,
            product     VARCHAR,
            amount      DECIMAL(10, 2),
            ordered_at  TIMESTAMP
        )
        """
    )
    con.execute(
        """
        INSERT INTO orders VALUES
            (1, 101, '键盘', 129.00, '2026-01-03 10:12:00'),
            (2, 102, '鼠标', 89.00,  '2026-01-05 14:30:00'),
            (3, 103, '显示器', 1299.00, '2026-01-08 09:05:00'),
            (4, 101, 'USB 扩展坞', 199.00, '2026-01-12 20:41:00'),
            (5, 104, '机械键盘', 399.00, '2026-01-15 11:22:00'),
            (6, 105, '降噪耳机', 899.00, '2026-02-02 16:08:00'),
            (7, 102, '显示器', 1299.00, '2026-02-06 10:00:00'),
            (8, 106, '摄像头', 259.00, '2026-02-11 13:45:00'),
            (9, 107, '移动硬盘 2TB', 469.00, '2026-02-18 15:20:00'),
            (10, 103, '鼠标垫', 39.90, '2026-03-01 08:55:00'),
            (11, 108, '游戏手柄', 329.00, '2026-03-06 19:33:00'),
            (12, 109, '蓝牙音箱', 599.00, '2026-03-14 12:10:00'),
            (13, 110, '充电器 65W', 119.00, '2026-03-21 09:48:00'),
            (14, 101, '数据线', 29.90, '2026-04-02 17:25:00'),
            (15, 104, '显示器支架', 189.00, '2026-04-09 10:15:00'),
            (16, 106, '无线充电板', 159.00, '2026-04-15 22:05:00'),
            (17, 105, '键盘', 129.00, '2026-05-01 11:40:00'),
            (18, 107, '路由器', 349.00, '2026-05-09 14:12:00'),
            (19, 108, '鼠标', 89.00, '2026-05-18 16:50:00'),
            (20, 110, '显示器', 1299.00, '2026-05-27 10:30:00'),
            (21, 102, '摄像头', 259.00, '2026-06-03 13:08:00'),
            (22, 109, '耳机', 299.00, '2026-06-12 18:44:00'),
            (23, 103, '固态硬盘 1TB', 599.00, '2026-06-20 09:26:00'),
            (24, 104, '扩展坞', 199.00, '2026-07-01 15:35:00'),
            (25, 101, '显示器', 1299.00, '2026-07-08 20:18:00'),
            (26, 105, '机械键盘', 399.00, '2026-07-16 10:52:00'),
            (27, 106, '蓝牙耳机', 459.00, '2026-07-24 14:06:00'),
            (28, 107, '摄像头', 259.00, '2026-08-02 11:15:00'),
            (29, 108, '显示器', 1299.00, '2026-08-09 16:40:00'),
            (30, 109, '键盘', 129.00, '2026-08-11 09:12:00')
        """
    )
    con.close()
    print(f"已生成: {path}")


def seed_customers(path: Path) -> None:
    con = duckdb.connect(str(path))
    con.execute("DROP TABLE IF EXISTS customers")
    con.execute(
        """
        CREATE TABLE customers (
            id    INTEGER PRIMARY KEY,
            name  VARCHAR,
            city  VARCHAR
        )
        """
    )
    con.execute(
        """
        INSERT INTO customers VALUES
            (101, '张伟',   '上海'),
            (102, '王芳',   '北京'),
            (103, '李娜',   '杭州'),
            (104, '刘洋',   '深圳'),
            (105, '陈静',   '广州'),
            (106, '杨帆',   '成都'),
            (107, '赵敏',   '武汉'),
            (108, '黄磊',   '南京'),
            (109, '周涛',   '西安'),
            (110, '吴倩',   '苏州')
        """
    )
    con.execute("DROP TABLE IF EXISTS regions")
    con.execute(
        """
        CREATE TABLE regions (
            city     VARCHAR PRIMARY KEY,
            province VARCHAR,
            tier     INTEGER
        )
        """
    )
    con.execute(
        """
        INSERT INTO regions VALUES
            ('上海', '上海市', 1),
            ('北京', '北京市', 1),
            ('杭州', '浙江省', 1),
            ('深圳', '广东省', 1),
            ('广州', '广东省', 1),
            ('成都', '四川省', 1),
            ('武汉', '湖北省', 2),
            ('南京', '江苏省', 2),
            ('西安', '陕西省', 2),
            ('苏州', '江苏省', 2)
        """
    )
    con.close()
    print(f"已生成: {path}")


def seed_demo_csv(path: Path) -> None:
    """生成一个 UTF-8 编码的 CSV 演示文件。"""
    content = (
        "产品,销量,收入\n"
        "机械键盘,120,47880\n"
        "显示器,45,58455\n"
        "降噪耳机,80,71920\n"
        "蓝牙音箱,66,39534\n"
        "游戏手柄,95,31255\n"
    )
    path.write_text(content, encoding="utf-8")
    print(f"已生成: {path}")


def seed_demo_xlsx(path: Path) -> None:
    """生成 xlsx 演示文件（需要 openpyxl，未安装则跳过）。"""
    try:
        import openpyxl
    except ImportError:
        print(f"跳过 {path}（未安装 openpyxl）")
        return
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "区域销售"
    ws.append(["城市", "销售额"])
    ws.append(["上海", 128000])
    ws.append(["北京", 96500])
    ws.append(["深圳", 74200])
    wb.save(str(path))
    print(f"已生成: {path}")


def seed_demo_xls(path: Path) -> None:
    """生成 .xls 老格式演示文件（需要 xlwt，未安装则跳过）。"""
    try:
        import xlwt
    except ImportError:
        print(f"跳过 {path}（未安装 xlwt）")
        return
    wb = xlwt.Workbook()
    ws = wb.add_sheet("客户")
    for r, row in enumerate([["客户", "城市"], ["张伟", "上海"], ["王芳", "北京"]]):
        for c, v in enumerate(row):
            ws.write(r, c, v)
    wb.save(str(path))
    print(f"已生成: {path}")


def main() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    seed_sales(DATA_DIR / "sales.duckdb")
    seed_customers(DATA_DIR / "customers.duckdb")
    seed_demo_csv(DATA_DIR / "demo_sales.csv")
    seed_demo_xlsx(DATA_DIR / "demo_regions.xlsx")
    seed_demo_xls(DATA_DIR / "demo_legacy.xls")


if __name__ == "__main__":
    main()
