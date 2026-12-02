#!/usr/bin/env bash
# ==============================================================================
# EC2 Ubuntu 24.04 LTS Bootstrap Script (CloudOps Incident & SLA Platform)
# Pulls versioned release bundle from private S3 via EC2 IAM instance profile,
# installs Nginx + Python venv + Gunicorn systemd service, initializes RDS schema,
# and installs /usr/local/bin/verify_health.sh.
# ==============================================================================

set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

exec > >(tee /var/log/user-data.log | logger -t user-data) 2>&1
echo "[$(date -u '+%Y-%m-%dT%H:%M:%SZ')] Starting CloudOps 2-tier web node bootstrap..."

AWS_REGION="${aws_region}"
ARTIFACT_BUCKET="${artifact_bucket}"
ARTIFACT_KEY="${artifact_key}"

# 1. Install OS packages (Nginx, Python runtime, unzip, diagnostic utilities)
apt-get update -y
apt-get install -y --no-install-recommends \
  nginx \
  python3 \
  python3-venv \
  python3-pip \
  unzip \
  netcat-openbsd \
  curl \
  iproute2

# 2. Create dedicated unprivileged service user and application directories
if ! id -u webapp >/dev/null 2>&1; then
  useradd --system --no-create-home --shell /usr/sbin/nologin webapp
fi
install -d -m 0755 -o webapp -g webapp /opt/webapp /opt/webapp/app

# 3. Provision Python virtual environment and download release bundle from private S3
python3 -m venv /opt/webapp/venv
/opt/webapp/venv/bin/pip install --no-cache-dir --upgrade pip
/opt/webapp/venv/bin/pip install --no-cache-dir boto3==1.35.99

/opt/webapp/venv/bin/python - "$AWS_REGION" "$ARTIFACT_BUCKET" "$ARTIFACT_KEY" <<'PYEOF'
import sys, boto3
region, bucket, key = sys.argv[1], sys.argv[2], sys.argv[3]
boto3.client("s3", region_name=region).download_file(bucket, key, "/tmp/webapp-release.zip")
PYEOF

unzip -oq /tmp/webapp-release.zip -d /opt/webapp/app
rm -f /tmp/webapp-release.zip

# 4. Install Python application dependencies
/opt/webapp/venv/bin/pip install --no-cache-dir -r /opt/webapp/app/requirements.txt

# 5. Install systemd service unit, Nginx reverse proxy, and verify_health.sh
cp /opt/webapp/app/webapp.service /etc/systemd/system/webapp.service
cp /opt/webapp/app/nginx.conf /etc/nginx/sites-available/webapp
echo "${verify_health_b64gz}" | base64 -d | gzip -dc > /usr/local/bin/verify_health.sh
chmod 0755 /usr/local/bin/verify_health.sh
chown -R webapp:webapp /opt/webapp

# 6. Write restricted runtime environment file (quoted EOF prevents shell expansion)
cat <<'EOF' > /etc/webapp.env
APP_ENV=${app_env}
APP_SECRET_KEY=${app_secret_key}
DB_ENGINE=mysql
DB_HOST=${db_host}
DB_PORT=${db_port}
DB_NAME=${db_name}
DB_USER=${db_user}
DB_PASSWORD=${db_password}
INITIAL_ADMIN_EMAIL=${initial_admin_email}
INITIAL_ADMIN_PASSWORD=${initial_admin_password}
AUTO_INIT_DB=true
EOF
chown webapp:webapp /etc/webapp.env
chmod 0600 /etc/webapp.env

# 7. Configure and validate Nginx reverse proxy (:80 -> 127.0.0.1:5000)
rm -f /etc/nginx/sites-enabled/default
ln -sf /etc/nginx/sites-available/webapp /etc/nginx/sites-enabled/webapp
nginx -t

# 8. Enable and start systemd services (webapp + nginx + SSM agent)
systemctl daemon-reload
systemctl enable --now webapp.service
systemctl enable --now nginx.service
systemctl reload nginx.service

if systemctl list-unit-files | grep -q "snap.amazon-ssm-agent.amazon-ssm-agent.service"; then
  systemctl enable --now snap.amazon-ssm-agent.amazon-ssm-agent.service || true
elif systemctl list-unit-files | grep -q "amazon-ssm-agent.service"; then
  systemctl enable --now amazon-ssm-agent.service || true
fi

echo "[$(date -u '+%Y-%m-%dT%H:%M:%SZ')] CloudOps web node bootstrap completed successfully."
