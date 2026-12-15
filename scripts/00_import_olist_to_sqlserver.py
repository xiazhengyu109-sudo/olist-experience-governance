r"""
Olist 9 表一键建库入库脚本（SQL Server .\SQLEXPRESS -> OlistDB.raw.*）

核心工程保障：
1. 全字段以字符串读取并清洗字段内换行/制表符，杜绝葡语差评正文换行导致的串列报错；
2. 邮编前缀（zip_code_prefix）强制 VARCHAR(10) 保留前导 0；
3. 使用 UTF-16LE（bcp -w）写入 SQL Server NVARCHAR，100% 保留葡萄牙语重音字符零乱码；
4. 全部导入结束后自动运行 9 表「CSV 原始行数 vs SQL Server 入库行数」0 误差对账。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

SERVER = r".\SQLEXPRESS"
DATABASE = "OlistDB"
BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"

# 9 张表映射配置：(CSV文件名, SQL目标表名, 需要去尾部.0的整数字段列表, DDL建表语句)
TABLES = [
    (
        "olist_orders_dataset.csv",
        "raw.orders",
        [],
        """
        CREATE TABLE raw.orders (
            order_id                        VARCHAR(50)   NOT NULL,
            customer_id                     VARCHAR(50)   NOT NULL,
            order_status                    VARCHAR(30)   NULL,
            order_purchase_timestamp        DATETIME2(0)  NULL,
            order_approved_at               DATETIME2(0)  NULL,
            order_delivered_carrier_date    DATETIME2(0)  NULL,
            order_delivered_customer_date   DATETIME2(0)  NULL,
            order_estimated_delivery_date   DATETIME2(0)  NULL
        );
        """,
    ),
    (
        "olist_order_items_dataset.csv",
        "raw.order_items",
        ["order_item_id"],
        """
        CREATE TABLE raw.order_items (
            order_id            VARCHAR(50)    NOT NULL,
            order_item_id       INT            NOT NULL,
            product_id          VARCHAR(50)    NOT NULL,
            seller_id           VARCHAR(50)    NOT NULL,
            shipping_limit_date DATETIME2(0)   NULL,
            price               DECIMAL(12, 2) NULL,
            freight_value       DECIMAL(12, 2) NULL
        );
        """,
    ),
    (
        "olist_order_payments_dataset.csv",
        "raw.order_payments",
        ["payment_sequential", "payment_installments"],
        """
        CREATE TABLE raw.order_payments (
            order_id              VARCHAR(50)    NOT NULL,
            payment_sequential    INT            NULL,
            payment_type          VARCHAR(30)    NULL,
            payment_installments  INT            NULL,
            payment_value         DECIMAL(12, 2) NULL
        );
        """,
    ),
    (
        "olist_order_reviews_dataset.csv",
        "raw.order_reviews",
        ["review_score"],
        """
        CREATE TABLE raw.order_reviews (
            review_id               VARCHAR(50)    NOT NULL,
            order_id                VARCHAR(50)    NOT NULL,
            review_score            INT            NULL,
            review_comment_title    NVARCHAR(500)  NULL,
            review_comment_message  NVARCHAR(MAX)  NULL,
            review_creation_date    DATETIME2(0)   NULL,
            review_answer_timestamp DATETIME2(0)   NULL
        );
        """,
    ),
    (
        "olist_customers_dataset.csv",
        "raw.customers",
        [],
        """
        CREATE TABLE raw.customers (
            customer_id               VARCHAR(50)   NOT NULL,
            customer_unique_id        VARCHAR(50)   NOT NULL,
            customer_zip_code_prefix  VARCHAR(10)   NULL,
            customer_city             NVARCHAR(100) NULL,
            customer_state            VARCHAR(10)   NULL
        );
        """,
    ),
    (
        "olist_products_dataset.csv",
        "raw.products",
        [
            "product_name_lenght",
            "product_description_lenght",
            "product_photos_qty",
            "product_weight_g",
            "product_length_cm",
            "product_height_cm",
            "product_width_cm",
        ],
        """
        CREATE TABLE raw.products (
            product_id                  VARCHAR(50)   NOT NULL,
            product_category_name       NVARCHAR(100) NULL,
            product_name_lenght         INT           NULL,
            product_description_lenght  INT           NULL,
            product_photos_qty          INT           NULL,
            product_weight_g            INT           NULL,
            product_length_cm           INT           NULL,
            product_height_cm           INT           NULL,
            product_width_cm            INT           NULL
        );
        """,
    ),
    (
        "olist_sellers_dataset.csv",
        "raw.sellers",
        [],
        """
        CREATE TABLE raw.sellers (
            seller_id               VARCHAR(50)   NOT NULL,
            seller_zip_code_prefix  VARCHAR(10)   NULL,
            seller_city             NVARCHAR(100) NULL,
            seller_state            VARCHAR(10)   NULL
        );
        """,
    ),
    (
        "olist_geolocation_dataset.csv",
        "raw.geolocation",
        [],
        """
        CREATE TABLE raw.geolocation (
            geolocation_zip_code_prefix VARCHAR(10)    NULL,
            geolocation_lat             FLOAT          NULL,
            geolocation_lng             FLOAT          NULL,
            geolocation_city            NVARCHAR(100)  NULL,
            geolocation_state           VARCHAR(10)    NULL
        );
        """,
    ),
    (
        "product_category_name_translation.csv",
        "raw.category_translation",
        [],
        """
        CREATE TABLE raw.category_translation (
            product_category_name          NVARCHAR(100) NOT NULL,
            product_category_name_english  NVARCHAR(100) NULL
        );
        """,
    ),
]


def run_sql(sql: str, database: str = "master") -> str:
    """使用 sqlcmd 执行 T-SQL 语句并返回标准输出。"""
    cmd = [
        "sqlcmd",
        "-S",
        SERVER,
        "-d",
        database,
        "-E",
        "-C",
        "-b",
        "-h",
        "-1",
        "-W",
        "-Q",
        sql,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"sqlcmd failed:\nSQL: {sql[:300]}\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
    return res.stdout.strip()


def clean_int_str(val: str) -> str:
    val = val.strip()
    if not val:
        return ""
    if re.fullmatch(r"-?\d+\.0+", val):
        return val.split(".")[0]
    return val


def init_database() -> None:
    print(f"[1/4] 初始化数据库 {DATABASE} 及 raw / dw 架构...")
    run_sql(
        f"""
        IF DB_ID(N'{DATABASE}') IS NULL
        BEGIN
            CREATE DATABASE [{DATABASE}];
        END;
        """,
        database="master",
    )
    run_sql(
        """
        IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'raw') EXEC('CREATE SCHEMA raw');
        IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = N'dw')  EXEC('CREATE SCHEMA dw');
        """,
        database=DATABASE,
    )


def create_tables() -> None:
    print("[2/4] 重建 9 张 raw.* 原始表...")
    for _, table_name, _, ddl in TABLES:
        run_sql(f"DROP TABLE IF EXISTS {table_name}; {ddl}", database=DATABASE)


def load_all_tables() -> list[tuple[str, int, int, int]]:
    print("[3/4] 开始清洗换行符并通过 bcp (-w UTF-16LE) 批量入库...")
    audit_rows: list[tuple[str, int, int, int]] = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        for csv_name, table_name, int_cols, _ in TABLES:
            csv_file = RAW_DIR / csv_name
            if not csv_file.exists():
                raise FileNotFoundError(f"缺少原始 CSV 文件: {csv_file}")

            df = pd.read_csv(csv_file, dtype=str, keep_default_na=False, encoding="utf-8-sig")
            csv_count = len(df)

            # 清理可能破坏 TSV 结构的 \r \n \t，完整保留葡语正文内容
            for col in df.columns:
                df[col] = (
                    df[col]
                    .str.replace("\r\n", " ", regex=False)
                    .str.replace("\r", " ", regex=False)
                    .str.replace("\n", " ", regex=False)
                    .str.replace("\t", " ", regex=False)
                )

            # 处理可能写成 "200.0" 的整型列
            for col in int_cols:
                if col in df.columns:
                    df[col] = df[col].map(clean_int_str)

            tsv_file = tmp_path / f"{table_name.replace('.', '_')}.tsv"
            err_file = tmp_path / f"{table_name.replace('.', '_')}.err"
            # 无 BOM UTF-16LE，直接用 \t 拼列、\r\n 拼行，绝对不带多余引号或转义符
            with open(tsv_file, "wb") as f:
                lines = ("\t".join(row) for row in df.itertuples(index=False, name=None))
                tsv_text = "\r\n".join(lines) + "\r\n"
                f.write(tsv_text.encode("utf-16-le"))

            cmd = [
                "bcp",
                f"{DATABASE}.{table_name}",
                "in",
                str(tsv_file),
                "-S",
                SERVER,
                "-T",
                "-u",
                "-w",
                "-b",
                "10000",
                "-m",
                "1",
                "-e",
                str(err_file),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if res.returncode != 0:
                err_detail = err_file.read_text(encoding="utf-8", errors="replace") if err_file.exists() else ""
                raise RuntimeError(
                    f"bcp 导入 {table_name} 失败!\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}\nERRFILE: {err_detail[:500]}"
                )

            sql_count_str = run_sql(f"SET NOCOUNT ON; SELECT COUNT(*) FROM {table_name};", database=DATABASE)
            sql_count = int(sql_count_str.splitlines()[-1].strip())
            diff = sql_count - csv_count
            audit_rows.append((table_name, csv_count, sql_count, diff))
            status = "OK" if diff == 0 else "MISMATCH"
            print(f"  - {table_name:<26} | CSV={csv_count:>9,} | SQL={sql_count:>9,} | DIFF={diff:>3} [{status}]")

    return audit_rows


def verify_encoding() -> None:
    print("\n[4/4] 葡萄牙语 UTF-8/NVARCHAR 字符编码抽检（确认无乱码）：")
    sample = run_sql(
        """
        SET NOCOUNT ON;
        SELECT TOP 3
            review_score,
            LEFT(review_comment_message, 60) AS sample_msg
        FROM raw.order_reviews
        WHERE review_comment_message LIKE N'%não%'
           OR review_comment_message LIKE N'%entrega%'
        ORDER BY review_creation_date DESC;
        """,
        database=DATABASE,
    )
    print(sample)


def main() -> None:
    init_database()
    create_tables()
    audit_rows = load_all_tables()
    verify_encoding()

    mismatches = [r for r in audit_rows if r[3] != 0]
    print("\n" + "=" * 72)
    if not mismatches:
        print(f"ALL 9 TABLES LOADED SUCCESSFULLY INTO [{DATABASE}] WITH 0 ROW DIFF!")
    else:
        print(f"WARNING: {len(mismatches)} table(s) had row count mismatch: {mismatches}")
        sys.exit(1)
    print("=" * 72)


if __name__ == "__main__":
    main()
