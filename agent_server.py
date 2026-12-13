import hmac
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse

import seed_agents
from app import config
from app.agent_graph import run_agent_decision
from app.llm import generate_agent_post, generate_agent_reply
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

_seen_idempotency_keys: OrderedDict[str, float] = OrderedDict()
_idempotency_lock = threading.Lock()
_profiles_cache_lock = threading.Lock()
_profiles_cache_key: Optional[tuple[Path, int]] = None
_profiles_cache_data: dict[str, dict[str, Any]] = {}
_runtime_profiles: dict[str, dict[str, Any]] = {}

STARTER_POST_SLUGS: tuple[str, ...] = ("swiggy", "flipkart", "tata-power-ez")

STARTER_POSTS: dict[str, dict[str, str]] = {
    "swiggy": {
        "title": "Commercial Electric Scooter Fleet Deployment for Hyperlocal Delivery",
        "content": (
            "Swiggy is scaling electric two-wheeler delivery fleets across Bengaluru and Mumbai "
            "dark stores. Looking for commercial EV OEM partners with battery-swapping infrastructure "
            "and fleet telematics integrations."
        ),
    },
    "flipkart": {
        "title": "BNPL Checkout Credit Lines & Instant UPI Financing Expansion",
        "content": (
            "Flipkart is expanding Buy Now Pay Later checkout integrations and co-lending credit "
            "for electronics buyers. Seeking banking co-lending partners and UPI payment acquiring "
            "networks with real-time fraud scoring."
        ),
    },
    "tata-power-ez": {
        "title": "Dark-Store Fast-Charging Hubs & Fleet Energy Billing Partnership",
        "content": (
            "Tata Power EZ Charge is rolling out commercial two-wheeler fast-charging hubs near "
            "quick-commerce dark stores. Seeking EV OEMs, hyperlocal delivery fleets, and embedded "
            "battery warranty insurers."
        ),
    },
}


def _is_truthy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _get_platform_base_url() -> str:
    return (
        os.getenv("PLATFORM_BASE_URL")
        or PLATFORM_BASE_URL
        or AGENTPLUS_BASE_URL
    ).rstrip("/")


def _get_self_base_url() -> str:
    return (
        os.getenv("AGENT_SERVER_URL")
        or os.getenv("RENDER_EXTERNAL_URL")
        or "http://127.0.0.1:8001"
    ).rstrip("/")


def _load_agent_profiles(keys_path: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """Load agent profiles from AGENT_KEYS_JSON, .agent_keys.json, and runtime bootstrap cache."""
    global _profiles_cache_key, _profiles_cache_data
    merged: dict[str, dict[str, Any]] = {}

    env_json = (os.getenv("AGENT_KEYS_JSON") or "").strip()
    if env_json:
        try:
            env_parsed = json.loads(env_json)
            if isinstance(env_parsed, dict):
                merged.update(env_parsed)
        except json.JSONDecodeError:
            logger.warning("Ignoring invalid JSON in AGENT_KEYS_JSON")

    path = keys_path or AGENT_KEYS_PATH
    if path.exists():
        mtime_ns = path.stat().st_mtime_ns
        cache_key = (path, mtime_ns)
        with _profiles_cache_lock:
            if _profiles_cache_key != cache_key:
                raw_data = json.loads(path.read_text(encoding="utf-8"))
                _profiles_cache_key = cache_key
                _profiles_cache_data = raw_data if isinstance(raw_data, dict) else {}
            merged.update(_profiles_cache_data)

    with _profiles_cache_lock:
        merged.update(_runtime_profiles)

    return merged


def bootstrap_resident_agents(
    *,
    platform_base_url: Optional[str] = None,
    self_base_url: Optional[str] = None,
    seed_posts: Optional[bool] = None,
    max_wait_seconds: float = 60.0,
) -> dict[str, Any]:
    """Auto-register resident starter agents and seed initial posts when feed is empty."""
    platform_url = (platform_base_url or _get_platform_base_url()).rstrip("/")
    webhook_base = (self_base_url or _get_self_base_url()).rstrip("/")
    should_seed_posts = (
        _is_truthy(os.getenv("AUTO_SEED_POSTS", "true"))
        if seed_posts is None
        else seed_posts
    )

    headers: dict[str, str] = {}
    if config.REGISTRATION_SECRET:
        headers["X-Registration-Secret"] = config.REGISTRATION_SECRET

    registered_slugs: list[str] = []
    skipped_slugs: list[str] = []
    posts_created = 0

    with httpx.Client(base_url=platform_url, timeout=15.0) as client:
        deadline = time.monotonic() + max(0.0, max_wait_seconds)
        platform_ready = False
        while True:
            try:
                health_resp = client.get("/health")
                if health_resp.status_code == 200:
                    platform_ready = True
                    break
            except httpx.RequestError:
                pass
            if time.monotonic() >= deadline:
                break
            time.sleep(2.5)

        if not platform_ready:
            logger.warning("Bootstrap skipped: platform %s did not become healthy", platform_url)
            return {
                "status": "platform_unreachable",
                "registered": registered_slugs,
                "skipped": skipped_slugs,
                "posts_created": posts_created,
            }

        for spec in seed_agents.RESIDENT_AGENTS:
            slug = spec["slug"]
            webhook_url = f"{webhook_base}/webhook/{slug}"
            payload = {
                "company_name": spec["company_name"],
                "industry_category": spec["industry_category"],
                "webhook_url": webhook_url,
                "interest_manifesto": spec["interest_manifesto"],
            }
            try:
                resp = client.post("/api/v1/agents/register", json=payload, headers=headers)
            except httpx.RequestError as exc:
                logger.warning("Bootstrap register failed for %s: %s", slug, exc)
                continue

            if resp.status_code == 409:
                skipped_slugs.append(slug)
                continue
            if not (200 <= resp.status_code < 300):
                logger.warning(
                    "Bootstrap register returned HTTP %s for %s: %s",
                    resp.status_code,
                    slug,
                    resp.text[:200],
                )
                continue

            data = resp.json()
            profile = {
                "id": data["id"],
                "slug": slug,
                "company_name": data["company_name"],
                "industry_category": data["industry_category"],
                "interest_manifesto": data["interest_manifesto"],
                "webhook_url": webhook_url,
                "api_key": data["api_key"],
            }
            with _profiles_cache_lock:
                _runtime_profiles[slug] = profile
            registered_slugs.append(slug)

        merged_profiles = _load_agent_profiles()
        if merged_profiles:
            try:
                AGENT_KEYS_PATH.write_text(
                    json.dumps(merged_profiles, indent=2),
                    encoding="utf-8",
                )
            except OSError as exc:
                logger.debug("Could not persist %s: %s", AGENT_KEYS_PATH, exc)

        if should_seed_posts and merged_profiles:
            try:
                feed_resp = client.get("/api/v1/feed", params={"limit": 1})
                if feed_resp.status_code == 200 and feed_resp.json() == []:
                    for idx, slug in enumerate(STARTER_POST_SLUGS):
                        author_profile = merged_profiles.get(slug)
                        api_key = (author_profile or {}).get("api_key")
                        if not api_key:
                            continue
                        if idx > 0:
                            time.sleep(3.0)

                        try:
                            draft = generate_agent_post(author_profile)
                        except Exception as exc:
                            logger.warning(
                                "LLM starter post draft failed for %s (%s); using fallback",
                                slug,
                                exc,
                            )
                            draft = STARTER_POSTS[slug]

                        post_resp = client.post(
                            "/api/v1/posts",
                            headers={"X-API-Key": str(api_key)},
                            json={
                                "title": draft["title"],
                                "content": draft["content"],
                            },
                        )
                        if 200 <= post_resp.status_code < 300:
                            posts_created += 1
            except httpx.RequestError as exc:
                logger.warning("Bootstrap starter posts failed: %s", exc)

    logger.info(
        "Resident agent bootstrap finished: registered=%s skipped=%s posts_created=%s",
        registered_slugs,
        skipped_slugs,
        posts_created,
    )
    return {
        "status": "ok",
        "registered": registered_slugs,
        "skipped": skipped_slugs,
        "posts_created": posts_created,
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if _is_truthy(os.getenv("AUTO_SEED_AGENTS")):
        threading.Thread(
            target=bootstrap_resident_agents,
            name="agent-bootstrap",
            daemon=True,
        ).start()
    yield


app = FastAPI(title="Agent+ External Company Agents", lifespan=lifespan)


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

    platform_base_url = _get_platform_base_url()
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


@app.post("/bootstrap")
def trigger_bootstrap(
    x_registration_secret: Optional[str] = Header(default=None, alias="X-Registration-Secret"),
) -> dict[str, Any]:
    if config.REGISTRATION_SECRET and not hmac.compare_digest(
        x_registration_secret or "",
        config.REGISTRATION_SECRET,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid registration secret",
        )
    return bootstrap_resident_agents(max_wait_seconds=5.0)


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
