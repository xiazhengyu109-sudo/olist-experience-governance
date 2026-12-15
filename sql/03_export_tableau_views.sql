/*
===============================================================================
03_export_tableau_views.sql
项目：作品 1《电商平台体验分滑坡与 1-2 星差评专项治理》（OlistDB）
作用：创建 3 张专供 Tableau Public 与商业诊断报告使用的干净无膨胀视图：
  1. dw.v_tb01_order_experience_fact : 99,092 行（20 个完整自然月，1 行 = 1 笔订单），
     融合履约指标 + 全量 10,841 条 AI 差评标签 + 客观 P75(170 BRL) 受损客群 4 象限分层；
  2. dw.v_tb02_monthly_kpi_summary   : 20 行月度异动三拆解 + 延迟烈度 + 受波及 GMV；
  3. dw.v_tb03_seller_pareto         : 3,060 行卖家帕累托 80/20 排名与累计差评贡献表。
===============================================================================
*/
USE OlistDB;
GO

-- [视图 1] 核心订单体验与 AI 差评主宽表（1 行 = 1 笔完整窗口订单，99,092 行）
CREATE OR ALTER VIEW dw.v_tb01_order_experience_fact AS
SELECT
    m.order_id,
    m.customer_unique_id,
    m.customer_state,
    m.order_status,
    m.order_month,
    m.order_month_date,
    CASE
        WHEN m.order_month IN ('2018-02', '2018-03') THEN N'2018 Q1 滑坡异常期'
        WHEN m.order_month = '2017-11'               THEN N'2017-11 黑五爆仓期'
        ELSE N'常规运营期'
    END AS period_flag,
    COALESCE(m.item_count, 0)         AS item_count,
    COALESCE(m.product_gmv, 0)        AS product_gmv,
    COALESCE(m.freight_value, 0)      AS freight_value,
    COALESCE(m.order_total_value, 0)  AS order_total_value,
    COALESCE(m.primary_category_en, N'unknown') AS primary_category_en,
    COALESCE(m.primary_seller_id, '') AS primary_seller_id,
    COALESCE(m.primary_seller_state, '') AS primary_seller_state,
    m.is_cross_state,
    m.review_score,
    m.is_bad_review,
    m.has_review_text,
    m.actual_delivery_days,
    m.promised_delivery_days,
    m.delay_days,
    m.is_delayed,
    m.delay_bucket,
    -- 关联 AI 全量差评标签（仅 1-2 星带文字差评有值，其余安全标示避免 Tableau 空值混乱）
    COALESCE(t.primary_tag, CASE WHEN m.is_bad_review = 1 THEN 'NO_TEXT_BAD_REVIEW' ELSE 'NON_BAD_REVIEW' END) AS ai_primary_tag,
    COALESCE(t.primary_tag_cn, CASE WHEN m.is_bad_review = 1 THEN N'无文字1-2星差评' ELSE N'非差评订单' END) AS ai_primary_tag_cn,
    COALESCE(t.responsibility_owner, CASE WHEN m.is_bad_review = 1 THEN N'无文本待查' ELSE N'非差评' END) AS ai_owner,
    COALESCE(t.zh_summary, N'')       AS ai_zh_summary,
    t.severity                        AS ai_severity,
    -- 受 1-2 星差评波及 GMV（预计算列，方便 Tableau 直接 SUM 零误差）
    CASE WHEN m.is_bad_review = 1 THEN COALESCE(m.product_gmv, 0) ELSE 0 END AS bad_review_affected_gmv,
    -- 受损客群 4 象限分层召回标签（基于客观 P75 = 170 BRL 高价值阈值 × 痛点可挽回度）
    CASE
        WHEN m.is_bad_review IS NULL OR m.is_bad_review = 0
            THEN N'0.非差评订单'
        WHEN COALESCE(m.product_gmv, 0) >= 170
         AND (
              m.is_delayed = 1
              OR t.primary_tag IN ('LOGISTICS_DELAY', 'NOT_DELIVERED_OR_LOST', 'WRONG_OR_MISSING_ITEM')
             )
            THEN N'1.P0-高价值高可挽回(优先道歉券+极速赔付)'
        WHEN COALESCE(m.product_gmv, 0) >= 170
            THEN N'2.P1-高价值品控/售后受损(1对1致歉+整改)'
        WHEN m.is_delayed = 1
          OR t.primary_tag IN ('LOGISTICS_DELAY', 'NOT_DELIVERED_OR_LOST', 'WRONG_OR_MISSING_ITEM')
            THEN N'3.P2-普通客单物流/错漏(自动化短信安抚券)'
        ELSE N'4.P3-普通客单其他/无文本(常规监控归档)'
    END AS damaged_customer_tier
FROM dw.order_experience_master AS m
LEFT JOIN dw.review_ai_tags AS t
    ON m.order_id = t.order_id
WHERE m.is_full_month_window = 1;
GO

-- [视图 2] 20 个完整自然月：异动三拆解 + 延迟烈度 + 受波及 GMV（20 行）
CREATE OR ALTER VIEW dw.v_tb02_monthly_kpi_summary AS
SELECT
    order_month,
    order_month_date,
    COUNT(*)                                                                                            AS total_orders,
    COUNT(review_score)                                                                                 AS reviewed_orders,
    CAST(AVG(CAST(review_score AS DECIMAL(10, 4))) AS DECIMAL(10, 2))                                   AS avg_score,
    CAST(100.0 * SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                             AS total_bad_pct,
    CAST(100.0 * SUM(CASE WHEN is_delayed = 1 AND is_bad_review = 1 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                             AS delay_bad_contrib_pct,
    CAST(100.0 * SUM(CASE WHEN is_delayed = 0 AND is_bad_review = 1 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                             AS ontime_bad_contrib_pct,
    CAST(100.0 * SUM(CASE WHEN is_delayed IS NULL AND is_bad_review = 1 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                             AS undelivered_bad_contrib_pct,
    CAST(100.0 * SUM(CASE WHEN is_delayed = 1 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(is_delayed), 0) AS DECIMAL(10, 2))                                               AS delay_rate_pct,
    CAST(AVG(CASE WHEN is_delayed = 1 THEN CAST(delay_days AS DECIMAL(10, 2)) END) AS DECIMAL(10, 2))   AS avg_delay_days_when_delayed,
    SUM(COALESCE(product_gmv, 0))                                                                       AS total_product_gmv,
    SUM(CASE WHEN is_bad_review = 1 THEN COALESCE(product_gmv, 0) ELSE 0 END)                           AS bad_review_affected_gmv
FROM dw.order_experience_master
WHERE is_full_month_window = 1
GROUP BY order_month, order_month_date;
GO

-- [视图 3] 3,060 个卖家帕累托 80/20 风险排名视图
CREATE OR ALTER VIEW dw.v_tb03_seller_pareto AS
WITH seller_agg AS (
    SELECT
        primary_seller_id,
        MAX(primary_seller_state)                                                                       AS seller_state,
        COUNT(review_score)                                                                             AS reviewed_orders,
        SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END)                                              AS bad_orders,
        CAST(100.0 * SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END)
            / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                         AS bad_review_pct,
        SUM(CASE WHEN is_bad_review = 1 THEN COALESCE(product_gmv, 0) ELSE 0 END)                       AS bad_gmv
    FROM dw.order_experience_master
    WHERE is_full_month_window = 1
      AND primary_seller_id IS NOT NULL
    GROUP BY primary_seller_id
)
SELECT
    primary_seller_id,
    seller_state,
    reviewed_orders,
    bad_orders,
    bad_review_pct,
    bad_gmv,
    ROW_NUMBER() OVER (ORDER BY bad_orders DESC, bad_gmv DESC)                                          AS seller_rank,
    COUNT(*) OVER ()                                                                                    AS total_sellers,
    CAST(100.0 * ROW_NUMBER() OVER (ORDER BY bad_orders DESC, bad_gmv DESC)
        / COUNT(*) OVER () AS DECIMAL(10, 2))                                                           AS seller_cum_pct,
    CAST(100.0 * SUM(bad_orders) OVER (
        ORDER BY bad_orders DESC, bad_gmv DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) / NULLIF(SUM(bad_orders) OVER (), 0) AS DECIMAL(10, 2))                                           AS cum_bad_orders_pct,
    CAST(100.0 * SUM(bad_gmv) OVER (
        ORDER BY bad_orders DESC, bad_gmv DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) / NULLIF(SUM(bad_gmv) OVER (), 0) AS DECIMAL(10, 2))                                              AS cum_bad_gmv_pct
FROM seller_agg;
GO
