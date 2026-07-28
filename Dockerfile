FROM python:3.11-slim-bookworm

ENV HOME=/tmp \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app \
        --home-dir /nonexistent --shell /usr/sbin/nologin app

COPY pyproject.toml ./
COPY src/ ./src/

RUN python -m pip install ".[ui]" \
    && mkdir -p /app/var \
    && chown 10001:10001 /app/var

USER 10001:10001

EXPOSE 8501

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8501/_stcore/health', timeout=2).read()"]

CMD ["streamlit", "run", "src/failure_forensics/ui/app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", "--server.fileWatcherType=none", "--server.enableXsrfProtection=true", "--browser.gatherUsageStats=false"]
