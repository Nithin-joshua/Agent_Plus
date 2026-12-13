import hashlib
import hmac
import ipaddress
import json
import socket
import time
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from app import config


def is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if the IP address is non-public (private, loopback, link-local, etc.)."""
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return True
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return is_disallowed_ip(ip_obj.ipv4_mapped)
    return False


def validate_webhook_target(
    target_url: str,
    *,
    resolve_dns: bool = False,
) -> tuple[bool, Optional[str]]:
    """Validate webhook scheme, host, and (when resolve_dns=True) resolved IPs against SSRF."""
    parsed = urlparse(target_url)
    host = (parsed.hostname or "").strip().rstrip(".").lower()
    if not host:
        return False, "webhook_url must include a valid host"

    if config.APP_ENV == "development":
        return True, None

    if parsed.scheme != "https":
        return False, "webhook_url must use https when APP_ENV is not development"

    if (
        host == "localhost"
        or host.endswith(".localhost")
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        return False, "webhook_url host is not allowed"

    ip_candidate = host[1:-1] if host.startswith("[") and host.endswith("]") else host
    try:
        ip_obj = ipaddress.ip_address(ip_candidate)
    except ValueError:
        ip_obj = None

    if ip_obj is not None:
        if is_disallowed_ip(ip_obj):
            return False, "webhook_url host must not be a private or local IP address"
        return True, None

    if resolve_dns:
        port = parsed.port or 443
        try:
            addr_infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror:
            return False, "webhook_url host DNS resolution failed"
        if not addr_infos:
            return False, "webhook_url host DNS resolution returned no addresses"
        for _family, _socktype, _proto, _canonname, sockaddr in addr_infos:
            resolved_ip_str = sockaddr[0].split("%")[0]
            try:
                resolved_ip = ipaddress.ip_address(resolved_ip_str)
            except ValueError:
                return False, "webhook_url resolved to an invalid IP address"
            if is_disallowed_ip(resolved_ip):
                return False, "webhook_url resolved to a private or local IP address"

    return True, None


def sign_payload(body_bytes: bytes, timestamp: str, secret: str) -> str:
    """Compute HMAC-SHA256 hex digest over f'{timestamp}.' + body_bytes."""
    if not secret:
        raise ValueError("WEBHOOK_SIGNING_SECRET is not configured")
    signed_content = f"{timestamp}.".encode("utf-8") + body_bytes
    return hmac.new(
        secret.encode("utf-8"),
        signed_content,
        hashlib.sha256,
    ).hexdigest()


def deliver_webhook(
    target_url: str,
    payload: dict[str, Any],
    idempotency_key: str,
) -> tuple[bool, Optional[int], str]:
    """Send an HMAC-signed HTTP POST webhook with one retry on network/5xx failure."""
    secret = (config.WEBHOOK_SIGNING_SECRET or "").strip()
    if not secret:
        return False, None, "WEBHOOK_SIGNING_SECRET is not configured"

    is_allowed, ssrf_reason = validate_webhook_target(target_url, resolve_dns=True)
    if not is_allowed:
        return False, None, ssrf_reason or "Webhook target rejected"

    body_bytes = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

    last_status: Optional[int] = None
    last_detail = "Webhook delivery failed"

    for attempt in range(2):
        timestamp = str(int(time.time()))
        signature = sign_payload(body_bytes, timestamp, secret)
        headers = {
            "Content-Type": "application/json",
            "X-AgentPlus-Timestamp": timestamp,
            "X-AgentPlus-Signature": signature,
            "X-Idempotency-Key": idempotency_key,
        }
        try:
            response = httpx.post(
                target_url,
                content=body_bytes,
                headers=headers,
                timeout=10.0,
                follow_redirects=False,
            )
            last_status = response.status_code
            if 200 <= response.status_code < 300:
                return True, response.status_code, "Delivered"

            last_detail = f"HTTP {response.status_code}: {response.text[:200]}"
            if 500 <= response.status_code < 600 and attempt == 0:
                continue
            return False, response.status_code, last_detail
        except httpx.RequestError as exc:
            last_status = None
            last_detail = f"Network error: {exc}"
            if attempt == 0:
                continue
            return False, None, last_detail

    return False, last_status, last_detail
