"""Speech navigation and driver faults, with no microphone, network or audio output."""

from queue import Queue
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from brain.conversation import Conversation
from brain.coordinator import Coordinator
from brain.playback import Reply, playback_command
from brain.voice import Listener, Speaker


def wait_for(predicate):
    deadline = monotonic() + 3
    while not predicate():
        assert monotonic() < deadline
        sleep(0.005)


@pytest.fixture()
def sound():
    calls, errors = [], Queue()
    faults = set()

    def output(data, rate, stop):
        calls.append(data)
        if len(calls) in faults:
            raise OSError("Disconnected")

    def render(text, *args, **kwargs):
        return text, 24000

    speaker = Speaker(errors.put, output, lambda: SimpleNamespace(create=render))
    speaker._OUTPUT_RETRY = (0,) * 4
    try:
        yield speaker, calls, errors, faults
    finally:
        speaker.close()


def test_optional_waiting_tone_is_once_only_and_never_part_of_replay(sound):
    speaker, calls, errors, _ = sound
    speaker._WAIT_SECONDS = 0.01
    speaker.begin_reply("topic", waiting_cue=True)
    wait_for(lambda: len(calls) == 1)
    assert len(calls[0]) == 3840
    speaker.feed("Ready.", True)
    wait_for(lambda: speaker.reply.cursor == 1)
    assert speaker.reply.pieces == ["Ready."]
    speaker.replay("restart")
    wait_for(lambda: speaker.reply.cursor == 1)
    assert calls[1:] == ["Ready.", "Ready."]
    assert errors.empty()


def test_slow_interruption_and_correction_never_insert_canned_speech(sound):
    speaker, calls, errors, _ = sound
    speaker._WAIT_SECONDS = 0.01
    speaker.begin_reply("Wait, do Romans have a mythology?")
    sleep(0.18)
    assert not calls and not speaker.progress
    speaker.feed("Yes.")
    speaker.feed(" The Romans had stories about their gods.", True)
    wait_for(lambda: speaker.reply.cursor == 1)
    assert calls == ["Yes. The Romans had stories about their gods."]
    speaker.cancel()
    speaker.begin_reply("No, I said siren.")
    speaker.feed("Sirens are from Greek mythology.", True)
    wait_for(lambda: speaker.reply.cursor == 1)
    assert calls[-1] == "Sirens are from Greek mythology." and len(calls) == 2
    assert errors.empty()


def test_pause_between_ideas_keeps_qualifications_and_normal_inflection(sound):
    speaker, calls, _, _ = sound
    plan = Conversation().plan("Explain the sirens.")
    speaker.begin_reply(plan.request, plan=plan)
    speaker.feed("Sirens lured sailors with their song,")
    speaker.feed(" according to Greek myth. Not all accounts agree.")
    speaker.feed("\n")
    speaker.feed("\nImagine hearing a song that makes you forget home.", True)
    wait_for(lambda: speaker.reply.cursor == 2)
    assert calls == [
        "Sirens lured sailors with their song, according to Greek myth.",
        "Not all accounts agree.",
    ]
    assert speaker.reply.held
    speaker.replay("resume")
    wait_for(lambda: speaker.reply.cursor == 3)
    assert calls[-1].startswith("Imagine")


def test_short_first_sentence_doesnt_leave_the_mechanism_unspoken():
    reply = Reply("Why does bread rise?", paced=True)
    reply.append("Yeast feeds on sugars in the dough and releases carbon dioxide gas.")
    reply.append(
        "The gas gets trapped in the stretchy dough, forming bubbles that expand as the loaf warms up in the oven."
    )
    assert not reply.held
    reply.append("For example, a very cold dough will rise more slowly.")
    assert reply.boundary == 2


def test_teaching_holds_playback_and_keeps_real_position(sound):
    speaker, calls, errors, _ = sound
    coord = Coordinator(None)
    coord.start_turn()
    plan = Conversation().plan("Explain recursion.")
    speaker.begin_reply(plan.request, plan=plan)
    speaker.feed("A function calls itself.\n\nEach call")
    wait_for(lambda: speaker.reply.cursor == 1)
    speaker.feed(" solves a smaller problem.\n\nEventually it stops.", True)
    assert calls == ["A function calls itself."]
    assert "smaller" not in speaker.playback_context()
    assert speaker.reply.held and len(speaker.reply.pieces) == 3
    wait_for(lambda: speaker.reply.prepared is not None)
    assert speaker.reply.prepared == (
        1,
        speaker.voice,
        ("Each call solves a smaller problem.", 24000),
    )
    assert len(calls) == 1
    coord.interrupt(speaker)
    coord.empty(speaker, True)
    assert not speaker.resume_suspended()
    assert coord.interpret("Yes please", speaker, True) is None
    coord.control("continue", speaker, True)
    wait_for(lambda: speaker.reply.cursor == 2)
    assert calls[-1] == "Each call solves a smaller problem."
    assert coord.interpret("Yes", speaker, True) is None
    assert coord.interpret("Go on", speaker, True) == ("continue", "")
    assert coord.interpret("Next step", speaker, True) == ("continue", "")
    speaker.replay("last 1")
    wait_for(lambda: len(calls) == 3)
    assert speaker.reply.cursor == 2 and "smaller" in calls[-1]
    coord.control("continue", speaker, True)
    wait_for(lambda: speaker.reply.cursor == 3)
    assert not speaker.reply.held
    assert coord.interpret("Tell me more", speaker, True) is None
    assert calls[-1] == "Eventually it stops."
    assert errors.empty()


def test_quiet_teaching_replays_one_step_and_can_release_future_text(sound):
    speaker, calls, errors, faults = sound
    plan = Conversation().plan("I'm tired. No questions. Explain gravity.")
    speaker.begin_reply(plan.request, plan=plan)
    faults.update(range(1, 5))
    speaker.feed(
        "Gravity pulls objects together.\n\nA related example follows.\n\nAnother detail."
    )
    assert "Resume" in errors.get(timeout=3)
    speaker.replay("resume")
    wait_for(lambda: speaker.reply.cursor == 1)
    assert calls == ["Gravity pulls objects together."] * 5
    speaker.replay("resume")
    wait_for(lambda: speaker.reply.cursor == 2)
    assert calls[-1] == "A related example follows."
    speaker.replay("restart")
    wait_for(lambda: speaker.reply.cursor == 1)
    assert calls[-1] == "Gravity pulls objects together."
    speaker.replay(playback_command("Jarvis, read the rest."))
    speaker.feed("Last step.", True)
    wait_for(lambda: speaker.reply.cursor == 4)
    assert calls[-3:] == ["A related example follows.", "Another detail.", "Last step."]
    assert not speaker.reply.held and all("?" not in x for x in calls)
    assert errors.empty()


def test_media_and_non_teaching_do_not_pause(sound):
    speaker, calls, _, _ = sound
    plan = Conversation().plan("Explain the ending of the movie.")
    speaker.begin_reply(plan.request, plan=plan)
    speaker.feed("One. Two. Three.", True)
    wait_for(lambda: speaker.reply.cursor == 3)
    assert calls == ["One.", "Two.", "Three."]


def test_no_waiting_tone_after_cancellation_or_fast_answer(sound):
    speaker, calls, errors, _ = sound
    speaker.begin_reply("cancelled", waiting_cue=True)
    speaker.cancel()
    speaker.begin_reply("fast")
    reply = speaker.recording
    speaker.feed("Done.", True)
    speaker._WAIT_SECONDS = 0
    speaker._waiting_cue(speaker.stop, reply)
    wait_for(lambda: speaker.reply.cursor == 1)
    assert calls == ["Done."] and speaker.audio.empty()
    assert errors.empty()


def test_reopens_device_for_only_failed_phrase(sound):
    speaker, calls, errors, faults = sound
    faults.update([2, 3])
    speaker.begin_reply("topic")
    speaker.feed("One. Two. Three.", True)
    wait_for(lambda: speaker.reply.cursor == 3)
    assert calls == ["One.", "Two.", "Two.", "Two.", "Three."]
    assert errors.empty()


def test_disconnect_keeps_stream_and_resumes_at_incomplete_phrase(sound):
    speaker, calls, errors, faults = sound
    faults.update(range(2, 6))
    speaker.begin_reply("topic")
    speaker.feed("One. Two.")
    assert "Resume" in errors.get(timeout=3)
    assert speaker.reply.cursor == 1
    speaker.feed(" Three.", True)
    assert len(calls) == 5
    speaker.replay("resume")
    wait_for(lambda: speaker.reply.cursor == 3)
    assert calls[5:] == ["Two.", "Three."]
    speaker.replay("last 2")
    wait_for(lambda: len(calls) == 9)
    assert calls[-2:] == ["Two.", "Three."]
    assert speaker.reply.cursor == 3
    speaker.replay("restart")
    wait_for(lambda: speaker.reply.cursor == 3)
    assert calls[-3:] == ["One.", "Two.", "Three."]


def test_pause_repeat_and_continue_with_pending_tokens(sound):
    speaker, calls, errors, _ = sound
    speaker.begin_reply("topic")
    speaker.feed("First. Sec")
    wait_for(lambda: speaker.reply.cursor == 1)
    speaker.replay("pause")
    speaker.feed("ond. Last")
    speaker.cancel()
    assert calls == ["First."]
    speaker.replay("about first")
    wait_for(lambda: len(calls) == 2)
    speaker.replay("resume")
    wait_for(lambda: speaker.reply.cursor == 3)
    assert calls == ["First.", "First.", "Second.", "Last"]
    speaker.cancel()
    speaker.feed("Audio test.", True)
    wait_for(lambda: len(calls) == 5)
    assert speaker.reply.pieces[-1] == "Last"
    assert errors.empty()
    speaker.close()
    assert speaker.reply is None


def test_long_reply_and_muted_replay(sound):
    speaker, calls, errors, _ = sound
    speaker.begin_reply("topic")
    speaker.feed(" ".join(f"Item {i}." for i in range(120)), True, silent=True)
    assert not calls and not speaker.started
    speaker.replay("restart")
    wait_for(lambda: speaker.reply.cursor == 120)
    assert calls == [f"Item {i}." for i in range(120)]
    assert errors.empty()


def test_navigation_handles_split_sentences_and_video_commands():
    reply = Reply("topic", ["First.", "Long sentence", "about caching.", "Last."], 4)
    assert reply.span(playback_command("Jarvis, repeat the last two sentences.")) == (
        1,
        4,
    )
    assert reply.span(playback_command("Can you repeat the part about caching?")) == (
        1,
        3,
    )
    assert playback_command("Please resume speech.") == "resume"
    assert playback_command("Hey, Athena, please resume speech.") == "resume"
    assert playback_command("Resume speech, yeah.") == "resume"
    assert playback_command("Resume speech, yeah, but what about speed?") is None
    assert playback_command("Restart the answer") == "restart"
    assert playback_command("resume") is None
    assert playback_command("resume", desktop=True) == "resume"
    assert playback_command("Can we restart the course?") is None
    with pytest.raises(ValueError, match="matching"):
        reply.span("about unrelated")


@pytest.mark.parametrize(
    "setting,words,quiet,expected",
    [
        ("Natural", "First", 34, "Complete"),
        ("Quick", "First", 34, "First"),
        ("Natural", "First", 55, "First"),
        ("Relaxed", "First", 55, "Complete"),
        ("Natural", "First and...", 55, "Complete"),
    ],
)
def test_send_only_after_selected_pause(setting, words, quiet, expected):
    pytest.importorskip("webrtcvad")
    listener = Listener(None)
    listener.pause = setting
    decoded = Event()
    events = []

    def decode(result, pcm, stop):
        result.set_result("Complete" if b"B" in pcm else words)
        decoded.set()

    listener._decode = decode

    def stream():
        yield from [b"A" * 640] * 12
        yield from [bytes(640)] * 10
        assert decoded.wait(2)
        yield from [bytes(640)] * (quiet - 10)
        yield from [b"B" * 640] * 12
        yield from [bytes(640)] * 120

    with patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])):
        listener.consume(
            "once", stream(), lambda *args: events.append(args), None, Event()
        )
    assert [event for event in events if event[0] == "voice"] == [("voice", expected)]
