from __future__ import annotations

from ingestion.email_feedback_classifier import classify_feedback_email


def test_rejects_vendor_verification_email_without_llm():
    res = classify_feedback_email(
        subject="Action required: Verify your app domain for Azure",
        sender="Microsoft Azure <no-reply@azure.com>",
        snippet="Please verify domain ownership and complete your application verification.",
        body=(
            "To continue the app review process, verify your domain ownership in Azure. "
            "This is an automated message. View our privacy policy."
        ),
    )
    assert res["is_feedback"] is False
    assert res["category"] == "none"
    assert res["mode"] in {"heuristic_negative", "fallback"}
    assert "verification" in str(res.get("reason", "")).lower() or "vendor" in str(res.get("reason", "")).lower()


def test_accepts_obvious_product_bug_feedback_without_llm():
    res = classify_feedback_email(
        subject="Bug: dashboard export fails for larger files",
        sender="customer@example.com",
        snippet="The export keeps failing and says timeout after 30s.",
        body=(
            "Hi team, the dashboard export doesn't work for large reports. "
            "It times out after 30s and we can't download data for our weekly review. "
            "Please fix this or increase the timeout."
        ),
    )
    assert res["is_feedback"] is True
    assert res["category"] in {"bug", "other"}
    assert str(res.get("feedback_text") or "").strip() != ""

