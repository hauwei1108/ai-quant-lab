# syntax=docker/dockerfile:1.7
ARG GO_VERSION=1.26.5
FROM --platform=$BUILDPLATFORM golang:${GO_VERSION}-bookworm AS go-build

ARG TARGETOS
ARG TARGETARCH
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-cloud-runtime ./cmd/quant-cloud-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-cloud-tool ./cmd/quant-cloud-tool && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-runtime ./cmd/quant-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-runtime-service ./cmd/quant-runtime-service && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/report ./cmd/report

FROM python:3.13.15-slim-trixie@sha256:ffb752e139c0a19692a43af8d8523b274222dd68eebad5d583b45c2201c6e30a

ARG SHIOAJI_VERSION=1.2.8
ARG PYYAML_VERSION=6.0.2

RUN apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends ca-certificates libgomp1 tzdata && \
    rm -rf /var/lib/apt/lists/* && \
    pip install --no-cache-dir "PyYAML==${PYYAML_VERSION}" "shioaji==${SHIOAJI_VERSION}"

RUN groupadd --gid 10001 aiql && \
    useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin aiql && \
    install -d -o aiql -g aiql /opt/aiql/bin /var/lib/aiql /run/aiql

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

ENV PATH="/opt/aiql/bin:${PATH}" \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8 \
    AIQL_REPOSITORY_ROOT=/opt/aiql \
    AIQL_DB_PATH=/var/lib/aiql/runtime.sqlite3 \
    AIQL_HEALTH_PATH=/run/aiql/health.json

USER 10001:10001
ENTRYPOINT ["/opt/aiql/bin/entrypoint"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD ["/bin/sh", "-c", "quant-cloud-runtime check --environment \"$AIQL_ENVIRONMENT\" --db \"$AIQL_DB_PATH\" >/dev/null"]
