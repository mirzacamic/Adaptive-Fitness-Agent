"""Own metrics with the real LLM (ARCHITECTURE.md §12).

- First-try validity: 20 new plans for fixed profiles; the share whose first answer passes every check.
- First-try adherence: 10 scripted feedback cases on a valid plan; the share whose first answer passes
  TargetCheck on its own, so follows the rules' decisions.
- What the check chain adds: every case gets up to 3 attempts, as in the app, with the reason of a rejection
  passed back; the share accepted within 3 attempts against attempt 1, and how often each check rejected.

Every check runs on its own, so one answer can fail several. An answer that the WorkoutPlan model itself
rejects, for example an exercise with different sets on different days, counts as its own category.

Provider trouble says nothing about the model, so it is not counted. When Gemini is overloaded (503), the
call is repeated after 30 s, 1 min and 2 min. When it stays overloaded, or the quota is used up (429), the
script stops and keeps what it has: the results go to docs/ after every case, and the same command later skips
the finished ones.

Run from the repository root, after installing the project:

    python scripts/evaluate.py          # Gemini, settings from the environment or .streamlit/secrets.toml
    python scripts/evaluate.py --fake   # the fake generator, a baseline that needs no key
"""

import argparse
import json
import os
import re
import sys
import tempfile
import time
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Any, get_args

from fitness.adapters.fake_generator import FakePlanGenerator
from fitness.adapters.sqlite_repository import SqliteRepository
from fitness.bootstrap import build_check_chain, build_generator, build_policy, load_catalogue
from fitness.domain.catalogue import ExerciseCatalogue
from fitness.domain.checks import PlanCheck, TargetCheck
from fitness.domain.models import Feedback, PlanRequest, UserProfile, WorkoutPlan
from fitness.domain.ports import GenerationFailed, PlanGenerator

ATTEMPTS = 3  # as TrainingService in the app
NO_PLAN = "no plan delivered"
INVALID_PLAN = "WorkoutPlan validation"  # the model's own rules, before the checks run
INVALID_PLAN_SIGN = re.compile(r"validation errors? for WorkoutPlan")  # Pydantic: "1 error", "4 errors"
QUOTA_SIGNS = ("429", "RESOURCE_EXHAUSTED", "quota")
BUSY_SIGNS = ("503", "UNAVAILABLE", "high demand")
BUSY_WAITS = (30, 60, 120)  # seconds before repeating a call to an overloaded provider
GOALS = get_args(UserProfile.model_fields["goal"].annotation)
LEVELS = get_args(UserProfile.model_fields["experience"].annotation)


@dataclass(frozen=True)
class Case:
    name: str
    kind: str  # "new" or "feedback"
    request: PlanRequest
    feedback: list[Feedback] = field(default_factory=list)  # what the agent's get_recent_feedback shows


class ProviderUnavailable(Exception):
    """The quota is used up, or the provider stays overloaded. That says nothing about the model, so the case is
    not counted."""


# The cases


def new_plan_cases(catalogue: ExerciseCatalogue) -> list[Case]:
    """20 profiles: every goal, experience level and number of days, and five equipment choices."""
    options = sorted(catalogue.equipment_options())
    equipment = [set(), {options[1]}, {options[2], options[3]}, {options[0], options[1]}, set(options)]
    cases = []
    for number in range(20):
        profile = UserProfile(
            goal=GOALS[number % 3],
            experience=LEVELS[number // 3 % 3],
            equipment=equipment[number % 5],
            days_per_week=number % 6 + 1,
        )
        cases.append(Case(f"new-{number + 1:02}", "new", PlanRequest(profile=profile)))
    return cases


def feedback_cases(catalogue: ExerciseCatalogue) -> list[Case]:
    """10 scripted rounds of feedback, each on a valid plan from the fake generator."""
    options = sorted(catalogue.equipment_options())
    beginner = UserProfile(goal="muscle", experience="beginner", equipment={options[1]}, days_per_week=3)
    endurance = UserProfile(
        goal="endurance", experience="intermediate", equipment=set(options[2:]), days_per_week=2
    )
    strength = UserProfile(goal="strength", experience="advanced", equipment=set(options[:2]), days_per_week=4)
    bodyweight = UserProfile(goal="endurance", experience="beginner", equipment=set(), days_per_week=1)
    barbell = UserProfile(goal="strength", experience="intermediate", equipment={options[0]}, days_per_week=3)
    scripts: list[tuple[str, UserProfile, Callable[[list], list[Feedback]]]] = [
        ("pain on one exercise", beginner, lambda ex: [_rate(ex[0], pain=True)]),
        ("pain on two exercises", endurance, lambda ex: [_rate(ex[0], pain=True), _rate(ex[-1], pain=True)]),
        ("one set missed", strength, lambda ex: [_rate(ex[1], sets=ex[1].sets - 1)]),
        ("too hard", bodyweight, lambda ex: [_rate(ex[0], effort=9)]),
        ("everything too easy", beginner, lambda ex: [_rate(planned, effort=4) for planned in ex]),
        ("pain, too hard and too easy", strength,
         lambda ex: [_rate(ex[0], pain=True), _rate(ex[1], effort=9), _rate(ex[2], effort=4)]),
        ("everything fine", endurance, lambda ex: [_rate(planned) for planned in ex]),
        ("pain now and pain in an earlier round", beginner, lambda ex: [_rate(ex[0], pain=True)]),
        ("a set missed everywhere", bodyweight, lambda ex: [_rate(p, sets=p.sets - 1) for p in ex]),
        ("pain on the main lift", barbell, lambda ex: [_rate(ex[0], pain=True)]),
    ]
    fake = FakePlanGenerator(catalogue)
    policy = build_policy()
    cases = []
    for number, (description, profile, rate) in enumerate(scripts, start=1):
        plan = fake.generate(PlanRequest(profile=profile))
        feedback = rate(plan.distinct_exercises())
        excluded = {item.exercise_id for item in feedback if item.pain}
        if description == "pain now and pain in an earlier round":
            excluded.add(_earlier_pain(catalogue, profile, plan, feedback[0].exercise_id))
        request = PlanRequest(
            profile=profile, previous=plan, targets=policy.targets(plan, feedback), excluded=excluded
        )
        cases.append(Case(f"feedback-{number:02}: {description}", "feedback", request, feedback))
    return cases


def _rate(planned, sets: int | None = None, effort: int = 7, pain: bool = False) -> Feedback:
    completed = planned.sets if sets is None else max(sets, 0)
    return Feedback(exercise_id=planned.exercise_id, sets_completed=completed, effort=effort, pain=pain)


def _earlier_pain(catalogue: ExerciseCatalogue, profile: UserProfile, plan: WorkoutPlan, painful: str) -> str:
    """An exercise of the painful one's muscle group, outside the plan: reported painful in an earlier round."""
    group = catalogue.get(painful).muscle_group
    in_plan = {planned.exercise_id for planned in plan.distinct_exercises()}
    return next(
        exercise.id
        for exercise in catalogue.available(profile.equipment)
        if exercise.muscle_group == group and exercise.id not in in_plan
    )


# Running a case


def links(chain: PlanCheck) -> list[PlanCheck]:
    """The checks of the chain that bootstrap builds, in order: a new check counts without a change here."""
    found = []
    link: PlanCheck | None = chain
    while link is not None:
        found.append(link)
        link = link._next  # pylint: disable=protected-access
    return found


def generate(
    generator: PlanGenerator, request: PlanRequest, sleep: Callable[[float], None], busy: Counter
) -> WorkoutPlan:
    """One attempt. An overloaded provider gets the same call again later, uncounted; a used-up quota stops."""
    for delay in (*BUSY_WAITS, None):
        try:
            return generator.generate(request)
        except GenerationFailed as error:
            if _says(error, QUOTA_SIGNS):
                raise ProviderUnavailable(f"the quota is used up ({str(error)[:120]})") from error
            if not _says(error, BUSY_SIGNS):
                raise
            busy["503"] += 1
            if delay is None:
                raise ProviderUnavailable(f"the provider stays overloaded ({str(error)[:120]})") from error
            sleep(delay)
    raise AssertionError("unreachable")


def _no_plan_category(reason: str) -> str:
    return INVALID_PLAN if INVALID_PLAN_SIGN.search(reason) else NO_PLAN


def failures(attempt: dict[str, Any]) -> list[str]:
    """What an attempt failed. Without a plan, the category comes from the stored reason, so a report stays
    right when the categories change after a run."""
    return attempt["failed"] if "plan" in attempt else [_no_plan_category(attempt["reason"])]


def _says(error: Exception, signs: tuple[str, ...]) -> bool:
    return any(sign in str(error) for sign in signs)


def run_case(
    case: Case,
    generator: PlanGenerator,
    chain: PlanCheck,
    wait: Callable[[], None],
    sleep: Callable[[float], None] = time.sleep,
    busy: Counter | None = None,
) -> dict[str, Any]:
    """Up to 3 attempts. Each records which checks fail on their own; the chain's first finding is passed back,
    as the app does."""
    busy = Counter() if busy is None else busy
    request = case.request
    attempts: list[dict[str, Any]] = []
    for _ in range(ATTEMPTS):
        wait()
        try:
            plan = generate(generator, request, sleep, busy)
        except GenerationFailed as error:
            reason: str | None = f"No plan was delivered: {error}"
            attempts.append({"failed": [_no_plan_category(reason)], "reason": reason})
        else:
            failed = [type(link).__name__ for link in links(chain) if link.violation(plan, request)]
            reason = chain.run(plan, request)
            attempts.append({"failed": failed, "reason": reason, "plan": plan.model_dump()})
            if reason is None:
                break
        request = request.model_copy(update={"rejection": reason})
    return {"kind": case.kind, "attempts": attempts}


def evaluate(
    cases: list[Case],
    make_generator: Callable[[Case], PlanGenerator],
    chain: PlanCheck,
    results: dict[str, Any],
    save: Callable[[dict[str, Any]], None],
    pause: float,
    out: Callable[[str], None] = print,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Run every case not yet in `results`, saving after each. False if the provider stopped the run first."""
    calls = 0

    def wait() -> None:
        nonlocal calls
        if calls and pause:
            time.sleep(pause)
        calls += 1

    for case in cases:
        if case.name in results["cases"]:
            continue
        busy: Counter = Counter()
        try:
            result = run_case(case, make_generator(case), chain, wait, sleep, busy)
        except ProviderUnavailable as error:
            out(f"Stopped at {case.name}: {error}.")
            out("The finished cases are saved. Run the same command again later to carry on.")
            return False
        result["overloaded_calls_repeated"] = busy["503"]
        results["cases"][case.name] = result
        save(results)
        tries = len(result["attempts"])
        verdict = "accepted" if not result["attempts"][-1]["failed"] else "rejected"
        out(f"{case.name}: {verdict} after {tries} attempt{'s' if tries > 1 else ''}")
    return True


# The report


def summary(results: dict[str, Any], expected: dict[str, int]) -> list[str]:
    """The three metrics as a Markdown table, from the finished cases."""
    finished = list(results["cases"].values())
    new = [case for case in finished if case["kind"] == "new"]
    feedback = [case for case in finished if case["kind"] == "feedback"]
    valid_first = sum(not case["attempts"][0]["failed"] for case in new)
    adherent_first = sum(
        "plan" in case["attempts"][0] and TargetCheck.__name__ not in case["attempts"][0]["failed"]
        for case in feedback
    )
    all_first = sum(not case["attempts"][0]["failed"] for case in finished)
    accepted = sum(not case["attempts"][-1]["failed"] for case in finished)
    rejections = Counter(
        name for case in finished for attempt in case["attempts"] for name in failures(attempt)
    )
    per_check = ", ".join(f"{name} {count}" for name, count in rejections.most_common()) or "none"
    repeated = sum(case.get("overloaded_calls_repeated", 0) for case in finished)
    lines = [
        f"Generator: {results['generator']}, model: {results['model']}. "
        f"Finished: {len(new)} of {expected['new']} "
        f"new plans, {len(feedback)} of {expected['feedback']} feedback cases.",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| First-try validity: new plans passing every check on attempt 1 | {_share(valid_first, len(new))} |",
        f"| First-try adherence: feedback cases passing TargetCheck on attempt 1 | "
        f"{_share(adherent_first, len(feedback))} |",
        f"| What the check chain adds: accepted within {ATTEMPTS} attempts, against attempt 1 | "
        f"{_share(accepted, len(finished))}, against {_share(all_first, len(finished))} |",
        f"| Rejections per check, over all attempts | {per_check} |",
        f"| Calls repeated because the provider was overloaded (not counted) | {repeated} |",
    ]
    return lines


def _share(part: int, whole: int) -> str:
    return f"{part} of {whole} ({part / whole:.0%})" if whole else "no cases yet"


# The command


def _settings(fake: bool) -> dict[str, str]:
    """For Gemini: the environment, with .streamlit/secrets.toml filling the gaps, as `streamlit run` does."""
    if fake:
        return {"PLAN_GENERATOR": "fake"}
    values = dict(os.environ)
    secrets = Path(".streamlit/secrets.toml")
    if secrets.exists():
        for key, value in tomllib.loads(secrets.read_text(encoding="utf-8")).items():
            values.setdefault(key, str(value))
    if values.get("GOOGLE_API_KEY"):
        os.environ.setdefault("GOOGLE_API_KEY", values["GOOGLE_API_KEY"])  # the Gemini client reads it there
    return {**values, "PLAN_GENERATOR": "langchain"}


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fake", action="store_true", help="use the fake generator instead of Gemini")
    parser.add_argument("--pause", type=float, help="seconds between calls (default 10 for Gemini, 0 for fake)")
    parser.add_argument("--limit", type=int, help="run at most this many new-plan and feedback cases each")
    parser.add_argument("--fresh", action="store_true", help="discard earlier results and start again")
    options = parser.parse_args(arguments)

    settings = _settings(options.fake)
    if not options.fake and not settings.get("LLM_MODEL"):
        parser.error("LLM_MODEL is missing: set it in .streamlit/secrets.toml or in the environment")
    catalogue = load_catalogue()
    chain = build_check_chain(catalogue)
    cases = list(islice(new_plan_cases(catalogue), options.limit)) + list(
        islice(feedback_cases(catalogue), options.limit)
    )
    generator_name = "fake" if options.fake else "langchain"
    model = "fake" if options.fake else settings["LLM_MODEL"]
    path = Path("docs") / f"evaluation-{generator_name}.json"
    results: dict[str, Any] = {"generator": generator_name, "model": model, "cases": {}}
    if path.exists() and not options.fresh:
        earlier = json.loads(path.read_text(encoding="utf-8"))
        if earlier.get("model") != model:
            parser.error(f"{path} holds results for {earlier.get('model')}; add --fresh to start again")
        results = earlier

    def save(current: dict[str, Any]) -> None:
        path.write_text(json.dumps(current, indent=1) + "\n", encoding="utf-8")

    pause = options.pause if options.pause is not None else (0 if options.fake else 10)
    with tempfile.TemporaryDirectory() as folder:

        def make_generator(case: Case) -> PlanGenerator:
            # A database with only this case's feedback, which the agent's get_recent_feedback shows.
            repository = SqliteRepository(Path(folder) / f"case-{cases.index(case)}.db")
            repository.add_feedback(case.feedback)
            return build_generator(settings, catalogue, repository)

        complete = evaluate(cases, make_generator, chain, results, save, pause)
    expected = {kind: sum(case.kind == kind for case in cases) for kind in ("new", "feedback")}
    print("\n".join(["", *summary(results, expected)]))
    return 0 if complete else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
