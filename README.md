# Venture Atlas · 投迹

面向早期投资研究者的 **AI 硬件与 AI 应用项目发现雷达 + 一级市场资金动向观测台**。

[打开项目扫描与资金动向看板](pilot/radar.html)。本地浏览器可直接打开，包含「项目扫描」「资金流向（市场动态）」「信源与运行状态」三个视图，支持按赛道、发现路径、市场和信源筛选，并可在本地保存「关注 / 值得深挖 / 噪音 / 写得差」反馈并导出 JSON 回灌数据库。

## 已确定的主线与边界

- **主线定位**：首期打透 **AI 硬件** 与 **AI 应用** 两个赛道，面向中美及全球一手发布、开源社区、创业报道与投融资快讯，自动捞出原本不认识的新项目，按统一写作基线输出项目卡。
- **项目卡写作基线**：首段讲清产品**给谁用、能完成什么、哪项设计最有价值**，并用一个具体场景说明。发布、开源、众筹、融资与创始人动向进入时间线并附原文链接；商业证据不足的字段如实注明未知。
- **市场动态（资金流向）定位**：以独立视图汇总样本内观测到的一级融资事件（按细分方向、轮次、市场、投资方与原始金额字符串聚合，并写清“钱投向了什么产品形态”）。明确作为**方向性观测样本**，不冒充全市场精确统计。
- **首期暂缓项**：全市场宏观融资加总与汇率换算、SEC Form D 全量申报核对、宏观政策跟踪及看板视觉精细化（等核心发现与写卡质量验证通过后再迭代）。

## 自动化流水线运行（`radar.py`）

在项目根目录运行，仅依赖 Python 3.9+ 标准库与 `curl`，LLM 调用使用环境变量 `ANTHROPIC_BASE_URL` 与 `ANTHROPIC_API_KEY`（默认模型 `kimi-for-coding`，可通过 `ATLAS_LLM_MODEL` 覆盖）。默认写入 `var/radar.sqlite3`，命令前可加 `--db 路径` 隔离复现。

```sh
python3 radar.py collect
python3 radar.py screen --limit 160
python3 radar.py enrich --limit 18
python3 radar.py export --out pilot/radar.html
python3 radar.py stats
python3 radar.py import-feedback feedback.json
```

运行单元测试：

```sh
python3 -m unittest -v test_radar
python3 -m unittest -v test_atlas
```

## 文档索引

- [系统架构与需求口径（v2 雷达）](docs/architecture.md)
- [v1 实时发现与写卡质量验证报告](docs/discovery-validation-v1.md)（随验证生成）
- [第一轮投研审查与晨会案例（归档）](docs/pilot-review.md)
- [事件、证据与统计口径（归档）](docs/data.md)
- [每日运行与历史查询（归档）](docs/operations.md)
- [信源与 AIHOT 参考（归档）](docs/sources.md)
- [调研、验收与演示线索（归档）](docs/research.md)

## 第一轮融资口径回测（归档保留）

首轮探索围绕中美企业软件中后期融资的跨语言版本修订与区间回放展开，脚本为 [atlas.py](atlas.py)，测试与样本在 [test_atlas.py](test_atlas.py)、[pilot/reference.json](pilot/reference.json) 和 [pilot/投资研究回测.xlsx](pilot/投资研究回测.xlsx)，默认写入 `var/atlas.sqlite3`。

```sh
python3 atlas.py review
python3 atlas.py report 2025-06-04 2025-09-02 --as-of 2025-11-30
python3 atlas.py report 2025-09-02 2025-12-01 --as-of 2025-11-30 --reported
```

英文工作名 Venture Atlas，中文工作名「投迹」。
