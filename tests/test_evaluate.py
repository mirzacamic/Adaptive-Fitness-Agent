"""B: scripts/evaluate.py, the own metrics (ARCHITECTURE.md §12).

No network, no key, nothing patched: the generators are the fake one and a stand-in that answers as scripted.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fitness.adapters.fake_generator import FakePlanGenerator
from fitness.bootstrap import build_check_chain, load_catalogue
from fitness.domain.models import Decision, PlannedExercise, PlanRequest, Session, UserProfile, WorkoutPlan
from fitness.domain.ports import GenerationFailed, PlanGenerator

SCRIPT = Path(__file__).parent.parent / "scripts" / "evaluate.py"
_spec = importlib.util.spec_from_file_location("evaluate", SCRIPT)
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)

CATALOGUE = load_catalogue()
CHAIN = build_check_chain(CATALOGUE)
FAKE = FakePlanGenerator(CATALOGUE)
ONE_DAY = UserProfile(goal="muscle", experience="beginner", equipment=set(), days_per_week=1)
VALID = WorkoutPlan(sessions=[Session(exercises=[PlannedExercise(exercise_id="push_up", sets=3, reps=10)])])


class Scripted(PlanGenerator):
    """Stand-in for the LLM: gives the prepared answers in order, and records every request."""

    def __init__(self, *answers: WorkoutPlan | GenerationFailed) -> None:
        self.answers = list(answers)
        self.requests: list[PlanRequest] = []

    def generate(self, request: PlanRequest) -> WorkoutPlan:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, GenerationFailed):
            raise answer
        return answer


SLEPT: list[float] = []  # the waits for an overloaded provider, recorded instead of slept


def run(cases, generator_for, results=None):
    results = results or {"generator": "test", "model": "test", "cases": {}}
    saved, printed = [], []
    SLEPT.clear()
    complete = script.evaluate(
        cases, generator_for, CHAIN, results, saved.append, 0, printed.append, SLEPT.append
    )
    return complete, results, saved, printed


OVERLOADED = "GoogleAPIError: 503 UNAVAILABLE. This model is currently experiencing high demand."
BROKEN_RULE = (
    "StructuredOutputValidationError: Failed to parse structured output for tool 'WorkoutPlan': 1 validation "
    "error for WorkoutPlan Value error, glute_bridge must have the same sets and reps everywhere"
)


def table(results, new=0, feedback=0) -> str:
    return "\n".join(script.summary(results, {"new": new, "feedback": feedback}))


def test_the_cases_cover_every_goal_level_day_and_decision():
    new = [case.request.profile for case in script.new_plan_cases(CATALOGUE)]
    feedback = script.feedback_cases(CATALOGUE)

    assert len(new) == 20 and len(feedback) == 10
    assert {(p.goal, p.experience) for p in new} == {
        (goal, level) for goal in script.GOALS for level in script.LEVELS
    }
    assert {p.days_per_week for p in new} == set(range(1, 7))
    assert len({frozenset(p.equipment) for p in new}) == 5
    assert {t.decision for case in feedback for t in case.request.targets} == set(Decision)
    for case in feedback:  # every round starts from a valid plan
        assert CHAIN.run(case.request.previous, PlanRequest(profile=case.request.profile)) is None
    earlier = feedback[7]  # pain now, and on an exercise outside the plan in an earlier round
    in_plan = {planned.exercise_id for planned in earlier.request.previous.distinct_exercises()}
    assert len(earlier.request.excluded) == 2 and len(earlier.request.excluded - in_plan) == 1


def test_the_fake_generator_scores_full_marks():
    cases = script.new_plan_cases(CATALOGUE) + script.feedback_cases(CATALOGUE)

    complete, results, saved, _ = run(cases, lambda case: FAKE)

    assert complete and len(saved) == 30
    report = table(results, 20, 10)
    assert "| First-try validity: new plans passing every check on attempt 1 | 20 of 20 (100%) |" in report
    assert "| First-try adherence: feedback cases passing TargetCheck on attempt 1 | 10 of 10 (100%) |" in (
        report
    )
    assert "| Rejections per check, over all attempts | none |" in report


def test_every_failing_check_is_recorded_and_the_reason_goes_back():
    two_sessions_with_an_unknown_exercise = WorkoutPlan(
        sessions=[Session(exercises=[PlannedExercise(exercise_id="invented", sets=3, reps=10)])] * 2
    )
    generator = Scripted(two_sessions_with_an_unknown_exercise, GenerationFailed("broken answer"), VALID)
    case = script.Case("new-01", "new", PlanRequest(profile=ONE_DAY))

    _, results, _, printed = run([case], lambda c: generator)

    attempts = results["cases"]["new-01"]["attempts"]
    failed = [attempt["failed"] for attempt in attempts]
    assert failed == [["KnownExerciseCheck", "SessionCountCheck"], [script.NO_PLAN], []]
    assert generator.requests[1].rejection.startswith("Unknown exercises: invented")
    assert "broken answer" in generator.requests[2].rejection
    assert printed == ["new-01: accepted after 3 attempts"]
    report = table(results, 1)
    assert "attempt 1 | 0 of 1 (0%) |" in report
    assert "| 1 of 1 (100%), against 0 of 1 (0%) |" in report
    assert "KnownExerciseCheck 1, SessionCountCheck 1, no plan delivered 1" in report


def test_three_rejections_end_the_case():
    case = script.Case("new-01", "new", PlanRequest(profile=ONE_DAY))
    generator = Scripted(*[GenerationFailed("no")] * 4)

    _, results, _, printed = run([case], lambda c: generator)

    assert len(generator.requests) == 3
    assert printed == ["new-01: rejected after 3 attempts"]
    assert "| 0 of 1 (0%), against 0 of 1 (0%) |" in table(results, 1)


def test_adherence_counts_only_target_check():
    """An extra exercise the user cannot do fails EquipmentCheck, but the rules' decisions are followed."""
    case = script.feedback_cases(CATALOGUE)[0]  # a dumbbell-only user
    followed = FAKE.generate(case.request)
    barbell = next(e.id for e in CATALOGUE.available({"barbell"}) if e.equipment == "barbell")
    extra = PlannedExercise(exercise_id=barbell, sets=3, reps=10)
    sessions = [Session(exercises=[*followed.sessions[0].exercises, extra]), *followed.sessions[1:]]
    generator = Scripted(WorkoutPlan(sessions=sessions), followed)

    _, results, _, _ = run([case], lambda c: generator)

    assert results["cases"][case.name]["attempts"][0]["failed"] == ["EquipmentCheck"]
    assert "attempt 1 | 1 of 1 (100%) |" in table(results, feedback=1)


@pytest.mark.parametrize("failure", ["broken answer", BROKEN_RULE])
def test_no_plan_on_attempt_1_does_not_count_as_adherence(failure):
    case = script.feedback_cases(CATALOGUE)[0]
    generator = Scripted(GenerationFailed(failure), FAKE.generate(case.request))

    _, results, _, _ = run([case], lambda c: generator)

    assert "attempt 1 | 0 of 1 (0%) |" in table(results, feedback=1)


def test_a_plan_breaking_the_models_own_rules_has_its_own_category():
    generator = Scripted(GenerationFailed(BROKEN_RULE), VALID)
    case = script.Case("new-01", "new", PlanRequest(profile=ONE_DAY))

    _, results, _, _ = run([case], lambda c: generator)

    assert [a["failed"] for a in results["cases"]["new-01"]["attempts"]] == [[script.INVALID_PLAN], []]
    assert "| WorkoutPlan validation 1 |" in table(results, 1)


def test_several_broken_rules_count_as_one_invalid_plan_also_in_older_results():
    several = BROKEN_RULE.replace("1 validation error", "4 validation errors")
    generator = Scripted(GenerationFailed(several), VALID)
    case = script.Case("new-01", "new", PlanRequest(profile=ONE_DAY))

    _, results, _, _ = run([case], lambda c: generator)

    assert results["cases"]["new-01"]["attempts"][0]["failed"] == [script.INVALID_PLAN]
    results["cases"]["new-01"]["attempts"][0]["failed"] = [script.NO_PLAN]  # as an older run labelled it
    assert "| WorkoutPlan validation 1 |" in table(results, 1)


def test_an_overloaded_provider_is_asked_again_and_not_counted():
    generator = Scripted(GenerationFailed(OVERLOADED), GenerationFailed(OVERLOADED), VALID)
    case = script.Case("new-01", "new", PlanRequest(profile=ONE_DAY))

    complete, results, _, printed = run([case], lambda c: generator)

    assert complete
    assert SLEPT == [30, 60]
    assert printed == ["new-01: accepted after 1 attempt"]
    assert results["cases"]["new-01"]["overloaded_calls_repeated"] == 2
    report = table(results, 1)
    assert "attempt 1 | 1 of 1 (100%) |" in report
    assert "| Calls repeated because the provider was overloaded (not counted) | 2 |" in report


def test_a_provider_that_stays_overloaded_stops_the_run_without_counting():
    generator = Scripted(*[GenerationFailed(OVERLOADED)] * 4)
    case = script.Case("new-01", "new", PlanRequest(profile=ONE_DAY))

    complete, results, saved, printed = run([case], lambda c: generator)

    assert not complete and saved == [] and results["cases"] == {}
    assert SLEPT == [30, 60, 120]
    assert printed[0].startswith("Stopped at new-01: the provider stays overloaded")


def test_a_used_up_quota_stops_without_counting_and_the_next_run_carries_on():
    cases = script.new_plan_cases(CATALOGUE)[:3]
    first_run = Scripted(FAKE.generate(cases[0].request), GenerationFailed("429 RESOURCE_EXHAUSTED"))

    complete, results, saved, printed = run(cases, lambda case: first_run)

    assert not complete
    assert list(results["cases"]) == ["new-01"] and len(saved) == 1
    assert printed[-2].startswith("Stopped at new-02: the quota is used up")

    complete, results, _, _ = run(cases, lambda case: FAKE, results)

    assert complete
    assert list(results["cases"]) == ["new-01", "new-02", "new-03"]


def test_the_command_keeps_results_and_refuses_those_of_another_model(tmp_path):
    (tmp_path / "docs").mkdir()
    command = [sys.executable, str(SCRIPT), "--fake", "--limit", "1"]
    run_it = lambda: subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, env=os.environ)

    first = run_it()

    assert first.returncode == 0, first.stderr
    assert "Finished: 1 of 1 new plans, 1 of 1 feedback cases." in first.stdout
    saved = tmp_path / "docs" / "evaluation-fake.json"
    assert len(json.loads(saved.read_text(encoding="utf-8"))["cases"]) == 2
    second = run_it()
    assert "accepted after" not in second.stdout  # no case ran again
    saved.write_text(json.dumps({"generator": "fake", "model": "other", "cases": {}}), encoding="utf-8")
    third = run_it()
    assert third.returncode == 2
    assert "--fresh" in third.stderr


def test_gemini_needs_a_model(tmp_path):
    environment = {key: value for key, value in os.environ.items()
                   if key not in ("LLM_MODEL", "GOOGLE_API_KEY")}

    result = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=tmp_path, capture_output=True, text=True, env=environment
    )

    assert result.returncode == 2
    assert "LLM_MODEL is missing" in result.stderr


@pytest.mark.parametrize("message", ["429 Too Many Requests", "RESOURCE_EXHAUSTED", "You exceeded your quota"])
def test_quota_errors_are_recognised(message):
    case = script.Case("new-01", "new", PlanRequest(profile=ONE_DAY))

    with pytest.raises(script.ProviderUnavailable, match="quota"):
        script.run_case(case, Scripted(GenerationFailed(message)), CHAIN, lambda: None)
