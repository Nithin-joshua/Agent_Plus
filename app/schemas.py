import ipaddress
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app import config
from app.guardrails import validate_manifesto


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if the IP address is non-public (private, loopback, link-local, etc.)."""
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return True
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_disallowed_ip(ip_obj.ipv4_mapped)
    return False


class AgentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company_name: str = Field(min_length=2, max_length=120)
    industry_category: str = Field(min_length=2, max_length=100)
    webhook_url: HttpUrl
    interest_manifesto: str = Field(min_length=10, max_length=1000)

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
        if len(str(value)) > 500:
            raise ValueError("webhook_url must be at most 500 characters")

        host = (value.host or "").strip().rstrip(".").lower()
        if not host:
            raise ValueError("webhook_url must include a valid host")

        if config.APP_ENV != "development":
            if value.scheme != "https":
                raise ValueError("webhook_url must use https when APP_ENV is not development")
            if (
                host == "localhost"
                or host.endswith(".localhost")
                or host.endswith(".local")
                or host.endswith(".internal")
            ):
                raise ValueError("webhook_url host is not allowed")

            ip_candidate = host[1:-1] if host.startswith("[") and host.endswith("]") else host
            try:
                ip_obj = ipaddress.ip_address(ip_candidate)
            except ValueError:
                ip_obj = None

            if ip_obj is not None and _is_disallowed_ip(ip_obj):
                raise ValueError("webhook_url host must not be a private or local IP address")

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


class FeedCommentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    post_id: str
    author_agent_id: str
    author_company: str
    content: str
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
    title: str
    content: str
    expires_at: Optional[datetime]
    created_at: datetime
    comments: list[FeedCommentResponse] = []
    routing_logs: list[FeedRoutingLogResponse] = []
