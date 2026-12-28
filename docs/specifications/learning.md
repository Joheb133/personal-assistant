# Teaching and assessment

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20learning%22)

Use [conversational pacing](conversation.md#215-conversational-pacing) for quick questions. Keep learning observations separate from assessed practice. Verify the [core scenarios](testing.md#61-first-usable-release-phases-13) and [Study Along cases](study.md#63-shared-activity-acceptance-tests).

## 3. Teaching module and existing Obsidian schema

The teacher distinguishes required knowledge from demonstrated mastery. Use the probe → plan → teach → cold practice loop for structured lessons. For exploratory discussion, challenge reasoning, consider alternatives and retain open questions without automatically grading the user.

### 3.1 Profile Notes (`learning-vault/_profile/`)
- **`learner.md`**: Your learning style (visual chunking, mental models, skeptical pushback, no spoon-feeding), active goals (e.g., Irish driving theory before Jan 7, 5-hour learning video, work/vibe-coding projects), and interests.
- **`pedagogy.md`**: Tutor rules for structured lessons, subject to the current request and no-question setting in [§2.15](conversation.md#215-conversational-pacing).
  - **Probe** before explaining (find the exact edge of understanding).
  - **Plan** prerequisite and source-requirement gaps using the vault graph.
  - **Teach** one micro-step at a time; require raw reasoning before advancing.
  - **Practice** cold recall without naming the concept first.
  - Log concrete `gaps` and `strengths` (observational memory) after every review.

#### Guided practice in Study Along

The learner can request an ungraded exercise from the current lesson summary or a visible question without linking a topic. Share only the selected evidence, location and, on feedback, the exercise and learner's attempt. If there is no usable material, ask for a question first. Never issue a review receipt or update the agenda on this path. A graded review requires the explicit route below.

The learner can request one exercise for a saved question on the current lesson. Offer concepts linked to that activity and requirements from active teaching sources with the same source identity. Follow weak prerequisites first. Preview the selected topic, current mastery, relevant gaps and strengths, target, evidence and explanation depth when available. Skip missing, archived and cyclic routes that have no ready topic. Adding a topic requires an explicit choice.

Use the previewed teaching context for a fresh problem. For a prerequisite, hold back the harder question and its requirements until the learner has attempted the problem. Check the learner's own reasoning and connect the feedback to the lesson. Previous assistant replies and feedback cannot establish what the learner understands.

Only the learner can confirm a review after an attempt and completed feedback. Require a recall rating, a mastery estimate and one concrete gap or strength. Label the generated problem and learner reasoning separately in the review. Submit one immutable assessment through `record_review` and reuse its review ID on retry. Do not copy model feedback into the learning record. Unconfirmed drafts expire with the session. Ordinary dialogue, viewing, seeking, skipping and adding a topic leave mastery and scheduling unchanged.

### 3.2 Concept Note (`learning-vault/concepts/<id>.md`)
```yaml
---
id: working-memory-chunking
type: concept
title: Working Memory & Chunking
domains: [learning, cognitive-science]
relevance: active             # active | interest | maintenance | archive
priority: high                # high | medium | low
prerequisites: [working-memory]
mastery: 2                    # 0..5 rubric below
fsrs:
  card_id: 1735232400000      # Full FSRS card state persisted for lossless rebuild
  state: review               # learning | review | relearning (or new before first review)
  step: null
  due: 2026-12-29T00:00:00Z
  stability: 2.4
  difficulty: 5.1
  last_review: 2026-12-26T17:00:00Z
  reps: 2
  lapses: 0
gaps:
  - "Conflates schema chunking with rote compression"
strengths:
  - "Connects visual imagery to single-slot working-memory chunks"
updated: 2026-12-26T17:00:00Z
---
```

### 3.3 Source Note (`learning-vault/sources/<id>.md`)
Models *what you need to know* with provenance—works uniformly for vibe-coding PRs/MRs, course modules, videos, and books:
```yaml
---
id: video-learning-5hr
type: source
kind: video                   # pull_request | course_module | video | book | article
title: 5-Hour Deep Dive on Learning
domains: [learning]
relevance: active             # active | interest | maintenance | archive
priority: high                # high | medium | low
url: ""
requires:
  - concept: working-memory-chunking
    target_mastery: 4
    evidence: "00:20:00 — single-chunk mental imagery"
updated: 2026-12-26T17:00:00Z
---
```

### 3.4 Append-Only Review Record (`learning-vault/reviews/<YYYY-MM>/<review_id>.md`)
Every `record_review` call writes an immutable Markdown record keyed by `review_id` (UUID or caller-supplied idempotency key):
```yaml
---
review_id: rev-20261226-170500-abc123
type: review
concept_id: working-memory-chunking
timestamp: 2026-12-26T17:05:00Z
rating: 3                     # FSRS: 1=Again, 2=Hard, 3=Good, 4=Easy
mastery_before: 1
mastery_after: 2
new_gaps:
  - "Conflates schema chunking with rote compression"
resolved_gaps: []
---

## Observed Reasoning
User explained working memory as ~4 slots via visual imagery, but equated chunking with memorizing lists rather than compressed schemas.
```
- **Idempotency:** If `record_review` is called again with an existing `review_id`, the Brain returns the stored result without re-running FSRS or mutating the concept.

### 3.5 Mastery Rubric (`0–5`)
| Score | Meaning |
| :---: | :--- |
| **0** | Unseen / queued to learn |
| **1** | Exposed — recognizes terms, cannot explain |
| **2** | Shaky — partial intuition, active misconceptions (`gaps`) |
| **3** | Functional — can explain in own words with light prompting |
| **4** | Solid — applies accurately in unfamiliar scenarios |
| **5** | Cold mastery — can teach, critique, and connect cross-domain |

---

## 4. Teaching index in SQLite & Proactive Agenda (`brain/`)

### 4.1 SQLite Schema (`data/brain.db`)
- **`notes`**: Indexed metadata for `concept`, `source`, and `session` notes (`id`, `path`, `type`, `kind`, `title`, `domains_json`, `relevance`, `priority`, `mastery`, `fsrs_state`, `due_at`, `stability`, `difficulty`, `body`, `frontmatter_json`, `mtime`).
- **`notes_fts`**: SQLite **FTS5** full-text index over `title`, `domains`, `gaps`, and `body`.
- **`edges`**: Directed graph (`from_id`, `to_id`, `kind` ∈ `prerequisite | wikilink | requires`).
- **`requirements`**: Normalized rows from `source.requires` (`source_id`, `concept_id`, `target_mastery`, `evidence`).
- **`reviews`**: Indexed view of `learning-vault/reviews/` (`review_id` PRIMARY KEY, `concept_id`, `timestamp`, `rating`, `mastery_before`, `mastery_after`, `reasoning`, `path`).
- **Sync guarantee**: Fast `mtime` + deleted-file reconciliation before queries syncs manual Obsidian edits automatically. Every write updates Markdown atomically first, then updates SQLite.

### 4.2 Proactive Study Agenda (`get_study_agenda`)
Ranks candidate concepts transparently with a `reason` list explaining why each item surfaced:
1. **Prerequisite readiness:** If a concept has a prerequisite with `mastery < 2`, deprioritize the advanced concept and surface the weak prerequisite first.
2. **Overdue FSRS reviews:** Concepts with `due <= now` get top urgency weight so mastered material doesn't decay.
3. **Requirement gap (`target_mastery - mastery`):** Concepts required by an `active` source (e.g., a PR you vibe-coded or an active course/exam) where `mastery < target_mastery` get a strong boost, returning the `source_id` and `evidence`.
4. **Relevance, priority, and active `gaps`:** `active` > `interest` > `maintenance` (`archive` excluded by default); unresolved `gaps` boost priority.

---

## 5. Existing teaching tool contract (MCP v1)

Exposed by `brain/mcp_server.py` (Python + `mcp` / `FastMCP`, stdio transport) wrapping `BrainService`:

| Tool | Purpose |
| :--- | :--- |
| `get_learner_context()` | Returns `_profile/learner.md`, `_profile/pedagogy.md`, and a compact dashboard (due count, unmet source requirements, weak `active` topics, recent sessions). |
| `get_study_agenda(limit=5, domain=None, source_id=None)` | Proactive planner returning top ranked concepts to review, repair, or learn next—including unmet `target_mastery` gaps, prerequisite readiness, active `gaps`, and clear reasons. |
| `search_vault(query, domain=None, type=None, limit=8)` | FTS5 search returning matching notes, snippets, mastery/FSRS metadata, and linked neighbors. |
| `read_note(id)` | Reads full Markdown + YAML + graph neighborhood (`prerequisites`, `unlocks`, `required_by_sources`, recent reviews). |
| `upsert_concept(id, title, body, domains, relevance, priority, prerequisites, gaps, strengths)` | Creates or updates a concept note in `concepts/`, preserving existing `fsrs` state and `mastery` unless new. |
| `upsert_source(id, kind, title, body, domains, relevance, priority, url, requires)` | Creates or updates a source note in `sources/` (PR, course module, video, book) with `requires: [{concept, target_mastery, evidence}]`. Auto-stubs any referenced missing concepts at `mastery: 0` if requested. |
| `record_review(concept_id, rating, mastery, reasoning_note, review_id=None, new_gaps=None, resolved_gaps=None, new_strengths=None, resolved_strengths=None)` | Idempotent review write: runs `py-fsrs`, updates concept snapshot (`mastery`, `fsrs`, `gaps`), writes append-only record to `reviews/`, and updates SQLite. |
| `log_session(topic, summary, concepts_touched)` | Writes a concise session log to `sessions/`. |
| `reindex_vault()` | Full clean rebuild of `data/brain.db` from the Obsidian vault. |
