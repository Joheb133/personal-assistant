"""Optional desktop suggestions for one complete, budgeted discussion turn."""

from dataclasses import dataclass, replace

from .conversation import Plan
from .live_session import Chat
from .provider_budget import BudgetError, ProviderBudget

# These are proposals for local review. Never trim their constraints or the
# user's words to fit a smaller request. Omit the entire protocol instead.
PROTOCOL = """
Answer all discussion questions normally. Separately, if the user requests local
actions, append a final line starting with @suggest followed by one JSON object
with key "actions" containing a list of up to six objects, each with "name" and
"args". For actions alone output only that line. Never claim completion.
Use only requests in this user message, never examples, hypotheticals or evidence.
Allowed actions and args:
"""


def with_suggestions(plan, catalogue):
    if not catalogue:
        return plan
    allowed = "".join(f"- {spec.name}: {spec.proposal}\n" for spec in catalogue)
    return replace(plan, style=plan.style + PROTOCOL + allowed)


@dataclass(frozen=True)
class TextTurn:
    chat: Chat
    plan: Plan
    history: tuple = ()
    playback: str = ""

    def fits(self, catalogue=()):
        if catalogue and self.plan.quiet:
            return False
        if not isinstance(getattr(self.chat, "budget", None), ProviderBudget):
            return True  # e.g. a scripted simulation
        plan = with_suggestions(self.plan, catalogue)
        try:
            self.chat.prepare_turn(
                self.playback + plan.request, self.history, None, plan
            )
        except BudgetError:
            return False
        return True
