# syntax=docker/dockerfile:1.7
ARG GO_VERSION=1.26.5
FROM --platform=$BUILDPLATFORM golang:${GO_VERSION}-bookworm AS go-build

ARG TARGETOS
ARG TARGETARCH
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN go test ./internal/agentpaperexecution ./internal/opsruntime ./internal/paperrisk ./internal/cloudruntime ./internal/hosttool ./cmd/quant-cloud-runtime ./cmd/quant-host-tool && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-cloud-runtime ./cmd/quant-cloud-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-cloud-tool ./cmd/quant-cloud-tool && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-host-tool ./cmd/quant-host-tool && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-runtime ./cmd/quant-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-runtime-service ./cmd/quant-runtime-service && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/report ./cmd/report

FROM cgr.dev/chainguard/python:latest-dev@sha256:b08980b41611a3887dfca3823286a84b2b8557c70ec7f151265c1d53fd67c68e AS python-deps

USER 0
ARG PYYAML_VERSION=6.0.2
RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir "PyYAML==${PYYAML_VERSION}"

FROM --platform=$TARGETPLATFORM python:3.9.25-slim-bookworm@sha256:a02e9c5406c416c504d6c9a1a306ff4080c3173f1008d192f953bd20382a2d5c AS host-python-deps

WORKDIR /src
COPY . .
COPY deploy/host-broker/requirements.txt /requirements.txt
RUN python -m pip install --disable-pip-version-check --no-cache-dir "PyYAML==6.0.2" && \
    python tests/cloud/test_host_broker_gateway.py && \
    python tests/cloud/test_deployment_contract.py && \
    python -m unittest tools.backtest.tests.test_institutional_global_intraday && \
    python -m unittest tools.backtest.tests.test_foreign_positioning_runtime_parity && \
    python -m unittest tools.market.tests.test_market_cli.MarketCliTest.test_load_rows_relocates_cross_platform_snapshot_paths && \
    python -m unittest tools.market.tests.test_market_cli.MarketCliTest.test_shioaji_kbars_sync_dry_run_accepts_tmf_continuous_contracts && \
    python -m unittest tools.backtest.tests.test_backtest_cli.MinuteStructureResearchCliTests.test_run_uses_prior_complete_minute_day_and_exits_next_day_at_close && \
    python -m unittest tools.backtest.tests.test_backtest_cli.OfficialUsRiskLoaderTests && \
    python -m pip download --disable-pip-version-check --only-binary=:all: \
    --dest /wheelhouse --requirement /requirements.txt

FROM cgr.dev/chainguard/python:latest-dev@sha256:b08980b41611a3887dfca3823286a84b2b8557c70ec7f151265c1d53fd67c68e

USER 0
RUN apk add --no-cache ca-certificates libgomp libstdc++ tzdata && \
    addgroup -g 10001 aiql && \
    adduser -D -u 10001 -G aiql -h /home/aiql aiql
COPY --from=python-deps /opt/venv /opt/venv

RUN install -d -o aiql -g aiql /opt/aiql/bin /var/lib/aiql /run/aiql && \
    install -d -m 0755 /opt/aiql/host-broker/wheelhouse

WORKDIR /opt/aiql
COPY --chown=aiql:aiql tools ./tools
COPY --chown=aiql:aiql strategies ./strategies
COPY --chown=aiql:aiql workspace ./workspace
COPY --chown=aiql:aiql rules ./rules
COPY --chown=aiql:aiql agents ./agents
COPY --chown=aiql:aiql workflows ./workflows
COPY --chown=root:root deploy/host-broker/gateway.py deploy/host-broker/requirements.txt /opt/aiql/host-broker/
COPY --from=host-python-deps --chown=root:root /wheelhouse/ /opt/aiql/host-broker/wheelhouse/
COPY --from=go-build --chown=aiql:aiql /out/ /opt/aiql/bin/
COPY --chown=aiql:aiql deploy/container/entrypoint.sh /opt/aiql/bin/entrypoint
RUN sed -i 's/\r$//' /opt/aiql/bin/entrypoint /opt/aiql/host-broker/gateway.py /opt/aiql/host-broker/requirements.txt && \
    chmod 0755 /opt/aiql/bin/entrypoint /opt/aiql/bin/quant-* /opt/aiql/host-broker/gateway.py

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
