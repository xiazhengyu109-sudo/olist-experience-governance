r"""
02_ai_classify_bad_reviews.py
项目：作品 1《电商平台体验分滑坡与 1-2 星差评专项治理》（OlistDB）
功能：调用 DeepSeek API（OpenAI 兼容接口）对全部 10,841 条 1-2 星带文字葡语差评进行
      MECE 7 类结构化痛点打标 + 中文直译 + 15 字摘要，支持：
      - --mode export : 从 OlistDB.dw.order_experience_master 无损导出 10,841 条输入集
      - --mode test   : 分层抽取 20 条样本试跑，打印对照表供人工验收 Prompt 边界
      - --mode full   : 并发批量跑完全量（自动断点续传 + 重试 + 实时 Token 与花费核算）
      - --mode load   : 一键回写 SQL Server 表 dw.review_ai_tags + 生成 50 条分层盲抽质检表

安全规范：API Key 仅从环境变量 DEEPSEEK_API_KEY 读取，严禁写死在代码或推入 Git 仓库。
运行示例（PowerShell）：
  $env:DEEPSEEK_API_KEY = "sk-你的真实Key"
  python portfolio_01_ecommerce_ba\scripts\02_ai_classify_bad_reviews.py --mode test
  python portfolio_01_ecommerce_ba\scripts\02_ai_classify_bad_reviews.py --mode full --workers 20
  python portfolio_01_ecommerce_ba\scripts\02_ai_classify_bad_reviews.py --mode load
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

SERVER = r".\SQLEXPRESS"
DATABASE = "OlistDB"
BASE_DIR = Path(__file__).resolve().parent.parent
QA_DIR = BASE_DIR / "data" / "qa"
QA_DIR.mkdir(parents=True, exist_ok=True)

INPUT_CSV = QA_DIR / "bad_reviews_input.csv"
PROGRESS_JSONL = QA_DIR / "ai_tags_progress.jsonl"
TEST_OUTPUT_CSV = QA_DIR / "ai_20_test_preview.csv"
FINAL_TAGS_CSV = QA_DIR / "ai_tags_full_results.csv"
AUDIT_50_CSV = QA_DIR / "ai_50_sample_audit.csv"

DEFAULT_BASE_URL = "https://api.deepseek.com/v1/chat/completions"
DEFAULT_MODEL = "deepseek-chat"

# MECE 7 类一级标签及其业务责任方映射（白名单强制校验）
VALID_TAGS: dict[str, tuple[str, str]] = {
    "LOGISTICS_DELAY": ("物流超期/配送太慢", "物流侧"),
    "NOT_DELIVERED_OR_LOST": ("未收到货/在途催货/丢件", "物流/履约侧"),
    "WRONG_OR_MISSING_ITEM": ("发错货/少发漏发", "商家侧"),
    "DEFECTIVE_OR_DAMAGED": ("商品破损/质量次品", "商品/质检侧"),
    "NOT_AS_DESCRIBED": ("货不对板/描述不符", "商品/商家侧"),
    "SERVICE_OR_REFUND_ISSUE": ("客服失联/售后退款难", "平台/售后侧"),
    "OTHER_OR_UNCLEAR": ("纯情绪宣泄/运费/其他", "其他/未知"),
}

# 固定 System Prompt v2（经 20 条试跑迭代：移除结构化履约字段防特征泄露，精简文本提速降本）
SYSTEM_PROMPT = """你是资深巴西电商体验分析师，精通葡萄牙语和中文。
仅根据买家留下的 1-2 星差评标题与正文，严格输出如下 JSON（不要脑补原文未提及的信息）：
{"primary_tag":"7选1枚举","zh_translation":"忠实简体中文直译(<=80字)","zh_summary":"核心痛点摘要(<=15字)","severity":1或2或3}

【7 类 MECE 枚举】：
1. LOGISTICS_DELAY：明确抱怨物流慢、发货慢、超出承诺时效（如 atraso/demorou/prazo）。
2. NOT_DELIVERED_OR_LOST：明确说没收到货、还在等货、显示签收却未收到、丢件、无货被取消未发（如 não recebi/não chegou/aguardo）。
3. WRONG_OR_MISSING_ITEM：发错商品/颜色/尺码，或买多件少发漏发配件（veio errado/faltando/incompleto）。
4. DEFECTIVE_OR_DAMAGED：商品破损、故障、次品、开箱即坏、包装损毁（quebrado/defeito/não funciona）。
5. NOT_AS_DESCRIBED：货不对板、尺寸材质外观与页面图文不符、疑似假货（diferente da foto/falsificado）。
6. SERVICE_OR_REFUND_ISSUE：核心痛点是联系不上卖家/平台、无法取消、退换货或退款困难。
7. OTHER_OR_UNCLEAR：仅简短情绪宣泄（如 péssimo/não recomendo 无具体事由）、仅抱怨运费贵、或好评打错星无法判因。

【消解规则】：有具体业务问题(1-6)绝不选7；没收到货优先归2；severity 1一般/2强烈/3愤怒要求退款投诉。只返回合法 JSON。"""


def run_sql(sql: str) -> str:
    cmd = [
        "sqlcmd",
        "-S",
        SERVER,
        "-d",
        DATABASE,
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
        raise RuntimeError(f"sqlcmd error:\n{res.stdout}\n{res.stderr}")
    return res.stdout.strip()


def export_input_reviews() -> pd.DataFrame:
    """用 bcp -w UTF-16LE 从 OlistDB 无损导出全部 10,841 条带文字 1-2 星差评。"""
    print("[Export] 正在从 dw.order_experience_master 无损导出 1-2 星带文字差评池...")
    query = (
        "SELECT order_id, ISNULL(review_id, ''), CAST(review_score AS VARCHAR(5)), "
        "order_month, ISNULL(CAST(is_delayed AS VARCHAR(5)), 'NULL'), "
        "ISNULL(CAST(delay_days AS VARCHAR(10)), 'NULL'), "
        "ISNULL(primary_category_en, 'unknown'), "
        "ISNULL(CAST(product_gmv AS VARCHAR(20)), '0'), "
        "ISNULL(REPLACE(REPLACE(REPLACE(review_comment_title, CHAR(13), ' '), CHAR(10), ' '), CHAR(9), ' '), N''), "
        "ISNULL(REPLACE(REPLACE(REPLACE(review_comment_message, CHAR(13), ' '), CHAR(10), ' '), CHAR(9), ' '), N'') "
        "FROM OlistDB.dw.order_experience_master "
        "WHERE is_full_month_window = 1 AND is_bad_review = 1 AND has_review_text = 1 "
        "ORDER BY order_purchase_timestamp ASC, order_id ASC"
    )
    cols = [
        "order_id",
        "review_id",
        "review_score",
        "order_month",
        "is_delayed",
        "delay_days",
        "primary_category_en",
        "product_gmv",
        "review_comment_title",
        "review_comment_message",
    ]
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_tsv = Path(tmp_dir) / "bad_reviews_raw.tsv"
        cmd = [
            "bcp",
            query,
            "queryout",
            str(tmp_tsv),
            "-S",
            SERVER,
            "-T",
            "-u",
            "-w",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            raise RuntimeError(f"bcp queryout 失败:\n{res.stdout}\n{res.stderr}")

        raw_text = tmp_tsv.read_bytes().decode("utf-16-le")
        rows = []
        for line in raw_text.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) < len(cols):
                parts += [""] * (len(cols) - len(parts))
            rows.append(parts[: len(cols)])

    df = pd.DataFrame(rows, columns=cols)
    df.to_csv(INPUT_CSV, index=False, encoding="utf-8-sig")
    print(f"[Export] 导出完成！共 {len(df):,} 条记录 -> {INPUT_CSV}")
    return df


def build_user_prompt(row: dict) -> str:
    """v2 修复：严禁传入 is_delayed/delay_days 结构化字段，彻底杜绝特征泄露，保证纯文本独立归类。"""
    title = str(row.get("review_comment_title", "")).strip()
    msg = str(row.get("review_comment_message", "")).strip()
    score = row.get("review_score", "")
    return (
        f"星级: {score}星\n"
        f"标题: {title if title else '(无)'}\n"
        f"正文: {msg if msg else '(无)'}"
    )


def call_deepseek_once(
    api_key: str,
    base_url: str,
    model: str,
    row: dict,
    max_retries: int = 5,
) -> dict:
    payload = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 220,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(row)},
        ],
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }

    last_err = ""
    for attempt in range(max_retries):
        req = urllib.request.Request(base_url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content)

            tag = str(parsed.get("primary_tag", "OTHER_OR_UNCLEAR")).strip().upper()
            if tag not in VALID_TAGS:
                tag = "OTHER_OR_UNCLEAR"
            tag_cn, owner = VALID_TAGS[tag]

            zh_trans = str(parsed.get("zh_translation", "")).replace("\r", " ").replace("\n", " ").replace("\t", " ").strip()[:180]
            zh_sum = str(parsed.get("zh_summary", "")).replace("\r", " ").replace("\n", " ").replace("\t", " ").strip()[:50]
            try:
                sev = int(parsed.get("severity", 2))
                sev = sev if sev in (1, 2, 3) else 2
            except Exception:
                sev = 2

            usage = body.get("usage", {})
            return {
                "order_id": row["order_id"],
                "review_id": row["review_id"],
                "primary_tag": tag,
                "primary_tag_cn": tag_cn,
                "responsibility_owner": owner,
                "zh_translation": zh_trans,
                "zh_summary": zh_sum,
                "severity": sev,
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "cache_hit_tokens": int(usage.get("prompt_cache_hit_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "status": "OK",
            }
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")[:300]
            last_err = f"HTTP {e.code}: {err_body}"
            if e.code in (401, 402, 403):
                raise RuntimeError(f"API 鉴权或余额错误（立即停止避免无效重试）: {last_err}") from e
            time.sleep(min(2 ** attempt + random.uniform(0.2, 1.0), 20))
        except Exception as e:
            last_err = str(e)
            time.sleep(min(2 ** attempt + random.uniform(0.2, 1.0), 15))

    return {
        "order_id": row["order_id"],
        "review_id": row["review_id"],
        "primary_tag": "OTHER_OR_UNCLEAR",
        "primary_tag_cn": VALID_TAGS["OTHER_OR_UNCLEAR"][0],
        "responsibility_owner": VALID_TAGS["OTHER_OR_UNCLEAR"][1],
        "zh_translation": "",
        "zh_summary": "API异常兜底",
        "severity": 2,
        "prompt_tokens": 0,
        "cache_hit_tokens": 0,
        "completion_tokens": 0,
        "status": f"FAIL:{last_err[:120]}",
    }


def load_done_ids() -> set[str]:
    done = set()
    if not PROGRESS_JSONL.exists():
        return done
    with open(PROGRESS_JSONL, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if obj.get("status") == "OK":
                    done.add(obj["order_id"])
            except Exception:
                continue
    return done


def estimate_cost_cny(prompt_tokens: int, cache_hit_tokens: int, completion_tokens: int) -> float:
    """按 DeepSeek 官方深V3参考价估算人民币成本（缓存命中 ¥0.5/M，未命中 ¥2/M，输出 ¥8/M 保守高估上限）。"""
    cache_miss = max(prompt_tokens - cache_hit_tokens, 0)
    return (cache_hit_tokens * 0.5 + cache_miss * 2.0 + completion_tokens * 8.0) / 1_000_000.0


def run_test_mode(api_key: str, base_url: str, model: str, workers: int) -> None:
    df = export_input_reviews() if not INPUT_CSV.exists() else pd.read_csv(INPUT_CSV, dtype=str, keep_default_na=False)
    # 分层抽取 20 条样本：8 条准时单 + 8 条延迟单 + 4 条未妥投单（固定种子可复现）
    s_ontime = df[df["is_delayed"] == "0"].sample(n=8, random_state=42)
    s_delay = df[df["is_delayed"] == "1"].sample(n=8, random_state=42)
    s_undel = df[df["is_delayed"] == "NULL"].sample(n=4, random_state=42)
    sample_df = pd.concat([s_ontime, s_delay, s_undel], ignore_index=True)

    print(f"[Test] 正在试跑 20 条分层样本（准时 8 + 延迟 8 + 未妥投 4），模型={model}...")
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(workers, 10)) as ex:
        futs = [ex.submit(call_deepseek_once, api_key, base_url, model, r) for r in sample_df.to_dict("records")]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    res_df = pd.DataFrame(results)
    merged = sample_df.merge(res_df, on=["order_id", "review_id"], how="left")
    merged.to_csv(TEST_OUTPUT_CSV, index=False, encoding="utf-8-sig")

    p_tok = int(res_df["prompt_tokens"].sum())
    c_hit = int(res_df["cache_hit_tokens"].sum())
    comp_tok = int(res_df["completion_tokens"].sum())
    cost = estimate_cost_cny(p_tok, c_hit, comp_tok)

    print("\n=== 20 条试跑验收预览（前 20 条全展示） ===")
    for i, r in merged.iterrows():
        pt = (r["review_comment_title"] + " " + r["review_comment_message"]).strip()[:70]
        print(
            f"[{i+1:02d}] delayed={r['is_delayed']:<4} | {r['primary_tag']:<23} | 摘要:{r['zh_summary']}\n"
            f"     葡语: {pt}\n"
            f"     中译: {r['zh_translation']}"
        )
    print(f"\n[Test 完成] Prompt={p_tok:,} (缓存命中={c_hit:,}), Completion={comp_tok:,}, 估算花费≈¥{cost:.4f}")
    print(f"预览表已保存至: {TEST_OUTPUT_CSV}")


def run_full_mode(api_key: str, base_url: str, model: str, workers: int) -> None:
    df = export_input_reviews() if not INPUT_CSV.exists() else pd.read_csv(INPUT_CSV, dtype=str, keep_default_na=False)
    done_ids = load_done_ids()
    todo_df = df[~df["order_id"].isin(done_ids)].copy()
    print(f"[Full] 总目标={len(df):,} 条 | 已断点完成={len(done_ids):,} 条 | 本次待跑={len(todo_df):,} 条 | 并发={workers}")

    if len(todo_df) == 0:
        print("[Full] 所有记录已完成！直接运行 --mode load 回写 SQL Server 即可。")
        return

    write_lock = threading.Lock()
    stats = {"ok": 0, "fail": 0, "p_tok": 0, "c_hit": 0, "comp_tok": 0}
    start_ts = time.time()

    with open(PROGRESS_JSONL, "a", encoding="utf-8") as fout:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futures = [
                ex.submit(call_deepseek_once, api_key, base_url, model, r)
                for r in todo_df.to_dict("records")
            ]
            total = len(futures)
            for idx, fut in enumerate(concurrent.futures.as_completed(futures), 1):
                res = fut.result()
                with write_lock:
                    fout.write(json.dumps(res, ensure_ascii=False) + "\n")
                    if idx % 100 == 0 or idx == total:
                        fout.flush()
                    if res["status"] == "OK":
                        stats["ok"] += 1
                    else:
                        stats["fail"] += 1
                    stats["p_tok"] += res["prompt_tokens"]
                    stats["c_hit"] += res["cache_hit_tokens"]
                    stats["comp_tok"] += res["completion_tokens"]

                    if idx % 200 == 0 or idx == total:
                        elapsed = time.time() - start_ts
                        speed = idx / max(elapsed, 0.1)
                        eta = (total - idx) / max(speed, 0.1)
                        cost = estimate_cost_cny(stats["p_tok"], stats["c_hit"], stats["comp_tok"])
                        hit_rate = 100.0 * stats["c_hit"] / max(stats["p_tok"], 1)
                        print(
                            f"  进度 {idx:>5,}/{total:,} ({100.0*idx/total:5.1f}%) | "
                            f"OK={stats['ok']:,} FAIL={stats['fail']} | "
                            f"速度={speed:4.1f}条/秒 ETA={eta:5.0f}s | "
                            f"缓存命中={hit_rate:4.1f}% 估算花费≈¥{cost:.2f}",
                            flush=True,
                        )

    print("[Full] 本批次并发打标结束！请继续运行 --mode load 回写 SQL Server 并生成 50 条质检表。")


def run_load_mode() -> None:
    if not INPUT_CSV.exists() or not PROGRESS_JSONL.exists():
        raise FileNotFoundError("请先运行 --mode full 生成打标结果后再执行 --mode load。")

    inp_df = pd.read_csv(INPUT_CSV, dtype=str, keep_default_na=False)
    # 读取 jsonl，同一 order_id 以最后一次 OK 结果为准（防重跑重复）
    records_by_order: dict[str, dict] = {}
    with open(PROGRESS_JSONL, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            oid = obj["order_id"]
            if oid not in records_by_order or obj.get("status") == "OK":
                records_by_order[oid] = obj

    tag_df = pd.DataFrame(list(records_by_order.values()))
    merged = inp_df.merge(
        tag_df[
            [
                "order_id",
                "primary_tag",
                "primary_tag_cn",
                "responsibility_owner",
                "zh_translation",
                "zh_summary",
                "severity",
                "status",
            ]
        ],
        on="order_id",
        how="left",
    )
    ok_cnt = (merged["status"] == "OK").sum()
    print(f"[Load] 合并核对：输入池={len(inp_df):,} | 成功匹配 OK={ok_cnt:,} ({100.0*ok_cnt/len(inp_df):.2f}%)")
    merged.to_csv(FINAL_TAGS_CSV, index=False, encoding="utf-8-sig")

    # 1. 重建 SQL Server 表 dw.review_ai_tags 并用 bcp -w 零乱码写入
    print("[Load] 正在重建 SQL Server 表 dw.review_ai_tags 并导入...")
    ddl = """
    DROP TABLE IF EXISTS dw.review_ai_tags;
    CREATE TABLE dw.review_ai_tags (
        order_id             VARCHAR(50)   NOT NULL,
        review_id            VARCHAR(50)   NULL,
        primary_tag          VARCHAR(40)   NOT NULL,
        primary_tag_cn       NVARCHAR(60)  NOT NULL,
        responsibility_owner NVARCHAR(30)  NOT NULL,
        zh_translation       NVARCHAR(300) NULL,
        zh_summary           NVARCHAR(100) NULL,
        severity             INT           NULL,
        ai_status            VARCHAR(150)  NULL
    );
    """
    run_sql(ddl)

    sql_cols = [
        "order_id",
        "review_id",
        "primary_tag",
        "primary_tag_cn",
        "responsibility_owner",
        "zh_translation",
        "zh_summary",
        "severity",
        "status",
    ]
    out_sql_df = merged[sql_cols].fillna("").astype(str)
    for c in sql_cols:
        out_sql_df[c] = (
            out_sql_df[c]
            .str.replace("\r", " ", regex=False)
            .str.replace("\n", " ", regex=False)
            .str.replace("\t", " ", regex=False)
        )
    out_sql_df.loc[out_sql_df["primary_tag"] == "", "primary_tag"] = "OTHER_OR_UNCLEAR"
    out_sql_df.loc[out_sql_df["primary_tag_cn"] == "", "primary_tag_cn"] = VALID_TAGS["OTHER_OR_UNCLEAR"][0]
    out_sql_df.loc[out_sql_df["responsibility_owner"] == "", "responsibility_owner"] = VALID_TAGS["OTHER_OR_UNCLEAR"][1]
    out_sql_df.loc[~out_sql_df["severity"].isin(["1", "2", "3"]), "severity"] = "2"

    with tempfile.TemporaryDirectory() as tmp_dir:
        tsv_file = Path(tmp_dir) / "review_ai_tags.tsv"
        err_file = Path(tmp_dir) / "review_ai_tags.err"
        with open(tsv_file, "wb") as f:
            lines = ("\t".join(row) for row in out_sql_df.itertuples(index=False, name=None))
            f.write(("\r\n".join(lines) + "\r\n").encode("utf-16-le"))
        cmd = [
            "bcp",
            f"{DATABASE}.dw.review_ai_tags",
            "in",
            str(tsv_file),
            "-S",
            SERVER,
            "-T",
            "-u",
            "-w",
            "-b",
            "5000",
            "-m",
            "1",
            "-e",
            str(err_file),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0:
            err_detail = err_file.read_text(encoding="utf-8", errors="replace") if err_file.exists() else ""
            raise RuntimeError(f"bcp 导入 dw.review_ai_tags 失败:\n{res.stdout}\n{err_detail[:500]}")

    sql_cnt = int(run_sql("SET NOCOUNT ON; SELECT COUNT(*) FROM dw.review_ai_tags;").splitlines()[-1].strip())
    print(f"[Load] SQL Server dw.review_ai_tags 写入成功！行数={sql_cnt:,} (DIFF={sql_cnt - len(out_sql_df)})")

    # 2. 按 primary_tag 分层随机抽取 50 条供人工盲抽质检（确保 7 个标签每个至少抽 4 条，其余按比例补足至 50 条）
    ok_df = merged[merged["status"] == "OK"].copy()
    tag_counts = ok_df["primary_tag"].value_counts()
    alloc = {}
    for t, cnt in tag_counts.items():
        alloc[t] = min(cnt, max(4, round(50 * cnt / len(ok_df))))
    # 精确调整总和为 50
    while sum(alloc.values()) > 50:
        largest = max(alloc, key=lambda k: alloc[k])
        alloc[largest] -= 1
    while sum(alloc.values()) < 50:
        largest = max(tag_counts.index, key=lambda k: tag_counts[k] - alloc.get(k, 0))
        alloc[largest] = alloc.get(largest, 0) + 1

    samples = []
    for t, n in alloc.items():
        if n > 0:
            samples.append(ok_df[ok_df["primary_tag"] == t].sample(n=n, random_state=2026))
    audit_df = pd.concat(samples, ignore_index=True).sample(frac=1.0, random_state=2026).reset_index(drop=True)
    audit_df.insert(0, "audit_id", range(1, len(audit_df) + 1))
    audit_df["human_is_correct_1_or_0"] = ""
    audit_df["human_correct_tag_if_wrong"] = ""
    audit_df["human_note"] = ""

    keep_cols = [
        "audit_id",
        "order_id",
        "review_score",
        "is_delayed",
        "delay_days",
        "review_comment_title",
        "review_comment_message",
        "zh_translation",
        "primary_tag",
        "primary_tag_cn",
        "zh_summary",
        "human_is_correct_1_or_0",
        "human_correct_tag_if_wrong",
        "human_note",
    ]
    audit_df[keep_cols].to_csv(AUDIT_50_CSV, index=False, encoding="utf-8-sig")
    print(f"[QA] 50 条分层盲抽人工质检表已生成 -> {AUDIT_50_CSV}")
    print("\n=== 全量 7 类 AI 痛点分布速览 ===")
    summary = (
        merged.groupby(["primary_tag", "primary_tag_cn", "responsibility_owner"], dropna=False)
        .size()
        .reset_index(name="review_cnt")
        .sort_values("review_cnt", ascending=False)
    )
    summary["share_pct"] = (100.0 * summary["review_cnt"] / len(merged)).round(2)
    print(summary.to_string(index=False))


def main() -> None:
    parser = argparse.ArgumentParser(description="Olist 1-2 星葡语差评 DeepSeek AI 批量分类工具")
    parser.add_argument("--mode", choices=["export", "test", "full", "load"], required=True)
    parser.add_argument("--workers", type=int, default=20, help="并发线程数（默认 20）")
    parser.add_argument("--base-url", default=os.environ.get("DEEPSEEK_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--model", default=os.environ.get("DEEPSEEK_MODEL", DEFAULT_MODEL))
    args = parser.parse_args()

    if args.mode == "export":
        export_input_reviews()
        return
    if args.mode == "load":
        run_load_mode()
        return

    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        print("错误：未检测到环境变量 DEEPSEEK_API_KEY！请先在 PowerShell 执行：", file=sys.stderr)
        print('  $env:DEEPSEEK_API_KEY = "sk-你的真实Key"', file=sys.stderr)
        sys.exit(1)

    if args.mode == "test":
        run_test_mode(api_key, args.base_url, args.model, args.workers)
    elif args.mode == "full":
        run_full_mode(api_key, args.base_url, args.model, args.workers)


if __name__ == "__main__":
    main()
