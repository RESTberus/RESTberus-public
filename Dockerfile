############################
# Builder: resolve deps + venv
############################
FROM ghcr.io/astral-sh/uv:trixie-slim AS builder

# uv-managed interpreter lives in a fixed dir so it can be copied to runtime.
ENV UV_PYTHON_INSTALL_DIR=/python \
    UV_PYTHON_PREFERENCE=only-managed \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

WORKDIR /app

# Pin the interpreter (restberus/.python-version → 3.14t) and install it.
COPY restberus/.python-version ./
RUN uv python install

# Resolve dependencies first for better layer caching. Server deps only:
# no --extra graphs, no dev group.
COPY restberus/pyproject.toml restberus/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

# Install the project itself (non-editable so it lands in site-packages).
COPY restberus/ ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable \
    && rm -rf build *.egg-info

############################
# Runtime
############################
FROM debian:trixie-slim AS runtime

ARG TARGETARCH
ARG HELM_VERSION=v3.16.4

# helm CLI (HelmManager shells out to it) + CA certs for in-cluster TLS.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && curl -fsSL "https://get.helm.sh/helm-${HELM_VERSION}-linux-${TARGETARCH}.tar.gz" -o /tmp/helm.tgz \
    && tar -xzf /tmp/helm.tgz -C /tmp \
    && mv "/tmp/linux-${TARGETARCH}/helm" /usr/local/bin/helm \
    && rm -rf /tmp/helm.tgz "/tmp/linux-${TARGETARCH}" \
    && apt-get purge -y --auto-remove curl \
    && rm -rf /var/lib/apt/lists/*

# Non-root runtime user; /data is the SQLite volume mount point.
RUN useradd --uid 1000 --create-home restberus \
    && mkdir -p /data \
    && chown -R restberus:restberus /data

# uv-managed interpreter + virtualenv + application code/assets from builder.
COPY --from=builder /python /python
COPY --from=builder /app /app

# Benchmark charts, specs and tool definitions the server reads at runtime.
COPY helm/ /app/helm/
COPY specs/ /app/specs/
COPY tools/ /app/tools/

ENV PATH="/app/.venv/bin:${PATH}" \
    RB_LISTEN_ADDRESS=0.0.0.0 \
    RB_LISTEN_PORT=8000 \
    RB_HELM_BASE_PATH=/app/helm \
    RB_SPECS_PATH=/app/specs \
    RB_TOOL_EXECUTABLES_PATH=/app/tools \
    RB_SCHEMA_DIRECTORY=/app/schema \
    RB_DATABASE_URL=sqlite:////data/jobs.sqlite3 \
    RB_LOGS_DIRECTORY=/logs

WORKDIR /app
USER restberus
EXPOSE 8000

VOLUME ["/data"]
VOLUME ["/logs"]

ENTRYPOINT ["restberus-server"]
