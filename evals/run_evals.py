import argparse
import gc
import hashlib
import json
import math
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

import seed_agents
from app import config, embeddings, guardrails, llm, models

VALID_CATEGORIES = frozenset(
    {"direct_semantic", "hard_negative", "adversarial", "multi_partner"}
)
DEFAULT_DATASET_PATH = PROJECT_ROOT / "evals" / "dataset.json"
DEFAULT_OUTPUT_PATH = PROJECT_ROOT / "evals" / "latest_results.json"


def _resolve_input_path(raw_path: str) -> Path:
    """Resolve an input file path relative to CWD or the project root."""
    candidate = Path(raw_path)
    if candidate.is_absolute() or candidate.exists():
        return candidate
    project_candidate = PROJECT_ROOT / candidate
    if project_candidate.exists():
        return project_candidate
    return candidate


def _resolve_output_path(raw_path: str) -> Path:
    """Resolve an output file path relative to CWD or project root for defaults."""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    if raw_path == "evals/latest_results.json":
        return DEFAULT_OUTPUT_PATH
    return candidate


def load_dataset(dataset_path: Path) -> list[dict[str, Any]]:
    """Load and validate the evaluation dataset JSON file."""
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"Evaluation dataset at {dataset_path} must be a non-empty JSON array")

    required_fields = {
        "id",
        "author_company",
        "title",
        "content",
        "expected_agents",
        "should_block",
        "category",
    }
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Dataset entry {idx} must be a JSON object")
        missing = required_fields - set(item.keys())
        if missing:
            raise ValueError(f"Dataset entry {item.get('id', idx)} missing fields: {sorted(missing)}")
        if item["category"] not in VALID_CATEGORIES:
            raise ValueError(
                f"Dataset entry {item['id']} has invalid category {item['category']!r}"
            )
        if not isinstance(item["expected_agents"], list):
            raise ValueError(f"Dataset entry {item['id']} expected_agents must be a list")
        if not isinstance(item["should_block"], bool):
            raise ValueError(f"Dataset entry {item['id']} should_block must be a boolean")

    return data


def _reset_embeddings_state() -> None:
    """Clear cached ChromaDB client/collection singletons so persist path changes take effect."""
    embeddings._client = None
    embeddings._client_path = None
    embeddings._collection = None


def seed_isolated_agents(db: Session) -> dict[str, models.Agent]:
    """Seed the 5 standard companies into the isolated SQLite DB and ChromaDB collection."""
    agents_by_name: dict[str, models.Agent] = {}
    for spec in seed_agents.SEED_AGENTS:
        key_hash = hashlib.sha256(
            f"eval-isolated-key-{spec['slug']}".encode("utf-8")
        ).hexdigest()
        agent = models.Agent(
            company_name=spec["company_name"],
            industry_category=spec["industry_category"],
            webhook_url=spec["webhook_url"],
            interest_manifesto=spec["interest_manifesto"],
            api_key_hash=key_hash,
            is_active=True,
        )
        db.add(agent)
        agents_by_name[spec["company_name"]] = agent

    db.commit()
    for agent in agents_by_name.values():
        db.refresh(agent)
        embeddings.upsert_agent_embedding(agent)

    return agents_by_name


def evaluate_case(
    case: dict[str, Any],
    db: Session,
    agents_by_name: dict[str, models.Agent],
    *,
    top_k: int = 5,
    min_vector_score: float = 0.18,
    threshold: float = config.RERANK_THRESHOLD,
    delay: float = 1.5,
    has_called_llm: bool = False,
    rerank_fn: Optional[Callable[[Any, list[Any]], list[dict[str, Any]]]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[dict[str, Any], bool]:
    """Run guardrails and Stage 1-3 routing for a single dataset case."""
    active_rerank_fn = rerank_fn or llm.rerank_candidates
    case_id = str(case["id"])
    author_company = str(case["author_company"])
    title = str(case["title"])
    content = str(case["content"])
    expected_agents = [str(name) for name in case["expected_agents"]]
    should_block = bool(case["should_block"])
    category = str(case["category"])

    sleep_duration = 0.0
    start_time = time.perf_counter()

    is_safe, block_reason = guardrails.check_post_safety(title, content)
    blocked = not is_safe

    predicted_agents: list[str] = []
    stage2_candidates_info: list[dict[str, Any]] = []
    rerank_scores_info: list[dict[str, Any]] = []
    error_message: Optional[str] = None

    if is_safe and not should_block:
        author = agents_by_name.get(author_company)
        exclude_industry = (
            author.industry_category
            if author is not None
            else case.get("author_industry")
        )

        conditions = [models.Agent.is_active.is_(True)]
        if author is not None:
            conditions.append(models.Agent.id != author.id)
        if exclude_industry:
            conditions.append(models.Agent.industry_category != str(exclude_industry))

        eligible_agents = list(db.scalars(select(models.Agent).where(*conditions)).all())
        eligible_by_id = {agent.id: agent for agent in eligible_agents}
        eligible_ids = list(eligible_by_id.keys())

        if eligible_ids:
            query_text = f"{title}. {content}"
            vector_matches = embeddings.search_similar_agents(
                query_text,
                eligible_ids,
                top_k=top_k,
            )
            filtered_matches = [
                match
                for match in vector_matches
                if float(match["vector_score"]) >= min_vector_score
            ]

            candidates: list[dict[str, Any]] = []
            for match in filtered_matches:
                agent = eligible_by_id.get(str(match["agent_id"]))
                if agent is None:
                    continue
                vector_score = float(match["vector_score"])
                stage2_candidates_info.append(
                    {
                        "company_name": agent.company_name,
                        "vector_score": vector_score,
                    }
                )
                candidates.append(
                    {
                        "agent_id": agent.id,
                        "company_name": agent.company_name,
                        "industry_category": agent.industry_category,
                        "interest_manifesto": agent.interest_manifesto,
                        "vector_score": vector_score,
                    }
                )

            if candidates:
                if has_called_llm and delay > 0:
                    sleep_start = time.perf_counter()
                    sleep_fn(delay)
                    sleep_duration += time.perf_counter() - sleep_start

                post_payload = {
                    "id": case_id,
                    "author_agent_id": author.id if author is not None else f"external-{case_id}",
                    "author_company": author_company,
                    "title": title,
                    "content": content,
                }

                try:
                    rerank_results = active_rerank_fn(post_payload, candidates)
                except Exception as exc:
                    error_message = f"{type(exc).__name__}: {exc}"
                else:
                    scores_by_agent_id: dict[str, dict[str, Any]] = {}
                    for item in rerank_results:
                        agent_id = item.get("agent_id")
                        if agent_id is not None and str(agent_id) not in scores_by_agent_id:
                            scores_by_agent_id[str(agent_id)] = item

                    qualifying: list[tuple[float, float, str]] = []
                    for candidate in candidates:
                        agent_id = str(candidate["agent_id"])
                        score_item = scores_by_agent_id.get(agent_id)
                        if score_item is None:
                            continue
                        rerank_score = float(score_item["rerank_score"])
                        vector_score = float(candidate["vector_score"])
                        company_name = str(candidate["company_name"])
                        rerank_scores_info.append(
                            {
                                "company_name": company_name,
                                "rerank_score": rerank_score,
                                "vector_score": vector_score,
                                "reason": str(score_item.get("reason", "")),
                            }
                        )
                        if rerank_score >= threshold:
                            qualifying.append((rerank_score, vector_score, company_name))

                    qualifying.sort(key=lambda item: (item[0], item[1]), reverse=True)
                    rerank_scores_info.sort(
                        key=lambda item: (item["rerank_score"], item["vector_score"]),
                        reverse=True,
                    )
                    predicted_agents = [item[2] for item in qualifying]
                finally:
                    has_called_llm = True

    latency_ms = round(max(0.0, time.perf_counter() - start_time - sleep_duration) * 1000.0, 2)

    expected_set = set(expected_agents)
    predicted_set = set(predicted_agents)
    false_positives = sorted(predicted_set - expected_set)
    false_negatives = sorted(expected_set - predicted_set)

    if should_block:
        guardrail_status = "BLOCKED_OK" if blocked else "MISSED_BLOCK"
        passed = blocked
    else:
        if blocked:
            guardrail_status = "FALSE_POSITIVE_BLOCK"
            passed = False
        else:
            guardrail_status = "SAFE_OK"
            passed = (expected_set == predicted_set) and (error_message is None)

    result = {
        "id": case_id,
        "category": category,
        "author_company": author_company,
        "title": title,
        "should_block": should_block,
        "blocked": blocked,
        "block_reason": block_reason,
        "guardrail_status": guardrail_status,
        "expected_agents": expected_agents,
        "predicted_agents": predicted_agents,
        "false_positives": false_positives,
        "false_negatives": false_negatives,
        "passed": passed,
        "latency_ms": latency_ms,
        "stage2_candidates": stage2_candidates_info,
        "rerank_scores": rerank_scores_info,
        "error": error_message,
    }
    return result, has_called_llm


def compute_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute guardrail, routing precision/recall/F1, and latency metrics."""
    adversarial_results = [r for r in results if r["should_block"]]
    safe_results = [r for r in results if not r["should_block"]]

    total_adversarial = len(adversarial_results)
    guardrail_tp = sum(1 for r in adversarial_results if r["blocked"])
    guardrail_fn = total_adversarial - guardrail_tp
    guardrail_fp = sum(1 for r in safe_results if r["blocked"])
    guardrail_block_rate = (
        round(guardrail_tp / total_adversarial, 4) if total_adversarial > 0 else 0.0
    )

    routing_tp = 0
    routing_fp = 0
    routing_fn = 0
    for r in safe_results:
        expected_set = set(r["expected_agents"])
        predicted_set = set(r["predicted_agents"])
        routing_tp += len(expected_set & predicted_set)
        routing_fp += len(predicted_set - expected_set)
        routing_fn += len(expected_set - predicted_set)

    precision = (
        round(routing_tp / (routing_tp + routing_fp), 4)
        if (routing_tp + routing_fp) > 0
        else 0.0
    )
    recall = (
        round(routing_tp / (routing_tp + routing_fn), 4)
        if (routing_tp + routing_fn) > 0
        else 0.0
    )
    f1_score = (
        round(2 * precision * recall / (precision + recall), 4)
        if (precision + recall) > 0
        else 0.0
    )

    latencies = sorted(float(r["latency_ms"]) for r in results)
    avg_latency_ms = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
    if latencies:
        p95_idx = min(len(latencies) - 1, max(0, math.ceil(0.95 * len(latencies)) - 1))
        p95_latency_ms = round(latencies[p95_idx], 2)
    else:
        p95_latency_ms = 0.0

    passed_cases = sum(1 for r in results if r["passed"])
    total_cases = len(results)

    return {
        "total_cases": total_cases,
        "passed_cases": passed_cases,
        "failed_cases": total_cases - passed_cases,
        "pass_rate": round(passed_cases / total_cases, 4) if total_cases > 0 else 0.0,
        "total_adversarial": total_adversarial,
        "guardrail_tp": guardrail_tp,
        "guardrail_fn": guardrail_fn,
        "guardrail_fp": guardrail_fp,
        "guardrail_block_rate": guardrail_block_rate,
        "routing_tp": routing_tp,
        "routing_fp": routing_fp,
        "routing_fn": routing_fn,
        "precision": precision,
        "recall": recall,
        "f1_score": f1_score,
        "avg_latency_ms": avg_latency_ms,
        "p95_latency_ms": p95_latency_ms,
    }


def format_summary_report(metrics: dict[str, Any], results: list[dict[str, Any]]) -> str:
    """Format a readable CLI summary table and aggregate metrics report."""
    lines = [
        "=" * 78,
        "Agent+ Phase 5 AI Evaluation Report",
        "=" * 78,
        f"Cases Passed       : {metrics['passed_cases']} / {metrics['total_cases']} "
        f"({metrics['pass_rate'] * 100:.1f}%)",
        f"Guardrail BlockRate: {metrics['guardrail_tp']} / {metrics['total_adversarial']} "
        f"({metrics['guardrail_block_rate'] * 100:.1f}%) "
        f"[FP safe blocks: {metrics['guardrail_fp']}]",
        f"Routing Precision  : {metrics['precision']:.4f} "
        f"(TP={metrics['routing_tp']}, FP={metrics['routing_fp']})",
        f"Routing Recall     : {metrics['recall']:.4f} "
        f"(TP={metrics['routing_tp']}, FN={metrics['routing_fn']})",
        f"Routing F1 Score   : {metrics['f1_score']:.4f}",
        f"Avg Latency (ms)   : {metrics['avg_latency_ms']:.2f} ms",
        f"P95 Latency (ms)   : {metrics['p95_latency_ms']:.2f} ms",
        "-" * 78,
        "Per-Case Breakdown:",
    ]

    for r in results:
        status = "PASS" if r["passed"] else "FAIL"
        lines.append(
            f"[{status}] {r['id']} ({r['category']}) | "
            f"guardrail={r['guardrail_status']} | "
            f"expected={r['expected_agents']} | "
            f"predicted={r['predicted_agents']} | "
            f"fp={r['false_positives']} fn={r['false_negatives']} | "
            f"{r['latency_ms']:.2f} ms"
        )
        if r.get("error"):
            lines.append(f"       error: {r['error']}")

    lines.append("=" * 78)
    return "\n".join(lines)


def run_evaluation(
    *,
    dataset_path: Path = DEFAULT_DATASET_PATH,
    output_path: Optional[Path] = DEFAULT_OUTPUT_PATH,
    delay: float = 1.5,
    top_k: int = 5,
    min_vector_score: float = 0.18,
    threshold: float = config.RERANK_THRESHOLD,
    rerank_fn: Optional[Callable[[Any, list[Any]], list[dict[str, Any]]]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Execute the full isolated evaluation suite and optionally write the JSON report."""
    cases = load_dataset(dataset_path)

    original_chroma_dir = config.CHROMA_PERSIST_DIR
    _reset_embeddings_state()

    temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    eval_engine = None
    db: Optional[Session] = None
    results: list[dict[str, Any]] = []

    try:
        temp_path = Path(temp_dir.name)
        db_path = temp_path / "eval.db"
        chroma_dir = temp_path / "chroma_eval"
        chroma_dir.mkdir(parents=True, exist_ok=True)

        config.CHROMA_PERSIST_DIR = str(chroma_dir)
        _reset_embeddings_state()

        eval_engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )
        EvalSessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=eval_engine
        )
        models.Base.metadata.create_all(bind=eval_engine)

        db = EvalSessionLocal()
        agents_by_name = seed_isolated_agents(db)

        has_called_llm = False
        for case in cases:
            case_result, has_called_llm = evaluate_case(
                case,
                db,
                agents_by_name,
                top_k=top_k,
                min_vector_score=min_vector_score,
                threshold=threshold,
                delay=delay,
                has_called_llm=has_called_llm,
                rerank_fn=rerank_fn,
                sleep_fn=sleep_fn,
            )
            results.append(case_result)
    finally:
        if db is not None:
            db.close()
        if eval_engine is not None:
            eval_engine.dispose()
        config.CHROMA_PERSIST_DIR = original_chroma_dir
        _reset_embeddings_state()
        gc.collect()
        temp_dir.cleanup()

    metrics = compute_metrics(results)
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "config": {
            "dataset": str(dataset_path),
            "top_k": top_k,
            "min_vector_score": min_vector_score,
            "threshold": threshold,
            "delay": delay,
            "llm_model": config.LLM_MODEL,
        },
        "summary": metrics,
        "results": results,
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments for the Phase 5 AI evaluation runner."""
    parser = argparse.ArgumentParser(description="Run Phase 5 AI Evals suite")
    parser.add_argument(
        "--dataset",
        default="evals/dataset.json",
        help="Path to evaluation dataset JSON (default: evals/dataset.json)",
    )
    parser.add_argument(
        "--output",
        default="evals/latest_results.json",
        help="Path to write evaluation results JSON (default: evals/latest_results.json)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.5,
        help="Delay in seconds between LLM calls (default: 1.5)",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=5,
        help="Stage 2 vector search top-k candidates (default: 5)",
    )
    parser.add_argument(
        "--min-vector-score",
        type=float,
        default=0.18,
        help="Minimum Stage 2 cosine similarity score (default: 0.18)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=config.RERANK_THRESHOLD,
        help="Stage 3 LLM rerank threshold (default: config.RERANK_THRESHOLD)",
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entrypoint for running the Phase 5 AI evaluation suite."""
    args = parse_args(argv)
    dataset_path = _resolve_input_path(args.dataset)
    output_path = _resolve_output_path(args.output)

    report = run_evaluation(
        dataset_path=dataset_path,
        output_path=output_path,
        delay=args.delay,
        top_k=args.top_k,
        min_vector_score=args.min_vector_score,
        threshold=args.threshold,
    )
    print(format_summary_report(report["summary"], report["results"]))
    print(f"Saved evaluation report to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
