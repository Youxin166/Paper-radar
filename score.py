#!/usr/bin/env python3
"""论文雷达打分：按 config.json 里的研究方向给论文打分 + 中文点评。

原理：打分标准来自用户在网页填写的中文研究方向，不再写死专业。
有 key 走大模型，没 key/调用失败退回规则打分，程序永远先给能用的结果。

用法：
    python score.py --limit 20
    python score.py --no-llm --limit 5
"""

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from radar_config import load_config

BASE_DIR = Path(__file__).parent
PAPERS_FILE = BASE_DIR / "papers.json"
SCORES_FILE = BASE_DIR / "scores.json"
OUT_JSON = BASE_DIR / "papers_scored.json"
OUT_CSV = BASE_DIR / "papers_scored.csv"


def build_system_prompt(config: dict) -> str:
    return (
        "你是研究助理。请判断一篇论文与用户研究方向的相关性。\n"
        f"用户研究方向：{config['research_direction_zh']}\n"
        "只返回 JSON，不要解释，不要加 markdown 代码块，格式："
        '{"score": 8, "comment": "一句话中文点评，不超过 40 字"}'
        "score 是 0-10 的整数：10 表示高度相关、值得精读；0 表示基本无关。"
        "用户明确排除的方向给低分。"
    )


def rule_terms(config: dict) -> list[str]:
    """从检索组英文检索式里抽词，作为无 key 时的规则打分词表。"""
    terms = []
    for group in config.get("keyword_groups", []):
        for term in re.findall(r'"([^"]+)"|[A-Za-z][A-Za-z\-]{2,}', group["query_en"]):
            term = (term if isinstance(term, str) else "").strip().lower()
            if term and term not in ("and", "or", "not"):
                terms.append(term)
    return sorted(set(terms))


def rule_score(paper: dict, terms: list[str]) -> dict:
    text = (paper["title"] + " " + paper["summary"]).lower()
    hits = [t for t in terms if t in text]
    score = max(0, min(9, 3 + len(hits)))
    if hits:
        comment = f"命中关键词：{'、'.join(hits[:3])}，值得看一眼摘要再决定。"
    else:
        comment = "和你的方向关键词命中较少，先看标题再决定要不要展开。"
    return {"score": score, "comment": comment, "source": "rule"}


def llm_score(paper: dict, system_prompt: str, api_key: str, base: str, model: str) -> dict:
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"标题：{paper['title']}\n摘要：{paper['summary'][:1500]}"},
        ],
        "temperature": 0.2,
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = data["choices"][0]["message"]["content"].strip()
    start, end = content.find("{"), content.rfind("}")
    parsed = json.loads(content[start:end + 1])
    score = max(0, min(10, int(parsed["score"])))
    return {"score": score, "comment": str(parsed["comment"])[:80], "source": "llm", "model": model}


def load_scores() -> dict:
    if SCORES_FILE.exists():
        try:
            cache = json.loads(SCORES_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
        # 旧缓存键是裸 arXiv ID，迁移成 paper_id 格式，不丢已有分数
        return {
            (k if ":" in k else f"arxiv:{k}"): v
            for k, v in cache.items()
        }
    return {}


def paper_id(paper: dict) -> str:
    return paper.get("paper_id") or f"arxiv:{paper['arxiv_id']}"


def main() -> None:
    ap = argparse.ArgumentParser(description="论文雷达：按你的研究方向打分 + 中文点评")
    ap.add_argument("--input", default=str(PAPERS_FILE), help="输入的 papers.json")
    ap.add_argument("--limit", type=int, default=10, help="最多给几篇打分（0 = 全部）")
    ap.add_argument("--no-llm", action="store_true", help="不用大模型，只用规则打分")
    ap.add_argument("--force", action="store_true", help="忽略缓存，全部重新打分")
    args = ap.parse_args()

    config = load_config()
    system_prompt = build_system_prompt(config)
    terms = rule_terms(config)

    papers = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if args.limit:
        papers = papers[:args.limit]

    api_key = os.environ.get("RADAR_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base = os.environ.get("RADAR_API_BASE", "https://api.openai.com/v1")
    model = os.environ.get("RADAR_MODEL", "gpt-4o-mini")
    use_llm = bool(api_key) and not args.no_llm
    if not use_llm:
        print("没有检测到 RADAR_API_KEY，用规则打分（替补方案）\n")

    cache = load_scores()
    scored = []
    for i, p in enumerate(papers, 1):
        pid = paper_id(p)
        if pid in cache and not args.force:
            result = cache[pid]
            print(f"[{i}/{len(papers)}] 缓存命中 {pid}：{result['score']} 分")
        else:
            if use_llm:
                try:
                    result = llm_score(p, system_prompt, api_key, base, model)
                    print(f"[{i}/{len(papers)}] 大模型打分 {pid}：{result['score']} 分")
                    time.sleep(1.5)
                except Exception as e:
                    print(f"[{i}/{len(papers)}] 大模型调用失败（{e}），退回规则打分", file=sys.stderr)
                    result = rule_score(p, terms)
            else:
                result = rule_score(p, terms)
                print(f"[{i}/{len(papers)}] 规则打分 {pid}：{result['score']} 分")
            result["scored_at"] = datetime.now(timezone.utc).isoformat()
            cache[pid] = result
            SCORES_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        scored.append({**p, "paper_id": pid, "score": result["score"],
                       "comment": result["comment"], "score_source": result["source"]})

    scored.sort(key=lambda p: p["score"], reverse=True)
    OUT_JSON.write_text(json.dumps(scored, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["score", "score_source", "comment", "published", "title", "link"])
        for p in scored:
            w.writerow([p["score"], p["score_source"], p["comment"],
                        p["published"][:10], p["title"], p["link"]])

    print(f"\n已保存：{OUT_JSON.name}、{OUT_CSV.name}（按分数从高到低排好）")
    for p in scored[:3]:
        print(f"  {p['score']} 分 [{p['score_source']}] {p['title']}")
        print(f"      {p['comment']}")


if __name__ == "__main__":
    main()
