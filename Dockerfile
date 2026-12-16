FROM python:3.12-slim-bookworm AS builder
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m pip uninstall -y pip

FROM python:3.12-slim-bookworm AS runtime
WORKDIR /app
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends --only-upgrade util-linux login passwd \
    && rm -rf /var/lib/apt/lists/* \
    && /usr/local/bin/python -m pip uninstall -y pip
ENV PATH="/opt/venv/bin:$PATH" PORT=8080
COPY --from=builder /opt/venv /opt/venv
COPY --chown=65532:65532 app.py logic.py ./
COPY --chown=65532:65532 templates ./templates
COPY --chown=65532:65532 static ./static
USER 65532
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8080\")}/healthz', timeout=3)" || exit 1
CMD ["sh", "-c", "exec gunicorn --preload --bind 0.0.0.0:${PORT:-8080} --workers 2 --threads 2 --graceful-timeout 20 app:app"]
