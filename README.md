# Venture Atlas · 投迹

面向早期投资研究者的 **AI 硬件与 AI 应用早期项目雷达 + 一级市场资金动向观测台**。

[打开公开只读看板](pilot/radar.html)，或运行 `python3 radar.py serve` 打开本地自用工作台（`http://127.0.0.1:8765/`，所有关注、已读、标噪和备注实时直写 SQLite，无需账号登录）。

## 核心设计

- **AIHOT 式零下拉交互 × GoalCal 极简视觉**：取消全部 `<select>` 下拉框，采用全局搜索 + 横向筛选胶囊 + 点击卡片标签反选 + 按日期分组时间流 + 未读筛选 + 卡片/紧凑双视图；点击任意公司卡片或资金表公司名，右侧滑出完整**公司档案抽屉**（含产品概览与重要历史时间线）。
- **免登录双模式**：
  - `radar.py serve`：私人本地工作台，支持「关注」「已读」「值得跟进 / 标为噪音」「卡片待改与备注」以及 `+ 收录链接` 实时写入 `var/radar.sqlite3`。
  - `radar.py export --out pilot/radar.html`：公开静态网页，自动隐藏内部标噪操作，访客「关注 / 已读」留在各自浏览器本地存储。
- **17 个内置信源（8 中文 + 9 海外）+ 本地微信 RSS 扩展**：内置覆盖 TechCrunch AI、SiliconANGLE、Tech.eu、Crunchbase News、Product Hunt、YC Launches、Show HN、Hackster.io、The Robot Report、投资界、投中网、极客公园、量子位、爱范儿、雷峰网、钛媒体、少数派；微信公众号可通过 `WeWe RSS` / `we-mp-rss` 写入 `sources.local.json`（参考 [sources.local.example.json](sources.local.example.json)）或用 `radar.py add <url>` 单篇剪藏。

## 自动化流水线运行（`radar.py`）

在项目根目录运行，仅依赖 Python 3.9+ 标准库与 `curl`，LLM 调用使用环境变量 `ANTHROPIC_BASE_URL` 与 `ANTHROPIC_API_KEY`（默认模型 `kimi-for-coding`，可通过 `ATLAS_LLM_MODEL` 覆盖）。默认写入 `var/radar.sqlite3`，命令前可加 `--db 路径` 隔离复现。

```sh
python3 radar.py collect --pages 3
python3 radar.py screen --limit 160 --batch-size 10 --workers 3
python3 radar.py enrich --limit 28 --workers 3
python3 radar.py add "https://mp.weixin.qq.com/s/..."
python3 radar.py serve --port 8765
python3 radar.py export --out pilot/radar.html
python3 radar.py stats
```

运行单元测试：

```sh
python3 -m unittest -v test_radar
python3 -m unittest -v test_atlas
```

## 文档索引

- [微信公众号信源接入与双模式说明](docs/wechat-sources.md)
- [VC 周报筛选口径对标（阿尔法公社、嘉程资本等）](docs/vc-weekly-benchmark.md)
- [前端设计规范（参考 GoalCal 审美体系）](docs/ui-design-spec.md)
- [v2 30 天拉通验证与改版报告](docs/discovery-validation-v2.md)
- [系统架构与需求口径（v2 雷达）](docs/architecture.md)
- [v1 实时发现与写卡质量验证报告（归档）](docs/discovery-validation-v1.md)
- [第一轮投研审查与晨会案例（归档）](docs/pilot-review.md)

## 第一轮融资口径回测（归档保留）

首轮探索围绕中美企业软件中后期融资的跨语言版本修订与区间回放展开，脚本为 [atlas.py](atlas.py)，测试与样本在 [test_atlas.py](test_atlas.py)、[pilot/reference.json](pilot/reference.json) 和 [pilot/投资研究回测.xlsx](pilot/投资研究回测.xlsx)，默认写入 `var/atlas.sqlite3`。

英文工作名 Venture Atlas，中文工作名「投迹」。
