from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

Id = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$")]
Mastery = Annotated[int, Field(ge=0, le=5)]
Rating = Annotated[int, Field(ge=1, le=4)]
Relevance = Literal["active", "interest", "maintenance", "archive"]
Priority = Literal["high", "medium", "low"]
Kind = Literal["pull_request", "course_module", "video", "book", "article"]


def now():
    return datetime.now(UTC)


class CardState(BaseModel):
    model_config = ConfigDict(extra="allow")
    card_id: int | None = None
    state: Literal["new", "learning", "review", "relearning"] = "new"
    step: int | None = None
    due: AwareDatetime | None = None
    stability: float | None = None
    difficulty: float | None = None
    last_review: AwareDatetime | None = None
    reps: int = 0
    lapses: int = 0


class Note(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: Id
    title: str
    domains: list[str] = []
    relevance: Relevance = "active"
    priority: Priority = "medium"
    updated: AwareDatetime = Field(default_factory=now)


class Concept(Note):
    type: Literal["concept"] = "concept"
    prerequisites: list[Id] = []
    mastery: Mastery = 0
    fsrs: CardState = Field(default_factory=CardState)
    gaps: list[str] = []
    strengths: list[str] = []


class Requirement(BaseModel):
    model_config = ConfigDict(extra="allow")
    concept: Id
    target_mastery: Mastery
    evidence: str


class Source(Note):
    type: Literal["source"] = "source"
    kind: Kind
    url: str = ""
    requires: list[Requirement] = []


class Session(Note):
    type: Literal["session"] = "session"
    concepts_touched: list[Id] = []


class Review(BaseModel):
    model_config = ConfigDict(frozen=True)
    type: Literal["review"] = "review"
    review_id: Id
    concept_id: Id
    timestamp: AwareDatetime
    rating: Rating
    mastery_before: Mastery
    mastery_after: Mastery
    new_gaps: list[str] = []
    resolved_gaps: list[str] = []
    new_strengths: list[str] = []
    resolved_strengths: list[str] = []
    fsrs: CardState | None = None


class Gap(Requirement):
    source_id: Id
    gap: int


class AgendaItem(BaseModel):
    id: Id
    title: str
    mastery: Mastery
    due: AwareDatetime | None
    gaps: list[str]
    blocked_by: list[str]
    requirements: list[Gap]
    reason: list[str]
    score: int
