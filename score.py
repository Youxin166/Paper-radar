#!/usr/bin/env python3
"""
论文雷达 · 第 5 课：给论文打分 + 中文点评
========================================
接大模型 API，给每篇论文打一个 0-10 的相关性分数，
再用中文写一句话点评，最后按分数从高到低排序。

用法（零新依赖，只用 Python 标准库）：
    python score.py --no-llm --limit 5     # 先不用 key：用规则打分跑通全流程
    python score.py --limit 10             # 有 key 时：调大模型打分（默认前 10 篇）

    # Windows PowerShell 里设 key（只在当前终端有效，关掉就没）：
    $env:RADAR_API_KEY = "sk-你的key"
    # 可选：换成别的 OpenAI 兼容接口（比如 DeepSeek 等）
    $env:RADAR_API_BASE = "https://api.deepseek.com/v1"
    $env:RADAR_MODEL = "deepseek-chat"

输入： papers.json（第 1 课抓出来的）
输出：
    scores.json        — 每篇的打分缓存（按 arXiv ID 存，下次跑同一篇不再重复花钱/调接口）
    papers_scored.json — 按分数排好序的完整论文列表
    papers_scored.csv  — 同样内容，Excel 能打开

你会练到：调 LLM API、提示词设计、JSON 解析、结果缓存、失败降级。
核心思想：有 key 走大模型，没 key / 调用失败就自动退回规则打分，
程序永远先给你一个能用的结果，而不是直接报错退出。
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).parent
PAPERS_FILE = BASE_DIR / "papers.json"
SCORES_FILE = BASE_DIR / "scores.json"
OUT_JSON = BASE_DIR / "papers_scored.json"
OUT_CSV = BASE_DIR / "papers_scored.csv"

# 规则打分的关键词权重：命中越核心的词，分数越高。
# 这只是没 key 时的替补，大模型打分才是主力。
RULE_KEYWORDS = [
    ("reservoir", 2), ("porous media", 2), ("history matching", 2),
    ("physics-informed", 2), ("neural operator", 2), ("fourier neural operator", 2),
    ("carbon storage", 1), ("co2", 1), ("multiphase", 1), ("saturation", 1),
    ("scientific machine learning", 1), ("partial differential equation", 1),
    ("permeability", 1), ("seismic", 0), ("well", 0),
]

SYSTEM_PROMPT = (
    "你是油藏数值模拟方向的研究助理，熟悉 PINN、神经算子、历史拟合、多孔介质流动。"
    "请判断一篇论文与'AI × 油藏数值模拟'这个研究方向的相关性。"
    "只返回 JSON，不要解释，不要加 markdown 代码块，格式："
    '{"score": 8, "comment": "一句话中文点评，不超过 40 字"}'
    "score 是 0-10 的整数：10 表示和油藏数值模拟高度相关、值得精读；"
    "0 表示基本无关。"
)


def rule_score(paper: dict) -> dict:
    """没 key 时的替补：按关键词命中算分，诚实标明来源是规则不是大模型。"""
    text = (paper["title"] + " " + paper["summary"]).lower()
    hits = [kw for kw, _ in RULE_KEYWORDS if kw in text]
    score = 3 + sum(w for kw, w in RULE_KEYWORDS if kw in text)
    score = max(0, min(9, score))  # 规则分封顶 9 分，留 10 分给大模型确认的高相关
    if hits:
        comment = f"命中关键词：{'、'.join(hits[:3])}，值得看一眼摘要再决定。"
    else:
        comment = "和油藏方向的关键词命中较少，先看标题再决定要不要展开。"
    return {"score": score, "comment": comment, "source": "rule"}


def llm_score(paper: dict, api_key: str, base: str, model: str) -> dict:
    """调一次大模型：只发标题 + 摘要前 1500 字，省 token，也够判断了。"""
    summary = paper["summary"][:1500]
    
    #构造请求体
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"标题：{paper['title']}\n摘要：{summary}"},
        ],
        "temperature": 0.2,
    }, ensure_ascii=False).encode("utf-8")
    
    
    #构造HTTP请求
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    
    #发送请求并处理响应
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = data["choices"][0]["message"]["content"].strip()
    
    # 大模型偶尔会在 JSON 外面包一层解释，先把 { ... } 抠出来再解析
    start, end = content.find("{"), content.rfind("}")
    parsed = json.loads(content[start:end + 1])
    score = max(0, min(10, int(parsed["score"])))
    return {"score": score, "comment": str(parsed["comment"])[:80], "source": "llm", "model": model}


def load_scores() -> dict:
    if SCORES_FILE.exists():
        try:
            return json.loads(SCORES_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def main() -> None:
    ap = argparse.ArgumentParser(description="论文雷达：第 5 课，给论文打分 + 中文点评")
    ap.add_argument("--input", default=str(PAPERS_FILE), help="输入的 papers.json（默认 papers.json）")
    ap.add_argument("--limit", type=int, default=10, help="最多给几篇打分（默认 10，0 = 全部）")
    ap.add_argument("--no-llm", action="store_true", help="不用大模型，只用规则打分")
    ap.add_argument("--force", action="store_true", help="忽略缓存，全部重新打分")
    args = ap.parse_args()

    papers = json.loads(Path(args.input).read_text(encoding="utf-8"))
    if args.limit:
        papers = papers[: args.limit]

    api_key = os.environ.get("RADAR_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base = os.environ.get("RADAR_API_BASE", "https://api.openai.com/v1")
    model = os.environ.get("RADAR_MODEL", "gpt-4o-mini")
    use_llm = bool(api_key) and not args.no_llm
    if not use_llm:
        print("没有检测到 RADAR_API_KEY，用规则打分（替补方案，分数旁会标明来源）\n"
              "想用大模型打分：先设环境变量 RADAR_API_KEY，再去掉 --no-llm 重跑。\n")

    cache = load_scores()
    scored = []
    for i, p in enumerate(papers, 1):
        pid = p["arxiv_id"]
        if pid in cache and not args.force:
            result = cache[pid]
            print(f"[{i}/{len(papers)}] 缓存命中 {pid}：{result['score']} 分")
        else:
            if use_llm:
                try:
                    result = llm_score(p, api_key, base, model)
                    print(f"[{i}/{len(papers)}] 大模型打分 {pid}：{result['score']} 分")
                    time.sleep(1.5)  # 别催太快，给接口留口气
                except Exception as e:  # 大模型挂了就退回规则，程序不崩
                    print(f"[{i}/{len(papers)}] 大模型调用失败（{e}），退回规则打分", file=sys.stderr)
                    result = rule_score(p)
            else:
                result = rule_score(p)
                print(f"[{i}/{len(papers)}] 规则打分 {pid}：{result['score']} 分")
            result["scored_at"] = datetime.now(timezone.utc).isoformat()
            cache[pid] = result
            SCORES_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        scored.append({**p, "score": result["score"], "comment": result["comment"],
                       "score_source": result["source"]})

    scored.sort(key=lambda p: p["score"], reverse=True)
    OUT_JSON.write_text(json.dumps(scored, ensure_ascii=False, indent=2), encoding="utf-8")

    import csv
    with open(OUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["score", "score_source", "comment", "published", "title", "link"])
        for p in scored:
            w.writerow([p["score"], p["score_source"], p["comment"], p["published"][:10], p["title"], p["link"]])

    print(f"\n已保存：{OUT_JSON.name}、{OUT_CSV.name}（按分数从高到低排好）")
    print("分数最高的三篇：")
    for p in scored[:3]:
        print(f"  {p['score']} 分 [{p['score_source']}] {p['title']}")
        print(f"      {p['comment']}")


if __name__ == "__main__":
    main()
