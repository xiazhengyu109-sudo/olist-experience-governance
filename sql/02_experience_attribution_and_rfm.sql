/*
===============================================================================
02_experience_attribution_and_rfm.sql
项目：作品 1《电商平台体验分滑坡与 1-2 星差评专项治理》（OlistDB）
作者：学习者亲手主导编写（Day 2｜2026-12-13）
模块目录：
  - [查询 1] 20 个完整自然月体验分异动三拆解 + 延迟烈度（破案 2018-03 与 2018-08）
  - [查询 2] 高危地理盲区定位：全盘 27 州受损 GMV 占比（揪出 RJ 里约头号重灾区）
  - [查询 3] 高危品类矩阵（含准时单内部差评率 ontime_bad_rate_pct，揪出 office_furniture）
  - [查询 4] 坏卖家帕累托 80/20（前 5% 卖家制造 56.37% 差评、前 10% 制造 71.16%）
  - [查询 5] 差评对真实自然人复购流失实证检验（含 LEAD 剔除 7 天内连单假复购）
===============================================================================
*/
USE OlistDB;
GO

-- ============================================================================
-- [查询 1] 20 个完整自然月：体验分异动三拆解 + 延迟烈度（解密 2018-03 与 2018-08）
-- ============================================================================
SELECT
    order_month,
    COUNT(review_score)                                                                                 AS reviewed_orders,
    CAST(AVG(CAST(review_score AS DECIMAL(10, 4))) AS DECIMAL(10, 2))                                   AS avg_score,
    CAST(100.0 * SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                             AS total_bad_pct,
    CAST(SUM(CASE WHEN is_delayed = 1 AND is_bad_review = 1 THEN 1 ELSE 0 END) * 100.0
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                             AS delay_bad_contrib_pct,
    CAST(SUM(CASE WHEN is_delayed = 0 AND is_bad_review = 1 THEN 1 ELSE 0 END) * 100.0
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                             AS ontime_bad_contrib_pct,
    CAST(SUM(CASE WHEN is_delayed IS NULL AND is_bad_review = 1 THEN 1 ELSE 0 END) * 100.0
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                             AS undelivered_bad_contrib_pct,
    CAST(SUM(CASE WHEN is_delayed = 1 THEN 1 ELSE 0 END) * 100.0
        / NULLIF(COUNT(is_delayed), 0) AS DECIMAL(10, 2))                                               AS delay_rate_pct,
    CAST(AVG(CASE WHEN is_delayed = 1 THEN CAST(delay_days AS DECIMAL(10, 2)) END) AS DECIMAL(10, 2))   AS avg_delay_days_when_delayed
FROM dw.order_experience_master
WHERE is_full_month_window = 1
GROUP BY order_month
ORDER BY order_month;

-- ============================================================================
-- [查询 2] 高危地理盲区定位：全盘 27 州受损 GMV 占比（先窗口再过滤 >=500 单主要州）
-- ============================================================================
WITH cte1 AS (
    SELECT
        customer_state,
        COUNT(review_score)                                                                             AS reviewed_orders,
        CAST(SUM(CASE WHEN is_cross_state = 1 THEN 1 ELSE 0 END) * 100.0
            / NULLIF(COUNT(is_cross_state), 0) AS DECIMAL(10, 2))                                       AS cross_state_pct,
        CAST(SUM(CASE WHEN is_delayed = 1 THEN 1 ELSE 0 END) * 100.0
            / NULLIF(COUNT(is_delayed), 0) AS DECIMAL(10, 2))                                           AS delay_rate_pct,
        CAST(AVG(CAST(review_score AS DECIMAL(10, 4))) AS DECIMAL(10, 2))                               AS avg_score,
        CAST(100.0 * SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END)
            / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                         AS bad_review_pct,
        SUM(CASE WHEN is_bad_review = 1 THEN product_gmv ELSE 0 END)                                    AS bad_gmv
    FROM dw.order_experience_master
    WHERE is_full_month_window = 1
    GROUP BY customer_state
),
cte2 AS (
    SELECT
        *,
        CAST(100.0 * bad_gmv / NULLIF(SUM(bad_gmv) OVER (), 0) AS DECIMAL(10, 2))                       AS bad_gmv_share_pct
    FROM cte1
)
SELECT
    customer_state,
    reviewed_orders,
    cross_state_pct,
    delay_rate_pct,
    avg_score,
    bad_review_pct,
    bad_gmv,
    bad_gmv_share_pct
FROM cte2
WHERE reviewed_orders >= 500
ORDER BY bad_gmv DESC;

-- ============================================================================
-- [查询 3] 高危品类矩阵（含准时单内部差评率 ontime_bad_rate_pct）
-- 注：已修正原稿第 77 行整数除法截断（补充 * 100.0 与 CAST DECIMAL）
-- ============================================================================
WITH cat_agg AS (
    SELECT
        primary_category_en,
        COUNT(review_score)                                                                             AS reviewed_orders,
        CAST(AVG(CAST(review_score AS DECIMAL(10, 4))) AS DECIMAL(10, 2))                               AS avg_score,
        CAST(100.0 * SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END)
            / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                         AS bad_review_pct,
        CAST(100.0 * SUM(CASE WHEN is_delayed = 1 THEN 1 ELSE 0 END)
            / NULLIF(COUNT(is_delayed), 0) AS DECIMAL(10, 2))                                           AS delay_rate_pct,
        CAST(100.0 * SUM(CASE WHEN is_delayed = 0 AND is_bad_review = 1 THEN 1 ELSE 0 END)
            / NULLIF(SUM(CASE WHEN is_delayed = 0 AND review_score IS NOT NULL THEN 1 ELSE 0 END), 0)
            AS DECIMAL(10, 2))                                                                          AS ontime_bad_rate_pct,
        SUM(CASE WHEN is_bad_review = 1 THEN product_gmv ELSE 0 END)                                    AS bad_gmv
    FROM dw.order_experience_master
    WHERE is_full_month_window = 1
    GROUP BY primary_category_en
),
cat_share AS (
    SELECT
        *,
        CAST(100.0 * bad_gmv / NULLIF(SUM(bad_gmv) OVER (), 0) AS DECIMAL(10, 2))                       AS bad_gmv_share_pct
    FROM cat_agg
)
SELECT *
FROM cat_share
WHERE reviewed_orders >= 1000
ORDER BY bad_gmv DESC;

-- ============================================================================
-- [查询 4] 坏卖家帕累托 80/20（落地 #seller_pareto 本地临时表复用）
-- ============================================================================
DROP TABLE IF EXISTS #seller_pareto;

WITH seller_agg AS (
    SELECT
        primary_seller_id,
        MAX(primary_seller_state)                                                                       AS seller_state,
        COUNT(review_score)                                                                             AS reviewed_orders,
        SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END)                                              AS bad_orders,
        CAST(SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END) * 100.0
            / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))                                         AS bad_review_pct,
        SUM(CASE WHEN is_bad_review = 1 THEN product_gmv ELSE 0 END)                                    AS bad_gmv
    FROM dw.order_experience_master
    WHERE is_full_month_window = 1
      AND primary_seller_id IS NOT NULL
    GROUP BY primary_seller_id
)
SELECT
    *,
    ROW_NUMBER() OVER (ORDER BY bad_orders DESC, bad_gmv DESC)                                          AS seller_rank,
    COUNT(*) OVER ()                                                                                    AS total_sellers,
    CAST(100.0 * SUM(bad_orders) OVER (
        ORDER BY bad_orders DESC, bad_gmv DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) / NULLIF(SUM(bad_orders) OVER (), 0) AS DECIMAL(10, 2))                                           AS cum_bad_orders_pct,
    CAST(100.0 * SUM(bad_gmv) OVER (
        ORDER BY bad_orders DESC, bad_gmv DESC
        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) / NULLIF(SUM(bad_gmv) OVER (), 0) AS DECIMAL(10, 2))                                              AS cum_bad_gmv_pct
INTO #seller_pareto
FROM seller_agg;
GO

-- 4A：Top 15 头部违约卖家明细
SELECT TOP 15 *
FROM #seller_pareto
ORDER BY seller_rank ASC;

-- 4B：帕累托集中度汇总（前 5% = 56.37% | 前 10% = 71.16% | 前 20% = 84.70%）
SELECT
    COUNT(*)                                                                                            AS total_sellers,
    SUM(CASE WHEN seller_rank <= total_sellers * 0.05 THEN 1 ELSE 0 END)                                AS top5pct_seller_cnt,
    CAST(100.0 * SUM(CASE WHEN seller_rank <= total_sellers * 0.05 THEN bad_orders ELSE 0 END)
        / SUM(bad_orders) AS DECIMAL(10, 2))                                                            AS top5pct_bad_orders_share,
    CAST(100.0 * SUM(CASE WHEN seller_rank <= total_sellers * 0.10 THEN bad_orders ELSE 0 END)
        / SUM(bad_orders) AS DECIMAL(10, 2))                                                            AS top10pct_bad_orders_share,
    CAST(100.0 * SUM(CASE WHEN seller_rank <= total_sellers * 0.20 THEN bad_orders ELSE 0 END)
        / SUM(bad_orders) AS DECIMAL(10, 2))                                                            AS top20pct_bad_orders_share
FROM #seller_pareto;

-- ============================================================================
-- [查询 5] 差评对真实自然人复购流失实证（含 LEAD 拆解：裸复购 vs >=7 天真实复购）
-- ============================================================================
WITH user_orders AS (
    SELECT
        customer_unique_id,
        order_purchase_timestamp,
        product_gmv,
        review_score,
        is_bad_review,
        ROW_NUMBER() OVER (
            PARTITION BY customer_unique_id
            ORDER BY order_purchase_timestamp ASC, order_id ASC
        ) AS order_rn,
        LEAD(order_purchase_timestamp) OVER (
            PARTITION BY customer_unique_id
            ORDER BY order_purchase_timestamp ASC, order_id ASC
        ) AS next_order_ts,
        COUNT(*) OVER (PARTITION BY customer_unique_id)                                                 AS total_orders,
        SUM(COALESCE(product_gmv, 0)) OVER (PARTITION BY customer_unique_id)                            AS user_total_gmv
    FROM dw.order_experience_master
    WHERE is_full_month_window = 1
),
user_first AS (
    SELECT
        *,
        CASE
            WHEN review_score IN (1, 2) THEN N'1.首单差评(1-2星)'
            WHEN review_score = 3       THEN N'2.首单中评(3星)'
            ELSE N'3.首单好评(4-5星)'
        END AS first_order_exp_group
    FROM user_orders
    WHERE order_rn = 1
      AND review_score IS NOT NULL
)
SELECT
    first_order_exp_group,
    COUNT(*)                                                                                            AS user_cnt,
    CAST(AVG(CAST(product_gmv AS DECIMAL(12, 2))) AS DECIMAL(10, 2))                                    AS first_order_aov,
    SUM(CASE WHEN total_orders >= 2 THEN 1 ELSE 0 END)                                                  AS repeat_user_cnt,
    CAST(100.0 * SUM(CASE WHEN total_orders >= 2 THEN 1 ELSE 0 END) / COUNT(*) AS DECIMAL(10, 2))       AS raw_repeat_rate_pct,
    -- 剔除 7 天内未收货连单假复购后的真实跨周期复购率（差评组 1.64% vs 好评组 2.06%，相对暴跌 -20.4%！）
    CAST(100.0 * SUM(CASE WHEN next_order_ts IS NOT NULL AND DATEDIFF(DAY, order_purchase_timestamp, next_order_ts) >= 7 THEN 1 ELSE 0 END)
        / COUNT(*) AS DECIMAL(10, 2))                                                                   AS real_repeat_after_7d_pct,
    CAST(100.0 * SUM(CASE WHEN next_order_ts IS NOT NULL AND DATEDIFF(DAY, order_purchase_timestamp, next_order_ts) < 7 THEN 1 ELSE 0 END)
        / COUNT(*) AS DECIMAL(10, 2))                                                                   AS same_week_multi_order_pct,
    CAST(AVG(CAST(user_total_gmv AS DECIMAL(12, 2))) AS DECIMAL(10, 2))                                 AS avg_user_ltv_gmv
FROM user_first
GROUP BY first_order_exp_group
ORDER BY first_order_exp_group ASC;
GO
