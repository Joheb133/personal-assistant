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
    speaker.feed(" the trip takes")
    assert clips.get(timeout=2) == OPENING
    assert speaker.recording.pieces == [OPENING]
    assert speaker.pending == "so the trip takes"
    deadline = monotonic() + 2
    while not speaker.reply.cursor:
        assert monotonic() < deadline
        sleep(0.005)
    assert speaker.suspend()
    speaker.feed(" twice as long at the same speed.", True)
    assert clips.empty()
    assert speaker.resume_suspended()
    assert clips.get(timeout=2) == TAIL


@pytest.mark.parametrize(
    "head, tail",
    [
        ("A cache stores previous results,", "so the next request can skip the work."),
        ("The pressure increases,", "which means the gas pushes harder."),
        ("The first layer is frozen;", "and the next layer is still warm."),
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
