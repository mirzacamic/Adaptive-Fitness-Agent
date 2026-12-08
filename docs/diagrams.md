# UML diagrams

First the designed class and sequence diagrams of [ARCHITECTURE.md §10](../ARCHITECTURE.md#10-design) ("§10"
below), then the class and package diagrams generated from the code, compared with them.

## Classes, designed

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

`-->` holds a reference to, `o--` holds a list of, `<|..` implements the interface, `<|--` inherits from the
abstract class. The data types in `domain/models.py` and the exceptions are left out.

## One round of feedback, designed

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

Onboarding runs the same loop, without feedback and targets.

## Comparison with the code

The documentation metric (ARCHITECTURE.md §12; all metrics in [metrics.md](metrics.md)): generate the class
diagrams from the code and compare them with the designed ones. Goal: no unexplained difference.

Generated on 7.12.2026 from `src/` as of commit `cb6508a`, with pylint 4.1.5:

```
pyreverse -f ALL -o mmd -p fitness src/fitness
```

The two diagrams at the end of this file are its output, unedited. pyreverse draws classes and packages only; the
sequence diagram in §10 is checked against `TrainingService` by hand.

## Result

**Met.** Every class and every relation of §10 is in the code, and the code has no relation between the
designed classes that §10 lacks. A script compared the relations of both diagrams one by one: the 22 of §10 and
the 23 generated. The differences are of four kinds, each explained below.

## Differences from §10, explained

| § 10 | Generated | Why |
|---|---|---|
| plain arrows: `TrainingService --> PlanGenerator` and the other three dependencies of `TrainingService`, the four classes `--> ExerciseCatalogue`, `LangChainPlanGenerator --> TrainingRepository` | diamonds: `PlanGenerator --o TrainingService : _generator` and so on | Notation. pyreverse draws an attribute that holds another object as an aggregation, named after the attribute. It is the same relation: the class keeps the object it was given in its constructor. |
| dashed arrows for implementing an interface: `PlanGenerator <\|.. FakePlanGenerator`, the same for `LangChainPlanGenerator`, `SqliteRepository` and the four strategies | solid arrows: `FakePlanGenerator --\|> PlanGenerator` | Notation. Python has no interface keyword: `PlanGenerator`, `TrainingRepository` and `AdaptationStrategy` are abstract base classes, so implementing them is inheritance in the code. §10 marks them `<<interface>>` and draws dashed arrows to show their role; the generated diagram marks their abstract methods with `*` instead. |
| `PlanCheck --> PlanCheck : next`, the link of the chain | missing | pyreverse does not resolve it. The link is the attribute `_next`, set in `PlanCheck.__init__(self, next_check: "PlanCheck \| None" = None)` in `domain/checks.py`. The type names the class it is written in, so it has to be in quotes, and pyreverse does not follow such a forward reference. The chain works: every check hands the plan on through `_next`. |
| only the classes that carry the design | also the data types of `domain/models.py` (`Decision`, `Exercise`, `Feedback`, `PlannedExercise`, `PlanRequest`, `Session`, `Target`, `UserProfile`, `WorkoutPlan`), their relations `PlanRequest --> UserProfile` and `Target --> Decision`, and the exceptions `GenerationFailed` (`domain/ports.py`) and `PlanRejected` (`application/service.py`) | Detail. pyreverse draws every class; §10 leaves out data types and exceptions to show the patterns. It also leaves out attributes and methods, which the generated diagram lists. |

## Packages

The generated package diagram matches the layering in the README's architecture table and the four import rules
that CI checks with `lint-imports`:

- `domain` (`adaptation`, `catalogue`, `checks`, `models`, `ports`, `session_count_check`) points only to modules
  of `domain`.
- `application` (`service`) points only to `domain`.
- `adapters` (`fake_generator`, `langchain_generator`, `sqlite_repository`) point only to `domain`.
- `ui` (`app`) points to `bootstrap`, `service` and `domain`, never to `adapters`.
- `bootstrap` points to everything: it is the only place that connects the concrete classes.

pyreverse's Mermaid output draws packages and modules as empty class boxes, and draws an arrow from module to
module.

## Class diagram, generated

```mermaid
classDiagram
  class AdaptationPolicy {
    _strategies : Sequence[AdaptationStrategy]
    \_\_init\_\_(strategies: Sequence[AdaptationStrategy]) None
    _target(planned: PlannedExercise, ratings: list[Feedback]) Target
    targets(plan: WorkoutPlan, feedback: list[Feedback]) list[Target]
  }
  class AdaptationStrategy {
    matches(planned: PlannedExercise, feedback: Feedback)* bool
    target(planned: PlannedExercise)* Target
  }
  class Decision {
    name
  }
  class Deload {
    matches(planned: PlannedExercise, feedback: Feedback) bool
    target(planned: PlannedExercise) Target
  }
  class EquipmentCheck {
    _catalogue
    \_\_init\_\_(catalogue: ExerciseCatalogue, next_check: PlanCheck | None) None
    violation(plan: WorkoutPlan, request: PlanRequest) str | None
  }
  class Exercise {
    equipment : str
    id : str
    muscle_group : str
    name : str
  }
  class ExerciseCatalogue {
    _exercises
    \_\_init\_\_(exercises: Iterable[Exercise]) None
    available(equipment: set[str]) list[Exercise]
    equipment_options() list[str]
    get(exercise_id: str) Exercise | None
  }
  class FakePlanGenerator {
    _catalogue
    \_\_init\_\_(catalogue: ExerciseCatalogue) None
    _next_plan(request: PlanRequest, allowed: list[Exercise]) list[Day]
    _substitute(exercise_id: str, allowed: list[Exercise], unavailable: set[str]) Exercise | None
    generate(request: PlanRequest) WorkoutPlan
  }
  class Feedback {
    day : date
    effort : int
    exercise_id : str
    pain : bool
    sets_completed : int
  }
  class GenerationFailed {
  }
  class Hold {
    matches(planned: PlannedExercise, feedback: Feedback) bool
    target(planned: PlannedExercise) Target
  }
  class KnownExerciseCheck {
    _catalogue
    \_\_init\_\_(catalogue: ExerciseCatalogue, next_check: PlanCheck | None) None
    violation(plan: WorkoutPlan, request: PlanRequest) str | None
  }
  class LangChainPlanGenerator {
    _catalogue
    _make_agent
    _model_name : str
    _repository
    \_\_init\_\_(model_name: str, catalogue: ExerciseCatalogue, repository: TrainingRepository, make_agent: AgentFactory | None) None
    _all_exercises() list[Exercise]
    _real_agent(tools: list[Callable[..., Any]], system_prompt: str) Any
    _system_prompt() str
    _tools(request: PlanRequest) list[Callable[..., Any]]
    generate(request: PlanRequest) WorkoutPlan
  }
  class PlanCheck {
    _next : str
    \_\_init\_\_(next_check: 'PlanCheck | None') None
    run(plan: WorkoutPlan, request: PlanRequest) str | None
    violation(plan: WorkoutPlan, request: PlanRequest)* str | None
  }
  class PlanGenerator {
    generate(request: PlanRequest)* WorkoutPlan
  }
  class PlanRejected {
  }
  class PlanRequest {
    excluded : set[str]
    previous : WorkoutPlan | None
    profile
    rejection : str | None
    targets : list[Target]
  }
  class PlannedExercise {
    exercise_id : str
    reps : int
    sets : int
  }
  class Progress {
    matches(planned: PlannedExercise, feedback: Feedback) bool
    target(planned: PlannedExercise) Target
  }
  class Replace {
    matches(planned: PlannedExercise, feedback: Feedback) bool
    target(planned: PlannedExercise) Target
  }
  class Session {
    exercises : list[PlannedExercise]
  }
  class SessionCountCheck {
    violation(plan: WorkoutPlan, request: PlanRequest) str | None
  }
  class SqliteRepository {
    _path : str | PathLike[str]
    \_\_init\_\_(path: str | PathLike[str]) None
    _connection() Iterator[sqlite3.Connection]
    add_feedback(items: list[Feedback]) None
    all_feedback() list[Feedback]
    latest_plan() WorkoutPlan | None
    load_profile() UserProfile | None
    save_plan(plan: WorkoutPlan) None
    save_profile(profile: UserProfile) None
  }
  class Target {
    decision
    exercise_id : str
    reps : int
    sets : int
  }
  class TargetCheck {
    violation(plan: WorkoutPlan, request: PlanRequest) str | None
  }
  class TrainingRepository {
    add_feedback(items: list[Feedback])* None
    all_feedback()* list[Feedback]
    latest_plan()* WorkoutPlan | None
    load_profile()* UserProfile | None
    save_plan(plan: WorkoutPlan)* None
    save_profile(profile: UserProfile)* None
  }
  class TrainingService {
    _check_chain
    _generator
    _max_attempts : int
    _policy
    _repository
    \_\_init\_\_(repository: TrainingRepository, generator: PlanGenerator, policy: AdaptationPolicy, check_chain: PlanCheck, max_attempts: int) None
    _generate(request: PlanRequest) WorkoutPlan
    _painful() set[str]
    current_plan() WorkoutPlan | None
    history() list[Feedback]
    onboard(profile: UserProfile) WorkoutPlan
    profile() UserProfile | None
    submit_feedback(items: list[Feedback]) WorkoutPlan
  }
  class UserProfile {
    days_per_week : int
    equipment : set[str]
    experience : Literal['beginner', 'intermediate', 'advanced']
    goal : Literal['strength', 'muscle', 'endurance']
  }
  class WorkoutPlan {
    sessions : list[Session]
    distinct_exercises() list[PlannedExercise]
    one_prescription_per_exercise() Self
  }
  FakePlanGenerator --|> PlanGenerator
  LangChainPlanGenerator --|> PlanGenerator
  SqliteRepository --|> TrainingRepository
  Deload --|> AdaptationStrategy
  Hold --|> AdaptationStrategy
  Progress --|> AdaptationStrategy
  Replace --|> AdaptationStrategy
  EquipmentCheck --|> PlanCheck
  KnownExerciseCheck --|> PlanCheck
  TargetCheck --|> PlanCheck
  SessionCountCheck --|> PlanCheck
  Target --> Decision : decision
  PlanRequest --> UserProfile : profile
  AdaptationPolicy --o TrainingService : _policy
  ExerciseCatalogue --o FakePlanGenerator : _catalogue
  ExerciseCatalogue --o LangChainPlanGenerator : _catalogue
  ExerciseCatalogue --o EquipmentCheck : _catalogue
  ExerciseCatalogue --o KnownExerciseCheck : _catalogue
  PlanCheck --o TrainingService : _check_chain
  AdaptationStrategy --o AdaptationPolicy : _strategies
  PlanGenerator --o TrainingService : _generator
  TrainingRepository --o LangChainPlanGenerator : _repository
  TrainingRepository --o TrainingService : _repository
```

## Package diagram, generated

```mermaid
classDiagram
  class fitness {
  }
  class adapters {
  }
  class fake_generator {
  }
  class langchain_generator {
  }
  class sqlite_repository {
  }
  class application {
  }
  class service {
  }
  class bootstrap {
  }
  class domain {
  }
  class adaptation {
  }
  class catalogue {
  }
  class checks {
  }
  class models {
  }
  class ports {
  }
  class session_count_check {
  }
  class ui {
  }
  class app {
  }
  fake_generator --> catalogue
  fake_generator --> models
  fake_generator --> ports
  langchain_generator --> catalogue
  langchain_generator --> models
  langchain_generator --> ports
  sqlite_repository --> models
  sqlite_repository --> ports
  service --> adaptation
  service --> checks
  service --> models
  service --> ports
  bootstrap --> fake_generator
  bootstrap --> langchain_generator
  bootstrap --> sqlite_repository
  bootstrap --> service
  bootstrap --> adaptation
  bootstrap --> catalogue
  bootstrap --> checks
  bootstrap --> models
  bootstrap --> ports
  bootstrap --> session_count_check
  adaptation --> models
  adaptation --> ports
  catalogue --> models
  checks --> catalogue
  checks --> models
  ports --> models
  session_count_check --> checks
  session_count_check --> models
  app --> service
  app --> bootstrap
  app --> catalogue
  app --> models
```
