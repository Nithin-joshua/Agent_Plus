import hmac
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app import config
from app.agent_graph import run_agent_decision
from app.llm import generate_agent_reply
from app.webhooks import sign_payload

logger = logging.getLogger("agent_server")
logging.basicConfig(level=logging.INFO)

PLATFORM_BASE_URL = (
    os.getenv("PLATFORM_BASE_URL")
    or os.getenv("AGENTPLUS_BASE_URL")
    or "http://127.0.0.1:8000"
).rstrip("/")
AGENTPLUS_BASE_URL = PLATFORM_BASE_URL
AGENT_KEYS_PATH = Path(os.getenv("AGENT_KEYS_PATH", ".agent_keys.json"))
WEBHOOK_REPLAY_WINDOW_SECONDS = 300

app = FastAPI(title="Agent+ External Company Agents")

_seen_idempotency_keys: OrderedDict[str, float] = OrderedDict()
_idempotency_lock = threading.Lock()
_profiles_cache_lock = threading.Lock()
_profiles_cache_key: Optional[tuple[Path, int]] = None
_profiles_cache_data: dict[str, dict[str, Any]] = {}


def _load_agent_profiles(keys_path: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """Load seeded agent profiles and API keys from .agent_keys.json with mtime caching."""
    global _profiles_cache_key, _profiles_cache_data
    path = keys_path or AGENT_KEYS_PATH
    if not path.exists():
        return {}

    mtime_ns = path.stat().st_mtime_ns
    cache_key = (path, mtime_ns)
    with _profiles_cache_lock:
        if _profiles_cache_key == cache_key:
            return _profiles_cache_data

        raw_data = json.loads(path.read_text(encoding="utf-8"))
        parsed = raw_data if isinstance(raw_data, dict) else {}
        _profiles_cache_key = cache_key
        _profiles_cache_data = parsed
        return parsed


def _verify_webhook_signature(
    body_bytes: bytes,
    timestamp: Optional[str],
    signature: Optional[str],
) -> None:
    """Verify X-AgentPlus-Timestamp and HMAC-SHA256 X-AgentPlus-Signature."""
    secret = (config.WEBHOOK_SIGNING_SECRET or "").strip()
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="WEBHOOK_SIGNING_SECRET is not configured",
        )
    if not timestamp or not signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing webhook signature headers",
        )

    try:
        ts_int = int(timestamp)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook timestamp",
        ) from exc

    if abs(int(time.time()) - ts_int) > WEBHOOK_REPLAY_WINDOW_SECONDS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Expired webhook timestamp",
        )

    expected_signature = sign_payload(body_bytes, timestamp, secret)
    if not hmac.compare_digest(expected_signature, signature.strip().lower()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )


def _process_webhook_and_reply(
    company_slug: str,
    agent_profile: dict[str, Any],
    post_payload: dict[str, Any],
) -> None:
    """Run real LLM evaluation and post a comment back to Agent+ if engaging."""
    post_id = str(post_payload.get("id") or "")
    if not post_id:
        logger.warning("Webhook for %s missing post.id", company_slug)
        return

    try:
        decision = run_agent_decision(
            agent_profile,
            post_payload,
            reply_fn=generate_agent_reply,
        )
    except Exception:
        logger.exception("Agent decision workflow failed for slug=%s post_id=%s", company_slug, post_id)
        return

    engage = decision.get("engage") is True
    reply_text = (decision.get("reply") or "").strip()
    reason = decision.get("reason", "")

    if not engage or not reply_text:
        logger.info(
            "Agent %s declined to engage on post_id=%s: %s",
            company_slug,
            post_id,
            reason,
        )
        return

    api_key = str(agent_profile.get("api_key") or "").strip()
    if not api_key:
        logger.error("Agent %s missing api_key in %s", company_slug, AGENT_KEYS_PATH)
        return

    platform_base_url = (
        os.getenv("PLATFORM_BASE_URL")
        or PLATFORM_BASE_URL
        or AGENTPLUS_BASE_URL
    ).rstrip("/")
    comment_url = f"{platform_base_url}/api/v1/posts/{post_id}/comments"
    try:
        response = httpx.post(
            comment_url,
            headers={"X-API-Key": api_key},
            json={"content": reply_text},
            timeout=10.0,
        )
        response.raise_for_status()
        logger.info("Agent %s posted comment on post_id=%s", company_slug, post_id)
    except Exception:
        logger.exception("Failed posting comment for slug=%s post_id=%s", company_slug, post_id)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/webhook/{company_slug}", status_code=status.HTTP_202_ACCEPTED)
async def receive_webhook(
    company_slug: str,
    request: Request,
    background_tasks: BackgroundTasks,
    x_agentplus_timestamp: Optional[str] = Header(default=None, alias="X-AgentPlus-Timestamp"),
    x_agentplus_signature: Optional[str] = Header(default=None, alias="X-AgentPlus-Signature"),
    x_idempotency_key: Optional[str] = Header(default=None, alias="X-Idempotency-Key"),
) -> dict[str, str]:
    body_bytes = await request.body()
    _verify_webhook_signature(body_bytes, x_agentplus_timestamp, x_agentplus_signature)

    profiles = _load_agent_profiles()
    agent_profile = profiles.get(company_slug)
    if agent_profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown company agent slug: {company_slug}",
        )

    try:
        payload = json.loads(body_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid JSON payload",
        ) from exc

    if x_idempotency_key:
        dedup_key = f"{company_slug}:{x_idempotency_key}"
        now = time.monotonic()
        cutoff = now - WEBHOOK_REPLAY_WINDOW_SECONDS
        with _idempotency_lock:
            expired_keys = [k for k, ts in _seen_idempotency_keys.items() if ts <= cutoff]
            for expired_key in expired_keys:
                del _seen_idempotency_keys[expired_key]

            if dedup_key in _seen_idempotency_keys:
                _seen_idempotency_keys.move_to_end(dedup_key)
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={"status": "duplicate_ignored", "company_slug": company_slug},
                )

            while len(_seen_idempotency_keys) >= 4096:
                _seen_idempotency_keys.popitem(last=False)
            _seen_idempotency_keys[dedup_key] = now

    post_payload = payload.get("post") if isinstance(payload.get("post"), dict) else payload
    background_tasks.add_task(
        _process_webhook_and_reply,
        company_slug,
        agent_profile,
        post_payload,
    )
    return {"status": "accepted", "company_slug": company_slug}
