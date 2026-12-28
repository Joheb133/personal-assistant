# Vault and retrieval

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20knowledge%22)

See [memory consolidation](memory.md) for what becomes durable and [teaching](learning.md) for the existing concept and review schema. Verify retrieval with [§§6.1–6.2](testing.md#61-first-usable-release-phases-13) and filename changes with [§6.8](memory.md#68-continuity-and-migration-tests).

## 2.1 Storage and compatibility

- Repository — `<checkout>`. Primary vault — `~/Documents/learning-vault` via `AI_TEACHER_VAULT_PATH`. Index — `data/brain.db` via `AI_TEACHER_DB_PATH`.
- Use one writable vault. Preserve `_profile/`, `concepts/`, `sources/`, `sessions/` and `reviews/`. Add shallow folders as needed for inbox, personal notes, learning interests, ideas, projects, knowledge, media, life, journal, attachments and assistant observations. Use links for overlapping topics. Folder names are a browsing aid.
- Markdown with YAML frontmatter is authoritative for notes, history, relationships, feedback and exclusions. Write atomically. Keep caches and embeddings outside the vault. Rebuilding indexes must preserve user decisions and teaching history.
- Index configured legacy roots such as `~/Documents/legacy-vault` in place. Accept plain Markdown without frontmatter. Qualify references by vault and stable ID or relative path. Never write into a legacy root. Bringing a note forward creates a linked copy in the primary vault on request.
- Treat imported content as evidence only. Keep indexing local by default. Sending private material to an external processing service requires an authorised configuration.

## 2.2 Capture and provenance

Each new memory has a stable ID, title, capture time, origin and body. Record the original event date separately when known. Optional fields include kind, motivation, status, domains, source locator and typed links. Accept arbitrary subjects and unclassified notes. A single capture may support several uses without duplicating the original.

Example of a proposed learning interest:

```markdown
---
id: interest-searle
type: interest
title: John Searle, AI and the human mind
captured_at: 2026-12-26T18:00:00Z
origin: user
status: curious
domains: [ai, philosophy-of-mind]
---

I want to learn about John Searle at some point because I'm interested in AI and the human mind.
```

- Preserve supplied words and source locations. Label summaries, observed patterns, inferences and suggestions separately. Derived entries link to their evidence and record when they were produced. Never attribute a generated interpretation to the user.
- Retain useful outcomes of conversations, including changes of mind and unresolved questions. The assistant can only learn from interactions supplied by a client or connected source. A running MCP server alone cannot observe other conversations.
- Corrections supersede outdated claims. Forgetting removes the requested writable content and invalidates dependent summaries, links and indexes. For read-only originals, persist an exclusion so reindexing does not restore them. Explain what remains at the source.
- Ideas can stay dormant indefinitely. A project links back to its originating idea. A learning interest or saved resource stays outside the study agenda until the user chooses to study it. At that point link it to teaching concepts or sources. Only verified reviews change mastery.

## 2.3 Retrieval and resurfacing

Combine full-text search, semantic similarity, linked notes, dates and personal context. Rank and deduplicate candidates, then read the underlying passages before answering. Return a source reference and supporting excerpt. Present alternatives when ambiguous and acknowledge missing evidence. If embeddings are unavailable, continue with lexical and link search and report the limitation.

Use the same retrieval path for contextual suggestions. A new skill, approaching date or recurring theme can make an old idea relevant. Record what was shown, why, and any response. Suppress dismissed suggestions and respect snooze dates. Keep these records separate from FSRS reviews.

### Standalone read-only previews

The [memory adapter](../../brain/agent_memory.py) requires a trusted [standalone grant](permissions.md#standalone-adapter-contract) and an explicit selection of up to 12 known managed records in one owner's vault. No client enables it automatically. Bind the selection to the live scope using its object ID and revision. Each note has one approved body range of up to 600 characters. A checkpoint permits activity facts only. Keep qualified references local. A passage read needs its own permission for that reference and a handle issued by the broker for the same turn and audience.

Pin file identity at explicit selection. On Windows this requires a readable per-file update sequence number. If unavailable, decline the lookup and leave filesystem settings unchanged. Check exclusions before reading each note, including during a batch and after opening a file. A change to the exclusion policy invalidates the batch even when its timestamps stay unchanged. Verify the complete Markdown revision locally, with a 256 KiB limit per file. Withdraw the continuation when live authority, source identity or exclusions change.

An open writable mapping can change content while file metadata stays unchanged. Before each disclosure, check exclusions, verify the content revision of each selected record used in the approved results and check exclusions again. Include earlier results in the replay and candidates that affected ranking. Keep discovery and streaming polls free of content reads. This is a point-in-time verification. A subsequent change cannot recall evidence already sent.

Treat the title as a separate field even when generated from the first line. To share only a selected passage, omit title permission. Search only permitted titles and selected passages, returning at most three matches and 180 characters per excerpt. Recent lookup orders up to five selected checkpoints by their last update. The date field is the capture date. Keep paths, links, source URLs, discussion history, transcripts and derived notes out of the projection.

Mask links, including multiline destinations and reference definitions, and qualified references before clipping a passage. Withhold the whole line for an ambiguous path or filename, even if the selected range excludes the extension. This can hide prose that resembles a filename. Preserve ordinary fractions and decimals such as `3/4` and `12.5`. Omit a number cut by a selection boundary. A passage can show a redaction label. Keep that label out of the search index and excerpts.

Check titles derived from a note against the original line before projecting only the permitted title prefix. A filename extension may fall beyond the stored title. Withhold checkpoint titles at the browser's 220 UTF-16 unit limit because the remainder is unavailable for inspection. Keep other approved checkpoint fields usable.

For search the [service](../../brain/memory.py) builds a temporary in-memory SQLite index over local references and permitted text. Search uses lexical retrieval without embeddings. Recent previews rank only local references and update times, with no index. Ordinary library transactions can scan other roots, reconcile persistent indexes and remove obsolete experiments. Previews skip that maintenance and all suggestion, activity and grading updates. The [offline checks](../../tests/test_agent_memory.py) compare service and MCP facts on a disposable vault.

Previews, the service and MCP order checkpoints by the instant of the last update, falling back to capture time when the update is absent. Compare timezone-aware ISO timestamps newest first and break ties by ascending local reference. The library sorts invalid or unzoned times last. A standalone preview requires valid timestamps with offsets.

## 2.4 Personal assistant MCP operations

These additive operations leave the v1 teaching tools intact.

| Operation | Contract |
| --- | --- |
| `capture_memory` | Accept free text or a link, provenance, optional metadata and a retry key. Return a stable reference. A retry returns the original result. |
| `recall` | Accept a natural-language query and optional vault, kind, date, status and result limits. Return ranked references, excerpts and match reasons. Support browsing saved interests without a query. |
| `read_memory` | Resolve a qualified reference to original content, provenance, linked records and separately labelled interpretations. A selected personal task, interest or note can include an attributed [lesson checkpoint](memory.md#returning-to-a-lesson). |
| `revise_memory` | Correct, link, defer, archive, forget or exclude a record according to its origin and write permissions. |
| `suggest_connections` | Return relevant memories and possible developments for the current context with evidence and a reason to revisit each. |
| `recent_activities` | Return the last position, question, feedback counters and any pinned detour with source links where available. |
| `update_question` | Apply explicit open, resolve, dismiss, ignore or resume feedback to a question ID on an activity. Support an optional project reference. |
| `suggest_experiment` | Given an optional topic or reference, return one ten-minute experiment with two source excerpts, rationale, follow-up and feedback ID, or no match. |
| `record_feedback` | Persist accepted, dismissed or snoozed suggestions and apply them to subsequent recommendations. |
| `get_briefing` | Collect work, decisions, interests, suggestions and study needs. Scope to a project by qualified reference. |
| `weekly_action` | Apply an explicit continue, later or drop choice to the current weekly suggestion. Retain the original record and grades. |
| `return_study_answer` | Return an answer, source and uncertainty to a live, reviewed handoff by one-time code. The learner decides whether to persist it. |
| `start_learning` | Link a chosen interest, resource, question, activity or task to an active concept. Preserve demonstrated mastery, existing reviews and any task reminder. |
| `reindex_memories` | Rebuild the memory and retrieval index independently from the teaching index. |

## 2.6 Retrieval at scale

Split long sources into passages with stable locators. Track content hashes, embedding model revision and chunking version. On edits, recompute affected passages and links only. Remove stale entries on deletion or exclusion. Reconcile missed changes after restart. A model change requires a compatible vector index before semantic search resumes. Never mix incompatible vectors.

Retrieve candidates locally, merge and rank matches, then fetch the smallest supporting passages. Expand to original sources on demand. Bound result count and bytes, paginate broad queries and avoid scanning every file on each interactive request. Keep keyword search available during index rebuilds. Treat generated summaries as navigation aids and verify claims against the source.

## 2.23 Readable managed notes

Give new personal notes descriptive filenames such as `Learn KV caching.md`. Keep the immutable ID in frontmatter and resolve references through it. Support existing ID filenames and manual renames. Sanitise Windows filenames, handle reserved names, length and case-insensitive collisions, and use a short stable suffix only when needed. Never identify records by title alone. Reject ambiguous duplicate IDs without overwriting either file.

A fresh primary vault is acceptable for initial delivery. Keep stable IDs and support both layouts across capture, lookup, retries, edits, workers, deletion and reindexing. Bulk renaming is a separate, optional feature. If offered, start with an explicit dry run showing proposed paths, affected Obsidian links and conflicts. Require approval and a recoverable backup before migration. Preserve user edits, stable references, source links, due dates, exclusions and teaching records. Verify results after rebuilding indexes and support rollback after interruption. Never rename legacy sources or silently reorganise unrelated vault folders.
