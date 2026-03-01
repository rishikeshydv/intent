from pathlib import Path

from services import verification


def test_verify_repo_marks_blocked_for_db_unreachable(monkeypatch, tmp_path: Path):
    def fake_run(cmd, cwd, timeout_seconds):
        out = (
            "E   psycopg2.OperationalError: connection to server on socket "
            '"/var/run/postgresql/.s.PGSQL.5432" failed: No such file or directory\n'
            "E   Is the server running locally and accepting connections on that socket?\n"
        )
        return 2, out

    monkeypatch.setattr(verification, "_run", fake_run)

    res = verification.verify_repo(
        tmp_path,
        commands=[verification.VerifyCommand(label="python:pytest", cmd=["python3", "-m", "pytest", "-q"])],
    )
    assert res.ok is False
    assert res.blocked is True
    assert "blocked by environment" in res.summary


def test_verify_repo_marks_non_blocked_for_regular_test_failure(monkeypatch, tmp_path: Path):
    def fake_run(cmd, cwd, timeout_seconds):
        return 1, "AssertionError: expected 2, got 3"

    monkeypatch.setattr(verification, "_run", fake_run)

    res = verification.verify_repo(
        tmp_path,
        commands=[verification.VerifyCommand(label="python:pytest", cmd=["python3", "-m", "pytest", "-q"])],
    )
    assert res.ok is False
    assert res.blocked is False
    assert "failed" in res.summary

