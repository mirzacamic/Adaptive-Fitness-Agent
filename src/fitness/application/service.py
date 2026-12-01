from fitness.domain.adaptation import AdaptationPolicy
from fitness.domain.checks import PlanCheck
from fitness.domain.models import Feedback, UserProfile, WorkoutPlan
from fitness.domain.ports import PlanGenerator, TrainingRepository


class PlanRejected(Exception):
    """No valid plan after the last attempt. The old plan is kept."""


class TrainingService:
    def __init__(
        self,
        repository: TrainingRepository,
        generator: PlanGenerator,
        policy: AdaptationPolicy,
        check_chain: PlanCheck,
        max_attempts: int = 3,
    ) -> None:
        self._repository = repository
        self._generator = generator
        self._policy = policy
        self._check_chain = check_chain
        self._max_attempts = max_attempts

    def onboard(self, profile: UserProfile) -> WorkoutPlan:
        """Create the first plan for a profile. Raises PlanRejected."""
        raise NotImplementedError

    def submit_feedback(self, items: list[Feedback]) -> WorkoutPlan:
        """Adapt the current plan to the feedback. Raises PlanRejected."""
        raise NotImplementedError

    def profile(self) -> UserProfile | None:
        raise NotImplementedError

    def current_plan(self) -> WorkoutPlan | None:
        raise NotImplementedError

    def history(self) -> list[Feedback]:
        raise NotImplementedError
