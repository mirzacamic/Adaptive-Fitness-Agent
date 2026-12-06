"""The checks every new plan must pass before it is saved, linked as a Chain of Responsibility.

The LLM proposes, the code decides. Each check looks for one kind of mistake. Its message goes back to the
generator as the reason for the next attempt, so it names every problem of its kind at once.
"""

from abc import ABC, abstractmethod

from .catalogue import ExerciseCatalogue
from .models import Decision, PlannedExercise, PlanRequest, WorkoutPlan


class PlanCheck(ABC):
    """One link of the chain: finds one kind of mistake, or hands the plan on to the next check."""

    def __init__(self, next_check: "PlanCheck | None" = None) -> None:
        self._next = next_check

    def run(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        """Return the first violation found, or None if the whole chain passes."""
        violation = self.violation(plan, request)
        if violation or self._next is None:
            return violation
        return self._next.run(plan, request)

    @abstractmethod
    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        """Return a message that names every problem of this kind, or None if there is none."""


class KnownExerciseCheck(PlanCheck):
    """Every exercise exists in the catalogue. Catches exercises the LLM invented."""

    def __init__(self, catalogue: ExerciseCatalogue, next_check: PlanCheck | None = None) -> None:
        super().__init__(next_check)
        self._catalogue = catalogue

    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        unknown = [exercise_id for exercise_id in _exercises(plan) if self._catalogue.get(exercise_id) is None]
        if unknown:
            return f"Unknown exercises: {', '.join(unknown)}. Use only exercises from the catalogue."
        return None


class EquipmentCheck(PlanCheck):
    """The user owns what every exercise needs. Exercises without equipment always fit."""

    def __init__(self, catalogue: ExerciseCatalogue, next_check: PlanCheck | None = None) -> None:
        super().__init__(next_check)
        self._catalogue = catalogue

    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        usable = {exercise.id for exercise in self._catalogue.available(request.profile.equipment)}
        unusable = []
        for exercise_id in _exercises(plan):
            exercise = self._catalogue.get(exercise_id)
            # An unknown exercise is KnownExerciseCheck's business, so this check also works on its own.
            if exercise is not None and exercise_id not in usable:
                unusable.append(f"{exercise_id} (needs {exercise.equipment})")
        if unusable:
            return (
                f"Not possible with the user's equipment: {', '.join(unusable)}. "
                "Use only exercises that fit the user's equipment."
            )
        return None


class TargetCheck(PlanCheck):
    """The plan carries out the rules' decisions exactly.

    Excluded and replaced exercises are gone, and every other target is there with exactly its sets and reps.
    Substitutes and other additions are not checked: requiring a substitute could make a request unsolvable.
    """

    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        in_plan = _exercises(plan)
        must_go = request.excluded | {
            target.exercise_id for target in request.targets if target.decision == Decision.REPLACE
        }
        problems = [f"{exercise_id} must not appear" for exercise_id in in_plan if exercise_id in must_go]
        for target in request.targets:
            if target.exercise_id in must_go:
                continue  # an exercise that has to go is never also required
            found = in_plan.get(target.exercise_id)
            expected = _dose(target.sets, target.reps)
            if found is None:
                problems.append(f"{target.exercise_id} is missing ({expected})")
            elif (found.sets, found.reps) != (target.sets, target.reps):
                actual = _dose(found.sets, found.reps)
                problems.append(f"{target.exercise_id} must have {expected}, not {actual}")
        if problems:
            return f"Targets not followed: {'; '.join(problems)}."
        return None


def _exercises(plan: WorkoutPlan) -> dict[str, PlannedExercise]:
    """The plan's exercises by ID, in the order they first appear.

    WorkoutPlan guarantees the same dose wherever an exercise occurs, so one entry per exercise is enough.
    """
    return {planned.exercise_id: planned for session in plan.sessions for planned in session.exercises}


def _dose(sets: int, reps: int) -> str:
    return f"{sets} sets of {reps} reps"
