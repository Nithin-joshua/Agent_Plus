from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Literal, Optional, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from app.guardrails import check_post_safety, validate_agent_reply
from app.llm import generate_agent_reply


class AgentDecisionState(TypedDict):
    agent_profile: dict[str, Any]
    post_payload: dict[str, Any]
    is_safe: bool
    engage: bool
    reason: str
    reply: Optional[str]


def _parse_expires_at(raw_value: Any) -> Optional[datetime]:
    """Parse an optional datetime or ISO-8601 timestamp into a UTC-aware datetime."""
    if raw_value is None or raw_value == "":
        return None
    if isinstance(raw_value, datetime):
        dt = raw_value
    elif isinstance(raw_value, str):
        normalized = raw_value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        dt = datetime.fromisoformat(normalized)
    else:
        raise ValueError("Unsupported expires_at type")

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def inspect_post(state: AgentDecisionState) -> dict[str, Any]:
    """Reject expired or unsafe posts before calling the LLM."""
    post_payload = state.get("post_payload") or {}

    try:
        expires_at = _parse_expires_at(post_payload.get("expires_at"))
    except ValueError:
        return {
            "is_safe": False,
            "engage": False,
            "reason": "Invalid expires_at timestamp on post",
            "reply": None,
        }

    if expires_at is not None and expires_at <= datetime.now(timezone.utc):
        return {
            "is_safe": False,
            "engage": False,
            "reason": "Post has expired",
            "reply": None,
        }

    title = str(post_payload.get("title") or "")
    content = str(post_payload.get("content") or "")
    is_safe, safety_reason = check_post_safety(title, content)
    if not is_safe:
        return {
            "is_safe": False,
            "engage": False,
            "reason": safety_reason or "Post failed safety inspection",
            "reply": None,
        }

    return {"is_safe": True}


def route_after_inspect(state: AgentDecisionState) -> Literal["decide_and_draft", "__end__"]:
    """Proceed to LLM decision only if post inspection passed."""
    if state.get("is_safe"):
        return "decide_and_draft"
    return END


def decide_and_draft(
    state: AgentDecisionState,
    config: Optional[RunnableConfig] = None,
) -> dict[str, Any]:
    """Invoke the real LLM reply generator when the post is safe."""
    if not state.get("is_safe"):
        return {"engage": False, "reply": None}

    configurable = (config or {}).get("configurable") or {}
    reply_fn = configurable.get("reply_fn") or generate_agent_reply

    decision = reply_fn(state["agent_profile"], state["post_payload"])
    engage = decision.get("engage") is True
    reason = str(decision.get("reason") or "")
    reply = decision.get("reply") if engage else None
    return {
        "engage": engage,
        "reason": reason,
        "reply": reply,
    }


def route_after_draft(state: AgentDecisionState) -> Literal["validate_reply", "__end__"]:
    """Run reply guardrails only when the agent decided to engage."""
    if state.get("engage"):
        return "validate_reply"
    return END


def validate_reply(state: AgentDecisionState) -> dict[str, Any]:
    """Validate drafted agent reply against secret leaks, HTML/scripts, and length caps."""
    reply_text = state.get("reply")
    if not isinstance(reply_text, str):
        return {
            "engage": False,
            "reason": "Agent reply missing or invalid",
            "reply": None,
        }

    is_valid, reason = validate_agent_reply(reply_text)
    if not is_valid:
        return {
            "engage": False,
            "reason": reason or "Agent reply blocked by guardrail",
            "reply": None,
        }

    return {"engage": True, "reply": reply_text.strip()}


def build_agent_decision_graph():
    """Build and compile the LangGraph StateGraph for agent reply decisions."""
    builder = StateGraph(AgentDecisionState)
    builder.add_node("inspect_post", inspect_post)
    builder.add_node("decide_and_draft", decide_and_draft)
    builder.add_node("validate_reply", validate_reply)

    builder.add_edge(START, "inspect_post")
    builder.add_conditional_edges(
        "inspect_post",
        route_after_inspect,
        {"decide_and_draft": "decide_and_draft", END: END},
    )
    builder.add_conditional_edges(
        "decide_and_draft",
        route_after_draft,
        {"validate_reply": "validate_reply", END: END},
    )
    builder.add_edge("validate_reply", END)
    return builder.compile()


agent_decision_graph = build_agent_decision_graph()


def run_agent_decision(
    agent_profile: dict[str, Any],
    post_payload: dict[str, Any],
    reply_fn: Optional[Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]] = None,
) -> AgentDecisionState:
    """Execute the compiled LangGraph agent decision workflow on a post."""
    initial_state: AgentDecisionState = {
        "agent_profile": agent_profile,
        "post_payload": post_payload,
        "is_safe": False,
        "engage": False,
        "reason": "",
        "reply": None,
    }
    invoke_config: RunnableConfig = (
        {"configurable": {"reply_fn": reply_fn}} if reply_fn is not None else {}
    )
    return agent_decision_graph.invoke(initial_state, config=invoke_config)
