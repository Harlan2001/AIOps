# AIOps 前端（Vue 3 + TypeScript + Vite）

面向银行内网的报错智能诊断工作台，替代原 Streamlit 演示页，通过 REST 对接 FastAPI 后端。

## 技术栈

Vue 3、TypeScript、Vite、Vue Router、Pinia、Ant Design Vue、ECharts、Axios。

## 本地开发

使用 Node.js 24（版本见仓库根目录 `.nvmrc`）。

```bash
npm ci
# 需先在本地启动后端：uvicorn ai_ops.api:app --port 8000
npm run dev
```

开发服务器默认运行在 http://localhost:5173 ，`/v1`、`/healthz` 已在 `vite.config.ts` 代理到 `127.0.0.1:8000`。

开发时打开 [新建会话](http://127.0.0.1:5173/diagnose)。业务巡检有异常时点击通知查看对应指标。没有业务异常时不补示例，接口失败时显示读取失败。模拟数据标明来源。

## 独立界面演示

在本目录执行 `npm run demo`，访问 [本机演示](http://127.0.0.1:5175/)。
演示入口为 [demo.js](demo.js)，只监听本机，使用独立端口和模拟接口，无后端代理。不要输入真实日志。页面显示“演示环境 · 模拟数据”。批量回放、确认查询、标注均不调用现场服务。体验两个平台时从设置切换。按 Ctrl+C 退出。

会话首页的巡检通知可跳到盘前、盘中或盘后指标，iQuant 另有盘前技术检查。两个平台的知识和经验修改使用当前标签页的 sessionStorage，刷新可恢复，关闭标签页后不保证保留。请勿填写凭据或现场敏感内容。

真实数据仍使用 `npm run dev`。如果监控统计和列表同时显示 GaussDB 不可用，请先检查服务健康、内网连接和对应数据库端口。规则与开盘快照可读不能证明诊断日志库可用。

## 质量检查与构建

```bash
npm run lint           # ESLint，警告也会失败
npm run test:coverage  # Vitest + 全源码覆盖率门禁
npm run build          # 类型检查 + 产物输出到 dist/
```

将 `dist/` 交由 Nginx 托管，配置示例见 `deploy/nginx.conf`；Nginx 同时反向代理 `/v1`、`/healthz` 到 FastAPI。所有依赖与字体均本地化，不引用外网 CDN，满足银行内网离线交付。

## 目录

```
src/
├─ api/          # Axios 封装与接口调用
├─ components/   # 结果卡片、图表等通用组件
├─ constants/    # 错误来源等常量
├─ layouts/      # 整体布局、会话导航与平台标识
├─ router/       # 路由
├─ stores/       # Pinia 状态
├─ types/        # contract.ts 对应后端数据，conversation.ts 描述浏览器会话
├─ utils/        # 跨页面共享的纯函数
└─ views/        # 诊断、批量、看板、实时监控、盘前检查及各自专用逻辑
```

## 双平台巡检联动验收

在项目根目录执行 `uv --directory backend sync --locked --extra api --extra log`，再到 frontend 执行 `npm ci` 和 `npx playwright install chromium`。最后运行 `npm run test:inspections`。若 Python 安装在其他位置，可通过 `npm run test:inspections -- <解释器路径>` 指定。

脚本使用独立演示端口和临时模拟数据，通过 TestClient 调用巡检接口，不启动真实服务生命周期。浏览器安装需要可用的下载源。
