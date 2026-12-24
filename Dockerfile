FROM python:3.12-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    MCP_TRANSPORT=streamable-http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000 \
    SAKURAFRP_HEADLESS=true \
    SAKURAFRP_CAPTCHA_TIMEOUT=120

WORKDIR /app

# Minimal Chromium runtime dependencies for headless Debian 13 (trixie).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       libfontconfig1 \
       libfreetype6 \
       fonts-liberation \
       fonts-wqy-zenhei \
       libasound2t64 \
       libatk-bridge2.0-0t64 \
       libatk1.0-0t64 \
       libatspi2.0-0t64 \
       libcairo2 \
       libcups2t64 \
       libdbus-1-3 \
       libdrm2 \
       libgbm1 \
       libglib2.0-0t64 \
       libnspr4 \
       libnss3 \
       libpango-1.0-0 \
       libx11-6 \
       libxcb1 \
       libxcomposite1 \
       libxdamage1 \
       libxext6 \
       libxfixes3 \
       libxkbcommon0 \
       libxrandr2 \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*.deb

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --no-compile -r requirements.txt \
    && python -m playwright install --only-shell chromium

RUN useradd --create-home --uid 10001 appuser

COPY --chown=appuser:appuser server.py config.py playwright_checkin.py ./

USER appuser

EXPOSE 8000

CMD ["python", "server.py"]
