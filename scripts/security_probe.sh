#!/usr/bin/env bash
# What a stranger on the network gets from the running stack. Only reads. The "before" and "after" files in
# docs/security/evidence/ come from here.   ./scripts/security_probe.sh [host]
set -u
HOST=${1:-localhost}
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "## Routes, without a session"
for path in /agent/traces /agent/memory /agent/memory/audit /agent/guardrails/summary /tasks/dlq/records \
            /telemetry/report /suppliers /inventory/products /inventory/orders /reporting/pipeline-runs/latest \
            /users /api/incidents /rfp/tickets /health; do
  printf '%-34s %s\n' "GET $path" "$(curl -s -m 20 -o /dev/null -w '%{http_code} %{size_download} bytes' "http://$HOST:8000$path")"
done

echo; echo "## Headers of the backoffice"
curl -sI -m 30 "http://$HOST:3001/login" | tr -d '\r' | grep -iE '^(HTTP|x-powered-by|content-security-policy|x-frame-options|x-content-type-options|referrer-policy)'

echo; echo "## Files the public website serves by mistake"
for path in /package.json /node_modules/; do
  printf '%-34s %s\n' "GET $path" "$(curl -s -m 10 -o /dev/null -w '%{http_code}' "http://$HOST:3000$path")"
done

echo; echo "## Published ports (0.0.0.0 = every network)"
docker ps --filter "label=com.docker.compose.project.working_dir=$ROOT" --format '{{.Label "com.docker.compose.service"}}: {{.Ports}}' | sort

echo; echo "## User of the processes, and secrets in the UI container (names only)"
for service in backend worker ui; do
  id=$(docker ps -q --filter "label=com.docker.compose.project.working_dir=$ROOT" --filter "label=com.docker.compose.service=$service")
  [ -n "$id" ] && echo "$service: $(docker exec "$id" id -un)"
  [ "$service" = ui ] && [ -n "$id" ] && echo "ui secrets: $(docker exec "$id" env | cut -d= -f1 | grep -E 'KEY|SECRET|DATABASE|APPROVERS' | sort | xargs)"
done

echo; echo "## Accounts file inside the API image"
image=$(docker inspect --format '{{.Image}}' "$(docker ps -q --filter "label=com.docker.compose.project.working_dir=$ROOT" --filter label=com.docker.compose.service=backend)")
docker run --rm --network none --entrypoint sh "$image" -c 'ls /app/db.json 2>/dev/null || echo "not there"'
