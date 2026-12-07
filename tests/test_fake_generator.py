"""B2: the plan generator without an LLM (ARCHITECTURE.md §9).

The fake must pass A's real check chain for every user, so tests and examiners never need the LLM. Most tests
run on the real catalogue. Nothing is patched.
"""

import json
from importlib.resources import files
from itertools import combinations
from typing import get_args

import pytest

from fitness.adapters.fake_generator import (
    DOSE_BY_GOAL,
    FULL_BODY,
    LOWER_BODY,
    SETS_PER_SESSION,
    SPLIT_FROM_DAYS,
    UPPER_BODY,
    FakePlanGenerator,
)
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
EXPERIENCE = get_args(UserProfile.model_fields["experience"].annotation)
OPTIONS = CATALOGUE.equipment_options()
EVERY_EQUIPMENT_CHOICE = [
    set(choice) for size in range(len(OPTIONS) + 1) for choice in combinations(OPTIONS, size)
]

generator = FakePlanGenerator(CATALOGUE)


def profile(
    equipment: set[str] | None = None, days: int = 3, goal: str = "muscle", experience: str = "beginner"
) -> UserProfile:
    return UserProfile(goal=goal, experience=experience, equipment=equipment or set(), days_per_week=days)


def exercise_ids(plan: WorkoutPlan) -> list[str]:
    """Every exercise once, in the order it first appears."""
    ids = [planned.exercise_id for session in plan.sessions for planned in session.exercises]
    return list(dict.fromkeys(ids))


def dose(plan: WorkoutPlan, exercise_id: str) -> tuple[int, int]:
    planned = next(p for session in plan.sessions for p in session.exercises if p.exercise_id == exercise_id)
    return planned.sets, planned.reps


def group(exercise_id: str) -> str:
    return CATALOGUE.get(exercise_id).muscle_group


def names(session: Session) -> list[str]:
    return [CATALOGUE.get(planned.exercise_id).name for planned in session.exercises]


def days_of(plan: WorkoutPlan) -> list[list[str]]:
    return [[planned.exercise_id for planned in session.exercises] for session in plan.sessions]


@pytest.mark.parametrize("goal", GOALS)
@pytest.mark.parametrize("days", range(1, 7))
def test_first_plan_passes_every_check_for_every_user(goal, days):
    for equipment in EVERY_EQUIPMENT_CHOICE:
        for experience in EXPERIENCE:
            request = PlanRequest(profile=profile(equipment, days, goal, experience))

            plan = generator.generate(request)

            assert len(plan.sessions) == days
            assert CHECKS.run(plan, request) is None
            for day in days_of(plan):
                assert len(day) == len(set(day))  # no exercise twice in one session
            for session in plan.sessions:
                assert sum(planned.sets for planned in session.exercises) <= SETS_PER_SESSION[experience]


def test_without_equipment_every_day_is_the_same_full_body_workout():
    plan = generator.generate(PlanRequest(profile=profile(days=3)))

    assert names(plan.sessions[0]) == [
        "Bodyweight squat",
        "Push-up",
        "Superman",
        "Glute bridge",
        "Pike push-up",
        "Crunch",
    ]
    assert plan.sessions == [plan.sessions[0]] * 3


@pytest.mark.parametrize("days", range(1, SPLIT_FROM_DAYS))
def test_up_to_three_days_every_session_is_full_body(days):
    plan = generator.generate(PlanRequest(profile=profile({"dumbbell"}, days, experience="intermediate")))

    assert plan.sessions == [plan.sessions[0]] * days
    assert {group(exercise_id) for exercise_id in days_of(plan)[0]} == set(FULL_BODY)


@pytest.mark.parametrize("days", range(SPLIT_FROM_DAYS, 7))
def test_from_four_days_upper_and_lower_body_days_alternate(days):
    plan = generator.generate(PlanRequest(profile=profile({"dumbbell"}, days)))

    assert plan.sessions == [plan.sessions[day % 2] for day in range(days)]
    assert {group(exercise_id) for exercise_id in days_of(plan)[0]} == set(UPPER_BODY)
    assert {group(exercise_id) for exercise_id in days_of(plan)[1]} == set(LOWER_BODY)


def test_the_templates_cover_every_muscle_group_of_the_catalogue():
    """A new muscle group in catalogue.json needs a place, or the first plan would never use it."""
    groups = {exercise.muscle_group for exercise in CATALOGUE.available(set(OPTIONS))}

    assert set(FULL_BODY) == set(UPPER_BODY) | set(LOWER_BODY) == groups


@pytest.mark.parametrize(
    ("equipment", "main_lifts"),
    [
        ({"barbell"}, ["Barbell front squat", "Barbell floor press", "Barbell row", "Barbell deadlift"]),
        (
            {"dumbbell"},
            ["Dumbbell goblet squat", "Dumbbell floor press", "Dumbbell row", "Dumbbell Romanian deadlift"],
        ),
        (
            {"kettlebell"},
            ["Kettlebell goblet squat", "Kettlebell floor press", "Kettlebell row", "Kettlebell swing"],
        ),
    ],
)
def test_a_strength_plan_is_the_main_lifts_with_the_users_equipment(equipment, main_lifts):
    """A beginner's 20 working sets hold four lifts of five sets."""
    plan = generator.generate(PlanRequest(profile=profile(equipment, goal="strength")))

    assert names(plan.sessions[0]) == main_lifts


def test_a_session_stops_at_the_first_exercise_that_would_exceed_the_working_sets():
    """The hanging knee raise (5 sets) would make 22 of 20. A later, smaller exercise does not jump the queue:
    the templates list the most important groups first."""
    plan = generator.generate(PlanRequest(profile=profile({"pull_up_bar"}, goal="strength")))

    assert names(plan.sessions[0]) == ["Bodyweight squat", "Push-up", "Pull-up", "Glute bridge", "Pike push-up"]


@pytest.mark.parametrize("experience", EXPERIENCE)
@pytest.mark.parametrize("goal", GOALS)
def test_a_session_holds_the_working_sets_of_the_users_experience(goal, experience):
    """With every piece of equipment, each slot of the template finds an exercise, so only the budget of sets or
    the length of the template ends a session."""
    plan = generator.generate(PlanRequest(profile=profile(set(OPTIONS), goal=goal, experience=experience)))
    sets, _ = DOSE_BY_GOAL[goal]

    assert len(plan.sessions[0].exercises) == min(SETS_PER_SESSION[experience] // sets, len(FULL_BODY))


def test_first_plan_never_uses_an_excluded_exercise():
    request = PlanRequest(profile=profile(), excluded={"push_up"})

    plan = generator.generate(request)

    assert "push_up" not in exercise_ids(plan)
    assert "wide_push_up" in exercise_ids(plan)  # the next chest exercise
    assert CHECKS.run(plan, request) is None


@pytest.mark.parametrize("goal", GOALS)
def test_every_goal_has_a_dose_and_the_first_plan_uses_it(goal):
    plan = generator.generate(PlanRequest(profile=profile(set(OPTIONS), goal=goal)))

    assert {dose(plan, exercise_id) for exercise_id in exercise_ids(plan)} == {DOSE_BY_GOAL[goal]}


def test_strength_trains_bodyweight_exercises_with_the_muscle_dose():
    """A bodyweight exercise cannot get heavier, and five reps of it would be too easy."""
    user = profile({"dumbbell"}, goal="strength", experience="advanced")
    plan = generator.generate(PlanRequest(profile=user))
    doses = {exercise_id: dose(plan, exercise_id) for exercise_id in exercise_ids(plan)}

    bodyweight = {e for e in doses if CATALOGUE.get(e).equipment == NO_EQUIPMENT}
    assert bodyweight  # the core exercise: no core exercise needs a dumbbell
    assert {doses[e] for e in bodyweight} == {DOSE_BY_GOAL["muscle"]}
    assert {doses[e] for e in doses.keys() - bodyweight} == {DOSE_BY_GOAL["strength"]}


def test_next_plan_follows_the_targets_and_replaces_with_the_same_muscle_group():
    user = profile({"dumbbell"})
    previous = generator.generate(PlanRequest(profile=user))
    replaced, deloaded, *others = exercise_ids(previous)
    targets = [
        Target(exercise_id=replaced, decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id=deloaded, decision=Decision.DELOAD, sets=2, reps=10),
    ] + [Target(exercise_id=e, decision=Decision.PROGRESS, sets=3, reps=11) for e in others]
    request = PlanRequest(profile=user, previous=previous, targets=targets, excluded={replaced})

    plan = generator.generate(request)

    substitutes = set(exercise_ids(plan)) - set(exercise_ids(previous))
    assert replaced not in exercise_ids(plan)
    assert [group(e) for e in substitutes] == [group(replaced)]
    assert dose(plan, substitutes.pop()) == (3, 10)
    assert dose(plan, deloaded) == (2, 10)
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


@pytest.mark.parametrize("days", [3, 4])
def test_a_substitute_takes_the_place_of_the_replaced_exercise_on_every_day(days):
    """Full-body days all hold the painful exercise; with a split, every lower-body day does."""
    user = profile({"dumbbell"}, days)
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
    assert days_of(plan) == [[substitute if e == painful else e for e in day] for day in days_of(previous)]


def test_a_previous_plan_with_another_number_of_days_is_dealt_onto_the_training_days():
    """The previous plan may come from the LLM, before the switch to the fake generator."""
    kept = ["push_up", "superman", "crunch"]
    previous = WorkoutPlan(
        sessions=[Session(exercises=[PlannedExercise(exercise_id=e, sets=3, reps=10) for e in kept])]
    )
    targets = [Target(exercise_id=e, decision=Decision.HOLD, sets=3, reps=10) for e in kept]
    request = PlanRequest(profile=profile(days=3), previous=previous, targets=targets)

    plan = generator.generate(request)

    assert days_of(plan) == [["push_up"], ["superman"], ["crunch"]]
    assert CHECKS.run(plan, request) is None


def test_a_day_with_nothing_left_repeats_the_first_filled_day():
    lower_body = {e.id for e in CATALOGUE.available(set(OPTIONS)) if e.muscle_group in LOWER_BODY}
    request = PlanRequest(profile=profile(days=4), excluded=lower_body)

    plan = generator.generate(request)

    assert plan.sessions == [plan.sessions[0]] * 4
    assert CHECKS.run(plan, request) is None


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
    excluded = {"knee_push_up"}  # it hurt before, so no bodyweight chest exercise is left
    request = PlanRequest(profile=profile(days=1), previous=previous, targets=targets, excluded=excluded)

    plan = generator.generate(request)

    assert exercise_ids(plan) == ["wide_push_up", "crunch"]
    assert dose(plan, "wide_push_up") == (2, 12)
    assert CHECKS.run(plan, request) is None


def test_two_replaced_exercises_never_substitute_each_other():
    """push_up gets the last chest exercise left; wide_push_up gets none and does not take push_up's place."""
    targets = [
        Target(exercise_id="push_up", decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id="wide_push_up", decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id="crunch", decision=Decision.HOLD, sets=3, reps=10),
    ]
    request = PlanRequest(profile=profile(days=1), targets=targets)

    plan = generator.generate(request)

    assert exercise_ids(plan) == ["knee_push_up", "crunch"]
    assert CHECKS.run(plan, request) is None


def test_two_replaced_exercises_of_one_group_get_different_substitutes():
    """One substitute for both would appear with two doses, which WorkoutPlan forbids."""
    targets = [
        Target(exercise_id="push_up", decision=Decision.REPLACE, sets=3, reps=10),
        Target(exercise_id="wide_push_up", decision=Decision.REPLACE, sets=2, reps=12),
    ]

    plan = generator.generate(PlanRequest(profile=profile({"dumbbell"}, days=1), targets=targets))

    assert [(p.exercise_id, p.sets, p.reps) for p in plan.sessions[0].exercises] == [
        ("dumbbell_floor_press", 3, 10),
        ("dumbbell_floor_fly", 2, 12),
    ]


def test_an_excluded_exercise_goes_even_when_its_target_would_keep_it():
    """Pain once means never again (ARCHITECTURE.md §8), and TargetCheck agrees."""
    targets = [
        Target(exercise_id="push_up", decision=Decision.HOLD, sets=3, reps=10),
        Target(exercise_id="crunch", decision=Decision.HOLD, sets=3, reps=10),
    ]
    request = PlanRequest(profile=profile(days=1), targets=targets, excluded={"push_up"})

    plan = generator.generate(request)

    assert days_of(plan) == [["wide_push_up", "crunch"]]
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
