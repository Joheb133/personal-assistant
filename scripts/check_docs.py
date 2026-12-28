"""Verify repository Markdown paths and heading fragments without network access."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def anchors(text):
    seen = set()
    for title in re.findall(r"^#{1,6}[ \t]+(.+)$", text, re.MULTILINE):
        base = re.sub(r"[^\w -]", "", title.strip().lower()).replace(" ", "-")
        slug = base
        suffix = 0
        while slug in seen:
            suffix += 1
            slug = f"{base}-{suffix}"
        seen.add(slug)
    return seen


def check(root=ROOT):
    errors = []
    count = 0
    headings = {}
    for page in [
        *root.glob("*.md"),
        *(root / "docs").rglob("*.md"),
        *(root / ".github").rglob("*.md"),
    ]:
        for match in re.finditer(
            r"\]\(([^)]+)\)", page.read_text(encoding="utf-8-sig")
        ):
            url = urlsplit(match[1])
            if url.scheme or url.netloc:
                continue
            count += 1
            target = (page.parent / unquote(url.path)).resolve() if url.path else page
            if not target.is_relative_to(root) or not target.exists():
                errors.append(
                    f"{page.relative_to(root)}: missing or external path {match[1]}"
                )
            elif url.fragment and target.suffix == ".md":
                if target not in headings:
                    headings[target] = anchors(target.read_text(encoding="utf-8-sig"))
                if unquote(url.fragment) not in headings[target]:
                    errors.append(
                        f"{page.relative_to(root)}: missing anchor {match[1]}"
                    )
    return count, errors


if __name__ == "__main__":
    total, problems = check()
    for problem in problems:
        print(problem)
    print(f"{total} local Markdown links checked, {len(problems)} errors")
    raise SystemExit(bool(problems))
