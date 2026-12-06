# To-do for A: the logic

You build the part of the app that makes decisions: the rules, the checks, the exercise list and the coordinator. None of it touches the database, the LLM or the screens, so all of it can be tested without them. This is the part the grade depends on most, because it contains the design patterns.

**How to work:** give the AI one task at a time, for example "do A1 from TODO_A.md". The details are in `ARCHITECTURE.md`. Read what it made, run the tests, open a pull request, and let B review it.

## A0. Before you start (decided)
- [x] Step 1 (the skeleton) is merged.
- [x] The names in the exercise list (`catalogue.json`) are all lowercase:
  - muscle groups: `chest`, `back`, `legs`, `shoulders`, `arms`, `core`
  - equipment: `none`, `dumbbell`, `barbell`, `kettlebell`, `pull_up_bar`
  - exercise IDs are written like `push_up`, and their display names like "Push-up"
  - the 5 sample exercises already follow these names
- [x] B's code reads these names from the exercise list and never types them in. A can then add a muscle group or a piece of equipment later without breaking B's code.
- [x] The database setting is B's decision. None of A's tasks need it until the end-to-end test.

## A1. Rules (`domain/adaptation.py`, spec §6)
After feedback, these rules decide what happens to each exercise.
- [x] Write four rules. They are checked in this order, and the first one that fits wins:
  - pain → **replace**: the exercise is removed and a substitute is chosen
  - fewer sets done than planned, or effort 9 to 10 → **deload**: one set fewer, never below 1
  - all sets done and effort 1 to 6 → **progress**: one rep more, never above 30
  - otherwise → **hold**: no change
- [x] An exercise without feedback gets hold.
- [x] An exercise rated twice uses the worst values, so "easy" plus "hard" counts as hard.
- [x] Write tests for every rule and its edges: effort 6 vs 7, effort 8 vs 9, deload at 1 set, progress at 30 reps.
- Pattern: **Strategy**. Each rule is its own class. A new rule means a new class, and the old rules stay untouched.
- [ ] Merge, then tell B.

## A2. Checks (`domain/checks.py`, spec §7)
Every new plan is inspected before it is saved, because the LLM can make mistakes.
- [x] **Known exercise:** every exercise in the plan exists in the list. This catches invented exercises.
- [x] **Equipment:** the user owns what each exercise needs. `none` is always fine.
- [x] **Targets:** the plan carries out the rules' decisions exactly and contains no exercise the user is no longer allowed (for example one that caused pain).
- [x] When a check fails, it returns a clear message. The message goes back to the LLM so it can fix the plan on the next try.
- [x] Write tests: each check catches its own problem and lets a good plan through, and the chain stops at the first problem.
- Patterns: **Chain of Responsibility**, because each check passes the plan on to the next. **Template Method**, because `run` calls each check's own `violation`.
- [ ] Merge, then tell B. B can now build the wiring (`bootstrap.py`).

## A3. Exercise list (`adapters/catalogue.json`)
- [x] Grow the list from 5 to about 30 exercises, using the names from A0. Aim for about 5 per muscle group.
- [x] Give every muscle group at least 2 exercises with no equipment, so a substitute always exists.
- [x] Each exercise records only one piece of equipment, so pick exercises that need only one. For example, use a dumbbell floor press, not a dumbbell bench press (which also needs a bench).
- [x] Update the existing exercise-list test to the new list, and add a test that no exercise ID appears twice.

## A4. TrainingService (`application/service.py`, spec §8)
This is the coordinator. The UI only ever talks to this class.
- [x] `onboard(profile)`: make the first plan, and save the profile only after the plan is accepted.
- [x] `submit_feedback(items)`: save the feedback, ask the rules, then get a new plan.
- [x] Retry loop: the generator writes a plan, then the checks run. If either fails, try again with the reason, up to 3 times. After that, give up with `PlanRejected` and keep the old plan.
- [x] Never plan an exercise again once it has caused pain.
- [x] Log every attempt.
- [x] Write `profile()`, `current_plan()` and `history()` for the UI.
- [x] Test with small hand-written stand-ins (a fake database and a generator that follows a script), not a mocking library. The testability metric counts tests that patch code, and the goal is 0.
- [ ] When B3 is merged, write the end-to-end test together with B: profile → plan → feedback → new plan.

## A5. Final step
Write every measured result into the README. Report only real numbers.
- [ ] **Coupling:** run `lint-imports` and a small script, `scripts/coupling.py`, that shows how many modules depend on each package.
- [ ] **Cohesion:** run `cohesion -d src/fitness` and write a short discussion of the result.
- [ ] **Testability:** test coverage of the logic should be at least 85 %, with 0 tests that patch code.
- [ ] **Scalability (do this last):** tag `v1`, then add a new check, `SessionCountCheck`, in a new file and register it with one line in `bootstrap.py` (tell B). Then show with `git diff --stat v1 -- src/` that `bootstrap.py` is the only old file that changed.
- [ ] README: the design patterns and where each one is used; the changes since the proposal (GitHub instead of GitLab, the rules decide instead of the agent, no weights).
- [ ] Check that the sequence diagram in `ARCHITECTURE.md` §10 still matches what `TrainingService` does.
- [ ] Be able to explain without notes: Strategy, Chain of Responsibility and Template Method (yours), plus Adapter and Repository (B's).
