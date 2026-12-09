# 微信公众号信源接入与主号安全配置说明

## 1. 为什么采用本地 `WeWe RSS` 桥接？

用浏览器 Agent 每天硬抓微信很容易触发登录和验证码风控；而本机通过 Docker 运行 `cooderl/wewe-rss-sqlite` 把公众号文章定时转成标准 `.atom` 订阅地址，再写入 `sources.local.json`，即可无缝进入 `radar.py collect` 的采集与公司档案归并链路。

---

## 2. 没有微信小号、只用主力微信的安全参数（已预置）

为了最大限度避免主力微信触发微信读书风控，[docker-compose.yml](../services/wewe-rss/docker-compose.yml) 已将参数压到极保守水平：
- `UPDATE_DELAY_TIME=90s`（两次抓取之间强制等待 90 秒）
- `CRON_EXPRESSION=15 7 * * *`（每天仅早上 7:15 自动拉取一次，绝不频繁轮询）
- 仅监听 `127.0.0.1:4000`，不暴露公网

**使用建议**：首次配置先只订阅 **5–8 个核心一级市场/硬科技号**（如阿尔法公社、智能涌现、嘉程商业评论、晚点 LatePost、机器之心），不要一次性塞几十个号。

---

## 3. 启动与扫码步骤

1. 确保 Mac 上的 **Docker Desktop** 已运行，然后启动服务：
   ```sh
   docker compose -f services/wewe-rss/docker-compose.yml up -d
   ```
2. 浏览器打开 `http://127.0.0.1:4000/`，填入 `services/wewe-rss/.env` 中的 `WEWE_AUTH_CODE` 登录管理页；
3. 点「账号管理 → 添加账号」，用微信扫一次码授权（微信读书登录态）；
4. 点「公众号源 → 添加」，粘贴任一篇该公众号的历史文章链接即可添加订阅；
5. 复制 [sources.local.example.json](../sources.local.example.json) 为根目录 `sources.local.json`（已加入 `.gitignore`），运行：
   ```sh
   python3 radar.py collect
   ```
   即可把订阅的公众号更新自动并入投迹。

## 4. 临时单篇补录（无需等定时任务）

平时刷微信看到单篇好文章，可直接运行：
```sh
python3 radar.py add "https://mp.weixin.qq.com/s/..."
```
或在本地工作台（`python3 radar.py serve`）点左下角 **`+ 收录链接`**。
