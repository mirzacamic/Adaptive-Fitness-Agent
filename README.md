# Adaptive-Fitness-Agent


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
