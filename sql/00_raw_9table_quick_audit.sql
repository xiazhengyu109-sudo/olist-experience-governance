/*
===============================================================================
00_raw_9table_quick_audit.sql
作用：Olist 9 表入库后的自动化「数据体检报告」（仅做只读探查，不改数据）
检查项：
  1. 9 表主键唯一性体检（揪出隐蔽 1:N 扇出膨胀风险）
  2. raw.orders 订单状态分布 & 缺妥投时间 / 时间倒挂脏数据核查
  3. 评价覆盖率 & 1-2 星差评（含带文字葡语评论）精确规模
  4. 按月订单数与体验分全时间轴分布（识别首尾残月与 2018 Q1 滑坡异动窗口）
===============================================================================
*/
USE OlistDB;
GO

SET NOCOUNT ON;

PRINT '=== [1] 9 表主键/粒度唯一性体检 ===';
SELECT 'raw.orders (order_id)'                 AS table_check, COUNT(*) AS total_rows, COUNT(DISTINCT order_id) AS distinct_key, COUNT(*) - COUNT(DISTINCT order_id) AS dup_rows FROM raw.orders
UNION ALL
SELECT 'raw.order_items (order_id)',           COUNT(*), COUNT(DISTINCT order_id), COUNT(*) - COUNT(DISTINCT order_id) FROM raw.order_items
UNION ALL
SELECT 'raw.order_payments (order_id)',        COUNT(*), COUNT(DISTINCT order_id), COUNT(*) - COUNT(DISTINCT order_id) FROM raw.order_payments
UNION ALL
SELECT 'raw.order_reviews (order_id)',         COUNT(*), COUNT(DISTINCT order_id), COUNT(*) - COUNT(DISTINCT order_id) FROM raw.order_reviews
UNION ALL
SELECT 'raw.order_reviews (review_id)',        COUNT(*), COUNT(DISTINCT review_id), COUNT(*) - COUNT(DISTINCT review_id) FROM raw.order_reviews
UNION ALL
SELECT 'raw.customers (customer_id)',          COUNT(*), COUNT(DISTINCT customer_id), COUNT(*) - COUNT(DISTINCT customer_id) FROM raw.customers
UNION ALL
SELECT 'raw.customers (customer_unique_id)',   COUNT(*), COUNT(DISTINCT customer_unique_id), COUNT(*) - COUNT(DISTINCT customer_unique_id) FROM raw.customers
UNION ALL
SELECT 'raw.products (product_id)',            COUNT(*), COUNT(DISTINCT product_id), COUNT(*) - COUNT(DISTINCT product_id) FROM raw.products
UNION ALL
SELECT 'raw.sellers (seller_id)',              COUNT(*), COUNT(DISTINCT seller_id), COUNT(*) - COUNT(DISTINCT seller_id) FROM raw.sellers;

PRINT '=== [2] 订单状态分布与异常时间脏数据体检 ===';
SELECT
    order_status,
    COUNT(*) AS order_cnt,
    SUM(CASE WHEN order_delivered_customer_date IS NULL THEN 1 ELSE 0 END) AS null_delivered_dt,
    SUM(CASE WHEN order_delivered_customer_date < order_purchase_timestamp THEN 1 ELSE 0 END) AS delivered_before_purchase,
    SUM(CASE WHEN order_delivered_customer_date < order_delivered_carrier_date THEN 1 ELSE 0 END) AS delivered_before_carrier
FROM raw.orders
GROUP BY order_status
ORDER BY order_cnt DESC;

PRINT '=== [3] 评价分布与 1-2 星带文字葡语差评精确规模 ===';
SELECT
    review_score,
    COUNT(*) AS review_cnt,
    SUM(CASE WHEN NULLIF(LTRIM(RTRIM(review_comment_message)), N'') IS NOT NULL THEN 1 ELSE 0 END) AS with_text_cnt,
    SUM(CASE WHEN NULLIF(LTRIM(RTRIM(review_comment_title)), N'') IS NOT NULL
               OR NULLIF(LTRIM(RTRIM(review_comment_message)), N'') IS NOT NULL THEN 1 ELSE 0 END) AS with_title_or_msg_cnt
FROM raw.order_reviews
GROUP BY review_score
ORDER BY review_score;

PRINT '=== [4] 全时间轴月度订单与体验分初探（识别首尾残月与 2018 Q1 异动） ===';
WITH rev_one AS (
    SELECT
        order_id,
        review_score,
        ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY review_creation_date DESC, review_answer_timestamp DESC) AS rn
    FROM raw.order_reviews
)
SELECT
    FORMAT(o.order_purchase_timestamp, 'yyyy-MM') AS order_month,
    COUNT(*) AS total_orders,
    SUM(CASE WHEN o.order_status = 'delivered' THEN 1 ELSE 0 END) AS delivered_orders,
    CAST(AVG(CAST(r.review_score AS DECIMAL(10, 4))) AS DECIMAL(10, 2)) AS avg_score,
    CAST(100.0 * SUM(CASE WHEN r.review_score IN (1, 2) THEN 1 ELSE 0 END) / NULLIF(COUNT(r.review_score), 0) AS DECIMAL(10, 2)) AS bad_review_pct,
    CAST(100.0 * SUM(CASE WHEN o.order_status = 'delivered' AND o.order_delivered_customer_date > o.order_estimated_delivery_date THEN 1 ELSE 0 END)
        / NULLIF(SUM(CASE WHEN o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL THEN 1 ELSE 0 END), 0) AS DECIMAL(10, 2)) AS delay_rate_pct
FROM raw.orders o
LEFT JOIN rev_one r ON o.order_id = r.order_id AND r.rn = 1
GROUP BY FORMAT(o.order_purchase_timestamp, 'yyyy-MM')
ORDER BY order_month;

PRINT '=== [5] 商品明细原表 GMV 基准对账值 ===';
SELECT
    COUNT(*) AS item_rows,
    COUNT(DISTINCT order_id) AS orders_with_items,
    SUM(price) AS raw_total_product_gmv,
    SUM(freight_value) AS raw_total_freight,
    SUM(price + freight_value) AS raw_total_gmv_with_freight
FROM raw.order_items;
GO
