"""Step 1: the skeleton imports, and the few parts with behaviour work."""

import importlib
import pkgutil

import pytest
from pydantic import ValidationError

import fitness
from fitness.domain.models import PlannedExercise, Session, WorkoutPlan
from fitness.domain.ports import TrainingRepository


def plan(*prescriptions: tuple[str, int, int]) -> WorkoutPlan:
    """Build a plan with one session per (exercise_id, sets, reps)."""
    return WorkoutPlan(
        sessions=[
            Session(exercises=[PlannedExercise(exercise_id=exercise_id, sets=sets, reps=reps)])
            for exercise_id, sets, reps in prescriptions
        ]
    )


def test_every_module_imports():
    names = [module.name for module in pkgutil.walk_packages(fitness.__path__, "fitness.")]

    assert {"fitness.bootstrap", "fitness.application.service", "fitness.domain.ports"} <= set(names)
    for name in names:
        importlib.import_module(name)


def test_plan_repeats_an_exercise_only_with_the_same_sets_and_reps():
    plan(("push_up", 3, 8), ("crunch", 2, 12), ("push_up", 3, 8))

    with pytest.raises(ValidationError, match="push_up must have the same sets and reps"):
        plan(("push_up", 3, 8), ("push_up", 5, 5))


def test_a_plan_lists_each_exercise_once_in_the_order_it_first_appears():
    workout = plan(("push_up", 3, 8), ("crunch", 2, 12), ("push_up", 3, 8))

    assert workout.distinct_exercises() == [
        PlannedExercise(exercise_id="push_up", sets=3, reps=8),
        PlannedExercise(exercise_id="crunch", sets=2, reps=12),
    ]


def test_incomplete_port_implementation_cannot_be_created():
    class ForgetsEverything(TrainingRepository):
        pass

    with pytest.raises(TypeError, match="add_feedback"):
        ForgetsEverything()
