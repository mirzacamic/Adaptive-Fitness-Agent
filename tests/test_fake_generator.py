"""B2: the plan generator without an LLM (ARCHITECTURE.md §9).

The fake must pass A's real check chain for every user, so tests and examiners never need the LLM. Most tests
run on the real catalogue. Nothing is patched.
"""

import json
from importlib.resources import files
from itertools import combinations
from typing import get_args

import pytest

from fitness.adapters.fake_generator import DOSE_BY_GOAL, FakePlanGenerator
from fitness.domain.adaptation import AdaptationPolicy, Deload, Hold, Progress, Replace
from fitness.domain.catalogue import NO_EQUIPMENT, ExerciseCatalogue
from fitness.domain.checks import EquipmentCheck, KnownExerciseCheck, TargetCheck
from fitness.domain.models import (
    Decision,
    Exercise,
    Feedback,
    PlannedExercise,
    PlanRequest,
    Session,
    Target,
    UserProfile,
    WorkoutPlan,
)
from fitness.domain.ports import GenerationFailed

CATALOGUE = ExerciseCatalogue(
    Exercise(**entry)
    for entry in json.loads(files("fitness.adapters").joinpath("catalogue.json").read_text(encoding="utf-8"))
)
CHECKS = KnownExerciseCheck(CATALOGUE, EquipmentCheck(CATALOGUE, TargetCheck()))
GOALS = get_args(UserProfile.model_fields["goal"].annotation)
OPTIONS = CATALOGUE.equipment_options()
EVERY_EQUIPMENT_CHOICE = [
    set(choice) for size in range(len(OPTIONS) + 1) for choice in combinations(OPTIONS, size)
]

generator = FakePlanGenerator(CATALOGUE)


def profile(equipment: set[str] | None = None, days: int = 3, goal: str = "muscle") -> UserProfile:
    return UserProfile(goal=goal, experience="beginner", equipment=equipment or set(), days_per_week=days)


def exercise_ids(plan: WorkoutPlan) -> list[str]:
    """Every exercise once, in the order it first appears."""
    ids = [planned.exercise_id for session in plan.sessions for planned in session.exercises]
    return list(dict.fromkeys(ids))


def dose(plan: WorkoutPlan, exercise_id: str) -> tuple[int, int]:
    planned = next(p for session in plan.sessions for p in session.exercises if p.exercise_id == exercise_id)
    return planned.sets, planned.reps


def group(exercise_id: str) -> str:
    return CATALOGUE.get(exercise_id).muscle_group


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("days", range(1, 7))
def test_first_plan_passes_every_check_for_every_user(goal, days):
    for equipment in EVERY_EQUIPMENT_CHOICE:
        request = PlanRequest(profile=profile(equipment, days, goal))

        plan = generator.generate(request)

        assert len(plan.sessions) == days
        assert CHECKS.run(plan, request) is None


def test_first_plan_has_one_exercise_per_muscle_group_and_prefers_the_users_equipment():
    plan = generator.generate(PlanRequest(profile=profile({"dumbbell"})))

    groups = [group(exercise_id) for exercise_id in exercise_ids(plan)]
    assert sorted(groups) == sorted({exercise.muscle_group for exercise in CATALOGUE.available(set())})
    assert len(groups) == len(set(groups))
    # Every group has a dumbbell exercise except core, which only has bodyweight ones for this user.
    assert {group(e) for e in exercise_ids(plan) if CATALOGUE.get(e).equipment == NO_EQUIPMENT} == {"core"}


def test_first_plan_spreads_the_exercises_round_robin():
    plan = generator.generate(PlanRequest(profile=profile(days=3)))

    assert [[group(p.exercise_id) for p in session.exercises] for session in plan.sessions] == [
        ["chest", "shoulders"],
        ["back", "arms"],
        ["legs", "core"],
    ]


def test_first_plan_never_uses_an_excluded_exercise():
    request = PlanRequest(profile=profile(), excluded={"push_up"})

    plan = generator.generate(request)

    assert "push_up" not in exercise_ids(plan)
    assert "wide_push_up" in exercise_ids(plan)  # the next chest exercise
    assert CHECKS.run(plan, request) is None


@pytest.mark.parametrize("goal", GOALS)
def test_every_goal_has_a_dose_and_the_first_plan_uses_it(goal):
    plan = generator.generate(PlanRequest(profile=profile(goal=goal)))

    assert {dose(plan, exercise_id) for exercise_id in exercise_ids(plan)} == {DOSE_BY_GOAL[goal]}


def test_next_plan_follows_the_targets_and_replaces_with_the_same_muscle_group():
    user = profile({"dumbbell"})
    previous = generator.generate(PlanRequest(profile=user))
    chest, back, *others = exercise_ids(previous)
    targets = [
        Target(exercise_id=chest, decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id=back, decision=Decision.DELOAD, sets=2, reps=10),
    ] + [Target(exercise_id=e, decision=Decision.PROGRESS, sets=3, reps=11) for e in others]
    request = PlanRequest(profile=user, previous=previous, targets=targets, excluded={chest})

    plan = generator.generate(request)

    substitutes = set(exercise_ids(plan)) - set(exercise_ids(previous))
    assert chest not in exercise_ids(plan)
    assert [group(e) for e in substitutes] == [group(chest)]
    assert dose(plan, substitutes.pop()) == (3, 10)
    assert dose(plan, back) == (2, 10)
    assert {dose(plan, e) for e in others} == {(3, 11)}
    assert CHECKS.run(plan, request) is None


@pytest.mark.parametrize("days", range(1, 7))
def test_a_plan_without_changes_keeps_every_exercise_on_its_day(days):
    for equipment in EVERY_EQUIPMENT_CHOICE:
        user = profile(equipment, days)
        previous = generator.generate(PlanRequest(profile=user))
        targets = [
            Target(exercise_id=e, decision=Decision.HOLD, sets=dose(previous, e)[0], reps=dose(previous, e)[1])
            for e in exercise_ids(previous)
        ]

        assert generator.generate(PlanRequest(profile=user, previous=previous, targets=targets)) == previous


def test_a_substitute_takes_the_day_and_place_of_the_replaced_exercise():
    user = profile({"dumbbell"}, days=3)
    previous = generator.generate(PlanRequest(profile=user))
    painful = previous.sessions[1].exercises[0].exercise_id
    targets = [
        Target(exercise_id=e, decision=Decision.REPLACE if e == painful else Decision.HOLD, sets=3, reps=10)
        for e in exercise_ids(previous)
    ]

    plan = generator.generate(PlanRequest(profile=user, previous=previous, targets=targets, excluded={painful}))

    substitute = plan.sessions[1].exercises[0].exercise_id
    assert substitute != painful
    assert group(substitute) == group(painful)
    assert [plan.sessions[0], plan.sessions[2]] == [previous.sessions[0], previous.sessions[2]]
    assert plan.sessions[1].exercises[1:] == previous.sessions[1].exercises[1:]


def test_replaced_exercise_is_dropped_when_its_group_has_nothing_left():
    previous = WorkoutPlan(
        sessions=[
            Session(
                exercises=[
                    PlannedExercise(exercise_id="push_up", sets=3, reps=10),
                    PlannedExercise(exercise_id="wide_push_up", sets=2, reps=12),
                    PlannedExercise(exercise_id="crunch", sets=3, reps=10),
                ]
            )
        ]
    )
    targets = [
        Target(exercise_id="push_up", decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id="wide_push_up", decision=Decision.HOLD, sets=2, reps=12),  # the only other chest one
        Target(exercise_id="crunch", decision=Decision.HOLD, sets=3, reps=10),
    ]
    request = PlanRequest(profile=profile(days=1), previous=previous, targets=targets)

    plan = generator.generate(request)

    assert exercise_ids(plan) == ["wide_push_up", "crunch"]
    assert dose(plan, "wide_push_up") == (2, 12)
    assert CHECKS.run(plan, request) is None


def test_two_replaced_exercises_never_substitute_each_other():
    targets = [
        Target(exercise_id="push_up", decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id="wide_push_up", decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id="crunch", decision=Decision.HOLD, sets=3, reps=10),
    ]
    request = PlanRequest(profile=profile(days=1), targets=targets)

    plan = generator.generate(request)

    assert exercise_ids(plan) == ["crunch"]
    assert CHECKS.run(plan, request) is None


def test_replaced_exercise_unknown_to_the_catalogue_is_dropped():
    targets = [
        Target(exercise_id="invented", decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id="crunch", decision=Decision.HOLD, sets=3, reps=10),
    ]

    assert exercise_ids(generator.generate(PlanRequest(profile=profile(), targets=targets))) == ["crunch"]


def test_nothing_usable_left_raises_generation_failed():
    everything = {exercise.id for exercise in CATALOGUE.available(set(CATALOGUE.equipment_options()))}

    with pytest.raises(GenerationFailed, match="No suitable exercise"):
        generator.generate(PlanRequest(profile=profile(), excluded=everything))


def test_an_invalid_plan_becomes_generation_failed():
    """The port allows no other exception. Target has no limits, PlannedExercise allows at most 6 sets."""
    request = PlanRequest(
        profile=profile(), targets=[Target(exercise_id="push_up", decision=Decision.HOLD, sets=7, reps=10)]
    )

    with pytest.raises(GenerationFailed):
        generator.generate(request)


def test_same_request_gives_the_same_plan():
    request = PlanRequest(profile=profile({"kettlebell", "barbell"}, days=4))

    assert generator.generate(request) == generator.generate(request)


@pytest.mark.parametrize("days", [1, 3, 6])
def test_pain_on_any_exercise_still_gives_a_valid_next_plan(days):
    for equipment in EVERY_EQUIPMENT_CHOICE:
        user = profile(equipment, days)
        previous = generator.generate(PlanRequest(profile=user))
        for painful in exercise_ids(previous):
            targets = [
                Target(
                    exercise_id=e, decision=Decision.REPLACE if e == painful else Decision.HOLD, sets=3, reps=10
                )
                for e in exercise_ids(previous)
            ]
            request = PlanRequest(profile=user, previous=previous, targets=targets, excluded={painful})

            plan = generator.generate(request)

            assert painful not in exercise_ids(plan)
            assert len(plan.sessions) == days
            assert CHECKS.run(plan, request) is None


def test_one_round_with_the_real_rules():
    """Plan, then feedback (pain, too hard, too easy), then A's policy decides, then the next plan."""
    policy = AdaptationPolicy([Replace(), Deload(), Progress(), Hold()])
    user = profile({"dumbbell"}, days=3, goal="muscle")
    previous = generator.generate(PlanRequest(profile=user))
    painful, hard, easy, *untouched = exercise_ids(previous)
    feedback = [
        Feedback(exercise_id=painful, sets_completed=3, effort=5, pain=True),
        Feedback(exercise_id=hard, sets_completed=2, effort=8),
        Feedback(exercise_id=easy, sets_completed=3, effort=4),
    ]
    request = PlanRequest(
        profile=user, previous=previous, targets=policy.targets(previous, feedback), excluded={painful}
    )

    plan = generator.generate(request)

    assert CHECKS.run(plan, request) is None
    assert painful not in exercise_ids(plan)
    assert dose(plan, hard) == (2, 10)
    assert dose(plan, easy) == (3, 11)
    assert {dose(plan, e) for e in untouched} == {(3, 10)}
