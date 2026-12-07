# Adaptive Fitness Agent: architecture spec

Instructions for the coding agent. Follow this document. If something here cannot work, stop and say why instead of silently changing the design.

**Core idea: the LLM proposes, the code decides.** Deterministic rules decide how training changes. The LLM chooses exercises within those limits. Its output is checked before it is saved.

## 1. Scope

**In:** onboarding, plan generation, per-exercise feedback, adaptation, training history, offline mode.

**Out:** login, multiple users (one local profile), charts, deployment, nutrition advice. Do not add these.

**Changed since the proposal.** Say so in the README and the presentation:

- CI runs on GitHub Actions instead of GitLab, because the repository is on GitHub.
- The rules evaluate the feedback, not the agent. The agent composes the first plan and picks substitutes.
- Weights are not modelled. Adaptation changes volume and exercise selection, not intensity.

## 2. Stack

Python 3.12 to 3.14, LangChain 1.x with `langchain-google-genai` (Gemini), Pydantic 2, Streamlit, SQLite through `sqlite3` (no ORM), pytest, pytest-cov, import-linter, pylint (for `pyreverse`), cohesion, GitHub Actions. Pin exact versions: direct dependencies in `pyproject.toml`, everything they pull in through `constraints.txt`. Install with `pip install -c constraints.txt -e ".[dev]"`.

## 3. Layout and dependency rule

```
src/fitness/
  domain/        models.py, ports.py, adaptation.py, checks.py, catalogue.py, session_count_check.py
  application/   service.py
  adapters/      sqlite_repository.py, langchain_generator.py, fake_generator.py, catalogue.json
  ui/            app.py
  bootstrap.py   the only place that picks concrete classes; reads catalogue.json
tests/
scripts/         evaluate.py, coupling.py
.github/workflows/ci.yml
```

Every package has an `__init__.py`. `domain` and `application` never import LangChain, Streamlit, SQLite or adapters. `ui` gets a ready `TrainingService` and the `ExerciseCatalogue` (exercise names, equipment choices) from `bootstrap` and holds no business logic.

- Import absolutely across packages (`from fitness.domain.models import ...`), relatively inside a package. `pyreverse` loses `..` imports and `streamlit run` cannot resolve them.
- Adapters and strategies inherit explicitly from their port. The class diagram then shows the relation, and a forgotten method is an error.
- `ExerciseCatalogue` receives `Exercise` objects. The domain reads no files.

Enforce this in `pyproject.toml` and run `lint-imports` in CI:

```toml
[tool.importlinter]
root_package = "fitness"
include_external_packages = true

[[tool.importlinter.contracts]]
name = "Core stays free of frameworks and outer layers"
type = "forbidden"
source_modules = ["fitness.domain", "fitness.application"]
forbidden_modules = ["langchain", "langchain_core", "streamlit", "sqlite3", "fitness.adapters", "fitness.ui", "fitness.bootstrap"]

[[tool.importlinter.contracts]]
name = "Domain does not depend on application"
type = "forbidden"
source_modules = ["fitness.domain"]
forbidden_modules = ["fitness.application"]

[[tool.importlinter.contracts]]
name = "UI never imports adapters directly"
type = "forbidden"
source_modules = ["fitness.ui"]
forbidden_modules = ["fitness.adapters"]
allow_indirect_imports = true

[[tool.importlinter.contracts]]
name = "Only the LangChain adapter imports LangChain"
type = "forbidden"
source_modules = ["fitness"]
forbidden_modules = ["langchain", "langchain_core", "langchain_google_genai", "langgraph"]
allow_indirect_imports = true
ignore_imports = ["fitness.adapters.langchain_generator -> *"]
unmatched_ignore_imports_alerting = "none"
```

## 4. Domain models (`domain/models.py`)

```python
from datetime import date
from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator


class Exercise(BaseModel):
    id: str
    name: str
    muscle_group: str
    equipment: str  # "none", "dumbbell", "barbell", ...


class UserProfile(BaseModel):
    goal: Literal["strength", "muscle", "endurance"]
    experience: Literal["beginner", "intermediate", "advanced"]
    equipment: set[str]
    days_per_week: int = Field(ge=1, le=6)


class PlannedExercise(BaseModel):
    exercise_id: str
    sets: int = Field(ge=1, le=6)
    reps: int = Field(ge=1, le=30)


class Session(BaseModel):
    exercises: list[PlannedExercise] = Field(min_length=1)


class WorkoutPlan(BaseModel):
    sessions: list[Session] = Field(min_length=1)

    @model_validator(mode="after")
    def one_prescription_per_exercise(self) -> Self:
        prescriptions: dict[str, PlannedExercise] = {}
        for session in self.sessions:
            for planned in session.exercises:
                if prescriptions.setdefault(planned.exercise_id, planned) != planned:
                    raise ValueError(f"{planned.exercise_id} must have the same sets and reps everywhere")
        return self

    def distinct_exercises(self) -> list[PlannedExercise]:
        """Every exercise once, in the order it first appears."""
        first: dict[str, PlannedExercise] = {}
        for session in self.sessions:
            for planned in session.exercises:
                first.setdefault(planned.exercise_id, planned)
        return list(first.values())


class Feedback(BaseModel):
    exercise_id: str
    sets_completed: int = Field(ge=0)
    effort: int = Field(ge=1, le=10)
    pain: bool = False
    day: date = Field(default_factory=date.today)


class Decision(StrEnum):
    PROGRESS = "progress"
    HOLD = "hold"
    DELOAD = "deload"
    REPLACE = "replace"


class Target(BaseModel):
    exercise_id: str
    decision: Decision
    sets: int
    reps: int


class PlanRequest(BaseModel):
    profile: UserProfile
    previous: WorkoutPlan | None = None
    targets: list[Target] = Field(default_factory=list)
    excluded: set[str] = Field(default_factory=set)
    rejection: str | None = None  # why the last attempt failed
```

## 5. Interfaces (`domain/ports.py`)

```python
from abc import abstractmethod
from typing import Protocol

from .models import Feedback, PlannedExercise, PlanRequest, Target, UserProfile, WorkoutPlan


class GenerationFailed(Exception):
    """The generator could not deliver a plan. The message says why."""


class PlanGenerator(Protocol):
    @abstractmethod
    def generate(self, request: PlanRequest) -> WorkoutPlan:
        """Return a plan or raise GenerationFailed. No other exception may escape."""


class TrainingRepository(Protocol):
    @abstractmethod
    def save_profile(self, profile: UserProfile) -> None: ...

    @abstractmethod
    def load_profile(self) -> UserProfile | None: ...

    @abstractmethod
    def save_plan(self, plan: WorkoutPlan) -> None: ...

    @abstractmethod
    def latest_plan(self) -> WorkoutPlan | None: ...

    @abstractmethod
    def add_feedback(self, items: list[Feedback]) -> None: ...

    @abstractmethod
    def all_feedback(self) -> list[Feedback]: ...


class AdaptationStrategy(Protocol):
    @abstractmethod
    def matches(self, planned: PlannedExercise, feedback: Feedback) -> bool: ...

    @abstractmethod
    def target(self, planned: PlannedExercise) -> Target: ...
```

Without `@abstractmethod`, a class that inherits from a port and forgets a method still works and silently returns `None`.

## 6. Adaptation rules (`domain/adaptation.py`)

`AdaptationPolicy(strategies)` receives an ordered list of strategies. `targets(plan, feedback)` returns one target per exercise in the plan:

- With feedback: the first matching strategy wins. If an exercise is rated more than once, the worst values count (fewest sets, highest effort, any pain).
- Without feedback: `HOLD`, so `TargetCheck` protects the exercise.

`WorkoutPlan` guarantees the same sets and reps wherever an exercise occurs, so a target applies to every occurrence.

| Order | Strategy | Matches when | Target |
|---|---|---|---|
| 1 | Replace | pain reported | exercise removed, LLM picks a substitute |
| 2 | Deload | sets completed < planned, or effort ≥ 9 | sets − 1 (minimum 1) |
| 3 | Progress | all sets completed and effort ≤ 6 | reps + 1 (maximum 30) |
| 4 | Hold | always | unchanged |

These thresholds are project defaults, not training advice.

## 7. Output checks (`domain/checks.py`)

```python
from abc import ABC, abstractmethod

from .models import PlanRequest, WorkoutPlan


class PlanCheck(ABC):
    def __init__(self, next_check: "PlanCheck | None" = None) -> None:
        self._next = next_check

    def run(self, plan: WorkoutPlan, request: PlanRequest) -> str | None:
        """Return the first violation found, or None if the whole chain passes."""
        violation = self.violation(plan, request)
        if violation or self._next is None:
            return violation
        return self._next.run(plan, request)

    @abstractmethod
    def violation(self, plan: WorkoutPlan, request: PlanRequest) -> str | None: ...
```

Implement three links:

1. `KnownExerciseCheck(catalogue, next_check=None)`: every ID exists in the catalogue (catches invented exercises).
2. `EquipmentCheck(catalogue, next_check=None)`: the user owns the required equipment (`"none"` is always allowed).
3. `TargetCheck(next_check=None)`: no excluded or replaced exercise appears; every other target is present with exactly its sets and reps.

Asked for in the prompt but not checked: a replaced exercise gets a substitute, and nothing else is added. Requiring a substitute could make a request unsolvable when no suitable exercise is left.

A fourth link was added after the tag `v1`, for the scalability experiment (§12), in a file of its own: `SessionCountCheck(next_check=None)` in `domain/session_count_check.py` checks that the plan has one session per training day. It runs last.

## 8. Service (`application/service.py`)

`TrainingService(repository, generator, policy, check_chain, max_attempts=3)`; `max_attempts` below 1 raises `ValueError`.

- `onboard(profile)`: build a request, generate, then save the profile. A profile saved before a rejected plan would no longer fit the old plan.
- `submit_feedback(items)`: without a profile and plan, raise `RuntimeError` and save nothing; save feedback; compute targets from the latest plan; a target for an excluded exercise becomes `REPLACE`; generate.
- Both set `excluded` to every exercise ever reported painful, and return the new plan.
- Private generate loop: call the generator, run the checks. A violation and `GenerationFailed` both count as a failed attempt: copy the request with `rejection` set and retry. On success, save and return. After the last attempt raise `PlanRejected` and keep the old plan.
- Log the attempt number and violation for every attempt.
- Read methods for the UI: `profile()`, `current_plan()`, `history()`. The UI never touches the repository.
- Accepted limit: submitting again after `PlanRejected` stores the feedback twice. The rules only use the submitted items, so only the history shows it.

## 9. Adapters

**`SqliteRepository(path)`** opens one connection per call, because Streamlit runs reruns in different threads. Streamlit's `AppTest` does not reveal this error. Tests use a temporary file, not `:memory:`.

**`LangChainPlanGenerator(model_name, catalogue, repository)`** is the only file that imports LangChain. Use the 1.x API. Do not use `AgentExecutor`, `initialize_agent`, `LLMChain` or `create_react_agent`.

```python
from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy

try:
    agent = create_agent(
        model=model_name,  # "google_genai:<model>", from env var LLM_MODEL
        tools=[search_exercises, get_recent_feedback],
        system_prompt=SYSTEM_PROMPT,
        response_format=ToolStrategy(WorkoutPlan, handle_errors=False),
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": request.model_dump_json()}]},
        config={"recursion_limit": 30},
    )
except Exception as error:
    raise GenerationFailed(str(error)) from error
plan = result.get("structured_response")
if plan is None:
    raise GenerationFailed("The model answered without a plan.")
```

- Every library error becomes `GenerationFailed`. `create_agent` is inside the `try` because a missing API key is raised there.
- `handle_errors=False`: by default LangChain retries invalid plans inside the agent, where the service can neither count nor log them.
- `recursion_limit`: N tool calls in a row need 2N + 2 steps, so 30 allows 14.
- Tools: `search_exercises(muscle_group)` returns only catalogue exercises that fit the user's equipment and are not excluded. `get_recent_feedback()` returns recent history. Build them per request as closures.
- The system prompt says: one session per training day; without targets, full-body sessions up to 3 training days and alternating upper-body and lower-body sessions from 4, about 20, 25 or 30 sets per session for beginner, intermediate or advanced users, at most 10 exercises, the main compound exercises first; follow every target exactly; give each replaced exercise one substitute and add nothing else; 1 to 6 sets and 1 to 30 reps (the Gemini package drops these limits from the schema); the same sets and reps wherever an exercise occurs; fix the stated rejection.
- Provider: Gemini through `langchain-google-genai`. `LLM_MODEL` and `GOOGLE_API_KEY` are environment variables; nothing loads `.env`. Never commit the key. Under `streamlit run`, the values in `.streamlit/secrets.toml` (git-ignored; template `.streamlit/secrets.toml.example`) become environment variables.
- Decided in step 5: the model is built with `init_chat_model` and handed to `create_agent`, so the client makes the call and one retry (`max_retries=2`: this library counts the first call as an attempt) with a 60-second timeout, and thinks at level `low` (Gemini 3.5 Flash-Lite's default, minimal, can end tool use too early). By default a rate limit blocks for about 34 seconds per attempt, up to 6 attempts. Tests pass a stand-in agent through the optional constructor argument `make_agent`.

**`FakePlanGenerator(catalogue)`** implements the same interface deterministically from the catalogue, honours targets and exclusions, creates exactly `days_per_week` sessions, and passes all checks. Its first plan has the structure the prompt asks for: every session fills a template of muscle groups (full body, upper body or lower body), the most important first, with the user's own equipment before bodyweight exercises, until the next exercise would exceed the sets for the user's experience. The goal sets the dose (strength 5×5, muscle 3×10, endurance 2×15); bodyweight exercises cannot get heavier, so strength gives them 3×10. Later plans keep every exercise on its days and put a substitute wherever the replaced exercise was. It raises `GenerationFailed` if no suitable exercise is left. `PLAN_GENERATOR` selects the generator: `fake` (the default) or `langchain`, so tests and examiners need no API key. Do not substitute LangChain's `FakeMessagesListChatModel`: it raises `NotImplementedError` inside `create_agent`.

## 10. Design

```mermaid
classDiagram
    class TrainingService
    class AdaptationPolicy
    class PlanGenerator { <<interface>> }
    class TrainingRepository { <<interface>> }
    class AdaptationStrategy { <<interface>> }
    class PlanCheck { <<abstract>> }

    TrainingService --> PlanGenerator
    TrainingService --> TrainingRepository
    TrainingService --> AdaptationPolicy
    TrainingService --> PlanCheck
    AdaptationPolicy o-- AdaptationStrategy
    PlanCheck --> PlanCheck : next

    PlanGenerator <|.. LangChainPlanGenerator
    PlanGenerator <|.. FakePlanGenerator
    TrainingRepository <|.. SqliteRepository
    AdaptationStrategy <|.. Replace
    AdaptationStrategy <|.. Deload
    AdaptationStrategy <|.. Progress
    AdaptationStrategy <|.. Hold
    PlanCheck <|-- KnownExerciseCheck
    PlanCheck <|-- EquipmentCheck
    PlanCheck <|-- TargetCheck
    PlanCheck <|-- SessionCountCheck
    KnownExerciseCheck --> ExerciseCatalogue
    EquipmentCheck --> ExerciseCatalogue
    FakePlanGenerator --> ExerciseCatalogue
    LangChainPlanGenerator --> ExerciseCatalogue
    LangChainPlanGenerator --> TrainingRepository
```

```mermaid
sequenceDiagram
    actor User
    participant UI
    participant Service as TrainingService
    participant Repo as TrainingRepository
    participant Policy as AdaptationPolicy
    participant Gen as PlanGenerator
    participant Checks as PlanCheck chain

    User->>UI: submit feedback
    UI->>Service: submit_feedback(items)
    Service->>Repo: load_profile, latest_plan, add_feedback, all_feedback
    Service->>Policy: targets(plan, items)
    Policy-->>Service: targets
    loop up to 3 attempts, until checks pass
        Service->>Gen: generate(request)
        alt plan delivered
            Gen-->>Service: plan
            Service->>Checks: run(plan, request)
            Checks-->>Service: violation or none
        else no plan
            Gen-->>Service: GenerationFailed
        end
        opt violation or GenerationFailed
            Service->>Service: next request carries the reason (rejection)
        end
    end
    alt checks passed
        Service->>Repo: save_plan(plan)
        Service-->>UI: new plan
    else all attempts failed
        Service-->>UI: PlanRejected, old plan kept
    end
```

## 11. Patterns and why (the humans must be able to defend these)

| Pattern | Problem it solves | Likely question and answer |
|---|---|---|
| Strategy | Adaptation behaviour varies with feedback | *Why not if/else?* A new rule is a new class registered in `bootstrap`; existing rules stay untouched. Limit: a rule that needs a new `Decision` value also changes `models.py`. |
| Chain of Responsibility | LLM output is untrusted and needs several independent checks | *How is this different from your Strategy? Isn't "first match wins" also a chain?* It depends on who decides. Each check holds its successor and decides itself whether to stop (reject the plan) or pass it on. Strategies do not know each other; the policy picks one. |
| Adapter | The core must not depend on LangChain's types | *LangChain already abstracts providers?* It abstracts models. Our interface keeps the whole library out of the core, including its exceptions, and allows an offline implementation. |
| Repository | The core must not know SQL | *Is it Gang of Four?* No. It comes from enterprise application architecture. |

`PlanCheck.run` calling the abstract `violation` is also a small Template Method. Add no other patterns without a concrete problem.

## 12. Metrics

Report measured values only. Never estimate or invent a result.

| Metric | How to measure | Goal |
|---|---|---|
| Scalability | Tag `v1`. Add `SessionCountCheck` (sessions = days per week) in a new file, commit, then run `git diff --stat v1 -- src/` | only `bootstrap.py` changes among existing files |
| Coupling | `lint-imports`; `scripts/coupling.py`: incoming and outgoing dependencies and instability per package, from grimp (comes with import-linter) | no broken contracts; report |
| Cohesion | `cohesion -d src/fitness` | report and discuss; weak for stateless classes |
| Testability | `pytest --cov=fitness.domain --cov=fitness.application --cov-branch`, with no network or API key; count the tests of these packages that patch something | at least 85 %; 0 patched |
| Documentation | `pyreverse -f ALL -o mmd -p fitness src/fitness`, compare with section 10. Known differences: diamonds instead of plain arrows, solid instead of dashed inheritance, no arrow from `PlanCheck` to itself, models included | no unexplained differences |
| Own: first-try validity | `scripts/evaluate.py`: 20 new plans from the real LLM; share passing all checks on attempt 1 | report |
| Own: first-try adaptation adherence | same script: 10 scripted feedback cases; share where attempt 1 passes `TargetCheck` on its own | report |
| Own: what the check chain adds | same script: share accepted within 3 attempts, compared with attempt 1; rejections per check | report |

The step 1 code, with no policy or service logic yet, already measures 84 % here. Read coverage together with the count of patched tests.

## 13. Build order

1. Packages, models, ports, `PlanCheck` base, `AdaptationPolicy`, `TrainingService` and `bootstrap` signatures and `PlanRejected` (bodies raise `NotImplementedError`), `ExerciseCatalogue` with `get(id)`, `available(equipment)` and `equipment_options()`, a `catalogue.json` with 5 sample exercises, import-linter config, `constraints.txt`, `.gitignore`, a smoke test file (pytest fails a CI job if it finds no tests), CI with `lint-imports` and `pytest`. **Stop for human review.**
2. Strategies, policy, checks, catalogue (about 30 exercises), with unit tests.
3. Service, fake generator, SQLite repository, integration test of onboarding → feedback → new plan.
4. Streamlit UI.
5. LangChain generator. Unit-test it by replacing the agent with a stub; run the real model manually.
6. README, generated diagrams, evaluation script.

**Parallel work after step 1 is merged.** Person A: step 2 and `TrainingService`. Person B: fake generator, SQLite repository, `bootstrap.py`, UI, then the LangChain generator. Only B edits `bootstrap.py`. Integrate together.

Keep `AI_USAGE.md` current after every step: date, tool, model, use case, what it produced, what a human changed.

## 14. Definition of done

- [x] Fresh clone runs in fake mode by following the README (7.12.2026: Linux, Python 3.13, clean environment)
- [x] Real LLM mode works end to end (7.12.2026: `gemini-3.5-flash-lite`, 8 feedback rounds in the app and `scripts/evaluate.py`)
- [ ] Tests and `lint-imports` pass in CI (every pull request passed; the last push to `main` hit a GitHub Actions outage on 7.12.2026: tick after the next green run)
- [x] Class and sequence diagrams match the code (`docs/diagrams.md`; the sequence diagram checked again on 7.12.2026)
- [x] Patterns and their use cases are written down in the README
- [x] All metrics measured and reported (README, Metrics: the five of the course and three own)
- [x] Libraries and other foreign resources listed (README, Foreign resources)
- [ ] AI usage documented and an AI Usage Card added to the repository (`AI_USAGE.md` is current; the card is open)
- [ ] Both authors can explain every pattern without notes
