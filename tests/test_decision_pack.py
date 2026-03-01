from services.decision_pack import build_decision_pack


def test_build_decision_pack_compacts_copy_change_tasks():
    top_feature = {
        "title": "Clarify Hero Section Messaging for Target Audience",
        "rationale": (
            "Replace the hero section wording so visitors understand the product is built "
            "with BSA leaders at mid-market banks."
        ),
        "tasks": [
            "Update hero section text to 'Built with BSA leaders at mid-market banks' in the website codebase.",
            "Review all instances of the hero section text across responsive breakpoints and device types.",
            "Update translation/localization files if applicable.",
            "Notify marketing and content teams of the messaging change.",
            "Deploy updated website to staging environment for review.",
            "Write and execute automated UI tests to confirm the new text appears correctly.",
            "Conduct a manual review to ensure no layout or styling issues are introduced.",
            "Add a logging or analytics event to track engagement with the hero section post-change.",
            "Deploy the change to production after validation.",
            "Monitor user engagement metrics and collect feedback on the updated messaging.",
        ],
        "score": 7.5,
        "judge": {"why": "clearer messaging", "confidence": 0.9},
    }

    pack = build_decision_pack(top_feature, analysis_run_id="run-1", security_mode="mode2")
    tasks = pack["tasks"]
    joined = " ".join(tasks).lower()

    assert 2 <= len(tasks) <= 4
    assert any("hero" in t.lower() or "text" in t.lower() or "copy" in t.lower() for t in tasks)
    assert "notify marketing" not in joined
    assert "content team" not in joined
    assert "deploy" not in joined
    assert "analytics" not in joined
    assert "monitor user engagement" not in joined

