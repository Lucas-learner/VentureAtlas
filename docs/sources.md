# 候选信源与项目参考

以下是调研名单。批量访问方式、更新频率、历史可得性、订阅成本、公开展示权限逐源核实。

| 来源 | 用途及注意点 |
|---|---|
| 投中网、[IT 桔子](https://v8.itjuzi.com/) | 广覆盖发现、补历史轮次和别名。追溯报道原始出处，评估数据库批量接入授权。 |
| a16z、阿尔法公社、嘉程商业评论 | 同时观察大机构和早期机构。区分投资公告、组合介绍、访谈、转载和观点；优先验证小机构提供的独家项目。 |
| 被投公司官网、新闻稿、产品页、定价页 | 官方融资披露和产品证据分开采集。示例见 [OpenAI 融资公告](https://openai.com/index/accelerating-the-next-phase-ai/)，注意承诺资本与估值。 |
| SEC EDGAR、美国 Federal Register | 发行申报用于交易线索，监管文件用于政策。Form D 首次出售、申报和整轮完成分别记录；修订按同一发行核对增量，筛除基金募资等范围外发行。[Form D 说明](https://www.sec.gov/resources-small-businesses/capital-raising-building-blocks/what-form-d) · [SEC 统计口径](https://www.sec.gov/data-research/statistics-data-visualizations/regulation-d-offerings) |
| 国务院、发改委、证监会及重点地方政府 | 链接原文，跟踪政策状态、适用地域和影响对象。[创投政策实例](https://www.mee.gov.cn/zcwj/gwywj/202406/t20240620_1076246.shtml) |

首批可试 20～30 个来源，中美各包括综合媒体、公司和投资机构。按新增独家交易数、领先披露时间、错误与复核成本决定增删；对两国覆盖不均单独记录。

## AIHOT

[AIHOT 开源仓库](https://github.com/KKKKhazix/AIHOT)提供采集、去重聚簇、日报、后台纠错和评测设计。可参考其 RSS、网页、JSON、社交账号和脚本推送的来源组织方式。其示范信源以 AI 资讯为主，换成创投信源需重新验证。对照其近期相似报道检索和热度评分，本项目须保留低热度一手交易、跨月轮次和可审计的金额修订。尚未决定是否复用代码。
