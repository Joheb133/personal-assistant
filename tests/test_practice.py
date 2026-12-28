from contextlib import closing
from pathlib import Path

import pytest

from brain.memory import MemoryService
from scripts import practice


@pytest.mark.parametrize("fail", [False, True])
def test_practice_environment_is_isolated_and_cleaned(monkeypatch, tmp_path, fail):
    monkeypatch.setenv("AI_TEACHER_VAULT_PATH", str(tmp_path / "private"))
    monkeypatch.setenv("AI_TEACHER_DB_PATH", str(tmp_path / "private.db"))
    monkeypatch.setenv("AI_TEACHER_LEGACY_VAULTS", '{"old":"missing"}')
    calls = []

    def launch(cmd, *, env, check):
        assert cmd[1:] == ["-m", "brain.desktop", "--workspace"] and check
        assert (
            env["AI_TEACHER_LEGACY_VAULTS"] == "{}"
            and env["AI_TEACHER_PRACTICE"] == "1"
        )
        vault = Path(env["AI_TEACHER_VAULT_PATH"])
        calls.append(vault)
        with closing(MemoryService(vault, env["AI_TEACHER_DB_PATH"], {})) as lib:
            card = lib.get_briefing()["weekly"]
            assert "reading tracker" in card["title"]
            assert lib.weekly_action(card["suggestion_id"], "later")["until"]
            assert "rulebook" in lib.suggest_experiment()["experiment"]
        if fail:
            raise RuntimeError("UI failed")

    monkeypatch.setattr(practice.subprocess, "run", launch)
    if fail:
        with pytest.raises(RuntimeError, match="UI failed"):
            practice.main()
    else:
        practice.main()
    assert len(calls) == 1 and not calls[0].parent.exists()
    assert not list(tmp_path.iterdir())
