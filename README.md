# Adaptive Fitness Agent

A local web app that writes a personal workout plan and adapts it after every training session. The user enters a profile and gets a plan; after training, they rate each exercise. Fixed rules decide what changes: one rep more, one set fewer, or a replacement after pain. An LLM (Gemini, through LangChain) picks the exercises within those limits, and the code checks its answer before it is saved. A project for Design Patterns UE at TU Graz, winter term 2026/27, by Mirza Camić and Amar Jordamović. The design specification, written for the coding agent that implemented it, is in [ARCHITECTURE.md](ARCHITECTURE.md).

## Where to find what the course asks for

| The course asks for | Where |
|---|---|
| An agentic AI system with LangChain: onboarding, plan generation, an adaptation mode with questions about the training, dynamic adaptation | [Use](#use); the agent in `src/fitness/adapters/langchain_generator.py` |
| Strictly modular, no spaghetti code, no God Objects | [Architecture](#architecture) |
| The design patterns and their use cases, written down | [Design patterns](#design-patterns) |
| Fitting UML class and sequence diagrams | [docs/diagrams.md](docs/diagrams.md): the designed diagrams, and the comparison with diagrams generated from the code |
| Documentation to start and use the program | [Install and run](#install-and-run) |
| All foreign resources | [Foreign resources](#foreign-resources) |
| AI citation and use case description; an AI Usage Card in the repository | [AI usage](#ai-usage) |
| Metrics: scalability, documentation, testability, coupling, cohesion and at least two own | [docs/metrics.md](docs/metrics.md) |
| A test suite | [Tests and metrics](#tests-and-metrics); [testability](docs/metrics.md#testability) |

What changed since our proposal ([docs/proposal.pdf](docs/proposal.pdf)) is in [Changes since the proposal](#changes-since-the-proposal).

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

The rest of the repository: `tests/` (pytest), `scripts/` (the coupling and evaluation scripts), `docs/` (our proposal, the UML diagrams, the metric reports, the evaluation results and the AI Usage Card) and `.github/workflows/ci.yml` (CI: `lint-imports` and `pytest` on Python 3.12 and 3.14).

## Design patterns

The core idea is *the LLM proposes, the code decides*: fixed rules decide how the training changes, the LLM picks exercises within those limits, and its answer is checked before it is saved. Four patterns carry this idea, each for one concrete problem. The class and sequence diagrams are in [docs/diagrams.md](docs/diagrams.md).

| Pattern | Problem it solves | Where |
|---|---|---|
| Strategy | How the training changes depends on the feedback, and a new rule should not touch the old ones | `domain/adaptation.py` |
| Chain of Responsibility | The LLM's plan is untrusted and needs several independent checks | `domain/checks.py`; the fourth check in `domain/session_count_check.py` |
| Adapter | The core must not depend on LangChain, its types or its exceptions | the interface `PlanGenerator` in `domain/ports.py`; the adapter `adapters/langchain_generator.py` |
| Repository | The core must not know SQL | the interface `TrainingRepository` in `domain/ports.py`; `adapters/sqlite_repository.py` |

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
| Mermaid | | MIT | the diagrams in `docs/diagrams.md` and `ARCHITECTURE.md`, drawn by GitHub |
| Claude Opus 5.5 (Anthropic), in Claude Code and the Claude desktop app | | Anthropic's terms | AI assistance; see [AI usage](#ai-usage) |
| The course slides of Design Patterns UE | | | the requirements |

The exercise list in `adapters/catalogue.json` was written for this project with AI help (see `AI_USAGE.md`), from common exercises, not copied from a source.

## AI usage

The course allows LLMs for code, tests and documentation, and we used them: Claude Opus 5.5 (Anthropic), in Claude Code and the Claude desktop app, from 1.12. to 8.12.2026.

- **AI Usage Card:** [docs/ai-usage-card.pdf](docs/ai-usage-card.pdf), made with [ai-cards.org](https://ai-cards.org): what the AI did, area by area, and how we limit its errors.
- **Every use, task by task:** [AI_USAGE.md](AI_USAGE.md), with the date, the tool, the model, the use case and what it produced.

Inside the app, an LLM (Gemini, through LangChain) writes the workout plans in LLM mode, see [With Gemini](#with-gemini). That is part of the product, not help in making it.
