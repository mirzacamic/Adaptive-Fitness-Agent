# Design Patterns UE: Adaptive Fitness Agent

University group project (TU Graz). It is graded on software architecture, justified use of design patterns, and the authors' ability to explain both. A small, clear solution beats a large one.

The design is binding:

@ARCHITECTURE.md

Course requirements and our proposal are in `docs/`. Read them when a requirement is in question.

## Course requirements: keep them in mind on every task

From `docs/course-intro.pdf.pdf` (project 3) and `docs/proposal.pdf`. `README.md` tracks the status of each one.

- **The app:** an agentic AI system built with LangChain. Onboarding gets the user's data, then plan generation, an adaptation mode in which the user answers questions about the training, and dynamic adaptation to those answers. The training history is stored locally. Strictly modular, no single script.
- **Architecture:** no spaghetti code, no God Objects. Avoid over-engineering and misused patterns: each pattern solves a concrete problem the authors can name.
- **Documentation:** the patterns and their use cases written down explicitly; fitting UML class and sequence diagrams that match the code (no hallucinated diagrams); how to install, start and use the program; every foreign resource stated (libraries, tools, services, visualisations); the changes since the proposal.
- **Metrics:** scalability (open-closed), documentation, testability, coupling, cohesion, and at least two own metrics. Measured, never estimated (`ARCHITECTURE.md` §12).
- **AI use:** LLMs are allowed for code, tests and documentation. Every use is cited with its use case in `AI_USAGE.md`, and an AI Usage Card goes into the repository.
- **Examiners:** avoid headaches for them. A fresh clone runs in fake mode, without an API key, by following the README.
- **Presentation** (Task 2, the authors' business): 15 minutes and 5 minutes of questions; a consistent and concise story that reflects the design decisions, with no hallucinated justifications.

Before calling a task done, check which of these it moves, and whether the status tables in `README.md` still tell the truth.

## How to work

- Do only the task or build step you were asked for, then stop and summarise.
- Show a short plan before writing code.
- After a change, explain what you did, why, and which pattern is involved.
- If the spec is wrong or cannot work, say so and propose a fix. Do not change the design silently.
- Do not add patterns, features or dependencies that the spec does not list without asking.
- Check library APIs against the installed version, not from memory.
- Run `pytest` and `lint-imports` before saying a task is done, and report the real output. Never weaken a test or an import rule to make it pass.
- Add an entry to `AI_USAGE.md` after each task: date, tool, model, what you produced. Leave "changed by human" for us to fill in.
- Commit only when asked. Never commit API keys or `.env`.

## Team and status tracking

- Two coders. **A** builds the logic: the rules, the checks, the exercise list, `TrainingService`, the coupling, cohesion, testability and scalability metrics, and the README sections on the patterns and on the changes since the proposal. **B** builds what touches the outside world: the SQLite repository, the fake generator, `bootstrap.py`, the Streamlit UI, the LangChain generator, the documentation metric, the own metrics, and the README sections on install, usage and libraries. The split is in `IMPLEMENTATION_PLAN.md`; A's details are in `TODO_A.md`.
- If it is unclear which coder you are working for, ask. Only B edits `bootstrap.py`. Do not edit the other coder's files without saying so.
- One branch and pull request per task; merge only when CI passes. One commit per task, carrying its `AI_USAGE.md` row and its ticks.
- After each task, update together: the status tables in `README.md`, a dated entry in its progress log (`### d.m.yyyy: ...`), the checkboxes in `IMPLEMENTATION_PLAN.md` (and `TODO_A.md` for A's tasks), and `AI_USAGE.md`.

## How to verify

- Tests patch nothing: no `monkeypatch`, no `unittest.mock`. Stand-ins are small classes written by hand that inherit from the port. The testability metric counts patched tests, and the goal is 0.
- For logic, plant typical bugs in a throwaway copy outside the repository. Every one must make a test fail.
- Coverage: `pytest --cov=fitness.domain --cov=fitness.application --cov-branch`, at least 85 %.
- CI runs Python 3.12 and 3.14. Other versions can be tried in throwaway virtual environments outside the repository.
- No copied code: `pylint --disable=all --enable=duplicate-code src/fitness` reports nothing. The course names Cut-and-Paste Programming as an anti-pattern.
- After a change to a class or its relations, compare `pyreverse -f ALL -o mmd -p fitness src/fitness` with the diagrams in `ARCHITECTURE.md` §10.
- Style: lines of at most 112 characters, LF line endings.

## Known pitfalls

- **Line endings:** pulls through Windows Git have turned merged files into CRLF. Since 7.12.2026, `.gitattributes` (`* text=auto eol=lf`) should prevent it. Still check `git status` at the start of a task. If `git diff --ignore-cr-at-eol` is empty, `git checkout -- <files>` restores LF without losing anything.
- **Lock file:** `google-genai` needs `tenacity<9.2`, so `constraints.txt` is resolved together with `langchain-google-genai`. Regenerate it only with the `uv` command in its header, in a copy of the repository.
- **Fake generator:** keep one dose table per plan, where the first use of an exercise decides its sets and reps. Otherwise the `WorkoutPlan` validator raises a pydantic `ValidationError` that escapes instead of `GenerationFailed`.
- **Gemini without a key:** point `GOOGLE_GEMINI_BASE_URL` at a local stand-in server and set a dummy `GOOGLE_API_KEY`. The real client and agent then run end to end (tried on 1.12.2026 with the pinned versions).
- **Logging:** `TrainingService` logs every attempt through `logging`. The app has to switch it on, for example with `logging.basicConfig(level=logging.INFO)`, and `scripts/evaluate.py` can read the same records.
- **AI Usage Card:** from ai-cards.org, one per project, with templates for LaTeX, Word and Overleaf but not Markdown. Commit the PDF.
- **The repository is public.** Never commit a key. CI results can be read without `gh`: `curl https://api.github.com/repos/mirzacamic/Adaptive-Fitness-Agent/actions/runs`.
