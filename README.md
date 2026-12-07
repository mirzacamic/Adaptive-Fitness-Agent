# Adaptive-Fitness-Agent

A local web app that writes a personal workout plan and adapts it after every training session. The user enters a profile and gets a plan; after training, they rate each exercise. Fixed rules decide what changes: one rep more, one set fewer, or a replacement after pain. An LLM (Gemini, through LangChain) picks the exercises within those limits, and the code checks its answer before it is saved. A university project for Design Patterns UE at TU Graz. The design is in [ARCHITECTURE.md](ARCHITECTURE.md).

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
| Adjustments to "intensity, volume, or exercise selection" | Volume (sets and reps) and exercise selection. Weights are not modelled, so intensity does not change. | *Open: B adds the reason.* |
| – | Added: an offline mode with a fake generator | Tests and examiners need no API key. |

## Status

Updated 7.12.2026.

**Where we are.** The app is complete. A's rules, checks, exercise list and `TrainingService`, and B's SQLite database, fake generator, wiring, screens and LangChain agent are merged. It runs in the browser from onboarding to adapted plans, in fake mode and with the real Gemini model, where every plan it delivered followed the rules' decisions exactly. 194 tests pass, and CI is green on every pull request. Of the graded documentation and metrics, the sections on the architecture, the patterns and the changes since the proposal are written, and coupling, cohesion and testability are measured; their reports are open.

**Next.** The metric reports for coupling, cohesion, testability and scalability. Then B's part of the documentation and metrics: the generated diagrams, `scripts/evaluate.py` and the README sections for examiners. Last, together: the AI Usage Card and a test install from a fresh clone.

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
| 9 | Design patterns and their use cases written down | slides, spec | A5 | **Done**: [Design patterns](#design-patterns); B5 builds the LangChain adapter it marks as coming |
| 10 | Fitting UML class and sequence diagrams, none hallucinated | slides, spec | B, A5 | **Partly**: in `ARCHITECTURE.md` §10, and the sequence diagram matches `TrainingService` (checked 6.12.2026); the diagrams generated from the code are open |
| 11 | How to install, start and use the program; fake mode needs no API key | slides, spec | B | **Open**: the app starts with `streamlit run src/fitness/ui/app.py`; the README section is open |
| 12 | All foreign resources stated: libraries, tools, services | slides, spec | B | **Open** |
| 13 | Changes since the proposal: GitHub instead of GitLab, the rules decide instead of the agent, no weights | spec §1 | A5 | **Partly**: [Changes since the proposal](#changes-since-the-proposal); the reason for leaving out weights is missing; B adds it |
| 14 | AI use cited, with its use cases | slides | both | **Partly**: `AI_USAGE.md` has a row per task; the "Changed by human" column is empty |
| 15 | AI Usage Card in the repository | slides, spec | both | **Open** |
| | **Metrics** (measured, never estimated; spec §12) | | | |
| 16 | Scalability: add `SessionCountCheck`, and only `bootstrap.py` changes among the old files | slides | A5, one line by B | **Done** (7.12.2026): only `bootstrap.py` changed (2 lines in, 1 out), plus the new file; the line in B's file with the authors' approval |
| 17 | Documentation: the generated diagrams compared with the spec | slides | B | **Open** |
| 18 | Testability: coverage of the logic at least 85 %, 0 patched tests | slides | A5 | **Partly**: 100 % branch coverage, 0 patched (7.12.2026, 194 tests); the report is open |
| 19 | Coupling: `lint-imports` and `scripts/coupling.py` | slides | A5 | **Partly**: measured with every package on 7.12.2026; the report is open |
| 20 | Cohesion: `cohesion -d src/fitness`, with a discussion | slides | A5 | **Partly**: measured on 7.12.2026; the report and its discussion are open |
| 21 | At least two own metrics: `scripts/evaluate.py` with the real LLM | slides | B | **Open**: needs a Gemini key and quota |
| | **Definition of done** (spec §14) | | | |
| 22 | Tests and import rules pass in CI | spec | all | **Done** |
| 23 | A fresh clone runs in fake mode by following this README | spec | both | **Open** |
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
| A5 Metrics, README sections on patterns and on changes since the proposal | A | **Partly**: the README sections and `scripts/coupling.py` are done (PR #4), and the copied plan helper is gone (PR #10), and the scalability experiment is done (branch `a5-scalability`); the metric reports are open |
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
- **Line endings:** pulling through Windows Git turns the merged files into CRLF. A `.gitattributes` file with `* text=auto eol=lf` would stop it.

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

