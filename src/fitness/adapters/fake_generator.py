"""A plan generator without an LLM: fixed rules on the exercise catalogue (ARCHITECTURE.md §9).

Tests, CI and the examiners use it, so the app runs offline and needs no API key. It implements the same
port as the LangChain generator, so the core cannot tell where a plan comes from.

The first plan follows a common structure. Up to three training days a week, every day is the same full-body
session; from four days, upper-body and lower-body days alternate. A session fills the muscle groups of its
template in order, each time with the group's next exercise, until it holds the working sets that suit the
user's experience. The goal decides sets and reps. Later plans keep every exercise on its days.
"""

from pydantic import ValidationError

from fitness.domain.catalogue import NO_EQUIPMENT, ExerciseCatalogue
from fitness.domain.models import (
    Decision,
    Exercise,
    PlannedExercise,
    PlanRequest,
    Session,
    Target,
    UserProfile,
    WorkoutPlan,
)
from fitness.domain.ports import GenerationFailed, PlanGenerator

# Project defaults, not training advice. The LangChain generator's prompt asks for the same structure.
# Sets and reps of the first plan, by goal. A bodyweight exercise cannot get heavier, so strength trains it
# with the muscle dose: five reps would be too easy.
DOSE_BY_GOAL = {"strength": (5, 5), "muscle": (3, 10), "endurance": (2, 15)}
# Working sets per session, by experience. A session takes exercises until the next one would exceed them.
SETS_PER_SESSION = {"beginner": 20, "intermediate": 25, "advanced": 30}
# The muscle groups of each kind of session, the most important first. A group that comes up again gets its
# next exercise. The templates also cap a session at 10 exercises.
FULL_BODY = ("legs", "chest", "back", "legs", "shoulders", "core", "arms", "back", "chest", "legs")
UPPER_BODY = ("chest", "back", "shoulders", "back", "chest", "arms", "arms", "shoulders", "back", "chest")
LOWER_BODY = ("legs", "legs", "legs", "core", "legs", "core", "legs", "core", "legs", "core")
SPLIT_FROM_DAYS = 4  # from this many training days a week, upper-body and lower-body days alternate

Day = list[PlannedExercise]


class FakePlanGenerator(PlanGenerator):
    """Builds plans by fixed rules, the same way every time. It never needs the rejection of a last attempt."""

    def __init__(self, catalogue: ExerciseCatalogue) -> None:
        self._catalogue = catalogue

    def generate(self, request: PlanRequest) -> WorkoutPlan:
        allowed = [
            exercise
            for exercise in self._catalogue.available(request.profile.equipment)
            if exercise.id not in request.excluded
        ]
        try:
            if request.targets:
                days = self._next_plan(request, allowed)
            else:
                days = _first_plan(request, allowed)
            return _plan(days)
        except ValidationError as error:  # the port lets only GenerationFailed escape
            raise GenerationFailed(str(error)) from error

    def _next_plan(self, request: PlanRequest, allowed: list[Exercise]) -> list[Day]:
        """Every target exactly, on the days it had. An exercise that has to go is swapped, on all its days, for
        one substitute from its muscle group; without a substitute left, it is dropped."""
        targets = {target.exercise_id: target for target in request.targets}
        must_go = request.excluded | {
            exercise_id for exercise_id, target in targets.items() if target.decision == Decision.REPLACE
        }
        taken = set(targets) - must_go
        planned_as = {exercise_id: exercise_id for exercise_id in taken}  # what each target is in the plan
        for exercise_id in targets:
            if exercise_id in must_go:
                substitute = self._substitute(exercise_id, allowed, taken | must_go)
                if substitute is not None:  # without one, the exercise is dropped: TargetCheck allows that
                    planned_as[exercise_id] = substitute.id
                    taken.add(substitute.id)
        return [
            [
                _with_dose(planned_as[exercise_id], targets[exercise_id])
                for exercise_id in day
                if exercise_id in planned_as
            ]
            for day in _layout(request)
        ]

    def _substitute(self, exercise_id: str, allowed: list[Exercise], unavailable: set[str]) -> Exercise | None:
        replaced = self._catalogue.get(exercise_id)
        if replaced is None:
            return None
        candidates = [
            exercise
            for exercise in allowed
            if exercise.muscle_group == replaced.muscle_group and exercise.id not in unavailable
        ]
        return _preferred(candidates)[0] if candidates else None


def _first_plan(request: PlanRequest, allowed: list[Exercise]) -> list[Day]:
    """One session per training day."""
    by_group: dict[str, list[Exercise]] = {}
    for exercise in _preferred(allowed):
        by_group.setdefault(exercise.muscle_group, []).append(exercise)
    profile = request.profile
    return [_session(template, by_group, profile) for template in _week(profile.days_per_week)]


def _week(days: int) -> list[tuple[str, ...]]:
    """The template of each training day."""
    if days < SPLIT_FROM_DAYS:
        return [FULL_BODY] * days
    return [UPPER_BODY if day % 2 == 0 else LOWER_BODY for day in range(days)]


def _session(template: tuple[str, ...], by_group: dict[str, list[Exercise]], profile: UserProfile) -> Day:
    """The template's groups in order, each time with the group's next exercise, while the working sets stay
    within the budget for the user's experience. A group with no exercise left is skipped."""
    session: Day = []
    for group in template:
        used = {planned.exercise_id for planned in session}
        unused = [exercise for exercise in by_group.get(group, []) if exercise.id not in used]
        if not unused:
            continue
        sets, reps = _dose(profile.goal, unused[0])
        if sum(planned.sets for planned in session) + sets > SETS_PER_SESSION[profile.experience]:
            break
        session.append(PlannedExercise(exercise_id=unused[0].id, sets=sets, reps=reps))
    return session


def _dose(goal: str, exercise: Exercise) -> tuple[int, int]:
    """Sets and reps for an exercise in the first plan."""
    if goal == "strength" and exercise.equipment == NO_EQUIPMENT:
        return DOSE_BY_GOAL["muscle"]
    return DOSE_BY_GOAL[goal]


def _layout(request: PlanRequest) -> list[list[str]]:
    """The target IDs of each training day: on their days of the previous plan, if it has one session per
    training day. Targets without such a place are dealt onto the days in turn."""
    days = request.profile.days_per_week
    layout: list[list[str]] = [[] for _ in range(days)]
    previous = request.previous
    wanted = {target.exercise_id for target in request.targets}
    if previous is not None and len(previous.sessions) == days:
        layout = [
            [planned.exercise_id for planned in session.exercises if planned.exercise_id in wanted]
            for session in previous.sessions
        ]
    placed = {exercise_id for day in layout for exercise_id in day}
    unplaced = [target.exercise_id for target in request.targets if target.exercise_id not in placed]
    for number, exercise_id in enumerate(unplaced):
        layout[number % days].append(exercise_id)
    return layout


def _with_dose(exercise_id: str, target: Target) -> PlannedExercise:
    return PlannedExercise(exercise_id=exercise_id, sets=target.sets, reps=target.reps)


def _preferred(exercises: list[Exercise]) -> list[Exercise]:
    """The user's own equipment before bodyweight exercises, otherwise in catalogue order: the most important
    exercise of a muscle group comes first there."""
    return sorted(exercises, key=lambda exercise: exercise.equipment == NO_EQUIPMENT)


def _plan(days: list[Day]) -> WorkoutPlan:
    """One session per training day. A day left empty, because nothing fits it, repeats the first filled day."""
    filled = [day for day in days if day]
    if not filled:
        raise GenerationFailed("No suitable exercise is left for this equipment.")
    return WorkoutPlan(sessions=[Session(exercises=day or filled[0]) for day in days])
