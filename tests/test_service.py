"""A4: TrainingService, which coordinates the rules, the generator, the checks and the repository.

ARCHITECTURE.md §8 is the specification these tests check. Nothing is patched: the repository and the generator
are small stand-ins written by hand, and the rules and checks are the real ones.
"""

import logging

import pytest

from fitness.application.service import PlanRejected, TrainingService
from fitness.domain.adaptation import AdaptationPolicy, Deload, Hold, Progress, Replace
from fitness.domain.catalogue import ExerciseCatalogue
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
from fitness.domain.ports import GenerationFailed, PlanGenerator, TrainingRepository

CATALOGUE = ExerciseCatalogue(
    [
        Exercise(id="push_up", name="Push-up", muscle_group="chest", equipment="none"),
        Exercise(id="wide_push_up", name="Wide push-up", muscle_group="chest", equipment="none"),
        Exercise(id="bodyweight_squat", name="Bodyweight squat", muscle_group="legs", equipment="none"),
        Exercise(id="dumbbell_row", name="Dumbbell row", muscle_group="back", equipment="dumbbell"),
    ]
)
PROFILE = UserProfile(goal="muscle", experience="beginner", equipment={"dumbbell"}, days_per_week=2)
UNKNOWN_EXERCISE = "Unknown exercises: magic_press. Use only exercises from the catalogue."


class InMemoryRepository(TrainingRepository):
    """Keeps every save in a list, so a test can see what was saved and in which order."""

    def __init__(
        self,
        profile: UserProfile | None = None,
        plan: WorkoutPlan | None = None,
        feedback: list[Feedback] | None = None,
    ) -> None:
        self.profiles = [profile] if profile else []
        self.plans = [plan] if plan else []
        self.feedback = list(feedback or [])

    def save_profile(self, profile: UserProfile) -> None:
        self.profiles.append(profile)

    def load_profile(self) -> UserProfile | None:
        return self.profiles[-1] if self.profiles else None

    def save_plan(self, plan: WorkoutPlan) -> None:
        self.plans.append(plan)

    def latest_plan(self) -> WorkoutPlan | None:
        return self.plans[-1] if self.plans else None

    def add_feedback(self, items: list[Feedback]) -> None:
        self.feedback.extend(items)

    def all_feedback(self) -> list[Feedback]:
        return list(self.feedback)


class ScriptedGenerator(PlanGenerator):
    """Answers each call with the next plan in its script, or raises the next exception. Keeps every request."""

    def __init__(self, *script: WorkoutPlan | Exception) -> None:
        self._script = list(script)
        self.requests: list[PlanRequest] = []

    def generate(self, request: PlanRequest) -> WorkoutPlan:
        self.requests.append(request)
        answer = self._script.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def planned(exercise_id: str, sets: int = 3, reps: int = 10) -> PlannedExercise:
    return PlannedExercise(exercise_id=exercise_id, sets=sets, reps=reps)


def plan(*sessions: list[PlannedExercise]) -> WorkoutPlan:
    return WorkoutPlan(sessions=[Session(exercises=exercises) for exercises in sessions])


def rating(exercise_id: str, sets_completed: int = 3, effort: int = 7, pain: bool = False) -> Feedback:
    """By default: all 3 sets done at medium effort, which holds."""
    return Feedback(exercise_id=exercise_id, sets_completed=sets_completed, effort=effort, pain=pain)


def target(exercise_id: str, decision: Decision = Decision.HOLD, sets: int = 3, reps: int = 10) -> Target:
    return Target(exercise_id=exercise_id, decision=decision, sets=sets, reps=reps)


def service(repository: TrainingRepository, generator: PlanGenerator, max_attempts: int = 3) -> TrainingService:
    """Wired like the app: the rules in the order of §6, the checks in the order of §7."""
    policy = AdaptationPolicy([Replace(), Deload(), Progress(), Hold()])
    checks = KnownExerciseCheck(CATALOGUE, EquipmentCheck(CATALOGUE, TargetCheck()))
    return TrainingService(repository, generator, policy, checks, max_attempts)


def rejections(generator: ScriptedGenerator) -> list[str | None]:
    return [request.rejection for request in generator.requests]


CURRENT = plan([planned("push_up"), planned("bodyweight_squat")], [planned("dumbbell_row"), planned("push_up")])
WITHOUT_PUSH_UP = plan([planned("wide_push_up"), planned("bodyweight_squat")], [planned("dumbbell_row")])
INVENTED = plan([planned("magic_press")])


def onboarded(feedback: list[Feedback] | None = None) -> InMemoryRepository:
    """A user with a profile and the plan CURRENT."""
    return InMemoryRepository(PROFILE, CURRENT, feedback)


# Onboarding


def test_onboarding_saves_and_returns_the_first_plan():
    repository, generator = InMemoryRepository(), ScriptedGenerator(CURRENT)

    assert service(repository, generator).onboard(PROFILE) == CURRENT
    assert repository.load_profile() == PROFILE
    assert repository.latest_plan() == CURRENT
    assert generator.requests == [PlanRequest(profile=PROFILE)]


def test_a_rejected_onboarding_keeps_the_old_profile_and_plan():
    """A new profile saved next to the old plan would not fit it."""
    repository = onboarded()
    new_profile = PROFILE.model_copy(update={"days_per_week": 4})
    generator = ScriptedGenerator(INVENTED, INVENTED, INVENTED)

    with pytest.raises(PlanRejected):
        service(repository, generator).onboard(new_profile)

    assert repository.profiles == [PROFILE]
    assert repository.plans == [CURRENT]


def test_onboarding_excludes_every_exercise_ever_reported_painful():
    history = [rating("push_up", pain=True), rating("bodyweight_squat"), rating("dumbbell_row", pain=True)]
    generator = ScriptedGenerator(plan([planned("bodyweight_squat")]))

    service(InMemoryRepository(feedback=history), generator).onboard(PROFILE)

    assert generator.requests[0].excluded == {"push_up", "dumbbell_row"}


# Feedback


def test_feedback_is_saved_and_turns_into_targets_for_the_next_plan():
    repository = onboarded()
    items = [rating("push_up", effort=5), rating("dumbbell_row", effort=9)]
    adapted = plan(
        [planned("push_up", reps=11), planned("bodyweight_squat")],
        [planned("dumbbell_row", sets=2), planned("push_up", reps=11)],
    )
    generator = ScriptedGenerator(adapted)

    assert service(repository, generator).submit_feedback(items) == adapted
    assert repository.all_feedback() == items
    assert repository.plans == [CURRENT, adapted]
    assert generator.requests == [
        PlanRequest(
            profile=PROFILE,
            previous=CURRENT,
            targets=[
                target("push_up", Decision.PROGRESS, reps=11),
                target("bodyweight_squat"),
                target("dumbbell_row", Decision.DELOAD, sets=2),
            ],
        )
    ]


def test_a_painful_exercise_is_replaced_and_stays_excluded():
    generator = ScriptedGenerator(WITHOUT_PUSH_UP, WITHOUT_PUSH_UP)
    training = service(onboarded(), generator)

    training.submit_feedback([rating("push_up", pain=True)])
    training.submit_feedback([rating("bodyweight_squat")])

    first, second = generator.requests
    assert target("push_up", Decision.REPLACE) in first.targets
    assert first.excluded == second.excluded == {"push_up"}


def test_an_excluded_exercise_left_in_the_plan_must_be_replaced_whatever_its_rating():
    """The plan after the pain report was rejected, so the current plan still contains the painful exercise."""
    generator = ScriptedGenerator(WITHOUT_PUSH_UP)

    service(onboarded([rating("push_up", pain=True)]), generator).submit_feedback([rating("push_up", effort=5)])

    decisions = {each.exercise_id: each.decision for each in generator.requests[0].targets}
    assert decisions == {
        "push_up": Decision.REPLACE,
        "bodyweight_squat": Decision.HOLD,
        "dumbbell_row": Decision.HOLD,
    }


def test_the_rules_see_only_the_submitted_feedback():
    """Older feedback already shaped the current plan. Applying it again would deload the row a second time."""
    generator = ScriptedGenerator(CURRENT)

    service(onboarded([rating("dumbbell_row", effort=10)]), generator).submit_feedback([rating("push_up")])

    assert {each.decision for each in generator.requests[0].targets} == {Decision.HOLD}


def test_feedback_without_a_new_plan_is_kept_and_counts_twice_if_submitted_again():
    """The accepted limit of §8. The rules use only the submitted items, so only the history shows it."""
    repository = onboarded()
    items = [rating("push_up", pain=True)]
    generator = ScriptedGenerator(INVENTED, INVENTED, INVENTED, WITHOUT_PUSH_UP)
    training = service(repository, generator)

    with pytest.raises(PlanRejected):
        training.submit_feedback(items)
    assert repository.plans == [CURRENT]
    assert repository.all_feedback() == items

    assert training.submit_feedback(items) == WITHOUT_PUSH_UP
    assert repository.all_feedback() == items + items


@pytest.mark.parametrize(
    "repository",
    [
        pytest.param(InMemoryRepository(), id="nothing stored"),
        pytest.param(InMemoryRepository(PROFILE), id="profile without plan"),
        pytest.param(InMemoryRepository(plan=CURRENT), id="plan without profile"),
    ],
)
def test_feedback_before_onboarding_is_refused_and_not_saved(repository):
    generator = ScriptedGenerator()

    with pytest.raises(RuntimeError, match="Onboard first"):
        service(repository, generator).submit_feedback([rating("push_up")])

    assert repository.all_feedback() == []
    assert generator.requests == []


# The generate loop


def test_a_plan_the_checks_reject_is_retried_with_the_violation():
    repository, generator = InMemoryRepository(), ScriptedGenerator(INVENTED, CURRENT)

    assert service(repository, generator).onboard(PROFILE) == CURRENT
    assert rejections(generator) == [None, UNKNOWN_EXERCISE]
    assert repository.plans == [CURRENT]


def test_a_plan_that_ignores_the_targets_is_retried():
    """The rules decide, not the generator: an unchanged plan does not carry out the progression."""
    adapted = plan([planned("push_up", reps=11), planned("bodyweight_squat")], [planned("dumbbell_row")])
    generator = ScriptedGenerator(CURRENT, adapted)

    assert service(onboarded(), generator).submit_feedback([rating("push_up", effort=5)]) == adapted
    assert rejections(generator) == [
        None,
        "Targets not followed: push_up must have 3 sets of 11 reps, not 3 sets of 10 reps.",
    ]


def test_a_generator_failure_is_retried_with_its_message():
    generator = ScriptedGenerator(GenerationFailed("The model answered without a plan."), CURRENT)

    assert service(InMemoryRepository(), generator).onboard(PROFILE) == CURRENT
    assert rejections(generator) == [None, "The model answered without a plan."]


def test_after_the_last_failed_attempt_the_plan_is_rejected_and_the_old_one_kept():
    repository = onboarded()
    generator = ScriptedGenerator(GenerationFailed("timeout"), INVENTED, GenerationFailed("quota exceeded"))

    with pytest.raises(PlanRejected, match="after 3 attempts. The last problem: quota exceeded"):
        service(repository, generator).submit_feedback([rating("push_up")])

    assert rejections(generator) == [None, "timeout", UNKNOWN_EXERCISE]  # each retry hears only the last reason
    assert repository.plans == [CURRENT]


def test_the_number_of_attempts_can_be_set():
    fifth_try = ScriptedGenerator(INVENTED, INVENTED, INVENTED, INVENTED, CURRENT)
    assert service(InMemoryRepository(), fifth_try, max_attempts=5).onboard(PROFILE) == CURRENT

    first_try_only = ScriptedGenerator(INVENTED, CURRENT)
    with pytest.raises(PlanRejected, match="after 1 attempts"):
        service(InMemoryRepository(), first_try_only, max_attempts=1).onboard(PROFILE)
    assert len(first_try_only.requests) == 1


def test_at_least_one_attempt_is_required():
    with pytest.raises(ValueError, match="max_attempts must be at least 1"):
        service(InMemoryRepository(), ScriptedGenerator(), max_attempts=0)


def test_a_generator_that_breaks_its_contract_is_not_retried():
    """Only GenerationFailed is an expected failure. Any other exception is a bug and must stay visible."""
    generator = ScriptedGenerator(ValueError("a bug in the generator"), CURRENT)

    with pytest.raises(ValueError, match="a bug in the generator"):
        service(InMemoryRepository(), generator).onboard(PROFILE)

    assert len(generator.requests) == 1


def test_every_attempt_is_logged_with_its_number_and_reason(caplog):
    generator = ScriptedGenerator(GenerationFailed("timeout"), INVENTED, CURRENT)

    with caplog.at_level(logging.INFO, logger="fitness.application.service"):
        service(InMemoryRepository(), generator).onboard(PROFILE)

    assert [(record.levelname, record.getMessage()) for record in caplog.records] == [
        ("WARNING", "Attempt 1 of 3: no plan from the generator: timeout"),
        ("WARNING", f"Attempt 2 of 3: plan rejected: {UNKNOWN_EXERCISE}"),
        ("INFO", "Attempt 3 of 3: plan accepted."),
    ]


# Read methods for the UI


def test_the_read_methods_show_what_is_stored():
    empty = service(InMemoryRepository(), ScriptedGenerator())
    assert (empty.profile(), empty.current_plan(), empty.history()) == (None, None, [])

    history = [rating("push_up"), rating("dumbbell_row", effort=9)]
    stored = service(onboarded(history), ScriptedGenerator())
    assert (stored.profile(), stored.current_plan(), stored.history()) == (PROFILE, CURRENT, history)
