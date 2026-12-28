"""A user-reviewed text handoff and a single-use, local reply slot.

Only the reply travels through shared memory. The outgoing prompt stays
in the invited panel until the learner copies it. No listener or polling
service is needed; the native host checks its slot while processing events.
"""

import json
import re
import secrets
import struct
import time
from multiprocessing.shared_memory import SharedMemory

TTL = 600
_SIZE = 32768
_HEADER = struct.Struct("!dI")


def preview(question, location, evidence="", explanation=""):
    """Use only the current turn. No history, filenames, URLs or media."""
    return {
        "question": question[:1600],
        "location": location[:200],
        "excerpt": evidence[-900:],
        "explanation": explanation[:900],
    }


def _reply(answer, source, uncertainty):
    result = {}
    for key, text, limit in (
        ("answer", answer, 3000),
        ("source", source, 250),
        ("uncertainty", uncertainty, 500),
    ):
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > limit:
            raise ValueError(f"Provide {key} in 1–{limit} characters.")
        result[key] = text.strip()
    return result


def _name(code):
    if not re.fullmatch("[0-9a-f]{32}", code):
        raise ValueError("Invalid study return code.")
    return "study_reply_" + code


def return_study_answer(code: str, answer: str, source: str, uncertainty: str) -> dict:
    """Return one reply to a user-provided Study Along code. Answer ≤3000 chars,
    source ≤250 (identify T3 and basis), uncertainty ≤500. Only use the reviewed
    prompt. Never retrieve other notes or infer mastery for a handoff."""
    payload = json.dumps(
        _reply(answer, source, uncertainty), ensure_ascii=False
    ).encode()
    try:
        box = SharedMemory(name=_name(code))
    except FileNotFoundError:
        raise ValueError("Study handoff closed. Paste the answer manually.") from None
    try:
        # Two T3 sessions can answer the same copied code concurrently.
        # Exclusive creation protects the slot across independent MCP processes.
        try:
            writer = SharedMemory(name=_name(code) + "_writer", create=True, size=1)
        except FileExistsError:
            raise ValueError("A reply is already in progress.") from None
        try:
            deadline, size = _HEADER.unpack_from(box.buf)
            if size or deadline <= time.monotonic():
                raise ValueError("Study handoff expired or already answered.")
            # Publish length only after writing the complete payload.
            box.buf[_HEADER.size : _HEADER.size + len(payload)] = payload
            struct.pack_into("!I", box.buf, _HEADER.size - 4, len(payload))
            return {"delivered": True}
        finally:
            writer.unlink()
            writer.close()
    finally:
        box.close()


class Handoff:
    def __init__(self):
        self.box = None
        self.code = None
        self.turn = None
        self.reply = None

    def open(self, turn):
        self.close()
        self.code = secrets.token_hex(16)
        self.turn = turn
        self.box = SharedMemory(name=_name(self.code), create=True, size=_SIZE)
        _HEADER.pack_into(self.box.buf, 0, time.monotonic() + TTL, 0)
        return self.code

    def _release(self):
        if self.box is not None:
            self.box.unlink()
            self.box.close()
            self.box = None

    def close(self):
        self._release()
        self.turn = self.code = self.reply = None

    def poll(self):
        if self.box is None:
            return None
        deadline, size = _HEADER.unpack_from(self.box.buf)
        if time.monotonic() >= deadline:
            self._release()  # Manual paste can still target this question.
            return {"op": "handoff_expired"}
        if not size:
            return None
        try:
            raw = bytes(self.box.buf[_HEADER.size : _HEADER.size + size])
            data = json.loads(raw)
            self.reply = _reply(data["answer"], data["source"], data["uncertainty"])
        except (ValueError, KeyError, TypeError):
            return {"op": "handoff_expired"}
        finally:
            self._release()
        return {"op": "handoff_reply", "code": self.code, **self.reply}

    def save(self, activity, code, answer, source, uncertainty):
        if not self.code or code != self.code or self.turn is None:
            raise ValueError("Reopen the handoff for this question.")
        match = next(
            (q for q in activity.state["questions"] if q["id"] == self.turn), None
        )
        if not match:
            raise ValueError("This question is no longer available.")
        if match.get("second_opinion"):
            raise ValueError("This question already has a saved second opinion.")
        reply = _reply(answer, source, uncertainty)
        reply["via"] = "T3 MCP" if reply == self.reply else "Pasted or edited"
        match["second_opinion"] = reply
        try:
            activity.checkpoint()
        except Exception:
            # A failed save must not reappear in an unrelated later checkpoint.
            del match["second_opinion"]
            raise
        self.close()
