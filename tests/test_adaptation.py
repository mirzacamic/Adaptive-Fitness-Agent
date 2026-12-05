"""A1: the adaptation rules (Strategy pattern) and the policy that picks one rule per exercise.

The table in ARCHITECTURE.md §6 is the specification these tests check. Nothing is patched.
"""

import pytest

from fitness.domain.adaptation import AdaptationPolicy, Deload, Hold, Progress, Replace
from fitness.domain.models import Decision, Feedback, PlannedExercise, Session, Target, WorkoutPlan
from fitness.domain.ports import AdaptationStrategy

RULES = (Replace(), Deload(), Progress(), Hold())  # the order of ARCHITECTURE.md §6


def planned(exercise_id: str = "push_up", sets: int = 3, reps: int = 10) -> PlannedExercise:
    return PlannedExercise(exercise_id=exercise_id, sets=sets, reps=reps)


def rating(
    exercise_id: str = "push_up", sets_completed: int = 3, effort: int = 7, pain: bool = False
) -> Feedback:
    """By default: all 3 sets done at medium effort, which holds."""
    return Feedback(exercise_id=exercise_id, sets_completed=sets_completed, effort=effort, pain=pain)


def target(exercise_id: str, decision: Decision, sets: int = 3, reps: int = 10) -> Target:
    return Target(exercise_id=exercise_id, decision=decision, sets=sets, reps=reps)


def plan(*sessions: list[PlannedExercise]) -> WorkoutPlan:
    return WorkoutPlan(sessions=[Session(exercises=exercises) for exercises in sessions])


def decide(
    *ratings: Feedback, sets: int = 3, reps: int = 10, rules: tuple[AdaptationStrategy, ...] = RULES
) -> Target:
    """Run the policy on a plan with one exercise and return its only target."""
    [only] = AdaptationPolicy(rules).targets(plan([planned(sets=sets, reps=reps)]), list(ratings))
    return only


def test_each_exercise_gets_the_target_its_feedback_calls_for():
    workout = plan(
        [planned("push_up"), planned("bodyweight_squat")],
        [planned("dumbbell_row"), planned("crunch")],
    )
    feedback = [
        rating("push_up", pain=True),
        rating("bodyweight_squat", effort=5),
        rating("dumbbell_row", effort=9),
    ]

    assert AdaptationPolicy(RULES).targets(workout, feedback) == [
        target("push_up", Decision.REPLACE),
        target("bodyweight_squat", Decision.PROGRESS, reps=11),
        target("dumbbell_row", Decision.DELOAD, sets=2),
        target("crunch", Decision.HOLD),
    ]


@pytest.mark.parametrize(
    ("sets_completed", "effort", "pain", "decision"),
    [
        pytest.param(3, 1, True, Decision.REPLACE, id="pain beats an easy rating"),
        pytest.param(2, 10, True, Decision.REPLACE, id="pain beats a hard rating"),
        pytest.param(2, 5, False, Decision.DELOAD, id="a missed set deloads, even when easy"),
        pytest.param(0, 1, False, Decision.DELOAD, id="a skipped exercise deloads"),
        pytest.param(3, 9, False, Decision.DELOAD, id="effort 9 deloads"),
        pytest.param(3, 8, False, Decision.HOLD, id="effort 8 holds"),
        pytest.param(3, 7, False, Decision.HOLD, id="effort 7 holds"),
        pytest.param(3, 6, False, Decision.PROGRESS, id="effort 6 progresses"),
        pytest.param(4, 6, False, Decision.PROGRESS, id="an extra set counts as every set done"),
    ],
)
def test_the_first_matching_rule_decides(sets_completed, effort, pain, decision):
    assert decide(rating(sets_completed=sets_completed, effort=effort, pain=pain)).decision == decision


@pytest.mark.parametrize(
    ("rule", "decision", "sets", "reps"),
    [
        pytest.param(Replace(), Decision.REPLACE, 3, 10, id="replace keeps the dose for the substitute"),
        pytest.param(Deload(), Decision.DELOAD, 2, 10, id="deload removes one set"),
        pytest.param(Progress(), Decision.PROGRESS, 3, 11, id="progress adds one rep"),
        pytest.param(Hold(), Decision.HOLD, 3, 10, id="hold keeps the dose"),
    ],
)
def test_each_rule_sets_its_dose(rule, decision, sets, reps):
    assert rule.target(planned(sets=3, reps=10)) == target("push_up", decision, sets=sets, reps=reps)


def test_deload_never_goes_below_one_set():
    assert decide(rating(sets_completed=0), sets=1) == target("push_up", Decision.DELOAD, sets=1)


def test_progress_never_goes_above_thirty_reps():
    assert decide(rating(effort=5), reps=30) == target("push_up", Decision.PROGRESS, reps=30)


def test_progress_checks_the_sets_itself():
    """A rule does not rely on the rules before it: an easy rating with a missed set is no progress."""
    assert not Progress().matches(planned(sets=3), rating(sets_completed=2, effort=1))


@pytest.mark.parametrize(
    "ratings",
    [
        pytest.param([rating(effort=5), rating(effort=9)], id="easy, then hard"),
        pytest.param([rating(effort=9), rating(effort=5)], id="hard, then easy"),
        pytest.param([rating(effort=5), rating(sets_completed=2, effort=5)], id="one rating with a missed set"),
    ],
)
def test_an_exercise_rated_twice_counts_as_its_harder_rating(ratings):
    assert decide(*ratings).decision == Decision.DELOAD


def test_pain_in_one_of_several_ratings_replaces():
    assert decide(rating(effort=5), rating(effort=5, pain=True)).decision == Decision.REPLACE


def test_two_easy_ratings_still_progress():
    assert decide(rating(effort=5), rating(effort=6)).decision == Decision.PROGRESS


def test_an_exercise_without_feedback_holds():
    workout = plan([planned("push_up"), planned("crunch", sets=2, reps=15)])

    assert AdaptationPolicy(RULES).targets(workout, [rating("push_up", effort=5)]) == [
        target("push_up", Decision.PROGRESS, reps=11),
        target("crunch", Decision.HOLD, sets=2, reps=15),
    ]


def test_feedback_for_an_exercise_outside_the_plan_is_ignored():
    workout = plan([planned("push_up")])

    assert AdaptationPolicy(RULES).targets(workout, [rating("crunch", pain=True)]) == [
        target("push_up", Decision.HOLD),
    ]


def test_an_exercise_in_several_sessions_gets_one_target():
    workout = plan(
        [planned("bodyweight_squat"), planned("push_up")],
        [planned("crunch"), planned("push_up")],
    )

    targets = AdaptationPolicy(RULES).targets(workout, [rating("push_up", effort=9)])

    assert [each.exercise_id for each in targets] == ["bodyweight_squat", "push_up", "crunch"]
    assert targets[1] == target("push_up", Decision.DELOAD, sets=2)


def test_the_policy_tries_the_rules_in_the_given_order():
    assert decide(rating(pain=True), rules=(Hold(), Replace())).decision == Decision.HOLD


class ReplaceAtMaximumEffort(AdaptationStrategy):
    """A rule the project does not have. Adding it changes no existing class."""

    def matches(self, planned: PlannedExercise, feedback: Feedback) -> bool:
        return feedback.effort == 10

    def target(self, planned: PlannedExercise) -> Target:
        return Target(
            exercise_id=planned.exercise_id,
            decision=Decision.REPLACE,
            sets=planned.sets,
            reps=planned.reps,
        )


def test_a_new_rule_plugs_in_without_changing_the_policy():
    exhausted = rating(effort=10)

    assert decide(exhausted).decision == Decision.DELOAD
    assert decide(exhausted, rules=(ReplaceAtMaximumEffort(), *RULES)).decision == Decision.REPLACE


def test_the_policy_refuses_to_guess_when_no_rule_matches():
    with pytest.raises(ValueError, match="No strategy matches push_up"):
        decide(rating(), rules=(Replace(),))
