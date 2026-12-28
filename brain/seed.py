"""Run from the installed project with python -m brain.seed."""

import os
from pathlib import Path

from .mcp_server import DEFAULT_VAULT
from .models import Concept, Requirement, Source
from .vault_io import atomic_write, write_note

PROFILES = {
    "learner": """# Learner

Use small visual chunks and mental models. Challenge my assumptions with skeptical
pushback and ask for my reasoning. Avoid spoon-feeding answers.

## Active goals
- Prepare for [[irish-driving-theory]] before January 7.
- Work through the [[video-learning-5hr|five-hour learning video]] and apply its methods.
- Build software engineering judgment through vibe-coding. Explain and critique changes I ship.
""",
    "pedagogy": """# Teaching loop

1. Measure / Probe before explaining. Ask for a prediction and locate the first uncertain step.
2. Plan around weak prerequisites and unmet requirements from active sources.
3. Micro-step Teach with one small example. Require the learner's raw reasoning before advancing.
4. Cold Practice with a fresh problem. Do not name the concept or hint at the method first.

## Observational memory
After each review, record the reasoning you observed. Describe specific gaps and
strengths in the learner's own terms. Resolve a gap only when fresh evidence supports it.
Use a stable review ID on retries. Exposure to a source alone earns no mastery.

- **FSRS recall rating (1–4)** measures how easily you retrieved the answer this time.
- **Mastery (0–5)** measures how deeply you understand it and can apply it cold.
- Score each independently. Easy recall of a definition can coexist with shaky application.

Grade 0 unseen, 1 recognition, 2 shaky intuition, 3 explanation with light prompting,
4 accurate transfer, 5 cold teaching, critique and cross-domain connections.
""",
}


def seed(root: Path):
    for folder in ("reviews", "sessions"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    for name, text in PROFILES.items():
        path = root / "_profile" / f"{name}.md"
        if not path.exists():
            atomic_write(path, text, exclusive=True)
    for key, title, domain, parents, body in [
        (
            "working-memory",
            "Working Memory",
            "learning",
            [],
            "What can you hold in mind while solving a problem?",
        ),
        (
            "working-memory-chunking",
            "Working Memory & Chunking",
            "learning",
            ["working-memory"],
            "Draw an example showing how meaningful groups change the load on [[working-memory]].",
        ),
        (
            "irish-right-of-way",
            "Irish Right of Way",
            "driving",
            [],
            "Sketch a junction. Explain which cues you would check before deciding who proceeds.",
        ),
    ]:
        path = root / "concepts" / f"{key}.md"
        if not path.exists():
            write_note(
                path,
                Concept(
                    id=key,
                    title=title,
                    domains=[domain],
                    priority="high",
                    prerequisites=parents,
                ),
                body,
                exclusive=True,
            )
    for key, title, kind, domain, concept, target, evidence in [
        (
            "video-learning-5hr",
            "5-Hour Deep Dive on Learning",
            "video",
            "learning",
            "working-memory-chunking",
            4,
            "00:20:00 - single-chunk mental imagery",
        ),
        (
            "irish-driving-theory",
            "Irish Driving Theory",
            "course_module",
            "driving",
            "irish-right-of-way",
            5,
            "Exam preparation: reason through unfamiliar junction scenarios",
        ),
    ]:
        path = root / "sources" / f"{key}.md"
        if not path.exists():
            write_note(
                path,
                Source(
                    id=key,
                    title=title,
                    kind=kind,
                    domains=[domain],
                    priority="high",
                    requires=[
                        Requirement(
                            concept=concept, target_mastery=target, evidence=evidence
                        )
                    ],
                ),
                f"Practice [[{concept}]] using a fresh example.",
                exclusive=True,
            )


if __name__ == "__main__":
    seed(Path(os.getenv("AI_TEACHER_VAULT_PATH", DEFAULT_VAULT)))
