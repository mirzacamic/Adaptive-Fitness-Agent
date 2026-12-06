# Adaptive-Fitness-Agent

A local web app that writes a personal workout plan and adapts it after every training session. The user enters a profile and gets a plan; after training, they rate each exercise. Fixed rules decide what changes: one rep more, one set fewer, or a replacement after pain. An LLM (Gemini, through LangChain) picks the exercises within those limits, and the code checks its answer before it is saved. A university project for Design Patterns UE at TU Graz. The design is in [ARCHITECTURE.md](ARCHITECTURE.md).

## Status

Updated 6.12.2026.

**Where we are.** The decision logic is built and tested: the rules, the checks, the exercise list and `TrainingService` (79 tests, CI green on every pull request). Nothing of B's part (database, generators, wiring, screens, LangChain agent) is on GitHub yet, and the graded documentation and metrics have not started.

**Next.** Merge A4, then B wires everything together (B1 to B3). Then the end-to-end test, the screens (B4) and the LangChain agent (B5). Last: the metrics, the README sections for examiners, the generated diagrams, the AI Usage Card and a test install from a fresh clone.

**Keeping this current.** After every task, update the two tables below, tick `IMPLEMENTATION_PLAN.md` (and `TODO_A.md` for A's tasks), add a dated entry to the progress log at the bottom, and add a row to `AI_USAGE.md`.

### Course requirements

Sources: *slides* = `docs/course-intro.pdf.pdf`, *proposal* = `docs/proposal.pdf`, *spec* = `ARCHITECTURE.md` (§14 is our definition of done). Status words: **Done**, **Partly** (what is missing is named), **Open**.

| # | Requirement | From | Who | Status |
|---|---|---|---|---|
| | **The app** (course Task 1, project 3) | | | |
| 1 | An agentic AI system built with LangChain | slides, proposal | B5 | **Open** |
| 2 | Onboarding: goal, experience, equipment, days per week | slides, proposal | A4, B4 | **Partly**: `TrainingService.onboard` done; the screen is open |
| 3 | Plan generation | slides, proposal | B2, B5 | **Open**: fake generator and LLM generator |
| 4 | Adaptation mode: the user answers questions about the training | slides, proposal | B4 | **Open**: the feedback screen |
| 5 | Dynamic adaptation of the plan to those answers | slides, proposal | A1, A2, A4 | **Done** in the logic; visible once B4 is done |
| 6 | Training history stored locally (SQLite) | proposal | B1 | **Open** |
| 7 | Strictly modular: no single script, no spaghetti code, no God Objects | slides | all | **Done** so far: the import rules run in CI |
| 8 | Unit and integration tests, the LLM part tested with a stand-in | proposal | all | **Partly**: the logic is unit-tested with nothing patched; the end-to-end test and the LLM stand-in test are open |
| | **Documentation** | | | |
| 9 | Design patterns and their use cases written down | slides, spec | A5 | **Partly**: in `ARCHITECTURE.md` §11, not yet in this README |
| 10 | Fitting UML class and sequence diagrams, none hallucinated | slides, spec | B, A5 | **Partly**: in `ARCHITECTURE.md` §10, and the sequence diagram matches `TrainingService` (checked 6.12.2026); the diagrams generated from the code are open |
| 11 | How to install, start and use the program; fake mode needs no API key | slides, spec | B | **Open** |
| 12 | All foreign resources stated: libraries, tools, services | slides, spec | B | **Open** |
| 13 | Changes since the proposal: GitHub instead of GitLab, the rules decide instead of the agent, no weights | spec §1 | A5 | **Open** |
| 14 | AI use cited, with its use cases | slides | both | **Partly**: `AI_USAGE.md` has a row per task; the "Changed by human" column is empty |
| 15 | AI Usage Card in the repository | slides, spec | both | **Open** |
| | **Metrics** (measured, never estimated; spec §12) | | | |
| 16 | Scalability: add `SessionCountCheck`, and only `bootstrap.py` changes among the old files | slides | A5, one line by B | **Open**: done last |
| 17 | Documentation: the generated diagrams compared with the spec | slides | B | **Open** |
| 18 | Testability: coverage of the logic at least 85 %, 0 patched tests | slides | A5 | **Partly**: 100 % branch coverage, 0 patched (6.12.2026); the final report is open |
| 19 | Coupling: `lint-imports` and `scripts/coupling.py` | slides | A5 | **Open**: the tools work |
| 20 | Cohesion: `cohesion -d src/fitness`, with a discussion | slides | A5 | **Open**: the tool works |
| 21 | At least two own metrics: `scripts/evaluate.py` with the real LLM | slides | B | **Open**: needs a Gemini key and quota |
| | **Definition of done** (spec §14) | | | |
| 22 | Tests and import rules pass in CI | spec | all | **Done** |
| 23 | A fresh clone runs in fake mode by following this README | spec | both | **Open** |
| 24 | Real LLM mode works end to end | spec | B5 | **Open** |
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
| A4 `TrainingService` | A | **Done** on branch `a4-training-service`; the pull request is open |
| A5 Metrics, README sections on patterns and on changes since the proposal | A | **Open** |
| B1 SQLite repository | B | **Open**: not on GitHub yet |
| B2 Fake generator | B | **Open**: not on GitHub yet |
| B3 Wiring (`bootstrap.py`) | B | **Open**: can start once A4 is merged |
| B4 Streamlit UI | B | **Open**: not on GitHub yet |
| B5 LangChain generator (Gemini) | B | **Open**: not on GitHub yet |
| End-to-end test: profile → plan → feedback → new plan | A, B | **Open**: after A4 and B3 |
| Final step: metrics, generated diagrams, README for examiners, AI Usage Card, fresh-clone test | A, B | **Open** |

### Open questions and risks

- **Database location:** B decides. Suggestion: a `FITNESS_DB` setting, so tests can use a temporary file.
- **Gemini quota:** `scripts/evaluate.py` needs many LLM calls (20 plans and 10 feedback cases, up to 3 attempts each), and by default a rate limit waits about 34 seconds per attempt. Check the quota early.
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
