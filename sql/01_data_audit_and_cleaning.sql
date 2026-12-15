/*
===============================================================================
01_data_audit_and_cleaning.sql
项目：作品 1《电商平台体验分滑坡与 1-2 星差评专项治理》（OlistDB）
作者：学习者亲手主导编写（Day 1｜2026-12-12）
目标：
  1. 解决多表 1:N 扇出膨胀（Fan-out），通过 5 层 CTE 将 7 张核心表压平为严格
     「1 行 = 1 笔 order_id（订单粒度）」的干净物理分析宽表 dw.order_experience_master；
  2. 固化业务口径：20 个完整自然月窗口（2017-01 ~ 2018-08）、仅妥投有送达日订单
     参与履约延迟计算、同单重复评价取最新一条保证星级与文字评论一致；
  3. 建表后执行 3 条 0 误差对账断言与初始延迟悬崖体检。
===============================================================================
*/
USE OlistDB;
GO

DROP TABLE IF EXISTS dw.order_experience_master;

-- CTE 1：商品明细按 order_id 聚合汇总（防 1:N 扇出膨胀）
WITH item_agg AS (
    SELECT
        order_id,
        COUNT(order_id)                                           AS item_count,
        SUM(price)                                                AS product_gmv,
        SUM(freight_value)                                        AS freight_value,
        COALESCE(SUM(price), 0) + COALESCE(SUM(freight_value), 0) AS order_total_value
    FROM raw.order_items
    GROUP BY order_id
),
-- CTE 2：按单笔订单内最高商品金额取代表商品，归属主品类与主卖家（防 1:N 膨胀）
primary_item AS (
    SELECT
        i.order_id,
        COALESCE(t.product_category_name_english, p.product_category_name, N'unknown') AS primary_category_en,
        i.seller_id                                                                    AS primary_seller_id,
        s.seller_state                                                                 AS primary_seller_state,
        ROW_NUMBER() OVER (
            PARTITION BY i.order_id
            ORDER BY i.price DESC, i.order_item_id ASC
        ) AS rn
    FROM raw.order_items AS i
    LEFT JOIN raw.products AS p
        ON i.product_id = p.product_id
    LEFT JOIN raw.category_translation AS t
        ON p.product_category_name = t.product_category_name
    LEFT JOIN raw.sellers AS s
        ON i.seller_id = s.seller_id
),
-- CTE 3：支付明细按 order_id 聚合汇总（防混合/分拆支付 1:N 膨胀）
payment_agg AS (
    SELECT
        order_id,
        SUM(payment_value) AS payment_total,
        COUNT(*)           AS payment_cnt
    FROM raw.order_payments
    GROUP BY order_id
),
-- CTE 4：评价表按 order_id 去重留最新 1 条（排除 551 条重复评价隐蔽膨胀）
review_dedup AS (
    SELECT
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY review_creation_date DESC, review_answer_timestamp DESC, review_id DESC
        ) AS rn,
        order_id,
        review_id,
        review_score,
        review_comment_title,
        review_comment_message
    FROM raw.order_reviews
),
-- CTE 5：订单主骨架与衍生基础指标层
base AS (
    SELECT
        o.order_id,
        o.customer_id,
        c.customer_unique_id,
        c.customer_state,
        c.customer_city,
        o.order_status,
        o.order_purchase_timestamp,
        FORMAT(o.order_purchase_timestamp, 'yyyy-MM')               AS order_month,
        CAST(DATETRUNC(month, o.order_purchase_timestamp) AS DATE)  AS order_month_date,
        CASE
            WHEN o.order_purchase_timestamp >= '2017-01-01'
             AND o.order_purchase_timestamp <  '2018-09-01' THEN 1
            ELSE 0
        END                                                         AS is_full_month_window,
        ia.item_count,
        ia.product_gmv,
        ia.freight_value,
        ia.order_total_value,
        pi.primary_category_en,
        pi.primary_seller_id,
        pi.primary_seller_state,
        CASE
            WHEN c.customer_state IS NOT NULL AND pi.primary_seller_state IS NOT NULL
            THEN CASE WHEN c.customer_state <> pi.primary_seller_state THEN 1 ELSE 0 END
            ELSE NULL
        END                                                         AS is_cross_state,
        pa.payment_total,
        pa.payment_cnt,
        rd.review_id,
        rd.review_score,
        CASE
            WHEN rd.review_score IN (1, 2)    THEN 1
            WHEN rd.review_score IN (3, 4, 5) THEN 0
            ELSE NULL
        END                                                         AS is_bad_review,
        CASE
            WHEN NULLIF(LTRIM(RTRIM(rd.review_comment_title)), N'') IS NOT NULL
              OR NULLIF(LTRIM(RTRIM(rd.review_comment_message)), N'') IS NOT NULL THEN 1
            ELSE 0
        END                                                         AS has_review_text,
        rd.review_comment_title,
        rd.review_comment_message,
        -- 仅针对已妥投且送达时间非空的订单计算履约与延迟天数
        CASE
            WHEN o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL
            THEN DATEDIFF(DAY, o.order_purchase_timestamp, o.order_delivered_customer_date)
            ELSE NULL
        END                                                         AS actual_delivery_days,
        CASE
            WHEN o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL
            THEN DATEDIFF(DAY, o.order_purchase_timestamp, o.order_estimated_delivery_date)
            ELSE NULL
        END                                                         AS promised_delivery_days,
        CASE
            WHEN o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL
            THEN DATEDIFF(DAY, CAST(o.order_estimated_delivery_date AS DATE), CAST(o.order_delivered_customer_date AS DATE))
            ELSE NULL
        END                                                         AS delay_days
    FROM raw.orders AS o
    LEFT JOIN raw.customers AS c
        ON o.customer_id = c.customer_id
    LEFT JOIN item_agg AS ia
        ON o.order_id = ia.order_id
    LEFT JOIN primary_item AS pi
        ON o.order_id = pi.order_id AND pi.rn = 1
    LEFT JOIN payment_agg AS pa
        ON o.order_id = pa.order_id
    LEFT JOIN review_dedup AS rd
        ON o.order_id = rd.order_id AND rd.rn = 1
)
SELECT
    b.*,
    CASE
        WHEN b.delay_days IS NULL THEN NULL
        WHEN b.delay_days > 0     THEN 1
        ELSE 0
    END AS is_delayed,
    CASE
        WHEN b.delay_days IS NULL         THEN N'0.未妥投/无送达日'
        WHEN b.delay_days <= 0            THEN N'1.提前或准时'
        WHEN b.delay_days BETWEEN 1 AND 3 THEN N'2.延迟1-3天'
        WHEN b.delay_days BETWEEN 4 AND 7 THEN N'3.延迟4-7天'
        WHEN b.delay_days BETWEEN 8 AND 14 THEN N'4.延迟8-14天'
        ELSE N'5.延迟15天+'
    END AS delay_bucket
INTO dw.order_experience_master
FROM base AS b;
GO

-- ============================================================================
-- 建表后 0 误差对账断言与初探验收（Day 1 已全部 0 误差核平）
-- ============================================================================

-- [验收 1] 全局粒度与三表金额 0 膨胀断言
-- 预期：99441 | 99441 | 13591643.70 | 2251909.54 | 16008872.12
SELECT
    COUNT(*)                 AS total_rows,
    COUNT(DISTINCT order_id) AS distinct_orders,
    SUM(product_gmv)         AS total_product_gmv,
    SUM(freight_value)       AS total_freight_value,
    SUM(payment_total)       AS total_payment_value
FROM dw.order_experience_master;

-- [验收 2] 完整自然月内「1-2 星且带文字葡语差评」精确任务基数（预期：10841）
SELECT COUNT(*) AS ai_target_bad_reviews
FROM dw.order_experience_master
WHERE is_full_month_window = 1
  AND is_bad_review = 1
  AND has_review_text = 1;

-- [验收 3] 完整自然月内按延迟分桶看口碑悬崖与受差评波及 GMV
SELECT
    delay_bucket,
    COUNT(*) AS order_cnt,
    CAST(AVG(CAST(review_score AS DECIMAL(10, 4))) AS DECIMAL(10, 2)) AS avg_review_score,
    CAST(100.0 * SUM(CASE WHEN is_bad_review = 1 THEN 1 ELSE 0 END)
        / NULLIF(COUNT(review_score), 0) AS DECIMAL(10, 2))           AS bad_review_rate_pct,
    SUM(CASE WHEN is_bad_review = 1 THEN product_gmv ELSE 0 END)      AS bad_review_affected_gmv
FROM dw.order_experience_master
WHERE is_full_month_window = 1
GROUP BY delay_bucket
ORDER BY delay_bucket ASC;
GO
