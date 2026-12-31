# Stage 1: Build the browser workspace
FROM node:22-alpine AS frontend

WORKDIR /build

# Install the locked Vite build dependencies before copying the source.
COPY frontend/package.json frontend/package-lock.json ./frontend/
RUN npm ci --prefix frontend --no-audit --no-fund

# Copy frontend sources (node_modules and any stale output stay out of the context).
COPY frontend/ ./frontend/

# `build` runs the typecheck gate first, then Vite emits frontend/dist.
# Vite already minifies and content-hashes the JS/CSS, so no separate esbuild or
# html-minifier pass is needed (and `app.js`/`sw.js` are gone with the old shell).
RUN npm --prefix frontend run build

# Stage 2: Download browser libraries so the runtime needs no CDN
FROM python:3.11-slim AS vendor

WORKDIR /build

COPY scripts/vendor_assets.py scripts/vendor_lock.json ./scripts/
RUN python scripts/vendor_assets.py --dest /vendor

# Stage 3: Build the pinned local GGUF inference runtime
FROM python:3.11-slim AS llama-builder

ARG LLAMA_CPP_COMMIT=3d65c90d04d337e88f2b1f7f0061f40a5324e662

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    cmake \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN git clone --filter=blob:none https://github.com/ggml-org/llama.cpp.git /llama.cpp \
    && git -C /llama.cpp checkout "${LLAMA_CPP_COMMIT}" \
    && cmake -S /llama.cpp -B /llama.cpp/build \
        -DCMAKE_BUILD_TYPE=Release \
        -DGGML_NATIVE=OFF \
        -DLLAMA_BUILD_COMMON=ON \
        -DLLAMA_BUILD_SERVER=ON \
        -DLLAMA_BUILD_TESTS=OFF \
        -DLLAMA_BUILD_EXAMPLES=OFF \
        -DLLAMA_OPENSSL=OFF \
    && cmake --build /llama.cpp/build --config Release --target llama-server --parallel 2 \
    && cmake --install /llama.cpp/build --prefix /install \
    && mkdir -p /install/LICENSES/llama.cpp \
    && cp /llama.cpp/LICENSE /install/LICENSES/llama.cpp/LICENSE

# Stage 4: Install Python dependencies
FROM python:3.11-slim AS builder

WORKDIR /app

# Install Python packages.
# `requirements.txt` names `yanxu-harness`, which is a **local candidate** and is not on
# any index: the repository carries the one accepted wheel in `vendor/harness/`, this
# build verifies it against the pinned digest and stages it into a wheelhouse, and pip
# resolves the requirement from there. Never a PyPI version, never an absolute `file://`
# path from an author's machine, never a rebuild from the in-tree copy (plan §6).
COPY requirements.txt .
COPY vendor/harness ./vendor/harness
COPY vendor/plugin-sdk ./vendor/plugin-sdk
COPY scripts/harness_artifact_pins.py scripts/build_harness_wheel.py ./scripts/
COPY scripts/plugin_sdk_artifact_pins.py scripts/build_plugin_sdk_wheel.py ./scripts/
RUN pip install --no-cache-dir --upgrade pip setuptools wheel
RUN python scripts/build_harness_wheel.py --dest /wheelhouse
RUN python scripts/build_plugin_sdk_wheel.py --dest /wheelhouse
RUN pip install --no-cache-dir --prefix=/install --find-links /wheelhouse -r requirements.txt
# 外部工具（MCP，YMC07）是**可选**能力：默认镜像与之前完全一样，不含 MCP SDK，
# 未启用 MCP 时启动、写作与本地工具都不需要它。需要外部工具的部署显式打开：
#     docker build --build-arg INSTALL_MCP_EXTRA=true .
# 版本从同一份 pin 读出（不写第二处字面量），wheel 仍只来自 /wheelhouse，
# 因此不会从索引换装另一份 yanxu-harness；`mcp==2.3.0` 等额外依赖来自索引。
ARG INSTALL_MCP_EXTRA=false
RUN if [ "$INSTALL_MCP_EXTRA" = "true" ]; then \
      HARNESS_VERSION="$(python -c 'import sys; sys.path.insert(0, "scripts"); from harness_artifact_pins import HARNESS_VERSION as v; print(v)')" && \
      pip install --no-cache-dir --prefix=/install --find-links /wheelhouse "yanxu-harness[mcp]==${HARNESS_VERSION}"; \
    fi
# 原生向量检索加速（sqlite-vec）：官方镜像默认启用，与 pyproject.toml#[retrieval-native] 同 pin；
# 若需纯 Python 回退镜像，构建时传 `--build-arg INSTALL_NATIVE_RAG=false`。
ARG INSTALL_NATIVE_RAG=true
RUN if [ "$INSTALL_NATIVE_RAG" = "true" ]; then \
      pip install --no-cache-dir --prefix=/install "sqlite-vec==0.1.9"; \
    fi
# Clean up unnecessary files to reduce image size (failures here are non-fatal)
RUN find /install -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true && \
    find /install -type f -name "*.pyc" -delete 2>/dev/null || true && \
    find /install -type d -name "tests" -exec rm -rf {} + 2>/dev/null || true && \
    find /install -type d -name "*.dist-info" -exec rm -rf {}/RECORD {}/direct_url.json {} + 2>/dev/null || true

# Stage 5: Final runtime image
FROM python:3.11-slim

WORKDIR /app

# llama-server uses OpenMP for its portable CPU backend.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=llama-builder /install /opt/llama
ENV PATH="/opt/llama/bin:${PATH}" \
    LD_LIBRARY_PATH="/opt/llama/lib" \
    STORYIDE_LLAMA_SERVER="/opt/llama/bin/llama-server"
RUN test -x /opt/llama/bin/llama-server && /opt/llama/bin/llama-server --version >/dev/null

# Copy only installed packages (no pip cache, no build artifacts)
COPY --from=builder /install /usr/local

# The backend serves exactly this directory: resolve_static_root() points at
# frontend/dist, so shipping the sources alongside it would not make them live.
COPY --from=frontend /build/frontend/dist ./frontend/dist
RUN rm -f ./frontend/dist/.src-digest.json

# Browser libraries, with their licence texts and notices
COPY --from=vendor /vendor ./frontend/dist/vendor

# Copy application files
COPY backend ./backend
COPY mcp_server ./mcp_server
COPY skills ./skills
COPY config.yaml .
COPY VERSION .
# License texts and notices must travel with the image:
# the project's AGPL license and all third-party notices.
COPY LICENSE .
COPY docs/licenses ./docs/licenses
RUN rm -rf ./docs/licenses/README.md ./docs/licenses/historical
COPY run.py .
COPY pyproject.toml .
COPY themes ./themes
COPY locales ./locales

# Create runtime directories (never bake host plugins/ state or dev sources into the image)
RUN mkdir -p data plugins

# Expose port (default, can be overridden)
EXPOSE 8000

# Set default port (can be overridden via environment variable)
ENV PORT=8000

# Health check (uses PORT env var)
HEALTHCHECK --interval=60s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://localhost:{os.getenv(\"PORT\", \"8000\")}/health')"

# Run the application (shell form to allow environment variable expansion)
# Use exec to replace shell with uvicorn (receives SIGTERM directly for graceful shutdown)
CMD exec uvicorn backend.main:app --host 0.0.0.0 --port $PORT --timeout-graceful-shutdown 2
