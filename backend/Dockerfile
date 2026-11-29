FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

COPY backend/requirements.lock /app/requirements.lock
RUN --mount=type=cache,target=/root/.cache/pip pip install -r /app/requirements.lock
ARG INSTALL_CAPTURE_BROWSER=true
RUN if [ "$INSTALL_CAPTURE_BROWSER" = true ]; then python -m playwright install --with-deps chromium; fi \
    && rm -rf /var/lib/apt/lists/*

COPY backend /app/backend
COPY config /app/config
COPY facebook-mcp-server/*.py /app/facebook-mcp-server/

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home app \
    && mkdir -p /app/media /app/beat /home/app/.cache \
    && chown -R app:app /app /home/app

ENV HOME=/home/app
USER app

EXPOSE 8000

CMD ["uvicorn", "backend.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
