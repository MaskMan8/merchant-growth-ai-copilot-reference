# 参考构建验收记录

| 环节 | 实测结果 |
|---|---|
| SQLite，pytest | 10 项通过 |
| PostgreSQL 16.16，pytest | 同一组 10 项通过，测试在隔离 schema 内运行 |
| React / TypeScript / Vite | 生产构建通过 |
| Chromium 浏览器 | 载入样例 → 看板显示 ¥980.00 → 诊断武汉 -¥150.00 → 切换期间出现缺上期数据提示；无页面脚本异常 |
| 外部模型 | 聊天接口、嵌入接口和故障回落使用模拟服务验证；未实测真实模型 |
| Docker Compose / 线上部署 | 提供配置，未执行 Docker 镜像构建、远端 CI 或线上部署 |

浏览器检查可以在全新 SQLite 数据库上复跑：先按 README 构建 UI 并启动服务，再安装 Playwright 与 Chromium 后运行 `python tests/browser_smoke.py`。若不是默认端口，设置 `APP_URL`。
