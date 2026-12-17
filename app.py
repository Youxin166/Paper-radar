#!/usr/bin/env python3
"""论文雷达网页版：设置研究方向、自动生成检索组、浏览/收藏/标记已读。

运行：
    python -m streamlit run app.py
"""

import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st

from openalex_source import fetch_openalex
from paper_radar import fetch_group
from query_expansion import expand_keywords
from radar_config import keyword_groups, load_config, save_config
from score import build_system_prompt, llm_score, rule_score, rule_terms

STATE_FILE = Path(__file__).with_name("radar_state.json")
SCORES_FILE = Path(__file__).with_name("scores.json")

st.set_page_config(page_title="论文雷达", page_icon="📡", layout="wide")
config = load_config()
GROUPS = keyword_groups(config)


def migrate_id(pid: str) -> str:
    """旧状态存的是裸 arXiv ID，统一迁移成 paper_id 格式。"""
    return pid if ":" in pid else f"arxiv:{pid}"


def load_scores() -> dict:
    if SCORES_FILE.exists():
        try:
            cache = json.loads(SCORES_FILE.read_text(encoding="utf-8"))
            return {migrate_id(k): v for k, v in cache.items()}
        except json.JSONDecodeError:
            return {}
    return {}


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            return {
                "starred": [migrate_id(x) for x in state.get("starred", [])],
                "read": [migrate_id(x) for x in state.get("read", [])],
            }
        except json.JSONDecodeError:
            return {"starred": [], "read": []}
    return {"starred": [], "read": []}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def paper_id(p: dict) -> str:
    return p.get("paper_id") or f"arxiv:{p['arxiv_id']}"


def dedupe_key(p: dict) -> str:
    """跨来源去重键：优先 DOI，其次规范化标题。同一篇在不同来源 ID 不同，DOI 全球唯一。"""
    doi = (p.get("doi") or "").strip().lower()
    if doi:
        return f"doi:{doi}"
    title = re.sub(r"[^a-z0-9]+", " ", p["title"].lower()).strip()
    return f"title:{title}"


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_papers(groups: tuple, days: int, max_per_group: int, sources: tuple) -> list[dict]:
    """多来源抓取：每个来源一个适配器，输出统一格式后跨来源去重。
    某个来源失败不影响其他来源。"""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    seen: dict[str, dict] = {}
    for group_name, query in groups:
        fetched = []
        if "arxiv" in sources:
            fetched += fetch_group(query, max_per_group)
        if "openalex" in sources:
            fetched += fetch_openalex(query, max_per_group, days)
        for p in fetched:
            try:
                pub = datetime.fromisoformat(p["published"].replace("Z", "+00:00"))
                if pub.tzinfo is None:
                    pub = pub.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if pub < cutoff:
                continue
            key = dedupe_key(p)
            if key in seen:
                if group_name not in seen[key]["groups"]:
                    seen[key]["groups"].append(group_name)
                # 保留信息更全的那份：有开放获取链接优先
                if p.get("is_oa") and not seen[key].get("is_oa"):
                    groups_old = seen[key]["groups"]
                    seen[key] = p
                    seen[key]["groups"] = groups_old
            else:
                p["groups"] = [group_name]
                seen[key] = p
    return sorted(seen.values(), key=lambda p: p["published"], reverse=True)


state = load_state()
scores = load_scores()

with st.sidebar:
    st.header("🎛️ 雷达控制面板")
    with st.expander("⚙️ 设置我的研究方向"):
        with st.form("profile_form"):
            profile_name = st.text_input("方向名称", config["profile_name_zh"])
            direction = st.text_area(
                "研究方向（用中文自然描述，越具体越好）",
                config["research_direction_zh"],
                placeholder="例如：我做目标检测，主要关注小目标和遮挡场景下如何提高精度，偏向 Transformer 和轻量化方法，不太关心图像分类",
                height=140,
            )
            submitted = st.form_submit_button("保存设置")
            if submitted:
                new_config = dict(config)
                new_config["profile_name_zh"] = profile_name
                new_config["research_direction_zh"] = direction
                save_config(new_config)
                st.cache_data.clear()
                st.success("已保存，正在刷新")
                st.rerun()

        if st.button("✨ 根据研究方向自动生成英文检索组"):
            try:
                with st.spinner("正在理解你的研究方向并生成检索组…"):
                    draft = expand_keywords(config["research_direction_zh"], [])
                st.session_state["draft_groups"] = draft
            except Exception as e:
                st.error(f"生成失败：{e}")

        draft_groups = st.session_state.get("draft_groups")
        if draft_groups:
            st.caption("生成草稿（确认无误再保存）：")
            for group in draft_groups:
                st.caption(f"· {group['name_zh']} → {group['query_en']}")
            if st.button("✅ 确认保存检索组"):
                new_config = dict(config)
                new_config["keyword_groups"] = draft_groups
                save_config(new_config)
                del st.session_state["draft_groups"]
                st.cache_data.clear()
                st.success("检索组已保存，正在刷新")
                st.rerun()

        if config.get("keyword_groups"):
            st.caption("当前生效的检索组：")
            for group in config["keyword_groups"]:
                st.caption(f"· {group['name_zh']} → {group['query_en']}")

    # 时间范围用档位选择：从最近一周到最近 10 年。
    # 原理：天数跨度太大，线性滑杆在小范围没法精细调；档位更符合用户意图。
    range_options = {
        "最近 7 天": 7,
        "最近 30 天": 30,
        "最近 3 个月": 90,
        "最近 1 年": 365,
        "最近 3 年": 365 * 3,
        "最近 5 年": 365 * 5,
        "最近 10 年": 365 * 10,
    }
    range_label = st.select_slider(
        "抓取时间范围",
        options=list(range_options.keys()),
        value="最近 30 天",
    )
    days = range_options[range_label]
    max_per_group = st.slider("每组最多抓取", min_value=5, max_value=200, value=20, step=5)
    score_limit = st.slider("自动打分篇数", min_value=5, max_value=100, value=20, step=5)
    if days >= 365 and max_per_group < 50:
        st.caption("提示：时间范围大时，建议把每组抓取数量调到 50 以上，否则只会拿到最新的一小批。")
    source_labels = {"arXiv 预印本": "arxiv", "OpenAlex 期刊/会议": "openalex"}
    chosen_source_labels = st.multiselect(
        "文献来源",
        options=list(source_labels.keys()),
        default=list(source_labels.keys()),
    )
    sources = tuple(source_labels[x] for x in chosen_source_labels)
    chosen = st.multiselect(
        "盯哪些方向",
        options=list(GROUPS.keys()),
        default=list(GROUPS.keys()),
    )
    only_starred = st.checkbox("⭐ 只看收藏")
    only_readed = st.checkbox("✓ 只看已读")
    hide_read = st.checkbox("隐藏已读", value=False)
    min_score = st.slider("只看几分以上（0 = 全部）", min_value=0, max_value=10, value=0)
    sort_by_score = st.checkbox("按分数从高到低排", value=True)

    if st.button("🔄 立刻刷新（绕过缓存）"):
        st.cache_data.clear()
        st.rerun()
    st.caption("先在上方设置好研究方向，再点主区域的「开始抓取并打分」")

st.title("📡 论文雷达")
st.caption(f"{config['profile_name_zh']} · 最新论文")

if not GROUPS:
    st.info("还没有检索组：先在左边设置里填研究方向，点生成并确认保存。")
    st.stop()
if not chosen:
    st.info("在左边至少勾选一个方向，雷达才有东西可盯")
    st.stop()
if not sources:
    st.info("在左边至少勾选一个文献来源")
    st.stop()

# 流程：先设置方向，用户点按钮后才抓取，抓完立刻自动打分。
# 原理：不在打开页面时自动抓，避免方向没设好就浪费抓取和打分调用；
# 结果存 session_state，筛选/收藏等交互重跑页面时不重复抓取打分。
run_key = (tuple((name, GROUPS[name]) for name in chosen), days, max_per_group, sources)
if st.button("🚀 开始抓取并打分", type="primary"):
    with st.spinner("正在抓取最新论文…"):
        fetched = fetch_papers(run_key[0], days, max_per_group, sources)
    cache = load_scores()
    system_prompt = build_system_prompt(config)
    terms = rule_terms(config)
    api_key = os.environ.get("RADAR_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base = os.environ.get("RADAR_API_BASE", "https://api.openai.com/v1")
    model = os.environ.get("RADAR_MODEL", "gpt-4o-mini")
    todo = [p for p in fetched if paper_id(p) not in cache][:score_limit]
    if todo:
        progress = st.progress(0, text=f"正在打分 0/{len(todo)}")
        for i, p in enumerate(todo, 1):
            pid = paper_id(p)
            if api_key:
                try:
                    result = llm_score(p, system_prompt, api_key, base, model)
                    time.sleep(1.5)
                except Exception:
                    result = rule_score(p, terms)
            else:
                result = rule_score(p, terms)
            cache[pid] = result
            SCORES_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
            progress.progress(i / len(todo), text=f"正在打分 {i}/{len(todo)}")
        progress.empty()
    st.session_state["run_key"] = run_key
    st.session_state["papers"] = fetched
    st.session_state["scores"] = cache
    st.success(f"完成：抓到 {len(fetched)} 篇，已打分 {min(len(fetched), score_limit)} 篇")

if st.session_state.get("run_key") != run_key:
    st.info("先在左侧设置好研究方向并生成/选择检索组，然后点上方按钮开始抓取并打分。")
    st.stop()

papers = st.session_state["papers"]
scores = st.session_state["scores"]

# 改打分篇数只补打分，不重新抓取：打分篇数不进 run_key 指纹。
unscored = [p for p in papers if paper_id(p) not in scores]
scored_count = len(papers) - len(unscored)
if unscored and score_limit > scored_count:
    need = min(score_limit - scored_count, len(unscored))
    if st.button(f"✨ 按新篇数补打分（再打 {need} 篇，不重新抓取）"):
        system_prompt = build_system_prompt(config)
        terms = rule_terms(config)
        api_key = os.environ.get("RADAR_API_KEY") or os.environ.get("OPENAI_API_KEY")
        base = os.environ.get("RADAR_API_BASE", "https://api.openai.com/v1")
        model = os.environ.get("RADAR_MODEL", "gpt-4o-mini")
        progress = st.progress(0, text=f"正在补打分 0/{need}")
        for i, p in enumerate(unscored[:need], 1):
            if api_key:
                try:
                    result = llm_score(p, system_prompt, api_key, base, model)
                    time.sleep(1.5)
                except Exception:
                    result = rule_score(p, terms)
            else:
                result = rule_score(p, terms)
            scores[paper_id(p)] = result
            SCORES_FILE.write_text(
                json.dumps(scores, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            progress.progress(i / need, text=f"正在补打分 {i}/{need}")
        progress.empty()
        st.session_state["scores"] = scores
        st.rerun()
keyword = st.text_input("🔍 在标题和摘要里搜关键词", "")


def visible(p: dict) -> bool:
    pid = paper_id(p)
    if only_starred and pid not in state["starred"]:
        return False
    if hide_read and pid in state["read"]:
        return False
    if only_readed and pid not in state["read"]:
        return False
    if min_score > 0:
        info = scores.get(pid)
        if not info or info.get("score", 0) < min_score:
            return False
    if keyword and keyword.lower() not in (p["title"] + " " + p["summary"]).lower():
        return False
    return True


shown = [p for p in papers if visible(p)]
if sort_by_score:
    shown.sort(key=lambda p: scores.get(paper_id(p), {}).get("score", -1), reverse=True)
st.subheader(f"共 {len(shown)} 篇（全部抓取 {len(papers)} 篇）")

for p in shown:
    pid = paper_id(p)
    is_starred = pid in state["starred"]
    is_read = pid in state["read"]
    with st.container(border=True):
        col_title, col_btn = st.columns([8, 2])
        with col_title:
            read_mark = "✓ " if is_read else ""
            st.markdown(f"### {read_mark}[{p['title']}]({p['link']})")
            st.caption(
                f"{p['published'][:10]} · {'、'.join(p['authors'][:4])}"
                + (" 等" if len(p["authors"]) > 4 else "")
                + f" · 🏷️ {' / '.join(p['groups'])}"
                + f" · 来源 {p.get('source', 'arxiv')}"
                + (f" · {p['venue']}" if p.get("venue") else "")
                + (" · 🔓开放获取" if p.get("is_oa") else "")
            )
        with col_btn:
            if st.button("⭐ 已收藏" if is_starred else "☆ 收藏", key=f"star_{pid}"):
                if is_starred:
                    state["starred"].remove(pid)
                else:
                    state["starred"].append(pid)
                save_state(state)
                st.rerun()
            if st.button("✓ 已读" if is_read else "标为已读", key=f"read_{pid}"):
                if is_read:
                    state["read"].remove(pid)
                else:
                    state["read"].append(pid)
                save_state(state)
                st.rerun()

        info = scores.get(pid)
        if info:
            st.markdown(f"**相关性 {info['score']}/10** · {info['comment']}  `[{info.get('source', '')}]`")
        else:
            st.caption("尚未打分：超出本次自动打分篇数")

        with st.expander("看摘要"):
            st.write(p["summary"])
