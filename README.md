<div align="center">

<img src="assets/logo.svg" width="68" height="68" alt="投迹 · Venture Atlas" />

# 投迹 · Venture Atlas

**追踪早期 AI 硬件与应用的演进轨迹，与一级市场的资金流向。**

*An open-source early-stage AI radar, primary-market funding pulse, and investor tracker.*

<p>
  <a href="https://atlas.zhang.sarl/"><img src="https://img.shields.io/badge/Live-atlas.zhang.sarl-18181b?style=flat-square" alt="Live Site" /></a>
  <a href="https://atlas.zhang.sarl/#view=agent"><img src="https://img.shields.io/badge/Agent-llms.txt%20%7C%20JSON%20%7C%20RSS-27272a?style=flat-square" alt="Agent Ready" /></a>
  <img src="https://img.shields.io/badge/Python-3.9%2B%20Zero--Dep%20Core-27272a?style=flat-square" alt="Python 3.9+" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-3f3f46?style=flat-square" alt="MIT License" /></a>
</p>

<p>
  <a href="https://atlas.zhang.sarl/">在线看板</a> &nbsp;·&nbsp;
  <a href="https://atlas.zhang.sarl/#view=agent">Agent 接入</a> &nbsp;·&nbsp;
  <a href="https://atlas.zhang.sarl/feed.xml">RSS 订阅</a> &nbsp;·&nbsp;
  <a href="https://atlas.zhang.sarl/llms.txt">llms.txt</a> &nbsp;·&nbsp;
  <a href="docs/roadmap.md">路线图</a>
</p>

</div>

---

## 为什么做投迹

一级市场与早期 AI 产品的信号高度分散在中英文科技媒体、创投快讯、产品社区与公众号里。**投迹（Venture Atlas）** 是一套轻量、可自托管的开源投研情报系统——它每天自动从 20+ 公开信源采集、粗筛、精读建卡、归并跨源融资事件与投资机构，并生成可阅读的日/周/月简报与面向 AI Agent 的静态结构化数据接口。

没有繁杂的后台依赖，也没有臃肿的框架：核心引擎仅依赖 **Python 3.9+ 标准库 + SQLite**，前端为极简克制的单页静态产物，支持浅色 / 深色 / 跟随系统主题与移动端自适应。

---

## 核心模块

| 模块 | 能力说明 |
| --- | --- |
| **简报（日 / 周 / 月）** | 按产业主线与结构分化自动提炼核心趋势、代表公司与资金脉冲；支持 URL 直达（如 `#digest=week:2026-W50`）及一键复制链接 / Markdown。 |
| **项目库** | 聚焦 **AI 硬件** 与 **AI 应用** 细分赛道，支持零下拉横向筛选胶囊、实时搜索、卡片 / 紧凑双视图，点击任意项目滑出公司档案抽屉。 |
| **资金流向** | 45 天窗口跨源融资事件自动去重，按市场、赛道与轮次呈现一级市场资金流向。 |
| **机构追踪** | 内置全球与本土 VC / CVC 别名归并库（自动清洗括号注释与泛称噪声），查看活跃机构的赛道偏好、轮次分布与联合出手记录。 |
| **我的关注与私人笔记** | 公开站支持邮箱验证码无密码登录，云端同步关注清单与静默自动保存的私人研究笔记；本地工作台模式则直写 SQLite，无需登录。 |

---

## Agent 与开放数据接入

公开站点同步产出纯静态、匿名只读、免 API Key 的机器可读接口，每日 `08:30` 自动更新：

| 接入方式 | 入口地址 | 适用场景 |
| --- | --- | --- |
| **Agent Skill** | [`/skill/SKILL.md`](https://atlas.zhang.sarl/skill/SKILL.md) · [`/llms.txt`](https://atlas.zhang.sarl/llms.txt) | Claude / Cursor / Codex / OpenClaw 等 Agent 直接发现与调用 |
| **静态 JSON / Markdown** | [`/api/latest.json`](https://atlas.zhang.sarl/api/latest.json) · [`/api/digests.json`](https://atlas.zhang.sarl/api/digests.json) · [`/digests/week-latest.md`](https://atlas.zhang.sarl/digests/week-latest.md) | 脚本、工作流与二次分析 |
| **RSS 2.0** | [`/feed.xml`](https://atlas.zhang.sarl/feed.xml) | 阅读器、播客或自动化触发器订阅 |

---

## 工程设计亮点

- **零外部依赖核心**：数据采集、LLM 调度、实体去重、简报生成与静态导出全部封装在 [`radar.py`](radar.py)，仅需 Python 3.9+ 标准库与 `curl`。
- **双模式架构**：同一套代码同时支持 **公开静态站**（Nginx + 轻量 [`auth_server.py`](auth_server.py) 登录同步）与 **本地自用工作台**（`python3 radar.py serve`，所有标注与初筛备忘录直写本地 SQLite）。
- **极速首屏加载**：导出时自动拆分极轻首屏包 `/api/boot.json`（约 44 KB gzip）与全量数据包 `/api/latest.json`，首屏秒开后再后台静默水合。
- **多模型弹性回退**：通过 `ATLAS_LLM_PROVIDER` 支持按序自动回退（如 `kimi,codex,deepseek`），并允许分阶段指定不同模型。
- **可扩展信源体系**：内置 20+ 中英文核心科技与创投信源（TechCrunch AI、SiliconANGLE、Tech.eu、Crunchbase News、YC Launches、Product Hunt、Show HN、Hackster.io、The Robot Report、投资界、投中网、极客公园、量子位、爱范儿、雷峰网、钛媒体、少数派等），并支持本地轻量 WechRss 订阅微信公众号或 `radar.py add <url>` 手动剪藏。

---

## 快速开始

### 1. 配置环境变量

复制 [`.env.example`](.env.example) 为 `.env`（已被 `.gitignore` 忽略），填入你的模型 Key（默认优先 DeepSeek，也支持 Kimi / Codex CLI / Anthropic 兼容端点）：

```bash
cp .env.example .env
```

### 2. 运行数据流水线

默认写入 `var/radar.sqlite3`（可附加 `--db <path>` 隔离测试）：

```bash
# 采集 → 粗筛 → 精读建卡 → 生成日/周/月简报
python3 radar.py collect --pages 3
python3 radar.py screen --limit 200 --batch-size 10 --workers 4
python3 radar.py enrich --limit 25 --workers 4
python3 radar.py digest --period all

# 启动本地研究工作台（http://127.0.0.1:8765/）
python3 radar.py serve --port 8765

# 导出单文件离线版 + 公开站静态包（含 Agent 接口）
python3 radar.py export --out pilot/radar.html --agent-dir var/dist --base-url https://atlas.zhang.sarl
```

其他常用命令：

```bash
python3 radar.py memo <project_id>                 # 为指定项目生成 1 页初筛备忘录
python3 radar.py add "https://mp.weixin.qq.com/s/..."  # 单篇链接剪藏入库
python3 radar.py stats                             # 查看库内统计
```

### 3. 定时调度与发布

项目内置分级跑批脚本 [`scripts/daily_run.sh`](scripts/daily_run.sh) 与增量发布脚本 [`scripts/publish.sh`](scripts/publish.sh)：

| 任务 | 建议时间 | 命令 |
| --- | --- | --- |
| 日更采集与日报 | 每日 `08:30` | `./scripts/daily_run.sh --mode daily` |
| 周报定稿 | 每周一 `09:00` | `./scripts/daily_run.sh --mode weekly` |
| 月报定稿 | 每月 1 日 `09:15` | `./scripts/daily_run.sh --mode monthly` |
| 仅导出并发布 | 按需 | `./scripts/publish.sh` |

### 4. 运行测试

```bash
python3 -W error -m unittest -v test_atlas test_radar test_auth
```

---

## 文档索引

- [路线图与中长期演进计划](docs/roadmap.md)
- [系统架构与需求口径](docs/architecture.md)
- [前端设计规范](docs/ui-design-spec.md)
- [微信公众号信源接入说明](docs/wechat-sources.md)
- [通用飞书通知 CLI 配置](docs/notifications.md)
- [VC 周报筛选口径对标](docs/vc-weekly-benchmark.md)
- [v2 30 天拉通验证报告](docs/discovery-validation-v2.md)

---

<div align="center">
<sub>Venture Atlas · 投迹 — 基于公开科技媒体与一级市场信源自动整理，仅供参考，不构成投资建议。</sub><br />
<sub>Released under the <a href="LICENSE">MIT License</a>.</sub>
</div>
