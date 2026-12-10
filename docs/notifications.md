# 通用多项目飞书推送配置与用法（`notify`）

> 总览版使用说明（含全项目清单：`VentureAtlas` / `VoiceLoop` / `AI日报` 等）见 [projects/飞书推送服务使用说明.md](file:///Users/macmini/projects/飞书推送服务使用说明.md)。

为了避免在每个本地项目里重复写推送代码，本机抽了一层零外部依赖的统一 CLI：

- 可执行脚本：`~/.local/bin/notify`（Python 3 标准库实现）
- 全局配置文件：`~/.config/notify/config.env`（`chmod 600`，所有本地项目共用，不进任何 Git 仓库）

---

## 1. 30 秒接入飞书自定义机器人

1. 在飞书群右上角点击 **设置 → 群机器人 → 添加机器人 → 自定义机器人**，记下生成的 Webhook 地址（如开启「签名校验」，也记下密钥）。
2. 编辑 `~/.config/notify/config.env`，填入 `FEISHU_WEBHOOK_URL`（如开了签名校验再填 `FEISHU_WEBHOOK_SECRET`）：
   ```sh
   FEISHU_WEBHOOK_URL="https://open.feishu.cn/open-apis/bot/v2/hook/xxxxxxxx"
   FEISHU_WEBHOOK_SECRET=""

   # 可选：如果需要把「简报」和「异常告警」拆成两个不同的飞书群，可单独覆写
   # FEISHU_WEBHOOK_DIGEST=""
   # FEISHU_WEBHOOK_ALERT=""
   ```
3. 发送一条测试卡片验证连通性：
   ```sh
   ~/.local/bin/notify --test
   ```

---

## 2. 在任意项目中的调用方式

在脚本（如 VentureAtlas、GoalCal 或其他定时任务）里直接一行调用：

```sh
# 推送简报（blue 卡片 + 跳转按钮）
notify --channel digest --level info --source VentureAtlas \
  --title "投迹周报 · 12月7日–12月13日" \
  --body "**核心判断**：资金涌向具身卖铲层..." \
  --url "https://atlas.zhang.sarl/#digest=week:2026-W50" \
  --url-label "打开投迹简报"

# 推送故障告警（orange / red 卡片）
notify --channel alert --level warn --source GoalCal \
  --title "定时备份异常" \
  --body "昨夜同步返回非零退出码，请检查日志。"

# 从标准输入读取长 Markdown
cat summary.md | notify --title "今日复盘" --body-file -
```

### VentureAtlas 专用推送脚本

VentureAtlas 仓库内置了 [scripts/push_digest.py](../scripts/push_digest.py)，从 `var/radar.sqlite3` 抽取最新一期日报 / 周报 / 月报并附上直达链接推送到飞书：

```sh
python3 scripts/push_digest.py --period week --dry-run   # 先预览卡片内容
python3 scripts/push_digest.py --period week             # 实际推送
```
