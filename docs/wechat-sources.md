# 微信公众号信源

WechRss 由本机直接连接微信读书，可用个人微信扫码。它为每个订阅生成 RSS，包含标题、时间、摘要和原文链接。投迹读取 RSS 后沿用原有粗筛和建卡流程。 [WechRss 项目文档](https://github.com/johamwon/wechrss)

## 启动与授权

1. 启动 Docker Desktop，在仓库根目录运行以下命令。服务仅监听本机。

   ```sh
   docker compose -f services/wechrss/docker-compose.yml up -d --build
   ```

2. 打开 [WechRss 设置](http://127.0.0.1:8080/settings)，点击「微信扫码登录」，用个人微信扫码并在手机上确认。二维码过期后可在同一页重新生成。
3. 在 [添加公众号](http://127.0.0.1:8080/sources/new) 粘贴一篇该号的原文链接。初期可按 1440 分钟设置单个公众号的同步周期，每天更新一次。服务的微信读书请求间隔预设为 90 秒。
4. 把详情页的本机 Feed 地址和公众号名称填入项目根目录的 `sources.local.json`，每个号一条，格式见 [订阅配置示例](../sources.local.example.json)。随后运行 `python3 radar.py collect` 导入文章。

微信读书的目录接口有时只提供标题和日期。这时可在 WechRss 的「设置」中开启「自动补全」，分批获取原文链接。投迹会在每次运行 `collect` 时导入带原文链接的条目。

## WeWe RSS 添加读书账号报 502

旧 WeWe RSS 的添加账号接口依赖其项目运营的微信读书转发服务。转发接口返回 502 时，二维码会在扫码前就生成失败。请从上面的 WechRss 入口生成新二维码。 [WeWe RSS 转发说明](https://github.com/cooderl/wewe-rss/blob/main/README.md)

## 扫码成功后收到 `-2041`

这是微信读书在拉取文章时返回的风控或限频错误。WechRss 会暂停自动同步。请先打开官方微信读书 App，若有验证提示，完成后再手动同步一个公众号确认恢复。 [WechRss 故障说明](https://github.com/johamwon/wechrss#常见问题)

可通过投迹工作台的「收录链接」补录单篇，或运行 `python3 radar.py add "https://mp.weixin.qq.com/s/..."`。
