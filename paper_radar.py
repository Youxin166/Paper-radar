#!/usr/bin/env python3
"""
论文雷达 · 第一步：arXiv 抓取器
================================
你的第一个小项目：每天自动盯着 arXiv 上 AI × 油藏数值模拟方向的新论文。

用法（零依赖，只用 Python 标准库）：
    python3 paper_radar.py            # 抓最近 3 天的新论文，存进 papers.json / papers.csv
    python3 paper_radar.py --days 7   # 改成最近 7 天
    python3 paper_radar.py --max 30   # 每组关键词最多取 30 条

输出：
    papers.json  — 全部论文的完整记录（标题、作者、摘要、链接、分类、发表日期）
    papers.csv   — 同样内容，方便用 Excel / pandas 打开

下一步（第二步、第三步，README 里有路线图）：
    2. 接大模型接口，给每篇论文打相关性分数 + 一句中文点评
    3. 用 Streamlit 搭个网页界面，浏览 / 收藏 / 标记已读
"""

import argparse
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# 关键词组：每组是一条 arXiv 查询。all= 匹配标题/摘要/全文。
# 想加方向就往里加一行；想减就注释掉一行。
# ---------------------------------------------------------------------------
KEYWORD_GROUPS = {
    "physics-informed neural networks": 'all:"physics-informed neural network"',
    "neural operator / FNO": 'all:"neural operator" OR all:"fourier neural operator"',
    "reservoir simulation + AI": 'all:"reservoir simulation" AND all:"machine learning"',
    "history matching + deep learning": 'all:"history matching" AND all:"deep learning"',
    "porous media flow + ML": 'all:"porous media" AND all:"neural network"',
    "scientific ML / SciML": 'all:"scientific machine learning" AND all:"partial differential equation"',
    "CO2 storage + ML": 'all:"carbon storage" AND all:"machine learning"'

}

ARXIV_API = "http://export.arxiv.org/api/query"
NS = {"atom": "http://www.w3.org/2005/Atom"}


def fetch_group(query: str, max_results: int, retries: int = 3) -> list[dict]:
    """调一次 arXiv API，返回这组关键词的论文列表。"""
    params = {
        "search_query": query,
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    url = ARXIV_API + "?" + urllib.parse.urlencode(params)
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "paper-radar/0.1 (study project)"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
            break
        except Exception as e:  # 网络抖动就等一下再试
            last_err = e
            time.sleep(10 * (attempt + 1))
    else:
        print(f"  ! 这组抓取失败（{query[:40]}...）：{last_err}", file=sys.stderr)
        return []

    papers = []
    root = ET.fromstring(raw)
    for entry in root.findall("atom:entry", NS):
        arxiv_id = entry.findtext("atom:id", "", NS).strip().split("/")[-1]
        title = " ".join(entry.findtext("atom:title", "", NS).split())
        summary = " ".join(entry.findtext("atom:summary", "", NS).split())
        published = entry.findtext("atom:published", "", NS).strip()
        authors = [a.findtext("atom:name", "", NS) for a in entry.findall("atom:author", NS)]
        link = next(
            (l.get("href") for l in entry.findall("atom:link", NS) if l.get("type") == "text/html"),
            entry.findtext("atom:id", "", NS).strip(),
        )
        categories = [c.get("term") for c in entry.findall("atom:category", NS)]
        papers.append(
            {
                "arxiv_id": arxiv_id,
                "title": title,
                "authors": authors,
                "published": published,
                "summary": summary,
                "link": link,
                "categories": categories,
            }
        )
    return papers


def main() -> None:
    ap = argparse.ArgumentParser(description="论文雷达：抓 arXiv 上 AI × 油藏数值模拟的新论文")
    ap.add_argument("--days", type=int, default=3, help="只保留最近 N 天的论文（默认 3）")
    ap.add_argument("--max", type=int, default=20, help="每组关键词最多取几条（默认 20）")
    ap.add_argument("--out", default="papers", help="输出文件名前缀（默认 papers）")
    args = ap.parse_args()

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    seen: dict[str, dict] = {}  # 按 arXiv ID 去重：同一篇论文可能命中多组关键词

    for group_name, query in KEYWORD_GROUPS.items():
        print(f"[{group_name}] 正在抓取 ...")
        for p in fetch_group(query, args.max):
            try:
                pub = datetime.fromisoformat(p["published"].replace("Z", "+00:00"))
            except ValueError:
                pub = None
            if pub is not None and pub < cutoff:
                continue  # 太旧的跳过，只留最近的
            if p["arxiv_id"] in seen:
                seen[p["arxiv_id"]]["groups"].append(group_name)
            else:
                p["groups"] = [group_name]
                seen[p["arxiv_id"]] = p
        time.sleep(5)  # arXiv 要求调用间隔 ≥ 3 秒，做个守规矩的调用者

    papers = sorted(seen.values(), key=lambda p: p["published"], reverse=True)
    print(f"\n共 {len(papers)} 篇新论文（最近 {args.days} 天）")

    json_path = f"{args.out}.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(papers, f, ensure_ascii=False, indent=2)

    csv_path = f"{args.out}.csv"
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["published", "title", "authors", "arxiv_id", "groups", "link"])
        for p in papers:
            w.writerow([p["published"][:10], p["title"], "; ".join(p["authors"]), p["arxiv_id"], "; ".join(p["groups"]), p["link"]])

    print(f"已保存：{json_path}、{csv_path}\n")
    for p in papers[:10]:
        print(f"· {p['published'][:10]}  [{', '.join(p['groups'])}]")
        print(f"  {p['title']}")
        print(f"  {p['link']}\n")


#一句话总结整个文件

#KEYWORD_GROUPS 定方向 → fetch_group 一组一组抓 → main 去重、过滤、排序、存文件
if __name__ == "__main__":
    main()
