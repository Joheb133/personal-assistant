"""Launch a disposable desktop trial with no access to the configured note roots."""

import os
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from brain.memory import MemoryService
from brain.models import now


def main():
    with tempfile.TemporaryDirectory(prefix="assistant-practice-") as work:
        vault = Path(work) / "vault"
        db = Path(work) / "practice.db"
        with closing(MemoryService(vault, db, {})) as service:
            service.capture_memory(
                "Does following instructions mean understanding the symbols?",
                kind="interest",
                title="John Searle and the Chinese Room",
            )
            service.capture_memory(
                "Prototype a cooperative two-player puzzle with index cards.",
                kind="project",
                title="Two-player puzzle game",
            )
            task = service.capture_memory(
                "Sketch one screen for a weekend reading tracker.",
                kind="task",
                title="Sketch a reading tracker",
            )
            service.revise_memory(
                task["ref"], "defer", until=(now() - timedelta(minutes=5)).isoformat()
            )
        try:
            subprocess.run(
                [sys.executable, "-m", "brain.desktop"],
                env=dict(
                    os.environ,
                    AI_TEACHER_DB_PATH=str(db),
                    AI_TEACHER_VAULT_PATH=str(vault),
                    AI_TEACHER_LEGACY_VAULTS="{}",
                    AI_TEACHER_PRACTICE="1",
                ),
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            raise SystemExit(exc.returncode) from exc


if __name__ == "__main__":
    main()
