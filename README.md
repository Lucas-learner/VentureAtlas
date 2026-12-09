# Venture Atlas · 投迹

面向早期投资研究者的 **AI 硬件与 AI 应用早期项目雷达 + 一级市场资金动向观测台**。

[打开看板](pilot/radar.html)。本地浏览器可直接打开，采用轻量浅色/深色极简界面，包含「项目扫描」「资金流向」「信源状态」三个视图，支持按近 7 天/30 天、赛道、主体类型（创业团队/大厂新品/个人开源）、发现路径、市场与信源筛选，并在本地记录「关注」「值得跟进 / 标为噪音」「卡片待改与备注」后导出 JSON 回灌数据库。

## 已确定的主线与边界

- **主线定位**：首期打透 **AI 硬件** 与 **AI 应用** 两个赛道，对标阿尔法公社、嘉程资本等早期机构周报口径，兼顾具身机器人、穿戴硬件、世界模型与物理 AI、企业工作流 Agent、垂直行业应用及 Agent 安全/语音配套。
- **项目卡格式**：卡片采用“一句话定位（≤32 字）+ 核心设计与具体场景（2 句、65–110 字正常字重）+ 1 句待核验缺口”三层速读结构；时间线与原文链接折叠保留用于核验。
- **主体分层**：明确区分 `创业团队`、`大厂新品` 与 `个人开源`，避免大厂消费硬件或个人极客实验淹没早期团队。
- **资金流向定位**：以独立视图展示采集窗口内观测到的一级市场融资动向（细分赛道分布、投资轮次、高频投资方、市场分布与产品形态与业务），明确作为样本内方向性观测，不冒充全市场宏观统计。

## 自动化流水线运行（`radar.py`）

在项目根目录运行，仅依赖 Python 3.9+ 标准库与 `curl`，LLM 调用使用环境变量 `ANTHROPIC_BASE_URL` 与 `ANTHROPIC_API_KEY`（默认模型 `kimi-for-coding`，可通过 `ATLAS_LLM_MODEL` 覆盖）。默认写入 `var/radar.sqlite3`，命令前可加 `--db 路径` 隔离复现。

```sh
python3 radar.py collect --pages 3
python3 radar.py screen --limit 160 --batch-size 10 --workers 3
python3 radar.py enrich --limit 28 --workers 3
python3 radar.py export --out pilot/radar.html
python3 radar.py stats
python3 radar.py import-feedback radar-feedback.json
```

运行单元测试：

```sh
python3 -m unittest -v test_radar
python3 -m unittest -v test_atlas
```

## 文档索引

- [VC 周报筛选口径对标（阿尔法公社、嘉程资本等）](docs/vc-weekly-benchmark.md)
- [v2 前端设计规范（参考 GoalCal 审美体系）](docs/ui-design-spec.md)
- [v2 30 天拉通验证与改版报告](docs/discovery-validation-v2.md)
- [系统架构与需求口径（v2 雷达）](docs/architecture.md)
- [v1 实时发现与写卡质量验证报告（归档）](docs/discovery-validation-v1.md)
- [第一轮投研审查与晨会案例（归档）](docs/pilot-review.md)

## 第一轮融资口径回测（归档保留）

首轮探索围绕中美企业软件中后期融资的跨语言版本修订与区间回放展开，脚本为 [atlas.py](atlas.py)，测试与样本在 [test_atlas.py](test_atlas.py)、[pilot/reference.json](pilot/reference.json) 和 [pilot/投资研究回测.xlsx](pilot/投资研究回测.xlsx)，默认写入 `var/atlas.sqlite3`。

英文工作名 Venture Atlas，中文工作名「投迹」。
