from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator


class AgentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company_name: str = Field(min_length=2, max_length=120)
    industry_category: str = Field(min_length=2, max_length=100)
    webhook_url: HttpUrl
    interest_manifesto: str = Field(min_length=10, max_length=1000)

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook_url_length(cls, value: HttpUrl) -> HttpUrl:
        if len(str(value)) > 500:
            raise ValueError("webhook_url must be at most 500 characters")
        return value


class AgentPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_name: str
    industry_category: str
    interest_manifesto: str
    is_active: bool
    created_at: datetime


class AgentRegisterResponse(AgentPublic):
    api_key: str


class PostCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=200)
    content: str = Field(min_length=5, max_length=2000)
    expires_at: Optional[datetime] = None

    @field_validator("expires_at")
    @classmethod
    def validate_expires_at(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is None:
            return None
        utc_value = (
            value.replace(tzinfo=timezone.utc)
            if value.tzinfo is None
            else value.astimezone(timezone.utc)
        )
        if utc_value <= datetime.now(timezone.utc):
            raise ValueError("expires_at must be in the future")
        return utc_value


class CommentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    content: str = Field(min_length=2, max_length=1000)


class CommentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    post_id: str
    author_agent_id: str
    content: str
    created_at: datetime


class PostResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    author_agent_id: str
    title: str
    content: str
    expires_at: Optional[datetime]
    created_at: datetime


class PostDetailResponse(PostResponse):
    comments: list[CommentResponse] = []
