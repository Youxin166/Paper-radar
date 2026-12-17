"""OpenAlex 文献源适配器。

原理：每个来源一个适配器，输入中立检索式，输出统一论文格式。
OpenAlex 覆盖各学科期刊/会议，补 arXiv 没有的医学、材料、化学等文献；
免费、无需 key。摘要是倒排索引格式，这里拼回完整文本。
"""

import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

OPENALEX_API = "https://api.openalex.org/works"
SELECT = ",".join([
    "id", "doi", "title", "authorships", "publication_date",
    "abstract_inverted_index", "open_access", "primary_location",
    "cited_by_count", "type",
])


def reconstruct_abstract(inverted_index: dict | None) -> str:
    """倒排索引 {词: [位置]} -> 按位置拼回摘要文本。"""
    if not inverted_index:
        return ""
    positions = {}
    for word, idxs in inverted_index.items():
        for i in idxs:
            positions[i] = word
    return " ".join(positions[i] for i in sorted(positions))


def normalize_doi(doi: str | None) -> str:
    if not doi:
        return ""
    return doi.replace("https://doi.org/", "").strip().lower()


def fetch_openalex(query: str, max_results: int, days: int, retries: int = 3) -> list[dict]:
    """按中立检索式抓 OpenAlex，返回统一格式论文列表。失败返回 []，不拖垮其他来源。"""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
    papers = []
    page = 1
    while len(papers) < max_results:
        per_page = min(100, max_results - len(papers))
        params = {
            "search": query,
            "filter": f"from_publication_date:{cutoff},has_abstract:true",
            "sort": "publication_date:desc",
            "per-page": per_page,
            "page": page,
            "select": SELECT,
        }
        url = OPENALEX_API + "?" + urllib.parse.urlencode(params)
        last_err = None
        for attempt in range(retries):
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": "paper-radar/0.3"}
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                break
            except Exception as e:
                last_err = e
                time.sleep(5 * (attempt + 1))
        else:
            print(f"  ! OpenAlex 这组抓取失败（{query[:40]}...）：{last_err}", file=sys.stderr)
            return papers

        results = data.get("results", [])
        if not results:
            break
        for work in results:
            work_id = (work.get("id") or "").rstrip("/").split("/")[-1]
            doi = normalize_doi(work.get("doi"))
            oa = work.get("open_access") or {}
            location = work.get("primary_location") or {}
            source = location.get("source") or {}
            authors = [
                a.get("author", {}).get("display_name", "")
                for a in work.get("authorships", [])
            ]
            papers.append({
                "paper_id": f"openalex:{work_id}",
                "source": "openalex",
                "doi": doi,
                "title": work.get("title") or "",
                "authors": [a for a in authors if a],
                "published": work.get("publication_date") or "",
                "summary": reconstruct_abstract(work.get("abstract_inverted_index")),
                "link": oa.get("oa_url") or (f"https://doi.org/{doi}" if doi else work.get("id", "")),
                "venue": source.get("display_name") or "",
                "cited_by_count": work.get("cited_by_count", 0),
                "is_oa": bool(oa.get("is_oa")),
                "categories": [],
            })
        if len(results) < per_page:
            break
        page += 1
        time.sleep(1)
    return papers[:max_results]
