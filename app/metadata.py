"""AWS EC2 IMDSv2 instance metadata lookup with local fallback."""

from __future__ import annotations

import os
import socket
import urllib.error
import urllib.request
from functools import lru_cache

IMDS_BASE = "http://169.254.169.254/latest"
IMDS_TIMEOUT_SEC = 0.4


def _imds_get(path: str, token: str) -> str | None:
    req = urllib.request.Request(
        f"{IMDS_BASE}/{path.lstrip('/')}",
        headers={"X-aws-ec2-metadata-token": token},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=IMDS_TIMEOUT_SEC) as resp:
            if resp.status == 200:
                return resp.read().decode("utf-8").strip()
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    return None


def _get_imds_token() -> str | None:
    req = urllib.request.Request(
        f"{IMDS_BASE}/api/token",
        headers={"X-aws-ec2-metadata-token-ttl-seconds": "21600"},
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=IMDS_TIMEOUT_SEC) as resp:
            if resp.status == 200:
                return resp.read().decode("utf-8").strip()
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    return None


def _resolve_local_ip() -> str:
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


@lru_cache(maxsize=1)
def get_instance_metadata() -> dict[str, str]:
    """Return EC2 AZ, instance ID, and private IP via IMDSv2 or host fallback."""
    hostname = socket.gethostname()
    environment = os.getenv("APP_ENV", "production")

    token = _get_imds_token()
    if token:
        instance_id = _imds_get("meta-data/instance-id", token)
        az = _imds_get("meta-data/placement/availability-zone", token)
        private_ip = _imds_get("meta-data/local-ipv4", token)
        if instance_id or az or private_ip:
            return {
                "hostname": hostname,
                "instance_id": instance_id or hostname,
                "availability_zone": az or os.getenv("APP_AZ", "unknown"),
                "private_ip": private_ip or _resolve_local_ip(),
                "environment": environment,
                "metadata_source": "ec2-imdsv2",
            }

    return {
        "hostname": hostname,
        "instance_id": os.getenv("APP_INSTANCE_ID", hostname),
        "availability_zone": os.getenv("APP_AZ", "local-node"),
        "private_ip": _resolve_local_ip(),
        "environment": environment,
        "metadata_source": "host-fallback",
    }
