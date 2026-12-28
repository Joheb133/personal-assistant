"""The declared operations. Each client sees only its own routes.

Registration describes a supported path, never a permission. Discovery uses
the current client checks or the pilot broker's live grant. Only MCP services
are registered with FastMCP. Only pilot entries have native function schemas.
"""

from collections.abc import Callable
from typing import Literal

from .handoff import return_study_answer
from .memory import MemoryService
from .operations import (
    Arguments,
    Kind,
    Operation,
    Processes,
    Read,
    Recent,
    Record,
    Search,
    action,
    control,
    pilot,
    service,
)
from .service import BrainService

DESKTOP = ("desktop",)
STUDY = ("study",)
RECORD = "ref title kind status revision captured_at"
READ = RECORD + " path body origin links teaching"
WEEKLY = "action ref title until next_step resume_url"
EXPERIMENT = "suggestion_id ref title experiment why follow_up minutes sources"
BRIEFING = "focus due work decisions curiosities weekly experiment suggestions study"

ACTIONS = (
    action(
        "help", "See current options", "What can you do right now?",
        "this client", "show local help", "current session checks", all=(bool, False),
    ),
    action(
        "capture_memory", "Save a note", "Save that we meet on Fridays",
        "personal notes", "write attributed note and possibly queue a suggestion",
        "read back saved words and kind", fields=RECORD, needs=("vault",), brief=True,
        approval="explicit capture, confirm offers and model proposals",
        proposal='body (copy only the words the user explicitly wants saved, not the discussion question, command or surrounding context), kind (idea, interest, note, task, project, problem, quote, decision). Include "when":"tomorrow" ONLY for a task explicitly requested for tomorrow. Otherwise omit when.',
        body=(str, ...), kind=(Kind, "note"), offer=(bool, False),
        locator=(str | None, None), shared=(bool, False),
    ),
    action(
        "recall", "Search notes", "Find my notes about growth",
        "configured library", "read excerpts and select first match", "ranked results and current record",
        fields="results semantic warnings", needs=("vault",), brief=True, proposal="query (topic to search for in notes)",
        query=(str, ...), kind=(Kind | None, None),
    ),
    action(
        "get_briefing", "Review work and study", "Give me a briefing",
        "library and agenda", "may consume a weekly card, save an experiment and mark suggestions shown",
        "current agenda and offer IDs", fields=BRIEFING, needs=("vault",), brief=True, proposal="empty args object",
    ),
    action(
        "read_memory", "Read the selected note", "Read that note",
        "selected note", "read body, provenance and links", "current record",
        fields=READ, needs=("vault", "focus"),
    ),
    action(
        "recent_activities", "Resume shared activities", "Show my recent activities",
        "activity checkpoints", "read shared activities", "source and position",
        fields="activities", needs=("vault",), proposal="empty args object",
    ),
    action(
        "revise_memory", "Correct, defer or forget a note", "Forget that note",
        "selected note", "change or delete managed record, or exclude a read-only note",
        "revision or removal", fields=RECORD + " removed original_retained", needs=("vault", "focus"),
        approval="confirm selected record", cancel="decline or let the preview expire",
        action=(Literal["forget", "correct", "defer", "resume"], ...), body=(str | None, None),
    ),
    action(
        "start_learning", "Start studying a saved topic", "Add that to my study agenda",
        "selected personal learning source", "activate a concept without grading", "read back concept link",
        fields="memory concept", needs=("vault", "learning"), approval="confirm selected record",
        cancel="decline or let the preview expire",
    ),
    action(
        "link_project", "Connect a note to a project", "Link that idea to my puzzle project",
        "selected personal note and one matching project", "link records", "check both revisions and read back link",
        fields=RECORD, needs=("vault", "writable"), approval="confirm both records",
        cancel="decline or let the preview expire", query=(str, ...),
    ),
    action(
        "suggest_experiment", "Find a small experiment", "Suggest an experiment about light",
        "library and suggestion history", "may save a linked experiment and mark the offer shown",
        "source evidence and offer ID or no match", fields=EXPERIMENT, needs=("vault",),
        proposal="context", context=(str, ""),
    ),
    action(
        "record_feedback", "Respond to a proposed experiment", "That experiment was useful",
        "current conversation offer", "record feedback", "returned action",
        fields="action", needs=("vault", "offer"), action=(Literal["accepted", "dismissed"], ...),
    ),
    action(
        "weekly_action", "Defer or close a weekly card", "Remind me next week",
        "current weekly suggestion", "record a weekly choice", "returned choice and next step",
        fields=WEEKLY, needs=("vault", "weekly"), choice=(Literal["continue", "later", "drop"], ...),
    ),
    action(
        "read_aloud", "Toggle spoken replies", "Read your answers aloud",
        "this session", "change reply playback", "enabled setting", fields="enabled",
        needs=("speech",), enabled=(bool, ...),
    ),
    action(
        "speech_speed", "Adjust speech speed", "Speak at 1.1 times speed",
        "this session", "change speech rate", "rate multiplier", fields="speed",
        needs=("speech",), proposal="speed (number 0.6 to 1.6)", delta=(float, 0.0), speed=(float | None, None),
    ),
    action(
        "media_control", "Control a supported player", "Skip this song",
        "one matching Windows media session", "query player or submit one playback change",
        "observe player state or track, otherwise report unverified submission",
        clients=DESKTOP, needs=("media_control",), brief=True, fields="choices",
        approval="unambiguous playback request", cancel="before playback submission",
        command=(Literal["status", "skip", "play", "pause", "resume", "previous", "catalogue"], ...),
        target=(str, ""),
    ),
    action(
        "screen", "Inspect or follow a window", "Watch this window",
        "one eligible Windows source", "capture selected frames, audio or transcript locally",
        "source identity and timestamp, initial capture is only submitted",
        clients=DESKTOP, needs=("screen",), brief=True, approval="invitation per source, review each shared excerpt",
        cancel="stop watching and clear evidence",
        command=(Literal["identify", "snapshot", "watch", "stop", "inspect", "replay", "listen"], ...),
        question=(str, ""), ago=(int, 0), audio=(bool, False), transcript=(bool, False), frames=(bool, True),
    ),
)


# These operations stay with their existing controllers. They are never
# accepted as dispatcher calls or advertised as model actions.
CONTROLS = (
    control(
        "interrupt", "Interrupt the current reply", "Interrupt",
        "this client", "cancel generation and playback", "cancelled turn",
        manual=True, fields={"stopped": bool},
    ),
    control(
        "privacy", "Clear the session and stop capture", "Privacy pause",
        "desktop session", "clear history, pending actions, tasks, mic and replay", "cleared session and stopped inputs",
        clients=DESKTOP, fields={"cleared": bool},
    ),
    control(
        "microphone", "Stop the microphone", "Ctrl+Shift+M",
        "current input", "stop listening and interrupt", "mic off indicator",
        manual=True, fields={"listening": bool},
    ),
    control(
        "listen", "Use the selected voice mode", "Microphone off",
        "local microphone", "submit speech in the selected mode until stopped", "active listening mode",
        needs=("mic",), approval="choose a microphone mode", cancel="Ctrl+Shift+M",
        mode=Literal["wake", "conversation", "chat"], fields={"mode": str},
    ),
    control(
        "dictate", "Speak once", "Dictate",
        "local microphone", "transcribe one utterance", "editable text or submitted question",
        manual=True, needs=("voice_input",), cancel="interrupt the recording", fields={"text": str},
    ),
    control(
        "audio", "Choose input, output and voice", "Audio settings",
        "local audio devices", "save device and speech settings and stop listening", "saved settings or audio error",
        manual=True, needs=("voice_input",), approval="save in audio settings", cancel="close without saving",
        input=str, output=str, voice=str, fields={"saved": bool},
    ),
    control(
        "terms", "Set pronunciation hints", "Apply",
        "local speech recognition", "change hints for this session", "accepted terms or validation error",
        manual=True, needs=("voice_input",), terms=list[str], fields={"terms": list[str]},
    ),
    control(
        "playback", "Pause, resume or repeat a reply", "Repeat the last sentence",
        "current reply", "replay locally without another request", "playback position or missing reply",
        needs=("speech", "reply"), cancel="pause speech", command=str, fields={"text": str},
    ),
    control(
        "preferences", "Change discussion preferences", "No more questions",
        "current conversation or explicitly saved defaults", "adjust style or persist a requested default",
        "preference acknowledgement", approval="explicit request to persist defaults", request=str,
        fields={"reply": str},
    ),
    control(
        "discuss", "Ask a question", "How do tides work?",
        "submitted words and relevant session context", "send to selected model, Study Along checkpoints the exchange",
        "received text or provider failure", needs=("model",), brief=True, cancel="interrupt the reply",
        question=str, fields={"answer": str},
    ),
    control(
        "related_notes", "Discuss with note excerpts", "Discuss with related notes",
        "up to three retrieved excerpts", "send excerpts with the question to the selected model",
        "retrieval matches and model reply", clients=DESKTOP, manual=True, needs=("model", "vault"),
        approval="explicit opt-in", cancel="uncheck before sending", enabled=bool, fields={"answer": str},
    ),
    control(
        "side", "Ask a side question", "Side question, what is a tide?",
        "question and recent conversation", "request a short answer while keeping the main reply",
        "current side result", needs=("model",), cancel="return to the main answer",
        query=str, fields={"answer": str},
    ),
    control(
        "continue", "Return to the main answer", "Back to answer",
        "current side exchange", "close side question and resume the main answer", "side cleared and playback status",
        manual=True, needs=("side_open",), fields={"text": str},
    ),
    control(
        "think", "Think in the background", "Think about tidal power in the background",
        "submitted question only", "one separate model request", "current background result",
        needs=("model", "idle"), cancel="cancel background task", query=str, fields={"answer": str},
    ),
    control(
        "pair", "Request a quick overview and details", "Brief and detail, how do tides work?",
        "submitted question only", "two requests to the selected plan models", "overview and detail results",
        needs=("model", "pair", "idle"), approval="explicit request for both calls",
        cancel="cancel background task", query=str, fields={"overview": str, "detail": str},
    ),
    control(
        "research", "Review a Wikipedia search", "Look up tides on Wikipedia",
        "reviewed public topic only", "send topic to Wikipedia and topic plus introductions to selected model",
        "reviewed topic, returned links and summary", needs=("research", "model", "idle"),
        approval="edit and approve the search first", cancel="close review or cancel background task",
        query=str, fields={"answer": str, "sources": list[dict]},
    ),
    control(
        "status", "Check background progress", "Is the research ready?",
        "current task", "read local job status", "current job state",
        needs=("work",), fields={"text": str},
    ),
    control(
        "read_work", "Open a completed result", "Read the results",
        "completed task", "display or speak the result and retain recent context", "completed job answer",
        needs=("result",), fields={"answer": str},
    ),
    control(
        "cancel_work", "Cancel a task or clear its result", "Cancel background task",
        "current background task", "stop work and discard late results", "job cleared",
        needs=("work",), fields={"text": str},
    ),
    control(
        "screen_review", "Ask about a window", "What is on my screen?",
        "one reviewed window excerpt", "capture and preview evidence before sending to selected model",
        "window identity and unexpired evidence", clients=DESKTOP, needs=("screen", "vision"),
        approval="use this once", cancel="close the preview", question=str, fields={"preview": str},
    ),
    control(
        "clear_screen", "Clear local screen and replay data", "Stop watching",
        "current desktop capture", "release source and clear evidence", "capture stopped and replay cleared",
        clients=DESKTOP, needs=("screen",), fields={"stopped": bool},
    ),
    control(
        "replay_audio", "Replay isolated dialogue", "Play the last dialogue",
        "recent invited window audio", "play a local excerpt", "source identity and audio submission",
        clients=DESKTOP, needs=("screen", "audio_clip"), cancel="interrupt playback", fields={"status": str},
    ),
    control(
        "stop", "End this invitation", "Stop following",
        "invited source", "stop inputs, clear tasks and checkpoint progress", "ended session",
        clients=STUDY, fields={"ended": bool},
    ),
    control(
        "bookmark", "Save this place", "Bookmark this part",
        "invited source", "write a checkpoint and bookmark", "marked location",
        clients=STUDY, needs=("study",), brief=True, label=str, fields={"location": str, "at": float},
    ),
    control(
        "jump", "Revisit a bookmark", "Jump",
        "saved bookmark on this source", "move to the saved location", "player or page position",
        clients=STUDY, manual=True, needs=("marks",), location=str, fields={"position": float},
    ),
    control(
        "player", "Pause, resume or seek the lesson", "Go back 10 seconds",
        "invited video only", "control the shared player", "player position or failure",
        clients=STUDY, needs=("video",), command=str, fields={"position": float, "playing": bool},
    ),
    control(
        "detour", "Explore a prerequisite", "Hang on, what is a derivative?",
        "invited lesson and question", "pin position and mode, then ask the selected model", "saved lesson pin",
        clients=STUDY, needs=("study", "model"), cancel="end here", question=str, fields={"pin": dict},
    ),
    control(
        "return", "Resume the pinned lesson", "Back to the lesson",
        "same source and revision", "restore saved position and mode", "matching return acknowledgement",
        clients=STUDY, needs=("detour",), fields={"mode": str},
    ),
    control(
        "question_action", "Revisit, keep or resolve a question", "Keep this question open",
        "one current return point", "update the saved question without grading", "current question ID and status",
        clients=STUDY, needs=("point",), action=str, fields={"point": dict | None},
    ),
    control(
        "practice", "Practise a saved question", "Try an example",
        "current return point", "record a return and ask the model for ungraded practice",
        "matching question and model answer", clients=STUDY, needs=("point", "model"),
        cancel="interrupt the reply", fields={"answer": str},
    ),
    control(
        "study", "Study a topic from this source", "Add topic to agenda",
        "current activity and teaching concept", "checkpoint and activate the topic without grading", "linked concept",
        clients=STUDY, needs=("study",), manual=True, approval="enter a topic and choose Add topic to agenda",
        topic=str, fields={"memory": dict, "concept": dict},
    ),
    control(
        "experiment", "Connect this lesson to a project", "What can I build with this?",
        "invited source and saved work", "checkpoint and possibly save a suggestion and mark it shown",
        "two sources and offer ID or no match", clients=STUDY, needs=("study",), fields={"offer": dict | None},
    ),
    control(
        "experiment_action", "Accept or dismiss the lesson experiment", "Dismiss that experiment",
        "current lesson experiment", "record feedback and clear the card", "current offer ID and feedback",
        clients=STUDY, needs=("experiment",), action=Literal["accepted", "dismissed"], fields={"feedback": str},
    ),
    control(
        "develop", "Develop the lesson experiment", "Develop that experiment",
        "current proposal and its two sources", "send evidence to selected model for a draft", "draft reply",
        clients=STUDY, needs=("experiment", "model"), cancel="interrupt the draft", fields={"draft": str},
    ),
    control(
        "handoff", "Review a second opinion request", "Take this to T3",
        "latest answered question", "open a one-use reply slot and show editable text",
        "preview and code", clients=STUDY, needs=("handoff",), approval="review, copy and paste manually",
        cancel="close and clear", fields={"fields": dict, "code": str},
    ),
    control(
        "handoff_save", "Keep a second opinion", "Save with this question",
        "original question and open handoff", "attach reviewed reply and attribution to the activity",
        "matching handoff and original question", clients=STUDY, manual=True, needs=("exchange",),
        approval="review reply before saving", cancel="close and clear", answer=str, source=str, uncertainty=str,
        fields={"saved": bool},
    ),
    control(
        "forget", "Remove this activity and transcript", "Forget activity",
        "invited activity and dependent records", "delete the activity, bookmarks, saved discussions and transcript",
        "revision check and ended session", clients=STUDY, needs=("study",), manual=True,
        approval="confirm in the panel", cancel="decline confirmation", fields={"ended": bool},
    ),
)


# Registration order is part of the existing T3 presentation. A handoff is a
# separate exchange over one expiring code, never a standalone evidence tool.
MCP = (
    service(
        return_study_answer, "handoff only", "one open Study Along reply slot",
        "Publish one reply to shared memory. Saving it is a separate panel choice.",
        "delivered", "unexpired code, empty slot and published payload length",
        approval="reviewed text and supplied code only, no other calls",
    ),
    service(
        BrainService.get_learner_context, "view requiring review", "teaching profile and dashboard",
        "Read preferences, teaching rules, progress and recent sessions.",
        "learner pedagogy dashboard warnings", "profile files, dashboard counts and warnings",
    ),
    service(
        BrainService.get_study_agenda, "view requiring review", "teaching concepts and source gaps",
        "Rank study priorities without grading.",
        "id title mastery due gaps blocked_by requirements reason score", "ranked agenda items and blocking reasons",
    ),
    service(
        BrainService.search_vault, "evidence", "teaching notes",
        "Search teaching text, metadata and links.",
        "id type title mastery fsrs_state due_at snippet neighbors", "matching note IDs and snippets",
    ),
    service(
        BrainService.read_note, "evidence", "one teaching note and its neighbours",
        "Read the note, links and recent reviews.",
        "frontmatter body prerequisites unlocks required_by_sources requires wikilinks backlinks recent_reviews",
        "exact note ID and review history",
    ),
    service(
        BrainService.upsert_concept, "change", "one teaching concept",
        "Write concept and links while preserving mastery and scheduling.",
        "id type title domains relevance priority updated prerequisites mastery fsrs gaps strengths",
        "written concept and reindexed ID", approval="MCP client authorises concept edit",
    ),
    service(
        BrainService.upsert_source, "change", "teaching source and requirements",
        "Write source, optionally create stubs and reactivate archived requirements.",
        "id type title domains relevance priority updated kind url requires",
        "written source and required concepts", approval="MCP client authorises source edit",
    ),
    service(
        BrainService.record_review, "change", "one assessed teaching concept",
        "Write review and update mastery, gaps, strengths and FSRS schedule.",
        "type review_id concept_id timestamp rating mastery_before mastery_after new_gaps resolved_gaps new_strengths resolved_strengths fsrs",
        "review ID, before and after mastery and schedule", approval="verified practice evidence required",
    ),
    service(
        BrainService.log_session, "change", "teaching sessions",
        "Write a new session summary and concept references.",
        "id type title domains relevance priority updated concepts_touched",
        "timestamped session ID and linked concepts", approval="MCP client authorises summary",
    ),
    service(
        BrainService.reindex_vault, "maintenance", "configured teaching vault",
        "Rebuild teaching and review indexes.", "notes edges requirements reviews warnings",
        "index counts and warnings", approval="maintenance request",
    ),
    service(
        MemoryService.capture_memory, "change", "managed personal notes",
        "Write a note with provenance and possibly queue a local suggestion.",
        RECORD, "record reference and revision", approval="MCP capture with attribution and evidence for derived records",
    ),
    service(
        MemoryService.get_briefing, "view requiring review", "library, reminders and study agenda",
        "May consume a weekly offer, create an experiment note and record shown suggestions or cooldowns.",
        BRIEFING,
        "agenda, suggestion IDs and delivery ledger",
    ),
    service(
        MemoryService.weekly_action, "change", "one current weekly card",
        "Record continue, seven-day deferral or suppression without altering the note.",
        WEEKLY, "pending ID and revision checks, action and next step", approval="explicit weekly choice",
    ),
    service(
        MemoryService.recent_activities, "evidence", "personal activity checkpoints",
        "Read source locations, questions and bookmarks.",
        RECORD + " source resume_url covered_seconds position heading questions return_point question_feedback detour bookmarks",
        "activity references and saved positions",
    ),
    service(
        MemoryService.update_question, "change", "saved activity and optional project",
        "Update question status, feedback and optional project association without grading.",
        RECORD + " return_point question_feedback", "new activity revision and return point",
        approval="explicit learner feedback",
    ),
    service(
        MemoryService.read_memory, "evidence", "one qualified library reference",
        "Read body, path, metadata and links.", READ,
        "exact record reference, provenance and revision",
    ),
    service(
        MemoryService.recall, "evidence", "personal and configured legacy notes",
        "Search indexed library content and links.", "results semantic warnings",
        "ranked excerpts and qualified references",
    ),
    service(
        MemoryService.revise_memory, "change", "managed note or legacy exclusion",
        "Edit, link, defer, archive or remove a note and dependent records. Exclusion keeps the legacy original. May queue a suggestion.",
        RECORD + " removed original_retained", "revision if supplied and updated record or removal flags",
        approval="MCP client authorises the specific change",
    ),
    service(
        MemoryService.start_learning, "change", "personal learning source and teaching concept",
        "Activate concept and link the source without grading.", "memory concept",
        "updated memory and concept ID", approval="explicit choice to study",
    ),
    service(
        MemoryService.record_feedback, "change", "suggestion or global suggestion preferences",
        "Persist feedback, snooze or pause state.", "action",
        "saved preference and returned action", approval="explicit feedback",
    ),
    service(
        MemoryService.suggest_connections, "view requiring review", "configured library and suggestion history",
        "Find connections and record shown suggestions in delivery preferences.",
        "suggestion_id ref context_ref title evidence why experiment", "suggestion IDs, evidence and delivery log",
    ),
    service(
        MemoryService.suggest_experiment, "view requiring review", "two library sources and suggestion history",
        "May write a linked experiment note and record shown suggestions and cooldowns.",
        EXPERIMENT, "two sources, suggestion ID and delivery log or no match",
    ),
    service(
        MemoryService.reindex_memories, "maintenance", "configured personal and legacy roots",
        "Reconcile files and rebuild retrieval indexes. Preserve legacy originals.",
        "documents warnings", "indexed count and warnings", approval="maintenance request",
    ),
)


# Native function schemas stay restricted to the six reviewed fixture adapters.
PILOT = (
    pilot(
        "search", "Search shared notes and project ideas by a short keyword or phrase.",
        Search, "notes", "results", "bounded excerpts and issued references", operation="recall",
    ),
    pilot(
        "read", "Open one note using a reference returned by search or recent.",
        Read, "notes", "ref kind title date origin body", "reference issued within this turn", operation="read_memory",
    ),
    pilot(
        "recent", "Find recent shared learning and personal notes, with dates and excerpts.",
        Recent, "notes", "results", "bounded recent excerpts and issued references", operation="recent_activities",
    ),
    pilot(
        "processes", "Inspect current system memory and largest process working sets in bytes.",
        Processes, "system", "at total_bytes available_bytes processes partial limits",
        "validated fixture sample, timestamp and gaps",
    ),
    pilot(
        "installed", "List installed game titles. Installation alone cannot establish session length.",
        Arguments, "library", "games partial", "approved fixture manifests, titles and gaps",
    ),
    pilot(
        "save_record",
        "Propose a new assistant-authored task with full content and a YYYY-MM-DD due date, only on an explicit request to save or schedule. Requires separate approval.",
        Record, "tasks", "status ref due", "receipt and read-back of exact task, attribution and date",
        operation="capture_memory", review=True,
    ),
)


# Compatibility views. Never infer dispatchability from a name shared by two routes.
INVENTORY = (*ACTIONS, *CONTROLS, *MCP, *PILOT)
CAPABILITIES = {spec.name: spec for spec in ACTIONS}
REVIEWABLE = frozenset(spec.name for spec in ACTIONS if spec.proposal)
TEACHING = tuple(spec.name for spec in MCP if spec.owner == "teaching")
MEMORY = tuple(spec.name for spec in MCP if spec.owner == "memory")
MCP_SCOPE = {
    category: {spec.name for spec in MCP if spec.category == category}
    for category in {spec.category for spec in MCP}
}
TOOLS = {spec.name: spec for spec in PILOT}


def choices(client: str, reason: Callable[[Operation], str], *, full=False):
    """Project the same client and checks to help and model catalogues."""
    for spec in INVENTORY:
        if client in spec.clients:
            blocked = reason(spec)
            if full or not blocked:
                yield spec, blocked


def inventory():
    """Compatibility view by operation name, with each route's full contract."""
    services = {spec.name: spec for spec in MCP}
    local = {spec.name: spec for spec in (*ACTIONS, *CONTROLS)}
    names = set(local) | set(services) | {t.name for t in PILOT if not t.operation}
    for name in sorted(names):
        mcp = services.get(name)
        yield {
            "id": name,
            "application": local.get(name),
            "mcp": mcp.category if mcp else None,
            "service": mcp,
            "projections": tuple(t for t in PILOT if t.operation == name),
            "fixture": TOOLS.get(name),
        }
