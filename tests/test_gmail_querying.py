from __future__ import annotations

from datetime import datetime, timezone

from ingestion import gmail


def test_query_lanes_uses_custom_query_only(monkeypatch):
    monkeypatch.setattr(gmail.settings, "GMAIL_MULTI_LANE_QUERY_ENABLED", True, raising=False)
    lanes = gmail._query_lanes('from:max@example.com newer_than:1d')
    assert lanes == [("custom", "from:max@example.com newer_than:1d")]


def test_query_lanes_default_multi_lane(monkeypatch):
    monkeypatch.setattr(gmail.settings, "GMAIL_MULTI_LANE_QUERY_ENABLED", True, raising=False)
    monkeypatch.setattr(gmail.settings, "GMAIL_FEEDBACK_QUERY", "newer_than:3d -category:social", raising=False)
    monkeypatch.setattr(gmail.settings, "GMAIL_FEEDBACK_KEYWORD_QUERY", 'subject:(feedback OR issue)', raising=False)
    lanes = gmail._query_lanes("")
    assert [label for label, _ in lanes] == ["broad", "keywords"]
    assert lanes[0][1] == "newer_than:3d -category:social"
    assert lanes[1][1] == "subject:(feedback OR issue)"


def test_ingest_gmail_multi_lane_unions_ids_and_reports_diagnostics(monkeypatch, tmp_path):
    class _GetExec:
        def __init__(self, msg_id: str):
            self.msg_id = msg_id

        def execute(self):
            return {
                "id": self.msg_id,
                "threadId": f"t-{self.msg_id}",
                "snippet": f"snippet-{self.msg_id}",
                "internalDate": str(int(datetime(2026, 2, 24, 10, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)),
                "labelIds": ["INBOX"],
                "payload": {
                    "headers": [
                        {"name": "Subject", "value": f"Feedback {self.msg_id}"},
                        {"name": "From", "value": "Max <max@example.com>"},
                        {"name": "To", "value": "rishi@example.com"},
                    ],
                    "__text": f"Body for {self.msg_id}",
                },
            }

    class _Messages:
        def get(self, userId=None, id=None, format=None):  # noqa: A002
            return _GetExec(str(id))

    class _Users:
        def messages(self):
            return _Messages()

    class _Svc:
        def users(self):
            return _Users()

    def fake_list_ids(svc, query, max_ids):
        if "subject:(feedback OR issue)" in query:
            return ["m2", "m3"], 2
        return ["m1", "m2"], 2

    def fake_classifier(subject, sender, snippet, body):
        if "m2" in subject.lower():
            return {
                "is_feedback": False,
                "feedback_text": "",
                "category": "none",
                "confidence": 0.99,
                "reason": "filtered",
                "mode": "heuristic_negative",
                "source_actor": "vendor_platform",
            }
        return {
            "is_feedback": True,
            "feedback_text": body,
            "category": "feature_request",
            "confidence": 0.9,
            "reason": "test",
            "mode": "llm",
            "source_actor": "customer_or_user",
        }

    monkeypatch.setattr(gmail, "_gmail_client", lambda _: _Svc())
    monkeypatch.setattr(gmail, "_list_message_ids_for_query", fake_list_ids)
    monkeypatch.setattr(gmail, "classify_feedback_email", fake_classifier)
    monkeypatch.setattr(gmail, "_extract_text", lambda payload: str((payload or {}).get("__text") or ""))
    monkeypatch.setattr(gmail, "insert_feedback", lambda rows: None)
    monkeypatch.setattr(gmail, "write_raw", lambda path, rows: None)

    monkeypatch.setattr(gmail.settings, "GMAIL_MULTI_LANE_QUERY_ENABLED", True, raising=False)
    monkeypatch.setattr(gmail.settings, "GMAIL_FEEDBACK_QUERY", "newer_than:3d -category:social", raising=False)
    monkeypatch.setattr(gmail.settings, "GMAIL_FEEDBACK_KEYWORD_QUERY", "subject:(feedback OR issue)", raising=False)
    monkeypatch.setattr(gmail.settings, "GMAIL_LLM_FILTER", True, raising=False)
    monkeypatch.setattr(gmail.settings, "GMAIL_MAX_LOOKBACK_DAYS", 3, raising=False)
    monkeypatch.setattr(gmail.settings, "GMAIL_QUERY_RAW_FETCH_MULTIPLIER", 4, raising=False)
    monkeypatch.setattr(gmail.settings, "GMAIL_QUERY_RAW_FETCH_MAX", 50, raising=False)

    diagnostics = {}
    items = gmail.ingest_gmail(
        str(tmp_path / "token.json"),
        query="",
        since="2026-02-24T09:00:00+00:00",
        max_items=10,
        identity_email="intentai2026@gmail.com",
        diagnostics=diagnostics,
    )

    # m1 and m3 accepted, m2 rejected, deduped across lanes.
    assert len(items) == 2
    assert diagnostics["query_mode"] == "multi_lane"
    assert diagnostics["lane_count"] == 2
    assert diagnostics["lane_match_counts"] == {"broad": 2, "keywords": 2}
    assert diagnostics["lane_unique_counts"] == {"broad": 2, "keywords": 1}
    assert diagnostics["unique_message_ids"] == 3
    assert diagnostics["classifier_rejected_count"] == 1
    assert diagnostics["accepted_feedback_count"] == 2
