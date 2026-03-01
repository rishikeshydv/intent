from pathlib import Path
import subprocess

from services.change_planning import (
    build_patch_contract,
    build_file_local_edit_plan,
    build_patch_ir,
    classify_task_topology,
    compute_intra_file_locality_telemetry,
    enrich_patch_contract_with_repo_impact,
    generate_literal_text_replace_patch,
    replan_after_patch_validation,
    select_patch_operator,
    validate_patch_intent,
)
from services.repo_context import ContextFile, RepoContextPack


def _run(cmd: list[str], cwd: Path) -> None:
    subprocess.run(cmd, cwd=str(cwd), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _init_repo(repo_dir: Path) -> None:
    _run(["git", "init"], repo_dir)
    _run(["git", "config", "user.name", "Test"], repo_dir)
    _run(["git", "config", "user.email", "test@example.com"], repo_dir)


def test_topology_classifier_detects_literal_text_change():
    feature = {
        "title": "Clarify Hero Section Messaging",
        "rationale": 'Replace "Designed with BSA Leaders" with "Built with BSA leaders at mid-market banks".',
        "tasks": ['Update hero text from "Designed with BSA Leaders" to "Built with BSA leaders at mid-market banks".'],
        "deliberation": {"scope": {"class": "copy"}},
    }
    topo = classify_task_topology(feature)
    assert topo["topology"] == "literal_text_change"
    assert topo["literal_replacements"]


def test_operator_selection_and_literal_patch_generation(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    page = repo / "apps" / "web" / "app" / "page.tsx"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text('export default function Page(){ return <div>Designed with BSA Leaders</div>; }\n', encoding="utf-8")
    _run(["git", "add", "-A"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    feature = {
        "title": "Clarify Hero Section Messaging",
        "rationale": 'Replace the "Designed with BSA Leaders" on the hero section with "Built with BSA leaders at mid-market banks".',
        "tasks": ["Update hero text on the landing page."],
        "deliberation": {"scope": {"class": "copy", "expected_file_change_count": {"min": 1, "max": 3}}},
    }
    contract = build_patch_contract(feature)
    contract = enrich_patch_contract_with_repo_impact(
        contract,
        {"likely_files": [{"path": "apps/web/app/page.tsx", "why": "landing page hero"}]},
    )
    pack = RepoContextPack(
        terms=["hero", "bsa", "leaders"],
        files=[ContextFile(path="apps/web/app/page.tsx", reason="path matches", content="")],
        diagnostics={},
    )
    op = select_patch_operator(repo, feature, contract, pack)
    assert op["operator"] == "literal_text_replace"
    patch = generate_literal_text_replace_patch(repo, feature, contract, op)
    assert patch["files"][0]["path"] == "apps/web/app/page.tsx"
    assert "Built with BSA leaders at mid-market banks" in patch["files"][0]["content"]
    assert "Designed with BSA Leaders" not in patch["files"][0]["content"]


def test_operator_selection_finds_case_insensitive_literal_target(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    page = repo / "apps" / "web" / "app" / "page.tsx"
    page.parent.mkdir(parents=True, exist_ok=True)
    # Lowercase "leaders" should still match the requested old text with different casing.
    page.write_text('export default function Page(){ return <div>Designed with BSA leaders</div>; }\n', encoding="utf-8")
    (repo / "README.md").write_text('Designed with BSA Leaders is our tagline.\n', encoding="utf-8")
    _run(["git", "add", "-A"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    feature = {
        "title": "Clarify Hero Section Messaging",
        "rationale": 'Replace the "Designed with BSA Leaders" on the hero section with "Built with BSA leaders at mid-market banks".',
        "tasks": ["Update hero text on the landing page."],
        "deliberation": {"scope": {"class": "copy", "expected_file_change_count": {"min": 1, "max": 3}}},
    }
    contract = build_patch_contract(feature)
    contract = enrich_patch_contract_with_repo_impact(
        contract,
        {"likely_files": [{"path": "apps/web/app/page.tsx", "why": "landing page hero"}]},
    )
    pack = RepoContextPack(
        terms=["hero", "bsa", "leaders"],
        files=[
            ContextFile(path="README.md", reason="repo entrypoint", content=""),
            ContextFile(path="apps/web/app/page.tsx", reason="ui source path", content=""),
        ],
        diagnostics={},
    )
    op = select_patch_operator(repo, feature, contract, pack)
    assert op["operator"] == "literal_text_replace"
    assert op["target_path"] == "apps/web/app/page.tsx"


def test_patch_intent_validator_flags_scope_and_missing_replacement(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    page = repo / "apps" / "web" / "app" / "page.tsx"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text('export default function Page(){ return <div>Designed with BSA Leaders</div>; }\n', encoding="utf-8")
    other = repo / "apps" / "web" / "app" / "auth" / "page.tsx"
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_text("export default function Auth(){ return null; }\n", encoding="utf-8")
    _run(["git", "add", "-A"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    feature = {
        "title": "Clarify Hero Section Messaging",
        "rationale": 'Replace the "Designed with BSA Leaders" on the hero section with "Built with BSA leaders at mid-market banks".',
        "tasks": ["Update hero text on the landing page."],
        "deliberation": {"scope": {"class": "copy", "expected_file_change_count": {"min": 1, "max": 3}}},
    }
    contract = build_patch_contract(feature)
    contract = enrich_patch_contract_with_repo_impact(
        contract,
        {"likely_files": [{"path": "apps/web/app/page.tsx", "why": "landing page hero"}]},
    )

    # Bad patch: broad edits and doesn't perform exact replacement.
    patch = {
        "files": [
            {"path": "apps/web/app/page.tsx", "action": "modify", "content": "export default function Page(){ return <div>Something Else</div>; }\n"},
            {"path": "apps/web/app/auth/page.tsx", "action": "modify", "content": "export default function Auth(){ return <main>changed</main>; }\n"},
            {"path": "README.md", "action": "modify", "content": "# changed\n"},
            {"path": "apps/web/app/cases/page.tsx", "action": "add", "content": "export default function Cases(){ return null }\n"},
        ]
    }
    context_quality = {
        "retrieval_hit_rate_on_patch_files": 0.25,
        "patch_file_count": 4,
        "retrieval_selected_count": 2,
        "overlap_count": 1,
        "patch_files_not_in_retrieval": ["README.md", "apps/web/app/auth/page.tsx"],
    }

    res = validate_patch_intent(repo, patch, contract, context_quality=context_quality)
    assert res["ok"] is False
    codes = {v["code"] for v in res["violations"]}
    assert "scope_file_count_exceeded" in codes
    assert "literal_replacement_not_satisfied" in codes
    assert res["suggested_guidance"]["focus_paths"]
    assert "README.md" in (res["suggested_guidance"].get("avoid_paths") or [])


def test_patch_intent_validator_accepts_case_insensitive_literal_replacement(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    page = repo / "apps" / "web" / "app" / "page.tsx"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text('export default function Page(){ return <div>Designed with BSA leaders</div>; }\n', encoding="utf-8")
    _run(["git", "add", "-A"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    feature = {
        "title": "Clarify Hero Section Messaging",
        "rationale": 'Replace the "Designed with BSA Leaders" on the hero section with "Built with BSA leaders at mid-market banks".',
        "tasks": ["Update hero text on the landing page."],
        "deliberation": {"scope": {"class": "copy", "expected_file_change_count": {"min": 1, "max": 3}}},
    }
    contract = build_patch_contract(feature)
    contract = enrich_patch_contract_with_repo_impact(
        contract,
        {"likely_files": [{"path": "apps/web/app/page.tsx", "why": "landing page hero"}]},
    )
    patch = {
        "files": [
            {
                "path": "apps/web/app/page.tsx",
                "action": "modify",
                "content": 'export default function Page(){ return <div>Built with BSA leaders at mid-market banks</div>; }\n',
            }
        ]
    }
    res = validate_patch_intent(
        repo,
        patch,
        contract,
        operator_plan={"operator": "literal_text_replace", "target_path": "apps/web/app/page.tsx"},
    )
    assert res["ok"] is True


def test_file_local_planning_and_adaptive_operator_pick_localized_region(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    page = repo / "apps" / "web" / "app" / "page.tsx"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(
        "\n".join(
            [
                "export default function Home(){",
                "  return (",
                "    <main>",
                "      <section>",
                '        <h2>How it works</h2>',
                "        <ol>",
                "          <li>Step 1</li>",
                "          <li>Step 2</li>",
                "          <li>Step 3</li>",
                "          <li>Step 4</li>",
                "        </ol>",
                "      </section>",
                "    </main>",
                "  )",
                "}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    _run(["git", "add", "-A"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    feature = {
        "title": "Add SAR automated filing step to How It Works",
        "rationale": "Add the 5th step on the 'how it works' section of the landing page that covers SAR automated filing.",
        "tasks": ["Update the landing page How It Works list with a fifth step for SAR automated filing."],
        "deliberation": {"scope": {"class": "small_ui", "expected_file_change_count": {"min": 1, "max": 2}}},
    }
    contract = build_patch_contract(feature)
    contract = enrich_patch_contract_with_repo_impact(contract, {"likely_files": [{"path": "apps/web/app/page.tsx", "why": "landing page"}]})
    pack = RepoContextPack(terms=["how it works", "sar", "step"], files=[ContextFile(path="apps/web/app/page.tsx", reason="ui page", content="")], diagnostics={})
    flp = build_file_local_edit_plan(repo, feature, contract, pack)
    assert flp["primary_target"]["path"] == "apps/web/app/page.tsx"
    op = select_patch_operator(repo, feature, contract, pack, file_local_plan=flp)
    assert op["operator"] == "localized_region_llm_patch"
    patch_ir = build_patch_ir(feature, contract, flp, op)
    assert (patch_ir["operations"][0]["type"]) == "localized_region_edit"


def test_validator_replan_and_intra_file_locality(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    page = repo / "apps" / "web" / "app" / "page.tsx"
    page.parent.mkdir(parents=True, exist_ok=True)
    base_lines = [f"line {i}" for i in range(1, 201)]
    base_lines[59] = "How it works"
    page.write_text("\n".join(base_lines) + "\n", encoding="utf-8")
    _run(["git", "add", "-A"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    feature = {
        "title": "Add step to how it works",
        "rationale": "Add a 5th step in how it works section.",
        "tasks": ["Add a new step."],
        "deliberation": {"scope": {"class": "small_ui", "expected_file_change_count": {"min": 1, "max": 2}}},
    }
    contract = build_patch_contract(feature)
    contract = enrich_patch_contract_with_repo_impact(contract, {"likely_files": [{"path": "apps/web/app/page.tsx", "why": "landing page"}]})
    pack = RepoContextPack(terms=["how it works", "step"], files=[ContextFile(path="apps/web/app/page.tsx", reason="ui page", content="")], diagnostics={})
    flp = build_file_local_edit_plan(repo, feature, contract, pack)
    op = {"operator": "llm_patch", "candidate_paths": ["apps/web/app/page.tsx"], "reason": "fallback"}
    patch_ir = build_patch_ir(feature, contract, flp, op)
    # Simulate a broad file rewrite.
    new_lines = [f"NEW {i}" for i in range(1, 201)]
    patch = {"files": [{"path": "apps/web/app/page.tsx", "action": "modify", "content": "\n".join(new_lines) + "\n"}]}
    res = validate_patch_intent(repo, patch, contract, operator_plan=op, patch_ir=patch_ir)
    locality = compute_intra_file_locality_telemetry(repo, patch, patch_ir=patch_ir)
    assert locality["file_count"] == 1
    assert "intra_file_locality" in res["metrics"]
    repl = replan_after_patch_validation(repo, feature, contract, patch_ir, flp, op, res)
    assert repl["replan"] is True
    assert (repl.get("operator_override") or {}).get("operator") == "localized_region_llm_patch"


def test_page_surface_and_section_identity_validation_flags_wrong_page_target(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    landing = repo / "apps" / "web" / "app" / "page.tsx"
    landing.parent.mkdir(parents=True, exist_ok=True)
    landing.write_text(
        "export default function Home(){return <section><h2>Platform</h2><p>Feature text</p></section>}\n",
        encoding="utf-8",
    )
    pilot = repo / "apps" / "web" / "app" / "pilot" / "page.tsx"
    pilot.parent.mkdir(parents=True, exist_ok=True)
    pilot.write_text(
        "export default function Pilot(){return <section><h2>What You Get</h2><ul><li>A connector integration checklist and endpoint contracts</li></ul></section>}\n",
        encoding="utf-8",
    )
    _run(["git", "add", "-A"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    feature = {
        "title": "Upgrade Platform section copy on landing page",
        "rationale": 'Upgrade the text contents on the "Platform" section of the landing page without changing the layout.',
        "tasks": ["Improve the 6 feature descriptions in the Platform section on the landing page."],
        "deliberation": {"scope": {"class": "copy", "expected_file_change_count": {"min": 1, "max": 3}}},
    }
    contract = build_patch_contract(feature)
    # Simulate a retrieval mistake putting pilot first.
    contract = enrich_patch_contract_with_repo_impact(
        contract,
        {
            "likely_files": [
                {"path": "apps/web/app/pilot/page.tsx", "why": "feature list copy", "confidence_0_1": 0.95},
                {"path": "apps/web/app/page.tsx", "why": "landing page", "confidence_0_1": 0.8},
            ]
        },
    )
    pack = RepoContextPack(
        terms=["platform", "landing page", "features"],
        files=[
            ContextFile(path="apps/web/app/pilot/page.tsx", reason="semantic match", content=""),
            ContextFile(path="apps/web/app/page.tsx", reason="landing page path", content=""),
        ],
        diagnostics={},
    )
    flp = build_file_local_edit_plan(repo, feature, contract, pack)
    # Page surface resolution should bias the landing page.
    assert flp["page_surface"]["label"] == "landing_page"
    assert flp["primary_target"]["path"] == "apps/web/app/page.tsx"

    patch = {
        "files": [
            {
                "path": "apps/web/app/pilot/page.tsx",
                "action": "modify",
                "content": "export default function Pilot(){return <section><h2>What You Get</h2><ul><li>A turnkey connector playbook with clear endpoint specs</li></ul></section>}\n",
            }
        ]
    }
    res = validate_patch_intent(repo, patch, contract, operator_plan={"operator": "llm_patch"})
    codes = {v["code"] for v in res["violations"]}
    assert "page_surface_not_satisfied" in codes
    page_val = (res["metrics"] or {}).get("page_surface_validation") or {}
    assert "apps/web/app/pilot/page.tsx" in (page_val.get("mismatched_changed_files") or [])


def test_topology_and_contract_detect_form_data_flow_field_addition():
    feature = {
        "title": "Add phone number to Request a 30-day Pilot form",
        "rationale": "Please add a phone number field in the 'Request a 30-day Pilot' form so that the form also collects the phone number.",
        "tasks": ["Add phone number field to the pilot form and include it in the collected payload."],
        "deliberation": {"scope": {"class": "small_ui", "expected_file_change_count": {"min": 1, "max": 3}}},
    }
    topo = classify_task_topology(feature)
    assert topo["topology"] == "form_data_flow_field_addition"
    contract = build_patch_contract(feature)
    fields = (contract.get("invariants") or {}).get("required_field_additions") or []
    assert fields
    phone = fields[0]
    assert phone["field_key"] == "phone"
    assert "ui_input" in (phone.get("required_surfaces") or [])
    assert "submit_payload" in (phone.get("required_surfaces") or [])


def test_validator_flags_partial_form_field_addition_and_replans(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    pilot = repo / "apps" / "web" / "app" / "pilot" / "page.tsx"
    pilot.parent.mkdir(parents=True, exist_ok=True)
    pilot.write_text(
        "\n".join(
            [
                "type PilotLeadPayload = {",
                "  requester_email: string;",
                "  company?: string | null;",
                "};",
                "",
                "export default function PilotPage(){",
                "  const [form, setForm] = useState({ requester_email: '', company: '' });",
                "  async function onSubmit(){",
                "    const payload: PilotLeadPayload = {",
                "      requester_email: form.requester_email,",
                "      company: form.company || null,",
                "    };",
                "    await fetch('/api/pilot', { method: 'POST', body: JSON.stringify(payload) });",
                "  }",
                "  return (",
                "    <form onSubmit={onSubmit}>",
                "      <input name=\"requester_email\" />",
                "      <button type=\"submit\">Request a 30-day Pilot</button>",
                "    </form>",
                "  );",
                "}",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    _run(["git", "add", "-A"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    feature = {
        "title": "Add phone number to pilot request form",
        "rationale": "Your current 'Request a 30-day Pilot' form does not collect the company's phone number. Please add a phone number field in the form so that the form also collects the phone number.",
        "tasks": ["Add phone number field and include it in PilotLeadPayload and submitted payload."],
        "deliberation": {"scope": {"class": "small_ui", "expected_file_change_count": {"min": 1, "max": 3}}},
    }
    contract = build_patch_contract(feature)
    contract = enrich_patch_contract_with_repo_impact(contract, {"likely_files": [{"path": "apps/web/app/pilot/page.tsx", "why": "pilot form"}]})
    pack = RepoContextPack(
        terms=["pilot", "phone number", "form", "payload"],
        files=[ContextFile(path="apps/web/app/pilot/page.tsx", reason="pilot form page", content="")],
        diagnostics={},
    )
    flp = build_file_local_edit_plan(repo, feature, contract, pack)
    op = select_patch_operator(repo, feature, contract, pack, file_local_plan=flp)
    patch_ir = build_patch_ir(feature, contract, flp, op)

    # Patch only adds UI field and leaves payload/type untouched.
    patch = {
        "files": [
            {
                "path": "apps/web/app/pilot/page.tsx",
                "action": "modify",
                "content": pilot.read_text(encoding="utf-8")
                .replace(
                    '<input name="requester_email" />',
                    '<input name="requester_email" />\n      <input name="phone" placeholder="Phone number" />',
                ),
            }
        ]
    }

    res = validate_patch_intent(repo, patch, contract, operator_plan=op, patch_ir=patch_ir)
    assert res["ok"] is False
    codes = {v["code"] for v in res["violations"]}
    assert "field_addition_incomplete" in codes
    field_val = ((res.get("metrics") or {}).get("field_addition_validation") or {}).get("fields") or []
    assert field_val
    assert "submit_payload" in (field_val[0].get("missing_surfaces") or [])
    assert "payload_type" in (field_val[0].get("missing_surfaces") or [])

    repl = replan_after_patch_validation(repo, feature, contract, patch_ir, flp, op, res)
    assert repl["replan"] is True
    assert "field addition" in (repl.get("reason") or "").lower()
