# 作品 1 数据字典、口径治理与 0 误差对账留痕（Data Dictionary & Metric Governance）

> **数据库**：`OlistDB`（SQL Server 2025 Express `.\SQLEXPRESS`）  
> **数据来源**：Kaggle 官方 `olistbr/brazilian-ecommerce`（9 张原始 CSV，时间跨度 `2016-09 ~ 2018-10`）  
> **核心分析宽表**：`dw.order_experience_master`（严格锁死 **1 行 = 1 笔 `order_id`**）  
> **立档日期**：2026-12-12（Day 1 口径核验完成）

---

## 一、 原始 9 表入库完整性与粒度体检（已 100% 核平）

| SQL 原始表 | CSV 原始行数 | SQL 入库行数 | 差值 | 真实业务粒度与隐蔽风险发现 |
| :--- | :---: | :---: | :---: | :--- |
| `raw.orders` | 99,441 | 99,441 | 0 | **基准主表**：`order_id` 100% 唯一（0 重复） |
| `raw.order_items` | 112,650 | 112,650 | 0 | **1:N 膨胀源 ①**：覆盖 `98,666` 单（`+13,984` 一单多件；`775` 单无商品明细，多为取消/缺货单） |
| `raw.order_payments` | 103,886 | 103,886 | 0 | **1:N 膨胀源 ②**：覆盖 `99,440` 单（`+4,446` 混合/分拆支付） |
| `raw.order_reviews` | 99,224 | 99,224 | 0 | **隐蔽 1:N 膨胀源 ③**：仅 `98,673` 个唯一 `order_id`（`+551` 重复评价）；且连 `review_id` 本身也仅有 `98,410` 个唯一值（`+814` 一卷绑多单） |
| `raw.customers` | 99,441 | 99,441 | 0 | `customer_id` 1:1 绑订单；真实自然人 **`customer_unique_id = 96,096`**（复购必须用后者！） |
| `raw.products` | 32,951 | 32,951 | 0 | `product_id` 100% 唯一（注：原始表保留官方拼写列名 `product_name_lenght`） |
| `raw.sellers` | 3,095 | 3,095 | 0 | `seller_id` 100% 唯一 |
| `raw.category_translation` | 71 | 71 | 0 | 葡语→英文类目映射字典（少数未覆盖类目用 `COALESCE` 兜底） |
| `raw.geolocation` | 1,000,163 | 1,000,163 | 0 | 巴西邮编经纬度参考表（本体验专题备查） |

---

## 二、 核心业务口径裁定（防面试官质疑的书面依据）

1. **主宽表粒度锁死（1 行 = 1 笔 `order_id`）**：
   - `order_items` 与 `order_payments` 先按 `order_id` 聚合汇总，消除多对多笛卡尔积膨胀；
   - 一单多件时的「主品类 / 主卖家」归属：按本单内 **`price DESC, order_item_id ASC`** 取最高金额商品代表本单，避免低价凑单品干扰品类归因。
2. **同一订单多条评价处理（`ROW_NUMBER` 留最新 1 条而非求平均）**：
   - 排序规则：`PARTITION BY order_id ORDER BY review_creation_date DESC, review_answer_timestamp DESC, review_id DESC`；
   - **业务理由**：① 最新评价代表经历售后/补发闭环后的用户最终真实体感；② 保证星级保持 `1~5` 整数二分类口径（1-2 星为差评）且与挂接的文字评论 100% 一一对应，不出现“3.5 星无法归类、不知保留哪条评论做 AI 打标”的矛盾。
3. **时间分析窗口裁切（20 个完整自然月：`2017-01-01 ~ 2018-08-31`）**：
   - 剔除首尾残月（`2016-09` 仅 4 单、`2016-10` 324 单且缺 `2016-11`、`2016-12` 1 单、`2018-09` 16 单 0 妥投、`2018-10` 4 单），共剔除 `349` 笔（仅占 `0.35%`）；
   - 在宽表中以 `is_full_month_window = 1` 标识，共 **`99,092` 笔完整窗口订单**，防止首尾极小样本造成趋势图剧烈畸变。
4. **履约延迟双口径护栏**：
   - **履约天数与延迟分桶**仅对 `order_status = 'delivered' AND order_delivered_customer_date IS NOT NULL` 计算（排除 `8` 笔缺失送达日的已妥投脏单及取消/在途单）；
   - `delay_days` 按自然日计算：`DATEDIFF(DAY, CAST(order_estimated_delivery_date AS DATE), CAST(order_delivered_customer_date AS DATE))`，`> 0` 记为超期延迟；
   - 未妥投/取消单在 `delay_bucket` 单独标为 `0.未妥投/无送达日`，保留在全盘体验分与差评统计中（因“未收到货/取消”本身会产生 `77.80%` 极高差评率）。

---

## 三、 宽表建表 0 误差对账留痕（Reconciliation Proof）

| 核对维度 | 原始表基准值（Source of Truth） | 宽表 `dw.order_experience_master` | 误差 | 状态 |
| :--- | :---: | :---: | :---: | :---: |
| 订单总行数 / 唯一 `order_id` | `99,441`（`raw.orders`） | `99,441` / `99,441` | `0` | ✅ 通过 |
| 纯商品总 GMV（`product_gmv`） | `13,591,643.70`（`raw.order_items`） | `13,591,643.70` | `0.00` | ✅ 通过 |
| 总运费（`freight_value`） | `2,251,909.54`（`raw.order_items`） | `2,251,909.54` | `0.00` | ✅ 通过 |
| 实付总额（`payment_total`） | `16,008,872.12`（`raw.order_payments`） | `16,008,872.12` | `0.00` | ✅ 通过 |

---

## 四、 核心指标定义与 Day 1 基准大盘锚点（`2017-01 ~ 2018-08`）

| 指标名称 | 精确计算口径 | Day 1 基准锚点值 |
| :--- | :--- | :---: |
| 完整窗口有效订单数 | `COUNT(*)` (`is_full_month_window = 1`) | **`99,092`** |
| 有效评价订单数 | `COUNT(review_score)`（评价覆盖率 `99.23%`） | **`98,330`** |
| 全盘平均体验分 | `AVG(CAST(review_score AS DECIMAL(10,4)))` | **`4.09`** / 5.00 |
| 1-2 星差评率 | `100.0 * SUM(is_bad_review) / COUNT(review_score)` | **`14.63%`** |
| 全盘纯商品 GMV | `SUM(product_gmv)`（雷亚尔 BRL） | **`13,541,712.78`** |
| 受 1-2 星差评波及 GMV | `SUM(CASE WHEN is_bad_review = 1 THEN product_gmv ELSE 0 END)` | **`2,236,146.88`**（占大盘 `16.51%`） |
| Day 2 AI 全量打标目标池 | `is_full_month_window = 1 AND is_bad_review = 1 AND has_review_text = 1` | **`10,841`** 笔带文字葡语差评 |

### Day 1 初探两大核弹业务发现（供 Day 2 深度归因与 AI 打标衔接）
1. **延迟 4 天为口碑雪崩拐点**：准时单差评率仅 `9.25%`（均分 `4.29`）→ 延迟 `1-3` 天升至 `32.14%`（均分 `3.29`，黄金挽回窗）→ 跨过 **`4-7` 天瞬间翻倍至 `67.62%`**（均分 `2.10`）→ `8-14` 天高达 **`80.15%`**（均分 `1.67`）。
2. **准时单暗藏 59.85% 的受损 GMV（立项 AI 全量文字差评挖掘的铁证！）**：准时送达订单虽然差评率仅 `9.25%`，但基数庞大（89,672 单），产生了 **`1,338,384.35`** 雷亚尔受差评波及 GMV（占全盘受损 GMV 的 **`59.85%`**！）。单靠结构化物流字段无法识别这近 6 成“准时却依然怒打差评”的真正痛点，必须引入 Day 2 全量 AI 葡语差评文本分类拆出商家/商品/售后责任！
