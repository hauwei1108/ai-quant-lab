#!/bin/sh
set -eu

phase="${1:-}"
mode="${2:-codex}"
case "$phase" in
    premarket|intraday) ;;
    *) echo "phase must be premarket or intraday" >&2; exit 2 ;;
esac
case "$mode" in
    codex|fallback) ;;
    *) echo "mode must be codex or fallback" >&2; exit 2 ;;
esac

root=/opt/aiql
input="$root/.paper-inputs/input.json"
premarket="$root/.paper-inputs/premarket.json"
output_dir="$root/.codex-output"
decision="$output_dir/paper-decision.json"
last_message="$output_dir/codex-result.json"
schema="$root/workspace/automation/schemas/agent-paper-codex-result-1.0.0.json"
codex_home=/home/aiql/.codex

test -s "$input"
install -d -m 0700 "$output_dir"
rm -f "$decision" "$last_message"
quant-cloud-runtime validate-agent-paper-input \
    --repository-root "$root" \
    --input-snapshot "$input" >/dev/null

if test "$mode" = fallback; then
    if test "$phase" = premarket; then
        python "$root/tools/ops/bin/ops.py" paper-decision submit \
            --phase premarket --action cash \
            --input-snapshot "$input" \
            --rationale "Official Codex did not return one valid decision before the deadline; remain cash." \
            --output "$decision" >/dev/null
    else
        python "$root/tools/ops/bin/ops.py" paper-decision submit \
            --phase intraday --action flatten \
            --input-snapshot "$input" \
            --rationale "Official Codex did not return one valid intraday decision before the deadline; flatten." \
            --output "$decision" >/dev/null
    fi
else
    prompt="$root/workspace/automation/prompts/agent-paper-$phase-1.2.0.md"
    test -s "$prompt"
    if test "$phase" = intraday; then test -s "$premarket"; fi
    test "${CODEX_PROXY_PORT:-}" = 8080
    install -d -m 0700 "$codex_home"
    cat >"$codex_home/config.toml" <<'TOML'
model_provider = "aws_paper_responses_proxy"

[model_providers.aws_paper_responses_proxy]
name = "AWS Paper Responses Proxy"
base_url = "http://127.0.0.1:8080/v1"
wire_api = "responses"

[shell_environment_policy]
inherit = "core"
exclude = ["OPENAI_API_KEY", "CODEX_HOME", "AWS_.*", "SHIOAJI_.*", "FINMIND_TOKEN"]
set = { PATH = "/opt/venv/bin:/opt/aiql/bin:/usr/local/bin:/usr/bin:/bin" }
TOML
    CODEX_HOME="$codex_home" codex --ask-for-approval never exec --ephemeral --strict-config --skip-git-repo-check \
        --model gpt-5.6-sol \
        --sandbox danger-full-access \
        --cd "$root" \
        --output-schema "$schema" \
        --output-last-message "$last_message" \
        --config 'model_reasoning_effort="high"' \
        - <"$prompt"
    python - "$last_message" "$decision" "$phase" <<'PY'
import base64
import hashlib
import json
import pathlib
import sys

source = pathlib.Path(sys.argv[1])
target = pathlib.Path(sys.argv[2])
phase = sys.argv[3]
value = json.loads(source.read_text(encoding="utf-8"))
if set(value) != {"status", "phase", "envelope_b64", "sha256"}:
    raise SystemExit("Codex result fields are invalid")
if value["status"] != "decision_ready" or value["phase"] != phase:
    raise SystemExit("Codex result phase/status is invalid")
raw = base64.b64decode(value["envelope_b64"], validate=True)
if not 0 < len(raw) <= 32768:
    raise SystemExit("Codex decision size is invalid")
if not target.is_file():
    raise SystemExit("Codex decision file is missing")
target_raw = target.read_bytes()
if not 0 < len(target_raw) <= 32768:
    raise SystemExit("Codex decision file size is invalid")
if hashlib.sha256(target_raw).hexdigest() != value["sha256"]:
    raise SystemExit("Codex decision digest is invalid")
if json.loads(raw) != json.loads(target_raw):
    raise SystemExit("Codex decision envelope does not match the CLI output")
PY
fi

quant-cloud-runtime validate-agent-paper-decision \
    --repository-root "$root" \
    --decision "$decision" \
    --input-snapshot "$input" \
    --require-runtime-image >/dev/null
chmod 0440 "$decision"
printf 'Agent Paper decision ready phase=%s mode=%s sha256=%s simulation=true live_effect=none\n' \
    "$phase" "$mode" "$(sha256sum "$decision" | awk '{print $1}')"
