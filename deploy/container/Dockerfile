# syntax=docker/dockerfile:1.7
ARG GO_VERSION=1.26.5

FROM --platform=$BUILDPLATFORM node:24.14.0-alpine3.23@sha256:7fddd9ddeae8196abf4a3ef2de34e11f7b1a722119f91f28ddf1e99dcafdf114 AS dashboard-ui-build

WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts
COPY frontend/ ./
RUN npm run contract && npm run typecheck && \
    AIQL_DASHBOARD_WEB_OUT_DIR=/out/dashboard-web npm run build && \
    AIQL_DASHBOARD_WEB_OUT_DIR=/out/dashboard-web npm run verify:artifact

FROM --platform=$BUILDPLATFORM golang:${GO_VERSION}-bookworm AS go-deps

ARG TARGETOS
ARG TARGETARCH
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download

FROM go-deps AS runtime-go-build
ARG TARGETOS
ARG TARGETARCH
# The daily regression crosses the real Python Tool adapter before building.
RUN apt-get update && apt-get install -y --no-install-recommends python3 python-is-python3 && rm -rf /var/lib/apt/lists/*
COPY . .
RUN go test ./internal/agentpaper ./internal/paperday ./internal/operationlog ./internal/agentpaperexecution ./internal/opsruntime ./internal/paperrisk ./internal/multidaypaper ./internal/cloudruntime ./internal/hosttool ./cmd/quant-cloud-runtime ./cmd/quant-host-tool && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-cloud-runtime ./cmd/quant-cloud-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-cloud-tool ./cmd/quant-cloud-tool && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-host-tool ./cmd/quant-host-tool && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/quant-runtime ./cmd/quant-runtime && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/report ./cmd/report

RUN for package in agentpaper agentpaperexecution paperday paperrisk; do \
      CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go test -c -o /out/qa-$package.test ./internal/$package; \
    done
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go test -c -o /out/qa-portfolio.test ./cmd/quant-cloud-runtime

FROM go-deps AS dashboard-go-build
ARG TARGETOS
ARG TARGETARCH
COPY cmd/aiql-dashboard ./cmd/aiql-dashboard
COPY frontend/contract ./frontend/contract
COPY internal ./internal
COPY strategies ./strategies
COPY workspace ./workspace
COPY rules ./rules
COPY tools/ops/migrations ./tools/ops/migrations
COPY --from=dashboard-ui-build /out/dashboard-web/ /src/internal/dashboard/web/
RUN go test ./internal/dashboard ./cmd/aiql-dashboard && \
    CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -ldflags="-s -w" -o /out/aiql-dashboard ./cmd/aiql-dashboard

FROM registry.access.redhat.com/ubi9/python-314-minimal@sha256:638914ba78de063c53cb179342518a0b39abe910cc7d36d8a434b7c4d4fa81fd AS runtime-os-base
USER 0
# Discard the builder image's automatic /opt/app-root activation. The Runtime
# owns one explicit /opt/venv and does not retain the image's pip environment.
ENV BASH_ENV="" ENV="" PROMPT_COMMAND="" APP_ROOT="" HOME=/root \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
WORKDIR /root
# Refresh signed UBI packages for each candidate. ECR still gates the exact
# ARM64 child, while the targeted zlib probe covers a vendor-advisory gap.
# UBI minimal removes zoneinfo files while retaining tzdata's RPM metadata;
# reinstall restores the actual database needed by Python and Go.
RUN microdnf -y update && \
    microdnf -y --setopt=install_weak_deps=0 install \
      ca-certificates tzdata libgomp libstdc++ libatomic bash jq shadow-utils && \
    microdnf -y reinstall tzdata && \
    microdnf clean all && \
    rm -rf /opt/app-root /usr/libexec/s2i && \
    /usr/bin/python3.14 -c "from datetime import datetime,timedelta; from zoneinfo import ZoneInfo; assert datetime(2026,1,1,tzinfo=ZoneInfo('Asia/Taipei')).utcoffset() == timedelta(hours=8)"

FROM runtime-os-base AS zlib-rpm-build
ARG ZLIB_VERSION=1.3.2
ARG ZLIB_SHA256=bb329a0a2cd0274d05519d61c667c062e06990d72e125ee2dfa8de64f0119d16
RUN microdnf -y --setopt=install_weak_deps=0 install \
      gcc make rpm-build curl-minimal tar gzip patch findutils && \
    microdnf clean all && \
    install -d /root/rpmbuild/SOURCES /root/rpmbuild/SPECS \
      /root/rpmbuild/BUILD /root/rpmbuild/BUILDROOT /root/rpmbuild/RPMS /root/rpmbuild/SRPMS
COPY deploy/container/zlib/zlib.spec /root/rpmbuild/SPECS/zlib.spec
COPY deploy/container/zlib/zlib-1.3.2-cve-2026-85091.patch /root/rpmbuild/SOURCES/zlib-1.3.2-cve-2026-85091.patch
RUN curl --fail --silent --show-error --location \
      "https://zlib.net/fossils/zlib-${ZLIB_VERSION}.tar.gz" \
      --output "/root/rpmbuild/SOURCES/zlib-${ZLIB_VERSION}.tar.gz" && \
    printf '%s  %s\n' "$ZLIB_SHA256" "/root/rpmbuild/SOURCES/zlib-${ZLIB_VERSION}.tar.gz" | sha256sum --check && \
    rpmbuild -bb /root/rpmbuild/SPECS/zlib.spec && \
    install -d /out && \
    package=$(find /root/rpmbuild/RPMS -type f -name 'zlib-*.rpm' ! -name '*debuginfo*' ! -name '*debugsource*') && \
    test "$(printf '%s\n' "$package" | sed '/^$/d' | wc -l)" -eq 1 && \
    install -m 0644 "$package" /out/zlib-patched.rpm

FROM runtime-os-base AS runtime-python-base
COPY --from=zlib-rpm-build /out/zlib-patched.rpm /tmp/zlib-patched.rpm
RUN --mount=type=bind,source=tests/cloud/verify_zlib_error_state.py,target=/tmp/verify_zlib_error_state.py,readonly \
    rpm -Uvh --replacepkgs /tmp/zlib-patched.rpm && \
    rm -f /tmp/zlib-patched.rpm && \
    /sbin/ldconfig && \
    /usr/bin/python3.14 -B /tmp/verify_zlib_error_state.py && \
    rpm -q zlib

FROM runtime-python-base AS python-deps

USER 0
ARG PYYAML_VERSION=6.0.2
COPY tools/research-requirements.txt /research-requirements.txt
# Use the official ARM64/glibc wheel; source compilation is not an implicit
# fallback for a missing or incompatible research dependency.
RUN /usr/bin/python3.14 -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir \
      "PyYAML==${PYYAML_VERSION}" --only-binary=duckdb -r /research-requirements.txt && \
    /opt/venv/bin/python -m pip uninstall --yes pip && \
    /opt/venv/bin/python -c "import duckdb; c=duckdb.connect(); c.execute('create table dependency_check as select 1 as n'); assert c.execute('select sum(n) from dependency_check').fetchone() == (1,); c.close()"

# Preserve the approved SDK bytes after the upstream 1.7.3 distribution was
# removed. Only its checksum-locked wheelhouse is reused, never old Runtime code.
FROM 681311246911.dkr.ecr.ap-east-2.amazonaws.com/ai-quant-lab-runtime@sha256:623cfceb71b04d78d34afe0acb36647a3393866a51915b364feca1738f70de91 AS host-broker-wheelhouse

FROM --platform=$TARGETPLATFORM python:3.9.25-slim-bookworm@sha256:a02e9c5406c416c504d6c9a1a306ff4080c3173f1008d192f953bd20382a2d5c AS host-python-deps

# Workflow shell tests use jq, as does the GitHub runner. This dependency stays
# in the build/test stage; only the broker wheelhouse is copied to the Runtime.
RUN apt-get update && apt-get install -y --no-install-recommends jq && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY . .
COPY deploy/host-broker/requirements.txt /requirements.txt
COPY --from=host-broker-wheelhouse /opt/aiql/host-broker/wheelhouse/ /wheelhouse/
COPY deploy/host-broker/wheelhouse.sha256 /wheelhouse.sha256
RUN (cd /wheelhouse && sha256sum --check /wheelhouse.sha256) && \
    python -m pip install --disable-pip-version-check --no-cache-dir --no-index --find-links=/wheelhouse "PyYAML==6.0.2" && \
    python tests/cloud/test_host_broker_gateway.py && \
    python -B -m unittest tests.cloud.test_snapshot_worker tools.broker.tests.test_snapshot_failures && \
    python tests/cloud/test_agent_paper_operational_day.py && \
    python -m unittest tools.backtest.tests.test_sector_relative_performance && \
    python -m unittest tools.strategy.tests.test_strategy_cli.ProvisionalLifecycleTests && \
    python -m unittest tools.backtest.tests.test_institutional_global_intraday && \
    python -m unittest tools.backtest.tests.test_foreign_positioning_runtime_parity && \
    python -m unittest tools.market.tests.test_market_cli.MarketCliTest.test_load_rows_relocates_cross_platform_snapshot_paths && \
    python -m unittest tools.market.tests.test_market_cli.MarketCliTest.test_shioaji_kbars_sync_dry_run_accepts_tmf_continuous_contracts && \
    python -m unittest tools.backtest.tests.test_backtest_cli.MinuteStructureResearchCliTests.test_run_uses_prior_complete_minute_day_and_exits_next_day_at_close && \
    python -m unittest tools.backtest.tests.test_backtest_cli.OfficialUsRiskLoaderTests && \
    python -m pip download --disable-pip-version-check --only-binary=:all: --no-index --find-links=/wheelhouse \
    --dest /wheelhouse --requirement /requirements.txt

FROM --platform=$TARGETPLATFORM node:24.14.0-bookworm-slim@sha256:d8e448a56fc63242f70026718378bd4b00f8c82e78d20eefb199224a4d8e33d8 AS codex-deps

ARG CODEX_VERSION=0.149.1
RUN npm install --global --ignore-scripts "@openai/codex@${CODEX_VERSION}" && \
    npm install --global --ignore-scripts "@openai/codex-responses-api-proxy@${CODEX_VERSION}" && \
    codex-responses-api-proxy --help >/dev/null && \
    codex --version
# The npm launchers only dispatch official native executables. Preserve the
# complete Codex resource layout, but keep Node's bundled libraries out of the
# service image. Resolve the platform package exactly as the npm launcher does.
RUN native_root=$(node -p "require('path').join(require('path').dirname(require.resolve('@openai/codex-linux-arm64/package.json', {paths: ['/usr/local/lib/node_modules/@openai/codex']})), 'vendor/aarch64-unknown-linux-musl')") && \
    install -d /out && \
    cp -a "$native_root" /out/codex && \
    install -m 0755 /usr/local/lib/node_modules/@openai/codex-responses-api-proxy/vendor/aarch64-unknown-linux-musl/codex-responses-api-proxy/codex-responses-api-proxy /out/codex-responses-api-proxy && \
    test -x /out/codex/bin/codex-code-mode-host && \
    test -x /out/codex/codex-resources/bwrap && \
    test -x /out/codex/codex-resources/zsh/bin/zsh && \
    test -x /out/codex/codex-path/rg && \
    test -f /out/codex/codex-package.json && \
    test "$(/out/codex/bin/codex --version)" = "codex-cli ${CODEX_VERSION}" && \
    /out/codex-responses-api-proxy --help >/dev/null

FROM python:3.14.7-alpine3.23@sha256:6b8f06d04d5305c1d1288435388df9165ab41e681fae6439d6349d8053cc3f83 AS component-base

USER 0
RUN apk upgrade --no-cache && \
    apk add --no-cache ca-certificates tzdata && \
    addgroup -g 10001 aiql && \
    adduser -D -u 10001 -G aiql -h /home/aiql aiql
WORKDIR /opt/aiql

FROM component-base AS dashboard
LABEL org.aiql.component=dashboard
COPY --from=dashboard-go-build --chown=aiql:aiql /out/aiql-dashboard /opt/aiql/bin/aiql-dashboard
COPY --chown=aiql:aiql strategies ./strategies
COPY --chown=root:root deploy/host/aiql-dashboard-paper-run deploy/host/aiql-dashboard.service /opt/aiql/host-control/
ENV PATH="/opt/aiql/bin:${PATH}" HOME=/home/aiql
USER 10001:10001
ENTRYPOINT ["/opt/aiql/bin/aiql-dashboard"]

FROM runtime-python-base AS runtime
LABEL org.aiql.component=runtime
USER 0
# The running service never installs packages. Remove the bootstrap module;
# the inherited S2I pip environment was removed in runtime-os-base.
RUN /usr/bin/python3.14 -c "import pathlib,shutil,sysconfig; shutil.rmtree(pathlib.Path(sysconfig.get_path('stdlib'))/'ensurepip')"
RUN groupadd --gid 10001 aiql && \
    useradd --uid 10001 --gid aiql --create-home --home-dir /home/aiql aiql
COPY --from=python-deps /opt/venv /opt/venv
COPY --from=codex-deps /out/codex/ /opt/codex/
COPY --from=codex-deps /out/codex-responses-api-proxy /usr/local/bin/codex-responses-api-proxy
RUN ln -s /opt/codex/bin/codex /usr/local/bin/codex

RUN install -d -o aiql -g aiql /opt/aiql/bin /var/lib/aiql /run/aiql && \
    install -d -m 0755 /opt/aiql/host-broker/wheelhouse /opt/aiql/host-control

WORKDIR /opt/aiql
RUN ln -s /opt/aiql /src
COPY --chown=aiql:aiql AGENTS.md ./AGENTS.md
COPY --chown=aiql:aiql .gitattributes ./.gitattributes
COPY --chown=aiql:aiql tools ./tools
COPY --chown=aiql:aiql strategies ./strategies
COPY --chown=aiql:aiql workspace ./workspace
COPY --chown=aiql:aiql rules ./rules
COPY --chown=aiql:aiql agents ./agents
COPY --chown=aiql:aiql skills ./skills
COPY --chown=aiql:aiql workflows ./workflows
COPY --chown=aiql:aiql tests/cloud/test_agent_paper_operational_day.py ./tests/cloud/test_agent_paper_operational_day.py
COPY --chown=root:root scripts/check-paper.py ./scripts/check-paper.py
COPY --chown=root:root deploy/host-broker/gateway.py deploy/host-broker/snapshot_worker.py deploy/host-broker/requirements.txt /opt/aiql/host-broker/
COPY --chown=root:root deploy/host/aiql-agent-paper /opt/aiql/deploy/host/
COPY --from=host-python-deps --chown=root:root /wheelhouse/ /opt/aiql/host-broker/wheelhouse/
COPY --from=runtime-go-build --chown=aiql:aiql /out/ /opt/aiql/bin/
COPY --chown=aiql:aiql deploy/container/entrypoint.sh /opt/aiql/bin/entrypoint
RUN sed -i 's/\r$//' /opt/aiql/bin/entrypoint /opt/aiql/host-broker/gateway.py /opt/aiql/host-broker/requirements.txt /opt/aiql/deploy/host/aiql-agent-paper && \
    chmod 0755 /opt/aiql/bin/entrypoint /opt/aiql/bin/quant-* /opt/aiql/host-broker/gateway.py /opt/aiql/deploy/host/aiql-agent-paper

ENV PATH="/opt/venv/bin:/opt/aiql/bin:${PATH}" \
    HOME=/home/aiql \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8 \
    AIQL_REPOSITORY_ROOT=/opt/aiql \
    AIQL_DB_PATH=/var/lib/aiql/runtime.sqlite3 \
    AIQL_OPERATION_LOG_DB=/var/lib/aiql/operation-log.sqlite3 \
    AIQL_HEALTH_PATH=/run/aiql/health.json

USER 10001:10001
RUN python -c "import duckdb,importlib.util,ssl; from zoneinfo import ZoneInfo; assert ZoneInfo('Asia/Taipei').key == 'Asia/Taipei'; assert duckdb.sql('select 1').fetchone() == (1,); assert importlib.util.find_spec('pip') is None; assert ssl.create_default_context().cert_store_stats()['x509_ca'] > 0; print(ssl.OPENSSL_VERSION)" && \
    ! command -v node && codex --version && codex-responses-api-proxy --help >/dev/null
ENTRYPOINT ["/opt/aiql/bin/entrypoint"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD ["/bin/sh", "-c", "quant-cloud-runtime check --environment \"$AIQL_ENVIRONMENT\" --db \"$AIQL_DB_PATH\" >/dev/null"]
