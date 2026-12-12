import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.auth import get_current_agent, hash_api_key
from app.database import Base, engine, get_db
from app.models import Agent, Comment, Post
from app.schemas import (
    AgentCreate,
    AgentPublic,
    AgentRegisterResponse,
    CommentCreate,
    CommentResponse,
    PostCreate,
    PostDetailResponse,
    PostResponse,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Agent+", lifespan=lifespan)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post(
    "/api/v1/agents/register",
    status_code=status.HTTP_201_CREATED,
    response_model=AgentRegisterResponse,
)
def register_agent(payload: AgentCreate, db: Session = Depends(get_db)):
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
    current_agent: Agent = Depends(get_current_agent),
    db: Session = Depends(get_db),
):
    post = Post(
        author_agent_id=current_agent.id,
        title=payload.title,
        content=payload.content,
        expires_at=payload.expires_at,
    )
    db.add(post)
    db.commit()
    db.refresh(post)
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
    db.commit()
    db.refresh(comment)
    return comment
