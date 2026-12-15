# 电商平台体验分滑坡与 1-2 星差评专项治理（Olist BA & 体验分析作品集）

> **角色定位**：电商平台用户运营 / 体验分析（兼容商业分析 BA & 业务数分）  
> **核心技术栈**：`SQL Server (T-SQL)` · `Python (并发 AI 批处理 & 数据校验)` · `DeepSeek API (Prompt 工程与质检)` · `Tableau Public`  
> **数据规模**：Olist 官方真实 9 表交易数据（`155 万+` 原始行 / 20 个完整自然月 `99,092` 笔订单 / `10,841` 条全量带文字 1-2 星葡语差评）

---

## 🔗 在线成果直达（一键体验）

- 🌐 **在线作品集主页（Showcase，含 35 条真实双语差评抽屉 & 一键导出 PDF）**：[https://xiazhengyu109-sudo.github.io/olist-experience-governance/](https://xiazhengyu109-sudo.github.io/olist-experience-governance/)
- 📊 **Tableau Public 实时交互看板 — Page 1（体验分异动与大盘经营驾驶舱）**：[点击体验在线联动版](https://public.tableau.com/views/page2_17973072047660/P1__2?:language=en-US&publish=yes&:sid=&:redirect=auth&:display_count=n&:origin=viz_share_link)
- 🤖 **Tableau Public 实时交互看板 — Page 2（AI 全量差评归因与受损客群治理）**：[点击体验在线联动版](https://public.tableau.com/views/page2_17973072047660/P2_AI?:language=en-US&publish=yes&:sid=&:redirect=auth&:display_count=n&:origin=viz_share_link)
- 📄 **完整高管级商业诊断复盘报告**：[docs/02_executive_diagnosis_report.md](docs/02_executive_diagnosis_report.md)

---

## 📌 一句话项目核心战果（Executive Summary）

针对平台在 `2017-11`（黑五）与 `2018-02~03` 爆发的体验分断崖滑坡（谷底 `3.75` 分、差评率翻倍至 `22.80%`、全盘 **`223.61 万` BRL** 商品 GMV 受 1-2 星差评波及），完成**「多表防膨胀建模 → 同分母异动归因 → 全量 `10,841` 条葡语差评 AI 分类与 50 条盲抽质检 → 受损客群分层召回与灰度 AB 设计」**端到端闭环：

| 诊断维度 | 核心量化发现（SQL ↔ Tableau ↔ Showcase 0 误差核平） | 业务决策价值 |
| :--- | :--- | :--- |
| **1. 口径治理与防膨胀** | 揪出 `order_reviews` 一单多评（`+551`）及 `review_id` 不唯一（`+814`）、自然人须看 `customer_unique_id` 等 5 颗真实脏雷；5 层 CTE 建主宽表三表对账 **`0.00` 误差** | 杜绝多表 1:N 扇出膨胀（Fan-out）静默虚增 GMV 与差评数 |
| **2. 滑坡归因 & 4 天生死线** | `2018-03` 差评暴涨的 **`94.2%～97.7%`** 由物流延迟贡献；延迟 1-3 天差评 `32.14%`（黄金挽回窗），跨过 **4 天雪崩至 `67.62%`**；并用 `2018-08`（延迟均超期腰斩至 `4.42` 天、均分稳居 `4.26`）交叉印证 | 精准锚定“延迟第 3 天主动安抚 + 死守 4 天履约红线”防线 |
| **3. AI 颠覆性归因 & 96% 质检** | 准时单暗藏 **`59.85%`（`133.84 万`）**受损 GMV；DeepSeek 全量分类 `10,841` 条葡语差评（50 条盲抽准确率 **`96.0%`**）颠覆刻板印象——**商家/商品质量侧（`48.04%` 受损 GMV，发错/漏发独占 `30.54%`）反超物流侧（`41.51%`）**，另揪出 **`762` 单**准时虚假签收漏洞 | 避免盲目只治物流而漏掉近半壁江山的商家错漏发与品控出血口 |
| **4. 靶向重灾区 & 真实复购** | **RJ 里约**独占 `18.02%` 受损 GMV；**`office_furniture`** 准时单差评高达 `18.21%`（AI 实锤 60.9% 为少件/破损）；前 **5%（153 家）**坏卖家造 **`56.37%`** 差评；`LEAD()` 剔除 7 天内连单假复购后证实真实跨周期复购暴跌 **`-20.4%`**（`2.06%→1.64%`） | 抓大放小：仅整治 5% 卖家 + 1 个核心州 + 1 个剧毒品类即切中半盘 |
| **5. 分层召回 ROI & AB 护栏** | 按客观 **`P75 = 170` BRL** 切出 **P0 高价值可挽回池（`16.58%` 差评单 / `2,374` 人锁死 `44.81%` = `100.19 万` BRL 受损 GMV）**；扣除自然复购虹吸损耗后发券净 GMV ROI **`12.4～14.1:1`**（15% 佣金净毛利 ROI **`1.86～2.12`**），配防刷 1 星护栏 AB 实验 | 用最小预算撬动百万级高客单金主池，兼顾 ROI 与防羊毛黑产 |

---

## 🖼️ 双页 Tableau 商业看板预览

### Page 1｜体验分异动监控与大盘经营驾驶舱
![Page 1 体验分异动与经营总览](docs/page1_overview.png)

### Page 2｜AI 全量差评归因与受损客群分层治理
![Page 2 AI 差评归因与客群治理](docs/page2_ai_attribution.png)

---

## 🗂️ 仓库工程目录结构

```text
portfolio_01_ecommerce_ba/
├── index.html                                    # 在线作品集 Showcase 主页（支持交互原声筛选 + 一键打印精排 PDF）
├── README.md                                     # 项目总览门面
├── sql/
│   ├── 00_raw_9table_quick_audit.sql             # 原始 9 表主键唯一性、脏时间与时间窗自动体检
│   ├── 01_data_audit_and_cleaning.sql            # 5 层 CTE + CTAS 订单粒度无膨胀主宽表与三表 0 误差断言
│   ├── 02_experience_attribution_and_rfm.sql     # 5 段深度归因（异动三拆解、RJ 重灾区、品类、卖家帕累托、LEAD 复购）
│   └── 03_export_tableau_views.sql               # Tableau 专用 3 张无膨胀宽表视图（含 P75 客群分层）
├── scripts/
│   ├── 00_import_olist_to_sqlserver.py           # Olist 9 表 UTF-16LE 无损一键入库与 0 误差行数对账
│   ├── 02_ai_classify_bad_reviews.py             # DeepSeek API 并发断点续传打标脚本（Prompt v2 防特征泄露）
│   ├── 03_export_tableau_csvs.py                 # 一键导出干净宽表 CSV 并执行 7 项核心 KPI 断言
│   └── 04_build_showcase_data.py                 # 单一数据源程序化生成 Showcase JSON 与 35 条真实双语案例
├── docs/
│   ├── 01_data_dictionary_and_metrics.md         # 9 表数据字典、口径裁定依据与 0 误差对账留痕
│   ├── 01b_ai_qa_audit_report.md                 # AI 打标工程账单、Prompt v1→v2 排雷与 50 条盲抽 96.0% 质检报告
│   ├── 02_executive_diagnosis_report.md          # 完整高管级 BA 商业诊断复盘报告
│   ├── 00_ba_methodology_notes.md                # 4 大实战方法论沉淀（防膨胀/结构归因/AI 质检/Sizing & AB）
│   ├── Olist_Experience_Governance_Dashboard.twb # Tableau Public 双页看板源文件
│   ├── page1_overview.png / page2_ai_attribution.png
│   └── showcase_data.json / showcase_data.js     # Showcase 唯一校验数据源
└── data/
    └── qa/
        ├── ai_20_test_preview.csv                # 20 条 Prompt 迭代试跑审核原件
        └── ai_50_sample_audit.csv                # 50 条随机分层人工盲抽质检完整底稿（48/50 = 96.0%）
```

> **数据复现说明**：原始数据集来自 Kaggle 官方 [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)（因单表超 60MB 已在 `.gitignore` 中排除），下载至 `data/raw/` 后依次运行 `scripts/00` → `sql/01` → `scripts/02` → `scripts/03` 即可 100% 复现全部数据库表与指标。
