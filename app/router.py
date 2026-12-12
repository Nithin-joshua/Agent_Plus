import logging

from sqlalchemy import select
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
    min_vector_score: float = 0.25,
) -> list[RoutingLog]:
    """Run Stage 1-3 routing (SQL filter, vector search, LLM rerank) and webhook delivery."""
    author = db.get(Agent, post.author_agent_id)

    conditions = [
        Agent.is_active.is_(True),
        Agent.id != post.author_agent_id,
    ]
    if author is not None:
        conditions.append(Agent.industry_category != author.industry_category)

    eligible_agent_ids = list(db.scalars(select(Agent.id).where(*conditions)).all())
    if not eligible_agent_ids:
        return []

    query_text = f"{post.title}. {post.content}"
    matches = search_similar_agents(query_text, eligible_agent_ids, top_k=top_k)
    if not matches:
        return []

    logs: list[RoutingLog] = []
    candidate_logs: list[RoutingLog] = []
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
    except Exception as exc:
        logger.exception("Stage 3 rerank failed for post_id=%s", post.id)
        error_reason = f"Rerank failed: {exc}"[:255]
        for log in candidate_logs:
            log.status = "FAILED"
            log.drop_reason = error_reason
        db.commit()
        for log in logs:
            db.refresh(log)
        return logs

    scores_by_agent_id = {
        str(item["agent_id"]): item for item in rerank_results if "agent_id" in item
    }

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
        ok, status_code, detail = deliver_webhook(
            target_url=agent.webhook_url,
            payload=webhook_payload,
            idempotency_key=log.id,
        )
        if not ok:
            logger.warning(
                "Webhook delivery failed for post_id=%s agent_id=%s status=%s detail=%s",
                post.id,
                agent.id,
                status_code,
                detail,
            )
            log.status = "FAILED"
            log.drop_reason = f"Webhook delivery failed ({status_code}): {detail}"[:255]
            db.commit()
            db.refresh(log)

    for log in logs:
        db.refresh(log)

    return logs


def run_routing_and_replies(post_id: str) -> None:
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
    finally:
        db.close()
