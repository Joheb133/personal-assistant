"""Audio and conversation commands for the study room's controller thread."""

from . import voice

AUDIO_COMMANDS = ("audioOptions", "audioSave", "voiceSession")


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
