"""A2: the checks every new plan must pass (Chain of Responsibility; run() is a small Template Method).

ARCHITECTURE.md §7 is the specification these tests check. Nothing is patched: the chain tests use small
checks written by hand instead.
"""

import pytest

from fitness.domain.catalogue import ExerciseCatalogue
from fitness.domain.checks import EquipmentCheck, KnownExerciseCheck, PlanCheck, TargetCheck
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

CATALOGUE = ExerciseCatalogue(
    [
        Exercise(id="push_up", name="Push-up", muscle_group="chest", equipment="none"),
        Exercise(id="crunch", name="Crunch", muscle_group="core", equipment="none"),
        Exercise(id="bodyweight_squat", name="Bodyweight squat", muscle_group="legs", equipment="none"),
        Exercise(id="lunge", name="Lunge", muscle_group="legs", equipment="none"),
        Exercise(id="dumbbell_row", name="Dumbbell row", muscle_group="back", equipment="dumbbell"),
        Exercise(id="barbell_squat", name="Barbell squat", muscle_group="legs", equipment="barbell"),
    ]
)


def planned(exercise_id: str, sets: int = 3, reps: int = 10) -> PlannedExercise:
    return PlannedExercise(exercise_id=exercise_id, sets=sets, reps=reps)


def plan(*sessions: list[PlannedExercise]) -> WorkoutPlan:
    return WorkoutPlan(sessions=[Session(exercises=exercises) for exercises in sessions])


def target(exercise_id: str, decision: Decision = Decision.HOLD, sets: int = 3, reps: int = 10) -> Target:
    return Target(exercise_id=exercise_id, decision=decision, sets=sets, reps=reps)


def plan_request(
    equipment: set[str] | None = None, targets: list[Target] | None = None, excluded: set[str] | None = None
) -> PlanRequest:
    profile = UserProfile(goal="muscle", experience="beginner", equipment=equipment or set(), days_per_week=2)
    return PlanRequest(profile=profile, targets=targets or [], excluded=excluded or set())


# Known exercises


def test_a_plan_of_known_exercises_passes():
    workout = plan([planned("push_up"), planned("dumbbell_row")])

    assert KnownExerciseCheck(CATALOGUE).run(workout, plan_request()) is None


def test_invented_exercises_are_named_once_each():
    workout = plan(
        [planned("push_up"), planned("magic_press")],
        [planned("magic_press"), planned("laser_curl")],
    )

    assert KnownExerciseCheck(CATALOGUE).run(workout, plan_request()) == (
        "Unknown exercises: magic_press, laser_curl. Use only exercises from the catalogue."
    )


# Equipment


def test_exercises_with_the_users_equipment_pass():
    workout = plan([planned("push_up"), planned("dumbbell_row")])

    assert EquipmentCheck(CATALOGUE).run(workout, plan_request(equipment={"dumbbell"})) is None


def test_exercises_without_equipment_always_fit():
    workout = plan([planned("push_up"), planned("crunch")])

    assert EquipmentCheck(CATALOGUE).run(workout, plan_request(equipment=set())) is None


def test_exercises_that_need_missing_equipment_are_named():
    workout = plan([planned("barbell_squat"), planned("push_up"), planned("dumbbell_row")])

    assert EquipmentCheck(CATALOGUE).run(workout, plan_request(equipment={"kettlebell"})) == (
        "Not possible with the user's equipment: barbell_squat (needs barbell), dumbbell_row (needs dumbbell). "
        "Use only exercises that fit the user's equipment."
    )


def test_the_equipment_check_leaves_unknown_exercises_to_the_known_exercise_check():
    assert EquipmentCheck(CATALOGUE).run(plan([planned("magic_press")]), plan_request()) is None


# Targets


def test_a_plan_that_follows_every_target_passes():
    targets = [
        target("push_up", Decision.HOLD),
        target("crunch", Decision.PROGRESS, reps=11),
        target("dumbbell_row", Decision.DELOAD, sets=2),
        target("bodyweight_squat", Decision.REPLACE),
    ]
    workout = plan(
        [planned("push_up"), planned("crunch", reps=11)],
        [planned("dumbbell_row", sets=2), planned("lunge")],  # the lunge replaces the squat
    )

    assert TargetCheck().run(workout, plan_request(targets=targets)) is None


@pytest.mark.parametrize(
    ("targets", "excluded"),
    [
        pytest.param([target("push_up", Decision.REPLACE)], set(), id="replaced now"),
        pytest.param([], {"push_up"}, id="excluded after pain earlier"),
    ],
)
def test_an_exercise_that_has_to_go_must_not_appear(targets, excluded):
    workout = plan([planned("push_up"), planned("crunch")])

    assert TargetCheck().run(workout, plan_request(targets=targets, excluded=excluded)) == (
        "Targets not followed: push_up must not appear."
    )


def test_a_missing_target_is_named():
    targets = [target("push_up"), target("crunch", sets=2, reps=15)]

    assert TargetCheck().run(plan([planned("push_up")]), plan_request(targets=targets)) == (
        "Targets not followed: crunch is missing (2 sets of 15 reps)."
    )


@pytest.mark.parametrize(
    ("sets", "reps"),
    [pytest.param(4, 10, id="wrong sets"), pytest.param(3, 11, id="wrong reps")],
)
def test_a_target_needs_exactly_its_sets_and_reps(sets, reps):
    workout = plan([planned("push_up", sets=sets, reps=reps)])

    assert TargetCheck().run(workout, plan_request(targets=[target("push_up")])) == (
        f"Targets not followed: push_up must have 3 sets of 10 reps, not {sets} sets of {reps} reps."
    )


def test_every_problem_is_named_at_once():
    targets = [
        target("push_up", Decision.REPLACE),
        target("dumbbell_row", Decision.DELOAD, sets=2),
        target("crunch"),
    ]
    workout = plan([planned("push_up"), planned("dumbbell_row")], [planned("push_up")])

    assert TargetCheck().run(workout, plan_request(targets=targets)) == (
        "Targets not followed: push_up must not appear; "
        "dumbbell_row must have 2 sets of 10 reps, not 3 sets of 10 reps; "
        "crunch is missing (3 sets of 10 reps)."
    )


@pytest.mark.parametrize(
    "exercises",
    [
        pytest.param([planned("crunch"), planned("lunge")], id="with a substitute"),
        pytest.param([planned("crunch")], id="without a substitute"),
        pytest.param(
            [planned("crunch"), planned("lunge"), planned("dumbbell_row")], id="with an extra exercise"
        ),
    ],
)
def test_substitutes_and_additions_are_not_checked(exercises):
    """The prompt asks for them, but a check could make a request unsolvable (ARCHITECTURE.md §7)."""
    targets = [target("bodyweight_squat", Decision.REPLACE), target("crunch")]

    assert TargetCheck().run(plan(exercises), plan_request(targets=targets)) is None


def test_an_exercise_that_has_to_go_is_never_also_required():
    """Pain wins: an excluded exercise may stay out even if a target still names it."""
    request = plan_request(targets=[target("push_up"), target("crunch")], excluded={"push_up"})

    assert TargetCheck().run(plan([planned("crunch")]), request) is None


# The chain


class Answer(PlanCheck):
    """A check with a fixed answer that counts how often it is asked. Written by hand, so nothing is patched."""

    def __init__(self, answer: str | None, next_check: PlanCheck | None = None) -> None:
        super().__init__(next_check)
        self.answer = answer
        self.calls = 0

    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        self.calls += 1
        return self.answer


ANY_PLAN = plan([planned("push_up")])


def test_the_chain_stops_at_the_first_problem():
    last = Answer("second problem")

    assert Answer("first problem", last).run(ANY_PLAN, plan_request()) == "first problem"
    assert last.calls == 0


def test_a_check_that_finds_nothing_hands_the_plan_on():
    last = Answer("problem at the end")

    assert Answer(None, Answer(None, last)).run(ANY_PLAN, plan_request()) == "problem at the end"
    assert last.calls == 1


def test_a_check_must_define_its_violation():
    class Forgetful(PlanCheck):
        pass

    with pytest.raises(TypeError, match="violation"):
        Forgetful()


def full_chain() -> PlanCheck:
    """The order of ARCHITECTURE.md §7."""
    return KnownExerciseCheck(CATALOGUE, EquipmentCheck(CATALOGUE, TargetCheck()))


def test_the_full_chain_passes_a_good_plan():
    targets = [target("push_up"), target("dumbbell_row", Decision.DELOAD, sets=2)]
    workout = plan([planned("push_up"), planned("dumbbell_row", sets=2)])

    assert full_chain().run(workout, plan_request(equipment={"dumbbell"}, targets=targets)) is None


@pytest.mark.parametrize(
    ("exercises", "reported"),
    [
        pytest.param(
            [planned("magic_press"), planned("barbell_squat")], "Unknown exercises", id="unknown first"
        ),
        pytest.param([planned("barbell_squat")], "Not possible with the user's equipment", id="then equipment"),
        pytest.param([planned("lunge")], "Targets not followed", id="then targets"),
    ],
)
def test_the_full_chain_reports_only_the_first_kind_of_problem(exercises, reported):
    """Every plan here also lacks the push_up target, which only the last check would report."""
    violation = full_chain().run(plan(exercises), plan_request(targets=[target("push_up")]))

    assert violation is not None and violation.startswith(reported)
