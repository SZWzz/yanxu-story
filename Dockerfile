# syntax=docker/dockerfile:1.7
FROM node:22-alpine AS web-build
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm install --omit=dev --ignore-scripts
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ENV PIP_INDEX_URL=${PIP_INDEX_URL}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STORYOS_PROJECT_ROOT=/data/projects/default
WORKDIR /app
RUN addgroup --system storyos && adduser --system --ingroup storyos storyos
COPY pyproject.toml ./
COPY storyos ./storyos
COPY storyos_legacy ./storyos_legacy
COPY --from=web-build /src/dist ./frontend/dist
RUN pip install --no-cache-dir --disable-pip-version-check .
RUN mkdir -p /data/projects /data/backups /data/config && chown -R storyos:storyos /data /app
USER storyos
EXPOSE 8765
VOLUME ["/data"]
HEALTHCHECK --interval=10s --timeout=3s --retries=6 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=2)"
CMD ["python", "-m", "storyos", "--project", "/data/projects/default", "--host", "0.0.0.0", "--port", "8765"]
