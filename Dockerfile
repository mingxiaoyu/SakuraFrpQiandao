FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000 \
    SAKURAFRP_HEADLESS=true \
    SAKURAFRP_CAPTCHA_TIMEOUT=120

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && useradd --create-home --uid 10001 appuser

COPY --chown=appuser:appuser server.py config.py playwright_checkin.py ./

USER appuser

EXPOSE 8000

CMD ["python", "server.py"]
