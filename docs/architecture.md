# Venture Atlas · 投迹 v2 架构与需求口径

## 1. 自上而下需求收敛

### 解决什么问题
1. **早期项目发现（核心）**：从国内外一手产品发布、硬件社区、创业报道与融资快讯中自动筛出值得研究的新团队（首期聚焦 **AI 硬件**、**AI 应用**），并用投研视角回答“给谁用、解决什么、哪项设计有价值、还缺什么商业证据”。
2. **一级市场资金流向观测（辅助视角）**：在不追求全市场统计精准度的前提下，直接呈现样本内观察到的钱流向哪些细分方向、轮次阶段、主要投资方，以及对应公司到底在卖什么产品。

### 首期边界（刻意不做）
- 不追求全市场覆盖率、精确跨币种加总或可比口径宏观图表（降级为方向性观测样本）。
- 不接入 SEC Form D 申报校验、国务院/发改委等宏观创投政策。
- 不在前端视觉美化上投入过多工程时间，优先把看板做成带筛选与人工反馈闭环的可用工具。

---

## 2. 首期 12 信源面板

| 信源 | 类型 | 分组 | 主要覆盖发现路径 |
|---|---|---|---|
| TechCrunch AI | RSS | `global_news` | 产品发布、融资动态 |
| SiliconANGLE | RSS | `global_news` | 企业 AI 应用发布、融资动态 |
| Tech.eu | RSS | `global_funding` | 欧洲一级市场融资动态 |
| Crunchbase News | RSS | `global_funding` | 一级市场融资动向 |
| Product Hunt | Atom | `launch` | 全球早期产品发布 |
| YC Launches | JSON API | `launch` | YC 早期项目发布 |
| Show HN | Algolia JSON | `launch` | 团队公开自用工具/开源首发 |
| Hackster.io | Atom | `hardware` | 开源硬件与边缘 AI 项目 |
| The Robot Report | RSS | `hardware` | 机器人与具身智能硬件/融资 |
| 投资界 Pedaily | HTML 列表 | `cn_vc` | 中国早期融资与行业动向 |
| 极客公园 GeekPark | RSS | `cn_tech` | 中国科技产品与创始人动向 |
| 量子位 QbitAI | RSS | `cn_tech` | 中国 AI 应用与硬件新品动态 |

---

## 3. SQLite 数据模型（`var/radar.sqlite3`）

- **`raw_items`**：原始采集记录。含 `url`（主键）、`source`、`source_group`、`title`、`published`（规范化至 `YYYY-MM-DD`）、`discovered`、`summary`、`extra_json`（如 Show HN 的 `story_url` 或 YC 的 `company` 字段）、`digest`、`triage_status`（`pending` / `keep` / `drop` / `drop_after_read`）、`triage_json`。
- **`projects`**：归并后的项目主档。含 `id`、`name`、`aliases_json`、`canonical_url`、`domain`（`AI 硬件` / `AI 应用` / 兼容历史基线的 `开发者工具`）、`sub_sector`、`market`、`lead`（按基线生成的首段）、`open_question`、`is_baseline`、`first_seen`、`updated_at`。
- **`signals`**：挂在项目下的时间线证据与融资快照。含 `project_id`、`raw_url`、`source`、`signal_date`、`signal_type`（`产品发布` / `开源硬件与社区` / `创始人动向` / `融资动态`）、`summary`、`evidence_url`、`evidence_label`、`funding_json`（`round` / `amount_raw` / `investors` / `summary`）。
- **`feedback`**：人工复核反馈闭环。含 `project_id`、`verdict`（`worth_digging` / `noise` / `bad_card` / `watch`）、`note`、`updated_at`。
- **`runs` & `llm_runs`**：采集批次状态与 LLM 调用 Token/耗时台账。

---

## 4. 流水线与验证口径

```text
collect (12 源采集)
  └─▶ screen (LLM 批量粗筛去噪，标明赛道/路径/是否含融资)
        └─▶ enrich (抓取一手正文/外链 + 按写作基线生成卡片与融资抽取 + 实体归并)
              └─▶ export (写入 var/radar_export.json 与自包含 pilot/radar.html)
```

验证关注的四个硬指标：
1. **信源信噪比**：各源采集数 → 粗筛保留率 → 精读二次淘汰率 → 实际入库项目数。
2. **发现能力**：是否稳定发现原本未知的早期 AI 硬件 / AI 应用团队。
3. **写卡合格率**：不经人工改写时，多少比例达到了“给谁用、完成什么、核心设计、具体场景、不编造”的写作基线。
4. **成本与耗时**：单轮采集、粗筛、精读的实际耗时与 LLM Token 消耗。
