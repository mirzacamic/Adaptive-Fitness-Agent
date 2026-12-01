from abc import ABC, abstractmethod

from .models import PlanRequest, WorkoutPlan


class PlanCheck(ABC):
    def __init__(self, next_check: "PlanCheck | None" = None) -> None:
        self._next = next_check

    def run(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        """Return the first violation found, or None if the whole chain passes."""
        violation = self.violation(plan, request)
        if violation or self._next is None:
            return violation
        return self._next.run(plan, request)

    @abstractmethod
    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None: ...
