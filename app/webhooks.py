import hashlib
import hmac
import json
import time
from typing import Any, Optional

import httpx

from app import config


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
