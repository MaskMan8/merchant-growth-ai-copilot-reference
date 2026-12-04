# Merchant Growth AI Copilot
商家经营分析与增长决策智能工作台 · V4 教学参考实现

面向订单经营分析：导入示例 CSV 或自己的 UTF-8 CSV，清洗与保存订单、检查异常、按日期/城市/商品汇总，查看和修改订单。经营助手基于 SQL 查到的证据及规则出处，解释净销售额的变化。

## 5 分钟演示（无模型密钥）

准备 Python 3.12、Node.js 22。先构建前端，再启动后端：

```bash
python -m venv .venv
# Windows PowerShell：改用 .\.venv\Scripts\python.exe 替代下方 .venv/bin/python
.venv/bin/python -m pip install -r requirements-dev.txt
cd frontend
npm ci
npm run build
cd ..
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 http://127.0.0.1:8000 ，点 **载入样例订单**，再点 **生成分析报告**。Swagger 文档在 http://127.0.0.1:8000/docs 。

- 样例 8 条记录：6 条进入数据库，拒绝 1 条缺城市和 1 条重复 ID。
- 选择 2026-11-23 至 2026-11-29：本期净销售额 ¥980.00，退款 ¥200.00。
- 与紧挨着的上个等长窗口相比，净销售额从 ¥1,200.00 降到 ¥980.00。武汉贡献 -¥150.00，西安 -¥100.00，杭州 +¥30.00。城市和商品维度不可叠加。变化贡献不是因果判断。
- 把本期改为 2026-11-16 至 2026-11-22 再问同一个问题：系统提示缺少上期数据，不把缺失当作零。

默认数据库是本地 SQLite 文件 `merchant.db`。可以改为 `postgresql+psycopg://...`，或用 Docker Desktop 运行 `docker compose up --build` 使用 PostgreSQL。修改代码时可开另一个终端在 frontend 内运行 `npm run dev`（代理 /api 至 8000）。

## 模型与检索

默认无密钥运行。LangGraph 按「识别问题 → 调用固定只读工具 → 生成证据报告」运行。经营规则库支持关键词检索并显示出处；可选用兼容 OpenAI 接口的嵌入模型做语义检索。所有经营数字来自 SQL，不采信模型自己写的数字或 SQL。配置 `LLM_BASE_URL`（HTTPS，通常含 /v1）、`LLM_API_KEY`、`LLM_MODEL` 后，模型可根据证据提供独立标注的建议；配置 `LLM_EMBEDDING_MODEL` 后启用语义检索。不支持的 API 或超时会回落到可验证的本地结果。容器读取项目目录的 .env；本地运行时通过 shell 的环境变量配置。不要上传密钥。

演示只使用合成数据。默认接口没有账号、租户、权限分离和生产级请求配额，仅绑定本机使用；不要直接部署到公网或接入真实客户数据。启用外部模型时，问题、相关规则和汇总证据会发送到主动配置的服务。

## 验证和学习

- `.venv/bin/python -m pytest -q`：导入、重复、退款、缺窗、编辑、规则、模型模拟回归。
- `cd frontend && npm ci && npm run build`：前端类型检查和打包。
- CI 配置分别验证 SQLite、隔离 PostgreSQL 测试库和前端构建；文档不把 CI 配置等同于已在远端执行。
- [从零复刻验收表（不看源码版）](docs/REBUILD.md)

- [参考构建验收记录](docs/VERIFICATION.md)
