#!/usr/bin/env bash
# ==============================================================================
# load_and_failover_test.sh - Verify Multi-AZ ALB balancing, /health & /ready
# Usage:
#   ./scripts/load_and_failover_test.sh http://<ALB_DNS_NAME> [request_count]
# ==============================================================================

set -euo pipefail

BASE_URL="${1:-}"
COUNT="${2:-20}"

if [ -z "${BASE_URL}" ]; then
  echo "Usage: $0 <base_url> [request_count]"
  echo "Example: $0 http://ha-2tier-cloud-iaas-prod-alb-123456.ap-south-1.elb.amazonaws.com 20"
  exit 1
fi

BASE_URL="${BASE_URL%/}"
HEALTH_URL="${BASE_URL}/health"
READY_URL="${BASE_URL}/ready"

echo "=============================================================================="
echo "  Multi-AZ ALB Balancing & Readiness Verification"
echo "  Target: ${BASE_URL} | Probes: ${COUNT}"
echo "=============================================================================="

# 1. Verify /ready (DB + 7-table schema readiness)
READY_CODE="$(curl -sS -o /tmp/cloudops_ready.json -w '%{http_code}' --max-time 5 "${READY_URL}")"
echo "[READY] HTTP ${READY_CODE} -> $(cat /tmp/cloudops_ready.json)"
rm -f /tmp/cloudops_ready.json

if [ "${READY_CODE}" != "200" ]; then
  echo "[FAIL] Readiness check returned HTTP ${READY_CODE} (expected 200)."
  exit 1
fi

# 2. Probe /health across N requests and tally Availability Zone distribution
TMP_AZ_LOG="$(mktemp)"
trap 'rm -f "${TMP_AZ_LOG}"' EXIT

OK_COUNT=0
ERR_COUNT=0

for i in $(seq 1 "${COUNT}"); do
  BODY="$(curl -sS -w '\n%{http_code}' --max-time 5 "${HEALTH_URL}" || printf '\n000')"
  CODE="$(printf '%s\n' "${BODY}" | tail -n 1)"
  JSON="$(printf '%s\n' "${BODY}" | sed '$d')"

  if [ "${CODE}" = "200" ]; then
    OK_COUNT=$((OK_COUNT + 1))
    AZ="$(printf '%s' "${JSON}" | sed -n 's/.*"availability_zone"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
    IP="$(printf '%s' "${JSON}" | sed -n 's/.*"private_ip"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')"
    echo "${AZ:-unknown} (${IP:-unknown})" >> "${TMP_AZ_LOG}"
  else
    ERR_COUNT=$((ERR_COUNT + 1))
    echo "[WARN] Request #${i} returned HTTP ${CODE}"
  fi
done

echo ""
echo "--- Response Summary ---"
echo "HTTP 200 OK : ${OK_COUNT}/${COUNT}"
echo "Errors      : ${ERR_COUNT}/${COUNT}"

echo ""
echo "--- Node & Availability Zone Distribution ---"
sort "${TMP_AZ_LOG}" | uniq -c | sort -rn

if [ "${ERR_COUNT}" -gt 0 ]; then
  echo "[FAIL] Observed ${ERR_COUNT} failed probe(s)."
  exit 1
fi

echo "[PASS] All ${COUNT} probes succeeded with HTTP 200."
