"""The Streamlit screens. Start the app with `streamlit run src/fitness/ui/app.py`.

The screens hold no business logic. They turn the form input into a UserProfile or Feedback, hand it to
TrainingService, and show what comes back. Goals and experience levels come from the model, exercise names and
equipment from the catalogue; none of them is typed in here.
"""

from collections.abc import Callable
from typing import get_args

import streamlit as st

from fitness.application.service import PlanRejected, TrainingService
from fitness.bootstrap import build_service, load_catalogue
from fitness.domain.catalogue import ExerciseCatalogue
from fitness.domain.models import Feedback, PlannedExercise, UserProfile, WorkoutPlan

GOALS = get_args(UserProfile.model_fields["goal"].annotation)
EXPERIENCE = get_args(UserProfile.model_fields["experience"].annotation)
MIN_DAYS, MAX_DAYS = 1, 6  # what UserProfile allows for days_per_week
DEFAULT_EFFORT = 7  # with every set done and no pain, this keeps an exercise as it is
VIEWS = ["Plan", "Feedback", "History"]


def show(service: TrainingService, catalogue: ExerciseCatalogue) -> None:
    """Draw the app: onboarding on the first visit, afterwards the plan, the feedback form and the history."""
    st.title("Adaptive Fitness Agent")
    notice = st.session_state.pop("notice", None)
    if notice:
        st.success(notice)
    profile = service.profile()
    plan = service.current_plan()
    if profile is None or plan is None:
        _onboarding(service, catalogue)
        return
    _profile_sidebar(profile)
    if st.session_state.pop("show_plan", False):
        st.session_state["view"] = "Plan"  # after a new plan, show it instead of the emptied form
    plan_tab, feedback_tab, history_tab = st.tabs(VIEWS, key="view", on_change="rerun")
    with plan_tab:
        _plan(plan, catalogue)
    with feedback_tab:
        _feedback_form(service, plan, catalogue)
    with history_tab:
        _history(service.history(), catalogue)


def _onboarding(service: TrainingService, catalogue: ExerciseCatalogue) -> None:
    st.header("Your profile")
    with st.form("onboarding"):
        goal = st.selectbox("Goal", GOALS, format_func=_label, key="goal")
        experience = st.selectbox("Experience", EXPERIENCE, format_func=_label, key="experience")
        equipment = st.multiselect(
            "Equipment you have", catalogue.equipment_options(), format_func=_label, key="equipment",
            help="Exercises without equipment are always possible.",
        )
        days = st.slider("Training days per week", MIN_DAYS, MAX_DAYS, 3, key="days")
        submitted = st.form_submit_button("Create my plan")
    if submitted:
        profile = UserProfile(goal=goal, experience=experience, equipment=set(equipment), days_per_week=days)
        _ask_for_plan(lambda: service.onboard(profile), "Your first plan is ready.")


def _profile_sidebar(profile: UserProfile) -> None:
    with st.sidebar:
        st.header("Your profile")
        st.write(f"**Goal:** {_label(profile.goal)}")
        st.write(f"**Experience:** {_label(profile.experience)}")
        st.write(f"**Equipment:** {', '.join(_label(item) for item in sorted(profile.equipment)) or 'none'}")
        st.write(f"**Training days per week:** {profile.days_per_week}")


def _plan(plan: WorkoutPlan, catalogue: ExerciseCatalogue) -> None:
    for day, session in enumerate(plan.sessions, start=1):
        st.subheader(f"Day {day}")
        st.table([_plan_row(planned, catalogue) for planned in session.exercises])


def _plan_row(planned: PlannedExercise, catalogue: ExerciseCatalogue) -> dict[str, str | int]:
    exercise = catalogue.get(planned.exercise_id)
    return {
        "Exercise": exercise.name if exercise else planned.exercise_id,
        "Muscle group": _label(exercise.muscle_group) if exercise else "",
        "Equipment": _label(exercise.equipment) if exercise else "",
        "Sets": planned.sets,
        "Reps": planned.reps,
    }


def _feedback_form(service: TrainingService, plan: WorkoutPlan, catalogue: ExerciseCatalogue) -> None:
    st.write(
        "Rate each exercise of your last training. An exercise you leave as it is keeps its sets and reps. "
        "Effort: 1 is very easy, 10 is the most you can do."
    )
    ratings = []
    with st.form("feedback", clear_on_submit=True):
        for planned in _distinct(plan):
            exercise_id = planned.exercise_id
            st.markdown(f"**{_name(catalogue, exercise_id)}**, planned {planned.sets} × {planned.reps}")
            sets_column, effort_column, pain_column = st.columns([1, 2, 1])
            sets = sets_column.number_input(
                "Sets done", min_value=0, max_value=planned.sets, value=planned.sets, key=f"sets_{exercise_id}"
            )
            effort = effort_column.slider("Effort", 1, 10, DEFAULT_EFFORT, key=f"effort_{exercise_id}")
            pain = pain_column.checkbox("Pain", key=f"pain_{exercise_id}")
            ratings.append(Feedback(exercise_id=exercise_id, sets_completed=sets, effort=effort, pain=pain))
        submitted = st.form_submit_button("Submit feedback")
    if submitted:
        _ask_for_plan(lambda: service.submit_feedback(ratings), "Your plan is adapted to your feedback.")


def _history(feedback: list[Feedback], catalogue: ExerciseCatalogue) -> None:
    if not feedback:
        st.info("No feedback yet.")
        return
    st.table(
        [
            {
                "Date": item.day.isoformat(),
                "Exercise": _name(catalogue, item.exercise_id),
                "Sets done": item.sets_completed,
                "Effort": item.effort,
                "Pain": "yes" if item.pain else "",
            }
            for item in reversed(feedback)
        ]
    )


def _ask_for_plan(request: Callable[[], WorkoutPlan], success: str) -> None:
    """Run the service call. On success show the new state; if no plan was accepted, say so."""
    try:
        request()
    except PlanRejected as error:
        st.error(f"No new plan this time, so your current plan stays. {error}")
        return
    st.session_state["notice"] = success
    st.session_state["show_plan"] = True
    st.rerun()


def _distinct(plan: WorkoutPlan) -> list[PlannedExercise]:
    """Every exercise once, in the order it first appears. It has the same sets and reps everywhere."""
    first: dict[str, PlannedExercise] = {}
    for session in plan.sessions:
        for planned in session.exercises:
            first.setdefault(planned.exercise_id, planned)
    return list(first.values())


def _name(catalogue: ExerciseCatalogue, exercise_id: str) -> str:
    exercise = catalogue.get(exercise_id)
    return exercise.name if exercise else exercise_id


def _label(value: str) -> str:
    """`pull_up_bar` becomes "Pull up bar"."""
    return value.replace("_", " ").capitalize()


@st.cache_resource
def _app() -> tuple[TrainingService, ExerciseCatalogue]:
    """Built once per server, not on every rerun."""
    return build_service(), load_catalogue()


if __name__ == "__main__":  # true under `streamlit run`, false when tests import show()
    show(*_app())
