# Stage 1: Build Bend (HVM2) constitutional judge binaries
FROM rust:1.100-slim AS bend-builder
RUN cargo install bend-lang hvm --locked

# Stage 2: Lean Python runtime with Bend + HVM2 binaries
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    PORT=8080 \
    HOST=0.0.0.0 \
    BEND_BIN=/usr/local/bin/bend \
    HVM_BIN=/usr/local/bin/hvm

RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && rm -rf /usr/local/lib/python*/site-packages/pip /usr/local/lib/python*/site-packages/pip-*.dist-info /usr/local/lib/python*/ensurepip /usr/local/bin/pip*

WORKDIR /srv/lan-party-board

COPY --from=bend-builder /usr/local/cargo/bin/bend /usr/local/bin/bend
COPY --from=bend-builder /usr/local/cargo/bin/hvm /usr/local/bin/hvm
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

COPY app ./app
COPY frontend ./frontend
COPY laws ./laws

RUN mkdir -p /data && useradd -r -u 10001 lanboard && chown -R lanboard:lanboard /srv/lan-party-board /data
USER lanboard

EXPOSE 8080
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

CMD ["/srv/lan-party-board/.venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
