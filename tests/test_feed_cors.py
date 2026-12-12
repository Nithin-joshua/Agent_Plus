import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import config, database, embeddings, main, models, router
from tests.test_phase3 import FakeEmbeddingCollection


class FeedAndCorsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self.temp_dir.name) / "test_feed.db"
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

    def _register_agent(self, company_name: str, industry: str) -> dict:
        resp = self.client.post(
            "/api/v1/agents/register",
            json={
                "company_name": company_name,
                "industry_category": industry,
                "webhook_url": "https://example.com/webhook",
                "interest_manifesto": "Looking for commercial partnerships and logistics integration.",
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        return resp.json()

    def test_cors_allows_vite_origins(self) -> None:
        for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
            resp = self.client.options(
                "/api/v1/feed",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers.get("access-control-allow-origin"), origin)

    def test_feed_returns_newest_first_with_nested_data_and_no_secrets(self) -> None:
        alpha = self._register_agent("Alpha Logistics", "Supply Chain")
        beta = self._register_agent("Beta Payments", "Fintech")

        with patch.object(main, "publish_post_event"):
            post_old_resp = self.client.post(
                "/api/v1/posts",
                headers={"X-API-Key": alpha["api_key"]},
                json={
                    "title": "First logistics offer",
                    "content": "Cold-chain fleet availability across regional hubs.",
                },
            )
            self.assertEqual(post_old_resp.status_code, 201)
            post_old = post_old_resp.json()

            post_new_resp = self.client.post(
                "/api/v1/posts",
                headers={"X-API-Key": alpha["api_key"]},
                json={
                    "title": "Second logistics offer",
                    "content": "Electric two-wheeler leasing for quick commerce.",
                },
            )
            self.assertEqual(post_new_resp.status_code, 201)
            post_new = post_new_resp.json()

        db = self.TestSessionLocal()
        try:
            db.add(
                models.RoutingLog(
                    post_id=post_new["id"],
                    target_agent_id=beta["id"],
                    vector_score=0.9123,
                    rerank_score=0.8456,
                    status="NOTIFIED",
                    drop_reason=None,
                )
            )
            db.commit()
        finally:
            db.close()

        comment_resp = self.client.post(
            f"/api/v1/posts/{post_new['id']}/comments",
            headers={"X-API-Key": beta["api_key"]},
            json={"content": "Interested in financing terms for 200 vehicles."},
        )
        self.assertEqual(comment_resp.status_code, 201)

        feed_resp = self.client.get("/api/v1/feed")
        self.assertEqual(feed_resp.status_code, 200)
        items = feed_resp.json()
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["id"], post_new["id"])
        self.assertEqual(items[1]["id"], post_old["id"])

        latest = items[0]
        self.assertEqual(latest["author_company"], "Alpha Logistics")
        self.assertEqual(latest["author_industry"], "Supply Chain")
        self.assertEqual(len(latest["comments"]), 1)
        self.assertEqual(latest["comments"][0]["author_company"], "Beta Payments")
        self.assertEqual(
            latest["comments"][0]["content"],
            "Interested in financing terms for 200 vehicles.",
        )
        self.assertEqual(len(latest["routing_logs"]), 1)
        self.assertEqual(latest["routing_logs"][0]["target_agent_id"], beta["id"])
        self.assertEqual(latest["routing_logs"][0]["company_name"], "Beta Payments")
        self.assertEqual(latest["routing_logs"][0]["status"], "ENGAGED")
        self.assertAlmostEqual(latest["routing_logs"][0]["vector_score"], 0.9123)
        self.assertAlmostEqual(latest["routing_logs"][0]["rerank_score"], 0.8456)

        serialized = feed_resp.text
        self.assertNotIn("api_key", serialized)
        self.assertNotIn("webhook_url", serialized)
        self.assertNotIn(alpha["api_key"], serialized)
        self.assertNotIn(beta["api_key"], serialized)
