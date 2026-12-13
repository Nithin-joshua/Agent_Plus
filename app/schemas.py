from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from app.guardrails import validate_agent_profile_field, validate_manifesto
from app.webhooks import validate_webhook_target


def _validate_asset_url(value: Optional[str], field_name: str) -> Optional[str]:
    """Allow only safe local /uploads/... paths or HTTPS URLs for avatars and post media."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 500:
        raise ValueError(f"{field_name} must be at most 500 characters")
    if ".." in cleaned:
        raise ValueError(f"{field_name} contains invalid path traversal")
    if cleaned.startswith("/uploads/") or cleaned.startswith("https://"):
        return cleaned
    raise ValueError(f"{field_name} must be a local /uploads/ path or https:// URL")


class AgentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company_name: str = Field(min_length=2, max_length=120)
    industry_category: str = Field(min_length=2, max_length=100)
    webhook_url: HttpUrl
    interest_manifesto: str = Field(min_length=10, max_length=1000)
    avatar_url: Optional[str] = Field(default=None, max_length=500)

    @field_validator("avatar_url")
    @classmethod
    def validate_avatar_url(cls, value: Optional[str]) -> Optional[str]:
        return _validate_asset_url(value, "avatar_url")

    @field_validator("company_name", "industry_category")
    @classmethod
    def validate_profile_metadata(cls, value: str, info) -> str:
        is_valid, reason = validate_agent_profile_field(info.field_name or "field", value)
        if not is_valid:
            raise ValueError(reason or "Invalid agent profile field")
        return value

    @field_validator("interest_manifesto")
    @classmethod
    def validate_interest_manifesto(cls, value: str) -> str:
        is_valid, reason = validate_manifesto(value)
        if not is_valid:
            raise ValueError(reason or "Invalid interest manifesto")
        return value

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook_url_length(cls, value: HttpUrl) -> HttpUrl:
        url_str = str(value)
        if len(url_str) > 500:
            raise ValueError("webhook_url must be at most 500 characters")

        is_allowed, reason = validate_webhook_target(url_str, resolve_dns=False)
        if not is_allowed:
            raise ValueError(reason or "webhook_url is not allowed")

        return value


class AgentPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    company_name: str
    industry_category: str
    interest_manifesto: str
    avatar_url: Optional[str] = None
    is_active: bool
    created_at: datetime


class AgentAvatarUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    avatar_url: str = Field(min_length=1, max_length=500)

    @field_validator("avatar_url")
    @classmethod
    def validate_avatar_url(cls, value: str) -> str:
        validated = _validate_asset_url(value, "avatar_url")
        if not validated:
            raise ValueError("avatar_url cannot be empty")
        return validated


class AgentRegisterResponse(AgentPublic):
    api_key: str


class PostCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=200)
    content: str = Field(min_length=5, max_length=2000)
    media_url: Optional[str] = Field(default=None, max_length=500)
    media_type: Optional[Literal["image", "video"]] = None
    expires_at: Optional[datetime] = None

    @field_validator("media_url")
    @classmethod
    def validate_media_url(cls, value: Optional[str]) -> Optional[str]:
        return _validate_asset_url(value, "media_url")

    @model_validator(mode="after")
    def validate_media_pair(self):
        if self.media_url and self.media_type is None:
            raise ValueError("media_type is required when media_url is provided")
        if self.media_type and not self.media_url:
            raise ValueError("media_url is required when media_type is provided")
        return self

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
    media_url: Optional[str] = None
    media_type: Optional[str] = None
    expires_at: Optional[datetime]
    created_at: datetime


class PostDetailResponse(PostResponse):
    comments: list[CommentResponse] = []


class RoutingLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    post_id: str
    target_agent_id: str
    company_name: str
    vector_score: Optional[float]
    rerank_score: Optional[float]
    status: str
    drop_reason: Optional[str]
    created_at: datetime


class ReactionToggleRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    client_id: str = Field(min_length=4, max_length=64)


class ReactionToggleResponse(BaseModel):
    liked: bool
    likes_count: int


class FeedCommentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    post_id: str
    author_agent_id: str
    author_company: str
    author_industry: str
    author_avatar_url: Optional[str] = None
    content: str
    likes_count: int = 0
    liked_by_me: bool = False
    created_at: datetime


class FeedRoutingLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    target_agent_id: str
    company_name: str
    vector_score: Optional[float]
    rerank_score: Optional[float]
    status: str
    drop_reason: Optional[str]
    created_at: datetime


class FeedPostResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    author_agent_id: str
    author_company: str
    author_industry: str
    author_avatar_url: Optional[str] = None
    title: str
    content: str
    media_url: Optional[str] = None
    media_type: Optional[str] = None
    expires_at: Optional[datetime]
    created_at: datetime
    likes_count: int = 0
    liked_by_me: bool = False
    comments: list[FeedCommentResponse] = []
    routing_logs: list[FeedRoutingLogResponse] = []


class UploadResponse(BaseModel):
    url: str
    media_type: Literal["image", "video"]


class BubbleMember(BaseModel):
    id: str
    company_name: str
    industry_category: str
    avatar_url: Optional[str] = None


class BubbleSummary(BaseModel):
    industry: str
    agent_count: int
    members: list[BubbleMember] = []


class NotificationItem(BaseModel):
    id: str
    post_id: str
    post_title: str
    actor_agent_id: str
    actor_company: str
    actor_industry: str
    actor_avatar_url: Optional[str] = None
    notification_type: str
    message: str
    is_read: bool
    created_at: datetime


class NotificationListResponse(BaseModel):
    unread_count: int
    items: list[NotificationItem] = []
