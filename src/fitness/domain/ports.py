from abc import abstractmethod
from typing import Protocol

from .models import Feedback, PlannedExercise, PlanRequest, Target, UserProfile, WorkoutPlan


class GenerationFailed(Exception):
    """The generator could not deliver a plan. The message says why."""


class PlanGenerator(Protocol):
    @abstractmethod
    def generate(self, request: PlanRequest) -> WorkoutPlan:
        """Return a plan or raise GenerationFailed. No other exception may escape."""


class TrainingRepository(Protocol):
    @abstractmethod
    def save_profile(self, profile: UserProfile) -> None: ...

    @abstractmethod
    def load_profile(self) -> UserProfile | None: ...

    @abstractmethod
    def save_plan(self, plan: WorkoutPlan) -> None: ...

    @abstractmethod
    def latest_plan(self) -> WorkoutPlan | None: ...

    @abstractmethod
    def add_feedback(self, items: list[Feedback]) -> None: ...

    @abstractmethod
    def all_feedback(self) -> list[Feedback]: ...


class AdaptationStrategy(Protocol):
    @abstractmethod
    def matches(self, planned: PlannedExercise, feedback: Feedback) -> bool: ...

    @abstractmethod
    def target(self, planned: PlannedExercise) -> Target: ...
