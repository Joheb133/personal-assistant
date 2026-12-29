"""Exercise both speech workers with synthetic clips and no audio devices."""

from queue import Queue
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain.room_calibration import blocked
from brain.voice import Speaker


@pytest.fixture
def room():
    errors = Queue()
    model = SimpleNamespace(create=lambda text, *a, **kw: (text, 24000))
    speaker = Speaker(
        errors.put, Mock(), Mock(return_value=model), initial_voice="test"
    )
    stopped = Event()
    stopped.set()
    try:
        yield SimpleNamespace(
            speaker=speaker,
            errors=errors,
            listener=SimpleNamespace(stop=stopped),
            turbo_setup=SimpleNamespace(worker=None),
            model_settings=SimpleNamespace(pending=False),
            dictating=False,
            mic_mode="off",
            heard_origin=None,
            append_draft=None,
            dictated="",
            current_review=lambda: None,
            context=SimpleNamespace(pending=None),
            session=SimpleNamespace(window=None),
            shortcuts=Mock(get=lambda: False),
            running_turn=None,
            native=None,
            coordinator=SimpleNamespace(side=None, work=None),
        )
    finally:
        speaker.close()


def assert_idle(room):
    for stage in (room.speaker.text, room.speaker.audio):
        with stage.all_tasks_done:
            assert stage.all_tasks_done.wait_for(
                lambda q=stage: not q.unfinished_tasks, 2
            )
        assert stage.empty()
    assert not room.speaker.playback_pending()
    assert not blocked(room)


@pytest.mark.parametrize("retry", ["warm", "wake", "reply"])
def test_immediate_failure_releases_warmup_and_allows_retry(room, monkeypatch, retry):
    speaker = room.speaker
    start = speaker._start

    def fail_before_enqueue():
        start()
        assert speaker.stop.wait(2)

    with monkeypatch.context() as patch:
        patch.setattr(speaker.factory, "side_effect", OSError("private setup detail"))
        patch.setattr(speaker, "_start", fail_before_enqueue)
        speaker.warm()
        assert (
            room.errors.get(timeout=2) == "Kokoro unavailable. Check local voice setup."
        )
        assert not speaker.started and speaker.stop.is_set()
        assert_idle(room)
    failed = speaker.stop
    if retry == "wake":
        speaker.wake_cue()
    else:
        if retry == "warm":
            speaker.warm()
        else:
            speaker.begin_reply("Fresh topic")
        speaker.feed("Fresh reply.", True)
    assert_idle(room)
    assert failed.is_set() and not speaker.stop.is_set()
    expected = "Yes?" if retry == "wake" else "Fresh reply."
    speaker.output.assert_called_once_with(expected, 24000, speaker.stop)


def test_delayed_failure_releases_both_queues_and_preserves_resume(room):
    speaker = room.speaker
    release = Event()

    def fail():
        release.wait(3)
        raise OSError

    speaker.factory.side_effect = fail
    speaker._WAIT_SECONDS = 0
    try:
        speaker.begin_reply("Topic", waiting_cue=True)
        with speaker.audio.not_empty:
            assert speaker.audio.not_empty.wait_for(lambda: speaker.audio.queue, 2)
        speaker.feed("First phrase. Second phrase.")
        speaker.wake_cue()
        assert "playback" in blocked(room)
    finally:
        release.set()
    assert "Kokoro unavailable" in room.errors.get(timeout=2)
    speaker.warm()
    speaker.feed(" Third phrase.", True)
    assert_idle(room)
    speaker.factory.assert_called_once()
    speaker.output.assert_not_called()
    assert speaker.reply.cursor == 0
    speaker.factory.side_effect = None
    speaker.replay("resume")
    assert_idle(room)
    assert [call.args[0] for call in speaker.output.call_args_list] == [
        "First phrase.",
        "Second phrase.",
        "Third phrase.",
    ]
    assert speaker.reply.cursor == 3 and room.errors.empty()


@pytest.mark.parametrize("failure", ["launch", "factory"])
def test_failed_cancelled_startup_does_not_discard_new_owner(
    room, monkeypatch, failure
):
    speaker = room.speaker
    entered, release = Event(), Event()

    def fail():
        entered.set()
        release.wait(3)
        raise RuntimeError

    if failure == "launch":
        worker = Mock()
        worker.start.side_effect = fail
        monkeypatch.setattr("brain.voice.Thread", Mock(return_value=worker))
    else:
        speaker.factory.side_effect = fail
    request = Thread(target=speaker.feed, args=("Cancelled.", True))
    request.start()
    try:
        assert entered.wait(2)
        speaker.cancel()
        monkeypatch.setattr("brain.voice.Thread", Thread)
        speaker.factory.side_effect = None
        speaker.feed("Current.", True)
        assert "playback" in blocked(room)
    finally:
        release.set()
        request.join(2)
    assert not request.is_alive()
    assert_idle(room)
    speaker.output.assert_called_once_with("Current.", 24000, speaker.stop)
    assert not speaker.stop.is_set() and room.errors.empty()


def test_render_launch_failure_skips_waiting_tone_and_preserves_reply(
    room, monkeypatch
):
    speaker = room.speaker
    with monkeypatch.context() as patch:
        worker = Mock()
        worker.start.side_effect = RuntimeError
        patch.setattr("brain.voice.Thread", Mock(return_value=worker))
        speaker.begin_reply("Topic", waiting_cue=True)
        speaker.feed("Saved reply.", True)
        worker.start.assert_called_once()
    assert "Kokoro unavailable" in room.errors.get_nowait()
    assert_idle(room)
    speaker.replay("resume")
    assert_idle(room)
    speaker.output.assert_called_once_with("Saved reply.", 24000, speaker.stop)


def test_waiting_tone_cannot_arrive_after_failure_cleanup(room, monkeypatch):
    speaker = room.speaker
    speaker.begin_reply("Topic")
    speaker.factory.side_effect = OSError

    def timeout_then_fail(delay):
        # The cue timer expired just before startup failed.
        speaker.warm()
        assert "Kokoro unavailable" in room.errors.get(timeout=2)
        return False

    monkeypatch.setattr(speaker.stop, "wait", timeout_then_fail)
    speaker._waiting_cue(speaker.stop, speaker.recording)
    assert_idle(room)
    speaker.output.assert_not_called()


@pytest.mark.parametrize("stage", ["queued", "synthesis", "dequeued", "playing"])
def test_calibration_waits_for_real_work_at_each_handoff(room, stage, monkeypatch):
    speaker = room.speaker
    entered, release = Event(), Event()

    def hold(value):
        entered.set()
        assert release.wait(3)
        return value

    model = speaker.factory.return_value
    if stage == "queued":
        speaker.factory.side_effect = lambda: hold(model)
    elif stage == "synthesis":
        model.create = lambda text, *a, **kw: hold((text, 24000))
    elif stage == "dequeued":
        get = speaker.audio.get
        monkeypatch.setattr(speaker.audio, "get", lambda **kw: hold(get(**kw)))
    else:
        speaker.output.side_effect = lambda *args: hold(None)
    try:
        speaker.feed("A reply.", True)
        assert entered.wait(2)
        assert speaker.speaking.is_set() == (stage == "playing")
        assert speaker.playback_pending() and "playback" in blocked(room)
    finally:
        release.set()
    assert_idle(room)
    speaker.output.assert_called_once_with("A reply.", 24000, speaker.stop)
    assert room.errors.empty()
