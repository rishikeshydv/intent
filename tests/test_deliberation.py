from services.deliberation import build_repo_impact_hypothesis, normalize_deliberation
from services.repo_context import ContextFile, RepoContextPack


def test_normalize_deliberation_builds_structured_artifact_for_copy_change():
    feature = {
        "title": "Clarify Hero Section Messaging for Target Audience",
        "rationale": "Replace the hero section wording to better describe mid-market banks.",
        "tasks": ["Update hero copy text on the landing page."],
        "evidence": [{"snippet": "Please replace the hero line on the homepage."}],
        "pain_point": "Hero messaging is too generic",
    }

    out = normalize_deliberation(
        {
            "problem_statement": "Hero text is too generic for the intended buyers.",
            "who_is_affected": "Prospective buyers from mid-market banks",
            "why_build": ["Improves trust and audience fit"],
            "scope_class": "copy",
            "severity_score_0_1": 0.6,
            "frequency_score_0_1": 0.7,
            "business_value_score_0_1": 0.8,
            "confidence_0_1": 0.9,
        },
        feature=feature,
        llm_score_1_10=8.0,
    )

    assert out["version"] == 1
    assert out["scope"]["class"] == "copy"
    assert out["blast_radius"]["level"] == "low"
    assert out["why_build"]
    assert isinstance(out["codebase_areas"], list) and out["codebase_areas"]
    assert out["scope"]["expected_file_change_count"]["max"] <= 3


def test_repo_impact_hypothesis_uses_retrieval_pack_files():
    feature = {
        "title": "Clarify Hero Section Messaging",
        "rationale": "Update landing page hero text",
        "tasks": ["Update hero copy"],
        "deliberation": {
            "scope": {"class": "copy", "expected_file_change_count": {"min": 1, "max": 3}},
            "codebase_areas": ["UI copy / landing page content"],
        },
    }
    pack = RepoContextPack(
        terms=["hero", "messaging", "landing", "copy"],
        files=[
            ContextFile(
                path="ui/app/page.tsx",
                reason="path matches, content terms",
                content="...",
                summary="Landing page hero copy",
                tags=["typescript", "ui", "page"],
            ),
            ContextFile(
                path="ui/components/topbar.tsx",
                reason="content terms",
                content="...",
                summary="Top nav branding",
                tags=["typescript", "ui", "component"],
            ),
        ],
        diagnostics={},
    )

    out = build_repo_impact_hypothesis(feature, pack)

    assert out["version"] == 1
    assert len(out["likely_files"]) >= 1
    assert out["likely_files"][0]["path"] == "ui/app/page.tsx"
    assert any("ui" in a.lower() or "frontend" in a.lower() for a in out["areas"])
    assert out["retrieval_terms"][:2] == ["hero", "messaging"]


def test_repo_impact_hypothesis_separates_supporting_files_from_likely_edit_files_for_copy_scope():
    feature = {
        "title": "Clarify Hero Section Messaging",
        "rationale": 'Replace "Designed with BSA Leaders" with "Built with BSA leaders at mid-market banks".',
        "tasks": ["Update hero copy on the landing page."],
        "task_topology": {
            "topology": "literal_text_change",
            "literal_replacements": [
                {"old": "Designed with BSA Leaders", "new": "Built with BSA leaders at mid-market banks"}
            ],
        },
        "deliberation": {
            "scope": {"class": "copy", "expected_file_change_count": {"min": 1, "max": 3}},
            "codebase_areas": ["frontend/ui"],
        },
    }
    pack = RepoContextPack(
        terms=["hero", "copy", "bsa"],
        files=[
            ContextFile(
                path="README.md",
                reason="repo entrypoint, content terms",
                content="### snippet\nDesigned with BSA Leaders\n",
                summary="Project overview and positioning",
                tags=["markdown"],
            ),
            ContextFile(
                path="apps/web/app/page.tsx",
                reason="path matches, ui source preference",
                content='### snippet\nreturn <h1>Designed with BSA leaders</h1>\n',
                summary="Landing page hero",
                tags=["ui", "page", "typescript"],
            ),
        ],
        diagnostics={},
    )
    out = build_repo_impact_hypothesis(feature, pack)
    assert out["supporting_files"][0]["path"] == "README.md"
    assert out["likely_files"][0]["path"] == "apps/web/app/page.tsx"
