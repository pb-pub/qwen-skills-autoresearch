# CLAUDE.md — Auto-Research Qt Skills

## Project overview

Autonomous feedback loop that evolves a Qwen Code skill (`skill/SKILL.md`) against a test suite until trigger detection and code quality converge — no human in the loop.

## Repository layout

```
runner.py           Evaluation engine — runs qwen on every test, scores results
agent.py            Evolution loop — mutate → evaluate → keep/revert
dashboard/
  server.py         FastAPI API server (5 endpoints)
  index.html        Single-page dashboard (vanilla JS, polls every 2s)
skill/SKILL.md      Skill under evolution (provided by human)
tests/*.prompt      Test cases (JSON, provided by human)
project/            Git-initialised sandbox (provided by human)
out/                Runtime artefacts (gitignored)
  latest.json       Per-test results from last runner run
  evolution.json    Score history across epochs
  status.json       Current agent state (polled by dashboard)
  backups/          Saved skill snapshot per improving epoch
tests_unit/         Unit tests (pytest)
```

## What the human must provide before running

| Path | Description |
|---|---|
| `skill/SKILL.md` | Skill with `name:` YAML frontmatter + body |
| `project/` | A git-initialised repo used as the qwen sandbox |
| `tests/*.prompt` | JSON test files (see format below) |

### Test file format

```json
{
  "prompt": "Create a Qt widget class…",
  "expected_trigger": true,
  "quality_markers": ["#pragma once", "Q_OBJECT", "signals:"]
}
```

`quality_markers` is optional. When present (and `expected_trigger` is true), the runner scans newly created files in `project/src/` for each string.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run tests only (no mutation)
python runner.py

# Start dashboard (open http://localhost:8000)
uvicorn dashboard.server:app --reload --port 8000

# Full evolution loop (run agent + watch dashboard)
python agent.py

# Unit tests
pytest tests_unit/ -v
```

## Key design decisions

- **Skill name from frontmatter**: `yaml.safe_load` reads the `name:` field to determine the install path under `.qwen/skills/`.
- **New-file detection**: snapshot `project/src/` before/after the qwen run; quality markers are only scored against files that did not exist beforehand.
- **Quality markers come from test files**: the agent aggregates all unique markers across tests for the mutation prompt — no hardcoded domain knowledge.
- **Dashboard is fully decoupled**: reads JSON files from `out/`; can be started before or during agent.py.
- **Revert on no improvement**: if combined score (`0.7 × pass_rate + 0.3 × avg_quality`) does not increase, the skill is restored to the previous version.

## Environment notes

- Platform: Windows 11, shell: bash (Git Bash / WSL)
- `qwen` must be on PATH (Qwen Code CLI)
- Python ≥ 3.11 required (uses `str | None` union syntax)
