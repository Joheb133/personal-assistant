"""Independent expected projections for the multi-discussion evidence replay."""

from datetime import timedelta

from brain.lesson import Exchange
from scripts.lesson_replay import EVENING, MORNING

STATES = ("task", "continued", "feedback", "changed", "conflict")
# First attempt, incompatible statement, later independent demonstration.
EXAMPLES = {
    "cache": (
        "Each new query requires rebuilding the earlier keys.",
        "Each new query does not require rebuilding the earlier keys.",
        "The scores can change because a new query is compared with the stored keys.",
    ),
    "fractions": (
        "Adding pieces always adds the denominators.",
        "Adding pieces does not add the denominators.",
        "A half covers three sixths because each half splits into three equal pieces.",
    ),
    "search": (
        "Binary search works on shuffled names.",
        "Binary search does not work on shuffled names.",
        "I can discard the earlier names because a sorted list puts them before the middle name.",
    ),
    "scale": (
        "Doubling the sides doubles the area.",
        "Doubling the sides does not double the area.",
        "A three by three square has nine tiles because there are three in each of three rows.",
    ),
    "probability": (
        "Previous tosses change the odds on the next independent toss.",
        "Previous tosses do not change the odds on the next independent toss.",
        "I can extend any sequence with either outcome because the coin is fair and independent.",
    ),
    "recursion": (
        "The earliest waiting caller resumes first.",
        "The earliest waiting caller does not resume first.",
        "The inner caller continues first because it was the last one to pause.",
    ),
}


def save(service, subject, state, case):
    task, analogy, question, feedback, _ = case
    old, correction, demonstration = EXAMPLES[subject]
    name = f"{subject}-{state}"
    result = service.capture_deferred_task(
        task, MORNING.replace(hour=0).isoformat(), name, "desktop"
    )
    ref = result["ref"]
    expected = {"lesson_task": task}

    def add(i, words, *, question="", feedback="", change=False):
        at = EVENING + timedelta(seconds=i * 10)
        exchange = Exchange(
            f"{name}-{i}", at.isoformat(), f"Unrelated neurology. {words} {question}"
        )
        if feedback:
            exchange = exchange.answered(
                feedback + " unrelated-tutor", at=at + timedelta(seconds=1)
            )
        action = "reconsider" if change else "append" if i else "save"
        kw = {
            "exchange": exchange,
            "reasoning": words,
            "question": question,
            "feedback": feedback,
        }
        before = service.read_memory(ref)
        after = service.edit_lesson(ref, before["revision"], action, **kw)
        assert service.edit_lesson(ref, after["revision"], action, **kw) == after

    if state in ("continued", "feedback"):
        # In the first condition the reply applied only to the initial example.
        add(
            0,
            analogy,
            question=question,
            feedback=feedback if state == "continued" else "",
        )
        add(1, demonstration, feedback=feedback if state == "feedback" else "")
        expected.update(
            learner_analogy=analogy,
            open_question=question,
            learner_explanation=demonstration,
        )
        if state == "feedback":
            expected["tutor_feedback"] = feedback
    elif state == "changed":
        add(0, old, question=question, feedback=feedback)
        add(1, correction, change=True)
        add(2, demonstration)
        expected.update(
            learner_correction=correction, learner_explanation=demonstration
        )
    elif state == "conflict":
        add(0, old)
        add(1, correction)
        add(2, "I am unsure about this.")
        expected.update(
            conflicting_statements=[old, correction],
            self_assessment="I am unsure about this.",
        )
    else:
        assert state == "task"
    return ref, expected
