from datetime import date
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator


class Exercise(BaseModel):
    id: str
    name: str
    muscle_group: str
    equipment: str  # "none", "dumbbell", "barbell", ...


class UserProfile(BaseModel):
    goal: Literal["strength", "muscle", "endurance"]
    experience: Literal["beginner", "intermediate", "advanced"]
    equipment: set[str]
    days_per_week: int = Field(ge=1, le=6)


class PlannedExercise(BaseModel):
    exercise_id: str
    sets: int = Field(ge=1, le=6)
    reps: int = Field(ge=1, le=30)


class Session(BaseModel):
    exercises: list[PlannedExercise] = Field(min_length=1)


class WorkoutPlan(BaseModel):
    sessions: list[Session] = Field(min_length=1)

    @model_validator(mode="after")
    def one_prescription_per_exercise(self) -> Self:
        prescriptions: dict[str, PlannedExercise] = {}
        for session in self.sessions:
            for planned in session.exercises:
                if prescriptions.setdefault(planned.exercise_id, planned) != planned:
                    raise ValueError(f"{planned.exercise_id} must have the same sets and reps everywhere")
        return self

    def distinct_exercises(self) -> list[PlannedExercise]:
        """Every exercise once, in the order it first appears.

        The validator above guarantees the same sets and reps wherever an exercise occurs, so one entry stands
        for all.
        """
        first: dict[str, PlannedExercise] = {}
        for session in self.sessions:
            for planned in session.exercises:
                first.setdefault(planned.exercise_id, planned)
        return list(first.values())


class Feedback(BaseModel):
    exercise_id: str
    sets_completed: int = Field(ge=0)
    effort: int = Field(ge=1, le=10)
    pain: bool = False
    day: date = Field(default_factory=date.today)


class Decision(StrEnum):
    PROGRESS = "progress"
    HOLD = "hold"
    DELOAD = "deload"
    REPLACE = "replace"


class Target(BaseModel):
    exercise_id: str
    decision: Decision
    sets: int
    reps: int


class PlanRequest(BaseModel):
    profile: UserProfile
    previous: WorkoutPlan | None = None
    targets: list[Target] = Field(default_factory=list)
    excluded: set[str] = Field(default_factory=set)
    rejection: str | None = None  # why the last attempt failed
