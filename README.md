# 📡 论文雷达 · AI × 油藏数值模拟

一个给自己用的文献盯梢工具：每天从 arXiv 抓 AI × 油藏数值模拟方向的新论文，
用大模型给每篇打相关性分数、写中文点评，在网页里按分数浏览、收藏、标已读。

> 抓取 → 打分 → 网页 → 收藏/已读，完整闭环。先看高分论文，不用逐篇翻摘要。

## 功能

- **多方向抓取**：PINN、神经算子 / FNO、油藏模拟 + AI、历史拟合 + 深度学习、
  多孔介质流动 + ML、科学机器学习 / SciML、CO₂ 封存 + ML，共 7 组关键词
- **自动去重**：同一篇论文命中多组关键词时只存一份，挂多个方向标签
- **相关性打分**：大模型按标题 + 摘要打 0–10 分并给出中文点评；
  接口失败时自动降级为关键词规则打分，分数旁标明来源（`llm` / `rule`）
- **打分缓存**：同一篇论文只打一次分，重复运行直接命中缓存，不重复花钱
- **网页浏览**：Streamlit 界面，支持按方向、关键词、最低分数筛选，
  按分数排序，⭐收藏 / ✓已读状态持久化保存，关掉重开不丢

## 快速开始

需要 Python 3.10+。

```powershell
python -m pip install streamlit

# 1. 抓最近 7 天的新论文
python .\paper_radar.py --days 7

# 2. 给新论文打分（打过的走缓存）
python .\score.py --limit 20

# 3. 打开网页，先看高分
python -m streamlit run app.py
```

浏览器打开 http://localhost:8501 即可。

## 大模型打分（可选）

不设 API key 也能跑：`score.py` 会自动用规则打分。
想用大模型，把 key 设进当前终端的环境变量（**不要写进代码、不要提交到仓库**）：

```powershell
$env:RADAR_API_KEY = "你的key"
# 如果用 DeepSeek，再加两行：
$env:RADAR_API_BASE = "https://api.deepseek.com/v1"
$env:RADAR_MODEL = "deepseek-chat"
```

## 项目结构

| 文件 | 作用 |
|---|---|
| `paper_radar.py` | 抓取器：调 arXiv API、解析 XML、去重、存 `papers.json` / `papers.csv` |
| `score.py` | 打分器：大模型 / 规则打分，结果缓存到 `scores.json` |
| `app.py` | Streamlit 网页：筛选、排序、收藏、已读 |

三个程序不直接对话，靠 JSON 文件传话：`papers.json` → `scores.json` → 网页读取。
界面归 `app.py`，干活归另外两个文件。

## 设计细节

- **故障隔离**：某一组关键词抓取失败、或大模型接口挂掉，都不拖死全场，
  降级继续跑并给出结果
- **守规矩地调 API**：arXiv 调用间隔 ≥ 5 秒，失败后退避重试，避免被限流（429）
- **只存最贵的数据**：收藏/已读只存 arXiv ID，论文内容随时能重新抓
- **不假设外部数据干净**：标题清洗、大模型返回的 JSON 先抠出 `{...}` 再解析

## 说明

- arXiv 上是**预印本**，引用前注意区分是否已正式发表
- 想盯新方向：往 `paper_radar.py` 的 `KEYWORD_GROUPS` 里加一行即可
