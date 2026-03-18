# Auto-Research Qt Skills

> Autonomous feedback loop that iteratively rewrites a Qwen Code skill until it reliably triggers on the right prompts and produces high-quality code — no human in the loop.

Inspired by [karpathy/autoresearch](https://github.com/karpathy/autoresearch): treat the skill as a program, tests as its fitness function, and an LLM as the mutation engine. Survive only if you improve.

---

## How it works

```mermaid
flowchart TD
    A[Start agent.py] --> B[Launch dashboard]
    B --> C[Epoch 0: Baseline]
    C --> D[Run all tests]
    D --> E[Save baseline skill]
    E --> F[Loop: mutate & evaluate]
    F --> G{Score improved?}
    G -->|Yes| H[Keep & rename backup]
    G -->|No| I[Restore & patience++]
    H --> J{Stop conditions met?}
    I --> J
    J -->|No| F
    J -->|Yes| K[End]
```

---

## Detailed flow

### 1. Initialization (`python agent.py`)

- Launches FastAPI dashboard at `http://localhost:8000`
- Opens browser automatically
- Prepares output directories (`out/`, `out/backups/`, `out/debug/`)

### 2. Epoch 0: Baseline evaluation

The agent runs `runner.py` to establish a baseline score:

1. **Clean sandbox**: `git reset --hard HEAD && git clean -fd`
2. **Install skill**: Copies `skill/SKILL.md` to `project/.qwen/skills/<name>/`
3. **Execute test**: Feeds test prompt via stdin to `qwen --yolo` in `project/` directory
4. **Detect trigger**: Checks if new files appeared in `src/` → `trigger_score` (0 or 1)
5. **Quality check**: Scans new files for declared `quality_markers` → `quality_score` (0.0–1.0)
6. **Store results**: Writes `out/latest.json`, backs up skill as `out/backups/skill_epoch_0_baseline.md`

**Pass rate** = fraction of tests where `trigger_detected == expected_trigger`  
**Average quality** = mean marker coverage for positive tests  
**Combined score** = `0.7 × pass_rate + 0.3 × avg_quality`

### 3. Epoch N: Evolution loop

For each epoch (1, 2, 3...), up to `MAX_EPOCHS` (default 10):

1. **Build failure summary**: Reads `out/latest.json`, extracts failed tests and missing markers
2. **Save attempt backup**: Archives current skill as `out/backups/skill_epoch_N_attempt.md`
3. **Mutation prompt**: Sends failure summary + hints to Qwen Code, asks for skill improvements
4. **Check change**: Compares new skill against attempt backup
   - **No change**: Restore skill, `patience++`, continue
   - **Changed**: Proceed to evaluation

5. **Re-run tests**: Execute `runner.py` with mutated skill
6. **Compare scores**: 
   - **Improved** (combined strictly higher): Rename backup to `skill_epoch_N_improved.md`, `patience = 0`
   - **Not improved**: Restore previous skill, `patience++`

7. **Update history**: Append `{epoch, pass_rate, avg_quality, combined, action}` to `out/evolution.json`
8. **Update status**: Write current state to `out/status.json` (polled by dashboard every 2s)

### 4. Stop conditions

Loop terminates when **any** condition is met:

| Condition | Description |
|-----------|-------------|
| `patience >= 3` | 3 consecutive epochs without improvement |
| `elapsed >= budget` | Time exceeded (default 600s / 10min) |
| `epoch > MAX_EPOCHS` | Maximum epochs reached (default 10) |
| `best_score == 1.0` | Perfect pass_rate AND avg_quality achieved |

### 5. Shutdown

- Stops dashboard server
- Writes final `out/status.json` with `running: false`
- Dashboard displays DONE status

### Output artifacts

| File | Purpose |
|------|---------|
| `out/latest.json` | Per-test results from last runner run |
| `out/evolution.json` | Score history: `[{epoch, pass_rate, avg_quality, combined, action}, ...]` |
| `out/status.json` | Agent state: `{running, epoch, patience, best_score, elapsed, budget}` |
| `out/backups/skill_epoch_0_baseline.md` | Original skill at start |
| `out/backups/skill_epoch_N_attempt.md` | Every mutation attempt (before evaluation) |
| `out/backups/skill_epoch_N_improved.md` | Skills that actually improved (renamed from `_attempt`) |
| `out/debug/<test>.log` | Raw qwen stdout/stderr for debugging |

---

## Quick start

### 1. Prerequisites

- Python ≥ 3.11
- [Qwen Code CLI](https://github.com/QwenLM/qwen-code) installed and on `PATH`
- Git

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Provide your inputs

| What | Where | Notes |
|---|---|---|
| Skill definition | `skill/SKILL.md` | YAML frontmatter must include `name:` |
| Sandbox project | `project/` | Must be a git repository (`git init`) |
| Test cases | `tests/*.prompt` | JSON — see format below |

**Test file format:**

```json
{
  "prompt": "Create a Qt widget class UserProfileWidget with signals and Q_PROPERTY.",
  "expected_trigger": true,
  "quality_markers": ["#pragma once", "Q_OBJECT", "signals:", "Q_PROPERTY"]
}
```

- `expected_trigger: true` — skill should fire for this prompt.
- `expected_trigger: false` — skill should NOT fire (negative test).
- `quality_markers` — optional; strings that must appear in newly generated files. Only meaningful when `expected_trigger` is true.

**Minimal `skill/SKILL.md`:**

```markdown
---
name: qt-widget
---

TRIGGER: when the user asks to create a Qt widget class.
DO NOT TRIGGER: for non-Qt code.

When triggered, generate a .h/.cpp pair with:
- #pragma once
- Q_OBJECT macro
- signals: section
```

### 4. Run

```bash
python agent.py
```

The dashboard opens automatically at `http://localhost:8000`. That's it.

To evaluate the current skill without mutation:

```bash
python runner.py
```

---

## Included tests

I suggest adding a test containing "/skills <name>" to verify that it is activable and  the system detects the trigger. 
---

## Output files

| File | Description |
|---|---|
| `out/latest.json` | Per-test results from the most recent runner run |
| `out/evolution.json` | Score history across all epochs |
| `out/status.json` | Current agent state (epoch, patience, scores, elapsed) |
| `out/backups/skill_epoch_0_baseline.md` | Skill at start of run |
| `out/backups/skill_epoch_N_attempt.md` | Every mutation attempt (saved before evaluation) |
| `out/backups/skill_epoch_N_improved.md` | Renamed from `_attempt` when score improved |

---

## Dashboard

Starts automatically with `agent.py` at `http://localhost:8000`.

- **Header**: epoch counter, elapsed time, patience gauge, best combined score
- **Score chart**: SVG line chart of combined score per epoch, colour-coded by action (improved / reverted / unchanged)
- **Test results table**: per-test trigger detection, pass/fail, quality score, missing markers
- **Current skill**: live scrollable view of `skill/SKILL.md`
- **Status badge**: RUNNING / DONE / STOPPED (patience) / STOPPED (budget)

---

## Scoring

```
combined = 0.7 × pass_rate + 0.3 × avg_quality
```

- `pass_rate` — fraction of tests where trigger detection matched `expected_trigger`
- `avg_quality` — average quality-marker coverage across positive tests that declare `quality_markers`

The agent keeps a mutation only when `combined` strictly increases.

---

## Unit tests

```bash
pytest tests_unit/ -v
```

68 tests covering `runner.py`, `agent.py`, and `dashboard/server.py`.
