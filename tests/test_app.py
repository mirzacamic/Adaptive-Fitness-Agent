"""B4: the Streamlit screens, driven by Streamlit's own test runner (AppTest).

AppTest runs the screens with a real TrainingService on a temporary database, handed in as an argument.
Nothing is patched.
"""

import os
import subprocess
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

from fitness.adapters.sqlite_repository import SqliteRepository
from fitness.application.service import TrainingService
from fitness.bootstrap import build_check_chain, build_policy, build_service, load_catalogue
from fitness.domain.models import PlanRequest, UserProfile, WorkoutPlan
from fitness.domain.ports import GenerationFailed, PlanGenerator

CATALOGUE = load_catalogue()
APP_FILE = Path(__file__).parent.parent / "src" / "fitness" / "ui" / "app.py"


def run_app(service, catalogue):
    """AppTest runs this function as the script; it imports what it needs itself."""
    from fitness.ui.app import show

    show(service, catalogue)


def app(service: TrainingService) -> AppTest:
    arguments = {"service": service, "catalogue": CATALOGUE}
    return AppTest.from_function(run_app, kwargs=arguments, default_timeout=10)


def onboarded(tmp_path, equipment: set[str], days: int) -> TrainingService:
    service = build_service({"FITNESS_DB": str(tmp_path / "fitness.db")})
    service.onboard(UserProfile(goal="muscle", experience="beginner", equipment=equipment, days_per_week=days))
    return service


def table_column(table, column: str) -> list:
    return list(table.value[column])


class AlwaysFails(PlanGenerator):
    """Stand-in for an LLM that never delivers a valid plan."""

    def generate(self, request: PlanRequest) -> WorkoutPlan:
        raise GenerationFailed("the model is down")


def test_first_visit_shows_onboarding_with_the_catalogue_equipment(tmp_path):
    at = app(build_service({"FITNESS_DB": str(tmp_path / "fitness.db")})).run()

    assert not at.exception
    assert at.multiselect(key="equipment").options == ["Barbell", "Dumbbell", "Kettlebell", "Pull up bar"]
    assert at.selectbox(key="goal").options == ["Strength", "Muscle", "Endurance"]
    assert len(at.tabs) == 0


def test_onboarding_shows_a_plan_with_one_table_per_training_day(tmp_path):
    service = build_service({"FITNESS_DB": str(tmp_path / "fitness.db")})
    at = app(service).run()

    at.selectbox(key="goal").set_value("strength")
    at.multiselect(key="equipment").set_value(["dumbbell"])
    at.slider(key="days").set_value(4)
    at.button[0].click().run()

    assert not at.exception
    assert at.success[0].value == "Your first plan is ready."
    assert [tab.label for tab in at.tabs] == ["Plan", "Feedback", "History"]
    assert [header.value for header in at.tabs[0].subheader] == ["Day 1", "Day 2", "Day 3", "Day 4"]
    assert service.profile().equipment == {"dumbbell"}
    day_one = at.tabs[0].table[0]
    equipment_and_sets = zip(table_column(day_one, "Equipment"), table_column(day_one, "Sets"))
    # The strength dose. Bodyweight exercises get more reps: they cannot get heavier.
    assert {sets for equipment, sets in equipment_and_sets if equipment == "Dumbbell"} == {5}


def test_plan_shows_exercise_names_not_ids(tmp_path):
    service = onboarded(tmp_path, equipment=set(), days=1)

    at = app(service).run()

    names = table_column(at.tabs[0].table[0], "Exercise")
    assert "Push-up" in names
    assert "push_up" not in names


def test_pain_in_the_feedback_form_gives_a_plan_without_that_exercise(tmp_path):
    service = onboarded(tmp_path, equipment=set(), days=1)
    at = app(service)
    at.session_state["view"] = "Feedback"  # the user is on the Feedback tab
    at.run()

    at.checkbox(key="pain_push_up").check()
    at.number_input(key="sets_crunch").set_value(2)
    at.tabs[1].button[0].click().run()

    assert not at.exception
    assert at.success[0].value == "Your plan is adapted to your feedback."
    assert at.session_state["view"] == "Plan"  # the new plan is shown, not the emptied form
    assert "Push-up" not in table_column(at.tabs[0].table[0], "Exercise")
    history = at.tabs[2].table[0]
    assert len(history.value) == 6  # one row per exercise of the old plan
    assert table_column(history, "Pain").count("yes") == 1
    assert table_column(history, "Exercise")[0] == "Crunch"  # newest first: the last rating comes first
    assert dict(zip(table_column(history, "Exercise"), table_column(history, "Sets done")))["Crunch"] == 2


def test_untouched_feedback_form_keeps_the_plan(tmp_path):
    service = onboarded(tmp_path, equipment=set(), days=2)
    before = service.current_plan()
    at = app(service).run()

    at.tabs[1].button[0].click().run()

    assert not at.exception
    assert service.current_plan() == before


def test_rejected_plan_shows_a_message_and_keeps_the_old_plan(tmp_path):
    first = onboarded(tmp_path, equipment=set(), days=1)
    old_plan = first.current_plan()
    failing = TrainingService(
        SqliteRepository(tmp_path / "fitness.db"), AlwaysFails(), build_policy(), build_check_chain(CATALOGUE)
    )
    at = app(failing).run()

    at.tabs[1].button[0].click().run()

    assert not at.exception
    assert "your current plan stays" in at.error[0].value
    assert "the model is down" in at.error[0].value
    assert failing.current_plan() == old_plan


def test_the_app_file_starts_on_its_own(tmp_path):
    """The real entry point builds the service from the environment. Runs in a fresh Python, in a temporary
    folder."""
    script = (
        "import sys\n"
        "from streamlit.testing.v1 import AppTest\n"
        "at = AppTest.from_file(sys.argv[1], default_timeout=30).run()\n"
        "assert not at.exception, at.exception\n"
        "print(at.title[0].value, '|', at.header[0].value)\n"
    )
    environment = {**os.environ, "FITNESS_DB": str(tmp_path / "fitness.db"), "PLAN_GENERATOR": "fake"}

    command = [sys.executable, "-c", script, str(APP_FILE)]
    result = subprocess.run(command, cwd=tmp_path, env=environment, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert "Adaptive Fitness Agent | Your profile" in result.stdout
