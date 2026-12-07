"""B3: the wiring in bootstrap.py (ARCHITECTURE.md §3 and §9).

The tests build the real objects. Settings are passed as a plain dict instead of patching the environment, and
every database is a temporary file. Nothing is patched.
"""

import json
import os
import subprocess
import sys
from importlib.resources import files

import pytest

from fitness.adapters.fake_generator import FakePlanGenerator
from fitness.adapters.langchain_generator import LangChainPlanGenerator
from fitness.adapters.sqlite_repository import SqliteRepository
from fitness.bootstrap import build_check_chain, build_generator, build_policy, build_service, load_catalogue
from fitness.domain.models import (
    Decision,
    Feedback,
    PlannedExercise,
    PlanRequest,
    Session,
    Target,
    UserProfile,
    WorkoutPlan,
)

PROFILE = UserProfile(goal="muscle", experience="beginner", equipment={"dumbbell"}, days_per_week=3)


def plan(*exercise_ids: str) -> WorkoutPlan:
    exercises = [PlannedExercise(exercise_id=exercise_id, sets=3, reps=10) for exercise_id in exercise_ids]
    return WorkoutPlan(sessions=[Session(exercises=exercises)])


def exercise_ids(workout: WorkoutPlan) -> list[str]:
    ids = [planned.exercise_id for session in workout.sessions for planned in session.exercises]
    return list(dict.fromkeys(ids))


def test_catalogue_has_every_exercise_in_the_file():
    entries = json.loads(files("fitness.adapters").joinpath("catalogue.json").read_text(encoding="utf-8"))

    catalogue = load_catalogue()

    assert [catalogue.get(entry["id"]).name for entry in entries] == [entry["name"] for entry in entries]


def test_fake_generator_is_the_default(tmp_path):
    repository = SqliteRepository(tmp_path / "fitness.db")

    for settings in ({}, {"PLAN_GENERATOR": "fake"}):
        assert isinstance(build_generator(settings, load_catalogue(), repository), FakePlanGenerator)


def test_langchain_generator_needs_a_model(tmp_path):
    repository = SqliteRepository(tmp_path / "fitness.db")
    settings = {"PLAN_GENERATOR": "langchain", "LLM_MODEL": "google_genai:gemini-3.5-flash-lite"}

    assert isinstance(build_generator(settings, load_catalogue(), repository), LangChainPlanGenerator)
    with pytest.raises(ValueError, match="needs LLM_MODEL"):
        build_generator({"PLAN_GENERATOR": "langchain"}, load_catalogue(), repository)


def test_unknown_generator_is_refused_with_the_choices(tmp_path):
    settings = {"FITNESS_DB": str(tmp_path / "fitness.db"), "PLAN_GENERATOR": "gpt"}

    with pytest.raises(ValueError, match="'gpt'. Choose one of: fake, langchain"):
        build_service(settings)


def test_rules_are_wired_in_the_spec_order():
    """Replace must come before the others, and Hold, which always matches, last."""
    feedback = [
        Feedback(exercise_id="push_up", sets_completed=2, effort=7, pain=True),  # pain wins over a missed set
        Feedback(exercise_id="wide_push_up", sets_completed=3, effort=4, pain=True),  # pain wins over easy
        Feedback(exercise_id="crunch", sets_completed=3, effort=4),  # easy
        Feedback(exercise_id="lunge", sets_completed=2, effort=7),  # a set missed
        Feedback(exercise_id="superman", sets_completed=3, effort=7),  # fine
    ]

    targets = build_policy().targets(plan("push_up", "wide_push_up", "crunch", "lunge", "superman"), feedback)

    assert [target.decision for target in targets] == [
        Decision.REPLACE,
        Decision.REPLACE,
        Decision.PROGRESS,
        Decision.DELOAD,
        Decision.HOLD,
    ]


def test_check_chain_has_every_check():
    chain = build_check_chain(load_catalogue())
    no_equipment = UserProfile(goal="muscle", experience="beginner", equipment=set(), days_per_week=1)
    request = PlanRequest(profile=no_equipment)
    keep_crunch = PlanRequest(
        profile=no_equipment, targets=[Target(exercise_id="crunch", decision=Decision.HOLD, sets=3, reps=10)]
    )
    two_days = PlanRequest(profile=no_equipment.model_copy(update={"days_per_week": 2}))

    assert chain.run(plan("push_up"), request) is None
    assert chain.run(plan("invented"), request).startswith("Unknown exercises")
    assert chain.run(plan("dumbbell_row"), request).startswith("Not possible with the user's equipment")
    assert chain.run(plan("push_up"), keep_crunch).startswith("Targets not followed")
    assert chain.run(plan("push_up"), two_days).startswith("Sessions: 1, training days: 2")  # added after v1


def test_one_round_through_the_wired_app(tmp_path):
    """Onboarding, feedback and a new plan with SQLite and the fake generator, read back by a fresh service."""
    settings = {"FITNESS_DB": str(tmp_path / "fitness.db")}
    service = build_service(settings)

    first = service.onboard(PROFILE)
    painful, easy, *_ = exercise_ids(first)
    items = [
        Feedback(exercise_id=painful, sets_completed=3, effort=5, pain=True),
        Feedback(exercise_id=easy, sets_completed=3, effort=4),
    ]
    second = service.submit_feedback(items)

    assert painful not in exercise_ids(second)
    assert (tmp_path / "fitness.db").exists()
    reopened = build_service(settings)
    assert reopened.profile() == PROFILE
    assert reopened.current_plan() == second
    assert reopened.history() == items


def test_the_app_shows_every_attempt_on_the_console(tmp_path):
    """Run in a fresh Python, where nothing has set up logging yet, as when the app starts."""
    script = (
        "from fitness.bootstrap import build_service\n"
        "from fitness.domain.models import UserProfile\n"
        "profile = UserProfile(goal='muscle', experience='beginner', equipment=set(), days_per_week=1)\n"
        "build_service().onboard(profile)\n"
    )
    environment = {**os.environ, "FITNESS_DB": str(tmp_path / "fitness.db"), "PLAN_GENERATOR": "fake"}

    result = subprocess.run([sys.executable, "-c", script], env=environment, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert "fitness.application.service: Attempt 1 of 3: plan accepted." in result.stderr
    assert (tmp_path / "fitness.db").exists()
