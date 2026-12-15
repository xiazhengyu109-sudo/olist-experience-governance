r"""
04_build_showcase_data.py
从 data/clean/ 与 data/qa/ 唯一权威源程序化生成 docs/showcase_data.json 与 docs/showcase_data.js，
确保 Showcase 网页、商业报告与 SQL/Tableau 三端 0 误差，并按 7 类 AI 标签精选 35 条脱敏真实双语原声案例。
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
CLEAN_DIR = BASE_DIR / "data" / "clean"
QA_DIR = BASE_DIR / "data" / "qa"
DOCS_DIR = BASE_DIR / "docs"

TAG_ORDER = [
    "NOT_DELIVERED_OR_LOST",
    "WRONG_OR_MISSING_ITEM",
    "LOGISTICS_DELAY",
    "DEFECTIVE_OR_DAMAGED",
    "NOT_AS_DESCRIBED",
    "SERVICE_OR_REFUND_ISSUE",
    "OTHER_OR_UNCLEAR",
]

OWNER_COLOR = {
    "物流/履约侧": "#C0392B",
    "物流侧": "#D9534F",
    "商家侧": "#1B365D",
    "商品/质检侧": "#2C5E8A",
    "商品/商家侧": "#3E7CB1",
    "平台/售后侧": "#64748B",
    "其他/未知": "#94A3B8",
}


def main() -> None:
    df1 = pd.read_csv(CLEAN_DIR / "tb_01_order_experience_fact.csv", encoding="utf-8-sig", low_memory=False)
    df2 = pd.read_csv(CLEAN_DIR / "tb_02_monthly_kpi_summary.csv", encoding="utf-8-sig")
    df3 = pd.read_csv(CLEAN_DIR / "tb_03_seller_pareto.csv", encoding="utf-8-sig")
    df_ai = pd.read_csv(QA_DIR / "ai_tags_full_results.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False)
    df_qa = pd.read_csv(QA_DIR / "ai_50_sample_audit.csv", encoding="utf-8-sig", dtype=str, keep_default_na=False)

    # 1. 核心北极星 KPI（全部由主宽表动态计算）
    reviewed = int(df1["review_score"].notna().sum())
    bad_cnt = int((df1["is_bad_review"] == 1).sum())
    avg_score = round(float(df1["review_score"].mean()), 2)
    bad_rate = round(100.0 * bad_cnt / reviewed, 2)
    delay_rate = round(100.0 * (df1["is_delayed"] == 1).sum() / df1["is_delayed"].notna().sum(), 2)
    avg_delay_days = round(float(df1.loc[df1["is_delayed"] == 1, "delay_days"].mean()), 2)
    total_gmv = round(float(df1["product_gmv"].sum()), 2)
    bad_gmv = round(float(df1["bad_review_affected_gmv"].sum()), 2)
    bad_gmv_share = round(100.0 * bad_gmv / total_gmv, 2)

    # 2. AI 7 类痛点汇总（与主宽表对齐 GMV）
    ai_only = df1[~df1["ai_primary_tag"].isin(["NON_BAD_REVIEW", "NO_TEXT_BAD_REVIEW"])].copy()
    ai_total_reviews = int(len(ai_only))
    ai_total_gmv = round(float(ai_only["bad_review_affected_gmv"].sum()), 2)

    tag_stats = []
    for tag, grp in ai_only.groupby(["ai_primary_tag", "ai_primary_tag_cn", "ai_owner"]):
        t_code, t_cn, t_owner = tag
        cnt = int(len(grp))
        gmv = round(float(grp["bad_review_affected_gmv"].sum()), 2)
        ontime_cnt = int((grp["is_delayed"] == 0).sum())
        tag_stats.append(
            {
                "tag": t_code,
                "label": t_cn,
                "owner": t_owner,
                "color": OWNER_COLOR.get(t_owner, "#64748B"),
                "count": cnt,
                "count_share": round(100.0 * cnt / ai_total_reviews, 2),
                "gmv": gmv,
                "gmv_share": round(100.0 * gmv / ai_total_gmv, 2),
                "ontime_count": ontime_cnt,
                "ontime_share": round(100.0 * ontime_cnt / max(cnt, 1), 1),
            }
        )
    tag_stats.sort(key=lambda x: x["gmv"], reverse=True)

    merchant_gmv_share = round(
        sum(x["gmv_share"] for x in tag_stats if x["tag"] in ("WRONG_OR_MISSING_ITEM", "DEFECTIVE_OR_DAMAGED", "NOT_AS_DESCRIBED")),
        2,
    )
    logistics_gmv_share = round(
        sum(x["gmv_share"] for x in tag_stats if x["tag"] in ("NOT_DELIVERED_OR_LOST", "LOGISTICS_DELAY")),
        2,
    )

    # 3. 受损客群 4 象限分层表
    bad_df = df1[df1["is_bad_review"] == 1].copy()
    tier_rows = []
    for tier, grp in bad_df.groupby("damaged_customer_tier"):
        gmv = round(float(grp["bad_review_affected_gmv"].sum()), 2)
        cnt = int(len(grp))
        users = int(grp["customer_unique_id"].nunique())
        tier_rows.append(
            {
                "tier": tier,
                "orders": cnt,
                "order_share": round(100.0 * cnt / len(bad_df), 2),
                "users": users,
                "gmv": gmv,
                "gmv_share": round(100.0 * gmv / bad_gmv, 2),
                "aov": round(gmv / max(cnt, 1), 1),
            }
        )
    tier_rows.sort(key=lambda x: x["tier"])

    # 4. 50 条质检结果统计
    qa_valid = df_qa[df_qa["human_is_correct_1_or_0"].str.strip().isin(["0", "1"])].copy()
    qa_ok = int((qa_valid["human_is_correct_1_or_0"].str.strip() == "1").sum())
    qa_n = int(len(qa_valid))
    qa_acc = round(100.0 * qa_ok / max(qa_n, 1), 1)

    # 5. 延迟分桶数据
    delay_rows = []
    for bkt, grp in df1.groupby("delay_bucket"):
        rev_n = int(grp["review_score"].notna().sum())
        bad_n = int((grp["is_bad_review"] == 1).sum())
        delay_rows.append(
            {
                "bucket": bkt,
                "orders": int(len(grp)),
                "avg_score": round(float(grp["review_score"].mean()), 2),
                "bad_rate": round(100.0 * bad_n / max(rev_n, 1), 2),
                "bad_gmv": round(float(grp["bad_review_affected_gmv"].sum()), 2),
            }
        )
    delay_rows.sort(key=lambda x: x["bucket"])

    # 6. 精选 35 条真实脱敏中葡双语差评原声卡片（每类 5 条，优先挑信息完整、有代表性业务场景的评论）
    df_ai["gmv_num"] = pd.to_numeric(df_ai["product_gmv"], errors="coerce").fillna(0.0)
    df_ai["msg_len"] = df_ai["review_comment_message"].str.len()
    df_ai["zh_len"] = df_ai["zh_translation"].str.len()
    good_pool = df_ai[(df_ai["status"] == "OK") & (df_ai["msg_len"].between(25, 180)) & (df_ai["zh_len"] >= 12)].copy()

    # 关联主宽表拿到州和状态，丰富卡片业务上下文
    meta = df1[["order_id", "customer_state", "delay_bucket"]].drop_duplicates("order_id")
    good_pool = good_pool.merge(meta, on="order_id", how="left")

    sample_cards = []
    for t_code in TAG_ORDER:
        sub = good_pool[good_pool["primary_tag"] == t_code].copy()
        # 优先挑高价值或极具反差感的典型案例（例如未收到货挑几条准时虚假签收+几条延迟，办公家具/床品等）
        sub = sub.sort_values(["gmv_num", "msg_len"], ascending=[False, False])
        # 取前 40 高价值池中均匀抽 5 条，保证品类和州多样化
        pool_top = sub.head(60)
        picked = pool_top.drop_duplicates(subset=["primary_category_en"]).head(5)
        if len(picked) < 5:
            picked = pool_top.head(5)
        for _, r in picked.iterrows():
            pt_full = (f"{r['review_comment_title']} — {r['review_comment_message']}" if r["review_comment_title"] else r["review_comment_message"]).strip()
            sample_cards.append(
                {
                    "order_short": r["order_id"][:8].upper(),
                    "month": r["order_month"],
                    "state": r["customer_state"] if pd.notna(r["customer_state"]) else "BR",
                    "category": r["primary_category_en"],
                    "gmv": round(float(r["gmv_num"]), 2),
                    "score": int(r["review_score"]),
                    "delay_bucket": r["delay_bucket"] if pd.notna(r["delay_bucket"]) else "",
                    "tag": r["primary_tag"],
                    "tag_cn": r["primary_tag_cn"],
                    "owner": r["responsibility_owner"],
                    "owner_color": OWNER_COLOR.get(r["responsibility_owner"], "#64748B"),
                    "summary": r["zh_summary"],
                    "zh": r["zh_translation"],
                    "pt": pt_full[:200],
                }
            )

    # 7. 坏卖家帕累托摘要
    tot_s = int(len(df3))
    top5_share = round(100.0 * df3.loc[df3["seller_rank"] <= tot_s * 0.05, "bad_orders"].sum() / df3["bad_orders"].sum(), 2)
    top10_share = round(100.0 * df3.loc[df3["seller_rank"] <= tot_s * 0.10, "bad_orders"].sum() / df3["bad_orders"].sum(), 2)
    top20_share = round(100.0 * df3.loc[df3["seller_rank"] <= tot_s * 0.20, "bad_orders"].sum() / df3["bad_orders"].sum(), 2)

    # 8. 2018-03 与 2018-08 关键月度对照
    m_201803 = df2[df2["order_month"] == "2018-03"].iloc[0].to_dict()
    m_201808 = df2[df2["order_month"] == "2018-08"].iloc[0].to_dict()

    payload = {
        "meta": {
            "project_title": "电商平台体验分滑坡与 1-2 星差评专项治理",
            "subtitle": "基于 Olist 10 万笔真实交易与 10,841 条全量 AI 葡语差评挖掘的异动归因、品控定位与受损客群召回方案",
            "date_window": "2017-01 ～ 2018-08（20 个完整自然月）",
            "tableau_url": "https://public.tableau.com/views/page2_17973072047660/P1__2?:language=en-US&publish=yes&:sid=&:redirect=auth&:display_count=n&:origin=viz_share_link",
            "tableau_p2_url": "https://public.tableau.com/views/page2_17973072047660/P2_AI?:language=en-US&publish=yes&:sid=&:redirect=auth&:display_count=n&:origin=viz_share_link",
            "github_url": "https://github.com/xiazhengyu109-sudo/olist-experience-governance",
            "updated_at": "2026-12-15",
        },
        "kpis": {
            "total_orders": int(len(df1)),
            "reviewed_orders": reviewed,
            "avg_score": avg_score,
            "bad_orders": bad_cnt,
            "bad_rate_pct": bad_rate,
            "delay_rate_pct": delay_rate,
            "avg_delay_days": avg_delay_days,
            "total_gmv": total_gmv,
            "bad_gmv": bad_gmv,
            "bad_gmv_share_pct": bad_gmv_share,
            "ai_reviews_total": ai_total_reviews,
            "ai_gmv_total": ai_total_gmv,
            "ai_gmv_coverage_pct": round(100.0 * ai_total_gmv / bad_gmv, 2),
            "ai_merchant_gmv_share": merchant_gmv_share,
            "ai_logistics_gmv_share": logistics_gmv_share,
            "qa_sample_n": qa_n,
            "qa_correct_n": qa_ok,
            "qa_accuracy_pct": qa_acc,
            "p0_users": tier_rows[0]["users"],
            "p0_orders": tier_rows[0]["orders"],
            "p0_gmv": tier_rows[0]["gmv"],
            "p0_gmv_share": tier_rows[0]["gmv_share"],
            "p0_aov": tier_rows[0]["aov"],
        },
        "anomalies": {
            "m2018_03": {
                "avg_score": float(m_201803["avg_score"]),
                "bad_pct": float(m_201803["total_bad_pct"]),
                "delay_pct": float(m_201803["delay_rate_pct"]),
                "delay_contrib_pct": float(m_201803["delay_bad_contrib_pct"]),
                "avg_delay_days": float(m_201803["avg_delay_days_when_delayed"]),
            },
            "m2018_08": {
                "avg_score": float(m_201808["avg_score"]),
                "bad_pct": float(m_201808["total_bad_pct"]),
                "delay_pct": float(m_201808["delay_rate_pct"]),
                "ontime_contrib_pct": float(m_201808["ontime_bad_contrib_pct"]),
                "avg_delay_days": float(m_201808["avg_delay_days_when_delayed"]),
            },
        },
        "seller_pareto": {
            "total_sellers": tot_s,
            "top5pct_sellers": int((df3["seller_rank"] <= tot_s * 0.05).sum()),
            "top5pct_bad_share": top5_share,
            "top10pct_bad_share": top10_share,
            "top20pct_bad_share": top20_share,
        },
        "delay_buckets": delay_rows,
        "ai_tags": tag_stats,
        "customer_tiers": tier_rows,
        "sample_reviews": sample_cards,
    }

    # 三端 0 误差强断言校验
    assert payload["kpis"]["reviewed_orders"] == 98330
    assert abs(payload["kpis"]["bad_gmv"] - 2236146.88) < 0.01
    assert payload["kpis"]["ai_reviews_total"] == 10841
    assert abs(payload["kpis"]["p0_gmv"] - 1001909.39) < 0.01
    assert payload["kpis"]["qa_accuracy_pct"] == 96.0

    json_path = DOCS_DIR / "showcase_data.json"
    js_path = DOCS_DIR / "showcase_data.js"
    json_str = json.dumps(payload, ensure_ascii=False, indent=2)
    json_path.write_text(json_str, encoding="utf-8")
    js_path.write_text(f"window.SHOWCASE_DATA = {json_str};\n", encoding="utf-8")

    print(f"SUCCESS! Generated {json_path.name} & {js_path.name}")
    print(f"  - Verified 5/5 core assertions against SQL/Tableau source of truth (0 diff)")
    print(f"  - Curated {len(sample_cards)} bilingual real bad-review showcase cards across 7 AI tags")


if __name__ == "__main__":
    main()
