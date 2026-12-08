# Metrics

The course asks for scalability, documentation, testability, coupling, cohesion and at least two own metrics. Every number here is copied from the output of the command shown, run from the repository root; none is estimated. How each metric is measured was planned in [ARCHITECTURE.md §12](../ARCHITECTURE.md#12-metrics). Scalability, coupling, cohesion and testability were measured on 7.12.2026 on commit `32882d8`; the documentation metric and the own metrics on the dates in their sections.

| Metric | How | Goal | Result |
|---|---|---|---|
| Scalability | add `SessionCountCheck` after the tag `v1`, then `git diff --stat v1 -- src/` | only `bootstrap.py` changes among the existing files | **met**: `bootstrap.py` (2 lines in, 1 out) and the new file |
| Coupling | `lint-imports`; `python scripts/coupling.py` | no broken import rule | **met**: 4 rules kept, 0 broken; every dependency points to a more stable package |
| Cohesion | `cohesion -d src/fitness` | report and discuss | from 0 % (classes without state) to 100 %; `TrainingService` 40 % |
| Testability | `pytest --cov=fitness.domain --cov=fitness.application --cov-branch` | at least 85 %, 0 patched tests | **met**: 100 % of 245 statements and 48 branches, 194 tests, 0 patched |
| Documentation | the class diagrams generated with `pyreverse`, compared with the designed one | no unexplained difference | **met**: every designed class and relation is in the code; the differences are notation, the chain's link to itself that pyreverse cannot resolve, and the data types and exceptions the design leaves out, each explained in [diagrams.md](diagrams.md) |
| Own metrics | `scripts/evaluate.py` with the real LLM: first-try validity, first-try adherence to the rules' decisions, what the check chain adds | report | **measured** with `gemini-3.5-flash-lite` on 7.12.2026: 17 of 20 (85 %) valid on the first try; 10 of 10 (100 %) adherent on the first try; 30 of 30 accepted within 3 attempts, against 27 of 30 (90 %) on attempt 1. See [Own metrics](#own-metrics) |

## Scalability

The question: how much existing code changes when the app gets a new rule for plans? `main` was tagged `v1`, then `SessionCountCheck`, which refuses a plan without one session per training day, was added as a fourth check in a new file:

```
$ git diff --stat v1 -- src/
 src/fitness/bootstrap.py                  |  3 ++-
 src/fitness/domain/session_count_check.py | 18 ++++++++++++++++++
 2 files changed, 20 insertions(+), 1 deletion(-)
```

Among the files that existed at `v1`, only `bootstrap.py` changed: one import, and the chain gets one more link. The other checks, `TrainingService`, the generators and the screens stayed untouched, so the check chain is open for extension and closed for modification. A new adaptation rule should behave the same, as a new class and one line in `bootstrap.py`; that was not measured. Its known limit: a rule that needs a new kind of decision also changes `Decision` in `models.py`.

## Coupling

`lint-imports` checks the four import rules in `pyproject.toml` on every change: **4 kept, 0 broken** (31 files, 60 dependencies analysed). `scripts/coupling.py` counts, for each package, the modules of other packages that import it (incoming, Ca) and that it imports (outgoing, Ce). Instability is Ce / (Ca + Ce): 0 means everyone depends on the package and it depends on no one, 1 the reverse.

| Part | Modules | Incoming (Ca) | Outgoing (Ce) | Instability | Depends on | Third-party |
|---|---|---|---|---|---|---|
| domain | 7 | 6 | 0 | 0.00 | – | pydantic |
| application | 2 | 2 | 4 | 0.67 | domain | – |
| adapters | 4 | 1 | 3 | 0.75 | domain | langchain, pydantic |
| bootstrap | 1 | 1 | 10 | 0.91 | adapters, application, domain | – |
| ui | 2 | 0 | 4 | 1.00 | application, bootstrap, domain | streamlit |

- **Every dependency points to a more stable part** (lower instability): `ui` → `bootstrap` → `adapters` → `domain`, and `application` → `domain`. Nothing depends on `ui`, and `domain` depends on nothing of ours. This is the Stable Dependencies Principle, and the import rules keep it.
- **The frameworks stay at the edge.** LangChain is imported only by the adapters (one file, by an import rule), Streamlit only by `ui`, SQLite only by the adapters.
- **`bootstrap` has the most outgoing dependencies (10)** on purpose: it is the one place that knows the concrete classes. That is why the scalability experiment had to change it, and nothing else.

## Cohesion

`cohesion` (version 1.2.0) gives each method the share of its class's instance variables that it uses directly, and each class the average over its methods.

| Class | Cohesion |
|---|---|
| `ExerciseCatalogue`, `WorkoutPlan`, `KnownExerciseCheck`, `EquipmentCheck` | 100 % |
| `FakePlanGenerator` | 75 % |
| `AdaptationPolicy`, `PlanCheck` | 66.67 % |
| `TrainingService` | 40 % |
| `LangChainPlanGenerator` | 37.5 % |
| `SqliteRepository` | 25 % |
| `Replace`, `Deload`, `Progress`, `Hold`, `TargetCheck`, `SessionCountCheck`, the ports, the other models and the two exceptions | 0 % |

Three things explain every value below 100 %:

- **No state, not low cohesion.** The rules hold no instance variables, and `TargetCheck` and `SessionCountCheck` none of their own (the link to the next check lives in the base class): everything they need comes in as arguments. The ports are interfaces, the models other than `WorkoutPlan` have no methods, and the exceptions carry only their message. With nothing to share, the tool reports 0 %. Stateless classes are what makes the rules and checks easy to test.
- **State reached through a helper method.** The tool counts only direct use of a variable, not use through another method. Every public method of `SqliteRepository` opens the database through `_connection()`, which reads the one variable, the file path, so they score 0 % although all of them work on the same file. The same happens to `AdaptationPolicy.targets` (through `_target`), `FakePlanGenerator._next_plan` (through `_substitute`) and `LangChainPlanGenerator`, whose `generate` works through helper methods and the stored agent factory. `PlanCheck.violation` is abstract, so it uses nothing.
- **A real finding: `TrainingService` (40 %).** Its plan loop uses four of its five instance variables, but its three read methods for the screens (`profile`, `current_plan`, `history`) only pass through to the repository. Moving them into a second class would raise the number, but the screens would then need two objects instead of one. We keep one entry point for the UI. The service makes no decisions of its own, so this does not turn it into a God Object.

## Testability

`pytest --cov=fitness.domain --cov=fitness.application --cov-branch` measures the logic:

| Module | Statements | Branches | Coverage |
|---|---|---|---|
| `application/service.py` | 55 | 8 | 100 % |
| `domain/adaptation.py` | 46 | 8 | 100 % |
| `domain/catalogue.py` | 13 | 0 | 100 % |
| `domain/checks.py` | 56 | 20 | 100 % |
| `domain/models.py` | 58 | 10 | 100 % |
| `domain/ports.py` | 9 | 0 | 100 % |
| `domain/session_count_check.py` | 8 | 2 | 100 % |
| **Total** | **245** | **48** | **100 %** |

- **0 patched tests.** No test uses `monkeypatch`, `unittest.mock` or a mocking library (a search of `tests/` finds no match). Stand-ins are small classes written by hand. Those for the core inherit from the port they replace: an in-memory repository and a scripted generator for `TrainingService`, and a generator that always fails for the screens. This works because the core depends only on its ports. The LangChain adapter gets a stand-in agent through its constructor, and a stand-in Gemini server on `127.0.0.1` for the real client.
- **194 tests in all** (211 since the tests of `scripts/evaluate.py` came in; the core is still covered to 100 %, measured on 8.12.2026), and all of them pass without an API key and with no network but the computer's own (`unshare -rn`, loopback only). With `--cov=fitness`, the whole app is covered to 99 %.
- **The tests catch bugs.** For the logic, typical bugs were planted in throwaway copies: every one made a test fail (for example 15 in the fake generator and 5 in `SessionCountCheck`).

## Documentation

`pyreverse -f ALL -o mmd -p fitness src/fitness` draws the class and package diagrams from the code. [diagrams.md](diagrams.md) shows them next to the designed diagrams and compares the class diagrams relation by relation: every designed class and relation is in the code, and each of the four kinds of difference is explained there. The sequence diagram was checked against `TrainingService` by hand.

## Own metrics

`scripts/evaluate.py` measures three metrics of our own with the real LLM:

- **First-try validity:** 20 new plans, for profiles that cover every goal, experience level and number of days and five equipment choices; the share that passes every check on attempt 1.
- **First-try adherence:** 10 scripted feedback rounds that use all four of the rules' decisions; the share where attempt 1 follows the rules' decisions (passes `TargetCheck`).
- **What the check chain adds:** up to 3 attempts per case, as in the app, with the reason for a rejection passed back; the share accepted within 3 attempts against attempt 1, and the rejections per check.

Every check runs on its own, so one answer can fail several. An answer that breaks the `WorkoutPlan` model's own rules counts as its own category. Provider trouble is not counted, because it says nothing about the model: an overloaded Gemini (503) gets the same call again after 30 s, 1 min and 2 min, and if it stays overloaded or the quota is used up, the run stops. Results are saved after every case to [evaluation-langchain.json](evaluation-langchain.json), so the same command later carries on.

Measured with `gemini-3.5-flash-lite` on 7.12.2026; the fake generator (`--fake`) as a baseline:

| Metric | Gemini | Fake generator |
|---|---|---|
| First-try validity | 17 of 20 (85 %) | 20 of 20 |
| First-try adherence | 10 of 10 (100 %) | 10 of 10 |
| Accepted within 3 attempts | 30 of 30 (100 %), against 27 of 30 (90 %) on attempt 1 | 30 of 30, all on attempt 1 |

All 4 rejections came from the `WorkoutPlan` model's own validation: three times an exercise with different sets or reps on different days, once more than 6 sets. The reason, passed back, was enough to fix each of them. The four checks found nothing in this run; in a first run, `KnownExerciseCheck` caught an invented exercise. That first run also showed that Gemini answers 503 when overloaded; the script now repeats such calls instead of counting them against the model, and the results above come from a fresh run after that fix. In it, 2 calls were repeated because Gemini was overloaded; they are not counted.
