#!/usr/bin/env bash
set -euo pipefail

api_url="${REPOLENS_API_PUBLIC_URL:-http://localhost:8000}"
admin_key="${REPOLENS_ADMIN_API_KEY:-local-admin-key}"
repository_url="${REPOSITORY_URL:-https://github.com/Jonatanjrss/repolens-core}"
timestamp="$(date -u +%Y%m%d%H%M%S)"
job_id="${JOB_ID:-local-${timestamp}}"
slug="${PROJECT_SLUG:-local-repolens-${timestamp}}"
credentials_file="${REPOLENS_CREDENTIALS_FILE:-.env.local}"

for command_name in curl docker jq; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        printf 'Required command not found: %s\n' "$command_name" >&2
        exit 1
    fi
done

printf 'Starting PostgreSQL, Redis and RepoLens API...\n'
docker compose up -d postgres redis api

printf 'Waiting for RepoLens API...\n'
api_ready=false
for _ in $(seq 1 90); do
    if curl -fsS "${api_url}/health" >/dev/null 2>&1; then
        api_ready=true
        break
    fi
    sleep 2
done
if [[ "$api_ready" != true ]]; then
    printf 'RepoLens API did not become healthy. Run: docker compose logs api\n' >&2
    exit 1
fi

project_body="$(jq -n \
    --arg slug "$slug" \
    --arg repository_url "$repository_url" \
    '{name: "Local RepoLens", slug: $slug, repository_url: $repository_url}')"
project_json="$(curl -fsS -X POST "${api_url}/v1/projects" \
    -H "X-Admin-Key: ${admin_key}" \
    -H 'Content-Type: application/json' \
    -d "$project_body")"
project_id="$(printf '%s' "$project_json" | jq -er '.id')"

token_json="$(curl -fsS -X POST "${api_url}/v1/projects/${project_id}/tokens" \
    -H "X-Admin-Key: ${admin_key}")"
api_token="$(printf '%s' "$token_json" | jq -er '.token')"

umask 077
{
    printf 'REPO_PROJECT_ID=%q\n' "$project_id"
    printf 'REPO_API_TOKEN=%q\n' "$api_token"
    printf 'REPOLENS_ADMIN_API_KEY=%q\n' "$admin_key"
} >"$credentials_file"

export REPO_PROJECT_ID="$project_id"
export REPO_API_TOKEN="$api_token"
export REPOLENS_ADMIN_API_KEY="$admin_key"

printf 'Starting worker for project %s...\n' "$project_id"
docker compose up -d --build worker

jq -n \
    --arg now "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --arg job_id "$job_id" \
    --arg repository_url "$repository_url" \
    '{version: 1, job_id: $job_id, repository_url: $repository_url, ref: "main", requested_at: $now, attempt: 0}' \
    | docker compose exec -T worker python -m repolens_worker.cli

printf 'Queued %s as %s. Waiting for the report...\n' "$repository_url" "$job_id"
report_ready=false
for _ in $(seq 1 90); do
    runs_json="$(curl -fsS "${api_url}/v1/projects/${project_id}/runs" \
        -H "Authorization: Bearer ${api_token}" || true)"
    if [[ "$(printf '%s' "$runs_json" | jq -r '.items | length' 2>/dev/null || printf 0)" -gt 0 ]]; then
        report_ready=true
        printf '%s\n' "$runs_json" | jq .
        break
    fi
    sleep 2
done

if [[ "$report_ready" != true ]]; then
    printf 'The job did not finish in time. Inspect it with:\n' >&2
    printf '  docker compose logs --tail=100 worker\n' >&2
    exit 1
fi

printf 'Local credentials were saved in %s (ignored by Git).\n' "$credentials_file"
