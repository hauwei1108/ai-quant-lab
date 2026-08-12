# syntax=docker/dockerfile:1.7
ARG GO_VERSION=1.26.5
FROM --platform=$BUILDPLATFORM golang:${GO_VERSION}-bookworm AS go-build

ARG TARGETOS
ARG TARGETARCH
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN go test ./internal/diagnosticpaper ./internal/opsruntime ./internal/paperrisk ./internal/cloudruntime ./cmd/quant-cloud-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-cloud-runtime ./cmd/quant-cloud-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-cloud-tool ./cmd/quant-cloud-tool && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-runtime ./cmd/quant-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-runtime-service ./cmd/quant-runtime-service && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/report ./cmd/report

FROM cgr.dev/chainguard/python:latest-dev@sha256:b08980b41611a3887dfca3823286a84b2b8557c70ec7f151265c1d53fd67c68e AS python-deps

USER 0
ARG SHIOAJI_VERSION=1.7.2
ARG PYYAML_VERSION=6.0.2
RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir "PyYAML==${PYYAML_VERSION}" "shioaji==${SHIOAJI_VERSION}"

FROM cgr.dev/chainguard/python:latest-dev@sha256:b08980b41611a3887dfca3823286a84b2b8557c70ec7f151265c1d53fd67c68e

USER 0
RUN apk add --no-cache ca-certificates libgomp libstdc++ tzdata && \
    addgroup -g 10001 aiql && \
    adduser -D -u 10001 -G aiql -h /home/aiql aiql
COPY --from=python-deps /opt/venv /opt/venv

RUN install -d -o aiql -g aiql /opt/aiql/bin /var/lib/aiql /run/aiql

WORKDIR /opt/aiql
COPY --chown=aiql:aiql tools ./tools
COPY --chown=aiql:aiql strategies ./strategies
COPY --chown=aiql:aiql workspace ./workspace
COPY --chown=aiql:aiql rules ./rules
COPY --chown=aiql:aiql agents ./agents
COPY --chown=aiql:aiql workflows ./workflows
COPY --from=go-build --chown=aiql:aiql /out/ /opt/aiql/bin/
COPY --chown=aiql:aiql deploy/container/entrypoint.sh /opt/aiql/bin/entrypoint
RUN chmod 0755 /opt/aiql/bin/entrypoint /opt/aiql/bin/quant-*

ENV PATH="/opt/venv/bin:/opt/aiql/bin:${PATH}" \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8 \
    AIQL_REPOSITORY_ROOT=/opt/aiql \
    AIQL_DB_PATH=/var/lib/aiql/runtime.sqlite3 \
    AIQL_HEALTH_PATH=/run/aiql/health.json

USER 10001:10001
ENTRYPOINT ["/opt/aiql/bin/entrypoint"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD ["/bin/sh", "-c", "quant-cloud-runtime check --environment \"$AIQL_ENVIRONMENT\" --db \"$AIQL_DB_PATH\" >/dev/null"]
