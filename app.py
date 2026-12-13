#!/usr/bin/env python3
"""
论文雷达 · 网页版（第三步提前到来）
====================================
用 Streamlit 把第一步的抓取脚本变成一个能点、能搜、能收藏的网页。

安装（只需要一次）：
    pip install streamlit

运行：
    streamlit run app.py
    然后浏览器打开 http://localhost:8501

功能：
    - 按关键词组、天数筛选 arXiv 最新论文（抓取逻辑直接复用 paper_radar.py）
    - 关键词搜索标题/摘要
    - ⭐ 收藏、✓ 标记已读，状态存在 radar_state.json 里，关掉重开不丢
    - 展开看摘要，标题点进去就是 arXiv 原文页

你会练到：模块导入复用、网页状态管理、缓存、把脚本变成应用。
下一步可以接第二步的大模型打分（README 里有路线图），分数直接显示在卡片上。
"""
from  paper_radar import KEYWORD_GROUPS, fetch_group
from radar_config import load_config,save_config
from query_expansion import expand_keywords
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st

# 复用第一步写好的抓取逻辑 —— 好代码不用写两遍
from paper_radar import KEYWORD_GROUPS, fetch_group


STATE_FILE = Path(__file__).with_name("radar_state.json")
SCORES_FILE = Path(__file__).with_name("scores.json")

st.set_page_config(page_title="论文雷达", page_icon="📡", layout="wide")

config = load_config()

# ---------------------------------------------------------------------------
# 收藏 / 已读状态：存成本地 JSON，重启不丢
# ---------------------------------------------------------------------------

def load_scores() -> dict:
    if SCORES_FILE.exists():
        try:
            return json.loads(SCORES_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}

def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {"starred": [], "read": []}
    return {"starred": [], "read": []}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# 抓取：加缓存，1 小时内重复打开不重复调 arXiv 接口（守规矩，也更快）
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner="正在从 arXiv 抓取最新论文…")
def fetch_papers(groups: tuple, days: int, max_per_group: int) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    seen: dict[str, dict] = {}
    for group_name in groups:
        for p in fetch_group(KEYWORD_GROUPS[group_name], max_per_group):
            try:
                pub = datetime.fromisoformat(p["published"].replace("Z", "+00:00"))
            except ValueError:
                continue
            if pub < cutoff:
                continue
            if p["arxiv_id"] in seen:
                seen[p["arxiv_id"]]["groups"].append(group_name)
            else:
                p["groups"] = [group_name]
                seen[p["arxiv_id"]] = p
    return sorted(seen.values(), key=lambda p: p["published"], reverse=True)


# ---------------------------------------------------------------------------
# 侧边栏：控制面板
# ---------------------------------------------------------------------------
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

    days = st.slider("抓最近几天", min_value=1, max_value=30, value=7)
    max_per_group = st.slider("每组关键词最多抓取", min_value=5, max_value=50, value=20, step=5)
    chosen_groups = st.multiselect(
        "盯哪些方向",
        options=list(KEYWORD_GROUPS.keys()),
        default=list(KEYWORD_GROUPS.keys()),
    )
    only_starred = st.checkbox("⭐ 只看收藏")
    only_readed= st.checkbox("✓ 只看已读")
    hide_read = st.checkbox("隐藏已读", value=False)
    min_score = st.slider("只看几分以上（0 = 全部）", min_value=0, max_value=10, value=0)
    sort_by_score = st.checkbox("按分数从高到低排", value=True)
    
    if st.button("🔄 立刻刷新（绕过缓存）"):
        st.cache_data.clear()
        st.rerun()
    st.caption("关键词组在 paper_radar.py 的 KEYWORD_GROUPS 里改；分数来自 scores.json，没分数先运行 score.py")

st.title("📡 论文雷达")
st.caption("AI × 油藏数值模拟 · arXiv 最新论文")

if not chosen_groups:
    st.info("在左边至少勾选一个方向，雷达才有东西可盯")
    st.stop()

papers = fetch_papers(tuple(chosen_groups), days, max_per_group)

# 关键词搜索
keyword = st.text_input("🔍 在标题和摘要里搜关键词（比如 saturation、history matching）", "")


def visible(p: dict) -> bool:
    if only_starred and p["arxiv_id"] not in state["starred"]:
        return False
    if hide_read and p["arxiv_id"] in state["read"]:
        return False
    if only_readed and p["arxiv_id"] not in state["read"]:
        return False
    if min_score > 0:
        info = scores.get(p["arxiv_id"])
        if not info or info.get("score", 0) < min_score:
            return False
    if keyword:
        
        haystack = (p["title"] + " " + p["summary"]).lower()
        if keyword.lower() not in haystack:
            return False
    
    return True


shown = [p for p in papers if visible(p)]
if sort_by_score:
    shown.sort(key=lambda p: scores.get(p["arxiv_id"], {}).get("score", -1), reverse=True)
st.subheader(f"共 {len(shown)} 篇（全部抓取 {len(papers)} 篇）")

# ---------------------------------------------------------------------------
# 论文卡片列表
# ---------------------------------------------------------------------------
for p in shown:
    pid = p["arxiv_id"]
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
            st.caption("尚未打分：先运行 score.py 给这批论文打分")
            
        with st.expander("看摘要"):
            st.write(p["summary"])
