import logging
import os
import socket
import threading
from collections.abc import Callable
from typing import Any, Optional

import redis

from app import config
from app.broker import get_redis_client
from app.router import run_routing_and_replies

logger = logging.getLogger("agentplus.worker")
logging.basicConfig(level=logging.INFO)

CONSUMER_GROUP = os.getenv("REDIS_CONSUMER_GROUP", "agentplus-routing-workers")
CONSUMER_NAME = os.getenv(
    "REDIS_CONSUMER_NAME",
    f"worker-{socket.gethostname()}-{os.getpid()}",
)
BLOCK_MS = int(os.getenv("REDIS_BLOCK_MS", "5000"))
CLAIM_IDLE_MS = int(os.getenv("REDIS_CLAIM_IDLE_MS", "60000"))


def _process_post_event(post_id: str) -> None:
    """Process a streamed post event, propagating unexpected errors so XACK is skipped."""
    run_routing_and_replies(post_id, raise_on_error=True)


def ensure_consumer_group(
    client: Any,
    stream_name: Optional[str] = None,
    group_name: str = CONSUMER_GROUP,
) -> None:
    """Create the Redis Stream consumer group if it does not already exist."""
    target_stream = stream_name or config.STREAM_NAME
    try:
        client.xgroup_create(
            name=target_stream,
            groupname=group_name,
            id="0",
            mkstream=True,
        )
        logger.info("Created consumer group %s on stream %s", group_name, target_stream)
    except redis.exceptions.ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def _extract_post_id(fields: dict[Any, Any]) -> str:
    """Decode post_id from a Redis Stream entry dictionary."""
    raw = fields.get("post_id")
    if raw is None:
        raw = fields.get(b"post_id")
    if isinstance(raw, bytes):
        return raw.decode("utf-8")
    return str(raw) if raw is not None else ""


def _ack_or_process_messages(
    client: Any,
    target_stream: str,
    group_name: str,
    messages: list[tuple[Any, dict[Any, Any]]],
    processor: Callable[[str], None],
) -> int:
    acked = 0
    for message_id, fields in messages:
        post_id = _extract_post_id(fields)
        if not post_id:
            logger.warning("Skipping malformed stream entry %s without post_id", message_id)
            client.xack(target_stream, group_name, message_id)
            acked += 1
            continue

        try:
            processor(post_id)
        except Exception:
            logger.exception(
                "Failed processing post_id=%s from stream entry %s; leaving unacked",
                post_id,
                message_id,
            )
            continue

        client.xack(target_stream, group_name, message_id)
        acked += 1
    return acked


def reclaim_stale_messages(
    client: Any,
    stream_name: Optional[str] = None,
    group_name: str = CONSUMER_GROUP,
    consumer_name: str = CONSUMER_NAME,
    min_idle_time_ms: int = CLAIM_IDLE_MS,
    count: int = 10,
    processor: Callable[[str], None] = _process_post_event,
) -> int:
    """Reclaim and process idle pending messages left by crashed workers."""
    target_stream = stream_name or config.STREAM_NAME
    try:
        result = client.xautoclaim(
            name=target_stream,
            groupname=group_name,
            consumername=consumer_name,
            min_idle_time=min_idle_time_ms,
            start_id="0-0",
            count=count,
        )
    except (AttributeError, redis.exceptions.ResponseError):
        return 0

    messages = result[1] if isinstance(result, (list, tuple)) and len(result) >= 2 else []
    if not messages:
        return 0
    return _ack_or_process_messages(client, target_stream, group_name, messages, processor)


def process_stream_batch(
    client: Any,
    stream_name: Optional[str] = None,
    group_name: str = CONSUMER_GROUP,
    consumer_name: str = CONSUMER_NAME,
    count: int = 10,
    block_ms: int = BLOCK_MS,
    processor: Callable[[str], None] = _process_post_event,
) -> int:
    """Read a batch of post.published messages with XREADGROUP, process, and XACK."""
    target_stream = stream_name or config.STREAM_NAME
    entries = client.xreadgroup(
        groupname=group_name,
        consumername=consumer_name,
        streams={target_stream: ">"},
        count=count,
        block=block_ms,
    )
    if not entries:
        return 0

    acked = 0
    for _stream, messages in entries:
        acked += _ack_or_process_messages(client, target_stream, group_name, messages, processor)
    return acked


def run_worker(stop_event: Optional[threading.Event] = None) -> None:
    """Run the blocking Redis Streams consumer loop."""
    if not (config.REDIS_URL or "").strip():
        raise RuntimeError("REDIS_URL must be configured to run worker.py")

    client = get_redis_client()
    try:
        ensure_consumer_group(client, config.STREAM_NAME, CONSUMER_GROUP)
        logger.info(
            "Worker %s listening on stream=%s group=%s",
            CONSUMER_NAME,
            config.STREAM_NAME,
            CONSUMER_GROUP,
        )
        while stop_event is None or not stop_event.is_set():
            reclaim_stale_messages(
                client=client,
                stream_name=config.STREAM_NAME,
                group_name=CONSUMER_GROUP,
                consumer_name=CONSUMER_NAME,
            )
            process_stream_batch(
                client=client,
                stream_name=config.STREAM_NAME,
                group_name=CONSUMER_GROUP,
                consumer_name=CONSUMER_NAME,
            )
    except KeyboardInterrupt:
        logger.info("Worker shutdown requested")
    finally:
        client.close()


if __name__ == "__main__":
    run_worker()
