# DIMPLE AIOps 诊断服务镜像（FastAPI 薄封装：规则引擎 + 查库取证 + LLM 长尾兜底，无 ML）
#
# 内网改造版：本环境 ghcr.io 与 Docker Hub 均不可达，但 PyPI 与 Ubuntu 源可达，
# 故基础镜像改用本地 ubuntu:24.04，apt 装 Python3.12、pip 装 uv，依赖仍走 PyPI。
#
# 构建/运行：docker compose up -d --build
FROM ubuntu:24.04

WORKDIR /app
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONIOENCODING=utf-8 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

# 系统 Python 3.12 + pip（Ubuntu 源可达），再从 PyPI 安装 uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3.12 python3.12-venv python3-pip ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m pip install --no-cache-dir --break-system-packages uv

# 依赖锁文件 + 工程元数据先行（利用层缓存）
COPY backend/pyproject.toml backend/uv.lock backend/README.md ./
COPY backend/src ./src
# 仅拷贝配置模板；真实配置（含密钥）由挂载/环境变量注入，绝不打进镜像
COPY config/*.example ./config/

RUN uv sync --frozen --no-dev --extra api --extra log --extra mysql

EXPOSE 8000

# 存活 + 规则加载自检（对应 GET /healthz）
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)" || exit 1

CMD ["uvicorn", "ai_ops.api:app", "--host", "0.0.0.0", "--port", "8000"]
