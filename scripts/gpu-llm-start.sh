#!/usr/bin/env bash
# Starts ollama-tailnet.sh on the GPU host in a detached tmux session, waits
# until the model is loaded, then points paperless' AI config at it.
# Rerunning while the session is up skips the start and only updates
# paperless, which is how to recover if the update step failed.
#
# One-time setup, in the macOS Keychain:
#   Tailscale admin -> Keys: reusable, ephemeral, pre-approved, tagged tag:gpu
#     security add-generic-password -a "$USER" -s gpu-llm-ts-authkey -w
#   paperless -> profile -> API auth token
#     security add-generic-password -a "$USER" -s paperless-api-token -w
#
# Usage:  PAPERLESS_URL=https://paperless.example ./gpu-llm-start.sh
# Stop:   ssh $GPU_HOST tmux kill-session -t gpu-llm   (the node logs out)

set -euo pipefail

GPU_HOST=${GPU_HOST:-anki-kirk.aibe.uni-erlangen.de}
# Must match BASE in ollama-tailnet.sh.
REMOTE_BASE=${REMOTE_BASE:-/data_slow/ih26ykel/ollama}
SESSION=gpu-llm
# The first run downloads Ollama and an ~19 GB model.
READY_TIMEOUT_MIN=${READY_TIMEOUT_MIN:-60}
: "${PAPERLESS_URL:?set PAPERLESS_URL, e.g. https://paperless.example}"

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*" >&2; }
die() { log "error: $*"; exit 1; }
secret() {
  security find-generic-password -a "$USER" -s "$1" -w 2>/dev/null \
    || die "Keychain item $1 missing, see the setup notes at the top of this script"
}

paperless_token=$(secret paperless-api-token)
here=$(cd "$(dirname "$0")" && pwd)

if ssh "$GPU_HOST" tmux has-session -t "$SESSION" 2>/dev/null; then
  log "${SESSION} already running on ${GPU_HOST}, not starting it again"
else
  log "starting ${SESSION} on ${GPU_HOST}"
  ssh "$GPU_HOST" "mkdir -p '$REMOTE_BASE' && chmod 700 '$REMOTE_BASE' && cat > '$REMOTE_BASE/ollama-tailnet.sh' && chmod 700 '$REMOTE_BASE/ollama-tailnet.sh'" \
    <"$here/ollama-tailnet.sh"
  # Over stdin, so the key never shows up in argv on either machine. The old
  # run.log goes too, or its "Ready." would end the wait below at once.
  secret gpu-llm-ts-authkey | ssh "$GPU_HOST" "umask 077 && rm -f '$REMOTE_BASE/run.log' && cat > '$REMOTE_BASE/.authkey'"
  # The trailing rm covers a run that dies before ollama-tailnet.sh deletes the key.
  ssh "$GPU_HOST" "tmux new-session -d -s $SESSION \"TS_AUTHKEY=file:$REMOTE_BASE/.authkey '$REMOTE_BASE/ollama-tailnet.sh' 2>&1 | tee '$REMOTE_BASE/run.log'; rm -f '$REMOTE_BASE/.authkey'\""
fi

log "waiting for the model to load (tail it: ssh ${GPU_HOST} tail -f ${REMOTE_BASE}/run.log)"
ready=$(ssh "$GPU_HOST" "
  for _ in \$(seq $(( READY_TIMEOUT_MIN * 6 ))); do
    # First, so a run that printed Ready and then died counts as failed.
    tmux has-session -t $SESSION 2>/dev/null || { tail -n 20 '$REMOTE_BASE/run.log' >&2; exit 1; }
    if grep -q '^Ready\.' '$REMOTE_BASE/run.log' 2>/dev/null; then
      grep -E '^  LLM (endpoint|model) ' '$REMOTE_BASE/run.log'; exit 0
    fi
    sleep 10
  done
  echo 'timed out' >&2; exit 1
") || die "${SESSION} did not become ready"

endpoint=$(awk '$2 == "endpoint" {print $3}' <<<"$ready")
model=$(awk '$2 == "model" {print $3}' <<<"$ready")
[[ -n $endpoint && -n $model ]] || die "could not parse endpoint/model from: ${ready}"
log "ready: ${model} at ${endpoint}"

api() {
  curl --fail --silent --show-error \
    --header "Authorization: Token ${paperless_token}" "$@"
}
config=$(api "${PAPERLESS_URL%/}/api/config/" | jq 'if type == "object" then .results else . end')
config_id=$(jq -er '.[0].id' <<<"$config")
# Refuse to guess if this paperless version names the AI settings differently.
jq -e '.[0] | has("llm_endpoint") and has("llm_model") and has("llm_backend")' <<<"$config" >/dev/null \
  || die "paperless config has no llm_* fields; set endpoint ${endpoint} and model ${model} in the UI"
api --request PATCH --header 'Content-Type: application/json' \
  --data "$(jq -n --arg e "$endpoint" --arg m "$model" '{llm_backend: "ollama", llm_endpoint: $e, llm_model: $m}')" \
  "${PAPERLESS_URL%/}/api/config/${config_id}/" >/dev/null
log "paperless now uses ${model} at ${endpoint}"
