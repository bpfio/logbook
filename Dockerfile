# Multi-stage ultra-fast lightweight Dockerfile for Logbook
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    TZ=Asia/Shanghai

WORKDIR /app

# Install uv for ultra-fast package installation
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# Copy project metadata
COPY pyproject.toml README.md ./

# Install dependencies into system Python
# (与 pyproject.toml dependencies 保持一致, 新增依赖两处同步)
RUN uv pip install --system \
    "pydantic>=2.10.0" \
    "asyncpg>=0.30.0" \
    "mcp>=1.0.0" \
    "rich>=13.8.0" \
    "httpx>=0.28.0" \
    "asyncssh>=2.20.0" \
    "click>=8.1.0"

# Copy application source
COPY src/ /app/src/
COPY sql/ /app/sql/
COPY scripts/backfill_embeddings.py /app/scripts/backfill_embeddings.py
# 金标文件随镜像分发: SSH 白名单壳内 `logbook eval` 无需额外挂载即可产出报告
COPY docs/golden_queries_taxbase.json /app/docs/golden_queries_taxbase.json

# Expose SSH (22) for Agent MCP & CLI access (Port 8000收敛至本地回环，消除LAN裸露)
EXPOSE 22

# Volume for persistent host keys and local data
VOLUME ["/app/data"]

CMD ["python", "-m", "logbook.ssh_server"]
