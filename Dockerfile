FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install .

COPY docs/sample ./docs/sample
COPY db/init ./db/init
COPY evals ./evals

RUN useradd --create-home --uid 10001 app && mkdir -p /app/logs && chown app /app/logs
USER app

ENV DOCS_DIR=/app/docs/sample \
    EVALS_DIR=/app/evals \
    AUDIT_LOG_PATH=/app/logs/audit.jsonl \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import sys, urllib.request; sys.exit(urllib.request.urlopen('http://127.0.0.1:8000/healthz').status != 200)"

# Local/demo: index the documents at startup (idempotent), then serve MCP over streamable HTTP at /mcp.
# Production sets INGEST_ON_START=false: the CD pipeline indexes documents with the admin credentials, so the
# running server only ever holds the read-only DATABASE_URL.
CMD ["sh", "-c", "if [ \"${INGEST_ON_START:-true}\" = \"true\" ]; then erp-copilot ingest; fi && exec erp-copilot serve --transport http"]
