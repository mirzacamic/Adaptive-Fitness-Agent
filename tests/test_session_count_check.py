"""SessionCountCheck, the link added after v1 for the scalability experiment (ARCHITECTURE.md §7, §12).

Nothing is patched: the plans are written by hand, and the chain test uses a small check of its own.
"""

import pytest

from fitness.domain.checks import PlanCheck
from fitness.domain.models import PlannedExercise, PlanRequest, Session, UserProfile, WorkoutPlan
from fitness.domain.session_count_check import SessionCountCheck


def plan(sessions: int) -> WorkoutPlan:
    session = Session(exercises=[PlannedExercise(exercise_id="push_up", sets=3, reps=10)])
    return WorkoutPlan(sessions=[session] * sessions)


def request(days: int) -> PlanRequest:
    profile = UserProfile(goal="muscle", experience="beginner", equipment=set(), days_per_week=days)
    return PlanRequest(profile=profile)


class Refuses(PlanCheck):
    """A next link that always finds a problem, so the test sees whether the plan was handed on."""

    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        return "refused by the next check"


@pytest.mark.parametrize("days", range(1, 7))
def test_one_session_per_training_day_passes(days):
    assert SessionCountCheck().run(plan(days), request(days)) is None


@pytest.mark.parametrize(("sessions", "days"), [(2, 3), (4, 3), (1, 6)])
def test_another_number_of_sessions_is_refused_with_both_numbers(sessions, days):
    assert SessionCountCheck().run(plan(sessions), request(days)) == (
        f"Sessions: {sessions}, training days: {days}. Write exactly one session per training day."
    )


def test_a_passing_plan_goes_on_to_the_next_check_and_a_refused_one_does_not():
    check = SessionCountCheck(Refuses())

    assert check.run(plan(3), request(3)) == "refused by the next check"
    assert check.run(plan(2), request(3)).startswith("Sessions: 2")
