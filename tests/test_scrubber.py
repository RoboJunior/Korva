"""Tests for deterministic secret and credential scrubbing."""

from korva.core.scrubber import scrub_text


def test_scrubs_known_secret_formats() -> None:
    raw = (
        "Uses key AKIAIOSFODNN7EXAMPLE, stripe sk_test_1234567890abcdefgh, "
        "db postgres://admin:supersecret@db.internal:5432/app, "
        "and header Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9abc."
    )
    cleaned, labels = scrub_text(raw)
    assert "AKIAIOSFODNN7EXAMPLE" not in cleaned
    assert "sk_test_1234567890abcdefgh" not in cleaned
    assert "supersecret" not in cleaned
    assert "eyJhbGciOi" not in cleaned
    assert set(labels) >= {
        "AWS_ACCESS_KEY",
        "STRIPE_KEY",
        "DB_URL_CREDS",
        "BEARER_TOKEN",
    }


def test_preserves_normal_engineering_text() -> None:
    text = "WebhookService validates HMAC signatures and retries transient 5xx errors."
    cleaned, labels = scrub_text(text)
    assert cleaned == text
    assert labels == []
