"""B1: the SQLite repository (Repository pattern, ARCHITECTURE.md §9).

Every test uses its own temporary database file, not ":memory:", because the repository opens a new
connection for every call and an in-memory database would vanish in between. Nothing is patched.
"""

import gc
import sys
import threading
import warnings
from datetime import date

import pytest

from fitness.adapters.sqlite_repository import SqliteRepository
from fitness.domain.models import Feedback, PlannedExercise, Session, UserProfile, WorkoutPlan

PROFILE = UserProfile(goal="strength", experience="beginner", equipment={"none", "dumbbell"}, days_per_week=3)

FEEDBACK = [
    Feedback(exercise_id="push_up", sets_completed=3, effort=5, day=date(2026, 12, 1)),
    Feedback(exercise_id="crunch", sets_completed=1, effort=9, pain=True, day=date(2026, 12, 1)),
]


def plan(*exercise_ids: str) -> WorkoutPlan:
    """Build a plan with one session holding the given exercises."""
    exercises = [PlannedExercise(exercise_id=exercise_id, sets=3, reps=10) for exercise_id in exercise_ids]
    return WorkoutPlan(sessions=[Session(exercises=exercises)])


@pytest.fixture
def repository(tmp_path) -> SqliteRepository:
    return SqliteRepository(tmp_path / "fitness.db")


def test_new_database_is_empty(repository):
    assert repository.load_profile() is None
    assert repository.latest_plan() is None
    assert repository.all_feedback() == []


def test_profile_comes_back_unchanged_including_the_equipment_set(repository):
    repository.save_profile(PROFILE)

    assert repository.load_profile() == PROFILE


def test_saving_a_profile_replaces_the_old_one(repository):
    changed = UserProfile(goal="endurance", experience="advanced", equipment={"none"}, days_per_week=5)

    repository.save_profile(PROFILE)
    repository.save_profile(changed)

    assert repository.load_profile() == changed


def test_latest_plan_is_the_last_one_saved(repository):
    repository.save_plan(plan("push_up"))
    repository.save_plan(plan("crunch", "lunge"))

    assert repository.latest_plan() == plan("crunch", "lunge")


def test_feedback_keeps_every_field_and_the_order_across_submissions(repository):
    later = [Feedback(exercise_id="push_up", sets_completed=2, effort=7, day=date(2026, 12, 3))]

    repository.add_feedback(FEEDBACK)
    repository.add_feedback(later)

    assert repository.all_feedback() == FEEDBACK + later


def test_data_survives_a_new_repository_on_the_same_file(tmp_path):
    path = tmp_path / "fitness.db"
    first = SqliteRepository(path)
    first.save_profile(PROFILE)
    first.save_plan(plan("push_up"))
    first.add_feedback(FEEDBACK)

    reopened = SqliteRepository(path)

    assert reopened.load_profile() == PROFILE
    assert reopened.latest_plan() == plan("push_up")
    assert reopened.all_feedback() == FEEDBACK


def test_works_when_called_from_another_thread(repository):
    """Streamlit runs each rerun in its own thread. One connection kept for all calls would fail here."""
    repository.save_profile(PROFILE)
    errors: list[Exception] = []

    def use_repository() -> None:
        try:
            repository.save_plan(plan("push_up"))
            assert repository.load_profile() == PROFILE
        except Exception as error:  # collected here, so the test fails in the main thread
            errors.append(error)

    worker = threading.Thread(target=use_repository)
    worker.start()
    worker.join()

    assert errors == []
    assert repository.latest_plan() == plan("push_up")


@pytest.mark.skipif(sys.version_info < (3, 13), reason="sqlite3 warns about unclosed connections from 3.13 on")
def test_every_call_closes_its_connection(tmp_path):
    """An open connection locks the database file on Windows."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        repository = SqliteRepository(tmp_path / "fitness.db")
        repository.save_profile(PROFILE)
        repository.load_profile()
        repository.save_plan(plan("push_up"))
        repository.latest_plan()
        repository.add_feedback(FEEDBACK)
        repository.all_feedback()
        gc.collect()

    unclosed = [str(warning.message) for warning in caught if "sqlite3" in str(warning.message)]
    assert unclosed == []
