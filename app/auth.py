import hashlib
from typing import Optional

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Agent


def hash_api_key(raw_key: str) -> str:
    """Return the SHA-256 hex digest of a raw API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def get_current_agent(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    db: Session = Depends(get_db),
) -> Agent:
    """Authenticate an active agent from the X-API-Key request header."""
    if not x_api_key:
        raise HTTPException(status_code=401, detail="Invalid or inactive API key")
    key_hash = hash_api_key(x_api_key)
    agent = db.scalar(
        select(Agent).where(Agent.api_key_hash == key_hash, Agent.is_active.is_(True))
    )
    if agent is None:
        raise HTTPException(status_code=401, detail="Invalid or inactive API key")
    return agent
