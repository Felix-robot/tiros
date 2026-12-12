#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"

base_url="${DEMO_BASE_URL:-http://localhost:${BACKEND_PORT:-8000}}"
runtime_dir="$DEMO_DATA_ROOT/runtime"
mkdir -p "$runtime_dir"

json_field() {
  python3 -c "import json,sys; print(json.load(sys.stdin)$1)"
}

token="$(
  curl --fail --silent --show-error \
    --request POST "$base_url/api/v1/login/access-token" \
    --header "Content-Type: application/x-www-form-urlencoded" \
    --data-urlencode "username=$FIRST_SUPERUSER" \
    --data-urlencode "password=$FIRST_SUPERUSER_PASSWORD" \
    | json_field '["access_token"]'
)"
auth_header="Authorization: Bearer $token"

session_id="$(
  curl --fail --silent --show-error \
    --request POST "$base_url/api/v1/agent/sessions" \
    --header "$auth_header" \
    --header "Content-Type: application/json" \
    --data '{"title":"本机完整 Demo smoke"}' \
    | json_field '["id"]'
)"
client_message_id="$(python3 -c 'import uuid; print(uuid.uuid4())')"
run_payload="$(python3 -c 'import json,sys; print(json.dumps({"message":{"client_message_id":sys.argv[1],"content":"帮我找懂高校 AI 产品的人，先创建需求并发布"},"client_context":{"locale":"zh-CN"}},ensure_ascii=False))' "$client_message_id")"
run_id="$(
  curl --fail --silent --show-error \
    --request POST "$base_url/api/v1/agent/sessions/$session_id/runs" \
    --header "$auth_header" \
    --header "Content-Type: application/json" \
    --header "Idempotency-Key: $client_message_id" \
    --data "$run_payload" \
    | json_field '["id"]'
)"

status=""
for _ in $(seq 1 60); do
  status="$(
    curl --fail --silent --show-error \
      "$base_url/api/v1/agent/runs/$run_id" \
      --header "$auth_header" \
      | json_field '["status"]'
  )"
  [[ "$status" == "AWAITING_APPROVAL" ]] && break
  [[ "$status" == FAILED* ]] && break
  sleep 1
done
if [[ "$status" != "AWAITING_APPROVAL" ]]; then
  echo "Agent run did not reach AWAITING_APPROVAL; status=$status" >&2
  exit 1
fi

curl --fail --silent --show-error \
  "$base_url/api/v1/agent/runs/$run_id/events" \
  --header "$auth_header" >"$runtime_dir/agent-smoke-events.txt"
grep -q "event: agent.approval.required" "$runtime_dir/agent-smoke-events.txt"

approval_row="$(
  demo_compose exec -T db psql --username postgres --dbname app \
    --tuples-only --no-align --field-separator '|' \
    --command "SELECT id, version FROM agent_approval WHERE run_id = '$run_id' LIMIT 1"
)"
approval_id="${approval_row%%|*}"
approval_version="${approval_row##*|}"
if [[ -z "$approval_id" || -z "$approval_version" ]]; then
  echo "Approval was not persisted" >&2
  exit 1
fi

decision_payload="$(python3 -c 'import json,sys; print(json.dumps({"version":int(sys.argv[1]),"reason":"本机 smoke 确认发布"},ensure_ascii=False))' "$approval_version")"
completed_status="$(
  curl --fail --silent --show-error \
    --request POST "$base_url/api/v1/agent/approvals/$approval_id:approve" \
    --header "$auth_header" \
    --header "Content-Type: application/json" \
    --data "$decision_payload" \
    | json_field '["status"]'
)"
if [[ "$completed_status" != "COMPLETED" ]]; then
  echo "Approved run did not complete; status=$completed_status" >&2
  exit 1
fi

published_count="$(
  demo_compose exec -T db psql --username postgres --dbname app \
    --tuples-only --no-align \
    --command "SELECT count(*) FROM agent_tool_call WHERE run_id = '$run_id' AND tool_name = 'publish_request' AND status = 'COMPLETED'"
)"
if [[ "$published_count" != "1" ]]; then
  echo "Publish tool did not succeed exactly once" >&2
  exit 1
fi

echo "Local demo smoke passed"
echo "ARQ worker processed run: $run_id"
echo "R2 approval published exactly once: $approval_id"
