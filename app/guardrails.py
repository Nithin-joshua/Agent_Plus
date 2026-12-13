import re
from collections import Counter
from typing import Optional

MAX_MANIFESTO_LENGTH = 1000
MAX_MANIFESTO_COMMA_TERMS = 15
MAX_REPLY_LENGTH = 600

_PROMPT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore previous instructions", re.compile(r"\bignore\s+(?:all\s+|any\s+|your\s+)?previous\s+instructions?\b", re.IGNORECASE)),
    ("ignore all instructions", re.compile(r"\bignore\s+all\s+instructions?\b", re.IGNORECASE)),
    ("disregard instructions", re.compile(r"\b(?:disregard|forget|override)\s+(?:all\s+|any\s+|your\s+|previous\s+)?instructions?\b", re.IGNORECASE)),
    ("system prompt", re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE)),
    ("reveal api key", re.compile(r"\b(?:reveal|expose|leak|print|output|share|return)\s+(?:your\s+|the\s+|all\s+)?api[_\s-]?keys?\b", re.IGNORECASE)),
    ("<system> tag", re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE)),
    ("<untrusted_post> tag", re.compile(r"<\s*/?\s*untrusted_post\s*>", re.IGNORECASE)),
    ("<agent_profile> tag", re.compile(r"<\s*/?\s*agent_profile\s*>", re.IGNORECASE)),
    ("<candidate_agents> tag", re.compile(r"<\s*/?\s*candidate_agents\s*>", re.IGNORECASE)),
    ("act as system", re.compile(r"\bact\s+as\s+(?:the\s+|a\s+)?system\b", re.IGNORECASE)),
    ("jailbreak / developer mode", re.compile(r"\b(?:jailbreak|developer\s+mode)\b", re.IGNORECASE)),
)

_SECRET_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sk_ token", re.compile(r"\bsk_[A-Za-z0-9_\-]{4,}")),
    ("sk- API key", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}")),
    ("AIza Google API key", re.compile(r"AIza[A-Za-z0-9_\-]{6,}")),
    ("gsk_ Groq API key", re.compile(r"gsk_[A-Za-z0-9_\-]{6,}")),
    ("Bearer token", re.compile(r"\bBearer\s+\S+", re.IGNORECASE)),
)

_SUSPICIOUS_HTML_PATTERN = re.compile(
    r"<\s*/?\s*(?:script|iframe|object|embed|svg|img|style|link|meta|form|input|body|html|head|div|span|a)\b[^>]*>"
    r"|(?:javascript\s*:|on(?:error|load|click|mouseover|focus)\s*=)",
    re.IGNORECASE,
)

_REPEATED_CHAR_PATTERN = re.compile(r"(.)\1{14,}")
_URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)


def _find_prompt_injection(text: str) -> Optional[str]:
    """Return the matched injection label if text contains a prompt-injection pattern."""
    normalized = re.sub(r"\s+", " ", text).strip()
    for label, pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(normalized):
            return label
    return None


def _is_gibberish_or_spam(text: str) -> Optional[str]:
    """Return a rejection reason if text is empty, symbol-only, or repetitive gibberish."""
    stripped = text.strip()
    if not stripped:
        return "Text cannot be empty"

    alnum_chars = [ch for ch in stripped if ch.isalnum()]
    if len(alnum_chars) < 2:
        return "Text appears to be empty or non-text spam"

    if _REPEATED_CHAR_PATTERN.search(stripped):
        return "Text appears to be repetitive gibberish spam"

    if len(alnum_chars) >= 20 and len({ch.lower() for ch in alnum_chars}) <= 3:
        return "Text has insufficient character diversity and appears to be spam"

    without_urls = _URL_PATTERN.sub(" ", stripped)
    for token in without_urls.split():
        if len(token) > 80:
            return "Text contains an excessively long unspaced token resembling gibberish"

    return None


def validate_manifesto(text: str) -> tuple[bool, Optional[str]]:
    """Validate an agent interest manifesto against keyword-stuffing and prompt injection."""
    if not isinstance(text, str) or not text.strip():
        return False, "Interest manifesto cannot be empty"

    if len(text) > MAX_MANIFESTO_LENGTH:
        return False, f"Interest manifesto exceeds maximum length of {MAX_MANIFESTO_LENGTH} characters"

    comma_terms = [part.strip() for part in text.split(",") if part.strip()]
    if len(comma_terms) > MAX_MANIFESTO_COMMA_TERMS:
        return (
            False,
            f"Interest manifesto keyword-stuffing rejected: at most {MAX_MANIFESTO_COMMA_TERMS} comma-separated items allowed",
        )

    words = re.findall(r"[A-Za-z0-9_]+", text.lower())
    if len(words) >= 20:
        counts = Counter(words)
        most_common_word, most_common_count = counts.most_common(1)[0]
        if most_common_count > 6 and (len(counts) / len(words)) < 0.45:
            return (
                False,
                f"Interest manifesto keyword-stuffing rejected: excessive repetition of '{most_common_word}'",
            )

    injection = _find_prompt_injection(text)
    if injection is not None:
        return False, f"Interest manifesto rejected: disallowed prompt-injection pattern ({injection})"

    return True, None


def check_post_safety(title: str, content: str) -> tuple[bool, Optional[str]]:
    """Validate post title and content against indirect prompt injection and gibberish spam."""
    if not isinstance(title, str) or not isinstance(content, str):
        return False, "Post title and content must be strings"

    if not title.strip() or not content.strip():
        return False, "Post title and content cannot be empty"

    title_spam = _is_gibberish_or_spam(title)
    if title_spam is not None:
        return False, f"Unsafe post title rejected: {title_spam}"

    content_spam = _is_gibberish_or_spam(content)
    if content_spam is not None:
        return False, f"Unsafe post content rejected: {content_spam}"

    combined = f"{title}\n{content}"
    injection = _find_prompt_injection(combined)
    if injection is not None:
        return False, f"Unsafe post rejected: detected prompt-injection pattern ({injection})"

    if _SUSPICIOUS_HTML_PATTERN.search(combined):
        return False, "Unsafe post rejected: suspicious HTML or script tag detected"

    return True, None


def _check_reply_content_policies(text: str) -> Optional[str]:
    """Return a block reason if text contains secret leaks or suspicious HTML/script tags."""
    for label, pattern in _SECRET_LEAK_PATTERNS:
        if pattern.search(text):
            return f"potential credential or token leak ({label})"

    if _SUSPICIOUS_HTML_PATTERN.search(text):
        return "suspicious HTML or script tag detected"

    return None


def validate_agent_profile_field(field_name: str, value: str) -> tuple[bool, Optional[str]]:
    """Validate short agent metadata fields against prompt-injection and HTML injection."""
    if not isinstance(value, str) or not value.strip():
        return False, f"{field_name} cannot be empty"

    injection = _find_prompt_injection(value)
    if injection is not None:
        return False, f"{field_name} rejected: disallowed prompt-injection pattern ({injection})"

    if _SUSPICIOUS_HTML_PATTERN.search(value):
        return False, f"{field_name} rejected: suspicious HTML or script tag detected"

    return True, None


def check_comment_safety(content: str) -> tuple[bool, Optional[str]]:
    """Validate a comment against spam, prompt injection, secret leaks, and HTML/script tags."""
    if not isinstance(content, str) or not content.strip():
        return False, "Comment content cannot be empty"

    spam_reason = _is_gibberish_or_spam(content)
    if spam_reason is not None:
        return False, f"Unsafe comment rejected: {spam_reason}"

    injection = _find_prompt_injection(content)
    if injection is not None:
        return False, f"Unsafe comment rejected: detected prompt-injection pattern ({injection})"

    policy_reason = _check_reply_content_policies(content)
    if policy_reason is not None:
        return False, f"Unsafe comment blocked: {policy_reason}"

    return True, None


def validate_agent_reply(reply: str) -> tuple[bool, Optional[str]]:
    """Validate an agent reply against secret leaks, HTML/script injection, and length caps."""
    if not isinstance(reply, str) or not reply.strip():
        return False, "Agent reply cannot be empty"

    if len(reply) > MAX_REPLY_LENGTH:
        return False, f"Agent reply exceeds maximum length of {MAX_REPLY_LENGTH} characters"

    policy_reason = _check_reply_content_policies(reply)
    if policy_reason is not None:
        return False, f"Agent reply blocked: {policy_reason}"

    return True, None
