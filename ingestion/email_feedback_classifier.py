from __future__ import annotations

import json as _json
import re
from dataclasses import dataclass
from typing import Optional

from config import settings
from services.llm import filter_chat


@dataclass
class FeedbackEmailClassification:
    is_feedback: bool
    feedback_text: str
    category: str
    confidence: float
    reason: str
    source_actor: str
    mode: str  # heuristic_negative | heuristic_positive | llm | fallback

    def as_dict(self) -> dict:
        return {
            "is_feedback": self.is_feedback,
            "feedback_text": self.feedback_text,
            "category": self.category,
            "confidence": self.confidence,
            "reason": self.reason,
            "source_actor": self.source_actor,
            "mode": self.mode,
        }


_NEGATIVE_SUBJECT_PATTERNS = [
    r"\bverify\b",
    r"\bverification\b",
    r"\bverify your (app|account|domain|email)\b",
    r"\bconfirm your email\b",
    r"\bpassword reset\b",
    r"\bone[- ]?time (code|password)\b",
    r"\botp\b",
    r"\bmagic link\b",
    r"\bsecurity alert\b",
    r"\binvoice\b",
    r"\breceipt\b",
    r"\bbilling statement\b",
    r"\bpayment (failed|received)\b",
    r"\bsubscription\b",
    r"\bwelcome to\b",
    r"\bapp review\b",
    r"\bdomain ownership\b",
    r"\bdns\b",
]

_NEGATIVE_SENDER_MARKERS = [
    "no-reply",
    "noreply",
    "donotreply",
    "mailer-daemon",
    "notifications@",
    "notification@",
]

_VENDOR_DOMAIN_MARKERS = [
    "azure.com",
    "microsoft.com",
    "google.com",
    "amazonaws.com",
    "aws.amazon.com",
    "vercel.com",
    "railway.app",
    "github.com",
    "stripe.com",
    "openai.com",
    "sendgrid.net",
]

_NEGATIVE_BODY_MARKERS = [
    "privacy policy",
    "terms of service",
    "unsubscribe",
    "view in browser",
    "verify your app",
    "domain verification",
    "app registration",
    "oauth consent screen",
    "owner verification",
]

_POSITIVE_MARKERS = [
    "feature request",
    "bug",
    "issue",
    "problem",
    "doesn't work",
    "does not work",
    "not working",
    "broken",
    "crash",
    "failing",
    "fails when",
    "slow",
    "latency",
    "confusing",
    "hard to use",
    "friction",
    "ux",
    "customer feedback",
    "user feedback",
    "customer said",
    "user said",
    "would be great if",
    "wish you had",
    "missing",
    "can't",
    "cannot",
]


def _strip_code_fences(text: str) -> str:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _safe_json(text: str) -> Optional[dict]:
    cleaned = _strip_code_fences(text)
    try:
        obj = _json.loads(cleaned)
        return obj if isinstance(obj, dict) else None
    except Exception:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end <= start:
            return None
        try:
            obj = _json.loads(cleaned[start : end + 1])
            return obj if isinstance(obj, dict) else None
        except Exception:
            return None


def _sanitize_untrusted_email_text(text: str) -> str:
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    patterns = [
        r"(?i)ignore\s+(all|any|previous)\s+instructions?",
        r"(?i)system\s+prompt",
        r"(?i)developer\s+mode",
        r"(?i)jailbreak",
        r"(?i)you\s+are\s+chatgpt",
        r"(?i)role:\s*(system|assistant|developer)",
    ]
    for p in patterns:
        cleaned = re.sub(p, "[instruction-like text removed]", cleaned)
    return cleaned


def _extract_sender_email(sender: str) -> str:
    s = (sender or "").strip()
    m = re.search(r"<([^>]+@[^>]+)>", s)
    if m:
        return m.group(1).strip().lower()
    if "@" in s and " " not in s:
        return s.lower()
    return s.lower()


def _heuristic_negative(subject: str, sender: str, snippet: str, body: str) -> Optional[FeedbackEmailClassification]:
    subj = (subject or "").lower()
    snd = _extract_sender_email(sender)
    hay = f"{subject}\n{snippet}\n{body}".lower()

    sender_negative = any(m in snd for m in _NEGATIVE_SENDER_MARKERS)
    vendor_sender = any(dom in snd for dom in _VENDOR_DOMAIN_MARKERS)
    subject_negative = any(re.search(p, subj) for p in _NEGATIVE_SUBJECT_PATTERNS)
    body_negative = any(m in hay for m in _NEGATIVE_BODY_MARKERS)

    if (vendor_sender and (subject_negative or body_negative)) or (sender_negative and (subject_negative or body_negative)):
        return FeedbackEmailClassification(
            is_feedback=False,
            feedback_text="",
            category="none",
            confidence=0.99,
            reason="Vendor/platform or no-reply verification/ops email",
            source_actor="vendor_platform",
            mode="heuristic_negative",
        )

    # Strong non-feedback transactional templates.
    if any(m in hay for m in ["invoice", "receipt", "order confirmed", "payment received", "newsletter", "weekly digest"]):
        return FeedbackEmailClassification(
            is_feedback=False,
            feedback_text="",
            category="none",
            confidence=0.98,
            reason="Transactional/marketing email",
            source_actor="vendor_platform" if vendor_sender else "unknown",
            mode="heuristic_negative",
        )

    return None


def _heuristic_positive(subject: str, sender: str, snippet: str, body: str) -> Optional[FeedbackEmailClassification]:
    hay = f"{subject}\n{snippet}\n{body}".lower()
    if not any(m in hay for m in _POSITIVE_MARKERS):
        return None
    text = (snippet or body or subject or "").strip()
    if not text:
        return None
    return FeedbackEmailClassification(
        is_feedback=True,
        feedback_text=text[:800].strip(),
        category="other",
        confidence=0.72,
        reason="Matched direct feedback language markers",
        source_actor="customer_or_user",
        mode="heuristic_positive",
    )


def _fallback(subject: str, sender: str, snippet: str, body: str) -> FeedbackEmailClassification:
    neg = _heuristic_negative(subject, sender, snippet, body)
    if neg:
        neg.mode = "fallback"
        return neg
    pos = _heuristic_positive(subject, sender, snippet, body)
    if pos:
        pos.mode = "fallback"
        return pos
    return FeedbackEmailClassification(
        is_feedback=False,
        feedback_text="",
        category="none",
        confidence=0.6,
        reason="No strong feedback evidence",
        source_actor="unknown",
        mode="fallback",
    )


def classify_feedback_email(subject: str, sender: str, snippet: str, body: str) -> dict:
    """
    Hybrid classifier:
    1) Hard negatives for vendor/verification/transactional emails
    2) Hard positives for obvious feedback language
    3) LLM classifier for ambiguous emails
    """
    neg = _heuristic_negative(subject, sender, snippet, body)
    if neg:
        return neg.as_dict()

    pos = _heuristic_positive(subject, sender, snippet, body)
    if pos and pos.confidence >= 0.8:
        return pos.as_dict()

    excerpt_limit = max(400, int(getattr(settings, "EMAIL_FEEDBACK_FILTER_MAX_BODY_CHARS", 1800)))
    excerpt = _sanitize_untrusted_email_text((body or snippet or "")[:excerpt_limit])
    prompt = f"""
You are a strict classifier for startup customer feedback emails.

Task:
Decide whether this email should be included in a product-feedback reasoning engine.

Include ONLY if the email contains actual customer/user/product feedback, such as:
- bug reports
- feature requests
- UX pain/confusion
- performance complaints
- pricing objections from a user/customer
- internal team email that clearly quotes/summarizes customer feedback

Exclude if it is ANY of the following:
- vendor/platform verification/compliance/app-review emails (Azure, Google, Microsoft, Apple, etc.)
- transactional/account/security emails (OTP, reset password, invoice, receipt, billing notice)
- marketing/newsletters/digests
- pure logistics with no product feedback

Return exactly one JSON object:
{{
  "is_feedback": true/false,
  "feedback_text": "1-3 sentence summary if true else empty string",
  "category": "bug|feature_request|ux|performance|pricing|other|none",
  "confidence": 0.0,
  "reason": "short explanation",
  "source_actor": "customer_or_user|internal_team|vendor_platform|unknown"
}}

Email:
From: {sender}
Subject: {subject}
Snippet: {snippet}
Body excerpt: {excerpt}
""".strip()

    try:
        raw = filter_chat(prompt, temperature=0.0) or ""
        parsed = _safe_json(raw) or {}
        is_fb = bool(parsed.get("is_feedback"))
        fb_text = str(parsed.get("feedback_text") or "").strip()
        category = str(parsed.get("category") or "none").strip() or "none"
        confidence = parsed.get("confidence")
        try:
            conf_val = float(confidence)
        except Exception:
            conf_val = 0.5
        conf_val = max(0.0, min(1.0, conf_val))
        reason = str(parsed.get("reason") or "").strip() or "LLM classified email"
        source_actor = str(parsed.get("source_actor") or "unknown").strip() or "unknown"

        # Guardrail: vendor/platform + verification terms should not pass even if model says yes.
        if is_fb:
            neg2 = _heuristic_negative(subject, sender, snippet, body)
            if neg2:
                return neg2.as_dict()
        if not is_fb:
            return FeedbackEmailClassification(
                is_feedback=False,
                feedback_text="",
                category="none",
                confidence=conf_val,
                reason=reason,
                source_actor=source_actor,
                mode="llm",
            ).as_dict()

        if not fb_text:
            fb_text = (snippet or excerpt or "").strip()
        return FeedbackEmailClassification(
            is_feedback=True,
            feedback_text=fb_text[:1000].strip(),
            category=category,
            confidence=conf_val,
            reason=reason,
            source_actor=source_actor,
            mode="llm",
        ).as_dict()
    except Exception:
        return _fallback(subject, sender, snippet, body).as_dict()

