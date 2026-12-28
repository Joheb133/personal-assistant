import os
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml
from fsrs import Card, State

from .models import CardState, Concept, Review, Session, Source

MODELS = {"concept": Concept, "source": Source, "session": Session, "review": Review}


def read_note(path: Path):
    text = path.read_text(encoding="utf-8-sig")
    match = re.match(
        r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|\Z)", text, re.DOTALL | re.MULTILINE
    )
    if not match:
        raise ValueError(f"Missing frontmatter in {path}")
    try:
        meta = yaml.safe_load(match[1])
    except (yaml.YAMLError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError(f"Invalid YAML: {exc}") from exc
    if (
        not isinstance(meta, dict)
        or not isinstance(meta.get("type"), str)
        or meta["type"] not in MODELS
    ):
        raise ValueError("Missing or unknown frontmatter type")
    return MODELS[meta["type"]].model_validate(meta), text[match.end() :]


def atomic_write(path: Path, text: str, *, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(text.encode("utf-8"))
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        if exclusive:
            os.link(temp, path)  # Atomic publication without replacing a review.
        else:
            for attempt in range(5):
                try:
                    os.replace(temp, path)
                    break
                except PermissionError:
                    if os.name != "nt" or attempt == 4:
                        raise
                    time.sleep(0.02 * 2**attempt)
    finally:
        temp.unlink(missing_ok=True)


def write_note(path, note, body, *, exclusive=False):
    header = yaml.safe_dump(
        note.model_dump(mode="json"), allow_unicode=True, sort_keys=False
    )
    atomic_write(
        path,
        f"---\n{header}---\n{body}",
        exclusive=exclusive or isinstance(note, Review),
    )


def review_path(root, review):
    return (
        root / "reviews" / review.timestamp.strftime("%Y-%m") / f"{review.review_id}.md"
    )


def wikilinks(body):
    return {
        Path(target.strip()).stem
        for target in re.findall(r"\[\[([^#|\]\n]+)(?:[#|][^\]\n]*)?\]\]", body)
    }


def load_card(snapshot):
    if snapshot.state == "new":
        return Card()
    data = snapshot.model_dump(
        mode="json", include=set(CardState.model_fields) - {"reps", "lapses"}
    )
    data["state"] = State[snapshot.state.capitalize()].value
    return Card.from_dict(data)


def save_card(card, previous, rating):
    data = card.to_dict()
    data["state"] = card.state.name.lower()
    return CardState(
        **previous.model_extra,
        **data,
        reps=previous.reps + 1,
        lapses=previous.lapses + int(previous.state == "review" and rating == 1),
    )
