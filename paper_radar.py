#!/usr/bin/env python3
"""论文雷达抓取器：按 config.json 里的检索组抓 arXiv 最新论文。

原理：配置层保存中立英文检索式 query_en（不带数据源语法），
每个数据源负责翻译成自己的语法。arXiv 用 all: 前缀，
以后接 OpenAlex 时不用改配置，只加一个翻译器。

用法：
    python paper_radar.py --days 7
"""

import argparse
import csv
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from radar_config import keyword_groups, load_config

ARXIV_API = "http://export.arxiv.org/api/query"
NS = {"atom": "http://www.w3.org/2005/Atom"}


def to_arxiv_query(query_en: str) -> str:
    """把中立检索式翻译成 arXiv 语法：每个词/短语加 all: 前缀。

    例：'"history matching" AND PINN'
        -> 'all:"history matching" AND all:PINN'
    """
    def repl(match: re.Match) -> str:
        token = match.group(0)
        if token.upper() in ("AND", "OR", "NOT"):
            return token.upper()
        return f"all:{token}"

    return re.sub(r'"[^"]+"|[A-Za-z0-9][A-Za-z0-9\-]*', repl, query_en)


def fetch_group(query: str, max_results: int, retries: int = 3) -> list[dict]:
    """调一次 arXiv API。query 是中立检索式，这里翻译成 arXiv 语法。"""
    params = {
        "search_query": to_arxiv_query(query),
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    url = ARXIV_API + "?" + urllib.parse.urlencode(params)
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "paper-radar/0.2"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
            break
        except Exception as e:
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
        papers.append({
            # paper_id 带来源前缀，以后接 OpenAlex/DOI 不会撞号
            "paper_id": f"arxiv:{arxiv_id}",
            "source": "arxiv",
            "arxiv_id": arxiv_id,
            "title": title,
            "authors": authors,
            "published": published,
            "summary": summary,
            "link": link,
            "categories": categories,
        })
    return papers


def main() -> None:
    ap = argparse.ArgumentParser(description="论文雷达：按你的研究方向抓 arXiv 新论文")
    ap.add_argument("--days", type=int, default=3, help="只保留最近 N 天的论文（默认 3）")
    ap.add_argument("--max", type=int, default=20, help="每组最多取几条（默认 20）")
    ap.add_argument("--out", default="papers", help="输出文件名前缀（默认 papers）")
    args = ap.parse_args()

    config = load_config()
    groups = keyword_groups(config)
    if not groups:
        print("还没有检索组：先打开网页，在设置里填研究方向并自动生成检索组。")
        return
    print(f"当前方向：{config['profile_name_zh']}（{len(groups)} 个检索组）")

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    seen: dict[str, dict] = {}

    for group_name, query in groups.items():
        print(f"[{group_name}] 正在抓取 ...")
        for p in fetch_group(query, args.max):
            try:
                pub = datetime.fromisoformat(p["published"].replace("Z", "+00:00"))
            except ValueError:
                pub = None
            if pub is not None and pub < cutoff:
                continue
            pid = p["paper_id"]
            if pid in seen:
                seen[pid]["groups"].append(group_name)
            else:
                p["groups"] = [group_name]
                seen[pid] = p
        time.sleep(5)  # arXiv 要求调用间隔 ≥ 3 秒

    papers = sorted(seen.values(), key=lambda p: p["published"], reverse=True)
    print(f"\n共 {len(papers)} 篇新论文（最近 {args.days} 天）")

    json_path = f"{args.out}.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(papers, f, ensure_ascii=False, indent=2)

    csv_path = f"{args.out}.csv"
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["published", "title", "authors", "paper_id", "groups", "link"])
        for p in papers:
            w.writerow([p["published"][:10], p["title"], "; ".join(p["authors"]),
                        p["paper_id"], "; ".join(p["groups"]), p["link"]])

    print(f"已保存：{json_path}、{csv_path}\n")
    for p in papers[:10]:
        print(f"· {p['published'][:10]}  [{', '.join(p['groups'])}]")
        print(f"  {p['title']}")
        print(f"  {p['link']}\n")


if __name__ == "__main__":
    main()
