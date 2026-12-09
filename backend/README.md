# AIOps Python 后端

后端提供规则诊断、数据采集、结果存储和 FastAPI 接口。

在本目录运行 `uv sync --locked --extra api` 安装依赖，运行 `uv run pytest` 执行测试。需要启动完整工作台时，使用仓库根目录的 `start.ps1`。工作区的配置、采集进度和报告从仓库根目录读取。
