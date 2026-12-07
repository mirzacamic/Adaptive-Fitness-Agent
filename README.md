# Adaptive-Fitness-Agent

A local web app that writes a personal workout plan and adapts it after every training session. The user enters a profile and gets a plan; after training, they rate each exercise. Fixed rules decide what changes: one rep more, one set fewer, or a replacement after pain. An LLM (Gemini, through LangChain) picks the exercises within those limits, and the code checks its answer before it is saved. A university project for Design Patterns UE at TU Graz. The design is in [ARCHITECTURE.md](ARCHITECTURE.md).

## Install and run

You need Python 3.12, 3.13 or 3.14, and Git. The app was run on Windows and Linux; CI tests it on Ubuntu.

```
git clone https://github.com/mirzacamic/Adaptive-Fitness-Agent.git
cd Adaptive-Fitness-Agent
python -m venv .venv
.venv\Scripts\activate          # Windows PowerShell; on macOS and Linux: source .venv/bin/activate
pip install -c constraints.txt -e ".[dev]"
```

`constraints.txt` pins every library, including the indirect ones, to the version the project was tested with. If PowerShell refuses to activate the environment, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call `.venv\Scripts\python` instead of `python`.

### Start

```
streamlit run src/fitness/ui/app.py
```

The browser opens the app at http://localhost:8501. Without further settings it runs in **fake mode**: the plans come from a generator that follows fixed rules, with no API key and no internet. The data is kept in `fitness.db` in the folder the app was started from; delete the file to start again with a new profile.

### Use

1. **Profile.** Choose a goal, your experience, the equipment you have and the training days per week (1 to 6), then *Create my plan*.
2. **Plan.** One table per training day: the exercises with their sets and reps.
3. **Feedback**, after training. For each exercise, the sets you did, the effort from 1 (very easy) to 10 (the most you can do), and whether it hurt. Leave an exercise as it is if it went fine. After *Submit feedback*, the [rules](#strategy-the-adaptation-rules) decide what changes, and the new plan appears in the Plan tab. An exercise that hurt is replaced and never planned again.
4. **History.** Every rating so far, the newest first.

If no valid plan comes back after three attempts, the app says so and keeps the current plan.

### With Gemini

1. Get a free API key in Google AI Studio.
2. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` (Windows: `copy .streamlit\secrets.toml.example .streamlit\secrets.toml`) and put the key into it.
3. Start the app as above. The plans now come from `gemini-3.5-flash-lite` through LangChain; the rules and the checks stay the same.

`PLAN_GENERATOR = "fake"` in that file switches back to fake mode. `secrets.toml` is in `.gitignore`: never commit it, the repository is public. Instead of the file, environment variables with the same names work too: `PLAN_GENERATOR`, `LLM_MODEL`, `GOOGLE_API_KEY`, and `FITNESS_DB` for the database file.

### Tests and metrics

```
pytest                                          # all tests; no key, no network
lint-imports                                    # the four import rules
python scripts/coupling.py                      # coupling per package
cohesion -d src/fitness                         # cohesion per class
pyreverse -f ALL -o mmd -p fitness src/fitness  # class diagrams from the code
python scripts/evaluate.py                      # own metrics with Gemini; --fake for a baseline without a key
```

## Architecture

The code is split into layers. Each layer uses only the ones listed in its row:

| Package | Contains | Uses |
|---|---|---|
| `domain` | the data types (`models.py`), the interfaces to the outside world (`ports.py`), the adaptation rules, the plan checks and the exercise catalogue | nothing of ours; Pydantic and the standard library |
| `application` | `TrainingService`, the coordinator the screens talk to | `domain` |
| `adapters` | the SQLite database, the fake generator and the LangChain generator | `domain` |
| `ui` | the Streamlit screens | a ready `TrainingService` from `bootstrap`; never `adapters` |
| `bootstrap.py` | the only place that creates the concrete classes and connects them | everything |

The core (`domain` and `application`) never imports LangChain, Streamlit, SQLite or the adapters. Four import rules in `pyproject.toml` enforce this, and CI checks them on every change with `lint-imports`.

## Design patterns

The core idea is *the LLM proposes, the code decides*: fixed rules decide how the training changes, the LLM picks exercises within those limits, and its answer is checked before it is saved. Four patterns carry this idea, each for one concrete problem. The class and sequence diagrams are in [ARCHITECTURE.md §10](ARCHITECTURE.md#10-design).

| Pattern | Problem it solves | Where | Built |
|---|---|---|---|
| Strategy | How the training changes depends on the feedback, and a new rule should not touch the old ones | `domain/adaptation.py` | yes (A1) |
| Chain of Responsibility | The LLM's plan is untrusted and needs several independent checks | `domain/checks.py`; the fourth check in `domain/session_count_check.py` | yes (A2, the fourth check in A5) |
| Adapter | The core must not depend on LangChain, its types or its exceptions | the interface `PlanGenerator` in `domain/ports.py`; the adapter `adapters/langchain_generator.py` | yes (B5) |
| Repository | The core must not know SQL | the interface `TrainingRepository` in `domain/ports.py`; `adapters/sqlite_repository.py` | yes (B1) |

`PlanCheck.run` is also a small Template Method, explained with the Chain of Responsibility below.

### Strategy: the adaptation rules

After a training session, every exercise in the plan gets one decision. Each rule is its own class with two methods: `matches` says whether the rule applies to the feedback, and `target` says what the exercise becomes. `AdaptationPolicy` holds the rules in a fixed order, and the first one that matches decides:

| Order | Rule | Applies when | Result |
|---|---|---|---|
| 1 | `Replace` | pain reported | the exercise is removed, and the LLM picks a substitute |
| 2 | `Deload` | fewer sets done than planned, or effort 9 or 10 | one set fewer, at least 1 |
| 3 | `Progress` | all sets done and effort 6 or less | one rep more, at most 30 |
| 4 | `Hold` | always | no change |

An exercise rated twice counts with its worst values, and an exercise without a rating holds. The thresholds are project defaults, not training advice.

- **Why not if/else?** A new rule is a new class, added to the list in `bootstrap.py`. The existing rules and the policy stay untouched.
- **Limit:** a rule that needs a new kind of decision also changes `Decision` in `models.py`.

### Chain of Responsibility: the plan checks

Every new plan passes four checks before it is saved:

1. `KnownExerciseCheck`: every exercise exists in the catalogue. This catches exercises the LLM invented.
2. `EquipmentCheck`: the user owns the equipment every exercise needs.
3. `TargetCheck`: the plan carries out the rules' decisions exactly, and contains no exercise that caused pain.
4. `SessionCountCheck`: the plan has one session per training day. It was added last, as the scalability experiment.

Each check holds the next one. If it finds a problem, it stops the chain and returns a message that names every problem of its kind. `TrainingService` sends that message back to the generator, which gets up to 3 attempts. If the check finds nothing, it passes the plan on.

**Template Method:** the common procedure, `run` (check, then stop or pass on), is written once in the abstract base class `PlanCheck`. Each check fills in only its own step, `violation`.

- **Isn't "first match wins" in the Strategy also a chain?** It depends on who decides. Each check knows its successor and decides itself whether to stop or to pass the plan on. The rules do not know each other; the policy picks one.
- **Scalability:** a new check is a new class plus one link in `bootstrap.py`. We measured it with `SessionCountCheck`, added after the tag `v1`: among the files that existed at `v1`, only `bootstrap.py` changed, by an import and the longer chain.

### Adapter: the plan generator

`TrainingService` asks for plans through the interface `PlanGenerator`: `generate(request)` returns a `WorkoutPlan` or raises `GenerationFailed`. `LangChainPlanGenerator` adapts the LangChain agent to this interface. It builds the agent, asks Gemini, and turns every library error into `GenerationFailed`. It is the only file that imports LangChain, and an import rule checks this.

`FakePlanGenerator` implements the same interface without an LLM, so the app and the tests run without an API key. It adapts nothing: it is a second implementation of the interface.

- **LangChain already abstracts the providers. Why another layer?** LangChain abstracts the models. Our interface keeps the whole library out of the core, including its exceptions, and allows an offline implementation.

### Repository: the database

`TrainingService` saves and loads the profile, the plans and the feedback through the interface `TrainingRepository`. `SqliteRepository` implements it with SQLite. The tests use a small in-memory stand-in written by hand.

- **Is it a Gang of Four pattern?** No. It comes from Martin Fowler's *Patterns of Enterprise Application Architecture*.

### Why no more patterns

Each pattern above solves a problem we can name, and we add none without one. `TrainingService` is a plain coordinator: it makes no decisions of its own, because the rules and the checks make them. This keeps it from turning into a God Object. `bootstrap.py` is the only place that creates the concrete classes and picks the fake or the LLM generator.

## Changes since the proposal

| Proposal | Now | Why |
|---|---|---|
| CI on GitLab | CI on GitHub Actions | The repository is on GitHub. |
| "The agent evaluates user feedback and training history to suggest adjustments" | Fixed rules evaluate the feedback (Strategy). The agent writes each plan within the rules' decisions: it composes the first plan and picks substitutes. The checks inspect its answer before it is saved. | *The LLM proposes, the code decides*: the rules are deterministic and tested, and the LLM's answer is untrusted, so it is checked. |
| Adjustments to "intensity, volume, or exercise selection" | Volume (sets and reps) and exercise selection. Weights are not modelled, so intensity does not change. | Safety: without knowing what a user can lift, the LLM or a rule could prescribe a load that injures, while one set or one rep more or less is safe to try. Scope: weights add data, a starting load per user and exercise, but no design pattern, and the patterns are what the course grades. |
| – | Added: an offline mode with a fake generator | Tests and examiners need no API key. |

## Metrics

Measured on 7.12.2026 on commit `32882d8`, with the commands shown. Every number is copied from their output; none is estimated. The course asks for scalability, documentation, testability, coupling, cohesion and at least two own metrics.

| Metric | How | Goal | Result |
|---|---|---|---|
| Scalability | add `SessionCountCheck` after the tag `v1`, then `git diff --stat v1 -- src/` | only `bootstrap.py` changes among the existing files | **met**: `bootstrap.py` (2 lines in, 1 out) and the new file |
| Coupling | `lint-imports`; `python scripts/coupling.py` | no broken import rule | **met**: 4 rules kept, 0 broken; every dependency points to a more stable package |
| Cohesion | `cohesion -d src/fitness` | report and discuss | from 0 % (classes without state) to 100 %; `TrainingService` 40 % |
| Testability | `pytest --cov=fitness.domain --cov=fitness.application --cov-branch` | at least 85 %, 0 patched tests | **met**: 100 % of 245 statements and 48 branches, 194 tests, 0 patched |
| Documentation | the class diagrams generated with `pyreverse`, compared with [ARCHITECTURE.md §10](ARCHITECTURE.md#10-design) | no unexplained difference | **met**: [docs/diagrams.md](docs/diagrams.md). Every class and relation of §10 is in the code; the differences are notation (diamonds, solid inheritance arrows), the chain's link to itself that pyreverse cannot resolve, and the data types and exceptions §10 leaves out, each explained |
| Own metrics | `scripts/evaluate.py` with the real LLM: first-try validity, first-try adherence to the rules' decisions, what the check chain adds | report | **measured** with `gemini-3.5-flash-lite` on 7.12.2026 ([results](docs/evaluation-langchain.json)): first-try validity 17 of 20 (85 %); first-try adherence 10 of 10 (100 %); accepted within 3 attempts 30 of 30 (100 %), against 27 of 30 (90 %) on attempt 1. All 4 rejections came from the `WorkoutPlan` model's own validation, none from the four checks. 2 calls were repeated because Gemini was overloaded and are not counted. The fake generator as a baseline: 20 of 20 and 10 of 10 |

### Scalability

The question: how much existing code changes when the app gets a new rule for plans? `main` was tagged `v1`, then `SessionCountCheck`, which refuses a plan without one session per training day, was added as a fourth check in a new file:

```
$ git diff --stat v1 -- src/
 src/fitness/bootstrap.py                  |  3 ++-
 src/fitness/domain/session_count_check.py | 18 ++++++++++++++++++
 2 files changed, 20 insertions(+), 1 deletion(-)
```

Among the files that existed at `v1`, only `bootstrap.py` changed: one import, and the chain gets one more link. The other checks, `TrainingService`, the generators and the screens stayed untouched, so the check chain is open for extension and closed for modification. A new adaptation rule should behave the same, as a new class and one line in `bootstrap.py`; that was not measured. Its known limit: a rule that needs a new kind of decision also changes `Decision` in `models.py`.

### Coupling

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

### Cohesion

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

### Testability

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
- **194 tests in all**, and all of them pass without an API key and with no network but the computer's own (`unshare -rn`, loopback only). With `--cov=fitness`, the whole app is covered to 99 %.
- **The tests catch bugs.** For the logic, typical bugs were planted in throwaway copies: every one made a test fail (for example 15 in the fake generator and 5 in `SessionCountCheck`).

## Foreign resources

Everything the project uses that its authors did not write. Versions as pinned in `pyproject.toml`; their own dependencies, such as LangGraph and httpx, are pinned in `constraints.txt`.

| Resource | Version | Licence | Used for |
|---|---|---|---|
| [LangChain](https://github.com/langchain-ai/langchain) | 1.5.2 | MIT | the agent in `adapters/langchain_generator.py`: `create_agent`, tools, structured output |
| [langchain-google-genai](https://github.com/langchain-ai/langchain-google) | 4.5.3 | MIT | LangChain's connection to Gemini; it uses Google's `google-genai` 3.6.1 (Apache-2.0) |
| [Pydantic](https://github.com/pydantic/pydantic) | 2.14.4 | MIT | the data types in `domain/models.py` and their validation |
| [Streamlit](https://github.com/streamlit/streamlit) | 1.67.0 | Apache-2.0 | the screens in `ui/app.py`, and `AppTest` for testing them |
| [pytest](https://github.com/pytest-dev/pytest), [pytest-cov](https://github.com/pytest-dev/pytest-cov) | 9.2.0, 7.1.0 | MIT | tests and test coverage |
| [import-linter](https://github.com/import-linter/import-linter) | 2.17 | BSD | the import rules; its library grimp (3.20, BSD) builds the import graph for `scripts/coupling.py` |
| [pylint](https://github.com/pylint-dev/pylint) | 4.1.5 | GPL-2.0-or-later | `pyreverse` for the class diagrams, and the check for copied code |
| [cohesion](https://github.com/mschwager/cohesion) | 1.2.0 | GPL-3.0 | the cohesion metric |
| setuptools | 84.2.1 | | building and installing the project |
| Python standard library | 3.12 to 3.14 | PSF | among others `sqlite3` for the database, `logging`, `json`, `tomllib` |
| Google Gemini API | `gemini-3.5-flash-lite`, free tier | Google's terms | writing plans in LLM mode, with a key from Google AI Studio; not needed in fake mode |
| GitHub, GitHub Actions | `actions/checkout` 7.0.1, `actions/setup-python` 7.1.0 | | the repository and CI |
| Mermaid | | MIT | the diagrams in `ARCHITECTURE.md`, drawn by GitHub |
| Claude Opus 5.5 (Anthropic), in Claude Code and the Claude desktop app | | Anthropic's terms | AI assistance; every use is logged in [AI_USAGE.md](AI_USAGE.md) |
| Course slides and our proposal | | | the requirements; in `docs/` |

The exercise list in `adapters/catalogue.json` was written for this project with AI help (see `AI_USAGE.md`), from common exercises, not copied from a source.

## Status

Updated 7.12.2026.

**Where we are.** The app is complete. A's rules, checks, exercise list and `TrainingService`, and B's SQLite database, fake generator, wiring, screens and LangChain agent are merged. It runs in the browser from onboarding to adapted plans, in fake mode and with the real Gemini model, where every plan it delivered followed the rules' decisions exactly. 211 tests pass, and CI is green on every pull request. All metrics are measured and in [Metrics](#metrics): scalability, coupling, cohesion, testability, documentation and the own metrics with Gemini. The README has the sections examiners need: install and use, the architecture, the patterns, the changes since the proposal and the foreign resources.

**Next.** Together: the AI Usage Card, the "Changed by human" column in `AI_USAGE.md` and explaining each other's patterns; then the last three ticks of the definition of done in `ARCHITECTURE.md` §14 (CI, the card, the patterns).

**Keeping this current.** After every task, update the two tables below, tick `IMPLEMENTATION_PLAN.md` (and `TODO_A.md` for A's tasks), add a dated entry to the progress log at the bottom, and add a row to `AI_USAGE.md`.

### Course requirements

Sources: *slides* = `docs/course-intro.pdf.pdf`, *proposal* = `docs/proposal.pdf`, *spec* = `ARCHITECTURE.md` (§14 is our definition of done). Status words: **Done**, **Partly** (what is missing is named), **Open**.

| # | Requirement | From | Who | Status |
|---|---|---|---|---|
| | **The app** (course Task 1, project 3) | | | |
| 1 | An agentic AI system built with LangChain | slides, proposal | B5 | **Done**: a LangChain agent with two tools (B5), run with `gemini-3.5-flash-lite` |
| 2 | Onboarding: goal, experience, equipment, days per week | slides, proposal | A4, B4 | **Done**: `TrainingService.onboard` and the onboarding screen |
| 3 | Plan generation | slides, proposal | B2, B5 | **Done**: the fake generator (B2) and the LLM generator (B5); full workouts with a weekly split since 7.12.2026 |
| 4 | Adaptation mode: the user answers questions about the training | slides, proposal | B4 | **Done**: the feedback screen asks for sets done, effort and pain per exercise |
| 5 | Dynamic adaptation of the plan to those answers | slides, proposal | A1, A2, A4 | **Done**, and visible in the app |
| 6 | Training history stored locally (SQLite) | proposal | B1 | **Done**: `SqliteRepository` (B1), wired in `bootstrap.py` (B3) |
| 7 | Strictly modular: no single script, no spaghetti code, no God Objects | slides | all | **Done** so far: the import rules run in CI, and pylint's duplicate-code check finds no copied code (7.12.2026) |
| 8 | Unit and integration tests, the LLM part tested with a stand-in | proposal | all | **Partly**: the logic, the database, the fake generator, the wiring, the screens and the LLM generator are tested with nothing patched; the LLM part with a stand-in agent and a stand-in Gemini server. Whether B3's round through the app counts as the end-to-end test is open |
| | **Documentation** | | | |
| 9 | Design patterns and their use cases written down | slides, spec | A5 | **Done**: [Design patterns](#design-patterns) |
| 10 | Fitting UML class and sequence diagrams, none hallucinated | slides, spec | B, A5 | **Done**: in `ARCHITECTURE.md` §10. The class and package diagrams generated from the code match it, see [docs/diagrams.md](docs/diagrams.md); the sequence diagram matches `TrainingService` (checked again 7.12.2026, and the retry that carries the reason added) |
| 11 | How to install, start and use the program; fake mode needs no API key | slides, spec | B | **Done**: [Install and run](#install-and-run) |
| 12 | All foreign resources stated: libraries, tools, services | slides, spec | B | **Done**: [Foreign resources](#foreign-resources) |
| 13 | Changes since the proposal: GitHub instead of GitLab, the rules decide instead of the agent, no weights | spec §1 | A5 | **Done**: [Changes since the proposal](#changes-since-the-proposal) |
| 14 | AI use cited, with its use cases | slides | both | **Partly**: `AI_USAGE.md` has a row per task; the "Changed by human" column is empty |
| 15 | AI Usage Card in the repository | slides, spec | both | **Open** |
| | **Metrics** (measured, never estimated; spec §12) | | | |
| 16 | Scalability: add `SessionCountCheck`, and only `bootstrap.py` changes among the old files | slides | A5, one line by B | **Done** (7.12.2026): only `bootstrap.py` changed (2 lines in, 1 out), plus the new file; the line in B's file with the authors' approval; [report](#scalability) |
| 17 | Documentation: the generated diagrams compared with the spec | slides | B | **Done**: [docs/diagrams.md](docs/diagrams.md) |
| 18 | Testability: coverage of the logic at least 85 %, 0 patched tests | slides | A5 | **Done** (7.12.2026): 100 % of 245 statements and 48 branches, 194 tests, 0 patched; [report](#testability) |
| 19 | Coupling: `lint-imports` and `scripts/coupling.py` | slides | A5 | **Done** (7.12.2026): 4 rules kept, 0 broken; every dependency points to a more stable package; [report](#coupling) |
| 20 | Cohesion: `cohesion -d src/fitness`, with a discussion | slides | A5 | **Done** (7.12.2026): from 0 % (no state) to 100 %, `TrainingService` 40 %, discussed; [report](#cohesion) |
| 21 | At least two own metrics: `scripts/evaluate.py` with the real LLM | slides | B | **Done**: [Metrics](#metrics) |
| | **Definition of done** (spec §14) | | | |
| 22 | Tests and import rules pass in CI | spec | all | **Done** |
| 23 | A fresh clone runs in fake mode by following this README | spec | both | **Done** (7.12.2026): cloned into an empty folder and followed *Install and run* exactly, on Linux with Python 3.13 and no settings or key: the install, every command under *Tests and metrics* (211 tests pass) and the app in fake mode, through onboarding and one round of feedback |
| 24 | Real LLM mode works end to end | spec | B5 | **Done** (7.12.2026): onboarding and 8 feedback rounds with `gemini-3.5-flash-lite` |
| 25 | Both authors can explain every pattern without notes | slides, spec | both | **Open** |
| | **Presentation** (course Task 2) | | | |
| 26 | 15 min talk and 5 min Q&A; a consistent story that reflects the design decisions, no hallucinated justifications; slides on TeachCenter by 08.12.2026 | slides | authors | Not tracked here |

### Work

Details and checkboxes: `IMPLEMENTATION_PLAN.md` (both coders) and `TODO_A.md` (A).

| Task | Who | Status |
|---|---|---|
| Step 1: skeleton, ports, models, CI | both | **Done** |
| A1 Rules (Strategy) | A | **Done**, PR #1 |
| A2 Checks (Chain of Responsibility, Template Method) | A | **Done**, PR #1 |
| A3 Exercise list | A | **Done**, PR #2 |
| A4 `TrainingService` | A | **Done**, PR #3 |
| A5 Metrics, README sections on patterns and on changes since the proposal | A | **Done**: the README sections (PR #4), the copied helper removed (PR #10), the scalability experiment (PR #12), the metric reports (PR #13) and the sequence-diagram check (branch `a5-sequence-check`) |
| B1 SQLite repository (Repository) | B | **Done**, PR #5 |
| B2 Fake generator | B | **Done**, PR #6; first plans rebuilt as full workouts (branch `real-workouts`) |
| B3 Wiring (`bootstrap.py`) | B | **Done**, PR #7 |
| B4 Streamlit UI | B | **Done**, PR #8 |
| B5 LangChain generator (Gemini) | B | **Done**, PR #9 |
| End-to-end test: profile → plan → feedback → new plan | A, B | **Open**: B3's test runs one round through the wired app; A and B decide whether that counts |
| Final step: metrics, generated diagrams, README for examiners, AI Usage Card, fresh-clone test | A, B | **Open** |

### Open questions and risks

- **Gemini quota:** `scripts/evaluate.py` needs many LLM calls (20 plans and 10 feedback cases, up to 3 attempts each), and by default a rate limit waits about 34 seconds per attempt. Check the quota early: in the real run on 7.12.2026, the 8th feedback round within a few minutes got no plan, probably because of the rate limit.
- **The repository is public.** Never commit an API key. `docs/course-intro.pdf.pdf` holds the course slides with the staff's email addresses; consider removing it.
- **Line endings:** pulling through Windows Git turned the merged files into CRLF. Since 7.12.2026, `.gitattributes` (`* text=auto eol=lf`) makes Git check out every text file with LF; the next pull through Windows Git shows whether it holds.

## Progress log

### 1.12.2026: Navodno je temelj udaren

Posljednja poruka od claude-a:
```
Next

1. Review, in this order: git diff ARCHITECTURE.md, domain/models.py, domain/ports.py, application/service.py. These signatures freeze once you two split up.
2. Run it yourself with Python 3.12–3.14 (on Windows, activate with .venv\Scripts\activate):
python3 -m venv .venv && source .venv/bin/activate
pip install -c constraints.txt -e ".[dev]"
lint-imports && pytest
3. Commit and push. Say "commit" and I'll do it on a branch, so you can open a pull request and see CI run for the first time.
4. Then split the work. One of you takes A (step 2 and TrainingService), the other B (fake generator, SQLite, bootstrap, UI, LangChain).

For me, I'd continue with step 2: the strategies, policy and checks are the core of what you're graded on, and they depend only on step 1. Which of you is A?
```
1,2,3 su gotovi

### 6.12.2026: A1 and A2 done

The adaptation rules (`domain/adaptation.py`) and the plan checks (`domain/checks.py`) are built and tested: 56 tests pass, and the import rules hold. They are on branch `a1-a2-rules-and-checks`. Once it is merged, B can start the wiring (`bootstrap.py`). Next for A: A3 (exercise list), then A4 (`TrainingService`).

### 6.12.2026: A3 and A4 done, status tracking

The exercise list has 31 exercises (merged, PR #2). `TrainingService` (A4) is built and tested on branch `a4-training-service`: 79 tests pass, with 100 % branch coverage of the logic and nothing patched. The sequence diagram in `ARCHITECTURE.md` now shows the order the service uses. This README now tracks the course requirements, and `CLAUDE.md` lists them for the AI. Next: merge A4, so B can wire everything together (B3).

### 6.12.2026: Patterns, changes since the proposal, coupling script

This README now explains the architecture, the four design patterns with the questions examiners are likely to ask, and the changes since the proposal. The reason for leaving out weights is still open. `scripts/coupling.py` counts incoming and outgoing dependencies and the instability of every package; its results agree with an independent count. The final numbers go into the README once B's packages exist.

### 7.12.2026: B1 and B2 done

The SQLite database (B1, merged as PR #5) keeps the profile, every plan and every rating, each as one JSON row, and opens its own connection for every call, because Streamlit runs each rerun in another thread. The fake generator (B2, PR #6) writes plans by fixed rules from the exercise list: one exercise per muscle group, the user's own equipment before bodyweight exercises, and a substitute from the same muscle group after pain. Its plans pass the real checks for every equipment combination and 1 to 6 training days. 122 tests pass on Python 3.12 to 3.14, nothing patched. Next: B3 wires everything together.

### 7.12.2026: B3 wiring

`bootstrap.py` now builds the whole app: the exercise list, the SQLite database, the generator, the rules in their order, the check chain and `TrainingService`. Two environment variables choose what is built: `FITNESS_DB` is the database file (default `fitness.db` in the folder the app starts from), and `PLAN_GENERATOR` is `fake` (the default, no API key) or `langchain` (comes with B5). This settles the open question of where the database lives. The app switches on logging, so every attempt of `TrainingService` shows on the console. A test runs one round through the wired app: onboarding, feedback and a new plan, read back from the database. 130 tests pass. Next: merge B3, then the end-to-end test, the screens (B4) and the LangChain agent (B5).

### 7.12.2026: B4 screens

The app runs in the browser: `streamlit run src/fitness/ui/app.py`. On the first visit it asks for the profile; afterwards it has three tabs: the plan, one block per training day; the feedback form, with sets done, effort and pain per exercise; and the history of all ratings. After new feedback it switches to the plan, and if no valid plan comes back after three attempts, it says so and keeps the old one. The screens hold no business logic; goals, exercise names and equipment come from the model and the catalogue. The tests drive the screens with Streamlit's own test runner on a temporary database, nothing patched. The screen tests found a flaw in the fake generator: feedback that changed nothing moved exercises to other days. It now rebuilds a plan in the days of the previous one, and a substitute takes the place of the exercise it replaces. 144 tests pass. Next: merge B4, then the LangChain agent (B5).

### 7.12.2026: B5 LangChain generator

`adapters/langchain_generator.py` asks a LangChain agent on Gemini for the plan. The agent has two tools, built for each request: `search_exercises` offers only exercises the user's equipment allows and that are not excluded, and `get_recent_feedback` shows the latest ratings. Every library error becomes `GenerationFailed`, so the service's three attempts count and log it. Decided: the client makes one retry with a 60-second timeout, so a rate limit cannot freeze the app for minutes, and the model thinks at level low. The tests use a stand-in agent, and run the real agent and client against a stand-in for the Gemini server: one tool call and a plan, an invalid plan, and a rate limit. For the real model, copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and fill in the key; the file is git-ignored. 157 tests pass.

The run with the real model (`gemini-3.5-flash-lite`, profile endurance, 2 days, kettlebell and pull-up bar): onboarding and 8 feedback rounds. All 7 plans it delivered pass every check, and replaying the rounds through the rules shows that each one carried out the decisions exactly: one rep more, one set fewer, a substitute with the same sets and reps after pain (kettlebell row by reverse snow angel, pull-up by chin-up). The 8th round got no plan after 3 attempts; the reason was not recorded, likely the free tier's rate limit. Next: the end-to-end test.

### 7.12.2026: One plan helper instead of three copies

The rules, the checks and the screens each had their own copy of the loop that lists every exercise of a plan once, and pylint's duplicate-code check flagged it: the course names Cut-and-Paste Programming as an anti-pattern. It is now one method, `WorkoutPlan.distinct_exercises()`, and the check finds no copies. This had to happen before the tag `v1`, because the scalability experiment counts every change to `src/` after it. 158 tests pass. Coupling, cohesion and coverage are measured on the complete app; the reports follow.

### 7.12.2026: Full workouts instead of two exercises a day

The fake generator, which the app uses without an API key, took one exercise per muscle group and dealt the six onto the training days: with three days, two exercises a day. It now writes full workouts. Up to three days a week, every day is the same full-body session; from four days, upper-body and lower-body days alternate. A session fills a template of muscle groups, the most important first and with the user's own equipment before bodyweight exercises, until the next exercise would exceed 20, 25 or 30 sets for a beginner, an intermediate or an advanced user. A beginner who wants muscle and owns nothing gets six exercises: bodyweight squat, push-up, superman, glute bridge, pike push-up and crunch, 3×10 each. Strength stays 5×5, but bodyweight exercises get 3×10, because they cannot get heavier. Later plans keep every exercise on its days, and a substitute takes the replaced exercise's place on all of them. The exercise list grew from 31 to 46 with the staples it lacked (front squat, goblet squat, kettlebell swing, overhead press, glute bridges, calf raise and more), still one piece of equipment each, and each muscle group lists its main lift first. The LLM's prompt asks for the same structure, and a test keeps its numbers in step with the fake generator. These are project defaults, not training advice. 184 tests pass; 15 bugs planted in a copy of the generator all make a test fail.

### 7.12.2026: The scalability experiment

`main` was tagged `v1`. Then `SessionCountCheck`, which refuses a plan without one session per training day, was added as a fourth link of the check chain, in a new file, `domain/session_count_check.py`. `git diff --stat v1 -- src/` shows:

```
 src/fitness/bootstrap.py                  |  3 ++-
 src/fitness/domain/session_count_check.py | 18 ++++++++++++++++++
 2 files changed, 20 insertions(+), 1 deletion(-)
```

Among the files that existed at `v1`, only `bootstrap.py` changed: one import, and the chain gets one more link. The Chain of Responsibility is open for a new check without touching the other checks, `TrainingService` or the generators. The check is not only an experiment: nothing stopped the LLM from writing too many or too few sessions before. 194 tests pass; five bugs planted in a copy of the check all make a test fail.

### 7.12.2026: Metric reports

The new section [Metrics](#metrics) reports scalability, coupling, cohesion and testability, measured on commit `32882d8` with the commands it shows. In short: the scalability experiment changed only `bootstrap.py` among the old files; the 4 import rules hold, and every dependency points to a more stable package; cohesion runs from 0 % for classes without state to 100 %, with `TrainingService` at 40 % because its read methods only pass through to the repository; coverage of the logic is 100 % with 0 patched tests. All 194 tests also pass with no network but loopback. Documentation and the own metrics are B's and still open.


### 7.12.2026: The evaluation script, and why no weights

`scripts/evaluate.py` measures the own metrics with the real LLM: first-try validity over 20 new plans for profiles that cover every goal, experience level and number of days and five equipment choices; first-try adherence over 10 scripted feedback rounds that use all four of the rules' decisions; and what the check chain adds, up to 3 attempts per case as in the app, with every check run on its own so one answer can fail several. An answer that breaks the `WorkoutPlan` model's own rules counts as its own category. Provider trouble is not counted, because it says nothing about the model: an overloaded Gemini (503) gets the same call again after 30 s, 1 min and 2 min, and if it stays overloaded or the quota is used up, the run stops. Results are saved after every case to `docs/evaluation-langchain.json`, so the same command later carries on. `python scripts/evaluate.py --fake` runs the fake generator as a baseline: 20 of 20 and 10 of 10 on attempt 1. The changes since the proposal now give the reason for leaving out weights: safety and scope.

### 7.12.2026: Install, usage and foreign resources

The README now says how to install the project, start it, use the four screens, switch to Gemini with `.streamlit/secrets.toml`, and run the tests and metrics. A new section lists every library, tool, service and other resource the authors did not write, with its version and licence; the versions and licences come from the installed packages. That is all the README sections for examiners. Next: the fresh-clone test follows only this README.

### 7.12.2026: Own metrics measured with Gemini

`python scripts/evaluate.py` with `gemini-3.5-flash-lite`: 17 of 20 new plans and 10 of 10 feedback rounds passed on the first attempt, and all 30 within three. Gemini followed the rules' decisions every time. All 4 rejections came from the `WorkoutPlan` model's own validation: three times an exercise with different sets or reps on different days, once more than 6 sets. The reason, passed back, was enough to fix each of them. The four checks found nothing in this run; in a first run, `KnownExerciseCheck` caught an invented exercise. That first run also showed that Gemini answers 503 when overloaded; the script now repeats such calls instead of counting them against the model, and the results above come from a fresh run after that fix.

### 7.12.2026: Diagrams generated from the code

`pyreverse -f ALL -o mmd -p fitness src/fitness` drew the class and package diagrams, which are in [docs/diagrams.md](docs/diagrams.md) unedited. A script compared their relations with ARCHITECTURE.md §10 one by one: every class and relation of the design is in the code. The differences are notation (diamonds for held objects, solid arrows where §10 draws dashed ones for interfaces), the chain's link to itself, which pyreverse does not resolve because its type is a forward reference, and the data types and exceptions that §10 leaves out. The package diagram shows the layering the import rules check. With that, all metrics are measured.

### 7.12.2026: Sequence diagram checked again

The sequence diagram in `ARCHITECTURE.md` §10 was compared with `TrainingService` once more: the four repository calls in their order, the rules seeing only the submitted feedback, up to three attempts, the two kinds of failure, saving only an accepted plan, and `PlanRejected` keeping the old one all match. One step was missing: after a failed attempt, the next request carries the reason, which is how a check's message reaches the LLM. It is now in the diagram. With this, A's tasks are done.

### 7.12.2026: LF line endings for everyone

Every pull through Windows Git had turned the merged files into CRLF, so `git status` showed changes that were none. A `.gitattributes` file with `* text=auto eol=lf` now tells Git to check out every text file with LF on every platform; PDFs are detected as binary and left alone. The files in the repository were LF already, so nothing else changed.

### 7.12.2026: Fresh clone and definition of done

A fresh clone was installed in an empty folder by following *Install and run* word for word, on Linux with Python 3.13 and none of our settings: the install worked, `pip check` found no conflicts, every command under *Tests and metrics* ran (211 tests pass; `evaluate.py --fake` accepts all 30 cases on the first attempt), and the app started in fake mode and went through onboarding and one round of feedback. Six of the nine items of the definition of done in `ARCHITECTURE.md` §14 are ticked, each with its evidence. Open: CI on `main` (the last run hit a GitHub Actions outage), the AI Usage Card, and explaining the patterns without notes.

