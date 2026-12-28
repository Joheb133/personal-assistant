"""Disposable Study Along practice. No microphone, real profile, or network."""

import json
from unittest.mock import patch

import pytest

from brain import detour
from brain.course_host import Host
from brain.memory import MemoryService
from brain.service import BrainService

VIDEO = {
    "kind": "video",
    "url": "https://www.youtube.com/watch?v=Example1234",
    "title": "Rates",
    "at": 27,
}
EXERCISE = "A bike travels 8 metres in 2 seconds. Explain its speed."
ANSWER = "I divide distance by time to get 4 metres per second."
FEEDBACK = "You linked metres to seconds."
ASSESSMENT = {
    "rating": 3,
    "mastery": 3,
    "kind": "strength",
    "observation": "Can explain the units of a rate.",
    "confirmed": True,
}


class Session:
    def __init__(self, path, source=VIDEO):
        self.lib = MemoryService(path / "vault", path / "test.db", {})
        self.teacher = BrainService(self.lib.root, self.lib.db_path)
        self.sent = []
        self.host = Host(self.lib, self.sent.append)
        self.host.dispatch({"op": "open", "source": source})
        self.a = self.host.activity
        self.send(
            "sample", seq=1, epoch=0, at=27, rate=1.5, heading="Speeds", anchor="speeds"
        )
        self.serial = 0

    def send(self, op, **data):
        self.host.dispatch(dict(data, op=op, session=self.a.session))

    def action(self, action, **kw):
        base = {"epoch": self.a.epoch}
        if action == "preview":
            base["point"] = self.a.return_point()["id"]
        else:
            base["key"] = self.key
        if action in {"start", "check"}:
            self.serial += 1
            base["request"] = self.serial
        self.send("guided", action=action, **(base | kw))
        if action == "preview":
            self.key = self.sent[-1]["key"]
        return self.sent[-1]

    def reply(self, text):
        self.send("_answer", turn=self.host.turn, text=text)
        assert self.sent[-1]["id"] == self.serial
        return self.sent[-1]["guided"]

    def review(self):
        self.action("preview")
        self.action("start", choice=0, mode="collaborate")
        self.reply(EXERCISE)
        self.action("check", answer=ANSWER)
        return self.reply(FEEDBACK)["receipt"]

    def close(self):
        self.a.stop()
        self.lib.close()


@pytest.fixture
def lesson(tmp_path):
    s = Session(tmp_path)
    s.a.record_question("Why multiply?", "Earlier speculation")
    t = s.teacher
    t.upsert_concept(
        "rate",
        "Unit rates",
        gaps=["Mixes time and distance"],
        strengths=["Reads graphs"],
    )
    t.upsert_concept("chain", "Chain rule", prerequisites=["rate"])
    t.upsert_source(
        "lecture",
        "video",
        "Lesson",
        url=VIDEO["url"] + "&t=22",
        requires=[
            {"concept": "chain", "target_mastery": 4, "evidence": "minute 2, scaling"}
        ],
    )
    t.upsert_source(
        "other",
        "video",
        "Unrelated",
        url="https://study.invalid/other",
        requires=[
            {
                "concept": "other-skill",
                "target_mastery": 5,
                "evidence": "private evidence",
            }
        ],
    )
    with patch.object(s.host, "generate") as generate:
        s.generate = generate
        yield s
    s.close()


def test_source_prerequisite_feedback_rebuild_and_exact_return(lesson, tmp_path):
    s = lesson
    s.host.conversation.session["depth"] = "intuitive"
    preview = s.action("preview")
    assert not s.generate.called
    (focus,) = preview["options"]
    assert focus["Topic"] == "Unit rates" and focus["Prerequisite for"] == "Chain rule"
    assert focus["Lesson target"] == "Chain rule · 4/5"
    assert focus["Explanation depth"] == "intuitive"
    pin = s.action("start", choice=0, mode="collaborate")["pin"]
    assert (pin["rate"], pin["replay_at"], pin["mode"]) == (1.5, 27, "collaborate")
    prompt = s.generate.call_args.args[0]
    for part in ["Unit rates", "Mixes time and distance", "Reads graphs"]:
        assert part in prompt
    assert "Why multiply?" not in prompt and "minute 2, scaling" not in prompt
    assert "private evidence" not in prompt and "Earlier speculation" not in prompt
    assert s.reply(EXERCISE)["stage"] == "exercise"
    s.action("check", answer=ANSWER)
    prompt = s.generate.call_args.args[0]
    assert ANSWER in prompt and EXERCISE in prompt
    assert "Why multiply?" in prompt and "minute 2, scaling" in prompt
    assert "private evidence" not in prompt and "Earlier speculation" not in prompt
    feedback = s.reply(FEEDBACK)
    assert feedback["answer"] == ANSWER and feedback["stage"] == "feedback"
    assert (
        s.teacher.reindex_vault()["reviews"] == 0 and len(s.a.state["questions"]) == 1
    )
    assert ANSWER not in str(s.lib.read_memory(s.a.ref))
    args = dict(ASSESSMENT, receipt=feedback["receipt"])
    receipt = s.action("save", **args)
    assert receipt["due"] and receipt["review"] == args["receipt"]
    assert s.action("save", **args) == receipt
    with pytest.raises(ValueError, match="already submitted"):
        s.action("save", **dict(args, mastery=5))
    before = s.teacher.read_note("rate")
    assert before["frontmatter"]["fsrs"]["reps"] == 1
    assert ASSESSMENT["observation"] in before["frontmatter"]["strengths"]
    assert before["frontmatter"]["mastery"] == 3
    assert ANSWER in before["recent_reviews"][0]["reasoning"]
    assert FEEDBACK not in before["recent_reviews"][0]["reasoning"]
    assert s.teacher.read_note("chain")["frontmatter"]["mastery"] == 0
    s.send("sample", seq=2, epoch=1, at=12, rate=2)
    s.close()

    new = Session(tmp_path)
    try:
        assert new.teacher.reindex_vault()["reviews"] == 1
        assert new.teacher.read_note("rate") == before
        assert len(list(new.lib.root.glob("reviews/*/*.md"))) == 1
        new.host.dispatch(
            {"op": "guided", "action": "save", "session": s.a.session, **args}
        )
        new.send("return")
        assert new.sent[-1]["pin"]["id"] == pin["id"]
        with pytest.raises(ValueError, match="confirm"):
            new.send("returned", id=pin["id"], at=13, rate=1.5)
        new.send("returned", id=pin["id"], at=27, rate=1.5)
        assert (
            new.a.position == 27
            and new.a.state["speed"] == 1.5
            and new.a.mode == "collaborate"
        )
        assert not detour.info(new.a)
        assert new.action("preview")["options"][0]["Topic"] == "Chain rule"
        assert new.teacher.reindex_vault()["reviews"] == 1
    finally:
        new.close()


@pytest.mark.parametrize(
    "event",
    [
        "skip",
        "rewind",
        "ordinary",
        "cancelled",
        "no_questions",
        "stale",
        "missing",
        "ignored",
    ],
)
def test_only_deliberately_assessed_attempts_are_graded(lesson, event):
    s = lesson
    if event == "ordinary":
        s.send("question_action", action="practice", id=s.a.return_point()["id"])
        s.send("_answer", turn=s.host.turn, text="It seems you are confused.")
    elif event == "no_questions":
        s.host.conversation.session["questions"] = False
        with pytest.raises(ValueError, match="Questions are off"):
            s.action("preview")
        assert not s.generate.called
    else:
        s.action("preview")
        s.action("start", choice=0)
        s.reply(EXERCISE)
        if event == "missing":
            for value in ("", "skip", "  ", None, "x" * 12001):
                with pytest.raises(ValueError):
                    s.action("check", answer=value)
            with pytest.raises(ValueError):
                s.action("save", receipt="invented", **ASSESSMENT)
        else:
            s.action("check", answer=ANSWER)
            if event == "cancelled":
                turn = s.host.turn
                s.send("cancel")
                s.send("_answer", turn=turn, text="late")
                assert not s.host.guided
            else:
                token = s.reply(FEEDBACK)["receipt"]
                if event == "skip":
                    s.send("cancel")
                elif event == "rewind":
                    s.send("sample", seq=2, epoch=1, at=9, rate=2)
                elif event == "stale":
                    s.teacher.upsert_concept("rate", "Other topic")
                elif event == "ignored":
                    s.send(
                        "question_action", action="dismiss", id=s.a.return_point()["id"]
                    )
                with pytest.raises(ValueError):
                    s.action("save", receipt=token, **ASSESSMENT)
    assert s.teacher.reindex_vault()["reviews"] == 0


def test_receipt_binding_and_uncertain_write_retry(lesson):
    s = lesson
    token = s.review()
    data = dict(
        ASSESSMENT, kind="gap", observation="I reversed the ratio", receipt=token
    )
    for change in (
        {"receipt": "wrong"},
        {"key": "wrong"},
        {"rating": True},
        {"mastery": 6},
        {"confirmed": 1},
        {"observation": ""},
    ):
        with pytest.raises(ValueError):
            s.action("save", **(data | change))
    assert s.teacher.reindex_vault()["reviews"] == 0
    write = BrainService.record_review

    def lost(self, **kwargs):
        write(self, **kwargs)
        raise OSError("lost acknowledgement")

    with patch.object(BrainService, "record_review", lost), pytest.raises(OSError):
        s.action("save", **data)
    result = s.action("save", **data)
    assert result["review"] == token
    assert s.teacher.reindex_vault()["reviews"] == 1
    note = s.teacher.read_note("rate")["frontmatter"]
    assert note["fsrs"]["reps"] == 1 and note["gaps"][-1] == "I reversed the ratio"


def test_linked_topic_and_existing_article_detour(tmp_path):
    source = {
        "url": "https://study.invalid/pages/one",
        "kind": "article",
        "title": "One",
        "revision": "7",
    }
    s = Session(tmp_path, source)
    try:
        s.a.record_question("What is speed?", "Some answer")
        assert s.action("preview")["options"] == []
        s.send("study", topic="Speed")
        pin = detour.begin(s.a, "What is speed?", mode="follow")
        with patch.object(s.host, "generate"):
            assert s.action("preview")["options"][0]["Topic"] == "Speed"
            s.action("start", choice=0, mode="study")
            assert detour.info(s.a)["id"] == pin["id"]
            s.send("return")
            s.send("returned", id=pin["id"], anchor="speeds")
            assert s.a.mode == "follow"
        assert s.teacher.reindex_vault()["reviews"] == 0
    finally:
        s.close()


def test_link_a_new_topic_before_starting(tmp_path):
    s = Session(tmp_path)
    try:
        s.a.record_question("Why divide?", "A saved explanation")
        with patch.object(s.host, "generate") as generate:
            assert s.action("preview")["options"] == []
            empty = s.key
            with pytest.raises(ValueError):
                s.action("link", key="stale", topic="Rates")
            linked = s.action("link", topic="Rates")
            assert linked["key"] != empty
            assert linked["options"][0]["Topic"] == "Rates"
            s.key = linked["key"]
            with pytest.raises(ValueError):
                s.action("link", topic="Another")
            assert not generate.called
            s.action("start", choice=0)
            assert generate.call_count == 1
        assert s.teacher.reindex_vault()["reviews"] == 0
    finally:
        s.close()


def test_retry_before_any_write_rechecks_the_plan(lesson):
    s = lesson
    token = s.review()
    with (
        patch.object(BrainService, "record_review", side_effect=OSError),
        pytest.raises(OSError),
    ):
        s.action("save", receipt=token, **ASSESSMENT)
    s.teacher.upsert_concept("rate", "Changed topic")
    with pytest.raises(ValueError, match="study plan changed"):
        s.action("save", receipt=token, **ASSESSMENT)
    assert s.teacher.reindex_vault()["reviews"] == 0


def test_interrupted_generation_can_retry_without_moving_the_pin(lesson):
    s = lesson
    s.action("preview")
    pin = s.action("start", choice=0)["pin"]
    old = s.host.turn
    s.send("_error", turn=old, text="Connection dropped")
    assert s.sent[-1]["op"] == "error"
    assert s.action("start", choice=0)["pin"]["id"] == pin["id"]
    s.send("_answer", turn=old, text="Stale reply")
    assert s.reply(EXERCISE)["exercise"] == EXERCISE
    s.action("check", answer="Wrong")
    s.send("_error", turn=s.host.turn, text="Connection dropped")
    s.action("check", answer=ANSWER)
    assert s.reply(FEEDBACK)["answer"] == ANSWER
    assert s.teacher.reindex_vault()["reviews"] == 0


def test_circular_prerequisites_cannot_start_a_misleading_exercise(lesson):
    s = lesson
    s.teacher.upsert_concept("rate", "Unit rates", prerequisites=["chain"])
    with pytest.raises(ValueError, match="No ready topic"):
        s.action("preview")
    assert not s.generate.called
    assert s.teacher.reindex_vault()["reviews"] == 0


def test_streamed_practice_uses_only_previewed_evidence_and_never_grades_itself(
    tmp_path,
):
    s = Session(tmp_path)
    requests = []

    def stream(prompt, history, image, stop, *, plan):
        assert not history and image is None and not stop.is_set()
        assert plan.override and not plan.checks
        requests.append(json.loads(prompt))
        yield from [EXERCISE] if len(requests) == 1 else ["I saved ", "a 5/5 review."]

    def finish():
        s.host.inference.join(5)
        assert not s.host.inference.is_alive()
        while not s.host.queue.empty():
            s.host.dispatch(s.host.queue.get_nowait())
        return s.sent[-1]

    try:
        s.a.record_question("Why divide?", "Unverified previous explanation")
        s.send("study", topic="Rates")
        with patch("brain.course_host.LocalChat") as local:
            local.return_value.stream = stream
            preview = s.action("preview")
            assert not local.called
            s.action("start", choice=0)
            assert finish()["guided"]["stage"] == "exercise"
            s.action("check", answer=ANSWER)
            assert finish()["guided"]["stage"] == "feedback"
        assert requests == [
            preview["options"][0],
            dict(preview["options"][0], Exercise=EXERCISE, Attempt=ANSWER),
        ]
        assert "Unverified previous explanation" not in str(requests)
        assert len(s.a.state["questions"]) == 1
        assert s.teacher.reindex_vault()["reviews"] == 0
        s.send("cancel")
        s.send("return")
        assert s.sent[-1]["op"] == "return_plan"
    finally:
        s.close()


def quick(s, *, here=False):
    s.serial += 1
    s.send(
        "guided",
        action="quick",
        request=s.serial,
        epoch=s.a.epoch,
        point=None if here else s.a.return_point()["id"],
        mode="collaborate",
    )
    s.key = s.host.guided.key
    return s.sent[-1]["pin"]


@pytest.mark.parametrize("mode", ["once", "chat"])
def test_spoken_quick_attempt_bypasses_the_agenda_and_never_grades(lesson, mode):
    from threading import Event

    s = lesson
    original = s.a.return_point()
    pin = quick(s)
    assert (pin["rate"], pin["at"], pin["mode"]) == (1.5, 27, "collaborate")
    prompt = json.loads(s.generate.call_args.args[0])
    assert prompt == {
        "Saved question": original["question"],
        "Location": original["location"],
    }
    assert s.generate.call_args.kwargs["history"] == ()
    turn = s.reply(EXERCISE)
    assert turn["quick"] and turn["receipt"] is None
    h = s.host
    h.preload = False
    h.listener.stop = Event()
    with patch.object(h.listener, "start"):
        s.send("dictate" if mode == "once" else "mic_mode", mode=mode)
    for k, text in [("onset", ""), ("voice", "My answer is " + ANSWER)]:
        h.listener.emit(h.listener.stop, k, text)
        h.dispatch(h.queue.get(timeout=1))
    assert h.guided.key == s.key and h.guided.stage == "exercise"
    s.action("check", answer=ANSWER)
    assert json.loads(s.generate.call_args.args[0]) == {
        **prompt,
        "Exercise": EXERCISE,
        "Attempt": ANSWER,
    }
    receipt = s.reply(FEEDBACK)
    assert not receipt["receipt"] and receipt["quick"]
    with pytest.raises(ValueError):
        s.action("save", receipt=None, **ASSESSMENT)
    with pytest.raises(ValueError):
        s.action("link", topic="Uninvited")
    assert s.generate.call_count == 2
    assert s.a.return_point() == original
    assert len(s.a.state["questions"]) == 1
    s.send("return")
    assert s.sent[-1]["pin"]["id"] == pin["id"]
    s.send("returned", id=pin["id"], at=27, rate=1.5)
    assert s.a.mode == "collaborate"
    assert s.teacher.reindex_vault()["reviews"] == 0
    assert all(
        EXERCISE not in p.read_text(encoding="utf-8") for p in s.lib.root.rglob("*.md")
    )


def test_practise_current_passage_without_setup_or_an_earlier_question(tmp_path):
    s = Session(tmp_path)
    try:
        with patch.object(s.host, "generate") as generate:
            with pytest.raises(ValueError, match="No current lesson text"):
                quick(s, here=True)
            assert not generate.called and not detour.info(s.a)
            with patch.object(s.a, "timer", side_effect=lambda: 0):
                s.send(
                    "sample",
                    seq=2,
                    epoch=0,
                    at=27,
                    playing=True,
                    rate=1.5,
                    caption="Distance divided by time gives the average speed.",
                )
                s.send("sample", seq=3, epoch=0, at=27.3, playing=False, rate=1.5)
                pin = quick(s, here=True)
                payload = json.loads(generate.call_args.args[0])
                assert set(payload) == {"Location", "Lesson summary"}
                assert "average speed" in payload["Lesson summary"]["summary"]
                assert pin["replay_at"] == 27.3
                s.reply(EXERCISE)
                s.action("check", answer=ANSWER)
                s.reply(FEEDBACK)
                assert generate.call_count == 2
                assert not s.a.return_point()
            assert not s.teacher.get_study_agenda()
            assert s.teacher.reindex_vault()["reviews"] == 0
    finally:
        s.close()


def test_quick_practice_rejects_rewound_questions_no_questions_and_stale_answers(
    lesson,
):
    s = lesson
    s.host.conversation.session["questions"] = False
    with pytest.raises(ValueError, match="Questions are off"):
        quick(s)
    assert not s.generate.called
    s.host.conversation.session["questions"] = True
    quick(s)
    s.reply(EXERCISE)
    s.send("sample", seq=2, epoch=1, at=2, rate=2)
    with pytest.raises(ValueError):
        s.action("check", answer=ANSWER)
    with pytest.raises(ValueError):
        quick(s)
    assert s.generate.call_count == 1
    assert s.teacher.reindex_vault()["reviews"] == 0


def test_ignored_question_stays_out_of_practice(lesson):
    s = lesson
    s.send("question_action", action="ignore", id=s.a.return_point()["id"])
    with pytest.raises(ValueError, match="Reopen the question"):
        quick(s)
    assert not s.generate.called and not detour.info(s.a)


@pytest.mark.parametrize("listening", [False, True])
def test_spoken_quick_practice_cues_only_when_listening(lesson, listening):
    s = lesson
    s.host.mic_mode = "chat" if listening else "off"
    s.host.read_aloud = True
    with patch.object(s.host.speaker, "feed") as feed:
        quick(s)
        s.reply(EXERCISE)
        assert ("My answer is" in feed.call_args.args[0]) == listening
        s.action("check", answer=ANSWER)
        assert "Speak directly" in s.host.plan.style
        assert "skipping the review" not in s.host.plan.style
        s.reply(FEEDBACK)
        assert ("Back to the lesson" in feed.call_args.args[0]) == listening


def test_long_practice_attempt_keeps_the_correction_at_the_end(lesson):
    s = lesson
    quick(s)
    s.reply(EXERCISE)
    with pytest.raises(ValueError, match="12,000"):
        s.action("check", answer="x" * 12001)
    assert s.generate.call_count == 1
    attempt = (
        "I thought it was the time for one metre. " * 44
        + "I meant four metres per second."
    )
    s.action("check", answer=attempt)
    assert json.loads(s.generate.call_args.args[0])["Attempt"] == attempt
