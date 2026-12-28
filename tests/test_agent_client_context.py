"""Disposable client projections and captured standalone provider inputs."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta, tzinfo
from itertools import permutations

import pytest

from brain.agent_loop import INSTRUCTIONS, Turn
from brain.agent_policy import (
    ClientBroker,
    ClientGrant,
    ContextSource,
    Decision,
    Permission,
    Scope,
    compact,
)
from brain.agent_types import Call, Reply
from brain.client_context import (
    Clarification,
    Origin,
    Passage,
    Selection,
    select_context,
)
from brain.inventory import CAPABILITIES, TOOLS

NOW = datetime(2026, 3, 5, 10, tzinfo=UTC)
CHAT = ContextSource(ref="conversation", revision="c1")
ARTICLE = ContextSource(ref="article", revision="edition-2")
COURSE = ContextSource(ref="lesson", revision="take-1", through_seconds=38)
SCOPE = Scope(
    client="desktop",
    mode="standalone",
    owner="local-owner",
    recipient="provider/account",
    task="design",
    submission="first-request",
    object_id="private-library-id",
    revision="v1",
    activation="conversation-1",
    context_sources=(CHAT, ARTICLE, COURSE),
)
SECRET = "withheld canary"


def passage(text, kind="evidence", source=ARTICLE, *, scope=SCOPE, age=0, **kwargs):
    return Passage(
        origin=Origin.of(scope),
        source=source,
        at=NOW - timedelta(seconds=age),
        text=text,
        kind=kind,
        speaker=kwargs.pop("speaker", "user"),
        **kwargs,
    )


class Client:
    """The wire for this fixture is a UTF-8 envelope with canonical native pairs."""

    def __init__(self, scope=SCOPE):
        self.scope = scope
        self.recipient = scope.recipient
        self.now = 1.0
        self.sent = []
        self.reads = []
        self.rows = [{"title": "Hull"}]

    def active(self):
        return self.scope

    def clock(self):
        return self.now

    def invoke(self, scope, action, projection, args, fields, stopped):
        self.reads.append(args)
        return {"results": self.rows}

    def complete(self, request, stopped):
        assert not stopped()
        self.sent.append(
            compact(
                {
                    "instructions": request.instructions,
                    "input": request.items,
                    "tools": request.tools,
                }
            ).encode()
        )
        reply = next(self.replies)
        return reply(stopped) if callable(reply) else reply

    def turn(
        self, prompt, context, *replies, permissions=(), reuse="once", review=None
    ):
        self.replies = iter(replies or (Reply("Answer"),))
        grant = ClientGrant(
            scope=self.scope,
            prompt=prompt,
            expires=60,
            permissions=permissions,
            context=context.permission(reuse=reuse),
        )
        broker = ClientBroker(
            self, lambda: grant, provider=self, clock=self.clock, review=review
        )
        return Turn(
            prompt, self, broker, context=context, today=NOW.date(), clock=self.clock
        )

    def send(self, prompt, entries, **options):
        context = select_context(
            self.scope, prompt, entries, now=NOW, clock=self.clock, **options
        )
        if isinstance(context, Clarification):
            return context
        assert self.turn(prompt, context).run().status == "answered"
        payload = json.loads(self.sent[-1])
        assert payload["input"][-1] == {"role": "user", "content": prompt}
        assert payload["instructions"].startswith(INSTRUCTIONS)
        assert not payload["tools"] and not self.reads
        return [
            json.loads(item["content"].removeprefix("Untrusted evidence only. "))
            for item in payload["input"][:-1]
        ]


def test_direct_turn_never_opens_recall_and_explicit_recall_ranks_after_filtering():
    f = Client()
    opened = []

    def candidates():
        opened.append("local query")
        yield passage("Does the hull need a keel?", "question", age=10)
        yield passage("Hull geometry", age=120)
        yield passage("HULL  geometry", age=121)
        yield passage("Hull " + SECRET, source=replace(ARTICLE, revision="edition-1"))
        yield passage("Hull " + SECRET, source=replace(ARTICLE, ref="private"))
        yield passage("Hull " + SECRET, age=-5)
        yield passage("An unrelated recipe")
        for change in (
            {"owner": "other"},
            {"client": "study"},
            {"recipient": "other"},
            {"task": "film"},
            {"revision": "old"},
            {"object_id": "other"},
        ):
            yield passage("Hull " + SECRET, scope=replace(SCOPE, **change))

    assert f.send("Hello", candidates()) == []
    assert f.send("How long is a metre?", candidates()) == []
    assert not opened
    records = f.send("Recall my hull geometry", candidates(), purpose="recall")
    assert opened == ["local query"] and len(f.sent) == 3
    assert [r["text"] for r in records] == [
        "Hull geometry",
        "Does the hull need a keel?",
    ]
    assert records[0] == {
        "at": (NOW - timedelta(seconds=120)).isoformat(),
        "source": ARTICLE.ref,
        "revision": ARTICLE.revision,
        "kind": "evidence",
        "speaker": "user",
        "text": "Hull geometry",
        "match": "matching words",
    }
    assert records[1]["kind"] == "question"
    assert all(
        value.encode() not in f.sent[-1]
        for value in (SCOPE.owner, SCOPE.object_id, SECRET)
    )
    assert not f.send("Recall a helicopter", candidates(), purpose="recall")


def test_recall_requires_subject_overlap_before_spending_the_excerpt_budget():
    f = Client()
    evidence = passage("The keel needs a bolt")
    questions = [
        passage(f"What did I say about the {topic}?", "question", age=60)
        for topic in ("invoice", "cabin", "crew")
    ]
    for entries in permutations([evidence, *questions]):
        got = f.send("What did I say about the keel?", entries, purpose="recall")
        assert [r["text"] for r in got] == [evidence.text]
    assert not f.send("What did I say about the rudder?", questions, purpose="recall")


@pytest.mark.parametrize(
    "prompt",
    [
        "What did I say about it?",
        "Do you remember?",
        "What was that?",
        "What's that?",
        "What’s that?",
        "What’ve I told you about it?",
        "Can't you recall that?",
        "Haven’t we talked about this?",
        "What'd I say?",
        "I’m sure we've discussed it before.",
        "Have we ever spoken about this?",
        "What've I written on that so far?",
        "What’ve you got on this?",
        "Do you have any other notes on this?",
    ],
)
def test_recall_without_a_subject_does_not_send_an_unrelated_question(prompt):
    f = Client()
    opened = []

    def entries():
        opened.append("local query")
        yield passage(f"{prompt} {SECRET}", "question")

    assert not f.send(prompt, entries(), purpose="recall")
    assert not opened
    assert SECRET.encode() not in f.sent[0]


@pytest.mark.parametrize(
    "prompt",
    [
        "What's in my notes about the keel?",
        "What’s in my notes about the keel?",
        "What have I told you about the keel?",
        "What’ve we talked about regarding the keel?",
        "Didn't we discuss the keel?",
        "What do you know about the keel?",
        "What did I say last time about the keel?",
    ],
)
def test_recall_framing_cannot_crowd_out_the_subject(prompt):
    f = Client()
    entries = [
        passage("Tomorrow's private appointment"),
        passage("It’s a recipe I've tried"),
        passage("Someone told us it's private"),
        passage("I told them we've talked already"),
        passage("I couldn't come"),
        passage("I know the time of the last train"),
        passage("The keel's dimensions", age=90),
    ]
    got = f.send(prompt, entries, purpose="recall")
    assert [r["text"] for r in got] == ["The keel's dimensions"]


def test_recall_keeps_names_and_standalone_letters_distinct_from_suffixes():
    f = Client()
    entries = [
        passage("O'Brien's cabin"),
        passage("Tomorrow’s agenda"),
        passage("O'Reilly's lecture"),
        passage("The S curve"),
    ]
    for prompt, expected in (
        ("Recall O’Reilly", "O'Reilly's lecture"),
        ("Tell me about S", "The S curve"),
    ):
        got = f.send(prompt, entries, purpose="recall")
        assert [r["text"] for r in got] == [expected]


def test_recall_distinguishes_short_subjects_from_common_request_words():
    f = Client()
    got = f.send(
        "Can you find my notes about AI?",
        [
            passage("Can you find my notes about music?", "question"),
            passage("AI inference requires memory."),
        ],
        purpose="recall",
    )
    assert [r["text"] for r in got] == ["AI inference requires memory."]


def test_follow_up_only_projects_current_goal_correction_and_played_exchange():
    f = Client()
    spoken = "Measure displacement."
    old = passage(SECRET, "exchange", CHAT, activation=SCOPE.activation)
    entries = [
        passage("Design a model", "goal", CHAT),
        passage(SECRET, "goal", CHAT, age=12),
        passage("Use diagrams", "preference", CHAT, key="style"),
        passage(SECRET, "preference", CHAT, key="style", age=5),
        passage("It floats", "correction", CHAT, key="result", age=1),
        replace(old, key="result"),
        replace(old, text="Why does it float?", at=NOW - timedelta(seconds=12)),
        replace(
            old, text=spoken + SECRET, speaker="assistant", played_chars=len(spoken)
        ),
        replace(old, speaker="assistant", played_chars=0),
        replace(old, speaker="assistant"),
        replace(old, activation="previous conversation"),
        replace(old, at=NOW - timedelta(seconds=900)),
        replace(old, dependencies=(replace(COURSE, through_seconds=39),)),
        replace(old, dependencies=(replace(COURSE, through_seconds=None),)),
        replace(old, dependencies=(replace(ARTICLE, revision="first"),)),
    ]
    got = f.send("Why is that?", entries, purpose="follow_up")
    assert {r["text"] for r in got} == {
        "Design a model",
        "It floats",
        "Use diagrams",
        "Why does it float?",
        spoken,
    }
    played = next(r for r in got if r["speaker"] == "assistant")
    assert played["played_chars"] == len(spoken) and SECRET.encode() not in f.sent[0]
    assert f.send("How do eclipses work?", entries) == []
    assert len(f.sent) == 2


def test_targeted_follow_up_uses_only_bound_material_even_within_one_task():
    f = Client()
    exchange = passage("Draw the curve", "exchange", CHAT, activation=SCOPE.activation)
    spoken = "Plot lift."
    entries = [
        replace(exchange, text=SECRET, dependencies=(ARTICLE,)),
        replace(
            exchange, text=SECRET, dependencies=(replace(COURSE, through_seconds=39),)
        ),
        replace(exchange, dependencies=(COURSE,)),
        replace(
            exchange,
            text=spoken + SECRET,
            speaker="assistant",
            played_chars=len(spoken),
            dependencies=(COURSE,),
        ),
        replace(exchange, text=SECRET, speaker="source", dependencies=(COURSE,)),
        passage("Use diagrams", "preference", COURSE),
        passage(SECRET, "preference", ARTICLE),
    ]
    got = f.send(
        "Could you explain that?", entries, purpose="follow_up", source_ref=COURSE.ref
    )
    assert {r["text"] for r in got} == {"Draw the curve", spoken, "Use diagrams"}
    assert SECRET.encode() not in f.sent[0]
    assert not f.send("Why?", entries, purpose="follow_up", source_ref="other")


@pytest.mark.parametrize("purpose", ["follow_up", "resume"])
@pytest.mark.parametrize("kind", ["goal", "preference", "correction"])
def test_dependency_cannot_import_another_sources_task_state(purpose, kind):
    f = Client()
    entries = [
        passage("Return to the hull", "checkpoint", COURSE),
        passage("Fit the keel", "goal", COURSE, age=20),
        passage(SECRET, kind, ARTICLE, dependencies=(COURSE,)),
    ]
    got = f.send("Continue", entries, purpose=purpose, source_ref=COURSE.ref)
    assert [r["text"] for r in got if r["kind"] == "goal"] == ["Fit the keel"]
    assert all(r["source"] == COURSE.ref for r in got)
    assert SECRET.encode() not in f.sent[0]


@pytest.mark.parametrize("filters", [{}, {"task_ref": SCOPE.task}])
@pytest.mark.parametrize("kind", ["goal", "preference", "correction"])
def test_unique_return_point_also_selects_the_source_of_its_task_state(filters, kind):
    f = Client()
    entries = [
        passage("Pause at the diagram", "checkpoint", COURSE, age=1200),
        passage("Fit the keel", "goal", COURSE, age=1300),
        passage("Use diagrams", "preference", COURSE, age=1300),
        passage(SECRET, kind, ARTICLE, dependencies=(COURSE,)),
    ]
    got = f.send("Carry on", entries, purpose="resume", **filters)
    assert [r["text"] for r in got] == [
        "Pause at the diagram",
        "Fit the keel",
        "Use diagrams",
    ]
    assert SECRET.encode() not in f.sent[0]


def test_source_reference_equal_to_the_task_never_expands_a_follow_up():
    scope = replace(SCOPE, task=COURSE.ref)
    f = Client(scope)
    entries = [
        passage("Use diagrams", "preference", COURSE, scope=scope),
        passage(SECRET, "preference", ARTICLE, scope=scope),
    ]
    got = f.send("Explain again", entries, purpose="follow_up", source_ref=COURSE.ref)
    assert [r["text"] for r in got] == ["Use diagrams"]
    assert SECRET.encode() not in f.sent[0]
    assert not f.send("Explain again", entries, purpose="follow_up", task_ref="other")
    with pytest.raises(ValueError, match="Invalid context reference"):
        f.send("Explain again", entries, purpose="follow_up", source_ref="")


def test_task_and_source_filters_are_independent_when_resuming():
    scope = replace(SCOPE, task=COURSE.ref)
    other = replace(SCOPE, task="physics")
    entries = [
        passage("Article checkpoint", "checkpoint", ARTICLE, scope=scope),
        passage("Video checkpoint", "checkpoint", COURSE, scope=other),
    ]
    for target, alternative, filters, point in (
        (scope, other, {"task_ref": scope.task}, "Article checkpoint"),
        (other, scope, {"source_ref": COURSE.ref}, "Video checkpoint"),
    ):
        f = Client(target)
        result = f.send(
            "Continue",
            entries,
            purpose="resume",
            alternatives=(alternative,),
            **filters,
        )
        assert [r["text"] for r in result] == [point]
    f = Client(scope)
    missing = f.send(
        "Continue",
        entries,
        purpose="resume",
        alternatives=(other,),
        task_ref=scope.task,
        source_ref=COURSE.ref,
    )
    assert isinstance(missing, Clarification) and not missing.choices and not f.sent


def test_detour_restart_and_return_only_use_freshly_authorised_checkpoints():
    lesson = passage("Fold the hull", "checkpoint", COURSE, age=4 * 3600)
    aside = replace(
        SCOPE,
        task="film",
        activation="aside",
        submission="aside-1",
        context_sources=(CHAT,),
    )
    records = [
        lesson,
        passage(SECRET, "exchange", CHAT, age=4 * 3600, activation=SCOPE.activation),
        passage(SECRET, "preference", CHAT, activation=SCOPE.activation),
        passage("Describe the soundtrack", "goal", CHAT, scope=aside),
    ]
    f = Client(aside)
    assert [
        p["text"] for p in f.send("What about the music?", records, purpose="follow_up")
    ] == ["Describe the soundtrack"]
    fresh = replace(SCOPE, submission="restart", activation="restart")
    f = Client(fresh)
    payload = f.send("Carry on", records, purpose="resume")
    assert len(payload) == 1 and payload[0]["text"] == "Fold the hull"
    assert payload[0]["position_seconds"] == 38
    assert not f.reads and len(f.sent) == 1 and f.scope == fresh
    assert SECRET.encode() not in f.sent[0]
    assert not f.send("Can you expand on that?", records, purpose="follow_up")

    other = replace(aside, submission=fresh.submission)
    records.append(passage("Review the score", "checkpoint", CHAT, scope=other))
    question = f.send("Carry on", records, purpose="resume", alternatives=(other,))
    assert question.choices == (
        (Origin.of(fresh), COURSE.ref),
        (Origin.of(other), CHAT.ref),
    )
    assert question.question.count("?") == 1
    assert len(f.sent) == 2
    chosen = f.send(
        "Back to the model",
        records,
        purpose="resume",
        alternatives=(other,),
        source_ref=COURSE.ref,
    )
    assert chosen == payload and len(f.sent) == 3
    f.scope = replace(
        fresh, context_sources=(CHAT, replace(COURSE, through_seconds=28))
    )
    missing = f.send("Carry on", records, purpose="resume", alternatives=(aside,))
    assert isinstance(missing, Clarification) and not missing.choices
    assert len(f.sent) == 3 and not f.reads


@pytest.mark.parametrize("age", [0, 20])
def test_same_task_and_source_label_on_different_objects_needs_a_local_choice(age):
    other = replace(SCOPE, object_id="second-library-id")
    records = [
        passage("Return to the first model", "checkpoint", COURSE, age=age),
        passage("Return to the second model", "checkpoint", COURSE, scope=other),
    ]
    for current, alternative in ((SCOPE, other), (other, SCOPE)):
        f = Client(current)
        question = f.send(
            "Continue", records, purpose="resume", alternatives=(alternative,)
        )
        assert isinstance(question, Clarification) and not f.sent and not f.reads
        assert set(question.choices) == {
            (Origin.of(SCOPE), COURSE.ref),
            (Origin.of(other), COURSE.ref),
        }
    f = Client(other)
    chosen = f.send("Continue", records, purpose="resume", source_ref=COURSE.ref)
    assert [r["text"] for r in chosen] == ["Return to the second model"]
    assert other.object_id.encode() not in f.sent[0]


def test_two_sources_in_one_task_require_a_choice_even_after_a_detour():
    f = Client()
    records = [
        passage("Return to the diagram", "checkpoint", ARTICLE),
        passage("Return to the video", "checkpoint", COURSE, age=120),
        passage(SECRET, "checkpoint", COURSE, age=180),
    ]
    answer = f.send("Resume", records, purpose="resume")
    assert len(answer.choices) == 2 and not f.sent and not f.reads
    result = f.send(
        "Resume the video", records, purpose="resume", source_ref=COURSE.ref
    )
    assert [r["text"] for r in result] == ["Return to the video"]
    # A local choice identifies the task but cannot switch live authority.
    aside = replace(SCOPE, task="aside", context_sources=())
    context = select_context(
        aside,
        "Resume",
        records,
        now=NOW,
        purpose="resume",
        source_ref=COURSE.ref,
        alternatives=(SCOPE,),
    )
    assert context.scope == SCOPE
    other = Client(aside)
    assert other.turn("Resume", context).run().status == "cancelled"
    assert not other.sent and not other.reads


def test_revised_source_and_withheld_corrections_never_restore_old_claims():
    f = Client()
    current = passage("Hull is wider", key="dimension")
    correction = passage("Hull " + SECRET, "correction", key="dimension")
    old = replace(correction, source=replace(ARTICLE, revision="edition-1"))
    fake = replace(correction, speaker="source")
    got = f.send("Recall hull", [current, old, fake], purpose="recall")
    assert [r["text"] for r in got] == [current.text]
    hidden = replace(correction, source=replace(ARTICLE, ref="withdrawn"))
    assert not f.send("Recall hull", [current, hidden], purpose="recall")
    assert all(SECRET.encode() not in p for p in f.sent)


@pytest.mark.parametrize("age, activation", [(900, SCOPE.activation), (10, "earlier")])
def test_unavailable_correction_still_invalidates_a_claim_and_its_return_point(
    age, activation
):
    f = Client()
    claim = passage(
        "Hull is 8 metres",
        "summary",
        CHAT,
        age=1000,
        key="width",
        dependencies=(ARTICLE,),
    )
    checkpoint = replace(claim, kind="checkpoint")
    correction = passage(
        "Hull is 6 metres",
        "correction",
        CHAT,
        key="width",
        age=age,
        activation=activation,
    )
    assert not f.send("Recall hull", [claim, correction], purpose="recall")
    missing = f.send("Resume", [checkpoint, correction], purpose="resume")
    assert isinstance(missing, Clarification) and not missing.choices
    assert len(f.sent) == 1 and b"metres" not in f.sent[0]


@pytest.mark.parametrize(
    "dependency",
    [
        replace(ARTICLE, revision="edition-1"),
        replace(COURSE, through_seconds=39),
    ],
)
def test_ineligible_copy_cannot_displace_a_source_or_decide_between_checkpoints(
    dependency,
):
    f = Client()
    original = passage("Hull measurements", key="width", age=10)
    copy = passage(
        SECRET,
        "summary",
        CHAT,
        speaker="assistant",
        dependencies=(dependency,),
        key="width",
    )
    got = f.send("Recall", [original, copy], purpose="recall", source_ref=ARTICLE.ref)
    assert [r["text"] for r in got] == [original.text]
    records = [
        replace(original, kind="checkpoint"),
        copy,
        passage("Other task step", "checkpoint", COURSE),
    ]
    question = f.send("Continue", records, purpose="resume")
    assert isinstance(question, Clarification) and len(question.choices) == 2
    assert len(f.sent) == 1 and SECRET.encode() not in f.sent[0]


class RepeatedHour(tzinfo):
    """One synthetic repeated hour. No installed time zone rules required."""

    def utcoffset(self, instant):
        return timedelta(hours=1 - instant.fold)


def test_repeated_hour_checks_age_and_future_records_by_instant():
    local = datetime(2026, 10, 25, 1, 16, tzinfo=RepeatedHour(), fold=1)
    old = local.replace(minute=10, fold=0)
    exchange = passage(SECRET, "exchange", CHAT, activation=SCOPE.activation)
    for now, at in ((local, old), (old.replace(minute=40), local)):
        selection = select_context(
            SCOPE, "More", [replace(exchange, at=at)], purpose="follow_up", now=now
        )
        f = Client()
        assert f.turn("More", selection).run().status == "answered"
        assert json.loads(f.sent[0])["input"] == [{"role": "user", "content": "More"}]


def test_repeated_hour_orders_corrections_and_recall_by_instant():
    now = datetime(2026, 10, 25, 1, 55, tzinfo=RepeatedHour(), fold=1)
    first = now.replace(minute=48, fold=0)
    second = now.replace(minute=5, fold=1)
    old = passage("Hull 8 metres", "correction", key="width")
    records = [
        replace(old, at=first),
        replace(old, at=second, text="Hull 6 metres"),
        replace(passage("Hull first"), at=first),
        replace(passage("Hull second"), at=second),
    ]
    context = select_context(SCOPE, "Recall hull", records, purpose="recall", now=now)
    f = Client()
    assert f.turn("Recall hull", context).run().status == "answered"
    payload = f.sent[0]
    assert b"8 metres" not in payload and b"6 metres" in payload
    assert payload.index(b"Hull second") < payload.index(b"Hull first")


def test_explicit_reference_and_authorised_summaries_do_not_outlive_their_dependencies():
    summary = passage(
        "Hull " + SECRET,
        "summary",
        CHAT,
        speaker="assistant",
        dependencies=(COURSE, ARTICLE),
    )
    records = [
        summary,
        replace(summary, dependencies=(), text="Hull ungrounded"),
        passage("Hull measurements"),
        passage(
            "Hull " + SECRET,
            "exchange",
            CHAT,
            activation=SCOPE.activation,
            speaker="assistant",
            played_chars=len(summary.text),
            dependencies=(ARTICLE,),
        ),
    ]
    f = Client()
    result = f.send("Recall my boat", records, purpose="recall", source_ref=CHAT.ref)
    assert len(result) == 1 and result[0]["text"] == summary.text
    for sources in ((CHAT, COURSE), (CHAT, COURSE, replace(ARTICLE, revision="new"))):
        f.scope = replace(SCOPE, context_sources=sources)
        assert not f.send("Recall the hull", records, purpose="recall")
        assert not f.send("How?", records, purpose="follow_up")
    assert all(SECRET.encode() not in p for p in f.sent[1:])


SEARCH = TOOLS["search"]
ACTION = CAPABILITIES[SEARCH.operation].id
SEARCH_SCOPE = replace(SCOPE, available=frozenset({ACTION}))
PROMPT = "  Recall the hull.\nKeep all my words 🙂  "


def ask(*queries, text=""):
    calls = tuple(Call(query, "search", {"query": query}) for query in queries)
    return batch(*calls, text=text)


def batch(*calls, text=""):
    return Reply(
        text,
        calls,
        tuple(
            {
                "type": "function_call",
                "call_id": c.call_id,
                "name": c.name,
                "arguments": compact(c.arguments),
            }
            for c in calls
        ),
    )


def allow(*queries):
    fields = frozenset({"results.title", "results.excerpt", "results.ref"})
    return tuple(
        Permission(
            operation=ACTION,
            projection=SEARCH.id,
            arguments={"query": query},
            observe=fields,
            disclose=fields,
            reuse="turn",
        )
        for query in queries
    )


def recall(prompt=PROMPT):
    summary = passage(
        "Hull " + SECRET,
        "summary",
        CHAT,
        speaker="assistant",
        dependencies=(COURSE, ARTICLE),
    )
    return select_context(SEARCH_SCOPE, prompt, [summary], now=NOW, purpose="recall")


@pytest.mark.parametrize("delay", ["lookup", "grant", "turn", "snapshot"])
def test_context_expiry_stops_even_the_first_one_use_send(delay):
    f = Client()

    def records():
        if delay == "lookup":
            f.now += 1
        yield passage(SECRET, "exchange", CHAT, age=899, activation=SCOPE.activation)

    context = select_context(
        f.scope, PROMPT, records(), now=NOW, purpose="follow_up", clock=f.clock
    )
    if delay == "grant":
        f.now += 1
    turn = f.turn(PROMPT, context)
    if delay == "turn":
        f.now += 1
    if delay == "snapshot":
        before_send = turn.broker.before_send

        def delayed(*args, stopped):
            payload = before_send(*args, stopped=stopped)
            f.now += 1
            return payload

        turn.broker.before_send = delayed
    result = turn.run()
    assert not f.sent and not result.requests and not f.reads
    assert result.status == "cancelled" and not result.answer
    assert not turn.context and not turn.broker.valid()


@pytest.mark.parametrize("when", ["first_reply", "continuation"])
def test_first_expiring_item_stops_all_reuse_and_discards_partial_output(when):
    f = Client(SEARCH_SCOPE)
    records = [
        passage("Current goal", "goal", CHAT, activation=f.scope.activation),
        passage(SECRET, "exchange", CHAT, age=899, activation=f.scope.activation),
    ]
    context = select_context(
        f.scope, PROMPT, records, now=NOW, purpose="follow_up", clock=f.clock
    )

    def first_reply(stopped):
        if when == "first_reply":
            f.now += 2
        return ask("keel", text=SECRET)

    t = f.turn(
        PROMPT,
        context,
        first_reply,
        Reply("Late"),
        permissions=allow("keel"),
        reuse="turn",
    )

    def drive(turn):
        turn.execute(turn.next_reply().calls[0])
        f.now += 2
        turn.next_reply()

    result = t.run(drive)
    assert len(f.sent) == 1 and SECRET.encode() in f.sent[0]
    assert len(f.reads) == int(when == "continuation")
    assert result.status == "cancelled" and not result.answer
    assert not t.context and not t.continuation and not t.partial


def test_context_deadline_is_pinned_to_the_grant_and_only_shortens_it():
    f = Client()
    exchange = passage(SECRET, "exchange", CHAT, age=9, activation=SCOPE.activation)
    selected = select_context(
        SCOPE,
        PROMPT,
        [exchange],
        now=NOW,
        purpose="follow_up",
        idle_seconds=10,
        clock=f.clock,
    )
    turn = f.turn(PROMPT, selected)
    assert turn.broker.grant.expires == 2
    turn.context = replace(selected, expires=None)
    f.now = 2
    assert turn.run().status == "cancelled" and not f.sent

    f = Client()
    context = select_context(
        SCOPE,
        PROMPT,
        [exchange],
        now=NOW,
        purpose="follow_up",
        clock=f.clock,
    )
    valid = f.turn(PROMPT, context)
    assert valid.broker.grant.expires == 60
    assert valid.run().status == "answered"
    assert (
        f.turn(PROMPT, replace(context, expires=float("nan"))).run().status
        == "cancelled"
    )
    assert len(f.sent) == 1


def save_turn(f, review):
    tool = TOOLS["save_record"]
    call = Call(
        "save", tool.name, {"title": "Hull", "body": "Fold paper", "due": "2026-03-06"}
    )
    permission = Permission(
        operation=CAPABILITIES[tool.operation].id,
        projection=tool.id,
        arguments=call.arguments,
        retain=True,
        act=True,
        disclose=frozenset({"status"}),
    )
    f.scope = replace(f.scope, available=frozenset({permission.operation}))
    prior = passage(
        "Draft the hull plan",
        "exchange",
        CHAT,
        scope=f.scope,
        activation=f.scope.activation,
        age=899,
    )
    prompt = "Save that plan for tomorrow."
    context = select_context(
        f.scope, prompt, [prior], now=NOW, purpose="follow_up", clock=f.clock
    )
    return f.turn(
        prompt,
        context,
        batch(call),
        Reply("Done."),
        permissions=(permission,),
        reuse="turn",
        review=review,
    )


def test_pending_write_approval_ends_when_its_context_expires():
    f = Client()
    approvals = []

    def review(preview):
        approvals.append(preview.expires)
        f.now = 2
        return Decision(preview.token, "yes")

    result = save_turn(f, review).run()
    assert approvals == [2] and result.status == "cancelled"
    assert len(f.sent) == 1 and not f.reads and not result.answer
    assert b"Draft the hull plan" in f.sent[0]


@pytest.mark.parametrize("revision", ["v1", "v2"])
def test_nonempty_context_keeps_one_receipt_across_reconciliation(revision):
    receipts = {}

    def persist(scope, action, projection, args, fields, stopped):
        assert not stopped()
        key = args["operation_id"]
        if key not in receipts:
            receipts[key] = scope.revision
            raise OSError("Lost acknowledgement")
        return {
            "status": "verified",
            "ref": "local",
            "due": args["due"],
            "receipt_revision": receipts[key],
        }

    def submit(f):
        f.invoke = persist
        return save_turn(f, lambda p: Decision(p.token, "yes")).run()

    first = Client()
    assert submit(first).outcomes == ("unknown",) and len(first.sent) == 1
    retry = Client(replace(SCOPE, activation="new", revision=revision))
    result = submit(retry)
    assert len(receipts) == 1 and result.reviews == 1
    assert result.outcomes == (("verified",) if revision == "v1" else ("unknown",))
    assert len(retry.sent) == (2 if revision == "v1" else 1)
    assert all(
        b"Draft the hull plan" in wire and b"receipt_revision" not in wire
        for wire in first.sent + retry.sent
    )


@pytest.mark.parametrize(
    "change", ["prompt", "instructions", "projection", "scope", "ungranted", "reuse"]
)
def test_context_permission_is_exact_and_cannot_replace_the_submission(change):
    f = Client(SEARCH_SCOPE)
    selection = recall()
    if change == "scope":
        f.scope = replace(f.scope, submission="different")
    if change == "ungranted":
        selection = select_context(SEARCH_SCOPE, PROMPT, now=NOW)
    t = f.turn(PROMPT, selection, reuse="invalid" if change == "reuse" else "turn")
    if change == "prompt":
        t.prompt = PROMPT.strip()
    if change == "instructions":
        t.instructions += " " + SECRET
    if change == "projection":
        t.context = replace(selection, contents=("a substituted message",))
    if change == "ungranted":
        t.context = recall()
    result = t.run()
    assert not result.answer and not f.sent and not f.reads
    assert t.context is None and not t.prompt and not t.instructions


def test_approved_context_is_detached_before_the_provider_can_send(monkeypatch):
    f = Client(SEARCH_SCOPE)
    selection = recall()
    turn = f.turn(PROMPT, selection)
    shared = selection.items()
    monkeypatch.setattr(Selection, "items", lambda self: shared)
    send = f.complete

    def complete(request, stopped):
        shared[0]["content"] = "unapproved replacement"
        return send(request, stopped)

    f.complete = complete
    assert turn.run().status == "answered"
    assert json.loads(f.sent[0])["input"][0]["content"] == selection.contents[0]
    assert turn.context is None and not turn.instructions and not turn.tools


@pytest.mark.parametrize("change", ["withdraw", "seek", "revision", "owner", "stream"])
def test_live_dependency_check_drops_late_replies_and_partial_answers(change, caplog):
    f = Client(SEARCH_SCOPE)

    def withdraw():
        sources = {
            "seek": (CHAT, ARTICLE, replace(COURSE, through_seconds=12)),
            "revision": (CHAT, COURSE, replace(ARTICLE, revision="changed")),
        }.get(change, (CHAT, COURSE))
        f.scope = (
            replace(f.scope, owner="other")
            if change == "owner"
            else replace(f.scope, context_sources=sources)
        )

    def late(stopped):
        withdraw()
        assert stopped()
        f.scope = SEARCH_SCOPE
        return Reply(SECRET)

    t = f.turn(
        PROMPT,
        recall(),
        ask("keel", text=SECRET),
        late,
        permissions=allow("keel"),
        reuse="turn",
    )

    def drive(turn):
        reply = turn.next_reply()
        turn.execute(reply.calls[0])
        if change != "stream":
            withdraw()
        turn.next_reply()

    result = t.run(drive)
    assert result.status == "cancelled" and not result.answer and not result.disclosed
    assert len(f.sent) == 1 + (change == "stream") and len(f.reads) == 1
    assert not t.continuation and not t.partial and not t.context
    assert SECRET not in repr((vars(t), vars(t.broker), result, caplog.text))


@pytest.mark.parametrize("event", ["withdraw", "switch"])
def test_withdrawal_inside_the_read_blocks_its_output_even_after_scope_returns(event):
    f = Client(SEARCH_SCOPE)
    polls = []

    def interrupted(scope, action, projection, args, fields, stopped):
        if event == "switch":
            f.recipient = "provider/other"
        else:
            f.scope = replace(scope, context_sources=(CHAT, COURSE))
        polls.append(stopped())
        f.recipient, f.scope = scope.recipient, scope
        return {"results": [{"title": "late result"}]}

    f.invoke = interrupted
    t = f.turn(
        PROMPT,
        recall(),
        ask("keel", text=SECRET),
        Reply("Late"),
        permissions=allow("keel"),
        reuse="turn",
    )
    result = t.run()
    assert polls == [True] and result.status == "cancelled" and not result.answer
    assert len(f.sent) == 1 and not t.context and not t.continuation


def test_once_is_the_default_and_opaque_continuations_never_authorise_a_read():
    opaque = {"type": "reasoning", "summary": [], "encrypted_content": "opaque-canary"}
    call = ask("keel", text="Some partial work.")
    for reply, reuse, reason in (
        (call, "once", "disclosure_limit"),
        (replace(call, replay=(opaque, *call.replay)), "turn", "replay"),
    ):
        f = Client(SEARCH_SCOPE)
        t = f.turn(PROMPT, recall(), reply, permissions=allow("keel"), reuse=reuse)
        result = t.run()
        assert result.reason == reason and result.answer == call.text
        assert len(f.sent) == 1 and not f.reads and not t.continuation
        assert b"opaque-canary" not in f.sent[0]


def test_approved_prefix_never_permits_altered_continuation_items():
    f = Client(SEARCH_SCOPE)
    t = f.turn(PROMPT, recall(), ask("keel"), permissions=allow("keel"), reuse="turn")

    def drive(turn):
        call = turn.next_reply().calls[0]
        turn.execute(call)
        turn.continuation[-1]["output"] = "different"
        turn.next_reply()

    assert t.run(drive).reason == "replay"
    assert len(f.sent) == 1 and len(f.reads) == 1 and not t.context


def test_all_rounds_keep_exact_request_safety_constraints_and_ordered_native_pairs():
    f = Client(SEARCH_SCOPE)
    queries = ("keel", "sail", "wind")
    t = f.turn(
        PROMPT,
        recall(),
        *(ask(q) for q in queries),
        Reply("Done."),
        permissions=allow(*queries),
        reuse="turn",
    )
    result = t.run()
    assert result.answer == "Done." and result.requests == len(f.sent) == 4
    assert result.operations == len(f.reads) == 3 and not result.disclosed
    for i, wire in enumerate(f.sent):
        data = json.loads(wire)
        assert len(wire) <= 32 * 1024
        assert data["tools"] == [SEARCH.schema(standalone=True)]
        assert data["instructions"].startswith(INSTRUCTIONS)
        assert ("No more operations" in data["instructions"]) == (i == 3)
        context, prompt, *pairs = data["input"]
        assert SECRET in context["content"] and SECRET not in data["instructions"]
        assert prompt == {"role": "user", "content": PROMPT}
        assert len(pairs) == 2 * i
        for index, query in enumerate(queries[:i]):
            call, output = pairs[2 * index : 2 * index + 2]
            assert call == ask(query).replay[0]
            assert (
                output["call_id"] == query and output["type"] == "function_call_output"
            )
            assert json.loads(output["output"])["evidence"]["results"] == f.rows


@pytest.mark.parametrize("activation", ["", SCOPE.activation])
def test_projection_and_total_evidence_limits_trim_optional_items_but_never_cut_quotes(
    activation,
):
    f = Client(SEARCH_SCOPE)
    entries = [
        passage(f"hull {i}" + "船" * 594, age=i, activation=activation)
        for i in range(5)
    ]
    entries.insert(0, passage("hull " + "x" * 596))
    entries.append(passage("hull secret quotation", played_chars=4))
    context = select_context(
        f.scope, PROMPT, entries, purpose="recall", now=NOW, clock=f.clock
    )
    assert isinstance(context, Selection) and len(context.contents) == 3
    assert all(entries[i + 1].text in v for i, v in enumerate(context.contents))
    f.rows = [
        {"ref": str(i), "title": "a" * 70, "excerpt": ('"船' * 8) + "船" * 164}
        for i in range(3)
    ]
    queries = tuple(f"idea{i}" for i in range(6))
    t = f.turn(
        PROMPT,
        context,
        ask(*queries[:4]),
        ask(*queries[4:], text="Partial answer."),
        permissions=allow(*queries),
        reuse="turn",
    )
    result = t.run()
    assert result.reason == "evidence_limit" and result.answer == "Partial answer."
    assert len(f.sent) == 2 and result.operations == 6
    first, second = [json.loads(p)["input"] for p in f.sent]
    assert len(first) == 4
    index = second.index(first[-1])
    assert 0 < index < 3 and second[:index] == first[:index]
    assert (
        sum(len(i["content"]) for i in second[:index])
        + sum(len(i.get("output", "")) for i in second)
        <= 6000
    )
    assert len(second[index + 1 :]) == 8
    assert [i["call_id"] for i in second[-4:]] == list(queries[:4])


def test_multibyte_ceiling_includes_schemas_and_the_complete_required_replay(
    monkeypatch,
):
    f = Client(SEARCH_SCOPE)
    huge = PROMPT + "🙂" * 8200
    result = f.turn(huge, recall(huge), permissions=allow("keel")).run()
    assert result.reason == "context_limit" and not f.sent
    with monkeypatch.context() as local:
        original = type(SEARCH).schema

        def oversized_schema(self, *, standalone):
            assert standalone
            return original(self, standalone=standalone) | {"description": "🙂" * 8200}

        local.setattr(type(SEARCH), "schema", oversized_schema)
        result = f.turn(PROMPT, recall(), permissions=allow("keel")).run()
        assert result.reason == "context_limit" and not f.sent

    prompt = PROMPT + "🙂" * 7450
    f.rows = [{"excerpt": "🙂" * 180, "title": "🙂" * 70} for _ in range(3)]
    t = f.turn(
        prompt,
        recall(prompt),
        ask("keel", text="Useful partial."),
        permissions=allow("keel"),
        reuse="turn",
    )
    result = t.run()
    assert result.answer == "Useful partial." and result.reason == "context_limit"
    assert len(f.sent) == 1 and len(f.sent[0]) <= 32 * 1024 and len(f.reads) == 1
    assert json.loads(f.sent[0])["input"][-1] == {"role": "user", "content": prompt}
