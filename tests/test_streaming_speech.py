"""Exercise streamed read-aloud with text in place of audio and no device."""

from queue import Queue
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from brain.voice import Speaker, spoken_text

OPENING = "The distance doubles,"
TAIL = "so the trip takes twice as long at the same speed."
ANSWER = f"{OPENING} {TAIL}"
WIDTHS = [(1,), (4,), (17,), (3, 13, 1, 6, 17, 2, 9), (100_000,)]


def deltas(text, widths):
    offset = i = 0
    while offset < len(text):
        size = widths[i % len(widths)]
        yield text[offset : offset + size]
        offset += size
        i += 1


def wait_for_cursor(reply, expected):
    deadline = monotonic() + 2
    while reply.cursor != expected:
        assert monotonic() < deadline
        sleep(0.005)


@pytest.fixture()
def speech():
    clips, errors = Queue(), []
    model = SimpleNamespace(create=lambda text, *args, **kwargs: (text, 24000))
    speaker = Speaker(
        errors.append,
        lambda data, rate, stop: clips.put(data),
        lambda: model,
        initial_voice="af_heart",
    )
    try:
        yield speaker, clips, model
    finally:
        speaker.close()
        assert not errors


@pytest.mark.parametrize("width", [1, 4, 17, 72, 500])
def test_opening_is_independent_of_delta_size_and_repeat_keeps_the_sentence(
    speech, width
):
    speaker, clips, _ = speech
    speaker.begin_reply("travel", plan=SimpleNamespace(paced=True))
    second = "The pressure increases, so the gas pushes harder."
    text = f"{ANSWER} {second}"
    for pos in range(0, len(text), width):
        speaker.feed(text[pos : pos + width], pos + width >= len(text))
    assert [clips.get(timeout=2) for _ in range(3)] == [OPENING, TAIL, second]
    reply = speaker.reply
    assert reply.pieces == [OPENING, TAIL, second]
    assert reply.sentence(1) == (0, 2)
    assert not reply.held


def test_release_before_sentence_end_then_suspend_and_resume(speech):
    speaker, clips, _ = speech
    speaker.begin_reply("travel")
    speaker.feed(OPENING)
    speaker.feed(" so")
    assert not speaker.started
    speaker.feed(" the trip takes ")
    assert clips.get(timeout=2) == OPENING
    assert speaker.recording.pieces == [OPENING]
    assert speaker.pending == "so the trip takes "
    wait_for_cursor(speaker.reply, 1)
    assert speaker.suspend()
    speaker.feed("twice as long at the same speed.", True)
    assert clips.empty()
    assert speaker.resume_suspended()
    assert clips.get(timeout=2) == TAIL


@pytest.mark.parametrize(
    "head, tail",
    [
        ("A cache stores previous results,", "so the next request can skip the work."),
        ("The pressure increases,", "which means the gas pushes harder."),
        ("Sound travels through air,", "so the vibration reaches your ear."),
    ],
)
def test_uneven_continuations_are_also_available_for_muted_replay(speech, head, tail):
    speaker, clips, _ = speech
    speaker.begin_reply("lesson")
    for part in (" ", head[:-1], head[-1] + " " + tail[:2], tail[2:-4], tail[-4:]):
        speaker.feed(part, silent=True)
    speaker.feed("", True, silent=True)
    assert not speaker.started and speaker.reply.pieces == [head, tail]
    speaker.replay("restart")
    assert [clips.get(timeout=2) for _ in range(2)] == [head, tail]


@pytest.mark.parametrize(
    "answer",
    [
        "Yes. The distance doubles, so the trip takes twice as long.",
        "Of course, the distance doubles, so the trip takes twice as long.",
        "It works, so the next step is easy.",
        "If the distance doubles, so does the time.",
        "When the pressure increases, so does the temperature.",
        "The first two examples, and the final example all agree.",
        "The previous results, and the current results are similar.",
        "The result depends on, and the answer follows from, that assumption.",
        "The distance doubles, but only if the speed stays the same.",
        "The first layer is frozen; and the next layer is still warm.",
        "The distance doubles, and only if the speed stays the same.",
        "The distance doubles, and the only exception is a detour.",
        "The distance doubles, so long as the speed stays the same.",
        "The distance doubles, unless the driver slows down.",
        "The distance doubles, according to one estimate.",
        "The distance is 1,200.5 metres, so the estimate is wrong.",
        "Dr. Jones found 3.14, so the estimate is close.",
        "The U.S. average rises, so the mean changes.",
        "The value rises, e.g. from two to four.",
        "**The distance doubles, so the trip takes twice as long.**",
        "`The distance doubles, so the trip takes twice as long.`",
        "[The distance doubles, so the trip takes longer](https://example.org/a,b).",
        "[A longer trip. Why?](https://example.org/a,b) explains the change.",
        "See https://example.org/a,b for the full explanation.",
    ],
)
def test_wait_for_sentence_and_preserve_spoken_text(speech, answer):
    speaker, clips, _ = speech
    speaker.begin_reply("careful")
    for char in answer:
        speaker.feed(char)
    speaker.feed("", True)
    assert speaker.reply.pieces == [spoken_text(answer)]
    assert clips.get(timeout=2) == spoken_text(answer)


@pytest.mark.parametrize("widths", WIDTHS)
@pytest.mark.parametrize(
    "answer",
    [
        "The formula is correct, and it holds only for positive integers.",
        "The result is reliable, and this statement is true only in a vacuum.",
        "The formula is correct, so it holds only for positive integers.",
        "The formula is correct, which means it only applies to positive numbers.",
    ],
)
def test_qualification_cannot_be_repeated_as_an_unqualified_answer(
    speech, widths, answer
):
    speaker, clips, _ = speech
    speaker.begin_reply("math")
    for part in deltas(answer[:-1], widths):
        speaker.feed(part)
        assert not speaker.recording.pieces and not speaker.started
    assert speaker.replay("last 1") == "No answer to replay yet."
    speaker.feed(".", True)
    assert clips.get(timeout=2) == answer


@pytest.mark.parametrize("widths", WIDTHS)
@pytest.mark.parametrize(
    "first, second",
    [
        ("Call the missing side x.", "Use the two lengths you know."),
        ("The answer is option B.", "Use the two lengths you know."),
        ("Put the value in column A.", "Use the two lengths you know."),
        ("Choose a point in [0, 1).", "Use the two lengths you know."),
        ("The answer is option B.", "U.S. measurements use a different scale."),
        ("The answer is option B.", "E.g., try converting inches to feet."),
        ("The answer is option B.", "J. J. Thomson discovered the electron."),
        ("Call the missing side X.", "U.S. measurements use a different scale."),
        ("Call the missing side X.", "J. J. Thomson discovered the electron."),
        ("Begin with part A.", "J. J. Thomson discovered the electron."),
        ("Begin with step A.", "J. J. Thomson discovered the electron."),
        ("Mark point A.", "J. J. Thomson discovered the electron."),
        ("First mark point A.", "J. J. Thomson discovered the electron."),
        ("Put the value in column A.", "J. R. R. Tolkien comes next."),
    ],
)
def test_math_endings_preserve_paragraph_pause_and_sentence_replay(
    speech, widths, first, second
):
    speaker, clips, _ = speech
    for separator in ("\n\n", " "):
        speaker.begin_reply("math", plan=SimpleNamespace(paced=True))
        for part in deltas(first + separator + second, widths):
            speaker.feed(part)
        speaker.feed("", True)
        assert clips.get(timeout=2) == first
        reply = speaker.reply
        assert reply.pieces == [first, second]
        # A three-word lead-in plays through even at a paragraph break.
        # Its sentence boundary still matters for repeat-last.
        if separator == "\n\n" and first != "Mark point A.":
            assert reply.boundary == 1
            wait_for_cursor(reply, 1)
            speaker.replay("resume")
        else:
            assert not reply.held
        assert clips.get(timeout=2) == second
        wait_for_cursor(reply, 2)
        speaker.replay("last 1")
        assert clips.get(timeout=2) == second
        assert clips.empty()
        speaker.cancel()


@pytest.mark.parametrize("widths", WIDTHS)
@pytest.mark.parametrize(
    "answer, expected",
    [
        (
            "J. J. Thomson discovered the electron.",
            "J. J. Thomson discovered the electron.",
        ),
        ("Read J. R. R. Tolkien next.", "Read J. R. R. Tolkien next."),
        (
            "At this point J. J. Thomson proposed his model.",
            "At this point J. J. Thomson proposed his model.",
        ),
        (
            "On the other side J. J. Thomson argued for particles.",
            "On the other side J. J. Thomson argued for particles.",
        ),
        (
            "Read [How does f(x) work?](https://example.invalid/SYNTHETICEND) for details.",
            "Read How does f(x) work? for details.",
        ),
    ],
)
def test_initials_and_link_labels_stay_in_the_replayed_sentence(
    speech, widths, answer, expected
):
    speaker, clips, _ = speech
    speaker.begin_reply("lesson")
    for part in deltas(answer, widths):
        speaker.feed(part)
    speaker.feed("", True)
    assert speaker.reply.pieces == [expected]
    assert clips.get(timeout=2) == expected
    wait_for_cursor(speaker.reply, 1)
    speaker.replay("last 1")
    assert clips.get(timeout=2) == expected
    assert clips.empty()


@pytest.mark.parametrize("widths", WIDTHS)
@pytest.mark.parametrize("markdown", [False, True])
def test_url_removed_before_early_and_hard_splits_and_from_context(
    speech, widths, markdown
):
    speaker, clips, _ = speech
    prefix = "The cache stores a copy of the page, so you can check the original at "
    for size in (102, 3000):
        url = "https://example.invalid/path?query=" + "a" * size + "SYNTHETICEND"
        target = f"[the source]({url})." if markdown else url
        expected = prefix + ("the source." if markdown else "link")
        speaker.begin_reply("Explain " + url)
        for part in deltas(prefix + target, widths):
            speaker.feed(part)
            assert len(speaker.pending) <= 170
            assert len(speaker._link_prefix) <= 12
        speaker.feed("", True)
        reply = speaker.reply
        assert " ".join(reply.pieces) == expected
        for attempt in range(2):
            assert " ".join(clips.get(timeout=2) for _ in reply.pieces) == expected
            wait_for_cursor(reply, len(reply.pieces))
            assert "SYNTHETICEND" not in speaker.playback_context()
            if attempt == 0:
                speaker.replay("restart")
        speaker.cancel()
        hint = speaker.resume_hint("continue")
        assert hint and "SYNTHETICEND" not in hint


@pytest.mark.parametrize("widths", WIDTHS)
def test_link_scheme_crossing_the_hard_limit_never_exposes_the_suffix(speech, widths):
    speaker, _, _ = speech
    for scheme in ("http://", "HTTPS://", "ftp://", "www."):
        for split in range(1, len(scheme)):
            speaker.begin_reply("links")
            text = "p" * (170 - split) + scheme + "example.invalid/(a)?private"
            for part in deltas(text, widths):
                speaker.feed(part, silent=True)
            speaker.feed(
                " and [read this](https://example.invalid/a(b)c).", True, silent=True
            )
            joined = " ".join(speaker.reply.pieces)
            assert "example" not in joined and "private" not in joined
            assert joined.endswith("and read this.")


def test_link_state_survives_suspension_but_never_crosses_turns_or_asides(speech):
    speaker, clips, _ = speech
    speaker.begin_reply("first")
    speaker.feed("Read [the chart](HTTPS://example.invalid/" + "x" * 5000)
    speaker.aside("See http://example.invalid/" + "y" * 5000 + " now.")
    assert clips.get(timeout=2) == "See link now."
    speaker.feed("private). Then compare.", True)
    assert speaker.reply.pieces == ["Read the chart.", "Then compare."]
    speaker.cancel()
    speaker.begin_reply("second")
    speaker.feed("See www.example.invalid/private")
    speaker.cancel()
    assert speaker.reply.pieces == ["See link"]
    speaker.begin_reply("third")
    speaker.feed("Fresh start.", True)
    assert clips.get(timeout=2) == "Fresh start."


def test_long_continuation_can_queue_before_end_with_no_new_lesson_step(speech):
    speaker, clips, _ = speech
    speaker.begin_reply("travel", plan=SimpleNamespace(paced=True))
    answer = ANSWER[:-1] + " even if the driver follows another route."
    speaker.feed(answer[:-12])
    assert clips.get(timeout=2) == OPENING
    assert clips.get(timeout=2) == "so the trip takes twice as long"
    speaker.feed(answer[-12:] + "\n\nImagine a different trip.", True)
    assert speaker.reply.boundary == 3
    assert " ".join(speaker.reply.pieces[:3]) == answer
    assert speaker.reply.sentence(2) == (0, 3)


@pytest.mark.parametrize("cancel", [True, False])
def test_inflight_opening_and_tail_obey_cancellation_or_withdrawal(speech, cancel):
    speaker, clips, model = speech
    started, release, allowed = Event(), Event(), Event()
    allowed.set()

    def create(text, *args, **kwargs):
        started.set()
        assert release.wait(2)
        return text, 24000

    model.create = create
    speaker.begin_reply("travel", can_play=allowed.is_set)
    speaker.feed(ANSWER)
    assert started.wait(2)
    reply = speaker.reply
    if cancel:
        speaker.cancel()
    else:
        allowed.clear()
        speaker.feed("", True)
        release.set()
        assert speaker.stop.wait(2)
        assert speaker.replay("resume") == "Turn permission changed."
        speaker.cancel()
    speaker.begin_reply("replacement")
    speaker.feed("Next answer.", True)
    release.set()
    assert clips.get(timeout=2) == "Next answer."
    assert not reply.cursor
