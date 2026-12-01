from collections.abc import Sequence

from .models import Feedback, Target, WorkoutPlan
from .ports import AdaptationStrategy


class AdaptationPolicy:
    """Decides how training changes, by picking one strategy per exercise."""

    def __init__(self, strategies: Sequence[AdaptationStrategy]) -> None:
        self._strategies = strategies

    def targets(self, plan: WorkoutPlan, feedback: list[Feedback]) -> list[Target]:
        """Return one target per exercise in the plan."""
        raise NotImplementedError
