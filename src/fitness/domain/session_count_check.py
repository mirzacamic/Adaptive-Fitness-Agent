"""SessionCountCheck: a fourth link for the plan checks (ARCHITECTURE.md §7).

It was added after the tag v1, in a file of its own, to measure how open the chain is to extension: among the
files that existed at v1, only bootstrap.py changed (ARCHITECTURE.md §12).
"""

from .checks import PlanCheck
from .models import PlanRequest, WorkoutPlan


class SessionCountCheck(PlanCheck):
    """The plan has one session per training day."""

    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        sessions, days = len(plan.sessions), request.profile.days_per_week
        if sessions == days:
            return None
        return f"Sessions: {sessions}, training days: {days}. Write exactly one session per training day."
