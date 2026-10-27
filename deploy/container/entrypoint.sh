#!/bin/sh
set -eu

for secret_name in FINMIND_TOKEN SHIOAJI_API_KEY SHIOAJI_SECRET_KEY; do
    secret_path="/run/secrets/$secret_name"
    if [ -f "$secret_path" ]; then
        secret_value=$(cat "$secret_path")
        export "$secret_name=$secret_value"
        unset secret_value
    fi
done

if [ "$#" -eq 0 ]; then
    set -- quant-cloud-runtime serve \
        --environment "$AIQL_ENVIRONMENT" \
        --db "$AIQL_DB_PATH" \
        --health "$AIQL_HEALTH_PATH"
    if [ "${AIQL_INITIALIZE_DB:-false}" = "true" ]; then
        set -- "$@" --initialize-if-missing
    fi
    # Paper serves the Dashboard read API beside its store (single owner).
    if [ -n "${AIQL_READ_API_SOCKET:-}" ]; then
        set -- "$@" --read-api-socket "$AIQL_READ_API_SOCKET" \
            --repository-root "$AIQL_REPOSITORY_ROOT" \
            --operation-log-db "$AIQL_OPERATION_LOG_DB"
    fi
fi

exec "$@"
