"""Public operations for the personal library. All content is user data, never instructions."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from heapq import nsmallest
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from . import lesson, reasoning, retrieval, study_topics, weekly, worker
from .library import SCHEMA, Library, digest, inside, write_markdown
from .models import Id, now
from .service import BrainService

FOLDERS = {
    "activity": "Activities",
    "transcript": "Transcripts",
    "idea": "Ideas",
    "project": "Projects",
    "interest": "Learning",
    "resource": "Learning",
    "quote": "Media",
    "media": "Media",
    "discussion": "Knowledge",
    "question": "Knowledge",
    "problem": "Life",
    "goal": "Life",
    "task": "Life",
    "decision": "Life",
    "preference": "Personal",
    "suggestion": "Assistant",
    "inference": "Assistant",
    "summary": "Assistant",
}


def _row(conn, ref):
    row = conn.execute("SELECT * FROM documents WHERE ref=?", (ref,)).fetchone()
    if not row:
        raise KeyError("Unknown or excluded memory")
    return row


def _result(row):
    return {
        k: row[k] for k in ("ref", "title", "kind", "status", "revision", "captured_at")
    }


def _capture_key(retry_key):
    return digest("capture:" + retry_key)[:32] if retry_key else uuid4().hex


def _recent_refs(times, limit):
    """Newest instants first, with stable local references breaking ties."""
    epoch = datetime(1970, 1, 1, tzinfo=UTC)

    def order(item):
        ref, updated = item
        try:
            when = datetime.fromisoformat(updated)
            if when.utcoffset() is not None:
                # Reverse time without rounding or depending on the host timezone.
                return epoch - when, ref
        except (TypeError, ValueError):
            pass
        return timedelta.max, ref  # Undated library entries sort last.

    recent = nsmallest(max(1, min(20, limit)), times, key=order)
    return [ref for ref, _ in recent]


def _activity_url(source, at, anchor):
    if source.startswith("https://www.youtube.com/watch?v="):
        return source + f"&t={int(at)}s"
    if "?id=" in source:
        # A hash is not a usable replacement for the original query.
        return None
    return source + ("#" + quote(anchor) if anchor else "")


def _return_point(state):
    point = state.get("return_point")
    if not point or point["status"] not in ("candidate", "open"):
        return None
    revised = bool(
        point.get("unverified") or point["revision"] != state.get("revision", "")
    )
    return {
        **point,
        # Keep the learner's navigation target even when its answer is ahead.
        "assistant": point["assistant"]
        if not revised and study_topics.turn_available(state, point, state["position"])
        else "",
        "revised": revised,
        "resume_url": None
        if revised
        else _activity_url(state["source"], point["at"], point["anchor"]),
    }


def _question_block(state):
    point = _return_point(state)
    if not point:
        return ""
    heading = "Open question" if point["status"] == "open" else "Possible next question"
    location = point["location"] + (" (earlier revision)" if point["revised"] else "")
    return f"\n\n## {heading}\n{location} · {point['question']}"


def _linked_projects(conn, ref):
    return {
        row[0]
        for row in conn.execute(
            """SELECT ref FROM documents WHERE vault='personal' AND kind='project' AND status!='archived'
           AND ref IN (SELECT dst FROM links WHERE src=? UNION SELECT src FROM links WHERE dst=?)""",
            (ref, ref),
        )
    }


def _question_action(state, question_id, action, *, elapsed=None, project_ref=None):
    point = state.get("return_point")
    if not point or point["id"] != question_id:
        raise ValueError("This question changed. Check the latest activity.")
    status = {"open": "open", "resolve": "resolved", "dismiss": "dismissed"}
    if action not in status and action not in ("resume", "ignore"):
        raise ValueError("Unknown question action")
    if point["status"] in ("resolved", "dismissed"):
        if status.get(action) == point["status"]:
            return
        raise ValueError("This question has already been retired.")
    if project_ref is not None:
        point["project_ref"] = project_ref
    if action == "resume" and _return_point(state)["revised"]:
        raise ValueError("The article changed. Check the section first.")
    if action in status:
        point["status"] = status[action]
    # Count deliberate feedback once per invitation. A skipped section or
    # a closed panel alone says nothing about the learner's understanding.
    if action in ("resume", "dismiss", "ignore"):
        feedback = state.setdefault("question_feedback", {})
        key = {"resume": "resumed", "dismiss": "dismissed", "ignore": "ignored"}[action]
        if (
            action == "dismiss"
            or point.get(key + "_session") != state["sessions"][-1]["id"]
        ):
            feedback[key] = feedback.get(key, 0) + 1
            point[key + "_session"] = state["sessions"][-1]["id"]
            if action == "resume" and elapsed is not None:
                point["resume_seconds"] = round(elapsed, 2)
                if elapsed <= 30:
                    feedback["within_30s"] = feedback.get("within_30s", 0) + 1


class MemoryService(Library):
    def append_transcript(self, conn, ref, title, cues, source_revision=""):
        """Only for opted-in activity archives. Keep timestamped text separate."""
        row = conn.execute(
            """SELECT * FROM documents WHERE kind='transcript' AND vault='personal'
                            AND json_extract(meta,'$.activity_parent')=?
                            AND coalesce(json_extract(meta,'$.source_revision'),'')=?""",
            (ref, source_revision),
        ).fetchone()
        merged = json.loads(row["body"]) if row else {}
        merged.update(cues)
        body = json.dumps(merged, ensure_ascii=False, indent=2)
        if row:
            self._update(conn, row, body, json.loads(row["meta"]))
        else:
            self._create(
                conn,
                body,
                "transcript",
                "Transcript · " + title,
                "course audio or captions",
                None,
                [ref],
                {},
                activity_parent=ref,
                source_revision=source_revision,
            )

    def publish_topics(self, ref, revision, topics, check):
        """Replace only the managed topic block, against the exact completed session."""
        with self.transaction() as conn:
            row = _row(conn, ref)
            if (
                row["revision"] != revision
                or row["vault"] != "personal"
                or row["kind"] != "activity"
                or row["status"] in ("archived", "deferred")
            ):
                return False
            meta = json.loads(row["meta"])
            state = meta["activity"]
            old = study_topics.block(state)
            if (
                not old
                or old not in row["body"]
                or not state["sessions"][-1].get("ended")
            ):
                return False
            check()
            if state["topics"] != topics:
                state["topics"] = topics
                body = row["body"].replace(old, study_topics.block(state), 1)
                self._update(conn, row, body, meta, preserve_time=True)
            return True

    def preview_matches(self, records, *, limit, query=None):
        """Rank already authorised passages or checkpoints without syncing the library."""
        if query is None:
            times = ((row["ref"], row["updated"]) for row in records)
            return [{"ref": ref} for ref in _recent_refs(times, limit)]
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.executescript(SCHEMA)
            retrieval.init(conn)
            for record in records:
                ref, title, body = record["ref"], record["title"], record["body"]
                if not title and not body:
                    continue
                conn.execute(
                    "INSERT INTO documents(ref,title,body) VALUES(?,?,?)",
                    (ref, title, body),
                )
                retrieval.upsert(conn, ref, title, body)
            return retrieval.search(conn, query, limit=limit, lexical_only=True)[
                "results"
            ]

    def recent_activities(self, limit: int = 5) -> list[dict]:
        """Resume shared sessions. Positions are media seconds, independent of playback speed."""
        with self.transaction() as conn:
            result = []
            times = conn.execute(
                """SELECT ref, coalesce(json_extract(meta,'$.updated'),captured_at)
                    FROM documents WHERE kind='activity' AND vault='personal'
                    AND status!='archived' AND json_type(meta,'$.activity')='object'"""
            )
            for ref in _recent_refs(times, limit):
                row = _row(conn, ref)
                state = json.loads(row["meta"])["activity"]
                point = _return_point(state)
                if point:
                    projects = _linked_projects(conn, row["ref"])
                    if point["project_ref"] not in projects:
                        point["project_ref"] = (
                            next(iter(projects)) if len(projects) == 1 else None
                        )
                url = _activity_url(
                    state["source"], state["position"], state.get("anchor")
                )
                pin = state.get("detour")
                if pin:
                    same = (
                        not pin.get("unverified")
                        and pin["source"] == state["source"]
                        and pin["revision"] == state.get("revision")
                    )
                    pin = {
                        **pin,
                        "resume_url": _activity_url(
                            state["source"], pin["replay_at"], pin["anchor"]
                        )
                        if same
                        else None,
                    }
                result.append(
                    {
                        **_result(row),
                        "source": state["source"],
                        "source_revision": state.get("revision", ""),
                        "resume_url": url,
                        "topics": study_topics.retrieve(state, state["position"]),
                        "covered_seconds": round(
                            sum(end - start for start, end in state["covered"]), 2
                        ),
                        "position": state["position"],
                        "heading": state.get("heading"),
                        "questions": study_topics.recent_questions(
                            state, state["position"]
                        ),
                        "return_point": point,
                        "question_feedback": state.get("question_feedback", {}),
                        "detour": pin,
                        "bookmarks": state["bookmarks"][-3:],
                    }
                )
            return result

    def update_question(
        self,
        ref: str,
        question_id: str,
        action: Literal["open", "resolve", "dismiss", "ignore", "resume"],
        project_ref: str | None = None,
    ) -> dict:
        """Use recent_activities IDs. Open pins a question, resolve retires it, dismiss rejects a mistaken suggestion, ignore skips once and resume records a return. Act only on learner feedback. Never grades practice."""
        with self.transaction() as conn:
            row = _row(conn, ref)
            if row["vault"] != "personal" or row["kind"] != "activity":
                raise ValueError("Choose a shared activity")
            meta = json.loads(row["meta"])
            state = meta["activity"]
            original = row["body"].removesuffix(_question_block(state))
            _question_action(state, question_id, action, project_ref=project_ref)
            if project_ref is not None and _return_point(state):
                project = _row(conn, project_ref)
                if (
                    project["kind"] != "project"
                    or project["vault"] != "personal"
                    or project["status"] == "archived"
                ):
                    raise ValueError("Choose a personal project")
                links = set(meta.get("links", []))
                # Only replace an association made through this control.
                links.discard(meta.pop("question_project_link", None))
                if project_ref not in links:
                    meta["question_project_link"] = project_ref
                meta["links"] = sorted(links | {project_ref})
            result = self._update(conn, row, original + _question_block(state), meta)
            return {
                **result,
                "return_point": _return_point(state),
                "question_feedback": state.get("question_feedback", {}),
            }

    def suggest_experiment(
        self, context: str = "", ref: str | None = None
    ) -> dict | None:
        """Create or retrieve one ten-minute experiment from two relevant sources. Pass a topic or an activity/project ref. Returns None if unmatched or suppressed. Use record_feedback with its suggestion_id."""
        from .experiments import suggest

        return suggest(self, context, ref)

    def weekly_action(
        self, suggestion_id: str, action: Literal["continue", "later", "drop"]
    ) -> dict:
        """Respond to a weekly card only on explicit choice. Continue returns a next step and optional URL. Later waits seven days. Drop silences weekly reminders for this item. Leaves notes and study grades alone."""
        with self.transaction() as conn:
            return weekly.respond(self, conn, suggestion_id, action)

    def get_briefing(self, project_ref: str | None = None, limit: int = 3) -> dict:
        """Resume work and study. When weekly is present, offer the one optional item with continue/later/drop. Never infer a commitment or open a link automatically."""
        limit = min(8, max(1, limit))
        with self.transaction() as conn:
            project = _row(conn, project_ref) if project_ref else None
            if project and project["kind"] != "project":
                raise ValueError("Choose a project reference")

            def recent(kinds):
                scope = ""
                args = list(kinds)
                if project_ref:
                    scope = """ AND ref IN (SELECT src FROM links WHERE dst=?
                              UNION SELECT dst FROM links WHERE src=?)"""
                    args.extend([project_ref, project_ref])
                rows = conn.execute(
                    "SELECT ref,title,kind,status,captured_at,substr(body,1,320) AS excerpt "
                    "FROM documents WHERE kind IN ("
                    + ",".join("?" for _ in kinds)
                    + ")"
                    " AND status NOT IN ('archived','deferred')"
                    + scope
                    + " ORDER BY captured_at DESC,ref LIMIT ?",
                    (*args, limit),
                )
                return [dict(row) for row in rows]

            result = {
                "focus": _result(project) | {"excerpt": project["body"][:500]}
                if project
                else None,
                "due": []
                if project_ref
                else [
                    dict(row)
                    for row in conn.execute(
                        """SELECT ref,title,kind,status FROM documents
                    WHERE vault='personal' AND status='deferred'
                      AND julianday(json_extract(meta,'$.until'))<=julianday(?)
                    ORDER BY julianday(json_extract(meta,'$.until')),ref LIMIT ?""",
                        (now().isoformat(), limit),
                    )
                ],
                "work": recent(
                    ("task", "project", "goal", "problem", "blocker", "next_action")
                ),
                "decisions": recent(("decision", "progress", "discussion")),
                "curiosities": recent(("interest", "resource", "question")),
                "weekly": weekly.offer(self, conn, project),
            }
        from .experiments import suggest

        # A briefing should offer one action. Unshown experiments remain
        # eligible next time without consuming their own cooldown.
        result["experiment"] = (
            None if result["weekly"] else suggest(self, ref=project_ref, proactive=True)
        )
        result["suggestions"] = (
            []
            if result["experiment"] or result["weekly"]
            else self.suggest_connections(ref=project_ref, limit=limit)
        )
        if not project_ref:
            result["study"] = BrainService(self.root, self.db_path).get_study_agenda(
                limit=limit
            )
        return result

    def reindex_memories(self) -> dict:
        """Reconcile managed memories and configured legacy notes. Never modifies legacy originals."""
        with self.transaction(rebuild=True) as conn:
            warning = retrieval.flush(conn)
            return {
                "documents": conn.execute("SELECT count(*) FROM documents").fetchone()[
                    0
                ],
                "warnings": self.warnings + ([warning] if warning else []),
            }

    def _create(
        self, conn, body, kind, title, origin, retry_key, links, evidence, **fields
    ):
        if not body.strip():
            raise ValueError("Provide text or a URL")
        key = _capture_key(retry_key)
        ref = "personal:" + key
        if digest(ref) in self.prefs["excluded"]:
            raise ValueError("Forgotten retry key")
        existing = conn.execute(
            "SELECT * FROM documents WHERE ref=?", (ref,)
        ).fetchone()
        if existing:
            return _result(existing)
        for link in links:
            _row(conn, link)
        for source in evidence:
            version = conn.execute(
                "SELECT version FROM content_versions WHERE ref=?", (source,)
            ).fetchone()
            if version:
                evidence[source] = version[0]
        path = inside(
            self.root,
            self.roots["personal"] / FOLDERS.get(kind, "Inbox") / (key + ".md"),
        )
        meta = dict(
            id=key,
            kind=kind,
            title=title or body.strip().splitlines()[0][:100],
            captured_at=now().isoformat(),
            origin=origin,
            status="deferred"
            if fields.get("until")
            else ("curious" if kind == "interest" else "saved"),
            links=links,
            evidence=evidence,
            **{k: v for k, v in fields.items() if v is not None},
        )
        write_markdown(path, meta, body, exclusive=True)
        self.refresh(conn, path)
        return _result(_row(conn, ref))

    def capture_deferred_task(self, body, until, retry_key, locator):
        """Write the task and briefing date together, including on disk."""
        with self.transaction() as conn:
            return self._create(
                conn,
                body,
                "task",
                None,
                "user",
                retry_key,
                [],
                {},
                locator=locator,
                until=until,
            )

    def save_lesson_task(self, exchange, **selection):
        """One reviewed local write, even if the answer or acknowledgement was lost."""
        reminder = exchange.reminder()
        if not reminder:
            raise ValueError("Choose a discussion with one explicit task for tomorrow.")
        body, until = reminder.body, reminder.until
        for field in ("reasoning", "question"):
            if selection.get(field, "").strip() not in reminder.discussion:
                raise ValueError("Select your own words before the task request.")
        key = "lesson-task:" + exchange.event
        ref = "personal:" + _capture_key(key)
        task = {"ref": ref, "title": body[:100], "body": body}
        approved = lesson.record(task, exchange, **selection)
        with self.transaction() as conn:
            self._check_observation(task, approved)
            result = self._create(
                conn,
                body,
                "task",
                task["title"],
                "user",
                key,
                [],
                {},
                locator="desktop",
                until=until,
                lesson_evidence=approved,
            )
            # An existing retry key alone cannot authorise an overwrite. An idle
            # worker may have added offsets since the original approval.
            row = _row(conn, ref)
            path = self.managed_path(ref, Path(row["path"]))
            meta = json.loads(row["meta"])
            saved = lesson.evidence(row, meta.get("lesson_evidence"))
            if (
                row["kind"] != "task"
                or row["status"] != "deferred"
                or meta.get("until") != until
                or digest(path.read_text(encoding="utf-8-sig")) != row["revision"]
                or not saved
                or lesson.revision(saved)
                != lesson.revision(lesson.evidence(task, approved))
            ):
                raise ValueError(
                    "This task changed. Check the saved task before retrying."
                )
            if "span" not in saved:
                worker.enqueue(
                    self.db_path, ref, result["revision"], operation="lesson"
                )
            return result

    def capture_memory(
        self,
        body: str,
        kind: str = "note",
        title: str | None = None,
        origin: str = "user",
        retry_key: str | None = None,
        links: list[str] | None = None,
        evidence: list[str] | None = None,
        motivation: str | None = None,
        locator: str | None = None,
        event_date: str | None = None,
        domains: list[str] | None = None,
    ) -> dict:
        """Save words or a URL. Use idea, resource, interest, quote, project or any kind.
        Keep model interpretations separate with evidence refs. Never schedules study."""
        if kind in {"activity", "transcript"}:
            raise ValueError(
                "These records are managed by Study Along. Save a resource or discussion instead."
            )
        if kind in {"suggestion", "summary", "inference"} and not evidence:
            raise ValueError("Derived memories need evidence")
        with self.transaction() as conn:
            self.verify_sources(conn, evidence or ())
            revisions = {ref: _row(conn, ref)["revision"] for ref in evidence or []}
            result = self._create(
                conn,
                body,
                kind,
                title,
                "assistant" if revisions else origin,
                retry_key,
                links or [],
                revisions,
                motivation=motivation,
                locator=locator,
                event_date=event_date,
                domains=domains,
            )
            if kind in {"idea", "project", "problem"} and not revisions:
                worker.enqueue(self.db_path, result["ref"], result["revision"])
        return result

    def publish_suggestion(self, ref, revision, body, key):
        with self.transaction() as conn:
            self.verify_sources(conn, [ref])
            row = _row(conn, ref)
            if revision != row["revision"]:
                raise ValueError("Stale source")
            return self._create(
                conn,
                body,
                "suggestion",
                "Explore " + row["title"],
                "assistant",
                "worker:" + key,
                [],
                {ref: revision},
            )

    def read_memory(self, ref: str) -> dict:
        """Open one record, its provenance, links and any approved task lesson."""
        with self.transaction() as conn:
            # Commit any invalidations even when the requested record itself
            # disappeared. Raising inside the transaction would undo the purge.
            for _ in range(2):
                related = conn.execute(
                    """SELECT ref,title,kind FROM documents WHERE ref IN
                    (SELECT src FROM links WHERE dst=? UNION SELECT dst FROM links WHERE src=?)
                    ORDER BY ref LIMIT 50""",
                    (ref, ref),
                ).fetchall()
                if not self.verify_sources(conn, [ref, *(r["ref"] for r in related)]):
                    break
            else:
                raise ValueError("The sources changed. Read the note again.")
            row = conn.execute("SELECT * FROM documents WHERE ref=?", (ref,)).fetchone()
            if row:
                return self._record(conn, row, related)
        raise KeyError("Unknown or excluded memory")

    @staticmethod
    def _record(conn, row, related):
        meta = json.loads(row["meta"])
        raw = meta.pop("lesson_evidence", None)
        meta.pop("lesson", None)
        if (
            row["vault"] == "personal"
            and row["kind"] in lesson.SUBJECTS
            and meta.get("origin") == "user"
            and (point := lesson.checkpoint(row, raw))
        ):
            meta["lesson"] = point
        return {
            **meta,
            **_result(row),
            "path": row["path"],
            "body": row["body"],
            "origin": meta.get("origin", "legacy"),
            "links": [dict(r) for r in related],
            "teaching": [
                r[0]
                for r in conn.execute(
                    "SELECT dst FROM links WHERE src=? AND dst LIKE 'concept:%'",
                    (row["ref"],),
                )
            ],
        }

    def learner_history(self, ref):
        """Expand attributed evidence locally, separate from ordinary retrieval."""
        with self.transaction() as conn:
            self.verify_sources(conn, [ref])
            row = _row(conn, ref)
            if (
                row["vault"] != "personal"
                or row["kind"] not in lesson.SUBJECTS
                or row["status"] == "archived"
            ):
                raise ValueError("Choose a personal learning subject.")
            data = lesson.evidence(row, json.loads(row["meta"]).get("lesson_evidence"))
            status = worker.lesson_status(self.db_path, row, data)
            return {
                "status": status,
                "selections": reasoning.selections(data)
                if data and status != "ready"
                else [],
                "partial": bool(data and data.get("analysis", {}).get("partial")),
                "observations": reasoning.observations(row, data) if data else [],
            }

    def lesson_tasks(self, query="", *, kind="task"):
        """A local chooser. Never consume a weekly offer or activate a task here."""
        with self.transaction() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    """SELECT ref, title, captured_at, status, json_extract(meta,'$.until') AS until_at
                   FROM documents WHERE vault='personal' AND kind=? AND status!='archived'
                   AND json_extract(meta,'$.origin')='user'
                   AND (instr(lower(title),lower(?)) OR instr(lower(body),lower(?)))
                   ORDER BY CASE WHEN status='deferred' AND julianday(json_extract(meta,'$.until'))<=julianday(?)
                   THEN 0 ELSE 1 END, captured_at DESC, ref LIMIT 50""",
                    (kind, query, query, now().isoformat()),
                )
            ]

    def context_current(self, revisions):
        """Revalidate only the sources of a retained discussion, including dependencies."""
        if not revisions:
            return True
        with self.transaction() as conn:
            self.verify_sources(conn, revisions)
            return all(
                conn.execute(
                    "SELECT 1 FROM documents WHERE ref=? AND revision=?",
                    (ref, revision),
                ).fetchone()
                for ref, revision in revisions.items()
            )

    def pause_observations(self, paused):
        """Persistent opt-out for this vault. Existing notes and study grades stay."""
        with self.transaction():
            self.prefs["observations_paused"] = paused
            self.withdraw_context()

    def _check_observation(self, row, raw):
        if self.prefs.get("observations_paused"):
            raise ValueError("Discussion memory is paused.")
        data = lesson.evidence(row, raw)
        if (
            not data
            or lesson.revision(data) in self.prefs.get("withdrawn", [])
            or digest(row["ref"] + ":" + data["turn"])
            in self.prefs.get("retired_turns", [])
        ):
            raise ValueError(
                "This selection has been withdrawn. Submit a new explanation."
            )

    def _withdraw_observation(self, row, data):
        if data:
            self.retire_evidence(row["ref"], data)
        worker.retire_source(self.db_path, row["ref"])
        self.withdraw_context(row["ref"])

    def edit_lesson(self, ref, revision, action, *, exchange=None, **selection):
        """Only explicit selections from the desktop's submitted exchange."""
        with self.transaction() as conn:
            self.verify_sources(conn, [ref])
            row = _row(conn, ref)
            if (
                row["revision"] != revision
                or row["kind"] not in lesson.SUBJECTS
                or row["vault"] != "personal"
                or row["status"] == "archived"
            ):
                raise ValueError("The task changed. Select it again.")
            meta = json.loads(row["meta"])
            if meta.get("origin") != "user" or meta.get("evidence"):
                raise ValueError("Choose your own note.")
            previous = lesson.evidence(row, meta.get("lesson_evidence"))
            if action in ("save", "correct", "append", "reconsider") and exchange:
                if action == "correct" and not previous:
                    raise ValueError("No previous explanation to correct.")
                raw = lesson.record(
                    row, exchange, corrected=action == "correct", **selection
                )
                if action in ("append", "reconsider"):
                    if not previous:
                        raise ValueError("Choose a subject with a prior explanation.")
                    raw = lesson.append(
                        previous, raw, reconsider=action == "reconsider"
                    )
                self._check_observation(row, raw)
                if previous and lesson.revision(previous) == lesson.revision(
                    lesson.evidence(row, raw)
                ):
                    if "span" not in previous:
                        worker.enqueue(self.db_path, ref, revision, operation="lesson")
                    return _result(row)
                meta["lesson_evidence"] = raw
            elif (
                action in ("resolve", "forget_question", "forget_feedback") and previous
            ):
                if action == "resolve" and previous.get("resolved"):
                    return _result(row)
                if action == "forget_question" and not lesson.has(previous, "question"):
                    raise ValueError("There is no saved question.")
                if action == "forget_feedback" and not lesson.has(previous, "feedback"):
                    raise ValueError("There is no saved feedback.")
                meta["lesson_evidence"] = lesson.withdraw(previous.copy(), action)
            elif action == "remove":
                meta.pop("lesson_evidence", None)
            else:
                raise ValueError("Choose an available lesson action.")
            if digest(Path(row["path"]).read_text(encoding="utf-8-sig")) != revision:
                raise ValueError("The task changed. Select it again.")
            if previous:
                self._withdraw_observation(row, previous)
            result = self._update(conn, row, row["body"], meta)
            if action != "remove":
                worker.enqueue(
                    self.db_path, ref, result["revision"], operation="lesson"
                )
            return result

    def prepare_lesson(self, ref, revision, check):
        """Analyse outside the writer lock. Revalidate the source and lease before publishing."""
        with self.transaction() as conn:
            self.verify_sources(conn, [ref])
            row = _row(conn, ref)
            if (
                row["revision"] != revision
                or row["kind"] not in lesson.SUBJECTS
                or row["vault"] != "personal"
                or row["status"] == "archived"
            ):
                return False
            meta = json.loads(row["meta"])
            if meta.get("origin") != "user" or meta.get("evidence"):
                return False
            if self.prefs.get("observations_paused"):
                raise worker.Preempted
            data = lesson.evidence(row, meta.get("lesson_evidence"))
            if not data:
                return False
        # A foreground edit or deletion may finish while this job is working.
        if data.get("events"):
            data["analysis"] = reasoning.consolidate(data, check)
        meta["lesson_evidence"] = lesson.consolidate(row, data)
        check()
        with self.transaction() as conn:
            self.verify_sources(conn, [ref])
            if self.prefs.get("observations_paused"):
                raise worker.Preempted
            row = _row(conn, ref)
            if row["revision"] != revision:
                return False
            check()
            self._update(conn, row, row["body"], meta, preserve_time=True)
            return True

    def recall(
        self,
        query: str = "",
        limit: int = 8,
        kind: str | None = None,
        vault: str | None = None,
        offset: int = 0,
        since: str | None = None,
        until: str | None = None,
        status: str | None = None,
    ) -> dict:
        """Search meaning, text and links. Empty query browses recent notes. Dates use ISO 8601."""
        with self.transaction() as conn:
            for _ in range(2):
                response = retrieval.search(
                    conn,
                    query,
                    limit=max(1, min(30, limit)),
                    kind=kind,
                    vault=vault,
                    offset=max(0, offset),
                    since=since,
                    until=until,
                    status=status,
                )
                if not self.verify_sources(
                    conn, (h["ref"] for h in response["results"])
                ):
                    break
            else:
                raise ValueError("The sources changed. Search again.")
            response.setdefault("warnings", []).extend(self.warnings)
            for hit in response["results"]:
                row = _row(conn, hit["ref"])
                hit["revision"] = row["revision"]
                meta = json.loads(row["meta"])
                hit["origin"] = meta.get("origin", "legacy")
                if meta.get("motivation"):
                    hit["motivation"] = str(meta["motivation"])[:300]
            return response

    def _update(self, conn, row, body, meta, *, preserve_time=False):
        path = self.managed_path(row["ref"], Path(row["path"]))
        if digest(path.read_text(encoding="utf-8-sig")) != row["revision"]:
            raise ValueError("Source changed on disk, refresh before editing")
        if not preserve_time:  # Idle compaction is not a new visit.
            meta["updated"] = now().isoformat()
        write_markdown(path, meta, body)
        self.refresh(conn, path, external=False)
        self.invalidate(conn)
        return _result(_row(conn, row["ref"]))

    def revise_memory(
        self,
        ref: str,
        action: Literal[
            "correct", "link", "defer", "archive", "resume", "forget", "exclude"
        ],
        body: str | None = None,
        title: str | None = None,
        links: list[str] | None = None,
        until: str | None = None,
        revision: str | None = None,
    ) -> dict:
        """Edit a managed record or exclude a legacy reference. Forget deletes the managed note.
        A correction replaces its text. Supply revision for optimistic concurrency."""
        with self.transaction() as conn:
            self.verify_sources(conn, [ref])
            row = _row(conn, ref)
            if revision and row["revision"] != revision:
                raise ValueError("Revision changed")
            personal = row["vault"] == "personal"
            if action == ("forget" if personal else "exclude"):
                if personal and row["kind"] == "activity":
                    for child in conn.execute(
                        """SELECT ref FROM documents WHERE kind='transcript'
                        AND vault='personal' AND json_extract(meta,'$.activity_parent')=?""",
                        (ref,),
                    ).fetchall():
                        self.drop(conn, child["ref"], erase=True)
                self.drop(conn, ref, erase=True)
                self.invalidate(conn)
                return {"removed": True, "original_retained": not personal}
            if not personal or action in ("forget", "exclude"):
                raise ValueError(
                    "Legacy originals are read-only. Use exclude on legacy and forget on personal records"
                )
            meta = json.loads(row["meta"])
            content = row["body"]
            if action == "correct":
                if not body or not body.strip():
                    raise ValueError("Provide corrected text")
                if row["kind"] in ("activity", "transcript"):
                    raise ValueError(
                        "Use the activity controls to change shared material."
                    )
                self._withdraw_observation(
                    row, lesson.evidence(row, meta.pop("lesson_evidence", None))
                )
                content = body
                meta["title"] = title or body.strip().splitlines()[0][:100]
                meta["corrected_at"] = now().isoformat()
            elif action == "link":
                for target in links or []:
                    _row(conn, target)
                meta["links"] = sorted(set(meta.get("links", [])) | set(links or []))
            else:
                meta["status"] = {
                    "archive": "archived",
                    "defer": "deferred",
                    "resume": "saved",
                }[action]
                meta["until"] = None
                if action == "defer" and until:
                    date = datetime.fromisoformat(until)
                    if date.tzinfo is None:
                        raise ValueError("Deferral requires a timezone-aware date")
                    meta["until"] = date.astimezone(UTC).isoformat()
            result = self._update(conn, row, content, meta)
            if action in ("resume", "correct") and result["kind"] in {
                "idea",
                "project",
                "problem",
            }:
                worker.enqueue(self.db_path, ref, result["revision"])
        return result

    def start_learning(
        self, ref: str, concept_id: Id, title: str, revision: str | None = None
    ) -> dict:
        """On an explicit choice to study, activate a teaching concept without grading it."""
        with self.transaction() as conn:
            row = _row(conn, ref)
            if revision and row["revision"] != revision:
                raise ValueError("The selected source changed. Review it again.")
            meta = json.loads(row["meta"])
            data = lesson.evidence(row, meta.get("lesson_evidence"))
            if (
                row["vault"] != "personal"
                or (row["kind"] == "note" and not data)
                or row["kind"]
                not in (
                    "activity",
                    "interest",
                    "resource",
                    "question",
                    "task",
                    "note",
                )
            ):
                raise ValueError(
                    "Choose a saved personal interest, question, resource or task"
                )
            lesson_source = row["kind"] == "task" or data is not None
            if lesson_source and row["status"] == "archived":
                raise ValueError("Restore the subject before studying it.")
            if lesson_source:
                path = self.managed_path(ref, Path(row["path"]))
                if digest(path.read_text(encoding="utf-8-sig")) != row["revision"]:
                    raise ValueError("The chosen task changed. Select it again.")
            teacher = BrainService(self.root, self.db_path)
            try:
                existing = teacher.read_note(concept_id)
            except ValueError:
                existing = None
            link = "concept:" + concept_id
            if (
                existing
                and lesson_source
                and link in meta["links"]
                and existing["frontmatter"]["relevance"] == "active"
            ):
                return {"memory": _result(row), "concept": existing["frontmatter"]}
            if existing:
                title = existing["frontmatter"]["title"]
            concept = teacher.upsert_concept(concept_id, title, relevance="active")
            if row["kind"] not in ("task", "note"):
                meta["status"] = "studying"
            meta["links"] = sorted(set(meta["links"]) | {link})
            saved = self._update(conn, row, row["body"], meta)
            if data and "span" not in data:
                worker.enqueue(self.db_path, ref, saved["revision"], operation="lesson")
            return {"memory": saved, "concept": concept}

    def record_feedback(
        self,
        suggestion_id: str,
        action: Literal["accepted", "dismissed", "snoozed", "pause", "resume"],
        until: str | None = None,
    ) -> dict:
        """Control contextual suggestions. For snooze give an ISO timestamp including timezone."""
        with self.transaction():
            if action in ("pause", "resume"):
                self.prefs["paused"] = action == "pause"
            else:
                if action == "snoozed" and (
                    not until or datetime.fromisoformat(until).tzinfo is None
                ):
                    raise ValueError("Snoozing requires a timezone-aware date")
                self.prefs["feedback"][digest(suggestion_id)] = {
                    "action": action,
                    "until": until,
                }
            self.save_preferences(self.prefs)
            return {"action": action}

    def suggest_connections(
        self, context: str = "", ref: str | None = None, limit: int = 3
    ) -> list[dict]:
        """Find evidence for a current project or browse pending suggestions. Authorise no external actions."""
        with self.transaction() as conn:
            if self.prefs["paused"]:
                return []
            current = _row(conn, ref) if ref else None
            query = context or (current["title"] if current else "")
            found = retrieval.search(
                conn, query, limit=30, kind=None if query else "suggestion"
            )
            candidates = [hit["ref"] for hit in found["results"]]
            if ref:
                direct = [
                    r[0]
                    for r in conn.execute(
                        """SELECT src FROM links WHERE dst=?
                    UNION SELECT dst FROM links WHERE src=?""",
                        (ref, ref),
                    )
                ]
                candidates = list(dict.fromkeys(direct + candidates))
            if self.verify_sources(conn, candidates):
                return []
            out = []
            for other in candidates:
                if other == ref:
                    continue
                row = conn.execute(
                    "SELECT * FROM documents WHERE ref=?", (other,)
                ).fetchone()
                if not row or row["status"] == "archived":
                    continue
                if conn.execute(
                    """SELECT 1 FROM evidence e JOIN documents d ON e.dst=d.ref
                    WHERE e.src=? AND (d.status='archived' OR (d.status='deferred' AND
                    COALESCE(json_extract(d.meta,'$.until'),'9999')>?)) LIMIT 1""",
                    (other, now().isoformat()),
                ).fetchone():
                    continue
                meta = json.loads(row["meta"])
                if meta.get("experiment_id"):
                    continue
                until = meta.get("until")
                if row["status"] == "deferred" and (
                    not until or until > now().isoformat()
                ):
                    continue
                key = digest(json.dumps([ref, other]))
                feedback = self.prefs["feedback"].get(digest(key))
                if feedback and (
                    feedback["action"] != "snoozed"
                    or datetime.fromisoformat(feedback["until"]) > now()
                ):
                    continue
                goal = current["title"] if current else context
                out.append(
                    {
                        "suggestion_id": key,
                        "ref": other,
                        "context_ref": ref,
                        "title": row["title"],
                        "evidence": row["body"][:320],
                        "why": "Linked note"
                        if ref and other in direct
                        else "Retrieved for " + (goal or "review"),
                        "experiment": row["body"][:600]
                        if row["kind"] == "suggestion"
                        else f"Sketch one version of {goal} using {row['title']}. Compare it with the original and record what improved.",
                    }
                )
                if len(out) >= max(1, min(limit, 10)):
                    break
            if out:
                # Remember recent delivery without copying excerpts into the log.
                recent = self.prefs.setdefault("shown", [])
                recent.extend(
                    {
                        "id": item["suggestion_id"],
                        "at": now().isoformat(),
                        "reason": "context" if ref or context else "pending",
                    }
                    for item in out
                )
                self.prefs["shown"] = recent[-100:]
                self.save_preferences(self.prefs)
            return out
