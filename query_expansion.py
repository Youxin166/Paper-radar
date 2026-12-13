"""中文自然语言研究方向/关键词 -> 英文检索组。

原理：大模型先理解用户意图（研究对象、研究问题、偏好方法、
应用场景、排除方向），再生成结构化检索组。程序只认 JSON，
这样结果才能被校验、保存和复用。
"""

import json
import os
import urllib.request

SYSTEM_PROMPT = (
    "你是学术文献检索专家。用户会用中文自然语言描述自己的研究方向，"
    "并给出若干中文关键词。先理解用户意图：研究对象、研究问题、"
    "偏好方法、应用场景和明确排除的方向；不要只做逐词翻译。"
    "请整理成 3-7 个检索组，每组包含中文组名、中文关键词、英文检索式。"
    "英文检索式使用学术文献中的惯用术语、同义词和缩写，用 AND/OR 组合，"
    "短语加英文双引号，不要使用 arXiv 的 all: 前缀。"
    "用户明确排除的方向不要生成检索组。"
    "只返回 JSON，不要解释，不要加 markdown 代码块，格式："
    '{"keyword_groups": [{"name_zh": "历史拟合", '
    '"keywords_zh": ["历史拟合"], '
    '"query_en": "\\"history matching\\""}]}'
)


def expand_keywords(direction_zh: str, keywords_zh: list[str]) -> list[dict]:
    """调用大模型，把中文意图扩展成英文检索组。

    key 只从环境变量读，不写进代码。DeepSeek 用法：
        $env:RADAR_API_KEY = "你的key"
        $env:RADAR_API_BASE = "https://api.deepseek.com/v1"
        $env:RADAR_MODEL = "deepseek-chat"
    """
    api_key = os.environ.get("RADAR_API_KEY", "")
    if not api_key:
        raise RuntimeError("没有检测到 RADAR_API_KEY，无法自动生成英文检索式")
    base = os.environ.get("RADAR_API_BASE", "https://api.openai.com/v1")
    model = os.environ.get("RADAR_MODEL", "gpt-4o-mini")

    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": (
                f"研究方向：{direction_zh}\n"
                f"中文关键词：{'、'.join(keywords_zh)}"
            )},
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

    groups = []
    for group in parsed.get("keyword_groups", []):
        if group.get("name_zh") and group.get("query_en"):
            groups.append({
                "name_zh": str(group["name_zh"]),
                "keywords_zh": [str(k) for k in group.get("keywords_zh", [])],
                "query_en": str(group["query_en"]),
            })
    if not groups:
        raise RuntimeError("大模型没有返回有效的关键词组，请重试")
    return groups
