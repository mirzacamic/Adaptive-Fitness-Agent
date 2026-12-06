"""The coordinator the UI talks to. It turns a profile or feedback into a checked, saved plan.

The LLM proposes, the code decides: the rules set the targets, the generator proposes a plan, and the check
chain decides whether it is saved. ARCHITECTURE.md §8 is the specification.
"""

import logging

from fitness.domain.adaptation import AdaptationPolicy
from fitness.domain.checks import PlanCheck
from fitness.domain.models import Decision, Feedback, PlanRequest, Target, UserProfile, WorkoutPlan
from fitness.domain.ports import GenerationFailed, PlanGenerator, TrainingRepository

logger = logging.getLogger(__name__)


class PlanRejected(Exception):
    """No valid plan after the last attempt. The old plan is kept."""


class TrainingService:
    """Onboarding, feedback and the read methods for the UI. Everything it knows is in the repository."""

    def __init__(
        self,
        repository: TrainingRepository,
        generator: PlanGenerator,
        policy: AdaptationPolicy,
        check_chain: PlanCheck,
        max_attempts: int = 3,
    ) -> None:
        if max_attempts < 1:
            raise ValueError(f"max_attempts must be at least 1, not {max_attempts}")
        self._repository = repository
        self._generator = generator
        self._policy = policy
        self._check_chain = check_chain
        self._max_attempts = max_attempts

    def onboard(self, profile: UserProfile) -> WorkoutPlan:
        """Create the first plan for a profile. Raises PlanRejected.

        The profile is saved only after its plan: a new profile next to the old plan would not fit it.
        """
        plan = self._generate(PlanRequest(profile=profile, excluded=self._painful()))
        self._repository.save_profile(profile)
        return plan

    def submit_feedback(self, items: list[Feedback]) -> WorkoutPlan:
        """Adapt the current plan to the feedback. Raises PlanRejected, or RuntimeError before onboarding.

        The feedback is saved even if no new plan is accepted. The rules see only these items, because earlier
        feedback already shaped the current plan; from the history, only pain counts, as an exclusion.
        """
        profile = self._repository.load_profile()
        previous = self._repository.latest_plan()
        if profile is None or previous is None:
            raise RuntimeError("There is no plan to give feedback on yet. Onboard first.")
        self._repository.add_feedback(items)
        excluded = self._painful()
        targets = _replace_excluded(self._policy.targets(previous, items), excluded)
        request = PlanRequest(profile=profile, previous=previous, targets=targets, excluded=excluded)
        return self._generate(request)

    def profile(self) -> UserProfile | None:
        """The saved profile, or None before onboarding."""
        return self._repository.load_profile()

    def current_plan(self) -> WorkoutPlan | None:
        """The last accepted plan, or None before onboarding."""
        return self._repository.latest_plan()

    def history(self) -> list[Feedback]:
        """All feedback ever submitted, including feedback whose new plan was rejected."""
        return self._repository.all_feedback()

    def _painful(self) -> set[str]:
        """Every exercise ever reported painful. None of them returns to a plan."""
        return {item.exercise_id for item in self._repository.all_feedback() if item.pain}

    def _generate(self, request: PlanRequest) -> WorkoutPlan:
        """Ask the generator until a plan passes the checks, then save it. Raises PlanRejected.

        A plan the checks reject and a generator that fails both cost one attempt, and the next attempt is told
        why. Any other exception is a bug in the generator, so it is not retried.
        """
        for attempt in range(1, self._max_attempts + 1):
            try:
                plan = self._generator.generate(request)
            except GenerationFailed as error:
                reason = str(error)
                logger.warning(
                    "Attempt %d of %d: no plan from the generator: %s", attempt, self._max_attempts, reason
                )
            else:
                reason = self._check_chain.run(plan, request)
                if reason is None:
                    logger.info("Attempt %d of %d: plan accepted.", attempt, self._max_attempts)
                    self._repository.save_plan(plan)
                    return plan
                logger.warning("Attempt %d of %d: plan rejected: %s", attempt, self._max_attempts, reason)
            request = request.model_copy(update={"rejection": reason})
        raise PlanRejected(f"No valid plan after {self._max_attempts} attempts. The last problem: {reason}")


def _replace_excluded(targets: list[Target], excluded: set[str]) -> list[Target]:
    """Turn the target of every excluded exercise into a replacement, so the generator looks for a substitute.

    An excluded exercise can still be in the plan when the plan after its pain report was rejected. Whatever the
    rules decide for it now, it has to go.
    """
    return [
        target.model_copy(update={"decision": Decision.REPLACE}) if target.exercise_id in excluded else target
        for target in targets
    ]
