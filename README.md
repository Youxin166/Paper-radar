# 📡 论文雷达 Paper Radar

面向硕博研究生的文献盯梢工具：用中文描述你的研究方向，自动生成英文检索式，
从 arXiv 和 OpenAlex 抓取相关论文，用大模型给每篇打相关性分数、写中文点评，
在网页里按分数浏览、收藏、标已读。

> 设置方向 → 抓取并打分 → 网页浏览 → 收藏/已读，完整闭环。
> 先看高分论文，不用逐篇翻摘要。任何专业都能用，只需要在网页里点选和输入中文，
> 不用改代码、不用改配置文件。

## 功能

- **中文方向，自动扩展**：输入一段中文自然语言描述研究方向（越具体越好，
  可以写明偏好方法和不关心的方向），大模型理解意图后自动生成多组英文检索式，
  包含专业术语、同义词和缩写；生成结果先预览，确认后才保存
- **多来源抓取**：arXiv 预印本 + OpenAlex 期刊/会议论文，可自由勾选来源；
  跨来源按 DOI / 标题去重，开放获取的论文带 🔓 标签和合法全文链接
- **一键抓取并打分**：打开网页不自动抓取，先设方向，再点「开始抓取并打分」；
  时间范围（最近 7 天到 10 年）、每组抓取篇数、打分篇数都可调；
  调大打分篇数只补打未打分的论文，不重新抓取
- **相关性打分**：大模型按你的研究方向给标题 + 摘要打 0–10 分并写中文点评；
  接口失败时自动降级为关键词规则打分，分数旁标明来源（`llm` / `rule`）
- **打分缓存**：同一篇论文只打一次分，重复运行直接命中缓存，不重复花钱
- **网页浏览**：Streamlit 界面，支持按方向、关键词、最低分数筛选，
  按分数排序，⭐收藏 / ✓已读状态持久化保存，关掉重开不丢

## 快速开始（Docker，推荐）

需要先装好 [Docker Desktop](https://www.docker.com/products/docker-desktop/) 并启动。

```powershell
git clone https://github.com/Youxin166/Paper-radar.git
cd Paper-radar

# 1. 建数据文件（首次运行需要，之后配置/收藏/分数都存在这里）
New-Item config.json, radar_state.json, scores.json -ItemType File -ErrorAction SilentlyContinue

# 2. 建 .env 填入大模型 key（见下节；没有 key 也能跑，自动用规则打分）

# 3. 构建并启动
docker compose up -d --build
```

浏览器打开 http://localhost:8501 即可。常用命令：

```powershell
docker compose ps              # 看容器状态
docker compose logs -f         # 看日志
docker compose down            # 停止（数据文件保留在本地）
docker compose up -d --build   # 改代码后重新构建启动
```

国内拉取 Docker Hub 基础镜像可能超时，可在 Docker Desktop 的
Settings → Docker Engine 里配置 `registry-mirrors` 镜像加速。

## 快速开始（本地 Python）

需要 Python 3.10+。

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

浏览器打开 http://localhost:8501 。在网页侧边栏填写研究方向，
生成并确认检索组后，点「开始抓取并打分」。

## API key 配置

key 只存本地一份，**不要写进代码、不要提交到仓库**。
在项目根目录建 `.env` 文件：

```text
RADAR_API_KEY=你的key
RADAR_API_BASE=https://api.deepseek.com/v1
RADAR_MODEL=deepseek-chat
OPENALEX_API_KEY=
```

- `RADAR_*` 是大模型配置，接口兼容 OpenAI 格式即可，上例为 DeepSeek；
  不填也能跑，抓取照常，打分降级为规则打分，
  但「中文方向自动生成英文检索式」需要大模型
- `OPENALEX_API_KEY` 可选：OpenAlex 免费额度按 IP 共享，
  校园网等共享出口可能触发限流（429），申请免费 key 填上可避开
- Docker 启动时自动读取 `.env`；`.env` 已被 `.gitignore` 和
  `.dockerignore` 挡住，不进仓库、不进镜像

本地 Python 运行时，`.env` 不会自动载入，把 key 设进当前终端：

```powershell
$env:RADAR_API_KEY = "你的key"
$env:RADAR_API_BASE = "https://api.deepseek.com/v1"
$env:RADAR_MODEL = "deepseek-chat"
python -m streamlit run app.py
```

## 使用流程

1. 打开网页，侧边栏填写**方向名称**和**研究方向**（中文自然语言，
   例如「我做目标检测，主要关注小目标和遮挡场景，偏向 Transformer
   和轻量化方法，不太关心图像分类」）
2. 点「✨ 根据研究方向自动生成英文检索组」，预览生成结果，确认保存
3. 选择来源（arXiv / OpenAlex）、时间范围和篇数，点「🚀 开始抓取并打分」
4. 按分数浏览论文，收藏想精读的，标已读处理完的

## 项目结构

| 文件 | 作用 |
|---|---|
| `app.py` | Streamlit 网页：设置方向、抓取打分、筛选排序、收藏已读 |
| `paper_radar.py` | arXiv 抓取器：调 API、解析 XML、去重 |
| `openalex_source.py` | OpenAlex 抓取器：期刊/会议论文、摘要重建、开放获取标签 |
| `query_expansion.py` | 中文研究方向 → 英文检索组（大模型意图扩展） |
| `score.py` | 打分器：大模型 / 规则打分，结果缓存到 `scores.json` |
| `radar_config.py` | 配置读写：`config.json` 由网页自动维护，用户不用手改 |
| `config.example.json` | 配置模板，仓库只带模板，个人 `config.json` 不提交 |
| `Dockerfile` / `docker-compose.yml` | Docker 部署：镜像配方与启动参数 |

架构上分三层：界面层只负责点选和中文输入，配置层把方向存成中性的英文检索式，
引擎层按来源适配器抓取、统一成同一种论文格式再打分展示。
加新来源只需写一个适配器，不动界面和打分。

## 设计细节

- **故障隔离**：某个来源或某组关键词抓取失败、大模型接口挂掉，
  都不拖死全场，降级继续跑并给出结果
- **守规矩地调 API**：arXiv 调用间隔 ≥ 5 秒，失败后退避重试，避免被限流（429）；
  OpenAlex 触发限流时立即返回并给出提示，不空转重试
- **生成与保存分离**：机器扩展检索式，人确认后才落盘，
  生成失败不污染已有配置
- **只存最贵的数据**：收藏/已读只存论文 ID，论文内容随时能重新抓
- **不假设外部数据干净**：标题清洗、大模型返回的 JSON 先抠出 `{...}` 再解析
- **key 不进镜像**：运行时从 `.env` 注入，镜像可以放心分享

## 说明

- arXiv 上是**预印本**，引用前注意区分是否已正式发表；
  OpenAlex 结果带期刊/会议名称和被引数，可辅助判断
- 当前配置是单用户一份，适合自己用或小范围分享；
  公开部署给多人使用前需要做多用户配置隔离
