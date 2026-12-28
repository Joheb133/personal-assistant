import gc

import pytest


@pytest.fixture(autouse=True)
def isolate_personal_sources(monkeypatch):
    """Developer settings must never import private legacy notes into test indexes."""
    for key in ("AI_TEACHER_LEGACY_VAULTS", "AI_TEACHER_LOCAL_MODEL"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(scope="session")
def _tk_interpreter():
    """Use one Tcl interpreter. Every GUI test owns a separate hidden Toplevel."""
    tk = pytest.importorskip("tkinter")
    root = tk.Tk()
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


@pytest.fixture(params=["buffered", "detecting", "fresh"])
def captured_yes(request, monkeypatch):
    """Deliver real input blocks with a synthetic transcript and no audio device."""
    from itertools import islice
    from threading import Event
    from time import sleep

    import webrtcvad

    from brain import voice

    def recognise(listener, display):
        tag = listener.stop = Event()
        mic = voice.MicBuffer()
        if request.param == "fresh":
            display()
        # A full 20 ms block after the last client command (or fresh display),
        # even on a coarse Windows clock.
        sleep(0.05)
        for _ in range(12):
            mic.receive(b"A" * 640, 320, None, None)
        if request.param == "buffered":
            display()

        def detect(frames):
            if request.param == "detecting":
                display()
            return True

        def send(key, text=""):
            listener.emit(tag, key, text)

        def blocks():
            stream = voice.input_blocks(mic, 1, tag, send)
            yield from islice(stream, 12)
            for _ in range(55):
                mic.receive(bytes(640), 320, None, None)
                yield next(stream)

        monkeypatch.setattr(webrtcvad.Vad, "is_speech", lambda _, b, rate: bool(b[0]))
        monkeypatch.setattr(voice, "likely_speech", detect)
        monkeypatch.setattr(listener.engine, "words", lambda pcm: "Yes.")
        listener.consume("chat", blocks(), send, None, tag)
        return request.param == "fresh"

    return recognise


@pytest.fixture(params=["device", "queue"])
def interrupted_confirmation(request, monkeypatch):
    """Lose the correction in a reply after the client has heard its onset."""
    from itertools import islice
    from threading import Event
    from time import sleep
    from types import SimpleNamespace

    import webrtcvad

    from brain import voice

    def recognise(listener):
        tag = listener.stop = Event()
        mic = voice.MicBuffer()
        events = []

        def send(key, text=""):
            listener.emit(tag, key, text)
            events.append(key)

        def blocks():
            stream = voice.input_blocks(mic, 1, tag, send)
            for _ in range(12):
                mic.receive(b"A" * 640, 320, None, None)
            yield from islice(stream, 12)
            assert "onset" in events
            if request.param == "queue":
                mic.receive(b"B" * 640, 320, None, None)
                for _ in range(25):
                    mic.receive(bytes(640), 320, None, None)
                yield from islice(stream, 25)
            else:
                mic.receive(bytes(640), 320, None, SimpleNamespace(input_overflow=True))
                yield next(stream)
            for _ in range(55):
                mic.receive(bytes(640), 320, None, None)
                yield next(stream)

        monkeypatch.setattr(webrtcvad.Vad, "is_speech", lambda _, b, rate: bool(b[0]))
        monkeypatch.setattr(voice, "likely_speech", lambda frames: True)
        monkeypatch.setattr(
            listener.engine, "words", lambda pcm: "Cancel." if b"B" in pcm else "Yes."
        )
        # Record after the displayed confirmation, including the first 20 ms.
        sleep(0.05)
        listener.consume("chat", blocks(), send, None, tag)
        return events

    return recognise


@pytest.fixture
def desktop(_tk_interpreter):
    """Keep Tk finalizers off worker threads that happen to trigger collection."""
    enabled = gc.isenabled()
    gc.disable()
    try:
        gc.collect()
        yield _tk_interpreter
    finally:
        gc.collect()
        if enabled:
            gc.enable()
