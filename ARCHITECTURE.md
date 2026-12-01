# Adaptive Fitness Agent: architecture spec

Instructions for the coding agent. Follow this document. If something here cannot work, stop and say why instead of silently changing the design.

**Core idea: the LLM proposes, the code decides.** Deterministic rules decide how training changes. The LLM chooses exercises within those limits. Its output is checked before it is saved.

## 1. Scope

**In:** onboarding, plan generation, per-exercise feedback, adaptation, training history, offline mode.

**Out:** login, multiple users (one local profile), charts, deployment, nutrition advice. Do not add these.

## 2. Stack

Python 3.12+, LangChain 1.x, Pydantic 2, Streamlit, SQLite through `sqlite3` (no ORM), pytest, pytest-cov, import-linter, pylint (for `pyreverse`), cohesion, GitLab CI. Pin exact versions.

## 3. Layout and dependency rule

```
src/fitness/
  domain/        models.py, ports.py, adaptation.py, checks.py, catalogue.py
  application/   service.py
  adapters/      sqlite_repository.py, langchain_generator.py, fake_generator.py, catalogue.json
  ui/            app.py
  bootstrap.py   the only place that picks concrete classes
tests/
scripts/         evaluate.py
```

Every package has an `__init__.py`. `domain` and `application` never import LangChain, Streamlit, SQLite or adapters. `ui` gets a ready `TrainingService` from `bootstrap` and holds no business logic.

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
```

## 4. Domain models (`domain/models.py`)

```python
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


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


class Feedback(BaseModel):
    exercise_id: str
    sets_completed: int = Field(ge=0)
    effort: int = Field(ge=1, le=10)
    pain: bool = False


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
from typing import Protocol

from .models import Feedback, PlannedExercise, PlanRequest, Target, UserProfile, WorkoutPlan


class PlanGenerator(Protocol):
    def generate(self, request: PlanRequest) -> WorkoutPlan: ...


class TrainingRepository(Protocol):
    def save_profile(self, profile: UserProfile) -> None: ...
    def load_profile(self) -> UserProfile | None: ...
    def save_plan(self, plan: WorkoutPlan) -> None: ...
    def latest_plan(self) -> WorkoutPlan | None: ...
    def add_feedback(self, items: list[Feedback]) -> None: ...
    def all_feedback(self) -> list[Feedback]: ...


class AdaptationStrategy(Protocol):
    def matches(self, planned: PlannedExercise, feedback: Feedback) -> bool: ...
    def target(self, planned: PlannedExercise) -> Target: ...
```

## 6. Adaptation rules (`domain/adaptation.py`)

`AdaptationPolicy` receives an ordered list of strategies. For each exercise with feedback, the first match wins. A target applies to every occurrence of that exercise.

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

1. `KnownExerciseCheck`: every ID exists in the catalogue (catches invented exercises).
2. `EquipmentCheck`: the user owns the required equipment (`"none"` is always allowed).
3. `TargetCheck`: no excluded or replaced exercise appears; every other target is present with exactly its sets and reps.

Do **not** add `SessionCountCheck` yet. It is used later to measure extensibility.

## 8. Service (`application/service.py`)

`TrainingService(repository, generator, policy, check_chain, max_attempts=3)`

- `onboard(profile)`: save the profile, build a request, generate.
- `submit_feedback(items)`: save feedback; compute targets from the latest plan; set `excluded` to every exercise ever reported painful; generate.
- Private generate loop: call the generator, run the checks. On failure, copy the request with `rejection` set and retry. On success, save and return. After the last attempt raise `PlanRejected` and keep the old plan.
- Log the attempt number and violation for every attempt.
- Read methods for the UI: `profile()`, `current_plan()`, `history()`. The UI never touches the repository.

## 9. Generators

**`LangChainPlanGenerator`** is the only file that imports LangChain. Use the 1.x API. Do not use `AgentExecutor`, `initialize_agent`, `LLMChain` or `create_react_agent`.

```python
from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy

agent = create_agent(
    model=model_name,  # "provider:model", from env var LLM_MODEL
    tools=[search_exercises, get_recent_feedback],
    system_prompt=SYSTEM_PROMPT,
    response_format=ToolStrategy(WorkoutPlan),
)
result = agent.invoke(
    {"messages": [{"role": "user", "content": request.model_dump_json()}]},
    config={"recursion_limit": 15},
)
plan = result["structured_response"]
```

- Tools: `search_exercises(muscle_group)` returns only catalogue exercises that fit the user's equipment and are not excluded. `get_recent_feedback()` returns recent history. Build them per request as closures; pass the repository to the generator's constructor.
- The system prompt says: one session per training day, follow every target exactly, keep untargeted exercises from the previous plan, fix the stated rejection.
- Install the provider package that matches `LLM_MODEL`. Read the API key from the environment; never commit it.

**`FakePlanGenerator`** implements the same interface deterministically from the catalogue, honours targets and exclusions, and passes all checks. It is selected with `PLAN_GENERATOR=fake`, so tests and examiners need no API key. Do not substitute LangChain's `FakeMessagesListChatModel`: it raises `NotImplementedError` inside `create_agent`.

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
    KnownExerciseCheck --> ExerciseCatalogue
    EquipmentCheck --> ExerciseCatalogue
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
    Service->>Repo: add_feedback, latest_plan, all_feedback
    Service->>Policy: targets(plan, items)
    Policy-->>Service: targets
    loop up to 3 attempts, until checks pass
        Service->>Gen: generate(request)
        Gen-->>Service: plan
        Service->>Checks: run(plan, request)
        Checks-->>Service: violation or none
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
| Strategy | Adaptation behaviour varies with feedback | *Why not if/else?* A new rule is a new class registered in `bootstrap`; existing rules stay untouched. |
| Chain of Responsibility | LLM output is untrusted and needs several independent checks | *How is this different from your Strategy?* Each check holds its successor and passes the request on. Strategies do not know each other; the policy picks one. |
| Adapter | The core must not depend on LangChain's types | *LangChain already abstracts providers?* It abstracts models. Our interface keeps the whole library out of the core and allows an offline implementation. |
| Repository | The core must not know SQL | *Is it Gang of Four?* No. It comes from enterprise application architecture. |

`PlanCheck.run` calling the abstract `violation` is also a small Template Method. Add no other patterns without a concrete problem.

## 12. Metrics

Report measured values only. Never estimate or invent a result.

| Metric | How to measure | Goal |
|---|---|---|
| Scalability | Tag `v1`. Add `SessionCountCheck` (sessions = days per week) in a new file, commit, then run `git diff --stat v1 -- src/` | only `bootstrap.py` changes among existing files |
| Coupling | `lint-imports` | no broken contracts |
| Cohesion | `cohesion -d src/fitness` | report and discuss; weak for stateless classes |
| Testability | `pytest --cov=fitness`, with no network or API key | at least 85 % on domain and application |
| Documentation | `pyreverse -o mmd -p fitness src/fitness`, compare with section 10 | no unexplained differences |
| Own: first-try validity | `scripts/evaluate.py`: 20 new plans from the real LLM; share passing all checks on attempt 1 | report |
| Own: first-try adaptation adherence | same script: 10 scripted feedback cases; share where attempt 1 passes `TargetCheck` on its own | report |

## 13. Build order

1. Packages, models, ports, `PlanCheck` base, `TrainingService` method signatures and `PlanRejected` (bodies raise `NotImplementedError`), `ExerciseCatalogue` with `get(id)` and `available(equipment)`, a `catalogue.json` with 5 sample exercises, import-linter config, one smoke test (pytest fails a CI job if it finds no tests), CI with `lint-imports` and `pytest`. **Stop for human review.**
2. Strategies, policy, checks, catalogue (about 30 exercises), with unit tests.
3. Service, fake generator, SQLite repository, integration test of onboarding → feedback → new plan.
4. Streamlit UI.
5. LangChain generator. Unit-test it by replacing the agent with a stub; run the real model manually.
6. README, generated diagrams, evaluation script.

**Parallel work after step 1 is merged.** Person A: step 2 and `TrainingService`. Person B: fake generator, SQLite repository, `bootstrap.py`, UI, then the LangChain generator. Only B edits `bootstrap.py`. Integrate together.

Keep `AI_USAGE.md` current after every step: date, tool, model, what it produced, what a human changed.

## 14. Definition of done

- [ ] Fresh clone runs in fake mode by following the README
- [ ] Real LLM mode works end to end
- [ ] Tests and `lint-imports` pass in CI
- [ ] Class and sequence diagrams match the code
- [ ] Patterns and their use cases are written down in the README
- [ ] All metrics measured and reported
- [ ] Libraries and other foreign resources listed
- [ ] AI usage documented and an AI Usage Card added to the repository
- [ ] Both authors can explain every pattern without notes
