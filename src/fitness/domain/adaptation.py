"""The adaptation rules (one Strategy each) and the policy that picks one rule per exercise.

The thresholds are project defaults from ARCHITECTURE.md §6, not training advice.
"""

from collections.abc import Sequence

from .models import Decision, Feedback, PlannedExercise, Target, WorkoutPlan
from .ports import AdaptationStrategy

HARD_EFFORT = 9  # effort at or above this is too hard
EASY_EFFORT = 6  # effort at or below this, with every set done, is too easy
MIN_SETS = 1  # the limits PlannedExercise allows
MAX_REPS = 30


class Replace(AdaptationStrategy):
    """Pain: the exercise leaves the plan, and the generator picks a substitute."""

    def matches(self, planned: PlannedExercise, feedback: Feedback) -> bool:
        return feedback.pain

    def target(self, planned: PlannedExercise) -> Target:
        return Target(
            exercise_id=planned.exercise_id,
            decision=Decision.REPLACE,
            sets=planned.sets,  # the dose stays, so the substitute can take it over
            reps=planned.reps,
        )


class Deload(AdaptationStrategy):
    """Too hard: a set was missed or the effort was very high. One set fewer."""

    def matches(self, planned: PlannedExercise, feedback: Feedback) -> bool:
        return feedback.sets_completed < planned.sets or feedback.effort >= HARD_EFFORT

    def target(self, planned: PlannedExercise) -> Target:
        return Target(
            exercise_id=planned.exercise_id,
            decision=Decision.DELOAD,
            sets=max(planned.sets - 1, MIN_SETS),
            reps=planned.reps,
        )


class Progress(AdaptationStrategy):
    """Too easy: every set done with low effort. One rep more."""

    def matches(self, planned: PlannedExercise, feedback: Feedback) -> bool:
        return feedback.sets_completed >= planned.sets and feedback.effort <= EASY_EFFORT

    def target(self, planned: PlannedExercise) -> Target:
        return Target(
            exercise_id=planned.exercise_id,
            decision=Decision.PROGRESS,
            sets=planned.sets,
            reps=min(planned.reps + 1, MAX_REPS),
        )


class Hold(AdaptationStrategy):
    """Everything else: no change. It matches always, so it belongs last."""

    def matches(self, planned: PlannedExercise, feedback: Feedback) -> bool:
        return True

    def target(self, planned: PlannedExercise) -> Target:
        return Target(
            exercise_id=planned.exercise_id,
            decision=Decision.HOLD,
            sets=planned.sets,
            reps=planned.reps,
        )


class AdaptationPolicy:
    """Decides how training changes, by picking one strategy per exercise."""

    def __init__(self, strategies: Sequence[AdaptationStrategy]) -> None:
        """The strategies are tried in this order, and the first that matches wins."""
        self._strategies = strategies

    def targets(self, plan: WorkoutPlan, feedback: list[Feedback]) -> list[Target]:
        """Return one target per exercise in the plan, in the order the exercises first appear.

        Feedback for an exercise outside the plan is ignored.
        """
        ratings: dict[str, list[Feedback]] = {}
        for item in feedback:
            ratings.setdefault(item.exercise_id, []).append(item)
        exercises = _distinct_exercises(plan)
        return [self._target(planned, ratings.get(planned.exercise_id, [])) for planned in exercises]

    def _target(self, planned: PlannedExercise, ratings: list[Feedback]) -> Target:
        if not ratings:
            # Nothing to decide: the exercise stays as it is, so TargetCheck protects it.
            return Target(
                exercise_id=planned.exercise_id,
                decision=Decision.HOLD,
                sets=planned.sets,
                reps=planned.reps,
            )
        worst = _worst(ratings)
        for strategy in self._strategies:
            if strategy.matches(planned, worst):
                return strategy.target(planned)
        raise ValueError(
            f"No strategy matches {planned.exercise_id}. The last one should match always, like Hold."
        )


def _distinct_exercises(plan: WorkoutPlan) -> list[PlannedExercise]:
    """Every exercise once, in the order it first appears.

    WorkoutPlan guarantees the same dose everywhere, so the first occurrence stands for all.
    """
    first: dict[str, PlannedExercise] = {}
    for session in plan.sessions:
        for planned in session.exercises:
            first.setdefault(planned.exercise_id, planned)
    return list(first.values())


def _worst(ratings: list[Feedback]) -> Feedback:
    """Merge the ratings of one exercise into the hardest case: fewest sets, highest effort, any pain."""
    return Feedback(
        exercise_id=ratings[0].exercise_id,
        sets_completed=min(rating.sets_completed for rating in ratings),
        effort=max(rating.effort for rating in ratings),
        pain=any(rating.pain for rating in ratings),
        day=max(rating.day for rating in ratings),
    )
