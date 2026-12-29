"""Audio and conversation commands for the study room's controller thread."""

from threading import Event, Thread

from . import speech_models, turbo_assets, voice

AUDIO_COMMANDS = ("audioOptions", "audioSave", "voiceSession")


class TurboSetup:
    """Keep downloads and the native probe off the room's controller thread."""

    def __init__(self):
        self.worker = None
        self.stop = Event()
        self.message = ""
        self.failed = False
        self.previous = {}

    def cancel(self):
        self.stop.set()

    def command(self, op):
        if op == "cancel":
            self.cancel()
        elif op not in ("status", "install"):
            raise ValueError("Choose a Turbo setup action.")
        elif op == "install" and self.worker is None:
            self.message = ""
            self.stop = Event()
            self.worker = Thread(target=self._install, daemon=True)
            self.worker.start()
        elif self.worker is None and not self.failed:
            self.message = ""
        self.previous = None
        return self.poll()

    def _report(self, text):
        self.message = text

    def _install(self):
        try:
            turbo_assets.setup(speech_models.turbo_root(), self.stop, self._report)
            self._report("Testing the local Vulkan GPU…")
            speech_models.load_turbo(stop=self.stop).close()
            if not self.stop.is_set():
                self.failed = False
                self._report("Turbo verified on Vulkan. Save audio to select it.")
        except turbo_assets.TurboError as exc:
            # A cancelled retry says nothing about the previous GPU failure.
            if not self.stop.is_set():
                self.failed = True
            self._report(str(exc))
        except Exception:  # noqa: BLE001 - avoid exposing paths, URLs or driver details
            self.failed = True
            self._report(
                "Turbo setup failed. Check your connection, disk space and file access, then retry."
            )
        if self.stop.is_set():
            self._report(
                turbo_assets.CANCELLED
                + (" Retry verification before saving Turbo." if self.failed else "")
            )

    def poll(self):
        if self.worker is None and self.previous is not None:
            return None
        if self.worker is not None and not self.worker.is_alive():
            self.worker = None
        busy = self.worker is not None
        state = {
            "busy": busy,
            "failed": self.failed,
            "message": "Cancelling setup…"
            if busy and self.stop.is_set()
            else self.message,
            "installed": not busy
            and turbo_assets.available(speech_models.turbo_root()),
            "supported": turbo_assets.supported(),
            "offline": turbo_assets.offline(),
        }
        if state != self.previous:
            self.previous = state
            return state
        return None


def _options(client):
    client.discard_proposals()
    session = {
        "terms": client.terms.get(),
        "cue": client.waiting_cue.get(),
        "preload": not client.cloud and client.preload.get(),
    }
    try:
        choices = voice.audio_options()
    except Exception:  # noqa: BLE001 - drivers are optional, session controls aren't
        return {
            "session": session,
            "error": "Audio devices unavailable. Check your Windows audio setup.",
        }
    # Keep PortAudio descriptors and resolution on the host.
    for key in ("input", "output"):
        choices[key] = {k: choices[key][k] for k in ("options", "selected")}
    if client.practice:
        choices["wake"] = client.listener.wake_phrase
    return {"session": session, "choices": choices}


def _session(client, data):
    cue, preload, terms = data.get("cue"), data.get("preload"), data.get("terms")
    if cue not in ("Off", "Tone") or type(preload) is not bool:
        raise ValueError("Check the feedback and preload settings.")
    if preload and client.cloud:
        raise ValueError("Preloading is only available for local models.")
    if not isinstance(terms, str) or len(terms) > 512:
        raise ValueError("Use up to eight comma-separated spellings.")
    words = [word.strip() for word in terms.split(",") if word.strip()]
    client.discard_proposals()
    client.listener.set_terms(words)
    client.terms.set(", ".join(words))
    client.waiting_cue.set(cue)
    client.preload.set(preload)
    if not preload:
        client.warmup.cancel()
    return {"text": "Conversation settings applied."}


def _save(client, data):
    test = data.get("test")
    if type(test) is not bool or not all(
        isinstance(data.get(key), str) and 0 < len(data[key]) <= 1024
        for key in ("input", "output", "voice", "channel", "pause", "recognizer")
    ):
        raise ValueError("Choose an option for each audio setting.")
    phrase = voice.wake_name(data.get("wake"))
    if data["recognizer"] == turbo_assets.NAME:
        if client.turbo_setup.worker is not None:
            raise ValueError("Wait for Turbo setup to finish before saving.")
        if client.turbo_setup.failed:
            raise ValueError("Retry verification before saving Turbo.")
    try:
        selected = voice.save_audio(
            data["input"],
            data["output"],
            data["channel"],
            data["pause"],
            voice=data["voice"],
            recognizer=data["recognizer"],
            wake=None if client.practice else phrase,
        )
    except ValueError:
        raise
    except Exception:  # noqa: BLE001 - don't forward driver details or file paths
        raise ValueError(
            "Couldn't save audio. Check your devices and try again."
        ) from None

    client.stop_and_cancel()
    client.apply_wake(phrase)
    client.speaker.voice = selected
    client.status.set("Audio saved · mic off")
    if test:
        client.playback_status.set("")
        try:
            client.speaker.feed("This is your selected audio output.", True)
        except (OSError, RuntimeError, ValueError):
            return {
                "wake": phrase,
                "error": "Audio saved · mic off. Couldn't start the output test.",
            }
    return {"wake": phrase, "test": test}


def audio_command(client, action, data):
    request = data.get("request")
    if type(request) is not int or request < 1:
        raise ValueError("Reopen Audio settings.")
    try:
        if action == "audioOptions":
            result = _options(client)
        elif action == "audioSave":
            result = _save(client, data)
        elif action == "voiceSession":
            result = _session(client, data)
        else:
            raise ValueError("Unknown audio command.")
    except ValueError as exc:
        result = {"error": str(exc)}
    return {"request": request, **result}
