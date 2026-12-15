r"""
03_export_tableau_csvs.py
一键执行 03_export_tableau_views.sql，无损导出 3 张 UTF-8-SIG 干净宽表 CSV 至 data/clean/，
并执行 SQL 宽表 <-> CSV 的 6 项核心 KPI 0 误差对账断言。
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import pandas as pd

SERVER = r".\SQLEXPRESS"
DATABASE = "OlistDB"
BASE_DIR = Path(__file__).resolve().parent.parent
SQL_FILE = BASE_DIR / "sql" / "03_export_tableau_views.sql"
CLEAN_DIR = BASE_DIR / "data" / "clean"
CLEAN_DIR.mkdir(parents=True, exist_ok=True)


def run_sql_file(path: Path) -> None:
    cmd = ["sqlcmd", "-S", SERVER, "-d", DATABASE, "-E", "-C", "-b", "-f", "65001", "-i", str(path)]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(f"sqlcmd 执行失败:\n{res.stdout}\n{res.stderr}")


def get_view_columns(view_full_name: str) -> list[str]:
    sql = (
        f"SET NOCOUNT ON; SELECT name FROM sys.columns "
        f"WHERE object_id = OBJECT_ID(N'{view_full_name}') ORDER BY column_id;"
    )
    cmd = ["sqlcmd", "-S", SERVER, "-d", DATABASE, "-E", "-C", "-b", "-h", "-1", "-W", "-Q", sql]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise RuntimeError(res.stderr)
    return [line.strip() for line in res.stdout.splitlines() if line.strip() and not line.strip().startswith("已将")]


def export_view_to_csv(view_full_name: str, sort_cols: list[str], out_csv: Path) -> pd.DataFrame:
    cols = get_view_columns(view_full_name)
    if not cols:
        raise RuntimeError(f"无法读取视图列信息: {view_full_name}")

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_tsv = Path(tmp_dir) / f"{view_full_name.replace('.', '_')}.tsv"
        cmd = ["bcp", f"{DATABASE}.{view_full_name}", "out", str(tmp_tsv), "-S", SERVER, "-T", "-u", "-w"]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            raise RuntimeError(f"bcp 导出 {view_full_name} 失败:\n{res.stdout}\n{res.stderr}")

        raw_text = tmp_tsv.read_bytes().decode("utf-16-le")
        rows = []
        for line in raw_text.splitlines():
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < len(cols):
                parts += [""] * (len(cols) - len(parts))
            rows.append(parts[: len(cols)])

    df = pd.DataFrame(rows, columns=cols)
    if sort_cols:
        # 若为数字排名列则按数值排序，否则按字符串排序
        if sort_cols == ["seller_rank"]:
            df["_sort_key"] = pd.to_numeric(df["seller_rank"], errors="coerce")
            df = df.sort_values("_sort_key").drop(columns=["_sort_key"])
        else:
            df = df.sort_values(sort_cols)
    df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(f"  - 导出 {out_csv.name:<34} | 行数={len(df):>7,} | 列数={len(cols):>2}")
    return df


def main() -> None:
    print("[1/3] 重建 3 张 SQL Server 导出视图...")
    run_sql_file(SQL_FILE)

    print("[2/3] 无损导出 3 张 Tableau 宽表 CSV（UTF-8-SIG）...")
    df1 = export_view_to_csv(
        "dw.v_tb01_order_experience_fact",
        ["order_month_date", "order_id"],
        CLEAN_DIR / "tb_01_order_experience_fact.csv",
    )
    df2 = export_view_to_csv(
        "dw.v_tb02_monthly_kpi_summary",
        ["order_month_date"],
        CLEAN_DIR / "tb_02_monthly_kpi_summary.csv",
    )
    df3 = export_view_to_csv(
        "dw.v_tb03_seller_pareto",
        ["seller_rank"],
        CLEAN_DIR / "tb_03_seller_pareto.csv",
    )

    print("\n[3/3] 6 项核心 KPI 0 误差对账断言（CSV vs SQL 基准锚点）：")
    df1_gmv = pd.to_numeric(df1["product_gmv"], errors="coerce").sum()
    df1_bad_gmv = pd.to_numeric(df1["bad_review_affected_gmv"], errors="coerce").sum()
    df1_scores = pd.to_numeric(df1["review_score"], errors="coerce").dropna()
    df1_bad_cnt = (pd.to_numeric(df1["is_bad_review"], errors="coerce") == 1).sum()
    df1_bad_rate = 100.0 * df1_bad_cnt / len(df1_scores)
    df1_ai_tagged = (~df1["ai_primary_tag"].isin(["NON_BAD_REVIEW", "NO_TEXT_BAD_REVIEW"])).sum()

    checks = [
        ("完整窗口总订单数", len(df1), 99092, 0),
        ("有效评价订单数", len(df1_scores), 98330, 0),
        ("全盘平均体验分", round(df1_scores.mean(), 2), 4.09, 0.005),
        ("全盘 1-2 星差评率(%)", round(df1_bad_rate, 2), 14.63, 0.005),
        ("全盘纯商品 GMV", round(df1_gmv, 2), 13541712.78, 0.01),
        ("受差评波及 GMV", round(df1_bad_gmv, 2), 2236146.88, 0.01),
        ("AI 全量打标覆盖单数", int(df1_ai_tagged), 10841, 0),
    ]
    all_ok = True
    for name, actual, expected, tol in checks:
        ok = abs(actual - expected) <= tol
        all_ok = all_ok and ok
        print(f"  [{'PASS' if ok else 'FAIL'}] {name:<20} | CSV={actual:>14} | 基准={expected:>14}")

    if not all_ok:
        raise AssertionError("对账存在误差，请检查！")

    print("\n=== 受损客群 4 象限分层规模表（客观阈值 P75 = 170 BRL） ===")
    bad_only = df1[pd.to_numeric(df1["is_bad_review"], errors="coerce") == 1].copy()
    bad_only["gmv_num"] = pd.to_numeric(bad_only["product_gmv"], errors="coerce").fillna(0)
    tier_tbl = (
        bad_only.groupby("damaged_customer_tier")
        .agg(
            bad_orders=("order_id", "count"),
            unique_users=("customer_unique_id", "nunique"),
            affected_gmv=("gmv_num", "sum"),
        )
        .reset_index()
        .sort_values("damaged_customer_tier")
    )
    tier_tbl["order_share_pct"] = (100.0 * tier_tbl["bad_orders"] / len(bad_only)).round(2)
    tier_tbl["gmv_share_pct"] = (100.0 * tier_tbl["affected_gmv"] / bad_only["gmv_num"].sum()).round(2)
    tier_tbl["avg_aov"] = (tier_tbl["affected_gmv"] / tier_tbl["bad_orders"]).round(2)
    print(tier_tbl.to_string(index=False))


if __name__ == "__main__":
    main()
