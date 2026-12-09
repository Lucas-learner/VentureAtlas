# Venture Atlas · 投迹

面向早期投资研究者的 **AI 硬件与 AI 应用早期项目雷达 + 一级市场资金动向观测台**。

[打开公开只读看板](pilot/radar.html)，或运行 `python3 radar.py serve` 打开本地自用工作台（`http://127.0.0.1:8765/`，所有关注、已读、标噪、备注、1 页初筛备忘录与链接剪藏实时直写 SQLite，无需账号登录）。

## 核心设计

- **日 / 周 / 月简报（默认入口）**：自动聚合每日、每周、每月新增公司与融资脉冲，标出「本期重点」与可解释理由，支持一键复制 Markdown 贴入飞书 / Notion。
- **AIHOT 式零下拉交互 × GoalCal 极简视觉**：取消全部 `<select>` 下拉框，采用全局搜索 + 横向筛选胶囊 + 点击标签反选 + 按日期分组时间流 + 未读筛选 + 卡片/紧凑双视图；点击任意公司卡片或资金表公司名，右侧滑出**公司档案抽屉**，支持按需生成「1 页初筛备忘录（含约聊 5 问）」。
- **17 个内置信源（8 中文 + 9 海外）+ 微信 RSS 扩展**：内置覆盖 TechCrunch AI、SiliconANGLE、Tech.eu、Crunchbase News、Product Hunt、YC Launches、Show HN、Hackster.io、The Robot Report、投资界、投中网、极客公园、量子位、爱范儿、雷峰网、钛媒体、少数派；微信公众号可通过 `WeWe RSS` / `we-mp-rss` 写入 `sources.local.json`（参考 [sources.local.example.json](sources.local.example.json)）或用 `radar.py add <url>` 单篇剪藏。

## DeepSeek / LLM 配置（`.env`）

复制 [.env.example](.env.example) 为 `.env`（已加入 `.gitignore`）并填入 `DEEPSEEK_API_KEY`：

```sh
cp .env.example .env
```

`radar.py` 启动时会自动读取 `.env`。默认当存在 `DEEPSEEK_API_KEY` 时优先走 DeepSeek OpenAI 兼容接口（`https://api.deepseek.com/chat/completions`，默认模型 `deepseek-flash`），也支持通过 `ATLAS_SCREEN_MODEL` / `ATLAS_ENRICH_MODEL` / `ATLAS_DIGEST_MODEL` / `ATLAS_MEMO_MODEL` 分阶段指定模型，或无缝回退 Anthropic 兼容端点。

## 自动化流水线与每日脚本

在项目根目录运行，仅依赖 Python 3.9+ 标准库与 `curl`，默认写入 `var/radar.sqlite3`（可加 `--db 路径` 隔离复现）。

```sh
python3 radar.py collect --pages 3
python3 radar.py screen --limit 200 --batch-size 10 --workers 4
python3 radar.py enrich --limit 25 --workers 4
python3 radar.py digest --period all
python3 radar.py memo <project_id>
python3 radar.py add "https://mp.weixin.qq.com/s/..."
python3 radar.py serve --port 8765
python3 radar.py export --out pilot/radar.html
python3 radar.py stats
```

一键每日全流程脚本（输出写入 `var/daily.log`）：

```sh
./scripts/daily_run.sh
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
