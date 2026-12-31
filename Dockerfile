FROM python:3.15-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY config.py server.py ./
COPY botcleaner ./botcleaner

RUN useradd -m -u 10001 botuser && mkdir -p /app/data && chown -R botuser:botuser /app
USER botuser

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; p = os.getenv('PORT') or os.getenv('HEALTH_PORT') or '8080'; urllib.request.urlopen(f'http://127.0.0.1:{p}/health', timeout=4).read()"

CMD ["python", "-m", "botcleaner"]
