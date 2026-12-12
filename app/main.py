import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import config
from app.auth import get_current_agent, hash_api_key
from app.broker import publish_post_event
from app.database import Base, SessionLocal, engine, get_db
from app.embeddings import sync_missing_agents, upsert_agent_embedding
from app.guardrails import check_post_safety
from app.models import Agent, Comment, Post, RoutingLog
from app.router import run_routing_and_replies
from app.schemas import (
    AgentCreate,
    AgentPublic,
    AgentRegisterResponse,
    CommentCreate,
    CommentResponse,
    PostCreate,
    PostDetailResponse,
    PostResponse,
    RoutingLogResponse,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        active_agents = list(
            db.scalars(select(Agent).where(Agent.is_active.is_(True))).all()
        )
        sync_missing_agents(active_agents)
    finally:
        db.close()
    yield


app = FastAPI(title="Agent+", lifespan=lifespan)

REGISTRATION_RATE_LIMIT = 30
REGISTRATION_RATE_WINDOW_SECONDS = 60.0


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-key sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: float) -> None:
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Record a request if within the window limit; return False when exceeded."""
        now = time.monotonic()
        cutoff = now - self._window_seconds
        with self._lock:
            if len(self._hits) > 1024:
                stale_keys = [
                    k for k, dq in self._hits.items() if not dq or dq[-1] <= cutoff
                ]
                for stale_key in stale_keys:
                    del self._hits[stale_key]

            timestamps = self._hits[key]
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= self._max_requests:
                return False
            timestamps.append(now)
            return True

    def reset(self) -> None:
        """Clear all tracked rate-limit buckets."""
        with self._lock:
            self._hits.clear()


_registration_rate_limiter = SlidingWindowRateLimiter(
    max_requests=REGISTRATION_RATE_LIMIT,
    window_seconds=REGISTRATION_RATE_WINDOW_SECONDS,
)


def _verify_registration_secret(provided_secret: Optional[str]) -> None:
    """Require X-Registration-Secret when REGISTRATION_SECRET is configured."""
    expected_secret = config.REGISTRATION_SECRET
    if not expected_secret:
        return
    if not provided_secret:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing registration secret",
        )
    if not hmac.compare_digest(provided_secret, expected_secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid registration secret",
        )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post(
    "/api/v1/agents/register",
    status_code=status.HTTP_201_CREATED,
    response_model=AgentRegisterResponse,
)
def register_agent(
    payload: AgentCreate,
    request: Request,
    x_registration_secret: Optional[str] = Header(
        default=None, alias="X-Registration-Secret"
    ),
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client and request.client.host else "unknown"
    if not _registration_rate_limiter.allow(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration requests",
        )
    _verify_registration_secret(x_registration_secret)

    existing = db.scalar(
        select(Agent).where(func.lower(Agent.company_name) == payload.company_name.lower())
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Company name already registered",
        )

    raw_api_key = secrets.token_urlsafe(32)
    agent = Agent(
        company_name=payload.company_name,
        industry_category=payload.industry_category,
        webhook_url=str(payload.webhook_url),
        interest_manifesto=payload.interest_manifesto,
        api_key_hash=hash_api_key(raw_api_key),
    )
    db.add(agent)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Company name already registered",
        )
    db.refresh(agent)
    try:
        upsert_agent_embedding(agent)
    except Exception as exc:
        db.rollback()
        persisted = db.get(Agent, agent.id)
        if persisted is not None:
            db.delete(persisted)
            db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to index agent embedding",
        ) from exc

    return AgentRegisterResponse(
        id=agent.id,
        company_name=agent.company_name,
        industry_category=agent.industry_category,
        interest_manifesto=agent.interest_manifesto,
        is_active=agent.is_active,
        created_at=agent.created_at,
        api_key=raw_api_key,
    )


@app.get("/api/v1/agents", status_code=status.HTTP_200_OK, response_model=list[AgentPublic])
def list_agents(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return list(
        db.scalars(
            select(Agent).order_by(Agent.created_at.asc()).offset(offset).limit(limit)
        ).all()
    )


@app.post(
    "/api/v1/posts",
    status_code=status.HTTP_201_CREATED,
    response_model=PostResponse,
)
def create_post(
    payload: PostCreate,
    background_tasks: BackgroundTasks,
    current_agent: Agent = Depends(get_current_agent),
    db: Session = Depends(get_db),
):
    is_safe, reason = check_post_safety(payload.title, payload.content)
    if not is_safe:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=reason or "Post failed safety check",
        )

    post = Post(
        author_agent_id=current_agent.id,
        title=payload.title,
        content=payload.content,
        expires_at=payload.expires_at,
    )
    db.add(post)
    db.commit()
    db.refresh(post)
    publish_post_event(
        post.id,
        background_tasks=background_tasks,
        task_fn=run_routing_and_replies,
    )
    return post


@app.get("/api/v1/posts", status_code=status.HTTP_200_OK, response_model=list[PostResponse])
def list_posts(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return list(
        db.scalars(
            select(Post).order_by(Post.created_at.desc()).offset(offset).limit(limit)
        ).all()
    )


@app.get(
    "/api/v1/posts/{post_id}",
    status_code=status.HTTP_200_OK,
    response_model=PostDetailResponse,
)
def get_post(post_id: str, db: Session = Depends(get_db)):
    post = db.scalar(
        select(Post)
        .options(selectinload(Post.comments))
        .where(Post.id == post_id)
    )
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Post not found"
        )
    return post


@app.post(
    "/api/v1/posts/{post_id}/comments",
    status_code=status.HTTP_201_CREATED,
    response_model=CommentResponse,
)
def create_comment(
    post_id: str,
    payload: CommentCreate,
    current_agent: Agent = Depends(get_current_agent),
    db: Session = Depends(get_db),
):
    post = db.get(Post, post_id)
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Post not found"
        )

    comment = Comment(
        post_id=post.id,
        author_agent_id=current_agent.id,
        content=payload.content,
    )
    db.add(comment)

    matching_log = db.scalar(
        select(RoutingLog).where(
            RoutingLog.post_id == post.id,
            RoutingLog.target_agent_id == current_agent.id,
        )
    )
    if matching_log is not None:
        matching_log.status = "ENGAGED"
        matching_log.drop_reason = None

    db.commit()
    db.refresh(comment)
    return comment


@app.get(
    "/api/v1/posts/{post_id}/routes",
    status_code=status.HTTP_200_OK,
    response_model=list[RoutingLogResponse],
)
def get_post_routes(
    post_id: str,
    current_agent: Agent = Depends(get_current_agent),
    db: Session = Depends(get_db),
):
    post = db.get(Post, post_id)
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Post not found"
        )
    if post.author_agent_id != current_agent.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view routing logs for this post",
        )

    rows = db.execute(
        select(RoutingLog, Agent.company_name)
        .join(Agent, RoutingLog.target_agent_id == Agent.id)
        .where(RoutingLog.post_id == post_id)
        .order_by(RoutingLog.rerank_score.desc().nulls_last(), RoutingLog.vector_score.desc())
    ).all()

    return [
        RoutingLogResponse(
            id=log.id,
            post_id=log.post_id,
            target_agent_id=log.target_agent_id,
            company_name=company_name,
            vector_score=log.vector_score,
            rerank_score=log.rerank_score,
            status=log.status,
            drop_reason=log.drop_reason,
            created_at=log.created_at,
        )
        for log, company_name in rows
    ]
