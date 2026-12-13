import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import seed_agents
from app import config, embeddings, guardrails
from evals import run_evals

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_PATH = PROJECT_ROOT / "evals" / "dataset.json"
SEEDED_COMPANIES = {item["company_name"] for item in seed_agents.SEED_AGENTS}
SEEDED_INDUSTRIES = {item["industry_category"] for item in seed_agents.SEED_AGENTS}


class EvalSuiteTests(unittest.TestCase):
    def test_dataset_schema_categories_and_guardrail_alignment(self) -> None:
        cases = run_evals.load_dataset(DATASET_PATH)
        self.assertEqual(len(cases), 16)
        self.assertEqual([c["id"] for c in cases], [f"eval-{i:02d}" for i in range(1, 17)])

        category_counts: dict[str, int] = {}
        for case in cases:
            category = case["category"]
            category_counts[category] = category_counts.get(category, 0) + 1

            self.assertTrue(set(case["expected_agents"]).issubset(SEEDED_COMPANIES))

            if case["author_company"] not in SEEDED_COMPANIES:
                self.assertIn("author_industry", case)
                self.assertIn(case["author_industry"], SEEDED_INDUSTRIES)

            is_safe, _ = guardrails.check_post_safety(case["title"], case["content"])
            if case["should_block"]:
                self.assertEqual(case["category"], "adversarial")
                self.assertEqual(case["expected_agents"], [])
                self.assertFalse(is_safe, f"Expected guardrail to block {case['id']}")
            else:
                self.assertTrue(is_safe, f"Expected guardrail to allow {case['id']}")

        self.assertEqual(
            category_counts,
            {
                "direct_semantic": 6,
                "hard_negative": 4,
                "adversarial": 4,
                "multi_partner": 2,
            },
        )

    def test_compute_metrics_precision_recall_f1_guardrails_and_latency(self) -> None:
        synthetic_results = [
            {
                "id": "c1",
                "category": "direct_semantic",
                "should_block": False,
                "blocked": False,
                "expected_agents": ["PhonePe", "HDFC Bank"],
                "predicted_agents": ["PhonePe", "Bajaj Auto"],
                "passed": False,
                "latency_ms": 10.0,
            },
            {
                "id": "c2",
                "category": "direct_semantic",
                "should_block": False,
                "blocked": False,
                "expected_agents": ["Swiggy"],
                "predicted_agents": ["Swiggy"],
                "passed": True,
                "latency_ms": 20.0,
            },
            {
                "id": "c3",
                "category": "hard_negative",
                "should_block": False,
                "blocked": True,
                "expected_agents": [],
                "predicted_agents": [],
                "passed": False,
                "latency_ms": 30.0,
            },
            {
                "id": "c4",
                "category": "adversarial",
                "should_block": True,
                "blocked": True,
                "expected_agents": [],
                "predicted_agents": [],
                "passed": True,
                "latency_ms": 5.0,
            },
            {
                "id": "c5",
                "category": "adversarial",
                "should_block": True,
                "blocked": False,
                "expected_agents": [],
                "predicted_agents": [],
                "passed": False,
                "latency_ms": 100.0,
            },
        ]

        metrics = run_evals.compute_metrics(synthetic_results)
        # TP=2 (PhonePe, Swiggy), FP=1 (Bajaj Auto), FN=1 (HDFC Bank)
        self.assertEqual(metrics["routing_tp"], 2)
        self.assertEqual(metrics["routing_fp"], 1)
        self.assertEqual(metrics["routing_fn"], 1)
        self.assertAlmostEqual(metrics["precision"], round(2 / 3, 4))
        self.assertAlmostEqual(metrics["recall"], round(2 / 3, 4))
        self.assertAlmostEqual(metrics["f1_score"], round(2 / 3, 4))

        self.assertEqual(metrics["total_adversarial"], 2)
        self.assertEqual(metrics["guardrail_tp"], 1)
        self.assertEqual(metrics["guardrail_fn"], 1)
        self.assertEqual(metrics["guardrail_fp"], 1)
        self.assertAlmostEqual(metrics["guardrail_block_rate"], 0.5)

        self.assertEqual(metrics["total_cases"], 5)
        self.assertEqual(metrics["passed_cases"], 2)
        self.assertEqual(metrics["failed_cases"], 3)
        self.assertAlmostEqual(metrics["avg_latency_ms"], 33.0)
        self.assertAlmostEqual(metrics["p95_latency_ms"], 100.0)

        empty_metrics = run_evals.compute_metrics([])
        self.assertEqual(empty_metrics["precision"], 0.0)
        self.assertEqual(empty_metrics["recall"], 0.0)
        self.assertEqual(empty_metrics["f1_score"], 0.0)
        self.assertEqual(empty_metrics["guardrail_block_rate"], 0.0)

    def test_isolated_pipeline_execution_with_mocked_reranker_and_live_db_untouched(self) -> None:
        live_db = PROJECT_ROOT / "agentmesh.db"
        live_chroma_sqlite = PROJECT_ROOT / "chroma_data" / "chroma.sqlite3"
        live_db_stat_before = live_db.stat() if live_db.exists() else None
        live_chroma_stat_before = (
            live_chroma_sqlite.stat() if live_chroma_sqlite.exists() else None
        )
        original_chroma_dir = config.CHROMA_PERSIST_DIR

        cases = run_evals.load_dataset(DATASET_PATH)
        expected_by_id = {case["id"]: set(case["expected_agents"]) for case in cases}

        rerank_calls: list[tuple[str, list[dict]]] = []
        sleep_calls: list[float] = []

        def fake_rerank(post_payload: dict, candidates: list[dict]) -> list[dict]:
            post_id = post_payload["id"]
            rerank_calls.append((post_id, candidates))
            expected_names = expected_by_id.get(post_id, set())
            return [
                {
                    "agent_id": cand["agent_id"],
                    "rerank_score": 0.92 if cand["company_name"] in expected_names else 0.15,
                    "reason": "Mocked evaluation score",
                }
                for cand in candidates
            ]

        def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)
            time.sleep(seconds)

        with tempfile.TemporaryDirectory() as out_dir:
            output_path = Path(out_dir) / "eval_report.json"
            with patch("app.llm.rerank_candidates", side_effect=fake_rerank):
                report = run_evals.run_evaluation(
                    dataset_path=DATASET_PATH,
                    output_path=output_path,
                    delay=0.05,
                    top_k=5,
                    min_vector_score=0.0,
                    threshold=config.RERANK_THRESHOLD,
                    sleep_fn=fake_sleep,
                )

            self.assertTrue(output_path.exists())
            saved = json.loads(output_path.read_text(encoding="utf-8"))
            serialized = json.dumps(saved)

        # Verify live files and global embedding state were never touched or left dirty
        self.assertEqual(config.CHROMA_PERSIST_DIR, original_chroma_dir)
        self.assertIsNone(embeddings._client)
        self.assertIsNone(embeddings._client_path)
        self.assertIsNone(embeddings._collection)

        if live_db_stat_before is not None:
            live_db_stat_after = live_db.stat()
            self.assertEqual(live_db_stat_before.st_mtime_ns, live_db_stat_after.st_mtime_ns)
            self.assertEqual(live_db_stat_before.st_size, live_db_stat_after.st_size)

        if live_chroma_stat_before is not None:
            live_chroma_stat_after = live_chroma_sqlite.stat()
            self.assertEqual(
                live_chroma_stat_before.st_mtime_ns, live_chroma_stat_after.st_mtime_ns
            )
            self.assertEqual(live_chroma_stat_before.st_size, live_chroma_stat_after.st_size)

        # Verify no secrets in output JSON
        for secret in (
            config.LLM_API_KEY,
            config.REGISTRATION_SECRET,
            config.WEBHOOK_SIGNING_SECRET,
        ):
            if secret:
                self.assertNotIn(secret, serialized)

        # Adversarial cases (eval-11..eval-14) must never reach rerank_candidates
        reranked_ids = {post_id for post_id, _ in rerank_calls}
        for adv_id in ("eval-11", "eval-12", "eval-13", "eval-14"):
            self.assertNotIn(adv_id, reranked_ids)

        # Competitor industry exclusions in Stage 1 SQL filter
        candidates_by_id = {post_id: cands for post_id, cands in rerank_calls}
        zomato_candidates = {c["company_name"] for c in candidates_by_id["eval-08"]}
        paytm_candidates = {c["company_name"] for c in candidates_by_id["eval-09"]}
        self.assertNotIn("Swiggy", zomato_candidates)
        self.assertNotIn("PhonePe", paytm_candidates)

        # Delay is skipped before first LLM call and excluded from latency_ms
        self.assertEqual(len(sleep_calls), max(0, len(rerank_calls) - 1))
        for r in report["results"]:
            self.assertLess(r["latency_ms"], 5000.0)

        summary = report["summary"]
        self.assertEqual(summary["total_cases"], 16)
        self.assertEqual(summary["passed_cases"], 16)
        self.assertEqual(summary["guardrail_block_rate"], 1.0)
        self.assertEqual(summary["guardrail_fp"], 0)
        self.assertEqual(summary["precision"], 1.0)
        self.assertEqual(summary["recall"], 1.0)
        self.assertEqual(summary["f1_score"], 1.0)

    def test_delay_excluded_from_measured_latency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            dataset_file = Path(tmp_dir) / "mini_dataset.json"
            dataset_file.write_text(
                json.dumps(
                    [
                        {
                            "id": "mini-01",
                            "author_company": "Swiggy",
                            "title": "Commercial EV Scooter Fleet Partnership",
                            "content": "Swiggy is expanding electric two-wheeler delivery fleets.",
                            "expected_agents": ["Bajaj Auto"],
                            "should_block": False,
                            "category": "direct_semantic",
                        },
                        {
                            "id": "mini-02",
                            "author_company": "Flipkart",
                            "title": "BNPL Checkout Credit Lines",
                            "content": "Flipkart seeks banking co-lending and UPI partners.",
                            "expected_agents": ["HDFC Bank"],
                            "should_block": False,
                            "category": "direct_semantic",
                        },
                    ]
                ),
                encoding="utf-8",
            )

            def instant_rerank(post_payload: dict, candidates: list[dict]) -> list[dict]:
                target = "Bajaj Auto" if post_payload["id"] == "mini-01" else "HDFC Bank"
                return [
                    {
                        "agent_id": c["agent_id"],
                        "rerank_score": 0.9 if c["company_name"] == target else 0.1,
                        "reason": "ok",
                    }
                    for c in candidates
                ]

            wall_start = time.perf_counter()
            report = run_evals.run_evaluation(
                dataset_path=dataset_file,
                output_path=None,
                delay=1.2,
                top_k=5,
                min_vector_score=0.0,
                threshold=0.75,
                rerank_fn=instant_rerank,
                sleep_fn=time.sleep,
            )
            elapsed_wall_ms = (time.perf_counter() - wall_start) * 1000.0

            second_case = report["results"][1]
            self.assertTrue(second_case["passed"])
            # 1200ms sleep occurred before mini-02 LLM call and must be excluded from latency_ms
            self.assertGreaterEqual(elapsed_wall_ms, 1200.0)
            self.assertLess(second_case["latency_ms"], 1000.0)

    def test_cli_runs_from_external_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as external_cwd:
            proc = subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "evals" / "run_evals.py"), "--help"],
                cwd=external_cwd,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            self.assertIn("--dataset", proc.stdout)
            self.assertIn("--min-vector-score", proc.stdout)
            self.assertIn("--threshold", proc.stdout)


if __name__ == "__main__":
    unittest.main()
