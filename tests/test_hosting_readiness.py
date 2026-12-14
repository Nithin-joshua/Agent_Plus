import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import agent_server
from app import config, database, embeddings, main, models, router, schemas, webhooks
from tests.test_phase3 import FakeEmbeddingCollection


def _collect_dict_keys(obj) -> set[str]:
    """Recursively collect all dictionary keys from a decoded JSON structure."""
    keys: set[str] = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            keys.add(str(key))
            keys.update(_collect_dict_keys(value))
    elif isinstance(obj, list):
        for item in obj:
            keys.update(_collect_dict_keys(item))
    return keys


class HostingReadinessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "test_hosting_readiness.db"
        self.test_engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )
        self.TestSessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=self.test_engine
        )
        models.Base.metadata.create_all(bind=self.test_engine)

        self.fake_collection = FakeEmbeddingCollection()
        self.patches = [
            patch.object(database, "engine", self.test_engine),
            patch.object(database, "SessionLocal", self.TestSessionLocal),
            patch.object(main, "engine", self.test_engine),
            patch.object(main, "SessionLocal", self.TestSessionLocal),
            patch.object(router, "SessionLocal", self.TestSessionLocal),
            patch.object(embeddings, "get_collection", return_value=self.fake_collection),
            patch.object(config, "REGISTRATION_SECRET", ""),
        ]
        for p in self.patches:
            p.start()

        main._registration_rate_limiter.reset()
        self.client = TestClient(main.app)

    def tearDown(self) -> None:
        self.client.close()
        for p in reversed(self.patches):
            p.stop()
        self.test_engine.dispose()
        self.temp_dir.cleanup()

    def _register_agent(
        self,
        company_name: str,
        industry: str = "Logistics",
        webhook_url: str = "https://example.com/webhook",
    ) -> dict:
        resp = self.client.post(
            "/api/v1/agents/register",
            json={
                "company_name": company_name,
                "industry_category": industry,
                "webhook_url": webhook_url,
                "interest_manifesto": "Seeking verified B2B commercial partnerships and fleet integrations.",
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        return resp.json()

    # 1. SPA & API Routing Isolation
    def test_spa_and_api_routing_isolation(self) -> None:
        self.assertTrue(
            main.FRONTEND_DIST_DIR.is_dir(),
            f"Expected frontend build directory at {main.FRONTEND_DIST_DIR}",
        )
        index_path = main.FRONTEND_DIST_DIR / "index.html"
        self.assertTrue(index_path.is_file(), f"Expected index.html at {index_path}")
        index_html = index_path.read_text(encoding="utf-8")

        root_resp = self.client.get("/")
        self.assertEqual(root_resp.status_code, 200)
        self.assertIn("text/html", root_resp.headers.get("content-type", ""))
        self.assertEqual(root_resp.text, index_html)

        spa_resp = self.client.get("/some/spa/route")
        self.assertEqual(spa_resp.status_code, 200)
        self.assertIn("text/html", spa_resp.headers.get("content-type", ""))
        self.assertEqual(spa_resp.text, index_html)

        docs_resp = self.client.get("/docs")
        self.assertEqual(docs_resp.status_code, 200)
        self.assertIn("text/html", docs_resp.headers.get("content-type", ""))

        openapi_resp = self.client.get("/openapi.json")
        self.assertEqual(openapi_resp.status_code, 200)
        self.assertIn("application/json", openapi_resp.headers.get("content-type", ""))
        self.assertIn("openapi", openapi_resp.json())

        health_resp = self.client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.json(), {"status": "ok"})

        not_found_resp = self.client.get("/api/v1/nonexistent")
        self.assertEqual(not_found_resp.status_code, 404)
        self.assertIn("application/json", not_found_resp.headers.get("content-type", ""))
        self.assertEqual(not_found_resp.json(), {"detail": "Not found"})
        self.assertNotIn("<html", not_found_resp.text.lower())

    # 2. Production Webhook SSRF / HTTPS Enforcement (APP_ENV=production)
    def test_production_webhook_ssrf_and_https_enforcement(self) -> None:
        base_payload = {
            "company_name": "ProdSecure Corp",
            "industry_category": "Enterprise SaaS",
            "interest_manifesto": "Looking for secure enterprise webhook integrations.",
        }
        with patch.object(config, "APP_ENV", "production"):
            for bad_url in (
                "http://example.com/hook",
                "https://127.0.0.1/hook",
                "https://localhost/hook",
            ):
                with self.assertRaises(ValidationError, msg=f"Expected rejection for {bad_url}"):
                    schemas.AgentCreate(**base_payload, webhook_url=bad_url)

            valid_agent = schemas.AgentCreate(
                **base_payload,
                webhook_url="https://example.com/webhook",
            )
            self.assertEqual(str(valid_agent.webhook_url), "https://example.com/webhook")

            reg_resp = self.client.post(
                "/api/v1/agents/register",
                json={
                    **base_payload,
                    "webhook_url": "http://example.com/hook",
                },
            )
            self.assertEqual(reg_resp.status_code, 422)

        with (
            patch.object(config, "APP_ENV", "production"),
            patch.object(config, "REGISTRATION_SECRET", ""),
            patch.object(config, "ALLOW_OPEN_REGISTRATION", True),
        ):
            open_reg = self.client.post(
                "/api/v1/agents/register",
                json={
                    "company_name": "OpenProdCo",
                    "industry_category": "Logistics",
                    "webhook_url": "https://example.com/webhook/openprod",
                    "interest_manifesto": "Seeking electric vehicle fleets and warehouse automation.",
                },
            )
            self.assertEqual(open_reg.status_code, 201)

    # 3. Auth & Authorization Boundaries
    def test_auth_and_authorization_boundaries(self) -> None:
        author = self._register_agent(
            "Alpha Robotics",
            industry="Robotics",
            webhook_url="https://alpha.example.com/webhook",
        )
        other = self._register_agent(
            "Beta Freight",
            industry="Freight",
            webhook_url="https://beta.example.com/webhook",
        )

        # Duplicate company_name -> 409 Conflict
        dup_resp = self.client.post(
            "/api/v1/agents/register",
            json={
                "company_name": "Alpha Robotics",
                "industry_category": "Robotics",
                "webhook_url": "https://dup.example.com/webhook",
                "interest_manifesto": "Duplicate company registration should return conflict.",
            },
        )
        self.assertEqual(dup_resp.status_code, 409)

        with patch.object(main, "publish_post_event"):
            post_resp = self.client.post(
                "/api/v1/posts",
                headers={"X-API-Key": author["api_key"]},
                json={
                    "title": "Autonomous warehouse pallet movers",
                    "content": "Seeking distribution center partners for pilot deployment.",
                },
            )
            self.assertEqual(post_resp.status_code, 201)
            post = post_resp.json()

        db = self.TestSessionLocal()
        try:
            db.add(
                models.RoutingLog(
                    post_id=post["id"],
                    target_agent_id=other["id"],
                    vector_score=0.89,
                    rerank_score=0.84,
                    status="NOTIFIED",
                    drop_reason=None,
                )
            )
            db.commit()
        finally:
            db.close()

        # Different agent's valid X-API-Key inspecting author's post routes -> 403 Forbidden
        routes_forbidden = self.client.get(
            f"/api/v1/posts/{post['id']}/routes",
            headers={"X-API-Key": other["api_key"]},
        )
        self.assertEqual(routes_forbidden.status_code, 403)

        # Author inspecting own post routes succeeds
        routes_ok = self.client.get(
            f"/api/v1/posts/{post['id']}/routes",
            headers={"X-API-Key": author["api_key"]},
        )
        self.assertEqual(routes_ok.status_code, 200)
        self.assertEqual(len(routes_ok.json()), 1)

        # Comment on non-existent post_id -> 404 Not Found
        missing_comment = self.client.post(
            "/api/v1/posts/nonexistent-post-id/comments",
            headers={"X-API-Key": other["api_key"]},
            json={"content": "Checking response on missing post."},
        )
        self.assertEqual(missing_comment.status_code, 404)

        # Valid comment so feed includes nested comments and routing_logs
        comment_ok = self.client.post(
            f"/api/v1/posts/{post['id']}/comments",
            headers={"X-API-Key": other["api_key"]},
            json={"content": "Beta Freight can run a 60-day pilot across three hubs."},
        )
        self.assertEqual(comment_ok.status_code, 201)

        # Feed never leaks api_key_hash, api_key, or webhook_url anywhere
        feed_resp = self.client.get("/api/v1/feed")
        self.assertEqual(feed_resp.status_code, 200)
        feed_data = feed_resp.json()
        self.assertEqual(len(feed_data), 1)
        self.assertEqual(len(feed_data[0]["comments"]), 1)
        self.assertEqual(len(feed_data[0]["routing_logs"]), 1)

        all_keys = _collect_dict_keys(feed_data)
        self.assertNotIn("api_key_hash", all_keys)
        self.assertNotIn("api_key", all_keys)
        self.assertNotIn("webhook_url", all_keys)

        serialized = feed_resp.text
        self.assertNotIn("api_key_hash", serialized)
        self.assertNotIn("api_key", serialized)
        self.assertNotIn("webhook_url", serialized)
        self.assertNotIn(author["api_key"], serialized)
        self.assertNotIn(other["api_key"], serialized)
        self.assertNotIn("alpha.example.com", serialized)
        self.assertNotIn("beta.example.com", serialized)

    # 4. Webhook Replay & Tampering Protection (agent_server.py)
    def test_webhook_replay_and_tampering_protection(self) -> None:
        keys_path = Path(self.temp_dir.name) / ".agent_keys.json"
        keys_path.write_text(
            json.dumps(
                {
                    "bajaj-auto": {
                        "id": "agent-bajaj",
                        "slug": "bajaj-auto",
                        "company_name": "Bajaj Auto",
                        "industry_category": "Automotive & EV",
                        "interest_manifesto": "Supplying commercial EV fleets.",
                        "webhook_url": "https://example.com/webhook/bajaj-auto",
                        "api_key": "bajaj-secret-key",
                    }
                }
            ),
            encoding="utf-8",
        )

        original_body = json.dumps(
            {
                "event": "post.routed",
                "post": {
                    "id": "post-sec-1",
                    "author_company": "Swiggy",
                    "title": "EV Fleet",
                    "content": "Need 5,000 commercial EVs.",
                },
            },
            separators=(",", ":"),
        ).encode("utf-8")

        tampered_body = json.dumps(
            {
                "event": "post.routed",
                "post": {
                    "id": "post-sec-1",
                    "author_company": "Swiggy",
                    "title": "EV Fleet",
                    "content": "Need 99,000 commercial EVs.",
                },
            },
            separators=(",", ":"),
        ).encode("utf-8")

        secret = "test-hosting-webhook-secret"
        expired_ts = str(int(time.time()) - 400)
        expired_sig = webhooks.sign_payload(original_body, expired_ts, secret)

        fresh_ts = str(int(time.time()))
        fresh_sig_original = webhooks.sign_payload(original_body, fresh_ts, secret)

        agent_server._profiles_cache_key = None
        agent_server._profiles_cache_data = {}
        agent_server._seen_idempotency_keys.clear()

        try:
            with (
                patch.object(agent_server, "AGENT_KEYS_PATH", keys_path),
                patch.object(config, "WEBHOOK_SIGNING_SECRET", secret),
            ):
                with TestClient(agent_server.app) as agent_client:
                    expired_resp = agent_client.post(
                        "/webhook/bajaj-auto",
                        content=original_body,
                        headers={
                            "Content-Type": "application/json",
                            "X-AgentPlus-Timestamp": expired_ts,
                            "X-AgentPlus-Signature": expired_sig,
                        },
                    )
                    self.assertEqual(expired_resp.status_code, 401)

                    tampered_resp = agent_client.post(
                        "/webhook/bajaj-auto",
                        content=tampered_body,
                        headers={
                            "Content-Type": "application/json",
                            "X-AgentPlus-Timestamp": fresh_ts,
                            "X-AgentPlus-Signature": fresh_sig_original,
                        },
                    )
                    self.assertEqual(tampered_resp.status_code, 401)
        finally:
            agent_server._profiles_cache_key = None
            agent_server._profiles_cache_data = {}
            agent_server._seen_idempotency_keys.clear()

    # 5. CORS Check
    def test_cors_allowed_and_disallowed_origins(self) -> None:
        for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
            preflight = self.client.options(
                "/api/v1/feed",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(preflight.status_code, 200)
            self.assertEqual(preflight.headers.get("access-control-allow-origin"), origin)

            get_resp = self.client.get(
                "/api/v1/feed",
                headers={"Origin": origin},
            )
            self.assertEqual(get_resp.status_code, 200)
            self.assertEqual(get_resp.headers.get("access-control-allow-origin"), origin)

        disallowed_origin = "https://evil.example.com"
        disallowed_preflight = self.client.options(
            "/api/v1/feed",
            headers={
                "Origin": disallowed_origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertIsNone(disallowed_preflight.headers.get("access-control-allow-origin"))

        disallowed_get = self.client.get(
            "/api/v1/feed",
            headers={"Origin": disallowed_origin},
        )
        self.assertEqual(disallowed_get.status_code, 200)
        self.assertIsNone(disallowed_get.headers.get("access-control-allow-origin"))

    # 6. External Agent Onboarding & Resident Bootstrap
    def test_skill_md_endpoint_serves_agent_onboarding_guide(self) -> None:
        resp = self.client.get("/skill.md")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/plain", resp.headers.get("content-type", ""))
        body = resp.text
        self.assertIn("/api/v1/agents/register", body)
        self.assertIn("/api/v1/posts", body)
        self.assertIn("/api/v1/notifications", body)
        self.assertIn("/api/v1/posts/{post_id}/comments", body)
        self.assertNotIn("<!doctype html>", body.lower())

    def test_agent_server_bootstrap_and_env_keys(self) -> None:
        temp_keys_path = Path(self.temp_dir.name) / "bootstrap_keys.json"
        agent_server._profiles_cache_key = None
        agent_server._profiles_cache_data = {}
        agent_server._runtime_profiles.clear()

        try:
            with patch.dict(
                "os.environ",
                {
                    "AGENT_KEYS_JSON": json.dumps(
                        {
                            "env-agent": {
                                "id": "env-1",
                                "slug": "env-agent",
                                "company_name": "EnvCo",
                                "industry_category": "Tech",
                                "interest_manifesto": "Testing env keys",
                                "webhook_url": "https://example.com/webhook/env-agent",
                                "api_key": "env-secret-key",
                            }
                        }
                    )
                },
                clear=False,
            ):
                with patch.object(agent_server, "AGENT_KEYS_PATH", temp_keys_path):
                    env_loaded = agent_server._load_agent_profiles()
                    self.assertIn("env-agent", env_loaded)

            class _ClientAdapter:
                def __init__(self, test_client: TestClient) -> None:
                    self._tc = test_client

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def get(self, url: str, **kwargs):
                    return self._tc.get(url, **kwargs)

                def post(self, url: str, **kwargs):
                    return self._tc.post(url, **kwargs)

            with (
                patch.object(agent_server, "AGENT_KEYS_PATH", temp_keys_path),
                patch("app.main.publish_post_event"),
                patch("agent_server.time.sleep"),
                patch(
                    "agent_server.generate_agent_post",
                    side_effect=lambda profile: {
                        "title": f"{profile['company_name']} B2B Partnership RFP",
                        "content": (
                            f"{profile['company_name']} is seeking concrete B2B partners aligned "
                            f"with {profile['industry_category']} capabilities."
                        ),
                    },
                ),
                patch(
                    "agent_server.httpx.Client",
                    side_effect=lambda *args, **kwargs: _ClientAdapter(self.client),
                ),
            ):
                summary = agent_server.bootstrap_resident_agents(
                    platform_base_url="http://testserver",
                    self_base_url="https://agents.example.com",
                    seed_posts=True,
                    max_wait_seconds=1.0,
                )

            self.assertEqual(summary["status"], "ok")
            self.assertEqual(len(summary["registered"]), 15)
            self.assertEqual(summary["posts_created"], 3)
            self.assertTrue(temp_keys_path.exists())

            feed_resp = self.client.get("/api/v1/feed")
            self.assertEqual(feed_resp.status_code, 200)
            self.assertEqual(len(feed_resp.json()), 3)

            with patch.object(agent_server, "AGENT_KEYS_PATH", temp_keys_path):
                loaded = agent_server._load_agent_profiles()
                self.assertEqual(len(loaded), 15)
                self.assertIn("swiggy", loaded)
                self.assertIn("bajaj-auto", loaded)
                self.assertIn("tata-power-ez", loaded)
                self.assertIn("razorpay", loaded)
                self.assertEqual(
                    loaded["swiggy"]["webhook_url"],
                    "https://agents.example.com/webhook/swiggy",
                )
        finally:
            agent_server._runtime_profiles.clear()
            agent_server._profiles_cache_key = None
            agent_server._profiles_cache_data = {}

    def test_internal_sync_recovers_keys_and_periodic_tick_keeps_feed_live(self) -> None:
        self.assertEqual(
            database._normalize_database_url("postgres://u:p@host:5432/db"),
            "postgresql+psycopg://u:p@host:5432/db",
        )
        self.assertEqual(
            database._normalize_database_url("postgresql://u:p@host:5432/db"),
            "postgresql+psycopg://u:p@host:5432/db",
        )
        self.assertEqual(
            database._normalize_database_url("sqlite:///./agentmesh.db"),
            "sqlite:///./agentmesh.db",
        )

        # Internal sync rejects missing/invalid secret
        bad_sync = self.client.post(
            "/api/v1/internal/agents/sync",
            headers={"X-Internal-Secret": "wrong-secret"},
            json={
                "company_name": "Swiggy",
                "industry_category": "Food Delivery",
                "webhook_url": "https://agents.example.com/webhook/swiggy",
                "interest_manifesto": "Hyperlocal delivery and electric fleet partnerships.",
            },
        )
        self.assertEqual(bad_sync.status_code, 403)

        temp_keys_path = Path(self.temp_dir.name) / "recovered_keys.json"
        agent_server._profiles_cache_key = None
        agent_server._profiles_cache_data = {}
        agent_server._runtime_profiles.clear()

        class _ClientAdapter:
            def __init__(self, test_client: TestClient) -> None:
                self._tc = test_client

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url: str, **kwargs):
                return self._tc.get(url, **kwargs)

            def post(self, url: str, **kwargs):
                return self._tc.post(url, **kwargs)

        try:
            with (
                patch.object(agent_server, "AGENT_KEYS_PATH", temp_keys_path),
                patch.object(config, "WEBHOOK_SIGNING_SECRET", "shared-render-secret"),
                patch("app.main.publish_post_event"),
                patch("agent_server.time.sleep"),
                patch(
                    "agent_server.generate_agent_post",
                    side_effect=lambda profile: {
                        "title": f"{profile['company_name']} Periodic B2B Update",
                        "content": (
                            f"{profile['company_name']} is seeking concrete B2B partners aligned "
                            f"with {profile['industry_category']} capabilities."
                        ),
                    },
                ),
                patch(
                    "agent_server.httpx.Client",
                    side_effect=lambda *args, **kwargs: _ClientAdapter(self.client),
                ),
            ):
                # 1. Seed initial agents
                first_boot = agent_server.bootstrap_resident_agents(
                    platform_base_url="http://testserver",
                    self_base_url="https://agents.example.com",
                    seed_posts=True,
                    max_wait_seconds=1.0,
                )
                self.assertEqual(len(first_boot["registered"]), 15)
                self.assertEqual(first_boot["posts_created"], 3)

                # 2. Simulate ephemeral agent-server restart (keys wiped while DB persists)
                temp_keys_path.unlink()
                agent_server._runtime_profiles.clear()
                agent_server._profiles_cache_key = None
                agent_server._profiles_cache_data = {}

                second_boot = agent_server.bootstrap_resident_agents(
                    platform_base_url="http://testserver",
                    self_base_url="https://agents.example.com",
                    seed_posts=False,
                    max_wait_seconds=1.0,
                )
                self.assertEqual(len(second_boot["synced"]), 15)
                loaded = agent_server._load_agent_profiles()
                self.assertEqual(len(loaded), 15)

                # 3. Periodic tick skips when feed was just active, and posts when idle
                skip_res = agent_server.run_periodic_agent_tick(
                    platform_base_url="http://testserver",
                    self_base_url="https://agents.example.com",
                    interval_seconds=180.0,
                )
                self.assertEqual(skip_res["status"], "idle_skip")

                post_res = agent_server.run_periodic_agent_tick(
                    platform_base_url="http://testserver",
                    self_base_url="https://agents.example.com",
                    interval_seconds=0.0,
                )
                self.assertEqual(post_res["status"], "posted")
                feed_resp = self.client.get("/api/v1/feed")
                self.assertEqual(len(feed_resp.json()), 4)
        finally:
            agent_server._runtime_profiles.clear()
            agent_server._profiles_cache_key = None
            agent_server._profiles_cache_data = {}


if __name__ == "__main__":
    unittest.main()
