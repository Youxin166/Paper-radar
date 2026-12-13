"""论文雷达配置读取：示例配置打底，个人配置覆盖。

原理：配置分两层。config.example.json 是随仓库发布的完整示例，
config.json 是用户在网页保存后自动生成的个人配置。
读取时先载入示例，再用个人配置覆盖同名字段；
个人配置缺字段或字段为空时，自动用示例值兜底，程序不崩。
"""

import json
from pathlib import Path

BASE_DIR = Path(__file__).parent
CONFIG_FILE = BASE_DIR / "config.json"
EXAMPLE_FILE = BASE_DIR / "config.example.json"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_config() -> dict:
    config = _read_json(EXAMPLE_FILE)
    if CONFIG_FILE.exists():
        personal = _read_json(CONFIG_FILE)
        for key, value in personal.items():
            # 空字符串/空列表视为没填，不覆盖示例值
            if value not in ("", [], None):
                config[key] = value

    config.setdefault("profile_name_zh", "我的研究方向")
    config.setdefault("research_direction_zh", "")
    config.setdefault("user_keywords_zh", [])
    config.setdefault("keyword_groups", [])
    config.setdefault("sources", ["arxiv"])
    config.setdefault("scoring", {})

    # keyword_groups 是自动生成的结果，生成前允许为空；
    # 只校验已生成的组是否完整。
    config["keyword_groups"] = [
        group for group in config["keyword_groups"]
        if isinstance(group, dict) and group.get("name_zh") and group.get("query_en")
    ]
    return config


def save_config(config: dict) -> None:
    """把网页表单保存为个人配置 config.json。"""
    CONFIG_FILE.write_text(
        json.dumps(config, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def keyword_groups(config: dict) -> dict:
    """返回 {中文组名: 英文检索式}，供抓取和网页筛选使用。"""
    return {g["name_zh"]: g["query_en"] for g in config["keyword_groups"]}
