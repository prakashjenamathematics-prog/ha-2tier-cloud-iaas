#!/usr/bin/env bash
# ==============================================================================
# verify_health.sh - On-instance Linux health & troubleshooting diagnostic script
# Usage:
#   sudo /usr/local/bin/verify_health.sh [db_endpoint] [alb_url]
#   DB_HOST=mydb.rds.amazonaws.com ALB_URL=http://my-alb.amazonaws.com ./verify_health.sh
# ==============================================================================

set -uo pipefail

# Load instance runtime environment if present and readable
if [ -r /etc/webapp.env ]; then
  # shellcheck disable=SC1091
  set -a
  . /etc/webapp.env
  set +a
fi

DB_HOST="${1:-${DB_HOST:-}}"
ALB_URL="${2:-${ALB_URL:-}}"
DB_PORT="${DB_PORT:-3306}"
LOCAL_HEALTH_URL="${LOCAL_HEALTH_URL:-http://127.0.0.1/health}"

FAILURES=0

section() {
  echo ""
  echo "=============================================================================="
  echo "  $1"
  echo "=============================================================================="
}

pass() {
  echo "[PASS] $1"
}

warn() {
  echo "[WARN] $1"
}

fail() {
  echo "[FAIL] $1"
  FAILURES=$((FAILURES + 1))
}

echo "Host: $(hostname) | Timestamp (UTC): $(date -u '+%Y-%m-%dT%H:%M:%SZ')"

# ------------------------------------------------------------------------------
# 1. Listening Sockets and Processes
# ------------------------------------------------------------------------------
section "1. Listening Sockets & Processes (ss -tulnp)"
if command -v ss >/dev/null 2>&1; then
  ss -tulnp || true
  if ss -tuln | grep -qE ':80\b'; then
    pass "Port 80 (Nginx) is listening"
  elif [ ! -d /run/systemd/system ]; then
    warn "Port 80 is not listening inside this container (expected when Nginx runs in a sibling container)"
  else
    fail "Port 80 (Nginx) is NOT listening"
  fi
  if ss -tuln | grep -qE ':5000\b'; then
    pass "Port 5000 (Flask/Gunicorn) is listening"
  else
    fail "Port 5000 (Flask/Gunicorn) is NOT listening"
  fi
else
  warn "'ss' command not found (install iproute2)"
fi

# ------------------------------------------------------------------------------
# 2. Local and ALB HTTP Endpoint Checks
# ------------------------------------------------------------------------------
section "2. Local & ALB Endpoint Responses (curl -Iv)"
if command -v curl >/dev/null 2>&1; then
  echo "--- Local endpoint: ${LOCAL_HEALTH_URL} ---"
  if curl -fsS -Iv --max-time 5 "${LOCAL_HEALTH_URL}"; then
    echo ""
    pass "Local /health endpoint responded with HTTP 2xx"
  else
    echo ""
    fail "Local /health endpoint failed (${LOCAL_HEALTH_URL})"
  fi

  if [ -n "${ALB_URL}" ]; then
    ALB_HEALTH="${ALB_URL%/}/health"
    echo ""
    echo "--- ALB endpoint: ${ALB_HEALTH} ---"
    if curl -fsS -Iv --max-time 8 "${ALB_HEALTH}"; then
      echo ""
      pass "ALB /health endpoint responded with HTTP 2xx"
    else
      echo ""
      fail "ALB /health endpoint failed (${ALB_HEALTH})"
    fi
  else
    warn "ALB_URL not provided; pass as 2nd arg or set ALB_URL=http://<alb-dns> to verify ALB path"
  fi
else
  fail "'curl' command not found"
fi

# ------------------------------------------------------------------------------
# 3. Service Status & Recent Logs (systemd / journald)
# ------------------------------------------------------------------------------
section "3. Systemd Service Status & Recent Logs"
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  systemctl status nginx webapp --no-pager -l || true

  if systemctl is-active --quiet nginx; then
    pass "nginx.service is active"
  else
    fail "nginx.service is NOT active"
  fi

  if systemctl is-active --quiet webapp; then
    pass "webapp.service is active"
  else
    fail "webapp.service is NOT active"
  fi

  echo ""
  echo "--- Last 30 log lines for webapp.service ---"
  journalctl -u webapp -n 30 --no-pager || true
else
  warn "systemd is not running in this environment (expected inside containers); skipping systemctl/journalctl"
fi

# ------------------------------------------------------------------------------
# 4. Private Database Port Reachability
# ------------------------------------------------------------------------------
section "4. Private Database Connectivity (nc -zv)"
if [ -n "${DB_HOST}" ]; then
  if command -v nc >/dev/null 2>&1; then
    if nc -zv -w 3 "${DB_HOST}" "${DB_PORT}"; then
      pass "TCP connection to ${DB_HOST}:${DB_PORT} succeeded"
    else
      fail "TCP connection to ${DB_HOST}:${DB_PORT} failed (check db-sg, routing, and RDS status)"
    fi
  else
    warn "'nc' (netcat) not found; attempting bash /dev/tcp check"
    if timeout 3 bash -c "cat < /dev/null > /dev/tcp/${DB_HOST}/${DB_PORT}" 2>/dev/null; then
      pass "TCP connection to ${DB_HOST}:${DB_PORT} succeeded"
    else
      fail "TCP connection to ${DB_HOST}:${DB_PORT} failed"
    fi
  fi
else
  warn "DB_HOST not set; pass as 1st arg or configure /etc/webapp.env to test MySQL reachability"
fi

# ------------------------------------------------------------------------------
# 5. Disk, Inode, Memory, and CPU Health
# ------------------------------------------------------------------------------
section "5. System Resource Health (Disk, Inodes, Memory, CPU)"
echo "--- Disk Space (df -h) ---"
df -h -x tmpfs -x devtmpfs || df -h

echo ""
echo "--- Inode Usage (df -i) ---"
df -i -x tmpfs -x devtmpfs || df -i

echo ""
echo "--- Memory Usage (free -h) ---"
free -h

echo ""
echo "--- CPU & Load Average ---"
echo "vCPUs: $(nproc 2>/dev/null || echo unknown)"
uptime
if [ -r /proc/loadavg ]; then
  echo "Loadavg: $(cat /proc/loadavg)"
fi
echo "Top 5 processes by CPU:"
ps -eo pid,comm,%cpu,%mem --sort=-%cpu | head -n 6 || true

# ------------------------------------------------------------------------------
# Summary
# ------------------------------------------------------------------------------
section "Verification Summary"
if [ "${FAILURES}" -eq 0 ]; then
  echo "ALL CHECKS PASSED (0 failures)."
  exit 0
else
  echo "COMPLETED WITH ${FAILURES} FAILURE(S)."
  exit 1
fi
