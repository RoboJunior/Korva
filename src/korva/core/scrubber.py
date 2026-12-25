"""Deterministic secret and credential redaction for graph and memory writes."""

from __future__ import annotations

import re

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("STRIPE_KEY", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    (
        "PRIVATE_KEY",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]+ PRIVATE KEY-----[\s\S]+?"
            r"-----END [A-Z0-9 ]+ PRIVATE KEY-----"
        ),
    ),
    (
        "DB_URL_CREDS",
        re.compile(
            r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)"
            r"://[^:\s/@]+:[^@\s/]+@"
        ),
    ),
    ("BEARER_TOKEN", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{16,}=*")),
    (
        "SECRET_ASSIGNMENT",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|"
            r"client[_-]?secret|password)\s*[:=]\s*['\"]?[A-Za-z0-9\-._~+/]{12,}['\"]?"
        ),
    ),
)


def scrub_text(text: str) -> tuple[str, list[str]]:
    """Redact credentials from text and return `(cleaned_text, detected_labels)`."""
    detected: list[str] = []
    cleaned = text
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(cleaned):
            detected.append(label)
            cleaned = pattern.sub(f"[REDACTED:{label}]", cleaned)
    return cleaned, detected
