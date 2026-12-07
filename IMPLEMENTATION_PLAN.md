# Work split: A and B

## What it's built with
Everything is written in **Python**, including the screens. **Streamlit** turns a Python script into a web page: `streamlit run src/fitness/ui/app.py` starts the app, and you open it in the browser at `localhost:8501`. There is no HTML, JavaScript or separate frontend. The app runs only on your own computer. The data is stored in a local **SQLite** file, and the AI is **Gemini**, reached through **LangChain**. Every task below is app code: B4 builds the screens, and everything else is what runs behind them.

## How the app works
1. The user fills in a profile: goal, experience, equipment, and days per week.
2. A **generator** writes a workout plan. The real generator asks the LLM; the fake one picks exercises by fixed rules, with no internet or API key.
3. **Checks** inspect the plan before it is saved: do the exercises exist, does the user own the equipment, does the plan follow the rules? If a check fails, the generator tries again (up to 3 times).
4. After training, the user rates each exercise: sets done, effort from 1 to 10, and any pain.
5. **Rules** (the strategies) decide what changes: pain → replace the exercise; too hard → fewer sets; too easy → more reps; otherwise keep it as it is.
6. The generator writes the next plan within those decisions, and the checks run again.

**A builds the logic** (steps 3 and 5 plus the coordinator). **B builds everything that touches the outside world**: the database, the LLM and the screen.

## Kickoff (together, about 15 minutes)
- [x] Decide who is A and who is B. A's detailed to-do list is in `TODO_A.md`.
- [x] Names for muscle groups and equipment: A decided them; they are listed in `TODO_A.md` (A0). B's code reads them from the exercise list and never types them in.
- [x] Where the database file lives: B decided. The setting `FITNESS_DB`, default `fitness.db` in the folder the app starts from; tests use a temporary file.

## A: logic
1. [x] **Rules** (`domain/adaptation.py`): the four rules above, plus the code that picks the first rule that fits each exercise.
2. [x] **Checks** (`domain/checks.py`): the three plan inspections from step 3. Each one passes the plan on to the next. → **Tell B when this is merged.**
3. [x] **Exercise list** (`adapters/catalogue.json`): grow it from 5 to about 30 exercises.
4. [x] **TrainingService** (`application/service.py`): the coordinator. It takes the feedback, asks the rules, calls the generator, runs the checks, retries, and saves the result. The UI only talks to this class.

## B: outside world
1. [x] **Database** (`adapters/sqlite_repository.py`): saves and loads the profile, plans and feedback in SQLite.
2. [x] **Fake generator** (`adapters/fake_generator.py`): makes valid plans without the LLM, so tests and the examiners need no API key.
3. [x] **Wiring** (`bootstrap.py`): the one place that puts all the pieces together and picks fake or real LLM. **Wait until A's rules and checks are merged.**
4. [x] **UI** (`ui/app.py`): the Streamlit screens for onboarding, the current plan, the feedback form and the history.
5. [x] **Real LLM generator** (`adapters/langchain_generator.py`): asks Gemini through LangChain to write the plan. Try it once with a real API key, all the way through the app.

## Together
- [ ] **End-to-end test**: profile → plan → feedback → new plan, with the database and the fake generator. Do this once A4 and B3 are merged.
- [ ] **Final step**, split. The course asks for five metrics plus at least two of your own, and every result goes into the README.
  - A: **Coupling**, **Cohesion**, **Testability** (test coverage) and **Scalability** (the "add one new check" experiment that shows how little code changes). The README sections on the design patterns and on the changes since the proposal. A check that the sequence diagram still matches the code.
  - B: **Documentation** (class diagrams generated from the code and compared with the spec). The **own metrics**: a script that measures how often the real LLM gets the plan right. The README sections on install, usage, and the libraries and other outside resources used.
- [ ] Both: the AI Usage Card, the "changed by human" column in `AI_USAGE.md`, a test install from a fresh clone, and each person can explain the other's part.
- Not in this plan: the presentation (course Task 2).

## Rules
- One branch and pull request per task. The other person reviews it, and it is merged only when the automatic tests on GitHub (CI) pass. Reviewing is how you both learn the whole code.
- Only B edits `bootstrap.py`.
- Give the AI one task at a time, for example "do A1 from IMPLEMENTATION_PLAN.md". The details are in `ARCHITECTURE.md`.
