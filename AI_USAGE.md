# AI usage log

One row per task. The authors fill in "Changed by human".

| Date | Tool | Model | Use case | What it produced | Changed by human |
|---|---|---|---|---|---|
| 2026-12-01 | Claude Code | Claude Opus 5.5 (`claude-opus-5-5`) | Spec review before coding | List of conflicts between `ARCHITECTURE.md`, the course slides and the proposal, with proposed fixes; plan for build step 1. Claims were tested in a throwaway environment outside the repository. No project code. | |
| 2026-12-01 | Claude Code | Claude Opus 5.5 (`claude-opus-5-5`) | Build step 1: skeleton | Amendments to `ARCHITECTURE.md` (accepted by the authors beforehand); package skeleton with ports, models and signatures; 5 sample exercises; import rules; pinned dependencies and lock file (generated with `uv`); smoke tests; GitHub Actions workflow. | |
| 2026-12-04 | Claude Code | Claude Opus 5.5 (`claude-opus-5-5`) | Work split for steps 2 to 6 | `IMPLEMENTATION_PLAN.md`: compact split of build steps 2 to 6 between coders A and B, with order and sync points. No project code. | |
| 2026-12-04 | Claude Code | Claude Opus 5.5 (`claude-opus-5-5`) | To-do for A; completeness check | `TODO_A.md` (expanded to-do for coder A). Checked `IMPLEMENTATION_PLAN.md` against the proposal and the course slides and added the missing items: metric names and where results go, sequence diagram check, changes since the proposal, list of libraries, real LLM run. No project code. | |
| 2026-12-05 | Claude Code | Claude Opus 5.5 (`claude-opus-5-5`) | A0 decisions (delegated by the authors) | Chose the muscle-group and equipment names for `catalogue.json` and the rule that B reads them from the catalogue; recorded in `TODO_A.md` and `IMPLEMENTATION_PLAN.md`. No project code. | |
| 2026-12-05 | Claude Code | Claude Opus 5.5 (`claude-opus-5-5`) | Build step 2, task A1: adaptation rules | `domain/adaptation.py`: the strategies `Replace`, `Deload`, `Progress`, `Hold` and `AdaptationPolicy` (worst values for double ratings, HOLD without feedback, error if no rule matches). `tests/test_adaptation.py`: 28 tests from the §6 table, no patching. Checked by planting 16 typical bugs in a copy (all caught) and running the tests on Python 3.12, 3.13 and 3.14. | |
