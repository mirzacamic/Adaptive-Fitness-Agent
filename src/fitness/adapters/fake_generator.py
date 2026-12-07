"""A plan generator without an LLM: fixed rules on the exercise catalogue (ARCHITECTURE.md §9).

Tests, CI and the examiners use it, so the app runs offline and needs no API key. It implements the same
port as the LangChain generator, so the core cannot tell where a plan comes from.
"""

from pydantic import ValidationError

from fitness.domain.catalogue import NO_EQUIPMENT, ExerciseCatalogue
from fitness.domain.models import Decision, Exercise, PlannedExercise, PlanRequest, Session, Target, WorkoutPlan
from fitness.domain.ports import GenerationFailed, PlanGenerator

# Sets and reps of the first plan, by goal. Project defaults, not training advice.
DOSE_BY_GOAL = {"strength": (5, 5), "muscle": (3, 10), "endurance": (2, 15)}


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
                exercises = self._next_plan(request, allowed)
            else:
                exercises = self._first_plan(request, allowed)
            if not exercises:
                raise GenerationFailed("No suitable exercise is left for this equipment.")
            return _spread(exercises, request.profile.days_per_week)
        except ValidationError as error:  # the port lets only GenerationFailed escape
            raise GenerationFailed(str(error)) from error

    def _first_plan(self, request: PlanRequest, allowed: list[Exercise]) -> list[PlannedExercise]:
        """One exercise per muscle group, all with the dose for the user's goal."""
        sets, reps = DOSE_BY_GOAL[request.profile.goal]
        groups: dict[str, list[Exercise]] = {}
        for exercise in allowed:
            groups.setdefault(exercise.muscle_group, []).append(exercise)
        chosen = [_preferred(members)[0] for members in groups.values()]
        return [PlannedExercise(exercise_id=exercise.id, sets=sets, reps=reps) for exercise in chosen]

    def _next_plan(self, request: PlanRequest, allowed: list[Exercise]) -> list[PlannedExercise]:
        """Every target exactly. An exercise that has to go gets a substitute from its muscle group, if any."""
        must_go = request.excluded | {
            target.exercise_id for target in request.targets if target.decision == Decision.REPLACE
        }
        taken = {target.exercise_id for target in request.targets if target.exercise_id not in must_go}
        exercises = []
        for target in _in_day_order(request):
            exercise_id = target.exercise_id
            if exercise_id in must_go:
                substitute = self._substitute(exercise_id, allowed, taken | must_go)
                if substitute is None:
                    continue  # allowed: TargetCheck does not require a substitute
                exercise_id = substitute.id
                taken.add(exercise_id)
            exercises.append(PlannedExercise(exercise_id=exercise_id, sets=target.sets, reps=target.reps))
        return exercises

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


def _in_day_order(request: PlanRequest) -> list[Target]:
    """The targets in the order that makes `_spread` put every exercise back on its day of the previous plan.

    `_spread` deals the n-th exercise onto day n modulo the number of days, so the order runs through the first
    exercise of every day, then the second of every day, and so on. An unchanged plan then stays unchanged,
    and a substitute takes the place of the exercise it replaces.
    """
    if request.previous is None:
        return request.targets
    place: dict[str, tuple[int, int]] = {}
    for day, session in enumerate(request.previous.sessions):
        for position, planned in enumerate(session.exercises):
            place.setdefault(planned.exercise_id, (position, day))
    last = (len(place), len(request.previous.sessions))  # targets outside the previous plan go last
    return sorted(request.targets, key=lambda target: place.get(target.exercise_id, last))


def _preferred(exercises: list[Exercise]) -> list[Exercise]:
    """The user's own equipment before bodyweight exercises, otherwise in catalogue order."""
    return sorted(exercises, key=lambda exercise: exercise.equipment == NO_EQUIPMENT)


def _spread(exercises: list[PlannedExercise], days: int) -> WorkoutPlan:
    """Deal the exercises round-robin onto one session per training day.

    With more days than exercises, an exercise repeats. The dose stays the same, as WorkoutPlan requires.
    """
    sessions = []
    for day in range(days):
        share = exercises[day::days] or [exercises[day % len(exercises)]]
        sessions.append(Session(exercises=share))
    return WorkoutPlan(sessions=sessions)
