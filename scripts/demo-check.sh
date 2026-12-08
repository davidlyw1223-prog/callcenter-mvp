#!/usr/bin/env bash
# Proves the local stack can finish a call and emit call.hangup.
# Does not claim PSTN, concurrent-call, or SLA coverage.
set -euo pipefail

BASE="${BASE:-http://127.0.0.1:8080}"
TOKEN="${ADMIN_TOKEN:-demo-admin-token}"
SINK="${SINK:-http://127.0.0.1:8090}"

auth=(-H "X-Admin-Token: ${TOKEN}" -H "Content-Type: application/json")

echo "waiting for FreeSWITCH sync"
ready=""
for _ in $(seq 1 60); do
  ready="$(curl -sf "${BASE}/api/health" || true)"
  if printf '%s' "$ready" | grep -Eq '"freeswitch"[[:space:]]*:[[:space:]]*"up"' \
    && printf '%s' "$ready" | grep -Eq '"synced"[[:space:]]*:[[:space:]]*true'; then
    break
  fi
  sleep 2
done
printf '%s\n' "$ready"
printf '%s' "$ready" | grep -Eq '"synced"[[:space:]]*:[[:space:]]*true'

echo "create and delete a temporary agent"
curl -sf -X POST "${auth[@]}" \
  -d '{"extension":"1008","display_name":"临时坐席","password":"agent1008","skill_id":1}' \
  "${BASE}/api/agents" >/dev/null
curl -sf -X DELETE "${auth[@]}" "${BASE}/api/agents/1008" >/dev/null

echo "originate IVR 9100 and send DTMF 1"
resp="$(curl -sf -X POST "${auth[@]}" \
  -d '{"destination":"9100","dtmf":"1","hold_sec":2}' \
  "${BASE}/api/demo/originate")"
printf '%s\n' "$resp"
uuid="$(printf '%s' "$resp" | python3 -c 'import json,sys; print(json.load(sys.stdin)["uuid"])')"

echo "wait for CDR ${uuid} with IVR digit 1 and its call.hangup webhook"
ok=0
for _ in $(seq 1 25); do
  if BASE="$BASE" TOKEN="$TOKEN" UUID="$uuid" python3 - << 'PY'
import json, os, sys, urllib.request
base, token, uuid = os.environ["BASE"], os.environ["TOKEN"], os.environ["UUID"]
def get(path):
    req = urllib.request.Request(base + path, headers={"X-Admin-Token": token})
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.load(response)
cdr = get("/api/cdrs/" + uuid).get("cdr") or {}
hooks = get("/api/webhooks?limit=40")["deliveries"]
hangup = any(
    item["event_type"] == "call.hangup" and item["payload"]["call"]["uuid"] == uuid
    for item in hooks
)
sys.exit(0 if cdr.get("ivr_digit") == "1" and cdr.get("hangup_cause") and hangup else 1)
PY
  then
    ok=1
    break
  fi
  sleep 1
done

if [ "$ok" != "1" ]; then
  echo "CDR or hangup webhook missing for ${uuid}" >&2
  curl -sf "${auth[@]}" "${BASE}/api/cdrs/${uuid}" >&2 || true
  echo >&2
  exit 1
fi

echo "sink:"
curl -sf "${SINK}/events" || true
echo
echo "demo-check ok"
