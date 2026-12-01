# AI usage log

One row per task. The authors fill in "Changed by human".

| Date | Tool | Model | Use case | What it produced | Changed by human |
|---|---|---|---|---|---|
| 2026-12-01 | Claude Code | Claude Opus 5.5 (`claude-opus-5-5`) | Spec review before coding | List of conflicts between `ARCHITECTURE.md`, the course slides and the proposal, with proposed fixes; plan for build step 1. Claims were tested in a throwaway environment outside the repository. No project code. | |
| 2026-12-01 | Claude Code | Claude Opus 5.5 (`claude-opus-5-5`) | Build step 1: skeleton | Amendments to `ARCHITECTURE.md` (accepted by the authors beforehand); package skeleton with ports, models and signatures; 5 sample exercises; import rules; pinned dependencies and lock file (generated with `uv`); smoke tests; GitHub Actions workflow. | |
