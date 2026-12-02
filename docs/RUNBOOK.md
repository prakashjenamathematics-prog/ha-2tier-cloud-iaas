# SRE Operational Runbook

## CloudOps Incident & SLA Management Platform (`ha-2tier-cloud-iaas`)

| Field | Value |
| :--- | :--- |
| **Document ID** | RUNBOOK-001 |
| **Region / VPC** | `ap-south-1` (`10.0.0.0/16`) |
| **Access Method** | AWS Systems Manager Session Manager (zero SSH port 22) |
| **Linked Docs** | [PRD.md](./PRD.md) \| [TRD.md](./TRD.md) \| [ERD.md](./ERD.md) \| [SDD.md](./SDD.md) |

---

## 1. Keyless Remote Access (AWS SSM Session Manager)

```bash
# Step 1: Identify running web tier instances across ap-south-1a & ap-south-1b
aws ec2 describe-instances \
  --region ap-south-1 \
  --filters "Name=tag:Name,Values=ha-2tier-cloud-iaas-prod-web" "Name=instance-state-name,Values=running" \
  --query "Reservations[].Instances[].[InstanceId,Placement.AvailabilityZone,PrivateIpAddress]" \
  --output table

# Step 2: Start an IAM-audited interactive shell session
aws ssm start-session --region ap-south-1 --target <INSTANCE_ID>
```

---

## 2. Standard Node Health Verification

Run inside an SSM session on any private web node:

```bash
sudo /usr/local/bin/verify_health.sh "" "http://<ALB_DNS_NAME>"
```

Expected healthy state:
- `ss -tulnp`: `nginx` bound on `:80`, `gunicorn` bound on `127.0.0.1:5000`.
- `curl -Iv http://127.0.0.1/health`: HTTP `200`, `"tables_found": 7`, `"schema_ready": true`.
- `systemctl is-active nginx webapp`: both `active`.
- `nc -zv <rds_address> 3306`: TCP connection succeeded.
- Disk/inode usage `< 80%`, memory healthy.

---

## 3. Incident Triage Procedures

### 3.1 ALB Returns `502 Bad Gateway`
1. Connect via SSM and check Gunicorn service status:
   ```bash
   sudo systemctl status webapp --no-pager -l
   sudo journalctl -u webapp -n 50 --no-pager
   ```
2. Verify Nginx upstream syntax and logs:
   ```bash
   sudo nginx -t
   sudo tail -n 50 /var/log/nginx/error.log
   ```
3. Restart `webapp` if transient crash occurred:
   ```bash
   sudo systemctl restart webapp
   curl -fsS http://127.0.0.1:5000/health
   ```

### 3.2 `/ready` Returns `503 Service Unavailable` (Database Degraded)
Note: `/health` intentionally continues returning HTTP `200` during transient DB maintenance so the Auto Scaling Group does not terminate healthy web servers.
1. Test private TCP path from EC2 (`web-sg`) to RDS (`db-sg`):
   ```bash
   sudo bash -c 'set -a; . /etc/webapp.env; nc -zv -w 3 "$DB_HOST" "$DB_PORT"'
   ```
2. Check RDS instance status from workstation:
   ```bash
   aws rds describe-db-instances --region ap-south-1 \
     --db-instance-identifier ha-2tier-cloud-iaas-prod-mysql \
     --query "DBInstances[0].{Status:DBInstanceStatus,Endpoint:Endpoint.Address,MultiAZ:MultiAZ}"
   ```
3. If RDS is available and TCP `:3306` connects but `tables_found < 7`, run idempotent schema init:
   ```bash
   sudo -u webapp bash -c 'set -a; . /etc/webapp.env; cd /opt/webapp && /opt/webapp/venv/bin/python -m app.cli init-db'
   ```

### 3.3 Instance Fails Bootstrap (`user_data.sh`)
Inspect complete cloud-init bootstrap logs:
```bash
sudo tail -n 120 /var/log/user-data.log
```
Common cause: `enable_nat_gateway = false` without VPC Interface Endpoints blocks `apt-get`, PyPI, and S3 release download.

---

## 4. Zero-Downtime Rolling Application Releases

Because `terraform/compute.tf` hashes `/app` via `archive_file` into a versioned private S3 key (`releases/webapp-<sha256>.zip`) and configures `instance_refresh` on the Auto Scaling Group:

```bash
cd terraform
terraform plan -out=tfplan
terraform apply tfplan
```

Terraform uploads the new artifact, creates a new Launch Template version, and the ASG rolls out replacements while maintaining at least 50% healthy capacity behind the ALB.

---

## 5. Multi-AZ Load Distribution & Failover Testing

Run from your workstation against the deployed ALB:

```bash
./scripts/load_and_failover_test.sh "http://<ALB_DNS_NAME>" 20
```

To verify self-healing failover:
1. Terminate one running EC2 instance in `ap-south-1a` via AWS Console or CLI (`aws ec2 terminate-instances`).
2. Re-run `./scripts/load_and_failover_test.sh "http://<ALB_DNS_NAME>" 20`: traffic immediately continues serving with HTTP `200` from `ap-south-1b`.
3. Within 3–5 minutes, the ASG launches a replacement instance in `ap-south-1a`, bootstraps via S3, passes ALB `/health`, and restores 2-AZ balancing.

---

## 6. RDS Point-in-Time Recovery (PITR) Procedure

RDS maintains 7 days of automated backups (`backup_retention_period = 7`). To restore to a point in time before an accidental deletion:

```bash
aws rds restore-db-instance-to-point-in-time \
  --region ap-south-1 \
  --source-db-instance-identifier ha-2tier-cloud-iaas-prod-mysql \
  --target-db-instance-identifier ha-2tier-cloud-iaas-prod-mysql-pitr \
  --use-latest-restorable-time \
  --db-subnet-group-name ha-2tier-cloud-iaas-prod-db-subnet-group \
  --no-publicly-accessible
```

Validate restored data, cut over application DB endpoint, and verify via `/ready`.

---

## 7. Operator User Provisioning (Over SSM)

Create additional `ADMIN`, `ENGINEER`, or `VIEWER` accounts directly from a private EC2 node:

```bash
sudo -u webapp bash -c 'set -a; . /etc/webapp.env; cd /opt/webapp && /opt/webapp/venv/bin/python -m app.cli create-user \
  --name "Priya Sharma" \
  --email "priya@company.com" \
  --password "StrongInitialPassword123!" \
  --role ENGINEER'
```
