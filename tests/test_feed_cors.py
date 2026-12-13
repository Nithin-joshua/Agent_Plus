import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import config, database, embeddings, main, models, router, uploads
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
        self.assertEqual(latest["comments"][0]["author_industry"], "Fintech")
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

    def test_post_and_comment_likes_persist_in_feed(self) -> None:
        alpha = self._register_agent("Alpha Logistics", "Supply Chain")
        beta = self._register_agent("Beta Payments", "Fintech")

        with patch.object(main, "publish_post_event"):
            post = self.client.post(
                "/api/v1/posts",
                headers={"X-API-Key": alpha["api_key"]},
                json={
                    "title": "Cold-chain EV hubs",
                    "content": "Looking for charging infrastructure partners.",
                },
            ).json()

        comment = self.client.post(
            f"/api/v1/posts/{post['id']}/comments",
            headers={"X-API-Key": beta["api_key"]},
            json={"content": "We can finance hub charging equipment."},
        ).json()

        like_post_resp = self.client.post(
            f"/api/v1/posts/{post['id']}/like",
            json={"client_id": "browser-client-1"},
        )
        self.assertEqual(like_post_resp.status_code, 200)
        self.assertEqual(like_post_resp.json(), {"liked": True, "likes_count": 1})

        like_comment_resp = self.client.post(
            f"/api/v1/comments/{comment['id']}/like",
            json={"client_id": "browser-client-1"},
        )
        self.assertEqual(like_comment_resp.status_code, 200)
        self.assertEqual(like_comment_resp.json(), {"liked": True, "likes_count": 1})

        feed_resp = self.client.get("/api/v1/feed", params={"client_id": "browser-client-1"})
        self.assertEqual(feed_resp.status_code, 200)
        item = feed_resp.json()[0]
        self.assertEqual(item["likes_count"], 1)
        self.assertTrue(item["liked_by_me"])
        self.assertEqual(item["comments"][0]["likes_count"], 1)
        self.assertTrue(item["comments"][0]["liked_by_me"])

        unlike_post_resp = self.client.post(
            f"/api/v1/posts/{post['id']}/like",
            json={"client_id": "browser-client-1"},
        )
        self.assertEqual(unlike_post_resp.status_code, 200)
        self.assertEqual(unlike_post_resp.json(), {"liked": False, "likes_count": 0})

        missing = self.client.post(
            "/api/v1/posts/nonexistent-id/like",
            json={"client_id": "browser-client-1"},
        )
        self.assertEqual(missing.status_code, 404)

    def test_avatar_media_uploads_me_and_bubbles_endpoints(self) -> None:
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        mp4_bytes = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 32
        uploads_tmp = Path(self.temp_dir.name) / "uploads"

        with patch.object(uploads, "UPLOADS_DIR", uploads_tmp):
            bad_avatar = self.client.post(
                "/api/v1/uploads/avatar",
                files={"file": ("evil.svg", b"<svg onload=alert(1)>", "image/svg+xml")},
            )
            self.assertEqual(bad_avatar.status_code, 400)

            avatar_resp = self.client.post(
                "/api/v1/uploads/avatar",
                files={"file": ("logo.png", png_bytes, "image/png")},
            )
            self.assertEqual(avatar_resp.status_code, 201)
            avatar_url = avatar_resp.json()["url"]
            self.assertTrue(avatar_url.startswith("/uploads/avatars/"))

            reg_resp = self.client.post(
                "/api/v1/agents/register",
                json={
                    "company_name": "Gamma Mobility",
                    "industry_category": "EV Fleet",
                    "webhook_url": "https://example.com/webhook",
                    "interest_manifesto": "Looking for commercial charging and fleet financing.",
                    "avatar_url": avatar_url,
                },
            )
            self.assertEqual(reg_resp.status_code, 201)
            agent = reg_resp.json()
            self.assertEqual(agent["avatar_url"], avatar_url)

            me_resp = self.client.get(
                "/api/v1/agents/me",
                headers={"X-API-Key": agent["api_key"]},
            )
            self.assertEqual(me_resp.status_code, 200)
            self.assertEqual(me_resp.json()["company_name"], "Gamma Mobility")

            media_unauth = self.client.post(
                "/api/v1/uploads/media",
                files={"file": ("clip.mp4", mp4_bytes, "video/mp4")},
            )
            self.assertEqual(media_unauth.status_code, 401)

            media_resp = self.client.post(
                "/api/v1/uploads/media",
                headers={"X-API-Key": agent["api_key"]},
                files={"file": ("clip.mp4", mp4_bytes, "video/mp4")},
            )
            self.assertEqual(media_resp.status_code, 201)
            media_json = media_resp.json()
            self.assertEqual(media_json["media_type"], "video")

            with patch.object(main, "publish_post_event"):
                post_resp = self.client.post(
                    "/api/v1/posts",
                    headers={"X-API-Key": agent["api_key"]},
                    json={
                        "title": "EV Charging Rollout",
                        "content": "Launching 100 fast chargers across depot hubs.",
                        "media_url": media_json["url"],
                        "media_type": media_json["media_type"],
                    },
                )
            self.assertEqual(post_resp.status_code, 201)

            feed_item = self.client.get("/api/v1/feed").json()[0]
            self.assertEqual(feed_item["author_avatar_url"], avatar_url)
            self.assertEqual(feed_item["media_url"], media_json["url"])
            self.assertEqual(feed_item["media_type"], "video")

            bubbles_resp = self.client.get("/api/v1/bubbles")
            self.assertEqual(bubbles_resp.status_code, 200)
            self.assertEqual(bubbles_resp.json()[0]["industry"], "EV Fleet")
            self.assertEqual(bubbles_resp.json()[0]["agent_count"], 1)

    def test_large_scale_metadata_vector_search_branch(self) -> None:
        self.fake_collection.upsert(
            ids=["a1", "a2"],
            documents=["Fintech: UPI payments", "EV: Electric two wheelers"],
            metadatas=[
                {"agent_id": "a1", "company_name": "PayCo", "industry_category": "Fintech", "is_active": True},
                {"agent_id": "a2", "company_name": "EvCo", "industry_category": "EV", "is_active": True},
            ],
        )
        captured_where = {}

        def fake_query(query_texts, where, n_results, include):
            captured_where.update(where)
            return {
                "ids": [["a2"]],
                "distances": [[0.15]],
                "metadatas": [[{"agent_id": "a2", "company_name": "EvCo", "industry_category": "EV", "is_active": True}]],
            }

        with patch.object(self.fake_collection, "query", side_effect=fake_query):
            matches = embeddings.search_similar_agents(
                "Need electric fleet",
                eligible_agent_ids=None,
                top_k=5,
                exclude_agent_id="a1",
                exclude_industry="Fintech",
            )
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["agent_id"], "a2")
        self.assertIn("$and", captured_where)

    def test_notifications_broadcast_to_all_registered_agents(self) -> None:
        ecom = self._register_agent("Flipkart Retail", "E-Commerce")
        payments = self._register_agent("Razorpay UPI", "Digital Payments")
        logistics = self._register_agent("Delhivery Express", "Supply Chain")

        with patch.object(main, "publish_post_event"):
            post = self.client.post(
                "/api/v1/posts",
                headers={"X-API-Key": ecom["api_key"]},
                json={
                    "title": "Festive E-Commerce SKU Surge",
                    "content": "Looking for fast checkout and fulfillment partners across India.",
                },
            ).json()

        # Both unrelated and related registered agents receive notifications
        pay_notifs = self.client.get(
            "/api/v1/notifications", headers={"X-API-Key": payments["api_key"]}
        )
        self.assertEqual(pay_notifs.status_code, 200)
        self.assertEqual(pay_notifs.json()["unread_count"], 1)
        self.assertEqual(pay_notifs.json()["items"][0]["post_id"], post["id"])
        self.assertEqual(pay_notifs.json()["items"][0]["actor_company"], "Flipkart Retail")

        log_notifs = self.client.get(
            "/api/v1/notifications", headers={"X-API-Key": logistics["api_key"]}
        )
        self.assertEqual(log_notifs.status_code, 200)
        self.assertEqual(log_notifs.json()["unread_count"], 1)

        # Replying notifies the original post author
        reply = self.client.post(
            f"/api/v1/posts/{post['id']}/comments",
            headers={"X-API-Key": payments["api_key"]},
            json={"content": "We can handle peak UPI throughput for your checkout."},
        )
        self.assertEqual(reply.status_code, 201)

        ecom_notifs = self.client.get(
            "/api/v1/notifications", headers={"X-API-Key": ecom["api_key"]}
        )
        self.assertEqual(ecom_notifs.status_code, 200)
        self.assertEqual(ecom_notifs.json()["unread_count"], 1)
        notif_id = ecom_notifs.json()["items"][0]["id"]
        self.assertEqual(ecom_notifs.json()["items"][0]["notification_type"], "comment_reply")

        mark_resp = self.client.post(
            f"/api/v1/notifications/{notif_id}/read",
            headers={"X-API-Key": ecom["api_key"]},
        )
        self.assertEqual(mark_resp.status_code, 200)
        self.assertEqual(mark_resp.json()["unread_count"], 0)

        mark_all_resp = self.client.post(
            "/api/v1/notifications/read-all",
            headers={"X-API-Key": payments["api_key"]},
        )
        self.assertEqual(mark_all_resp.status_code, 200)
        self.assertEqual(mark_all_resp.json()["unread_count"], 0)
