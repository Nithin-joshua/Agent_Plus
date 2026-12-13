import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config
from app.database import SessionLocal
from app.embeddings import search_similar_agents
from app.llm import rerank_candidates
from app.models import Agent, Post, RoutingLog
from app.webhooks import deliver_webhook

logger = logging.getLogger(__name__)


def route_post(
    post: Post,
    db: Session,
    top_k: int = 5,
    min_vector_score: float = 0.18,
) -> list[RoutingLog]:
    """Run Stage 1-3 routing (SQL filter, vector search, LLM rerank) and webhook delivery."""
    if post.expires_at is not None and post.expires_at <= datetime.now(timezone.utc):
        return []

    author = db.get(Agent, post.author_agent_id)

    existing_logs = list(
        db.scalars(select(RoutingLog).where(RoutingLog.post_id == post.id)).all()
    )
    if existing_logs:
        logs = existing_logs
        candidate_logs = [log for log in existing_logs if log.status == "CANDIDATE"]
        if not candidate_logs:
            return existing_logs
    else:
        conditions = [
            Agent.is_active.is_(True),
            Agent.id != post.author_agent_id,
        ]
        if author is not None:
            conditions.append(Agent.industry_category != author.industry_category)

        eligible_count = int(
            db.scalar(select(func.count(Agent.id)).where(*conditions)) or 0
        )
        if eligible_count == 0:
            return []

        query_text = f"{post.title}. {post.content}"
        if eligible_count <= 500:
            eligible_agent_ids = list(db.scalars(select(Agent.id).where(*conditions)).all())
            matches = search_similar_agents(query_text, eligible_agent_ids, top_k=top_k)
        else:
            matches = search_similar_agents(
                query_text,
                None,
                top_k=top_k,
                exclude_agent_id=post.author_agent_id,
                exclude_industry=author.industry_category if author is not None else None,
            )
        if not matches:
            return []

        logs = []
        candidate_logs = []
        for match in matches:
            vector_score = float(match["vector_score"])
            if vector_score >= min_vector_score:
                log_status = "CANDIDATE"
                drop_reason = None
            else:
                log_status = "DROPPED"
                drop_reason = f"Below vector threshold ({vector_score} < {min_vector_score})"[:255]

            log = RoutingLog(
                post_id=post.id,
                target_agent_id=match["agent_id"],
                vector_score=vector_score,
                rerank_score=None,
                status=log_status,
                drop_reason=drop_reason,
            )
            logs.append(log)
            if log_status == "CANDIDATE":
                candidate_logs.append(log)

        db.add_all(logs)
        db.commit()
        for log in logs:
            db.refresh(log)

        if not candidate_logs:
            return logs

    candidate_agent_ids = [log.target_agent_id for log in candidate_logs]
    agents = list(db.scalars(select(Agent).where(Agent.id.in_(candidate_agent_ids))).all())
    agents_by_id = {agent.id: agent for agent in agents}

    candidates: list[dict] = []
    for log in candidate_logs:
        agent = agents_by_id.get(log.target_agent_id)
        if agent is None:
            continue
        candidates.append(
            {
                "agent_id": agent.id,
                "company_name": agent.company_name,
                "industry_category": agent.industry_category,
                "interest_manifesto": agent.interest_manifesto,
                "vector_score": log.vector_score,
            }
        )

    post_payload = {
        "id": post.id,
        "author_agent_id": post.author_agent_id,
        "author_company": author.company_name if author is not None else "Unknown",
        "title": post.title,
        "content": post.content,
    }

    try:
        rerank_results = rerank_candidates(post_payload, candidates)
    except Exception:
        logger.exception("Stage 3 rerank failed for post_id=%s", post.id)
        for log in candidate_logs:
            log.status = "FAILED"
            log.drop_reason = "Rerank failed"
        db.commit()
        for log in logs:
            db.refresh(log)
        return logs

    scores_by_agent_id: dict[str, dict] = {}
    for item in rerank_results:
        agent_id = item.get("agent_id")
        if agent_id is not None and str(agent_id) not in scores_by_agent_id:
            scores_by_agent_id[str(agent_id)] = item

    scored_logs: list[RoutingLog] = []
    for log in candidate_logs:
        score_item = scores_by_agent_id.get(log.target_agent_id)
        if score_item is None:
            log.status = "FAILED"
            log.drop_reason = "Missing rerank score in LLM response"
            continue
        log.rerank_score = float(score_item["rerank_score"])
        scored_logs.append(log)

    qualifying_logs = [
        log
        for log in scored_logs
        if (log.rerank_score or 0.0) >= config.RERANK_THRESHOLD
    ]
    qualifying_logs.sort(
        key=lambda item: (item.rerank_score or 0.0, item.vector_score or 0.0),
        reverse=True,
    )

    max_notifications = max(0, config.MAX_NOTIFICATIONS_PER_POST)
    notified_logs = qualifying_logs[:max_notifications]
    notified_ids = {log.id for log in notified_logs}

    for log in scored_logs:
        if log.id in notified_ids:
            log.status = "NOTIFIED"
            log.drop_reason = None
        elif (log.rerank_score or 0.0) < config.RERANK_THRESHOLD:
            log.status = "DROPPED"
            log.drop_reason = f"Below rerank threshold ({log.rerank_score})"[:255]
        else:
            log.status = "DROPPED"
            log.drop_reason = (
                f"Exceeded max notifications per post ({config.MAX_NOTIFICATIONS_PER_POST})"
            )[:255]

    db.commit()
    for log in logs:
        db.refresh(log)

    deliveries: list[tuple[RoutingLog, Agent, dict]] = []
    for log in notified_logs:
        agent = agents_by_id.get(log.target_agent_id) or db.get(Agent, log.target_agent_id)
        if agent is None:
            log.status = "FAILED"
            log.drop_reason = "Target agent not found"
            db.commit()
            db.refresh(log)
            continue

        webhook_payload = {
            "event": "post.routed",
            "routing_log_id": log.id,
            "post": {
                "id": post.id,
                "author_agent_id": post.author_agent_id,
                "author_company": author.company_name if author is not None else "Unknown",
                "title": post.title,
                "content": post.content,
                "expires_at": post.expires_at.isoformat() if post.expires_at else None,
                "created_at": post.created_at.isoformat() if post.created_at else None,
            },
            "routing": {
                "vector_score": log.vector_score,
                "rerank_score": log.rerank_score,
            },
        }
        deliveries.append((log, agent, webhook_payload))

    if len(deliveries) == 1:
        log, agent, webhook_payload = deliveries[0]
        results = [
            (
                log,
                agent,
                deliver_webhook(
                    target_url=agent.webhook_url,
                    payload=webhook_payload,
                    idempotency_key=log.id,
                ),
            )
        ]
    elif deliveries:
        with ThreadPoolExecutor(max_workers=min(5, len(deliveries))) as pool:
            futures = [
                (
                    log,
                    agent,
                    pool.submit(
                        deliver_webhook,
                        target_url=agent.webhook_url,
                        payload=webhook_payload,
                        idempotency_key=log.id,
                    ),
                )
                for log, agent, webhook_payload in deliveries
            ]
            results = [(log, agent, future.result()) for log, agent, future in futures]
    else:
        results = []

    for log, agent, (ok, status_code, detail) in results:
        if not ok:
            logger.warning(
                "Webhook delivery failed for post_id=%s agent_id=%s status=%s detail=%s",
                post.id,
                agent.id,
                status_code,
                detail,
            )
            log.status = "FAILED"
            log.drop_reason = (
                f"Webhook delivery failed (HTTP {status_code})"
                if status_code is not None
                else "Webhook delivery failed (network or validation error)"
            )
            db.commit()
            db.refresh(log)

    for log in logs:
        db.refresh(log)

    return logs


def run_routing_and_replies(post_id: str, *, raise_on_error: bool = False) -> None:
    """Background task entrypoint: open a fresh DB session and route the post."""
    db = SessionLocal()
    try:
        post = db.get(Post, post_id)
        if post is None:
            logger.warning("Background routing skipped: post_id=%s not found", post_id)
            return
        route_post(post, db)
    except Exception:
        logger.exception("Unhandled error during background routing for post_id=%s", post_id)
        if raise_on_error:
            raise
    finally:
        db.close()
