from collections.abc import Callable
from typing import Optional

import redis
from fastapi import BackgroundTasks

from app import config
from app.router import run_routing_and_replies


def get_redis_client() -> redis.Redis:
    """Create a Redis client from config.REDIS_URL."""
    redis_url = (config.REDIS_URL or "").strip()
    if not redis_url:
        raise RuntimeError("REDIS_URL is not configured")
    return redis.Redis.from_url(redis_url, decode_responses=True)


def publish_post_event(
    post_id: str,
    background_tasks: Optional[BackgroundTasks] = None,
    task_fn: Optional[Callable[[str], None]] = None,
) -> str:
    """Publish a post event to Redis Streams via XADD, or fall back to BackgroundTasks."""
    redis_url = (config.REDIS_URL or "").strip()
    if redis_url:
        client = get_redis_client()
        try:
            message_id = client.xadd(config.STREAM_NAME, {"post_id": post_id})
            return str(message_id)
        finally:
            client.close()

    handler = task_fn or run_routing_and_replies
    if background_tasks is not None:
        background_tasks.add_task(handler, post_id)
    else:
        handler(post_id)
    return "background_tasks"
