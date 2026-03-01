from pathlib import Path
import subprocess

from services.review_pack import build_review_pack


def _run(cmd: list[str], cwd: Path) -> None:
    subprocess.run(cmd, cwd=str(cwd), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def test_review_pack_is_grounded_for_small_copy_change(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()

    _run(["git", "init"], repo)
    _run(["git", "config", "user.email", "test@example.com"], repo)
    _run(["git", "config", "user.name", "Test User"], repo)

    page = repo / "hero.txt"
    page.write_text("Designed with BSA Leaders\n", encoding="utf-8")
    _run(["git", "add", "hero.txt"], repo)
    _run(["git", "commit", "-m", "init"], repo)

    page.write_text("Built with BSA leaders at mid-market banks\n", encoding="utf-8")

    feature = {
        "title": "Clarify Hero Section Messaging for Target Audience",
        "rationale": "Update hero wording to match the requested positioning.",
        "tasks": ["Update hero text copy on the landing page."],
    }
    verification = {"ok": True, "summary": "python:compileall passed"}

    pack = build_review_pack(repo, feature, verification=verification)

    assert "targeted copy/messaging update" in pack["summary"].lower()
    what_changed = "\n".join(pack["what_changed"])
    assert "Changed file count: 1" in what_changed
    assert "Diff size: +1 / -1 lines" in what_changed
    assert "Designed with BSA Leaders" in what_changed
    assert "Built with BSA leaders at mid-market banks" in what_changed

    how_to_test = pack["how_to_test"]
    assert isinstance(how_to_test.get("manual_steps"), list)
    assert any("hero" in step.lower() for step in how_to_test["manual_steps"])
    assert any("desktop and mobile" in step.lower() for step in how_to_test["manual_steps"])

    combined_text = " ".join(
        [pack["summary"], *pack["what_changed"], *(pack.get("risks") or []), pack.get("rollback") or ""]
    ).lower()
    assert "500 lines deleted" not in combined_text
    assert "significant amount of code" not in combined_text
    assert "landingpage" not in combined_text

